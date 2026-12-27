"""Build a deck around a card: a first deck from the collection, before any test battles improve it."""

from .. import collection
from ..checks import check
from .lines import trial_line

# A built deck's resource cards are at least this share of it (`resource_share`), even when the user's decks average
# fewer: one from a collection has little to fetch resources with. Test battles (10 decks built from one collection, each 400 games
# against 4 of its decks) won most at a third: 0.588 at 16 of 60, 0.610 at 20, 0.588 at 24.
MIN_RESOURCE_SHARE = 1 / 3
# The checks' suggestions bring in about this share of the deck as different cards (one copy each) before support
# cards: fewer one-ofs and more copies won more (0.572 at a third, 0.588 at a quarter; a fifth left decks with too
# few cards to start with).
SUGGESTED_SHARE = 1 / 4


def deck_size(limits):
    """The size a deck must reach: the smallest total a whole-deck limit allows (40 if the game sets none)."""
    sizes = [lim.min for lim in limits if lim.selector is None and lim.per == "total" and lim.min]
    return max(sizes) if sizes else 40


def copy_cap(limits, card):
    """How many copies of `card` a deck may hold under the game's per-name limits; None = no limit."""
    caps = [lim.max for lim in limits if lim.per == "name" and lim.max is not None
            and (lim.selector is None or lim.selector.matches(card))]
    return min(caps) if caps else None


def resource_share(decks):
    """The share of a deck that is resource cards, from the user's decks ([[(Card, qty, CardRules)]]), never under
    MIN_RESOURCE_SHARE (that, if none)."""
    shares = [sum(q for _, q, r in d if r.provides) / total for d in decks if (total := sum(q for _, q, _ in d))]
    return max(sum(shares) / len(shares) if shares else 0, MIN_RESOURCE_SHARE)


def is_support(rules):
    """A card with no cost that provides no resource (a one-off effect): the checks never suggest one for its costs."""
    return not rules.costs and not rules.provides


def support_share(decks):
    """The share of a deck that is support cards (`is_support`), from the user's decks ([[(Card, qty, CardRules)]]);
    1/3 if none."""
    shares = [sum(q for _, q, r in d if is_support(r)) / total for d in decks if (total := sum(q for _, q, _ in d))]
    return sum(shares) / len(shares) if shares else 1 / 3


def fits_kinds(game, card, rules, kinds):
    """Whether a card that isn't a resource card suits a deck using resources `kinds`: the game says it is one of those
    kinds or fits any deck (`Game.card_kinds`), or one of its costs names only resources of those kinds (a cost any
    resource pays doesn't count, when the game says the card's own kinds). No `kinds` yet: any card."""
    own = game.card_kinds(card)
    if not kinds or own is None:
        return not kinds or not rules.costs or any(cost.resources <= kinds for cost in rules.costs)
    return not own or bool(own & kinds) or any(cost.resources and cost.resources <= kinds for cost in rules.costs)


