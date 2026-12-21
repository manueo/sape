# MCX8000-Export: Reverse-Engineering-Notizen

Stand: 2026-12-15  
Referenzsoftware: Engine Prime 1.6.1 (letzte Version mit MCX8000-Export)  
Referenzmedium: `/Volumes/MCX8000TEST`, FAT/MS-DOS, zunächst eine Playlist mit sechs MP3-Dateien; später eine zweite Playlist mit über 600 Dateien (siehe „Großer Export“)

Dieses Dokument enthält nur Beobachtungen, die an kontrollierten Exporten geprüft wurden. Unsichere Zuordnungen sind ausdrücklich als Hypothese oder unbekannt markiert.

> **Seitenzahlen:** Alle Seitenangaben in diesem Dokument sind 0-basierte Seitenindizes, so wie sie in den Katalogfeldern von `0.egi` und in den `overflow_ref`-Feldern der Tabellenrecords stehen. Die Dateiseite (1-basiert, z. B. für einen Hex-Editor) ist Index + 1; Index 0 ist die Header-Seite. Der Reader in `mcx8000.py` rechnet an der Schnittstelle entsprechend um.

## Ziel und aktueller Status

Der MCX8000 liest nicht nur die moderne Engine-Prime-SQLite-Bibliothek. Engine Prime 1.6.1 erzeugt zusätzlich die Legacy-Struktur `DENONDJ2`:

```text
DENONDJ2/
  .PLAYLIST/*.dpl
  DDJ_MUSIC/**/<audio>
  DDJ_MUSIC/**/.DDJMEMO/*.mmp
  egiWork/0.egi
  egiWork/1.egi
  egiWork/2.egi
  egiWork/3.egi
  egiWork/4.egi          # erscheint neu im großen Export (Header-Typ 3)

Engine Library/
  m.db
  p.db
  sm.db
  sp.db
  stm.db
  stp.db
```

Bereits ausreichend verstanden:

- `.dpl`: Playlist-Reihenfolge und Prüfsumme vollständig verstanden.
- `.mmp`: Container, Cues, Hot Cues, BPM, Beatgrid, Dauer und Farbwellenform weitgehend verstanden.
- moderne Engine-Prime-SQLite-Daten: relevante Tabellen und Performance-BLOBs verstanden.
- `.egi`: Seitenformat, Katalog, Master-/Gruppentabellen, Stringpools, mehrseitige Textbäume, Seitenketten und Overflow-Slots sind weitgehend verstanden; der Reader rekonstruiert den 7-Track-, den 616-Track- und den 1415-Track-Export.
- nativer Writer: `0.egi`–`3.egi`, `.dpl`, `.mmp` und die SAPE-Analyseabbildung sind implementiert und werden gegen den Reader/die 616-Track-Referenz geprüft.

Noch offen:

- Semantik von `4.egi` und der Such-/Ngram-Indizes (`1.egi` Index 64ff., Info-Leafseiten in `2.egi`);
- Erzeugung des Ngram-Suchindex und von `4.egi`;
- exakte Erzeugungslogik des einfarbigen `WAVE`-Blocks im `.mmp` (derzeit Mittelwert der drei SAPE-Bänder);
- Verhalten bei mehr als 2046 Pointer-Einträgen je Mastertabelle und für Crates/Smart-Playlists/Dubletten;
- Verifikation des nativen Exports auf einem echten MCX8000;
- warum fünf Tracks der zweiten Playlist nur in `Engine Library/Music` liegen und nicht im Legacy-Export.

## Gesicherte Referenzzustände

Alle ZIPs wurden mit `inspect_denon.py` erzeugt. Audiodateien sind ausgeschlossen; Tracknamen und Pfade können als Metadaten enthalten sein.

| Zustand | Datei | SHA-256 |
|---|---|---|
| ursprüngliche 6 Tracks, kein Hot Cue | `/private/tmp/MCX8000TEST-baseline.zip` | `9b4756e09e0a027c897566e788a5e3cec6c9e57523f21fb2395996e0e8c74c50` |
| nur Main Cue auf USB verschoben | `/private/tmp/MCX8000TEST-hotcue.zip` | `6eac5c32c9ffdcc59b1e613740c83fee1cee2360f4caf6f2fdc9dbc8b8aedf40` |
| echter Hot Cue nur auf USB gesetzt | `/private/tmp/MCX8000TEST-hotcue-real.zip` | `af070c90357cf273f6382299997bce9566eb11ecc61422dec6c2263830e250b0` |
| frischer 6-Track-Export mit Hot Cue aus lokaler Library | `/private/tmp/MCX8000TEST-clean-hotcue.zip` | `d8b4072be43f1819ea8c13388e75bbda731ad2844293bfc6c60d083557343f79` |
| frischer 7-Track-Export mit Avalon am Playlistende | `/private/tmp/MCX8000TEST-7tracks.zip` | `cbdf582dfe614352be452e60bd6dc532fa128d487c81d09e4e703e6fdf1f4756` |
| zweite Playlist `team4_alternativbar` (609 Legacy-Tracks) + `test`, 616 Tracks im Legacy-Export, `4.egi` vorhanden | `/private/tmp/MCX8000TEST-609trax.zip` | `d8d6b15ad1a8134fef1d27a918d3198a7a309f0039d0d8298c4f1ec1430e34ae` |

Im großen Export enthält `Engine Library/m.db` 621 Tracks, `DENONDJ2` und die `.egi`-Dateien aber nur 616: Fünf Tracks der zweiten Playlist liegen ausschließlich unter `Engine Library/Music/...` und wurden nicht nach `DENONDJ2` übernommen (Details im Abschnitt „Großer Export“).

## Kontrollierte Trackmenge

Ursprüngliche Playlist-Reihenfolge:

1. Proktah – Daydreams VIP
2. Future Signal – Wrong Turn
3. Proktah – Cubicles
4. Eleventh Sun feat. Mikey Knowgood – So High
5. NickBee – Terra Formation – Original Mix
6. Engage – Helium

Beim 7-Track-Test wurde am Ende ergänzt:

7. Blame, The Pedge – Avalon

Die lokale Engine-Prime-Quellbibliothek verwendet für diese Tracks die IDs:

| Track | lokale ID |
|---|---:|
| Avalon | 6 |
| So High | 103 |
| Helium | 104 |
| Wrong Turn | 108 |
| Terra Formation | 135 |
| Cubicles | 143 |
| Daydreams VIP | 144 |

## Moderne Engine-Prime-Bibliothek

### Schema und Datenbanken

Der Referenzexport benutzt SQLite-Schema `1.18.0`.

- `m.db`: Trackmetadaten, Listen/Playlists und Album-Art.
- `p.db`: Analyse- und Performance-Daten.
- `sm.db`, `sp.db`, `stm.db`, `stp.db`: weitere bzw. temporäre/synchronisierte Bibliotheksdaten; im kleinen Referenzexport weitgehend leer.

Relevante Tabellen in `m.db`:

- `Track`
- `MetaData`
- `MetaDataInteger`
- `AlbumArt`
- `CopiedTrack`
- `List`
- `ListTrackList`
- `ChangeLog`

Relevante Tabelle in `p.db`:

- `PerformanceData`

Der ursprüngliche 6-Track-Export enthielt:

- `Track`: 6
- `CopiedTrack`: 6
- `AlbumArt`: 6
- `List`: 1
- `ListTrackList`: 6
- `PerformanceData`: 6

Die Playlist `test` hatte `List.id = 1`, `type = 1` und sechs bzw. später sieben `ListTrackList`-Einträge.

### Kopierte Track-IDs

Die USB-Datenbank vergibt moderne IDs nach Playlist-/Kopierreihenfolge (`1..N`). `CopiedTrack` verweist zurück auf die lokale Datenbank-UUID und die lokalen IDs.

Für die ursprünglichen sechs Tracks:

| moderne USB-ID | lokale Quell-ID |
|---:|---:|
| 1 | 144 |
| 2 | 108 |
| 3 | 143 |
| 4 | 103 |
| 5 | 135 |
| 6 | 104 |

Diese modernen IDs sind nicht die Legacy-IDs aus `DENONDJ2`.

## `.dpl`: Legacy-Playlist

### Binärlayout

```text
uint32_le track_count
uint32_le legacy_track_id[track_count]
uint32_le crc32_mpeg2
```

CRC-Parameter:

```text
Name:       CRC-32/MPEG-2
Polynom:    0x04C11DB7
Init:       0xFFFFFFFF
RefIn:      false
RefOut:     false
XorOut:     0x00000000
```

Die CRC wird über `track_count` und alle Track-IDs berechnet, also über alle Bytes vor dem CRC-Feld.

### 6-Track-Referenz

Legacy-ID-Vergabe nach alphabetisch sortiertem physischem Exportpfad:

| Legacy-ID | Track |
|---:|---|
| 1 | Eleventh Sun – So High |
| 2 | Engage – Helium |
| 3 | Future Signal – Wrong Turn |
| 4 | NickBee – Terra Formation |
| 5 | Proktah – Daydreams VIP |
| 6 | Proktah – Cubicles |

Playlist-Reihenfolge in `test.dpl`:

```text
5, 3, 6, 1, 4, 2
```

CRC:

```text
0x0BFAB34F
```

### 7-Track-Referenz

Durch den neuen Pfad unter `B/Blame, The Pedge/...` werden alle späteren Legacy-IDs neu nummeriert:

| Legacy-ID | Track |
|---:|---|
| 1 | Blame, The Pedge – Avalon |
| 2 | Eleventh Sun – So High |
| 3 | Engage – Helium |
| 4 | Future Signal – Wrong Turn |
| 5 | NickBee – Terra Formation |
| 6 | Proktah – Daydreams VIP |
| 7 | Proktah – Cubicles |

Playlist-Reihenfolge:

```text
6, 4, 7, 2, 5, 3, 1
```

Exakte Datei:

```text
07000000
06000000
04000000
07000000
02000000
05000000
03000000
01000000
c6be4594
```

Der Little-Endian gespeicherte CRC ist `0x9445BEC6`.

## `.mmp`: Legacy-Performance-Daten

### Container

Dateianfang:

```text
4 bytes  ASCII "MEMO"
4 bytes  uint32_le root_length
```

Beobachtung:

```text
root_length = file_size - 16
```

Danach folgen getaggte Records.

### Record-Reihenfolge im aktuellen Prime-1.6.1-Export

```text
CUEP
H1PT
H2PT
H3PT
H4PT
H5PT
H6PT
H7PT
H8PT
CUEB
WAVE
BEAT
BGPF
WVCL
SSID
```

Es existieren ältere bzw. erweiterte `.mmp`-Varianten mit zusätzlichen Records. Der Writer darf deshalb nicht annehmen, dass jede historische Datei exakt diese kompakte Reihenfolge besitzt.

### `CUEP` und `H1PT..H8PT`

- Payload jeweils `int32_le`.
- `-1` (`0xFFFFFFFF`) bedeutet nicht gesetzt.
- Zeiteinheit: 900 Ticks pro Sekunde.

Hot-Cue-Konvertierung aus Engine Prime:

```text
legacy_tick = floor(frame_position * 900 / sample_rate)
```

Bestätigter Test:

```text
frame_position = 2003787.990764993
sample_rate    = 44100
ticks_exact    = 40893.632464591697
H1PT           = 40893 = 0x00009FBD
```

Der frische Hot-Cue-Export änderte gegenüber der Nullreferenz exakt nur vier Bytes im Hot-Cue-Bereich:

```text
H1PT: FFFFFFFF -> BD9F0000
```

Label und Farbe des modernen Hot Cues werden im `.mmp` nicht gespeichert.

Der Main Cue von Daydreams VIP:

```text
CUEP = 940 Ticks = ca. 1.04444 s
```

Die moderne Position war `46053.88671875` Frames bzw. `939.8752` Ticks. `CUEP` entsprach zugleich exakt einem Beatgrid-Punkt. Die allgemeine Rundungs-/Snap-Regel für Main Cues ist deshalb noch nicht ausschließlich aus der Frameposition abzuleiten.

