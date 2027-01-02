"""Persistent Labs ratings. Each new list plays a bounded series of distinct opponents."""

import asyncio
import json
import logging
import time
from collections import Counter, defaultdict
from dataclasses import dataclass

from .. import battle, db, game as games

PER_SEAT = 10
PLACEMENTS = 20
PAGE_SIZE = 50
log = logging.getLogger(__name__)


@dataclass
class Rating:
    elo: float = 1500
    wins: int = 0
    losses: int = 0
    draws: int = 0
    opponents: int = 0

    def update(self, delta, wins, losses, draws):
        self.elo += delta
        self.wins += wins
        self.losses += losses
        self.draws += draws
        self.opponents += 1

    def retired(self):
        games = self.wins + self.losses + self.draws
        return (self.opponents >= PLACEMENTS and self.elo < 1400
                and self.wins + self.draws / 2 < .35 * games)


def rate(a, b, first_wins, second_wins, draws):
    """One Elo update per mirrored series, scoring draws as half a win."""
    expected = 1 / (1 + 10 ** ((b.elo - a.elo) / 400))
    actual = (first_wins + draws / 2) / (first_wins + second_wins + draws)
    delta = 32 * (actual - expected)
    a.update(delta, first_wins, second_wins, draws)
    b.update(-delta, second_wins, first_wins, draws)


def save_rating(conn, key, rating):
    conn.execute("""UPDATE lab_ratings SET elo=?, wins=?, losses=?, draws=?, opponents=?, retired=?,
                    remaining=CASE WHEN ? THEN 0 ELSE remaining END WHERE id=?""",
                 (rating.elo, rating.wins, rating.losses, rating.draws, rating.opponents,
                  rating.retired(), rating.retired(), key))
    if rating.retired():
        conn.execute("DELETE FROM lab_matchups WHERE draws IS NULL AND (first_id=? OR second_id=?)", (key, key))


def migrate(conn):
    """Replay saved results once in original queue order. Only obsolete unplayed fixtures are discarded."""
    if conn.execute("SELECT 1 FROM settings WHERE key='lab_elo_v1'").fetchone():
        return
    conn.execute("DELETE FROM lab_matchups WHERE draws IS NULL")
    ratings = defaultdict(Rating)
    played = Counter()
    for a, b, wins, losses, draws in conn.execute("""
        SELECT first_id, second_id, first_wins, second_wins, draws FROM lab_matchups
        ORDER BY second_id, first_id
    """):
        rate(ratings[a], ratings[b], wins, losses, draws)
        played[b] += 1
    counts = Counter()
    for key, game in conn.execute("""
        SELECT MIN(id), game FROM lab_discoveries GROUP BY game, signature ORDER BY MIN(id)
    """):
        remaining = max(0, min(PLACEMENTS, counts[game]) - played[key])
        conn.execute("INSERT INTO lab_ratings(id,game,remaining) VALUES (?,?,?)", (key, game, remaining))
        rating = ratings[key]
        save_rating(conn, key, rating)
        if not rating.retired():
            counts[game] += 1
    conn.execute("INSERT INTO settings(key,value) VALUES ('lab_elo_v1','1')")


def enqueue(conn, new_id=None):
    migrate(conn)
    if new_id is None:
        return
    conn.execute("""
        INSERT OR IGNORE INTO lab_ratings(id,game,remaining)
        SELECT d.id, d.game, MIN(?, (SELECT COUNT(*) FROM lab_ratings r WHERE r.game=d.game AND NOT r.retired))
        FROM lab_discoveries d WHERE d.id=? AND NOT EXISTS (
            SELECT 1 FROM lab_discoveries earlier
            WHERE earlier.game=d.game AND earlier.signature=d.signature AND earlier.id<d.id)
    """, (PLACEMENTS, new_id))


