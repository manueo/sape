"""Sort logics (order on export), quick keys, undo helpers and the M3U export."""
import contextlib, json, os, sys, tempfile, unittest, wave
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sape_core as c


def track(tid, **kw):
    t = {'id': tid, 'title': '', 'artist': '', 'album': '', 'genre': '', 'tags': '', 'bpm': None, 'musical_key': '',
         'energy': 0, 'duration': None, 'added': '2026-12-01T10:00:00+00:00', 'path': f'/m/{tid}.mp3'}
    t.update(kw); return t


def ids(tracks): return [t['id'] for t in tracks]


class SortTracks(unittest.TestCase):
    def test_empty_values_go_last_in_both_directions_and_ties_keep_the_order(self):
        ts = [track(1, bpm=128), track(2, bpm=None), track(3, bpm=120), track(4, bpm=128), track(5, bpm=None)]
        self.assertEqual(ids(c.sort_tracks(ts, [['bpm', 'asc']])), [3, 1, 4, 2, 5])
        self.assertEqual(ids(c.sort_tracks(ts, [['bpm', 'desc']])), [1, 4, 3, 2, 5])   # 1 before 4: stable
        self.assertEqual(ids(c.sort_tracks(ts, [])), [1, 2, 3, 4, 5])                  # playlist order

    def test_several_levels(self):
        ts = [track(1, artist='B', title='z'), track(2, artist='a', title='y'), track(3, artist='b', title='x'),
              track(4, artist='A', title='w')]
        self.assertEqual(ids(c.sort_tracks(ts, [['artist', 'asc'], ['title', 'asc']])), [4, 2, 3, 1])
        self.assertEqual(ids(c.sort_tracks(ts, [['artist', 'desc'], ['title', 'asc']])), [3, 1, 4, 2])
        self.assertEqual(ids(c.sort_tracks(ts, [['artist', 'asc'], ['position', 'desc']])), [4, 2, 3, 1])

    def test_text_ignores_case_and_accents_and_counts_numbers(self):
        ts = [track(1, title='Track 10'), track(2, title='track 2'), track(3, title='Älter'), track(4, title='Zebra'),
              track(5, title='')]
        self.assertEqual(ids(c.sort_tracks(ts, [['title', 'asc']])), [3, 2, 1, 4, 5])

    def test_key_energy_file_added(self):
        ts = [track(1, musical_key='Am'), track(2, musical_key='1B'), track(3, musical_key='G#m'), track(4, musical_key='')]
        self.assertEqual(ids(c.sort_tracks(ts, [['key', 'asc']])), [3, 2, 1, 4])        # 1A, 1B, 8A, none
        ts = [track(1, energy=0), track(2, energy=5), track(3, energy=2)]
        self.assertEqual(ids(c.sort_tracks(ts, [['energy', 'desc']])), [2, 3, 1])      # 0 = not set: last
        ts = [track(1, path='/x/b 10.wav'), track(2, path='/a/b 9.wav')]
        self.assertEqual(ids(c.sort_tracks(ts, [['file', 'asc']])), [2, 1])
        ts = [track(1, added='2026-12-02T09:00:00+00:00'), track(2, added='2026-12-03T09:00:00+00:00')]
        self.assertEqual(ids(c.sort_tracks(ts, [['added', 'desc']])), [2, 1])


