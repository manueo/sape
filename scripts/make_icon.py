#!/usr/bin/env python3
"""Draw the SAPE app icon: packaging/SAPE.png (1024 px) and packaging/SAPE.icns.

Same family as the TAKT icon: dark rounded square, subtle border, flat line icon
in the accent colour. Motif: jog wheel with position marker around a waveform.
Usage: .venv/bin/python scripts/make_icon.py [--preview out.png]
"""
import argparse, math, shutil, subprocess, sys, tempfile
from pathlib import Path
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPen

ROOT = Path(__file__).resolve().parents[1]
BG, BORDER, GOLD = QColor('#191c23'), QColor('#3a3f4b'), QColor('#e1b064')
STROKE = 34


def draw(size=1024):
    img = QImage(size, size, QImage.Format.Format_ARGB32); img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img); p.setRenderHint(QPainter.RenderHint.Antialiasing); p.scale(size / 1024, size / 1024)
    # base: macOS-style rounded square with a thin border
    tile = QPainterPath(); tile.addRoundedRect(QRectF(68, 68, 888, 888), 196, 196)
    p.fillPath(tile, BG); p.setPen(QPen(BORDER, 10)); p.drawPath(tile)
    cx, cy, r = 512, 512, 262
    pen = QPen(GOLD, STROKE, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    # jog wheel: ring open at the marker, like the platter's position indicator
    p.setPen(pen); p.setBrush(Qt.BrushStyle.NoBrush)
    marker = 58                      # degrees, measured counter-clockwise from 3 o'clock (Qt convention)
    gap = 19
    p.drawArc(QRectF(cx - r, cy - r, 2 * r, 2 * r), int((marker + gap) * 16), int((360 - 2 * gap) * 16))
    a = math.radians(marker)
    p.setPen(Qt.PenStyle.NoPen); p.setBrush(GOLD)
    p.drawEllipse(QPointF(cx + r * math.cos(a), cy - r * math.sin(a)), 40, 40)
    # waveform inside the platter, centred on the axis like a deck's overview
    p.setPen(pen)
    for dx, half in ((-150, 52), (-75, 118), (0, 168), (75, 96), (150, 60)):
        p.drawLine(QPointF(cx + dx, cy - half), QPointF(cx + dx, cy + half))
    p.end()
    return img


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--preview', type=Path)
    a = ap.parse_args()
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    if a.preview: draw().save(str(a.preview)); return
    out = ROOT / 'packaging'; out.mkdir(exist_ok=True)
    draw().save(str(out / 'SAPE.png'))
    if not shutil.which('iconutil'): print('iconutil fehlt (nur macOS) – nur PNG erzeugt.'); return
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / 'SAPE.iconset'; iconset.mkdir()
        for s in (16, 32, 128, 256, 512):
            draw(s).save(str(iconset / f'icon_{s}x{s}.png'))
            draw(2 * s).save(str(iconset / f'icon_{s}x{s}@2x.png'))
        subprocess.run(['iconutil', '-c', 'icns', str(iconset), '-o', str(out / 'SAPE.icns')], check=True)
    print('Icon geschrieben:', out / 'SAPE.png', out / 'SAPE.icns')


if __name__ == '__main__': main()
