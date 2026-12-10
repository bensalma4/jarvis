// The laptop ↔ phone link (JARVIS build): pairing by QR, and the sealed messages of one sync over the phone's hotspot.
// The phone listens on PORT; the laptop only connects out. Every message is AES-256-GCM (sync.mjs seal) with the
// pairing key, bound to the sender's id, time-stamped and with a one-time nonce, so a copy can't be replayed.
import { randomBytes } from 'node:crypto';
import qrcode from 'qrcode-generator';
import { seal, unseal } from './sync.mjs';

export const PORT = 47833;
export const VERSION = 1;
export const SKEW_MS = 120_000;
const PREFIX = 'jarvis-pair:';

/** A new pairing for the QR: this laptop's id and name, and a fresh 32-byte key. */
export const makePairing = ({ device, name = '' }) =>
  ({ v: VERSION, laptop: String(device), name: String(name).slice(0, 60), key: randomBytes(32).toString('base64') });
export const pairingText = (p) => PREFIX + Buffer.from(JSON.stringify(p)).toString('base64url');
/** What a scanned QR says, or null if it isn't a JARVIS pairing. */
export function readPairing(text) {
  const s = String(text ?? '');
  if (!s.startsWith(PREFIX)) return null;
  try {
    const p = JSON.parse(Buffer.from(s.slice(PREFIX.length), 'base64url').toString('utf8'));
    if (p?.v !== VERSION || typeof p.laptop !== 'string' || !/^[0-9a-f]{1,16}$/.test(p.laptop)) return null;
    if (typeof p.key !== 'string' || Buffer.from(p.key, 'base64').length !== 32) return null;
    return { v: p.v, laptop: p.laptop, name: String(p.name ?? '').slice(0, 60), key: p.key };
  } catch { return null; }
}

const fresh = (at, now) => Number.isFinite(at) && Math.abs(now - at) <= SKEW_MS;

/** The laptop's request: body sealed with the laptop's id bound in. */
export function request({ key, laptop, body, now = Date.now(), nonce = randomBytes(12).toString('hex') }) {
  return { laptop, box: seal(key, { v: VERSION, nonce, at: now, body }, `laptop:${laptop}`) };
}
/** On the phone: the request's body. Throws if it doesn't open, is stale, or was seen before (seen: a Set of nonces). */
export function openRequest({ key, laptop, msg, now = Date.now(), seen }) {
  if (msg?.laptop !== laptop) throw new Error('not the paired laptop');
  const m = unseal(key, msg.box, `laptop:${laptop}`);
  if (!fresh(m.at, now)) throw new Error('bad time');
  if (seen?.has(m.nonce)) throw new Error('replay');
  seen?.add(m.nonce);
  return m.body;
}
/** The phone's answer to one request (its nonce), with the phone's id bound in. */
export function reply({ key, phone, nonce, body, now = Date.now() }) {
  return { phone, box: seal(key, { v: VERSION, re: nonce, at: now, body }, `phone:${phone}`) };
}
/** On the laptop: the answer's body. Throws unless it opens and answers this request. */
export function openReply({ key, phone, nonce, msg, now = Date.now() }) {
  if (phone && msg?.phone !== phone) throw new Error('not the paired phone');
  const m = unseal(key, msg.box, `phone:${msg.phone}`);
  if (m.re !== nonce) throw new Error('not an answer to this request');
  if (!fresh(m.at, now)) throw new Error('bad time');
  return m.body;
}

/** The request's nonce, for the phone's answer (unseals it; throws like openRequest). */
export const requestNonce = ({ key, laptop, msg }) => unseal(key, msg.box, `laptop:${laptop}`).nonce;

// ---------- finding the phone ----------
// On the phone's hotspot, the phone is this PC's default gateway.
export function gatewayFrom(text, platform) {
  const s = String(text ?? '');
  if (platform === 'win32') {
    const m = /^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+(\d{1,3}(?:\.\d{1,3}){3})\s/m.exec(s);
    return m ? m[1] : null;
  }
  const m = /^default via (\d{1,3}(?:\.\d{1,3}){3})\b/m.exec(s);
  return m ? m[1] : null;
}
export async function findGateway({ platform = process.platform, run }) {
  try {
    const out = platform === 'win32' ? await run('route', ['print', '-4', '0.0.0.0']) : await run('ip', ['-4', 'route', 'show', 'default']);
    return gatewayFrom(out, platform);
  } catch { return null; }
}

// ---------- one exchange ----------
/** POSTs one sealed message to the phone. refused: the phone is there, the app isn't listening; unreachable: no answer. */
export async function exchange({ host, port = PORT, msg, timeout = 4000, fetchImpl = globalThis.fetch }) {
  try {
    const r = await fetchImpl(`http://${host}:${port}/jarvis/sync`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(msg), signal: AbortSignal.timeout(timeout) });
    if (!r.ok) return { status: 'error', error: `HTTP ${r.status}` };
    return { status: 'ok', msg: await r.json() };
  } catch (e) {
    const code = e?.cause?.code ?? e?.code;
    if (code === 'ECONNREFUSED') return { status: 'refused' };
    if (e?.name === 'TimeoutError' || code === 'ETIMEDOUT' || code === 'EHOSTUNREACH' || code === 'ENETUNREACH') return { status: 'unreachable' };
    return { status: 'error', error: String(code ?? e?.message ?? e).slice(0, 80) };
  }
}

/** The pairing as a QR (SVG data URL) for the panel. */
export function pairingQr(p) {
  const qr = qrcode(0, 'M'); qr.addData(pairingText(p)); qr.make();
  return `data:image/svg+xml;base64,${Buffer.from(qr.createSvgTag({ cellSize: 6, margin: 4, scalable: true })).toString('base64')}`;
}
