"""card-hub deck import: decks map through synced collection rows, a deck already here is never
replaced (it is edited here), and decks gone from card-hub stay as local decks. Uses a made-up game."""

import asyncio

import pytest

from card_deck_tester import collection, db


class Gardens:
    key = "gardens"


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    with db.connect() as c:
        c.executemany("INSERT INTO collection (game, source, source_id, card_id, name, quantity) VALUES (?, 'cardhub', ?, ?, ?, 1)",
                      [("gardens", "10", "g-1", "Sproutling"), ("gardens", "11", None, "Mystery Seed")])
    return db.connect


def decks(conn):
    with conn() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM decks ORDER BY id")]
        for r in rows:
            r["cards"] = {e["card_id"]: e["quantity"] for e in c.execute("SELECT * FROM deck_cards WHERE deck_id = ?", (r["id"],))}
    return rows


def test_import_update_and_detach(conn):
    claims = {"gardens": Gardens()}
    names = {10: "Sproutling", 11: "Mystery Seed", 12: "Sold Card"}
    remote = [{"id": 1, "name": "Moss deck", "sport_or_game": "Gardens", "notes": "n",
               "cards": [{"card_id": 10, "quantity": 3}, {"card_id": 11, "quantity": 1}, {"card_id": 12, "quantity": 2}]},
              {"id": 2, "name": "Other", "sport_or_game": "Unknown game", "cards": []}]

    r = collection.import_cardhub_decks(remote, claims, names)
    assert r == {"decks_added": 1, "decks_updated": 0, "decks_unchanged": 0, "decks_detached": 0, "decks_skipped": 1,
                 "decks_skipped_names": ["Other"]}
    [d] = decks(conn)
    assert (d["name"], d["game"], d["source"], d["cards"]) == ("Moss deck", "gardens", "cardhub", {"g-1": 3})
    assert d["import_note"] == "Not imported (unmatched or not in your collection): 1× Mystery Seed, 2× Sold Card"

    remote[0].update(name="Moss deck v2", cards=[{"card_id": 10, "quantity": 2}])   # decks are edited here: never replaced
    r = collection.import_cardhub_decks(remote, claims, names)
    assert (r["decks_added"], r["decks_unchanged"]) == (0, 1)
    [d] = decks(conn)
    assert (d["name"], d["cards"]) == ("Moss deck", {"g-1": 3})

    # a read-only copy published from a tester (another install's) isn't imported
    r = collection.import_cardhub_decks(remote + [{"id": 3, "name": "Theirs", "sport_or_game": "Gardens", "published_from": "the deck tester",
                                                   "cards": []}], claims, names)
    assert r["decks_added"] == 0 and len(decks(conn)) == 1

    r = collection.import_cardhub_decks([], claims, names)
    assert r["decks_detached"] == 1
    [d] = decks(conn)
    assert (d["source"], d["cards"]) == (None, {"g-1": 3})


def test_deck_game_from_loose_name_or_cards(conn):
    claims = {"gardens": Gardens()}
    remote = [{"id": 1, "name": "Accented", "sport_or_game": " GÁRDENS ", "cards": []},
              {"id": 2, "name": "Blank game", "sport_or_game": "", "cards": [{"card_id": 10, "quantity": 2}]},
              {"id": 3, "name": "Blank, no matched cards", "sport_or_game": None, "cards": [{"card_id": 11, "quantity": 1}]}]
    r = collection.import_cardhub_decks(remote, claims, {})
    assert (r["decks_added"], r["decks_skipped_names"]) == (2, ["Blank, no matched cards"])
    assert [(d["name"], d["game"], d["cards"]) for d in decks(conn)] == [("Accented", "gardens", {}), ("Blank game", "gardens", {"g-1": 2})]


def test_a_deck_deleted_here_isnt_imported_again(conn):
    from fastapi.testclient import TestClient
    from card_deck_tester import main
    claims = {"gardens": Gardens()}
    remote = [{"id": 1, "name": "Moss deck", "sport_or_game": "Gardens", "cards": [{"card_id": 10, "quantity": 1}]}]
    collection.import_cardhub_decks(remote, claims, {})
    assert TestClient(main.app).delete(f"/api/decks/{decks(conn)[0]['id']}").status_code == 200
    assert collection.import_cardhub_decks(remote, claims, {})["decks_added"] == 0
    assert decks(conn) == []


