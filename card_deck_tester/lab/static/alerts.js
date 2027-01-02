const labsCursor = 'labs.discovery.cursor';
const labsInviteSeen = 'labs.discovery.inviteSeen';

const labsPush = 'labs.discovery.push';
const pushAvailable = Boolean(navigator.serviceWorker && window.PushManager);
let configuringPush = false;

if (pushAvailable) navigator.serviceWorker.addEventListener('message', event => {
  if (event.data?.labsDelivered && localStorage.getItem(labsPush)) {
    localStorage.setItem(labsCursor, String(Math.max(Number(localStorage.getItem(labsCursor)), event.data.labsDelivered)));
  }
  if (event.data !== 'open-labs') return;
  if (location.hash === '#/labs') route();
  else location.hash = '#/labs';
});

async function removePush(subscription) {
  const saved = localStorage.getItem(labsPush);
  const body = subscription?.toJSON() || (saved && JSON.parse(saved));
  if (subscription) await subscription.unsubscribe();
  localStorage.removeItem(labsPush);
  if (body) await api('/api/labs/push/unsubscribe', {method: 'POST', body}).catch(() => {});
}

async function subscribeLabs() {
  const {key} = await api('/api/labs/push/key');
  const bytes = Uint8Array.from(atob(key.replace(/-/g, '+').replace(/_/g, '/')), ch => ch.charCodeAt(0));
  await navigator.serviceWorker.register('/labs-worker.js');
  const registration = await Promise.race([
    navigator.serviceWorker.ready,
    new Promise((_, reject) => setTimeout(reject, 10000)),
  ]);
  const manager = registration.pushManager;
  let subscription = await manager.getSubscription();
  if (subscription && String(new Uint8Array(subscription.options.applicationServerKey)) !== String(bytes)) {
    await removePush(subscription);
    subscription = null;
  }
  subscription ||= await manager.subscribe({userVisibleOnly: true, applicationServerKey: bytes});
  const body = subscription.toJSON();
  const {latest} = await api('/api/labs/push/subscribe', {method: 'POST', body});
  if (localStorage.getItem(labsCursor) === null) return removePush(subscription);
  localStorage.setItem(labsCursor, String(latest));
  localStorage.setItem(labsPush, JSON.stringify(body));
}

async function configurePush() {
  if (notificationState() || configuringPush) return;
  if (!pushAvailable) {
    localStorage.removeItem(labsPush);
    return;
  }
  configuringPush = true;
  try {
    const configure = async () => {
      if (localStorage.getItem(labsCursor) === null || Notification.permission !== 'granted') {
        if (localStorage.getItem(labsPush)) {
          const registration = await navigator.serviceWorker.getRegistration('/');
          await removePush(await registration?.pushManager.getSubscription());
        }
        return;
      }
      await subscribeLabs();
    };
    if (navigator.locks) await navigator.locks.request(labsCursor, configure);
    else await configure();
  } catch {
    localStorage.removeItem(labsPush);
  } finally {
    configuringPush = false;
    window.dispatchEvent(new Event('labs-push'));
  }
}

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
  if (cursor === null || configuringPush || localStorage.getItem(labsPush)) return;
  try {
    const data = await api('/api/labs/alerts?after=' + encodeURIComponent(cursor));
    const deliver = () => {
      if (localStorage.getItem(labsPush) || localStorage.getItem(labsCursor) !== cursor || Notification.permission !== 'granted') return;
      if (data.items.length) notifyDiscoveries(data.items);
      if (data.latest !== Number(cursor)) localStorage.setItem(labsCursor, String(data.latest));
    };
    if (navigator.locks) await navigator.locks.request(labsCursor, deliver);
    else deliver();
  } catch (error) {
    console.warn('Labs notification check failed', error);
  }
}

async function enableLabsNotifications() {
  const permission = Notification.permission === 'granted' ? 'granted' : await Notification.requestPermission();
  if (permission !== 'granted') return false;
  const baseline = await api('/api/labs/alerts');
  localStorage.setItem(labsCursor, String(baseline.latest));
  await configurePush();
  return true;
}

function inviteLabsNotifications(page) {
  if (notificationState() || localStorage.getItem(labsCursor) !== null || localStorage.getItem(labsInviteSeen)) return;
  try { localStorage.setItem(labsInviteSeen, '1'); }
  catch { return; }

  const banner = document.createElement('aside');
  banner.className = 'panel row labs-invite';
  banner.innerHTML = `<div><strong>Hear about new discoveries</strong>
    <div class="muted">Get a desktop alert when Labs finds a competitive deck.</div></div>
    <button type="button" class="primary">Enable notifications</button>
    <button type="button">Not now</button>`;
  const [enable, dismiss] = banner.querySelectorAll('button');
  dismiss.onclick = () => banner.remove();
  enable.onclick = async () => {
    enable.disabled = dismiss.disabled = true;
    try {
      const enabled = await enableLabsNotifications();
      banner.remove();
      toast(enabled ? (localStorage.getItem(labsPush) ? 'Labs notifications enabled.' : 'Alerts enabled while the app is open.') : notificationState() || 'Notifications are off. Enable them later in Settings → Labs.');
    } catch (error) {
      enable.disabled = dismiss.disabled = false;
      toast('Could not enable notifications. ' + error.message);
    }
  };
  page.querySelector('.labs-page > .row').after(banner);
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
    note.textContent = issue || (enabled ? (localStorage.getItem(labsPush) ? 'On for this browser, even with the app tab closed.' : 'On for this browser while the app is open.')
      : 'Get an alert in this browser when a deck qualifies for Labs news.');
  }
  toggle.onclick = async () => {
    toggle.disabled = true;
    try {
      localStorage.setItem(labsInviteSeen, '1');
      if (toggle.getAttribute('aria-pressed') === 'true') {
        localStorage.removeItem(labsCursor);
        await configurePush();
      } else {
        await enableLabsNotifications();
      }
      update();
    } catch (error) {
      update();
      note.textContent = 'Could not enable notifications. ' + error.message;
    }
  };
  const controller = new AbortController();
  const refresh = () => panel.isConnected ? update() : controller.abort();
  window.addEventListener('labs-push', refresh, {signal: controller.signal});
  window.addEventListener('storage', refresh, {signal: controller.signal});
  window.addEventListener('focus', refresh, {signal: controller.signal});
  update();
}

setInterval(checkDiscoveries, 15000);
window.addEventListener('online', () => configurePush().then(checkDiscoveries));
document.addEventListener('visibilitychange', () => { if (!document.hidden) checkDiscoveries(); });
checkDiscoveries().then(configurePush);
