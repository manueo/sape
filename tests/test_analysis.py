import json, shutil, sys, tempfile, unittest, wave, zlib
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import sape_analysis as an
import sape_core as c

HAS_NUMPY = an.np is not None
if HAS_NUMPY:
    import numpy as np
    import synth


class KeyNotation(unittest.TestCase):
    def test_camelot_wheel(self):
        self.assertEqual(an.camelot(an.parse_key('Am')), '8A')
        self.assertEqual(an.camelot(an.parse_key('C')), '8B')
        self.assertEqual(an.camelot(an.parse_key('F#m')), '11A')
        self.assertEqual(an.camelot(an.parse_key('Db')), '3B')
        self.assertEqual(an.camelot(an.parse_key('G#m')), '1A')
        for i in range(24):  # Camelot text parses back to the same key
            self.assertEqual(an.parse_key(an.camelot(i)), i)
            self.assertEqual(an.parse_key(an.key_name(i)), i)

    def test_parse_variants(self):
        self.assertEqual(an.parse_key('A minor'), an.parse_key('Am'))
        self.assertEqual(an.parse_key('Bb'), an.parse_key('A#'))
        self.assertEqual(an.parse_key('Ebm'), an.parse_key('2A'))
        self.assertIsNone(an.parse_key(''))
        self.assertIsNone(an.parse_key('unbekannt'))

    def test_smart_playlist_matches_camelot(self):
        t = {'bpm': 124, 'energy': 3, 'genre': '', 'tags': '', 'musical_key': 'Am'}
        self.assertTrue(c.smart_match(t, {'musical_key': '8A'}))
        self.assertFalse(c.smart_match(t, {'musical_key': '8B'}))


