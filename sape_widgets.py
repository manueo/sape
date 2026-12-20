"""Qt building blocks: track table (model, proxy, view), sidebar tree, waveforms."""
import json, math, time
from pathlib import Path

import numpy as np
from PySide6.QtCore import (QAbstractTableModel, QItemSelectionModel, QMimeData, QModelIndex, QPointF, QRect, QRectF, QSize,
                            QSortFilterProxyModel, Qt, QTimer, Signal)
from PySide6.QtCore import QStringListModel
from PySide6.QtGui import QColor, QCursor, QDrag, QFont, QImage, QPainter, QPen, QPolygonF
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
           ('MCX', 'compat', 66), ('Playlists', 'playlists', 160), ('Hinzugefügt', 'added', 118), ('Ort', 'path', 320)]
COL = {key: i for i, (_, key, _) in enumerate(COLUMNS)}
INLINE = ('genre', 'tags')              # edited in place with a double click
PLAY_ON_DOUBLE_CLICK = ('title', 'artist')
REVEAL_ON_DOUBLE_CLICK = ('path',)
# MCX column: what happens to the file on export. Conversion only ever happens there, on the target.
COMPAT = {'ok': ('OK', 'green'), 'convert': ('→ WAV', 'warn'), 'unknown': ('?', 'muted'), 'missing': ('fehlt', 'danger')}


def compat_label(t):
    """MCX column: OK, → WAV (lossless source) or → MP3 (lossy source), ?, fehlt."""
    if t['missing']: return COMPAT['missing'][0]
    if t['compatibility'] == 'convert':
        return '→ ' + core.conversion(t)['kind'].upper()
    return COMPAT[t['compatibility']][0]
ENERGY_DOT, ENERGY_STEP, ENERGY_PAD = 10, 14, 6
LAST = 1e12  # sorts empty values to the end


def fmt_time(sec, ms=False):
    if sec is None or not math.isfinite(sec): return '—'
    sec = max(0.0, sec)
    m, s = divmod(sec, 60)
    return f'{int(m)}:{s:06.3f}' if ms else f'{int(m)}:{int(s):02d}'

def added_text(iso):
    """Import time (stored as UTC ISO) as local '16.12.2026 09:47'."""
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(iso)).astimezone().strftime('%d.%m.%Y %H:%M')
    except (TypeError, ValueError):
        return ''

def place_text(path):
    """Where a file lies, with the home folder as ~."""
    home = str(Path.home())
    path = str(path or '')
    return '~' + path[len(home):] if path == home or path.startswith(home + '/') else path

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
        t['_added'] = added_text(t.get('added'))
        t['_place'] = place_text(t.get('path'))
        t['_search'] = ' '.join(str(t.get(k) or '') for k in ('title', 'artist', 'album', 'genre', 'tags', 'musical_key', 'camelot', 'bpm', 'path')).casefold() \
            + ' ' + t['_quality'][0].casefold() + ' ' + t['_place'].casefold() + ' ' + t['_added'] + ' ' + str(t.get('added') or '')[:10] \
            + ' ' + str(t.get('playlists') or '').casefold()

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
                        'OK = spielt der MCX8000 direkt (WAV, MP3, AAC mit 44.1 kHz), wird unverändert kopiert\n'
                        '→ WAV = verlustfreie Quelle (FLAC, AIFF …), wird zur einfachen WAV: 16 bit, 44.1 kHz, Stereo\n'
                        '→ MP3 = verlustbehaftete Quelle (OGG, MP3 mit 48 kHz …), wird zur MP3: 320 kbps, 44.1 kHz, Stereo')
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
                return compat_label(t)
            if key == 'artist': return (t.get('artist') or '').replace(';', ', ')   # multi-artist tags
            if key == 'added': return t['_added']
            if key == 'path': return t['_place']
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
            if key in ('artist', 'bytes', 'added', 'path'): return QColor(C['muted'])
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
            if key == 'path': return t['path'] + ('\nDatei fehlt' if t['missing'] else '\nDoppelklick zeigt die Datei im Finder')
            if key == 'playlists': return '\n'.join(t.get('playlists', '').split(' · ')) or 'In keiner Playlist'
            if key == 'added': return f"In SAPE importiert am {t['_added']}" if t['_added'] else None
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


