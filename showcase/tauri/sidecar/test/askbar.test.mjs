// The type-to-ask field (showcase/roamies/ask-bar.js): Hebrew or Arabic anywhere in it uses the right-to-left stack,
// so spaces aren't full monospace cells (they read as double spaces) when the first word is English. Run: npm test
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const window = { Roamie: {} };
vm.runInNewContext(fs.readFileSync(new URL('../../../roamies/ask-bar.js', import.meta.url), 'utf8'), { window, Math });
const { rtlScript } = window.Roamie;
assert.equal(rtlScript('שלום עולם'), true);
assert.equal(rtlScript('JARVIS תפתח את הדפדפן'), true, 'English first, Hebrew after');
assert.equal(rtlScript('مرحبا'), true);
assert.equal(rtlScript('open the browser'), false);
assert.equal(rtlScript(''), false); assert.equal(rtlScript(null), false);
console.log('ask bar ok');
