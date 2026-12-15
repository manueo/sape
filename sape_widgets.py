"""Qt building blocks: track table (model, proxy, view), sidebar tree, waveforms."""
import json, math, time
from pathlib import Path

import numpy as np
from PySide6.QtCore import (QAbstractTableModel, QMimeData, QModelIndex, QPointF, QRectF, QSize,
                            QSortFilterProxyModel, Qt, Signal)
from PySide6.QtCore import QStringListModel
from PySide6.QtGui import QColor, QCursor, QFont, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCompleter, QLineEdit, QStyle, QStyledItemDelegate,
                               QTableView, QToolTip, QTreeWidget, QWidget)

import sape_analysis as an
import sape_core as core
from sape_theme import C, camelot_color

TRACK_MIME = 'application/x-sape-tracks'
SORT_ROLE = Qt.ItemDataRole.UserRole + 1
SEARCH_ROLE = Qt.ItemDataRole.UserRole + 2
TRACK_ROLE = Qt.ItemDataRole.UserRole

COLUMNS = [('#', 'pos', 36), ('Titel', 'title', 240), ('Künstler', 'artist', 150), ('BPM', 'bpm', 62),
           ('Key', 'key', 78), ('LUFS', 'lufs', 50), ('Energy', 'energy', 84), ('Genre', 'genre', 92),
           ('Tags', 'tags', 100), ('Zeit', 'duration', 50), ('Qualität', 'quality', 100), ('Größe', 'bytes', 76),
           ('MCX', 'compat', 66)]
COL = {key: i for i, (_, key, _) in enumerate(COLUMNS)}
INLINE = ('genre', 'tags')              # edited in place with a double click
PLAY_ON_DOUBLE_CLICK = ('title', 'artist')
# MCX column: what happens to the file on export. Conversion only ever happens there, on the target.
COMPAT = {'ok': ('OK', 'green'), 'convert': ('→ WAV', 'warn'), 'unknown': ('?', 'muted'), 'missing': ('fehlt', 'danger')}
ENERGY_DOT, ENERGY_STEP, ENERGY_PAD = 10, 14, 6
LAST = 1e12  # sorts empty values to the end


def fmt_time(sec, ms=False):
    if sec is None or not math.isfinite(sec): return '—'
    sec = max(0.0, sec)
    m, s = divmod(sec, 60)
    return f'{int(m)}:{s:06.3f}' if ms else f'{int(m)}:{int(s):02d}'

def size_text(n):
    if not n: return '—'
    return f'{n / 1073741824:.2f} GB' if n >= 1073741824 else f'{n / 1048576:.1f} MB'

def tag_list(text):
    out = []
    for x in str(text or '').split(','):
        x = ' '.join(x.split())
        if x and x.casefold() not in (y.casefold() for y in out): out.append(x)
    return out

def bpm_text(b):
    return '—' if b is None else f'{b:.2f}'

def camelot_sort(code):
    try: return int(code[:-1]) + (0.5 if code.endswith('B') else 0)
    except (TypeError, ValueError): return LAST

def unsure_bpm(t): return t.get('analysis') == 'ok' and (t.get('bpm_confidence') or 0) < 0.15
def unsure_key(t): return t.get('analysis') == 'ok' and t.get('key_confidence') is not None and t['key_confidence'] < 0.03


