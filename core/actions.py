"""JARVIS's hands: a small set of well-defined actions with risk tiers.

SAFE     – open things / bring a window forward / remind. Run directly when Ben asks, or by an
           approved routine.
CONFIRM  – change something that is running (lower priority, close) or open a URL suggested by
           the AI. Always need an explicit click.
Not offered at all: deleting files, typing or clicking for Ben, anything financial.
"""
import json, os, re, sqlite3, subprocess, sys, time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import titles

try:
    import psutil
except ImportError:
    psutil = None

SAFE, CONFIRM = 'safe', 'confirm'
RISK = {'open_app': SAFE, 'open_path': SAFE, 'focus_app': SAFE, 'remind': SAFE,
        'open_url': CONFIRM, 'lower_priority': CONFIRM, 'close_app': CONFIRM}
LABEL = {'open_app': 'Open', 'open_path': 'Open', 'focus_app': 'Bring to front', 'remind': 'Remind me',
         'open_url': 'Open website', 'lower_priority': 'Lower priority of', 'close_app': 'Close'}


class ActionError(Exception): pass


def describe(a):
    t = a.get('type')
    if t in ('open_app', 'focus_app', 'lower_priority', 'close_app'): return f"{LABEL[t]} {titles.friendly_app(a.get('app', ''))}"
    if t == 'open_path': return f"Open {Path(a.get('path', '')).name or a.get('path', '')}"
    if t == 'open_url': return f"Open {a.get('url', '')}"
    if t == 'remind': return f"Reminder in {a.get('minutes')} min: {a.get('text', '')}"
    return t or '?'


