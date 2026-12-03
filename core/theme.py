"""Shared look for every JARVIS window: palette, DPI handling and ttk styles."""
import ctypes, sys
import tkinter as tk
from tkinter import ttk
from pathlib import Path

BG = '#0b1119'        # window background
CARD = '#131c28'      # cards / panels
FIELD = '#0f1722'     # inputs, lists
BORDER = '#22303f'
TEXT = '#e3edf5'
MUTED = '#8ea3b5'
ACCENT = '#4fd1e6'
ACCENT_DARK = '#1c4f5c'
OK = '#5fd38d'
WARN = '#f0b35a'
DANGER = '#ef6f6c'
FONT = 'Segoe UI'
ICON = Path(__file__).resolve().parent / 'jarvis_active.ico'


def enable_dpi_awareness():
    """Sharp text on scaled Windows displays. Call before tk.Tk()."""
    if sys.platform != 'win32':
        return
    try:
        ctypes.OleDLL('shcore').SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        try: ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError): pass


def scale(widget):
    """Pixels per 96-DPI pixel (1.0 at 100% Windows scaling, 1.5 at 150%)."""
    try:
        return max(1.0, widget.winfo_fpixels('1i') / 96.0)
    except tk.TclError:
        return 1.0


def px(widget, value):
    return int(round(value * scale(widget)))