class TrackModel(QAbstractTableModel):
    edited = Signal(int, str, str)          # track id, field, new value (inline edits)

    def __init__(self):
        super().__init__()
        self.rows = []
        self.italic = QFont(); self.italic.setItalic(True)

    @staticmethod
    def prepare(t, pos):
        t['_pos'] = pos
        t['_quality'] = core.quality(t)
        t['_search'] = ' '.join(str(t.get(k) or '') for k in ('title', 'artist', 'album', 'genre', 'tags', 'musical_key', 'camelot', 'bpm', 'path')).casefold() + ' ' + t['_quality'][0].casefold()

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = rows
        for i, t in enumerate(rows): self.prepare(t, i + 1)
        self.endResetModel()

    def update_tracks(self, tracks):
        """Replace changed tracks in place: keeps scroll position, selection and editor state."""
        index = {t['id']: i for i, t in enumerate(self.rows)}
        for t in tracks:
            i = index.get(t['id'])
            if i is None: continue
            t = dict(t); self.prepare(t, self.rows[i]['_pos']); self.rows[i] = t
            self.dataChanged.emit(self.index(i, 0), self.index(i, len(COLUMNS) - 1))

    def rowCount(self, parent=QModelIndex()): return 0 if parent.isValid() else len(self.rows)
    def columnCount(self, parent=QModelIndex()): return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal:
            if role == Qt.ItemDataRole.DisplayRole: return COLUMNS[section][0].upper()
            if role == Qt.ItemDataRole.ToolTipRole and COLUMNS[section][1] == 'lufs': return 'Integrierte Lautheit (EBU R128)'
            if role == Qt.ItemDataRole.ToolTipRole and COLUMNS[section][1] == 'compat':
                return ('Was beim Export für den MCX8000 passiert (das Original bleibt immer unverändert):\n'
                        'OK = wird unverändert kopiert\n→ WAV = verlustfreie Quelle, wird als WAV 44.1 kHz geschrieben\n'
                        '→ MP3 = verlustbehaftete Quelle (z. B. OGG), wird als MP3 320 kbps geschrieben')
            if role == Qt.ItemDataRole.ToolTipRole and COLUMNS[section][1] in INLINE: return 'Doppelklick zum Bearbeiten'
            if role == Qt.ItemDataRole.ToolTipRole and COLUMNS[section][1] == 'energy': return 'Klick auf einen Kreis setzt die Energy (nochmal klicken: 0)'
        return None

    def flags(self, index):
        f = super().flags(index)
        if not index.isValid(): return f
        f |= Qt.ItemFlag.ItemIsDragEnabled
        if COLUMNS[index.column()][1] in INLINE: f |= Qt.ItemFlag.ItemIsEditable
        return f

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        key = COLUMNS[index.column()][1]
        if role != Qt.ItemDataRole.EditRole or key not in INLINE: return False
        t = self.rows[index.row()]
        value = ', '.join(tag_list(value)) if key == 'tags' else ' '.join(str(value or '').split())
        if value != (t.get(key) or ''): self.edited.emit(t['id'], key, value)
        return True

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid(): return None
        t = self.rows[index.row()]
        key = COLUMNS[index.column()][1]
        if role == TRACK_ROLE: return t
        if role == SEARCH_ROLE: return t['_search']
        if role == Qt.ItemDataRole.EditRole and key in INLINE: return t.get(key) or ''
        if role == Qt.ItemDataRole.DisplayRole:
            if key == 'pos': return str(t['_pos'])
            if key == 'bpm': return bpm_text(t['bpm'])
            if key == 'key': return t['musical_key'] or '—'
            if key == 'lufs': return '—' if t.get('lufs') is None else f"{t['lufs']:.1f}"
            if key == 'energy': return ''                       # painted by EnergyDelegate
            if key == 'duration': return fmt_time(t['duration'])
            if key == 'quality': return t['_quality'][0]
            if key == 'bytes': return size_text(t.get('bytes'))
            if key == 'compat':
                if not t['missing'] and t['compatibility'] == 'convert': return '→ ' + core.conversion(t)['kind'].upper()
                return COMPAT['missing' if t['missing'] else t['compatibility']][0]
            if key == 'artist': return (t.get('artist') or '').replace(';', ', ')   # multi-artist tags
            return t.get(key) or ''
        if role == SORT_ROLE:
            if key == 'pos': return t['_pos']
            if key == 'key': return camelot_sort(t.get('camelot'))
            if key in ('bpm', 'lufs', 'duration', 'bytes'): return LAST if t.get(key) is None else float(t[key])
            if key == 'quality': return float(t['_quality'][1])
            if key == 'energy': return t['energy']
            if key == 'compat': return 'missing' if t['missing'] else t['compatibility']
            v = str(t.get(key) or '').casefold()
            return v or '￿'
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if key in ('pos', 'bpm', 'lufs', 'duration', 'bytes'): return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ForegroundRole:
            if key == 'pos': return QColor(C['faint'])
            if key in ('artist', 'bytes'): return QColor(C['muted'])
            if key == 'quality': return QColor(C['text'] if t['_quality'][1] >= 256 else C['muted'])
            if key == 'energy': return QColor(C['gold'])
            if key == 'compat': return QColor(C[COMPAT['missing' if t['missing'] else t['compatibility']][1]])
            if key == 'bpm' and t.get('analysis') == 'stale': return QColor(C['warn'])
            if (key == 'bpm' and unsure_bpm(t)) or (key == 'key' and unsure_key(t)): return QColor(C['muted'])
            if t['missing']: return QColor(C['faint'])
        if role == Qt.ItemDataRole.FontRole:
            if key == 'title':
                f = QFont(); f.setWeight(QFont.Weight.DemiBold); return f
            if (key == 'bpm' and unsure_bpm(t)) or (key == 'key' and unsure_key(t)): return self.italic
        if role == Qt.ItemDataRole.ToolTipRole:
            if key in ('title', 'artist'): return t['path'] + '\nDoppelklick spielt den Track'
            if key == 'quality': return t['_quality'][2]
            if key == 'bytes' and t.get('bytes'): return f"{t['bytes']:,} Bytes".replace(',', '.')
            if key == 'compat': return core.compat_reason(t)
            if key == 'bpm' and t.get('analysis') == 'stale': return 'Datei oder Analyseverfahren geändert: neu analysieren.'
            if key == 'bpm' and unsure_bpm(t): return 'Unsicheres Grid: Tempo schwankt (live gespielt?) oder kaum Rhythmus.'
            if key == 'key' and unsure_key(t): return 'Unsichere Tonart: Dur/Moll oder Quinte liegen nah beieinander.'
            if key == 'bpm' and t.get('analysis') == 'none': return 'Noch nicht analysiert.'
        return None

    def mimeTypes(self): return [TRACK_MIME]

    def mimeData(self, indexes):
        ids = list(dict.fromkeys(self.rows[i.row()]['id'] for i in indexes))
        m = QMimeData(); m.setData(TRACK_MIME, json.dumps(ids).encode())
        return m

    def supportedDragActions(self): return Qt.DropAction.CopyAction | Qt.DropAction.MoveAction


