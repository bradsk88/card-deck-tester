let view = document.getElementById('view');

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

async function api(path, opts = {}) {
  const res = await fetch(path, {
    ...opts,
    headers: { 'Content-Type': 'application/json', ...(opts.headers || {}) },
    body: opts.body && typeof opts.body !== 'string' ? JSON.stringify(opts.body) : opts.body,
  });
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).detail || msg; } catch {}
    throw new Error(msg);
  }
  const type = res.headers.get('content-type') || '';
  return type.includes('json') ? res.json() : res.text();
}

let GAMES = [];
const gameOf = (key) => GAMES.find((g) => g.key === key) || { key, label: key, sections: [] };

function toast(msg) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { t.hidden = true; }, 4000);
}

function cardTile(c, action) {
  const img = c.image ? `<img loading="lazy" src="${esc(c.image)}" alt="${esc(c.name)}">` : `<div class="noimg">${esc(c.name)}</div>`;
  return `<div class="card" data-id="${esc(c.id)}">
    ${img}${c.owned ? `<span class="owned" title="Owned">${c.owned}</span>` : ''}
    <div>${esc(c.name)}</div><div class="muted">${esc(c.id)}</div>
    ${action ? `<button class="small" data-action="${action}" data-id="${esc(c.id)}">${action === 'add' ? '+ Add' : 'Pick'}</button>` : ''}
  </div>`;
}

async function showCard(game, id) {
  const c = await api(`/api/games/${encodeURIComponent(game)}/cards/${encodeURIComponent(id)}`);
  const dlg = document.createElement('dialog');
  dlg.innerHTML = `${c.image_large || c.image ? `<img src="${esc(c.image_large || c.image)}">` : ''}
    <h2>${esc(c.name)}</h2><p class="muted">${esc(c.subtitle)} · owned ${c.owned}</p>
    ${(c.details || []).map(([h, t]) => `<p>${h ? `<b>${esc(h)}</b><br>` : ''}${esc(t)}</p>`).join('')}
    <form method="dialog" style="clear:both"><button>Close</button></form>`;
  document.body.appendChild(dlg);
  dlg.addEventListener('close', () => dlg.remove());
  dlg.showModal();
}

// --- Decks list ----------------------------------------------------------------------

async function renderDecks() {
  const decks = await api('/api/decks');
  view.innerHTML = `
    ${GAMES.length ? '' : '<p class="unresolved">No game plugins are installed. See the README for how to add one.</p>'}
    ${syncBar()}
    <div class="row"><input id="newName" placeholder="New deck name">
      <select id="newGame" ${GAMES.length > 1 ? '' : 'hidden'}>${GAMES.map((g) => `<option value="${esc(g.key)}">${esc(g.label)}</option>`).join('')}</select>
      <button class="primary" id="create" ${GAMES.length ? '' : 'disabled'}>Create deck</button></div>
    <div class="deck-list">${decks.map((d) => `
      <div class="panel" data-id="${d.id}"><b>${esc(d.name)}</b><div class="muted">${esc(gameOf(d.game).label)} · ${d.card_count} cards${d.source === 'cardhub' ? ' · from card-hub' : ''}</div></div>`).join('')
    || '<p class="muted">No decks yet.</p>'}</div>`;
  await wireSync(renderDecks);
  view.querySelector('#create').onclick = async () => {
    const name = view.querySelector('#newName').value.trim() || 'Untitled deck';
    const { id } = await api('/api/decks', { method: 'POST', body: { name, game: view.querySelector('#newGame').value } });
    location.hash = `#/deck/${id}`;
  };
  view.querySelectorAll('.deck-list .panel').forEach((p) => { p.onclick = () => { location.hash = `#/deck/${p.dataset.id}`; }; });
}

// --- Deck editor ---------------------------------------------------------------------

