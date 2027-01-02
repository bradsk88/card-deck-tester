"""The owned-card collection: synced from card-hub's /api/v1, or added by hand. Each card-hub row
goes to the game plugin that claims its `sport_or_game` value. card-hub's wanted rows are kept too
(decks pushed from here use them for cards you don't own) but never count as owned."""

import asyncio
import os
import re
import unicodedata
import uuid

import httpx

from . import db, game as games, versions

KEEP_STATUSES = {"owned", "listed", "wanted"}   # card-hub statuses synced: in hand, or wanted for a deck
OWNED = "COALESCE(status, 'owned') != 'wanted'"   # SQL: a collection row the user has in hand


def game_name_key(name):
    """card-hub game names are free text on decks: compare ignoring case, accents and spacing
    ("Gardens", "gardens " and "GARDENS" all give "gardens")."""
    plain = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", plain.lower())


def cardhub_config():
    url = db.get_setting("cardhub_url") or os.environ.get("CARDHUB_URL", "")
    token = db.get_setting("cardhub_token") or os.environ.get("CARDHUB_TOKEN", "")
    return url.rstrip("/"), token


async def fetch_cardhub_cards(url, token):
    cards, offset, page = [], 0, 500
    async with httpx.AsyncClient(timeout=30) as http:
        while True:
            res = await http.get(
                f"{url}/api/v1/cards",
                params={"category": "tcg", "limit": page, "offset": offset},
                headers={"Authorization": f"Bearer {token}"},
            )
            if res.status_code == 401:
                raise PermissionError("card-hub rejected the API token")
            res.raise_for_status()
            batch = res.json()
            cards += batch
            if len(batch) < page:
                return cards
            offset += page


async def fetch_cardhub_decks(url, token):
    """-> [deck with cards: [{card_id, quantity}]], or None if this card-hub has no deck API yet."""
    async with httpx.AsyncClient(timeout=30) as http:
        res = await http.get(f"{url}/api/v1/decks", headers={"Authorization": f"Bearer {token}"})
    if res.status_code == 404:
        return None
    res.raise_for_status()
    return res.json()


def import_cardhub_decks(decks, claims, remote_names):
    """Copy card-hub decks the tester doesn't have yet into local decks, except ones deleted here (see `dropped_decks`) and
    the read-only copies the tester publishes (published_from). Decks are edited here, so a deck already here is never
    replaced. Deck cards map through the synced collection rows. remote_names: {card-hub card id: name} for naming cards that couldn't be mapped."""
    with db.connect() as conn:
        mapped = {r["source_id"]: (r["game"], r["card_id"]) for r in conn.execute(
            "SELECT source_id, game, card_id FROM collection WHERE source = 'cardhub' AND card_id IS NOT NULL")}
        existing = {r["source_id"]: r["id"] for r in conn.execute("SELECT id, source_id FROM decks WHERE source = 'cardhub'")}
        dropped = {r["source_id"] for r in conn.execute("SELECT source_id FROM dropped_decks WHERE source = 'cardhub'")}
    by_key = {g.key: g for g in claims.values()}
    added = unchanged = 0
    skipped = []
    for d in decks:
        if str(d["id"]) in dropped:        # deleted here: card-hub keeps it, the tester doesn't
            continue
        if existing.pop(str(d["id"]), None):  # already here: the tester's copy is the one that's edited
            unchanged += 1
            continue
        if d.get("published_from"):          # a copy published from a tester (another install's, or one deleted here)
            continue
        g = claims.get(game_name_key(d.get("sport_or_game")))
        if not g:
            # The deck's game text is optional free text in card-hub; fall back to its cards' game
            card_games = {mapped[str(dc["card_id"])][0] for dc in d.get("cards") or [] if str(dc["card_id"]) in mapped}
            g = by_key.get(card_games.pop()) if len(card_games) == 1 else None
        if not g:
            skipped.append(d.get("name") or "Untitled")
            continue
        qty, missing = {}, []
        for dc in d.get("cards") or []:
            game_key, card_id = mapped.get(str(dc["card_id"]), (None, None))
            if card_id and game_key == g.key:
                qty[card_id] = qty.get(card_id, 0) + (dc.get("quantity") or 1)
            else:
                name = remote_names.get(dc["card_id"]) or f"card-hub card {dc['card_id']}"
                missing.append(f"{dc.get('quantity') or 1}× {name}")
        note = (f"Not imported (unmatched or not in your collection): {', '.join(missing)}" if missing else None)
        sid = str(d["id"])
        with db.connect() as conn:
            deck_id = conn.execute(
                "INSERT INTO decks (game, name, notes, source, source_id, import_note, source_updated_at) "
                "VALUES (?, ?, ?, 'cardhub', ?, ?, ?)",
                (g.key, d.get("name") or "Untitled", d.get("notes"), sid, note, d.get("updated_at"))).lastrowid
            added += 1
            conn.executemany("INSERT INTO deck_cards (deck_id, card_id, quantity) VALUES (?, ?, ?)",
                             [(deck_id, cid, q) for cid, q in qty.items()])
    # Decks deleted in card-hub stay here as ordinary local decks rather than vanishing
    with db.connect() as conn:
        conn.executemany("UPDATE decks SET source = NULL, source_id = NULL, import_note = 'No longer in card-hub; now a local deck.' "
                         "WHERE id = ?", [(i,) for i in existing.values()])
    return {"decks_added": added, "decks_updated": 0, "decks_unchanged": unchanged, "decks_detached": len(existing),
            "decks_skipped": len(skipped), "decks_skipped_names": skipped}