class TrackProxy(QSortFilterProxyModel):
    def __init__(self):
        super().__init__()
        self.tokens = []
        self.setSortRole(SORT_ROLE)

    def set_search(self, text):
        self.tokens = text.casefold().split()
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent):
        if not self.tokens: return True
        hay = self.sourceModel().index(row, 0, parent).data(SEARCH_ROLE)
        return all(t in hay for t in self.tokens)


class KeyDelegate(QStyledItemDelegate):
    """Camelot badge in the wheel's colour, then the key name."""
    def paint(self, p, option, index):
        t = index.data(TRACK_ROLE)
        self.initStyleOption(option, index)
        option.text = ''
        style = option.widget.style() if option.widget else QApplication.style()
        style.drawControl(style.ControlElement.CE_ItemViewItem, option, p, option.widget)
        r = option.rect.adjusted(6, 0, -4, 0)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        x = r.left()
        if t.get('camelot'):
            badge = QRectF(x, r.center().y() - 9, 32, 18)
            p.setBrush(camelot_color(t['camelot'])); p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(badge, 4, 4)
            f = QFont(option.font); f.setPointSizeF(max(8.0, f.pointSizeF() - 2)); f.setBold(True); p.setFont(f)
            p.setPen(QColor(C['bg'])); p.drawText(badge, Qt.AlignmentFlag.AlignCenter, t['camelot'])
            x += 38
        f = QFont(option.font); f.setItalic(unsure_key(t)); p.setFont(f)
        p.setPen(QColor(C['muted'] if unsure_key(t) else C['text']))
        p.drawText(QRectF(x, r.top(), r.right() - x, r.height()), int(Qt.AlignmentFlag.AlignVCenter), t.get('musical_key') or ('' if t.get('camelot') else '—'))
        p.restore()


