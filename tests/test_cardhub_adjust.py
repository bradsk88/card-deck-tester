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
