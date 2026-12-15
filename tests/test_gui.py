"""Desktop UI end to end, offscreen: import -> auto analysis -> playlists -> player -> edit -> export plan."""
import os, sys, tempfile, time, unittest, wave
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_LOGGING_RULES', 'qt.multimedia.ffmpeg*=false;qt.qpa.fonts=false')
import sape_analysis as an
import sape_core as c

try:
    from PySide6.QtWidgets import QApplication, QMessageBox
    import sape_gui, sape_theme
    HAS_QT = True
except ImportError:
    HAS_QT = False


def write_wav(path, x, sr=22050):
    import numpy as np
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype('<i2').tobytes())


@unittest.skipUnless(HAS_QT, 'PySide6 fehlt')
class Gui(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        sape_theme.apply(cls.app)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.data = self.root / 'data'; self.data.mkdir()
        self.db = self.data / 'sape.sqlite3'; c.init(self.db)
        self.w = sape_gui.MainWindow(self.db, self.data)
        self.reports = []
        self.w.report = lambda title, r: self.reports.append((title, r))   # no modal boxes in tests

    def tearDown(self):
        self.w.close(); self.w.deleteLater(); self.app.processEvents(); self.tmp.cleanup()

    def wait_jobs(self, timeout=120):
        end = time.time() + timeout; idle = 0
        while time.time() < end:
            self.app.processEvents(); time.sleep(0.01)
            idle = idle + 1 if self.w.job is None else 0
            if idle > 20: return   # import may chain into analysis: stay idle for a moment
        self.fail('Job hängt')

    def rows(self):
        return [self.w.proxy.index(r, 0).data(sape_gui.TRACK_ROLE) for r in range(self.w.proxy.rowCount())]

    def select(self, *ids):
        self.w.table.clearSelection()
        for r, t in enumerate(self.rows()):
            if t['id'] in ids: self.w.table.selectionModel().select(self.w.proxy.index(r, 0), sape_gui.QItemSelectionModel.SelectionFlag.Select | sape_gui.QItemSelectionModel.SelectionFlag.Rows)

    def test_starts_empty(self):
        self.assertEqual(self.w.stats.text().split(' ·')[0], '0 Tracks')
        self.assertEqual(self.w.model.rowCount(), 0)

    @unittest.skipUnless(an.available(), 'numpy/ffmpeg fehlen')
    def test_library_flow(self):
        import synth
        music = self.root / 'music'; music.mkdir()
        for i, (bpm, prog) in enumerate(((124.0, ('Am', 'Dm', 'E', 'Am')), (128.0, ('C', 'F', 'G', 'C')), (96.0, ('Fm', 'Bbm', 'C7', 'Fm')))):
            write_wav(music / f'track{i + 1}.wav', synth.track(bpm, bars=16, progression=prog, seed=i))
        self.w.auto_act.setChecked(True)
        self.w.import_paths([str(music)]); self.wait_jobs()
        self.assertEqual(self.reports[-1][0], 'Import abgeschlossen')
        self.assertEqual((self.reports[-1][1]['added'], self.reports[-1][1]['analyzed']), (3, 3))
        tracks = {Path(t['path']).name: t for t in self.rows()}
        self.assertEqual(len(tracks), 3)
        self.assertTrue(all(t['analysis'] == 'ok' for t in tracks.values()))
        self.assertAlmostEqual(tracks['track2.wav']['bpm'], 128.0, places=1)
        self.assertEqual(tracks['track1.wav']['camelot'], '8A')

        # playlist: add, reorder by drop and Alt+arrows, energy keys
        pid = c.create_playlist(self.w.db, 'Set')
        self.w.refresh()
        ids = [tracks[f'track{i}.wav']['id'] for i in (1, 2, 3)]
        self.w.add_to_playlist(pid, ids)
        self.w.set_view(pid)
        self.assertTrue(self.w.table.reorder_enabled)
        self.w.reorder_drop([ids[2]], 0)
        self.assertEqual(self.w.playlist(pid)['track_ids'], [ids[2], ids[0], ids[1]])
        self.select(ids[1]); self.w.move_selected(-1)
        self.assertEqual(self.w.playlist(pid)['track_ids'], [ids[2], ids[1], ids[0]])
        self.select(ids[0], ids[1]); self.w.set_energy(4)
        self.assertEqual([self.w.by_id[i]['energy'] for i in ids], [4, 4, 0])
        self.w.search.setText('8A')   # search by Camelot code
        self.assertEqual([t['id'] for t in self.rows()], [ids[0]])
        self.assertFalse(self.w.table.reorder_enabled)
        self.w.search.clear()

        # smart playlist by Camelot rule
        c.create_playlist(self.w.db, 'A-Moll', smart={'musical_key': '8A'})
        self.w.refresh()
        smart = next(p for p in self.w.playlists if p['name'] == 'A-Moll')
        self.assertEqual(smart['track_ids'], [ids[0]])

        # player: load at the cue with waveform data
        self.w.load(self.w.by_id[ids[1]], play=False)
        self.assertIsNotNone(self.w.detail.frames)
        self.assertGreater(len(self.w.detail.grid_beats(0, 10)), 15)
        self.assertGreaterEqual(self.w.pending_seek or 0, 0)
        self.w.grab()   # paints both waveforms

        # edit dialog validates and saves into the library only
        t = self.w.by_id[ids[2]]
        d = sape_gui.TrackDialog(self.w, t, self.w.db)
        d.fields['bpm'].setText('abc'); d.save()
        self.assertTrue(d.error.text())
        d.fields['bpm'].setText('97,5'); d.fields['musical_key'].setText('4A'); d.save()
        self.assertEqual(d.result(), d.DialogCode.Accepted)
        self.w.refresh()
        self.assertEqual((self.w.by_id[ids[2]]['bpm'], self.w.by_id[ids[2]]['camelot']), (97.5, '4A'))

        # export plan: three WAVs need no conversion, target is required
        e = sape_gui.ExportDialog(self.w, self.w.db, self.w.playlists, [], preselect=[pid])
        self.assertIn('3 Tracks', e.plan.text())
        self.assertFalse(e.go.isEnabled())
        e.target.setText(str(self.root))
        self.assertTrue(e.go.isEnabled())

        # removing from the library leaves the files on disk
        self.w.set_view('all'); self.select(ids[0])
        orig = QMessageBox.question
        QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
        try: self.w.delete_tracks()
        finally: QMessageBox.question = orig
        self.assertEqual(len(self.rows()), 2)
        self.assertTrue((music / 'track1.wav').exists())

    @unittest.skipUnless(an.np is not None, 'numpy fehlt')
    def test_table_interactions(self):
        import synth
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QLineEdit
        from sape_widgets import COL, ENERGY_PAD, ENERGY_STEP
        music = self.root / 'music'; music.mkdir()
        for i in range(2): write_wav(music / f't{i}.wav', synth.track(120, bars=4, seed=i))
        c.import_paths(self.w.db, [music]); self.w.refresh()
        self.w.audio.setMuted(True); self.w.resize(1470, 920); self.w.show(); self.app.processEvents()
        tv, vp = self.w.table, self.w.table.viewport()
        def cell(tid, key):
            r = next(r for r, t in enumerate(self.rows()) if t['id'] == tid)
            return tv.visualRect(self.w.proxy.index(r, COL[key]))
        a, b = (t['id'] for t in self.rows())
        def dclick(pos):   # a real double click starts with a normal click
            QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)
            QTest.mouseDClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)

        # quality and size are shown in the list
        t = self.w.by_id[a]
        idx = self.w.proxy.index(0, COL['quality'])
        self.assertEqual(idx.data(), 'WAV 16/22.05')
        self.assertTrue(self.w.proxy.index(0, COL['bytes']).data().endswith('MB'))
        self.assertEqual(self.w.proxy.index(0, COL['compat']).data(), '→ WAV')   # lossless at 22.05 kHz: WAV 44.1, on export only

        # a click on the third dot sets energy 3 without selecting the row; clicking it again later clears it
        tv.clearSelection()
        dot = lambda n: QPoint(cell(a, 'energy').left() + ENERGY_PAD + (n - 1) * ENERGY_STEP + 5, cell(a, 'energy').center().y())
        QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, dot(3))
        self.assertEqual(self.w.by_id[a]['energy'], 3)
        self.assertEqual(tv.selected_ids(), [])
        self.w.energy_delegate.last = (None, 0, 0.0)        # as if the double-click interval had passed
        QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, dot(3))
        self.assertEqual(self.w.by_id[a]['energy'], 0)

        # double click: BPM does nothing, title plays
        dclick(cell(b, 'bpm').center())
        self.assertIsNone(self.w.playing)
        dclick(cell(b, 'title').center())
        self.assertEqual(self.w.playing['id'], b)

        # double click on genre edits in place
        dclick(cell(a, 'genre').center())
        editor = tv.findChild(QLineEdit, 'inline')
        self.assertIsNotNone(editor)
        editor.setText('Deep House'); QTest.keyClick(editor, Qt.Key.Key_Return); self.app.processEvents()
        self.assertEqual(self.w.by_id[a]['genre'], 'Deep House')
        self.assertIn('Deep House', self.w.suggestions('genre'))
        # tags are normalised: trimmed, no duplicates
        r = next(r for r, t in enumerate(self.rows()) if t['id'] == b)
        self.w.proxy.setData(self.w.proxy.index(r, COL['tags']), ' peak,  Warmup ,peak,')
        self.assertEqual(self.w.by_id[b]['tags'], 'peak, Warmup')
        self.assertEqual(self.w.suggestions('tags'), ['peak', 'Warmup'])

    def test_quality_labels(self):
        q = lambda **t: c.quality({'path': 'x' + t.pop('ext'), **t})[0]
        self.assertEqual(q(ext='.mp3', codec='mp3', rate=44100, channels=2, bitrate=320000), 'MP3 320 kbps')
        self.assertEqual(q(ext='.flac', codec='flac', rate=96000, bits=24, channels=2, bitrate=0), 'FLAC 24/96')
        self.assertEqual(q(ext='.aiff', codec='pcm_s16be', rate=44100, bits=16, channels=2), 'AIFF 16/44.1')
        self.assertEqual(q(ext='.m4a', codec='aac', rate=44100, channels=2, bitrate=None), 'AAC')

    def test_instance_name_is_per_library(self):
        import app
        self.assertEqual(app.server_name(Path('/a')), app.server_name(Path('/a')))
        self.assertNotEqual(app.server_name(Path('/a')), app.server_name(Path('/b')))
        sape_gui.activate_running('sape-does-not-exist')   # no running instance: must not raise


if __name__ == '__main__': unittest.main()