class EnergyDelegate(QStyledItemDelegate):
    """Five dots; a click sets the energy right in the list (click the current value again for 0)."""
    clicked = Signal(int, int)               # track id, energy

    def __init__(self, view):
        super().__init__(view)
        self.view = view; self.last = (None, 0, 0.0)

    @staticmethod
    def hit(rect, x):
        n = int((x - rect.left() - ENERGY_PAD + (ENERGY_STEP - ENERGY_DOT) / 2) // ENERGY_STEP) + 1
        return n if 1 <= n <= 5 and x <= rect.left() + ENERGY_PAD + 5 * ENERGY_STEP else 0

    def paint(self, p, option, index):
        t = index.data(TRACK_ROLE)
        self.initStyleOption(option, index); option.text = ''
        style = option.widget.style() if option.widget else QApplication.style()
        style.drawControl(style.ControlElement.CE_ItemViewItem, option, p, option.widget)
        hover = 0
        if option.state & QStyle.StateFlag.State_MouseOver:
            hover = self.hit(option.rect, self.view.viewport().mapFromGlobal(QCursor.pos()).x())
        p.save(); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        gold, y = QColor(C['gold']), option.rect.center().y() - ENERGY_DOT / 2
        for i in range(1, 6):
            r = QRectF(option.rect.left() + ENERGY_PAD + (i - 1) * ENERGY_STEP, y, ENERGY_DOT, ENERGY_DOT)
            if hover:
                fill = QColor(gold) if i <= hover else None
                if fill and i > t['energy']: fill.setAlpha(120)
            else: fill = gold if i <= t['energy'] else None
            p.setPen(QPen(gold if fill or hover >= i else QColor(C['faint']), 1.2))
            p.setBrush(fill if fill else Qt.BrushStyle.NoBrush)
            p.drawEllipse(r.adjusted(0.6, 0.6, -0.6, -0.6))
        p.restore()

    def editorEvent(self, event, model, option, index):
        kind = event.type()
        if kind not in (event.Type.MouseButtonPress, event.Type.MouseButtonRelease, event.Type.MouseButtonDblClick): return False
        if event.button() != Qt.MouseButton.LeftButton: return False
        n = self.hit(option.rect, event.position().x())
        if not n: return False
        if kind == event.Type.MouseButtonRelease:
            t = index.data(TRACK_ROLE); now = time.monotonic()
            tid, prev, at = self.last
            # a quick second click (double click) on the same dot must not undo the first one
            repeat = tid == t['id'] and prev == n and now - at < QApplication.doubleClickInterval() / 1000
            value = n if repeat or n != t['energy'] else 0
            self.last = (t['id'], value, now)
            if value != t['energy']: self.clicked.emit(t['id'], value)
        return True                           # dots never select the row or start playback


class InlineDelegate(QStyledItemDelegate):
    """Line editor for genre and tags with suggestions from the library."""
    def __init__(self, view, suggestions):
        super().__init__(view)
        self.suggestions = suggestions        # callable(key) -> list of strings

    def createEditor(self, parent, option, index):
        key = COLUMNS[index.column()][1]
        e = QLineEdit(parent); e.setObjectName('inline'); e.setFrame(False)
        comp = (TagCompleter if key == 'tags' else QCompleter)(QStringListModel(self.suggestions(key)), e)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive); comp.setFilterMode(Qt.MatchFlag.MatchStartsWith)
        e.setCompleter(comp)
        e.setPlaceholderText('Tags, mit Komma getrennt' if key == 'tags' else 'Genre')
        return e

    def updateEditorGeometry(self, editor, option, index):
        editor.setGeometry(option.rect.adjusted(2, 4, -2, -4))


