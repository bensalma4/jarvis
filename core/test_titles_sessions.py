import unittest
from datetime import datetime, timedelta, timezone
import titles as T
import sessions as S


class TestTitles(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(T.clean_title('  TradeLens_9.html  -  Visual​ Studio Code '), 'TradeLens_9.html - Visual Studio Code')
        self.assertEqual(T.clean_title(''), '')
        self.assertEqual(T.clean_title('Bank Leumi - Google Chrome'), T.HIDDEN)
        self.assertEqual(T.clean_title('Sign in to your account - Microsoft Edge'), T.HIDDEN)
        self.assertEqual(T.clean_title('YouTube - Mozilla Firefox Private Browsing'), T.HIDDEN)
        self.assertEqual(T.clean_title('בנק הפועלים - Chrome'), T.HIDDEN)
        self.assertEqual(T.clean_title('כניסה לחשבון הבנק'), T.HIDDEN)          # Hebrew prefix attached
        self.assertIn('[email]', T.clean_title('Inbox - ben@example.com - Gmail'))
        self.assertIn('[number]', T.clean_title('Order 1234 5678 9012 - Shop'))
        self.assertEqual(len(T.clean_title('x' * 500)), T.MAX_LEN)

    def test_private_marker(self):
        self.assertTrue(T.is_private_marker('New Incognito Tab - Google Chrome'))
        self.assertTrue(T.is_private_marker('New InPrivate tab - Microsoft\u200b Edge'))
        self.assertTrue(T.is_private_marker('Search - Mozilla Firefox Private Browsing'))
        self.assertFalse(T.is_private_marker('MGC chart - TradingView - Google Chrome'))
        self.assertTrue(T.is_private_marker('כרטיסייה פרטית חדשה - Google Chrome'))   # Ben's Chrome (Hebrew)
        self.assertTrue(T.is_private_marker('גלישה פרטית - Mozilla Firefox'))
        self.assertTrue(T.is_private_marker('x secret y', ('secret',)))               # editable list

    def test_whole_word_keywords(self):
        # 'otp' must not hide FootprintImbalance; 'bank' must not hide 'Bankroll'
        self.assertEqual(T.clean_title('FootprintImbalance.cs - Visual Studio'), 'FootprintImbalance.cs - Visual Studio')
        self.assertNotEqual(T.clean_title('Bankroll plan.xlsx - Excel'), T.HIDDEN)
        self.assertEqual(T.clean_title('Enter OTP - Chrome'), T.HIDDEN)

    def test_custom_blocklist(self):
        b = T.blocked_list('Secret Project, health')
        self.assertEqual(T.clean_title('secret project notes', b), T.HIDDEN)
        self.assertEqual(T.clean_title('Bank Leumi', b), 'Bank Leumi')      # default list replaced

    def test_short_title(self):
        self.assertEqual(T.short_title('code.exe', 'TradeLens_9.html - TradeLens - Visual Studio Code'), 'TradeLens_9.html - TradeLens')
        self.assertEqual(T.short_title('chrome.exe', 'MGC chart - TradingView - Google Chrome'), 'MGC chart - TradingView')
        self.assertEqual(T.short_title('msedge.exe', 'Docs - Personal - Microsoft Edge'), 'Docs')
        self.assertEqual(T.short_title('ninjatrader.exe', 'Chart - MGC 12-26'), 'Chart - MGC 12-26')
        self.assertEqual(T.short_title('notepad.exe', 'Notepad'), 'Notepad')
        self.assertEqual(T.friendly_app('code.exe'), 'VS Code'); self.assertEqual(T.friendly_app('foo.exe'), 'Foo')


def t(h, m=0, day=20):
    return datetime(2026, 11, day, h, m, tzinfo=timezone.utc)


class TestSessions(unittest.TestCase):
    def spans(self):
        return [
            (t(9, 0), t(9, 40), 'code.exe', 'TradeLens_9.html - Visual Studio Code', 2400),
            (t(9, 40), t(9, 50), 'chrome.exe', 'Bank Leumi', 600),
            (t(9, 41), t(9, 45), 'chrome.exe', T.HIDDEN, 240),
            (t(13, 0), t(14, 30), 'ninjatrader.exe', 'Chart - MGC 12-26', 5400),
            (t(14, 40), t(14, 41), 'notepad.exe', 'x', 60),          # within 15 min -> same session
            (t(20, 0), t(20, 1), 'notepad.exe', 'y', 60),            # too short -> dropped
        ]

    def test_build(self):
        ss = S.build(self.spans())
        self.assertEqual(len(ss), 2)
        a, b = ss
        self.assertEqual((a['start'], a['end'], a['active']), (t(9), t(9, 50), 3240))
        self.assertEqual(a['apps'][0], ('code.exe', 2400))
        self.assertNotIn(T.HIDDEN, [x[1] for x in a['titles']])
        self.assertEqual(S.headline(a), 'VS Code — TradeLens_9.html')
        self.assertEqual(b['end'], t(14, 41)); self.assertEqual(S.headline(b), 'NinjaTrader — Chart - MGC 12-26')

    def test_describe_and_resume(self):
        ss = S.build(self.spans())
        now = t(9, 0, day=21)
        self.assertTrue(S.describe(ss[-1], now).startswith('Yesterday '))
        self.assertIs(S.resume_candidate(ss, now), ss[-1])
        self.assertIsNone(S.resume_candidate(ss, t(14, 50)))           # break too short: no prompt...
        self.assertIsNone(S.resume_candidate(ss, t(9, 0, day=20) + timedelta(days=9)))  # too old
        self.assertEqual(S.fmt_dur(3240), '54m'); self.assertEqual(S.fmt_dur(7800), '2h 10m')


if __name__ == '__main__':
    unittest.main()