Automatischer Cue: Engine Prime setzt ihn in der lokalen Bibliothek meist auf 0, vereinzelt auf den ersten Downbeat. SAPE setzt ihn seit 0.6.6 auf den ersten Ton (`sape_analysis._first_sound`: 5-ms-Blöcke über −45 dB relativ zum lauten Teil, mindestens 4 von 6 Blöcken in Folge, damit ein einzelner Knackser nicht zählt) und rastet nur dann auf einen Grid-Beat ein, wenn einer höchstens 40 ms davor oder 15 ms danach liegt (`auto_cue`). Bis 0.6.5 sprang der Cue auf den nächsten Beat nach dem ersten Ton (bis zu einem Beat zu spät), und die Schwelle (2 % des lauten Teils, also −34 dB) übersah leise Intros (Maschin: 2,63 s statt 0,085 s).

### `CUEB`

```text
uint32_le round(BPM * 10) gemäß Prime-Ausgabe
```

Beispiele:

- 85 BPM → 850
- 86 BPM → 860
- 86.5 BPM → 865
- Avalon 87.5017 BPM → 875

### `BEAT`

Payload:

```text
float32_le bpm
uint32_le beat_count
uint32_le beat_positions_900hz[beat_count]
uint32_le bpm_times_10[beat_count]
```

Die zweite Liste enthält im Referenzmaterial pro Beat denselben BPM×10-Wert.

Avalon:

```text
BPM:             87.50169372558594
beat_count:      491
payload_length:  3936 = 8 + 491 * 8
erste Ticks:     617, 1234, 1851, 2468, 3085
letzter Tick:    303011
per-beat BPM×10: 875
```

### `BGPF`

Sonderfall: Das Längenfeld ist `24`, semantisch wurden fünf `uint32_le`-Werte mit insgesamt 20 Nutzbytes gefunden.

```text
uint32_le constant_2
int32_le  grid_start_ms
uint32_le total_grid_beat_count
uint32_le duration_ms
uint32_le constant_0
```

Beobachtete Formel (für alle sieben Referenz-MMPs bestätigt):

```text
total_grid_beat_count = ceil((duration_ms - grid_start_ms) / (60000 / BPM))
```

Avalon bestätigt das Format mit:

```text
BGPF = (2, -2057, 495, 337364, 0)
```

Zusätzlich liegt `grid_start_ms` auf derselben Beat-Gitterphase wie die `BEAT`-Ticks: Der erste `BEAT`-Tick entspricht Beat `k` des Gitters (`k = 3` oder `4` in den Referenzdateien), also `first_beat_ms = grid_start_ms + k * 60000 / BPM`. Die `BEAT`-Liste beginnt damit nicht am Gitterursprung, sondern am ersten Beat, den Engine für die Wiedergabe führt. Die `BGPF`-Anzahl umfasst das volle Gitter ab `grid_start_ms`. Die einzelnen `BEAT`-Ticks sind auf 1/900 s gerundet; eine einfache Rundung aus `grid_start_ms` und BPM reproduziert sie bis auf gelegentlich ±1 Tick.

Layout-Regel (an allen sieben Referenz-MMPs geprüft):

```text
first_downbeat = erster Downbeat (Taktanfang) bei t >= 0
BEAT           = alle Beats ab dem ersten Beat bei t >= 0 bis zum Trackende
grid_start_ms  = first_downbeat - 4 Beats            (ein Takt davor, darf negativ sein)
beat_count     = len(BEAT) + k                         (k = Beats zwischen grid_start und erstem Tick, 1..4)
```

Das Gitter wird also nur nach vorn bis 0 s verlängert, nie verschoben. SAPE bis 0.6.5 hat einen negativen Gridstart der Analyse auf 0 s geklemmt und damit alle Beats verschoben (z. B. Bilderbuch – Maschin: Analyse −24,8 ms → Grid 24,8 ms zu spät; gemessen +29 ms), und Beats vor dem ersten Downbeat fehlten in `BEAT`. Seit 0.6.6 schreibt `sape_mcx_export.grid_layout` genau das Layout oben.

### `WVCL`

- Länge: 3072 Bytes.
- Exakt aus `p.db.PerformanceData.overviewWaveFormData` ableitbar.

Das moderne BLOB ist:

```text
uint32_be uncompressed_length
zlib_stream
```

Nach dem Entpacken:

```text
uint64_be 1024
uint64_be 1024
float64_be samples_per_bin
1025 * 3 interleaved waveform bytes
```

Legacy-Transformation:

1. Nur die ersten 1024 Tripel verwenden.
2. Kanal 0 aller Punkte hintereinander schreiben.
3. Danach Kanal 1 aller Punkte.
4. Danach Kanal 2 aller Punkte.
5. Das 1025. Tripel verwerfen.

Diese Transformation wurde für alle sechs ursprünglichen Tracks bytegenau bestätigt.

Der siebte Track Avalon bestätigt die Regel ebenfalls:

```text
modernes Overview-Raw: 3099 Bytes
WVCL:                  3072 Bytes
bytegenau gleich:      ja
SHA-256:               4aaa8e485820b724737cf3b4a5ac576ce4fac217ccb55d9f7e427f8f8bb56457
```

### `WAVE`

- Länge: 1024 Bytes.
- Mono-/Envelope-Wellenform.
- Keine einfache bytegenaue Max-/Summen-Transformation aus den drei `WVCL`-Kanälen gefunden.
- Kann notfalls unabhängig aus dem Audiosignal erzeugt werden; exakte Prime-Parität ist noch offen.

### `SSID`

- Länge: 16 Bytes.
- Im Referenzmaterial vollständig null.

## Moderne `quickCues`-Struktur

`p.db.PerformanceData.quickCues` ist wie andere Performance-BLOBs aufgebaut:

```text
uint32_be uncompressed_length
zlib_stream
```

Entpacktes Layout:

```text
uint64_be hot_cue_slot_count   # 8

repeat 8 times:
  uint8     label_length
  byte      label[label_length]
  float64_be frame_position    # -1.0, wenn leer
  byte      color[4]           # beobachtet als Alpha/R/G/B

float64_be main_cue_position
uint8      main_cue_overridden
float64_be default_auto_cue_position
```

Bestätigter Hot Cue 1:

```text
label          = "Cue 1"
frame_position = 2003787.990764993
color          = FF F4 D3 45
```

Wichtig für Tests:

- Änderungen direkt auf dem USB-Ziel aktualisieren `p.db`.
- Der inkrementelle MCX8000-Export regenerierte ein bereits vorhandenes `.mmp` nicht.
- Erst nachdem der Hot Cue in der lokalen Quellbibliothek gesetzt und der Stick frisch exportiert wurde, erschien `H1PT` im `.mmp`.

## `.egi`: Container und Seitenmodell

### Dateien und Header

```text
0.egi: Header 35 35 00 00 02 00 01 00 ...
1.egi: Header 35 35 01 00 02 00 01 00 ...
2.egi: Header 35 35 02 00 02 00 01 00 ...
3.egi: Header 35 35 05 00 02 00 01 00 ...
```

Die dritte/vierte Header-Komponente kennzeichnet intern die Typen `0`, `1`, `2`, `3` und `5`: `3.egi` entspricht Typ `5`, `4.egi` Typ `3`.

### Seitengröße

Bestätigte Seitengröße:

```text
0x4000 = 16384 Bytes
```

Bei einem inkrementellen Export wuchs `1.egi` um exakt drei Seiten und der Wert in `0.egi` an Offset `0x7C` von 69 auf 72. Beim nächsten Export wuchs er um eine weitere Seite auf 73. Das Feld ist der höchste 0-basierte Seitenindex von `1.egi` (Seitenzahl − 1).

Bei zwei frischen Exporten mit sechs bzw. sieben Tracks blieben Dateigrößen und globaler Seitenbestand dagegen identisch:

```text
0.egi:   4 Seiten
1.egi:  70 Seiten
2.egi: 115 Seiten
3.egi:  14 Seiten
0.egi+0x7C (höchster Index in 1.egi): 69
```

Folgerung: Kleine frische Libraries werden in vorallokierten Seiten neu aufgebaut; inkrementelle Exporte können zusätzliche Workspace-/Indexseiten anhängen.

### `0.egi`: Schema-/Katalogdatei

Enthält unter anderem diese Tabellen-/Indexnamen:

```text
MSC_MST
MSC_TITLE
MSC_MEMO
MSC_ISFILE
ART_MST / ART_SRT / ART_TBL / ART_UNQ_SRT
ALB_MST / ALB_SRT / ALB_TBL / ALB_UNQ_SRT
GNR_MST / GNR_TBL / GNR_SRT / GNR_UNQ_SRT
PTH_MST / PTH_SRT / PTH_TBL / PTH_UNQ_SRT
CMM_MST / CMM_SRT / CMM_TBL / CMM_UNQ_SRT
MSK_MST / MSK_SRT / MSK_TBL / MSK_UNQ_SRT
FNM_MST / FNM_SRT / FNM_TBL / FNM_UNQ_SRT
LBL_MST / LBL_SRT / LBL_TBL / LBL_UNQ_SRT
BPM_TBL
BTR_TBL
DAD_TBL
DRT_TBL
FPT_SRT
KEY_SCH
MEM_TBL
PBC_TBL
RYR_TBL
TRN_TBL
TTB_SRT
TTL_SRT / TTL_UNQ_SRT
INFORMATION
```

Die Katalogseite liegt auf Index 3 (Dateiseite 4). Ab Offset `0x0C` steht die Anzahl `51`; ab `0x10` folgen 51 Records à `0x8C` Bytes, alphabetisch nach Tabellenname sortiert. Ein Record enthält unter anderem:

- `+0x12`: Tabellenname als ASCII, NUL-terminiert (bei `+0x6C` steht derselbe Name noch einmal).
- `+0x34`: 0-basierter Index der Inhaltsseite in `1.egi`. Bei den Mastertabellen (`MSC_MST`, `MSC_TITLE`, `MSC_MEMO`, `MSC_ISFILE`, `*_MST`) zeigt er auf die `*_sysmt`-Metadatenseite; die Pointer-Tabelle liegt eine Seite davor. Bei `*_TBL`-/`*_SRT`-Tabellen zeigt er auf die Datenseite.
- `+0x38`: 0-basierter Seitenindex des `2.egi`-Blocks (0, wenn die Tabelle keinen `2.egi`-Block besitzt).
- `+0x3C`: Descriptor-ID: Mastertabellen `1`–`12`, Gruppentabellen `13`–`28`, Sortiertabellen `29`–`49`. Der Information-/Systemblock hat `0`; `KEY_SCH` und `INFORMATION` sind Sonderfälle (`50`/`51`), bei `INFORMATION` ist der `0x38`-Wert kein stabiler Seitenindex.

Ein Teil der übrigen Bytes unterscheidet sich zwischen zwei logisch gleichartigen frischen Exporten und sieht nach serialisierten Runtime-/Workspace-Pointern bzw. nicht stabilen Arbeitswerten aus. Ein Vergleich der vier 6-Track-Exporte (Baseline, Hot Cue, Hot Cue real, frischer Hot-Cue-Export) zeigt, dass die semantischen Katalogfelder konstant sind und sich nur diese Pointer-/Arbeitswerte unterscheiden. Deshalb darf ein Writer nicht versuchen, jede Differenz in `0.egi` semantisch zu deuten. Stabil sind Namen, Seitenmodell und die Felder oben.

Ein besonders wichtiger Kontrollvergleich sind zwei frische 6-Track-Exporte mit logisch identischen `.egi`-Metadaten; der einzige fachliche Unterschied war ein Performance-Hot-Cue, der nachweislich nicht in `.egi` gespeichert wird:

- `2.egi` war bitidentisch.
- `3.egi` war bitidentisch.
- In `1.egi` waren die Track-/Masterseiten 1–60 bitidentisch.
- In `1.egi` variierten außerhalb der Tabellen nur Arbeitsseiten ab Index 61. Die Indizes 61–63, 66 und 67 (Dateiseiten 62–64, 67 und 68) enthalten dabei nur Runtime-/Workspace-Rauschen. Die Indizes 64, 68 und 69 (Dateiseiten 65, 69 und 70) ändern sich zusätzlich mit der Trackmenge; sie sind keine reine Arbeitsseite.
- In `0.egi` variierten nur die Indizes 1 und 3 (Dateiseiten 2 und 4); die semantischen Katalogfelder blieben gleich.
- Alle Dateigrößen und der globale Seitenzähler blieben gleich.

