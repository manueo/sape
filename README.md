<p align="center"><img src="packaging/SAPE.png" alt="SAPE icon" width="110"></p>

# SAPE — Standalone Player Engine

**Prepare your music for the Denon MCX8000 in standalone mode, without Engine Prime.**

Denon no longer supports the MCX8000 in its current software. SAPE is a local-first replacement: a native Mac app (Qt) with a music library, Engine-Prime-style track analysis (tempo, beatgrid, key, loudness, waveform, cue), a preview player and an exporter for USB drives. No account, no cloud, no browser.

> **Status: 0.5.2 / early development.** Library, analysis and the generic export (audio files + M3U8) work. The native MCX8000 format (DENONDJ2 / Engine Library) is **not** written yet: it will be implemented from a real reference stick, not guessed.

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

## Start and install (macOS)

**From the project folder, like TAKT:** double-click **SAPE.app** in the project folder (it can go in the Dock). On the first start, or after the dependencies change, Terminal opens once with **Start.command**: it creates `.venv` (Python 3.10+), installs `requirements.txt` and starts SAPE. After that SAPE.app starts directly without Terminal; output goes to `~/Library/Application Support/SAPE/sape.log`. Start.command can be double-clicked any time, for example when something does not start.

**Standalone app:** double-click **INSTALL.command**. It finds Python 3.10+, builds a self-contained `SAPE.app` (Python, Qt and numpy included) with PyInstaller in a temporary environment and installs it to `~/Applications`. The previous app is backed up, the library stays. Offers to install FFmpeg via Homebrew.

**GitHub Actions:** the *Build macOS apps* workflow (manual or on `v*` tags) builds ZIPs for arm64 and x86_64. Ad-hoc signed, **not notarized**. FFmpeg is not included.

**Linux / manual:**

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

Both launchers use the same library. A second start brings the running window to the front.

## Features

- Local SQLite library; originals stay where they are. SHA-256 detects identical files, missing files are listed.
- Analysis runs automatically after import or from the *Analyse* menu; it can be cancelled and the app stays usable meanwhile.
- Track table with BPM, Camelot key (coloured like the Camelot wheel), LUFS, energy, genre, tags, quality (e.g. `MP3 320 kbps`, `WAV 16/44.1`, `FLAC 24/96`), file size and an MCX column. Sort, reorder columns, show/hide them with a right click on the header, search across all fields (including `8A` or `flac`).
- Set the energy right in the list by clicking the dots (click the same dot again for 0). Double-click genre or tags to edit them in place, with suggestions from the library. Double-click title or artist to play the track.
- MCX column: `OK` = the MCX8000 plays the file as it is. `→ WAV` = the MCX8000 does not play it (e.g. FLAC, OGG, 48 kHz, mono). Conversion only happens on export, on the target, and always to the plainest WAV: 16 bit, 44.1 kHz, stereo, standard PCM header (44 bytes), no extra data. A 16/44.1 FLAC gives bit-identical audio. The original stays unchanged. The tooltip gives the reason.
- What the MCX8000 plays according to Denon (user guide, support FAQ): WAV and AIFF at 16/24 bit, MP3 32–320 kbps, AAC 64–320 kbps, all 44.1 kHz stereo, on FAT16/FAT32. SAPE copies such files unchanged. Turning an MP3 into a WAV would not bring quality back, only bigger files.
- Deck-style player: scrolling detail waveform with beatgrid and bar numbers (mouse wheel zooms 2–32 s, drag to scrub), overview waveform with phrase lines (click to jump), CUE button. A track loads at its cue point.
- Nested and smart playlists (BPM, energy, genre, tags, key; `8A` and `Am` are equivalent). Drag tracks onto playlists, reorder by drag and drop or ⌥↑/⌥↓, drop files from Finder onto the window.
- Incremental portable export (`SAPE_EXPORT/` with Music/, Playlists/*.m3u8, manifest). On export, `→ WAV` tracks are converted (can be turned off), with high-quality resampling and dither to 16 bit. The WAVs carry no tags; title and artist are in the file name and the playlist. USB drives show up in the sidebar automatically.
- Never deletes unrelated files on the target. Eject USB/DMG through macOS after exporting.

### Keyboard

| Key | Action |
| --- | --- |
| Space | Play / pause |
| Return / double-click on title or artist | Load and play track |
| Double-click on genre or tags | Edit the field (Return saves, Esc cancels) |
| Click on an energy dot | Set the energy |
| ← / → | 8 beats back / forward |
| 0–5 | Energy for the selection |
| ⌥↑ / ⌥↓ | Move up / down in the playlist |
| Delete | Remove from the playlist |
| ⌘I | Edit track (changes stay in the library, never in the file) |
| ⌘F | Search |
| ⌘O / ⇧⌘O | Import folder / files |
| ⇧⌘A | Analyse selection |
| ⌘N / ⇧⌘N | New playlist / smart playlist |
| ⌘E | Export / sync USB |

## Architecture

- `app.py`: entry point (arguments, library, one instance per library)
- `sape_gui.py`: main window, dialogs, player, background jobs (Qt / PySide6)
- `sape_widgets.py`: track table, sidebar, waveform views
- `sape_theme.py`: colours and stylesheet
- `sape_core.py`: database, import, playlists, compatibility, portable export
- `sape_analysis.py`: analysis engine (numpy + FFmpeg)
- `mcx8000.py`: native export interface, intentionally blocked
- `inspect_denon.py`: read-only collector for an Engine Prime reference stick
- `SAPE.app`, `Start.command`: launchers for the project folder
- `scripts/make_icon.py`: draws `packaging/SAPE.png` and `SAPE.icns`
- `tests/`: unit tests, synthetic test tracks (`synth.py`), UI test (offscreen)

Data: `~/Library/Application Support/SAPE/` (macOS), `~/.local/share/SAPE/` (Linux). Test instance with its own library: `.venv/bin/python app.py --data-dir /tmp/sape-test`.

```bash
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests -v
.venv/bin/python app.py --data-dir /tmp/sape-test --smoke --screenshot /tmp/sape.png
bash scripts/build-macos.sh              # macOS, builds dist/SAPE.app
```

## Native MCX8000 export: reference stick

Prepare a USB stick with Engine Prime 1.6.1 (MCX8000 compatibility enabled, 2–3 analysed tracks, two playlists sharing a track), then:

```bash
python3 inspect_denon.py "/Volumes/YOUR_STICK" --out ~/Desktop/MCX8000-reference.zip
```

Read-only; audio is excluded, but metadata and paths may be included. Review before sharing. Details in [README.de.md](README.de.md).

## License

Private project, no license chosen yet ("all rights reserved"). No affiliation with Denon DJ / inMusic.
