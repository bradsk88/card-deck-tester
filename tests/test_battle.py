"""Test battles: the table records each step for the page to replay. Uses a made-up game (Orchard)."""

import asyncio

from card_deck_tester import battle
from card_deck_tester.battle import BattleZone, Table
from card_deck_tester.game import Game
from card_deck_tester.lab import api as lab_api
from card_deck_tester.model import Card

ZONES = [BattleZone("deck", "Deck", "pile", hidden=True, area="right"), BattleZone("hand", "Hand", "hand", line=2),
         BattleZone("front", "Front", "slot"), BattleZone("rows", "Rows", "row", line=1),
         BattleZone("compost", "Compost", "pile", area="right", line=1)]
SAPLING = Card("o-1", "Sapling", "tree")
OAK = Card("o-2", "Oak", "tree")
RAIN = Card("o-3", "Rain", "weather")


class Orchard(Game):
    """Each turn: draw one, plant it in front if the front is empty, else rain on the front tree; a tree with
    3 rain is grown and wins. A deck that runs out loses."""
    key, label = "orchard", "Orchard"
    battle_zones = ZONES

    async def play_battle(self, t):
        for p in (0, 1):
            t.shuffle(p)
        p = 0
        while True:
            t.next_turn(p)
            drawn = t.draw(p)
            if not drawn:
                return t.end(1 - p, f"{t.names[p]} has no cards left.")
            card = drawn[0]
            front = t.zone(p, "front")
            with t.step(f"{t.names[p]} plays {card.card.name}", p):
                if not front:
                    t.move(card, "front")
                else:
                    t.attach(card, front[0])
                    if len(front[0].attached) >= 3:
                        return t.end(p, f"{t.names[p]}'s tree is grown.")
            p = 1 - p


def run(coro):
    return asyncio.run(coro)


def deck(n=10):
    return [SAPLING] * n


def test_a_game_records_steps_and_a_winner():
    t = run(battle.play(Orchard(), [deck(), deck()], ["You", "Them"], seed=4))
    assert t.winner == 0 and t.reason == "You's tree is grown."
    assert t.turn == 7          # turns 1, 3, 5, 7 for player 0: plant, then three on top
    d = t.to_dict()
    assert d["steps"][0]["ops"][0]["op"] == "shuffle"
    assert d["steps"][-1]["ops"][-1] == {"op": "end", "winner": 0}   # joins the step it ends in
    turn_logs = [s["log"] for s in d["steps"] if s["ops"] and s["ops"][0]["op"] == "turn"]
    assert turn_logs[:2] == ["Turn 1: You", "Turn 2: Them"]
    assert set(d["cards"]) == {"o-1"} and len(d["pieces"]) == 20
    assert len(d["start"][0]["deck"]) == 10


def test_same_seed_same_game():
    a = run(battle.play(Orchard(), [deck(), deck()], ["A", "B"], seed=9)).to_dict()
    b = run(battle.play(Orchard(), [deck(), deck()], ["A", "B"], seed=9)).to_dict()
    assert a["steps"] == b["steps"]


def test_running_out_of_cards_loses():
    t = run(battle.play(Orchard(), [deck(2), deck(2)], ["A", "B"], seed=1))
    assert (t.winner, t.reason) == (1, "A has no cards left.")


def test_a_game_past_the_turn_limit_is_a_draw(monkeypatch):
    monkeypatch.setattr(battle, "MAX_TURNS", 3)
    t = run(battle.play(Orchard(), [deck(), deck()], ["A", "B"], seed=1))
    assert t.winner is None and t.turn == 3 and "draw" in t.reason


