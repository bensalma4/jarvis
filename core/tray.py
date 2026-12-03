"""Windows notification-area icon. Native Win32, no third-party dependencies."""
import ctypes as C
from ctypes import wintypes as W
import os

class Tray:
    def __init__(self, root, active, paused, commands, enabled):
        self.root=root; self.commands=commands; self.enabled=enabled; self.live=False; self.hwnd=None; self.icons=[]; self.added=False; self.private=False; self.hidden=False
        self.u=C.WinDLL('user32',use_last_error=True); self.k=C.WinDLL('kernel32',use_last_error=True); self.s=C.WinDLL('shell32',use_last_error=True)
        def sig(lib,name,restype,*args):
            fn=getattr(lib,name); fn.restype=restype; fn.argtypes=list(args); return fn
        H=W.HANDLE; U=W.UINT; L=C.c_ssize_t; WP=C.c_size_t; LP=C.c_ssize_t
        PROC=C.WINFUNCTYPE(L,W.HWND,U,WP,LP)
        class WC(C.Structure):
            _fields_=[('style',U),('lpfnWndProc',PROC),('cbClsExtra',C.c_int),('cbWndExtra',C.c_int),('hInstance',H),('hIcon',H),('hCursor',H),('hbrBackground',H),('lpszMenuName',W.LPCWSTR),('lpszClassName',W.LPCWSTR)]
        class NID(C.Structure):
            _fields_=[('cbSize',W.DWORD),('hWnd',W.HWND),('uID',U),('uFlags',U),('uCallbackMessage',U),('hIcon',H),('szTip',C.c_wchar*128),('dwState',W.DWORD),('dwStateMask',W.DWORD),('szInfo',C.c_wchar*256),('uTimeoutOrVersion',U),('szInfoTitle',C.c_wchar*64),('dwInfoFlags',W.DWORD),('guidItem',C.c_byte*16),('hBalloonIcon',H)]
        self.NID=NID; self.cbmsg=0x8001
        self.defproc=sig(self.u,'DefWindowProcW',L,W.HWND,U,WP,LP)
        self.destroy=sig(self.u,'DestroyWindow',W.BOOL,W.HWND)
        self.unregister=sig(self.u,'UnregisterClassW',W.BOOL,W.LPCWSTR,H)
        self.create_menu=sig(self.u,'CreatePopupMenu',H)
        self.append=sig(self.u,'AppendMenuW',W.BOOL,H,U,WP,W.LPCWSTR)
        self.track=sig(self.u,'TrackPopupMenu',W.BOOL,H,U,C.c_int,C.c_int,C.c_int,W.HWND,C.c_void_p)
        self.destroy_menu=sig(self.u,'DestroyMenu',W.BOOL,H)
        self.cursor=sig(self.u,'GetCursorPos',W.BOOL,C.POINTER(W.POINT))
        self.foreground=sig(self.u,'SetForegroundWindow',W.BOOL,W.HWND)
        self.post=sig(self.u,'PostMessageW',W.BOOL,W.HWND,U,WP,LP)
        self.destroy_icon=sig(self.u,'DestroyIcon',W.BOOL,H)
        self.notify=sig(self.s,'Shell_NotifyIconW',W.BOOL,W.DWORD,C.POINTER(NID))
        self.taskbar=sig(self.u,'RegisterWindowMessageW',U,W.LPCWSTR)('TaskbarCreated')
        self.instance=sig(self.k,'GetModuleHandleW',H,W.LPCWSTR)(None)
        self.name='JarvisTray_'+str(os.getpid()); self.proc=PROC(self.wndproc); self.registered=False
        try:
            for p in (active,paused):
                icon=sig(self.u,'LoadImageW',H,H,W.LPCWSTR,U,C.c_int,C.c_int,U)(None,str(p),1,0,0,0x10|0x40)
                if not icon: raise OSError('Unable to load tray icon')
                self.icons.append(icon)
            wc=WC(); wc.lpfnWndProc=self.proc; wc.hInstance=self.instance; wc.lpszClassName=self.name
            if not sig(self.u,'RegisterClassW',W.ATOM,C.POINTER(WC))(C.byref(wc)): raise C.WinError(C.get_last_error())
            self.registered=True
            self.hwnd=sig(self.u,'CreateWindowExW',W.HWND,W.DWORD,W.LPCWSTR,W.LPCWSTR,W.DWORD,C.c_int,C.c_int,C.c_int,C.c_int,W.HWND,H,H,C.c_void_p)(0,self.name,'JARVIS Tray',0,0,0,0,0,None,None,self.instance,None)
            if not self.hwnd: raise C.WinError(C.get_last_error())
            self.live=True
            if not self.set_state(enabled,force=True): raise OSError('Windows notification area is unavailable')
        except Exception:
            self.close(); raise
    def hide(self):
        """Take the icon out of the notification area (the JARVIS app's icon stands for both while linked)."""
        self.hidden=True
        if self.live and self.added:
            n=self.NID(); n.cbSize=C.sizeof(n); n.hWnd=self.hwnd; n.uID=1; self.notify(2,C.byref(n))
        self.added=False
    def show(self):
        self.hidden=False; return self.set_state(self.enabled,force=True)
    def set_state(self,enabled,force=False):
        changed=enabled!=self.enabled; self.enabled=enabled
        if self.hidden: return True           # hidden on purpose (the JARVIS app's icon stands in): nothing failed, keep the window away
        if not self.live: return False
        if not changed and not force and self.added: return True
        n=self.NID(); n.cbSize=C.sizeof(n); n.hWnd=self.hwnd; n.uID=1; n.uFlags=1|2|4; n.uCallbackMessage=self.cbmsg; n.hIcon=self.icons[0 if enabled else 1]; n.szTip='JARVIS - '+('Learning' if enabled else 'Paused')
        self.added=bool(self.notify(1 if self.added else 0,C.byref(n)))
        if not self.added:
            self.added=bool(self.notify(0,C.byref(n)))
        return self.added
    def wndproc(self,hwnd,msg,wparam,lparam):
        try:
            if msg==self.cbmsg:
                event=lparam & 0xffff
                if event==0x203: self.root.after_idle(self.commands['open'])
                elif event in (0x205,0x7b): self.menu()
                return 0
            if self.taskbar and msg==self.taskbar and self.live:
                self.added=False; self.root.after_idle(lambda:self.set_state(self.enabled,force=True)); return 0
        except Exception:
            pass
        return self.defproc(hwnd,msg,wparam,lparam)
    def menu(self):
        menu=self.create_menu()
        if not menu: return
        entries=[('Ask JARVIS','chat'),('Open JARVIS','open'),('Pause monitoring' if self.enabled else 'Enable monitoring','toggle'),('End private mode' if self.private else 'Private mode (1 hour)','private'),('Routines','routines'),('Timeline','timeline'),('PC Health','health'),('Memory','memory'),('Comments','comments'),('JARVIS orb: always / when needed','orb'),('Saved tasks','tasks'),('AI Engine','ai'),('Settings','settings'),('Exit','exit')]
        try:
            for i,(label,key) in enumerate(entries,1):
                if key=='exit': self.append(menu,0x800,0,None)
                self.append(menu,0,i,label)
            p=W.POINT(); self.cursor(C.byref(p)); self.foreground(self.hwnd)
            selected=self.track(menu,0x100|0x2,p.x,p.y,0,self.hwnd,None)
            self.post(self.hwnd,0,0,0)
            if 1<=selected<=len(entries): self.root.after_idle(self.commands[entries[selected-1][1]])
        finally: self.destroy_menu(menu)
    def close(self):
        self.live=False
        if self.hwnd:
            if self.added:
                n=self.NID(); n.cbSize=C.sizeof(n); n.hWnd=self.hwnd; n.uID=1; self.notify(2,C.byref(n))
            self.destroy(self.hwnd); self.hwnd=None
        if self.registered: self.unregister(self.name,self.instance); self.registered=False
        for i in self.icons: self.destroy_icon(i)
        self.icons=[]; self.added=False
