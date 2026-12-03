import unittest, tempfile, json, sqlite3
from pathlib import Path
from datetime import datetime, timedelta, timezone, date
import memory as M


class TestMemory(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.path = Path(self.tmp.name) / 'm.sqlite3'
        self.m = M.Memory(self.path)
    def tearDown(self): self.tmp.cleanup()

    def age(self, mid, days):
        t = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        with sqlite3.connect(self.path) as db: db.execute('UPDATE memory SET last_seen=? WHERE id=?', (t, mid))

    def test_add_dedupe_and_clean(self):
        a, new = self.m.add('preference', 'Sorts camera files by day\n\u202einto D:\\Photos', 'ben')
        self.assertTrue(new); self.assertEqual(self.m.get(a)['text'], 'Sorts camera files by day into D:\\Photos')
        b, new = self.m.add('preference', 'sorts camera files by day into D:\\Photos.', 'learned')
        self.assertEqual((a, new), (b, False)); self.assertEqual(self.m.get(a)['seen'], 2)
        self.assertEqual(self.m.get(a)['source'], 'ben')              # learned never overrides Ben
        with self.assertRaises(M.MemError): self.m.add('fact', 'x')
        self.assertEqual(self.m.get(self.m.add('weird', 'Has a second drive D:')[0])['kind'], 'fact')

    def test_ben_confirms_learned_item(self):
        a, _ = self.m.add('habit', 'Seems to work late evenings', 'learned')
        self.m.add('habit', 'seems to work late evenings', 'ben')
        self.assertEqual(self.m.get(a)['source'], 'ben')

    def test_remove_learned_is_remembered_as_rejected(self):
        a, _ = self.m.add('project', 'Builds TradeLens in VS Code', 'learned')
        b, _ = self.m.add('fact', 'Has a second drive D:', 'ben')
        self.m.remove(a); self.m.remove(b)
        self.assertEqual(self.m.items(), []); self.assertEqual(self.m.rejected(), ['Builds TradeLens in VS Code'])
        ch = self.m.apply([{'op': 'add', 'kind': 'project', 'text': 'Builds TradeLens in VS Code!'}], '2026-11-30')
        self.assertEqual(ch, []); self.assertEqual(self.m.items(), [])
        # Ben saying it himself brings it back and clears the rejection
        self.m.add('project', 'Builds TradeLens in VS Code', 'ben')
        self.assertEqual(self.m.rejected(), []); self.assertEqual(len(self.m.items()), 1)

    def test_apply_rules(self):
        ben, _ = self.m.add('preference', 'Prefers copy over move for camera cards', 'ben')
        old, _ = self.m.add('habit', 'Seems to start work around 09:00', 'learned')
        ops = [{'op': 'add', 'kind': 'project', 'text': 'Works on JARVIS (Python) in VS Code', 'evidence': '3h of jarvis.py'},
               {'op': 'update', 'id': ben, 'text': 'Prefers move'},           # Ben's item: not rewritten
               {'op': 'retire', 'id': ben},                                    # ... nor retired
               {'op': 'confirm', 'id': ben},
               {'op': 'update', 'id': old, 'text': 'Usually starts work around 10:00'},
               {'op': 'add', 'kind': 'fact', 'text': 'x'},                    # too short
               {'op': 'confirm', 'id': 999}, 'junk', {'op': 'add', 'text': None}]
        ch = self.m.apply(ops, '2026-11-30')
        self.assertEqual(len(ch), 2)
        self.assertEqual(self.m.get(ben)['text'], 'Prefers copy over move for camera cards'); self.assertEqual(self.m.get(ben)['seen'], 2)
        self.assertEqual(self.m.get(old)['text'], 'Usually starts work around 10:00')
        self.assertTrue(any(r['kind'] == 'project' and r['evidence'].startswith('2026-11-30') for r in self.m.items()))
        self.m.apply([{'op': 'retire', 'id': old}], '2026-12-01')
        self.assertEqual(self.m.get(old)['status'], 'retired')
        words = ['Uses a standing desk', 'Keeps RAW files on drive E', 'Edits video in DaVinci Resolve', 'Trades micro gold futures',
                 'Writes indicators in NinjaScript', 'Plans trips with a map tool', 'Has two monitors', 'Backs up photos weekly',
                 'Skates on weekends', 'Reads ICT material', 'Builds HTML trading tools', 'Uses Hebrew keyboard layout',
                 'Runs Windows 11', 'Shoots with a Fujifilm camera', 'Exports reels for Instagram']
        many = [{'op': 'add', 'kind': 'fact', 'text': w} for w in words]
        self.assertEqual(len(self.m.apply(many, '2026-12-01')), M.MAX_ADDS_PER_DIGEST)

    def test_fading_and_prompt(self):
        a, _ = self.m.add('habit', 'Seems to trade in the London session', 'learned')
        b, _ = self.m.add('fact', 'Uses NinjaTrader for futures', 'ben')
        self.age(a, M.STALE_DAYS + 1); self.age(b, 400)
        items = {r['id']: r for r in self.m.items()}
        self.assertTrue(items[a]['stale']); self.assertFalse(items[b]['stale'])     # Ben's items never fade
        block = self.m.prompt_block()
        self.assertIn(f'#{b} [fact, Ben said] Uses NinjaTrader', block); self.assertNotIn('London', block)
        self.assertEqual([r['id'] for r in self.m.search('london')], [a])
        self.age(a, M.RETIRE_DAYS + 1); self.assertEqual(self.m.retire_old(), 1)
        self.assertEqual([r['id'] for r in self.m.items()], [b])

    def test_pending_days(self):
        today = date(2026, 12, 1)
        days = self.m.pending_days(today, lambda d: d != '2026-11-29')
        self.assertEqual(days, ['2026-11-28', '2026-11-30'])
        self.m.mark_digest('2026-11-30', 'done'); self.m.mark_digest('2026-11-28', 'partial')
        self.assertEqual(self.m.pending_days(today, lambda d: True), ['2026-11-28', '2026-11-29'])

    def test_learn_day(self):
        self.m.add('project', 'Builds TradeLens', 'learned')
        seen = {}
        def complete(system, messages, tools, tool_choice):
            seen['system'] = system; seen['data'] = json.loads(messages[0]['content'][0]['text']); seen['choice'] = tool_choice
            return {'content': [{'type': 'tool_use', 'name': 'update_memory', 'id': 't', 'input': {'ops': [
                {'op': 'confirm', 'id': 1}, {'op': 'add', 'kind': 'preference', 'text': 'Last time sorted camera files by day into D:\\Photos'}]}}]}, 0.0012
        tl = {'sessions': [{'time': '21:00-23:00', 'apps': [{'app': 'VS Code'}], 'windows': [{'title': f'file{i}.py'} for i in range(8)]}], 'total_active': '2h'}
        ch = M.learn_day(self.m, '2026-11-30', tl, [{'kind': 'copy'}], ['תמיין לי את התמונות'], complete)
        self.assertEqual(ch, ['Learned: Last time sorted camera files by day into D:\\Photos'])
        self.assertEqual(seen['choice'], {'type': 'tool', 'name': 'update_memory'})
        self.assertEqual(seen['data']['weekday'], 'Monday'); self.assertEqual(seen['data']['memory'][0]['id'], 1)
        self.assertEqual(seen['data']['ben_questions_to_jarvis'], ['תמיין לי את התמונות'])
        self.assertTrue(self.m.digested('2026-11-30')); self.assertEqual(self.m.last_digest()['cost'], 0.0012)
        # today (in progress) is marked partial, so the finished day is learned again later
        M.learn_day(self.m, '2026-12-01', {'sessions': []}, [], [], complete, final=False)
        self.assertFalse(self.m.digested('2026-12-01'))

    def test_digest_input_trimmed(self):
        tl = {'sessions': [{'time': str(i), 'windows': [{'title': 'x' * 150} for _ in range(10)]} for i in range(60)]}
        text = M.digest_input('2026-11-30', tl, [], [], self.m)
        self.assertLessEqual(len(text), M.MAX_DIGEST_CHARS); self.assertTrue(json.loads(text)['work_sessions'])


if __name__ == '__main__':
    unittest.main()
