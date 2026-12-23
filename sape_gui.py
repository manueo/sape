"""SAPE main window (Qt): library, playlists, analysis, player, export."""
import json, os, re, shutil, sqlite3, subprocess, sys, threading
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QEvent, QFileSystemWatcher, QItemSelectionModel, QPoint, QProcess, QSettings, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QCursor, QFont, QIcon, QKeySequence, QShortcut
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QAbstractItemDelegate, QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QFrame, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
                               QListWidget, QListWidgetItem, QPlainTextEdit, QProgressBar, QProgressDialog, QPushButton, QSlider, QSpinBox,
                               QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QTextBrowser, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

import sape_analysis as an
import sape_core as c
import mcx8000 as mcx
import sape_filecopy as fc
import sape_mcx_export
import sape_backup as sbk
import sape_theme
from sape_theme import C
from sape_widgets import (COL, COLUMNS, INLINE, TRACK_ROLE, DetailWave, ElideMiddleDelegate, EnergyDelegate, InlineDelegate, KeyDelegate,
                          HOT_COLORS, LOOP_COLOR, NavTree, OverviewWave, TrackModel, TrackProxy, TrackTable, bpm_text, fmt_time, size_text, tag_list)

from sape_deck import Deck
from sape_version import VERSION
AUDIO_FILTER = 'Audio (' + ' '.join('*' + e for e in sorted(c.EXTS)) + ')'
VIEWS = [('all', '▤  Alle Tracks'), ('recent', '◷  Neu hinzugefügt'), ('unsorted', '◌  Nicht einsortiert'),
         ('unanalyzed', '⌁  Nicht analysiert'), ('missing', '⚠  Fehlende Dateien')]


def resource(rel):
    base = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))
    return str(base / rel)

def changelog_text():
    try: return Path(resource('CHANGELOG.md')).read_text(encoding='utf-8')
    except OSError: return f'# Änderungen in SAPE\n\nDie Änderungsliste fehlt in dieser Installation. Version: {VERSION}'

def _version_key(text):
    return tuple(int(x) for x in re.findall(r'\d+', text or '')[:3]) or (0,)

class ClickLabel(QLabel):
    clicked = Signal()
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton: self.clicked.emit()
        super().mousePressEvent(e)

class ChangelogDialog(QDialog):
    """CHANGELOG.md, newest version on top."""
    def __init__(self, parent=None, updated_from=None):
        super().__init__(parent)
        self.setWindowTitle(f'Änderungen in SAPE {VERSION}')
        self.resize(720, 640)
        v = QVBoxLayout(self)
        if updated_from is not None:
            note = f'SAPE wurde von {updated_from} auf {VERSION} aktualisiert.' if updated_from else f'SAPE {VERSION} ist installiert.'
            v.addWidget(QLabel(note + ' Das hat sich geändert:', wordWrap=True))
        self.text = QTextBrowser(); self.text.setOpenExternalLinks(True)
        self.text.setMarkdown(changelog_text())
        v.addWidget(self.text, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close); bb.rejected.connect(self.reject); v.addWidget(bb)
        bb.button(QDialogButtonBox.StandardButton.Close).setText('Schließen')

def long_time(sec):
    sec = int(sec or 0)
    h, r = divmod(sec, 3600)
    return f'{h}:{r // 60:02d}:{r % 60:02d}' if h else f'{r // 60}:{r % 60:02d}'

def reveal(path):
    if sys.platform == 'darwin': subprocess.Popen(['/usr/bin/open', '-R', path])
    else: subprocess.Popen(['xdg-open', str(Path(path).parent)])


class Job(QThread):
    """Runs fn(db, progress, stop) on its own SQLite connection."""
    progressed = Signal(int, int)
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, dbpath, label, fn, on_done):
        super().__init__()
        self.dbpath, self.label, self.fn, self.on_done = dbpath, label, fn, on_done
        self.stop = threading.Event()

    def run(self):
        db = c.connect(self.dbpath)
        try: self.succeeded.emit(self.fn(db, lambda d, n: self.progressed.emit(d, n), self.stop))
        except Exception as e: self.failed.emit(str(e))
        finally: db.close()


class FileCopyThread(QThread):
    """Copies stick files in the background with byte-level progress."""
    progressed = Signal(int, int, str)
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, records, target, source_root, preserve, overwrite, parent=None):
        super().__init__(parent)
        self.records, self.target, self.source_root = records, target, source_root
        self.preserve, self.overwrite = preserve, overwrite
        self.stop_event = threading.Event()

    def run(self):
        try:
            result = fc.copy_files(
                self.records, self.target, self.source_root,
                preserve_structure=self.preserve, overwrite=self.overwrite,
                progress=lambda done, total, rel: self.progressed.emit(done, total, rel),
                stop=self.stop_event)
            self.succeeded.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


# ---------- dialogs ----------

class TrackDialog(QDialog):
    def __init__(self, parent, t, db):
        super().__init__(parent)
        self.t, self.db = t, db
        self.setWindowTitle('Track bearbeiten'); self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        hint = QLabel('Änderungen bleiben in der SAPE-Bibliothek. Die Originaldatei wird nicht verändert.'); hint.setProperty('role', 'hint'); hint.setWordWrap(True)
        lay.addWidget(hint)
        form = QFormLayout(); lay.addLayout(form)
        self.fields = {}
        for k, label in (('title', 'Titel'), ('artist', 'Künstler'), ('album', 'Album'), ('genre', 'Genre'), ('bpm', 'BPM'), ('musical_key', 'Tonart'), ('tags', 'Tags')):
            e = QLineEdit('' if t[k] is None else str(t[k])); form.addRow(label, e); self.fields[k] = e
        self.fields['musical_key'].setPlaceholderText('z. B. Am, F#m oder 8A')
        self.energy = QSpinBox(); self.energy.setRange(0, 5); self.energy.setValue(t['energy']); form.addRow('Energy (0–5)', self.energy)
        self.notes = QPlainTextEdit(t['notes'] or ''); self.notes.setFixedHeight(70); form.addRow('Notizen', self.notes)
        path = QLabel(t['path']); path.setProperty('role', 'hint'); path.setWordWrap(True); path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow('Datei', path)
        self.error = QLabel(); self.error.setProperty('role', 'error'); lay.addWidget(self.error)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.save); bb.rejected.connect(self.reject); lay.addWidget(bb)

    def save(self):
        vals = {k: e.text().strip() for k, e in self.fields.items()}
        vals['energy'] = self.energy.value(); vals['notes'] = self.notes.toPlainText()
        try: c.edit_track(self.db, self.t['id'], vals)
        except ValueError as e: self.error.setText(str(e)); return
        self.accept()


class PlaylistDialog(QDialog):
    """New playlist / smart playlist, or edit a smart playlist's rules."""
    def __init__(self, parent, playlists, smart=False, parent_id=None, edit=None):
        super().__init__(parent)
        self.setWindowTitle('Smart-Playlist' if smart or (edit and edit['smart']) else 'Playlist erstellen'); self.setMinimumWidth(420)
        lay = QVBoxLayout(self); form = QFormLayout(); lay.addLayout(form)
        self.name = QLineEdit(edit['name'] if edit else ''); form.addRow('Name', self.name)
        self.parent_box = QComboBox(); self.parent_box.addItem('Keine', None)
        for p in playlists:
            if not p['smart'] and (not edit or p['id'] != edit['id']): self.parent_box.addItem(p.get('path', p['name']), p['id'])
        if parent_id: self.parent_box.setCurrentIndex(max(0, self.parent_box.findData(parent_id)))
        if not edit: form.addRow('Übergeordnet', self.parent_box)
        self.smart = QCheckBox('Smart-Playlist (füllt sich nach Regeln)'); self.smart.setChecked(bool(smart or (edit and edit['smart'])))
        self.smart.setEnabled(not edit); form.addRow('', self.smart)
        self.rules = QWidget(); rf = QFormLayout(self.rules); rf.setContentsMargins(0, 0, 0, 0)
        r = json.loads(edit['smart']) if edit and edit['smart'] else {}
        self.bpm_min, self.bpm_max = QLineEdit(str(r.get('bpm_min') or '')), QLineEdit(str(r.get('bpm_max') or ''))
        bpm = QHBoxLayout(); bpm.addWidget(self.bpm_min); bpm.addWidget(QLabel('bis')); bpm.addWidget(self.bpm_max); rf.addRow('BPM', bpm)
        self.energy = QSpinBox(); self.energy.setRange(0, 5); self.energy.setSpecialValueText('egal'); self.energy.setValue(int(r.get('energy_min') or 0)); rf.addRow('Energy ab', self.energy)
        self.genre, self.tags, self.key = QLineEdit(r.get('genre', '')), QLineEdit(r.get('tags', '')), QLineEdit(r.get('musical_key', ''))
        self.key.setPlaceholderText('Am oder 8A'); rf.addRow('Genre enthält', self.genre); rf.addRow('Tags enthalten', self.tags); rf.addRow('Tonart', self.key)
        lay.addWidget(self.rules); self.rules.setVisible(self.smart.isChecked()); self.smart.toggled.connect(self.rules.setVisible)
        self.error = QLabel(); self.error.setProperty('role', 'error'); lay.addWidget(self.error)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.check); bb.rejected.connect(self.reject); lay.addWidget(bb)

    def check(self):
        if not self.name.text().strip(): self.error.setText('Name fehlt.'); return
        for e in (self.bpm_min, self.bpm_max):
            try: e.text().strip() and float(e.text().replace(',', '.'))
            except ValueError: self.error.setText('BPM bitte als Zahl.'); return
        self.accept()

    def values(self):
        rules = None
        if self.smart.isChecked():
            rules = {'bpm_min': self.bpm_min.text().replace(',', '.').strip(), 'bpm_max': self.bpm_max.text().replace(',', '.').strip(),
                     'energy_min': self.energy.value() or '', 'genre': self.genre.text().strip(), 'tags': self.tags.text().strip(),
                     'musical_key': self.key.text().strip()}
        return self.name.text().strip(), self.parent_box.currentData(), rules


class FolderPlaylistsDialog(QDialog):
    """Playlists that mirror a folder on disk: the folder becomes a playlist, its subfolders sub-playlists."""
    def __init__(self, parent, tracks, start):
        super().__init__(parent)
        self.tracks = tracks
        self.setWindowTitle('Playlists aus Ordnern anlegen'); self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        intro = QLabel('Der gewählte Ordner wird eine Playlist, seine Unterordner werden Unterplaylists, z. B. '
                       '„Music › Techno › Raw“. Jeder Track der Bibliothek, der darin liegt, kommt in die Playlist seines '
                       'Ordners. Vorhandene Playlists gleichen Namens werden weiterverwendet, nichts wird doppelt angelegt.')
        intro.setWordWrap(True); lay.addWidget(intro)
        form = QFormLayout(); lay.addLayout(form)
        row = QHBoxLayout(); self.folder = QLineEdit(str(start)); pick = QPushButton('Wählen …'); pick.clicked.connect(self.pick)
        row.addWidget(self.folder, 1); row.addWidget(pick); form.addRow('Ordner', row)
        self.depth = QSpinBox(); self.depth.setRange(0, 4); self.depth.setValue(1)
        self.depth.setToolTip('0 = nur eine Playlist für den ganzen Ordner\n1 = jeder Unterordner wird eine Unterplaylist\n2 = auch deren Unterordner …')
        form.addRow('Ebenen', self.depth)
        self.preview = QLabel(); self.preview.setWordWrap(True); self.preview.setProperty('role', 'hint'); lay.addWidget(self.preview)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = bb.button(QDialogButtonBox.StandardButton.Ok); self.ok.setText('Anlegen')
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); lay.addWidget(bb)
        self.folder.textChanged.connect(self.update_preview); self.depth.valueChanged.connect(self.update_preview)
        self.update_preview()

    def pick(self):
        d = QFileDialog.getExistingDirectory(self, 'Ordner wählen', self.folder.text())
        if d: self.folder.setText(d)

    def update_preview(self):
        root = Path(self.folder.text()).expanduser().resolve()   # like the library: /var → /private/var
        inside = []
        for t in self.tracks:
            try: inside.append(Path(t['path']).resolve().relative_to(root))
            except (ValueError, OSError): pass
        depth = self.depth.value()
        groups = {}
        for rel in inside:
            key = ' › '.join((root.name,) + rel.parent.parts[:depth])
            groups[key] = groups.get(key, 0) + 1
        self.ok.setEnabled(root.is_dir() and bool(inside))
        if not root.is_dir(): self.preview.setText('Ordner nicht gefunden.'); return
        if not inside: self.preview.setText('In diesem Ordner liegen keine Tracks der Bibliothek.'); return
        names = sorted(groups, key=str.casefold)
        lines = [f'{n}  ({groups[n]})' for n in names[:12]] + ([f'… und {len(names) - 12} weitere'] if len(names) > 12 else [])
        self.preview.setText(f'{len(inside)} Tracks → {len(names)} Playlist(s) mit Tracks:\n' + '\n'.join(lines))

    def values(self): return Path(self.folder.text()).expanduser(), self.depth.value()


class AnalysisDialog(QDialog):
    def __init__(self, parent, count, settings):
        super().__init__(parent)
        self.setWindowTitle('Audioanalyse'); self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        t = QLabel(f'{count} Track(s): Tempo und Beatgrid, Tonart (Camelot), Lautheit (LUFS), 3-Band-Waveform und Cue-Punkt – '
                   'wie Engine Prime, aber lokal. Vorhandene BPM-/Key-Werte werden ersetzt.')
        t.setWordWrap(True); lay.addWidget(t)
        form = QFormLayout(); lay.addLayout(form)
        self.range = QComboBox()
        for k in an.BPM_RANGES: self.range.addItem('Automatisch (60–200)' if k == 'auto' else f'{k} BPM', k)
        self.range.setCurrentIndex(max(0, self.range.findData(settings.value('analysis/range', 'auto'))))
        form.addRow('BPM-Bereich', self.range)
        h = QLabel('Bei Halb-/Doppeltempo anpassen, z. B. 88–175 für Drum & Bass.'); h.setProperty('role', 'hint'); form.addRow('', h)
        self.only = QCheckBox('Nur Tracks ohne aktuelle Analyse'); lay.addWidget(self.only)
        self.auto = QCheckBox('Neue Tracks nach dem Import automatisch analysieren'); self.auto.setChecked(settings.value('analysis/auto', True, bool)); lay.addWidget(self.auto)
        bb = QDialogButtonBox(); bb.addButton('Analyse starten', QDialogButtonBox.ButtonRole.AcceptRole); bb.addButton(QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); lay.addWidget(bb)


class ExportDialog(QDialog):
    def __init__(self, parent, db, playlists, volumes, target='', preselect=(), mode='portable', replace=False):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle('Export / USB synchronisieren'); self.setMinimumSize(700, 560)
        lay = QVBoxLayout(self)
        self.mode = QComboBox()
        self.mode.addItem('Portabler Export (SAPE_EXPORT · M3U8)', 'portable')
        self.mode.addItem('MCX8000 nativ (DENONDJ2 · Playlists auf dem Gerät)', 'native')
        self.mode.setCurrentIndex(max(0, self.mode.findData(mode)))
        lay.addWidget(self.mode)
        self.notice = QLabel(); self.notice.setProperty('role', 'notice'); self.notice.setWordWrap(True); lay.addWidget(self.notice)
        form = QFormLayout(); lay.addLayout(form)
        row = QHBoxLayout(); self.target = QLineEdit(target); self.target.setPlaceholderText('/Volumes/USB-STICK')
        pick = QPushButton('Auswählen…'); pick.clicked.connect(self.pick); row.addWidget(self.target); row.addWidget(pick)
        form.addRow('Ziel / USB-Wurzel', row)
        if volumes:
            self.vol = QComboBox(); self.vol.addItem('– Laufwerk wählen –', '')
            for v in volumes: self.vol.addItem(f"{v['name']} · {size_text(v['free'])} frei", v['path'])
            self.vol.currentIndexChanged.connect(lambda: self.vol.currentData() and self.target.setText(self.vol.currentData()))
            form.addRow('Laufwerk', self.vol)
        self.tree = QTreeWidget(); self.tree.setObjectName('checklist'); self.tree.setHeaderHidden(True); self.tree.setColumnCount(2)
        fill_check_tree(self.tree, playlists, preselect)
        hh = self.tree.header(); hh.setStretchLastSection(False)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch); hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed); hh.resizeSection(1, 250)
        head = QHBoxLayout(); head.addWidget(QLabel('Playlists')); head.addStretch(1)
        head.addWidget(QLabel('Sortierung')); self.sort_all = sort_override_box(db)
        self.sort_all.setToolTip('Reihenfolge der Tracks in den Playlists auf dem Ziel.\n'
                                 'Wie bei jeder Playlist eingestellt (rechts neben der Playlist, bleibt gespeichert;\n'
                                 '↳ = wie die übergeordnete Playlist), oder für diesen Export alle gleich.')
        head.addWidget(self.sort_all)
        logics = QPushButton('Sortierlogiken …'); logics.clicked.connect(self.edit_logics); head.addWidget(logics)
        lay.addLayout(head); lay.addWidget(self.tree, 1)
        self.fill_sorts()
        self.convert = QCheckBox('Für den MCX8000 konvertieren (verlustfrei → WAV 16 bit / 44.1 kHz, verlustbehaftet → MP3 320 kbps)')
        self.convert.setChecked(True); lay.addWidget(self.convert)
        self.existing_mode = QComboBox()
        self.existing_mode.addItem('Vorhandene Bibliothek ergänzen – neue Tracks/Playlists hinzufügen', 'merge')
        self.existing_mode.addItem('Vorhandene Bibliothek ersetzen – alte Bibliothek in den Papierkorb', 'replace')
        self.existing_mode.setCurrentIndex(max(0, self.existing_mode.findData('replace' if replace else 'merge')))
        lay.addWidget(self.existing_mode)
        self.plan = QLabel(); self.plan.setProperty('role', 'hint'); self.plan.setWordWrap(True); lay.addWidget(self.plan)
        bb = QDialogButtonBox(); self.go = bb.addButton('Synchronisieren', QDialogButtonBox.ButtonRole.AcceptRole); bb.addButton(QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.check); bb.rejected.connect(self.reject); lay.addWidget(bb)
        self.tree.itemChanged.connect(self.update_plan); self.convert.toggled.connect(self.update_plan)
        self.sort_all.currentIndexChanged.connect(self.sort_all_changed)
        self.target.textChanged.connect(self.update_plan); self.mode.currentIndexChanged.connect(self.mode_changed)
        self.existing_mode.currentIndexChanged.connect(self.update_plan)
        self.mode_changed()
        self.update_plan()

    def mode_changed(self):
        native = self.mode.currentData() == 'native'
        self.existing_mode.setVisible(native)
        self.notice.setText(
            'Nativer MCX8000-Export: schreibt DENONDJ2 mit egiWork/*.egi, .DDJMEMO/*.mmp bzw. *.mwv, .PLAYLIST/*.dpl '
            'und den Audiodateien. Sortierung, Playlists, BPM/Beatgrid, Cues und Wellenformdaten werden erzeugt; '
            'der Ngram-Suchindex und 4.egi folgen in einem späteren Schritt. Ein vorhandenes Engine Library bleibt unangetastet. '
            'Neue Tracks/Playlists werden zur vorhandenen Bibliothek hinzugefügt; beim Ersetzen wandert die alte in den Papierkorb. '
            'Beim Ergänzen wird die EGI-Metadatendatei neu geschrieben; ein vorhandener Suchindex bleibt nicht erhalten.'
            if native else
            'Portabler Export: Musik + M3U8-Playlists in SAPE_EXPORT. Unabhängig von Engine Prime und MCX8000-Datenbanken.')
        self.update_plan()

    def pick(self):
        d = QFileDialog.getExistingDirectory(self, 'Exportziel wählen', self.target.text() or '/Volumes')
        if d: self.target.setText(d)

    def ids(self): return checked_ids(self.tree)

    def sort_override(self):
        """None: each playlist as set for it; 0 or a logic id: all playlists of this export."""
        return override_value(self.sort_all)

    def fill_sorts(self):
        """A combo next to each playlist: its export order (kept with the playlist, sub-playlists inherit it)."""
        logics = c.sort_logics(self.db)
        for it in tree_items(self.tree):
            pid = it.data(0, TRACK_ROLE)
            row = self.db.execute('SELECT parent_id,export_sort FROM playlists WHERE id=?', (pid,)).fetchone()
            if not row: continue
            box = QComboBox(); box.setProperty('pid', pid)
            current = row['export_sort']
            if row['parent_id'] is not None:
                inherited = c.effective_sort(self.db, row['parent_id'])['name']
                box.addItem(f'↳ {inherited}', INHERIT)
                box.setItemData(0, f'Wie die übergeordnete Playlist: {inherited}', Qt.ItemDataRole.ToolTipRole)
                box.addItem(c.ORDER_NAME, 0)
            else:
                box.addItem(c.ORDER_NAME, INHERIT)
                if current == 0: current = None
            for lg in logics: box.addItem(lg['name'], lg['id'])
            box.setCurrentIndex(max(0, box.findData(INHERIT if current is None else current)))
            box.setEnabled(self.sort_override() is None)
            box.currentIndexChanged.connect(lambda _=0, b=box: self.sort_changed(b))
            self.tree.setItemWidget(it, 1, box)

    def sort_changed(self, box):
        value = box.currentData()
        c.set_export_sort(self.db, box.property('pid'), None if value == INHERIT else value)
        QTimer.singleShot(0, self.fill_sorts)          # "like the parent (…)" of the sub-playlists follows
        self.update_plan()

    def sort_all_changed(self):
        on = self.sort_override() is None
        for it in tree_items(self.tree):
            w = self.tree.itemWidget(it, 1)
            if w is not None: w.setEnabled(on)
        self.update_plan()

    def edit_logics(self):
        SortLogicsDialog(self, self.db, getattr(self.parent(), 'sample_tracks', lambda: [])()).exec()
        fill_override_box(self.sort_all, self.db); self.fill_sorts(); self.sort_all_changed()

    def update_plan(self):
        ids = self.ids()
        native = self.mode.currentData() == 'native'
        if not ids: self.plan.setText('Mindestens eine Playlist wählen.'); self.go.setEnabled(False); return
        try: picks, tracks, missing, warnings = c.export_plan(self.db, ids, self.convert.isChecked(), self.sort_override())
        except ValueError as e: self.plan.setText(str(e)); self.go.setEnabled(False); return
        txt = f"{len(tracks)} Tracks · {len(picks)} Playlists · {size_text(sum(t['bytes'] for t in tracks.values()))} Originaldaten"
        if warnings and self.convert.isChecked():
            n = c.conversion_counts(tracks)
            parts = [f"{n['wav']} → WAV 16 bit / 44.1 kHz" if n['wav'] else '', f"{n['mp3']} → MP3 320 kbps / 44.1 kHz" if n['mp3'] else '',
                     f"{n['copy']} unverändert" if n['copy'] else '']
            txt += '\nBeim Export: ' + ', '.join(x for x in parts if x) + '. Die Originale bleiben, wie sie sind.'
        elif warnings:
            live = sum(1 for t in tracks.values() if c.compatibility(t) == 'convert' and c.playable(t))
            if len(warnings) > live: txt += f"\n{len(warnings) - live} Track(s) werden unverändert kopiert und laufen am MCX8000 eventuell nicht."
            if live: txt += f"\n{live} AIFF-Track(s) werden unverändert kopiert; ob der MCX8000 ihre Wellenform fertig liest, ist ungetestet."
        if missing: txt += '\nFehlende Dateien: ' + ', '.join(missing[:6])
        if native:
            txt += '\nFormat: native MCX8000-Bibliothek (DENONDJ2).'
            target = Path(self.target.text().strip()).expanduser() if self.target.text().strip() else None
            if target and (target / 'DENONDJ2').exists():
                if self.existing_mode.currentData() == 'replace':
                    txt += '\nVorhandene DENONDJ2-Bibliothek wird ersetzt; die alte wandert in den Papierkorb.'
                else:
                    txt += '\nVorhandene DENONDJ2-Bibliothek wird ergänzt (neue Tracks/Playlists kommen dazu).'
        self.plan.setText(txt)
        self.go.setEnabled(bool(self.target.text().strip()) and not missing)

    def check(self):
        target = Path(self.target.text().strip()).expanduser()
        if not target.is_dir(): QMessageBox.warning(self, 'Export', 'Zielordner existiert nicht.'); return
        self.accept()