Folgerung: Die eigentlichen Track-, Master-, Mapping- und Blobdaten sind bei einem frischen Export deterministisch. Runtime-/Workspace-Rauschen tritt in `0.egi` und auf den Arbeitsseiten von `1.egi` auf und darf bei logischen Deltas maskiert werden – aber nicht pauschal auf ganzen Seiten, weil mindestens die Indizes 64, 68 und 69 zusätzlich trackabhängige Inhalte tragen.

### `1.egi`: Tabellen und materialisierte Sortierungen

Die ersten Seiten bilden Daten-/Systemmetadatenpaare:

| Datenseite | Metadatenseite | Name |
|---:|---:|---|
| 1 | 2 | `MSC_MST` |
| 3 | 4 | `MSC_TITLE` |
| 5 | 6 | `MSC_MEMO` |
| 7 | 8 | `MSC_ISFILE` |
| 9 | 10 | `GNR_MST` |
| 11 | 12 | `ART_MST` |
| 13 | 14 | `ALB_MST` |
| 15 | 16 | `PTH_MST` |
| 17 | 18 | `CMM_MST` |
| 19 | 20 | `MSK_MST` |
| 21 | 22 | `FNM_MST` |
| 23 | 24 | `LBL_MST` |

Die zugehörigen Metadatenseiten enthalten Namen wie `MSC_MST_sysmt`, `ART_MST_sysmt` usw.

Die Datenseiten 25–40 konnten über das Root-Seitenfeld im `0.egi`-Katalog vollständig benannt werden:

| Seite in `1.egi` | Tabelle |
|---:|---|
| 25 | `PTH_TBL` |
| 26 | `CMM_TBL` |
| 27 | `MSK_TBL` |
| 28 | `GNR_TBL` |
| 29 | `ART_TBL` |
| 30 | `ALB_TBL` |
| 31 | `BPM_TBL` |
| 32 | `PBC_TBL` |
| 33 | `RYR_TBL` |
| 34 | `DAD_TBL` |
| 35 | `DRT_TBL` |
| 36 | `TRN_TBL` |
| 37 | `FNM_TBL` |
| 38 | `MEM_TBL` |
| 39 | `LBL_TBL` |
| 40 | `BTR_TBL` |

Die beiden folgenden stabilen Katalogfelder sind jetzt geklärt: Das Feld bei `+0x38` ist der 0-basierte Seitenindex des zugehörigen `2.egi`-Blocks (Folge `1,4,7,...,46`; Blöcke aus je drei Seiten), das Feld bei `+0x3C` die Descriptor-ID (`13`–`28`).

Alle Tabellen auf den Seiten 25–40 verwenden 24-Byte-Records mit sechs `uint32_le`-Werten:

```text
uint32_le match_count
uint32_le overflow_ref
uint32_le overflow_meta
uint32_le first_legacy_track_id
uint32_le second_legacy_track_id
uint32_le grouped_value
```

Semantik: Die Records bilden einen invertierten Index `grouped_value -> Legacy-Track-IDs`.

- Ein Treffer: `match_count=1`, nur `first_legacy_track_id` gesetzt.
- Zwei Treffer: beide Inline-Track-IDs gesetzt.
- Drei oder mehr Treffer: die ersten zwei IDs stehen inline; `overflow_ref` verweist auf die Fortsetzung und `overflow_meta` war im Test `0x00010001`.

Bestätigte Beispiele:

```text
ART_TBL, Artist-ID 6 (Proktah):
2, 0, 0, 6, 7, 6

MSK_TBL, Key-ID 4 (7B):
2, 0, 0, 4, 7, 4

BPM_TBL, Bucket 86 (Tracks 2 und 4):
2, 0, 0, 2, 4, 86

BPM_TBL, Bucket 87 (Tracks 3, 5 und 6):
3, 21, 0x00010001, 3, 5, 87

DRT_TBL, Dauerwert 341 (Tracks 3 und 6):
2, 0, 0, 3, 6, 341

TRN_TBL, Tracknummerwert 2 (Tracks 1, 5 und 6):
3, 36, 0x00010001, 1, 5, 2
```

Die Tabellensemantik ist damit:

| Tabelle | Gruppierter Wert |
|---|---|
| `PTH_TBL` | Pfad-Master-ID |
| `CMM_TBL` | Comment-Master-ID |
| `MSK_TBL` | Key-Master-ID |
| `GNR_TBL` | Genre-Master-ID |
| `ART_TBL` | Artist-Master-ID |
| `ALB_TBL` | Album-Master-ID |
| `BPM_TBL` | BPM-Bucket |
| `PBC_TBL` | wahrscheinlich Play Count; im Test Default 1 |
| `RYR_TBL` | Erscheinungsjahr + 1; 1 = unbekannt |
| `DAD_TBL` | gepacktes Datum |
| `DRT_TBL` | Tracklänge + 1 |
| `TRN_TBL` | `playOrder + 1` |
| `FNM_TBL` | Dateinamen-Master-ID |
| `MEM_TBL` | Memo-Master-ID |
| `LBL_TBL` | Label-Master-ID |
| `BTR_TBL` | Bedeutung noch offen; im Test Default 1 |

Die Overflow-Fortsetzungen liegen sehr wahrscheinlich in den kompakten Posting-/Indexstrukturen von `2.egi`; deren genaue Referenzauflösung ist noch offen.

Format einer einfachen Pointer-Datenseite:

```text
12 bytes   page header / zero
uint32_le  record_count

repeat record_count:
  uint32_le blob_pointer_div_8
  uint32_le master_or_track_id
```

Beispiel:

```text
blob_pointer_div_8 = 0x0801
0x0801 * 8          = 0x4008
```

`0x4008` ist exakt der Beginn des ersten `MSC_MST`-Records in `3.egi`.

Spätere Seiten enthalten materialisierte UTF-16LE-Texttabellen. Sie verwenden dasselbe Gruppenrecord wie die `*_TBL`-Seiten; der Schlüsseltext hängt nur zusätzlich an:

```text
uint16_le record_size            # inklusive 22-Byte-Kopf und Schlüsseltext
uint32_le match_count
uint32_le overflow_ref           # 0-basierter 2.egi-Seitenindex; 0, wenn keiner nötig ist
uint32_le overflow_meta          # 0x00010001, wenn Overflow vorhanden
uint32_le first_id
uint32_le second_id
utf16le   key                    # NUL-terminiert, ggf. Padding bis record_size
```

Dies korrigiert die frühere Lesart eines `uint64 record_id`: Bei `match_count=1`, `overflow_ref=0`, `overflow_meta=0` und `second_id=0` liest sich `first_id` zwar wie eine 64-Bit-ID, tatsächlich sind es aber Gruppenfelder und die ersten beiden IDs. Bei mehr als zwei Treffern verweist `overflow_ref` wie bei den `*_TBL`-Tabellen auf eine `2.egi`-Overflow-Seite.

Seiteneinstieg:

```text
12 bytes   header / zero
uint32_le  record_count
records...
```

Die Zuordnung der Textseiten (0-basierte Indizes) ist vollständig:

| Index | Tabelle | Inhalt im 7-Track-Export |
|---:|---|---|
| 41 | `TTL_SRT` | Titel |
| 42 | `TTB_SRT` | BPM-Strings (`085`–`088`) mit Gruppen-IDs |
| 43 | `GNRSRT` | leerer Genre-Wert |
| 44 | `ART_SRT` | Artists |
| 45 | `ALB_SRT` | Alben |
| 46 | `CMM_SRT` | leerer Comment |
| 47 | `MSK_SRT` | musikalische Keys |
| 48 | `PTH_SRT` | Verzeichnispfade |
| 49 | `LBL_SRT` | leeres Label |
| 50 | `FNM_SRT` | Dateinamen |
| 51 | `FPT_SRT` | vollständige Dateipfade |
| 52 | `TTL_UNQ_SRT` | Titel |
| 53 | `GNR_UNQ_SRT` | leerer Genre-Wert |
| 54 | `ART_UNQ_SRT` | Artists |
| 55 | `ALB_UNQ_SRT` | Alben |
| 56 | `CMM_UNQ_SRT` | leerer Comment |
| 57 | `MSK_UNQ_SRT` | Keys |
| 58 | `PTH_UNQ_SRT` | Verzeichnisse |
| 59 | `LBL_UNQ_SRT` | leeres Label |
| 60 | `FNM_UNQ_SRT` | Dateinamen |
| 61 | `GNR_UNQ_USR_SRT` | vordefinierter Genre-Katalog (Sonderformat) |

Die Indizes 62–64 sind weitere Genre-/Sortier-Arbeitsseiten und keine normalen Texttabellen. Im 7-Track-Export sind die `*_SRT`- und `*_UNQ_SRT`-Seiten inhaltlich identisch (außer dass `FPT_SRT` keine `UNQ`-Variante hat); im großen Export unterscheiden sie sich durch Gruppierung (siehe „Großer Export“).

Die ID-Bedeutung in den Textrecords hängt von der Tabelle ab:

- `TTL_SRT`/`TTL_UNQ_SRT`: IDs sind Legacy-Track-IDs; Titel werden nicht in eine Mastertabelle normalisiert.
- `TTB_SRT`: IDs sind Legacy-Track-IDs einer BPM-Gruppe; ab drei Treffern wird der Overflow verwendet (Bucket `086` mit ID `6` auf `2.egi`-Index 54).
- `FPT_SRT`: IDs verhalten sich wie Track-IDs (im Referenzexport sind Track-, Pfad- und Dateinamen-IDs alle `1..N` und daher nicht trennbar).
- `ART_SRT`, `ALB_SRT`, `MSK_SRT`, `PTH_SRT`, `CMM_SRT`, `LBL_SRT`, `FNM_SRT` (jeweils auch als `UNQ`-Variante): IDs sind die Master-IDs der gleichnamigen `*_MST`-Tabelle, nicht Track-IDs. Beispiel: `7B` hat `match_count=1` und ID `4`, obwohl zwei Tracks diesen Key teilen; die Zuordnung zu den Tracks steckt in `MSK_TBL`.
- `GNRSRT`: IDs sind Genre-Master-IDs; der leere Genre-Wert ist ID `1`.

### `3.egi`: Blob- und Stringpools

Allgemeines Blobformat:

```text
uint8     marker            # 0x74
uint16_le payload_length
byte      payload[payload_length]
padding   bis zum nächsten 8-Byte-Offset
```

Die Pointer in `1.egi` referenzieren den Beginn des `0x74`-Markers als `offset / 8`.

Bestätigte Poolseiten:

| Seite | Offset | Inhalt |
|---:|---:|---|
| 1 | `0x04000` | `MSC_MST`, 60-Byte-Musikrecords |
| 2 | `0x08000` | Titel |
| 3 | `0x0C000` | Memo |
| 4 | `0x10000` | Is-file-Werte |
| 5 | `0x14000` | Genres |
| 6 | `0x18000` | Artists |
| 7 | `0x1C000` | Alben |
| 8 | `0x20000` | Verzeichnispfade |
| 9 | `0x24000` | Kommentare |
| 10 | `0x28000` | musikalische Keys |
| 11 | `0x2C000` | Dateinamen |
| 12 | `0x30000` | Labels |
| 13 | `0x34000` | Verwaltungs-/Informationsdaten |

Stringpayloads sind UTF-16LE und enthalten Padding-/Nullbytes innerhalb der angegebenen Payloadlänge.

Die Poolseiten sind 0-basierte `3.egi`-Seitenindizes; die Dateiposition ist der angegebene Offset. Jede Kette beginnt mit 8 Bytes Header `[prev, next]`, der erste Blob liegt bei Offset `+8` (deshalb z. B. `0x4008`). Auf Folgeblättern können am Seitenanfang zunächst die Fortsetzungsbytes eines über die Seitengrenze laufenden Blobs stehen; danach folgt Padding bis zur 8-Byte-Ausrichtung, dann der nächste Blob. Die zugehörigen Pointer-Tabellen in `1.egi` stehen auf den Datenseiten (Index `content-1`), die Metadatenseiten auf Index `content`; ihre Felder:

```text
Meta +0x78  uint32_le  belegte Bytes in der letzten Poolseite (auf 8 aufgerundet); bei einseitigen Pools die Gesamtbelegung
Meta +0x7C  uint32_le  Anzahl der Blobs
```

Beide Werte wurden für alle zwölf Mastertabellen gegen die Pointer-Tabellen und die Blobgrößen geprüft (z. B. `MSC_MST` 7 Tracks: `0x78=456`, `0x7C=7`; Titel: `0x78=400`, `0x7C=7`). Im großen Export sind die Pools mehrseitig; dort gilt der Wert für die letzte Seite (z. B. `MSC_MST` mit 616 Tracks/3 Seiten: `0x78=6680` = 24 Byte Restkopf + 104×64 Byte, `0x7C=616`; siehe „Großer Export“). Alle übrigen Bytes der Metadatenseiten sind im Referenzexport zwischen 6 und 7 Tracks identisch.

### `MSC_MST`: 60-Byte-Hauptrecord

Jeder Record ist insgesamt 64 Bytes groß:

```text
uint8     0x74
uint16_le 60
uint32_le fields[15]
uint8     padding_zero
```

Bestätigte bzw. wahrscheinliche Feldzuordnung:

| Index | Bedeutung | Status |
|---:|---|---|
| 0 | Genre-Master-ID | bestätigt durch leeren gemeinsamen Genre-Master |
| 1 | Artist-Master-ID | bestätigt |
| 2 | Album-Master-ID | bestätigt |
| 3 | Pfad-Master-ID | bestätigt |
| 4 | vermutlich Comment-Master-ID | sehr wahrscheinlich; im Test immer 1 |
| 5 | Key-Master-ID | bestätigt |
| 6 | BPM-Bucket | bestätigt; siehe Formel unten |
| 7 | `PBC`-/Play-Count-Wert | strukturell zugeordnet; im Test immer 1 |
| 8 | `RYR`: Erscheinungsjahr + 1 | bestätigt (1415-Track-Referenz) |
| 9 | `DAD`-/Date-Added-Wert, Kalenderdatum gepackt (siehe unten) | bestätigt |
| 10 | Tracklänge + 1 | bestätigt |
| 11 | `playOrder + 1` | bestätigt |
| 12 | `BTR`-Wert, nicht die Bitrate | strukturell zugeordnet; bisher immer 1 |
| 13 | Label-Master-ID | strukturell zugeordnet; im Test immer 1 |
| 14 | Legacy-Track-ID | bestätigt |

BPM-Bucket:

```text
field[6] = round_to_nearest_even(bpmAnalyzed) + 1
```

Belege:

- 85.0 → 86
- 86.0 → 87
- 86.5 → 87 (Tie-to-even ergibt 86, danach +1)
- 86.501548... → 88
- 87.501693... → 89

Tracklänge:

```text
field[10] = Track.length + 1
```

Belege: 337→338, 344→345, 340→341, 329→330, 346→347, 333→334.

`playOrder`:

```text
field[11] = Track.playOrder + 1
```

Gepacktes Datum:

```text
field[9] = (year << 16) | ((month - 1) << 8) | day
```

Monat 0-basiert im mittleren Byte, Tag im unteren Byte, lokales Kalenderdatum (nicht UTC). Die frühere Lesart `(utc_day << 8) | utc_month` passte zufällig auf das erste Beispiel; sie ist falsch.

Belege aus `MetaDataInteger.type = 3` der Engine-Library (`m.db`):

```text
0x07E90A0B -> 2025, Monat-Byte 10 (= November), Tag 11 -> 2025-11-11 (Epoch 1762815600 = 2025-11-11 00:00 MEZ)
0x07EA0B10 -> 2026, Monat-Byte 11 (= Dezember), Tag 16 -> 2026-12-16
```

SAPE schreibt das Datum seit 0.6.6 so (`mcx8000.packed_date`) und liest es mit `_date_from_packed` zurück.

Die Feldreihenfolge des gesamten Records entspricht damit sehr wahrscheinlich:

```text
GNR, ART, ALB, PTH, CMM, MSK, BPM, PBC, RYR, DAD,
DRT, TRN, BTR, LBL, LEGACY_ID
```

Der Titel ist ebenfalls kein Feld in `MSC_MST`: Die Pointer-Tabelle `MSC_TITLE` (1.egi-Datenseite Index 3) ist mit der Legacy-Track-ID indiziert, der Text liegt im 3.egi-Pool Index 1. `FNM_TBL` und `MEM_TBL` werden separat über Dateinamen-/Memo-Mastertabellen abgebildet und besitzen deshalb kein zusätzliches Feld im `MSC_MST`-Payload; die Legacy-Track-ID wird dort über die Inline-IDs/Overflow-IDs der Gruppenrecords gefunden.

### Vollständiger `MSC_MST`-Record von Avalon

Legacy-ID 1, Offset `0x4008` in `3.egi`:

```text
1, 1, 1, 1, 1, 1, 89, 1, 1, 132712971, 338, 2, 1, 1, 1
```

Zugeordnete Werte:

```text
artist_id     = 1  # Blame, The Pedge
album_id      = 1  # Weapons Of Mass Creation 3 Sampler
path_id       = 1  # DENONDJ2/DDJ_MUSIC/B/...
key_id        = 1  # 10A
bpm_bucket    = 89 # round_even(87.5016937) + 1
length_plus_1 = 338
order_plus_1  = 2
legacy_id     = 1
```

### Key-Master im 7-Track-Export

| Key-Master-ID | Key |
|---:|---|
| 1 | 10A |
| 2 | 9A |
| 3 | 9B |
| 4 | 7B |
| 5 | 1A |
| 6 | 4B |

Cubicles und Wrong Turn teilen sich Key-Master-ID 4 (`7B`).

### Reader-Validierung für `1.egi` + `3.egi`

Ein unabhängiger Read-only-Decoder wurde direkt gegen den 7-Track-Export ausgeführt. Er verwendete ausschließlich:

- die Pointertabellen in `1.egi`;
- `blob_pointer_div_8 * 8` als Offset in `3.egi`;
- die `0x74`-Blobheader;
- die 15 Felder des `MSC_MST`-Records;
- die Titel-, Artist-, Album-, Pfad-, Key- und Dateinamen-Mastertabellen.

Ohne Zugriff auf SQLite, `.dpl` oder die Audiodateien wurden alle sieben Datensätze korrekt rekonstruiert:

| Legacy-ID | Titel | Artist | Album | Key | BPM-Bucket | Länge+1 | Order+1 |
|---:|---|---|---|---|---:|---:|---:|
| 1 | Avalon | Blame, The Pedge | Weapons Of Mass Creation 3 Sampler | 10A | 89 | 338 | 2 |
| 2 | Eleventh Sun feat. Mikey Knowgood – So High | Eleventh Sun feat. Mikey Knowgood | Back to Basics, Vol. 1 | 9A | 86 | 345 | 8 |
| 3 | Engage – Helium | Engage | Future Sound of Russia | 9B | 87 | 341 | 5 |
| 4 | Future Signal – Wrong Turn | Future Signal | Earthbound EP | 7B | 86 | 330 | 3 |
| 5 | NickBee – Terra Formation – Original Mix | NickBee | Terra Formation / Night Stalker | 1A | 87 | 347 | 2 |
| 6 | Proktah – Daydreams VIP | Proktah | Daydreams VIP / Moon Boot | 4B | 87 | 341 | 2 |
| 7 | Proktah – Cubicles | Proktah | Polarstern EP | 7B | 88 | 334 | 3 |

Auch die vollständigen Exportverzeichnisse und Dateinamen wurden korrekt aufgelöst. Dies validiert den Kern des `.egi`-Readers für `1.egi` und `3.egi`.

### `2.egi`

`2.egi` enthält keine lesbaren Trackstrings. Die Änderungen beim siebten Track verteilen sich hauptsächlich auf numerische Index-/Baumseiten.

Beobachtungen:

- Dateigröße bei 6 und 7 Tracks unverändert: 115 Seiten.
- 14 Seiten änderten sich: die Overflow-Seiten der Gruppentabellen (Indizes 6, 12, 21, 24, 27, 30, 36, 42, 45, 48), die Overflow-Seite von `TTB_SRT` (Index 54), die Systemseite von `TRN_TBL` (Index 35) sowie System- und Leafseite des Info-Blocks (Indizes 113 und 114).
- Viele Seiten unterscheiden sich nur in einem oder wenigen Bytes; dies passt zu Recordzahlen, Schlüsselgrenzen oder Seitenzeigern.
- Die letzte Seite (Index 114) enthält kompakte, variabel lange Pointer-/Indexlisten.
- Cue-Label, Cue-Farbe, Cue-Frameposition und Legacy-Cue-Tick wurden in keiner `.egi`-Datei gefunden. Performance-Cues gehören ausschließlich in `p.db`/`.mmp`.

Die Seiten 1–48 konnten den 16 Gruppentabellen zugeordnet werden. Jede Tabelle besitzt einen Block aus drei Seiten:

| Tabelle | Blockseiten in `2.egi` |
|---|---|
| `PTH_TBL` | 1–3 |
| `CMM_TBL` | 4–6 |
| `MSK_TBL` | 7–9 |
| `GNR_TBL` | 10–12 |
| `ART_TBL` | 13–15 |
| `ALB_TBL` | 16–18 |
| `BPM_TBL` | 19–21 |
| `PBC_TBL` | 22–24 |
| `RYR_TBL` | 25–27 |
| `DAD_TBL` | 28–30 |
| `DRT_TBL` | 31–33 |
| `TRN_TBL` | 34–36 |
| `FNM_TBL` | 37–39 |
| `MEM_TBL` | 40–42 |
| `LBL_TBL` | 43–45 |
| `BTR_TBL` | 46–48 |

Aufbau eines Blocks:

1. Descriptor-/Rootseite.
2. System-/Indexseite mit Magic `0x2222` und Verweis auf Seite 3 des Blocks.
3. Posting-/Overflow-Seite mit Header `21 43 75 ...`.

Die dritte Seite enthält an Offset `8`:

- `0x66`, wenn die Tabelle keine Gruppe mit mehr als zwei Track-IDs besitzt;
- `0x75`, gefolgt von den verbleibenden Legacy-Track-IDs als unaligned `uint32_le`, wenn ein Overflow benötigt wird.

`overflow_ref` aus den Tabellenrecords in `1.egi` ist direkt der 0-basierte Seitenindex dieser dritten Blockseite (Dateiseite = `overflow_ref + 1`).

Die Systemseiten sind nicht in jedem Fall konstant: Beim Wechsel von 6 auf 7 Tracks ändern sich auf der Systemseite von `TRN_TBL` (Index 35) die 16-Bit-Felder bei `0x54`/`0x56` von `1`/`0x7e` auf `2`/`0x7d`; die Information-Systemseite (Index 113) ändert dieselben Felder von `0x0f`/`0x46` auf `0x14`/`0x41`. Die Semantik dieser Zähler/Zeiger ist noch offen.

Beispiele:

```text
GNR_TBL:
  Inline-IDs: 1, 2
  overflow_ref: 12
  2.egi Index 12 (Dateiseite 13), Offset 8:
    75 03 00 00 00 04 00 00 00 05 00 00 00 06 00 00 00 07 00 00 00
  Restliche IDs: 3, 4, 5, 6, 7

BPM_TBL, Bucket 87:
  Inline-IDs: 3, 5
  overflow_ref: 21
  2.egi Index 21 (Dateiseite 22), Offset 8:
    75 06 00 00 00
  Restliche ID: 6
```

Damit sind die Overflow-Postings der Blöcke 1–48 logisch verstanden. Die Sortierblöcke 49–111 sind im Vergleich 6/7 Tracks bis auf die Overflow-Seite von `TTB_SRT` (Index 54) bytegleich; ihr Text liegt in `1.egi`. Noch offen sind die Semantik der Systemseitenfelder und die Pointerlists auf Index 114.