async def test_cardhub():
    """Check the URL and token by fetching one card. -> message for the UI (raises on failure)."""
    url, token = cardhub_config()
    if not url or not token:
        raise ValueError("Set the card-hub URL and API token first (card-hub: Settings -> Personal API Token)")
    async with httpx.AsyncClient(timeout=15) as http:
        res = await http.get(f"{url}/api/v1/cards", params={"limit": 1}, headers={"Authorization": f"Bearer {token}"})
    if res.status_code == 401:
        raise PermissionError("card-hub rejected the API token")
    res.raise_for_status()
    return f"Connected to card-hub at {url}"


async def sync_cardhub(progress=lambda **kw: None, cards=True, decks=True):
    """Sync the card-hub collection (cards) and/or decks. progress(phase=..., done=..., total=...) is called as
    the sync goes."""
    url, token = cardhub_config()
    if not url or not token:
        raise ValueError("Set the card-hub URL and API token first (card-hub: Settings -> Personal API Token)")
    claims = {game_name_key(g.cardhub_game): g for g in games.games().values() if g.cardhub_game}
    result = {}
    if cards:
        progress(phase="Sending waiting changes to card-hub", done=0, total=0)
        result["outbox"] = await flush_outbox()
        result.update(await sync_cards(url, token, claims, progress))
    if decks:
        progress(phase="Importing decks from card-hub", done=0, total=0)
        remote_decks = await fetch_cardhub_decks(url, token)
        if remote_decks is None:
            result["decks_note"] = "This card-hub has no deck API yet (needs GET /api/v1/decks); decks not imported."
        else:
            # names for deck cards that can't be mapped (sold, unmatched): every card-hub row, matched or not
            names = {c["id"]: c.get("player_or_character") for c in await fetch_cardhub_cards(url, token)}
            result.update(import_cardhub_decks(remote_decks, claims, names))
    return result


