"""Analyze runs are saved on the deck; the latest comes back with `changed` once the deck's cards differ.
Uses a made-up game whose turns score 10 per turn number."""

import asyncio
import json

import pytest

from card_deck_tester import db, main
from card_deck_tester.model import TurnNotes


class Orchard:
    opening_hand = None

    async def simulate_turns(self, hand, set_aside, draws):
        return TurnNotes(["x"] * len(draws), "Picks one apple a turn.", damage=[10 * t for t in range(1, len(draws) + 1)], measure="apples")


@pytest.fixture
def deck(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    with db.connect() as c:
        deck_id = c.execute("INSERT INTO decks (game, name) VALUES ('orchard', 'Apples')").lastrowid
        c.execute("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, 'o-1', 4)", (deck_id,))

    async def rows(_):
        return Orchard(), []
    monkeypatch.setattr(main, "deck_rows", rows)
    monkeypatch.setattr(main, "draw_opening_hand", lambda rows, o: {"hand": [], "set_aside": [], "draws": ["a", "b", "c"]})
    return deck_id


def test_analyze_saves_and_flags_a_changed_deck(deck):
    assert main.get_analysis(deck) is None
    a = asyncio.run(main.analyze(deck, n=5))
    assert (a["n"], a["measure"], a["average"], a["note"], a["changed"]) == (5, "apples", [10, 20, 30], "Picks one apple a turn.", False)
    assert main.get_analysis(deck)["average"] == [10, 20, 30]
    assert main.get_analysis(deck)["created_at"].endswith("Z")

    with db.connect() as c:
        c.execute("UPDATE deck_cards SET quantity = 3 WHERE deck_id = ?", (deck,))
    assert main.get_analysis(deck)["changed"] is True

    asyncio.run(main.analyze(deck, n=2))
    assert (main.get_analysis(deck)["n"], main.get_analysis(deck)["changed"]) == (2, False)


def test_a_version_finds_the_analysis_run_on_exactly_its_cards(deck):
    from card_deck_tester import versions
    asyncio.run(main.analyze(deck, n=5))
    versions.save(deck, "edit")                      # the 4-copy deck, as analysed
    with db.connect() as c:
        c.execute("UPDATE deck_cards SET quantity = 3 WHERE deck_id = ?", (deck,))
        c.execute("UPDATE deck_versions SET created_at = datetime('now', '-1 hour') WHERE deck_id = ?", (deck,))
    versions.save(deck, "edit")                      # the 3-copy deck, never analysed
    recorded = main.analyses_by_cards(deck)
    old, new = sorted(versions.history(deck), key=lambda v: v["id"])
    assert recorded[json.dumps(old["cards"])]["average"] == [10, 20, 30]
    assert json.dumps(new["cards"]) not in recorded
