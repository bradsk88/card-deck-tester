"""Plain-text deck export: the card list by section, then every check result (errors, warnings, info hints)."""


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
