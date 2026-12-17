"""One version everywhere: app, window, build, starter, change list and READMEs."""
import plistlib, re, sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sape_version import VERSION


class Version(unittest.TestCase):
    def test_changelog_starts_with_this_version(self):
        text = (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8')
        first = re.search(r'^## (\S+) · (\d\d\.\d\d\.\d{4})$', text, re.M)
        self.assertIsNotNone(first, 'CHANGELOG.md: erste Überschrift "## <Version> · <TT.MM.JJJJ>" fehlt')
        self.assertEqual(first.group(1), VERSION)

    def test_app_starter_and_readmes_agree(self):
        import app
        self.assertEqual(app.VERSION, VERSION)
        with open(ROOT / 'SAPE.app/Contents/Info.plist', 'rb') as f:
            plist = plistlib.load(f)
        self.assertEqual((plist['CFBundleShortVersionString'], plist['CFBundleVersion']), (VERSION, VERSION))
        self.assertIn(f'**Status: {VERSION} /', (ROOT / 'README.md').read_text(encoding='utf-8'))
        self.assertIn(f'**Stand: {VERSION} /', (ROOT / 'README.de.md').read_text(encoding='utf-8'))
        build = (ROOT / 'scripts/build-macos.sh').read_text(encoding='utf-8')
        self.assertNotRegex(build, r"\b\d+\.\d+\.\d+\b", 'Build-Skript soll die Version aus sape_version.py lesen')
        self.assertIn('CHANGELOG.md', build)


if __name__ == '__main__':
    unittest.main()
