"""PC health: background sampling (psutil) and generic, app-agnostic detection rules.

The sampler runs in its own thread so the UI never stalls while processes are scanned.
The detector is pure: feed it snapshots and it returns alerts. Nothing here is specific
to any application – "important" simply means whatever you are working in right now.
"""
import os, queue, sys, threading, time
from dataclasses import dataclass, field

try:
    import psutil
except ImportError:          # JARVIS still runs; PC Health offers to install it
    psutil = None

INTERVAL = 5                 # seconds between samples
CPU_HIGH, CPU_HIGH_FOR = 85, 60          # % total, seconds sustained
RAM_HIGH, RAM_HIGH_FOR = 90, 60
HOG_CPU, HOG_FOR = 40, 120               # % of the whole CPU by one background app, seconds
HUNG_FOR = 10                            # seconds the foreground window is "Not responding"
DISK_LOW_PCT, DISK_LOW_GB = 10, 10
COOLDOWN = 30 * 60                       # same alert again after 30 min at the earliest

# Never offered for "End process": Windows itself would break.
PROTECTED = {'system', 'system idle process', 'idle', 'registry', 'smss.exe', 'csrss.exe', 'wininit.exe',
             'winlogon.exe', 'services.exe', 'lsass.exe', 'svchost.exe', 'dwm.exe', 'explorer.exe',
             'fontdrvhost.exe', 'memory compression', 'secure system', 'sihost.exe', 'ctfmon.exe',
             'audiodg.exe', 'spoolsv.exe', 'msmpeng.exe', 'python.exe', 'pythonw.exe', 'py.exe', 'pyw.exe',
             # JARVIS itself: the app, its core and helpers (closing one would close JARVIS)
             'jarvis.exe', 'jarvis-core.exe', 'roamies-node.exe', 'roamies-voice.exe', 'roamies-hands.exe'}


@dataclass
class AppUsage:
    name: str
    cpu: float          # % of the whole machine (0-100), summed over the app's processes
    rss: int            # bytes, summed
    pids: list = field(default_factory=list)


@dataclass
class Snapshot:
    ts: float
    cpu: float
    ram: float
    ram_used: int
    ram_total: int
    apps: list            # AppUsage, sorted by cpu desc
    disk_free: int = None
    disk_total: int = None


@dataclass
class Alert:
    kind: str             # cpu_high, ram_high, hog, hung, disk_low
    key: str              # cooldown key
    title: str
    message: str
    app: str = None       # process name the alert is about (for actions)
    actions: tuple = ()   # subset of ('lower', 'end', 'taskmgr', 'disk')


def fmt_bytes(n):
    if n is None: return '—'
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if n < 1024 or unit == 'TB':
            return f'{n:.0f} {unit}' if unit in ('B', 'KB', 'MB') else f'{n:.1f} {unit}'
        n /= 1024


def display(name):
    from titles import friendly_app
    return friendly_app(name)


class Sampler(threading.Thread):
    """Collects a Snapshot every INTERVAL seconds into a 1-slot queue (latest wins)."""

    def __init__(self, interval=INTERVAL, disk_path=None):
        super().__init__(daemon=True, name='jarvis-health')
        self.interval = interval; self.out = queue.Queue(maxsize=1); self.stop_event = threading.Event()
        self.procs = {}; self.cores = (psutil.cpu_count() or 1) if psutil else 1
        self.disk_path = disk_path or (os.environ.get('SystemDrive', 'C:') + '\\' if sys.platform == 'win32' else '/')
        self.disk = (None, None); self.disk_time = 0.0; self.error = None

    def sample(self):
        cpu = psutil.cpu_percent(None); vm = psutil.virtual_memory()
        apps = {}; alive = set()
        for p in psutil.process_iter(['name']):
            pid = p.pid
            if not pid: continue                    # pid 0 = System Idle Process
            alive.add(pid)
            proc = self.procs.setdefault(pid, p)
            try:
                c = proc.cpu_percent(None) / self.cores
                rss = proc.memory_info().rss
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
                continue
            name = (p.info.get('name') or '?').lower()
            a = apps.setdefault(name, AppUsage(name, 0.0, 0, []))
            a.cpu += c; a.rss += rss; a.pids.append(pid)
        for pid in list(self.procs):
            if pid not in alive: del self.procs[pid]
        now = time.time()
        if now - self.disk_time > 600:
            try:
                du = psutil.disk_usage(self.disk_path); self.disk = (du.free, du.total)
            except OSError: pass
            self.disk_time = now
        return Snapshot(now, cpu, vm.percent, vm.used, vm.total,
                        sorted(apps.values(), key=lambda a: -a.cpu), *self.disk)

    def run(self):
        if psutil is None: return
        psutil.cpu_percent(None)                   # prime the counters
        while not self.stop_event.wait(self.interval):
            try:
                snap = self.sample(); self.error = None
            except Exception as e:                  # keep running; surface the last error
                self.error = e; continue
            try: self.out.get_nowait()
            except queue.Empty: pass
            self.out.put(snap)

    def latest(self):
        try: return self.out.get_nowait()
        except queue.Empty: return None

    def stop(self): self.stop_event.set()