async def sync_cards(url, token, claims, progress):
    progress(phase="Fetching cards from card-hub", done=0, total=0)
    remote, skipped = [], 0
    for c in await fetch_cardhub_cards(url, token):
        if c.get("status", "owned") not in KEEP_STATUSES:
            continue
        g = claims.get(game_name_key(c.get("sport_or_game")))
        remote.append((g, c))      # g None: no plugin for its game - kept (unmatched) so the UI can show it
        if not g:
            skipped += 1

    with db.connect() as conn:
        existing = {r["source_id"]: dict(r) for r in conn.execute("SELECT * FROM collection WHERE source = 'cardhub'")}

    # Rows are written together, and only those that changed: a connection and a commit each held the server for
    # 5.4 s on Tower at every open (this sync runs then), and nothing else was answered meanwhile
    added = updated = 0
    changed = []

    def write():
        with db.connect() as conn:
            conn.executemany(UPSERT, changed)
        changed.clear()

    for i, (g, c) in enumerate(remote):
        progress(phase="Matching cards", done=i, total=len(remote))
        prev = existing.pop(str(c["id"]), None)
        values = await cardhub_values(url, g, c, prev)
        if not prev or tuple(prev[k] for k in STORED) != values[:1] + values[2:]:
            changed.append(values)
        if len(changed) >= 50:   # a long first sync keeps what it has matched so far
            write()
        if prev:
            updated += 1
        else:
            added += 1
        await asyncio.sleep(0)   # requests are answered between rows

    # Anything left in `existing` was sold, archived or deleted in card-hub
    with db.connect() as conn:
        conn.executemany(UPSERT, changed)
        conn.execute("UPDATE collection SET synced_at = datetime('now') WHERE source = 'cardhub'")
        conn.executemany("DELETE FROM collection WHERE source = 'cardhub' AND source_id = ?", [(s,) for s in existing])
    games.clear_photos()
    return {"added": added, "updated": updated, "removed": len(existing), "skipped": skipped,
            "unresolved": unresolved_count()}


# A card-hub row's columns as cardhub_values gives them (source_id second), and how they are written
STORED = ("game", "source_game", "card_id", "name", "set_name", "card_number", "quantity", "status", "image",
          "added_at")
KEEP_MATCH = """collection.manual_match AND collection.game = excluded.game
                AND collection.name IS excluded.name AND collection.set_name IS excluded.set_name
                AND collection.card_number IS excluded.card_number"""
UPSERT = f"""INSERT INTO collection (game, source, source_id, source_game, card_id, name, set_name, card_number, quantity,
              status, image, added_at, synced_at)
            VALUES (?, 'cardhub', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
            ON CONFLICT(source, source_id) DO UPDATE SET game = excluded.game, source_game = excluded.source_game,
              card_id = CASE WHEN {KEEP_MATCH} THEN collection.card_id ELSE excluded.card_id END,
              manual_match = CASE WHEN {KEEP_MATCH} THEN 1 ELSE 0 END,
              name = excluded.name, set_name = excluded.set_name,
              card_number = excluded.card_number, quantity = excluded.quantity, status = excluded.status,
              image = excluded.image, added_at = excluded.added_at, synced_at = excluded.synced_at"""


async def store_cardhub_row(url, g, c, prev):
    """Write one card-hub card row (as GET /api/v1/cards gives it) into the collection. g: the plugin that claims its
    game, or None (kept unmatched); prev: this row as stored before, or None."""
    values = await cardhub_values(url, g, c, prev)
    with db.connect() as conn:
        conn.execute(UPSERT, values)


async def cardhub_values(url, g, c, prev):
    """The collection row for a card-hub card, as UPSERT takes it (matching it to a card id if it must)."""
    name, set_name, number = c.get("player_or_character"), c.get("set_name") or c.get("team_or_set"), c.get("card_number")
    image = c.get("image")   # card-hub's photo of the card: a path on card-hub (since v1.0.8), or None
    if image and image.startswith("/"):
        image = url + image
    key = g.key if g else ""
    same_card = prev and (prev["game"], prev["name"], prev["set_name"], prev["card_number"]) == (key, name, set_name, number)
    exact = g and g.cardhub_id_field and c.get(g.cardhub_id_field)   # the exact card card-hub recorded (since v1.0.8-rc5)
    if not g:
        card_id = None
    elif same_card and prev.get("manual_match"):
        card_id = prev["card_id"]
    elif exact:
        card_id = exact
    elif same_card and prev["card_id"]:
        card_id = prev["card_id"]
    else:
        card_id = await g.resolve(name, set_name, number)
    return (key, str(c["id"]), c.get("sport_or_game"), card_id, name, set_name, number, c.get("quantity") or 1,
            c.get("status", "owned"), image, c.get("created_at"))


