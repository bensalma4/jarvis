"""The core running packaged inside the JARVIS app (PyInstaller, jarvis-core.exe), or from source (python jarvis.py).

Packaged: the app installs, updates and starts the core – one program, one installer, one update. The old Startup
shortcut (pythonw + jarvis.py) is retired the first time the packaged core runs; data stays in
%LOCALAPPDATA%\\JarvisPilot, so memory, comments, settings and the API key carry over.
"""
import importlib, ntpath, sys
from pathlib import Path

FROZEN = bool(getattr(sys, 'frozen', False))

# Everything the packaged core needs at run time (the self-test checks the build carries all of it).
MODULES = ('actions', 'ai_engine', 'ai_ui', 'app_update', 'assistant', 'chat_server', 'comments', 'context', 'files',
           'habits', 'health', 'mcp_server', 'memory', 'orb', 'orb_render', 'phone', 'routines', 'screen', 'sessions', 'theme',
           'titles', 'tray', 'ui_helpers', 'version', 'psutil', 'sqlite3', 'ctypes', 'json', 'urllib.request')
FILES = ('chat.html', 'jarvis_active.ico', 'jarvis_paused.ico')


def core_info(frozen, executable, script, version, pythonw_exists=None):
    """What the JARVIS app needs to start this core when it isn't running (DATA/core.json). Windows paths."""
    exe = str(executable)
    if frozen: return {'exe': exe, 'cwd': ntpath.dirname(exe), 'version': version, 'bundled': True}
    w = ntpath.join(ntpath.dirname(exe), 'pythonw.exe')
    exists = pythonw_exists or (lambda p: Path(p).exists())
    return {'python': w if exists(w) else exe, 'script': str(script), 'cwd': ntpath.dirname(str(script)), 'version': version}


def retire_old_startup(link, frozen=FROZEN):
    """Packaged: remove the old 'JARVIS Pilot' Startup shortcut (it started python + jarvis.py). -> removed?"""
    link = Path(link)
    if not frozen or not link.exists(): return False
    try: link.unlink(); return True
    except OSError: return False


def self_test(out_path, modules=MODULES, need_tk=True):
    """Check the packaged build: every module imports, the data files are there, Tcl/Tk works. -> exit code."""
    from version import VERSION
    lines, ok = [f'version {VERSION}', f'frozen {FROZEN}', f'python {sys.version.split()[0]}'], True
    for m in modules:
        try: importlib.import_module(m); lines.append(f'ok {m}')
        except Exception as e: ok = False; lines.append(f'MISSING {m}: {type(e).__name__}: {e}')
    here = Path(__file__).resolve().parent
    for f in FILES:
        if (here / f).is_file(): lines.append(f'ok {f}')
        else: ok = False; lines.append(f'MISSING {f}')
    if need_tk:
        try:
            import tkinter
            tkinter.Tcl().eval('info patchlevel'); lines.append('ok tcl/tk')
        except Exception as e: ok = False; lines.append(f'MISSING tcl/tk: {e}')
    Path(out_path).write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return 0 if ok else 1
