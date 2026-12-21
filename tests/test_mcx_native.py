"""Tests for the native DENONDJ2 exporter (no Engine Prime required)."""
import array, math, os, shutil, struct, sys, tempfile, unittest, wave, zlib
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sape_core as c
import sape_analysis as an
import mcx8000 as m
import sape_mcx_export as native


def write_tone(path, seconds=1.0, rate=44100, channels=2, freq=220):
    frames = int(seconds * rate)
    samples = array.array('h', (int(4000 * math.sin(2 * math.pi * freq * i / rate)) for i in range(frames)))
    if channels == 2:
        samples = array.array('h', (v for value in samples for v in (value, value)))
    with wave.open(str(path), 'wb') as handle:
        handle.setnchannels(channels); handle.setsampwidth(2); handle.setframerate(rate)
        handle.writeframes(samples.tobytes())


def copy_reference_tree(src, dst):
    try:
        shutil.copytree(src, dst, copy_function=os.link)
    except OSError:
        shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(src, dst)


@unittest.skipUnless(os.environ.get('SAPE_MCX_REF_BIG') and Path(os.environ['SAPE_MCX_REF_BIG']).is_dir(),
                     'SAPE_MCX_REF_BIG fehlt')
class BigMergeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.target = self.root / 'target'
        copy_reference_tree(os.environ['SAPE_MCX_REF_BIG'], self.target)
        self.dbpath = self.root / 'library.sqlite'; c.init(self.dbpath); self.db = c.connect(self.dbpath)
        source = self.root / 'music'; source.mkdir()
        write_tone(source / 'new.wav', 1.0, freq=550)
        self.ids = c.import_paths(self.db, [source])['ids']
        c.edit_track(self.db, self.ids[0], {'title': 'Brand New', 'artist': 'New Artist',
                                            'album': 'New Album', 'bpm': 128.0})
        self.pid = c.create_playlist(self.db, 'NewList'); c.add_entries(self.db, self.pid, self.ids)
        self.db.commit()

    def tearDown(self):
        self.db.close(); self.temp.cleanup()

    def test_merge_into_large_reference(self):
        before = m.read_legacy_library(self.target)
        before_by_path = {track['path']: track for track in before['tracks']}
        before_titles = {track['legacy_id']: track['path'] for track in before['tracks']}
        before_playlists = {playlist['name']: [before_titles[i] for i in playlist['track_ids']]
                            for playlist in before['playlists']}
        result = native.export_native(self.db, self.target, [self.pid], merge=True)
        self.assertEqual((result['tracks'], result['existing_tracks'], result['added'],
                          result['already_present'], result['playlists']),
                         (617, 616, 1, 0, len(before['playlists']) + 1))
        after = m.read_legacy_library(self.target)
        after_by_path = {track['path']: track for track in after['tracks']}
        self.assertEqual(len(after_by_path), 617)
        for path, old in before_by_path.items():
            new = after_by_path[path]
            for field in ('title', 'artist', 'album', 'genre', 'comment', 'key', 'label',
                          'bpm_bucket', 'pbc', 'ryr', 'date_added', 'duration', 'play_order',
                          'btr', 'memo_value', 'isfile', 'memo_id', 'path'):
                self.assertEqual(new[field], old[field], (path, field))
        after_titles = {track['legacy_id']: track['path'] for track in after['tracks']}
        after_playlists = {playlist['name']: [after_titles[i] for i in playlist['track_ids']]
                           for playlist in after['playlists']}
        for name, order in before_playlists.items():
            self.assertEqual(after_playlists[name], order)
        self.assertEqual(len(after_playlists['NewList']), 1)


class NativeExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self._trash_was = os.environ.get('SAPE_TRASH_DIR')
        os.environ['SAPE_TRASH_DIR'] = str(self.root / 'trash')
        self.dbpath = self.root / 'library.sqlite'; c.init(self.dbpath); self.db = c.connect(self.dbpath)
        self.music = self.root / 'music'; self.music.mkdir()
        write_tone(self.music / 'b.wav', 1.0, freq=330)
        write_tone(self.music / 'a.wav', 1.0, freq=220)
        imported = c.import_paths(self.db, [self.music])
        self.assertEqual(imported['added'], 2)
        self.rows = [dict(r) for r in self.db.execute('SELECT * FROM tracks ORDER BY id')]
        # Deliberately create article/case collisions and different catalog folders.
        a, b = self.rows
        c.edit_track(self.db, a['id'], {'title': 'Same Title', 'artist': 'The Artist', 'album': 'Album',
                                        'genre': 'Rock', 'musical_key': '8A', 'bpm': 120.0})
        c.edit_track(self.db, b['id'], {'title': 'same title', 'artist': 'Artist', 'album': 'Album',
                                        'genre': 'Rock', 'musical_key': '8A', 'bpm': 125.0})
        self.tracks = {r['title']: dict(r) for r in self.db.execute('SELECT * FROM tracks')}
        # A fresh analysis for the 120 BPM track; the other track falls back to its tag BPM.
        t = dict(self.db.execute('SELECT * FROM tracks WHERE title=?', ('Same Title',)).fetchone())
        overview = bytes((i * 7) & 0xFF for i in range(3072))
        self.db.execute(
            'INSERT OR REPLACE INTO analysis(track_id,version,fingerprint,analyzed,bpm,bpm_confidence,grid_start,'
            'key_index,key_confidence,lufs,peak_db,first_sound,cue,duration,overview,detail,detail_fps) '
            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (t['id'], an.VERSION, t['fingerprint'], '2026-01-01T00:00:00+00:00', 120.0, 1.0, 0.1, 21, 1.0,
             -10.0, -3.0, 0.0, 0.1, 1.0, overview, zlib.compress(b''), 50.0))
        self.pid = c.create_playlist(self.db, 'Set'); self.empty = c.create_playlist(self.db, 'Leer')
        self.db.execute('INSERT INTO entries(playlist_id,track_id,position) VALUES(?,?,?)', (self.pid, t['id'], 0))
        other = next(r['id'] for r in self.db.execute('SELECT id FROM tracks') if r['id'] != t['id'])
        self.db.execute('INSERT INTO entries(playlist_id,track_id,position) VALUES(?,?,?)', (self.pid, other, 1))
        self.db.commit()
        self.dest = self.root / 'target'; self.dest.mkdir()

    def tearDown(self):
        self.db.close(); self.temp.cleanup()
        if self._trash_was is None:
            os.environ.pop('SAPE_TRASH_DIR', None)
        else:
            os.environ['SAPE_TRASH_DIR'] = self._trash_was

    def test_native_export_roundtrip_and_grouping(self):
        result = native.export_native(self.db, self.dest, [self.pid, self.empty])
        self.assertTrue(result['native'])
        self.assertEqual(result['tracks'], 2)
        self.assertEqual(result['playlists'], 2)
        self.assertEqual(result['egi_pages']['0.egi'], 4)
        self.assertEqual(result['egi_pages']['2.egi'], 115)
        self.assertFalse((self.dest / 'DENONDJ2' / 'egiWork' / '4.egi').exists())
        self.assertTrue((self.dest / 'DENONDJ2' / '.PLAYLIST' / 'Set.dpl').is_file())
        self.assertTrue((self.dest / 'DENONDJ2' / '.PLAYLIST' / 'Leer.dpl').is_file())
        self.assertFalse((self.dest / 'DENONDJ2' / '.PLAYLIST' / 'other.dpl').exists())

        lib = m.read_legacy_library(self.dest)
        self.assertEqual(len(lib['tracks']), 2)
        self.assertEqual([(p['name'], p['track_ids']) for p in lib['playlists']],
                         [('Leer', []), ('Set', [2, 1])])
        by_title = {t['title']: t for t in lib['tracks']}
        self.assertEqual(by_title['Same Title']['artist'], 'The Artist')
        self.assertEqual(by_title['same title']['artist'], 'Artist')

        # *_SRT groups article and case variants; *_UNQ_SRT keeps the raw values apart.
        art_srt = lib['sorts']['ART_SRT']; art_unq = lib['sorts']['ART_UNQ_SRT']
        self.assertEqual((len(art_srt), art_srt[0]['key'], art_srt[0]['ids']), (1, 'Artist', [1, 2]))
        self.assertEqual([r['key'] for r in art_unq], ['Artist', 'The Artist'])
        ttl_srt = lib['sorts']['TTL_SRT']; ttl_unq = lib['sorts']['TTL_UNQ_SRT']
        self.assertEqual((len(ttl_srt), ttl_srt[0]['ids']), (1, [1, 2]))
        self.assertEqual([r['key'] for r in ttl_unq], ['Same Title', 'same title'])

        self.assertEqual(lib['tracks'][0]['performance']['beat']['bpm'], 125.0)
        perf = next(t['performance'] for t in lib['tracks'] if t['title'] == 'Same Title')
        self.assertEqual(perf['beat']['bpm'], 120.0)
        self.assertEqual(perf['cue'], 90)
        self.assertEqual(len(perf['wave']), 1024)
        self.assertEqual(len(perf['wvcl']), 3072)
        self.assertTrue(perf['beat']['ticks'])
        self.assertEqual(lib['tracks'][0]['duration'], 1)
        self.assertEqual([(r['value'], r['ids']) for r in lib['tables']['BPM_TBL']],
                         [(121, [2]), (126, [1])])

    def test_existing_library_needs_replace(self):
        native.export_native(self.db, self.dest, [self.pid])
        marker = self.dest / 'DENONDJ2' / 'old-marker'; marker.write_text('x')
        with self.assertRaises(ValueError):
            native.export_native(self.db, self.dest, [self.pid])
        self.assertTrue(marker.is_file())
        result = native.export_native(self.db, self.dest, [self.pid], replace=True)
        self.assertTrue(result['replaced'])
        self.assertFalse(marker.exists())
        self.assertTrue(result['old_library_in_trash'])
        retired = Path(result['old_library'])
        self.assertTrue(retired.is_relative_to(self.root / 'trash'))
        self.assertTrue((retired / 'old-marker').is_file())
        self.assertEqual(len(m.read_legacy_library(self.dest)['tracks']), 2)

    def test_appledouble_files_are_ignored_and_removed(self):
        # On FAT32 macOS writes "._name" AppleDouble files next to every file
        # (com.apple.provenance). They broke the stick view and merge exports.
        native.export_native(self.db, self.dest, [self.pid])
        library = self.dest / 'DENONDJ2'
        appledouble = c.APPLEDOUBLE_MAGIC + bytes(4092)
        planted = [self.dest / '._DENONDJ2', library / '.PLAYLIST' / '._Set.dpl',
                   library / 'egiWork' / '._0.egi', library / '._DDJ_MUSIC']
        for path in planted:
            path.write_bytes(appledouble)
        foreign = library / 'DDJ_MUSIC' / '._not-appledouble.txt'
        foreign.write_bytes(b'keep me')

        lib = m.read_legacy_library(self.dest)
        self.assertEqual([p['name'] for p in lib['playlists']], ['Set'])
        self.assertEqual(len(lib['playlists'][0]['track_ids']), 2)

        result = native.export_native(self.db, self.dest, [self.pid], merge=True)
        self.assertEqual(result['playlists'], 1)
        self.assertEqual([p for p in planted if p.exists()], [])
        self.assertEqual(foreign.read_bytes(), b'keep me')
        self.assertEqual([p['name'] for p in m.read_legacy_library(self.dest)['playlists']], ['Set'])

    def test_merge_adds_tracks_and_playlists(self):
        native.export_native(self.db, self.dest, [self.pid])
        before = m.read_legacy_library(self.dest)
        before_tracks = {track['title']: track for track in before['tracks']}
        existing_audio = Path(before_tracks['Same Title']['full_path'])
        existing_mmp = m.memo_path(existing_audio)
        audio_before = existing_audio.read_bytes()
        mmp_before = existing_mmp.read_bytes()

        # Add a third local track and append it to the existing local Set
        # playlist; also create a new playlist containing the new and a
        # duplicate track.
        write_tone(self.music / 'c.wav', 1.0, freq=440)
        c.import_paths(self.db, [self.music])
        added_id = self.db.execute("SELECT id FROM tracks WHERE path LIKE '%/c.wav'").fetchone()[0]
        c.edit_track(self.db, added_id, {'title': 'Added Song', 'artist': 'New Artist',
                                         'album': 'New Album', 'genre': 'Rock',
                                         'musical_key': '9A', 'bpm': 128.0})
        other_id = self.db.execute("SELECT id FROM tracks WHERE title='same title'").fetchone()[0]
        c.add_entries(self.db, self.pid, [added_id])
        extra = c.create_playlist(self.db, 'Zusatz')
        c.add_entries(self.db, extra, [added_id, other_id])
        self.db.commit()

        result = native.export_native(self.db, self.dest, [self.pid, extra], merge=True)
        self.assertEqual((result['tracks'], result['added'], result['existing_tracks'],
                          result['already_present'], result['playlists']), (3, 1, 2, 2, 2))
        self.assertEqual((result['copied'], result['converted'], result['replaced']), (1, 0, False))
        self.assertFalse(result['old_library_in_trash'])
        self.assertFalse(list(self.dest.glob('.DENONDJ2-sape-old-*')))
        self.assertTrue(existing_audio.is_file())
        self.assertEqual(existing_audio.read_bytes(), audio_before)
        self.assertEqual(existing_mmp.read_bytes(), mmp_before)

        after = m.read_legacy_library(self.dest)
        self.assertEqual(sorted(track['title'] for track in after['tracks']),
                         ['Added Song', 'Same Title', 'same title'])
        by_title = {track['title']: track for track in after['tracks']}
        for title in ('Same Title', 'same title'):
            for field in ('title', 'artist', 'album', 'genre', 'key', 'comment', 'label',
                          'bpm_bucket', 'pbc', 'ryr', 'date_added', 'duration',
                          'play_order', 'btr', 'memo_value', 'isfile', 'path'):
                self.assertEqual(by_title[title][field], before_tracks[title][field], (title, field))
        self.assertEqual(by_title['Added Song']['artist'], 'New Artist')
        self.assertEqual(by_title['Added Song']['album'], 'New Album')
        self.assertEqual(by_title['Added Song']['bpm_bucket'], 129)

        playlists = {playlist['name']: playlist['track_ids'] for playlist in after['playlists']}
        self.assertEqual(set(playlists), {'Set', 'Zusatz'})
        titles_by_id = {track['legacy_id']: track['title'] for track in after['tracks']}
        self.assertEqual([titles_by_id[i] for i in playlists['Set']],
                         ['Same Title', 'same title', 'Added Song'])
        self.assertEqual([titles_by_id[i] for i in playlists['Zusatz']],
                         ['Added Song', 'same title'])

    def test_merge_avoids_file_name_collisions(self):
        native.export_native(self.db, self.dest, [self.pid])
        old_library = m.read_legacy_library(self.dest)
        old_track = next(track for track in old_library['tracks'] if track['title'] == 'Same Title')
        old_audio = Path(old_track['full_path'])
        old_bytes = old_audio.read_bytes()
        extra = self.music / 'other'; extra.mkdir()
        write_tone(extra / 'a.wav', 1.0, freq=660)
        c.import_paths(self.db, [extra])
        added_id = self.db.execute("SELECT id FROM tracks WHERE path LIKE '%/other/a.wav'").fetchone()[0]
        c.edit_track(self.db, added_id, {'title': 'Collision Song', 'artist': 'The Artist',
                                         'album': 'Album', 'genre': 'Rock', 'bpm': 127.0})
        collision = c.create_playlist(self.db, 'Collision')
        c.add_entries(self.db, collision, [added_id]); self.db.commit()

        result = native.export_native(self.db, self.dest, [collision], merge=True)
        self.assertEqual((result['tracks'], result['added'], result['existing_tracks'],
                          result['already_present'], result['copied']), (3, 1, 2, 0, 1))
        after = m.read_legacy_library(self.dest)
        paths = {track['title']: track['path'] for track in after['tracks']}
        self.assertEqual(paths['Same Title'], old_track['path'])
        self.assertNotEqual(paths['Collision Song'], old_track['path'])
        self.assertNotEqual(Path(paths['Collision Song']).name, Path(old_track['path']).name)
        self.assertEqual(old_audio.read_bytes(), old_bytes)

    def test_date_added_is_local_calendar_date(self):
        from datetime import datetime, timezone
        moment = datetime(2026, 12, 15, 23, 30, tzinfo=timezone.utc)
        local = moment.astimezone().date()
        packed = native._packed_date(moment.isoformat())
        self.assertEqual(packed, m.packed_date(local))
        self.assertEqual(m._date_from_packed(packed), local.isoformat())

    def test_merge_flag_on_empty_target_creates_library(self):
        result = native.export_native(self.db, self.dest, [self.pid], merge=True)
        self.assertEqual((result['tracks'], result['copied'], result['replaced']), (2, 2, False))
        self.assertTrue((self.dest / 'DENONDJ2' / 'egiWork' / '0.egi').is_file())
        self.assertFalse(result['old_library_in_trash'])
        self.assertNotIn('existing_tracks', result)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe') and c.mp3_encoder(), 'FFmpeg mit libmp3lame fehlt')
    def test_conversion_targets_and_memo_names(self):
        # Lossless → WAV, lossy → MP3. The MCX8000 reads the analysis of a WAV from <stem>.mwv and of an
        # MP3 from <stem>.mmp (Engine Prime does the same); with the wrong name it draws the waveform live.
        import subprocess
        src = self.root / 'mixed'; src.mkdir()
        write_tone(src / 'mono48.wav', 1.0, 48000, 1)
        write_tone(src / 'cd.wav', 1.0, 44100, 2, freq=440)   # 220 Hz would be a.wav again
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(src / 'cd.wav'), '-ac', '1', '-c:a', 'libmp3lame',
                        str(src / 'lossy.mp3')], check=True)
        ids = c.import_paths(self.db, [src])['ids']
        for tid in ids:
            c.edit_track(self.db, tid, {'bpm': 120.0})   # a BPM is enough for a memo
        pid = c.create_playlist(self.db, 'Convert'); c.add_entries(self.db, pid, ids); self.db.commit()
        result = native.export_native(self.db, self.dest, [pid], convert=True)
        self.assertEqual((result['converted'], result['copied']), (2, 1))
        lib = m.read_legacy_library(self.dest)
        by_title = {t['title']: t for t in lib['tracks']}
        for title, audio, memo in (('mono48', '.wav', '.mwv'), ('cd', '.wav', '.mwv'), ('lossy', '.mp3', '.mmp')):
            track = by_title[title]
            full = self.dest / track['path']
            self.assertEqual(full.suffix, audio, track['path'])
            self.assertTrue(full.is_file())
            self.assertEqual(m.memo_path(full).suffix, memo)
            self.assertTrue(m.memo_path(full).is_file())
            self.assertEqual(sorted(p.suffix for p in (full.parent / '.DDJMEMO').glob(full.stem + '.*')), [memo])
            self.assertEqual(track['performance']['beat']['bpm'], 120.0)   # the reader finds .mwv as well

    def test_without_conversion_wav_is_copied(self):
        src = self.root / 'plain'; src.mkdir()
        write_tone(src / 'cd.wav', 1.0, 44100, 2, freq=440)
        ids = c.import_paths(self.db, [src])['ids']
        pid = c.create_playlist(self.db, 'Plain'); c.add_entries(self.db, pid, ids); self.db.commit()
        result = native.export_native(self.db, self.dest, [pid], convert=False)
        self.assertEqual((result['converted'], result['copied']), (0, 1))
        self.assertEqual(len(list(self.dest.rglob('cd.wav'))), 1)

    @unittest.skipUnless(shutil.which('ffmpeg') and c.mp3_encoder(), 'FFmpeg mit libmp3lame fehlt')
    def test_conversion_needs_mp3_encoder(self):
        import subprocess
        src = self.root / 'lossy'; src.mkdir()
        write_tone(src / 'cd.wav', 1.0, 44100, 2, freq=440)
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(src / 'cd.wav'), '-ac', '1', '-c:a', 'libmp3lame',
                        str(src / 'lossy.mp3')], check=True)
        (src / 'cd.wav').unlink()
        ids = c.import_paths(self.db, [src])['ids']
        pid = c.create_playlist(self.db, 'Lossy'); c.add_entries(self.db, pid, ids); self.db.commit()
        with mock.patch.object(c, 'mp3_encoder', return_value=False):
            with self.assertRaisesRegex(native.NativeExportError, 'libmp3lame'):
                native.export_native(self.db, self.dest, [pid], convert=True)
            self.assertFalse((self.dest / 'DENONDJ2').exists())
            # the lossless test tracks are copied or become WAV and need no MP3 encoder
            self.assertEqual(native.export_native(self.db, self.dest, [self.pid], convert=True)['tracks'], 2)
            other = self.root / 'other'; other.mkdir()
            write_tone(src / 'hi.wav', 1.0, 48000, 2, freq=550)   # lossless, needs a conversion to WAV 44.1
            hi = c.import_paths(self.db, [src / 'hi.wav'])['ids']
            pid = c.create_playlist(self.db, 'Hi'); c.add_entries(self.db, pid, hi); self.db.commit()
            result = native.export_native(self.db, other, [pid], convert=True)
            self.assertEqual((result['converted'], result['copied']), (1, 0))

    def test_hot_cues_and_nested_playlists_reach_the_stick(self):
        t = self.tracks['Same Title']
        c.set_hot_cue(self.db, t['id'], 1, 0.25); c.set_hot_cue(self.db, t['id'], 4, 0.5013)
        techno = c.create_playlist(self.db, 'Techno'); raw = c.create_playlist(self.db, 'Raw', techno)
        c.add_entries(self.db, raw, [t['id']]); self.db.commit()
        native.export_native(self.db, self.dest, [techno, raw])
        lib = m.read_legacy_library(self.dest)
        perf = next(x['performance'] for x in lib['tracks'] if x['title'] == 'Same Title')
        self.assertEqual(perf['hot_cues'], [225, -1, -1, 451, -1, -1, -1, -1])   # floor(s * 900)
        names = {p['name']: len(p['track_ids']) for p in lib['playlists']}
        self.assertEqual(names, {'Techno': 1, 'Techno - Raw': 1})               # parent includes its sub-playlist

    def test_export_order_reaches_the_stick(self):
        titles = lambda lib, name: [{t['legacy_id']: t['title'] for t in lib['tracks']}[i]
                                    for p in lib['playlists'] if p['name'] == name for i in p['track_ids']]
        native.export_native(self.db, self.dest, [self.pid])
        self.assertEqual(titles(m.read_legacy_library(self.dest), 'Set'), ['Same Title', 'same title'])
        za = next(lg['id'] for lg in c.sort_logics(self.db) if lg['name'] == 'Künstler Z–A')
        # merge with an order: the playlist on the stick takes the SAPE order
        c.set_export_sort(self.db, self.pid, za)
        native.export_native(self.db, self.dest, [self.pid], merge=True)
        self.assertEqual(titles(m.read_legacy_library(self.dest), 'Set'), ['Same Title', 'same title'])   # The Artist, Artist
        # one order for all playlists of this export: an existing playlist on the stick is reordered
        artist_az = next(lg['id'] for lg in c.sort_logics(self.db) if lg['name'] == 'Künstler A–Z')
        native.export_native(self.db, self.dest, [self.pid], merge=True, sort=artist_az)
        self.assertEqual(titles(m.read_legacy_library(self.dest), 'Set'), ['same title', 'Same Title'])   # Artist, The Artist
        title_az = next(lg['id'] for lg in c.sort_logics(self.db) if lg['name'] == 'Titel A–Z')
        # a new library with one order for all playlists of this export
        other = self.root / 'other'; other.mkdir()
        native.export_native(self.db, other, [self.pid], sort=title_az)
        self.assertEqual(len(titles(m.read_legacy_library(other), 'Set')), 2)

    def test_cue_set_by_hand_wins_over_the_automatic_one(self):
        t = self.tracks['Same Title']
        c.set_cue(self.db, t['id'], 0.4567)
        native.export_native(self.db, self.dest, [self.pid])
        perf = next(x['performance'] for x in m.read_legacy_library(self.dest)['tracks'] if x['title'] == 'Same Title')
        self.assertEqual(perf['cue'], 411)                                  # round(0.4567 * 900)

    def test_negative_downbeat_keeps_phase_and_grid_covers_the_start(self):
        # Analysis says: 120 BPM, first downbeat 50 ms before the file starts. Older exports clamped
        # it to 0 s, which moved every beat by 50 ms; Engine Prime keeps the phase.
        self.db.execute('UPDATE analysis SET grid_start=-0.05, cue=0.0'); self.db.commit()
        native.export_native(self.db, self.dest, [self.pid])
        lib = m.read_legacy_library(self.dest)
        perf = next(t['performance'] for t in lib['tracks'] if t['title'] == 'Same Title')
        self.assertEqual(perf['beat']['ticks'], [405, 855])                # 0.45 s and 0.95 s
        self.assertEqual(perf['bgpf']['grid_start_ms'], -50)              # one bar before the downbeat at 1.95 s
        self.assertEqual(perf['bgpf']['beat_count'], 3)                    # 1 beat before the first tick + 2 ticks

    def test_old_analysis_is_upgraded_before_export(self):
        t = self.tracks['Same Title']
        self.db.execute('UPDATE analysis SET version=1, first_sound=0.9, cue=0.9 WHERE track_id=?', (t['id'],))
        self.db.commit()
        native.export_native(self.db, self.dest, [self.pid])
        a = self.db.execute('SELECT version, cue, bpm, grid_start FROM analysis WHERE track_id=?', (t['id'],)).fetchone()
        self.assertEqual((a['version'], a['cue'], a['bpm'], a['grid_start']), (an.VERSION, 0.0, 120.0, 0.1))
        perf = next(x['performance'] for x in m.read_legacy_library(self.dest)['tracks'] if x['title'] == 'Same Title')
        self.assertEqual(perf['cue'], 0)
        self.assertEqual(perf['beat']['ticks'][0], 90)


