import unittest, tempfile
from pathlib import Path
from datetime import datetime, timedelta, timezone
import routines as R

def local(y, mo, d, h, mi):
    return datetime(y, mo, d, h, mi).astimezone()

class TestRoutines(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.r = R.Routines(Path(self.tmp.name) / 'm.sqlite3')
    def tearDown(self): self.tmp.cleanup()

    def test_validation_only_safe(self):
        with self.assertRaisesRegex(R.RoutineError, 'safe'):
            self.r.save({'trigger': {'type': 'startup'}, 'actions': [{'type': 'close_app', 'app': 'x.exe'}]})
        with self.assertRaisesRegex(R.RoutineError, 'HH:MM'):
            self.r.save({'trigger': {'type': 'time', 'at': '9am', 'days': 'daily'}, 'actions': [{'type': 'open_app', 'app': 'a.exe'}]})
        with self.assertRaisesRegex(R.RoutineError, 'at least one'): self.r.save({'trigger': {'type': 'startup'}, 'actions': []})
        rid = self.r.save({'trigger': {'type': 'startup'}, 'actions': [{'type': 'open_app', 'app': 'code.exe'}]})
        self.assertEqual(self.r.get(rid)['name'], 'When JARVIS starts')
        self.assertEqual(R.describe(self.r.get(rid)), 'When JARVIS starts: Open VS Code')

    def test_time_trigger_window_days_and_once(self):
        rid = self.r.save({'trigger': {'type': 'time', 'at': '09:35', 'days': 'weekdays'}, 'actions': [{'type': 'open_app', 'app': 'chrome.exe'}]})
        mon = local(2026, 11, 30, 9, 40)                         # Monday
        self.assertEqual([x['id'] for x in self.r.due(mon)], [rid])
        self.assertEqual(self.r.due(local(2026, 11, 30, 9, 30)), [])        # too early
        self.assertEqual(self.r.due(local(2026, 11, 30, 9, 51)), [])        # window passed
        self.assertEqual(self.r.due(local(2026, 11, 29, 9, 40)), [])        # Sunday
        self.r.mark_run(rid, mon); self.assertEqual(self.r.due(local(2026, 11, 30, 9, 45)), [])     # once a day
        self.assertEqual(len(self.r.due(local(2026, 12, 1, 9, 36))), 1)     # next day again
        self.r.set_enabled(rid, False); self.assertEqual(self.r.due(local(2026, 12, 1, 9, 36)), [])

    def test_after_app_and_startup(self):
        a = self.r.save({'trigger': {'type': 'after_app', 'app': 'chrome.exe'}, 'actions': [{'type': 'open_app', 'app': 'ninjatrader.exe'}]})
        s = self.r.save({'trigger': {'type': 'startup'}, 'actions': [{'type': 'remind', 'minutes': 5, 'text': 'Plan the day'}]})
        now = local(2026, 11, 30, 10, 0)
        self.assertEqual([x['id'] for x in self.r.due(now, opened_app='chrome.exe')], [a])
        self.assertEqual(self.r.due(now, opened_app='code.exe'), [])
        self.r.mark_run(a, now); self.assertEqual(self.r.due(now + timedelta(minutes=30), opened_app='chrome.exe'), [])
        self.assertEqual(len(self.r.due(now + timedelta(minutes=61), opened_app='chrome.exe')), 1)
        self.assertEqual([x['id'] for x in self.r.due(now, startup=True)], [s])

    def test_proposals_grouping_and_memory(self):
        learned = {'routines': [('chrome.exe', 575, 5, False), ('ninjatrader.exe', 582, 4, False), ('code.exe', 840, 6, False), ('game.exe', 1200, 3, True)],
                   'sequences': [('chrome.exe', 'tradingview.exe', 4, 5), ('code.exe', 'unknown.exe', 5, 5)], 'lapses': []}
        can_open = lambda a: a != 'unknown.exe'
        props = self.r.proposals(learned, can_open)
        keys = [p['key'] for p in props]
        morning = next(p for p in props if 'chrome.exe+ninjatrader.exe' in p['key'])
        self.assertEqual(morning['routine']['trigger'], {'type': 'time', 'at': '09:30', 'days': 'weekdays'})
        self.assertEqual([a['app'] for a in morning['routine']['actions']], ['chrome.exe', 'ninjatrader.exe'])
        self.assertIn('around 09:35', morning['why'])
        self.assertIn('time:weekends:game.exe', keys); self.assertIn('after:chrome.exe:tradingview.exe', keys)
        self.assertFalse(any('unknown' in k for k in keys))
        # approve one, dismiss one -> neither comes back; approved app is covered
        self.r.save(morning['routine']); self.r.set_proposal(morning['key'], 'created'); self.r.set_proposal('time:weekends:game.exe', 'dismissed')
        keys2 = [p['key'] for p in self.r.proposals(learned, can_open)]
        self.assertNotIn(morning['key'], keys2); self.assertNotIn('time:weekends:game.exe', keys2); self.assertIn('time:weekdays:code.exe', keys2)

    def test_declined_idea_stays_declined_when_the_group_shifts(self):
        # Declined "Chrome + NinjaTrader on weekdays"; later habits group NinjaTrader with Excel (a new key): it
        # mustn't come back with NinjaTrader in it, and an unrelated idea still comes.
        can_open = lambda a: True
        learned = {'routines': [('chrome.exe', 575, 5, False), ('ninjatrader.exe', 582, 4, False), ('code.exe', 840, 6, False)], 'sequences': [], 'lapses': []}
        first = next(p for p in self.r.proposals(learned, can_open) if 'ninjatrader' in p['key'])
        self.r.dismiss(first['key'])
        later = {'routines': [('ninjatrader.exe', 580, 6, False), ('excel.exe', 585, 5, False), ('code.exe', 840, 6, False)], 'sequences': [], 'lapses': []}
        props = self.r.proposals(later, can_open)
        self.assertFalse(any('ninjatrader' in p['key'] for p in props), [p['key'] for p in props])
        self.assertTrue(any(p['key'] == 'time:weekdays:excel.exe' for p in props), 'Excel alone may still be offered')
        self.assertTrue(any('code.exe' in p['key'] for p in props))
        # weekends are a different habit: not covered by a weekday decline
        wk = {'routines': [('ninjatrader.exe', 600, 4, True)], 'sequences': [], 'lapses': []}
        self.assertTrue(any(p['key'] == 'time:weekends:ninjatrader.exe' for p in self.r.proposals(wk, can_open)))
        # an after-app idea: its own key, dismissed exactly
        seq = {'routines': [], 'sequences': [('chrome.exe', 'tradingview.exe', 4, 5)], 'lapses': []}
        k = self.r.proposals(seq, can_open)[0]['key']; self.r.dismiss(k)
        self.assertEqual(self.r.proposals(seq, can_open), [])

if __name__ == '__main__': unittest.main()
