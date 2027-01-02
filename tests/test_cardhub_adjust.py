"""The card popup's - / +: one copy less or more in card-hub, then the row it changed stored here; a sync takes
card-hub's exact card id when it has one. Uses a made-up game."""

import asyncio
import json

import httpx
import pytest

from card_deck_tester import collection, db


class Gardens:
    key = "gardens"
    label = "Gardens"
    cardhub_game = "Gardens"
    cardhub_id_field = "garden_id"

    async def external_row(self, card_id):
        return "Sproutling", "Spring Set", "7"

    async def resolve(self, name, set_name, number):
        return "looked-up"


@pytest.fixture
def hub(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    sent, replies = [], []

    def handle(req):
        sent.append(json.loads(req.content))
        status, body = replies.pop(0)
        return httpx.Response(status, json=body)
    real = httpx.AsyncClient
    monkeypatch.setattr(collection.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handle), **kw))
    monkeypatch.setattr(collection, "cardhub_config", lambda: ("http://hub", "tok"))
    return sent, replies


def row(qty, status="owned", **kw):
    return {"id": 5, "player_or_character": "Sproutling", "set_name": "Spring Set", "card_number": "7", "quantity": qty,
            "status": status, "sport_or_game": "Gardens", "garden_id": "g-7", "image": "/images/a.jpg", **kw}


def stored():
    with db.connect() as c:
        return [dict(r) for r in c.execute("SELECT card_id, quantity, status, image FROM collection WHERE source = 'cardhub'")]


def test_plus_then_minus_to_archived(hub):
    sent, replies = hub
    replies += [(200, {"action": "added_new", "card": row(1)}), (200, {"action": "added", "card": row(2)}),
                (200, {"action": "removed", "card": row(1)}), (200, {"action": "archived", "card": row(1, "archived")})]
    g = Gardens()
    assert asyncio.run(collection.adjust_cardhub(g, "g-7", 1)) == "added_new"
    assert sent[0] == {"delta": 1, "name": "Sproutling", "set_name": "Spring Set", "card_number": "7",
                       "sport_or_game": "Gardens", "garden_id": "g-7"}
    assert stored() == [{"card_id": "g-7", "quantity": 1, "status": "owned", "image": "http://hub/images/a.jpg"}]
    asyncio.run(collection.adjust_cardhub(g, "g-7", 1))
    assert stored()[0]["quantity"] == 2
    asyncio.run(collection.adjust_cardhub(g, "g-7", -1))
    assert stored()[0]["quantity"] == 1
    assert asyncio.run(collection.adjust_cardhub(g, "g-7", -1)) == "archived"
    assert stored() == []


def test_refusal_reads_cardhubs_reason(hub):
    _, replies = hub
    replies.append((403, {"error": "This API token can't change your collection."}))
    with pytest.raises(PermissionError, match="can't change your collection"):
        asyncio.run(collection.adjust_cardhub(Gardens(), "g-7", 1))
    assert stored() == []


def test_old_cardhub_says_which_version(hub):
    _, replies = hub
    replies.append((404, {"error": "Not found"}))
    with pytest.raises(ValueError, match="v1.0.8-rc5"):
        asyncio.run(collection.adjust_cardhub(Gardens(), "g-7", 1))


def test_sync_row_takes_cardhubs_exact_id_over_a_lookup(hub):
    asyncio.run(collection.store_cardhub_row("http://hub", Gardens(), row(3), None))
    asyncio.run(collection.store_cardhub_row("http://hub", Gardens(), {**row(1), "id": 6, "garden_id": None}, None))
    assert [r["card_id"] for r in stored()] == ["g-7", "looked-up"]


