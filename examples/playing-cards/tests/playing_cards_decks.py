"""Decks and helpers the playing-cards tests share."""

import asyncio

from card_deck_tester_playing_cards import PlayingCards, cards

GAME = PlayingCards()
NUMBERS = [r + s for s in "SH" for r in ("4", "5", "6", "7", "8", "9", "10")]
BALANCED = NUMBERS + ["QS", "KS", "JH", "QH", "AS", "AH"]   # 20 cards


def run(coro):
    return asyncio.run(coro)


def deck_cards(ids):
    return [cards.card(i) for i in ids]


def uid_of(option_id):
    """The piece uid a "play:<uid>" option plays."""
    return int(option_id.split(":")[1])


def settled_uids(t, p):
    """The uids of seat `p`'s pieces that a round has settled: its Won, Out and pot piles."""
    return [x.uid for z in ("won", "out", "pot") for x in t.zone(p, z)]