class Detector:
    """Turns snapshots into alerts. fg = foreground app name (what you are working in)."""

    def __init__(self, cooldown=COOLDOWN):
        self.cooldown = cooldown; self.last_alert = {}
        self.cpu_since = self.ram_since = self.hung_since = None; self.hog_since = {}

    def _ready(self, key, now):
        if now - self.last_alert.get(key, -1e18) < self.cooldown: return False
        self.last_alert[key] = now; return True

    def feed(self, snap, fg=None, active=True, hung=False, now=None):
        now = snap.ts if now is None else now; out = []
        others = [a for a in snap.apps if a.name != fg]
        top = others[:3]
        top_txt = ', '.join(f'{display(a.name)} {a.cpu:.0f}%' for a in top if a.cpu >= 1) or 'no single app stands out'

        # 1) The app you are using is not responding
        if hung and fg:
            self.hung_since = now if self.hung_since is None else self.hung_since
            if now - self.hung_since >= HUNG_FOR and self._ready('hung:' + fg, now):
                busy = others[0] if others and others[0].cpu >= 20 else None
                cause = f' {display(busy.name)} is using {busy.cpu:.0f}% CPU right now.' if busy else ''
                out.append(Alert('hung', 'hung:' + fg, f'{display(fg)} is not responding',
                                 f'{display(fg)} has not responded for {int(now - self.hung_since)} seconds.{cause}',
                                 busy.name if busy else None, ('lower', 'taskmgr') if busy else ('taskmgr',)))
        else:
            self.hung_since = None

        # 2) A background app is eating the CPU while you work in something else
        if active and fg:
            for a in others:
                if a.cpu >= HOG_CPU and a.name not in PROTECTED:
                    since = self.hog_since.setdefault(a.name, now)
                    if now - since >= HOG_FOR and self._ready('hog:' + a.name, now):
                        out.append(Alert('hog', 'hog:' + a.name, f'{display(a.name)} is slowing things down',
                                         f'{display(a.name)} has used about {a.cpu:.0f}% of the CPU for {int((now - since) // 60)} min '
                                         f'in the background while you work in {display(fg)}. If you do not need it right now, '
                                         'lower its priority or close it.', a.name, ('lower', 'end', 'taskmgr')))
            busy = {a.name for a in others if a.cpu >= HOG_CPU}
            self.hog_since = {k: v for k, v in self.hog_since.items() if k in busy}
        else:
            self.hog_since = {}

        # 3) The whole machine is overloaded
        if snap.cpu >= CPU_HIGH:
            self.cpu_since = now if self.cpu_since is None else self.cpu_since
            if now - self.cpu_since >= CPU_HIGH_FOR and not any(x.kind == 'hog' for x in out) and self._ready('cpu_high', now):
                culprit = top[0].name if top and top[0].cpu >= 15 else None
                out.append(Alert('cpu_high', 'cpu_high', f'CPU at {snap.cpu:.0f}%',
                                 f'The CPU has been above {CPU_HIGH}% for over a minute. Biggest users: {top_txt}.',
                                 culprit, ('lower', 'taskmgr') if culprit else ('taskmgr',)))
        else:
            self.cpu_since = None

        if snap.ram >= RAM_HIGH:
            self.ram_since = now if self.ram_since is None else self.ram_since
            if now - self.ram_since >= RAM_HIGH_FOR and self._ready('ram_high', now):
                by_ram = sorted(others, key=lambda a: -a.rss)[:3]
                txt = ', '.join(f'{display(a.name)} {fmt_bytes(a.rss)}' for a in by_ram)
                culprit = by_ram[0].name if by_ram and by_ram[0].name not in PROTECTED else None
                out.append(Alert('ram_high', 'ram_high', f'Memory at {snap.ram:.0f}%',
                                 f'Memory is almost full ({fmt_bytes(snap.ram_used)} of {fmt_bytes(snap.ram_total)}). '
                                 f'Biggest users: {txt}. Closing one of them will free memory and speed things up.',
                                 culprit, ('end', 'taskmgr') if culprit else ('taskmgr',)))
        else:
            self.ram_since = None

        # 4) Disk almost full
        if snap.disk_free is not None and snap.disk_total:
            pct = 100 * snap.disk_free / snap.disk_total
            if (pct < DISK_LOW_PCT or snap.disk_free < DISK_LOW_GB * 1024 ** 3) and self._ready('disk_low', now):
                out.append(Alert('disk_low', 'disk_low', 'System disk almost full',
                                 f'Only {fmt_bytes(snap.disk_free)} ({pct:.0f}%) free on the system drive. '
                                 'Windows and your apps slow down when the disk is nearly full.', None, ('disk',)))
        return out


