function reportDestination(report) {
  try {
    const url = new URL(report);
    return ['https:', 'http:'].includes(url.protocol) ? url.href : '';
  } catch {
    return '';
  }
}

function supportRows(cards) {
  return cards.flatMap((card) => {
    const seen = new Set();
    return card.gaps.flatMap((gap) => {
      const report = reportDestination(gap.report);
      const key = report || gap.text;
      if (seen.has(key)) return [];
      seen.add(key);
      const name = esc(card.name);
      return [`<li>
        <label><input type="checkbox" ${report ? 'checked' : 'disabled'}>
          <span><strong>${name}</strong> <small>${esc(gameOf(card.game).label)} · ${esc(card.id)}</small>
          <span>${esc(gap.text)}</span></span>
        </label>
        ${report ? reportLink({ report, report_label: 'Open report ↗' }) : '<small>No report link</small>'}
      </li>`];
    });
  }).join('');
}

function openReportTab(link) {
  const tab = window.open('about:blank', '_blank');
  if (!tab) return false;
  try {
    tab.opener = null;
    tab.location.replace(withVersion(link.href));
    return true;
  } catch {
    tab.close();
    return false;
  }
}

function markOpened(box) {
  box.checked = false;
  box.closest('li').querySelector('a').textContent = 'Reopen ↗';
}

function openReportBatch(boxes, notice) {
  notice.textContent = '';
  for (const box of boxes) {
    if (!openReportTab(box.closest('li').querySelector('a'))) {
      notice.textContent = 'Your browser blocked a tab. Allow pop-ups for this site or open the remaining links individually.';
      break;
    }
    markOpened(box);
  }
}

function wireReportSelection(dialog) {
  const all = dialog.querySelector('[data-all]');
  const open = dialog.querySelector('[data-open]');
  const notice = dialog.querySelector('[role="status"]');
  const choices = [...dialog.querySelectorAll('li input:enabled')];
  const selected = () => choices.filter((box) => box.checked);
  const batchSize = 10;

  function update() {
    const count = selected().length;
    all.checked = count > 0 && count === choices.length;
    all.indeterminate = count > 0 && count < choices.length;
    all.disabled = !choices.length;
    open.disabled = !count;
    open.textContent = count > batchSize ? `Open next ${batchSize} of ${count} tabs`
      : `Open ${count} report tab${count === 1 ? '' : 's'}`;
  }

  all.onchange = () => choices.forEach((box) => { box.checked = all.checked; });
  dialog.onchange = update;
  dialog.querySelector('ul').onclick = (event) => {
    const link = event.target.closest('a');
    if (!link) return;
    markOpened(link.closest('li').querySelector('input'));
    update();
  };
  open.onclick = () => {
    openReportBatch(selected().slice(0, batchSize), notice);
    update();
  };
  update();
}

function renderSupportScan(dialog, { checked, missing, cards }, unmatched) {
  const rows = supportRows(cards);
  const skipped = unmatched ? `<p>${unmatched} unmatched collection rows skipped. Match them in Collection → Rows.</p>` : '';
  const failed = missing.length ? `<details><summary>Could not check ${missing.length} cards</summary>
    <p>${missing.map(esc).join(', ')}</p></details>` : '';
  dialog.querySelector('.scan-body').innerHTML = `
    <p>Checked ${checked} owned cards across games with battles. Each printing counts once.</p>
    ${skipped}${failed}
    ${rows ? `<p>Found unsupported effects on ${cards.length} cards. Each tab opens a prefilled report for you to review and submit.</p>
      <div class="row"><label><input type="checkbox" data-all> Select all</label>
        <button type="button" class="primary" data-open></button></div>
      <div role="status"></div><ul>${rows}</ul>`
      : `<p>${checked ? 'No unsupported effects found on the cards checked.' : 'No cards were checked.'}</p>`}`;
  if (rows) wireReportSelection(dialog);
}

async function showSupportScan(unmatched) {
  const dialog = document.createElement('dialog');
  dialog.className = 'support-scan';
  dialog.setAttribute('aria-labelledby', 'scanTitle');
  dialog.innerHTML = `<button type="button" class="dialog-x" aria-label="Close">×</button>
    <h2 id="scanTitle">Unsupported moves and abilities</h2>
    <div class="scan-body">Checking the whole collection…</div>`;
  dialog.querySelector('.dialog-x').onclick = () => dialog.close();
  dialog.onclose = () => dialog.remove();
  document.body.append(dialog);
  dialog.showModal();
  try {
    const result = await api('/api/collection/battle-gaps');
    if (dialog.open) renderSupportScan(dialog, result, unmatched);
  } catch (error) {
    dialog.querySelector('.scan-body').textContent = `Scan failed. ${error.message}`;
  }
}
