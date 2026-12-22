"""Plain-text deck export: the card list by section, then every check result (errors, warnings, info hints)."""

import re


def export_text(name, game_label, sections, rows, checks=None):
    """sections: [(key, label)]. rows: [(card, qty)]. checks: check_deck()'s result, or None for the list only."""
    lines = [f"# {name} ({game_label})"]
    known = {key for key, _ in sections}
    for key, label in list(sections) + [("other", "Other")]:
        part = [(c, q) for c, q in rows if (c.section if c.section in known else "other") == key]
        if part:
            lines.append(f"\n{label}: {sum(q for _, q in part)}")
            lines += [f"{q} {c.name} ({c.id})" for c, q in sorted(part, key=lambda r: r[0].name)]
    if checks is not None:
        # Each line names its rule, so a pasted export points back at the check that produced it
        lines.append(f"\nChecks: {'legal' if checks['ok'] else 'not legal yet'}")
        lines += [f"- {i['level'].capitalize()} ({i['rule']}): {i['message']}" for i in checks["issues"]] or ["- No issues found."]
    return "\n".join(lines) + "\n"


def parse_text(text):
    """The other way: (deck name, game label, [(card id, quantity, card name)]) from export_text's list. The header and
    the game label are optional (None); section lines and the Checks part are skipped. A name may hold brackets: the
    last "(...)" on a line is the card id (or the game label)."""
    name = label = None
    cards = {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("Checks:"):
            break
        if line.startswith("#") and name is None and not cards:
            head = line.lstrip("#").strip()
            m = re.fullmatch(r"(.*?)\s*\(([^()]+)\)", head)
            name, label = (m.group(1), m.group(2)) if m else (head, None)
            continue
        m = re.fullmatch(r"(\d+)\s*[x×]?\s+(.+?)\s*\(([^()\s]+)\)", line)
        if m:
            qty, card_name, cid = int(m.group(1)), m.group(2), m.group(3)
            cards[cid] = (cid, cards.get(cid, (None, 0))[1] + qty, card_name)
    return name, label, list(cards.values())
