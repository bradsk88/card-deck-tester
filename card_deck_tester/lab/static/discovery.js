const labsTime = seconds => new Date(seconds * 1000).toLocaleString([], {
  month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit'
});

function labsSchedule(state) {
  if (state.running) return 'Testing decks…';
  if (!state.due || state.due <= Date.now() / 1000) return 'Next run due now';
  return 'Next run ' + labsTime(state.due);
}

async function discoverySettings(panel) {
  try {
    const state = await api('/api/labs/schedule');
    panel.innerHTML = `<h2>${LAB_ICON}Labs · Deck discovery</h2>
      <p>Build two decks from your collection each run. One can borrow cards from active decks. The other uses only spare copies.</p>
      <p>New cards and extra copies get priority trials between scheduled runs.</p>
      <form class="row"><label>Discover every <select name="hours">
        ${Array.from({length: 24}, (_, i) => `<option value="${i+1}" ${state.hours === i+1 ? 'selected' : ''}>${i+1} hour${i ? 's' : ''}</option>`).join('')}
      </select></label><button class="primary">Save schedule</button></form>
      <p class="muted" role="status">${labsSchedule(state)}</p>
      <button class="labs-notify" type="button">Enable desktop notifications</button>
      <p class="muted labs-permission" role="status"></p>
      <a href="#/labs">Open Labs news →</a>`;
    notificationControl(panel);
    const form = panel.querySelector('form');
    form.onsubmit = async event => {
      event.preventDefault();
      const status = panel.querySelector('[role=status]');
      form.querySelector('button').disabled = true;
      try {
        const saved = await api('/api/labs/frequency', {method: 'PUT', body: {hours: Number(form.elements.hours.value)}});
        status.textContent = 'Saved · ' + labsSchedule(saved);
      } catch (error) { status.textContent = error.message; }
      finally { form.querySelector('button').disabled = false; }
    };
  } catch (error) { panel.textContent = error.message; }
}

function discoveryTypes(item) {
  const types = Object.entries(item.types || {});
  if (!types.length || !item.matches) return '';
  const mix = types.map(([type, share]) => `${esc(type)} ${Math.round(100 * share)}%`).join(' · ');
  const best = item.matches[0];
  const result = item.type_win
    ? `<b>Best in this type mix</b> · Beat ${esc(best.name)} (${best.average.toFixed(1)} damage)`
    : 'Qualified on overall damage';
  const matches = item.matches.map(deck => `<div>${esc(deck.name)} · ${deck.overlap}% overlap · ${deck.average.toFixed(1)} damage</div>`);
  return `<div class="labs-types">${result}<div class="muted">${mix}</div>
    ${best ? `<details><summary>Similar active decks (${matches.length})</summary>${matches.join('')}</details>`
      : '<div class="muted">No similar active decks</div>'}</div>`;
}

function battleRecord(record) {
  if (!record) return '<div class="muted labs-record">Unranked · Waiting for a matchup</div>';
  const percent = (record.score * 100).toFixed(1);
  return `<div class="labs-record"><strong>${Math.round(record.elo)} Elo</strong>
    <span>${percent}%</span>
    <span>${record.wins}W · ${record.losses}L · ${record.draws}D</span>
    <span class="muted">${record.opponents} ${record.opponents === 1 ? 'opponent' : 'opponents'}</span></div>`;
}

function discoveryCard(item) {
  const maximum = Math.max(item.score.average, ...item.decks.map(deck => deck.average));
  const bar = (name, value) => `<div class="labs-bar"><span>${esc(name)}</span>
    <div><i style="width:${100 * value / maximum}%"></i></div><b>${value.toFixed(1)}</b></div>`;
  const comparison = item.median ? Math.round(100 * (item.score.average / item.median - 1)) : null;
  const delta = comparison === null ? 'Active median 0' : `${comparison > 0 ? '+' : ''}${comparison}% vs active median`;
  return `<article class="panel labs-story" data-story="${item.id}">
    <div class="row"><span class="labs-mode">${item.shared ? 'Sharing allowed' : 'No shared cards'}</span>
      <span class="muted">${esc(gameOf(item.game).label)} · ${labsTime(item.created)}</span></div>
    <div class="labs-lead">${item.image ? `<img loading="lazy" src="${esc(item.image)}" alt="">` : ''}
      <div><h2>${esc(item.name)}</h2><strong>${item.score.average.toFixed(1)}</strong> avg. damage
      <div class="muted">${delta}</div></div></div>
    ${battleRecord(item.record)}
    ${item.beatenPeers?.length ? `<p>Best of its type mix · Beat ${item.beatenPeers.map(esc).join(', ')}</p>` : ''}
    ${discoveryTypes(item)}
    ${item.shared && item.borrowed != null ? `<p class="muted">${item.borrowed
      ? `Borrows ${item.borrowed} ${item.borrowed === 1 ? 'copy' : 'copies'} from active decks`
      : 'Can be built without borrowing'}</p>` : ''}
    <div class="labs-bars">${bar('Discovery', item.score.average)}${item.decks.map(d => bar(d.name, d.average)).join('')}</div>
    <p class="muted">${item.games} games · ${item.turns} turns each · Batch averages ${item.score.batches.map(v => v.toFixed(1)).join(' / ')}</p>
    <details><summary>Review ${item.cards.reduce((n,c) => n+c.quantity, 0)} cards</summary>
      ${item.cards.map(c => `<div class="labs-card"><b>${c.quantity}×</b> ${esc(c.name)} <small>${esc(c.subtitle || c.id)}</small></div>`).join('')}
    </details>
    ${item.draft ? `<a href="#/deck/${item.draft}">Open saved deck →</a>` : `<button data-discovery="${item.id}">Save as draft</button>`}
  </article>`;
}

