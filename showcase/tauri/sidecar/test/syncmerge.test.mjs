// The memory merge without Node APIs (syncmerge.mjs), so the phone's page runs the same merge as the laptop.
// Run: npm test
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { createHash, randomBytes } from 'node:crypto';
const M = await import('../syncmerge.mjs');
const S = await import('../sync.mjs');

const src = fs.readFileSync(new URL('../syncmerge.mjs', import.meta.url), 'utf8');
assert.ok(!/from\s+['"]node:/.test(src) && !/require\(/.test(src), 'no Node APIs: it runs in the phone\'s page');
for (let i = 0; i < 200; i++) {
  const s = i % 3 === 0 ? `שלום ${i} עולם ✓` : randomBytes(i % 97).toString('base64');
  assert.equal(M.sha256Hex(s), createHash('sha256').update(s).digest('hex'), `sha256 of ${JSON.stringify(s)}`);
}
assert.equal(M.sha256Hex(''), createHash('sha256').update('').digest('hex'));
assert.equal(M.sha256Hex('x'.repeat(1000)), createHash('sha256').update('x'.repeat(1000)).digest('hex'));
assert.match(M.newDevice(), /^[0-9a-f]{12}$/);
// the laptop's sync.mjs is the same code
for (const k of ['merge', 'cleanRemote', 'tooMuchGone', 'hashItem', 'newDevice', 'TOMB_DAYS', 'BRAKE_MIN']) assert.equal(S[k], M[k], k);
assert.equal(M.hashItem('f', { id: 'f1', text: 'Trades MGC', createdAt: 1, usedAt: 5 }), M.hashItem('f', { id: 'f1', text: 'Trades MGC', createdAt: 1, usedAt: 9 }));
console.log('syncmerge tests: passed');