class Hub:
    """A fake card-hub: GET /api/v1/cards and /api/v1/decks."""

    def __init__(self, monkeypatch, cards, decks):
        async def fetch_cards(url, token):
            self.calls.append("cards")
            return cards

        async def fetch_decks(url, token):
            self.calls.append("decks")
            return decks
        self.calls = []
        monkeypatch.setattr(collection, "fetch_cardhub_cards", fetch_cards)
        monkeypatch.setattr(collection, "fetch_cardhub_decks", fetch_decks)
        monkeypatch.setattr(collection, "cardhub_config", lambda: ("http://hub", "tok"))


def gardens_game():
    from card_deck_tester import game as games
    from card_deck_tester.model import Card

    class Garden(games.Game):
        key, cardhub_game = "gardens", "Gardens"

        async def get_card(self, card_id):
            return Card(card_id, card_id, "plants", image=f"http://art/{card_id}.png", image_large=f"http://art/{card_id}-l.png")

        async def search(self, query):
            return [await self.get_card("g-1"), await self.get_card("g-2")]

        async def resolve(self, name, set_name, number):
            return {"Sproutling": "g-1", "Bramble": "g-2"}.get(name)
    games.register(Garden())
    return games


HUB_CARDS = [{"id": 10, "player_or_character": "Sproutling", "sport_or_game": "Gardens", "image": "/images/sprout.jpg"},
             {"id": 13, "player_or_character": "Bramble", "sport_or_game": "Gardens"},
             {"id": 12, "player_or_character": "Sold Card", "sport_or_game": "Gardens", "status": "sold"}]
HUB_DECKS = [{"id": 1, "name": "Moss deck", "sport_or_game": "Gardens",
              "cards": [{"card_id": 10, "quantity": 2}, {"card_id": 12, "quantity": 1}]}]


def collection_rows(conn):
    with conn() as c:
        return {r["source_id"]: (r["card_id"], r["image"]) for r in c.execute("SELECT * FROM collection ORDER BY id")}


def test_sync_cards_only_and_decks_only(conn, monkeypatch):
    asyncio.run(sync_cards_only_and_decks_only(conn, monkeypatch))


async def sync_cards_only_and_decks_only(conn, monkeypatch):
    gardens_game()
    hub = Hub(monkeypatch, HUB_CARDS, HUB_DECKS)
    r = await collection.sync_cardhub(cards=True, decks=False)
    assert hub.calls == ["cards"] and decks(conn) == []
    assert (r["added"], r["updated"], r["removed"]) == (1, 1, 1)   # 13 new, 10 updated, local-only 11 gone
    assert "decks_added" not in r
    assert collection_rows(conn) == {"10": ("g-1", "http://hub/images/sprout.jpg"), "13": ("g-2", None)}

    with conn() as c:   # a decks sync leaves the collection alone
        c.execute("UPDATE collection SET quantity = 5 WHERE source_id = '10'")
    hub.calls.clear()
    r = await collection.sync_cardhub(cards=False, decks=True)
    assert "added" not in r and r["decks_added"] == 1
    with conn() as c:
        assert c.execute("SELECT quantity FROM collection WHERE source_id = '10'").fetchone()[0] == 5
    [d] = decks(conn)
    assert d["cards"] == {"g-1": 2}
    assert d["import_note"] == "Not imported (unmatched or not in your collection): 1× Sold Card"   # named though sold


def test_a_card_hub_photo_replaces_the_game_image(conn, monkeypatch):
    asyncio.run(card_hub_photo(conn, monkeypatch))


