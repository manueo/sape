<p align="center"><img src="packaging/SAPE.png" alt="SAPE icon" width="110"></p>

# SAPE — Standalone Player Engine

**Musik für den Denon MCX8000 im Standalone-Modus vorbereiten – ohne Engine Prime.**

Denon unterstützt den MCX8000 in der aktuellen Software nicht mehr. SAPE ist ein lokaler Ersatz: native Mac-App (Qt) mit Musikbibliothek, Track-Analyse wie in Engine Prime (Tempo, Beatgrid, Tonart, Lautheit, Waveform, Cue), Vorhör-Player und Export auf USB-Sticks. Kein Konto, keine Cloud, kein Browser.

> **Stand: 1.0.0 / stabil.** Was sich in welcher Version geändert hat: [CHANGELOG.md](CHANGELOG.md) (in der App: Klick auf die Version oben links oder *Hilfe → Änderungen*). Bibliothek, Analyse, Player, der portable Export (Audiodateien + M3U8) und der native MCX8000-Export funktionieren. Getestet auf einem echten MCX8000: Stick, Tracks und Playlists werden erkannt, und die Wellenform ist sofort beim Laden da, bei WAV und MP3. Das native Format (DENONDJ2) wurde anhand echter Referenzsticks analysiert, siehe [analytic.md](analytic.md). Noch offen: [Was als Nächstes kommt](#was-als-nächstes-kommt).

[English README](README.md)

## Track-Analyse

Wie Engine Prime vor einem Export analysiert SAPE jeden Track lokal:

| Wert | Verfahren |
| --- | --- |
| **Tempo (BPM)** | Onsets per Spectral Flux; Kandidaten aus der Autokorrelation (inkl. 2×, ½, 3/2, 2/3), Auswahl über harmonische Periodizität in Fenstern (tolerant gegenüber Live-Drift), Feinbestimmung auf 0,001 BPM über den ganzen Track, Einrasten auf ganze/halbe BPM, wenn das Audio es bestätigt. |
| **Beatgrid** | Konstantes Grid; Phase aus der Kick (Bassband), dann auf den Anschlag gezogen. Gegenprobe am Kick-Anschlag (100–580 Hz, ohne Hi-Hats): Rastet das Bassband auf ein Rumble eine Sechzehntel neben der Kick ein, rückt das Grid auf die Kick. Downbeat (Taktanfang) aus Abschnittswechseln. |
| **Tonart** | HPCP-artiges Tonklassenprofil (gewhitente Peaks, Subharmonische, Stimmungsschätzung), Temperley-Profile. Anzeige als Camelot (8A) und Notation (Am). |
| **Lautheit** | Integrierte LUFS nach ITU-R BS.1770 / EBU R128 (Gating, K-Bewertung). |
| **Waveform** | 3-Band-Übersicht (Bass/Mitten/Höhen) und eine feine, zeitgenaue Wellenform für den Player: 172 Werte pro Sekunde, Bandtrennung ohne Phasenversatz, Hüllkurve über das analytische Signal, ein Anschlag beginnt dort, wo er im Audio beginnt. |
| **Cue** | Am ersten Ton, auch bei leisen Intros (−45 dB unter dem lauten Teil; ein einzelner Knackser zählt nicht). Liegt ein Grid-Beat direkt daran (bis 40 ms davor oder 15 ms danach), sitzt der Cue auf dem Beat. |

Bei Oktavfehlern (z. B. Hip-Hop 80 statt 160 BPM) lassen sich wie in Engine BPM-Bereiche wählen (78–155, 88–175, …). Unsichere Werte erscheinen kursiv.

Validierung: An synthetischen Tracks mit bekannten Werten stimmen Tempo, Grid (< 1 ms), Downbeat, Tonart und Lautheit (exakte BS.1770-Referenzwerte). An 10 echten Pop-/Hip-Hop-Tracks stimmte das Tempo mit der Referenzbibliothek Essentia überein, die Lautheit lag innerhalb von ±0,1 dB, die Tonart in 7–8 von 10 Fällen. Tonarterkennung bleibt schwierig, im Zweifel nach Gehör prüfen. Die Grid-Linien liegen innerhalb von ±10 ms an den gemessenen Anschlägen. Live eingespielte Tracks driften gegen jedes konstante Grid, das gilt auch für Engine. Geprüft an 13 echten Tracks (Techno, Pop, Hip-Hop) über gemittelte Bandprofile pro Beat: Kick-Anschlag auf dem Grid, Hi-Hats genau einen halben Beat später; ein Techno-Track lag eine Sechzehntel daneben (Rumble), das ist seit 0.6.6 behoben.

Analysen aus SAPE 0.6.5 oder älter frischt SAPE einmal im Hintergrund auf (Beatgrid-Phase und Cue, wenige Zehntelsekunden pro Track) und vor jedem nativen Export. Tempo, Tonart, Lautheit, Waveform und von Hand gesetzte BPM/Tonart bleiben unverändert.

Benötigt `numpy` (in der App enthalten) und **FFmpeg** zum Dekodieren: `brew install ffmpeg`. Etwa 1 s pro Track, mehrere Tracks parallel.

## Starten und installieren (Mac)

**Download:** Fertige Apps für Apple Silicon (`arm64`) und Intel (`x86_64`) liegen auf der Seite [Releases](https://github.com/manueo/sape/releases/latest). Entpacken und `SAPE.app` nach *Programme* ziehen. SAPE braucht außerdem FFmpeg: `brew install ffmpeg`. Die App ist nicht notarisiert, deshalb blockiert macOS den ersten Start: *Systemeinstellungen → Datenschutz & Sicherheit* öffnen und *Dennoch öffnen* klicken, oder im Terminal `xattr -dr com.apple.quarantine /Applications/SAPE.app` ausführen.

**Aus dem Projektordner – wie TAKT:** **SAPE.app** im Projektordner doppelklicken (lässt sich ins Dock ziehen). Beim ersten Start oder nach geänderten Abhängigkeiten öffnet sich einmal das Terminal mit **Start.command**: Es legt `.venv` an (Python 3.10+), installiert `requirements.txt` und startet SAPE. Danach startet SAPE.app direkt ohne Terminal; Ausgaben landen in `~/Library/Application Support/SAPE/sape.log`. Start.command lässt sich jederzeit direkt doppelklicken, zum Beispiel wenn etwas nicht startet.

**Eigenständige App:** **INSTALL.command** doppelklicken. Sucht Python 3.10+, baut mit PyInstaller in einer temporären Umgebung eine eigenständige `SAPE.app` (Python, Qt und numpy enthalten) und installiert sie nach `~/Applications`. Die vorherige App wird gesichert, die Bibliothek bleibt. Bietet die FFmpeg-Installation über Homebrew an.

**GitHub Actions:** Der Workflow *Build macOS apps* (manuell oder bei `v*`-Tags) baut ZIPs für arm64 und x86_64; bei einem `v*`-Tag veröffentlicht er sie als GitHub-Release. Fehlte ein Runner, baut ein manueller Lauf (*Run workflow*, z. B. `arch` = `arm64`, `release_tag` = `v1.0.0`) diesen Tag und hängt die fehlende App an sein Release. Ad-hoc signiert, **nicht notarisiert**. FFmpeg ist nicht enthalten.

**Linux / manuell:**

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

Beide Starter nutzen dieselbe Bibliothek. Ein zweiter Start holt das laufende Fenster nach vorne.

## Funktionen

- Lokale SQLite-Bibliothek; Originale bleiben, wo sie sind. SHA-256 erkennt identische Dateien, fehlende Dateien werden gelistet.
- Analyse automatisch nach dem Import oder über das Menü *Analyse*; abbrechbar, die App bleibt dabei bedienbar.
- Tabelle mit BPM, Camelot-Tonart (farbig wie das Camelot-Rad), LUFS, Energy, Genre, Tags, Qualität (z. B. `MP3 320 kbps`, `WAV 16/44.1`, `FLAC 24/96`), Dateigröße, MCX-Spalte, *Hinzugefügt* (Datum und Uhrzeit des Imports) und *Ort* (Ordner und Dateiname; Doppelklick zeigt die Datei im Finder). Sortieren, Spalten verschieben, per Rechtsklick auf die Kopfzeile ein-/ausblenden, Suche über alle Felder (auch `8A`, `flac`, Ordnernamen oder ein Datum wie `16.12.2026`).
- Energy direkt in der Liste per Klick auf die Kreise setzen (nochmal auf denselben Kreis: 0). Genre und Tags per Doppelklick im Feld bearbeiten, mit Vorschlägen aus der Bibliothek. Doppelklick auf Titel oder Künstler spielt den Track.
- MCX-Spalte: `OK` = spielt der MCX8000 so, wie sie ist (WAV 16/24 bit, MP3, AAC, jeweils 44.1 kHz Stereo); wird unverändert kopiert. `→ WAV` = verlustfreie Quelle, die der MCX8000 so nicht spielt (FLAC, ALAC, AIFF, 48 kHz, Mono …): wird beim Export zur einfachsten WAV, 16 bit, 44.1 kHz, Stereo, Standard-PCM-Header (44 Byte); eine FLAC mit 16/44.1 ergibt bit-identisches Audio. `→ MP3` = verlustbehaftete Quelle (OGG, Opus, WMA, MP3 mit 48 kHz, Mono-MP3 …): wird zur MP3 320 kbps CBR, 44.1 kHz, Stereo, mit LAME-Header, damit Beatgrid und Cues samplegenau bleiben; eine WAV aus verlustbehaftetem Audio wäre nur größer. Konvertiert wird erst beim Export, nur auf dem Ziel. Das Original bleibt unverändert. Der Tooltip nennt den Grund.
- Was der MCX8000 laut Denon abspielt (User Guide, Support-FAQ): WAV und AIFF mit 16/24 bit, MP3 32–320 kbps, AAC 64–320 kbps, jeweils 44.1 kHz Stereo, auf FAT16/FAT32. AIFF wird beim Export trotzdem zu WAV: Das Audio bleibt identisch, und nur bei WAV und MP3 ist bekannt, wo der MCX8000 die Analyse sucht (siehe unten).
- Player wie am Deck mit eigener Wiedergabe (`sape_deck.py`): Der Track wird einmal zu PCM dekodiert, Loops laufen lückenlos und sampelgenau, CUE reagiert in rund 50 ms. Scrollende Detail-Waveform mit Beatgrid und Taktnummern (Mausrad zoomt von 32 s bis auf eine Viertelsekunde; unter 2 s erscheint die echte Wellenform aus dem Audio über den Bändern; Ziehen scrubbt; Rechtsklick setzt Cue, Hot Cue oder Loop genau dort), Übersichts-Waveform mit Phrasenlinien (Klick springt). Ein Track lädt am Cue-Punkt.
- CUE wie am MCX8000: beim Spielen zurück zum Cue und Pause; steht der Track am Cue, spielt er, solange CUE gedrückt ist; pausiert an anderer Stelle setzt CUE den Cue dorthin (mit **Q** auf den Beat). Rechtsklick: zurück zum automatischen Cue. Der eigene Cue kommt auf den Stick.
- Loops über 4, 8, 16 oder 32 Beats, grün markiert in beiden Wellenformen; ein gespeicherter Loop pro Track, **L** springt hinein oder hinaus. Noch nicht auf dem Stick: Wie der MCX8000 gespeicherte Loops ablegt, ist noch unbekannt.
- Hot Cues 1–8 wie auf den Pads des MCX8000: Ein leeres Pad setzt den Hot Cue, ein gesetztes springt dorthin, Shift+Klick oder Rechtsklick löscht, Tasten 1–8. Mit **Q** rasten neue Hot Cues auf den Beat ein. Sie erscheinen farbig in beiden Wellenformen, und der native Export schreibt sie auf den Stick.
- Bibliothek als Baum: Playlists lassen sich verschachteln (z. B. Techno › Raw, Bounce). Eine übergeordnete Playlist zeigt alle Tracks darunter. Playlists per Ziehen einsortieren oder per Rechtsklick → *Verschieben nach*. *Playlist → Playlists aus Ordnern anlegen …* baut den Baum aus der Ordnerstruktur auf der Festplatte. Die Ansicht *Nicht einsortiert* zeigt Tracks ohne Playlist, die Spalte *Playlists*, wo ein Track liegt.
- Verschachtelte und Smart-Playlists (BPM, Energy, Genre, Tags, Tonart; `8A` und `Am` sind gleichwertig). Tracks per Drag & Drop in Playlists ziehen, Reihenfolge per Drag & Drop oder ⌥↑/⌥↓, Dateien aus dem Finder ins Fenster ziehen.
- **Einsortieren mit der Tastatur**: **→** öffnet neben dem Track die Playlists (tippen filtert, Enter legt hinein, ein neuer Name legt eine Playlist an), **⌘1–⌘9** sortiert ohne Nachfrage in die Playlist mit dieser Schnelltaste (Rechtsklick auf eine Playlist → *Schnelltaste*). Danach geht es zum nächsten Track, und lief der Track, spielt der nächste. **⌘Z** macht Einsortieren und Entfernen rückgängig. Beim Ziehen ist die Ziel-Playlist golden umrandet.
- **Sortierung beim Export** pro Playlist (Export-Dialog oder Rechtsklick), Unterplaylists erben sie. Eigene *Sortierlogiken* mit bis zu vier Stufen (Künstler, Titel, BPM, Tonart, Energy, LUFS, Dauer, Hinzugefügt …, auf- oder absteigend). Gilt für MCX8000, portablen Export und M3U.
- **M3U-Export** (*Datei → Playlists als M3U exportieren*, ⇧⌘E): alle Playlists auf einmal oder einzeln, Tracks relativ zur Playlist-Datei oder absolut verlinkt, flach oder in Unterordnern wie in SAPE, `.m3u` oder `.m3u8`. Verweist auf die Musik an ihrem Ort, kopiert nichts.
- **Sicherungen** der Bibliothek (`sape_backup.py`): automatisch beim Start und alle 24 Stunden bei Änderungen (die letzten 7 bleiben), von Hand, vor jedem Update der Bibliothek und vor jedem Wiederherstellen. *Datei → Sicherungen …* zeigt sie und stellt mit einem Klick wieder her. Ordner: `Backups/` neben der Bibliothek, änderbar.
- Inkrementeller portabler Export (`SAPE_EXPORT/` mit Music/, Playlists/*.m3u8, Manifest). Beim Export werden `→ WAV`- und `→ MP3`-Tracks konvertiert (abschaltbar), mit hochwertigem Resampling, wo die Abtastrate abweicht, und Dither, wo Bits wegfallen. WAVs tragen keine Tags (Titel und Künstler stehen im Dateinamen und in der Playlist), MP3s tragen Titel, Künstler, Album und Genre aus SAPE. Für MP3 braucht es ein FFmpeg mit libmp3lame (das von Homebrew hat ihn).
- **Nativer MCX8000-Export**: Der Exportdialog hat den Modus „MCX8000 nativ (DENONDJ2)“. SAPE schreibt dann `DENONDJ2/` mit `egiWork/0.egi`–`3.egi`, `.DDJMEMO/*.mmp` bei MP3 und `*.mwv` bei WAV (Tempo, Beatgrid, Cue, Wellenform; wie bei Engine Prime liest der MCX8000 nur den Namen, der zum Audioformat passt), `.PLAYLIST/*.dpl` und den Audiodateien. Bei vorhandener `DENONDJ2`-Bibliothek werden standardmäßig neue Tracks und Playlists **ergänzt**; vorhandene Audiodateien, `.mmp` und Playlists bleiben erhalten, und nur neue Tracks werden auf den Stick kopiert. Bereits vorhandene Tracks werden anhand Titel/Künstler/Album/Dauer erkannt und nicht doppelt angelegt; gleichnamige Playlists werden vereinigt. Schon vorhandene Tracks behalten ihre Dateien: Bei WAVs aus SAPE 0.6.3 oder älter liegt die Analyse unter dem falschen Namen (`.mmp`), der MCX8000 zeichnet ihre Wellenform also erst beim Abspielen, bis die Bibliothek ersetzt wird. Alternativ lässt sich die Bibliothek ersetzen; die alte wandert dann in den Papierkorb des Laufwerks, statt minutenlang von USB gelöscht zu werden. Eine bestehende `Engine Library` bleibt unangetastet. Der native Export nutzt die SAPE-Analyse (BPM, Gridstart, Cue, 3-Band-Waveform) und die SAPE-Metadaten; beim Ergänzen werden vorhandene Metadaten wie Label, Tracknummer und Kommentar erhalten. Aktuell nicht erzeugt: Ngram-Suchindex und `4.egi`; beim Ergänzen wird die EGI-Metadatendatei neu geschrieben, ein vorhandener Suchindex/`4.egi` bleibt daher nicht erhalten. Bei neuen Tracks fehlen Label, Erscheinungsjahr und Tracknummer aus Audiotags; der Kommentar kommt aus SAPE-Notizen. Pro Stick gehen höchstens 2046 Tracks (bereits vorhandene mitgezählt); mehr lehnt SAPE mit einer klaren Meldung ab.
- **Stick / Dateien ansehen**: Ein Klick auf ein USB-Laufwerk in der Seitenleiste öffnet eine schreibgeschützte Ansicht mit zwei Reitern. *Playlists* zeigt die `DENONDJ2`-Bibliothek mit demselben Track- und Playlist-Baum wie auf dem Gerät, mit *Hinzugefügt* und *Pfad* auf dem Stick; alle Spalten sortierbar, die Suche findet auch Ordner und Datum, Doppelklick zeigt die Datei im Finder. *Dateien* listet die Dateien auf dem Laufwerk mit Name, Typ, Größe, Änderungsdatum und Pfad in zwei aufklappbaren Gruppen: *Tracks* (die Musikdateien, aufgeklappt) und *Weitere Dateien* (Datenbank, `.mmp`, `.dpl` und alles andere, zugeklappt); die Suche filtert beide. Doppelklick zeigt die gewählte Datei im Finder. Über „Auf Rechner kopieren …“ lassen sich die Auswahl, alle Tracks oder alle Dateien auf den Rechner kopieren (Zielordner, optionale Ordnerstruktur, optionales Überschreiben, Fortschritt und Abbruch). Die Dateiliste funktioniert auch, wenn keine `DENONDJ2`-Bibliothek vorhanden ist, und zeigt damit auch Dateien, die nicht in den Playlists oder im `.egi`-Katalog stehen. Alternativ *Datei → Stick / Dateien ansehen …*. Die technische Seite des nativen Exports beschreibt [analytic.md](analytic.md).
- Löscht am Ziel nie fremde Dateien. Beim nativen Export werden vorhandene Tracks standardmäßig ergänzt; nur bei ausdrücklich gewähltem Ersetzen wandert die alte `DENONDJ2`-Bibliothek in den Papierkorb. Ausnahme: Die `._`-Begleitdateien, die macOS auf FAT32-Sticks neben jede geschriebene Datei legt, entfernt SAPE in `DENONDJ2` bzw. `SAPE_EXPORT` wieder; der MCX8000 sähe sie sonst als kaputte Playlists und Tracks. Nach dem Export den Stick auswerfen, direkt in SAPE: ⏏ neben dem Laufwerk in der Seitenleiste, „Auswerfen“ in der Stick-Ansicht oder im Rechtsklick-Menü, oder „Stick auswerfen“ in der Export-Meldung. Solange ein Export läuft, wirft SAPE nichts aus; benutzt ein anderes Programm den Stick noch, nennt SAPE es.

### Tastatur

| Taste | Funktion |
| --- | --- |
| Leertaste | Abspielen / Pause |
| Enter / Doppelklick auf Titel oder Künstler | Track laden und abspielen |
| Doppelklick auf Genre oder Tags | Feld bearbeiten (Enter speichert, Esc bricht ab) |
| Klick auf Energy-Kreis | Energy setzen |
| ⇧← / ⇧→ | 8 Beats zurück / vor |
| → | Auswahl einsortieren: Playlist wählen (tippen filtert), Enter oder → legt hinein |
| ⌘1 … ⌘9 | Sofort in die Playlist mit dieser Schnelltaste |
| ← | Zur Seitenleiste (↑/↓ wechselt die Ansicht, Enter zurück) |
| E, dann 0–5 | Energy für die Auswahl |
| 1–8 | Hot Cues |
| ⌘Z | Einsortieren / Entfernen rückgängig |
| ⌥↑ / ⌥↓ | In der Playlist nach oben / unten |
| Entf | Aus der Playlist entfernen |
| ⌘I | Track bearbeiten (Änderungen nur in der Bibliothek, nie in der Datei) |
| ⌘F | Suchen |
| ⌘O / ⇧⌘O | Ordner / Dateien importieren |
| ⇧⌘A | Auswahl analysieren |
| ⌘N / ⇧⌘N | Neue Playlist / Smart-Playlist |
| ⌘E | Export / USB synchronisieren |
| ⇧⌘E | Playlists als M3U exportieren |

Alle Tasten in der App: *Hilfe → Tastatur*.

| Ziel | Status |
| --- | --- |
| Generisch: Audio + M3U8 | Umgesetzt |
| Denon MCX8000 (native Bibliothek inkl. Analysedaten) | Kern umgesetzt: Reader, Writer für `.dpl`/`.mmp`/`0.egi`–`3.egi`, nativer Export und Stick-Ansicht; Ngram-Suchindex/`4.egi` und Geräteprüfung offen |

## Was als Nächstes kommt

- **Loop-Engine (1.1).** SAPE spielt Loops über 4–32 Beats und speichert einen Loop pro Track, schreibt Loops aber noch nicht auf den Stick: Wie der MCX8000 gespeicherte Loops ablegt, ist noch unbekannt.
- **Große Sticks am Gerät.** Seit 0.9.1 schafft der native Export bis zu 2046 Tracks. Bibliotheken mit mehr als 682 Tracks sind auf einem echten MCX8000 noch nicht getestet.
- **Suchindex.** Der Ngram-Suchindex und `4.egi` werden noch nicht erzeugt.
- **Tags neuer Tracks.** Label, Jahr und Tracknummer aus den Audio-Tags kommen noch nicht auf den Stick.

Fehler und Ideen: [Issues](https://github.com/manueo/sape/issues).

## Architektur

- `app.py`: Startpunkt (Argumente, Bibliothek, eine Instanz pro Bibliothek)
- `sape_gui.py`: Hauptfenster, Dialoge, Player, Hintergrundjobs (Qt / PySide6)
- `sape_deck.py`: Player-Engine (FFmpeg zu PCM, eigener Audio-Thread, sampelgenaue Loops)
- `sape_widgets.py`: Track-Tabelle, Seitenleiste, Waveform-Ansichten
- `sape_theme.py`: Farben und Stylesheet
- `sape_core.py`: Datenbank, Import, Playlists, Sortierlogiken, Kompatibilität, portabler Export, M3U
- `sape_backup.py`: Sicherungen der Bibliothek (SQLite-Backup-API), Aufräumen, Wiederherstellen
- `sape_analysis.py`: Analyse-Engine (numpy + FFmpeg)
- `mcx8000.py`: Legacy-Format (`.dpl`, `.mmp`, `.egi`): Reader und Writer für `.dpl`/`.mmp`
- `sape_mcx_export.py`, `mcx_templates.py`: nativer DENONDJ2-Writer, Katalog-/Seitenvorlagen und Abbildung der SAPE-Analyse auf `.mmp`
- `sape_filecopy.py`: Kopieren von Stick-Dateien auf den Rechner mit Fortschritt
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

## Nativer MCX8000-Export: Referenz und Validierung

Der native Export ist in SAPE eingebaut und benötigt keinen Referenzstick auf dem Zielrechner. Die statischen Formatseiten (Katalog, Deskriptoren, Schemata) sind aus Engine-Prime-1.6.1-Referenzen übernommen; die dynamischen Seiten, Blobs, Overflow-Slots, Textbäume und Performance-Dateien erzeugt SAPE selbst. Ein Referenzstick bleibt für Tests und Weiterentwicklung nützlich:

1. Einen möglichst leeren FAT32-USB-Stick anschließen (vorhandene Daten vorher sichern).
2. Engine Prime 1.6.1 starten, MCX8000 Compatibility aktivieren.
3. Zwei oder drei Tracks mit bekannten Tags/BPM und zwei Playlists anlegen; mindestens ein Track in beiden Playlists. Tracks analysieren, ein paar Hot Cues setzen.
4. Playlists auf den Stick übertragen, zusätzlich **Export to MCX8000** ausführen. Wenn möglich am Gerät testen.
5. Engine Prime schließen, dann im SAPE-Ordner:

```bash
python3 inspect_denon.py "/Volumes/DEIN_STICK" --out ~/Desktop/MCX8000-reference.zip
```

Der Inspector liest nur. Er sammelt Dateiliste, SQLite-Schemata und Nicht-Audiodateien (max. 25 MB pro Datei, 100 MB insgesamt); Audio wird ausgelassen. Das ZIP kann Tracknamen und Pfade enthalten – vor dem Weitergeben prüfen, am besten mit unkritischen Testfiles.

Die Auswertung eines Referenzsticks steht in [analytic.md](analytic.md). Den Stand des Legacy-Readers kann man direkt gegen einen Stick prüfen:

```bash
.venv/bin/python mcx8000.py "/Volumes/DEIN_STICK"
```

Ein zweiter Referenzstand mit einer 609-Track-Playlist ist in [analytic.md](analytic.md) ausgewertet: Der Reader rekonstruiert daraus 616 Tracks über mehrseitige Textbäume, Blob-Seitenketten und Overflow-Slots; der Writer erzeugt die entsprechenden Kernstrukturen für beliebige SAPE-Playlists. Offen sind vor allem die Bedeutung von `4.egi`, die Such-/Ngram-Indizes, die restlichen Header-/Systemfelder und die Prüfung auf einem echten MCX8000.

## Lizenz

[MIT](LICENSE).

SAPE steht in keiner Verbindung zu Denon DJ oder inMusic. Denon DJ, Engine Prime und MCX8000 sind Marken ihrer Inhaber und werden nur genannt, um die Kompatibilität zu beschreiben. Die Formatseiten in `mcx_templates.py` (Tabellenschemas, Katalog, der Standard-Genrebaum) stammen aus einem Export von Engine Prime 1.6.1. SAPE braucht sie, um eine Bibliothek zu schreiben, die der MCX8000 liest; sie enthalten keinen Programmcode.

SAPE ist ein persönliches Projekt. Issues und Pull Requests sind willkommen, Support ist aber nicht versprochen.
