<p align="center"><img src="packaging/SAPE.png" alt="SAPE icon" width="110"></p>

# SAPE — Standalone Player Engine

**Musik für den Denon MCX8000 im Standalone-Modus vorbereiten – ohne Engine Prime.**

Denon unterstützt den MCX8000 in der aktuellen Software nicht mehr. SAPE ist ein lokaler Ersatz: native Mac-App (Qt) mit Musikbibliothek, Track-Analyse wie in Engine Prime (Tempo, Beatgrid, Tonart, Lautheit, Waveform, Cue), Vorhör-Player und Export auf USB-Sticks. Kein Konto, keine Cloud, kein Browser.

> **Stand: 0.5.2 / frühe Entwicklung.** Bibliothek, Analyse und generischer Export (Audiodateien + M3U8) funktionieren. Das native MCX8000-Format (DENONDJ2 / Engine Library) wird **noch nicht** geschrieben – es wird anhand eines echten Referenzsticks umgesetzt, nicht geraten.

[English README](README.md)

## Track-Analyse

Wie Engine Prime vor einem Export analysiert SAPE jeden Track lokal:

| Wert | Verfahren |
| --- | --- |
| **Tempo (BPM)** | Onsets per Spectral Flux; Kandidaten aus der Autokorrelation (inkl. 2×, ½, 3/2, 2/3), Auswahl über harmonische Periodizität in Fenstern (tolerant gegenüber Live-Drift), Feinbestimmung auf 0,001 BPM über den ganzen Track, Einrasten auf ganze/halbe BPM, wenn das Audio es bestätigt. |
| **Beatgrid** | Konstantes Grid; Phase aus der Kick (Bassband), dann auf den Anschlag gezogen. Downbeat (Taktanfang) aus Abschnittswechseln. |
| **Tonart** | HPCP-artiges Tonklassenprofil (gewhitente Peaks, Subharmonische, Stimmungsschätzung), Temperley-Profile. Anzeige als Camelot (8A) und Notation (Am). |
| **Lautheit** | Integrierte LUFS nach ITU-R BS.1770 / EBU R128 (Gating, K-Bewertung). |
| **Waveform** | 3-Band-Übersicht (Bass/Mitten/Höhen), zusätzlich hochaufgelöst gespeichert. |
| **Cue** | Erster Grid-Beat am ersten Ton. |

Bei Oktavfehlern (z. B. Hip-Hop 80 statt 160 BPM) lassen sich wie in Engine BPM-Bereiche wählen (78–155, 88–175, …). Unsichere Werte erscheinen kursiv.

Validierung: An synthetischen Tracks mit bekannten Werten stimmen Tempo, Grid (< 1 ms), Downbeat, Tonart und Lautheit (exakte BS.1770-Referenzwerte). An 10 echten Pop-/Hip-Hop-Tracks stimmte das Tempo mit der Referenzbibliothek Essentia überein, die Lautheit lag innerhalb von ±0,1 dB, die Tonart in 7–8 von 10 Fällen. Tonarterkennung bleibt schwierig, im Zweifel nach Gehör prüfen. Die Grid-Linien liegen innerhalb von ±10 ms an den gemessenen Anschlägen. Live eingespielte Tracks driften gegen jedes konstante Grid, das gilt auch für Engine.

Benötigt `numpy` (in der App enthalten) und **FFmpeg** zum Dekodieren: `brew install ffmpeg`. Etwa 1 s pro Track, mehrere Tracks parallel.

## Starten und installieren (Mac)

**Aus dem Projektordner – wie TAKT:** **SAPE.app** im Projektordner doppelklicken (lässt sich ins Dock ziehen). Beim ersten Start oder nach geänderten Abhängigkeiten öffnet sich einmal das Terminal mit **Start.command**: Es legt `.venv` an (Python 3.10+), installiert `requirements.txt` und startet SAPE. Danach startet SAPE.app direkt ohne Terminal; Ausgaben landen in `~/Library/Application Support/SAPE/sape.log`. Start.command lässt sich jederzeit direkt doppelklicken, zum Beispiel wenn etwas nicht startet.

