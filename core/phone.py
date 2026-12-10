"""What the phone saw while the laptop was away: stays (place and times), notes, chat summaries.
Sent by the JARVIS app after a sync over the phone's hotspot; read into the day's timeline for learning.
Coordinates are never stored: only the place's name."""
import re, sqlite3
from contextlib import closing
from datetime import datetime

KINDS = ('stay', 'note', 'chat')
ID = re.compile(r'^[0-9a-f]{1,16}:\d{1,12}$')
MAX_TEXT = 2000


def _db(path):
    db = closing(sqlite3.connect(path, timeout=10))
    with db as c:
        c.execute('CREATE TABLE IF NOT EXISTS phone_events (id TEXT PRIMARY KEY, kind TEXT NOT NULL, start TEXT NOT NULL,'
                  ' end TEXT, place TEXT, text TEXT)')
    return closing(sqlite3.connect(path, timeout=10))


def _when(v):
    try:
        t = datetime.fromisoformat(str(v))
        return t if t.tzinfo else None
    except ValueError:
        return None


def _clean(e):
    if not isinstance(e, dict) or not ID.match(str(e.get('id', ''))) or e.get('kind') not in KINDS: return None
    start = _when(e.get('start')); end = _when(e.get('end')) if e.get('end') else None
    text = str(e.get('text') or '').strip(); place = str(e.get('place') or '').strip()[:80]
    if not start or len(text) > MAX_TEXT or (e['kind'] != 'stay' and not text): return None
    return (e['id'], e['kind'], start.isoformat(), end.isoformat() if end else None, place or None, text or None)


def store(db_path, events):
    """Adds new events (each once, by id). → how many were added."""
    rows = [r for r in map(_clean, events if isinstance(events, list) else []) if r]
    if not rows: return 0
    with _db(db_path) as db, db:
        before = db.total_changes
        db.executemany('INSERT OR IGNORE INTO phone_events VALUES (?,?,?,?,?,?)', rows)
        return db.total_changes - before


def day(db_path, start, end):
    """Events that started in [start, end), oldest first, with local HH:MM times."""
    with _db(db_path) as db:
        rows = db.execute('SELECT kind,start,end,place,text FROM phone_events ORDER BY start').fetchall()
    hm = lambda s: datetime.fromisoformat(s).astimezone().strftime('%H:%M')
    out = []
    for kind, s, e, place, text in rows:
        if not (start <= datetime.fromisoformat(s) < end): continue
        d = {'kind': kind, 'time': hm(s)}
        if e: d['end'] = hm(e)
        if place: d['place'] = place
        if text: d['text'] = text
        out.append(d)
    return out