Auch die Descriptor-IDs `29–49` der Sortierblöcke konnten über die stabilen Felder im `0.egi`-Katalog benannt werden:

| Descriptor-ID | Seiten in `2.egi` | Indexname |
|---:|---|---|
| 29 | 49–51 | `TTL_SRT` |
| 30 | 52–54 | `TTB_SRT` |
| 31 | 55–57 | `GNRSRT` |
| 32 | 58–60 | `ART_SRT` |
| 33 | 61–63 | `ALB_SRT` |
| 34 | 64–66 | `CMM_SRT` |
| 35 | 67–69 | `MSK_SRT` |
| 36 | 70–72 | `PTH_SRT` |
| 37 | 73–75 | `LBL_SRT` |
| 38 | 76–78 | `FNM_SRT` |
| 39 | 79–81 | `FPT_SRT` |
| 40 | 82–84 | `TTL_UNQ_SRT` |
| 41 | 85–87 | `GNR_UNQ_SRT` |
| 42 | 88–90 | `ART_UNQ_SRT` |
| 43 | 91–93 | `ALB_UNQ_SRT` |
| 44 | 94–96 | `CMM_UNQ_SRT` |
| 45 | 97–99 | `MSK_UNQ_SRT` |
| 46 | 100–102 | `PTH_UNQ_SRT` |
| 47 | 103–105 | `LBL_UNQ_SRT` |
| 48 | 106–108 | `FNM_UNQ_SRT` |
| 49 | 109–111 | `GNR_UNQ_USR_SRT` |

Die verbleibenden Indizes 112–114 bilden einen Block mit Descriptor-ID `0`. Aufgrund der `INFORMATION`-/`_SRT`-Einträge im Katalog ist dies sehr wahrscheinlich der abschließende Information-/Systemindexblock.

Damit ist die Blockzuordnung aller 115 Seiten von `2.egi` bekannt. Das gemeinsame 3-Seiten-Grundlayout der Sortierblöcke entspricht den Tabellenblöcken und ihre Leaf-Seiten sind bis auf den genannten `TTB_SRT`-Overflow leer (`0x66`) bzw. statisch. Die Semantik der Systemseitenfelder (z. B. bei Index 35 und 113) und der Pointerlisten auf Index 114 ist noch offen.

## Großer Export: 616 Tracks, zwei Playlists

Neuer Referenzstand: `/private/tmp/MCX8000TEST-609trax.zip`, SHA-256 `d8d6b15ad1a8134fef1d27a918d3198a7a309f0039d0d8298c4f1ec1430e34ae`. Auf dem Stick liegen:

- `test.dpl` mit 7 IDs (`1..7`);
- `team4_alternativbar.dpl` mit 609 IDs (`8..616`);
- 616 Audiodateien, 616 `.mmp` und 616 `MSC_MST`-Records.

Wichtig ist die Abweichung zur modernen Bibliothek: `Engine Library/m.db` enthält 621 Tracks. Fünf davon liegen ausschließlich unter `Engine Library/Music/...` und wurden nicht nach `DENONDJ2` übernommen (`m.db`-IDs 104, 129, 187, 189 und 281). Die Playlist `team4_alternativbar` hat in `m.db` daher 614 Einträge, in der Legacy-`.dpl` aber nur 609. Diese fünf Tracks fehlen auch in `.egi`. Die Ursache ist offen; der Legacy-Export hat sie offenbar stillschweigend ausgelassen.

Dateigrößen:

| Datei | Seiten |
|---|---:|
| `0.egi` | 4 |
| `1.egi` | 402 |
| `2.egi` | 260 |
| `3.egi` | 23 |
| `4.egi` | 23 (neu) |

### Kopf der `0.egi`

Die Katalogseite (Index 3) ist byteidentisch zum 7-Track-Export. Nur die Header-Seite (Index 0) ändert sich:

| Offset | 7 Tracks | 616 Tracks | Deutung |
|---:|---:|---:|---|
| `0x4C` | 4 | 5 | Anzahl der `.egi`-Dateien |
| `0x58` | 0 | 3 | noch unklar; erscheint zusammen mit `4.egi` (Header-Typ `3`) |
| `0x7C` | 69 | 401 | höchster 0-basierter Seitenindex in `1.egi` |
| `0x88` | 114 | 259 | höchster Seitenindex in `2.egi` |
| `0xAC` | 13 | 22 | höchster Seitenindex in `3.egi` |
| `0x94` | 0 | 22 | höchster Seitenindex in `4.egi` (0 = Datei fehlt) |

Die drei Seitenzähler sind also nicht global, sondern dateibezogen; `0.egi` muss beim Schreiben die tatsächlichen Seitenzahlen der vier Datenbankdateien kennen.

### `1.egi`: Seitenbelegung bei 616 Tracks

Die 401 Datenindizes verteilen sich so:

- Indizes 1–24: zwölf Mastertabellen als Daten-/Metadatenpaare (unverändert);
- Indizes 25–40: die 16 Gruppentabellen (unverändert, eine Seite je Tabelle);
- Indizes 41–61: die 21 Texttabellen; je nach Größe Einzelseite oder Wurzelseite;
- 59 Text-Leafseiten;
- Index 64: Wurzel eines zusätzlichen Ngram-/Suchindex;
- Indizes 65–67: `KEY_SCH`- und `INFORMATION`-Seiten;
- 277 Ngram-Leafseiten.

Die Summe ist `24 + 16 + 21 + 59 + 1 + 3 + 277 + 1 Header = 402`. Die Master-Pointertabellen haben bei 616 Tracks weiterhin nur eine Seite (616×8 Byte PointerRecords passen); die Metadatenfelder `+0x7C` zeigen 616.

### Texttabellen mit Wurzel- und Leafseiten

Bis 7 Tracks passte jede Texttabelle auf eine Seite mit 22-Byte-Records. Im großen Export überschreitet ein Teil der Tabellen die Seitengröße. Dann wird die Katalogseite zur Wurzelseite:

```text
Header:  u32 prev=0, u32 next=0, u32 tail_leaf_index   (0-basierte Seitenindizes)
+0x0C:   u32 directory_entry_count
ab +0x10: directory_entry_count Einträge:
  u16_le size                # inklusive Kopfdaten und Schlüsseltext
  u32_le child_page_index    # 0-basierter Seitenindex des Leafs
  utf16le last_key           # letzter Schlüssel des Kind-Leafs
```

Die Leafseiten tragen im 12-Byte-Header `[prev_leaf_index, next_leaf_index, 0]` und `count` bei `+0x0C`; ihre Records sind wieder die bekannten 22-Byte-Recordstrukturen mit `match_count`, `overflow_ref`, `overflow_meta`, zwei IDs und UTF-16-Text. Die Wurzel listet alle Leaves **außer dem letzten**; der letzte Leaf steht im `tail_leaf_index` und ist über die `next`-Kette erreichbar. Beispiele (Seitenindizes 0-basiert):

| Tabelle | Wurzel | Verzeichniseinträge | Tail | Leafkette |
|---|---:|---:|---:|---|
| `TTL_SRT` | 41 | 4 | 218 | 368 → 332 → 277 → 217 → 218 |
| `FNM_SRT` | 50 | 7 | 108 | 325 → 247 → 185 → 152 → 107 → 373 → 317 → 108 |
| `FPT_SRT` | 51 | 11 | 89 | 12 Leaves |
| `CMM_SRT` | 46 | 4 | 174 | 5 Leaves |

Mehrseitig sind `TTL_SRT`, `TTL_UNQ_SRT`, `CMM_SRT`, `CMM_UNQ_SRT`, `PTH_SRT`, `PTH_UNQ_SRT`, `FNM_SRT`, `FNM_UNQ_SRT`, `FPT_SRT` und `GNR_UNQ_USR_SRT`. Die übrigen Texttabellen bleiben einseitig im alten Format mit 22-Byte-Records. `GNR_UNQ_USR_SRT` verwendet zwar dieselbe Wurzel-/Leafkettenstruktur, hat aber ein abweichendes/genre-spezifisches Recordformat (die Schlüssel enden nicht sauber an einer NUL-Grenze); der Reader wertet diese Tabelle bewusst nicht aus.

Wichtig: Die Wurzelseite enthält nach den `directory_entry_count` Einträgen oft noch alte Bytes einer früheren Leafseite. Im 616-Track-Export stehen z. B. auf der `TTL_SRT`-Wurzelseite (Index 41, Dateiseite 42) nach den 4 Verzeichniseinträgen noch 114 alte Records. Diese Reste gehören nicht zur Tabelle; ein Reader muss nach der deklarierten Anzahl aufhören. Ein Writer kann sie entfernen oder mit Padding füllen.

Die `*_SRT`- und `*_UNQ_SRT`-Varianten sind im großen Export **nicht** identisch:

- `*_SRT` gruppiert casing-unabhängig; mehrere IDs können in einem Record stehen (`match_count > 1`). Beispiel: `ART_SRT` hat `KoRn` mit IDs 106 und 107 und `match_count=2`.
- `*_UNQ_SRT` unterscheidet Groß-/Kleinschreibung; `ART_UNQ_SRT` enthält `KoRn`→106 und `Korn`→107 separat. Exakt identische Schlüssel werden aber weiterhin gruppiert.

Folgen: `TTL_SRT` 587 Records (Summe `match_count` 616) vs. `TTL_UNQ_SRT` 590; `ART_SRT` 239 vs. 254; `ALB_SRT` 245 vs. 248; `PTH_SRT` 312 vs. 317; `GNRSRT` 71 vs. 74; `CMM`, `MSK`, `LBL` und `FNM` sind gleich. Die Sortierreihenfolge unterscheidet sich entsprechend; sie ist in `*_SRT` nicht byteweise ASCII-/UTF-16-Sortierung (z. B. sortiert ` El Gato López` im `TTL_UNQ_SRT` am Anfang, im `TTL_SRT` dagegen innerhalb der Einträge).

### Zusätzlicher Suchindex in `1.egi`

Bei Index 64 (Dateiseite 65) beginnt eine **nicht im Katalog** stehende Wurzelseite mit 276 Verzeichniseinträgen und `tail_leaf_index=69`. Ihre 277 Leafseiten verwenden dasselbe `[prev,next]`-Kettenschema, enthalten aber keine Tracktexte, sondern kurze Schlüssel (einzelne Zeichen/Zeichengruppen wie `Je`, `Ne`, `03`, `..`). Das passt zu einem Ngram-Volltextindex; die passenden Funktionen (`createNgramIndex`, `addDataNgram`, `createMTreeIndex`) sind im Engine-Prime-Binary vorhanden. Für die Rekonstruktion der Tracks aus `.egi` wird dieser Index nicht benötigt.

### `2.egi`: Overflow-Slots und Info-Block

Die ersten 37 Blöcke (16 Gruppentabellen und 21 Sortiertabellen, je drei Seiten) bleiben wie im 7-Track-Export; `2.egi` hat jetzt 260 Seiten. Neu ist der Info-Block:

- Index 112: Descriptor-Seite (Descriptor-ID 0),
- Index 113: Systemseite mit 146 und 259 als Seiten-/Anzahlwerten,
- Indizes 114–259: 146 Leafseiten.

Die 146 Leafseiten sind nicht Teil der Tabellen-Overflows; sie enthalten kompakte Such-/Indexdaten und werden für die Trackrekonstruktion nicht gebraucht.

Für die Overflow-Listen der Gruppentabellen und der alten Text-Records gilt nun ein Slotformat:

- Pro Tabelle gibt es hier eine Overflow-Leafseite; `overflow_ref` ist ihr 0-basierter Seitenindex. Sind ihre 126 Slots voll, kommen weitere Seiten dazu (siehe „Referenz mit 1415 Tracks“).
- Die Seite beginnt bei Offset 8 mit einem Array von 129-Byte-Slots. Ein Slot enthält 1 Markerbyte (`0x75`) und bis zu 32 unaligned `uint32_le` Track-IDs.
- `overflow_meta` (32 Bit): niederes 16-Bit = 1-basierter Slotindex des Listenanfangs; hohes 16-Bit = kleinste Dreierpotenz (1, 3, 9, 27, 81) ≥ Anzahl benötigter Slots. Eine Liste, die mehr als 32 IDs enthält, läuft kontinuierlich über weitere Slots; der Marker `0x75` steht nur am Listenanfang.
- `0x66` an Offset 8 kennzeichnet weiterhin eine Seite ohne Overflow-Liste.

