// The memory merge, without Node APIs (JARVIS build), so the phone's page runs exactly the laptop's merge.
// sync.mjs re-exports all of it; the folder and file parts stay there.

/** SHA-256 of a string (UTF-8) as hex. */
export function sha256Hex(text) {
  const bytes = new TextEncoder().encode(String(text));
  const K = new Uint32Array([0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
    0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7,
    0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb,
    0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f,
    0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2]);
  const H = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
  const len = bytes.length, total = ((len + 9 + 63) >> 6) << 6, m = new Uint8Array(total);
  m.set(bytes); m[len] = 0x80;
  const dv = new DataView(m.buffer);
  dv.setUint32(total - 8, Math.floor(len / 0x20000000)); dv.setUint32(total - 4, (len << 3) >>> 0);
  const w = new Uint32Array(64), r = (x, n) => (x >>> n) | (x << (32 - n));
  for (let o = 0; o < total; o += 64) {
    for (let i = 0; i < 16; i++) w[i] = dv.getUint32(o + i * 4);
    for (let i = 16; i < 64; i++) {
      const s0 = r(w[i - 15], 7) ^ r(w[i - 15], 18) ^ (w[i - 15] >>> 3), s1 = r(w[i - 2], 17) ^ r(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let [a, b, c, d, e, f, g, h] = H;
    for (let i = 0; i < 64; i++) {
      const t1 = (h + (r(e, 6) ^ r(e, 11) ^ r(e, 25)) + ((e & f) ^ (~e & g)) + K[i] + w[i]) >>> 0;
      const t2 = ((r(a, 2) ^ r(a, 13) ^ r(a, 22)) + ((a & b) ^ (a & c) ^ (b & c))) >>> 0;
      h = g; g = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    H[0] += a; H[1] += b; H[2] += c; H[3] += d; H[4] += e; H[5] += f; H[6] += g; H[7] += h;
  }
  return [...H].map((x) => x.toString(16).padStart(8, '0')).join('');
}

export const TOMB_DAYS = 60;
const SKEW_MS = 24 * 3600_000; // a stamp further ahead than this is a broken clock, not a change
const VOLATILE = { f: ['usedAt'], c: [] }; // fields that change all the time and never sync

const stable = (v) => JSON.stringify(v, Object.keys(v).sort());
const strip = (kind, v) => { const o = { ...v }; for (const k of VOLATILE[kind]) delete o[k]; return o; };
export const hashItem = (kind, v) => sha256Hex(stable(strip(kind, v))).slice(0, 16);
// An item's own idea of when it last changed, for the first pass (before there's any sync state).
const ownTime = (v) => Math.max(0, ...['createdAt', 'updatedAt', 'doneAt', 'remindedAt'].map((k) => (Number.isFinite(v?.[k]) ? v[k] : 0)));

/** A new device id (kept in config). */
export const newDevice = () => [...globalThis.crypto.getRandomValues(new Uint8Array(6))].map((b) => b.toString(16).padStart(2, '0')).join('');

// ---------- checking what another computer wrote ----------
const ID = /^[cf][0-9a-f]{1,16}$/;
const STATUS = new Set(['open', 'done', 'dropped']);
function validItem(key, v) {
  if (!v || typeof v !== 'object' || typeof v.id !== 'string' || `${key[0]}:${v.id}` !== key || !ID.test(v.id)) return false;
  if (typeof v.text !== 'string' || !v.text.trim() || v.text.length > 500) return false;
  if (key[0] === 'c') {
    if (!STATUS.has(v.status) || (v.due != null && !Number.isFinite(v.due)) || !Number.isFinite(v.createdAt)) return false;
    if (v.kind != null && v.kind !== 'reminder' && v.kind !== 'commitment') return false;
  }
  return Object.keys(v).length <= 20 && JSON.stringify(v).length <= 2000;
}
/** A remote file's contents → { device, items, tombs } with anything malformed dropped, or null. */
export function cleanRemote(data, now = Date.now()) {
  if (data?.version !== 1 || typeof data.device !== 'string' || typeof data.items !== 'object' || !data.items) return null;
  const items = {}, tombs = {};
  for (const [key, e] of Object.entries(data.items)) {
    if (/^[cf]:/.test(key) && Number.isFinite(e?.at) && e.at <= now + SKEW_MS && validItem(key, e.v)) items[key] = { v: e.v, at: e.at };
  }
  for (const [key, at] of Object.entries(data.tombs ?? {})) if (/^[cf]:[0-9a-f]{1,16}$/.test(key) && Number.isFinite(at) && at <= now + SKEW_MS) tombs[key] = at;
  return { device: data.device, items, tombs };
}

// ---------- the merge (pure) ----------
/**
 * local: { commitments, facts } as stored here. state: what the last pass saw ({ items: {key: {hash, at}}, tombs }).
 * remotes: cleaned files from the other computers. → { commitments, facts, state, out, changed }
 * out is this computer's file; changed says whether local memory needs replacing.
 */
export function merge({ local, state = { items: {}, tombs: {} }, remotes = [], device, name = '', now = Date.now() }) {
  const prevItems = state.items ?? {}, tombs = { ...(state.tombs ?? {}) };
  const mine = new Map();
  for (const [kind, list] of [['c', local.commitments ?? []], ['f', local.facts ?? []]]) {
    for (const v of list) {
      const key = `${kind}:${v.id}`, h = hashItem(kind, v), prev = prevItems[key];
      // Changed here since the last pass: stamped now. New to the sync state: its own times say when.
      mine.set(key, { v, at: prev ? (prev.hash === h ? prev.at : now) : ownTime(v) || now });
    }
  }
  // Gone since the last pass: deleted here.
  for (const key of Object.keys(prevItems)) if (!mine.has(key) && !(key in tombs)) tombs[key] = now;
  for (const r of remotes) for (const [key, at] of Object.entries(r.tombs)) if (!(at <= (tombs[key] ?? -1))) tombs[key] = at;

  const best = new Map(mine);
  for (const r of remotes) {
    for (const [key, e] of Object.entries(r.items)) {
      const cur = best.get(key);
      if (!cur || e.at > cur.at || (e.at === cur.at && stable(e.v) > stable(cur.v))) best.set(key, e);
    }
  }
  const keep = new Map();
  for (const [key, e] of best) if (!(key in tombs) || tombs[key] < e.at) keep.set(key, e);
  // An item that came back after its tombstone is alive again; the tombstone goes.
  for (const key of keep.keys()) delete tombs[key];
  const cut = now - TOMB_DAYS * 864e5;
  for (const [key, at] of Object.entries(tombs)) if (at < cut) delete tombs[key];

  const usedAt = new Map((local.facts ?? []).map((f) => [f.id, f.usedAt]));
  const pick = (kind) => [...keep].filter(([k]) => k[0] === kind).map(([, e]) => {
    const v = { ...e.v };
    if (kind === 'f') { delete v.usedAt; if (usedAt.get(v.id) != null) v.usedAt = usedAt.get(v.id); }
    return v;
  }).sort((a, b) => (a.createdAt ?? 0) - (b.createdAt ?? 0) || (a.id < b.id ? -1 : 1));
  const commitments = pick('c'), facts = pick('f');
  // What this computer knew (held, or saw last pass) that this pass removes, for the brake (tooMuchGone).
  const known = new Set([...mine.keys(), ...Object.keys(prevItems)]);
  const removed = [...known].filter((key) => !keep.has(key)).length;

  const items = {}, outItems = {};
  for (const [key, e] of keep) { items[key] = { hash: hashItem(key[0], e.v), at: e.at }; outItems[key] = { v: strip(key[0], e.v), at: e.at }; }
  const sig = (cs, fs) => [...cs.map((v) => `c:${v.id}:${hashItem('c', v)}`), ...fs.map((v) => `f:${v.id}:${hashItem('f', v)}`)].sort().join('|');
  const changed = sig(commitments, facts) !== sig(local.commitments ?? [], local.facts ?? []);
  return {
    commitments, facts, changed, removed, known: known.size,
    state: { items, tombs },
    out: { version: 1, device, name: String(name).slice(0, 60), at: now, items: outItems, tombs },
  };
}

export const BRAKE_MIN = 3;
/** A pass that would remove at least BRAKE_MIN items and over half of what this computer knew waits for the user:
 *  one broken or wiped memory file mustn't empty every computer. */
export const tooMuchGone = (r) => r.removed >= BRAKE_MIN && r.removed * 2 > r.known;
