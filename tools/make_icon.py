"""Draw the PhoneDoctor icon with Qt and write assets/phonedoctor.ico (+ .png).

Usage: python tools/make_icon.py
The .ico holds PNG-compressed images at 16-256 px (supported since Windows Vista).
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPen

TEAL, WHITE, AMBER = "#1d5c55", "#f4f2ec", "#e0a23a"
SIZES = (16, 24, 32, 48, 64, 128, 256)
OUT = Path(__file__).resolve().parent.parent / "assets"


def draw(size: int) -> QImage:
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    s = size / 256.0
    # tile
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(TEAL))
    p.drawRoundedRect(QRectF(8 * s, 8 * s, 240 * s, 240 * s), 44 * s, 44 * s)
    # phone outline
    pen = QPen(QColor(WHITE), max(1.5, 14 * s))
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(78 * s, 40 * s, 100 * s, 176 * s), 18 * s, 18 * s)
    if size >= 32:
        p.setPen(QPen(QColor(WHITE), max(1.0, 8 * s)))
        p.drawLine(QPointF(116 * s, 62 * s), QPointF(140 * s, 62 * s))
    # pulse line across the phone
    path = QPainterPath(QPointF(40 * s, 132 * s))
    for x, y in ((96, 132), (112, 100), (130, 164), (146, 116), (158, 132), (216, 132)):
        path.lineTo(QPointF(x * s, y * s))
    pulse = QPen(QColor(AMBER), max(1.5, 13 * s))
    pulse.setCapStyle(Qt.RoundCap)
    pulse.setJoinStyle(Qt.RoundJoin)
    p.setPen(pulse)
    p.drawPath(path)
    p.end()
    return img


def png_bytes(img: QImage) -> bytes:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


def write_ico(path: Path, images: list[QImage]) -> None:
    pngs = [png_bytes(i) for i in images]
    header = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries, data = b"", b""
    for img, png in zip(images, pngs):
        w = img.width()
        entries += struct.pack("<BBBBHHII", 0 if w >= 256 else w, 0 if w >= 256 else w, 0, 0, 1, 32,
                               len(png), offset + len(data))
        data += png
    path.write_bytes(header + entries + data)


def main() -> int:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])  # noqa: F841
    OUT.mkdir(exist_ok=True)
    images = [draw(n) for n in SIZES]
    write_ico(OUT / "phonedoctor.ico", images)
    images[-1].save(str(OUT / "phonedoctor.png"))
    print(f"wrote {OUT / 'phonedoctor.ico'} and phonedoctor.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
