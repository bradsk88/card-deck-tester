"""card-hub deck import: decks map through synced collection rows, re-syncs replace imported
decks, and decks gone from card-hub stay as local decks. Uses a made-up game."""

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

    remote[0].update(name="Moss deck v2", cards=[{"card_id": 10, "quantity": 2}])
    r = collection.import_cardhub_decks(remote, claims, names)
    assert r["decks_updated"] == 1
    [d] = decks(conn)
    assert (d["name"], d["cards"], d["import_note"]) == ("Moss deck v2", {"g-1": 2}, None)

    r = collection.import_cardhub_decks([], claims, names)
    assert r["decks_detached"] == 1
    [d] = decks(conn)
    assert (d["source"], d["cards"]) == (None, {"g-1": 2})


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
