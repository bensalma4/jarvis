// The panel only redraws when the sidecar sends it a new state, so every phone action must refresh it:
// without that, Pair made a QR nobody saw and Unpair said "unpaired" while the row still showed the phone.
import assert from 'node:assert/strict';
import fs from 'node:fs';
const src = fs.readFileSync(new URL('../sidekick.mjs', import.meta.url), 'utf8');
for (const id of ['phonepair', 'phonecancel', 'phoneunpair']) {
  const at = src.indexOf(`else if (id === '${id}')`);
  assert.ok(at > 0, `${id} branch`);
  const next = src.indexOf('\n  else if (', at + 10);
  const body = src.slice(at, next);
  assert.match(body, /\bmenu\(\)|\bpanel\(\)/, `${id} refreshes the panel`);
}
console.log('phonepanel ok');
