"""Tests for copying raw files from a stick to the computer."""
import threading
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sape_filecopy as fc


class CopyFilesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.stick = self.root / 'stick'
        (self.stick / 'a').mkdir(parents=True); (self.stick / 'b').mkdir()
        (self.stick / 'a' / 'notes.txt').write_text('hello')
        (self.stick / 'a' / 'track.flac').write_bytes(b'audio-one')
        (self.stick / 'b' / 'track.flac').write_bytes(b'audio-two')
        self.records = []
        for path in sorted(self.stick.rglob('*')):
            if path.is_file():
                self.records.append({'name': path.name, 'full': str(path), 'rel': path.relative_to(self.stick).as_posix(),
                                     'size': path.stat().st_size, 'audio': path.suffix == '.flac'})
        self.target = self.root / 'out'

    def tearDown(self):
        self.temp.cleanup()

    def test_preserve_structure_and_skip_existing(self):
        result = fc.copy_files(self.records, self.target, self.stick)
        self.assertEqual((result['copied'], result['skipped'], result['failed']), (3, 0, []))
        self.assertEqual((self.target / 'a' / 'notes.txt').read_text(), 'hello')
        self.assertEqual((self.target / 'b' / 'track.flac').read_bytes(), b'audio-two')
        self.assertFalse(result['cancelled'])
        (self.target / 'a' / 'notes.txt').write_text('changed')
        second = fc.copy_files(self.records, self.target, self.stick)
        self.assertEqual((second['copied'], second['skipped']), (0, 3))
        self.assertEqual((self.target / 'a' / 'notes.txt').read_text(), 'changed')
        third = fc.copy_files(self.records, self.target, self.stick, overwrite=True)
        self.assertEqual((third['copied'], third['skipped']), (3, 0))
        self.assertEqual((self.target / 'a' / 'notes.txt').read_text(), 'hello')

    def test_flatten_names_are_collision_free(self):
        result = fc.copy_files(self.records, self.target, self.stick, preserve_structure=False)
        self.assertEqual(result['copied'], 3)
        names = sorted(path.name for path in self.target.iterdir())
        self.assertEqual(names, ['notes.txt', 'track (2).flac', 'track.flac'])

    def test_target_inside_source_is_rejected(self):
        with self.assertRaises(ValueError):
            fc.copy_files(self.records, self.stick / 'backup', self.stick)

    def test_missing_source_is_reported_but_others_copy(self):
        records = list(self.records)
        records.append({'name': 'gone.mp3', 'full': str(self.stick / 'gone.mp3'), 'rel': 'gone.mp3',
                        'size': 10, 'audio': True})
        result = fc.copy_files(records, self.target, self.stick)
        self.assertEqual(result['copied'], 3)
        self.assertEqual(len(result['failed']), 1)

    def test_cancel_stops_early(self):
        stop = threading.Event(); stop.set()
        result = fc.copy_files(self.records, self.target, self.stick, stop=stop)
        self.assertTrue(result['cancelled'])
        self.assertEqual(result['copied'], 0)
        self.assertEqual(list(self.target.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
