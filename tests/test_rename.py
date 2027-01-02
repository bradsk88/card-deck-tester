import pytest
from fastapi import BackgroundTasks, HTTPException

from card_deck_tester import db, main, versions


@pytest.fixture
def deck(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    with db.connect() as conn:
        key = conn.execute("INSERT INTO decks(game, name, notes, status) VALUES ('game','Old','Keep','draft')").lastrowid
        conn.execute("INSERT INTO deck_cards VALUES (?, 'card', 3)", (key,))
    return key


def test_rename_preserves_notes_cards_and_draft_status(deck):
    main.update_deck(deck, main.DeckIn(name="  A & B  "), BackgroundTasks())
    row, cards = main.deck_row(deck)
    assert (row["name"], row["notes"], row["status"]) == ("A & B", "Keep", "draft")
    assert cards == [("card", 3)]
    assert versions.history(deck)[0]["name"] == "Old"


def test_blank_name_leaves_deck_and_history_untouched(deck):
    with pytest.raises(HTTPException) as exc:
        main.update_deck(deck, main.DeckIn(name="   "), BackgroundTasks())
    assert exc.value.status_code == 422
    assert main.deck_row(deck)[0]["name"] == "Old"
    assert versions.history(deck) == []


def test_unchanged_name_skips_history_but_explicit_null_clears_notes(deck):
    main.update_deck(deck, main.DeckIn(name=" Old "), BackgroundTasks())
    assert versions.history(deck) == []
    main.update_deck(deck, main.DeckIn(name="Old", notes=None), BackgroundTasks())
    assert main.deck_row(deck)[0]["notes"] is None
