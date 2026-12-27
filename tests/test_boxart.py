"""The card on the front of a deck's box art."""

from card_deck_tester.boxart import box_card
from card_deck_tester.model import Card, CardRules, Provides


def card(id, rarity=None, damage=None):
    attrs = {k: v for k, v in (("rarity_rank", rarity), ("max_damage", damage)) if v is not None}
    return Card(id, id.title(), "creature", attrs=attrs)


def test_the_built_around_card_then_the_rarest_then_the_hardest_hitter():
    sprout, thorn, queen = card("sprout", 1, 30), card("thorn", 4, 60), card("queen", 4, 120)
    crystal = (Card("crystal", "Crystal", "crystal", attrs={"rarity_rank": 6}), 9, CardRules(provides=Provides({"sun"})))
    rows = [(sprout, 4, CardRules()), (thorn, 2, CardRules()), (queen, 1, CardRules()), crystal]
    assert box_card("", rows).id == "queen"                      # rarity tie: more damage; the rare crystal is a resource
    assert box_card("Built around Sprout (sprout) by Deck Lab", rows).id == "sprout"
    assert box_card("Built around Gone (gone) by Deck Lab", rows).id == "queen"   # since taken out of the deck
    assert box_card(None, [crystal]).id == "crystal"             # nothing else to show
    assert box_card("", []) is None
