"""Plugin discovery reports loaded plugins and ones that failed to load."""

from card_deck_tester import game


class FakeDist:
    name, version = "card-deck-tester-gardens", "0.3.0"


class FakeEP:
    dist = FakeDist()

    def __init__(self, name, load):
        self.name, self.load = name, load


class Gardens(game.Game):
    key, label, cardhub_game = "gardens", "Gardens", "Gardens"


def broken():
    raise ImportError("no module named thorns")


def test_plugins_lists_loaded_and_failed(monkeypatch):
    eps = [FakeEP("gardens", lambda: Gardens), FakeEP("thorns", broken)]
    monkeypatch.setattr(game, "entry_points", lambda group: eps)
    monkeypatch.setattr(game, "_games", None)
    monkeypatch.setattr(game, "_plugins", [])
    assert list(game.games()) == ["gardens"]
    assert game.plugins() == [
        {"entry_point": "gardens", "package": "card-deck-tester-gardens", "version": "0.3.0", "game": "gardens"},
        {"entry_point": "thorns", "package": "card-deck-tester-gardens", "version": "0.3.0",
         "error": "ImportError: no module named thorns"},
    ]