class ElideMiddleDelegate(QStyledItemDelegate):
    """Long paths: keep the start and the file name, drop the middle."""
    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        option.textElideMode = Qt.TextElideMode.ElideMiddle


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
    removeRequested = Signal()
    navRequested = Signal()                  # ←: to the sidebar
    sortRequested = Signal()                 # →: sort the selection into a playlist
    moveRequested = Signal(int)              # -1 up, +1 down (playlists)
    jumpRequested = Signal(int)              # beats, from the arrow keys
    filesDropped = Signal(list)
    reorderDropped = Signal(list, int)       # track ids, target position in playlist
    revealRequested = Signal()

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
        self.doubleClicked.connect(self._double_clicked)
        self._hover = None

    def _double_clicked(self, index):
        key = COLUMNS[index.column()][1]
        if key in PLAY_ON_DOUBLE_CLICK: self.playRequested.emit()
        elif key in REVEAL_ON_DOUBLE_CLICK: self.revealRequested.emit()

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
        if mod & Qt.KeyboardModifier.AltModifier and k in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            return self.moveRequested.emit(-1 if k == Qt.Key.Key_Up else 1)
        if k in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            # ⇧←/⇧→ jump in the player; ← goes to the sidebar, → opens "sort into playlist" next to the row
            if mod & Qt.KeyboardModifier.ShiftModifier: return self.jumpRequested.emit(-8 if k == Qt.Key.Key_Left else 8)
            if not mod & ~Qt.KeyboardModifier.KeypadModifier:
                return (self.navRequested if k == Qt.Key.Key_Left else self.sortRequested).emit()
        super().keyPressEvent(e)

    def select_track(self, tid):
        """Make the row of track tid the only selected and current row; False if it is not shown."""
        m = self.model()
        for r in range(m.rowCount()):
            if m.index(r, 0).data(TRACK_ROLE)['id'] == tid:
                self.select_row(r); return True
        return False

    def select_row(self, r):
        m = self.model()
        if not m.rowCount(): return
        r = max(0, min(r, m.rowCount() - 1))
        idx = m.index(r, COL['title'])
        self.selectionModel().setCurrentIndex(idx, QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows)
        self.scrollTo(idx)

    def row_of(self, tid):
        m = self.model()
        return next((r for r in range(m.rowCount()) if m.index(r, 0).data(TRACK_ROLE)['id'] == tid), None)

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


PLAYLIST_MIME = 'application/x-sape-playlist'


