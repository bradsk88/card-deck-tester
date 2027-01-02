import asyncio
import dataclasses
import json
import logging
import os
import random
import time
from contextlib import asynccontextmanager
from urllib.parse import quote
from datetime import datetime, timezone
from typing import Literal

import httpx
from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import JSONResponse, HTMLResponse, FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import backups, battle, boxart, build, collection, db, duel, game as games, versions
from .checks import card_leads_to, check_deck, collection_gaps
from .export import export_text, parse_text
from .hand import draw_opening_hand
from .model import TurnNotes, deck_size

STATIC = os.path.join(os.path.dirname(__file__), "static")

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app):
    tasks = [asyncio.create_task(job()) for job in (backups.run_daily, warm_up, auto_sync_loop)]
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


app = FastAPI(title="Card Deck Tester", lifespan=lifespan)
app.include_router(duel.router)
db.init()


async def warm_up():
    """Right after a start, build the cards the Decks page needs (every deck's and every owned one) and check each
    deck, so the first visit after a restart or update doesn't wait for it (12.8 s on Tower). A card or deck at a
    time, letting requests in between."""
    await asyncio.sleep(1)
    try:
        with db.connect() as conn:
            decks = [r["id"] for r in conn.execute("SELECT id FROM decks WHERE status IS NOT 'lab' ORDER BY updated_at DESC")]
            ids = {}
            for r in conn.execute("SELECT DISTINCT d.game, dc.card_id FROM deck_cards dc JOIN decks d ON d.id = dc.deck_id "
                                  f"UNION SELECT game, card_id FROM collection WHERE card_id IS NOT NULL AND {collection.OWNED}"):
                ids.setdefault(r["game"], []).append(r["card_id"])
        for key, cids in ids.items():
            g = games.get(key)
            for cid in cids if g else ():
                if (c := await g.get_card(cid)) is not None:
                    await g.rules_for(c)
                await asyncio.sleep(0)
        await deck_boxes()
        for deck_id in decks:
            try:
                await deck_checks_json(deck_id)
            except HTTPException:
                pass   # its game plugin is gone
            await asyncio.sleep(0)
    except Exception:
        log.exception("Warming up the deck checks failed (they are worked out on the first visit instead)")


@app.get("/api/backups")
def list_backups():
    return backups.listing()


@app.get("/api/backups/{name}")
def download_backup(name: str):
    p = backups.path_of(name)
    if not p:
        raise HTTPException(404, "no such backup")
    return FileResponse(p, filename=name, media_type="application/octet-stream")


def game_or_404(key):
    g = games.get(key)
    if not g:
        raise HTTPException(404, f"No game plugin '{key}' is installed")
    return g


def card_json(card, owned_qty=None, full=False):
    d = card.to_dict()
    if not full:
        d.pop("details", None)
    d["owned"] = (owned_qty or {}).get(card.id, 0)
    return d


# --- Games and cards -----------------------------------------------------------------

@app.get("/api/games")
def list_games():
    return [{"key": g.key, "label": g.label, "sections": [{"key": s.key, "label": s.label} for s in g.sections],
             "unpaid_label": g.unpaid_label, "variant_word": g.variant_word,
             "attack_search": hasattr(g, "match_printings"), "battles": bool(g.battle_zones),
             "measure": g.measure, "solo": plays_solo(g), "deck_size": deck_size(g.limits),
             "basic_resource_label": g.basic_resource_label,
             "sorts": [dataclasses.asdict(s) for s in g.sorts], "groups": [dataclasses.asdict(x) for x in g.groups]}
            for g in games.games().values()]


@app.get("/api/version")
def get_version():
    """This build's version line (build.py), put in bug reports."""
    return {"version": build.version()}


@app.get("/api/plugins")
def list_plugins():
    out = []
    for p in games.plugins():
        g = games.get(p.get("game"))
        out.append({**p, "label": g.label if g else None, "cardhub_game": g.cardhub_game if g else None})
    return {"plugins": out, "unclaimed": collection.unclaimed_games()}


@app.get("/api/games/{game_key}/matches")
async def match_candidates(game_key: str, q: str, attack: str = ""):
    """Brief catalog rows for manual matching, independent of ownership and printed number."""
    g = game_or_404(game_key)
    name = q.strip()
    if not name:
        return []
    try:
        cards = await g.match_printings(name, attack.strip()) if hasattr(g, "match_printings") else await g.search(name)
    except httpx.HTTPError:
        raise HTTPException(502, "Could not search the card catalog. Try again.") from None
    owned = collection.owned_counts(game_key)
    ordered = sorted(cards, key=lambda c: c.name.casefold() != name.casefold())
    return [dict(id=c.id, name=c.name, image=c.image, owned=owned.get(c.id, 0)) for c in ordered]


@app.get("/api/games/{game_key}/search")
async def search(game_key: str, q: str = "", owned_only: bool = False, section: str = "", deck: int | None = None):
    """Cards matching `q` by name; `section` (a game section key) narrows them. Owned only with
    no `q` lists the whole collection (or all of one section). With `deck` (the deck being edited), each card
    lists the game's other active decks using it under "other_decks", for the split owned count."""
    rows = await search_rows(game_key, q, owned_only, section)
    if deck is not None:
        others = other_decks_cards(deck, game_or_404(game_key).key)
        for r in rows:
            r["other_decks"] = [{"id": i, "name": name, "qty": n} for name, n, i in others.get(r["id"], [])]
    g = game_or_404(game_key)       # requirements nothing owned meets, for the "can't use" ribbon
    gaps = await collection_gaps(g, list((await g.get_cards([r["id"] for r in rows])).values()))
    for r in rows:
        r["collection_gaps"] = gaps.get(r["id"], [])
    return rows


