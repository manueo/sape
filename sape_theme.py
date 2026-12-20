"""SAPE colours and Qt stylesheet: dark like a DJ booth, gold accent (same palette as the icon)."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QProxyStyle, QStyle

C = dict(
    bg='#101217', panel='#171a20', surface='#1c2028', header='#15181e', line='#2b3039', line2='#3b4350',
    text='#eef1f5', muted='#8b95a5', faint='#5f6876',
    gold='#e1b064', gold_hover='#ffd28b', gold_soft='#332b22', gold_line='#493b29', gold_text='#17130d',
    green='#7dc7a0', green_soft='#1c392e', warn='#f4bb75', warn_soft='#483321', danger='#f1a393',
    select='#302820', band=('#101217', '#13161b'),
    wave_low='#3d74e0', wave_mid='#e8a23a', wave_high='#f4f1ea', wave_bg='#0b0d11',
)


def camelot_color(code):
    """Same hue per Camelot number as on the wheel; minor (A) darker than major (B)."""
    try:
        n = int(code[:-1])
    except (TypeError, ValueError):
        return QColor(C['line2'])
    return QColor.fromHslF(((n - 1) * 30 % 360) / 360, 0.62, 0.58 if code.endswith('A') else 0.70)


class Style(QProxyStyle):
    """Fusion with check boxes that stay visible on the dark background (frame, gold when on)."""
    CHECKS = (QStyle.PrimitiveElement.PE_IndicatorCheckBox, QStyle.PrimitiveElement.PE_IndicatorItemViewItemCheck)

    def drawPrimitive(self, element, option, p, widget=None):
        if element not in self.CHECKS: return super().drawPrimitive(element, option, p, widget)
        on = bool(option.state & QStyle.StateFlag.State_On)
        enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
        side = min(option.rect.width(), option.rect.height(), 16) - 2
        r = QRectF(0, 0, side, side); r.moveCenter(QRectF(option.rect).center())
        p.save(); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(C['gold'] if on else C['faint'] if enabled else C['line2']), 1.2))
        p.setBrush(QColor(C['gold'] if on else '#181c24')); p.drawRoundedRect(r.adjusted(.5, .5, -.5, -.5), 3, 3)
        if on:
            path = QPainterPath(QPointF(r.left() + side * .24, r.top() + side * .52))
            path.lineTo(r.left() + side * .43, r.top() + side * .7); path.lineTo(r.left() + side * .76, r.top() + side * .3)
            p.setPen(QPen(QColor(C['gold_text']), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush); p.drawPath(path)
        p.restore()


def apply(app):
    app.setStyle(Style('Fusion'))
    p = QPalette()
    for role, key in ((QPalette.ColorRole.Window, 'bg'), (QPalette.ColorRole.Base, 'bg'),
                      (QPalette.ColorRole.AlternateBase, 'panel'), (QPalette.ColorRole.Button, 'surface'),
                      (QPalette.ColorRole.Text, 'text'), (QPalette.ColorRole.WindowText, 'text'),
                      (QPalette.ColorRole.ButtonText, 'text'), (QPalette.ColorRole.ToolTipBase, 'surface'),
                      (QPalette.ColorRole.ToolTipText, 'text'), (QPalette.ColorRole.PlaceholderText, 'faint'),
                      (QPalette.ColorRole.Highlight, 'select'), (QPalette.ColorRole.HighlightedText, 'text'),
                      (QPalette.ColorRole.Link, 'gold')):
        p.setColor(role, QColor(C[key]))
    p.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(C['faint']))
    p.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(C['faint']))
    app.setPalette(p)
    app.setStyleSheet(stylesheet(C))


def stylesheet(c):
    return f'''
QWidget {{ color:{c['text']}; font-size:13px; }}
QMainWindow, QDialog {{ background:{c['bg']}; }}
QToolTip {{ background:{c['surface']}; color:{c['text']}; border:1px solid {c['line2']}; padding:4px 6px; }}
QFrame#topbar {{ background:{c['header']}; border:0; border-bottom:1px solid {c['line']}; }}
QLabel#brand {{ font-size:21px; font-weight:900; letter-spacing:2px; }}
QLabel#brandMark {{ color:{c['gold']}; font-size:26px; }}
QLabel#brandSub {{ color:{c['muted']}; font-size:9px; letter-spacing:2px; font-weight:700; }}
QLabel#pill {{ color:{c['green']}; border:1px solid #416353; border-radius:10px; padding:2px 9px; font-size:10px; letter-spacing:1px; }}
QLabel#pill[state="off"] {{ color:{c['warn']}; border-color:#6b5031; }}
QFrame#sidebar {{ background:{c['panel']}; border:0; border-right:1px solid {c['line']}; }}
QTreeWidget#nav {{ background:transparent; border:0; outline:0; }}
QTreeWidget#nav::item {{ padding:6px 4px; border-radius:6px; color:{c['text']}; }}
QTreeWidget#nav::item:hover {{ background:{c['surface']}; }}
QTreeWidget#nav::item:selected {{ background:{c['gold_soft']}; color:{c['gold']}; }}
QTreeWidget#nav::item:disabled {{ color:{c['muted']}; font-size:10px; font-weight:700; letter-spacing:1px; background:transparent; }}
QLabel#eyebrow {{ color:{c['gold']}; font-size:10px; letter-spacing:2px; font-weight:700; }}
QLabel#viewTitle {{ font-size:28px; font-weight:800; }}
QLabel#stats, QLabel[role="hint"] {{ color:{c['muted']}; font-size:12px; }}
QLabel[role="notice"] {{ color:#f2c68a; background:#352a20; border:1px solid #6b5031; border-radius:7px; padding:8px 10px; }}
QLabel[role="error"] {{ color:{c['danger']}; }}
QPushButton, QToolButton {{ background:#272c35; border:1px solid #363d48; border-radius:7px; padding:6px 13px; min-height:18px; }}
QPushButton:hover, QToolButton:hover {{ border-color:{c['gold']}; color:{c['gold']}; }}
QPushButton:disabled, QToolButton:disabled {{ color:{c['faint']}; border-color:{c['line']}; }}
QPushButton[kind="primary"] {{ background:{c['gold']}; border-color:{c['gold']}; color:{c['gold_text']}; font-weight:700; }}
QPushButton[kind="primary"]:hover {{ background:{c['gold_hover']}; color:{c['gold_text']}; }}
QPushButton[kind="transport"], QToolButton[kind="transport"] {{ min-width:30px; font-size:15px; padding:5px 10px; }}
QPushButton[kind="cue"] {{ color:{c['gold']}; font-weight:800; letter-spacing:1px; }}
QPushButton[kind="hot"], QPushButton[kind="quantize"] {{ padding:0; min-height:0; font-weight:800; color:{c['muted']}; }}
QPushButton[kind="quantize"]:checked {{ color:{c['gold']}; border-color:{c['gold']}; background:{c['gold_soft']}; }}
QToolButton::menu-indicator {{ image:none; width:0; }}
QToolButton#eject {{ background:transparent; border:0; padding:0 2px; min-height:0; color:{c['muted']}; font-size:13px; }}
QToolButton#eject:hover {{ color:{c['gold']}; }}
QToolButton#eject:disabled {{ color:{c['faint']}; }}
QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{ background:#181c24; border:1px solid #3b4350; border-radius:6px; padding:5px 8px; selection-background-color:{c['gold_soft']}; }}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color:{c['gold']}; }}
QLineEdit#search {{ padding:7px 10px; }}
QLineEdit#inline {{ padding:0 6px; border:1px solid {c['gold']}; border-radius:4px; background:#20242d; }}
QComboBox QAbstractItemView {{ background:{c['surface']}; border:1px solid {c['line2']}; selection-background-color:{c['gold_soft']}; }}
QCheckBox::indicator {{ width:15px; height:15px; }}
QTableView {{ background:{c['bg']}; alternate-background-color:{c['band'][1]}; border:0; gridline-color:transparent; selection-background-color:{c['select']}; selection-color:{c['text']}; outline:0; }}
QTableView::item {{ border-bottom:1px solid {c['line']}; padding:0 6px; }}
QTableView::item:selected {{ background:{c['select']}; }}
QTreeWidget#files {{ background:{c['bg']}; border:0; selection-background-color:{c['select']}; selection-color:{c['text']}; outline:0; }}
QTreeWidget#files::item {{ border-bottom:1px solid {c['line']}; padding:3px 6px; }}
QTreeWidget#files::item:selected {{ background:{c['select']}; color:{c['text']}; }}
QHeaderView::section {{ background:{c['bg']}; color:{c['muted']}; border:0; border-bottom:1px solid {c['line']}; padding:7px 6px; font-size:10px; font-weight:700; letter-spacing:.5px; }}
QHeaderView::section:hover {{ color:{c['text']}; }}
QFrame#player {{ background:#16191f; border:0; border-top:1px solid {c['line']}; }}
QLabel#nowTitle {{ font-weight:700; font-size:14px; }}
QLabel#nowArtist, QLabel#time, QLabel#waveInfo {{ color:{c['muted']}; font-size:11px; }}
QLabel#time {{ font-family:Menlo, monospace; font-size:12px; color:{c['text']}; }}
QSlider::groove:horizontal {{ height:4px; background:#2c333c; border-radius:2px; }}
QSlider::sub-page:horizontal {{ background:{c['gold']}; border-radius:2px; }}
QSlider::handle:horizontal {{ background:{c['text']}; width:12px; height:12px; margin:-4px 0; border-radius:6px; }}
QProgressBar {{ background:#2c333c; border:0; border-radius:3px; height:6px; max-height:6px; text-align:center; }}
QProgressBar::chunk {{ background:{c['gold']}; border-radius:3px; }}
QStatusBar {{ background:{c['header']}; color:{c['muted']}; border-top:1px solid {c['line']}; }}
QStatusBar::item {{ border:0; }}
QMenu {{ background:{c['surface']}; border:1px solid {c['line2']}; padding:4px; }}
QMenu::item {{ padding:5px 22px 5px 14px; border-radius:4px; }}
QMenu::item:selected {{ background:{c['gold_soft']}; color:{c['gold']}; }}
QMenu::separator {{ height:1px; background:{c['line']}; margin:4px 6px; }}
QListWidget, QTreeWidget#checklist {{ background:{c['header']}; border:1px solid {c['line']}; border-radius:6px; }}
QFrame#sortPopup {{ background:{c['surface']}; border:1px solid {c['gold_line']}; border-radius:8px; }}
QListWidget#sortList {{ background:{c['header']}; outline:0; }}
QListWidget#sortList::item {{ padding:4px 6px; border-radius:4px; }}
QListWidget#sortList::item:selected {{ background:{c['gold_soft']}; color:{c['gold']}; }}
QLabel#sortHead {{ color:{c['gold']}; font-size:10px; font-weight:700; letter-spacing:1px; }}
QScrollBar:vertical {{ background:transparent; width:10px; margin:0; }}
QScrollBar::handle:vertical {{ background:#2f3641; border-radius:4px; min-height:30px; margin:2px; }}
QScrollBar:horizontal {{ background:transparent; height:10px; margin:0; }}
QScrollBar::handle:horizontal {{ background:#2f3641; border-radius:4px; min-width:30px; margin:2px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width:0; height:0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background:transparent; }}
QSplitter::handle {{ background:{c['line']}; }}
'''
