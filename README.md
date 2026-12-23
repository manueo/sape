<p align="center"><img src="packaging/SAPE.png" alt="SAPE icon" width="110"></p>

# SAPE — Standalone Player Engine

**Prepare your music for the Denon MCX8000 in standalone mode, without Engine Prime.**

Denon no longer supports the MCX8000 in its current software. SAPE is a local-first replacement: a native Mac app (Qt) with a music library, Engine-Prime-style track analysis (tempo, beatgrid, key, loudness, waveform, cue), a preview player and an exporter for USB drives. No account, no cloud, no browser.

> **Status: 1.0.0 / stable.** What changed in which version: [CHANGELOG.md](CHANGELOG.md), in German (in the app: click the version at the top left or *Hilfe → Änderungen*). Library, analysis, player, the portable export (audio files + M3U8) and the native MCX8000 export work. Tested on a real MCX8000: sticks, tracks and playlists are recognised, and the waveform is there as soon as a track loads, for WAV and MP3. The native format (DENONDJ2) was analysed from real reference sticks, see [analytic.md](analytic.md). Still open: [What's next](#whats-next).

[Deutsch](README.de.md)

## Track analysis

Like Engine Prime before an export, SAPE analyses every track locally:

| Value | Method |
| --- | --- |
| **Tempo (BPM)** | Spectral-flux onsets; candidates from autocorrelation (incl. 2x, 1/2, 3/2, 2/3), chosen by harmonic periodicity over windows (tolerates live drift), refined to 0.001 BPM over the whole track, snapped to integer/half BPM when the audio agrees. |
| **Beatgrid** | Constant grid; phase from the kick (low band), then pulled onto the transient. Cross-check against the kick punch (100–580 Hz, no hi-hats): when the low band locks onto a rumble a sixteenth beside the kick, the grid moves onto the kick. Downbeat (bar start) from section changes. |
| **Key** | HPCP-style pitch-class profile (whitened peaks, subharmonics, tuning estimate), Temperley profiles. Shown as Camelot (8A) and notation (Am). |
| **Loudness** | Integrated LUFS according to ITU-R BS.1770 / EBU R128 (gating, K-weighting). |
| **Waveform** | 3-band overview (low/mid/high) and a fine, time-exact waveform for the player: 172 values per second, zero-phase band split, envelope from the analytic signal, so an attack starts where it starts in the audio. |
| **Cue** | At the first sound, quiet intros included (−45 dB below the loud part; a lone click does not count). When a grid beat lies right there (up to 40 ms before or 15 ms after), the cue sits on the beat. |

BPM ranges like in Engine (78–155, 88–175, …) can be chosen when octave errors occur (e.g. hip-hop 80 vs 160 BPM). Uncertain values are shown in italics.

Validation: on synthetic tracks with known values, tempo, grid (< 1 ms), downbeat, key and loudness (exact BS.1770 reference values) are correct. On 10 real pop/hip-hop tracks, tempo matched the Essentia reference library, loudness was within ±0.1 dB, and the key matched in 7–8 of 10 cases. Key detection remains a hard problem, so check it by ear when in doubt. Grid lines sit within ±10 ms of the measured transients. Tracks played by a live drummer drift against any constant grid (this applies to Engine too). Checked on 13 real tracks (techno, pop, hip-hop) with per-beat averaged band profiles: kick punch on the grid, hi-hats exactly half a beat later; one techno track was a sixteenth off (rumble), fixed in 0.6.6.

Analyses from SAPE 0.6.5 or older are refreshed once in the background (beat phase and cue, a few tenths of a second per track) and before every native export. Tempo, key, loudness, waveform and hand-set BPM/key stay as they are.

Requires `numpy` (bundled in the app) and **FFmpeg** for decoding: `brew install ffmpeg`. About 1 s per track, several tracks in parallel.

## Start and install (macOS)

**Download:** ready-made apps for Apple silicon (`arm64`) and Intel (`x86_64`) are on the [Releases](https://github.com/manueo/sape/releases/latest) page. Unzip and move `SAPE.app` to *Applications*. SAPE also needs FFmpeg: `brew install ffmpeg`. The app is not notarized, so macOS blocks the first start: open *System Settings → Privacy & Security* and click *Open Anyway*, or run `xattr -dr com.apple.quarantine /Applications/SAPE.app` in Terminal.

**From the project folder, like TAKT:** double-click **SAPE.app** in the project folder (it can go in the Dock). On the first start, or after the dependencies change, Terminal opens once with **Start.command**: it creates `.venv` (Python 3.10+), installs `requirements.txt` and starts SAPE. After that SAPE.app starts directly without Terminal; output goes to `~/Library/Application Support/SAPE/sape.log`. Start.command can be double-clicked any time, for example when something does not start.

**Standalone app:** double-click **INSTALL.command**. It finds Python 3.10+, builds a self-contained `SAPE.app` (Python, Qt and numpy included) with PyInstaller in a temporary environment and installs it to `~/Applications`. The previous app is backed up, the library stays. Offers to install FFmpeg via Homebrew.

**GitHub Actions:** the *Build macOS apps* workflow (manual or on `v*` tags) builds ZIPs for arm64 and x86_64; on a `v*` tag it publishes them as a GitHub release. If a runner was missing, a manual run (*Run workflow*, e.g. `arch` = `arm64`, `release_tag` = `v1.0.0`) builds that tag and attaches the missing app to its release. Ad-hoc signed, **not notarized**. FFmpeg is not included.

**Linux / manual:**

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

Both launchers use the same library. A second start brings the running window to the front.

## Features

- Local SQLite library; originals stay where they are. SHA-256 detects identical files, missing files are listed.
- Analysis runs automatically after import or from the *Analyse* menu; it can be cancelled and the app stays usable meanwhile.
- Track table with BPM, Camelot key (coloured like the Camelot wheel), LUFS, energy, genre, tags, quality (e.g. `MP3 320 kbps`, `WAV 16/44.1`, `FLAC 24/96`), file size, MCX column, *Hinzugefügt* (added: date and time of import) and *Ort* (location: folder and file name; double-click reveals the file in Finder). Sort, reorder columns, show/hide them with a right click on the header, search across all fields (including `8A`, `flac`, folder names or a date such as `16.12.2026`).
- Set the energy right in the list by clicking the dots (click the same dot again for 0). Double-click genre or tags to edit them in place, with suggestions from the library. Double-click title or artist to play the track.
- MCX column: `OK` = the MCX8000 plays the file as it is (WAV 16/24 bit, MP3, AAC, each 44.1 kHz stereo); it is copied unchanged. `→ WAV` = lossless source the MCX8000 does not play as it is (FLAC, ALAC, AIFF, 48 kHz, mono, …): on export it becomes the plainest WAV, 16 bit, 44.1 kHz, stereo, standard 44-byte PCM header; a 16/44.1 FLAC gives bit-identical audio. `→ MP3` = lossy source (OGG, Opus, WMA, MP3 at 48 kHz, mono MP3, …): it becomes MP3 320 kbps CBR, 44.1 kHz, stereo, with a LAME header so beat grid and cues stay sample-exact; a WAV of lossy audio would only be bigger. Conversion only happens on export, on the target. The original stays unchanged. The tooltip gives the reason.
- What the MCX8000 plays according to Denon (user guide, support FAQ): WAV and AIFF at 16/24 bit, MP3 32–320 kbps, AAC 64–320 kbps, all 44.1 kHz stereo, on FAT16/FAT32. AIFF still becomes WAV on export: the audio stays identical, and only for WAV and MP3 is it known where the MCX8000 looks for the analysis (see below).
- Deck-style player with its own engine (`sape_deck.py`): the track is decoded once to PCM, so loops are gapless and exact to the sample and CUE reacts in about 50 ms. Scrolling detail waveform with beatgrid and bar numbers (mouse wheel zooms from 32 s down to a quarter second; below 2 s the real waveform from the audio is drawn over the bands; drag to scrub; right click puts cue, hot cue or loop exactly there), overview waveform with phrase lines (click to jump). A track loads at its cue point.
- CUE like on the MCX8000: while playing it returns to the cue and pauses; standing on the cue, it plays while held; paused elsewhere, it moves the cue there (with **Q** onto the beat). Right click: back to the automatic cue. The cue set by hand goes to the stick.
- Loops of 4, 8, 16 or 32 beats, marked green in both waveforms; one saved loop per track, **L** re-enters or leaves it. Not written to the stick yet: how the MCX8000 stores saved loops is still unknown.
- Hot cues 1–8 like the MCX8000 pads: an empty pad sets the cue, a set pad jumps to it, Shift+click or right click deletes, keys 1–8. With **Q** new hot cues snap to the beat. They show in both waveforms in colour, and the native export writes them to the stick.
- Library as a tree: playlists nest (e.g. Techno › Raw, Bounce). A parent playlist shows every track below it. Sort playlists in by dragging or with right click → *Verschieben nach*. *Playlist → Playlists aus Ordnern anlegen …* builds the tree from the folders on disk. The view *Nicht einsortiert* lists tracks in no playlist, the *Playlists* column where a track is.
- Nested and smart playlists (BPM, energy, genre, tags, key; `8A` and `Am` are equivalent). Drag tracks onto playlists, reorder by drag and drop or ⌥↑/⌥↓, drop files from Finder onto the window.
- **Sorting tracks into playlists with the keyboard**: **→** opens the playlists next to the track (typing filters, Enter adds, a new name creates a playlist), **⌘1–⌘9** sorts straight into the playlist with that quick key (right-click a playlist → *Schnelltaste*, quick key). Then the next track is selected, and if the track was playing, the next one plays. **⌘Z** undoes adding and removing. While dragging, the target playlist gets a gold outline.
- **Export order** per playlist (export dialog or right-click), sub-playlists inherit it. Your own *sort logics* with up to four levels (artist, title, BPM, key, energy, LUFS, duration, date added …, ascending or descending). Applies to the MCX8000, the portable export and M3U.
- **M3U export** (*Datei → Playlists als M3U exportieren*, ⇧⌘E): all playlists at once or one by one, tracks linked relative to the playlist file or absolute, flat or in subfolders like in SAPE, `.m3u` or `.m3u8`. Points at the music where it is, copies nothing.
- **Backups** of the library (`sape_backup.py`): automatic at start and every 24 hours when something changed (the last 7 are kept), by hand, before every library update and before every restore. *Datei → Sicherungen …* lists them and restores with one click. Folder: `Backups/` next to the library, can be changed.
- Incremental portable export (`SAPE_EXPORT/` with Music/, Playlists/*.m3u8, manifest). On export, `→ WAV` and `→ MP3` tracks are converted (can be turned off), with high-quality resampling where the sample rate differs and dither where bits are reduced. The WAVs carry no tags (title and artist are in the file name and the playlist), the MP3s carry title, artist, album and genre from SAPE. MP3 conversion needs an FFmpeg with libmp3lame (Homebrew's has it).
- **Native MCX8000 export**: The export dialog has the mode “MCX8000 nativ (DENONDJ2)”. SAPE then writes `DENONDJ2/` with `egiWork/0.egi`–`3.egi`, `.DDJMEMO/*.mmp` for MP3 and `*.mwv` for WAV (tempo, beatgrid, cue, waveform; like Engine Prime, the MCX8000 only reads the name that matches the audio format), `.PLAYLIST/*.dpl` and the audio files. If a `DENONDJ2` library already exists, new tracks and playlists are **added** by default; existing audio, `.mmp` and playlists stay, and only new tracks are copied to the stick. Already present tracks are detected by title/artist/album/duration and not duplicated; playlists with the same name are merged. Tracks that are already on the stick keep their files: WAVs from SAPE 0.6.3 or older have their analysis under the wrong name (`.mmp`), so the MCX8000 draws their waveform only while playing until the library is replaced. Alternatively the library can be replaced, in which case the old one goes to the volume’s trash instead of being deleted file by file from the USB stick. An existing `Engine Library` is left untouched. The native export uses SAPE's analysis (BPM, grid start, cue, 3-band waveform) and SAPE metadata; when adding, existing metadata such as label, track number and comment is preserved. Not generated yet: the Ngram search index and `4.egi`; adding rewrites the EGI metadata, so an existing search index/`4.egi` is not preserved. New tracks still lack label, year and track number from audio tags; the legacy comment is filled from SAPE notes. A stick holds at most 2046 tracks (including those already on it); anything larger is rejected with a clear message.
- **View stick / files**: Click a USB drive in the sidebar to open a read-only view with two tabs. *Playlists* shows the `DENONDJ2` library with the same track and playlist tree as on the device, with *Hinzugefügt* (added) and *Pfad* (path on the stick); every column sorts, the search also finds folders and dates, and double-click reveals the file in Finder. *Files* lists the files on the drive with name, type, size, modification date and path in two collapsible groups: *Tracks* (the music files, expanded) and *Other files* (database, `.mmp`, `.dpl` and everything else, collapsed); the search field filters both. Double-click reveals the selected file in Finder. “Copy to computer …” copies the selection, all tracks or all files to the computer (destination folder, optional folder structure, optional overwrite, progress and cancel). The file list also works when there is no `DENONDJ2` library and therefore includes files that are not in the playlists or the `.egi` catalog. Or use *File → View stick / files …*. The technical side of the native export is documented in [analytic.md](analytic.md).
- Never deletes unrelated files on the target. Native export adds to an existing library by default; only when replacement is explicitly selected does the old `DENONDJ2` library go to the trash. One exception: the `._` companion files macOS puts next to every file it writes to a FAT32 stick are removed again inside `DENONDJ2` or `SAPE_EXPORT`; the MCX8000 would otherwise see them as broken playlists and tracks. Eject the stick after exporting, right in SAPE: ⏏ next to the drive in the sidebar, “Auswerfen” in the stick view or the context menu, or the eject button in the export summary. SAPE refuses while an export is running and names the program if another one still uses the stick.

### Keyboard

| Key | Action |
| --- | --- |
| Space | Play / pause |
| Return / double-click on title or artist | Load and play track |
| Double-click on genre or tags | Edit the field (Return saves, Esc cancels) |
| Click on an energy dot | Set the energy |
| ⇧← / ⇧→ | 8 beats back / forward |
| → | Sort the selection into a playlist (typing filters, Enter or → adds) |
| ⌘1 … ⌘9 | Straight into the playlist with that quick key |
| ← | To the sidebar (↑/↓ switches the view, Enter goes back) |
| E, then 0–5 | Energy for the selection |
| 1–8 | Hot cues |
| ⌘Z | Undo adding / removing |
| ⌥↑ / ⌥↓ | Move up / down in the playlist |
| Delete | Remove from the playlist |
| ⌘I | Edit track (changes stay in the library, never in the file) |
| ⌘F | Search |
| ⌘O / ⇧⌘O | Import folder / files |
| ⇧⌘A | Analyse selection |
| ⌘N / ⇧⌘N | New playlist / smart playlist |
| ⌘E | Export / sync USB |
| ⇧⌘E | Export playlists as M3U |

All keys in the app: *Hilfe → Tastatur*.

## What's next

- **Loop engine (1.1).** SAPE plays loops of 4–32 beats and keeps one saved loop per track, but does not write loops to the stick yet: how the MCX8000 stores saved loops is still unknown.
- **Large sticks on the device.** Since 0.9.1 the native export handles up to 2046 tracks. Libraries with more than 682 tracks have not been tested on a real MCX8000 yet.
- **Search index.** The Ngram search index and `4.egi` are not generated yet.
- **Tags of new tracks.** Label, year and track number from the audio tags do not reach the stick yet.

Bug reports and ideas: [Issues](https://github.com/manueo/sape/issues).

## Architecture

- `app.py`: entry point (arguments, library, one instance per library)
- `sape_gui.py`: main window, dialogs, player, background jobs (Qt / PySide6)
- `sape_deck.py`: player engine (FFmpeg to PCM, own audio thread, sample-exact loops)
- `sape_widgets.py`: track table, sidebar, waveform views
- `sape_theme.py`: colours and stylesheet
- `sape_core.py`: database, import, playlists, sort logics, compatibility, portable export, M3U
- `sape_backup.py`: library backups (SQLite backup API), pruning, restore
- `sape_analysis.py`: analysis engine (numpy + FFmpeg)
- `mcx8000.py`: legacy format (`.dpl`, `.mmp`, `.egi`): reader and writers for `.dpl`/`.mmp`
- `sape_mcx_export.py`, `mcx_templates.py`: native DENONDJ2 writer, catalog/page templates and SAPE-analysis-to-`.mmp` mapping
- `sape_filecopy.py`: copying stick files to the computer with progress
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

## Native MCX8000 export: reference and validation

Native export is built into SAPE and does not require a reference stick on the destination computer. The static format pages (catalog, descriptors, schemas) are taken from Engine Prime 1.6.1 references; dynamic pages, blobs, overflow slots, text trees and performance files are generated by SAPE. A reference stick remains useful for tests and further development: create one with Engine Prime 1.6.1 (MCX8000 compatibility, a few analysed tracks and two playlists sharing a track), then collect it:

```bash
python3 inspect_denon.py "/Volumes/YOUR_STICK" --out ~/Desktop/MCX8000-reference.zip
```

Read-only; audio is excluded, but metadata and paths may be included. Review before sharing. Details in [README.de.md](README.de.md).

The analysis of a reference stick is in [analytic.md](analytic.md). The legacy reader can be checked directly against a stick:

```bash
.venv/bin/python mcx8000.py "/Volumes/YOUR_STICK"
```

A second analysed reference state with a 609-track playlist is documented in [analytic.md](analytic.md): the reader reconstructs 616 tracks from multi-page text trees, blob page chains and overflow slots; the writer builds the corresponding core structures for arbitrary SAPE playlists. Still open are mainly the meaning of `4.egi`, the search/ngram indexes, the remaining header/system fields and validation on a real MCX8000.

## License

[MIT](LICENSE).

SAPE is not affiliated with Denon DJ or inMusic. Denon DJ, Engine Prime and MCX8000 are trademarks of their owners and are named only to describe compatibility. The format pages in `mcx_templates.py` (table schemas, catalog, the standard genre tree) come from an export by Engine Prime 1.6.1. SAPE needs them to write a library the MCX8000 reads; they contain no program code.

SAPE is a personal project. Issues and pull requests are welcome, but there is no support promise.
