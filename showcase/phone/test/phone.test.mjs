// The phone's page logic (www/state.mjs, sync.mjs, chat.mjs), and a full round with the laptop's real merge.
// Run: node test/phone.test.mjs
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { merge, cleanRemote } from '../../tauri/sidecar/syncmerge.mjs';
const St = await import('../www/state.mjs');
const Sy = await import('../www/sync.mjs');
const Ch = await import('../www/chat.mjs');

// the page's merge is the laptop's, byte for byte
assert.equal(fs.readFileSync(new URL('../www/syncmerge.mjs', import.meta.url), 'utf8'),
  fs.readFileSync(new URL('../../tauri/sidecar/syncmerge.mjs', import.meta.url), 'utf8'), 'www/syncmerge.mjs is a copy of sidecar/syncmerge.mjs');

// ---- state ----
const mem = new Map(); const storage = { getItem: (k) => mem.get(k) ?? null, setItem: (k, v) => mem.set(k, String(v)) };
const NOW = 1_800_000_000_000;
let st = St.load(storage);
assert.match(st.device, /^[0-9a-f]{12}$/); assert.equal(St.load(storage).device, st.device, 'the same id every time');
const n1 = St.addNote(st, '  Call the broker about margin ', NOW);
assert.deepEqual(n1, { id: `${st.device}:1`, kind: 'note', start: new Date(NOW).toISOString(), text: 'Call the broker about margin' });
St.addNote(st, '', NOW); assert.equal(st.events.length, 1, 'an empty note is nothing');
const f = St.addFact(st, 'Parks at the north lot', NOW);
assert.match(f.id, /^f[0-9a-f]{12}$/);
const c = St.addReminder(st, 'Pay the electricity bill', NOW + 3600e3, NOW);
assert.equal(c.kind, 'reminder'); assert.equal(c.status, 'open'); assert.equal(c.due, NOW + 3600e3);
St.save(storage, st); st = St.load(storage);
assert.equal(st.memory.facts[0].text, 'Parks at the north lot'); assert.equal(st.events.length, 1);

// ---- a sync from the laptop, with the laptop's real merge on its side ----
const laptopLocal = { commitments: [{ id: 'c0a1', text: 'Send the invoice', status: 'open', createdAt: NOW - 9000, due: null, kind: 'commitment' }],
  facts: [{ id: 'f0a1', text: 'Trades MGC in the London session', createdAt: NOW - 9000 }] };
const L = merge({ local: laptopLocal, device: 'a1b2c3d4e5f6', name: 'Laptop', now: NOW });
const reply = Sy.answerSync(st, { mem: L.out, learned: [{ kind: 'habit', text: 'Coffee at 9' }], ack: 0 }, NOW + 1000);
assert.deepEqual(st.memory.facts.map((x) => x.id).sort(), ['f0a1', f.id].sort(), 'the laptop\'s fact is on the phone');
assert.deepEqual(st.memory.commitments.map((x) => x.id).sort(), ['c0a1', c.id].sort());
assert.deepEqual(st.learned, [{ kind: 'habit', text: 'Coffee at 9' }]);
assert.deepEqual(reply.phone, { device: st.device, name: st.name });
assert.deepEqual(reply.events.map((e) => e.id), [`${st.device}:1`]);
// the laptop merges the phone's answer: it now has the phone's fact and reminder
const back = merge({ local: laptopLocal, state: L.state, remotes: [cleanRemote(reply.mem, NOW + 2000)], device: 'a1b2c3d4e5f6', now: NOW + 2000 });
assert.deepEqual(back.facts.map((x) => x.id).sort(), ['f0a1', f.id].sort());
assert.deepEqual(back.commitments.map((x) => x.id).sort(), ['c0a1', c.id].sort());
// next sync acks the note: the phone lets it go
const r2 = Sy.answerSync(st, { mem: back.out, learned: [], ack: 1 }, NOW + 3000);
assert.deepEqual(r2.events, []); assert.equal(st.events.length, 0);
assert.deepEqual(st.learned, [{ kind: 'habit', text: 'Coffee at 9' }], 'an empty list from an older laptop keeps what the phone knows');
// a deletion on the laptop arrives
const gone = merge({ local: { commitments: back.commitments, facts: back.facts.filter((x) => x.id !== 'f0a1') }, state: back.state, device: 'a1b2c3d4e5f6', now: NOW + 4000 });
Sy.answerSync(st, { mem: gone.out, learned: [], ack: 1 }, NOW + 5000);
assert.deepEqual(st.memory.facts.map((x) => x.id), [f.id]);
// junk from the laptop changes nothing
const before = JSON.stringify(st.memory);
Sy.answerSync(st, { mem: { version: 9, nonsense: true }, ack: 'x' }, NOW + 6000);
assert.equal(JSON.stringify(st.memory), before);