class TagCompleter(QCompleter):
    """Completes the tag after the last comma, keeps the ones before."""
    def splitPath(self, path): return [path.split(',')[-1].strip()]

    def pathFromIndex(self, index):
        done = self.widget().text().split(',')[:-1]
        return ', '.join([x.strip() for x in done if x.strip()] + [super().pathFromIndex(index)])


class TrackTable(QTableView):
    """Track list. Emits intents; the window decides what happens."""
    playRequested = Signal()
    playPause = Signal()
    energyKey = Signal(int)
    removeRequested = Signal()
    moveRequested = Signal(int)              # -1 up, +1 down (playlists)
    jumpRequested = Signal(int)              # beats, from the arrow keys
    filesDropped = Signal(list)
    reorderDropped = Signal(list, int)       # track ids, target position in playlist

    def __init__(self):
        super().__init__()
        self.reorder_enabled = False
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True); self.setAcceptDrops(True); self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.setAlternatingRowColors(True); self.setShowGrid(False); self.setWordWrap(False)
        self.setSortingEnabled(True)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        # double click edits genre/tags (model flags), plays on title/artist, does nothing elsewhere
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked)
        self.setMouseTracking(True)
        self.verticalHeader().hide(); self.verticalHeader().setDefaultSectionSize(34)
        self.horizontalHeader().setHighlightSections(False); self.horizontalHeader().setSectionsMovable(True)
        self.horizontalHeader().setStretchLastSection(False)
        self.doubleClicked.connect(lambda i: COLUMNS[i.column()][1] in PLAY_ON_DOUBLE_CLICK and self.playRequested.emit())
        self._hover = None

    def mouseMoveEvent(self, e):
        super().mouseMoveEvent(e)
        # energy dots preview the value under the mouse: repaint while moving inside the cell
        i = self.indexAt(e.position().toPoint())
        i = i if i.isValid() and COLUMNS[i.column()][1] == 'energy' else None
        for x in (self._hover, i):
            if x is not None: self.viewport().update(self.visualRect(x))
        self._hover = i

    def leaveEvent(self, e):
        if self._hover is not None: self.viewport().update(self.visualRect(self._hover)); self._hover = None
        super().leaveEvent(e)

    def keyPressEvent(self, e):
        k, mod = e.key(), e.modifiers()
        if k == Qt.Key.Key_Space: return self.playPause.emit()
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter): return self.playRequested.emit()
        if k in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace): return self.removeRequested.emit()
        if Qt.Key.Key_0 <= k <= Qt.Key.Key_5 and not mod & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier):
            return self.energyKey.emit(k - Qt.Key.Key_0)
        if mod & Qt.KeyboardModifier.AltModifier and k in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            return self.moveRequested.emit(-1 if k == Qt.Key.Key_Up else 1)
        if k in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            return self.jumpRequested.emit(-8 if k == Qt.Key.Key_Left else 8)
        super().keyPressEvent(e)

    def selected_ids(self):
        rows = sorted({i.row() for i in self.selectionModel().selectedRows()})
        return [self.model().index(r, 0).data(TRACK_ROLE)['id'] for r in rows]

    def current_track(self):
        i = self.currentIndex()
        if i.isValid() and self.selectionModel().isRowSelected(i.row(), QModelIndex()): return i.data(TRACK_ROLE)
        rows = self.selectionModel().selectedRows()
        return rows[0].data(TRACK_ROLE) if rows else None

    def _accepts(self, e):
        md = e.mimeData()
        return md.hasUrls() or (md.hasFormat(TRACK_MIME) and e.source() is self and self.reorder_enabled)

    def dragEnterEvent(self, e):
        if self._accepts(e): e.setDropAction(Qt.DropAction.MoveAction if e.source() is self else Qt.DropAction.CopyAction); e.accept()
        else: e.ignore()

    def dragMoveEvent(self, e):
        if self._accepts(e):
            super().dragMoveEvent(e)
            e.setDropAction(Qt.DropAction.MoveAction if e.source() is self else Qt.DropAction.CopyAction); e.accept()
        else: e.ignore()

    def dropEvent(self, e):
        md = e.mimeData()
        if md.hasUrls() and e.source() is not self:
            paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
            if paths: self.filesDropped.emit(paths)
            e.acceptProposedAction(); return
        if md.hasFormat(TRACK_MIME) and self.reorder_enabled:
            ids = json.loads(bytes(md.data(TRACK_MIME)).decode())
            idx = self.indexAt(e.position().toPoint())
            row = self.model().rowCount() if not idx.isValid() else idx.row()
            if idx.isValid() and e.position().y() > self.visualRect(idx).center().y(): row += 1
            self.reorderDropped.emit(ids, row)
            e.setDropAction(Qt.DropAction.MoveAction); e.accept(); return
        e.ignore()


