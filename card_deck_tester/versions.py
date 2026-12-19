"""Deck history: a copy of a deck is saved before each change, so any earlier state can be restored.
Edits close together are one change: an edit saves a copy only if the last copy isn't an edit from
the last few minutes. Syncs, restores and pushes always save one."""

import json

from . import db

GROUP_MINUTES = 5
REASONS = {
    "edit": "Before edits",
    "sync": "Before a sync from card-hub replaced it",
    "restore": "Before restoring an earlier version",
    "push": "Pushed to card-hub",
}


def entries(conn, deck_id):
    return [(r["card_id"], r["quantity"]) for r in conn.execute(
        "SELECT card_id, quantity FROM deck_cards WHERE deck_id = ? ORDER BY card_id", (deck_id,))]


def snapshot(conn, deck_id, reason):
    """Save the deck as it is now. Call it before changing the deck."""
    last = conn.execute("SELECT reason, name, notes, cards, created_at >= datetime('now', ?) AS recent FROM deck_versions "
                        "WHERE deck_id = ? ORDER BY id DESC LIMIT 1", (f"-{GROUP_MINUTES} minutes", deck_id)).fetchone()
    if reason == "edit" and last and last["reason"] == "edit" and last["recent"]:
        return
    d = conn.execute("SELECT name, notes FROM decks WHERE id = ?", (deck_id,)).fetchone()
    if not d:
        return
    cards = json.dumps(entries(conn, deck_id))
    if reason in ("sync", "restore") and last and (last["name"], last["notes"], last["cards"]) == (d["name"], d["notes"], cards):
        return      # same as the last copy (an edit always gets its own, so its group starts in the right place)
    conn.execute("INSERT INTO deck_versions (deck_id, reason, name, notes, cards) VALUES (?, ?, ?, ?, ?)",
                 (deck_id, reason, d["name"], d["notes"], cards))


def save(deck_id, reason):
    with db.connect() as conn:
        snapshot(conn, deck_id, reason)


def history(deck_id):
    """-> [{id, reason, label, name, created_at, cards: [[id, qty]]}], newest first."""
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM deck_versions WHERE deck_id = ? ORDER BY id DESC", (deck_id,)).fetchall()
    return [{"id": r["id"], "reason": r["reason"], "label": REASONS.get(r["reason"], r["reason"]), "name": r["name"],
             "created_at": r["created_at"].replace(" ", "T") + "Z", "cards": json.loads(r["cards"])} for r in rows]


def restore(deck_id, version_id):
    with db.connect() as conn:
        v = conn.execute("SELECT * FROM deck_versions WHERE id = ? AND deck_id = ?", (version_id, deck_id)).fetchone()
        if not v:
            raise LookupError("version not found")
        snapshot(conn, deck_id, "restore")
        conn.execute("UPDATE decks SET name = ?, notes = ?, updated_at = datetime('now') WHERE id = ?", (v["name"], v["notes"], deck_id))
        conn.execute("DELETE FROM deck_cards WHERE deck_id = ?", (deck_id,))
        conn.executemany("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, ?, ?)",
                         [(deck_id, cid, q) for cid, q in json.loads(v["cards"])])


def diff(old, new):
    """[(card id, change)] from card list `old` to `new` ([[id, qty]]), e.g. [("a", 2), ("b", -1)]."""
    o, n = dict(map(tuple, old)), dict(map(tuple, new))
    return sorted(((cid, n.get(cid, 0) - o.get(cid, 0)) for cid in set(o) | set(n) if n.get(cid, 0) != o.get(cid, 0)),
                  key=lambda x: (-x[1], x[0]))
