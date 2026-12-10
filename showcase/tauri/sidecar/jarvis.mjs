// JARVIS core: Ben's own assistant program on this PC (Python, "JARVIS Pilot"). It records his day (which apps and
// windows), watches the computer's health, keeps a learned memory and moves files with a preview and Undo. It runs a
// local MCP server and writes where to find it to %LOCALAPPDATA%\JarvisPilot\link.json ({ url, notes, token }).
// This module links to it automatically: it keeps a "jarvis" MCP connection pointing at it (trusted, so its ordinary
// tools don't ask twice: JARVIS asks Ben itself before anything that changes something) and polls its notes, what
// JARVIS noticed on its own (high load, a reminder, a routine idea), so the character can say them.
import { createHash } from 'node:crypto';
import { spawn } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const NAME = 'jarvis';
/** JARVIS tools that JARVIS itself asks Ben about (its own Allow, showing exactly what will happen) before doing
 *  anything: the app doesn't ask again, so a yes is given once. */
export const SELF_ASKS = ['plan_files', 'create_routine', 'lower_priority', 'close_app'];
export const selfGated = (server, tool) => server === NAME && SELF_ASKS.includes(tool);
export const POLL_MS = 4000;          // linked: how often to ask for notes (localhost, tiny)
export const IDLE_MS = 15000;         // JARVIS not running: how often to look again
export const FRESH_MS = 120000;       // on (re)connect, only notes this recent are said; older ones are skipped
export const START_EVERY_MS = 60000;  // starting the core: at most this often (it takes a few seconds to come up)
export const WINDOWS = ['main', 'timeline', 'health', 'memory', 'comments', 'routines', 'tasks', 'habits', 'settings', 'chat'];

export function linkPath(env = process.env, platform = process.platform) {
  if (platform !== 'win32') return null;
  const base = env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local');
  return path.join(base, 'JarvisPilot', 'link.json');
}

export function corePath(env = process.env, platform = process.platform) {
  const f = linkPath(env, platform);
  return f ? path.join(path.dirname(f), 'core.json') : null;
}

/** How to start the core (written by it on every start): { python, script, cwd } from source, { exe, cwd, bundled }
 *  when it runs packaged inside this app, or null if it isn't installed. */
export function readCore(file, read = readFileSync, exists = existsSync) {
  if (!file) return null;
  try {
    const j = JSON.parse(String(read(file, 'utf8')));
    if (j.bundled === true) {
      if (!/^jarvis-core\.exe$/i.test(path.win32.basename(String(j.exe))) || !exists(j.exe)) return null;
      return { exe: String(j.exe), cwd: String(j.cwd || path.win32.dirname(j.exe)), bundled: true };
    }
    if (!/python[w]?(\.exe)?$/i.test(path.basename(String(j.python))) || !/\.py$/i.test(String(j.script))) return null;
    if (!exists(j.python) || !exists(j.script)) return null;
    return { python: String(j.python), script: String(j.script), cwd: String(j.cwd || path.dirname(j.script)) };
  } catch { return null; }
}

/** The core this app ships (one program, one installer): <app>/jarvis-core/jarvis-core.exe beside the sidecar
 *  folder, on Windows. Null elsewhere (a source checkout, macOS, Linux). */
export function bundledCorePath(base = import.meta.url, platform = process.platform) {
  if (platform !== 'win32') return null;
  try { return fileURLToPath(new URL('../jarvis-core/jarvis-core.exe', base)); } catch { return null; }
}

/** What to run to start the core: the packaged one when this app has it, else what core.json says. */
export function coreLaunch(bundled, c, exists = existsSync) {
  if (bundled && exists(bundled)) return { cmd: bundled, args: ['--startup'], cwd: path.win32.dirname(bundled), bundled: true };
  if (c?.exe) return { cmd: c.exe, args: ['--startup'], cwd: c.cwd, bundled: true };
  if (c?.python) return { cmd: c.python, args: [c.script, '--startup'], cwd: c.cwd, bundled: false };
  return null;
}

/** The running core (as core.json describes it) isn't the one this app ships: the old separate install. */
export function isOldCore(bundled, c, exists = existsSync) {
  if (!bundled || !exists(bundled) || !c) return false;
  return !(c.exe && path.win32.normalize(c.exe).toLowerCase() === path.win32.normalize(bundled).toLowerCase());
}

/** The link file's contents, or null when JARVIS isn't running (no file) or it's unreadable. */
export function readLink(file, read = readFileSync) {
  if (!file) return null;
  try {
    const j = JSON.parse(String(read(file, 'utf8')));
    const u = new URL(j.url);
    if (!/^(127\.0\.0\.1|localhost)$/.test(u.hostname) || u.protocol !== 'http:' || !j.token) return null;
    return { url: j.url, notes: j.notes || `${j.url}/notes`, token: String(j.token), version: j.version ?? '' };
  } catch { return null; }
}

export const linkKey = (link) => (link ? createHash('sha256').update(`${link.url}\0${link.token}`).digest('hex').slice(0, 16) : '');

