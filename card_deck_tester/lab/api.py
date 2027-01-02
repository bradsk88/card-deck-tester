"""Deck Lab's API: trial a card in a deck (with its line), and find the best deck for a card."""

import random as rng

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import battle, db
from .. import main as core
from ..checks import check_deck
from ..model import deck_size
from .build import (StarterLimitError, build_from_rows, copy_cap, fits_kinds,
                    is_support, resource_share, support_share)
from .lines import trial_line

router = APIRouter()


TRIAL_TURNS = 10   # a trial charts the deck's score on its first this many turns


class TrialRequest(BaseModel):
    card_id: str               # the card on trial
    opponent: int | None = None   # the deck it battles; None = the deck itself and the game's other active decks, in turn
    opponents: list[int] | None = None   # with opponent None: these decks in turn (a baseline's `opponents`)
    n: int = 10                # games per swap (1-200)
    out: str | None = None     # the deck card one copy of which it replaces; None = the deck as it is
    outs: list[str] | None = None   # instead of `out`: deck cards taken out, one copy per entry
    ins: list[str] | None = None    # with `outs`: the cards put in (default the card); [] = just take them out
    seed: int = 0              # games use seeds seed..seed+n-1 (a recheck of the best swaps uses fresh ones)


@router.post("/api/decks/{deck_id}/trial")
async def trial(deck_id: int, req: TrialRequest):
    """Trial a card in a deck: `n` test battles with one copy of `out` swapped for the card (or, with no `out`, the
    deck as it is, to compare with). Against `opponent`, or with none, against the deck itself as it is and the game's
    other active decks (`trial_opponents`), one per game in turn, starting over as needed (`opponents`, returned, then fixes that list for
    the swaps). With `outs`, one copy of each of those comes out and `ins` go in (a line: the card and what it needs;
    none: how much the deck misses a card). Every swap uses seeds seed..seed+n-1 (not the same games: one card
    changed changes every shuffle). `played_in`: {card id: the games in which it was played} for the cards put in
    (the deck as it is: the card's `line`). `line` (the deck as it is only): the card and the pieces a trial brings
    so it can be played (`checks.trial_line`). -> wins, draws, average game length, `by_turn` (the
    deck's average score on each of its first TRIAL_TURNS turns, the game's `measure`), the `card`, `swaps`: the
    deck's other cards, each a swap to try, and with several opponents `opponents` [{id, name}] and
    `per_opponent` [[wins, games]] in the same order."""
    g, rows = await core.deck_rows(deck_id)
    if not g.battle_zones:
        raise HTTPException(400, f"{g.label} has no test battles yet")
    card = (await g.get_cards([req.card_id])).get(req.card_id)
    if not card:
        raise HTTPException(404, "card not found")
    deck = [c for c, q in rows for _ in range(q)]
    line = None if req.outs is not None or req.out is not None else await trial_line(g, deck, card)
    outs = req.outs if req.outs is not None else [req.out] if req.out is not None else []
    ins = [card.id] if req.ins is None and outs else req.ins or []
    for cid in outs:
        k = next((i for i, c in enumerate(deck) if c.id == cid), None)
        if k is None:
            raise HTTPException(400, "that card isn't in the deck")
        del deck[k]
    extra = await g.get_cards(ins)
    if any(cid not in extra for cid in ins):
        raise HTTPException(404, "card not found")
    deck += [extra[cid] for cid in ins]
    watch = list(dict.fromkeys(ins or [x.id for x in line or [card]]))
    d = core.deck_row(deck_id)[0]
    n = max(1, min(req.n, 200))
    if req.opponent is not None:
        g2, opp_rows = await core.deck_rows(req.opponent)
        if g.key != g2.key:
            raise HTTPException(400, "both decks must be for the same game")
        o = core.deck_row(req.opponent)[0]
        names = [d["name"], o["name"] if req.opponent != deck_id else f"{o['name']} (copy)"]
        out = await battle.play_many(g, [deck, [c for c, q in opp_rows for _ in range(q)]], names, n, req.seed,
                                     by_turn=TRIAL_TURNS, watch=watch)
    else:
        ids = req.opponents if req.opponents is not None else await trial_opponents(deck_id, d["game"])
        rotation, listed = [], []
        for i in ids:
            o = core.deck_row(i)[0]
            if o["game"] != g.key:
                raise HTTPException(400, "both decks must be for the same game")
            name = f"{o['name']} (as it is)" if i == deck_id else o["name"]
            rotation.append(([c for c, q in (await core.deck_rows(i))[1] for _ in range(q)], name))
            listed.append({"id": i, "name": name})
        out = await battle.play_many(g, [deck, None], [d["name"], None], n, req.seed, by_turn=TRIAL_TURNS,
                                     rotation=rotation, watch=watch)
        out["opponents"] = listed
    brief = lambda c: {"id": c.id, "name": c.name, "image": c.image}
    out["measure"], out["card"] = g.measure, brief(card)
    out["swaps"] = [{**brief(c), "qty": q, "resource": bool((await g.rules_for(c)).provides)} for c, q in rows if c.id != card.id]
    if line is not None:
        out["line"] = [brief(c) for c in line]
    return out


