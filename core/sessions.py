"""Group focus spans into work sessions and describe them. Pure functions, local only."""
from collections import Counter
from datetime import datetime, timedelta
from titles import HIDDEN, friendly_app, short_title

GAP = timedelta(minutes=15)       # a break longer than this starts a new session
MIN_ACTIVE = 120                  # sessions with less active time (seconds) are noise


def fmt_dur(sec):
    h, m = divmod(int(sec) // 60, 60)
    return f'{h}h {m:02d}m' if h else f'{m}m'


def build(spans, gap=GAP, min_active=MIN_ACTIVE):
    """spans: iterable of (start, end, app, title, seconds) with aware datetimes, any order.

    Returns sessions (oldest first) as dicts:
    start, end, active, apps [(app, sec)], titles [(app, title, sec)], span_count.
    """
    sessions = []; cur = None
    for start, end, app, title, sec in sorted(spans, key=lambda s: s[0]):
        if cur is None or start - cur['end'] > gap:
            cur = {'start': start, 'end': end, 'active': 0, '_apps': Counter(), '_titles': Counter(), 'span_count': 0}
            sessions.append(cur)
        cur['end'] = max(cur['end'], end); cur['active'] += sec; cur['span_count'] += 1
        cur['_apps'][app] += sec
        if title and title != HIDDEN:
            cur['_titles'][(app, short_title(app, title))] += sec
    out = []
    for s in sessions:
        if s['active'] < min_active: continue
        s['apps'] = s.pop('_apps').most_common()
        s['titles'] = [(a, t, n) for (a, t), n in s.pop('_titles').most_common()]
        out.append(s)
    return out


def headline(session):
    """'VS Code — TradeLens_9.html' or just the main app."""
    if not session['apps']: return ''
    app = session['apps'][0][0]
    for a, t, _ in session['titles']:
        if a == app and t:
            return f'{friendly_app(app)} — {t}'
    return friendly_app(app)


def day_label(dt, now=None):
    now = now or datetime.now().astimezone()
    d, today = dt.astimezone().date(), now.astimezone().date()
    if d == today: return 'Today'
    if d == today - timedelta(days=1): return 'Yesterday'
    if (today - d).days < 7: return dt.astimezone().strftime('%A')
    return dt.astimezone().strftime('%d %b')


def time_range(session):
    return f"{session['start'].astimezone():%H:%M}–{session['end'].astimezone():%H:%M}"


def describe(session, now=None):
    """One line for suggestions: 'Yesterday 21:10–23:40 (2h 10m): VS Code — TradeLens_9.html'."""
    return f"{day_label(session['start'], now)} {time_range(session)} ({fmt_dur(session['active'])}): {headline(session)}"


def resume_candidate(sessions, now, min_gap=timedelta(minutes=45), max_age=timedelta(days=7), min_active=300):
    """The latest session, if it ended a while ago and is worth offering to continue."""
    if not sessions: return None
    s = sessions[-1]; age = now - s['end']
    if age < min_gap or age > max_age or s['active'] < min_active: return None   # short break / too old / trivial
    return s