class CardhubDown(Exception):
    """card-hub didn't answer (or answered 5xx): the change waits in the outbox."""


async def adjust_cardhub(game, card_id, delta):
    """Add (delta 1) or remove (-1) one owned copy of a card in card-hub, then store the row it changed here. With
    card-hub down it waits in the outbox, sent before the next sync. -> card-hub's action ('added', 'removed',
    'archived', ...) or 'queued'."""
    url, token = cardhub_config()
    if not url or not token:
        raise ValueError("Set the card-hub URL and API token first (card-hub: Settings -> Personal API Token)")
    if not game.cardhub_game:
        raise ValueError(f"{game.label} cards aren't kept in card-hub")
    with db.connect() as conn:
        waiting = conn.execute("SELECT 1 FROM outbox LIMIT 1").fetchone()
    if not waiting:
        try:
            return await send_adjust(url, token, game, card_id, delta)
        except CardhubDown:
            pass
    try:
        name = (await game.external_row(card_id))[0]
    except Exception:   # the game's card data may be out of reach too
        name = card_id
    with db.connect() as conn:   # behind earlier waiting changes too, so they reach card-hub in order
        conn.execute("INSERT INTO outbox (game, card_id, name, delta) VALUES (?, ?, ?, ?)", (game.key, card_id, name, delta))
    return "queued"


async def flush_outbox():
    """Send the waiting changes in order. A refused one keeps card-hub's reason and the rest go on; card-hub down
    stops the run. -> {sent, waiting}."""
    url, token = cardhub_config()
    with db.connect() as conn:
        waiting = [dict(r) for r in conn.execute("SELECT * FROM outbox WHERE error IS NULL ORDER BY id")]
    sent = 0
    for w in waiting:
        g = games.get(w["game"])
        try:
            if not g:
                raise PermissionError(f"No game plugin for {w['game']}")
            await send_adjust(url, token, g, w["card_id"], w["delta"])
        except CardhubDown:
            break
        except (ValueError, PermissionError) as e:
            with db.connect() as conn:
                conn.execute("UPDATE outbox SET error = ? WHERE id = ?", (str(e), w["id"]))
            continue
        with db.connect() as conn:
            conn.execute("DELETE FROM outbox WHERE id = ?", (w["id"],))
        sent += 1
    return {"sent": sent, "waiting": len(outbox())}


def outbox():
    with db.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM outbox ORDER BY id")]


async def send_adjust(url, token, game, card_id, delta):
    with db.connect() as conn:   # a row synced from card-hub for this card: its own strings, so card-hub finds that row
        mine = conn.execute("""SELECT name, set_name, card_number FROM collection WHERE source = 'cardhub' AND game = ?
            AND card_id = ? ORDER BY status = 'wanted', quantity DESC LIMIT 1""", (game.key, card_id)).fetchone()
    name, set_name, number = tuple(mine) if mine else await game.external_row(card_id)
    body = {"delta": delta, "name": name, "set_name": set_name, "card_number": number, "sport_or_game": game.cardhub_game}
    if game.cardhub_id_field:
        body[game.cardhub_id_field] = card_id
    try:
        async with httpx.AsyncClient(timeout=15) as http:
            res = await http.post(f"{url}/api/v1/cards/adjust", json=body, headers={"Authorization": f"Bearer {token}"})
    except httpx.TransportError as e:
        raise CardhubDown(str(e))
    if res.status_code >= 500:
        raise CardhubDown(f"card-hub said {res.status_code}")
    if res.status_code == 404:
        raise ValueError("This card-hub can't change cards yet (needs v1.0.8-rc5)")
    if res.status_code in (400, 401, 403, 409):
        raise PermissionError(res.json().get("error") or f"card-hub said {res.status_code}")
    res.raise_for_status()
    done = res.json()
    c = done["card"]
    with db.connect() as conn:
        prev = conn.execute("SELECT * FROM collection WHERE source = 'cardhub' AND source_id = ?", (str(c["id"]),)).fetchone()
        if c.get("status") not in KEEP_STATUSES:   # the last copy went: card-hub archives the row
            conn.execute("DELETE FROM collection WHERE source = 'cardhub' AND source_id = ?", (str(c["id"]),))
    if c.get("status") in KEEP_STATUSES:
        await store_cardhub_row(url, game, c, dict(prev) if prev else None)
    return done["action"]


