"""JARVIS Pilot: opt-in, local Windows activity journal and suggestions."""
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone, timedelta
from pathlib import Path
import json, logging, os, sqlite3, sys, subprocess, threading, time, traceback
from logging.handlers import RotatingFileHandler
from habits import learn, minute
from tray import Tray
import theme
from theme import BG, CARD, FIELD, TEXT, MUTED, ACCENT, OK, WARN, FONT
from ui_helpers import install_edit_support
from ai_ui import AIPanel
from version import VERSION
import titles, sessions, health, assistant, context, chat_server, screen, actions, routines, files
import memory as memmod
import orb as orbmod
import mcp_server, app_update, comments, bundle, phone
import queue
import ai_engine as eng
import webbrowser
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'JarvisPilot'
POLL = 5
IDLE_LIMIT = 300
MAX_TICK_ERRORS = 3
DEFAULT_QUIET = ''
log = logging.getLogger('jarvis')

# Stored: foreground app names, filtered window titles, active time. Never keystrokes, screenshots or URLs.
IGNORED = {'explorer.exe', 'searchhost.exe', 'startmenuexperiencehost.exe',
           'shellexperiencehost.exe', 'lockapp.exe', 'logonui.exe', 'textinputhost.exe',
           'applicationframehost.exe', 'systemsettings.exe', 'credentialuibroker.exe',
           'keepass.exe', 'keepassxc.exe', '1password.exe', 'bitwarden.exe',
           'python.exe', 'pythonw.exe', 'py.exe', 'pyw.exe', 'cmd.exe', 'windowsterminal.exe', 'jarvis-core.exe'}

