// JARVIS on the phone: the screens. Everything with keys or the network goes through the app (Tauri commands); the
// phone's memory and the sync answer live here (state.mjs, sync.mjs), so they run the laptop's own merge.
import * as St from './state.mjs';
import { answerSync } from './sync.mjs';
import { chat } from './chat.mjs';
import { plan } from './remind.mjs';

const T = window.__TAURI__;
const invoke = (cmd, args) => T.core.invoke(cmd, args);
const $ = (id) => document.getElementById(id);
const st = St.load(localStorage);
const save = () => { St.save(localStorage, st); queueReminders(); };
let tab = 'chat', convo = [], shown = [], info = { hasKey: false, paired: false }, error = '';

const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
const ago = (t) => { if (!t) return 'never'; const m = Math.round((Date.now() - t) / 60e3); return m < 1 ? 'just now' : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`; };
const time = (t) => new Date(t).toLocaleString([], { weekday: 'short', hour: '2-digit', minute: '2-digit' });

function status() {
  $('status').textContent = !info.paired ? 'Not paired with the laptop' : `${st.laptop?.name || 'Laptop'} · synced ${ago(st.lastSync)}`;
}

function render() {
  for (const b of document.querySelectorAll('nav button')) b.classList.toggle('on', b.dataset.tab === tab);
  $('composer').hidden = tab !== 'chat' && tab !== 'notes';
  $('input').placeholder = tab === 'notes' ? 'A note for JARVIS on the laptop…' : 'Ask JARVIS…';
  const v = $('view');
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
    v.innerHTML = '<h2>Reminders and to-dos</h2>'
      + (open.length ? open.map((c) => `<div class="item ${c.due && c.due <= Date.now() ? 'due' : ''}"><span dir="auto">${esc(c.text)}</span><small>${c.due ? time(c.due) : ''}</small><button class="plain" data-done="${esc(c.id)}">Done</button></div>`).join('') : '<p class="empty">Nothing open.</p>')
      + '<h2>What you told JARVIS</h2>'
      + (st.memory.facts.length ? st.memory.facts.map((f) => `<div class="item"><span dir="auto">${esc(f.text)}</span></div>`).join('') : '<p class="empty">Nothing yet.</p>')
      + `<h2>What JARVIS learned (${st.learned.length})</h2>`
      + (st.learned.length ? st.learned.slice(0, 80).map((x) => `<div class="item"><span dir="auto">${esc(x.text)}</span></div>`).join('') : '<p class="empty">Comes with the first sync.</p>');
  } else {
    v.innerHTML = `<h2>Laptop</h2>
      <p>${info.paired ? `Paired with <b>${esc(st.laptop?.name || 'the laptop')}</b>. It syncs whenever the laptop is on this phone's hotspot and this app is open. Last sync: ${ago(st.lastSync)}.` : 'Not paired. On the laptop: JARVIS panel → General → Phone → Pair, then scan the code here.'}</p>
      <p>${info.paired ? '<button class="plain danger" id="unpair">Unpair</button>' : '<button class="go" id="scan" style="padding:10px 16px">Scan the pairing code</button>'}</p>
      ${info.paired ? '' : '<p class="note">No camera? Paste the pairing text:</p><div style="display:flex;gap:8px"><input id="pairtext" placeholder="jarvis-pair:…"><button class="plain" id="pastepair">Pair</button></div>'}
      <h2>Claude key</h2>
      <p>${info.hasKey ? 'Saved on this phone (only this app can read it).' : 'Needed for chat. Paste your Anthropic API key; it stays on this phone.'}</p>
      <div style="display:flex;gap:8px"><input id="key" type="password" placeholder="sk-ant-…" autocomplete="off"><button class="plain" id="savekey">Save</button></div>
      ${error ? `<p class="err">${esc(error)}</p>` : ''}
      <h2>This phone</h2><p class="note">ID ${esc(st.device)} · ${st.events.length} waiting for the laptop</p>`;
  }
  status();
}

// Reminders become Android notifications, scheduled in the system: they come when this app is closed too.
// Every save re-plans (a reminder set in chat, done, or brought by the laptop's sync).
let remindTimer = null, notifyAllowed = null;
function queueReminders() { clearTimeout(remindTimer); remindTimer = setTimeout(() => reminders().catch(() => {}), 300); }
async function reminders() {
  const p = plan(st.memory.commitments, st.scheduled);
  if (!p.add.length && !p.cancel.length && JSON.stringify(p.next) === JSON.stringify(st.scheduled)) return;
  if (p.cancel.length) await invoke('plugin:notification|cancel', { notifications: p.cancel }).catch(() => {});
  if (p.add.length && notifyAllowed === null) {
    notifyAllowed = await invoke('plugin:notification|is_permission_granted').catch(() => false);
    if (!notifyAllowed) notifyAllowed = (await invoke('plugin:notification|request_permission').catch(() => 'denied')) === 'granted';
  }
  if (p.add.length && !notifyAllowed) { notifyAllowed = null; return; }    // ask again at the next change
  const next = { ...p.next };
  for (const a of p.add) {
    try {
      await invoke('plugin:notification|notify', { options: { id: a.nid, title: a.title, body: a.body, autoCancel: true,
        schedule: { at: { date: new Date(a.at).toISOString(), repeating: false, allowWhileIdle: true } } } });
    } catch { delete next[a.cid]; }                                         // try again at the next change
  }
  st.scheduled = next; St.save(localStorage, st);
}

async function refresh() { try { info = await invoke('phone_info'); } catch (e) { error = String(e); } render(); }

async function pairWith(text) {
  error = '';
  try {
    const p = await invoke('pair', { text: String(text).trim() });
    st.laptop = { id: p.laptop, name: p.name }; save();
  } catch (e) { error = `That isn't a JARVIS pairing code (${e}).`; }
  await refresh();
}

