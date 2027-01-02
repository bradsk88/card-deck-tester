// Deck Lab: intelligent deck design, a module on top of the core (see card_deck_tester/lab). It uses the core's
// helpers ($, esc, api, gameOf, upFirst, toast) and adds its actions to every card dialog's chin.

const LAB_ICON = '<svg class="lab-icon" viewBox="0 0 16 16" aria-hidden="true"><path d="M6 1.5h4M6.8 1.5v4.2L2.6 13a1.2 1.2 0 0 0 1 1.8h8.8a1.2 1.2 0 0 0 1-1.8L9.2 5.7V1.5" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M4.3 10.5h7.4l1.3 2.6a.8.8 0 0 1-.7 1.2H3.7a.8.8 0 0 1-.7-1.2z" fill="currentColor"/></svg>';
const LAB_TAG = `<div class="lab-tag">${LAB_ICON}Deck Lab</div>`;

function buildTile(deck, remaining) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'deck-card-thumb lab-build-tile';
  button.title = 'Build a new draft around all cards in this deck';
  button.innerHTML = `${LAB_ICON}<strong>Labs</strong><span>Fill ${remaining} open slot${remaining === 1 ? '' : 's'}</span>`;
  button.onclick = () => showBuildDeck(deck.game, deck, { fromDeck: true });
  return button;
}

function placeBuildTiles(grid, deck) {
  const remaining = gameOf(deck.game).deck_size - deck.cards.reduce((n, c) => n + c.quantity, 0);
  if (!Number.isFinite(remaining) || remaining <= 0) return;
  const columns = getComputedStyle(grid).gridTemplateColumns.split(' ').length;
  const cards = [...grid.querySelectorAll('[data-card]:not([hidden])')];
  const perRow = columns > 1 ? columns - 1 : cards.length;
  const ends = cards.filter((_, i) => (i + 1) % perRow === 0 || i === cards.length - 1);
  const tiles = [...grid.querySelectorAll('.lab-build-tile')];
  if (tiles.length === ends.length && ends.every((card, i) => card.nextElementSibling === tiles[i])) return;
  tiles.forEach((tile) => tile.remove());
  ends.forEach((card) => card.after(buildTile(deck, remaining)));
}

DECK_GRID_ACTIONS.push(placeBuildTiles);

CARD_CHINS.push({
  key: 'lab',
  brand: `${LAB_ICON}Deck Lab`,
  actions: [
    { id: 'replace', label: 'Replace', when: (g, c, ctx) => g.battles && ctx?.deckId,
      run: (game, card, ctx) => showTrial(game, card, ctx.deckId, { replace: true }),
      title: 'Take one copy out and test cards from your collection in its place' },
    { id: 'trial', label: 'Trial', when: (g) => g.battles, run: (game, card) => showTrial(game, card),
      title: 'Test it in one of your decks, in place of each card in turn' },
    { id: 'best', label: 'Best deck', when: (g) => g.battles, run: (game, card) => showBestDeck(game, card),
      title: 'Test it in each of your decks and rank them' },
    { id: 'build', label: 'Build around', when: () => true, run: (game, card) => showBuildDeck(game, card),
      title: 'Build a new deck around it from your collection' },
  ],
});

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

// What test battles don't play yet of each card (the game's words, each with a Report link): a verdict on such a
// card can undersell it. -> {card id: [{text, report, report_label}]}, {} when the game says nothing or it fails
const gapCache = new Map();
async function battleGaps(game, cards) {
  const want = [...new Set(cards.map((c) => c.id))].filter((id) => !gapCache.has(`${game}|${id}`));
  if (want.length) {
    const got = await api(`/api/games/${encodeURIComponent(game)}/battle-gaps?ids=${want.map(encodeURIComponent).join(',')}`).catch(() => null);
    if (got) want.forEach((id) => gapCache.set(`${game}|${id}`, got[id] || []));
  }
  return Object.fromEntries(cards.map((c) => [c.id, gapCache.get(`${game}|${c.id}`) || []]).filter(([, g]) => g.length));
}
const gapLinks = (gs) => gs.map((g) => `${esc(g.text)}${g.report ? ` <a href="${esc(g.report)}" target="_blank" rel="noopener">${esc(g.report_label || 'Report it')}</a>` : ''}`).join(' · ');
// One warning line per card with gaps
const gapsHtml = (cards, gaps) => [...new Map(cards.map((c) => [c.id, c])).values()].filter((c) => gaps[c.id])
  .map((c) => `<p class="trial-warn lab-gap">⚠ ${esc(c.name)} may be worth more than test battles show: ${gapLinks(gaps[c.id])}</p>`).join('');

// `replace`: the other way round: one copy of the card comes out of the deck and other cards go in its place in turn
// (from the collection: what the deck's checks suggest, another copy of a deck card, support cards it lacks)
const REPLACE_CANDIDATES = 16;     // Replace's 'Cards to try' to start with
// A trial's swap as the deck's card counts: one copy of each card out, one of each card in (a line comes in whole)
function swappedQuantities(have, sw) {
  const want = new Map(have);
  for (const c of sw.outs) {
    if (!(want.get(c.id) > 0)) throw new Error(`${c.name} is no longer in this deck`);
    want.set(c.id, want.get(c.id) - 1);
  }
  for (const c of sw.ins) want.set(c.id, (want.get(c.id) || 0) + 1);
  return want;
}
const deckQuantities = async (deckId) => new Map((await api(`/api/decks/${deckId}`)).cards.map((c) => [c.id, c.quantity]));
// Each count the deck has off `target` set, by the deck's own card edits so its history keeps the list from before
// (edits minutes apart are one version); a try after a failed one sets only the counts still off
async function setDeckQuantities(deckId, target) {
  const have = await deckQuantities(deckId);
  let made = 0;
  try {
    for (const [id, quantity] of target) {
      if (quantity === (have.get(id) || 0)) continue;
      await api(`/api/decks/${deckId}/cards`, { method: 'PUT', body: { card_id: id, quantity } });
      made++;
    }
  } catch (err) {
    if (made) err.message += ': the swap is only partly made, Make this swap again finishes it';
    throw err;
  }
}

// The "Make this swap" button for a result, primary when the swap won by more than luck
const swapButtonHtml = (deckName, sw, call) => `<button type="button" class="make-swap${call === 'good' ? ' primary' : ''}"
  title="In ${esc(sw.ins.map((c) => c.name).join(' + '))}, out ${esc(sw.outs.map((c) => c.name).join(' + '))}, in ${esc(deckName)}">Make this swap</button> `;
function wireSwap(dlg, deckId, sw) {
  const b = dlg.querySelector('.make-swap');
  let target;     // the counts from the first click, so a try after a failed one finishes that swap, not a second one
  b.onclick = async () => {
    b.disabled = true;
    b.parentElement.querySelector('.swap-error')?.remove();
    try {
      target ??= swappedQuantities(await deckQuantities(deckId), sw);
      await setDeckQuantities(deckId, target);
    } catch (err) {
      b.disabled = false;
      b.insertAdjacentHTML('afterend', `<span class="muted swap-error"> ${esc(err.message)}</span>`);
      return;
    }
    showSwapped(dlg, b, deckId);
  };
}
function showSwapped(dlg, b, deckId) {
  b.textContent = 'Swapped ✓';
  b.insertAdjacentHTML('afterend', ` <a href="#/deck/${deckId}">Open deck</a> `);
  b.nextElementSibling.onclick = () => dlg.close();
  // A deck page showing this deck is drawn again on the close, not on the link's click: route() closes every open
  // dialog, this one too
  dlg.addEventListener('close', () => { if (new RegExp(`^#/deck/${deckId}(/|$)`).test(location.hash)) route(); });
}