def test_down_queues_then_flush_sends_in_order(hub, monkeypatch):
    sent, replies = hub
    g = Gardens()
    monkeypatch.setattr(collection.games, "get", lambda key: g)
    replies.append((503, {}))
    assert asyncio.run(collection.adjust_cardhub(g, "g-7", 1)) == "queued"
    # with one waiting, the next change queues behind it without trying card-hub
    assert asyncio.run(collection.adjust_cardhub(g, "g-7", 1)) == "queued"
    assert len(sent) == 1
    assert collection.owned_counts("gardens") == {"g-7": 2}
    assert [w["delta"] for w in collection.outbox()] == [1, 1]

    replies += [(200, {"action": "added_new", "card": row(1)}), (200, {"action": "added", "card": row(2)})]
    assert asyncio.run(collection.flush_outbox()) == {"sent": 2, "waiting": 0}
    assert [b["delta"] for b in sent[1:]] == [1, 1]
    assert collection.owned_counts("gardens") == {"g-7": 2}
    assert stored()[0]["quantity"] == 2


def test_flush_keeps_a_refused_change_with_its_reason_and_goes_on(hub, monkeypatch):
    sent, replies = hub
    g = Gardens()
    monkeypatch.setattr(collection.games, "get", lambda key: g)
    with db.connect() as c:
        c.executemany("INSERT INTO outbox (game, card_id, name, delta) VALUES ('gardens', 'g-7', 'Sproutling', ?)", [(-1,), (1,)])
    replies += [(400, {"error": "no plain owned copy of Sproutling to remove"}), (200, {"action": "added_new", "card": row(1)})]
    assert asyncio.run(collection.flush_outbox()) == {"sent": 1, "waiting": 1}
    [w] = collection.outbox()
    assert (w["delta"], w["error"]) == (-1, "no plain owned copy of Sproutling to remove")
    assert collection.owned_counts("gardens") == {"g-7": 1}   # a refused change no longer counts


def test_flush_stops_while_cardhub_is_down(hub, monkeypatch):
    sent, replies = hub
    monkeypatch.setattr(collection.games, "get", lambda key: Gardens())
    with db.connect() as c:
        c.executemany("INSERT INTO outbox (game, card_id, name, delta) VALUES ('gardens', 'g-7', 'Sproutling', 1)", [(), ()])
    replies.append((502, {}))
    assert asyncio.run(collection.flush_outbox()) == {"sent": 0, "waiting": 2}
    assert len(sent) == 1


def test_a_card_synced_from_cardhub_is_described_as_cardhub_has_it(hub):
    sent, replies = hub
    with db.connect() as c:   # typed by hand in card-hub: not the game's own set name and number
        c.execute("""INSERT INTO collection (game, source, source_id, card_id, name, set_name, card_number, quantity)
                     VALUES ('gardens', 'cardhub', '3', 'g-7', 'Sproutling', 'Spring', '007', 1)""")
    replies.append((200, {"action": "added", "card": {**row(2), "id": 3, "set_name": "Spring", "card_number": "007"}}))
    asyncio.run(collection.adjust_cardhub(Gardens(), "g-7", 1))
    assert (sent[0]["set_name"], sent[0]["card_number"], sent[0]["garden_id"]) == ("Spring", "007", "g-7")
    assert [(r["card_id"], r["quantity"]) for r in stored()] == [("g-7", 2)]


def test_manual_equivalent_survives_sync_and_keeps_printed_number(hub):
    g = Gardens()
    original = row(1, card_number="PR-007/99")
    asyncio.run(collection.store_cardhub_row("http://hub", g, original, None))
    before = collection.rows()[0]
    collection.set_mapping(before["id"], "g-12")
    for previous in (before, collection.rows()[0]):
        asyncio.run(collection.store_cardhub_row("http://hub", g, {**original, "quantity": 2}, previous))
        saved = collection.rows()[0]
        assert (saved["card_id"], saved["card_number"], saved["quantity"]) == ("g-12", "PR-007/99", 2)
    asyncio.run(collection.store_cardhub_row("http://hub", g, row(2, card_number="8", garden_id="g-8"), saved))
    changed = collection.rows()[0]
    assert (changed["card_id"], changed["card_number"], changed["manual_match"]) == ("g-8", "8", 0)