class NavTree(QTreeWidget):
    """Sidebar: library views, the playlist tree (drop targets for tracks; playlists can be dragged onto
    other playlists or onto the PLAYLISTS header), devices."""
    tracksDropped = Signal(int, list)
    filesDropped = Signal(list)
    playlistMoved = Signal(int, object)      # playlist id, new parent id or None (top level)
    leaveRequested = Signal()                # keyboard: back to the track list
    activated = Signal(object)               # keyboard: Enter on an item (its TRACK_ROLE data)
    EXPAND_AFTER = 700                       # ms hovering a closed folder while dragging opens it
    FLASH = 650                              # ms the target stays marked after a drop

    def __init__(self):
        super().__init__()
        self.setObjectName('nav')
        self.setHeaderHidden(True); self.setColumnCount(2)
        self.setIndentation(14); self.setRootIsDecorated(True); self.setUniformRowHeights(True)
        self.setAcceptDrops(True); self.setDragEnabled(True); self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDropIndicatorShown(False)    # the target is marked as a whole (paintEvent)
        # a mouse click keeps the focus in the track list (Space plays there); ← in the list moves it here
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(0, self.header().ResizeMode.Stretch)
        self.header().setSectionResizeMode(1, self.header().ResizeMode.ResizeToContents)
        self.drop_target = None              # item marked while something is dragged over it
        self._expand = QTimer(self); self._expand.setSingleShot(True); self._expand.timeout.connect(self._expand_target)
        self._flash = QTimer(self); self._flash.setSingleShot(True); self._flash.timeout.connect(lambda: self.mark(None))

    # ----- marking the drop target -----
    def mark(self, item):
        if item is not self.drop_target:
            self.drop_target = item
            self._expand.stop()
            if item is not None and item.childCount() and not item.isExpanded(): self._expand.start(self.EXPAND_AFTER)
            self.viewport().update()

    def _expand_target(self):
        if self.drop_target is not None: self.drop_target.setExpanded(True)

    def flash(self, item):
        """Keep the target marked for a moment after the drop: you see where the tracks went."""
        self.mark(item); self._expand.stop(); self._flash.start(self.FLASH)

    def paintEvent(self, e):
        super().paintEvent(e)
        item = self.drop_target
        if item is None: return
        try: r = self.visualItemRect(item)
        except RuntimeError: self.drop_target = None; return   # item was deleted (sidebar rebuilt)
        if not r.isValid(): return
        r = QRect(2, r.top() + 1, self.viewport().width() - 4, r.height() - 2)
        p = QPainter(self.viewport()); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(C['gold']); fill.setAlpha(60)
        p.setBrush(fill); p.setPen(QPen(QColor(C['gold']), 1.6))
        p.drawRoundedRect(QRectF(r).adjusted(0.8, 0.8, -0.8, -0.8), 6, 6)
        p.end()

    # ----- keyboard (focus comes from the track list with ←) -----
    def keyPressEvent(self, e):
        k = e.key(); item = self.currentItem()
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            info = item.data(0, TRACK_ROLE) if item else None
            if info: self.activated.emit(info)
            return self.leaveRequested.emit()
        if k in (Qt.Key.Key_Escape, Qt.Key.Key_Tab, Qt.Key.Key_Backtab): return self.leaveRequested.emit()
        if k == Qt.Key.Key_Space: return e.ignore()          # the window plays / pauses
        if k == Qt.Key.Key_Right and not e.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
            if item is not None and item.childCount() and not item.isExpanded(): item.setExpanded(True); return
            return self.leaveRequested.emit()
        if k in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            # skip headings and placeholders (not selectable)
            items = [it for it in self._visible_items() if it.flags() & Qt.ItemFlag.ItemIsSelectable]
            if items:
                i = items.index(item) if item in items else -1
                i = max(0, min(len(items) - 1, i + (1 if k == Qt.Key.Key_Down else -1)))
                self.setCurrentItem(items[i]); self.scrollToItem(items[i])
            return
        super().keyPressEvent(e)

    def _visible_items(self):
        out = []
        def walk(it):
            for i in range(it.childCount()):
                ch = it.child(i)
                if ch.isHidden(): continue
                out.append(ch)
                if ch.isExpanded(): walk(ch)
        walk(self.invisibleRootItem())
        return out

    def focusOutEvent(self, e):
        super().focusOutEvent(e); self.viewport().update()

    def item_for(self, kind, key):
        """The item of a view ('view', key) or playlist ('playlist', id)."""
        for it in self.findItems('', Qt.MatchFlag.MatchContains | Qt.MatchFlag.MatchRecursive):
            info = it.data(0, TRACK_ROLE)
            if info and info[0] == kind and info[1] == key: return it
        return None

    def clear(self):
        # the window rebuilds the sidebar after a drop: the marked target must survive that
        info = self.drop_target.data(0, TRACK_ROLE) if self.drop_target is not None and self._flash.isActive() else None
        self.drop_target = None
        super().clear()
        self._keep = info

    def restore_mark(self):
        info, self._keep = getattr(self, '_keep', None), None
        if info: self.drop_target = self.item_for(info[0], info[1]); self.viewport().update()

    def _target(self, e):
        item = self.itemAt(e.position().toPoint())
        info = item.data(0, TRACK_ROLE) if item else None
        return info if info and info[0] == 'playlist' and not info[2] else None

    def _playlist_target(self, e):
        """Where a dragged playlist would go: ('into', id) onto a normal playlist, ('top', None) onto the header."""
        item = self.itemAt(e.position().toPoint())
        info = item.data(0, TRACK_ROLE) if item else None
        if info and info[0] == 'header': return ('top', None)
        if info and info[0] == 'playlist' and not info[2]: return ('into', info[1])
        return None

    @staticmethod
    def _dragged_playlist(md):
        try: return int(bytes(md.data(PLAYLIST_MIME)).decode())
        except ValueError: return None

    def startDrag(self, actions):
        item = self.currentItem()
        info = item.data(0, TRACK_ROLE) if item else None
        if not info or info[0] != 'playlist': return
        md = QMimeData(); md.setData(PLAYLIST_MIME, str(info[1]).encode())
        drag = QDrag(self); drag.setMimeData(md); drag.exec(Qt.DropAction.MoveAction)

    def dragEnterEvent(self, e):
        md = e.mimeData()
        if md.hasFormat(TRACK_MIME) or md.hasFormat(PLAYLIST_MIME) or md.hasUrls(): e.accept()
        else: e.ignore()

    def dragMoveEvent(self, e):
        super().dragMoveEvent(e)             # scrolls the sidebar near its edges; the decision follows
        md = e.mimeData(); item = self.itemAt(e.position().toPoint())
        if md.hasFormat(PLAYLIST_MIME):
            target = self._playlist_target(e)
            if target and target[1] != self._dragged_playlist(md):
                e.setDropAction(Qt.DropAction.MoveAction); e.accept(); self.mark(item)
            else: e.ignore(); self.mark(None)
            return
        if md.hasFormat(TRACK_MIME) and self._target(e):
            e.setDropAction(Qt.DropAction.CopyAction); e.accept(); self.mark(item)
        elif md.hasUrls():
            e.setDropAction(Qt.DropAction.CopyAction); e.accept(); self.mark(None)
        else: e.ignore(); self.mark(None)

    def dragLeaveEvent(self, e):
        super().dragLeaveEvent(e); self.mark(None)

    def dropEvent(self, e):
        md = e.mimeData(); item = self.itemAt(e.position().toPoint())
        self._expand.stop()
        if md.hasFormat(PLAYLIST_MIME):
            target, pid = self._playlist_target(e), self._dragged_playlist(md)
            if target and pid is not None and target[1] != pid:
                e.setDropAction(Qt.DropAction.MoveAction); e.accept()
                self.mark(None); self.playlistMoved.emit(pid, target[1]); return
            self.mark(None); e.ignore(); return
        if md.hasFormat(TRACK_MIME) and (target := self._target(e)):
            e.setDropAction(Qt.DropAction.CopyAction); e.accept()
            self.flash(item)
            self.tracksDropped.emit(target[1], json.loads(bytes(md.data(TRACK_MIME)).decode())); return
        self.mark(None)
        if md.hasUrls():
            paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
            if paths: self.filesDropped.emit(paths)
            e.accept(); return
        e.ignore()


