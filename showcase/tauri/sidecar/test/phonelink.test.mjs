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

// ---- finding the phone, and one exchange ----
const { startFakePhone } = await import('./phonefake.mjs');
assert.equal(L.gatewayFrom(`
IPv4 Route Table
Active Routes:
Network Destination        Netmask          Gateway       Interface  Metric
          0.0.0.0          0.0.0.0    192.168.236.92   192.168.236.17     35
`, 'win32'), '192.168.236.92');
assert.equal(L.gatewayFrom('default via 10.137.4.1 dev wlan0 proto dhcp metric 600\n', 'linux'), '10.137.4.1');
assert.equal(L.gatewayFrom('nothing here', 'win32'), null);
assert.equal(await L.findGateway({ platform: 'win32', run: async (cmd, args) => (assert.deepEqual([cmd, args], ['route', ['print', '-4', '0.0.0.0']]), '0.0.0.0 0.0.0.0 172.20.10.1 172.20.10.2 25') }), '172.20.10.1');
assert.equal(await L.findGateway({ platform: 'win32', run: async () => { throw new Error('no route'); } }), null);

const fp = await startFakePhone({ pairing: p, answer: (b) => ({ echo: b.hi }) });
const nonce = 'abc123';
const r1 = await L.exchange({ host: '127.0.0.1', port: fp.port, msg: L.request({ key, laptop: 'a1b2c3', body: { hi: 7 }, nonce }) });
assert.equal(r1.status, 'ok');
assert.deepEqual(L.openReply({ key, phone: 'f00d', nonce, msg: r1.msg }), { echo: 7 });
const r2 = await L.exchange({ host: '127.0.0.1', port: fp.port, msg: L.request({ key: other, laptop: 'a1b2c3', body: {} }) });
assert.equal(r2.status, 'error', 'a phone that can\'t open it says nothing');
fp.close();
const r3 = await L.exchange({ host: '127.0.0.1', port: fp.port, msg: {} });
assert.equal(r3.status, 'refused', 'the phone is there but the app isn\'t listening');
const timeout = async () => { throw Object.assign(new Error('The operation was aborted due to timeout'), { name: 'TimeoutError' }); };
assert.equal((await L.exchange({ host: '10.255.255.1', msg: {}, fetchImpl: timeout })).status, 'unreachable', 'no answer at all');
const hostDown = async () => { throw Object.assign(new TypeError('fetch failed'), { cause: { code: 'EHOSTUNREACH' } }); };
assert.equal((await L.exchange({ host: '10.255.255.1', msg: {}, fetchImpl: hostDown })).status, 'unreachable');
console.log('phonelink transport tests: passed');