async def card_hub_photo(conn, monkeypatch):
    games = gardens_game()
    Hub(monkeypatch, HUB_CARDS, [])
    g = games.get("gardens")
    assert (await g.get_card("g-1")).image == "http://art/g-1.png"
    await collection.sync_cardhub(decks=False)
    one = await g.get_card("g-1")
    assert (one.image, one.image_large) == ("http://hub/images/sprout.jpg",) * 2
    assert (await g.get_cards(["g-1", "g-2"]))["g-2"].image == "http://art/g-2.png"   # no photo: the game's image
    assert [c.image for c in await g.search("")] == ["http://hub/images/sprout.jpg", "http://art/g-2.png"]

    with conn() as c:   # matching the row to another card moves the photo with it
        row = c.execute("SELECT id FROM collection WHERE source_id = '10'").fetchone()[0]
    collection.set_mapping(row, "g-2")
    assert (await g.get_card("g-1")).image == "http://art/g-1.png"
    assert (await g.get_card("g-2")).image == "http://hub/images/sprout.jpg"


def test_a_sync_writes_only_rows_that_changed(conn, monkeypatch):
    asyncio.run(sync_writes_only_changes(conn, monkeypatch))


async def sync_writes_only_changes(conn, monkeypatch):
    """A card sync runs at every open: rows card-hub didn't change aren't written (each written row held the server),
    so the deck checks kept with db.data_version stay kept; changed, new and gone rows are, past 50 at a time too."""
    gardens_game()
    many = [{"id": 100 + i, "player_or_character": "Bramble", "sport_or_game": "Gardens", "quantity": 1} for i in range(120)]
    Hub(monkeypatch, HUB_CARDS + many, [])
    await collection.sync_cardhub(decks=False)
    with conn() as c:
        assert c.execute("SELECT COUNT(*) FROM collection").fetchone()[0] == 122
    before = db.data_version()
    opened, connect = [], db.connect
    monkeypatch.setattr(db, "connect", lambda: opened.append(1) or connect())
    await collection.sync_cardhub(decks=False)
    monkeypatch.setattr(db, "connect", connect)
    assert db.data_version() == before
    assert len(opened) < 10   # not a connection and commit per row (122)

    many[5]["quantity"], many[99]["image"] = 3, "/images/bramble.jpg"
    Hub(monkeypatch, HUB_CARDS[1:] + many + [{"id": 300, "player_or_character": "Sproutling", "sport_or_game": "Gardens"}], [])
    r = await collection.sync_cardhub(decks=False)
    assert (r["added"], r["updated"], r["removed"]) == (1, 121, 1)
    assert db.data_version() > before
    with conn() as c:
        got = {r["source_id"]: (r["card_id"], r["quantity"], r["image"]) for r in c.execute("SELECT * FROM collection")}
    assert len(got) == 122 and "10" not in got
    assert got["105"] == ("g-2", 3, None) and got["199"] == ("g-2", 1, "http://hub/images/bramble.jpg")
    assert got["300"] == ("g-1", 1, None)


HUB_CARDS_DATED = [{**c, "created_at": f"2026-12-0{i} 10:00:00"} for i, c in enumerate(HUB_CARDS, 1)]


def test_a_sync_fills_in_card_hubs_added_date_on_rows_synced_without_one(conn, monkeypatch):
    asyncio.run(sync_fills_in_added_dates(conn, monkeypatch))


async def sync_fills_in_added_dates(conn, monkeypatch):
    """Rows synced before added_at existed get card-hub's created_at at the next sync."""
    gardens_game()
    Hub(monkeypatch, HUB_CARDS, [])
    await collection.sync_cardhub(decks=False)
    with conn() as c:
        assert [r[0] for r in c.execute("SELECT added_at FROM collection")] == [None, None]

    Hub(monkeypatch, HUB_CARDS_DATED, [])
    await collection.sync_cardhub(decks=False)
    with conn() as c:
        got = {r["source_id"]: r["added_at"] for r in c.execute("SELECT * FROM collection")}
    assert got == {"10": "2026-12-01 10:00:00", "13": "2026-12-02 10:00:00"}


def test_filling_in_added_dates_keeps_the_deck_checks_because_no_check_reads_them(conn, monkeypatch):
    asyncio.run(added_dates_keep_checks(conn, monkeypatch))


async def added_dates_keep_checks(conn, monkeypatch):
    gardens_game()
    Hub(monkeypatch, HUB_CARDS, [])
    await collection.sync_cardhub(decks=False)
    before = db.data_version()
    Hub(monkeypatch, HUB_CARDS_DATED, [])
    await collection.sync_cardhub(decks=False)
    assert db.data_version() == before
