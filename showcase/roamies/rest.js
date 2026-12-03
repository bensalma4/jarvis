// Where JARVIS rests (Ben's build): beside the work, not on it. While Ben types to it, it sits by the cursor as
// before (agent.js: prompt). Otherwise it rests at the side of the screen where the front window leaves the most room,
// at the size that fits there (Size: Auto), and while it speaks a soft LED glow lights the screen's edges.
// "The most room" comes from the front window's bounds (the sidecar sends them every few seconds), never from the
// screen's pixels: nothing on screen is captured for this.
(() => {
  const R = window.Roamie;
  if (!R) return;
  const BODY = 1.4;             // the drawn body's reach per unit of R (10-dither.js: m.radius 1.25, plus arms and glow)
  const EDGE = 28;              // gap from the screen edge or the window
  const overlaps = (x, y, r, [ax, ay, w, h]) => x + r > ax && x - r < ax + w && y + r > ay && y - r < ay + h;

  /** Pure. S: usable screen { l, t, r, b }; F: the front window [x, y, w, h] in overlay px, or null; rDefault: the
   *  body's R at its default size; avoid: [x, y, w, h] rects to keep off (the agents' corner, cards).
   *  -> { x, y, form: 'default' | 'small', side: 'right' | 'left' | 'over' } */
  R.restSpot = (S, F, rDefault, avoid = []) => {
    const need = (r) => 2 * r * BODY + 2 * EDGE;
    let right = S.r - S.l, left = 0;
    if (F) {
      const x0 = Math.max(S.l, F[0]), x1 = Math.min(S.r, F[0] + F[2]);
      right = Math.max(0, S.r - Math.max(x1, S.l)); left = Math.max(0, Math.min(x0, S.r) - S.l);
    }
    let side, form;
    if (right >= need(rDefault)) [side, form] = ['right', 'default'];
    else if (left >= need(rDefault)) [side, form] = ['left', 'default'];
    else if (right >= need(rDefault / 2)) [side, form] = ['right', 'small'];
    else if (left >= need(rDefault / 2)) [side, form] = ['left', 'small'];
    else [side, form] = ['over', 'small'];
    const r = (form === 'small' ? rDefault / 2 : rDefault) * BODY;
    const x = side === 'left' ? S.l + EDGE + r : S.r - EDGE - r;
    if (side === 'over') return { x, y: S.b - EDGE - r - 40, form, side };     // the bottom-right corner, small
    // Lower middle of the strip, else the nearest height that keeps it off the cards and the agents' corner.
    const H = S.b - S.t;
    for (const f of [0.62, 0.72, 0.52, 0.82, 0.42, 0.32, 0.9]) {
      const y = Math.min(S.b - EDGE - r, Math.max(S.t + EDGE + r, S.t + H * f));
      if (!avoid.some((a) => overlaps(x, y, r + 6, a))) return { x, y, form, side };
    }
    return { x, y: S.t + H * 0.62, form, side };
  };

  // ---------------------------------------------------------------- the edge glow while it speaks
  if (typeof document === 'undefined') return;
  const glow = document.createElement('div');
  glow.setAttribute('aria-hidden', 'true');
  Object.assign(glow.style, {
    position: 'fixed', inset: '0', pointerEvents: 'none', opacity: '0', zIndex: '0',
    // The LED teal of the body (12-sidekick.js), soft and deep at the very edge, gone a hand's width in.
    boxShadow: 'inset 0 0 110px 18px rgba(40,196,184,0.55), inset 0 0 26px 3px rgba(120,255,226,0.5)',
  });
  const mount = () => document.body?.prepend(glow);
  if (document.body) mount(); else addEventListener('DOMContentLoaded', mount);
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  let on = true, v = 0, raf = 0;
  const step = () => {
    raf = 0;
    const vo = R.voiceOut, speaking = on && !!vo?.playing?.();
    // Breathes with the voice; with reduced motion it's a steady light.
    const target = speaking ? (reduced.matches ? 0.55 : 0.32 + 0.5 * Math.min(1, vo.level?.() ?? 0)) : 0;
    v += (target - v) * (target > v ? 0.18 : 0.06);
    if (v < 0.004 && !speaking) v = 0;
    glow.style.opacity = v.toFixed(3);
    if (speaking || v > 0) raf = requestAnimationFrame(step);
  };
  // Cheap when quiet: a light check a few times a second; every frame only while it speaks or fades out.
  setInterval(() => { if (!raf && on && R.voiceOut?.playing?.()) raf = requestAnimationFrame(step); }, 120);
  R.edgeGlow = { set(x) { on = x !== false; if (!on) { v = 0; glow.style.opacity = '0'; } }, get on() { return on; } };
})();
