"""Generic deck checks. `check()` is pure: it works only on the model types a game plugin
produced, so it can be tested with made-up cards. `check_deck()` gathers that data."""

from collections import defaultdict

from . import collection
from .model import CardRules


def issue(level, rule, message, cards=()):
    return {"level": level, "rule": rule, "message": message, "cards": sorted(set(cards))}


def check(entries, limits=(), owned_qty=None, owned=(), resource_label=str, sections=(), any_resource="any resource pays",
          variant_word="version"):
    """entries: [(Card, qty, CardRules)] - the deck. any_resource: how a reason words a cost any resource pays.
    owned: [(Card, CardRules)] - the collection, for suggestions. owned_qty: {card id: qty}."""
    owned_qty = owned_qty or {}
    entries = [(c, q, r) for c, q, r in entries if q > 0]
    deck_ids = {c.id for c, _, _ in entries}
    issues, suggestions, suggested = [], [], set()   # suggested: the ids in suggestions

    def count(selector):
        return sum(q for c, q, _ in entries if selector is None or selector.matches(c))

    owned_rules = {oc.id: r for oc, r in owned}
    providers = [(c, r.provides) for c, _, r in entries if r.provides]

    def payable(card, rules):
        """True if the deck's resources pay for at least one of the card's costs (or it has none)."""
        have = set().union(*(p.resources for _, p in providers if p.only_for is None or p.only_for.matches(card)))
        return not rules.costs or any(cost.resources <= have for cost in rules.costs)

    def typed_pay(card, rules):
        """The resources a payable, non-generic cost of the card uses (empty if none)."""
        have = set().union(*(p.resources for _, p in providers if p.only_for is None or p.only_for.matches(card)))
        return set().union(*(c.resources for c in rules.costs if c.resources and c.resources <= have))

    matching_owned = {}   # id(selector): the owned cards it matches, most copies first (lines ask the same few)
    owned_named = defaultdict(list)   # name: owned cards, for a selector naming one ("evolves from X")
    for oc, _ in owned:
        owned_named[oc.name].append(oc)

    def owned_matching(selector):
        if id(selector) not in matching_owned:
            name = getattr(selector, "name", None)
            pool = owned_named.get(name, ()) if name is not None else (oc for oc, _ in owned)
            matching_owned[id(selector)] = (selector, sorted((oc for oc in pool if selector.matches(oc)),
                                                             key=lambda oc: -owned_qty.get(oc.id, 0)))
        return matching_owned[id(selector)][1]

    def line(card, rules, seen=()):
        """Owned cards that get `card` into the deck, prerequisites first and `card` last. None if
        neither the deck nor the collection can meet one of its requirements."""
        out = []
        for req in rules.requirements:
            for route in req.routes:
                extra = []
                for cond in route.conditions:
                    if count(cond.selector) + sum(1 for x in out + extra if cond.selector.matches(x)) >= cond.min:
                        continue
                    picks = [oc for oc in owned_matching(cond.selector) if oc.id not in seen and oc.id != card.id]
                    sub = next((sub for oc in picks if (sub := line(oc, owned_rules[oc.id], (*seen, card.id)))), None)
                    if sub is None:
                        extra = None
                        break
                    extra += sub
                if extra is not None:
                    out += extra
                    break
            else:
                return None
        return out + [card]

    def suggest(card, reason, needed=False, any_cost=False, about=None):
        """`needed`: the deck can't be played without it, so it is suggested whatever it costs.
        `any_cost`: suggested whatever it costs, but not needed (more of a piece a line already has).
        `about`: the deck card the reason names ("Fits with X"), so the reason can link to it."""
        if card.id in deck_ids or card.id in suggested:
            return
        rules = owned_rules.get(card.id, CardRules())
        cards = line(card, rules)
        if cards is None or (not needed and not any_cost and not payable(card, rules)):
            return
        suggested.add(card.id)
        suggestions.append({"card_id": card.id, "name": " → ".join(c.name for c in cards), "reason": reason,
                            "owned": owned_qty.get(card.id, 0), "needed": needed, "image": card.image,
                            "about": {"card_id": about.id, "name": about.name} if about else None,
                            "line": [{"card_id": c.id, "name": c.name, "owned": owned_qty.get(c.id, 0)} for c in cards]})

    def suggest_matching(selector, reason, needed=False, about=None):
        for oc, _ in owned:
            if selector.matches(oc):
                suggest(oc, reason, needed, about=about)

    # --- Construction limits ---------------------------------------------------------
    for lim in limits:
        if lim.per == "name":
            groups = defaultdict(int)
            ids = defaultdict(set)
            for c, q, _ in entries:
                if lim.selector is None or lim.selector.matches(c):
                    groups[c.name] += q
                    ids[c.name].add(c.id)
            checks = [(name, have, ids[name]) for name, have in groups.items()]
        else:
            matching = [c.id for c, _, _ in entries if lim.selector is None or lim.selector.matches(c)]
            checks = [(None, count(lim.selector), matching)]
        for name, have, ids in checks:
            if (lim.min is not None and have < lim.min) or (lim.max is not None and have > lim.max):
                msg = lim.message.format(have=have, name=name, min=lim.min, max=lim.max)
                issues.append(issue("error", "limit", msg, ids if lim.max is not None else ()))

    def at_copy_limit(oc):
        """The deck already holds as many cards named like `oc` as a per-name limit allows."""
        have = sum(q for c, q, _ in entries if c.name == oc.name)
        return any(lim.per == "name" and lim.max is not None and (lim.selector is None or lim.selector.matches(oc))
                   and have >= lim.max for lim in limits)

    # --- Requirements ----------------------------------------------------------------
    for c, q, rules in entries:
        for req in rules.requirements:
            met = [all(count(cond.selector) >= cond.min for cond in route.conditions) for route in req.routes]
            if met[0]:
                first = req.routes[0].conditions[0]
                have = count(first.selector)
                if req.ratio and have < q:
                    issues.append(issue("info", "ratio", f"{q}× {c.name} but only {have}× {first.label}.", [c.id]))
                continue
            if any(met):
                route = req.routes[met.index(True)]
                if route.note:
                    issues.append(issue("info", "alt_route", route.note, [c.id]))
                continue
            first = " + ".join(cond.label for cond in req.routes[0].conditions)
            msg = f"{c.name} {req.verb} {first}, which isn't in the deck."
            alts = []
            for route in req.routes[1:]:
                missing = [cond.label for cond in route.conditions if count(cond.selector) < cond.min]
                alts.append(" + ".join(cond.label for cond in route.conditions) + f" (missing {', '.join(missing)})")
            if alts:
                msg += " Or: " + "; ".join(alts) + "."
            issues.append(issue("error", "requirement", msg, [c.id]))
            for route in req.routes:
                for cond in route.conditions:
                    if count(cond.selector) < cond.min:
                        suggest_matching(cond.selector, f"Needed for {c.name}", needed=True, about=c)

    # --- Wants -----------------------------------------------------------------------
    for c, _, rules in entries:
        for want in rules.wants:
            have = count(want.selector)
            if have < want.min:
                if want.level:
                    issues.append(issue(want.level, "want", want.message.format(card=c.name, have=have, min=want.min), [c.id]))
                suggest_matching(want.selector, f"Helps {c.name}", about=c)
        for rule in rules.all_musts:
            others = sorted({o.name for o, _, _ in entries if rule.over.matches(o) and not rule.must.matches(o)})
            if others:
                issues.append(issue(rule.level, "all_must", rule.message.format(card=c.name, others=", ".join(others)), [c.id]))
    for c, _, rules in entries:          # owned cards that fit what the deck already wants
        for want in rules.wants:
            suggest_matching(want.selector, f"Fits with {c.name}", about=c)
    for oc, orules in owned:             # owned cards whose wants overlap the deck, even partly
        if any(count(w.selector) > 0 for w in orules.wants):
            suggest(oc, "Works with cards in the deck")
    # Whole owned lines (starter -> ... -> top) the deck's resources can pay for, longest first so the
    # shorter lines inside them drop out below. A line whose costs are all generic fits any deck,
    # so it isn't listed.
    runs = [(oc, r, line(oc, r)) for oc, r in owned if r.requirements and oc.id not in deck_ids]
    for oc, r, cards in sorted((x for x in runs if x[2]), key=lambda x: -len(x[2])):
        uses = typed_pay(oc, r)
        if uses:
            suggest(oc, f"Full line the deck's {', '.join(resource_label(u) for u in sorted(uses))} can pay for")

    # Other versions you own of a card already in the deck, with costs (moves) the deck's versions
    # don't have. A requirement names the card it needs, so any version keeps a line working.
    deck_labels = defaultdict(set)
    for c, _, r in entries:
        deck_labels[c.name] |= {cost.label for cost in r.costs}
    for oc, r in owned:
        if oc.name not in deck_labels or oc.id in deck_ids:
            continue
        have = sum(q for c, q, _ in entries if c.name == oc.name)
        if at_copy_limit(oc):
            continue
        usable = set().union(*(p.resources for _, p in providers if p.only_for is None or p.only_for.matches(oc)))
        new = [cost for cost in r.costs if cost.label not in deck_labels[oc.name] and cost.resources <= usable]
        if new:
            labels = ", ".join(dict.fromkeys(cost.label for cost in new))
            suggest(oc, f"Another {variant_word} ({oc.id}): {labels}, not on the deck's {oc.name} ({have} in the deck)")

    # A met requirement still suggests other owned versions of what it needs (another version of the
    # card it grows from), whatever their costs, until the copy limit
    for c, _, rules in entries:
        for req in rules.requirements:
            met = [all(count(cond.selector) >= cond.min for cond in route.conditions) for route in req.routes]
            for cond in (req.routes[met.index(True)].conditions if any(met) else []):
                for oc, _ in owned:
                    if cond.selector.matches(oc) and not at_copy_limit(oc):
                        suggest(oc, f"More {cond.label} for {c.name} ({count(cond.selector)} in the deck)", any_cost=True, about=c)

    # Ranked below the matches above: owned cards that need no other card, with a cost the deck's
    # resources pay; then cards and lines with a cost the deck pays only part of, naming what is missing.
    # Other versions of the deck's cards are left to the two checks above.
    for oc, r in owned:
        uses = typed_pay(oc, r)
        if not r.requirements and uses and oc.name not in deck_labels:
            suggest(oc, f"The deck's {', '.join(resource_label(u) for u in sorted(uses))} can pay for it")
    for oc, r in owned:
        if oc.name in deck_labels or typed_pay(oc, r):
            continue
        have = set().union(*(p.resources for _, p in providers if p.only_for is None or p.only_for.matches(oc)))
        partial = [(cost, cost.resources - have) for cost in r.costs if cost.resources & have and cost.resources - have]
        if partial:
            fewest = min(len(m) for _, m in partial)
            needs = "; ".join(f"{cost.label} needs {', '.join(resource_label(x) for x in sorted(m))} too"
                              for cost, m in partial if len(m) == fewest)
            suggest(oc, needs, any_cost=True)
    # Last: owned cards with a cost any resource pays (fits every deck, so it says least about this one)
    for oc, r in owned:
        generic = [cost.label for cost in r.costs if not cost.resources]
        if generic and oc.name not in deck_labels:
            suggest(oc, f"{', '.join(dict.fromkeys(generic))}: {any_resource}")

    # A card that is already part of a suggested line isn't listed again on its own
    in_lines = {x["card_id"] for s in suggestions if len(s["line"]) > 1 for x in s["line"][:-1]}
    suggestions = [s for s in suggestions if s["needed"] or s["card_id"] not in in_lines]
    # Needed pieces first. Then cards whose every cost the deck pays, above cards with a cost needing a
    # resource the deck lacks; within each, cards using two or more of a multi-resource deck's types,
    # then the best value per resource among costs the deck pays (cards without one after). The rest
    # keep their order. A line ranks by its top card.
    owned_cards = {oc.id: oc for oc, _ in owned}
    multi_deck = len(set().union(*(p.resources for _, p in providers))) >= 2

    def rank(s):
        if s["needed"]:
            return (0,)
        card, rules = owned_cards[s["card_id"]], owned_rules[s["card_id"]]
        have = set().union(*(p.resources for _, p in providers if p.only_for is None or p.only_for.matches(card)))
        paid = [c for c in rules.costs if c.resources <= have]
        ratios = [c.value / max(c.amount, len(c.resources), 1) for c in paid if c.value]
        return (1, len(paid) < len(rules.costs), not (multi_deck and len(typed_pay(card, rules)) >= 2),
                not ratios, -max(ratios, default=0))
    suggestions.sort(key=rank)
    for s in suggestions:      # why a card ranks lower: costs the deck can't pay (the UI shows a ribbon)
        card, rules = owned_cards[s["card_id"]], owned_rules[s["card_id"]]
        have = set().union(*(p.resources for _, p in providers if p.only_for is None or p.only_for.matches(card)))
        s["unpaid"] = [] if s["needed"] else [
            f"{c.label} needs {', '.join(resource_label(r) for r in sorted(c.resources - have))}"
            for c in rules.costs if not c.resources <= have]

    # --- Resource coverage -----------------------------------------------------------
    unpaid = defaultdict(list)
    for c, _, rules in entries:
        for cost in rules.costs:
            for res in cost.resources:
                ok = any(res in p.resources and (p.only_for is None or p.only_for.matches(c)) for _, p in providers)
                if not ok:
                    unpaid[res].append(f"{c.name} ({cost.label})")
    for res, uses in unpaid.items():
        issues.append(issue("warning", "resource",
                            f"Nothing in the deck provides {resource_label(res)} for: {', '.join(sorted(set(uses)))}."))

    # --- Ownership -------------------------------------------------------------------
    owned_by_name = defaultdict(list)
    for oc, _ in owned:
        owned_by_name[oc.name].append(oc)
    for c, q, _ in entries:
        have = owned_qty.get(c.id, 0)
        if have >= q:
            continue
        others = sum(owned_qty.get(o.id, 0) for o in owned_by_name[c.name] if o.id != c.id)
        extra = f" You own {others} of other {variant_word}s." if others else ""
        issues.append(issue("warning", "ownership", f"Deck uses {q}× {c.name} ({c.id}) but you own {have}.{extra}", [c.id]))

    order = {"error": 0, "warning": 1, "info": 2}
    issues.sort(key=lambda i: order[i["level"]])
    by_section = defaultdict(int)
    known = {s.key for s in sections}
    for c, q, _ in entries:
        by_section[c.section if c.section in known else "other"] += q
    return {
        "ok": not any(i["level"] == "error" for i in issues),
        "summary": {"total": sum(q for _, q, _ in entries), **by_section},
        "issues": issues,
        "suggestions": suggestions,
    }