async function renderDeck(id) {
  view.innerHTML = `
    <div class="editor">
      <section>
        <div class="row">
          <input id="q" placeholder="Search cards by name" size="32">
          <label><input type="checkbox" id="ownedOnly" checked> Owned only</label>
          <button id="go">Search</button>
        </div>
        <div class="results" id="results"><p class="muted">Search for cards to add.</p></div>
      </section>
      <aside class="panel">
        <div class="row">
          <input id="deckName" style="flex:1">
        </div>
        <p id="importNote" class="import-note" hidden></p>
        <div id="deckCards"></div>
        <h3>Checks <span id="status" class="status"></span></h3>
        <ul class="issues" id="issues"></ul>
        <div id="suggestions"></div>
        <div class="row" style="margin-top:12px">
          <a href="/api/decks/${id}/export" target="_blank"><button>Export list</button></a>
          <button id="delete">Delete deck</button>
        </div>
      </aside>
    </div>`;

  let deck;
  const qtyOf = (cid) => (deck.cards.find((c) => c.id === cid) || {}).quantity || 0;

  async function setQty(cid, quantity) {
    try {
      await api(`/api/decks/${id}/cards`, { method: 'PUT', body: { card_id: cid, quantity } });
      await refresh();
    } catch (e) { toast(e.message); }
  }

  async function refresh() {
    deck = await api(`/api/decks/${id}`);
    view.querySelector('#deckName').value = deck.name;
    const note = view.querySelector('#importNote');
    const lines = [];
    if (deck.source === 'cardhub') lines.push('Imported from card-hub: the next sync replaces this deck with the card-hub version, so changes made here are lost.');
    if (deck.import_note) lines.push(deck.import_note);
    note.hidden = !lines.length;
    note.innerHTML = lines.map(esc).join('<br>');
    const sections = [...gameOf(deck.game).sections, { key: 'other', label: 'Other' }];
    const known = new Set(sections.map((s) => s.key));
    const sectionOf = (c) => (known.has(c.section) ? c.section : 'other');
    const total = deck.cards.reduce((n, c) => n + c.quantity, 0);
    view.querySelector('#deckCards').innerHTML = `<p><b>${total}</b> cards · ${esc(gameOf(deck.game).label)}</p>` + sections.map(({ key, label }) => {
      const rows = deck.cards.filter((c) => sectionOf(c) === key).sort((a, b) => a.name.localeCompare(b.name));
      if (!rows.length) return '';
      return `<div class="deck-section"><h3>${label} (${rows.reduce((n, c) => n + c.quantity, 0)})</h3>${rows.map((c) => `
        <div class="deck-line">
          ${c.image ? `<img src="${esc(c.image)}">` : ''}
          <span class="qty">${c.quantity}</span>
          <span class="name" data-show="${esc(c.id)}">${esc(c.name)} <span class="muted">${esc(c.id)}</span>
            ${c.owned < c.quantity ? `<span class="short">own ${c.owned}</span>` : ''}</span>
          <button class="small" data-dec="${esc(c.id)}">−</button><button class="small" data-inc="${esc(c.id)}">+</button>
        </div>`).join('')}</div>`;
    }).join('');
    await revalidate();
  }

  async function revalidate() {
    const v = await api(`/api/decks/${id}/validate`);
    const status = view.querySelector('#status');
    status.textContent = v.ok ? '✓ legal' : '✗ not legal yet';
    status.className = `status ${v.ok ? 'ok' : 'bad'}`;
    view.querySelector('#issues').innerHTML = v.issues.map((i) => `<li class="${i.level}">${esc(i.message)}</li>`).join('')
      || '<li class="info">No problems found.</li>';
    view.querySelector('#suggestions').innerHTML = v.suggestions.length ? `<h3>From your collection</h3>${v.suggestions.map((s) => `
      <div class="deck-line"><span class="name" data-show="${esc(s.card_id)}">${esc(s.name)} <span class="muted">${esc(s.reason)} · own ${s.owned}</span></span>
      <button class="small" data-inc="${esc(s.card_id)}">+</button></div>`).join('')}` : '';
  }

  async function search() {
    const q = view.querySelector('#q').value.trim();
    const ownedOnly = view.querySelector('#ownedOnly').checked;
    if (!q && !ownedOnly) return;
    const results = view.querySelector('#results');
    results.innerHTML = '<p class="muted">Searching…</p>';
    try {
      const rows = await api(`/api/games/${encodeURIComponent(deck.game)}/search?q=${encodeURIComponent(q)}&owned_only=${ownedOnly}`);
      results.innerHTML = rows.map((c) => cardTile(c, 'add')).join('') || '<p class="muted">No matches.</p>';
    } catch (e) { results.innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
  }

  view.addEventListener('click', (e) => {
    const t = e.target.closest('[data-action],[data-inc],[data-dec],[data-show],.card img');
    if (!t) return;
    if (t.dataset.action === 'add' || t.dataset.inc) { const cid = t.dataset.id || t.dataset.inc; setQty(cid, qtyOf(cid) + 1); }
    else if (t.dataset.dec) setQty(t.dataset.dec, qtyOf(t.dataset.dec) - 1);
    else if (t.dataset.show) showCard(deck.game, t.dataset.show);
    else if (t.matches('.card img')) showCard(deck.game, t.closest('.card').dataset.id);
  });
  view.querySelector('#go').onclick = search;
  view.querySelector('#q').onkeydown = (e) => { if (e.key === 'Enter') search(); };
  const saveMeta = async () => {
    await api(`/api/decks/${id}`, { method: 'PUT', body: { name: view.querySelector('#deckName').value, notes: deck.notes } });
    await revalidate();
  };
  view.querySelector('#deckName').onchange = saveMeta;
  view.querySelector('#delete').onclick = async () => {
    if (!confirm(`Delete "${deck.name}"?`)) return;
    await api(`/api/decks/${id}`, { method: 'DELETE' });
    location.hash = '#/decks';
  };
  await refresh();
}

// --- Collection ----------------------------------------------------------------------

async function renderCollection() {
  view.innerHTML = '<p class="muted">Loading collection…</p>';
  const rows = await api('/api/collection');
  const unresolved = rows.filter((r) => !r.card_id && r.game);
  view.innerHTML = `
    ${syncBar()}
    <div class="row">
      <span class="muted">${rows.length} rows · ${rows.reduce((n, r) => n + r.quantity, 0)} cards${unresolved.length ? ` · <span class="unresolved">${unresolved.length} unmatched</span>` : ''}</span>
    </div>
    ${unresolved.length ? `<p class="muted">Unmatched rows couldn't be matched automatically from their name/set/number. Pick the right card for each.</p>` : ''}
    <table><thead><tr><th>Game</th><th>Qty</th><th>Name</th><th>Set</th><th>#</th><th>Matched card</th><th>Source</th></tr></thead><tbody>
    ${rows.map((r) => `<tr>
      <td>${gameBadge(r)}</td><td>${r.quantity}</td><td>${esc(r.name)}</td><td>${esc(r.set_name)}</td><td>${esc(r.card_number)}</td>
      <td>${!r.game ? '<span class="muted">no plugin</span>' : `${r.card ? `<a href="#" data-show="${esc(r.card_id)}" data-game="${esc(r.game)}">${esc(r.card_id)}</a>` : `<span class="unresolved">unmatched</span>`}
        <button class="small" data-map="${r.id}" data-name="${esc(r.name)}" data-game="${esc(r.game)}">${r.card ? 'Change' : 'Match'}</button>`}</td>
      <td class="muted">${esc(r.source)}</td></tr>`).join('')}
    </tbody></table>`;
  await wireSync(renderCollection);
  view.querySelectorAll('[data-show]').forEach((a) => { a.onclick = (e) => { e.preventDefault(); showCard(a.dataset.game, a.dataset.show); }; });
  view.querySelectorAll('[data-map]').forEach((b) => { b.onclick = () => pickMapping(b.dataset.map, b.dataset.name, b.dataset.game); });
}

// The card-hub sync bar (cards and decks in one sync), shown on the Decks and Collection pages.
const syncBar = () => `<div class="row sync-bar"><button class="primary" id="sync">Sync cards and decks from card-hub</button>
  <span id="syncStatus"></span></div>`;

async function wireSync(onDone) {
  showSync.onDone = onDone;   // re-render the current page when a sync finishes
  view.querySelector('#sync').onclick = async () => { showSync(await api('/api/collection/sync', { method: 'POST' })); };
  showSync(await api('/api/collection/sync'));
}

// Shows sync progress, or the last sync's result, and polls while a sync runs.
function showSync(st) {
  const btn = view.querySelector('#sync'), el = view.querySelector('#syncStatus');
  if (!btn || !el) return;              // left the collection page
  btn.disabled = st.running;
  btn.textContent = st.running ? 'Syncing…' : 'Sync cards and decks from card-hub';
  clearTimeout(showSync.timer);
  if (st.running) {
    el.className = 'sync-status';
    el.textContent = st.total ? `${st.phase}: ${st.done} / ${st.total}` : `${st.phase}…`;
    showSync.wasRunning = true;
    showSync.timer = setTimeout(async () => showSync(await api('/api/collection/sync')), 1000);
    return;
  }
  const r = st.last;
  if (!r) { el.textContent = ''; return; }
  const when = new Date(r.at).toLocaleString();
  el.className = `sync-status ${r.ok ? 'ok' : 'bad'}`;
  el.textContent = r.ok
    ? `Last sync ${when}: ${r.added} added, ${r.updated} updated, ${r.removed} removed, ${r.unresolved} unmatched, ${r.skipped} with no plugin for their game. `
      + (r.decks_note || `Decks: ${r.decks_added} imported, ${r.decks_updated} updated${r.decks_detached ? `, ${r.decks_detached} no longer in card-hub (kept as local decks)` : ''}${r.decks_skipped ? `, ${r.decks_skipped} skipped (game not recognised and no matched cards to tell from: ${(r.decks_skipped_names || []).join(', ')})` : ''}.`)
    : `Last sync ${when} failed: ${r.error}`;
  if (showSync.wasRunning) { showSync.wasRunning = false; showSync.onDone?.(); }
}

// ✓ + game name for rows a plugin handles, ✗ + the source's game name for rows none does.
// Either links to that game's row on Settings → Games.
function gameBadge(r) {
  if (r.game) {
    return `<a class="game-badge ok" href="#/settings/game/${encodeURIComponent(r.game)}" title="Handled by an installed plugin">✓ ${esc(gameOf(r.game).label)}</a>`;
  }
  const name = r.source_game || 'no game set';
  return `<a class="game-badge bad" href="#/settings/game/" title="No installed plugin handles this game">✗ ${esc(name)}</a>`;
}

async function pickMapping(rowId, name, game) {
  const dlg = document.createElement('dialog');
  dlg.innerHTML = `<div class="row"><input id="mq" value="${esc(name)}" size="30"><button id="mgo">Search</button></div>
    <div class="results" id="mres"></div><form method="dialog"><button>Cancel</button></form>`;
  document.body.appendChild(dlg);
  dlg.addEventListener('close', () => dlg.remove());
  const run = async () => {
    const rows = await api(`/api/games/${encodeURIComponent(game)}/search?q=${encodeURIComponent(dlg.querySelector('#mq').value)}`);
    dlg.querySelector('#mres').innerHTML = rows.map((c) => cardTile(c, 'pick')).join('') || '<p class="muted">No matches.</p>';
  };
  dlg.querySelector('#mgo').onclick = run;
  dlg.querySelector('#mres').onclick = async (e) => {
    const b = e.target.closest('[data-action="pick"]');
    if (!b) return;
    await api(`/api/collection/${rowId}/mapping`, { method: 'PUT', body: { card_id: b.dataset.id } });
    dlg.close();
    renderCollection();
  };
  dlg.showModal();
  run();
}

// --- Settings ------------------------------------------------------------------------

async function renderSettings(focusGame) {
  const [s, { plugins, unclaimed }] = await Promise.all([api('/api/settings'), api('/api/plugins')]);
  view.innerHTML = `<div class="panel" style="max-width:560px;margin-bottom:12px">
    <h2>Games</h2>
    ${plugins.length ? `<table><thead><tr><th>Game</th><th>Plugin</th><th>card-hub game</th></tr></thead><tbody>
      ${plugins.map((p) => `<tr id="plugin-${esc(p.game || p.entry_point)}" class="${focusGame && focusGame === p.game ? 'focus' : ''}">
        <td>${p.error ? `<span class="bad-text">Failed to load</span><br><span class="muted">${esc(p.error)}</span>` : esc(p.label)}</td>
        <td>${p.homepage ? `<a href="${esc(p.homepage)}" target="_blank" rel="noopener">${esc(p.package || p.entry_point)}</a>` : esc(p.package || p.entry_point)}${p.version ? ` <span class="muted">${esc(p.version)}</span>` : ''}</td>
        <td>${p.cardhub_game ? esc(p.cardhub_game) : '<span class="muted">—</span>'}</td></tr>`).join('')}
      </tbody></table>
      <p class="muted">Each plugin takes the card-hub cards and decks for its card-hub game.</p>`
    : '<p class="unresolved">No game plugins are installed. See the README for how to add one.</p>'}
    ${unclaimed.length ? `<div id="unclaimed" class="${focusGame === '' ? 'focus' : ''}"><h3>card-hub games with no plugin</h3>
      <p>${unclaimed.map((u) => `${esc(u.name)} <span class="muted">(${u.cards} cards)</span>`).join(' · ')}</p>
      <p class="muted">These cards are listed in your collection but can't be used in decks until a plugin for their game is installed.</p></div>` : ''}
  </div>
  <div class="panel" style="max-width:560px">
    <h2>card-hub connection</h2>
    <p class="muted">In card-hub, open Settings → Personal API Token and create a token. The URL is how this container reaches card-hub (e.g. <code>http://card-hub:8080</code> on a shared Docker network).</p>
    <p><label>card-hub URL<br><input id="url" size="40" value="${esc(s.cardhub_url)}"></label></p>
    <p><label>API token<br><input id="token" size="40" type="password" placeholder="${s.cardhub_token_set ? 'Saved (hidden). Paste a new one to replace it.' : 'Not set'}"></label></p>
    <div class="row"><button class="primary" id="save">Save</button><button id="test">Test connection</button></div>
    <p id="conn" class="sync-status">${s.cardhub_url && s.cardhub_token_set ? 'Checking connection…' : 'Not connected: set the URL and token.'}</p>
  </div>`;
  const test = async () => {
    const el = view.querySelector('#conn');
    el.className = 'sync-status';
    el.textContent = 'Checking connection…';
    const r = await api('/api/settings/test', { method: 'POST' });
    el.className = `sync-status ${r.ok ? 'ok' : 'bad'}`;
    el.textContent = r.ok ? `✓ ${r.message}` : `✗ ${r.message}`;
  };
  view.querySelector('#test').onclick = test;
  view.querySelector('#save').onclick = async () => {
    await api('/api/settings', { method: 'PUT', body: { cardhub_url: view.querySelector('#url').value, cardhub_token: view.querySelector('#token').value || null } });
    await renderSettings();   // re-renders, then tests the saved settings
  };
  if (s.cardhub_url && s.cardhub_token_set) test();
  view.querySelector('.focus')?.scrollIntoView({ block: 'center' });
}

// --- Router --------------------------------------------------------------------------

async function route() {
  const hash = location.hash || '#/decks';
  document.querySelectorAll('nav a').forEach((a) => a.classList.toggle('active', hash.startsWith(a.getAttribute('href'))));
  document.querySelectorAll('dialog').forEach((d) => d.close());
  const fresh = view.cloneNode(false);   // drop listeners from the previous page
  view.replaceWith(fresh);
  view = fresh;
  try {
    const m = hash.match(/^#\/deck\/(\d+)/);
    if (m) await renderDeck(m[1]);
    else if (hash.startsWith('#/collection')) await renderCollection();
    else if (hash.startsWith('#/settings')) {
      const g = hash.match(/^#\/settings\/game\/(.*)$/);
      await renderSettings(g ? decodeURIComponent(g[1]) : undefined);
    }
    else await renderDecks();
  } catch (e) {
    fresh.innerHTML = `<p class="unresolved">${esc(e.message)}</p>`;
  }
}

window.addEventListener('hashchange', route);
api('/api/games').then((g) => { GAMES = g; }).catch(() => {}).finally(route);
