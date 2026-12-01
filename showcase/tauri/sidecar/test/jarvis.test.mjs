// Linking to JARVIS core (Ben's own assistant program): the link file, the connection, notes said by the character.
// Run: npm test
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
const J = await import('../jarvis.mjs');

const TMP = fs.mkdtempSync(path.join(os.tmpdir(), 'jarvis-link-test-'));
process.on('exit', () => fs.rmSync(TMP, { recursive: true, force: true }));
const file = path.join(TMP, 'link.json');
const write = (o) => fs.writeFileSync(file, JSON.stringify(o));

// where the file is
assert.equal(J.linkPath({ LOCALAPPDATA: 'C:\\Users\\B\\AppData\\Local' }, 'win32'), path.join('C:\\Users\\B\\AppData\\Local', 'JarvisPilot', 'link.json'));
assert.equal(J.linkPath({}, 'darwin'), null);
// only a local http address with a token is accepted
assert.equal(J.readLink(file), null);
write({ url: 'http://evil.com:47821/mcp', token: 't' }); assert.equal(J.readLink(file), null);
write({ url: 'http://127.0.0.1:47821/mcp' }); assert.equal(J.readLink(file), null);
write({ url: 'http://127.0.0.1:47821/mcp', token: 'tok', version: '0.12.0' });
assert.deepEqual(J.readLink(file), { url: 'http://127.0.0.1:47821/mcp', notes: 'http://127.0.0.1:47821/mcp/notes', token: 'tok', version: '0.12.0' });

// messages
const msg = J.noteMessage([{ section: 'PC HEALTH', title: 'Memory at 93%', text: 'Chrome uses 6 GB.', hint: 'App: chrome.exe' }], 'Ben');
assert.match(msg, /^\(System, not Ben: JARVIS/); assert.match(msg, /- \[PC HEALTH\] Memory at 93%: Chrome uses 6 GB\. \(App: chrome\.exe\)/);
assert.match(J.promptLine('Ben'), /private/);

// the link: connects once, trusted; notes delivered, old ones skipped on first contact, retried while busy
const added = [], removed = []; let has = false;
const mcp = { has: () => has, add: async (e) => { added.push(e); has = true; }, remove: async (n) => { removed.push(n); has = false; } };
const config = {}; let saves = 0;
const NOW = 1_800_000_000_000;
let notes = [{ id: 1, section: 'REMINDER', title: 'Old', text: 'from yesterday', ts: (NOW - 3_600_000) / 1000 },
             { id: 2, section: 'PC HEALTH', title: 'Memory at 93%', text: 'x', ts: (NOW - 5_000) / 1000 }];
const asked = [];
const fetchImpl = async (url, opts) => {
  asked.push([url, opts.headers.Authorization]);
  const after = Number(new URL(url).searchParams.get('after'));
  const items = notes.filter((n) => n.id > after);
  return { ok: true, json: async () => ({ notes: items, last: notes.length ? notes.at(-1).id : 0 }) };
};
const said = []; let busy = false;
const link = J.createJarvisLink({ mcp, getConfig: () => config, saveConfig: () => saves++, deliver: async (n) => (busy ? false : (said.push(n), true)),
  fetchImpl, file, now: () => NOW });
assert.equal(await link.poll(), J.POLL_MS);
await new Promise((r) => setTimeout(r, 0));
assert.equal(added.length, 1); assert.equal(added[0].name, 'jarvis'); assert.equal(added[0].secretHeaders.Authorization, 'Bearer tok');
assert.equal(config.mcpTrust.jarvis, 'always'); assert.equal(saves, 1);
assert.deepEqual(asked[0], ['http://127.0.0.1:47821/mcp/notes?after=0', 'Bearer tok']);
assert.deepEqual(said.map((b) => b.map((n) => n.id)), [[2]]);                 // the hour-old one is skipped
// a new note while busy waits, then goes out
notes.push({ id: 3, section: 'REMINDER', title: 'Reminder', text: 'Stretch', ts: NOW / 1000 }); busy = true;
await link.poll(); assert.equal(said.length, 1); assert.deepEqual(link.pending().map((n) => n.id), [3]);
busy = false; await link.poll(); assert.deepEqual(said.at(-1).map((n) => n.id), [3]); assert.deepEqual(link.pending(), []);
assert.match(asked.at(-1)[0], /after=3$/);
// same link again: no reconnect; a new token: reconnects
await link.poll(); assert.equal(added.length, 1);
write({ url: 'http://127.0.0.1:47821/mcp', token: 'tok2' }); await link.poll(); await new Promise((r) => setTimeout(r, 0));
assert.deepEqual(removed, ['jarvis']); assert.equal(added.at(-1).secretHeaders.Authorization, 'Bearer tok2');
// JARVIS stops (file removed): unlinked, slower checks
fs.rmSync(file); assert.equal(await link.poll(), J.IDLE_MS); assert.equal(link.linked(), false);
console.log('jarvis link ok');