def schema(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS actions_log (id INTEGER PRIMARY KEY, ts TEXT NOT NULL, source TEXT NOT NULL,
            action TEXT NOT NULL, ok INTEGER NOT NULL, result TEXT);
        CREATE TABLE IF NOT EXISTS reminders (id INTEGER PRIMARY KEY, due TEXT NOT NULL, text TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS launchers (app TEXT PRIMARY KEY, path TEXT NOT NULL);'''); db.commit()


# ---------- finding apps ----------
def start_menu_dirs():
    out = []
    for env in ('ProgramData', 'APPDATA'):
        base = os.environ.get(env)
        if base: out.append(Path(base) / 'Microsoft/Windows/Start Menu/Programs')
    return [d for d in out if d.is_dir()]


def _norm(s):
    return re.sub(r'[^a-z0-9֐-׿]+', ' ', (s or '').lower()).strip()


class AppIndex:
    """Knows where apps are: paths learned from activity (launchers table) + Start Menu shortcuts."""

    def __init__(self, db_path, menu_dirs=None):
        self.db_path = db_path; self.menu_dirs = menu_dirs; self._menu = None; self._menu_time = 0

    def learned(self):
        with closing(sqlite3.connect(self.db_path, timeout=10)) as db:
            schema(db)
            return {a: p for a, p in db.execute('SELECT app, path FROM launchers')}

    def learn(self, app, path):
        """Remember an executable's full path (called when JARVIS sees the app in use)."""
        if not app or not path or not path.lower().endswith('.exe'): return
        with closing(sqlite3.connect(self.db_path, timeout=10)) as db:
            schema(db); db.execute('INSERT OR REPLACE INTO launchers VALUES (?,?)', (app.lower(), path)); db.commit()

    def menu(self):
        if self._menu is None or time.monotonic() - self._menu_time > 600:
            items = {}
            for d in (self.menu_dirs if self.menu_dirs is not None else start_menu_dirs()):
                for p in d.rglob('*.lnk'):
                    name = p.stem
                    if re.search(r'uninstall|readme|help|website|documentation|release notes', name, re.I): continue
                    items.setdefault(name, str(p))
            self._menu = items; self._menu_time = time.monotonic()
        return self._menu

    def resolve(self, query):
        """('exe'|'shortcut', path, display) for 'excel', 'ninjatrader.exe', 'VS Code', ... or None."""
        q = _norm(query).removesuffix(' exe')
        if not q: return None
        learned = self.learned()
        for app, path in learned.items():                         # exact exe / friendly name
            if q in (_norm(app).removesuffix(' exe'), _norm(titles.friendly_app(app))) and Path(path).is_file():
                return 'exe', path, titles.friendly_app(app)
        menu = self.menu()
        for name, path in menu.items():
            if _norm(name) == q: return 'shortcut', path, name
        for app, path in learned.items():                         # partial matches
            if (q in _norm(titles.friendly_app(app)) or q in _norm(app)) and Path(path).is_file():
                return 'exe', path, titles.friendly_app(app)
        best = sorted((n for n in menu if q in _norm(n)), key=len)
        if best: return 'shortcut', menu[best[0]], best[0]
        return None

    def known_apps(self):
        """Apps JARVIS can open, for pickers: [(display, exe_or_shortcut_name)]."""
        out = [(titles.friendly_app(a), a) for a, p in self.learned().items() if Path(p).is_file()]
        return sorted(out, key=lambda x: x[0].lower())


def is_running(exe):
    if not psutil or not exe: return False
    exe = exe.lower()
    try: return any((p.info.get('name') or '').lower() == exe for p in psutil.process_iter(['name']))
    except Exception: return False


# ---------- doing things ----------
class Executor:
    def __init__(self, index, db_path, platform=sys.platform):
        self.index = index; self.db_path = db_path; self.platform = platform

    def log(self, source, action, ok, result):
        with closing(sqlite3.connect(self.db_path, timeout=10)) as db:
            schema(db)
            db.execute('INSERT INTO actions_log(ts, source, action, ok, result) VALUES (?,?,?,?,?)',
                       (datetime.now(timezone.utc).isoformat(), source, json.dumps(action, ensure_ascii=False), int(ok), result))
            db.commit()

    def run(self, action, source='chat', confirmed=False):
        """Execute one action. CONFIRM actions need confirmed=True. Returns a short result text."""
        t = action.get('type')
        if t not in RISK: raise ActionError(f'Unknown action {t!r}.')
        if RISK[t] == CONFIRM and not confirmed: raise ActionError('This action needs your confirmation.')
        try:
            result = getattr(self, '_' + t)(action)
            self.log(source, action, True, result); return result
        except ActionError as e:
            self.log(source, action, False, str(e)); raise
        except Exception as e:
            self.log(source, action, False, f'{type(e).__name__}: {e}'); raise ActionError(f'{describe(action)} failed ({type(e).__name__}).') from None

    def _start(self, target):
        if self.platform != 'win32': raise ActionError('Opening things works on Windows only.')
        os.startfile(target)

    def _open_app(self, a):
        found = self.index.resolve(a.get('app', ''))
        if not found: raise ActionError(f"I don't know where {a.get('app')} is installed yet. Open it once yourself and I will remember it.")
        kind, path, name = found
        exe = Path(path).name.lower() if kind == 'exe' else None
        if exe and is_running(exe) and not a.get('new_window'):
            return f'{name} is already open.'
        if kind == 'exe' and self.platform == 'win32':
            subprocess.Popen([path], cwd=str(Path(path).parent))
        else:
            self._start(path)
        return f'Opened {name}.'

    def _open_path(self, a):
        p = Path(os.path.expandvars(os.path.expanduser(a.get('path', ''))))
        if not p.exists(): raise ActionError(f'{p} does not exist.')
        if p.suffix.lower() in ('.exe', '.bat', '.cmd', '.ps1', '.vbs', '.js', '.msi', '.scr', '.lnk'):
            raise ActionError('For programs use "open app"; I do not run scripts or installers.')
        self._start(str(p)); return f'Opened {p.name or p}.'

    def _open_url(self, a):
        url = a.get('url', '')
        if not re.match(r'^https?://[^\s]+$', url): raise ActionError('Only http(s) web addresses can be opened.')
        self._start(url); return f'Opened {url}.'

    def _focus_app(self, a):
        found = self.index.resolve(a.get('app', ''))
        exe = Path(found[1]).name.lower() if found and found[0] == 'exe' else (a.get('app', '').lower() if a.get('app', '').lower().endswith('.exe') else None)
        if not exe or not is_running(exe): return self._open_app(a)
        if self.platform != 'win32': raise ActionError('Windows only.')
        if focus_process_window(exe): return f'Brought {titles.friendly_app(exe)} to the front.'
        return f'{titles.friendly_app(exe)} is open; Windows did not let me bring it forward (check the taskbar).'

    def _remind(self, a):
        minutes = float(a.get('minutes', 0)); text = str(a.get('text', '')).strip()[:300]
        if not text or not 0 < minutes <= 7 * 24 * 60: raise ActionError('A reminder needs a text and 1 minute to 7 days.')
        due = datetime.now(timezone.utc).timestamp() + minutes * 60
        with closing(sqlite3.connect(self.db_path, timeout=10)) as db:
            schema(db); db.execute('INSERT INTO reminders(due, text) VALUES (?,?)', (datetime.fromtimestamp(due, timezone.utc).isoformat(), text)); db.commit()
        return f"Reminder set for {datetime.fromtimestamp(due).astimezone():%H:%M}: {text}"

    def _lower_priority(self, a):
        import health
        r = health.lower_app(a.get('app', ''))
        if not r['changed']: raise ActionError(health.lower_message(r))
        return health.lower_message(r)

    def _close_app(self, a):
        import health
        app = a.get('app', '')
        exe = health.find_app(app)[0]
        if not health.can_end(exe): raise ActionError(f'{exe} is part of Windows or JARVIS and cannot be closed from here.')
        r = health.close_app(exe)
        if not r['closed']: raise ActionError(health.close_message(r))
        return health.close_message(r)

def due_reminders(db_path, now=None):
    now = now or datetime.now(timezone.utc)
    with closing(sqlite3.connect(db_path, timeout=10)) as db:
        schema(db)
        rows = db.execute('SELECT id, text FROM reminders WHERE done=0 AND due<=? ORDER BY due', (now.isoformat(),)).fetchall()
        db.executemany('UPDATE reminders SET done=1 WHERE id=?', [(i,) for i, _ in rows]); db.commit()
    return [t for _, t in rows]


# ---------- Windows: bring a process window forward ----------
def focus_process_window(exe):
    """Best effort: Windows only lets the foreground app hand focus to others, so this can fail."""
    import ctypes
    from ctypes import wintypes as W
    user = ctypes.WinDLL('user32', use_last_error=True)
    pids = {p.pid for p in psutil.process_iter(['name']) if (p.info.get('name') or '').lower() == exe} if psutil else set()
    found = []
    PROC = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    def cb(hwnd, _):
        if user.IsWindowVisible(hwnd) and user.GetWindowTextLengthW(hwnd) > 0:
            pid = W.DWORD(); user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value in pids: found.append(hwnd)
        return True
    user.EnumWindows(PROC(cb), 0)
    if not found: return False
    hwnd = found[0]
    if user.IsIconic(hwnd): user.ShowWindow(hwnd, 9)        # SW_RESTORE
    return bool(user.SetForegroundWindow(hwnd))
