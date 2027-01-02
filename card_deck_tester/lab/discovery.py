"""Periodic, collection-only Deck Lab experiments and their saved comparisons."""

import asyncio
import json
import logging
import random
import statistics
import time
from collections import Counter
from contextlib import asynccontextmanager, suppress

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import battle, collection, db, game as games, main as core
from ..checks import check_deck
from ..model import deck_size
from .build import StarterLimitError, build_from_rows, resource_share, support_share

GAMES = 40
THRESHOLD = 0.9
TYPE_OVERLAP = 0.75
DEFAULT_HOURS = 24
log = logging.getLogger(__name__)


def interval():
    return int(db.get_setting("discovery_hours", DEFAULT_HOURS))


def signature(rows):
    return json.dumps(sorted((c.id, q) for c, q in rows))


async def candidate(game, active, shared, rng, seed_id=None):
    others = core.other_decks_cards(-1, game.key)
    owned = collection.owned_counts(game.key)
    available = {key: n if shared else n - sum(q for _, q, _ in others.get(key, []))
                 for key, n in owned.items()}
    if sum(max(0, n) for n in available.values()) < deck_size(game.limits):
        return None
    if seed_id is not None:
        if available.get(seed_id, 0) < 1:
            return None
        starters = [(await game.get_cards([seed_id]))[seed_id]]
    else:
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


def type_mix(game, rows):
    """A multitype creature contributes one share in total per copy."""
    counts = Counter()
    for card, quantity in rows:
        kinds = game.card_kinds(card)
        if kinds is None:
            continue
        types = card.attrs.get("type_names") or kinds
        for kind in types:
            counts[kind] += quantity / len(types)
    total = sum(counts.values())
    return {kind: amount / total for kind, amount in counts.most_common()} if total else {}


def type_matches(mix, benchmarks):
    matches = []
    for deck in benchmarks:
        overlap = sum(min(fraction, deck.get("types", {}).get(kind, 0)) for kind, fraction in mix.items())
        if round(overlap, 10) >= TYPE_OVERLAP:
            matches.append(dict(name=deck["name"], average=deck["average"], overlap=round(100 * overlap)))
    return sorted(matches, key=lambda match: match["average"], reverse=True)


def borrowed_copies(game, rows):
    owned = collection.owned_counts(game.key)
    reserved = core.other_decks_cards(-1, game.key)
    total = 0
    for card, quantity in rows:
        used = sum(n for _, n, _ in reserved.get(card.id, []))
        spare = max(0, owned.get(card.id, 0) - used)
        total += max(0, quantity - spare)
    return total


def save_result(game, shared, starter, rows, score, benchmarks, seed):
    median = statistics.median(b["average"] for b in benchmarks)
    mix = type_mix(game, rows)
    matches = type_matches(mix, benchmarks)
    type_win = bool(matches and score["average"] > matches[0]["average"])
    if score["average"] <= 0 or (score["average"] < THRESHOLD * median and not type_win):
        return "Below the damage target"
    result = dict(name=starter.name, image=starter.image, score=score, decks=benchmarks, median=median,
                  types=mix, matches=matches, type_win=type_win, borrowed=borrowed_copies(game, rows) if shared else 0,
                  seed=seed, games=GAMES, turns=game.opening_hand.turn_draws,
                  cards=[dict(id=c.id, name=c.name, quantity=q, subtitle=c.subtitle) for c, q in rows])
    with db.connect() as conn:
        added = conn.execute("INSERT OR IGNORE INTO lab_discoveries (game, shared, signature, created, result) "
                             "VALUES (?, ?, ?, ?, ?)", (game.key, shared, signature(rows), int(time.time()), json.dumps(result)))
        if not added.rowcount:
            return "Already discovered"
        return "New discovery · Best in type comparison" if type_win else "New discovery"


async def discover_game(game, decks, rng, seed_id=None):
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
            built = await candidate(game, active, shared, rng, seed_id)
            if not built:
                outcomes.append(f"{mode} · No new complete build from available copies")
                continue
            if not benchmarks:
                benchmarks = [dict(name=name, types=type_mix(game, rows), **await damage(game, rows, seed))
                              for name, rows in active]
            starter, rows = built
            score = await damage(game, rows, seed)
            result = save_result(game, shared, starter, rows, score, benchmarks, seed)
            if result == "Below the damage target":
                target = THRESHOLD * statistics.median(b["average"] for b in benchmarks)
                result = f"Below target of {target:.1f}" if target else "No damage dealt"
            outcomes.append(f"{mode} · {starter.name} · {score['average']:.1f} damage · {result}")
        except Exception:
            if seed_id is not None:
                raise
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


