"""The card on the front of a deck's generated box art: the card it was built around (Deck Lab's note names it), else
its rarest (the game's `rarity_rank` attr), then highest damage (`max_damage`), then most copies. Resource cards
(ones that provide, e.g. basic energy) only when the deck has nothing else."""

import re

BUILT_AROUND = re.compile(r"Built around .+ \(([^()\s]+)\)")


def box_card(notes, rows):
    """rows: [(Card, qty, CardRules)] -> the Card for the front, or None for an empty deck."""
    if not rows:
        return None
    m = BUILT_AROUND.search(notes or "")
    if m:
        for c, _, _ in rows:
            if c.id == m.group(1):
                return c
    pool = [r for r in rows if not r[2].provides] or rows
    return max(pool, key=lambda r: (r[0].attrs.get("rarity_rank") or 0, r[0].attrs.get("max_damage") or 0, r[1]))[0]
