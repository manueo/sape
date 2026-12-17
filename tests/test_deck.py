"""Player engine: stream with loops, heard position, decoding, and the deck on a silent output."""
import os, sys, tempfile, time, unittest, wave
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['SAPE_AUDIO'] = 'none'      # never the real audio device in tests
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import numpy as np

try:
    from PySide6.QtWidgets import QApplication
    import sape_deck as d
    HAS_QT = True
except ImportError:
    HAS_QT = False


class FakePcm:
    def __init__(self, n, done=True):
        self.data = np.stack([np.arange(n), -np.arange(n)], 1).astype(np.int16)
        self.frames, self.done, self.peak = n, done, n


@unittest.skipUnless(HAS_QT, 'PySide6 fehlt')
class Core(unittest.TestCase):
    def core(self, n=1000, done=True):
        c = d.DeckCore(); c.pcm = FakePcm(n, done); c.rendering = True; return c

    def test_straight_run(self):
        c = self.core(); c.restart(10)
        out = c.render(100)
        self.assertEqual(out[:, 0].tolist(), list(range(10, 110)))
        self.assertEqual(c.track_frame(0), 10); self.assertEqual(c.track_frame(50), 60)

    def test_loop_is_sample_exact(self):
        c = self.core(); c.loop, c.loop_on = (100, 300), True; c.restart(250)
        out = c.render(500)[:, 0].tolist()
        want = list(range(250, 300)) + list(range(100, 300)) + list(range(100, 300)) + list(range(100, 150))
        self.assertEqual(out, want)
        self.assertEqual(c.track_frame(49), 299); self.assertEqual(c.track_frame(50), 100)   # the wrap
        self.assertEqual(c.track_frame(260), 110)

    def test_loop_set_behind_the_playhead_still_wraps(self):
        c = self.core(); c.restart(400); c.loop, c.loop_on = (100, 300), True
        self.assertEqual(c.render(3)[:, 0].tolist(), [100, 101, 102])

    def test_loop_reaching_past_the_end(self):
        c = self.core(n=200); c.loop, c.loop_on = (150, 400), True; c.restart(190)
        self.assertEqual(c.render(15)[:, 0].tolist(), list(range(190, 200)) + list(range(150, 155)))

    def test_paused_or_waiting_for_the_decoder_is_silence(self):
        c = self.core(n=200, done=False); c.pcm.frames = 100; c.restart(50)
        out = c.render(100)                                  # only what is decoded, no padding
        self.assertEqual(out[:, 0].tolist(), list(range(50, 100)))
        self.assertEqual(c.track_frame(80), 100)            # the playhead waits at the decoded end
        self.assertFalse(c.at_end)
        c.pcm.frames = 120; self.assertEqual(c.render(100)[:, 0].tolist(), list(range(100, 120)))
        self.assertEqual(c.track_frame(60), 110)            # the stream goes on where it stopped
        c.rendering = False; self.assertEqual(len(c.render(10)), 0)

    def test_end_of_track(self):
        c = self.core(n=100); c.restart(90)
        self.assertEqual(len(c.render(50)), 10)
        self.assertTrue(c.at_end); self.assertFalse(c.finished(5)); self.assertTrue(c.finished(10))

    def test_future_ok(self):
        c = self.core(); c.restart(0); c.render(100)          # queued 0..99
        self.assertTrue(c.future_ok(20, (0, 500), True))
        self.assertFalse(c.future_ok(20, (0, 50), True))     # already rendered past the new loop end
        c.loop, c.loop_on = (0, 120), True; c.render(100)    # now a wrap is queued
        self.assertFalse(c.future_ok(110, None, False))      # leaving the loop must drop it
        c.prune(150); self.assertEqual(len(c.segments), 1)


def write_wav(path, x, sr=44100):
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes(np.asarray(x, '<i2').tobytes())


