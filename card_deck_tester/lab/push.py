"""Send new Labs feed entries to opted-in browsers, independent of open tabs."""

import asyncio
import base64
import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import requests
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from py_vapid import Vapid
from pywebpush import WebPushException, webpush

from .. import db


class Subscription(BaseModel):
    endpoint: str = Field(max_length=4096)
    keys: dict[str, str]


PROVIDER = re.compile(
    r"https://(?:fcm\.googleapis\.com|updates\.push\.services\.mozilla\.com|"
    r"(?:[a-z0-9-]+\.)*push\.apple\.com|(?:[a-z0-9-]+\.)+notify\.windows\.com)/[^\s#\\]+"
)


class PushSession(requests.Session):
    def post(self, url, **kwargs):
        return super().post(url, allow_redirects=False, **kwargs)


def signing_key():
    pem = db.get_setting("labs_vapid")
    if not pem:
        key = Vapid()
        key.generate_keys()
        with db.connect() as conn:
            conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES ('labs_vapid',?)",
                         (key.private_pem().decode(),))
        pem = db.get_setting("labs_vapid")
    key = Vapid.from_pem(pem.encode())
    if not os.getenv("VAPID_SUBJECT"):
        key.conf["no-strict"] = True
    return key


def send(row):
    result = json.loads(row["result"])
    payload = dict(id=row["id"], name=result["name"][:120], average=result["score"]["average"],
                   shared=bool(row["shared"]), type_win=result.get("type_win", False))
    with PushSession() as session:
        webpush(subscription_info=dict(endpoint=row["endpoint"], keys=json.loads(row["keys"])),
                data=json.dumps(payload), requests_session=session, ttl=86400, timeout=8,
                vapid_private_key=signing_key(),
                vapid_claims={"sub": os.getenv("VAPID_SUBJECT") or "https://github.com/bradsk88/card-deck-tester"})


def deliver_pending():
    with db.connect() as conn:
        pending = conn.execute("""
            SELECT p.*, d.id, d.result, d.shared FROM lab_push p
            JOIN lab_discoveries d ON d.id = (SELECT MIN(id) FROM lab_discoveries WHERE id > p.last_id)
            WHERE p.retry_after <= ?
        """, (int(time.time()),)).fetchall()
    for row in pending:
        endpoint = row["endpoint"]
        try:
            send(row)
        except Exception as error:
            status = error.response.status_code if isinstance(error, WebPushException) and error.response is not None else None
            with db.connect() as conn:
                if status in (404, 410):
                    conn.execute("DELETE FROM lab_push WHERE endpoint=?", (endpoint,))
                else:
                    logging.warning("Labs push failed (%s), retrying later", status or type(error).__name__)
                    conn.execute("UPDATE lab_push SET retry_after=? WHERE endpoint=?", (int(time.time()) + 300, endpoint))
        else:
            with db.connect() as conn:
                conn.execute("UPDATE lab_push SET last_id=MAX(last_id,?), retry_after=0 WHERE endpoint=?",
                             (row["id"], endpoint))


async def deliver_loop():
    while True:
        try:
            await asyncio.to_thread(deliver_pending)
        except Exception:
            logging.warning("Labs push queue unavailable")
        await asyncio.sleep(5)


@asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(deliver_loop())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


router = APIRouter(lifespan=lifespan)


@router.get("/labs-worker.js", include_in_schema=False)
def worker():
    return FileResponse(Path(__file__).with_name("static") / "push-worker.js",
                        media_type="text/javascript", headers={"Cache-Control": "no-cache"})


@router.get("/api/labs/push/key")
def public_key():
    point = signing_key().public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return {"key": base64.urlsafe_b64encode(point).decode().rstrip("=")}


def decoded(value, length):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", value) or len(value) != length:
        raise ValueError
    return base64.urlsafe_b64decode(value + "==")


@router.post("/api/labs/push/subscribe")
def subscribe(subscription: Subscription):
    keys = subscription.keys
    try:
        if not PROVIDER.fullmatch(subscription.endpoint) or set(keys) != {"auth", "p256dh"}:
            raise ValueError
        decoded(keys["auth"], 22)
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), decoded(keys["p256dh"], 87))
    except ValueError:
        raise HTTPException(400, "Invalid browser subscription or unsupported push provider.") from None
    with db.connect() as conn:
        conn.execute("""
            INSERT INTO lab_push(endpoint,keys,last_id)
            VALUES (?, ?, (SELECT COALESCE(MAX(id),0) FROM lab_discoveries))
            ON CONFLICT(endpoint) DO UPDATE SET keys=excluded.keys
        """, (subscription.endpoint, json.dumps(keys)))
        return dict(latest=conn.execute("SELECT last_id FROM lab_push WHERE endpoint=?",
                                       (subscription.endpoint,)).fetchone()[0])


@router.post("/api/labs/push/unsubscribe")
def unsubscribe(subscription: Subscription):
    with db.connect() as conn:
        conn.execute("DELETE FROM lab_push WHERE endpoint=?", (subscription.endpoint,))
    return {"enabled": False}