@router.get("/api/decks/{deck_id}/trial-line")
async def get_trial_line(deck_id: int, card_id: str):
    """The cards a trial of `card_id` in the deck brings in: [card] alone, or the pieces it needs first, then it."""
    g, rows = await core.deck_rows(deck_id)
    card = (await g.get_cards([card_id])).get(card_id)
    if not card:
        raise HTTPException(404, "card not found")
    line = await trial_line(g, [c for c, q in rows for _ in range(q)], card)
    return [{"id": c.id, "name": c.name, "image": c.image} for c in line]


async def trial_opponents(deck_id, game):
    """Who a trial plays when no opponent is picked: the deck itself as it is (a mirror match), then the game's other
    active decks (not drafts) that have cards, by name. Their checks don't matter: a deck with errors still plays."""
    with db.connect() as conn:
        others = conn.execute("SELECT d.id FROM decks d WHERE d.game = ? AND d.id != ? AND d.status IS NULL"
                              " AND EXISTS (SELECT 1 FROM deck_cards c WHERE c.deck_id = d.id) ORDER BY d.name",
                              (game, deck_id)).fetchall()
    return [deck_id] + [r["id"] for r in others]




class BuildRequest(BaseModel):
    card_id: str | None = None
    source_deck_id: int | None = None
    unlimited_basics: bool = True
    include_in_use: bool = True   # use copies other active decks already hold


async def starting_cards(game, req):
    if (req.source_deck_id is None) == (req.card_id is None):
        raise HTTPException(422, "Choose one card or one incomplete deck.")
    if req.source_deck_id is None:
        card = (await game.get_cards([req.card_id])).get(req.card_id)
        if not card:
            raise HTTPException(404, "card not found")
        return [(card, 1)], card.name, f"{card.name} ({card.id})"
    source, entries = core.deck_row(req.source_deck_id)
    if source["game"] != game.key or source["status"] == "lab":
        raise HTTPException(404, "deck not found")
    if not entries or sum(q for _, q in entries) >= deck_size(game.limits):
        raise HTTPException(400, "Choose a nonempty deck below the deck size limit.")
    cards = await game.get_cards([cid for cid, _ in entries])
    if any(cid not in cards for cid, _ in entries):
        raise HTTPException(400, "Some starting cards could not be loaded. Refresh the deck and try again.")
    return [(cards[cid], q) for cid, q in entries], source["name"] + " (Labs)", source["name"]


@router.post("/api/games/{game_key}/lab-build")
async def lab_build(game_key: str, req: BuildRequest):
    """Create a separate Lab draft and protect its starting cards during selection rounds."""
    g = core.game_or_404(game_key)
    starters, name, origin = await starting_cards(g, req)
    starter_ids = {c.id for c, _ in starters}
    with db.connect() as conn:
        conn.execute("DELETE FROM decks WHERE status = 'lab' AND updated_at < datetime('now', '-1 day')")
        mine = [r["id"] for r in conn.execute("SELECT id FROM decks WHERE game = ? AND status IS NULL", (g.key,))]
    decks = []
    for i in mine:
        if i == req.source_deck_id:
            continue
        rows = (await core.deck_rows(i))[1]
        decks.append([(c, q, await g.rules_for(c)) for c, q in rows])
    others = core.other_decks_cards(-1, g.key)
    favour = {}   # card id: how many of the user's decks hold it
    for d in decks:
        for c, _, _ in d:
            favour[c.id] = favour.get(c.id, 0) + 1
    try:
        built = await build_from_rows(g, starters, others, req.include_in_use,
                                      resource_share(decks), support_share(decks), favour, req.unlimited_basics)
    except StarterLimitError as exc:
        raise HTTPException(400, str(exc)) from exc
    with db.connect() as conn:
        deck_id = conn.execute("INSERT INTO decks (game, name, notes, status) VALUES (?, ?, ?, 'lab')",
                               (g.key, name, f"Built around {origin} by Deck Lab")).lastrowid
        conn.execute("INSERT INTO deck_tags (deck_id, tag) VALUES (?, ?)", (deck_id, db.LAB_TAG))
        conn.executemany("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, ?, ?)",
                         [(deck_id, c.id, q) for c, q in built["cards"]])
    checked = await core.deck_checks(deck_id)
    # The deck-size limit's message only repeats `short`
    have = built["size"] - built["short"]
    sized = {lim.message.format(have=have, name=None, min=lim.min, max=lim.max) for lim in g.limits
             if lim.selector is None and lim.per == "total"}
    kept = [c.id for c, why in built["steps"] if why == "The card to build around" or why.startswith("Needed for ")]
    opponents = None
    if req.source_deck_id is not None:
        opponents = [i for i in await trial_opponents(deck_id, g.key) if i != req.source_deck_id]
    return {"deck_id": deck_id, "name": name, "opponents": opponents, "size": built["size"], "short": built["short"], "ok": checked["ok"],
            "kept": list(dict.fromkeys(kept)), "basic_stock": built["basic_stock"],
            # errors, and what the card built around still wants (e.g. cards its attack counts, none owned)
            "issues": [i for i in checked["issues"] if (i["level"] == "error" and i["message"] not in sized)
                       or (i["rule"] == "want" and starter_ids.intersection(i["cards"]))],
            "steps": [{"id": c.id, "name": c.name, "image": c.image, "reason": why} for c, why in built["steps"]]}


