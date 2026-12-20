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
    throw Object.assign(new Error(msg), { status: res.status });
  }
  const type = res.headers.get('content-type') || '';
  return type.includes('json') ? res.json() : res.text();
}

let GAMES = [];
const gameOf = (key) => GAMES.find((g) => g.key === key) || { key, label: key, sections: [], unpaid_label: "can't pay", variant_word: 'version', measure: 'points' };
const upFirst = (t) => t.charAt(0).toUpperCase() + t.slice(1);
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
      ${hist.length ? `<p class="muted">A copy is saved before each change. The changes listed are what happened after that copy.${any ? ` Tick Compare on versions to see their ${esc(upFirst(hist.find((v) => v.analysis).analysis.measure).toLowerCase())} by turn on one chart.` : ''}</p>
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
// itself, so only a click whose point lies outside the dialog's box closes it.
document.addEventListener('click', (e) => {
  if (!e.target.closest('.row-menu, .deck-row-more')) document.querySelectorAll('.row-menu').forEach((m) => m.remove());
  const d = e.target;
  if (!(d instanceof HTMLDialogElement) || !d.open) return;
  const r = d.getBoundingClientRect();
  if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) d.close();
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
    dlg.innerHTML = `${list.length > 1 ? `<div class="row card-steps">
        <button type="button" data-step="-1" title="Previous card (←)" ${at ? '' : 'disabled'}>‹</button>
        <span class="muted">${at + 1} of ${list.length}</span>
        <button type="button" data-step="1" title="Next card (→)" ${at < list.length - 1 ? '' : 'disabled'}>›</button></div>` : ''}
      ${c.image_large || c.image ? `<div class="card-img" style="background-image:url('${esc(c.image || c.image_large)}')">
        <img src="${esc(c.image_large || c.image)}" alt="${esc(c.name)}" onload="this.classList.add('loaded')"></div>` : ''}
      <h2>${esc(c.name)}</h2><p class="muted">${esc(c.subtitle)} · owned ${c.owned}</p>
      <div class="card-issues">${issueBars(c)}</div>
      ${(c.collection_gaps || []).map((m) => `<div class="card-issue error rule-cant-use">✖ ${esc(m)}</div>`).join('')}
      ${(c.leads_to || []).map((g) => `<p class="card-leads"><b>${esc(g.label)}:</b> ${g.cards.map((x) => x.owned
        ? `<a href="#" data-variants="${esc(x.name)}" title="The ${esc(gameOf(list[at].game).variant_word)}s of ${esc(x.name)} you own">${esc(x.name)}</a> <span class="muted">×${x.owned}</span>`
        : `<a href="#" class="unowned" data-variants="${esc(x.name)}" title="You own no ${esc(x.name)}; see its ${esc(gameOf(list[at].game).variant_word)}s">${esc(x.name)}</a> <span class="leads-none">×0</span>`).join(', ')}</p>`).join('')}
      ${(c.details || []).map(([h, t]) => `<p>${h ? `<b>${esc(h)}</b><br>` : ''}${esc(t)}</p>`).join('')}
      <div class="dialog-actions">${opts.buildAround
        ? '<button type="button" class="primary" id="buildAround" title="Make a new deck with this card in it and open it; the deck\'s checks then suggest what it needs">Build a deck around this</button>' : ''}${opts.onAdd
        ? `<span class="add-pair"><button type="button" class="primary" id="cardAdd" title="Add a copy to the deck; stays open to keep looking">Add</button>
           <button type="button" id="cardAddClose" title="Add a copy to the deck and close">Add and close</button></span>
           <div class="muted card-add-status">${inDeckText(c.id)}</div>` : ''}${gameOf(list[at].game).battles
        ? `<div class="card-trial"><button type="button" id="cardTrial" title="Swap it into one of your decks in place of each card in turn, and see which swap wins the most test battles">Trial in a deck</button></div>` : ''}</div>
      <button type="button" class="dialog-x" title="Close" aria-label="Close">×</button>`;
    if (list.length > 1) preload(i);
  }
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
    if (ev.target.closest('#cardTrial')) return showTrial(list[at].game, c).catch((err) => toast(err.message));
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
function showCardFrom(nodes, el, read, opts = {}) {
  nodes = [...nodes];
  const list = nodes.map(read), { game, id } = read(el);
  return showCard(game, id, list.length > 1 ? { ...opts, list, at: nodes.indexOf(el) } : opts);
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
    return [`Opening hand debug · ${new Date().toISOString()}`, `Deck: ${deckName || ''} (id ${deckId}, game ${game})`, summary,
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

// Trial a card in a deck: for each card in the deck, one copy is swapped out for this card and the deck plays N test
// battles against an opponent; the deck as it is plays the same N first. Each swap shows as a face-off (this card
// against the one it replaces) while its battles run, then a short win/lose animation, and its per-turn line joins
// the chart. At the end: the best swap, and whether it beat the deck as it is (a good addition) or not. The deck
// starts as the one whose page is open, the opponent as the last one used.
const TRIAL_PAIR_MS = 350, TRIAL_OUTCOME_MS = 800;   // a pair's least time on stage before and after its result
// The verdict: the best few swaps of the pass and the deck as it is, replayed on games none of them has played
const TRIAL_RECHECK = 3, TRIAL_RECHECK_GAMES = 200, TRIAL_RECHECK_SEED = 100000;
// A line of k cards needs k outs: only sets of k from the cards the deck misses least are tried
const TRIAL_LEAST = 6;
const choose = (n, k) => (k > n ? 0 : Array.from({ length: k }, (_, i) => (n - i) / (i + 1)).reduce((a, b) => a * b, 1));
function combinations(xs, k) {
  if (!k) return [[]];
  return xs.flatMap((x, i) => combinations(xs.slice(i + 1), k - 1).map((rest) => [x, ...rest]));
}

// The trial's per-turn chart: the deck as it is (dashed), every finished swap faintly (green better, red worse),
// and `cur` drawn on top
function trialChart(base, past, cur, W = 440) {
  const H = 210, L = 34, R = 10, T = 12, B = 24;
  const all = [base, ...past.map((p) => p.values), ...(cur ? [cur.values] : [])];
  const turns = Math.max(...all.map((v) => v.length), 2);
  const peak = Math.max(...all.flat(), 0);
  const step = [10, 20, 50, 100, 200, 500].find((st) => peak <= st * 4) || 1000;
  const top = Math.max(step, Math.ceil(peak / step) * step);
  const x = (i) => L + i * (W - L - R) / (turns - 1);
  const y = (v) => T + (H - T - B) * (1 - v / top);
  const pts = (vs) => vs.map((v, i) => `${x(i)},${y(v)}`).join(' ');
  const ticks = []; for (let v = 0; v <= top; v += step) ticks.push(v);
  return `<svg class="line-chart tr-chart" viewBox="0 0 ${W} ${H}">
    ${ticks.map((v) => `<line class="grid" x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"/><text class="axis" x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`).join('')}
    ${Array.from({ length: turns }, (_, i) => `<text class="axis" x="${x(i)}" y="${H - 6}" text-anchor="middle">T${i + 1}</text>`).join('')}
    ${past.map((p) => `<polyline class="tr-past ${p.cls}" points="${pts(p.values)}"/>`).join('')}
    <polyline class="tr-base" points="${pts(base)}"/>
    ${cur ? `<polyline class="tr-cur ${cur.cls || ''}" pathLength="1" points="${pts(cur.values)}"/>` : ''}
  </svg>`;
}

async function showTrial(game, card) {
  const decks = (await api('/api/decks')).filter((d) => d.game === game && d.card_count);
  if (!decks.length) throw new Error('Make a deck first: a trial swaps this card into one of your decks.');
  const here = Number(location.hash.match(/^#\/deck\/(\d+)/)?.[1]);
  const saved = JSON.parse(localStorage.getItem('battleDecks') || '[]');
  const first = (ids, not) => ids.find((x) => x !== not && decks.some((d) => d.id === x));
  const mine = first([here, saved[0], ...decks.map((d) => d.id)]);
  // The opponent: the last one picked here (first time: All), else the last one used on Battle
  const pickedOpp = localStorage.getItem('trialOpponent') || 'all';
  const opp = pickedOpp === 'all' ? 'all' : first([Number(pickedOpp), saved[1], saved[0], ...decks.map((d) => d.id)], mine) ?? mine;
  const options = (sel) => decks.map((d) => `<option value="${d.id}"${d.id === sel ? ' selected' : ''}>${esc(d.name)}</option>`).join('');
  const nameOf = (id) => decks.find((d) => d.id === id).name;
  const n0 = Number(localStorage.getItem('trialGames')) || 50;
  const img = (c, cls = '') => c.image ? `<img class="${cls}" src="${esc(c.image)}" alt="${esc(c.name)}">` : `<div class="noimg ${cls}">${esc(c.name)}</div>`;
  // Cards as a stack, the last on top and the others peeking out above it (a line: the picked card on top)
  const stack = (cs) => (cs.length === 1 ? img(cs[0]) : `<div class="tr-stack" style="--n:${cs.length}">${cs.map((c, i) => `<div class="tr-stack-card" style="--i:${cs.length - 1 - i}">${img(c)}</div>`).join('')}</div>`);
  const dlg = document.createElement('dialog');
  dlg.className = 'trial-dialog';
  dlg.innerHTML = `<h2>Trial ${esc(card.name)}</h2>
    <div class="trial-setup">
      <p class="muted">Each card in the deck, in turn, has one copy swapped out for ${esc(card.name)}, and the deck plays test battles against the opponent. The deck as it is plays the same battles first, to compare.</p>
      <div class="trial-form">
        <label>Deck <select id="trDeck">${options(mine)}</select></label>
        <label>Opponent <select id="trOpp"><option value="all"${opp === 'all' ? ' selected' : ''} title="Every other deck whose checks pass, one per game in turn, starting over as needed">All decks that pass their checks</option>${options(opp)}</select></label>
        <label class="tr-line-opt" hidden><input type="checkbox" id="trLine" checked> Bring its line: <span></span></label>
        <label>Games per swap <input type="range" id="trN" min="2" max="100" value="${n0}"> <b id="trNOut">${n0}</b>
          <span class="muted">(more games: surer, but slower)</span></label>
      </div>
      <p class="muted tr-line-help" hidden></p>
      <div class="dialog-actions"><button type="button" class="primary" id="trRun">Run trial</button></div>
    </div>
    <div class="trial-out"></div>
    <button type="button" class="dialog-x" title="Close" aria-label="Close">×</button>`;
  document.body.appendChild(dlg);
  const $ = (sel) => dlg.querySelector(sel);
  let run = 0;     // the running trial; closing or rerunning stops the older one
  dlg.addEventListener('close', () => { run++; dlg.remove(); });
  $('.dialog-x').onclick = () => dlg.close();
  $('#trN').oninput = () => { $('#trNOut').textContent = $('#trN').value; };
  const score = (r) => r.wins[0] + r.draws / 2;
  const record = (r) => `won ${r.wins[0]} of ${r.n}${r.draws ? ` (${r.draws} drawn)` : ''}`;
  const signed = (d) => (d > 0 ? `+${d}` : d === 0 ? '±0' : `−${-d}`);
  const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));
  // A card that needs others first (a line) brings them in: the setup offers it, ticked
  let line = [card];
  const showLine = async () => {
    const deckNow = Number($('#trDeck').value);
    try { line = await api(`/api/decks/${deckNow}/trial-line?card_id=${encodeURIComponent(card.id)}`); } catch { line = [card]; }
    if (deckNow !== Number($('#trDeck').value)) return;
    const opt = $('.tr-line-opt');
    opt.hidden = line.length < 2;
    opt.querySelector('span').textContent = line.map((c) => c.name).join(' → ');
    $('.tr-line-help').hidden = line.length < 2;
    $('.tr-line-help').textContent = `With its line, ${line.length} cards go in, so ${line.length} come out: first each deck card is taken out alone, to find the ${TRIAL_LEAST} the deck misses least; then the line goes in for each ${line.length === 2 ? 'pair' : `set of ${line.length}`} of those.`;
  };
  $('#trDeck').addEventListener('change', showLine);
  showLine();
  $('#trRun').onclick = async () => {
    const mineRun = ++run, deck = Number($('#trDeck').value), all = $('#trOpp').value === 'all', n = Number($('#trN').value);
    const opponent = all ? 'all' : Number($('#trOpp').value);
    const ins = line.length > 1 && $('#trLine').checked ? line : [card];
    let oppIds = null;   // with All: the decks the deck as it is played, so every swap plays the same ones
    const live = () => mineRun === run;
    localStorage.setItem('trialGames', n);
    localStorage.setItem('trialOpponent', opponent);
    const out = $('.trial-out');
    $('.trial-setup').hidden = true;
    // Cards by name, a name twice (two printings) as "2× name"
    const counted = (cs) => Object.entries(cs.reduce((m, c) => ({ ...m, [c.name]: (m[c.name] || 0) + 1 }), {}));
    const names = (cs) => counted(cs).map(([nm, q]) => (q > 1 ? `${q}× ${nm}` : nm)).join(' + ');
    out.innerHTML = `<div class="tr-head muted">${esc(nameOf(deck))} against ${all ? 'every deck that passes its checks' : esc(nameOf(opponent))} · ${n} games per swap</div>
      <div class="tr-arena">
        <div class="tr-faceoff">
          <div class="tr-card tr-in">${stack(ins)}<div class="tr-label">In: <b>${esc(names(ins))}</b></div></div>
          <div class="tr-vs busy">VS<div class="tr-badge"></div></div>
          <div class="tr-card tr-out"><div class="noimg tr-asis">${esc(nameOf(deck))}<br>as it is</div><div class="tr-label">&nbsp;</div></div>
        </div>
        <div class="tr-chart-box"><div class="tr-chart-title muted">${esc(upFirst(gameOf(game).measure || 'points'))} on each of your turns</div><div class="tr-chart-slot"></div>
          <div class="compare-legend"><span><i class="tr-key-base"></i>Deck as it is</span><span><i class="tr-key-cur"></i><span class="tr-cur-label">This swap</span></span></div></div>
      </div>
      <div class="row tr-tally"><span class="tr-status muted">Playing the deck as it is…</span><span class="spacer"></span><button type="button" id="trSkip" hidden>Skip to result</button></div>
      <div class="tr-tiles"></div><div class="tr-result"></div>`;
    // A swap: {outs: [deck cards, one copy each], ins: [cards]}; null = the deck as it is
    const go = (sw, games = n, seed = 0) => api(`/api/decks/${deck}/trial`, { method: 'POST',
      body: { card_id: card.id, opponent: all ? null : opponent, opponents: oppIds, n: games, seed,
              ...(sw ? { outs: sw.outs.map((c) => c.id), ins: sw.ins.map((c) => c.id) } : {}) } });
    const chart = (past, cur) => { out.querySelector('.tr-chart-slot').innerHTML = trialChart(base.by_turn, past, cur); };
    const outText = (cs) => counted(cs).map(([nm, q]) => `${['', 'one', 'two', 'three', 'four'][q] || q} ${esc(nm)}`).join(' and ');
    let base, skip = false;
    try {
      const t0 = performance.now();
      base = await go(null);
      if (!live()) return;
      const msPerGame = (performance.now() - t0) / n;
      if (all) {
        oppIds = base.opponents.map((o) => o.id);
        const opps = base.opponents.map((o) => o.name);
        out.querySelector('.tr-head').textContent = `${nameOf(deck)} against ${opps.length === 1 ? opps[0] : `${opps.length} decks in turn (${opps.join(', ')})`} · ${n} games per swap`
          + (n < opps.length ? ` · only the first ${n} get a game; more games per swap reach them all` : '');
      }
      chart([], null);
      const swaps = base.swaps.filter((sw) => !ins.some((c) => c.id === sw.id));
      if (!swaps.length) { out.querySelector('.tr-status').textContent = 'The deck has no other cards to swap out.'; return; }
      const k = ins.length, combos = k > 1 ? choose(Math.min(TRIAL_LEAST, swaps.length), k) : 0;
      const games = (swaps.length + combos) * n + (TRIAL_RECHECK + 1) * TRIAL_RECHECK_GAMES;
      const mins = Math.max(1, Math.round(games * msPerGame / 60000));
      out.querySelector('.tr-head').textContent += ` · about ${mins} min in all`;
      const skipBtn = out.querySelector('#trSkip');
      skipBtn.hidden = false;
      skipBtn.onclick = () => { skip = true; skipBtn.disabled = true; };
      const inCard = out.querySelector('.tr-in'), outCard = out.querySelector('.tr-out'), vs = out.querySelector('.tr-vs');
      const badge = out.querySelector('.tr-badge'), status = out.querySelector('.tr-status'), tiles = out.querySelector('.tr-tiles');
      let past = [];
      // One pass: each swap on stage in turn while its battles run one after another in the background
      const pass = async (list, phase, worded) => {
        let chain = Promise.resolve();
        const pending = list.map((sw) => (chain = chain.then(() => (live() ? go(sw) : null))));
        pending.forEach((pr) => pr.catch(() => {}));
        const done = [];
        let better = 0, worse = 0;
        past = []; chart(past, null);
        // Every swap of the pass waits as a stencil, so the row fills in like a progress bar
        tiles.innerHTML = list.map((sw) => `<div class="tr-tile stencil">${stack(sw.outs)}</div>`).join('');
        const tally = (i) => `${phase}${i} of ${list.length} · ${worded(better, worse)}`;
        for (const [i, sw] of list.entries()) {
          if (!live()) return null;
          const t1 = performance.now();
          if (!skip) {
            inCard.className = 'tr-card tr-in';
            inCard.innerHTML = sw.ins.length ? `${stack(sw.ins)}<div class="tr-label">In: <b>${esc(names(sw.ins))}</b></div>`
              : `<div class="noimg tr-asis">Nothing in<br>(1 card short)</div><div class="tr-label">&nbsp;</div>`;
            outCard.className = 'tr-card tr-out tr-enter';
            outCard.innerHTML = `${stack(sw.outs)}<div class="tr-label">Out: <b>${esc(names(sw.outs))}</b>${sw.outs.length === 1 && sw.outs[0].qty > 1 ? ` <span class="muted">(1 of ${sw.outs[0].qty})</span>` : ''}</div>`;
            vs.classList.add('busy');
            badge.className = 'tr-badge'; badge.textContent = '';
            out.querySelector('.tr-cur-label').textContent = sw.ins.length ? `In ${names(sw.ins)}, out ${names(sw.outs)}` : `Without ${names(sw.outs)}`;
          }
          status.textContent = tally(i + 1);
          const r = await pending[i];
          if (!live()) return null;
          const d = score(r) - score(base), cls = d > 0 ? 'good' : d < 0 ? 'bad' : 'even';
          done.push({ ...sw, r });
          if (d > 0) better++; else if (d < 0) worse++;
          // The tally and the tile change with the reveal, not before it
          const reveal = () => {
            status.textContent = tally(i + 1);
            tiles.children[i].outerHTML = (`<div class="tr-tile ${cls}" title=""${sw.ins.length ? '' : 'Without '}${esc(names(sw.outs))}: ${record(r)} (${signed(d)} against the deck as it is)">${stack(sw.outs)}<b>${signed(d)}</b></div>`);
          };
          if (skip) { reveal(); past.push({ values: r.by_turn, cls }); continue; }
          await sleep(Math.max(0, TRIAL_PAIR_MS - (performance.now() - t1)));
          if (!live()) return null;
          reveal();
          vs.classList.remove('busy');
          chart(past, { values: r.by_turn, cls });
          past.push({ values: r.by_turn, cls });
          inCard.classList.add(d > 0 ? 'win' : d < 0 ? 'lose' : 'tie');
          outCard.classList.remove('tr-enter');
          outCard.classList.add(d > 0 ? 'lose' : d < 0 ? 'win' : 'tie');
          badge.className = `tr-badge ${cls}`;
          badge.textContent = `${signed(d)} win${Math.abs(d) === 1 ? '' : 's'}`;
          await sleep(TRIAL_OUTCOME_MS);
        }
        return { done, better, worse };
      };
      const byScore = (a, b) => score(b.r) - score(a.r) || a.r.avg_turns - b.r.avg_turns;
      let results, summary, least = '';
      if (k === 1) {
        const p1 = await pass(swaps.map((sw) => ({ outs: [sw], ins })), 'Swap ', (b, w) => `${b} better · ${w} worse`);
        if (!p1) return;
        results = p1.done;
        summary = `${swaps.length} swaps · ${p1.better} better · ${p1.worse} worse than the deck as it is (${record(base)})`;
      } else {
        // Every set of k outs would be thousands of swaps: only the cards the deck misses least come out
        const p1 = await pass(swaps.map((sw) => ({ outs: [sw], ins: [] })), '1 of 3 · Each card out alone · ',
          (b, w) => `${b} did better without it · ${w} worse`);
        if (!p1) return;
        const cands = p1.done.sort(byScore).slice(0, TRIAL_LEAST);
        least = `<p class="muted">Missed least (each taken out alone): ${cands.map((x) => `${esc(x.outs[0].name)} ${signed(score(x.r) - score(base))}`).join(' · ')}.</p>`;
        const sets = combinations(cands.map((x) => x.outs[0]), k);
        if (!sets.length) { status.textContent = `The deck has fewer than ${k} other cards to take out.`; skipBtn.hidden = true; return; }
        const p2 = await pass(sets.map((outs) => ({ outs, ins })), `2 of 3 · ${names(ins)} in, ${k} of those out · `,
          (b, w) => `${b} better · ${w} worse`);
        if (!p2) return;
        results = p2.done;
        summary = `${sets.length} swaps of ${names(ins)} for ${k} of the ${cands.length} cards missed least · ${p2.better} better · ${p2.worse} worse than the deck as it is (${record(base)})`;
      }
      if (!live()) return;
      skipBtn.hidden = true;
      results.sort(byScore);
      // The best of many swaps is partly the luckiest: the verdict replays the best few on fresh games
      const top = results.slice(0, TRIAL_RECHECK);
      const rechecks = top.length + 1;
      const asIs = { outs: [{ name: 'As it is' }], ins: [] };
      const queue = [asIs, ...top];
      tiles.innerHTML = queue.map((x) => `<div class="tr-tile stencil">${x === asIs ? '<div class="noimg">As it is</div>' : stack(x.outs)}</div>`).join('');
      out.querySelector('.tr-tally').insertAdjacentHTML('afterend', '<div class="tr-progress"><i></i></div>');
      const bar = out.querySelector('.tr-progress i');
      // Each recheck's bar runs over its estimated time (from how fast the first games went), stopping short of full
      const recheck = (i) => {
        const x = queue[i - 1];
        status.textContent = `${k > 1 ? '3 of 3 · ' : ''}Rechecking the ${top.length === 1 ? 'swap' : `${top.length} best swaps`} and the deck as it is on ${TRIAL_RECHECK_GAMES} new games each · ${i} of ${rechecks}: ${x === asIs ? 'the deck as it is' : `out ${names(x.outs)}`}…`;
        outCard.className = 'tr-card tr-out tr-enter';
        outCard.innerHTML = x === asIs ? `<div class="noimg tr-asis">${esc(nameOf(deck))}<br>as it is</div><div class="tr-label">&nbsp;</div>`
          : `${stack(x.outs)}<div class="tr-label">Out: <b>${esc(names(x.outs))}</b></div>`;
        bar.style.transition = 'none'; bar.style.width = '0';
        void bar.offsetWidth;
        bar.style.transition = `width ${Math.round(msPerGame * TRIAL_RECHECK_GAMES)}ms linear`; bar.style.width = '92%';
      };
      const filled = (i, r) => {
        const d = i ? score(r) - score(base2) : 0, cls = !i ? 'even' : d > 0 ? 'good' : d < 0 ? 'bad' : 'even';
        const x = queue[i];
        tiles.children[i].outerHTML = `<div class="tr-tile ${cls}" title="${x === asIs ? 'The deck as it is' : `Out ${esc(names(x.outs))}`}: ${record(r)} of ${TRIAL_RECHECK_GAMES} new games">${x === asIs ? '<div class="noimg">As it is</div>' : stack(x.outs)}<b>${r.wins[0]}</b></div>`;
      };
      inCard.className = 'tr-card tr-in';
      inCard.innerHTML = `${stack(ins)}<div class="tr-label">In: <b>${esc(names(ins))}</b></div>`;
      vs.classList.add('busy');
      badge.className = 'tr-badge'; badge.textContent = '';
      out.querySelector('.tr-cur-label').textContent = 'This swap';
      const fresh = (sw) => go(sw, TRIAL_RECHECK_GAMES, TRIAL_RECHECK_SEED);
      recheck(1);
      const base2 = await fresh(null);
      if (!live()) return;
      filled(0, base2);
      for (const [i, x] of top.entries()) { recheck(i + 2); x.r2 = await fresh(x); if (!live()) return; filled(i + 1, x.r2); }
      out.querySelector('.tr-progress').remove();
      top.sort((a, b) => score(b.r2) - score(a.r2) || a.r2.avg_turns - b.r2.avg_turns);
      const best = top[0], diff = score(best.r2) - score(base2), N = TRIAL_RECHECK_GAMES;
      // About two standard deviations of the gap between two runs of N even games: closer than that can be luck
      const band = Math.round(1.4 * Math.sqrt(N));
      const call = diff > band ? 'good' : diff < -band ? 'bad' : 'even';
      // The stage ends on the best swap
      vs.classList.remove('busy');
      outCard.className = `tr-card tr-out ${call === 'good' ? 'lose' : call === 'bad' ? 'win' : 'tie'}`;
      outCard.innerHTML = `${stack(best.outs)}<div class="tr-label">Best swap: out <b>${esc(names(best.outs))}</b></div>`;
      inCard.className = `tr-card tr-in ${call === 'good' ? 'win' : call === 'bad' ? 'lose' : 'tie'}`;
      badge.className = `tr-badge ${call}`;
      badge.textContent = `${signed(diff)} win${Math.abs(diff) === 1 ? '' : 's'}`;
      badge.title = `Out of ${N} new games each`;
      out.querySelector('.tr-cur-label').textContent = `Best: in ${names(ins)}, out ${names(best.outs)}`;
      chart(past, { values: best.r2.by_turn, cls: 'best' });
      out.querySelector('.tr-chart-slot').insertAdjacentHTML('beforeend',
        `<div class="tr-stamp ${call}">${{ good: 'Good swap', bad: 'Bad swap', even: 'Inconclusive' }[call]}</div>`);
      status.textContent = summary;
      const what = esc(names(ins)), place = outText(best.outs);
      const verdict = call === 'good'
        ? `<p class="trial-verdict good">✔ Good addition: in place of ${place}, ${what} ${record(best.r2)} new games; the deck as it is ${record(base2)}.</p>`
        : call === 'bad'
          ? `<p class="trial-verdict bad">✖ Bad addition: even the best swap, in place of ${place}, ${record(best.r2)} new games; the deck as it is ${record(base2)}.</p>`
          : `<p class="trial-verdict even">Inconclusive: the best swap, in place of ${place}, ${record(best.r2)} new games and the deck as it is ${record(base2)}: a gap of ${band} or fewer in ${N} games can be luck.</p>`;
      const rechecked = top.length > 1
        ? `<p class="muted">Rechecked on ${N} new games each: ${top.map((x) => `out ${esc(names(x.outs))} ${x.r2.wins[0]}`).join(' · ')} · as it is ${base2.wins[0]}.</p>` : '';
      // The pass as a whole: what a swap does to the deck on average, whichever cards it replaces
      const mean = results.reduce((t, x) => t + score(x.r), 0) / results.length;
      const avg = `<p class="muted">Averaged over all ${results.length} swaps, the deck won ${mean.toFixed(1)} of ${n} (${signed(Math.round((mean - score(base)) * 10) / 10)} against the deck as it is).</p>`;
      // A card that never gets played can only take a slot: its "wins" are the rest of the deck's
      const gamesAll = results.length * n;
      const never = ins.filter((c) => !results.some((x) => (x.r.played_in || {})[c.id]));
      const rare = ins.filter((c) => !never.includes(c) && ((best.r2.played_in || {})[c.id] || 0) < N / 10);
      const warn = (never.length
        ? `<p class="trial-warn">⚠ ${esc(names(never))} ${never.length === 1 ? 'was' : 'were'} never played in any of the ${gamesAll} games: never came into play or used, so any gain is the rest of the deck's luck.</p>` : '')
        + (rare.length
          ? `<p class="trial-warn">⚠ Played in only ${rare.map((c) => `${(best.r2.played_in || {})[c.id] || 0} (${esc(c.name)})`).join(', ')} of the ${N} new games of the best swap.</p>` : '');
      const played = (x) => ins.map((c) => (x.r.played_in || {})[c.id] || 0).join('/');
      const row = (x) => `<li><span>Out ${esc(names(x.outs))}</span><span>${x.r.wins[0]}/${x.r.n}${x.r.draws ? ` +${x.r.draws} drawn` : ''}</span><span class="muted" title="Games in which ${esc(names(ins))} ${ins.length === 1 ? 'was' : 'were each'} played">played ${played(x)}</span>
        <span class="${score(x.r) > score(base) ? 'trial-up' : score(x.r) < score(base) ? 'trial-down' : 'muted'}">${signed(score(x.r) - score(base))}</span></li>`;
      // With several opponents: how the best swap did against each, next to the deck as it is
      const each = base.opponents && base.opponents.length > 1
        ? `<p class="muted tr-each">Against each: ${base.opponents.map((o, j) => `${esc(o.name)} ${best.r2.per_opponent[j][0]}/${best.r2.per_opponent[j][1]} <span class="${best.r2.per_opponent[j][0] > base2.per_opponent[j][0] ? 'trial-up' : best.r2.per_opponent[j][0] < base2.per_opponent[j][0] ? 'trial-down' : ''}">(as it is ${base2.per_opponent[j][0]})</span>`).join(' · ')}</p>` : '';
      out.querySelector('.tr-result').innerHTML = `${warn}${verdict}${each}${rechecked}${avg}${least}
        <details class="trial-all"><summary>Every swap, best first</summary><ol class="trial-list">${results.map(row).join('')}</ol></details>
        <div class="dialog-actions"><button type="button" id="trAgain">Change and run again</button></div>`;
      out.querySelector('#trAgain').onclick = () => { run++; out.innerHTML = ''; $('.trial-setup').hidden = false; };
    } catch (err) {
      if (!live()) return;
      out.insertAdjacentHTML('beforeend', `<p class="muted">${esc(err.message)}</p>`);
      $('.trial-setup').hidden = false;
    }
  };
  dlg.showModal();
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

