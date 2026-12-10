// The pairing QR as an SVG data URL (phonelink.mjs pairingQr). Run: npm test
import assert from 'node:assert/strict';
const { makePairing, pairingText, pairingQr } = await import('../phonelink.mjs');
const p = makePairing({ device: 'a1b2c3', name: 'Laptop' });
const url = pairingQr(p);
assert.match(url, /^data:image\/svg\+xml;base64,/);
const svg = Buffer.from(url.split(',')[1], 'base64').toString('utf8');
assert.match(svg, /^<svg[\s\S]*<\/svg>$/); assert.ok(!svg.includes(p.key), 'the key is only in the QR pattern, not as text');
assert.ok(pairingText(p).length < 300, 'small enough for a quick scan');
console.log('phone qr tests: passed');