# ---------- waveforms ----------

BAND_COLORS = [QColor(C['wave_low']), QColor(C['wave_mid']), QColor(C['wave_high'])]
BAND_SCALE = (1.0, 0.72, 0.45)   # nested: low outside, high inside
BAND_RGB = [np.array(c.getRgb()[:3], np.float32) for c in BAND_COLORS]
# Hot cue 1-8: red, orange, yellow, green, cyan, blue, violet, pink (one colour per pad, like on a controller)
HOT_COLORS = ['#ef4b3f', '#f28a24', '#f2c94c', '#4cc35a', '#2cc4d6', '#4f8bff', '#a66cf0', '#ef5fa7']
LOOP_COLOR = '#3ddc84'
SAMPLE_RGB = np.array([230, 237, 247], np.float32)
# detail view: visible seconds; below SAMPLES_FROM the real samples fade in over the bands
ZOOM_MIN, ZOOM_MAX = 0.25, 32.0
SAMPLES_FROM, SAMPLES_FULL = 2.0, 0.75


def band_array(values, width, height):
    """RGB float array of a centred 3-band waveform. values: (width, 3), uint8 0-255 or float 0-1.
    Bands are nested (low outside, high inside) with anti-aliased edges."""
    v = np.asarray(values, np.float32)
    if values.dtype == np.uint8: v = v / 255
    img = np.empty((height, width, 3), np.float32)
    img[:] = QColor(C['wave_bg']).getRgb()[:3]
    cy = (height - 1) / 2
    dist = np.abs(np.arange(height, dtype=np.float32) - cy)[:, None]
    for band in range(3):
        h = v[:, band] * BAND_SCALE[band] * (height / 2 - 1)
        cov = np.clip(h[None, :] - dist + 0.5, 0, 1)[..., None]
        img += (BAND_RGB[band] - img) * cov
    return img

def to_image(img):
    height, width = img.shape[:2]
    out = np.empty((height, width, 4), np.uint8)
    out[..., :3] = np.round(img); out[..., 3] = 255
    return QImage(out.data, width, height, width * 4, QImage.Format.Format_RGBA8888).copy()

