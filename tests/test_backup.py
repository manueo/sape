"""Library backups: automatic, by hand, before an update; restore; old libraries keep working."""
import contextlib, os, sqlite3, sys, tempfile, time, unittest
from datetime import datetime, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sape_backup as b
import sape_core as c

# The schema of SAPE 0.8.0, as libraries in use have it.
SCHEMA_080 = """
PRAGMA journal_mode=WAL;
CREATE TABLE tracks(
  id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, fingerprint TEXT NOT NULL,
  title TEXT NOT NULL, artist TEXT DEFAULT '', album TEXT DEFAULT '', genre TEXT DEFAULT '',
  bpm REAL, musical_key TEXT DEFAULT '', energy INTEGER DEFAULT 0, tags TEXT DEFAULT '',
  notes TEXT DEFAULT '', duration REAL, codec TEXT DEFAULT '', rate INTEGER, channels INTEGER,
  bits INTEGER, bytes INTEGER, mtime_ns INTEGER, added TEXT NOT NULL, bitrate INTEGER, cue REAL);
CREATE INDEX track_hash ON tracks(fingerprint);
CREATE TABLE playlists(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, parent_id INTEGER REFERENCES playlists(id) ON DELETE CASCADE,
  smart TEXT DEFAULT '');
CREATE TABLE entries(
  playlist_id INTEGER REFERENCES playlists(id) ON DELETE CASCADE,
  track_id INTEGER REFERENCES tracks(id) ON DELETE CASCADE, position INTEGER NOT NULL,
  PRIMARY KEY(playlist_id,track_id));
CREATE TABLE analysis(
  track_id INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
  version INTEGER NOT NULL, fingerprint TEXT NOT NULL, analyzed TEXT NOT NULL,
  bpm REAL, bpm_confidence REAL, grid_start REAL, key_index INTEGER, key_confidence REAL,
  lufs REAL, peak_db REAL, first_sound REAL, cue REAL, duration REAL,
  overview BLOB, detail BLOB, detail_fps REAL);
CREATE TABLE hot_cues(
  track_id INTEGER REFERENCES tracks(id) ON DELETE CASCADE,
  slot INTEGER NOT NULL CHECK(slot BETWEEN 1 AND 8), position REAL NOT NULL,
  PRIMARY KEY(track_id,slot));
CREATE TABLE loops(
  track_id INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
  start REAL NOT NULL, end REAL NOT NULL, beats INTEGER);
INSERT INTO tracks(id,path,fingerprint,title,artist,bpm,added) VALUES
  (1,'/m/a.mp3','aa','Alpha','Zed',128,'2026-12-01T10:00:00+00:00'),
  (2,'/m/b.mp3','bb','Beta','Abe',122,'2026-12-02T10:00:00+00:00');
INSERT INTO playlists(id,name,parent_id,smart) VALUES (1,'Techno',NULL,''),(2,'Raw',1,'');
INSERT INTO entries VALUES (2,1,0),(2,2,1);
INSERT INTO hot_cues VALUES (1,1,12.5);
"""


def old_library(path):
    with contextlib.closing(sqlite3.connect(path)) as db: db.executescript(SCHEMA_080)