class NavTree(QTreeWidget):
    """Sidebar: library views, playlists (drop targets), devices."""
    tracksDropped = Signal(int, list)
    filesDropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setObjectName('nav')
        self.setHeaderHidden(True); self.setColumnCount(2)
        self.setIndentation(14); self.setRootIsDecorated(False); self.setUniformRowHeights(True)
        self.setAcceptDrops(True); self.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(0, self.header().ResizeMode.Stretch)
        self.header().setSectionResizeMode(1, self.header().ResizeMode.ResizeToContents)

    def _target(self, e):
        item = self.itemAt(e.position().toPoint())
        info = item.data(0, TRACK_ROLE) if item else None
        return info if info and info[0] == 'playlist' and not info[2] else None

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(TRACK_MIME) or e.mimeData().hasUrls(): e.accept()
        else: e.ignore()

    def dragMoveEvent(self, e):
        md = e.mimeData()
        if md.hasUrls() or (md.hasFormat(TRACK_MIME) and self._target(e)):
            e.setDropAction(Qt.DropAction.CopyAction); e.accept()
        else: e.ignore()

    def dropEvent(self, e):
        md = e.mimeData()
        if md.hasFormat(TRACK_MIME) and (target := self._target(e)):
            self.tracksDropped.emit(target[1], json.loads(bytes(md.data(TRACK_MIME)).decode()))
            e.setDropAction(Qt.DropAction.CopyAction); e.accept(); return
        if md.hasUrls():
            paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
            if paths: self.filesDropped.emit(paths)
            e.accept(); return
        e.ignore()


# ---------- waveforms ----------

BAND_COLORS = [QColor(C['wave_low']), QColor(C['wave_mid']), QColor(C['wave_high'])]
BAND_SCALE = (1.0, 0.72, 0.45)   # nested: low outside, high inside


def band_image(columns, width, height):
    """RGBA image of a centred 3-band waveform; columns: uint8 array (width, 3)."""
    img = np.zeros((height, width, 4), np.uint8)
    img[:] = QColor(C['wave_bg']).getRgb()
    cy = (height - 1) / 2
    dist = np.abs(np.arange(height)[:, None] - cy)
    for band in range(3):
        h = columns[:, band].astype(np.float32) / 255 * BAND_SCALE[band] * (height / 2 - 1)
        img[dist <= h[None, :]] = BAND_COLORS[band].getRgb()
    return QImage(img.data, width, height, width * 4, QImage.Format.Format_RGBA8888).copy()

