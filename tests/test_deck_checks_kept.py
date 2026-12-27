"""A deck's checks are kept until something they read changes (db.data_version, counted by triggers), and the decks
list reads every deck's latest analysis at once."""

import asyncio
import json

import pytest

from card_deck_tester import db, main


@pytest.fixture
def decks(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(main, "_checks", {})
    db.init()
    ids = {}
    with db.connect() as c:
        for name in ("Apples", "Pears"):
            ids[name] = c.execute("INSERT INTO decks (game, name) VALUES ('orchard', ?)", (name,)).lastrowid
            c.execute("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, 'o-1', 2)", (ids[name],))
    return ids


def test_every_change_to_a_checked_table_counts_and_others_dont(decks):
    changes = [
        "UPDATE decks SET notes = 'tart' WHERE name = 'Apples'",
        "INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (1, 'o-2', 1)",
        "UPDATE deck_cards SET quantity = 3 WHERE card_id = 'o-2'",
        "DELETE FROM deck_cards WHERE card_id = 'o-2'",
        "INSERT INTO collection (game, source, source_id, card_id) VALUES ('orchard', 'manual', 'm1', 'o-1')",
        "UPDATE collection SET quantity = 2",
        "INSERT INTO outbox (game, card_id, delta) VALUES ('orchard', 'o-1', -1)",
        "DELETE FROM outbox",
        "DELETE FROM collection",
    ]
    for sql in changes:
        before = db.data_version()
        with db.connect() as c:
            c.execute(sql)
        assert db.data_version() > before, sql
    before = db.data_version()
    with db.connect() as c:
        c.execute("INSERT INTO deck_tags (deck_id, tag) VALUES (1, 'red')")
        c.execute("INSERT INTO settings (key, value) VALUES ('k', 'v')")
    assert db.data_version() == before
    db.init()   # a restart keeps the count and its triggers
    assert db.data_version() == before


def test_a_rewrite_with_the_same_values_doesnt_count(decks):
    """The card sync on each open rewrites every collection row (a new synced_at): the checks stay kept."""
    upsert = """INSERT INTO collection (game, source, source_id, card_id, quantity, synced_at)
                VALUES ('orchard', 'cardhub', 'c1', 'o-1', ?, datetime('now', ?))
                ON CONFLICT(source, source_id) DO UPDATE SET card_id = excluded.card_id, quantity = excluded.quantity,
                  synced_at = excluded.synced_at"""
    with db.connect() as c:
        c.execute(upsert, (1, "-1 day"))
    before = db.data_version()
    with db.connect() as c:
        c.execute(upsert, (1, "+0 seconds"))
        c.execute("UPDATE decks SET updated_at = datetime('now', '+1 hour'), publish_note = 'card-hub is down'")
        c.execute("UPDATE deck_cards SET quantity = quantity")
    assert db.data_version() == before
    with db.connect() as c:
        c.execute(upsert, (2, "+0 seconds"))
    assert db.data_version() == before + 1
    with db.connect() as c:   # a column a migration added (decks.alternate_of) is compared too
        c.execute("UPDATE decks SET alternate_of = 1 WHERE name = 'Pears'")
    assert db.data_version() == before + 2


def test_checks_are_kept_until_what_they_read_changes(decks, monkeypatch):
    worked = []

    async def check_deck(game, entries, others=None, alternates=((), None)):
        worked.append(dict(entries))
        return {"issues": [], "cards": dict(entries)}

    monkeypatch.setattr(main, "check_deck", check_deck)
    monkeypatch.setattr(main, "game_or_404", lambda key: object())
    answer = lambda: json.loads(asyncio.run(main.validate(decks["Apples"])).body)

    assert answer() == answer() == {"issues": [], "cards": {"o-1": 2}}
    assert len(worked) == 1
    with db.connect() as c:   # another deck's cards: this deck's shared copies may change
        c.execute("UPDATE deck_cards SET quantity = 4 WHERE deck_id = ?", (decks["Pears"],))
    answer()
    with db.connect() as c:
        c.execute("UPDATE deck_cards SET quantity = 3 WHERE deck_id = ?", (decks["Apples"],))
    assert answer()["cards"] == {"o-1": 3}
    with db.connect() as c:   # the collection
        c.execute("INSERT INTO collection (game, source, source_id, card_id) VALUES ('orchard', 'manual', 'm1', 'o-1')")
    answer()
    assert len(worked) == 4
    asyncio.run(main.validate(decks["Pears"]))   # each deck is kept on its own
    answer()
    assert len(worked) == 5


def test_the_decks_list_reads_every_latest_analysis_as_each_deck_would(decks):
    with db.connect() as c:
        for deck, cards in ((decks["Apples"], [["o-1", 1]]), (decks["Apples"], [["o-1", 2]]), (decks["Pears"], [["o-1", 1]])):
            c.execute("INSERT INTO deck_analyses (deck_id, n, measure, average, cards) VALUES (?, 100, 'apples', '[1.5, 2]', ?)",
                      (deck, json.dumps(cards)))
        plums = c.execute("INSERT INTO decks (game, name) VALUES ('orchard', 'Plums')").lastrowid
    every = main.latest_analyses()
    assert every == {d: main.latest_analysis(d) for d in decks.values()}
    assert not every[decks["Apples"]]["changed"] and every[decks["Pears"]]["changed"]
    assert {d["name"]: d["analysis"] for d in main.list_decks()} == {
        "Apples": every[decks["Apples"]], "Pears": every[decks["Pears"]], "Plums": None}
    assert main.latest_analysis(plums) is None
