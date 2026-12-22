"""Daily database copies: one per day, the newest 14 kept, names checked before a download."""

import os

from card_deck_tester import backups, db


def test_one_a_day_and_the_newest_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    for i in range(1, 17):   # 16 older days
        open(os.path.join(backups.backups_dir(), f"card-deck-tester-2026-01-{i:02d}.db"), "w").close()
    name = backups.take_if_due()
    assert name and backups.take_if_due() is None
    names = [b["name"] for b in backups.listing()]
    assert len(names) == backups.KEEP and names[0] == name and names[-1] == "card-deck-tester-2026-01-04.db"
    assert backups.path_of(name) and backups.path_of("../card-deck-tester.db") is None
