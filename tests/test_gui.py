"""Desktop UI end to end, offscreen: import -> auto analysis -> playlists -> player -> edit -> export plan."""
import os, sys, tempfile, time, unittest, wave
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ['SAPE_AUDIO'] = 'none'      # the player never opens the real audio device in tests
os.environ.setdefault('QT_LOGGING_RULES', 'qt.multimedia.ffmpeg*=false;qt.qpa.fonts=false')
import numpy as np
import sape_analysis as an
import sape_core as c

try:
    from PySide6.QtWidgets import QApplication, QMessageBox
    import sape_gui, sape_theme
    from sape_widgets import LOOP_COLOR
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
        self.w.report = lambda title, r, eject=None: self.reports.append((title, r))   # no modal boxes in tests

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

    def music(self, *rels):
        import numpy as np
        for i, rel in enumerate(rels):
            (self.root / 'music' / rel).parent.mkdir(parents=True, exist_ok=True)
            write_wav(self.root / 'music' / rel, np.full((4410, 2), 0.05 * (i + 1)), 44100)
        ids = c.import_paths(self.w.db, [self.root / 'music'])['ids']
        self.w.refresh(); return ids

    def test_hot_cues_in_player(self):
        tid = self.music('a.wav')[0]
        self.w.db.execute("INSERT INTO analysis(track_id,version,fingerprint,analyzed,bpm,grid_start,cue,duration) "
                          "SELECT id,?,fingerprint,'2026-12-16',120.0,0.1,0.1,0.1 FROM tracks", (an.VERSION,))
        self.w.db.commit(); self.w.refresh()
        self.w.load(self.w.by_id[tid], play=False)
        pos = [2.18]; seeks = []
        self.w.deck.position = lambda: pos[0]
        self.w.seek = lambda sec: seeks.append(sec)
        self.w.quantize_btn.setChecked(True)
        self.w.hot_cue(1)                                    # empty pad: set, snapped to the beat at 2.1 s (grid 0.1 + n·0.5)
        self.assertEqual(c.hot_cues(self.w.db, tid), {1: 2.1})
        self.assertIn('background', self.w.hot_btns[0].styleSheet())
        self.assertEqual(self.w.detail.hot, {1: 2.1}); self.assertEqual(self.w.overview.hot, {1: 2.1})
        self.w.quantize_btn.setChecked(False); pos[0] = 3.012
        self.w.hot_cue(4)                                    # without Q: exactly where it is
        self.assertEqual(c.hot_cues(self.w.db, tid), {1: 2.1, 4: 3.012})
        self.w.hot_cue(1); self.assertEqual(seeks, [2.1])    # set pad: jump
        self.w.hot_cue(1, delete=True)                       # Shift+click / right click: delete
        self.assertEqual(c.hot_cues(self.w.db, tid), {4: 3.012}); self.assertEqual(self.w.hot_btns[0].styleSheet(), '')
        self.w.load(self.w.by_id[tid], play=False)           # reloading shows them again
        self.assertEqual(self.w.detail.hot, {4: 3.012})

    def analysed(self, secs=8.0):
        """One track of `secs` seconds with a 120 BPM grid from 0.1 s and the automatic cue at 0.3 s."""
        import numpy as np
        (self.root / 'music').mkdir(exist_ok=True)
        t = np.arange(int(44100 * secs)) / 44100
        write_wav(self.root / 'music' / 'a.wav', np.stack([np.sin(2 * np.pi * 110 * t) * 0.5] * 2, 1), 44100)
        tid = c.import_paths(self.w.db, [self.root / 'music'])['ids'][0]
        import zlib
        detail = zlib.compress(np.full((int(secs * 100), 3), 120, np.uint8).tobytes())   # flat bands, 100 fps
        self.w.db.execute("INSERT INTO analysis(track_id,version,fingerprint,analyzed,bpm,grid_start,cue,duration,detail,detail_fps) "
                          "SELECT id,?,fingerprint,'2026-12-16',120.0,0.1,0.3,?,?,100.0 FROM tracks", (an.VERSION, secs, detail))
        self.w.db.commit(); self.w.refresh()
        return tid

    def run_for(self, sec):
        t = time.perf_counter()
        while time.perf_counter() - t < sec: self.app.processEvents(); time.sleep(0.002)

    def test_cue_like_on_the_mcx8000(self):
        tid = self.analysed()
        self.w.load(self.w.by_id[tid], play=False)
        self.assertAlmostEqual(self.w.deck.position(), 0.3, places=4)       # loads at the automatic cue
        self.w.cue_down(); self.assertTrue(self.w.deck.is_playing())        # on the cue: plays while held
        self.run_for(0.3); self.assertGreater(self.w.deck.position(), 0.35)
        self.w.cue_up()                                                      # released: back to the cue
        self.assertFalse(self.w.deck.is_playing()); self.assertAlmostEqual(self.w.deck.position(), 0.3, places=4)
        self.w.cue_down(); self.w.play_pause(); self.w.cue_up()              # CUE held + Play: keeps playing
        self.assertTrue(self.w.deck.is_playing())
        self.w.cue_down()                                                    # playing: back to the cue, pause
        self.assertFalse(self.w.deck.is_playing()); self.assertAlmostEqual(self.w.deck.position(), 0.3, places=4)
        # paused elsewhere: the cue moves there (with Q onto the beat), and is saved for the export
        self.w.quantize_btn.setChecked(True); self.w.seek(2.37); self.w.cue_down()
        self.assertEqual(self.w.cue_point(), 2.6); self.assertEqual(self.w.db.execute('SELECT cue FROM tracks').fetchone()[0], 2.6)
        self.assertAlmostEqual(self.w.deck.position(), 2.6, places=4); self.assertEqual(self.w.detail.wf['cue'], 2.6)
        self.w.quantize_btn.setChecked(False); self.w.seek(1.2345); self.w.cue_down()
        self.assertEqual(self.w.cue_point(), 1.2345)                         # without Q: exactly there
        self.w.set_cue(None)                                                 # back to the automatic cue; the deck follows
        self.assertEqual(self.w.cue_point(), 0.3); self.assertAlmostEqual(self.w.deck.position(), 0.3, places=4)
        self.w.set_cue(5.0); self.w.refresh(); self.w.load(self.w.by_id[tid], play=False)
        self.assertAlmostEqual(self.w.deck.position(), 5.0, places=4)       # the next load starts there

    def test_loops(self):
        tid = self.analysed()
        self.w.load(self.w.by_id[tid], play=False)
        self.w.quantize_btn.setChecked(True); self.w.seek(1.08)
        self.w.loop_button(4)                                                # 4 beats at 120 BPM from the beat at 1.1 s
        self.assertEqual(c.track_loop(self.w.db, tid), {'start': 1.1, 'end': 3.1, 'beats': 4})
        self.assertTrue(self.w.deck.loop_active()); self.assertTrue(self.w.detail.loop_on)
        self.assertEqual(self.w.overview.loop['end'], 3.1)
        self.assertIn(LOOP_COLOR, self.w.loop_btns[4].styleSheet())
        self.w.seek(2.9); self.w.deck.play(); self.run_for(0.4)               # plays round: never past the end
        self.assertTrue(1.1 <= self.w.deck.position() < 1.6, self.w.deck.position())
        self.w.loop_button(8)                                                # other size: same start, longer
        self.assertEqual(c.track_loop(self.w.db, tid)['end'], 5.1)
        self.w.loop_button(8)                                                # the lit size again: out of the loop
        self.assertFalse(self.w.deck.loop_active()); self.assertFalse(self.w.detail.loop_on)
        self.assertIsNotNone(self.w.detail.loop)                             # still marked as saved
        self.w.reloop(); self.assertTrue(self.w.deck.loop_active())          # L: back in from the start
        self.w.seek(6.0); self.assertFalse(self.w.deck.loop_active())        # jumping out ends it
        self.w.deck.pause(); self.w.load(self.w.by_id[tid], play=False)      # saved per track, inactive on load
        self.assertEqual(self.w.detail.loop['beats'], 8); self.assertFalse(self.w.deck.loop_active())
        self.w.delete_loop(); self.assertIsNone(c.track_loop(self.w.db, tid)); self.assertIsNone(self.w.detail.loop)

    def test_deep_zoom_shows_the_real_samples(self):
        tid = self.analysed()
        self.w.load(self.w.by_id[tid], play=False); self.run_for(0.3)
        self.w.detail.set_window(0.01); self.assertEqual(self.w.detail.window, 0.25)   # a quarter second at most
        self.w.detail.set_window(100); self.assertEqual(self.w.detail.window, 32.0)
        self.w.detail.set_window(0.25); self.w.resize(1400, 900)
        calls = []
        real = self.w.detail.samples
        self.w.detail.samples = lambda *a: calls.append(a) or real(*a)
        self.w.detail.grab()
        self.assertTrue(calls); mins, maxs = real(*calls[0])
        self.assertGreater(float(np.nanmax(maxs)), 0.5)                     # the sine is there, scaled to its peak
        self.w.detail.set_window(8.0); calls.clear(); self.w.detail.grab()
        self.assertFalse(calls)                                              # zoomed out: the bands only

    def test_playlist_tree_in_sidebar(self):
        from sape_widgets import COL
        a, b, x = self.music('t/a.wav', 't/b.wav', 'x.wav')
        techno = c.create_playlist(self.w.db, 'Techno'); raw = c.create_playlist(self.w.db, 'Raw', techno)
        bounce = c.create_playlist(self.w.db, 'Bounce', techno); rock = c.create_playlist(self.w.db, 'Rock')
        c.add_entries(self.w.db, raw, [a]); c.add_entries(self.w.db, bounce, [b]); self.w.db.commit(); self.w.refresh()
        items = {it.data(0, sape_gui.TRACK_ROLE)[1]: it for it in self.w._nav_items() if (it.data(0, sape_gui.TRACK_ROLE) or ('',))[0] == 'playlist'}
        self.assertEqual(items[raw].parent(), items[techno])
        self.assertEqual(items[techno].text(1), '2')         # counts everything below
        self.w.set_view(techno)
        self.assertEqual({t['id'] for t in self.rows()}, {a, b})
        self.assertIn('2 UNTERPLAYLISTS', self.w.eyebrow.text())
        self.assertFalse(self.w.table.reorder_enabled)       # mixed view: no manual order
        self.w.set_view('unsorted'); self.assertEqual([t['id'] for t in self.rows()], [x])
        self.w.set_view('all')
        names = {t['id']: self.w.proxy.index(r, COL['playlists']).data() for r, t in enumerate(self.rows())}
        self.assertEqual((names[a], names[x]), ('Techno › Raw', ''))
        self.w.search.setText('bounce'); self.assertEqual([t['id'] for t in self.rows()], [b]); self.w.search.clear()
        # moving: drag and drop ends in move_playlist
        self.w.nav.playlistMoved.emit(raw, rock)
        self.assertEqual(self.w.playlist(raw)['parent_id'], rock)
        self.w.move_playlist(rock, raw)                      # into its own child: refused, nothing changes
        self.assertIsNone(self.w.playlist(rock)['parent_id'])
        self.w.move_playlist(raw, None); self.assertIsNone(self.w.playlist(raw)['parent_id'])
        # removing in a parent view removes from the sub-playlists too
        self.w.set_view(techno); self.select(b); self.w.remove_selected()
        self.assertEqual(self.w.playlist(bounce)['track_ids'], [])
        # collapsed folders stay collapsed
        c.move_playlist(self.w.db, raw, techno); self.w.refresh()
        item = next(it for it in self.w._nav_items() if it.data(0, sape_gui.TRACK_ROLE) == ('playlist', techno, False))
        item.setExpanded(False); self.w.refresh()
        item = next(it for it in self.w._nav_items() if it.data(0, sape_gui.TRACK_ROLE) == ('playlist', techno, False))
        self.assertFalse(item.isExpanded())

    def test_playlists_from_folders_dialog(self):
        self.music('Techno/Raw/a.wav', 'Techno/Bounce/b.wav', 'Rock/c.wav')
        d = sape_gui.FolderPlaylistsDialog(self.w, self.w.tracks, self.root / 'music')
        self.assertIn('3 Tracks → 2 Playlist(s)', d.preview.text())
        self.assertIn('music › Techno  (2)', d.preview.text())
        d.depth.setValue(2); self.assertIn('music › Techno › Raw  (1)', d.preview.text())
        d.folder.setText(str(self.root / 'nope')); self.assertFalse(d.ok.isEnabled())

    def test_version_and_changelog(self):
        v = sape_gui.VERSION
        self.assertIn(f'VERSION {v}', self.w.version_label.text())   # the exact version, not only 0.6
        self.assertIn(v, self.w.windowTitle())
        self.w.version_label.clicked.emit()
        dlg = self.w.changelog_dlg
        self.assertTrue(dlg.isVisible())
        self.assertIn(f'{v} · ', dlg.text.toPlainText())
        dlg.close()
        # first start of this version (also when coming from a build that stored nothing): shown once
        self.assertIsNotNone(self.w.whats_new())
        self.assertEqual(self.w.settings.value('app/version'), v)
        self.w.changelog_dlg.close()
        self.assertIsNone(self.w.whats_new())
        self.w.settings.setValue('app/version', '0.6.5')
        self.assertIn('von 0.6.5 auf', self.w.whats_new().findChild(sape_gui.QLabel).text())
        self.w.changelog_dlg.close()
        self.w.settings.setValue('app/version', '9.0.0')   # an older build started after a newer one
        self.assertIsNone(self.w.whats_new())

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
        self.assertAlmostEqual(self.w.deck.position(), self.w.cue_point(), places=4)   # loaded at the cue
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

        # export plan: the three 22.05 kHz WAVs become plain WAVs, target is required
        e = sape_gui.ExportDialog(self.w, self.w.db, self.w.playlists, [], preselect=[pid])
        self.assertIn('3 Tracks', e.plan.text())
        self.assertIn('3 → WAV 16 bit / 44.1 kHz', e.plan.text())
        e.convert.setChecked(False)
        self.assertIn('3 Track(s) werden unverändert kopiert und laufen am MCX8000 eventuell nicht', e.plan.text())
        self.assertNotIn('AIFF', e.plan.text())   # that note is for 44.1 kHz AIFFs the MCX8000 plays
        e.convert.setChecked(True)
        self.assertFalse(e.go.isEnabled())
        e.target.setText(str(self.root))
        self.assertTrue(e.go.isEnabled())
        native_target = self.root / 'stick'; (native_target / 'DENONDJ2').mkdir(parents=True)
        native = sape_gui.ExportDialog(self.w, self.w.db, self.w.playlists, [], preselect=[pid], mode='native')
        native.target.setText(str(native_target))
        self.assertEqual(native.existing_mode.currentData(), 'merge')
        self.assertTrue(native.go.isEnabled())
        self.assertIn('wird ergänzt', native.plan.text())
        native.existing_mode.setCurrentIndex(native.existing_mode.findData('replace'))
        self.assertTrue(native.go.isEnabled())
        self.assertIn('wird ersetzt', native.plan.text())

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
        self.w.deck.set_volume(0); self.w.resize(1470, 920); self.w.show(); self.app.processEvents()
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

    def test_location_and_added_columns(self):
        # where a track lies and when it was added: shown, sortable, searchable, also on the stick
        import numpy as np
        from unittest import mock
        from datetime import datetime
        from PySide6.QtCore import Qt
        from sape_widgets import COL
        import sape_mcx_export as native
        for i, folder in enumerate(('Alpha', 'Beta')):
            (self.root / 'music' / folder).mkdir(parents=True)
            write_wav(self.root / 'music' / folder / f'{folder.lower()}.wav', np.full((4410, 2), 0.1 * (i + 1)), 44100)
        c.import_paths(self.w.db, [self.root / 'music'])
        added = {'Alpha': '2026-12-16T08:00:00+00:00', 'Beta': '2026-01-05T10:00:00+00:00'}
        for folder, iso in added.items():
            self.w.db.execute('UPDATE tracks SET added=? WHERE path LIKE ?', (iso, f'%/{folder}/%'))
        self.w.db.commit(); self.w.refresh()
        hh = self.w.table.horizontalHeader()
        self.assertFalse(hh.isSectionHidden(COL['path'])); self.assertFalse(hh.isSectionHidden(COL['added']))
        def column(key): return [self.w.proxy.index(r, COL[key]).data() for r in range(self.w.proxy.rowCount())]
        local = {f: datetime.fromisoformat(iso).astimezone().strftime('%d.%m.%Y %H:%M') for f, iso in added.items()}
        self.w.table.sortByColumn(COL['added'], Qt.SortOrder.AscendingOrder)
        self.assertEqual(column('added'), [local['Beta'], local['Alpha']])
        self.assertTrue(column('path')[0].endswith('/Beta/beta.wav'))
        self.w.table.sortByColumn(COL['path'], Qt.SortOrder.AscendingOrder)
        self.assertTrue(column('path')[0].endswith('/Alpha/alpha.wav'))
        self.w.search.setText('beta'); self.assertEqual(self.w.proxy.rowCount(), 1)
        self.w.search.setText(local['Alpha'][:10]); self.assertEqual(column('path')[0][-9:], 'alpha.wav')
        self.w.search.setText('2026-01-05'); self.assertEqual(self.w.proxy.rowCount(), 1)
        self.w.search.clear(); self.assertEqual(self.w.proxy.rowCount(), 2)
        self.select(self.rows()[1]['id'])
        with mock.patch.object(sape_gui, 'reveal') as reveal:
            self.w.table._double_clicked(self.w.proxy.index(1, COL['path']))
        reveal.assert_called_once_with(self.rows()[1]['path'])

        # the stick view: path and date added, sorting keeps rows and tracks together
        stick = self.root / 'STICK'; stick.mkdir()
        pid = c.create_playlist(self.w.db, 'Set'); c.add_entries(self.w.db, pid, [t['id'] for t in self.rows()]); self.w.db.commit()
        native.export_native(self.w.db, stick, [pid])
        d = sape_gui.StickDialog(self.w, str(stick), [])
        headers = [d.table.horizontalHeaderItem(i).text() for i in range(d.table.columnCount())]
        col = {h: i for i, h in enumerate(headers)}
        self.assertIn('Pfad', col); self.assertIn('Hinzugefügt', col)
        d.table.sortByColumn(col['Hinzugefügt'], Qt.SortOrder.DescendingOrder)
        dates = [d.table.item(r, col['Hinzugefügt']).text() for r in range(d.table.rowCount())]
        expect = [datetime.fromisoformat(added[f]).astimezone().strftime('%d.%m.%Y') for f in ('Alpha', 'Beta')]
        self.assertEqual(dates, expect)
        self.assertTrue(d.table.item(0, col['Pfad']).text().startswith('DENONDJ2/DDJ_MUSIC/'))
        first_title = d.table.item(0, col['Titel']).text()
        with mock.patch.object(sape_gui, 'reveal') as reveal:
            d.reveal_row(0, 0)
        self.assertIn(first_title, reveal.call_args[0][0])
        d.search.setText('beta'); self.assertEqual([d.table.isRowHidden(r) for r in range(2)].count(False), 1)
        d.close()

    def test_quality_labels(self):
        q = lambda **t: c.quality({'path': 'x' + t.pop('ext'), **t})[0]
        self.assertEqual(q(ext='.mp3', codec='mp3', rate=44100, channels=2, bitrate=320000), 'MP3 320 kbps')
        self.assertEqual(q(ext='.flac', codec='flac', rate=96000, bits=24, channels=2, bitrate=0), 'FLAC 24/96')
        self.assertEqual(q(ext='.aiff', codec='pcm_s16be', rate=44100, bits=16, channels=2), 'AIFF 16/44.1')
        self.assertEqual(q(ext='.m4a', codec='aac', rate=44100, channels=2, bitrate=None), 'AAC')

    @unittest.skipUnless(os.environ.get('SAPE_MCX_REF') and Path(os.environ['SAPE_MCX_REF']).is_dir(),
                         'SAPE_MCX_REF fehlt')
    def test_stick_viewer_reads_playlists(self):
        d = sape_gui.StickDialog(self.w, os.environ['SAPE_MCX_REF'], [])
        self.assertIn('7 Tracks', d.summary.text())
        self.assertEqual([d.tabs.tabText(i) for i in range(d.tabs.count())][0], 'Playlists')
        self.assertTrue(d.tabs.tabText(1).startswith('Dateien ('))
        self.assertEqual(d.playlists.count(), 2)
        d.playlists.setCurrentRow(1)
        self.assertEqual([int(d.table.item(r, 1).text()) for r in range(d.table.rowCount())],
                         [6, 4, 7, 2, 5, 3, 1])
        self.assertEqual(d.table.item(0, 2).text(), 'Proktah - Daydreams VIP')
        tracks, other = d.file_groups['audio'], d.file_groups['other']
        self.assertEqual(tracks.childCount() + other.childCount(), len(d.file_rows))
        self.assertEqual(tracks.childCount(), 7)
        self.assertTrue(tracks.isExpanded()); self.assertFalse(other.isExpanded())
        self.assertGreater(other.childCount(), 3)
        self.assertEqual(other.child(0).text(0), 'test.dpl')
        self.assertIn('DENONDJ2/.PLAYLIST/test.dpl', other.child(0).text(4))
        d.close()

    def test_stick_files_view_works_without_library(self):
        folder = self.root / 'loose files'; (folder / 'sub').mkdir(parents=True)
        (folder / 'sub' / 'track.flac').write_bytes(b'not really audio')
        (folder / 'notes.txt').write_text('hello')
        (folder / '.DS_Store').write_bytes(b'junk')
        d = sape_gui.StickDialog(self.w, str(folder), [])
        self.assertIsNone(d.library)
        self.assertEqual(d.tabs.currentIndex(), 1)
        self.assertEqual([r['rel'] for r in d.file_rows], ['notes.txt', 'sub/track.flac'])
        self.assertEqual([r['audio'] for r in d.file_rows], [False, True])
        # Music first and open, everything else in a closed second group.
        tracks, other = d.file_groups['audio'], d.file_groups['other']
        self.assertEqual(d.file_tree.indexOfTopLevelItem(tracks), 0)
        self.assertEqual((tracks.text(0), other.text(0)), ('Tracks  (1)', 'Weitere Dateien  (1)'))
        self.assertEqual([tracks.child(0).text(0), other.child(0).text(0)], ['track.flac', 'notes.txt'])
        self.assertTrue(tracks.isExpanded()); self.assertFalse(other.isExpanded())
        self.assertEqual(d.tabs.tabText(1), 'Dateien (1 Tracks)')
        self.assertEqual(d.file_shown.text(), '2 von 2 Dateien')
        d.file_search.setText('notes')
        self.assertEqual(d.file_shown.text(), '1 von 2 Dateien')
        self.assertEqual((tracks.text(0), other.text(0)), ('Tracks  (0 von 1)', 'Weitere Dateien  (1 von 1)'))
        self.assertEqual([label for label, _records in d.copy_scopes()], ['Alle gefundenen Dateien'])
        d.file_search.clear()
        # Group headers cannot be selected; only files count.
        tracks.setSelected(True)
        self.assertEqual(d.file_now.text(), 'Keine Datei gewählt')
        other.child(0).setSelected(True)
        self.assertEqual(d.file_now.text(), 'notes.txt')
        d.file_tree.clearSelection(); tracks.child(0).setSelected(True)
        self.assertEqual(d.file_now.text(), 'sub/track.flac')
        self.assertTrue(d.file_reveal_btn.isEnabled())
        self.assertTrue(d.file_copy_btn.isEnabled())
        scopes = d.copy_scopes()
        # The selection equals "Alle Tracks" here, so that duplicate is dropped.
        self.assertEqual([label for label, _records in scopes], ['Auswahl', 'Alle Dateien'])
        self.assertEqual([r['name'] for r in scopes[1][1]], ['notes.txt', 'track.flac'])
        copy_dialog = sape_gui.StickCopyDialog(d, str(folder), scopes, self.root / 'copied')
        self.assertEqual([r['name'] for r in copy_dialog.records()], ['track.flac'])
        self.assertTrue(copy_dialog.go.isEnabled())
        copy_dialog.close()
        bad_dialog = sape_gui.StickCopyDialog(d, str(folder), scopes, folder / 'inside')
        self.assertFalse(bad_dialog.go.isEnabled())
        self.assertIn('nicht im Stick-Ordner', bad_dialog.plan.text())
        bad_dialog.close()
        other.child(0).setSelected(True)
        self.assertEqual(d.file_now.text(), '2 Dateien ausgewählt')
        self.assertFalse(d.file_reveal_btn.isEnabled())
        self.assertEqual([label for label, _records in d.copy_scopes()], ['Auswahl', 'Alle Tracks'])
        d.close()

    def test_stick_copy_worker(self):
        from unittest import mock
        folder = self.root / 'copy source'; (folder / 'sub').mkdir(parents=True)
        (folder / 'sub' / 'track.flac').write_bytes(b'not really audio')
        (folder / 'notes.txt').write_text('hello')
        d = sape_gui.StickDialog(self.w, str(folder), [])
        target = self.root / 'copy target'
        with mock.patch.object(sape_gui.QMessageBox, 'exec', return_value=0):
            d.start_file_copy(list(d.file_rows), target, True, False)
            end = time.time() + 10
            while d.copy_thread is not None and time.time() < end:
                self.app.processEvents(); time.sleep(0.01)
        self.assertIsNone(d.copy_thread)
        self.assertEqual((target / 'notes.txt').read_text(), 'hello')
        self.assertEqual((target / 'sub' / 'track.flac').read_bytes(), b'not really audio')
        d.close()

    # Never let a test run the real diskutil: the developer's stick may be plugged in.
    def fake_stick(self):
        stick = self.root / 'STICK'; (stick / 'DENONDJ2').mkdir(parents=True)
        self.w.volumes = [{'path': str(stick), 'name': 'STICK', 'free': 5_000_000_000, 'total': 8_000_000_000}]
        self.w.build_nav()
        return str(stick)

    def wait_eject(self):
        end = time.time() + 20
        while self.w.eject_proc is not None and time.time() < end:
            self.app.processEvents(); time.sleep(0.01)
        self.assertIsNone(self.w.eject_proc)

    def test_eject_from_sidebar(self):
        from unittest import mock
        from PySide6.QtWidgets import QToolButton
        stick = self.fake_stick()
        item = next(it for it in self.w._nav_items() if (it.data(0, sape_gui.TRACK_ROLE) or ('',))[0] == 'device')
        button = self.w.nav.itemWidget(item, 1).findChild(QToolButton, 'eject')
        self.assertEqual(button.text(), '⏏')
        ok = [sys.executable, '-c', 'print("Disk ejected")']
        with mock.patch.object(c, 'eject_command', return_value=ok) as command, \
             mock.patch.object(self.w, 'refresh_devices') as refreshed:
            button.click(); self.wait_eject()
        command.assert_called_once_with(stick)
        refreshed.assert_called_once()
        self.assertIn('STICK ausgeworfen', self.w.status_text.text())

    def test_eject_failure_and_busy_job(self):
        from unittest import mock
        stick = self.fake_stick()
        busy = [sys.executable, '-c', 'import sys; print("Unmount of disk4 failed: Unmount was dissented by PID 42 (/System/Library/Frameworks/Metadata.framework/mds)"); sys.exit(1)']
        shown = []
        with mock.patch.object(c, 'eject_command', return_value=busy), \
             mock.patch.object(QMessageBox, 'exec',
                               new=lambda box: shown.append((box.text(), box.informativeText(), box.detailedText())) or 0):
            self.w.eject(stick); self.wait_eject()
        self.assertEqual(shown[0][0], 'STICK wurde nicht ausgeworfen.')
        self.assertIn('noch benutzt, von „mds“', shown[0][1])
        self.assertIn('dissented by PID 42', shown[0][2])
        # While an export (or any job) runs, nothing is ejected.
        self.w.job = mock.Mock(label='MCX8000-Export')
        try:
            with mock.patch.object(c, 'eject_command') as command, \
                 mock.patch.object(QMessageBox, 'information', return_value=0) as info:
                self.w.eject(stick)
            command.assert_not_called(); info.assert_called_once()
            self.assertIn('MCX8000-Export', info.call_args[0][2])
        finally:
            self.w.job = None
        # A folder that is no mounted drive is refused by the real helper.
        with mock.patch.object(QMessageBox, 'warning', return_value=0) as warn:
            self.w.eject(stick)
        warn.assert_called_once(); self.assertIsNone(self.w.eject_proc)

    def test_eject_from_stick_view_and_export_report(self):
        from unittest import mock
        stick = self.fake_stick()
        d = sape_gui.StickDialog(self.w, str(Path(stick) / 'DENONDJ2'), self.w.volumes)
        self.assertTrue(d.eject_btn.isEnabled())
        d.request_eject()
        self.assertEqual(d.eject_target, stick)
        d.close()
        other = sape_gui.StickDialog(self.w, str(self.root), [])
        self.assertFalse(other.eject_btn.isEnabled())
        other.close()
        # The export summary offers the eject button and triggers it.
        with mock.patch.object(self.w, 'eject') as eject, \
             mock.patch.object(QMessageBox, 'exec', return_value=0), \
             mock.patch.object(QMessageBox, 'clickedButton',
                               new=lambda box: next(b for b in box.buttons() if 'auswerfen' in b.text())):
            sape_gui.MainWindow.report(self.w, 'Export abgeschlossen', {'tracks': 2}, eject=stick)
        eject.assert_called_once_with(stick)
        self.assertEqual(c.volume_for(Path(stick) / 'DENONDJ2' / 'x.wav', self.w.volumes), stick)
        self.assertIsNone(c.volume_for(str(stick) + '2', self.w.volumes))


    # ----- 0.9: sorting with the keyboard, quick keys, drop marking, export order, M3U, backups -----
    def sorting_setup(self):
        a, b, x = self.music('a.wav', 'b.wav', 'x.wav')
        techno = c.create_playlist(self.w.db, 'Techno'); raw = c.create_playlist(self.w.db, 'Raw', techno)
        rock = c.create_playlist(self.w.db, 'Rock')
        self.w.refresh(); self.w.resize(1300, 860); self.w.show(); self.w.activateWindow(); self.app.processEvents()
        return a, b, x, techno, raw, rock

    def key(self, widget, key, mod=None):
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        QTest.keyClick(widget, key, mod or Qt.KeyboardModifier.NoModifier); self.app.processEvents()

    def test_sort_into_playlists_with_the_keyboard(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        a, b, x, techno, raw, rock = self.sorting_setup()
        self.w.set_view('unsorted'); self.w.focus_table()
        first, second = [t['id'] for t in self.rows()][:2]
        self.assertEqual(self.w.table.selected_ids(), [first])
        self.key(self.w.table, Qt.Key.Key_Right)                      # →: the list of playlists opens
        pop = self.w.sort_pop; self.assertTrue(pop.isVisible())
        QTest.keyClicks(pop.filter, 'raw'); self.app.processEvents()
        self.assertEqual(pop.list.count(), 1); self.assertIn('Techno › Raw', pop.list.item(0).text())
        self.key(pop.filter, Qt.Key.Key_Return)                       # Enter: in, closed, on to the next track
        self.assertFalse(pop.isVisible())
        self.assertEqual(self.w.playlist(raw)['track_ids'], [first])
        self.assertNotIn(first, [t['id'] for t in self.rows()])       # gone from "not sorted in"
        self.assertEqual(self.w.table.selected_ids(), [second])
        self.assertIs(self.w.nav.drop_target, self.w.nav.item_for('playlist', raw))   # the target lights up
        # → then → again: the last used playlist is preselected
        self.key(self.w.table, Qt.Key.Key_Right); pop = self.w.sort_pop
        self.assertIn('Raw', pop.list.currentItem().text())
        self.key(pop.filter, Qt.Key.Key_Right)
        self.assertEqual(self.w.playlist(raw)['track_ids'], [first, second])
        # ⇧Enter: in, and the list stays open for a second playlist
        last = self.w.table.selected_ids()[0]
        self.key(self.w.table, Qt.Key.Key_Right); pop = self.w.sort_pop
        QTest.keyClicks(pop.filter, 'rock'); self.key(pop.filter, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
        self.assertTrue(pop.isVisible()); self.assertIn('✓', pop.list.currentItem().text())
        self.key(pop.filter, Qt.Key.Key_Escape); self.assertFalse(pop.isVisible())
        self.assertEqual(self.w.playlist(rock)['track_ids'], [last])
        # a playlist that has the tracks already: Enter takes them out again; ⌘Z puts them back
        self.w.set_view(rock); self.w.focus_table()
        self.key(self.w.table, Qt.Key.Key_Right); pop = self.w.sort_pop
        self.assertIn('✓', pop.list.currentItem().text())
        self.key(pop.filter, Qt.Key.Key_Return)
        self.assertEqual(self.w.playlist(rock)['track_ids'], [])
        self.w.undo(); self.assertEqual(self.w.playlist(rock)['track_ids'], [last])
        self.w.undo(); self.assertEqual(self.w.playlist(rock)['track_ids'], [])          # the ⇧Enter before
        # a new name makes a new playlist
        self.w.set_view('all'); self.w.focus_table()
        self.key(self.w.table, Qt.Key.Key_Right); pop = self.w.sort_pop
        QTest.keyClicks(pop.filter, 'Hip Hop'); self.assertIn('Neue Playlist „Hip Hop“', pop.list.currentItem().text())
        self.key(pop.filter, Qt.Key.Key_Return)
        new = next(p for p in self.w.playlists if p['name'] == 'Hip Hop'); self.assertEqual(len(new['track_ids']), 1)
        # ↑/↓ move in the list; ← in the empty filter goes back without changes
        self.key(self.w.table, Qt.Key.Key_Right); pop = self.w.sort_pop
        self.assertIn('Hip Hop', pop.list.currentItem().text())                         # the last used one
        row = pop.list.currentRow(); self.key(pop.filter, Qt.Key.Key_Down); self.assertEqual(pop.list.currentRow(), row + 1)
        self.key(pop.filter, Qt.Key.Key_Up); self.assertEqual(pop.list.currentRow(), row)
        before = {p['id']: list(p['track_ids']) for p in self.w.playlists}
        self.key(pop.filter, Qt.Key.Key_Left); self.assertFalse(pop.isVisible())
        self.assertEqual({p['id']: list(p['track_ids']) for p in self.w.playlists}, before)
        # the quick keys work inside the list as well
        self.w.set_quick_key(rock, 7); self.w.focus_table(); sel = self.w.table.selected_ids()
        self.key(self.w.table, Qt.Key.Key_Right); pop = self.w.sort_pop
        self.key(pop.filter, Qt.Key.Key_7, Qt.KeyboardModifier.ControlModifier)
        self.assertFalse(pop.isVisible()); self.assertEqual(self.w.playlist(rock)['track_ids'], sel)

    def test_quick_keys_energy_keys_and_hot_cue_keys(self):
        from PySide6.QtCore import Qt
        a, b, x, techno, raw, rock = self.sorting_setup()
        self.w.set_quick_key(raw, 3)
        item = self.w.nav.item_for('playlist', raw)
        self.assertTrue(item.text(1).startswith(sape_gui.quick_text(3)))
        self.w.set_view('all'); self.w.focus_table()
        top, nxt = [t['id'] for t in self.rows()][:2]
        self.key(self.w.table, Qt.Key.Key_3, Qt.KeyboardModifier.ControlModifier)      # ⌘3: in at once, no question
        self.assertEqual(self.w.playlist(raw)['track_ids'], [top])
        self.assertEqual(self.w.table.selected_ids(), [nxt])
        self.key(self.w.table, Qt.Key.Key_5, Qt.KeyboardModifier.ControlModifier)      # no playlist has ⌘5
        self.assertIn('gehört noch keiner Playlist', self.w.status_text.text())
        self.key(self.w.table, Qt.Key.Key_E); self.key(self.w.table, Qt.Key.Key_4)    # E, 4: energy
        self.assertEqual(self.w.by_id[nxt]['energy'], 4)
        self.key(self.w.table, Qt.Key.Key_1)                                            # 1 alone: still hot cue 1
        self.assertIn('Hot Cues', self.w.status_text.text())
        self.assertEqual(self.w.by_id[nxt]['energy'], 4)
        self.w.set_quick_key(rock, 3)                                                   # a key moves to the new playlist
        self.assertIsNone(self.w.playlist(raw)['quick_key']); self.assertEqual(self.w.playlist(rock)['quick_key'], 3)

    def test_sidebar_search_and_jumps_with_the_keyboard(self):
        from PySide6.QtCore import Qt
        a, b, x, techno, raw, rock = self.sorting_setup()
        jumps = []; self.w.jump = lambda beats: jumps.append(beats)
        self.w.focus_table()
        self.key(self.w.table, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)     # ⇧→ jumps, → would sort
        self.key(self.w.table, Qt.Key.Key_Left, Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(jumps, [8, -8]); self.assertIsNone(self.w.sort_pop)
        self.key(self.w.table, Qt.Key.Key_Left)                                          # ←: to the sidebar
        self.assertIs(QApplication.focusWidget(), self.w.nav)
        self.assertEqual(self.w.nav.currentItem().data(0, sape_gui.TRACK_ROLE)[1], 'all')
        self.key(self.w.nav, Qt.Key.Key_Down)                                            # the view follows at once
        self.assertEqual(self.w.view, 'recent')
        for _ in range(4): self.key(self.w.nav, Qt.Key.Key_Down)
        self.assertEqual(self.w.view, rock)                                              # the heading is skipped
        self.key(self.w.nav, Qt.Key.Key_Down); self.assertEqual(self.w.view, techno)
        self.key(self.w.nav, Qt.Key.Key_Left)                                            # closes the folder
        self.assertFalse(self.w.nav.item_for('playlist', techno).isExpanded())
        self.key(self.w.nav, Qt.Key.Key_Right)                                           # opens it again
        self.assertTrue(self.w.nav.item_for('playlist', techno).isExpanded())
        self.key(self.w.nav, Qt.Key.Key_Down); self.assertEqual(self.w.view, raw)
        self.key(self.w.nav, Qt.Key.Key_Return)                                          # back into the list
        self.assertIs(QApplication.focusWidget(), self.w.table)
        self.w.search.setFocus(); self.w.search.setText('zzz'); self.app.processEvents()
        self.key(self.w.search, Qt.Key.Key_Escape)                                       # Esc: search cleared, back in the list
        self.assertEqual(self.w.search.text(), ''); self.assertIs(QApplication.focusWidget(), self.w.table)

    def test_dragging_tracks_marks_the_target_playlist(self):
        from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt
        from PySide6.QtGui import QDragMoveEvent, QDropEvent
        from sape_widgets import TRACK_MIME
        import json
        a, b, x, techno, raw, rock = self.sorting_setup()
        nav = self.w.nav
        md = QMimeData(); md.setData(TRACK_MIME, json.dumps([a, b]).encode())
        def at(item): return nav.visualItemRect(item).center()
        def move(pos):
            e = QDragMoveEvent(QPointF(pos), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            nav.dragMoveEvent(e); return e.isAccepted()
        rock_item, all_item = nav.item_for('playlist', rock), nav.item_for('view', 'all')
        self.assertTrue(move(at(rock_item))); self.assertIs(nav.drop_target, rock_item)
        self.assertFalse(move(at(all_item))); self.assertIsNone(nav.drop_target)       # no playlist: nothing marked
        techno_item = nav.item_for('playlist', techno); techno_item.setExpanded(False)
        self.assertTrue(move(at(techno_item))); self.assertIs(nav.drop_target, techno_item)
        self.run_for(nav.EXPAND_AFTER / 1000 + 0.2)
        self.assertTrue(techno_item.isExpanded())                                        # a closed folder opens while hovering
        raw_item = nav.item_for('playlist', raw)
        self.assertTrue(move(at(raw_item)))
        nav.grab()                                                                       # paints the mark without errors
        nav.dropEvent(QDropEvent(QPointF(at(raw_item)), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        self.assertEqual(self.w.playlist(raw)['track_ids'], [a, b])
        self.assertIs(nav.drop_target, nav.item_for('playlist', raw))                   # still marked after the sidebar was rebuilt
        self.run_for(nav.FLASH / 1000 + 0.2); self.assertIsNone(nav.drop_target)
        self.w.undo(); self.assertEqual(self.w.playlist(raw)['track_ids'], [])         # a drop can be undone too

    def test_export_dialog_sets_the_order_per_playlist(self):
        a, b, x, techno, raw, rock = self.sorting_setup()
        d = sape_gui.ExportDialog(self.w, self.w.db, self.w.playlist_order(), [], preselect=[techno, raw])
        boxes = {it.data(0, sape_gui.TRACK_ROLE): d.tree.itemWidget(it, 1) for it in sape_gui.tree_items(d.tree)}
        bpm = next(lg['id'] for lg in c.sort_logics(self.w.db) if lg['name'] == 'BPM aufsteigend')
        self.assertEqual(boxes[raw].currentText(), f'↳ {c.ORDER_NAME}')
        boxes[techno].setCurrentIndex(boxes[techno].findData(bpm)); self.app.processEvents()
        self.assertEqual(self.w.db.execute('SELECT export_sort FROM playlists WHERE id=?', (techno,)).fetchone()[0], bpm)
        boxes = {it.data(0, sape_gui.TRACK_ROLE): d.tree.itemWidget(it, 1) for it in sape_gui.tree_items(d.tree)}
        self.assertEqual(boxes[raw].currentText(), '↳ BPM aufsteigend')
        self.assertIsNone(d.sort_override())
        d.sort_all.setCurrentIndex(d.sort_all.findData(0))                                # one order for this export
        self.assertEqual(d.sort_override(), 0); self.assertFalse(boxes[raw].isEnabled())
        d.close()
        self.w.refresh(); self.w.set_view(raw)
        self.assertIn('beim Export sortiert: BPM aufsteigend', self.w.stats.text())

    def test_m3u_export_from_the_window(self):
        from unittest import mock
        a, b, x, techno, raw, rock = self.sorting_setup()
        c.add_entries(self.w.db, raw, [a, b]); self.w.db.commit(); self.w.refresh()
        out = self.root / 'm3u'
        self.w.settings.setValue('m3u/folder', str(out))
        d = sape_gui.M3UDialog(self.w, self.w.db, self.w.playlist_order(), self.w.settings, [raw])
        self.assertIn('2 Einträge', d.plan.text()); self.assertIn('Techno - Raw.m3u', d.plan.text())
        self.assertIn('wird angelegt', d.plan.text())
        d.check_all(sape_gui.Qt.CheckState.Checked); self.assertIn('3 Datei(en)', d.plan.text())
        d.close()
        with mock.patch.object(sape_gui.M3UDialog, 'exec', lambda dlg: (dlg.check(), dlg.result())[1]), \
             mock.patch.object(sape_gui.QMessageBox, 'exec', lambda box: 0):
            self.w.m3u_dialog(preselect=[raw])
        lines = (out / 'Techno - Raw.m3u').read_text(encoding='utf-8').splitlines()
        self.assertEqual(lines[0], '#EXTM3U'); self.assertEqual(lines[2], '../music/a.wav')
        self.assertEqual(sorted(p.name for p in out.iterdir()), ['Techno - Raw.m3u'])

    def test_backups_from_the_window(self):
        import sape_backup as sbk
        a, b, x, techno, raw, rock = self.sorting_setup()
        made = self.w.backup_now()
        self.assertEqual(sbk.parse(made)['kind'], 'manual')
        d = sape_gui.BackupDialog(self.w); self.assertEqual(d.list.topLevelItemCount(), 1)
        self.assertIn('3 Tracks · 3 Playlists', d.list.topLevelItem(0).text(3)); d.close()
        self.w.delete_playlist = None
        c.delete_playlist(self.w.db, techno); c.add_entries(self.w.db, rock, [a]); self.w.db.commit(); self.w.refresh()
        self.w.sort_into(rock, [b])                                                       # something to undo
        self.w.confirm_restore = lambda *args: False
        self.assertFalse(self.w.restore_backup(made)); self.assertEqual(len(self.w.playlists), 1)
        self.w.confirm_restore = lambda *args: True
        self.assertTrue(self.w.restore_backup(made))
        self.assertEqual(sorted(p['name'] for p in self.w.playlists), ['Raw', 'Rock', 'Techno'])
        self.assertEqual(self.w.playlist(rock)['track_ids'], [])
        self.assertFalse(self.w.undo_stack)
        kinds = [x['kind'] for x in sbk.list_backups(*self.w.backup_folders())]
        self.assertIn('restore', kinds)                                                   # the state before is kept
        # automatic: once, then not again until a day has passed
        self.w.auto_backup(); self.assertIsNone(self.w.backup_job)                        # a backup is only a moment old
        for f in sbk.default_folder(self.data).iterdir(): f.unlink()
        self.w.auto_backup(); self.assertIsNotNone(self.w.backup_job)
        end = time.time() + 20
        while self.w.backup_job and time.time() < end: self.app.processEvents(); time.sleep(0.01)
        self.assertEqual([x['kind'] for x in sbk.list_backups(*self.w.backup_folders())], ['auto'])

    def test_instance_name_is_per_library(self):
        import app
        self.assertEqual(app.server_name(Path('/a')), app.server_name(Path('/a')))
        self.assertNotEqual(app.server_name(Path('/a')), app.server_name(Path('/b')))
        sape_gui.activate_running('sape-does-not-exist')   # no running instance: must not raise


if __name__ == '__main__': unittest.main()
