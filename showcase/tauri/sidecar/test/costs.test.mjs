// The Costs page's sums: prices per model, Haiku's long-prompt price, the periods, the subscription, and the voice.
import assert from 'node:assert/strict';
import { buildCosts, claudeCost, claudeModel, fishCost, modelName } from '../costs.mjs';

const near = (a, b, msg) => assert.ok(Math.abs(a - b) < 1e-9, `${msg}: ${a} vs ${b}`);

assert.equal(claudeModel('anthropic:claude-opus-5-5'), 'claude-opus-5-5');
assert.equal(claudeModel('claude-haiku-5-5-20261007'), 'claude-haiku-5-5');
assert.equal(modelName('anthropic:claude-sonnet-5-5'), 'Sonnet');
// Opus: $4 in, $20 out, $0.20 cache read, $5 cache write per million
near(claudeCost('claude-opus-5-5', { in: 1e6, out: 1e6, cacheRead: 1e6, cacheWrite: 1e6 }), 4 + 20 + 0.2 + 5, 'opus');
near(claudeCost('claude-haiku-5-5', { in: 2, cacheWrite: 50_000, out: 400 }), (2 * 0.1 + 50_000 * 0.125 + 400 * 0.5) / 1e6, 'haiku short');
near(claudeCost('claude-haiku-5-5', { in: 120_000, out: 1000 }), (120_000 * 0.5 + 1000 * 2.5) / 1e6, 'haiku long prompt: 5x');
near(claudeCost('claude-haiku-5-5', { in: 120_000, out: 1000 }, 2), (120_000 * 0.1 + 1000 * 0.5) / 1e6, 'two calls of 60k each: short');
assert.equal(claudeCost('gpt-9', { in: 1 }), null, 'an unknown price is unknown, not zero');
near(fishCost('drama-3', 1e6), 50, 'drama 3'); near(fishCost('s2.1-pro', 2e6), 30, 's2.1 pro'); assert.equal(fishCost('s2.1-pro-free', 5e6), 0);

const now = new Date(2026, 11, 20, 18, 0).getTime(), D = 864e5;
const app = [
  { t: now - 3600e3, model: 'claude-opus-5-5', in: 2, cacheWrite: 50_000, out: 400, calls: 1 },          // today
  { t: now - 3 * D, model: 'claude-haiku-5-5', in: 2, cacheRead: 50_000, out: 300, calls: 1 },          // this week
  { t: now - 15 * D, model: 'claude-opus-5-5', in: 2, cacheWrite: 50_000, out: 400, calls: 1 },          // this month only
  { t: now - 40 * D, model: 'claude-opus-5-5', in: 1e6, out: 1e6, calls: 1 },                            // before: none
];
const opusReq = claudeCost('claude-opus-5-5', app[0]);
const c = buildCosts({ app, core: [{ day: '2026-12-19', model: 'claude-sonnet-5-5', in: 8000, out: 600 }],
  phone: { '2026-12-20': { 'claude-haiku-5-5': { in: 3000, out: 200, calls: 2 } } },
  voice: [{ t: now - 60e3, provider: 'fish', model: 'drama-3', bytes: 2000 }, { t: now - 30e3, provider: 'fish', model: 's2.1-pro-free', bytes: 9000 }], now });
const opus = c.lines.find((l) => l.id === 'app:claude-opus-5-5');
near(opus.today, opusReq, 'opus today'); near(opus.week, opusReq, 'opus week'); near(opus.month, 2 * opusReq, 'opus month (not the one 40 days ago)');
assert.equal(opus.label, 'JARVIS on the laptop · Opus');
assert.ok(c.lines.some((l) => l.label === 'Learning and suggestions · Sonnet' && l.week > 0));
assert.ok(c.lines.some((l) => l.label === 'Chat on the phone · Haiku' && l.today > 0));
assert.equal(c.lines.find((l) => l.id === 'voice:s2.1-pro-free').month, 0, 'the free voice costs nothing');
near(c.lines.find((l) => l.id === 'voice:drama-3').today, 0.1, 'drama 3: 2000 bytes');
assert.equal(c.lines[0].id, 'app:claude-opus-5-5', 'most expensive first');
assert.equal(c.top.label, 'JARVIS on the laptop · Opus'); assert.ok(c.top.share > 0.5 && c.top.share <= 1);
near(c.totals.month, c.lines.reduce((s, l) => s + l.month, 0), 'total');

// Signed in with Claude (the subscription): the laptop's chat is included, shown but not added up
const s = buildCosts({ app, subscription: true, voice: [{ t: now, provider: 'fish', model: 'drama-3', bytes: 1000 }], now });
assert.ok(s.lines.find((l) => l.id === 'app:claude-opus-5-5').included);
near(s.totals.month, 0.05, 'only the voice counts');
assert.equal(s.top.label, 'Voice · Fish drama-3');
assert.equal(buildCosts({ now }).top, null, 'nothing used: nothing on top');
console.log('costs ok');
