"""Game plugin interface and discovery.

A game plugin is a Python package that registers a `Game` subclass under the
`card_deck_tester.games` entry point group:

    [project.entry-points."card_deck_tester.games"]
    mygame = "my_package:MyGame"
"""

import asyncio
import dataclasses
import json
import logging
from importlib.metadata import entry_points

from . import db
from .model import CardRules, OpeningHand

log = logging.getLogger(__name__)


class Cache:
    """Persistent key/value store a plugin can use for its card data (JSON-serialisable values)."""

    def __init__(self, game_key):
        self.game_key = game_key

    def get(self, key):
        with db.connect() as conn:
            row = conn.execute("SELECT value FROM plugin_cache WHERE game = ? AND key = ?",
                               (self.game_key, key)).fetchone()
        return json.loads(row["value"]) if row else None

    def set(self, key, value):
        with db.connect() as conn:
            conn.execute("INSERT OR REPLACE INTO plugin_cache (game, key, value) VALUES (?, ?, ?)",
                         (self.game_key, key, json.dumps(value)))


class Game:
    key = ""                  # short id stored with decks and collection rows
    label = ""                # display name
    cardhub_game = None       # card-hub `sport_or_game` value this plugin claims, if any
    cardhub_id_field = None   # card-hub's card field holding this game's card id (exact match, no name lookup), if any
    sections = []             # [Section], in display order
    limits = []               # [Limit], deck construction rules
    tallies = []              # [Tally], counts shown above a deck's checks
    opening_hand = OpeningHand()   # hand size, redraw rule, set-aside cards and turn draws for a test draw
    any_resource = "any resource pays"   # how a suggestion words a cost any resource pays
    battle_zones = []   # [battle.BattleZone] for one player's side; empty = the game has no test battles
    variant_word = "version"   # one of several cards sharing a name (another set's version of it)
    unpaid_label = "can't pay"   # tag on a recommendation with a cost the deck's resources can't pay
    support_label = "A card with no cost"   # Deck Lab's reason for a card with no cost providing no resource
    sorts = []    # [CardSort] the collection's Sort choices, after name
    groups = []   # [CardGroup] the collection's Group choices
    measure = "points"   # what an attack achieves (Table.score), charted per turn by Analyze, e.g. "apples picked"

    def __init__(self):
        self.cache = Cache(self.key)
        self._rules = {}

    def resource_label(self, resource):
        return resource

    basic_resource_label = None
    basic_resource_kinds = frozenset()

    def is_basic_resource(self, card):
        return False

    async def basic_resource(self, kind):
        """A default printing when the collection has no basic resource of this kind."""
        return None

    def support_fit(self, card, deck):
        """Priority and reason for a support card, or None if it lacks a target."""
        return 0, ""

    def card_kinds(self, card):
        """The resource kinds `card` itself belongs to, for Deck Lab to keep a deck to its resources: a set (empty: it
        fits any deck), or None if the game doesn't say (the card's costs decide)."""
        return None

    async def get_card(self, card_id):
        """-> Card or None"""
        raise NotImplementedError

    async def get_cards(self, card_ids):
        cards = await asyncio.gather(*(self.get_card(i) for i in set(card_ids)))
        return {c.id: c for c in cards if c}

    async def search(self, query):
        """Name search over the whole card pool -> [Card] (details may be left empty)."""
        raise NotImplementedError

    async def resolve(self, name, set_name, number):
        """Match an external collection row to a card id, or None."""
        return None

    async def external_row(self, card_id):
        """How a collection app would write this card down: (name, set name, card number). The
        reverse of `resolve`; used when pushing a deck's unowned cards to card-hub as wanted rows."""
        card = await self.get_card(card_id)
        return (card.name if card else card_id), None, None

    async def leads_to_names(self, card):
        """{leads_to label: [names]}: cards anywhere in the game's pool (owned or not) with a requirement under that
        label that `card` meets, e.g. {"Grows into": [...]}; a card's popup lists the unowned ones too."""
        return {}

    async def simulate_turns(self, hand, set_aside, draws):
        """Play out a test draw's turn draws: hand [Card], set_aside [(label, [Card])], draws [Card] (one per turn).
        -> TurnNotes with one line per draw (e.g. what could be done that turn), or None to show the draws bare."""
        return None

    async def play_battle(self, table):
        """Play one test battle on `table` (a battle.Table holding both decks, unshuffled, in "deck") until
        someone wins: shuffle, deal, take turns (`table.next_turn`), move pieces, and finish with `table.end`.
        Call `table.played(piece)` for each card a player plays (puts into play, or uses), so a trial can tell a
        card that is never played."""
        raise NotImplementedError

    # Optional, so test battles run on several cores (battle.play_many): `run_battle(table, data)` plays one battle as
    # play_battle does, as a plain module-level function (a worker process imports it), from `data`, what
    # `battle_data(cards)` gathered for those cards up front. None = battles run one after another in the server.
    run_battle = None

    async def battle_data(self, cards):
        """-> what `run_battle` reads for battles between these cards (e.g. their texts); it is sent to worker processes."""
        return None

    def solo_opponent(self):
        """-> (name, [Card]) for the side a deck plays against in a solo game (Analyze): cards that just sit there
        to be scored against. None = the game has no solo games (Analyze uses `simulate_turns`). `play_battle`
        sees a solo game as `table.solo_turns` set: player 1 takes no actions, and the game stops after that many
        of player 0's turns."""
        return None

    async def card_rules(self, card):
        """-> CardRules for one card. Override to describe requirements, wants, costs, resources."""
        return CardRules()

    async def battle_gaps(self, card):
        """-> [{"text", "report"?, "report_label"?}]: what of `card` test battles don't play yet, each in the game's words
        with a link to report it (Deck Lab shows them beside a verdict on the card: a gap can only undersell it).
        Empty = all of it is played, or the game doesn't say."""
        return []

    async def rules_for(self, card):
        if card.id not in self._rules:
            self._rules[card.id] = await self.card_rules(card)
        return self._rules[card.id]


