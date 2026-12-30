# Card Deck Tester

Build and test trading card game decks from the cards you own. Self-hosted. Each game is a plugin.

![A deck with its checks and damage by turn](docs/deck.jpg)

## Decks

Checks rerun on every change. Recommendations come from your collection.

![Edit mode with recommendations](docs/edit.jpg)

## Collection

Synced from [card-hub](https://github.com/bradsk88/card-hub), or added by hand.

![Collection](docs/collection.jpg)

## Deck Lab

Click any card you own to trial it, or build a deck around it.

![Card view with Deck Lab](docs/card.jpg)

Test battles narrow the choices. You pick between close calls.

![Build around: choose](docs/lab-choose.jpg)

![Build around: review](docs/lab-review.jpg)

## Battles

Play a deck against the AI, or watch two decks play each other.

![Battle replay](docs/replay.jpg)

Card art is blurred in these screenshots. The app shows each game's real cards.

## Run

```sh
git clone https://github.com/bradsk88/card-deck-tester
cd card-deck-tester
git clone <plugin repo> plugins/<plugin name>
docker compose up -d --build
```

Open http://localhost:8081. Data lives in `./data`. For card-hub, set its URL and token in **Settings**.

## Plugins

A plugin is a Python package that subclasses `card_deck_tester.game.Game` and registers it:

```toml
[project.entry-points."card_deck_tester.games"]
mygame = "my_package:MyGame"
```

See `card_deck_tester/model.py` for what a game describes. Known plugins: `card-deck-tester-ptcg`.

## Development

```sh
python -m venv .venv
.venv/bin/pip install -e . -e ../card-deck-tester-ptcg pytest
DATA_DIR=./data .venv/bin/uvicorn card_deck_tester.main:app --reload --port 8081
.venv/bin/python -m pytest tests
```

Core tests use a made-up game only.