class GridLayoutTests(unittest.TestCase):
    def check_phase(self, ticks, downbeat, bpm):
        period = 60 / bpm
        for tick in ticks:
            beats = (tick / 900 - downbeat) / period
            self.assertLess(abs(beats - round(beats)) * period, 0.6 / 900, tick)

    def test_downbeat_inside_the_first_bar(self):
        ticks, origin, count = native.grid_layout(120, 0.1, 2.0)
        self.assertEqual((ticks, origin, count), ([90, 540, 990, 1440], -1900, 8))

    def test_downbeat_at_zero_matches_older_exports(self):
        ticks, origin, count = native.grid_layout(125, 0.0, 10.0)
        self.assertEqual((ticks[0], origin, count), (0, -1920, len(ticks) + 4))

    def test_negative_downbeat_is_not_moved(self):
        ticks, origin, count = native.grid_layout(128, -0.0248, 30.0)
        self.check_phase(ticks, -0.0248, 128)
        self.assertEqual((ticks[0], origin, count), (400, -25, len(ticks) + 1))

    def test_late_downbeat_extends_the_grid_to_the_start(self):
        ticks, origin, count = native.grid_layout(120, 5.0, 8.0)
        self.check_phase(ticks, 5.0, 120)
        self.assertEqual((ticks[:3], origin, count), ([0, 450, 900], -1000, len(ticks) + 2))


