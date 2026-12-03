"""File jobs: look at folders, plan copy/move/sort, run in the background, undo.

Safety rules (enforced here, not only in the AI prompt):
- Every job is planned first and shown to Ben; nothing runs without his Allow click.
- Never overwrite: a name that exists (or is already planned) gets " (2)", " (3)", ...
- Copy writes to a temporary name, checks the size, then renames.
- Move on the same drive = rename. Across drives = verified copy, then the original is removed.
- No deleting otherwise. Undo of a copy removes only the copies this job created (unchanged size).
- Windows / program / app-data folders and JARVIS's own folders are off limits.
"""
import json, os, shutil, sqlite3, string, sys, threading, time
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

MAX_FILES = 50000
CATEGORIES = {
    'RAW': {'.cr2', '.cr3', '.nef', '.nrw', '.arw', '.srf', '.sr2', '.raf', '.orf', '.rw2', '.dng', '.pef', '.srw', '.3fr', '.iiq', '.x3f'},
    'Photos': {'.jpg', '.jpeg', '.heic', '.heif', '.png', '.tif', '.tiff', '.webp', '.gif', '.bmp', '.hif'},
    'Video': {'.mp4', '.mov', '.avi', '.mts', '.m2ts', '.mkv', '.mxf', '.braw', '.r3d', '.wmv', '.m4v', '.3gp', '.insv'},
    'Audio': {'.wav', '.mp3', '.m4a', '.aac', '.flac', '.ogg'},
    'Documents': {'.pdf', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx', '.txt', '.csv', '.md', '.html'},
}
SIDECARS = {'.xmp', '.thm', '.lrv', '.aae', '.pp3', '.dop'}       # follow the main file with the same name
ORGANIZE = ('none', 'day', 'month', 'type', 'type_day', 'day_type')


class FileError(Exception): pass


def category(path):
    ext = Path(path).suffix.lower()
    for name, exts in CATEGORIES.items():
        if ext in exts: return name
    return 'Sidecar' if ext in SIDECARS else 'Other'


def fmt_size(n):
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if n < 1024 or unit == 'TB': return f'{n:.0f} {unit}' if unit in ('B', 'KB') else f'{n:.1f} {unit}'
        n /= 1024


def schema(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS file_jobs (id TEXT PRIMARY KEY, ts TEXT NOT NULL, kind TEXT NOT NULL,
        spec TEXT NOT NULL, summary TEXT, status TEXT NOT NULL);'''); db.commit()


# ---------- where things are ----------
def forbidden_roots():
    env = os.environ.get
    roots = [env('SystemRoot') or 'C:\\Windows', env('ProgramFiles'), env('ProgramFiles(x86)'), env('ProgramData'),
             env('APPDATA'), env('LOCALAPPDATA'), str(Path(__file__).resolve().parent)]
    return [Path(r).resolve() for r in roots if r]


def is_forbidden(path, extra=()):
    p = Path(path).resolve()
    parts = {x.lower() for x in p.parts}
    if '$recycle.bin' in parts or 'system volume information' in parts: return True
    for root in list(forbidden_roots()) + [Path(x).resolve() for x in extra]:
        if p == root or root in p.parents: return True
    return False


def places():
    """Drives (with free space), memory cards (DCIM) and the usual personal folders."""
    out = {'drives': [], 'camera_cards': [], 'folders': []}
    home = Path(os.environ.get('USERPROFILE') or Path.home())
    for name in ('Desktop', 'Documents', 'Downloads', 'Pictures', 'Videos', 'Music', 'OneDrive'):
        p = home / name
        if p.is_dir(): out['folders'].append({'name': name, 'path': str(p)})
    if sys.platform == 'win32':
        import ctypes
        k = ctypes.WinDLL('kernel32')
        mask = k.GetLogicalDrives(); kinds = {2: 'removable (card/USB)', 3: 'fixed', 4: 'network', 5: 'CD/DVD'}
        for i, letter in enumerate(string.ascii_uppercase):
            if not mask & (1 << i): continue
            root = f'{letter}:\\'; t = k.GetDriveTypeW(root)
            label = ctypes.create_unicode_buffer(261)
            k.GetVolumeInformationW(root, label, 261, None, None, None, None, 0)
            try: du = shutil.disk_usage(root)
            except OSError: continue                      # empty card reader slot
            out['drives'].append({'drive': root, 'label': label.value, 'type': kinds.get(t, 'other'),
                                  'free': fmt_size(du.free), 'total': fmt_size(du.total)})
            dcim = Path(root) / 'DCIM'
            if dcim.is_dir(): out['camera_cards'].append({'drive': root, 'label': label.value, 'dcim': str(dcim)})
    out['note'] = 'Phones/cameras connected by USB cable (MTP) have no drive letter and are not reachable yet; a card reader works.'
    return out


def _walk(root, recursive=True, skip=None):
    root = Path(root)
    if not recursive:
        for e in os.scandir(root):
            if e.is_file(follow_symlinks=False): yield Path(e.path), e.stat()
        return
    for dirpath, dirnames, filenames in os.walk(root):
        if skip:
            dirnames[:] = [d for d in dirnames if Path(dirpath, d).resolve() not in skip]
        dirnames[:] = [d for d in dirnames if not d.startswith('.') and d.lower() not in ('$recycle.bin', 'system volume information')]
        for f in filenames:
            p = Path(dirpath, f)
            try: yield p, p.stat()
            except OSError: continue


def _hidden(st):
    return bool(getattr(st, 'st_file_attributes', 0) & 0x6)        # hidden or system (Windows)


def summarize(path, recursive=True):
    p = Path(path)
    if not p.is_dir(): raise FileError(f'{path} is not a folder.')
    count = 0; size = 0; cats = Counter(); exts = Counter(); first = last = None; sample = []
    for f, st in _walk(p, recursive):
        if _hidden(st): continue
        count += 1; size += st.st_size; cats[category(f)] += 1; exts[f.suffix.lower() or '(none)'] += 1
        m = st.st_mtime; first = m if first is None else min(first, m); last = m if last is None else max(last, m)
        if len(sample) < 12: sample.append(str(f.relative_to(p)))
        if count >= MAX_FILES: break
    subs = []
    for e in sorted(os.scandir(p), key=lambda e: e.name.lower()):
        if e.is_dir(follow_symlinks=False) and not e.name.startswith('.'): subs.append(e.name)
    d = lambda t: datetime.fromtimestamp(t).strftime('%Y-%m-%d %H:%M') if t else None
    return {'path': str(p), 'files': count, 'size': fmt_size(size), 'by_type': dict(cats.most_common()),
            'by_extension': dict(exts.most_common(12)), 'oldest': d(first), 'newest': d(last),
            'subfolders': subs[:40], 'sample': sample, 'truncated': count >= MAX_FILES}


# ---------- planning ----------
def _volume(path):
    p = Path(path)
    while not p.exists() and p != p.parent: p = p.parent
    return os.stat(p).st_dev


def _free(path):
    p = Path(path)
    while not p.exists() and p != p.parent: p = p.parent
    return shutil.disk_usage(p).free


def _subfolder(f, st, organize):
    day = datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%d'); month = day[:7]; cat = category(f)
    return {'none': '', 'day': day, 'month': month, 'type': cat, 'type_day': f'{cat}/{day}', 'day_type': f'{day}/{cat}'}[organize]


def plan(spec, extra_forbidden=()):
    """spec: source, destination, new_folder?, mode copy|move, recursive?, include? (categories or .ext),
    date_from?/date_to? (YYYY-MM-DD), organize (none/day/month/type/type_day/day_type), keep_structure?"""
    src = Path(os.path.expandvars(str(spec.get('source', '')))).expanduser()
    dst_root = Path(os.path.expandvars(str(spec.get('destination', '')))).expanduser()
    mode = spec.get('mode'); organize = spec.get('organize', 'none')
    if mode not in ('copy', 'move'): raise FileError('Say whether to copy (keep originals) or move.')
    if organize not in ORGANIZE: raise FileError(f'organize must be one of {", ".join(ORGANIZE)}.')
    if not src.is_dir(): raise FileError(f'Source folder {src} does not exist.')
    if not str(dst_root) or not dst_root.anchor: raise FileError('Destination must be a full path, e.g. D:\\Photos.')
    if not Path(dst_root.anchor).exists(): raise FileError(f'Drive {dst_root.anchor} is not available.')
    new = str(spec.get('new_folder') or '').strip().strip('\\/')
    if any(c in new for c in '<>:"|?*'): raise FileError('The new folder name has characters Windows does not allow.')
    target = dst_root / new if new else dst_root
    for p in (src, target):
        if is_forbidden(p, extra_forbidden): raise FileError(f'{p} is a protected location (Windows, programs or app data).')
    src_r, target_r = src.resolve(), target.resolve()
    if src_r == target_r and organize == 'none': raise FileError('Source and destination are the same.')
    include = [str(x).lower() for x in (spec.get('include') or [])]
    dfrom, dto = spec.get('date_from'), spec.get('date_to')
    keep = bool(spec.get('keep_structure')) and organize == 'none'
    skip = {target_r} if src_r in target_r.parents or src_r == target_r else None

    files = []; hidden = 0
    for f, st in _walk(src, spec.get('recursive', True), skip):
        if _hidden(st): hidden += 1; continue
        cat = category(f); ext = f.suffix.lower()
        if include and cat.lower() not in include and ext not in include and not (cat == 'Sidecar' and include): continue
        day = datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%d')
        if (dfrom and day < dfrom) or (dto and day > dto): continue
        files.append((f, st))
        if len(files) > MAX_FILES: raise FileError(f'More than {MAX_FILES} files – narrow it down (a subfolder, a type or dates).')
    # sidecars follow their main file (same folder + stem)
    main_folder = {}                    # RAW first: .xmp sidecars belong to the RAW (JPGs carry their own metadata)
    for f, st in sorted(files, key=lambda x: category(x[0]) != 'RAW'):
        if category(f) != 'Sidecar': main_folder.setdefault((f.parent, f.stem.lower()), _subfolder(f, st, organize))
    items = []; taken = set(); conflicts = 0; dirs = set()
    for f, st in sorted(files, key=lambda x: str(x[0]).lower()):
        sub = main_folder.get((f.parent, f.stem.lower())) if category(f) == 'Sidecar' else None
        if sub is None: sub = _subfolder(f, st, organize)
        rel_dir = f.parent.relative_to(src) if keep else Path()
        d = target / sub / rel_dir if sub else target / rel_dir
        dest = d / f.name; n = 2
        while dest.exists() or str(dest).lower() in taken:
            dest = d / f'{f.stem} ({n}){f.suffix}'; n += 1
        if dest.name != f.name: conflicts += 1
        if f.resolve() == dest.resolve(): continue
        taken.add(str(dest).lower()); dirs.add(str(d))
        items.append({'src': str(f), 'dst': str(dest), 'size': st.st_size})
    if not items: raise FileError('No files match. Check the folder, types or dates.')
    total = sum(i['size'] for i in items)
    same_volume = _volume(src) == _volume(target)
    need = 0 if (mode == 'move' and same_volume) else total
    free = _free(target)
    if need > free: raise FileError(f'Not enough space on {target.anchor}: need {fmt_size(need)}, free {fmt_size(free)}.')
    by_type = Counter(category(i['src']) for i in items)
    preview = {
        'action': ('Move' if mode == 'move' else 'Copy') + f" {len(items)} files ({fmt_size(total)})",
        'from': str(src), 'to': str(target), 'organize': organize, 'by_type': dict(by_type.most_common()),
        'new_folders': sorted({str(Path(x).relative_to(target)) if Path(x) != target else '.' for x in dirs})[:30],
        'folder_count': len(dirs), 'examples': [f"{Path(i['src']).name} → {Path(i['dst']).relative_to(target)}" for i in items[:8]],
        'renamed_to_avoid_overwrite': conflicts, 'skipped_hidden': hidden,
        'free_after': fmt_size(free - need),
        'originals': 'removed after each verified copy' if mode == 'move' and not same_volume else ('moved (same drive, instant)' if mode == 'move' else 'kept'),
    }
    return {'spec': dict(spec), 'mode': mode, 'same_volume': same_volume, 'target': str(target), 'items': items, 'preview': preview}


def preview_lines(p):
    v = p['preview']
    lines = [v['action'], f"From: {v['from']}", f"To:   {v['to']}",
             'Types: ' + ', '.join(f'{k} {n}' for k, n in v['by_type'].items()),
             f"Folders: {v['folder_count']} (" + ', '.join(v['new_folders'][:6]) + (' …' if v['folder_count'] > 6 else '') + ')',
             f"Originals: {v['originals']}", f"Free space after: {v['free_after']}"]
    if v['renamed_to_avoid_overwrite']: lines.append(f"{v['renamed_to_avoid_overwrite']} files get a number (a file with that name already exists)")
    lines += ['Examples:'] + ['  ' + e for e in v['examples'][:5]]
    return lines


# ---------- running ----------
class Job:
    def __init__(self, jid, kind, total_files, total_bytes, target=None):
        self.id = jid; self.kind = kind; self.total_files = total_files; self.total_bytes = total_bytes; self.target = target
        self.done_files = 0; self.done_bytes = 0; self.current = ''; self.errors = []; self.status = 'running'
        self.cancel = threading.Event(); self.started = time.time(); self.finished = None

    def state(self):
        return {'id': self.id, 'kind': self.kind, 'status': self.status, 'done_files': self.done_files, 'total_files': self.total_files,
                'done_bytes': fmt_size(self.done_bytes), 'total_bytes': fmt_size(self.total_bytes),
                'percent': round(100 * self.done_bytes / self.total_bytes) if self.total_bytes else (100 if self.status == 'done' else 0),
                'current': self.current, 'errors': self.errors[:20], 'error_count': len(self.errors), 'target': self.target,
                'seconds': round((self.finished or time.time()) - self.started, 1)}


def _copy_verified(src, dst):
    tmp = dst.with_name(dst.name + '.jarvis-part')
    shutil.copy2(src, tmp)
    if os.path.getsize(tmp) != os.path.getsize(src):
        os.remove(tmp); raise FileError(f'Size check failed for {src.name}; original kept.')
    os.replace(tmp, dst)


class Jobs:
    def __init__(self, db_path, data_dir):
        self.db_path = db_path; self.dir = Path(data_dir) / 'file_jobs'; self.dir.mkdir(parents=True, exist_ok=True)
        self.jobs = {}; self.lock = threading.Lock()
        with closing(sqlite3.connect(db_path, timeout=10)) as db: schema(db)

    def _record(self, jid, kind, spec, summary, status):
        with closing(sqlite3.connect(self.db_path, timeout=10)) as db:
            db.execute('INSERT OR REPLACE INTO file_jobs VALUES (?,?,?,?,?,?)',
                       (jid, datetime.now(timezone.utc).isoformat(), kind, json.dumps(spec, ensure_ascii=False),
                        json.dumps(summary, ensure_ascii=False), status)); db.commit()

    def recent(self, limit=10):
        with closing(sqlite3.connect(self.db_path, timeout=10)) as db:
            rows = db.execute('SELECT id, ts, kind, spec, summary, status FROM file_jobs ORDER BY ts DESC LIMIT ?', (limit,)).fetchall()
        return [{'id': i, 'when': datetime.fromisoformat(t).astimezone().strftime('%Y-%m-%d %H:%M'), 'kind': k,
                 'spec': json.loads(s), 'summary': json.loads(m or '{}'), 'status': st} for i, t, k, s, m, st in rows]

    def get(self, jid):
        return self.jobs.get(jid)

    def start(self, p, wait=False):
        jid = datetime.now().strftime('%Y%m%d-%H%M%S-') + os.urandom(2).hex()
        job = Job(jid, p['mode'], len(p['items']), sum(i['size'] for i in p['items']), p['target'])
        self.jobs[jid] = job; self._record(jid, p['mode'], p['spec'], p['preview'], 'running')
        t = threading.Thread(target=self._run, args=(job, p), daemon=True, name='jarvis-files'); t.start()
        if wait: t.join()
        return job

    def _run(self, job, p):
        manifest = self.dir / f'{job.id}.jsonl'; created = []
        with open(manifest, 'w', encoding='utf-8') as log:
            for it in p['items']:
                if job.cancel.is_set(): job.status = 'cancelled'; break
                src, dst = Path(it['src']), Path(it['dst']); job.current = src.name
                try:
                    for parent in reversed([d for d in [dst.parent, *dst.parent.parents] if not d.exists()]):
                        parent.mkdir(); created.append(str(parent)); log.write(json.dumps({'op': 'mkdir', 'path': str(parent)}, ensure_ascii=False) + '\n')
                    if dst.exists(): raise FileError(f'{dst.name} appeared at the destination; skipped.')
                    if p['mode'] == 'move' and p['same_volume']:
                        os.rename(src, dst)
                    else:
                        _copy_verified(src, dst)
                        if p['mode'] == 'move': os.remove(src)
                    log.write(json.dumps({'op': p['mode'], 'src': str(src), 'dst': str(dst), 'size': it['size']}, ensure_ascii=False) + '\n'); log.flush()
                    job.done_files += 1
                except Exception as e:
                    job.errors.append(f'{src.name}: {e}')
                job.done_bytes += it['size']
        if job.status == 'running': job.status = 'done'
        job.finished = time.time(); job.current = ''
        summary = dict(p['preview'], result=f"{job.done_files} of {job.total_files} files, {len(job.errors)} errors")
        self._record(job.id, p['mode'], p['spec'], summary, job.status)

    def undo(self, jid, wait=False):
        """Reverse a finished job: moved files go back, copies made by the job are removed, created empty folders removed."""
        manifest = self.dir / f'{jid}.jsonl'
        if not manifest.exists(): raise FileError('Nothing to undo for this job.')
        entries = [json.loads(l) for l in manifest.read_text(encoding='utf-8').splitlines() if l.strip()]
        ops = [e for e in entries if e['op'] in ('copy', 'move')]
        uid = jid + '-undo'; job = Job(uid, 'undo', len(ops), sum(e['size'] for e in ops)); self.jobs[uid] = job
        def run():
            for e in reversed(ops):
                src, dst = Path(e['src']), Path(e['dst']); job.current = dst.name
                try:
                    if not dst.exists(): raise FileError('no longer at the destination')
                    if e['op'] == 'move':
                        if src.exists(): raise FileError('the original place has a file with the same name now')
                        src.parent.mkdir(parents=True, exist_ok=True)
                        if _volume(src.parent) == _volume(dst): os.rename(dst, src)
                        else: _copy_verified(dst, src); os.remove(dst)
                    else:
                        if os.path.getsize(dst) != e['size']: raise FileError('the copy was changed since; kept')
                        os.remove(dst)
                    job.done_files += 1
                except Exception as ex:
                    job.errors.append(f'{dst.name}: {ex}')
                job.done_bytes += e['size']
            for e in reversed([e for e in entries if e['op'] == 'mkdir']):
                try: os.rmdir(e['path'])                 # only if empty
                except OSError: pass
            job.status = 'done'; job.finished = time.time(); job.current = ''
            manifest.rename(manifest.with_suffix('.undone'))
            with closing(sqlite3.connect(self.db_path, timeout=10)) as db:
                db.execute("UPDATE file_jobs SET status='undone' WHERE id=?", (jid,)); db.commit()
        t = threading.Thread(target=run, daemon=True, name='jarvis-files-undo'); t.start()
        if wait: t.join()
        return job
