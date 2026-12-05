// act_in_app (tools.mjs): an element number after the plan's first click came from the read before it, but the page may
// have changed, so it can point at something else (Ben's log: no. 95 was a form field, then the browser's New tab
// button, and the typing landed there). Such a step goes by the words the model saw instead, or is refused. Run: npm test
import assert from 'node:assert/strict';
const { lateIdSteps } = await import('../tools.mjs');

const seen = [{ role: 'button', label: 'Application type' }, { role: 'text field', label: 'Name' }, { role: 'button', label: '' },
  { role: 'menu item', label: 'Web application' }];
const steps = [{ do: 'click', id: 1 }, { do: 'click', id: 4 }, { do: 'fill', id: 2, text: 'Tradevilia' }, { do: 'hover', id: 4 }];
// up to and with the first click: untouched (those ids are checked against a fresh read already)
const out = lateIdSteps(steps, 1, seen);
assert.deepEqual(out[0], { do: 'click', id: 1 });
assert.deepEqual(out[1], { do: 'click_text', text: 'Web application' }, 'by the words it saw, never by position');
assert.deepEqual(out[2], { do: 'fill', field: 'Name', text: 'Tradevilia' });
assert.deepEqual(out[3], { do: 'hover', text: 'Web application' });
// nothing to go by: refused before anything runs, with what to do instead
assert.throws(() => lateIdSteps([{ do: 'click', id: 1 }, { do: 'click', id: 3 }], 1, seen), /Step 2 uses id 3 after step 1 clicked.*new call/);
assert.throws(() => lateIdSteps([{ do: 'click', id: 1 }, { do: 'click', id: 9 }], 1, seen), /Step 2 uses id 9/);
assert.throws(() => lateIdSteps([{ do: 'click', id: 1 }, { do: 'click', id: 2 }], 1, null), /Step 2 uses id 2/, 'no read of this window');
assert.throws(() => lateIdSteps([{ do: 'click', id: 1 }, { do: 'scroll', id: 2, direction: 'down' }], 1, seen), /new call/);
// steps without ids, and plans without a click, pass as they are
assert.deepEqual(lateIdSteps([{ do: 'key', key: 'return' }, { do: 'type', text: 'x' }], 2, seen), [{ do: 'key', key: 'return' }, { do: 'type', text: 'x' }]);
console.log('late ids ok');