def resample(frames, start, stop, width):
    """Max per pixel over frames[start:stop] (fractional frame positions); zero outside the track."""
    out = np.zeros((width, 3), np.uint8)
    n = len(frames)
    if not n or width <= 0: return out
    edges = np.linspace(start, stop, width + 1)
    lo = np.floor(edges[:-1]).astype(np.int64)
    hi = np.maximum(lo + 1, np.floor(edges[1:]).astype(np.int64))
    valid = (hi > 0) & (lo < n)
    if not valid.any(): return out
    lo_c = np.clip(lo[valid], 0, n - 1)
    end = max(min(n, int(hi[valid][-1])), int(lo_c[-1]) + 1)
    # reduceat: max over [lo_i, lo_i+1); equal neighbours (zoomed in) just repeat frames[lo_i]
    out[valid] = np.maximum.reduceat(frames[:end], lo_c, axis=0)
    return out


class WaveBase(QWidget):
    seek = Signal(float)

    def __init__(self, height):
        super().__init__()
        self.setMinimumHeight(height); self.setMouseTracking(True)
        self.wf = None
        self.pos = 0.0
        self.duration = 0.0

    def set_data(self, wf, duration=None):
        self.wf = wf
        self.duration = (wf or {}).get('duration') or duration or 0.0
        self.changed(); self.update()

    def changed(self): pass

    def set_position(self, sec):
        self.pos = sec; self.update()

    def grid_beats(self, t0, t1):
        """(time, beat_number) for grid beats in [t0, t1]; beat_number % 4 == 0 is a downbeat."""
        wf = self.wf
        if not wf or not wf.get('bpm') or wf.get('grid_start') is None: return []
        p = 60 / wf['bpm']
        k0, k1 = math.ceil((t0 - wf['grid_start']) / p), math.floor((t1 - wf['grid_start']) / p)
        return [(wf['grid_start'] + k * p, k) for k in range(k0, k1 + 1)]

    def draw_cue(self, p, x):
        p.setBrush(QColor(C['gold'])); p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(QPolygonF([QPointF(x - 5, 0), QPointF(x + 5, 0), QPointF(x, 7)]))