@unittest.skipUnless(HAS_NUMPY, 'numpy fehlt')
class SignalAnalysis(unittest.TestCase):
    def check(self, bpm, offset, progression, key, bpm_range=None):
        r = an.analyze_signal(synth.track(bpm, bars=32, offset=offset, progression=progression), synth_sr(), bpm_range)
        self.assertAlmostEqual(r['bpm'], bpm, delta=0.02)
        p = 60 / bpm
        self.assertLess(abs(r['grid_start'] - offset), 0.012, 'Grid muss auf dem ersten Downbeat liegen')
        self.assertLess(abs(r['cue'] - max(0, offset)), 0.012)
        self.assertEqual(an.key_name(r['key']), key)
        self.assertEqual(len(r['overview']), an.OVERVIEW * 3)
        return r

    def test_house_with_loud_offbeat_hats(self):
        self.check(124, 0.25, ('Am', 'Dm', 'E', 'Am'), 'Am')

    def test_half_bpm_and_major(self):
        self.check(122.5, 0.1, ('C', 'F', 'G', 'C'), 'C')

    def test_drum_and_bass(self):
        self.check(174, 0.6, ('Fm', 'Bbm', 'C7', 'Fm'), 'Fm')

    def test_techno_rumble_does_not_pull_the_grid_a_sixteenth_early(self):
        # The low band locks onto the rumble before the kick; the kick punch (100-580 Hz) corrects it.
        for bpm, offset in ((128, 0.25), (138, 0.3)):
            r = an.analyze_signal(synth.track(bpm, bars=32, offset=offset, rumble=1.5), synth_sr())
            self.assertAlmostEqual(r['bpm'], bpm, delta=0.02)
            self.assertLess(abs(r['grid_start'] - offset), 0.012, bpm)

    def test_detail_waveform_is_time_exact(self):
        # Kicks every beat from 0.25 s: the detail waveform rises at each kick, not before it
        # (the old spectral detail started up to 23 ms early) and has 172 columns per second.
        bpm, offset = 128, 0.25
        r = an.analyze_signal(synth.track(bpm, bars=16, offset=offset, hats=0), synth_sr())
        self.assertAlmostEqual(r['detail_fps'], synth_sr() / an.DETAIL_HOP)
        d = np.frombuffer(zlib.decompress(r['detail']), np.uint8).reshape(-1, 3).astype(int)
        fps = r['detail_fps']; p = 60 / bpm
        for beat in (0, 1, 17, 40):
            t = offset + beat * p
            k = int(round(t * fps))
            before, at = d[k - 3:k - 1, 0].max(), d[k:k + 3, 0].max()
            self.assertGreater(at, 0.6 * d[:, 0].max(), beat)
            self.assertLess(before, 0.35 * at, f'Beat {beat}: Waveform steigt vor dem Anschlag')

    def test_bpm_range_folds_tempo(self):
        r = an.analyze_signal(synth.track(174, bars=24, offset=0.2), synth_sr(), an.BPM_RANGES['78-155'])
        self.assertAlmostEqual(r['bpm'], 87, delta=0.02)

    def test_loudness_reference(self):
        # BS.1770: -20 dBFS 997 Hz sine is -20 LUFS on two channels, -23.01 LUFS mono
        self.assertAlmostEqual(an.loudness(synth.sine(channels=2), synth_sr()), -20.0, delta=0.1)
        self.assertAlmostEqual(an.loudness(synth.sine(channels=1), synth_sr()), -23.01, delta=0.1)

    def test_first_sound_finds_quiet_intro_and_ignores_a_click(self):
        sr = synth_sr()
        y = np.zeros(sr * 8, np.float32)
        rng = np.random.default_rng(3)
        y[int(0.5 * sr):int(2.0 * sr)] = 0.004 * rng.standard_normal(int(1.5 * sr))   # pad -48 dBFS, 39 dB under the main part
        y[int(2.0 * sr):] = 0.5 * np.sin(2 * np.pi * 110 * np.arange(len(y) - int(2.0 * sr)) / sr)
        self.assertAlmostEqual(an._first_sound(y, sr), 0.5, delta=0.006)
        y[int(0.2 * sr):int(0.2 * sr) + 20] = 0.9                                          # lone click before it
        self.assertAlmostEqual(an._first_sound(y, sr), 0.5, delta=0.006)
        self.assertEqual(an._first_sound(np.zeros(sr, np.float32), sr), 0.0)

    def test_auto_cue_snaps_only_to_a_beat_right_at_the_sound(self):
        # 120 BPM, downbeat at 0.1 s: beats at 0.1, 0.6, 1.1 ...
        self.assertEqual(an.auto_cue(0.62, 0.1, 120), 0.6)     # beat 20 ms before the sound
        self.assertEqual(an.auto_cue(0.59, 0.1, 120), 0.6)     # beat 10 ms after the sound
        self.assertEqual(an.auto_cue(0.205, 0.1, 120), 0.205)  # sound between beats stays
        self.assertEqual(an.auto_cue(0.55, 0.1, 120), 0.55)    # beat 50 ms later: too late
        self.assertEqual(an.auto_cue(0.01, -0.0, 120), 0.0)
        self.assertEqual(an.auto_cue(0.3, None, None), 0.3)
        self.assertEqual(an.auto_cue(None), 0.0)

    def test_silence(self):
        r = an.analyze_signal(np.zeros((synth_sr() * 12, 2), np.float32), synth_sr())
        self.assertIsNone(r['bpm']); self.assertIsNone(r['key']); self.assertIsNone(r['lufs'])


