// Pairing and the sealed messages between the laptop and the phone (phonelink.mjs). Run: npm test
import assert from 'node:assert/strict';
const L = await import('../phonelink.mjs');

const p = L.makePairing({ device: 'a1b2c3', name: 'Ben-Laptop' });
assert.equal(p.v, 1); assert.equal(p.laptop, 'a1b2c3'); assert.equal(Buffer.from(p.key, 'base64').length, 32);
assert.notEqual(L.makePairing({ device: 'a1b2c3' }).key, p.key, 'a fresh key every pairing');
const text = L.pairingText(p);
assert.match(text, /^jarvis-pair:[A-Za-z0-9_-]+$/);
assert.deepEqual(L.readPairing(text), p);
assert.equal(L.readPairing('jarvis-pair:!!'), null); assert.equal(L.readPairing('https://evil'), null);
assert.equal(L.readPairing(`jarvis-pair:${Buffer.from(JSON.stringify({ ...p, key: 'short' })).toString('base64url')}`), null);

const key = Buffer.from(p.key, 'base64'), NOW = 1_800_000_000_000, seen = new Set();
const req = L.request({ key, laptop: 'a1b2c3', body: { hi: 1 }, now: NOW, nonce: 'n1' });
assert.deepEqual(L.openRequest({ key, laptop: 'a1b2c3', msg: req, now: NOW + 1000, seen }), { hi: 1 });
assert.throws(() => L.openRequest({ key, laptop: 'a1b2c3', msg: req, now: NOW + 2000, seen }), /replay/, 'a nonce only once');
const old = L.request({ key, laptop: 'a1b2c3', body: {}, now: NOW - L.SKEW_MS - 1, nonce: 'n2' });
assert.throws(() => L.openRequest({ key, laptop: 'a1b2c3', msg: old, now: NOW, seen }), /time/);
const other = Buffer.alloc(32, 7);
assert.throws(() => L.openRequest({ key: other, laptop: 'a1b2c3', msg: L.request({ key, laptop: 'a1b2c3', body: {}, now: NOW, nonce: 'n3' }), now: NOW, seen }));
assert.throws(() => L.openRequest({ key, laptop: 'zzzz', msg: L.request({ key, laptop: 'a1b2c3', body: {}, now: NOW, nonce: 'n4' }), now: NOW, seen }), 'bound to the laptop id');

const rep = L.reply({ key, phone: 'f0f0', nonce: 'n5', body: { events: [] }, now: NOW });
assert.deepEqual(L.openReply({ key, phone: 'f0f0', nonce: 'n5', msg: rep, now: NOW }), { events: [] });
assert.throws(() => L.openReply({ key, phone: 'f0f0', nonce: 'other', msg: rep, now: NOW }), /answer/, 'an answer to this request only');
console.log('phonelink pairing tests: passed');
