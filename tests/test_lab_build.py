"""Deck Lab's first build around a card (lab/build.py), in the made-up game of lab_garden.py."""

import asyncio

from card_deck_tester import main  # noqa: F401  (main first: lab imports it)
from card_deck_tester import collection
from card_deck_tester.lab.build import MIN_RESOURCE_SHARE, build_deck, copy_cap, resource_share, support_share
from card_deck_tester.model import Card, CardRules, Selector, Want
from lab_garden import CARDS, OWNED, Garden, creature


def build(monkeypatch, others=None, include_in_use=True, owned=OWNED, support=None, favour=None):
    monkeypatch.setattr(collection, "owned_counts", lambda key: dict(owned))
    g = Garden()
    return asyncio.run(build_deck(g, CARDS["c2"][0], others or {}, include_in_use, .25, support, favour))


def counts(built):
    return {c.name: q for c, q in built["cards"]}


def test_build_keeps_the_card_its_line_and_its_resource(monkeypatch):
    built = build(monkeypatch)
    have = counts(built)
    assert [c.name for c, _ in built["cards"][:2]] == ["Sproutling", "Thornback"]   # the line, prerequisite first
    assert "Rain Crystal" not in have and "Rainling" not in have   # the deck keeps to the line's Sun
    assert "Bramblequeen" not in have   # it fits the deck's Sun, but nothing owned is the Seedling it grows from
    assert have["Ember"] == 2   # its any-crystal cost fits, but its Rain cost asks for no Rain Crystal
    assert have["Sproutling"] == 3 and have["Thornback"] == 2 and have["Grow Potion"] == 3   # owned copies, cap 3


def test_build_takes_only_owned_cards(monkeypatch):
    """dev, 2026-12-27: the Lab never puts in a card you don't own; too few owned leaves the deck short."""
    built = build(monkeypatch)
    assert counts(built)["Sun Crystal"] == 2    # the 2 owned, though it has no copy limit
    assert built["short"] == 20 - sum(q for _, q in built["cards"]) > 0
    owned = {k: v for k, v in OWNED.items() if k != "c1"}           # no Sproutling: Thornback's line can't be owned
    monkeypatch.setitem(CARDS, "sx", (Card("sx", "Sproutling", "creature", tags={"creature"}), CardRules()))
    monkeypatch.setattr(Garden, "search", lambda self, q: _found(q))
    have = counts(build(monkeypatch, owned=owned))
    assert "Sproutling" not in have and have["Thornback"] == 1   # the card itself still comes in


async def _found(q):
    return [c for c, _ in CARDS.values() if c.name == q]


def test_build_without_cards_in_use_takes_only_free_copies(monkeypatch):
    others = {"c1": [("Other deck", 2)], "p1": [("Other deck", 3)]}
    have = counts(build(monkeypatch, others, include_in_use=False))
    assert have["Sproutling"] == 1 and "Grow Potion" not in have
    assert counts(build(monkeypatch, others))["Sproutling"] == 3   # default: copies in other decks count


def test_build_never_puts_more_of_a_card_than_what_it_grows_from(monkeypatch):
    have = counts(build(monkeypatch, owned={**OWNED, "c1": 1, "c2": 3}))
    assert have["Sproutling"] == 1 and have["Thornback"] == 1   # was 3 Thornback over 1 Sproutling


def test_build_takes_a_suggested_line_whole(monkeypatch):
    """A suggestion two steps long (Thornback -> Thornqueen, over the deck's Sproutling) comes in whole: its top card's
    ratio counts the Thornback put in just before it. Each piece was checked against the deck before any came in, so
    Thornqueen (no more than the Thornbacks: none yet) never fit and no such line was ever built."""
    queen = creature("c8", "Thornqueen", ("sun",), grows_from="Thornback")
    monkeypatch.setitem(CARDS, "c8", queen)
    monkeypatch.setattr(collection, "owned_counts", lambda key: {"c1": 3, "c2": 2, "c8": 1, "k1": 2})
    built = asyncio.run(build_deck(Garden(), CARDS["c1"][0], {}, True, .25))
    have = counts(built)
    assert have["Thornqueen"] == 1 and have["Thornback"] == 2 and have["Sproutling"] == 3
    names = [c.name for c, _ in built["steps"]]
    assert names.index("Thornback") < names.index("Thornqueen")
    # with the suggestions, before more copies (it came in only as a deck still short was filled)
    assert dict((c.name, why) for c, why in reversed(built["steps"]))["Thornqueen"].startswith("Full line")
    assert names.index("Thornqueen") < next(i for i, (_, why) in enumerate(built["steps"]) if why == "Another copy")


