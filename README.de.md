# SAPE 0.2 — Standalone Audio Player Exporter

[English README](README.md)

Lokale, plattformübergreifende Musikverwaltung (Mac / Linux). Kein Onlinekonto, kein Cloud-Upload. Python-Backend mit SQLite, lokales Web-UI im Standardbrowser. Noch keine native macOS-App; kein Electron, keine PHP-/Node-Serverinstallation.

## Start am Mac

ZIP entpacken und **INSTALL.command** doppelklicken. Das Skript erstellt mit PyInstaller eine eigenständige `SAPE.app` und installiert sie in `~/Applications`. Internetzugang und Python 3.10+ werden für den Build benötigt. FFmpeg kann bei vorhandenem Homebrew nach Bestätigung installiert werden. Nach dem Build ist kein separates Python mehr zum Start der App nötig.

Alternativ erzeugt der mitgelieferte GitHub-Actions-Workflow App-ZIPs für Apple Silicon und Intel. Diese Builds sind nicht Apple-notarisiert und enthalten FFmpeg nicht.

Direktstart aus dem Quellcode: im Terminal in den entpackten Ordner SAPE wechseln:

```bash
python3 app.py
```

Oder START.command per Doppelklick starten (gegebenenfalls Rechtsklick → Öffnen). Python 3.10+ erforderlich. Falls der Port 8765 belegt ist, nimmt SAPE automatisch einen freien Port. Der Browser öffnet sich automatisch. Zum Beenden das Power-Symbol rechts oben in der Oberfläche verwenden oder im Terminal Ctrl+C drücken. Laufende Aufträge zuerst beenden.

Für Metadaten, kompatibilitätsbezogene Formatprüfung und Konvertierung empfiehlt sich FFmpeg (inkl. ffprobe):

```bash
brew install ffmpeg
```

Ohne FFmpeg funktionieren Import, Playlists und generisches Kopieren. Metadaten fehlen dann weitgehend. Nicht alle Audioformate werden vom Browser abgespielt. Für AIFF u. a. erzeugt SAPE mit FFmpeg einen lokalen MP3-Vorschaucache.

