"""Private-network battles. The host orders moves. Each instance renders its own replay."""

import asyncio
import json
import secrets
import time
from contextlib import asynccontextmanager
from ipaddress import IPv4Address, IPv4Network
from typing import Annotated

import httpx
from aiohttp import web
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError

from . import battle, game

PORT = 8082
NETWORKS = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "127.0.0.0/8")))
CardId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")]
Choice = Annotated[str, Field(min_length=1, max_length=512)]


class Deck(BaseModel):
    game: str = Field(max_length=80)
    name: str = Field(max_length=160)
    cards: list[CardId] = Field(min_length=1, max_length=200)


class Replay(BaseModel):
    host: Deck
    seed: int
    moves: list[Choice] = Field(max_length=5000)
    turn: int | None


class Join(BaseModel):
    deck: int
    address: IPv4Address
    code: str = Field(pattern="^[0-9a-f]{10}$")


class Action(BaseModel):
    token: str = Field(pattern="^[0-9a-f]{48}$")
    revision: int = -1
    choice: Choice | None = None
    leave: bool = False


class Invitation(BaseModel):
    token: str = Field(pattern="^[0-9a-f]{48}$")
    code: str = Field(pattern="^[0-9a-f]{10}$")
    deck: Deck


def local_deck(deck_id):
    from .main import deck_row

    row, entries = deck_row(deck_id)
    if not 1 <= sum(q for _, q in entries) <= 200:
        raise HTTPException(400, "Choose a deck with 1 to 200 cards.")
    try:
        return Deck(game=row["game"], name=row["name"], cards=[cid for cid, q in entries for _ in range(q)])
    except ValidationError:
        raise HTTPException(400, "This deck cannot be shared in a friend battle.") from None


class Match:
    def __init__(self, deck, address=None):
        self.local = deck
        self.address = address
        self.seat = int(address is not None)
        self.token = secrets.token_hex(24)
        self.peer = secrets.token_hex(24)
        self.code = secrets.token_hex(5)
        self.seed = secrets.randbits(31)
        self.moves = []
        self.board = None
        self.lock = asyncio.Lock()
        self.created = time.monotonic()
        self.last_seen = time.monotonic()
        self.peer_seen = None
        self.host_away = False
        self.closed = False

    def expired(self):
        since, limit = (self.last_seen, 1800) if self.board else (self.created, 600)
        return self.closed or time.monotonic() - since > limit

    async def deal(self, other):
        if self.local.game != other.game:
            raise HTTPException(409, "Choose decks for the same game.")
        self.plugin = game.get(self.local.game)
        if not self.plugin or not self.plugin.battle_zones:
            raise HTTPException(400, "This game does not support battles.")
        pair = [other, self.local] if self.seat else [self.local, other]
        cards = await self.plugin.get_cards(pair[0].cards + pair[1].cards)
        if any(cid not in cards for deck in pair for cid in deck.cards):
            raise HTTPException(409, "Missing card data. Check both game plugins.")
        self.decks = [[cards[cid] for cid in deck.cards] for deck in pair]
        self.names = [deck.name for deck in pair]

    async def play(self, moves):
        table = await battle.live(self.plugin, self.decks, self.names, self.seed, moves, humans=(0, 1))
        if table.dropped:
            raise HTTPException(409, "The games disagree. Check plugin versions.")
        self.board = table.to_dict()
        self.moves = moves

    def turn(self):
        pending = self.board["pending"]
        return pending["p"] if pending else None

    async def advance(self, action, seat):
        if action.leave:
            self.closed = True
            return
        if action.choice is None:
            return
        if not self.board or self.turn() != seat or action.revision != len(self.moves):
            raise HTTPException(409, "Wait for your current move.")
        if not any(o["id"] == action.choice and not o.get("off") for o in self.board["pending"]["options"]):
            raise HTTPException(409, "That move is unavailable.")
        await self.play([*self.moves, action.choice])

    def snapshot(self):
        return Replay(host=self.local, seed=self.seed, moves=self.moves, turn=self.turn()).model_dump()

    async def receive(self, replay):
        if not replay:
            return
        try:
            data = Replay.model_validate(replay)
        except ValidationError:
            raise HTTPException(502, "Incompatible battle server.") from None
        if not self.board:
            await self.deal(data.host)
            self.seed = data.seed
        if data.seed != self.seed or data.moves[:len(self.moves)] != self.moves:
            raise HTTPException(409, "The battle histories disagree.")
        await self.play(data.moves)
        if self.turn() != data.turn:
            raise HTTPException(409, "Check that both game plugins match.")


