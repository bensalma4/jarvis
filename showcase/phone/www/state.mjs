// The phone's own state (JARVIS on the phone), kept in the page's storage: its id, memory (the laptop's format), what
// the laptop's JARVIS learned, and events for the laptop (notes, chat summaries) until the laptop acks them.
import { newDevice } from './syncmerge.mjs';

const KEY = 'jarvis-phone-state';
const hex = (n) => [...globalThis.crypto.getRandomValues(new Uint8Array(n))].map((b) => b.toString(16).padStart(2, '0')).join('');

export function load(storage) {
  let s = null;
  try { s = JSON.parse(storage.getItem(KEY) ?? 'null'); } catch { s = null; }
  s = s && typeof s === 'object' ? s : {};
  const st = {
    device: /^[0-9a-f]{12}$/.test(s.device ?? '') ? s.device : newDevice(),
    name: typeof s.name === 'string' && s.name ? s.name : 'Phone',
    memory: { commitments: Array.isArray(s.memory?.commitments) ? s.memory.commitments : [], facts: Array.isArray(s.memory?.facts) ? s.memory.facts : [] },
    mergeState: s.mergeState ?? undefined,
    learned: Array.isArray(s.learned) ? s.learned : [],
    events: Array.isArray(s.events) ? s.events : [],
    seq: Number.isInteger(s.seq) ? s.seq : 0,
    laptop: s.laptop ?? null,            // { id, name } once paired (the key stays in the app, not here)
    lastSync: s.lastSync ?? null,
    scheduled: s.scheduled && typeof s.scheduled === 'object' ? s.scheduled : {},   // reminder notifications (remind.mjs)
    places: Array.isArray(s.places) ? s.places : [],     // where Ben stays (places.mjs); coordinates stay on the phone
    usage: s.usage && typeof s.usage === 'object' ? s.usage : {},   // Claude tokens by local day and model, for the laptop's Costs page
    stays: Array.isArray(s.stays) ? s.stays : [],
  };
  if (st.device !== s.device) save(storage, st);           // the phone's id is fixed from its first run
  return st;
}
export const save = (storage, st) => storage.setItem(KEY, JSON.stringify(st));

function event(st, kind, text, now, extra = {}) {
  const t = String(text ?? '').trim().slice(0, 2000);
  if (!t) return null;
  st.seq += 1;
  const e = { id: `${st.device}:${st.seq}`, kind, start: new Date(now).toISOString(), text: t, ...extra };
  st.events.push(e);
  return e;
}
export const addNote = (st, text, now = Date.now()) => event(st, 'note', text, now);

const pad2 = (n) => String(n).padStart(2, '0');
const localDay = (t) => { const d = new Date(t); return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`; };
/** One Claude call's tokens (the API's usage object), added to the day's count; the last 62 days are kept. */
export function addUsage(st, model, u = {}, now = Date.now()) {
  if (!model) return null;
  const day = localDay(now);
  const m = ((st.usage[day] ??= {})[model] ??= { in: 0, out: 0, cacheRead: 0, cacheWrite: 0, calls: 0 });
  m.in += Number(u.input_tokens) || 0; m.out += Number(u.output_tokens) || 0;
  m.cacheRead += Number(u.cache_read_input_tokens) || 0; m.cacheWrite += Number(u.cache_creation_input_tokens) || 0; m.calls += 1;
  for (const d of Object.keys(st.usage).sort().slice(0, -62)) delete st.usage[d];
  return m;
}
// A stay for the laptop: the place's name and the times, never coordinates.
export function addStayEvent(st, start, end, place) {
  st.seq += 1;
  const e = { id: `${st.device}:${st.seq}`, kind: 'stay', start: new Date(start).toISOString(), end: new Date(end).toISOString(), place: String(place).slice(0, 80) };
  st.events.push(e);
  return e;
}
export const addChatSummary = (st, text, now = Date.now()) => event(st, 'chat', text, now);

export function addFact(st, text, now = Date.now()) {
  const t = String(text ?? '').trim().slice(0, 500);
  if (!t) return null;
  const f = { id: `f${hex(6)}`, text: t, createdAt: now };
  st.memory.facts.push(f);
  return f;
}
export function addReminder(st, text, due, now = Date.now()) {
  const t = String(text ?? '').trim().slice(0, 200);
  if (!t) return null;
  const c = { id: `c${hex(6)}`, text: t, due: Number.isFinite(due) ? due : null, createdAt: now, status: 'open', remindedAt: null, kind: 'reminder' };
  st.memory.commitments.push(c);
  return c;
}
export function setDone(st, id, now = Date.now()) {
  const c = st.memory.commitments.find((x) => x.id === id);
  if (c) { c.status = 'done'; c.doneAt = now; }
  return c ?? null;
}
