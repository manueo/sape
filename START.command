#!/bin/bash
cd "$(dirname "$0")" || exit 1
# A local .venv (see README) brings numpy for the track analysis.
if [[ -x .venv/bin/python ]]; then exec .venv/bin/python app.py; fi
if [[ "$(uname -s)" == Darwin ]]; then
  source scripts/find-python.sh
  PYTHON="$(find_python)" || { echo "Python 3.10+ fehlt. INSTALL.command starten oder fertige SAPE.app verwenden."; exit 1; }
else
  PYTHON="$(command -v python3)" || { echo "Python 3.10+ erforderlich."; exit 1; }
fi
exec "$PYTHON" app.py
