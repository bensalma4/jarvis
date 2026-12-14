// Node's side of tests/engine.rs: the same ops on the same state, printed as JSON.
const St = await import('../../www/state.mjs');
const { answerSync } = await import('../../www/sync.mjs');
const { plan } = await import('../../www/remind.mjs');
const [base, body, nowS] = process.argv.slice(2); const now = Number(nowS);
const st = St.load({ getItem: () => base, setItem: () => {} });
St.addNote(st, 'Call the broker', now);
const reply = answerSync(st, JSON.parse(body), now + 1000);
const state = JSON.parse(JSON.stringify(st));
const p = plan(st.memory.commitments, st.scheduled, now + 2000);
process.stdout.write(JSON.stringify({ state, reply, plan: p }));