def test_copy_cap_and_resource_share():
    assert copy_cap(Garden.limits, CARDS["k1"][0]) is None and copy_cap(Garden.limits, CARDS["c1"][0]) == 3
    sun, rules = CARDS["k1"]
    sprout, srules = CARDS["c1"]
    assert resource_share([[(sun, 2, rules), (sprout, 2, srules)]]) == .5
    assert resource_share([[(sun, 1, rules), (sprout, 3, srules)]]) == MIN_RESOURCE_SHARE   # 1/4, raised to a third
    assert resource_share([]) == MIN_RESOURCE_SHARE


def test_build_takes_support_cards_before_more_copies(monkeypatch):
    # Spells have no cost, so no check suggests them; the fill gives them their share before the extra copies
    built = build(monkeypatch, owned={**OWNED, "c1": 4, "p2": 3}, support=.2, favour={"p2": 2, "p1": 1})
    support = [c.name for c, why in built["steps"] if why == "A card with no cost for the deck"]
    # 4 of 20; the one more of the user's decks hold first, every owned copy of it before the next
    assert support == ["Seed Bag", "Seed Bag", "Seed Bag", "Grow Potion"]
    first_copy = next(i for i, (_, why) in enumerate(built["steps"]) if why == "Another copy")
    assert max(i for i, (_, why) in enumerate(built["steps"]) if why == "A card with no cost for the deck") < first_copy


def test_support_share():
    sun, rules = CARDS["k1"]
    sprout, srules = CARDS["c1"]
    potion, prules = CARDS["p1"]
    assert support_share([[(sun, 1, rules), (sprout, 2, srules), (potion, 1, prules)]]) == .25
    assert support_share([]) == 1 / 3


KINDS = {"c1": {"sun"}, "c2": {"sun"}, "c3": {"rain"}, "c4": {"rain"}, "c5": {"sun"}, "c6": {"rain"}, "c7": set()}


class KindGarden(Garden):
    def card_kinds(self, card):
        return KINDS.get(card.id)


def test_build_sets_its_resources_first_and_keeps_to_their_kinds(monkeypatch):
    """ptcg#52: the resource cards come in right after the card and its line, before any suggestion; a card of
    another kind whose costs any resource pays stays out, one that fits any deck comes in (Game.card_kinds)."""
    owned = {**OWNED, "c6": 3, "c7": 2, "k1": 6}
    monkeypatch.setattr(collection, "owned_counts", lambda key: dict(owned))
    built = asyncio.run(build_deck(KindGarden(), CARDS["c2"][0], {}, True, .25))
    reasons = [why for _, why in built["steps"]]
    first = next(i for i, why in enumerate(reasons) if not why.startswith(("The card", "Needed for")))
    assert all("crystal" not in c.section or i >= first for i, (c, _) in enumerate(built["steps"]))
    assert {c.section for c, _ in built["steps"][first:first + 5]} == {"crystal"}   # 1/4 of 20: 5 crystals first
    have = counts(built)
    assert "Puddlehop" not in have and have["Pebble"] == 2
    assert "Ember" not in have   # a Rain creature: its any-crystal cost no longer brings it into a Sun deck
    plain = counts(build(monkeypatch, owned=owned))
    assert plain["Puddlehop"] == 3   # a game that doesn't say a card's kinds: its costs decide, as before


def test_build_adds_what_the_card_needs_more_of_than_its_line(monkeypatch):
    """Thornback's attack counts Sproutlings and Thornbacks in the hand and does nothing without one: its line's
    Sproutling and itself are not enough, so another owned Sproutling comes in as needed, before anything else."""
    thorn, rules = CARDS["c2"]
    counter = CardRules(costs=rules.costs, requirements=rules.requirements,
                        wants=[Want(Selector.of(names=["Sproutling", "Thornback"]), "{card} counts them: {have}.", min=3)])
    monkeypatch.setitem(CARDS, "c2", (thorn, counter))
    built = build(monkeypatch)
    first = [(c.name, why) for c, why in built["steps"][:3]]
    assert first == [("Sproutling", "Needed for Thornback"), ("Thornback", "The card to build around"),
                     ("Sproutling", "Needed for Thornback")]
    monkeypatch.setitem(CARDS, "c2", (thorn, CardRules(costs=rules.costs, requirements=rules.requirements,
                        wants=[Want(Selector.of(names=["Sproutling"]), "{card} likes them.", min=3, level=None)])))
    assert [why for _, why in build(monkeypatch)["steps"][:3]][2] != "Needed for Thornback"   # an opportunity only
