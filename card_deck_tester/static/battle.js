// --- Battle ----------------------------------------------------------------------------
// Two decks played by the game's AI; the server records every step and this page replays them. "Play"
// makes You a person: the server replays the game from its seed with your choices so far and stops at the next one
// (b.pending: a prompt and its options); this page animates what happened since, then asks.
// Each card copy is one absolutely placed piece on the board: the zones draw empty slots, each
// render puts the pieces on their slots, and a CSS transition slides them there.

// Card width by zone kind: the seat you watch from is full size, the other side a compact strip
const BT_SIZE = { full: { slot: 110, row: 80, hand: 62, pile: 60, spread: 38 }, compact: { slot: 84, row: 64, hand: 30, pile: 40, spread: 24 } };
const BT_SPEEDS = [0.5, 1, 2, 4];
const btHeight = (w) => Math.round(w * 88 / 63);

// The table after each step, from the start (all in the deck) through every op
function btStates(b) {
  let s = { z: [0, 1].map((p) => structuredClone(b.start[p])), att: {}, und: {}, marks: {}, lim: {}, limBase: {}, tags: {}, turn: 0, p: null, winner: undefined };
  const states = [s];
  const owner = (uid) => b.pieces[uid].owner;
  const lift = (uid) => {
    for (const side of s.z) for (const k in side) { const i = side[k].indexOf(uid); if (i >= 0) return side[k].splice(i, 1); }
    for (const m of [s.att, s.und]) for (const k in m) { const i = m[k].indexOf(uid); if (i >= 0) return m[k].splice(i, 1); }
  };
  const where = (uid) => {
    for (const side of s.z) for (const k in side) { const i = side[k].indexOf(uid); if (i >= 0) return [side[k], i]; }
    return [null, -1];
  };
  for (const step of b.steps) {
    s = structuredClone(s);
    for (const op of step.ops) {
      if (op.op === 'move') {
        lift(op.uid);
        const z = s.z[owner(op.uid)][op.zone];
        op.top ? z.unshift(op.uid) : z.push(op.uid);
        if (op.spill) { s.att[op.uid] = []; s.und[op.uid] = []; s.marks[op.uid] = 0; }
      } else if (op.op === 'attach') {
        lift(op.uid);
        (s.att[op.on] ||= []).push(op.uid);
      } else if (op.op === 'stack') {
        lift(op.uid);
        const [z, i] = where(op.on);
        if (z) z[i] = op.uid;
        s.und[op.uid] = [...(s.und[op.on] || []), op.on];
        s.att[op.uid] = s.att[op.on] || [];
        s.marks[op.uid] = s.marks[op.on] || 0;
        s.und[op.on] = []; s.att[op.on] = []; s.marks[op.on] = 0;
      } else if (op.op === 'swap') {
        const [za, ia] = where(op.a), [zb, ib] = where(op.b);
        if (za && zb) { za[ia] = op.b; zb[ib] = op.a; }
      } else if (op.op === 'marks') s.marks[op.uid] = op.n;
      else if (op.op === 'limit') { s.lim[op.uid] = op.n; s.limBase[op.uid] = op.base; }
      else if (op.op === 'tags') s.tags[op.uid] = op.tags;
      else if (op.op === 'shuffle') s.z[op.p][op.zone] = [...op.order];
      else if (op.op === 'turn') { s.turn = op.n; s.p = op.p; }
      else if (op.op === 'end') s.winner = op.winner;
    }
    states.push(s);
  }
  return states;
}

