import unittest, tempfile, hashlib, io, os, time
from datetime import datetime, timedelta, timezone
from pathlib import Path
import app_update as U

PUB = '2026-12-01T19:52:48Z'
DATA = b'x' * 1000


def releases():
    return [{'tag_name': 'jarvis-build-9', 'draft': True, 'published_at': PUB, 'assets': [{'name': 'JARVIS_0.1.54_x64-setup.exe'}]},
            {'tag_name': 'other', 'draft': False, 'published_at': PUB, 'assets': [{'name': 'notes.txt'}]},
            {'tag_name': 'jarvis-build-2', 'name': '', 'html_url': 'https://github.com/bensalma4/jarvis/releases/tag/jarvis-build-2',
             'draft': False, 'prerelease': True, 'published_at': PUB,
             'assets': [{'name': 'JARVIS_0.1.54_x64-setup.exe', 'size': len(DATA),
                         'digest': 'sha256:' + hashlib.sha256(DATA).hexdigest(),
                         'browser_download_url': 'https://github.com/bensalma4/jarvis/releases/download/jarvis-build-2/JARVIS_0.1.54_x64-setup.exe'}]}]


class TestAppUpdate(unittest.TestCase):
    def test_latest(self):
        r = U.latest(fetch=lambda url: releases())
        self.assertEqual(r['tag'], 'jarvis-build-2'); self.assertEqual(r['title'], 'jarvis-build-2')
        self.assertEqual(r['size'], 1000); self.assertEqual(r['sha256'], hashlib.sha256(DATA).hexdigest())
        self.assertEqual(r['published'], datetime(2026, 12, 1, 19, 52, 48, tzinfo=timezone.utc))
        self.assertIsNone(U.latest(fetch=lambda url: releases()[:2]))

    def test_latest_is_by_date_not_list_order(self):
        # GitHub's list isn't in date order (build-10 came after build-9 and build-8 in it): the newest by date wins.
        def rel(n, when):
            return {'tag_name': f'jarvis-build-{n}', 'draft': False, 'published_at': when,
                    'assets': [{'name': 'JARVIS_0.2.0_x64-setup.exe', 'size': 1, 'browser_download_url': f'https://github.com/x/{n}'}]}
        lst = [rel(9, '2026-12-03T04:49:00Z'), rel(8, '2026-12-03T03:55:00Z'), rel(10, '2026-12-03T07:20:00Z'), rel(7, '2026-12-02T14:00:00Z')]
        self.assertEqual(U.latest(fetch=lambda url: lst)['tag'], 'jarvis-build-10')
        lst.append({'tag_name': 'jarvis-build-11', 'draft': False, 'published_at': None, 'assets': lst[0]['assets']})  # not published
        self.assertEqual(U.latest(fetch=lambda url: lst)['tag'], 'jarvis-build-10')

    def test_installed_and_newer(self):
        rel = U.latest(fetch=lambda url: releases()); t = rel['published']
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(U.installed_time([d]))
            exe = Path(d) / 'JARVIS.exe'; exe.write_bytes(b'')
            old = (t - timedelta(days=1)).timestamp(); os.utime(exe, (old, old))
            self.assertEqual(U.installed_time([d]), datetime.fromtimestamp(old, timezone.utc))
        self.assertFalse(U.is_newer(rel, None, None))                                   # not installed: no nagging
        self.assertTrue(U.is_newer(rel, None, t - timedelta(days=1)))                   # installed before it came out
        self.assertFalse(U.is_newer(rel, None, t + timedelta(minutes=5)))               # installed by hand right after
        self.assertFalse(U.is_newer(rel, 'jarvis-build-2', t))                          # we installed this one
        self.assertFalse(U.is_newer(rel, 'jarvis-build-2', t + timedelta(minutes=3)))
        self.assertTrue(U.is_newer(rel, 'jarvis-build-2', t - timedelta(days=3)))       # its installer never finished: offer again
        with tempfile.TemporaryDirectory() as d:                                        # the install time is uninstall.exe's
            for n, when in (('roamies.exe', t - timedelta(minutes=20)), ('uninstall.exe', t + timedelta(minutes=30))):
                p = Path(d) / n; p.write_bytes(b''); os.utime(p, (when.timestamp(), when.timestamp()))
            self.assertEqual(U.installed_time([d]), datetime.fromtimestamp((t + timedelta(minutes=30)).timestamp(), timezone.utc))
        self.assertTrue(U.is_newer(rel, 'jarvis-build-1', t - timedelta(hours=1)))
        self.assertFalse(U.is_newer(rel, None, t - timedelta(days=1), skipped='jarvis-build-2'))
        self.assertTrue(U.install_dirs({'LOCALAPPDATA': 'C:\\L'})[0].name == 'JARVIS')
        # the installed version decides when it is known: build 27 installed by hand is not offered again, even
        # though JARVIS last started build 26's installer (Dec 14, 2026)
        r27 = dict(rel, tag='jarvis-build-27', name='JARVIS_0.3.6_x64-setup.exe')
        self.assertEqual(U.release_version(r27), (0, 3, 6))
        self.assertFalse(U.is_newer(r27, 'jarvis-build-26', t, installed_ver='0.3.6'))
        self.assertTrue(U.is_newer(r27, 'jarvis-build-27', t + timedelta(days=1), installed_ver='0.3.5'))   # its install didn't land
        self.assertTrue(U.is_newer(dict(r27, name='JARVIS_0.3.10_x64-setup.exe'), None, None, installed_ver='0.3.9'))
        self.assertFalse(U.is_newer(r27, None, None, installed_ver='0.4.0'))
        self.assertFalse(U.is_newer(r27, None, None, skipped='jarvis-build-27', installed_ver='0.3.5'))
        self.assertIsNone(U.version_tuple('garbage'))

    def test_download(self):
        rel = U.latest(fetch=lambda url: releases()); seen = []
        with tempfile.TemporaryDirectory() as d:
            p = U.download(rel, d, opener=lambda u: io.BytesIO(DATA), progress=lambda g, t: seen.append(g))
            self.assertEqual(p.read_bytes(), DATA); self.assertEqual(seen[-1], 1000)
            with self.assertRaises(IOError): U.download(rel, d, opener=lambda u: io.BytesIO(DATA[:10]))
            with self.assertRaises(IOError): U.download(rel, d, opener=lambda u: io.BytesIO(b'y' * 1000))
            self.assertFalse(any(Path(d).glob('*.part')))
            with self.assertRaises(ValueError): U.download(dict(rel, url='https://evil.com/x.exe'), d, opener=lambda u: io.BytesIO(DATA))


if __name__ == '__main__':
    unittest.main()