def test_moves_carry_attached_and_under_pieces():
    t = Table(ZONES, [[SAPLING, OAK, RAIN], []], ["A", "B"], seed=1)
    sapling, oak, rain = t.zone(0, "deck")
    t.move(sapling, "front")
    t.attach(rain, sapling)
    t.mark(sapling, 30)
    t.stack(oak, sapling)                   # the oak grows from the sapling: takes its place, rain and marks
    assert t.zone(0, "front") == [oak] and oak.under == [sapling] and oak.attached == [rain] and oak.marks == 30
    t.move(oak, "rows")                     # what is on it moves with it
    assert t.zone(0, "rows") == [oak] and oak.attached == [rain] and oak.marks == 30
    t.move(oak, "compost", spill=True)      # everything comes off into the pile
    assert t.zone(0, "compost") == [oak, rain, sapling] and t.zone(0, "rows") == []
    assert oak.attached == [] and oak.under == [] and oak.marks == 0
    assert [o["op"] for s in t.steps for o in s["ops"]] == ["move", "attach", "marks", "stack", "move", "move", "move", "move"]


def test_swap_trades_places():
    t = Table(ZONES, [[SAPLING, OAK], []], ["A", "B"], seed=1)
    a, b = t.zone(0, "deck")
    t.move(a, "front")
    t.move(b, "rows")
    t.swap(a, b)
    assert t.zone(0, "front") == [b] and t.zone(0, "rows") == [a] and a.zone == "rows"


def test_reveal_and_flip_are_ops_on_the_table():
    t = Table(ZONES, [[SAPLING], []], ["A", "B"], seed=1)
    (a,) = t.zone(0, "deck")
    with t.step("A plays Sapling."):
        t.reveal(a)
        heads = t.flip("Who goes first")
    assert t.steps[-1]["ops"] == [{"op": "reveal", "uid": a.uid}, {"op": "flip", "heads": heads, "label": "Who goes first"}]


def test_play_many_counts_wins_and_turns():
    r = run(battle.play_many(Orchard(), [deck(), deck()], ["A", "B"], 20))
    assert r["n"] == 20 and sum(r["wins"]) + r["draws"] == 20 and r["wins"][0] == 20 and r["avg_turns"] == 7


class StockedOrchard(Orchard):
    async def get_card(self, card_id):
        return {"o-1": SAPLING}.get(card_id)


def test_battle_api_plays_two_saved_decks(tmp_path, monkeypatch):
    from card_deck_tester import db, main
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    with db.connect() as c:
        ids = [c.execute("INSERT INTO decks (game, name) VALUES ('orchard', ?)", (n,)).lastrowid for n in ("Apples", "Pears")]
        for i in ids:
            c.execute("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, 'o-1', 10)", (i,))
    monkeypatch.setattr(main, "game_or_404", lambda key: StockedOrchard())
    one = run(main.play_battle(main.BattleRequest(decks=ids, seed=4)))
    assert one["names"] == ["Apples", "Pears"] and one["winner"] == 0 and len(one["pieces"]) == 20
    same = run(main.play_battle(main.BattleRequest(decks=[ids[0], ids[0]], seed=4)))
    assert same["names"] == ["Apples", "Apples (copy)"]
    many = run(main.play_battles(main.BattleRequest(decks=ids, n=5)))
    assert many["wins"] == [5, 0] and many["names"] == ["Apples", "Pears"]


class TrialOrchard(Orchard):
    async def get_card(self, card_id):
        return {c.id: c for c in (SAPLING, OAK, RAIN)}.get(card_id)


def test_trial_swaps_one_copy_of_each_deck_card(tmp_path, monkeypatch):
    import pytest
    from fastapi import HTTPException
    from card_deck_tester import db, main
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    with db.connect() as c:
        mine = c.execute("INSERT INTO decks (game, name) VALUES ('orchard', 'Apples')").lastrowid
        opp = c.execute("INSERT INTO decks (game, name) VALUES ('orchard', 'Pears')").lastrowid
        c.execute("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, 'o-1', 9), (?, 'o-2', 1)", (mine, mine))
        c.execute("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, 'o-1', 10)", (opp,))
    monkeypatch.setattr(main, "game_or_404", lambda key: TrialOrchard())
    base = run(lab_api.trial(mine, lab_api.TrialRequest(card_id="o-3", opponent=opp, n=4)))
    assert base["n"] == 4 and sum(base["wins"]) + base["draws"] == 4
    assert [s["id"] for s in base["swaps"]] == ["o-1", "o-2"] and base["swaps"][0]["qty"] == 9
    swap = run(lab_api.trial(mine, lab_api.TrialRequest(card_id="o-3", opponent=opp, n=4, out="o-2")))
    assert swap["n"] == 4
    on_trial = run(lab_api.trial(mine, lab_api.TrialRequest(card_id="o-1", opponent=opp, n=2)))
    assert [s["id"] for s in on_trial["swaps"]] == ["o-2"]     # the card on trial isn't a swap for itself
    with pytest.raises(HTTPException):
        run(lab_api.trial(mine, lab_api.TrialRequest(card_id="o-3", opponent=opp, out="o-9")))


