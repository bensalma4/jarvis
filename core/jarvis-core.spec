# PyInstaller recipe for the JARVIS core: one folder (dist/jarvis-core/) with jarvis-core.exe, Python, Tcl/Tk and
# psutil. The JARVIS app ships that folder beside itself and starts the exe (showcase/tauri/sidecar/jarvis.mjs).
# Build: python -m PyInstaller --noconfirm --clean jarvis-core.spec   Check: jarvis-core.exe --self-test out.txt
import sys
sys.path.insert(0, SPECPATH)
from bundle import MODULES, FILES

a = Analysis(
    ['jarvis.py'],
    pathex=[SPECPATH],
    datas=[(f, '.') for f in FILES],
    hiddenimports=[m for m in MODULES if '.' not in m] + ['urllib.request', 'bundle'],
    excludes=['pytest', 'unittest.mock'],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name='jarvis-core',
    console=False,                 # a background app: no console window
    icon='jarvis_active.ico',
    upx=False,                     # packed exes trip antivirus more often
)
coll = COLLECT(exe, a.binaries, a.datas, name='jarvis-core', upx=False)
