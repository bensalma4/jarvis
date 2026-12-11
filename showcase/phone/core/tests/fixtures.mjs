// Writes tests/fixtures.json with boxes, a pairing text and requests made by the laptop's own code
// (sidecar/sync.mjs, sidecar/phonelink.mjs), so the Rust side is checked against exactly what the laptop sends.
// Run: node tests/fixtures.mjs
import fs from 'node:fs';
import { seal } from '../../../tauri/sidecar/sync.mjs';
import { pairingText, request, reply } from '../../../tauri/sidecar/phonelink.mjs';

const key = Buffer.alloc(32); for (let i = 0; i < 32; i++) key[i] = i * 7 + 1;
const NOW = 1_800_000_000_000;
const p = { v: 1, laptop: 'a1b2c3d4e5f6', name: 'Ben-Laptop', key: key.toString('base64') };
const out = {
  key: key.toString('base64'), now: NOW, laptop: p.laptop,
  pairing: pairingText(p),
  boxes: [
    { aad: 'laptop:a1b2c3d4e5f6', value: { hello: true }, box: seal(key, { hello: true }, 'laptop:a1b2c3d4e5f6') },
    { aad: 'x', value: { text: 'שלום עולם ✓', n: [1, 2.5, null], deep: { a: '' } }, box: seal(key, { text: 'שלום עולם ✓', n: [1, 2.5, null], deep: { a: '' } }, 'x') },
  ],
  request: request({ key, laptop: p.laptop, body: { hello: true }, now: NOW, nonce: 'feedfacecafe0001' }),
  requestNonce: 'feedfacecafe0001',
  reply: reply({ key, phone: '0a0b0c0d0e0f', nonce: 'n1', body: { ok: 1 }, now: NOW }),
};
fs.writeFileSync(new URL('./fixtures.json', import.meta.url), JSON.stringify(out, null, 1));
console.log('fixtures written');