class Library(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        c.init(self.root / 'sape.sqlite3'); self.db = c.connect(self.root / 'sape.sqlite3')
        self.music = self.root / 'Musik'; self.music.mkdir()
        rows = [('Zed', 'Alpha', 128.0, '8A'), ('Abe', 'Beta', 122.0, '1A'), ('Mia', 'Gamma', None, '')]
        self.t = []
        for i, (artist, title, bpm, key) in enumerate(rows):
            p = self.music / f'{title}.wav'
            with wave.open(str(p), 'wb') as w: w.setnchannels(2); w.setsampwidth(2); w.setframerate(44100); w.writeframes(bytes(400 * (i + 1)))
            tid = c.import_paths(self.db, [p])['ids'][0]
            self.db.execute('UPDATE tracks SET title=?,artist=?,bpm=?,musical_key=?,duration=?,added=? WHERE id=?',
                            (title, artist, bpm, key, 200.4 + i, f'2026-12-0{i + 1}T10:00:00+00:00', tid))
            self.t.append(tid)
        self.db.commit()
        self.techno = c.create_playlist(self.db, 'Techno'); self.raw = c.create_playlist(self.db, 'Raw', self.techno)
        self.deep = c.create_playlist(self.db, 'Deep', self.raw)
        c.add_entries(self.db, self.raw, self.t); c.add_entries(self.db, self.techno, [self.t[2]]); self.db.commit()
        self.logic = {lg['name']: lg['id'] for lg in c.sort_logics(self.db)}

    def tearDown(self): self.db.close(); self.tmp.cleanup()

    def test_order_is_inherited_down_the_tree(self):
        self.assertEqual(c.effective_sort(self.db, self.raw)['name'], c.ORDER_NAME)
        self.assertEqual(ids(c.ordered_tracks(self.db, self.raw)), self.t)
        c.set_export_sort(self.db, self.techno, self.logic['BPM aufsteigend'])
        for pid in (self.techno, self.raw, self.deep):
            eff = c.effective_sort(self.db, pid)
            self.assertEqual((eff['name'], eff['from']), ('BPM aufsteigend', self.techno))
        self.assertEqual(ids(c.ordered_tracks(self.db, self.raw)), [self.t[1], self.t[0], self.t[2]])
        c.set_export_sort(self.db, self.raw, 0)                      # own setting: playlist order again
        self.assertEqual(ids(c.ordered_tracks(self.db, self.raw)), self.t)
        self.assertEqual(c.effective_sort(self.db, self.deep)['from'], self.raw)
        # one order for all, just for this export
        self.assertEqual(ids(c.ordered_tracks(self.db, self.raw, self.logic['Künstler A–Z'])), [self.t[1], self.t[2], self.t[0]])
        self.assertEqual(ids(c.ordered_tracks(self.db, self.techno, 0)), [self.t[2], self.t[0], self.t[1]])
        # deleting a logic: its playlists follow their parent again
        c.set_export_sort(self.db, self.raw, self.logic['Titel A–Z'])
        c.delete_sort_logic(self.db, self.logic['Titel A–Z'])
        self.assertEqual(c.effective_sort(self.db, self.raw)['name'], 'BPM aufsteigend')
        with self.assertRaises(ValueError): c.set_export_sort(self.db, self.raw, 9999)

    def test_lufs_comes_from_the_analysis(self):
        for tid, lufs in zip(self.t, (-7.0, -12.0, -9.5)):
            self.db.execute("INSERT INTO analysis(track_id,version,fingerprint,analyzed,lufs) VALUES(?,1,'f','x',?)", (tid, lufs))
        lid = c.save_sort_logic(self.db, None, 'Laut zuerst', [['lufs', 'desc']])
        self.assertEqual(ids(c.ordered_tracks(self.db, self.raw, lid)), [self.t[0], self.t[2], self.t[1]])

    def test_save_sort_logic_checks_its_keys(self):
        lid = c.save_sort_logic(self.db, None, '  Mein Set ', [['energy', 'desc'], ['bpm', 'asc'], ['energy', 'asc']])
        lg = next(x for x in c.sort_logics(self.db) if x['id'] == lid)
        self.assertEqual((lg['name'], lg['keys']), ('Mein Set', [['energy', 'desc'], ['bpm', 'asc']]))   # a field once
        for bad in ([], [['nope', 'asc']], [['bpm', 'up']]):
            with self.assertRaises(ValueError): c.save_sort_logic(self.db, lid, 'X', bad)
        with self.assertRaises(ValueError): c.save_sort_logic(self.db, lid, ' ', [['bpm', 'asc']])

    def test_export_plan_and_portable_export_follow_the_order(self):
        c.set_export_sort(self.db, self.raw, self.logic['BPM absteigend'])
        picks, *_ = c.export_plan(self.db, [self.raw], False)
        self.assertEqual(ids(picks[self.raw]), [self.t[0], self.t[1], self.t[2]])
        picks, *_ = c.export_plan(self.db, [self.raw], False, sort=self.logic['Künstler Z–A'])
        self.assertEqual(ids(picks[self.raw]), [self.t[0], self.t[2], self.t[1]])            # Zed, Mia, Abe
        out = self.root / 'stick'; out.mkdir()
        c.portable_export(self.db, out, [self.raw], sort=self.logic['Künstler A–Z'])
        m3u = next((out / 'SAPE_EXPORT' / 'Playlists').glob('*.m3u8')).read_text()
        self.assertLess(m3u.index('Abe - Beta'), m3u.index('Mia - Gamma')); self.assertLess(m3u.index('Mia - Gamma'), m3u.index('Zed - Alpha'))

    def test_quick_keys(self):
        c.set_quick_key(self.db, self.raw, 3)
        self.assertEqual(c.quick_key_playlist(self.db, 3), self.raw)
        c.set_quick_key(self.db, self.techno, 3)                     # a key belongs to one playlist
        self.assertEqual(c.quick_key_playlist(self.db, 3), self.techno)
        self.assertIsNone(self.db.execute('SELECT quick_key FROM playlists WHERE id=?', (self.raw,)).fetchone()[0])
        smart = c.create_playlist(self.db, 'Schnell', smart={'bpm_min': '120'})
        for pid, key in ((smart, 4), (self.raw, 0), (self.raw, 10)):
            with self.assertRaises(ValueError): c.set_quick_key(self.db, pid, key)
        c.set_quick_key(self.db, self.techno, None); self.assertIsNone(c.quick_key_playlist(self.db, 3))

    def test_add_remove_and_put_back(self):
        added = c.add_entries(self.db, self.deep, [self.t[1], self.t[0]]); self.db.commit()
        self.assertEqual(added, [self.t[1], self.t[0]])
        self.assertEqual(c.add_entries(self.db, self.deep, [self.t[0], self.t[2]]), [self.t[2]])    # already in: not again
        pairs = c.entry_positions(self.db, self.raw, [self.t[1], self.t[2]])
        c.remove_entries(self.db, self.raw, [self.t[1], self.t[2]])
        self.assertEqual(ids(c.playlist_tracks(self.db, self.raw)), [self.t[0]])
        c.restore_entries(self.db, self.raw, pairs)
        self.assertEqual(ids(c.playlist_tracks(self.db, self.raw)), self.t)                   # same places as before
        pairs = c.entry_positions(self.db, self.raw, self.t); c.remove_entries(self.db, self.raw, self.t)
        self.db.execute('DELETE FROM tracks WHERE id=?', (self.t[1],)); self.db.commit()     # gone from the library meanwhile
        c.restore_entries(self.db, self.raw, pairs)
        self.assertEqual(ids(c.playlist_tracks(self.db, self.raw)), [self.t[0], self.t[2]])
        c.delete_playlist(self.db, self.deep)
        with self.assertRaises(ValueError): c.restore_entries(self.db, self.deep, pairs)

    def test_m3u_relative_absolute_flat_and_tree(self):
        out = self.root / 'Playlists'; out.mkdir()
        c.set_export_sort(self.db, self.raw, self.logic['Künstler A–Z'])
        r = c.export_m3u(self.db, [self.techno, self.raw], out)
        self.assertEqual((r['playlists'], r['entries'], r['replaced'], r['missing']), (2, 6, 0, 0))
        raw = (out / 'Techno - Raw.m3u').read_text(encoding='utf-8').splitlines()
        self.assertEqual(raw[:3], ['#EXTM3U', '#EXTINF:201,Abe - Beta', '../Musik/Beta.wav'])
        self.assertEqual([x for x in raw if not x.startswith('#')], ['../Musik/Beta.wav', '../Musik/Gamma.wav', '../Musik/Alpha.wav'])
        for line in [x for x in raw if not x.startswith('#')]:                               # the links work
            self.assertTrue((out / line).resolve().is_file())
        # tree layout, absolute paths, .m3u8; a second export replaces the files and leaves others alone
        (out / 'mine.txt').write_text('x')
        r = c.export_m3u(self.db, [self.techno, self.raw, self.deep], out, relative=False, layout='tree', ext='.m3u8')
        self.assertEqual(sorted(Path(f).relative_to(out.resolve()).as_posix() for f in r['files']),
                         ['Techno.m3u8', 'Techno/Raw.m3u8', 'Techno/Raw/Deep.m3u8'])
        techno = (out / 'Techno.m3u8').read_text(encoding='utf-8').splitlines()
        self.assertIn(str((self.music / 'Gamma.wav').resolve()), techno)
        self.assertEqual((out / 'Techno/Raw/Deep.m3u8').read_text(), '#EXTM3U\n')
        r = c.export_m3u(self.db, [self.techno], out, layout='tree', ext='.m3u8')
        self.assertEqual(r['replaced'], 1); self.assertTrue((out / 'mine.txt').is_file())
        tree_rel = (out / 'Techno/Raw.m3u8').read_text()
        self.assertIn(str((self.music / 'Beta.wav').resolve()), tree_rel)                   # untouched by the 3rd export

    def test_m3u_names_never_collide_and_missing_files_are_counted(self):
        a = c.create_playlist(self.db, 'Set / Mix'); b = c.create_playlist(self.db, 'Set _ Mix')
        c.add_entries(self.db, a, [self.t[0]]); self.db.commit()
        files = c.m3u_files(self.db, [a, b], self.root)
        self.assertEqual(sorted(f.name for f in files.values()), ['Set _ Mix (2).m3u', 'Set _ Mix.m3u'])
        (self.music / 'Alpha.wav').unlink()
        _, _, missing = c.m3u_plan(self.db, [a], self.root)
        self.assertEqual(missing, 1)
        with self.assertRaises(ValueError): c.m3u_files(self.db, [a], self.root, ext='.pls')
        with self.assertRaises(ValueError): c.export_m3u(self.db, [a], self.root / 'nope')


if __name__ == '__main__':
    unittest.main()
