"""The toolbar icons, drawn with a few lines each, so there are no picture files to lose."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainterPath, QPen, QPolygonF

LINES = {       # on a 24 x 24 grid; each list is one line
    "pen": [[(4, 20), (5, 15), (16, 4), (20, 8), (9, 19), (4, 20)], [(13.5, 6.5), (17.5, 10.5)]],
    "line": [[(5, 19), (19, 5)]],
    "arrow": [[(5, 19), (19, 5)], [(10, 5), (19, 5), (19, 14)]],
    "rect": [[(4, 6), (20, 6), (20, 18), (4, 18), (4, 6)]],
    "triangle": [[(12, 4), (21, 19), (3, 19), (12, 4)]],
    "text": [[(5, 8), (5, 5), (19, 5), (19, 8)], [(12, 5), (12, 19)], [(9, 19), (15, 19)]],
    "eraser": [[(3, 14), (13, 4), (20, 11), (11, 20), (8, 20), (3, 14)], [(8, 9), (15, 16)], [(11, 20), (20, 20)]],
    "clear": [[(4, 7), (20, 7)], [(9, 7), (9, 4), (15, 4), (15, 7)], [(6, 7), (7, 20), (17, 20), (18, 7)], [(10, 11), (10, 16)], [(14, 11), (14, 16)]],
    "recrop": [[(7, 2), (7, 17), (22, 17)], [(2, 7), (17, 7), (17, 22)]],
    "cancel": [[(6, 6), (18, 18)], [(18, 6), (6, 18)]],
    "save": [[(4, 12.5), (10, 18.5), (20, 6.5)]],
    "plus": [[(12, 5), (12, 19)], [(5, 12), (19, 12)]],
    "minus": [[(5, 12), (19, 12)]],
    "select": [[(6, 3), (6, 19), (10.5, 15), (13.5, 21), (16, 19.8), (13, 14), (19, 13.5), (6, 3)]],
}


def draw_icon(p, name, r: QRectF, color):
    p.save()
    side = min(r.width(), r.height()) * 0.52
    p.translate(r.center() - QPointF(side / 2, side / 2))
    p.scale(side / 24, side / 24)
    color = QColor(color)
    p.setPen(QPen(color, 2.1, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    if name in LINES:
        for line in LINES[name]:
            p.drawPolyline(QPolygonF([QPointF(*q) for q in line]))
    elif name == "circle":
        p.drawEllipse(QRectF(4, 4, 16, 16))
    elif name == "ellipse":
        p.drawEllipse(QRectF(2, 6.5, 20, 11))
    elif name == "highlighter":
        color.setAlphaF(0.75)
        p.setPen(QPen(color, 8, Qt.SolidLine, Qt.FlatCap))
        p.drawLine(QPointF(3, 12), QPointF(21, 12))
    else:
        path = QPainterPath()
        if name == "handwriting":
            path.moveTo(2, 15)
            path.cubicTo(6, 1, 11, 5, 7, 15)
            path.cubicTo(5, 21, 13, 13, 14, 10)
            path.cubicTo(12, 18, 16, 18, 22, 11)
        elif name == "freeform":
            path.moveTo(5, 9)
            path.cubicTo(8, 0, 16, 7, 19, 6)
            path.cubicTo(25, 11, 17, 14, 19, 18)
            path.cubicTo(13, 25, 1, 19, 5, 9)
        elif name in ("undo", "redo"):
            if name == "redo":
                p.translate(24, 0)
                p.scale(-1, 1)
            path.moveTo(4, 9)
            path.lineTo(14, 9)
            path.cubicTo(22, 9, 22, 20, 14, 20)
            path.lineTo(9, 20)
            path.moveTo(8.5, 4)
            path.lineTo(4, 9)
            path.lineTo(8.5, 14)
        p.drawPath(path)
    p.restore()
