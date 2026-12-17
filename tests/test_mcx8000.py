"""Tests for the legacy DENONDJ2 formats.

The integration test needs an extracted Engine Prime 1.6.1 reference export
(the same stick ``inspect_denon.py`` collects).  Point ``SAPE_MCX_REF`` at the
USB root, e.g.::

    SAPE_MCX_REF=/Volumes/MCX8000TEST QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest tests.test_mcx8000 -v

Without it the format-level writer tests still run.
"""
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mcx8000 as m


REF = os.environ.get('SAPE_MCX_REF')
HAS_REF = bool(REF and Path(REF).is_dir())
BIG_REF = os.environ.get('SAPE_MCX_REF_BIG')
HAS_BIG = bool(BIG_REF and Path(BIG_REF).is_dir())


class FormatTests(unittest.TestCase):
    def test_crc32_mpeg2_check_value(self):
        self.assertEqual(m.crc32_mpeg2(b'123456789'), 0x0376E6E7)

    def test_dpl_roundtrip_and_crc(self):
        ids = [6, 4, 7, 2, 5, 3, 1]
        body = m.build_dpl(ids)
        self.assertEqual(body[:4], struct.pack('<I', len(ids)))
        self.assertEqual(body[:-4], struct.pack(f'<I{len(ids)}I', len(ids), *ids))
        self.assertEqual(body[-4:], bytes.fromhex('c6be4594'))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'test.dpl'
            m.write_dpl(path, ids)
            self.assertEqual(m.read_dpl(path), ids)
            bad = bytearray(path.read_bytes())
            bad[-1] ^= 1
            path.write_bytes(bad)
            with self.assertRaises(m.LegacyFormatError):
                m.read_dpl(path)

    def test_mmp_roundtrip(self):
        wave = bytes(range(256)) * 4
        wvcl = bytes(range(256)) * 12
        ticks = [100, 550, 1000]
        raw = m.build_mmp(cue=12, hot_cues=[7, -1, -1, -1, -1, -1, -1, -1], cueb=1200, bpm=120.0,
                          beat_ticks=ticks, bpm_x10=1200, bgpf=(2, -500, 5, 4321, 0),
                          wave=wave, wvcl=wvcl)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 't.mmp'
            path.write_bytes(raw)
            parsed = m.read_mmp(path)
        self.assertEqual(parsed['cue'], 12)
        self.assertEqual(parsed['hot_cues'], [7, -1, -1, -1, -1, -1, -1, -1])
        self.assertEqual(parsed['cueb'], 1200)
        self.assertEqual(parsed['beat']['ticks'], ticks)
        self.assertEqual(parsed['beat']['bpm_x10'], [1200] * 3)
        self.assertEqual(parsed['bgpf'], {'constant': 2, 'grid_start_ms': -500, 'beat_count': 5,
                                          'duration_ms': 4321, 'tail': 0})
        self.assertEqual(parsed['wave'], wave)
        self.assertEqual(parsed['wvcl'], wvcl)
        # The BGPF length on disk stays 24 while only 20 payload bytes follow.
        bgpf = raw.index(b'BGPF')
        self.assertEqual(struct.unpack_from('<I', raw, bgpf + 4)[0], 24)
        self.assertEqual(raw[bgpf + 8 + 20:bgpf + 8 + 24], b'WVCL')
        self.assertEqual(struct.unpack_from('<I', raw, 4)[0], len(raw) - 16)

    def test_packed_date_month_counts_from_zero(self):
        # Engine Prime: (year << 16) | ((month - 1) << 8) | day, checked against Engine Library/m.db
        from datetime import date
        self.assertEqual(m._date_from_packed(0x07EA0B10), '2026-12-16')
        self.assertEqual(m._date_from_packed(0x07E90A0B), '2025-11-11')
        self.assertEqual(m.packed_date(date(2026, 12, 16)), 0x07EA0B10)
        self.assertEqual(m.packed_date(date(2026, 1, 31)), 0x07EA001F)
        self.assertIsNone(m._date_from_packed(0x07EA0C01))   # month byte 12 does not exist

    def test_memo_names_and_device_written_mwv(self):
        self.assertEqual(m.memo_path('/x/DDJ_MUSIC/a/Song.mp3'), Path('/x/DDJ_MUSIC/a/.DDJMEMO/Song.mmp'))
        self.assertEqual(m.memo_path('/x/DDJ_MUSIC/a/Song.WAV'), Path('/x/DDJ_MUSIC/a/.DDJMEMO/Song.mwv'))
        self.assertEqual(m.memo_suffix('Song.m4a'), '.mmp')   # unknown so far, falls back
        # the MCX8000 writes its own .mwv (deck state) with root_length size - 8, or size - 4 after rewriting one
        body = b''.join(tag + struct.pack('<Ii', 4, value) for tag, value in ((b'CUEP', 101), (b'PTCH', -581)))
        with tempfile.TemporaryDirectory() as tmp:
            for tail in (8, 4):
                path = Path(tmp) / f'device{tail}.mwv'
                path.write_bytes(b'MEMO' + struct.pack('<I', 8 + len(body) - tail) + body)
                self.assertEqual(m.read_mmp(path)['cue'], 101)

    def test_mmp_rejects_truncated_and_bad_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 't.mmp'
            path.write_bytes(b'MEMO' + struct.pack('<I', 0))
            with self.assertRaises(m.LegacyFormatError):
                m.read_mmp(path)
            raw = bytearray(m.build_mmp(cueb=1000, bpm=120.0, beat_ticks=[1], bgpf=(2, 0, 1, 1, 0),
                                        wave=b'\0' * 1024, wvcl=b'\0' * 3072))
            raw[4] ^= 1
            path.write_bytes(raw)
            with self.assertRaises(m.LegacyFormatError):
                m.read_mmp(path)

    def test_bad_egi_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / '0.egi'
            path.write_bytes(b'\0' * m.PAGE_SIZE)
            with self.assertRaises(m.LegacyFormatError):
                m.EgiFile.load(path)


