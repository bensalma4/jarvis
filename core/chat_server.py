"""Local web server for the Ask JARVIS window (chat.html in an Edge app window).

Security: listens on 127.0.0.1 only, random port; the page and every API call need a random
per-run token (API: X-Jarvis-Token header, which also blocks cross-site requests); the Host
header must be our own address (blocks DNS-rebinding).
"""
import base64, json, secrets, threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs
import assistant as A

PAGE = Path(__file__).resolve().parent / 'chat.html'
MAX_BODY = 64 * 1024


class ChatServer:
    def __init__(self, engine, capture, settings, version='', log=None, perform=None, hands=None):
        """engine: assistant.Assistant; capture(): PNG bytes of Ben's last work window (raises RuntimeError);
        settings: object with get(key, default) / put(key, value) (thread-safe store)."""
        self.engine = engine; self.capture = capture; self.settings = settings; self.version = version; self.log = log
        self.perform = perform                  # perform(kind, data) -> result text or {'result', 'job'}, for Allow cards
        self.hands = hands                      # job_state(id), undo(id), run(action) – file jobs & opening folders
        self.token = secrets.token_urlsafe(24); self.httpd = None; self.thread = None

    @property
    def port(self): return self.httpd.server_address[1] if self.httpd else None

    @property
    def url(self): return f'http://127.0.0.1:{self.port}/?t={self.token}'

    def start(self):
        if self.httpd: return self
        server = self
        class Handler(_Handler): srv = server
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler); self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True, name='jarvis-chat'); self.thread.start()
        return self

    def stop(self):
        if self.httpd: self.httpd.shutdown(); self.httpd.server_close(); self.httpd = None


class _Handler(BaseHTTPRequestHandler):
    srv = None
    server_version = 'JARVIS'

    def log_message(self, fmt, *args):            # keep pythonw quiet; errors go to the app log
        pass

    # ---------- helpers ----------
    def _send(self, code, body, ctype='application/json; charset=utf-8'):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store'); self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        if ctype.startswith('text/html'):
            self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                             "img-src data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.end_headers(); self.wfile.write(data)

    def _host_ok(self):
        return self.headers.get('Host') == f'127.0.0.1:{self.srv.port}'

    def _api_ok(self):
        return self._host_ok() and secrets.compare_digest(self.headers.get('X-Jarvis-Token', ''), self.srv.token)

    def _json(self):
        n = int(self.headers.get('Content-Length') or 0)
        if n > MAX_BODY: raise ValueError('request too large')
        return json.loads(self.rfile.read(n) or b'{}')

    # ---------- routes ----------
    def do_GET(self):
        u = urlparse(self.path); q = parse_qs(u.query)
        if u.path == '/':
            if not self._host_ok() or not secrets.compare_digest(q.get('t', [''])[0], self.srv.token):
                return self._send(403, b'Forbidden', 'text/plain')
            html = PAGE.read_text(encoding='utf-8').replace('{{TOKEN}}', self.srv.token).replace('{{VERSION}}', self.srv.version)
            return self._send(200, html.encode('utf-8'), 'text/html; charset=utf-8')
        if not self._api_ok(): return self._send(403, {'error': 'forbidden'})
        e = self.srv.engine
        if u.path == '/api/state':
            return self._send(200, {'consent': self.srv.settings.get('chat_consent', '0') == '1', 'version': self.srv.version,
                                    'conversations': e.conversations()})
        if u.path == '/api/job':
            st = self.srv.hands.job_state(q.get('id', [''])[0]) if self.srv.hands else None
            return self._send(200, st) if st else self._send(404, {'error': 'unknown job'})
        if u.path == '/api/history':
            conv = q.get('conv', [''])[0]
            return self._send(200, {'messages': e.history(conv) if conv else []})
        return self._send(404, {'error': 'not found'})

    def do_POST(self):
        u = urlparse(self.path)
        if not self._api_ok(): return self._send(403, {'error': 'forbidden'})
        try: data = self._json()
        except (ValueError, json.JSONDecodeError): return self._send(400, {'error': 'bad request'})
        if u.path == '/api/consent':
            self.srv.settings.put('chat_consent', '1' if data.get('accept') else '0'); return self._send(200, {'ok': True})
        if u.path == '/api/confirm':
            if not self.srv.perform: return self._send(400, {'error': 'Actions are not available.'})
            try:
                out = A.confirm(self.srv.engine, str(data.get('id', '')), bool(data.get('allow')), self.srv.perform)
                return self._send(200, dict(out, ok=True) if isinstance(out, dict) else {'ok': True, 'result': out})
            except Exception as ex:
                if self.srv.log: self.srv.log.info('Confirmed action failed: %s', ex)
                return self._send(200, {'ok': False, 'result': str(ex)})
        if u.path in ('/api/undo', '/api/open'):
            if not self.srv.hands: return self._send(400, {'error': 'not available'})
            try:
                if u.path == '/api/undo': return self._send(200, {'ok': True, 'job': self.srv.hands.undo(str(data.get('id', '')))})
                return self._send(200, {'ok': True, 'result': self.srv.hands.run({'type': 'open_path', 'path': str(data.get('path', ''))})})
            except Exception as ex:
                return self._send(200, {'ok': False, 'result': str(ex)})
        if u.path == '/api/new':
            return self._send(200, {'conv': A.new_conversation()})
        if u.path == '/api/send':
            if self.srv.settings.get('chat_consent', '0') != '1': return self._send(400, {'error': 'Please accept the privacy note first.'})
            conv = str(data.get('conv') or A.new_conversation())[:40]
            text = str(data.get('text') or '')[:8000]; mode = 'smart' if data.get('mode') == 'smart' else 'fast'
            png = None
            if data.get('screen'):
                try: png = self.srv.capture()
                except RuntimeError as ex: return self._send(400, {'error': str(ex)})
                except Exception as ex:
                    if self.srv.log: self.srv.log.exception('Screen capture failed')
                    return self._send(400, {'error': f'Screen capture failed ({type(ex).__name__}).'})
            try:
                r = self.srv.engine.ask(conv, text, png, mode)
            except A.AssistantError as ex:
                return self._send(400, {'error': str(ex), 'conv': conv})
            except Exception as ex:
                if self.srv.log: self.srv.log.exception('Ask JARVIS failed')
                return self._send(500, {'error': f'Something went wrong ({type(ex).__name__}). Details in jarvis.log.', 'conv': conv})
            r['conv'] = conv
            if png: r['screenshot'] = 'data:image/png;base64,' + base64.b64encode(png).decode('ascii')
            return self._send(200, r)
        return self._send(404, {'error': 'not found'})