def test_trial_against_all_plays_itself_and_the_other_active_decks_in_turn(tmp_path, monkeypatch):
    from card_deck_tester import db, main
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    with db.connect() as c:
        ids = [c.execute("INSERT INTO decks (game, name) VALUES ('orchard', ?)", (n,)).lastrowid for n in ("Apples", "Figs", "Pears", "Plums", "Empty")]
        for i in ids[:4]:
            c.execute("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, 'o-1', 10)", (i,))
        c.execute("UPDATE decks SET status = 'draft' WHERE id = ?", (ids[3],))
    monkeypatch.setattr(main, "game_or_404", lambda key: TrialOrchard())
    base = run(lab_api.trial(ids[0], lab_api.TrialRequest(card_id="o-3", n=5)))
    # The deck itself (a mirror match) and the other active decks with cards: not the draft, not the empty deck
    assert [o["name"] for o in base["opponents"]] == ["Apples (as it is)", "Figs", "Pears"]
    assert [g for _, g in base["per_opponent"]] == [2, 2, 1] and base["wins"][0] == sum(w for w, _ in base["per_opponent"])
    swap = run(lab_api.trial(ids[0], lab_api.TrialRequest(card_id="o-3", n=5, out="o-1", opponents=[ids[2]])))
    assert swap["opponents"] == [{"id": ids[2], "name": "Pears"}] and swap["per_opponent"][0][1] == 5


SAPLING2 = Card("o-4", "Sapling", "tree")   # another printing of Sapling


class Grove(TrialOrchard):
    """An Oak grows from a Sapling: it needs one in the deck. Notes each card played, for `played_in`."""
    async def get_card(self, card_id):
        return {c.id: c for c in (SAPLING, OAK, RAIN, SAPLING2)}.get(card_id)

    async def search(self, query):
        return [c for c in (SAPLING2, SAPLING, OAK, RAIN) if query.lower() in c.name.lower()]

    async def card_rules(self, card):
        from card_deck_tester.model import CardRules, Condition, Requirement, Route, Selector
        if card.name != "Oak":
            return CardRules()
        return CardRules(requirements=[Requirement("grows from", [Route([Condition(Selector.of("Sapling"), "Sapling")])])])

    async def play_battle(self, t):
        draw = t.draw

        def draw_and_play(p, *a, **kw):     # every card drawn counts as played
            got = draw(p, *a, **kw)
            for x in got:
                t.played(x)
            return got
        t.draw = draw_and_play
        return await super().play_battle(t)


