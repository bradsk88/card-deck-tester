"""Two local players, separate seats and a host-authorized choice history."""

import asyncio
import json

import pytest
from aiohttp import web
from fastapi import HTTPException
from pydantic import ValidationError

from card_deck_tester import duel, game, main
from test_battle import ChoosingOrchard


def deck(name):
    return duel.Deck(game="orchard", name=name, cards=["o-1"] * 10)


class Request:
    def __init__(self, body):
        self.body = body

    async def read(self):
        return self.body.model_dump_json().encode()


def test_friend_battle(monkeypatch):
    monkeypatch.setattr(game, "_games", {"orchard": ChoosingOrchard()})
    hub = duel.Lobby()
    monkeypatch.setattr(duel, "lobby", hub)
    host = hub.host = duel.Match(deck("Lime"))
    hub.matches[host.token] = host
    guest = duel.Match(deck("Pear"), "127.0.0.1")

    async def exercise():
        invite = duel.Invitation(code=host.code, token=guest.peer, deck=guest.local)
        with pytest.raises(web.HTTPForbidden):
            await hub.invite(Request(invite.model_copy(update={"code": "0" * 10 if host.code != "0" * 10 else "1" * 10})))
        initial = await hub.invite(Request(invite))
        await guest.receive(json.loads(initial.text))
        assert guest.board["steps"] == host.board["steps"]
        assert guest.board["humans"] == [0, 1]
        with pytest.raises(web.HTTPForbidden):
            await hub.invite(Request(invite))
        with pytest.raises(web.HTTPForbidden):
            await hub.play(Request(duel.Action(token=guest.token)))
        with pytest.raises(HTTPException):
            await host.advance(duel.Action(token=host.token, revision=0, choice="bad"), 0)
        early = duel.Action(token=guest.peer, revision=0, choice="play")
        assert (await hub.play(Request(early))).status == 409
        move = duel.Action(token=host.token, revision=0, choice="play")
        result = await duel.play(move)
        assert result["revision"] == 1 and result["turn"] == 1 and result["board"]["pending"] is None
        with pytest.raises(HTTPException):
            await duel.play(move)
        reply = duel.Action(token=guest.peer, revision=1, choice="keep")
        await guest.receive(json.loads((await hub.play(Request(reply))).text))
        assert guest.board["steps"] == host.board["steps"]
        assert guest.moves == host.moves == ["play", "keep"]
        assert (await hub.play(Request(reply))).status == 409
        assert (await duel.play(duel.Action(token=host.token, revision=2)))["board"] is None
        await hub.play(Request(duel.Action(token=guest.peer, leave=True)))
        with pytest.raises(HTTPException) as error:
            await duel.play(move)
        assert error.value.status_code == 410

    asyncio.run(exercise())


def test_private_address_only():
    assert main.app.url_path_for("join") == "/api/duel/join"
    with pytest.raises(ValidationError):
        duel.Join(address="example.com", code="123456abcd", deck=1)
    with pytest.raises(HTTPException) as error:
        asyncio.run(duel.join(duel.Join(address="203.0.113.10", code="123456abcd", deck=1)))
    assert error.value.status_code == 400
    with pytest.raises(ValidationError):
        duel.Deck(game="orchard", name="Invalid", cards=["../file"])
