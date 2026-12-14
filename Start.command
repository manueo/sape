#!/bin/bash
# SAPE starten (mit Terminal-Ausgabe). Richtet beim ersten Start .venv ein.
# Danach startet SAPE.app im selben Ordner direkt, ohne Terminal.
set -e
cd "$(dirname "$0")"
trap 'echo; echo "Start fehlgeschlagen. Siehe Meldung oben."; read -r -p "Enter zum Schließen..."' ERR
export PATH="/opt/homebrew/bin:/usr/local/bin:/opt/local/bin:$PATH"

# Kaputte venv (z. B. nach Python-Update via Homebrew) neu anlegen
if [[ -d .venv ]] && ! .venv/bin/python -c '' >/dev/null 2>&1; then
  echo "Virtuelle Umgebung defekt, wird neu angelegt..."
  rm -rf .venv
fi
if [[ ! -x .venv/bin/python ]]; then
  if [[ "$(uname -s)" == Darwin ]]; then
    source scripts/find-python.sh
    PYTHON="$(find_python)" || { echo "Python 3.10+ fehlt: https://www.python.org/downloads/macos/ oder 'brew install python@3.12'"; false; }
  else
    PYTHON="$(command -v python3)"
  fi
  echo "Lege .venv mit $PYTHON an..."
  "$PYTHON" -m venv .venv
fi
if ! cmp -s requirements.txt .venv/.sape-requirements \
  || ! .venv/bin/python -c 'import numpy, PySide6.QtMultimedia' >/dev/null 2>&1; then
  .venv/bin/python -m pip install --disable-pip-version-check --upgrade pip
  .venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt
  cp requirements.txt .venv/.sape-requirements
fi
if ! command -v ffmpeg >/dev/null || ! command -v ffprobe >/dev/null; then
  echo "Hinweis: FFmpeg fehlt. Für Analyse, Metadaten und MP3-Export: brew install ffmpeg"
fi
exec .venv/bin/python app.py "$@"