def test_trial_brings_the_line_and_counts_plays(tmp_path, monkeypatch):
    from card_deck_tester import db, main
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    with db.connect() as c:
        mine = c.execute("INSERT INTO decks (game, name) VALUES ('orchard', 'Rainy')").lastrowid
        opp = c.execute("INSERT INTO decks (game, name) VALUES ('orchard', 'Pears')").lastrowid
        c.execute("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, 'o-3', 10)", (mine,))
        c.execute("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, 'o-1', 10)", (opp,))
    monkeypatch.setattr(main, "game_or_404", lambda key: Grove())
    # Nothing owned: the Sapling is the first printing a name search finds
    base = run(lab_api.trial(mine, lab_api.TrialRequest(card_id="o-2", opponent=opp, n=4)))
    assert [x["id"] for x in base["line"]] == ["o-4", "o-2"] and base["played_in"] == {"o-4": 0, "o-2": 0}
    # An owned printing comes first
    with db.connect() as c:
        c.execute("INSERT INTO collection (game, source, source_id, card_id, name, quantity) VALUES ('orchard', 'cardhub', 'x', 'o-1', 'Sapling', 1)")
    base = run(lab_api.trial(mine, lab_api.TrialRequest(card_id="o-2", opponent=opp, n=4)))
    assert [x["id"] for x in base["line"]] == ["o-1", "o-2"]
    line = run(lab_api.trial(mine, lab_api.TrialRequest(card_id="o-2", opponent=opp, n=4, outs=["o-3", "o-3"], ins=["o-1", "o-2"])))
    assert set(line["played_in"]) == {"o-1", "o-2"} and 0 < line["played_in"]["o-1"] <= 4
    missed = run(lab_api.trial(mine, lab_api.TrialRequest(card_id="o-2", opponent=opp, n=4, outs=["o-3"], ins=[])))
    assert missed["n"] == 4 and "line" not in missed


class ChoosingOrchard(StockedOrchard):
    """Orchard where each turn's player picks: play the drawn card, or keep it in hand (the AI always plays it).
    Keeping is off when the hand is full (3)."""
    async def play_battle(self, t):
        for p in (0, 1):
            t.shuffle(p)
        p = 0
        while True:
            t.next_turn(p)
            drawn = t.draw(p)
            if not drawn:
                return t.end(1 - p, f"{t.names[p]} has no cards left.")
            full = len(t.zone(p, "hand")) > 3
            pick = t.choose(p, "Play the card you drew?", [
                {"id": "play", "label": "Play it", "uids": [drawn[0].uid]},
                {"id": "keep", "label": "Keep it", "uids": [drawn[0].uid], **({"off": "Hand is full"} if full else {})}])
            if pick == "keep":
                p = 1 - p
                continue
            front = t.zone(p, "front")
            with t.step(f"{t.names[p]} plays {drawn[0].card.name}", p):
                if not front:
                    t.move(drawn[0], "front")
                else:
                    t.attach(drawn[0], front[0])
                    if len(front[0].attached) >= 3:
                        return t.end(p, f"{t.names[p]}'s tree is grown.")
            p = 1 - p


def test_a_live_game_stops_at_the_persons_first_choice():
    t = run(battle.live(ChoosingOrchard(), [deck(), deck()], ["You", "AI"], 4, []))
    d = t.to_dict()
    assert t.winner is None and not t.reason
    assert d["pending"]["p"] == 0 and d["pending"]["prompt"] == "Play the card you drew?"
    assert [o["id"] for o in d["pending"]["options"]] == ["play", "keep"]
    assert d["humans"] == [0] and d["choices"] == []


def test_a_live_game_replays_its_choices_and_the_ai_plays_its_own_seat():
    one = run(battle.live(ChoosingOrchard(), [deck(), deck()], ["You", "AI"], 4, ["keep"])).to_dict()
    two = run(battle.live(ChoosingOrchard(), [deck(), deck()], ["You", "AI"], 4, ["keep", "play"])).to_dict()
    assert two["steps"][:len(one["steps"])] == one["steps"]      # the same game, one choice further
    assert one["pending"]["p"] == 0 and two["pending"]["p"] == 0  # the AI's turns ran between them
    assert any(s["log"] == "AI plays Sapling" for s in one["steps"])


def test_a_live_game_plays_to_the_end_with_enough_choices():
    t = run(battle.live(ChoosingOrchard(), [deck(), deck()], ["You", "AI"], 4, ["play"] * 4))
    assert t.pending is None and t.winner == 0 and t.reason == "You's tree is grown."


