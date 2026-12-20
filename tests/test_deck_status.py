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
