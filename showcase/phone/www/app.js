// JARVIS on the phone: the screens. The phone's memory lives in the app (Rust: a file and these same modules), so
// the laptop syncs with it in the background; this page shows it and changes it through `state_op`. Keys and the
// network stay in the app too. The background service (plugin jarvis-bg) keeps it all running with the app closed.
import { chat } from './chat.mjs';
import { label } from './places.mjs';

const T = window.__TAURI__;
const invoke = (cmd, args) => T.core.invoke(cmd, args);
const bg = (cmd, args) => invoke(`plugin:jarvis-bg|${cmd}`, args);
const $ = (id) => document.getElementById(id);
let st = null, dir = '', tab = 'chat', convo = [], shown = [], info = { hasKey: false, paired: false }, error = '';
let bgs = null;                                   // the background service's status
let problems = [];                                // the memory's last errors (phone-errors.log), for Settings

const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
const ago = (t) => { if (!t) return 'never'; const m = Math.round((Date.now() - t) / 60e3); return m < 1 ? 'just now' : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`; };
const time = (t) => new Date(t).toLocaleString([], { weekday: 'short', hour: '2-digit', minute: '2-digit' });

// One change to the memory, made by the app; the reminders are rescheduled at once.
async function op(name, args = {}) {
  const r = await invoke('state_op', { op: name, args });
  st = r.state;
  bg('refresh').catch(() => {});
  return r.result;
}

function status() {
  $('status').textContent = !info.paired ? 'Not paired with the laptop' : `${st?.laptop?.name || 'Laptop'} · synced ${ago(st?.lastSync)}`;
}

function backgroundSection() {
  if (!bgs) return '<h2>In the background</h2><p class="note">Not available on this device.</p>';
  const on = bgs.enabled && bgs.running;
  const places = st.places ?? [];
  return `<h2>In the background</h2>
    <p>${on ? 'Running: syncs with the laptop and sends reminders even when this app is closed.' : 'Off: syncs and reminders only while this app is open.'}</p>
    ${bgs.notifications ? '' : '<p class="err">Notifications are off for JARVIS: reminders can\'t show. <button class="plain" id="allownotify">Allow</button></p>'}
    <p><button class="plain" id="${on ? 'bgoff' : 'bgon'}">${on ? 'Stop running in the background' : 'Run in the background'}</button></p>
    <h2>Places</h2>
    <p>${bgs.places ? `On. JARVIS notes where you stay 15 minutes or more; only place names and times go to the laptop. Last location: ${ago(bgs.lastFix)}.` : 'Off. When on, JARVIS notes where you stay (15+ minutes) and tells the laptop the place name and times. Coordinates stay on this phone.'}</p>
    ${bgs.places && !bgs.backgroundLocation ? '<p class="err">Location is allowed only while the app is open. For places in the background choose "Allow all the time". <button class="plain" id="bgloc">Open</button></p>' : ''}
    <p><button class="plain" id="${bgs.places ? 'placesoff' : 'placeson'}">${bgs.places ? 'Turn places off' : 'Turn places on'}</button></p>
    ${places.length ? places.map((p) => `<div class="item"><input data-place="${esc(p.id)}" value="${esc(p.name)}" placeholder="${esc(label(p))}" dir="auto"><small>${p.visits ?? 0} visits · ${p.last ? time(p.last) : ''}</small></div>`).join('') + '<p class="note">Name a place and JARVIS uses the name from then on.</p>' : ''}`;
}

function render() {
  for (const b of document.querySelectorAll('nav button')) b.classList.toggle('on', b.dataset.tab === tab);
  $('composer').hidden = tab !== 'chat' && tab !== 'notes';
  $('input').placeholder = tab === 'notes' ? 'A note for JARVIS on the laptop…' : 'Ask JARVIS…';
  const v = $('view');
  if (!st) {
    v.innerHTML = '<p class="empty">Starting…</p>' + (error ? `<p class="err">${esc(error)}</p><p><button class="plain" id="retry">Try again</button></p>` : '')
      + problemsList();
    return;
  }
  if (tab === 'chat') {
    v.innerHTML = (shown.length ? shown.map((m) => `<div class="msg ${m.me ? 'me' : 'jarvis'}" dir="auto">${esc(m.text)}</div>`).join('')
      : `<p class="empty">${info.hasKey ? 'Ask me anything. I know what the laptop knew at the last sync.' : 'Add your Claude key in Settings to chat.'}</p>`)
      + (error ? `<p class="err">${esc(error)}</p>` : '');
    v.scrollTop = v.scrollHeight;
  } else if (tab === 'notes') {
    const notes = st.events.filter((e) => e.kind === 'note');
    v.innerHTML = `<p class="note">Notes go to JARVIS on the laptop at the next sync, and into that day's learning.</p>`
      + (notes.length ? notes.map((n) => `<div class="item"><span dir="auto">${esc(n.text)}</span><small>${time(n.start)}</small></div>`).join('') : '<p class="empty">No notes waiting.</p>');
  } else if (tab === 'memory') {
    const open = st.memory.commitments.filter((c) => c.status === 'open').sort((a, b) => (a.due ?? 9e15) - (b.due ?? 9e15));
    const places = Object.fromEntries((st.places ?? []).map((p) => [p.id, label(p)]));
    v.innerHTML = '<h2>Reminders and to-dos</h2>'
      + (open.length ? open.map((c) => `<div class="item ${c.due && c.due <= Date.now() ? 'due' : ''}"><span dir="auto">${esc(c.text)}</span><small>${c.due ? time(c.due) : ''}</small><button class="plain" data-done="${esc(c.id)}">Done</button></div>`).join('') : '<p class="empty">Nothing open.</p>')
      + ((st.stays ?? []).length ? '<h2>Where you were</h2>' + st.stays.slice(-8).reverse().map((s) => `<div class="item"><span dir="auto">${esc(places[s.place] ?? '')}</span><small>${time(s.start)} – ${new Date(s.end).toTimeString().slice(0, 5)}</small></div>`).join('') : '')
      + '<h2>What you told JARVIS</h2>'
      + (st.memory.facts.length ? st.memory.facts.map((f) => `<div class="item"><span dir="auto">${esc(f.text)}</span></div>`).join('') : '<p class="empty">Nothing yet.</p>')
      + `<h2>What JARVIS learned (${st.learned.length})</h2>`
      + (st.learned.length ? st.learned.slice(0, 80).map((x) => `<div class="item"><span dir="auto">${esc(x.text)}</span></div>`).join('') : '<p class="empty">Comes with the first sync.</p>');
  } else {
    v.innerHTML = `<h2>Laptop</h2>
      <p>${info.paired ? `Paired with <b>${esc(st.laptop?.name || 'the laptop')}</b>. It syncs whenever the laptop is on this phone's hotspot. Last sync: ${ago(st.lastSync)}.` : 'Not paired. On the laptop: JARVIS panel → General → Phone → Pair, then scan the code here.'}</p>
      <p>${info.paired ? '<button class="plain danger" id="unpair">Unpair</button>' : '<button class="go" id="scan" style="padding:10px 16px">Scan the pairing code</button>'}</p>
      ${info.paired ? '' : '<p class="note">No camera? Paste the pairing text:</p><div style="display:flex;gap:8px"><input id="pairtext" placeholder="jarvis-pair:…"><button class="plain" id="pastepair">Pair</button></div>'}
      <h2>Claude key</h2>
      <p>${info.hasKey ? 'Saved on this phone (only this app can read it).' : 'Needed for chat. Paste your Anthropic API key; it stays on this phone.'}</p>
      <div style="display:flex;gap:8px"><input id="key" type="password" placeholder="sk-ant-…" autocomplete="off"><button class="plain" id="savekey">Save</button></div>
      ${error ? `<p class="err">${esc(error)}</p>` : ''}
      ${backgroundSection()}
      <h2>This phone</h2><p class="note">ID ${esc(st.device)} · ${st.events.length} waiting for the laptop</p>
      ${problemsList()}`;
  }
  status();
}

function problemsList() {
  if (!problems.length) return '';
  return '<h2>Recent problems</h2>' + problems.slice().reverse().map((p) => `<div class="item"><span dir="auto">${esc(p.error)}</span><small>${p.at ? time(p.at) : ''}</small></div>`).join('')
    + '<p class="note">Send a screenshot of this to Claude if something isn\'t working.</p>';
}

async function refresh() {
  try { problems = await invoke('phone_errors'); } catch { problems = []; }
  try { info = await invoke('phone_info'); } catch (e) { error = String(e); }
  try { bgs = await bg('status'); } catch { bgs = null; }
  render();
}

async function reload() {
  try { const r = await invoke('state_get'); st = r.state; dir = r.dir; if (/memory didn't open/.test(error)) error = ''; }
  catch (e) { error = `The phone's memory didn't open: ${e}`; }
  render();
}

async function pairWith(text) {
  error = '';
  try { st = (await invoke('pair', { text: String(text).trim() })).state; } catch (e) { error = `That isn't a JARVIS pairing code (${e}).`; }
  await refresh();
}