def schedule_pair(conn):
    """Choose with the current rating after each series. Every fifth pick aims 150 points higher."""
    while True:
        deck = conn.execute("SELECT id,game,elo,remaining,opponents FROM lab_ratings WHERE remaining>0 ORDER BY id LIMIT 1").fetchone()
        if not deck:
            return None
        key = deck["id"]
        target = deck["elo"] + (150 if deck["opponents"] % 5 == 4 else 0)
        rival = conn.execute("""
            SELECT r.id FROM lab_ratings r WHERE r.game=? AND r.id<? AND NOT r.retired
            AND NOT EXISTS (SELECT 1 FROM lab_matchups m WHERE m.first_id=r.id AND m.second_id=?)
            ORDER BY ABS(r.elo - ?), r.opponents, r.id LIMIT 1
        """, (deck["game"], key, key, target)).fetchone()
        if rival:
            conn.execute("INSERT INTO lab_matchups(first_id,second_id) VALUES (?,?)", (rival["id"], key))
            conn.execute("UPDATE lab_ratings SET remaining=remaining-1 WHERE id=?", (key,))
            return rival["id"], key
        conn.execute("UPDATE lab_ratings SET remaining=0 WHERE id=?", (key,))


def complete(conn, pair, record):
    updated = conn.execute("""UPDATE lab_matchups SET first_wins=?, second_wins=?, draws=?, retry_after=0
                              WHERE first_id=? AND second_id=? AND draws IS NULL""", (*record, *pair))
    if not updated.rowcount:
        return
    ratings = [Rating(**dict(conn.execute("""
        SELECT elo,wins,losses,draws,opponents FROM lab_ratings WHERE id=?
    """, (key,)).fetchone())) for key in pair]
    rate(*ratings, *record)
    for key, rating in zip(pair, ratings):
        save_rating(conn, key, rating)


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
            pair = schedule_pair(conn)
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
            complete(conn, pair, record)
    return True


def initialize():
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        migrate(conn)


async def run():
    backfill = True
    while True:
        try:
            if backfill:
                await asyncio.to_thread(initialize)
                backfill = False
            delay = 1 if await play_next() else 5
        except Exception:
            log.exception("Cannot run Labs standings")
            delay = 30
        await asyncio.sleep(delay)


def feed(order, page):
    with db.connect() as conn:
        conn.execute("BEGIN")
        played, remaining = conn.execute("""
            SELECT COALESCE(SUM(opponents),0)/2, COALESCE(SUM(remaining),0) FROM lab_ratings
        """).fetchone()
        pending, deferred = conn.execute("""
            SELECT COUNT(*), COUNT(CASE WHEN retry_after > ? THEN 1 END) FROM lab_matchups WHERE draws IS NULL
        """, (int(time.time()),)).fetchone()
        progress = dict(played=played, total=played + remaining + pending, deferred=deferred)
        entries = conn.execute("""
            WITH decks AS (
                SELECT id, MIN(id) OVER (PARTITION BY game, signature) AS representative FROM lab_discoveries
            )
            SELECT d.id, r.elo, r.wins, r.losses, r.draws, r.opponents, r.retired FROM decks d
            LEFT JOIN lab_ratings r ON r.id=d.representative
            ORDER BY d.id DESC
        """).fetchall()
        archived = sum(bool(entry["retired"]) for entry in entries)
        entries = [r for r in entries if bool(r["retired"]) == (order == "archive")]
        if order == "ranked":
            entries.sort(key=lambda r: (r["elo"], r["opponents"]) if r["opponents"] else (-1, 0), reverse=True)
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
            record = dict(entry) if entry["opponents"] else None
            if record:
                record.pop("id")
                n = record["wins"] + record["losses"] + record["draws"]
                record["score"] = (record["wins"] + record["draws"] / 2) / n
            items.append(dict(id=r["id"], game=r["game"], shared=bool(r["shared"]), created=r["created"],
                              draft=r["draft"], record=record, **json.loads(r["result"])))
    return dict(items=items, standings=progress, page=page, pages=pages, archived=archived)