Beispiel `PBC_TBL`: Record `(616, 24, 0x1b000e, 1, 2, 1)` hat 614 Rest-IDs (20 Slots nötig), startet in Slot 14 und belegt 27 Slots (Kapazitätsklasse). Die IDs 1..616 werden korrekt gelesen. Die Regel für das hohe 16-Bit wurde an allen Overflow-Records von Gruppentabellen und Texttabellen geprüft.

### Referenz mit 1415 Tracks: große Gruppentabellen, mehrere Overflow-Seiten, Freilisten

Stand 2026-12-21, Engine Prime 1.6.1, Playlist `sapetest` mit 1415 kurzen MP3s (694 Künstler, 950 Alben, 1078 Ordner, Jahr/Tracknummer/Label bekannt). Seiten: `0.egi` 4, `1.egi` 737, `2.egi` 322, `3.egi` 39, `4.egi` 31.

**Gruppentabellen (`*_TBL`) mit mehr als 682 Records** bekommen wie die Texttabellen eine Wurzelseite; sie bleibt auf dem Katalogindex 25–40:

```text
Wurzel:  u32 0, u32 0, u32 tail_leaf_index, u32 count
         count × (u32 leaf_index, u32 last_value)      # alle Leaves außer dem letzten
Leaf:    u32 prev, u32 next, u32 0, u32 count, count × 24-Byte-Record
```

Eine volle Seite wird nach 545 Records (80 %) geteilt, das letzte Leaf fasst bis zu 682: `FNM_TBL` 545/545/325, `PTH_TBL` 545/533, `ALB_TBL` 545/405, `ART_TBL` 545/149. Hinter den Wurzeleinträgen stehen alte Records als Reste.

**Overflow über 126 Slots:** `ART_TBL` braucht 206 Slots und nutzt die feste Leafseite 15 (Slots 1–126) und Seite 233 (Slots 1–80). Das zweite `u32` im Leafkopf ist der Index der vorigen Seite (0 bei der festen). Auf der Systemseite stehen bei `0x08` der Index der letzten Leafseite und bei `0x0C` die Seitenzahl. `overflow_ref` im Record nennt die jeweilige Seite.

**Freilisten:** Ab `0x18` enthält die Systemseite je Größenklasse einen Listenkopf `(u32 Seite, u16 Slot, u16 Anzahl)` für freie Slotbereiche: 1, 2, 3–4, 5–8, 9–16, 17–32, 33–64, 65–128 Slots bei `0x18`, `0x20`, …, `0x50`. Belegt sind die Längen 1, 3, 5, 6, 8, 9, 24, 27, 30, 36, 46, 48, 64, 118 und 126. Am freien Bereich selbst steht `0x66`, dahinter der Verweis auf den nächsten Bereich derselben Klasse im gleichen Format (0 = Ende). SAPE bis 0.9.0 kannte nur `0x48`/`0x50` und lag bei 63, 64 und höchstens 32 freien Slots falsch.

**Felder:** `RYR` ist das Erscheinungsjahr + 1 (1 = unbekannt), `TRN` die Tracknummer + 1, beides an 1412 Tracks geprüft. `BTR` ist trotz verschiedener Bitraten (112/128/160 kbps) immer 1, also nicht die Bitrate.

**Vergleich mit dem Writer** bei gleicher Trackmenge: Inhalt und Seitenaufteilung aller 16 Gruppentabellen sind gleich. Abweichungen gibt es nur in drei Sortiertabellen: `Goran Bregović` und `Toño Rosario` stehen in `ART_SRT` (und `Toño Rosario` in `PTH_SRT`) etwas weiter hinten, als die Akzentregel von SAPE ergibt. In `FPT_SRT` fehlt bei Engine Prime der eine Pfad mit 290 Zeichen (der längste vorhandene hat 228); SAPE schreibt ihn.

**FLAC:** Engine Prime wandelt FLAC nicht um und nimmt es nicht in `DENONDJ2` auf. Ein Export mit 1343 FLACs ergab eine vollständige `Engine Library`, aber 0 Legacy-Tracks und eine leere `.dpl`.

### `3.egi`: Seitenketten und geteilte Blobs

`3.egi` hat 23 Seiten in 13 Ketten. Der 8-Byte-Kopf jeder Poolseite ist `[prev_page_index, next_page_index]` (0-basiert); die Daten beginnen bei Offset 8. Folgt man einem Blob über eine Seitengrenze, werden die ersten 8 Bytes der nächsten Seite übersprungen. Die Ketten sind:

| Pool | Seitenindizes (0-basiert) |
|---|---|
| `MSC_MST` | 1 → 16 → 20 |
| Titel | 2 → 19 |
| Memo | 3 |
| Is-file | 4 |
| Genres | 5 |
| Artists | 6 |
| Alben | 7 |
| Pfade | 8 → 15 → 21 |
| Kommentare | 9 → 17 |
| Keys | 10 |
| Dateinamen | 11 → 14 → 18 → 22 |
| Labels | 12 |
| Verwaltung/Extra | 13 |

Blobs dürfen also über Seitengrenzen geteilt sein: Der Pointer zeigt auf den `0x74`-Marker; reichen die 60 Nutzbytes nicht bis zum Seitenende, folgen die restlichen Bytes am Anfang der nächsten Kette-Seite nach deren 8-Byte-Kopf. Beispiele aus dem Export: `MSC_MST`-Track 256 beginnt auf Index 1 und endet auf Index 16; Track 512 beginnt auf Index 16 und endet auf Index 20; Titel 419 endet auf Index 19. Ein Reader, der die Datei linear liest, erhält an den Seitengrenzen falsche IDs; mit Kettenbehandlung stimmen alle 616 Datensätze.

Die Metadatenfelder der Mastertabellen bedeuten bei mehrseitigen Pools:

```text
Meta +0x78  belegte Bytes in der letzten Kette-Seite (auf 8 aufgerundet)
Meta +0x7C  Anzahl der Blobs
```

Beispiel `MSC_MST`: 616 Blobs, 3 Seiten, letzte Seite belegt 24 Byte Restkopf + 104×64 Byte = 6680 = `0x78`, `0x7C=616`. Bei einseitigen Pools war `0x78` in der 7-Track-Referenz scheinbar die Gesamtbelegung; tatsächlich war dort die einzige Seite auch die letzte.

### `4.egi`

`4.egi` mit 23 Seiten (Header-Typ `3`) tritt erstmalig im großen Export auf. Beobachtungen:

- Index 0 = Header; Indizes 1–22 = Datenseiten.
- Die Datenseiten haben einen Kopf mit fortlaufender 0-basierter Seitennummer, Zähl-/Verkettungswerten und mehreren 6-Byte-Einträgen `(uint16 key, uint32 value)`.
- Die `value`-Werte liegen im Bereich 1..616 und steigen innerhalb einer Seite (oft von Track-ID zu Track-ID), was auf eine Zuordnung zu Track-IDs hindeutet. Es gibt keine lesbaren Texte.
- Volle Seiten enthalten ca. 2726 Einträge; einige Seiten sind teilweise gefüllt.
- `4.egi` wird weder im Katalog noch von den Master-Pointertabellen referenziert und für die Rekonstruktion der 616 Tracks nicht benötigt. Es ist vermutlich ein zusätzlicher Such-/Postingindex; die genaue Semantik und die Verbindung zu den Ngram-Seiten in `1.egi`/`2.egi` sind noch offen.

### Reader-Validierung

Der Reader rekonstruiert aus dem großen Export alle 616 Tracks:

- `MSC_MST`-Feld 14 (Legacy-ID) stimmt für alle 616 Records mit der Pointer-ID überein, auch an den Seitengrenzen 256 und 512.
- Die Metadaten in `Engine Library/m.db` stimmen für alle 616 gemeinsamen Tracks mit `.egi` überein; es gibt lediglich zwei Leerraum-Unterschiede (Artist bei Track 8 mit führendem Leerzeichen im `m.db`, Genre bei Track 614 mit einem Leerzeichen im `m.db`), die auf Trimmen im Legacy-Export hindeuten.
- Die Titel-Sortierungen ergeben 587 Records/616 Treffer (`TTL_SRT`) bzw. 590 Records/616 Treffer (`TTL_UNQ_SRT`).
- Alle 616 `.mmp`-Dateien können gelesen werden.

## Verhalten bei inkrementellem und frischem Export

### Inkrementeller Main-Cue-Test

- Nur `p.db.quickCues` änderte sich logisch.
- Main Cue wurde auf ca. 30.1773 s gesetzt.
- Vorhandenes `.mmp` blieb bitidentisch.
- `.egi` schrieb zusätzliche Genre-/Sortier-Workspace-Seiten, ohne Cue-Daten zu enthalten.

### Inkrementeller Hot-Cue-Test

- Echter Hot Cue 1 erschien in `p.db.quickCues`.
- Vorhandenes `.mmp` blieb erneut bitidentisch.
- Keine Cue-Daten in `.egi`.

### Frischer Export mit lokalem Hot Cue

- Lokale Library und USB-`quickCues` waren identisch.
- `H1PT` wurde korrekt in `.mmp` geschrieben.
- Gegenüber der ursprünglichen `.mmp`-Datei änderten sich nur die vier Bytes des `H1PT`-Payloads.

Folgerung: Für einen zuverlässigen MCX8000-Export darf nicht auf das Aktualisierungsverhalten von Prime 1.6.1 vertraut werden. Ein eigener Writer sollte `.mmp` deterministisch aus dem aktuellen Performancezustand vollständig neu erzeugen.

## Externe Dokumentation

Öffentlich bestätigt ist nur der allgemeine Exportweg: Engine Prime führt für den MCX8000 eine einseitige Konvertierung in ein Legacy-Format durch.

- Engine Prime User Guide: <https://cdn.inmusicbrands.com/denondj/EnginePrime/EnginePrime-UserGuide-v1_3_4.pdf#page=15>
- Dokumentation des modernen Engine-Library-Formats und `quickCues`: <https://github.com/mixxxdj/mixxx/wiki/Engine%20Library%20format>

Für `.egi`, die internen Tabellennamen und das Seitenformat wurden keine belastbaren öffentlichen Spezifikationen gefunden.

## Nativer Writer: umgesetzte Regeln

Seit 0.6.0 schreibt `sape_mcx_export.py` eine komplette `DENONDJ2`-Bibliothek ohne Engine Prime; seit 0.6.3 kann er eine vorhandene Bibliothek um neue Tracks/Playlists ergänzen. Die statischen Formatseiten (Katalog, Master-Metadaten, 2.egi-Deskriptoren, `KEY_SCH`, Standard-Genrebaum, Info-Block) liegen komprimiert in `mcx_templates.py`; alle datenabhängigen Seiten, Blobs und Seitenketten werden erzeugt.

Belegte Erzeugungsregeln:

