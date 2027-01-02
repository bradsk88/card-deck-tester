self.addEventListener('push', event => {
  const item = event.data.json();
  const title = item.type_win ? 'Labs · New leader for this type mix' : 'New Labs discovery';
  const mode = item.shared ? 'Sharing allowed' : 'No shared cards';
  const body = `${item.name} · ${item.average.toFixed(1)} avg. damage · ${mode}`;
  event.waitUntil(self.registration.showNotification(title, {body, tag: 'labs-' + item.id}).then(async () => {
    const tabs = await clients.matchAll({type: 'window', includeUncontrolled: true});
    for (const tab of tabs) tab.postMessage({labsDelivered: item.id});
  }));
});

async function openLabs() {
  const windows = await clients.matchAll({type: 'window', includeUncontrolled: true});
  const tab = windows.find(client => new URL(client.url).pathname === '/');
  if (!tab) return clients.openWindow('/#/labs');
  await tab.focus();
  tab.postMessage('open-labs');
}

self.addEventListener('notificationclick', event => {
  event.notification.close();
  event.waitUntil(openLabs());
});
