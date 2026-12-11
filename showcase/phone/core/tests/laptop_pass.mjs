// End to end: the laptop's real sync pass (sidecar/phonesync.mjs, phonelink.mjs) against the phone's real server
// (examples/serve.rs). Run: node tests/laptop_pass.mjs (builds the example first).
import assert from 'node:assert/strict';
import { spawn, execFileSync } from 'node:child_process';
import readline from 'node:readline';
import { makePairing, pairingText, exchange, request } from '../../../tauri/sidecar/phonelink.mjs';
import { phonePass } from '../../../tauri/sidecar/phonesync.mjs';

execFileSync('cargo', ['build', '--quiet', '--example', 'serve'], { stdio: 'inherit' });
const pairing = makePairing({ device: 'a1b2c3d4e5f6', name: 'Laptop' });
const child = spawn('target/debug/examples/serve', [pairingText(pairing)], { stdio: ['ignore', 'pipe', 'inherit'] });
const lines = readline.createInterface({ input: child.stdout });
const queue = []; let wake = null;
lines.on('line', (l) => { queue.push(JSON.parse(l)); wake?.(); });
const next = async () => { while (!queue.length) await new Promise((r) => { wake = r; }); return queue.shift(); };
try {
  const { port } = await next();
  const local = { commitments: [], facts: [{ id: 'f1', text: 'Trades MGC in the London session', createdAt: 1 }], basis: 1, trusted: true };
  let sent = [], ack = 0, phone = null, state;
  const deps = (over = {}) => ({
    pairing, ack, log: () => {}, findGateway: async () => '127.0.0.1', exchange: (o) => exchange({ ...o, port }),
    snapshot: () => local, readState: () => state, writeState: (s) => { state = s; }, apply: async () => true,
    sendEvents: async (ev) => { sent.push(...ev); return true; }, learned: async () => [{ kind: 'habit', text: 'Coffee at 9' }],
    setAck: (n) => { ack = n; }, setPhone: (id) => { phone = id; }, ...over });

  let r = await phonePass(deps());
  assert.equal(r.status, 'ok', JSON.stringify(r));
  const { got } = await next();
  assert.ok(got.mem?.items?.['f:f1'], 'the phone got the laptop\'s memory');
  assert.deepEqual(got.learned, [{ kind: 'habit', text: 'Coffee at 9' }]);
  assert.deepEqual(sent.map((e) => e.id), ['0a0b0c0d0e0f:1', '0a0b0c0d0e0f:2']); assert.equal(ack, 2); assert.equal(phone, '0a0b0c0d0e0f');
  r = await phonePass(deps({ ack }));
  assert.equal(r.events, 0, 'acked events don\'t come again'); await next();

  // a laptop with another key gets no answer at all; the same request twice is answered once
  const other = makePairing({ device: 'a1b2c3d4e5f6' });
  assert.equal((await phonePass(deps({ pairing: other }))).status, 'error');
  const msg = request({ key: Buffer.from(pairing.key, 'base64'), laptop: pairing.laptop, body: { hello: true } });
  assert.equal((await exchange({ host: '127.0.0.1', port, msg })).status, 'ok');
  assert.equal((await exchange({ host: '127.0.0.1', port, msg })).status, 'error', 'a replay gets nothing');
  console.log('laptop pass against the phone server: passed');
} finally { child.kill(); }
