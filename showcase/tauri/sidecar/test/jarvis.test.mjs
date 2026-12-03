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
assert.match(J.promptLine('Ben'), /private/); assert.match(J.promptLine('Ben'), /rate_comment/);
assert.match(J.noteMessage([{ section: 'SUGGESTION', title: 'Tidy Downloads', text: '40 old installers.', comment: 12 }], 'Ben'), /- \(comment 12\) \[SUGGESTION\] Tidy Downloads/);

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

// starting the core: from core.json, only real python + .py files, at most once a minute unless asked
const coreFile = path.join(TMP, 'core.json'); const py = path.join(TMP, 'pythonw.exe'); const script = path.join(TMP, 'jarvis.py');
fs.writeFileSync(py, ''); fs.writeFileSync(script, '');
assert.equal(J.corePath({ LOCALAPPDATA: 'C:\\L' }, 'win32'), path.join('C:\\L', 'JarvisPilot', 'core.json'));
assert.equal(J.readCore(coreFile), null);
fs.writeFileSync(coreFile, JSON.stringify({ python: path.join(TMP, 'evil.exe'), script }));
assert.equal(J.readCore(coreFile), null);
fs.writeFileSync(coreFile, JSON.stringify({ python: py, script, cwd: TMP }));
assert.deepEqual(J.readCore(coreFile), { python: py, script, cwd: TMP });
const spawned = []; let t = NOW; const changes = [];
const fake = () => ({ on() {}, unref() {} });
const link2 = J.createJarvisLink({ mcp, getConfig: () => config, saveConfig: () => {}, deliver: async () => true, fetchImpl, file, core: coreFile,
  spawnImpl: (cmd, args, opts) => { spawned.push([cmd, args, opts.windowsHide, opts.detached]); return fake(); }, onChange: (l) => changes.push(l), now: () => t });
assert.equal(await link2.poll(), J.IDLE_MS);                                     // no link file: start the core
assert.deepEqual(spawned, [[py, [script, '--startup'], true, true]]);
assert.equal(link2.status().starting, true); assert.equal(link2.status().core, true);
await link2.poll(); assert.equal(spawned.length, 1);                              // not again within a minute
t += J.START_EVERY_MS + 1; await link2.poll(); assert.equal(spawned.length, 2);
assert.equal(await link2.menu('start'), true); assert.equal(spawned.length, 3);   // asked: right away
config.jarvisAutoStart = false; t += J.START_EVERY_MS + 1; await link2.poll(); assert.equal(spawned.length, 3); delete config.jarvisAutoStart;
// linked: status, window commands, quit
write({ url: 'http://127.0.0.1:47821/mcp', token: 'tok3', version: '0.14.0' });
const posts = []; changes.length = 0;
const fetch2 = async (url, opts) => {
  if (opts?.method === 'POST') { posts.push([url, JSON.parse(opts.body), opts.headers.Authorization]); return { ok: true }; }
  return { ok: true, json: async () => ({ notes: [], last: 0 }) };
};
const link3 = J.createJarvisLink({ mcp, getConfig: () => config, saveConfig: () => {}, deliver: async () => true, fetchImpl: fetch2, file, core: coreFile,
  spawnImpl: () => fake(), onChange: (l) => changes.push(l), now: () => t });
await link3.poll(); assert.deepEqual(link3.status(), { linked: true, quiet: false, version: '0.14.0', core: true, starting: false });
assert.equal(await link3.menu('timeline'), true); assert.equal(await link3.menu('rm -rf'), false);
assert.equal(await link3.command('quit'), true);
assert.deepEqual(posts, [['http://127.0.0.1:47821/mcp/open', { window: 'timeline' }, 'Bearer tok3'], ['http://127.0.0.1:47821/mcp/quit', {}, 'Bearer tok3']]);
assert.deepEqual(changes, [true]);
fs.rmSync(file); await link3.poll(); assert.deepEqual(changes, [true, false]);    // core gone: unlinked
// Quit: the core is told to quit and the link stops watching, so it can't start the core again on the way out
write({ url: 'http://127.0.0.1:47821/mcp', token: 'tok4', version: '0.14.1' });
const posts4 = [], spawned4 = [], timers = [];
const link4 = J.createJarvisLink({ mcp, getConfig: () => config, saveConfig: () => {}, deliver: async () => true, file, core: coreFile,
  fetchImpl: async (url, opts) => { if (opts?.method === 'POST') { posts4.push(url); return { ok: true }; } return { ok: true, json: async () => ({ notes: [], last: 0 }) }; },
  spawnImpl: () => { spawned4.push(1); return fake(); }, now: () => t, setTimer: (f) => { timers.push(f); return timers.length; }, clearTimer: () => {} });
link4.start(); await timers.shift()(); assert.equal(link4.linked(), true);
assert.equal(await link4.quit(), true); assert.deepEqual(posts4, ['http://127.0.0.1:47821/mcp/quit']);
fs.rmSync(file); t += J.START_EVERY_MS + 1;
while (timers.length) await timers.shift()();                                     // a tick already queued does nothing
assert.equal(spawned4.length, 0);
// busy: the core says Ben is in a do-not-disturb app → quiet() while linked, never when unlinked
write({ url: 'http://127.0.0.1:47821/mcp', token: 'tok5', version: '0.15.0' });
let busyNow = true; const timers5 = [];
const link5 = J.createJarvisLink({ mcp, getConfig: () => config, saveConfig: () => {}, deliver: async () => true, file, core: coreFile,
  fetchImpl: async () => ({ ok: true, json: async () => ({ notes: [], last: 0, quiet: busyNow }) }),
  spawnImpl: () => fake(), now: () => t, setTimer: (f) => { timers5.push(f); return timers5.length; }, clearTimer: () => {} });
