import unittest, tempfile, json, http.client, threading, socket, time
from pathlib import Path
import mcp_server as M, assistant as A, ai_engine as eng, memory as mem
from jarvis import Store
from test_assistant import FakeContext


def free_port():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p


class FakeHands:
    def __init__(self): self.performed = []
    def describe(self, a): return f"Close {a.get('app')}"
    def places(self): return {'drives': [{'path': 'D:\\', 'free': '400 GB'}]}
    def plan_files(self, spec): return {'spec': spec, 'preview': {'action': 'Copy 3 files'}}
    def preview_lines(self, plan): return ['Copy 3 files to D:\\Photos', 'Folders: 2026-11-30', 'Originals: kept']
    def perform(self, kind, data): self.performed.append((kind, data)); return {'result': 'Started', 'job': 'j1'} if kind == 'files' else 'done'
    def job_state(self, jid): return {'status': 'done', 'done_files': 3} if jid == 'j1' else None


class TestMcp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); path = Path(self.tmp.name) / 'm.sqlite3'; Store(path)
        cfg = lambda: dict(eng.defaults(), budget=5.0)
        self.memory = mem.Memory(path); self.hands = FakeHands()
        self.engine = A.Assistant(path, FakeContext(), lambda: 'k', cfg, None, hands=self.hands, memory=self.memory)
        self.answers = []; self.asked = []; self.notes = []
        def approve(label, details, kind):
            self.asked.append((label, details, kind)); return self.answers.pop(0) if self.answers else False
        import comments as CM
        self.comments = CM.Comments(path); self.busy = False
        self.bridge = M.Bridge(self.engine, approve, self.hands.perform, self.hands.job_state, self.notes.append, comments=self.comments)
        self.port = free_port(); self.server = M.McpServer(self.bridge, 'tok', self.port, '0.11.0', busy=lambda: self.busy).start()

    def tearDown(self): self.server.stop(); self.tmp.cleanup()

    def post(self, body, token='tok', host=None, origin=None, raw=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        h = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream', 'Host': host or f'127.0.0.1:{self.port}'}
        if token: h['Authorization'] = f'Bearer {token}'
        if origin: h['Origin'] = origin
        c.request('POST', '/mcp', body=raw if raw is not None else json.dumps(body), headers=h)
        r = c.getresponse(); data = r.read(); c.close()
        return r.status, (json.loads(data) if data else None)

    def rpc(self, method, params=None, i=1):
        st, out = self.post({'jsonrpc': '2.0', 'id': i, 'method': method, 'params': params or {}})
        self.assertEqual(st, 200, out); return out

    def call(self, name, args=None):
        r = self.rpc('tools/call', {'name': name, 'arguments': args or {}})['result']
        return json.loads(r['content'][0]['text']), r['isError']

    def test_handshake_and_list(self):
        r = self.rpc('initialize', {'protocolVersion': '2025-11-25', 'capabilities': {}, 'clientInfo': {'name': 'roamies'}})['result']
        self.assertEqual(r['protocolVersion'], '2025-11-25'); self.assertEqual(r['serverInfo']['name'], 'jarvis')
        self.assertIn('private', r['instructions'])
        st, body = self.post({'jsonrpc': '2.0', 'method': 'notifications/initialized'}); self.assertEqual((st, body), (202, None))
        tools = {t['name']: t for t in self.rpc('tools/list')['result']['tools']}
        self.assertTrue(tools['get_now']['annotations']['readOnlyHint'])
        self.assertFalse(tools['plan_files']['annotations']['readOnlyHint'])
        self.assertTrue(tools['close_app']['annotations']['destructiveHint'])
        self.assertNotIn('open_app', tools)                                  # Roamies opens apps itself
        self.assertEqual(self.rpc('ping')['result'], {})
        self.assertEqual(self.rpc('nope')['error']['code'], -32601)
        st, batch = self.post([{'jsonrpc': '2.0', 'id': 1, 'method': 'ping'}, {'jsonrpc': '2.0', 'method': 'notifications/x'}])
        self.assertEqual(len(batch), 1)

    def test_guards(self):
        self.assertEqual(self.post({}, token=None)[0], 401)
        self.assertEqual(self.post({}, token='wrong')[0], 401)
        self.assertEqual(self.post({}, host='evil.com')[0], 403)
        self.assertEqual(self.post({}, origin='http://evil.com')[0], 403)
        self.assertEqual(self.post(None, raw='{bad')[0], 400)
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        c.request('GET', '/mcp', headers={'Host': f'127.0.0.1:{self.port}', 'Authorization': 'Bearer tok'})
        self.assertEqual(c.getresponse().status, 405); c.close()

    def test_read_and_memory(self):
        out, err = self.call('get_pc_health', {'hours': 2}); self.assertFalse(err); self.assertEqual(out['hours'], 2)
        out, err = self.call('find_places'); self.assertEqual(out['drives'][0]['path'], 'D:\\')
        out, err = self.call('remember', {'kind': 'preference', 'text': 'Likes short answers by voice'})
        self.assertTrue(out['ok']); self.assertEqual(self.notes, ['Roamies → memory: Remembered: Likes short answers by voice'])
        out, _ = self.call('recall', {'query': 'voice'}); self.assertEqual(out['items'][0]['source'], 'ben')
        out, err = self.call('file_job_status', {'job': 'zzz'}); self.assertTrue(err)
        r = self.rpc('tools/call', {'name': 'open_app', 'arguments': {}}); self.assertEqual(r['error']['code'], -32602)

    def test_actions_wait_for_ben(self):
        out, err = self.call('plan_files', {'source': 'E:\\DCIM', 'destination': 'D:\\Photos', 'mode': 'copy'})
        self.assertFalse(err); self.assertFalse(out['approved']); self.assertEqual(self.hands.performed, [])   # no answer = no
        self.assertEqual(self.asked[0][0], 'Copy 3 files to D:\\Photos'); self.assertEqual(self.asked[0][2], 'files')
        self.answers = [True]
        out, err = self.call('plan_files', {'source': 'E:\\DCIM', 'destination': 'D:\\Photos', 'mode': 'copy'})
        self.assertTrue(out['approved']); self.assertEqual(out['result']['job'], 'j1'); self.assertEqual(self.hands.performed[0][0], 'files')
        out, err = self.call('file_job_status', {'job': 'j1'}); self.assertEqual(out['done_files'], 3)
        self.answers = [True]
        out, err = self.call('close_app', {'app': 'chrome.exe'}); self.assertEqual(self.asked[-1][0], 'Close chrome.exe'); self.assertEqual(out['result'], 'done')
        self.assertEqual(self.engine.pending, {})                                                  # nothing left waiting

    def test_rate_comment(self):
        names = [t['name'] for t in M.catalog()]; self.assertIn('rate_comment', names)
        a = self.comments.log('SUGGESTION', 'Tidy Downloads', '40 old installers.', via='app')
        b = self.comments.log('PC HEALTH', 'Memory at 93%', 'Chrome uses 6 GB.', via='app')
        out, err = self.bridge.call('rate_comment', {'rating': 'not_useful', 'comment': a, 'note': 'I clean it myself'})
        self.assertFalse(err); self.assertEqual((out['id'], out['rating']), (a, 'not_useful'))
        self.assertEqual(self.notes[-1], 'Roamies → feedback: not useful (suggestion #%d)' % a)
        out, err = self.bridge.call('rate_comment', {'rating': 'helpful'}); self.assertEqual(out['id'], b)   # latest
        out, err = self.bridge.call('rate_comment', {'rating': 'meh'}); self.assertTrue(err)
        self.assertEqual(self.asked, [], 'no Allow asked: it only records his answer')
        self.assertEqual(self.comments.get(a)['note'], 'I clean it myself')
        # "don't remind me about routines": stop turns that kind off at the source
        idea = self.comments.log('NEW ROUTINE IDEA', 'Make this automatic?', 'Open NinjaTrader at 9:30?', via='app')
        out, err = self.bridge.call('rate_comment', {'rating': 'stop', 'comment': idea}); self.assertFalse(err)
        self.assertFalse(self.comments.allow('NEW ROUTINE IDEA')[0]); self.assertIn('NEW ROUTINE IDEA', self.comments.muted())
        self.assertIn('stop', next(t for t in M.catalog() if t['name'] == 'rate_comment')['inputSchema']['properties']['rating']['enum'])

    def test_notes_and_link(self):
        n = self.server.notes; self.assertFalse(self.server.linked())
        n.add('PC HEALTH', 'Memory at 93%', 'Chrome uses 6 GB.', 'App: chrome.exe')
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        def get(q, tok='tok'):
            c.request('GET', '/mcp/notes' + q, headers={'Host': f'127.0.0.1:{self.port}', 'Authorization': 'Bearer ' + tok})
            r = c.getresponse(); return r.status, json.loads(r.read() or b'null')
        st, body = get('?after=0'); self.assertEqual(st, 200)
        self.assertEqual([x['title'] for x in body['notes']], ['Memory at 93%']); self.assertEqual(body['last'], 1)
        self.assertTrue(self.server.linked())                                   # polling = linked
        self.assertIs(body['quiet'], False); self.assertNotIn('comment', body['notes'][0])
        n.add('REMINDER', 'Reminder', 'Stretch', comment=7); self.busy = True
        st, body = get('?after=1'); self.assertEqual([x['text'] for x in body['notes']], ['Stretch'])
        self.assertEqual(body['notes'][0]['comment'], 7); self.assertIs(body['quiet'], True)   # busy in a do-not-disturb app
        st, body = get('?after=x'); self.assertEqual(len(body['notes']), 2)
        self.assertEqual(get('?after=0', 'bad')[0], 401)
        c.request('POST', '/mcp/notes', body='{}', headers={'Host': f'127.0.0.1:{self.port}', 'Authorization': 'Bearer tok'})
        self.assertEqual(c.getresponse().status, 405); c.close()
        # asks: open ones come with every poll; answered once; expired ones go without calling back
        said = []; a = n.ask('UPDATE', 'A new JARVIS is ready', 'build 16', ['Install', 'Later'], said.append)
        st, body = get('?after=99'); self.assertEqual([(x['id'], x['choices']) for x in body['asks']], [(a, ['Install', 'Later'])])
        self.assertNotIn('cb', body['asks'][0])
        self.assertTrue(n.answer(a, True)); self.assertEqual(said, [True]); self.assertFalse(n.answer(a, False))
        b = n.ask('X', 't', '', ['Allow', 'Deny'], said.append, seconds=0.01); time.sleep(0.03)
        self.assertEqual(n.open_asks(), []); self.assertFalse(n.answer(b, True)); self.assertEqual(said, [True])
        c2 = n.ask('X', 't', '', ['Allow', 'Deny'], said.append); n.cancel(c2); self.assertEqual(n.open_asks(), [])
        i = n.info('Downloading…'); self.assertEqual(n.items[-1]['section'], 'INFO')
        c.close()
        n.last_poll -= M.Notes.LINK_SECONDS + 1; self.assertFalse(self.server.linked())
        link = Path(self.tmp.name) / 'link.json'; self.server.write_link(link)
        d = json.loads(link.read_text()); self.assertEqual(d['token'], 'tok'); self.assertTrue(d['notes'].endswith('/mcp/notes'))
        self.server.stop(); self.assertFalse(link.exists())
        self.server = M.McpServer(self.bridge, 'tok', self.port).start()          # tearDown stops it

    def test_app_commands(self):
        got = []
        self.server.stop(); self.server = M.McpServer(self.bridge, 'tok', self.port, command=lambda n, d: (got.append((n, d)), n == 'open' and d.get('window') == 'timeline')[1]).start()
        def post(path, body, tok='tok'):
            c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
            c.request('POST', path, body=json.dumps(body), headers={'Host': f'127.0.0.1:{self.port}', 'Authorization': 'Bearer ' + tok, 'Content-Type': 'application/json'})
            r = c.getresponse(); out = (r.status, json.loads(r.read() or b'null')); c.close(); return out
        self.assertEqual(post('/mcp/open', {'window': 'timeline'}), (200, {'ok': True}))
        self.assertEqual(post('/mcp/open', {'window': 'nope'})[0], 400)
        self.assertEqual(post('/mcp/quit', {}, tok='bad')[0], 401)
        self.assertEqual(post('/mcp/explode', {})[0], 404)
        self.assertEqual(got, [('open', {'window': 'timeline'}), ('open', {'window': 'nope'})])
        # commands can answer with data, and phone events can be large
        self.server.command = lambda name, data: {'added': len(data.get('events', []))} if name == 'phone_events' else False
        big = {'events': [{'id': f'a1:{i}', 'kind': 'note', 'text': 'x' * 900} for i in range(50)]}
        self.assertEqual(post('/mcp/phone_events', big), (200, {'ok': True, 'result': {'added': 50}}))
        self.server.command = lambda name, data: {'items': []} if name == 'memory_items' else False
        self.assertEqual(post('/mcp/memory_items', {}), (200, {'ok': True, 'result': {'items': []}}))

    def test_port_busy(self):
        s2 = M.McpServer(self.bridge, 'x', self.port).start()
        self.assertFalse(s2.running()); self.assertIn('busy', s2.error)


if __name__ == '__main__':
    unittest.main()