def set_mapping(row_id, card_id):
    """Manually match a collection row that automatic matching couldn't place."""
    with db.connect() as conn:
        conn.execute("UPDATE collection SET card_id = ?, manual_match = 1 WHERE id = ?", (card_id, row_id))
    games.clear_photos()


def unresolved_count():
    with db.connect() as conn:
        return conn.execute(f"SELECT COUNT(*) FROM collection WHERE card_id IS NULL AND game != '' AND {OWNED}").fetchone()[0]


def unclaimed_games():
    """Source games in the collection that no installed plugin handles: [{name, cards}]."""
    with db.connect() as conn:
        return [dict(r) for r in conn.execute(
            """SELECT COALESCE(NULLIF(source_game, ''), '(no game set)') AS name, SUM(quantity) AS cards
               FROM collection WHERE game = '' AND {OWNED} GROUP BY 1 ORDER BY 1""".format(OWNED=OWNED))]


def owned_counts(game_key):
    """{card id: total quantity owned}"""
    with db.connect() as conn:
        rows = conn.execute(
            f"SELECT card_id, SUM(quantity) AS qty FROM collection WHERE game = ? AND card_id IS NOT NULL AND {OWNED} GROUP BY card_id",
            (game_key,),
        ).fetchall()
        waiting = conn.execute("SELECT card_id, SUM(delta) AS d FROM outbox WHERE game = ? AND error IS NULL GROUP BY card_id",
                               (game_key,)).fetchall()
    counts = {r["card_id"]: r["qty"] for r in rows}
    for w in waiting:   # changes still on their way to card-hub count already
        counts[w["card_id"]] = max(counts.get(w["card_id"], 0) + w["d"], 0)
    return {k: v for k, v in counts.items() if v}


def rows():
    with db.connect() as conn:
        return [dict(r) for r in conn.execute(
            f"SELECT * FROM collection WHERE {OWNED} ORDER BY game = '', game, card_id IS NOT NULL, name")]


PUBLISHED_FROM = "the deck tester"   # card-hub shows the copy read-only: "Read-only: edit it in the deck tester"


