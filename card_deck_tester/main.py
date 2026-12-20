import asyncio
import json
import os
from datetime import datetime, timezone
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import battle, collection, db, game as games, versions
from .checks import card_leads_to, check_deck, collection_gaps, trial_line
from .export import export_text
from .hand import draw_opening_hand
from .model import TurnNotes

STATIC = os.path.join(os.path.dirname(__file__), "static")

app = FastAPI(title="Card Deck Tester")
db.init()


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
             "unpaid_label": g.unpaid_label, "variant_word": g.variant_word, "battles": bool(g.battle_zones),
             "measure": g.measure, "solo": plays_solo(g)}
            for g in games.games().values()]


@app.get("/api/plugins")
def list_plugins():
    out = []
    for p in games.plugins():
        g = games.get(p.get("game"))
        out.append({**p, "label": g.label if g else None, "cardhub_game": g.cardhub_game if g else None})
    return {"plugins": out, "unclaimed": collection.unclaimed_games()}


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
    return d


# --- Settings / collection -------------------------------------------------------------

class Settings(BaseModel):
    cardhub_url: str | None = None
    cardhub_token: str | None = None


@app.get("/api/settings")
def get_settings():
    url, token = collection.cardhub_config()
    return {"cardhub_url": url, "cardhub_token_set": bool(token)}


@app.put("/api/settings")
def put_settings(s: Settings):
    if s.cardhub_url is not None:
        db.set_setting("cardhub_url", s.cardhub_url.strip())
    if s.cardhub_token:
        db.set_setting("cardhub_token", s.cardhub_token.strip())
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


