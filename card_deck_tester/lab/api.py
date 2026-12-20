"""Deck Lab's API: trial a card in a deck (with its line), and find the best deck for a card."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import battle, db
from .. import main as core
from .build import build_deck, resource_share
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
    out["swaps"] = [{**brief(c), "qty": q} for c, q in rows if c.id != card.id]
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
        others = conn.execute("SELECT d.id FROM decks d WHERE d.game = ? AND d.id != ? AND d.status IS NOT 'draft'"
                              " AND EXISTS (SELECT 1 FROM deck_cards c WHERE c.deck_id = d.id) ORDER BY d.name",
                              (game, deck_id)).fetchall()
    return [deck_id] + [r["id"] for r in others]




class BuildRequest(BaseModel):
    card_id: str
    include_in_use: bool = True   # use copies other active decks already hold
    fill_uncapped: bool = True    # top a short deck up with resource cards that have no copy limit, owned or not


@router.post("/api/games/{game_key}/lab-build")
async def lab_build(game_key: str, req: BuildRequest):
    """Build a first deck around a card from the collection (`build.build_deck`) and save it as a draft named
    "<card> (Deck Lab)". The resource share is the user's active decks' average. -> {deck_id, name, size, short,
    steps: [{id, name, image, reason}], ok, issues} (the new deck's checks)."""
    g = core.game_or_404(game_key)
    card = (await g.get_cards([req.card_id])).get(req.card_id)
    if not card:
        raise HTTPException(404, "card not found")
    with db.connect() as conn:
        mine = [r["id"] for r in conn.execute("SELECT id FROM decks WHERE game = ? AND status IS NULL", (g.key,))]
    with db.connect() as conn:
        held = [r["card_id"] for r in conn.execute(
            "SELECT DISTINCT dc.card_id FROM deck_cards dc JOIN decks d ON d.id = dc.deck_id WHERE d.game = ?", (g.key,))]
    seen = list((await g.get_cards(held)).values())
    decks = []
    for i in mine:
        rows = (await core.deck_rows(i))[1]
        decks.append([(c, q, await g.rules_for(c)) for c, q in rows])
    others = core.other_decks_cards(-1, g.key)
    built = await build_deck(g, card, others, req.include_in_use, req.fill_uncapped, resource_share(decks), seen)
    name = f"{card.name} (Deck Lab)"
    with db.connect() as conn:
        deck_id = conn.execute("INSERT INTO decks (game, name, notes, status) VALUES (?, ?, ?, 'draft')",
                               (g.key, name, f"Built around {card.name} ({card.id}) by Deck Lab")).lastrowid
        conn.executemany("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, ?, ?)",
                         [(deck_id, c.id, q) for c, q in built["cards"]])
    checked = await core.validate(deck_id)
    # The deck-size limit's message only repeats `short`
    have = built["size"] - built["short"]
    sized = {lim.message.format(have=have, name=None, min=lim.min, max=lim.max) for lim in g.limits
             if lim.selector is None and lim.per == "total"}
    return {"deck_id": deck_id, "name": name, "size": built["size"], "short": built["short"], "ok": checked["ok"],
            "issues": [i for i in checked["issues"] if i["level"] == "error" and i["message"] not in sized],
            "steps": [{"id": c.id, "name": c.name, "image": c.image, "reason": why} for c, why in built["steps"]]}