@router.get("/api/games/{game_key}/lab-owned")
def lab_owned(game_key: str):
    """How many different cards the collection holds for the game: the most selection rounds Build around can use."""
    g = core.game_or_404(game_key)
    return {"cards": sum(1 for q in core.collection.owned_counts(g.key).values() if q > 0)}


@router.get("/api/decks/{deck_id}/in-use")
def in_use(deck_id: int, ids: str = ""):
    """Which of the cards (comma-separated `ids`) the game's other active decks already hold, for Build around's
    Choose step -> {card id: {owned, decks: [{id, name, qty}]}}; a card no other active deck holds is left out."""
    d, _ = core.deck_row(deck_id)
    others = core.other_decks_cards(deck_id, d["game"])
    owned = core.collection.owned_counts(d["game"])
    return {cid: {"owned": owned.get(cid, 0), "decks": [{"id": i, "name": name, "qty": q} for name, q, i in others[cid]]}
            for cid in dict.fromkeys(ids.split(",")) if cid in others}


@router.get("/api/games/{game_key}/battle-gaps")
async def battle_gaps(game_key: str, ids: str = ""):
    """What of each card (comma-separated `ids`) test battles don't play yet (`Game.battle_gaps`) -> {card id: [gap]};
    a card with none, or not found, is left out."""
    g = core.game_or_404(game_key)
    cards = await g.get_cards([i for i in dict.fromkeys(ids.split(",")) if i])
    out = {cid: await g.battle_gaps(c) for cid, c in cards.items()}
    return {cid: gaps for cid, gaps in out.items() if gaps}


