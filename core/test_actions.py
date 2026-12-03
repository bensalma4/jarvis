import unittest, tempfile, sqlite3
from pathlib import Path
from unittest.mock import patch
from datetime import datetime, timedelta, timezone
import actions as X

class TestActions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); d = Path(self.tmp.name); self.db = d / 'm.sqlite3'
        menu = d / 'menu'; (menu / 'Microsoft Office').mkdir(parents=True)
        for n in ('Excel', 'Word', 'Uninstall Foo', 'NinjaTrader 8'): (menu / 'Microsoft Office' / f'{n}.lnk').write_text('x')
        self.exe = d / 'Code.exe'; self.exe.write_text('x')
        self.idx = X.AppIndex(self.db, menu_dirs=[menu]); self.idx.learn('code.exe', str(self.exe))
        self.ex = X.Executor(self.idx, self.db, platform='win32')
    def tearDown(self): self.tmp.cleanup()

    def test_resolve(self):
        self.assertEqual(self.idx.resolve('code.exe')[:2], ('exe', str(self.exe)))
        self.assertEqual(self.idx.resolve('VS Code')[0], 'exe')
        self.assertEqual(self.idx.resolve('excel')[2], 'Excel')
        self.assertEqual(self.idx.resolve('ninjatrader')[2], 'NinjaTrader 8')
        self.assertIsNone(self.idx.resolve('uninstall foo')); self.assertIsNone(self.idx.resolve('photoshop'))
        self.assertEqual(self.idx.known_apps(), [('VS Code', 'code.exe')])

    def test_open_app_skips_running_and_uses_exe(self):
        with patch.object(X, 'is_running', return_value=True), patch.object(X.subprocess, 'Popen') as po:
            self.assertIn('already open', self.ex.run({'type': 'open_app', 'app': 'code.exe'})); po.assert_not_called()
        with patch.object(X, 'is_running', return_value=False), patch.object(X.subprocess, 'Popen') as po:
            self.assertEqual(self.ex.run({'type': 'open_app', 'app': 'VS Code'}), 'Opened VS Code.'); po.assert_called_once()
        with patch.object(X.os, 'startfile', create=True) as sf:
            self.ex.run({'type': 'open_app', 'app': 'excel'}); self.assertTrue(sf.call_args.args[0].endswith('Excel.lnk'))
        with self.assertRaisesRegex(X.ActionError, 'remember'): self.ex.run({'type': 'open_app', 'app': 'photoshop'})

    def test_confirm_tier(self):
        for a in ({'type': 'close_app', 'app': 'chrome.exe'}, {'type': 'lower_priority', 'app': 'x.exe'}, {'type': 'open_url', 'url': 'https://example.com'}):
            with self.assertRaisesRegex(X.ActionError, 'confirmation'): self.ex.run(a)
        with patch.object(X.os, 'startfile', create=True) as sf:
            self.ex.run({'type': 'open_url', 'url': 'https://example.com'}, confirmed=True); sf.assert_called_once_with('https://example.com')
        with self.assertRaisesRegex(X.ActionError, 'http'): self.ex.run({'type': 'open_url', 'url': 'file:///c:/x.exe'}, confirmed=True)
        with self.assertRaisesRegex(X.ActionError, 'Windows'): self.ex.run({'type': 'close_app', 'app': 'explorer.exe'}, confirmed=True)
        self.assertEqual(X.RISK['open_app'], X.SAFE)

    def test_close_and_lower_say_what_happened(self):
        import health
        with patch.object(health, 'find_app', return_value=('creative cloud.exe', [11])), \
             patch.object(health, 'close_app', return_value={'exe': 'creative cloud.exe', 'found': 1, 'closed': 1, 'denied': 0}) as c:
            self.assertIn('to close', self.ex.run({'type': 'close_app', 'app': 'Creative Cloud'}, confirmed=True))
            c.assert_called_once_with('creative cloud.exe')                     # the friendly name found the exe
        with patch.object(health, 'find_app', return_value=('adobeupdateservice.exe', [21])), \
             patch.object(health, 'close_app', return_value={'exe': 'adobeupdateservice.exe', 'found': 1, 'closed': 0, 'denied': 1}):
            with self.assertRaisesRegex(X.ActionError, "didn't let JARVIS"): self.ex.run({'type': 'close_app', 'app': 'AdobeUpdateService'}, confirmed=True)
        with patch.object(health, 'find_app', return_value=('photoshop.exe', [])), \
             patch.object(health, 'close_app', return_value={'exe': 'photoshop.exe', 'found': 0, 'closed': 0, 'denied': 0}):
            with self.assertRaisesRegex(X.ActionError, "isn't running"): self.ex.run({'type': 'close_app', 'app': 'photoshop'}, confirmed=True)
        with patch.object(health, 'lower_app', return_value={'exe': 'x.exe', 'found': 1, 'changed': 0, 'denied': 1}):
            with self.assertRaisesRegex(X.ActionError, "didn't let JARVIS"): self.ex.run({'type': 'lower_priority', 'app': 'x.exe'}, confirmed=True)

    def test_open_path_refuses_programs(self):
        f = Path(self.tmp.name) / 'notes.txt'; f.write_text('x'); bad = Path(self.tmp.name) / 'evil.bat'; bad.write_text('x')
        with patch.object(X.os, 'startfile', create=True) as sf:
            self.assertEqual(self.ex.run({'type': 'open_path', 'path': str(f)}), 'Opened notes.txt.')
        with self.assertRaisesRegex(X.ActionError, 'scripts'): self.ex.run({'type': 'open_path', 'path': str(bad)})
        with self.assertRaisesRegex(X.ActionError, 'does not exist'): self.ex.run({'type': 'open_path', 'path': str(f) + 'zz'})

    def test_reminders_and_log(self):
        r = self.ex.run({'type': 'remind', 'minutes': 1, 'text': 'Check the backtest'}, source='chat')
        self.assertIn('Check the backtest', r)
        self.assertEqual(X.due_reminders(self.db), [])
        later = datetime.now(timezone.utc) + timedelta(minutes=2)
        self.assertEqual(X.due_reminders(self.db, later), ['Check the backtest']); self.assertEqual(X.due_reminders(self.db, later), [])
        with self.assertRaises(X.ActionError): self.ex.run({'type': 'remind', 'minutes': 0, 'text': 'x'})
        with sqlite3.connect(self.db) as db:
            rows = db.execute('SELECT source, ok FROM actions_log ORDER BY id').fetchall()
        self.assertEqual(rows, [('chat', 1), ('chat', 0)])

    def test_describe(self):
        self.assertEqual(X.describe({'type': 'open_app', 'app': 'ninjatrader.exe'}), 'Open NinjaTrader')
        self.assertEqual(X.describe({'type': 'close_app', 'app': 'chrome.exe'}), 'Close Chrome')

if __name__ == '__main__': unittest.main()