async def push_deck(game, deck_id):
    """Publish a deck: write it to card-hub as a read-only copy (making the card-hub deck if it has none yet). Cards
    covered by synced card-hub rows go as those rows; the rest go as wanted cards, which card-hub keeps with the deck
    but off the Want List (want_missing puts them on it)."""
    url, token = cardhub_config()
    if not url or not token:
        raise ValueError("Set the card-hub URL and API token first (card-hub: Settings -> Personal API Token)")
    with db.connect() as conn:
        d = dict(conn.execute("SELECT * FROM decks WHERE id = ?", (deck_id,)).fetchone())
        deck_cards = versions.entries(conn, deck_id)
        rows = conn.execute(f"SELECT source_id, card_id, quantity FROM collection WHERE source = 'cardhub' AND game = ? "
                            f"AND card_id IS NOT NULL AND {OWNED} ORDER BY quantity DESC", (game.key,)).fetchall()
    held = {}
    for r in rows:
        held.setdefault(r["card_id"], []).append(r)
    cards, wanted = [], []
    for cid, qty in deck_cards:
        for r in held.get(cid, []):
            if qty <= 0:
                break
            take = min(qty, r["quantity"])
            cards.append({"card_id": int(r["source_id"]), "quantity": take})
            qty -= take
        if qty > 0:
            name, set_name, number = await game.external_row(cid)
            wanted.append({"name": name, "set_name": set_name, "card_number": number,
                           "sport_or_game": game.cardhub_game, "quantity": qty})
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(timeout=30) as http:
        remote_id = d["source_id"] if d["source"] == "cardhub" else None
        if remote_id is None:
            res = await http.post(f"{url}/api/v1/decks", headers=headers, json={
                "name": d["name"], "notes": d["notes"], "sport_or_game": game.cardhub_game, "published_from": PUBLISHED_FROM})
            _raise_for(res)
            remote_id = str(res.json()["id"])
        body = {"name": d["name"], "notes": d["notes"], "cards": cards, "wanted": wanted, "published_from": PUBLISHED_FROM}
        res = await http.put(f"{url}/api/v1/decks/{remote_id}", headers=headers, json=body)
        if res.status_code == 404 and d["source"] == "cardhub":   # deleted in card-hub: publish a new copy
            with db.connect() as conn:
                conn.execute("UPDATE decks SET source = NULL, source_id = NULL WHERE id = ?", (deck_id,))
            return await push_deck(game, deck_id)
        _raise_for(res)
        out = res.json()
    with db.connect() as conn:
        conn.execute("UPDATE decks SET source = 'cardhub', source_id = ?, source_updated_at = ?, import_note = NULL, "
                     "publish_note = NULL WHERE id = ?", (remote_id, out.get("updated_at"), deck_id))
    return {"cardhub_deck_id": remote_id, "owned_cards": sum(c["quantity"] for c in cards),
            "wanted_cards": sum(w["quantity"] for w in wanted), "wanted_added": out.get("wanted_added", 0)}


async def want_missing(game, deck_id):
    """Publish the deck, then put the cards it uses that you don't own on your card-hub Want List (noted with the
    deck's name). -> push_deck's result plus moved: how many card-hub rows went on the Want List."""
    out = await push_deck(game, deck_id)
    url, token = cardhub_config()
    async with httpx.AsyncClient(timeout=30) as http:
        res = await http.post(f"{url}/api/v1/decks/{out['cardhub_deck_id']}/want-missing",
                              headers={"Authorization": f"Bearer {token}"})
    _raise_for(res)
    return {**out, "moved": res.json().get("moved", 0)}


async def republish(game, deck_id):
    """After an edit: publish the deck again if it's published. A failure is kept in publish_note for the deck page,
    not raised (the edit itself was saved)."""
    with db.connect() as conn:
        row = conn.execute("SELECT publish FROM decks WHERE id = ?", (deck_id,)).fetchone()
    if not row or not row["publish"]:
        return
    try:
        await push_deck(game, deck_id)
    except (PermissionError, LookupError, ValueError, httpx.HTTPError) as e:
        with db.connect() as conn:
            conn.execute("UPDATE decks SET publish_note = ? WHERE id = ?", (f"Not published to card-hub: {e}", deck_id))


def _raise_for(res):
    if res.status_code == 401:
        raise PermissionError("card-hub rejected the API token")
    if res.status_code == 403:
        raise PermissionError(_error(res) or "This card-hub API token can't edit decks")
    if res.status_code == 404:
        raise LookupError("card-hub has no deck write API yet (update card-hub), or the deck was deleted there")
    if res.status_code >= 400:
        raise ValueError(f"card-hub said: {_error(res) or res.status_code}")


def _error(res):
    try:
        return res.json().get("error")
    except ValueError:
        return None
