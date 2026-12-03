import unittest, time
import health as H
from health import Snapshot, AppUsage, Detector

GB = 1024 ** 3
def snap(ts, cpu=20, ram=50, apps=(), free=200 * GB, total=500 * GB):
    return Snapshot(ts, cpu, ram, int(ram / 100 * 16 * GB), 16 * GB,
                    sorted([AppUsage(n, c, r, [1]) for n, c, r in apps], key=lambda a: -a.cpu), free, total)

class TestDetector(unittest.TestCase):
    def test_background_hog_needs_two_minutes_and_ignores_foreground(self):
        d = Detector(); apps = [('resolve.exe', 70, 2 * GB), ('code.exe', 5, GB)]
        self.assertEqual(d.feed(snap(0, 80, apps=apps), fg='code.exe'), [])
        self.assertEqual(d.feed(snap(60, 80, apps=apps), fg='code.exe'), [])
        out = d.feed(snap(125, 80, apps=apps), fg='code.exe')
        self.assertEqual([a.kind for a in out], ['hog']); a = out[0]
        self.assertEqual(a.app, 'resolve.exe'); self.assertIn('DaVinci Resolve', a.title); self.assertIn('VS Code', a.message)
        self.assertIn('end', a.actions)
        # cooldown: not repeated
        self.assertEqual(d.feed(snap(300, 80, apps=apps), fg='code.exe'), [])
        # the app you are using is never a "hog", whatever it uses
        d2 = Detector()
        for t in (0, 130): out = d2.feed(snap(t, 80, apps=apps), fg='resolve.exe')
        self.assertNotIn('hog', [a.kind for a in out])

    def test_hog_resets_when_load_drops_and_when_idle(self):
        d = Detector(); hot = [('chrome.exe', 60, GB)]; cool = [('chrome.exe', 5, GB)]
        d.feed(snap(0, apps=hot), fg='code.exe'); d.feed(snap(60, apps=cool), fg='code.exe')
        self.assertEqual(d.feed(snap(130, apps=hot), fg='code.exe'), [])          # timer restarted
        d.feed(snap(140, apps=hot), fg='code.exe', active=False)
        self.assertEqual(d.feed(snap(270, apps=hot), fg='code.exe', active=True), [])

    def test_protected_never_hog(self):
        d = Detector(); apps = [('svchost.exe', 90, GB)]
        for t in (0, 200): out = d.feed(snap(t, 50, apps=apps), fg='code.exe')
        self.assertEqual([a.kind for a in out], [])

    def test_cpu_high(self):
        d = Detector(); apps = [('a.exe', 30, GB), ('b.exe', 30, GB), ('code.exe', 30, GB)]
        d.feed(snap(0, 92, apps=apps), fg='code.exe')
        out = d.feed(snap(65, 92, apps=apps), fg='code.exe')
        self.assertEqual([a.kind for a in out], ['cpu_high']); self.assertIn('A 30%', out[0].message)
        self.assertNotIn('Code 30%', out[0].message)

    def test_ram_high(self):
        d = Detector(); apps = [('chrome.exe', 5, 6 * GB), ('code.exe', 5, GB)]
        d.feed(snap(0, ram=95, apps=apps), fg='code.exe')
        out = d.feed(snap(61, ram=95, apps=apps), fg='code.exe')
        self.assertEqual(out[0].kind, 'ram_high'); self.assertEqual(out[0].app, 'chrome.exe'); self.assertIn('6.0 GB', out[0].message)

    def test_hung(self):
        d = Detector(); apps = [('backup.exe', 50, GB)]
        self.assertEqual(d.feed(snap(0, apps=apps), fg='word.exe', hung=True), [])
        out = d.feed(snap(11, apps=apps), fg='word.exe', hung=True)
        self.assertEqual(out[0].kind, 'hung'); self.assertIn('Word', out[0].title); self.assertIn('Backup', out[0].message)
        d.feed(snap(12, apps=apps), fg='word.exe', hung=False); self.assertIsNone(d.hung_since)

    def test_disk_low_once(self):
        d = Detector()
        out = d.feed(snap(0, free=8 * GB, total=500 * GB))
        self.assertEqual([a.kind for a in out], ['disk_low'])
        self.assertEqual(d.feed(snap(100, free=8 * GB, total=500 * GB)), [])

    def test_helpers(self):
        self.assertEqual(H.fmt_bytes(1536 * 1024 ** 2), '1.5 GB'); self.assertFalse(H.can_end('explorer.exe')); self.assertTrue(H.can_end('resolve.exe'))

