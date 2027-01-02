let view = document.getElementById('view');
// Each page draws into the element it started with (route() makes a new one per page), so a page still loading when
// another opens can't draw over it: it was the decks list drawing over a deck opened right after it
const pageView = () => view;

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
    throw Object.assign(new Error(msg), { status: res.status });
  }
  const type = res.headers.get('content-type') || '';
  return type.includes('json') ? res.json() : res.text();
}

let GAMES = [];
const gameOf = (key) => GAMES.find((g) => g.key === key) || { key, label: key, sections: [], unpaid_label: "can't pay", variant_word: 'version', measure: 'points' };
const upFirst = (t) => t.charAt(0).toUpperCase() + t.slice(1);
// Modules (see main.MODULES) add a "chin" of their actions to the bottom of every card dialog:
// {key, brand, actions: [{id, label, title, when(game, card, ctx) -> show it?, run(game, card, ctx)}]}; `ctx`: where the
// dialog was opened from, when that matters (a deck being edited: {deckId}), else undefined
const CARD_CHINS = [];
const DECK_GRID_ACTIONS = [];
function chins(game, card, ctx) {
  return CARD_CHINS.map((m) => {
    const acts = m.actions.filter((a) => !a.when || a.when(gameOf(game), card, ctx));
    return acts.length ? `<div class="card-chin chin-${esc(m.key)}"><span class="chin-brand">${m.brand}</span>
      <span class="chin-actions">${acts.map((a) => `<button type="button" data-chin-action="${esc(m.key)}:${esc(a.id)}"${a.title ? ` data-chin-tip="${esc(a.title)}"` : ''}>${esc(a.label)}</button>`).join('')}</span></div>` : '';
  }).join('');
}
function runChin(ref, game, card, ctx) {
  const [key, id] = ref.split(':');
  const act = CARD_CHINS.find((m) => m.key === key)?.actions.find((a) => a.id === id);
  if (act) Promise.resolve().then(() => act.run(game, card, ctx)).catch((err) => toast(err.message));
}
// Analyze's chart has one name everywhere, from the game's measure ("Damage by turn"), and one line saying what it is
const byTurn = (g) => `${upFirst(g.measure || 'points')} by turn`;
const aboutByTurn = (g) => g.solo
  ? `Average ${g.measure} per turn when your deck plays 100 games alone, going first, by the Battle rules, against an opponent that does nothing.`
  : `Average ${g.measure || 'points'} per turn over 100 random opening hands.`;
// A saved run's unit: solo games, or (older runs) opening hands each estimated on its own
const runsOf = (a) => `${a.n} ${a.method === 'solo' ? (a.n === 1 ? 'game' : 'games') : (a.n === 1 ? 'hand' : 'hands')}${a.method === 'solo' ? '' : ' (old method)'}`;

function toast(msg) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { t.hidden = true; }, 4000);
}

// A check's uses (shared copies) in other decks, one per line: "4 in “Deck”" (`link(deck)` wraps the name, e.g. in a link).
// This deck's own use is left out: the deck page already shows it.
// A message naming a card (`about`, e.g. "Fits with X") with that name as a link that opens the card's popup
function aboutLink(i) {
  const at = i.about ? i.message.lastIndexOf(i.about.name) : -1;
  if (at < 0) return esc(i.message);
  return `${esc(i.message.slice(0, at))}<a href="#" data-show-card="${esc(i.about.card_id)}" title="Show ${esc(i.about.name)}">${esc(i.about.name)}</a>${esc(i.message.slice(at + i.about.name.length))}`;
}
const otherUses = (i) => (i.uses || []).filter((u) => u.deck);
const usesText = (i) => otherUses(i).map((u) => `${u.qty} in “${u.deck.name}”`);
const usesList = (i, link = (d) => `“${esc(d.name)}”`) => (i.uses?.length
  ? `<ul class="issue-uses">${otherUses(i).map((u) => `<li>${u.qty} in ${link(u.deck)}</li>`).join('')}</ul>` : '');

// The owned count on a card tile. With `c.in_use` ([{name, qty}] decks using it) it splits into
// available (green) / in use (amber), with the breakdown in its tooltip.
function ownedBadge(c) {
  if (!c.owned) return '';
  const used = (c.in_use || []).reduce((n, u) => n + u.qty, 0);
  if (!used) return `<span class="owned" title="Owned">${c.owned}</span>`;
  const avail = Math.max(c.owned - used, 0);
  const tip = `You own ${c.owned}: ${avail} available, ${used} in use (${c.in_use.map((u) => `${u.qty} in ${u.name}`).join(', ')})`;
  return `<span class="owned split${avail ? '' : ' none-left'}" title="${esc(tip)}"><span class="avail">${avail}</span><span class="used">${used}</span></span>`;
}

// A red corner ribbon on a card that one of its requirements can't be met for from what you own (e.g. Ange
// Floette without Prism Tower); its tooltip has the reasons
const cantUse = (c) => (c.collection_gaps?.length
  ? `<span class="deck-card-short rule-cant-use" title="${esc(c.collection_gaps.join('\n'))}">can't use</span>` : '');

function cardTile(c, action) {
  const img = c.image ? `<img loading="lazy" src="${esc(c.image)}" alt="${esc(c.name)}">` : `<div class="noimg">${esc(c.name)}</div>`;
  return `<div class="card" data-id="${esc(c.id)}">
    ${img}${ownedBadge(c)}${cantUse(c)}
    <div>${esc(c.name)}</div><div class="muted">${esc(c.id)}</div>
    ${action ? `<button class="small" data-action="${action}" data-id="${esc(c.id)}">${action === 'add' ? '+ Add' : 'Pick'}</button>` : ''}
  </div>`;
}

// Earlier versions of a deck, newest first, each with what changed after it; Restore puts one back
// (the current deck is saved in the history first, so a restore can be undone).
async function showHistory(deckId, onRestore) {
  const dlg = document.createElement('dialog');
  dlg.className = 'history-dialog';
  const when = (iso) => new Date(iso).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  const changes = (v) => v.changes.length
    ? v.changes.map((c) => `<span class="${c.change > 0 ? 'chg-add' : 'chg-del'}">${c.change > 0 ? '+' : '−'}${Math.abs(c.change)} ${esc(c.name)}</span>`).join(', ')
    : '<span class="muted">no card changes</span>';
  const brief = (a) => `T1 ${a.average[0]} → T${a.average.length} ${a.average.at(-1)}`;
  let hist = [], now = null;
  const render = () => {
    const any = hist.some((v) => v.analysis);
    dlg.innerHTML = `<h2>History</h2>
      ${hist.length ? `<p class="muted">A copy is saved before each change.${any ? ' Tick Compare to chart versions.' : ''}</p>
      <div class="history-compare" hidden></div>
      <ul class="history">${hist.map((v) => `<li><div>${v.analysis ? `<label class="history-pick" title="Show this version's Analyze run on the chart above"><input type="checkbox" data-compare="${v.id}"> Compare</label>` : ''}<b>${esc(when(v.created_at))}</b> · ${esc(v.label)} · ${v.card_count} cards${v.name ? ` · “${esc(v.name)}”` : ''}${v.analysis ? ` · <span class="history-brief" title="Average ${esc(v.analysis.measure)} per turn over ${runsOf(v.analysis)}">${brief(v.analysis)}</span>` : ''}</div>
        <div class="history-changes">Then: ${changes(v)}</div>
        <button class="small" data-restore="${v.id}">Restore this version</button>${v.analysis ? `
        <button class="small" data-analysis title="The Analyze run made on exactly these cards">Analysis</button>
        <div class="history-analysis" hidden><div class="muted">${esc(upFirst(v.analysis.measure))} by turn · ${runsOf(v.analysis)} · ${esc(when(v.analysis.created_at))}</div>
          <div class="hand-chart">${lineChart(v.analysis.average)}</div></div>` : ''}</li>`).join('')}</ul>`
      : '<p class="muted">No earlier versions yet. One is saved before each change to this deck.</p>'}
      <button type="button" class="dialog-x" title="Close" aria-label="Close">×</button>`;
  };
  [hist, now] = await Promise.all([api(`/api/decks/${deckId}/versions`), api(`/api/decks/${deckId}/analysis`)]);
  render();
  // The ticked versions' runs on one chart, with the deck's latest run first
  function drawCompare() {
    const picked = [...dlg.querySelectorAll('[data-compare]:checked')].map((b) => hist.find((v) => String(v.id) === b.dataset.compare));
    const box = dlg.querySelector('.history-compare');
    box.hidden = !picked.length;
    if (!picked.length) return;
    const series = [...(now && now.n ? [{ values: now.average, label: now.changed ? 'Latest run (deck changed since)' : 'Now' }] : []),
      ...picked.map((v) => ({ values: v.analysis.average, label: when(v.created_at) }))]
      .map((sr, i) => ({ ...sr, color: SERIES_COLORS[i % SERIES_COLORS.length] }));
    box.innerHTML = `<div class="muted">${esc(upFirst(picked[0].analysis.measure))} by turn</div>${compareChart(series)}`;
  }
  dlg.addEventListener('change', (e) => { if (e.target.matches('[data-compare]')) drawCompare(); });
  dlg.addEventListener('click', async (e) => {
    if (e.target.closest('.dialog-x')) return dlg.close();
    const a = e.target.closest('[data-analysis]');
    if (a) { const box = a.nextElementSibling; box.hidden = !box.hidden; a.classList.toggle('on', !box.hidden); return; }
    const b = e.target.closest('[data-restore]');
    if (!b) return;
    await api(`/api/decks/${deckId}/versions/${b.dataset.restore}/restore`, { method: 'POST' });
    toast('Restored. The deck as it was before is saved in History.');
    dlg.close();
    onRestore();
  });
  document.body.appendChild(dlg);
  dlg.addEventListener('close', () => dlg.remove());
  dlg.showModal();
}

// A click outside an open dialog (on its backdrop) closes it. The backdrop counts as the dialog
// itself, so only a click whose point lies outside the dialog's box closes it. A high-risk dialog
// (class "high-risk": closing it loses a run or the picks made in it) stays open; its × pulses instead.
document.addEventListener('click', (e) => {
  if (!e.target.closest('.row-menu, .deck-row-more')) document.querySelectorAll('.row-menu').forEach((m) => m.remove());
  const d = e.target;
  if (!(d instanceof HTMLDialogElement) || !d.open) return;
  const r = d.getBoundingClientRect();
  if (!(e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)) return;
  if (!d.classList.contains('high-risk')) return d.close();
  const x = d.querySelector('.dialog-x');
  if (x) { x.classList.remove('nudge'); void x.offsetWidth; x.classList.add('nudge'); }
});