async def search_rows(game_key, q, owned_only, section):
    g = game_or_404(game_key)
    owned = collection.owned_counts(g.key)
    in_section = lambda c: not section or c.section == section
    if owned_only:
        cards = (await g.get_cards(list(owned))).values()
        ql = q.lower()
        return [card_json(c, owned) for c in sorted(cards, key=lambda c: c.name) if ql in c.name.lower() and in_section(c)]
    if not q.strip():
        return []
    found = await g.search(q)
    if section:     # search rows can be brief (no section): look the full cards up to sort them
        full = await g.get_cards([c.id for c in found])
        found = [full.get(c.id, c) for c in found]
    return [card_json(c, owned) for c in found if in_section(c)]


@app.get("/api/games/{game_key}/cards/{card_id}")
async def card(game_key: str, card_id: str):
    g = game_or_404(game_key)
    c = await g.get_card(card_id)
    if not c:
        raise HTTPException(404, "unknown card")
    d = card_json(c, collection.owned_counts(g.key), full=True)
    d["collection_gaps"] = (await collection_gaps(g, [c]))[c.id]
    d["leads_to"] = await card_leads_to(g, c)
    d["can_adjust"] = bool(g.cardhub_game and all(collection.cardhub_config()))   # the popup's - / + writes to card-hub
    return d


class Adjust(BaseModel):
    card_id: str
    delta: Literal[1, -1]


@app.post("/api/games/{game_key}/collection/adjust")
async def adjust_collection(game_key: str, a: Adjust):
    """One copy more or less of a card, in card-hub and then here. -> card-hub's action and the new owned count."""
    g = game_or_404(game_key)
    try:
        action = await collection.adjust_cardhub(g, a.card_id, a.delta)
    except (ValueError, PermissionError) as e:
        raise HTTPException(400, str(e))
    except httpx.HTTPError as e:
        raise HTTPException(502, f"card-hub didn't answer: {e}")
    return {"action": action, "owned": collection.owned_counts(g.key).get(a.card_id, 0)}


@app.get("/api/outbox")
def get_outbox():
    """Card - / + changes waiting for card-hub (it was down), oldest first; `error`: card-hub refused it."""
    return collection.outbox()


@app.post("/api/outbox/send")
async def send_outbox(retry_refused: bool = True):
    if retry_refused:
        with db.connect() as conn:
            conn.execute("UPDATE outbox SET error = NULL")
    return {**await collection.flush_outbox(), "rows": collection.outbox()}


@app.delete("/api/outbox/{row_id}")
def drop_outbox(row_id: int):
    with db.connect() as conn:
        conn.execute("DELETE FROM outbox WHERE id = ?", (row_id,))
    return collection.outbox()


# --- Settings / collection -------------------------------------------------------------

CardSync = Literal["off", "open", "5", "15", "30", "60", "360", "1440"]


class Settings(BaseModel):
    cardhub_auto_sync: CardSync | None = None
    cardhub_url: str | None = None
    cardhub_token: str | None = None


@app.get("/api/settings")
def get_settings():
    url, token = collection.cardhub_config()
    return {"cardhub_url": url, "cardhub_token_set": bool(token),
            "cardhub_auto_sync": db.get_setting("cardhub_auto_sync", "open")}


@app.put("/api/settings")
def put_settings(s: Settings):
    if s.cardhub_url is not None:
        db.set_setting("cardhub_url", s.cardhub_url.strip())
    if s.cardhub_token:
        db.set_setting("cardhub_token", s.cardhub_token.strip())
    if s.cardhub_auto_sync is not None:
        db.set_setting("cardhub_auto_sync", s.cardhub_auto_sync)
    return get_settings()


@app.post("/api/settings/test")
async def test_settings():
    try:
        return {"ok": True, "message": await collection.test_cardhub()}
    except (ValueError, PermissionError) as e:
        return {"ok": False, "message": str(e)}
    except Exception as e:
        return {"ok": False, "message": f"Couldn't reach card-hub: {e}"}


# A sync can take minutes (each row is matched against the game's card data), so it runs as a
# background task and the UI polls GET /api/collection/sync for progress.
SYNC = {"running": False, "what": "", "phase": "", "done": 0, "total": 0}
_sync_task = None   # kept so the task isn't garbage-collected mid-run


def sync_status():
    last = db.get_setting("last_sync")
    return {**SYNC, "last": json.loads(last) if last else None}


async def auto_sync_if_due():
    if SYNC["running"]:
        return
    schedule = db.get_setting("cardhub_auto_sync", "open")
    if schedule in ("open", "off") or not all(collection.cardhub_config()):
        return
    last = float(db.get_setting("cardhub_last_attempt", "0"))
    if time.time() >= last + int(schedule) * 60:
        await start_sync("cards")


async def auto_sync_loop():
    while True:
        try:
            await auto_sync_if_due()
        except Exception:
            log.exception("Could not schedule Card Hub sync")
        await asyncio.sleep(15)


async def run_sync(what):
    try:
        await record_sync(what)
    finally:
        SYNC.update(running=False, what="", phase="", done=0, total=0)


