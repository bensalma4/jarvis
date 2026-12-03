// The sidecar starts: it gets as far as sending its tray menu. Regression (build 12): a setting read before the
// settings were loaded threw at startup, so the panel showed nothing and nothing could be changed.
// Run: npm test
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const home = fs.mkdtempSync(path.join(os.tmpdir(), 'sidecar-start-'));
const child = spawn(process.execPath, [fileURLToPath(new URL('../sidekick.mjs', import.meta.url))], {
  env: { ...process.env, HOME: home, USERPROFILE: home, APPDATA: home, LOCALAPPDATA: home },
  stdio: ['pipe', 'pipe', 'pipe'],
});
let out = '', err = '';
child.stdout.on('data', (d) => { out += d; });
child.stderr.on('data', (d) => { err += d; });
const started = await new Promise((resolve) => {
  const t = setTimeout(() => resolve(false), 20000);
  const check = () => { if (/"type":"menu"/.test(out)) { clearTimeout(t); resolve(true); } };
  child.stdout.on('data', check);
  child.on('exit', () => { clearTimeout(t); resolve(/"type":"menu"/.test(out)); });
});
child.kill();
fs.rmSync(home, { recursive: true, force: true });
assert.ok(!/ReferenceError|TypeError|SyntaxError/.test(err), `no error at startup:\n${err.slice(0, 800)}`);
assert.ok(started, `the sidecar sent its menu:\n${(err || out).slice(0, 800)}`);
console.log('startup ok');
