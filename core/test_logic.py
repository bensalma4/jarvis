import unittest,tempfile
from pathlib import Path
from datetime import datetime, timezone, timedelta
from jarvis import Store
from habits import learn

def dt(d,h=9,m=0): return datetime(2026,11,d,h,m).astimezone()  # local wall-clock time, any timezone

class Tests(unittest.TestCase):
    def test_generic_routines_and_sequences(self):
        events=[]
        for d in (16,17,18,19,20):
            events += [(dt(d), 'editor.exe'),(dt(d,9,5),'browser.exe'),(dt(d,13),'photos.exe')]
        model=learn(events,dt(23))
        self.assertIn(('editor.exe',540,5,False),model['routines'])
        self.assertIn(('editor.exe','browser.exe',5,5),model['sequences'])
        self.assertFalse(any('browser.exe' in r[:2] for r in learn(events,dt(23),{'browser.exe'})['sequences']))
        self.assertFalse(learn(events[:3],dt(23))['routines'])
    def test_lapse_requires_observed_days(self):
        events=[(dt(d),'old.exe') for d in (16,17,18,19)]
        self.assertFalse(learn(events,dt(30))['lapses'])
        events += [(dt(d),'other.exe') for d in (23,24,25,26)]
        self.assertIn(('old.exe',11,4),learn(events,dt(30))['lapses'])
    def test_midnight_cluster(self):
        events=[(dt(16,23,55),'night.exe'),(dt(17,0,5),'night.exe'),(dt(18,0,0),'night.exe')]
        self.assertIn(('night.exe',0,3,False),learn(events,dt(19))['routines'])
    def test_existing_schema_and_feedback(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'old.sqlite3'; db=sqlite3.connect(f)
            db.execute('CREATE TABLE activity (id INTEGER PRIMARY KEY, ts TEXT NOT NULL, app TEXT NOT NULL)')
            db.execute('INSERT INTO activity(ts,app) VALUES (?,?)',(dt(23).isoformat(),'app.exe')); db.commit(); db.close()
            s=Store(f); self.assertEqual(s.last_app(),'app.exe'); self.assertTrue(s.seen_today('app.exe',dt(23,12)))
            s.feedback('routine:app.exe',False,dt(23)); self.assertFalse(s.muted('routine:app.exe',dt(24)))
            s.feedback('routine:app.exe',False,dt(24)); self.assertTrue(s.muted('routine:app.exe',dt(25))); self.assertFalse(s.muted('routine:app.exe',dt(30)+timedelta(days=2)))
            s.save_task('continue draft','app.exe'); self.assertEqual(s.tasks()[0][1],'continue draft'); s.finish_task(s.tasks()[0][0]); self.assertFalse(s.tasks())
            s.put('enabled','1'); s.clear(); self.assertEqual(s.get('enabled'),'1'); self.assertFalse(s.events(dt(24))); s.db.close()
if __name__=='__main__': unittest.main()
