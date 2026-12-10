import os, tempfile, unittest, sqlite3
from datetime import datetime, timedelta, timezone
import phone

T0 = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)
iso = lambda dt: dt.isoformat()

class PhoneEvents(unittest.TestCase):
    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), 'j.db')

    def test_store_once_and_read_a_day(self):
        ev = [{'id': 'a1:1', 'kind': 'stay', 'start': iso(T0), 'end': iso(T0 + timedelta(hours=2)), 'place': 'Office',
               'lat': 32.08, 'lon': 34.78},
              {'id': 'a1:2', 'kind': 'note', 'start': iso(T0 + timedelta(hours=3)), 'text': 'Call the broker about margin'},
              {'id': 'a1:3', 'kind': 'chat', 'start': iso(T0 + timedelta(hours=4)), 'text': 'Asked about gold news'}]
        self.assertEqual(phone.store(self.db, ev), 3)
        self.assertEqual(phone.store(self.db, ev), 0, 'applied once')
        day = phone.day(self.db, T0 - timedelta(hours=1), T0 + timedelta(hours=23))
        self.assertEqual([e['kind'] for e in day], ['stay', 'note', 'chat'])
        self.assertEqual(day[0]['place'], 'Office'); self.assertIn('end', day[0])
        with sqlite3.connect(self.db) as db:
            cols = [r[1] for r in db.execute('PRAGMA table_info(phone_events)')]
        self.assertNotIn('lat', cols, 'coordinates are never kept')

    def test_bad_events_are_dropped(self):
        bad = [{'id': 'x', 'kind': 'stay', 'start': iso(T0)},                       # id not device:seq
               {'id': 'a1:9', 'kind': 'photo', 'start': iso(T0)},                   # unknown kind
               {'id': 'a1:10', 'kind': 'note', 'start': 'yesterday', 'text': 'x'},  # not a time
               {'id': 'a1:11', 'kind': 'note', 'start': iso(T0), 'text': 'x' * 2001},
               'not a dict']
        self.assertEqual(phone.store(self.db, bad), 0)
        self.assertEqual(phone.store(self.db, None), 0)

class Timeline(unittest.TestCase):
    def test_away_in_the_days_timeline(self):
        import context
        db = os.path.join(tempfile.mkdtemp(), 'j.db')
        with sqlite3.connect(db) as c:
            c.execute('CREATE TABLE focus (start TEXT, end TEXT, app TEXT, title TEXT, seconds REAL)')
        local = datetime.now().astimezone().replace(hour=10, minute=0, second=0, microsecond=0)
        phone.store(db, [{'id': 'a1:1', 'kind': 'note', 'start': local.isoformat(), 'text': 'Buy coffee'}])
        ctx = context.Context(type('A', (), {})(), db)
        tl = ctx.timeline('today')
        self.assertEqual(tl['away'], [{'kind': 'note', 'time': '10:00', 'text': 'Buy coffee'}])
        self.assertNotIn('away', ctx.timeline('yesterday'), 'only when there is something')

if __name__ == '__main__':
    unittest.main()
