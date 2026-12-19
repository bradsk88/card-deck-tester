"""Opening-hand draws: hand size, redraws until the hand has a required card, set-aside cards. Made-up game."""

import random

from card_deck_tester.hand import draw_opening_hand
from card_deck_tester.model import Card, OpeningHand, Selector

SEED = Card("g-1", "Seedling", "sprout", tags={"starter"})
ROCK = Card("g-2", "Rock", "other")
OPENING = OpeningHand(5, Selector.of(tags=["starter"]), "starter", [("Compost", 3)])


def test_hand_always_has_a_starter_and_sets_aside_cards():
    for seed in range(50):
        r = draw_opening_hand([(SEED, 1), (ROCK, 19)], OPENING, random.Random(seed))
        assert len(r["hand"]) == 5 and SEED in r["hand"]
        assert [(label, len(cs)) for label, cs in r["set_aside"]] == [("Compost", 3)]
        assert SEED not in r["set_aside"][0][1] and r["note"] is None
    # one starter in 20 cards: most first hands miss it, so some draws must have needed redraws
    assert any(draw_opening_hand([(SEED, 1), (ROCK, 19)], OPENING, random.Random(s))["redraws"] for s in range(50))


def test_no_starter_in_deck_shows_a_hand_with_a_note():
    r = draw_opening_hand([(ROCK, 10)], OPENING, random.Random(1))
    assert len(r["hand"]) == 5 and r["redraws"] == 0 and "No starter in the deck" in r["note"]


def test_small_deck_and_default_rules():
    r = draw_opening_hand([(ROCK, 3)], OpeningHand(), random.Random(1))
    assert len(r["hand"]) == 3 and r["set_aside"] == [] and "only 3 cards" in r["note"]


def test_turn_draws_follow_the_set_aside_cards():
    deck = [(SEED, 4), (ROCK, 26)]
    r = draw_opening_hand(deck, OpeningHand(5, set_aside=[("Pile", 3)], turn_draws=4), random.Random(3))
    assert len(r["hand"]) == 5 and len(r["set_aside"][0][1]) == 3 and len(r["draws"]) == 4
    r = draw_opening_hand([(ROCK, 9)], OpeningHand(5, set_aside=[("Pile", 3)], turn_draws=4), random.Random(3))
    assert len(r["draws"]) == 1    # only what's left after the hand and the pile
