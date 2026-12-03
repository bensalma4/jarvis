import unittest, tempfile, os, time, sqlite3
from pathlib import Path
import files as F

def make(root, name, size=100, day='2026-11-20 10:00'):
    p = Path(root) / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(os.urandom(size))
    t = time.mktime(time.strptime(day, '%Y-%m-%d %H:%M')); os.utime(p, (t, t)); return p

class TestFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.card = self.root / 'card' / 'DCIM' / '100_FUJI'
        make(self.card, 'DSCF0001.RAF', 300, '2026-11-20 09:00'); make(self.card, 'DSCF0001.JPG', 200, '2026-11-20 09:00')
        make(self.card, 'DSCF0001.xmp', 10, '2026-11-25 09:00')        # sidecar (later date) follows its photo
        make(self.card, 'DSCF0002.JPG', 200, '2026-11-21 18:30'); make(self.card, 'DSCF0003.MOV', 500, '2026-11-21 19:00')
        make(self.card, 'notes.txt', 5, '2026-11-21 19:00')
        self.db = self.root / 'm.sqlite3'; self.jobs = F.Jobs(self.db, self.root / 'data')
    def tearDown(self): self.tmp.cleanup()

    def test_summary(self):
        s = F.summarize(self.root / 'card')
        self.assertEqual(s['files'], 6); self.assertEqual(s['by_type']['Photos'], 2); self.assertEqual(s['by_type']['RAW'], 1)
        self.assertEqual(s['oldest'][:10], '2026-11-20'); self.assertEqual(s['subfolders'], ['DCIM'])

    def test_copy_sorted_by_type_then_day_and_undo(self):
        dest = self.root / 'D'; dest.mkdir()
        make(dest / 'Shoot' / 'Photos' / '2026-11-20', 'DSCF0001.JPG', 7)        # already there -> must not be overwritten
        p = F.plan({'source': str(self.card.parent.parent), 'destination': str(dest), 'new_folder': 'Shoot', 'mode': 'copy',
                    'organize': 'type_day', 'include': ['raw', 'photos', 'video']})
        v = p['preview']
        self.assertEqual(v['action'], 'Copy 5 files (1 KB)')          # 4 media + sidecar, not notes.txt
        self.assertEqual(v['renamed_to_avoid_overwrite'], 1); self.assertEqual(v['originals'], 'kept')
        dsts = {Path(i['dst']).relative_to(dest / 'Shoot').as_posix() for i in p['items']}
        self.assertIn('RAW/2026-11-20/DSCF0001.RAF', dsts); self.assertIn('Photos/2026-11-20/DSCF0001 (2).JPG', dsts)
        self.assertIn('Video/2026-11-21/DSCF0003.MOV', dsts)
        self.assertIn('RAW/2026-11-20/DSCF0001.xmp', dsts)              # sidecar next to the RAW of the same name
        job = self.jobs.start(p, wait=True)
        self.assertEqual(job.state()['status'], 'done'); self.assertEqual(job.done_files, 5); self.assertEqual(job.errors, [])
        self.assertEqual((dest / 'Shoot/Photos/2026-11-20/DSCF0001.JPG').stat().st_size, 7)     # untouched
        self.assertEqual((dest / 'Shoot/RAW/2026-11-20/DSCF0001.RAF').read_bytes(), (self.card / 'DSCF0001.RAF').read_bytes())
        self.assertTrue((self.card / 'DSCF0001.RAF').exists())                                   # copy keeps originals
        self.assertFalse(list(dest.rglob('*.jarvis-part')))
        self.assertEqual(self.jobs.recent()[0]['status'], 'done')
        u = self.jobs.undo(job.id, wait=True); self.assertEqual(u.errors, [])
        left = sorted(x.relative_to(dest).as_posix() for x in dest.rglob('*') if x.is_file())
        self.assertEqual(left, ['Shoot/Photos/2026-11-20/DSCF0001.JPG'])                         # only the pre-existing file
        self.assertFalse((dest / 'Shoot/RAW').exists()); self.assertEqual(self.jobs.recent()[0]['status'], 'undone')

    def _move(self, dest):
        p = F.plan({'source': str(self.card), 'destination': str(dest), 'new_folder': 'Trip', 'mode': 'move', 'organize': 'day'})
        job = self.jobs.start(p, wait=True)
        self.assertEqual(job.errors, []); self.assertFalse(any(self.card.iterdir()))           # originals gone after verified move
        self.assertEqual(sorted(x.name for x in (dest / 'Trip').iterdir()), ['2026-11-20', '2026-11-21'])
        u = self.jobs.undo(job.id, wait=True); self.assertEqual(u.errors, [])
        self.assertEqual(len(list(self.card.iterdir())), 6); self.assertFalse((dest / 'Trip').exists())
        return p

    def test_move_same_drive(self):
        p = self._move(self.root / 'Archive'); self.assertTrue(p['same_volume']); self.assertIn('same drive', p['preview']['originals'])

    @unittest.skipUnless(Path('/dev/shm').is_dir() and os.stat('/dev/shm').st_dev != os.stat(tempfile.gettempdir()).st_dev, 'needs 2 file systems')
    def test_move_other_drive(self):
        with tempfile.TemporaryDirectory(dir='/dev/shm') as other:
            p = self._move(Path(other)); self.assertFalse(p['same_volume']); self.assertIn('verified copy', p['preview']['originals'])

    def test_guards(self):
        with self.assertRaisesRegex(F.FileError, 'copy'): F.plan({'source': str(self.card), 'destination': str(self.root), 'organize': 'day'})
        with self.assertRaisesRegex(F.FileError, 'does not exist'): F.plan({'source': str(self.root / 'nope'), 'destination': str(self.root), 'mode': 'copy'})
        with self.assertRaisesRegex(F.FileError, 'protected'):
            F.plan({'source': str(self.card), 'destination': str(self.root / 'x'), 'mode': 'copy'}, extra_forbidden=[self.root / 'x'])
        with self.assertRaisesRegex(F.FileError, 'No files'): F.plan({'source': str(self.card), 'destination': str(self.root / 'o'), 'mode': 'copy', 'date_from': '2030-01-01'})
        with self.assertRaisesRegex(F.FileError, 'not allow'): F.plan({'source': str(self.card), 'destination': str(self.root), 'new_folder': 'a:b', 'mode': 'copy'})
        with self.assertRaisesRegex(F.FileError, 'organize'): F.plan({'source': str(self.card), 'destination': str(self.root), 'mode': 'copy', 'organize': 'color'})

    def test_sort_in_place_and_preview_lines(self):
        p = F.plan({'source': str(self.card), 'destination': str(self.card), 'mode': 'move', 'organize': 'type'})
        self.jobs.start(p, wait=True)
        self.assertEqual(sorted(x.name for x in self.card.iterdir()), ['Documents', 'Photos', 'RAW', 'Video'])
        self.assertTrue(any(l.startswith('Move 6 files') for l in F.preview_lines(p)))

    def test_undo_keeps_changed_copies(self):
        dest = self.root / 'C'
        p = F.plan({'source': str(self.card), 'destination': str(dest), 'mode': 'copy'}); job = self.jobs.start(p, wait=True)
        (dest / 'notes.txt').write_text('edited by Ben after the copy')
        u = self.jobs.undo(job.id, wait=True)
        self.assertTrue((dest / 'notes.txt').exists()); self.assertEqual(len(u.errors), 1)

if __name__ == '__main__': unittest.main()
