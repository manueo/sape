#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
if [[ "$(uname -s)" != Darwin ]]; then echo "macOS-App muss auf macOS gebaut werden." >&2; exit 1; fi
source "$ROOT/scripts/find-python.sh"
VERSION="$(sed -n "s/^VERSION = '\(.*\)'$/\1/p" "$ROOT/sape_version.py")"
[[ -n "$VERSION" ]] || { echo 'Version in sape_version.py nicht gefunden.' >&2; exit 1; }
grep -q "^## $VERSION " "$ROOT/CHANGELOG.md" || { echo "CHANGELOG.md hat keinen Eintrag für $VERSION." >&2; exit 1; }
echo "SAPE $VERSION"
PYTHON="$(find_python)" || { echo 'Python 3.10+ (3.12 empfohlen) fehlt. Siehe README.' >&2; exit 1; }
WORK="$(mktemp -d "${TMPDIR:-/tmp}/sape-build.XXXXXXXX")"
trap 'rm -rf "$WORK"' EXIT
echo "Python: $PYTHON"
"$PYTHON" -m venv "$WORK/venv"
"$WORK/venv/bin/python" -m pip install --disable-pip-version-check -r "$ROOT/requirements-build.txt"
OUT="${SAPE_DIST_DIR:-$ROOT/dist}"
mkdir -p "$OUT"
# Build to a private directory first. The app includes the interpreter, Qt and the icon.
"$WORK/venv/bin/python" -m PyInstaller --noconfirm --clean --onedir --windowed \
  --name SAPE --osx-bundle-identifier com.manueo.sape \
  --icon "$ROOT/packaging/SAPE.icns" --add-data "$ROOT/packaging/SAPE.png:packaging" --add-data "$ROOT/CHANGELOG.md:." \
  --distpath "$WORK/dist" --workpath "$WORK/build" --specpath "$WORK" "$ROOT/app.py"
APP="$WORK/dist/SAPE.app"
test -x "$APP/Contents/MacOS/SAPE"
test "$("$APP/Contents/MacOS/SAPE" --version)" = "SAPE $VERSION"
test -f "$APP/Contents/Resources/CHANGELOG.md" || test -f "$APP/Contents/Frameworks/CHANGELOG.md"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" "$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Add :CFBundleVersion string $VERSION" "$APP/Contents/Info.plist" 2>/dev/null \
  || /usr/libexec/PlistBuddy -c "Set :CFBundleVersion $VERSION" "$APP/Contents/Info.plist"
/usr/bin/codesign --force --deep --sign - "$APP"
/usr/bin/codesign --verify --deep --strict "$APP"
DEST="$OUT/SAPE.app"
if [[ -e "$DEST" ]]; then
  OLD="$OUT/SAPE.previous.$(date +%Y%m%d-%H%M%S).app"
  [[ ! -e "$OLD" ]] || { echo "Backup existiert: $OLD" >&2; exit 1; }
  mv "$DEST" "$OLD"
fi
/usr/bin/ditto "$APP" "$DEST"
echo "Fertig: $DEST"