@unittest.skipUnless(HAS_REF, 'SAPE_MCX_REF zeigt auf keinen Referenzexport')
class ReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lib = m.read_legacy_library(REF)

    def test_tracks_and_names(self):
        tracks = self.lib['tracks']
        self.assertEqual([t['legacy_id'] for t in tracks], [1, 2, 3, 4, 5, 6, 7])
        self.assertEqual(tracks[0]['title'], 'Avalon')
        self.assertEqual(tracks[0]['artist'], 'Blame, The Pedge')
        self.assertEqual(tracks[0]['album'], 'Weapons Of Mass Creation 3 Sampler')
        self.assertEqual(tracks[0]['key'], '10A')
        self.assertEqual(tracks[0]['bpm_bucket'], 89)
        self.assertEqual(tracks[0]['duration'], 337)
        self.assertEqual(tracks[0]['date_added'], '2025-11-11')   # m.db: 2025-11-11 00:00 local time
        self.assertEqual(tracks[5]['title'], 'Proktah - Daydreams VIP')
        self.assertEqual(tracks[5]['key'], '4B')
        self.assertEqual(tracks[6]['duration'], 333)

    def test_catalog(self):
        catalog = m.read_catalog(Path(REF) / 'DENONDJ2' / 'egiWork' / '0.egi')
        self.assertEqual(len(catalog), 51)
        self.assertEqual((catalog['MSC_MST'].content_index, catalog['MSC_MST'].descriptor_id), (2, 1))
        self.assertEqual((catalog['PTH_TBL'].content_index, catalog['PTH_TBL'].index_index,
                          catalog['PTH_TBL'].descriptor_id), (25, 1, 13))
        self.assertEqual((catalog['TTL_SRT'].content_index, catalog['TTL_SRT'].index_index,
                          catalog['TTL_SRT'].descriptor_id), (41, 49, 29))
        self.assertEqual((catalog['TTB_SRT'].descriptor_id, catalog['TTB_SRT'].index_index), (30, 52))
        self.assertEqual((catalog['GNR_UNQ_USR_SRT'].descriptor_id, catalog['GNR_UNQ_USR_SRT'].index_index), (49, 109))

    def test_paths_and_performance(self):
        tracks = self.lib['tracks']
        self.assertEqual(tracks[0]['path'],
                         'DENONDJ2/DDJ_MUSIC/B/Blame, The Pedge/Weapons Of Mass Creation 3 Sampler/'
                         'Blame, The Pedge - Avalon.mp3')
        self.assertEqual(tracks[0]['filename'], 'Blame, The Pedge - Avalon.mp3')
        perf = tracks[5]['performance']
        self.assertEqual(perf['cue'], 940)
        self.assertEqual(perf['hot_cues'][0], 40893)
        self.assertEqual(perf['hot_cues'][1], -1)
        self.assertEqual(perf['beat']['bpm'], 86.5)
        self.assertEqual(perf['bgpf']['beat_count'], 493)
        self.assertEqual(len(perf['wvcl']), 3072)

    def test_playlist(self):
        self.assertEqual([(p['name'], p['track_ids']) for p in self.lib['playlists']],
                         [('test', [6, 4, 7, 2, 5, 3, 1])])

    def test_sorted_tables(self):
        titles = self.lib['sorts']['TTL_SRT']
        self.assertEqual(titles[0]['key'], 'Avalon')
        self.assertEqual(titles[-1]['key'], 'Proktah - Daydreams VIP')
        bpm = self.lib['sorts']['TTB_SRT']
        self.assertEqual([r['key'] for r in bpm], ['085', '086', '087', '088'])
        self.assertEqual(bpm[1]['ids'], [3, 5, 6])
        self.assertEqual(bpm[1]['matches'], 3)
        self.assertEqual(self.lib['sorts']['ALB_SRT'][0]['ids'], [2])
        self.assertEqual(self.lib['sorts']['ALB_SRT'][0]['key'], 'Back to Basics, Vol. 1')

    def test_group_tables(self):
        self.assertEqual(self.lib['tables']['BPM_TBL'][0]['value'], 86)
        self.assertEqual(self.lib['tables']['BPM_TBL'][0]['ids'], [2, 4])
        self.assertEqual(self.lib['tables']['BPM_TBL'][1]['value'], 87)
        self.assertEqual(self.lib['tables']['BPM_TBL'][1]['ids'], [3, 5, 6])
        self.assertEqual(self.lib['tables']['TRN_TBL'][0]['value'], 2)
        self.assertEqual(self.lib['tables']['TRN_TBL'][0]['ids'], [1, 5, 6])
        self.assertEqual(self.lib['tables']['ART_TBL'][-1]['value'], 6)
        self.assertEqual(self.lib['tables']['ART_TBL'][-1]['ids'], [6, 7])

    def test_partial_writers_reproduce_reference(self):
        for playlist in self.lib['playlists']:
            self.assertEqual(playlist['path'].read_bytes(), m.build_dpl(playlist['track_ids']))
        for track in self.lib['tracks']:
            perf = track['performance']
            raw = (track['full_path'].parent / '.DDJMEMO' / (track['full_path'].stem + '.mmp')).read_bytes()
            rebuilt = m.build_mmp(
                cue=perf['cue'], hot_cues=perf['hot_cues'], cueb=perf['cueb'],
                bpm=perf['beat']['bpm'], beat_ticks=perf['beat']['ticks'],
                bpm_x10=perf['beat']['bpm_x10'],
                bgpf=(perf['bgpf']['constant'], perf['bgpf']['grid_start_ms'], perf['bgpf']['beat_count'],
                      perf['bgpf']['duration_ms'], perf['bgpf']['tail']),
                wave=perf['wave'], wvcl=perf['wvcl'], ssid=perf['ssid'])
            self.assertEqual(rebuilt, raw, track['title'])