def fit_window(w, width, height):
    """Size a window for the display scale and keep it fully on screen."""
    s = scale(w)
    width = min(int(width * s), max(320, w.winfo_screenwidth() - 80))
    height = min(int(height * s), max(240, w.winfo_screenheight() - 120))
    x = max(0, (w.winfo_screenwidth() - width) // 2)
    y = max(0, (w.winfo_screenheight() - height) // 3)
    w.geometry(f'{width}x{height}+{x}+{y}')
    w.minsize(min(int(360 * s), width), min(int(300 * s), height))


def apply_theme(root):
    style = ttk.Style(root)
    style.theme_use('clam')
    f = (FONT, 10)
    style.configure('.', background=BG, foreground=TEXT, fieldbackground=FIELD, bordercolor=BORDER,
                    lightcolor=BORDER, darkcolor=BORDER, troughcolor=FIELD, focuscolor=ACCENT,
                    selectbackground=ACCENT_DARK, selectforeground=TEXT, insertcolor=TEXT, font=f)
    style.configure('TFrame', background=BG)
    style.configure('Card.TFrame', background=CARD)
    style.configure('TLabel', background=BG, foreground=TEXT)
    style.configure('Card.TLabel', background=CARD, foreground=TEXT)
    style.configure('Title.TLabel', font=(FONT, 18, 'bold'), foreground=ACCENT)
    style.configure('Heading.TLabel', font=(FONT, 15, 'bold'), foreground=TEXT)
    style.configure('Section.TLabel', font=(FONT, 9, 'bold'), foreground=ACCENT)
    style.configure('CardSection.TLabel', background=CARD, font=(FONT, 9, 'bold'), foreground=ACCENT)
    style.configure('Muted.TLabel', foreground=MUTED)
    style.configure('CardMuted.TLabel', background=CARD, foreground=MUTED)
    style.configure('Insight.TLabel', background=CARD, foreground=TEXT, font=(FONT, 12))
    for name, color in (('Ok', OK), ('Warn', WARN), ('Danger', DANGER), ('Accent', ACCENT)):
        style.configure(name + '.TLabel', foreground=color, font=(FONT, 9, 'bold'))

    style.configure('TButton', background='#1d2a3a', foreground=TEXT, bordercolor=BORDER,
                    lightcolor='#1d2a3a', darkcolor='#1d2a3a', padding=(12, 7), relief='flat')
    style.map('TButton', background=[('disabled', CARD), ('pressed', '#2a3d52'), ('active', '#26384c')],
              foreground=[('disabled', MUTED)])
    style.configure('Accent.TButton', background=ACCENT, foreground='#062027', lightcolor=ACCENT,
                    darkcolor=ACCENT, bordercolor=ACCENT, font=(FONT, 10, 'bold'))
    style.map('Accent.TButton', background=[('pressed', '#38b3c7'), ('active', '#6fdcee')])
    style.configure('Ghost.TButton', background=BG, lightcolor=BG, darkcolor=BG, bordercolor=BG, foreground=MUTED)
    style.map('Ghost.TButton', background=[('active', CARD)], foreground=[('active', TEXT)])
    style.configure('Danger.TButton', foreground=DANGER)

    style.configure('TEntry', fieldbackground=FIELD, foreground=TEXT, insertcolor=TEXT, padding=6)
    style.map('TEntry', bordercolor=[('focus', ACCENT)], lightcolor=[('focus', ACCENT)])
    for cls in ('TCheckbutton', 'TRadiobutton'):
        style.configure(cls, background=BG, foreground=TEXT, indicatorbackground=FIELD,
                        indicatorforeground=ACCENT, padding=3)
        style.map(cls, background=[('active', BG)], indicatorbackground=[('selected', FIELD)])
    style.configure('Card.TCheckbutton', background=CARD)
    style.map('Card.TCheckbutton', background=[('active', CARD)])
    style.configure('TCombobox', fieldbackground=FIELD, background='#1d2a3a', foreground=TEXT, arrowcolor=MUTED,
                    selectbackground=FIELD, selectforeground=TEXT, padding=4)
    style.map('TCombobox', fieldbackground=[('readonly', FIELD), ('disabled', CARD)], foreground=[('readonly', TEXT)],
              selectbackground=[('readonly', FIELD)], selectforeground=[('readonly', TEXT)], background=[('active', '#26384c')])
    root.option_add('*TCombobox*Listbox.background', FIELD); root.option_add('*TCombobox*Listbox.foreground', TEXT)
    root.option_add('*TCombobox*Listbox.selectBackground', ACCENT_DARK); root.option_add('*TCombobox*Listbox.font', (FONT, 10))
    style.configure('TNotebook', background=BG, borderwidth=0, tabmargins=(0, 4, 0, 0))
    style.configure('TNotebook.Tab', background=CARD, foreground=MUTED, padding=(14, 6), borderwidth=0)
    style.map('TNotebook.Tab', background=[('selected', '#1d2a3a')], foreground=[('selected', ACCENT)])
    style.configure('TSeparator', background=BORDER)
    style.configure('Treeview', background=FIELD, fieldbackground=FIELD, foreground=TEXT,
                    rowheight=px(root, 26), borderwidth=0, font=f)
    style.configure('Treeview.Heading', background=CARD, foreground=ACCENT, relief='flat',
                    font=(FONT, 9, 'bold'), padding=(6, 4))
    style.map('Treeview', background=[('selected', ACCENT_DARK)], foreground=[('selected', TEXT)])
    style.map('Treeview.Heading', background=[('active', CARD)])
    for orient in ('Vertical', 'Horizontal'):
        style.configure(orient + '.TScrollbar', background='#26384c', troughcolor=FIELD, arrowcolor=MUTED,
                        bordercolor=FIELD, lightcolor='#26384c', darkcolor='#26384c', gripcount=0, arrowsize=12)
        style.map(orient + '.TScrollbar', background=[('active', '#2f4760'), ('disabled', FIELD)])

    # Classic Tk widgets (Text, Listbox, Menu, Toplevel) pick these up as defaults.
    root.option_add('*Text.background', FIELD); root.option_add('*Text.foreground', TEXT)
    root.option_add('*Text.insertBackground', TEXT); root.option_add('*Text.relief', 'flat')
    root.option_add('*Text.selectBackground', ACCENT_DARK); root.option_add('*Text.font', (FONT, 11))
    root.option_add('*Listbox.background', FIELD); root.option_add('*Listbox.foreground', TEXT)
    root.option_add('*Listbox.selectBackground', ACCENT_DARK); root.option_add('*Listbox.relief', 'flat')
    root.option_add('*Listbox.font', (FONT, 11)); root.option_add('*Listbox.highlightThickness', 0)
    root.option_add('*Menu.background', CARD); root.option_add('*Menu.foreground', TEXT)
    root.option_add('*Menu.activeBackground', ACCENT_DARK); root.option_add('*Menu.activeForeground', TEXT)
    root.option_add('*Toplevel.background', BG)
    root.configure(bg=BG)
    try:
        root.iconbitmap(default=str(ICON))   # every window gets the JARVIS icon (Windows)
    except tk.TclError:
        pass


def window(parent, title, width, height, key=None, owner=None):
    """Themed Toplevel. With key+owner, a second call raises the existing window instead."""
    if key and owner is not None:
        existing = getattr(owner, '_windows', {}).get(key)
        if existing is not None and existing.winfo_exists():
            existing.deiconify(); existing.lift(); existing.focus_force()
            return None
    w = tk.Toplevel(parent); w.title(title); w.configure(bg=BG); fit_window(w, width, height)
    if key and owner is not None:
        if not hasattr(owner, '_windows'): owner._windows = {}
        owner._windows[key] = w
    return w


def text_box(parent, height=None):
    """Read-only friendly Text with a scrollbar. Returns (frame, text)."""
    frame = ttk.Frame(parent)
    t = tk.Text(frame, wrap='word', padx=10, pady=8, highlightthickness=0, borderwidth=0)
    if height: t.configure(height=height)
    bar = ttk.Scrollbar(frame, orient='vertical', command=t.yview)
    t.configure(yscrollcommand=bar.set)
    bar.pack(side='right', fill='y'); t.pack(side='left', fill='both', expand=True)
    return frame, t