**Eigenständige App:** **INSTALL.command** doppelklicken. Sucht Python 3.10+, baut mit PyInstaller in einer temporären Umgebung eine eigenständige `SAPE.app` (Python, Qt und numpy enthalten) und installiert sie nach `~/Applications`. Die vorherige App wird gesichert, die Bibliothek bleibt. Bietet die FFmpeg-Installation über Homebrew an.

**GitHub Actions:** Der Workflow *Build macOS apps* (manuell oder bei `v*`-Tags) baut ZIPs für arm64 und x86_64. Ad-hoc signiert, **nicht notarisiert**. FFmpeg ist nicht enthalten.

**Linux / manuell:**

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

Beide Starter nutzen dieselbe Bibliothek. Ein zweiter Start holt das laufende Fenster nach vorne.

## Funktionen

- Lokale SQLite-Bibliothek; Originale bleiben, wo sie sind. SHA-256 erkennt identische Dateien, fehlende Dateien werden gelistet.
- Analyse automatisch nach dem Import oder über das Menü *Analyse*; abbrechbar, die App bleibt dabei bedienbar.
- Tabelle mit BPM, Camelot-Tonart (farbig wie das Camelot-Rad), LUFS, Energy, Genre, Tags, Qualität (z. B. `MP3 320 kbps`, `WAV 16/44.1`, `FLAC 24/96`), Dateigröße und MCX-Spalte. Sortieren, Spalten verschieben, per Rechtsklick auf die Kopfzeile ein-/ausblenden, Suche über alle Felder (auch `8A` oder `flac`).
- Energy direkt in der Liste per Klick auf die Kreise setzen (nochmal auf denselben Kreis: 0). Genre und Tags per Doppelklick im Feld bearbeiten, mit Vorschlägen aus der Bibliothek. Doppelklick auf Titel oder Künstler spielt den Track.
- MCX-Spalte: `OK` = der MCX8000 spielt die Datei so, wie sie ist. `→ WAV` = spielt der MCX8000 nicht (z. B. FLAC, OGG, 48 kHz, Mono). Konvertiert wird erst beim Export, nur auf dem Ziel, und zwar immer in die einfachste WAV: 16 bit, 44.1 kHz, Stereo, Standard-PCM-Header (44 Byte), keine Zusatzdaten. Eine FLAC mit 16/44.1 ergibt bit-identisches Audio. Das Original bleibt unverändert. Der Tooltip nennt den Grund.
- Was der MCX8000 laut Denon abspielt (User Guide, Support-FAQ): WAV und AIFF mit 16/24 bit, MP3 32–320 kbps, AAC 64–320 kbps, jeweils 44.1 kHz Stereo, auf FAT16/FAT32. Solche Dateien kopiert SAPE unverändert. Aus einer MP3 eine WAV zu machen, brächte keine Qualität zurück, nur größere Dateien.
- Player wie am Deck: scrollende Detail-Waveform mit Beatgrid und Taktnummern (Mausrad zoomt 2–32 s, Ziehen scrubbt), Übersichts-Waveform mit Phrasenlinien (Klick springt), CUE-Taste. Ein Track lädt am Cue-Punkt.
- Verschachtelte und Smart-Playlists (BPM, Energy, Genre, Tags, Tonart; `8A` und `Am` sind gleichwertig). Tracks per Drag & Drop in Playlists ziehen, Reihenfolge per Drag & Drop oder ⌥↑/⌥↓, Dateien aus dem Finder ins Fenster ziehen.
- Inkrementeller portabler Export (`SAPE_EXPORT/` mit Music/, Playlists/*.m3u8, Manifest). Beim Export werden `→ WAV`-Tracks konvertiert (abschaltbar), mit hochwertigem Resampling und Dither auf 16 bit. WAVs tragen keine Tags; Titel und Künstler stehen im Dateinamen und in der Playlist. USB-Laufwerke erscheinen automatisch in der Seitenleiste.
- Löscht am Ziel nie fremde Dateien. Nach dem Export USB/DMG über macOS sicher auswerfen.

### Tastatur

| Taste | Funktion |
| --- | --- |
| Leertaste | Abspielen / Pause |
| Enter / Doppelklick auf Titel oder Künstler | Track laden und abspielen |
| Doppelklick auf Genre oder Tags | Feld bearbeiten (Enter speichert, Esc bricht ab) |
| Klick auf Energy-Kreis | Energy setzen |
| ← / → | 8 Beats zurück / vor |
| 0–5 | Energy für die Auswahl |
| ⌥↑ / ⌥↓ | In der Playlist nach oben / unten |
| Entf | Aus der Playlist entfernen |
| ⌘I | Track bearbeiten (Änderungen nur in der Bibliothek, nie in der Datei) |
| ⌘F | Suchen |
| ⌘O / ⇧⌘O | Ordner / Dateien importieren |
| ⇧⌘A | Auswahl analysieren |
| ⌘N / ⇧⌘N | Neue Playlist / Smart-Playlist |
| ⌘E | Export / USB synchronisieren |

| Ziel | Status |
| --- | --- |
| Generisch: Audio + M3U8 | Umgesetzt |
| Denon MCX8000 (native Bibliothek inkl. Analysedaten) | Wartet auf Referenzstick, siehe unten |

## Architektur

- `app.py`: Startpunkt (Argumente, Bibliothek, eine Instanz pro Bibliothek)
- `sape_gui.py`: Hauptfenster, Dialoge, Player, Hintergrundjobs (Qt / PySide6)
- `sape_widgets.py`: Track-Tabelle, Seitenleiste, Waveform-Ansichten
- `sape_theme.py`: Farben und Stylesheet
- `sape_core.py`: Datenbank, Import, Playlists, Kompatibilität, portabler Export
- `sape_analysis.py`: Analyse-Engine (numpy + FFmpeg)
- `mcx8000.py`: Schnittstelle für den nativen Export, bewusst blockiert
- `inspect_denon.py`: read-only Sammler für einen Engine-Prime-Referenzstick
- `SAPE.app`, `Start.command`: Starter aus dem Projektordner
- `scripts/make_icon.py`: erzeugt `packaging/SAPE.png` und `SAPE.icns`
- `tests/`: Unit-Tests, synthetische Testtracks (`synth.py`), UI-Test (offscreen)

Daten: `~/Library/Application Support/SAPE/` (macOS), `~/.local/share/SAPE/` (Linux). Testinstanz mit eigener Bibliothek: `.venv/bin/python app.py --data-dir /tmp/sape-test`.

```bash
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests -v
.venv/bin/python app.py --data-dir /tmp/sape-test --smoke --screenshot /tmp/sape.png
bash scripts/build-macos.sh              # macOS, erzeugt dist/SAPE.app
```

## Nativer MCX8000-Export: Referenzstick

Für den nativen Export braucht SAPE einen echten Export von Engine Prime als Vorlage:

1. Einen möglichst leeren FAT32-USB-Stick anschließen (vorhandene Daten vorher sichern).
2. Engine Prime 1.6.1 starten, MCX8000 Compatibility aktivieren.
3. Zwei oder drei Tracks mit bekannten Tags/BPM und zwei Playlists anlegen; mindestens ein Track in beiden Playlists. Tracks analysieren, ein paar Hot Cues setzen.
4. Playlists auf den Stick übertragen, zusätzlich **Export to MCX8000** ausführen. Wenn möglich am Gerät testen.
5. Engine Prime schließen, dann im SAPE-Ordner:

```bash
python3 inspect_denon.py "/Volumes/DEIN_STICK" --out ~/Desktop/MCX8000-reference.zip
```

Der Inspector liest nur. Er sammelt Dateiliste, SQLite-Schemata und Nicht-Audiodateien (max. 25 MB pro Datei, 100 MB insgesamt); Audio wird ausgelassen. Das ZIP kann Tracknamen und Pfade enthalten – vor dem Weitergeben prüfen, am besten mit unkritischen Testfiles.

## Lizenz

Privates Projekt, noch keine Lizenz gewählt („alle Rechte vorbehalten“). Keine Verbindung zu Denon DJ / inMusic.
