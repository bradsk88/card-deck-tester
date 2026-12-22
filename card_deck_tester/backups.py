"""Daily copies of the tester's database: its decks, their history and Deck Lab data exist nowhere else
(card-hub holds the cards, not these)."""

import asyncio
import os
import re
import sqlite3
from datetime import date

from . import db

KEEP = 14
NAME = re.compile(r"^card-deck-tester-\d{4}-\d{2}-\d{2}\.db$")


def backups_dir():
    d = os.path.join(db.DATA_DIR, "backups")
    os.makedirs(d, exist_ok=True)
    return d


def listing():
    """Newest first: [{name, size}]."""
    names = sorted((n for n in os.listdir(backups_dir()) if NAME.match(n)), reverse=True)
    return [{"name": n, "size": os.path.getsize(os.path.join(backups_dir(), n))} for n in names]


def path_of(name):
    p = os.path.join(backups_dir(), name)
    return p if NAME.match(name) and os.path.exists(p) else None


def take():
    """Today's copy (sqlite's online backup: safe while the app writes), then only the newest KEEP stay."""
    name = f"card-deck-tester-{date.today().isoformat()}.db"
    src, out = sqlite3.connect(db.db_path()), sqlite3.connect(os.path.join(backups_dir(), name))
    try:
        src.backup(out)
    finally:
        out.close()
        src.close()
    for old in listing()[KEEP:]:
        os.remove(os.path.join(backups_dir(), old["name"]))
    return name


def take_if_due():
    today = f"card-deck-tester-{date.today().isoformat()}.db"
    return None if path_of(today) else take()


async def run_daily():
    while True:
        try:
            take_if_due()
        except Exception as e:  # a full disk etc.: try again next hour
            print(f"card-deck-tester: backup failed: {e}")
        await asyncio.sleep(3600)
