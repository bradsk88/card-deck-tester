# Card Deck Tester

Build and test trading card game decks from the cards you own. Self-hosted. Each game is a plugin.

- **Decks:** checks rerun on every change, and recommendations come from your collection.
- **Collection:** synced from [card-hub](https://github.com/bradsk88/card-hub), or added by hand.
- **Deck Lab:** trial any card you own, or build a deck around it. Test battles narrow the choices, and you pick between close calls.
- **Battles:** play a deck against the CPU player, or watch two decks play each other.

## Plugins

- [card-deck-tester-ptcg](https://github.com/bradsk88/card-deck-tester-ptcg): Pokémon TCG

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

Open http://localhost:8081. Data lives in `./data`. For card-hub, set its URL and token in **Settings**.

## Development

```sh
python -m venv .venv
.venv/bin/pip install -e . -e plugins/card-deck-tester-ptcg pytest
DATA_DIR=./data .venv/bin/uvicorn card_deck_tester.main:app --reload --port 8081
.venv/bin/python -m pytest tests
```

Core tests use a made-up game only.

## Screenshots

Card art is blurred here. Each plugin's repo shows its game's screens unblurred, e.g. [card-deck-tester-ptcg](https://github.com/bradsk88/card-deck-tester-ptcg).

A deck with its checks and damage by turn:

![A deck with its checks and damage by turn](docs/deck.jpg)

Edit mode with recommendations:

![Edit mode with recommendations](docs/edit.jpg)

Collection:

![Collection](docs/collection.jpg)

A card, with Deck Lab:

![Card view with Deck Lab](docs/card.jpg)

Build around, choosing between close calls:

![Build around: choose](docs/lab-choose.jpg)

Build around, the finished deck:

![Build around: review](docs/lab-review.jpg)

A battle replay:

![Battle replay](docs/replay.jpg)
