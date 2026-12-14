<p align="center"><img src="packaging/SAPE.png" alt="SAPE icon" width="110"></p>

# SAPE — Standalone Audio Player Exporter

**One library. Any player.**

A local-first DJ music library manager and exporter, starting with the Denon MCX8000. Create playlists once; export them to physical USB drives, virtual disk images or directories. The application runs a local Python server and opens the interface in your browser. No account or cloud service is required.

> **Status: 0.2.0 / early development.** The generic M3U8 and audio-file export works. Native MCX8000 DENONDJ2 compatibility is not implemented or claimed yet. Other player adapters are planned, not available.

[Deutsch](README.de.md)

## Install on macOS

### Option A: Install from source (one script)

Download/unzip this repository. On macOS, double-click **INSTALL.command**, or execute:

```bash
bash INSTALL.command
```

The installer discovers Python 3.10+ (3.12 recommended), builds a standalone `SAPE.app` using PyInstaller in an isolated temporary environment, installs it into `~/Applications/SAPE.app` and opens it. The build needs internet access for build dependencies. If Homebrew is already installed, the installer offers to install missing Python and FFmpeg, with confirmation. It does not require administrator access to install SAPE itself. If Python is entirely absent and Homebrew is unavailable, install Python from [python.org](https://www.python.org/downloads/macos/) or use the standalone build below.

Afterward, launch SAPE from Finder or Spotlight without starting a terminal. Installed app contains its own Python runtime. It does not need the original repository. Updates replace only SAPE's own application and back up the old application; the library remains intact. Quit running SAPE before updating. Closing the browser tab does not quit the background server — use the power button in the top bar.

### Option B: Standalone app (no Python installation required)

The GitHub Actions workflow **Build macOS apps** builds separate Apple Silicon (arm64) and Intel (x86_64) artifacts, each containing `SAPE.app`. Run the workflow manually or push a version tag (e.g. `v0.2.0`). Download the matching artifact, extract its inner ZIP and move SAPE.app to Applications. The workflow validates the bundled executable and performs a localhost smoke test; it does not automatically publish a release. Attach the resulting ZIPs to a GitHub Release when you're ready.

The app is ad-hoc signed, **not Apple-notarized**. macOS may require additional approval for a downloaded app. Verify the source before opening; don't disable SIP or Gatekeeper globally. The installer builds locally and is useful while release signing isn't set up. The included macOS workflow has not yet been executed in this project.

Both app distributions contain the Python runtime and static UI. **FFmpeg/ffprobe are external optional tools** for audio metadata, conversion and certain previews; they are not bundled:

```bash
brew install ffmpeg
```

Core library, manual metadata, playlists and generic copying work without FFmpeg. Optional automatic BPM/key analysis (librosa) is currently available in source mode only, not in the standalone app build.

### Option C: Run source (macOS / Linux)

```bash
python3 app.py
```

Or double-click `START.command` on macOS. Python 3.10+ required. For optional analysis (Python 3.11/3.12 recommended):

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-analysis.txt
python app.py
```

## Features

- Local SQLite library; original audio files stay in place.
- Import music folders, avoid byte-identical duplicates, find missing files, edit metadata in the database.
- Nested and smart playlists, drag-and-drop, reorder, search, track preview.
- Optional BPM/key estimation in source mode; estimates may need manual correction.
- Generic incremental exports, portable M3U8 playlists and optional stereo 44.1 kHz MP3 conversion.
- Export targets: USB, virtual disk images, local folders. No deletion of unrelated files.
- Export architecture designed for player-specific adapters. `mcx8000.py` intentionally rejects native exports until its format is verified.

## Player compatibility

| Target | Status |
| --- | --- |
| Generic audio + M3U8 | Implemented |
| Denon MCX8000 / DENONDJ2 | Research / native export pending |
| Additional players | Planned |

The generic export is **not** a replacement for a confirmed MCX8000-compatible standalone library. See [German guide](README.de.md) for details and reference capture.

## Data and upgrade

- macOS: `~/Library/Application Support/SAPE/sape.sqlite3`
- Linux: `~/.local/share/SAPE/sape.sqlite3`
- An existing CRATE 0.1 library is copied into SAPE at first launch, when using the default data directory. The old database is left untouched.
- New export targets use `SAPE_EXPORT/`. Existing recognized `CRATE_EXPORT/` folders are reused if no new SAPE export folder exists. Existing Denon directories are untouched.
- Use the power button to quit safely; active import/analysis/export jobs prevent shutdown.
- Launch with a custom directory for experiments: `python3 app.py --data-dir /tmp/sape-test --port 8766`.
- The local server listens only on loopback.

## Development / packaging

```bash
python3 -m unittest discover -s tests -v
python3 tests/http_smoke.py  # requires ffmpeg
bash scripts/build-macos.sh  # macOS only; creates dist/SAPE.app
```

Source, macOS installer, platform-specific build workflow and app icon are included.

Tomorrow's reference inspector is included in the repository:

```bash
python3 inspect_denon.py "/Volumes/YOUR_USB"
```

See README.de.md for the reference export steps. It excludes known audio files/signatures, but the resulting ZIP may contain metadata and paths; review it before sharing.

## License and project status

SAPE is intended for open-source publication. The repository owner must select and add the actual project license before publishing (MIT is a suggested permissive choice). No third-party audio assets, vendor firmware or vendor code are included. Python and PyInstaller retain their respective upstream licenses; FFmpeg is a separate optional dependency. No affiliation with Denon DJ or other hardware vendors.
