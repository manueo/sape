#!/bin/bash
# Source this from the macOS installer. No global changes.
find_python() {
  local p
  local candidates=()
  if [[ -n "${SAPE_PYTHON:-}" ]]; then candidates+=("$(command -v "$SAPE_PYTHON" || printf "%s" "$SAPE_PYTHON")"); fi
  if [[ -n "${CONDA_PREFIX:-}" ]]; then candidates+=("$CONDA_PREFIX/bin/python3"); fi
  if command -v python3 >/dev/null 2>&1; then candidates+=("$(command -v python3)"); fi
  candidates+=(/opt/homebrew/bin/python3.12 /usr/local/bin/python3.12 /opt/homebrew/bin/python3 /usr/local/bin/python3 "$HOME/miniconda3/bin/python3" "$HOME/anaconda3/bin/python3" "$HOME/miniforge3/bin/python3" /opt/anaconda3/bin/python3 /opt/local/bin/python3)
  # Avoid triggering Apple's command-line-tools installation prompt on a pristine Mac.
  if /usr/bin/xcode-select -p >/dev/null 2>&1; then candidates+=(/usr/bin/python3); fi
  for p in "${candidates[@]}"; do
    [[ -x "$p" ]] || continue
    if [[ "$p" == /usr/bin/python3 ]] && ! /usr/bin/xcode-select -p >/dev/null 2>&1; then continue; fi
    if "$p" -c 'import sys, venv, sqlite3; assert sys.version_info >= (3,10)' >/dev/null 2>&1; then printf '%s\n' "$p"; return 0; fi
  done
  return 1
}
