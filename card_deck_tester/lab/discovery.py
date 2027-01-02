"""Periodic, collection-only Deck Lab experiments and their saved comparisons."""

import asyncio
import json
import logging
import random
import statistics
import time
from contextlib import asynccontextmanager, suppress

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import battle, collection, db, game as games, main as core
from ..checks import check_deck
from ..model import deck_size
from .build import StarterLimitError, build_from_rows, resource_share, support_share

GAMES = 40
THRESHOLD = 0.9
DEFAULT_HOURS = 24
log = logging.getLogger(__name__)


def interval():
    return int(db.get_setting("discovery_hours", DEFAULT_HOURS))


def signature(rows):
    return json.dumps(sorted((c.id, q) for c, q in rows))


async def candidate(game, active, shared, rng):
    others = core.other_decks_cards(-1, game.key)
    owned = collection.owned_counts(game.key)
    available = {key: n if shared else n - sum(q for _, q, _ in others.get(key, []))
                 for key, n in owned.items()}
    if sum(max(0, n) for n in available.values()) < deck_size(game.limits):
        return None
    pool = await game.get_cards([key for key, n in available.items() if n > 0])
    starters = [c for c in pool.values() if (await game.rules_for(c)).costs]
    rng.shuffle(starters)
    with db.connect() as conn:
        seen = conn.execute("SELECT signature FROM lab_discoveries WHERE game = ? AND shared = ?", (game.key, shared))
        existing = {r["signature"] for r in seen}
    decks = [[(c, q, await game.rules_for(c)) for c, q in rows] for _, rows in active]
    existing.update(signature(rows) for _, rows in active)
    for starter in starters[:4]:
        try:
            built = await build_from_rows(game, [(starter, 1)], others, shared, resource_share(decks),
                                          support_share(decks), {}, unlimited_basics=False)
        except StarterLimitError:
            continue
        rows = built["cards"]
        if built["short"] or signature(rows) in existing or any(q > available.get(c.id, 0) for c, q in rows):
            continue
        checks = await check_deck(game, [(c.id, q) for c, q in rows])
        if not any(i["level"] == "error" for i in checks["issues"]):
            return starter, rows
    return None


async def damage(game, rows, seed):
    """Two equal batches with the same seeds for every deck, independent of card insertion order."""
    deck = [c for c, q in sorted(rows, key=lambda row: row[0].id) for _ in range(q)]
    totals = []
    for i in range(GAMES):
        table = await battle.solo(game, deck, "Labs", game.opening_hand.turn_draws, seed=seed + i)
        totals.append(sum(battle.solo_scores(table)))
        await asyncio.sleep(0)
    half = GAMES // 2
    return {"average": statistics.mean(totals),
            "batches": [statistics.mean(totals[:half]), statistics.mean(totals[half:])]}


def save_result(game, shared, starter, rows, score, benchmarks, seed):
    median = statistics.median(b["average"] for b in benchmarks)
    if score["average"] <= 0 or score["average"] < THRESHOLD * median:
        return "Below the damage target"
    result = dict(name=starter.name, image=starter.image, score=score, decks=benchmarks, median=median,
                  seed=seed, games=GAMES, turns=game.opening_hand.turn_draws,
                  cards=[dict(id=c.id, name=c.name, quantity=q, subtitle=c.subtitle) for c, q in rows])
    with db.connect() as conn:
        added = conn.execute("INSERT OR IGNORE INTO lab_discoveries (game, shared, signature, created, result) "
                             "VALUES (?, ?, ?, ?, ?)", (game.key, shared, signature(rows), int(time.time()), json.dumps(result)))
        return "New discovery" if added.rowcount else "Already discovered"


async def discover_game(game, decks, rng):
    active = []
    for deck in decks:
        _, rows = await core.deck_rows(deck["id"])
        if sum(q for _, q in rows) == deck_size(game.limits):
            active.append((deck["name"], rows))
    if not active:
        return ["Complete an active deck to start comparisons."]
    seed = rng.randrange(2**31)
    benchmarks = []
    outcomes = []
    for shared in (True, False):
        mode = "Sharing allowed" if shared else "No shared cards"
        try:
            built = await candidate(game, active, shared, rng)
            if not built:
                outcomes.append(f"{mode} · No new complete build from available copies")
                continue
            if not benchmarks:
                benchmarks = [dict(name=name, **await damage(game, rows, seed)) for name, rows in active]
            starter, rows = built
            score = await damage(game, rows, seed)
            result = save_result(game, shared, starter, rows, score, benchmarks, seed)
            if result == "Below the damage target":
                target = THRESHOLD * statistics.median(b["average"] for b in benchmarks)
                result = f"Below target of {target:.1f}" if target else "No damage dealt"
            outcomes.append(f"{mode} · {starter.name} · {score['average']:.1f} damage · {result}")
        except Exception:
            log.exception("Deck discovery failed for %s (%s)", game.key, mode)
            outcomes.append(f"{mode} · Comparison failed. See the server log.")
    return outcomes


