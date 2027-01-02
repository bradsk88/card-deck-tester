function friendBattles(panel, selectedDeck, showBattle, animating) {
  const saved = 'battle.friends';
  const current = 'battle.room';
  const friends = JSON.parse(localStorage.getItem(saved) || '{}');
  let room = JSON.parse(sessionStorage.getItem(current) || 'null');
  let revision = -1, sending = false, pending = false;
  panel.innerHTML = `
    <summary>Battle a friend</summary>
    <div class="row" id="friendActions">
      <button class="primary" id="friendHost">Host battle</button>
      <span class="muted">or</span>
      <select aria-label="Saved friends" id="friendList"></select>
      <input id="friendIP" aria-label="Friend IP" placeholder="192.168.1.20" inputmode="decimal" size="15">
      <input id="friendName" aria-label="Friend name" placeholder="Name" maxlength="40" size="12">
      <button id="friendSave">Save friend</button>
      <button id="friendRemove" hidden>Remove</button>
      <input id="friendCode" aria-label="Room code" placeholder="Room code" maxlength="10" size="11" autocomplete="off">
      <button class="primary" id="friendJoin">Join battle</button>
    </div>
    <p class="muted" id="friendHelp">Choose your deck above. Share the host’s private IPv4 address and room code. Use a trusted network only. Both players share their deck lists.</p>
    <div class="row"><strong id="friendRoom"></strong><span role="status" id="friendStatus"></span>
    <button id="friendLeave" hidden>Leave room</button></div>`;
  const el = id => panel.querySelector('#friend' + id);
  const status = text => { el('Status').textContent = text; };
  function list(selected = '') {
    el('List').replaceChildren(new Option('Saved friends', ''));
    for (const [ip, name] of Object.entries(friends)) el('List').add(new Option(name, ip));
    el('List').value = selected;
    el('Remove').hidden = !selected;
  }
  list();
  el('List').onchange = () => {
    const ip = el('List').value;
    el('IP').value = ip;
    el('Name').value = friends[ip] || '';
    el('Remove').hidden = !ip;
  };
  const address = () => el('IP').value.trim();
  el('Save').onclick = () => {
    const ip = address();
    const parts = ip.split('.');
    if (parts.length !== 4 || parts.some(s => !/^(0|[1-9]\d{0,2})$/.test(s) || Number(s) > 255)) {
      return status('Enter an IPv4 address.');
    }
    friends[ip] = el('Name').value.trim() || ip;
    localStorage.setItem(saved, JSON.stringify(friends));
    list(ip);
    status('Friend saved in this browser.');
  };
  el('Remove').onclick = () => {
    delete friends[el('List').value];
    localStorage.setItem(saved, JSON.stringify(friends));
    list();
    el('List').onchange();
    status('Friend removed.');
  };
  function displayRoom() {
    panel.open = true;
    panel.parentElement.querySelector('#btA').value = String(room.deck);
    panel.parentElement.querySelector('.bt-main').hidden = true;
    el('Actions').hidden = el('Help').hidden = true;
    el('Leave').hidden = false;
    el('Room').textContent = room.code ? 'Room code · ' + room.code : 'Connected to ' + room.address;
    for (const field of panel.parentElement.querySelectorAll('.bt-setup button, .bt-setup select, .bt-setup input')) field.disabled = true;
    status('Connecting…');
  }
  const post = (path, body) => api('/api/duel/' + path, {method: 'POST', body});
  async function connect(host) {
    if (sending || room) return;
    const code = el('Code').value.trim().toLowerCase();
    if (!host && (!address() || !/^[0-9a-f]{10}$/.test(code))) return status('Enter the host IP and 10-character code.');
    sending = true;
    status('Connecting…');
    const ip = address();
    try {
      const deck = selectedDeck();
      room = host ? await post('host?deck=' + deck, {}) : await post('join', {deck, address: ip, code});
      room.deck = deck;
      if (!host) room.address = ip;
      sessionStorage.setItem(current, JSON.stringify(room));
      displayRoom();
    } catch (error) {
      status(error.status === 422 ? 'Check the IP and room code.' : error.message);
    } finally {
      sending = false;
    }
  }
  el('Host').onclick = () => connect(true);
  el('Join').onclick = () => connect(false);
  el('Leave').onclick = () => {
    if (!room) return route();
    const token = room.token;
    room = null;
    sessionStorage.removeItem(current);
    post('play', {token, leave: true}).catch(() => {});
    route();
  };
  let queued;
  async function update(choice) {
    if (!room || animating()) return;
    if (sending) {
      if (choice && !queued) queued = {choice, revision};
      return;
    }
    sending = true;
    try {
      const result = await post('play', {token: room.token, revision, choice});
      if (!room || !panel.isConnected) return;
      if (result.waiting) {
        const host = location.hostname;
        const ip = /^\d+\./.test(host) && !host.startsWith('127.') ? host : 'your server’s private IP';
        return status('Share ' + ip + ' and this code within 10 minutes.');
      }
      pending = result.turn === room.seat;
      if (result.board) {
        panel.parentElement.querySelector('.bt-main').hidden = false;
        showBattle(result.board, room.seat, result.turn);
        revision = result.revision;
        el('Room').textContent = room.seat ? 'Playing · ' + room.address : 'Hosting';
      }
      status(result.away ? 'Friend disconnected. Waiting for them to return…' :
        result.turn === null ? 'Battle complete' : pending ? 'Your move' : 'Waiting for your friend…');
    } catch (error) {
      status(error.message);
      if (error.status === 410) {
        room = null;
        sessionStorage.removeItem(current);
        el('Leave').textContent = 'Back to battles';
      }
    } finally {
      sending = false;
      const next = queued;
      queued = null;
      if (next && next.revision === revision && pending && !choice) update(next.choice);
    }
  }
  async function poll() {
    if (!panel.isConnected) return;
    if (room) await update();
    setTimeout(poll, 1100);
  }
  if (room) displayRoom();
  poll();
  return {active: () => !!room, move: choice => pending && update(choice)};
}