async def record_sync(what):
    try:
        result = {"ok": True, "what": what, **await collection.sync_cardhub(
            lambda **kw: SYNC.update(kw), cards=what != "decks", decks=what != "cards")}
    except (ValueError, PermissionError) as e:
        result = {"ok": False, "what": what, "error": str(e)}
    except Exception as e:  # network errors etc. - show them in the UI
        result = {"ok": False, "what": what, "error": f"card-hub sync failed: {e}"}
    result["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if what != "decks":
        db.set_setting("cardhub_last_attempt", str(time.time()))
    db.set_setting("last_sync", json.dumps(result))


@app.post("/api/collection/sync")
async def start_sync(what: Literal["cards", "decks", "all"] = "all"):
    global _sync_task
    if not SYNC["running"]:
        SYNC.update(running=True, what=what, phase="Starting", done=0, total=0)
        _sync_task = asyncio.create_task(run_sync(what))
    return sync_status()


@app.get("/api/collection/sync")
def get_sync():
    return sync_status()


def browse_tile(card, fields, gaps):
    attrs = {key: sorted(value) if isinstance(value, (set, frozenset)) else value
             for key, value in card.attrs.items() if key in fields}
    return dict(id=card.id, name=card.name, section=card.section, image=card.image,
                attrs=attrs, collection_gaps=gaps)


@app.get("/api/collection")
async def get_collection(view: Literal["full", "rows", "browse"] = "full"):
    """Rows uses the stored match. Browse needs only tiles, sort/group fields and warnings."""
    rows = collection.rows()
    if view == "rows":
        fields = ("id", "game", "source_game", "name", "set_name", "card_number", "quantity", "card_id", "source")
        return JSONResponse([{key: row[key] for key in fields} for row in rows])
    by_game = {}
    for row in rows:
        if row["card_id"]:
            by_game.setdefault(row["game"], set()).add(row["card_id"])
    tiles = {}
    for key, ids in by_game.items():
        g = games.get(key)
        if not g:
            continue
        cards = await g.get_cards(list(ids))
        gaps = await collection_gaps(g, list(cards.values()), looked_up=ids)
        fields = {choice.attr for choice in [*g.sorts, *g.groups]}
        for cid, card in cards.items():
            tiles[key, cid] = (browse_tile(card, fields, gaps[cid]) if view == "browse"
                               else {**card_json(card), "collection_gaps": gaps[cid]})
    if view == "browse":
        return JSONResponse([dict(game=r["game"], card_id=r["card_id"], quantity=r["quantity"],
                                  added_at=r["added_at"], card=tiles.get((r["game"], r["card_id"]))) for r in rows])
    for row in rows:
        row["card"] = tiles.get((row["game"], row["card_id"]))
    return rows


async def scan_battle_support(game, card_id):
    """Return a card's unsupported effects, distinguishing an unavailable card from a supported one."""
    card = await game.get_card(card_id)
    if not card:
        return None
    return {"game": game.key, "id": card.id, "name": card.name,
            "gaps": await game.battle_gaps(card)}


@app.get("/api/collection/battle-gaps")
async def collection_battle_gaps():
    """Check each owned printing once, including pending collection adjustments."""
    checked, missing, results = 0, [], []
    batch_size = 32
    for game in games.games().values():
        if not game.battle_zones:
            continue
        ids = sorted(collection.owned_counts(game.key))
        for start in range(0, len(ids), batch_size):
            batch = ids[start:start + batch_size]
            scans = await asyncio.gather(*(scan_battle_support(game, cid) for cid in batch),
                                         return_exceptions=True)
            for cid, scan in zip(batch, scans):
                if scan is None or isinstance(scan, Exception):
                    missing.append(f"{game.label} {cid}")
                    continue
                checked += 1
                if scan["gaps"]:
                    results.append(scan)
    results.sort(key=lambda x: (x["game"], x["name"], x["id"]))
    return {"checked": checked, "missing": missing, "cards": results}


class Mapping(BaseModel):
    card_id: str


@app.put("/api/collection/{row_id}/mapping")
async def map_row(row_id: int, m: Mapping):
    with db.connect() as conn:
        row = conn.execute("SELECT game FROM collection WHERE id = ?", (row_id,)).fetchone()
    if not row:
        raise HTTPException(404, "row not found")
    if not await game_or_404(row["game"]).get_card(m.card_id):
        raise HTTPException(404, "unknown card")
    collection.set_mapping(row_id, m.card_id)
    return {"ok": True}


# --- Decks ---------------------------------------------------------------------------

class DeckIn(BaseModel):
    name: str
    game: str | None = None
    notes: str | None = None


class DeckCard(BaseModel):
    card_id: str
    quantity: int


def deck_row(deck_id):
    with db.connect() as conn:
        d = conn.execute("SELECT * FROM decks WHERE id = ?", (deck_id,)).fetchone()
        if not d:
            raise HTTPException(404, "deck not found")
        entries = conn.execute("SELECT card_id, quantity FROM deck_cards WHERE deck_id = ?", (deck_id,)).fetchall()
    return dict(d), [(e["card_id"], e["quantity"]) for e in entries]


@app.get("/api/decks")
def list_decks():
    """Each deck with its card count and latest saved analysis (null if none). Deck Lab's decks still being built
    (status 'lab') are left out."""
    with db.connect() as conn:
        rows = [dict(r) for r in conn.execute(
            """SELECT d.*, COALESCE(SUM(dc.quantity), 0) AS card_count FROM decks d
               LEFT JOIN deck_cards dc ON dc.deck_id = d.id WHERE d.status IS NOT 'lab'
               GROUP BY d.id ORDER BY d.updated_at DESC""")]
        tags = {}
        for r in conn.execute("SELECT deck_id, tag FROM deck_tags ORDER BY tag COLLATE NOCASE"):
            tags.setdefault(r["deck_id"], []).append(r["tag"])
    analyses = latest_analyses()
    return [{**d, "analysis": analyses.get(d["id"]), "tags": tags.get(d["id"], [])} for d in rows]


_boxes = {}   # deck id: ((notes, cards), box), so a deck that hasn't changed answers without loading its cards


@app.get("/api/deck-boxes")
async def deck_boxes():
    """{deck id: {id, name, image}}: the card on the front of each deck's box art (`boxart.box_card`)."""
    with db.connect() as conn:
        decks = [dict(r) for r in conn.execute("SELECT id, game, notes FROM decks WHERE status IS NOT 'lab'")]
        entries = {}
        for r in conn.execute("SELECT deck_id, card_id, quantity FROM deck_cards"):
            entries.setdefault(r["deck_id"], []).append((r["card_id"], r["quantity"]))
    out = {}
    for d in decks:
        g = games.games().get(d["game"])
        if not g or not entries.get(d["id"]):
            continue
        sig = (d["notes"], tuple(sorted(entries[d["id"]])))
        if d["id"] in _boxes and _boxes[d["id"]][0] == sig:
            out[d["id"]] = _boxes[d["id"]][1]
            continue
        cards = await g.get_cards([cid for cid, _ in entries[d["id"]]])
        rows = [(cards[cid], q, await g.rules_for(cards[cid])) for cid, q in entries[d["id"]] if cid in cards]
        c = boxart.box_card(d["notes"], rows)
        if c:
            out[d["id"]] = {"id": c.id, "name": c.name, "image": c.image}
            _boxes[d["id"]] = (sig, out[d["id"]])
    return out


class DeckTagIn(BaseModel):
    deck_ids: list[int]
    tag: str


def clean_tag(tag):
    tag = " ".join(tag.split())[:40]
    if not tag:
        raise HTTPException(400, "A tag needs a name")
    return tag


@app.get("/api/deck-tags")
def list_deck_tags():
    """Every tag with how many decks have it, by name."""
    with db.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT tag, COUNT(*) AS decks FROM deck_tags GROUP BY tag ORDER BY tag COLLATE NOCASE")]


@app.post("/api/deck-tags")
def add_deck_tag(t: DeckTagIn):
    """`tag` on each of `deck_ids` (a new tag is made by using it)."""
    tag = clean_tag(t.tag)
    with db.connect() as conn:
        conn.executemany("INSERT OR IGNORE INTO deck_tags (deck_id, tag) SELECT id, ? FROM decks WHERE id = ?", [(tag, i) for i in t.deck_ids])
    return {"tag": tag}


@app.post("/api/deck-tags/remove")
def remove_deck_tag(t: DeckTagIn):
    with db.connect() as conn:
        conn.executemany("DELETE FROM deck_tags WHERE deck_id = ? AND tag = ?", [(i, t.tag) for i in t.deck_ids])
    return {"tag": t.tag}


@app.post("/api/decks")
def create_deck(d: DeckIn):
    g = game_or_404(d.game or "")
    with db.connect() as conn:
        # A deck made here starts as a draft (its cards count as used once it is marked active); imports stay active
        cur = conn.execute("INSERT INTO decks (game, name, notes, status) VALUES (?, ?, ?, 'draft')", (g.key, d.name, d.notes))
    return {"id": cur.lastrowid}


@app.get("/api/decks/{deck_id}")
async def get_deck(deck_id: int):
    d, entries = deck_row(deck_id)
    g = game_or_404(d["game"])
    cards = await g.get_cards([cid for cid, _ in entries])
    owned = collection.owned_counts(g.key)
    gaps = await collection_gaps(g, list(cards.values()))
    d["cards"] = [{**card_json(cards[cid], owned), "quantity": q, "collection_gaps": gaps[cid]} for cid, q in entries if cid in cards]
    return d


@app.put("/api/decks/{deck_id}")
def update_deck(deck_id: int, d: DeckIn, bg: BackgroundTasks):
    name = d.name.strip()
    if not name:
        raise HTTPException(422, "Enter a deck name.")
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM decks WHERE id = ?", (deck_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Deck not found.")
        notes = d.notes if "notes" in d.model_fields_set else row["notes"]
        if (name, notes) == (row["name"], row["notes"]):
            return {"ok": True}
        versions.snapshot(conn, deck_id, "edit")
        conn.execute("UPDATE decks SET name = ?, notes = ?, updated_at = datetime('now') WHERE id = ?",
                     (name, notes, deck_id))
    republish_later(bg, dict(row), deck_id)
    return {"ok": True}


