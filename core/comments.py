"""Comments – what JARVIS said on its own (suggestions, health alerts, routine ideas…), and what Ben thought of it.

Every proactive comment is logged with what triggered it. Ben rates it – by voice through the JARVIS app ("that
helped", "not useful", "not now") or in the Comments window – and JARVIS learns from that when to speak:
- 'not now'     quiets that kind of comment for NOT_NOW_HOURS.
- 'stop'        "don't remind me about this": that kind is off until Ben turns it back on (Comments → Turn back on)
                or rates one of them helpful. His explicit word, kept, not a guess.
- 'not_useful'  if a kind is mostly not useful lately (at least MIN_RATINGS ratings, under a third helpful, among the
                last WINDOW), it pauses for PAUSE_HOURS after the last "not useful" – then tries again. Learning,
                never a fixed rule: helpful ratings bring a kind back.
Reminders always come: Ben asked for them.
"""
import sqlite3, time, re
from contextlib import closing

RATINGS = ('helpful', 'not_useful', 'not_now', 'stop')
ALIASES = {'helpful': 'helpful', 'useful': 'helpful', 'good': 'helpful', 'yes': 'helpful', 'helped': 'helpful',
           'not_useful': 'not_useful', 'not useful': 'not_useful', 'useless': 'not_useful', 'unhelpful': 'not_useful',
           'not helpful': 'not_useful', 'no': 'not_useful', 'irrelevant': 'not_useful',
           'not_now': 'not_now', 'not now': 'not_now', 'later': 'not_now', 'busy': 'not_now',
           'stop': 'stop', 'never': 'stop', 'mute': 'stop', 'enough': 'stop', 'stop it': 'stop', 'off': 'stop',
           "don't remind me": 'stop', 'dont remind me': 'stop', "don't tell me": 'stop', 'dont tell me': 'stop'}
ALWAYS = ('REMINDER',)             # asked for by Ben: never held back
NOT_NOW_HOURS = 2
PAUSE_HOURS = 24
MIN_RATINGS = 3
WINDOW = 20
LATEST_SECONDS = 2 * 3600          # "that helped" with no id rates the latest comment, if it was this recent
KEEP = 500
MAX_TEXT = 600


def kind_label(section):
    """'PC HEALTH' -> 'PC Health', 'NEW ROUTINE IDEA' -> 'New routine idea'."""
    s = str(section or '').strip().upper()
    return 'PC Health' if s == 'PC HEALTH' else s[:1] + s[1:].lower()


def rating_of(word):
    """'useful', 'Not now', 'later' … -> one of RATINGS, or None."""
    w = re.sub(r'[\s_-]+', ' ', str(word or '').strip().lower())
    return ALIASES.get(w) or ALIASES.get(w.replace(' ', '_'))


def _clean(text, cap=MAX_TEXT):
    t = re.sub(r'[\x00-\x08\x0b-\x1f\x7f​-‏‪-‮⁦-⁩]+', ' ', str(text or ''))
    return re.sub(r'[ \t]+', ' ', t).strip()[:cap]