def can_end(name):
    return bool(name) and name not in PROTECTED


def find_app(name):
    """The running app Ben or the JARVIS app meant, by exe ('creative cloud.exe'), exe without '.exe', or the friendly
    name it was shown as ('Creative Cloud'), any case. -> (exe, [pids]); ('name', []) when nothing matches."""
    want = str(name or '').strip().lower()
    if not want or psutil is None: return want, []
    stem = want[:-4] if want.endswith('.exe') else want
    by_exe = {}
    for p in psutil.process_iter(['name']):
        n = (p.info.get('name') or '').lower()
        if n: by_exe.setdefault(n, []).append(p.pid)
    for exe in (want, stem + '.exe', stem):
        if exe in by_exe: return exe, by_exe[exe]
    for exe, pids in by_exe.items():
        if display(exe).lower() == stem: return exe, pids
    return want, []


def pids_of(name):
    return find_app(name)[1]


def _each(name, fn):
    exe, pids = find_app(name)
    done = denied = 0
    for pid in pids:
        try: fn(psutil.Process(pid)); done += 1
        except psutil.NoSuchProcess: pass                                   # closed on its own meanwhile
        except (psutil.AccessDenied, PermissionError): denied += 1          # admin rights / a Windows service
        except (psutil.Error, OSError): denied += 1
    return exe, len(pids), done, denied


def lower_app(name):
    """Below-normal priority for every process of this app. -> {'exe', 'found', 'changed', 'denied'}."""
    exe, found, done, denied = _each(name, lambda p: p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if sys.platform == 'win32' else 10))
    return {'exe': exe, 'found': found, 'changed': done, 'denied': denied}


def lower_priority(name):
    """How many processes of this app got a lower priority."""
    return lower_app(name)['changed']


def close_app(name):
    """Ask every process of this app to close (unsaved work in it may be lost). -> {'exe', 'found', 'closed', 'denied'}."""
    exe = find_app(name)[0]
    if not can_end(exe): raise ValueError(f'{exe} is protected')
    exe, found, done, denied = _each(exe, lambda p: p.terminate())
    return {'exe': exe, 'found': found, 'closed': done, 'denied': denied}


def end_app(name):
    """How many processes of this app were asked to close."""
    return close_app(name)['closed']


NOT_ALLOWED = ("Windows didn't let JARVIS {verb} it: it runs with admin rights or as a Windows service. "
               "Quit it from its own icon, or in Task Manager.")


def _message(r, done, verb, ok):
    name = display(r['exe'])
    if not r['found']: return f"{name} isn't running (it may have closed on its own)."
    if not done: return f"{name} is running, but " + NOT_ALLOWED.format(verb=verb)
    if r['denied']: return f"{ok} {done} of {r['found']} {name} processes; " + NOT_ALLOWED.format(verb=verb).replace('it:', 'the rest:', 1)
    return f"{ok} {name} " + ('to close' if verb == 'close' else '') + f" ({done} process{'es' if done != 1 else ''}).".replace('  ', ' ')


def close_message(r):
    if r['found'] and r['closed'] and not r['denied']:
        return f"Asked {display(r['exe'])} to close ({r['closed']} process{'es' if r['closed'] != 1 else ''})."
    return _message(r, r['closed'], 'close', 'Closed')


def lower_message(r):
    if r['found'] and r['changed'] and not r['denied']:
        return f"Lowered the priority of {display(r['exe'])} ({r['changed']} process{'es' if r['changed'] != 1 else ''})."
    return _message(r, r['changed'], 'change', 'Lowered')
