"""Scheduled Labs discovery, scoring and saving, isolated from the player's database."""

import asyncio
import random
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from card_deck_tester import main
from card_deck_tester import collection, db, game
from card_deck_tester.lab import discovery as lab
from card_deck_tester.model import OpeningHand
from lab_garden import CARDS, Garden


@pytest.fixture
def garden(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    g = Garden()
    g.opening_hand = OpeningHand(turn_draws=7)
    g.measure = "damage"
    monkeypatch.setattr(game, "_games", {g.key: g})
    monkeypatch.setattr(main, "plays_solo", lambda plugin: True)
    monkeypatch.setattr(lab, "wake", asyncio.Event())
    return g


@pytest.mark.parametrize("value", [0, 25, 1.5, True, "5"])
def test_frequency_rejects_non_integer_or_out_of_range_hours(value):
    with pytest.raises(ValidationError):
        lab.Frequency(hours=value)


def test_new_interval_applies_to_previous_completion_and_overdue_work_runs_once(garden, monkeypatch):
    clock = [100000]
    monkeypatch.setattr(lab, "time", SimpleNamespace(time=lambda: clock[0]))
    assert lab.interval() == 24
    asyncio.run(lab.run_due())
    first = lab.schedule()["last"]
    clock[0] += 3601
    asyncio.run(lab.run_due())
    assert lab.schedule()["last"] == first
    asyncio.run(lab.frequency(lab.Frequency(hours=1)))
    asyncio.run(lab.run_due())
    assert lab.schedule()["due"] == clock[0] + 3600
    clock[0] += 100
    asyncio.run(lab.run_due())
    assert lab.schedule()["last"]["time"] == clock[0] - 100
    asyncio.run(lab.run_now())
    asyncio.run(lab.run_due())
    assert lab.schedule()["last"]["time"] == clock[0]


def test_unshared_build_reserves_active_copies_even_for_the_random_starter(garden, monkeypatch):
    owned = {"c1": 3, "c2": 3, "c3": 3, "c4": 3, "p1": 3, "k1": 24, "k2": 24}
    monkeypatch.setattr(collection, "owned_counts", lambda key: owned)
    with db.connect() as conn:
        deck = conn.execute("INSERT INTO decks(game, name) VALUES (?, 'Active')", (garden.key,)).lastrowid
        conn.executemany("INSERT INTO deck_cards VALUES (?, ?, ?)", [(deck, "c1", 3), (deck, "k1", 17)])
    active = [("Active", [(CARDS["c1"][0], 3), (CARDS["k1"][0], 17)])]
    starter, rows = asyncio.run(lab.candidate(garden, active, False, random.Random(1)))
    assert starter.id != "c1"
    counts = {card.id: q for card, q in rows}
    assert sum(counts.values()) == 20 and "c1" not in counts and counts.get("k1", 0) <= 7
    assert all(n <= owned[key] for key, n in counts.items())


def test_each_mode_uses_the_same_seeds_and_only_complete_active_decks(garden, monkeypatch):
    calls = []
    modes = []

    async def solo(g, deck, name, turns, seed):
        calls.append((deck[0].id, turns, seed))
        return [100]

    async def build(g, active, shared, rng, seed_id=None):
        modes.append(shared)
        starter = CARDS["c2" if shared else "c3"][0]
        return starter, [(starter, 20)]

    monkeypatch.setattr(lab.battle, "solo", solo)
    monkeypatch.setattr(lab.battle, "solo_scores", lambda table: table)
    monkeypatch.setattr(lab, "candidate", build)
    with db.connect() as conn:
        for status, n in [(None, 20), (None, 19), ("draft", 20), ("lab", 20)]:
            deck = conn.execute("INSERT INTO decks(game, name, status) VALUES (?, 'Deck', ?)", (garden.key, status)).lastrowid
            conn.execute("INSERT INTO deck_cards VALUES (?, 'c1', ?)", (deck, n))
    asyncio.run(lab.discover())
    assert modes == [True, False]
    items = lab.news()["items"]
    assert len(items) == 2 and all(len(item["decks"]) == 1 for item in items)
    seed = items[0]["seed"]
    assert calls == [(key, 7, seed + i) for key in ("c1", "c2", "c3") for i in range(lab.GAMES)]


def test_only_competitive_results_appear_once_and_drafts_are_opt_in(garden):
    starter = CARDS["c1"][0]
    rows = [(starter, 3), (CARDS["k1"][0], 17)]
    benchmarks = [dict(average=n) for n in [50, 100, 900]]
    for score in [0, 89.9, 90, 110]:
        lab.save_result(garden, True, starter, rows, dict(average=score), benchmarks, 88)
    item, = lab.news()["items"]
    assert item["score"]["average"] == 90 and item["median"] == 100
    with db.connect() as conn:
        assert not conn.execute("SELECT id FROM decks").fetchall()
    deck = lab.draft(item["id"])
    assert lab.draft(item["id"]) == deck
    info, entries = main.deck_row(deck["id"])
    assert info["status"] == "draft" and dict(entries) == {"c1": 3, "k1": 17}


def test_run_now_during_a_comparison_does_not_launch_another(garden, monkeypatch):
    calls = []

    async def discover():
        calls.append(1)
        await lab.run_now()
        await lab.run_due()
        return ["Done"]

    monkeypatch.setattr(lab, "discover", discover)
    asyncio.run(lab.run_due())
    assert calls == [1]
    assert not lab.schedule()["running"]


def add_active_deck(garden):
    with db.connect() as conn:
        deck = conn.execute("INSERT INTO decks(game, name) VALUES (?, 'Active')", (garden.key,)).lastrowid
        conn.execute("INSERT INTO deck_cards VALUES (?, 'k1', 20)", (deck,))


def test_seed_queue_uses_net_ownership_and_survives_restart(garden):
    with db.connect() as conn:
        conn.execute("INSERT INTO collection(game, source, source_id, card_id) VALUES (?, 'manual', '1', 'c1')", (garden.key,))
    lab.track_additions()
    assert lab.schedule()["pending"] == 0
    with db.connect() as conn:
        conn.execute("INSERT INTO outbox(game, card_id, name, delta) VALUES (?, 'c1', 'Sproutling', 1)", (garden.key,))
        conn.execute("INSERT INTO collection(game, source, source_id, card_id, status) VALUES (?, 'manual', '2', 'c2', 'wanted')", (garden.key,))
    lab.track_additions()
    assert lab.schedule()["pending"] == 1
    assert not asyncio.run(lab.try_seed())
    db.init()
    with db.connect() as conn:
        conn.execute("DELETE FROM outbox")
        conn.execute("UPDATE collection SET quantity = 2 WHERE card_id = 'c1'")
    lab.track_additions()
    add_active_deck(garden)
    assert lab.next_seed()[1]["card_id"] == "c1"
    with db.connect() as conn:
        conn.execute("DELETE FROM collection")
    lab.track_additions()
    assert not lab.next_seed()


def test_priority_trial_forces_new_seed_in_both_modes_without_changing_schedule(garden, monkeypatch):
    add_active_deck(garden)
    owned = {"c1": 3, "c2": 3, "c3": 3, "c4": 3, "k1": 44, "k2": 24}
    monkeypatch.setattr(collection, "owned_counts", lambda key: dict(owned))
    lab.track_additions()
    owned["p1"] = 1
    lab.track_additions()
    lab.track_additions()
    assert lab.schedule()["pending"] == 1
    trials = []

    async def score(g, rows, seed):
        trials.append({c.id: q for c, q in rows})
        return {"average": 100, "batches": [100, 100]}

    monkeypatch.setattr(lab, "damage", score)
    assert asyncio.run(lab.try_seed())
    assert len(trials) == 3
    assert all(counts["p1"] == 1 for counts in trials[1:])
    assert not lab.schedule()["pending"] and lab.schedule()["due"] == 0
    assert {row["shared"] for row in lab.news()["items"]} == {True, False}


def test_priority_seed_cannot_borrow_a_reserved_copy_in_unshared_mode(garden, monkeypatch):
    monkeypatch.setattr(collection, "owned_counts", lambda key: {"k1": 20, "c1": 3, "k2": 30})
    add_active_deck(garden)
    assert asyncio.run(lab.candidate(garden, [], False, random.Random(), "k1")) is None


def test_alert_cursor_excludes_old_duplicate_and_below_target_results(garden):
    starter = CARDS["c1"][0]
    for score in (100, 100, 80):
        lab.save_result(garden, True, starter, [(starter, 1)], {"average": score}, [{"average": 100}], 10)
    cursor = lab.alerts()
    assert cursor == {"latest": 1, "items": []}
    lab.save_result(garden, False, starter, [(starter, 1)], {"average": 80}, [{"average": 100}], 11)
    assert lab.alerts(1) == cursor
    lab.save_result(garden, False, starter, [(starter, 1)], {"average": 105}, [{"average": 100}], 12)
    batch = lab.alerts(cursor["latest"])
    assert batch["items"] == [dict(id=batch["latest"], shared=False, name=starter.name, average=105, type_win=False)]
    assert lab.alerts(batch["latest"])["items"] == []


def test_type_mix_counts_copies_splits_dual_types_and_ignores_untyped_cards(garden, monkeypatch):
    kinds = {"c1": {"sun"}, "c2": {"sun", "rain"}}
    monkeypatch.setattr(garden, "card_kinds", lambda card: kinds.get(card.id))
    rows = [(CARDS[key][0], n) for key, n in [("c1", 2), ("c2", 2), ("p1", 16)]]
    assert lab.type_mix(garden, rows) == {"sun": .75, "rain": .25}
    assert not lab.type_matches({}, [{}])


@pytest.mark.parametrize("shared, rival, overlap, saved", [
    (False, 49, .75, True),
    (True, 49, .75, True),
    (False, 50, .75, False),
    (False, 51, .75, False),
    (False, 49, .74, False),
])
def test_type_comparison_requires_strict_win_and_minimum_overlap(garden, monkeypatch, shared, rival, overlap, saved):
    monkeypatch.setattr(garden, "card_kinds", lambda card: {"sun"})
    starter = CARDS["c1"][0]
    peers = [dict(name="Rival", average=rival, types={"sun": overlap, "rain": 1 - overlap}),
             dict(name="Rain", average=200, types={"rain": 1}),
             dict(name="Water", average=300, types={"water": 1})]
    lab.save_result(garden, shared, starter, [(starter, 20)], dict(average=50), peers, 42)
    items = lab.news()["items"]
    assert bool(items) == saved
    if saved:
        assert [d["name"] for d in items[0]["matches"]] == ["Rival"]
        assert items[0]["median"] == 200


def test_type_mix_weights_copies_and_splits_dual_types_without_counting_resources(garden, monkeypatch):
    from card_deck_tester.model import Card
    monkeypatch.setattr(garden, "card_kinds", lambda c: set(c.attrs["type_names"]) if c.section == "pokemon" else None)
    water = Card("w", "Water", "pokemon", attrs={"type_names": ["Water"]})
    dual = Card("d", "Dual", "pokemon", attrs={"type_names": ["Fire", "Water"]})
    energy = Card("e", "Energy", "energy", attrs={"type_names": ["Fire"]})
    assert lab.type_mix(garden, [(water, 3), (dual, 2), (energy, 50)]) == {"Water": .8, "Fire": .2}


@pytest.mark.parametrize("shared", [True, False])
def test_type_win_can_qualify_below_overall_target_in_either_mode(garden, monkeypatch, shared):
    starter = CARDS["c1"][0]
    monkeypatch.setattr(garden, "card_kinds", lambda c: {"Fire"})
    benchmarks = [dict(name="Close", average=70, types={"Fire": .75, "Water": .25}),
                  dict(name="Also close", average=60, types={"Fire": .8, "Grass": .2}),
                  dict(name="Different", average=200, types={"Fire": .74, "Grass": .26}),
                  dict(name="Other", average=220, types={"Water": 1}),
                  dict(name="Another", average=240, types={"Water": 1})]
    for average in (69, 70, 71):
        lab.save_result(garden, shared, starter, [(starter, 2)], dict(average=average), benchmarks, 12)
    result, = lab.news()["items"]
    assert result["score"]["average"] == 71 and result["type_win"]
    assert [m["name"] for m in result["matches"]] == ["Close", "Also close"]
    assert lab.alerts(0)["items"][0]["type_win"]


def test_without_similar_active_decks_the_overall_target_still_applies(garden, monkeypatch):
    monkeypatch.setattr(garden, "card_kinds", lambda c: {"Grass"})
    starter = CARDS["c1"][0]
    lab.save_result(garden, False, starter, [(starter, 1)], dict(average=40),
                    [dict(name="Other", types={"Water": 1}, average=100)], 42)
    assert not lab.news()["items"]


def test_standings_backfill_seat_swap_and_incremental_results(garden, monkeypatch):
    from card_deck_tester.lab import standings

    def save(cid, shared=False):
        card = CARDS[cid][0]
        lab.save_result(garden, shared, card, [(card, 20)], dict(average=100), [dict(average=90)], 7)

    calls = []

    async def simulate(game, decks, names, n, seed):
        calls.append(([deck[0].id for deck in decks], n, seed))
        assert all(len(deck) == 20 for deck in decks)
        return dict(wins=[7, 2] if len(calls) % 2 else [3, 6], draws=1)

    monkeypatch.setattr(lab.battle, "play_many", simulate)
    save("c1")
    save("c1", True)
    assert not asyncio.run(standings.play_next())
    save("c2")
    with db.connect() as conn:
        conn.execute("DELETE FROM lab_matchups")
        standings.enqueue(conn)
    assert asyncio.run(standings.play_next())
    assert calls[0][:2] == (["c1", "c2"], 10)
    assert calls[1] == (["c2", "c1"], 10, calls[0][2])
    results = lab.news()
    assert results["standings"] == dict(played=1, total=1, deferred=0)
    first, duplicate, other = results["items"]
    assert first["record"] == duplicate["record"]
    assert first["record"]["elo"] == pytest.approx(1506.4)
    assert other["record"]["elo"] == pytest.approx(1493.6)
    assert first["record"]["score"] == .70
    assert other["record"]["score"] == .30
    assert other["record"]["losses"] == 13 and other["record"]["draws"] == 2
    assert lab.news("newest")["items"][0]["id"] == other["id"]
    with db.connect() as conn:
        standings.enqueue(conn)
    assert not asyncio.run(standings.play_next())
    save("c3")
    assert lab.news()["items"][-1]["record"] is None
    assert lab.news()["standings"]["total"] == 3
    assert asyncio.run(standings.play_next())
    assert asyncio.run(standings.play_next())
    assert not asyncio.run(standings.play_next())
    assert len(calls) == 6
    assert all(r["record"]["opponents"] == 2 for r in lab.news()["items"])
    assert lab.alerts(0)["latest"] == 4


def test_standings_retries_missing_cards_and_ranks_before_paging(garden):
    from card_deck_tester.lab import standings

    with db.connect() as conn:
        conn.executemany("""INSERT INTO lab_discoveries(game,shared,signature,created,result)
                            VALUES (?,0,?,0,'{"cards":[{"id":"missing","quantity":1}]}')""",
                         [(garden.key, str(i)) for i in range(51)] + [("other-game", "0")])
        standings.enqueue(conn)
    assert asyncio.run(standings.play_next())
    assert lab.news()["standings"] == dict(played=0, total=810, deferred=1)
    with db.connect() as conn:
        pair = standings.schedule_pair(conn)
        standings.complete(conn, pair, (15, 5, 0))
    assert lab.news()["items"][0]["id"] == 1
    assert lab.news("newest")["items"][0]["id"] == 52
    assert len(lab.news(page=2)["items"]) == 2


def test_migrate_completed_series_once_and_retire_only_weak_lists(garden):
    from card_deck_tester.lab import standings

    with db.connect() as conn:
        conn.executemany("""INSERT INTO lab_discoveries(game,shared,signature,created,result)
                            VALUES (?,0,?,0,'{"name":"Trial","cards":[{"id":"c1","quantity":20}]}')""",
                         [(garden.key, str(i)) for i in range(23)])
        conn.executemany("""INSERT INTO lab_matchups(first_id,second_id,first_wins,second_wins,draws)
                            VALUES (1,?,0,20,0)""", [(i,) for i in range(2, 22)])
        conn.execute("INSERT INTO lab_matchups(first_id,second_id) VALUES (1,23)")
    standings.initialize()
    initial = lab.news()
    standings.initialize()
    assert lab.news()["items"] == initial["items"]
    assert initial["standings"]["played"] == 20
    assert initial["archived"] == 1
    assert all(r["id"] != 1 for r in lab.news("newest")["items"])
    retired, = lab.news("archive")["items"]
    assert retired["id"] == 1 and retired["record"]["losses"] == 400
    assert retired["record"]["elo"] < 1400
    assert lab.draft(1)["id"]
    with db.connect() as conn:
        assert conn.execute("SELECT count(*) FROM lab_matchups").fetchone()[0] == 20
        assert 1 not in standings.schedule_pair(conn)
    assert not standings.Rating(1300, 0, 380, 0, 19).retired()
    assert not standings.Rating(1400, 0, 400, 0, 20).retired()
    assert not standings.Rating(1300, 140, 260, 0, 20).retired()


def test_placement_budget_adapts_to_rating_and_seeks_stronger_opponents(garden):
    from card_deck_tester.lab import standings

    with db.connect() as conn:
        conn.executemany("""INSERT INTO lab_discoveries(game,shared,signature,created,result) VALUES (?,0,?,0,'{}')""",
                         [(garden.key, str(i)) for i in range(61)])
        standings.enqueue(conn)
        conn.execute("UPDATE lab_ratings SET remaining=0, elo=1300+id*10 WHERE id<61")
        opponents = []
        for i in range(20):
            rival, key = standings.schedule_pair(conn)
            opponents.append(rival)
            assert key == 61
            standings.complete(conn, (rival, key), (0, 20, 0))
            standings.complete(conn, (rival, key), (0, 20, 0))
        assert len(set(opponents)) == 20
        assert opponents[0] == 20 and opponents[1] == 22
        assert opponents[4] > opponents[3] + 10
        assert standings.schedule_pair(conn) is None
        assert conn.execute("SELECT opponents FROM lab_ratings WHERE id=61").fetchone()[0] == 20
    assert lab.news()["standings"] == dict(total=20, played=20, deferred=0)
