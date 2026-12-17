# Änderungen in SAPE

Die neueste Version steht oben. In der App: Klick auf die Versionsnummer oben links oder *Hilfe → Änderungen*.

## 0.8.0 · 16.12.2026

**Eigener Player**
- SAPE spielt Tracks mit einer eigenen Wiedergabe statt mit dem Qt-Mediaplayer. Der Track wird beim Laden einmal dekodiert. Dadurch laufen Loops lückenlos und sampelgenau, CUE reagiert in rund 50 ms, und die angezeigte Position ist die, die gerade zu hören ist.

**CUE wie am MCX8000**
- Beim Spielen: CUE springt zurück zum Cue und hält an.
- Steht der Track am Cue: CUE gedrückt halten spielt, loslassen springt zurück. Kommt die Leertaste dazu, spielt er weiter.
- Steht der Track pausiert an einer anderen Stelle: CUE setzt den Cue dorthin, mit **Q** auf den Beat. So setzt du den Startpunkt selbst.
- Rechtsklick auf CUE: zum Cue springen, Cue hier setzen oder zurück zum automatischen Cue (erster Ton). Das geht auch im Menü *Wiedergabe*.
- Der eigene Cue kommt beim MCX8000-Export auf den Stick. Für Tracks, die schon auf dem Stick liegen, mit *Ersetzen* exportieren.

**Tiefer Zoom**
- Die feine Wellenform zoomt mit dem Mausrad bis auf eine Viertelsekunde (bisher 2 Sekunden). Unter 2 Sekunden erscheint die echte Wellenform aus dem Audio über den Bändern, so lässt sich ein Cue genau auf den Anschlag setzen. Oben rechts steht der sichtbare Zeitraum.
- Rechtsklick in die feine Wellenform: Cue, Hot Cue oder Loop genau an dieser Stelle setzen oder dorthin springen.

**Loops**
- Rechts neben den Hot Cues: **LOOP 4, 8, 16, 32** Beats. Ein Klick setzt den Loop an der aktuellen Position, mit Q ab dem Beat, und er läuft sofort. Eine andere Größe ändert die Länge bei gleichem Anfang. Die leuchtende Größe beendet den Loop.
- Der Loop ist in beiden Wellenformen grün markiert: kräftig, solange er läuft, blass, wenn er nur gespeichert ist. Pro Track bleibt der letzte Loop gespeichert.
- Taste **L**: zurück in den Loop oder hinaus. Rechtsklick auf eine Loop-Taste: Loop löschen.
- Auf den Stick kommen Loops noch nicht. Wie der MCX8000 gespeicherte Loops liest, ist noch unbekannt.

## 0.7.0 · 16.12.2026

**Wellenform**
- Die feine Wellenform im Player ist glatt statt klotzig und zeitgenau: 172 Werte pro Sekunde statt 86, direkt aus dem Signal statt aus einem 46-ms-Analysefenster. Ein Anschlag beginnt genau dort, wo er im Audio beginnt. Bisher erschien er bis zu 23 ms zu früh.
- Gezeichnet wird geglättet: Beim Hineinzoomen wird zwischen den Werten interpoliert, die Kanten sind weich.
- Vorhandene Analysen bekommen die neue Wellenform einmal im Hintergrund, Tempo, Grid und Tonart bleiben.

**Hot Cues**
- 8 Hot Cues pro Track wie auf den Pads des MCX8000, im Player neben CUE und Play. Ein leeres Pad setzt den Hot Cue an der aktuellen Position, ein gesetztes springt dorthin. Shift+Klick oder Rechtsklick löscht. Tasten 1–8 gehen auch.
- **Q** (Quantisieren, standardmäßig an) setzt neue Hot Cues auf den nächsten Beat.
- Hot Cues erscheinen farbig in beiden Wellenformen.
- Der MCX8000-Export schreibt sie auf den Stick. Für Tracks, die schon auf dem Stick liegen, mit *Ersetzen* exportieren.

**Bibliothek als Baum**
- Playlists lassen sich beliebig verschachteln, z. B. *Techno › Raw, Bounce* oder *Hip Hop › Deutsch, Englisch*. Eine übergeordnete Playlist zeigt alle Tracks ihrer Unterplaylists.
- Einsortieren per Ziehen: eine Playlist auf eine andere ziehen, oder auf die Überschrift *PLAYLISTS* für die oberste Ebene. Alternativ Rechtsklick → *Verschieben nach*. Auf- und zugeklappte Ordner bleiben so.
- *Playlist → Playlists aus Ordnern anlegen …*: Der gewählte Ordner auf der Festplatte wird eine Playlist, seine Unterordner werden Unterplaylists, mit Vorschau und wählbarer Tiefe. Mehrfach ausführen legt nichts doppelt an.
- Neue Ansicht *Nicht einsortiert*: Tracks, die noch in keiner Playlist liegen.
- Neue Spalte *Playlists*: In welchen Playlists ein Track liegt. Die Suche findet auch Playlistnamen. Weil eine Spalte dazukam, stellt sich die Spaltenanordnung einmal auf den Standard zurück.
- Auf dem MCX8000 gibt es nur flache Playlists: Eine Unterplaylist heißt dort „Techno - Raw“, und eine übergeordnete Playlist enthält alle Tracks ihrer Unterplaylists.

## 0.6.6 · 16.12.2026