def republish_later(bg, row, deck_id):
    """A published deck's card-hub copy follows each edit, after the response goes out."""
    if row.get("publish") and (g := games.games().get(row["game"])):
        bg.add_task(collection.republish, g, deck_id)


class DeckStatus(BaseModel):
    status: str


@app.put("/api/decks/{deck_id}/status")
def set_deck_status(deck_id: int, s: DeckStatus):
    """active | draft. Only active decks count as using copies in other decks' checks."""
    if s.status not in ("active", "draft"):
        raise HTTPException(400, "status must be active or draft")
    deck_row(deck_id)
    with db.connect() as conn:
        conn.execute("UPDATE decks SET status = ? WHERE id = ?", (None if s.status == "active" else "draft", deck_id))
    return {"ok": True}


class DeckAlternate(BaseModel):
    of: int | None


def promote_alternate(conn, main_id):
    """A main deck leaving its group (or deleted): its first alternate by name becomes the main of the rest."""
    first = conn.execute("SELECT id FROM decks WHERE alternate_of = ? ORDER BY name LIMIT 1", (main_id,)).fetchone()
    if first:
        conn.execute("UPDATE decks SET alternate_of = ? WHERE alternate_of = ? AND id != ?", (first["id"], main_id, first["id"]))
        conn.execute("UPDATE decks SET alternate_of = NULL WHERE id = ?", (first["id"],))