_games = None
_plugins = []   # [{"entry_point", "package", "version", "game" (key) or "error"}] for the UI


_photos = {}   # {game key: {card id: photo URL}}, read from the collection; cleared by clear_photos()


def photos(game_key):
    """{card id: URL} of the user's own photos (card-hub images) for cards matched in the collection."""
    if game_key not in _photos:
        with db.connect() as conn:
            _photos[game_key] = {r["card_id"]: r["image"] for r in conn.execute(
                "SELECT card_id, image FROM collection WHERE game = ? AND card_id IS NOT NULL AND image IS NOT NULL "
                "ORDER BY id DESC", (game_key,))}
    return _photos[game_key]


def clear_photos():
    _photos.clear()


_shown = {}   # (game key, card id): (the plugin's Card, photo URL, its copy with the photo), so the copy is made once


def _with_photo(card, game_key):
    url = card and photos(game_key).get(card.id)
    if not url or card.image == card.image_large == url:   # get_cards goes through get_card: already copied
        return card
    was, url_then, copy = _shown.get((game_key, card.id), (None, None, None))
    if was is not card or url_then != url:   # search's brief cards are new each time, and copied each time
        copy = dataclasses.replace(card, image=url, image_large=url)
        _shown[(game_key, card.id)] = (card, url, copy)
    return copy


def _use_photos(game):
    """A card with a photo in the collection shows that photo instead of the plugin's image, everywhere: wraps
    the game's card getters and search (copying the Card, so the plugin's own cache keeps its image).
    Each card the plugin builds is kept in memory too (as `rules_for` keeps its rules): checking one deck looks at
    every card owned, and a plugin builds each from its own cache's rows, two database reads and a JSON parse a card
    (36 decks' checks: 10,751 cards built, 9.7 s)."""
    get_card, get_cards, search = game.get_card, game.get_cards, game.search
    built = {}   # card id: Card; a card not found isn't kept, so it is asked for again

    async def photo_card(card_id):
        if card_id not in built:
            card = await get_card(card_id)
            if card is None:
                return None
            built[card_id] = card
        return _with_photo(built[card_id], game.key)

    async def photo_cards(card_ids):
        return {i: _with_photo(c, game.key) for i, c in (await get_cards(card_ids)).items()}

    async def photo_search(query):
        return [_with_photo(c, game.key) for c in await search(query)]

    game.get_card, game.get_cards, game.search = photo_card, photo_cards, photo_search
    return game


def games():
    """{key: Game} for every installed plugin."""
    global _games
    if _games is None:
        _games = {}
        for ep in entry_points(group="card_deck_tester.games"):
            info = {"entry_point": ep.name, "package": ep.dist.name if ep.dist else None,
                    "version": ep.dist.version if ep.dist else None, "homepage": _homepage(ep.dist)}
            try:
                game = _use_photos(ep.load()())
                _games[game.key] = game
                info["game"] = game.key
            except Exception as e:
                log.exception("Failed to load game plugin %s", ep.name)
                info["error"] = f"{type(e).__name__}: {e}"
            _plugins.append(info)
    return _games


def _homepage(dist):
    """The package's homepage URL from its metadata ([project.urls] Homepage), if any."""
    if not dist:
        return None
    meta = dist.metadata
    for entry in meta.get_all("Project-URL") or []:
        label, _, url = entry.partition(",")
        if label.strip().lower() in ("homepage", "home", "repository", "source"):
            return url.strip()
    return meta.get("Home-page")


def plugins():
    """What was found under the entry point group, including plugins that failed to load."""
    games()
    return _plugins


def register(game):
    """Add a game directly (used by tests)."""
    games()[game.key] = _use_photos(game)


def get(key):
    return games().get(key)
