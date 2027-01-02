"""Build a deck around a card: a first deck from the collection, before any test battles improve it."""

from .. import collection
from ..checks import check
from ..model import deck_size
from .lines import trial_line

# A built deck's resource cards are at least this share of it (`resource_share`), even when the user's decks average
# fewer: one from a collection has little to fetch resources with. Test battles (10 decks built from one collection, each 400 games
# against 4 of its decks) won most at a third: 0.588 at 16 of 60, 0.610 at 20, 0.588 at 24.
MIN_RESOURCE_SHARE = 1 / 3
# The checks' suggestions bring in about this share of the deck as different cards (one copy each) before support
# cards: fewer one-ofs and more copies won more (0.572 at a third, 0.588 at a quarter; a fifth left decks with too
# few cards to start with).
SUGGESTED_SHARE = 1 / 4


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


class StarterLimitError(ValueError):
    """The requested starting copies cannot coexist under the game's limits."""


async def build_deck(game, card, others, include_in_use=True, share=None, support=None, favour=None):
    """Build around one chosen card and its prerequisite line."""
    return await build_from_rows(game, [(card, 1)], others, include_in_use, share, support, favour)


async def build_from_rows(game, starters, others, include_in_use, share, support, favour,
                          unlimited_basics=True):
    """Build around (Card, quantity) starters, keeping their copies even if unowned.

    Cover prerequisite lines and explicit needs, then weight resources by cost
    across the deck. Rank compatible additions with the deck checks, favouring
    support used in other decks. Report any shortfall alongside the build steps.
    """
    limits = game.limits
    size = deck_size(limits)
    owned_qty = collection.owned_counts(game.key)
    used = {cid: sum(u[1] for u in uses) for cid, uses in others.items()}
    avail = {cid: q if include_in_use else q - used.get(cid, 0) for cid, q in owned_qty.items()}
    avail = {cid: q for cid, q in avail.items() if q > 0}
    pool = await game.get_cards(list(avail))
    rules = {cid: await game.rules_for(c) for cid, c in pool.items()}
    cards = dict(pool)
    for card, _ in starters:
        cards[card.id] = card
        rules[card.id] = await game.rules_for(card)
    deck, order, steps = {}, [], []
    unlimited = unlimited_basics and game.basic_resource_label
    basic_ids = set()

    def held_cards():
        return [cards[cid] for cid in deck]

    def support_fit(c):
        return game.support_fit(c, held_cards())

    def total():
        return sum(deck.values())

    def fits(c, kept=False):
        n = deck.get(c.id, 0)
        cap = copy_cap(limits, c)
        if total() >= size:
            return False
        if cap is not None and sum(q for cid, q in deck.items() if cards[cid].name == c.name) >= cap:
            return False
        if not kept and c.id not in basic_ids and n >= avail.get(c.id, 0):
            return False
        if not kept and is_support(rules[c.id]) and support_fit(c) is None:
            return False
        for req in rules[c.id].requirements:   # a ratio requirement: no more copies than what its first route names
            if kept:
                break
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
        if not kept and is_support(rules[c.id]) and not reason.startswith("Needed for "):
            reason = support_fit(c)[1] or reason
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

    async def add_prerequisites(card):
        if not rules[card.id].requirements:
            return
        held = [cards[cid] for cid, q in deck.items() for _ in range(q)]
        for piece in (await trial_line(game, held, card))[:-1]:
            if piece.id in pool:
                add(pool[piece.id], f"Needed for {card.name}")

    single = len(starters) == 1 and starters[0][1] == 1
    if single:
        await add_prerequisites(starters[0][0])
    for card, qty in starters:
        for _ in range(qty):
            if not add(card, "The card to build around", kept=True):
                raise StarterLimitError(f"Starting cards exceed the deck limit for {card.name}.")
    if not single:
        for card, _ in starters:
            await add_prerequisites(card)

    def add_wanted_cards(card):
        for want in rules[card.id].wants:
            if not want.level:
                continue
            matches = [c for c in pool.values() if want.selector.matches(c)]
            for c in sorted(matches, key=lambda p: -avail[p.id]):
                while sum(q for cid, q in deck.items() if want.selector.matches(cards[cid])) < want.min:
                    if not add(c, f"Needed for {card.name}"):
                        break
    for card, _ in starters:
        add_wanted_cards(card)

    kinds = set().union(*(cost.resources for cid in deck for cost in rules[cid].costs))
    providers = [c for c in pool.values() if rules[c.id].provides]

    def own_kinds(c):   # a card's own kinds that some resource card provides
        return {k for k in game.card_kinds(c) or ()
                if (unlimited and k in game.basic_resource_kinds) or any(k in rules[p.id].provides.resources for p in providers)}
    if not kinds:
        kinds = set().union(*(own_kinds(c) for c, _ in starters))
        if not kinds:
            kinds.update(*(rules[c.id].provides.resources for c, _ in starters if rules[c.id].provides))

    def on_kind(c):
        r = rules[c.id]
        if r.provides:
            return not kinds or r.provides.resources <= kinds
        return fits_kinds(game, c, r, kinds)

    async def prepare_basics():
        if not unlimited:
            return
        for res in sorted(kinds):
            matches = [c for c in cards.values() if game.is_basic_resource(c)
                       and rules[c.id].provides and res in rules[c.id].provides.resources]
            if matches:
                c = max(matches, key=lambda x: (avail.get(x.id, 0), owned_qty.get(x.id, 0)))
            else:
                c = await game.basic_resource(res)
                if not c or not game.is_basic_resource(c):
                    continue
                cards[c.id] = c
                rules[c.id] = await game.rules_for(c)
            basic_ids.add(c.id)
            if c not in providers:
                providers.append(c)

    async def seed_resources():
        await prepare_basics()
        for res in sorted(kinds):
            if not any(rules[cid].provides and res in rules[cid].provides.resources for cid in deck):
                for c in sorted((p for p in providers if res in rules[p.id].provides.resources and on_kind(p)),
                                key=lambda p: (copy_cap(limits, p) is not None, -avail.get(p.id, 0))):
                    if add(c, f"{game.resource_label(res)} for the deck's costs"):
                        break
    await seed_resources()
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

    async def take_suggestions(distinct):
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
                        await seed_resources()
                    break
            else:
                return
    await take_suggestions(round(size * SUGGESTED_SHARE))
    need = add_resources()   # a deck whose resources only its suggestions named gets them now
    def meets(c):
        held = [cards[cid] for cid, q in deck.items() for _ in range(q)]
        return all(any(all(sum(1 for x in held if cond.selector.matches(x)) >= cond.min for cond in route.conditions)
                       for route in req.routes) for req in rules[c.id].requirements)
    # 3b. Support cards: no deck card's costs or wants name them, so they would come in only to fill a deck still short
    favour = favour or {}
    goal_s = round(size * (support if support is not None else 1 / 3))
    held_s = lambda: sum(q for cid, q in deck.items() if is_support(rules[cid]))
    fits_deck = {c.id: support_fit(c) for c in pool.values()
                 if is_support(rules[c.id]) and meets(c) and on_kind(c)}
    picks = [pool[cid] for cid, fit in fits_deck.items() if fit is not None]
    picks.sort(key=lambda c: (-fits_deck[c.id][0], -favour.get(c.id, 0), -avail[c.id], c.name))
    for c in picks:
        if held_s() >= goal_s:
            break
        reason = f"{game.support_label} for the deck"
        if game.basic_resource_label:
            uses = favour.get(c.id, 0)
            reason = (f"Used in {uses} other active deck{'s' if uses != 1 else ''}" if uses
                      else f"Fills a support slot · {avail[c.id]} available")
        while held_s() < goal_s and add(c, reason):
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
        await take_suggestions(size)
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
    basic_stock = {cid: owned_qty.get(cid, 0) for cid in basic_ids}
    return {"basic_stock": basic_stock, "cards": [(cards[cid], deck[cid]) for cid in order], "steps": steps, "size": size, "short": size - total()}
