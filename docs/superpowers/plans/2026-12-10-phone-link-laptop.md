# Phone link, laptop side (step 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The laptop can pair with a phone by QR and, whenever it sits on that phone's hotspot, sync memory both ways and take in the phone's events (stays, notes, chat summaries) into the core's day timeline.

**Architecture:** A pure protocol module (`phonelink.mjs`: pairing, sealed request/reply, gateway lookup, one HTTP exchange) and an orchestrator (`phonesync.mjs`: one pass = find phone → exchange → merge with `sync.mjs` → apply → forward events to the core) with every side effect injected, so a fake phone tests it end to end. The sidekick wires it to config, secrets, the store and the panel. The core stores phone events in SQLite and adds them to `Context.timeline` as `away`, so the daily learning sees them.

**Tech Stack:** Node 22 ESM (sidecar), `node:crypto` AES-256-GCM via `sync.mjs` `seal`/`unseal`, `node:http` for tests, `qrcode-generator@2.0.4` (MIT, no deps) for the QR SVG; Python 3.12 + SQLite (core).

Spec: `docs/superpowers/specs/2026-12-05-jarvis-phone-design.md`.

## Global Constraints

- Code, UI text and comments in English (Ben's rule); chat with Ben in Hebrew.
- Transport: direct over the phone's hotspot only; the laptop only connects out (no listening port on the laptop).
- Encryption: AES-256-GCM, `seal`/`unseal` from `sidecar/sync.mjs`, random 32-byte key made at pairing; the key lives only in the OS secret store (`secrets`), never in config or logs.
- Phone port: `47833`. Protocol version: `1`.
- Merge: `sync.mjs` `merge` unchanged; deletions brake with `tooMuchGone` as for folder sync.
- Events are append-only, ids `"<device>:<seq>"`, applied once (`INSERT OR IGNORE`).
- Coordinates never go to Claude: the core keeps only place name and times of a stay; the phone sends `place` (a name) and a rounded centre that the core does not store.
- Everything acting for Ben still needs his yes (pairing is his click; nothing here acts on other apps).
- Core: run all `core/test_*.py` with every core change; keep `bundle.MODULES` in step with core modules.
- Sidecar: `npm test` must stay green; `test/startup.test.mjs` gates startup errors.
- Deferred to step 2 (the phone app needs it first): shared AI budget (`spend`), sending the Claude key at pairing.

---

### Task 1: Core takes phone events and serves learned memory

**Files:**
- Create: `core/phone.py`
- Create: `core/test_phone.py`
- Modify: `core/context.py` (`Context.timeline`)
- Modify: `core/mcp_server.py` (`McpServer.COMMANDS`, command reply, body limit)
- Modify: `core/jarvis.py` (`App.app_command`)
- Modify: `core/bundle.py` (`MODULES`)
- Modify: `core/test_mcp.py`, `core/version.py`

**Interfaces:**
- Produces: `phone.store(db_path, events) -> int` (rows added); `phone.day(db_path, start, end) -> list[dict]` (`{'kind','time','end','place','text'}`, local `HH:MM` times); link commands `phone_events` `{events:[...]}` → `{ok:true, result:{added:n}}` and `memory_items` `{}` → `{ok:true, result:{items:[{kind,text}]}}`.

- [ ] **Step 1: Write the failing test** — `core/test_phone.py`

```python
import os, tempfile, unittest, sqlite3
from datetime import datetime, timedelta, timezone
import phone

T0 = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)
iso = lambda dt: dt.isoformat()

class PhoneEvents(unittest.TestCase):
    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), 'j.db')

    def test_store_once_and_read_a_day(self):
        ev = [{'id': 'a1:1', 'kind': 'stay', 'start': iso(T0), 'end': iso(T0 + timedelta(hours=2)), 'place': 'Office',
               'lat': 32.08, 'lon': 34.78},
              {'id': 'a1:2', 'kind': 'note', 'start': iso(T0 + timedelta(hours=3)), 'text': 'Call the broker about margin'},
              {'id': 'a1:3', 'kind': 'chat', 'start': iso(T0 + timedelta(hours=4)), 'text': 'Asked about gold news'}]
        self.assertEqual(phone.store(self.db, ev), 3)
        self.assertEqual(phone.store(self.db, ev), 0, 'applied once')
        day = phone.day(self.db, T0 - timedelta(hours=1), T0 + timedelta(hours=23))
        self.assertEqual([e['kind'] for e in day], ['stay', 'note', 'chat'])
        self.assertEqual(day[0]['place'], 'Office'); self.assertIn('end', day[0])
        with sqlite3.connect(self.db) as db:
            cols = [r[1] for r in db.execute('PRAGMA table_info(phone_events)')]
        self.assertNotIn('lat', cols, 'coordinates are never kept')

    def test_bad_events_are_dropped(self):
        bad = [{'id': 'x', 'kind': 'stay', 'start': iso(T0)},                       # id not device:seq
               {'id': 'a1:9', 'kind': 'photo', 'start': iso(T0)},                   # unknown kind
               {'id': 'a1:10', 'kind': 'note', 'start': 'yesterday', 'text': 'x'},  # not a time
               {'id': 'a1:11', 'kind': 'note', 'start': iso(T0), 'text': 'x' * 2001},
               'not a dict']
        self.assertEqual(phone.store(self.db, bad), 0)
        self.assertEqual(phone.store(self.db, None), 0)

if __name__ == '__main__':
    unittest.main()
```

- [ ] **Step 2: Run it to see it fail**

Run: `cd core && xvfb-run -a python3.12 test_phone.py`
Expected: FAIL, `ModuleNotFoundError: No module named 'phone'`.

- [ ] **Step 3: Write `core/phone.py`**

```python
"""What the phone saw while the laptop was away: stays (place and times), notes, chat summaries.
Sent by the JARVIS app after a sync over the phone's hotspot; read into the day's timeline for learning.
Coordinates are never stored: only the place's name."""
import re, sqlite3
from contextlib import closing
from datetime import datetime

KINDS = ('stay', 'note', 'chat')
ID = re.compile(r'^[0-9a-f]{1,16}:\d{1,12}$')
MAX_TEXT = 2000


def _db(path):
    db = closing(sqlite3.connect(path, timeout=10))
    with db as c:
        c.execute('CREATE TABLE IF NOT EXISTS phone_events (id TEXT PRIMARY KEY, kind TEXT NOT NULL, start TEXT NOT NULL,'
                  ' end TEXT, place TEXT, text TEXT)')
    return closing(sqlite3.connect(path, timeout=10))


def _when(v):
    try:
        t = datetime.fromisoformat(str(v))
        return t if t.tzinfo else None
    except ValueError:
        return None


def _clean(e):
    if not isinstance(e, dict) or not ID.match(str(e.get('id', ''))) or e.get('kind') not in KINDS: return None
    start = _when(e.get('start')); end = _when(e.get('end')) if e.get('end') else None
    text = str(e.get('text') or '').strip(); place = str(e.get('place') or '').strip()[:80]
    if not start or len(text) > MAX_TEXT or (e['kind'] != 'stay' and not text): return None
    return (e['id'], e['kind'], start.isoformat(), end.isoformat() if end else None, place or None, text or None)


def store(db_path, events):
    """Adds new events (each once, by id). → how many were added."""
    rows = [r for r in map(_clean, events if isinstance(events, list) else []) if r]
    if not rows: return 0
    with _db(db_path) as db, db:
        before = db.total_changes
        db.executemany('INSERT OR IGNORE INTO phone_events VALUES (?,?,?,?,?,?)', rows)
        return db.total_changes - before


def day(db_path, start, end):
    """Events that started in [start, end), oldest first, with local HH:MM times."""
    with _db(db_path) as db:
        rows = db.execute('SELECT kind,start,end,place,text FROM phone_events ORDER BY start').fetchall()
    hm = lambda s: datetime.fromisoformat(s).astimezone().strftime('%H:%M')
    out = []
    for kind, s, e, place, text in rows:
        if not (start <= datetime.fromisoformat(s) < end): continue
        d = {'kind': kind, 'time': hm(s)}
        if e: d['end'] = hm(e)
        if place: d['place'] = place
        if text: d['text'] = text
        out.append(d)
    return out
```

- [ ] **Step 4: Run it to see it pass**

Run: `cd core && xvfb-run -a python3.12 test_phone.py`
Expected: `OK` (2 tests).

- [ ] **Step 5: Failing tests for the timeline and the link commands** — append to `core/test_phone.py` (before `if __name__`):

```python
class Timeline(unittest.TestCase):
    def test_away_in_the_days_timeline(self):
        import context
        db = os.path.join(tempfile.mkdtemp(), 'j.db')
        with sqlite3.connect(db) as c:
            c.execute('CREATE TABLE focus (start TEXT, end TEXT, app TEXT, title TEXT, seconds REAL)')
        local = datetime.now().astimezone().replace(hour=10, minute=0, second=0, microsecond=0)
        phone.store(db, [{'id': 'a1:1', 'kind': 'note', 'start': local.isoformat(), 'text': 'Buy coffee'}])
        ctx = context.Context(type('A', (), {})(), db)
        tl = ctx.timeline('today')
        self.assertEqual(tl['away'], [{'kind': 'note', 'time': '10:00', 'text': 'Buy coffee'}])
        self.assertNotIn('away', ctx.timeline('yesterday'), 'only when there is something')
```

And in `core/test_mcp.py`, inside the test that checks commands (after the `answer` checks), add:

```python
        # commands can answer with data, and phone events can be large
        self.server.command = lambda name, data: {'added': len(data.get('events', []))} if name == 'phone_events' else False
        big = json.dumps({'events': [{'id': f'a:{i}', 'kind': 'note', 'text': 'x' * 900} for i in range(50)]})
        c.request('POST', '/mcp/phone_events', big, {'Authorization': 'Bearer tok', 'Content-Type': 'application/json'})
        r = c.getresponse(); self.assertEqual(r.status, 200); self.assertEqual(json.loads(r.read()), {'ok': True, 'result': {'added': 50}})
```

(Use the test's existing connection variable and token; if they're named differently in that test, use those names.)

- [ ] **Step 6: Run them to see them fail**

Run: `cd core && xvfb-run -a python3.12 test_phone.py; xvfb-run -a python3.12 test_mcp.py`
Expected: `KeyError: 'away'`; test_mcp 404 or `{'ok': True}` without `result`.

- [ ] **Step 7: Implement**

`core/context.py` — top: `import sessions, titles, health, phone`; at the end of `timeline` replace the `return {...}` with:

```python
        out = {'day': d.isoformat(), 'sessions': [_session_dict(s) for s in ss],
               'total_active': sessions.fmt_dur(sum(s['active'] for s in ss)),
               'note': 'Activity history is kept for 30 days.' if not ss else None}
        away = phone.day(self.db_path, start, end)
        if away: out['away'] = away          # from the phone, while the laptop was closed
        return out
```

`core/mcp_server.py`:

```python
    COMMANDS = ('open', 'quit', 'update', 'answer', 'phone_events', 'memory_items')
```

and in `do_POST`, the command branch becomes:

```python
                    n = int(self.headers.get('Content-Length') or 0)
                    cap = MAX_BODY if name == 'phone_events' else 10_000
                    try: data = json.loads(self.rfile.read(n)) if 0 < n <= cap else {}
                    except ValueError: data = {}
                    r = srv.command(name, data if isinstance(data, dict) else {})
                    if isinstance(r, (dict, list)): return self._send(200, {'ok': True, 'result': r})
                    return self._send(200 if r else 400, {'ok': bool(r)})
```

`core/jarvis.py` `App.app_command`, before `return False`:

```python
        if name=='phone_events':                                  # what the phone saw while the laptop was away
            n=phone.store(self.memory.db_path,data.get('events'))
            if n: log.info('Phone: %d new events',n)
            return {'added':n}
        if name=='memory_items':                                  # for the phone: what JARVIS has learned (read-only there)
            return {'items':[{'kind':r['kind'],'text':r['text']} for r in self.memory.items(include_stale=False)]}
```

Add `import phone` with the other module imports (the memory database is the same SQLite file the timeline reads).

`core/bundle.py` `MODULES`: add `'phone'` after `'orb_render'`.

`core/version.py`: `VERSION = '0.17.0'`.

- [ ] **Step 8: Run all core tests (three time zones)**

Run: `cd core && for tz in UTC Asia/Bangkok America/New_York; do for t in test_*.py; do TZ=$tz xvfb-run -a python3.12 $t >/tmp/o 2>&1 || echo "FAIL $tz $t"; done; done`
Expected: no `FAIL` lines.

- [ ] **Step 9: Commit**

```bash
git add core/phone.py core/test_phone.py core/context.py core/mcp_server.py core/jarvis.py core/bundle.py core/test_mcp.py core/version.py
git commit -m "Core: phone events into the day's timeline; memory items for the phone"
```

---

### Task 2: Pairing and sealed messages (`phonelink.mjs`, pure)

**Files:**
- Create: `showcase/tauri/sidecar/phonelink.mjs`
- Create: `showcase/tauri/sidecar/test/phonelink.test.mjs`

**Interfaces:**
- Consumes: `seal(key, value, aad)`, `unseal(key, box, aad)`, `newDevice()` from `sync.mjs`.
- Produces: `PORT = 47833`; `makePairing({ device, name }) -> { v, laptop, name, key }` (key base64, 32 bytes); `pairingText(p) -> 'jarvis-pair:' + base64url(JSON)`; `readPairing(text) -> p | null`; `request({ key, laptop, body, now, nonce }) -> { laptop, box }`; `openRequest({ key, laptop, msg, now, seen }) -> body` (throws); `reply({ key, phone, nonce, body, now }) -> { phone, box }`; `openReply({ key, phone, nonce, msg, now }) -> body` (throws); `SKEW_MS = 120_000`.

- [ ] **Step 1: Write the failing test** — `test/phonelink.test.mjs`

```js
// Pairing and the sealed messages between the laptop and the phone (phonelink.mjs). Run: npm test
import assert from 'node:assert/strict';
const L = await import('../phonelink.mjs');

const p = L.makePairing({ device: 'a1b2c3', name: 'Ben-Laptop' });
assert.equal(p.v, 1); assert.equal(p.laptop, 'a1b2c3'); assert.equal(Buffer.from(p.key, 'base64').length, 32);
assert.notEqual(L.makePairing({ device: 'a1b2c3' }).key, p.key, 'a fresh key every pairing');
const text = L.pairingText(p);
assert.match(text, /^jarvis-pair:[A-Za-z0-9_-]+$/);
assert.deepEqual(L.readPairing(text), p);
assert.equal(L.readPairing('jarvis-pair:!!'), null); assert.equal(L.readPairing('https://evil'), null);
assert.equal(L.readPairing(`jarvis-pair:${Buffer.from(JSON.stringify({ ...p, key: 'short' })).toString('base64url')}`), null);

const key = Buffer.from(p.key, 'base64'), NOW = 1_800_000_000_000, seen = new Set();
const req = L.request({ key, laptop: 'a1b2c3', body: { hi: 1 }, now: NOW, nonce: 'n1' });
assert.deepEqual(L.openRequest({ key, laptop: 'a1b2c3', msg: req, now: NOW + 1000, seen }), { hi: 1 });
assert.throws(() => L.openRequest({ key, laptop: 'a1b2c3', msg: req, now: NOW + 2000, seen }), /replay/, 'a nonce only once');
const old = L.request({ key, laptop: 'a1b2c3', body: {}, now: NOW - L.SKEW_MS - 1, nonce: 'n2' });
assert.throws(() => L.openRequest({ key, laptop: 'a1b2c3', msg: old, now: NOW, seen }), /time/);
const other = Buffer.alloc(32, 7);
assert.throws(() => L.openRequest({ key: other, laptop: 'a1b2c3', msg: L.request({ key, laptop: 'a1b2c3', body: {}, now: NOW, nonce: 'n3' }), now: NOW, seen }));
assert.throws(() => L.openRequest({ key, laptop: 'zzzz', msg: L.request({ key, laptop: 'a1b2c3', body: {}, now: NOW, nonce: 'n4' }), now: NOW, seen }), 'bound to the laptop id');

const rep = L.reply({ key, phone: 'f0f0', nonce: 'n5', body: { events: [] }, now: NOW });
assert.deepEqual(L.openReply({ key, phone: 'f0f0', nonce: 'n5', msg: rep, now: NOW }), { events: [] });
assert.throws(() => L.openReply({ key, phone: 'f0f0', nonce: 'other', msg: rep, now: NOW }), /answer/, 'an answer to this request only');
console.log('phonelink pairing tests: passed');
```

- [ ] **Step 2: Run it to see it fail**

Run: `cd showcase/tauri/sidecar && node test/phonelink.test.mjs`
Expected: `ERR_MODULE_NOT_FOUND` for `phonelink.mjs`.

- [ ] **Step 3: Write `phonelink.mjs`**

```js
// The laptop ↔ phone link (JARVIS build): pairing by QR, and the sealed messages of one sync over the phone's hotspot.
// The phone listens on PORT; the laptop only connects out. Every message is AES-256-GCM (sync.mjs seal) with the
// pairing key, bound to the sender's id, time-stamped and with a one-time nonce, so a copy can't be replayed.
import { randomBytes } from 'node:crypto';
import { seal, unseal } from './sync.mjs';

export const PORT = 47833;
export const VERSION = 1;
export const SKEW_MS = 120_000;
const PREFIX = 'jarvis-pair:';

/** A new pairing for the QR: this laptop's id and name, and a fresh 32-byte key. */
export const makePairing = ({ device, name = '' }) =>
  ({ v: VERSION, laptop: String(device), name: String(name).slice(0, 60), key: randomBytes(32).toString('base64') });
export const pairingText = (p) => PREFIX + Buffer.from(JSON.stringify(p)).toString('base64url');
/** What a scanned QR says, or null if it isn't a JARVIS pairing. */
export function readPairing(text) {
  const s = String(text ?? '');
  if (!s.startsWith(PREFIX)) return null;
  try {
    const p = JSON.parse(Buffer.from(s.slice(PREFIX.length), 'base64url').toString('utf8'));
    if (p?.v !== VERSION || typeof p.laptop !== 'string' || !/^[0-9a-f]{1,16}$/.test(p.laptop)) return null;
    if (typeof p.key !== 'string' || Buffer.from(p.key, 'base64').length !== 32) return null;
    return { v: p.v, laptop: p.laptop, name: String(p.name ?? '').slice(0, 60), key: p.key };
  } catch { return null; }
}

const fresh = (at, now) => Number.isFinite(at) && Math.abs(now - at) <= SKEW_MS;

/** The laptop's request: body sealed with the laptop's id bound in. */
export function request({ key, laptop, body, now = Date.now(), nonce = randomBytes(12).toString('hex') }) {
  return { laptop, box: seal(key, { v: VERSION, nonce, at: now, body }, `laptop:${laptop}`) };
}
/** On the phone: the request's body. Throws if it doesn't open, is stale, or was seen before (seen: a Set of nonces). */
export function openRequest({ key, laptop, msg, now = Date.now(), seen }) {
  if (msg?.laptop !== laptop) throw new Error('not the paired laptop');
  const m = unseal(key, msg.box, `laptop:${laptop}`);
  if (!fresh(m.at, now)) throw new Error('bad time');
  if (seen?.has(m.nonce)) throw new Error('replay');
  seen?.add(m.nonce);
  return m.body;
}
/** The phone's answer to one request (its nonce), with the phone's id bound in. */
export function reply({ key, phone, nonce, body, now = Date.now() }) {
  return { phone, box: seal(key, { v: VERSION, re: nonce, at: now, body }, `phone:${phone}`) };
}
/** On the laptop: the answer's body. Throws unless it opens and answers this request. */
export function openReply({ key, phone, nonce, msg, now = Date.now() }) {
  if (phone && msg?.phone !== phone) throw new Error('not the paired phone');
  const m = unseal(key, msg.box, `phone:${msg.phone}`);
  if (m.re !== nonce) throw new Error('not an answer to this request');
  if (!fresh(m.at, now)) throw new Error('bad time');
  return m.body;
}
```

- [ ] **Step 4: Run it to see it pass**

Run: `node test/phonelink.test.mjs`
Expected: `phonelink pairing tests: passed`.

- [ ] **Step 5: Commit**

```bash
git add showcase/tauri/sidecar/phonelink.mjs showcase/tauri/sidecar/test/phonelink.test.mjs
git commit -m "Phone link: pairing and sealed messages"
```

---

### Task 3: Finding the phone and one exchange (`phonelink.mjs`, transport)

**Files:**
- Modify: `showcase/tauri/sidecar/phonelink.mjs`
- Create: `showcase/tauri/sidecar/test/phonefake.mjs` (a fake phone for tests)
- Modify: `showcase/tauri/sidecar/test/phonelink.test.mjs`

**Interfaces:**
- Produces: `gatewayFrom(text, platform) -> string | null`; `findGateway({ platform, run }) -> Promise<string | null>` (`run(cmd, args) -> Promise<string>`); `exchange({ host, port, msg, timeout, fetchImpl }) -> Promise<{ status: 'ok'|'refused'|'unreachable'|'error', msg?, error? }>`; test helper `startFakePhone({ pairing, phone, answer }) -> Promise<{ port, close(), got: [] }>`.

- [ ] **Step 1: Write the fake phone** — `test/phonefake.mjs`

```js
// A phone for tests: the phone side of phonelink.mjs on a local port (the Android app does the same).
import http from 'node:http';
import { openRequest, reply, requestNonce } from '../phonelink.mjs';

export function startFakePhone({ pairing, phone = 'f00d', answer = () => ({}), now = () => Date.now() }) {
  const key = Buffer.from(pairing.key, 'base64'), seen = new Set(), got = [];
  const srv = http.createServer((req, res) => {
    let raw = '';
    req.on('data', (c) => { raw += c; });
    req.on('end', () => {
      try {
        const msg = JSON.parse(raw), body = openRequest({ key, laptop: pairing.laptop, msg, seen, now: now() });
        got.push(body);
        const nonce = requestNonce({ key, laptop: pairing.laptop, msg });
        res.end(JSON.stringify(reply({ key, phone, nonce, body: answer(body), now: now() })));
      } catch { res.destroy(); }      // a box that doesn't open: no answer at all
    });
  });
  return new Promise((ok) => srv.listen(0, '127.0.0.1', () => ok({ port: srv.address().port, got, close: () => srv.close() })));
}
```

(`requestNonce` is added to `phonelink.mjs` in Step 4 of this task.)

- [ ] **Step 2: Write the failing test** — append to `test/phonelink.test.mjs`

```js
// ---- finding the phone, and one exchange ----
const { startFakePhone } = await import('./phonefake.mjs');
assert.equal(L.gatewayFrom(`
IPv4 Route Table
Active Routes:
Network Destination        Netmask          Gateway       Interface  Metric
          0.0.0.0          0.0.0.0    192.168.236.92   192.168.236.17     35
`, 'win32'), '192.168.236.92');
assert.equal(L.gatewayFrom('default via 10.137.4.1 dev wlan0 proto dhcp metric 600\n', 'linux'), '10.137.4.1');
assert.equal(L.gatewayFrom('nothing here', 'win32'), null);
assert.equal(await L.findGateway({ platform: 'win32', run: async (cmd, args) => (assert.deepEqual([cmd, args], ['route', ['print', '-4', '0.0.0.0']]), '0.0.0.0 0.0.0.0 172.20.10.1 172.20.10.2 25') }), '172.20.10.1');
assert.equal(await L.findGateway({ platform: 'win32', run: async () => { throw new Error('no route'); } }), null);

const fp = await startFakePhone({ pairing: p, answer: (b) => ({ echo: b.hi }) });
const nonce = 'abc123';
const r1 = await L.exchange({ host: '127.0.0.1', port: fp.port, msg: L.request({ key, laptop: 'a1b2c3', body: { hi: 7 }, nonce }) });
assert.equal(r1.status, 'ok');
assert.deepEqual(L.openReply({ key, phone: 'f00d', nonce, msg: r1.msg }), { echo: 7 });
const r2 = await L.exchange({ host: '127.0.0.1', port: fp.port, msg: L.request({ key: other, laptop: 'a1b2c3', body: {} }) });
assert.equal(r2.status, 'error', 'a phone that can\'t open it says nothing');
fp.close();
const r3 = await L.exchange({ host: '127.0.0.1', port: fp.port, msg: {} });
assert.equal(r3.status, 'refused', 'the phone is there but the app isn\'t listening');
const timeout = async () => { throw Object.assign(new Error('The operation was aborted due to timeout'), { name: 'TimeoutError' }); };
assert.equal((await L.exchange({ host: '10.255.255.1', msg: {}, fetchImpl: timeout })).status, 'unreachable', 'no answer at all');
const hostDown = async () => { throw Object.assign(new TypeError('fetch failed'), { cause: { code: 'EHOSTUNREACH' } }); };
assert.equal((await L.exchange({ host: '10.255.255.1', msg: {}, fetchImpl: hostDown })).status, 'unreachable');
console.log('phonelink transport tests: passed');
```

- [ ] **Step 3: Run it to see it fail**

Run: `node test/phonelink.test.mjs`
Expected: `TypeError: L.gatewayFrom is not a function`.

- [ ] **Step 4: Implement** — append to `phonelink.mjs`

```js
/** The request's nonce, for the phone's answer (unseals it; throws like openRequest). */
export const requestNonce = ({ key, laptop, msg }) => unseal(key, msg.box, `laptop:${laptop}`).nonce;

// ---------- finding the phone ----------
// On the phone's hotspot, the phone is this PC's default gateway.
export function gatewayFrom(text, platform) {
  const s = String(text ?? '');
  if (platform === 'win32') {
    const m = /^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+(\d{1,3}(?:\.\d{1,3}){3})\s/m.exec(s);
    return m ? m[1] : null;
  }
  const m = /^default via (\d{1,3}(?:\.\d{1,3}){3})\b/m.exec(s);
  return m ? m[1] : null;
}
export async function findGateway({ platform = process.platform, run }) {
  try {
    const out = platform === 'win32' ? await run('route', ['print', '-4', '0.0.0.0']) : await run('ip', ['-4', 'route', 'show', 'default']);
    return gatewayFrom(out, platform);
  } catch { return null; }
}

// ---------- one exchange ----------
/** POSTs one sealed message to the phone. refused: the phone is there, the app isn't listening; unreachable: no answer. */
export async function exchange({ host, port = PORT, msg, timeout = 4000, fetchImpl = globalThis.fetch }) {
  try {
    const r = await fetchImpl(`http://${host}:${port}/jarvis/sync`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(msg), signal: AbortSignal.timeout(timeout) });
    if (!r.ok) return { status: 'error', error: `HTTP ${r.status}` };
    return { status: 'ok', msg: await r.json() };
  } catch (e) {
    const code = e?.cause?.code ?? e?.code;
    if (code === 'ECONNREFUSED') return { status: 'refused' };
    if (e?.name === 'TimeoutError' || code === 'ETIMEDOUT' || code === 'EHOSTUNREACH' || code === 'ENETUNREACH') return { status: 'unreachable' };
    return { status: 'error', error: String(code ?? e?.message ?? e).slice(0, 80) };
  }
}
```

- [ ] **Step 5: Run it to see it pass**

Run: `node test/phonelink.test.mjs`
Expected: both `passed` lines.

- [ ] **Step 6: Commit**

```bash
git add showcase/tauri/sidecar/phonelink.mjs showcase/tauri/sidecar/test/phonelink.test.mjs showcase/tauri/sidecar/test/phonefake.mjs
git commit -m "Phone link: find the phone on the hotspot, one exchange"
```

---

### Task 4: One sync pass (`phonesync.mjs`)

**Files:**
- Create: `showcase/tauri/sidecar/phonesync.mjs`
- Create: `showcase/tauri/sidecar/test/phonesync.test.mjs`
- Modify: `showcase/tauri/sidecar/jarvis.mjs` (add `request`)
- Modify: `showcase/tauri/sidecar/test/coreask.test.mjs`

**Interfaces:**
- Consumes: Task 2/3 functions; `merge`, `cleanRemote`, `tooMuchGone` from `sync.mjs`.
- Produces: `jarvisLink.request(name, data) -> Promise<result | null>`; `phonePass(deps) -> Promise<{ status, applied?, events?, error? }>` where deps = `{ pairing: {laptop, key, phone?}, findGateway(), exchange(o), snapshot() -> {commitments, facts, basis, trusted}, readState(), writeState(s), apply(r, basis) -> Promise<bool>, sendEvents(events) -> Promise<bool>, learned() -> Promise<items>, ack, setAck(n), setPhone(id, name), log(kind, data), allowOnce, now }`.

- [ ] **Step 1: Failing test for `request`** — append to `test/coreask.test.mjs` before its last `console.log`:

```js
// request: a command that answers with data
const reqs = [];
const link2 = J.createJarvisLink({ mcp, getConfig: () => config, saveConfig: () => {}, file, now: () => NOW, deliver: async () => true,
  fetchImpl: async (url, opts = {}) => { reqs.push([new URL(url).pathname, JSON.parse(opts.body)]); return { ok: true, json: async () => ({ ok: true, result: { added: 2 } }) }; } });