/** One spoken nudge for a batch of notes: what the agent is told (the character then says it in its own words). */
export function noteMessage(notes, userName) {
  const lines = notes.map((n) => `- ${n.comment ? `(comment ${n.comment}) ` : ''}[${n.section}] ${n.title ? `${n.title}: ` : ''}${n.text}${n.hint ? ` (${n.hint})` : ''}`).join('\n');
  return `(System, not ${userName}: JARVIS, your own side that quietly watches ${userName}'s day and computer, noticed this. `
    + `Tell ${userName} in one or two short spoken sentences, in character, then stop. If it's something he already turned down in this `
    + `conversation, rate it not_useful (rate_comment) and don't bring it up or say you're holding off. If they ask for more or agree to something offered, `
    + `use the ${NAME} connection's tools (use_connection; they ask ${userName} in JARVIS before changing anything).)\n${lines}`;
}

/** What the agent should know while linked (a line for the system prompt). */
export function promptLine(userName) {
  return `JARVIS core: the "${NAME}" connection is ${userName}'s own assistant core on this PC. It knows what ${userName} worked on and when (get_timeline), `
    + `what they're doing now and whether that window is private (get_now), the PC's load and what slows it (get_pc_health), a learned memory about them `
    + `(recall, remember, forget) and can copy, move or sort files with an exact preview and Undo (find_places, list_folder, plan_files). Use it through `
    + `use_connection whenever a question is about their day, their habits, their computer or their files. Never look at, read or describe a window `
    + `get_now reports as private. What it noticed on its own reaches you as (System…) notes. When ${userName} reacts to one of those `
    + `("that helped", "not useful", "not now", or the like), record it with rate_comment (no yes needed): that is how JARVIS learns when to speak. `
    + `When he says one is not relevant ("not this one", "I don't need that routine"), rate that comment not_useful: that one thing `
    + `won't be offered again. Rate stop only when he asks to stop a whole kind ("stop suggesting routines"). Never remark on what he `
    + `turned down ("I won't remind you about that", "as you asked, I'm holding off"): that remark is noise. Just leave it.\n`;
}

/**
 * mcp: the createMcp() object. getConfig()/saveConfig(): Roamies' settings. deliver(notes): say them (returns false
 * to try again later, e.g. while busy). fetchImpl, file, now, setTimer: for tests.
 */