// ---- chat ----
const sys = Ch.systemPrompt(st, NOW);
assert.match(sys, /Coffee at 9/); assert.match(sys, /Parks at the north lot/); assert.match(sys, /Pay the electricity bill/);
assert.match(sys, /laptop/i);
const calls = [];
const fakeClaude = async (body) => {
  calls.push(body);
  if (calls.length === 1) return { content: [{ type: 'text', text: 'Noted.' }, { type: 'tool_use', id: 't1', name: 'remember', input: { text: 'Likes espresso' } },
    { type: 'tool_use', id: 't2', name: 'remind', input: { text: 'Call mom', in_minutes: 30 } },
    { type: 'tool_use', id: 't3', name: 'note', input: { text: 'Idea: ICT checklist' } }], stop_reason: 'tool_use' };
  return { content: [{ type: 'text', text: 'Done: saved it, and I\'ll remind you at 10:30.' }], stop_reason: 'end_turn' };
};
const out = await Ch.chat(st, [{ role: 'user', content: 'remember I like espresso, remind me to call mom in 30 min, and note an ICT checklist idea' }], { claude: fakeClaude, now: NOW });
assert.equal(out.text, 'Done: saved it, and I\'ll remind you at 10:30.');
assert.ok(st.memory.facts.some((x) => x.text === 'Likes espresso'));
assert.ok(st.memory.commitments.some((x) => x.text === 'Call mom' && x.due === NOW + 30 * 60e3 && x.kind === 'reminder'));
assert.ok(st.events.some((e) => e.kind === 'note' && e.text === 'Idea: ICT checklist'));
assert.equal(calls[0].model, 'claude-haiku-5-5'); assert.deepEqual(calls[0].tools.map((t) => t.name).sort(), ['note', 'remember', 'remind']);
assert.equal(calls[1].messages.at(-1).content.length, 3, 'one result per tool');
assert.ok(st.events.some((e) => e.kind === 'chat'), 'a short summary of the chat goes to the laptop');
assert.deepEqual(out.ops.map((o) => o.op), ['addFact', 'addReminder', 'addNote', 'addChatSummary'], 'the same changes, to apply to the real memory');
assert.deepEqual(out.ops[1].args, { text: 'Call mom', due: NOW + 30 * 60e3, now: NOW });
// a tool loop never runs away
let n = 0;
const loop = async () => { n++; return { content: [{ type: 'tool_use', id: `x${n}`, name: 'note', input: { text: `n${n}` } }], stop_reason: 'tool_use' }; };
await Ch.chat(st, [{ role: 'user', content: 'x' }], { claude: loop, now: NOW });
assert.ok(n <= Ch.MAX_ROUNDS);
console.log('phone page tests: passed');

