"""A made-up game for the Deck Lab tests: creatures grow (Sproutling -> Thornback) and pay costs with Sun or Rain
crystals; Sun Crystals have no copy limit, everything else 3 per name; decks hold 20."""

from card_deck_tester import game
from card_deck_tester.model import (Card, CardRules, Condition, Cost, Limit, Provides, Requirement, Route, Section,
                                    Selector)


def creature(id, name, *costs, grows_from=None):
    rules = CardRules(costs=[Cost(f"Attack {i}", set(c)) for i, c in enumerate(costs)])
    if grows_from:
        rules.requirements.append(Requirement("grows from", [Route([Condition(Selector.of(name=grows_from),
                                                                             grows_from)])], ratio=True))
    return Card(id, name, "creature", tags={"creature"}), rules


def crystal(id, kind):
    return Card(id, f"{kind.title()} Crystal", "crystal", tags={"crystal", "basic-crystal"}), \
        CardRules(provides=Provides({kind}))


CARDS = dict((c.id, (c, r)) for c, r in [
    creature("c1", "Sproutling", ("sun",)),
    creature("c2", "Thornback", ("sun",), grows_from="Sproutling"),
    creature("c3", "Rainling", ("rain",)),
    creature("c4", "Ember", ("rain",), ()),   # one cost only Rain pays, one any crystal pays
    creature("c5", "Bramblequeen", ("sun",), grows_from="Seedling"),   # nothing owned grows into it
    (Card("p1", "Grow Potion", "spell", tags={"spell"}), CardRules()),
    (Card("p2", "Seed Bag", "spell", tags={"spell"}), CardRules()),   # owned only where a test says so
    creature("c6", "Puddlehop", ()),   # a Rain creature (KINDS) whose one cost any crystal pays
    creature("c7", "Pebble", ()),      # fits any deck (KINDS: none)
    crystal("k1", "sun"),
    crystal("k2", "rain"),
])


class Garden(game.Game):
    key, label = "garden-build", "Garden"
    sections = [Section("creature", "Creatures"), Section("spell", "Spells"), Section("crystal", "Crystals")]
    limits = [Limit("Deck has {have} cards; it must have 20.", min=20, max=20),
              Limit("{have} copies of {name}; the limit is 3.", Selector.of(not_tags=["basic-crystal"]),
                    per="name", max=3)]

    async def get_card(self, card_id):
        return CARDS.get(card_id, (None,))[0]

    async def search(self, query):
        return [c for c, _ in CARDS.values() if c.name == query]

    async def card_rules(self, card):
        return CARDS[card.id][1]


OWNED = {"c5": 2, "c1": 3, "c2": 2, "c3": 3, "c4": 2, "p1": 3, "k1": 2, "k2": 4}
