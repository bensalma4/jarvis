"""UI test for Connect AI (0.3.3). Run: python test_connect_ui.py"""
import tkinter as tk
from tkinter import ttk
from pathlib import Path
import tempfile, json
from types import SimpleNamespace
from unittest.mock import patch
from jarvis import Store, App
from ai_ui import AIPanel
from ui_helpers import install_edit_support, handle_control_key
import ai_engine as eng


class MockApp:
    label = App.label; button = App.button
    def __init__(self, root, store):
        self.root = root; self.store = store; self.enabled = False; self.suggestions_on = False
    def dismiss_popup(self): pass


def descendants(w):
    for child in w.winfo_children():
        yield child
        yield from descendants(child)


def find(w, kind, text=None):
    return next(x for x in descendants(w) if isinstance(x, kind) and (text is None or x.cget('text') == text))


with tempfile.TemporaryDirectory() as d:
    r = tk.Tk(); r.geometry('300x200'); install_edit_support(r)
    store = Store(Path(d) / 'memory.sqlite3')
    # Simulate a 0.3.2 user: old Haiku rates and an OpenAI profile enabled.
    old = eng.defaults(); old['profiles'][0]['rate_in'] = 1.0; old['profiles'][0]['rate_out'] = 5.0
    old['profiles'][1]['enabled'] = True
    store.put('ai_config', json.dumps(old)); store.put('ai_secret_openai', 'encrypted-old')
    app = MockApp(r, store); panel = AIPanel(app, Path(d) / 'memory.sqlite3')
    haiku = next(p for p in panel.cfg['profiles'] if p['name'] == 'Claude Haiku')
    assert (haiku['rate_in'], haiku['rate_out']) == (.10, .50), 'rate migration'
    assert json.loads(store.get('ai_config'))['profiles'][0]['rate_in'] == .10, 'migration persisted'
    assert panel.profiles() == [], 'hidden providers are not used'

    panel.window(); panel.settings(); r.update()
    w = panel.settings_win; assert w.grab_current() is None
    book = find(w, ttk.Notebook)
    assert [book.tab(t, 'text') for t in book.tabs()] == ['Claude', 'Privacy & budget', 'Rates']
    tab = r.nametowidget(book.tabs()[0]); entry = find(tab, ttk.Entry)
    paste = find(tab, ttk.Button, 'Paste key'); check = find(tab, ttk.Checkbutton, 'Claude Haiku')
    assert entry.winfo_viewable() and paste.winfo_viewable() and check.winfo_viewable()

    # 1) Paste button
    w.clipboard_clear(); w.clipboard_append('sk-ant-dummy'); r.update()
    paste.invoke(); r.update(); assert entry.get() == 'sk-ant-dummy'; assert 'selected' in check.state()
    # 2) Ctrl+V on a Hebrew layout: keysym is a Hebrew letter, keycode is VK_V (86)
    entry.delete(0, 'end')
    assert handle_control_key(SimpleNamespace(keysym='hebrew_he', keycode=86, widget=entry)) == 'break'
    r.update(); assert entry.get() == 'sk-ant-dummy', 'Hebrew-layout Ctrl+V'
    # Latin layout is left to Tk (no double paste)
    assert handle_control_key(SimpleNamespace(keysym='v', keycode=86, widget=entry)) is None
    # Hebrew-layout Ctrl+A selects all
    handle_control_key(SimpleNamespace(keysym='hebrew_shin', keycode=65, widget=entry))
    assert entry.selection_present()
    # 3) Right-click menu is bound on ttk.Entry
    assert 'show_edit_menu' in r.bind_class('TEntry', '<Button-3>')

    with patch.object(eng, 'crypt', side_effect=lambda x: 'encrypted-' + x):
        find(w, ttk.Button, 'Save settings').invoke(); r.update()
    assert panel.settings_win is None
    assert store.get('ai_secret_anthropic') == 'encrypted-sk-ant-dummy'
    saved = json.loads(store.get('ai_config'))
    assert [p['name'] for p in saved['profiles']] == list(eng.PROFILES), 'hidden profiles kept'
    assert [p['name'] for p in panel.profiles()] == ['Claude Haiku']

    panel.settings(); r.update(); w = panel.settings_win
    with patch.object(panel, 'start') as start:
        find(w, ttk.Button, 'Save & test selected provider').invoke(); r.update()
        assert start.call_args.args == ('test',) and start.call_args.kwargs['only']['name'] == 'Claude Haiku'
    assert store.get('ai_secret_anthropic') == 'encrypted-sk-ant-dummy', 'blank field keeps saved key'
    r.destroy(); store.db.close()
    print('UI OK: migration, Claude-only tabs, paste button, Hebrew Ctrl+V/Ctrl+A, right-click, save, save & test.')
