# Card Deck Tester

Build and test trading card game decks from the cards you own. Self-hosted. Each game is a plugin.

- **Decks:** checks rerun on every change, and recommendations come from your collection.
- **Collection:** synced from [card-hub](https://github.com/bradsk88/card-hub), or added by hand.
- **Deck Lab:** trial any card you own, or build a deck around it. Test battles narrow the choices, and you pick between close calls.
- **Battles:** play a deck against the CPU player, or watch two decks play each other.

## Plugins

- [card-deck-tester-ptcg](https://github.com/bradsk88/card-deck-tester-ptcg): Pokémon TCG
- [examples/playing-cards](examples/playing-cards): the 52 standard playing cards and a War-like battle, to try the app with no game of your own

A plugin is a Python package that subclasses `card_deck_tester.game.Game` and registers it:

```toml
[project.entry-points."card_deck_tester.games"]
mygame = "my_package:MyGame"
```

See `card_deck_tester/model.py` for what a game describes.

## Run

```sh
git clone https://github.com/bradsk88/card-deck-tester
cd card-deck-tester
git clone https://github.com/bradsk88/card-deck-tester-ptcg plugins/card-deck-tester-ptcg
docker compose up -d --build
```

To try it with playing cards instead: `cp -r examples/playing-cards plugins/` before `docker compose`.

Open http://localhost:8081. Data lives in `./data`. For card-hub, set its URL and token in **Settings**.

**Auto-sync cards** defaults to syncing when the app opens. Choose Off for manual
sync or an interval for background sync while the server runs. If due, the
server starts within 15 seconds. The interval counts from the last completed
card sync attempt, including manual runs and failures. Card sync sends queued
changes before importing the collection. Deck imports stay manual.

## Development

```sh
python -m venv .venv
.venv/bin/pip install -e . -e plugins/card-deck-tester-ptcg -e examples/playing-cards pytest
DATA_DIR=./data .venv/bin/uvicorn card_deck_tester.main:app --reload --port 8081
.venv/bin/python -m pytest tests examples
```

Core tests use made-up games only.

## Screenshots

From the playing-cards example. Each plugin's repo shows its own game, e.g. [card-deck-tester-ptcg](https://github.com/bradsk88/card-deck-tester-ptcg).

A deck with its checks and points by turn:

![A deck with its checks and points by turn](docs/deck.jpg)

Edit mode with recommendations:

![Edit mode with recommendations](docs/edit.jpg)

Collection, grouped by suit:

![Collection](docs/collection.jpg)

A card, with Deck Lab:

![Card view with Deck Lab](docs/card.jpg)

Build around a card:

![Build around: start](docs/lab-start.jpg)

Build around, the finished deck:

![Build around: review](docs/lab-review.jpg)

Playing a deck against the CPU player:

![Battle against the CPU player](docs/battle.jpg)

A battle replay:

![Battle replay](docs/replay.jpg)
