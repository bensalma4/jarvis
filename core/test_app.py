"""App behaviour tests (0.3.4). Run: python test_app.py"""
import tempfile, time, tkinter as tk
from pathlib import Path
from unittest.mock import patch
from datetime import timedelta, datetime, timezone
import jarvis, files
from jarvis import Store, App, now_utc

with tempfile.TemporaryDirectory() as d:
    jarvis.DATA = Path(d)
    r = tk.Tk(); s = Store(Path(d) / 'memory.sqlite3'); app = App(r, s); r.update()

    # Default do-not-disturb list and Connect AI button visible when not connected
    assert app.quiet == set()                      # no app-specific default
    app.quiet = {'ninjatrader.exe'}                # user-chosen do-not-disturb app for the tests below
    assert app.connect_btn.winfo_manager() == 'pack'

    # Single-instance windows: second click raises the existing one
    app.settings(); first = app._windows['settings']; app.settings()
    assert app._windows['settings'] is first
    assert sum(isinstance(w, tk.Toplevel) and w.title() == 'JARVIS / Settings' for w in r.winfo_children()) == 1
    first.destroy()

    # Do not disturb: no pop-up and nothing marked as shown while a quiet app is in front
    app.enabled = True
    with patch.object(jarvis, 'foreground_raw', return_value='ninjatrader.exe'):
        assert app.propose('routine:code.exe', 'msg', 'code.exe', now_utc()) is False
        assert not s.suggested('routine:code.exe', now_utc().astimezone().date().isoformat())
        app.offer('AI insight', None)            # AI path: card updated, no pop-up
        assert not app.popup_open() and app.insight.cget('text') == 'AI insight'
    with patch.object(jarvis, 'foreground_raw', return_value='code.exe'):
        assert app.propose('routine:chrome.exe', 'Open Chrome?', 'chrome.exe', now_utc()) is True
        assert app.popup is not None and app.popup.winfo_exists()
    app.dismiss_popup()

    # Monitoring survives single errors; pauses after 3 in a row
    app.enabled = True; s.put('enabled', '1')
    with patch.object(jarvis, 'idle_seconds', side_effect=RuntimeError('db locked')):
        app.tick(); app.tick()
        assert app.enabled and app.tick_errors == 2
        app.tick()
        assert not app.enabled and s.get('enabled') == '0' and 'repeated errors' in app.insight.cget('text')
    with patch.object(jarvis, 'idle_seconds', return_value=999), patch.object(jarvis, 'foreground', return_value=None):
        app.enabled = True; app.tick(); assert app.tick_errors == 0

    # Launch of a registered app does not ask a second confirmation
    exe = Path(d) / 'code.exe'; exe.write_text('x'); s.register('code.exe', str(exe))
    with patch.object(jarvis.subprocess, 'Popen') as popen, patch.object(jarvis.messagebox, 'askyesno') as ask:
        app.launch('code.exe'); popen.assert_called_once(); ask.assert_not_called()

    # Habits window with data renders sections
    app.learned = {'routines': [('code.exe', 600, 5, False)], 'sequences': [('chrome.exe', 'code.exe', 4, 5)], 'lapses': []}
    app.habits_window(); r.update()

    # --- Stage 1: spans, sessions, Timeline, resume ---
    app.enabled = True; app.span = None; t0 = now_utc() - timedelta(hours=20); mt = 1000.0
    for i in range(120):                       # 10 minutes in VS Code on one file
        app.record_span('code.exe', 'TradeLens_9.html - Visual Studio Code', t0 + timedelta(seconds=5 * i), mt + 5 * i)
    app.record_span('chrome.exe', 'Bank Leumi - Google Chrome', t0 + timedelta(seconds=600), mt + 600)
    app.record_span('chrome.exe', 'Bank Leumi - Google Chrome', t0 + timedelta(seconds=605), mt + 605)
    rows = s.db.execute('SELECT app,title,seconds FROM focus ORDER BY id').fetchall()
    assert rows[0] == ('code.exe', 'TradeLens_9.html - Visual Studio Code', 595), rows[0]
    assert rows[1][1] == '[hidden]' and len(rows) == 2, rows
    app.record_span(None, '', t0, mt + 700); assert app.span is None
    # titles off -> spans still recorded, without titles
    app.record_titles = False; app.record_span('code.exe', 'Secret.txt - Notepad', t0 + timedelta(seconds=700), mt + 710)
    assert s.db.execute('SELECT title FROM focus ORDER BY id DESC').fetchone()[0] == ''
    app.record_titles = True
    ss = app.recent_sessions(); assert len(ss) == 1 and ss[0]['apps'][0][0] == 'code.exe'
    # resume offers the last session
    s.db.execute('DELETE FROM suggestions'); app.last_offer = -1e9
    with patch.object(jarvis, 'foreground_raw', return_value='explorer.exe'), patch.object(jarvis, 'foreground', return_value=None):
        app.resume()
    assert 'Last session' in app.insight.cget('text') and 'TradeLens_9.html' in app.insight.cget('text'), app.insight.cget('text')
    app.dismiss_popup()
    # Timeline renders and can delete a session
    app.timeline_window(); r.update(); tl = app._windows['timeline']
    from tkinter import ttk
    def walk(w):
        for c in w.winfo_children(): yield c; yield from walk(c)
    tree = next(x for x in walk(tl) if isinstance(x, ttk.Treeview))
    # session is ~20h ago: today or yesterday depending on clock; step back a day if empty
    if not tree.get_children():
        next(x for x in walk(tl) if isinstance(x, ttk.Button) and x.cget('text') == '◀').invoke(); r.update()
    assert len(tree.get_children()) == 1
    with patch.object(jarvis.messagebox, 'askyesno', return_value=True):
        next(x for x in walk(tl) if isinstance(x, ttk.Button) and x.cget('text') == 'Delete session').invoke(); r.update()
    assert s.db.execute('SELECT COUNT(*) FROM focus').fetchone()[0] == 0
    app.update_session_line()
    # A session crossing midnight is shown whole on the day it started and deleted whole
    mid = datetime.combine(datetime.now().date(), datetime.min.time()).astimezone() - timedelta(days=1)
    app.span = None
    for i in range(48):                                          # 23:56 -> 00:00 -> 00:00:20 next day... 4 min
        app.record_span('code.exe', 'Night.py - VS Code', mid - timedelta(minutes=4) + timedelta(seconds=5 * i), 9000 + 5 * i)
    app.timeline_window(); r.update(); tl = app._windows['timeline']
    tree = next(x for x in walk(tl) if isinstance(x, ttk.Treeview))
    next(x for x in walk(tl) if isinstance(x, ttk.Button) and x.cget('text') == 'Go to today').invoke()
    for _ in range(2): next(x for x in walk(tl) if isinstance(x, ttk.Button) and x.cget('text') == '◀').invoke()
    r.update(); assert len(tree.get_children()) == 1, tree.get_children()
    with patch.object(jarvis.messagebox, 'askyesno', return_value=True):
        next(x for x in walk(tl) if isinstance(x, ttk.Button) and x.cget('text') == 'Delete session').invoke(); r.update()
    assert s.db.execute("SELECT COUNT(*) FROM focus WHERE title='Night.py - VS Code'").fetchone()[0] == 0

    # --- Private browsing: a window that showed an Incognito page stays private until it closes ---
    app.span = None; t1 = now_utc(); mt = 5000.0
    app.record_span('chrome.exe', 'New Incognito Tab - Google Chrome', t1, mt, hwnd=111)
    app.record_span('chrome.exe', 'how to hide a surprise gift - Google Search - Google Chrome', t1 + timedelta(seconds=5), mt + 5, hwnd=111)
    app.record_span('chrome.exe', 'MGC chart - TradingView - Google Chrome', t1 + timedelta(seconds=10), mt + 10, hwnd=222)
    got = [r[0] for r in s.db.execute('SELECT title FROM focus ORDER BY id')]
    assert got == ['[hidden]', 'MGC chart - TradingView - Google Chrome'], got
    assert 'surprise' not in ' '.join(got)
    # Hebrew Chrome private window (real title from Ben's PC)
    s.db.execute('DELETE FROM focus'); s.db.commit(); app.span = None
    app.record_span('chrome.exe', 'כרטיסייה פרטית חדשה - Google Chrome', t1, mt + 100, hwnd=444)
    app.record_span('chrome.exe', 'מתנה מפתיעה - חיפוש ב-Google - Google Chrome', t1 + timedelta(seconds=5), mt + 105, hwnd=444)
    assert [r[0] for r in s.db.execute('SELECT title FROM focus ORDER BY id')] == ['[hidden]']
    # Manual private mode hides every title for an hour, then turns off by itself
    app.toggle_private(); assert app.private_active() and 'PRIVATE MODE' in app.status.cget('text')
    app.record_span('code.exe', 'Secret.txt - VS Code', t1 + timedelta(seconds=20), mt + 20, hwnd=333)
    assert s.db.execute('SELECT title FROM focus ORDER BY id DESC').fetchone()[0] == '[hidden]'
    app.private_until = time.monotonic() - 1; app.watch_private(); assert not app.private_active()
    assert 'PRIVATE' not in app.status.cget('text')

    # --- PC Health ---
    import health
    from health import Snapshot, AppUsage
    GB = 1024 ** 3
    app.quiet = set()
    def hs(ts, cpu=30, ram=50, apps=(('resolve.exe', 60, 3 * GB), ('code.exe', 5, GB))):
        return Snapshot(ts, cpu, ram, 8 * GB, 16 * GB, [AppUsage(n, c, m, [1]) for n, c, m in apps], 100 * GB, 500 * GB)
    app.detector = health.Detector(); app.dismiss_popup()
    app.on_snapshot(hs(1000), 'code.exe', True, False)
    assert app.pc_status.cget('text') == 'PC · CPU 30% · RAM 50%'
    app.on_snapshot(hs(1125), 'code.exe', True, False)         # 2+ min of DaVinci Resolve in the background
    assert app.popup is not None and 'DaVinci Resolve' in app.insight.cget('text')
    texts = list(app.popup.actions)
    assert 'Lower priority' in texts and 'Close app…' in texts, texts
    assert s.alerts()[0][1] == 'hog'
    with patch.object(health, 'lower_app', return_value={'exe': 'resolve.exe', 'found': 3, 'changed': 3, 'denied': 0}) as low:
        app.popup.press('Lower priority')
        low.assert_called_once_with('resolve.exe')
    assert app.popup is None and 'Lowered the priority' in app.insight.cget('text')
    # closing an app always asks first
    with patch.object(jarvis.messagebox, 'askyesno', return_value=False) as ask, patch.object(health, 'close_app') as end:
        app.health_action('end', 'resolve.exe'); ask.assert_called_once(); end.assert_not_called()
    with patch.object(jarvis.messagebox, 'askyesno', return_value=True), \
         patch.object(health, 'close_app', return_value={'exe': 'resolve.exe', 'found': 2, 'closed': 0, 'denied': 2}):
        app.health_action('end', 'resolve.exe')
    assert "didn't let JARVIS close it" in app.insight.cget('text'), app.insight.cget('text')
    # do-not-disturb app in front: card only, no pop-up
    app.quiet = {'game.exe'}
    with patch.object(jarvis, 'foreground_raw', return_value='game.exe'):
        app.health_alert(health.Alert('cpu_high', 'cpu_high', 'CPU at 95%', 'msg', None, ('taskmgr',)))
    assert app.popup is None and 'CPU at 95%' in app.insight.cget('text'); app.quiet = set()
    # alerts switched off: logged, nothing shown
    app.health_on = False; before = app.insight.cget('text')
    app.health_alert(health.Alert('disk_low', 'disk_low', 'Disk', 'msg', None, ('disk',)))
    assert app.insight.cget('text') == before and s.alerts()[0][3] == 'Disk'; app.health_on = True
    # one history row per minute
    app.health_minute = now_utc().replace(second=0, microsecond=0) - timedelta(minutes=1); app.health_acc = [hs(1), hs(2, cpu=50)]
    app.on_snapshot(hs(3), 'code.exe', False, False)
    row = s.health_since(now_utc() - timedelta(hours=1))[-1]
    assert round(row[1]) == 37 and row[3] == 'resolve.exe', row
    # PC Health window renders live data
    app.snap = hs(5000); app.health_window(); r.update(); hw = app._windows['health']
    htree = next(x for x in walk(hw) if isinstance(x, ttk.Treeview))
    assert htree.get_children()[0] == 'resolve.exe'
    app.on_snapshot(hs(5005, cpu=10), 'code.exe', True, False); r.update()

    # --- Ask JARVIS ---
    app.span = None
    app.record_span('msedge.exe', 'Ask JARVIS', now_utc(), 20000.0, hwnd=900)            # our own chat window
    assert app.span is None
    app.record_span('code.exe', 'TradeLens_9.html - Visual Studio Code', now_utc(), 20005.0, hwnd=901)
    assert app.current_title == 'TradeLens_9.html - Visual Studio Code'
    with patch.object(jarvis, 'find_edge', return_value='C:/Edge/msedge.exe'), patch.object(jarvis.subprocess, 'Popen') as popen:
        app.open_chat()
        args = popen.call_args.args[0]
        assert args[0] == 'C:/Edge/msedge.exe' and args[1].startswith('--app=http://127.0.0.1:') and app.chat.token in args[1]
        app.open_chat(); assert popen.call_count == 2            # same server reused
    import urllib.request, json as _json
    req = urllib.request.Request(f'http://127.0.0.1:{app.chat.port}/api/state', headers={'X-Jarvis-Token': app.chat.token})
    state = _json.loads(urllib.request.urlopen(req, timeout=5).read())
    assert state['consent'] is False
    ctx = app.chat.engine.context
    assert 'VS Code' in ctx.brief()
    # screen capture is refused for private windows and in private mode
    app.last_work_hwnd = 555; app.private_windows.add(555)
    try: app.capture_work_window(); raise AssertionError('should refuse')
    except RuntimeError as e: assert 'private' in str(e)
    app.private_windows.clear(); app.toggle_private()
    try: app.capture_work_window(); raise AssertionError('should refuse')
    except RuntimeError as e: assert 'Private mode' in str(e)
    app.toggle_private()
    app.chat.stop()

    # --- Actions & routines ---
    import actions, routines
    exe = Path(d) / 'NinjaTrader.exe'; exe.write_text('x')
    app.index.learn('ninjatrader.exe', str(exe)); app.index.menu_dirs = []
    assert app.can_open('ninjatrader.exe') and not app.can_open('nothing.exe')
    now = datetime.now().astimezone()
    rid = app.routines.save({'name': 'Trading', 'trigger': {'type': 'time', 'at': now.strftime('%H:%M'), 'days': 'daily'},
                             'actions': [{'type': 'open_app', 'app': 'ninjatrader.exe'}]})
    app.dismiss_popup(); app.quiet = set()
    with patch.object(actions, 'is_running', return_value=False), patch.object(actions.subprocess, 'Popen') as po, \
         patch.object(jarvis, 'foreground_raw', return_value='code.exe'):
        app.executor.platform = 'win32'
        app.automation_tick(); po.assert_called_once()
        assert 'Routine "Trading"' in app.insight.cget('text') and app.popup is not None
        app.automation_tick(); po.assert_called_once()                          # once a day
    assert app.routines.get(rid)['last_run']
    # do-not-disturb postpones a time routine
    rid2 = app.routines.save({'name': 'Later', 'trigger': {'type': 'time', 'at': now.strftime('%H:%M'), 'days': 'daily'}, 'actions': [{'type': 'remind', 'minutes': 5, 'text': 'x'}]})
    app.quiet = {'game.exe'}
    with patch.object(jarvis, 'foreground_raw', return_value='game.exe'):
        app.automation_tick(); assert not app.routines.get(rid2)['last_run']
    app.quiet = set(); app.routines.delete(rid2)
    # reminders pop up when due
    import sqlite3 as _sq
    with _sq.connect(jarvis.DATA / 'memory.sqlite3') as db2:
        db2.execute("INSERT INTO reminders(due, text) VALUES (?, 'Stretch')", ((now_utc() - timedelta(seconds=1)).isoformat(),))
    app.dismiss_popup(); app.automation_tick(); assert 'Stretch' in app.insight.cget('text')
    # a routine idea from habits -> toast -> Create
    app.dismiss_popup(); app.enabled = True; app.suggestions_on = True; app.proposal_time = -1e9
    app.learned = {'routines': [('code.exe', 600, 5, False)], 'sequences': [], 'lapses': []}
    with patch.object(jarvis, 'foreground_raw', return_value='explorer.exe'):
        assert app.propose_routine()
    app.popup.press('Create routine')
    assert any(r['trigger'].get('at') == '09:55' for r in app.routines.all()), app.routines.all()
    assert app.routines.proposals(app.learned, app.can_open) == []
    # Routines window + editor
    app.routines_window(); r.update(); rw = app._windows['routines']
    rtree = next(x for x in walk(rw) if isinstance(x, ttk.Treeview)); assert len(rtree.get_children()) == 2
    # chat hands: safe runs, confirm-tier only through perform()
    h = jarvis.Hands(app)
    assert h.apps('ninja')['learned_apps'][0]['exe'] == 'ninjatrader.exe'
    try: h.run({'type': 'close_app', 'app': 'chrome.exe'}); raise AssertionError('should need confirmation')
    except actions.ActionError as e: assert 'confirmation' in str(e)
    assert h.perform('routine', {'trigger': {'type': 'startup'}, 'actions': [{'type': 'open_app', 'app': 'ninjatrader.exe'}]}).startswith('Routine created')
    assert len(h.routines_info()['routines']) == 3

    # --- File jobs end to end: engine -> Allow card -> HTTP confirm -> job -> undo ---
    import http.client, json as _j, time as _t, os as _os
    outside = Path(tempfile.mkdtemp())                       # not inside JARVIS's (protected) data folder
    card = outside / 'card' / 'DCIM'; card.mkdir(parents=True)
    for n in ('A.RAF', 'A.JPG', 'B.MOV'): (card / n).write_bytes(_os.urandom(2000))
    dest = outside / 'Drive'; dest.mkdir()
    replies = iter([
        {'stop_reason': 'tool_use', 'content': [{'type': 'tool_use', 'id': 'f1', 'name': 'plan_files', 'input': {
            'source': str(card), 'destination': str(dest), 'new_folder': 'Shoot', 'mode': 'move', 'organize': 'type'}}], 'usage': {}},
        {'stop_reason': 'end_turn', 'content': [{'type': 'text', 'text': 'הכנתי תוכנית – לחץ Allow.'}], 'usage': {}}])
    with patch.object(jarvis, 'find_edge', return_value=None), patch.object(jarvis.webbrowser, 'open'):
        app.open_chat()
    eng_ = app.chat.engine; eng_.invoke = lambda body, key: next(replies); eng_.keyring = lambda: 'k'
    res = eng_.ask('c-files', 'תעביר את הקבצים מהכרטיס ל-Drive לתיקייה Shoot ממוינים לפי סוג')
    assert res['meta']['waiting'], res['meta']['tools']
    w = res['meta']['waiting'][0]; assert w['kind'] == 'files' and w['label'].startswith('Move 3 files'), w
    assert any(l.startswith('Originals:') for l in w['details'])
    def call(method, path, body=None):
        c = http.client.HTTPConnection('127.0.0.1', app.chat.port, timeout=10)
        c.request(method, path, body=_j.dumps(body) if body is not None else None,
                  headers={'Host': f'127.0.0.1:{app.chat.port}', 'X-Jarvis-Token': app.chat.token, 'Content-Type': 'application/json'})
        out = _j.loads(c.getresponse().read()); c.close(); return out
    x = call('POST', '/api/confirm', {'id': w['id'], 'allow': True}); assert x['ok'] and x['job'], x
    for _ in range(50):
        st = call('GET', '/api/job?id=' + x['job'])
        if st['status'] != 'running': break
        _t.sleep(0.1)
    assert st['status'] == 'done' and st['done_files'] == 3 and st['errors'] == [], st
    assert sorted(p.name for p in (dest / 'Shoot').iterdir()) == ['Photos', 'RAW', 'Video'] and not list(card.iterdir())
    u = call('POST', '/api/undo', {'id': x['job']})
    for _ in range(50):
        st = call('GET', '/api/job?id=' + u['job'])
        if st['status'] != 'running': break
        _t.sleep(0.1)
    assert sorted(p.name for p in card.iterdir()) == ['A.JPG', 'A.RAF', 'B.MOV'] and not (dest / 'Shoot').exists()
    assert call('POST', '/api/confirm', {'id': w['id'], 'allow': True})['result'].startswith('This request expired')
    # JARVIS's own data folder is protected
    try: app.chat.hands.plan_files({'source': str(jarvis.DATA), 'destination': str(dest), 'mode': 'copy'}); raise AssertionError
    except files.FileError as e: assert 'protected' in str(e)
    # --- Memory (0.9): shared brain, ask once, learn in the background, Memory window ---
    assert app.chat.engine is app.brain() and app.brain().memory is app.memory
    s.put('ai_secret_anthropic', 'encrypted-dummy'); s.put('memory_learning', '')
    app.dismiss_popup(); app.learn_check = -1e9; app.ctx.has_activity = lambda day: True
    app.ctx.timeline = lambda day: {'day': day, 'sessions': [{'time': '21:00–23:00', 'windows': [{'app': 'VS Code', 'title': 'TradeLens_9.html'}]}], 'total_active': '2h'}
    with patch.object(jarvis, 'foreground_raw', return_value='code.exe'):
        app.memory_tick()
    assert app.popup is not None, 'asks once before learning'
    app.popup.press('Turn on')
    assert s.get('memory_learning') == '1' and not app.popup_open()
    digests = []
    def fake(body, key):
        digests.append(body); data = _j.loads(body['messages'][0]['content'][0]['text'])
        return {'content': [{'type': 'tool_use', 'name': 'update_memory', 'id': 'u', 'input': {'ops': [
            {'op': 'add', 'kind': 'project', 'text': f"Works on TradeLens_9.html in VS Code ({data['day']})"}]}}], 'usage': {'input_tokens': 3000, 'output_tokens': 200}}
    app.brain().invoke = fake
    app.memory_tick()
    for _ in range(100):
        if not app.learning: break
        _t.sleep(0.05)
    assert len(digests) == 3 and digests[0]['tool_choice'] == {'type': 'auto'}, len(digests)   # Sonnet thinks: no forced tool (400)
    assert all(d['model'] == 'claude-sonnet-5-5' for d in digests), [d['model'] for d in digests]   # learning thinks harder
    # Sonnet not available on this key: the day is still learned, on Haiku
    import assistant as _as, memory as memmod
    fb = []
    def no_sonnet(body, key):
        fb.append(body['model'])
        if body['model'] == 'claude-sonnet-5-5': raise _as.eng.AIError('model not available')
        return fake(body, key)
    calls = app.learn_complete(app.brain())
    app.brain().invoke = no_sonnet
    r_, cost_ = calls(memmod.DIGEST_SYSTEM, [{'role': 'user', 'content': [{'type': 'text', 'text': _j.dumps({'day': '2026-01-02'})}]}],
                      [memmod.DIGEST_TOOL], {'type': 'tool', 'name': 'update_memory'})
    assert fb == ['claude-sonnet-5-5', 'claude-haiku-5-5'] and r_['content'][0]['name'] == 'update_memory', fb
    app.brain().invoke = fake
    app.memory_tick()                                       # shows the news on the main card
    assert app.insight.cget('text').startswith('Memory: Learned: Works on TradeLens_9.html'), app.insight.cget('text')
    assert app.memory.pending_days(datetime.now().astimezone().date(), lambda d: True) == []
    # Memory window: list, add, edit, remove
    app.memory_window(); r.update(); mw = app._windows['memory']
    mtree = next(x for x in walk(mw) if isinstance(x, ttk.Treeview)); assert len(mtree.get_children()) == 1   # same project on 3 days = one item, seen 3 times
    assert app.memory.items()[0]['seen'] == 3
    entry = next(x for x in walk(mw) if isinstance(x, ttk.Entry) and not isinstance(x, ttk.Combobox))
    entry.insert(0, 'Prefers moving camera files, not copying'); next(x for x in walk(mw) if isinstance(x, ttk.Button) and x.cget('text') == 'Add').invoke(); r.update()
    assert len(mtree.get_children()) == 2 and any(i['source'] == 'ben' for i in app.memory.items())
    first = mtree.get_children()[0]; assert mtree.item(first)['values'][2] == 'You'
    mtree.selection_set(mtree.get_children()[1]); r.update()
    next(x for x in walk(mw) if isinstance(x, ttk.Button) and x.cget('text') == 'Remove').invoke(); r.update()
    assert len(mtree.get_children()) == 1 and len(app.memory.rejected()) == 1
    # the chat now carries memory in its system prompt
    app.brain().invoke = lambda body, key: (digests.append(body), {'stop_reason': 'end_turn', 'content': [{'type': 'text', 'text': 'ok'}], 'usage': {}})[1]
    app.brain().ask('c-mem', 'מה אני עושה בדרך כלל?')
    assert 'Ben said] Prefers moving camera files' in digests[-1]['system'] and 'remember' in [t['name'] for t in digests[-1]['tools']]
    # --- Orb (0.10): notes come from the orb; mood follows the chat ---
    assert app.orb is not None and app.orb.mode == 'needed'
    app.brain().busy = 1; assert app.orb_mood() == 'thinking'; app.brain().busy = 0; assert app.orb_mood() == 'idle'
    app.toggle_orb_mode(); assert s.get('orb_mode') == 'always' and app.orb.visible
    app.toggle_orb_mode(); assert s.get('orb_mode') == 'needed' and not app.orb.visible
    app.dismiss_popup(); app.toast('REMINDER', 'Reminder', 'Stretch', [('OK', app.dismiss_popup, True)]); r.update()
    assert isinstance(app.popup, jarvis.orbmod.Bubble) and app.orb.bubble is app.popup
    app.dismiss_popup(); r.update(); assert app.orb.bubble is None
    s.put('orb_mode', 'off'); app.start_orb(); assert app.orb is None
    app.toast('REMINDER', 'Reminder', 'Stretch', [('OK', app.dismiss_popup, True)]); assert app.popup_open()   # plain note
    app.dismiss_popup(); s.put('orb_mode', 'needed'); app.start_orb()

    # --- Roamies / MCP (0.11): local server, Allow bubble in JARVIS, real file job ---
    import socket, threading as _th
    sk = socket.socket(); sk.bind(('127.0.0.1', 0)); port = sk.getsockname()[1]; sk.close()
    s.put('mcp_enabled', '1'); s.put('mcp_port', str(port)); app.start_mcp()
    assert app.mcp and app.mcp.running(), app.mcp and app.mcp.error
    tok = app.mcp_token(); assert tok == s.get('mcp_token') and len(tok) > 20
    def mcp(method, params, out):
        c = http.client.HTTPConnection('127.0.0.1', port, timeout=30)
        c.request('POST', '/mcp', body=_j.dumps({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params}),
                  headers={'Host': f'127.0.0.1:{port}', 'Authorization': 'Bearer ' + tok, 'Content-Type': 'application/json'})
        out.append(_j.loads(c.getresponse().read())); c.close()
    res = []; mcp('tools/call', {'name': 'get_now', 'arguments': {}}, res)
    now = _j.loads(res[0]['result']['content'][0]['text']); assert 'private_window' in now and now['private_window'] is False, now
    for n in ('C.RAF', 'C.JPG'): (card / n).write_bytes(_os.urandom(500))
    res = []; t = _th.Thread(target=mcp, args=('tools/call', {'name': 'plan_files', 'arguments': {'source': str(card), 'destination': str(dest), 'new_folder': 'FromRoamies', 'mode': 'copy', 'organize': 'type'}}, res)); t.start()
    for _ in range(100):
        r.update(); _t.sleep(0.03)
        if app.popup_open() and 'Allow' in getattr(app.popup, 'actions', {}): break
    assert app.popup_open() and app.popup.actions, 'approval bubble shown'
    app.popup.press('Allow'); t.join(10); r.update()
    out = _j.loads(res[0]['result']['content'][0]['text']); assert out['approved'] and out['result']['job'], out
    for _ in range(50):
        st = app.brain().hands.job_state(out['result']['job'])
        if st['status'] != 'running': break
        _t.sleep(0.1)
    assert st['status'] == 'done' and (dest / 'FromRoamies').exists(), st
    # Linked to the JARVIS app: everyday notes go to it instead of bubbles; questions are asked there too
    app.dismiss_popup(); assert (jarvis.DATA / 'link.json').exists()
    c2 = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
    c2.request('GET', '/mcp/notes?after=0', headers={'Host': f'127.0.0.1:{port}', 'Authorization': 'Bearer ' + tok}); c2.getresponse().read(); c2.close()
    assert app.linked()
    app.health_alert(health.Alert('ram_high', 'ram_high', 'Memory at 93%', 'Chrome uses 6 GB.', 'chrome.exe', ('end',)))
    assert not app.popup_open(), 'spoken by the app, not a bubble'
    note = app.mcp.notes.items[-1]; assert note['section'] == 'PC HEALTH' and 'chrome.exe' in note['hint'] and 'close_app' in note['hint'], note
    app.offer('You often open VS Code now. Open it?', 'code.exe'); assert app.mcp.notes.items[-1]['hint'] == 'If Ben agrees, open code.exe for him.'
    # every comment is logged with its number on the note; Ben's "not now" quiets that kind, reminders still come
    sug = app.mcp.notes.items[-1]; assert sug['comment'] and app.comments.get(sug['comment'])['via'] == 'app', sug
    assert note['comment'] and app.comments.get(note['comment'])['section'] == 'PC HEALTH'
    app.comments.rate('not_now', sug['comment']); n_before = len(app.mcp.notes.items)
    app.offer('Open Excel?', 'excel.exe'); assert len(app.mcp.notes.items) == n_before, 'held back after "not now"'
    app.toast('REMINDER', 'Reminder', 'Stretch', []); assert app.mcp.notes.items[-1]['text'] == 'Stretch', 'reminders always come'
    # one face: a question from the core (Allow/Deny, Install/Later) is asked in the app, never in a core bubble
    res = []; t = _th.Thread(target=mcp, args=('tools/call', {'name': 'close_app', 'arguments': {'app': 'notepad.exe'}}, res)); t.start()
    for _ in range(100):
        if app.mcp.notes.open_asks(): break
        _t.sleep(0.03)
    q = app.mcp.notes.open_asks(); assert len(q) == 1 and q[0]['section'] == 'ROAMIES ASKS' and q[0]['choices'] == ['Allow', 'Deny'], q
    assert not app.popup_open(), 'no core bubble while the app is linked'
    assert app.app_command('answer', {'id': q[0]['id'], 'yes': False}); t.join(10)
    assert _j.loads(res[0]['result']['content'][0]['text'])['approved'] is False and not app.mcp.notes.open_asks()
    assert not app.app_command('answer', {'id': q[0]['id'], 'yes': True}), 'answered once only'
    rel_ = {'tag': 'jarvis-build-99', 'title': 'JARVIS build 99', 'size': 78_000_000}
    app.watch_link(); nxt = app.update_next; app.offer_update(rel_); assert not app.popup_open()
    q = app.mcp.notes.open_asks(); assert q[-1]['section'] == 'UPDATE' and q[-1]['choices'] == ['Install', 'Later'] and 'build 99' in q[-1]['text'], q
    assert app.app_command('answer', {'id': q[-1]['id'], 'yes': False}); app.pump_ui(); r.update()
    assert app.update_next > nxt + 3600, 'Later = ask again tomorrow'
    app.was_linked = False; app.update_next = nxt                         # as before, for the link checks below
    # the phone's events, through the link, into today's timeline; what JARVIS learned, for the phone
    from datetime import datetime as _dt
    ev = {'id': 'a1:1', 'kind': 'note', 'start': _dt.now().astimezone().isoformat(), 'text': 'Call the broker'}
    assert app.app_command('phone_events', {'events': [ev]}) == {'added': 1} and app.app_command('phone_events', {'events': [ev]}) == {'added': 0}
    import context as _cx                                   # (an earlier check put a fake timeline on app.ctx)
    assert [e['text'] for e in _cx.Context(app, app.memory.db_path).timeline('today').get('away', [])] == ['Call the broker']
    assert isinstance(app.app_command('memory_items', {})['items'], list)
    u = app.app_command('ai_usage', {'days': 30})['rows']                   # the Costs page: tokens by day and model
    assert isinstance(u, list) and all({'day', 'model', 'in', 'out', 'calls'} <= set(r) for r in u), u
    assert app.app_command('ai_usage', {'days': 'x'})['rows'] == u
    # the installer must not be a child of jarvis-core: the installer stops jarvis-core first, and a child would go
    # with it (every update from Dec 3 to Dec 10 closed itself that way). It starts through cmd's start, which exits.
    with patch.object(jarvis.sys, 'platform', 'win32'), patch.object(jarvis.subprocess, 'Popen') as po, \
         patch.object(jarvis.os, 'startfile', create=True) as sf:
        app.run_installer({'tag': 'jarvis-build-99', 'title': 'JARVIS build 99'}, r'C:\Users\x\updates\JARVIS_0.9.9_x64-setup.exe')
    assert not sf.called
    args, kw = po.call_args
    assert args[0][0].endswith('setup.exe') and args[0][1:] == ['/P', '/UPDATE', '/R'], args   # no pages or questions; JARVIS starts again
    # what Windows gets: no cmd, no quote characters to escape (cmd's start '""' became \"\" -> "cannot find '\\'")
    line = jarvis.subprocess.list2cmdline(args[0]); assert 'cmd' not in line.lower() and '"' not in line, line
    assert kw.get('close_fds') and kw.get('creationflags', 0) & 0x00000008 and kw['creationflags'] & 0x00000200, kw   # detached
    app.store.put('app_installed_tag', ''); app.insight.config(text='')       # as before, for the update checks below
    app.tell('JARVIS is up to date.'); assert app.mcp.notes.items[-1]['section'] == 'INFO' and app.mcp.notes.items[-1]['text'] == 'JARVIS is up to date.'
    app.comments_window(); r.update(); assert 'comments' in app._windows and app._windows['comments'].winfo_exists()
    # "not relevant" by voice to one routine idea: that idea is dismissed (it won't come back), not the whole kind
    idea = app.comments.log('NEW ROUTINE IDEA', 'Make this automatic?', 'Open NinjaTrader at 9:30?', ref='time:weekdays:ninjatrader.exe', via='app')
    app.bridge_rate = app.comments.rate('not_useful', idea); r.update(); app.pump_ui(); r.update()
    assert app.routines.proposal_state('time:weekdays:ninjatrader.exe') == 'dismissed'
    assert app.routines.proposal_state('time-app:weekdays:ninjatrader.exe') == 'dismissed'
    assert app.comments.allow('NEW ROUTINE IDEA')[0], 'the kind stays on'
    assert app.app_command('open', {'window': 'comments'})
    # linked = one face: the orb stays away; app commands open core windows
    app.watch_link(); assert app.was_linked and app.orb.hidden_until == float('inf') and not app.orb.visible
    assert app.app_command('open', {'window': 'timeline'}); r.update(); _t.sleep(0.05); r.update()
    assert 'timeline' in app._windows and app._windows['timeline'].winfo_exists()
    assert not app.app_command('open', {'window': 'evil'})
    with patch.object(app, 'exit') as ex:
        assert app.app_command('quit', {}); r.update(); _t.sleep(0.3); r.update(); assert ex.called
    core = _j.loads((jarvis.DATA / 'core.json').read_text()); assert core['script'].endswith('jarvis.py') and core['python']
    r.deiconify(); r.update(); app.hide(); r.update(); assert r.state() == 'withdrawn', r.state()      # not left in the taskbar
    # the core's tray icon is hidden on purpose while linked: a refresh must not bring the window back
    import tray as _tray
    ft = _tray.Tray.__new__(_tray.Tray); ft.live = True; ft.hidden = False; ft.added = False; ft.enabled = app.enabled; ft.private = False
    real_tray, app.tray = app.tray, ft; ft.hide()
    r.deiconify(); r.update(); app.hide(); r.update(); app.refresh(); r.update(); assert r.state() == 'withdrawn', r.state()
    app.tray = real_tray
    assert app.update_next <= time.monotonic() + 31, 'linking brings the update check forward'
    # the app went away (restarting, or the PC is going to sleep): the core waits FACE_GRACE before its own face,
    # and what it has to say meanwhile is kept for the app
    app.mcp.notes.last_poll = 0.0; assert not app.linked()
    app.watch_link(); assert not app.was_linked and app.app_face() and app.orb.hidden_until == float('inf'), 'waits for the app'
    app.toast('REMINDER', 'Reminder', 'Drink water', []); r.update()
    assert not app.popup_open() and app.mcp.notes.items[-1]['text'] == 'Drink water', 'kept for the app, no core bubble'
    app.face_wait_until = 0.0; app.watch_link(); assert not app.app_face() and app.orb.hidden_until == 0.0, 'the app did not come back'
    # the PC slept (Ben opens the laptop): the core waits for the app again instead of popping up first
    app.link_tick -= 120; app.watch_link(); assert app.app_face() and app.orb.hidden_until == float('inf')
    app.face_wait_until = 0.0; app.watch_link(); assert not app.app_face() and app.orb.hidden_until == 0.0
    # Deny / closing the bubble = no
    res = []; t = _th.Thread(target=mcp, args=('tools/call', {'name': 'close_app', 'arguments': {'app': 'notepad.exe'}}, res)); t.start()
    for _ in range(100):
        r.update(); _t.sleep(0.03)
        if app.popup_open(): break
    app.dismiss_popup(); t.join(10)
    assert _j.loads(res[0]['result']['content'][0]['text'])['approved'] is False
    s.put('mcp_enabled', '0'); app.start_mcp(); assert app.mcp is None

    # --- JARVIS app updates (0.13): offer, Install = verified download + installer, remembered tag ---
    import app_update as AU
    from datetime import timedelta as _td
    rel = {'tag': 'jarvis-build-3', 'title': 'jarvis-build-3', 'page': '', 'published': datetime.now(timezone.utc), 'name': 'JARVIS_0.1.55_x64-setup.exe',
           'size': 10, 'url': 'https://github.com/x', 'sha256': None}
    got = []
    with patch.object(AU, 'latest', return_value=rel), patch.object(AU, 'installed_time', return_value=datetime.now(timezone.utc) - _td(days=2)), \
         patch.object(AU, 'download', side_effect=lambda r_, d_, progress=None: (got.append(r_['tag']), jarvis.DATA / 'x.exe')[1]):
        app.dismiss_popup(); app.update_tick(force=True)
        for _ in range(100):
            r.update(); _t.sleep(0.02)
            if app.popup_open(): break
        assert app.popup_open() and 'Install' in app.popup.actions, 'update offered'
        app.popup.press('Install')
        for _ in range(100):
            r.update(); _t.sleep(0.02)
            if s.get('app_installed_tag'): break
    assert got == ['jarvis-build-3'] and s.get('app_installed_tag') == 'jarvis-build-3', (got, s.get('app_installed_tag'))
    with patch.object(AU, 'latest', return_value=rel), patch.object(AU, 'installed_time', return_value=None):
        app.update_tick(force=True)
        for _ in range(50):
            r.update(); _t.sleep(0.02)
            if 'up to date' in app.insight.cget('text') or 'not installed' in app.insight.cget('text'): break
    assert not app.popup_open() and 'up to date' in app.insight.cget('text'), 'the installed tag is the newest'
    s.put('app_installed_tag', ''); app.insight.config(text='')
    with patch.object(AU, 'latest', return_value=rel), patch.object(AU, 'installed_time', return_value=None):
        app.update_tick(force=True)
        for _ in range(50):
            r.update(); _t.sleep(0.02)
            if 'up to date' in app.insight.cget('text') or 'not installed' in app.insight.cget('text'): break
    assert not app.popup_open() and 'not installed' in app.insight.cget('text'), app.insight.cget('text')
    app.chat.stop()

    r.destroy(); s.db.close()
    print('App OK: single-instance windows, do-not-disturb, error tolerance, launch, habits, spans, sessions, resume, Timeline, PC Health, Ask JARVIS, routines, file jobs, memory, orb, MCP, app updates.')