class StickCopyDialog(QDialog):
    """Choose a scope and destination for copying files off the stick."""

    def __init__(self, parent, source_root, scopes, target):
        super().__init__(parent)
        self.setWindowTitle('Dateien auf Rechner kopieren'); self.setMinimumWidth(650)
        self.source_root = Path(source_root).expanduser().resolve()
        self.scopes = scopes
        lay = QVBoxLayout(self)
        intro = QLabel('Dateien vom Stick auf den Rechner kopieren. Die Quelldateien bleiben auf dem Stick.')
        intro.setProperty('role', 'notice'); intro.setWordWrap(True); lay.addWidget(intro)
        form = QFormLayout(); lay.addLayout(form)
        self.scope = QComboBox()
        for label, records in scopes:
            total = sum(int(record.get('size') or 0) for record in records)
            self.scope.addItem(f'{label} ({len(records)} Dateien · {self._size(total)})')
        form.addRow('Umfang', self.scope)
        row = QHBoxLayout(); self.target = QLineEdit(str(target))
        pick = QPushButton('Auswählen…'); pick.clicked.connect(self.pick)
        row.addWidget(self.target); row.addWidget(pick); form.addRow('Zielordner', row)
        self.preserve = QCheckBox('Ordnerstruktur des Sticks beibehalten'); self.preserve.setChecked(True); lay.addWidget(self.preserve)
        self.overwrite = QCheckBox('Vorhandene Dateien im Ziel überschreiben'); lay.addWidget(self.overwrite)
        hint = QLabel('Ist im Datei-Reiter eine Suche aktiv, werden nur die gefundenen Dateien kopiert. '
                      'Die Dateien werden kopiert, nicht in die SAPE-Bibliothek importiert.')
        hint.setProperty('role', 'hint'); hint.setWordWrap(True); lay.addWidget(hint)
        self.plan = QLabel(); self.plan.setProperty('role', 'hint'); self.plan.setWordWrap(True); lay.addWidget(self.plan)
        bb = QDialogButtonBox(); self.go = bb.addButton('Kopieren', QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton(QDialogButtonBox.StandardButton.Cancel); bb.accepted.connect(self.check); bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.scope.currentIndexChanged.connect(self.update_plan); self.target.textChanged.connect(self.update_plan)
        self.preserve.toggled.connect(self.update_plan); self.overwrite.toggled.connect(self.update_plan)
        self.update_plan()

    @staticmethod
    def _size(size):
        if size < 1024: return f'{size} B'
        if size < 1048576: return f'{size / 1024:.1f} KB'
        if size < 1073741824: return f'{size / 1048576:.1f} MB'
        return f'{size / 1073741824:.2f} GB'

    def records(self):
        return self.scopes[self.scope.currentIndex()][1] if 0 <= self.scope.currentIndex() < len(self.scopes) else []

    def target_path(self):
        return Path(self.target.text().strip()).expanduser()

    def pick(self):
        current = self.target_path()
        start = current if current.is_dir() else current.parent
        chosen = QFileDialog.getExistingDirectory(self, 'Zielordner wählen', str(start if start.exists() else Path.home()))
        if chosen: self.target.setText(chosen)

    def update_plan(self, *_):
        records = self.records()
        text = self.target.text().strip()
        if not records:
            self.plan.setText('Keine Dateien ausgewählt.'); self.go.setEnabled(False); return
        if not text:
            self.plan.setText('Bitte einen Zielordner wählen.'); self.go.setEnabled(False); return
        target = Path(text).expanduser()
        if not target.is_absolute():
            self.plan.setText('Bitte einen absoluten Zielordner angeben.'); self.go.setEnabled(False); return
        if target.exists() and not target.is_dir():
            self.plan.setText('Das Ziel ist kein Ordner.'); self.go.setEnabled(False); return
        try:
            resolved = target.resolve()
            if resolved == self.source_root or resolved.is_relative_to(self.source_root):
                self.plan.setText('Das Ziel darf nicht im Stick-Ordner liegen.'); self.go.setEnabled(False); return
        except OSError:
            self.plan.setText('Der Zielpfad ist ungültig.'); self.go.setEnabled(False); return
        total = sum(int(record.get('size') or 0) for record in records)
        info = f'{len(records)} Dateien · {self._size(total)} → {target}'
        if not self.preserve.isChecked():
            info += '\nGleiche Dateinamen werden durchnummeriert.'
        if not self.overwrite.isChecked():
            info += '\nVorhandene Zieldateien werden übersprungen.'
        self.plan.setText(info); self.go.setEnabled(True)

    def check(self):
        self.update_plan()
        if self.go.isEnabled():
            self.accept()


def quick_text(n):
    """⌘3 on the Mac, Ctrl+3 elsewhere."""
    return QKeySequence(f'Ctrl+{n}').toString(QKeySequence.SequenceFormat.NativeText)


INHERIT = -1      # combo value for "like the parent playlist" (stored as NULL)


def fill_check_tree(tree, playlists, preselect=(), count=True):
    """Playlist tree with check boxes (export, M3U)."""
    tree.clear()
    def walk(parent_id, node):
        for p in playlists:
            if p['parent_id'] != parent_id: continue
            text = f"{p['name']}  ({len(p.get('all_ids', p.get('track_ids', [])))})" if count else p['name']
            it = QTreeWidgetItem([text]); it.setData(0, TRACK_ROLE, p['id'])
            it.setCheckState(0, Qt.CheckState.Checked if p['id'] in preselect else Qt.CheckState.Unchecked)
            node.addChild(it); walk(p['id'], it)
    walk(None, tree.invisibleRootItem())
    tree.expandAll()


def tree_items(tree):
    out, stack = [], [tree.invisibleRootItem()]
    while stack:
        it = stack.pop()
        for i in range(it.childCount()):
            ch = it.child(i); out.append(ch); stack.append(ch)
    return out


def checked_ids(tree):
    return [it.data(0, TRACK_ROLE) for it in tree_items(tree) if it.checkState(0) == Qt.CheckState.Checked]


def sort_override_box(db, what='Alle Playlists'):
    """Combo: keep each playlist's export order (None) or one order for all (0 or a logic id)."""
    box = QComboBox(); fill_override_box(box, db, what); return box


def fill_override_box(box, db, what='Alle Playlists'):
    current = box.currentData()
    box.blockSignals(True); box.clear()
    box.addItem('Wie bei jeder Playlist eingestellt', INHERIT)
    box.addItem(f'{what}: {c.ORDER_NAME}', 0)
    for lg in c.sort_logics(db): box.addItem(f"{what}: {lg['name']}", lg['id'])
    box.setCurrentIndex(max(0, box.findData(current if current is not None else INHERIT)))
    box.blockSignals(False)


def override_value(box):
    v = box.currentData()
    return None if v in (None, INHERIT) else v


class SortPopup(QFrame):
    """→ in the track list: the playlist the selected tracks go into. Typing filters, ↑/↓ choose,
    Enter (or → again) sorts in and closes, ⇧Enter sorts in and stays open, ⌘1–9 are the quick keys,
    Esc or ← go back. A playlist that has all of them already takes them out again (✓)."""
    chosen = Signal(object, bool)            # playlist id or ('new', name); stay open

    def __init__(self, parent, playlists, state, title, preselect=None):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName('sortPopup'); self.setFixedWidth(360)
        self.playlists, self.state, self.preselect = [p for p in playlists if not p['smart']], state, preselect
        lay = QVBoxLayout(self); lay.setContentsMargins(10, 9, 10, 9); lay.setSpacing(6)
        head = QLabel('EINSORTIEREN · ' + title.upper(), objectName='sortHead'); head.setMinimumWidth(10); lay.addWidget(head)
        self.filter = QLineEdit(); self.filter.setPlaceholderText('Playlist suchen oder neu anlegen …')
        self.filter.installEventFilter(self); lay.addWidget(self.filter)
        self.list = QListWidget(objectName='sortList'); self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.itemClicked.connect(lambda it: self.choose(it, bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)))
        lay.addWidget(self.list)
        hint = QLabel('Enter einsortieren · ⇧Enter weitere · ✓ = schon drin (Enter nimmt heraus) · Esc zurück')
        hint.setProperty('role', 'hint'); hint.setWordWrap(True); lay.addWidget(hint)
        self.filter.textChanged.connect(self.fill)
        self.fill()

    def set_state(self, playlists, state):
        current = self.list.currentItem().data(Qt.ItemDataRole.UserRole) if self.list.currentItem() else None
        self.playlists, self.state = [p for p in playlists if not p['smart']], state
        self.preselect = current if isinstance(current, int) else self.preselect
        self.fill()

    def fill(self):
        text = self.filter.text().strip(); tokens = text.casefold().split()
        self.list.clear()
        for p in self.playlists:
            if tokens and not all(t in p['path'].casefold() for t in tokens): continue
            mark = {'all': '✓  ', 'some': '◐  '}.get(self.state.get(p['id']), '     ')
            label = p['path'] if tokens else '    ' * p['depth'] + p['name']
            it = QListWidgetItem(mark + label + (f"     {quick_text(p['quick_key'])}" if p.get('quick_key') else ''))
            it.setData(Qt.ItemDataRole.UserRole, p['id'])
            it.setToolTip({'all': 'Alle gewählten Tracks sind schon drin: Enter nimmt sie heraus',
                           'some': 'Ein Teil ist schon drin: Enter fügt den Rest hinzu'}.get(self.state.get(p['id']), p['path']))
            self.list.addItem(it)
        if text and not any(p['name'].casefold() == text.casefold() for p in self.playlists):
            it = QListWidgetItem(f'＋  Neue Playlist „{text}“'); it.setData(Qt.ItemDataRole.UserRole, ('new', text))
            self.list.addItem(it)
        row = 0
        for i in range(self.list.count()):
            if not tokens and self.list.item(i).data(Qt.ItemDataRole.UserRole) == self.preselect: row = i
        if self.list.count(): self.list.setCurrentRow(row)
        rows = max(1, min(self.list.count(), 14))
        self.list.setFixedHeight(rows * (self.list.sizeHintForRow(0) if self.list.count() else 24) + 8)
        self.adjustSize()

    def choose(self, item, keep=False):
        if item is None: return
        data = item.data(Qt.ItemDataRole.UserRole)
        if not keep: self.close()
        self.chosen.emit(data, keep)
        if keep: self.filter.selectAll()

    def eventFilter(self, obj, e):
        if obj is self.filter and e.type() == QEvent.Type.KeyPress:
            k, mod = e.key(), e.modifiers()
            if k in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
                self.list.keyPressEvent(e); return True
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.choose(self.list.currentItem(), bool(mod & Qt.KeyboardModifier.ShiftModifier)); return True
            if k == Qt.Key.Key_Escape: self.close(); return True
            if k == Qt.Key.Key_Left and self.filter.cursorPosition() == 0 and not self.filter.hasSelectedText():
                self.close(); return True
            if k == Qt.Key.Key_Right and self.filter.cursorPosition() == len(self.filter.text()) and not self.filter.hasSelectedText():
                self.choose(self.list.currentItem()); return True
            if mod & Qt.KeyboardModifier.ControlModifier and Qt.Key.Key_1 <= k <= Qt.Key.Key_9:
                n = k - Qt.Key.Key_0
                pid = next((p['id'] for p in self.playlists if p.get('quick_key') == n), None)
                if pid is not None: self.close(); self.chosen.emit(pid, False)
                return True
        return super().eventFilter(obj, e)

    def show_at(self, pos):
        """Opens at pos (global), kept on the screen."""
        self.adjustSize()
        screen = QApplication.screenAt(pos) or QApplication.primaryScreen()
        area = screen.availableGeometry() if screen else None
        x, y = pos.x(), pos.y()
        if area is not None:
            x = max(area.left(), min(x, area.right() - self.width()))
            y = max(area.top(), min(y, area.bottom() - self.height()))
        self.move(x, y); self.show(); self.filter.setFocus()


class SortLogicsDialog(QDialog):
    """Sort logics: named orders for the export (e.g. BPM ascending, then artist). Changes are kept at once."""
    def __init__(self, parent, db, sample=(), select=None):
        super().__init__(parent)
        self.db, self.sample, self.loading = db, list(sample), False
        self.setWindowTitle('Sortierlogiken'); self.setMinimumSize(760, 460)
        lay = QVBoxLayout(self)
        intro = QLabel('Eine Sortierlogik legt fest, in welcher Reihenfolge die Tracks einer Playlist auf dem Stick '
                       'oder in der M3U-Datei stehen, z. B. „BPM aufsteigend, dann Künstler“. Welche Logik eine Playlist '
                       'bekommt, stellst du im Export-Dialog oder per Rechtsklick auf die Playlist ein. Unterplaylists '
                       'übernehmen sie, solange sie keine eigene haben.')
        intro.setWordWrap(True); intro.setProperty('role', 'hint'); lay.addWidget(intro)
        body = QHBoxLayout(); lay.addLayout(body, 1)
        left = QVBoxLayout(); body.addLayout(left, 2)
        self.list = QListWidget(); left.addWidget(self.list, 1)
        row = QHBoxLayout(); left.addLayout(row)
        for text, slot in (('Neu', self.add), ('Duplizieren', self.duplicate), ('Löschen', self.delete)):
            b = QPushButton(text); b.clicked.connect(slot); row.addWidget(b)
        right = QVBoxLayout(); body.addLayout(right, 3)
        form = QFormLayout(); right.addLayout(form)
        self.name = QLineEdit(); self.name.textEdited.connect(self.save); form.addRow('Name', self.name)
        self.levels = []
        for i in range(c.SORT_LEVELS):
            field = QComboBox()
            if i: field.addItem('—', '')
            for key, label in c.SORT_FIELDS: field.addItem(label, key)
            direction = QComboBox(); direction.addItem('↑ aufsteigend (A–Z, 0–9)', 'asc'); direction.addItem('↓ absteigend (Z–A, 9–0)', 'desc')
            h = QHBoxLayout(); h.addWidget(field, 3); h.addWidget(direction, 2)
            form.addRow('Sortieren nach' if i == 0 else 'dann nach', h)
            field.currentIndexChanged.connect(self.save); direction.currentIndexChanged.connect(self.save)
            self.levels.append((field, direction))
        note = QLabel('Leere Werte (kein BPM, keine Tonart, Energy 0 …) stehen immer am Ende. Bei Gleichstand gilt die Playlist-Reihenfolge.')
        note.setWordWrap(True); note.setProperty('role', 'hint'); right.addWidget(note)
        self.error = QLabel(); self.error.setProperty('role', 'error'); right.addWidget(self.error)
        self.preview = QLabel(); self.preview.setWordWrap(True); self.preview.setProperty('role', 'hint')
        self.preview.setTextFormat(Qt.TextFormat.PlainText); right.addWidget(self.preview, 1, Qt.AlignmentFlag.AlignTop)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close); bb.rejected.connect(self.accept); lay.addWidget(bb)
        bb.button(QDialogButtonBox.StandardButton.Close).setText('Fertig')
        self.list.currentRowChanged.connect(self.load)
        self.fill(select)

    def fill(self, select=None):
        self.logics = c.sort_logics(self.db)
        self.list.blockSignals(True); self.list.clear()
        for lg in self.logics:
            it = QListWidgetItem(lg['name']); it.setData(Qt.ItemDataRole.UserRole, lg['id']); self.list.addItem(it)
        self.list.blockSignals(False)
        ids = [lg['id'] for lg in self.logics]
        self.list.setCurrentRow(ids.index(select) if select in ids else (0 if ids else -1))
        self.load(self.list.currentRow())

    def current(self):
        r = self.list.currentRow()
        return self.logics[r] if 0 <= r < len(self.logics) else None

    def load(self, _row=None):
        lg = self.current(); self.loading = True
        for w in [self.name] + [x for pair in self.levels for x in pair]: w.setEnabled(lg is not None)
        self.name.setText(lg['name'] if lg else '')
        keys = lg['keys'] if lg else []
        for i, (field, direction) in enumerate(self.levels):
            f, d = keys[i] if i < len(keys) else ('' if i else 'artist', 'asc')
            field.setCurrentIndex(max(0, field.findData(f))); direction.setCurrentIndex(max(0, direction.findData(d)))
        self.loading = False; self.error.clear(); self.update_preview()

    def keys(self):
        return [[f.currentData(), d.currentData()] for f, d in self.levels if f.currentData()]

    def save(self, *_):
        if self.loading: return
        lg = self.current()
        if not lg: return
        try: c.save_sort_logic(self.db, lg['id'], self.name.text(), self.keys())
        except ValueError as e: self.error.setText(str(e)); return
        self.error.clear()
        lg['name'], lg['keys'] = self.name.text().strip(), self.keys()
        self.list.currentItem().setText(lg['name']); self.update_preview()

    def update_preview(self):
        if not self.sample or not self.current(): self.preview.clear(); return
        rows = c.sort_tracks(self.sample, self.keys())[:8]
        def line(i, t):
            parts = [f"{i}. {t.get('artist') or '—'} – {t.get('title') or ''}", bpm_text(t.get('bpm')) + ' BPM']
            if t.get('camelot'): parts.append(t['camelot'])
            if t.get('energy'): parts.append(f"Energy {t['energy']}")
            return ' · '.join(parts)
        self.preview.setText('So sähe die aktuelle Ansicht aus:\n' + '\n'.join(line(i, t) for i, t in enumerate(rows, 1)))

    def add(self):
        lid = c.save_sort_logic(self.db, None, 'Neue Sortierlogik', [['artist', 'asc'], ['title', 'asc']])
        self.fill(lid); self.name.setFocus(); self.name.selectAll()

    def duplicate(self):
        lg = self.current()
        if lg: self.fill(c.save_sort_logic(self.db, None, lg['name'] + ' (Kopie)', lg['keys']))

    def delete(self):
        lg = self.current()
        if not lg: return
        n = self.db.execute('SELECT count(*) FROM playlists WHERE export_sort=?', (lg['id'],)).fetchone()[0]
        text = f'Sortierlogik „{lg["name"]}“ löschen?' + (f'\n{n} Playlist(s) nutzen sie; sie sortieren dann wie ihre übergeordnete Playlist.' if n else '')
        if QMessageBox.question(self, 'Sortierlogik löschen', text) != QMessageBox.StandardButton.Yes: return
        c.delete_sort_logic(self.db, lg['id']); self.fill()


