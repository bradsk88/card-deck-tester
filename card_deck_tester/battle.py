"""Test battles: two decks played against each other by a game plugin, recorded step by step so the
page can replay the game with animation.

The core owns the table: each player's zones (named by the plugin), the pieces in them (one per card
copy), and the steps. A plugin's `Game.play_battle(table)` plays the rules and choices, moving pieces
with the methods below; every change lands in the current step. Steps are what the page animates."""

import asyncio
import logging
import multiprocessing
import os
import random
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from contextlib import contextmanager
from dataclasses import dataclass, field

MAX_TURNS = 80   # a game still going after this many turns is a draw


@dataclass
class BattleZone:
    """Where cards sit on one player's side. `kind`: "pile" (stacked: a deck, a discard pile), "spread"
    (a small face-down grid, e.g. cards set aside to win), "slot" (one card), "row" (cards side by side) or
    "hand". `hidden`: shown face down. `area` ("left", "center", "right") and `line` (0 = next to the
    middle of the table, then outwards) place it on the board; zones on the same area and line sit side by side, in
    the order given. `size`: for a row, how many cards it holds, room kept for them even while it is emptier. `tall`:
    beside all the other lines of its area instead of on one, its card as tall as they are together. `main`: the
    zone the game turns on, drawn framed and lit, its label above it."""
    key: str
    label: str
    kind: str = "row"
    hidden: bool = False
    area: str = "center"
    line: int = 0
    size: int = 0
    tall: bool = False
    main: bool = False


@dataclass
class Piece:
    """One card copy on the table. `attached`: pieces put on it (they move with it); `under`: pieces it was
    stacked on (e.g. what it grew from). `marks`: a number shown on it (e.g. hits taken). `state`: the
    plugin's own notes (e.g. the turn it came into play). `tags`: words shown on it while it is in a main zone (e.g. a
    state it is in); they come off when it leaves one (see `tag`)."""
    uid: int
    card: object
    owner: int
    zone: str = ""
    attached: list = field(default_factory=list)
    under: list = field(default_factory=list)
    marks: int = 0
    state: dict = field(default_factory=dict)
    tags: list = field(default_factory=list)


class TurnLimit(Exception):
    pass


class Pending(Exception):
    """A human player's choice is needed and none is given yet (see `Table.choose`)."""


class BadChoice(ValueError):
    pass


