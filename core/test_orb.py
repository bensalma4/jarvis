"""Orb tests. Run: xvfb-run -a python test_orb.py"""
import time, unittest, tkinter as tk
import orb as O, orb_render as R

WORK = (0, 0, 1920, 1040)


class TestPlace(unittest.TestCase):
    def test_beside_window_on_the_right(self):
        (ox, oy), (bx, by) = O.place((200, 100, 1000, 700), WORK, 96, (360, 150))
        self.assertTrue(1000 - 96 < ox < 1000)                  # hugging the right edge
        self.assertEqual(oy, 128); self.assertEqual(bx, ox + 96 + O.GAP)
        self.assertLessEqual(bx + 360, 1920)

    def test_left_when_no_room_right(self):
        (ox, oy), (bx, by) = O.place((900, 100, 1850, 700), WORK, 96, (360, 150))
        self.assertLess(ox, 900); self.assertEqual(bx, ox - O.GAP - 360); self.assertGreaterEqual(bx, 0)

    def test_maximized_window_inside_corner(self):
        (ox, oy), (bx, by) = O.place((0, 0, 1920, 1040), WORK, 96, (360, 150))
        self.assertEqual(ox, 1920 - 96 - 24); self.assertEqual(oy, 28)
        self.assertEqual(bx, ox - O.GAP - 360)                    # bubble to the left, still on screen

    def test_home_and_clamping(self):
        (ox, oy), (bx, by) = O.place(None, WORK, 96, (360, 150), home=(5000, -50))
        self.assertEqual((ox, oy), (1920 - 96, 0))
        self.assertTrue(0 <= bx and bx + 360 <= 1920 and 0 <= by and by + 150 <= 1040)
        (ox, oy), _ = O.place(None, WORK, 96, (360, 150))
        self.assertEqual((ox, oy), (1920 - 96 - 24, 1040 - 96 - 24))
        (ox, oy), _ = O.place(None, (1920, 0, 3840, 1040), 96, (360, 150), home=None)   # second monitor
        self.assertGreater(ox, 1920)


class TestRender(unittest.TestCase):
    def test_frame(self):
        size = R.canvas_size(64); f = R.render(0, 64, 'idle')
        self.assertEqual(len(f), size * size * 4)
        alpha = f[3::4]
        self.assertEqual(alpha[0], 0); self.assertEqual(alpha[-1], 0)                # transparent corners
        self.assertGreater(max(alpha), 200)                                           # bright dots
        c = (size // 2) * size + size // 2
        self.assertGreater(sum(alpha[c - 3:c + 3]), 0)
        for p in range(0, len(f), 4):                                                 # premultiplied
            self.assertTrue(max(f[p:p + 3]) <= f[p + 3] + 1)
        self.assertNotEqual(R.render(0, 64, 'alert')[:], f)
        self.assertEqual(R.render(R.FRAMES, 64, 'idle'), f)                           # loops seamlessly

    def test_cache_and_png(self):
        c = R.FrameCache(44); self.assertIsNone(c.get('idle', 0))
        c.fill(('idle',)); self.assertEqual(len(c.frames['idle']), R.FRAMES)
        self.assertIs(c.get('speak', 3), c.frames['idle'][3])                         # falls back while filling
        png = R.to_png(c.get('idle', 0), c.size); self.assertTrue(png.startswith(b'\x89PNG'))
        import tempfile, time as _t
        with tempfile.TemporaryDirectory() as d:
            a = R.FrameCache(44, d); a.fill(('idle',))
            b = R.FrameCache(44, d); t = _t.monotonic(); b.fill(('idle',))
            self.assertEqual(b.frames['idle'], a.frames['idle']); self.assertLess(_t.monotonic() - t, 0.2)   # loaded, not redrawn


class TestOrbUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tk.Tk(); cls.root.withdraw()

    @classmethod
    def tearDownClass(cls): cls.root.destroy()

    def pump(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end: self.root.update(); time.sleep(0.01)

    def test_needed_mode_appears_speaks_and_leaves(self):
        clicks = []; homes = []; mood = ['idle']
        o = O.Orb(self.root, size='small', mode='needed', on_click=lambda: clicks.append(1), on_home=homes.append, state=lambda: mood[0])
        self.pump(0.2); self.assertFalse(o.visible)
        acted = []
        b = o.say('Reminder', 'Stretch', 'You asked me to remind you.', [('OK', lambda: acted.append('ok'), True)])
        self.pump(0.7)
        self.assertTrue(o.visible and b.winfo_ismapped()); self.assertEqual(o.palette(), 'speak')
        self.assertEqual(list(b.actions), ['OK'])
        b.press('OK'); self.assertEqual(acted, ['ok']); self.assertFalse(b.winfo_exists())
        self.pump(1.5); self.assertFalse(o.visible)                                   # leaves once said
        # alert colour, and the app destroying the bubble directly also counts as closed
        b = o.say('PC Health', 'Memory at 93%', 'Chrome uses 6 GB.', [], kind='alert'); self.pump(0.5)
        self.assertEqual(o.palette(), 'alert'); b.destroy(); self.pump(0.05)
        self.assertIsNone(o.bubble); self.assertEqual(o.palette(), 'idle')
        mood[0] = 'private'; self.assertEqual(o.palette(), 'private')
        o.destroy()

    def test_always_mode_home_drag_and_click(self):
        clicks = []; homes = []
        o = O.Orb(self.root, size='default', mode='always', home=(300, 200), on_click=lambda: clicks.append(1), on_home=homes.append)
        o.show(); self.pump(0.2)
        self.assertTrue(o.visible); self.assertEqual(o.pos, (300, 200))
        class E: pass
        def ev(x, y): e = E(); e.x_root, e.y_root = x, y; return e
        o._press(ev(310, 210)); o._release(ev(311, 210)); self.assertEqual(clicks, [1])  # a click opens the chat
        o._press(ev(310, 210)); o._motion(ev(400, 260)); o._release(ev(400, 260))
        self.assertEqual(homes, [(390, 250)]); self.assertEqual(o.home, (390, 250))     # a drag sets home
        b = o.say('Suggestion', None, 'Open VS Code?', [('Open app', lambda: None, True)]); self.pump(0.6)
        b.close(); self.pump(1.8)
        self.assertTrue(o.visible); self.assertEqual(o.pos, (390, 250))                # back home
        o.snooze(60); self.assertFalse(o.visible)
        b = o.say('Reminder', 'x', 'y', []); self.pump(0.3)                            # snoozed: plain note, orb stays hidden
        self.assertFalse(o.visible); self.assertTrue(b.winfo_ismapped()); b.close()
        o.set_mode('needed'); self.assertFalse(o.visible)
        o.destroy()


if __name__ == '__main__':
    unittest.main()