def unmet_in_collection(card, rules, owned, by_name=None):
    """Messages for each of `card`'s requirements that no owned cards can meet (owned: [(Card, qty)]),
    e.g. a card that grows from one you don't have. Worded like the deck check's."""
    def count(selector):
        name = getattr(selector, "name", None)
        pool = by_name.get(name, ()) if by_name is not None and name is not None else owned
        return sum(q for oc, q in pool if selector.matches(oc))
    out = []
    for req in rules.requirements:
        if any(all(count(cond.selector) >= cond.min for cond in route.conditions) for route in req.routes):
            continue
        first = " + ".join(cond.label for cond in req.routes[0].conditions)
        msg = f"{card.name} {req.verb} {first}, which isn't in your collection."
        alts = []
        for route in req.routes[1:]:
            missing = [cond.label for cond in route.conditions if count(cond.selector) < cond.min]
            alts.append(" + ".join(cond.label for cond in route.conditions) + f" (missing {', '.join(missing)})")
        if alts:
            msg += " Or: " + "; ".join(alts) + "."
        out.append(msg)
    return out


def leads_to(card, owned, rules=None, unowned=None):
    """[{label, cards: [{name, owned}]}]: owned cards (one entry per name) whose requirement (with a `leads_to` label) the card
    meets on its normal route, e.g. what it grows into; and, from the card's own `rules`, owned cards meeting
    its requirements' normal route under their `comes_from` label (what it grows from). owned: [(Card, CardRules, qty)].
    Names nothing owned has are listed too, with owned 0, after the owned ones: a `comes_from` route's named cards,
    and `unowned` ({label: [names]}, the game's whole card pool, e.g. every card that grows from this one)."""
    out = {}
    for req in (rules.requirements if rules else []):
        if req.comes_from:
            for oc, _, qty in owned:
                if oc.id != card.id and any(cond.selector.matches(oc) for cond in req.routes[0].conditions):
                    out.setdefault(req.comes_from, []).append({"id": oc.id, "name": oc.name, "owned": qty})
            for cond in req.routes[0].conditions:
                if cond.selector.name:
                    out.setdefault(req.comes_from, []).append({"name": cond.selector.name, "owned": 0})
    for oc, rules, qty in owned:
        for req in rules.requirements:
            if req.leads_to and oc.id != card.id and any(cond.selector.matches(card) for cond in req.routes[0].conditions):
                out.setdefault(req.leads_to, []).append({"id": oc.id, "name": oc.name, "owned": qty})
    for label, names in (unowned or {}).items():
        out.setdefault(label, []).extend({"name": n, "owned": 0} for n in names if n != card.name)
    def by_name(cs):          # one entry per name, owned copies of all its versions added up; owned names first
        names = {}
        for c in cs:
            names[c["name"]] = names.get(c["name"], 0) + c["owned"]
        return [{"name": n, "owned": q} for n, q in sorted(names.items(), key=lambda nq: (not nq[1], nq[0]))]
    return [{"label": label, "cards": by_name(cs)} for label, cs in out.items() if cs]   # a label with no cards: none