@router.get("/api/decks/{deck_id}/lab-candidates")
async def lab_candidates(deck_id: int, include_in_use: bool = True, limit: int = 12, random: bool = False,
                         exclude: str = ""):
    """Cards a selection round may swap into the deck, best first: the deck checks' suggestions from the collection
    (a card, or with what it needs first, its line) that the deck's resources can pay for, with a free copy of each
    card of the line (or, with `include_in_use`, any owned copy), and, for a resource card, that provide only what the deck's do; then another copy of each deck card that isn't a resource card, while owned
    copies and the copy limit allow; a quarter of the places go to owned support cards the deck lacks (`is_support`).
    -> [{id, name, image, reason, line: [{id, name}], prerequisites first, the card
    last, resource: whether the card is a resource card}]
    With `random`: `limit` owned cards drawn at random instead, not in `exclude` (comma-separated ids), with a free
    copy and still under the copy limit, no ranking, filter or support share (Replace's "Try more")."""
    g, rows = await core.deck_rows(deck_id)
    others = core.other_decks_cards(deck_id, g.key)
    result = await check_deck(g, [(c.id, q) for c, q in rows], others)
    owned = core.collection.owned_counts(g.key)
    used = {cid: sum(u[1] for u in uses) for cid, uses in others.items()}
    free = lambda cid: owned.get(cid, 0) - (0 if include_in_use else used.get(cid, 0))
    if random:
        return await random_candidates(g, rows, owned, free, {x for x in exclude.split(",") if x}, max(1, limit))
    rules = {c.id: await g.rules_for(c) for c, _ in rows}
    kinds = set().union(*(r.provides.resources for r in rules.values() if r.provides))
    cands = await g.get_cards([s["card_id"] for s in result["suggestions"]])

    async def on_kind(cid):   # as the build keeps it: a resource card provides only what the deck's resource cards do,
        if cid not in cands:  # another card suits them (fits_kinds)
            return True
        r = await g.rules_for(cands[cid])
        return (not kinds or r.provides.resources <= kinds) if r.provides else fits_kinds(g, cands[cid], r, kinds)
    out = [{"id": s["card_id"], "name": s["name"], "image": s["image"], "reason": s["reason"],
            "line": [{"id": x["card_id"], "name": x["name"]} for x in s["line"]]}
           for s in result["suggestions"]
           if not s.get("unpaid") and all(free(x["card_id"]) > 0 for x in s["line"])
           and (include_in_use or not s.get("in_use")) and await on_kind(s["card_id"])]
    for c, q in rows:
        cap = copy_cap(g.limits, c)
        copies = sum(n for x, n in rows if x.name == c.name)
        if not rules[c.id].provides and q < free(c.id) and (cap is None or copies < cap):
            out.append({"id": c.id, "name": c.name, "image": c.image, "reason": f"Another copy ({q} in the deck)",
                        "line": [{"id": c.id, "name": c.name}]})
    # Support cards (no cost, no resource) the deck lacks: no check suggests one, so a round would never try them;
    # a quarter of the round's places, ranked by fit and then availability
    listed = {x["id"] for x in out} | {c.id for c, _ in rows}
    pool = await g.get_cards([cid for cid in owned if cid not in listed and free(cid) > 0])
    prules = {cid: await g.rules_for(c) for cid, c in pool.items()}
    held = [c for c, _ in rows]
    fits = {cid: g.support_fit(c, held) for cid, c in {**cands, **pool, **{c.id: c for c in held}}.items()}
    out = [x for x in out if fits.get(x["id"]) is not None]
    for x in out:
        x["reason"] = fits[x["id"]][1] or x["reason"]
    support = [c for c in pool.values() if is_support(prules[c.id])
               and not prules[c.id].requirements and fits[c.id] is not None]
    support.sort(key=lambda c: (-fits[c.id][0], -free(c.id), c.name))
    support = [{"id": c.id, "name": c.name, "image": c.image,
                "reason": fits[c.id][1] or f"{g.support_label} not in the deck",
                "line": [{"id": c.id, "name": c.name}]} for c in support][:max(1, limit // 4)]
    limit = max(1, limit)
    out = out[:limit - len(support)] + support if support else out[:limit]
    known = {**cands, **pool, **{c.id: c for c, _ in rows}}
    for x in out:   # a resource card: the build's rounds swap it only for another resource card
        x["resource"] = x["id"] in known and bool((await g.rules_for(known[x["id"]])).provides)
    return out


async def random_candidates(g, rows, owned, free, exclude, limit):
    """`limit` owned cards at random, not in `exclude`, each with a free copy and room under its copy limit."""
    in_deck, by_name = {c.id: q for c, q in rows}, {}
    for c, q in rows:   # the copy limit counts a name's printings together
        by_name[c.name] = by_name.get(c.name, 0) + q
    pool = await g.get_cards([cid for cid in owned if cid not in exclude and free(cid) > in_deck.get(cid, 0)])
    pool = [c for c in pool.values() if (cap := copy_cap(g.limits, c)) is None or by_name.get(c.name, 0) < cap]
    return [{"id": c.id, "name": c.name, "image": c.image, "reason": "Picked at random",
             "line": [{"id": c.id, "name": c.name}]} for c in rng.sample(pool, min(limit, len(pool)))]


@router.post("/api/decks/{deck_id}/lab-finish")
def lab_finish(deck_id: int):
    """A Lab deck's selection rounds are done: it becomes a draft, in the decks list."""
    core.deck_row(deck_id)
    with db.connect() as conn:
        conn.execute("UPDATE decks SET status = 'draft', updated_at = datetime('now') WHERE id = ? AND status = 'lab'",
                     (deck_id,))
    return {"ok": True}


class SwapRequest(BaseModel):
    outs: list[str]   # one copy of each leaves
    ins: list[str]    # one copy of each comes in


@router.post("/api/decks/{deck_id}/lab-swap")
def lab_swap(deck_id: int, req: SwapRequest):
    """A selection round keeps a swap: one copy of each of `outs` leaves the Lab deck and one of each of `ins` comes
    in (a line: the card and what it needs)."""
    d, entries = core.deck_row(deck_id)
    if d["status"] != "lab":
        raise HTTPException(400, "only a deck Deck Lab is still building")
    qty = dict(entries)
    for cid in req.outs:
        if qty.get(cid, 0) < 1:
            raise HTTPException(400, "that card isn't in the deck")
        qty[cid] -= 1
    for cid in req.ins:
        qty[cid] = qty.get(cid, 0) + 1
    with db.connect() as conn:
        conn.execute("DELETE FROM deck_cards WHERE deck_id = ?", (deck_id,))
        conn.executemany("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, ?, ?)",
                         [(deck_id, cid, q) for cid, q in qty.items() if q > 0])
        conn.execute("UPDATE decks SET updated_at = datetime('now') WHERE id = ?", (deck_id,))
    return {"ok": True}