def track_additions():
    """Compare effective ownership, including pending edits, once per collection change."""
    for game in games.games().values():
        if getattr(game, "measure", None) != "damage" or not core.plays_solo(game):
            continue
        key = f"lab_owned:{game.key}"
        counts = collection.owned_counts(game.key)
        previous = json.loads(db.get_setting(key, "null"))
        if previous == counts:
            continue
        added = [cid for cid, n in counts.items() if previous is not None and n > previous.get(cid, 0)]
        removed = [cid for cid in previous or {} if not counts.get(cid)]
        with db.connect() as conn:
            conn.executemany("DELETE FROM lab_seeds WHERE game = ? AND card_id = ?", [(game.key, cid) for cid in removed])
            conn.executemany("INSERT INTO lab_seeds(game, card_id) VALUES (?, ?) "
                             "ON CONFLICT(game, card_id) DO UPDATE SET retry_after = 0",
                             [(game.key, cid) for cid in added])
            conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)", (key, json.dumps(counts)))


def next_seed():
    with db.connect() as conn:
        pending = conn.execute("SELECT * FROM lab_seeds WHERE id IN "
                               "(SELECT MIN(id) FROM lab_seeds WHERE retry_after <= ? GROUP BY game) ORDER BY id",
                               (int(time.time()),))
        for row in pending:
            game = games.get(row["game"])
            if not game:
                continue
            decks = conn.execute("SELECT d.id, d.name FROM decks d JOIN deck_cards c ON c.deck_id = d.id "
                                 "WHERE d.game = ? AND d.status IS NULL GROUP BY d.id HAVING SUM(c.quantity) = ? "
                                 "ORDER BY d.id", (game.key, deck_size(game.limits))).fetchall()
            if decks:
                return game, row, decks
    return None


async def try_seed():
    global running
    if running or not (job := next_seed()):
        return False
    game, row, decks = job
    running = True
    try:
        results = await discover_game(game, decks, random.Random(), row["card_id"])
        db.set_setting("lab_last_seed", json.dumps(dict(card=row["card_id"], time=int(time.time()), results=results)))
        with db.connect() as conn:
            conn.execute("DELETE FROM lab_seeds WHERE id = ?", (row["id"],))
    except Exception:
        log.exception("Failed to trial %s in %s", row["card_id"], game.key)
        with db.connect() as conn:
            conn.execute("UPDATE lab_seeds SET retry_after = ? WHERE id = ?", (int(time.time()) + 300, row["id"]))
    finally:
        running = False
    return True


def schedule():
    last = json.loads(db.get_setting("discovery_last", "{}"))
    with db.connect() as conn:
        pending = conn.execute("SELECT count(*) FROM lab_seeds").fetchone()[0]
    hours = interval()
    return dict(hours=hours, last=last, pending=pending, seed=json.loads(db.get_setting("lab_last_seed", "{}")),
                due=last.get("time", 0) + hours * 3600 if last else 0,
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
    version = None
    while True:
        wake.clear()
        try:
            current = db.data_version()
            if current != version:
                track_additions()
                version = current
            await run_due()
            delay = 1 if await try_seed() else 10
        except Exception:
            log.exception("Cannot schedule deck discovery")
            delay = 60
        with suppress(asyncio.TimeoutError):
            await asyncio.wait_for(wake.wait(), timeout=delay)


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


@router.get("/alerts")
def alerts(after: int | None = None):
    """An omitted cursor establishes the baseline without replaying earlier discoveries."""
    with db.connect() as conn:
        latest = conn.execute("SELECT COALESCE(MAX(id), 0) FROM lab_discoveries").fetchone()[0]
        if after is None or after >= latest:
            return {"latest": latest, "items": []}
        rows = conn.execute("SELECT id, shared, result FROM lab_discoveries WHERE id > ? AND id <= ? ORDER BY id",
                            (after, latest))
        items = []
        for row in rows:
            result = json.loads(row["result"])
            items.append(dict(id=row["id"], name=result["name"], shared=bool(row["shared"]),
                              average=result["score"]["average"], type_win=result.get("type_win", False)))
    return {"latest": latest, "items": items}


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
