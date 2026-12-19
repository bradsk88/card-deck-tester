"""Deck export text: card list by section, then every check result with its rule. Uses a made-up game."""

from types import SimpleNamespace as Card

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