// `deckId`: a deck to play as You (from a deck page or row). The opponent starts on Random: Same Tag: each new game draws
// one of the game's other decks that shares a tag with yours (none: any of them).
async function renderBattle(deckId) {
  const view = pageView();
  const games = GAMES.filter((g) => g.battles);
  if (!games.length) { view.innerHTML = '<p class="muted">No game here has test battles yet.</p>'; return; }
  const decks = (await api('/api/decks')).filter((d) => games.some((g) => g.key === d.game));
  if (decks.length < 1) { view.innerHTML = '<p class="muted">Make a deck first: a battle plays two decks against each other.</p>'; return; }
  let saved = JSON.parse(localStorage.getItem('battleDecks') || '[]');
  if (deckId && decks.some((d) => d.id === deckId)) saved = [deckId];
  const pick = (i) => (decks.find((d) => d.id === saved[i]) || decks[Math.min(i, decks.length - 1)]).id;
  const options = (sel) => decks.map((d) => `<option value="${d.id}"${d.id === sel ? ' selected' : ''}>${esc(d.name)}</option>`).join('');
  // Random: <tag>: one of the decks with that tag, drawn again for each game
  const tagged = [...new Set(decks.flatMap((d) => d.tags || []))].sort((x, y) => x.localeCompare(y));
  const tagOptions = () => tagged.map((t) => `<option value="tag:${esc(t)}">Random: ${esc(t)}</option>`).join('');

  view.innerHTML = `
    <div class="bt-page">
      <div class="row bt-setup">
        <label>You <select id="btA">${options(pick(0))}${tagOptions()}</select></label>
        <label>Opponent <select id="btB"><option value="random">Random</option><option value="sametag" selected>Random: Same Tag</option>${tagOptions()}${options(null)}</select></label>
        <label>Seed <input id="btSeed" type="number" placeholder="random" style="width:110px"></label>
        <button class="primary" id="btLive" title="You play your deck against the AI">Play</button>
        <button class="primary" id="btPlay" title="Watch the AI play both decks">Simulate</button>
      </div>
      <details class="bt-friends" id="btFriends"></details>
      <div class="bt-main">
        <div class="bt-board" id="btBoard"><p class="muted bt-wait">Dealing…</p></div>
        <div class="bt-side-panel">
          <div class="row bt-controls">
            <button class="small" id="btStart" title="Back to the start">|◀</button>
            <button class="small" id="btBack" title="Step back">◀</button>
            <button class="small bt-playpause" id="btToggle" title="Play / pause">▶</button>
            <button class="small" id="btNext" title="Step">▶|</button>
            <select id="btSpeed" title="Speed">${BT_SPEEDS.map((x) => `<option value="${x}"${x === 1 ? ' selected' : ''}>${x}×</option>`).join('')}</select>
          </div>
          <select id="btSeat" title="Whose side is shown full size, hand face up"></select>
          <select id="btTallSide" title="Which side of the table the big card stands on" hidden></select>
          <label class="bt-opt" title="A card whose status turns it (the game says which) is drawn turned sideways or upside down; off, the status shows only in its words on the card"><input type="checkbox" id="btTurnLooks"> Turn cards by their status</label>
          <input type="range" id="btScrub" min="0" max="0" value="0">
          <p class="muted bt-status" id="btStatus">&nbsp;</p>
          <ol class="bt-log" id="btLog"></ol>
          <!-- your moves at the bottom, beside your side of the table; the log above fills what is left -->
          <div class="bt-move" id="btMove" hidden></div>
        </div>
      </div>
    </div>`;
  const $ = (id) => view.querySelector('#' + id);
  const board = $('btBoard'), logEl = $('btLog'), scrub = $('btScrub');
  // Random: one of the other decks for your deck's game (yours only when it is the only one), drawn once per game
  // ("Random: <tag>": one of that tag's decks, the opponent's from your deck's game and not yours when it can be)
  const any = (list) => list[Math.floor(Math.random() * list.length)];
  const withTag = (v) => decks.filter((d) => (d.tags || []).includes(v.slice(4)));
  const chosen = () => {
    const av = $('btA').value, a = av.startsWith('tag:') ? any(withTag(av)).id : Number(av), game = decks.find((d) => d.id === a)?.game;
    const bv = $('btB').value;
    if (bv !== 'random' && bv !== 'sametag' && !bv.startsWith('tag:')) return [a, Number(bv)];
    const mine = decks.find((d) => d.id === a)?.tags || [];
    const kin = decks.filter((d) => d.game === game && d.id !== a && (d.tags || []).some((t) => mine.includes(t)));
    if (bv === 'sametag' && kin.length) return [a, any(kin).id];   // Random: Same Tag (no deck shares one: Random)
    const same = (bv.startsWith('tag:') ? withTag(bv) : decks).filter((d) => d.game === game), others = same.filter((d) => d.id !== a);
    const from = others.length ? others : same.length ? same : [decks.find((d) => d.id === a)];
    return [a, any(from).id];
  };
  const gameKey = () => decks.find((d) => d.id === chosen()[0])?.game;

  let b = null, states = [], at = 0, timer = null, speed = 1, els = {}, zoneEls = {}, mid = null;
  // A game you play: {decks, seed, choices}; `busy`: waiting or animating
  let live = null, busy = false;
  // Closing or reloading the tab mid-game asks first (the browser's own 'Leave site?'): a game you play lives only here
  window.onbeforeunload = (e) => {
    if (!view.isConnected || !live || !b || !states.length || states[states.length - 1].winner !== undefined) return;
    e.preventDefault();
    e.returnValue = '';
  };
  // Watch from player 0, player 1, or 'current' (whoever's turn it is, swapping sides each turn)
  let watch = localStorage.getItem('battleSeat') || '0';
  let seat = watch === 'current' ? 0 : Number(watch);   // the side shown full size, at the bottom
  const me = () => (live ? live.seat ?? 0 : seat);
  // A game you play: both sides (yours at the bottom), or one side only, filling the board: yours, or the current
  // player's (it turns to whoever acts, and back to you when the game waits on you); the current player's on a phone,
  // where the far side was a small strip. One side only: the middle line's button shows the other side, until the side
  // shown would change anyway
  const phoneSized = () => matchMedia('(max-width: 640px), (max-height: 500px)').matches;
  const liveWatch = () => localStorage.getItem('battleLiveView') || (phoneSized() ? 'current' : 'both');
  const single = () => !!live && watch !== 'both';
  let peek = false, peekBase = null;     // showing the other side; the side it was the other of
  // the side to show for the table `s`
  function wantSeat(s) {
    if (!live) return watch === 'current' ? (s.p ?? seat) : Number(watch);
    if (watch === 'both') return me();
    const turn = s === states[states.length - 1] && b.pending && b.pending.p === me() ? me() : s.p;
    const base = watch === 'current' && turn != null ? turn : me();
    if (base !== peekBase) { peek = false; peekBase = base; }
    return peek ? 1 - base : base;
  }
  const seatOptions = () => (live
    ? [['both', 'Both sides'], ['mine', 'Your side only'], ['current', 'Current player only']]
    : [...b.names.map((n, p) => [String(p), `Watch from ${n}`]), ['current', 'Watch the current player']])
    .map(([v, t]) => `<option value="${v}"${v === watch ? ' selected' : ''}>${esc(t)}</option>`).join('');
  // playing it yourself, your hand is bigger: you read it to choose
  // `k`: how much bigger than the base sizes everything is drawn, fitted to the window (see fit)
  let k = 1;
  const hovers = () => !matchMedia('(hover: none)').matches;     // a mouse, not a touch screen
  let tallSide = localStorage.getItem('battleTallSide') || 'right';
  let turnLooks = localStorage.getItem('battleTurnLooks') === '1';     // off unless chosen: some people find turned cards hard to read
  let tallW = {};     // a tall zone's card width, set as the board is drawn
  let midObs = null, midH = 0;     // watching the middle line's height; its height when the cards were placed
  const BULGE_TUCK = 0.14;     // a tall card's strip for what is tucked under it, as a share of its height (others: 0.3)
  const zoneW = (key, p, kind) => tallW[key] || sizeOf(p, kind);
  const sizeOf = (p, kind) => Math.round(k * (live && kind === 'hand' && Number(p) === seat && seat === me() ? 92 : BT_SIZE[Number(p) === seat ? 'full' : 'compact'][kind] || 40));
  // The board fills the row beside the side panel; its cards grow until the board fills the window's height (no
  // scrolling), as long as a full Bench still fits across the middle column
  function fit() {
    if (!b) return;
    const main = view.querySelector('.bt-main'), panel = view.querySelector('.bt-side-panel');
    const narrow = matchMedia('(max-width: 640px)').matches;     // a phone: the panel goes under the board, which takes the width
    // a phone held sideways: the board beside a narrower panel, as tall as the screen (boardToTop scrolls it up there)
    const short = matchMedia('(max-height: 500px)').matches;
    const width = narrow ? main.clientWidth : Math.max(short ? 400 : 720, main.clientWidth - panel.offsetWidth - 16);
    // one side only on a phone: stacked down the screen (the big card over its lines, the side columns under them), as
    // tall as the screen
    const stack = narrow && single();
    board.classList.toggle('bt-single', single());
    board.classList.toggle('bt-stack', stack);
    const availH = short || stack ? innerHeight - 16 : innerHeight - board.getBoundingClientRect().top - 16;
    const least = short ? 0.36 : 0.6;     // the smallest the cards go (a tap shows any card big)
    board.style.width = `${width}px`;
    const centre = Math.max(...[0, 1, 2].map((n) => b.zones.filter((z) => z.area === 'center' && z.line === n && !z.tall)     // the widest line of the middle column
      .reduce((sum, z) => sum + (z.kind === 'row' ? (z.size || 5) * (BT_SIZE.full.row + 6) : BT_SIZE.full[z.kind] || 0) + 24, 0)))
      + (b.zones.some((z) => z.area === 'center' && z.tall) ? 2.2 * BT_SIZE.full.row : 0);     // and a tall card beside them
    const widest = Math.max(...[0, 1, 2].map((n) => b.zones.filter((z) => z.area === 'center' && z.line === n && !z.tall)
      .reduce((sum, z) => sum + (z.kind === 'row' ? (z.size || 5) * (BT_SIZE.full.row + 6) : BT_SIZE.full[z.kind] || 0) + 24, 0)));
    const most = stack ? Math.min(3, (width - 40) / (widest + 20)) : Math.min(3, (width - 60) / (2 * 130 + centre + 40));
    k = most;
    for (let i = 0; i < 8; i++) {      // drawn at k, then shrunk until it fits (labels and gaps don't shrink, so it takes a few goes)
      board.style.setProperty('--k', k);
      draw(states[at], false);
      const h = board.offsetHeight;
      if (h <= availH || k <= least) break;
      k = Math.max(least, k * availH / h * 0.98);
    }
    panel.style.height = narrow ? '' : `${board.offsetHeight}px`;     // the log fills what the panel has left, however tall the move box grows
  }
  // On a phone held sideways the header and setup take most of the screen: a new game scrolls them away
  const boardToTop = () => { if (matchMedia('(max-height: 500px)').matches || board.classList.contains('bt-stack')) board.scrollIntoView({ block: 'start' }); };
  const dur = () => Math.round(450 / speed);

  // --- Drawing ---
  function buildBoard() {
    // a tall zone stands on the right (the default) or the left of the lines beside it, both sides alike
    const tallZ = b.zones.find((z) => z.tall), sideSel = $('btTallSide');
    sideSel.hidden = !tallZ;
    if (tallZ) sideSel.innerHTML = ['right', 'left'].map((x) => `<option value="${x}"${x === tallSide ? ' selected' : ''}>${esc(tallZ.label)} on the ${x}</option>`).join('');
    board.classList.toggle('bt-tall-right', tallSide === 'right');
    board.classList.toggle('bt-turns', turnLooks);
    const side = (p) => {
      const areas = ['left', 'center', 'right'].map((area) => {
        const zone = (z) => `
          <div class="bt-zone bt-k-${z.kind}${z.tall ? ' bt-tall' : ''}${z.main ? ' bt-main-zone' : ''}" data-p="${p}" data-z="${esc(z.key)}">
            ${z.main ? `<div class="bt-zlabel">${esc(z.label)}</div>` : ''}${['pile', 'spread'].includes(z.kind) ? `<div class="bt-zlabel">${esc(z.label)} <b></b></div>` : ''}
            <div class="bt-slots"></div>
          </div>`;
        const zs = b.zones.filter((z) => z.area === area && !z.tall), tall = b.zones.filter((z) => z.area === area && z.tall);
        const lines = [...new Set(zs.map((z) => z.line))].sort((x, y) => x - y);    // zones on one line sit side by side
        const rows = lines.map((n) => `<div class="bt-line">${zs.filter((z) => z.line === n).map(zone).join('')}</div>`).join('');
        // a tall zone stands beside the lines, as tall as they are together
        return `<div class="bt-area bt-${area}">${tall.length ? `<div class="bt-tallrow">${tall.map(zone).join('')}<div class="bt-lines">${rows}</div></div>` : rows}</div>`;
      }).join('');
      return `<div class="bt-player ${p === seat ? 'bottom' : 'top compact'}" data-p="${p}">
        <div class="bt-name">${esc(b.names[p])}</div><div class="bt-grid">${areas}</div></div>`;
    };
    const one = single();
    // the other side's front card, small, on it: what you'd attack (or what attacks you), its damage and its most (HP)
    const peekBtn = one ? `<button type="button" class="small bt-peek" title="Show the other side of the table"><span class="bt-peek-card"><i hidden></i></span>`
      + `<span class="bt-peek-txt">${peek ? `Back to ${esc(b.names[1 - seat])}` : `See ${esc(b.names[1 - seat])}`}<small class="bt-peek-hp"></small></span></button>` : '';
    board.innerHTML = `${one ? '' : side(1 - seat)}<div class="bt-mid"><span class="bt-turn"></span><span class="bt-ask"></span><span class="bt-coin"></span>${peekBtn}</div>${side(seat)}
      <div class="bt-dim" hidden></div><div class="bt-banner" hidden></div><div class="bt-end" hidden></div><div class="bt-flips" hidden></div><div class="bt-show" hidden></div><button type="button" class="bt-next" data-next hidden></button>`;
    zoneEls = {};
    board.querySelectorAll('.bt-zone').forEach((z) => { zoneEls[`${z.dataset.p}/${z.dataset.z}`] = z; });
    mid = board.querySelector('.bt-mid');
    // the middle line's words (the prompt, the coin, the other side's button) are set after the cards are placed: when they
    // wrap to another line, everything under it moves down, so the cards are placed again (not sliding)
    midObs?.disconnect();
    midObs = new ResizeObserver(() => { if (b && states[at] && mid.isConnected && mid.offsetHeight !== midH) draw(states[at], false); });
    midObs.observe(mid);
    els = {};
    for (const uid in b.pieces) {
      const card = b.cards[b.pieces[uid].card];
      const el = document.createElement('div');
      el.className = 'bt-card';
      el.dataset.uid = uid;
      el.innerHTML = `<div class="bt-face">${card.image ? `<img src="${esc(card.image)}" alt="${esc(card.name)}" loading="eager">` : `<span>${esc(card.name)}</span>`}</div>
        <div class="bt-back"></div><span class="bt-marks" hidden></span><span class="bt-lim" hidden></span><span class="bt-tags"></span>`;
      el.title = card.name;
      board.appendChild(el);
      els[uid] = el;
    }
  }

  // A card's tags: a coin each (its longest word on one line), its colour from the game's look for it: an aura's colour,
  // blue for a shield, slate for a turn; and how they make it look (the game's `looks`): a shield bubble, turned, or an
  // aura of a colour (the first one)
  const tagCoin = (el, tag) => [...el.querySelectorAll('.bt-tags span')].find((x) => x.title === tag);     // one tag's coin on a card
  function paintTags(el, tags) {
    const coin = (x) => { const l = b.looks?.[x]; return !l ? '#6b3fa0' : l === 'shield' ? '#2f7fc8' : ['left', 'right', 'upside-down'].includes(l) ? '#4a5a78' : l; };
    const tagsEl = el.querySelector('.bt-tags'), tagsNow = tags.join('\n');
    if (tagsEl.dataset.now !== tagsNow) {                // redrawn only when they change, so a coin pops in once
      tagsEl.dataset.now = tagsNow;
      const size = tags.length > 2 ? 30 : 36;     // % of the card's width
      tagsEl.innerHTML = tags.map((x) => `<span style="--coin:${esc(coin(x))}; width:${size}cqw; font-size:${Math.min(7.5, (size - 5) / (0.6 * Math.max(...x.split(' ').map((w) => w.length))))}cqw" title="${esc(x)}">${esc(x)}</span>`).join('');
    }
    const looks = tags.map((x) => b.looks?.[x]).filter(Boolean);
    el.classList.toggle('look-shield', looks.includes('shield'));
    el.classList.toggle('look-left', looks.includes('left'));
    el.classList.toggle('look-right', looks.includes('right'));
    el.classList.toggle('look-flip', looks.includes('upside-down'));
    const aura = looks.find((x) => !['shield', 'left', 'right', 'upside-down'].includes(x));
    el.classList.toggle('look-aura', !!aura);
    el.style.setProperty('--aura', aura || 'transparent');
  }
  function draw(s, animate) {
    // the turn passed, or (playing) the game waits on you, or the other side asked for: swap sides, without sliding every card
    const want = wantSeat(s);
    if (want !== seat) {
      seat = want;
      buildBoard();
      animate = false;
    }
    board.classList.toggle('bt-still', !animate);
    board.style.setProperty('--bt-dur', `${dur()}ms`);
    const kinds = Object.fromEntries(b.zones.map((z) => [z.key, z]));
    const mainKeys = b.zones.filter((z) => z.main).map((z) => z.key);
    // Empty slots, one per top-level card (a "slot" zone always keeps one); tall zones last, sized to the lines beside them
    tallW = {};
    // the lines beside a tall card are as wide as your widest sized line (a full Bench), both sides alike: the two tall
    // cards stand head to head, and the lines don't stretch across the table leaving an empty third
    const tallZ = b.zones.find((z) => z.tall);
    const linesW = !tallZ ? 0 : Math.max(0, ...[...new Set(b.zones.filter((z) => z.area === tallZ.area && !z.tall).map((z) => z.line))].map((n) => {
      const zs = b.zones.filter((z) => z.area === tallZ.area && !z.tall && z.line === n);
      return zs.reduce((sum, z) => sum + (z.size ? z.size * (sizeOf(seat, z.kind) + 6) - 6 : 0), 0) + (zs.length - 1) * Math.round(24 * k);
    }));
    if (linesW > 0) board.style.setProperty('--bt-lines-w', `${linesW}px`); else board.style.removeProperty('--bt-lines-w');
    // tall zones last, yours before the other side's: theirs is drawn as big as yours, head to head
    const rank = (key) => (kinds[key.split('/')[1]].tall ? 1 + (Number(key.split('/')[0]) !== seat) : 0);
    const order = Object.entries(zoneEls).sort(([x], [y]) => rank(x) - rank(y));
    for (const [key, zel] of order) {
      const [p, zk] = key.split('/'), z = kinds[zk], list = s.z[p][zk];
      if (z.tall) {
        const col = zel.parentElement.querySelector(':scope > .bt-lines');
        tallW[key] = tallW[`${seat}/${zk}`] || (board.classList.contains('bt-stack') ? Math.round(2.2 * sizeOf(p, 'row'))     // over its lines, stacked
          : Math.max(sizeOf(p, 'row'), Math.round(col.offsetHeight / (single() ? 1 + BULGE_TUCK : 1.3) * 63 / 88)));    // 1.3: room below for what is tucked under it (one side only: it doesn't bulge, so as tall as its lines with a thin strip)
      }
      const w = zoneW(key, p, z.kind), h = btHeight(w);
      const slots = zel.querySelector('.bt-slots');
      // a card's height, plus room below for what is tucked under cards in a slot or row
      // (a tall card stacked over its lines: only the strip its tucked cards show, BULGE_TUCK, and a little)
      const tuck = z.tall && board.classList.contains('bt-stack') ? Math.round(h * (BULGE_TUCK + 0.04)) : ['slot', 'row'].includes(z.kind) ? Math.round(h * 0.3) : 0;
      Object.assign(slots.style, { minHeight: `${h + tuck}px`, paddingBottom: `${tuck}px` });
      if (z.kind === 'spread') slots.style.gridTemplateColumns = `repeat(2, ${w}px)`;
      if (z.size) slots.style.minWidth = `${z.size * (w + 6) - 6}px`;     // room for a full row, so what sits beside it stays put
      // a row with a size shows all its places, the empty ones dashed
      const n = ['pile', 'slot'].includes(z.kind) ? 1 : z.kind === 'row' && z.size ? Math.max(z.size, list.length) : list.length;
      if (slots.children.length !== n) slots.innerHTML = Array(n).fill('<div class="bt-slot"></div>').join('');
      // sized every draw: fit draws at a few sizes, and a slot kept from a bigger one left its card in a corner
      for (const c of slots.children) Object.assign(c.style, { width: `${w}px`, height: `${h}px` });
      const lines = z.kind === 'hand' && zel.closest('.bt-lines');
      if (lines) {     // a hand beside a tall card spreads into the free room away from it before it overlaps
        Object.assign(zel.style, { width: '', marginLeft: '', marginRight: '' });
        const area = lines.closest('.bt-area').getBoundingClientRect(), r = lines.getBoundingClientRect();
        const free = tallSide === 'right' ? r.left - area.left : area.right - r.right;
        const over = Math.round(Math.max(0, Math.min(n * (w + 6) - 6 - r.width, free)));
        if (over) Object.assign(zel.style, { width: `${r.width + over}px`, [tallSide === 'right' ? 'marginLeft' : 'marginRight']: `${-over}px` });
      }
      if (z.kind === 'hand' && n > 1) {     // a big hand overlaps to fit
        const room = zel.clientWidth - w, step = Math.min(w + 6, room / (n - 1));
        [...slots.children].forEach((c, i) => { c.style.width = `${i < n - 1 ? Math.max(8, step) : w}px`; });
      }
      zel.querySelector('.bt-zlabel b')?.replaceChildren(String(list.length));
      zel.classList.toggle('empty', !list.length);
    }
    // The tall cards bulge: each grows from its edge by the lines toward the middle line, and away from the lines,
    // the two head to head across it, with a narrower strip for what is tucked under them. Negative margins keep
    // the board laid out as before, so nothing else moves
    const midY = mid.getBoundingClientRect().top + mid.offsetHeight / 2;
    const talls = order.filter(([key]) => !single() && kinds[key.split('/')[1]].tall).map(([key, zel]) => {
      const slot = zel.querySelector('.bt-slot'), w = tallW[key], h = btHeight(w);
      slot.style.margin = '';
      const top = zel.querySelector('.bt-slots').getBoundingClientRect().top, mine = Number(key.split('/')[0]) === seat;
      // yours: from just under the middle line down to where its tucked strip ended; theirs: from its top to just over it
      const room = mine ? top + h + Math.round(h * 0.3) - (midY + 4) : midY - 4 - top;
      // on a phone, no wider than its column has room for on its outer side: there the column beside it is narrow
      // enough that the card would cover its piles and run off the board (wider boards have room to spare)
      const sb = slot.getBoundingClientRect(), rb = zel.closest('.bt-tallrow').getBoundingClientRect();
      const spare = !matchMedia('(max-width: 640px)').matches ? Infinity
        : Math.max(0, Math.floor(tallSide === 'right' ? rb.right - sb.right : sb.left - rb.left));
      return { key, slot, w, h, mine, room, spare };
    });
    const bigH = talls.length ? Math.min(...talls.map((t) => t.room / (1 + BULGE_TUCK))) : 0;
    for (const t of talls) {
      const W = Math.max(t.w, Math.min(Math.floor(bigH * 63 / 88), t.w + t.spare)), H = btHeight(W);
      if (W === t.w) continue;
      tallW[t.key] = W;
      const mt = t.mine ? t.h + Math.round(t.h * 0.3) - Math.round(H * (1 + BULGE_TUCK)) : 0;
      Object.assign(t.slot.style, { width: `${W}px`, height: `${H}px`, marginTop: `${mt}px`, marginBottom: `${t.h - H - mt}px`,
        [tallSide === 'right' ? 'marginRight' : 'marginLeft']: `${t.w - W}px` });
    }
    const bb = board.getBoundingClientRect();
    midH = mid.offsetHeight;
    const place = {};
    const at_ = (el) => { const r = el.getBoundingClientRect(); return { x: r.left - bb.left, y: r.top - bb.top }; };
    // `show`: how much of a tucked card shows below the card it is under, as a share of that card's height
    // `root`: the card in play the tree hangs from (its own uid for that card)
    const putTree = (uid, x, y, w, z, hidden, show = 0.225, root = uid) => {
      const h = btHeight(w);
      place[uid] = { x, y, w, z, hidden, root };
      (s.und[uid] || []).slice().reverse().forEach((u, k) => putTree(u, x - 4 * (k + 1), y - 4 * (k + 1), w, z - 2 - k, hidden, show, root));
      // tucked under its bottom edge, side by side; many overlap, each showing its left edge
      const att = s.att[uid] || [], aw = Math.round(w * 0.5), gap = Math.min(aw + 2, Math.max(22, (w * 1.4) / att.length));
      att.forEach((u, i) => putTree(u, x + 2 + Math.round(i * gap), y + h + Math.round(h * show) - btHeight(aw), aw, z - 1 - i, hidden, undefined, root));
    };
    for (const [key, zel] of Object.entries(zoneEls)) {
      const [p, zk] = key.split('/'), z = kinds[zk], list = s.z[p][zk], w = zoneW(key, p, z.kind);
      const hidden = z.hidden || (z.kind === 'hand' && Number(p) !== me());   // the other side's hand stays face down
      const slots = [...zel.querySelectorAll('.bt-slot')];
      list.forEach((uid, i) => {
        const pos = at_(slots[Math.min(i, slots.length - 1)]);
        const pile = z.kind === 'pile';
        putTree(uid, pos.x - (pile ? Math.min(i, 6) * 0.5 : 0), pos.y - (pile ? Math.min(i, 6) * 0.5 : 0), w, 100 + i * 10, hidden, z.tall ? BULGE_TUCK : undefined);
      });
    }
    // Picking your next Active after a Knock Out, or your first one at setup: your hand goes, and the cards to pick
    // from grow as big as they fit, in one line across the room your Active, Bench and hand had (there is no Active
    // to leave room for); at setup the rest of your hand stays, smaller, in a line under them (it may tell you which
    // to start with)
    const ko = koPick(s);
    board.classList.toggle('bt-ko', !!ko);
    if (ko) {
      for (const uid of s.z[seat][ko.hand]) delete place[uid];
      const r = zoneEls[`${seat}/${ko.tall}`].closest('.bt-tallrow').getBoundingClientRect(), gap = Math.round(16 * k);
      const rest = ko.rest, top = rest.length ? r.height * 0.66 : r.height;     // the rest of the hand: the bottom third
      const n = ko.uids.length, W = Math.floor(Math.min((r.width - gap * (n - 1)) / n, (top - (rest.length ? gap : 0)) / (1 + BULGE_TUCK) * 63 / 88)), H = btHeight(W);
      const x0 = r.left - bb.left + (r.width - (n * W + (n - 1) * gap)) / 2, y0 = r.top - bb.top + (top - H * (1 + BULGE_TUCK)) / 2;
      ko.uids.forEach((uid, i) => putTree(uid, Math.round(x0 + i * (W + gap)), Math.round(y0), W, 100 + i * 10, false, BULGE_TUCK));
      if (rest.length) {
        const m = rest.length, w = Math.floor(Math.min((r.width - gap * (m - 1)) / m, (r.height - top) * 63 / 88)), h = btHeight(w);
        const x1 = r.left - bb.left + (r.width - (m * w + (m - 1) * gap)) / 2, y1 = r.top - bb.top + top + (r.height - top - h) / 2;
        rest.forEach((uid, i) => putTree(uid, Math.round(x1 + i * (w + gap)), Math.round(y1), w, 100 + i * 10, false));
      }
    }
    // A card that moves glides over everything; a card attached to (or under) one it was already with rises only
    // with that card, so Energy re-spaced under an Active that stays put never flashes in front of it
    const movedNow = {}, lifted = [];
    for (const [uid, el] of Object.entries(els)) if (place[uid]) movedNow[uid] = el.style.left !== `${place[uid].x}px` || el.style.top !== `${place[uid].y}px`;
    for (const [uid, el] of Object.entries(els)) {
      const pl = place[uid];
      if (!pl) { el.hidden = true; delete el.dataset.root; continue; }
      el.hidden = false;
      const stays = String(pl.root) !== uid && el.dataset.root === String(pl.root);
      const moved = stays ? movedNow[pl.root] : movedNow[uid];
      el.dataset.root = pl.root;
      Object.assign(el.style, { left: `${pl.x}px`, top: `${pl.y}px`, width: `${pl.w}px`, height: `${btHeight(pl.w)}px` });
      // after the glide it drops to where it sits then (a later step may have moved it again), with every card lifted
      // in this draw at once: one by one, a card could drop a frame before the Energy attached to it
      // the front card over the piles beside it (a pile's top card sits at up to ~700): its damage counter and its HP stick
      // out its side, over them on a narrow board (under them, the deck's top card hid a 10's 1); under a hovered card (900)
      const zFront = !pl.hidden && [0, 1].some((p) => mainKeys.some((k) => s.z[p][k]?.includes(Number(uid)))) ? 800 : 0;
      el.dataset.z = pl.z + zFront;
      el.style.zIndex = animate && moved ? pl.z + 5000 : pl.z + zFront;
      el.lift = (el.lift || 0) + 1;
      if (animate && moved) lifted.push([el, el.lift]);
      el.classList.toggle('down', pl.hidden);
      const m = s.marks[uid] || 0, badge = el.querySelector('.bt-marks');
      badge.dataset.base = raisedBase(s, uid);
      paintMarks(badge, m);
      // the front card: its marks sit at its upper right, with the most it can take (e.g. its HP) beside them
      const front = !pl.hidden && [0, 1].some((p) => mainKeys.some((k) => s.z[p][k]?.includes(Number(uid)))), lim = el.querySelector('.bt-lim');
      el.classList.toggle('bt-front', front);
      lim.hidden = !(front && s.lim[uid]);
      // raised (or lowered) from what the card says: "110 + 50 HP", the change in blue
      const n = s.lim[uid] || 0, base = s.limBase[uid], more = base ? n - base : 0;
      lim.innerHTML = `${more ? `${base} <span class="bt-lim-more">${more > 0 ? '+' : '−'} ${Math.abs(more)}</span>` : n || ''}${b.limit_label ? ` ${esc(b.limit_label)}` : ''}`;
      paintTags(el, front ? s.tags[uid] || [] : []);
    }
    if (lifted.length) setTimeout(() => { for (const [el, lift] of lifted) if (el.lift === lift) el.style.zIndex = el.dataset.z; }, dur());
    board.querySelectorAll('.bt-player').forEach((side) => side.classList.toggle('current', Number(side.dataset.p) === s.p));
    const peekEl = board.querySelector('.bt-peek');
    if (peekEl) {     // one side only: the other side's front card on its button
      const o = 1 - seat, uid = mainKeys.map((k) => s.z[o][k]?.[0]).find((u) => u != null), c = uid != null ? b.cards[b.pieces[uid].card] : null;
      const thumb = peekEl.querySelector('.bt-peek-card'), dmg = thumb.querySelector('i'), m = uid != null ? s.marks[uid] || 0 : 0;
      thumb.style.backgroundImage = c?.image ? `url(${JSON.stringify(c.image)})` : '';
      thumb.classList.toggle('empty', !c);
      thumb.title = c ? c.name : '';
      dmg.textContent = m; dmg.hidden = !m;
      peekEl.querySelector('.bt-peek-hp').textContent = c && s.lim[uid] ? `${c.name} · ${s.lim[uid]}${b.limit_label ? ` ${b.limit_label}` : ''}` : c ? c.name : '';
    }
    board.querySelector('.bt-turn').textContent = s.turn ? `Turn ${s.turn}` : '';
    const banner = board.querySelector('.bt-banner');
    banner.hidden = s.winner === undefined;
    banner.style.top = `${mid.offsetTop + mid.offsetHeight / 2}px`;   // on the middle line, clear of both sides' cards
    if (!banner.hidden) banner.textContent = s.winner === null ? 'Draw' : `${b.names[s.winner]} wins`;
  }

  // One-off effects for a step played forwards: lunges, coin flips, shuffles, a card the other side plays shown
  // up close. -> how long they take (ms), so the next step waits for them
  let shows = [];
  function clearShows() {
    shows.forEach((x) => (typeof x === 'number' ? clearTimeout(x) : x.cancel()));     // timers, and the glides (animations)
    shows = [];
    board.querySelectorAll('.bt-flips, .bt-show, .bt-dim').forEach((x) => { x.hidden = true; });
  }
  const later = (ms, f) => shows.push(setTimeout(f, ms));
  // `badge` counts from `from` to `to`, one at a time, over `ms`: fast at first, slowing to the end (ease-out), but
  // the last one comes 2x the gap before it (on the bare curve it waits ~4x: half the count for a hit of 10)
  // A card whose limit is raised ("110 + 50 HP"): its damage counter counts as one number up to what the card says
  // (110), then shows that and the rest in blue ("110+30"), as the limit does. The number itself: badge.dataset.n
  function raisedBase(st, uid) { return st.limBase[uid] && st.lim[uid] > st.limBase[uid] ? st.limBase[uid] : ''; }
  function marksHtml(n, base) { return base && n > base ? `${base}<span class="bt-marks-more">+${n - base}</span>` : `${n}`; }
  function paintMarks(badge, n) {
    badge.dataset.n = n;
    badge.innerHTML = marksHtml(n, Number(badge.dataset.base) || 0);
    badge.hidden = !n;
  }
  function countUp(badge, from, to, ms) {
    const k = to - from, at = [];       // at[i]: when the count reaches from + i + 1, on the curve 1 - (1 - x)^3
    for (let i = 1; i < k; i++) at.push(1 - Math.cbrt(1 - i / k));
    at.push(k > 1 ? at[k - 2] + 2 * (at[k - 2] - (k > 2 ? at[k - 3] : 0)) : 1);
    const t0 = performance.now(), end = at[k - 1];
    let frame;
    const tick = (t) => {
      const x = Math.min(1, (t - t0) / ms) * end;
      const n = from + at.filter((a) => a <= x + 1e-9).length;
      paintMarks(badge, n);
      if (n < to) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    shows.push({ cancel: () => { cancelAnimationFrame(frame); paintMarks(badge, to); } });
  }
  // Coins spin one after another in the middle of the table and land heads or tails; then the count. `on`: the
  // spotlight box they flip over (an attack's coins), low on its card, clear of the name written across it
  // each coin takes 2 s to land, the next one starting before it does: time to watch it (and to think)
  const coinTimes = (n) => { const per = Math.round(2000 / speed); return { per, gap: Math.min(per * 0.6, 8000 / n / speed), hold: Math.round(1200 / speed) }; };
  const coinsLand = (n) => { const c = coinTimes(n); return (n - 1) * c.gap + c.per; };
  function coins(flips, on) {
    const box = board.querySelector('.bt-flips'), { per, gap, hold } = coinTimes(flips.length);
    const label = flips[0].label, heads = flips.filter((o) => o.heads).length;
    const sum = flips.length === 1 ? (heads ? 'Heads' : 'Tails') : `${heads} heads of ${flips.length}`;
    box.innerHTML = `${label ? `<div class="bt-flips-label">${esc(label)}</div>` : ''}<div class="bt-coins">${flips.map(() =>
      '<div class="bt-coin3d"><div class="h">H</div><div class="t">T</div></div>').join('')}</div><div class="bt-flips-sum">&nbsp;</div>`;
    box.classList.toggle('on-show', !!on);
    if (on) { const r = on.getBoundingClientRect(), br = board.getBoundingClientRect(); box.style.top = `${r.top - br.top + r.height * 0.74}px`; }
    else box.style.top = `${mid.offsetTop + mid.offsetHeight / 2}px`;
    box.hidden = false;
    box.querySelectorAll('.bt-coin3d').forEach((c, i) => {
      const end = flips[i].heads ? 1800 : 1980;     // whole turns, plus a half turn for tails
      c.style.transform = 'rotateY(0deg)';
      c.animate([{ transform: 'rotateY(0deg) translateY(0)' }, { transform: `rotateY(${end / 2}deg) translateY(-40px) scale(1.15)` }, { transform: `rotateY(${end}deg) translateY(0)` }],
        { duration: per, delay: i * gap, easing: 'ease-out', fill: 'forwards' });
    });
    const landed = coinsLand(flips.length);
    later(landed, () => { box.querySelector('.bt-flips-sum').textContent = sum; });
    later(landed + hold, () => { box.hidden = true; });
    board.querySelector('.bt-coin').textContent = `${label ? label + ': ' : ''}${sum}`;
    return landed + hold;
  }
  // A card the other side plays (or what it uses, written across it), large in the middle of the table for 2 seconds.
  // `n`: what that use did (an attack's damage), in a circle on the label once its `flips` (coins) have landed on it;
  // `to`: the card it hit: as the spotlight shrinks away the circle flies to that card's damage counter. `others`: the
  // damage the same use did to other cards ([{uid, n}]: to itself, to a Benched card), a smaller circle each beside that
  // card's picture, under the first one; they fly to their cards too, and each card they land on flashes. `calc`: how
  // the game got `n` (e.g. "50×2"), shown in the circle first, turning into `n` before it flies
  const AWAY = 350;
  function reveal(uid, after, label, n, flips = [], to = null, others = [], calc = null) {
    const box = board.querySelector('.bt-show'), dim = board.querySelector('.bt-dim'), card = b.cards[b.pieces[uid].card];
    if (card.image) new Image().src = card.image;     // loading while what comes before it plays
    const IN = 400, landed = flips.length ? IN + coinsLand(flips.length) : 300;
    later(after, () => {
      box.innerHTML = (card.image ? `<img src="${esc(card.image)}" alt="${esc(card.name)}">` : `<span>${esc(card.name)}</span>`)
        + (label ? `<b class="bt-show-label">${esc(label)}${n !== undefined ? `<i class="bt-show-n" hidden>${esc(calc || String(n))}</i>` : ''}</b>` : '')
        + (others.length ? `<div class="bt-show-others">${others.map((o) => { const c = b.cards[b.pieces[o.uid].card];
          return `<span class="bt-show-o${o.uid === uid ? ' self' : b.pieces[o.uid].owner === b.pieces[uid].owner ? ' own' : ''}" data-uid="${o.uid}" hidden>${c.image
            ? `<img src="${esc(c.image)}" alt="${esc(c.name)}">` : `<em>${esc(c.name)}</em>`}<i class="bt-show-n">${o.n}</i></span>`; }).join('')}</div>` : '');
      box.hidden = dim.hidden = false;     // the table dims behind it, so its own copy there draws the eye less
      dim.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 200 });
      box.animate([{ opacity: 0, transform: 'translate(-50%, -50%) scale(0.6)' }, { opacity: 1, transform: 'translate(-50%, -50%) scale(1)' }], { duration: 200, easing: 'ease-out' });
    });
    if (flips.length) later(after + IN, () => coins(flips, box));
    const pop = (c) => { c.hidden = false; c.animate([{ transform: 'scale(0)' }, { transform: 'scale(1.3)' }, { transform: 'scale(1)' }], { duration: 300, easing: 'ease-out' }); };
    if (n !== undefined) later(after + landed, () => { const c = box.querySelector('.bt-show-n'); if (c) pop(c); });
    if (calc && n !== undefined) later(after + landed + 900 + 250 * others.length, () => {
      const c = box.querySelector('.bt-show-label > .bt-show-n');
      if (!c) return;
      c.textContent = n;
      c.animate([{ transform: 'rotate(6deg) scale(1)' }, { transform: 'rotate(6deg) scale(1.35)' }, { transform: 'rotate(6deg) scale(1)' }], { duration: 300, easing: 'ease-out' });
    });
    others.forEach((o, i) => later(after + landed + 250 * (i + 1), () => { const c = box.querySelector(`.bt-show-o[data-uid="${o.uid}"]`); if (c) pop(c); }));
    const end = Math.max(after + 2000, after + landed + 250 * others.length + (calc ? 900 : 0) + (flips.length ? coinTimes(flips.length).hold : 1200)), away = Math.round(AWAY / speed);
    later(end, () => {
      const c = box.querySelector('.bt-show-label > .bt-show-n'), badge = to && els[to]?.querySelector('.bt-marks');
      if (c && !c.hidden && badge && !els[to].hidden) fly(c, badge, away);
      for (const o of others) {
        const oc = box.querySelector(`.bt-show-o[data-uid="${o.uid}"] .bt-show-n`), el = els[o.uid], ob = el?.querySelector('.bt-marks');
        if (!oc || oc.parentNode.hidden || !ob || el.hidden) continue;
        fly(oc, ob, away);
        later(away, () => el.animate([{ filter: 'none', transform: 'none' }, { filter: 'brightness(1.8) sepia(1) hue-rotate(-50deg) saturate(4)', transform: 'translateX(-6px)' },
          { transform: 'translateX(6px)', offset: 0.6 }, { filter: 'none', transform: 'none' }], { duration: Math.round(500 / speed) }));
      }
      const out = box.animate([{ opacity: 1, transform: 'translate(-50%, -50%) scale(1)' }, { opacity: 0, transform: 'translate(-50%, -50%) scale(0.6)' }], { duration: away, easing: 'ease-in' });
      out.onfinish = () => { box.hidden = true; };
      const undim = dim.animate([{ opacity: 1 }, { opacity: 0 }], { duration: away });     // full light again as the circles land
      undim.onfinish = () => { dim.hidden = true; };
      shows.push(out, undim);
    });
    return end + away;
  }
  // A copy of the circle `c` flies from where it is to where `badge` sits (its spot if it shows nothing yet), shrinking to
  // its size, then goes: the badge counts up from there
  function fly(c, badge, ms) {
    const br = board.getBoundingClientRect(), from = c.getBoundingClientRect();
    const was = badge.hidden;
    badge.hidden = false;     // measured where it will show (no paint in between)
    const r = badge.getBoundingClientRect();
    badge.hidden = was;
    const copy = c.cloneNode(true);
    copy.classList.add('bt-fly');
    Object.assign(copy.style, { left: `${from.left - br.left}px`, top: `${from.top - br.top}px`, width: `${from.width}px`, height: `${from.height}px`, right: 'auto' });
    board.appendChild(copy);
    const dx = r.left + r.width / 2 - (from.left + from.width / 2), dy = r.top + r.height / 2 - (from.top + from.height / 2), k = Math.max(0.3, r.height / from.height);
    const anim = copy.animate([{ transform: 'rotate(6deg)' }, { transform: `translate(${dx}px, ${dy}px) scale(${k})` }], { duration: ms, easing: 'ease-in-out', fill: 'forwards' });
    anim.onfinish = anim.oncancel = () => copy.remove();
    shows.push(anim);
  }
  // A card the other side moves (benches, plays, discards from its hand): the card itself glides from where it was to the
  // middle of the table at full size, holds a second, then glides on to where it lands, so it doesn't read as an
  // attack (those are shown with what they use written across them, see reveal). `before`: where cards were drawn
  const GLIDE = 400, HOLD = 1000;
  function glide(uid, after, before) {
    const el = els[uid], from = before[uid];
    if (!el || el.hidden) return reveal(uid, after);
    // the size it lands at: offsetWidth/Height would be mid-way through the slide to it, so the zoom came out too big
    const x = parseFloat(el.style.left), y = parseFloat(el.style.top), w = parseFloat(el.style.width), h = parseFloat(el.style.height);
    const s = Math.min(innerHeight * 0.7, 560) / h;
    const cx = board.clientWidth / 2 - w / 2 - x, cy = board.clientHeight / 2 - h / 2 - y;
    const start = from && !from.hidden ? `translate(${from.x - x}px, ${from.y - y}px)` : `translate(${cx}px, ${cy}px) scale(0.2)`;
    const big = `translate(${cx}px, ${cy}px) scale(${s})`, total = 2 * GLIDE + HOLD;
    el.style.transition = 'none';      // it glides by this animation, not by the slide to its new place
    const anim = el.animate([{ transform: start, zIndex: 9000 }, { transform: big, zIndex: 9000, offset: GLIDE / total },
      { transform: big, zIndex: 9000, offset: (GLIDE + HOLD) / total }, { transform: 'none', zIndex: 9000 }],
    { duration: total, delay: after, fill: 'backwards', easing: 'ease-in-out' });
    anim.onfinish = anim.oncancel = () => { el.style.transition = ''; };
    shows.push(anim);
    return after + total;
  }
  function effects(step, before = {}) {
    board.querySelector('.bt-coin').textContent = '';
    let need = 0;
    const flips = step.ops.filter((o) => o.op === 'flip');
    // an attack (a card shown with what it uses, either side's): its coins flip on its spotlight; others' on the table
    let spot = live && step.ops.find((o) => o.op === 'reveal' && o.label);
    // the damage counters the step put on cards besides the one it hit (the last count each card got), to show on the spotlight
    const hitOn = step.ops.find((o) => o.op === 'hit')?.on, last = {};
    for (const o of step.ops) if (o.op === 'marks' && o.uid !== hitOn) last[o.uid] = o.n;
    const others = Object.entries(last).map(([uid, n]) => ({ uid: Number(uid), n: n - Number(before[uid]?.marks || 0) })).filter((o) => o.n > 0);
    if (flips.length && !spot) need = coins(flips);
    for (const op of step.ops) {
      if (op.op === 'hit') { if (!live) later(need, () => {     // Simulate only: a battle you play shows the attack on its spotlight
        const a = els[op.uid], t = els[op.on];
        const dx = (parseFloat(t.style.left) - parseFloat(a.style.left)) * 0.3, dy = (parseFloat(t.style.top) - parseFloat(a.style.top)) * 0.3;
        a.animate([{ transform: 'none' }, { transform: `translate(${dx}px, ${dy}px)` }, { transform: 'none' }], { duration: dur() * 1.2 });
        setTimeout(() => t.animate([{ filter: 'none' }, { filter: 'brightness(1.8) sepia(1) hue-rotate(-50deg) saturate(4)' }, { filter: 'none' }], { duration: dur() }), dur() * 0.6);
      }); }
      else if (op.op === 'reveal' && op === spot) {
        need = reveal(op.uid, need, op.label, op.n, flips, hitOn, others, op.calc);
        spot = null;
      } else if (op.op === 'reveal' && live && b.pieces[op.uid].owner !== me()) {
        need = op.label ? reveal(op.uid, need, op.label, op.n, [], hitOn, others, op.calc) : glide(op.uid, need, before);
      } else if (op.op === 'shuffle') {
        for (const uid of states[at].z[op.p][op.zone].slice(-4)) {
          els[uid]?.animate([{ transform: 'none' }, { transform: 'translate(-5px, 2px) rotate(-4deg)' }, { transform: 'translate(5px, -2px) rotate(4deg)' }, { transform: 'none' }], { duration: dur(), iterations: 2 });
        }
      }
    }
    return need;
  }

  // The game's end, reached playing forwards: over the whole table, a win in gold with confetti, a loss in steel blue
  // over a greyed table, a draw plain; a watched game is a win for its winner. Play again (Watch again), ×, a click
  // outside it: it goes, and the last step's banner stays
  function endScreen(s) {
    const box = board.querySelector('.bt-end');
    const kind = s.winner === null ? 'draw' : live && s.winner !== me() ? 'lose' : 'win';
    const title = { win: 'Victory!', lose: 'Defeat', draw: 'Draw' }[kind];     // the line under it (the game's reason) names who
    box.className = `bt-end ${kind}`;
    box.innerHTML = `<div class="bt-end-panel"><button type="button" class="bt-end-x" title="Close">×</button><h2>${esc(title)}</h2>`
      + `<p>${esc([b.reason, s.turn ? `Turn ${s.turn}` : ''].filter(Boolean).join(' · '))}</p>`
      + `<button type="button" class="primary bt-end-again">${live ? 'Play again' : 'Watch again'}</button></div>`;
    box.hidden = false;
    box.querySelector('.bt-end-again').hidden = Boolean(live?.friend);
    board.classList.toggle('bt-lost', kind === 'lose');
    board.classList.add('bt-ended');     // the banner waits behind it
    const panel = box.querySelector('.bt-end-panel');
    box.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 400 });
    panel.animate(kind === 'lose'
      ? [{ transform: 'translateY(-60px)', opacity: 0 }, { transform: 'translateY(0)', opacity: 1, offset: 0.6 }, { transform: 'translateX(-8px)', offset: 0.75 },
        { transform: 'translateX(8px)', offset: 0.9 }, { transform: 'none', opacity: 1 }]
      : [{ transform: 'scale(0.3)', opacity: 0 }, { transform: 'scale(1.12)', opacity: 1, offset: 0.7 }, { transform: 'scale(1)', opacity: 1 }],
    { duration: 700, easing: 'ease-out' });
    if (kind === 'win') {     // confetti: pieces burst up from the middle, then tumble down past the bottom edge
      const W = board.clientWidth, H = board.clientHeight, colours = ['#f5c542', '#ff6b6b', '#4dd0e1', '#81c784', '#ba68c8', '#ffffff'];
      for (let i = 0; i < 120; i++) {
        const c = document.createElement('i');
        c.className = 'bt-confetti';
        c.style.background = colours[i % colours.length];
        box.appendChild(c);
        const dx = (Math.random() - 0.5) * W * 1.1, up = H * (0.25 + Math.random() * 0.35), spin = (Math.random() - 0.5) * 1440;
        const a = c.animate([{ transform: `translate(${W / 2}px, ${H / 2}px) rotate(0deg)`, opacity: 1 },
          { transform: `translate(${W / 2 + dx * 0.6}px, ${H / 2 - up}px) rotate(${spin / 3}deg)`, opacity: 1, offset: 0.25 },
          { transform: `translate(${W / 2 + dx}px, ${H + 40}px) rotate(${spin}deg)`, opacity: 0.9 }],
        { duration: 2600 + Math.random() * 1600, delay: Math.random() * 250, easing: 'cubic-bezier(.2,.6,.4,1)', fill: 'forwards' });
        a.onfinish = () => c.remove();
      }
    }
  }
  function endClose() {
    const box = board?.querySelector('.bt-end');
    if (box) { box.hidden = true; box.innerHTML = ''; }
    board?.classList.remove('bt-lost', 'bt-ended');
  }

  // --- Moving through the game ---
  function goTo(i, play) {
    at = Math.max(0, Math.min(states.length - 1, i));
    clearShows();
    endClose();
    const before = Object.fromEntries(Object.entries(els).map(([u, e]) => [u, { x: parseFloat(e.style.left), y: parseFloat(e.style.top), hidden: e.hidden,
      marks: e.querySelector('.bt-marks').dataset.n || 0, tags: e.querySelector('.bt-tags').dataset.now || '' }]));
    draw(states[at], true);
    let need = play && at > 0 ? effects(b.steps[at - 1], before) : 0;
    // a card's tags (Poisoned, Paralyzed) change once its coins have landed and the attack shown up close has gone,
    // with the damage counters, not as the step begins
    if (play && need) for (const [uid, el] of Object.entries(els)) {
      const now = el.querySelector('.bt-tags').dataset.now || '', was = before[uid].tags;
      if (was === now) continue;
      paintTags(el, was ? was.split('\n') : []);
      later(need, () => paintTags(el, now ? now.split('\n') : []));
    }
    // damage counters change once the attack (or card) shown up close has gone, not while it is up; on the front
    // card they then count up one at a time, always over 2 s, fast at first and slowing to the end (a big hit spins them)
    // Taken off by a card that has just gone onto a pile in sight (a heal played from the hand, then discarded): what
    // came off flies from the badge to that card, there
    let count = 0;
    const piles = new Set(b.zones.filter((z) => z.kind === 'pile' && !z.hidden).map((z) => z.key));
    const wentTo = (owner) => [b.steps[at - 1], b.steps[at - 2]].flatMap((st) => st?.ops || [])
      .find((o) => o.op === 'move' && piles.has(o.zone) && b.pieces[o.uid].owner === owner && els[o.uid] && !els[o.uid].hidden)?.uid;
    if (play) for (const [uid, el] of Object.entries(els)) {
      const badge = el.querySelector('.bt-marks'), was = Number(before[uid].marks), now = Number(badge.dataset.n || 0);
      if (was === now) continue;
      paintMarks(badge, was);
      const to = now < was && !el.hidden && wentTo(b.pieces[uid].owner);
      if (to) {
        const away = Math.round(700 / speed);
        later(need, () => {
          const br = board.getBoundingClientRect(), r = badge.getBoundingClientRect(), c = document.createElement('i');
          c.className = 'bt-show-n';
          c.textContent = was - now;
          Object.assign(c.style, { left: `${r.left - br.left}px`, top: `${r.top - br.top}px`, right: 'auto', height: `${Math.max(r.height, 40)}px`, minWidth: `${Math.max(r.width, 40)}px` });
          board.appendChild(c);
          fly(c, els[to].querySelector('.bt-marks'), away);
          c.remove();
          paintMarks(badge, now);
        });
        count = Math.max(count, away);
        continue;
      }
      // put there by another card, not by attacking (e.g. as that card comes into play): the count flies from that card
      // to the badge, which then counts up (or, on a card not in front, shows it)
      const src = now > was && at > 0 ? b.steps[at - 1].ops.find((o) => o.op === 'marks' && String(o.uid) === uid && o.from != null)?.from : null;
      if (src != null && els[src] && !els[src].hidden) {
        const away = Math.round(700 / speed), front = el.classList.contains('bt-front'), up = front ? Math.round(2000 / speed) : 0;
        later(need, () => {
          const br = board.getBoundingClientRect(), r = els[src].getBoundingClientRect(), c = document.createElement('i');
          c.className = 'bt-show-n';
          c.textContent = now - was;
          Object.assign(c.style, { left: `${r.left - br.left + r.width / 2 - 29}px`, top: `${r.top - br.top + r.height / 2 - 29}px`, right: 'auto' });
          board.appendChild(c);
          fly(c, badge, away);
          c.remove();
          later(away, () => (front ? countUp(badge, was, now, up) : paintMarks(badge, now)));
        });
        count = Math.max(count, away + up);
        continue;
      }
      if (!el.classList.contains('bt-front') || now < was) { later(need, () => paintMarks(badge, now)); continue; }
      // put there by one of its tags (a state that hurts it, e.g. between turns): the count flies from that tag's coin
      // to the badge first, which then counts up
      const by = at > 0 && b.steps[at - 1].ops.find((o) => o.op === 'marks' && String(o.uid) === uid && o.by)?.by;
      if (by && (tagCoin(el, by) || (before[uid].tags || '').split('\n').includes(by))) {
        const away = Math.round(700 / speed), up = Math.round(2000 / speed);
        later(need, () => {
          const coin = tagCoin(el, by);
          if (!coin) return countUp(badge, was, now, up);
          const br = board.getBoundingClientRect(), r = coin.getBoundingClientRect(), c = document.createElement('i');
          c.className = 'bt-show-n';
          c.textContent = now - was;
          Object.assign(c.style, { left: `${r.left - br.left + r.width / 2 - 29}px`, top: `${r.top - br.top + r.height / 2 - 29}px`, right: 'auto' });
          board.appendChild(c);
          fly(c, badge, away);
          c.remove();
          later(away, () => countUp(badge, was, now, up));
        });
        count = Math.max(count, away + up);
        continue;
      }
      count = Math.max(count, Math.round(2000 / speed));
      later(need, () => countUp(badge, was, now, Math.round(2000 / speed)));
    }
    need += count;
    if (play && at > 0 && states[at].winner !== undefined && states[at - 1].winner === undefined) later(need + 300, () => endScreen(states[at]));
    scrub.value = at;
    logEl.querySelectorAll('li.now').forEach((li) => li.classList.remove('now'));
    const li = logEl.querySelector(`li[data-i="${at - 1}"]`) || [...logEl.querySelectorAll('li')].filter((x) => Number(x.dataset.i) < at).pop();
    if (li) {
      li.classList.add('now');
      const top = li.offsetTop - logEl.offsetTop, bottom = top + li.offsetHeight;
      if (top < logEl.scrollTop || bottom > logEl.scrollTop + logEl.clientHeight) logEl.scrollTop = top - logEl.clientHeight / 2;
    }
    $('btStatus').textContent = `Step ${at} of ${states.length - 1} · seed ${b.seed}`;
    if (live) markMoves();
    return need;
  }

  // --- Playing it yourself ---
  const optionsNow = () => (live && !busy && at === states.length - 1 && b.pending ? b.pending.options : []);
  // You pick a card to fill your empty tall spot, from the cards in play (the next Active after a Knock Out) or from
  // your hand (setup: only the cards it can be, e.g. Basics): -> { tall, hand: zone keys, uids: the cards it can be,
  // in their order on the table or in the hand, rest: the hand's other cards when it's from the hand }
  function koPick(s) {
    if (!b) return null;
    const tall = b.zones.find((z) => z.tall), hand = b.zones.find((z) => z.kind === 'hand');
    if (!tall || !hand || s !== states[states.length - 1] || !b.pending || b.pending.p !== me() || seat !== me() || s.z[seat][tall.key].length) return null;
    const opts = optionsNow().filter((o) => !o.off);
    if (!opts.length || opts.some((o) => o.uids.length !== 1)) return null;
    const ids = new Set(opts.map((o) => String(o.uids[0])));
    const inPlay = b.zones.filter((z) => z.area === tall.area && !z.tall && z.kind !== 'hand').flatMap((z) => s.z[seat][z.key]);
    const from = [inPlay, s.z[seat][hand.key]].find((list) => [...ids].every((u) => list.map(String).includes(u)));
    if (!from) return null;
    const rest = from === s.z[seat][hand.key] ? from.filter((u) => !ids.has(String(u))) : [];     // setup: the rest of the hand
    return { tall: tall.key, hand: hand.key, uids: from.filter((u) => ids.has(String(u))), rest };
  }
  // Cards you can do something with glow
  function tableAsk() {
    const askEl = board.querySelector('.bt-ask');
    if (!b || !askEl) return;     // no table yet
    // The table says what it waits for: the prompt on the line between the sides, and in your empty spot it fills
    const s = states[at], kinds = Object.fromEntries(b.zones.map((z) => [z.key, z]));
    const ask = live && !busy && at === states.length - 1 && b.pending && b.pending.p === me() ? b.pending : null;
    const picks = ask && ask.options.some((o) => o.uids.length && !o.off && !o.id.startsWith('attack:'));
    askEl.textContent = ask ? `${ask.prompt}${picks ? ': click a glowing card' : ''}` : '';
    for (const [key, zel] of Object.entries(zoneEls)) {
      const [p, zk] = key.split('/'), slot = zel.querySelector('.bt-slot');
      const show = picks && Number(p) === me() && kinds[zk].kind === 'slot' && !s.z[p][zk].length && !ask.options.some((o) => o.id === 'end');
      if (slot) slot.innerHTML = show ? `<div class="bt-hint">${esc(ask.prompt)}<small>Click a glowing card</small></div>` : '';
    }
    // The move that plays no card (End turn, Done) is a big button in the table's corner; a pick with no card stays in the pick dialog
    const next = board.querySelector('.bt-next'), go = ask && ask.options.find((o) => !o.uids.length && !o.off && !o.pick && !o.id.startsWith('attack:'));
    next.hidden = !go;
    if (go) { next.textContent = go.label; next.dataset.next = go.id; }
  }
  function markMoves() {
    if (!!koPick(states[at]) !== board.classList.contains('bt-ko')) draw(states[at], true);     // the pick's own layout, in or out
    const can = new Set(optionsNow().filter((o) => !o.off && o.uids.length && !o.id.startsWith('attack:')).map((o) => String(o.uids[0])));   // attacks are buttons of their own
    for (const [uid, el] of Object.entries(els)) el.classList.toggle('bt-can', can.has(uid));
    tableAsk();
    // Attach mode: only the cards the move can go onto stay lit
    if (aim && !optionsNow().length) aim = null;     // a move was made, or the game moved on
    board.classList.toggle('bt-aiming', !!aim);
    for (const [uid, el] of Object.entries(els)) {
      el.classList.toggle('bt-target', !!aim && uid in aim.to);
      el.classList.toggle('bt-aim-src', aim?.src === uid);
    }
    if (aim) board.querySelector('.bt-ask').textContent = `${aim.verb} ${aim.name}: click a lit card (Esc to cancel)`;
  }
  // A move onto another card ("Attach to…", "Evolve…") is a mode, not a dialog: the cards it can go onto stay lit, the
  // top half of one does it, the bottom half shows it up close; Esc, or a click anywhere else, leaves the mode
  let aim = null;     // { src: uid, verb, name, to: { target uid: option id } }
  function startAim(src, move) {
    const to = Object.fromEntries(move.items.filter((t) => !t.off).map((t) => [t.uid, t.id]));
    aim = { src, verb: move.group.replace(/ to$/, ''), name: b.cards[b.pieces[src].card].name, to };
    markMoves();
  }
  function endAim() { aim = null; unhover(); markMoves(); }
  function showMove() {
    const box = $('btMove');
    box.hidden = !live;
    if (!live) return;
    markMoves();
    if (busy) { box.innerHTML = '<p class="muted">…</p>'; return; }
    if (at !== states.length - 1) {
      box.innerHTML = `<p class="muted">Looking back at step ${at}.</p><button class="small" data-latest>Back to the game</button>`;
      return;
    }
    if (live.friend && !b.pending) {
      pickDialog(null);
      box.textContent = live.finished ? b.reason || 'Game over' : 'Waiting for your friend…';
      return;
    }
    const undo = !live.friend && live.choices.length ? '<button class="small bt-undo" data-undo title="Take back your last move">Undo</button>' : '';
    if (!b.pending) {
      box.innerHTML = `<p><b>${esc(b.reason || 'Game over')}</b></p><div class="row">${undo}<button class="small" data-again>Play again</button></div>`;
      return;
    }
    const opts = b.pending.options;
    pickDialog(opts.some((o) => o.pick) ? b.pending : null);
    const button = (o) => `<button class="small${o.off ? ' bt-off' : ''}" data-choice="${esc(o.id)}"${o.off ? ' disabled' : ''}
      title="${esc(o.off || o.note || '')}">${esc(o.label)}${o.off ? `<small>${esc(o.off)}</small>` : o.note ? `<small>${esc(o.note)}</small>` : ''}${o.off && o.note && o.report ? `<small>${esc(o.note)}</small>` : ''}</button>${reportLink(o)}`;
    const free = (o) => !o.uids.length || o.id.startsWith('attack:');
    const turn = opts.some((o) => o.id === 'end');
    let body;
    const pickOpenLabel = opts.some((o) => o.pick && o.uids.length) ? 'Show the cards' : 'Show the choices';
    if (opts.some((o) => o.pick)) body = `<button class="small primary" data-pickopen>${pickOpenLabel} (${opts.filter((o) => o.pick).length})</button>${opts.filter((o) => !o.pick).map(button).join('')}`;
    else if (!turn) body = opts.map(button).join('');      // setup and a new Active Pokémon: few options, all shown
    else body = '';
    if (turn) body += `<div class="bt-free">${opts.filter(free).map(button).join('')}</div>`;
    box.innerHTML = `${live.note ? `<p class="unresolved">${esc(live.note)}</p>` : ''}<p class="bt-prompt"><b>${esc(b.pending.prompt)}</b></p><div class="bt-opts">${body}</div><div class="row">${undo}</div>`;
  }
  // Cards to pick from (from the deck, or a Pokémon in play an effect picks): their pictures in a dialog, each one a click to take;
  // closing it (× or a click outside) leaves the choice in the panel, with a button to open it again
  // a card up close in a battle: its "Report unexpected behaviour" link, with what replays this moment (seed, step,
  // decks, and in a game you play your choices so far)
  const oddReport = ({ uid }) => {
    const url = b.cards[b.pieces[uid]?.card]?.odd;
    if (!url) return null;
    try {
      const u = new URL(url), choices = live ? JSON.stringify(live.choices) : '';
      const where = `Battle: seed ${b.seed}, step ${at} of ${states.length - 1}, ${b.names.join(' vs ')}`
        + (live ? `\nChoices: ${choices.length <= 1500 ? choices : `${live.choices.length} (too many to list)`}` : '');
      u.searchParams.set('body', `${u.searchParams.get('body').replace(/\n*$/, '')}\n\n${where}\n`);
      return u.toString();
    } catch { return url; }
  };
  let pickDlg = null;
  function pickDialog(pending, open = true) {
    if (!pending) { if (pickDlg?.open) pickDlg.close(); return; }
    if (!pickDlg) {
      pickDlg = document.createElement('dialog');
      pickDlg.className = 'bt-pickdlg';
      document.body.appendChild(pickDlg);
      pickDlg.addEventListener('click', (e) => {
        if (e.target === pickDlg || e.target.closest('.dialog-x')) return pickDlg.close();
        const info = e.target.closest('[data-info]');     // Details: the card up close (‹ › through them all); its × comes back here
        if (info) { const list = [...pickDlg.querySelectorAll('[data-info]')].map((x) => ({ game: gameKey(), id: b.pieces[x.dataset.info].card, uid: x.dataset.info }));
          return showCard(gameKey(), b.pieces[info.dataset.info].card, { chins: false, list, at: list.findIndex((x) => x.uid === info.dataset.info), report: oddReport }); }
        const t = e.target.closest('[data-choice]');
        if (t && !t.disabled) { pickDlg.close(); liveStep(t.dataset.choice); }
      });
    }
    const none = !pending.options.some((o) => o.pick && !o.off);   // nothing to take (a search found nothing): OK is the move
    // a pick with no card, e.g. how many of something
    const wordCell = (o) => `<div class="bt-pickcell"><button type="button" class="bt-pickcard bt-pickword" data-choice="${esc(o.id)}"${o.off ? ' disabled' : ''}>${esc(o.label)}</button>${o.off ? `<small>${esc(o.off)}</small>` : ''}</div>`;
    const card = (o) => { if (!o.uids.length) return wordCell(o);
      const c = b.cards[b.pieces[o.uids[0]].card], m = states[at].marks[o.uids[0]] || 0;
      // the card's top 4/5 takes it, its bottom 1/5 shows it up close; a card in play keeps its damage counters
      // and is named by its move ("Bring in X"), a card from the deck by "Take"
      return `<div class="bt-pickcell"><div class="bt-pickface"><button type="button" class="bt-pickcard" data-choice="${esc(o.id)}" title="${esc(o.short ? o.label : `Take ${c.name}`)}"${o.off ? ' disabled' : ''}>${c.image ? `<img src="${esc(c.image)}" alt="${esc(c.name)}">` : `<span>${esc(c.name)}</span>`}${m ? `<span class="bt-marks">${marksHtml(m, raisedBase(states[at], o.uids[0]))}</span>` : ''}</button>`
        + `<button type="button" class="bt-pickinfo" data-info="${esc(String(o.uids[0]))}" title="See ${esc(c.name)} up close">Details</button></div>${o.off ? `<small>${esc(o.off)}</small>` : ''}</div>`; };
    pickDlg.innerHTML = `<button type="button" class="dialog-x" title="Close" aria-label="Close">×</button><h3>${esc(pending.prompt)}</h3>
      <div class="bt-pickgrid">${pending.options.filter((o) => o.pick).map(card).join('')}</div>
      <div class="bt-pickrest">${pending.options.filter((o) => !o.pick).map((o) => `<button type="button" class="small${none ? ' primary' : ''}" data-choice="${esc(o.id)}">${esc(o.label)}</button>`).join('')}</div>`;
    if (open && !pickDlg.open) later(dur() + 100, () => { if (b.pending === pending && !pickDlg.open) { pickDlg.showModal(); centerOnBoard(pickDlg); } });     // once the cards have landed
  }
  // A card up close, with its moves now (its attacks too, for your Active Pokémon); picking one plays it
  // A card in your hand steps through your hand (‹ › and ← →), each with its own moves
  function focusCard(uid) {
    const hand = b.zones.find((z) => z.kind === 'hand');
    const held = (hand ? states[at].z[me()][hand.key] : []).map(String);
    // attacks first; moves onto another card (a "group") as that card's pictures: in the dialog for a card in your
    // hand, behind one button for a card in play (e.g. which card takes its place)
    const actions = ({ uid: u }) => {
      const moves = optionsNow().filter((o) => String(o.uids[0]) === u);
      // a lit card in Attach to… shown up close: the move waiting for it is its button
      if (aim && aim.to[u]) moves.unshift({ ...optionsNow().find((o) => o.id === aim.to[u]), group: undefined, label: `${aim.verb} ${aim.name}` });
      moves.sort((x, y) => y.id.startsWith('attack:') - x.id.startsWith('attack:'));
      const out = [], groups = {};
      for (const o of moves) {
        // every move you can make looks the same: none is the one to make
        if (!o.group || o.uids.length < 2) { out.push({ ...o, primary: !o.off }); continue; }
        if (!groups[o.group]) out.push(groups[o.group] = { pick: { label: o.group, inline: held.includes(u), items: [] } });
        if (!o.off) groups[o.group].primary = true;
        if (o.report) groups[o.group].report = o.report;     // a card this app can't play yet: its Report it link stays
        const t = b.cards[b.pieces[o.uids[1]].card];
        groups[o.group].pick.items.push({ id: o.id, name: t.name, image: t.image, off: o.off });
      }
      // a card no option names, when the game says why (e.g. setup takes only some kinds of card)
      if (!moves.length && b.pending?.unlisted && optionsNow().length) {
        // your card already in play, at a step it has no part in (setup's Bench): the step's own move first (Done), as in
        // the table's corner, so the preview isn't a dead end
        const inPlay = b.zones.some((z) => !['hand', 'pile'].includes(z.kind) && !z.hidden && (states[at].z[me()][z.key] || []).map(String).includes(u));
        const go = inPlay && optionsNow().find((o) => !o.uids.length && !o.off && !o.id.startsWith('attack:'));
        if (go) out.push({ id: go.id, label: go.label, primary: true });
        out.push({ label: b.pending.unlisted, off: true, bad: true });
      }
      // a card face up in a pile (e.g. played, now in the discard): the game's link to say it didn't do what it says
      const info = b.cards[b.pieces[u].card], pz = states[at].z[b.pieces[u].owner];
      if (info.report && b.zones.some((z) => z.kind === 'pile' && (pz[z.key] || []).map(String).includes(u))) out.push({ link: true, report: info.report, report_label: info.report_label });
      // a card whose moves the game says only ending the turn gets past (e.g. no attacking yet), or your front card
      // with no attack it can use now (only moving it off the front, or no move at all): a red End turn first
      const front = b.zones.some((z) => z.main && (states[at].z[me()][z.key] || []).map(String).includes(u));
      const stuck = front && !moves.some((o) => o.id.startsWith('attack:') && !o.off);
      const end = (stuck || moves.some((o) => o.end)) && optionsNow().find((o) => o.id === 'end');
      if (end) out.unshift({ id: end.id, label: end.label, primary: true, danger: true });
      return out;
    };
    const list = (held.includes(uid) ? held : [uid]).map((u) => ({ game: gameKey(), id: b.pieces[u].card, uid: u }));
    const act = (id) => { if (aim) { aim = null; unhover(); } return liveStep(id); };
    showCard(gameKey(), b.pieces[uid].card, { chins: false, onAction: act, actions, list, at: list.findIndex((e) => e.uid === uid), report: oddReport });
  }
  async function liveStep(choice) {
    if (live?.friend) return friends.move(choice);
    pause();
    busy = true;
    const undoing = choice === null;
    if (undoing) live.choices.pop(); else if (choice !== undefined) live.choices.push(choice);
    live.note = '';
    showMove();
    let nb;
    try {
      nb = await api('/api/battles/live', { method: 'POST', body: live });
    } catch (e) {
      if (choice) live.choices.pop();
      busy = false;
      showMove();
      $('btMove').insertAdjacentHTML('afterbegin', `<p class="unresolved">${esc(e.message)}</p>`);
      return;
    }
    displayLive(nb, undoing);
  }
  function displayLive(nb, undoing = false) {
    const first = !live.started;
    if (nb.dropped) {           // some of your moves didn't fit this version's game (begun before an update): undone
      live.choices = nb.choices.slice();
      live.note = `This game began on an older version: your last ${nb.dropped === 1 ? 'move was' : `${nb.dropped} moves were`} undone.`;
    }
    const from = first || undoing || nb.dropped ? null : at;
    live.seed = nb.seed;
    live.started = true;
    b = nb;
    states = btStates(b);
    scrub.max = states.length - 1;
    logEl.innerHTML = b.steps.map((st, i) => (st.log ? `<li data-i="${i}" class="${st.ops.some((o) => o.op === 'turn') ? 'turn' : ''}">${esc(st.log)}</li>` : '')).join('');
    if (first) { buildBoard(); fit(); boardToTop(); }
    if (from === null) {
      goTo(states.length - 1);
      const flips = first ? b.steps.flatMap((st) => st.ops.filter((o) => o.op === 'flip')) : [];
      if (flips.length) coins(flips);     // who goes first, flipped before your first choice
      busy = false; showMove(); return;
    }
    goTo(from);
    $('btToggle').textContent = '⏸';
    timer = setTimeout(tick, 150 / speed);   // tick shows the next move when it reaches the end
  }
  async function startLive() {
    pause();
    const d = chosen();
    localStorage.setItem('battleDecks', JSON.stringify(d));
    const seedText = $('btSeed').value.trim();
    live = { decks: d, seed: seedText === '' ? null : Number(seedText), choices: [] };
    b = null;
    at = 0;     // Play again: the last game's step would be past the end of this one's (and the board drew nothing)
    watch = liveWatch(); seat = 0; peek = false; peekBase = null;      // your side first, full size at the bottom
    $('btSeat').innerHTML = seatOptions();
    await liveStep();
  }
  $('btMove').addEventListener('click', (e) => {
    const t = e.target.closest('button');
    if (!t || t.disabled) return;
    if (t.dataset.choice) liveStep(t.dataset.choice);
    else if ('pickopen' in t.dataset) pickDialog(b.pending);
    else if ('undo' in t.dataset) liveStep(null);
    else if ('again' in t.dataset) { $('btSeed').value = ''; startLive(); }
    else if ('latest' in t.dataset) { goTo(states.length - 1); showMove(); }
  });
  function pause() { clearTimeout(timer); timer = null; $('btToggle').textContent = '▶'; }
  function tick() {
    if (at >= states.length - 1) { pause(); if (live) { busy = false; showMove(); } return; }
    const need = goTo(at + 1, true);
    const step = b.steps[at - 1], slow = step.ops.some((o) => ['turn', 'hit', 'end'].includes(o.op));
    timer = setTimeout(tick, Math.max((slow ? 1100 : 650) / speed, need + 150));
  }
  function play() {
    if (at >= states.length - 1) goTo(0);
    $('btToggle').textContent = '⏸';
    clearTimeout(timer);
    timer = setTimeout(tick, 300 / speed);
  }

  async function newGame(autoplay) {
    pause();
    live = null;
    $('btMove').hidden = true;
    $('btSeat').hidden = false;
    watch = localStorage.getItem('battleSeat') || '0';
    seat = watch === 'current' ? 0 : Number(watch);
    const d = chosen();
    localStorage.setItem('battleDecks', JSON.stringify(d));
    const seedText = $('btSeed').value.trim();
    $('btPlay').disabled = true;
    try {
      const simulation = await api('/api/battles', { method: 'POST', body: { decks: d, seed: seedText === '' ? null : Number(seedText) } });
      if (friends.active()) return;
      b = simulation;
    } catch (e) {
      board.innerHTML = `<p class="unresolved bt-wait">${esc(e.message)}</p>`;
      return;
    } finally { $('btPlay').disabled = friends.active(); }
    states = btStates(b);
    scrub.max = states.length - 1;
    logEl.innerHTML = b.steps.map((st, i) => (st.log ? `<li data-i="${i}" class="${st.ops.some((o) => o.op === 'turn') ? 'turn' : ''}">${esc(st.log)}</li>` : '')).join('');
    $('btSeat').innerHTML = seatOptions();
    buildBoard();
    fit();
    boardToTop();
    goTo(0);
    if (autoplay) play();
  }

  $('btPlay').addEventListener('click', () => newGame(true));
  $('btLive').addEventListener('click', startLive);
  $('btToggle').addEventListener('click', () => (timer ? pause() : play()));
  $('btNext').addEventListener('click', () => { pause(); goTo(at + 1, true); });
  $('btBack').addEventListener('click', () => { pause(); goTo(at - 1); showMove(); });
  $('btStart').addEventListener('click', () => { pause(); goTo(0); showMove(); });
  $('btTallSide').addEventListener('change', (e) => {
    tallSide = e.target.value;
    localStorage.setItem('battleTallSide', tallSide);
    buildBoard();
    fit();
    if (live) markMoves();     // a new board has no glow, prompt or End turn button yet
  });
  $('btTurnLooks').checked = turnLooks;
  $('btTurnLooks').addEventListener('change', (e) => {
    turnLooks = e.target.checked;
    localStorage.setItem('battleTurnLooks', turnLooks ? '1' : '0');
    board.classList.toggle('bt-turns', turnLooks);
  });
  $('btSeat').addEventListener('change', (e) => {
    watch = e.target.value;
    localStorage.setItem(live ? 'battleLiveView' : 'battleSeat', watch);
    if (!b || !states.length) return;     // still dealing: the first board takes it
    peek = false;
    seat = wantSeat(states[at]);
    buildBoard();
    fit();     // one side or both: a different size
    boardToTop();
    if (live) markMoves();
  });
  $('btSpeed').addEventListener('change', (e) => { speed = Number(e.target.value); });
  scrub.addEventListener('input', () => { pause(); goTo(Number(scrub.value)); showMove(); });
  logEl.addEventListener('click', (e) => { const li = e.target.closest('li'); if (li) { pause(); goTo(Number(li.dataset.i) + 1); showMove(); } });
  // A card in your hand, with a mouse: its top half plays its first move now, its bottom half shows it up close (a touch
  // screen always shows it up close); the half under the pointer lights up with what it does
  const handMove = (uid) => {
    const hand = b.zones.find((z) => z.kind === 'hand');
    const mine = optionsNow().filter((o) => String(o.uids[0]) === uid && !o.id.startsWith('attack:'));
    // in your hand; or one you are asked to pick, such as the next Active after a Knock Out
    const inHand = hand && states[at].z[me()][hand.key].map(String).includes(uid);
    if (!inHand && !(b.pieces[uid].owner === me() && mine.length && optionsNow().every((o) => o.uids.length === 1))) return undefined;
    const first = mine.find((o) => !o.off);
    if (!first) return null;
    // a move onto another card doesn't guess which: "Attach to…" opens the cards it can go onto
    if (first.group && first.uids.length > 1) {
      const items = mine.filter((o) => o.group === first.group).map((o) => {
        const t = b.cards[b.pieces[o.uids[1]].card];
        return { id: o.id, uid: String(o.uids[1]), name: t.name, image: t.image, off: o.off };
      });
      return { group: first.group, short: `${first.group}…`, items, plain: first.plain };
    }
    return first;
  };
  // where the card splits: 3/4 of it does the move when the move is all it can be there for (a lit card in Attach to…, the
  // card to pick after a Knock Out), half in your hand
  const sure = (el) => !!aim || !handIn(el.dataset.uid);
  const handIn = (uid) => { const hand = b.zones.find((z) => z.kind === 'hand'); return !!hand && states[at].z[me()][hand.key].map(String).includes(uid); };
  // a move worth reading first (the game's `preview`): 3/4 of the card is Check, which opens it up close, 1/4 its Quick Play;
  // a move plain to see (`plain`): 3/4 does it, 1/4 is Details
  const topHalf = (el, e, move) => e.clientY < el.getBoundingClientRect().top + el.offsetHeight * (sure(el) || move?.preview || move?.plain ? 0.75 : 0.5);
  let hovered = null;
  const unhover = () => { hovered?.classList.remove('bt-hov-top', 'bt-hov-bot', 'bt-hov-all', 'bt-hov-sure', 'bt-hov-prev'); hovered = null; };
  board.addEventListener('mousemove', (e) => {
    const el = e.target.closest('.bt-card:not(.down)');
    if (el !== hovered) unhover();
    if (!el || !live || busy || !hovers()) return;
    if (aim) {      // a lit target: top half does it, bottom half shows it
      if (!(el.dataset.uid in aim.to)) return;
      hovered = el;
      el.dataset.put = aim.verb;
      el.classList.add('bt-hov-sure');
      el.classList.toggle('bt-hov-top', topHalf(el, e));
      el.classList.toggle('bt-hov-bot', !topHalf(el, e));
      return;
    }
    const move = handMove(el.dataset.uid);
    if (move === undefined) return;
    hovered = el;
    el.dataset.put = move?.preview ? 'Check' : move ? move.short || move.label : '';     // short: the card is the one under the pointer
    el.dataset.quick = move?.preview ? `Quick ${move.short || 'Play'}` : '';
    el.classList.toggle('bt-hov-all', !move);
    el.classList.toggle('bt-hov-prev', !!move?.preview);
    el.classList.toggle('bt-hov-sure', !!move && (sure(el) || !!move.preview || !!move.plain));
    el.classList.toggle('bt-hov-top', !!move && topHalf(el, e, move));
    el.classList.toggle('bt-hov-bot', !!move && !topHalf(el, e, move));
  });
  board.addEventListener('mouseleave', unhover);
  board.addEventListener('click', (e) => {
    if (e.target.closest('.bt-peek')) {     // one side only: the other side, and back
      e.stopPropagation();
      peek = !peek;
      draw(states[at], false);
      boardToTop();     // the other side's board may be shorter: the page scrolled up under it
      if (live) markMoves();
      return;
    }
    const end = e.target.closest('.bt-end');
    if (end) {
      e.stopPropagation();
      if (e.target.closest('.bt-end-again')) { endClose(); if (live) { $('btSeed').value = ''; startLive(); } else { goTo(0); play(); } }
      else if (e.target.closest('.bt-end-x') || !e.target.closest('.bt-end-panel')) endClose();
      return;
    }
    const next = e.target.closest('[data-next]');
    if (next) return liveStep(next.dataset.next);
    if (aim && !busy) {
      const t = e.target.closest('.bt-card'), id = t && aim.to[t.dataset.uid];
      if (!id) return endAim();
      if (!hovers() || topHalf(t, e)) { aim = null; unhover(); return liveStep(id); }
      return focusCard(t.dataset.uid);
    }
    const el = e.target.closest('.bt-card');
    if (!el || el.classList.contains('down')) return;
    if (live && busy) return;
    if (live) {
      const move = hovers() ? handMove(el.dataset.uid) : null, top = !!move && topHalf(el, e, move);
      unhover();
      if (move?.preview) return top ? focusCard(el.dataset.uid) : liveStep(move.id);     // Check reads it first; Quick Play doesn't
      if (!top) return focusCard(el.dataset.uid);
      if (move.group) return startAim(el.dataset.uid, move);
      return liveStep(move.id);
    }
    pause();
    showCard(gameKey(), b.pieces[el.dataset.uid].card, { report: oddReport, list: [{ game: gameKey(), id: b.pieces[el.dataset.uid].card, uid: el.dataset.uid }] });
  });
  let wasShort = matchMedia('(max-height: 500px)').matches;
  const onResize = () => {
    if (!b || !document.body.contains(board)) return;
    fit();
    const short = matchMedia('(max-height: 500px)').matches;     // just turned sideways: the board back to the top
    if (short && !wasShort) boardToTop();
    wasShort = short;
  };
  // ← and → step back and forward, as the step buttons do (not while typing, or while a card popup steps its own list)
  const onKey = (e) => {
    if (!document.body.contains(board)) return document.removeEventListener('keydown', onKey);
    if (e.key === 'Escape' && aim && !document.querySelector('dialog[open]')) return endAim();
    if (!b || !['ArrowLeft', 'ArrowRight'].includes(e.key) || e.altKey || e.ctrlKey || e.metaKey) return;
    if (document.querySelector('dialog[open]') || e.target.matches('input:not([type=range]), textarea')) return;
    e.preventDefault();   // a focused picker or the scrubber would otherwise move too
    pause();
    if (live && busy) return;
    if (e.key === 'ArrowRight') goTo(at + 1, true); else goTo(at - 1);
    showMove();
  };
  document.addEventListener('keydown', onKey);
  window.addEventListener('resize', onResize);
  function displayFriendBattle(next, player, turn) {
    pause();
    if (!live?.friend) {
      live = {friend: true, seat: player};
      watch = liveWatch();
      seat = player;
      peek = false;
      peekBase = null;
      at = 0;
      $('btSeat').innerHTML = seatOptions();
    }
    live.choices = next.choices;
    live.finished = turn === null;
    busy = true;
    displayLive(next);
  }
  const friends = friendBattles($('btFriends'), () => chosen()[0], displayFriendBattle, () => busy);
  if (!friends.active()) await newGame(false);
}
