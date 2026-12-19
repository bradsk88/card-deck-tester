"""Deck history (copies before changes, grouped edits, restore) and pushing a deck to card-hub
(owned rows vs wanted cards, conflicts). Uses a made-up game and a fake card-hub."""

import asyncio
import json

import httpx
import pytest

from card_deck_tester import collection, db, versions


class Gardens:
    key = "gardens"
    cardhub_game = "Gardens"

    async def external_row(self, card_id):
        return {"g-2": ("Thornback", "First Bloom", "12")}[card_id]


@pytest.fixture
def deck(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    with db.connect() as c:
        deck_id = c.execute("INSERT INTO decks (game, name) VALUES ('gardens', 'Moss')").lastrowid
        c.executemany("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, ?, ?)",
                      [(deck_id, "g-1", 3), (deck_id, "g-2", 2)])
        c.executemany("INSERT INTO collection (game, source, source_id, card_id, name, quantity, status) "
                      "VALUES ('gardens', 'cardhub', ?, ?, ?, ?, ?)",
                      [("10", "g-1", "Sproutling", 2, "owned"), ("11", "g-1", "Sproutling", 4, "listed"),
                       ("13", "g-2", "Thornback", 5, "wanted")])
    return deck_id


def set_qty(deck_id, card_id, q):
    with db.connect() as c:
        versions.snapshot(c, deck_id, "edit")
        c.execute("UPDATE deck_cards SET quantity = ? WHERE deck_id = ? AND card_id = ?", (q, deck_id, card_id))


def test_edits_close_together_are_one_version_and_restore_brings_it_back(deck):
    set_qty(deck, "g-1", 4)
    set_qty(deck, "g-1", 1)
    hist = versions.history(deck)
    assert [(v["reason"], v["cards"]) for v in hist] == [("edit", [["g-1", 3], ["g-2", 2]])]

    versions.restore(deck, hist[0]["id"])
    with db.connect() as c:
        assert versions.entries(c, deck) == [("g-1", 3), ("g-2", 2)]
    assert [(v["reason"], v["cards"]) for v in versions.history(deck)][0] == ("restore", [["g-1", 1], ["g-2", 2]])


def test_diff():
    assert versions.diff([["a", 1], ["b", 2]], [["a", 3], ["c", 1]]) == [("a", 2), ("c", 1), ("b", -2)]


def test_wanted_rows_dont_count_as_owned(deck):
    assert collection.owned_counts("gardens") == {"g-1": 6}


def fake_cardhub(monkeypatch, status=200):
    sent = []

    def handle(req):
        sent.append((req.method, req.url.path, json.loads(req.content or b"null")))
        if req.method == "POST":
            return httpx.Response(201, json={"id": 77})
        if status != 200:
            return httpx.Response(status, json={"error": "changed"})
        return httpx.Response(200, json={"id": 77, "updated_at": "2026-12-19 10:00:00", "wanted_added": 1})

    real = httpx.AsyncClient
    monkeypatch.setattr(collection.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handle), **kw))
    monkeypatch.setattr(collection, "cardhub_config", lambda: ("http://hub", "tok"))
    return sent


def test_push_sends_owned_rows_and_wants_the_rest(deck, monkeypatch):
    sent = fake_cardhub(monkeypatch)
    r = asyncio.run(collection.push_deck(Gardens(), deck))
    assert r == {"cardhub_deck_id": "77", "owned_cards": 3, "wanted_cards": 2, "wanted_added": 1}
    assert sent[0][:2] == ("POST", "/api/v1/decks")           # a deck made here is created in card-hub first
    method, path, body = sent[1]
    assert (method, path) == ("PUT", "/api/v1/decks/77") and "expected_updated_at" not in body
    assert body["cards"] == [{"card_id": 11, "quantity": 3}]   # the bigger owned row covers all 3
    assert body["wanted"] == [{"name": "Thornback", "set_name": "First Bloom", "card_number": "12",
                               "sport_or_game": "Gardens", "quantity": 2}]
    with db.connect() as c:
        d = c.execute("SELECT source, source_id, source_updated_at FROM decks WHERE id = ?", (deck,)).fetchone()
    assert tuple(d) == ("cardhub", "77", "2026-12-19 10:00:00")

    asyncio.run(collection.push_deck(Gardens(), deck))        # the second push guards against card-hub edits
    assert sent[2][2]["expected_updated_at"] == "2026-12-19 10:00:00"


def test_push_conflict(deck, monkeypatch):
    with db.connect() as c:
        c.execute("UPDATE decks SET source = 'cardhub', source_id = '5', source_updated_at = 'old' WHERE id = ?", (deck,))
    fake_cardhub(monkeypatch, status=409)
    with pytest.raises(collection.PushConflict):
        asyncio.run(collection.push_deck(Gardens(), deck))


def test_sync_leaves_local_edits_when_cardhub_deck_is_unchanged(deck):
    remote = [{"id": 5, "name": "Moss", "sport_or_game": "Gardens", "updated_at": "t1", "cards": [{"card_id": 10, "quantity": 1}]}]
    claims = {"gardens": Gardens()}
    collection.import_cardhub_decks(remote, claims, {})
    with db.connect() as c:
        new_id = c.execute("SELECT id FROM decks WHERE source_id = '5'").fetchone()[0]
    set_qty(new_id, "g-1", 4)
    assert collection.import_cardhub_decks(remote, claims, {})["decks_unchanged"] == 1
    with db.connect() as c:
        assert versions.entries(c, new_id) == [("g-1", 4)]

    remote[0]["updated_at"] = "t2"                            # changed in card-hub: replaced, old copy kept
    assert collection.import_cardhub_decks(remote, claims, {})["decks_updated"] == 1
    with db.connect() as c:
        assert versions.entries(c, new_id) == [("g-1", 1)]
    assert versions.history(new_id)[0]["reason"] == "sync" and versions.history(new_id)[0]["cards"] == [["g-1", 4]]
