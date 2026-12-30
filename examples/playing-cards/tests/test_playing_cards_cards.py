"""The 52 playing cards: names, sections, suits and the ids that aren't cards."""

import pytest

from card_deck_tester_playing_cards import cards
from playing_cards_decks import deck_cards


def test_there_are_52_distinct_cards():
    assert len({c.id for c in deck_cards(cards.ALL_IDS)}) == 52


@pytest.mark.parametrize("card_id, name, section", [
    ("QH", "Queen of Hearts", "face"),
    ("AS", "Ace of Spades", "ace"),
    ("10D", "10 of Diamonds", "number"),
])
def test_a_card_is_named_by_rank_and_suit_in_its_rank_s_section(card_id, name, section):
    assert (cards.card(card_id).name, cards.card(card_id).section) == (name, section)


def test_a_number_card_s_attrs_hold_its_rank_value_suit_and_rank_name():
    assert cards.card("10D").attrs == {"rank": 10, "suit": "Diamonds", "rank_name": "10"}


@pytest.mark.parametrize("card_id", ["1H", "QX", "", "H"])
def test_an_id_with_no_such_rank_or_suit_is_no_card(card_id):
    assert cards.card(card_id) is None