assert.deepEqual(await link2.request('phone_events', { events: [1, 2] }), { added: 2 });
assert.deepEqual(reqs.at(-1), ['/mcp/phone_events', { events: [1, 2] }]);
const link3 = J.createJarvisLink({ mcp, getConfig: () => config, saveConfig: () => {}, file, now: () => NOW, deliver: async () => true,
  fetchImpl: async () => ({ ok: false, json: async () => ({ ok: false }) }) });
assert.equal(await link3.request('memory_items'), null);
```

- [ ] **Step 2: Run to see it fail** — `node test/coreask.test.mjs` → `TypeError: link2.request is not a function`.

- [ ] **Step 3: Implement `request`** in `jarvis.mjs`, next to `command`:

```js
  /** A command whose answer carries data (phone_events, memory_items): its result, or null. */
  async function request(name, data = {}) {
    const l = link ?? readLink(file, read);
    if (!l) return null;
    try {
      const r = await fetchImpl(`${l.url}/${name}`, { method: 'POST', headers: { Authorization: `Bearer ${l.token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify(data), signal: AbortSignal.timeout(10_000) });
      if (!r.ok) return null;
      const b = await r.json();
      return b?.ok ? b.result ?? null : null;
    } catch { return null; }
  }
```

and add `request,` to the returned object next to `command,`. Run `node test/coreask.test.mjs` → passes.

- [ ] **Step 4: Failing test for a pass** — `test/phonesync.test.mjs`

```js
// One laptop ↔ phone sync pass (phonesync.mjs) against a fake phone. Run: npm test
import assert from 'node:assert/strict';
import { makePairing, exchange, openRequest, reply, requestNonce } from '../phonelink.mjs';
import { merge } from '../sync.mjs';
import { startFakePhone } from './phonefake.mjs';
const { phonePass } = await import('../phonesync.mjs');

const NOW = 1_800_000_000_000;
const pairing = makePairing({ device: 'a1b2c3', name: 'Laptop' });
const phoneFact = { id: 'f9', text: 'Parks at the north lot', createdAt: NOW - 5000 };
let phoneSaw;
const fp = await startFakePhone({ pairing, phone: 'beef', now: () => NOW, answer: (b) => {
  phoneSaw = b;
  const mine = merge({ local: { commitments: [], facts: [phoneFact] }, device: 'beef', now: NOW });
  return { phone: { device: 'beef', name: 'Pixel' }, mem: mine.out,
    events: [{ id: 'beef:1', kind: 'note', start: new Date(NOW).toISOString(), text: 'Call the broker' },
             { id: 'beef:2', kind: 'stay', start: new Date(NOW - 3600e3).toISOString(), end: new Date(NOW).toISOString(), place: 'Gym' }]
      .filter((e) => Number(e.id.split(':')[1]) > (b.ack ?? 0)) };
} });

const local = { commitments: [], facts: [{ id: 'f1', text: 'Trades MGC in the London session', createdAt: NOW - 9000 }], basis: 1, trusted: true };
let state, applied, sent = [], ack = 0, phoneId = null;
const deps = (over = {}) => ({
  pairing, now: NOW, ack, log: () => {},
  findGateway: async () => '127.0.0.1', exchange: (o) => exchange({ ...o, port: fp.port }),
  snapshot: () => local, readState: () => state, writeState: (s) => { state = s; },
  apply: async (r) => { applied = r; local.facts = r.facts; local.commitments = r.commitments; return true; },
  sendEvents: async (ev) => { sent.push(...ev); return true; }, learned: async () => [{ kind: 'habit', text: 'Coffee at 9' }],
  setAck: (n) => { ack = n; }, setPhone: (id) => { phoneId = id; }, ...over });

let r = await phonePass(deps());
assert.equal(r.status, 'ok');
assert.deepEqual(local.facts.map((f) => f.id).sort(), ['f1', 'f9'], 'the phone\'s fact is here now');
assert.deepEqual(sent.map((e) => e.id), ['beef:1', 'beef:2']); assert.equal(ack, 2); assert.equal(phoneId, 'beef');
assert.deepEqual(phoneSaw.learned, [{ kind: 'habit', text: 'Coffee at 9' }], 'the phone gets what JARVIS learned');
assert.ok(phoneSaw.mem.items['f:f1'], 'and this laptop\'s memory');
r = await phonePass(deps());
assert.equal(r.events, 0, 'events are sent once (acked)');

// the core can't take the events now: not acked, so they come again next time
sent = []; ack = 0;
r = await phonePass(deps({ sendEvents: async () => false }));
assert.equal(ack, 0); assert.equal(r.status, 'ok');

// not on the phone's hotspot / app not listening / no gateway
assert.equal((await phonePass(deps({ findGateway: async () => null }))).status, 'away');
assert.equal((await phonePass(deps({ exchange: async () => ({ status: 'refused' }) }))).status, 'refused');
// a reply from a different phone than the paired one is dropped
assert.equal((await phonePass(deps({ pairing: { ...pairing, phone: 'dead' } }))).status, 'error');
fp.close();
console.log('phonesync tests: passed');
```

- [ ] **Step 5: Run to see it fail** — `node test/phonesync.test.mjs` → `ERR_MODULE_NOT_FOUND` (`phonesync.mjs`).

- [ ] **Step 6: Implement `phonesync.mjs`**

```js
// One laptop ↔ phone sync pass (JARVIS build), every side effect passed in (tested with test/phonefake.mjs):
// find the phone (this PC's gateway on its hotspot) → send this laptop's memory and what JARVIS learned → take the
// phone's memory and its new events → merge (sync.mjs, with the same brake) → apply → events to the core, then ack.
import { randomBytes } from 'node:crypto';
import { request, openReply } from './phonelink.mjs';
import { merge, cleanRemote, tooMuchGone } from './sync.mjs';

export async function phonePass(d) {
  const now = d.now ?? Date.now(), key = Buffer.from(d.pairing.key, 'base64');
  const host = await d.findGateway();
  if (!host) return { status: 'away' };
  const snap = d.snapshot();
  if (snap.readOnly) return { status: 'error', error: 'memory here is from a newer JARVIS' };
  const state = snap.trusted ? d.readState() ?? undefined : undefined;
  const mine = merge({ local: snap, state, remotes: [], device: d.pairing.laptop, now });
  const nonce = randomBytes(12).toString('hex');
  const body = { mem: mine.out, learned: (await d.learned().catch(() => null)) ?? [], ack: d.ack ?? 0 };
  const x = await d.exchange({ host, msg: request({ key, laptop: d.pairing.laptop, body, now, nonce }) });
  if (x.status !== 'ok') return { status: x.status, error: x.error };
  let ans;
  try { ans = openReply({ key, phone: d.pairing.phone, nonce, msg: x.msg, now }); } catch (e) {
    d.log('phone_sync', { error: String(e.message).slice(0, 60) }); return { status: 'error', error: e.message };
  }
  const remote = cleanRemote(ans.mem, now);
  const r = merge({ local: snap, state, remotes: remote ? [remote] : [], device: d.pairing.laptop, now });
  if (tooMuchGone(r) && !d.allowOnce) return { status: 'paused', removed: r.removed, known: r.known };
  if (r.changed && !(await d.apply(r, snap.basis))) return { status: 'busy' };
  await d.writeState(r.state);
  if (ans.phone?.device) d.setPhone(String(ans.phone.device), String(ans.phone.name ?? ''));
  const events = Array.isArray(ans.events) ? ans.events : [];
  if (events.length && (await d.sendEvents(events))) {
    const top = Math.max(d.ack ?? 0, ...events.map((e) => Number(String(e.id).split(':')[1]) || 0));
    d.setAck(top);
  }
  return { status: 'ok', applied: r.changed, events: events.length };
}
```

- [ ] **Step 7: Run to see it pass** — `node test/phonesync.test.mjs` → `phonesync tests: passed`. Then `npm test` → exit 0.

- [ ] **Step 8: Commit**

```bash
git add showcase/tauri/sidecar/phonesync.mjs showcase/tauri/sidecar/test/phonesync.test.mjs showcase/tauri/sidecar/jarvis.mjs showcase/tauri/sidecar/test/coreask.test.mjs
git commit -m "Phone link: one sync pass, merge and events to the core"
```

---

### Task 5: Wire it into the app: pairing QR, status, passes

**Files:**
- Modify: `showcase/tauri/sidecar/package.json`, `package-lock.json` (add `qrcode-generator@2.0.4`)
- Modify: `showcase/tauri/sidecar/sidekick.mjs`
- Modify: `showcase/panel/panel.js`
- Test: `showcase/tauri/sidecar/test/startup.test.mjs` (must stay green), new `test/phoneqr.test.mjs`

**Interfaces:**
- Consumes: Tasks 2–4.
- Produces: config `phone: { laptop, phone, name, at, ack, status }` (no key); secret `jarvis-phone-key`; panel state `phone: { paired, name, at, status, qr }`; actions `phonepair`, `phonecancel`, `phonesync`, `phoneunpair`.

- [ ] **Step 1: Failing test for the QR** — `test/phoneqr.test.mjs`

```js
// The pairing QR as an SVG data URL (phonelink.mjs pairingQr). Run: npm test
import assert from 'node:assert/strict';
const { makePairing, pairingText, pairingQr } = await import('../phonelink.mjs');
const p = makePairing({ device: 'a1b2c3', name: 'Laptop' });
const url = pairingQr(p);
assert.match(url, /^data:image\/svg\+xml;base64,/);
const svg = Buffer.from(url.split(',')[1], 'base64').toString('utf8');
assert.match(svg, /^<svg[\s\S]*<\/svg>$/); assert.ok(!svg.includes(p.key), 'the key is only in the QR pattern, not as text');
assert.ok(pairingText(p).length < 300, 'small enough for a quick scan');
console.log('phone qr tests: passed');
```

- [ ] **Step 2: Run to see it fail**, then install and implement

Run: `node test/phoneqr.test.mjs` → `pairingQr is not a function`.
Run: `npm install --save-exact qrcode-generator@2.0.4`
Append to `phonelink.mjs`:

```js
import qrcode from 'qrcode-generator';
/** The pairing as a QR (SVG data URL) for the panel. */
export function pairingQr(p) {
  const qr = qrcode(0, 'M'); qr.addData(pairingText(p)); qr.make();
  return `data:image/svg+xml;base64,${Buffer.from(qr.createSvgTag({ cellSize: 6, margin: 4, scalable: true })).toString('base64')}`;
}
```

(move the `import` to the top of the file with the others). Run → `phone qr tests: passed`.

- [ ] **Step 3: Wire into `sidekick.mjs`** — after the memory sync section (`setInterval(() => syncPass(), 60_000);`):

```js
// ---------- the phone (phonelink.mjs, phonesync.mjs; JARVIS build) ----------
// Paired by a QR in the panel; then a pass every minute while this PC is on the phone's hotspot.
const PHONE_KEY = 'jarvis-phone-key', PHONE_STATE = path.join(STORE_DIR, 'phone-sync-state.json');
let phonePairing = null, phoneKey = null, phoneBusy = null, phoneAllowOnce = false, phoneLast = '', phoneBad = 0;
const runText = (cmd, args) => new Promise((ok, no) => execFile(cmd, args, { timeout: 4000, windowsHide: true }, (e, out) => (e ? no(e) : ok(String(out)))));
async function phoneRun() {
  if (!config.phone?.laptop || phoneBusy) return phoneBusy;
  phoneBusy = (async () => {
    if (!phoneKey) phoneKey = await secrets.get(PHONE_KEY).catch(() => null);
    if (!phoneKey) { config.phone.status = 'no key on this computer: pair again'; return; }
    const r = await phonePass({
      pairing: { laptop: config.phone.laptop, key: phoneKey, phone: config.phone.phone || undefined }, ack: config.phone.ack ?? 0,
      allowOnce: phoneAllowOnce, log: logLine,
      findGateway: () => findGateway({ run: runText }), exchange: (o) => exchange(o),
      snapshot: () => syncSnapshot(), readState: () => readJson(PHONE_STATE), writeState: (s) => writeJson(PHONE_STATE, s),
      apply: async (res, basis) => {
        await fs.copyFile(path.join(STORE_DIR, 'memory.json'), path.join(STORE_DIR, 'memory.before-sync.json')).catch(() => {});
        const ok = await applySynced(res, basis); if (ok) { menu(); scheduleReminders(); } return ok;
      },
      sendEvents: async (events) => !!(await jarvisLink?.request('phone_events', { events })),
      learned: async () => (await jarvisLink?.request('memory_items'))?.items ?? [],
      setAck: (n) => { config.phone.ack = n; }, setPhone: (id, name) => { config.phone.phone = id; config.phone.name = name; },
    });
    phoneAllowOnce = false;
    phoneBad = r.status === 'error' ? phoneBad + 1 : 0;           // a reply that won't open, three times: pair again
    if (phoneBad >= 3) r.status = 'pairing needs renewing: unpair and pair again';
    if (r.status !== phoneLast) { logLine('phone_probe', { status: r.status, error: r.error }); phoneLast = r.status; }
    config.phone.status = r.status; if (r.status === 'ok') config.phone.at = Date.now();
    saveConfig();
  })().catch((e) => logLine('phone_sync', { error: String(e?.message ?? e).slice(0, 80) })).finally(() => { phoneBusy = null; panel(); });
  return phoneBusy;
}
setInterval(() => phoneRun(), 60_000);
if (config.phone?.laptop) setTimeout(() => phoneRun(), 8000);
```

Imports at the top of `sidekick.mjs`:

```js
import { findGateway, exchange, makePairing, pairingQr } from './phonelink.mjs';
import { phonePass } from './phonesync.mjs';
```

(`execFile` from `node:child_process` and `readJson`/`writeJson` are already in the file; if `execFile` isn't imported, add it to the existing `node:child_process` import.)

Panel state — in the object that has `sync: {...}`, add:

```js
phone: { paired: !!config.phone?.laptop, name: config.phone?.name ?? '', at: config.phone?.at ?? null, status: config.phone?.status ?? '', qr: phonePairing ? pairingQr(phonePairing) : null },
```

Actions — next to `syncstop`:

```js
  else if (id === 'phonepair') {
    if (!config.syncDevice) { config.syncDevice = newDevice(); }
    phonePairing = makePairing({ device: config.syncDevice, name: os.hostname() });
    await secrets.set(PHONE_KEY, phonePairing.key); phoneKey = phonePairing.key;
    config.phone = { laptop: config.syncDevice, phone: '', name: '', at: null, ack: 0, status: 'waiting for the phone' }; saveConfig();
    setTimeout(() => { phonePairing = null; panel(); }, 10 * 60_000);   // the QR shows for 10 minutes
  }
  else if (id === 'phonecancel') { phonePairing = null; }
  else if (id === 'phonesync') { phoneAllowOnce = config.phone?.status === 'paused'; await phoneRun(); }
  else if (id === 'phoneunpair') {
    phonePairing = null; phoneKey = null; await secrets.delete(PHONE_KEY).catch(() => {});
    config.phone = null; saveConfig(); await fs.rm(PHONE_STATE, { force: true }).catch(() => {});
    say('Unpaired the phone. Nothing more goes to it from here.', 'happy');
  }
```

- [ ] **Step 4: Panel row** — in `showcase/panel/panel.js`, right after the `state.sync ? el('div', { className: 'setting' }, …) : null,` entry:

```js
        state.phone ? el('div', { className: 'setting' },
          el('span', {}, 'Phone', el('small', { textContent: state.phone.qr ? 'Scan this with JARVIS on your phone (shows for 10 minutes)'
            : !state.phone.paired ? 'Pair your phone: it syncs over its hotspot, nothing goes through a server'
            : `${state.phone.name || 'Paired'} · ${state.phone.status === 'ok' && state.phone.at ? `synced ${new Date(state.phone.at).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}` : state.phone.status === 'away' ? 'not on its hotspot' : state.phone.status === 'refused' ? 'phone found, JARVIS not running there' : state.phone.status || 'waiting'}` }),
            state.phone.qr ? el('img', { src: state.phone.qr, alt: 'Pairing code for the phone', style: 'width:180px;height:180px;display:block;margin-top:8px;background:#fff;border-radius:8px' }) : null),
          state.phone.qr ? link('Cancel', () => act('phonecancel'), { k: 'phonecancel', aria: 'Hide the pairing code' })
            : state.phone.paired ? [link('Sync now', () => act('phonesync'), { k: 'phonesync', aria: 'Sync with the phone now' }),
              link('Unpair', () => act('phoneunpair'), { k: 'phoneunpair', danger: true, aria: 'Unpair the phone' })]
            : link('Pair', () => act('phonepair'), { k: 'phonepair', aria: 'Pair a phone' })) : null,
```

- [ ] **Step 5: Run everything** — `npm test` → exit 0 (includes `startup ok`, `phone qr tests: passed`, `phonesync tests: passed`, `phonelink … passed`). Then `npm run build` → the bundle builds with `qrcode-generator` inside.

- [ ] **Step 6: Look at the panel row** — open `showcase/panel/` the way earlier panel checks were done (Playwright from `file://`, state with `phone: { paired:false, qr: <data URL from pairingQr> }`), screenshot, check the QR is visible and scannable (decode it with any QR decoder available, e.g. `zbarimg` if installed; otherwise check the SVG renders square).

- [ ] **Step 7: Commit**

```bash
git add showcase/tauri/sidecar/package.json showcase/tauri/sidecar/package-lock.json showcase/tauri/sidecar/phonelink.mjs showcase/tauri/sidecar/sidekick.mjs showcase/tauri/sidecar/test/phoneqr.test.mjs showcase/panel/panel.js
git commit -m "Phone: pair by QR in the panel, sync every minute on its hotspot"
```

---

### Task 6: Release and the real hotspot check

**Files:**
- Modify: `showcase/tauri/src-tauri/tauri.conf.json` (version `0.3.0`)

- [ ] **Step 1: Bump, push, build** — set `"version": "0.3.0"`, commit, `git push origin HEAD:main`, `gh workflow run jarvis-windows.yml --ref main`, `gh run watch <id> --exit-status`. Expected: success and a new `jarvis-build-N` release.
- [ ] **Step 2: Ben installs, then pairs** — in the panel: Settings → Phone → Pair (the QR shows; there's no phone app yet, so he presses Cancel — pairing still sets up the laptop side).
- [ ] **Step 3: Real check on the hotspot** — with the laptop on the phone's hotspot for two minutes, read `~/Roamies/Data/logs/<today>.log` (already granted) for `phone_probe`. Expected: `{"status":"refused"}` — the phone answered at the gateway (reachable; nothing listening yet). `unreachable` means the hotspot blocks clients from reaching the phone: then the design needs the phone to connect out instead (record it in the spec before step 2).
- [ ] **Step 4: Update `docs/superpowers/specs/2026-12-05-jarvis-phone-design.md`** with the result of Step 3 and commit.
