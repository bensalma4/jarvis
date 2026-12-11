// One laptop ↔ phone sync pass (phonesync.mjs) against a fake phone. Run: npm test
import assert from 'node:assert/strict';
import { makePairing, exchange, openRequest, reply, requestNonce } from '../phonelink.mjs';
import { merge } from '../sync.mjs';
import { startFakePhone } from './phonefake.mjs';
const { phonePass } = await import('../phonesync.mjs');

const NOW = 1_800_000_000_000;
const pairing = makePairing({ device: 'a1b2c3', name: 'Laptop' });
const phoneFact = { id: 'f9', text: 'Parks at the north lot', createdAt: NOW - 5000 };
let phoneSaw;
const fp = await startFakePhone({ pairing, phone: 'beef', now: () => NOW, answer: (b) => {
  if (b.hello) return { phone: { device: 'beef', name: 'Pixel' } };
  phoneSaw = b;
  const mine = merge({ local: { commitments: [], facts: [phoneFact] }, device: 'beef', now: NOW });
  return { phone: { device: 'beef', name: 'Pixel' }, mem: mine.out,
    events: [{ id: 'beef:1', kind: 'note', start: new Date(NOW).toISOString(), text: 'Call the broker' },
             { id: 'beef:2', kind: 'stay', start: new Date(NOW - 3600e3).toISOString(), end: new Date(NOW).toISOString(), place: 'Gym' }]
      .filter((e) => Number(e.id.split(':')[1]) > (b.ack ?? 0)) };
} });

const local = { commitments: [], facts: [{ id: 'f1', text: 'Trades MGC in the London session', createdAt: NOW - 9000 }], basis: 1, trusted: true };
let state, applied, sent = [], ack = 0, phoneId = null;
const deps = (over = {}) => ({
  pairing, now: NOW, ack, log: () => {},
  findGateway: async () => '127.0.0.1', exchange: (o) => exchange({ ...o, port: fp.port }),
  snapshot: () => local, readState: () => state, writeState: (s) => { state = s; },
  apply: async (r) => { applied = r; local.facts = r.facts; local.commitments = r.commitments; return true; },
  sendEvents: async (ev) => { sent.push(...ev); return true; }, learned: async () => [{ kind: 'habit', text: 'Coffee at 9' }],
  setAck: (n) => { ack = n; }, setPhone: (id) => { phoneId = id; }, ...over });

let r = await phonePass(deps());
assert.equal(r.status, 'ok');
assert.deepEqual(local.facts.map((f) => f.id).sort(), ['f1', 'f9'], 'the phone\'s fact is here now');
assert.deepEqual(sent.map((e) => e.id), ['beef:1', 'beef:2']); assert.equal(ack, 2); assert.equal(phoneId, 'beef');
assert.deepEqual(phoneSaw.learned, [{ kind: 'habit', text: 'Coffee at 9' }], 'the phone gets what JARVIS learned');
assert.ok(phoneSaw.mem.items['f:f1'], 'and this laptop\'s memory');
r = await phonePass(deps());
assert.equal(r.events, 0, 'events are sent once (acked)');

// the core can't take the events now: not acked, so they come again next time
sent = []; ack = 0;
r = await phonePass(deps({ sendEvents: async () => false }));
assert.equal(ack, 0); assert.equal(r.status, 'ok');

// the phone's app is in the background and can't answer in time: it says busy, and nothing is applied or acked
{
  let applies = 0; const busyAck = ack;
  const fpBusy = await startFakePhone({ pairing, phone: 'beef', now: () => NOW, answer: (b) => (b.hello ? { phone: { device: 'beef' } } : { phone: { device: 'beef' }, busy: true }) });
  const rb = await phonePass(deps({ exchange: (o) => exchange({ ...o, port: fpBusy.port }), apply: async () => { applies++; return true; } }));
  assert.equal(rb.status, 'busy'); assert.equal(applies, 0); assert.equal(ack, busyAck);
  fpBusy.close();
}

// memory goes out only after the paired phone said hello: a gateway that isn't it gets a hello and nothing more
const bodies = [];
const spy = (o) => { bodies.push(o.msg); return { status: 'error', error: 'UND_ERR_SOCKET' }; };
assert.equal((await phonePass(deps({ exchange: spy }))).status, 'error');
assert.equal(bodies.length, 1, 'only the hello');
const helloSize = JSON.stringify(bodies[0]).length;
assert.ok(helloSize < 400, `the hello carries no memory (${helloSize} bytes)`);

// not on the phone's hotspot / app not listening / no gateway
assert.equal((await phonePass(deps({ findGateway: async () => null }))).status, 'away');
assert.equal((await phonePass(deps({ exchange: async () => ({ status: 'refused' }) }))).status, 'refused');
// a reply from a different phone than the paired one is dropped
assert.equal((await phonePass(deps({ pairing: { ...pairing, phone: 'dead' } }))).status, 'error');
fp.close();
console.log('phonesync tests: passed');