@unittest.skipUnless(HAS_BIG, 'SAPE_MCX_REF_BIG zeigt auf keinen großen Referenzexport')
class LargeReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lib = m.read_legacy_library(BIG_REF)

    def test_layout_and_playlists(self):
        self.assertEqual(self.lib['egi_pages'], {'0': 4, '1': 402, '2': 260, '3': 23})
        self.assertEqual(self.lib['egi4_pages'], 23)
        self.assertEqual(len(self.lib['tracks']), 616)
        self.assertEqual([(p['name'], len(p['track_ids'])) for p in self.lib['playlists']],
                         [('team4_alternativbar', 609), ('test', 7)])
        self.assertEqual(set(self.lib['playlists'][0]['track_ids']), set(range(8, 617)))

    def test_text_tables_use_root_and_leaf_chains(self):
        self.assertEqual(len(self.lib['sorts']['TTL_SRT']), 587)
        self.assertEqual(sum(r['matches'] for r in self.lib['sorts']['TTL_SRT']), 616)
        self.assertEqual(len(self.lib['sorts']['TTL_UNQ_SRT']), 590)
        self.assertEqual(len(self.lib['sorts']['FNM_SRT']), 616)
        self.assertEqual(len(self.lib['sorts']['FPT_SRT']), 616)
        # SRT groups case-insensitively; UNQ_SRT keeps the case variants apart.
        grouped = next(r for r in self.lib['sorts']['ART_SRT'] if r['key'] == 'KoRn')
        self.assertEqual(grouped['ids'], [106, 107])
        self.assertEqual(grouped['matches'], 2)
        singles = {r['key']: r['ids'] for r in self.lib['sorts']['ART_UNQ_SRT']
                   if r['key'] in ('KoRn', 'Korn')}
        self.assertEqual(singles, {'KoRn': [106], 'Korn': [107]})
        title = next(r for r in self.lib['sorts']['TTL_SRT'] if r['key'] == 'Got The Life')
        self.assertEqual(title['ids'], [194, 197])

    def test_overflow_slots(self):
        record = self.lib['tables']['PBC_TBL'][0]
        self.assertEqual(record['matches'], 616)
        self.assertEqual(record['ids'], list(range(1, 617)))
        self.assertEqual(record['meta'], 0x1b000e)   # (27 << 16) | slot 14
        self.assertEqual(self.lib['tables']['MEM_TBL'][0]['ids'], list(range(1, 617)))

    def test_blob_chains_cross_page_boundaries(self):
        for number, title in ((256, 'Ausser Kontrolle'),
                              (419, "Hip Teens (Don't Wear Blue Jeans)"),
                              (512, 'Mano Negra - Bande Originale du Livre - Side A.mp3')):
            track = self.lib['tracks'][number - 1]
            self.assertEqual(track['fields'][14], number)
            self.assertEqual(track['title'], title)
        self.assertTrue(all(t['path'].startswith('DENONDJ2/DDJ_MUSIC/') for t in self.lib['tracks']))

    def test_all_performances_and_expected_track(self):
        self.assertTrue(all(t['performance'] for t in self.lib['tracks']))
        track = self.lib['tracks'][615]
        self.assertEqual((track['title'], track['artist'], track['key'], track['duration']),
                         ('Liebe Und Schmerz', 'Ärzte', '8B', 235))
        self.assertEqual(track['performance']['beat']['bpm'], 102.516845703125)

    def test_engine_library_matches(self):
        db = Path(BIG_REF) / 'Engine Library' / 'm.db'
        if not db.is_file():
            self.skipTest('m.db nicht im Referenzordner')
        import collections, sqlite3
        con = sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)
        try:
            meta = collections.defaultdict(dict)
            for tid, typ, text in con.execute('SELECT id, type, text FROM MetaData'):
                meta[tid][typ] = text or ''
            tracks = {}
            for tid, path in con.execute('SELECT id, path FROM Track'):
                tracks[path[3:] if path.startswith('../') else path] = tid
            for track in self.lib['tracks']:
                tid = tracks[track['path']]
                for field, typ in (('title', 1), ('artist', 2), ('album', 3), ('genre', 4)):
                    self.assertEqual(meta[tid].get(typ, '').strip(), track[field].strip(),
                                     f'{track["legacy_id"]} {field}')
            modern = con.execute("SELECT count(*) FROM Track WHERE path LIKE 'Music/%'").fetchone()[0]
            self.assertEqual(modern, 5)
            self.assertEqual(con.execute('SELECT count(*) FROM Track').fetchone()[0], 621)
        finally:
            con.close()


if __name__ == '__main__':
    unittest.main()
