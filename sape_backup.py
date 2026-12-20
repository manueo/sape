"""Backups of the SAPE library (one SQLite file): automatic, manual, before an update, and restore.

A backup is a complete, self-contained copy of the database made with SQLite's backup API, so it is
consistent even while SAPE writes. It holds tracks, playlists, analyses, cues, loops, sort logics and
quick keys, not the audio files. Backups are plain .sqlite3 files; any of them can be restored."""
import contextlib, os, re, sqlite3
from datetime import datetime, timedelta
from pathlib import Path

FOLDER = 'Backups'
KINDS = {'auto': 'automatisch', 'manual': 'von Hand', 'update': 'vor Update', 'restore': 'vor Wiederherstellen'}
# Kinds SAPE thins out by itself; backups made by hand stay until they are deleted by hand.
KEEP = {'update': 5, 'restore': 5}
DEFAULT_KEEP_AUTO = 7
_NAME = re.compile(r'^sape-(\d{4}-\d{2}-\d{2})_(\d{6})(?:-(\d+))?-(auto|manual|update|restore)\.sqlite3$')


class BackupError(Exception):
    pass


def default_folder(data_dir):
    return Path(data_dir) / FOLDER


def _connect(source):
    """(connection, close afterwards?) for a path or an open connection."""
    if isinstance(source, sqlite3.Connection): return source, False
    return sqlite3.connect(str(source), timeout=20), True


def create(source, folder, kind='manual'):
    """Copy the library (a path or an open connection) into folder; returns the new file.

    Written to a hidden temporary file first, checked, then renamed: a half written backup never
    looks like a real one."""
    if kind not in KINDS: raise BackupError(f'Unbekannte Art: {kind}')
    folder = Path(folder).expanduser()
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now()
    base = f"sape-{stamp:%Y-%m-%d_%H%M%S}"
    path, n = folder / f'{base}-{kind}.sqlite3', 2
    while path.exists():
        path = folder / f'{base}-{n}-{kind}.sqlite3'; n += 1
    return save_as(source, path)


def save_as(source, path):
    """Copy the library (a path or an open connection) to exactly this file (replaced if it exists)."""
    path = Path(path).expanduser()
    if path.is_symlink() or (path.exists() and not path.is_file()): raise BackupError('Kein normales Ziel: ' + path.name)
    tmp = path.with_name(f'.{path.name}.part')
    tmp.unlink(missing_ok=True)
    db, close = _connect(source)
    try:
        with contextlib.closing(sqlite3.connect(str(tmp))) as out:
            db.backup(out)
            # a standalone file: no -wal/-shm files next to the backup
            out.execute('PRAGMA journal_mode=DELETE')
            check = out.execute('PRAGMA quick_check').fetchone()[0]
            if check != 'ok': raise BackupError('Die Sicherung ist fehlerhaft: ' + str(check))
        with open(tmp, 'rb') as f: os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if close: db.close()
        tmp.unlink(missing_ok=True)
    return path


def parse(path):
    """{'path', 'kind', 'time', 'size'} for a backup file made by SAPE, else None."""
    m = _NAME.match(Path(path).name)
    if not m: return None
    try:
        when = datetime.strptime(m.group(1) + m.group(2), '%Y-%m-%d%H%M%S')
        size = Path(path).stat().st_size
    except (ValueError, OSError): return None
    return {'path': Path(path), 'kind': m.group(4), 'time': when, 'size': size}


def list_backups(*folders):
    """Backups in the given folders, newest first (each file once)."""
    out, seen = [], set()
    for folder in folders:
        if not folder: continue
        folder = Path(folder).expanduser()
        if not folder.is_dir(): continue
        for p in folder.iterdir():
            info = parse(p)
            if not info: continue
            try: key = p.resolve()
            except OSError: key = p
            if key in seen: continue
            seen.add(key); out.append(info)
    out.sort(key=lambda b: (b['time'], b['path'].name), reverse=True)
    return out


def prune(folder, keep_auto=DEFAULT_KEEP_AUTO):
    """Delete the oldest automatic / update / restore backups beyond what is kept. Never touches
    backups made by hand or other files. Returns the deleted paths."""
    limits = {'auto': max(1, int(keep_auto)), **KEEP}
    by_kind = {}
    for b in list_backups(folder): by_kind.setdefault(b['kind'], []).append(b)
    gone = []
    for kind, keep in limits.items():
        for b in by_kind.get(kind, [])[keep:]:
            try: b['path'].unlink(); gone.append(b['path'])
            except OSError: pass
    return gone


def changed_since(db_path, when):
    """The library file (or its write-ahead log) changed after `when` (a datetime)."""
    stamps = []
    for p in (Path(db_path), Path(str(db_path) + '-wal')):
        try: stamps.append(p.stat().st_mtime)
        except OSError: pass
    return bool(stamps) and max(stamps) > when.timestamp() + 1


def due(db_path, folders, hours=24):
    """An automatic backup is due: none yet, or the newest is older than `hours` and the library
    changed since then."""
    if not Path(db_path).is_file(): return False
    newest = next(iter(list_backups(*folders)), None)
    if newest is None: return True
    if datetime.now() - newest['time'] < timedelta(hours=hours): return False
    return changed_since(db_path, newest['time'])


def inspect(path, check=True):
    """Checks a backup (or any SAPE library file) without changing it: {'tracks', 'playlists'}.
    check=False skips the (slower) consistency check, for listing."""
    path = Path(path)
    if not path.is_file(): raise BackupError('Datei nicht gefunden.')
    try:
        with contextlib.closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
            result = db.execute('PRAGMA quick_check').fetchone()[0] if check else 'ok'
            if result != 'ok': raise BackupError('Die Sicherung ist fehlerhaft: ' + str(result))
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {'tracks', 'playlists', 'entries'} <= tables: raise BackupError('Das ist keine SAPE-Bibliothek.')
            return {'tracks': db.execute('SELECT count(*) FROM tracks').fetchone()[0],
                    'playlists': db.execute('SELECT count(*) FROM playlists').fetchone()[0]}
    except sqlite3.DatabaseError as e:
        raise BackupError(f'Keine lesbare Bibliothek: {e}') from e


def restore(db, path):
    """Replace the content of the open library connection `db` with the backup at path.

    Uses SQLite's backup API into the live connection, so the library file is never swapped under
    an open connection. The caller makes a safety backup first and runs sape_core.init afterwards
    (an older backup gets the columns of this version)."""
    info = inspect(path)
    db.commit()
    with contextlib.closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as src:
        src.backup(db)
    db.execute('PRAGMA journal_mode=WAL')
    if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok': raise BackupError('Wiederherstellen fehlgeschlagen.')
    return info
