#!/usr/bin/env python3
"""SAPE — Standalone Player Engine. Entry point of the desktop app (Qt)."""
import argparse, contextlib, fcntl, hashlib, os, sqlite3, sys
from pathlib import Path
import sape_core as c
from sape_version import VERSION

DEFAULT_DATA = Path.home() / ('Library/Application Support/SAPE' if sys.platform == 'darwin' else '.local/share/SAPE')
LEGACY_DATA = Path.home() / ('Library/Application Support/CRATE' if sys.platform == 'darwin' else '.local/share/CRATE')
if sys.platform == 'darwin':
    # Finder has a minimal PATH; find common installations without relying on a login shell.
    os.environ['PATH'] = os.pathsep.join(['/opt/homebrew/bin', '/usr/local/bin', '/opt/local/bin', os.environ.get('PATH', ''), '/usr/bin', '/bin'])


def migrate_library(destination, legacy):
    """Copy the previous version safely using SQLite backup; leave the original intact."""
    if destination.exists() or not legacy.is_file(): return False
    temp = destination.with_suffix('.migrating')
    # A prior interrupted migration is local temporary data only.
    temp.unlink(missing_ok=True)
    try:
        with contextlib.closing(sqlite3.connect(legacy.as_uri() + '?mode=ro', uri=True)) as old, contextlib.closing(sqlite3.connect(temp)) as new:
            old.backup(new)
            if new.execute('PRAGMA integrity_check').fetchone()[0] != 'ok': raise ValueError('Alte Bibliothek fehlerhaft.')
        os.replace(temp, destination)
        return True
    finally: temp.unlink(missing_ok=True)


def server_name(data):
    """One local socket per library, so a second start brings the running window to the front."""
    return 'sape-' + hashlib.sha1(str(data).encode()).hexdigest()[:12]


def main():
    p = argparse.ArgumentParser(description='SAPE — Standalone Player Engine')
    p.add_argument('--data-dir', type=Path, default=DEFAULT_DATA, help='Ordner der Bibliothek (Standard: %(default)s)')
    p.add_argument('--smoke', action='store_true', help='Fenster öffnen, kurz prüfen und wieder beenden')
    p.add_argument('--screenshot', type=Path, help='mit --smoke: Bildschirmfoto des Fensters speichern')
    p.add_argument('--version', action='version', version='SAPE ' + VERSION)
    a = p.parse_args([x for x in sys.argv[1:] if not x.startswith('-psn_')])   # Finder may add a process serial number
    data = a.data_dir.expanduser().resolve(); data.mkdir(parents=True, exist_ok=True)
    if getattr(sys, 'frozen', False) and (sys.stdout is None or sys.stderr is None):
        log = open(data / 'sape.log', 'a', encoding='utf-8', buffering=1)
        sys.stdout = sys.stderr = log
    import sape_gui   # Qt loads only after the arguments are valid
    name = server_name(data)
    lock = (data / 'instance.lock').open('a+')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print('SAPE läuft bereits mit dieser Bibliothek – Fenster wird nach vorne geholt.', flush=True)
        sape_gui.activate_running(name)
        return 0
    try:
        (data / 'runtime.json').unlink(missing_ok=True)   # left over from the web version
        db = data / 'sape.sqlite3'
        if data == DEFAULT_DATA.resolve() and migrate_library(db, LEGACY_DATA / 'crate.sqlite3'):
            print('Vorhandene CRATE-Bibliothek übernommen.', flush=True)
        c.init(db)
        print('SAPE', VERSION, '\nDatenbank:', db, flush=True)
        return sape_gui.run(db, data, smoke=a.smoke, screenshot=a.screenshot, server_name=name)
    finally:
        lock.close()


if __name__ == '__main__': sys.exit(main())