async function renderLabs() {
  const page = pageView();
  page.innerHTML = `<section class="labs-page"><div class="row"><h2>${LAB_ICON}Labs news</h2>
    <a href="#/settings/labs">Schedule</a><button class="primary">Run now</button></div>
    <p>Labs highlights decks that reach 90% of your active decks’ median damage or beat every active deck with a similar type mix.</p>
    <div role="status" class="panel labs-status">Checking the schedule…</div>
    <div class="row labs-standings">
      <label>Show <select id="labsOrder"><option value="ranked">Elo ranking</option><option value="newest">Newest</option><option value="archive">Retired</option></select></label>
      <span class="muted">Decks start at 1500 Elo. Beating a stronger deck earns more points.</span>
      <span id="labsProgress"></span>
      <div id="labsPages" hidden><button data-step="-1">Previous</button> <span></span> <button data-step="1">Next</button></div>
    </div>
    <p class="muted" id="retirementRule" hidden>Decks retire after at least 20 opponents if they fall below 1400 Elo and score under 35%. Draws count for half.</p>
    <div class="labs-feed"></div></section>`;
  page.addEventListener('error', event => { if (event.target.matches?.('.labs-lead img')) event.target.hidden = true; }, true);
  const status = page.querySelector('[role=status]'), run = page.querySelector('button'), feed = page.querySelector('.labs-feed');
  inviteLabsNotifications(page);
  const order = page.querySelector('#labsOrder'), pages = page.querySelector('#labsPages');
  let timer, number = 1, request = 0;
  order.onchange = () => { number = 1; refresh(); };
  pages.onclick = event => {
    if (!event.target.dataset.step) return;
    number += Number(event.target.dataset.step);
    refresh();
  };
  async function refresh() {
    clearTimeout(timer);
    if (!page.isConnected) return;
    try {
      const mine = ++request;
      const state = await api(`/api/labs/news?order=${order.value}&page=${number}`);
      if (mine !== request || !page.isConnected) return;
      order.querySelector('[value="archive"]').textContent = `Retired (${state.archived})`;
      const {played, total, deferred} = state.standings;
      page.querySelector('#labsProgress').textContent = total
        ? `${played} of ${total} matchups complete${deferred ? ' · ' + deferred + ' retrying later' : ''}`
        : 'Needs two different decks for the same game.';
      page.querySelector('#retirementRule').hidden = order.value !== 'archive';
      number = state.page;
      pages.hidden = state.pages <= 1;
      pages.querySelector('span').textContent = `Page ${number} of ${state.pages}`;
      pages.querySelector('[data-step="-1"]').disabled = number <= 1;
      pages.querySelector('[data-step="1"]').disabled = number >= state.pages;
      run.disabled = state.running;
      status.innerHTML = `<b>${labsSchedule(state)}</b> · Every ${state.hours === 1 ? 'hour' : state.hours + ' hours'}
        ${state.last.time ? `<div class="muted">Last run ${labsTime(state.last.time)}</div>` : ''}
        ${(state.last.results || []).map(line => `<div>${esc(line)}</div>`).join('')}
        ${state.pending ? `<div>New cards waiting for trials · ${state.pending}</div>` : ''}
        ${state.seed.time ? `<div class="muted">Latest priority trial · ${esc(state.seed.card)} · ${labsTime(state.seed.time)}</div>
          ${state.seed.results.map(line => `<div>${esc(line)}</div>`).join('')}` : ''}`;
      const version = order.value + state.items.map(x => [x.id, x.draft, x.record?.opponents].join('-')).join(',');
      if (feed.dataset.version !== version) {
        const opened = new Map([...feed.querySelectorAll('article')].map(article =>
          [article.dataset.story, [...article.querySelectorAll('details')].map(d => d.open)]));
        feed.dataset.version = version;
        feed.innerHTML = state.items.map(discoveryCard).join('') || (order.value === 'archive'
          ? '<p class="muted">No retired decks yet.</p>' :
          '<p class="muted">No discoveries yet. Keep a complete deck active and enough cards in your collection for a new build.</p>');
        for (const article of feed.querySelectorAll('article')) {
          const previous = opened.get(article.dataset.story);
          if (previous) article.querySelectorAll('details').forEach((d, i) => { d.open = previous[i]; });
        }
      }
      if (page.isConnected) timer = setTimeout(refresh, state.running || played + deferred < total ? 2500 : 60000);
    } catch (error) { status.textContent = error.message; run.disabled = false; }
  }
  run.onclick = async () => {
    run.disabled = true;
    try { await api('/api/labs/run', {method:'POST'}); await refresh(); }
    catch (error) { status.textContent = error.message; run.disabled = false; }
  };
  feed.onclick = async event => {
    const button = event.target.closest('[data-discovery]');
    if (!button) return;
    button.disabled = true;
    try {
      const result = await api('/api/labs/news/' + button.dataset.discovery + '/draft', {method:'POST'});
      if (page.isConnected) location.hash = '#/deck/' + result.id;
    } catch (error) { toast(error.message); button.disabled = false; }
  };
  await refresh();
}
