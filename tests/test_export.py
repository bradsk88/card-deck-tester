"""Deck export text: card list by section, then every check result with its rule. Uses a made-up game."""

from types import SimpleNamespace as Card

import pytest

from card_deck_tester.export import export_text

SECTIONS = [("sprout", "Sprouts"), ("tool", "Tools")]
ROWS = [(Card(id="g-2", name="Trowel", section="tool"), 1), (Card(id="g-1", name="Sproutling", section="sprout"), 3),
        (Card(id="g-9", name="Odd Rock", section="rock"), 2)]


def test_list_then_checks():
    checks = {"ok": False, "issues": [
        {"level": "error", "rule": "limit", "message": "Deck has 6 cards; it must have exactly 40."},
        {"level": "warning", "rule": "ownership", "message": "Deck uses 3× Sproutling (g-1) but you own 1."},
        {"level": "info", "rule": "ratio", "message": "3× Sproutling but only 0× Sun."}]}
    assert export_text("Moss deck", "Gardens", SECTIONS, ROWS, checks) == (
        "# Moss deck (Gardens)\n\nSprouts: 3\n3 Sproutling (g-1)\n\nTools: 1\n1 Trowel (g-2)\n\nOther: 2\n2 Odd Rock (g-9)\n"
        "\nChecks: not legal yet\n- Error (limit): Deck has 6 cards; it must have exactly 40.\n"
        "- Warning (ownership): Deck uses 3× Sproutling (g-1) but you own 1.\n"
        "- Info (ratio): 3× Sproutling but only 0× Sun.\n")


def test_clean_deck_and_list_only():
    assert export_text("D", "Gardens", SECTIONS, ROWS[:1], {"ok": True, "issues": []}).endswith(
        "\nChecks: legal\n- No issues found.\n")
    assert "Checks" not in export_text("D", "Gardens", SECTIONS, ROWS[:1], None)


def test_an_export_reads_back():
    """Import deck reads Export file's list (dev, 2026-12-21: 'export and import decks as files')."""
    from card_deck_tester.export import parse_text
    text = export_text("Moss (v2) deck", "Gardens", SECTIONS, ROWS, {"ok": True, "issues": [{"level": "info", "rule": "r", "message": "3 Odd (x-1)"}]})
    assert parse_text(text) == ("Moss (v2) deck", "Gardens", [("g-1", 3, "Sproutling"), ("g-2", 1, "Trowel"), ("g-9", 2, "Odd Rock")])
    assert parse_text("2 Trowel (g-2)\n1x Trowel (g-2)\nnot a card\n") == (None, None, [("g-2", 3, "Trowel")])


def test_import_deck_makes_a_draft_and_names_unknown_cards(tmp_path, monkeypatch):
    import asyncio
    from card_deck_tester import db, game, main
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()

    class Gardens:
        key, label = "gardens", "Gardens"

        async def get_cards(self, ids):
            return {i: Card(id=i) for i in ids if i != "g-9"}
    monkeypatch.setattr(game, "games", lambda: {"gardens": Gardens(), "other": type("O", (), {"key": "other", "label": "Other"})()})
    text = export_text("Moss deck", "Gardens", SECTIONS, ROWS, None)
    got = asyncio.run(main.import_deck(main.DeckText(text=text)))
    assert got["name"] == "Moss deck" and got["game"] == "gardens" and got["cards"] == 4 and got["skipped"] == ["2 Odd Rock (g-9)"]
    d, entries = main.deck_row(got["id"])
    assert d["status"] == "draft" and sorted(entries) == [("g-1", 3), ("g-2", 1)]
    with pytest.raises(main.HTTPException):          # no game in the text and two installed
        asyncio.run(main.import_deck(main.DeckText(text="2 Trowel (g-2)")))
    with pytest.raises(main.HTTPException):
        asyncio.run(main.import_deck(main.DeckText(text="# Empty (Gardens)\n")))
