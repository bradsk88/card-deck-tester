# card-deck-tester

A self-hosted deck builder and tester for trading card games. The core knows nothing about any
one game: each game is a plugin package that turns its cards into a shared vocabulary, and the
core checks decks using only that vocabulary.

## What the core does

- **Deck builder**: search a game's card pool or only cards you own, add/remove, see owned counts.
  Each deck belongs to one game.
- **Checks**, re-run on every change, from what the plugin declares:
  - Construction limits: min/max/exactly N cards, in total or per card name, with exceptions
  - Requirements: a card can't be played without other cards (with alternative routes)
  - Wants: a card works better with other cards, or needs every card of a kind to match
  - Resources: costs that nothing in the deck provides
  - Ownership: cards in the deck you don't own enough of
- **Suggestions** from your collection for missing requirements and wants.
- **Collection**: add cards by hand, or sync from [card-hub](https://github.com/bradsk88/card-hub)'s
  read-only `/api/v1` (Personal API Token). Each plugin claims a card-hub `sport_or_game` value;
  rows for games with no installed plugin are skipped and counted in the sync summary.
- **Deck import** from card-hub (one-way, on each sync; needs a card-hub with `GET /api/v1/decks`).
  Deck cards map through the synced collection; cards that don't map are listed on the deck. Each
  sync replaces an imported deck with the card-hub version; a deck deleted in card-hub stays here as
  a local deck.
- Plain-text deck list export.

Not yet: test battles (planned: player vs AI and AI vs AI), deck list import.

## Plugins

A plugin is a Python package that subclasses `card_deck_tester.game.Game` and registers it under
the `card_deck_tester.games` entry point group:

```toml
[project.entry-points."card_deck_tester.games"]
mygame = "my_package:MyGame"
```

The `Game` subclass gives the game's sections and limits, fetches and searches cards, matches
collection rows to card ids, and returns each card's `CardRules` (see `card_deck_tester/model.py`).
`self.cache` is a persistent key/value store for card data.

Known plugins: `card-deck-tester-ptcg` (Pokémon TCG).

**Settings → Games** lists the installed plugins, their versions and card-hub games, and any
plugin that failed to load with its error.

## Running

```sh
git clone <plugin url> plugins/<plugin name>    # once per game
docker compose up -d --build
```

Open http://localhost:8081. To sync from card-hub, go to **Settings** and enter the card-hub URL
and a token from card-hub's *Settings → Personal API Token*, then **Sync cards and decks from card-hub** (on the Decks or Collection page).

Data (SQLite, including plugin card caches) lives in `./data`.

## Development

```sh
python -m venv .venv
.venv/bin/pip install -e . -e ../card-deck-tester-ptcg pytest
DATA_DIR=./data .venv/bin/uvicorn card_deck_tester.main:app --reload --port 8081
.venv/bin/python -m pytest tests
```

Core tests use a made-up game only.