class M3UDialog(QDialog):
    """Playlists as M3U files that point to the music where it is (nothing is copied)."""
    def __init__(self, parent, db, playlists, settings, preselect=()):
        super().__init__(parent)
        self.db, self.settings = db, settings
        self.setWindowTitle('Playlists als M3U exportieren'); self.setMinimumSize(620, 600)
        lay = QVBoxLayout(self)
        intro = QLabel('Je Playlist eine M3U-Datei mit Verweisen auf die Musikdateien, die bleiben, wo sie sind. Eine '
                       'übergeordnete Playlist enthält die Tracks ihrer Unterplaylists. Für DJ-Software, Player oder ein '
                       'anderes Programm. Zum Mitnehmen auf einen Stick: Export → Portabler Export.')
        intro.setWordWrap(True); intro.setProperty('role', 'hint'); lay.addWidget(intro)
        top = QHBoxLayout(); top.addWidget(QLabel('Playlists')); top.addStretch(1)
        for text, state in (('Alle', Qt.CheckState.Checked), ('Keine', Qt.CheckState.Unchecked)):
            b = QPushButton(text); b.clicked.connect(lambda _=False, s=state: self.check_all(s)); top.addWidget(b)
        lay.addLayout(top)
        self.tree = QTreeWidget(); self.tree.setObjectName('checklist'); self.tree.setHeaderHidden(True)
        fill_check_tree(self.tree, playlists, preselect); lay.addWidget(self.tree, 1)
        form = QFormLayout(); lay.addLayout(form)
        row = QHBoxLayout(); self.folder = QLineEdit(settings.value('m3u/folder', str(Path.home() / 'Music' / 'Playlists')))
        pick = QPushButton('Wählen …'); pick.clicked.connect(self.pick); row.addWidget(self.folder, 1); row.addWidget(pick)
        form.addRow('Zielordner', row)
        self.paths = QComboBox()
        self.paths.addItem('Relativ zur Playlist-Datei (../Music/Track.mp3)', 'relative')
        self.paths.addItem('Absolut (/Users/…/Track.mp3)', 'absolute')
        self.paths.setCurrentIndex(max(0, self.paths.findData(settings.value('m3u/paths', 'relative'))))
        self.paths.setToolTip('Relativ: funktioniert weiter, wenn Playlists und Musik gemeinsam verschoben werden.\n'
                              'Absolut: funktioniert, solange die Musik an ihrem Ort bleibt, egal wohin die Playlist wandert.')
        form.addRow('Tracks verlinken', self.paths)
        self.layout_box = QComboBox()
        self.layout_box.addItem('Alle in einen Ordner („Techno - Raw.m3u“)', 'flat')
        self.layout_box.addItem('Unterordner wie in SAPE („Techno/Raw.m3u“)', 'tree')
        self.layout_box.setCurrentIndex(max(0, self.layout_box.findData(settings.value('m3u/layout', 'flat'))))
        form.addRow('Dateien', self.layout_box)
        self.ext = QComboBox(); self.ext.addItem('.m3u', '.m3u'); self.ext.addItem('.m3u8', '.m3u8')
        self.ext.setToolTip('Beide in UTF-8. .m3u8 sagt das ausdrücklich, .m3u kennt fast jedes Programm.')
        self.ext.setCurrentIndex(max(0, self.ext.findData(settings.value('m3u/ext', '.m3u'))))
        form.addRow('Endung', self.ext)
        self.sort = sort_override_box(db)
        self.sort.setToolTip('Reihenfolge der Tracks in jeder Datei. Je Playlist einstellbar per Rechtsklick → Sortierung beim Export.')
        form.addRow('Sortierung', self.sort)
        self.plan = QLabel(); self.plan.setWordWrap(True); self.plan.setProperty('role', 'hint'); lay.addWidget(self.plan)
        bb = QDialogButtonBox(); self.go = bb.addButton('Exportieren', QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton(QDialogButtonBox.StandardButton.Cancel); bb.accepted.connect(self.check); bb.rejected.connect(self.reject); lay.addWidget(bb)
        for sig in (self.tree.itemChanged, self.folder.textChanged, self.layout_box.currentIndexChanged, self.ext.currentIndexChanged,
                    self.sort.currentIndexChanged, self.paths.currentIndexChanged):
            sig.connect(self.update_plan)
        self.update_plan()

    def check_all(self, state):
        for it in tree_items(self.tree): it.setCheckState(0, state)

    def pick(self):
        start = self.folder.text().strip()
        d = QFileDialog.getExistingDirectory(self, 'Zielordner für die M3U-Dateien', start if Path(start).is_dir() else str(Path.home()))
        if d: self.folder.setText(d)

    def ids(self): return checked_ids(self.tree)

    def values(self):
        return dict(pids=self.ids(), folder=Path(self.folder.text().strip()).expanduser(), relative=self.paths.currentData() == 'relative',
                    layout=self.layout_box.currentData(), ext=self.ext.currentData(), sort=override_value(self.sort))

    def update_plan(self, *_):
        v = self.values()
        if not v['pids']: self.plan.setText('Mindestens eine Playlist wählen.'); self.go.setEnabled(False); return
        if not self.folder.text().strip(): self.plan.setText('Zielordner wählen.'); self.go.setEnabled(False); return
        try: items, existing, missing = c.m3u_plan(self.db, v['pids'], v['folder'], v['layout'], v['ext'], v['sort'])
        except ValueError as e: self.plan.setText(str(e)); self.go.setEnabled(False); return
        root = v['folder'].resolve()
        first = items[0]['file']
        txt = (f'{len(items)} Datei(en) mit zusammen {sum(len(x["tracks"]) for x in items)} Einträgen → {root}' if len(items) > 1
               else f'{len(items[0]["tracks"])} Einträge → {first}')
        if not v['folder'].exists(): txt += '\nDer Zielordner wird angelegt.'
        if existing: txt += f'\n{existing} vorhandene Datei(en) gleichen Namens werden ersetzt. Sonst wird im Ordner nichts verändert.'
        if missing: txt += f'\n{missing} Track(s) fehlen am gespeicherten Ort; sie stehen trotzdem in der Playlist.'
        self.plan.setText(txt); self.go.setEnabled(True)

    def check(self):
        v = self.values()
        if v['folder'].exists() and not v['folder'].is_dir(): QMessageBox.warning(self, 'M3U', 'Das Ziel ist kein Ordner.'); return
        try: v['folder'].mkdir(parents=True, exist_ok=True)
        except OSError as e: QMessageBox.warning(self, 'M3U', f'Zielordner lässt sich nicht anlegen: {e}'); return
        s = self.settings
        s.setValue('m3u/folder', str(v['folder'])); s.setValue('m3u/paths', self.paths.currentData())
        s.setValue('m3u/layout', v['layout']); s.setValue('m3u/ext', v['ext'])
        self.accept()


class BackupDialog(QDialog):
    """Backups of the library: automatic, by hand, restore."""
    KIND_ORDER = ('manual', 'auto', 'update', 'restore')

    def __init__(self, win):
        super().__init__(win)
        self.win, s = win, win.settings
        self.setWindowTitle('Sicherungen der Bibliothek'); self.setMinimumSize(760, 560)
        lay = QVBoxLayout(self)
        intro = QLabel('Eine Sicherung ist eine vollständige Kopie der SAPE-Bibliothek: Tracks, Playlists, Analysen, Cues, '
                       'Hot Cues, Loops, Sortierlogiken und Schnelltasten. Die Musikdateien selbst sind nicht dabei. '
                       'Vor jedem Update, das die Bibliothek erweitert, und vor jedem Wiederherstellen sichert SAPE von selbst.')
        intro.setWordWrap(True); intro.setProperty('role', 'hint'); lay.addWidget(intro)
        form = QFormLayout(); lay.addLayout(form)
        self.auto = QCheckBox('Beim Start und dann alle 24 Stunden, wenn sich etwas geändert hat')
        self.auto.setChecked(s.value('backup/auto', True, bool)); form.addRow('Automatisch', self.auto)
        self.keep = QSpinBox(); self.keep.setRange(1, 60); self.keep.setValue(s.value('backup/keep', sbk.DEFAULT_KEEP_AUTO, int))
        self.keep.setSuffix(' automatische Sicherungen'); form.addRow('Aufbewahren', self.keep)
        row = QHBoxLayout(); self.folder = QLineEdit(str(win.backup_folder())); self.folder.setReadOnly(True)
        pick = QPushButton('Ändern …'); pick.clicked.connect(self.pick); default = QPushButton('Standard'); default.clicked.connect(self.default_folder)
        row.addWidget(self.folder, 1); row.addWidget(pick); row.addWidget(default); form.addRow('Ordner', row)
        self.auto.toggled.connect(lambda on: s.setValue('backup/auto', on))
        self.keep.valueChanged.connect(lambda n: s.setValue('backup/keep', n))
        self.keep.setMaximumWidth(280)
        make = QHBoxLayout(); lay.addLayout(make)
        self.now_btn = QPushButton('Jetzt sichern'); self.now_btn.setProperty('kind', 'primary'); self.now_btn.clicked.connect(self.backup_now)
        save_as = QPushButton('Sichern unter …'); save_as.setToolTip('Eine Kopie an einen Ort deiner Wahl, z. B. auf einen Stick oder in die Cloud')
        save_as.clicked.connect(self.save_as)
        self.summary = QLabel(); self.summary.setProperty('role', 'hint')
        make.addWidget(self.now_btn); make.addWidget(save_as); make.addStretch(1); make.addWidget(self.summary)
        self.list = QTreeWidget(); self.list.setObjectName('files'); self.list.setRootIsDecorated(False)
        self.list.setHeaderLabels(['Zeitpunkt', 'Art', 'Größe', 'Inhalt', 'Datei'])
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.itemSelectionChanged.connect(self.selection_changed); self.list.itemDoubleClicked.connect(lambda *_: self.restore())
        lay.addWidget(self.list, 1)
        buttons = QHBoxLayout(); lay.addLayout(buttons)
        self.restore_btn = QPushButton('Wiederherstellen …'); self.restore_btn.clicked.connect(self.restore)
        other = QPushButton('Andere Datei …'); other.setToolTip('Eine Sicherung von woanders wiederherstellen, z. B. von einem Stick')
        other.clicked.connect(self.restore_other)
        self.delete_btn = QPushButton('Löschen'); self.delete_btn.clicked.connect(self.delete)
        self.reveal_btn = QPushButton('Im Finder zeigen'); self.reveal_btn.clicked.connect(self.reveal)
        close = QPushButton('Schließen'); close.clicked.connect(self.accept)
        for b in (self.restore_btn, other): buttons.addWidget(b)
        buttons.addStretch(1)
        for b in (self.delete_btn, self.reveal_btn, close): buttons.addWidget(b)
        self.fill()

    def pick(self):
        d = QFileDialog.getExistingDirectory(self, 'Ordner für Sicherungen', self.folder.text())
        if d: self.win.settings.setValue('backup/folder', d); self.folder.setText(d); self.fill()

    def default_folder(self):
        self.win.settings.remove('backup/folder'); self.folder.setText(str(self.win.backup_folder())); self.fill()

    def fill(self):
        self.backups = sbk.list_backups(*self.win.backup_folders())
        self.list.clear()
        for b in self.backups:
            try: info = sbk.inspect(b['path'], check=False); content = f"{info['tracks']} Tracks · {info['playlists']} Playlists"
            except sbk.BackupError as e: content = str(e)
            it = QTreeWidgetItem([b['time'].strftime('%d.%m.%Y %H:%M:%S'), sbk.KINDS[b['kind']], size_text(b['size']), content, b['path'].name])
            it.setToolTip(4, str(b['path'])); it.setData(0, Qt.ItemDataRole.UserRole, str(b['path']))
            self.list.addTopLevelItem(it)
        for col, w in enumerate((150, 130, 80, 190)): self.list.setColumnWidth(col, w)
        total = sum(b['size'] for b in self.backups)
        self.summary.setText(f"{len(self.backups)} Sicherung(en) · zusammen {size_text(total)}" if self.backups else 'Noch keine Sicherung.')
        if self.backups: self.list.setCurrentItem(self.list.topLevelItem(0))
        self.selection_changed()

    def selected(self):
        it = self.list.currentItem()
        return Path(it.data(0, Qt.ItemDataRole.UserRole)) if it else None

    def selection_changed(self):
        on = self.selected() is not None
        for b in (self.restore_btn, self.delete_btn, self.reveal_btn): b.setEnabled(on)

    def backup_now(self):
        if self.win.backup_now(): self.fill()

    def save_as(self):
        name = f"SAPE-Bibliothek {datetime.now():%Y-%m-%d %H-%M}.sqlite3"
        path, _ = QFileDialog.getSaveFileName(self, 'Bibliothek sichern unter', str(Path.home() / name), 'SAPE-Bibliothek (*.sqlite3)')
        if path: self.win.backup_now(path)

    def restore(self):
        p = self.selected()
        if p and self.win.restore_backup(p, self): self.accept()

    def restore_other(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Sicherung wiederherstellen', self.folder.text(), 'SAPE-Bibliothek (*.sqlite3 *.db);;Alle Dateien (*)')
        if path and self.win.restore_backup(Path(path), self): self.accept()

    def delete(self):
        p = self.selected()
        if not p: return
        if QMessageBox.question(self, 'Sicherung löschen', f'{p.name} löschen?') != QMessageBox.StandardButton.Yes: return
        try: p.unlink()
        except OSError as e: QMessageBox.warning(self, 'Sicherung löschen', str(e))
        self.fill()

    def reveal(self):
        p = self.selected()
        if p: reveal(str(p))


KEYS_HELP = '''# Tastatur

**Trackliste**

| Taste | Funktion |
| --- | --- |
| ↑ / ↓ | Track wählen (⇧ dazu: mehrere) |
| Enter | Track laden und abspielen |
| Leertaste | Abspielen / Pause |
| ⇧← / ⇧→ | 8 Beats zurück / vor |
| **→** | **Einsortieren**: Playlist wählen (tippen filtert, ↑/↓), Enter oder → legt hinein |
| **⌘1 … ⌘9** | **Sofort einsortieren** in die Playlist mit dieser Schnelltaste |
| ← | Zur Seitenleiste |
| E, dann 0–5 | Energy setzen |
| 1–8 | Hot Cues |
| L | Zurück in den Loop / Loop verlassen |
| ⌥↑ / ⌥↓ | In der Playlist nach oben / unten |
| Entf | Aus der Playlist entfernen |
| ⌘Z | Einsortieren / Entfernen rückgängig |
| ⌘I | Track bearbeiten |
| ⌘F | Suchen (↓ oder Enter: zurück in die Liste, Esc: Suche leeren) |

**Einsortieren (→)**

| Taste | Funktion |
| --- | --- |
| Tippen | Playlists filtern; gibt es den Namen nicht: neue Playlist |
| ↑ / ↓ | Playlist wählen (vorgewählt ist die zuletzt benutzte) |
| Enter oder → | Einsortieren, weiter zum nächsten Track |
| ⇧Enter | Einsortieren und offen bleiben (für eine zweite Playlist) |
| ✓ + Enter | Liegen alle schon drin: wieder herausnehmen |
| Esc oder ← | Zurück |

Nach dem Einsortieren springt die Auswahl zum nächsten Track, und lief der Track gerade, spielt der nächste an
(abschaltbar im Menü *Playlist*). Ideal mit der Ansicht *Nicht einsortiert*: Track hören, → oder ⌘-Taste, weiter.

**Seitenleiste (←)**

| Taste | Funktion |
| --- | --- |
| ↑ / ↓ | Ansicht oder Playlist wechseln |
| → | Ordner aufklappen, sonst zurück in die Trackliste |
| ← | Ordner zuklappen |
| Enter, Esc, Tab | Zurück in die Trackliste |

Schnelltasten vergeben: Rechtsklick auf eine Playlist → *Schnelltaste*.
'''


class KeysDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Tastatur'); self.resize(640, 720)
        v = QVBoxLayout(self)
        text = QTextBrowser(); text.setMarkdown(KEYS_HELP.replace('⌘', quick_text(1)[:-1]) if sys.platform != 'darwin' else KEYS_HELP)
        v.addWidget(text, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close); bb.rejected.connect(self.reject); v.addWidget(bb)
        bb.button(QDialogButtonBox.StandardButton.Close).setText('Schließen')


class SortItem(QTableWidgetItem):
    """Table cell that sorts by a stored key (numbers as numbers) instead of its text."""
    KEY, TRACK, HAYSTACK = Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1, Qt.ItemDataRole.UserRole + 2

    def __lt__(self, other):
        a, b = self.data(self.KEY), other.data(self.KEY)
        if a is None or b is None or type(a) is not type(b) and not (isinstance(a, (int, float)) and isinstance(b, (int, float))):
            return super().__lt__(other)
        return a < b


class StickDialog(QDialog):
    """Browser for a mounted MCX8000/Engine library and its files."""
    TRACK_HEADERS = ['#', 'ID', 'Titel', 'Künstler', 'Album', 'Tonart', 'BPM', 'Dauer', 'Cue', 'Hot Cues', 'Hinzugefügt', 'Pfad']

    def __init__(self, parent, path='', volumes=None):
        super().__init__(parent)
        self.setWindowTitle('Stick / Dateien ansehen'); self.resize(1180, 760)
        self.volumes = list(volumes if volumes is not None else c.volumes())
        self.path = ''
        self.export_target = None
        self.eject_target = None
        self.library = None
        self.by_id = {}
        self.current_ids = []
        self.current_tracks = []
        self._combo_paths = []
        self.file_rows = []
        self._file_haystacks = []
        self._file_scan_truncated = False
        self._file_scan_error = ''
        self.copy_thread = None
        self.copy_progress = None

        lay = QVBoxLayout(self)
        top = QHBoxLayout(); lay.addLayout(top)
        top.addWidget(QLabel('Laufwerk'))
        self.volume_box = QComboBox(); top.addWidget(self.volume_box, 1)
        pick = QPushButton('Ordner wählen …'); pick.clicked.connect(self.pick_folder); top.addWidget(pick)
        self.summary = QLabel(); self.summary.setProperty('role', 'hint'); lay.addWidget(self.summary)
        self.pages = QLabel(); self.pages.setProperty('role', 'hint'); lay.addWidget(self.pages)
        self.error = QLabel(); self.error.setProperty('role', 'error'); self.error.setWordWrap(True); self.error.hide(); lay.addWidget(self.error)

        self.tabs = QTabWidget(); lay.addWidget(self.tabs, 1)
        library_tab = QWidget(); library_lay = QVBoxLayout(library_tab); library_lay.setContentsMargins(0, 0, 0, 0)
        self.tabs.addTab(library_tab, 'Playlists')
        files_tab = QWidget(); files_lay = QVBoxLayout(files_tab); files_lay.setContentsMargins(0, 0, 0, 0)
        self.tabs.addTab(files_tab, 'Dateien')

        search_row = QHBoxLayout(); library_lay.addLayout(search_row)
        self.search = QLineEdit(); self.search.setPlaceholderText('Titel, Künstler, Album, Genre, Tonart, Pfad, Datum suchen …'); self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_table); search_row.addWidget(self.search, 1)
        self.shown = QLabel(); self.shown.setProperty('role', 'hint'); search_row.addWidget(self.shown)

        split = QSplitter(); split.setChildrenCollapsible(False); library_lay.addWidget(split, 1)
        self.playlists = QListWidget(); self.playlists.setMinimumWidth(210); split.addWidget(self.playlists)
        self.table = QTableWidget(0, len(self.TRACK_HEADERS)); self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.setHorizontalHeaderLabels(self.TRACK_HEADERS)
        self.table.setItemDelegateForColumn(self.TRACK_HEADERS.index('Pfad'), ElideMiddleDelegate(self.table))
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSortIndicator(0, Qt.SortOrder.AscendingOrder)
        self.table.setSortingEnabled(True)
        self.table.cellDoubleClicked.connect(self.reveal_row)
        split.addWidget(self.table)
        split.setStretchFactor(0, 0); split.setStretchFactor(1, 1); split.setSizes([230, 930])
        self.playlists.currentRowChanged.connect(self.show_playlist)

        file_controls = QHBoxLayout(); files_lay.addLayout(file_controls)
        self.file_search = QLineEdit(); self.file_search.setPlaceholderText('Dateiname oder Pfad suchen …'); self.file_search.setClearButtonEnabled(True)
        self.file_search.textChanged.connect(self.filter_files); file_controls.addWidget(self.file_search, 1)
        self.file_shown = QLabel(); self.file_shown.setProperty('role', 'hint'); file_controls.addWidget(self.file_shown)

        # Two collapsible groups: the music first and open, everything else
        # (EGI, .mmp, .dpl, system files) closed below it.
        self.file_tree = QTreeWidget(); self.file_tree.setObjectName('files')
        self.file_tree.setHeaderLabels(['Datei', 'Typ', 'Größe', 'Geändert', 'Pfad'])
        self.file_tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.file_tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.file_tree.setUniformRowHeights(True)
        self.file_tree.itemDoubleClicked.connect(self.file_double_clicked)
        self.file_tree.itemSelectionChanged.connect(self.file_selection_changed)
        self.file_groups = {}
        for key, expanded in (('audio', True), ('other', False)):
            group = QTreeWidgetItem(self.file_tree); group.setFlags(Qt.ItemFlag.ItemIsEnabled)
            group.setFirstColumnSpanned(True)
            font = QFont(self.file_tree.font()); font.setBold(True); group.setFont(0, font)
            group.setExpanded(expanded)
            self.file_groups[key] = group
        self._file_items = []
        files_lay.addWidget(self.file_tree, 1)

        footer = QHBoxLayout(); files_lay.addLayout(footer)
        self.file_now = QLabel('Keine Datei gewählt'); self.file_now.setProperty('role', 'hint'); footer.addWidget(self.file_now, 1)
        self.file_copy_btn = QPushButton('Auf Rechner kopieren …'); self.file_copy_btn.clicked.connect(self.copy_files_dialog)
        footer.addWidget(self.file_copy_btn); self.file_copy_btn.setEnabled(False)
        self.file_reveal_btn = QPushButton('Im Finder zeigen'); self.file_reveal_btn.clicked.connect(self.file_reveal_selected)
        footer.addWidget(self.file_reveal_btn); self.file_reveal_btn.setEnabled(False)

        bottom = QHBoxLayout(); bottom.addStretch(1)
        self.eject_btn = QPushButton('⏏  Auswerfen'); self.eject_btn.clicked.connect(self.request_eject); bottom.addWidget(self.eject_btn)
        self.update_eject()
        self.export_btn = QPushButton('Hierhin exportieren …'); self.export_btn.clicked.connect(self.request_export); bottom.addWidget(self.export_btn)
        close = QPushButton('Schließen'); close.clicked.connect(self.accept); bottom.addWidget(close)
        lay.addLayout(bottom)

        self._fill_volumes(path)
        self.volume_box.currentIndexChanged.connect(self.volume_changed)

        start = path or (self.volumes[0]['path'] if self.volumes else '')
        if start:
            self.select_volume(start)
            self.open_path(start)
        else:
            self.summary.setText('Kein Laufwerk gefunden. Wähle einen Ordner mit DENONDJ2/egiWork.')
            self.export_btn.setEnabled(False)

    def _fill_volumes(self, path=''):
        self.volume_box.blockSignals(True)
        self.volume_box.clear(); self._combo_paths = []
        for v in self.volumes:
            self.volume_box.addItem(f"{v['name']} · {size_text(v['free'])} frei", v['path'])
            self._combo_paths.append(v['path'])
        if path and path not in self._combo_paths:
            self.volume_box.addItem(Path(path).name or path, path)
            self._combo_paths.append(path)
        if not self.volume_box.count():
            self.volume_box.addItem('– kein Laufwerk –', '')
        self.volume_box.blockSignals(False)

    def select_volume(self, path):
        index = self.volume_box.findData(path)
        if index >= 0:
            self.volume_box.blockSignals(True); self.volume_box.setCurrentIndex(index); self.volume_box.blockSignals(False)

    def volume_changed(self):
        path = self.volume_box.currentData()
        if path and path != self.path:
            self.open_path(path)

    def pick_folder(self):
        start = self.path or (self.volumes[0]['path'] if self.volumes else '/Volumes')
        chosen = QFileDialog.getExistingDirectory(self, 'Stick oder Bibliothek wählen', start)
        if not chosen: return
        self._fill_volumes(chosen); self.select_volume(chosen)
        self.open_path(chosen)

    def open_path(self, path):
        path = str(path)
        self.path = path
        self.update_eject()
        self.summary.setText('Bibliothek und Dateien werden gelesen …'); self.error.hide()
        library = None
        error = ''
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            try:
                library = mcx.read_legacy_library(path)
            except Exception as exc:
                error = str(exc)
            self.scan_files(path)
        finally:
            QApplication.restoreOverrideCursor()
        if library is None:
            self.library = None; self.by_id = {}; self.current_ids = []; self.current_tracks = []
            self.playlists.clear(); self.table.setRowCount(0)
            self.summary.setText(f'{path} · keine lesbare DENONDJ2-Bibliothek · {len(self.file_rows)} Dateien')
            self.pages.clear(); self.shown.clear()
            message = f'{error}\nErwartet wird ein Laufwerk oder Ordner mit DENONDJ2/egiWork/0.egi. Die Dateiliste bleibt verfügbar.'
            if self._file_scan_error:
                message += '\nDateiliste: ' + self._file_scan_error
            self.error.setText(message)
            self.error.show(); self.export_btn.setEnabled(False)
            self.tabs.setCurrentIndex(1)
            return
        self.library = library
        self.error.hide(); self.export_btn.setEnabled(True)
        self.by_id = {t['legacy_id']: t for t in library['tracks']}
        pages = ', '.join(f'{name}.egi {count}' for name, count in library['egi_pages'].items())
        if library.get('egi4_pages'):
            pages += f', 4.egi {library["egi4_pages"]}'
        self.summary.setText(f'{path} · {len(library["tracks"])} Tracks · {len(library["playlists"])} Playlists · '
                             f'{len(self.file_rows)} Dateien')
        self.pages.setText('Seiten: ' + pages)
        self.fill_playlists()
        self.volume_box.setToolTip(path)
        self.search.clear()

    def fill_playlists(self):
        self.playlists.blockSignals(True); self.playlists.clear()
        tracks = self.library['tracks'] if self.library else []
        self.playlists.addItem(QListWidgetItem(f'Alle Tracks  ({len(tracks)})'))
        self.playlists.item(0).setData(Qt.ItemDataRole.UserRole, ('all', None))
        for index, playlist in enumerate(self.library['playlists'] if self.library else []):
            item = QListWidgetItem(f'{playlist["name"]}  ({len(playlist["track_ids"])})')
            item.setData(Qt.ItemDataRole.UserRole, ('playlist', index))
            item.setToolTip(str(playlist.get('path') or playlist['name']))
            self.playlists.addItem(item)
        self.playlists.blockSignals(False)
        if self.playlists.count():
            self.playlists.setCurrentRow(0)

    def show_playlist(self, row):
        self.current_ids = []
        if self.library is None or row < 0:
            self.fill_rows(); return
        item = self.playlists.item(row)
        kind, index = item.data(Qt.ItemDataRole.UserRole)
        if kind == 'all':
            self.current_ids = [t['legacy_id'] for t in self.library['tracks']]
        else:
            self.current_ids = list(self.library['playlists'][index]['track_ids'])
        self.fill_rows()

    @staticmethod
    def _time(seconds):
        if seconds is None or seconds < 0: return ''
        return long_time(seconds)

    @staticmethod
    def _file_size(size):
        if size < 1024: return f'{size} B'
        if size < 1048576: return f'{size / 1024:.1f} KB'
        if size < 1073741824: return f'{size / 1048576:.1f} MB'
        return f'{size / 1073741824:.2f} GB'

    @staticmethod
    def _ticks(ticks):
        if ticks is None or ticks < 0: return ''
        return long_time(ticks / 900)

    def fill_rows(self):
        self.current_tracks = [self.by_id[i] for i in self.current_ids if i in self.by_id]
        self.table.setSortingEnabled(False)       # rows keep their place while they are filled
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(len(self.current_tracks))
        for row, track in enumerate(self.current_tracks):
            perf = track.get('performance') or {}
            beat = perf.get('beat') or {}
            hot = [self._ticks(x) for x in perf.get('hot_cues', []) if x >= 0]
            added = track.get('date_added')
            added_text = '.'.join(reversed(added.split('-'))) if added else ''
            where = str(track.get('path') or '')
            cue = perf.get('cue')
            # (text, sort key) per column; numbers sort as numbers, empty values last
            cells = [
                (str(row + 1), row), (str(track['legacy_id']), track['legacy_id']),
                (track['title'], track['title'].casefold()), (track['artist'], track['artist'].casefold()),
                (track['album'], track['album'].casefold()), (track['key'], track['key'] or '\uffff'),
                (f"{beat['bpm']:.2f}" if beat.get('bpm') else '', beat.get('bpm') or 1e12),
                (self._time(track['duration']), track['duration'] if track['duration'] is not None else 1e12),
                (self._ticks(cue), cue if cue is not None and cue >= 0 else 1e12),
                (' · '.join(hot) or ('—' if perf else ''), len(hot)),
                (added_text, added or '\uffff'), (where, where.casefold()),
            ]
            haystack = ' '.join([str(track['legacy_id']), track['title'], track['artist'], track['album'],
                                 track['genre'], track['key'], where, added_text, added or '']).casefold()
            for col, (text, key) in enumerate(cells):
                item = SortItem(text if text is not None else '')
                item.setData(SortItem.KEY, key)
                item.setToolTip(str(track.get('full_path') or where))
                if col == 0:
                    item.setData(SortItem.TRACK, row)
                    item.setData(SortItem.HAYSTACK, haystack)
                self.table.setItem(row, col, item)
        self.table.setUpdatesEnabled(True)
        self.table.setSortingEnabled(True)
        self.table.resizeColumnsToContents()
        title = self.TRACK_HEADERS.index('Titel')
        self.table.setColumnWidth(title, max(self.table.columnWidth(title), 220))
        self.filter_table()

    def _row_track(self, row):
        item = self.table.item(row, 0)
        index = item.data(SortItem.TRACK) if item is not None else None
        return self.current_tracks[index] if index is not None and 0 <= index < len(self.current_tracks) else None

    def filter_table(self, *_):
        query = self.search.text().strip().casefold()
        tokens = query.split()
        shown = 0
        rows = self.table.rowCount()
        for row in range(rows):
            item = self.table.item(row, 0)
            haystack = item.data(SortItem.HAYSTACK) if item is not None else ''
            visible = all(t in haystack for t in tokens)
            self.table.setRowHidden(row, not visible)
            shown += int(visible)
        self.shown.setText(f'{shown} von {rows}' if query else f'{rows} Tracks')

    def reveal_row(self, row, _column):
        track = self._row_track(row)
        path = track.get('full_path') if track else None
        if path and Path(path).exists():
            reveal(str(path))

    # ----- raw files on the stick -----
    def scan_files(self, path):
        self.file_rows = []
        self._file_haystacks = []
        self._file_scan_truncated = False
        self._file_scan_error = ''
        self.file_now.setText('Keine Datei gewählt'); self.file_reveal_btn.setEnabled(False)
        self.file_copy_btn.setEnabled(False)
        root = Path(path).expanduser()
        if not root.is_dir():
            self.fill_file_table()
            return
        root = root.resolve()
        skip_dirs = {'.Spotlight-V100', '.Trashes', '.fseventsd', 'System Volume Information',
                     '$RECYCLE.BIN', '__MACOSX'}
        limit = 50_000
        try:
            for dirpath, dirnames, filenames in os.walk(root, topdown=True, onerror=lambda _e: None,
                                                         followlinks=False):
                dirnames[:] = sorted(name for name in dirnames if name not in skip_dirs)
                for name in sorted(filenames):
                    if name == '.DS_Store' or name.startswith('._'):
                        continue
                    full = Path(dirpath) / name
                    try:
                        stat = full.stat()
                        if not full.is_file():
                            continue
                    except OSError:
                        continue
                    suffix = full.suffix.lower()
                    self.file_rows.append({
                        'name': name, 'full': str(full), 'rel': full.relative_to(root).as_posix(),
                        'type': suffix[1:].upper() if suffix else 'Datei', 'size': stat.st_size,
                        'modified': datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M'),
                        'audio': suffix in c.EXTS,
                    })
                    if len(self.file_rows) >= limit:
                        self._file_scan_truncated = True
                        break
                if self._file_scan_truncated:
                    break
        except Exception as exc:
            self._file_scan_error = str(exc)
        self.file_rows.sort(key=lambda row: (row['rel'].casefold(), row['rel']))
        self.fill_file_table()

    FILE_GROUPS = (('audio', 'Tracks'), ('other', 'Weitere Dateien'))

    def fill_file_table(self):
        self.file_tree.setUpdatesEnabled(False)
        self.file_tree.clearSelection()
        for group in self.file_groups.values():
            group.takeChildren()
        self._file_items = []
        self._file_haystacks = []
        children = {key: [] for key in self.file_groups}
        for index, record in enumerate(self.file_rows):
            item = QTreeWidgetItem([record['name'], record['type'], self._file_size(record['size']),
                                    record['modified'], record['rel']])
            item.setData(0, Qt.ItemDataRole.UserRole, index)
            item.setTextAlignment(2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            for col in range(5):
                item.setToolTip(col, record['full'])
            children['audio' if record['audio'] else 'other'].append(item)
            self._file_items.append(item)
            self._file_haystacks.append((record['name'] + ' ' + record['rel']).casefold())
        for key, items in children.items():
            self.file_groups[key].addChildren(items)
            self.file_groups[key].setHidden(not items)
        self.file_tree.setUpdatesEnabled(True)
        for col, width in enumerate((300, 70, 90, 140)):
            self.file_tree.setColumnWidth(col, width)
        tracks = len(children['audio'])
        self.tabs.setTabText(1, f'Dateien ({tracks} Tracks)' if tracks else f'Dateien ({len(self.file_rows)})')
        self.filter_files()
        self.file_copy_btn.setEnabled(bool(self.file_rows) and self.copy_thread is None)

    def filter_files(self, *_):
        query = self.file_search.text().strip().casefold()
        counts = {key: [0, 0] for key in self.file_groups}
        self.file_tree.setUpdatesEnabled(False)
        for index, record in enumerate(self.file_rows):
            visible = not query or query in self._file_haystacks[index]
            self._file_items[index].setHidden(not visible)
            count = counts['audio' if record['audio'] else 'other']
            count[0] += int(visible); count[1] += 1
        for key, label in self.FILE_GROUPS:
            shown, total = counts[key]
            self.file_groups[key].setText(0, f'{label}  ({shown} von {total})' if query else f'{label}  ({total})')
        self.file_tree.setUpdatesEnabled(True)
        shown = sum(count[0] for count in counts.values())
        text = f'{shown} von {len(self.file_rows)} Dateien'
        if self._file_scan_truncated:
            text += ' · Liste gekürzt'
        if self._file_scan_error:
            text += ' · ' + self._file_scan_error
        self.file_shown.setText(text)
        self.file_selection_changed()

    def _selected_file(self):
        selected = self._selected_files()
        return selected[0] if len(selected) == 1 else None

    def _selected_files(self):
        indices = sorted(item.data(0, Qt.ItemDataRole.UserRole) for item in self.file_tree.selectedItems()
                         if item.data(0, Qt.ItemDataRole.UserRole) is not None and not item.isHidden())
        return [self.file_rows[index] for index in indices if 0 <= index < len(self.file_rows)]

    def _visible_files(self):
        """Files that match the search, in both groups (a closed group still counts)."""
        return [record for index, record in enumerate(self.file_rows) if not self._file_items[index].isHidden()]

    def copy_scopes(self):
        scopes: list[tuple[str, list[dict]]] = []
        candidates = []
        selected = self._selected_files()
        if selected:
            candidates.append(('Auswahl', selected))
        visible = self._visible_files()
        searched = bool(self.file_search.text().strip())
        tracks = [record for record in visible if record['audio']]
        if tracks:
            candidates.append(('Gefundene Tracks' if searched else 'Alle Tracks', tracks))
        if visible:
            candidates.append(('Alle gefundenen Dateien' if searched else 'Alle Dateien', visible))
        seen = set()
        for label, records in candidates:
            key = frozenset(id(record) for record in records)
            if key in seen:
                continue
            seen.add(key)
            scopes.append((label, records))
        return scopes

    def default_copy_target(self):
        name = Path(self.path).name or 'Stick'
        base = Path.home() / 'Music' / f'SAPE-{name}-{datetime.now():%Y%m%d-%H%M}'
        candidate, number = base, 2
        while candidate.exists():
            candidate = base.with_name(f'{base.name}-{number}')
            number += 1
        return candidate

    def file_selection_changed(self):
        selected = self._selected_files()
        if not selected:
            self.file_now.setText('Keine Datei gewählt')
        elif len(selected) == 1:
            self.file_now.setText(selected[0]['rel'])
        else:
            self.file_now.setText(f'{len(selected)} Dateien ausgewählt')
        self.file_reveal_btn.setEnabled(len(selected) == 1)

    def file_double_clicked(self, item, _column):
        index = item.data(0, Qt.ItemDataRole.UserRole)   # None for a group header: Qt toggles it
        if index is not None and 0 <= index < len(self.file_rows):
            reveal(self.file_rows[index]['full'])

    def file_reveal_selected(self):
        record = self._selected_file()
        if record:
            reveal(record['full'])

    def copy_files_dialog(self):
        if self.copy_thread:
            return
        scopes = self.copy_scopes()
        if not scopes:
            QMessageBox.information(self, 'Kopieren', 'Keine Dateien gefunden.')
            return
        dialog = StickCopyDialog(self, self.path, scopes, self.default_copy_target())
        if not dialog.exec():
            return
        self.start_file_copy(dialog.records(), dialog.target_path(),
                             dialog.preserve.isChecked(), dialog.overwrite.isChecked())

    def start_file_copy(self, records, target, preserve, overwrite):
        if self.copy_thread or not records:
            return
        self.file_copy_btn.setEnabled(False)
        self.copy_thread = FileCopyThread(records, target, self.path, preserve, overwrite, self)
        self.update_eject()
        progress = QProgressDialog('Dateien werden kopiert …', 'Abbrechen', 0, 1000, self)
        self.copy_progress = progress
        progress.setWindowTitle('Auf Rechner kopieren')
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0); progress.setAutoClose(False); progress.setAutoReset(False)
        progress.setValue(0)
        progress.canceled.connect(self._copy_cancel)
        self.copy_thread.progressed.connect(self._copy_progress_changed)
        self.copy_thread.succeeded.connect(self._copy_done)
        self.copy_thread.failed.connect(self._copy_failed)
        self.copy_thread.finished.connect(self._copy_thread_finished)
        progress.show()
        self.copy_thread.start()

    def _copy_cancel(self):
        if self.copy_thread:
            self.copy_thread.stop_event.set()
        progress = self.copy_progress
        if progress:
            progress.setLabelText('Kopieren wird abgebrochen …')

    def _copy_progress_changed(self, done, total, rel):
        progress = self.copy_progress
        if progress is None:
            return
        value = 1000 if total <= 0 else max(0, min(1000, int(done * 1000 / total)))
        progress.setValue(value)
        if rel:
            progress.setLabelText(f'Kopiere {rel} …')

    def _copy_done(self, result):
        copied = int(result.get('copied') or 0)
        skipped = int(result.get('skipped') or 0)
        failed = list(result.get('failed') or [])
        cancelled = bool(result.get('cancelled'))
        target = str(result.get('target') or '')
        lines = []
        if cancelled:
            lines.append('Kopieren abgebrochen.')
        lines.append(f'{copied} Datei(en) kopiert.')
        if skipped:
            lines.append(f'{skipped} Datei(en) übersprungen (bereits vorhanden).')
        if failed:
            lines.append(f'{len(failed)} Datei(en) fehlgeschlagen.')
        if target:
            lines.append(f'Ziel: {target}')
        box = QMessageBox(self)
        box.setWindowTitle('Auf Rechner kopieren')
        box.setIcon(QMessageBox.Icon.Warning if failed else QMessageBox.Icon.Information)
        box.setText('Kopieren abgebrochen' if cancelled else 'Kopieren abgeschlossen')
        box.setInformativeText('\n'.join(lines))
        if failed:
            box.setDetailedText('\n'.join(f"{item.get('rel')}: {item.get('error')}" for item in failed[:50]))
        show = None
        if target and (copied or skipped or failed):
            show = box.addButton('Ziel im Finder zeigen', QMessageBox.ButtonRole.ActionRole)
        box.addButton('Schließen', QMessageBox.ButtonRole.AcceptRole)
        box.exec()
        if show is not None and box.clickedButton() is show:
            reveal(target)

    def _copy_failed(self, error):
        if self.copy_progress is not None:
            self.copy_progress.close()
        QMessageBox.warning(self, 'Auf Rechner kopieren', str(error))

    def _copy_thread_finished(self):
        thread = self.copy_thread
        self.copy_thread = None
        if thread is not None:
            thread.deleteLater()
        if self.copy_progress is not None:
            self.copy_progress.close()
            self.copy_progress = None
        self.file_copy_btn.setEnabled(bool(self.file_rows))
        self.update_eject()

    def eject_volume(self):
        """Mount point of the drive the shown folder lives on, if it is a removable volume."""
        return c.volume_for(self.path, self.volumes) if self.path else None

    def update_eject(self):
        volume = self.eject_volume()
        self.eject_btn.setEnabled(bool(volume) and self.copy_thread is None)
        self.eject_btn.setToolTip(f'{Path(volume).name} auswerfen' if volume else 'Nur für USB-Laufwerke')

    def request_eject(self):
        volume = self.eject_volume()
        if not volume or self.copy_thread: return
        self.eject_target = volume
        self.accept()

    def request_export(self):
        if not self.path: return
        self.export_target = self.path
        self.accept()


# ---------- main window ----------

class MainWindow(QMainWindow):
    def __init__(self, dbpath, data_dir):
        super().__init__()
        self.dbpath, self.data_dir = Path(dbpath), Path(data_dir)
        self.db = c.connect(self.dbpath)
        # settings live next to the library, so test instances never touch the real ones
        self.settings = QSettings(str(self.data_dir / 'settings.ini'), QSettings.Format.IniFormat)
        self.tracks, self.playlists, self.by_id, self.volumes = [], [], {}, []
        self.view, self.job, self.playing, self.wf = 'all', None, None, None
        self.background, self.closed, self.eject_proc = None, False, None
        self.hot = {}
        self.loop, self.cue_hold = None, False
        self.upkeep_done = set()
        self.undo_stack, self.last_sort_pid, self.sort_pop, self.backup_job = [], None, None, None
        self.setWindowTitle(f'SAPE {VERSION} — Standalone Player Engine')
        self.setAcceptDrops(True)
        self.build_ui(); self.build_menus()
        # own player engine (sape_deck): sample exact loops, CUE without delay, real samples for the zoom
        self.deck = Deck(self)
        volume = self.settings.value('player/volume', 80, int)
        self.deck.set_volume(volume / 100); self.volume.setValue(volume)
        self.deck.stateChanged.connect(self.playback_changed)
        self.deck.error.connect(lambda s: self.message('Wiedergabe: ' + s))
        self.detail.samples = self.deck.minmax
        self.timer = QTimer(self); self.timer.setInterval(16); self.timer.timeout.connect(self.tick)
        if Path('/Volumes').is_dir():
            self.watch = QFileSystemWatcher(['/Volumes'], self)
            self.watch.directoryChanged.connect(lambda *_: QTimer.singleShot(800, self.refresh_devices))
        self.refresh(first=True)
        self.restore()
        QTimer.singleShot(1500, self, self.fill_file_info)
        # automatic backup: shortly after the start, then checked every hour (due after 24 h with changes)
        self.backup_timer = QTimer(self); self.backup_timer.setInterval(3600 * 1000); self.backup_timer.timeout.connect(self.auto_backup)
        self.backup_timer.start(); QTimer.singleShot(5000, self, self.auto_backup)

    def fill_file_info(self):
        """Quiet upkeep, one task after the other, each at most once per session: bitrates for
        libraries from 0.4, beat phase and cue for analyses from SAPE <= 0.6.5."""
        if self.closed or self.background: return
        tasks = []
        if shutil.which('ffprobe') and c.needs_bitrates(self.db):
            tasks.append(('Dateiinfos (Qualität) ergänzen', 'Dateiinfos ergänzt.', c.fill_bitrates))
        if an.available() and an.needs_upgrade(self.db):
            tasks.append(('Analysen auffrischen (Beatgrid, Cue)', 'Analysen aufgefrischt.',
                          lambda db, pr, st: an.upgrade_analyses(db, progress=pr, stop=st)))
        tasks = [t for t in tasks if t[0] not in self.upkeep_done]
        if not tasks: return
        label, finished, fn = tasks[0]
        self.upkeep_done.add(label)
        job = Job(self.dbpath, label, fn, None); self.background = job
        job.progressed.connect(lambda d, n: not self.job and self.message(f'{label}: {d} / {n}'))
        def done(*_):
            self.background = None; job.wait()
            if not self.job: self.refresh(); self.message(finished)
            if not self.closed: QTimer.singleShot(0, self.fill_file_info)
        job.succeeded.connect(done); job.failed.connect(done); job.start()

    # ----- layout -----
    def build_ui(self):
        root = QWidget(); self.setCentralWidget(root)
        outer = QVBoxLayout(root); outer.setContentsMargins(0, 0, 0, 0); outer.setSpacing(0)
        top = QFrame(objectName='topbar'); th = QHBoxLayout(top); th.setContentsMargins(18, 10, 18, 10); th.setSpacing(10)
        mark = QLabel(objectName='brandMark')
        pm = QIcon(resource('packaging/SAPE.png')).pixmap(QSize(38, 38), self.devicePixelRatio())
        if pm.isNull(): mark.setText('◉')
        else: mark.setPixmap(pm)
        th.addWidget(mark)
        bv = QVBoxLayout(); bv.setSpacing(0); bv.addWidget(QLabel('SAPE', objectName='brand')); self.version_label = ClickLabel(f'STANDALONE PLAYER ENGINE · VERSION {VERSION}', objectName='brandSub')
        self.version_label.setCursor(Qt.CursorShape.PointingHandCursor); self.version_label.setToolTip('Änderungen in dieser Version anzeigen')
        self.version_label.clicked.connect(lambda: self.show_changelog()); bv.addWidget(self.version_label); th.addLayout(bv)
        th.addStretch(1)
        self.pill = QLabel(objectName='pill'); th.addWidget(self.pill)
        self.import_btn = QPushButton('＋  Importieren'); self.import_btn.setProperty('kind', 'primary'); self.import_btn.clicked.connect(self.import_folder)
        self.analyze_btn = QPushButton('⌁  Analysieren'); self.analyze_btn.clicked.connect(self.analyze_selected)
        self.export_btn = QPushButton('⇄  Export'); self.export_btn.clicked.connect(lambda: self.export_dialog())
        for b in (self.import_btn, self.analyze_btn, self.export_btn): th.addWidget(b)
        outer.addWidget(top)

        split = QSplitter(); self.split = split; split.setHandleWidth(1); split.setChildrenCollapsible(False)
        side = QFrame(objectName='sidebar'); sv = QVBoxLayout(side); sv.setContentsMargins(10, 12, 10, 10)
        self.nav = NavTree(); self.nav.itemClicked.connect(self.nav_clicked)
        self.nav.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu); self.nav.customContextMenuRequested.connect(self.nav_menu)
        self.nav.tracksDropped.connect(self.add_to_playlist); self.nav.filesDropped.connect(self.import_paths)
        self.nav.playlistMoved.connect(self.move_playlist)
        self.nav.leaveRequested.connect(self.focus_table); self.nav.activated.connect(self.nav_activated)
        self.nav.currentItemChanged.connect(self.nav_current)
        self.building_nav = False
        self.nav.itemExpanded.connect(self.nav_toggled); self.nav.itemCollapsed.connect(self.nav_toggled)
        sv.addWidget(self.nav, 1)
        nb = QHBoxLayout(); a = QPushButton('＋ Playlist'); a.clicked.connect(lambda: self.new_playlist()); s = QPushButton('⌁ Smart'); s.clicked.connect(lambda: self.new_playlist(smart=True))
        nb.addWidget(a); nb.addWidget(s); sv.addLayout(nb)
        note = QLabel('LOCAL FIRST · Keine Cloud'); note.setStyleSheet(f"color:{C['gold']}; font-size:10px; letter-spacing:1px; padding:6px 2px 0;"); sv.addWidget(note)
        split.addWidget(side)

        main = QWidget(); mv = QVBoxLayout(main); mv.setContentsMargins(16, 18, 16, 0); mv.setSpacing(6)
        head = QHBoxLayout(); hv = QVBoxLayout(); hv.setSpacing(2)
        self.eyebrow = QLabel(objectName='eyebrow'); self.title = QLabel(objectName='viewTitle'); self.stats = QLabel(objectName='stats')
        hv.addWidget(self.eyebrow); hv.addWidget(self.title); hv.addWidget(self.stats); head.addLayout(hv, 1)
        self.rules_btn = QPushButton('Regeln…'); self.rules_btn.clicked.connect(lambda: self.edit_rules(self.view))
        self.rename_btn = QPushButton('Umbenennen'); self.rename_btn.clicked.connect(lambda: self.rename_playlist(self.view))
        self.delete_btn = QPushButton('Löschen'); self.delete_btn.clicked.connect(lambda: self.delete_playlist(self.view))
        for b in (self.rules_btn, self.rename_btn, self.delete_btn): head.addWidget(b, 0, Qt.AlignmentFlag.AlignBottom)
        mv.addLayout(head)
        bar = QHBoxLayout()
        self.search = QLineEdit(objectName='search'); self.search.setPlaceholderText('⌕  Titel, Künstler, Genre, Tags, Tonart (8A), Ordner, Datum suchen …'); self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.search_changed); bar.addWidget(self.search, 1)
        self.search.installEventFilter(self)      # ↓/Enter: into the list, Esc: clear
        self.sel_info = QLabel(); self.sel_info.setProperty('role', 'hint'); bar.addWidget(self.sel_info)
        mv.addLayout(bar)
        self.model = TrackModel(); self.proxy = TrackProxy(); self.proxy.setSourceModel(self.model)
        self.table = TrackTable(); self.table.setModel(self.proxy); self.table.setItemDelegateForColumn(COL['key'], KeyDelegate(self.table))
        self.energy_delegate = EnergyDelegate(self.table); self.energy_delegate.clicked.connect(lambda tid, n: self.set_energy(n, [tid]))
        self.table.setItemDelegateForColumn(COL['energy'], self.energy_delegate)
        self.table.setItemDelegateForColumn(COL['path'], ElideMiddleDelegate(self.table))
        inline = InlineDelegate(self.table, self.suggestions)
        for key in INLINE: self.table.setItemDelegateForColumn(COL[key], inline)
        self.model.edited.connect(self.inline_edit)
        hh = self.table.horizontalHeader()
        for i, (_, key, w) in enumerate(COLUMNS): hh.resizeSection(i, w)
        # The location column takes the free width; on a narrow window the table scrolls sideways
        # instead of squeezing the titles.
        hh.setStretchLastSection(True); hh.setMinimumSectionSize(30)
        hh.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu); hh.customContextMenuRequested.connect(self.column_menu)
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        hh.sortIndicatorChanged.connect(lambda *_: self.update_reorder())
        self.table.selectionModel().selectionChanged.connect(lambda *_: self.selection_changed())
        self.table.playRequested.connect(self.play_selected); self.table.playPause.connect(self.play_pause)
        self.table.removeRequested.connect(self.remove_selected)
        self.table.navRequested.connect(self.focus_nav); self.table.sortRequested.connect(self.sort_popup)
        self.table.moveRequested.connect(self.move_selected); self.table.filesDropped.connect(self.import_paths)
        self.table.revealRequested.connect(self.reveal_selected)
        self.table.reorderDropped.connect(self.reorder_drop); self.table.jumpRequested.connect(self.jump)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu); self.table.customContextMenuRequested.connect(self.table_menu)
        mv.addWidget(self.table, 1)
        split.addWidget(main); split.setStretchFactor(1, 1); split.setSizes([270, 1100])
        outer.addWidget(split, 1)

        player = QFrame(objectName='player'); pv = QVBoxLayout(player); pv.setContentsMargins(16, 10, 16, 10); pv.setSpacing(8)
        self.detail = DetailWave(); self.detail.seek.connect(self.seek); self.detail.menuAt.connect(self.wave_menu); pv.addWidget(self.detail)
        self.overview = OverviewWave(); self.overview.seek.connect(self.seek); self.overview.setFixedHeight(40); pv.addWidget(self.overview)
        row = QHBoxLayout(); row.setSpacing(12)
        nv = QVBoxLayout(); nv.setSpacing(1)
        self.now_title = QLabel('Kein Track geladen', objectName='nowTitle'); self.now_artist = QLabel('Doppelklick oder Enter zum Vorhören', objectName='nowArtist')
        self.wave_info = QLabel('', objectName='waveInfo')
        for w in (self.now_title, self.now_artist, self.wave_info): w.setMinimumWidth(10); nv.addWidget(w)
        nw = QWidget(); nw.setLayout(nv); nw.setMinimumWidth(160); row.addWidget(nw, 2)
        # CUE like on the MCX8000: playing -> back to the cue; on the cue -> plays while held;
        # paused elsewhere -> the cue moves here
        self.cue_btn = QPushButton('CUE'); self.cue_btn.setProperty('kind', 'cue')
        self.cue_btn.pressed.connect(self.cue_down); self.cue_btn.released.connect(self.cue_up)
        self.cue_btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.cue_btn.customContextMenuRequested.connect(lambda _pos: self.cue_menu())
        self.play_btn = QPushButton('▶'); self.play_btn.setProperty('kind', 'transport'); self.play_btn.clicked.connect(self.play_pause); self.play_btn.setToolTip('Abspielen / Pause (Leertaste)')
        row.addWidget(self.cue_btn); row.addWidget(self.play_btn)
        self.time = QLabel('0:00.000 / 0:00', objectName='time'); self.time.setFixedWidth(140); row.addWidget(self.time)
        # hot cues 1-8 like the MCX8000 pads: empty pad sets, set pad jumps, Shift+click or right click deletes
        pads = QHBoxLayout(); pads.setSpacing(4); self.hot_btns = []
        for slot in range(1, c.HOT_CUES + 1):
            b = QPushButton(str(slot)); b.setProperty('kind', 'hot'); b.setFixedSize(30, 28)
            b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            b.clicked.connect(lambda _=False, s=slot: self.hot_cue(s, bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)))
            b.customContextMenuRequested.connect(lambda _pos, s=slot: self.hot_menu(s))
            pads.addWidget(b); self.hot_btns.append(b)
            sc = QShortcut(QKeySequence(str(slot)), self); sc.activated.connect(lambda s=slot: self.hot_cue(s))
        self.quantize_btn = QPushButton('Q'); self.quantize_btn.setProperty('kind', 'quantize'); self.quantize_btn.setCheckable(True); self.quantize_btn.setFixedSize(30, 28)
        self.quantize_btn.setChecked(self.settings.value('player/quantize', True, bool))
        self.quantize_btn.setToolTip('Quantisieren: Cue, Hot Cues und Loops rasten auf den nächsten Beat ein')
        self.quantize_btn.toggled.connect(lambda on: self.settings.setValue('player/quantize', on))
        pads.addSpacing(6); pads.addWidget(self.quantize_btn)
        # loops 4/8/16/32 beats: a size sets a loop here, the lit size leaves it, L = reloop/exit
        cap = QLabel('LOOP'); cap.setStyleSheet(f"color:{C['faint']}; font-size:10px; font-weight:600;")
        pads.addSpacing(10); pads.addWidget(cap); self.loop_btns = {}
        for beats in c.LOOP_BEATS:
            b = QPushButton(str(beats)); b.setProperty('kind', 'hot'); b.setFixedSize(30, 28)
            b.clicked.connect(lambda _=False, n=beats: self.loop_button(n))
            b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda _pos: self.loop_menu())
            pads.addWidget(b); self.loop_btns[beats] = b
        QShortcut(QKeySequence('L'), self).activated.connect(self.reloop)
        # the transport keeps the keyboard focus in the track list (Space = play/pause there)
        for b in (self.cue_btn, self.play_btn, self.quantize_btn, *self.hot_btns, *self.loop_btns.values()):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        row.addLayout(pads)
        row.addStretch(1)
        self.volume = QSlider(Qt.Orientation.Horizontal); self.volume.setRange(0, 100); self.volume.setFixedWidth(90)
        self.volume.valueChanged.connect(lambda v: (self.deck.set_volume(v / 100), self.settings.setValue('player/volume', v)))
        row.addWidget(QLabel('🔈')); row.addWidget(self.volume)
        pv.addLayout(row)
        outer.addWidget(player)

        sb = self.statusBar(); self.status_text = QLabel('Bereit.'); sb.addWidget(self.status_text, 1)
        self.progress = QProgressBar(); self.progress.setFixedWidth(220); self.progress.setTextVisible(False); self.progress.hide(); sb.addPermanentWidget(self.progress)
        self.cancel_btn = QPushButton('Abbrechen'); self.cancel_btn.hide(); self.cancel_btn.clicked.connect(self.cancel_job); sb.addPermanentWidget(self.cancel_btn)

    def build_menus(self):
        mb = self.menuBar()
        def act(menu, text, slot, key=None, checkable=False):
            a = QAction(text, self); a.triggered.connect(slot)
            if key: a.setShortcut(QKeySequence(key))
            a.setCheckable(checkable); menu.addAction(a); return a
        m = mb.addMenu('Datei')
        act(m, 'Ordner importieren …', self.import_folder, 'Ctrl+O'); act(m, 'Dateien importieren …', self.import_files, 'Ctrl+Shift+O')
        m.addSeparator(); act(m, 'Export / USB synchronisieren …', lambda: self.export_dialog(), 'Ctrl+E')
        act(m, 'Playlists als M3U exportieren …', lambda: self.m3u_dialog(), 'Ctrl+Shift+E')
        act(m, 'Stick / Dateien ansehen …', lambda: self.stick_dialog())
        m.addSeparator(); act(m, 'Bibliothek jetzt sichern', lambda: self.backup_now())
        act(m, 'Sicherungen …', self.backup_dialog)
        m.addSeparator(); q = act(m, 'SAPE beenden', self.close, 'Ctrl+Q'); q.setMenuRole(QAction.MenuRole.QuitRole)
        m = mb.addMenu('Bearbeiten')
        self.undo_act = act(m, 'Rückgängig', self.undo, QKeySequence.StandardKey.Undo); self.undo_act.setEnabled(False)
        m.addSeparator()
        act(m, 'Track bearbeiten …', self.edit_track, 'Ctrl+I'); act(m, 'Suchen', lambda: (self.search.setFocus(), self.search.selectAll()), 'Ctrl+F')
        act(m, 'Im Finder zeigen', self.reveal_selected, 'Ctrl+Shift+R')
        en = m.addMenu('Energy  (E, dann 0–5)')
        for n in range(6): en.addAction('●' * n + '○' * (5 - n) + f'   ({n})', lambda n=n: self.set_energy(n))
        m.addSeparator(); act(m, 'Aus Bibliothek entfernen …', self.delete_tracks)
        m = mb.addMenu('Playlist')
        act(m, 'Neue Playlist …', lambda: self.new_playlist(), 'Ctrl+N'); act(m, 'Neue Smart-Playlist …', lambda: self.new_playlist(smart=True), 'Ctrl+Shift+N')
        m.addSeparator(); act(m, 'Auswahl einsortieren …  (→)', self.sort_popup)
        self.quick_menu = m.addMenu('Sofort einsortieren (Schnelltasten)')
        self.quick_menu.aboutToShow.connect(self.fill_quick_menu)
        self.advance_act = act(m, 'Nach dem Einsortieren zum nächsten Track', lambda on: self.settings.setValue('sort/advance', on), checkable=True)
        self.advance_act.setChecked(self.settings.value('sort/advance', True, bool))
        m.addSeparator(); act(m, 'Sortierlogiken für den Export …', self.sort_logics_dialog)
        act(m, 'Playlists aus Ordnern anlegen …', self.playlists_from_folders)
        m = mb.addMenu('Analyse')
        act(m, 'Auswahl analysieren …', self.analyze_selected, 'Ctrl+Shift+A'); act(m, 'Alle nicht analysierten analysieren', self.analyze_missing)
        m.addSeparator(); self.auto_act = act(m, 'Nach Import automatisch analysieren', lambda on: self.settings.setValue('analysis/auto', on), checkable=True)
        self.auto_act.setChecked(self.settings.value('analysis/auto', True, bool))
        m = mb.addMenu('Wiedergabe')
        act(m, 'Abspielen / Pause', self.play_pause); act(m, 'Zum Cue', self.go_to_cue)
        act(m, 'Cue hier setzen', lambda: self.playing and self.set_cue(self.placed(self.deck.position())))
        act(m, 'Automatischen Cue nehmen', lambda: self.set_cue(None))
        m.addSeparator(); act(m, 'Zurück in den Loop / Loop verlassen  (L)', self.reloop)
        act(m, '8 Beats zurück  (⇧←)', lambda: self.jump(-8)); act(m, '8 Beats vor  (⇧→)', lambda: self.jump(8))
        m = mb.addMenu('Hilfe')
        act(m, 'Tastatur …', lambda: KeysDialog(self).exec())
        act(m, f'Änderungen (Version {VERSION}) …', lambda: self.show_changelog())
        about = act(m, 'Über SAPE …', self.about); about.setMenuRole(QAction.MenuRole.AboutRole)
        # ⌘1–⌘9: straight into the playlist with that quick key; E then 0–5: energy (the digits alone are the hot cues)
        for n in c.QUICK_KEYS:
            QShortcut(QKeySequence(f'Ctrl+{n}'), self).activated.connect(lambda n=n: self.quick_sort(n))
        for n in range(6):
            QShortcut(QKeySequence(f'E, {n}'), self).activated.connect(lambda n=n: self.set_energy(n))

    def show_changelog(self, updated_from=None):
        dlg = getattr(self, 'changelog_dlg', None)
        if dlg is None or not dlg.isVisible():
            dlg = self.changelog_dlg = ChangelogDialog(self, updated_from)
        dlg.show(); dlg.raise_(); dlg.activateWindow()
        return dlg

    def whats_new(self):
        """Once after an update (or the first start of a version): show the change list."""
        last = self.settings.value('app/version', '', str)
        if last == VERSION: return None
        self.settings.setValue('app/version', VERSION); self.settings.sync()
        if last and _version_key(last) > _version_key(VERSION): return None   # an older build started again
        return self.show_changelog(updated_from=last)

    def about(self):
        QMessageBox.about(self, 'Über SAPE', f'<b>SAPE {VERSION}</b><br>Standalone Player Engine<br><br>'
                          'Bibliothek, Analyse und USB-Export für den Denon MCX8000.<br>'
                          'Änderungen: Hilfe → Änderungen oder Klick auf die Version oben links.<br><br>'
                          'Open Source unter der MIT-Lizenz: github.com/manueo/sape')

    # ----- data -----
    def refresh(self, first=False):
        keep = set(self.table.selected_ids()) if not first else set()
        self.tracks = [c.decorate(r) for r in self.db.execute(c.TRACK_LIST + ' ORDER BY t.id DESC')]
        self.by_id = {t['id']: t for t in self.tracks}
        self.load_playlists()
        for t in self.tracks: t['playlists'] = ' · '.join(sorted(self.track_playlists.get(t['id'], []), key=str.casefold))
        self.volumes = c.volumes()
        if isinstance(self.view, int) and not self.playlist(self.view): self.view = 'all'
        self.build_nav(); self.show_view(keep)
        ok = an.available()
        self.pill.setText(' · '.join(['LOCAL', 'FFMPEG' if shutil.which('ffmpeg') else 'OHNE FFMPEG', 'ANALYSE' if ok else 'KEINE ANALYSE']))
        self.pill.setProperty('state', 'on' if ok else 'off'); self.pill.setToolTip(an.missing_reason() or 'Analyse bereit.')
        self.pill.style().unpolish(self.pill); self.pill.style().polish(self.pill)

    def load_playlists(self):
        """Playlists as a tree: track_ids = own tracks, all_ids = own plus everything below (what the view
        shows), path = 'Techno › Raw', children = direct sub-playlists."""
        rows = [dict(p) for p in self.db.execute('SELECT * FROM playlists ORDER BY name COLLATE NOCASE,id')]
        by = {p['id']: p for p in rows}
        for p in rows:
            p['track_ids'] = [t['id'] for t in c.playlist_tracks(self.db, p['id'])]
            p['children'] = [q['id'] for q in rows if q['parent_id'] == p['id']]
        def path(p):
            names, seen = [], set()
            while p and p['id'] not in seen: seen.add(p['id']); names.append(p['name']); p = by.get(p['parent_id'])
            return ' › '.join(reversed(names))
        def deep(p, seen):
            out = list(p['track_ids'])
            for child in p['children']:
                if child not in seen: seen.add(child); out += deep(by[child], seen)
            return out
        for p in rows:
            p['path'] = path(p); p['all_ids'] = list(dict.fromkeys(deep(p, {p['id']})))
            p['depth'] = p['path'].count(' › ')
        self.playlists = rows
        self.track_playlists = {}      # track id -> paths of the normal playlists it is in
        for p in rows:
            if not p['smart']:
                for tid in p['track_ids']: self.track_playlists.setdefault(tid, []).append(p['path'])

    def playlist_order(self):
        """Playlists in tree order (parents before their children)."""
        out = []
        def walk(parent):
            for p in self.playlists:
                if p['parent_id'] == parent: out.append(p); walk(p['id'])
        walk(None)
        return out

    def move_playlist(self, pid, parent):
        p = self.playlist(pid)
        try: c.move_playlist(self.db, pid, parent)
        except ValueError as e: self.message(str(e)); return
        self.refresh()
        self.message(f"„{p['name']}“ → {self.playlist(parent)['path'] if parent else 'oberste Ebene'}")

    def nav_toggled(self, item):
        if self.building_nav: return
        d = item.data(0, TRACK_ROLE)
        if not d or d[0] != 'playlist': return
        collapsed = set(self.collapsed_playlists())
        (collapsed.add if not item.isExpanded() else collapsed.discard)(d[1])
        self.settings.setValue('nav/collapsed', ','.join(map(str, sorted(collapsed))))

    def collapsed_playlists(self):
        return [int(x) for x in str(self.settings.value('nav/collapsed', '') or '').split(',') if x.strip().isdigit()]

    def refresh_devices(self):
        self.volumes = c.volumes(); self.build_nav()

    def playlist(self, pid): return next((p for p in self.playlists if p['id'] == pid), None)

    def build_nav(self):
        self.nav.clear()
        def header(text):
            it = QTreeWidgetItem([text]); it.setFlags(Qt.ItemFlag.NoItemFlags)
            f = QFont(self.nav.font()); f.setPointSizeF(max(8.0, f.pointSizeF() - 3)); f.setBold(True); f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.2)
            it.setFont(0, f); it.setForeground(0, QColor(sape_theme.C['muted'])); self.nav.addTopLevelItem(it); return it
        self.building_nav = True
        header('BIBLIOTHEK')
        counts = {key: len(self.view_rows(key)) for key, _ in VIEWS}
        for key, text in VIEWS:
            it = QTreeWidgetItem([text, str(counts[key])]); it.setData(0, TRACK_ROLE, ('view', key, False)); self.nav.addTopLevelItem(it)
        head = header('PLAYLISTS'); head.setData(0, TRACK_ROLE, ('header', 'playlists', False))
        head.setToolTip(0, 'Playlist hierher ziehen: zurück auf die oberste Ebene')
        collapsed = set(self.collapsed_playlists()); folders = []
        def walk(parent_id, node):
            for p in self.playlists:
                if p['parent_id'] != parent_id: continue
                icon = '⌁  ' if p['smart'] else ('▤  ' if p['children'] else '▱  ')
                key = f"{quick_text(p['quick_key'])}   " if p.get('quick_key') and not p['smart'] else ''
                it = QTreeWidgetItem([icon + p['name'], key + str(len(p['all_ids']))])
                it.setData(0, TRACK_ROLE, ('playlist', p['id'], bool(p['smart'])))
                tip = 'Smart-Playlist' if p['smart'] else 'Tracks hierher ziehen · Playlist auf eine andere ziehen zum Einsortieren'
                if key: tip += f"\nSchnelltaste {key.strip()}: gewählte Tracks sofort hierher"
                if key: it.setForeground(1, QColor(sape_theme.C['gold']))
                if p['children']: tip = f"{p['path']}: {len(p['track_ids'])} eigene Tracks, zusammen mit den Unterplaylists {len(p['all_ids'])}\n" + tip
                it.setToolTip(0, tip)
                node.addChild(it); walk(p['id'], it)
                if p['children']: folders.append((it, p['id'] not in collapsed))
        walk(None, self.nav.invisibleRootItem())
        if not self.playlists:
            it = QTreeWidgetItem(['   Noch keine Playlist']); it.setFlags(Qt.ItemFlag.NoItemFlags); self.nav.addTopLevelItem(it)
        header('GERÄTE')
        for v in self.volumes:
            it = QTreeWidgetItem(['▭  ' + v['name'], '']); it.setData(0, TRACK_ROLE, ('device', v['path'], False))
            it.setToolTip(0, f"{v['path']} · {size_text(v['free'])} frei – klicken zum Ansehen"); self.nav.addTopLevelItem(it)
            # free space like Finder (decimal GB), short so the sidebar keeps room for the names; ⏏ like Finder
            cell = QWidget(); row = QHBoxLayout(cell); row.setContentsMargins(0, 0, 0, 0); row.setSpacing(2)
            row.addWidget(QLabel(f"{v['free'] / 1e9:.0f} GB"))
            eject = QToolButton(objectName='eject'); eject.setText('⏏'); eject.setToolTip(f"{v['name']} auswerfen")
            eject.clicked.connect(lambda _=False, p=v['path']: self.eject(p)); row.addWidget(eject)
            self.nav.setItemWidget(it, 1, cell); cell.ensurePolished()
            # The column sizes itself from this, not from the widget; +10 for the item padding (theme: 4px each side).
            it.setSizeHint(1, QSize(cell.sizeHint().width() + 10, cell.sizeHint().height()))
        if not self.volumes:
            it = QTreeWidgetItem(['   Kein USB-Laufwerk']); it.setFlags(Qt.ItemFlag.NoItemFlags); self.nav.addTopLevelItem(it)
        self.nav.expandAll()
        for it, open_ in folders: it.setExpanded(open_)
        self.building_nav = False; self.select_nav(); self.nav.restore_mark()

    def _nav_items(self):
        out, stack = [], [self.nav.invisibleRootItem()]
        while stack:
            it = stack.pop()
            for i in range(it.childCount()): out.append(it.child(i)); stack.append(it.child(i))
        return out

    def select_nav(self):
        for it in self._nav_items():
            d = it.data(0, TRACK_ROLE)
            if d and d[0] in ('view', 'playlist') and d[1] == self.view:
                self.nav.setCurrentItem(it); return

    def view_rows(self, view):
        if view == 'all': return self.tracks
        if view == 'recent':
            now = datetime.now(timezone.utc)
            return [t for t in self.tracks if (now - datetime.fromisoformat(t['added'])).days < 7]
        if view == 'missing': return [t for t in self.tracks if t['missing']]
        if view == 'unanalyzed': return [t for t in self.tracks if t['analysis'] != 'ok']
        if view == 'unsorted': return [t for t in self.tracks if t['id'] not in self.track_playlists]
        p = self.playlist(view)
        return [self.by_id[i] for i in p['all_ids'] if i in self.by_id] if p else []

    def show_view(self, keep=()):
        rows = [dict(t) for t in self.view_rows(self.view)]
        self.model.set_rows(rows)
        p = self.playlist(self.view) if isinstance(self.view, int) else None
        eyebrow = ('SMART PLAYLIST' if p['smart'] else 'PLAYLIST') if p else 'COLLECTION'
        if p and p['children']: eyebrow += f" · MIT {len(p['children'])} UNTERPLAYLIST{'S' if len(p['children']) > 1 else ''}"
        if p and p['depth']: eyebrow += ' · IN ' + p['path'].rsplit(' › ', 1)[0].upper()
        self.eyebrow.setText(eyebrow)
        self.title.setText(p['name'] if p else dict(VIEWS)[self.view].split('  ', 1)[1])
        for b in (self.rename_btn, self.delete_btn): b.setVisible(bool(p))
        self.rules_btn.setVisible(bool(p and p['smart']))
        if keep:
            sm = self.table.selectionModel()
            for r in range(self.proxy.rowCount()):
                if self.proxy.index(r, 0).data(TRACK_ROLE)['id'] in keep:
                    sm.select(self.proxy.index(r, 0), QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        self.update_stats(); self.update_reorder(); self.selection_changed()

    def update_stats(self):
        rows = [self.proxy.index(r, 0).data(TRACK_ROLE) for r in range(self.proxy.rowCount())]
        text = f"{len(rows)} Tracks · {long_time(sum(t['duration'] or 0 for t in rows))} · {size_text(sum(t['bytes'] or 0 for t in rows))}"
        if isinstance(self.view, int) and self.playlist(self.view):
            order = c.effective_sort(self.db, self.view)
            if order['keys']: text += f" · beim Export sortiert: {order['name']}"
        self.stats.setText(text)

    def set_view(self, view):
        if view == self.view: return
        self.view = view; self.search.blockSignals(True); self.search.clear(); self.proxy.set_search(''); self.search.blockSignals(False)
        self.table.clearSelection()
        if isinstance(view, int): self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.show_view(); self.select_nav()

    def search_changed(self, text):
        self.proxy.set_search(text); self.update_stats(); self.update_reorder()

    def update_reorder(self):
        p = self.playlist(self.view) if isinstance(self.view, int) else None
        hh = self.table.horizontalHeader()
        self.table.reorder_enabled = bool(p and not p['smart'] and not p['children'] and not self.search.text().strip()
                                          and hh.sortIndicatorSection() == 0 and hh.sortIndicatorOrder() == Qt.SortOrder.AscendingOrder)

    def selection_changed(self):
        n = len(self.table.selected_ids())
        self.sel_info.setText(f'{n} ausgewählt' if n else 'Ziehen: Tracks → Playlist · Dateien → Fenster')
        self.analyze_btn.setEnabled(an.available() and not self.job)

    def message(self, text): self.status_text.setText(text)

    # ----- jobs -----
    def run_job(self, label, fn, on_done):
        if self.job:
            QMessageBox.information(self, 'SAPE', f'„{self.job.label}“ läuft noch. Bitte warten oder abbrechen.'); return False
        job = Job(self.dbpath, label, fn, on_done); self.job = job
        job.progressed.connect(self._job_progress); job.succeeded.connect(self._job_ok); job.failed.connect(self._job_failed)
        self.progress.setRange(0, 0); self.progress.show(); self.cancel_btn.show(); self.cancel_btn.setEnabled(True)
        for b in (self.import_btn, self.analyze_btn, self.export_btn): b.setEnabled(False)
        self.message(label + ' …'); job.start(); return True

    def _job_progress(self, done, total):
        if self.job:
            self.progress.setRange(0, max(1, total)); self.progress.setValue(done)
            self.message(f'{self.job.label}: {done} / {total}')

    def _job_end(self):
        job, self.job = self.job, None
        job.wait(); self.progress.hide(); self.cancel_btn.hide()
        for b in (self.import_btn, self.export_btn): b.setEnabled(True)
        self.refresh(); return job

    def _job_ok(self, result):
        job = self._job_end(); self.message(job.label + ' abgeschlossen.')
        if job.on_done: job.on_done(result)

    def _job_failed(self, error):
        job = self._job_end(); self.message(job.label + ' fehlgeschlagen.')
        QMessageBox.warning(self, job.label, error)

    def cancel_job(self):
        if self.job: self.job.stop.set(); self.cancel_btn.setEnabled(False); self.message(self.job.label + ': wird abgebrochen …')

    def report(self, title, r, eject=None):
        names = {'added': 'Neu', 'updated': 'Aktualisiert', 'duplicates': 'Bereits vorhanden / Duplikate', 'analyzed': 'Analysiert',
                 'path': 'Ziel', 'tracks': 'Tracks', 'copied': 'Kopiert', 'converted': 'Konvertiert', 'skipped': 'Unverändert',
                 'existing_tracks': 'Bestehende Tracks', 'already_present': 'Bereits vorhanden',
                 'playlists': 'Playlists', 'replaced': 'Vorherige DENONDJ2-Bibliothek ersetzt', 'message': 'Hinweis'}
        lines = [f'{names[k]}: {"Ja" if v is True else "Nein" if v is False else v}'
                 for k, v in r.items() if k in names]
        details = [f"Fehler: {e}" for e in r.get('errors', [])] + [f"Formatwarnung: {w}" for w in r.get('warnings', [])]
        box = QMessageBox(self); box.setWindowTitle(title); box.setText(title)
        box.setInformativeText('\n'.join(lines) + (f"\n\n{len(details)} Hinweis(e) – siehe Details." if details else ''))
        if details: box.setDetailedText('\n'.join(details))
        box.setIcon(QMessageBox.Icon.Warning if r.get('errors') else QMessageBox.Icon.Information)
        # After an export to a stick the next step is taking it to the MCX8000.
        out = box.addButton(f'⏏  {Path(eject).name} auswerfen', QMessageBox.ButtonRole.ActionRole) if eject else None
        if out: box.addButton(QMessageBox.StandardButton.Ok)
        box.exec()
        if out is not None and box.clickedButton() is out: self.eject(eject)

    # ----- import / analysis / export -----
    def import_folder(self):
        d = QFileDialog.getExistingDirectory(self, 'Musikordner importieren', self.settings.value('dirs/import', str(Path.home() / 'Music')))
        if d: self.settings.setValue('dirs/import', d); self.import_paths([d])

    def import_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, 'Audiodateien importieren', self.settings.value('dirs/import', str(Path.home() / 'Music')), AUDIO_FILTER)
        if files: self.settings.setValue('dirs/import', str(Path(files[0]).parent)); self.import_paths(files)

    def import_paths(self, paths):
        def done(r):
            todo = [i for i in dict.fromkeys(r['ids']) if self.by_id.get(i, {}).get('analysis') != 'ok']
            if todo and self.auto_act.isChecked() and an.available():
                rng = an.BPM_RANGES.get(self.settings.value('analysis/range', 'auto'))
                self.run_job('Audioanalyse', lambda db, pr, st: an.analyze_tracks(db, todo, rng, pr, stop=st),
                             lambda a: self.report('Import abgeschlossen', {**r, 'analyzed': a['analyzed'], 'errors': r['errors'] + a['errors']}))
            else: self.report('Import abgeschlossen', r)
        self.run_job('Import', lambda db, pr, st: c.import_paths(db, paths, pr, st), done)

    def analyze(self, ids):
        if not an.available(): QMessageBox.warning(self, 'Analyse', 'Analyse nicht verfügbar: ' + an.missing_reason()); return
        if not ids: self.message('Keine Tracks ausgewählt.'); return
        d = AnalysisDialog(self, len(ids), self.settings)
        if not d.exec(): return
        rng_key = d.range.currentData()
        self.settings.setValue('analysis/range', rng_key); self.settings.setValue('analysis/auto', d.auto.isChecked()); self.auto_act.setChecked(d.auto.isChecked())
        if d.only.isChecked(): ids = [i for i in ids if self.by_id.get(i, {}).get('analysis') != 'ok']
        if not ids: self.message('Alle gewählten Tracks sind bereits analysiert.'); return
        self.run_job('Audioanalyse', lambda db, pr, st: an.analyze_tracks(db, ids, an.BPM_RANGES[rng_key], pr, stop=st),
                     lambda r: (self.reload_wave(), self.report('Analyse abgeschlossen', r)))

    def analyze_selected(self):
        self.analyze(self.table.selected_ids() or [self.proxy.index(r, 0).data(TRACK_ROLE)['id'] for r in range(self.proxy.rowCount())])

    def analyze_missing(self):
        self.analyze([t['id'] for t in self.tracks if t['analysis'] != 'ok'])

    def export_dialog(self, target='', preselect=None):
        if not self.playlists: QMessageBox.information(self, 'Export', 'Lege zuerst eine Playlist an.'); return
        if preselect is None: preselect = [self.view] if isinstance(self.view, int) else []
        mode = self.settings.value('export/mode', 'native')
        # Never remember a destructive replacement. The old library is moved to
        # the stick's trash, but the user should still confirm it for every export.
        d = ExportDialog(self, self.db, self.playlists, self.volumes, target, preselect, mode=mode, replace=False)
        if not d.exec(): return
        tgt, ids, conv, order = d.target.text().strip(), d.ids(), d.convert.isChecked(), d.sort_override()
        vol = c.volume_for(tgt, self.volumes)
        if d.mode.currentData() == 'native':
            replace = d.existing_mode.currentData() == 'replace'
            merge = d.existing_mode.currentData() == 'merge'
            self.settings.setValue('export/mode', 'native')
            self.run_job('MCX8000-Export',
                         lambda db, pr, st: sape_mcx_export.export_native(db, tgt, ids, convert=conv,
                                                                         replace=replace, merge=merge,
                                                                         progress=pr, stop=st, sort=order),
                         lambda r: self.report('MCX8000-Export abgeschlossen', r, eject=vol))
        else:
            self.settings.setValue('export/mode', 'portable')
            self.run_job('Export', lambda db, pr, st: c.portable_export(db, tgt, ids, conv, order),
                         lambda r: self.report('Export abgeschlossen', r, eject=vol))

    def stick_dialog(self, path=''):
        d = StickDialog(self, path, self.volumes)
        d.exec()
        if d.export_target:
            self.export_dialog(target=d.export_target)
        elif d.eject_target:
            self.eject(d.eject_target)

    # ----- eject -----
    def eject(self, path):
        """Eject a USB drive like Finder's ⏏ (asynchronously; the drive may take a moment to flush)."""
        path = str(path); name = Path(path).name or path
        if self.eject_proc is not None:
            self.message('Es wird bereits ein Laufwerk ausgeworfen …'); return
        if self.job:
            QMessageBox.information(self, 'Auswerfen', f'„{self.job.label}“ läuft noch. {name} bitte erst danach auswerfen.'); return
        cmd = c.eject_command(path)
        if not cmd:
            QMessageBox.warning(self, 'Auswerfen', f'{path} ist kein Laufwerk, das sich auswerfen lässt.'); return
        # The preview player keeps its file open; a track from this stick would block the eject.
        if self.playing and c.volume_for(self.playing['path'], [{'path': path}]):
            self.deck.unload()
        proc = QProcess(self); self.eject_proc = proc
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.finished.connect(lambda code, status: self._eject_done(
            proc, name, code if status == QProcess.ExitStatus.NormalExit else -1,
            bytes(proc.readAll()).decode('utf-8', 'replace')))
        proc.errorOccurred.connect(lambda error: error == QProcess.ProcessError.FailedToStart
                                   and self._eject_done(proc, name, -1, proc.errorString()))
        self.message(f'{name} wird ausgeworfen …')
        proc.start(cmd[0], cmd[1:])

    def _eject_done(self, proc, name, code, output):
        if self.eject_proc is not proc: return
        self.eject_proc = None; proc.deleteLater()
        if code == 0:
            self.message(f'{name} ausgeworfen – der Stick kann jetzt abgezogen werden.')
            self.refresh_devices(); return
        detail = ' '.join(output.split())
        busy = any(k in detail.lower() for k in ('dissent', 'busy', 'in use', 'verwendet'))
        # diskutil: "Unmount was dissented by PID 123 (/System/Library/.../mds)"
        holder = re.search(r'dissented by PID \d+ \(([^)]+)\)', detail)
        who = f'von „{Path(holder.group(1)).name}“' if holder else 'etwa von einem Finder-Fenster, Spotlight oder einem anderen Programm'
        box = QMessageBox(self); box.setIcon(QMessageBox.Icon.Warning); box.setWindowTitle('Auswerfen')
        box.setText(f'{name} wurde nicht ausgeworfen.')
        box.setInformativeText(f'Der Stick wird noch benutzt, {who}. Schließe es und versuche es noch einmal.' if busy else
                               'Der Stick ließ sich nicht auswerfen. Details siehe unten.')
        if detail: box.setDetailedText(detail)
        self.message(f'{name} wurde nicht ausgeworfen.')
        box.exec()

    # ----- edits -----
    def selected_tracks(self): return [self.by_id[i] for i in self.table.selected_ids() if i in self.by_id]

    def edit_track(self):
        t = self.table.current_track()
        if t and TrackDialog(self, self.by_id[t['id']], self.db).exec(): self.refresh()

    def set_energy(self, n, ids=None):
        ids = self.table.selected_ids() if ids is None else ids
        for i in ids: c.edit_track(self.db, i, {'energy': n})
        if ids: self.track_changed(ids); self.message(f'Energy {n} für {len(ids)} Track(s).')

    def inline_edit(self, tid, key, value):
        if self.closed: return
        try: c.edit_track(self.db, tid, {key: value})
        except ValueError as e: self.message(str(e)); return
        self.track_changed([tid]); self.message(f"{dict((k, l) for l, k, _ in COLUMNS)[key]} gespeichert: {value or '–'}")

    def suggestions(self, key):
        values = (tag_list(t.get('tags')) if key == 'tags' else [t.get(key) or ''] for t in self.tracks)
        return sorted({v for vs in values for v in vs if v}, key=str.casefold)

    def track_changed(self, ids):
        """After edits of single fields: update rows in place instead of rebuilding the list."""
        q = c.TRACK_LIST + f" WHERE t.id IN ({','.join('?' * len(ids))})"
        fresh = [c.decorate(r) for r in self.db.execute(q, list(ids))]
        for t in fresh: self.by_id[t['id']].clear(); self.by_id[t['id']].update(t)
        self.model.update_tracks(fresh)
        p = self.playlist(self.view) if isinstance(self.view, int) else None
        if any(x['smart'] for x in self.playlists):
            # smart playlists may gain or lose tracks through the edit
            keep = set(self.table.selected_ids())
            self.load_playlists(); self.build_nav()
            if p and p['smart']: self.show_view(keep)
        if self.playing and self.playing['id'] in ids: self.playing = self.by_id[self.playing['id']]

    def add_to_playlist(self, pid, ids):
        try: added = c.add_entries(self.db, pid, ids); self.db.commit()
        except ValueError as e: self.message(str(e)); return
        name = self.playlist(pid)['path']
        self.push_undo(f'{len(added)} Track(s) in „{name}“', add=[(pid, added)])
        self.refresh(); self.message(f"{len(ids)} Track(s) → {name}" + ('' if added else ' (waren schon drin)'))

    def remove_selected(self):
        p = self.playlist(self.view) if isinstance(self.view, int) else None
        ids = self.table.selected_ids()
        if not ids: return
        if not p or p['smart']: self.message('Entfernen aus Playlists. Aus der Bibliothek: Bearbeiten → Aus Bibliothek entfernen.'); return
        # in a playlist with sub-playlists the view shows all of them: remove from each, so the tracks really go
        restore = []
        for pid in [p['id']] + c.playlist_descendants(self.db, p['id']):
            if not self.playlist(pid)['smart']:
                restore.append((pid, c.entry_positions(self.db, pid, ids))); c.remove_entries(self.db, pid, ids)
        self.push_undo(f'{len(ids)} Track(s) aus „{p["name"]}“ entfernt', restore=restore)
        self.refresh()
        self.message(f'{len(ids)} Track(s) aus „{p["name"]}“' + (' und ihren Unterplaylists' if p['children'] else '') + ' entfernt.')

    def delete_tracks(self):
        ids = self.table.selected_ids()
        if not ids: return
        if QMessageBox.question(self, 'Aus Bibliothek entfernen', f'{len(ids)} Track(s) aus der SAPE-Bibliothek und allen Playlists entfernen?\nDie Audiodateien bleiben unverändert.') != QMessageBox.StandardButton.Yes: return
        self.db.executemany('DELETE FROM tracks WHERE id=?', [(i,) for i in ids]); self.db.commit(); self.refresh()

    def move_selected(self, delta):
        p = self.playlist(self.view) if isinstance(self.view, int) else None
        if not (p and self.table.reorder_enabled): return
        ids = list(p['track_ids']); sel = set(self.table.selected_ids())
        order = range(len(ids)) if delta < 0 else range(len(ids) - 1, -1, -1)
        for i in order:
            j = i + delta
            if ids[i] in sel and 0 <= j < len(ids) and ids[j] not in sel: ids[i], ids[j] = ids[j], ids[i]
        c.reorder(self.db, p['id'], ids); self.refresh()

    def reorder_drop(self, moved, row):
        p = self.playlist(self.view)
        ids = list(p['track_ids']); before = ids[:row]
        rest = [i for i in ids if i not in moved]; insert = len([i for i in before if i not in moved])
        new = rest[:insert] + [i for i in ids if i in moved] + rest[insert:]
        if new != ids: c.reorder(self.db, p['id'], new); self.refresh()

    def reveal_selected(self):
        t = self.table.current_track()
        if t and not t['missing']: reveal(t['path'])

    # ----- playlists -----
    def new_playlist(self, smart=False, parent_id=None):
        if parent_id is None and isinstance(self.view, int) and self.playlist(self.view) and not self.playlist(self.view)['smart']: parent_id = self.view
        d = PlaylistDialog(self, self.playlist_order(), smart, parent_id or None)
        if not d.exec(): return
        name, parent, rules = d.values()
        pid = c.create_playlist(self.db, name, parent, rules)
        ids = self.table.selected_ids()
        if not rules and ids and QMessageBox.question(self, 'Playlist', f'{len(ids)} ausgewählte(n) Track(s) hinzufügen?') == QMessageBox.StandardButton.Yes:
            c.add_entries(self.db, pid, ids); self.db.commit()
        self.refresh(); self.set_view(pid)

    def playlists_from_folders(self):
        dirs = [str(Path(t['path']).parent) for t in self.tracks]
        try: start = Path(os.path.commonpath(dirs)) if dirs else Path.home() / 'Music'
        except ValueError: start = Path.home() / 'Music'
        d = FolderPlaylistsDialog(self, self.tracks, start)
        if not d.exec(): return
        root, depth = d.values()
        try: r = c.playlists_from_folders(self.db, root, depth)
        except ValueError as e: QMessageBox.warning(self, 'Playlists aus Ordnern', str(e)); return
        self.refresh(); self.set_view(r['playlist'])
        self.message(f"{r['created']} Playlist(s) angelegt, {r['added']} Track(s) einsortiert.")

    def edit_rules(self, pid):
        p = self.playlist(pid)
        d = PlaylistDialog(self, self.playlists, edit=p)
        if d.exec():
            name, _, rules = d.values(); c.rename_playlist(self.db, pid, name); c.set_smart_rules(self.db, pid, rules); self.refresh()

    def rename_playlist(self, pid):
        p = self.playlist(pid)
        name, ok = QInputDialog.getText(self, 'Playlist umbenennen', 'Name', text=p['name'])
        if ok and name.strip(): c.rename_playlist(self.db, pid, name); self.refresh()

    def delete_playlist(self, pid):
        p = self.playlist(pid)
        if QMessageBox.question(self, 'Playlist löschen', f'„{p["name"]}“ inklusive untergeordneter Playlists löschen?\nDie Tracks bleiben in der Bibliothek.') == QMessageBox.StandardButton.Yes:
            c.delete_playlist(self.db, pid); self.view = 'all'; self.refresh()

    # ----- sorting tracks into playlists (keyboard) -----
    def sort_state(self, ids):
        """{playlist id: 'all' | 'some'}: how many of the tracks lie in it already (own entries)."""
        ids, out = set(ids), {}
        for p in self.playlists:
            n = len(ids & set(p['track_ids']))
            if n: out[p['id']] = 'all' if n == len(ids) else 'some'
        return out

    def sort_popup(self):
        """→: choose the playlist for the selected tracks in a list that opens next to the row."""
        ids = self.table.selected_ids()
        if not ids: self.message('Erst Tracks wählen (↑/↓), dann → zum Einsortieren.'); return
        if not any(not p['smart'] for p in self.playlists): self.message('Noch keine Playlist: im Einsortieren-Fenster einen Namen tippen legt eine an.')
        t = self.by_id.get(ids[0], {})
        title = t.get('title', '') if len(ids) == 1 else f'{len(ids)} Tracks'
        pop = SortPopup(self, self.playlist_order(), self.sort_state(ids), title, self.last_sort_pid)
        pop.ids = ids
        pop.chosen.connect(lambda data, keep, pop=pop: self.popup_chosen(pop, data, keep))
        r = self.table.row_of(ids[-1]) if self.table.current_track() is None else self.table.currentIndex().row()
        rect = self.table.visualRect(self.proxy.index(r if r is not None else 0, COL['title']))
        vp = self.table.viewport()
        x = min(max(rect.right(), 220), vp.width() - 40)
        self.sort_pop = pop
        pop.show_at(vp.mapToGlobal(QPoint(x, rect.top())))

    def popup_chosen(self, pop, data, keep):
        if isinstance(data, tuple) and data[0] == 'new':
            try: pid = c.create_playlist(self.db, data[1])
            except ValueError as e: self.message(str(e)); return
            self.refresh(); self.message(f'Playlist „{data[1]}“ angelegt.')
        else: pid = data
        self.last_sort_pid = pid
        self.sort_into(pid, pop.ids, advance=not keep)
        if keep and pop.isVisible(): pop.set_state(self.playlist_order(), self.sort_state(pop.ids))
        elif not keep: self.table.setFocus()

    def quick_sort(self, n):
        pid = next((p['id'] for p in self.playlists if p.get('quick_key') == n and not p['smart']), None)
        if pid is None:
            self.message(f'{quick_text(n)} gehört noch keiner Playlist: Rechtsklick auf eine Playlist → Schnelltaste.'); return
        self.last_sort_pid = pid
        self.sort_into(pid)

    def set_quick_key(self, pid, key):
        try: c.set_quick_key(self.db, pid, key)
        except ValueError as e: self.message(str(e)); return
        self.refresh()
        p = self.playlist(pid)
        self.message(f'{quick_text(key)} sortiert jetzt in „{p["path"]}“ ein.' if key else f'„{p["path"]}“ hat keine Schnelltaste mehr.')

    def fill_quick_menu(self):
        m = self.quick_menu; m.clear()
        keyed = sorted((p for p in self.playlists if p.get('quick_key') and not p['smart']), key=lambda p: p['quick_key'])
        for p in keyed:
            m.addAction(f"{quick_text(p['quick_key'])}   {p['path']}", lambda pid=p['id']: self.sort_into(pid))
        if not keyed: m.addAction('Noch keine. Rechtsklick auf eine Playlist → Schnelltaste').setEnabled(False)

    def next_after(self, ids):
        """(track id, row) the selection moves to after sorting: the next row below the tracks, else the one above."""
        rows = [self.proxy.index(r, 0).data(TRACK_ROLE)['id'] for r in range(self.proxy.rowCount())]
        sel = set(ids); where = [i for i, t in enumerate(rows) if t in sel]
        if not where: return None, None
        after = [(t, i) for i, t in enumerate(rows) if i > max(where) and t not in sel]
        before = [(t, i) for i, t in enumerate(rows) if i < min(where) and t not in sel]
        return after[0] if after else before[-1] if before else (None, None)

    def sort_into(self, pid, ids=None, advance=True):
        """Sorts tracks into a playlist; if all of them are in it already, takes them out again.
        After sorting in, the selection moves on to the next track (and plays it if the sorted one played)."""
        ids = list(ids if ids is not None else self.table.selected_ids())
        p = self.playlist(pid)
        if not ids: self.message('Keine Tracks gewählt.'); return None
        if not p or p['smart']: self.message('In eine Smart-Playlist lässt sich nichts einsortieren.'); return None
        what = f"„{self.by_id[ids[0]]['title']}“" if len(ids) == 1 and ids[0] in self.by_id else f'{len(ids)} Tracks'
        if all(i in p['track_ids'] for i in ids):
            pairs = c.entry_positions(self.db, pid, ids); c.remove_entries(self.db, pid, ids)
            self.push_undo(f'{what} aus „{p["path"]}“ genommen', restore=[(pid, pairs)])
            self.refresh(); self.flash_nav(pid)
            self.message(f'{what} aus „{p["path"]}“ genommen · ⌘Z holt es zurück'); return 'removed'
        nxt, row = self.next_after(ids) if advance and self.advance_act.isChecked() else (None, None)
        playing = bool(self.playing and self.playing['id'] in ids and self.deck.is_playing())
        try: added = c.add_entries(self.db, pid, ids); self.db.commit()
        except ValueError as e: self.message(str(e)); return None
        self.push_undo(f'{what} in „{p["path"]}“', add=[(pid, added)])
        self.refresh(); self.flash_nav(pid)
        if nxt is not None or row is not None:
            if not (nxt is not None and self.table.select_track(nxt)) and row is not None: self.table.select_row(row)
            if playing: self.play_selected()
        self.message(f'{what} → {p["path"]}' + ('' if added == ids else f' ({len(ids) - len(added)} waren schon drin)'))
        return 'added'

    def flash_nav(self, pid):
        it = self.nav.item_for('playlist', pid)
        if it is not None: self.nav.flash(it)

    # ----- undo (sorting in, removing from playlists) -----
    def push_undo(self, label, add=(), restore=()):
        add = [(pid, list(x)) for pid, x in add if x]; restore = [(pid, list(x)) for pid, x in restore if x]
        if not add and not restore: return
        self.undo_stack.append({'label': label, 'add': add, 'restore': restore}); del self.undo_stack[:-50]
        self.update_undo()

    def update_undo(self):
        u = self.undo_stack[-1] if self.undo_stack else None
        self.undo_act.setEnabled(bool(u)); self.undo_act.setText('Rückgängig: ' + u['label'] if u else 'Rückgängig')

    def undo(self):
        if not self.undo_stack: self.message('Nichts rückgängig zu machen.'); return
        u = self.undo_stack.pop()
        try:
            for pid, ids in u['add']: c.remove_entries(self.db, pid, ids)
            for pid, pairs in u['restore']: c.restore_entries(self.db, pid, pairs)
            self.message('Rückgängig: ' + u['label'])
        except ValueError as e: self.message(f'Nicht rückgängig zu machen: {e}')
        self.update_undo(); self.refresh()

    # ----- keyboard between sidebar, search and list -----
    def focus_nav(self):
        self.select_nav(); self.nav.setFocus()

    def focus_table(self):
        self.table.setFocus()
        if not self.table.selected_ids() and self.proxy.rowCount(): self.table.select_row(0)

    def nav_current(self, item, _previous=None):
        """Moving in the sidebar with the keyboard shows the view at once (devices open with Enter)."""
        if self.building_nav or item is None or not self.nav.hasFocus(): return
        d = item.data(0, TRACK_ROLE)
        if d and d[0] in ('view', 'playlist'): self.set_view(d[1])

    def nav_activated(self, info):
        if info[0] == 'device': QTimer.singleShot(0, lambda: self.stick_dialog(info[1]))

    def eventFilter(self, obj, e):
        if obj is self.search and e.type() == QEvent.Type.KeyPress:
            if e.key() in (Qt.Key.Key_Down, Qt.Key.Key_Return, Qt.Key.Key_Enter): self.focus_table(); return True
            if e.key() == Qt.Key.Key_Escape: self.search.clear(); self.focus_table(); return True
        return super().eventFilter(obj, e)

    # ----- export order and M3U -----
    def sample_tracks(self):
        """Tracks of the current view, for previews of sort logics."""
        return [self.proxy.index(r, 0).data(TRACK_ROLE) for r in range(self.proxy.rowCount())] or self.tracks

    def sort_logics_dialog(self):
        SortLogicsDialog(self, self.db, self.sample_tracks()).exec(); self.update_stats()

    def export_sort_menu(self, menu, pid):
        p = self.playlist(pid); current = p.get('export_sort')
        def pick(value):
            c.set_export_sort(self.db, pid, value); self.refresh()
            self.message(f"„{p['path']}“ wird beim Export sortiert: {c.effective_sort(self.db, pid)['name']}")
        options = []
        if p['parent_id'] is not None:
            options.append((f"Wie übergeordnet ({c.effective_sort(self.db, p['parent_id'])['name']})", None))
            options.append((c.ORDER_NAME, 0))
        else:
            options.append((c.ORDER_NAME, None))
            if current == 0: current = None
        options += [(lg['name'], lg['id']) for lg in c.sort_logics(self.db)]
        for label, value in options:
            a = menu.addAction(label, lambda v=value: pick(v)); a.setCheckable(True); a.setChecked(value == current)
        menu.addSeparator(); menu.addAction('Sortierlogiken bearbeiten …', self.sort_logics_dialog)

    def m3u_dialog(self, preselect=None):
        if not self.playlists: QMessageBox.information(self, 'M3U', 'Lege zuerst eine Playlist an.'); return
        if preselect is None: preselect = [p['id'] for p in self.playlists]
        d = M3UDialog(self, self.db, self.playlist_order(), self.settings, preselect)
        if not d.exec(): return
        v = d.values()
        try: r = c.export_m3u(self.db, v['pids'], v['folder'], v['relative'], v['layout'], v['ext'], v['sort'])
        except (ValueError, OSError) as e: QMessageBox.warning(self, 'M3U-Export', str(e)); return
        box = QMessageBox(self); box.setWindowTitle('M3U-Export'); box.setIcon(QMessageBox.Icon.Information)
        box.setText(f"{r['playlists']} Playlist(s) als M3U gespeichert")
        lines = [f"Ziel: {r['path']}", f"Einträge: {r['entries']}", 'Pfade: ' + ('relativ zur Playlist-Datei' if v['relative'] else 'absolut')]
        if r['replaced']: lines.append(f"Ersetzt: {r['replaced']} vorhandene Datei(en)")
        if r['missing']: lines.append(f"Fehlende Dateien: {r['missing']} (stehen trotzdem drin)")
        box.setInformativeText('\n'.join(lines))
        show = box.addButton('Im Finder zeigen', QMessageBox.ButtonRole.ActionRole); box.addButton(QMessageBox.StandardButton.Ok)
        box.exec()
        if box.clickedButton() is show: reveal(r['files'][0] if len(r['files']) == 1 else r['path'])
        self.message(f"M3U: {r['playlists']} Playlist(s) → {r['path']}")

    # ----- backups -----
    def backup_folder(self):
        custom = str(self.settings.value('backup/folder', '') or '')
        return Path(custom).expanduser() if custom else sbk.default_folder(self.data_dir)

    def backup_folders(self):
        """Where backups are looked for: the chosen folder and the standard one (backups before an update land there)."""
        return list(dict.fromkeys([self.backup_folder(), sbk.default_folder(self.data_dir)]))

    def auto_backup(self):
        if self.closed or self.backup_job or not self.settings.value('backup/auto', True, bool): return
        if not sbk.due(self.dbpath, self.backup_folders()): return
        folder = self.backup_folder()
        job = Job(self.dbpath, 'Sicherung', lambda db, pr, st: sbk.create(db, folder, 'auto'), None); self.backup_job = job
        def ok(path):
            self.backup_job = None; job.wait()
            gone = sbk.prune(folder, self.settings.value('backup/keep', sbk.DEFAULT_KEEP_AUTO, int))
            if not self.job: self.message(f'Bibliothek automatisch gesichert ({Path(path).name}).' + (f' {len(gone)} alte Sicherung(en) entfernt.' if gone else ''))
        def failed(error):
            self.backup_job = None; job.wait(); self.message('Automatische Sicherung fehlgeschlagen: ' + error)
        job.succeeded.connect(ok); job.failed.connect(failed); job.start()

    def backup_now(self, path=None):
        """Backup by hand into the backup folder, or to path ("save as"). Returns the file or None."""
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.db.commit()
            out = sbk.save_as(self.db, path) if path else sbk.create(self.db, self.backup_folder(), 'manual')
        except (sbk.BackupError, OSError, sqlite3.Error) as e:
            QApplication.restoreOverrideCursor(); QMessageBox.warning(self, 'Sichern', f'Sicherung fehlgeschlagen: {e}'); return None
        QApplication.restoreOverrideCursor()
        self.message(f'Bibliothek gesichert: {out}')
        return out

    def backup_dialog(self):
        BackupDialog(self).exec()

    def busy(self):
        return self.job or self.background or self.backup_job

    def restore_backup(self, path, parent=None):
        """Replaces the library by a backup, after a safety backup of the current state. True if done."""
        parent = parent or self
        if self.busy():
            QMessageBox.information(parent, 'Wiederherstellen', 'Gerade läuft noch etwas im Hintergrund (Import, Analyse, Export oder Sicherung). Bitte kurz warten.'); return False
        try: info = sbk.inspect(path)
        except sbk.BackupError as e: QMessageBox.warning(parent, 'Wiederherstellen', str(e)); return False
        b = sbk.parse(path)
        when = b['time'].strftime('%d.%m.%Y um %H:%M') if b else Path(path).name
        if not self.confirm_restore(parent, when, info): return False
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            safety = sbk.create(self.db, sbk.default_folder(self.data_dir), 'restore')
            self.unload_player()
            sbk.restore(self.db, path)
            c.init(self.dbpath)                  # an older backup gets the tables and columns of this version
        except (sbk.BackupError, OSError, sqlite3.Error) as e:
            QApplication.restoreOverrideCursor(); QMessageBox.warning(parent, 'Wiederherstellen', f'Wiederherstellen fehlgeschlagen: {e}'); return False
        QApplication.restoreOverrideCursor()
        self.undo_stack.clear(); self.update_undo()
        if isinstance(self.view, int): self.view = 'all'
        self.refresh()
        self.message(f'Bibliothek vom {when} wiederhergestellt. Der vorige Stand liegt in {safety.name}.')
        return True

    def confirm_restore(self, parent, when, info):
        box = QMessageBox(parent); box.setIcon(QMessageBox.Icon.Question); box.setWindowTitle('Wiederherstellen')
        box.setText(f'Bibliothek auf den Stand vom {when} zurücksetzen?')
        box.setInformativeText(f"Die Sicherung enthält {info['tracks']} Tracks und {info['playlists']} Playlists. "
                               f"Jetzt sind es {len(self.tracks)} Tracks und {len(self.playlists)} Playlists.\n\n"
                               'Was seitdem geändert wurde, ist danach nicht mehr in der Bibliothek. Der jetzige Stand wird '
                               'vorher gesichert („vor Wiederherstellen“) und lässt sich genauso zurückholen. Die Musikdateien bleiben unberührt.')
        go = box.addButton('Wiederherstellen', QMessageBox.ButtonRole.AcceptRole); box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        return box.clickedButton() is go

    def unload_player(self):
        self.deck.unload(); self.playing = None; self.wf = None; self.hot = {}; self.loop = None
        self.now_title.setText('Kein Track geladen'); self.now_artist.setText('Doppelklick oder Enter zum Vorhören'); self.wave_info.setText('')
        for w in (self.detail, self.overview): w.set_data(None, 0); w.set_hot_cues({}); w.set_loop(None, False)
        self.tick()

    # ----- sidebar / context menus -----
    def nav_clicked(self, item):
        d = item.data(0, TRACK_ROLE)
        if not d: return
        if d[0] in ('view', 'playlist'): self.set_view(d[1])
        elif d[0] == 'device': self.select_nav(); self.stick_dialog(d[1])

    def nav_menu(self, pos):
        it = self.nav.itemAt(pos); d = it.data(0, TRACK_ROLE) if it else None
        m = QMenu(self)
        if d and d[0] == 'playlist':
            pid = d[1]
            m.addAction('Umbenennen …', lambda: self.rename_playlist(pid))
            if d[2]: m.addAction('Regeln bearbeiten …', lambda: self.edit_rules(pid))
            else: m.addAction('Neue Unterplaylist …', lambda: self.new_playlist(parent_id=pid))
            mv = m.addMenu('Verschieben nach')
            here = self.playlist(pid)
            a = mv.addAction('Oberste Ebene', lambda: self.move_playlist(pid, None)); a.setEnabled(here['parent_id'] is not None)
            blocked = {pid, *c.playlist_descendants(self.db, pid)}
            for q in self.playlist_order():
                if q['smart'] or q['id'] in blocked: continue
                a = mv.addAction('    ' * q['depth'] + q['name'], lambda q=q['id']: self.move_playlist(pid, q))
                a.setEnabled(q['id'] != here['parent_id'])
            if not d[2]:
                qm = m.addMenu('Schnelltaste')
                owners = {q['quick_key']: q for q in self.playlists if q.get('quick_key') and not q['smart']}
                for n in c.QUICK_KEYS:
                    other = owners.get(n)
                    a = qm.addAction(quick_text(n) + (f'   ({other["name"]})' if other and other['id'] != pid else ''),
                                     lambda n=n: self.set_quick_key(pid, n))
                    a.setCheckable(True); a.setChecked(bool(other) and other['id'] == pid)
                qm.addSeparator(); a = qm.addAction('Keine', lambda: self.set_quick_key(pid, None)); a.setEnabled(bool(here.get('quick_key')))
            self.export_sort_menu(m.addMenu('Sortierung beim Export'), pid)
            m.addAction('Exportieren …', lambda: self.export_dialog(preselect=[pid]))
            m.addAction('Als M3U exportieren …', lambda: self.m3u_dialog(preselect=[pid]))
            m.addSeparator(); m.addAction('Löschen …', lambda: self.delete_playlist(pid))
        elif d and d[0] == 'device':
            m.addAction('Stick / Dateien ansehen …', lambda: self.stick_dialog(d[1]))
            m.addAction('Hierhin exportieren …', lambda: self.export_dialog(target=d[1]))
            m.addAction('Im Finder zeigen', lambda: reveal(d[1]))
            m.addSeparator(); m.addAction('Auswerfen', lambda: self.eject(d[1]))
        else:
            m.addAction('Neue Playlist …', lambda: self.new_playlist(parent_id=0)); m.addAction('Neue Smart-Playlist …', lambda: self.new_playlist(smart=True, parent_id=0))
            m.addSeparator(); m.addAction('Playlists aus Ordnern anlegen …', self.playlists_from_folders)
            if self.playlists: m.addAction('Alle Playlists als M3U exportieren …', lambda: self.m3u_dialog())
        m.exec(self.nav.viewport().mapToGlobal(pos))

    def table_menu(self, pos):
        ids = self.table.selected_ids()
        if not ids: return
        p = self.playlist(self.view) if isinstance(self.view, int) else None
        m = QMenu(self)
        m.addAction('Abspielen', self.play_selected); m.addAction('Bearbeiten …', self.edit_track)
        m.addAction('Einsortieren …  (→)', self.sort_popup)
        a = m.addAction(f'Analysieren ({len(ids)}) …', lambda: self.analyze(ids)); a.setEnabled(an.available() and not self.job)
        sub = m.addMenu('Zu Playlist')
        for q in self.playlist_order():
            if not q['smart']: sub.addAction('    ' * q['depth'] + q['name'], lambda pid=q['id']: self.add_to_playlist(pid, ids))
        if sub.isEmpty(): sub.addAction('Neue Playlist …', lambda: self.new_playlist())
        en = m.addMenu('Energy')
        for n in range(6): en.addAction('●' * n + '○' * (5 - n) + f'   ({n})', lambda n=n: self.set_energy(n))
        if p and not p['smart']: m.addAction('Aus Playlist entfernen', self.remove_selected)
        m.addSeparator(); m.addAction('Im Finder zeigen', self.reveal_selected); m.addAction('Aus Bibliothek entfernen …', self.delete_tracks)
        m.exec(self.table.viewport().mapToGlobal(pos))

    # ----- player -----
    CUE_TOLERANCE = 0.002      # seconds: standing "on" the cue

    def play_selected(self):
        t = self.table.current_track()
        if t: self.load(self.by_id.get(t['id'], t), play=True)

    def load(self, t, play=True):
        if t['missing']: self.message('Datei fehlt: ' + t['path']); return
        self.playing = t; self.cue_hold = False
        self.now_title.setText(t['title']); self.now_artist.setText(t['artist'] or '—')
        self.reload_wave(); self.reload_hot()
        # like a deck: the track loads at its cue point
        self.deck.load(t['path'], t.get('duration'), start=self.cue_point())
        self.reload_loop(); self.update_cue_ui()
        if play: self.deck.play()
        self.tick()

    def reload_wave(self):
        t = self.playing
        if not t: return
        row = self.db.execute('SELECT * FROM analysis WHERE track_id=?', (t['id'],)).fetchone()
        self.wf = an.waveform(row) if row else None
        if self.wf: self.wf['auto_cue'] = self.wf['cue']; self.wf['cue'] = self.cue_point()
        for w in (self.detail, self.overview): w.set_data(self.wf, t['duration'])
        if self.wf:
            parts = [bpm_text(self.wf['bpm']) + ' BPM', self.wf['camelot'] and f"{self.wf['camelot']} ({self.wf['key']})", self.wf['lufs'] is not None and f"{self.wf['lufs']:.1f} LUFS"]
            self.wave_info.setText('  ·  '.join(x for x in parts if x))
        else: self.wave_info.setText('Noch nicht analysiert')

    def reload_hot(self):
        self.hot = c.hot_cues(self.db, self.playing['id']) if self.playing else {}
        for w in (self.detail, self.overview): w.set_hot_cues(self.hot)
        for slot, b in enumerate(self.hot_btns, 1):
            pos = self.hot.get(slot)
            if pos is None:
                b.setStyleSheet(''); b.setToolTip(f'Hot Cue {slot} setzen (an der aktuellen Position) · Taste {slot}')
            else:
                col = HOT_COLORS[slot - 1]
                b.setStyleSheet(f'QPushButton {{ background:{col}; border-color:{col}; color:#101114; }} QPushButton:hover {{ color:#101114; border-color:#ffffff; }}')
                b.setToolTip(f'Hot Cue {slot}: {fmt_time(pos, True)} · Klick springt, Shift+Klick oder Rechtsklick löscht')

    def snap(self, sec):
        wf = self.wf or {}
        if not wf.get('bpm') or wf.get('grid_start') is None: return sec
        p = 60 / wf['bpm']
        return max(0.0, wf['grid_start'] + round((sec - wf['grid_start']) / p) * p)

    def placed(self, sec):
        """Where a new cue/hot cue/loop goes: on the beat with Q, else exactly here."""
        return self.snap(sec) if self.quantize_btn.isChecked() else sec

    def hot_cue(self, slot, delete=False):
        t = self.playing
        if not t: self.message('Erst einen Track laden, dann Hot Cues setzen.'); return
        if delete:
            if slot in self.hot: c.delete_hot_cue(self.db, t['id'], slot); self.message(f'Hot Cue {slot} gelöscht.')
            return self.reload_hot()
        if slot in self.hot: return self.seek(self.hot[slot])
        self.set_hot_at(slot, self.placed(self.deck.position()))

    def set_hot_at(self, slot, sec):
        c.set_hot_cue(self.db, self.playing['id'], slot, sec); self.reload_hot()
        self.message(f'Hot Cue {slot} gesetzt: {fmt_time(sec, True)}')

    def hot_menu(self, slot):
        if not self.playing: return
        m = QMenu(self)
        if slot in self.hot:
            m.addAction('Springen', lambda: self.seek(self.hot[slot]))
            m.addAction('Hier neu setzen', lambda: self.set_hot_at(slot, self.placed(self.deck.position())))
            m.addAction('Löschen', lambda: self.hot_cue(slot, delete=True))
        else: m.addAction('Hier setzen', lambda: self.hot_cue(slot))
        m.exec(QCursor.pos())

    # main cue
    def cue_point(self):
        """The main cue: set by hand, else the automatic one of the analysis (first sound), else 0."""
        t = self.playing or {}
        if t.get('cue') is not None: return float(t['cue'])
        return float((self.wf or {}).get('auto_cue') or 0.0)

    def set_cue(self, sec):
        """Move the main cue (None: back to the automatic one). A deck standing on the old cue follows."""
        t = self.playing
        if not t: return
        old = self.cue_point()
        on_cue = not self.deck.is_playing() and abs(self.deck.position() - old) <= self.CUE_TOLERANCE
        c.set_cue(self.db, t['id'], sec)
        value = None if sec is None else round(float(sec), 4)
        for d in {id(x): x for x in (t, self.by_id.get(t['id'])) if x is not None}.values(): d['cue'] = value
        if self.wf: self.wf['cue'] = self.cue_point()
        for w in (self.detail, self.overview): w.update()
        if on_cue: self.seek(self.cue_point())
        self.update_cue_ui()
        self.message(f'Cue gesetzt: {fmt_time(self.cue_point(), True)}' if sec is not None
                     else f'Cue wieder automatisch: {fmt_time(self.cue_point(), True)}')

    def update_cue_ui(self):
        t = self.playing or {}
        how = 'von Hand gesetzt' if t.get('cue') is not None else 'automatisch (erster Ton)'
        self.cue_btn.setToolTip(
            f'Cue: {fmt_time(self.cue_point(), True)} · {how}\n'
            'Beim Spielen: zurück zum Cue und Pause\n'
            'Am Cue gedrückt halten: spielt, solange gedrückt (Leertaste dazu: spielt weiter)\n'
            'Pausiert an anderer Stelle: setzt den Cue hierhin (mit Q auf den Beat)\n'
            'Rechtsklick: Cue-Menü, auch zurück zur Automatik')

    def cue_down(self):
        if not self.playing: return
        cue = self.cue_point()
        if self.deck.is_playing():                    # playing: back to the cue and stop
            self.deck.pause(); self.seek(cue); return
        pos = self.deck.position()
        if abs(pos - cue) <= self.CUE_TOLERANCE:      # standing on the cue: play while held
            self.cue_hold = True; self.deck.play(); return
        new = self.placed(pos)                        # standing elsewhere: the cue moves here
        self.set_cue(new); self.seek(new)

    def go_to_cue(self):
        if not self.playing: return
        if self.deck.is_playing(): self.deck.pause()
        self.seek(self.cue_point())

    def cue_up(self):
        if not self.cue_hold: return
        self.cue_hold = False
        self.deck.pause(); self.seek(self.cue_point())

    def cue_menu(self):
        t = self.playing
        if not t: return
        m = QMenu(self)
        m.addSection(f"Cue {fmt_time(self.cue_point(), True)} · {'von Hand' if t.get('cue') is not None else 'automatisch'}")
        m.addAction('Zum Cue springen', lambda: self.seek(self.cue_point()))
        here = self.placed(self.deck.position())
        m.addAction(f'Cue hier setzen ({fmt_time(here, True)})', lambda: self.set_cue(here))
        auto = (self.wf or {}).get('auto_cue')
        a = m.addAction('Automatischen Cue nehmen' + (f' ({fmt_time(auto, True)})' if auto is not None else ''), lambda: self.set_cue(None))
        a.setEnabled(t.get('cue') is not None)
        m.exec(QCursor.pos())

    def wave_menu(self, sec):
        """Right click in the zoomed waveform: put cue, hot cue or loop exactly there."""
        if not self.playing: return
        at = self.placed(sec)
        m = QMenu(self)
        m.addSection(fmt_time(at, True) + (' · auf dem Beat' if abs(at - sec) > 1e-4 else ''))
        m.addAction('Hierhin springen', lambda: self.seek(at))
        m.addAction('Cue hier setzen', lambda: (self.set_cue(at), None if self.deck.is_playing() else self.seek(at)))
        hm = m.addMenu('Hot Cue hier setzen')
        for slot in range(1, c.HOT_CUES + 1):
            hm.addAction(str(slot) + (f'  (statt {fmt_time(self.hot[slot], True)})' if slot in self.hot else ''),
                         lambda s=slot: self.set_hot_at(s, at))
        if (self.wf or {}).get('bpm'):
            lm = m.addMenu('Loop ab hier')
            for beats in c.LOOP_BEATS: lm.addAction(f'{beats} Beats', lambda n=beats: (self.make_loop(at, n), self.seek(at)))
        m.exec(QCursor.pos())

    # loops
    def reload_loop(self):
        t = self.playing
        self.loop = c.track_loop(self.db, t['id']) if t else None
        if self.loop: self.deck.set_loop(self.loop['start'], self.loop['end'], on=False)
        else: self.deck.set_loop(None)
        self.update_loop_ui()

    def update_loop_ui(self):
        on = self.deck.loop_active()
        for w in (self.detail, self.overview): w.set_loop(self.loop, on)
        for beats, b in self.loop_btns.items():
            mine = bool(self.loop) and self.loop.get('beats') == beats
            if mine and on:
                b.setStyleSheet(f'QPushButton {{ background:{LOOP_COLOR}; border-color:{LOOP_COLOR}; color:#101114; }}')
                b.setToolTip(f'Loop {beats} Beats läuft · Klick verlässt ihn (L)')
            elif mine:
                b.setStyleSheet(f'QPushButton {{ border-color:{LOOP_COLOR}; color:{LOOP_COLOR}; }}')
                b.setToolTip(f'Loop {beats} Beats gespeichert · L springt zurück hinein · Klick setzt einen neuen hier')
            else:
                b.setStyleSheet('')
                b.setToolTip(f'Loop über {beats} Beats ab hier (mit Q ab dem Beat) · läuft ein Loop: gleicher Anfang, neue Länge')

    def loop_button(self, beats):
        if not self.playing: self.message('Erst einen Track laden, dann Loops setzen.'); return
        if not (self.wf or {}).get('bpm'): self.message('Loops brauchen BPM und Beatgrid: den Track erst analysieren.'); return
        if self.loop and self.deck.loop_active():
            if self.loop.get('beats') == beats: return self.exit_loop()
            start = self.loop['start']                 # another size: same start, new length
        else:
            start = self.placed(self.deck.position())
        self.make_loop(start, beats)

    def make_loop(self, start, beats, on=True):
        t = self.playing
        dur = self.deck.duration() or t.get('duration') or 0
        end = start + beats * 60 / self.wf['bpm']
        if dur: end = min(end, dur)
        if end - start < 0.05: self.message('Für einen Loop ist hier zu wenig Track übrig.'); return
        c.set_loop(self.db, t['id'], start, end, beats)
        self.loop = c.track_loop(self.db, t['id'])
        self.deck.set_loop(self.loop['start'], self.loop['end'], on=on)
        self.update_loop_ui()
        self.message(f'Loop {beats} Beats: {fmt_time(self.loop["start"], True)} – {fmt_time(self.loop["end"], True)}')

    def exit_loop(self):
        if self.loop: self.deck.set_loop(self.loop['start'], self.loop['end'], on=False)
        self.update_loop_ui()

    def reloop(self):
        """L: back into the saved loop (from its start), or out of the running one."""
        if not self.playing or not self.loop: return
        if self.deck.loop_active(): return self.exit_loop()
        self.deck.set_loop(self.loop['start'], self.loop['end'], on=True)
        self.seek(self.loop['start']); self.update_loop_ui()

    def delete_loop(self):
        if not self.playing: return
        c.delete_loop(self.db, self.playing['id']); self.loop = None
        self.deck.set_loop(None); self.update_loop_ui(); self.message('Loop gelöscht.')

    def loop_menu(self):
        if not self.playing: return
        m = QMenu(self)
        if self.loop:
            lp = self.loop
            m.addSection(f"Loop {lp.get('beats') or ''} · {fmt_time(lp['start'], True)} – {fmt_time(lp['end'], True)}")
            if self.deck.loop_active(): m.addAction('Loop verlassen (L)', self.exit_loop)
            else: m.addAction('Zurück in den Loop (L)', self.reloop)
            m.addAction('Loop löschen', self.delete_loop)
        else: m.addAction('Noch kein Loop gesetzt').setEnabled(False)
        m.exec(QCursor.pos())

    # transport
    def play_pause(self):
        if not self.playing: return self.play_selected()
        if self.cue_hold: self.cue_hold = False; return    # CUE held + Play: keeps playing, like on the MCX8000
        if self.deck.is_playing(): self.deck.pause()
        else: self.deck.play()

    def jump(self, beats):
        if not self.playing: return
        step = 60 / self.wf['bpm'] * abs(beats) if self.wf and self.wf.get('bpm') else 5.0
        self.seek(max(0.0, self.deck.position() + (step if beats > 0 else -step)))

    def seek(self, sec):
        if not self.playing: return
        looping = self.deck.loop_active()
        self.deck.seek(sec)
        if looping and not self.deck.loop_active(): self.update_loop_ui()   # jumped out of the loop
        self.tick()

    def playback_changed(self, playing):
        self.play_btn.setText('❚❚' if playing else '▶')
        (self.timer.start if playing else self.timer.stop)(); self.tick()

    def tick(self):
        pos = self.deck.position()
        dur = self.deck.duration() or (self.playing or {}).get('duration') or 0
        self.detail.set_position(pos); self.overview.set_position(pos)
        self.time.setText(f'{fmt_time(pos, True)} / {fmt_time(dur)}')

    def keyPressEvent(self, e):
        if not isinstance(QApplication.focusWidget(), QLineEdit):
            if e.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right) and e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                return self.jump(-8 if e.key() == Qt.Key.Key_Left else 8)
            if e.key() == Qt.Key.Key_Space: return self.play_pause()      # e.g. while the sidebar has the focus
        super().keyPressEvent(e)

    # ----- window -----
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls(): e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths: self.import_paths(paths)

    def column_menu(self, pos):
        hh = self.table.horizontalHeader(); m = QMenu(self)
        m.addSection('Spalten anzeigen')
        for i, (label, key, _) in enumerate(COLUMNS):
            if key == 'title': continue
            a = m.addAction(label); a.setCheckable(True); a.setChecked(not hh.isSectionHidden(i))
            a.toggled.connect(lambda on, i=i: hh.setSectionHidden(i, not on))
        m.exec(hh.mapToGlobal(pos))

    def restore(self):
        s = self.settings
        if s.value('win/geometry'): self.restoreGeometry(s.value('win/geometry'))
        else:
            screen = self.screen().availableGeometry() if self.screen() else None
            w, h = (min(1560, int(screen.width() * .94)), min(960, int(screen.height() * .92))) if screen else (1360, 860)
            self.resize(max(1100, w), max(700, h))
        if s.value('win/split'): self.split.restoreState(s.value('win/split'))
        # column layout only if it was saved with the same columns (new columns in an update)
        if s.value('win/header') and s.value('win/columns') == ','.join(k for _, k, _ in COLUMNS):
            self.table.horizontalHeader().restoreState(s.value('win/header'))
        self.detail.set_window(float(s.value('player/zoom', 8.0)))

    def closeEvent(self, e):
        if self.job:
            if QMessageBox.question(self, 'SAPE beenden', f'„{self.job.label}“ läuft noch. Abbrechen und beenden?') != QMessageBox.StandardButton.Yes:
                e.ignore(); return
            self.job.stop.set(); self.job.wait(30000)
        editor = self.table.findChild(QLineEdit, 'inline')
        if editor:   # an open genre/tags edit is saved, not lost
            self.table.commitData(editor); self.table.closeEditor(editor, QAbstractItemDelegate.EndEditHint.NoHint)
        s = self.settings
        s.setValue('win/geometry', self.saveGeometry()); s.setValue('win/split', self.split.saveState())
        s.setValue('win/header', self.table.horizontalHeader().saveState()); s.setValue('win/columns', ','.join(k for _, k, _ in COLUMNS))
        s.setValue('player/zoom', self.detail.window)
        if self.background: self.background.stop.set(); self.background.wait(10000)
        if self.backup_job: self.backup_job.wait(60000)       # a backup is never cut off halfway
        self.backup_timer.stop()
        self.deck.shutdown(); self.closed = True; self.db.close(); e.accept()