@app.put("/api/decks/{deck_id}/alternate")
def set_deck_alternate(deck_id: int, a: DeckAlternate):
    """Alternates: decks you build one at a time, moving cards between them, so they don't count as using each
    other's copies. `of`: a deck to join (its group's main becomes this deck's; a main brings its alternates along).
    One of this deck's own alternates swaps roles with it, becoming the main. null: out of its group."""
    d, _ = deck_row(deck_id)
    with db.connect() as conn:
        if a.of is None:
            if d["alternate_of"] is None:
                promote_alternate(conn, deck_id)
            conn.execute("UPDATE decks SET alternate_of = NULL WHERE id = ?", (deck_id,))
            return {"ok": True}
    t, _ = deck_row(a.of)
    if t["id"] == deck_id or t["game"] != d["game"] or "lab" in (t["status"], d["status"]):
        raise HTTPException(400, "an alternate is another finished deck of the same game")
    with db.connect() as conn:
        if t["alternate_of"] == deck_id:            # one of its own alternates: that one becomes the main
            conn.execute("UPDATE decks SET alternate_of = ? WHERE alternate_of = ? OR id = ?", (t["id"], deck_id, deck_id))
            conn.execute("UPDATE decks SET alternate_of = NULL WHERE id = ?", (t["id"],))
        elif (t["alternate_of"] or t["id"]) != (d["alternate_of"] or d["id"]):
            conn.execute("UPDATE decks SET alternate_of = ? WHERE id = ? OR alternate_of = ?", (t["alternate_of"] or t["id"], deck_id, deck_id))
    return {"ok": True}


@app.delete("/api/decks/{deck_id}")
def delete_deck(deck_id: int):
    d, _ = deck_row(deck_id)
    with db.connect() as conn:
        promote_alternate(conn, deck_id)
        if d["source"] and d["source_id"]:     # the source keeps its deck; just stop importing it
            conn.execute("INSERT OR IGNORE INTO dropped_decks (source, source_id, name) VALUES (?, ?, ?)",
                         (d["source"], d["source_id"], d["name"]))
        conn.execute("DELETE FROM decks WHERE id = ?", (deck_id,))
    return {"ok": True}


@app.put("/api/decks/{deck_id}/cards")
async def set_deck_card(deck_id: int, dc: DeckCard, bg: BackgroundTasks):
    d, _ = deck_row(deck_id)
    if dc.quantity > 0 and not await game_or_404(d["game"]).get_card(dc.card_id):
        raise HTTPException(404, "unknown card")
    with db.connect() as conn:
        versions.snapshot(conn, deck_id, "edit")
        if dc.quantity <= 0:
            conn.execute("DELETE FROM deck_cards WHERE deck_id = ? AND card_id = ?", (deck_id, dc.card_id))
        else:
            conn.execute(
                """INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, ?, ?)
                   ON CONFLICT(deck_id, card_id) DO UPDATE SET quantity = excluded.quantity""",
                (deck_id, dc.card_id, dc.quantity))
        conn.execute("UPDATE decks SET updated_at = datetime('now') WHERE id = ?", (deck_id,))
    republish_later(bg, d, deck_id)
    return {"ok": True}


@app.get("/api/decks/{deck_id}/versions")
async def deck_versions(deck_id: int):
    """Earlier versions, newest first, each with what changed from it to the next one (the
    newest: to the deck as it is now), and the latest Analyze run made on exactly its cards (null if none)."""
    d, entries = deck_row(deck_id)
    g = game_or_404(d["game"])
    hist = versions.history(deck_id)
    ids = {cid for v in hist for cid, _ in v["cards"]} | {cid for cid, _ in entries}
    cards = await g.get_cards(list(ids))
    name = lambda cid: cards[cid].name if cid in cards else cid
    newer = [list(e) for e in entries]
    recorded = analyses_by_cards(deck_id)
    for v in hist:
        v["analysis"] = recorded.get(json.dumps(v["cards"]))
        v["changes"] = [{"card_id": cid, "name": name(cid), "change": n} for cid, n in versions.diff(v["cards"], newer)]
        v["card_count"] = sum(q for _, q in v["cards"])
        newer = v.pop("cards")
    return hist