class OverviewWave(WaveBase):
    """Whole track: 3 bands, phrase lines every 16 bars, cue, played part dimmed, click to seek."""
    def __init__(self):
        super().__init__(40)
        self.cache = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def changed(self): self.cache = None
    def resizeEvent(self, e): self.cache = None; super().resizeEvent(e)
    def sizeHint(self): return QSize(400, 44)

    def paintEvent(self, e):
        p = QPainter(self)
        w, h = self.width(), self.height()
        if not self.wf or not self.wf.get('overview') or not self.duration:
            p.fillRect(self.rect(), QColor(C['wave_bg'])); p.fillRect(0, h // 2, w, 1, QColor(C['line'])); return
        if self.cache is None or self.cache.width() != w:
            ov = np.frombuffer(self.wf['overview'], np.uint8).reshape(-1, 3)
            self.cache = band_image(resample(ov, 0, len(ov), w), w, h)
        p.drawImage(0, 0, self.cache)
        X = lambda t: t / self.duration * w
        for t, k in self.grid_beats(0, self.duration):
            if k % 64 == 0: p.fillRect(QRectF(X(t), 0, 1, h), QColor(255, 255, 255, 70))
            elif k % 16 == 0: p.fillRect(QRectF(X(t), h - 4, 1, 4), QColor(255, 255, 255, 60))
        if self.wf.get('cue') is not None: self.draw_cue(p, X(self.wf['cue']))
        x = X(self.pos)
        p.fillRect(QRectF(0, 0, x, h), QColor(11, 13, 17, 140))
        p.fillRect(QRectF(x - 0.75, 0, 1.5, h), QColor('#ffffff'))

    def _time(self, e): return max(0.0, min(1.0, e.position().x() / max(1, self.width()))) * self.duration

    def mousePressEvent(self, e):
        if self.duration: self.seek.emit(self._time(e))
    def mouseMoveEvent(self, e):
        if not self.duration: return
        if e.buttons() & Qt.MouseButton.LeftButton: self.seek.emit(self._time(e))
        QToolTip.showText(e.globalPosition().toPoint(), fmt_time(self._time(e)), self)


class DetailWave(WaveBase):
    """Zoomed, scrolling waveform around the playhead with beatgrid, like on a player deck.
    Mouse wheel zooms, dragging scrubs."""
    def __init__(self):
        super().__init__(78)
        self.window = 8.0
        self.frames = None
        self.drag = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def changed(self):
        d = (self.wf or {}).get('detail') or b''
        self.frames = np.frombuffer(d, np.uint8).reshape(-1, 3) if d else None

    def sizeHint(self): return QSize(800, 84)

    def paintEvent(self, e):
        p = QPainter(self)
        w, h = self.width(), self.height()
        fps = (self.wf or {}).get('detail_fps') or 0
        if self.frames is None or not fps:
            p.fillRect(self.rect(), QColor(C['wave_bg'])); p.fillRect(0, h // 2, w, 1, QColor(C['line']))
            p.setPen(QColor(C['faint']))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, 'Analyse zeigt hier Waveform und Beatgrid' if self.wf is None else '')
            return
        t0 = self.pos - self.window / 2; t1 = self.pos + self.window / 2
        p.drawImage(0, 0, band_image(resample(self.frames, t0 * fps, t1 * fps, w), w, h))
        X = lambda t: (t - t0) / self.window * w
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        small = QFont(self.font()); small.setPointSizeF(max(7.0, small.pointSizeF() - 3)); p.setFont(small)
        # grid on top of the waveform: a dark edge keeps the lines visible on the bright highs
        for t, k in self.grid_beats(t0, t1):
            x = round(X(t))
            if k % 4 == 0:
                phrase = k % 64 == 0
                p.fillRect(QRectF(x + 1, 0, 1, h), QColor(0, 0, 0, 170))
                p.fillRect(QRectF(x - 1 if phrase else x, 0, 2 if phrase else 1, h), QColor(C['gold']) if phrase else QColor(255, 255, 255, 210))
                label = str(k // 4 + 1); tw = p.fontMetrics().horizontalAdvance(label)
                p.fillRect(QRectF(x + 2, h - 14, tw + 6, 13), QColor(0, 0, 0, 150))
                p.setPen(QColor(C['gold']) if phrase else QColor(C['text'])); p.drawText(QPointF(x + 5, h - 4), label)
            else:
                p.fillRect(QRectF(x, 0, 1, h), QColor(255, 255, 255, 38))
                p.fillRect(QRectF(x, 0, 1, 8), QColor(255, 255, 255, 170)); p.fillRect(QRectF(x, h - 8, 1, 8), QColor(255, 255, 255, 170))
        cue = self.wf.get('cue')
        if cue is not None and t0 <= cue <= t1:
            x = X(cue); p.fillRect(QRectF(x, 0, 1, h), QColor(C['gold'])); self.draw_cue(p, x)
        p.fillRect(QRectF(w / 2 - 1, 0, 2, h), QColor('#ff4d4d'))

    def wheelEvent(self, e):
        steps = e.angleDelta().y() / 120
        self.window = float(min(32.0, max(2.0, self.window * (0.8 ** steps))))
        self.update()

    def mousePressEvent(self, e):
        if self.duration: self.drag = (e.position().x(), self.pos); self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self.drag and e.buttons() & Qt.MouseButton.LeftButton:
            x0, p0 = self.drag
            self.seek.emit(max(0.0, min(self.duration, p0 - (e.position().x() - x0) / max(1, self.width()) * self.window)))

    def mouseReleaseEvent(self, e):
        self.drag = None; self.setCursor(Qt.CursorShape.OpenHandCursor)
