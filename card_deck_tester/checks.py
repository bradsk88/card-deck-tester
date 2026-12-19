"""Generic deck checks. `check()` is pure: it works only on the model types a game plugin
produced, so it can be tested with made-up cards. `check_deck()` gathers that data."""

from collections import defaultdict

from . import collection


def issue(level, rule, message, cards=()):
    return {"level": level, "rule": rule, "message": message, "cards": sorted(set(cards))}


def check(entries, limits=(), owned_qty=None, owned=(), resource_label=str, sections=()):
    """entries: [(Card, qty, CardRules)] - the deck.
    owned: [(Card, CardRules)] - the collection, for suggestions. owned_qty: {card id: qty}."""
    owned_qty = owned_qty or {}
    entries = [(c, q, r) for c, q, r in entries if q > 0]
    deck_ids = {c.id for c, _, _ in entries}
    issues, suggestions = [], []

    def count(selector):
        return sum(q for c, q, _ in entries if selector is None or selector.matches(c))

    def suggest(card, reason):
        if card.id not in deck_ids and not any(s["card_id"] == card.id for s in suggestions):
            suggestions.append({"card_id": card.id, "name": card.name, "reason": reason,
                                "owned": owned_qty.get(card.id, 0)})

    def suggest_matching(selector, reason):
        for oc, _ in owned:
            if selector.matches(oc):
                suggest(oc, reason)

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
                        suggest_matching(cond.selector, f"Needed for {c.name}")

    # --- Wants -----------------------------------------------------------------------
    for c, _, rules in entries:
        for want in rules.wants:
            have = count(want.selector)
            if have < want.min:
                issues.append(issue(want.level, "want", want.message.format(card=c.name, have=have, min=want.min), [c.id]))
                suggest_matching(want.selector, f"Helps {c.name}")
        for rule in rules.all_musts:
            others = sorted({o.name for o, _, _ in entries if rule.over.matches(o) and not rule.must.matches(o)})
            if others:
                issues.append(issue(rule.level, "all_must", rule.message.format(card=c.name, others=", ".join(others)), [c.id]))
    for c, _, rules in entries:          # owned cards that fit what the deck already wants
        for want in rules.wants:
            suggest_matching(want.selector, f"Fits with {c.name}")
    for oc, orules in owned:             # owned cards whose wants overlap the deck, even partly
        if any(count(w.selector) > 0 for w in orules.wants):
            suggest(oc, "Works with cards in the deck")

    # --- Resource coverage -----------------------------------------------------------
    providers = [(c, r.provides) for c, _, r in entries if r.provides]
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
        extra = f" You own {others} of other printings." if others else ""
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
        "suggestions": suggestions[:20],
    }


async def check_deck(game, entries):
    """entries: [(card id, qty)]"""
    cards = await game.get_cards([cid for cid, _ in entries])
    deck = [(cards[cid], q, await game.rules_for(cards[cid])) for cid, q in entries if cid in cards]
    owned_qty = collection.owned_counts(game.key)
    owned_cards = await game.get_cards(list(owned_qty))
    owned = [(c, await game.rules_for(c)) for c in owned_cards.values()]
    result = check(deck, game.limits, owned_qty, owned, game.resource_label, game.sections)
    unknown = [cid for cid, _ in entries if cid not in cards]
    if unknown:
        result["issues"].insert(0, issue("error", "unknown_card", f"Unknown card ids: {', '.join(unknown)}", unknown))
        result["ok"] = False
    return result
