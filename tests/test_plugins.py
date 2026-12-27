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


def test_modules_load_on_every_page_from_their_own_folder():
    """A module (main.MODULES) ships its own static files: the page loads each one after the core's, and they're
    served from /modules/<key>/ with no-cache, like the core's."""
    from fastapi.testclient import TestClient
    from card_deck_tester import main
    client = TestClient(main.app)
    page = client.get("/")
    assert page.headers["cache-control"] == "no-cache"
    for m in main.MODULES:
        for a in m.ASSETS:
            assert f"/modules/{m.KEY}/{a}" in page.text
            assert page.text.index("/static/app.js") < page.text.index(f"/modules/{m.KEY}/{a}")
            r = client.get(f"/modules/{m.KEY}/{a}")
            assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"


def test_module_routes_sit_under_api_once():
    """A module's routes keep the core's paths (/api/decks/<id>/trial), not a doubled prefix."""
    from card_deck_tester import main
    paths = set(main.app.openapi()["paths"])
    assert "/api/decks/{deck_id}/trial" in paths and "/api/decks/{deck_id}/trial-line" in paths
    assert not any(p.startswith("/api/api/") for p in paths)


def test_games_list_carries_the_collections_sort_and_group_choices(monkeypatch):
    from card_deck_tester import main
    from card_deck_tester.model import CardGroup, CardSort

    class Grove(Gardens):
        key = "grove"
        sorts = [CardSort("height", "Height")]
        groups = [CardGroup("season", "Season", order=["spring", "summer"], names={"spring": "Spring"})]
    monkeypatch.setattr(game, "_games", {"gardens": Gardens(), "grove": Grove()})
    gardens, grove = main.list_games()
    assert gardens["sorts"] == [] and gardens["groups"] == []
    assert grove["sorts"] == [{"attr": "height", "label": "Height", "high_first": True}]
    assert grove["groups"] == [{"attr": "season", "label": "Season", "order": ["spring", "summer"], "names": {"spring": "Spring"}}]


def test_cards_are_built_once_and_photos_still_apply(monkeypatch):
    """A plugin builds each card once (checking a deck looks at every card owned); a card it doesn't find is asked
    for again, and a photo added to the collection later still shows."""
    import asyncio
    from card_deck_tester.model import Card

    asked = []

    class Pond(game.Game):
        key, label = "pond", "Pond"

        async def get_card(self, card_id):
            asked.append(card_id)
            return Card(id=card_id, name=card_id.title(), section="s", image="plugin.png") if card_id != "gone" else None

    monkeypatch.setitem(game._photos, "pond", {})
    g = game._use_photos(Pond())

    async def run():
        assert set(await g.get_cards(["frog", "newt"])) == {"frog", "newt"}
        assert (await g.get_card("frog")).image == "plugin.png"
        assert await g.get_card("gone") is None and await g.get_card("gone") is None
        game._photos["pond"]["frog"] = "photo.webp"
        assert (await g.get_card("frog")).image == "photo.webp"

    asyncio.run(run())
    assert sorted(asked) == ["frog", "gone", "gone", "newt"]
