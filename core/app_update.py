"""Updates for the JARVIS app (Ben's build on Roamies, github.com/bensalma4/jarvis).

The app's own updater is off (upstream releases must never replace it), so JARVIS core checks the repo's releases,
and when a newer installer is out, offers "Install" (download, verify size and SHA-256, run the installer).
Nothing is downloaded or run without Ben's click.
"""
import hashlib, json, logging, os, re, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

log = logging.getLogger('jarvis')
REPO = 'bensalma4/jarvis'
API = 'https://api.github.com/repos/{repo}/releases?per_page=100'
ASSET = re.compile(r'^JARVIS_[\w.\-]+_x64-setup\.exe$')
EXE_NAMES = ('JARVIS.exe', 'roamies.exe', 'Roamies.exe', 'uninstall.exe')   # the installer writes uninstall.exe as it
# installs (the others keep their build time), so the newest of these is when the install happened
CHECK_EVERY = 3600                       # hourly: a quiet GitHub call
GRACE = timedelta(minutes=15)            # a build installed by hand shortly after it was published counts as current
TIMEOUT = 20


def _get(url, accept='application/vnd.github+json'):
    req = urllib.request.Request(url, headers={'Accept': accept, 'User-Agent': 'JARVIS-core'})
    return urllib.request.urlopen(req, timeout=TIMEOUT)


def latest(repo=REPO, fetch=None):
    """Newest published release (by its publish date: GitHub's list isn't in date order) that has a Windows installer,
    or None."""
    fetch = fetch or (lambda url: json.loads(_get(url).read()))
    best = None
    for r in fetch(API.format(repo=repo)):
        if r.get('draft') or not r.get('published_at'): continue
        a = next((a for a in r.get('assets', []) if ASSET.match(a.get('name', ''))), None)
        if not a: continue
        when = datetime.fromisoformat(r['published_at'].replace('Z', '+00:00'))
        if best and when <= best['published']: continue
        digest = a.get('digest') or ''
        best = {'tag': r['tag_name'], 'title': r.get('name') or r['tag_name'], 'page': r.get('html_url', ''),
                'published': when, 'name': a['name'], 'size': int(a['size']), 'url': a['browser_download_url'],
                'sha256': digest.split(':', 1)[1].lower() if digest.startswith('sha256:') else None}
    return best


def install_dirs(env=os.environ):
    out = []
    if env.get('LOCALAPPDATA'): out.append(Path(env['LOCALAPPDATA']) / 'JARVIS')
    for k in ('ProgramFiles', 'ProgramW6432'):
        if env.get(k): out.append(Path(env[k]) / 'JARVIS')
    return out


def installed_time(dirs=None):
    """When the installed app was put in place (its exe's time), or None when it isn't installed."""
    times = []
    for d in dirs if dirs is not None else install_dirs():
        for n in EXE_NAMES:
            p = Path(d) / n
            try: times.append(datetime.fromtimestamp(p.stat().st_mtime, timezone.utc))
            except OSError: pass
    return max(times) if times else None


UNINSTALL_KEY = r'Software\Microsoft\Windows\CurrentVersion\Uninstall\JARVIS'


def installed_version():
    """The installed app's version, as its installer wrote it (DisplayVersion), or None (not Windows, not installed)."""
    try: import winreg
    except ImportError: return None
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, UNINSTALL_KEY) as k: return str(winreg.QueryValueEx(k, 'DisplayVersion')[0])
        except OSError: pass
    return None


def version_tuple(text):
    m = re.fullmatch(r'(\d+(?:\.\d+){1,3})', (text or '').strip())
    return tuple(int(x) for x in m.group(1).split('.')) if m else None


def release_version(rel):
    """The app version a release installs, from its installer's name (JARVIS_0.3.6_x64-setup.exe)."""
    m = re.match(r'^JARVIS_([\d.]+)_x64-setup\.exe$', (rel or {}).get('name') or '')
    return version_tuple(m.group(1)) if m else None


def is_newer(rel, installed_tag=None, installed_at=None, skipped=None, installed_ver=None):
    """Should Ben be offered this release? By version when both are known (installed by hand or by JARVIS alike);
    otherwise by what JARVIS last installed and when the app was put in place."""
    if not rel or rel['tag'] == skipped: return False
    have, out = version_tuple(installed_ver), release_version(rel)
    if have and out: return out > have
    if installed_tag == rel['tag']:
        # we started its installer; if the install is older than the release, it never finished (closed, cancelled)
        return installed_at is not None and installed_at < rel['published']
    if installed_tag: return installed_at is None or rel['published'] > installed_at - GRACE
    return installed_at is not None and rel['published'] > installed_at + GRACE


def download(rel, folder, opener=None, progress=None):
    """Download the installer to folder, verified (size and SHA-256 when GitHub gives one). Returns its path."""
    folder = Path(folder); folder.mkdir(parents=True, exist_ok=True)
    if not ASSET.match(rel['name']) or not rel['url'].startswith('https://github.com/'):
        raise ValueError('Unexpected installer address.')
    dest = folder / rel['name']; part = dest.with_suffix('.part'); h = hashlib.sha256(); got = 0
    resp = (opener or (lambda u: _get(u, 'application/octet-stream')))(rel['url'])
    with resp, open(part, 'wb') as f:
        while True:
            chunk = resp.read(1 << 16)
            if not chunk: break
            f.write(chunk); h.update(chunk); got += len(chunk)
            if progress: progress(got, rel['size'])
    if got != rel['size']:
        part.unlink(missing_ok=True); raise IOError(f'Download incomplete ({got} of {rel["size"]} bytes).')
    if rel.get('sha256') and h.hexdigest() != rel['sha256']:
        part.unlink(missing_ok=True); raise IOError('Download does not match its checksum; not installing it.')
    os.replace(part, dest)
    return dest