- `1.egi` hat 70 Basisseiten (0–69). Die dynamischen Sortier-Leafseiten beginnen bei Index 70. `0.egi+0x7C`/`0x88`/`0xAC` enthalten die höchsten Seitenindizes von `1.egi`/`2.egi`/`3.egi`.
- Property-Mastertexte (`ART_MST`, `ALB_MST`, `PTH_MST`, `CMM_MST`, `MSK_MST`, `FNM_MST`, `GNR_MST`, `LBL_MST`) enden mit vier Nullbytes (`UTF-16LE` + `\0\0\0\0`). `MSC_TITLE` enthält exakt die UTF-16-Bytes ohne Terminator. Blob-Records sind auf 8 Byte ausgerichtet; die Master-Metadatenfelder `+0x70/+0x74/+0x78/+0x7C` beschreiben letzte Seite, Seitenzahl, Belegung der letzten Seite und Blobanzahl.
- Die `*_SRT`-Sortierung ignoriert führende englische Artikel (`The`, `A`, `An`), führende und nachgestellte Leerzeichen, Groß-/Kleinschreibung und Akzente (NFD). Für die Gruppierung werden Artikel und Groß-/Kleinschreibung ebenfalls ignoriert, **nachgestellte Leerzeichen bleiben aber signifikant**; deshalb sind `Oasis` und `Oasis ` zwei `ART_SRT`-Records. `CMM_SRT` sortiert akzent- und groß-/kleinschreibungsunabhängig, aber ohne Artikel-/Leerzeichenbehandlung; `FPT_SRT` und alle `*_UNQ_SRT` werden roh (case-sensitiv) sortiert. Die Gruppierung der SRT-Tabellen verwendet denselben Artikel-/Case-Schlüssel, die der UNQ-Tabellen exakt.
- Für Eigenschaftstabellen werden die Master-IDs in Reihenfolge des ersten Auftretens der Tracks vergeben; `MSC_TITLE`, `MSC_MEMO` und `MSC_ISFILE` verwenden die Legacy-ID. Die Sortiertabellen referenzieren bei `ART/ALB/PTH/CMM/MSK/FNM/GNR/LBL` die Master-IDs, bei `TTL/TTB/FPT` die Track-IDs.
- Gruppentabellen sind nach Wert sortiert; IDs innerhalb einer Gruppe aufsteigend. `BPM_TBL` verwendet `round(BPM)+1`, `DRT_TBL` das EGI-Dauerfeld (`round(Sekunden)+1`), `DAD_TBL` das gepackte Datum. Overflow-Listen werden fortlaufend ab Slot 1 in 129-Byte-Slots mit Kapazitätsklassen 1/3/9/27/81 abgelegt; reicht eine Seite nicht, folgen weitere ab `2.egi`-Index 115. Die Systemseite führt den freien Rest jeder Seite in der Freiliste seiner Größenklasse.
- `3.egi` beginnt für die zwölf Masterpools auf den festen Seiten 1–12 und für die Playlist-Verwaltung auf Seite 13. Weitere Seiten werden ab 14 in Master-Reihenfolge, zuletzt für die Verwaltung, vergeben. Blob-Records werden auf 8 Byte gepaddet. Die Playlist-Verwaltung enthält je Playlist einen 12-Byte-Konstantblob; `1.egi` Index 66 verweist per Offset/8 darauf, Index 67 enthält die Metadaten. Die 2.egi-Info-Seiten werden derzeit statisch aus dem 7-Track-Referenzlayout übernommen.
- `sape_mcx_export.py` bildet SAPE-Analysewerte auf `.mmp` ab: `grid_start_ms = erster_SAPE_Downbeat − 4 Perioden`, die `BEAT`-Liste beginnt am ersten Downbeat, `CUEB = round(BPM·10)`, `CUEP = round(Cue·900)`, `WAVE` ist der Mittelwert der drei SAPE-Bänder, `WVCL` die kanalweise Anordnung der SAPE-Übersicht. Hot Cues bleiben `-1`. Ohne frische Analyse wird bei vorhandenem Tag-BPM ein Grid ab 0 erzeugt; ohne BPM wird keine `.mmp` geschrieben.
- Dateinamen werden aus dem Quell-Basisnamen gebildet; Ordner werden nach den Regeln aus den Referenzen bereinigt (Bucket aus dem ersten Zeichen des Künstlers bzw. `#etc`, `Unknown`/`Unknown Album`, `.`/`:`/`/`/`\` usw. → `_`, Leerzeichen am Ordnerende → `_`). Kollisionen erhalten ` (n)`; die Legacy-IDs werden nach relativen Pfaden vergeben.
- Beim Ergänzen einer vorhandenen Bibliothek werden die alten Tracks aus dem Ziel gelesen und mit ihren bestehenden Dateien/Pfaden und Metadaten (u. a. `PBC`, `RYR`, Tracknummer, `BTR`, Label, Datum, Dauer, Kommentar, Memo/ISFILE) übernommen. Neue Tracks erhalten nur freie Dateinamen; vorhandene Dateien werden weder überschrieben noch umbenannt. „Bereits vorhanden“ wird über normalisierte Titel/Künstler/Album/Dauer erkannt (bei fehlendem Titel über Dateiname/Dauer). Bestehende Playlists bleiben; gleichnamige ausgewählte Playlists werden mit ihren neuen Track-IDs vereinigt. Die EGI- und Playlist-Metadaten werden für die Gesamtmenge neu geschrieben, Audio- und `.mmp`-Dateien bestehender Tracks bleiben unangetastet. Der bisherige EGI-Metadatensatz wird nicht aufbewahrt; ein vorhandener Ngram-Suchindex/`4.egi` bleibt daher nicht erhalten. Neue Dateien werden zuerst in einem temporären Ordner auf dem Ziel gestaged und danach in die bestehende `DENONDJ2`-Struktur verschoben; erst dann werden `egiWork` und `.PLAYLIST` ausgetauscht.
- Der Ngram-Suchindex (`1.egi` Index 64) bleibt leer (Wurzel ohne Einträge, zwei leere Leaves); `4.egi` wird nicht geschrieben. Der 2.egi-Info-Block ist noch der statische Referenzblock. Label, Erscheinungsjahr, Tracknummer und Datei-Kommentar werden noch nicht aus SAPE-Tags/Audiodateien gefüllt; der Kommentar kommt aus SAPE-Notizen.

Der Writer validiert sich selbst über den Reader und zusätzlich gegen den 616-Track-Referenzexport: Bei gleicher Trackmenge stimmen die erzeugten Mastertexte/IDs, die meisten Gruppentabellen und alle Texttabellen semantisch mit Engine Prime überein (bei TTB_SRT weichen nur die Overflow-Slotpositionen ab, die IDs sind gleich). Die 3.egi-Seitenzahlen und die Master-Metadaten `+0x74/+0x78/+0x7C` stimmen mit der Referenz überein, sobald dieselben Tags vorliegen.

## Umsetzung im Projekt

`mcx8000.py` setzt den gesicherten Stand um:

- `.dpl` lesen und schreiben, inklusive CRC-32/MPEG-2; der 7-Track-Playlist-Roundtrip ist bytegenau.
- `.mmp` lesen und schreiben (CUEP, H1PT–H8PT, CUEB, WAVE, BEAT, BGPF mit Sonderlänge, WVCL, SSID). Die Writer reproduzieren alle sieben Referenz-MMPs bytegenau, wenn die Performance-Werte vorgegeben werden.
- `.egi` lesen: Katalog in `0.egi`, Master-Pointertabellen, mehrseitige Blobketten in `3.egi`, die 16 `*_TBL`-Gruppen, Texttabellen mit Wurzel-/Leafketten, Overflow-Slots über `2.egi`. Der Reader rekonstruiert alle sieben Tracks des kleinen und alle 616 Tracks des großen Exports (inklusive der Blobgrenzen 256, 419, 512); optional wird die Seitenzahl von `4.egi` mitgelesen.
- Leser-CLI: `.venv/bin/python mcx8000.py /Volumes/MCX8000TEST` (oder `--json`).
- `sape_mcx_export.py`: nativer Writer für `0.egi`–`3.egi`, `.dpl`, `.mmp`, Audio-Kopieren/-Konvertieren, das Ergänzen bestehender Bibliotheken und die sichere Ersetzung von `DENONDJ2`. `mcx_templates.py` enthält die statischen Formatseiten.
- `sape_gui.py`: Exportdialog mit Modus „MCX8000 nativ“, standardmäßigem Ergänzen bestehender Bibliotheken und explizitem Ersetzen; Stick-Ansicht (`StickDialog`) mit Playlists, Tracks, BPM, Dauer, Cue/Hot-Cues und Suche sowie einem Datei-Reiter für alle Dateien des Laufwerks (Filter „Alle Dateien“/„Nur Audio“, Suche, Pfad/Größe/Änderungsdatum, „Im Finder zeigen“, „Auf Rechner kopieren“ für Auswahl/alle sichtbaren/alle Audio-Dateien mit Fortschritt und Abbruch).
- `sape_filecopy.py`: reiner Dateikopierer (Ordnerstruktur oder flach, Überspringen/Überschreiben, byteweiser Fortschritt, Abbruch), von einem QThread im GUI verwendet.
- Beim Ersetzen einer vorhandenen `DENONDJ2`-Bibliothek wird die alte Bibliothek in den Papierkorb des Laufwerks verschoben (macOS: `.Trashes/<uid>` bzw. `~/.Trash`); das ersetzt das langsame rekursive Löschen auf dem USB-Stick. Kein Papierkorb verfügbar? Dann bleibt der alte Baum als versteckter Backup-Ordner liegen.
- Tests: `tests/test_mcx8000.py`, `tests/test_mcx_native.py`, `tests/test_gui.py`; die Referenztests laufen mit `SAPE_MCX_REF=...` (7-Track-Export) und `SAPE_MCX_REF_BIG=...` (616-Track-Export).

`MCX8000Exporter.available` ist jetzt `True`. Der native Kern-Export samt Ergänzen/Ersetzen und Stick-Ansicht ist eingebaut. Bewusst noch nicht enthalten sind der Ngram-Suchindex, `4.egi`, die Übernahme von Label/Jahr/Tracknummer aus Audiotags für neue Tracks, die exakte Erzeugung der 2.egi-Such-/Info-Seiten sowie die Fortsetzung von Tabellen über die belegten Kapazitäten hinaus. Die Ausgabe wurde noch nicht auf einem echten MCX8000 verifiziert.

## Erster Gerätetest mit SAPE-Export (2026-12-16)

Stick `MCX8000SAPE` (FAT32), SAPE 0.6.3, 4 WAV-Tracks in zwei Playlists (`prisma`, `test2`).

- Der MCX8000 erkennt Stick, Tracks und Playlists.
- Die Wellenform ist beim Laden nicht fertig, sondern entsteht erst beim Abspielen. Laut Engine-DJ-Forum ist das das Verhalten bei Tracks, die das Gerät für nicht analysiert hält.
- Der Export ließ sich bytegenau nachbauen (`0.egi`, alle `.mmp`, `.dpl` identisch). Damit sind die Änderungen des Geräts eindeutig:
  - `3.egi`, `MSC_MST` von „Wie?“: Feld 7 (`PBC`) 1 → 2. `PBC` ist damit der Wiedergabezähler. Dazu passend in `1.egi` die `PBC_TBL`-Gruppen und in `2.egi` ein Zähler.
  - Neu: `DENONDJ2/.HISTORY/History.dpl` (12 Bytes: `01 00 00 00 01 00 00 00 02 00 00 00`).
  - Neu: `.DDJMEMO/<stem>.mwv` neben der `.mmp` des geladenen Tracks. Gleiches `MEMO`-Containerformat, aber `root_length = Dateigröße − 8` (nicht − 16) und andere Records: `CUEP`, `H1ID..H8ID`, `H1PT..H8PT`, `CUEB` (hier 9000 bei 90 BPM, also BPM×100), `H1PB..H8PB`, `A1ID`, `B1ID`, `LPP1`, `LPP2`, `LP1B`, `PTCH`, `PRNG` (6), `KADJ`. Keine Wellenform. Vermutlich der Deck-Zustand (Cue, Hot Cues, Loops, Pitch), den das Gerät statt der `.mmp` beschreibt.
  - `.mmp`-Dateien und `0.egi` bleiben unverändert. Das Gerät schreibt keine eigene Analyse zurück.
- Kein Unterschied zu Engine Prime bei `memo`/`isfile`/`MEM_TBL` und bei der Record-Struktur der `.mmp`. Verbleibende Unterschiede zu Engine Prime: Audioformat WAV statt MP3, `WAVE` als Mittelwert statt einer angehobenen Kurve aus dem Bandmaximum (Prime: Korrelation 0,96 zum Maximum der drei `WVCL`-Bänder), `WVCL` auf 255 normiert (Prime: Mittel um 50), `CUEP` auf den ersten Ton statt 0.
- A/B-Test am Gerät (2026-12-16): „Wenn sie tanzt“ mit der Engine-Prime-`.mmp` von Avalon (1:1) und „Hurra die Welt geht unter“ mit SAPE-Analyse auf Prime-Pegel (`WVCL`-Bänder p99 174/90/33, `WAVE` über die aus den 7 Referenzen gemessene Kennlinie aus dem Bandmaximum). **Bei beiden entsteht die Wellenform weiterhin erst beim Abspielen.** Der Inhalt der `.mmp` ist damit nicht die Ursache. Das Gerät schrieb dabei nur `History.dpl` (Inhalt unverändert), keine `.mwv`, keine `PBC`-Änderung. Danach wurden die Original-`.mmp` wiederhergestellt.
- Offen: Ob der MCX8000 bei einem echten Engine-Prime-Export die Wellenform sofort zeigt. Gegenprobe: den 7-Track-Referenzexport bytegenau auf den Stick bringen (die 7 MP3s liegen lokal, per Dateigröße zugeordnet) und am Gerät laden. Weitere Kandidaten außerhalb der `.mmp`: WAV statt MP3, fehlendes `Engine Library`, leerer Ngram-Suchindex bzw. fehlendes `4.egi`.
- Hauptverdacht `Engine Library`: Im 7-Track-Referenzexport verweist `m.db`/`Track.path` auf die Audiodateien in `DENONDJ2` (`../DENONDJ2/DDJ_MUSIC/...`), und `p.db`/`PerformanceData` enthält pro Track `isAnalyzed`, `isRendered`, `beatData`, `quickCues`, `loops`, `overviewWaveFormData` und `highResolutionWaveFormData` (zusammen rund 1,2 MB bei 7 Tracks). Die `.mmp` enthält nur die Übersicht. SAPE schreibt keine `Engine Library`.
- Gegenprobe aufgebaut (2026-12-16): Referenzexport bytegenau auf `MCX8000SAPE` (`DENONDJ2` + `Engine Library`, alle 25 Dateien gegen das Inventar geprüft); der SAPE-Export liegt solange als `DENONDJ2-SAPE` daneben.
- Ergebnis Gegenprobe: **Beim Engine-Prime-Export ist die Wellenform sofort beim Laden da** (4 Tracks getestet, nach 1–2 Sekunden). Das Gerät schrieb dabei alle vier `.egi` neu, aber inhaltlich identisch; `Engine Library` und `.mmp` blieben unberührt, keine `.mwv`.
- Zweiter Test: derselbe Export ohne `Engine Library` (verschoben nach `_sape_test/`). **Wellenform weiterhin sofort da.** Die `Engine Library` ist für den MCX8000 nicht nötig; die Ursache liegt in `DENONDJ2`.
- Vergleich SAPE-Export vs. Engine Prime für dieselben 7 MP3s: SAPE-Länge in `BGPF.duration_ms` 0,2–0,7 s kürzer (Prime zählt bei MP3 länger), `CUEP` erster Ton statt 0, Beatgrid-Start verschieden, `MSC_MST`-Feld 11 ist bei Prime die **Tracknummer + 1** aus den Tags (SAPE schreibt 1), SAPE-Dateinamen behalten die Quell-Tracknummer („07 …“).
- Dritter Test (aufgebaut): SAPE-Export auf dem Stick mit drei Playlists: `1 MP3 SAPE` (SAPE-`.egi` + SAPE-`.mmp` + MP3), `2 MP3 Prime-Analyse` (SAPE-`.egi` + Engine-Prime-`.mmp` derselben Audiodatei + MP3), `3 WAV SAPE` (SAPE-`.egi` + SAPE-`.mmp` + WAV). Engine-Prime-Export geparkt als `DENONDJ2-PRIME`.
- Ergebnis dritter Test: `1 MP3 SAPE` **sofort da**, `2 MP3 Prime-Analyse` **sofort da**, `3 WAV SAPE` **erst beim Abspielen**. Ursache ist also das Audioformat: Bei WAV zeichnet der MCX8000 die Wellenform live, auch wenn `.egi` und `.mmp` stimmen. SAPE-`.egi` und SAPE-`.mmp` reichen bei MP3 aus; der Unterschied der `.mmp`-Kurven zu Engine Prime spielt keine Rolle.
- Konsequenz (SAPE 0.6.4): Der Export kopiert MP3 und AAC (44.1 kHz, Stereo) unverändert und kodiert alles andere, auch WAV/AIFF, in MP3 320 kbps CBR, 44.1 kHz, Stereo (FFmpeg/libmp3lame, `-compression_level 2`). Der Info-Header trägt den LAME-Teil mit Encoder-Delay 576 und Padding; als Encoder-Kennung steht `LAME3.100` (FFmpeg schriebe `Lavc…`), wie bei den Referenz-MP3s (`LAME3.99r`, Delay 576; „Avalon“ hat gar keinen Info-Header). FFmpeg dekodiert die Export-MP3 samplegenau gleich lang wie die Quelle, Versatz 0 (geprüft mit Rauschen und den 4 FLACs der Bibliothek), damit bleiben Beatgrid und Cues aus der Quellanalyse gültig. Tags: Titel, Künstler, Album, Genre aus SAPE, ID3v2.4 wie bei den meisten Referenzen.
- Vierter Test (2026-12-16): Der MP3-Export aus SAPE 0.6.4 zeigt die Wellenform sofort. Danach ein Engine-Prime-Export mit zwei WAVs (Space Frog, 16/44.1, mit `LIST/INFO`-Chunk, unverändert kopiert): **Wellenform sofort da.** WAV geht also, der Fehler lag bei SAPE.
- **Ursache: Engine Prime schreibt die Analyse einer WAV nach `.DDJMEMO/<stem>.mwv`, nicht nach `<stem>.mmp`.** Inhalt und Record-Reihenfolge sind dieselben wie bei der `.mmp` (`CUEP`, `H1PT..H8PT`, `CUEB` = BPM×10, `WAVE` 1024, `BEAT`, `BGPF`, `WVCL` 3072, `SSID`; `root_length = Größe − 16`). Die Endung steht nicht als Text im Engine-Prime-Binary, sie wird aus der Audioendung gebildet; belegt sind nur `.mp3 → .mmp` und `.wav → .mwv`. Der MCX8000 liest nur den passenden Namen: Bei der SAPE-WAV mit `.mmp` hat er die Wellenform live gezeichnet und eine eigene `.mwv` angelegt (416 Byte, nur Deck-Zustand, `root_length = Größe − 8`). Die `.mwv` aus dem Prime-Export hat er nach dem Abspielen neu geschrieben, mit Deck-Zustand vorn (`H1ID..`, `A1ID`, `B1ID`, Loops, `PTCH`, `PRNG`, `KADJ`) und den Analyse-Records dahinter, `root_length = Größe − 4`. Die früher als „Gerätedatei“ gedeutete `.mwv` ist also die normale Memo-Datei einer WAV.
- Die `.egi`-Einträge der Prime-WAVs unterscheiden sich nicht von denen für MP3 (`btr` 1, Feld 11 = 1 ohne Tracknummer, `memo`/`isfile` 1).
- Konsequenz (SAPE 0.6.5): Der Writer benennt die Memo-Datei nach dem Audioformat (`mcx8000.memo_path`: MP3 → `.mmp`, WAV → `.mwv`, sonst vorerst `.mmp`); der Reader liest beide und akzeptiert die Gerätevarianten (`root_length` Größe − 8 bzw. − 4). Export: WAV 16/24 bit mit 44.1 kHz Stereo und MP3 mit 44.1 kHz Stereo werden unverändert kopiert; verlustfreie Quellen (FLAC, ALAC, AIFF, WAV in anderen Formaten) werden zur einfachen WAV 16/44.1 (bei 16/44.1 bit-identisch), verlustbehaftete (OGG, Opus, WMA, MP3/AAC außerhalb der Spezifikation) zu MP3 320. AIFF wird zu WAV, weil der Memo-Name für AIFF unbekannt ist.
- Offen: Memo-Namen für AIFF und AAC/M4A (Test: je eine Datei mit Engine Prime exportieren und die Endung in `.DDJMEMO` ablesen). AAC wird bis dahin unverändert kopiert, mit `.mmp`.

## Nächste Analyseschritte

Erledigt:

- Zuordnung der Tabellen in `1.egi` (25–40 sowie die Textseiten 41–61) zu den Katalogeinträgen.
- Zuordnung aller 115 Seiten von `2.egi` zu Blöcken und Descriptor-IDs; Overflow-Mechanismus auch für Sortiertabellen (`TTB_SRT`) bestätigt.
- Mehrseitige Texttabellen mit Wurzel-/Leafketten, Overflow-Slots, `3.egi`-Seitenketten und die neue `4.egi`-Datei analysiert.
- Reader für die Rekonstruktion aller Tracks, gegen den 7-Track- und den 616-Track-Export sowie `Engine Library/m.db` validiert.
- Nativer Writer für `0.egi`–`3.egi`, `.dpl`, `.mmp`, Audio und Playlists; mit dem Reader und dem 616-Track-Referenzexport validiert.
- Ergänzen bestehender Bibliotheken mit Erhalt von Audio, `.mmp`, Metadaten und Playlists; gegen den 7-Track-Engine-Prime-Export und den 616-Track-Referenzexport getestet.
- Exportmodus und Stick-/Playlist-Ansicht in der App.

Offen:

1. Die Bedeutung von `4.egi` und die Struktur des Ngram-Suchindex (`1.egi` Index 64 mit 277 Leaves, Info-Leafseiten in `2.egi`) vollständig klären. Der Writer lässt den Suchindex derzeit leer und erzeugt `4.egi` nicht; offen ist, ob der MCX8000 die Indizes für Suche/Browsing zwingend braucht.
2. Den nativen Export auf einem echten MCX8000 prüfen: Wiedergabe, Beatgrid/Bar-Anzeige, Cue, Sortierbrowsing, Playlist-Reihenfolge und Verhalten mit leerem Suchindex/ohne `4.egi`. Dabei auch eine Bibliothek mit mehr als 682 Tracks prüfen.
3. Mehr als 2046 Pointer-Records je Mastertabelle (also Tracks) implementieren/testen; dafür fehlt eine Referenz, der Writer bricht dort kontrolliert ab.
4. Label, Erscheinungsjahr, Tracknummer und Datei-Kommentar aus Audiotags in SAPE übernehmen; derzeit werden Label/Jahr/Tracknummer neutral gehalten und der Kommentar mit SAPE-Notizen gefüllt.
5. Die statisch übernommenen 2.egi-Info-Seiten und den Standard-Genrebaum (`GNR_UNQ_USR_SRT`) durch passend erzeugte Daten ersetzen oder belegen, dass die Engine sie nicht auswertet.
6. Die fünf Tracks klären, die nur in `Engine Library/Music` liegen und im Legacy-Export fehlen.
7. Die noch unsicheren `MSC_MST`-Felder (PBC, BTR) und die Bedeutung von `0.egi`-Feldern wie `0x58` durch gezielte Metadatenänderungen isolieren.
8. Gespeicherte Loops: Engine Prime schreibt in die `.mmp`/`.mwv` keine Loops. Das Gerät legt in seiner eigenen Memo-Datei Deck-Zustand ab, darunter `A1ID`, `B1ID`, `LPP1`, `LPP2`, `LP1B`. Gesehen (16.12.2026, „Wir sind Helden – Von hier an blind.mwv“, kein Loop gesetzt): `A1ID = B1ID = 3`, `LPP1 = LPP2 = LP1B = 0`, `PTCH = 0xfffffdbb`, `PRNG = 100`, `KADJ = 0`. Vermutung: `LPP1`/`LPP2` = Loop-Anfang/-Ende in 900-Hz-Ticks, `LP1B` = aktiv bzw. Beats. Klären: am Gerät einen 4-Beat-Loop setzen, Stick lesen, dann einen zweiten mit anderer Länge. Erst dann schreibt SAPE seine Loops (Tabelle `loops`, ein Loop pro Track) auf den Stick.

Seit SAPE 0.8.0 geht ein von Hand gesetzter Main Cue (`tracks.cue`, NULL = automatischer Cue der Analyse) als `CUEP = round(Cue·900)` auf den Stick.