class Backup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.db_path = self.root / 'sape.sqlite3'

    def tearDown(self): self.tmp.cleanup()

    def test_update_of_an_old_library_backs_it_up_first_and_keeps_everything(self):
        old_library(self.db_path)
        c.init(self.db_path)
        backups = b.list_backups(self.root / 'Backups')
        self.assertEqual([x['kind'] for x in backups], ['update'])
        # the backup is the library as it was: without the new columns
        with contextlib.closing(sqlite3.connect(backups[0]['path'])) as old:
            self.assertNotIn('export_sort', {r[1] for r in old.execute('PRAGMA table_info(playlists)')})
            self.assertEqual(old.execute('PRAGMA journal_mode').fetchone()[0], 'delete')   # a standalone file
        with contextlib.closing(c.connect(self.db_path)) as db:
            self.assertFalse(c.needs_update(db))
            self.assertEqual([r['title'] for r in db.execute('SELECT title FROM tracks ORDER BY id')], ['Alpha', 'Beta'])
            self.assertEqual(c.playlist_path(db, 2), ['Techno', 'Raw'])
            self.assertEqual([t['id'] for t in c.playlist_tracks(db, 1, deep=True)], [1, 2])
            self.assertEqual(c.hot_cues(db, 1), {1: 12.5})
            self.assertEqual(len(c.sort_logics(db)), len(c.DEFAULT_SORTS))
            # nobody chose an order yet: the export keeps the playlist order, exactly as before
            self.assertEqual([t['id'] for t in c.ordered_tracks(db, 1)], [1, 2])
        c.init(self.db_path)                                  # nothing left to update: no second backup
        self.assertEqual(len(b.list_backups(self.root / 'Backups')), 1)

    def test_old_sape_still_reads_an_updated_library(self):
        """SAPE 0.8.0 queries: they must work on a library that this version has extended."""
        old_library(self.db_path); c.init(self.db_path)
        with contextlib.closing(c.connect(self.db_path)) as db:
            c.set_quick_key(db, 2, 3); c.set_export_sort(db, 1, c.sort_logics(db)[0]['id'])
            rows = [dict(p) for p in db.execute('SELECT * FROM playlists ORDER BY name COLLATE NOCASE,id')]
            self.assertEqual([p['name'] for p in rows], ['Raw', 'Techno'])
            db.execute("INSERT INTO playlists(name,parent_id,smart) VALUES(?,?,?)", ('Neu', None, ''))
            db.execute('INSERT OR IGNORE INTO entries VALUES(?,?,?)', (3, 1, 0)); db.commit()
            db.execute('DELETE FROM playlists WHERE id=1'); db.commit()      # cascades like before
            self.assertEqual(db.execute('SELECT count(*) FROM entries').fetchone()[0], 1)

    def test_fresh_library_needs_no_backup(self):
        c.init(self.db_path)
        self.assertFalse((self.root / 'Backups').exists())
        with contextlib.closing(c.connect(self.db_path)) as db:
            self.assertEqual([lg['name'] for lg in c.sort_logics(db)], [n for n, _ in c.DEFAULT_SORTS])
        c.init(self.db_path)                                  # defaults are put in once only
        with contextlib.closing(c.connect(self.db_path)) as db:
            self.assertEqual(len(c.sort_logics(db)), len(c.DEFAULT_SORTS))

    def test_create_list_inspect_and_restore(self):
        c.init(self.db_path)
        with contextlib.closing(c.connect(self.db_path)) as db:
            db.execute("INSERT INTO playlists(name) VALUES('Vorher')"); db.commit()
            first = b.create(db, self.root / 'Backups', 'manual')
            self.assertEqual(b.inspect(first), {'tracks': 0, 'playlists': 1})
            second = b.create(self.db_path, self.root / 'Backups', 'manual')   # same second: a new name, nothing lost
            self.assertNotEqual(first, second)
            self.assertEqual(len(b.list_backups(self.root / 'Backups', self.root / 'Backups')), 2)
            db.execute("INSERT INTO playlists(name) VALUES('Nachher')"); db.commit()
            b.restore(db, first)
            self.assertEqual([r[0] for r in db.execute('SELECT name FROM playlists')], ['Vorher'])
            self.assertEqual(db.execute('PRAGMA journal_mode').fetchone()[0], 'wal')
            db.execute("INSERT INTO playlists(name) VALUES('Weiter')"); db.commit()   # still writable
        self.assertFalse(list((self.root / 'Backups').glob('.*.part')))

    def test_restore_refuses_other_files(self):
        c.init(self.db_path)
        junk = self.root / 'junk.sqlite3'; junk.write_bytes(b'not a database' * 100)
        other = self.root / 'other.sqlite3'
        with contextlib.closing(sqlite3.connect(other)) as x: x.execute('CREATE TABLE foo(a)')
        with contextlib.closing(c.connect(self.db_path)) as db:
            db.execute("INSERT INTO playlists(name) VALUES('Bleibt')"); db.commit()
            for bad in (junk, other, self.root / 'missing.sqlite3'):
                with self.assertRaises(b.BackupError): b.restore(db, bad)
            self.assertEqual(db.execute('SELECT count(*) FROM playlists').fetchone()[0], 1)

    def test_restore_of_an_old_backup_is_updated_by_init(self):
        old = self.root / 'old.sqlite3'; old_library(old)
        c.init(self.db_path)
        with contextlib.closing(c.connect(self.db_path)) as db:
            b.restore(db, old)
            self.assertTrue(c.needs_update(db))
        c.init(self.db_path)
        with contextlib.closing(c.connect(self.db_path)) as db:
            self.assertFalse(c.needs_update(db))
            self.assertEqual(c.playlist_path(db, 2), ['Techno', 'Raw'])

    def test_prune_keeps_backups_made_by_hand(self):
        folder = self.root / 'Backups'; folder.mkdir()
        start = datetime(2026, 12, 1, 12)
        for i in range(10):
            for kind in ('auto', 'manual', 'update'):
                (folder / f"sape-{start + timedelta(days=i):%Y-%m-%d_%H%M%S}-{kind}.sqlite3").write_bytes(b'x')
        (folder / 'notes.txt').write_text('mine')
        gone = b.prune(folder, keep_auto=3)
        left = b.list_backups(folder)
        self.assertEqual(sum(x['kind'] == 'auto' for x in left), 3)
        self.assertEqual(sum(x['kind'] == 'manual' for x in left), 10)
        self.assertEqual(sum(x['kind'] == 'update' for x in left), b.KEEP['update'])
        self.assertEqual(len(gone), 7 + 10 - b.KEEP['update'])
        self.assertTrue((folder / 'notes.txt').is_file())
        newest_auto = max(x['time'] for x in left if x['kind'] == 'auto')
        self.assertEqual(newest_auto, start + timedelta(days=9))

    def test_due(self):
        c.init(self.db_path); folder = self.root / 'Backups'
        self.assertTrue(b.due(self.db_path, [folder]))                 # never backed up
        made = b.create(self.db_path, folder, 'auto')
        self.assertFalse(b.due(self.db_path, [folder]))                # just made
        old = folder / f"sape-{datetime.now() - timedelta(days=2):%Y-%m-%d_%H%M%S}-auto.sqlite3"
        made.rename(old)
        past = time.time() - 3 * 86400
        os.utime(self.db_path, (past, past))
        self.assertFalse(b.due(self.db_path, [folder]))                # old, but nothing changed since
        with contextlib.closing(c.connect(self.db_path)) as db:
            db.execute("INSERT INTO playlists(name) VALUES('Neu')"); db.commit()
        self.assertTrue(b.due(self.db_path, [folder]))                 # old and changed
        self.assertFalse(b.due(self.root / 'nope.sqlite3', [folder]))

    def test_save_as(self):
        c.init(self.db_path)
        target = self.root / 'Stick' / 'Meine Bibliothek.sqlite3'; target.parent.mkdir()
        self.assertEqual(b.save_as(self.db_path, target), target)
        self.assertEqual(b.inspect(target)['playlists'], 0)
        self.assertIsNone(b.parse(target))                             # not one of the automatic ones


if __name__ == '__main__':
    unittest.main()
