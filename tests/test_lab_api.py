"""Deck Lab's endpoints (lab/api.py), in the made-up game of lab_garden.py."""

import asyncio

import pytest
from fastapi import HTTPException

from card_deck_tester import main  # noqa: F401  (main first: lab imports it)
from card_deck_tester import collection, db, game
from card_deck_tester.lab import api
from card_deck_tester.model import CardRules, Selector, Want
from lab_garden import CARDS, OWNED, Garden


def test_selection_rounds_try_support_cards_the_deck_lacks(tmp_path, monkeypatch):
    # lab-candidates answered 500 on every round (an await in a generator expression), so no round was played
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    monkeypatch.setattr(game, "_games", {"garden-build": Garden()})
    monkeypatch.setattr(collection, "owned_counts", lambda key: dict(OWNED))
    with db.connect() as conn:
        deck = conn.execute("INSERT INTO decks (game, name, status) VALUES ('garden-build', 'Lab', 'lab')").lastrowid
        conn.executemany("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, ?, ?)",
                         [(deck, "c1", 1), (deck, "c2", 1), (deck, "k1", 2)])
    cands = asyncio.run(api.lab_candidates(deck))
    assert [c["name"] for c in cands if c["reason"] == "A card with no cost not in the deck"] == ["Grow Potion"]


def test_random_candidates_skip_excluded_and_capped_cards(tmp_path, monkeypatch):
    # Replace's "Try more": owned cards at random, never one already tried, at its copy limit or with no free copy
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    monkeypatch.setattr(game, "_games", {"garden-build": Garden()})
    monkeypatch.setattr(collection, "owned_counts", lambda key: dict(OWNED))
    with db.connect() as conn:
        deck = conn.execute("INSERT INTO decks (game, name, status) VALUES ('garden-build', 'Lab', 'lab')").lastrowid
        conn.executemany("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, ?, ?)",
                         [(deck, "c1", 3), (deck, "k1", 2)])
    cands = asyncio.run(api.lab_candidates(deck, limit=99, random=True, exclude="c2"))
    assert sorted(c["id"] for c in cands) == ["c3", "c4", "c5", "k2", "p1"]
    assert len(asyncio.run(api.lab_candidates(deck, limit=2, random=True))) == 2


def test_battle_gaps_lists_what_battles_dont_play_per_card(monkeypatch):
    # Deck Lab warns beside a verdict when the game says test battles leave part of a card out

    class Gappy(Garden):
        async def battle_gaps(self, card):
            return [{"text": "Its bloom isn't grown in test battles"}] if card.id == "c2" else []

    monkeypatch.setattr(game, "_games", {"garden-build": Gappy()})
    assert asyncio.run(api.battle_gaps("garden-build", "c1,c2,c2,nope")) == {"c2": [{"text": "Its bloom isn't grown in test battles"}]}
    monkeypatch.setattr(game, "_games", {"garden-build": Garden()})
    assert asyncio.run(api.battle_gaps("garden-build", "c1,c2")) == {}


def test_in_use_names_the_other_active_decks_holding_a_card(tmp_path, monkeypatch):
    # Build around's Choose step marks a pair's cards that other active decks hold (drafts and Lab decks don't count)
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    monkeypatch.setattr(collection, "owned_counts", lambda key: dict(OWNED))
    with db.connect() as conn:
        def deck(name, status, cards):
            i = conn.execute("INSERT INTO decks (game, name, status) VALUES ('garden-build', ?, ?)", (name, status)).lastrowid
            conn.executemany("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, ?, ?)",
                             [(i, cid, q) for cid, q in cards])
            return i
        lab = deck("Lab", "lab", [("c1", 1), ("c3", 1)])
        active = deck("Mine", None, [("c1", 2), ("c4", 1)])
        deck("Draft", "draft", [("c3", 3)])
    assert api.in_use(lab, "c1,c3,c4,c4,nope") == {
        "c1": {"owned": 3, "decks": [{"id": active, "name": "Mine", "qty": 2}]},
        "c4": {"owned": 2, "decks": [{"id": active, "name": "Mine", "qty": 1}]}}


def build_around(tmp_path, monkeypatch, card_id="c2"):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    monkeypatch.setattr(main, "_checks", {})   # each test's new db starts at deck 1 and the same data version
    monkeypatch.setattr(game, "_games", {"garden-build": Garden()})
    monkeypatch.setattr(collection, "owned_counts", lambda key: dict(OWNED))
    return asyncio.run(api.lab_build("garden-build", api.BuildRequest(card_id=card_id)))


def test_build_around_saves_a_hidden_lab_deck_named_for_the_card(tmp_path, monkeypatch):
    built = build_around(tmp_path, monkeypatch)
    with db.connect() as conn:
        deck = conn.execute("SELECT name, status FROM decks WHERE id = ?", (built["deck_id"],)).fetchone()
        tags = [r["tag"] for r in conn.execute("SELECT tag FROM deck_tags WHERE deck_id = ?", (built["deck_id"],))]
        cards = conn.execute("SELECT SUM(quantity) FROM deck_cards WHERE deck_id = ?",
                             (built["deck_id"],)).fetchone()[0]
    assert (deck["name"], deck["status"], tags) == ("Thornback", "lab", [db.LAB_TAG])
    assert cards == built["size"] - built["short"] == 12   # 8 short of 20: the collection runs out
    assert "Thornback" in [s["name"] for s in built["steps"]]


def test_build_around_answers_with_the_checks_as_a_dict_less_the_size_message_short_repeats(tmp_path, monkeypatch):
    built = build_around(tmp_path, monkeypatch)
    checks = asyncio.run(main.deck_checks(built["deck_id"]))
    assert "Deck has 12 cards; it must have 20." in [i["message"] for i in checks["issues"]]
    assert built["ok"] is checks["ok"] is False
    assert built["issues"] == []   # the size error is `short` again; a warning other than the card's want is left out


def test_build_around_keeps_what_the_card_built_around_still_wants(tmp_path, monkeypatch):
    thorn, rules = CARDS["c2"]
    monkeypatch.setitem(CARDS, "c2", (thorn, CardRules(costs=rules.costs, requirements=rules.requirements,
                        wants=[Want(Selector.of(names=["Seed Bag"]), "{card} wants Seed Bags.", min=1)])))
    built = build_around(tmp_path, monkeypatch)
    assert [(i["rule"], i["cards"]) for i in built["issues"]] == [("want", ["c2"])]   # Seed Bag: none owned


def test_build_around_an_unknown_card_is_not_found(tmp_path, monkeypatch):
    with pytest.raises(HTTPException) as raised:
        build_around(tmp_path, monkeypatch, card_id="nope")
    assert raised.value.status_code == 404
