import contextlib, sys, tempfile, unittest, wave, struct, math, json, shutil
from unittest import mock
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import sape_core as c
from mcx8000 import MCX8000Exporter, read_legacy_library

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
    def test_hot_cues(self):
        a,b=c.import_paths(self.db,[self.src])['ids']
        self.assertEqual(c.hot_cues(self.db,a),{})
        c.set_hot_cue(self.db,a,1,12.5);c.set_hot_cue(self.db,a,8,0.0);c.set_hot_cue(self.db,a,1,13.25)   # setting again replaces
        self.assertEqual(c.hot_cues(self.db,a),{1:13.25,8:0.0});self.assertEqual(c.hot_cues(self.db,b),{})
        for slot,pos in ((0,1.0),(9,1.0),(2,-1.0),(2,float('nan'))):
            with self.assertRaises(ValueError): c.set_hot_cue(self.db,a,slot,pos)
        c.delete_hot_cue(self.db,a,8);self.assertEqual(c.hot_cues(self.db,a),{1:13.25})
        self.db.execute('DELETE FROM tracks WHERE id=?',(a,));self.db.commit()
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM hot_cues').fetchone()[0],0)
    def test_manual_cue_and_loop(self):
        a,b=c.import_paths(self.db,[self.src])['ids']
        cue=lambda tid:self.db.execute('SELECT cue FROM tracks WHERE id=?',(tid,)).fetchone()[0]
        self.assertIsNone(cue(a))                      # NULL: the automatic cue of the analysis
        c.set_cue(self.db,a,1.23456);self.assertEqual(cue(a),1.2346);self.assertIsNone(cue(b))
        c.set_cue(self.db,a,None);self.assertIsNone(cue(a))
        for bad in (-1.0,float('inf')):
            with self.assertRaises(ValueError): c.set_cue(self.db,a,bad)
        self.assertIsNone(c.track_loop(self.db,a))
        c.set_loop(self.db,a,1.1,3.1,4);c.set_loop(self.db,a,1.1,5.1,8)   # one loop per track: replaced
        self.assertEqual(c.track_loop(self.db,a),{'start':1.1,'end':5.1,'beats':8})
        with self.assertRaises(ValueError): c.set_loop(self.db,a,2.0,2.0)
        c.delete_loop(self.db,a);self.assertIsNone(c.track_loop(self.db,a))
        c.set_loop(self.db,b,0.5,1.0,4);self.db.execute('DELETE FROM tracks WHERE id=?',(b,));self.db.commit()
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM loops').fetchone()[0],0)
    def test_cue_column_is_added_to_old_libraries(self):
        old=self.root/'old.sqlite'
        with contextlib.closing(c.connect(old)) as db:
            db.execute('CREATE TABLE tracks(id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, fingerprint TEXT NOT NULL, title TEXT NOT NULL, added TEXT NOT NULL)')
            db.execute("INSERT INTO tracks(path,fingerprint,title,added) VALUES('/x.wav','f','X','2026-01-01')");db.commit()
        c.init(old)
        with contextlib.closing(c.connect(old)) as db:
            self.assertEqual(dict(db.execute('SELECT title,cue FROM tracks').fetchone()),{'title':'X','cue':None})
    def test_playlist_tree(self):
        a,b=c.import_paths(self.db,[self.src])['ids']
        techno=c.create_playlist(self.db,'Techno');raw=c.create_playlist(self.db,'Raw',techno);bounce=c.create_playlist(self.db,'Bounce',techno)
        rock=c.create_playlist(self.db,'Rock')
        c.add_entries(self.db,raw,[a]);c.add_entries(self.db,bounce,[b,a]);self.db.commit()
        ids=lambda pid,deep=True:[t['id'] for t in c.playlist_tracks(self.db,pid,deep)]
        self.assertEqual(ids(techno,False),[])
        self.assertEqual(ids(techno),[b,a])          # tree order: Bounce before Raw, each track once
        self.assertEqual(c.playlist_path(self.db,raw),['Techno','Raw'])
        self.assertEqual(c.playlist_descendants(self.db,techno),[bounce,raw])
        for target in (techno,raw):                  # not into itself or below itself
            with self.assertRaises(ValueError): c.move_playlist(self.db,techno,target)
        smart=c.create_playlist(self.db,'Fast',smart={'bpm_min':140})
        with self.assertRaises(ValueError): c.move_playlist(self.db,rock,smart)
        c.move_playlist(self.db,raw,rock);self.assertEqual((ids(techno),ids(rock)),([b,a],[a]))
        c.move_playlist(self.db,raw,None);self.assertEqual(c.playlist_path(self.db,raw),['Raw'])
        c.delete_playlist(self.db,techno)            # deletes Bounce with it, tracks stay
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM playlists WHERE id=?',(bounce,)).fetchone()[0],0)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM tracks').fetchone()[0],2)
    def test_playlists_from_folders(self):
        music=self.root/'Music'
        for rel,f in (('Techno/Raw/x.wav',300),('Techno/Raw/EP/y.wav',310),('Techno/Bounce/z.wav',320),('Rock/r.wav',330),('loose.wav',340)):
            (music/rel).parent.mkdir(parents=True,exist_ok=True);tone(music/rel,f)
        ids=c.import_paths(self.db,[music,self.src])['ids'];self.assertEqual(len(ids),7)
        r=c.playlists_from_folders(self.db,music,depth=2)
        self.assertEqual((r['created'],r['added']),(5,5))     # Music, Techno, Raw, Bounce, Rock; src tracks are outside
        tree={tuple(c.playlist_path(self.db,p['id'])):[Path(t['path']).name for t in c.playlist_tracks(self.db,p['id'])]
              for p in self.db.execute('SELECT id FROM playlists')}
        self.assertEqual(tree,{('Music',):['loose.wav'],('Music','Rock'):['r.wav'],('Music','Techno'):[],
                               ('Music','Techno','Bounce'):['z.wav'],('Music','Techno','Raw'):['y.wav','x.wav']})   # by path: EP/y before x
        self.assertEqual(len(c.playlist_tracks(self.db,r['playlist'],deep=True)),5)
        again=c.playlists_from_folders(self.db,music,depth=2)   # nothing new: no duplicates
        self.assertEqual((again['created'],again['added'],again['playlist']),(0,0,r['playlist']))
        with self.assertRaises(ValueError): c.playlists_from_folders(self.db,self.root/'nope')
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
        with contextlib.closing(c.connect(new)) as migrated:self.assertEqual(migrated.execute('SELECT COUNT(*) FROM tracks').fetchone()[0],2)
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
        self.assertEqual(c.quality(t)[0],'WAV 16/44.1')
        self.assertTrue(c.playable(t));self.assertEqual(c.compatibility(t),'ok')   # WAV 16/44.1 is copied as it is
        self.assertIn('unverändert',c.compat_reason(t))
    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe') and c.mp3_encoder(),'FFmpeg mit libmp3lame fehlt')
    def test_export_formats(self):
        # lossless sources → plain WAV, lossy ones → MP3 320, WAV 16/44.1 and MP3 44.1 stereo stay as they are
        import subprocess, numpy as np
        src=self.root/'conv';src.mkdir()
        def make(name,*args,inp=None): subprocess.run(['ffmpeg','-v','error','-y',*(inp or ['-i',str(self.src/'one.wav')]),*args,str(src/name)],check=True)
        noise=['-f','lavfi','-i','anoisesrc=d=2:c=pink:r=44100:a=0.4:seed=7']
        make('mono48.flac','-ar','48000','-ac','1')
        make('hires.flac','-ar','96000','-c:a','flac','-sample_fmt','s32','-bits_per_raw_sample','24')
        make('cd.flac','-ac','2','-sample_fmt','s16','-metadata','title=CD',inp=noise)
        make('cd.aiff','-ac','2','-c:a','pcm_s16be',inp=noise)
        make('cd.wav','-ac','2','-c:a','pcm_s16le',inp=noise)
        make('lossy48.mp3','-ar','48000','-c:a','libmp3lame','-b:a','192k')
        make('mono.mp3','-ac','1','-c:a','libmp3lame','-b:a','192k','-metadata','title=Mono',inp=noise)
        make('ok.mp3','-ar','44100','-ac','2','-c:a','libmp3lame','-b:a','128k')
        ids=c.import_paths(self.db,[src])['ids'];pid=self.playlist(ids)
        tracks={Path(t['path']).name:t for t in (c.decorate(r) for r in self.db.execute(c.TRACK_LIST))}
        kinds={n:(c.conversion(t) or {'kind':'copy'})['kind'] for n,t in tracks.items()}
        self.assertEqual(kinds,{'mono48.flac':'wav','hires.flac':'wav','cd.flac':'wav','cd.aiff':'wav','cd.wav':'copy',
                                'lossy48.mp3':'mp3','mono.mp3':'mp3','ok.mp3':'copy'})
        _,plan,_,_=c.export_plan(self.db,[pid],True);self.assertEqual(c.conversion_counts(plan),{'wav':4,'mp3':2,'copy':2})
        r=c.portable_export(self.db,self.dst,[pid],convert=True);self.assertEqual((r['converted'],r['copied']),(6,2))
        music=self.dst/'SAPE_EXPORT'/'Music';outs=sorted(music.iterdir())
        self.assertEqual(sorted(p.suffix for p in outs),['.mp3']*3+['.wav']*5)
        pcm=lambda f:np.frombuffer(subprocess.run(['ffmpeg','-v','error','-i',str(f),'-map','0:a:0','-ac','1','-f','f32le','-'],capture_output=True).stdout,np.float32)
        md5=lambda f:subprocess.run(['ffmpeg','-v','error','-i',str(f),'-map','0:a:0','-f','md5','-'],capture_output=True,text=True).stdout
        probe=lambda f:json.loads(subprocess.run(['ffprobe','-v','error','-show_entries','stream=codec_name,sample_rate,channels,bit_rate:format_tags=title',
                                                  '-of','json',str(f)],capture_output=True,text=True).stdout)
        for p in outs:
            if '_441' not in p.name: continue
            if p.suffix=='.wav':
                # canonical WAV: RIFF/WAVE, 16-byte fmt with PCM tag 1, stereo, 44100 Hz, 16 bit, data right after
                h=p.read_bytes()[:44]
                self.assertEqual((h[:4],h[8:16],h[36:40]),(b'RIFF',b'WAVEfmt ',b'data'))
                self.assertEqual(struct.unpack('<IHHIIHH',h[16:36]),(16,1,2,44100,44100*4,4,16))
                self.assertEqual(struct.unpack('<I',h[40:44])[0],p.stat().st_size-44)
            else:
                s0=probe(p)['streams'][0]
                self.assertEqual((s0['codec_name'],s0['sample_rate'],s0['channels'],s0['bit_rate']),('mp3','44100',2,'320000'))
                head=p.read_bytes()[:4096];i=head.index(b'Info')
                self.assertEqual(head[i+120:i+129],b'LAME3.100')   # LAME header after Info, frames and size fields
                d=head[i+141:i+144];self.assertEqual((d[0]<<4)|(d[1]>>4),576)   # encoder delay
        # 16/44.1 lossless sources stay bit-identical
        same=[p for p in outs if p.suffix=='.wav' and '_441' in p.name and md5(p)==md5(src/'cd.wav')]
        self.assertEqual(len(same),2)   # from cd.flac and cd.aiff
        # the MP3 of a 44.1 kHz source decodes to exactly its samples: beat grid and cues stay sample-exact
        mono=next(p for p in outs if p.suffix=='.mp3' and probe(p)['format'].get('tags',{}).get('title')=='Mono')
        a,b=pcm(src/'mono.mp3'),pcm(mono);self.assertEqual(len(a),len(b))
        lag=max(range(-1200,1201),key=lambda k:float(np.dot(a[1200:-1200],b[1200+k:len(b)-1200+k])));self.assertEqual(lag,0)
        self.assertTrue(all(p.is_file() for p in src.iterdir()))   # originals untouched
        self.assertEqual(c.portable_export(self.db,self.dst,[pid],convert=True)['skipped'],8)
    @unittest.skipUnless(shutil.which('ffmpeg') and c.mp3_encoder(),'FFmpeg mit libmp3lame fehlt')
    def test_conversion_needs_mp3_encoder_only_for_mp3(self):
        import subprocess
        src=self.root/'lossy';src.mkdir()
        subprocess.run(['ffmpeg','-v','error','-y','-i',str(self.src/'one.wav'),'-ac','1','-c:a','libmp3lame',str(src/'mono.mp3')],check=True)
        lossy=self.playlist(c.import_paths(self.db,[src])['ids'],'Lossy')
        with mock.patch.object(c,'mp3_encoder',return_value=False):
            with self.assertRaisesRegex(ValueError,'libmp3lame'): c.portable_export(self.db,self.dst,[lossy],convert=True)
            r=c.import_paths(self.db,[self.src]);pid=self.playlist(r['ids'])   # WAVs need no MP3 encoder
            self.assertEqual(c.portable_export(self.db,self.dst,[pid],convert=True)['copied'],len(r['ids']))
    def test_native_export(self):
        r=c.import_paths(self.db,[self.src]);pid=self.playlist(r['ids'])
        self.assertTrue(MCX8000Exporter.available)
        out=MCX8000Exporter().export(self.db,self.dst,[pid])
        self.assertTrue(out['native'])
        self.assertTrue((self.dst/'DENONDJ2'/'egiWork'/'0.egi').is_file())
        lib=read_legacy_library(self.dst)
        self.assertEqual(len(lib['tracks']),2)
        self.assertEqual([(p['name'],len(p['track_ids'])) for p in lib['playlists']],[('Set',2)])
    def test_portable_export_removes_appledouble(self):
        r=c.import_paths(self.db,[self.src]);pid=self.playlist(r['ids'])
        root=Path(c.portable_export(self.db,self.dst,[pid])['path'])
        playlist=next((root/'Playlists').glob('*.m3u8'))
        junk=[root.parent/'._SAPE_EXPORT',playlist.with_name('._'+playlist.name)]
        for p in junk:p.write_bytes(c.APPLEDOUBLE_MAGIC+bytes(60))
        keep=root/'Music'/'._mine.txt';keep.write_bytes(b'not appledouble')
        c.portable_export(self.db,self.dst,[pid])
        self.assertEqual([p for p in junk if p.exists()],[])
        self.assertEqual(keep.read_bytes(),b'not appledouble')
    def test_eject_command(self):
        # Only builds the command; nothing is ejected here.
        self.assertIsNone(c.eject_command(self.dst))        # a plain folder is no drive
        self.assertIsNone(c.eject_command('/'))             # never the system disk
        self.assertIsNone(c.eject_command(self.root/'missing'))
        mount=next((p for p in ('/System/Volumes/Data','/boot','/home') if Path(p).is_dir() and not Path(p).is_symlink()
                    and __import__('os').path.ismount(p)),None)
        if mount and sys.platform=='darwin': self.assertEqual(c.eject_command(mount),['/usr/sbin/diskutil','eject',mount])
        elif mount: self.assertEqual(c.eject_command(mount)[-1],mount)
        vols=[{'path':str(self.dst)}]
        self.assertEqual(c.volume_for(self.dst/'a'/'b.wav',vols),str(self.dst))
        self.assertIsNone(c.volume_for(str(self.dst)+'x',vols))
    def test_unknown_export_folder(self):
        r=c.import_paths(self.db,[self.src]);pid=self.playlist(r['ids']);root=self.dst/'SAPE_EXPORT';root.mkdir();(root/'existing').write_text('x')
        with self.assertRaises(ValueError):c.portable_export(self.db,self.dst,[pid])
        self.assertEqual((root/'existing').read_text(),'x')
if __name__=='__main__':unittest.main()
