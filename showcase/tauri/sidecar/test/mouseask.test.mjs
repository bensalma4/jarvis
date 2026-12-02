// Ben's rule: the real mouse and keyboard are only taken after asking. A plan runs without them first; the helper
// names the step that needed them, and the tool asks, then finishes from that step.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { needsMouseStep } from '../tools.mjs';

assert.equal(needsMouseStep('Step 3: needs the real mouse and keyboard, which are only taken after asking. Nothing after it ran.'), 2);
assert.equal(needsMouseStep('Step 1: needs the real mouse and keyboard, which are only taken after asking.'), 0);
assert.equal(needsMouseStep("Step 2: needs the real mouse, but the user was typing or using the mouse, so I didn't take over"), null, 'busy after a yes is a different case');
assert.equal(needsMouseStep('No matching window is open.'), null);
assert.equal(needsMouseStep(undefined), null);
// the Windows helper words it exactly so (keep the two in step)
const rs = fs.readFileSync(new URL('../../src-tauri/hands-win/src/act.rs', import.meta.url), 'utf8');
assert.ok(rs.includes('needs the real mouse and keyboard, which are only taken after asking. Nothing after it ran.'));
console.log('mouse ask tests: passed');
