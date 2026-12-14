# Phone in the background: sync, reminders and places without the app open

> For agentic workers: built inline with superpowers:executing-plans; each stage ends tested and releasable.

**Goal:** JARVIS on the phone keeps syncing with the laptop, firing reminders and noting places while its app is in
the background or closed (approved by Ben on 2026-12-14, "way 2").

**Architecture:** The phone's memory leaves the page. The Rust side owns it (a JSON file under a mutex) and runs the
page's own modules (`state.mjs`, `syncmerge.mjs`, `sync.mjs`, `remind.mjs`) in an embedded JS engine (Boa, pure Rust),
so the laptop's merge stays the only merge. The sync server answers from Rust; the page becomes a view that asks Rust
for the state and sends it operations. A small Kotlin plugin runs a foreground service ("JARVIS is active"): it
keeps the process alive, posts the reminder notifications Rust asks for (a file), and, when Places is on, records
location fixes (a file) that Rust turns into stays.

**Files between Rust and Kotlin** (in the app's data folder, path handed to Kotlin at start):
- `notify.json` (Rust writes): the notifications that should exist `[{id, title, body, at}]`. Kotlin schedules them
  with AlarmManager, cancels the rest, and reschedules after a reboot.
- `fixes.jsonl` (Kotlin appends): `{t, lat, lon, acc}` every few minutes while Places is on. Rust reads and clears
  it, turns fixes into stays (15+ min within 150 m), matches them to places (150 m) and adds stay events for the
  laptop. Fixes never leave the phone; stays carry a place id and name, never coordinates.

## Global constraints
- Coordinates never go to Claude or the laptop: place names and times only.
- One merge implementation: the laptop's `syncmerge.mjs` (byte-for-byte copy in `www/`).
- Code and UI in English. Everything acting for Ben still needs his yes.
- A phone restart stops sync until the app is opened once (Kotlin starts without the Rust side); reminders and
  places keep working.

## Stage 1: Rust owns the state, sync answered without the page
- `core/src/engine.rs`: Boa with the www modules as ES modules; `call(export, args_json) -> json`; polyfills
  `TextEncoder`, `crypto.getRandomValues`.
- `core/src/store.rs`: the state file (atomic write) + engine under one mutex; ops: `get`, `op(name, args)`,
  `sync(body)`; migration from the page's localStorage state on first run (the page hands it over once).
- Server handler answers sync from the store. Tests: same results as Node for a sync round and every op.
- Page: reads state from Rust, sends ops; chat returns the ops its tools did.

## Stage 2: foreground service and notifications
- Plugin crate `showcase/phone/plugin-bg` (Kotlin): service with permanent notification, start/stop, notification
  permission, `notify.json` → AlarmManager, boot receiver.
- Rust writes `notify.json` after every change (plan from `remind.mjs`). The JS notification plugin goes.

## Stage 3: places
- Kotlin: fused location (balanced power, ~5 min) into `fixes.jsonl` when Places is on; permission flow for
  "Allow all the time".
- Rust: stays + places from fixes (tested with recorded traces); places list in state; stay events for the laptop.
- Page: Places on/off, places list with names (rename).
- Real check on Ben's phone: sync with the screen off, battery over a day.