// ---- reminders as notifications (www/remind.mjs) ----
{
  const R = await import('../www/remind.mjs');
  const T0 = 1_800_000_000_000, H = 3600e3;
  assert.equal(R.notifyId('c1a2b3'), R.notifyId('c1a2b3'), 'stable');
  assert.ok(R.notifyId('c1a2b3') > 0 && R.notifyId('c1a2b3') <= 0x7fffffff, 'positive 31-bit for Android');
  assert.notEqual(R.notifyId('c1a2b3'), R.notifyId('c1a2b4'));
  const cs = [
    { id: 'a', text: 'Pay the bill', status: 'open', due: T0 + H },
    { id: 'b', text: 'No time', status: 'open', due: null },
    { id: 'c', text: 'Already past', status: 'open', due: T0 - H },
    { id: 'd', text: 'Done', status: 'done', due: T0 + 2 * H },
    { id: 'e', text: 'Far away', status: 'open', due: T0 + R.AHEAD_MS + H },
  ];
  let p = R.plan(cs, {}, T0);
  assert.deepEqual(p.add.map((x) => x.cid), ['a'], 'only open reminders with a time in the window');
  assert.deepEqual(p.add[0], { nid: R.notifyId('a'), cid: 'a', title: 'JARVIS', body: 'Pay the bill', at: T0 + H });
  assert.deepEqual(p.cancel, []);
  const s1 = p.next;
  p = R.plan(cs, s1, T0 + 60e3); assert.deepEqual([p.add, p.cancel], [[], []], 'nothing twice');
  cs[0].status = 'done'; p = R.plan(cs, s1, T0 + 60e3);
  assert.deepEqual(p.cancel, [R.notifyId('a')], 'done: its notification goes'); assert.deepEqual(p.next, {});
  cs[0].status = 'open'; cs[0].due = T0 + 3 * H; p = R.plan(cs, s1, T0 + 60e3);
  assert.deepEqual(p.cancel, [R.notifyId('a')]); assert.equal(p.add[0].at, T0 + 3 * H, 'moved: cancelled and set again');
  p = R.plan([], s1, T0 + 2 * H); assert.deepEqual([p.cancel, p.next], [[], {}], 'already fired: nothing to cancel, forgotten');
  // a reminder set by voice on the phone reaches the plan through the state
  const st2 = St.load({ getItem: () => null, setItem: () => {} });
  St.addReminder(st2, 'Call mom', T0 + 30 * 60e3, T0);
  assert.deepEqual(st2.scheduled, {}, 'a new phone has nothing scheduled');
  assert.equal(R.plan(st2.memory.commitments, st2.scheduled, T0).add[0].body, 'Call mom');
}
console.log('reminders ok');

// ---- thinking blocks (Ben, Dec 14: "Invalid signature in thinking block ... The system prompt differs") ----
// Haiku thinks; its thinking blocks are bound to the system prompt they were made with. Within a turn the system
// must stay the same (the remind tool changes the open-reminders list), and earlier turns go back without them.
{
  const st3 = St.load({ getItem: () => null, setItem: () => {} });
  const systems = [], sent = [];
  const thinker = async (body) => {
    systems.push(body.system); sent.push(body.messages);
    if (systems.length === 1) return { stop_reason: 'tool_use', content: [{ type: 'thinking', thinking: 'set it', signature: 'sig1' },
      { type: 'tool_use', id: 'tu1', name: 'remind', input: { text: 'Drink water', in_minutes: 30 } }] };
    return { stop_reason: 'end_turn', content: [{ type: 'thinking', thinking: 'done', signature: 'sig2' }, { type: 'text', text: 'Set for 30 min.' }] };
  };
  const t1 = await Ch.chat(st3, [{ role: 'user', content: 'remind me in half an hour to drink water' }], { claude: thinker, now: NOW });
  assert.equal(systems.length, 2); assert.equal(systems[0], systems[1], 'one system prompt for the whole turn');
  assert.equal(sent[1][1].content[0].type, 'thinking', 'within the turn its thinking goes back as it was');
  await Ch.chat(st3, [...t1.messages, { role: 'user', content: 'thanks' }], { claude: thinker, now: NOW + 60e3 });
  const later = sent.at(-1);
  assert.ok(later.every((m) => !Array.isArray(m.content) || m.content.every((b) => b.type !== 'thinking' && b.type !== 'redacted_thinking')),
    'earlier turns go back without thinking blocks (their system prompt is gone)');
  assert.ok(later.some((m) => m.role === 'assistant' && m.content.some((b) => b.type === 'tool_use')), 'the rest of them stays');
}
console.log('thinking ok');

