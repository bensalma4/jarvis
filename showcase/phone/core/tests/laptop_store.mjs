// End to end, background version: the laptop's real sync pass against the phone answering from its store (the
// page's modules running in Rust, no page). Run: node tests/laptop_store.mjs
import assert from 'node:assert/strict';
import { spawn, execFileSync } from 'node:child_process';
import readline from 'node:readline';
import fs from 'node:fs'; import os from 'node:os'; import path from 'node:path';
import { makePairing, pairingText, exchange } from '../../../tauri/sidecar/phonelink.mjs';
import { phonePass } from '../../../tauri/sidecar/phonesync.mjs';

execFileSync('cargo', ['build', '--quiet', '--example', 'serve_store'], { stdio: 'inherit' });
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'jarvis-phone-'));
const pairing = makePairing({ device: 'a1b2c3d4e5f6', name: 'Laptop' });
const child = spawn('target/debug/examples/serve_store', [pairingText(pairing), dir], { stdio: ['ignore', 'pipe', 'inherit'] });
const lines = readline.createInterface({ input: child.stdout });
const queue = []; let wake = null;
lines.on('line', (l) => { queue.push(JSON.parse(l)); wake?.(); });
const next = async () => { while (!queue.length) await new Promise((r) => { wake = r; }); return queue.shift(); };
try {
  const { port } = await next();
  let local = { commitments: [{ id: 'c0a1', text: 'Send the invoice', status: 'open', createdAt: 1, due: Date.now() + 3600e3, kind: 'reminder' }],
    facts: [{ id: 'f1', text: 'Trades MGC in the London session', createdAt: 1 }], basis: 1, trusted: true };
  let sent = [], ack = 0, state, applied = null, usage = null;
  const deps = {
    pairing, get ack() { return ack; }, log: () => {}, findGateway: async () => '127.0.0.1', exchange: (o) => exchange({ ...o, port }),
    snapshot: () => local, readState: () => state, writeState: (s) => { state = s; }, apply: async (m) => { applied = m; return true; },
    sendEvents: async (ev) => { sent.push(...ev); return true; }, learned: async () => [{ kind: 'habit', text: 'Coffee at 9' }],
    setAck: (n) => { ack = n; }, setPhone: () => {}, setUsage: (u) => { usage = u; } };
  const r = await phonePass(deps);
  assert.equal(r.status, 'ok', JSON.stringify(r));
  const { state: st } = await next();
  assert.ok(st.memory.facts.some((f) => f.text === 'Trades MGC in the London session'), "the laptop's facts are in the phone's store");
  assert.ok(st.memory.commitments.some((c) => c.text === 'Send the invoice'));
  assert.deepEqual(st.learned, [{ kind: 'habit', text: 'Coffee at 9' }]);
  assert.deepEqual(sent.map((e) => e.text), ['Note from the phone'], "the phone's note reached the laptop");
  assert.ok(applied?.facts?.some((f) => f.text === 'Parks at the north lot'), "the phone's fact reached the laptop's merge");
  assert.deepEqual(usage, {}, "the phone's Claude usage comes with the sync (none yet)");
  const notify = JSON.parse(fs.readFileSync(path.join(dir, 'notify.json'), 'utf8'));
  assert.deepEqual(notify.map((n) => n.body), ['Send the invoice'], "a laptop reminder becomes a phone notification, without the page");
  console.log('laptop ↔ phone store: passed');
} finally { child.kill(); fs.rmSync(dir, { recursive: true, force: true }); }
