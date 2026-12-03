// Where JARVIS rests (showcase/roamies/rest.js): beside the work, not on it, at a size that fits there.
// Run: npm test
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

// Without a document only the pure part loads, which is all that's tested here.
const window = { Roamie: {} };
vm.runInNewContext(fs.readFileSync(new URL('../../../roamies/rest.js', import.meta.url), 'utf8'), { window, Math });
const { restSpot } = window.Roamie;

const S = { l: 0, t: 0, r: 1920, b: 1040 };            // a 1080p screen above the taskbar
const R = 60;                                           // the body's radius at its default size
const body = (r) => r * 1.4;

// Nothing in front (or no window reported yet): the right edge, default size, lower middle
let p = restSpot(S, null, R);
assert.equal(p.side, 'right'); assert.equal(p.form, 'default');
assert.ok(p.x > 1920 - 200 && p.x + body(R) <= 1920, `close to the right edge: ${p.x}`);
assert.ok(p.y > 1040 * 0.5 && p.y < 1040 * 0.8, `lower middle: ${p.y}`);

// A window on the left half: the free right side, default size, clear of the window
p = restSpot(S, [0, 0, 1100, 1040], R);
assert.equal(p.side, 'right'); assert.equal(p.form, 'default'); assert.ok(p.x - body(R) >= 1100, 'not on the window');

// A window on the right: the free left side
p = restSpot(S, [600, 0, 1320, 1040], R);
assert.equal(p.side, 'left'); assert.equal(p.form, 'default'); assert.ok(p.x + body(R) <= 600 && p.x - body(R) >= 0);

// Only a narrow strip: small, still beside the window
p = restSpot(S, [0, 0, 1780, 1040], R);
assert.equal(p.side, 'right'); assert.equal(p.form, 'small'); assert.ok(p.x - body(R / 2) >= 1780, 'small fits in the strip');

// A maximized window: no room anywhere -> small, in the bottom-right corner over the window's edge
p = restSpot(S, [0, 0, 1920, 1040], R);
assert.equal(p.side, 'over'); assert.equal(p.form, 'small');
assert.ok(p.x > 1920 - 120 && p.y > 1040 - 160, `tucked in the corner: ${p.x},${p.y}`);

// A window off to one side but partly off-screen is clipped to the screen
p = restSpot(S, [-300, 0, 900, 1040], R);
assert.equal(p.side, 'right'); assert.equal(p.form, 'default');

// Things to keep off (the agents' corner, a card): it moves up or down the strip instead of covering them
const card = [1700, 500, 220, 300];
p = restSpot(S, [0, 0, 1100, 1040], R, [card]);
const hits = (x, y, r, [cx, cy, w, h]) => x + r > cx && x - r < cx + w && y + r > cy && y - r < cy + h;
assert.ok(!hits(p.x, p.y, body(R), card), `clear of the card: ${p.x},${p.y}`);

// Safe areas (a menu bar, a taskbar on the side) are respected
p = restSpot({ l: 0, t: 0, r: 1860, b: 1080 }, null, R);
assert.ok(p.x + body(R) <= 1860);
console.log('rest tests: passed');