async def run_sync(what):
    try:
        result = {"ok": True, "what": what, **await collection.sync_cardhub(
            lambda **kw: SYNC.update(kw), cards=what != "decks", decks=what != "cards")}
    except (ValueError, PermissionError) as e:
        result = {"ok": False, "what": what, "error": str(e)}
    except Exception as e:  # network errors etc. - show them in the UI
        result = {"ok": False, "what": what, "error": f"card-hub sync failed: {e}"}
    result["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    db.set_setting("last_sync", json.dumps(result))
    SYNC.update(running=False, what="", phase="", done=0, total=0)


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


@app.get("/api/collection")
async def get_collection():
    rows = collection.rows()
    by_game = {}
    for r in rows:
        if r["card_id"]:
            by_game.setdefault(r["game"], []).append(r["card_id"])
    cards = {}
    for key, ids in by_game.items():
        g = games.get(key)
        if g:
            cards[key] = await g.get_cards(ids)
    gaps = {key: await collection_gaps(games.get(key), list(cs.values())) for key, cs in cards.items()}
    for r in rows:
        c = cards.get(r["game"], {}).get(r["card_id"])
        r["card"] = {**card_json(c), "collection_gaps": gaps[r["game"]][c.id]} if c else None
    return rows


class ManualCard(BaseModel):
    game: str
    card_id: str
    quantity: int = 1


@app.post("/api/collection")
async def add_to_collection(m: ManualCard):
    try:
        await collection.add_manual(game_or_404(m.game), m.card_id, m.quantity)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return {"ok": True}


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
    """Each deck with its card count and latest saved analysis (null if none)."""
    with db.connect() as conn:
        rows = [dict(r) for r in conn.execute(
            """SELECT d.*, COALESCE(SUM(dc.quantity), 0) AS card_count FROM decks d
               LEFT JOIN deck_cards dc ON dc.deck_id = d.id GROUP BY d.id ORDER BY d.updated_at DESC""")]
    return [{**d, "analysis": latest_analysis(d["id"])} for d in rows]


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
def update_deck(deck_id: int, d: DeckIn):
    deck_row(deck_id)
    with db.connect() as conn:
        versions.snapshot(conn, deck_id, "edit")
        conn.execute("UPDATE decks SET name = ?, notes = ?, updated_at = datetime('now') WHERE id = ?",
                     (d.name, d.notes, deck_id))
    return {"ok": True}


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


@app.delete("/api/decks/{deck_id}")
def delete_deck(deck_id: int):
    d, _ = deck_row(deck_id)
    with db.connect() as conn:
        if d["source"] and d["source_id"]:     # the source keeps its deck; just stop importing it
            conn.execute("INSERT OR IGNORE INTO dropped_decks (source, source_id, name) VALUES (?, ?, ?)",
                         (d["source"], d["source_id"], d["name"]))
        conn.execute("DELETE FROM decks WHERE id = ?", (deck_id,))
    return {"ok": True}


@app.put("/api/decks/{deck_id}/cards")
async def set_deck_card(deck_id: int, dc: DeckCard):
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
def restore_version(deck_id: int, version_id: int):
    deck_row(deck_id)
    try:
        versions.restore(deck_id, version_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return {"ok": True}


class Push(BaseModel):
    force: bool = False


@app.post("/api/decks/{deck_id}/push")
async def push_deck(deck_id: int, p: Push):
    d, _ = deck_row(deck_id)
    try:
        return await collection.push_deck(game_or_404(d["game"]), deck_id, p.force)
    except collection.PushConflict as e:
        raise HTTPException(409, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except (LookupError, ValueError) as e:
        raise HTTPException(400, str(e))
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Couldn't reach card-hub: {e}")


@app.get("/api/decks/{deck_id}/validate")
async def validate(deck_id: int):
    d, entries = deck_row(deck_id)
    return await check_deck(game_or_404(d["game"]), entries, other_decks_cards(deck_id, d["game"]))


def other_decks_cards(deck_id, game):
    """{card id: [(deck name, qty, deck id)]} over the game's other active decks (drafts don't use up copies)."""
    others = {}
    with db.connect() as conn:
        for r in conn.execute("""SELECT dc.card_id, dc.quantity, d.name, d.id FROM deck_cards dc JOIN decks d ON d.id = dc.deck_id
                                 WHERE d.game = ? AND d.id != ? AND d.status IS NULL ORDER BY d.name""", (game, deck_id)):
            others.setdefault(r["card_id"], []).append((r["name"], r["quantity"], r["id"]))
    return others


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


@app.post("/api/battles/many")
async def play_battles(req: BattleRequest):
    """`n` test battles (1-500) between two decks: wins, draws and the average game length."""
    g, decks, names = await battle_decks(req)
    return {"names": names, **await battle.play_many(g, decks, names, max(1, min(req.n, 500)), req.seed or 0)}


TRIAL_TURNS = 10   # a trial charts the deck's score on its first this many turns


class TrialRequest(BaseModel):
    card_id: str               # the card on trial
    opponent: int | None = None   # the deck it battles; None = every other legal deck of the game, in turn
    opponents: list[int] | None = None   # with opponent None: these decks in turn (a baseline's `opponents`)
    n: int = 10                # games per swap (1-200)
    out: str | None = None     # the deck card one copy of which it replaces; None = the deck as it is
    outs: list[str] | None = None   # instead of `out`: deck cards taken out, one copy per entry
    ins: list[str] | None = None    # with `outs`: the cards put in (default the card); [] = just take them out
    seed: int = 0              # games use seeds seed..seed+n-1 (a recheck of the best swaps uses fresh ones)


@app.post("/api/decks/{deck_id}/trial")
async def trial(deck_id: int, req: TrialRequest):
    """Trial a card in a deck: `n` test battles with one copy of `out` swapped for the card (or, with no `out`, the
    deck as it is, to compare with). Against `opponent`, or with none, against every other deck of the game whose
    checks pass, one per game in turn, starting over as needed (`opponents`, returned, then fixes that list for
    the swaps). With `outs`, one copy of each of those comes out and `ins` go in (a line: the card and what it needs;
    none: how much the deck misses a card). Every swap uses seeds seed..seed+n-1 (not the same games: one card
    changed changes every shuffle). `played_in`: {card id: the games in which it was played} for the cards put in
    (the deck as it is: the card's `line`). `line` (the deck as it is only): the card and the pieces a trial brings
    so it can be played (`checks.trial_line`). -> wins, draws, average game length, `by_turn` (the
    deck's average score on each of its first TRIAL_TURNS turns, the game's `measure`), the `card`, `swaps`: the
    deck's other cards, each a swap to try, and with several opponents `opponents` [{id, name}] and
    `per_opponent` [[wins, games]] in the same order."""
    g, rows = await deck_rows(deck_id)
    if not g.battle_zones:
        raise HTTPException(400, f"{g.label} has no test battles yet")
    card = (await g.get_cards([req.card_id])).get(req.card_id)
    if not card:
        raise HTTPException(404, "card not found")
    deck = [c for c, q in rows for _ in range(q)]
    line = None if req.outs is not None or req.out is not None else await trial_line(g, deck, card)
    outs = req.outs if req.outs is not None else [req.out] if req.out is not None else []
    ins = [card.id] if req.ins is None and outs else req.ins or []
    for cid in outs:
        k = next((i for i, c in enumerate(deck) if c.id == cid), None)
        if k is None:
            raise HTTPException(400, "that card isn't in the deck")
        del deck[k]
    extra = await g.get_cards(ins)
    if any(cid not in extra for cid in ins):
        raise HTTPException(404, "card not found")
    deck += [extra[cid] for cid in ins]
    watch = list(dict.fromkeys(ins or [x.id for x in line or [card]]))
    d = deck_row(deck_id)[0]
    n = max(1, min(req.n, 200))
    if req.opponent is not None:
        g2, opp_rows = await deck_rows(req.opponent)
        if g.key != g2.key:
            raise HTTPException(400, "both decks must be for the same game")
        o = deck_row(req.opponent)[0]
        names = [d["name"], o["name"] if req.opponent != deck_id else f"{o['name']} (copy)"]
        out = await battle.play_many(g, [deck, [c for c, q in opp_rows for _ in range(q)]], names, n, req.seed,
                                     by_turn=TRIAL_TURNS, watch=watch)
    else:
        ids = req.opponents if req.opponents is not None else await legal_opponents(deck_id, d["game"])
        if not ids:
            raise HTTPException(400, "No other deck of this game passes its checks yet, so there's no one to play.")
        rotation, listed = [], []
        for i in ids:
            o = deck_row(i)[0]
            if o["game"] != g.key:
                raise HTTPException(400, "both decks must be for the same game")
            rotation.append(([c for c, q in (await deck_rows(i))[1] for _ in range(q)], o["name"]))
            listed.append({"id": i, "name": o["name"]})
        out = await battle.play_many(g, [deck, None], [d["name"], None], n, req.seed, by_turn=TRIAL_TURNS,
                                     rotation=rotation, watch=watch)
        out["opponents"] = listed
    brief = lambda c: {"id": c.id, "name": c.name, "image": c.image}
    out["measure"], out["card"] = g.measure, brief(card)
    out["swaps"] = [{**brief(c), "qty": q} for c, q in rows if c.id != card.id]
    if line is not None:
        out["line"] = [brief(c) for c in line]
    return out


@app.get("/api/decks/{deck_id}/trial-line")
async def get_trial_line(deck_id: int, card_id: str):
    """The cards a trial of `card_id` in the deck brings in: [card] alone, or the pieces it needs first, then it."""
    g, rows = await deck_rows(deck_id)
    card = (await g.get_cards([card_id])).get(card_id)
    if not card:
        raise HTTPException(404, "card not found")
    line = await trial_line(g, [c for c, q in rows for _ in range(q)], card)
    return [{"id": c.id, "name": c.name, "image": c.image} for c in line]


async def legal_opponents(deck_id, game):
    """The game's other decks whose checks pass (no errors), by name."""
    with db.connect() as conn:
        others = conn.execute("SELECT id FROM decks WHERE game = ? AND id != ? ORDER BY name", (game, deck_id)).fetchall()
    return [r["id"] for r in others if (await validate(r["id"]))["ok"]]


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
    return {"n": a["n"], "measure": a["measure"], "average": json.loads(a["average"]), "note": a["note"] or "", "method": a["method"],
            "created_at": a["created_at"].replace(" ", "T") + "Z", "changed": [list(e) for e in now] != json.loads(a["cards"])}


@app.get("/api/decks/{deck_id}/export", response_class=PlainTextResponse)
async def export_deck(deck_id: int, checks: bool = True):
    d, entries = deck_row(deck_id)
    g = game_or_404(d["game"])
    cards = await g.get_cards([cid for cid, _ in entries])
    rows = [(cards[cid], q) for cid, q in entries if cid in cards]
    result = await check_deck(g, entries) if checks else None
    return export_text(d["name"], g.label, [(s.key, s.label) for s in g.sections], rows, result)


class RevalidatedStatic(StaticFiles):
    """Static files the browser re-checks on every load (a 304 when unchanged), so a new build's
    app.js and style.css show up without a hard reload."""
    def file_response(self, *args, **kwargs):
        res = super().file_response(*args, **kwargs)
        res.headers["Cache-Control"] = "no-cache"
        return res


app.mount("/static", RevalidatedStatic(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC, "index.html"), headers={"Cache-Control": "no-cache"})
