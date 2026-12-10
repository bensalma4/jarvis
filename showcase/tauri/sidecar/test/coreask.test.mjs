// One face: questions from JARVIS core (Allow/Deny, Install/Later, "may I learn") and its status lines are asked and
// said by this app, and the answer goes back to the core. Run: npm test
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
const J = await import('../jarvis.mjs');

const TMP = fs.mkdtempSync(path.join(os.tmpdir(), 'jarvis-ask-test-'));
process.on('exit', () => fs.rmSync(TMP, { recursive: true, force: true }));
const file = path.join(TMP, 'link.json');
fs.writeFileSync(file, JSON.stringify({ url: 'http://127.0.0.1:47821/mcp', token: 'tok', version: '0.16.5' }));
const NOW = 1_800_000_000_000;
const mcp = { has: () => true, add: async () => {}, remove: async () => {} };
const config = { jarvisLink: 'http://127.0.0.1:47821/mcp|tok', jarvisAutoStart: false };

let asks = [], notes = [];
const posts = [];
const fetchImpl = async (url, opts = {}) => {
  if (opts.method === 'POST') { posts.push([new URL(url).pathname, JSON.parse(opts.body)]); return { ok: true }; }
  return { ok: true, json: async () => ({ notes, last: notes.length ? notes.at(-1).id : 0, asks }) };
};
const shown = [], said = [], delivered = [];
let reply = null;               // resolves the ask that's showing
const link = J.createJarvisLink({ mcp, getConfig: () => config, saveConfig: () => {}, file, fetchImpl, now: () => NOW,
  deliver: async (n) => { delivered.push(...n); return true; },
  onAsk: (a, signal) => new Promise((res) => { shown.push(a); reply = res; signal.addEventListener('abort', () => res(null), { once: true }); }),
  onInfo: (text) => said.push(text) });
const tick = () => new Promise((r) => setTimeout(r, 0));

// an ask is shown once, however many polls see it; the answer goes back
asks = [{ id: 'q7', section: 'UPDATE', title: 'A new JARVIS is ready', text: 'JARVIS build 17 (78 MB).', choices: ['Install', 'Later'] }];
await link.poll(); await link.poll();
assert.equal(shown.length, 1); assert.deepEqual(shown[0].choices, ['Install', 'Later']);
reply(true); await tick(); await tick();
assert.deepEqual(posts, [['/mcp/answer', { id: 'q7', yes: true }]]);
// Esc / the second button = no
asks = [{ id: 'q8', section: 'ROAMIES ASKS', title: 'Close Notepad?', text: '', choices: ['Allow', 'Deny'] }];
await link.poll(); reply(false); await tick(); await tick();
assert.deepEqual(posts.at(-1), ['/mcp/answer', { id: 'q8', yes: false }]);
// an ask that's gone from the core (expired, cancelled) is closed here and not answered
asks = [{ id: 'q9', section: 'MEMORY', title: 'Let JARVIS learn from your day?', text: '', choices: ['Turn on', 'No'] }];
await link.poll(); assert.equal(shown.at(-1).id, 'q9');
asks = []; await link.poll(); await tick(); await tick();
assert.equal(posts.length, 2, 'not answered');

// INFO lines are said as they are; everything else still goes to the brain as notes
notes = [{ id: 1, section: 'INFO', title: '', text: 'JARVIS is up to date.', ts: NOW / 1000 },
         { id: 2, section: 'REMINDER', title: 'Reminder', text: 'Stretch', ts: NOW / 1000 }];
await link.poll();
assert.deepEqual(said, ['JARVIS is up to date.']);
assert.deepEqual(delivered.map((n) => n.text), ['Stretch']);

// the update button: the core checks (this app's own updater is off in the JARVIS build)
assert.equal(await link.checkUpdate(), true); assert.deepEqual(posts.at(-1), ['/mcp/update', {}]);
// request: a command that answers with data
const reqs = [];
const link2 = J.createJarvisLink({ mcp, getConfig: () => config, saveConfig: () => {}, file, now: () => NOW, deliver: async () => true,
  fetchImpl: async (url, opts = {}) => { reqs.push([new URL(url).pathname, JSON.parse(opts.body)]); return { ok: true, json: async () => ({ ok: true, result: { added: 2 } }) }; } });
assert.deepEqual(await link2.request('phone_events', { events: [1, 2] }), { added: 2 });
assert.deepEqual(reqs.at(-1), ['/mcp/phone_events', { events: [1, 2] }]);
const link3 = J.createJarvisLink({ mcp, getConfig: () => config, saveConfig: () => {}, file, now: () => NOW, deliver: async () => true,
  fetchImpl: async () => ({ ok: false, json: async () => ({ ok: false }) }) });
assert.equal(await link3.request('memory_items'), null);
console.log('core asks ok');
