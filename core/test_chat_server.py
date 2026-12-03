import unittest, json, threading, urllib.request, urllib.error, http.client
import chat_server as CS, assistant as A

class Settings:
    def __init__(self): self.d = {}
    def get(self, k, default=''): return self.d.get(k, default)
    def put(self, k, v): self.d[k] = str(v)

class FakeEngine:
    def __init__(self): self.calls = []
    def conversations(self): return [{'conv': 'c1', 'ts': '2026-11-30T20:00:00+00:00', 'title': 'שלום'}]
    def history(self, conv): return [{'role': 'user', 'content': [{'type': 'text', 'text': 'hi'}], 'meta': {}, 'ts': ''}]
    def ask(self, conv, text, png, mode):
        self.calls.append((conv, text, png, mode))
        if text == 'fail': raise A.AssistantError('Claude is not connected.')
        return {'text': 'תשובה **חשובה**', 'meta': {'model': 'Claude Haiku', 'tools': [], 'cost': 0.0001}}

class TestServer(unittest.TestCase):
    def setUp(self):
        self.e = FakeEngine(); self.s = Settings()
        self.srv = CS.ChatServer(self.e, lambda: b'\x89PNG-fake', self.s, '0.6.0').start()
    def tearDown(self): self.srv.stop()
    def req(self, method, path, body=None, token=True, host=None):
        c = http.client.HTTPConnection('127.0.0.1', self.srv.port, timeout=5)
        h = {'Host': host or f'127.0.0.1:{self.srv.port}'}
        if token: h['X-Jarvis-Token'] = self.srv.token
        data = None
        if body is not None: data = json.dumps(body).encode(); h['Content-Type'] = 'application/json'
        c.request(method, path, body=data, headers=h); r = c.getresponse(); raw = r.read(); c.close()
        return r.status, raw, dict(r.getheaders())

    def test_page_needs_token_and_host(self):
        self.assertEqual(self.req('GET', '/', token=False)[0], 403)
        st, raw, hd = self.req('GET', '/?t=' + self.srv.token, token=False)
        self.assertEqual(st, 200); self.assertIn(self.srv.token.encode(), raw); self.assertIn("default-src 'none'", hd['Content-Security-Policy'])
        self.assertEqual(self.req('GET', '/?t=' + self.srv.token, token=False, host='evil.example:80')[0], 403)   # DNS rebinding

    def test_api_needs_header_token(self):
        self.assertEqual(self.req('GET', '/api/state', token=False)[0], 403)
        self.assertEqual(self.req('POST', '/api/send', {'text': 'x'}, token=False)[0], 403)
        st, raw, _ = self.req('GET', '/api/state'); self.assertEqual(st, 200)
        self.assertFalse(json.loads(raw)['consent'])

    def test_consent_then_send_with_screen(self):
        st, raw, _ = self.req('POST', '/api/send', {'text': 'hi'}); self.assertEqual(st, 400); self.assertIn('privacy', json.loads(raw)['error'])
        self.req('POST', '/api/consent', {'accept': True}); self.assertEqual(self.s.get('chat_consent'), '1')
        st, raw, _ = self.req('POST', '/api/send', {'conv': 'c1', 'text': 'מה על המסך?', 'screen': True, 'mode': 'smart'})
        r = json.loads(raw); self.assertEqual(st, 200)
        self.assertEqual(r['text'], 'תשובה **חשובה**'); self.assertTrue(r['screenshot'].startswith('data:image/png;base64,'))
        self.assertEqual(self.e.calls[-1], ('c1', 'מה על המסך?', b'\x89PNG-fake', 'smart'))
        st, raw, _ = self.req('POST', '/api/send', {'conv': 'c1', 'text': 'fail'})
        self.assertEqual(st, 400); self.assertIn('not connected', json.loads(raw)['error'])

    def test_capture_error_is_readable(self):
        self.srv.capture = lambda: (_ for _ in ()).throw(RuntimeError('That window is minimized.'))
        self.s.put('chat_consent', '1')
        st, raw, _ = self.req('POST', '/api/send', {'text': 'x', 'screen': True})
        self.assertEqual(st, 400); self.assertIn('minimized', json.loads(raw)['error'])

    def test_history_and_new(self):
        st, raw, _ = self.req('GET', '/api/history?conv=c1'); self.assertEqual(json.loads(raw)['messages'][0]['role'], 'user')
        st, raw, _ = self.req('POST', '/api/new', {}); self.assertTrue(json.loads(raw)['conv'])

if __name__ == '__main__': unittest.main()
