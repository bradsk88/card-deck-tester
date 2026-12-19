"""Test draws: shuffle a deck and deal an opening hand by the game's OpeningHand rules."""

import random

MAX_MULLIGANS = 100


def draw_opening_hand(rows, opening, rng=random):
    """rows: [(Card, qty)]. -> {"hand": [Card], "mulligans": n, "set_aside": [(label, [Card])], "note": str | None}"""
    deck = [c for c, q in rows for _ in range(q)]
    note = None
    if len(deck) < opening.size:
        note = f"The deck has only {len(deck)} cards, fewer than a {opening.size}-card hand."
    can_meet = opening.needs is None or any(opening.needs.matches(c) for c in deck)
    if not can_meet:
        note = f"No {opening.needs_label or 'required card'} in the deck, so every hand would be a mulligan; showing one anyway."
    mulligans = 0
    while True:
        rng.shuffle(deck)
        hand = deck[:opening.size]
        if not can_meet or opening.needs is None or any(opening.needs.matches(c) for c in hand):
            break
        mulligans += 1
        if mulligans >= MAX_MULLIGANS:
            break
    rest = deck[opening.size:]
    set_aside = []
    for label, count in opening.set_aside:
        set_aside.append((label, rest[:count]))
        rest = rest[count:]
    return {"hand": hand, "mulligans": mulligans, "set_aside": set_aside, "note": note}
