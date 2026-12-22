"""Deck history (copies before changes, grouped edits, restore) and pushing a deck to card-hub
(publishing: owned rows vs wanted cards, a read-only copy, the Want List). Uses a made-up game and a fake card-hub."""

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
        if req.url.path.endswith("/want-missing"):
            return httpx.Response(200, json={"moved": 2})
        if req.method == "POST":
            return httpx.Response(201, json={"id": 77})
        if status != 200:
            return httpx.Response(status, json={"error": "nope"})
        return httpx.Response(200, json={"id": 77, "updated_at": "2026-12-19 10:00:00", "wanted_added": 1})

    real = httpx.AsyncClient
    monkeypatch.setattr(collection.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handle), **kw))
    monkeypatch.setattr(collection, "cardhub_config", lambda: ("http://hub", "tok"))
    return sent


def test_publish_sends_owned_rows_and_wants_the_rest(deck, monkeypatch):
    sent = fake_cardhub(monkeypatch)
    r = asyncio.run(collection.push_deck(Gardens(), deck))
    assert r == {"cardhub_deck_id": "77", "owned_cards": 3, "wanted_cards": 2, "wanted_added": 1}
    assert sent[0][:2] == ("POST", "/api/v1/decks") and sent[0][2]["published_from"] == "the deck tester"
    method, path, body = sent[1]
    assert (method, path) == ("PUT", "/api/v1/decks/77") and body["published_from"] == "the deck tester"
    assert "expected_updated_at" not in body                  # card-hub can't edit it, so nothing to guard against
    assert body["cards"] == [{"card_id": 11, "quantity": 3}]   # the bigger owned row covers all 3
    assert body["wanted"] == [{"name": "Thornback", "set_name": "First Bloom", "card_number": "12",
                               "sport_or_game": "Gardens", "quantity": 2}]
    with db.connect() as c:
        d = c.execute("SELECT source, source_id, source_updated_at FROM decks WHERE id = ?", (deck,)).fetchone()
    assert tuple(d) == ("cardhub", "77", "2026-12-19 10:00:00")

    asyncio.run(collection.push_deck(Gardens(), deck))        # published again: the same card-hub deck
    assert [x[:2] for x in sent[2:]] == [("PUT", "/api/v1/decks/77")]


def test_want_missing_publishes_then_moves_the_wanted_cards(deck, monkeypatch):
    sent = fake_cardhub(monkeypatch)
    r = asyncio.run(collection.want_missing(Gardens(), deck))
    assert r["moved"] == 2 and sent[-1][:2] == ("POST", "/api/v1/decks/77/want-missing")


def test_republish_follows_edits_and_keeps_a_failure(deck, monkeypatch):
    sent = fake_cardhub(monkeypatch, status=502)
    asyncio.run(collection.republish(Gardens(), deck))        # not published: nothing sent
    assert sent == []
    with db.connect() as c:
        c.execute("UPDATE decks SET publish = 1, source = 'cardhub', source_id = '77' WHERE id = ?", (deck,))
    asyncio.run(collection.republish(Gardens(), deck))
    with db.connect() as c:
        note = c.execute("SELECT publish_note FROM decks WHERE id = ?", (deck,)).fetchone()[0]
    assert note.startswith("Not published to card-hub: card-hub said: nope")
