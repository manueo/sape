<p align="center"><img src="packaging/SAPE.png" alt="SAPE icon" width="110"></p>

# SAPE — Standalone Player Engine

**Prepare your music for the Denon MCX8000 in standalone mode, without Engine Prime.**

Denon no longer supports the MCX8000 in its current software. SAPE is a local-first replacement: a music library with Engine-Prime-style track analysis (tempo, beatgrid, key, loudness, waveform, cue) and an exporter for USB drives. No account, no cloud.

> **Status: 0.3.0 / early development.** Library, analysis and the generic export (audio files + M3U8) work. The native MCX8000 format (DENONDJ2 / Engine Library) is **not** written yet: it will be implemented from a real reference stick, not guessed.

[Deutsch](README.de.md)

## Track analysis

Like Engine Prime before an export, SAPE analyses every track locally:

| Value | Method |
| --- | --- |
| **Tempo (BPM)** | Spectral-flux onsets; candidates from autocorrelation (incl. 2x, 1/2, 3/2, 2/3), chosen by harmonic periodicity over windows (tolerates live drift), refined to 0.001 BPM over the whole track, snapped to integer/half BPM when the audio agrees. |
| **Beatgrid** | Constant grid; phase from the kick (low band), then pulled onto the transient. Downbeat (bar start) from section changes. |
| **Key** | HPCP-style pitch-class profile (whitened peaks, subharmonics, tuning estimate), Temperley profiles. Shown as Camelot (8A) and notation (Am). |
| **Loudness** | Integrated LUFS according to ITU-R BS.1770 / EBU R128 (gating, K-weighting). |
| **Waveform** | 3-band overview (low/mid/high), stored with a high-resolution version for later use. |
| **Cue** | First beat of the grid at the first sound. |

BPM ranges like in Engine (78–155, 88–175, …) can be chosen when octave errors occur (e.g. hip-hop 80 vs 160 BPM). Uncertain values are shown in italics.

Validation: on synthetic tracks with known values, tempo, grid (< 1 ms), downbeat, key and loudness (exact BS.1770 reference values) are correct. On 10 real pop/hip-hop tracks, tempo matched the Essentia reference library, loudness was within ±0.1 dB, and the key matched in 7–8 of 10 cases. Key detection remains a hard problem, so check it by ear when in doubt. Grid lines sit within ±10 ms of the measured transients. Tracks played by a live drummer drift against any constant grid (this applies to Engine too).

Requires `numpy` (bundled in the app) and **FFmpeg** for decoding: `brew install ffmpeg`. About 1 s per track, several tracks in parallel.

## Install on macOS

**Option A: build locally (one script).** Double-click **INSTALL.command** (or `bash INSTALL.command`). It finds Python 3.10+, builds a self-contained `SAPE.app` with PyInstaller in a temporary environment and installs it to `~/Applications` (the previous app is backed up, the library stays). Offers to install FFmpeg via Homebrew.

**Option B: GitHub Actions.** The workflow *Build macOS apps* (manual or on `v*` tags) builds arm64 and x86_64 ZIPs. Ad-hoc signed, **not notarized**. FFmpeg is not bundled.

**Option C: from source (macOS/Linux):**

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python app.py        # or double-click START.command (uses .venv if present)
```

Without numpy the library works; only analysis is unavailable.

## Features

- Local SQLite library; originals stay where they are. SHA-256 detects identical files, missing files are listed.
- Analysis on demand or automatically after import; table with BPM, Camelot key, LUFS; overview waveform with grid, cue and click-to-seek.
- Nested and smart playlists (BPM, energy, genre, tags, key; `8A` and `Am` are equivalent), drag & drop, search, preview.
- Incremental portable export (`SAPE_EXPORT/` with Music/, Playlists/*.m3u8, manifest), optional conversion to MP3 320 kbit/s 44.1 kHz. FLAC is not supported by the MCX8000 and is marked CONVERT.
- Never deletes foreign files on the target.

| Target | Status |
| --- | --- |
| Generic audio + M3U8 | Implemented |
| Denon MCX8000 (native library incl. analysis data) | Pending reference stick, see below |

## Architecture

- `app.py`: local HTTP server (loopback only, host and write-token checks); UI in the browser
- `sape_core.py`: database, import, compatibility, portable export
- `sape_analysis.py`: analysis engine (numpy + FFmpeg)
- `mcx8000.py`: native exporter boundary, intentionally blocked
- `inspect_denon.py`: read-only collector for an Engine Prime reference stick
- `static/`: UI without external assets
- `tests/`: unit tests, synthetic test tracks (`synth.py`), HTTP smoke test

Data: `~/Library/Application Support/SAPE/sape.sqlite3` (macOS), `~/.local/share/SAPE/` (Linux). Test instance: `python3 app.py --data-dir /tmp/sape-test --port 8766`.

```bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python tests/http_smoke.py     # needs FFmpeg
bash scripts/build-macos.sh              # macOS, creates dist/SAPE.app
```

## Native MCX8000 export: reference stick

Prepare a USB stick with Engine Prime 1.6.1 (MCX8000 compatibility enabled, 2–3 analysed tracks, two playlists sharing a track), then:

```bash
python3 inspect_denon.py "/Volumes/YOUR_STICK" --out ~/Desktop/MCX8000-reference.zip
```

Read-only; audio is excluded, but metadata and paths may be included. Review before sharing. Details in [README.de.md](README.de.md).

## License

No license has been chosen yet. Until one is added, the code is "all rights reserved" even though the repository is public. MIT would be a simple permissive option. No affiliation with Denon DJ / inMusic.