Optionale BPM-/Tonart-Schätzung (nur im Quellcode-Modus), am besten in einer frischen virtuellen Umgebung (Python 3.11/3.12 empfohlen):

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-analysis.txt
python app.py
```

Die Analyse ist heuristisch, auf die ersten 180 Sekunden begrenzt; Halb-/Doppeltempo sowie falsche Tonarterkennung sind möglich. Bestehende BPM/Key-Werte werden bei expliziter Analyse ersetzt. Kein Beatgrid, keine Cues und keine Denon-Waveforms in dieser Version.

## Workflow

- Import: Musikordner bzw. Dateipfade angeben oder auswählen. SAPE referenziert die Originale; SHA-256 erkennt byte-identische Dateien.
- Track-Tags, Energy 0–5, BPM, Genre, Tonart, Notizen können in der lokalen DB bearbeitet werden. Original-Tags bleiben unverändert.
- Normale und verschachtelte Playlists: Titel per Auswahl oder Drag & Drop hinzufügen, per Pfeil in Standardansicht umsortieren. Smart Playlists filtern nach BPM, Energy, Genre, Tags und Tonart.
- Doppelklick oder Play für Vorschau. Fehlende Dateien sind in der Sidebar aufgelistet. Erneuter Import einer verschobenen identischen Datei aktualisiert den alten Pfad, falls das alte Original fehlt.
- Export: ein Volume unter /Volumes, ein eingebundenes Disk-Image oder beliebiges existierendes Verzeichnis wählen; Playlists markieren, Vorschau des Exports bestätigen. Portabler Export in **SAPE_EXPORT** mit Music/, Playlists/ und eigenem Manifest. Tracks in mehreren Playlists werden nur einmal kopiert. Geprüfte unveränderte Zieldateien werden übersprungen. Ein vorhandenes verwaltetes CRATE_EXPORT wird weiterverwendet. Optional werden nicht passende Formate als MP3 320 kbit/s / 44,1 kHz / Stereo konvertiert; Original bleibt unberührt.
- Kein automatisches Löschen alter Exporte: entfernte oder umbenannte Tracks/Playlists können am Ziel verbleiben. Das Manifest kennzeichnet SAPE-eigene Dateien. Nach der Synchronisierung USB/DMG über macOS sicher auswerfen.

## WICHTIG: Denon MCX8000

Dies ist kein fertiger Denon-Exporter! Der Export ist **generisch** (M3U8 mit relativen Pfaden). Ob diese Playlist-Dateien am MCX8000 lesbar sind, ist nicht bestätigt. Engine-kompatible Crates/Playlists, Beatgrids, Waveforms und Hot Cues fehlen. Das native DENONDJ2-Format wird absichtlich noch nicht geschrieben. Der Adapter in mcx8000.py blockiert native Exporte, bis wir das Format anhand des Referenzsticks analysiert haben.

Die Formatspalte prüft konservativ MP3, PCM WAV/AIFF, AAC, 44,1 kHz / Stereo und bei PCM 16/24 Bit. Sie ist keine Garantie für ein abspielbares Denon-File; AAC-Container, Bitrate und Geräte-Firmware können weitere Grenzen haben.

## Referenzexport morgen

1. Einen echten, möglichst leeren FAT32-USB-Stick über den Hub anschließen. Falls der Stick formatiert werden muss, vorhandene Daten zuerst sichern.
2. Engine Prime 1.6.1 starten. MCX8000 Compatibility aktivieren.
3. Zwei oder drei Tracks mit bekannten Tags/BPM und zwei Playlists erstellen, wobei mindestens ein Track in beiden Playlists vorkommt. Tracks analysieren.
4. Playlists auf den Stick übertragen, zusätzlich den speziellen **Export to MCX8000** ausführen. Falls möglich, den Stick am Gerät testen.
5. Engine Prime schließen. Mit dem Stick am Mac im SAPE-Ordner ausführen:

```bash
ls /Volumes
python3 inspect_denon.py "/Volumes/DEIN_STICK" --out ~/Desktop/MCX8000-reference.zip
```

Der Inspector liest nur, sammelt eine Dateiliste, SQLite-Schemata und Nicht-Audiodateien aus DENONDJ2 und Engine Library (max. 25 MB pro Datei, 100 MB insgesamt; größere Dateien werden gelistet). Bekannte Audio-Endungen und einige Audio-Signaturen werden ausgelassen. Das ZIP kann Tracknamen, lokale Pfade und weitere Metadaten enthalten. Vor Upload prüfen; bei einem Testexport am besten eigene kurze, unkritische Audiofiles verwenden.

## Daten und Architektur

- DB macOS: ~/Library/Application Support/SAPE/sape.sqlite3 (eine bestehende CRATE-Bibliothek wird einmalig kopiert, Original bleibt erhalten)
- DB Linux: ~/.local/share/SAPE/sape.sqlite3
- Isolierter Testmodus: `python3 app.py --data-dir /tmp/sape-test --port 8766`
- app.py: lokaler HTTP-Server (bindet nur 127.0.0.1, prüft Host und Schreib-Token)
- sape_core.py: Datenbank, Import, Formatprüfung, portabler Export
- mcx8000.py: Native-Exporter-Schnittstelle, bewusst blockiert
- static/: Oberfläche ohne externe Assets oder JS-Abhängigkeiten
- inspect_denon.py: read-only Referenzwerkzeug
- tests/: automatisierte Kern-Tests

```bash
python3 -m unittest discover -s tests -v
python3 tests/http_smoke.py  # benötigt FFmpeg
```

Experimenteller Entwicklungsstand. Mac-spezifisches Ordner-Auswahlfenster und optionaler librosa-Lauf müssen am Zielrechner noch geprüft werden. Die Kernfunktionen können ohne Mac/Denon getestet werden, die native Wiedergabekompatibilität nicht.