class Comments:
    COLS = ('id', 'ts', 'section', 'title', 'text', 'hint', 'via', 'rating', 'rated_ts', 'note', 'ref')

    def __init__(self, db_path, on_rate=None):
        """on_rate(comment, rating): what else a rating means (a declined routine idea isn't offered again)."""
        self.db_path = db_path; self.on_rate = on_rate
        with self._db() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS comments(id INTEGER PRIMARY KEY, ts REAL NOT NULL, section TEXT NOT NULL,
                title TEXT, text TEXT, hint TEXT, via TEXT, rating TEXT, rated_ts REAL, note TEXT)''')
            db.execute('CREATE INDEX IF NOT EXISTS comments_section ON comments(section, rated_ts)')
            db.execute('CREATE TABLE IF NOT EXISTS comment_mutes(section TEXT PRIMARY KEY, ts REAL NOT NULL)')
            if 'ref' not in [r[1] for r in db.execute('PRAGMA table_info(comments)')]:
                db.execute('ALTER TABLE comments ADD COLUMN ref TEXT')            # 0.15: what the comment was about
            db.commit()

    def _db(self): return closing(sqlite3.connect(self.db_path, timeout=10))

    def _rows(self, sql, args=()):
        with self._db() as db:
            return [dict(zip(self.COLS, r)) for r in db.execute(f'SELECT {",".join(self.COLS)} FROM comments ' + sql, args)]

    # ---------- writing ----------
    def log(self, section, title, text, hint='', via='bubble', now=None, ref=''):
        """A comment JARVIS made. via: 'app' (said by the JARVIS app) or 'bubble' (its own pop-up). ref: the thing it's
        about (a routine idea's key, a suggestion's key), so a 'no' can apply to that one thing. -> id."""
        section = _clean(section, 40).upper(); title = _clean(title, 200); text = _clean(text)
        if not section or not (title or text): return None
        with self._db() as db:
            cur = db.execute('INSERT INTO comments(ts,section,title,text,hint,via,ref) VALUES(?,?,?,?,?,?,?)',
                             (now or time.time(), section, title, text, _clean(hint, 300), 'app' if via == 'app' else 'bubble', _clean(ref, 300)))
            db.execute('DELETE FROM comments WHERE id NOT IN (SELECT id FROM comments ORDER BY id DESC LIMIT ?)', (KEEP,))
            db.commit(); return cur.lastrowid

    def rate(self, rating, cid=None, note='', now=None):
        """Ben's view of a comment. cid None: the latest one (if recent). -> {'ok', 'id', 'section', 'rating'} or {'error'}."""
        r = rating_of(rating)
        if not r: return {'error': f'rating must be one of {", ".join(RATINGS)}'}
        now = now or time.time()
        if cid is None:
            last = self._rows('ORDER BY id DESC LIMIT 1')
            if not last: return {'error': 'JARVIS has not said anything to rate yet.'}
            if now - last[0]['ts'] > LATEST_SECONDS:
                return {'error': 'The last comment was a while ago; say which one (its comment number).'}
            c = last[0]
        else:
            c = self.get(cid)
            if not c: return {'error': f'No comment {cid}.'}
        with self._db() as db:
            db.execute('UPDATE comments SET rating=?, rated_ts=?, note=? WHERE id=?', (r, now, _clean(note, 300), c['id']))
            if r == 'stop': db.execute('INSERT OR REPLACE INTO comment_mutes(section, ts) VALUES(?,?)', (c['section'], now))
            elif r == 'helpful': db.execute('DELETE FROM comment_mutes WHERE section=?', (c['section'],))
            db.commit()
        if self.on_rate:
            try: self.on_rate(c, r)
            except Exception: pass
        return {'ok': True, 'id': c['id'], 'section': c['section'], 'rating': r}

    def unmute(self, section):
        """Turn a kind Ben switched off back on. -> whether it was off."""
        with self._db() as db:
            n = db.execute('DELETE FROM comment_mutes WHERE section=?', (_clean(section, 40).upper(),)).rowcount; db.commit()
        return n > 0

    def muted(self):
        with self._db() as db:
            return [r[0] for r in db.execute('SELECT section FROM comment_mutes ORDER BY section')]

    def clear(self):
        with self._db() as db: db.execute('DELETE FROM comments'); db.execute('DELETE FROM comment_mutes'); db.commit()

    # ---------- reading ----------
    def get(self, cid):
        try: cid = int(cid)
        except (TypeError, ValueError): return None
        r = self._rows('WHERE id=?', (cid,)); return r[0] if r else None

    def items(self, limit=200):
        return self._rows('ORDER BY id DESC LIMIT ?', (int(limit),))

    def stats(self):
        """Per kind: {'shown', 'helpful', 'not_useful', 'not_now'}."""
        out = {}
        with self._db() as db:
            for section, rating, n in db.execute('SELECT section, rating, COUNT(*) FROM comments GROUP BY section, rating'):
                s = out.setdefault(section, {'shown': 0, 'helpful': 0, 'not_useful': 0, 'not_now': 0})
                s['shown'] += n
                if rating in s: s[rating] += n
        return out

    # ---------- learning when to speak ----------
    def allow(self, section, now=None):
        """May JARVIS make this kind of comment now? -> (ok, reason)."""
        section = _clean(section, 40).upper(); now = now or time.time()
        if section in ALWAYS: return True, ''
        if section in self.muted(): return False, 'off: you asked not to hear these (Turn back on)'
        rated = self._rows('WHERE section=? AND rating IS NOT NULL ORDER BY rated_ts DESC LIMIT ?', (section, WINDOW))
        not_now = [c['rated_ts'] for c in rated if c['rating'] == 'not_now']
        if not_now and now - max(not_now) < NOT_NOW_HOURS * 3600:
            return False, 'quiet for 2 hours after "not now"'
        judged = [c for c in rated if c['rating'] in ('helpful', 'not_useful')]
        helpful = sum(c['rating'] == 'helpful' for c in judged)
        if len(judged) >= MIN_RATINGS and helpful * 3 < len(judged):
            last_bad = max(c['rated_ts'] for c in judged if c['rating'] == 'not_useful')
            if now - last_bad < PAUSE_HOURS * 3600:
                return False, f'paused a day: mostly not useful lately ({helpful} of {len(judged)} helpful)'
        return True, ''
