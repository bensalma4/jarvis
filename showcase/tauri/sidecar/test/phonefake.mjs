// A phone for tests: the phone side of phonelink.mjs on a local port (the Android app does the same).
import http from 'node:http';
import { openRequest, reply, requestNonce } from '../phonelink.mjs';

export function startFakePhone({ pairing, phone = 'f00d', answer = () => ({}), now = () => Date.now() }) {
  const key = Buffer.from(pairing.key, 'base64'), seen = new Set(), got = [];
  const srv = http.createServer((req, res) => {
    let raw = '';
    req.on('data', (c) => { raw += c; });
    req.on('end', () => {
      try {
        const msg = JSON.parse(raw), body = openRequest({ key, laptop: pairing.laptop, msg, seen, now: now() });
        got.push(body);
        const nonce = requestNonce({ key, laptop: pairing.laptop, msg });
        res.end(JSON.stringify(reply({ key, phone, nonce, body: answer(body), now: now() })));
      } catch { res.destroy(); }      // a box that doesn't open: no answer at all
    });
  });
  return new Promise((ok) => srv.listen(0, '127.0.0.1', () => ok({ port: srv.address().port, got, close: () => srv.close() })));
}