async function showTrial(game, card, deckId, { replace = false } = {}) {
  const decks = (await api('/api/decks')).filter((d) => d.game === game && d.card_count);
  if (!decks.length) throw new Error('Make a deck first: a trial swaps this card into one of your decks.');
  const here = Number(location.hash.match(/^#\/deck\/(\d+)/)?.[1]);
  const saved = JSON.parse(localStorage.getItem('battleDecks') || '[]');
  const first = (ids, not) => ids.find((x) => x !== not && decks.some((d) => d.id === x));
  const mine = first([deckId, here, saved[0], ...decks.map((d) => d.id)]);
  // The opponent: the last one picked here (first time: All), else the last one used on Battle
  const pickedOpp = localStorage.getItem('trialOpponent') || 'all';
  const opp = pickedOpp === 'all' ? 'all' : first([Number(pickedOpp), saved[1], saved[0], ...decks.map((d) => d.id)], mine) ?? mine;
  const options = (sel) => decks.map((d) => `<option value="${d.id}"${d.id === sel ? ' selected' : ''}>${esc(d.name)}</option>`).join('');
  const nameOf = (id) => decks.find((d) => d.id === id).name;
  const n0 = Number(localStorage.getItem('trialGames')) || 50;
  const img = (c, cls = '') => c.image ? `<img class="${cls}" src="${esc(c.image)}" alt="${esc(c.name)}">` : `<div class="noimg ${cls}">${esc(c.name)}</div>`;
  // Cards as a stack, the last on top and the others peeking out above it (a line: the picked card on top)
  const stack = (cs) => (cs.length === 1 ? img(cs[0]) : `<div class="tr-stack" style="--n:${cs.length}">${cs.map((c, i) => `<div class="tr-stack-card" style="--i:${cs.length - 1 - i}">${img(c)}</div>`).join('')}</div>`);
  const k0 = Number(localStorage.getItem('labReplaceCards')) || REPLACE_CANDIDATES;
  const dlg = document.createElement('dialog');
  dlg.className = 'trial-dialog lab-dialog high-risk';
  dlg.innerHTML = `${LAB_TAG}<h2>${replace ? `Find a replacement for ${esc(card.name)}` : `Trial ${esc(card.name)}`}</h2>
    <div class="trial-setup">
      <p class="muted">${replace ? `Tries each card worth a try in place of one ${esc(card.name)} and compares test battles with the deck as it is.`
        : `Swaps ${esc(card.name)} in for each deck card in turn and compares test battles with the deck as it is.`}</p>
      <div class="trial-form">
        <label>Deck <select id="trDeck"${replace ? ' disabled' : ''}>${options(mine)}</select></label>
        <label>Opponent <select id="trOpp"><option value="all"${opp === 'all' ? ' selected' : ''} title="This deck as it is (a mirror match) and your other active decks (not drafts), one per game in turn, starting over as needed">All: itself and your active decks</option>${options(opp)}</select></label>
        <label class="tr-line-opt" hidden><input type="checkbox" id="trLine" checked> Bring its line: <span></span></label>
        <label>Games per swap <input type="range" id="trN" min="2" max="100" value="${n0}"> <b id="trNOut">${n0}</b>
          <span class="muted">(more games: surer, but slower)</span></label>
        ${replace ? `<label>Cards to try <input type="range" id="trK" min="4" max="128" value="${k0}"> <b id="trKOut">${k0}</b>
          <span class="muted">(more cards: wider search, but slower)</span></label>` : ''}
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
  if (replace) $('#trK').oninput = () => { $('#trKOut').textContent = $('#trK').value; localStorage.setItem('labReplaceCards', $('#trK').value); };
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
  if (!replace) showLine();
  const tried = new Set();   // Replace: the cards this dialog already tried in the card's place
  // pickRandom: Replace's "Try more cards", the slider's number of owned cards at random, none tried before
  const runTrial = async (pickRandom = false) => {
    const mineRun = ++run, deck = Number($('#trDeck').value), all = $('#trOpp').value === 'all', n = Number($('#trN').value);
    const opponent = all ? 'all' : Number($('#trOpp').value);
    const ins = replace ? [] : line.length > 1 && $('#trLine').checked ? line : [card];
    let oppIds = null;   // with All: the decks the deck as it is played, so every swap plays the same ones
    const live = () => mineRun === run;
    localStorage.setItem('trialGames', n);
    localStorage.setItem('trialOpponent', opponent);
    const out = $('.trial-out');
    $('.trial-setup').hidden = true;
    // Cards by name, a name twice (two printings) as "2× name"
    const counted = (cs) => Object.entries(cs.reduce((m, c) => ({ ...m, [c.name]: (m[c.name] || 0) + 1 }), {}));
    const names = (cs) => counted(cs).map(([nm, q]) => (q > 1 ? `${q}× ${nm}` : nm)).join(' + ');
    // What tells a swap apart: what comes out (a trial) or what goes in (a replacement)
    const face = (sw) => (replace ? sw.ins : sw.outs), which = (sw) => (replace ? `In ${names(sw.ins)}` : `Out ${names(sw.outs)}`);
    out.innerHTML = `<div class="tr-head muted">${esc(nameOf(deck))} against ${all ? 'itself and your active decks' : esc(nameOf(opponent))} · ${n} games per swap</div>
      <div class="tr-arena">
        <div class="tr-faceoff">
          <div class="tr-slot"><div class="tr-slot-head">In</div><div class="tr-card tr-in">${replace ? '<div class="noimg tr-asis">…</div><div class="tr-label">&nbsp;</div>' : `${stack(ins)}<div class="tr-label"><b>${esc(names(ins))}</b></div>`}</div></div>
          <div class="tr-vs busy">VS<div class="tr-badge"></div></div>
          <div class="tr-slot"><div class="tr-slot-head">Out</div><div class="tr-card tr-out"><div class="noimg tr-asis">${esc(nameOf(deck))}<br>as it is</div><div class="tr-label">&nbsp;</div></div></div>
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
      const swaps = replace ? (await api(`/api/decks/${deck}/lab-candidates?include_in_use=true&limit=${$('#trK').value}`
        + (pickRandom ? `&random=true&exclude=${encodeURIComponent([card.id, ...tried].join(','))}` : '')))
        .filter((c) => c.line.length === 1 && c.id !== card.id) : base.swaps.filter((sw) => !ins.some((c) => c.id === sw.id));
      if (!live()) return;
      if (replace) swaps.forEach((c) => tried.add(c.id));
      if (!swaps.length) { out.querySelector('.tr-status').textContent = replace ? (pickRandom ? 'Every card in your collection has been tried in its place.' : 'Your collection has no cards to try in its place.') : 'The deck has no other cards to swap out.'; return; }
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
        tiles.innerHTML = list.map((sw) => `<div class="tr-tile stencil">${stack(face(sw))}</div>`).join('');
        const tally = (i) => `${phase}${i} of ${list.length} · ${worded(better, worse)}`;
        for (const [i, sw] of list.entries()) {
          if (!live()) return null;
          const t1 = performance.now();
          if (!skip) {
            inCard.className = 'tr-card tr-in';
            inCard.innerHTML = sw.ins.length ? `${stack(sw.ins)}<div class="tr-label"><b>${esc(names(sw.ins))}</b></div>`
              : `<div class="noimg tr-asis">Nothing in<br>(1 card short)</div><div class="tr-label">&nbsp;</div>`;
            outCard.className = 'tr-card tr-out tr-enter';
            outCard.innerHTML = `${stack(sw.outs)}<div class="tr-label"><b>${esc(names(sw.outs))}</b>${sw.outs.length === 1 && sw.outs[0].qty > 1 ? ` <span class="muted">(1 of ${sw.outs[0].qty})</span>` : ''}</div>`;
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
            tiles.children[i].outerHTML = (`<div class="tr-tile ${cls}" title="${replace ? `${esc(names(sw.ins))} instead` : `${sw.ins.length ? '' : 'Without '}${esc(names(sw.outs))}`}: ${record(r)} (${signed(d)} against the deck as it is)">${stack(face(sw))}<b>${signed(d)}</b></div>`);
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
      if (replace) {
        const p1 = await pass(swaps.map((c) => ({ outs: [card], ins: [c] })), 'Card ', (b, w) => `${b} better · ${w} worse`);
        if (!p1) return;
        results = p1.done;
        summary = `${swaps.length} cards in place of ${card.name} · ${p1.better} better · ${p1.worse} worse than the deck as it is (${record(base)})`;
      } else if (k === 1) {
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
      tiles.innerHTML = queue.map((x) => `<div class="tr-tile stencil">${x === asIs ? '<div class="noimg">As it is</div>' : stack(face(x))}</div>`).join('');
      out.querySelector('.tr-tally').insertAdjacentHTML('afterend', '<div class="tr-progress"><i></i></div>');
      const bar = out.querySelector('.tr-progress i');
      // Each recheck's bar runs over its estimated time (from how fast the first games went), stopping short of full
      const recheck = (i) => {
        const x = queue[i - 1];
        status.textContent = `${k > 1 ? '3 of 3 · ' : ''}Rechecking the ${top.length === 1 ? 'swap' : `${top.length} best swaps`} and the deck as it is on ${TRIAL_RECHECK_GAMES} new games each · ${i} of ${rechecks}: ${x === asIs ? 'the deck as it is' : which(x).replace(/^./, (m) => m.toLowerCase())}…`;
        outCard.className = 'tr-card tr-out tr-enter';
        outCard.innerHTML = x === asIs ? `<div class="noimg tr-asis">${esc(nameOf(deck))}<br>as it is</div><div class="tr-label">&nbsp;</div>`
          : `${stack(x.outs)}<div class="tr-label"><b>${esc(names(x.outs))}</b></div>`;
        if (replace && x !== asIs) inCard.innerHTML = `${stack(x.ins)}<div class="tr-label"><b>${esc(names(x.ins))}</b></div>`;
        bar.style.transition = 'none'; bar.style.width = '0';
        void bar.offsetWidth;
        bar.style.transition = `width ${Math.round(msPerGame * TRIAL_RECHECK_GAMES)}ms linear`; bar.style.width = '92%';
      };
      const filled = (i, r) => {
        const d = i ? score(r) - score(base2) : 0, cls = !i ? 'even' : d > 0 ? 'good' : d < 0 ? 'bad' : 'even';
        const x = queue[i];
        tiles.children[i].outerHTML = `<div class="tr-tile ${cls}" title="${x === asIs ? 'The deck as it is' : esc(which(x))}: ${record(r)} new games">${x === asIs ? '<div class="noimg">As it is</div>' : stack(face(x))}<b>${r.wins[0]}</b></div>`;
      };
      inCard.className = 'tr-card tr-in';
      if (!replace) inCard.innerHTML = `${stack(ins)}<div class="tr-label"><b>${esc(names(ins))}</b></div>`;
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
      outCard.innerHTML = `${stack(best.outs)}<div class="tr-label">${replace ? '' : 'Best swap: '}<b>${esc(names(best.outs))}</b></div>`;
      if (replace) inCard.innerHTML = `${stack(best.ins)}<div class="tr-label">Best: <b>${esc(names(best.ins))}</b></div>`;
      inCard.className = `tr-card tr-in ${call === 'good' ? 'win' : call === 'bad' ? 'lose' : 'tie'}`;
      badge.className = `tr-badge ${call}`;
      badge.textContent = `${signed(diff)} win${Math.abs(diff) === 1 ? '' : 's'}`;
      badge.title = `Out of ${N} new games each`;
      out.querySelector('.tr-cur-label').textContent = `Best: in ${names(best.ins)}, out ${names(best.outs)}`;
      chart(past, { values: best.r2.by_turn, cls: 'best' });
      out.querySelector('.tr-chart-slot').insertAdjacentHTML('beforeend',
        `<div class="tr-stamp ${call}">${{ good: replace ? 'Better' : 'Good swap', bad: replace ? 'No better' : 'Bad swap', even: 'Inconclusive' }[call]}</div>`);
      status.textContent = summary;
      const what = esc(names(ins)), place = outText(best.outs);
      const bestIn = esc(names(best.ins)), self = esc(card.name);
      const verdict = replace ? (call === 'good'
        ? `<p class="trial-verdict good">✔ Better: with ${bestIn} in place of one ${self}, the deck ${record(best.r2)} new games; as it is ${record(base2)}.</p>`
        : call === 'bad'
          ? `<p class="trial-verdict bad">✖ Keep ${self}: even the best card in its place, ${bestIn}, ${record(best.r2)} new games; the deck as it is ${record(base2)}.</p>`
          : `<p class="trial-verdict even">Inconclusive: with ${bestIn} in place of one ${self}, the deck ${record(best.r2)} new games and as it is ${record(base2)}: a gap of ${band} or fewer in ${N} games can be luck.</p>`)
        : call === 'good'
        ? `<p class="trial-verdict good">✔ Good addition: in place of ${place}, ${what} ${record(best.r2)} new games; the deck as it is ${record(base2)}.</p>`
        : call === 'bad'
          ? `<p class="trial-verdict bad">✖ Bad addition: even the best swap, in place of ${place}, ${record(best.r2)} new games; the deck as it is ${record(base2)}.</p>`
          : `<p class="trial-verdict even">Inconclusive: the best swap, in place of ${place}, ${record(best.r2)} new games and the deck as it is ${record(base2)}: a gap of ${band} or fewer in ${N} games can be luck.</p>`;
      const rechecked = top.length > 1
        ? `<p class="muted">Rechecked on ${N} new games each: ${top.map((x) => `${esc(which(x).replace(/^./, (m) => m.toLowerCase()))} ${x.r2.wins[0]}`).join(' · ')} · as it is ${base2.wins[0]}.</p>` : '';
      // The pass as a whole: what a swap does to the deck on average, whichever cards it replaces
      const mean = results.reduce((t, x) => t + score(x.r), 0) / results.length;
      const avg = `<p class="muted">Averaged over all ${results.length} swaps, the deck won ${mean.toFixed(1)} of ${n} (${signed(Math.round((mean - score(base)) * 10) / 10)} against the deck as it is).</p>`;
      // A card that never gets played can only take a slot: its "wins" are the rest of the deck's
      const gamesAll = results.length * n;
      const watched = replace ? best.ins : ins;     // a replacement: the best card in
      const never = watched.filter((c) => !(replace ? [best] : results).some((x) => (x.r.played_in || {})[c.id] || (x.r2?.played_in || {})[c.id]));
      const rare = watched.filter((c) => !never.includes(c) && ((best.r2.played_in || {})[c.id] || 0) < N / 10);
      const warn = (never.length
        ? `<p class="trial-warn">⚠ ${esc(names(never))} ${never.length === 1 ? 'was' : 'were'} never played in any of the ${gamesAll} games: never came into play or used, so any gain is the rest of the deck's luck.</p>` : '')
        + (rare.length
          ? `<p class="trial-warn">⚠ Played in only ${rare.map((c) => `${(best.r2.played_in || {})[c.id] || 0} (${esc(c.name)})`).join(', ')} of the ${N} new games of the best swap.</p>` : '');
      const played = (x) => (replace ? x.ins : ins).map((c) => (x.r.played_in || {})[c.id] || 0).join('/');
      const row = (x) => `<li><span>${esc(which(x))}</span><span>${x.r.wins[0]}/${x.r.n}${x.r.draws ? ` +${x.r.draws} drawn` : ''}</span><span class="muted" title="Games in which ${esc(names(replace ? x.ins : ins))} ${(replace ? x.ins : ins).length === 1 ? 'was' : 'were each'} played">played ${played(x)}</span>
        <span class="${score(x.r) > score(base) ? 'trial-up' : score(x.r) < score(base) ? 'trial-down' : 'muted'}">${signed(score(x.r) - score(base))}</span></li>`;
      // With several opponents: how the best swap did against each, next to the deck as it is
      const each = base.opponents && base.opponents.length > 1
        ? `<p class="muted tr-each">Against each: ${base.opponents.map((o, j) => `${esc(o.name)} ${best.r2.per_opponent[j][0]}/${best.r2.per_opponent[j][1]} <span class="${best.r2.per_opponent[j][0] > base2.per_opponent[j][0] ? 'trial-up' : best.r2.per_opponent[j][0] < base2.per_opponent[j][0] ? 'trial-down' : ''}">(as it is ${base2.per_opponent[j][0]})</span>`).join(' · ')}</p>` : '';
      // A card already called never played gets no second warning (dev, 2026-12-21)
      const judged = (replace ? [...best.ins, card] : ins).filter((c) => !never.some((v) => v.id === c.id)), gapWarn = gapsHtml(judged, await battleGaps(game, judged));
      if (!live()) return;
      out.querySelector('.tr-result').innerHTML = `${warn}${gapWarn}${verdict}${each}${rechecked}${avg}${least}
        <details class="trial-all"><summary>Every swap, best first</summary><ol class="trial-list">${results.map(row).join('')}</ol></details>
        <div class="dialog-actions">${swapButtonHtml(nameOf(deck), best, call)}<button type="button" id="trAgain">Change and run again</button>${replace
          ? ` <button type="button" id="trMore" title="${$('#trK').value} more cards from your collection, picked at random, none tried yet">Try more cards</button>` : ''}</div>`;
      wireSwap(dlg, deck, best);
      out.querySelector('#trAgain').onclick = () => { run++; out.innerHTML = ''; $('.trial-setup').hidden = false; };
      if (replace) out.querySelector('#trMore').onclick = () => runTrial(true);
    } catch (err) {
      if (!live()) return;
      out.insertAdjacentHTML('beforeend', `<p class="muted">${esc(err.message)}</p>`);
      $('.trial-setup').hidden = false;
    }
  };
  $('#trRun').onclick = () => runTrial();
  dlg.showModal();
}


// Find the best deck for a card: the trial, run in each of your decks of the game in turn, without the stage. Each
// deck's best swap (with the card's line when it needs one) and the deck as it is are rechecked on fresh games,
// and the decks rank by what that best swap gains. A swap is required: the card always replaces something.
const labScore = (r) => r.wins[0] + r.draws / 2;
const labSigned = (d) => (d > 0 ? `+${d}` : d === 0 ? '±0' : `−${-d}`);
const LAB_BAND = Math.round(1.4 * Math.sqrt(TRIAL_RECHECK_GAMES));
const LAB_STAMP = { good: 'Good swap', bad: 'Bad swap', even: 'Inconclusive' };

async function showBestDeck(game, card) {
  const decks = (await api('/api/decks')).filter((d) => d.game === game && d.card_count);
  if (!decks.length) throw new Error('Make a deck first: this tries the card in each of your decks.');
  const n0 = Number(localStorage.getItem('bestDeckGames')) || 10;
  const dlg = document.createElement('dialog');
  dlg.className = 'best-dialog lab-dialog high-risk';
  dlg.innerHTML = `${LAB_TAG}<h2>Best deck for ${esc(card.name)}</h2>
    <div class="best-setup">
      <p class="muted">Each deck tries ${esc(card.name)} in place of each of its cards; decks rank by what their best swap gains.</p>
      <label>Games per swap <input type="range" id="bdN" min="2" max="50" value="${n0}"> <b id="bdNOut">${n0}</b>
        <span class="muted">(more games: surer, but slower)</span></label>
      <div class="dialog-actions"><button type="button" class="primary" id="bdRun">Find the best deck</button></div>
    </div>
    <div class="best-out"></div>
    <button type="button" class="dialog-x" title="Close" aria-label="Close">×</button>`;
  document.body.append(dlg);
  const $d = (sel) => dlg.querySelector(sel);
  let run = 0;
  dlg.addEventListener('close', () => { run++; dlg.remove(); });
  dlg.addEventListener('click', (ev) => {
    if (ev.target.closest('.dialog-x')) return dlg.close();
    const open = ev.target.closest('[data-trial-deck]');
    if (open) showTrial(game, card, Number(open.dataset.trialDeck)).catch((err) => toast(err.message));
  });
  $d('#bdN').oninput = () => { $d('#bdNOut').textContent = $d('#bdN').value; };
  $d('#bdRun').onclick = async () => {
    const mineRun = ++run, n = Number($d('#bdN').value), live = () => mineRun === run;
    localStorage.setItem('bestDeckGames', n);
    $d('.best-setup').hidden = true;
    const out = $d('.best-out');
    out.innerHTML = `<div class="muted best-head">${n} games per swap · against itself and your active decks</div>
      <div class="best-stamp-slot"></div>
      <ol class="best-rows">${decks.map((d) => `<li class="best-row stencil" data-deck="${d.id}"><span class="best-name">${esc(d.name)}</span>
        <span class="best-what muted">Waiting</span><span class="best-gain"></span><div class="tr-progress"><i></i></div></li>`).join('')}</ol>
      <div class="best-result"></div>`;
    const t0 = performance.now();
    let games = 0;
    const results = [];
    for (const d of decks) {
      if (!live()) return;
      const row = out.querySelector(`[data-deck="${d.id}"]`);
      row.classList.remove('stencil'); row.classList.add('busy');
      const what = row.querySelector('.best-what'), bar = row.querySelector('.tr-progress i');
      const go = (body, games2 = n, seed = 0) => api(`/api/decks/${d.id}/trial`, { method: 'POST', body: { card_id: card.id, n: games2, seed, opponents: oppIds, ...body } });
      let oppIds = null;
      try {
        what.textContent = 'Playing the deck as it is…';
        const line = await api(`/api/decks/${d.id}/trial-line?card_id=${encodeURIComponent(card.id)}`);
        const base = await go({});
        oppIds = base.opponents ? base.opponents.map((o) => o.id) : null;
        const ins = line.map((c) => c.id), k = ins.length;
        const swaps = base.swaps.filter((sw) => !ins.includes(sw.id));
        if (swaps.length < k) throw new Error(`fewer than ${k} cards to take out`);
        const steps = swaps.length + (k > 1 ? choose(Math.min(TRIAL_LEAST, swaps.length), k) : 0) + 2;
        let done = 0;
        const tick = (label) => { done++; bar.style.width = `${Math.round(100 * done / steps)}%`; what.textContent = label; };
        const tried = async (list, label) => {
          const rs = [];
          for (const sw of list) {
            if (!live()) return null;
            const r = await go({ outs: sw.outs.map((c) => c.id), ins: sw.ins });
            games += n;
            rs.push({ ...sw, r });
            tick(`${label} · ${rs.length} of ${list.length}`);
          }
          return rs.sort((a, b) => labScore(b.r) - labScore(a.r));
        };
        let pool;
        const lineText = line.map((c) => c.name).join(' → ');
        if (k === 1) pool = await tried(swaps.map((sw) => ({ outs: [sw], ins })), 'Swaps');
        else {
          const alone = await tried(swaps.map((sw) => ({ outs: [sw], ins: [] })), `Line ${lineText}: each card out alone`);
          if (!alone) return;
          pool = await tried(combinations(alone.slice(0, TRIAL_LEAST).map((x) => x.outs[0]), k).map((outs) => ({ outs, ins })), `Line ${lineText}: in for ${k} missed least`);
        }
        if (!pool) return;
        const best = pool[0];
        what.textContent = 'Rechecking its best swap on new games…';
        const base2 = await go({}, TRIAL_RECHECK_GAMES, TRIAL_RECHECK_SEED);
        tick('Rechecking its best swap on new games…');
        if (!live()) return;
        const best2 = await go({ outs: best.outs.map((c) => c.id), ins }, TRIAL_RECHECK_GAMES, TRIAL_RECHECK_SEED);
        tick('');
        games += 2 * TRIAL_RECHECK_GAMES;
        const gain = labScore(best2) - labScore(base2), call = gain > LAB_BAND ? 'good' : gain < -LAB_BAND ? 'bad' : 'even';
        const played = line.map((c) => `${c.name} ${(best2.played_in || {})[c.id] || 0}`).join(', ');
        // A card never played only takes a slot: whatever this deck's gain, it isn't the card's
        const never = !(best2.played_in || {})[card.id];
        results.push({ d, best, best2, base2, gain, call, line, never });
        row.classList.remove('busy'); row.classList.add(call); row.classList.toggle('never', never);
        what.innerHTML = `in ${esc(line.map((c) => c.name).join(' + '))}, out ${esc(best.outs.map((c) => c.name).join(' + '))}<span class="muted"> · played: ${esc(played)} of ${TRIAL_RECHECK_GAMES}</span>${never ? `<div class="best-never">⚠ ${esc(card.name)} was never played here, so it ranks last</div>` : ''}`;
        row.querySelector('.best-gain').innerHTML = `<b>${labSigned(gain)}</b> <span class="muted">${best2.wins[0]} vs ${base2.wins[0]}</span>`;
        // The rest of the decks, at this pace
        const left = decks.length - decks.indexOf(d) - 1;
        if (left) out.querySelector('.best-head').textContent = `${n} games per swap · against itself and your active decks · about ${Math.max(1, Math.round((performance.now() - t0) / (decks.indexOf(d) + 1) * left / 60000))} min left`;
      } catch (err) {
        if (!live()) return;
        row.classList.remove('busy'); row.classList.add('skipped');
        what.textContent = `Not tried: ${err.message}`;
      }
    }
    if (!live()) return;
    out.querySelector('.best-head').textContent = `${n} games per swap · against itself and your active decks · ${Math.round((performance.now() - t0) / 1000)} s`;
    const list = out.querySelector('.best-rows');
    results.sort((a, b) => a.never - b.never || b.gain - a.gain);
    results.forEach((x) => list.append(out.querySelector(`[data-deck="${x.d.id}"]`)));
    list.querySelectorAll('.best-row.skipped').forEach((r) => list.append(r));   // decks not tried go last
    results.forEach((x) => {
      out.querySelector(`[data-deck="${x.d.id}"] .best-gain`).insertAdjacentHTML('beforeend', ` <button type="button" class="small" data-trial-deck="${x.d.id}" title="Open the full trial of ${esc(card.name)} in this deck">Trial</button>`);
    });
    const top = results[0];
    if (!top) { out.querySelector('.best-result').innerHTML = '<p class="muted">No deck could be tried.</p>'; return; }
    out.querySelector(`[data-deck="${top.d.id}"]`).classList.add('top');
    if (top.never) {
      out.querySelector('.best-stamp-slot').innerHTML = '<div class="tr-stamp bad">Never played</div>';
      out.querySelector('.best-result').innerHTML = `<p class="trial-warn">⚠ ${esc(card.name)} was never played in any deck's best swap, so no deck gains from it.</p>`;
      return;
    }
    out.querySelector('.best-stamp-slot').innerHTML = `<div class="tr-stamp ${top.call}">${top.call === 'good' ? `Best: ${esc(top.d.name)}` : LAB_STAMP[top.call]}</div>`;
    const outText = top.best.outs.map((c) => `one ${esc(c.name)}`).join(' and ');
    out.querySelector('.best-result').innerHTML = top.call === 'good'
      ? `<p class="trial-verdict good">✔ ${esc(top.d.name)} gains the most: in place of ${outText}, it won ${top.best2.wins[0]} of ${TRIAL_RECHECK_GAMES} new games; as it is, ${top.base2.wins[0]}.</p>`
      : top.call === 'bad'
        ? `<p class="trial-verdict bad">✖ No deck is better with ${esc(card.name)}: even the best, ${esc(top.d.name)} in place of ${outText}, won ${top.best2.wins[0]} of ${TRIAL_RECHECK_GAMES} against ${top.base2.wins[0]} as it is.</p>`
        : `<p class="trial-verdict even">Inconclusive: the most gain, ${esc(top.d.name)} in place of ${outText} (${top.best2.wins[0]} of ${TRIAL_RECHECK_GAMES} against ${top.base2.wins[0]} as it is), is within ${LAB_BAND}, which can be luck.</p>`;
    out.querySelector('.best-result').insertAdjacentHTML('afterbegin', gapsHtml([card], await battleGaps(game, [card])));
    const topSwap = { outs: top.best.outs, ins: top.line };
    out.querySelector('.best-result').insertAdjacentHTML('beforeend', `<div class="dialog-actions">${swapButtonHtml(top.d.name, topSwap, top.call)}</div>`);
    wireSwap(dlg, top.d.id, topSwap);
  };
  dlg.showModal();
}

// Build a deck around a card: the server grows a first deck from the collection (the card and its line, the resources
// the line uses, the checks' suggestions that suit them, more copies, other owned cards that fit) and keeps it hidden while
// selection rounds improve it. Each round takes the collection's next best candidate (lab-candidates), trials it in
// place of each deck card (not the card built around or its line, nor a resource card unless it is one), replays the best swap and the deck as it is on
// fresh games, and keeps the swap only if it wins by more than luck. A candidate that needs earlier cards (an
// evolution line) comes in whole, in place of sets of as many cards from the ones the deck misses least. Rounds: up to one per different card owned (lab-owned), with the time the last build took per round.
// A wizard: 1 the rounds; 2 a pick between two cards for each round whose best swap was neither better nor worse (the
// person tailors the deck where the battles can't tell), one pair at a time, with a way back; 3 the whole deck, and
// Create. Only Create makes the deck a draft; closing the dialog before that deletes it.
const BUILD_GAMES = 10;   // games per swap in a round
const BUILD_PAIRS = 6;    // most pairs step 2 asks about
const BUILD_ROUND_MS = 15000;   // a round's time before a build has measured one here (labBuildRoundMs)
const BUILD_WARN_MIN = 60;      // longer than this: the setup warns
async function showBuildDeck(game, source, { fromDeck = false } = {}) {
  const target = fromDeck ? { source_deck_id: source.id } : { card_id: source.id };
  const intro = fromDeck
    ? 'Keeps every starting card and fills the remaining slots from your collection. Your original deck stays unchanged.'
    : `Builds a deck around ${esc(source.name)} from your collection.`;
  const battles = gameOf(game).battles;
  const inUse0 = localStorage.getItem('labBuildInUse') !== '0';
  const basicLabel = gameOf(game).basic_resource_label;
  const unlimited = localStorage.getItem('labUnlimitedBasics') !== '0';
  const r0 = Number(localStorage.getItem('labBuildRounds')) || 8;
  const dlg = document.createElement('dialog');
  dlg.className = 'build-dialog lab-dialog high-risk';
  dlg.innerHTML = `${LAB_TAG}<h2>${fromDeck ? 'Complete' : 'Build a deck around'} ${esc(source.name)}</h2>
    <ol class="wiz-steps"><li data-step="1" class="on">Analyze</li><li data-step="2">Choose</li><li data-step="3">Review</li></ol>
    <div class="wiz-1">
    <div class="build-setup">
      <p class="muted">${intro} ${battles ? 'Test battles help refine the picks. ' : ''}Review the result before creating a draft.</p>
      ${battles ? `<label>Rounds <input type="range" id="bThorough" min="1" max="${Math.max(r0, 20)}" value="${r0}"> <b id="bThoroughOut"></b></label>
      <p class="trial-warn build-eta" hidden></p>` : ''}
      ${basicLabel ? `<label><input type="checkbox" id="bBasics" ${unlimited ? 'checked' : ''}> Assume unlimited ${esc(basicLabel)}</label>` : ''}
      <label><input type="checkbox" id="bInUse" ${inUse0 ? 'checked' : ''}> Use cards already in your other decks</label>
      <div class="dialog-actions"><button type="button" class="primary" id="bRun">Build the deck</button></div>
    </div>
    <div class="build-out"></div>
    </div>
    <div class="wiz-2" hidden></div>
    <div class="wiz-3" hidden></div>
    <button type="button" class="dialog-x" title="Close" aria-label="Close">×</button>`;
  document.body.append(dlg);
  const $d = (sel) => dlg.querySelector(sel);
  let built = null, done = false, stop = false;
  let step = 1, deck0 = null, pairs = [], picks = [], at = 0;
  const why = new Map();
  const show = (n) => {
    step = n;
    for (const k of [1, 2, 3]) $d(`.wiz-${k}`).hidden = k !== n;
    dlg.querySelectorAll('.wiz-steps li').forEach((li) => li.classList.toggle('on', Number(li.dataset.step) === n));
    if (n === 2 && at >= pairs.length && pairs.length) {   // back from Review: the last pair asked
      at = pairs.length - 1;
      while (at > 0 && picks[at] === 'gone') at--;
    }
    if (n === 2) showPair(); else if (n === 3) showDeck();
  };
  // The deck with the picks of pairs before `upto` applied: {cards: Map(id -> {card, qty}), swapped: [pair index]}.
  // A pick whose cards an earlier pick already took out no longer applies.
  const deckWith = (upto) => {
    const cards = new Map(deck0.cards.map((x) => [x.id, { card: x, qty: x.quantity }])), swapped = [];
    for (let i = 0; i < upto; i++) {
      const pr = pairs[i];
      if (picks[i] !== 'swap' || !fits(cards, pr)) continue;
      for (const o of pr.outs) { const e = cards.get(o.id); if (!--e.qty) cards.delete(o.id); }
      for (const x of pr.ins) { const e = cards.get(x.id); if (e) e.qty++; else cards.set(x.id, { card: x, qty: 1 }); }
      swapped.push(i);
    }
    return { cards, swapped };
  };
  const fits = (cards, pr) => pr.outs.every((o) => (cards.get(o.id)?.qty || 0) >= pr.outs.filter((x) => x.id === o.id).length);
  const pic = (c) => c.image ? `<img src="${esc(c.image)}" alt="${esc(c.name)}">` : `<div class="noimg">${esc(c.name)}</div>`;
  // Cards of the pairs your other active decks already hold (in-use): {card id: {owned, decks: [{id, name, qty}]}}
  let usedBy = {};
  const usedText = (c) => { const u = usedBy[c.id], n = u.decks.reduce((t, d) => t + d.qty, 0);
    return `${esc(c.name)}: ${u.decks.map((d) => `${d.qty} in “${esc(d.name)}”`).join(', ')}${n >= u.owned ? ` · every copy you own (${u.owned})` : ` · you own ${u.owned}`}`; };
  const pairPic = (c) => `<span class="pair-card">${pic(c)}${usedBy[c.id] ? `<span class="deck-card-short rule-shared_copies">in use</span>` : ''}</span>`;
  const usedLines = (cs) => { const u = [...new Map(cs.filter((c) => usedBy[c.id]).map((c) => [c.id, c])).values()];
    return u.length ? `<span class="pair-in-use">In use in your other decks:<br>${u.map(usedText).join('<br>')}</span>` : ''; };
  function showPair() {
    const box = $d('.wiz-2');
    while (at < pairs.length && !fits(deckWith(at).cards, pairs[at])) { picks[at] = 'gone'; at++; }
    if (at >= pairs.length) { at = pairs.length; return pairs.length ? show(3) : (box.innerHTML = `<p class="muted">No round ended even: every card the rounds tried was clearly better (kept) or worse than the deck's, so there is nothing to choose.</p>
      <div class="dialog-actions wiz-nav"><button type="button" data-go="1">‹ Back</button><button type="button" class="primary" data-go="3">Next ›</button></div>`); }
    const pr = pairs[at], n = pairs.filter((_, i) => picks[i] !== 'gone').length, k = pairs.slice(0, at + 1).filter((_, i) => picks[i] !== 'gone').length;
    const rest = pr.ins.slice(0, -1).map((x) => x.name);
    box.innerHTML = `<p class="muted">Pair ${k} of ${n} · Our analysis found these cards have similar outcomes. Pick your favourite.</p>
      <div class="pair" style="--n: ${pr.outs.length + 1}">
        <button type="button" class="pair-side${picks[at] === 'keep' ? ' chosen' : ''}" data-pick="keep">
          <span class="pair-cards">${pr.outs.map((o) => pairPic(deck0.cards.find((x) => x.id === o.id) || o)).join('')}</span>
          <b>${pr.outs.map((o) => esc(o.name)).join(' and ')}</b><span class="muted">In the deck now</span>${usedLines(pr.outs)}</button>
        <span class="pair-or">or</span>
        <button type="button" class="pair-side${picks[at] === 'swap' ? ' chosen' : ''}" data-pick="swap">
          <span class="pair-cards">${pairPic(pr.c)}</span>
          <b>${esc(pr.c.name)}</b><span class="muted">${rest.length ? `With ${rest.map(esc).join(' and ')}, i` : 'I'}n its place · ${esc(pr.c.reason)}</span>${usedLines(pr.ins)}</button>
      </div>
      <div class="dialog-actions wiz-nav">${k > 1 ? '<button type="button" data-prev>‹ Previous pair</button>' : '<button type="button" data-go="1">‹ Back to the analysis</button>'}</div>`;
  }
  // The card built around, when the collection can't give what it wants (Weaponized Swords with one Honedge)
  const wantMark = (x) => {
    const ws = built.issues.filter((i) => i.rule === 'want' && i.cards.includes(x.id));
    return ws.length ? `<div class="build-gap build-want" title="${esc(ws.map((i) => i.message).join('\n'))}">⚠ ${ws.some((i) => i.message.endsWith('does no damage.')) ? 'Does no damage' : 'Needs more cards'}</div>` : '';
  };
  function showDeck() {
    const { cards, swapped } = deckWith(pairs.length), total = [...cards.values()].reduce((t, x) => t + x.qty, 0);
    const excess = (id, qty) => {
      const extra = qty - (built.basic_stock?.[id] ?? qty);
      return extra > 0 ? ` · ${extra} beyond your collection` : '';
    };
    const mine = new Map();
    for (const i of swapped) for (const x of pairs[i].ins) mine.set(x.id, `${x.id === pairs[i].c.id ? pairs[i].c.reason + " · " : ""}Your pick, in place of ${pairs[i].outs.map((o) => `one ${o.name}`).join(' and ')}`);
    $d('.wiz-3').innerHTML = `<p class="muted"><b>${esc(built.name)}</b> · ${total} of ${built.size} cards${swapped.length ? ` · ${swapped.length} of your picks in it` : ''}</p>
      ${total < built.size ? `<p class="trial-warn">⚠ ${built.size - total} short: your collection has nothing more that fits${localStorage.getItem('labBuildInUse') !== '0' ? '' : ' and is free'}. Create makes it as it is.</p>` : ''}
      ${built.issues.map((i) => `<p class="trial-warn">⚠ ${esc(i.message)}</p>`).join('')}
      <div class="results build-tiles">${[...cards.values()].map(({ card: x, qty }) => `<div class="build-tile" data-gap-card="${esc(x.id)}">${cardTile(x)}<div class="build-why"><b>${qty}×</b> ${esc(mine.get(x.id) || why.get(x.id) || '')}${excess(x.id, qty)}</div>${wantMark(x)}</div>`).join('')}</div>
      <div class="wiz-foot"><button type="button" data-go="2">‹ Back</button><button type="button" class="primary" id="bCreate">Create</button></div>`;
    // A card whose effects test battles don't all play: the rounds may have undersold it
    const shown = [...cards.values()].map(({ card: x }) => x);
    battleGaps(game, shown).then((gaps) => {
      for (const el of $d('.wiz-3').querySelectorAll('[data-gap-card]')) {
        const gs = gaps[el.dataset.gapCard];
        if (gs && !el.querySelector('.build-gap:not(.build-want)')) el.insertAdjacentHTML('beforeend', `<div class="build-gap" title="${esc(gs.map((g) => g.text).join('\n'))}">⚠ Not all played in test battles</div>`);
      }
    });
  }
  dlg.addEventListener('close', () => {
    stop = true;
    if (built && !done) api(`/api/decks/${built.deck_id}`, { method: 'DELETE' }).catch(() => {});   // never shown: gone
    dlg.remove();
  });
  dlg.addEventListener('click', (ev) => {
    if (ev.target.closest('.dialog-x')) return dlg.close();
    if (ev.target.closest('#bStop')) { stop = true; ev.target.disabled = true; ev.target.textContent = 'Stopping after this test…'; return; }
    const go = ev.target.closest('[data-go]');
    if (go) return show(Number(go.dataset.go));
    const side = ev.target.closest('[data-pick]');
    if (side) { picks[at] = side.dataset.pick; at++; return showPair(); }
    if (ev.target.closest('[data-prev]')) {
      do at--; while (at > 0 && picks[at] === 'gone');
      return showPair();
    }
    if (ev.target.closest('#bCreate')) return create(ev.target.closest('#bCreate'));
    const t = ev.target.closest('.card[data-id]');
    if (t) showCardFrom(t.closest('.wiz-1, .wiz-3').querySelectorAll('.card[data-id]'), t, (n) => ({ game, id: n.dataset.id }));
  });
  // Rounds: up to one per different card owned; the time, from the last build's rounds (a guess before one)
  const showT = () => {
    const r = Number($d('#bThorough').value), mins = Math.max(1, Math.round(r * (Number(localStorage.getItem('labBuildRoundMs')) || BUILD_ROUND_MS) / 60000));
    const time = mins < 120 ? `${mins} min` : `${Math.round(mins / 60)} h`;
    $d('#bThoroughOut').textContent = `${r} · about ${time}`;
    $d('.build-eta').hidden = mins <= BUILD_WARN_MIN;
    $d('.build-eta').textContent = '⚠ Over an hour: Stop keeps the deck so far';
  };
  if (battles) {
    $d('#bThorough').oninput = showT; showT();
    api(`/api/games/${encodeURIComponent(game)}/lab-owned`).then((o) => { $d('#bThorough').max = Math.max(1, o.cards); showT(); }).catch(() => {});
  }

  $d('#bRun').onclick = async () => {
    const inUse = $d('#bInUse').checked;
    const unlimitedBasics = !!$d('#bBasics')?.checked;
    if (basicLabel) localStorage.setItem('labUnlimitedBasics', unlimitedBasics ? '1' : '0');
    const rounds = battles ? Number($d('#bThorough').value) : 0;
    localStorage.setItem('labBuildInUse', inUse ? '1' : '0');
    if (battles) localStorage.setItem('labBuildRounds', rounds);
    $d('.build-setup').hidden = true;
    const out = $d('.build-out');
    out.innerHTML = `<p class="muted build-head">Filling a first deck from your collection…</p>
      <ol class="best-rows build-rounds">${Array.from({ length: rounds }, (_, i) => `<li class="best-row stencil" data-round="${i + 1}"><span class="best-name">Round ${i + 1}</span>
        <span class="best-what muted">Waiting</span><span class="best-gain"></span><div class="tr-progress"><i></i></div></li>`).join('')}</ol>
      ${rounds ? '<div class="wiz-foot wiz-foot-one"><button type="button" id="bStop">Stop and keep the deck so far</button></div>' : ''}`;
    try {
      built = await api(`/api/games/${encodeURIComponent(game)}/lab-build`, { method: 'POST', body: { ...target, include_in_use: inUse, unlimited_basics: unlimitedBasics } });
    } catch (err) { out.innerHTML = `<p class="trial-warn">⚠ ${esc(err.message)}</p>`; return; }
    if (stop) return;
    const head = out.querySelector('.build-head');
    if (fromDeck) {
      for (const c of source.cards) why.set(c.id, 'Starting card');
    }
    for (const s of built.steps) if (!why.has(s.id)) why.set(s.id, s.reason);
    const tried = new Set(), kept = [];
    let alone = null;   // the deck's cards, missed least first (each out alone), for line swaps
    const started = performance.now();
    let r = 0;
    if (built.short) out.querySelector('.build-rounds').replaceChildren();
    for (r = 1; !built.short && r <= rounds && !stop; r++) {
      const row = out.querySelector(`[data-round="${r}"]`), what = row.querySelector('.best-what'), bar = row.querySelector('.tr-progress i');
      row.classList.remove('stencil'); row.classList.add('busy');
      head.textContent = `Round ${r} of ${rounds}${r > 1 ? ` · about ${Math.max(1, Math.round((performance.now() - started) / (r - 1) * (rounds - r + 1) / 60000))} min left` : ''}`;
      try {
        const cands = await api(`/api/decks/${built.deck_id}/lab-candidates?include_in_use=${inUse}`);
        const c = cands.find((x) => !tried.has(x.id));
        if (!c) {
          row.classList.remove('busy'); row.classList.add('skipped');
          what.textContent = 'Nothing more in your collection to try';
          out.querySelectorAll('.best-row.stencil').forEach((x) => x.remove());
          break;
        }
        tried.add(c.id);
        const ins = c.line.map((x) => x.id), k = ins.length, top = c.line[k - 1].name;
        const go = (body, n = BUILD_GAMES, seed = r * 1000) => api(`/api/decks/${built.deck_id}/trial`, { method: 'POST', body: { card_id: c.id, n, seed, opponents: oppIds, ...body } });
        let oppIds = built.opponents;
        what.textContent = `Trying ${c.name} (${c.reason})`;
        const base = await go({});
        oppIds = base.opponents ? base.opponents.map((o) => o.id) : null;
        // the deck's resource cards were set first: only another resource card takes one's place
        const swaps = base.swaps.filter((sw) => !built.kept.includes(sw.id) && !ins.includes(sw.id) && (!sw.resource || c.resource));
        // A line of k cards goes in for k deck cards: sets of k from the cards the deck misses least, measured once
        // per deck (each card out alone, the same games) until a kept swap changes it
        const needAlone = k > 1 && !alone;
        const sets = k === 1 ? null : choose(Math.min(TRIAL_LEAST, swaps.length), k);
        const steps = (k === 1 ? swaps.length : (needAlone ? swaps.length : 0) + sets) + 2;
        let n = 0;
        const tick = (label) => { bar.style.width = `${Math.round(100 * ++n / steps)}%`; what.textContent = label; };
        if (swaps.length < k) {
          row.classList.remove('busy');
          row.classList.add('skipped');
          what.textContent = `Keeping your starting cards leaves too few slots for ${c.name}`;
          continue;
        }
        if (needAlone) {
          const rs = [];
          for (const sw of swaps) {
            if (stop) break;
            rs.push({ sw, res: await api(`/api/decks/${built.deck_id}/trial`, { method: 'POST', body: { card_id: c.id, n: BUILD_GAMES, seed: 0, opponents: oppIds, outs: [sw.id], ins: [] } }) });
            tick(`Line ${c.name}: which cards the deck misses least · ${rs.length} of ${swaps.length}`);
          }
          if (!stop) alone = rs.sort((a, b) => labScore(b.res) - labScore(a.res)).map((x) => x.sw);
        }
        const outSets = k === 1 ? swaps.map((sw) => [sw])
          : combinations((alone || []).filter((sw) => swaps.some((x) => x.id === sw.id)).slice(0, TRIAL_LEAST), k);
        const rs = [];
        for (const outs of outSets) {
          if (stop) break;
          rs.push({ outs, res: await go({ outs: outs.map((x) => x.id), ins }) });
          tick(k === 1 ? `Trying ${c.name} in place of each card · ${rs.length} of ${outSets.length}`
            : `Line ${c.name} in for ${k} cards the deck misses least · ${rs.length} of ${outSets.length}`);
        }
        if (stop || !rs.length) { row.classList.remove('busy'); row.classList.add('skipped'); what.textContent = stop ? 'Stopped' : `Trying ${c.name}: nothing to swap it for`; continue; }
        rs.sort((a, b) => labScore(b.res) - labScore(a.res));
        const best = rs[0], outText = best.outs.map((x) => `one ${esc(x.name)}`).join(' and ');
        what.textContent = `Rechecking ${c.name} in place of ${best.outs.map((x) => x.name).join(' and ')} on new games…`;
        const seed = TRIAL_RECHECK_SEED + r * 1000;
        const base2 = await go({}, TRIAL_RECHECK_GAMES, seed);
        bar.style.width = `${Math.round(100 * ++n / steps)}%`;
        const best2 = await go({ outs: best.outs.map((x) => x.id), ins }, TRIAL_RECHECK_GAMES, seed);
        bar.style.width = '100%';
        const gain = labScore(best2) - labScore(base2), played = (best2.played_in || {})[c.id] || 0;
        const keep = gain > LAB_BAND && played > 0;
        row.classList.remove('busy'); row.classList.add(keep ? 'good' : gain < -LAB_BAND ? 'bad' : 'even');
        row.querySelector('.best-gain').innerHTML = `<b>${labSigned(gain)}</b> <span class="muted">${best2.wins[0]} vs ${base2.wins[0]}</span>`;
        if (keep) {
          await api(`/api/decks/${built.deck_id}/lab-swap`, { method: 'POST', body: { outs: best.outs.map((x) => x.id), ins } });
          alone = null;   // the deck changed: what it misses least is measured again
          kept.push({ r, c, outs: best.outs });
          c.line.forEach((x) => why.set(x.id, `${x.id === c.id ? c.reason + " · " : ""}Round ${r}: ${k > 1 ? `the ${c.name} line ` : ''}in place of ${best.outs.map((o) => `one ${o.name}`).join(' and ')}`));
          what.innerHTML = `✔ Kept: ${esc(c.name)} in place of ${outText}<span class="muted"> · ${esc(top)} played in ${played} of ${TRIAL_RECHECK_GAMES}</span>`;
        } else {
          if (played && gain >= -LAB_BAND) pairs.push({ r, c, gain, outs: best.outs, ins: c.line.map((x, i) => (i === k - 1 ? c : x)) });
          what.innerHTML = `✖ Not kept: ${esc(c.name)}${k > 1 ? ' line' : ''}'s best swap (for ${outText}) ${played ? (gain < -LAB_BAND ? 'lost games' : 'is not an obvious win') : (k > 1 ? `never got ${esc(top)} into play` : 'was never played')}`;
        }
      } catch (err) {
        row.classList.remove('busy'); row.classList.add('skipped');
        what.textContent = `Round not played: ${err.message}`;
      }
    }
    if (!dlg.open) return;
    out.querySelectorAll('.best-row.stencil').forEach((x) => x.remove());
    out.querySelector('#bStop')?.parentElement.remove();
    deck0 = await api(`/api/decks/${built.deck_id}`);
    const total = deck0.cards.reduce((t, x) => t + x.quantity, 0), playedRounds = out.querySelectorAll('.best-row:not(.skipped)').length;
    if (playedRounds) localStorage.setItem('labBuildRoundMs', Math.round((performance.now() - started) / playedRounds));
    head.innerHTML = `<b>${esc(built.name)}</b> · ${total} of ${built.size} cards${playedRounds ? ` · ${kept.length} of ${playedRounds} round${playedRounds === 1 ? '' : 's'} changed it · ${Math.round((performance.now() - started) / 1000)} s` : ''}`;
    pairs = pairs.sort((a, b) => b.gain - a.gain).slice(0, BUILD_PAIRS);
    const pairIds = [...new Set(pairs.flatMap((pr) => [...pr.outs, ...pr.ins].map((x) => x.id)))];
    if (pairIds.length) usedBy = await api(`/api/decks/${built.deck_id}/in-use?ids=${pairIds.map(encodeURIComponent).join(',')}`).catch(() => ({}));
    out.insertAdjacentHTML('beforeend', `${built.short ? `<p class="trial-warn">⚠ ${built.short} short: your collection has nothing more that fits${inUse ? '' : ' and is free'}.</p>` : ''}
      ${built.issues.length ? `<p class="trial-warn">⚠ ${built.issues.map((i) => esc(i.message)).join(' · ')}</p>` : ''}
      <div class="dialog-actions"><button type="button" class="primary" data-go="${pairs.length ? 2 : 3}">Next ›</button></div>`);
    show(pairs.length ? 2 : 3);
  };
  // Create: the picked swaps go into the deck, which becomes a draft, and opens
  async function create(btn) {
    btn.disabled = true; btn.textContent = 'Creating…';
    try {
      for (const i of deckWith(pairs.length).swapped) {
        await api(`/api/decks/${built.deck_id}/lab-swap`, { method: 'POST', body: { outs: pairs[i].outs.map((x) => x.id), ins: pairs[i].ins.map((x) => x.id) } });
      }
      await api(`/api/decks/${built.deck_id}/lab-finish`, { method: 'POST' });
    } catch (err) { btn.disabled = false; btn.textContent = 'Create'; return alert(err.message); }
    done = true;
    document.querySelectorAll('dialog[open]').forEach((d) => d.close());
    location.hash = `#/deck/${built.deck_id}`;
  }
  dlg.showModal();
}
