import os
import sqlite3
from contextlib import contextmanager

DATA_DIR = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "data"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS plugin_cache (     -- card data cached by game plugins
  game TEXT NOT NULL,
  key TEXT NOT NULL,
  value TEXT NOT NULL,
  PRIMARY KEY (game, key)
);

CREATE TABLE IF NOT EXISTS collection (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  game TEXT NOT NULL,                         -- game plugin key
  source TEXT NOT NULL,                       -- cardhub | manual
  source_id TEXT NOT NULL,                    -- id in the source, or a generated id for manual rows
  card_id TEXT,                               -- the game's card id (NULL = unmatched)
  name TEXT,
  set_name TEXT,
  card_number TEXT,
  quantity INTEGER NOT NULL DEFAULT 1,
  synced_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE(source, source_id)
);

CREATE TABLE IF NOT EXISTS decks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  game TEXT NOT NULL,
  name TEXT NOT NULL,
  notes TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS lab_seeds (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  game TEXT NOT NULL,
  card_id TEXT NOT NULL,
  retry_after INTEGER NOT NULL DEFAULT 0,
  UNIQUE(game, card_id)
);

CREATE TABLE IF NOT EXISTS lab_push (
  endpoint TEXT PRIMARY KEY,
  keys TEXT NOT NULL,
  last_id INTEGER NOT NULL,
  retry_after INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS lab_discoveries (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  game TEXT NOT NULL,
  shared INTEGER NOT NULL,
  signature TEXT NOT NULL,
  created INTEGER NOT NULL,
  result TEXT NOT NULL,
  draft INTEGER REFERENCES decks(id) ON DELETE SET NULL,
  UNIQUE(game, shared, signature)
);

CREATE TABLE IF NOT EXISTS lab_matchups (
  first_id INTEGER NOT NULL REFERENCES lab_discoveries(id) ON DELETE CASCADE,
  second_id INTEGER NOT NULL REFERENCES lab_discoveries(id) ON DELETE CASCADE,
  first_wins INTEGER,
  second_wins INTEGER,
  draws INTEGER,
  retry_after INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (first_id, second_id),
  CHECK (first_id < second_id)
);
CREATE INDEX IF NOT EXISTS lab_matchups_pending ON lab_matchups(retry_after, second_id, first_id) WHERE draws IS NULL;

CREATE TABLE IF NOT EXISTS lab_ratings (
  id INTEGER PRIMARY KEY REFERENCES lab_discoveries(id) ON DELETE CASCADE,
  game TEXT NOT NULL,
  elo REAL NOT NULL DEFAULT 1500,
  wins INTEGER NOT NULL DEFAULT 0,
  losses INTEGER NOT NULL DEFAULT 0,
  draws INTEGER NOT NULL DEFAULT 0,
  opponents INTEGER NOT NULL DEFAULT 0,
  remaining INTEGER NOT NULL,
  retired INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS lab_ratings_waiting ON lab_ratings(id) WHERE remaining>0;
CREATE INDEX IF NOT EXISTS lab_matchups_order ON lab_matchups(second_id,first_id);
CREATE INDEX IF NOT EXISTS lab_lists ON lab_discoveries(game,signature);

CREATE TABLE IF NOT EXISTS deck_cards (
  deck_id INTEGER NOT NULL REFERENCES decks(id) ON DELETE CASCADE,
  card_id TEXT NOT NULL,
  quantity INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (deck_id, card_id)
);

CREATE TABLE IF NOT EXISTS deck_tags (       -- words the person groups decks by (Random: <tag> in battles); kept here only
  deck_id INTEGER NOT NULL REFERENCES decks(id) ON DELETE CASCADE,
  tag TEXT NOT NULL,
  PRIMARY KEY (deck_id, tag)
);

CREATE TABLE IF NOT EXISTS deck_versions (  -- a deck as it was, before a change (see versions.py)
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  deck_id INTEGER NOT NULL REFERENCES decks(id) ON DELETE CASCADE,
  reason TEXT NOT NULL,                       -- edit | sync | restore | push
  name TEXT NOT NULL,
  notes TEXT,
  cards TEXT NOT NULL,                        -- JSON [[card id, quantity], ...]
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS deck_analyses (  -- Analyze runs: the average per turn over n test hands
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  deck_id INTEGER NOT NULL REFERENCES decks(id) ON DELETE CASCADE,
  n INTEGER NOT NULL,                         -- hands drawn
  measure TEXT NOT NULL,                      -- what the numbers are, e.g. apples
  average TEXT NOT NULL,                      -- JSON [turn 1 average, turn 2, ...]
  note TEXT,                                  -- the game's assumptions
  cards TEXT NOT NULL,                        -- JSON [[card id, quantity], ...] the deck held
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS dropped_decks (   -- source decks deleted here, so a sync doesn't bring them back
  source TEXT NOT NULL,
  source_id TEXT NOT NULL,
  name TEXT,
  PRIMARY KEY (source, source_id)
);

CREATE TABLE IF NOT EXISTS outbox (          -- card - / + not sent to card-hub yet (it was down); sent in order
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  game TEXT NOT NULL,
  card_id TEXT NOT NULL,
  name TEXT,
  delta INTEGER NOT NULL,                     -- 1 or -1: a change, never a total, so a phone edit in card-hub stands
  made_at TEXT NOT NULL DEFAULT (datetime('now')),
  error TEXT                                  -- card-hub's reason when it refused this change on a later try
);

CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT
);

CREATE TABLE IF NOT EXISTS data_version (    -- one row: n goes up on every change to what a deck's checks read
  n INTEGER NOT NULL
);
INSERT INTO data_version (n) SELECT 0 WHERE NOT EXISTS (SELECT 1 FROM data_version);
"""

# The tables a deck's checks read (its cards, the other decks, the collection, changes waiting for card-hub): triggers
# count every change to them, whatever made it (a request, a card-hub sync, Deck Lab), so a saved check answer stands
# only while data_version is what it was. An update counts only if a value changed, other than these columns no check
# reads: the card sync on each open rewrites every collection row with a new synced_at, and the first sync after
# added_at came in fills it on every row
CHECKED_TABLES = {"decks": {"updated_at", "source_updated_at", "publish_note", "import_note"},
                  "deck_cards": set(), "collection": {"synced_at", "added_at"}, "outbox": set()}


def make_triggers(conn):
    """(Re)made at each start, so a column a migration adds is compared too."""
    for table, unread in CHECKED_TABLES.items():
        cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})") if r["name"] not in unread]
        changed = " OR ".join(f"OLD.{c} IS NOT NEW.{c}" for c in cols)
        for op, when in (("INSERT", ""), ("UPDATE", f" WHEN {changed}"), ("DELETE", "")):
            name = f"{table}_{op.lower()}_counts"
            conn.execute(f"DROP TRIGGER IF EXISTS {name}")
            conn.execute(f"CREATE TRIGGER {name} AFTER {op} ON {table}{when} BEGIN UPDATE data_version SET n = n + 1; END")


def db_path():
    os.makedirs(DATA_DIR, exist_ok=True)
    return os.path.join(DATA_DIR, "card-deck-tester.db")


@contextmanager
def connect():
    conn = sqlite3.connect(db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


MIGRATIONS = [  # (table, column, definition) added to databases made before the column existed
    ("decks", "source", "TEXT"),          # NULL = made here | cardhub
    ("decks", "source_id", "TEXT"),       # deck id in the source
    ("decks", "import_note", "TEXT"),     # what the last import couldn't bring over
    ("collection", "source_game", "TEXT"),  # the source's own game name (card-hub sport_or_game)
    ("collection", "status", "TEXT"),       # the source's status: owned | listed | wanted (NULL = owned)
    ("decks", "source_updated_at", "TEXT"),  # the source deck's updated_at when last imported or pushed
    ("decks", "status", "TEXT"),             # NULL = active | draft (a draft's cards don't count as used by other decks)
    ("collection", "image", "TEXT"),         # the source's photo of the card (URL); shown instead of the game's image
    ("deck_analyses", "method", "TEXT"),     # solo = solo games by the Battle rules; NULL = older per-hand estimate
    ("decks", "publish", "INTEGER NOT NULL DEFAULT 0"),  # 1 = a read-only copy is kept in card-hub, re-pushed on each edit
    ("decks", "publish_note", "TEXT"),       # why the last publish failed (NULL = it worked)
    # the main deck of the alternates group this deck is in (decks built one at a time, cards moved between them);
    # NULL = a main, or in no group
    ("decks", "alternate_of", "INTEGER REFERENCES decks(id) ON DELETE SET NULL"),
    ("collection", "manual_match", "INTEGER NOT NULL DEFAULT 0"),
    ("collection", "added_at", "TEXT"),      # when the card was added to the source's collection (card-hub created_at)
]


LAB_TAG = "Deck Lab"   # the tag on every deck Deck Lab builds


def init():
    with connect() as conn:
        conn.executescript(SCHEMA)
        for table, column, definition in MIGRATIONS:
            if column not in {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        # Deck Lab decks were named "<card> (Deck Lab)" before they had a tag
        old = [r["id"] for r in conn.execute("SELECT id FROM decks WHERE name LIKE '% (Deck Lab)'")]
        conn.executemany("INSERT OR IGNORE INTO deck_tags (deck_id, tag) VALUES (?, ?)", [(i, LAB_TAG) for i in old])
        conn.executemany("UPDATE decks SET name = substr(name, 1, length(name) - 11) WHERE id = ?", [(i,) for i in old])
        make_triggers(conn)


def data_version():
    """A number that changes whenever anything a deck's checks read changes (see make_triggers)."""
    with connect() as conn:
        return conn.execute("SELECT n FROM data_version").fetchone()["n"]


def get_setting(key, default=None):
    with connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key, value):
    with connect() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