**Bibliothek**
- Neue Spalten *Hinzugefügt* (Datum und Uhrzeit des Imports) und *Ort* (Ordner und Dateiname). Doppelklick auf den Ort zeigt die Datei im Finder.
- Alle Spalten sind sortierbar. Die Suche findet auch Ordnernamen und Datumsangaben, z. B. `16.12.2026`.
- Stick-Ansicht, Reiter *Playlists*: Spalten *Hinzugefügt* und *Pfad* auf dem Stick. Alle Spalten sind sortierbar, die Suche findet Ordner und Datum, und ein Doppelklick zeigt die Datei im Finder.
- Die genaue Version steht oben in der Kopfzeile. Ein Klick darauf zeigt diese Liste. Nach einem Update erscheint sie einmal von selbst.

**Analyse**
- Der Cue liegt am ersten Ton, auch bei leisen Intros. Auf einen Grid-Beat geht er nur, wenn einer direkt daran liegt (bis 40 ms davor oder 15 ms danach). Bisher sprang der Cue auf den nächsten Beat, also bis zu einen Beat zu spät, und leise Intros wurden übersehen (Beispiel: Cue bei 2,6 s statt 0,1 s).
- Beatgrid mit Gegenprobe am Kick-Anschlag. Bei Techno mit Rumble lag das Grid bisher manchmal eine Sechzehntel vor der Kick.
- Analysen aus 0.6.5 oder älter frischt SAPE einmal im Hintergrund auf, und zusätzlich vor jedem MCX-Export. Neu berechnet werden Beatgrid-Phase und Cue. Tempo, Tonart, Lautheit, Waveform und von Hand gesetzte Werte bleiben unverändert.

**MCX8000-Export**
- Beatgrid wie bei Engine Prime: Beginnt der erste Takt kurz vor 0:00, bleibt das Grid jetzt an seinem Platz. Bisher lag es dann um diese Millisekunden zu spät. Außerdem reicht das Grid jetzt bis an den Trackanfang.
- Das Datum *Hinzugefügt* stimmt auf dem Stick. Bisher waren Tag und Monat vertauscht.
- Fehlt FFmpeg der MP3-Encoder, bricht der Export nur noch ab, wenn wirklich eine MP3 erzeugt werden muss.
- Damit Tracks, die schon auf dem Stick liegen, die neuen Grids und Cues bekommen: einmal mit *Ersetzen* neu exportieren.

## 0.6.5 · 16.12.2026

- Die WAV-Wellenform ist am MCX8000 sofort da. Die Analyse einer WAV heißt jetzt `<Name>.mwv`, die einer MP3 `<Name>.mmp`, genau wie bei Engine Prime. Am Gerät bestätigt.
- Der Export ist wieder verlustfrei. Verlustfreie Quellen (FLAC, ALAC, AIFF, WAV mit 48 kHz …) werden WAV 16 bit / 44.1 kHz. Verlustbehaftete Quellen (OGG, Opus, MP3 mit 48 kHz …) werden MP3 320 kbps. Die MCX-Spalte zeigt dafür „→ WAV“ oder „→ MP3“.
- Bei WAVs, die SAPE 0.6.3 oder älter auf den Stick gebracht hat, liegt die Analyse unter dem falschen Namen. Das bleibt so, bis die Bibliothek ersetzt wird.

## 0.6.4 · 16.12.2026

- Den Stick direkt in SAPE auswerfen: ⏏ in der Seitenleiste, *Auswerfen* in der Stick-Ansicht und im Rechtsklick-Menü, oder der Knopf in der Export-Meldung. Während eines Exports wirft SAPE nichts aus. Blockiert ein anderes Programm den Stick, nennt SAPE es.
- Export für den MCX8000 als MP3 320 kbps mit LAME-Header. Das war ein Zwischenstand; seit 0.6.5 werden verlustfreie Quellen wieder WAV.

## 0.6.3 · 15.12.2026

- Playlists auf dem Stick sind wieder sichtbar. macOS legt auf FAT32-Sticks zu jeder Datei eine `._`-Datei an, die der MCX8000 als kaputte Playlist sah. SAPE räumt sie beim Export weg und ignoriert sie beim Lesen.
- Stick-Ansicht, Reiter *Dateien*: zwei Gruppen, *Tracks* (aufgeklappt) und *Weitere Dateien* (zugeklappt).

## 0.6.0 – 0.6.2 · 15.12.2026

- Nativer MCX8000-Export (`DENONDJ2`): Tracks, Playlists, Beatgrid, Cue und Wellenform, die der MCX8000 ohne Engine Prime liest. Eine vorhandene Bibliothek wird ergänzt oder ersetzt.
- Stick- und Dateiansicht: Playlists und Dateien eines USB-Sticks ansehen und Dateien auf den Computer kopieren.
- Die Zwischenstände 0.6.0 bis 0.6.2 sind nicht einzeln festgehalten.

## 0.5.2 · 15.12.2026

- Export immer als einfache WAV, die der MCX8000 sicher liest.

## 0.5.1 · 15.12.2026

- Export für den MCX8000 verlustfrei als WAV 44.1 kHz.

## 0.5 · 15.12.2026

- Tabelle mit Qualität (z. B. `FLAC 24/96`) und Dateigröße.
- Energy per Klick setzen. Genre und Tags direkt in der Tabelle bearbeiten.

## 0.4 · 14.12.2026

- Echte Mac-App mit Qt-Oberfläche statt Browser.
- Starter *SAPE.app* mit Icon.

## 0.3 · 14.12.2026

- Track-Analyse wie in Engine Prime: Tempo, Beatgrid, Tonart, Lautheit, Waveform und Cue.
- Build als eigenständige App, Dokumentation, Abhängigkeiten.

## 0.2 · 14.12.2026

- Ausgangsstand.
