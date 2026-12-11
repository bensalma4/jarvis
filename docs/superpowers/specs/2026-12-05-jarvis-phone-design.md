# JARVIS on the phone (Android) — design

Date: 2026-12-05. Approved by Ben in chat (scope 1+4, own brain, Tauri). Details he wants to add come once there is
something concrete to try.

## Goal

JARVIS keeps working when the laptop is closed: the phone has the same character and its own brain, collects what
happens away from the laptop, and the two share it when they meet. Learning (the daily digest) stays on the laptop.

## Decisions

| Question | Decision |
|---|---|
| What the phone collects | Places (stays, not a continuous track) and what Ben says or writes to JARVIS on the go. Not: other apps' notifications, app usage, calendar (maybe later). |
| Brain on the phone | Its own: calls Claude directly (Haiku for chat, Sonnet when it needs to think), with memory from the last sync. |
| App technology | Tauri 2 for Android, in this repo: the character JS (`showcase/roamies`) is reused; the phone brain is new JS; Kotlin only where Android demands it (location foreground service). |
| Transport | Direct over the phone's hotspot (the laptop already gets internet that way). No cloud, no server. |
| Encryption | AES-256-GCM, the same `seal`/`unseal` format as `sidecar/sync.mjs`, with a random 32-byte key made at pairing (no passphrase). |
| Install | APK from the GitHub release, outside the Play Store; updates the same way as the desktop. |

## Components

1. **Pairing (laptop, app panel):** "Pair a phone" shows a QR with: protocol version, laptop device id, a fresh
   32-byte key, the laptop's name. The phone scans it with the Tauri barcode-scanner plugin. Optional, after Ben
   confirms on both sides: the Claude API key is sent over the first encrypted sync and stored in the Android
   Keystore. Otherwise Ben pastes it on the phone. Unpairing on either side deletes the key.
2. **Phone sync server (phone, Rust in the Tauri app):** listens only while a hotspot is on, on the hotspot
   interface, on a fixed port. Every request and reply is a sealed box bound to the sender's device id (AAD); a box
   that doesn't open is dropped without an answer.
3. **Laptop sync client (`sidecar/phonelink.mjs`):** every minute, if this PC's default gateway answers on the port
   with the paired phone's id, it syncs: pull phone state, merge, push. Also a "Sync now" button. Lives in the
   sidecar because `sync.mjs` (merge, tombstones, encryption) is already there.
4. **What travels**
   - laptop → phone: facts and commitments/reminders (the existing merge), a snapshot of the core's learned memory
     (read-only on the phone), this month's AI spend (shared budget), place names Ben confirmed.
   - phone → laptop: facts and commitments/reminders (same merge), stays (start, end, place id, rounded centre),
     notes ("write down…"), a short summary of each phone conversation, the phone's AI spend.
   - Never: conversations in full, screenshots, anything from private windows, keys (except the one-time key
     transfer above, with Ben's yes).
5. **Core intake:** the sidecar forwards stays, notes and conversation summaries to the core (a new link command,
   `phone_events`), which adds them to the day's timeline, so the daily learning on the laptop sees them.
6. **Phone app:** the character and bubbles; chat with Claude (tools: remember, reminders, notes, places, memory
   lookup); reminder notifications; Settings (pairing, key, budget, location on/off).
7. **Places (phone, Kotlin foreground service):** location in the background needs a foreground service of type
   location with its permanent notification, and "Allow all the time" (`ACCESS_BACKGROUND_LOCATION`) granted by Ben.
   A stay = 15+ minutes within ~150 m. Only stays are kept. Place names are suggested by JARVIS and confirmed by Ben.

## Rules

- Coordinates never go to Claude: only place names and times.
- Everything that acts for Ben still needs his yes, on whichever device he is on.
- The phone knows about the laptop only what the last sync brought.
- The monthly budget counts both devices: each adds the other's last known spend.

## Merge and conflicts

Item-level, newest change wins, deletions kept as tombstones (`sync.mjs` `merge`, unchanged). Stays, notes and
summaries are append-only events with ids `(device, seq)`, applied once. The core's learned memory flows one way
(laptop → phone); a "remember this" said on the phone arrives as a fact.

## Errors

- No gateway / phone not answering: nothing happens, retry in a minute.
- A box that doesn't open: drop it, log it once, show "pairing needs renewing" after three in a row.
- A sync cut in the middle: nothing is applied until the whole reply opened; events are idempotent.
- Merge brake (`tooMuchGone`) applies here as for folder sync.

## Testing

- Laptop side: `phonelink` against a fake phone (same protocol, in-process), merge and event idempotence,
  wrong-key and replay cases. Core: `phone_events` into the timeline.
- Phone: brain loop and tools with a fake Claude; stays detection with recorded location traces.
- Real check (step 1): from Ben's laptop on the hotspot, confirm the gateway is the phone and a test listener on the
  phone answers on the port (Android hotspot clients reaching the phone is checked here, not assumed).
  **Result (2026-12-11, build 22):** with Ben's laptop on his phone's hotspot, the first pass logged
  `phone_probe {"status":"refused"}`: the phone answered at the gateway and refused the port because nothing listens
  there yet. So a hotspot client reaches the phone; the design stands (phone listens, laptop connects out).

## Build order

1. Laptop: `phonelink.mjs`, pairing QR in the panel, `phone_events` in the core, tests with a fake phone; then the
   real hotspot check.
2. Android app v1: character, chat (own brain), reminders + notifications, notes, sync, APK in CI.
3. Places: foreground service, stays, place names.
4. Later: voice on the phone, place-based nudges ("you got to the office").