async def card_leads_to(game, card):
    owned_qty = collection.owned_counts(game.key)
    owned_cards = await game.get_cards(list(owned_qty))
    return leads_to(card, [(c, await game.rules_for(c), owned_qty[cid]) for cid, c in owned_cards.items()], await game.rules_for(card),
                    await game.leads_to_names(card))


async def collection_gaps(game, cards, *, looked_up=()):
    """{card id: [unmet requirement messages]} for `cards`, against what the collection owns."""
    owned_qty = collection.owned_counts(game.key)
    owned_cards = {c.id: c for c in cards if c.id in owned_qty}
    missing = (owned_qty.keys() - owned_cards.keys()).difference(looked_up)
    if missing:
        owned_cards.update(await game.get_cards(list(missing)))
    owned = [(c, owned_qty[cid]) for cid, c in owned_cards.items()]
    by_name = defaultdict(list)
    for c, qty in owned:
        by_name[c.name].append((c, qty))
    return {c.id: unmet_in_collection(c, await game.rules_for(c), owned, by_name) for c in cards}


def shared_copies(deck, owned_qty, others):
    """Warnings for cards the deck shares with other decks when, together, they use more copies than owned.
    deck: [(Card, qty)]. others: {card id: [(other deck name, qty, other deck id)]}. The message ends at "use N:";
    each warning lists the uses under "uses" ([{qty, deck: None for this deck | {id, name}}]), for the UI to
    show one per line and link the other decks."""
    out = []
    for c, q in deck:
        elsewhere = others.get(c.id, [])
        total, owned = q + sum(e[1] for e in elsewhere), owned_qty.get(c.id, 0)
        if elsewhere and total > owned and q <= owned:     # q > owned: the ownership warning already says so
            w = issue("warning", "shared_copies", f"You own {owned} {c.name}, but your decks use {total}:", [c.id])
            w["card_message"] = f"You own {owned} of this card, but your decks use {total}:"   # in the card's own popup
            w["uses"] = [{"qty": q, "deck": None}] + [{"qty": e[1], "deck": {"id": e[2], "name": e[0]}} for e in elsewhere]
            out.append(w)
    return out


