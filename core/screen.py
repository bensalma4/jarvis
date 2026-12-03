"""Capture one window as PNG – only when Ben asks ("Look at my screen"). Standard library only."""
import ctypes, struct, sys, zlib
from array import array
from ctypes import wintypes as W

MAX_SIDE = 2000          # downscale long side to keep uploads small (Claude would downscale anyway)


def png_bytes(width, height, bgra, stride=None):
    """Encode top-down BGRA pixels as an RGB PNG."""
    stride = stride or width * 4
    raw = bytearray()
    for y in range(height):
        row = bgra[y * stride:y * stride + width * 4]
        rgb = bytearray(width * 3)
        rgb[0::3] = row[2::4]; rgb[1::3] = row[1::4]; rgb[2::3] = row[0::4]
        raw += b'\x00' + rgb
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(bytes(raw), 6)) + chunk(b'IEND', b''))


def downscale(width, height, bgra, max_side=MAX_SIDE):
    """Nearest-neighbour downscale of BGRA pixels so the long side is at most max_side."""
    scale = max(width, height) / max_side
    if scale <= 1: return width, height, bgra
    nw, nh = int(width / scale), int(height / scale)
    src = memoryview(bgra).cast('I')                       # one 32-bit word per pixel
    cols = [int(x * scale) for x in range(nw)]
    out = array('I')
    for y in range(nh):
        row = src[int(y * scale) * width:(int(y * scale) + 1) * width]
        out.extend([row[c] for c in cols])
    return nw, nh, out.tobytes()


if sys.platform == 'win32':
    user32 = ctypes.WinDLL('user32', use_last_error=True); gdi32 = ctypes.WinDLL('gdi32', use_last_error=True)

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [('biSize', W.DWORD), ('biWidth', W.LONG), ('biHeight', W.LONG), ('biPlanes', W.WORD), ('biBitCount', W.WORD),
                    ('biCompression', W.DWORD), ('biSizeImage', W.DWORD), ('biXPelsPerMeter', W.LONG), ('biYPelsPerMeter', W.LONG),
                    ('biClrUsed', W.DWORD), ('biClrImportant', W.DWORD)]

    user32.GetWindowRect.argtypes = [W.HWND, ctypes.POINTER(W.RECT)]
    user32.GetWindowDC.argtypes = [W.HWND]; user32.GetWindowDC.restype = W.HDC
    user32.ReleaseDC.argtypes = [W.HWND, W.HDC]
    user32.PrintWindow.argtypes = [W.HWND, W.HDC, W.UINT]; user32.PrintWindow.restype = W.BOOL
    user32.IsWindow.argtypes = [W.HWND]; user32.IsIconic.argtypes = [W.HWND]
    gdi32.CreateCompatibleDC.argtypes = [W.HDC]; gdi32.CreateCompatibleDC.restype = W.HDC
    gdi32.CreateCompatibleBitmap.argtypes = [W.HDC, ctypes.c_int, ctypes.c_int]; gdi32.CreateCompatibleBitmap.restype = W.HBITMAP
    gdi32.SelectObject.argtypes = [W.HDC, W.HGDIOBJ]; gdi32.SelectObject.restype = W.HGDIOBJ
    gdi32.GetDIBits.argtypes = [W.HDC, W.HBITMAP, W.UINT, W.UINT, ctypes.c_void_p, ctypes.c_void_p, W.UINT]
    gdi32.DeleteObject.argtypes = [W.HGDIOBJ]; gdi32.DeleteDC.argtypes = [W.HDC]


def capture_window(hwnd):
    """PNG of the window (even if another window covers it). Raises RuntimeError with a readable reason."""
    if sys.platform != 'win32': raise RuntimeError('Screen capture works on Windows only.')
    if not hwnd or not user32.IsWindow(hwnd): raise RuntimeError('No window to look at. Click the window you want, then try again.')
    if user32.IsIconic(hwnd): raise RuntimeError('That window is minimized. Restore it, then try again.')
    r = W.RECT(); user32.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    if w <= 0 or h <= 0: raise RuntimeError('The window has no visible size.')
    wdc = user32.GetWindowDC(hwnd); mdc = gdi32.CreateCompatibleDC(wdc); bmp = gdi32.CreateCompatibleBitmap(wdc, w, h)
    old = gdi32.SelectObject(mdc, bmp)
    try:
        if not user32.PrintWindow(hwnd, mdc, 2):          # PW_RENDERFULLCONTENT: works for GPU-drawn apps
            raise RuntimeError('Windows did not allow capturing that window.')
        bi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)   # negative = top-down
        buf = ctypes.create_string_buffer(w * h * 4)
        if not gdi32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0): raise RuntimeError('Reading the captured pixels failed.')
        pixels = buf.raw
    finally:
        gdi32.SelectObject(mdc, old); gdi32.DeleteObject(bmp); gdi32.DeleteDC(mdc); user32.ReleaseDC(hwnd, wdc)
    w, h, pixels = downscale(w, h, pixels)
    return png_bytes(w, h, pixels)