class Table:
    def __init__(self, zones, decks, names, seed=None, deck_zone="deck"):
        """zones: [BattleZone]; decks: [[Card], [Card]] (one entry per copy), placed unshuffled in `deck_zone`."""
        self.zones = zones
        self.names = names
        self.seed = random.randrange(1 << 30) if seed is None else seed
        self.rng = random.Random(self.seed)
        self.turn = 0
        self.winner = None          # 0, 1, or None for a draw
        self.reason = ""
        self.steps = []
        self._open = None
        self.solo_turns = None      # a solo game (see `solo`): stop after this many of player 0's turns
        self.stacked = False        # the decks are already in the order to deal (don't shuffle them)
        self.turn_players = [None]  # whose turn each turn number was
        self.scores = {}            # {turn number: what was scored that turn} (see `score`)
        self.played_ids = [set() for _ in decks]   # per player: ids of the cards it played (see `played`)
        self.humans = set()         # seats a person plays (see `choose`)
        self.choices = []           # their choices so far, in order: option ids
        self.used = 0               # how many of `choices` the game has taken
        self.dropped = 0            # how many of them didn't fit (a game saved on older rules) and were undone
        self.pending = None         # the choice the game stopped at: {"p", "prompt", "options", "unlisted"}
        self.limit = None           # plugin: piece -> the most marks it can take (e.g. hits), shown beside them
        self.limit_label = ""       # plugin: the word shown with it (e.g. "max")
        self.limit_base = None      # plugin: piece -> its limit before anything added to it (e.g. what the card says), so
                                    # a changed limit shows as "base + more"
        self.looks = {}             # plugin: tag -> how the card wearing it looks: "shield" (a glowing bubble), "left"/
                                    # "right" (turned a quarter), "upside-down", or a CSS colour (an aura of it)
        self.card_report = None     # plugin: Card -> {"report": url, "report_label": words} or None: a link on the card
                                    # up close once it's in a pile face up (e.g. a played card in the discard), to say it
                                    # didn't do what it says
        self._limits = {}           # uid: the last limit sent for it
        self.pieces = {}
        self.players = [{z.key: [] for z in zones} for _ in decks]
        for p, cards in enumerate(decks):
            for card in cards:
                piece = Piece(len(self.pieces) + 1, card, p, deck_zone)
                self.pieces[piece.uid] = piece
                self.players[p][deck_zone].append(piece)
        self.start = {p: {k: [x.uid for x in v] for k, v in zones_.items()} for p, zones_ in enumerate(self.players)}

    # --- Steps ---------------------------------------------------------------------------

    @contextmanager
    def step(self, log="", player=None):
        """Everything done inside is one animated step, with `log` as its line in the game log."""
        if self._open is not None:          # nested: joins the outer step
            if log:
                self._open["log"] = f"{self._open['log']} {log}".strip()
            yield
            return
        self._open = {"log": log, "p": player, "turn": self.turn, "ops": []}
        try:
            yield
        finally:
            s, self._open = self._open, None
            s["ops"] += self._limit_ops()
            if s["ops"] or s["log"]:
                self.steps.append(s)

    def _limit_ops(self):
        """`limit` ops for the pieces in tall zones whose limit changed (it came into the zone, or what is attached to it changed)."""
        if not self.limit:
            return []
        out = []
        for side in self.players:
            for z in self.zones:
                for piece in side[z.key] if z.tall else ():
                    n = self.limit(piece)
                    base = self.limit_base(piece) if self.limit_base else None
                    if n and self._limits.get(piece.uid) != (n, base):
                        self._limits[piece.uid] = (n, base)
                        out.append({"op": "limit", "uid": piece.uid, "n": n, **({"base": base} if base and base != n else {})})
        return out

    def _op(self, op):
        if self._open is None:
            with self.step():
                self._open["ops"].append(op)
        else:
            self._open["ops"].append(op)

    def say(self, log, player=None):
        with self.step(log, player):
            pass

    def next_turn(self, player):
        self.turn += 1
        if self.turn > MAX_TURNS:
            raise TurnLimit()
        self.turn_players.append(player)
        with self.step(f"Turn {self.turn}: {self.names[player]}", player):
            self._op({"op": "turn", "n": self.turn, "p": player})

    def score(self, n):
        """Count `n` towards this turn's score (what `Game.measure` names: what an attack achieves). Solo games
        average it per turn."""
        self.scores[self.turn] = self.scores.get(self.turn, 0) + n

    def played(self, piece):
        """Note that `piece`'s owner played it (put it into play, or used it), as opposed to drawing, searching for
        or discarding it. A trial warns about a card that is never played."""
        self.played_ids[piece.owner].add(piece.card.id)

    def own_turns(self, player=0):
        """The turn numbers that were `player`'s, in order."""
        return [n for n, p in enumerate(self.turn_players) if p == player]

    def flip(self, label=""):
        """A coin flip, shown on the table. -> True for heads."""
        heads = self.rng.random() < 0.5
        self._op({"op": "flip", "heads": heads, "label": label})
        return heads

    def reveal(self, piece, label=""):
        """Show `piece` to everyone: the page puts a card the other side plays large in the middle for a moment, so
        the person playing can read it; `label` (e.g. what the card uses) is written large across it. -> the op: set
        its "n" to a number (e.g. what that use did, once known) and the page shows it in a circle beside the label."""
        op = {"op": "reveal", "uid": piece.uid, **({"label": label} if label else {})}
        self._op(op)
        return op

    def choose(self, player, prompt, options, unlisted=""):
        """Ask the person playing seat `player` to pick one of `options` ([{"id", "label", "uids": the pieces it
        involves, "off": why it can't be picked now (optional), "preview": true when the card is worth reading before
        the move (optional: in the hand, most of the card opens it up close, a strip does it straight away), "plain": true when
        what the move does is plain to see (optional: in the hand, most of the card does it, a strip opens it up close)}]);
        `unlisted` says why a card no option names can't be
        picked (shown on that card up close). -> the picked option's id, or None for a seat
        the game's AI plays (the plugin decides as usual). With no choice left to take, the game stops here
        (`Pending`) and the page asks; the next request replays the game from its seed with that choice added."""
        if player not in self.humans:
            return None
        if self.used == len(self.choices):
            self.pending = {"p": player, "prompt": prompt, "options": options, **({"unlisted": unlisted} if unlisted else {})}
            raise Pending()
        pick = self.choices[self.used]
        if not any(o["id"] == pick and not o.get("off") for o in options):
            # e.g. a game begun before an update that asks a new question: undo from here and ask this one again
            self.dropped = len(self.choices) - self.used
            del self.choices[self.used:]
            self.pending = {"p": player, "prompt": prompt, "options": options, **({"unlisted": unlisted} if unlisted else {})}
            raise Pending()
        self.used += 1
        return pick

    # --- Moving pieces ------------------------------------------------------------------

    def zone(self, player, key):
        return self.players[player][key]

    def _lift(self, piece):
        if piece.zone:
            self.players[piece.owner][piece.zone].remove(piece)
        else:
            for other in self.pieces.values():
                if piece in other.attached:
                    other.attached.remove(piece)
        piece.zone = ""

    def move(self, piece, key, top=False, spill=False):
        """Put `piece` in its owner's zone `key` (at the end, or the front with `top`). What is attached to it or
        under it, and its marks, go with it; with `spill` (e.g. to a discard pile) they come off into that zone too."""
        self._lift(piece)
        z = self.players[piece.owner][key]
        z.insert(0, piece) if top else z.append(piece)
        piece.zone = key
        self._op({"op": "move", "uid": piece.uid, "zone": key, "top": top, "spill": spill})
        self._untag(piece)
        if spill:
            carried = piece.attached + piece.under
            piece.attached, piece.under, piece.marks = [], [], 0
            for c in carried:
                self.move(c, key)

    def draw(self, player, n=1, src="deck", dst="hand"):
        """Move the first `n` pieces of `src` to `dst`. -> the pieces moved (fewer if `src` ran out)."""
        moved = self.players[player][src][:n]
        for piece in moved:
            self.move(piece, dst)
        return moved

    def shuffle(self, player, key="deck"):
        self.rng.shuffle(self.players[player][key])
        self._op({"op": "shuffle", "p": player, "zone": key, "order": [x.uid for x in self.players[player][key]]})

    def attach(self, piece, onto):
        self._lift(piece)
        onto.attached.append(piece)
        self._op({"op": "attach", "uid": piece.uid, "on": onto.uid})

    def stack(self, piece, onto):
        """`piece` takes `onto`'s place, keeping what was attached and its marks; `onto` goes under it."""
        self._lift(piece)
        z = self.players[onto.owner][onto.zone]
        z[z.index(onto)] = piece
        piece.zone, onto.zone = onto.zone, ""
        piece.under = onto.under + [onto]
        piece.attached, piece.marks = onto.attached, onto.marks
        onto.under, onto.attached, onto.marks = [], [], 0
        self._op({"op": "stack", "uid": piece.uid, "on": onto.uid})
        self._untag(onto)

    def swap(self, a, b):
        """Two pieces trade places (e.g. the front card and one behind it)."""
        za, zb = self.players[a.owner][a.zone], self.players[b.owner][b.zone]
        ia, ib = za.index(a), zb.index(b)
        za[ia], zb[ib] = b, a
        a.zone, b.zone = b.zone, a.zone
        self._op({"op": "swap", "a": a.uid, "b": b.uid})
        self._untag(a, b)

    def tag(self, piece, tags):
        """Words shown on `piece` (e.g. the states it is in), replacing its old ones; they come off by themselves when
        it leaves the main zone (moved, swapped out, or stacked on)."""
        piece.tags = list(tags)
        self._op({"op": "tags", "uid": piece.uid, "tags": piece.tags})

    def _untag(self, *pieces):
        main = {z.key for z in self.zones if z.main}
        for x in pieces:
            if x.tags and x.zone not in main:
                self.tag(x, [])

    def mark(self, piece, n, by=None, source=None):
        """`piece` now has `n` marks; `by`: the tag on it that put them there (shown flying from that tag to its count);
        `source`: the piece they come from, not by attacking (shown flying from that piece to its count)."""
        piece.marks = n
        self._op({"op": "marks", "uid": piece.uid, "n": n, **({"by": by} if by else {}), **({"from": source.uid} if source else {})})

    def hit(self, piece, target):
        """`piece` acts on `target` (shown as a lunge towards it)."""
        self._op({"op": "hit", "uid": piece.uid, "on": target.uid})

    def end(self, winner, reason):
        self.winner, self.reason = winner, reason
        with self.step(reason, winner):
            self._op({"op": "end", "winner": winner})

    def to_dict(self):
        cards = {}
        for piece in self.pieces.values():
            c = piece.card
            if c.id not in cards:
                cards[c.id] = {"id": c.id, "name": c.name, "image": c.image, "image_large": c.image_large,
                               **((self.card_report and self.card_report(c)) or {})}
        return {"seed": self.seed, "names": self.names, "winner": self.winner, "reason": self.reason, "turns": self.turn,
                "zones": [vars(z) for z in self.zones], "cards": cards,
                "pieces": {x.uid: {"card": x.card.id, "owner": x.owner} for x in self.pieces.values()},
                "start": self.start, "steps": self.steps, "humans": sorted(self.humans), "choices": self.choices,
                "dropped": self.dropped, "pending": self.pending, "limit_label": self.limit_label, "looks": self.looks}