@app.post("/api/decks/{deck_id}/versions/{version_id}/restore")
def restore_version(deck_id: int, version_id: int, bg: BackgroundTasks):
    row, _ = deck_row(deck_id)
    try:
        versions.restore(deck_id, version_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    republish_later(bg, row, deck_id)
    return {"ok": True}


class Publish(BaseModel):
    on: bool


async def cardhub_call(fn, *args):
    """Run a card-hub write, turning its errors into HTTP ones."""
    try:
        return await fn(*args)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except (LookupError, ValueError) as e:
        raise HTTPException(400, str(e))
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Couldn't reach card-hub: {e}")


@app.put("/api/decks/{deck_id}/publish")
async def publish_deck(deck_id: int, p: Publish):
    """On: publish a read-only copy to card-hub now, and again after each edit. Off: stop (card-hub keeps the last copy)."""
    d, _ = deck_row(deck_id)
    if not p.on:
        with db.connect() as conn:
            conn.execute("UPDATE decks SET publish = 0, publish_note = NULL WHERE id = ?", (deck_id,))
        return {"publish": False}
    out = await cardhub_call(collection.push_deck, game_or_404(d["game"]), deck_id)
    with db.connect() as conn:
        conn.execute("UPDATE decks SET publish = 1 WHERE id = ?", (deck_id,))
    return {"publish": True, **out}


@app.post("/api/decks/{deck_id}/want-missing")
async def want_missing(deck_id: int):
    d, _ = deck_row(deck_id)
    return await cardhub_call(collection.want_missing, game_or_404(d["game"]), deck_id)


_checks = {}   # deck id: (db.data_version() it was worked out at, its JSON)


async def deck_checks_json(deck_id: int) -> bytes:
    """The deck's checks as JSON. Kept until anything they read changes (db.data_version), as the Decks page asks
    for every deck's on each visit."""
    version = db.data_version()   # read first: a change made while this works it out leaves the answer stale
    if (kept := _checks.get(deck_id)) and kept[0] == version:
        return kept[1]
    d, entries = deck_row(deck_id)
    checks = await check_deck(game_or_404(d["game"]), entries, other_decks_cards(deck_id, d["game"]),
                              alternates(deck_id))
    answer = json.dumps(checks, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    _checks[deck_id] = (version, answer)
    return answer


async def deck_checks(deck_id: int) -> dict:
    """The deck's checks, for server code."""
    return json.loads(await deck_checks_json(deck_id))


@app.get("/api/decks/{deck_id}/validate")
async def validate(deck_id: int):
    """The deck's checks, sent as they are kept (FastAPI's encoder took a third of the time)."""
    return Response(await deck_checks_json(deck_id), media_type="application/json")


def other_decks_cards(deck_id, game):
    """{card id: [(deck name, qty, deck id)]} over the game's other active decks (drafts don't use up copies).
    This deck's alternates are left out (only one of them is built at a time), and another alternates group counts
    once per card: its member using the most copies."""
    others = {}
    with db.connect() as conn:
        me = conn.execute("SELECT id, alternate_of FROM decks WHERE id = ?", (deck_id,)).fetchone()
        mine = me and (me["alternate_of"] or me["id"])
        rows = [r for r in conn.execute(
            """SELECT dc.card_id, dc.quantity, d.name, d.id, COALESCE(d.alternate_of, d.id) AS grp FROM deck_cards dc
               JOIN decks d ON d.id = dc.deck_id WHERE d.game = ? AND d.id != ? AND d.status IS NULL ORDER BY d.name""",
            (game, deck_id)) if r["grp"] != mine]
    most = {}
    for r in rows:
        k = (r["card_id"], r["grp"])
        if k not in most or r["quantity"] > most[k]["quantity"]:
            most[k] = r
    for r in rows:
        if most[(r["card_id"], r["grp"])] is r:
            others.setdefault(r["card_id"], []).append((r["name"], r["quantity"], r["id"]))
    return others


def alternates(deck_id):
    """(group, cards): the other decks in this deck's alternates group, [{id, name, main}] main first, and their
    cards, {card id: [(deck name, qty, deck id)]}. Drafts too: an alternate is a swap list whether or not it is built."""
    with db.connect() as conn:
        me = conn.execute("SELECT id, alternate_of FROM decks WHERE id = ?", (deck_id,)).fetchone()
        main_id = me["alternate_of"] or me["id"]
        group = [{"id": r["id"], "name": r["name"], "main": r["id"] == main_id} for r in conn.execute(
            "SELECT id, name FROM decks WHERE (id = ? OR alternate_of = ?) AND id != ? ORDER BY alternate_of IS NOT NULL, name",
            (main_id, main_id, deck_id))]
        cards = {}
        for r in group and conn.execute(f"""SELECT dc.card_id, dc.quantity, d.name, d.id FROM deck_cards dc JOIN decks d ON d.id = dc.deck_id
                                  WHERE d.id IN ({",".join("?" * len(group))}) ORDER BY d.name""", [g["id"] for g in group]):
            cards.setdefault(r["card_id"], []).append((r["name"], r["quantity"], r["id"]))
    return group, cards


@app.get("/api/decks/{deck_id}/hand")
async def draw_hand(deck_id: int):
    """A random opening hand, redrawn per the game's rule, plus any set-aside cards and turn draws (with the
    game's notes on each)."""
    g, rows = await deck_rows(deck_id)
    o = g.opening_hand
    r = draw_opening_hand(rows, o)
    brief = lambda c: {"id": c.id, "name": c.name, "image": c.image}
    if not r["draws"]:
        turns = None
    elif plays_solo(g):   # this exact hand and deck order played as a solo game; draws are what each turn drew
        t = await battle.solo(g, r["order"], "Your deck", len(r["draws"]), stacked=True)
        played = battle.solo_turns(t)
        r["draws"] = [c for c, _ in played if c]
        turns = TurnNotes([line for c, line in played if c], solo_note(g, 1), damage=battle.solo_scores(t), measure=g.measure)
    else:
        turns = await g.simulate_turns(r["hand"], r["set_aside"], r["draws"])
    lines = turns.lines if turns else []
    return {"hand": [brief(c) for c in r["hand"]], "redraws": r["redraws"], "needs_label": o.needs_label,
            "set_aside": [{"label": label, "cards": [brief(c) for c in cs]} for label, cs in r["set_aside"]],
            "draws": [{**brief(c), "line": lines[i] if i < len(lines) else ""} for i, c in enumerate(r["draws"])],
            "draws_note": turns.note if turns else "", "deck_size": sum(q for _, q in rows), "note": r["note"],
            "damage": turns.damage if turns else None, "measure": turns.measure if turns else ""}


async def deck_rows(deck_id):
    d, entries = deck_row(deck_id)
    g = game_or_404(d["game"])
    cards = await g.get_cards([cid for cid, _ in entries])
    return g, [(cards[cid], q) for cid, q in entries if cid in cards]


@app.post("/api/decks/{deck_id}/analyze")
async def analyze(deck_id: int, n: int = 100):
    """Draw `n` test hands (1-1000) and average what each turn achieves (the game's per-draw numbers).
    The result is saved on the deck; GET .../analysis returns the latest."""
    n = max(1, min(n, 1000))
    g, rows = await deck_rows(deck_id)
    if plays_solo(g):
        n = min(n, 500)
        deck = [c for c, q in rows for _ in range(q)]
        if not deck:
            return {"n": 0, "average": [], "measure": "", "note": "The deck has no cards."}
        turns = g.opening_hand.turn_draws
        totals = [0] * turns
        for i in range(n):
            for k, v in enumerate(battle.solo_scores(await battle.solo(g, deck, "Your deck", turns, seed=i))):
                totals[k] += v
        return save_analysis(deck_id, n, g.measure, [round(t / n, 1) for t in totals], solo_note(g, n), "solo")
    totals, measure, note = [], "", ""
    for _ in range(n):
        r = draw_opening_hand(rows, g.opening_hand)
        if not r["draws"]:
            return {"n": 0, "average": [], "measure": "", "note": "The deck has no cards left to draw after the opening hand, so there are no turns to average."}
        turns = await g.simulate_turns(r["hand"], r["set_aside"], r["draws"])
        if not turns or turns.damage is None:
            return {"n": 0, "average": [], "measure": "", "note": "This game doesn't simulate turns, so there is nothing to average."}
        measure, note = turns.measure, turns.note
        totals += [0] * (len(turns.damage) - len(totals))
        for i, v in enumerate(turns.damage):
            totals[i] += v
    return save_analysis(deck_id, n, measure, [round(t / n, 1) for t in totals], note, None)


def plays_solo(g):
    """Whether Analyze and Draw hand play solo games (the game has battles and an opponent to score against)."""
    return bool(getattr(g, "battle_zones", None) and getattr(g, "solo_opponent", None) and g.solo_opponent())


def solo_note(g, n):
    games = "one game" if n == 1 else f"{n} games"
    return (f"The deck plays {games} alone, going first, against an opponent that does nothing; each number is the "
            f"{g.measure} it scores that turn{'' if n == 1 else ', averaged'}. Played by the same rules as Battle.")


def save_analysis(deck_id, n, measure, average, note, method):
    """method: "solo" (solo games, as Battle plays) or None (older runs: the game's simulate_turns per hand)."""
    with db.connect() as conn:
        conn.execute("INSERT INTO deck_analyses (deck_id, n, measure, average, note, cards, method) VALUES (?, ?, ?, ?, ?, ?, ?)",
                     (deck_id, n, measure, json.dumps(average), note, json.dumps(versions.entries(conn, deck_id)), method))
    return latest_analysis(deck_id)


class BattleRequest(BaseModel):
    decks: list[int]           # [your deck, the opponent's]
    seed: int | None = None
    n: int = 100               # games, for /api/battles/many
    choices: list[str] = []    # your choices so far, for /api/battles/live


async def battle_decks(req):
    """-> (Game, [[Card] per copy] for both decks, [names])."""
    if len(req.decks) != 2:
        raise HTTPException(400, "pick two decks")
    loaded = [(deck_row(i)[0], await deck_rows(i)) for i in req.decks]
    (d0, (g, rows0)), (d1, (g1, rows1)) = loaded
    if g.key != g1.key:
        raise HTTPException(400, "both decks must be for the same game")
    if not g.battle_zones:
        raise HTTPException(400, f"{g.label} has no test battles yet")
    names = [d0["name"], d1["name"] if req.decks[0] != req.decks[1] else f"{d1['name']} (copy)"]
    return g, [[c for c, q in rows for _ in range(q)] for rows in (rows0, rows1)], names


@app.post("/api/battles")
async def play_battle(req: BattleRequest):
    """One test battle between two decks, every step recorded for the page to replay."""
    g, decks, names = await battle_decks(req)
    return (await battle.play(g, decks, names, req.seed)).to_dict()


@app.post("/api/battles/live")
async def play_live_battle(req: BattleRequest):
    """A battle you play as the first deck: the game replayed from `seed` (picked when not given) with your `choices`
    so far, up to the next one it needs (`pending`: the prompt and its options), or to the end."""
    g, decks, names = await battle_decks(req)
    seed = random.randrange(1 << 30) if req.seed is None else req.seed
    try:
        return (await battle.live(g, decks, names, seed, req.choices)).to_dict()
    except battle.BadChoice as e:
        raise HTTPException(400, str(e))


@app.post("/api/battles/many")
async def play_battles(req: BattleRequest):
    """`n` test battles (1-500) between two decks: wins, draws and the average game length."""
    g, decks, names = await battle_decks(req)
    return {"names": names, **await battle.play_many(g, decks, names, max(1, min(req.n, 500)), req.seed or 0)}


@app.get("/api/decks/{deck_id}/analysis")
def get_analysis(deck_id: int):
    """The deck's latest saved Analyze run (null if none), with `changed`: the deck's cards differ from then."""
    deck_row(deck_id)
    return latest_analysis(deck_id)


def analyses_by_cards(deck_id):
    """The deck's saved Analyze runs by the JSON of the cards they ran on; the latest run wins."""
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM deck_analyses WHERE deck_id = ? ORDER BY id", (deck_id,)).fetchall()
    return {json.dumps(json.loads(a["cards"])): {"n": a["n"], "measure": a["measure"], "average": json.loads(a["average"]),
            "method": a["method"], "created_at": a["created_at"].replace(" ", "T") + "Z"} for a in rows}


def latest_analysis(deck_id):
    with db.connect() as conn:
        a = conn.execute("SELECT * FROM deck_analyses WHERE deck_id = ? ORDER BY id DESC LIMIT 1", (deck_id,)).fetchone()
        if not a:
            return None
        now = versions.entries(conn, deck_id)
    return analysis_json(a, now)


def latest_analyses():
    """{deck id: latest_analysis(deck id)} for every deck with one, in two queries (the decks list asked per deck)."""
    with db.connect() as conn:
        rows = conn.execute("SELECT a.* FROM deck_analyses a JOIN (SELECT MAX(id) AS id FROM deck_analyses GROUP BY deck_id) "
                            "latest ON latest.id = a.id").fetchall()
        now = {}
        for r in conn.execute("SELECT deck_id, card_id, quantity FROM deck_cards ORDER BY card_id"):
            now.setdefault(r["deck_id"], []).append((r["card_id"], r["quantity"]))
    return {a["deck_id"]: analysis_json(a, now.get(a["deck_id"], [])) for a in rows}


def analysis_json(a, now):
    """A deck_analyses row for the UI; `now`, the deck's cards as versions.entries gives them, says if it changed since."""
    return {"n": a["n"], "measure": a["measure"], "average": json.loads(a["average"]), "note": a["note"] or "", "method": a["method"],
            "created_at": a["created_at"].replace(" ", "T") + "Z", "changed": [list(e) for e in now] != json.loads(a["cards"])}


@app.get("/api/decks/{deck_id}/export", response_class=PlainTextResponse)
async def export_deck(deck_id: int, checks: bool = True, download: bool = False):
    d, entries = deck_row(deck_id)
    g = game_or_404(d["game"])
    cards = await g.get_cards([cid for cid, _ in entries])
    rows = [(cards[cid], q) for cid, q in entries if cid in cards]
    result = await check_deck(g, entries) if checks else None
    text = export_text(d["name"], g.label, [(s.key, s.label) for s in g.sections], rows, result)
    if not download:
        return text
    # A file named after the deck, that Import deck reads back
    return PlainTextResponse(text, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(d['name'] or 'deck')}.txt"})


class DeckText(BaseModel):
    text: str
    game: str | None = None


@app.post("/api/decks/import")
async def import_deck(body: DeckText):
    """A new deck (a draft, as one made here) from an exported list (export_text's form; Export file saves one). Its game
    is the header's label, else `game`, else the only game installed. Card ids the game doesn't know are skipped and named."""
    name, label, entries = parse_text(body.text)
    if not entries:
        raise HTTPException(400, "No cards found: each card needs a line like '2 Card name (card-id)'")
    installed = games.games()
    g = next((x for x in installed.values() if label and label.casefold() in (x.label.casefold(), x.key.casefold())), None)
    g = g or (game_or_404(body.game) if body.game else next(iter(installed.values())) if len(installed) == 1 else None)
    if not g:
        raise HTTPException(400, f"Can't tell which game this deck is for{f' ({label!r} is not installed)' if label else ''}")
    known = await g.get_cards([cid for cid, _, _ in entries])
    with db.connect() as conn:
        cur = conn.execute("INSERT INTO decks (game, name, notes, status) VALUES (?, ?, '', 'draft')", (g.key, name or "Imported deck"))
        conn.executemany("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, ?, ?)",
                         [(cur.lastrowid, cid, q) for cid, q, _ in entries if cid in known])
    return {"id": cur.lastrowid, "name": name or "Imported deck", "game": g.key, "cards": sum(q for cid, q, _ in entries if cid in known),
            "skipped": [f"{q} {n} ({cid})" for cid, q, n in entries if cid not in known]}


class RevalidatedStatic(StaticFiles):
    """Static files the browser re-checks on every load (a 304 when unchanged), so a new build's
    app.js and style.css show up without a hard reload."""
    def file_response(self, *args, **kwargs):
        res = super().file_response(*args, **kwargs)
        res.headers["Cache-Control"] = "no-cache"
        return res


app.mount("/static", RevalidatedStatic(directory=STATIC), name="static")

# Modules: features built on the core (its API, its card dialog) that keep to their own package, router and
# static files, as a plugin would. Each has `router`, `KEY`, `STATIC` (a folder) and `ASSETS` (its files there,
# loaded on every page after the core's).
from . import lab   # noqa: E402  (imports this module's helpers)

MODULES = [lab]
for m in MODULES:
    app.include_router(m.router)
    app.mount(f"/modules/{m.KEY}", RevalidatedStatic(directory=m.STATIC), name=f"module-{m.KEY}")


@app.get("/")
def index():
    with open(os.path.join(STATIC, "index.html"), encoding="utf-8") as f:
        page = f.read()
    tags = "".join(f'  <link rel="stylesheet" href="/modules/{m.KEY}/{a}">\n' if a.endswith(".css")
                   else f'  <script src="/modules/{m.KEY}/{a}"></script>\n' for m in MODULES for a in m.ASSETS)
    return HTMLResponse(page.replace("</body>", tags + "</body>"), headers={"Cache-Control": "no-cache"})