async function send() {
  const text = $('input').value.trim();
  if (!text || !st) return;
  $('input').value = ''; error = '';
  if (tab === 'notes') { await op('addNote', { text }).catch((e) => { error = String(e); }); return render(); }
  if (!info.hasKey) { error = 'Add your Claude key in Settings first.'; return render(); }
  shown.push({ me: true, text }); render();
  $('orb').classList.add('busy');
  let r = null;
  try {
    r = await chat(structuredClone(st), [...convo, { role: 'user', content: text }], { claude: (body) => invoke('claude', { body }) });
    convo = r.messages.slice(-16);
    shown.push({ me: false, text: r.text || '(no answer)' });
  } catch (e) { error = `Claude didn't answer: ${e}`; }
  for (const o of r?.ops ?? []) await op(o.op, o.args).catch(() => {});    // what the tools did, to the real memory
  $('orb').classList.remove('busy');
  render();
}

// The background service: on unless Ben turned it off. Notifications are asked for the first time it starts.
async function startBackground(places) {
  try {
    const s = await bg('status');
    if (!s.notifications) await bg('request_permissions', { permissions: ['notifications'] }).catch(() => {});
    bgs = await bg('start', { dir: dir || undefined, places: places ?? s.places });   // no dir yet: keep the saved one
    localStorage.removeItem('jarvis-bg-off');
  } catch { bgs = null; }
}