def _finish(table):
    if table.winner is None and not table.reason:
        table.end(None, "The game stopped without a winner.")
    return table


async def play(game, decks, names, seed=None):
    """One game between decks [[Card], [Card]]. -> the finished Table."""
    table = Table(game.battle_zones, decks, names, seed)
    try:
        await game.play_battle(table)
    except TurnLimit:
        table.turn = MAX_TURNS
        table.end(None, f"Still going after {MAX_TURNS} turns: a draw.")
    return _finish(table)


def _run(run_battle, zones, decks, names, seed, data):
    """`play` in a worker process: the plugin's plain `run_battle(table, data)`."""
    table = Table(zones, decks, names, seed)
    try:
        run_battle(table, data)
    except TurnLimit:
        table.turn = MAX_TURNS
        table.end(None, f"Still going after {MAX_TURNS} turns: a draw.")
    return _finish(table)


def _summary(t, by_turn, watch):
    """What play_many keeps of one game: (winner, turns, [each watched card played by player 0?], [player 0's
    score on each of its first `by_turn` turns])."""
    return t.winner, t.turn, [w in t.played_ids[0] for w in watch], [t.scores.get(n, 0) for n in t.own_turns(0)[:by_turn]]


def _pairing(decks, names, rotation, i):
    if not rotation:
        return decks, names
    opp, opp_name = rotation[i % len(rotation)]
    return [decks[0], opp], [names[0], opp_name]


