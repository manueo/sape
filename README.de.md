<p align="center"><img src="packaging/SAPE.png" alt="SAPE icon" width="110"></p>

# SAPE — Standalone Player Engine

**Musik für den Denon MCX8000 im Standalone-Modus vorbereiten – ohne Engine Prime.**

Denon unterstützt den MCX8000 in der aktuellen Software nicht mehr. SAPE ist ein lokaler Ersatz: Musikbibliothek mit Track-Analyse wie in Engine Prime (Tempo, Beatgrid, Tonart, Lautheit, Waveform, Cue) und Export auf USB-Sticks. Kein Konto, keine Cloud.

> **Stand: 0.3.0 / frühe Entwicklung.** Bibliothek, Analyse und generischer Export (Audiodateien + M3U8) funktionieren. Das native MCX8000-Format (DENONDJ2 / Engine Library) wird **noch nicht** geschrieben – es wird anhand eines echten Referenzsticks umgesetzt, nicht geraten.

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

## Installation am Mac

**Variante A – lokal bauen (ein Skript):** **INSTALL.command** doppelklicken (oder `bash INSTALL.command`). Sucht Python 3.10+, baut mit PyInstaller in einer temporären Umgebung eine eigenständige `SAPE.app` und installiert sie nach `~/Applications` (vorherige App wird gesichert, die Bibliothek bleibt). Bietet die FFmpeg-Installation über Homebrew an.

**Variante B – GitHub Actions:** Der Workflow *Build macOS apps* (manuell oder bei `v*`-Tags) baut ZIPs für arm64 und x86_64. Ad-hoc signiert, **nicht notarisiert**. FFmpeg ist nicht enthalten.

**Variante C – aus dem Quellcode (macOS/Linux):**

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python app.py        # oder START.command doppelklicken (nutzt .venv, falls vorhanden)
```

Ohne numpy funktioniert die Bibliothek, nur die Analyse fehlt.

## Funktionen

- Lokale SQLite-Bibliothek; Originale bleiben, wo sie sind. SHA-256 erkennt identische Dateien, fehlende Dateien werden gelistet.
- Analyse auf Knopfdruck oder automatisch nach dem Import; Tabelle mit BPM, Camelot-Tonart, LUFS; Overview-Waveform mit Grid, Cue und Klick zum Springen.
- Verschachtelte und Smart-Playlists (BPM, Energy, Genre, Tags, Tonart; `8A` und `Am` sind gleichwertig), Drag & Drop, Suche, Vorhören.
- Inkrementeller portabler Export (`SAPE_EXPORT/` mit Music/, Playlists/*.m3u8, Manifest), optional Konvertierung nach MP3 320 kbit/s 44,1 kHz. FLAC spielt der MCX8000 nicht ab, daher wird es als CONVERT markiert.
- Löscht am Ziel nie fremde Dateien. Nach dem Export USB/DMG über macOS sicher auswerfen.

| Ziel | Status |
| --- | --- |
| Generisch: Audio + M3U8 | Umgesetzt |
| Denon MCX8000 (native Bibliothek inkl. Analysedaten) | Wartet auf Referenzstick, siehe unten |

## Architektur

- `app.py`: lokaler HTTP-Server (nur Loopback, prüft Host und Schreib-Token); Oberfläche im Browser
- `sape_core.py`: Datenbank, Import, Kompatibilität, portabler Export
- `sape_analysis.py`: Analyse-Engine (numpy + FFmpeg)
- `mcx8000.py`: Schnittstelle für den nativen Export, bewusst blockiert
- `inspect_denon.py`: read-only Sammler für einen Engine-Prime-Referenzstick
- `static/`: Oberfläche ohne externe Assets
- `tests/`: Unit-Tests, synthetische Testtracks (`synth.py`), HTTP-Smoke-Test

Daten: `~/Library/Application Support/SAPE/sape.sqlite3` (macOS), `~/.local/share/SAPE/` (Linux). Testinstanz: `python3 app.py --data-dir /tmp/sape-test --port 8766`.

```bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python tests/http_smoke.py     # benötigt FFmpeg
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

Noch keine Lizenz gewählt. Solange keine hinzugefügt ist, gilt trotz öffentlichem Repo „alle Rechte vorbehalten“. MIT wäre eine einfache, freizügige Option. Keine Verbindung zu Denon DJ / inMusic.
