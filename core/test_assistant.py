import unittest, tempfile, json, sqlite3
from pathlib import Path
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
import assistant as A, ai_engine as eng, context as C, health
from jarvis import Store

def cfg():
    c = eng.defaults(); c['budget'] = 5.0; return c

class FakeContext:
    def brief(self): return 'Monday 22:00; Ben is in VS Code — "TradeLens_9.html"; CPU 20%.'
    def now(self): return {'current_app': 'VS Code'}
    def timeline(self, day): return {'day': day, 'sessions': []}
    def pc_health(self, hours): return {'now': {'cpu_percent': 91}, 'hours': hours}
    def habits(self): return {}
    def saved_tasks(self): return {'tasks': []}

class TestAssistant(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.path = Path(self.tmp.name) / 'm.sqlite3'; Store(self.path)
        self.calls = []
    def tearDown(self): self.tmp.cleanup()
    def make(self, responses, key='k'):
        it = iter(responses)
        def invoke(body, k): self.calls.append(json.loads(json.dumps(body))); return next(it)
        return A.Assistant(self.path, FakeContext(), (lambda: key) if key else (lambda: (_ for _ in ()).throw(KeyError())), cfg, invoke)

    def test_tool_loop_and_history(self):
        a = self.make([
            {'stop_reason': 'tool_use', 'content': [{'type': 'text', 'text': 'checking'}, {'type': 'tool_use', 'id': 't1', 'name': 'get_pc_health', 'input': {'hours': 500}}], 'usage': {'input_tokens': 1000, 'output_tokens': 50}},
            {'stop_reason': 'end_turn', 'content': [{'type': 'text', 'text': 'המחשב עמוס: CPU 91%.'}], 'usage': {'input_tokens': 1200, 'output_tokens': 80}},
            {'stop_reason': 'end_turn', 'content': [{'type': 'text', 'text': 'second'}], 'usage': {'input_tokens': 10, 'output_tokens': 5}},
        ])
        conv = A.new_conversation()
        r = a.ask(conv, 'למה המחשב איטי?')
        self.assertEqual(r['text'], 'המחשב עמוס: CPU 91%.')
        self.assertEqual(r['meta']['tools'][0]['tool'], 'get_pc_health'); self.assertEqual(r['meta']['tools'][0]['result']['hours'], 72)   # clamped
        first, second = self.calls[0], self.calls[1]
        self.assertEqual(first['model'], 'claude-haiku-5-5'); self.assertEqual(first['thinking'], {'type': 'disabled'})
        self.assertIn('TradeLens_9.html', first['system']); self.assertEqual(len(first['tools']), len(A.TOOLS))
        self.assertEqual(second['messages'][-1]['content'][0]['type'], 'tool_result')
        self.assertAlmostEqual(r['meta']['cost'], (2200 * .10 + 130 * .50) / 1e6)
        # second question carries the first exchange as history
        a.ask(conv, 'and now?')
        third = self.calls[2]['messages']
        self.assertEqual([m['role'] for m in third], ['user', 'assistant', 'user'])
        self.assertEqual(len(a.history(conv)), 4)
        self.assertEqual(a.conversations()[0]['title'], 'למה המחשב איטי?')
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM ai_calls WHERE profile='Ask · Claude Haiku'").fetchone()[0], 3)

    def test_screenshot_sent_once_and_sonnet(self):
        a = self.make([{'stop_reason': 'end_turn', 'content': [{'type': 'text', 'text': 'I see an error'}], 'usage': {}},
                       {'stop_reason': 'end_turn', 'content': [{'type': 'text', 'text': 'ok'}], 'usage': {}}])
        conv = A.new_conversation()
        a.ask(conv, 'מה הבעיה?', image_png=b'\x89PNGfake', mode='smart')
        msg = self.calls[0]['messages'][-1]['content']
        self.assertEqual(msg[0]['type'], 'image'); self.assertEqual(self.calls[0]['model'], 'claude-sonnet-5-5')
        self.assertNotIn('thinking', self.calls[0])
        a.ask(conv, 'thanks')
        replay = self.calls[1]['messages'][0]['content']
        self.assertEqual(replay[0], {'type': 'text', 'text': '[screenshot shown earlier]'})      # not re-sent
        self.assertNotIn('PNGfake', json.dumps(a.history(conv)))                               # not stored

    def test_errors(self):
        a = self.make([], key=None)
        with self.assertRaisesRegex(A.AssistantError, 'not connected'): a.ask(A.new_conversation(), 'hi')
        a = self.make([])
        with self.assertRaisesRegex(A.AssistantError, 'Type a question'): a.ask(A.new_conversation(), '  ')
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO ai_calls(ts,profile,model,status,reserved,cost,input_tokens,output_tokens) VALUES(?,?,?,?,?,?,0,0)",
                       (datetime.now(timezone.utc).isoformat(), 'x', 'm', 'ok', 6, 6))
        with self.assertRaisesRegex(A.AssistantError, 'budget'): a.ask(A.new_conversation(), 'hi')

    def test_api_error_and_merge(self):
        def boom(body, key): raise eng.AIError('Provider HTTP 529 (provider overloaded)')
        a = A.Assistant(self.path, FakeContext(), lambda: 'k', cfg, boom)
        conv = A.new_conversation()
        with self.assertRaisesRegex(A.AssistantError, '529'): a.ask(conv, 'one')
        self.assertEqual(A.merge_roles([{'role': 'user', 'content': [1]}, {'role': 'user', 'content': [2]}, {'role': 'assistant', 'content': [3]}]),
                         [{'role': 'user', 'content': [1, 2]}, {'role': 'assistant', 'content': [3]}])
        self.assertEqual(A.merge_roles([{'role': 'assistant', 'content': [0]}, {'role': 'user', 'content': [1]}])[0]['role'], 'user')