def shared_with(deck, owned_qty, others, group=(), group_cards=None):
    """How the deck stands with the other decks it shares copies with, pair by pair (can the two be built at once?).
    deck: [(Card, qty)]. others: {card id: [(other deck name, qty, other deck id)]}.
    -> {"decks": [{id, name, short, cards: [{card_id, name, image, here, there, owned, short}]}],
        "crowded": [{card_id, name, image, here, owned, short, decks: [{id, name, qty}]}],
        "alongside": [{id, name}], "alternates": [{id, name, main, short, cards}]}
    A card's `short` with one deck: the copies one of the two would have to give up so this deck has all it can of
    its own (no more than owned): min(here, owned) + there - owned, at most min(here, owned). "decks" holds the decks it is short with,
    most copies short first; "crowded", cards short only with several of them built at once (short: how many copies
    this deck can't have then); "alongside", the decks sharing those that build alongside this one alone.
    group: this deck's alternates ([{id, name, main}], built one at a time so left out of `others`), with their cards
    in group_cards (shaped like `others`); "alternates" holds each with the copies to move to switch, short or not."""
    def clashes(c, q, owned, elsewhere, into):
        mine, hit = min(q, owned), False
        for name, n, did in elsewhere:
            short = min(mine, mine + n - owned)     # n > owned: the rest is the other deck's own shortfall
            if short > 0 and did in into:
                hit = True
                into[did]["short"] += short
                into[did]["cards"].append({"card_id": c.id, "name": c.name, "image": c.image, "here": q, "there": n, "owned": owned, "short": short})
        return hit

    pairs, crowded, sharing = {}, [], {}
    alts = {g["id"]: {**g, "short": 0, "cards": []} for g in group}
    for c, q in deck:
        elsewhere, owned = others.get(c.id, []), owned_qty.get(c.id, 0)
        mine = min(q, owned)
        clashes(c, q, owned, (group_cards or {}).get(c.id, []), alts)
        for name, _, did in elsewhere:
            pairs.setdefault(did, {"id": did, "name": name, "short": 0, "cards": []})
        clash = clashes(c, q, owned, elsewhere, pairs)
        short_all = mine - max(0, owned - sum(n for _, n, _ in elsewhere))
        if short_all > 0 and not clash:
            crowded.append({"card_id": c.id, "name": c.name, "image": c.image, "here": q, "owned": owned, "short": short_all,
                            "decks": [{"id": did, "name": name, "qty": n} for name, n, did in elsewhere]})
            for name, _, did in elsewhere:
                sharing[did] = name
    pairs = {did: p for did, p in pairs.items() if p["short"]}
    for p in [*pairs.values(), *alts.values()]:
        p["cards"].sort(key=lambda x: (-x["short"], x["name"]))
    return {"decks": sorted(pairs.values(), key=lambda p: (-p["short"], p["name"])),
            "alternates": list(alts.values()),
            "crowded": sorted(crowded, key=lambda x: (-x["short"], x["name"])),
            "alongside": [{"id": did, "name": name} for did, name in sorted(sharing.items(), key=lambda kv: kv[1]) if did not in pairs]}