// `opts.buildAround` adds a button that starts a new deck holding the shown card and opens it.
// `opts.onAdd(id)` (a deck's add search) adds Add, which adds a copy and stays open, and Add and close;
// it resolves to the deck's new count of the card, which `opts.inDeck(id)` also gives.
// `opts.list` ([{game, id}], with `id` among them) adds ‹ › buttons, and the ← → keys, that step
// through that list in the same dialog; `opts.at` is where in it to start (else the first match).
async function showCard(game, id, opts = {}) {
  const list = opts.list || [{ game, id }];
  let at = opts.at ?? Math.max(0, list.findIndex((e) => e.game === game && e.id === id)), seq = 0, c;
  let want = at;                       // the card asked for; ahead of `at` while one loads
  let acts = null;                     // the shown card's moves (opts.actions)
  const dlg = document.createElement('dialog');
  dlg.className = list.length > 1 ? 'card-dialog stepping' : 'card-dialog';
  // Card details by list index, fetched once; the cards 2 either side of the shown one are fetched
  // ahead, with their large images, so a step usually has nothing to wait for
  const loaded = new Map();
  const load = (i) => {
    if (!loaded.has(i)) {
      const e = list[i];
      loaded.set(i, api(`/api/games/${encodeURIComponent(e.game)}/cards/${encodeURIComponent(e.id)}`)
        .catch((err) => { loaded.delete(i); throw err; }));
    }
    return loaded.get(i);
  };
  const preload = (i) => {
    for (let j = Math.max(0, i - 2); j <= Math.min(list.length - 1, i + 2); j++) {
      if (j !== i) load(j).then((card) => { if (card.image_large) new Image().src = card.image_large; }).catch(() => {});
    }
  };
  const inDeckText = (id) => { const n = opts.inDeck?.(id) || 0; return n ? `${n} in this deck` : 'Not in this deck yet'; };
  async function show(i) {
    const mine = ++seq;
    const card = await load(i);
    if (mine !== seq) return;          // a later step already started
    at = i;
    c = card;
    acts = typeof opts.actions === 'function' ? opts.actions(list[at]) : opts.actions;   // a function: each card in the list has its own
    dlg.innerHTML = `${list.length > 1 ? `<div class="row card-steps">
        <button type="button" data-step="-1" title="Previous card (←)" ${at ? '' : 'disabled'}>‹</button>
        <span class="muted">${at + 1} of ${list.length}</span>
        <button type="button" data-step="1" title="Next card (→)" ${at < list.length - 1 ? '' : 'disabled'}>›</button></div>` : ''}
      ${c.image_large || c.image ? `<div class="card-img" style="background-image:url('${esc(c.image || c.image_large)}')">
        <img src="${esc(c.image_large || c.image)}" alt="${esc(c.name)}" onload="this.classList.add('loaded')"></div>`
        : `<div class="card-img card-noimg">${esc(c.name)}</div>`}
      <h2>${esc(c.name)}</h2><p class="muted">${esc(c.subtitle)} · owned ${c.can_adjust ? ownAdjust(c) : c.owned}</p>
      <div class="card-issues">${issueBars(c)}</div>
      ${(c.collection_gaps || []).map((m) => `<div class="card-issue error rule-cant-use">✖ ${esc(m)}</div>`).join('')}
      ${(c.leads_to || []).map((g) => `<p class="card-leads"><b>${esc(g.label)}:</b> ${g.cards.map((x) => x.owned
        ? `<a href="#" data-variants="${esc(x.name)}" title="The ${esc(gameOf(list[at].game).variant_word)}s of ${esc(x.name)} you own">${esc(x.name)}</a> <span class="muted">×${x.owned}</span>`
        : `<a href="#" class="unowned" data-variants="${esc(x.name)}" title="You own no ${esc(x.name)}; see its ${esc(gameOf(list[at].game).variant_word)}s">${esc(x.name)}</a> <span class="leads-none">×0</span>`).join(', ')}</p>`).join('')}
      ${(c.details || []).map(([h, t]) => `<p>${h ? `<b>${esc(h)}</b><br>` : ''}${esc(t)}</p>`).join('')}
      <div class="dialog-actions">${acts?.length ? `<div class="card-moves">${acts.map((a, n) => (a.pick ? (a.pick.inline
          ? `<div class="card-pick"><b>${esc(a.pick.label)}</b><div class="pick-grid">${a.pick.items.map(pickTile).join('')}</div>${reportLink(a)}</div>`
          : `<button type="button"${a.primary ? ' class="primary"' : ''} data-pick="${n}">${esc(a.pick.label)}</button>${reportLink(a)}`)
        : a.link ? reportLink(a)
        : a.bad ? `<button type="button" class="off bad" disabled>${esc(a.label)}</button>`
        : `<button type="button" class="${a.primary ? 'primary' : ''}${a.danger ? ' danger' : ''}${a.off ? ' off' : ''}"
          data-move="${esc(a.id)}"${a.off ? ' disabled' : ''}>${esc(a.label)}${a.off || a.note ? `<small>${esc(a.off || a.note)}</small>` : ''}${a.off && a.note && a.report ? `<small>${esc(a.note)}</small>` : ''}</button>${reportLink(a)}`)).join('')}</div>` : ''}${opts.buildAround
        ? '<button type="button" class="primary" id="buildAround" title="Make a new deck with this card in it and open it; the deck\'s checks then suggest what it needs">Start a deck using this card</button>' : ''}${opts.onAdd
        ? `<span class="add-pair"><button type="button" class="primary" id="cardAdd" title="Add a copy to the deck; stays open to keep looking">Add</button>
           <button type="button" id="cardAddClose" title="Add a copy to the deck and close">Add and close</button></span>
           <div class="muted card-add-status">${inDeckText(c.id)}</div>` : ''}</div>
      ${cornerReport()}${opts.chins === false ? '' : chins(list[at].game, c, opts.chinCtx)}
      <button type="button" class="dialog-x" title="Close" aria-label="Close">×</button>`;
    if (list.length > 1) preload(i);
  }
  // opts.report(entry) -> url: "Report unexpected behaviour" in the corner, so a card with nothing to do still has a
  // way to say so; not beside a move's own report link (one report line is enough)
  const cornerReport = () => {
    const url = opts.report?.(list[at]);
    if (!url || acts?.some((a) => a.report)) return '';
    return `<a class="report-link corner-report" href="${esc(url)}" target="_blank" rel="noopener" title="Something about this card wasn't right: open an issue">Report unexpected behaviour</a>`;
  };
  const step = (d) => {
    const i = want + d;
    if (i < 0 || i >= list.length) return;
    want = i;
    show(i).catch((err) => { want = at; toast(err.message); });
  };
  // The bars above the card's text: its checks (or heads-ups) from the list it was opened from
  function issueBars(c) {
    return (opts.issuesFor?.(c.id) || []).map((x) => `<div class="card-issue ${esc(x.level)} rule-${esc(x.rule)}">${{ error: '✖', suggest: '★' }[x.level] || '⚠'} ${aboutLink({ ...x, message: x.card_message || x.message })}
        ${usesList(x, (d) => `<a href="#/deck/${d.id}/card/${encodeURIComponent(c.id)}" title="Open this card in “${esc(d.name)}”">${esc(d.name)}</a>`)}</div>`).join('');
  }
  dlg.addEventListener('click', async (ev) => {
    if (ev.target.closest('.dialog-x')) return dlg.close();
    const about = ev.target.closest('[data-show-card]');
    if (about) { ev.preventDefault(); return showCardFrom([about], about, (x) => ({ game: list[at].game, id: x.dataset.showCard })); }
    if (ev.target.closest('.card-issue a')) return dlg.close();   // the link's hash change opens the other deck
    const v = ev.target.closest('[data-variants]');
    if (v) { ev.preventDefault(); return showVariants(list[at].game, v.dataset.variants).catch((err) => toast(err.message)); }
    const s = ev.target.closest('[data-step]');
    if (s) return step(Number(s.dataset.step));
    const move = ev.target.closest('[data-move]');
    if (move) { dlg.close(); return opts.onAction(move.dataset.move); }
    const pick = ev.target.closest('[data-pick]');
    if (pick) {
      const { label, items } = acts[Number(pick.dataset.pick)].pick;
      return showPicker(label, items, (id) => { dlg.close(); opts.onAction(id); });
    }
    const add = ev.target.closest('#cardAdd, #cardAddClose');
    if (add) {
      const shown = c.id, buttons = dlg.querySelectorAll('#cardAdd, #cardAddClose');
      buttons.forEach((b) => { b.disabled = true; });
      const before = opts.inDeck(shown), n = await opts.onAdd(shown);
      if (add.id === 'cardAddClose' && n > before) return dlg.close();
      if (c.id !== shown) return;     // stepped to another card meanwhile
      buttons.forEach((b) => { b.disabled = false; });
      const status = dlg.querySelector('.card-add-status');
      if (n > before) {
        status.innerHTML = `<span class="card-added">✓ Added</span> · ${inDeckText(shown)}`;
        dlg.querySelector('.card-issues').innerHTML = issueBars(c);   // e.g. now every owned copy is in
      }
      return;
    }
    const own = ev.target.closest('[data-own]');
    if (own) {
      const shown = c, box = own.parentElement;
      box.querySelectorAll('button').forEach((b) => { b.disabled = true; });
      try {
        const r = await api(`/api/games/${encodeURIComponent(list[at].game)}/collection/adjust`, { method: 'POST', body: { card_id: shown.id, delta: Number(own.dataset.own) } });
        shown.owned = r.owned;
        if (r.action === 'queued') { toast("card-hub didn't answer: the change waits and is sent when it's back"); refreshOutbox(); }
      } catch (err) { toast(err.message); }
      if (c === shown) box.outerHTML = ownAdjust(shown);
      return;
    }
    const chinAction = ev.target.closest('[data-chin-action]');
    if (chinAction) return runChin(chinAction.dataset.chinAction, list[at].game, c, opts.chinCtx);
    const build = ev.target.closest('#buildAround');
    if (!build) return;
    build.disabled = true;
    try {
      const { id: deckId } = await api('/api/decks', { method: 'POST', body: { name: `${c.name} deck`, game: list[at].game } });
      await api(`/api/decks/${deckId}/cards`, { method: 'PUT', body: { card_id: c.id, quantity: 1 } });
      dlg.close();
      location.hash = `#/deck/${deckId}`;
    } catch (err) { build.disabled = false; toast(err.message); }
  });
  // On the document, not the dialog: a step re-renders the dialog and drops the focused button
  const onKey = (ev) => {
    if (ev.key === 'ArrowLeft' || ev.key === 'ArrowRight') { ev.preventDefault(); step(ev.key === 'ArrowLeft' ? -1 : 1); }
  };
  await show(at);
  document.body.appendChild(dlg);
  if (list.length > 1) document.addEventListener('keydown', onKey);
  dlg.addEventListener('close', () => { document.removeEventListener('keydown', onKey); dlg.remove(); });
  dlg.showModal();
  centerOnBoard(dlg);
}

// On the battle page a dialog sits over the middle of the table, not of the window: a window taller than the table
// put it on the table's bottom edge. Kept inside the window; placed again as it or the window changes size
function centerOnBoard(dlg) {
  const board = document.getElementById('btBoard');
  if (!board || !board.isConnected || !dlg.open) return;
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(v, hi));
  const place = () => {
    if (!dlg.open) return;
    const r = board.getBoundingClientRect(), w = dlg.offsetWidth, h = dlg.offsetHeight;
    Object.assign(dlg.style, { margin: '0', inset: 'auto',
      left: `${clamp(r.left + (r.width - w) / 2, 8, innerWidth - w - 8)}px`,
      top: `${clamp(r.top + (r.height - h) / 2, 8, innerHeight - h - 8)}px` });
  };
  place();
  const ro = new ResizeObserver(place);
  ro.observe(dlg); ro.observe(board);
  addEventListener('resize', place);
  dlg.addEventListener('close', () => { ro.disconnect(); removeEventListener('resize', place); }, { once: true });
}

const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);

