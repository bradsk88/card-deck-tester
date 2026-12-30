"""The PlayingCards game: the deck rules the checks read, the King a Queen unlocks, search, resolve and labels."""

import pytest

from card_deck_tester import checks
from card_deck_tester_playing_cards import cards
from playing_cards_decks import BALANCED, GAME, run

OWN_ALL = dict.fromkeys(cards.ALL_IDS, 2)


def issues(entries):
    deck = [(cards.card(i), q, run(GAME.card_rules(cards.card(i)))) for i, q in entries]
    result = checks.check(deck, GAME.limits, OWN_ALL, resource_label=GAME.resource_label)
    return [i["message"] for i in result["issues"]]


def test_a_balanced_20_card_deck_has_no_problems():
    assert issues([(i, 1) for i in BALANCED]) == []


@pytest.mark.parametrize("entries, expected", [
    ([("2C", 3), ("AS", 2), ("AH", 2), ("AD", 1), ("KD", 1)], "Deck has 9 cards; it must have exactly 20."),
    ([("2C", 3)], "3 copies of 2 of Clubs; the limit is 2."),
    ([("AS", 2), ("AH", 2), ("AD", 1)], "5 Aces; the limit is 4."),
    ([("KD", 1)], "King of Diamonds needs Queen of Diamonds"),
    ([("KC", 1), ("QC", 1), ("2C", 2)], "needs a Club card won before it is played"),
], ids=["deck_not_20_cards", "more_than_2_copies", "more_than_4_aces", "king_without_its_queen",
        "face_card_with_few_number_cards_of_its_suit"])
def test_deck_rules_flag_each_broken_rule(entries, expected):
    assert any(expected in m for m in issues(entries))


def test_a_queen_lists_the_king_it_unlocks_and_a_king_unlocks_nothing():
    assert run(GAME.leads_to_names(cards.card("QS"))) == {"Unlocks": ["King of Spades"]}
    assert run(GAME.leads_to_names(cards.card("KS"))) == {}


@pytest.mark.parametrize("query, ids", [("queen of h", ["QH"]), ("10d", ["10D"]), ("joker", [])])
def test_search_finds_cards_by_part_of_the_name_or_the_whole_id(query, ids):
    assert [c.id for c in run(GAME.search(query))] == ids


@pytest.mark.parametrize("name, card_id", [("King of Clubs", "KC"), ("10d", "10D"), ("Joker", None), (None, None)])
def test_resolve_matches_a_whole_name_or_id_else_none(name, card_id):
    assert run(GAME.resolve(name, None, None)) == card_id


@pytest.mark.parametrize("resource, label", [("spades", "♠ Spades"), ("hearts", "♥ Hearts"), ("other", "Other")])
def test_a_resource_label_is_the_suit_symbol_and_name(resource, label):
    assert GAME.resource_label(resource) == label


def test_a_card_s_kind_is_its_suit():
    assert GAME.card_kinds(cards.card("QH")) == {"hearts"}