@unittest.skipUnless(os.environ.get('SAPE_MCX_REF') and Path(os.environ['SAPE_MCX_REF']).is_dir(),
                     'SAPE_MCX_REF fehlt')
class EngineMergeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.target = self.root / 'target'
        copy_reference_tree(os.environ['SAPE_MCX_REF'], self.target)

    def tearDown(self):
        self.temp.cleanup()

    def test_merge_preserves_engine_library(self):
        before = m.read_legacy_library(self.target)
        before_by_path = {track['path']: track for track in before['tracks']}
        before_playlists = {}
        before_titles = {track['legacy_id']: track['path'] for track in before['tracks']}
        for playlist in before['playlists']:
            before_playlists[playlist['name']] = [before_titles[i] for i in playlist['track_ids']]
        old_files = {path.relative_to(self.target): (path.stat().st_size, path.stat().st_mtime_ns)
                     for path in self.target.rglob('*') if path.is_file()
                     and 'egiWork' not in path.parts and '.PLAYLIST' not in path.parts}

        dbpath = self.root / 'library.sqlite'; c.init(dbpath); db = c.connect(dbpath)
        try:
            source = self.root / 'music'; source.mkdir()
            write_tone(source / 'merge.wav', 1.0, freq=550)
            ids = c.import_paths(db, [source])['ids']
            c.edit_track(db, ids[0], {'title': 'Merge New Track', 'artist': 'Merge Artist',
                                      'album': 'Merge Album', 'genre': 'Test Genre',
                                      'musical_key': '10A', 'bpm': 128.0, 'notes': 'Merge comment'})
            new_pid = c.create_playlist(db, 'Neu'); c.add_entries(db, new_pid, ids); db.commit()
            result = native.export_native(db, self.target, [new_pid], merge=True)
        finally:
            db.close()

        self.assertEqual(result['tracks'], len(before['tracks']) + 1)
        self.assertEqual((result['existing_tracks'], result['added'], result['already_present']),
                         (len(before['tracks']), 1, 0))
        self.assertEqual(result['playlists'], len(before['playlists']) + 1)
        self.assertEqual((result['copied'], result['converted'], result['replaced']), (1, 0, False))
        after = m.read_legacy_library(self.target)
        after_by_path = {track['path']: track for track in after['tracks']}
        for path, old in before_by_path.items():
            self.assertIn(path, after_by_path)
            new = after_by_path[path]
            for field in ('title', 'artist', 'album', 'genre', 'comment', 'key', 'label',
                          'bpm_bucket', 'pbc', 'ryr', 'date_added', 'duration', 'play_order',
                          'btr', 'memo_value', 'isfile', 'memo_id', 'path'):
                self.assertEqual(new[field], old[field], (path, field))
        for path, (size, mtime) in old_files.items():
            rest = self.target / path
            self.assertTrue(rest.is_file(), str(rest))
            self.assertEqual((rest.stat().st_size, rest.stat().st_mtime_ns), (size, mtime), str(path))
        after_titles = {track['legacy_id']: track['path'] for track in after['tracks']}
        after_playlists = {playlist['name']: [after_titles[i] for i in playlist['track_ids']]
                           for playlist in after['playlists']}
        for name, order in before_playlists.items():
            self.assertEqual(after_playlists[name], order)
        new_playlist = after_playlists['Neu']
        self.assertEqual(len(new_playlist), 1)
        new_track = after_by_path[new_playlist[0]]
        self.assertEqual((new_track['title'], new_track['artist'], new_track['album'],
                          new_track['genre'], new_track['key'], new_track['comment']),
                         ('Merge New Track', 'Merge Artist', 'Merge Album', 'Test Genre',
                          '10A', 'Merge comment'))
        self.assertEqual(new_track['bpm_bucket'], 129)


