"""Tests for bundle.py – the core running packaged inside the JARVIS app (PyInstaller) or from source."""
import os, tempfile
from pathlib import Path
import bundle as B

# core.json: how the app starts this core
src = B.core_info(False, r'C:\Python312\python.exe', r'C:\J\jarvis.py', '0.16.0', pythonw_exists=lambda p: True)
assert src == {'python': r'C:\Python312\pythonw.exe', 'script': r'C:\J\jarvis.py', 'cwd': r'C:\J', 'version': '0.16.0'}, src
src = B.core_info(False, r'C:\Python312\python.exe', r'C:\J\jarvis.py', '0.16.0', pythonw_exists=lambda p: False)
assert src['python'] == r'C:\Python312\python.exe'
packed = B.core_info(True, r'C:\Users\Ben\AppData\Local\JARVIS\jarvis-core\jarvis-core.exe', r'ignored', '0.16.0')
assert packed == {'exe': r'C:\Users\Ben\AppData\Local\JARVIS\jarvis-core\jarvis-core.exe',
                  'cwd': r'C:\Users\Ben\AppData\Local\JARVIS\jarvis-core', 'version': '0.16.0', 'bundled': True}, packed

# the old Startup shortcut (python + jarvis.py) is retired once the core runs packaged: the app starts it now
d = Path(tempfile.mkdtemp()); link = d / 'JARVIS Pilot.lnk'
assert B.retire_old_startup(link, frozen=False) is False
link.write_text('x'); assert B.retire_old_startup(link, frozen=False) is False and link.exists(), 'from source: keep it'
assert B.retire_old_startup(link, frozen=True) is True and not link.exists()
assert B.retire_old_startup(link, frozen=True) is False                       # nothing left to do

# self-test: what the packaged build must contain, written to a file (the exe has no console)
out = d / 'selftest.txt'
code = B.self_test(str(out))
text = out.read_text(encoding='utf-8')
assert 'version' in text and ('ok' in text or 'MISSING' in text), text
if code == 0: assert 'MISSING' not in text
else: assert 'MISSING' in text
# a missing piece fails it
code = B.self_test(str(out), modules=('json', 'no_such_module_xyz'))
assert code == 1 and 'MISSING no_such_module_xyz' in out.read_text(encoding='utf-8')
assert B.self_test(str(out), modules=('json',), need_tk=False) == 0
print('bundle tests: passed')
