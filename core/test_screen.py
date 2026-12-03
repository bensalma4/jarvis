import unittest, struct, zlib
import screen

class TestPNG(unittest.TestCase):
    def test_png_roundtrip(self):
        w, h = 3, 2
        bgra = bytes([255, 0, 0, 255,  0, 255, 0, 255,  0, 0, 255, 255,
                      10, 20, 30, 255, 40, 50, 60, 255, 70, 80, 90, 255])
        png = screen.png_bytes(w, h, bgra)
        self.assertTrue(png.startswith(b'\x89PNG\r\n\x1a\n'))
        ihdr = png[16:29]; self.assertEqual(struct.unpack('>II', ihdr[:8]), (3, 2))
        i = png.index(b'IDAT'); n = struct.unpack('>I', png[i - 4:i])[0]
        raw = zlib.decompress(png[i + 4:i + 4 + n])
        self.assertEqual(raw[0], 0); self.assertEqual(raw[1:4], bytes([0, 0, 255]))      # BGR(255,0,0) -> RGB(0,0,255)
        self.assertEqual(raw[1 + 9 + 1:1 + 9 + 4], bytes([30, 20, 10]))
    def test_downscale(self):
        w, h, px = screen.downscale(4000, 10, bytes(4000 * 10 * 4), max_side=1000)
        self.assertEqual((w, h, len(px)), (1000, 2, 1000 * 2 * 4))
        self.assertEqual(screen.downscale(10, 10, b'x' * 400)[0], 10)
    def test_not_windows(self):
        if screen.sys.platform != 'win32':
            with self.assertRaisesRegex(RuntimeError, 'Windows only'): screen.capture_window(1)

if __name__ == '__main__': unittest.main()