class LargeLibraryTests(unittest.TestCase):
    """Tables beyond one page, laid out like Engine Prime 1.6.1 (1415-track reference, 2026-12-21)."""
    @staticmethod
    def plans(count, artists):
        out = []
        for i in range(1, count + 1):
            artist = f'Artist {(i - 1) % artists:04d}'
            directory = f'DENONDJ2/DDJ_MUSIC/A/{artist}/Album {i % 900:04d}/'
            filename = f'Track {i:04d}.wav'
            row = {'id': i, 'title': f'Title {i:04d}', 'artist': artist, 'album': f'Album {i % 900:04d}',
                   'genre': 'Rock', 'notes': '', 'musical_key': '8A'}
            out.append(native.TrackPlan(row=row, src=Path('/x'), conv=None, directory=directory, filename=filename,
                                        rel=directory + filename, legacy_id=i, bpm_bucket=121, duration=200.0,
                                        dur_field=100 + i % 300, date_packed=m.packed_date(native.date(2026, 12, 21))))
        return out

    @staticmethod
    def build(plans):
        masters, blobs = native._assign_masters(plans)
        groups = native._group_tables(plans, masters)
        sorts = {name: native._sort_records(name, plans, masters) for name in native.SORT_ORDER}
        return native.build_egi_files(plans, blobs, groups, sorts, 1), groups

    def read(self, egi):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'DENONDJ2' / 'egiWork'; folder.mkdir(parents=True)
            for name, data in egi.items():
                (folder / name).write_bytes(data)
            return m.read_legacy_library(tmp)

    @staticmethod
    def page(data, index):
        return data[index * native.PAGE_SIZE:(index + 1) * native.PAGE_SIZE]

    def test_group_table_splits_like_engine_prime(self):
        plans = self.plans(1415, 700)
        egi, groups = self.build(plans)
        root = self.page(egi['1.egi'], 25 + native.GROUP_ORDER.index('FNM_TBL'))
        prev, nxt, tail, count = struct.unpack_from('<4I', root, 0)
        self.assertEqual((prev, nxt, count), (0, 0, 2))
        entries = [struct.unpack_from('<2I', root, 16 + 8 * i) for i in range(count)]
        self.assertEqual([last for _, last in entries], [545, 1090])
        leaves = [index for index, _ in entries] + [tail]
        self.assertEqual([struct.unpack_from('<4I', self.page(egi['1.egi'], index), 0) for index in leaves],
                         [(0, leaves[1], 0, 545), (leaves[0], leaves[2], 0, 545), (leaves[1], 0, 0, 325)])
        lib = self.read(egi)
        self.assertEqual([t['path'] for t in lib['tracks']], [p.rel for p in plans])
        for name, rows in groups.items():
            self.assertEqual([(r['value'], r['ids']) for r in lib['tables'][name]], rows, name)

    def test_682_records_stay_on_one_page(self):
        for count, tail_expected in ((682, False), (683, True)):
            egi, _ = self.build(self.plans(count, 300))
            root = self.page(egi['1.egi'], 25 + native.GROUP_ORDER.index('FNM_TBL'))
            self.assertEqual(bool(struct.unpack_from('<I', root, 8)[0]), tail_expected, count)
            self.assertEqual(len(self.read(egi)['tracks']), count)

    def test_overflow_continues_on_a_second_page(self):
        egi, groups = self.build(self.plans(1200, 400))       # 400 artists with 3 tracks: 400 slots
        two, block = egi['2.egi'], 1 + 3 * native.GROUP_ORDER.index('ART_TBL')
        _, _, last, count = struct.unpack_from('<4I', self.page(two, block + 1), 0)
        self.assertEqual(count, 4)
        chain = [last]
        while struct.unpack_from('<I', self.page(two, chain[-1]), 4)[0]:
            chain.append(struct.unpack_from('<I', self.page(two, chain[-1]), 4)[0])
        self.assertEqual((len(chain), chain[-1]), (4, block + 2))
        # 400 - 3 * 126 = 22 used slots on the last page, 104 free ones: size class 65-128 at 0x50
        self.assertEqual(struct.unpack_from('<IHH', self.page(two, block + 1), 0x50), (last, 23, 104))
        self.assertEqual(struct.unpack_from('<I', egi['0.egi'], 0x88)[0], len(two) // native.PAGE_SIZE - 1)
        art = self.read(egi)['tables']['ART_TBL']
        self.assertEqual([(r['value'], r['ids']) for r in art], groups['ART_TBL'])

    def test_free_ranges_use_the_size_class_of_engine_prime(self):
        # (free slots, offset in the system page) as seen in Engine Prime exports
        for free, offset in ((1, 0x18), (3, 0x28), (5, 0x30), (8, 0x30), (9, 0x38), (24, 0x40), (30, 0x40),
                             (36, 0x48), (64, 0x48), (118, 0x50), (126, 0x50)):
            overflow = native._Overflow(3, native._PageAllocator(115)); out = {}
            for i in range(126 - free):
                overflow.add([i + 1])
            overflow.write(2, out)
            self.assertEqual(struct.unpack_from('<IHH', out[2], offset), (3, 127 - free, free), free)
            self.assertEqual(sum(1 for b in out[2][16:] if b), 3, free)

    def test_free_ranges_of_the_same_class_are_chained(self):
        overflow = native._Overflow(3, native._PageAllocator(115)); out = {}
        big = list(range(1, 2000))                             # 63 slots, capacity 81: 45 free ones per page
        self.assertEqual([overflow.add(big)[0], overflow.add(big)[0]], [3, 115])
        self.assertEqual(overflow.add([7]), (3, 82 | 1 << 16))  # small lists still fill the first page
        overflow.write(2, out)
        self.assertEqual(struct.unpack_from('<IHH', out[2], 0x48), (115, 82, 45))
        at = 8 + native.SLOT_SIZE * 81
        self.assertEqual((out[115][at], struct.unpack_from('<IHH', out[115], at + 1)), (0x66, (3, 83, 44)))

    def test_too_many_tracks_are_named_in_the_message(self):
        with self.assertRaisesRegex(native.NativeExportError, '2047 Tracks .* höchstens 2046'):
            self.build(self.plans(2047, 700))


class BigEgiWriterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ref = os.environ.get('SAPE_MCX_REF_BIG')
        if not cls.ref or not Path(cls.ref).is_dir():
            raise unittest.SkipTest('SAPE_MCX_REF_BIG fehlt')
        cls.lib = m.read_legacy_library(cls.ref)
        cls.plans = []
        for t in cls.lib['tracks']:
            row = {'id': t['legacy_id'], 'title': t['title'], 'artist': t['artist'], 'album': t['album'],
                   'genre': t['genre'], 'notes': t['comment'], 'musical_key': t['key'],
                   'path': str(t['full_path']), 'fingerprint': 'x', 'added': '2025-11-10T00:00:00+00:00',
                   'duration': t['duration'], 'bpm': None, 'codec': 'mp3', 'rate': 44100, 'channels': 2}
            cls.plans.append(native.TrackPlan(
                row=row, src=Path('/x'), conv=None, directory=t['directory'], filename=t['filename'],
                rel=t['path'], legacy_id=t['legacy_id'], bpm_bucket=t['fields'][6],
                duration=t['duration'], dur_field=t['fields'][10], date_packed=t['fields'][9],
                label=t['label'], pbc=t['pbc'], ryr=t['ryr'], track_field=t['fields'][11],
                btr=t['btr'], memo_group=t['memo_id'] or 1,
                memo_value=t['memo_value'] if t['memo_value'] is not None else 1,
                isfile_value=t['isfile'] if t['isfile'] is not None else 1))

    def test_large_egi_is_readable(self):
        masters, blobs = native._assign_masters(self.plans)
        groups = native._group_tables(self.plans, masters)
        sorts = {name: native._sort_records(name, self.plans, masters) for name in native.SORT_ORDER}
        egi = native.build_egi_files(self.plans, blobs, groups, sorts, 2)
        self.assertEqual(len(egi['1.egi']) // native.PAGE_SIZE >= 70, True)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'DENONDJ2' / 'egiWork'; folder.mkdir(parents=True)
            for name, data in egi.items():
                (folder / name).write_bytes(data)
            lib = m.read_legacy_library(tmp)
        self.assertEqual(len(lib['tracks']), 616)
        original_by_id = {track['legacy_id']: track for track in self.lib['tracks']}
        for track in lib['tracks']:
            original = original_by_id[track['legacy_id']]
            for field in ('title', 'artist', 'album', 'genre', 'comment', 'key', 'label',
                          'bpm_bucket', 'pbc', 'ryr', 'date_added', 'duration', 'play_order',
                          'btr', 'memo_value', 'isfile', 'memo_id', 'path'):
                self.assertEqual(track[field], original[field], (track['legacy_id'], field))
        self.assertEqual(len(lib['sorts']['TTL_SRT']), 587)
        self.assertEqual(sum(r['matches'] for r in lib['sorts']['TTL_SRT']), 616)
        semantic = lambda rows: [(r['key'], r['ids'], r['matches']) for r in rows]
        lib_art = [(r['value'], r['ids'], r['matches']) for r in lib['tables']['ART_TBL']]
        ref_art = [(r['value'], r['ids'], r['matches']) for r in self.lib['tables']['ART_TBL']]
        self.assertEqual(lib_art, ref_art)
        for name in ('TTL_SRT', 'ART_SRT', 'PTH_UNQ_SRT', 'TTL_UNQ_SRT', 'GNRSRT', 'FPT_SRT'):
            self.assertEqual(semantic(lib['sorts'][name]), semantic(self.lib['sorts'][name]), name)


if __name__ == '__main__':
    unittest.main()