class TestSampler(unittest.TestCase):
    @unittest.skipIf(H.psutil is None, 'psutil not installed')
    def test_real_sample(self):
        s = H.Sampler(); H.psutil.cpu_percent(None); s.sample(); time.sleep(0.3); snap = s.sample()
        self.assertTrue(0 <= snap.cpu <= 100 and 0 < snap.ram <= 100)
        self.assertTrue(snap.apps and all(a.cpu >= 0 and a.rss >= 0 for a in snap.apps))
        self.assertTrue(snap.disk_total and snap.disk_free is not None)



class TestCloseApp(unittest.TestCase):
    """Closing / lowering an app by whatever name the app or Ben used, with honest results."""

    def setUp(self):
        import types
        Denied = type('AccessDenied', (Exception,), {}); NoSuch = type('NoSuchProcess', (Exception,), {})
        self.calls = []
        procs = {11: 'Creative Cloud.exe', 12: 'Creative Cloud Helper.exe', 13: 'Creative Cloud Helper.exe',
                 21: 'AdobeUpdateService.exe', 31: 'chrome.exe', 32: 'chrome.exe'}
        denied = {21, 32}
        test = self
        class P:
            def __init__(self, pid): self.pid = pid; self.info = {'name': procs[pid]}
            def terminate(self):
                if self.pid in denied: raise Denied()
                test.calls.append(('end', self.pid))
            def nice(self, v):
                if self.pid in denied: raise Denied()
                test.calls.append(('nice', self.pid))
        fake = types.SimpleNamespace(process_iter=lambda attrs=None: [P(p) for p in procs], Process=P,
                                     Error=Exception, AccessDenied=Denied, NoSuchProcess=NoSuch, BELOW_NORMAL_PRIORITY_CLASS=16384)
        self.real = H.psutil; H.psutil = fake

    def tearDown(self): H.psutil = self.real

    def test_names(self):
        # exe, exe without .exe, the friendly name it was shown as, any case
        for name in ('creative cloud.exe', 'Creative Cloud.exe', 'creative cloud', 'Creative cloud', 'CREATIVE CLOUD'):
            self.assertEqual(H.find_app(name), ('creative cloud.exe', [11]), name)
        self.assertEqual(H.find_app('creative cloud helper'), ('creative cloud helper.exe', [12, 13]))
        self.assertEqual(H.find_app('photoshop'), ('photoshop', []))
        self.assertEqual(H.find_app(''), ('', []))

    def test_close(self):
        r = H.close_app('Creative Cloud Helper')
        self.assertEqual((r['exe'], r['found'], r['closed'], r['denied']), ('creative cloud helper.exe', 2, 2, 0))
        self.assertEqual(H.close_message(r), 'Asked Creative cloud helper to close (2 processes).')
        r = H.close_app('photoshop.exe')
        self.assertEqual(r['found'], 0); self.assertIn("isn't running", H.close_message(r))
        r = H.close_app('adobeupdateservice')                 # runs with admin rights: found, but Windows says no
        self.assertEqual((r['found'], r['closed'], r['denied']), (1, 0, 1))
        msg = H.close_message(r); self.assertIn("didn't let JARVIS close it", msg); self.assertNotIn("isn't running", msg)
        r = H.close_app('chrome')                              # some closed, some not
        self.assertEqual((r['closed'], r['denied']), (1, 1)); self.assertIn('1 of 2', H.close_message(r))
        with self.assertRaises(ValueError): H.close_app('explorer.exe')
        self.assertEqual(H.end_app('creative cloud'), 1)     # the old call still returns how many closed

    def test_lower(self):
        r = H.lower_app('creative cloud helper')
        self.assertEqual((r['found'], r['changed'], r['denied']), (2, 2, 0))
        self.assertEqual(H.lower_priority('creative cloud helper'), 2)
        r = H.lower_app('AdobeUpdateService'); self.assertEqual((r['changed'], r['denied']), (0, 1))
        self.assertIn("didn't let JARVIS", H.lower_message(r))
        self.assertIn("isn't running", H.lower_message(H.lower_app('nothing.exe')))

if __name__ == '__main__':
    unittest.main()