@unittest.skipUnless(HAS_NUMPY and shutil.which('ffmpeg'), 'numpy/FFmpeg fehlen')
class LibraryAnalysis(unittest.TestCase):
    def test_analyze_tracks_stores_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            x = synth.track(128, bars=16, offset=0.0, progression=('Am',), sr=44100)
            with wave.open(str(root / 'loop.wav'), 'wb') as w:
                w.setnchannels(2); w.setsampwidth(2); w.setframerate(44100)
                w.writeframes((np.clip(x, -1, 1) * 32767).astype('<i2').tobytes())
            c.init(root / 'db.sqlite')
            with c.connect(root / 'db.sqlite') as db:
                ids = c.import_paths(db, [root / 'loop.wav'])['ids']
                seen = []
                res = an.analyze_tracks(db, ids, progress=lambda d, n: seen.append((d, n)))
                self.assertEqual(res, {'analyzed': 1, 'errors': []})
                self.assertEqual(seen, [(1, 1)])
                t = c.decorate(db.execute(c.TRACK_LIST + ' WHERE t.id=?', (ids[0],)).fetchone())
                self.assertEqual((t['bpm'], t['musical_key'], t['camelot'], t['analysis']), (128.0, 'Am', '8A', 'ok'))
                s = an.summary(db.execute('SELECT * FROM analysis WHERE track_id=?', (ids[0],)).fetchone())
                json.dumps(s)
                self.assertLess(abs(s['grid_start']), 0.012)
                db.execute("UPDATE analysis SET fingerprint='changed'")
                t = c.decorate(db.execute(c.TRACK_LIST + ' WHERE t.id=?', (ids[0],)).fetchone())
                self.assertEqual(t['analysis'], 'stale')
                db.execute('DELETE FROM tracks')
                self.assertEqual(db.execute('SELECT COUNT(*) FROM analysis').fetchone()[0], 0)


    def test_upgrade_redoes_beat_phase_and_cue_but_keeps_tempo_and_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sr = 44100
            x = synth.track(128, bars=8, offset=0.0, progression=('Am',), sr=sr)
            x = np.concatenate([np.zeros((int(0.3 * sr), 2), np.float32), x])   # first sound and downbeat at 0.3 s
            with wave.open(str(root / 'late.wav'), 'wb') as w:
                w.setnchannels(2); w.setsampwidth(2); w.setframerate(sr)
                w.writeframes((np.clip(x, -1, 1) * 32767).astype('<i2').tobytes())
            c.init(root / 'db.sqlite')
            with c.connect(root / 'db.sqlite') as db:
                ids = c.import_paths(db, [root / 'late.wav'])['ids']
                an.analyze_tracks(db, ids)
                a = dict(db.execute('SELECT * FROM analysis').fetchone())
                self.assertEqual(a['version'], an.VERSION)
                self.assertAlmostEqual(a['first_sound'], 0.3, delta=0.01)
                self.assertLess(abs(a['grid_start'] - 0.3), 0.012)
                self.assertEqual(an.needs_upgrade(db), [])
                # what SAPE <= 0.6.5 could store: grid a sixteenth early, cue a beat late, coarse waveform
                db.execute("UPDATE analysis SET version=1, grid_start=0.3-60/128/4, first_sound=2.0, cue=2.5, detail=?, detail_fps=86.1",
                           (zlib.compress(bytes(300)),))
                db.execute("UPDATE tracks SET bpm=128.0, musical_key='5A'")   # the user's own values stay
                db.commit()
                self.assertEqual(c.decorate(db.execute(c.TRACK_LIST).fetchone())['analysis'], 'stale')
                self.assertEqual(an.needs_upgrade(db), ids)
                self.assertEqual(an.needs_upgrade(db, [ids[0] + 1]), [])
                seen = []
                self.assertEqual(an.upgrade_analyses(db, progress=lambda d, n: seen.append((d, n))),
                                 {'updated': 1, 'errors': []})
                self.assertEqual(seen, [(1, 1)])
                b = dict(db.execute('SELECT * FROM analysis').fetchone())
                self.assertEqual(b['version'], an.VERSION)
                self.assertLess(abs(b['grid_start'] - 0.3), 0.012)
                self.assertAlmostEqual(b['first_sound'], 0.3, delta=0.01)
                self.assertAlmostEqual(b['cue'], b['first_sound'], delta=0.04)
                self.assertEqual((b['bpm'], b['key_index'], b['lufs'], b['overview']),
                                 (a['bpm'], a['key_index'], a['lufs'], a['overview']))
                self.assertEqual((b['detail'], b['detail_fps']), (a['detail'], a['detail_fps']))
                t = c.decorate(db.execute(c.TRACK_LIST).fetchone())
                self.assertEqual((t['analysis'], t['musical_key']), ('ok', '5A'))
                # changed file: needs a full analysis, the upgrade leaves it alone
                db.execute("UPDATE analysis SET version=1, fingerprint='changed'"); db.commit()
                self.assertEqual(an.needs_upgrade(db), [])
                self.assertEqual(an.upgrade_analyses(db), {'updated': 0, 'errors': []})

def synth_sr():
    return an.SR


if __name__ == '__main__':
    unittest.main()