// An SVG line chart of one number per turn (Turn 1..n), from 0 up to a round maximum, each point labelled.
function lineChart(values, W = 360) {
  const H = 170, L = 34, R = 10, T = 16, B = 24;
  const peak = Math.max(...values, 0);
  const step = [10, 20, 50, 100, 200, 500].find((s) => peak <= s * 4) || 1000;
  const top = Math.max(step, Math.ceil(peak / step) * step);
  const x = (i) => L + (values.length > 1 ? i * (W - L - R) / (values.length - 1) : (W - L - R) / 2);
  const y = (v) => T + (H - T - B) * (1 - v / top);
  const ticks = []; for (let v = 0; v <= top; v += step) ticks.push(v);
  const fmt = (v) => (Number.isInteger(v) ? v : v.toFixed(1));
  return `<svg class="line-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${values.map((v, i) => `Turn ${i + 1}: ${fmt(v)}`).join(', ')}">
    ${ticks.map((v) => `<line class="grid" x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"/><text class="axis" x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`).join('')}
    ${values.map((_, i) => `<text class="axis" x="${x(i)}" y="${H - 6}" text-anchor="middle">T${i + 1}</text>`).join('')}
    <polyline class="line" points="${values.map((v, i) => `${x(i)},${y(v)}`).join(' ')}"/>
    ${values.map((v, i) => `<circle class="dot" cx="${x(i)}" cy="${y(v)}" r="3"><title>Turn ${i + 1}: ${fmt(v)}</title></circle>
      <text class="value" x="${x(i)}" y="${y(v) - 7}" text-anchor="middle">${fmt(v)}</text>`).join('')}
  </svg>`;
}

// Several per-turn lines on one SVG chart, [{values, label, color}], with a legend under it; points carry
// their value in a hover title rather than a label, so crossing lines stay readable
const SERIES_COLORS = ['#3987e5', '#e0b43a', '#57ab5a', '#a371f7', '#e5534b', '#2f9e8f', '#d9a03f'];
function compareChart(series, W = 640) {
  const H = 200, L = 34, R = 10, T = 12, B = 24;
  const turns = Math.max(...series.map((s) => s.values.length));
  const peak = Math.max(...series.flatMap((s) => s.values), 0);
  const step = [10, 20, 50, 100, 200, 500].find((st) => peak <= st * 4) || 1000;
  const top = Math.max(step, Math.ceil(peak / step) * step);
  const x = (i) => L + (turns > 1 ? i * (W - L - R) / (turns - 1) : (W - L - R) / 2);
  const y = (v) => T + (H - T - B) * (1 - v / top);
  const ticks = []; for (let v = 0; v <= top; v += step) ticks.push(v);
  return `<svg class="line-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(series.map((s) => `${s.label}: ${s.values.join(', ')}`).join('; '))}">
    ${ticks.map((v) => `<line class="grid" x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"/><text class="axis" x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`).join('')}
    ${Array.from({ length: turns }, (_, i) => `<text class="axis" x="${x(i)}" y="${H - 6}" text-anchor="middle">T${i + 1}</text>`).join('')}
    ${series.map((s) => `<polyline class="line" style="stroke:${s.color}" points="${s.values.map((v, i) => `${x(i)},${y(v)}`).join(' ')}"/>
      ${s.values.map((v, i) => `<circle class="dot" style="fill:${s.color}" cx="${x(i)}" cy="${y(v)}" r="3"><title>${esc(s.label)}, turn ${i + 1}: ${v}</title></circle>`).join('')}`).join('')}
  </svg>
  <div class="compare-legend">${series.map((s) => `<span><i style="background:${s.color}"></i>${esc(s.label)}: T${s.values.length} ${s.values.at(-1)}</span>`).join('')}</div>`;
}

// A styled hover tooltip (not the native title one) for [data-tip] elements inside `root`;
// html(tip value) gives its contents
function attachTip(root, html) {
  const tip = document.querySelector('.tip') || document.body.appendChild(Object.assign(document.createElement('div'), { className: 'tip', hidden: true }));
  root.addEventListener('mouseover', (e) => {
    const el = e.target.closest('[data-tip]');
    const body = el && html(el.dataset.tip);
    if (!body) { tip.hidden = true; return; }
    tip.innerHTML = body;
    tip.hidden = false;
    const r = el.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
    const left = Math.min(Math.max(8, r.left + r.width / 2 - w / 2), innerWidth - w - 8);
    const top = r.top - h - 8 > 0 ? r.top - h - 8 : r.bottom + 8;
    tip.style.left = `${left + scrollX}px`;
    tip.style.top = `${top + scrollY}px`;
  });
  root.addEventListener('mouseleave', () => { tip.hidden = true; });
  root.addEventListener('click', () => { tip.hidden = true; });
}

// Every card popup opened from a list steps through that list: `nodes` are its cards in page order, `el`
// the one clicked, and `read(node)` gives {game, id}.
// The popup's owned count with − / +: one copy less or more, written to card-hub
function ownAdjust(c) {
  return `<span class="own-adjust"><button type="button" data-own="-1" title="One copy less, in card-hub" ${c.owned ? '' : 'disabled'}>−</button><b>${c.owned}</b><button type="button" data-own="1" title="One copy more, in card-hub">+</button></span>`;
}

function showCardFrom(nodes, el, read, opts = {}) {
  nodes = [...nodes];
  const list = nodes.map(read), { game, id } = read(el);
  return showCard(game, id, list.length > 1 ? { ...opts, list, at: nodes.indexOf(el) } : opts);
}

// A card dialog's move onto another card: one picture per card it can go onto, greyed with why when it can't
// ({id, name, image, off}); picking one is that move
const pickTile = (x) => `<button type="button" class="pick-tile${x.off ? ' off' : ''}" data-move="${esc(x.id)}"${x.off ? ' disabled' : ''} title="${esc(x.off || x.name)}">
  ${x.image ? `<img src="${esc(x.image)}" alt="">` : `<span class="pick-noimg">${esc(x.name)}</span>`}<span>${esc(x.name)}</span>${x.off ? `<small>${esc(x.off)}</small>` : ''}</button>`;

// Those pictures in a dialog of their own (e.g. which card takes this one's place); `onPick(id)` on a pick
function showPicker(label, items, onPick) {
  const dlg = document.createElement('dialog');
  dlg.className = 'pick-dialog';
  dlg.innerHTML = `<h2>${esc(label)}</h2><div class="pick-grid">${items.map(pickTile).join('')}</div>
    <button type="button" class="dialog-x" title="Close" aria-label="Close">×</button>`;
  dlg.addEventListener('click', (ev) => {
    if (ev.target.closest('.dialog-x')) return dlg.close();
    const t = ev.target.closest('[data-move]');
    if (t) { dlg.close(); onPick(t.dataset.move); }
  });
  document.body.appendChild(dlg);
  dlg.addEventListener('close', () => dlg.remove());
  dlg.showModal();
}

// The versions you own of a card name, in a dialog; a tile opens its popup (stepping through them).
// Owning none, it shows every version instead. Just one version opens its popup straight away.
async function showVariants(game, name) {
  const find = async (ownedOnly) => (await api(`/api/games/${encodeURIComponent(game)}/search?q=${encodeURIComponent(name)}&owned_only=${ownedOnly}`))
    .filter((c) => c.name === name);
  let rows = await find(true);
  const owned = rows.length > 0;
  if (!owned) rows = await find(false);
  if (rows.length === 1) return showCard(game, rows[0].id);
  const copies = rows.reduce((n, c) => n + (c.owned || 0), 0), word = gameOf(game).variant_word;
  const dlg = document.createElement('dialog');
  dlg.className = 'variants-dialog';
  dlg.innerHTML = `<h2>${esc(name)}</h2>
    <p class="muted">${owned ? `You own ${copies} in ${rows.length} ${word}${rows.length === 1 ? '' : 's'}` : `You own none of its ${rows.length} ${word}${rows.length === 1 ? '' : 's'}`}</p>
    <div class="results browse">${rows.map((c) => cardTile(c)).join('') || `<p class="muted">No ${word}s of it were found.</p>`}</div>
    <button type="button" class="dialog-x" title="Close" aria-label="Close">×</button>`;
  dlg.addEventListener('click', (ev) => {
    if (ev.target.closest('.dialog-x')) return dlg.close();
    const t = ev.target.closest('.card[data-id]');
    if (t) showCardFrom(dlg.querySelectorAll('.card[data-id]'), t, (x) => ({ game, id: x.dataset.id }));
  });
  document.body.appendChild(dlg);
  dlg.addEventListener('close', () => dlg.remove());
  dlg.showModal();
}

// A random opening hand for a deck, in a dialog; Draw again reshuffles in place. The faint "debug" link
// shows the drawn hand and its warnings as plain text, to paste into a bug report.
async function showHand(deckId, game, deckName) {
  const dlg = document.createElement('dialog');
  dlg.className = 'hand-dialog';
  const thumbs = (cards) => `<div class="deck-card-grid">${cards.map((c) => `
    <div class="deck-card-thumb" data-card="${esc(c.id)}" title="${esc(c.name)}">
      ${c.image ? `<img src="${esc(c.image)}" alt="${esc(c.name)}">` : `<div class="noimg">${esc(c.name)}</div>`}
    </div>`).join('')}</div>`;
  let report = '';
  const lines = (cards) => cards.map((c) => `  ${c.name} (${c.id})`);
  function debugText(h, summary, redrew) {
    return [`Opening hand debug · ${new Date().toISOString()}`, ...(appVersion ? [`App version: ${appVersion}`] : []), `Deck: ${deckName || ''} (id ${deckId}, game ${game})`, summary,
      ...(redrew ? [`Note: ${redrew}`] : []), ...(h.note ? [`Warning: ${h.note}`] : []),
      `Hand (${h.hand.length}):`, ...lines(h.hand),
      ...h.set_aside.flatMap((s) => [`${s.label} (${s.cards.length}):`, ...lines(s.cards)]),
      ...(h.draws.length ? [`Next ${h.draws.length} draws:`,
        ...h.draws.map((c, i) => `  Turn ${i + 1}: ${c.name} (${c.id})${c.line ? ` -> ${c.line}` : ''}`)] : []),
      ...(h.draws_note ? [`Assumes: ${h.draws_note}`] : [])].join('\n');
  }
  async function draw() {
    const body = dlg.querySelector('.hand-body');
    let h;
    try { h = await api(`/api/decks/${deckId}/hand`); } catch (e) {
      body.innerHTML = `<p class="muted">${esc(e.message)}</p>`;
      report = `Opening hand debug · ${new Date().toISOString()}\nDeck: ${deckName || ''} (id ${deckId}, game ${game})\nError: ${e.message}`;
      showDebug(false);
      return;
    }
    // Plain words for a redraw: the hand was shuffled back and drawn again
    const redrew = h.redraws ? `Redrew ${h.redraws === 1 ? 'once' : `${h.redraws} times`}: ${h.redraws === 1 ? 'the first hand' : 'earlier hands'} had no ${h.needs_label}.` : '';
    // The game's number per turn (its `measure`), charted in the room beside the last set-aside group
    const chart = h.damage && h.damage.length ? `<div class="hand-chart"><div class="muted" title="${esc(h.draws_note || '')}">${esc(byTurn(gameOf(game)))}, this hand</div>${lineChart(h.damage)}</div>` : '';
    report = debugText(h, `${h.hand.length} cards from a ${h.deck_size}-card deck`, redrew);
    showDebug(false);
    body.innerHTML = `<p class="muted">${h.hand.length} cards from a ${h.deck_size}-card deck${redrew ? ` · <span class="hand-redrew">${esc(redrew)}</span>` : ''}</p>
      ${h.note ? `<p class="import-note">${esc(h.note)}</p>` : ''}
      ${thumbs(h.hand)}
      ${h.set_aside.map((s, i) => `<h3>${esc(s.label)} (${s.cards.length})</h3>${i === h.set_aside.length - 1 && chart
        ? `<div class="hand-aside-row"><div class="hand-set-aside" style="--n:${s.cards.length}">${thumbs(s.cards)}</div>${chart}</div>`
        : `<div class="hand-set-aside">${thumbs(s.cards)}</div>`}`).join('')}
      ${chart && !h.set_aside.length ? chart : ''}
      ${h.draws.length ? `<details class="hand-draws-details"${localStorage.getItem('handDrawsOpen') === '1' ? ' open' : ''}><summary><h3>Next ${h.draws.length} draws, one per turn</h3></summary>
        <div class="hand-draws">${h.draws.map((c, i) => `<div class="hand-draw"><div class="muted">Turn ${i + 1}</div>${thumbs([c])}
          ${c.line ? `<div class="hand-draw-line">${esc(c.line)}</div>` : ''}</div>`).join('')}</div>
        ${h.draws_note ? `<p class="muted hand-draws-note">${esc(h.draws_note)}</p>` : ''}</details>` : ''}`;
    // The chart tells the story; the draws are for a closer look, and stay open once opened
    body.querySelector('.hand-draws-details')?.addEventListener('toggle', (e) => localStorage.setItem('handDrawsOpen', e.target.open ? '1' : '0'));
  }
  dlg.innerHTML = `<div class="row"><h2 style="margin:0">Opening hand</h2><span class="spacer"></span>
      <button class="primary" id="again">Draw again</button></div>
    <button type="button" class="dialog-x" title="Close" aria-label="Close">×</button>
    <div class="hand-body"><p class="muted">Shuffling…</p></div>
    <div class="hand-debug" hidden><textarea readonly rows="12"></textarea>
      <div class="row"><button id="copyDebug">Copy</button><span class="muted" id="debugStatus"></span></div></div>
    <div class="hand-debug-toggle"><button class="link" id="debug" title="Show this hand as text for a bug report">debug</button></div>`;
  // Keeps the panel's open/closed state across redraws; `toggle` flips it.
  function showDebug(toggle) {
    const panel = dlg.querySelector('.hand-debug');
    if (toggle) panel.hidden = !panel.hidden;
    const ta = panel.querySelector('textarea');
    ta.value = report;
    dlg.querySelector('#debugStatus').textContent = '';
    if (!panel.hidden && toggle) ta.select();
  }
  document.body.appendChild(dlg);
  dlg.querySelector('#debug').onclick = () => showDebug(true);
  dlg.querySelector('#copyDebug').onclick = async () => {
    const ta = dlg.querySelector('.hand-debug textarea'), status = dlg.querySelector('#debugStatus');
    try { await navigator.clipboard.writeText(ta.value); status.textContent = 'Copied.'; }
    catch { ta.select(); status.textContent = 'Copy blocked by the browser; the text is selected, press Ctrl+C.'; }
  };
  dlg.addEventListener('close', () => dlg.remove());
  dlg.querySelector('#again').onclick = draw;
  dlg.querySelector('.dialog-x').onclick = () => dlg.close();
  dlg.querySelector('.hand-body').onclick = (e) => {
    const t = e.target.closest('[data-card]');
    if (t) showCardFrom(dlg.querySelectorAll('.hand-body [data-card]'), t, (x) => ({ game, id: x.dataset.card }));
  };
  dlg.showModal();
  await draw();
}

// --- Decks list ----------------------------------------------------------------------

// A deck's saved analysis in its list row: a small line of the average per turn and its last turn's value.
function analysisCell(a, g) {
  if (!a) return `<span class="muted deck-row-norun" title="${esc(aboutByTurn(g))}">${esc(byTurn(g))}: not run</span>`;
  const W = 140, H = 32, top = Math.max(...a.average, 1);
  const x = (i) => 3 + (a.average.length > 1 ? i * (W - 6) / (a.average.length - 1) : (W - 6) / 2);
  const y = (v) => 3 + (H - 6) * (1 - v / top);
  const last = a.average[a.average.length - 1] ?? 0;
  return `<div class="deck-row-analysis" title="${esc(byTurn(g))}: average ${esc(a.measure)} per turn over ${runsOf(a)}: ${a.average.map((v, i) => `T${i + 1} ${v}`).join(', ')}">
    <svg class="line-chart spark" viewBox="0 0 ${W} ${H}"><polyline class="line" points="${a.average.map((v, i) => `${x(i)},${y(v)}`).join(' ')}"/>
      <circle class="dot" cx="${x(a.average.length - 1)}" cy="${y(last)}" r="2.5"/></svg>
    <div class="muted"><b class="spark-value">${last}</b> ${esc(a.measure)} by T${a.average.length}<br>avg of ${runsOf(a)}${a.changed ? ' · <span class="hand-redrew">deck changed</span>' : ''}</div>
  </div>`;
}

// A deck's box art, drawn here: a box seen from above and to the side (no perspective), a card of the deck on its
// front (`/api/deck-boxes` picks it) and the card art's main colour on its sides. `boxSlot(deck id, front width)`
// reserves the box's room; `fillBoxes(root)` draws every slot in it once the picks load.
const BOX_TURN = 30, BOX_TILT = 20, BOX_DEPTH = 0.3;   // degrees round, degrees down, depth as a share of the width
function boxSize(w) {
  const h = w * 88 / 63, d = w * BOX_DEPTH, rad = Math.PI / 180;
  return [w * Math.cos(BOX_TURN * rad) + d * Math.sin(BOX_TURN * rad),
    h * Math.cos(BOX_TILT * rad) + (w * Math.sin(BOX_TURN * rad) + d * Math.cos(BOX_TURN * rad)) * Math.sin(BOX_TILT * rad)].map(Math.ceil);
}
function boxSlot(deckId, w, cls = '') {
  const [bw, bh] = boxSize(w);
  return `<span class="box-slot ${cls}" data-box-deck="${deckId}" data-box-w="${w}" style="width:${bw}px;height:${bh}px"></span>`;
}
function boxArt(box, w) {
  const h = Math.round(w * 88 / 63), d = Math.round(w * BOX_DEPTH);
  const known = box.image && boxColors[box.image];   // sampled before: no grey first
  return `<span class="box3d" style="--w:${w}px;--h:${h}px;--d:${d}px;--turn:${-BOX_TURN}deg;--tilt:${-BOX_TILT}deg${known ? `;--box:${known}` : ''}" title="${esc(box.name)}"><span class="box3d-in">
    <span class="box3d-face box3d-front">${box.image ? `<img src="${esc(box.image)}" alt="" crossorigin="anonymous">` : `<span class="noimg">${esc(box.name)}</span>`}</span>
    <span class="box3d-face box3d-side"></span><span class="box3d-face box3d-top"></span></span></span>`;
}
// The main colour of a card's art (its upper middle, not the frame): the busiest of 12 hues, weighted by how vivid
// each pixel is; null when the image won't let a canvas read it (a photo from a host without CORS)
const boxColors = JSON.parse(localStorage.getItem('boxColors') || '{}');
function boxColor(url) {
  if (boxColors[url]) return Promise.resolve(boxColors[url]);
  return new Promise((done) => {
    const img = new Image();
    img.crossOrigin = 'anonymous';
    img.onerror = () => done(null);
    img.onload = () => {
      try {
        const cv = document.createElement('canvas'); cv.width = cv.height = 32;
        const cx = cv.getContext('2d');
        cx.drawImage(img, img.width * 0.1, img.height * 0.12, img.width * 0.8, img.height * 0.36, 0, 0, 32, 32);
        const px = cx.getImageData(0, 0, 32, 32).data, bins = Array.from({ length: 12 }, () => [0, 0, 0, 0]);
        for (let i = 0; i < px.length; i += 4) {
          const [r, g, b] = [px[i], px[i + 1], px[i + 2]], mx = Math.max(r, g, b), mn = Math.min(r, g, b);
          if (mx === mn) continue;
          const hue = mx === r ? ((g - b) / (mx - mn) + 6) % 6 : mx === g ? (b - r) / (mx - mn) + 2 : (r - g) / (mx - mn) + 4;
          const wgt = (mx - mn) / 255 * (mx / 255), bin = bins[Math.floor(hue * 2) % 12];
          bin[0] += r * wgt; bin[1] += g * wgt; bin[2] += b * wgt; bin[3] += wgt;
        }
        const top = bins.reduce((x, y) => (y[3] > x[3] ? y : x));
        const c = top[3] ? `rgb(${top.slice(0, 3).map((v) => Math.round(v / top[3])).join(',')})` : null;
        if (c) { boxColors[url] = c; localStorage.setItem('boxColors', JSON.stringify(boxColors)); }
        done(c);
      } catch { done(null); }
    };
    img.src = url;
  });
}
// The last picks are kept here, so boxes draw at once and only a deck whose card changed redraws when they come back
// (their img loads with CORS, the same download the colour sampling reads)
async function fillBoxes(root) {
  const slots = [...root.querySelectorAll('[data-box-deck]')];
  if (!slots.length) return;
  const draw = (boxes, all) => {
    for (const el of slots) {
      const box = boxes[el.dataset.boxDeck] || (all ? { name: 'Empty deck' } : null);
      if (!box || el.dataset.boxImg === (box.image || '') && el.firstChild) continue;
      el.dataset.boxImg = box.image || '';
      el.innerHTML = boxArt(box, +el.dataset.boxW);
      if (box.image && !boxColors[box.image]) boxColor(box.image).then((c) => { if (c) el.querySelector('.box3d')?.style.setProperty('--box', c); });
    }
  };
  draw(JSON.parse(localStorage.getItem('deckBoxes') || '{}'), false);
  const boxes = await api('/api/deck-boxes').catch(() => null);
  if (!boxes) return;
  localStorage.setItem('deckBoxes', JSON.stringify(boxes));
  draw(boxes, true);
}

// The ⋯ button and the tick box's cell fill their row's height; CSS aspect-ratio doesn't size a stretched flex item, so
// match the width here: the shortest row's height for all, so names and ⋯ line up down the list (a row with tags or
// wrapped tall on a narrow screen is taller)
function squareRowMenus() {
  const buttons = [...document.querySelectorAll('.deck-row-more, .deck-sel-hit')];
  buttons.forEach((b) => { b.style.width = ''; });
  const w = Math.min(matchMedia('(max-width: 640px)').matches ? 44 : 64, ...buttons.map((b) => b.offsetHeight));   // narrower on a phone
  buttons.forEach((b) => { b.style.width = `${w}px`; });
}
window.addEventListener('resize', squareRowMenus);

async function renderDecks() {
  const view = pageView();
  const decks = await api('/api/decks');
  // its alternates group, in the row's meta: "Alternate of <main>", or on a main "Main of N alternates"
  const named = Object.fromEntries(decks.map((d) => [d.id, d.name]));
  const altNote = (d) => {
    if (d.alternate_of) return [`Alternate of ${named[d.alternate_of] || 'a deleted deck'}`];
    const n = decks.filter((x) => x.alternate_of === d.id).length;
    return n ? [`Main of ${n} alternate${n > 1 ? 's' : ''}`] : [];
  };
  view.innerHTML = `
    ${GAMES.length ? '' : '<p class="unresolved">No game plugins are installed. See the README for how to add one.</p>'}
    <div class="row"><input id="newName" placeholder="New deck name">
      <select id="newGame" ${GAMES.length > 1 ? '' : 'hidden'}>${GAMES.map((g) => `<option value="${esc(g.key)}">${esc(g.label)}</option>`).join('')}</select>
      <button class="primary" id="create" ${GAMES.length ? '' : 'disabled'}>Create deck</button>
      <button id="importDeck" ${GAMES.length ? '' : 'disabled'} title="Make decks from files saved with Export file">Import deck</button></div>
    <div class="deck-selbar" hidden><b class="deck-selcount"></b><button class="small primary" data-tags="add">Add tag</button>
      <button class="small" data-tags="remove">Remove tag</button><button class="small" data-tags="clear">Clear</button><button class="small primary danger" data-tags="delete">Delete</button></div>
    <div class="deck-list">${decks.map((d) => `
      <div class="deck-row${d.status === 'draft' ? ' draft' : ''}" data-id="${d.id}" data-game="${esc(d.game)}"><label class="deck-sel-hit" title="Select"><input type="checkbox" class="deck-sel" aria-label="Select ${esc(d.name)}"></label>${boxSlot(d.id, 24, 'deck-row-box')}
        <div class="deck-row-name"><b>${esc(d.name)}</b>${d.tags.length ? `<span class="deck-tags">${d.tags.map((t) => `<span class="deck-tag">${esc(t)}</span>`).join('')}</span>` : ''}<div class="muted deck-meta">${[gameOf(d.game).label, `${d.card_count} card${d.card_count === 1 ? '' : 's'}`, ...(d.source === 'cardhub' ? ['from card-hub'] : []), ...(d.status === 'draft' ? ['Draft'] : []), ...altNote(d)]
        .map((t) => `<span>${esc(t)}</span>`).join(' · ')}</div></div><div class="deck-row-checks"></div><div class="deck-row-cell">${analysisCell(d.analysis, gameOf(d.game))}</div>
        <button class="deck-row-more" title="More" aria-label="More">⋯</button></div>`).join('')
    || '<p class="muted">No decks yet.</p>'}</div>`;
  view.querySelector('#create').onclick = async () => {
    const name = view.querySelector('#newName').value.trim() || 'Untitled deck';
    const { id } = await api('/api/decks', { method: 'POST', body: { name, game: view.querySelector('#newGame').value } });
    location.hash = `#/deck/${id}`;
  };
  view.querySelector('#importDeck').onclick = () => openImportDialog();
  // shift-clicks pick a block of decks, so they don't select the rows' text too
  view.querySelectorAll('.deck-list .deck-row').forEach((p) => { p.onmousedown = (e) => { if (e.shiftKey) e.preventDefault(); }; });
  view.querySelectorAll('.deck-list .deck-row').forEach((p) => { p.onclick = (e) => {
    if (e.target.closest('.deck-row-more, .row-menu, .deck-sel-hit') || document.querySelector('.row-menu')) return;
    if (e.shiftKey) { const x = p.querySelector('.deck-sel'); x.checked = !x.checked; return tick(x, true); }     // shift: a block, not the deck
    location.hash = `#/deck/${p.dataset.id}`;
  }; });
  // Ticked decks: a bar over the list to tag them together
  const bar = view.querySelector('.deck-selbar'), ticked = () => [...view.querySelectorAll('.deck-sel:checked')].map((x) => Number(x.closest('.deck-row').dataset.id));
  const showBar = () => {
    const n = ticked().length;
    bar.hidden = !n;
    bar.querySelector('.deck-selcount').textContent = `${n} selected`;
    bar.querySelector('[data-tags="remove"]').disabled = !decks.some((d) => ticked().includes(d.id) && d.tags.length);
  };
  // shift-click: every deck between the last one ticked or unticked and this one takes this one's state
  const boxes = [...view.querySelectorAll('.deck-sel')];
  let last = null;
  const tick = (x, shift) => {
    if (shift && last && last !== x) {
      const [i, j] = [boxes.indexOf(last), boxes.indexOf(x)].sort((m, n) => m - n);
      boxes.slice(i, j + 1).forEach((y) => { y.checked = x.checked; });
    }
    last = x;
    showBar();
  };
  boxes.forEach((x) => { x.onclick = (e) => tick(x, e.shiftKey); });
  // the box's whole cell ticks it; done here, as the label's own click on the box drops a held shift
  view.querySelectorAll('.deck-sel-hit').forEach((cell) => { cell.onclick = (e) => {
    if (e.target !== cell) return;
    e.preventDefault();
    const x = cell.querySelector('.deck-sel');
    x.checked = !x.checked;
    tick(x, e.shiftKey);
  }; });
  bar.onclick = (e) => {
    const what = e.target.dataset.tags;
    if (what === 'clear') { view.querySelectorAll('.deck-sel').forEach((x) => { x.checked = false; }); return showBar(); }
    if (what === 'delete') return openDeleteDialog(decks.filter((d) => ticked().includes(d.id)), 'delete-selection');
    if (what) openTagDialog(what, ticked(), decks);
  };
  squareRowMenus();
  const boxed = fillBoxes(view);   // the checks wait for it: sent together, they would hold up its answer
  // Each row's error and warning counts from its checks, filled in as they come back
  view.querySelectorAll('.deck-list .deck-row').forEach(async (row) => {
    await boxed;
    try {
      const v = await api(`/api/decks/${row.dataset.id}/validate`);
      const n = (level) => v.issues.filter((i) => i.level === level).length, errors = n('error'), warnings = n('warning');
      row.querySelector('.deck-row-checks').innerHTML =
        (errors ? `<span class="check-count error" title="${errors} error${errors === 1 ? '' : 's'}">✖ ${errors}</span>` : '')
        + (warnings ? `<span class="check-count warning" title="${warnings} warning${warnings === 1 ? '' : 's'}">⚠ ${warnings}</span>` : '');
    } catch { /* a deck whose game plugin is gone: no counts */ }
  });
  // ⋯ on a row: Analyze (its saved analysis updates in the row), Battle (this deck as You), Sync (the deck's Sync
  // dialog) or draft/active. While a menu is
  // open, a click on a row only closes it.
  view.querySelectorAll('.deck-row-more').forEach((btn) => {
    btn.onclick = () => {
      const row = btn.closest('.deck-row'), id = row.dataset.id, open = row.querySelector('.row-menu');
      document.querySelectorAll('.row-menu').forEach((m) => m.remove());
      if (open) return;
      const menu = document.createElement('div');
      menu.className = 'row-menu';
      const draft = row.classList.contains('draft'), g = gameOf(row.dataset.game);
      menu.innerHTML = `<button data-do="rename">Rename</button>
        <button data-do="analyze" title="${esc(aboutByTurn(g))}">Analyze ${esc(byTurn(g).toLowerCase())}</button>
        ${g.battles ? '<button data-do="battle" title="Play a test battle with this deck">Battle</button>' : ''}<button data-do="sync">Sync</button>
        <button data-do="export" title="Save this deck as a file that Import deck reads back">Export file</button>
        <button data-do="status" title="Only active decks count as using your copies of a card">${draft ? 'Mark active' : 'Mark as draft'}</button>
        <button data-do="delete" class="row-menu-danger">Delete</button>`;
      row.appendChild(menu);
      menu.onclick = async (e) => {
        const what = e.target.dataset.do;
        if (!what) return;
        menu.remove();
        if (what === 'rename') return renameDeck(decks.find(d => d.id === Number(id)), renderDecks);
        if (what === 'sync') return openSyncDialog(id, renderDecks);
        if (what === 'delete') { const d = decks.find((x) => x.id === Number(id)); return openDeleteDialog([d], d.name); }
        if (what === 'battle') { location.hash = `#/battle/${id}`; return; }
        if (what === 'export') { location.href = `/api/decks/${id}/export?download=1`; return; }
        if (what === 'status') {
          try { await api(`/api/decks/${id}/status`, { method: 'PUT', body: { status: draft ? 'active' : 'draft' } }); }
          catch (err) { toast(err.message); }
          return renderDecks();
        }
        const cell = row.querySelector('.deck-row-cell'), before = cell.innerHTML;
        cell.innerHTML = `<span class="muted">${g.solo ? 'Playing 100 games…' : 'Drawing 100 hands…'}</span>`;
        try {
          const a = await api(`/api/decks/${id}/analyze?n=100`, { method: 'POST' });
          cell.innerHTML = a.n ? analysisCell(a, g) : `<span class="muted">${esc(a.note)}</span>`;
        } catch (err) { cell.innerHTML = before; toast(err.message); }
      };
    };
  });
}