// ---- places (www/places.mjs) ----
{
  const P = await import('../www/places.mjs');
  const st4 = St.load({ getItem: () => null, setItem: () => {} });
  const T0 = 1_800_000_000_000, M = 60e3;
  assert.ok(Math.abs(P.distance({ lat: 32.0, lon: 34.8 }, { lat: 32.001, lon: 34.8 }) - 111) < 2, '~111 m per 0.001° of latitude');
  const e1 = P.addStay(st4, { start: T0, end: T0 + 40 * M, lat: 32.0853, lon: 34.7818 });
  assert.deepEqual([e1.kind, e1.place, e1.end], ['stay', 'Place 1', new Date(T0 + 40 * M).toISOString()]);
  assert.equal(e1.lat, undefined, 'no coordinates in what goes to the laptop'); assert.ok(!JSON.stringify(e1).includes('32.08'));
  P.renamePlace(st4, 'p1', ' Home ');
  const e2 = P.addStay(st4, { start: T0 + 300 * M, end: T0 + 360 * M, lat: 32.0857, lon: 34.7822 });   // ~55 m away
  assert.equal(e2.place, 'Home', 'the same place within 150 m, by its name');
  const e3 = P.addStay(st4, { start: T0 + 400 * M, end: T0 + 460 * M, lat: 32.0700, lon: 34.7900 });
  assert.equal(e3.place, 'Place 2'); assert.equal(st4.places.length, 2); assert.equal(st4.places[0].visits, 2);
  assert.equal(P.addStay(st4, { start: T0, end: T0, lat: 1, lon: 1 }), null, 'no time, no stay');
  const st5 = St.load({ getItem: () => JSON.stringify(st4), setItem: () => {} });
  assert.equal(st5.places[0].name, 'Home', 'places are kept'); assert.equal(st5.stays.length, 3);
}
console.log('places ok');

// ---- Claude usage, for the laptop's Costs page ----
{
  const st6 = St.load({ getItem: () => null, setItem: () => {} });
  const T = new Date(2026, 11, 20, 18).getTime();
  St.addUsage(st6, 'claude-haiku-5-5', { input_tokens: 1200, output_tokens: 80, cache_read_input_tokens: 0, cache_creation_input_tokens: 3000 }, T);
  St.addUsage(st6, 'claude-haiku-5-5', { input_tokens: 300, output_tokens: 20 }, T + 60e3);
  assert.deepEqual(st6.usage['2026-12-20']['claude-haiku-5-5'], { in: 1500, out: 100, cacheRead: 0, cacheWrite: 3000, calls: 2 });
  for (let i = 1; i <= 70; i++) St.addUsage(st6, 'claude-haiku-5-5', { input_tokens: 1 }, T + i * 864e5);
  assert.equal(Object.keys(st6.usage).length, 62, 'two months kept');
  let calls = 0;
  const withUsage = async () => { calls++; return { model: 'claude-haiku-5-5', usage: { input_tokens: 900, output_tokens: 40 }, content: [{ type: 'text', text: 'Hi' }], stop_reason: 'end_turn' }; };
  const r = await Ch.chat(St.load({ getItem: () => null, setItem: () => {} }), [{ role: 'user', content: 'hi' }], { claude: withUsage, now: T });
  assert.deepEqual(r.ops.find((o) => o.op === 'addUsage').args, { model: 'claude-haiku-5-5', usage: { input_tokens: 900, output_tokens: 40 }, now: T });
}
console.log('usage ok');
