"""Live context for Ask JARVIS tools. Reads local data only; returns small JSON-able dicts.

Runs on the chat server's threads: every call opens its own SQLite connection and only reads
plain attributes of the running App (no Tk calls).
"""
import json, sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
import sessions, titles, health, phone


def _local(dt):
    return dt.astimezone().strftime('%Y-%m-%d %H:%M')


def _session_dict(s, max_titles=10):
    return {'time': sessions.time_range(s), 'day': s['start'].astimezone().strftime('%Y-%m-%d'),
            'active': sessions.fmt_dur(s['active']),
            'apps': [{'app': titles.friendly_app(a), 'time': sessions.fmt_dur(n)} for a, n in s['apps'][:5]],
            'windows': [{'app': titles.friendly_app(a), 'title': t, 'time': sessions.fmt_dur(n)} for a, t, n in s['titles'][:max_titles]]}


class Context:
    def __init__(self, app, db_path):
        self.app = app; self.db_path = db_path

    def _spans(self, since, until=None):
        with closing(sqlite3.connect(self.db_path, timeout=10)) as db:
            q = 'SELECT start,end,app,title,seconds FROM focus WHERE end>=?' + (' AND start<?' if until else '') + ' ORDER BY start'
            utc = lambda t: t.astimezone(timezone.utc).isoformat()        # stored times are UTC: compare like with like
            args = (utc(since),) + ((utc(until),) if until else ())
            return [(datetime.fromisoformat(a), datetime.fromisoformat(b), c, d, e) for a, b, c, d, e in db.execute(q, args)]

    def _current(self):
        span = getattr(self.app, 'span', None)                  # (id, app, title) while Ben is active, else None
        app = span[1] if span else None; title = getattr(self.app, 'current_title', '') or ''
        return app, titles.short_title(app, title) if app else ''

    def _pc(self, top=5):
        snap = getattr(self.app, 'snap', None)
        if not snap: return None
        return {'cpu_percent': round(snap.cpu), 'memory_percent': round(snap.ram),
                'memory': f'{health.fmt_bytes(snap.ram_used)} of {health.fmt_bytes(snap.ram_total)}',
                'disk_free': health.fmt_bytes(snap.disk_free) if snap.disk_free is not None else None,
                'top_apps_by_cpu': [{'app': titles.friendly_app(a.name), 'exe': a.name, 'cpu_percent': round(a.cpu, 1),
                                     'memory': health.fmt_bytes(a.rss)} for a in snap.apps[:top]],
                'top_apps_by_memory': [{'app': titles.friendly_app(a.name), 'memory': health.fmt_bytes(a.rss)}
                                       for a in sorted(snap.apps, key=lambda a: -a.rss)[:top]]}

    def brief(self):
        now = datetime.now().astimezone(); app, title = self._current(); pc = self._pc(1)
        parts = [now.strftime('%A %Y-%m-%d %H:%M')]
        if app: parts.append(f'Ben is in {titles.friendly_app(app)}' + (f' — "{title}"' if title and title != titles.HIDDEN else ''))
        if pc: parts.append(f"CPU {pc['cpu_percent']}%, memory {pc['memory_percent']}%")
        if not getattr(self.app, 'enabled', False): parts.append('activity monitoring is paused')
        return '; '.join(parts) + '.'

    def now(self):
        app, title = self._current(); now = datetime.now(timezone.utc)
        ss = sessions.build(self._spans(now - timedelta(hours=12)))
        current = ss[-1] if ss and now - ss[-1]['end'] < sessions.GAP else None
        prev = ss[-2] if current and len(ss) > 1 else (ss[-1] if ss and not current else None)
        hwnd = getattr(self.app, 'last_work_hwnd', None)
        private = bool((hwnd and hwnd in (getattr(self.app, 'private_windows', None) or set()))
                       or (getattr(self.app, 'private_active', None) and self.app.private_active()) or title == titles.HIDDEN)
        return {'local_time': _local(now), 'monitoring': bool(getattr(self.app, 'enabled', False)),
                'private_window': private,
                'current_app': titles.friendly_app(app) if app else None,
                'current_window': title or None, 'current_session': _session_dict(current) if current else None,
                'previous_session': _session_dict(prev) if prev else None,
                'pc': self._pc()}

    def timeline(self, day):
        today = datetime.now().astimezone().date()
        if day == 'today': d = today
        elif day == 'yesterday': d = today - timedelta(days=1)
        else:
            try: d = datetime.strptime(day, '%Y-%m-%d').date()
            except ValueError: return {'error': "day must be 'today', 'yesterday' or YYYY-MM-DD"}
        start = datetime.combine(d, datetime.min.time()).astimezone(); end = start + timedelta(days=1)
        ss = [s for s in sessions.build(self._spans(start - timedelta(hours=12), end + timedelta(hours=12))) if start <= s['start'] < end]
        out = {'day': d.isoformat(), 'sessions': [_session_dict(s) for s in ss],
               'total_active': sessions.fmt_dur(sum(s['active'] for s in ss)),
               'note': 'Activity history is kept for 30 days.' if not ss else None}
        away = phone.day(self.db_path, start, end)
        if away: out['away'] = away          # from the phone, while the laptop was closed
        return out

    def pc_health(self, hours=3):
        since = datetime.now(timezone.utc) - timedelta(hours=hours)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as db:
            rows = db.execute('SELECT ts,cpu,ram,top_app,top_cpu FROM health WHERE ts>=? ORDER BY ts', (since.isoformat(),)).fetchall()
            alerts = db.execute('SELECT ts,title,message FROM health_alerts WHERE ts>=? ORDER BY id DESC LIMIT 10',
                                ((datetime.now(timezone.utc) - timedelta(days=2)).isoformat(),)).fetchall()
        bucket = 10 if hours <= 6 else 30                       # minutes per history point
        hist = {}
        for ts, cpu, ram, top, topc in rows:
            t = datetime.fromisoformat(ts).astimezone(); k = t.replace(minute=t.minute - t.minute % bucket, second=0, microsecond=0)
            h = hist.setdefault(k, {'cpu': [], 'ram': [], 'top': {}})
            h['cpu'].append(cpu); h['ram'].append(ram)
            if top: h['top'][top] = max(h['top'].get(top, 0), topc or 0)
        history = [{'time': k.strftime('%m-%d %H:%M'), 'cpu_avg': round(sum(v['cpu']) / len(v['cpu'])), 'cpu_max': round(max(v['cpu'])),
                    'memory_avg': round(sum(v['ram']) / len(v['ram'])),
                    'busiest_app': titles.friendly_app(max(v['top'], key=v['top'].get)) if v['top'] else None}
                   for k, v in sorted(hist.items())]
        return {'now': self._pc(8), 'history_minutes_per_point': bucket, 'history': history,
                'recent_alerts': [{'time': _local(datetime.fromisoformat(t)), 'title': ti, 'message': m} for t, ti, m in alerts],
                'note': None if health.psutil else 'PC health package (psutil) is not installed.'}

    def habits(self):
        learned = getattr(self.app, 'learned', {}) or {}
        f = titles.friendly_app
        return {'time_routines': [{'app': f(a), 'around': f'{m // 60:02d}:{m % 60:02d}', 'days': n, 'weekends': w} for a, m, n, w in learned.get('routines', [])],
                'app_sequences': [{'first': f(a), 'then': f(b), 'days': n, 'of_days': t} for a, b, n, t in learned.get('sequences', [])],
                'stopped_using': [{'app': f(a), 'days_since': age, 'used_on_days': n} for a, age, n in learned.get('lapses', [])]}

    # ---------- for the memory digest ----------
    def _day_bounds(self, day):
        d = datetime.strptime(day, '%Y-%m-%d').date()
        start = datetime.combine(d, datetime.min.time()).astimezone(); return start, start + timedelta(days=1)

    def questions(self, day):
        """Ben's own messages to Ask JARVIS on that local day (text only)."""
        start, end = self._day_bounds(day)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as db:
            try:
                rows = db.execute("SELECT content FROM chat WHERE role='user' AND ts>=? AND ts<? ORDER BY id",
                                  (start.astimezone(timezone.utc).isoformat(), end.astimezone(timezone.utc).isoformat())).fetchall()
            except sqlite3.OperationalError: return []          # chat never opened yet
        out = []
        for (c,) in rows:
            text = ' '.join(b.get('text', '') for b in json.loads(c or '[]') if b.get('type') == 'text').strip()
            if text: out.append(text)
        return out

    def has_activity(self, day):
        start, end = self._day_bounds(day)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as db:
            n = db.execute('SELECT COALESCE(SUM(seconds),0) FROM focus WHERE start>=? AND start<?', (start.astimezone(timezone.utc).isoformat(), end.astimezone(timezone.utc).isoformat())).fetchone()[0]
        return n >= 600 or bool(self.questions(day))

    def saved_tasks(self):
        with closing(sqlite3.connect(self.db_path, timeout=10)) as db:
            rows = db.execute('SELECT note, app, ts FROM bookmarks ORDER BY id DESC').fetchall()
        return {'tasks': [{'task': n, 'app': titles.friendly_app(a) if a else None, 'saved': _local(datetime.fromisoformat(t))} for n, a, t in rows]}
