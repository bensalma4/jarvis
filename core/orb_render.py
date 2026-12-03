"""The JARVIS orb: a sphere of glowing dots. Pure Python, no UI.

Frames are rendered once (on a background thread) into premultiplied BGRA bytes that the Windows
layered window shows as-is, so playing the animation costs almost nothing. The same dot geometry
drives the simple canvas fallback.
"""
import math

FRAMES = 48                     # one full turn of the sphere; ripple phase also loops in 48 frames
DOTS = 170

PALETTES = {                    # name: (rgb, ripple amplitude, brightness)
    'idle':    ((79, 209, 230), 0.00, 1.00),
    'speak':   ((79, 209, 230), 0.07, 1.10),
    'alert':   ((240, 179, 90), 0.05, 1.10),
    'private': ((120, 132, 148), 0.00, 0.55),
}
SIZES = {'small': 44, 'default': 64, 'large': 96}


def sphere_points(n=DOTS):
    """Evenly spread points on a unit sphere (Fibonacci lattice)."""
    pts = []; golden = math.pi * (3 - math.sqrt(5))
    for i in range(n):
        y = 1 - 2 * (i + 0.5) / n; r = math.sqrt(1 - y * y); t = golden * i
        pts.append((math.cos(t) * r, y, math.sin(t) * r))
    return pts


POINTS = sphere_points()
TILT = math.radians(18)


def dots(frame, diameter, ripple=0.0, frames=FRAMES):
    """Projected dots for one frame: list of (x, y, radius, brightness 0..1), back to front.
    Coordinates are relative to the orb centre."""
    a = 2 * math.pi * frame / frames; ca, sa = math.cos(a), math.sin(a); ct, st = math.cos(TILT), math.sin(TILT)
    R = diameter / 2; out = []
    for x, y, z in POINTS:
        x, z = x * ca + z * sa, -x * sa + z * ca                        # spin around the vertical axis
        y, z = y * ct - z * st, y * st + z * ct                          # fixed tilt toward the viewer
        k = 1 + ripple * math.sin(6 * math.asin(max(-1, min(1, y))) - a * 2)   # waves travel along the latitude
        depth = (z + 1) / 2                                              # 0 back .. 1 front
        out.append((x * R * k, -y * R * k, max(0.6, diameter / 64 * (0.8 + 1.0 * depth)), 0.18 + 0.82 * depth ** 1.6))
    out.sort(key=lambda d: d[3])
    return out


def _sprite(radius):
    """Soft dot: bright core and a gaussian glow. Returns (half_size, [alpha rows])."""
    h = int(math.ceil(radius * 2.6)); rows = []
    for j in range(-h, h + 1):
        row = []
        for i in range(-h, h + 1):
            d = math.hypot(i, j)
            core = 1.0 if d <= radius * 0.55 else max(0.0, 1 - (d - radius * 0.55) / (radius * 0.6))
            glow = 0.45 * math.exp(-(d / (radius * 1.25)) ** 2)
            row.append(min(1.0, core + glow))
        rows.append(row)
    return h, rows


def canvas_size(diameter):
    return int(diameter * 1.5) // 2 * 2


def render(frame, diameter, palette='idle', frames=FRAMES):
    """One frame as premultiplied BGRA bytes (top-down), square of canvas_size(diameter)."""
    rgb, ripple, gain = PALETTES[palette]
    S = canvas_size(diameter); c = S / 2; acc = [0.0] * (S * S); sprites = {}
    # faint halo behind the sphere
    halo_r = diameter * 0.62
    for j in range(S):
        for i in range(S):
            d = math.hypot(i + 0.5 - c, j + 0.5 - c) / halo_r
            if d < 1.15: acc[j * S + i] = 0.10 * gain * max(0.0, 1 - d / 1.15) ** 2
    for x, y, r, b in dots(frame, diameter, ripple, frames):
        key = round(r * 2) / 2
        if key not in sprites: sprites[key] = _sprite(key)
        h, rows = sprites[key]; cx, cy = int(round(c + x)), int(round(c + y)); b *= gain
        for dj, row in enumerate(rows):
            yy = cy + dj - h
            if not 0 <= yy < S: continue
            base = yy * S
            for di, v in enumerate(row):
                xx = cx + di - h
                if 0 <= xx < S and v > 0.01: acc[base + xx] += v * b
    out = bytearray(S * S * 4); R, G, B = rgb
    for p, v in enumerate(acc):
        if v <= 0.004: continue
        a = min(1.0, v); hot = max(0.0, min(1.0, v - 1.0)) * 0.6          # very bright cores drift to white
        q = p * 4
        out[q] = int(min(255, (B + (255 - B) * hot) * a)); out[q + 1] = int(min(255, (G + (255 - G) * hot) * a))
        out[q + 2] = int(min(255, (R + (255 - R) * hot) * a)); out[q + 3] = int(a * 255)
    return bytes(out)


RENDER_VERSION = 1             # bump when the look changes, so cached frames are redrawn


class FrameCache:
    """Frames per palette, filled lazily (call fill() on a background thread).
    cache_dir: rendered frames are kept there, so later starts cost nothing."""
    def __init__(self, diameter, cache_dir=None):
        self.diameter = diameter; self.size = canvas_size(diameter); self.frames = {}; self.cache_dir = cache_dir

    def _file(self, name):
        from pathlib import Path
        return Path(self.cache_dir) / f'orb_v{RENDER_VERSION}_{self.diameter}_{name}.bin' if self.cache_dir else None

    def fill(self, palettes=('idle', 'speak', 'alert', 'private')):
        n = self.size * self.size * 4
        for name in palettes:
            if name in self.frames: continue
            f = self._file(name)
            try:
                if f and f.exists() and f.stat().st_size == n * FRAMES:
                    data = f.read_bytes(); self.frames[name] = [data[i * n:(i + 1) * n] for i in range(FRAMES)]; continue
            except OSError: pass
            frames = [render(i, self.diameter, name) for i in range(FRAMES)]
            self.frames[name] = frames
            if f:
                try: f.parent.mkdir(parents=True, exist_ok=True); f.write_bytes(b''.join(frames))
                except OSError: pass

    def get(self, palette, i):
        f = self.frames.get(palette) or self.frames.get('idle')
        return f[i % FRAMES] if f else None


def to_png(frame_bytes, size, bg=(11, 17, 25)):
    """Composite a premultiplied BGRA frame over a background colour -> PNG (previews and tests)."""
    import screen
    out = bytearray(frame_bytes); R, G, B = bg
    for p in range(0, len(out), 4):
        k = 255 - out[p + 3]
        out[p] = min(255, out[p] + B * k // 255); out[p + 1] = min(255, out[p + 1] + G * k // 255)
        out[p + 2] = min(255, out[p + 2] + R * k // 255); out[p + 3] = 255
    return screen.png_bytes(size, size, bytes(out))
