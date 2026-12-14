#!/bin/bash
# Double-click on macOS. Builds a Python-independent app into ~/Applications.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
if [[ "$(uname -s)" != Darwin ]]; then echo "Dieser Installer ist für macOS. Linux: python3 app.py"; exit 1; fi
trap 'rc=$?; if [[ $rc -ne 0 ]]; then echo; echo "Installation fehlgeschlagen (Code $rc)."; if [[ -t 0 ]]; then read -r -p "Enter zum Schließen … " _ || true; fi; fi' EXIT
source "$ROOT/scripts/find-python.sh"
BREW=""
if command -v brew >/dev/null 2>&1; then BREW="$(command -v brew)"; elif [[ -x /opt/homebrew/bin/brew ]]; then BREW=/opt/homebrew/bin/brew; elif [[ -x /usr/local/bin/brew ]]; then BREW=/usr/local/bin/brew; fi
if ! find_python >/dev/null; then
  if [[ -n "$BREW" && -t 0 ]]; then
    read -r -p "Python fehlt. Python 3.12 über Homebrew installieren? [j/N] " yn
    if [[ "$yn" =~ ^[jJyY]$ ]]; then "$BREW" install python@3.12; fi
  fi
  if ! find_python >/dev/null; then
    echo "Python 3.10+ erforderlich: https://www.python.org/downloads/macos/"
    echo "Alternativ die fertige SAPE.app aus einem GitHub-Build verwenden."
    exit 1
  fi
fi
export PATH="/opt/homebrew/bin:/usr/local/bin:/opt/local/bin:$PATH"
if ! command -v ffmpeg >/dev/null || ! command -v ffprobe >/dev/null; then
  echo "FFmpeg/ffprobe sind optional, aber für Metadaten und Audiokonvertierung empfohlen."
  if [[ -n "$BREW" && -t 0 ]]; then
    read -r -p "FFmpeg jetzt über Homebrew installieren? [j/N] " yn
    if [[ "$yn" =~ ^[jJyY]$ ]]; then
      "$BREW" install ffmpeg || echo "FFmpeg konnte nicht installiert werden; die Kern-App wird trotzdem gebaut."
    fi
  else echo "FFmpeg kann später separat installiert werden."; fi
fi
WORK="$(mktemp -d "${TMPDIR:-/tmp}/sape-install.XXXXXXXX")"
# No user data, existing apps or external files are deleted. Only this temp dir is cleaned.
cleanup(){ rc=$?; rm -rf "$WORK"; if [[ $rc -ne 0 ]]; then echo "Installation fehlgeschlagen (Code $rc)."; if [[ -t 0 ]]; then read -r -p "Enter zum Schließen … " _ || true; fi; fi; }
trap cleanup EXIT
SAPE_DIST_DIR="$WORK" /bin/bash "$ROOT/scripts/build-macos.sh"
APPS="$HOME/Applications"
mkdir -p "$APPS"
DEST="$APPS/SAPE.app"
STAGED="$APPS/.SAPE-install-$$.app"
/usr/bin/ditto "$WORK/SAPE.app" "$STAGED"
if [[ -e "$DEST" || -L "$DEST" ]]; then
  ID="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$DEST/Contents/Info.plist" 2>/dev/null || true)"
  if [[ "$ID" != com.manueo.sape || -L "$DEST" ]]; then echo "Fremde SAPE.app gefunden; sie wird nicht überschrieben."; echo "Neuer Build: $STAGED"; exit 1; fi
  BACKUP="$APPS/SAPE.previous.$(date +%Y%m%d-%H%M%S).app"
  [[ ! -e "$BACKUP" ]] || { echo "Backup existiert bereits."; exit 1; }
  mv "$DEST" "$BACKUP"
  echo "Vorherige App gesichert: $BACKUP"
  if ! mv "$STAGED" "$DEST"; then mv "$BACKUP" "$DEST"; exit 1; fi
else mv "$STAGED" "$DEST"; fi
echo "Installiert: $DEST"
echo 'Die Bibliothek bleibt in ~/Library/Application Support/SAPE.'
/usr/bin/open "$DEST"
