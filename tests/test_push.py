"""Exercise the real push encoder against an in-memory transport."""

import json

import pytest
import requests
from fastapi import HTTPException

from card_deck_tester import db, main
from card_deck_tester.lab import push


@pytest.fixture
def subscription(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    return push.Subscription(endpoint="https://fcm.googleapis.com/send/test",
                             keys={"p256dh": push.public_key()["key"], "auth": "A" * 22})


def discovery(number):
    with db.connect() as conn:
        conn.execute("""INSERT INTO lab_discoveries(game,shared,signature,created,result)
                        VALUES ('game',1,?,0,?)""",
                     (str(number), json.dumps({"name": "Private deck", "score": {"average": 18}})))


def test_delivery(subscription, monkeypatch):
    calls = []
    status = 201

    def transport(self, method, url, **kwargs):
        assert not kwargs["allow_redirects"]
        assert b"Private deck" not in kwargs["data"]
        assert kwargs["headers"]["authorization"].startswith("vapid ")
        calls.append(url)
        response = requests.Response()
        response.status_code = status
        response._content = b""
        return response

    monkeypatch.setattr(push.PushSession, "request", transport)
    assert main.app.url_path_for("worker") == "/labs-worker.js"
    assert push.public_key()["key"] == subscription.keys["p256dh"]
    discovery(1)
    assert push.subscribe(subscription)["latest"] == 1
    push.deliver_pending()
    assert not calls
    discovery(2)
    assert push.subscribe(subscription)["latest"] == 1
    push.deliver_pending()
    push.deliver_pending()
    assert calls == [subscription.endpoint]
    discovery(3)
    status = 503
    push.deliver_pending()
    push.deliver_pending()
    assert len(calls) == 2
    with db.connect() as conn:
        assert conn.execute("SELECT last_id FROM lab_push").fetchone()[0] == 2
        conn.execute("UPDATE lab_push SET retry_after=0")
    status = 410
    push.deliver_pending()
    with db.connect() as conn:
        assert not conn.execute("SELECT * FROM lab_push").fetchall()
    push.subscribe(subscription)
    push.unsubscribe(subscription)
    discovery(4)
    push.deliver_pending()
    assert len(calls) == 3


@pytest.mark.parametrize("endpoint", ["http://fcm.googleapis.com/test", "https://localhost/test",
                                     "https://fcm.googleapis.com@localhost/test", "https://evilpush.apple.com/test"])
def test_invalid_subscription(subscription, endpoint):
    subscription.endpoint = endpoint
    with pytest.raises(HTTPException):
        push.subscribe(subscription)
