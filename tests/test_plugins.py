"""Plugin discovery reports loaded plugins and ones that failed to load."""

from card_deck_tester import game


class FakeMeta(dict):
    def get_all(self, key):
        return ["Homepage, https://example.com/gardens"] if key == "Project-URL" else None


class FakeDist:
    name, version = "card-deck-tester-gardens", "0.3.0"
    metadata = FakeMeta()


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
        {"entry_point": "gardens", "package": "card-deck-tester-gardens", "version": "0.3.0",
         "homepage": "https://example.com/gardens", "game": "gardens"},
        {"entry_point": "thorns", "package": "card-deck-tester-gardens", "version": "0.3.0",
         "homepage": "https://example.com/gardens", "error": "ImportError: no module named thorns"},
    ]


class Orchard(game.Game):
    key, label = "orchard", "Orchard"
    unpaid_label = "out of season"
    variant_word = "cutting"


def test_games_list_carries_the_games_own_words(monkeypatch):   # unpaid_label, variant_word
    from card_deck_tester import main
    monkeypatch.setattr(game, "_games", {"gardens": Gardens(), "orchard": Orchard()})
    assert [g["unpaid_label"] for g in main.list_games()] == ["can't pay", "out of season"]
    assert [g["variant_word"] for g in main.list_games()] == ["version", "cutting"]
