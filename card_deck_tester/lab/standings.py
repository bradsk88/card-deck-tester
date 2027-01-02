"""Round-robin battles between distinct Labs deck snapshots, independent of active decks."""

import asyncio
import json
import logging
import time

from .. import battle, db, game as games

PER_SEAT = 10
PAGE_SIZE = 50
log = logging.getLogger(__name__)


def enqueue(conn, new_id=None):
    """The first discovery of a list represents both sharing modes."""
    conn.execute("""
        WITH decks AS (
            SELECT game, MIN(id) AS id FROM lab_discoveries GROUP BY game, signature
        )
        INSERT OR IGNORE INTO lab_matchups (first_id, second_id)
        SELECT a.id, b.id FROM decks a JOIN decks b ON a.game=b.game AND a.id<b.id
        WHERE :new_id IS NULL OR b.id=:new_id
    """, {"new_id": new_id})


async def series(first, second):
    game = games.get(first["game"])
    if not game:
        raise ValueError("Game plugin unavailable")
    entries = [json.loads(row["result"]) for row in (first, second)]
    cards = await game.get_cards(list({c["id"] for entry in entries for c in entry["cards"]}))
    decks = [[cards[c["id"]] for c in entry["cards"] for _ in range(c["quantity"])] for entry in entries]
    names = [entry["name"] for entry in entries]
    seed = (first["id"] << 32) + second["id"]
    forward = await battle.play_many(game, decks, names, PER_SEAT, seed)
    await asyncio.sleep(0)
    reverse = await battle.play_many(game, decks[::-1], names[::-1], PER_SEAT, seed)
    return (forward["wins"][0] + reverse["wins"][1], forward["wins"][1] + reverse["wins"][0],
            forward["draws"] + reverse["draws"])


async def play_next():
    with db.connect() as conn:
        pair = conn.execute("""
            SELECT first_id, second_id FROM lab_matchups
            WHERE draws IS NULL AND retry_after <= ?
            ORDER BY retry_after, second_id, first_id LIMIT 1
        """, (int(time.time()),)).fetchone()
        if not pair:
            return False
        rows = conn.execute("SELECT id, game, result FROM lab_discoveries WHERE id IN (?, ?) ORDER BY id",
                            tuple(pair)).fetchall()
    try:
        record = await series(*rows)
    except Exception:
        log.exception("Labs matchup %s vs %s deferred", *pair)
        with db.connect() as conn:
            conn.execute("UPDATE lab_matchups SET retry_after=? WHERE first_id=? AND second_id=?",
                         (int(time.time()) + 3600, *pair))
    else:
        with db.connect() as conn:
            conn.execute("""UPDATE lab_matchups SET first_wins=?, second_wins=?, draws=?, retry_after=0
                            WHERE first_id=? AND second_id=?""", (*record, *pair))
    return True


async def run():
    backfill = True
    while True:
        try:
            if backfill:
                with db.connect() as conn:
                    enqueue(conn)
                backfill = False
            delay = 1 if await play_next() else 5
        except Exception:
            log.exception("Cannot run Labs standings")
            delay = 30
        await asyncio.sleep(delay)


def feed(order, page):
    with db.connect() as conn:
        conn.execute("BEGIN")
        stats = conn.execute("""
            WITH results AS (
                SELECT first_id AS id, first_wins AS wins, second_wins AS losses, draws FROM lab_matchups
                UNION ALL
                SELECT second_id, second_wins, first_wins, draws FROM lab_matchups
            )
            SELECT id, SUM(wins) wins, SUM(losses) losses, SUM(draws) draws, COUNT(draws) opponents
            FROM results WHERE draws IS NOT NULL GROUP BY id
        """)
        records = {r["id"]: dict(r) for r in stats}
        progress = conn.execute("""SELECT COUNT(*) total, COUNT(draws) played,
                                   COUNT(CASE WHEN retry_after > ? THEN 1 END) deferred FROM lab_matchups""",
                                (int(time.time()),)).fetchone()
        entries = conn.execute("""SELECT id, MIN(id) OVER (PARTITION BY game, signature) AS representative
                                  FROM lab_discoveries ORDER BY id DESC""").fetchall()
        for record in records.values():
            n = record["wins"] + record["losses"] + record["draws"]
            record["score"] = (record["wins"] + record["draws"] / 2) / n
        if order == "ranked":
            def ranking(entry):
                record = records.get(entry["representative"])
                return (record["score"], record["opponents"]) if record else (-1, 0)
            entries.sort(key=ranking, reverse=True)
        pages = max(1, (len(entries) + PAGE_SIZE - 1) // PAGE_SIZE)
        page = max(1, min(page, pages))
        visible = entries[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]
        ids = [entry["id"] for entry in visible]
        rows = conn.execute("SELECT * FROM lab_discoveries WHERE id IN (SELECT value FROM json_each(?))",
                            (json.dumps(ids),))
        details = {r["id"]: r for r in rows}
        items = []
        for entry in visible:
            r = details[entry["id"]]
            items.append(dict(id=r["id"], game=r["game"], shared=bool(r["shared"]), created=r["created"],
                              draft=r["draft"], record=records.get(entry["representative"]), **json.loads(r["result"])))
    return dict(items=items, standings=dict(progress), page=page, pages=pages)
