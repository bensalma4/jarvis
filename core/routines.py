"""Routines: JARVIS learns repeated patterns, proposes them, and – once Ben approves – runs them by itself.

A routine = trigger + a list of SAFE actions (open app / file / folder, bring to front, remind).
Triggers: a time of day (weekdays / weekends / every day), right after an app is opened, or at JARVIS start.
"""
import json, sqlite3
from contextlib import closing
from datetime import datetime, timedelta
import actions, titles

TIME_WINDOW = 15            # minutes after the set time a time routine may still run (e.g. postponed by do-not-disturb)
AFTER_APP_COOLDOWN = 60     # minutes between two runs of the same after-app routine
LEAD = 5                    # proposed time = habit time minus this many minutes
GROUP = 15                  # time habits this close together become one routine
DAYS = {'weekdays': 'on weekdays', 'weekends': 'on weekends', 'daily': 'every day'}


class RoutineError(Exception): pass


def schema(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS routines (id INTEGER PRIMARY KEY, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS routine_proposals (key TEXT PRIMARY KEY, state TEXT NOT NULL, ts TEXT NOT NULL);'''); db.commit()


def validate(r):
    t = r.get('trigger') or {}
    if t.get('type') == 'time':
        try: datetime.strptime(t.get('at', ''), '%H:%M')
        except ValueError: raise RoutineError('Time must be HH:MM.')
        if t.get('days') not in DAYS: raise RoutineError('Days must be weekdays, weekends or daily.')
    elif t.get('type') == 'after_app':
        if not str(t.get('app', '')).lower().endswith('.exe'): raise RoutineError('After-app trigger needs an .exe name.')
    elif t.get('type') != 'startup':
        raise RoutineError('Unknown trigger.')
    acts = r.get('actions') or []
    if not acts: raise RoutineError('A routine needs at least one action.')
    for a in acts:
        if actions.RISK.get(a.get('type')) != actions.SAFE:
            raise RoutineError(f"Routines can only do safe actions (open, bring to front, remind), not {a.get('type')}.")
    r['name'] = str(r.get('name') or describe_trigger(t)).strip()[:80]
    r.setdefault('enabled', True); r.setdefault('last_run', None)
    return r


def describe_trigger(t):
    if t.get('type') == 'time': return f"At {t['at']} {DAYS.get(t.get('days'), '')}"
    if t.get('type') == 'after_app': return f"When {titles.friendly_app(t.get('app', ''))} opens"
    if t.get('type') == 'startup': return 'When JARVIS starts'
    return '?'


def describe(r):
    return describe_trigger(r['trigger']) + ': ' + ', '.join(actions.describe(a) for a in r['actions'])


class Routines:
    def __init__(self, db_path):
        self.db_path = db_path
        with self._db() as db: schema(db)

    def _db(self): return closing(sqlite3.connect(self.db_path, timeout=10))

    def all(self):
        with self._db() as db:
            return [dict(json.loads(d), id=i) for i, d in db.execute('SELECT id, data FROM routines ORDER BY id')]

    def get(self, rid):
        return next((r for r in self.all() if r['id'] == rid), None)

    def save(self, r):
        r = validate(dict(r)); rid = r.pop('id', None); data = json.dumps(r, ensure_ascii=False)
        with self._db() as db:
            if rid: db.execute('UPDATE routines SET data=? WHERE id=?', (data, rid))
            else: rid = db.execute('INSERT INTO routines(data) VALUES (?)', (data,)).lastrowid
            db.commit()
        return rid

    def delete(self, rid):
        with self._db() as db: db.execute('DELETE FROM routines WHERE id=?', (rid,)); db.commit()

    def set_enabled(self, rid, on):
        r = self.get(rid)
        if r: r['enabled'] = bool(on); self.save(r)

    def mark_run(self, rid, when):
        r = self.get(rid)
        if r: r['last_run'] = when.isoformat(); self.save(r)

    # ---------- proposals ----------
    def proposal_state(self, key):
        with self._db() as db:
            row = db.execute('SELECT state FROM routine_proposals WHERE key=?', (key,)).fetchone()
        return row[0] if row else None

    def set_proposal(self, key, state):
        with self._db() as db:
            db.execute('INSERT OR REPLACE INTO routine_proposals VALUES (?,?,?)', (key, state, datetime.now().isoformat())); db.commit()

    def dismiss(self, key):
        """Ben said no to this idea. A time idea is a group of apps, and the group shifts as habits do (a new key for
        nearly the same idea), so each of its apps is declined for those days too: it never comes back in a new group."""
        self.set_proposal(key, 'dismissed')
        if key.startswith('time:'):
            _, days, apps = key.split(':', 2)
            for a in apps.split('+'):
                if a: self.set_proposal(f'time-app:{days}:{a}', 'dismissed')

    def proposals(self, learned, can_open):
        """New routine ideas from learned habits. can_open(app) -> bool (path known).

        Returns [{'key', 'routine', 'why'}], most useful first. Dismissed / created keys never come back.
        """
        existing = self.all(); out = []
        covered_time = {(a.get('app'), r['trigger'].get('days')) for r in existing if r['trigger']['type'] == 'time' for a in r['actions']}
        covered_after = {(r['trigger'].get('app'), a.get('app')) for r in existing if r['trigger']['type'] == 'after_app' for a in r['actions']}
        # time habits -> grouped time routines
        for weekend in (False, True):
            days = 'weekends' if weekend else 'weekdays'
            habits = sorted((m, a, n) for a, m, n, w in learned.get('routines', []) if w == weekend and can_open(a) and (a, days) not in covered_time
                            and not self.proposal_state(f'time-app:{days}:{a}'))
            groups = []
            for m, a, n in habits:
                if groups and m - groups[-1][-1][0] <= GROUP: groups[-1].append((m, a, n))
                else: groups.append([(m, a, n)])
            for g in groups:
                apps = [a for _, a, _ in g]; start = max(0, g[0][0] - LEAD)
                key = f"time:{days}:{'+'.join(sorted(apps))}"
                if self.proposal_state(key): continue
                at = f'{start // 60:02d}:{start % 60:02d}'
                names = ', '.join(titles.friendly_app(a) for a in apps)
                out.append({'key': key, 'score': min(n for _, _, n in g),
                            'why': f"On {min(n for _, _, n in g)} {days} you started {names} around {g[0][0] // 60:02d}:{g[0][0] % 60:02d}.",
                            'routine': {'name': f'{names} at {at}', 'trigger': {'type': 'time', 'at': at, 'days': days},
                                        'actions': [{'type': 'open_app', 'app': a} for a in apps]}})
        # sequences -> after-app routines
        for a, b, n, total in learned.get('sequences', []):
            if not can_open(b) or (a, b) in covered_after: continue
            key = f'after:{a}:{b}'
            if self.proposal_state(key): continue
            out.append({'key': key, 'score': n,
                        'why': f'On {n} of {total} days you opened {titles.friendly_app(b)} shortly after {titles.friendly_app(a)}.',
                        'routine': {'name': f'{titles.friendly_app(b)} after {titles.friendly_app(a)}',
                                    'trigger': {'type': 'after_app', 'app': a}, 'actions': [{'type': 'open_app', 'app': b}]}})
        return sorted(out, key=lambda p: -p['score'])

    # ---------- engine ----------
    def due(self, now, opened_app=None, startup=False):
        """Routines to run now. now: aware local datetime. opened_app: exe that just came to the front for the first time."""
        out = []
        for r in self.all():
            if not r.get('enabled'): continue
            t = r['trigger']; last = datetime.fromisoformat(r['last_run']) if r.get('last_run') else None
            ran_today = last is not None and last.astimezone().date() == now.date()
            if t['type'] == 'time':
                weekend = now.weekday() >= 5
                if t['days'] == 'weekdays' and weekend or t['days'] == 'weekends' and not weekend: continue
                h, m = map(int, t['at'].split(':')); at = now.replace(hour=h, minute=m, second=0, microsecond=0)
                if at <= now <= at + timedelta(minutes=TIME_WINDOW) and not ran_today: out.append(r)
            elif t['type'] == 'after_app':
                if opened_app and opened_app == t['app'].lower() and (last is None or now - last >= timedelta(minutes=AFTER_APP_COOLDOWN)):
                    out.append(r)
            elif t['type'] == 'startup':
                if startup and not ran_today: out.append(r)
        return out
