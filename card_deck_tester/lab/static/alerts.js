const labsCursor = 'labs.discovery.cursor';

function notificationState() {
  if (!window.isSecureContext) return 'Open the app over HTTPS or localhost to enable desktop notifications.';
  if (!('Notification' in window)) return 'This browser does not support desktop notifications.';
  if (Notification.permission === 'denied') return 'Notifications blocked. Allow them in your browser’s site settings.';
  try { localStorage.getItem(labsCursor); }
  catch { return 'Allow site storage to remember this setting.'; }
  return '';
}

function notifyDiscoveries(items) {
  const newest = items[items.length - 1];
  const title = items.length > 1 ? `${items.length} new Labs discoveries`
    : newest.type_win ? 'Labs · New leader for this type mix' : 'New Labs discovery';
  const mode = newest.shared ? 'Sharing allowed' : 'No shared cards';
  const body = items.length === 1 ? `${newest.name} · ${newest.average.toFixed(1)} avg. damage · ${mode}`
    : items.slice(-3).map(item => item.name).join(' · ') + (items.length > 3 ? ' …' : '');
  const notice = new Notification(title, { body, tag: 'labs-' + newest.id });
  notice.onclick = () => {
    notice.close();
    window.focus();
    if (location.hash === '#/labs') route();
    else location.hash = '#/labs';
  };
}

async function checkDiscoveries() {
  if (notificationState() || Notification.permission !== 'granted') return;
  const cursor = localStorage.getItem(labsCursor);
  if (cursor === null) return;
  try {
    const data = await api('/api/labs/alerts?after=' + encodeURIComponent(cursor));
    const deliver = () => {
      if (localStorage.getItem(labsCursor) !== cursor || Notification.permission !== 'granted') return;
      if (data.items.length) notifyDiscoveries(data.items);
      if (data.latest !== Number(cursor)) localStorage.setItem(labsCursor, String(data.latest));
    };
    if (navigator.locks) await navigator.locks.request(labsCursor, deliver);
    else deliver();
  } catch (error) {
    console.warn('Labs notification check failed', error);
  }
}

function notificationControl(panel) {
  const toggle = panel.querySelector('.labs-notify');
  const note = panel.querySelector('.labs-permission');
  function update() {
    const issue = notificationState();
    const enabled = !issue && Notification.permission === 'granted' && localStorage.getItem(labsCursor) !== null;
    toggle.disabled = Boolean(issue);
    toggle.textContent = enabled ? 'Turn off desktop notifications' : 'Enable desktop notifications';
    toggle.setAttribute('aria-pressed', String(enabled));
    note.textContent = issue || (enabled ? 'On for this browser. Keep a tab open to receive alerts.'
      : 'Get an alert in this browser when a deck qualifies for Labs news.');
  }
  toggle.onclick = async () => {
    toggle.disabled = true;
    try {
      if (toggle.getAttribute('aria-pressed') === 'true') {
        localStorage.removeItem(labsCursor);
      } else {
        const permission = Notification.permission === 'granted' ? 'granted' : await Notification.requestPermission();
        if (permission === 'granted') {
          const baseline = await api('/api/labs/alerts');
          localStorage.setItem(labsCursor, String(baseline.latest));
        }
      }
      update();
    } catch (error) {
      update();
      note.textContent = 'Could not enable notifications. ' + error.message;
    }
  };
  const controller = new AbortController();
  const refresh = () => panel.isConnected ? update() : controller.abort();
  window.addEventListener('storage', refresh, {signal: controller.signal});
  window.addEventListener('focus', refresh, {signal: controller.signal});
  update();
}

setInterval(checkDiscoveries, 15000);
window.addEventListener('online', checkDiscoveries);
document.addEventListener('visibilitychange', () => { if (!document.hidden) checkDiscoveries(); });
checkDiscoveries();