function renameDeck(deck, refresh) {
  const dialog = document.createElement('dialog');
  dialog.className = 'rename-dialog';
  dialog.setAttribute('aria-labelledby', 'renameTitle');
  dialog.innerHTML = `<form>
    <h2 id="renameTitle">Rename deck</h2>
    <label>Deck name<input name="title" required autocomplete="off"></label>
    <p role="alert" class="bad-text"></p>
    <div class="dialog-actions"><button type="button">Cancel</button>
      <button type="submit" class="primary" disabled>Save name</button></div>
  </form>`;
  const form = dialog.querySelector('form'), input = form.elements.namedItem('title');
  const cancel = form.querySelector('[type=button]'), save = form.querySelector('[type=submit]');
  const error = form.querySelector('[role=alert]');
  input.value = deck.name;
  input.oninput = () => {
    const name = input.value.trim();
    error.textContent = name ? '' : 'Enter a deck name.';
    save.disabled = !name || name === deck.name;
  };
  cancel.onclick = () => dialog.close();
  dialog.oncancel = event => { if (input.disabled) event.preventDefault(); };
  dialog.onclose = () => dialog.remove();
  form.onsubmit = async event => {
    event.preventDefault();
    if (save.disabled) return;
    const name = input.value.trim();
    input.disabled = cancel.disabled = save.disabled = true;
    try {
      await api(`/api/decks/${deck.id}`, { method: 'PUT', body: { name } });
    } catch (err) {
      error.textContent = err.message;
      input.disabled = cancel.disabled = save.disabled = false;
      input.focus();
      return;
    }
    if (!dialog.open) return;
    dialog.close();
    try { await refresh(); } catch (err) { toast(err.message); }
  };
  document.body.appendChild(dialog);
  dialog.showModal();
  input.select();
}

// Delete decks once `word` is typed (one deck: its name; the ticked ones: "delete-selection")
function openDeleteDialog(gone, word) {
  const dlg = document.createElement('dialog');
  dlg.className = 'tag-dialog delete-dialog';
  const one = gone.length === 1 && word !== 'delete-selection';
  dlg.innerHTML = `<button type="button" class="dialog-x" title="Close" aria-label="Close">×</button>
    <h2>Delete ${one ? `“${esc(gone[0].name)}”` : `${gone.length} deck${gone.length === 1 ? '' : 's'}`}?</h2>
    ${one ? '' : `<ul class="delete-list">${gone.map((d) => `<li>${esc(d.name)}</li>`).join('')}</ul>`}
    ${gone.some((d) => d.source === 'cardhub') ? '<p class="muted">Card-hub copies stay; syncs won\'t bring them back.</p>' : ''}
    <label class="delete-word"><span>Type <b>${esc(word)}</b> to confirm</span><input id="delWord" autocomplete="off" spellcheck="false"></label>
    <div class="dialog-actions"><button type="button" class="primary danger" id="delGo" disabled>Delete</button></div>
    <p class="bad delete-out"></p>`;
  const input = dlg.querySelector('#delWord'), go = dlg.querySelector('#delGo');
  input.oninput = () => { go.disabled = input.value !== word; };
  input.onkeydown = (e) => { if (e.key === 'Enter' && !go.disabled) go.click(); };
  go.onclick = async () => {
    go.disabled = input.disabled = true;
    const failed = [];
    for (const d of gone) {
      try { await api(`/api/decks/${d.id}`, { method: 'DELETE' }); } catch (err) { failed.push(`${d.name}: ${err.message}`); }
    }
    if (failed.length) { dlg.querySelector('.delete-out').textContent = `Not deleted: ${failed.join('; ')}`; renderDecks(); return; }
    dlg.close();
    renderDecks();
  };
  dlg.querySelector('.dialog-x').onclick = () => dlg.close();
  dlg.addEventListener('close', () => dlg.remove());
  document.body.appendChild(dlg);
  dlg.showModal();
  input.focus();
}

// Add a tag to the ticked decks (one of the tags already used, or a new one), or take one of theirs off
async function openTagDialog(what, ids, decks) {
  const add = what === 'add';
  const tags = add ? (await api('/api/deck-tags')).map((t) => t.tag)
    : [...new Set(decks.filter((d) => ids.includes(d.id)).flatMap((d) => d.tags))].sort((a, b) => a.localeCompare(b));
  const dlg = document.createElement('dialog');
  dlg.className = 'tag-dialog';
  dlg.innerHTML = `<button type="button" class="dialog-x" title="Close" aria-label="Close">×</button>
    <h2>${add ? 'Add a tag' : 'Remove a tag'} · ${ids.length} deck${ids.length === 1 ? '' : 's'}</h2>
    <div class="tag-choices">${tags.map((t) => `<button type="button" class="deck-tag" data-tag="${esc(t)}">${esc(t)}</button>`).join('') || (add ? '' : '<p class="muted">No tags on these decks.</p>')}</div>
    ${add ? '<div class="row tag-new"><input id="tagNew" placeholder="New tag" maxlength="40"><button type="button" class="primary" id="tagMake">Add</button></div>' : ''}`;
  const done = async (tag) => {
    try { await api(add ? '/api/deck-tags' : '/api/deck-tags/remove', { method: 'POST', body: { deck_ids: ids, tag } }); }
    catch (err) { return toast(err.message); }
    dlg.close();
    renderDecks();
  };
  dlg.querySelectorAll('[data-tag]').forEach((b) => { b.onclick = () => done(b.dataset.tag); });
  const make = dlg.querySelector('#tagMake'), input = dlg.querySelector('#tagNew');
  if (make) {
    make.onclick = () => { if (input.value.trim()) done(input.value); else input.focus(); };
    input.onkeydown = (e) => { if (e.key === 'Enter') make.click(); };
  }
  dlg.querySelector('.dialog-x').onclick = () => dlg.close();
  dlg.addEventListener('close', () => dlg.remove());
  document.body.appendChild(dlg);
  dlg.showModal();
  input?.focus();
}

// --- Deck page ---------------------------------------------------------------------

