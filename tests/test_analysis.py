import json, shutil, sys, tempfile, unittest, wave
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

    def test_bpm_range_folds_tempo(self):
        r = an.analyze_signal(synth.track(174, bars=24, offset=0.2), synth_sr(), an.BPM_RANGES['78-155'])
        self.assertAlmostEqual(r['bpm'], 87, delta=0.02)

    def test_loudness_reference(self):
        # BS.1770: -20 dBFS 997 Hz sine is -20 LUFS on two channels, -23.01 LUFS mono
        self.assertAlmostEqual(an.loudness(synth.sine(channels=2), synth_sr()), -20.0, delta=0.1)
        self.assertAlmostEqual(an.loudness(synth.sine(channels=1), synth_sr()), -23.01, delta=0.1)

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


def synth_sr():
    return an.SR


if __name__ == '__main__':
    unittest.main()