def now_utc(): return datetime.now(timezone.utc)
def fmt_min(m): return f'{int(m)//60:02d}:{int(m)%60:02d}'
def fmt_dur(sec):
    h, m = divmod(int(sec) // 60, 60)
    return f'{h}h {m:02d}m' if h else f'{m}m'
def app_list(text): return set(x.strip().lower() for x in (text or '').split(',') if x.strip())

CHAT_TITLE = 'Ask JARVIS'          # our own chat window (Edge app window) – never tracked as Ben's work

class SettingsDB:
    """Settings access for background threads (own SQLite connection per call)."""
    def __init__(self,path): self.path=path
    def get(self,k,default=''):
        with sqlite3.connect(self.path,timeout=10) as db:
            r=db.execute('SELECT value FROM settings WHERE key=?',(k,)).fetchone()
        return r[0] if r else default
    def put(self,k,v):
        with sqlite3.connect(self.path,timeout=10) as db:
            db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',(k,str(v)))

def find_edge():
    """Path of msedge.exe (installed on every Windows 10/11), or None."""
    if sys.platform!='win32': return None
    try:
        import winreg
        for root in (winreg.HKEY_LOCAL_MACHINE,winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(root,r'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe') as k:
                    path=winreg.QueryValue(k,None)
                    if path and Path(path).is_file(): return path
            except OSError: pass
    except ImportError: pass
    for base in (os.environ.get('ProgramFiles(x86)'),os.environ.get('ProgramFiles'),os.environ.get('LOCALAPPDATA')):
        if base and (Path(base)/'Microsoft/Edge/Application/msedge.exe').is_file(): return str(Path(base)/'Microsoft/Edge/Application/msedge.exe')
    return None

def setup_logging():
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        h = RotatingFileHandler(DATA / 'jarvis.log', maxBytes=500_000, backupCount=2, encoding='utf-8')
        h.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
        log.addHandler(h); log.setLevel(logging.INFO)
    except OSError:
        pass

class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=10)
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS activity (id INTEGER PRIMARY KEY, ts TEXT NOT NULL, app TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS usage (day TEXT NOT NULL, app TEXT NOT NULL, seconds INTEGER NOT NULL, PRIMARY KEY(day,app));
        CREATE TABLE IF NOT EXISTS first_focus (day TEXT NOT NULL, app TEXT NOT NULL, minute INTEGER NOT NULL, PRIMARY KEY(day,app));
        CREATE TABLE IF NOT EXISTS suggestions (key TEXT PRIMARY KEY, day TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS launchers (app TEXT PRIMARY KEY, path TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS feedback (key TEXT NOT NULL, ts TEXT NOT NULL, useful INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS bookmarks (id INTEGER PRIMARY KEY, note TEXT NOT NULL, app TEXT, ts TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS focus (id INTEGER PRIMARY KEY, start TEXT NOT NULL, end TEXT NOT NULL, app TEXT NOT NULL, title TEXT NOT NULL, seconds INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS focus_end ON focus(end);
        CREATE TABLE IF NOT EXISTS health (ts TEXT PRIMARY KEY, cpu REAL NOT NULL, ram REAL NOT NULL, top_app TEXT, top_cpu REAL);
        CREATE TABLE IF NOT EXISTS health_alerts (id INTEGER PRIMARY KEY, ts TEXT NOT NULL, kind TEXT NOT NULL, app TEXT, title TEXT NOT NULL, message TEXT NOT NULL);
        ''')
        self.db.commit()
    def get(self,k,default=''):
        r=self.db.execute('SELECT value FROM settings WHERE key=?',(k,)).fetchone()
        return r[0] if r else default
    def put(self,k,v):
        self.db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',(k,str(v))); self.db.commit()
    def activation(self,dt,app):
        self.db.execute('INSERT INTO activity(ts,app) VALUES (?,?)',(dt.isoformat(),app))
        self.db.commit()
    def add_usage(self,dt,app,seconds):
        self.db.execute('INSERT INTO usage VALUES (?,?,?) ON CONFLICT(day,app) DO UPDATE SET seconds=seconds+excluded.seconds', (dt.astimezone().date().isoformat(),app,seconds)); self.db.commit()
    def last_app(self):
        r=self.db.execute('SELECT app FROM activity ORDER BY id DESC LIMIT 1').fetchone()
        return r[0] if r else None
    def recent(self,limit=30):
        return self.db.execute('SELECT ts,app FROM activity ORDER BY id DESC LIMIT ?',(limit,)).fetchall()
    def today_usage(self,limit=8):
        return self.db.execute('SELECT app,seconds FROM usage WHERE day=? ORDER BY seconds DESC LIMIT ?',(datetime.now().date().isoformat(),limit)).fetchall()
    def events(self,dt):
        rows=self.db.execute('SELECT ts,app FROM activity WHERE ts>=? ORDER BY id',((dt-timedelta(days=31)).isoformat(),)).fetchall()
        return [(datetime.fromisoformat(t),a) for t,a in rows]
    def last_event(self):
        r=self.db.execute('SELECT ts,app FROM activity ORDER BY id DESC LIMIT 1').fetchone()
        return (datetime.fromisoformat(r[0]),r[1]) if r else None
    def seen_today(self,app,dt):
        start=dt.astimezone().replace(hour=0,minute=0,second=0,microsecond=0).astimezone(timezone.utc)
        return self.db.execute('SELECT 1 FROM activity WHERE app=? AND ts>=? LIMIT 1',(app,start.isoformat())).fetchone() is not None
    def feedback(self,key,useful,dt):
        self.db.execute('INSERT INTO feedback VALUES (?,?,?)',(key,dt.isoformat(),int(useful))); self.db.commit()
    def muted(self,key,dt):
        rows=self.db.execute('SELECT useful FROM feedback WHERE key=? AND ts>=? ORDER BY ts DESC LIMIT 2',(key,(dt-timedelta(days=7)).isoformat())).fetchall()
        return len(rows)==2 and all(not r[0] for r in rows)
    def save_task(self,note,app):
        self.db.execute('INSERT INTO bookmarks(note,app,ts) VALUES (?,?,?)',(note,app,now_utc().isoformat())); self.db.commit()
    def tasks(self):
        return self.db.execute('SELECT id,note,app FROM bookmarks ORDER BY id DESC').fetchall()
    def finish_task(self,i):
        self.db.execute('DELETE FROM bookmarks WHERE id=?',(i,)); self.db.commit()
    def suggested(self,key,day):
        return self.db.execute('SELECT 1 FROM suggestions WHERE key=? AND day=?',(key,day)).fetchone() is not None
    def mark(self,key,day):
        self.db.execute('INSERT OR REPLACE INTO suggestions VALUES (?,?)',(key,day)); self.db.commit()
    def register(self,app,path):
        self.db.execute('INSERT OR REPLACE INTO launchers VALUES (?,?)',(app,path)); self.db.commit()
    def launcher(self,app):
        r=self.db.execute('SELECT path FROM launchers WHERE app=?',(app,)).fetchone()
        return r[0] if r else None
    # Focus spans: one row per continuous (app, title) stretch.
    def start_span(self,dt,app,title):
        i=self.db.execute('INSERT INTO focus(start,end,app,title,seconds) VALUES (?,?,?,?,0)',(dt.isoformat(),dt.isoformat(),app,title)).lastrowid
        self.db.commit(); return i
    def extend_span(self,i,dt,seconds):
        self.db.execute('UPDATE focus SET end=?, seconds=seconds+? WHERE id=?',(dt.isoformat(),int(seconds),i)); self.db.commit()
    def spans(self,since,until=None):
        q='SELECT start,end,app,title,seconds FROM focus WHERE end>=?'+(' AND start<?' if until else '')+' ORDER BY start'
        args=(since.isoformat(),)+((until.isoformat(),) if until else ())
        return [(datetime.fromisoformat(a),datetime.fromisoformat(b),c,d,e) for a,b,c,d,e in self.db.execute(q,args)]
    def delete_spans(self,start,end):
        self.db.execute('DELETE FROM focus WHERE start>=? AND start<=?',(start.isoformat(),end.isoformat())); self.db.commit()
    def add_health(self,dt,cpu,ram,top_app,top_cpu):
        self.db.execute('INSERT OR REPLACE INTO health VALUES (?,?,?,?,?)',(dt.isoformat(),cpu,ram,top_app,top_cpu)); self.db.commit()
    def health_since(self,since):
        return self.db.execute('SELECT ts,cpu,ram,top_app,top_cpu FROM health WHERE ts>=? ORDER BY ts',(since.isoformat(),)).fetchall()
    def add_alert(self,dt,a):
        self.db.execute('INSERT INTO health_alerts(ts,kind,app,title,message) VALUES (?,?,?,?,?)',(dt.isoformat(),a.kind,a.app,a.title,a.message)); self.db.commit()
    def alerts(self,limit=30):
        return self.db.execute('SELECT ts,kind,app,title,message FROM health_alerts ORDER BY id DESC LIMIT ?',(limit,)).fetchall()
    def prune(self):
        cutoff=(now_utc()-timedelta(days=30)).isoformat()
        day=(datetime.now().date()-timedelta(days=30)).isoformat()
        self.db.execute('DELETE FROM activity WHERE ts<?',(cutoff,))
        for table in ('usage','first_focus','suggestions'):
            self.db.execute(f'DELETE FROM {table} WHERE day<?',(day,))
        self.db.execute('DELETE FROM feedback WHERE ts<?',(cutoff,))
        self.db.execute('DELETE FROM focus WHERE end<?',(cutoff,))
        self.db.execute('DELETE FROM health WHERE ts<?',((now_utc()-timedelta(days=7)).isoformat(),))
        self.db.execute('DELETE FROM health_alerts WHERE ts<?',(cutoff,))
        self.db.commit()
    def clear(self):
        for table in ('activity','usage','first_focus','suggestions','feedback','bookmarks','focus'):
            self.db.execute(f'DELETE FROM {table}')
        self.db.commit()
        self.db.execute('VACUUM')

if sys.platform=='win32':
    user=ctypes.WinDLL('user32',use_last_error=True)
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    user.GetForegroundWindow.restype=wintypes.HWND
    user.GetWindowThreadProcessId.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
    user.GetWindowThreadProcessId.restype=wintypes.DWORD
    kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
    kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes=[wintypes.HANDLE,wintypes.DWORD,wintypes.LPWSTR,ctypes.POINTER(wintypes.DWORD)]
    kernel.QueryFullProcessImageNameW.restype=wintypes.BOOL
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    kernel.CloseHandle.restype=wintypes.BOOL
    kernel.GetTickCount.restype=wintypes.DWORD
    kernel.CreateMutexW.argtypes=[ctypes.c_void_p,wintypes.BOOL,wintypes.LPCWSTR]
    kernel.CreateMutexW.restype=wintypes.HANDLE
    user.GetWindowTextLengthW.argtypes=[wintypes.HWND]; user.GetWindowTextLengthW.restype=ctypes.c_int
    user.GetWindowTextW.argtypes=[wintypes.HWND,wintypes.LPWSTR,ctypes.c_int]; user.GetWindowTextW.restype=ctypes.c_int
    user.IsWindow.argtypes=[wintypes.HWND]; user.IsWindow.restype=wintypes.BOOL
    user.IsHungAppWindow.argtypes=[wintypes.HWND]; user.IsHungAppWindow.restype=wintypes.BOOL
    class LASTINPUTINFO(ctypes.Structure):
        _fields_=[('cbSize',wintypes.UINT),('dwTime',wintypes.DWORD)]
    user.GetLastInputInfo.argtypes=[ctypes.POINTER(LASTINPUTINFO)]
    user.GetLastInputInfo.restype=wintypes.BOOL

def window_title(hwnd):
    length=user.GetWindowTextLengthW(hwnd)
    if length<=0: return ''
    buf=ctypes.create_unicode_buffer(min(length,1024)+1); user.GetWindowTextW(hwnd,buf,len(buf)); return buf.value

def foreground_window():
    """(executable name, window title, hwnd) of the foreground window; (None, '', None) for none or our own windows."""
    if sys.platform!='win32': return None,'',None
    hwnd=user.GetForegroundWindow()
    if not hwnd: return None,'',None
    pid=wintypes.DWORD()
    user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
    if pid.value==os.getpid(): return None,'',None
    h=kernel.OpenProcess(0x1000,False,pid.value)
    if not h: return None,'',None
    name=None
    try:
        buf=ctypes.create_unicode_buffer(32768); n=wintypes.DWORD(len(buf))
        if kernel.QueryFullProcessImageNameW(h,0,buf,ctypes.byref(n)):
            name=Path(buf.value).name.lower(); foreground_window.path=buf.value
    finally: kernel.CloseHandle(h)
    if not name: return None,'',None
    return name,window_title(hwnd),hwnd

foreground_window.path=None

def foreground_raw():
    return foreground_window()[0]

def foreground():
    name=foreground_raw()
    return None if name in IGNORED else name

def idle_seconds():
    li=LASTINPUTINFO(); li.cbSize=ctypes.sizeof(li)
    if not user.GetLastInputInfo(ctypes.byref(li)): return IDLE_LIMIT
    return ((kernel.GetTickCount()-li.dwTime)&0xffffffff)/1000

def startup_link():
    return Path(os.environ['APPDATA'])/'Microsoft/Windows/Start Menu/Programs/Startup/JARVIS Pilot.lnk'

def startup_set(enabled):
    link=startup_link()
    if not enabled:
        link.unlink(missing_ok=True); return
    link.parent.mkdir(parents=True,exist_ok=True)
    exe=Path(sys.executable)
    if exe.with_name('pythonw.exe').is_file(): exe=exe.with_name('pythonw.exe')
    env=os.environ.copy()
    env.update(JARVIS_LINK=str(link),JARVIS_EXE=str(exe),JARVIS_SCRIPT=str(ROOT/'jarvis.py'),JARVIS_DIR=str(ROOT))
    cmd="$ErrorActionPreference='Stop'; $w=New-Object -ComObject WScript.Shell; $s=$w.CreateShortcut($env:JARVIS_LINK); $s.TargetPath=$env:JARVIS_EXE; $s.Arguments='\"'+$env:JARVIS_SCRIPT+'\" --startup'; $s.WorkingDirectory=$env:JARVIS_DIR; $s.Save()"
    subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',cmd],env=env,check=True,timeout=15,creationflags=0x08000000,capture_output=True)
    if not link.exists(): raise RuntimeError('Startup shortcut was not created.')


class Hands:
    """What Ask JARVIS may do. Runs on the chat server's threads: only OS calls and own DB connections."""
    def __init__(self,app): self.app=app
    def run(self,action): return self.app.executor.run(action,source='chat')            # SAFE only; CONFIRM raises
    def describe(self,action): return actions.describe(action)
    def validate_routine(self,r): return routines.validate(r)
    def describe_routine(self,r): return routines.describe(r)
    def apps(self,query=''):
        q=query.lower(); known=[{'name':d,'exe':e} for d,e in self.app.index.known_apps() if q in d.lower() or q in e]
        menu=[n for n in self.app.index.menu() if q in n.lower()][:30] if q else []
        return {'learned_apps':known[:60],'start_menu':menu}
    def routines_info(self):
        return {'routines':[{'name':r['name'],'when':routines.describe_trigger(r['trigger']),'actions':[actions.describe(a) for a in r['actions']],'enabled':r.get('enabled')} for r in self.app.routines.all()],
                'ideas':[{'why':p['why'],'routine':routines.describe(routines.validate(dict(p['routine'])))} for p in self.app.routines.proposals(self.app.learned,self.app.can_open)[:5]]}
    # files
    def places(self): return files.places()
    def summarize(self,path,recursive=True):
        if files.is_forbidden(path,[DATA]): raise files.FileError('That is a protected location.')
        return files.summarize(path,recursive)
    def plan_files(self,spec): return files.plan(spec,extra_forbidden=[DATA])
    def preview_lines(self,plan): return files.preview_lines(plan)
    def recent_jobs(self): return [{'when':j['when'],'status':j['status'],'kind':j['kind'],'spec':{k:v for k,v in j['spec'].items()}} for j in self.app.jobs.recent(8)]
    def job_state(self,jid):
        j=self.app.jobs.get(jid); return j.state() if j else None
    def undo(self,jid): return self.app.jobs.undo(jid).id
    def perform(self,kind,data):
        if kind=='files':
            job=self.app.jobs.start(data); log.info('File job %s started: %s',job.id,data['preview']['action'])
            return {'result':'Started: '+data['preview']['action'],'job':job.id}
        if kind=='routine':
            self.app.routines.save(data); return 'Routine created: '+routines.describe(routines.validate(dict(data)))
        return self.app.executor.run(data,source='chat',confirmed=True)


class UsageBars(tk.Canvas):
    """Today's active time per app as horizontal bars."""
    def __init__(self, parent):
        super().__init__(parent, bg=CARD, highlightthickness=0, borderwidth=0, height=theme.px(parent, 190))
        self.rows=[]; self.bind('<Configure>', lambda e: self.draw())
    def set(self, rows):
        if rows!=self.rows: self.rows=list(rows); self.draw()
    def draw(self):
        self.delete('all'); w=max(self.winfo_width(),200); s=theme.scale(self); row=int(23*s); pad=int(4*s)
        if not self.rows:
            self.create_text(pad,int(12*s),text='No active time recorded yet today.',fill=MUTED,anchor='w',font=(FONT,10)); return
        top=max(sec for _,sec in self.rows) or 1; name_w=int(150*s); time_w=int(64*s)
        bar_w=max(20,w-name_w-time_w-3*pad)
        for i,(app,sec) in enumerate(self.rows):
            y=pad+i*row; mid=y+row//2
            self.create_text(pad,mid,text=app.removesuffix('.exe')[:20],fill=TEXT,anchor='w',font=(FONT,10))
            x0=name_w; length=max(int(3*s),int(bar_w*sec/top))
            self.create_rectangle(x0,y+int(6*s),x0+bar_w,y+row-int(6*s),fill=FIELD,outline='')
            self.create_rectangle(x0,y+int(6*s),x0+length,y+row-int(6*s),fill=ACCENT if i==0 else '#2f8fa0',outline='')
            self.create_text(w-pad,mid,text=fmt_dur(sec),fill=MUTED,anchor='e',font=(FONT,10))


class App:
    def __init__(self, root, store):
        self.root=root; self.store=store; self.tray=None; self._windows={}
        # The JARVIS app starts this core and is its face: wait for it before showing the core's own (tray, orb, bubbles)
        self.face_wait_until=time.time()+self.FACE_GRACE if bundle.FROZEN else 0.0; self.link_tick=time.time()
        self.enabled=store.get('enabled')=='1'; self.previous=store.last_event() if self.enabled else None
        self.last=None; self.last_time=None; self.suggestion=None; self.popup=None; self.suggestions_on=store.get('suggestions','1')=='1'
        self.excluded=app_list(store.get('excluded'))
        self.quiet=app_list(store.get('quiet_apps',DEFAULT_QUIET))
        self.last_prune=datetime.now().date(); self.tick_errors=0
        self.record_titles=store.get('record_titles','1')=='1'
        self.blocked=titles.blocked_list(store.get('title_block',','.join(titles.DEFAULT_BLOCKED)))
        self.span=None; self.span_time=None; self.session_time=-1e9
        self.private_markers=titles.blocked_list(store.get('private_markers',','.join(titles.PRIVATE_MARKERS)))
        self.private_windows=set(); self.private_until=0.0
        self.health_on=store.get('health_alerts','1')=='1'; self.snap=None; self.detector=health.Detector(); self.health_acc=[]; self.health_minute=None
        self.sampler=health.Sampler() if health.psutil else None
        self.current_title=''; self.last_work_hwnd=None; self.chat=None
        db=DATA/'memory.sqlite3'
        self.index=actions.AppIndex(db); self.executor=actions.Executor(self.index,db); self.routines=routines.Routines(db)
        self.jobs=files.Jobs(db,DATA)
        self.memory=memmod.Memory(db); self.engine=None; self.ctx=None
        self.comments=comments.Comments(db,on_rate=lambda c,r:self.ui_queue.put(lambda:self.comment_rated(c,r)))
        self.learning=False; self.learn_check=-1e9; self.learn_retry=0.0; self.learn_news=None; self.learn_asked=False
        self.learned_paths=set(self.index.learned()); self.startup_pending=True; self.proposal_snooze={}; self.proposal_time=-1e9   # private browser windows; manual private mode (monotonic deadline)
        self.learned={'routines':[],'sequences':[],'lapses':[]}; self.learn_time=-1e9; self.last_offer=-1e9; self.current_key=None; self.focus_since=None; self.was_idle=False
        theme.apply_theme(root); install_edit_support(root)
        root.report_callback_exception=self.callback_error
        root.title(f'JARVIS / Pilot {VERSION}'); theme.fit_window(root,940,700)
        root.protocol('WM_DELETE_WINDOW',self.hide)
        self.build()
        try:
            self.tray=Tray(root,ROOT/'jarvis_active.ico',ROOT/'jarvis_paused.ico',{
                'open':self.show,'toggle':self.tray_toggle,'habits':lambda:self.tray_open(self.habits_window),'memory':lambda:self.tray_open(self.memory_window),'comments':lambda:self.tray_open(self.comments_window),
                'tasks':lambda:self.tray_open(self.tasks_window),'timeline':lambda:self.tray_open(self.timeline_window),'private':self.toggle_private,'chat':self.open_chat,'routines':lambda:self.tray_open(self.routines_window),'health':lambda:self.tray_open(self.health_window),'settings':lambda:self.tray_open(self.settings),'ai':lambda:self.tray_open(self.ai.window),'orb':self.toggle_orb_mode,'exit':self.exit},self.enabled)
        except Exception as e:
            self.footer.config(text='Tray icon unavailable; closing minimizes to the taskbar. '+str(e))
        self.ai=AIPanel(self,DATA/'memory.sqlite3')
        self.orb=None; self.start_orb()
        self.ui_queue=queue.Queue(); self.mcp=None; root.after(200,self.pump_ui); self.start_mcp()
        self.update_next=time.monotonic()+60; self.update_busy=False; self.write_core_file()
        self.refresh()
        if self.enabled:
            if self.store.get('titles_notice')!='1':
                self.store.put('titles_notice','1')
                self.insight.config(text=f'New in {VERSION}: JARVIS now also records window titles (filtered) to understand what you work on. See Timeline. Change it in Settings > Privacy.')
            elif self.previous or self.store.tasks():
                root.after(1800,self.resume)
            else: self.insight.config(text='Learning your application habits. No pattern yet.')
        root.after(500,self.tick)
        root.after(1000,self.watch_private)
        if self.sampler: self.sampler.start()
        root.after(2000,self.poll_health)

    # ---------- layout ----------
    def build(self):
        root=self.root; s=theme.scale(root)
        outer=ttk.Frame(root,padding=(int(22*s),int(16*s))); outer.pack(fill='both',expand=True)
        head=ttk.Frame(outer); head.pack(fill='x')
        ttk.Label(head,text='J A R V I S',style='Title.TLabel').pack(side='left')
        self.status=ttk.Label(head,text='',style='Muted.TLabel'); self.status.pack(side='left',padx=(14,0),pady=(6,0))
        self.toggle_btn=ttk.Button(head,text='Enable monitoring',command=self.toggle,style='Accent.TButton'); self.toggle_btn.pack(side='right')
        self.private_btn=ttk.Button(head,text='Private mode',command=self.toggle_private); self.private_btn.pack(side='right',padx=(0,6))
        sub=ttk.Frame(outer); sub.pack(fill='x',pady=(2,10))
        self.ai_status=ttk.Label(sub,text='',style='Muted.TLabel'); self.ai_status.pack(side='left')
        self.pc_status=ttk.Label(sub,text='PC · measuring…' if health.psutil else 'PC health · not installed',style='Muted.TLabel',cursor='hand2'); self.pc_status.pack(side='right')
        self.pc_status.bind('<Button-1>',lambda e:self.health_window())

        nav=ttk.Frame(outer); nav.pack(fill='x',pady=(0,12))
        ttk.Button(nav,text='Ask JARVIS',command=self.open_chat,style='Accent.TButton',width=0).pack(side='left',padx=(0,6))
        self.connect_btn=ttk.Button(nav,text='Connect AI',command=lambda:(self.ai.window(),self.ai.settings()),width=0)
        self.connect_btn.pack(side='left',padx=(0,6))
        buttons=[ttk.Button(nav,text=t,command=c,width=0) for t,c in [('Memory',self.memory_window),('Routines',self.routines_window),('Timeline',self.timeline_window),('PC Health',self.health_window),('AI Engine',lambda:self.ai.window()),('Saved tasks',self.tasks_window),('Settings',self.settings)]]
        for b in buttons: b.pack(side='left',padx=(0,6))
        self.nav_first=buttons[0]

        card=ttk.Frame(outer,style='Card.TFrame',padding=(int(16*s),int(12*s))); card.pack(fill='x')
        ttk.Label(card,text='CONTEXT / SUGGESTION',style='CardSection.TLabel').pack(anchor='w')
        self.insight=ttk.Label(card,text='Monitoring is off. Enable it to start building local memory.',style='Insight.TLabel',wraplength=int(780*s),justify='left')
        self.insight.pack(anchor='w',pady=(6,4))
        self.action=ttk.Button(card,text='Open suggested app',command=self.launch_suggested,style='Accent.TButton')
        self.session_label=ttk.Label(card,text='',style='CardMuted.TLabel'); self.session_label.pack(anchor='w',pady=(4,0))
        self.pattern_label=ttk.Label(card,text='',style='CardMuted.TLabel'); self.pattern_label.pack(anchor='w',pady=(2,0))

        body=ttk.Frame(outer); body.pack(fill='both',expand=True,pady=(14,0))
        body.columnconfigure(0,weight=3,uniform='c'); body.columnconfigure(1,weight=2,uniform='c'); body.rowconfigure(1,weight=1)
        ttk.Label(body,text='RECENT APP ACTIVATIONS',style='Section.TLabel').grid(row=0,column=0,sticky='w',pady=(0,4))
        ttk.Label(body,text='TODAY / ACTIVE TIME',style='Section.TLabel').grid(row=0,column=1,sticky='w',padx=(int(14*s),0),pady=(0,4))
        tf=ttk.Frame(body); tf.grid(row=1,column=0,sticky='nsew')
        self.tree=ttk.Treeview(tf,columns=('time','app'),show='headings',height=8)
        self.tree.heading('time',text='Local time'); self.tree.heading('app',text='Application')
        self.tree.column('time',width=int(140*s),stretch=False); self.tree.column('app',width=int(260*s))
        sb=ttk.Scrollbar(tf,orient='vertical',command=self.tree.yview); self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side='right',fill='y'); self.tree.pack(side='left',fill='both',expand=True)
        uf=ttk.Frame(body,style='Card.TFrame',padding=int(8*s)); uf.grid(row=1,column=1,sticky='nsew',padx=(int(14*s),0))
        self.usage=UsageBars(uf); self.usage.pack(fill='both',expand=True)

        foot=ttk.Frame(outer); foot.pack(fill='x',side='bottom',pady=(12,0))
        ttk.Button(foot,text='Exit',command=self.exit,style='Ghost.TButton').pack(side='right')
        ttk.Button(foot,text='Hide to tray',command=self.hide,style='Ghost.TButton').pack(side='right')
        self.footer=ttk.Label(foot,text='Local only. AI is opt-in. No screenshots, keystrokes or URLs. Closing hides to tray.',style='Muted.TLabel')
        self.footer.pack(side='left')

    # Helpers kept for ai_ui (label/button signatures are part of its interface).
    def label(self,parent,text,color=TEXT,size=11,bold=False,wrap=0):
        bg=CARD if 'Card' in str(self._style(parent)) else BG
        return ttk.Label(parent,text=text,foreground=color,background=bg,font=(FONT,size,'bold' if bold else 'normal'),wraplength=wrap,justify='left',anchor='w')
    def button(self,parent,text,command,style='TButton'):
        return ttk.Button(parent,text=text,command=command,style=style)
    @staticmethod
    def _style(w):
        try: return w.cget('style')
        except tk.TclError: return ''

    # ---------- errors ----------
    def callback_error(self,exc,val,tb):
        log.error('UI callback error:\n%s',''.join(traceback.format_exception(exc,val,tb)))
        try: self.footer.config(text=f'Something went wrong ({exc.__name__}). Details saved to jarvis.log.')
        except Exception: pass

    # ---------- window state ----------
    def show(self):
        self.root.deiconify(); self.root.lift(); self.root.focus_force()
    def hide(self):
        # To the tray; while the JARVIS app is linked its icon and panel stand for the core (this one is hidden then).
        if self.tray and (self.tray.added or self.tray.hidden) or self.app_face(): self.root.withdraw()
        else: self.root.iconify()
    def tray_open(self,command):
        self.show(); command()
    def tray_toggle(self):
        if not self.enabled: self.show()
        self.toggle()
    def toggle(self):
        if not self.enabled:
            if not messagebox.askyesno('Enable local monitoring?','JARVIS will store the names of foreground applications, their window titles and approximate active time on this computer.\n\nTitles containing blocked words (password, bank, sign in, private browsing...) are hidden; emails and long numbers are masked. No screenshots, keystrokes or URLs are stored. Activity history is retained for about 30 days. Manually saved tasks stay until removed. You can pause, exclude apps or erase history at any time.\n\nEnable monitoring?',parent=self.root): return
            self.enabled=True; self.tick_errors=0; self.learn_time=-1e9; self.insight.config(text='Learning your application habits. No pattern yet.')
        else:
            self.ai.cancel(); self.enabled=False; self.last=None; self.last_time=None; self.suggestion=None; self.action.pack_forget(); self.insight.config(text='Monitoring paused. Existing history remains local.'); self.dismiss_popup()
        self.store.put('enabled','1' if self.enabled else '0'); self.refresh()

    def ai_summary(self):
        try:
            profiles=self.ai.profiles(); cfg=self.ai.cfg
        except AttributeError: return 'AI · not connected',False
        if not profiles: return 'AI · not connected',False
        mode='auto-analysis on' if cfg['auto'] and cfg['consent'] else 'manual'
        return f'AI · {profiles[0]["name"]} · {mode}',True

    def refresh(self):
        if self.tray and not self.tray.set_state(self.enabled):
            if self.root.state()=='withdrawn': self.root.deiconify()
        if self.private_active():
            until=datetime.now()+timedelta(seconds=self.private_until-time.monotonic())
            self.status.config(text=f'●  PRIVATE MODE · titles paused until {until:%H:%M}',style='Warn.TLabel'); self.private_btn.config(text='End private mode')
        else:
            self.status.config(text='●  MONITORING' if self.enabled else '○  PAUSED',style='Ok.TLabel' if self.enabled else 'Muted.TLabel'); self.private_btn.config(text='Private mode')
        if self.tray: self.tray.private=self.private_active()
        self.toggle_btn.config(text='Pause monitoring' if self.enabled else 'Enable monitoring',style='TButton' if self.enabled else 'Accent.TButton')
        text,connected=self.ai_summary(); self.ai_status.config(text=f'Local context engine · {VERSION}   ·   {text}')
        if connected: self.connect_btn.pack_forget()
        elif not self.connect_btn.winfo_manager(): self.connect_btn.pack(side='left',padx=(0,6),before=self.nav_first)
        if self.enabled and time.monotonic()-self.learn_time>=60:
            self.learned=learn(self.store.events(now_utc()),now_utc(),self.excluded); self.learn_time=time.monotonic()
        if time.monotonic()-self.session_time>=30: self.update_session_line()
        r,q,l=(len(self.learned[k]) for k in ('routines','sequences','lapses'))
        self.pattern_label.config(text=f'Learned so far: {r} time routines · {q} app sequences · {l} possible changes')
        rows=self.store.recent()
        current=[self.tree.item(i,'values') for i in self.tree.get_children()]
        fresh=[(datetime.fromisoformat(ts).astimezone().strftime('%d %b  %H:%M:%S'),app) for ts,app in rows]
        if [tuple(v) for v in current]!=fresh:
            self.tree.delete(*self.tree.get_children())
            for v in fresh: self.tree.insert('','end',values=v)
        self.usage.set(self.store.today_usage())

    def recent_sessions(self,hours=36):
        return sessions.build(self.store.spans(now_utc()-timedelta(hours=hours)))

    def update_session_line(self):
        self.session_time=time.monotonic()
        ss=self.recent_sessions(12); now=now_utc()
        if ss and self.enabled and now-ss[-1]['end']<sessions.GAP:
            s=ss[-1]; self.session_label.config(text=f"Current session: since {s['start'].astimezone():%H:%M} · {sessions.fmt_dur(s['active'])} active · {sessions.headline(s)}")
        elif ss:
            self.session_label.config(text='Last session: '+sessions.describe(ss[-1]))
        else:
            self.session_label.config(text='')

    # ---------- windows ----------
    def timeline_window(self):
        p=theme.window(self.root,'JARVIS / Timeline',940,620,key='timeline',owner=self)
        if p is None: return
        s=theme.scale(p); f=ttk.Frame(p,padding=16); f.pack(fill='both',expand=True)
        head=ttk.Frame(f); head.pack(fill='x')
        ttk.Label(head,text='Timeline',style='Heading.TLabel').pack(side='left')
        state={'day':datetime.now().astimezone().date(),'rows':[]}
        nav=ttk.Frame(head); nav.pack(side='right')
        day_lbl=ttk.Label(nav,text='',width=16,anchor='center')
        ttk.Button(nav,text='◀',width=3,command=lambda:move(-1)).pack(side='left'); day_lbl.pack(side='left',padx=6)
        ttk.Button(nav,text='▶',width=3,command=lambda:move(1)).pack(side='left')
        ttk.Button(nav,text='Go to today',command=lambda:move(0)).pack(side='left',padx=(6,0))
        summary=ttk.Label(f,text='',style='Muted.TLabel'); summary.pack(anchor='w',pady=(2,10))
        tree=ttk.Treeview(f,columns=('time','active','apps','what'),show='headings',height=7)
        for col,txt,w,st in [('time','Time',110,False),('active','Active',80,False),('apps','Main apps',200,False),('what','What you worked on',420,True)]:
            tree.heading(col,text=txt,anchor='w'); tree.column(col,width=int(w*s),stretch=st,anchor='w')
        tree.pack(fill='x')
        bar=ttk.Frame(f); bar.pack(fill='x',side='bottom',pady=(10,0))
        box,detail=theme.text_box(f); box.pack(fill='both',expand=True,pady=(10,0))
        detail.tag_configure('h',foreground=ACCENT,font=(FONT,9,'bold'),spacing1=8,spacing3=2); detail.tag_configure('m',foreground=MUTED)
        def show_detail(event=None):
            sel=tree.selection(); detail.config(state='normal'); detail.delete('1.0','end')
            if sel:
                ss=state['rows'][int(sel[0])]
                detail.insert('end',f"{sessions.time_range(ss)}  ·  {sessions.fmt_dur(ss['active'])} active\n",'m')
                detail.insert('end','APPS\n','h')
                detail.insert('end','\n'.join(f'{titles.friendly_app(a)}  —  {sessions.fmt_dur(n)}' for a,n in ss['apps'])+'\n')
                detail.insert('end','WINDOWS\n','h')
                detail.insert('end','\n'.join(f'{sessions.fmt_dur(n):>7}   {titles.friendly_app(a)}: {t}' for a,t,n in ss['titles'][:25]) or 'No titles recorded.')
            detail.config(state='disabled')
        def load():
            day=state['day']; start=datetime.combine(day,datetime.min.time()).astimezone(); end=start+timedelta(days=1)
            label='Today' if day==datetime.now().date() else 'Yesterday' if day==datetime.now().date()-timedelta(days=1) else day.strftime('%a %d %b')
            day_lbl.config(text=label)
            # Load a margin around the day so a session crossing midnight stays whole (and is deleted whole).
            rows=[x for x in sessions.build(self.store.spans(start-timedelta(hours=12),end+timedelta(hours=12))) if start<=x['start']<end]; state['rows']=rows
            tree.delete(*tree.get_children())
            for i,ss in enumerate(rows):
                tree.insert('','end',iid=str(i),values=(sessions.time_range(ss),sessions.fmt_dur(ss['active']),', '.join(titles.friendly_app(a) for a,_ in ss['apps'][:3]),sessions.headline(ss).split(' — ',1)[-1] if ss['titles'] else '—'))
            total=sum(x['active'] for x in rows)
            summary.config(text=f'{len(rows)} sessions · {sessions.fmt_dur(total)} active' if rows else 'No sessions recorded for this day.' + ('' if self.enabled else ' Monitoring is off.'))
            if rows: tree.selection_set(str(len(rows)-1)); tree.see(str(len(rows)-1))
            show_detail()
        def move(n):
            today=datetime.now().date()
            state['day']=today if n==0 else min(today,state['day']+timedelta(days=n)); load()
        def delete():
            sel=tree.selection()
            if not sel: return
            ss=state['rows'][int(sel[0])]
            if messagebox.askyesno('Delete session?',f"Permanently delete the recorded windows of {sessions.time_range(ss)}? App usage totals are kept.",parent=p):
                self.store.delete_spans(ss['start'],ss['end']); self.span=None; load(); self.update_session_line()
        tree.bind('<<TreeviewSelect>>',show_detail)
        ttk.Button(bar,text='Refresh',command=load).pack(side='left',padx=(0,6))
        ttk.Button(bar,text='Delete session',command=delete,style='Danger.TButton').pack(side='left')
        ttk.Label(bar,text='Sessions split after 15 minutes without activity. Hidden titles are not shown.',style='Muted.TLabel').pack(side='right')
        load()

    def habits_window(self):
        p=theme.window(self.root,'JARVIS / Learned habits',700,480,key='habits',owner=self)
        if p is None: return
        f=ttk.Frame(p,padding=16); f.pack(fill='both',expand=True)
        ttk.Label(f,text='Learned habits',style='Heading.TLabel').pack(anchor='w')
        ttk.Label(f,text='Observed patterns, not assumed intent. Based on the last 30 days.',style='Muted.TLabel').pack(anchor='w',pady=(2,10))
        box,t=theme.text_box(f); box.pack(fill='both',expand=True)
        sections=[('TIME ROUTINES',[f'{a} — around {fmt_min(m)} on {"weekends" if w else "weekdays"} ({n} days)' for a,m,n,w in self.learned['routines']]),
                  ('APP SEQUENCES',[f'{a} → {b} — on {n} of {total} days using {a}' for a,b,n,total in self.learned['sequences']]),
                  ('POSSIBLE CHANGES',[f'{a} — not seen for {age} days (used on {n} days before)' for a,age,n in self.learned['lapses']])]
        t.tag_configure('h',foreground=ACCENT,font=(FONT,9,'bold'),spacing1=8,spacing3=4)
        any_rows=False
        for title,lines in sections:
            if not lines: continue
            any_rows=True; t.insert('end',title+'\n','h'); t.insert('end','\n'.join(lines)+'\n')
        if not any_rows: t.insert('end','Not enough consistent activity yet. Keep using the computer normally.')
        t.config(state='disabled')

    def tasks_window(self):
        p=theme.window(self.root,'JARVIS / Saved tasks',680,460,key='tasks',owner=self)
        if p is None: return
        f=ttk.Frame(p,padding=16); f.pack(fill='both',expand=True)
        ttk.Label(f,text='Saved tasks',style='Heading.TLabel').pack(anchor='w')
        ttk.Label(f,text='Save something to continue later. JARVIS will remind you when you come back.',style='Muted.TLabel').pack(anchor='w',pady=(2,10))
        line=ttk.Frame(f); line.pack(fill='x')
        entry=ttk.Entry(line,font=(FONT,11)); entry.pack(side='left',fill='x',expand=True)
        app=self.store.last_app(); app=app if app not in self.excluded else None
        use_app=tk.BooleanVar(value=False)
        ttk.Checkbutton(f,text=f'Attach last recorded app ({app or "none"})',variable=use_app).pack(anchor='w',pady=(6,4))
        lst=tk.Listbox(f,activestyle='none'); lst.pack(fill='both',expand=True,pady=(4,8))
        task_rows=[]
        def reload():
            lst.delete(0,'end'); task_rows[:]=self.store.tasks()
            for i,n,a in task_rows: lst.insert('end','  '+n+(f'   [{a}]' if a else ''))
            if not task_rows: lst.insert('end','  No saved tasks.')
        def add(event=None):
            note=entry.get().strip()
            if note: self.store.save_task(note,app if use_app.get() else None); entry.delete(0,'end'); reload()
        def selected():
            sel=lst.curselection()
            return task_rows[sel[0]] if sel and sel[0]<len(task_rows) else None
        def done():
            row=selected()
            if row: self.store.finish_task(row[0]); reload()
        def reopen():
            row=selected()
            if row and row[2] and row[2] not in self.excluded: self.launch(row[2])
        ttk.Button(line,text='Save task',command=add,style='Accent.TButton').pack(side='left',padx=(6,0))
        entry.bind('<Return>',add)
        bar=ttk.Frame(f); bar.pack(fill='x')
        ttk.Button(bar,text='Mark done',command=done).pack(side='left',padx=(0,6))
        ttk.Button(bar,text='Open attached app',command=reopen).pack(side='left')
        reload(); entry.focus_set()

    def settings(self):
        p=theme.window(self.root,'JARVIS / Settings',660,640,key='settings',owner=self)
        if p is None: return
        f=ttk.Frame(p,padding=16); f.pack(fill='both',expand=True)
        foot=ttk.Frame(f); foot.pack(fill='x',side='bottom',pady=(10,0))   # packed first: always visible
        ttk.Label(f,text='Settings',style='Heading.TLabel').pack(anchor='w',pady=(0,8))
        book=ttk.Notebook(f); book.pack(fill='both',expand=True)
        g=ttk.Frame(book,padding=(4,10)); pv=ttk.Frame(book,padding=(4,10)); dt=ttk.Frame(book,padding=(4,10))
        book.add(g,text='General'); book.add(pv,text='Privacy'); book.add(dt,text='Data')
        self._settings_book=book
        try: auto_on=startup_link().exists()
        except KeyError: auto_on=False
        packaged=bundle.FROZEN
        auto=tk.BooleanVar(value=auto_on); sug=tk.BooleanVar(value=self.suggestions_on)
        ttk.Label(g,text='STARTUP & SUGGESTIONS',style='Section.TLabel').pack(anchor='w')
        if packaged: ttk.Label(g,text='JARVIS starts with the JARVIS app (its own setting: Open at login).',style='Muted.TLabel').pack(anchor='w')
        else: ttk.Checkbutton(g,text='Start JARVIS when I sign in to Windows',variable=auto).pack(anchor='w')
        ttk.Checkbutton(g,text='Enable proactive suggestions',variable=sug).pack(anchor='w')
        hv=tk.BooleanVar(value=self.health_on)
        ttk.Checkbutton(g,text='PC health alerts (high load, an app slowing you down, not responding, disk full)',variable=hv).pack(anchor='w')
        ttk.Label(g,text='JARVIS ON SCREEN',style='Section.TLabel').pack(anchor='w',pady=(14,2))
        orb_modes={'Always on screen':'always','Only when it has something to say':'needed','Off (plain notifications)':'off'}
        orb_sizes={'Small':'small','Default':'default','Large':'large'}
        orow=ttk.Frame(g); orow.pack(fill='x',pady=(2,0))
        om=ttk.Combobox(orow,values=list(orb_modes),state='readonly',width=34); om.pack(side='left')
        om.set(next(k for k,v in orb_modes.items() if v==self.store.get('orb_mode','needed')))
        osz=ttk.Combobox(orow,values=list(orb_sizes),state='readonly',width=10); osz.pack(side='left',padx=(8,0))
        osz.set(next(k for k,v in orb_sizes.items() if v==self.store.get('orb_size','default')))
        ttk.Label(g,text='Drag the orb to give it a home spot. Click it to ask, right-click for options.',style='Muted.TLabel').pack(anchor='w',pady=(2,0))
        ttk.Label(g,text='ROAMIES (VOICE & SCREEN)',style='Section.TLabel').pack(anchor='w',pady=(14,2))
        mcp_on=tk.BooleanVar(value=self.store.get('mcp_enabled','1')=='1')
        ttk.Checkbutton(g,text='Let Roamies use JARVIS (local connection on this PC only)',variable=mcp_on).pack(anchor='w')
        mrow=ttk.Frame(g); mrow.pack(fill='x',pady=(2,0))
        port=int(self.store.get('mcp_port',str(mcp_server.DEFAULT_PORT)) or mcp_server.DEFAULT_PORT)
        url=f'http://127.0.0.1:{port}{mcp_server.PATH}'
        def copy(text,what):
            self.root.clipboard_clear(); self.root.clipboard_append(text); mstat.config(text=f'{what} copied.')
        ttk.Button(mrow,text='Copy request for Roamies',command=lambda:copy(mcp_server.SETUP_REQUEST.format(url=url),'Request')).pack(side='left',padx=(0,6))
        ttk.Button(mrow,text='Copy token',command=lambda:copy(self.mcp_token(),'Token')).pack(side='left')
        state=(('Linked to the JARVIS app · ' if self.mcp.linked() else 'Running on ')+url) if self.mcp and self.mcp.running() else (self.mcp.error if self.mcp and self.mcp.error else 'Off')
        mstat=ttk.Label(g,text=state,style='Muted.TLabel'); mstat.pack(anchor='w',pady=(2,0))
        ttk.Label(g,text='DO NOT DISTURB',style='Section.TLabel').pack(anchor='w',pady=(14,2))
        ttk.Label(g,text='No pop-ups while one of these apps is in front (comma separated .exe names):',style='Muted.TLabel').pack(anchor='w')
        quiet=ttk.Entry(g); quiet.insert(0,', '.join(sorted(self.quiet))); quiet.pack(fill='x',pady=(4,0))
        ttk.Label(pv,text='PRIVACY',style='Section.TLabel').pack(anchor='w',pady=(0,2))
        ttk.Label(pv,text='Never record these apps (comma separated .exe names):',style='Muted.TLabel').pack(anchor='w')
        entry=ttk.Entry(pv); entry.insert(0,', '.join(sorted(self.excluded))); entry.pack(fill='x',pady=(4,0))
        rec=tk.BooleanVar(value=self.record_titles)
        ttk.Checkbutton(pv,text='Record window titles (what you worked on)',variable=rec).pack(anchor='w',pady=(8,0))
        ttk.Label(pv,text='Hide titles containing any of these words (comma separated):',style='Muted.TLabel').pack(anchor='w')
        block=ttk.Entry(pv); block.insert(0,', '.join(self.blocked)); block.pack(fill='x',pady=(4,0))
        ttk.Label(pv,text='Treat a browser window as private (hide all its titles) once its title contains:',style='Muted.TLabel').pack(anchor='w',pady=(6,0))
        markers=ttk.Entry(pv); markers.insert(0,', '.join(self.private_markers)); markers.pack(fill='x',pady=(4,0))
        ttk.Label(pv,text='Changes apply to future collection. Old records remain until deleted (Timeline) or expired (30 days).',style='Muted.TLabel',wraplength=theme.px(p,560)).pack(anchor='w',pady=(4,0))
        def save():
            try:
                if not packaged: startup_set(auto.get())
                self.suggestions_on=sug.get(); self.store.put('suggestions','1' if sug.get() else '0')
                if not self.suggestions_on: self.dismiss_popup(); self.suggestion=None; self.action.pack_forget(); self.insight.config(text='Proactive suggestions are disabled.')
                self.quiet=app_list(quiet.get()); self.store.put('quiet_apps',','.join(sorted(self.quiet)))
                if mcp_on.get()!=(self.store.get('mcp_enabled','1')=='1'):
                    self.store.put('mcp_enabled','1' if mcp_on.get() else '0'); self.start_mcp()
                new_mode=orb_modes[om.get()]; new_size=orb_sizes[osz.get()]
                if (new_mode,new_size)!=(self.store.get('orb_mode','needed'),self.store.get('orb_size','default')):
                    self.store.put('orb_mode',new_mode); self.store.put('orb_size',new_size); self.dismiss_popup(); self.start_orb()
                self.health_on=hv.get(); self.store.put('health_alerts','1' if hv.get() else '0')
                self.record_titles=rec.get(); self.store.put('record_titles','1' if rec.get() else '0')
                self.blocked=titles.blocked_list(block.get()); self.store.put('title_block',','.join(self.blocked)); self.span=None
                new_markers=titles.blocked_list(markers.get())
                if new_markers!=self.private_markers:
                    self.private_markers=new_markers; self.store.put('private_markers',','.join(new_markers))
                new_ex=app_list(entry.get())
                if new_ex!=self.excluded:
                    self.ai.cancel(); self.excluded=new_ex; self.learned={'routines':[],'sequences':[],'lapses':[]}; self.store.put('excluded',','.join(sorted(self.excluded))); self.learn_time=-1e9; self.dismiss_popup(); self.suggestion=None; self.action.pack_forget()
                self.refresh(); p.destroy()
            except Exception as e:
                log.exception('Settings save failed'); messagebox.showerror('Settings error',str(e),parent=p)
        def clear():
            if messagebox.askyesno('Erase local history?','This clears recorded activity, learned patterns, JARVIS memory, saved tasks, feedback, AI insights and suggestion history. Settings, registered paths, API keys and cost ledger remain.',parent=p):
                self.ai.clear(); self.store.clear(); self.memory.clear(); self.learned={'routines':[],'sequences':[],'lapses':[]}; self.learn_time=-1e9; self.last=None; self.last_time=None; self.previous=None; self.suggestion=None; self.dismiss_popup(); self.action.pack_forget(); self.insight.config(text='Activity history erased.'); self.refresh()
        ttk.Label(dt,text='DATA',style='Section.TLabel').pack(anchor='w',pady=(0,4))
        tools=ttk.Frame(dt); tools.pack(fill='x')
        ttk.Button(tools,text='Open data folder',command=lambda:os.startfile(str(DATA))).pack(side='left',padx=(0,6))
        ttk.Button(tools,text='Test notification',command=self.demo).pack(side='left',padx=(0,6))
        ttk.Button(tools,text='Check for app updates',command=lambda:self.update_tick(force=True)).pack(side='left',padx=(0,6))
        ttk.Button(tools,text='Erase activity history',command=clear,style='Danger.TButton').pack(side='left')
        ttk.Label(dt,text='Data is stored locally, unencrypted (API keys are encrypted by Windows). Do not enable on a shared computer without considering privacy.',style='Muted.TLabel',wraplength=theme.px(p,540)).pack(anchor='w',pady=(10,0))
        ttk.Button(foot,text='Save settings',command=save,style='Accent.TButton').pack(side='left')
        ttk.Button(foot,text='Cancel',command=p.destroy).pack(side='right')

    # ---------- suggestions ----------
    def quiet_now(self):
        try: return foreground_raw() in self.quiet
        except Exception: return False

    def propose(self,key,msg,app,dt):
        day=dt.astimezone().date().isoformat()
        if getattr(getattr(self,'ai',None),'editing',False) or not self.enabled or not self.suggestions_on or app in self.excluded or time.monotonic()-self.last_offer<1800 or self.store.suggested(key,day) or self.store.muted(key,dt): return False
        if self.quiet_now(): return False   # try again later, nothing is marked as shown
        self.store.mark(key,day); self.last_offer=time.monotonic(); self.current_key=key; self.offer(msg,app); return True
    def resume(self):
        if not self.enabled or not self.suggestions_on: return
        dt=now_utc(); tasks=self.store.tasks()
        if tasks:
            i,note,app=tasks[0]
            if self.propose('saved-task:'+str(i),f'You saved this for later: {note[:160]}. Continue?',app if app not in self.excluded else None,dt): return
        cand=sessions.resume_candidate(self.recent_sessions(24*7),dt)
        if cand:
            app=cand['apps'][0][0]
            if app not in self.excluded and app!=foreground():
                if self.propose('resume-session:'+cand['start'].isoformat(),'Last session — '+sessions.describe(cand)+'. Continue?',app,dt): return
        if self.previous:
            t,a=self.previous
            if dt-t<timedelta(days=7) and a!=foreground():
                self.propose('resume:'+a,f'Your last recorded app was {a}. Want to return to it?',a,dt)
    def rate(self,key,useful):
        if key:
            self.store.feedback(key,useful,now_utc())
            if key.startswith('ai-note:'): self.ai.rate(int(key.split(':')[1]),useful)
        if not useful:
            self.suggestion=None; self.action.pack_forget(); self.insight.config(text='Feedback saved. I will adapt future suggestions.')
        self.dismiss_popup()
    def popup_open(self):
        return bool(self.popup is not None and self.popup.winfo_exists())
    def dismiss_popup(self):
        if self.popup and self.popup.winfo_exists(): self.popup.destroy()
        self.popup=None
    def offer(self,msg,app=None,demo=False):
        if not demo:
            self.suggestion=app; self.insight.config(text=msg)
            if app: self.action.pack(anchor='w',pady=(4,0),before=self.pattern_label)
            else: self.action.pack_forget()
        self.dismiss_popup()
        if getattr(getattr(self,'ai',None),'editing',False): return
        if not demo and self.quiet_now(): return   # card is updated; no pop-up over a do-not-disturb app
        if not demo:
            ok,why=self.comments.allow('SUGGESTION')
            if not ok: log.info('Held back (%s): suggestion',why); return
        hint=f'If Ben agrees, open {app} for him.' if app else ''
        cid=None if demo else self.comments.log('SUGGESTION','',msg,hint,via='app' if self.app_face() else 'bubble',ref=getattr(self,'current_key',None) or '')
        if not demo and self.app_face():
            self.mcp.notes.add('SUGGESTION',None,msg,hint,comment=cid); return
        if self.orb:
            buttons=[]
            if app and not demo: buttons.append(('Open app',lambda: self.launch(app),True))
            if not demo:
                key=self.current_key
                buttons+= [('Useful',lambda: self.rate(key,True),False),('Not useful',lambda: self.rate(key,False),False)]
            else: buttons.append(('Dismiss',self.dismiss_popup,False))
            self.popup=self.orb.say('TEST' if demo else 'SUGGESTION',None,msg,buttons,target=self.last_work_hwnd,timeout=20); return
        s=theme.scale(self.root); W,H=int(440*s),int(200*s)
        p=tk.Toplevel(self.root,bg=ACCENT); self.popup=p; p.title('JARVIS'); p.overrideredirect(True)
        p.attributes('-topmost',True)
        p.geometry(f'{W}x{H}+{max(0,self.root.winfo_screenwidth()-W-int(24*s))}+{max(0,self.root.winfo_screenheight()-H-int(72*s))}')
        body=ttk.Frame(p,style='Card.TFrame',padding=(int(16*s),int(12*s))); body.pack(fill='both',expand=True,padx=(int(4*s),0))
        top=ttk.Frame(body,style='Card.TFrame'); top.pack(fill='x')
        ttk.Label(top,text='J A R V I S   ·   '+('TEST' if demo else 'SUGGESTION'),style='CardSection.TLabel').pack(side='left')
        ttk.Button(top,text='✕',width=3,command=self.dismiss_popup,style='Ghost.TButton').pack(side='right')
        ttk.Label(body,text=msg,style='Insight.TLabel',wraplength=W-int(40*s),justify='left').pack(anchor='w',pady=(6,0))
        bar=ttk.Frame(body,style='Card.TFrame'); bar.pack(side='bottom',fill='x')
        if app and not demo: ttk.Button(bar,text='Open app',command=lambda: self.launch(app),style='Accent.TButton').pack(side='left',padx=(0,6))
        if not demo:
            key=self.current_key
            ttk.Button(bar,text='Useful',command=lambda: self.rate(key,True)).pack(side='left',padx=(0,6))
            ttk.Button(bar,text='Not useful',command=lambda: self.rate(key,False)).pack(side='left')
        if demo: ttk.Button(bar,text='Dismiss',command=self.dismiss_popup).pack(side='left')
        p.after(20000,lambda: p.destroy() if p.winfo_exists() else None)
    def demo(self): self.offer('Demo only: I noticed a repeated activity. Would you like help preparing for it?',demo=True)
    def launch_suggested(self):
        if self.suggestion: self.launch(self.suggestion)
    def launch(self,app):
        if app in self.excluded: return
        path=self.store.launcher(app)
        if not path or not Path(path).is_file():
            if not messagebox.askyesno('Register app',f'JARVIS does not know where {app} is installed yet. Choose its .exe file now?',parent=self.root): return
            path=filedialog.askopenfilename(parent=self.root,title=f'Select executable for {app}',filetypes=[('Windows executable','*.exe')])
            if not path: return
            if Path(path).name.lower()!=app:
                messagebox.showerror('Name mismatch',f'Choose the executable named {app}.',parent=self.root); return
            self.store.register(app,path)
        try: subprocess.Popen([path],cwd=str(Path(path).parent)); self.dismiss_popup()
        except OSError as e: messagebox.showerror('Launch failed',str(e),parent=self.root)

    # ---------- monitoring loop ----------
    def tick(self):
        try:
            if datetime.now().date()!=self.last_prune:
                self.store.prune(); self.last_prune=datetime.now().date()
            if self.enabled:
                dt=now_utc(); mt=time.monotonic(); idle=idle_seconds()
                app,raw_title,hwnd=foreground_window() if idle<IDLE_LIMIT else (None,'',None)
                if app in IGNORED or app in self.excluded: app=None
                self.record_span(app,raw_title,dt,mt,hwnd)
                if app and app==self.last and self.last_time is not None:
                    elapsed=mt-self.last_time
                    if 0<elapsed<=POLL*2+1: self.store.add_usage(dt,app,round(elapsed))
                if idle>=900: self.was_idle=True
                if idle<60 and self.was_idle:
                    self.was_idle=False; self.previous=self.store.last_event(); self.resume()
                if app!=self.last:
                    self.focus_since=mt if app else None
                opened=None
                if app and app!=self.last:
                    if not self.store.seen_today(app,dt): opened=app          # first time today -> after-app routines
                    self.store.activation(dt,app)
                    path=foreground_window.path
                    if path and app not in self.learned_paths and Path(path).name.lower()==app:
                        self.index.learn(app,path); self.learned_paths.add(app)
                self.last=app; self.last_time=mt
                if self.suggestions_on and app and idle<60 and time.monotonic()-self.last_offer>=1800:
                    local=dt.astimezone(); offered=False
                    # A sequence is a hint, not an inferred task. Wait for active context.
                    if self.focus_since is not None and 30<=mt-self.focus_since<=180:
                        for a,b,n,total in self.learned['sequences']:
                            if a==app and b not in self.excluded and not self.store.seen_today(b,dt):
                                if self.propose('sequence:'+a+':'+b,f'On {n} of {total} observed days, you used {b} shortly after {a}. Open it?',b,dt): offered=True; break
                    if not offered:
                        for a,m,n,w in self.learned['routines']:
                            if w==(local.weekday()>=5) and -30<=((minute(local)-m+720)%1440-720)<=10 and a!=app and a not in self.excluded and not self.store.seen_today(a,dt):
                                if self.propose('routine:'+a,f'You often use {a} around {fmt_min(m)} ({n} observed days). Open it?',a,dt): offered=True; break
                    if not offered:
                        for a,age,n in self.learned['lapses']:
                            if a!=app and a not in self.excluded and not self.store.seen_today(a,dt):
                                if self.propose('lapse:'+a,f'{a} was a recurring app but has not been observed for {age} days. Want to return to it?',a,dt): break
            self.automation_tick(opened if self.enabled else None)
            self.refresh(); self.tick_errors=0
        except Exception as e:
            # A single hiccup (e.g. a briefly locked database) must not stop learning for good.
            self.tick_errors+=1; log.exception('Monitoring tick failed (%d in a row)',self.tick_errors)
            if self.tick_errors>=MAX_TICK_ERRORS and self.enabled:
                self.ai.cancel(); self.enabled=False; self.store.put('enabled','0'); self.last=None; self.last_time=None
                self.insight.config(text=f'Monitoring paused after repeated errors ({type(e).__name__}). Details in jarvis.log. Press Enable monitoring to retry.')
                try: self.refresh()
                except Exception: log.exception('Refresh after error failed')
        finally: self.root.after(POLL*1000,self.tick)

    # ---------- routines, reminders, proposals ----------
    def automation_tick(self,opened=None):
        now=datetime.now().astimezone()
        self.update_tick()
        for text in actions.due_reminders(DATA/'memory.sqlite3'):
            self.toast('REMINDER','Reminder',text,[('OK',self.dismiss_popup,True)]); self.insight.config(text='Reminder: '+text)
        startup=self.startup_pending; self.startup_pending=False
        for r in self.routines.due(now,opened_app=opened,startup=startup):
            if self.quiet_now() and r['trigger']['type']=='time': continue       # postponed while a do-not-disturb app is in front
            self.run_routine(r)
        self.memory_tick()
        if self.enabled and self.suggestions_on and time.monotonic()-self.proposal_time>=600 and not self.popup_open():
            self.proposal_time=time.monotonic(); self.propose_routine()

    def run_routine(self,r,manual=False):
        results=[]
        for a in r['actions']:
            try: results.append(self.executor.run(a,source='routine'))
            except actions.ActionError as e: results.append('✖ '+str(e))
        self.routines.mark_run(r['id'],datetime.now().astimezone())
        log.info('Routine %s ran: %s',r['name'],results)
        msg=' · '.join(results)
        self.insight.config(text=f"Routine \"{r['name']}\": {msg}")
        if not manual and not self.quiet_now():
            self.toast('ROUTINE',r['name'],msg,[('OK',self.dismiss_popup,True),('Turn off this routine',lambda:(self.routines.set_enabled(r['id'],False),self.dismiss_popup(),self.insight.config(text=f"Routine \"{r['name']}\" is off.")),False)])
        return results

    def can_open(self,app):
        try: return self.index.resolve(app) is not None
        except Exception: return False

    def propose_routine(self):
        props=[p for p in self.routines.proposals(self.learned,self.can_open) if time.monotonic()>=self.proposal_snooze.get(p['key'],0)]
        if not props or self.quiet_now(): return False
        p=props[0]; desc=routines.describe(routines.validate(dict(p['routine'])))
        def create():
            self.routines.save(p['routine']); self.routines.set_proposal(p['key'],'created'); self.dismiss_popup()
            self.insight.config(text=f'Routine created: {desc}. JARVIS will run it by itself. Manage it in Routines.')
        def later(): self.proposal_snooze[p['key']]=time.monotonic()+24*3600; self.dismiss_popup()
        def never(): self.routines.dismiss(p['key']); self.dismiss_popup()
        if self.app_face(): self.proposal_snooze[p['key']]=time.monotonic()+7*24*3600     # said once by voice; ask again in a week
        self.toast('NEW ROUTINE IDEA','Make this automatic?',f"{p['why']} Routine: {desc}.",[('Create routine',create,True),('Not now',later,False),('Never',never,False)],
                   hint='If Ben agrees, call the JARVIS tool create_routine with: '+json.dumps(p['routine'])+'. If he says it isn\'t relevant, rate this comment not_useful: this idea won\'t come again.',
                   ref=p['key'])
        return True

    def routines_window(self):
        p=theme.window(self.root,'JARVIS / Routines',920,640,key='routines',owner=self)
        if p is None: return
        s=theme.scale(p); f=ttk.Frame(p,padding=16); f.pack(fill='both',expand=True)
        ttk.Label(f,text='Routines',style='Heading.TLabel').pack(anchor='w')
        ttk.Label(f,text='Things JARVIS does by itself. Routines can only open apps, files and folders, bring apps forward or remind you.',style='Muted.TLabel').pack(anchor='w',pady=(2,10))
        bar=ttk.Frame(f); bar.pack(fill='x',side='bottom',pady=(10,0))
        ttk.Label(f,text='IDEAS FROM YOUR HABITS',style='Section.TLabel').pack(anchor='w')
        ideas=ttk.Frame(f,style='Card.TFrame',padding=int(10*s)); ideas.pack(fill='x',pady=(4,12))
        ttk.Label(f,text='YOUR ROUTINES',style='Section.TLabel').pack(anchor='w')
        tree=ttk.Treeview(f,columns=('on','name','when','does','last'),show='headings',height=8)
        for col,txt,w in [('on','On',50),('name','Name',170),('when','When',170),('does','Does',300),('last','Last run',120)]:
            tree.heading(col,text=txt,anchor='w'); tree.column(col,width=int(w*s),anchor='w',stretch=col=='does')
        tree.pack(fill='both',expand=True,pady=(4,0))
        def load():
            for w in ideas.winfo_children(): w.destroy()
            props=self.routines.proposals(self.learned,self.can_open)[:3]
            if not props: ttk.Label(ideas,text='No new ideas yet. JARVIS suggests routines after it sees the same pattern on several days.',style='CardMuted.TLabel').pack(anchor='w')
            for pr in props:
                row=ttk.Frame(ideas,style='Card.TFrame'); row.pack(fill='x',pady=3)
                ttk.Label(row,text=routines.describe(routines.validate(dict(pr['routine']))),style='Card.TLabel').pack(anchor='w')
                ttk.Label(row,text=pr['why'],style='CardMuted.TLabel').pack(side='left')
                ttk.Button(row,text='Never',command=lambda k=pr['key']:(self.routines.set_proposal(k,'dismissed'),load())).pack(side='right')
                ttk.Button(row,text='Create',style='Accent.TButton',command=lambda x=pr:(self.routines.save(x['routine']),self.routines.set_proposal(x['key'],'created'),load())).pack(side='right',padx=6)
            tree.delete(*tree.get_children())
            for r in self.routines.all():
                last=datetime.fromisoformat(r['last_run']).astimezone().strftime('%d %b %H:%M') if r.get('last_run') else '—'
                tree.insert('','end',iid=str(r['id']),values=('●' if r.get('enabled') else '○',r['name'],routines.describe_trigger(r['trigger']),', '.join(actions.describe(a) for a in r['actions']),last))
        def sel():
            x=tree.selection(); return self.routines.get(int(x[0])) if x else None
        def toggle():
            r=sel()
            if r: self.routines.set_enabled(r['id'],not r.get('enabled')); load()
        def run_now():
            r=sel()
            if r: res=self.run_routine(r,manual=True); load(); messagebox.showinfo('Routine','\n'.join(res),parent=p)
        def delete():
            r=sel()
            if r and messagebox.askyesno('Delete routine?',f"Delete \"{r['name']}\"?",parent=p): self.routines.delete(r['id']); load()
        ttk.Button(bar,text='New routine…',style='Accent.TButton',command=lambda:self.routine_editor(p,load)).pack(side='left',padx=(0,6))
        ttk.Button(bar,text='Turn on / off',command=toggle).pack(side='left',padx=(0,6))
        ttk.Button(bar,text='Run now',command=run_now).pack(side='left',padx=(0,6))
        ttk.Button(bar,text='Delete',style='Danger.TButton',command=delete).pack(side='left')
        load()

    def routine_editor(self,parent,on_saved):
        p=theme.window(parent,'JARVIS / New routine',560,600)
        f=ttk.Frame(p,padding=16); f.pack(fill='both',expand=True)
        foot=ttk.Frame(f); foot.pack(fill='x',side='bottom',pady=(10,0))
        ttk.Label(f,text='New routine',style='Heading.TLabel').pack(anchor='w',pady=(0,8))
        ttk.Label(f,text='Name',style='Muted.TLabel').pack(anchor='w'); name=ttk.Entry(f); name.pack(fill='x')
        ttk.Label(f,text='WHEN',style='Section.TLabel').pack(anchor='w',pady=(12,2))
        kind=tk.StringVar(value='time'); apps=self.index.known_apps()
        row=ttk.Frame(f); row.pack(fill='x')
        ttk.Radiobutton(row,text='At',variable=kind,value='time').pack(side='left')
        at=ttk.Entry(row,width=6); at.insert(0,'09:30'); at.pack(side='left',padx=4)
        days=ttk.Combobox(row,values=['weekdays','weekends','daily'],width=10,state='readonly'); days.set('weekdays'); days.pack(side='left')
        row2=ttk.Frame(f); row2.pack(fill='x',pady=4)
        ttk.Radiobutton(row2,text='Right after I open',variable=kind,value='after_app').pack(side='left')
        after=ttk.Combobox(row2,values=[f'{d}  ({e})' for d,e in apps],width=30,state='readonly'); after.pack(side='left',padx=4)
        ttk.Radiobutton(f,text='When JARVIS starts (sign-in)',variable=kind,value='startup').pack(anchor='w')
        ttk.Label(f,text='OPEN THESE APPS  (click to select one or more)',style='Section.TLabel').pack(anchor='w',pady=(12,2))
        lst=tk.Listbox(f,selectmode='multiple',height=8,exportselection=False)
        for d,e in apps: lst.insert('end',f'  {d}  ({e})')
        lst.pack(fill='both',expand=True)
        if not apps: ttk.Label(f,text='JARVIS learns app locations as you use them. Use your apps normally and come back.',style='Muted.TLabel').pack(anchor='w')
        ttk.Label(f,text='…and open this file or folder (optional)',style='Muted.TLabel').pack(anchor='w',pady=(8,0))
        path=ttk.Entry(f); path.pack(fill='x')
        def save():
            t={'type':kind.get()}
            if t['type']=='time': t.update(at=at.get().strip(),days=days.get())
            elif t['type']=='after_app':
                if after.current()<0: messagebox.showerror('Routine','Choose the app.',parent=p); return
                t['app']=apps[after.current()][1]
            acts=[{'type':'open_app','app':apps[i][1]} for i in lst.curselection()]
            if path.get().strip(): acts.append({'type':'open_path','path':path.get().strip()})
            try: self.routines.save({'name':name.get().strip(),'trigger':t,'actions':acts})
            except routines.RoutineError as e: messagebox.showerror('Routine',str(e),parent=p); return
            p.destroy(); on_saved()
        ttk.Button(foot,text='Save routine',style='Accent.TButton',command=save).pack(side='left')
        ttk.Button(foot,text='Cancel',command=p.destroy).pack(side='right')

    # ---------- Ask JARVIS ----------
    def open_chat(self):
        try:
            if self.chat is None:
                engine=self.brain(); hands=engine.hands
                self.chat=chat_server.ChatServer(engine,self.capture_work_window,SettingsDB(DATA/'memory.sqlite3'),VERSION,log,perform=hands.perform,hands=hands).start()
            self.chat.start()                                   # no-op when already running; restarts if it was stopped
            log.info('Ask JARVIS server on port %s',self.chat.port)
            url=self.chat.url; edge=find_edge()
            if edge:
                subprocess.Popen([edge,f'--app={url}','--window-size=560,820'],creationflags=0x08000000 if sys.platform=='win32' else 0)
            else:
                webbrowser.open(url)
        except Exception as e:
            log.exception('Opening Ask JARVIS failed'); messagebox.showerror('JARVIS',f'Could not open Ask JARVIS: {e}',parent=self.root)

    def brain(self):
        """The one Assistant shared by the chat and background learning."""
        if self.engine is None:
            db=DATA/'memory.sqlite3'; settings=SettingsDB(db)
            def keyring():
                v=settings.get('ai_secret_anthropic')
                if not v: raise KeyError('no key')
                return eng.crypt(v,True)
            self.ctx=context.Context(self,db)
            self.engine=assistant.Assistant(db,self.ctx,keyring,lambda:self.ai.cfg,hands=Hands(self),memory=self.memory)
        return self.engine

    def ai_connected(self):
        return bool(self.store.get('ai_secret_anthropic'))

    # ---------- memory: learning from the day ----------
    LEARN_EVERY=1800        # seconds between checks
    def memory_tick(self):
        if self.learn_news:                                          # a finished learning run (set by the worker thread)
            news,self.learn_news=self.learn_news,None
            self.insight.config(text=news)
            if getattr(self,'memory_reload',None): self.memory_reload()
        if self.learning or time.monotonic()-self.learn_check<self.LEARN_EVERY or time.monotonic()<self.learn_retry: return
        self.learn_check=time.monotonic()
        if not self.ai_connected(): return
        today=datetime.now().astimezone().date()
        self.brain(); ctx=self.ctx
        days=self.memory.pending_days(today,ctx.has_activity)
        if not days: return
        setting=self.store.get('memory_learning','')
        if setting=='': self.ask_learning(); return
        if setting=='1': self.learn(days)

    def ask_learning(self):
        if self.learn_asked or self.popup_open() or self.quiet_now(): return
        self.learn_asked=True
        def on(): self.store.put('memory_learning','1'); self.dismiss_popup(); self.learn_check=-1e9; self.insight.config(text='JARVIS will learn from your days. See and edit what it learns in Memory.')
        def off(): self.store.put('memory_learning','0'); self.dismiss_popup(); self.insight.config(text='Learning is off. You can turn it on in Memory.')
        self.toast('MEMORY','Let JARVIS learn from your day?',
                   'Once a day Claude reads a summary of your day (apps, filtered window titles, file jobs, your questions) and updates JARVIS memory: projects, habits, preferences. Under 1 cent a day. You can see, edit and delete everything in Memory.',
                   [('Turn on',on,True),('No',off,False)])

    @staticmethod
    def learn_complete(engine):
        """Learning thinks on Sonnet; if Sonnet can't answer (not on this key, outage), the same day is learned on Haiku.
        Budget and 'not connected' stop learning outright - another model would not help."""
        def complete(system,messages,tools,tool_choice=None):
            try: return engine.complete(system,messages,tools,tool_choice,mode='smart',label='Memory')
            except assistant.AssistantError as e:
                if str(e).startswith(('Monthly AI budget','Claude is not connected')): raise
                log.info('Learning on Sonnet failed (%s); using Haiku',e)
                return engine.complete(system,messages,tools,tool_choice,mode='fast',label='Memory')
        return complete

    def learn(self,days,final=True):
        """Learn from the given days on a background thread. final=False: today, still in progress."""
        if self.learning: return False
        engine=self.brain(); ctx=self.ctx; self.learning=True
        def work():
            learned=[]; err=None
            try:
                for day in days:
                    jobs=[{'when':j['when'],'status':j['status'],'kind':j['kind'],'spec':j['spec']} for j in self.jobs.recent(40) if j['when'].startswith(day)]
                    learned+=memmod.learn_day(self.memory,day,ctx.timeline(day),jobs,ctx.questions(day),self.learn_complete(engine),final=final)
            except Exception as e:
                err=e; log.warning('Learning failed: %s',e); self.learn_retry=time.monotonic()+2*3600
            finally:
                self.learning=False
            if err: self.learn_news=f'Memory: could not learn from your day ({err}). Will retry later.'
            elif learned: self.learn_news='Memory: '+'; '.join(learned[:3])+(f' (+{len(learned)-3} more)' if len(learned)>3 else '')+'. See Memory.'
            else: self.learn_news='Memory is up to date – nothing new learned.' if not final else None
            log.info('Learned from %s: %d changes',days,len(learned))
        threading.Thread(target=work,daemon=True,name='jarvis-learn').start()
        return True

    def comments_window(self):
        """Everything JARVIS said on its own, what you thought of it, and what it learned from that."""
        p=theme.window(self.root,'JARVIS / Comments',860,580,key='comments',owner=self)
        if p is None: return
        s=theme.scale(self.root)
        f=ttk.Frame(p,padding=16); f.pack(fill='both',expand=True)
        foot=ttk.Frame(f); foot.pack(fill='x',side='bottom',pady=(10,0))
        ttk.Label(f,text='Comments',style='Heading.TLabel').pack(anchor='w')
        ttk.Label(f,text='What JARVIS said on its own. Rate them here or just tell the JARVIS app ("that helped", "not useful", "not now"). '
                  '"Don\'t remind me" turns that kind off until you turn it back on; one you often find not useful pauses for a day; "not now" quiets it for 2 hours. Reminders always come.',
                  style='Muted.TLabel',wraplength=theme.px(p,800),justify='left').pack(anchor='w',pady=(2,8))
        summary=ttk.Label(f,text='',style='Muted.TLabel',wraplength=theme.px(p,800),justify='left'); summary.pack(anchor='w',pady=(0,6))
        tf=ttk.Frame(f); tf.pack(fill='both',expand=True)
        tree=ttk.Treeview(tf,columns=('when','kind','what','rating'),show='headings',selectmode='browse')
        for c,t,w,st in (('when','When',130,False),('kind','Kind',120,False),('what','What JARVIS said',430,True),('rating','Your view',110,False)):
            tree.heading(c,text=t); tree.column(c,width=int(w*s),stretch=st)
        tree.tag_configure('unrated',foreground=MUTED)
        sb=ttk.Scrollbar(tf,orient='vertical',command=tree.yview); tree.configure(yscrollcommand=sb.set)
        sb.pack(side='right',fill='y'); tree.pack(side='left',fill='both',expand=True)
        LABEL={'helpful':'Helpful','not_useful':'Not useful','not_now':'Not now','stop':"Don't remind me",None:'—'}
        def load():
            sel=tree.selection(); tree.delete(*tree.get_children())
            for c in self.comments.items():
                when=datetime.fromtimestamp(c['ts']).strftime('%d %b %H:%M')
                what=(c['title']+': ' if c['title'] else '')+c['text']
                tree.insert('', 'end', iid=str(c['id']), values=(when,comments.kind_label(c['section']),what.replace('\n',' '),LABEL.get(c['rating'],'—')),
                            tags=() if c['rating'] else ('unrated',))
            if sel and tree.exists(sel[0]): tree.selection_set(sel[0])
            parts=[]
            for sec,st in sorted(self.comments.stats().items()):
                ok,why=self.comments.allow(sec)
                parts.append(f"{comments.kind_label(sec)}: {st['shown']} said, {st['helpful']} helpful, {st['not_useful']} not useful"+('' if ok else ' – '+why))
            summary.config(text='\n'.join(parts) if parts else 'Nothing yet. When JARVIS says something on its own, it shows here.')
        def rate(r):
            sel=tree.selection()
            if not sel: return
            self.comments.rate(r,int(sel[0])); load()
        ttk.Button(foot,text='Helpful',style='Accent.TButton',command=lambda:rate('helpful')).pack(side='left')
        ttk.Button(foot,text='Not useful',command=lambda:rate('not_useful')).pack(side='left',padx=6)
        ttk.Button(foot,text='Not now',command=lambda:rate('not_now')).pack(side='left')
        ttk.Button(foot,text="Don't remind me",command=lambda:rate('stop')).pack(side='left',padx=6)
        def back_on():
            sel=tree.selection(); c=self.comments.get(int(sel[0])) if sel else None
            if c: self.comments.unmute(c['section']); load()
        ttk.Button(foot,text='Turn back on',command=back_on).pack(side='left')
        ttk.Button(foot,text='Close',command=p.destroy).pack(side='right')
        load()

    def memory_window(self):
        p=theme.window(self.root,'JARVIS / Memory',820,600,key='memory',owner=self)
        if p is None: return
        s=theme.scale(self.root)
        f=ttk.Frame(p,padding=16); f.pack(fill='both',expand=True)
        foot=ttk.Frame(f); foot.pack(fill='x',side='bottom',pady=(10,0))
        ttk.Label(f,text='Memory',style='Heading.TLabel').pack(anchor='w')
        ttk.Label(f,text='What JARVIS knows about you. Ask JARVIS uses it as hints. Learned items fade unless your days keep supporting them; nothing here is a fixed rule.',
                  style='Muted.TLabel',wraplength=theme.px(p,760),justify='left').pack(anchor='w',pady=(2,8))
        top=ttk.Frame(f); top.pack(fill='x')
        learn_on=tk.BooleanVar(value=self.store.get('memory_learning')=='1')
        def set_learning():
            self.store.put('memory_learning','1' if learn_on.get() else '0'); self.learn_check=-1e9
        ttk.Checkbutton(top,text='Learn from my day with Claude (once a day, under 1 cent)',variable=learn_on,command=set_learning).pack(side='left')
        status=ttk.Label(f,text='',style='Muted.TLabel'); status.pack(anchor='w',pady=(4,6))

        tf=ttk.Frame(f); tf.pack(fill='both',expand=True)
        tree=ttk.Treeview(tf,columns=('kind','text','source','seen'),show='headings',selectmode='browse')
        for c,t,w,st in (('kind','Kind',100,False),('text','What',460,True),('source','From',90,False),('seen','Last supported',150,False)):
            tree.heading(c,text=t); tree.column(c,width=int(w*s),stretch=st)
        tree.tag_configure('faded',foreground=MUTED)
        sb=ttk.Scrollbar(tf,orient='vertical',command=tree.yview); tree.configure(yscrollcommand=sb.set)
        sb.pack(side='right',fill='y'); tree.pack(side='left',fill='both',expand=True)

        add=ttk.Frame(f); add.pack(fill='x',pady=(8,0))
        kinds=[memmod.KIND_LABEL[k] for k in memmod.KINDS]
        kind=ttk.Combobox(add,values=kinds,state='readonly',width=12); kind.set('Preference'); kind.pack(side='left')
        entry=ttk.Entry(add,font=(FONT,11)); entry.pack(side='left',fill='x',expand=True,padx=6)
        rows={}
        def label_kind(): return memmod.KINDS[kinds.index(kind.get())] if kind.get() in kinds else 'fact'
        def load():
            tree.delete(*tree.get_children()); rows.clear()
            for r in self.memory.items():
                seen=datetime.fromisoformat(r['last_seen']).astimezone().strftime('%Y-%m-%d') if r['last_seen'] else ''
                iid=tree.insert('', 'end', values=(memmod.KIND_LABEL.get(r['kind'],r['kind']), r['text'], 'You' if r['source']=='ben' else 'Learned', seen+(' · faded' if r['stale'] else '')),
                                tags=('faded',) if r['stale'] else ())
                rows[iid]=r
            last=self.memory.last_digest()
            txt=f'{len(rows)} items.'
            if self.learning: txt+='  Learning now…'
            elif last: txt+=f"  Last learned: {last['day']} ({last['changes']} changes, ${last['cost'] or 0:.4f})."
            if not self.ai_connected(): txt+='  Connect Claude (Connect AI) to learn.'
            status.config(text=txt)
        self.memory_reload=lambda: p.winfo_exists() and load()
        def selected():
            sel=tree.selection(); return rows.get(sel[0]) if sel else None
        def save(event=None):
            text=entry.get().strip()
            if not text: return
            r=edit_target.get('row')
            try:
                if r: self.memory.edit(r['id'],text,label_kind())
                else: self.memory.add(label_kind(),text,'ben','memory window')
            except memmod.MemError as e: messagebox.showerror('Memory',str(e),parent=p); return
            entry.delete(0,'end'); edit_target.clear(); save_btn.config(text='Add'); load()
        edit_target={}
        def edit(event=None):
            r=selected()
            if not r: return
            edit_target['row']=r; kind.set(memmod.KIND_LABEL.get(r['kind'],'Fact')); entry.delete(0,'end'); entry.insert(0,r['text']); entry.focus_set(); save_btn.config(text='Save')
        def remove():
            r=selected()
            if not r: return
            self.memory.remove(r['id']); edit_target.clear(); save_btn.config(text='Add'); load()
        def done():
            r=selected()
            if r: self.memory.done(r['id']); load()
        def learn_today():
            if not self.ai_connected(): messagebox.showinfo('Memory','Connect Claude first (Connect AI).',parent=p); return
            today=datetime.now().astimezone().date().isoformat()
            if self.learn([today],final=False): status.config(text='Learning from today so far…')
        def erase():
            if messagebox.askyesno('Erase memory?','Delete everything JARVIS remembers and learned (including items you removed, so they may be learned again)?',parent=p):
                self.memory.clear(); load()
        save_btn=ttk.Button(add,text='Add',command=save,style='Accent.TButton'); save_btn.pack(side='left')
        entry.bind('<Return>',save); tree.bind('<Double-1>',edit)
        ttk.Button(foot,text='Edit',command=edit).pack(side='left',padx=(0,6))
        ttk.Button(foot,text='Remove',command=remove).pack(side='left',padx=(0,6))
        ttk.Button(foot,text='Mark done',command=done).pack(side='left',padx=(0,6))
        ttk.Button(foot,text='Learn from today now',command=learn_today).pack(side='left',padx=(0,6))
        ttk.Button(foot,text='Habit statistics',command=self.habits_window).pack(side='left',padx=(0,6))
        ttk.Button(foot,text='Erase memory',command=erase,style='Danger.TButton').pack(side='right')
        load()

    # ---------- the orb: JARVIS on the screen ----------
    def orb_mood(self):
        if self.private_active(): return 'private'
        e=self.engine
        return 'thinking' if (e is not None and getattr(e,'busy',0)) or self.learning else 'idle'

    def start_orb(self):
        if self.orb: self.orb.destroy(); self.orb=None
        mode=self.store.get('orb_mode','needed')
        if mode=='off': return
        try:
            home=tuple(int(v) for v in self.store.get('orb_home','').split(',')) if self.store.get('orb_home') else None
            self.orb=orbmod.Orb(self.root,size=self.store.get('orb_size','default'),mode=mode,home=home,on_click=self.open_chat,
                                on_home=lambda xy:self.store.put('orb_home',f'{xy[0]},{xy[1]}'),state=self.orb_mood,cache_dir=DATA/'orb',
                                menu=[('Ask JARVIS',self.open_chat),('Open JARVIS',self.show),('-',None),
                                      ('Hide for 1 hour',lambda:self.orb and self.orb.snooze(3600)),
                                      ('Always on screen / Only when needed',self.toggle_orb_mode),
                                      ('Private mode (1 hour) / End',self.toggle_private),('-',None),('Settings',lambda:self.tray_open(self.settings))])
            if getattr(self,'face_by_app',False): self.orb.hidden_until=float('inf')     # the app is the face
            if mode=='always': self.root.after(800,lambda:self.orb and not getattr(self,'face_by_app',False) and self.orb.show())
        except Exception:
            log.exception('Orb failed to start; using plain notifications'); self.orb=None

    # ---------- Roamies / MCP: JARVIS as a local server other assistants can use ----------
    def pump_ui(self):
        """Run UI work handed over by server threads (Tk is single-threaded)."""
        try:
            while True:
                fn=self.ui_queue.get_nowait()
                try: fn()
                except Exception: log.exception('UI task failed')
        except queue.Empty: pass
        finally:
            try: self.watch_link()
            except Exception: log.exception('Link watch failed')
            self.root.after(200,self.pump_ui)

    def mcp_token(self):
        t=self.store.get('mcp_token')
        if not t: t=mcp_server.new_token(); self.store.put('mcp_token',t)
        return t

    def start_mcp(self):
        if self.mcp: self.mcp.stop(); self.mcp=None
        if self.store.get('mcp_enabled','1')!='1': return
        try:
            engine=self.brain()
            bridge=mcp_server.Bridge(engine,self.mcp_approve,engine.hands.perform,engine.hands.job_state,
                                     notify=lambda text:self.ui_queue.put(lambda:self.insight.config(text=text)),comments=self.comments)
            port=int(self.store.get('mcp_port',str(mcp_server.DEFAULT_PORT)) or mcp_server.DEFAULT_PORT)
            self.mcp=mcp_server.McpServer(bridge,self.mcp_token(),port,VERSION,command=self.app_command,busy=self.quiet_now).start()
            if self.mcp.error: log.warning('MCP server: %s',self.mcp.error)
            else:
                log.info('MCP server on %s',self.mcp.url)
                try: self.mcp.write_link(DATA/'link.json')
                except OSError: log.exception('Could not write link.json')
        except Exception:
            log.exception('MCP server failed to start'); self.mcp=None

    WINDOWS={'main':'show','timeline':'timeline_window','health':'health_window','memory':'memory_window','comments':'comments_window','routines':'routines_window',
             'tasks':'tasks_window','habits':'habits_window','settings':'settings','chat':'open_chat'}
    def app_command(self,name,data):
        """From the JARVIS app (server thread): open one of the core's windows, or quit."""
        if name=='open':
            fn=getattr(self,self.WINDOWS.get(str(data.get('window','')),''),None)
            if not fn: return False
            key=str(data.get('window'))
            def run():
                fn()
                w=getattr(self,'_windows',{}).get(key) if key!='main' else self.root
                if w is not None and w.winfo_exists():                    # the app is in front: bring this window over it
                    w.deiconify(); w.lift(); w.attributes('-topmost',True); w.after(600,lambda:w.winfo_exists() and w.attributes('-topmost',False))
                    try: w.focus_force()
                    except tk.TclError: pass
            self.ui_queue.put(run); return True
        if name=='quit':
            log.info('The JARVIS app asked the core to quit'); self.ui_queue.put(self.exit); return True
        if name=='update':
            self.ui_queue.put(lambda:self.update_tick(force=True)); return True
        if name=='answer':
            return self.mcp.notes.answer(data.get('id'),bool(data.get('yes')))
        if name=='phone_events':                                  # what the phone saw while the laptop was away
            n=phone.store(self.memory.db_path,data.get('events'))
            if n: log.info('Phone: %d new events',n)
            return {'added':n}
        if name=='memory_items':                                  # for the phone: what JARVIS has learned (read-only there)
            return {'items':[{'kind':r['kind'],'text':r['text']} for r in self.memory.items(include_stale=False)]}
        if name=='ai_usage':                                      # for the app's Costs page: tokens by local day and model
            try: days=max(1,min(int((data or {}).get('days') or 40),400))
            except (TypeError,ValueError,AttributeError): days=40
            return {'rows':assistant.usage_by_day(self.memory.db_path,days)}
        return False

    def watch_link(self):
        """While the JARVIS app is the face (linked, or expected back: see app_face) this tray icon and the orb stay
        hidden; they come back only when the app hasn't reconnected within FACE_GRACE."""
        now=time.time(); slept=now-self.link_tick>30; self.link_tick=now      # ticks every 200 ms; a gap = the PC slept
        if slept: self.face_wait_until=max(self.face_wait_until,now+self.FACE_GRACE); log.info('PC woke: waiting for the JARVIS app')
        linked=self.linked()
        if linked!=getattr(self,'was_linked',False):
            self.was_linked=linked; log.info('JARVIS app %s',('linked' if linked else 'unlinked'))
            if linked: self.update_next=min(self.update_next,time.monotonic()+30)   # the app just (re)connected: check soon
            else: self.face_wait_until=max(self.face_wait_until,now+self.FACE_GRACE)   # restarting, or the PC is going to sleep
        face=self.app_face()
        if face==getattr(self,'face_by_app',False): return
        self.face_by_app=face
        if not face: log.info('The JARVIS app did not come back: showing the core\'s own icon')
        if self.tray:
            try: self.tray.hide() if face else self.tray.show()
            except Exception: log.exception('Tray show/hide failed')
        if face and self.root.state()=='iconic': self.root.withdraw()         # nothing left in the taskbar either
        if self.orb:
            if face: self.orb.hidden_until=float('inf'); self.orb.hide()
            else: self.orb.hidden_until=0.0; self.orb.set_mode(self.orb.mode)

    def write_core_file(self):
        """How the JARVIS app starts this core when it isn't running (DATA/core.json)."""
        try:
            data=bundle.core_info(bundle.FROZEN,sys.executable,Path(__file__).resolve(),VERSION)
            tmp=DATA/'core.json.tmp'; tmp.write_text(json.dumps(data),encoding='utf-8'); os.replace(tmp,DATA/'core.json')
        except OSError: log.exception('Could not write core.json')

    def mcp_approve(self,label,details,kind):
        """Called on a server thread: show Allow/Deny in JARVIS and wait for Ben (closing = deny)."""
        ev=threading.Event(); box={'ok':False}
        if self.app_face():                                   # the app is the face: Allow/Deny there, answered here
            def got(ok): box['ok']=ok; ev.set()
            text='\n'.join((details or [])[1:9])
            aid=self.app_ask('ROAMIES ASKS',label,text or 'JARVIS wants to do this.',[('Allow',None,True),('Deny',None,False)],
                             seconds=mcp_server.APPROVAL_SECONDS,on_answer=got)
            if not ev.wait(mcp_server.APPROVAL_SECONDS): self.mcp.notes.cancel(aid)
            return box['ok']
        def answer(ok):
            box['ok']=ok; ev.set(); self.dismiss_popup()
        def show():
            text='\n'.join((details or [])[1:9])
            self.toast('ROAMIES ASKS',label,text or 'Roamies wants JARVIS to do this.',[('Allow',lambda:answer(True),True),('Deny',lambda:answer(False),False)])
            p=self.popup
            if p is not None: p.bind('<Destroy>',lambda e,p=p:(e.widget is p) and ev.set(),add='+')
            else: ev.set()
        self.ui_queue.put(show)
        ev.wait(mcp_server.APPROVAL_SECONDS)
        if not ev.is_set(): self.ui_queue.put(self.dismiss_popup)
        return box['ok']

    # ---------- updates for the JARVIS app (Ben's build on Roamies) ----------
    def update_tick(self,force=False):
        """Every few hours (or now): is a newer JARVIS app installer out? Runs the network part on a thread."""
        if self.update_busy or (not force and (self.store.get('app_updates','1')!='1' or time.monotonic()<self.update_next)): return
        self.update_busy=True; self.update_next=time.monotonic()+app_update.CHECK_EVERY
        repo=self.store.get('app_repo',app_update.REPO); tag=self.store.get('app_installed_tag') or None
        skipped=None if force else (self.store.get('app_skipped_tag') or None)
        def work():
            msg=None
            try:
                rel=app_update.latest(repo); inst=app_update.installed_time()
                if app_update.is_newer(rel,tag,inst,skipped,app_update.installed_version()): self.ui_queue.put(lambda:self.offer_update(rel))
                elif force: msg='JARVIS is up to date.' if inst or tag else 'JARVIS is not installed on this PC, so there is nothing to update.'
            except Exception as e:
                log.warning('Update check failed: %s',e)
                if force: msg=f'Could not check for updates ({e}).'
            finally: self.update_busy=False
            if msg: self.ui_queue.put(lambda:self.tell(msg))
        threading.Thread(target=work,daemon=True,name='jarvis-update-check').start()

    def offer_update(self,rel):
        mb=rel['size']/1e6
        def later(): self.dismiss_popup(); self.update_next=time.monotonic()+24*3600
        def skip(): self.dismiss_popup(); self.store.put('app_skipped_tag',rel['tag'])
        self.toast('UPDATE','A new JARVIS is ready',f"{rel['title']} ({mb:.0f} MB). Install it now? JARVIS closes and restarts.",
                   [('Install',lambda:self.install_update(rel),True),('Later',later,False),('Skip this one',skip,False)])

    def install_update(self,rel):
        """Ben clicked Install: download (verified), then run the installer."""
        self.dismiss_popup(); self.tell(f"Downloading {rel['title']}… I'll start the installer when it's done."); shown=[0]
        def progress(got,total):
            pct=int(got*100/max(1,total))
            if pct>=shown[0]+10: shown[0]=pct; self.ui_queue.put(lambda p=pct:self.insight.config(text=f'Downloading the JARVIS app update… {p}%'))
        def work():
            try: path=app_update.download(rel,DATA/'updates',progress=progress)
            except Exception as e:
                log.warning('Update download failed: %s',e); err=f'The update failed: {e}'
                self.ui_queue.put(lambda:self.tell(err)); return
            self.ui_queue.put(lambda:self.run_installer(rel,path))
        threading.Thread(target=work,daemon=True,name='jarvis-update-download').start()

    def run_installer(self,rel,path):
        try:
            # The installer stops jarvis-core first (taskkill by name, never /T), so it runs detached from us.
            # Started directly: through cmd's start the '""' title became \"\" on the command line and Windows
            # answered "Windows cannot find '\\'" (builds 22-26: no in-app update ever ran).
            # /P passive: progress bar only, no pages or questions (it closes the running app itself);
            # /UPDATE: an update of what's installed; /R: start JARVIS again when it's done
            if sys.platform=='win32':
                subprocess.Popen([str(path),'/P','/UPDATE','/R'],close_fds=True,creationflags=0x00000008|0x00000200)   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
            else: log.info('Installer ready at %s (not Windows: not run)',path)
        except OSError as e:
            self.tell(f'Could not start the installer ({e}).'); return
        self.store.put('app_installed_tag',rel['tag']); self.store.put('app_skipped_tag','')
        log.info('Installer started: %s',rel['tag'])
        self.tell(f"Installing {rel['title']}. JARVIS closes for a moment and starts again when it's done.")

    def toggle_orb_mode(self):
        mode='needed' if self.store.get('orb_mode','needed')=='always' else 'always'
        self.store.put('orb_mode',mode)
        if self.orb: self.orb.set_mode(mode)
        else: self.start_orb()
        self.insight.config(text='JARVIS stays on your screen.' if mode=='always' else 'JARVIS appears only when it has something to say.')

    def capture_work_window(self):
        hwnd=self.last_work_hwnd
        if hwnd and hwnd in self.private_windows: raise RuntimeError('That window is private (Incognito/InPrivate). I will not look at it.')
        if self.private_active(): raise RuntimeError('Private mode is on, so I will not look at your screen.')
        if hwnd and sys.platform=='win32' and titles.clean_title(window_title(hwnd),self.blocked)==titles.HIDDEN:
            raise RuntimeError('That window has a private title (password, bank…). I will not look at it.')
        return screen.capture_window(hwnd)

    # ---------- private browsing ----------
    PRIVATE_MINUTES=60
    def private_active(self):
        return time.monotonic()<self.private_until
    def toggle_private(self):
        self.private_until=0.0 if self.private_active() else time.monotonic()+self.PRIVATE_MINUTES*60
        self.span=None; log.info('Private mode %s','on' if self.private_active() else 'off'); self.refresh()
    def watch_private(self):
        """Every second: a window whose title ever shows a private-browsing marker stays private until it closes.
        Chrome/Edge only name the first (new tab) page; later pages in that window carry no marker."""
        try:
            if sys.platform=='win32':
                app,raw,hwnd=foreground_window()
                if hwnd and titles.is_private_marker(raw,self.private_markers): self.private_windows.add(hwnd)
                if hwnd and app and not raw.startswith(CHAT_TITLE): self.last_work_hwnd=hwnd      # for "Look at my screen"
                self.private_windows={h for h in self.private_windows if user.IsWindow(h)}
            if self.private_until and not self.private_active():
                self.private_until=0.0; self.refresh()
        except Exception:
            log.exception('Private window watch failed')
        finally: self.root.after(1000,self.watch_private)

    # ---------- PC health ----------
    def poll_health(self):
        try:
            snap=self.sampler.latest() if self.sampler else None
            if snap:
                self.snap=snap
                fg,_,hwnd=foreground_window()
                hung=bool(hwnd) and sys.platform=='win32' and bool(user.IsHungAppWindow(hwnd))
                active=idle_seconds()<60 if sys.platform=='win32' else True
                self.on_snapshot(snap,fg,active,hung)
        except Exception:
            log.exception('PC health poll failed')
        finally: self.root.after(1000,self.poll_health)

    def on_snapshot(self,snap,fg,active,hung):
        warn=snap.cpu>=health.CPU_HIGH or snap.ram>=health.RAM_HIGH
        self.pc_status.config(text=f'PC · CPU {snap.cpu:.0f}% · RAM {snap.ram:.0f}%',style='Warn.TLabel' if warn else 'Muted.TLabel')
        # one history row per minute
        minute_key=now_utc().replace(second=0,microsecond=0); self.health_acc.append(snap)
        if self.health_minute is None: self.health_minute=minute_key
        elif minute_key!=self.health_minute:
            acc=self.health_acc; top=acc[-1].apps[0] if acc[-1].apps else None
            self.store.add_health(self.health_minute,sum(x.cpu for x in acc)/len(acc),sum(x.ram for x in acc)/len(acc),top.name if top else None,top.cpu if top else None)
            self.health_acc=[]; self.health_minute=minute_key
        for alert in self.detector.feed(snap,fg=fg,active=active,hung=hung):
            self.health_alert(alert)
        if getattr(self,'_health_refresh',None): self._health_refresh()

    def health_alert(self,alert):
        self.store.add_alert(now_utc(),alert); log.info('Health alert: %s',alert.title)
        if not self.health_on: return
        self.insight.config(text=f'{alert.title}. {alert.message}')
        if self.quiet_now() and alert.kind!='hung': return       # card only over a do-not-disturb app
        buttons=[]
        if 'lower' in alert.actions and alert.app: buttons.append(('Lower priority',lambda a=alert.app:self.health_action('lower',a),True))
        if 'end' in alert.actions and health.can_end(alert.app): buttons.append(('Close app…',lambda a=alert.app:self.health_action('end',a),False))
        if 'disk' in alert.actions: buttons.append(('Free up space',lambda:self.health_action('disk',None),True))
        buttons.append(('Details',lambda:(self.dismiss_popup(),self.health_window()),False))
        offers=[t for t,ok in (('lower_priority',('lower' in alert.actions and alert.app)),('close_app',('end' in alert.actions and health.can_end(alert.app)))) if ok]
        hint=(f'App: {alert.app}. ' if alert.app else '')+(f"If Ben wants, you can use the JARVIS tools {' or '.join(offers)} (each asks him first). " if offers else '')+'get_pc_health has details.'
        self.toast('PC HEALTH',alert.title,alert.message,buttons,hint=hint)

    def health_action(self,action,app):
        try:
            if action=='lower':
                r=health.lower_app(app)
                self.insight.config(text=health.lower_message(r)+(' It keeps running, but your active app comes first. Restarting it restores normal priority.' if r['changed'] else ''))
            elif action=='end':
                if not messagebox.askyesno('Close app?',f'Close {titles.friendly_app(app)} ({app})?\n\nUnsaved work in it may be lost.',parent=self.root): return
                self.insight.config(text=health.close_message(health.close_app(app)))
            elif action=='taskmgr':
                subprocess.Popen(['taskmgr.exe'])
            elif action=='disk':
                os.startfile('ms-settings:storagesense')
            log.info('Health action %s %s',action,app)
        except Exception as e:
            log.exception('Health action failed'); messagebox.showerror('JARVIS',f'Could not {action} {app or ""}: {e}',parent=self.root)
        self.dismiss_popup()

    SPOKEN={'PC HEALTH','REMINDER','SUGGESTION','ROUTINE','NEW ROUTINE IDEA'}
    def linked(self):
        return bool(self.mcp and self.mcp.linked())
    FACE_GRACE=180       # seconds the app gets to (re)connect before the core shows its own face: start, wake, restart
    def app_face(self):
        """The JARVIS app is the face: linked now, or expected back soon (the core just started, the PC just woke,
        the app is restarting). Notes and questions wait for it then; they are said when it reconnects."""
        m=getattr(self,'mcp',None)
        return bool(m and m.running()) and (self.linked() or time.time()<self.face_wait_until)
    def comment_rated(self,c,rating):
        """Ben's answer to one thing JARVIS said (by voice or in Comments): 'not relevant' to a routine idea or a
        suggestion means that one isn't offered again."""
        ref=c.get('ref') or ''
        if rating not in ('not_useful','stop') or not ref: return
        if c['section']=='NEW ROUTINE IDEA': self.routines.dismiss(ref); log.info('Routine idea declined: %s',ref)
        elif c['section']=='SUGGESTION': self.store.feedback(ref,False,now_utc()); log.info('Suggestion declined: %s',ref)

    def app_ask(self,section,title,msg,buttons,seconds=None,on_answer=None):
        """While the JARVIS app is linked it is the one face: a question from the core is asked there, with two buttons
        (the primary one = yes; Esc or the other = the first non-primary button). Returns the ask's id."""
        self.dismiss_popup()
        yes=next((b for b in buttons if b[2]),buttons[0]); no=next((b for b in buttons if b is not yes),None)
        def answered(ok):
            if on_answer: on_answer(ok); return
            cmd=yes[1] if ok else (no[1] if no else None)
            if cmd: self.ui_queue.put(cmd)
        log.info('Asked in the app: %s – %s',section,title)
        return self.mcp.notes.ask(section,title,msg,[yes[0],no[0] if no else 'Close'],answered,seconds)

    def tell(self,text):
        """A status line on the main card, and said by the app when it is linked (the card is hidden then)."""
        self.insight.config(text=text)
        if self.app_face(): self.mcp.notes.info(text)

    def toast(self,section,title,msg,buttons,hint='',ref=''):
        """Small top-most notification. buttons: [(text, command, primary)].
        When the JARVIS app is linked, everyday notes are handed to it to say (hint tells it what it may offer)."""
        cid=None
        if section in self.SPOKEN:
            ok,why=self.comments.allow(section)
            if not ok: log.info('Held back (%s): %s – %s',why,section,title); return
            cid=self.comments.log(section,title,msg,hint,via='app' if self.app_face() else 'bubble',ref=ref)
        if section in self.SPOKEN and self.app_face():
            self.mcp.notes.add(section,title,msg,hint,comment=cid); log.info('Note for the app: %s – %s',section,title); return
        if self.app_face(): self.app_ask(section,title,msg,buttons); return
        self.dismiss_popup()
        if getattr(getattr(self,'ai',None),'editing',False): return
        if self.orb:
            kind='alert' if section=='PC HEALTH' else 'info'
            self.popup=self.orb.say(section,title,msg,buttons,target=self.last_work_hwnd,kind=kind,timeout=60 if kind=='alert' else 30); return
        s=theme.scale(self.root); W,H=int(460*s),int(220*s)
        p=tk.Toplevel(self.root,bg=WARN); self.popup=p; p.title('JARVIS'); p.overrideredirect(True); p.attributes('-topmost',True)
        p.geometry(f'{W}x{H}+{max(0,self.root.winfo_screenwidth()-W-int(24*s))}+{max(0,self.root.winfo_screenheight()-H-int(72*s))}')
        body=ttk.Frame(p,style='Card.TFrame',padding=(int(16*s),int(12*s))); body.pack(fill='both',expand=True,padx=(int(4*s),0))
        top=ttk.Frame(body,style='Card.TFrame'); top.pack(fill='x')
        ttk.Label(top,text='J A R V I S   ·   '+section,style='CardSection.TLabel').pack(side='left')
        ttk.Button(top,text='✕',width=3,command=self.dismiss_popup,style='Ghost.TButton').pack(side='right')
        ttk.Label(body,text=title,style='Insight.TLabel',font=(FONT,12,'bold')).pack(anchor='w',pady=(6,2))
        ttk.Label(body,text=msg,style='Card.TLabel',wraplength=W-int(40*s),justify='left').pack(anchor='w')
        bar=ttk.Frame(body,style='Card.TFrame'); bar.pack(side='bottom',fill='x')
        for text,cmd,primary in buttons:
            ttk.Button(bar,text=text,command=cmd,style='Accent.TButton' if primary else 'TButton').pack(side='left',padx=(0,6))
        p.after(30000,lambda: p.destroy() if p.winfo_exists() else None)

    def health_window(self):
        p=theme.window(self.root,'JARVIS / PC Health',900,640,key='health',owner=self)
        if p is None: return
        s=theme.scale(p); f=ttk.Frame(p,padding=16); f.pack(fill='both',expand=True)
        ttk.Label(f,text='PC Health',style='Heading.TLabel').pack(anchor='w')
        if not health.psutil:
            ttk.Label(f,text='PC Health needs the free "psutil" package. Install it once, then restart JARVIS.',style='Muted.TLabel').pack(anchor='w',pady=(4,10))
            ttk.Button(f,text='Install psutil',style='Accent.TButton',command=lambda:self.install_psutil(p)).pack(anchor='w'); return
        ttk.Label(f,text='Live, every 5 seconds. Alerts are about whatever app you are working in, not a fixed list.',style='Muted.TLabel').pack(anchor='w',pady=(2,10))
        gauges=ttk.Frame(f,style='Card.TFrame',padding=int(12*s)); gauges.pack(fill='x')
        canv=tk.Canvas(gauges,bg=CARD,highlightthickness=0,height=int(84*s)); canv.pack(fill='x')
        bar=ttk.Frame(f); bar.pack(fill='x',side='bottom',pady=(10,0))      # packed before the list: always visible
        body=ttk.Frame(f); body.pack(fill='both',expand=True,pady=(12,0))
        body.columnconfigure(0,weight=3,uniform='h'); body.columnconfigure(1,weight=2,uniform='h'); body.rowconfigure(1,weight=1)
        ttk.Label(body,text='APPS RIGHT NOW',style='Section.TLabel').grid(row=0,column=0,sticky='w',pady=(0,4))
        ttk.Label(body,text='RECENT ALERTS',style='Section.TLabel').grid(row=0,column=1,sticky='w',padx=(int(14*s),0),pady=(0,4))
        tree=ttk.Treeview(body,columns=('app','cpu','ram'),show='headings',height=10)
        for col,txt,w,anchor in [('app','App',220,'w'),('cpu','CPU',70,'e'),('ram','Memory',90,'e')]:
            tree.heading(col,text=txt,anchor=anchor); tree.column(col,width=int(w*s),anchor=anchor,stretch=col=='app')
        tree.grid(row=1,column=0,sticky='nsew')
        abox,atext=theme.text_box(body); abox.grid(row=1,column=1,sticky='nsew',padx=(int(14*s),0))
        atext.tag_configure('h',foreground=ACCENT,font=(FONT,9,'bold'),spacing1=6); atext.tag_configure('m',foreground=MUTED)
        def selected():
            sel=tree.selection(); return sel[0] if sel else None
        def act(kind):
            app=selected()
            if not app: messagebox.showinfo('PC Health','Select an app in the list first.',parent=p); return
            if kind=='end' and not health.can_end(app): messagebox.showinfo('PC Health',f'{app} is part of Windows and cannot be closed from here.',parent=p); return
            self.health_action(kind,app)
        ttk.Button(bar,text='Lower priority',command=lambda:act('lower')).pack(side='left',padx=(0,6))
        ttk.Button(bar,text='Close app…',command=lambda:act('end'),style='Danger.TButton').pack(side='left',padx=(0,6))
        ttk.Button(bar,text='Task Manager',command=lambda:self.health_action('taskmgr',None)).pack(side='left')
        info=ttk.Label(bar,text='',style='Muted.TLabel'); info.pack(side='right')
        def gauge(y,label,pct,text):
            w=max(canv.winfo_width(),300); lx=int(70*s); rx=w-int(150*s)
            color=WARN if pct>=85 else ACCENT
            canv.create_text(0,y,text=label,fill=MUTED,anchor='w',font=(FONT,10,'bold'))
            canv.create_rectangle(lx,y-int(7*s),rx,y+int(7*s),fill=FIELD,outline='')
            canv.create_rectangle(lx,y-int(7*s),lx+int((rx-lx)*min(pct,100)/100),y+int(7*s),fill=color,outline='')
            canv.create_text(w,y,text=text,fill=TEXT,anchor='e',font=(FONT,10))
        def refresh():
            if not p.winfo_exists(): self._health_refresh=None; return
            snap=self.snap; canv.delete('all')
            if not snap:
                canv.create_text(0,int(20*s),text='Measuring… (first reading in a few seconds)',fill=MUTED,anchor='w',font=(FONT,10)); return
            gauge(int(14*s),'CPU',snap.cpu,f'{snap.cpu:.0f}%')
            gauge(int(42*s),'Memory',snap.ram,f'{health.fmt_bytes(snap.ram_used)} / {health.fmt_bytes(snap.ram_total)}')
            if snap.disk_total:
                used=100-100*snap.disk_free/snap.disk_total
                gauge(int(70*s),'Disk',used,f'{health.fmt_bytes(snap.disk_free)} free')
            keep=selected(); tree.delete(*tree.get_children())
            for a in sorted(snap.apps,key=lambda a:(-a.cpu,-a.rss))[:25]:
                tree.insert('','end',iid=a.name,values=(titles.friendly_app(a.name)+('' if titles.friendly_app(a.name).lower()==a.name.removesuffix('.exe') else f'  ({a.name})'),f'{a.cpu:.0f}%',health.fmt_bytes(a.rss)))
            if keep and tree.exists(keep): tree.selection_set(keep)
            info.config(text=f'{len(snap.apps)} apps running')
        def load_alerts():
            atext.config(state='normal'); atext.delete('1.0','end')
            rows=self.store.alerts(20)
            for ts,kind,app,title,msg in rows:
                atext.insert('end',datetime.fromisoformat(ts).astimezone().strftime('%d %b %H:%M')+'\n','m'); atext.insert('end',title+'\n','h'); atext.insert('end',msg+'\n')
            if not rows: atext.insert('end','No alerts yet. JARVIS will tell you when something slows your computer down.')
            atext.config(state='disabled')
        self._health_refresh=lambda:(refresh(),load_alerts())
        canv.bind('<Configure>',lambda e:refresh()); refresh(); load_alerts()

    def install_psutil(self,win):
        exe=Path(sys.executable); exe=exe.with_name('python.exe') if exe.name.lower()=='pythonw.exe' and exe.with_name('python.exe').is_file() else exe
        def work():
            try:
                r=subprocess.run([str(exe),'-m','pip','install','--user','psutil'],capture_output=True,text=True,timeout=300,creationflags=0x08000000 if sys.platform=='win32' else 0)
                ok=r.returncode==0; msg=(r.stdout+r.stderr)[-600:]
            except Exception as e: ok=False; msg=str(e)
            log.info('psutil install ok=%s %s',ok,msg)
            self.root.after(0,lambda:messagebox.showinfo('JARVIS','psutil installed. Restart JARVIS (Exit, then start it again).' if ok else 'Install failed:\n'+msg,parent=win if win.winfo_exists() else self.root))
        threading.Thread(target=work,daemon=True).start()
        messagebox.showinfo('JARVIS','Installing psutil in the background. You will get a message when it is done.',parent=win)

    def record_span(self,app,raw_title,dt,mt,hwnd=None):
        if app and (raw_title or '').startswith(CHAT_TITLE): app=None          # our own chat window
        if not app:
            self.span=None; return
        if hwnd and titles.is_private_marker(raw_title,self.private_markers): self.private_windows.add(hwnd)
        if not self.record_titles: title=''
        elif self.private_active() or (hwnd and hwnd in self.private_windows): title=titles.HIDDEN
        else: title=titles.clean_title(raw_title,self.blocked)
        self.current_title=title
        if self.span and self.span[1:]==(app,title) and self.span_time is not None and 0<mt-self.span_time<=POLL*2+1:
            self.store.extend_span(self.span[0],dt,mt-self.span_time)
        else:
            self.span=(self.store.start_span(dt,app,title),app,title)
        self.span_time=mt

    def exit(self):
        if self.ai.busy:
            messagebox.showinfo('JARVIS','An AI request is running. Wait for it to finish before exiting or updating.',parent=self.root); return
        self.ai.cancel()
        if self.sampler: self.sampler.stop()
        if self.chat: self.chat.stop()
        if self.orb: self.orb.destroy(); self.orb=None
        if self.mcp: self.mcp.stop(); self.mcp=None
        if self.tray: self.tray.close()
        self.store.db.close(); self.root.destroy()

def main():
    if '--self-test' in sys.argv:                                     # the packaged build checks itself (CI)
        i=sys.argv.index('--self-test'); out=sys.argv[i+1] if len(sys.argv)>i+1 else str(Path(os.environ.get('TEMP','.'))/'jarvis-selftest.txt')
        sys.exit(bundle.self_test(out))
    if sys.platform!='win32': print('This pilot requires Windows.'); return
    setup_logging(); theme.enable_dpi_awareness()
    root=tk.Tk(); root.withdraw()
    h=kernel.CreateMutexW(None,False,'Local\\JarvisPilot01')
    if not h or ctypes.get_last_error()==183:
        if h: kernel.CloseHandle(h)
        if '--startup' in sys.argv: root.destroy(); return            # started by Windows or the JARVIS app: already there, nothing to say
        messagebox.showinfo('JARVIS','JARVIS is already running (check the notification area near the clock or your taskbar).',parent=root); root.destroy(); return
    try:
        DATA.mkdir(parents=True,exist_ok=True)
        try:
            if bundle.retire_old_startup(startup_link()): log.info('Packaged core: removed the old Startup shortcut (the app starts JARVIS now)')
        except KeyError: pass
        s=Store(DATA/'memory.sqlite3'); s.prune(); app=App(root,s)
        log.info('JARVIS %s started%s',VERSION,' (startup)' if '--startup' in sys.argv else '')
        if '--startup' in sys.argv: app.hide()
        else: root.deiconify()
        root.mainloop()
    finally: kernel.CloseHandle(h)

if __name__=='__main__':
    try: main()
    except Exception:
        details=traceback.format_exc()
        try:
            DATA.mkdir(parents=True,exist_ok=True)
            (DATA/'startup_error.log').write_text(details,encoding='utf-8')
            messagebox.showerror('JARVIS startup error','See %LOCALAPPDATA%\\JarvisPilot\\startup_error.log for details.')
        except Exception: pass
        raise