export function createJarvisLink({ mcp, getConfig, saveConfig, deliver, onAsk = async () => null, onInfo = () => {}, log = () => {}, fetchImpl = globalThis.fetch,
  file = linkPath(), core = corePath(), bundled = bundledCorePath(), read = readFileSync, exists = existsSync, spawnImpl = spawn, onChange = () => {},
  now = () => Date.now(), setTimer = setTimeout, clearTimer = clearTimeout } = {}) {
  let link = null, last = null, pending = [], timer = null, stopped = false, connecting = null, lastStart = 0, wasLinked = false;
  let quiet = false;
  const open = new Map();   // core asks showing here: id → AbortController (closed when the core drops the ask)
  let migrated = false, migrating = false;   // the old separate core: asked to quit once per run, then the shipped one starts

  function changed() { const l = !!link; if (l !== wasLinked) { wasLinked = l; onChange(l); } }

  /** Start the core (hidden, detached: it lives on its own). force: Ben asked, so don't wait out the pause. */
  function startCore(force = false) {
    const go = coreLaunch(bundled, readCore(core, read, exists), exists);
    if (!go || (!force && (stopped || now() - lastStart < START_EVERY_MS))) return false;
    lastStart = now();
    try {
      // --startup: the core comes up hidden (its window and tray step aside for this app) and stays quiet if already running
      const child = spawnImpl(go.cmd, go.args, { cwd: go.cwd, detached: true, windowsHide: true, stdio: 'ignore' });
      child.on?.('error', (e) => log('jarvis_start_error', { error: String(e?.message ?? e).slice(0, 160) }));
      child.unref?.(); log('jarvis_start', { bundled: go.bundled }); return true;
    } catch (e) { log('jarvis_start_error', { error: String(e?.message ?? e).slice(0, 160) }); return false; }
  }

  /** Ask the running core for something: open one of its windows, or quit. */
  async function command(name, data = {}) {
    const l = link ?? readLink(file, read);
    if (!l) return false;
    const r = await fetchImpl(`${l.url}/${name}`, { method: 'POST', headers: { Authorization: `Bearer ${l.token}`, 'Content-Type': 'application/json' },
      body: JSON.stringify(data), signal: AbortSignal.timeout(3000) });
    return r.ok;
  }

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

  async function ensureConnection(l) {
    const cfg = getConfig(), key = linkKey(l);
    const have = mcp.has(NAME);
    if (have && cfg.jarvisLink === key) return false;
    if (have) await mcp.remove(NAME);
    await mcp.add({ name: NAME, url: l.url, transport: 'http', secretHeaders: { Authorization: `Bearer ${l.token}` } });
    cfg.jarvisLink = key; cfg.mcpTrust = { ...(cfg.mcpTrust ?? {}), [NAME]: 'always' };
    saveConfig(); log('jarvis_link', { url: l.url });
    return true;
  }

  async function poll() {
    const l = readLink(file, read);
    if (!l) {
      if (link) log('jarvis_unlink', {});
      link = null; last = null; quiet = false; changed();
      if (getConfig().jarvisAutoStart !== false || migrating) startCore(migrating);
      migrating = false;
      return IDLE_MS;
    }
    // One program: the old separately installed core is still running – ask it to quit (once), then start the one
    // this app ships. Its data (memory, comments, settings, key) is the same folder, so nothing is lost.
    if (!migrated && isOldCore(bundled, readCore(core, read, exists), exists)) {
      migrated = true; migrating = true; log('jarvis_migrate', {});
      await command('quit').catch(() => false);
      link = null; last = null; changed();
      return 3000;
    }
    if (!link || linkKey(link) !== linkKey(l)) { link = l; last = null; }
    connecting ??= ensureConnection(l).catch((e) => log('jarvis_link_error', { error: String(e?.message ?? e).slice(0, 160) })).finally(() => { connecting = null; });
    const r = await fetchImpl(`${l.notes}?after=${last ?? 0}`, { headers: { Authorization: `Bearer ${l.token}` }, signal: AbortSignal.timeout(3000) });
    if (!r.ok) throw new Error(`notes ${r.status}`);
    const body = await r.json();
    quiet = body.quiet === true;                                         // Ben is in a do-not-disturb app (e.g. trading)
    changed();
    const fresh = (body.notes ?? []).filter((n) => last != null || now() - Number(n.ts) * 1000 < FRESH_MS);
    last = Number(body.last ?? last ?? 0);
    showAsks(Array.isArray(body.asks) ? body.asks : []);
    for (const n of fresh) if (n.section === 'INFO') onInfo(String(n.text ?? ''));   // a status line: said as it is
    pending.push(...fresh.filter((n) => n.section !== 'INFO'));
    if (pending.length && (await deliver(pending.slice())) !== false) pending = [];
    return POLL_MS;
  }

  /** One face: a question from the core (Allow/Deny, Install/Later) is asked here once, and the answer goes back. */
  function showAsks(asks) {
    const ids = new Set(asks.map((a) => String(a.id)));
    for (const [id, ctl] of open) if (!ids.has(id)) { open.delete(id); ctl.abort(); }   // expired or cancelled there
    for (const a of asks) {
      const id = String(a.id);
      if (open.has(id) || seen.has(id)) continue;
      const ctl = new AbortController(); open.set(id, ctl); seen.add(id);
      Promise.resolve(onAsk(a, ctl.signal))
        .then((yes) => { if (ctl.signal.aborted) return; open.delete(id); return command('answer', { id, yes: !!yes }); })
        .catch((e) => { open.delete(id); log('jarvis_ask_error', { error: String(e?.message ?? e).slice(0, 160) }); });
    }
  }
  const seen = new Set();

  function loop(wait = 0) {
    if (stopped) return;
    timer = setTimer(async () => {
      if (stopped) return;                                               // quitting: a tick already queued does nothing
      let next = IDLE_MS;
      try { next = await poll(); } catch (e) {
        log('jarvis_poll_error', { error: String(e?.message ?? e).slice(0, 160) });
        if (link) { link = null; last = null; quiet = false; changed(); }              // a stale link file (the core crashed): start it again
        if (getConfig().jarvisAutoStart !== false) startCore();
      }
      loop(next);
    }, wait);
  }

  return {
    start() { stopped = false; loop(0); },
    stop() { stopped = true; clearTimer(timer); },
    linked: () => !!link,
    /** An app from Ben's own do-not-disturb list (empty unless he fills it) is in front. Information only: interrupting
     *  him or taking the mouse is asked, not guessed. */
    quiet: () => !!link && quiet,
    status: () => ({ linked: !!link, quiet: !!link && quiet, version: link?.version ?? '', core: !!coreLaunch(bundled, readCore(core, read, exists), exists), starting: !link && now() - lastStart < START_EVERY_MS }),
    startCore, command, request,
    /** The update button: the core checks the JARVIS releases (this app's own updater is off in the JARVIS build). */
    checkUpdate: () => command('update').catch(() => false),
    /** Quit JARVIS (one app): stop watching first, so the core isn't started again on the way out, then quit it. */
    async quit() { stopped = true; clearTimer(timer); return command('quit').catch(() => false); },
    /** A panel or menu item: 'start', or one of WINDOWS to open. */
    async menu(id) {
      if (id === 'start') { startCore(true); onChange(!!link); return true; }
      if (!WINDOWS.includes(id)) return false;
      return command('open', { window: id }).catch(() => false);
    },
    poll,                      // for tests
    pending: () => pending.slice(),
  };
}
