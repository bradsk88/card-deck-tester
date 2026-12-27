"""Alternates: decks built one at a time, cards moved between them. They don't count as using each other's copies,
and to other decks their group uses, per card, as many copies as its member using the most."""

import pytest
from fastapi import HTTPException

from card_deck_tester import db, main
from card_deck_tester.main import DeckAlternate


@pytest.fixture
def decks(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    ids = {}
    with db.connect() as c:
        for name, qty in (("Apples", 2), ("Pears", 3), ("Plums", 1), ("Quinces", 2)):
            ids[name] = c.execute("INSERT INTO decks (game, name) VALUES ('orchard', ?)", (name,)).lastrowid
            c.execute("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, 'o-1', ?)", (ids[name], qty))
    return ids


def alt(ids, deck, of):
    main.set_deck_alternate(ids[deck], DeckAlternate(of=of and ids[of]))


def main_of(ids, deck):
    return main.deck_row(ids[deck])[0]["alternate_of"]


def test_alternates_dont_count_against_each_other(decks):
    alt(decks, "Pears", "Apples")
    assert main_of(decks, "Pears") == decks["Apples"] and main_of(decks, "Apples") is None
    seen = lambda deck: [n for n, *_ in main.other_decks_cards(decks[deck], "orchard")["o-1"]]
    assert seen("Apples") == ["Plums", "Quinces"]
    assert seen("Pears") == ["Plums", "Quinces"]
    # to another deck the group counts once: Pears, its member using the most (3, not Apples' 2 on top)
    assert main.other_decks_cards(decks["Plums"], "orchard") == {"o-1": [("Pears", 3, decks["Pears"]), ("Quinces", 2, decks["Quinces"])]}


def test_the_group_and_its_cards_for_the_swap_list(decks):
    alt(decks, "Pears", "Apples")
    alt(decks, "Plums", "Pears")            # joining an alternate joins its main's group
    assert main_of(decks, "Plums") == decks["Apples"]
    group, cards = main.alternates(decks["Pears"])
    assert group == [{"id": decks["Apples"], "name": "Apples", "main": True}, {"id": decks["Plums"], "name": "Plums", "main": False}]
    assert cards == {"o-1": [("Apples", 2, decks["Apples"]), ("Plums", 1, decks["Plums"])]}
    assert main.alternates(decks["Quinces"]) == ([], {})


def test_a_main_joining_brings_its_alternates_and_roles_can_swap(decks):
    alt(decks, "Pears", "Apples")
    alt(decks, "Apples", "Quinces")
    assert main_of(decks, "Apples") == main_of(decks, "Pears") == decks["Quinces"]
    alt(decks, "Quinces", "Pears")          # the main made an alternate of its own alternate: Pears is the main now
    assert main_of(decks, "Pears") is None
    assert main_of(decks, "Apples") == main_of(decks, "Quinces") == decks["Pears"]


def test_leaving_or_deleting_the_main_promotes_an_alternate(decks):
    alt(decks, "Pears", "Apples")
    alt(decks, "Plums", "Apples")
    alt(decks, "Apples", None)              # first alternate by name leads the rest
    assert main_of(decks, "Apples") is None and main_of(decks, "Pears") is None and main_of(decks, "Plums") == decks["Pears"]
    main.delete_deck(decks["Pears"])
    assert main_of(decks, "Plums") is None
    alt(decks, "Plums", None)               # an alternate leaving just leaves
    assert main_of(decks, "Plums") is None


def test_only_another_finished_deck_of_the_same_game(decks):
    with db.connect() as c:
        other = c.execute("INSERT INTO decks (game, name) VALUES ('meadow', 'Daisies')").lastrowid
        c.execute("UPDATE decks SET status = 'lab' WHERE id = ?", (decks["Plums"],))
    for of in (decks["Apples"], other, decks["Plums"]):
        with pytest.raises(HTTPException):
            main.set_deck_alternate(decks["Apples"], DeckAlternate(of=of))