class FakeHands:
    def __init__(self): self.ran = []; self.performed = []
    def run(self, a):
        if a['type'] == 'open_app' and a['app'] == 'missing': raise Exception("I don't know where missing is installed yet.")
        self.ran.append(a); return f"Opened {a.get('app')}."
    def describe(self, a): return f"Close {a.get('app')}"
    def validate_routine(self, r):
        if not r.get('actions'): raise ValueError('A routine needs at least one action.')
        return r
    def describe_routine(self, r): return 'At 09:30 on weekdays: Open NinjaTrader'
    def apps(self, q): return {'learned_apps': [{'name': 'NinjaTrader', 'exe': 'ninjatrader.exe'}]}
    def routines_info(self): return {'routines': []}
    def perform(self, kind, data): self.performed.append((kind, data)); return 'done ' + kind

class TestActionsInChat(unittest.TestCase):
    def test_safe_runs_confirm_waits(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'm.sqlite3'; Store(path); hands = FakeHands()
            replies = iter([
                {'stop_reason': 'tool_use', 'content': [
                    {'type': 'tool_use', 'id': '1', 'name': 'open_app', 'input': {'app': 'ninjatrader.exe'}},
                    {'type': 'tool_use', 'id': '2', 'name': 'open_app', 'input': {'app': 'missing'}},
                    {'type': 'tool_use', 'id': '3', 'name': 'close_app', 'input': {'app': 'chrome.exe'}},
                    {'type': 'tool_use', 'id': '4', 'name': 'create_routine', 'input': {'trigger': {'type': 'time', 'at': '09:30', 'days': 'weekdays'}, 'actions': [{'type': 'open_app', 'app': 'ninjatrader.exe'}]}},
                    {'type': 'tool_use', 'id': '5', 'name': 'create_routine', 'input': {'trigger': {'type': 'startup'}, 'actions': []}}], 'usage': {}},
                {'stop_reason': 'end_turn', 'content': [{'type': 'text', 'text': 'פתחתי את NinjaTrader. לסגירת Chrome צריך את האישור שלך.'}], 'usage': {}}])
            seen = []
            a = A.Assistant(path, FakeContext(), lambda: 'k', cfg, lambda body, k: (seen.append(body), next(replies))[1], hands=hands)
            r = a.ask(A.new_conversation(), 'תפתח נינג׳ה ותסגור את כרום')
            self.assertEqual(hands.ran, [{'app': 'ninjatrader.exe', 'type': 'open_app'}])
            self.assertEqual([x['ok'] for x in r['meta']['done']], [True, False])
            labels = [w['label'] for w in r['meta']['waiting']]
            self.assertEqual(labels, ['Close chrome.exe', 'Create routine: At 09:30 on weekdays: Open NinjaTrader'])
            results = {b['tool_use_id']: json.loads(b['content']) for b in seen[1]['messages'][-1]['content']}
            self.assertEqual(results['3']['status'], 'waiting_for_ben'); self.assertIn('error', results['5'])
            self.assertIn('close_app', [t['name'] for t in seen[0]['tools']])
            wid = r['meta']['waiting'][0]['id']
            self.assertEqual(A.confirm(a, wid, False, hands.perform), 'Cancelled: Close chrome.exe'); self.assertEqual(hands.performed, [])
            self.assertEqual(A.confirm(a, wid, True, hands.perform), 'This request expired. Ask again.')     # one click only
            rid = r['meta']['waiting'][1]['id']
            self.assertEqual(A.confirm(a, rid, True, hands.perform), 'done routine'); self.assertEqual(hands.performed[0][0], 'routine')

    def test_read_only_without_hands(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'm.sqlite3'; Store(path); seen = []
            a = A.Assistant(path, FakeContext(), lambda: 'k', cfg, lambda b, k: (seen.append(b), {'stop_reason': 'end_turn', 'content': [{'type': 'text', 'text': 'x'}], 'usage': {}})[1])
            a.ask(A.new_conversation(), 'hi')
            self.assertNotIn('open_app', [t['name'] for t in seen[0]['tools']])

class TestMemoryInChat(unittest.TestCase):
    def test_remember_forget_recall_and_prompt(self):
        import memory as M
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'm.sqlite3'; Store(path); mem = M.Memory(path)
            old, _ = mem.add('habit', 'Seems to sort photos by month', 'learned')
            replies = iter([
                {'stop_reason': 'tool_use', 'content': [
                    {'type': 'tool_use', 'id': '1', 'name': 'remember', 'input': {'kind': 'preference', 'text': 'Sorts camera files by day, never by month'}},
                    {'type': 'tool_use', 'id': '2', 'name': 'forget', 'input': {'id': old}},
                    {'type': 'tool_use', 'id': '3', 'name': 'forget', 'input': {'id': 999}},
                    {'type': 'tool_use', 'id': '4', 'name': 'recall', 'input': {'query': 'camera'}}], 'usage': {}},
                {'stop_reason': 'end_turn', 'content': [{'type': 'text', 'text': 'רשמתי.'}], 'usage': {}},
                {'stop_reason': 'end_turn', 'content': [{'type': 'text', 'text': 'ok'}], 'usage': {}}])
            seen = []
            a = A.Assistant(path, FakeContext(), lambda: 'k', cfg, lambda b, k: (seen.append(json.loads(json.dumps(b))), next(replies))[1], memory=mem)
            r = a.ask(A.new_conversation(), 'אני ממיין תמיד לפי יום, לא לפי חודש')
            self.assertIn(f'#{old} [habit, learned] Seems to sort photos by month', seen[0]['system'])
            self.assertIn('remember', [t['name'] for t in seen[0]['tools']])
            self.assertEqual([x['label'] for x in r['meta']['done']],
                             ['Remembered: Sorts camera files by day, never by month', 'Forgot: Seems to sort photos by month'])
            res = {b['tool_use_id']: json.loads(b['content']) for b in seen[1]['messages'][-1]['content']}
            self.assertIn('error', res['3']); self.assertEqual(res['4']['items'][0]['source'], 'ben')
            self.assertEqual(mem.rejected(), ['Seems to sort photos by month'])
            a.ask(A.new_conversation(), 'hi')
            self.assertIn('[preference, Ben said] Sorts camera files by day', seen[2]['system'])
            self.assertNotIn('by month\n', seen[2]['system'].split('What you know')[1])

    def test_complete_for_background_work(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'm.sqlite3'; Store(path); seen = []
            a = A.Assistant(path, FakeContext(), lambda: 'k', cfg,
                            lambda b, k: (seen.append(b), {'content': [{'type': 'tool_use', 'name': 't', 'input': {}}], 'usage': {'input_tokens': 10000, 'output_tokens': 500}})[1])
            r, cost = a.complete('sys', [{'role': 'user', 'content': [{'type': 'text', 'text': 'x'}]}], [{'name': 't', 'input_schema': {'type': 'object'}}], {'type': 'tool', 'name': 't'})
            self.assertEqual(seen[0]['tool_choice'], {'type': 'tool', 'name': 't'}); self.assertEqual(seen[0]['tools'][0]['name'], 't')
            self.assertAlmostEqual(cost, (10000 * .10 + 500 * .50) / 1e6)
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute("SELECT profile FROM ai_calls").fetchone()[0], 'Memory · Claude Haiku')
            rows = A.usage_by_day(path, 3)                                   # the app's Costs page prices these
            self.assertTrue(rows and rows[0]['calls'] >= 1 and rows[0]['model'].startswith('claude-haiku'), rows)
            self.assertEqual(A.usage_by_day(str(path) + '.missing', 3), [])
            # Sonnet thinks: a forced tool is a 400 there, so it gets auto (the prompt asks for the tool) ...
            r, _ = a.complete('sys', [{'role': 'user', 'content': [{'type': 'text', 'text': 'x'}]}], [{'name': 't', 'input_schema': {'type': 'object'}}], {'type': 'tool', 'name': 't'}, mode='smart')
            self.assertEqual(seen[-1]['tool_choice'], {'type': 'auto'}); self.assertTrue(seen[-1]['model'].startswith('claude-sonnet'))
            # ... and an answer without the tool is an error, so the caller can fall back (learning goes to Haiku)
            b = A.Assistant(path, FakeContext(), lambda: 'k', cfg, lambda b_, k: {'content': [{'type': 'text', 'text': 'Done.'}], 'usage': {}})
            with self.assertRaises(A.AssistantError):
                b.complete('sys', [{'role': 'user', 'content': [{'type': 'text', 'text': 'x'}]}], [{'name': 't', 'input_schema': {'type': 'object'}}], {'type': 'tool', 'name': 't'}, mode='smart')

class TestContext(unittest.TestCase):
    def test_context_reads_local_data(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'm.sqlite3'; s = Store(path); now = datetime.now(timezone.utc)
            s.start_span(now - timedelta(minutes=30), 'code.exe', 'TradeLens_9.html - Visual Studio Code')
            s.extend_span(1, now - timedelta(minutes=1), 29 * 60)
            s.add_health(now - timedelta(minutes=20), 70, 60, 'resolve.exe', 55)
            s.save_task('Fix ZoneMarker label', None)
            snap = health.Snapshot(0, 33, 61, 8 * 1024 ** 3, 16 * 1024 ** 3, [health.AppUsage('resolve.exe', 20, 3 * 1024 ** 3, [1])], 10 * 1024 ** 3, 500 * 1024 ** 3)
            app = SimpleNamespace(span=(1, 'code.exe', 'x'), current_title='TradeLens_9.html - Visual Studio Code', snap=snap, enabled=True,
                                  learned={'routines': [('code.exe', 600, 5, False)], 'sequences': [], 'lapses': []})
            c = C.Context(app, path)
            self.assertIn('VS Code — "TradeLens_9.html"', c.brief()); self.assertIn('CPU 33%', c.brief())
            n = c.now(); self.assertEqual(n['current_session']['windows'][0]['title'], 'TradeLens_9.html')
            self.assertEqual(n['pc']['top_apps_by_cpu'][0]['app'], 'DaVinci Resolve')
            t = c.timeline('today'); self.assertTrue(t['sessions'] or now.astimezone().hour == 0)
            self.assertIn('error', c.timeline('bad'))
            h = c.pc_health(3); self.assertEqual(h['history'][0]['busiest_app'], 'DaVinci Resolve')
            self.assertEqual(c.habits()['time_routines'][0]['around'], '10:00')
            self.assertEqual(c.saved_tasks()['tasks'][0]['task'], 'Fix ZoneMarker label')
            json.dumps([c.now(), c.timeline('today'), c.pc_health(5), c.habits(), c.saved_tasks()])   # all JSON-able
            s.db.close()

    def test_day_data_for_learning(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'm.sqlite3'; s = Store(path); c = C.Context(SimpleNamespace(), path)
            local_noon = datetime.combine(datetime.now().astimezone().date() - timedelta(days=1), datetime.min.time()).astimezone() + timedelta(hours=12)
            day = local_noon.date().isoformat()
            self.assertEqual(c.questions(day), []); self.assertFalse(c.has_activity(day))       # chat table may not exist yet
            i = s.start_span(local_noon.astimezone(timezone.utc), 'code.exe', 'a.py'); s.extend_span(i, local_noon.astimezone(timezone.utc) + timedelta(minutes=20), 1200)
            self.assertTrue(c.has_activity(day)); self.assertFalse(c.has_activity((local_noon + timedelta(days=1)).date().isoformat()))
            A.Assistant(path, FakeContext(), lambda: 'k', cfg, None)
            with sqlite3.connect(path) as db:
                for t, txt in ((local_noon, 'שאלה ביום'), (local_noon + timedelta(hours=13), 'next day')):
                    db.execute("INSERT INTO chat(conv,ts,role,content) VALUES('c',?,'user',?)", (t.astimezone(timezone.utc).isoformat(), json.dumps([{'type': 'text', 'text': txt}])))
            self.assertEqual(c.questions(day), ['שאלה ביום'])
            s.db.close()

if __name__ == '__main__':
    unittest.main()
