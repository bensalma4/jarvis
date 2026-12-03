"""Text-field helpers for Tkinter on Windows.

Tk binds clipboard shortcuts to Latin keysyms (Control-v), so Ctrl+V/C/X/A do
nothing while a Hebrew (or any non-Latin) keyboard layout is active. Tk entry
fields also have no right-click menu. install_edit_support() fixes both for
every Entry, ttk.Entry and Text widget in the application.
"""
import tkinter as tk

# Windows virtual-key codes are layout independent (VK_V is 86 on every layout).
VK_ACTIONS = {86: '<<Paste>>', 67: '<<Copy>>', 88: '<<Cut>>', 65: 'select_all'}
LATIN_KEYS = {'v', 'c', 'x', 'a'}
EDIT_CLASSES = ('Entry', 'TEntry', 'Text')


def select_all(widget):
    try:
        if isinstance(widget, tk.Text):
            widget.tag_add('sel', '1.0', 'end-1c')
        else:
            widget.selection_range(0, 'end')
            widget.icursor('end')
    except tk.TclError:
        pass


def handle_control_key(event):
    """Map Ctrl+<key> by physical key when the keysym is not Latin.

    Latin layouts are left to Tk's own bindings, so nothing runs twice.
    """
    if (event.keysym or '').lower() in LATIN_KEYS:
        return None
    action = VK_ACTIONS.get(event.keycode)
    if action is None:
        return None
    if action == 'select_all':
        select_all(event.widget)
    else:
        event.widget.event_generate(action)
    return 'break'


def _editable(widget):
    try:
        return str(widget.cget('state')) not in ('disabled', 'readonly')
    except tk.TclError:
        return True


def show_edit_menu(event):
    w = event.widget
    try:
        w.focus_set()
    except tk.TclError:
        pass
    editable = _editable(w)
    menu = tk.Menu(w, tearoff=0)
    menu.add_command(label='Cut', command=lambda: w.event_generate('<<Cut>>'),
                     state='normal' if editable else 'disabled')
    menu.add_command(label='Copy', command=lambda: w.event_generate('<<Copy>>'))
    menu.add_command(label='Paste', command=lambda: w.event_generate('<<Paste>>'),
                     state='normal' if editable else 'disabled')
    menu.add_separator()
    menu.add_command(label='Select all', command=lambda: select_all(w))
    try:
        menu.tk_popup(event.x_root, event.y_root)
    finally:
        menu.grab_release()
    return 'break'


def install_edit_support(root):
    for cls in EDIT_CLASSES:
        root.bind_class(cls, '<Control-KeyPress>', handle_control_key, add='+')
        root.bind_class(cls, '<Button-3>', show_edit_menu, add='+')