@unittest.skipUnless(HAS_QT, 'PySide6 fehlt')
class Decoding(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
    def tearDown(self): self.tmp.cleanup()

    def wait(self, pcm):
        t = time.time()
        while not pcm.done and time.time() - t < 20: time.sleep(0.01)

    def test_decodes_exactly(self):
        n = 44100 * 2
        x = np.stack([np.arange(n) % 20000, -(np.arange(n) % 20000)], 1)
        write_wav(self.root / 'a.wav', x)
        pcm = d.Pcm(self.root / 'a.wav', 2.0); self.wait(pcm)
        self.assertEqual(pcm.error, ''); self.assertEqual(pcm.frames, n)
        self.assertTrue(np.array_equal(pcm.data[:n], x.astype(np.int16)))
        self.assertEqual(pcm.peak, 19999)
        pcm.close()

    def test_missing_file_reports_an_error(self):
        pcm = d.Pcm(self.root / 'nope.wav', 1.0); self.wait(pcm)
        self.assertTrue(pcm.error); self.assertEqual(pcm.frames, 0)
        pcm.close()


@unittest.skipUnless(HAS_QT, 'PySide6 fehlt')
class DeckOnSilentOutput(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        n = 44100 * 3
        t = np.arange(n) / 44100
        x = (np.sin(2 * np.pi * 220 * t) * 12000 * (t < 1.5)).astype(np.int16)
        write_wav(self.root / 'a.wav', np.stack([x, x], 1))
        self.deck = d.Deck()
    def tearDown(self): self.deck.shutdown(); self.tmp.cleanup()

    def run_for(self, sec):
        t = time.perf_counter()
        while time.perf_counter() - t < sec: self.app.processEvents(); time.sleep(0.002)

    def test_play_pause_seek(self):
        k = self.deck; states = []
        k.stateChanged.connect(states.append)
        k.load(self.root / 'a.wav', 3.0, start=0.5)
        self.assertAlmostEqual(k.position(), 0.5, places=4)
        k.play(); self.run_for(0.4)
        self.assertTrue(k.is_playing()); self.assertTrue(0.75 < k.position() < 0.98, k.position())
        k.pause(); p = k.position(); self.run_for(0.1)
        self.assertEqual(k.position(), p); self.assertEqual(states, [True, False])
        k.seek(2.0); self.assertAlmostEqual(k.position(), 2.0, places=4)
        k.play(); self.run_for(0.2); k.seek(0.25); self.run_for(0.15)
        self.assertTrue(0.3 < k.position() < 0.5, k.position())
        self.assertAlmostEqual(k.duration(), 3.0, places=3)

    def test_loop_keeps_the_playhead_inside(self):
        k = self.deck
        k.load(self.root / 'a.wav', 3.0, start=1.0)
        k.set_loop(1.0, 1.25); k.play()
        seen = []
        for _ in range(40): self.run_for(0.02); seen.append(k.position())
        self.assertTrue(all(0.99 <= p <= 1.26 for p in seen), seen)
        self.assertTrue(any(p < 1.1 for p in seen[20:]))     # it came round again
        k.set_loop(1.0, 1.25, on=False); self.run_for(0.4)
        self.assertGreater(k.position(), 1.3)                 # loop off: plays on
        k.set_loop(1.0, 1.25, on=True); k.seek(2.5)           # jumping out of the loop ends it
        self.assertFalse(k.loop_active())

    def test_plays_to_the_end_and_stops(self):
        k = self.deck
        k.load(self.root / 'a.wav', 3.0, start=2.8); self.run_for(0.2)
        k.play(); self.run_for(0.6)
        self.assertFalse(k.is_playing()); self.assertAlmostEqual(k.position(), 3.0, places=3)

    def test_minmax_for_the_deep_zoom(self):
        k = self.deck
        k.load(self.root / 'a.wav', 3.0); self.run_for(0.3)
        lo, hi = k.minmax(0.0, 0.05, 200)
        self.assertEqual(lo.shape, (200,))
        self.assertAlmostEqual(float(np.nanmax(hi)), 1.0, places=2)    # scaled to the track's peak
        self.assertAlmostEqual(float(np.nanmin(lo)), -1.0, places=2)
        lo, hi = k.minmax(2.0, 2.05, 100)                     # the silent second half
        self.assertLess(float(np.nanmax(np.abs(hi))), 0.01)
        lo, hi = k.minmax(2.99, 3.2, 100)                     # past the end: nothing
        self.assertTrue(np.isnan(lo[-1]))


if __name__ == '__main__':
    unittest.main()