def band_image(values, width, height):
    return to_image(band_array(values, width, height))

def add_samples(img, mins, maxs, strength):
    """The real waveform (per pixel min/max, -1..1) over the bands, which are dimmed so it stands out.
    Each column is filled from min to max with anti-aliased ends, at least one pixel thick."""
    height = img.shape[0]
    bg = np.array(QColor(C['wave_bg']).getRgb()[:3], np.float32)
    img += (bg - img) * (0.62 * strength)
    ok = ~np.isnan(mins)
    if not ok.any(): return img
    half = height / 2 - 1; cy = (height - 1) / 2
    top = np.where(ok, cy - np.nan_to_num(maxs) * half, 0)
    bot = np.where(ok, cy - np.nan_to_num(mins) * half, -1)
    thin = bot - top < 1
    mid = (top + bot) / 2
    top = np.where(thin, mid - 0.5, top); bot = np.where(thin, mid + 0.5, bot)
    y = np.arange(height, dtype=np.float32)[:, None]
    cov = np.clip(np.minimum(y + 0.5 - top[None, :], bot[None, :] - y + 0.5), 0, 1)
    cov[:, ~ok] = 0
    img += (SAMPLE_RGB - img) * (cov * (0.92 * strength))[..., None]
    return img

def wave_values(frames, start, stop, width):
    """Per-pixel values 0-1 for columns frames[start:stop] (fractional positions): the maximum over
    each pixel when zoomed out, linear interpolation between column centres when zoomed in."""
    out = np.zeros((width, 3), np.float32)
    n = len(frames) if frames is not None else 0
    if not n or width <= 0 or stop <= start: return out
    per_px = (stop - start) / width
    if per_px >= 1:
        return resample(frames, start, stop, width).astype(np.float32) / 255
    x = start + (np.arange(width) + 0.5) * per_px - 0.5
    ok = (x >= -0.5) & (x <= n - 0.5)
    if ok.any():
        f = frames.astype(np.float32) / 255
        for band in range(3): out[ok, band] = np.interp(x[ok], np.arange(n), f[:, band])
    return out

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
        self.hot = {}          # slot -> seconds
        self.loop = None       # {'start', 'end', 'beats'} in seconds
        self.loop_on = False

    def set_hot_cues(self, hot):
        self.hot = dict(hot or {}); self.update()

    def set_loop(self, loop, on=False):
        self.loop, self.loop_on = (dict(loop) if loop else None), bool(on and loop); self.update()

    def draw_loop(self, p, X, t0, t1, h, label=True):
        """The loop as a green band: strong while it plays, faint when it is only saved."""
        lp = self.loop
        if not lp or lp['end'] < t0 or lp['start'] > t1: return
        x0, x1 = X(max(lp['start'], t0)), X(min(lp['end'], t1))
        col = QColor(LOOP_COLOR)
        col.setAlpha(70 if self.loop_on else 28); p.fillRect(QRectF(x0, 0, max(1.0, x1 - x0), h), col)
        col.setAlpha(255 if self.loop_on else 150)
        for t in (lp['start'], lp['end']):
            if t0 <= t <= t1: p.fillRect(QRectF(X(t) - 1, 0, 2, h), col)
        if label and t0 <= lp['start'] <= t1:
            text = f"LOOP {lp['beats']}" if lp.get('beats') else 'LOOP'
            small = QFont(self.font()); small.setPointSizeF(max(7.0, small.pointSizeF() - 3)); small.setBold(True); p.setFont(small)
            tw = p.fontMetrics().horizontalAdvance(text) + 8
            x = X(lp['start'])
            p.fillRect(QRectF(x + 1, 15, tw, 13), col)
            p.setPen(QColor('#101114')); p.drawText(QRectF(x + 1, 15, tw, 13), Qt.AlignmentFlag.AlignCenter, text)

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

    def draw_hot_cues(self, p, X, t0, t1, h, flags=True):
        """Hot cues: a line in the pad colour, with a numbered flag at the top in the detail view."""
        small = QFont(self.font()); small.setPointSizeF(max(7.0, small.pointSizeF() - 3)); small.setBold(True); p.setFont(small)
        for slot, t in sorted(self.hot.items()):
            if not t0 <= t <= t1: continue
            x = X(t); col = QColor(HOT_COLORS[(slot - 1) % len(HOT_COLORS)])
            if flags:
                p.fillRect(QRectF(x - 1, 0, 2, h), col)
                p.fillRect(QRectF(x, 0, 13, 13), col)
                p.setPen(QColor('#101114')); p.drawText(QRectF(x, 0, 13, 13), Qt.AlignmentFlag.AlignCenter, str(slot))
            else:
                p.fillRect(QRectF(x - 1, 0, 2, h * 0.45), col)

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
            self.cache = band_image(wave_values(ov, 0, len(ov), w), w, h)
        p.drawImage(0, 0, self.cache)
        X = lambda t: t / self.duration * w
        for t, k in self.grid_beats(0, self.duration):
            if k % 64 == 0: p.fillRect(QRectF(X(t), 0, 1, h), QColor(255, 255, 255, 70))
            elif k % 16 == 0: p.fillRect(QRectF(X(t), h - 4, 1, 4), QColor(255, 255, 255, 60))
        self.draw_loop(p, X, 0, self.duration, h, label=False)
        self.draw_hot_cues(p, X, 0, self.duration, h, flags=False)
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
    Mouse wheel zooms (down to a quarter second, then with the real samples), dragging scrubs,
    right click asks for a menu at that point in time."""
    menuAt = Signal(float)

    def __init__(self):
        super().__init__(78)
        self.window = 8.0
        self.frames = None
        self.drag = None
        self.samples = None     # callable(t0, t1, width) -> (mins, maxs) or None: the decoded audio
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def changed(self):
        d = (self.wf or {}).get('detail') or b''
        self.frames = np.frombuffer(d, np.uint8).reshape(-1, 3) if d else None

    def sizeHint(self): return QSize(800, 84)

    def time_at(self, x):
        return self.pos + (x / max(1, self.width()) - 0.5) * self.window

    def set_window(self, sec):
        self.window = float(min(ZOOM_MAX, max(ZOOM_MIN, sec))); self.update()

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
        img = band_array(wave_values(self.frames, t0 * fps, t1 * fps, w), w, h)
        strength = min(1.0, max(0.0, (SAMPLES_FROM - self.window) / (SAMPLES_FROM - SAMPLES_FULL)))
        mm = self.samples(t0, t1, w) if strength > 0 and self.samples else None
        if mm is not None: add_samples(img, mm[0], mm[1], strength)
        p.drawImage(0, 0, to_image(img))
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
        self.draw_loop(p, X, t0, t1, h)
        self.draw_hot_cues(p, X, t0, t1, h)
        cue = self.wf.get('cue')
        if cue is not None and t0 <= cue <= t1:
            x = X(cue); p.fillRect(QRectF(x, 0, 1, h), QColor(C['gold'])); self.draw_cue(p, x)
        p.fillRect(QRectF(w / 2 - 1, 0, 2, h), QColor('#ff4d4d'))
        # zoom: visible time span, top right
        span = f'{self.window:.2f} s'.replace('.', ',') if self.window < 10 else f'{self.window:.0f} s'
        p.setFont(small); tw = p.fontMetrics().horizontalAdvance(span)
        p.fillRect(QRectF(w - tw - 10, 2, tw + 8, 13), QColor(0, 0, 0, 140))
        p.setPen(QColor(C['faint'])); p.drawText(QRectF(w - tw - 10, 2, tw + 8, 13), Qt.AlignmentFlag.AlignCenter, span)

    def wheelEvent(self, e):
        steps = e.angleDelta().y() / 120
        self.set_window(self.window * (0.8 ** steps))

    def mousePressEvent(self, e):
        if not self.duration: return
        if e.button() == Qt.MouseButton.RightButton:
            self.menuAt.emit(max(0.0, min(self.duration, self.time_at(e.position().x())))); return
        if e.button() == Qt.MouseButton.LeftButton:
            self.drag = (e.position().x(), self.pos); self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self.drag and e.buttons() & Qt.MouseButton.LeftButton:
            x0, p0 = self.drag
            self.seek.emit(max(0.0, min(self.duration, p0 - (e.position().x() - x0) / max(1, self.width()) * self.window)))

    def mouseReleaseEvent(self, e):
        self.drag = None; self.setCursor(Qt.CursorShape.OpenHandCursor)
