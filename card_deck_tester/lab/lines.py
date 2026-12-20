"""Which cards a trial brings in: the card and the pieces it needs first (its line)."""

from .. import collection


async def trial_line(game, deck, card):
    """The cards a trial brings in so `card` can be played in `deck` ([Card], one per copy): the pieces its
    requirements need that the deck lacks, one copy each, prerequisites first and `card` last. A piece is an owned
    card if one fits (the most copies first), else the first printing a name search finds. Just [card] when the
    deck already meets them, or when nothing can."""
    owned_qty = collection.owned_counts(game.key)
    owned = sorted((await game.get_cards(list(owned_qty))).values(), key=lambda c: -owned_qty[c.id])

    async def pick(cond, seen):
        cands = [c for c in owned if cond.selector.matches(c)]
        if not cands and cond.selector.name:
            found = await game.search(cond.selector.name)
            full = await game.get_cards([c.id for c in found[:12]])
            cands = [full[c.id] for c in found[:12] if c.id in full and cond.selector.matches(full[c.id])]
        for c in cands:
            if c.id not in seen and (sub := await line(c, (*seen, c.id))) is not None:
                return sub
        return None

    async def line(c, seen, have=()):
        out = []
        for req in (await game.rules_for(c)).requirements:
            for route in req.routes:
                extra = []
                for cond in route.conditions:
                    if sum(1 for x in [*deck, *have, *out, *extra] if cond.selector.matches(x)) >= cond.min:
                        continue
                    sub = await pick(cond, seen)
                    if sub is None:
                        extra = None
                        break
                    extra += sub
                if extra is not None:
                    out += extra
                    break
            else:
                return None
        return out + [c]

    return await line(card, (card.id,)) or [card]
