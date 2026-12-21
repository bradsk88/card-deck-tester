"""Draft decks: only active decks count as using copies in another deck's checks; the open deck counts either way."""

import pytest
from fastapi import HTTPException

from card_deck_tester import db, main
from card_deck_tester.main import DeckIn, DeckStatus


@pytest.fixture
def decks(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    ids = {}
    with db.connect() as c:
        for name in ("Apples", "Pears", "Plums"):
            ids[name] = c.execute("INSERT INTO decks (game, name) VALUES ('orchard', ?)", (name,)).lastrowid
            c.execute("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, 'o-1', 2)", (ids[name],))
    return ids


def test_decks_without_a_status_are_active_and_all_count(decks):   # e.g. card-hub imports
    assert main.deck_row(decks["Apples"])[0]["status"] is None
    assert main.other_decks_cards(decks["Apples"], "orchard") == {"o-1": [("Pears", 2, decks["Pears"]), ("Plums", 2, decks["Plums"])]}


def test_draft_decks_dont_count_for_other_decks(decks):
    main.set_deck_status(decks["Pears"], DeckStatus(status="draft"))
    assert main.other_decks_cards(decks["Apples"], "orchard") == {"o-1": [("Plums", 2, decks["Plums"])]}
    # the draft itself still sees the active decks it would share with
    assert main.other_decks_cards(decks["Pears"], "orchard") == {"o-1": [("Apples", 2, decks["Apples"]), ("Plums", 2, decks["Plums"])]}
    main.set_deck_status(decks["Pears"], DeckStatus(status="active"))
    assert main.deck_row(decks["Pears"])[0]["status"] is None


def test_a_deck_made_here_starts_as_a_draft(decks, monkeypatch):
    monkeypatch.setattr(main, "game_or_404", lambda key: type("G", (), {"key": key})())
    new = main.create_deck(DeckIn(game="orchard", name="Quinces"))["id"]
    assert main.deck_row(new)[0]["status"] == "draft"


def test_unknown_status_is_refused(decks):
    with pytest.raises(HTTPException):
        main.set_deck_status(decks["Apples"], DeckStatus(status="retired"))


def test_a_deck_lab_is_still_building_is_hidden_until_finished(decks, monkeypatch):
    from card_deck_tester.lab import api as lab
    monkeypatch.setattr(main, "latest_analysis", lambda deck_id: None)
    with db.connect() as c:
        c.execute("UPDATE decks SET status = 'lab' WHERE id = ?", (decks["Plums"],))
    assert "Plums" not in [d["name"] for d in main.list_decks()]
    assert "Plums" not in [n for n, *_ in main.other_decks_cards(decks["Apples"], "orchard")["o-1"]]
    # a kept swap: one copy out, one in
    lab.lab_swap(decks["Plums"], lab.SwapRequest(outs=["o-1"], ins=["o-2"]))
    lab.lab_swap(decks["Plums"], lab.SwapRequest(outs=["o-1"], ins=["o-2"]))
    assert main.deck_row(decks["Plums"])[1] == [("o-2", 2)]
    # a line: two copies out, both of its cards in
    lab.lab_swap(decks["Plums"], lab.SwapRequest(outs=["o-2", "o-2"], ins=["o-3", "o-4"]))
    assert sorted(main.deck_row(decks["Plums"])[1]) == [("o-3", 1), ("o-4", 1)]
    with pytest.raises(HTTPException):
        lab.lab_swap(decks["Apples"], lab.SwapRequest(outs=["o-1"], ins=["o-2"]))   # only a deck still building
    lab.lab_finish(decks["Plums"])
    assert main.deck_row(decks["Plums"])[0]["status"] == "draft"
    assert "Plums" in [d["name"] for d in main.list_decks()]
