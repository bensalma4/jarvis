"""JARVIS on the screen: an orb that lives on the desktop, moves to where it is needed and speaks
in a bubble next to the window a note is about.

- Windows: a per-pixel-alpha layered window (real glow, click-through outside the dots), shown
  without taking focus from the app Ben works in.
- Elsewhere / if layering fails: a plain canvas with the same dots (used by the tests).
Modes: 'always' (sits at its home spot), 'needed' (appears only to say something), 'off'.
"""
import sys, threading, time, logging
import tkinter as tk
import theme, orb_render
from theme import ACCENT, CARD, TEXT, MUTED, WARN, FONT

log = logging.getLogger('jarvis')
WIN = sys.platform == 'win32'
MODES = ('always', 'needed', 'off')
FPS = {'idle': 12, 'speak': 24, 'alert': 20, 'private': 4, 'thinking': 30}
MONO = ('Consolas', 'Cascadia Mono', 'Courier New')
GAP = 10


# ---------- placement (pure, tested) ----------
def place(target, work, orb, bubble, home=None):
    """Where the orb and its bubble go.
    target: (l, t, r, b) of the window the note is about, or None. work: the monitor work area.
    orb: orb canvas size. bubble: (w, h). home: (x, y) orb spot when there is no target.
    Returns ((orb_x, orb_y), (bubble_x, bubble_y))."""
    L, T, R, B = work; bw, bh = bubble
    def clamp(x, y, w, h): return max(L, min(R - w, x)), max(T, min(B - h, y))
    side = None
    if target:
        l, t, r, b = target
        y = t + 28                                                          # beside the title bar area
        if r + orb + GAP + bw <= R:      ox, side = r - orb // 3, 'right'     # right edge, hugging the window
        elif l - orb - GAP - bw >= L:    ox, side = l - orb + orb // 3, 'left'  # left edge
        else:                            ox, side = r - orb - 24, 'left'     # inside, top-right corner (maximized)
        ox, oy = clamp(ox, y, orb, orb)
    else:
        ox, oy = clamp(*(home or (R - orb - 24, B - orb - 24)), orb, orb)
    # bubble away from the window it is about; otherwise on the side with room
    if side != 'left' and ox + orb + GAP + bw <= R: bx = ox + orb + GAP
    else:                                          bx = ox - GAP - bw
    bx, by = clamp(bx, oy + orb // 2 - 28, bw, bh)
    return (ox, oy), (bx, by)


def ease(t): return 1 - (1 - t) ** 3


# ---------- Win32 ----------
if WIN:
    import ctypes
    from ctypes import wintypes as W
    user = ctypes.WinDLL('user32', use_last_error=True); gdi = ctypes.WinDLL('gdi32', use_last_error=True)
    try: dwm = ctypes.WinDLL('dwmapi')
    except OSError: dwm = None

    class POINT(ctypes.Structure): _fields_ = [('x', W.LONG), ('y', W.LONG)]
    class SIZE(ctypes.Structure): _fields_ = [('cx', W.LONG), ('cy', W.LONG)]
    class BLEND(ctypes.Structure): _fields_ = [('op', ctypes.c_ubyte), ('flags', ctypes.c_ubyte), ('alpha', ctypes.c_ubyte), ('fmt', ctypes.c_ubyte)]
    class MONITORINFO(ctypes.Structure): _fields_ = [('cbSize', W.DWORD), ('rcMonitor', W.RECT), ('rcWork', W.RECT), ('dwFlags', W.DWORD)]
    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [('biSize', W.DWORD), ('biWidth', W.LONG), ('biHeight', W.LONG), ('biPlanes', W.WORD), ('biBitCount', W.WORD),
                    ('biCompression', W.DWORD), ('biSizeImage', W.DWORD), ('biXPelsPerMeter', W.LONG), ('biYPelsPerMeter', W.LONG),
                    ('biClrUsed', W.DWORD), ('biClrImportant', W.DWORD)]

    _get_long = getattr(user, 'GetWindowLongPtrW', None) or user.GetWindowLongW         # *Ptr* exists only in 64-bit Windows
    _set_long = getattr(user, 'SetWindowLongPtrW', None) or user.SetWindowLongW
    _get_long.restype = ctypes.c_ssize_t; _get_long.argtypes = [W.HWND, ctypes.c_int]
    _set_long.restype = ctypes.c_ssize_t; _set_long.argtypes = [W.HWND, ctypes.c_int, ctypes.c_ssize_t]
    user.GetDC.restype = W.HDC; user.GetDC.argtypes = [W.HWND]
    user.ReleaseDC.argtypes = [W.HWND, W.HDC]
    user.UpdateLayeredWindow.argtypes = [W.HWND, W.HDC, ctypes.POINTER(POINT), ctypes.POINTER(SIZE), W.HDC, ctypes.POINTER(POINT),
                                         W.COLORREF, ctypes.POINTER(BLEND), W.DWORD]
    user.MonitorFromWindow.restype = W.HMONITOR; user.MonitorFromWindow.argtypes = [W.HWND, W.DWORD]
    user.MonitorFromPoint.restype = W.HMONITOR; user.MonitorFromPoint.argtypes = [POINT, W.DWORD]
    user.GetMonitorInfoW.argtypes = [W.HMONITOR, ctypes.POINTER(MONITORINFO)]
    user.GetWindowRect.argtypes = [W.HWND, ctypes.POINTER(W.RECT)]
    user.IsWindow.argtypes = [W.HWND]; user.IsIconic.argtypes = [W.HWND]; user.IsWindowVisible.argtypes = [W.HWND]
    user.ShowWindow.argtypes = [W.HWND, ctypes.c_int]
    gdi.CreateCompatibleDC.restype = W.HDC; gdi.CreateCompatibleDC.argtypes = [W.HDC]
    gdi.CreateDIBSection.restype = W.HBITMAP
    gdi.CreateDIBSection.argtypes = [W.HDC, ctypes.POINTER(BITMAPINFOHEADER), W.UINT, ctypes.POINTER(ctypes.c_void_p), W.HANDLE, W.DWORD]
    gdi.SelectObject.restype = W.HGDIOBJ; gdi.SelectObject.argtypes = [W.HDC, W.HGDIOBJ]
    gdi.DeleteObject.argtypes = [W.HGDIOBJ]; gdi.DeleteDC.argtypes = [W.HDC]
    GWL_EXSTYLE = -20; WS_EX_LAYERED = 0x80000; WS_EX_TOOLWINDOW = 0x80; WS_EX_NOACTIVATE = 0x08000000; WS_EX_TOPMOST = 0x8

    def frame_hwnd(widget):
        widget.update_idletasks()
        return int(widget.wm_frame(), 16)

    def no_activate(widget, layered=False):
        """Keep a pop-up from stealing focus (and from the taskbar / Alt-Tab)."""
        h = frame_hwnd(widget)
        ex = _get_long(h, GWL_EXSTYLE) | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | (WS_EX_LAYERED if layered else 0)
        _set_long(h, GWL_EXSTYLE, ex); return h

    def window_rect(hwnd):
        """Visible bounds of a window (without the invisible resize border), or None."""
        if not hwnd or not user.IsWindow(hwnd) or user.IsIconic(hwnd) or not user.IsWindowVisible(hwnd): return None
        r = W.RECT()
        if not (dwm and dwm.DwmGetWindowAttribute(W.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r)) == 0):
            if not user.GetWindowRect(hwnd, ctypes.byref(r)): return None
        return (r.left, r.top, r.right, r.bottom)

    def _monitor(h):
        mi = MONITORINFO(); mi.cbSize = ctypes.sizeof(mi)
        if not user.GetMonitorInfoW(h, ctypes.byref(mi)): return None
        m, w = mi.rcMonitor, mi.rcWork
        return (m.left, m.top, m.right, m.bottom), (w.left, w.top, w.right, w.bottom)

    def monitor_of(hwnd=None, point=None):
        x, y = point or (0, 0)
        h = user.MonitorFromWindow(hwnd, 2) if hwnd else user.MonitorFromPoint(POINT(int(x), int(y)), 2)
        return _monitor(h)

    def is_fullscreen(hwnd):
        r = window_rect(hwnd); m = monitor_of(hwnd) if r else None
        return bool(r and m and r[0] <= m[0][0] and r[1] <= m[0][1] and r[2] >= m[0][2] and r[3] >= m[0][3])

    class LayeredSurface:
        """Shows premultiplied BGRA frames on a layered window."""
        def __init__(self, hwnd, size):
            self.hwnd = hwnd; self.size = size
            bmi = BITMAPINFOHEADER(); bmi.biSize = ctypes.sizeof(bmi); bmi.biWidth = size; bmi.biHeight = -size
            bmi.biPlanes = 1; bmi.biBitCount = 32
            self.screen = user.GetDC(None); self.mem = gdi.CreateCompatibleDC(self.screen); self.bits = ctypes.c_void_p()
            self.bmp = gdi.CreateDIBSection(self.screen, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
            if not self.bmp or not self.bits: raise OSError('CreateDIBSection failed')
            self.old = gdi.SelectObject(self.mem, self.bmp)
            self.sz = SIZE(size, size); self.src = POINT(0, 0); self.blend = BLEND(0, 0, 255, 1)

        def show(self, frame):
            ctypes.memmove(self.bits, frame, len(frame))
            if not user.UpdateLayeredWindow(self.hwnd, self.screen, None, ctypes.byref(self.sz), self.mem, ctypes.byref(self.src),
                                            0, ctypes.byref(self.blend), 2):
                raise OSError(f'UpdateLayeredWindow failed ({ctypes.get_last_error()})')

        def close(self):
            try:
                gdi.SelectObject(self.mem, self.old); gdi.DeleteObject(self.bmp); gdi.DeleteDC(self.mem); user.ReleaseDC(None, self.screen)
            except Exception: pass
else:
    def no_activate(widget, layered=False): return None
    def window_rect(hwnd): return None
    def monitor_of(hwnd=None, point=None): return None
    def is_fullscreen(hwnd): return False
    LayeredSurface = None


def mono_font():
    try:
        import tkinter.font as tkf
        have = set(tkf.families())
        return next((f for f in MONO if f in have), FONT)
    except Exception: return FONT


# ---------- the bubble ----------
class Bubble(tk.Toplevel):
    """A note from JARVIS: glowing border, mono header, text and buttons. Never takes focus."""
    def __init__(self, root, section, title, msg, buttons, kind='info', width=340, on_close=None, timeout=30):
        border = WARN if kind == 'alert' else ACCENT
        super().__init__(root, bg=border); self.withdraw(); self.overrideredirect(True); self.attributes('-topmost', True)
        s = theme.scale(root); self.on_close = on_close
        try: no_activate(self)
        except Exception: log.exception('Bubble no-activate failed')
        body = tk.Frame(self, bg=CARD, padx=int(14 * s), pady=int(10 * s)); body.pack(fill='both', expand=True, padx=1, pady=1)
        top = tk.Frame(body, bg=CARD); top.pack(fill='x')
        mono = mono_font()
        tk.Label(top, text='● J A R V I S  ·  ' + section.upper(), bg=CARD, fg=border, font=(mono, 8, 'bold')).pack(side='left')
        x = tk.Label(top, text='✕', bg=CARD, fg=MUTED, font=(FONT, 10), cursor='hand2'); x.pack(side='right')
        x.bind('<Button-1>', lambda e: self.close())
        if title: tk.Label(body, text=title, bg=CARD, fg=TEXT, font=(FONT, 11, 'bold'), wraplength=int((width - 30) * s), justify='left').pack(anchor='w', pady=(6, 2))
        if msg: tk.Label(body, text=msg, bg=CARD, fg='#b9c7d6', font=(FONT, 10), wraplength=int((width - 30) * s), justify='left').pack(anchor='w')
        self.actions = {text: cmd for text, cmd, _ in buttons or []}
        if buttons:
            bar = tk.Frame(body, bg=CARD); bar.pack(fill='x', pady=(10, 0))
            for text, cmd, primary in buttons:
                b = tk.Label(bar, text=f'  {text}  ', bg=border if primary else '#1d2a3a', fg='#062027' if primary else TEXT,
                             font=(FONT, 9, 'bold' if primary else 'normal'), cursor='hand2', pady=int(4 * s))
                b.pack(side='left', padx=(0, 6)); b.bind('<Button-1>', lambda e, c=cmd: self._run(c))
        self.bind('<Escape>', lambda e: self.close())
        self.bind('<Destroy>', self._destroyed)            # also when the app destroys it directly
        self.after(int(timeout * 1000), self.close)
        self.update_idletasks()

    def press(self, text):
        """Same as clicking the button with this text."""
        self._run(self.actions[text])

    def _run(self, cmd):
        try: cmd()
        finally:
            if self.winfo_exists(): self.close()

    def size(self): self.update_idletasks(); return self.winfo_reqwidth(), self.winfo_reqheight()

    def show_at(self, x, y):
        self.geometry(f'+{int(x)}+{int(y)}'); self.attributes('-alpha', 0.0); self.deiconify()
        def fade(a=0.0):
            if not self.winfo_exists(): return
            a = min(0.97, a + 0.16); self.attributes('-alpha', a)
            if a < 0.97: self.after(16, lambda: fade(a))
        fade()

    def close(self):
        if self.winfo_exists(): self.destroy()

    def _destroyed(self, e):
        if e.widget is self and self.on_close:
            cb, self.on_close = self.on_close, None; cb()


# ---------- the orb ----------
class Orb:
    """on_click(): open the chat. menu: [(label, command)] for right-click. state(): current mood
    ('idle' | 'thinking' | 'private'), polled each frame. home: saved (x, y) or None."""
    def __init__(self, root, size='default', mode='needed', home=None, on_click=None, on_home=None, menu=None, state=None, cache_dir=None):
        self.root = root; self.mode = mode if mode in MODES else 'needed'; self.home = home
        self.on_click = on_click or (lambda: None); self.on_home = on_home or (lambda xy: None)
        self.menu_items = menu or []; self.state_fn = state or (lambda: 'idle')
        self.diameter = int(orb_render.SIZES.get(size, 64) * theme.scale(root)); self.cache = orb_render.FrameCache(self.diameter, cache_dir)
        self.S = self.cache.size; self.frame = 0; self.visible = False; self.bubble = None; self.kind = None
        self.surface = None; self.canvas = None; self.pos = None; self.glide_job = None; self.anim_job = None
        self.drag = None; self.hide_job = None; self.hidden_until = 0.0
        self.win = tk.Toplevel(root); self.win.withdraw(); self.win.overrideredirect(True); self.win.attributes('-topmost', True)
        self.win.title('JARVIS orb')
        self._setup_surface()
        for ev, fn in (('<ButtonPress-1>', self._press), ('<B1-Motion>', self._motion), ('<ButtonRelease-1>', self._release), ('<Button-3>', self._menu)):
            self.win.bind(ev, fn)
        self.win.configure(cursor='hand2')
        threading.Thread(target=self.cache.fill, daemon=True, name='jarvis-orb-frames').start()

    def _setup_surface(self):
        self.win.geometry(f'{self.S}x{self.S}+-{self.S * 3}+0')
        if WIN:
            try:
                h = no_activate(self.win, layered=True); self.surface = LayeredSurface(h, self.S); return
            except Exception:
                log.exception('Layered orb unavailable; using the simple orb')
        key = '#010203'
        self.canvas = tk.Canvas(self.win, width=self.S, height=self.S, bg=key if WIN else theme.BG, highlightthickness=0, bd=0)
        self.canvas.pack()
        if WIN:
            try: self.win.attributes('-transparentcolor', key); no_activate(self.win)
            except Exception: log.exception('Transparent orb unavailable')

    # ----- placement helpers -----
    def _work(self, hwnd=None):
        m = monitor_of(hwnd) if hwnd else monitor_of(point=self.pos or (0, 0))
        if m: return m[1]
        return (0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight() - 48)

    def home_xy(self):
        L, T, R, B = self._work()
        if self.home: return self.home
        return (R - self.S - 24, B - self.S - 24)

    # ----- public -----
    def set_mode(self, mode):
        self.mode = mode if mode in MODES else 'needed'
        if self.mode == 'always': self.show(self.home_xy())
        elif not self.bubble: self.hide()

    def show(self, xy=None):
        if self.mode == 'off': return
        xy = xy or self.pos or self.home_xy()
        self.pos = xy; self.win.geometry(f'+{int(xy[0])}+{int(xy[1])}')
        if not self.visible:
            self.visible = True; self.win.deiconify(); self._animate()

    def hide(self):
        self.visible = False
        if self.anim_job: self.root.after_cancel(self.anim_job); self.anim_job = None
        self.win.withdraw()

    def snooze(self, seconds=3600):
        """Hide for a while (right-click > Hide for 1 hour). Notes still arrive."""
        self.hidden_until = time.monotonic() + seconds; self.hide()

    def glide(self, xy, then=None, ms=380):
        if self.glide_job: self.root.after_cancel(self.glide_job); self.glide_job = None
        start = self.pos or xy; t0 = time.monotonic()
        if not self.visible: self.show(xy); then and then(); return
        def step():
            k = min(1.0, (time.monotonic() - t0) * 1000 / ms); e = ease(k)
            p = (start[0] + (xy[0] - start[0]) * e, start[1] + (xy[1] - start[1]) * e)
            self.pos = p; self.win.geometry(f'+{int(p[0])}+{int(p[1])}')
            if k < 1: self.glide_job = self.root.after(16, step)
            else:
                self.glide_job = None
                if then: then()
        step()

    def say(self, section, title, msg, buttons, target=None, kind='info', timeout=30):
        """Show a note. target: HWND of the window it is about (None = home spot). Returns the bubble."""
        self.close_bubble(silent=True)
        if self.hide_job: self.root.after_cancel(self.hide_job); self.hide_job = None
        b = Bubble(self.root, section, title, msg, buttons, kind=kind, on_close=self._bubble_closed, timeout=timeout)
        self.bubble = b; self.kind = kind
        rect = window_rect(target) if target else None
        if rect and WIN and is_fullscreen(target): rect = None                  # never over a full-screen app
        work = self._work(target if rect else None)
        orb_xy, bub_xy = place(rect, work, self.S, b.size(), None if rect else self.home_xy())
        snoozed = time.monotonic() < self.hidden_until
        if self.mode == 'off' or snoozed:
            b.show_at(*place(None, work, 0, b.size(), (work[2] - 24, work[3] - 24))[1])      # plain note, bottom-right
        else:
            self.glide(orb_xy, then=lambda: b.winfo_exists() and b.show_at(*bub_xy))
        return b

    def close_bubble(self, silent=False):
        b, self.bubble = self.bubble, None
        if b is not None and b.winfo_exists():
            if silent: b.on_close = None
            b.close()

    def _bubble_closed(self):
        self.bubble = None; self.kind = None
        def back():
            self.hide_job = None
            if self.bubble: return
            if self.mode == 'always' and time.monotonic() >= self.hidden_until: self.glide(self.home_xy())
            else: self.hide()
        self.hide_job = self.root.after(1200, back)

    def destroy(self):
        for j in (self.anim_job, self.glide_job, self.hide_job):
            if j:
                try: self.root.after_cancel(j)
                except Exception: pass
        self.close_bubble(silent=True)
        if self.surface: self.surface.close()
        try: self.win.destroy()
        except Exception: pass

    # ----- animation -----
    def palette(self):
        if self.bubble: return 'alert' if self.kind == 'alert' else 'speak'
        mood = self.state_fn()
        return 'private' if mood == 'private' else 'idle'

    def _animate(self):
        if not self.visible: return
        pal = self.palette(); mood = self.state_fn()
        fps = FPS['thinking'] if mood == 'thinking' and not self.bubble else FPS[pal]
        self.frame = (self.frame + (2 if mood == 'thinking' else 1)) % orb_render.FRAMES
        try:
            if self.surface:
                f = self.cache.get(pal, self.frame)
                if f: self.surface.show(f)
            else:
                self._draw_canvas(pal)
        except Exception:
            log.exception('Orb frame failed; switching to the simple orb')
            if self.surface: self.surface.close(); self.surface = None
            self.win.destroy(); self.win = tk.Toplevel(self.root); self.win.overrideredirect(True); self.win.attributes('-topmost', True)
            self._setup_surface_fallback()
        self.anim_job = self.root.after(int(1000 / fps), self._animate)

    def _setup_surface_fallback(self):
        self.canvas = tk.Canvas(self.win, width=self.S, height=self.S, bg=theme.BG, highlightthickness=0, bd=0); self.canvas.pack()
        if self.pos: self.win.geometry(f'{self.S}x{self.S}+{int(self.pos[0])}+{int(self.pos[1])}')
        for ev, fn in (('<ButtonPress-1>', self._press), ('<B1-Motion>', self._motion), ('<ButtonRelease-1>', self._release), ('<Button-3>', self._menu)):
            self.win.bind(ev, fn)

    def _draw_canvas(self, pal):
        rgb, ripple, gain = orb_render.PALETTES[pal]; c = self.S / 2; cv = self.canvas
        cv.delete('d')
        for x, y, r, b in orb_render.dots(self.frame, self.diameter, ripple):
            k = min(1.0, b * gain); col = '#%02x%02x%02x' % tuple(int(v * k) for v in rgb)
            cv.create_oval(c + x - r, c + y - r, c + x + r, c + y + r, fill=col, outline='', tags='d')

    # ----- mouse -----
    def _press(self, e): self.drag = (e.x_root, e.y_root, self.pos or (0, 0), False)

    def _motion(self, e):
        if not self.drag: return
        x0, y0, p, moved = self.drag
        dx, dy = e.x_root - x0, e.y_root - y0
        if moved or abs(dx) + abs(dy) > 4:
            self.drag = (x0, y0, p, True); self.pos = (p[0] + dx, p[1] + dy); self.win.geometry(f'+{int(self.pos[0])}+{int(self.pos[1])}')

    def _release(self, e):
        d, self.drag = self.drag, None
        if d and d[3]:
            self.home = (int(self.pos[0]), int(self.pos[1])); self.on_home(self.home)
        else:
            if self.bubble: self.close_bubble()
            else: self.on_click()

    def _menu(self, e):
        m = tk.Menu(self.root, tearoff=0, bg=CARD, fg=TEXT, activebackground='#26384c', activeforeground=TEXT, bd=0)
        for label, cmd in self.menu_items:
            if label == '-': m.add_separator()
            else: m.add_command(label=label, command=cmd)
        try: m.tk_popup(e.x_root, e.y_root)
        finally: m.grab_release()
