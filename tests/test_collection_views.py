"""Collection tab payloads, with an offline catalog and a pending collection change."""

import asyncio
import json

from card_deck_tester import db, game, main
from card_deck_tester.model import CardGroup, CardSort
from test_checks import QUEEN, THORN


class Garden(game.Game):
    key = "garden"
    sorts = [CardSort("power", "Power")]
    groups = [CardGroup("types", "Type")]

    def __init__(self):
        super().__init__()
        self.lookups = []

    async def get_cards(self, ids):
        self.lookups.append(set(ids))
        return {c.id: c for c, _ in (QUEEN, THORN) if c.id in ids}

    async def card_rules(self, card):
        return QUEEN[1] if card.id == QUEEN[0].id else THORN[1]


def test_collection_views(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    garden = Garden()
    monkeypatch.setattr(game, "_games", {garden.key: garden})
    queen = QUEEN[0]
    monkeypatch.setattr(queen, "attrs", {"power": 30, "types": {"Rain", "Sun"}, "extra": "details"})
    with db.connect() as conn:
        conn.executemany("""INSERT INTO collection (game, source, source_id, name, card_id, quantity, card_number)
                            VALUES ('garden','cardhub',?,'Queen',?,1,'PR-7')""",
                         [("a", queen.id), ("b", queen.id), ("c", None)])
    rows = json.loads(asyncio.run(main.get_collection("rows")).body)
    assert not garden.lookups
    assert len(rows) == 3 and all(r["card_number"] == "PR-7" for r in rows)
    assert rows[0]["card_id"] is None
    browse = json.loads(asyncio.run(main.get_collection("browse")).body)
    assert garden.lookups == [{queen.id}]
    assert browse[0]["card"] is None
    assert browse[1]["card"] == browse[2]["card"]
    assert browse[1]["card"]["attrs"] == {"power": 30, "types": ["Rain", "Sun"]}
    assert browse[1]["card"]["collection_gaps"]
    with db.connect() as conn:
        conn.execute("INSERT INTO outbox(game, card_id, name, delta) VALUES ('garden', ?, 'Thornback', 1)",
                     (THORN[0].id,))
    refreshed = json.loads(asyncio.run(main.get_collection("browse")).body)
    assert not refreshed[1]["card"]["collection_gaps"]
    assert garden.lookups[-1] == {THORN[0].id}
    assert asyncio.run(main.collection_gaps(garden, [queen])) == {queen.id: []}
    assert asyncio.run(main.get_collection())[1]["card"]["attrs"]["extra"] == "details"
