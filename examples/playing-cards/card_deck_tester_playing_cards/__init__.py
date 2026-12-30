"""Playing cards: the 52 standard playing cards as a card-deck-tester game, with Deckbuilder War as its battle, so the
app can be tried (and shown) with no game of its own. Decks hold 20 cards; number cards provide their suit, and a face
card or Ace can be played only once a card of its suit is in your Won pile (see battle.py for the battle rules)."""

from card_deck_tester.game import Game
from card_deck_tester.model import (CardGroup, CardRules, CardSort, Condition, Cost, Limit, OpeningHand, Provides,
                                    Requirement, Route, Section, Selector, Tally, Want)

from . import battle, cards

_SUIT_ORDER = [name for name, _, _ in cards.SUITS.values()]
_SUIT_SYMBOL = {name: symbol for name, symbol, _ in cards.SUITS.values()}
_SAFE_SUIT_NUMBER_CARDS = 4


class PlayingCards(Game):
    key = "playing-cards"
    label = "Playing cards"
    sections = [Section("number", "Number cards"), Section("face", "Face cards"), Section("ace", "Aces")]
    limits = [Limit("Deck has {have} cards; it must have exactly {max}.", min=20, max=20),
              Limit("{have} copies of {name}; the limit is {max}.", per="name", max=2),
              Limit("{have} Aces; the limit is {max}.", Selector.of(tags=["ace"]), max=4)]
    tallies = [Tally("Face cards", Selector.of(tags=["face"])), Tally("Aces", Selector.of(tags=["ace"]))]
    opening_hand = OpeningHand(battle.HAND, turn_draws=5)
    any_resource = "any suit pays"
    battle_zones = battle.ZONES
    support_label = "A number card"
    unpaid_label = "off-suit"
    sorts = [CardSort("rank", "Rank")]
    groups = [CardGroup("suit", "Suit", order=_SUIT_ORDER)]
    measure = "points"
    run_battle = staticmethod(battle.run_battle)

    def resource_label(self, resource):
        name = resource.title()
        return f"{_SUIT_SYMBOL.get(name, '')} {name}".strip()

    def card_kinds(self, card):
        return {card.attrs["suit"].lower()}

    async def get_card(self, card_id):
        return cards.card(card_id)

    async def search(self, query):
        q = query.strip().lower()
        return [c for c in map(cards.card, cards.ALL_IDS) if q in c.name.lower() or q == c.id.lower()]

    async def resolve(self, name, set_name, number):
        wanted = (name or "").strip().lower()
        return next((i for i in cards.ALL_IDS if wanted in (i.lower(), cards.card(i).name.lower())), None)

    async def leads_to_names(self, card):
        if card.attrs.get("rank_name") != "Queen":
            return {}
        return {"Unlocks": [f"King of {card.attrs['suit']}"]}

    def solo_opponent(self):
        return "Practice table", []

    async def play_battle(self, table):
        battle.run_battle(table)

    async def card_rules(self, card):
        suit = card.attrs["suit"]
        if card.section == "number":
            return CardRules(provides=Provides({suit.lower()}))
        few_numbers = (f"{{card}} needs a {suit[:-1]} card won before it is played: the deck has "
                       f"{{have}} {suit[:-1]} number cards, {{min}} or more is safer.")
        rules = CardRules(costs=[Cost("Play", {suit.lower()}, 1, value=card.attrs["rank"])],
                          wants=[Want(Selector.of(tags=["number", suit.lower()]), few_numbers,
                                      min=_SAFE_SUIT_NUMBER_CARDS)])
        if card.attrs["rank_name"] == "King":
            queen = f"Queen of {suit}"
            rules.requirements.append(Requirement("needs", [Route([Condition(Selector.of(name=queen), queen)])],
                                                  leads_to="Unlocks", comes_from="Unlocked by"))
        return rules
