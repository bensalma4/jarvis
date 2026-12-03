"""Tests for comments.py – the log of what JARVIS said on its own, Ben's feedback, and learning when to speak."""
import os, tempfile, time
import comments as C

d = tempfile.mkdtemp(); db = os.path.join(d, 'm.sqlite3')
c = C.Comments(db)
T = 1_800_000_000.0
H = 3600

# logging
a = c.log('SUGGESTION', 'Tidy Downloads', '40 old installers.', 'Offer plan_files', via='app', now=T)
b = c.log('PC HEALTH', 'Memory at 93%', 'Chrome uses 6 GB.', now=T + 10)
assert a and b and b > a
items = c.items()
assert [i['id'] for i in items] == [b, a], items                              # newest first
assert items[1]['section'] == 'SUGGESTION' and items[1]['rating'] is None and items[1]['via'] == 'app'
assert items[0]['via'] == 'bubble'
assert c.log('', '', '') is None                                              # nothing to log
assert len(c.log('ROUTINE', 'x' * 900, 'y' * 5000, now=T) and c.get(c.items()[0]['id'])['text']) <= C.MAX_TEXT
c.clear()

# rating: by id, or the latest comment when no id is given
a = c.log('SUGGESTION', 'Tidy Downloads', 'msg', now=T)
b = c.log('PC HEALTH', 'Memory', 'msg', now=T + 60)
r = c.rate('helpful', now=T + 120); assert r['ok'] and r['id'] == b, r         # latest
r = c.rate('not_useful', a, 'I clean it myself', now=T + 130); assert r['ok'] and r['id'] == a
assert c.get(a)['rating'] == 'not_useful' and c.get(a)['note'] == 'I clean it myself'
r = c.rate('helpful', a, now=T + 140); assert c.get(a)['rating'] == 'helpful'  # changing your mind replaces it
assert 'error' in c.rate('meh', a)
assert 'error' in c.rate('helpful', 999)
assert 'error' in C.Comments(os.path.join(d, 'empty.sqlite3')).rate('helpful')  # nothing said yet
# aliases people actually say
assert C.rating_of('useful') == 'helpful' and C.rating_of('not useful') == 'not_useful' and C.rating_of('later') == 'not_now'
assert C.rating_of('Not Now') == 'not_now' and C.rating_of('???') is None
# "latest" only reaches back a while: an old comment isn't rated by accident
c.clear(); c.log('SUGGESTION', 't', 'm', now=T)
assert 'error' in c.rate('helpful', now=T + C.LATEST_SECONDS + 1)
c.clear()

# allow: reminders always; "not now" quiets that kind for a while; often "not useful" pauses it a day, then tries again
assert c.allow('SUGGESTION', now=T) == (True, '')
c.rate('not_now', c.log('SUGGESTION', 't', 'm', now=T), now=T + 5)
ok, why = c.allow('SUGGESTION', now=T + 60); assert not ok and 'not now' in why, why
assert c.allow('PC HEALTH', now=T + 60)[0]                                    # other kinds aren't affected
assert c.allow('SUGGESTION', now=T + C.NOT_NOW_HOURS * H + 10)[0]
assert c.allow('REMINDER', now=T + 60)[0]                                     # he asked for reminders

c.clear()
for k in range(3):                                                           # 2 not useful + 1 helpful: 33% helpful
    c.rate('not_useful' if k < 2 else 'helpful', c.log('ROUTINE', 't', 'm', now=T + k), now=T + k + 1)
ok, why = c.allow('ROUTINE', now=T + 100); assert ok, 'helpful 1/3 is the edge, still allowed'
c.rate('not_useful', c.log('ROUTINE', 't', 'm', now=T + 200), now=T + 201)    # 1/4 helpful
ok, why = c.allow('ROUTINE', now=T + 300); assert not ok and 'not useful' in why, why
ok, _ = c.allow('ROUTINE', now=T + 201 + C.PAUSE_HOURS * H + 1); assert ok, 'after the pause it tries again'
assert c.allow('REMINDER', now=T + 300)[0]
# a few ratings aren't enough to judge
c.clear(); c.rate('not_useful', c.log('ROUTINE', 't', 'm', now=T), now=T + 1)
assert c.allow('ROUTINE', now=T + 10)[0]
# only recent ratings count: helpful lately outweighs a bad stretch long ago
c.clear()
for k in range(5): c.rate('not_useful', c.log('ROUTINE', 't', 'm', now=T + k), now=T + k)
for k in range(C.WINDOW): c.rate('helpful', c.log('ROUTINE', 't', 'm', now=T + 100 + k), now=T + 100 + k)
assert c.allow('ROUTINE', now=T + 200)[0]