// The ⋯ button fills its row's height; CSS aspect-ratio doesn't size a stretched flex item, so match the width here
// (capped, so a row wrapped tall on a narrow screen doesn't give up its width to the button)
function squareRowMenus() {
  const buttons = [...document.querySelectorAll('.deck-row-more')];
  buttons.forEach((b) => { b.style.width = ''; });
  buttons.map((b) => [b, Math.min(b.offsetHeight, 64)]).forEach(([b, w]) => { b.style.width = `${w}px`; });
}
window.addEventListener('resize', squareRowMenus);

async function renderDecks() {
  const decks = await api('/api/decks');
  view.innerHTML = `
    ${GAMES.length ? '' : '<p class="unresolved">No game plugins are installed. See the README for how to add one.</p>'}
    <div class="row"><input id="newName" placeholder="New deck name">
      <select id="newGame" ${GAMES.length > 1 ? '' : 'hidden'}>${GAMES.map((g) => `<option value="${esc(g.key)}">${esc(g.label)}</option>`).join('')}</select>
      <button class="primary" id="create" ${GAMES.length ? '' : 'disabled'}>Create deck</button></div>
    <div class="deck-list">${decks.map((d) => `
      <div class="deck-row${d.status === 'draft' ? ' draft' : ''}" data-id="${d.id}" data-game="${esc(d.game)}"><div class="deck-row-name"><b>${esc(d.name)}</b><div class="muted deck-meta">${[gameOf(d.game).label, `${d.card_count} card${d.card_count === 1 ? '' : 's'}`, ...(d.source === 'cardhub' ? ['from card-hub'] : []), ...(d.status === 'draft' ? ['Draft'] : [])]
        .map((t) => `<span>${esc(t)}</span>`).join(' · ')}</div></div><div class="deck-row-checks"></div><div class="deck-row-cell">${analysisCell(d.analysis, gameOf(d.game))}</div>
        <button class="deck-row-more" title="More" aria-label="More">⋯</button></div>`).join('')
    || '<p class="muted">No decks yet.</p>'}</div>`;
  view.querySelector('#create').onclick = async () => {
    const name = view.querySelector('#newName').value.trim() || 'Untitled deck';
    const { id } = await api('/api/decks', { method: 'POST', body: { name, game: view.querySelector('#newGame').value } });
    location.hash = `#/deck/${id}`;
  };
  view.querySelectorAll('.deck-list .deck-row').forEach((p) => { p.onclick = (e) => { if (!e.target.closest('.deck-row-more, .row-menu') && !document.querySelector('.row-menu')) location.hash = `#/deck/${p.dataset.id}`; }; });
  squareRowMenus();
  // Each row's error and warning counts from its checks, filled in as they come back
  view.querySelectorAll('.deck-list .deck-row').forEach(async (row) => {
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
      menu.innerHTML = `<button data-do="analyze" title="${esc(aboutByTurn(g))}">Analyze ${esc(byTurn(g).toLowerCase())}</button>
        ${g.battles ? '<button data-do="battle" title="Play a test battle with this deck">Battle</button>' : ''}<button data-do="sync">Sync</button>
        <button data-do="status" title="Only active decks count as using your copies of a card">${draft ? 'Mark active' : 'Mark as draft'}</button>`;
      row.appendChild(menu);
      menu.onclick = async (e) => {
        const what = e.target.dataset.do;
        if (!what) return;
        menu.remove();
        if (what === 'sync') return openSyncDialog(id, renderDecks);
        if (what === 'battle') { location.hash = `#/battle/${id}`; return; }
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

// --- Deck page ---------------------------------------------------------------------

// `openCard`: a card id whose popup opens once the deck is shown (a "See it in" link from another deck)
async function renderDeck(id, openCard) {
  view.innerHTML = `
    <div class="deck-page">
      <section>
        <div class="deck-header">
          <h2 id="deckTitle"></h2>
          <span class="muted" id="deckMeta"></span>
          <select id="deckStatus" title="Only active decks count as using your copies of a card; a draft counts only while you're looking at it">
            <option value="active">Active</option><option value="draft">Draft</option></select>
          <span class="spacer"></span>
          <button id="syncMenu" title="Sync from or push to card-hub, or export the list">Sync</button>
          <button id="drawHand" title="Shuffle and draw a random opening hand">Draw hand</button>
          <button id="battle" title="Play a test battle with this deck" hidden>Battle</button>
          <button class="primary" id="edit">Edit deck</button>
          <button id="discard" title="Put the cards back as they were when you clicked Edit deck" hidden>Discard changes</button>
          <button id="rename">Rename</button>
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
      </section>
      <aside class="panel deck-rules">
        <div id="tallies" class="deck-tallies"></div>
        <h3>Checks <span id="status" class="status"></span></h3>
        <ul class="issues" id="issues"></ul>
        <div id="analysis"></div>
      </aside>
    </div>`;

  let deck, flagged = {}, short = {}, cardIssues = {};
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
  }

  // The filter hides (rather than re-draws) cards whose name lacks a typed word, so their images stay loaded;
  // a section left with none hides, and its count is of the cards still shown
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
  }

  async function refresh() {
    deck = await api(`/api/decks/${id}`);
    const sec = view.querySelector('#section');
    if (sec.options.length === 1) sec.insertAdjacentHTML('beforeend', gameOf(deck.game).sections.map((x) => `<option value="${esc(x.key)}">${esc(x.label)}</option>`).join(''));
    view.querySelector('#deckTitle').textContent = deck.name;
    view.querySelector('#deckStatus').value = deck.status === 'draft' ? 'draft' : 'active';
    const total = deck.cards.reduce((n, c) => n + c.quantity, 0);
    view.querySelector('#battle').hidden = !gameOf(deck.game).battles;
    view.querySelector('#deckMeta').textContent = `${total} cards · ${gameOf(deck.game).label}${deck.source === 'cardhub' ? ' · from card-hub' : ''}`;
    const note = view.querySelector('#importNote');
    const lines = [];
    if (deck.source === 'cardhub') lines.push('Imported from card-hub: the next sync replaces this deck with the card-hub version, so edits made here are lost.');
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
    flagged = {}; short = {}; cardIssues = {};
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
    view.querySelector('#issues').innerHTML = v.issues.map((i) => `<li class="${i.level} rule-${esc(i.rule)}" data-cards="${esc(i.cards.join(' '))}">${esc(i.message)}${usesList(i)}</li>`).join('')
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
    const t = e.target.closest('[data-action],[data-inc],[data-dec],[data-suggest],#suggestToggle,[data-card],.card img');
    if (!t) return;
    if (t.dataset.action === 'add') setQty(t.dataset.id, qtyOf(t.dataset.id) + 1);
    else if (t.dataset.inc) addEach(t.dataset.inc.split(' '));
    else if (t.dataset.dec) setQty(t.dataset.dec, qtyOf(t.dataset.dec) - 1);
    // A card's popup steps through the list it was opened from: suggestions, the deck, or search results
    else if (t.dataset.suggest) showCardFrom(view.querySelectorAll('#suggestions [data-suggest]'), t, (x) => ({ game: deck.game, id: x.dataset.suggest }),
      { inDeck: qtyOf, issuesFor: suggestionBar, onAdd: async (cid) => { await addEach(suggestions[cid]?.line.map((c) => c.card_id) || [cid]); return qtyOf(cid); } });
    else if (t.id === 'suggestToggle') { showAllSuggestions = !showAllSuggestions; fitSuggestions(); }
    else if (t.dataset.card) showDeckCard(t);
    else if (t.matches('.card img')) showCardFrom(view.querySelectorAll('#results .card'), t.closest('.card'), (x) => ({ game: deck.game, id: x.dataset.id }),
      { inDeck: qtyOf, issuesFor: resultIssues, onAdd: async (cid) => { await setQty(cid, qtyOf(cid) + 1); return qtyOf(cid); } });
  });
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
  view.querySelector('#rename').onclick = async () => {
    const name = prompt('Deck name', deck.name);
    if (!name || name === deck.name) return;
    await api(`/api/decks/${id}`, { method: 'PUT', body: { name, notes: deck.notes } });
    await refresh();
  };
  view.querySelector('#delete').onclick = async () => {
    if (!confirm(deck.source === 'cardhub'
      ? `Delete "${deck.name}" here?\n\nIts card-hub copy stays, and syncs won't bring it back. Earlier versions in History go too.`
      : `Delete "${deck.name}"? Earlier versions in History go too.`)) return;
    await api(`/api/decks/${id}`, { method: 'DELETE' });
    location.hash = '#/decks';
  };
  view.querySelector('#deckFilter').oninput = filterCards;
  function showDeckCard(t) {
    showCardFrom(view.querySelectorAll('#deckCards [data-card]:not([hidden])'), t, (x) => ({ game: deck.game, id: x.dataset.card }), { issuesFor: (cid) => cardIssues[cid] });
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
  view.innerHTML = '<p class="muted">Loading collection…</p>';
  const rows = await api('/api/collection');
  const unresolved = rows.filter((r) => !r.card_id && r.game);
  const browsing = !location.hash.startsWith('#/collection/rows');
  const tabs = `<span class="view-tabs"><a href="#/collection" class="${browsing ? 'active' : ''}">Browse</a>
    <a href="#/collection/rows" class="${browsing ? '' : 'active'}">Rows</a></span>`;
  if (browsing) return renderBrowse(rows, unresolved, tabs);
  view.innerHTML = `
    <div class="row">${tabs}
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
  const links = view.querySelectorAll('[data-show]');
  links.forEach((a) => { a.onclick = (e) => { e.preventDefault(); showCardFrom(links, a, (x) => ({ game: x.dataset.game, id: x.dataset.show })); }; });
  view.querySelectorAll('[data-map]').forEach((b) => { b.onclick = () => pickMapping(b.dataset.map, b.dataset.name, b.dataset.game); });
}

// The owned, matched cards one tile per card (copies across rows added up), filtered by name and
// section. Clicking a card opens it with "Build a deck around this".
async function renderBrowse(rows, unresolved, tabs) {
  const byKey = new Map();
  for (const r of rows) {
    if (!r.card || r.status === 'wanted') continue;
    const k = `${r.game}|${r.card_id}`;
    const e = byKey.get(k) || { game: r.game, card: r.card, qty: 0 };
    e.qty += r.quantity;
    byKey.set(k, e);
  }
  const sectionOrder = (e) => gameOf(e.game).sections.findIndex((x) => x.key === e.card.section);
  const cards = [...byKey.values()].sort((a, b) => a.game.localeCompare(b.game) || sectionOrder(a) - sectionOrder(b)
    || a.card.name.localeCompare(b.card.name) || a.card.id.localeCompare(b.card.id));
  const games = [...new Set(cards.map((e) => e.game))];
  const sections = games.flatMap((g) => gameOf(g).sections.map((x) => ({ value: `${g}|${x.key}`, label: games.length > 1 ? `${gameOf(g).label}: ${x.label}` : x.label })));
  view.innerHTML = `
    <div class="row">${tabs}
      <input id="bq" placeholder="Filter by name" size="24">
      <select id="bsec"><option value="">All cards</option>${sections.map((x) => `<option value="${esc(x.value)}">${esc(x.label)}</option>`).join('')}</select>
      <span class="muted" id="bcount"></span>
      ${unresolved.length ? `<a class="unresolved" href="#/collection/rows">${unresolved.length} unmatched rows not shown</a>` : ''}
    </div>
    <p class="muted">Click a card to see it and start a deck around it.</p>
    <div class="results browse" id="bgrid"></div>`;
  const grid = view.querySelector('#bgrid'), q = view.querySelector('#bq'), sec = view.querySelector('#bsec');
  const draw = () => {
    const words = q.value.toLowerCase().split(/\s+/).filter(Boolean);
    const shown = cards.filter((e) => (!sec.value || sec.value === `${e.game}|${e.card.section}`)
      && words.every((w) => e.card.name.toLowerCase().includes(w)));
    view.querySelector('#bcount').textContent = `${shown.length} of ${cards.length} cards`;
    grid.innerHTML = shown.map((e) => cardTile({ ...e.card, owned: e.qty }).replace('class="card"', `class="card" data-game="${esc(e.game)}"`)
).join('')
      || `<p class="muted">${cards.length ? 'No cards match.' : `No matched cards in your collection yet. <a href="#/sync">Sync from card-hub</a>, or match rows on the Rows tab.`}</p>`;
  };
  q.oninput = draw;
  sec.onchange = draw;
  grid.onclick = (e) => { const t = e.target.closest('.card[data-id]'); if (t) showCardFrom(grid.querySelectorAll('.card[data-id]'), t, (x) => ({ game: x.dataset.game, id: x.dataset.id }), { buildAround: true }); };
  draw();
}

// Sync page: sync the card-hub cards (collection) or the decks, each on its own. A deck's own Sync dialog is openSyncDialog.
const SYNC_LABELS = { cards: 'Sync cards', decks: 'Sync decks' };
async function renderSync() {
  view.innerHTML = `<div class="panel sync-page">
    <p class="muted">Brings in your card-hub collection (Sync cards) or your card-hub decks (Sync decks). Syncing decks replaces each
      imported deck with its card-hub version, matching its cards through the last cards sync.
      The card-hub URL and token are in <a href="#/settings">Settings</a>.</p>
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

// One deck's Sync dialog: sync cards and decks from card-hub, push this deck to card-hub, or export its list.
// Progress and results show in the dialog; `onChange` runs after a sync or push finishes, if the page hasn't changed.
async function openSyncDialog(deckId, onChange) {
  const dlg = document.createElement('dialog');
  dlg.className = 'sync-dialog';
  dlg.innerHTML = `<button type="button" class="dialog-x" title="Close" aria-label="Close">×</button>
    <h2>Sync</h2>
    <div class="sync-action"><button class="sd-sync">Sync from card-hub</button>
      <span class="muted">Get your cards and decks from card-hub, then reload this deck.</span></div>
    <div class="sync-action"><button class="sd-push">Push to card-hub</button>
      <span class="muted">Write this deck to card-hub. Cards you don't own go on your card-hub want list.</span></div>
    <div class="sync-action"><a href="/api/decks/${deckId}/export" target="_blank"><button>Export list</button></a>
      <span class="muted">Open the deck as a text list, to copy or save.</span></div>
    <p class="sd-status sync-status"></p>`;
  const page = location.hash, syncBtn = dlg.querySelector('.sd-sync'), pushBtn = dlg.querySelector('.sd-push');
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
  const push = async (force) => {
    pushBtn.disabled = true; pushBtn.textContent = 'Pushing…';
    try {
      const r = await api(`/api/decks/${deckId}/push`, { method: 'POST', body: { force } });
      status(`Pushed to card-hub: ${r.owned_cards} cards from your collection` +
        (r.wanted_cards ? `, ${r.wanted_cards} you don't own on your want list${r.wanted_added ? ` (${r.wanted_added} new)` : ''}.` : '.'), 'ok');
      changed();
    } catch (err) {
      if (err.status === 409 && !force) {
        if (confirm(`${err.message}\n\nPush anyway and replace the card-hub version? (Sync first to see its changes.)`)) return push(true);
        status('Not pushed: the deck changed in card-hub. Sync from card-hub to get its version (yours stays in History).', 'bad');
      } else status(`Not pushed: ${err.message}`, 'bad');
    } finally { pushBtn.disabled = false; pushBtn.textContent = 'Push to card-hub'; }
  };
  pushBtn.onclick = () => push(false);
  dlg.querySelector('.dialog-x').onclick = () => dlg.close();
  dlg.addEventListener('close', () => dlg.remove());
  document.body.appendChild(dlg);
  dlg.showModal();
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
    const m = hash.match(/^#\/deck\/(\d+)(?:\/card\/(.+))?/);
    if (m) await renderDeck(m[1], m[2] && decodeURIComponent(m[2]));
    else if (hash.startsWith('#/collection')) await renderCollection();
    else if (hash.startsWith('#/battle')) await renderBattle(Number(hash.match(/^#\/battle\/(\d+)/)?.[1]) || null);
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
api('/api/games').then((g) => { GAMES = g; }).catch(() => {}).finally(route);