async function placesOn() {
  let s = await bg('request_permissions', { permissions: ['location'] }).catch(() => null);
  if (s?.location !== 'granted') { error = 'Places needs location. Allow it, then try again.'; return; }
  await startBackground(true);
  if (!bgs?.backgroundLocation) await bg('request_permissions', { permissions: ['backgroundLocation'] }).catch(() => {});
}

document.querySelector('nav').addEventListener('click', (e) => { const t = e.target.closest('button')?.dataset.tab; if (t) { tab = t; error = ''; refresh(); } });
$('send').addEventListener('click', send);
$('input').addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } });
$('view').addEventListener('change', async (e) => {
  const id = e.target.dataset?.place;
  if (id) { await op('renamePlace', { id, name: e.target.value }).catch(() => {}); render(); }
});
$('view').addEventListener('click', async (e) => {
  const done = e.target.closest('[data-done]')?.dataset.done;
  if (done) { await op('setDone', { id: done }).catch(() => {}); return render(); }
  const id = e.target.id;
  if (id === 'retry') { error = ''; await reload(); await refresh(); return; }
  if (id === 'scan') {
    try {
      await invoke('plugin:barcode-scanner|request_permissions').catch(() => null);
      const r = await invoke('plugin:barcode-scanner|scan', { windowed: false, formats: ['QR_CODE'] });
      await pairWith(r?.content ?? '');
    } catch (err) { error = `The scan didn't work (${err}). You can paste the pairing text instead.`; render(); }
  } else if (id === 'pastepair') await pairWith($('pairtext').value);
  else if (id === 'unpair') { st = (await invoke('unpair')).state; await refresh(); }
  else if (id === 'savekey') {
    const k = $('key').value.trim();
    if (!/^sk-ant-[\w-]{20,}$/.test(k)) { error = 'That doesn\'t look like an Anthropic API key (sk-ant-…).'; return render(); }
    try { await invoke('set_key', { key: k }); error = ''; } catch (err) { error = String(err); }
    await refresh();
  } else if (id === 'bgon') { await startBackground(); await refresh(); }
  else if (id === 'bgoff') { bgs = await bg('stop').catch(() => bgs); localStorage.setItem('jarvis-bg-off', '1'); await refresh(); }
  else if (id === 'allownotify') { await bg('request_permissions', { permissions: ['notifications'] }).catch(() => {}); await refresh(); }
  else if (id === 'placeson') { error = ''; await placesOn(); await refresh(); }
  else if (id === 'placesoff') { await startBackground(false); await refresh(); }
  else if (id === 'bgloc') { await bg('request_permissions', { permissions: ['backgroundLocation'] }).catch(() => {}); await refresh(); }
});

// The laptop synced (or places came in) while this page was open: show it.
T.event.listen('state-changed', reload);
document.addEventListener('visibilitychange', () => { if (!document.hidden) { reload(); refresh(); } });

(async () => {
  // Before this version the memory lived in the page; it moves to the app once (same phone id, same pairing).
  const old = localStorage.getItem('jarvis-phone-state');
  if (old) {
    try { await invoke('state_import', { state: JSON.parse(old) }); } catch { /* kept below */ }
    localStorage.setItem('jarvis-phone-state-before-background', old);
    localStorage.removeItem('jarvis-phone-state');
  }
  try { const r = await invoke('state_get'); st = r.state; dir = r.dir; } catch (e) { error = `The phone's memory didn't open: ${e}`; }
  if (localStorage.getItem('jarvis-bg-off') !== '1') await startBackground();
  await refresh();
  setInterval(status, 30_000);
})();