# stats per kind
c.clear()
c.rate('helpful', c.log('SUGGESTION', 't', 'm', now=T), now=T); c.log('SUGGESTION', 't', 'm', now=T)
c.rate('not_now', c.log('PC HEALTH', 't', 'm', now=T), now=T)
st = c.stats()
assert st['SUGGESTION'] == {'shown': 2, 'helpful': 1, 'not_useful': 0, 'not_now': 0}, st
assert st['PC HEALTH']['not_now'] == 1

# keeps the log bounded
c.clear()
for k in range(C.KEEP + 30): c.log('SUGGESTION', 't', str(k), now=T + k)
assert len(c.items(limit=10_000)) == C.KEEP
assert C.kind_label('PC HEALTH') == 'PC Health' and C.kind_label('NEW ROUTINE IDEA') == 'New routine idea'
# "stop" ("don't remind me about this"): that kind is off until Ben turns it back on (or finds one helpful)
c.clear()
for w in ('stop', "don't remind me", 'dont remind me', 'never', 'mute', 'Stop'):
    assert C.rating_of(w) == 'stop', w
idea = c.log('NEW ROUTINE IDEA', 'Make this automatic?', 'Open NinjaTrader at 9:30?', now=T)
r = c.rate('stop', idea, now=T + 5); assert r['ok'] and r['rating'] == 'stop', r
for later in (T + 60, T + 3 * 24 * 3600, T + 400 * 24 * 3600):                       # not a pause: off for good
    ok, why = c.allow('NEW ROUTINE IDEA', now=later); assert not ok and 'asked not to' in why, (later, why)
assert c.allow('SUGGESTION', now=T + 60)[0], 'other kinds go on'
assert c.muted() == ['NEW ROUTINE IDEA']
assert c.unmute('NEW ROUTINE IDEA') and c.allow('NEW ROUTINE IDEA', now=T + 100)[0] and c.muted() == []
assert not c.unmute('NEW ROUTINE IDEA'), 'nothing to unmute'
c.rate('stop', c.log('ROUTINE', 'Morning', 'Opened NinjaTrader.', now=T), now=T)
assert not c.allow('ROUTINE', now=T + 10)[0]
c.rate('helpful', c.log('ROUTINE', 'Morning', 'Opened the journal.', now=T + 20), now=T + 21)    # rated one helpful (in the window)
assert c.allow('ROUTINE', now=T + 30)[0], 'a helpful one turns the kind back on'
c.rate('stop', c.log('REMINDER', 'Reminder', 'Stretch', now=T), now=T)
assert c.allow('REMINDER', now=T + 10)[0], 'reminders he set always come'
c.rate('stop', c.log('PC HEALTH', 'Memory', 'x', now=T), now=T)
assert 'PC HEALTH' in C.Comments(db).muted(), 'remembered across restarts'
# a 'no' to one thing: the comment carries what it was about, and the owner hears about the rating
seen = []
c2 = C.Comments(db, on_rate=lambda com, r: seen.append((com['section'], com['ref'], r)))
i = c2.log('NEW ROUTINE IDEA', 'Make this automatic?', 'Open NinjaTrader at 9:30?', ref='time:weekdays:ninjatrader.exe', now=T)
assert c2.get(i)['ref'] == 'time:weekdays:ninjatrader.exe'
c2.rate('not_useful', i, now=T + 1)
assert seen == [('NEW ROUTINE IDEA', 'time:weekdays:ninjatrader.exe', 'not_useful')], seen
assert c2.allow('NEW ROUTINE IDEA', now=T + 2)[0], 'one "not relevant" turns off that one idea, not the kind'
print('comments tests: passed')
