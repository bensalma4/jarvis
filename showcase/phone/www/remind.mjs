// Reminders as phone notifications: which notifications should be scheduled for the open reminders, and which
// scheduled ones must go (done, deleted, moved). Android keeps scheduled notifications itself (the notification
// plugin uses AlarmManager and restores them after a reboot), so they come when the app is closed too.
// plan() is pure; the page applies it through the notification plugin and keeps `next` as st.scheduled.

export const AHEAD_MS = 60 * 24 * 3600e3;    // schedule up to 60 days ahead; later ones when they come closer

// A stable notification id (positive 31-bit, as Android wants) for a reminder id: FNV-1a.
export function notifyId(cid) {
  let h = 0x811c9dc5;
  for (const ch of String(cid)) { h ^= ch.codePointAt(0); h = Math.imul(h, 0x01000193) >>> 0; }
  return (h & 0x7fffffff) || 1;
}

// commitments: the phone's memory. scheduled: { [reminder id]: { nid, due, text } } from the last plan.
// Returns { add: [{ nid, cid, title, body, at }], cancel: [nid], next }.
export function plan(commitments, scheduled = {}, now = Date.now()) {
  const want = new Map();
  for (const c of commitments ?? []) {
    if (c?.status !== 'open' || !Number.isFinite(c.due) || c.due <= now || c.due > now + AHEAD_MS) continue;
    want.set(c.id, { due: c.due, text: String(c.text ?? '').slice(0, 200) });
  }
  const add = [], cancel = [], next = {};
  for (const [cid, s] of Object.entries(scheduled ?? {})) {
    const w = want.get(cid);
    if (w && w.due === s.due && w.text === s.text) next[cid] = s;         // already scheduled as it should be
    else if (s.due > now) cancel.push(s.nid);                            // done, deleted, moved or reworded
  }
  for (const [cid, w] of want) {
    if (next[cid]) continue;
    const nid = notifyId(cid);
    add.push({ nid, cid, title: 'JARVIS', body: w.text, at: w.due });
    next[cid] = { nid, due: w.due, text: w.text };
  }
  return { add, cancel, next };
}
