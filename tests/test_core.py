import sys, tempfile, unittest, wave, struct, math, json, shutil
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import sape_core as c
from mcx8000 import MCX8000Exporter, NativeExportUnavailable

def tone(path,freq=440):
    with wave.open(str(path),'wb') as w:
        w.setnchannels(2);w.setsampwidth(2);w.setframerate(44100)
        w.writeframes(b''.join(struct.pack('<hh',v,v) for v in (int(1000*math.sin(2*math.pi*freq*i/44100)) for i in range(4410))))
class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.dbfile=self.root/'test.sqlite';c.init(self.dbfile);self.db=c.connect(self.dbfile)
        self.src=self.root/'src';self.src.mkdir();self.dst=self.root/'dst';self.dst.mkdir()
        tone(self.src/'one.wav');tone(self.src/'two.wav',880)
    def tearDown(self):self.db.close();self.temp.cleanup()
    def playlist(self,ids,name='Set'):
        pid=self.db.execute('INSERT INTO playlists(name) VALUES(?)',(name,)).lastrowid;c.add_entries(self.db,pid,ids);self.db.commit();return pid
    def test_flow(self):
        r=c.import_paths(self.db,[self.src]);self.assertEqual(r['added'],2)
        shutil.copy2(self.src/'one.wav',self.src/'dupe.wav');r2=c.import_paths(self.db,[self.src]);self.assertEqual(r2['duplicates'],3)
        pid=self.playlist(r['ids']);p2=self.playlist([r['ids'][0]],'Other')
        self.assertEqual(len(c.playlist_tracks(self.db,pid)),2)
        sentinel=self.dst/'DENONDJ2';sentinel.mkdir();(sentinel/'keep').write_text('unchanged')
        first=c.portable_export(self.db,self.dst,[pid,p2]);self.assertEqual(first['copied'],2);self.assertFalse(first['native'])
        second=c.portable_export(self.db,self.dst,[pid,p2]);self.assertEqual(second['skipped'],2)
        self.assertEqual((sentinel/'keep').read_text(),'unchanged')
        for m3u in (self.dst/'SAPE_EXPORT'/'Playlists').glob('*.m3u8'):
            for x in m3u.read_text().splitlines():
                if not x.startswith('#'):self.assertTrue((m3u.parent/x).is_file())
        self.assertEqual(len(list((self.dst/'SAPE_EXPORT'/'Music').iterdir())),2)
    def test_smart(self):
        r=c.import_paths(self.db,[self.src]);self.db.execute('UPDATE tracks SET bpm=145,energy=4 WHERE id=?',(r['ids'][0],));pid=self.db.execute('INSERT INTO playlists(name,smart) VALUES(?,?)',('Fast',json.dumps({'bpm_min':140,'energy_min':3}))).lastrowid
        self.assertEqual(len(c.playlist_tracks(self.db,pid)),1)
    def test_missing_and_changed(self):
        r=c.import_paths(self.db,[self.src]);pid=self.playlist(r['ids'])
        (self.src/'one.wav').unlink()
        with self.assertRaises(ValueError):c.portable_export(self.db,self.dst,[pid])
        tone(self.src/'one.wav',110)
        with self.assertRaises(ValueError):c.portable_export(self.db,self.dst,[pid])
    def test_legacy_export(self):
        r=c.import_paths(self.db,[self.src]);pid=self.playlist(r['ids'])
        root=self.dst/'CRATE_EXPORT';root.mkdir()
        (root/'.crate-export.json').write_text(json.dumps({'format':1,'tracks':{},'playlists':{}}))
        out=c.portable_export(self.db,self.dst,[pid])
        self.assertEqual(Path(out['path']),root.resolve())  # macOS: /var -> /private/var
        self.assertFalse((self.dst/'SAPE_EXPORT').exists())
    def test_migration(self):
        from app import migrate_library
        r=c.import_paths(self.db,[self.src]);new=self.root/'sape.sqlite3'
        self.assertTrue(migrate_library(new,self.dbfile))
        with c.connect(new) as migrated:self.assertEqual(migrated.execute('SELECT COUNT(*) FROM tracks').fetchone()[0],2)
        self.assertFalse(migrate_library(new,self.dbfile))
        self.assertTrue(self.dbfile.exists())
    @unittest.skipUnless(shutil.which('ffprobe'),'ffprobe fehlt')
    def test_bitrate_migration_and_fill(self):
        ids=c.import_paths(self.db,[self.src])['ids']
        self.assertEqual(self.db.execute('SELECT bitrate FROM tracks WHERE id=?',(ids[0],)).fetchone()[0],1411200)
        # a 0.4 library has no bitrate column: init adds it, the background fill probes the files
        self.db.execute('ALTER TABLE tracks DROP COLUMN bitrate');self.db.commit()
        c.init(self.dbfile);self.assertEqual(c.needs_bitrates(self.db),2)
        self.assertEqual(c.fill_bitrates(self.db),{'probed':2});self.assertEqual(c.needs_bitrates(self.db),0)
        t=c.decorate(self.db.execute(c.TRACK_LIST+' WHERE t.id=?',(ids[0],)).fetchone())
        self.assertEqual(c.quality(t)[0],'WAV 16/44.1');self.assertEqual(c.compatibility(t),'ok')
        self.assertIn('unverändert',c.compat_reason(t))
    def test_native_guard(self):
        with self.assertRaises(NativeExportUnavailable):MCX8000Exporter().export()
    def test_unknown_export_folder(self):
        r=c.import_paths(self.db,[self.src]);pid=self.playlist(r['ids']);root=self.dst/'SAPE_EXPORT';root.mkdir();(root/'existing').write_text('x')
        with self.assertRaises(ValueError):c.portable_export(self.db,self.dst,[pid])
        self.assertEqual((root/'existing').read_text(),'x')
if __name__=='__main__':unittest.main()