def activate_running(name):
    """Ask the instance that owns this library to come to the front."""
    from PySide6.QtCore import QCoreApplication
    app = QCoreApplication.instance() or QCoreApplication(sys.argv)
    s = QLocalSocket(); s.connectToServer(name)
    if s.waitForConnected(1500): s.write(b'show'); s.waitForBytesWritten(1000); s.disconnectFromServer()


def run(dbpath, data_dir, smoke=False, screenshot=None, server_name=None, setup=None):
    os.environ.setdefault('QT_LOGGING_RULES', 'qt.multimedia.ffmpeg*=false')
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName('SAPE'); app.setApplicationDisplayName('SAPE'); app.setOrganizationName('manueo')
    app.setWindowIcon(QIcon(resource('packaging/SAPE.png')))
    sape_theme.apply(app)
    w = MainWindow(dbpath, data_dir)
    if server_name:
        QLocalServer.removeServer(server_name)
        server = QLocalServer(w); server.listen(server_name)
        def show():
            conn = server.nextPendingConnection()
            if conn: conn.close()
            w.showNormal(); w.raise_(); w.activateWindow()
        server.newConnection.connect(show)
    w.show()
    if not smoke: QTimer.singleShot(800, w.whats_new)
    if setup: setup(w)
    if smoke:
        def finish():
            try:
                if screenshot: w.grab().save(str(screenshot))
                print(f"SMOKE OK tracks={len(w.tracks)} playlists={len(w.playlists)} analysis={an.available()} "
                      f"audio={os.environ.get('SAPE_AUDIO') or 'device'}", flush=True)
            finally: w.close(); app.quit()      # never hang, also if the check fails
        QTimer.singleShot(1200, finish)
    return app.exec()
