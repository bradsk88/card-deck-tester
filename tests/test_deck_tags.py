"""Deck tags: added to many decks at once (a new tag is made by using it), taken off, listed with counts, gone with the deck."""

import pytest
from fastapi import HTTPException

from card_deck_tester import db, main
from card_deck_tester.main import DeckTagIn


@pytest.fixture
def decks(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(main, "latest_analysis", lambda deck_id: None)
    db.init()
    with db.connect() as c:
        return {n: c.execute("INSERT INTO decks (game, name) VALUES ('orchard', ?)", (n,)).lastrowid for n in ("Apples", "Pears", "Plums")}


def tags_of(name, decks):
    return next(d["tags"] for d in main.list_decks() if d["id"] == decks[name])


def test_a_tag_goes_on_each_chosen_deck_and_comes_off(decks):
    assert main.add_deck_tag(DeckTagIn(deck_ids=[decks["Apples"], decks["Pears"]], tag="  Base   Set ")) == {"tag": "Base Set"}
    main.add_deck_tag(DeckTagIn(deck_ids=[decks["Apples"]], tag="Base Set"))          # already on it: once
    main.add_deck_tag(DeckTagIn(deck_ids=[decks["Apples"]], tag="aggro"))
    assert tags_of("Apples", decks) == ["aggro", "Base Set"] and tags_of("Pears", decks) == ["Base Set"] and tags_of("Plums", decks) == []
    assert main.list_deck_tags() == [{"tag": "aggro", "decks": 1}, {"tag": "Base Set", "decks": 2}]
    main.remove_deck_tag(DeckTagIn(deck_ids=[decks["Apples"], decks["Plums"]], tag="Base Set"))
    assert tags_of("Apples", decks) == ["aggro"] and tags_of("Pears", decks) == ["Base Set"]


def test_a_tag_needs_a_name_and_goes_with_its_deck(decks):
    with pytest.raises(HTTPException):
        main.add_deck_tag(DeckTagIn(deck_ids=[decks["Apples"]], tag="   "))
    main.add_deck_tag(DeckTagIn(deck_ids=[decks["Plums"], 999], tag="old"))            # 999: no such deck, skipped
    with db.connect() as c:
        c.execute("DELETE FROM decks WHERE id = ?", (decks["Plums"],))
    assert main.list_deck_tags() == []


def test_lab_decks_named_in_parens_get_the_lab_tag_instead(tmp_path, monkeypatch):
    """Deck Lab decks were named "<card> (Deck Lab)" before tags: starting up drops the suffix and tags them, once."""
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    with db.connect() as conn:
        old = conn.execute("INSERT INTO decks (game, name) VALUES ('g', 'Doublade (Deck Lab)')").lastrowid
        mine = conn.execute("INSERT INTO decks (game, name) VALUES ('g', 'Deck Lab notes')").lastrowid
    db.init()
    db.init()
    with db.connect() as conn:
        names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM decks")}
        tags = [(r["deck_id"], r["tag"]) for r in conn.execute("SELECT deck_id, tag FROM deck_tags")]
    assert names == {old: "Doublade", mine: "Deck Lab notes"}
    assert tags == [(old, db.LAB_TAG)]
