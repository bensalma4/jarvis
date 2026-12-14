// Chat on the phone: Claude with what JARVIS knows about Ben (from the last sync), and three tools that act only on the
// phone's own memory: remember a fact, note something for the laptop, set a reminder. claude(body) is the app's call
// (the key stays in the app), so this runs the same in tests.
import { addFact, addNote, addReminder, addChatSummary } from './state.mjs';

export const MODEL = 'claude-haiku-5-5';
export const MAX_ROUNDS = 4;
const TOOLS = [
  { name: 'remember', description: 'Remember a lasting fact about Ben (he said it, or asked to remember it).', input_schema: { type: 'object', properties: { text: { type: 'string' } }, required: ['text'] } },
  { name: 'note', description: 'Write down a note, idea or question for later; it goes to JARVIS on the laptop.', input_schema: { type: 'object', properties: { text: { type: 'string' } }, required: ['text'] } },
  { name: 'remind', description: 'Set a reminder on the phone, in_minutes from now (or none for an open to-do).', input_schema: { type: 'object', properties: { text: { type: 'string' }, in_minutes: { type: 'number' } }, required: ['text'] } },
];

export function systemPrompt(st, now = Date.now()) {
  const lines = (xs, f) => xs.slice(0, 60).map((x) => `- ${f(x)}`).join('\n') || '- (nothing yet)';
  const open = st.memory.commitments.filter((c) => c.status === 'open');
  const when = (t) => (t ? new Date(t).toLocaleString('en-GB', { weekday: 'short', hour: '2-digit', minute: '2-digit', day: 'numeric', month: 'short' }) : 'no time');
  return [
    'You are JARVIS, Ben\'s assistant, running on his phone while his laptop may be closed. Be brief and warm.',
    'Reply in the language Ben writes in (often Hebrew). You can only act on the phone: remember facts, write notes for the laptop, and set reminders. Say so honestly when something needs the laptop.',
    `Now: ${new Date(now).toString()}.`,
    st.lastSync ? `Last synced with the laptop: ${new Date(st.lastSync).toString()}. You know about the laptop only what was true then.` : 'Not synced with the laptop yet.',
    `What JARVIS learned about Ben:\n${lines(st.learned, (x) => x.text)}`,
    `Facts Ben told JARVIS:\n${lines(st.memory.facts, (x) => x.text)}`,
    `Open reminders and to-dos:\n${lines(open, (c) => `${c.text} (${when(c.due)})`)}`,
  ].join('\n\n');
}

function runTool(st, name, input, now) {
  if (name === 'remember') return addFact(st, input?.text, now) ? 'Saved.' : 'Nothing to save.';
  if (name === 'note') return addNote(st, input?.text, now) ? 'Noted for the laptop.' : 'Nothing to note.';
  if (name === 'remind') {
    const m = Number(input?.in_minutes);
    const c = addReminder(st, input?.text, Number.isFinite(m) && m > 0 ? now + m * 60e3 : null, now);
    return c ? `Reminder set${c.due ? ` for ${new Date(c.due).toTimeString().slice(0, 5)}` : ''}.` : 'Nothing to set.';
  }
  return 'Unknown tool.';
}

// Haiku thinks, and a thinking block is bound to the system prompt it was made with. The system prompt changes
// between turns (the time, the open reminders), so earlier turns go back without their thinking; an assistant
// message left with nothing keeps a placeholder so the turns still alternate.
const THINKING = new Set(['thinking', 'redacted_thinking']);
export function withoutThinking(messages) {
  return messages.map((m) => {
    if (m.role !== 'assistant' || !Array.isArray(m.content)) return m;
    const content = m.content.filter((b) => !THINKING.has(b?.type));
    return { ...m, content: content.length ? content : [{ type: 'text', text: '…' }] };
  });
}

/** One turn: messages so far → { text, messages }. */
export async function chat(st, messages, { claude, now = Date.now() }) {
  const msgs = withoutThinking(messages);
  const system = systemPrompt(st, now);        // one for the whole turn: its thinking blocks are bound to it
  let text = '';
  for (let round = 0; round < MAX_ROUNDS; round++) {
    const r = await claude({ model: MODEL, max_tokens: 1024, system, tools: TOOLS, messages: [...msgs] });
    const content = Array.isArray(r?.content) ? r.content : [];
    text = content.filter((b) => b.type === 'text').map((b) => b.text).join('\n').trim() || text;
    const uses = content.filter((b) => b.type === 'tool_use');
    msgs.push({ role: 'assistant', content });
    if (!uses.length || r.stop_reason !== 'tool_use') break;
    msgs.push({ role: 'user', content: uses.map((u) => ({ type: 'tool_result', tool_use_id: u.id, content: runTool(st, u.name, u.input, now) })) });
  }
  const asked = typeof messages.at(-1)?.content === 'string' ? messages.at(-1).content : '';
  if (asked) addChatSummary(st, `On the phone Ben asked: ${asked.slice(0, 300)}${text ? ` — JARVIS answered: ${text.slice(0, 300)}` : ''}`, now);
  return { text, messages: msgs };
}