def tallies(deck, game_tallies):
    """[{label, count}]: copies of deck cards matching each tally. deck: [(Card, qty)]."""
    return [{"label": t.label, "count": sum(q for c, q in deck if t.selector.matches(c))} for t in game_tallies]


def mark_in_use(suggestions, others):
    """Each suggestion gets `other_decks` (the other active decks using it, for its shared-copies heads-up) and
    `in_use`: they already use every copy owned. In use ranks lower, but above a cost the deck can't pay
    (`unpaid`): free, in use, unpaid, both; needed pieces stay first. others: {card id: [(deck name, qty, deck id)]}."""
    for s in suggestions:
        s["other_decks"] = [{"id": i, "name": name, "qty": n} for name, n, i in others.get(s["card_id"], [])]
        s["in_use"] = not s["needed"] and s["owned"] > 0 and sum(d["qty"] for d in s["other_decks"]) >= s["owned"]
    suggestions.sort(key=lambda s: (not s["needed"], 2 * bool(s["unpaid"]) + s["in_use"]))


async def check_deck(game, entries, others=None, alternates=((), None)):
    """entries: [(card id, qty)]. others: {card id: [(other deck name, qty)]}, the game's other decks, for
    cards shared beyond what is owned. alternates: (group, cards), this deck's alternates (`shared_with`)."""
    cards = await game.get_cards([cid for cid, _ in entries])
    deck = [(cards[cid], q, await game.rules_for(cards[cid])) for cid, q in entries if cid in cards]
    owned_qty = collection.owned_counts(game.key)
    owned_cards = await game.get_cards(list(owned_qty))
    owned = [(c, await game.rules_for(c)) for c in owned_cards.values()]
    result = check(deck, game.limits, owned_qty, owned, game.resource_label, game.sections, game.any_resource,
                   game.variant_word)
    result["issues"] += shared_copies([(c, q) for c, q, _ in deck], owned_qty, others or {})
    result["shared"] = shared_with([(c, q) for c, q, _ in deck], owned_qty, others or {}, *alternates)
    mark_in_use(result["suggestions"], others or {})
    result["tallies"] = tallies([(c, q) for c, q, _ in deck], game.tallies)
    order = {"error": 0, "warning": 1, "info": 2}
    result["issues"].sort(key=lambda i: order[i["level"]])
    unknown = [cid for cid, _ in entries if cid not in cards]
    if unknown:
        result["issues"].insert(0, issue("error", "unknown_card", f"Unknown card ids: {', '.join(unknown)}", unknown))
        result["ok"] = False
    return result