async function send() {
  const text = $('input').value.trim();
  if (!text) return;
  $('input').value = ''; error = '';
  if (tab === 'notes') { St.addNote(st, text); save(); return render(); }
  if (!info.hasKey) { error = 'Add your Claude key in Settings first.'; return render(); }
  shown.push({ me: true, text }); render();
  $('orb').classList.add('busy');
  try {
    const r = await chat(st, [...convo, { role: 'user', content: text }], { claude: (body) => invoke('claude', { body }) });
    convo = r.messages.slice(-16); save();
    shown.push({ me: false, text: r.text || '(no answer)' });
  } catch (e) { error = `Claude didn't answer: ${e}`; }
  save();                                          // what tools already did counts even if a later round failed
  $('orb').classList.remove('busy');
  render();
}

document.querySelector('nav').addEventListener('click', (e) => { const t = e.target.closest('button')?.dataset.tab; if (t) { tab = t; error = ''; render(); } });
$('send').addEventListener('click', send);
$('input').addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } });
$('view').addEventListener('click', async (e) => {
  const done = e.target.closest('[data-done]')?.dataset.done;
  if (done) { St.setDone(st, done); save(); return render(); }
  const id = e.target.id;
  if (id === 'scan') {
    try {
      await invoke('plugin:barcode-scanner|request_permissions').catch(() => null);
      const r = await invoke('plugin:barcode-scanner|scan', { windowed: false, formats: ['QR_CODE'] });
      await pairWith(r?.content ?? '');
    } catch (err) { error = `The scan didn't work (${err}). You can paste the pairing text instead.`; render(); }
  } else if (id === 'pastepair') await pairWith($('pairtext').value);
  else if (id === 'unpair') { await invoke('unpair'); st.laptop = null; save(); await refresh(); }
  else if (id === 'savekey') {
    const k = $('key').value.trim();
    if (!/^sk-ant-[\w-]{20,}$/.test(k)) { error = 'That doesn\'t look like an Anthropic API key (sk-ant-…).'; return render(); }
    try { await invoke('set_key', { key: k }); error = ''; } catch (err) { error = String(err); }
    await refresh();
  }
});

// The laptop syncs: the app hands the opened request here and sends back what this returns (sealed by the app).
T.event.listen('sync-request', async ({ payload }) => {
  let reply;
  try { reply = answerSync(st, payload.body); save(); } catch (e) { reply = { phone: { device: st.device, name: st.name }, busy: true }; }
  await invoke('sync_answer', { id: payload.id, reply }).catch(() => {});
  render();
});

invoke('set_phone', { device: st.device, name: st.name }).catch(() => {}).finally(refresh);
queueReminders();
setInterval(status, 30_000);
