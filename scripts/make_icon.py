"""Draws the app icon: crop corners around a clap. Only needed when the icon should change."""
import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QBuffer, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPen


def draw(n):
    img = QImage(n, n, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(n / 64, n / 64)
    g = QLinearGradient(0, 0, 64, 64)
    g.setColorAt(0, QColor("#2dd4bf"))
    g.setColorAt(1, QColor("#0e7490"))
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    p.drawRoundedRect(QRectF(2, 2, 60, 60), 15, 15)
    p.setPen(QPen(QColor("white"), 5.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPolyline([QPointF(15, 29), QPointF(15, 15), QPointF(29, 15)])
    p.drawPolyline([QPointF(49, 35), QPointF(49, 49), QPointF(35, 49)])
    p.setPen(QPen(QColor("white"), 4, Qt.SolidLine, Qt.RoundCap))
    p.drawPoint(QPointF(32, 32))
    for a, b, c, d in ((39, 25, 44, 20), (25, 39, 20, 44)):
        p.drawLine(QPointF(a, b), QPointF(c, d))
    p.end()
    return img


app = QGuiApplication(sys.argv)
pictures = []
for n in (16, 24, 32, 48, 64, 128, 256):
    buf = QBuffer()
    buf.open(QBuffer.WriteOnly)
    draw(n).save(buf, "PNG")
    pictures.append((n, bytes(buf.data())))
head, at = struct.pack("<3H", 0, 1, len(pictures)), 6 + 16 * len(pictures)
for n, data in pictures:
    head += struct.pack("<4B2H2I", n % 256, n % 256, 0, 0, 1, 32, len(data), at)
    at += len(data)
target = Path(__file__).resolve().parent.parent / "assets"
(target / "cropclap.ico").write_bytes(head + b"".join(d for _, d in pictures))
draw(256).save(str(target / "cropclap.png"))
for name, color, points in (("down", "#8a96a3", [(5, 9), (12, 16), (19, 9)]), ("tick", "#06201d", [(5, 12.5), (10, 17.5), (19, 7)])):
    img = QImage(36, 36, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(1.5, 1.5)
    p.setPen(QPen(QColor(color), 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPolyline([QPointF(*q) for q in points])
    p.end()
    img.save(str(target / f"{name}.png"))
