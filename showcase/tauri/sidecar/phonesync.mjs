// One laptop ↔ phone sync pass (JARVIS build), every side effect passed in (tested with test/phonefake.mjs):
// find the phone (this PC's gateway on its hotspot) → a hello, answered by the paired phone (a router or a hotel's
// network gets that and nothing more) → send this laptop's memory and what JARVIS learned → take the
// phone's memory and its new events → merge (sync.mjs, with the same brake) → apply → events to the core, then ack.
import { randomBytes } from 'node:crypto';
import { request, openReply } from './phonelink.mjs';
import { merge, cleanRemote, tooMuchGone } from './sync.mjs';

export async function phonePass(d) {
  const now = d.now ?? Date.now(), key = Buffer.from(d.pairing.key, 'base64');
  const host = await d.findGateway();
  if (!host) return { status: 'away' };
  const hi = randomBytes(12).toString('hex');
  const h = await d.exchange({ host, msg: request({ key, laptop: d.pairing.laptop, body: { hello: true }, now, nonce: hi }) });
  if (h.status !== 'ok') return { status: h.status, error: h.error };
  try {
    const who = openReply({ key, phone: d.pairing.phone, nonce: hi, msg: h.msg, now });
    if (!who?.phone?.device) throw new Error('no phone id');
  } catch (e) { d.log('phone_sync', { error: String(e.message).slice(0, 60) }); return { status: 'error', error: e.message }; }
  const snap = d.snapshot();
  if (snap.readOnly) return { status: 'error', error: 'memory here is from a newer JARVIS' };
  const state = snap.trusted ? d.readState() ?? undefined : undefined;
  const mine = merge({ local: snap, state, remotes: [], device: d.pairing.laptop, now });
  const nonce = randomBytes(12).toString('hex');
  const body = { mem: mine.out, learned: (await d.learned().catch(() => null)) ?? [], ack: d.ack ?? 0 };
  const x = await d.exchange({ host, msg: request({ key, laptop: d.pairing.laptop, body, now, nonce }) });
  if (x.status !== 'ok') return { status: x.status, error: x.error };
  let ans;
  try { ans = openReply({ key, phone: d.pairing.phone, nonce, msg: x.msg, now }); } catch (e) {
    d.log('phone_sync', { error: String(e.message).slice(0, 60) }); return { status: 'error', error: e.message };
  }
  if (ans?.busy) return { status: 'busy' };              // the phone's app couldn't answer now (in the background): next time
  const remote = cleanRemote(ans.mem, now);
  const r = merge({ local: snap, state, remotes: remote ? [remote] : [], device: d.pairing.laptop, now });
  if (tooMuchGone(r) && !d.allowOnce) return { status: 'paused', removed: r.removed, known: r.known };
  if (r.changed && !(await d.apply(r, snap.basis))) return { status: 'busy' };
  await d.writeState(r.state);
  if (ans.phone?.device) d.setPhone(String(ans.phone.device), String(ans.phone.name ?? ''));
  if (ans.usage && typeof ans.usage === 'object' && !Array.isArray(ans.usage)) await d.setUsage?.(ans.usage);   // the Costs page
  const events = Array.isArray(ans.events) ? ans.events : [];
  if (events.length && (await d.sendEvents(events))) {
    const top = Math.max(d.ack ?? 0, ...events.map((e) => Number(String(e.id).split(':')[1]) || 0));
    d.setAck(top);
  }
  return { status: 'ok', applied: r.changed, events: events.length };
}