def _play_some(run_battle, zones, decks, names, rotation, seed, games, data, by_turn, watch):
    """A worker's share of play_many: games number `games` -> [(game number, its _summary)]."""
    return [(i, _summary(_run(run_battle, zones, *_pairing(decks, names, rotation, i), seed + i, data), by_turn, watch))
            for i in games]


# Test battles on several cores: a game that splits play_battle into `battle_data` (what a battle reads, fetched here)
# and `run_battle` (a plain module-level function) has play_many's games played by worker processes, each game with
# its own seed as before, so the result is the same as one after another
_pool = None


def battle_workers():
    """How many worker processes play test battles: BATTLE_WORKERS (env) if set, else the cores this server may use.
    1 = none (one game after another, in the server)."""
    try:
        n = int(os.environ.get("BATTLE_WORKERS", "0"))
    except ValueError:
        n = 0
    return n if n > 0 else len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1


def _workers():
    global _pool
    if _pool is None:
        _pool = ProcessPoolExecutor(battle_workers(), mp_context=multiprocessing.get_context("spawn"))
    return _pool


async def _play_parallel(game, decks, names, n, seed, rotation, by_turn, watch):
    """play_many's games on the worker processes -> [_summary] in game order, or None when the game can't
    (no `run_battle`, one worker, one game) or the workers broke."""
    global _pool
    k = min(battle_workers(), n)
    if getattr(game, "run_battle", None) is None or k < 2:
        return None
    cards = {c.id: c for d in [decks[0], *(([o for o, _ in rotation]) if rotation else [decks[1]])] if d for c in d}
    data = await game.battle_data(list(cards.values()))
    loop = asyncio.get_running_loop()
    try:
        parts = await asyncio.gather(*(loop.run_in_executor(
            _workers(), _play_some, game.run_battle, game.battle_zones, decks, names, rotation, seed,
            range(j, n, k), data, by_turn, watch) for j in range(k)))
    except BrokenProcessPool:     # a worker died: these games run in the server instead, and a new pool next time
        logging.getLogger(__name__).warning("Test battle workers stopped; playing these games one after another")
        _pool = None
        return None
    return [g for _, g in sorted(x for part in parts for x in part)]