class Lobby:
    def __init__(self):
        self.matches = {}
        self.client = None
        self.runner = None
        self.host = None
        self.lock = asyncio.Lock()

    async def listen(self, match):
        async with self.lock:
            if self.host and not self.host.closed:
                raise HTTPException(409, "Already hosting. Leave the current room first.")
            if not self.runner:
                app = web.Application(client_max_size=65536)
                app.router.add_post("/battle/join", self.invite)
                app.router.add_post("/battle/play", self.play)
                runner = web.AppRunner(app, access_log=None, shutdown_timeout=2)
                await runner.setup()
                try:
                    await web.TCPSite(runner, "0.0.0.0", PORT).start()
                except OSError:
                    await runner.cleanup()
                    raise HTTPException(409, "Battle port 8082 is unavailable.") from None
                self.runner = runner
            self.host = match
            self.matches[match.token] = match

    async def invite(self, request):
        return await self.handle(request, Invitation)

    async def play(self, request):
        return await self.handle(request, Action)

    async def handle(self, request, model):
        match = self.host
        if not match or match.expired():
            raise web.HTTPGone()
        try:
            action = model.model_validate_json(await request.read())
            async with match.lock:
                if match.closed:
                    raise web.HTTPGone()
                if isinstance(action, Invitation):
                    if match.board or not secrets.compare_digest(action.code, match.code):
                        raise web.HTTPForbidden()
                    await match.deal(action.deck)
                    await match.play([])
                    match.peer = action.token
                else:
                    if not match.board or not secrets.compare_digest(action.token, match.peer):
                        raise web.HTTPForbidden()
                    await match.advance(action, 1)
                match.peer_seen = time.monotonic()
                changed = isinstance(action, Invitation) or (not action.leave and action.revision != len(match.moves))
                result = match.snapshot() if changed else {}
                result["away"] = time.monotonic() - match.last_seen > 15
                return web.json_response(result)
        except ValidationError:
            raise web.HTTPBadRequest() from None
        except HTTPException as error:
            return web.json_response({"detail": error.detail}, status=error.status_code)

    async def reap(self):
        while True:
            await asyncio.sleep(5)
            async with self.lock:
                for key, match in list(self.matches.items()):
                    if match.expired() and not match.lock.locked():
                        match.closed = True
                        del self.matches[key]
                if self.runner and self.host.closed:
                    await self.runner.cleanup()
                    self.runner = self.host = None


lobby = Lobby()


@asynccontextmanager
async def lifespan(app):
    lobby.client = httpx.AsyncClient(timeout=45, trust_env=False, follow_redirects=False)
    task = asyncio.create_task(lobby.reap())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        if lobby.runner:
            await lobby.runner.cleanup()
        await lobby.client.aclose()
        lobby.matches.clear()
        lobby.runner = lobby.host = None


router = APIRouter(prefix="/api/duel", lifespan=lifespan)


async def exchange(match, request):
    path = "join" if isinstance(request, Invitation) else "play"
    try:
        url = f"http://{match.address}:{PORT}/battle/{path}"
        async with lobby.client.stream("POST", url, json=request.model_dump()) as response:
            payload = bytearray()
            async for chunk in response.aiter_bytes(chunk_size=65536):
                payload.extend(chunk)
                if len(payload) > 4_000_000:
                    raise HTTPException(502, "Battle response too large.")
        if response.status_code == 410:
            match.closed = True
            raise HTTPException(410, "The host left the battle.")
        if response.status_code == 403:
            raise HTTPException(403, "Invalid or already used room code.")
        if response.status_code == 409:
            raise HTTPException(409, str(json.loads(payload)["detail"])[:180])
        response.raise_for_status()
        data = json.loads(payload)
        if not isinstance(data, dict):
            raise ValueError
        match.host_away = bool(data.pop("away", False))
        await match.receive(data)
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise HTTPException(502, "Cannot reach a compatible host on port 8082.") from None


@router.post("/host")
async def host(deck: int):
    match = Match(local_deck(deck))
    await lobby.listen(match)
    return dict(token=match.token, code=match.code, seat=0)


@router.post("/join")
async def join(req: Join):
    if not any(req.address in network for network in NETWORKS):
        raise HTTPException(400, "Enter a private LAN or VPN IPv4 address.")
    match = Match(local_deck(req.deck), req.address)
    await exchange(match, Invitation(token=match.peer, code=req.code, deck=match.local))
    if not match.board:
        raise HTTPException(502, "The host did not return a battle.")
    lobby.matches[match.token] = match
    return dict(token=match.token, seat=1)


@router.post("/play")
async def play(action: Action):
    match = lobby.matches.get(action.token)
    if not match or match.expired():
        raise HTTPException(410, "The room has closed.")
    async with match.lock:
        match.last_seen = time.monotonic()
        if match.closed:
            raise HTTPException(410, "The room has closed.")
        if match.seat:
            try:
                await exchange(match, Action(token=match.peer, revision=action.revision if action.choice else len(match.moves),
                                             choice=action.choice, leave=action.leave))
            finally:
                if action.leave:
                    match.closed = True
        else:
            await match.advance(action, 0)
        if not match.board or match.closed:
            return {"waiting": True}
        board = None
        if len(match.moves) != action.revision:
            board = match.board.copy()
            if match.turn() != match.seat:
                board["pending"] = None
        away = match.peer_seen is not None and time.monotonic() - match.peer_seen > 15
        return dict(board=board, revision=len(match.moves), turn=match.turn(), away=match.host_away or away)
