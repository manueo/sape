"""SAPE main window (Qt): library, playlists, analysis, player, export."""
import json, os, shutil, subprocess, sys, threading
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QItemSelectionModel, QSettings, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QKeySequence
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QAbstractItemDelegate, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QFrame, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QSlider, QSpinBox, QSplitter, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

import sape_analysis as an
import sape_core as c
import sape_theme
from sape_theme import C
from sape_widgets import (COL, COLUMNS, INLINE, TRACK_ROLE, DetailWave, EnergyDelegate, InlineDelegate, KeyDelegate,
                          NavTree, OverviewWave, TrackModel, TrackProxy, TrackTable, bpm_text, fmt_time, size_text, tag_list)

VERSION = '0.5.1'
AUDIO_FILTER = 'Audio (' + ' '.join('*' + e for e in sorted(c.EXTS)) + ')'
VIEWS = [('all', '▤  Alle Tracks'), ('recent', '◷  Neu hinzugefügt'), ('unanalyzed', '⌁  Nicht analysiert'), ('missing', '⚠  Fehlende Dateien')]


def resource(rel):
    base = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))
    return str(base / rel)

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
            if not p['smart'] and (not edit or p['id'] != edit['id']): self.parent_box.addItem(p['name'], p['id'])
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
    def __init__(self, parent, db, playlists, volumes, target='', preselect=()):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle('Export / USB synchronisieren'); self.setMinimumSize(560, 520)
        lay = QVBoxLayout(self)
        n = QLabel('Portabler Export: Musik + M3U8-Playlists in SAPE_EXPORT. Das native MCX8000-Format (Engine Library) '
                   'folgt nach Analyse eines Referenzsticks.'); n.setProperty('role', 'notice'); n.setWordWrap(True); lay.addWidget(n)
        form = QFormLayout(); lay.addLayout(form)
        row = QHBoxLayout(); self.target = QLineEdit(target); self.target.setPlaceholderText('/Volumes/USB-STICK')
        pick = QPushButton('Auswählen…'); pick.clicked.connect(self.pick); row.addWidget(self.target); row.addWidget(pick)
        form.addRow('Ziel', row)
        if volumes:
            self.vol = QComboBox(); self.vol.addItem('– Laufwerk wählen –', '')
            for v in volumes: self.vol.addItem(f"{v['name']} · {size_text(v['free'])} frei", v['path'])
            self.vol.currentIndexChanged.connect(lambda: self.vol.currentData() and self.target.setText(self.vol.currentData()))
            form.addRow('Laufwerk', self.vol)
        self.tree = QTreeWidget(); self.tree.setObjectName('checklist'); self.tree.setHeaderHidden(True)
        def walk(parent_id, node):
            for p in playlists:
                if p['parent_id'] != parent_id: continue
                it = QTreeWidgetItem([f"{p['name']}  ({len(p['track_ids'])})"]); it.setData(0, TRACK_ROLE, p['id'])
                it.setCheckState(0, Qt.CheckState.Checked if p['id'] in preselect else Qt.CheckState.Unchecked)
                node.addChild(it); walk(p['id'], it)
        walk(None, self.tree.invisibleRootItem())
        self.tree.expandAll(); lay.addWidget(QLabel('Playlists')); lay.addWidget(self.tree, 1)
        self.convert = QCheckBox('Für den MCX8000 konvertieren (verlustfreie Quellen → WAV 44.1, sonst → MP3 320)')
        self.convert.setChecked(True); lay.addWidget(self.convert)
        self.plan = QLabel(); self.plan.setProperty('role', 'hint'); self.plan.setWordWrap(True); lay.addWidget(self.plan)
        bb = QDialogButtonBox(); self.go = bb.addButton('Synchronisieren', QDialogButtonBox.ButtonRole.AcceptRole); bb.addButton(QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.check); bb.rejected.connect(self.reject); lay.addWidget(bb)
        self.tree.itemChanged.connect(self.update_plan); self.convert.toggled.connect(self.update_plan); self.target.textChanged.connect(self.update_plan)
        self.update_plan()

    def pick(self):
        d = QFileDialog.getExistingDirectory(self, 'Exportziel wählen', self.target.text() or '/Volumes')
        if d: self.target.setText(d)

    def ids(self):
        out, stack = [], [self.tree.invisibleRootItem()]
        while stack:
            it = stack.pop()
            for i in range(it.childCount()):
                ch = it.child(i); stack.append(ch)
                if ch.checkState(0) == Qt.CheckState.Checked: out.append(ch.data(0, TRACK_ROLE))
        return out

    def update_plan(self):
        ids = self.ids()
        if not ids: self.plan.setText('Mindestens eine Playlist wählen.'); self.go.setEnabled(False); return
        try: picks, tracks, missing, warnings = c.export_plan(self.db, ids, self.convert.isChecked())
        except ValueError as e: self.plan.setText(str(e)); self.go.setEnabled(False); return
        txt = f"{len(tracks)} Tracks · {len(picks)} Playlists · {size_text(sum(t['bytes'] for t in tracks.values()))} Originaldaten"
        if warnings and self.convert.isChecked():
            n = c.conversion_counts(tracks)
            parts = [f"{n['wav']} → WAV 44.1 (verlustfrei)" if n['wav'] else '', f"{n['mp3']} → MP3 320" if n['mp3'] else '', f"{n['copy']} unverändert" if n['copy'] else '']
            txt += '\nBeim Export: ' + ', '.join(x for x in parts if x) + '. Die Originale bleiben, wie sie sind.'
        elif warnings: txt += f"\n{len(warnings)} Track(s) werden unverändert kopiert und laufen am MCX8000 eventuell nicht."
        if missing: txt += '\nFehlende Dateien: ' + ', '.join(missing[:6])
        self.plan.setText(txt); self.go.setEnabled(bool(self.target.text().strip()) and not missing)

    def check(self):
        if not Path(self.target.text().strip()).expanduser().is_dir(): QMessageBox.warning(self, 'Export', 'Zielordner existiert nicht.'); return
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
        self.view, self.job, self.playing, self.wf, self.pending_seek = 'all', None, None, None, None
        self.background, self.closed = None, False
        self.setWindowTitle('SAPE — Standalone Player Engine')
        self.setAcceptDrops(True)
        self.build_ui(); self.build_menus()
        self.player = QMediaPlayer(self); self.audio = QAudioOutput(self); self.player.setAudioOutput(self.audio)
        self.audio.setVolume(self.settings.value('player/volume', 80, int) / 100); self.volume.setValue(int(self.audio.volume() * 100))
        self.player.playbackStateChanged.connect(self.playback_changed)
        self.player.errorOccurred.connect(lambda e, s: self.message('Wiedergabe: ' + s))
        self.player.mediaStatusChanged.connect(self.media_status)
        self.timer = QTimer(self); self.timer.setInterval(33); self.timer.timeout.connect(self.tick)
        if Path('/Volumes').is_dir():
            self.watch = QFileSystemWatcher(['/Volumes'], self)
            self.watch.directoryChanged.connect(lambda *_: QTimer.singleShot(800, self.refresh_devices))
        self.refresh(first=True)
        self.restore()
        QTimer.singleShot(1500, self, self.fill_file_info)

    def fill_file_info(self):
        """Libraries from 0.4 have no bitrates yet: probe them quietly, without blocking import/analysis."""
        if self.closed or self.background or not shutil.which('ffprobe') or not c.needs_bitrates(self.db): return
        job = Job(self.dbpath, 'Dateiinfos ergänzen', c.fill_bitrates, None); self.background = job
        job.progressed.connect(lambda d, n: not self.job and self.message(f'Dateiinfos (Qualität) ergänzen: {d} / {n}'))
        def done(*_):
            self.background = None; job.wait()
            if not self.job: self.refresh(); self.message('Dateiinfos ergänzt.')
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
        bv = QVBoxLayout(); bv.setSpacing(0); bv.addWidget(QLabel('SAPE', objectName='brand')); bv.addWidget(QLabel(f'STANDALONE PLAYER ENGINE / {VERSION[:3]}', objectName='brandSub')); th.addLayout(bv)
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
        self.search = QLineEdit(objectName='search'); self.search.setPlaceholderText('⌕  Titel, Künstler, Genre, Tags, Tonart (8A) suchen …'); self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.search_changed); bar.addWidget(self.search, 1)
        self.sel_info = QLabel(); self.sel_info.setProperty('role', 'hint'); bar.addWidget(self.sel_info)
        mv.addLayout(bar)
        self.model = TrackModel(); self.proxy = TrackProxy(); self.proxy.setSourceModel(self.model)
        self.table = TrackTable(); self.table.setModel(self.proxy); self.table.setItemDelegateForColumn(COL['key'], KeyDelegate(self.table))
        self.energy_delegate = EnergyDelegate(self.table); self.energy_delegate.clicked.connect(lambda tid, n: self.set_energy(n, [tid]))
        self.table.setItemDelegateForColumn(COL['energy'], self.energy_delegate)
        inline = InlineDelegate(self.table, self.suggestions)
        for key in INLINE: self.table.setItemDelegateForColumn(COL[key], inline)
        self.model.edited.connect(self.inline_edit)
        hh = self.table.horizontalHeader()
        for i, (_, key, w) in enumerate(COLUMNS): hh.resizeSection(i, w)
        hh.setSectionResizeMode(COL['title'], QHeaderView.ResizeMode.Stretch); hh.setMinimumSectionSize(30)
        hh.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu); hh.customContextMenuRequested.connect(self.column_menu)
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        hh.sortIndicatorChanged.connect(lambda *_: self.update_reorder())
        self.table.selectionModel().selectionChanged.connect(lambda *_: self.selection_changed())
        self.table.playRequested.connect(self.play_selected); self.table.playPause.connect(self.play_pause)
        self.table.energyKey.connect(self.set_energy); self.table.removeRequested.connect(self.remove_selected)
        self.table.moveRequested.connect(self.move_selected); self.table.filesDropped.connect(self.import_paths)
        self.table.reorderDropped.connect(self.reorder_drop); self.table.jumpRequested.connect(self.jump)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu); self.table.customContextMenuRequested.connect(self.table_menu)
        mv.addWidget(self.table, 1)
        split.addWidget(main); split.setStretchFactor(1, 1); split.setSizes([222, 1100])
        outer.addWidget(split, 1)

        player = QFrame(objectName='player'); pv = QVBoxLayout(player); pv.setContentsMargins(16, 10, 16, 10); pv.setSpacing(8)
        self.detail = DetailWave(); self.detail.seek.connect(self.seek); pv.addWidget(self.detail)
        self.overview = OverviewWave(); self.overview.seek.connect(self.seek); self.overview.setFixedHeight(40); pv.addWidget(self.overview)
        row = QHBoxLayout(); row.setSpacing(12)
        nv = QVBoxLayout(); nv.setSpacing(1)
        self.now_title = QLabel('Kein Track geladen', objectName='nowTitle'); self.now_artist = QLabel('Doppelklick oder Enter zum Vorhören', objectName='nowArtist')
        self.wave_info = QLabel('', objectName='waveInfo')
        for w in (self.now_title, self.now_artist, self.wave_info): w.setMinimumWidth(10); nv.addWidget(w)
        nw = QWidget(); nw.setLayout(nv); nw.setMinimumWidth(220); row.addWidget(nw, 2)
        self.cue_btn = QPushButton('CUE'); self.cue_btn.setProperty('kind', 'cue'); self.cue_btn.clicked.connect(self.cue); self.cue_btn.setToolTip('Zum Cue-Punkt (pausiert, wenn abgespielt wird)')
        self.play_btn = QPushButton('▶'); self.play_btn.setProperty('kind', 'transport'); self.play_btn.clicked.connect(self.play_pause); self.play_btn.setToolTip('Abspielen / Pause (Leertaste)')
        row.addWidget(self.cue_btn); row.addWidget(self.play_btn)
        self.time = QLabel('0:00.000 / 0:00', objectName='time'); self.time.setFixedWidth(140); row.addWidget(self.time)
        row.addStretch(1)
        self.volume = QSlider(Qt.Orientation.Horizontal); self.volume.setRange(0, 100); self.volume.setFixedWidth(90)
        self.volume.valueChanged.connect(lambda v: (self.audio.setVolume(v / 100), self.settings.setValue('player/volume', v)))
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
        m.addSeparator(); q = act(m, 'SAPE beenden', self.close, 'Ctrl+Q'); q.setMenuRole(QAction.MenuRole.QuitRole)
        m = mb.addMenu('Bearbeiten')
        act(m, 'Track bearbeiten …', self.edit_track, 'Ctrl+I'); act(m, 'Suchen', lambda: (self.search.setFocus(), self.search.selectAll()), 'Ctrl+F')
        act(m, 'Im Finder zeigen', self.reveal_selected, 'Ctrl+Shift+R')
        m.addSeparator(); act(m, 'Aus Bibliothek entfernen …', self.delete_tracks)
        m = mb.addMenu('Playlist')
        act(m, 'Neue Playlist …', lambda: self.new_playlist(), 'Ctrl+N'); act(m, 'Neue Smart-Playlist …', lambda: self.new_playlist(smart=True), 'Ctrl+Shift+N')
        m = mb.addMenu('Analyse')
        act(m, 'Auswahl analysieren …', self.analyze_selected, 'Ctrl+Shift+A'); act(m, 'Alle nicht analysierten analysieren', self.analyze_missing)
        m.addSeparator(); self.auto_act = act(m, 'Nach Import automatisch analysieren', lambda on: self.settings.setValue('analysis/auto', on), checkable=True)
        self.auto_act.setChecked(self.settings.value('analysis/auto', True, bool))
        m = mb.addMenu('Wiedergabe')
        act(m, 'Abspielen / Pause', self.play_pause); act(m, 'Zum Cue', self.cue)
        act(m, '8 Beats zurück  (←)', lambda: self.jump(-8)); act(m, '8 Beats vor  (→)', lambda: self.jump(8))

    # ----- data -----
    def refresh(self, first=False):
        keep = set(self.table.selected_ids()) if not first else set()
        self.tracks = [c.decorate(r) for r in self.db.execute(c.TRACK_LIST + ' ORDER BY t.id DESC')]
        self.by_id = {t['id']: t for t in self.tracks}
        self.load_playlists()
        self.volumes = c.volumes()
        if isinstance(self.view, int) and not self.playlist(self.view): self.view = 'all'
        self.build_nav(); self.show_view(keep)
        ok = an.available()
        self.pill.setText(' · '.join(['LOCAL', 'FFMPEG' if shutil.which('ffmpeg') else 'OHNE FFMPEG', 'ANALYSE' if ok else 'KEINE ANALYSE']))
        self.pill.setProperty('state', 'on' if ok else 'off'); self.pill.setToolTip(an.missing_reason() or 'Analyse bereit.')
        self.pill.style().unpolish(self.pill); self.pill.style().polish(self.pill)

    def load_playlists(self):
        self.playlists = []
        for p in self.db.execute('SELECT * FROM playlists ORDER BY name COLLATE NOCASE,id'):
            d = dict(p); d['track_ids'] = [t['id'] for t in c.playlist_tracks(self.db, p['id'])]; self.playlists.append(d)

    def refresh_devices(self):
        self.volumes = c.volumes(); self.build_nav()

    def playlist(self, pid): return next((p for p in self.playlists if p['id'] == pid), None)

    def build_nav(self):
        self.nav.clear()
        def header(text):
            it = QTreeWidgetItem([text]); it.setFlags(Qt.ItemFlag.NoItemFlags)
            f = QFont(self.nav.font()); f.setPointSizeF(max(8.0, f.pointSizeF() - 3)); f.setBold(True); f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.2)
            it.setFont(0, f); it.setForeground(0, QColor(sape_theme.C['muted'])); self.nav.addTopLevelItem(it); return it
        header('BIBLIOTHEK')
        counts = {'all': len(self.tracks), 'recent': len(self.view_rows('recent')), 'unanalyzed': len(self.view_rows('unanalyzed')), 'missing': len(self.view_rows('missing'))}
        for key, text in VIEWS:
            it = QTreeWidgetItem([text, str(counts[key])]); it.setData(0, TRACK_ROLE, ('view', key, False)); self.nav.addTopLevelItem(it)
        header('PLAYLISTS')
        def walk(parent_id, node):
            for p in self.playlists:
                if p['parent_id'] != parent_id: continue
                it = QTreeWidgetItem([('⌁  ' if p['smart'] else '▱  ') + p['name'], str(len(p['track_ids']))])
                it.setData(0, TRACK_ROLE, ('playlist', p['id'], bool(p['smart'])))
                it.setToolTip(0, 'Smart-Playlist' if p['smart'] else 'Tracks hierher ziehen')
                node.addChild(it); walk(p['id'], it)
        walk(None, self.nav.invisibleRootItem())
        if not self.playlists:
            it = QTreeWidgetItem(['   Noch keine Playlist']); it.setFlags(Qt.ItemFlag.NoItemFlags); self.nav.addTopLevelItem(it)
        header('GERÄTE')
        for v in self.volumes:
            # free space like Finder (decimal GB), short so the sidebar keeps room for the names
            it = QTreeWidgetItem(['⏏  ' + v['name'], f"{v['free'] / 1e9:.0f} GB"]); it.setData(0, TRACK_ROLE, ('device', v['path'], False))
            it.setToolTip(0, f"{v['path']} · {size_text(v['free'])} frei – klicken zum Exportieren"); self.nav.addTopLevelItem(it)
        if not self.volumes:
            it = QTreeWidgetItem(['   Kein USB-Laufwerk']); it.setFlags(Qt.ItemFlag.NoItemFlags); self.nav.addTopLevelItem(it)
        self.nav.expandAll(); self.select_nav()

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
        p = self.playlist(view)
        return [self.by_id[i] for i in p['track_ids'] if i in self.by_id] if p else []

    def show_view(self, keep=()):
        rows = [dict(t) for t in self.view_rows(self.view)]
        self.model.set_rows(rows)
        p = self.playlist(self.view) if isinstance(self.view, int) else None
        self.eyebrow.setText(('SMART PLAYLIST' if p['smart'] else 'PLAYLIST') if p else 'COLLECTION')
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
        self.stats.setText(f"{len(rows)} Tracks · {long_time(sum(t['duration'] or 0 for t in rows))} · {size_text(sum(t['bytes'] or 0 for t in rows))}")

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
        self.table.reorder_enabled = bool(p and not p['smart'] and not self.search.text().strip()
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

    def report(self, title, r):
        names = {'added': 'Neu', 'updated': 'Aktualisiert', 'duplicates': 'Bereits vorhanden / Duplikate', 'analyzed': 'Analysiert',
                 'path': 'Ziel', 'copied': 'Kopiert', 'converted': 'Konvertiert', 'skipped': 'Unverändert', 'playlists': 'Playlists', 'message': 'Hinweis'}
        lines = [f'{names[k]}: {v}' for k, v in r.items() if k in names]
        details = [f"Fehler: {e}" for e in r.get('errors', [])] + [f"Formatwarnung: {w}" for w in r.get('warnings', [])]
        box = QMessageBox(self); box.setWindowTitle(title); box.setText(title)
        box.setInformativeText('\n'.join(lines) + (f"\n\n{len(details)} Hinweis(e) – siehe Details." if details else ''))
        if details: box.setDetailedText('\n'.join(details))
        box.setIcon(QMessageBox.Icon.Warning if r.get('errors') else QMessageBox.Icon.Information); box.exec()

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
        d = ExportDialog(self, self.db, self.playlists, self.volumes, target, preselect)
        if not d.exec(): return
        tgt, ids, conv = d.target.text().strip(), d.ids(), d.convert.isChecked()
        self.run_job('Export', lambda db, pr, st: c.portable_export(db, tgt, ids, conv), lambda r: self.report('Export abgeschlossen', r))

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
        try: c.add_entries(self.db, pid, ids); self.db.commit()
        except ValueError as e: self.message(str(e)); return
        self.refresh(); self.message(f"{len(ids)} Track(s) → {self.playlist(pid)['name']}")

    def remove_selected(self):
        p = self.playlist(self.view) if isinstance(self.view, int) else None
        ids = self.table.selected_ids()
        if not ids: return
        if not p or p['smart']: self.message('Entfernen aus Playlists. Aus der Bibliothek: Bearbeiten → Aus Bibliothek entfernen.'); return
        c.remove_entries(self.db, p['id'], ids); self.refresh(); self.message(f'{len(ids)} Track(s) aus „{p["name"]}“ entfernt.')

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
        d = PlaylistDialog(self, self.playlists, smart, parent_id)
        if not d.exec(): return
        name, parent, rules = d.values()
        pid = c.create_playlist(self.db, name, parent, rules)
        ids = self.table.selected_ids()
        if not rules and ids and QMessageBox.question(self, 'Playlist', f'{len(ids)} ausgewählte(n) Track(s) hinzufügen?') == QMessageBox.StandardButton.Yes:
            c.add_entries(self.db, pid, ids); self.db.commit()
        self.refresh(); self.set_view(pid)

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

    # ----- sidebar / context menus -----
    def nav_clicked(self, item):
        d = item.data(0, TRACK_ROLE)
        if not d: return
        if d[0] in ('view', 'playlist'): self.set_view(d[1])
        elif d[0] == 'device': self.select_nav(); self.export_dialog(target=d[1])

    def nav_menu(self, pos):
        it = self.nav.itemAt(pos); d = it.data(0, TRACK_ROLE) if it else None
        m = QMenu(self)
        if d and d[0] == 'playlist':
            pid = d[1]
            m.addAction('Umbenennen …', lambda: self.rename_playlist(pid))
            if d[2]: m.addAction('Regeln bearbeiten …', lambda: self.edit_rules(pid))
            else: m.addAction('Neue Unterplaylist …', lambda: self.new_playlist(parent_id=pid))
            m.addAction('Exportieren …', lambda: self.export_dialog(preselect=[pid]))
            m.addSeparator(); m.addAction('Löschen …', lambda: self.delete_playlist(pid))
        elif d and d[0] == 'device':
            m.addAction('Hierhin exportieren …', lambda: self.export_dialog(target=d[1])); m.addAction('Im Finder zeigen', lambda: reveal(d[1]))
        else:
            m.addAction('Neue Playlist …', lambda: self.new_playlist()); m.addAction('Neue Smart-Playlist …', lambda: self.new_playlist(smart=True))
        m.exec(self.nav.viewport().mapToGlobal(pos))

    def table_menu(self, pos):
        ids = self.table.selected_ids()
        if not ids: return
        p = self.playlist(self.view) if isinstance(self.view, int) else None
        m = QMenu(self)
        m.addAction('Abspielen', self.play_selected); m.addAction('Bearbeiten …', self.edit_track)
        a = m.addAction(f'Analysieren ({len(ids)}) …', lambda: self.analyze(ids)); a.setEnabled(an.available() and not self.job)
        sub = m.addMenu('Zu Playlist')
        for q in self.playlists:
            if not q['smart']: sub.addAction(q['name'], lambda pid=q['id']: self.add_to_playlist(pid, ids))
        if sub.isEmpty(): sub.addAction('Neue Playlist …', lambda: self.new_playlist())
        en = m.addMenu('Energy')
        for n in range(6): en.addAction('●' * n + '○' * (5 - n) + f'   ({n})', lambda n=n: self.set_energy(n))
        if p and not p['smart']: m.addAction('Aus Playlist entfernen', self.remove_selected)
        m.addSeparator(); m.addAction('Im Finder zeigen', self.reveal_selected); m.addAction('Aus Bibliothek entfernen …', self.delete_tracks)
        m.exec(self.table.viewport().mapToGlobal(pos))

    # ----- player -----
    def play_selected(self):
        t = self.table.current_track()
        if t: self.load(self.by_id.get(t['id'], t), play=True)

    def load(self, t, play=True):
        if t['missing']: self.message('Datei fehlt: ' + t['path']); return
        self.playing = t
        self.player.setSource(QUrl.fromLocalFile(t['path']))
        self.now_title.setText(t['title']); self.now_artist.setText(t['artist'] or '—')
        self.reload_wave()
        # like a deck: the track loads at its cue point (applied once the media is loaded)
        self.pending_seek = self.wf.get('cue') if self.wf else None
        if play: self.player.play()
        self.tick()

    def media_status(self, s):
        if s in (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia) and self.pending_seek:
            self.player.setPosition(int(self.pending_seek * 1000)); self.pending_seek = None
        self.tick()

    def reload_wave(self):
        t = self.playing
        if not t: return
        row = self.db.execute('SELECT * FROM analysis WHERE track_id=?', (t['id'],)).fetchone()
        self.wf = an.waveform(row) if row else None
        for w in (self.detail, self.overview): w.set_data(self.wf, t['duration'])
        if self.wf:
            parts = [bpm_text(self.wf['bpm']) + ' BPM', self.wf['camelot'] and f"{self.wf['camelot']} ({self.wf['key']})", self.wf['lufs'] is not None and f"{self.wf['lufs']:.1f} LUFS"]
            self.wave_info.setText('  ·  '.join(x for x in parts if x))
        else: self.wave_info.setText('Noch nicht analysiert')

    def play_pause(self):
        if not self.playing: return self.play_selected()
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState: self.player.pause()
        else: self.player.play()

    def cue(self):
        if not self.playing: return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState: self.player.pause()
        self.seek((self.wf or {}).get('cue') or 0.0)

    def jump(self, beats):
        if not self.playing: return
        step = 60 / self.wf['bpm'] * abs(beats) if self.wf and self.wf.get('bpm') else 5.0
        self.seek(max(0.0, self.player.position() / 1000 + (step if beats > 0 else -step)))

    def seek(self, sec):
        if self.playing: self.player.setPosition(int(sec * 1000)); self.tick()

    def playback_changed(self, state):
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.play_btn.setText('❚❚' if playing else '▶')
        (self.timer.start if playing else self.timer.stop)(); self.tick()

    def tick(self):
        pos = self.player.position() / 1000
        dur = (self.player.duration() / 1000) or (self.playing or {}).get('duration') or 0
        self.detail.set_position(pos); self.overview.set_position(pos)
        self.time.setText(f'{fmt_time(pos, True)} / {fmt_time(dur)}')

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right) and not isinstance(QApplication.focusWidget(), QLineEdit):
            return self.jump(-8 if e.key() == Qt.Key.Key_Left else 8)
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
        self.detail.window = float(s.value('player/zoom', 8.0))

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
        self.player.stop(); self.closed = True; self.db.close(); e.accept()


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
    if setup: setup(w)
    if smoke:
        def finish():
            if screenshot: w.grab().save(str(screenshot))
            print(f'SMOKE OK tracks={len(w.tracks)} analysis={an.available()} audio={w.player.isAvailable()}', flush=True)
            w.close(); app.quit()
        QTimer.singleShot(1200, finish)
    return app.exec()