async def live(game, decks, names, seed, choices, humans=(0,)):
    """A game in which a person plays the seats `humans`: replayed from `seed` with their `choices` so far (option
    ids, see `Table.choose`) up to the next one needed. -> the Table, with `pending` set unless the game is over.
    A choice that doesn't fit (a game saved on older rules) is undone with every one after it (`dropped`)."""
    table = Table(game.battle_zones, decks, names, seed)
    table.humans, table.choices = set(humans), list(choices)
    try:
        await game.play_battle(table)
    except Pending:
        return table
    except TurnLimit:
        table.turn = MAX_TURNS
        table.end(None, f"Still going after {MAX_TURNS} turns: a draw.")
    if table.used < len(table.choices):             # the game ended before them
        table.dropped = len(table.choices) - table.used
        del table.choices[table.used:]
    if table.winner is None and not table.reason:
        table.end(None, "The game stopped without a winner.")
    return table


async def solo(game, deck, name, turns, seed=None, stacked=False):
    """A solo game: `deck` ([Card], one per copy) plays `turns` turns, going first, against the game's
    `solo_opponent` (which does nothing). With `stacked`, `deck` is dealt in the order given. -> the finished Table."""
    opp_name, opp_cards = game.solo_opponent()
    table = Table(game.battle_zones, [deck, opp_cards], [name, opp_name], seed)
    table.solo_turns, table.stacked = turns, stacked
    try:
        await game.play_battle(table)
    except TurnLimit:
        pass
    if not table.reason:
        table.end(None, f"{turns} turns played.")
    return table


def solo_scores(table):
    """A solo game's score on each of player 0's turns, padded with 0 to `solo_turns` (turns not reached)."""
    got = [table.scores.get(n, 0) for n in table.own_turns(0)][:table.solo_turns]
    return got + [0] * (table.solo_turns - len(got))


def solo_turns(table):
    """Player 0's turns in a solo game: [(the card drawn first that turn, or None; the rest of the turn's log as
    one line)]. The first move into a hand-kind zone is the turn's draw; its step and the game's end step are left
    out of the line, and each sentence drops the player's name ("Varoom attacks...", "Attaches ...")."""
    hands = {z.key for z in table.zones if z.kind == "hand"}
    name = table.names[0] + " "
    out = {n: [None, []] for n in table.own_turns(0)}
    for st in table.steps:
        turn = out.get(st["turn"])
        if not turn or any(op["op"] in ("turn", "end") for op in st["ops"]):
            continue
        drew = next((op["uid"] for op in st["ops"] if op["op"] == "move" and op["zone"] in hands), None)
        if turn[0] is None and drew is not None:
            turn[0] = table.pieces[drew].card
            continue
        if st["log"]:
            log = st["log"][len(name):] if st["log"].startswith(name) else st["log"]
            turn[1].append(log[:1].upper() + log[1:])
    return [(card, " ".join(lines)) for card, lines in out.values()][:table.solo_turns]


async def play_many(game, decks, names, n, seed=0, by_turn=0, rotation=None, watch=None):
    """`n` games with seeds seed, seed+1, ... -> wins per player, draws, and the average game length in turns.
    With `by_turn`, also "by_turn": player 0's average score (`Table.score`) on each of its first `by_turn` turns,
    over the games that lasted to that turn. With `rotation` ([(cards, name)]), player 1 is each of those in turn,
    starting over as needed (decks[1] and names[1] unused), and "per_opponent" gives player 0's [wins, games]
    against each. With `watch` ([card id]), "played_in": {card id: the games in which player 0 played it}.
    The games run on worker processes when the game can (see battle_workers), else one after another."""
    watched = list(dict.fromkeys(watch or ()))
    games = await _play_parallel(game, decks, names, n, seed, rotation, by_turn, watched)
    if games is None:
        games = [_summary(await play(game, *_pairing(decks, names, rotation, i), seed + i), by_turn, watched)
                 for i in range(n)]
    played_in = dict.fromkeys(watched, 0)
    wins, draws, turns = [0, 0], 0, 0
    scored, reached = [0] * by_turn, [0] * by_turn
    per = [[0, 0] for _ in rotation or []]
    for i, (winner, turn, played, scores) in enumerate(games):
        if rotation:
            per[i % len(rotation)][1] += 1
            per[i % len(rotation)][0] += winner == 0
        turns += turn
        for w, p in zip(watched, played):
            played_in[w] += p
        if winner is None:
            draws += 1
        else:
            wins[winner] += 1
        for k, score in enumerate(scores):
            scored[k] += score
            reached[k] += 1
    out = {"n": n, "wins": wins, "draws": draws, "avg_turns": round(turns / n, 1) if n else 0}
    if rotation:
        out["per_opponent"] = per
    if watch is not None:
        out["played_in"] = played_in
    if by_turn:
        out["by_turn"] = [round(s / r, 1) for s, r in zip(scored, reached) if r]
    return out