async def build_deck(game, card, others, include_in_use=True, fill_uncapped=True, share=None, seen=(),
                     support=None, favour=None):
    """A first deck around `card` from the collection: the card and its line, then resource cards for what the line's
    costs need (`share` of the deck, default MIN_RESOURCE_SHARE; a line whose costs any resource pays:
    the card's own kinds, `Game.card_kinds`), then the collection's best suggestions (the deck checks' ranking) one
    copy each, a line whole or not at all, until SUGGESTED_SHARE of the deck is different cards, then support cards (`is_support`: `support` of
    the deck, default 1/3; the ones more of the user's decks hold first, `favour` {card id: decks}, then the most
    owned, every copy of one before the next), then more copies of its cards, in the order they came in. Copies come from what is owned; with `include_in_use` False, less what `others` ({card id:
    [(deck name, qty, ...)]}, the other active decks) use. With `fill_uncapped`, a deck still short is topped up
    with resource cards that have no copy limit, owned or not, up to twice that share (from the collection or `seen`, cards the user's decks
    hold). A card whose requirement has a `ratio` never has more copies than what that requirement's first route
    names (no 4 of a card over 1 of what it grows from). The deck keeps to the resources the card and its line use: a suggestion that provides others, or
    that doesn't suit them (`fits_kinds`), is passed over. Every game limit is kept.
    -> {"cards": [(Card, qty)], "steps": [(Card, reason)], "size": n, "short": n}"""
    limits = game.limits
    size = deck_size(limits)
    owned_qty = collection.owned_counts(game.key)
    used = {cid: sum(u[1] for u in uses) for cid, uses in others.items()}
    avail = {cid: q if include_in_use else q - used.get(cid, 0) for cid, q in owned_qty.items()}
    avail = {cid: q for cid, q in avail.items() if q > 0}
    pool = await game.get_cards(list(avail))
    rules = {cid: await game.rules_for(c) for cid, c in pool.items()}
    rules[card.id] = await game.rules_for(card)
    deck, order, steps = {}, [], []
    cards = {**pool, card.id: card}
    # Resource cards with no copy limit that the user's decks hold, for topping up past what is owned
    spare = [c for c in seen if c.id not in pool and copy_cap(limits, c) is None]
    for c in spare:
        rules[c.id] = await game.rules_for(c)
    spare = [c for c in spare if rules[c.id].provides]

    def total():
        return sum(deck.values())

    def fits(c, kept=False):
        n = deck.get(c.id, 0)
        cap = copy_cap(limits, c)
        if total() >= size or (cap is not None and n >= cap):
            return False
        if not kept and n >= avail.get(c.id, 0) and not (fill_uncapped and cap is None and rules[c.id].provides):
            return False
        for req in rules[c.id].requirements:   # a ratio requirement: no more copies than what its first route names
            if req.ratio and req.routes and req.routes[0].conditions:
                sel = req.routes[0].conditions[0].selector
                if n >= sum(q for cid, q in deck.items() if sel.matches(cards[cid])):
                    return False
        for lim in limits:   # group caps (e.g. one of a kind of card per deck)
            if lim.per == "total" and lim.selector is not None and lim.max is not None and lim.selector.matches(c):
                if sum(q for cid, q in deck.items() if lim.selector.matches(cards[cid])) >= lim.max:
                    return False
        return True

    def add(c, reason, kept=False):
        if not fits(c, kept):
            return False
        cards[c.id] = c
        if c.id not in deck:
            order.append(c.id)
        deck[c.id] = deck.get(c.id, 0) + 1
        steps.append((c, reason))
        return True

    def add_line(line, reason):
        """One copy of each card of a line, prerequisites first, so each piece's ratio counts the ones before it
        (a Stage 2 fits once its Stage 1 is in); all of it or, if a piece doesn't fit, none."""
        if not all(on_kind(x) for x in line):
            return False
        saved = dict(deck), list(order), len(steps)
        for x in line:
            if not add(x, reason(x) if callable(reason) else reason):
                deck.clear(); deck.update(saved[0]); order[:] = saved[1]; del steps[saved[2]:]
                return False
        return True

    # 1. The card, and what it needs to be played first
    for c in await trial_line(game, [], card):
        rules.setdefault(c.id, await game.rules_for(c))
        add(c, "The card to build around" if c.id == card.id else f"Needed for {card.name}", kept=True)
    # ... and owned cards for what it wants as a problem (an attack that counts cards by name does nothing without
    # more of them than its own line uses), most owned first
    for want in rules[card.id].wants:
        if not want.level:
            continue
        for c in sorted((p for p in pool.values() if want.selector.matches(p)), key=lambda p: -avail.get(p.id, 0)):
            while sum(q for cid, q in deck.items() if want.selector.matches(cards[cid])) < want.min:
                if not add(c, f"Needed for {card.name}"):
                    break
    # The deck's resources: what the line's costs name (none: the card's own kinds; still none: what the first
    # suggestion with a cost names)
    kinds = set().union(*(cost.resources for cid in deck for cost in rules[cid].costs))
    providers = [c for c in [*pool.values(), *spare] if rules[c.id].provides]

    def own_kinds(c):   # a card's own kinds that some resource card provides
        return {k for k in game.card_kinds(c) or () if any(k in rules[p.id].provides.resources for p in providers)}
    if not kinds:
        kinds = own_kinds(card)

    def on_kind(c):
        r = rules[c.id]
        if r.provides:
            return not kinds or r.provides.resources <= kinds
        return fits_kinds(game, c, r, kinds)

    def seed_resources():   # one of each resource the deck uses, so the checks rank what it can pay for first
        for res in sorted(kinds):
            if not any(rules[cid].provides and res in rules[cid].provides.resources for cid in deck):
                for c in sorted((p for p in providers if res in rules[p.id].provides.resources and on_kind(p)),
                                key=lambda p: (copy_cap(limits, p) is not None, -avail.get(p.id, 0))):
                    if add(c, f"{game.resource_label(res)} for the deck's costs"):
                        break
    seed_resources()
    # 2. Resource cards first, for the line's costs, most-needed resource first (its own kinds if its costs name none)
    goal = round(size * (share if share is not None else MIN_RESOURCE_SHARE))
    have = lambda: sum(q for cid, q in deck.items() if rules[cid].provides)

    def add_resources():
        need = {}
        for cid in deck:
            for cost in rules[cid].costs:
                for res in cost.resources:
                    if not kinds or res in kinds:   # a card's off-kind costs (it has one the deck pays) need nothing
                        need[res] = need.get(res, 0) + deck[cid]
        for res in kinds - set(need):          # the card's own kinds, when its costs name none
            need[res] = 1
        weights = sorted(need.items(), key=lambda kv: -kv[1])
        while have() < goal and weights:
            grew = False
            for res, w in weights:
                if have() >= goal:
                    break
                target = goal * w / sum(x for _, x in weights)
                got = sum(q for cid, q in deck.items() if rules[cid].provides and res in rules[cid].provides.resources)
                if got >= target:
                    continue
                for c in sorted((p for p in providers if res in rules[p.id].provides.resources and on_kind(p)),
                                key=lambda p: (copy_cap(limits, p) is not None, -avail.get(p.id, 0))):
                    if add(c, f"{game.resource_label(res)} for the deck's costs"):
                        grew = True
                        break
            if not grew:
                break
        return need
    need = add_resources()
    # 3. The collection's best suggestions for the deck so far, one copy each
    owned = [(c, rules[c.id]) for c in pool.values()]

    def take_suggestions(distinct):
        while len(deck) < distinct and total() < size:
            entries = [(cards[cid], q, rules[cid]) for cid, q in deck.items()]
            sugg = check(entries, limits, avail, owned, game.resource_label, game.sections, game.any_resource,
                         game.variant_word)["suggestions"]
            for s in sugg:
                line = [pool[x["card_id"]] for x in s["line"] if x["card_id"] in pool]
                if line and all(x.id not in deck for x in line) and add_line(line, s["reason"]):
                    if not kinds:
                        kinds.update(*(cost.resources for x in line for cost in rules[x.id].costs))
                        kinds.update(*([] if kinds else map(own_kinds, line)))
                        seed_resources()
                    break
            else:
                return
    take_suggestions(round(size * SUGGESTED_SHARE))
    need = add_resources()   # a deck whose resources only its suggestions named gets them now
    def meets(c):
        held = [cards[cid] for cid, q in deck.items() for _ in range(q)]
        return all(any(all(sum(1 for x in held if cond.selector.matches(x)) >= cond.min for cond in route.conditions)
                       for route in req.routes) for req in rules[c.id].requirements)
    # 3b. Support cards: no deck card's costs or wants name them, so they would come in only to fill a deck still short
    favour = favour or {}
    goal_s = round(size * (support if support is not None else 1 / 3))
    held_s = lambda: sum(q for cid, q in deck.items() if is_support(rules[cid]))
    picks = sorted((c for c in pool.values() if is_support(rules[c.id]) and meets(c) and on_kind(c)),
                   key=lambda c: (-favour.get(c.id, 0), -avail.get(c.id, 0), c.name))
    for c in picks:   # every copy of one before the next: 3 of a draw card win more than 1 each of 3 cards
        while held_s() < goal_s and add(c, f"{game.support_label} for the deck"):
            pass
    # 4. More copies of the deck's cards, in the order they came in; still short, more suggestions and copies
    def more_copies():
        grew = True
        while total() < size and grew:
            grew = False
            for cid in list(order):
                if not rules[cid].provides and total() < size and add(cards[cid], "Another copy"):
                    grew = True
    more_copies()
    if total() < size:
        take_suggestions(size)
        more_copies()
    # Still short: other owned cards the deck's resources suit (ones with no cost first), as many copies as fit, each
    # with what it needs first (its line); one whose needs the collection can't meet stays out
    for c in sorted((c for c in pool.values() if c.id not in deck and not rules[c.id].provides and on_kind(c)),
                    key=lambda c: (bool(rules[c.id].costs), -avail.get(c.id, 0))):
        if c.id in deck:   # came in with another card's line
            continue
        line = await trial_line(game, [cards[cid] for cid, q in deck.items() for _ in range(q)], c)
        if any(x.id not in pool for x in line) or not add_line(
                line, lambda x: "Fits the deck's resources" if x.id == c.id else f"Needed for {c.name}"):
            continue
        while add_line(line, lambda x: "Fits the deck's resources" if x.id == c.id else f"Needed for {c.name}"):
            pass   # each further copy with another of what it needs, while owned
    # 5. Still short: resource cards with no copy limit, owned or not, one printing at a time (the deck's own first)
    if fill_uncapped:
        uncapped = sorted((c for c in providers if copy_cap(limits, c) is None
                           and (not need or rules[c.id].provides.resources & set(need)) and on_kind(c)),
                          key=lambda c: (c.id not in deck, -avail.get(c.id, 0)))
        for c in uncapped:
            while have() < 2 * goal and add(c, "Fills the deck (no copy limit)"):   # never more than twice the share
                pass
    return {"cards": [(cards[cid], deck[cid]) for cid in order], "steps": steps, "size": size, "short": size - total()}