async def discover():
    with db.connect() as conn:
        decks = conn.execute("SELECT id, name, game FROM decks WHERE status IS NULL ORDER BY game, id").fetchall()
    outcomes = []
    for key in sorted({d["game"] for d in decks}):
        game = games.get(key)
        if game and game.measure == "damage" and core.plays_solo(game):
            try:
                results = await discover_game(game, [d for d in decks if d["game"] == key], random.Random())
            except Exception:
                log.exception("Could not load active decks for %s", key)
                results = ["Could not load active decks. See the server log."]
            outcomes.extend(f"{game.label} · {result}" for result in results)
    return outcomes or ["Add an active deck for a game with solo damage analysis to start discovery."]


def schedule():
    last = json.loads(db.get_setting("discovery_last", "{}"))
    hours = interval()
    return dict(hours=hours, last=last, due=last.get("time", 0) + hours * 3600 if last else 0,
                running=bool(db.get_setting("discovery_requested", "")) or running)


running = False
wake = asyncio.Event()


async def run_due():
    """Coalesce scheduled and manual requests in the server's event loop."""
    global running
    state = schedule()
    if running or (not state["running"] and state["due"] > time.time()):
        return
    running = True
    try:
        try:
            results = await discover()
        except Exception:
            log.exception("Deck discovery failed")
            results = ["Discovery failed. See the server log."]
        db.set_setting("discovery_last", json.dumps(dict(time=int(time.time()), results=results)))
        db.set_setting("discovery_requested", "")
    finally:
        running = False


async def scheduler():
    while True:
        wake.clear()
        try:
            await run_due()
            delay = max(1, schedule()["due"] - time.time())
        except Exception:
            log.exception("Cannot schedule deck discovery")
            delay = 60
        with suppress(asyncio.TimeoutError):
            await asyncio.wait_for(wake.wait(), timeout=min(delay, 60))


@asynccontextmanager
async def lifespan(app):
    global wake
    wake = asyncio.Event()
    task = asyncio.create_task(scheduler())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


router = APIRouter(prefix="/api/labs", lifespan=lifespan)


class Frequency(BaseModel):
    hours: int = Field(strict=True, ge=1, le=24)


@router.get("/schedule")
def get_schedule():
    return schedule()


@router.put("/frequency")
async def frequency(body: Frequency):
    db.set_setting("discovery_hours", str(body.hours))
    wake.set()
    return schedule()


@router.post("/run")
async def run_now():
    if not running:
        db.set_setting("discovery_requested", "yes")
        wake.set()
    return schedule()


@router.get("/news")
def news():
    with db.connect() as conn:
        rows = conn.execute("SELECT id, game, shared, created, result, draft FROM lab_discoveries ORDER BY id DESC LIMIT 50")
        items = [dict(id=r["id"], game=r["game"], shared=bool(r["shared"]), created=r["created"],
                      draft=r["draft"], **json.loads(r["result"])) for r in rows]
    return dict(**schedule(), items=items)


@router.post("/news/{item_id}/draft")
def draft(item_id: int):
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM lab_discoveries WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Discovery not found")
        if row["draft"]:
            return {"id": row["draft"]}
        result = json.loads(row["result"])
        deck = conn.execute("INSERT INTO decks (game, name, notes, status) VALUES (?, ?, ?, 'draft')",
                            (row["game"], result["name"] + " · Labs", "Saved from Labs discoveries")).lastrowid
        conn.execute("INSERT INTO deck_tags (deck_id, tag) VALUES (?, ?)", (deck, db.LAB_TAG))
        conn.executemany("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, ?, ?)",
                         [(deck, c["id"], c["quantity"]) for c in result["cards"]])
        conn.execute("UPDATE lab_discoveries SET draft = ? WHERE id = ?", (deck, item_id))
        return {"id": deck}
