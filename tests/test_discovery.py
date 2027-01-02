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

    async def build(g, active, shared, rng):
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