// `openCard`: a card id whose popup opens once the deck is shown (a "See it in" link from another deck)
async function renderDeck(id, openCard) {
  const view = pageView();
  view.innerHTML = `
    <div class="deck-page">
      <section>
        <div class="deck-header">
          ${boxSlot(id, 40, 'deck-head-box')}
          <h2 id="deckTitle"></h2>
          <button id="rename" type="button" class="small">Rename</button>
          <span class="muted" id="deckMeta"></span>
          <select id="deckStatus" title="Only active decks count as using your copies of a card; a draft counts only while you're looking at it">
            <option value="active">Active</option><option value="draft">Draft</option></select>
          <span class="spacer"></span>
          <button id="syncMenu" title="Sync from card-hub, publish this deck to it, or export the list">Sync</button>
          <button id="drawHand" title="Shuffle and draw a random opening hand">Draw hand</button>
          <button id="battle" title="Play a test battle with this deck" hidden>Battle</button>
          <button class="primary" id="edit">Edit deck</button>
          <button id="discard" title="Put the cards back as they were when you clicked Edit deck" hidden>Discard changes</button>
          <button id="history" title="Earlier versions of this deck, saved before each change">History</button>
          <button id="delete">Delete</button>
        </div>
        <p id="importNote" class="import-note" hidden></p>
        <div class="panel add-panel" id="addPanel" hidden>
          <div class="row">
            <input id="q" placeholder="Search cards to add" size="32">
            <select id="section" title="Only cards of this kind"><option value="">All kinds</option></select>
            <label><input type="checkbox" id="ownedOnly" checked> Owned only</label>
            <button id="go">Search</button>
          </div>
          <button type="button" class="dialog-x" id="clearResults" title="Clear the search and its results" aria-label="Clear search" hidden>×</button>
          <div class="results" id="results"></div>
        </div>
        <div id="suggestions" class="suggestions"></div>
        <input type="search" id="deckFilter" class="deck-filter" placeholder="Filter deck cards" hidden>
        <div id="deckCards"></div>
        <div id="deckShared"></div>
      </section>
      <aside class="panel deck-rules">
        <div id="tallies" class="deck-tallies"></div>
        <h3>Checks <span id="status" class="status"></span></h3>
        <ul class="issues" id="issues"></ul>
        <div id="analysis"></div>
      </aside>
    </div>`;

  let deck, flagged = {}, short = {}, cardIssues = {}, shared = null;   // shared: the validate result's `shared` (checks.shared_with)
  let suggestions = {}, showAllSuggestions = false;   // suggestions by card id; the panel shows one row unless expanded
  let editing = false;
  let editStart = null;   // {card id: quantity} when Edit deck was clicked, for Discard changes
  const qtyOf = (cid) => (deck.cards.find((c) => c.id === cid) || {}).quantity || 0;
  // Add-search results by id, so their split owned counts can follow this deck's changes
  let resultRows = {};
  const withUse = (c) => ({ ...c, in_use: [...(qtyOf(c.id) ? [{ name: 'this deck', qty: qtyOf(c.id) }] : []),
    ...(c.other_decks || []).map((d) => ({ name: `“${d.name}”`, qty: d.qty }))] });
  // An add-search popup: the card's checks if it's in the deck; if not, a heads-up when your active decks
  // already use every copy you own (worded like the shared-copies check, with the same per-deck lines)
  function sharedHeadsUp(owned, otherDecks) {
    const uses = (otherDecks || []).map((d) => ({ qty: d.qty, deck: { id: d.id, name: d.name } }));
    const used = uses.reduce((n, u) => n + u.qty, 0);
    if (!owned || used < owned) return [];
    return [{ level: 'warning', rule: 'shared_copies', uses, message: `You own ${owned} of this card, but your decks already use ${used}:` }];
  }
  function resultIssues(cid) {
    const c = resultRows[cid], base = cardIssues[cid] || (c ? sharedHeadsUp(c.owned, c.other_decks) : []);
    // Every copy you own is already in this deck (more than that: the ownership check says so instead)
    if (!c?.owned || qtyOf(cid) < c.owned || base.some((i) => i.rule === 'ownership')) return base;
    return [{ level: 'warning', rule: 'all_added', message: c.owned === 1 ? "You've added the only copy you own to this deck."
      : `You've added all ${c.owned} copies you own to this deck.` }, ...base];
  }
  function refreshBadges() {
    view.querySelectorAll('#results .card[data-id]').forEach((el) => {
      const c = resultRows[el.dataset.id];
      if (!c) return;
      el.querySelector('.owned')?.remove();
      el.querySelector('img, .noimg').insertAdjacentHTML('afterend', ownedBadge(withUse(c)));
    });
  }

  async function setQty(cid, quantity) {
    try {
      await api(`/api/decks/${id}/cards`, { method: 'PUT', body: { card_id: cid, quantity } });
      await refresh();
    } catch (e) { toast(e.message); }
  }

  async function addEach(cids) {
    try {
      for (const cid of cids) await api(`/api/decks/${id}/cards`, { method: 'PUT', body: { card_id: cid, quantity: qtyOf(cid) + 1 } });
      await refresh();
    } catch (e) { toast(e.message); }
  }

  const cardCounts = () => Object.fromEntries(deck.cards.map((c) => [c.id, c.quantity]));
  // The cards (id -> quantity change) that differ from when Edit deck was clicked
  function editChanges() {
    if (!editStart) return [];
    const now = cardCounts();
    return [...new Set([...Object.keys(editStart), ...Object.keys(now)])].filter((cid) => (editStart[cid] || 0) !== (now[cid] || 0));
  }
  function showDiscard() { view.querySelector('#discard').hidden = !editing || !editChanges().length; }

  function setEditing(on) {
    editing = on;
    editStart = on ? cardCounts() : null;
    showDiscard();
    view.querySelector('.deck-page').classList.toggle('editing', on);
    view.querySelector('#addPanel').hidden = !on;
    fitSuggestions();   // its row is measured once it shows
    view.querySelector('#edit').textContent = on ? 'Done' : 'Edit deck';
    if (on) view.querySelector('#q').focus();
  }

  function renderCards() {
    const sections = [...gameOf(deck.game).sections, { key: 'other', label: 'Other' }];
    const known = new Set(sections.map((s) => s.key));
    const sectionOf = (c) => (known.has(c.section) ? c.section : 'other');
    view.querySelector('#deckFilter').hidden = !deck.cards.length;
    view.querySelector('#deckCards').innerHTML = sections.map(({ key, label }) => {
      const cards = deck.cards.filter((c) => sectionOf(c) === key).sort((a, b) => a.name.localeCompare(b.name));
      if (!cards.length) return '';
      return `<div class="deck-section"><h3>${esc(label)} (<span class="deck-section-count"></span>)</h3>
        <div class="deck-card-grid">${cards.map((c) => `
          <div class="deck-card-thumb ${flagged[c.id] || ''}" data-card="${esc(c.id)}" data-qty="${c.quantity}" title="${esc(c.name)}">
            ${c.image ? `<img src="${esc(c.image)}" alt="${esc(c.name)}" loading="lazy">` : `<div class="noimg">${esc(c.name)}</div>`}
            ${c.quantity > 1 ? `<span class="deck-card-qty">×${c.quantity}</span>` : ''}
            ${cantUse(c) || (short[c.id] ? `<span class="deck-card-short rule-${short[c.id].rule}" title="${esc(short[c.id].title)}">${esc(short[c.id].label)}</span>` : '')}
            <div class="deck-card-edit"><button class="small" data-dec="${esc(c.id)}" title="Remove one">−</button><button class="small" data-inc="${esc(c.id)}" title="Add one">+</button></div>
          </div>`).join('')}</div></div>`;
    }).join('') + '<p class="muted deck-filter-none" hidden>No cards in this deck match the filter.</p>';
    if (!deck.cards.length) view.querySelector('#deckCards').innerHTML = '<p class="muted">This deck is empty. Use <b>Edit deck</b> to add cards.</p>';
    filterCards();
    renderShared();
  }

  // Shared with, pair by pair. First this deck's alternates (built one at a time: they don't count against each
  // other), each with the copies to move to switch; then each other active deck this one can't be built alongside
  // (it holds copies this one needs), worst first, with the cards and how many copies short; then the cards short
  // only with several decks built at once, beside the decks that build alongside this one on their own
  function renderShared() {
    const box = view.querySelector('#deckShared'), w = innerWidth <= 700 ? 90 : 116;   // about the drawn size of the cards beside it
    const s = shared || { decks: [], alternates: [], crowded: [], alongside: [] };
    if (!s.decks.length && !s.crowded.length && !s.alternates.length) { box.innerHTML = ''; return; }
    const copies = (n) => `${n} cop${n === 1 ? 'y' : 'ies'}`;
    const thumb = (c, cap, tip, badge = `−${c.short}`) => `
      <div class="deck-card-thumb" data-shared="${esc(c.card_id)}" title="${esc(tip)}">
        ${c.image ? `<img src="${esc(c.image)}" alt="${esc(c.name)}" loading="lazy">` : `<div class="noimg">${esc(c.name)}</div>`}
        <span class="deck-card-qty shared-short">${badge}</span><div class="shared-cap">${esc(cap)}</div></div>`;
    const deckLink = (d, bw) => `<a class="shared-deck" href="#/deck/${d.id}" title="Open ${esc(d.name)}">${boxSlot(d.id, bw)}<span>${esc(d.name)}</span></a>`;
    const grouped = s.alternates.length > 0;   // already in a group: a clashing deck joins it, rather than this one leaving
    const rows = s.alternates.map((o) => `<div class="shared-row shared-alt">${deckLink(o, w)}<div class="shared-body">
        <div class="shared-verdict"><b>Alternates</b>${o.main ? ' · the main deck' : ''} · ${o.short ? `to switch, move ${o.cards.length > 1 ? 'these' : 'this'} ${copies(o.short)}` : 'nothing to move: both can be built'}
          ${o.main ? `<button class="small" data-alt="main" data-alt-deck="${o.id}" title="Make ${esc(deck.name)} the main deck of these alternates">Make this the main deck</button>` : ''}
          <button class="small" data-alt="off" data-alt-deck="${o.main ? id : o.id}" title="${esc(o.main ? `Take ${deck.name} out of ${o.name}'s alternates` : `Take ${o.name} out of these alternates`)}: their copies count against each other again">Not alternates</button></div>
        ${o.cards.length ? `<div class="deck-card-grid">${o.cards.map((c) => thumb(c, `${c.here} here · ${c.there} there · own ${c.owned}`,
          `${deck.name} uses ${c.here} and ${o.name} uses ${c.there}, and you own ${c.owned}: move ${c.short} to switch between them`, `⇄${c.short}`)).join('')}</div>` : ''}</div></div>`);
    rows.push(...s.decks.map((o) => `<div class="shared-row">${deckLink(o, w)}<div class="shared-body">
        <div class="shared-verdict"><b>Can't both be built</b> · ${copies(o.short)} short: build one, then move these to build the other
          <button class="small" data-alt="${grouped ? 'join' : 'on'}" data-alt-deck="${o.id}" title="${esc(`You build one of ${deck.name} and ${o.name} at a time, moving these cards between them: their copies stop counting against each other`)}">Alternates</button></div>
        <div class="deck-card-grid">${o.cards.map((c) => thumb(c, `${c.here} here · ${c.there} there · own ${c.owned}`,
          `${deck.name} uses ${c.here} and ${o.name} uses ${c.there}, but you own ${c.owned}: ${c.short} short`)).join('')}</div></div></div>`));
    if (s.crowded.length) {
      const fits = s.alongside.map((d) => `<a href="#/deck/${d.id}">${esc(d.name)}</a>`);
      rows.push(`<div class="shared-row">${s.alongside.length ? `<div class="shared-decks">${s.alongside.map((d) => deckLink(d, s.alongside.length > 1 ? Math.round(w * 0.6) : w)).join('')}</div>` : ''}
        <div class="shared-body"><div class="shared-verdict">${fits.length ? `<b>Builds alongside</b> ${fits.join(', ')} · ` : ''}these run short only with three or more of your decks built at once:</div>
        <div class="deck-card-grid">${s.crowded.map((c) => { const there = c.decks.reduce((n, d) => n + d.qty, 0); return thumb(c, `own ${c.owned} · all use ${c.here + there}`,
          [`You own ${c.owned} ${c.name}; ${deck.name} uses ${c.here}, and with every deck built it can have ${c.here - c.short}:`, ...c.decks.map((d) => `• ${d.qty} in ${d.name}`)].join('\n')); }).join('')}</div></div></div>`);
    }
    box.innerHTML = `<div class="deck-section deck-shared"><h3>Shared with${s.decks.length ? ` · can't be built alongside ${s.decks.length} deck${s.decks.length > 1 ? 's' : ''}` : ''}</h3>${rows.join('')}</div>`;
    fillBoxes(box);
  }

  function updateDeckGrids() {
    if (!deck || !view.isConnected) return;
    for (const grid of view.querySelectorAll('#deckCards .deck-section:not([hidden]) .deck-card-grid')) {
      for (const render of DECK_GRID_ACTIONS) render(grid, deck);
    }
  }

  new ResizeObserver(updateDeckGrids).observe(view.querySelector('#deckCards'));

  function filterCards() {
    const words = view.querySelector('#deckFilter').value.toLowerCase().split(/\s+/).filter(Boolean);
    let any = false;
    view.querySelectorAll('#deckCards .deck-section').forEach((sec) => {
      let n = 0;
      sec.querySelectorAll('[data-card]').forEach((t) => {
        t.hidden = !words.every((w) => t.title.toLowerCase().includes(w));
        if (!t.hidden) n += +t.dataset.qty;
      });
      sec.hidden = !n; any ||= !!n;
      sec.querySelector('.deck-section-count').textContent = n;
    });
    const none = view.querySelector('.deck-filter-none');
    if (none) none.hidden = any;
    updateDeckGrids();
  }

  async function refresh() {
    deck = await api(`/api/decks/${id}`);
    const sec = view.querySelector('#section');
    if (sec.options.length === 1) sec.insertAdjacentHTML('beforeend', gameOf(deck.game).sections.map((x) => `<option value="${esc(x.key)}">${esc(x.label)}</option>`).join(''));
    view.querySelector('#deckTitle').textContent = deck.name;
    fillBoxes(view.querySelector('.deck-header'));   // its card can change with the deck
    view.querySelector('#deckStatus').value = deck.status === 'draft' ? 'draft' : 'active';
    const total = deck.cards.reduce((n, c) => n + c.quantity, 0);
    view.querySelector('#battle').hidden = !gameOf(deck.game).battles;
    view.querySelector('#deckMeta').textContent = `${total} cards · ${gameOf(deck.game).label}${deck.publish ? ' · published to card-hub' : ''}`;
    const note = view.querySelector('#importNote');
    const lines = [];
    if (deck.publish_note) lines.push(deck.publish_note);
    if (deck.import_note) lines.push(deck.import_note);
    note.hidden = !lines.length;
    note.innerHTML = lines.map(esc).join('<br>');
    showDiscard();
    await revalidate();
    renderAnalysis(await api(`/api/decks/${id}/analysis`));
  }

  // Damage by turn (the game's measure), under the checks: what it is, the latest saved run's chart, and
  // Analyze (no run yet) or Run again
  function renderAnalysis(a) {
    const when = (iso) => new Date(iso).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
    const g = gameOf(deck.game), box = view.querySelector('#analysis'), run = a && a.n ? a : null;
    box.innerHTML = `<h3>${esc(byTurn(g))}</h3>
      <p class="muted deck-analysis-about">${esc(aboutByTurn(g))}</p>
      ${run ? `<div class="muted deck-analysis-meta">${runsOf(run)} · ${esc(when(run.created_at))}${run.changed ? ' · <span class="hand-redrew">deck changed since</span>' : ''}</div>
      <div class="hand-chart">${lineChart(run.average)}</div>` : a && a.note ? `<p class="muted">${esc(a.note)}</p>` : ''}
      <button id="analyzeRun" class="${run && !run.changed ? '' : 'primary'}">${run ? 'Run again' : 'Analyze'}</button>`;
    box.querySelector('#analyzeRun').onclick = async (e) => {
      e.target.disabled = true;
      e.target.textContent = g.solo ? 'Playing 100 games…' : 'Drawing 100 hands…';
      try { renderAnalysis(await api(`/api/decks/${id}/analyze?n=100`, { method: 'POST' })); }
      catch (err) { toast(err.message); renderAnalysis(a); }
    };
  }

  async function revalidate() {
    const v = await api(`/api/decks/${id}/validate`);
    flagged = {}; short = {}; cardIssues = {}; shared = v.shared;
    for (const i of v.issues) {           // outline the cards an error or warning is about
      if (i.level === 'info' || i.cards.length >= deck.cards.length) continue;   // whole-deck checks (e.g. size) outline nothing
      for (const cid of i.cards) (cardIssues[cid] ||= []).push(i);              // and list it in the card's popup
      if (i.rule === 'ownership' || i.rule === 'shared_copies') {   // too few copies: a corner ribbon, not an outline
        for (const cid of i.cards) {
          const c = deck.cards.find((x) => x.id === cid);
          short[cid] = { label: i.rule === 'ownership' ? `own ${c ? c.owned : 0}` : 'shared', title: [i.message, ...usesText(i).map((t) => `• ${t}`)].join('\n'), rule: i.rule };
        }
        continue;
      }
      for (const cid of i.cards) if (flagged[cid] !== 'flag-error') flagged[cid] = `flag-${i.level}`;
    }
    renderCards();
    refreshBadges();
    view.querySelector('#tallies').innerHTML = (v.tallies || []).map((t) => `<span><b>${t.count}</b> ${esc(t.label)}</span>`).join(' · ');
    const status = view.querySelector('#status');
    status.textContent = v.ok ? '✓ legal' : '✗ not legal yet';
    status.className = `status ${v.ok ? 'ok' : 'bad'}`;
    // The shared-copies warnings, one per card, fold into one line here: Shared with lays them out by deck
    const sharedIssues = v.issues.filter((i) => i.rule === 'shared_copies');
    view.querySelector('#issues').innerHTML = v.issues.map((i) => (i.rule !== 'shared_copies'
      ? `<li class="${i.level} rule-${esc(i.rule)}" data-cards="${esc(i.cards.join(' '))}">${esc(i.message)}${usesList(i)}</li>`
      : i === sharedIssues[0] ? `<li class="warning rule-shared_copies" data-cards="${esc(sharedIssues.flatMap((x) => x.cards).join(' '))}">${sharedIssues.length} card${sharedIssues.length > 1 ? 's are' : ' is'} in your other decks too, and you don't own enough for all of them. <a href="#" data-goto-shared>See Shared with</a></li>` : '')).join('')
      || '<li class="info">No problems found.</li>';
    suggestions = Object.fromEntries(v.suggestions.map((x) => [x.card_id, x]));
    renderSuggestions(v.suggestions);
  }

  // Suggestions as cards: hover for the reason, click for the card with the reason as a bar
  function renderSuggestions(list) {
    const box = view.querySelector('#suggestions');
    box.innerHTML = list.length ? `<div class="suggest-head"><h3>Recommendations (${list.length})</h3>
        <button type="button" class="link" id="suggestToggle" hidden></button></div>
      <div class="deck-card-grid suggest-grid">${list.map((x) => `
        <div class="deck-card-thumb" data-suggest="${esc(x.card_id)}" data-tip="${esc(x.card_id)}">
          ${x.image ? `<img src="${esc(x.image)}" alt="${esc(x.name)}" loading="lazy">` : `<div class="noimg">${esc(x.name)}</div>`}
          ${x.line.length > 1 ? `<span class="suggest-line">line of ${x.line.length}</span>` : ''}
          ${x.in_use ? `<span class="deck-card-short rule-shared_copies" title="${esc(`Ranked lower: every copy you own is in your other decks (${x.other_decks.map((d) => `${d.qty} in ${d.name}`).join(', ')})`)}">in use</span>` : ''}
          ${x.unpaid?.length ? `<span class="deck-card-short ribbon-right" title="${esc(`Ranked lower: ${x.unpaid.join('; ')}, not in the deck`)}">${esc(gameOf(deck.game).unpaid_label)}</span>` : ''}
          <button class="small suggest-add" data-inc="${esc(x.line.map((c) => c.card_id).join(' '))}" aria-label="${x.line.length > 1 ? 'Add one of each' : 'Add to deck'}">+</button>
        </div>`).join('')}</div>` : '';
    fitSuggestions();
  }
  // One row of suggestion cards unless expanded: hide the cards past the grid's column count
  function fitSuggestions() {
    const grid = view.querySelector('.suggest-grid'), btn = view.querySelector('#suggestToggle');
    if (!grid) return;
    const tiles = [...grid.children];
    tiles.forEach((t) => { t.hidden = false; });
    const cols = getComputedStyle(grid).gridTemplateColumns.split(' ').length;
    btn.hidden = tiles.length <= cols;
    btn.textContent = showAllSuggestions ? 'Show one row' : `Show all ${tiles.length}`;
    if (!showAllSuggestions) tiles.slice(cols).forEach((t) => { t.hidden = true; });
  }
  new ResizeObserver(() => fitSuggestions()).observe(view.querySelector('#suggestions'));
  const suggestionBar = (cid) => {
    const x = suggestions[cid];
    return x ? [...sharedHeadsUp(x.owned, x.other_decks),
      { level: 'suggest', rule: 'suggestion', about: x.about, message: x.line.length > 1 ? `${x.reason}. Line: ${x.name}` : x.reason },
      // the tile's unpaid-cost ribbon (the game's unpaid_label), said in full
      ...(x.unpaid?.length ? [{ level: 'warning', rule: 'offtype', message: `${upFirst(gameOf(deck.game).unpaid_label)}: ${x.unpaid.join('; ')}, not in the deck` }] : [])] : [];
  };
  attachTip(view.querySelector('#suggestions'), (cid) => {
    const x = suggestions[cid];
    return x && `<b>${esc(x.name)}</b><br>${esc(x.reason)}${x.in_use ? '<br>Ranked lower: every copy you own is in use in your other decks' : ''}${x.unpaid?.length ? `<br>Ranked lower: ${esc(x.unpaid.join('; '))}, not in the deck` : ''}<br><span class="muted">own ${x.owned}${qtyOf(cid) ? ` · ${qtyOf(cid)} in this deck` : ''}</span>`;
  });

  let searchSeq = 0;
  // × on the add panel: back to an empty search box and the starting hint (a search still running is dropped)
  function clearSearch() {
    searchSeq++;
    view.querySelector('#q').value = '';
    view.querySelector('#results').innerHTML = '<p class="muted">Search for cards to add. Use − on a card in the deck to take it out.</p>';
    view.querySelector('#clearResults').hidden = true;
  }

  async function search() {
    const q = view.querySelector('#q').value.trim();
    const ownedOnly = view.querySelector('#ownedOnly').checked, section = view.querySelector('#section').value;
    const results = view.querySelector('#results'), mine = ++searchSeq;
    view.querySelector('#clearResults').hidden = false;
    if (!q && !ownedOnly) { results.innerHTML = '<p class="muted">Type a name to search every card, or tick Owned only to list yours.</p>'; return; }
    results.innerHTML = '<p class="muted">Searching…</p>';
    try {
      const rows = await api(`/api/games/${encodeURIComponent(deck.game)}/search?q=${encodeURIComponent(q)}&owned_only=${ownedOnly}&section=${encodeURIComponent(section)}&deck=${id}`);
      if (mine !== searchSeq) return;   // cleared, or a newer search started
      resultRows = Object.fromEntries(rows.map((c) => [c.id, c]));
      results.innerHTML = rows.length
        ? `<p class="muted results-count">${rows.length} card${rows.length === 1 ? '' : 's'}</p>${rows.map((c) => cardTile(withUse(c), 'add')).join('')}`
        : '<p class="muted">No matches.</p>';
    } catch (e) { if (mine === searchSeq) results.innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
  }

  view.addEventListener('click', (e) => {
    const t = e.target.closest('[data-action],[data-inc],[data-dec],[data-suggest],#suggestToggle,[data-card],[data-shared],[data-goto-shared],[data-alt],.card img,.card .noimg');
    if (!t) return;
    if (t.dataset.alt) { setAlternate(t); return; }
    if (t.matches('[data-goto-shared]')) { e.preventDefault(); view.querySelector('#deckShared').scrollIntoView({ behavior: 'smooth' }); return; }
    if (t.dataset.action === 'add') setQty(t.dataset.id, qtyOf(t.dataset.id) + 1);
    else if (t.dataset.inc) addEach(t.dataset.inc.split(' '));
    else if (t.dataset.dec) setQty(t.dataset.dec, qtyOf(t.dataset.dec) - 1);
    // A card's popup steps through the list it was opened from: suggestions, the deck, or search results
    else if (t.dataset.suggest) showCardFrom(view.querySelectorAll('#suggestions [data-suggest]'), t, (x) => ({ game: deck.game, id: x.dataset.suggest }),
      { inDeck: qtyOf, issuesFor: suggestionBar, onAdd: async (cid) => { await addEach(suggestions[cid]?.line.map((c) => c.card_id) || [cid]); return qtyOf(cid); } });
    else if (t.id === 'suggestToggle') { showAllSuggestions = !showAllSuggestions; fitSuggestions(); }
    else if (t.dataset.card) showDeckCard(t);
    else if (t.dataset.shared) showCardFrom(t.closest('.shared-row').querySelectorAll('[data-shared]'), t, (x) => ({ game: deck.game, id: x.dataset.shared }),
      { issuesFor: (cid) => cardIssues[cid] });
    else if (t.matches('.card img, .card .noimg')) showCardFrom(view.querySelectorAll('#results .card'), t.closest('.card'), (x) => ({ game: deck.game, id: x.dataset.id }),
      { inDeck: qtyOf, issuesFor: resultIssues, onAdd: async (cid) => { await setQty(cid, qtyOf(cid) + 1); return qtyOf(cid); } });
  });
  // Alternates (Shared with's buttons): on, this deck joins that one (and its group); join, that deck joins this
  // one's group; main, that deck (this group's main) becomes an alternate of this one, so this one is the main;
  // off, that deck (this one or an alternate) leaves
  async function setAlternate(btn) {
    const other = +btn.dataset.altDeck;
    const [deckId, of] = { on: [id, other], join: [other, id], main: [other, id], off: [other, null] }[btn.dataset.alt];
    btn.disabled = true;
    try { await api(`/api/decks/${deckId}/alternate`, { method: 'PUT', body: JSON.stringify({ of }) }); await revalidate(); }
    catch (err) { toast(err.message); btn.disabled = false; }
  }

  // Hovering a check highlights the cards it is about
  const issues = view.querySelector('#issues');
  issues.addEventListener('mouseover', (e) => {
    const li = e.target.closest('li[data-cards]');
    view.querySelectorAll('.deck-card-thumb.hl').forEach((el) => el.classList.remove('hl'));
    for (const cid of (li?.dataset.cards || '').split(' ').filter(Boolean)) {
      view.querySelector(`.deck-card-thumb[data-card="${CSS.escape(cid)}"]`)?.classList.add('hl');
    }
  });
  issues.addEventListener('mouseleave', () => view.querySelectorAll('.deck-card-thumb.hl').forEach((el) => el.classList.remove('hl')));

  view.querySelector('#edit').onclick = () => setEditing(!editing);
  // Each + and − saved straight away, so discarding writes the starting quantities back (History keeps the edits)
  view.querySelector('#discard').onclick = async () => {
    const cids = editChanges();
    if (!cids.length || !confirm(`Discard your changes to ${cids.length} card${cids.length > 1 ? 's' : ''} since you clicked Edit deck?`)) return;
    try {
      for (const cid of cids) await api(`/api/decks/${id}/cards`, { method: 'PUT', body: { card_id: cid, quantity: editStart[cid] || 0 } });
    } catch (e) { toast(e.message); }
    setEditing(false);
    await refresh();
    toast('Changes discarded. The edited deck is saved in History.');
  };
  view.querySelector('#drawHand').onclick = () => showHand(id, deck.game, deck.name);
  view.querySelector('#battle').onclick = () => { location.hash = `#/battle/${id}`; };
  view.querySelector('#history').onclick = () => showHistory(id, refresh);
  view.querySelector('#syncMenu').onclick = () => openSyncDialog(id, refresh);
  view.querySelector('#go').onclick = search;
  view.querySelector('#clearResults').onclick = clearSearch;
  // e.g. a section with an empty search lists every card of it you own: what fills a deck once its core cards are in
  view.querySelector('#section').onchange = search;
  view.querySelector('#ownedOnly').onchange = search;
  view.querySelector('#q').onkeydown = (e) => { if (e.key === 'Enter') search(); };
  view.querySelector('#deckStatus').onchange = async (e) => {
    try { await api(`/api/decks/${id}/status`, { method: 'PUT', body: { status: e.target.value } }); deck.status = e.target.value === 'draft' ? 'draft' : null; }
    catch (err) { toast(err.message); e.target.value = deck.status === 'draft' ? 'draft' : 'active'; }
  };
  view.querySelector('#rename').onclick = () => renameDeck(deck, refresh);
  view.querySelector('#delete').onclick = async () => {
    if (!confirm(deck.source === 'cardhub'
      ? `Delete "${deck.name}" here?\n\nIts card-hub copy stays, and syncs won't bring it back. Earlier versions in History go too.`
      : `Delete "${deck.name}"? Earlier versions in History go too.`)) return;
    await api(`/api/decks/${id}`, { method: 'DELETE' });
    location.hash = '#/decks';
  };
  view.querySelector('#deckFilter').oninput = filterCards;
  function showDeckCard(t) {
    showCardFrom(view.querySelectorAll('#deckCards [data-card]:not([hidden])'), t, (x) => ({ game: deck.game, id: x.dataset.card }),
      { issuesFor: (cid) => cardIssues[cid], chinCtx: { deckId: id } });     // a card of this deck: Lab's Find a replacement
  }
  clearSearch();
  await refresh();
  if (!deck.cards.length) setEditing(true);   // a new, empty deck opens ready to add cards
  if (openCard) {
    history.replaceState(null, '', `#/deck/${id}`);   // a reload or Back shows the deck, not the popup again
    const t = [...view.querySelectorAll('#deckCards [data-card]')].find((x) => x.dataset.card === openCard);
    if (t) { t.scrollIntoView({ block: 'center' }); showDeckCard(t); }
  }
}

// --- Collection ----------------------------------------------------------------------

// Collection page: Browse (#/collection) shows the owned cards as a grid to pick a card to build a
// deck around; Rows (#/collection/rows) is the card-hub rows table, for matching rows to cards.
async function renderCollection() {
  const view = pageView();
  view.innerHTML = '<p class="muted">Loading collection…</p>';
  const browsing = !location.hash.startsWith('#/collection/rows');
  const rows = await api('/api/collection?view=' + (browsing ? 'browse' : 'rows'));
  if (!view.isConnected) return;
  const unresolved = rows.filter((r) => !r.card_id && r.game);
  const tabs = `<span class="view-tabs"><a href="#/collection" class="${browsing ? 'active' : ''}">Browse</a>
    <a href="#/collection/rows" class="${browsing ? '' : 'active'}">Rows</a></span>`;
  if (browsing) return renderBrowse(rows, unresolved, tabs);
  view.innerHTML = `
    <div class="row">${tabs}
      <span class="muted">${rows.length} rows · ${rows.reduce((n, r) => n + r.quantity, 0)} cards${unresolved.length ? ` · <span class="unresolved">${unresolved.length} unmatched</span>` : ''}</span>
    </div>
    ${unresolved.length ? `<p class="muted">Pick the right card for each unmatched row.</p>` : ''}
    <table><thead><tr><th>Game</th><th>Qty</th><th>Name</th><th>Set</th><th>#</th><th>Matched card</th><th>Source</th></tr></thead><tbody>
    ${rows.map((r) => `<tr>
      <td>${gameBadge(r)}</td><td>${r.quantity}</td><td>${esc(r.name)}</td><td>${esc(r.set_name)}</td><td>${esc(r.card_number)}</td>
      <td>${!r.game ? '<span class="muted">no plugin</span>' : `${r.card_id ? `<a href="#" data-show="${esc(r.card_id)}" data-game="${esc(r.game)}">${esc(r.card_id)}</a>` : `<span class="unresolved">unmatched</span>`}
        <button class="small" data-map="${r.id}" data-number="${esc(r.card_number)}" data-set="${esc(r.set_name)}" data-name="${esc(r.name)}" data-game="${esc(r.game)}">${r.card_id ? 'Change' : 'Match'}</button>`}</td>
      <td class="muted">${esc(r.source)}</td></tr>`).join('')}
    </tbody></table>`;
  const links = view.querySelectorAll('[data-show]');
  links.forEach(a => {
    a.onclick = async event => {
      event.preventDefault();
      try {
        await showCardFrom(links, a, x => ({game: x.dataset.game, id: x.dataset.show}));
      } catch (error) {
        toast(error.status === 404 ? 'Card unavailable. Choose Change to match another printing.' : error.message);
      }
    };
  });
  view.querySelectorAll('[data-map]').forEach((b) => { b.onclick = () => pickMapping(b.dataset); });
}

// The owned, matched cards one tile per card (copies across rows added up), filtered by name and
// section. Clicking a card opens it with "Start a deck using this card".
async function renderBrowse(rows, unresolved, tabs) {
  const byKey = new Map();
  for (const r of rows) {
    if (!r.card || r.status === 'wanted') continue;
    const k = `${r.game}|${r.card_id}`;
    const e = byKey.get(k) || { game: r.game, card: r.card, qty: 0, added_at: '' };
    e.qty += r.quantity;
    if ((r.added_at || '') > e.added_at) e.added_at = r.added_at;   // a card in several rows: its newest row's date
    byKey.set(k, e);
  }
  const sectionOrder = (e) => gameOf(e.game).sections.findIndex((x) => x.key === e.card.section);
  const cards = [...byKey.values()].sort((a, b) => a.game.localeCompare(b.game) || sectionOrder(a) - sectionOrder(b)
    || a.card.name.localeCompare(b.card.name) || a.card.id.localeCompare(b.card.id));
  const games = [...new Set(cards.map((e) => e.game))];
  const sections = games.flatMap((g) => gameOf(g).sections.map((x) => ({ value: `${g}|${x.key}`, label: games.length > 1 ? `${gameOf(g).label}: ${x.label}` : x.label })));
  // The games' own Sort and Group choices (by a value in each card's attrs), one per label
  const byLabel = (k) => [...new Map(games.flatMap((g) => gameOf(g)[k] || []).map((x) => [x.label, x])).values()];
  const sorts = byLabel('sorts'), groups = byLabel('groups');
  const byAdded = 'Added', sortNames = [byAdded, 'Name', ...sorts.map((x) => x.label)];
  const savedSort = localStorage.getItem('browseSort'), sortPick = sortNames.includes(savedSort) ? savedSort : byAdded;
  const sortOpts = sortNames.map((x) => `<option${x === sortPick ? ' selected' : ''}>${esc(x)}</option>`).join('');
  const pick = (list, k) => (list.some((x) => x.label === localStorage.getItem(k)) ? localStorage.getItem(k) : '');
  const opts = (list, k, none) => `<option value="">${none}</option>${list.map((x) => `<option${x.label === pick(list, k) ? ' selected' : ''}>${esc(x.label)}</option>`).join('')}`;
  view.innerHTML = `
    <div class="row">${tabs}
      <input id="bq" placeholder="Filter by name" size="24">
      <select id="bsec"><option value="">All cards</option>${sections.map((x) => `<option value="${esc(x.value)}">${esc(x.label)}</option>`).join('')}</select>
      <label>Sort <select id="bsort">${sortOpts}</select></label>
      ${groups.length ? `<label>Group <select id="bgroup">${opts(groups, 'browseGroup', 'None')}</select></label>` : ''}
      <button type="button" id="scanSupport">Scan for unsupported moves</button>
      <span class="muted" id="bcount"></span>
      ${unresolved.length ? `<a class="unresolved" href="#/collection/rows">${unresolved.length} unmatched row${unresolved.length === 1 ? '' : 's'} not shown</a>` : ''}
    </div>
    <p class="muted">Click a card to see it and start a deck around it.</p>
    <div id="bgrid"></div>`;
  view.querySelector('#scanSupport').onclick = () => showSupportScan(unresolved.length);
  const grid = view.querySelector('#bgrid'), q = view.querySelector('#bq'), sec = view.querySelector('#bsec');
  const sortSel = view.querySelector('#bsort'), groupSel = view.querySelector('#bgroup');
  const tiles = (es) => `<div class="results browse">${es.map((e) => cardTile({ ...e.card, owned: e.qty }).replace('class="card"', `class="card" data-game="${esc(e.game)}"`)).join('')}</div>`;
  // The cards in the picked Sort's order (Name is the order they come in)
  const sortedBy = (es, label) => {
    if (label === byAdded) {   // newest first; cards with no date last
      return [...es].sort((a, b) => (a.added_at < b.added_at) - (a.added_at > b.added_at));
    }
    const sort = sorts.find((x) => x.label === label);
    if (!sort) return es;
    // cards without the number last, in the usual order
    const v = (e) => (typeof e.card.attrs[sort.attr] === 'number' ? e.card.attrs[sort.attr] : null);
    return es.map((e, i) => [e, i]).sort(([a, i], [b, j]) => (v(a) === null) - (v(b) === null)
      || (v(a) !== null && (sort.high_first ? v(b) - v(a) : v(a) - v(b))) || i - j).map(([e]) => e);
  };
  const draw = () => {
    const words = q.value.toLowerCase().split(/\s+/).filter(Boolean);
    const matching = cards.filter((e) => (!sec.value || sec.value === `${e.game}|${e.card.section}`)
      && words.every((w) => e.card.name.toLowerCase().includes(w)));
    view.querySelector('#bcount').textContent = `${matching.length} of ${cards.length} cards`;
    const shown = sortedBy(matching, sortSel.value);
    const group = groups.find((x) => x.label === (groupSel && groupSel.value));
    if (!shown.length) {
      grid.innerHTML = `<p class="muted">${cards.length ? 'No cards match.' : `No matched cards in your collection yet. <a href="#/sync">Sync from card-hub</a>, or match rows on the Rows tab.`}</p>`;
    } else if (!group) grid.innerHTML = tiles(shown);
    else {   // a heading per value, the game's order first, then by heading; cards without one last, under Other
      const heads = new Map();
      for (const e of shown) {
        const raw = e.card.attrs[group.attr], vals = raw === undefined || raw === null || raw === '' ? [] : [].concat(raw);
        for (const val of vals.length ? vals : [null]) {
          if (!heads.has(val)) heads.set(val, []);
          heads.get(val).push(e);
        }
      }
      const name = (val) => (val === null ? 'Other' : group.names[val] || String(val));
      const rank = (val) => (val === null ? Infinity : group.order.includes(val) ? group.order.indexOf(val) : group.order.length);
      grid.innerHTML = [...heads.keys()].sort((a, b) => rank(a) - rank(b) || name(a).localeCompare(name(b)))
        .map((val) => `<h3 class="browse-group">${esc(name(val))} <span class="muted">${heads.get(val).length}</span></h3>${tiles(heads.get(val))}`).join('');
    }
  };
  q.oninput = draw;
  sec.onchange = draw;
  sortSel.onchange = () => { localStorage.setItem('browseSort', sortSel.value); draw(); };
  if (groupSel) groupSel.onchange = () => { localStorage.setItem('browseGroup', groupSel.value); draw(); };
  grid.onclick = (e) => { const t = e.target.closest('.card[data-id]'); if (t) showCardFrom(grid.querySelectorAll('.card[data-id]'), t, (x) => ({ game: x.dataset.game, id: x.dataset.id }), { buildAround: true }); };
  draw();
}

// Sync page: sync the card-hub cards (collection) or the decks, each on its own. A deck's own Sync dialog is openSyncDialog.
const SYNC_LABELS = { cards: 'Sync cards', decks: 'Sync decks' };
async function renderSync() {
  const view = pageView();
  view.innerHTML = `<div class="panel sync-page">
    <p class="muted">Brings in your card-hub cards or decks; decks already here are kept. URL and token: <a href="#/settings">Settings</a>.</p>
    <div class="row sync-bar">${Object.entries(SYNC_LABELS).map(([what, label]) =>
      `<button class="primary" data-what="${what}">${label}</button>`).join('')}</div>
    <p id="syncStatus"></p></div>`;
  view.querySelectorAll('.sync-bar button').forEach((b) => {
    b.onclick = async () => { showSync(await api(`/api/collection/sync?what=${b.dataset.what}`, { method: 'POST' })); };
  });
  showSync(await api('/api/collection/sync'));
}

// Shows sync progress, or the last sync's result, and polls while a sync runs.
function showSync(st) {
  const btns = view.querySelectorAll('.sync-bar button'), el = view.querySelector('#syncStatus');
  if (!btns.length || !el) return;              // left the Sync page
  btns.forEach((b) => {
    b.disabled = st.running;
    b.textContent = st.running && [b.dataset.what, 'all'].includes(st.what) ? 'Syncing…' : SYNC_LABELS[b.dataset.what];
  });
  clearTimeout(showSync.timer);
  if (st.running) {
    el.className = 'sync-status';
    el.textContent = st.total ? `${st.phase}: ${st.done} / ${st.total}` : `${st.phase}…`;
    showSync.timer = setTimeout(async () => showSync(await api('/api/collection/sync')), 1000);
    return;
  }
  const r = st.last;
  if (!r) { el.textContent = ''; return; }
  el.className = `sync-status ${r.ok ? 'ok' : 'bad'}`;
  el.textContent = lastSyncText(r);
}

// A finished sync's result in words.
function lastSyncText(r) {
  const when = new Date(r.at).toLocaleString(), what = { cards: 'cards sync', decks: 'decks sync' }[r.what] || 'sync';
  if (!r.ok) return `Last ${what} ${when} failed: ${r.error}`;
  const cards = r.added === undefined ? ''
    : `Cards: ${r.added} added, ${r.updated} updated, ${r.removed} removed, ${r.unresolved} unmatched, ${r.skipped} with no plugin for their game. `;
  const decks = r.decks_note || (r.decks_added === undefined ? ''
    : `Decks: ${r.decks_added} imported, ${r.decks_updated} updated${r.decks_unchanged ? `, ${r.decks_unchanged} unchanged in card-hub (local edits kept)` : ''}${r.decks_detached ? `, ${r.decks_detached} no longer in card-hub (kept as local decks)` : ''}${r.decks_skipped ? `, ${r.decks_skipped} skipped (game not recognised and no matched cards to tell from: ${(r.decks_skipped_names || []).join(', ')})` : ''}.`);
  return `Last ${what} ${when}: ${cards}${decks}`;
}

// Import deck: new decks from files saved with Export file (or the same list pasted); one deck opens when it's made.
function openImportDialog() {
  const dlg = document.createElement('dialog');
  dlg.className = 'import-dialog';
  dlg.innerHTML = `<button type="button" class="dialog-x" title="Close" aria-label="Close">×</button>
    <h2>Import deck</h2>
    <input type="file" id="impFiles" multiple accept=".txt,text/plain">
    <textarea id="impText" rows="8" placeholder="…or paste a deck list: lines like '2 Card name (card-id)'"></textarea>
    <div class="dialog-actions"><button type="button" class="primary" id="impGo">Import</button></div>
    <div class="imp-out"></div>`;
  const out = dlg.querySelector('.imp-out'), go = dlg.querySelector('#impGo');
  go.onclick = async () => {
    const files = [...dlg.querySelector('#impFiles').files], pasted = dlg.querySelector('#impText').value.trim();
    const texts = [...await Promise.all(files.map(async (f) => [f.name, await f.text()])), ...(pasted ? [['Pasted list', pasted]] : [])];
    if (!texts.length) { out.innerHTML = '<p class="bad">Choose a file or paste a list.</p>'; return; }
    go.disabled = true;
    const made = [], rows = [];
    for (const [from, text] of texts) {
      try {
        const r = await api('/api/decks/import', { method: 'POST', body: { text } });
        made.push(r);
        rows.push(`<li><a href="#/deck/${r.id}">${esc(r.name)}</a> · ${r.cards} card${r.cards === 1 ? '' : 's'}${r.skipped.length
          ? ` · <span class="bad">not found, left out: ${r.skipped.map(esc).join(', ')}</span>` : ''}</li>`);
      } catch (err) { rows.push(`<li><b>${esc(from)}</b>: <span class="bad">${esc(err.message)}</span></li>`); }
    }
    go.disabled = false;
    if (made.length === 1 && rows.length === 1 && !made[0].skipped.length) { dlg.close(); location.hash = `#/deck/${made[0].id}`; return; }
    out.innerHTML = `<ul>${rows.join('')}</ul>`;
    out.querySelectorAll('a').forEach((a) => { a.onclick = () => dlg.close(); });
    if (location.hash === '#/decks' || !location.hash) renderDecks();
  };
  dlg.querySelector('.dialog-x').onclick = () => dlg.close();
  dlg.addEventListener('close', () => dlg.remove());
  document.body.appendChild(dlg);
  dlg.showModal();
}

// One deck's Sync dialog: sync cards and decks from card-hub, publish this deck to card-hub (a read-only copy kept up
// to date), put its missing cards on the Want List, or export its list. Progress and results show in the dialog;
// `onChange` runs after a sync or publish finishes, if the page hasn't changed.
async function openSyncDialog(deckId, onChange) {
  const dlg = document.createElement('dialog');
  dlg.className = 'sync-dialog';
  dlg.innerHTML = `<button type="button" class="dialog-x" title="Close" aria-label="Close">×</button>
    <h2>Sync</h2>
    <div class="sync-action"><button class="sd-sync">Sync from card-hub</button>
      <span class="muted">Get your cards and decks from card-hub, then reload this deck.</span></div>
    <div class="sync-action"><label class="sd-publish-label"><input type="checkbox" class="sd-publish"> Publish</label>
      <span class="muted">Keep a read-only copy in card-hub, updated after each edit.</span></div>
    <div class="sync-action"><button class="sd-want">Want List</button>
      <span class="muted">Add the cards you don't own to your card-hub Want List.</span></div>
    <div class="sync-action"><a href="/api/decks/${deckId}/export" target="_blank"><button>Export list</button></a>
      <span class="muted">Open the deck as a text list, to copy or save.</span></div>
    <div class="sync-action"><a href="/api/decks/${deckId}/export?download=1"><button>Export file</button></a>
      <span class="muted">Save the deck as a file. Import deck on the Decks page reads it back.</span></div>
    <p class="sd-status sync-status"></p>`;
  const page = location.hash, syncBtn = dlg.querySelector('.sd-sync'), publish = dlg.querySelector('.sd-publish'),
    wantBtn = dlg.querySelector('.sd-want');
  const status = (text, cls = '') => { const el = dlg.querySelector('.sd-status'); el.textContent = text; el.className = `sd-status sync-status ${cls}`; };
  const changed = () => { if (location.hash === page) onChange?.(); };
  let started = false;
  // Keeps polling after the dialog closes, so the page still reloads when the sync ends
  const poll = (st) => {
    syncBtn.disabled = st.running;
    syncBtn.textContent = st.running ? 'Syncing…' : 'Sync from card-hub';
    if (st.running) {
      status(st.total ? `${st.phase}: ${st.done} / ${st.total}` : `${st.phase}…`);
      setTimeout(async () => poll(await api('/api/collection/sync')), 1000);
      return;
    }
    if (st.last) status(lastSyncText(st.last), st.last.ok ? 'ok' : 'bad');
    if (started) { started = false; changed(); }
  };
  syncBtn.onclick = async () => { started = true; poll(await api('/api/collection/sync', { method: 'POST' })); };
  const owned = (r) => `${r.owned_cards} card${r.owned_cards === 1 ? '' : 's'} from your collection` + (r.wanted_cards ? `, ${r.wanted_cards} you don't own` : '');
  publish.onchange = async () => {
    const on = publish.checked;
    publish.disabled = true;
    try {
      const r = await api(`/api/decks/${deckId}/publish`, { method: 'PUT', body: { on } });
      status(on ? `Published to card-hub: ${owned(r)}.` : 'No longer published. card-hub keeps the last copy.', 'ok');
      changed();
    } catch (err) {
      publish.checked = !on;
      status(`Not published: ${err.message}`, 'bad');
    } finally { publish.disabled = false; }
  };
  wantBtn.onclick = async () => {
    wantBtn.disabled = true; wantBtn.textContent = 'Adding…';
    try {
      const r = await api(`/api/decks/${deckId}/want-missing`, { method: 'POST' });
      status(r.moved ? `${r.moved} card${r.moved === 1 ? '' : 's'} added to your Want List.` : 'Nothing to add: the Want List already has them, or you own them all.', 'ok');
      changed();
    } catch (err) { status(`Not added: ${err.message}`, 'bad'); }
    finally { wantBtn.disabled = false; wantBtn.textContent = 'Want List'; }
  };
  dlg.querySelector('.dialog-x').onclick = () => dlg.close();
  dlg.addEventListener('close', () => dlg.remove());
  document.body.appendChild(dlg);
  dlg.showModal();
  api(`/api/decks/${deckId}`).then((d) => { publish.checked = !!d.publish; });
  poll(await api('/api/collection/sync'));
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

// This build's version (each repo's branch@commit, see build.py), added to every report so it says which code it was
let appVersion = '';
api('/api/version').then((v) => { appVersion = v.version; }).catch(() => {});
function withVersion(url) {
  try {
    const u = new URL(url);
    if (!appVersion || !u.searchParams.has('body') || u.searchParams.get('body').includes('App version:')) return url;
    u.searchParams.set('body', `${u.searchParams.get('body').replace(/\n*$/, '')}\n\nApp version: ${appVersion}\n`);
    return u.toString();
  } catch { return url; }
}
// a report link opened from anywhere gets the version at the moment it's clicked (links drawn before it had loaded too)
document.addEventListener('click', (e) => {
  const a = e.target.closest && e.target.closest('a.report-link');
  if (a) a.href = withVersion(a.href);
}, true);

// A move the game's plugin can't play all of yet carries a link to report it (filled in by the plugin; its words: report_label)
function reportLink(m) {
  return m.report ? `<a class="report-link" href="${esc(m.report)}" target="_blank" rel="noopener" title="Ask for it to be added">${esc(m.report_label || 'Report it')}</a>` : '';
}

function pickMapping({map: rowId, name, game, number, set}) {
  const dlg = document.createElement('dialog');
  dlg.className = 'match-dialog';
  const keep = number ? `Keep #${number}` : 'Keep your collection details';
  dlg.innerHTML = `<button type="button" class="dialog-x" title="Close" aria-label="Close">×</button>
    <h3>Match to a card</h3>
    <p class="muted">${esc([name, set, number && '#' + number].filter(Boolean).join(' · '))}</p>
    <p>Pick an equivalent printing. Your recorded number stays the same.</p>
    <form class="row">
      <label>Card name <input name="card" required value="${esc(name)}" size="18"></label>
      ${gameOf(game).attack_search ? '<label>Attack name <input name="attack" placeholder="Optional" size="18"></label>' : ''}
      <button class="primary">Search</button>
    </form>
    <div class="row match-pages">
      <button id="previous">Previous</button>
      <label>Page <select id="page"></select></label>
      <button id="next">Next</button>
      <span class="muted" role="status"></span>
    </div>
    <div class="results browse"></div>`;
  const form = dlg.querySelector('form'), grid = dlg.querySelector('.results');
  const previous = dlg.querySelector('#previous'), next = dlg.querySelector('#next');
  const page = dlg.querySelector('#page'), status = dlg.querySelector('[role=status]');
  const size = 12;
  let rows = [], request = 0, saving = false;
  function draw(index) {
    const start = index * size;
    page.value = String(index);
    previous.disabled = index <= 0;
    next.disabled = start + size >= rows.length;
    page.disabled = rows.length <= size;
    status.textContent = rows.length ? `${start + 1}–${Math.min(rows.length, start + size)} of ${rows.length}` : 'No matches.';
    grid.innerHTML = rows.slice(start, start + size).map(c => cardTile(c, 'pick')).join('');
    grid.scrollTop = 0;
  }
  previous.onclick = () => draw(Number(page.value) - 1);
  next.onclick = () => draw(Number(page.value) + 1);
  page.onchange = () => draw(Number(page.value));
  async function search() {
    const mine = ++request;
    const q = form.elements.card.value.trim();
    const attack = form.elements.attack?.value.trim() || '';
    rows = [];
    page.replaceChildren();
    draw(0);
    status.textContent = q ? 'Searching…' : 'Enter a card name.';
    if (!q) return;
    try {
      const found = await api(`/api/games/${encodeURIComponent(game)}/matches?` + new URLSearchParams({q, attack}));
      if (mine !== request || !dlg.open) return;
      rows = found;
      for (let i = 0; i < rows.length / size; i++) page.add(new Option(i + 1, i));
      draw(0);
    } catch (error) {
      if (mine === request) status.textContent = error.message;
    }
  }
  async function pick(id) {
    if (saving || !dlg.open) return;
    saving = true;
    try {
      await api(`/api/collection/${rowId}/mapping`, { method: 'PUT', body: { card_id: id } });
      dlg.close();
      renderCollection();
    } catch (error) {
      status.textContent = error.message;
      saving = false;
    }
  }
  form.onsubmit = event => { event.preventDefault(); search(); };
  grid.onclick = event => {
    const tile = event.target.closest('.card');
    if (!tile) return;
    if (event.target.closest('[data-action="pick"]')) return pick(tile.dataset.id);
    const list = rows.map(c => ({game, id: c.id}));
    showCard(game, tile.dataset.id, {
      list, chins: false, actions: item => [{id: item.id, label: 'Pick this printing', note: keep, primary: true}],
      onAction: pick,
    }).catch(error => { status.textContent = error.message; });
  };
  dlg.querySelector('.dialog-x').onclick = () => dlg.close();
  document.body.appendChild(dlg);
  dlg.addEventListener('close', () => dlg.remove());
  dlg.showModal();
  search();
}

// --- Settings ------------------------------------------------------------------------

async function renderSettings(focusGame) {
  const view = pageView();
  const [s, { plugins, unclaimed }, bk] = await Promise.all([api('/api/settings'), api('/api/plugins'), api('/api/backups').catch(() => [])]);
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
      <p class="muted">Not usable in decks until a plugin for their game is installed.</p></div>` : ''}
  </div>
  <div class="panel labs-settings" id="labsSettings"></div>
  <div class="panel" style="max-width:560px">
    <h2>card-hub connection</h2>
    <p class="muted">Token: card-hub → Settings → Personal API Token. URL: an address both this server and your browser reach (card-hub photos load from it), e.g. <code>http://192.168.1.20:8480</code>, not a container name.</p>
    <p><label>card-hub URL<br><input id="url" size="40" value="${esc(s.cardhub_url)}"></label></p>
    <p><label>API token<br><input id="token" size="40" type="password" placeholder="${s.cardhub_token_set ? 'Saved (hidden)' : 'Not set'}"></label></p>
    <p><label>Auto-sync cards
      <select id="cardhubAutoSync">
        <option value="off">Off</option>
        <option value="open">When the app opens</option>
        <option value="5">Every 5 minutes</option>
        <option value="15">Every 15 minutes</option>
        <option value="30">Every 30 minutes</option>
        <option value="60">Hourly</option>
        <option value="360">Every 6 hours</option>
        <option value="1440">Daily</option>
      </select>
    </label></p>
    <p class="muted">Timed sync runs with the tab closed. Card sync sends queued changes first. Import decks manually.</p>
    <div class="row"><button class="primary" id="save">Save</button><button id="test">Test connection</button></div>
    <p id="conn" class="sync-status">${s.cardhub_url && s.cardhub_token_set ? 'Checking connection…' : 'Not connected: set the URL and token.'}</p>
  </div>
  <div class="panel" style="max-width:560px;margin-top:12px">
    <h2>Backups</h2>
    <p class="muted">Daily, in <code>data/backups</code>; the last 14 are kept.</p>
    ${bk.length ? `<ul class="backups">${bk.map((b) => `<li><a href="/api/backups/${encodeURIComponent(b.name)}" download>${esc(b.name)}</a> <span class="muted">${(b.size / 1048576).toFixed(1)} MB</span></li>`).join('')}</ul>` : '<p class="muted">None yet.</p>'}
  </div>`;
  const panel = view.querySelector('#labsSettings');
  discoverySettings(panel).then(() => {
    if (location.hash === '#/settings/labs') panel.scrollIntoView({block:'center'});
  });
  const test = async () => {
    const el = view.querySelector('#conn');
    el.className = 'sync-status';
    el.textContent = 'Checking connection…';
    const r = await api('/api/settings/test', { method: 'POST' });
    el.className = `sync-status ${r.ok ? 'ok' : 'bad'}`;
    el.textContent = r.ok ? `✓ ${r.message}` : `✗ ${r.message}`;
  };
  const autoSync = view.querySelector('#cardhubAutoSync');
  autoSync.value = s.cardhub_auto_sync;
  view.querySelector('#test').onclick = test;
  view.querySelector('#save').onclick = async () => {
    await api('/api/settings', { method: 'PUT', body: {
      cardhub_url: view.querySelector('#url').value,
      cardhub_token: view.querySelector('#token').value || null,
      cardhub_auto_sync: autoSync.value,
    } });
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
    const m = hash.match(/^#\/deck\/(\d+)(?:\/card\/(.+))?/);
    if (m) await renderDeck(m[1], m[2] && decodeURIComponent(m[2]));
    else if (hash.startsWith('#/collection')) await renderCollection();
    else if (hash.startsWith('#/battle')) await renderBattle(Number(hash.match(/^#\/battle\/(\d+)/)?.[1]) || null);
    else if (hash === '#/labs') await renderLabs();
    else if (hash.startsWith('#/sync')) await renderSync();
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
const gamesReady = api('/api/games').then(games => { GAMES = games; }).catch(() => {});
document.addEventListener('DOMContentLoaded', () => gamesReady.then(route), { once: true });

// The nav badge: card - / + changes waiting for card-hub (it was down); red when card-hub refused one
async function refreshOutbox() {
  const rows = await api('/api/outbox').catch(() => []), b = document.getElementById('outboxBadge');
  b.hidden = !rows.length;
  b.textContent = `${rows.length} waiting`;
  b.classList.toggle('refused', rows.some((w) => w.error));
  return rows;
}

function showOutbox(rows) {
  const dlg = document.createElement('dialog');
  dlg.className = 'outbox-dialog';
  const draw = (rs) => {
    if (!rs.length) return dlg.close();
    dlg.innerHTML = `<h2>Waiting for card-hub</h2>
      <table class="outbox">${rs.map((w) => `<tr><td class="delta">${w.delta > 0 ? '+1' : '−1'}</td><td>${esc(w.name || w.card_id)}
        ${w.error ? `<div class="error-text">${esc(w.error)}</div>` : ''}</td><td class="muted">${esc(new Date(w.made_at.replace(' ', 'T') + 'Z').toLocaleString([], { hour: 'numeric', minute: '2-digit' }))}</td>
        <td><button type="button" class="danger" data-drop="${w.id}" title="Don't send this change">Drop</button></td></tr>`).join('')}</table>
      <div class="dialog-actions"><button type="button" class="primary" id="outboxSend">Send now</button></div>
      <button type="button" class="dialog-x" title="Close" aria-label="Close">×</button>`;
  };
  draw(rows);
  dlg.addEventListener('click', async (e) => {
    if (e.target.closest('.dialog-x')) return dlg.close();
    const d = e.target.closest('[data-drop]');
    if (d) return draw(await api(`/api/outbox/${d.dataset.drop}`, { method: 'DELETE' }));
    const send = e.target.closest('#outboxSend');
    if (!send) return;
    send.disabled = true;
    const r = await api('/api/outbox/send', { method: 'POST' }).catch((err) => { toast(err.message); return null; });
    if (r) {
      toast(r.rows.length ? `Sent ${r.sent}; ${r.rows.length} still waiting` : `Sent ${r.sent} to card-hub`);
      draw(r.rows);
    }
    send.disabled = false;
  });
  dlg.addEventListener('close', () => { dlg.remove(); refreshOutbox(); });
  document.body.appendChild(dlg);
  dlg.showModal();
}
document.getElementById('outboxBadge').onclick = async () => showOutbox(await refreshOutbox());
refreshOutbox();

// On open, card-hub's cards sync in the background; a toast only when cards came or went
(async () => {
  const s = await api('/api/settings').catch(() => null);
  if (!s?.cardhub_url || !s.cardhub_token_set || s.cardhub_auto_sync !== 'open') return;
  let st = await api('/api/collection/sync?what=cards', { method: 'POST' });
  while (st.running) {
    await new Promise((r) => setTimeout(r, 2000));
    st = await api('/api/collection/sync');
  }
  const r = st.last;
  refreshOutbox();
  if (r && !r.ok) toast(r.error);
  else if (r && (r.added || r.removed)) toast(`card-hub: ${[r.added && `${r.added} new`, r.removed && `${r.removed} gone`].filter(Boolean).join(', ')}`);
})().catch(() => {});