def test_a_live_choice_that_doesnt_fit_is_undone_with_the_ones_after_it():
    """A game begun before an update that asks a new question: the choice that no longer fits and every one after it
    are undone, and that question is asked again, rather than the game stopping for good (pic11)."""
    t = run(battle.live(ChoosingOrchard(), [deck(), deck()], ["You", "AI"], 4, ["dance", "play"]))
    assert t.dropped == 2 and t.choices == [] and t.pending["p"] == 0
    t = run(battle.live(ChoosingOrchard(), [deck(), deck()], ["You", "AI"], 4, ["keep"] * 4))   # hand full after 3: keeping is off
    assert t.dropped == 1 and t.choices == ["keep"] * 3 and t.pending
    d = run(battle.live(ChoosingOrchard(), [deck(), deck()], ["You", "AI"], 4, ["play"] * 5)).to_dict()   # more than the game takes
    assert d["dropped"] == 1 and d["choices"] == ["play"] * 4 and d["winner"] == 0


def test_live_battle_api(tmp_path, monkeypatch):
    import pytest
    from fastapi import HTTPException
    from card_deck_tester import db, main
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    with db.connect() as c:
        ids = [c.execute("INSERT INTO decks (game, name) VALUES ('orchard', ?)", (n,)).lastrowid for n in ("Apples", "Pears")]
        for i in ids:
            c.execute("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, 'o-1', 10)", (i,))
    monkeypatch.setattr(main, "game_or_404", lambda key: ChoosingOrchard())
    first = run(main.play_live_battle(main.BattleRequest(decks=ids)))
    assert first["pending"]["p"] == 0 and isinstance(first["seed"], int)
    nxt = run(main.play_live_battle(main.BattleRequest(decks=ids, seed=first["seed"], choices=["play"])))
    assert nxt["steps"][:len(first["steps"])] == first["steps"] and nxt["choices"] == ["play"]
    stale = run(main.play_live_battle(main.BattleRequest(decks=ids, seed=first["seed"], choices=["dance"])))
    assert stale["dropped"] == 1 and stale["choices"] == [] and stale["pending"]      # undone and asked again, not a 400


def test_tags_show_while_in_the_main_zone_and_come_off_when_it_leaves():
    from card_deck_tester.battle import BattleZone, Table
    from card_deck_tester.model import Card
    zones = [BattleZone("deck", "Deck", "pile"), BattleZone("front", "Front", "slot", tall=True, main=True), BattleZone("row", "Row", "row")]
    t = Table(zones, [[Card(str(i), f"c{i}", "g") for i in range(3)], []], ["A", "B"], 1)
    a, b, c = t.zone(0, "deck")
    t.move(a, "front"); t.move(b, "row")
    t.tag(a, ["Sleepy"])
    assert t.steps[-1]["ops"][-1] == {"op": "tags", "uid": a.uid, "tags": ["Sleepy"]}
    t.swap(a, b)
    assert a.tags == [] and t.steps[-1]["ops"][-1] == {"op": "tags", "uid": a.uid, "tags": []}
    t.tag(b, ["Sleepy"]); t.stack(c, b)
    assert b.tags == [] and c.tags == []


def test_play_many_on_workers_matches_one_after_another(monkeypatch):
    """Test battles on several cores (dev, 2026-12-21: Deck Lab on parallel processors): each game keeps its seed,
    so the result is the same; BATTLE_WORKERS=1 plays them in the server."""
    mixed = [SAPLING] * 4 + [OAK] * 3 + [RAIN] * 5
    rotation = [([RAIN] * 6 + [OAK] * 6, "Wet"), ([SAPLING] * 12, "Dry"), (mixed[::-1], "Mixed")]
    from parallel_orchard import ParallelOrchard
    args = (ParallelOrchard(), [mixed, None], ["Me", None], 30, 5)
    kw = dict(by_turn=6, rotation=rotation, watch=["o-3", "o-2", "o-9"])
    monkeypatch.setenv("BATTLE_WORKERS", "1")
    one = run(battle.play_many(*args, **kw))
    assert battle._pool is None
    monkeypatch.setenv("BATTLE_WORKERS", "3")
    many = run(battle.play_many(*args, **kw))
    assert battle._pool is not None and many == one
    assert one["played_in"]["o-3"] > 0 and one["played_in"]["o-9"] == 0 and len(one["per_opponent"]) == 3 and one["by_turn"]
