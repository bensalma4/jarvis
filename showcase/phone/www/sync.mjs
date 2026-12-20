// The phone's answer to one sync from the laptop (the laptop side is sidecar/phonesync.mjs): merge the laptop's memory
// into the phone's with the laptop's own merge, keep what JARVIS learned, let go of the events the laptop has, and
// answer with the phone's memory and its newer events.
import { merge, cleanRemote, tooMuchGone } from './syncmerge.mjs';

export function answerSync(st, body, now = Date.now()) {
  const remote = cleanRemote(body?.mem, now);
  const local = { commitments: st.memory.commitments, facts: st.memory.facts };
  const r = merge({ local, state: st.mergeState, remotes: remote ? [remote] : [], device: st.device, name: st.name, now });
  if (!tooMuchGone(r)) {                                 // the same brake as the laptop: a sudden mass deletion waits
    st.memory = { commitments: r.commitments, facts: r.facts };
    st.mergeState = r.state;
  }
  if (Array.isArray(body?.learned) && body.learned.length) {
    st.learned = body.learned.filter((x) => x && typeof x.text === 'string').slice(0, 300).map((x) => ({ kind: String(x.kind ?? ''), text: x.text.slice(0, 500) }));
  }
  const ack = Number.isInteger(body?.ack) ? body.ack : 0;
  st.events = st.events.filter((e) => Number(String(e.id).split(':')[1]) > ack);
  st.lastSync = now;
  return { phone: { device: st.device, name: st.name }, mem: r.out, events: st.events.slice(0, 500), usage: st.usage };
}