assert.equal(link5.quiet(), false);
link5.start(); await timers5.shift()(); assert.equal(link5.quiet(), true); assert.equal(link5.status().quiet, true);
busyNow = false; await timers5.shift()(); assert.equal(link5.quiet(), false);
busyNow = true; await timers5.shift()(); fs.rmSync(file); await timers5.shift()(); assert.equal(link5.quiet(), false, 'unlinked: not busy');
link5.stop();
assert.equal(J.selfGated('jarvis', 'close_app'), true); assert.equal(J.selfGated('jarvis', 'get_now'), false);
assert.equal(J.selfGated('notes', 'close_app'), false);
// One program: the app ships the core (<app>/jarvis-core/jarvis-core.exe) and starts that one
{
  const appDir = path.join(TMP, 'app'); fs.mkdirSync(path.join(appDir, 'jarvis-core'), { recursive: true }); fs.mkdirSync(path.join(appDir, 'sidecar'));
  const exe = path.join(appDir, 'jarvis-core', 'jarvis-core.exe'); fs.writeFileSync(exe, 'x');
  const base = new URL('file://' + path.join(appDir, 'sidecar', 'sidekick.mjs').replace(/\\/g, '/'));
  assert.equal(J.bundledCorePath(base, 'win32'), exe);
  assert.equal(J.bundledCorePath(base, 'darwin'), null);
  // core.json from the packaged core
  const cf = path.join(TMP, 'core2.json');
  fs.writeFileSync(cf, JSON.stringify({ exe, cwd: path.dirname(exe), version: '0.16.0', bundled: true }));
  assert.deepEqual(J.readCore(cf), { exe, cwd: path.dirname(exe), bundled: true });
  fs.writeFileSync(cf, JSON.stringify({ exe: path.join(TMP, 'evil.exe'), bundled: true })); assert.equal(J.readCore(cf), null);
  // what to run: the shipped core first, then core.json
  const src = { python: py, script, cwd: TMP };
  assert.deepEqual(J.coreLaunch(exe, src), { cmd: exe, args: ['--startup'], cwd: path.win32.dirname(exe), bundled: true });
  assert.deepEqual(J.coreLaunch(null, src), { cmd: py, args: [script, '--startup'], cwd: TMP, bundled: false });
  assert.deepEqual(J.coreLaunch(path.join(TMP, 'missing.exe'), src).bundled, false);
  assert.equal(J.coreLaunch(null, null), null);
  // the old separate core is the one running when core.json says python+script (or another exe)
  assert.equal(J.isOldCore(exe, src), true);
  assert.equal(J.isOldCore(exe, { exe, cwd: '', bundled: true }), false);
  assert.equal(J.isOldCore(exe, { exe: exe.toUpperCase(), cwd: '', bundled: true }), false, 'case-insensitive on Windows');
  assert.equal(J.isOldCore(null, src), false, 'no shipped core: nothing to migrate');
  assert.equal(J.isOldCore(exe, null), false);

  // migration: linked to the old core -> it's asked to quit once, then the shipped core is started right away
  write({ url: 'http://127.0.0.1:47821/mcp', token: 'old', version: '0.15.1' });
  const posts = [], spawnedM = []; let tm = NOW;
  const linkM = J.createJarvisLink({ mcp, getConfig: () => config, saveConfig: () => {}, deliver: async () => true, file, core: coreFile, bundled: exe,
    fetchImpl: async (url, opts) => { if (opts?.method === 'POST') { posts.push(url); fs.rmSync(file, { force: true }); return { ok: true }; } return { ok: true, json: async () => ({ notes: [], last: 0 }) }; },
    spawnImpl: (cmd, args) => { spawnedM.push([cmd, args]); return fake(); }, now: () => tm });
  fs.writeFileSync(coreFile, JSON.stringify({ python: py, script, cwd: TMP }));     // the old core wrote this
  assert.equal(await linkM.poll(), 3000);
  assert.deepEqual(posts, ['http://127.0.0.1:47821/mcp/quit']);
  await linkM.poll();                                                                  // it's gone: start the shipped one
  assert.deepEqual(spawnedM, [[exe, ['--startup']]]);
  // the shipped core is up and wrote its core.json: no more migrating
  write({ url: 'http://127.0.0.1:47822/mcp', token: 'new', version: '0.16.0' });
  fs.writeFileSync(coreFile, JSON.stringify({ exe, cwd: path.dirname(exe), version: '0.16.0', bundled: true }));
  assert.equal(await linkM.poll(), J.POLL_MS); assert.equal(posts.length, 1);
  assert.equal(linkM.status().core, true);
  // once per run: if something odd brings the old one back, it isn't asked again (no loop)
  write({ url: 'http://127.0.0.1:47821/mcp', token: 'old', version: '0.15.1' });
  fs.writeFileSync(coreFile, JSON.stringify({ python: py, script, cwd: TMP }));
  await linkM.poll(); assert.equal(posts.length, 1);
  fs.writeFileSync(coreFile, JSON.stringify({ python: py, script, cwd: TMP }));
}
console.log('jarvis link ok');
