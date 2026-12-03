"""Window-title cleaning: privacy filter, redaction and display helpers. Pure functions."""
import re

HIDDEN = '[hidden]'
MAX_LEN = 160

# Titles containing any of these (case-insensitive) are stored as [hidden].
# Firefox marks private windows with "Private Browsing"; Chrome/Edge may not mark
# Incognito/InPrivate windows in the title, so the Timeline lets the user delete sessions.
DEFAULT_BLOCKED = ('password', 'passwd', 'login', 'log in', 'sign in', 'signin', 'bank',
                   'incognito', 'inprivate', 'private browsing', '2fa', 'verification code',
                   'one-time code', 'otp', 'סיסמה', 'בנק', 'התחברות')

# Invisible characters (Edge puts a zero-width space inside "Microsoft Edge").
_INVISIBLE = re.compile('[​-‏‪-‮⁠-⁩﻿]')
_EMAIL = re.compile(r'[\w.+-]+@[\w-]+\.[\w.-]+')
_LONG_NUMBER = re.compile(r'\d[\d\s-]{6,}\d')
_SPACES = re.compile(r'\s+')

FRIENDLY = {
    'code.exe': 'VS Code', 'chrome.exe': 'Chrome', 'msedge.exe': 'Edge', 'firefox.exe': 'Firefox',
    'ninjatrader.exe': 'NinjaTrader', 'explorer.exe': 'File Explorer', 'notepad.exe': 'Notepad',
    'winword.exe': 'Word', 'excel.exe': 'Excel', 'powerpnt.exe': 'PowerPoint', 'outlook.exe': 'Outlook',
    'lightroom.exe': 'Lightroom', 'lightroomclassic.exe': 'Lightroom Classic', 'photoshop.exe': 'Photoshop',
    'resolve.exe': 'DaVinci Resolve', 'devenv.exe': 'Visual Studio', 'claude.exe': 'Claude',
    'msmpeng.exe': 'Microsoft Defender', 'svchost.exe': 'Windows services', 'searchindexer.exe': 'Windows Search',
    'onedrive.exe': 'OneDrive', 'msedgewebview2.exe': 'Edge WebView', 'dwm.exe': 'Desktop Window Manager',
    'teams.exe': 'Teams', 'ms-teams.exe': 'Teams', 'obs64.exe': 'OBS', 'steam.exe': 'Steam', 'zoom.exe': 'Zoom',
    'whatsapp.exe': 'WhatsApp', 'telegram.exe': 'Telegram', 'spotify.exe': 'Spotify', 'discord.exe': 'Discord',
}
# Trailing " - <product>" parts that only repeat the application name.
PRODUCT_SUFFIXES = ('google chrome', 'microsoft edge', 'mozilla firefox', 'firefox', 'visual studio code',
                    'notepad', 'word', 'excel', 'powerpoint', 'outlook', 'file explorer', 'ninjatrader',
                    'adobe photoshop', 'davinci resolve', 'visual studio', 'whatsapp', 'telegram', 'discord',
                    'spotify', 'claude', 'personal', 'work')


def friendly_app(app):
    if not app: return ''
    if app in FRIENDLY: return FRIENDLY[app]
    stem = app[:-4] if app.endswith('.exe') else app
    return stem[:1].upper() + stem[1:]


def blocked_list(text):
    """Parse the comma-separated keyword setting."""
    return tuple(k.strip().lower() for k in (text or '').split(',') if k.strip())


# Private new-tab page titles. Chrome in Hebrew: "כרטיסייה פרטית חדשה" (confirmed on Ben's PC).
PRIVATE_MARKERS = ('incognito', 'inprivate', 'private browsing', 'private tab',
                   'כרטיסייה פרטית', 'כרטיסיה פרטית', 'גלישה פרטית', 'גלישה בסתר', 'חלון פרטי')


def is_private_marker(title, markers=PRIVATE_MARKERS):
    """True for titles of private browser pages (e.g. Chrome's 'New Incognito Tab', 'כרטיסייה פרטית חדשה')."""
    low = _INVISIBLE.sub('', title or '').lower()
    return any(m and m in low for m in markers)


def is_blocked(title, blocked):
    """Whole-word match for English keywords ('otp' must not hide 'FootprintImbalance');
    substring match for Hebrew, where prefixes attach to words (הבנק)."""
    low = title.lower()
    for k in blocked:
        if not k: continue
        if k.isascii():
            if re.search(r'(?<![a-z0-9])' + re.escape(k) + r'(?![a-z0-9])', low): return True
        elif k in low:
            return True
    return False


def clean_title(title, blocked=DEFAULT_BLOCKED):
    """Return a safe, normalised title for storage ('' when there is no title)."""
    t = _INVISIBLE.sub('', title or '')
    t = _SPACES.sub(' ', t).strip()
    if not t: return ''
    if is_blocked(t, blocked): return HIDDEN
    t = _EMAIL.sub('[email]', t)
    t = _LONG_NUMBER.sub('[number]', t)
    return t[:MAX_LEN]


def short_title(app, title):
    """Title without trailing parts that only name the app ('TradeLens_9.html - Visual Studio Code' -> 'TradeLens_9.html')."""
    if not title or title == HIDDEN: return title
    parts = [p.strip() for p in re.split(r' [-—|] ', title)]
    names = {friendly_app(app).lower(), (app or '').removesuffix('.exe').lower()}
    while len(parts) > 1:
        last = parts[-1].lower()
        if last in PRODUCT_SUFFIXES or last in names or any(n and n in last for n in names if len(n) > 3):
            parts.pop()
        else:
            break
    return ' - '.join(parts)
