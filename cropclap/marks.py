"""Everything drawn on a screenshot: the marks, how they look, undo, erasing and tidy shapes.

Marks stay editable objects in picture pixels until the file is saved. The same paint() is used on the
screen and for the file, so what you see is what is saved.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPainterPathStroker, QPen, QPolygonF

FREEHAND = {"pen", "handwriting", "highlighter"}
SHAPES = {"line", "arrow", "rect", "circle", "ellipse", "triangle"}
TOOLS = ["select", "pen", "handwriting", "highlighter", "line", "arrow", "rect", "circle", "ellipse", "triangle",
         "freeform", "text", "eraser"]


@dataclass(frozen=True)
class Mark:
    kind: str
    points: tuple           # ((x, y), ...) in picture pixels. Shapes have two: start and end
    color: str = "#ff3b48"
    width: float = 5
    opacity: float = 1.0
    text: str = ""


def _rect(m):
    (x, y), (u, v) = m.points[0], m.points[-1]
    if m.kind == "circle":
        side = max(abs(u - x), abs(v - y))
        u, v = x + math.copysign(side, u - x), y + math.copysign(side, v - y)
    return QRectF(QPointF(x, y), QPointF(u, v)).normalized()


def _font(m):
    f = QFont("Segoe UI")
    f.setPixelSize(max(int(m.width * 5), 8))
    f.setWeight(QFont.DemiBold)
    return f


def _smooth_path(points):
    """A soft curve through the middle of each pair of points. It keeps small letters readable."""
    path = QPainterPath(QPointF(*points[0]))
    for (ax, ay), (bx, by) in zip(points[1:], points[2:]):
        path.quadTo(QPointF(ax, ay), QPointF((ax + bx) / 2, (ay + by) / 2))
    path.lineTo(QPointF(*points[-1]))
    return path


def path_of(m: Mark) -> QPainterPath:
    if m.kind in FREEHAND:
        return _smooth_path(m.points)
    path = QPainterPath()
    if m.kind == "freeform":
        path = _smooth_path(m.points)
        path.closeSubpath()
    elif m.kind in ("line", "arrow"):
        a, b = QPointF(*m.points[0]), QPointF(*m.points[-1])
        path.moveTo(a)
        path.lineTo(b)
        length = math.hypot(b.x() - a.x(), b.y() - a.y())
        if m.kind == "arrow" and length > 1:
            angle, head = math.atan2(b.y() - a.y(), b.x() - a.x()), min(m.width * 3 + 10, length * 0.5)
            for side in (-0.5, 0.5):
                path.moveTo(b)
                path.lineTo(b - QPointF(math.cos(angle + side), math.sin(angle + side)) * head)
    elif m.kind == "rect":
        path.addRect(_rect(m))
    elif m.kind in ("circle", "ellipse"):
        path.addEllipse(_rect(m))
    elif m.kind == "triangle":
        if len(m.points) == 3:
            path.addPolygon(QPolygonF([QPointF(*p) for p in m.points]))
        else:
            r = _rect(m)
            path.addPolygon(QPolygonF([QPointF(r.center().x(), r.top()), r.bottomRight(), r.bottomLeft()]))
        path.closeSubpath()
    elif m.kind == "text":
        metrics = QFontMetricsF(_font(m))
        for i, line in enumerate(m.text.split("\n")):
            path.addText(QPointF(m.points[0][0], m.points[0][1] + metrics.ascent() + i * metrics.lineSpacing()), _font(m), line)
    return path


def paint(p: QPainter, marks):
    p.setRenderHint(QPainter.Antialiasing)
    for m in marks:
        color = QColor(m.color)
        color.setAlphaF(m.opacity * (0.38 if m.kind == "highlighter" else 1))
        width = m.width * 4 if m.kind == "highlighter" else m.width * 0.65 if m.kind == "handwriting" else m.width
        path = path_of(m)
        if m.kind == "text":
            p.fillPath(path, color)
        elif len(set(m.points)) == 1:
            if m.kind in FREEHAND:                      # a dot, for example on an i
                p.setPen(Qt.NoPen)
                p.setBrush(color)
                p.drawEllipse(QPointF(*m.points[0]), width / 2, width / 2)
        else:
            p.setBrush(Qt.NoBrush)
            flat = m.kind == "highlighter"
            p.setPen(QPen(color, width, Qt.SolidLine, Qt.FlatCap if flat else Qt.RoundCap,
                          Qt.MiterJoin if m.kind == "rect" else Qt.RoundJoin))
            p.drawPath(path)


def bounds(m: Mark) -> QRectF:
    return path_of(m).boundingRect()


def hit(m: Mark, x, y, slack) -> bool:
    if m.kind == "text":
        return bounds(m).adjusted(-slack, -slack, slack, slack).contains(QPointF(x, y))
    if len(set(m.points)) == 1:
        return math.hypot(x - m.points[0][0], y - m.points[0][1]) <= slack + m.width
    outline = QPainterPathStroker()
    outline.setWidth(m.width * (4 if m.kind == "highlighter" else 1) + 2 * slack)
    return outline.createStroke(path_of(m)).contains(QPointF(x, y))


def moved(m: Mark, dx, dy) -> Mark:
    return replace(m, points=tuple((x + dx, y + dy) for x, y in m.points))


def scaled(m: Mark, fixed, start, now) -> Mark:
    """Stretches the mark so that the corner at start moves to now while fixed stays."""
    def factor(i):
        old = start[i] - fixed[i]
        value = (now[i] - fixed[i]) / old if abs(old) > 1 else 1
        return max(value, 0.05)
    fx, fy = factor(0), factor(1)
    if m.kind in ("text", "circle"):
        fx = fy = max(fx, fy)
    points = tuple((fixed[0] + (x - fixed[0]) * fx, fixed[1] + (y - fixed[1]) * fy) for x, y in m.points)
    return replace(m, points=points, width=m.width * fx if m.kind == "text" else m.width)


def erased(marks, x, y, radius):
    """Rubs out the touched part of freehand lines. Shapes and text go as a whole."""
    result = []
    for m in marks:
        if m.kind not in FREEHAND:
            if not hit(m, x, y, radius):
                result.append(m)
            continue
        reach = radius + m.width * (2 if m.kind == "highlighter" else 0.5)
        dense = _densify(m.points, max(radius / 2, 2))
        keep = [math.hypot(a - x, b - y) > reach for a, b in dense]
        if all(keep):
            result.append(m)
            continue
        piece = []
        for point, ok in [*zip(dense, keep), (None, False)]:
            if ok:
                piece.append(point)
            elif piece:
                if len(piece) > 1:
                    result.append(replace(m, points=tuple(piece)))
                piece = []
    return tuple(result)


def _densify(points, step):
    out = [points[0]]
    for a, b in zip(points, points[1:]):
        n = max(math.ceil(math.dist(a, b) / step), 1)
        out += [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(1, n + 1)]
    return out


class History:
    """Undo and redo as a list of complete, unchangeable states."""

    def __init__(self):
        self.states, self.at = [((), 0.0)], 0

    @property
    def marks(self):
        return self.states[self.at][0]

    def push(self, marks, began=None):
        """began: when the hand started this change, or None for the mouse."""
        marks = tuple(marks)
        if marks != self.marks:
            del self.states[self.at + 1:]
            self.states.append((marks, 0.0 if began is None else began))
            self.at += 1

    def undo(self):
        self.at = max(self.at - 1, 0)

    def redo(self):
        self.at = min(self.at + 1, len(self.states) - 1)

    def drop_since(self, t):
        """Forgets what the hands did after t. Used for the last moment before a clap."""
        while self.at and self.states[self.at][1] > t:
            self.at -= 1


# ---- tidy shapes: a rough circle, box, triangle, line or arrow becomes a clean one

def tidy(m: Mark) -> Mark | None:
    pts = _resample(m.points, 64)
    if not pts:
        return None
    length = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    left, top, right, bottom = min(xs), min(ys), max(xs), max(ys)
    size = math.hypot(right - left, bottom - top)
    if size < 25:
        return None
    if math.dist(pts[0], pts[-1]) < 0.22 * length and min(right - left, bottom - top) > 0.12 * size:
        return _closed(m, pts, (left, top, right, bottom), size)
    return _open(m, pts, length)


def _resample(points, n):
    total = sum(math.dist(a, b) for a, b in zip(points, points[1:]))
    if len(points) < 5 or total < 1:
        return None
    out, walked, target = [points[0]], 0.0, total / (n - 1)
    for a, b in zip(points, points[1:]):
        step = math.dist(a, b)
        while step and walked + step >= target * len(out) and len(out) < n:
            k = (target * len(out) - walked) / step
            out.append((a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k))
        walked += step
    return out


def _to_segment(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    k = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / max(dx * dx + dy * dy, 1e-9)
    k = min(max(k, 0), 1)
    return math.dist(p, (a[0] + k * dx, a[1] + k * dy))


def _to_polygon(pts, corners):
    edges = list(zip(corners, corners[1:] + corners[:1]))
    return sum(min(_to_segment(p, a, b) for a, b in edges) for p in pts) / len(pts)


def _closed(m, pts, box, size):
    left, top, right, bottom = box
    cx, cy, rx, ry = (left + right) / 2, (top + bottom) / 2, (right - left) / 2, (bottom - top) / 2
    oval = [(cx + rx * math.cos(i * math.pi / 24), cy + ry * math.sin(i * math.pi / 24)) for i in range(48)]
    corners = [(left, top), (right, top), (right, bottom), (left, bottom)]
    # The largest triangle inside the drawing.
    some = pts[::3]
    triangle = max(([a, b, c] for i, a in enumerate(some) for j, b in enumerate(some[i + 1:], i + 1) for c in some[j + 1:]),
                   key=lambda t: abs((t[1][0] - t[0][0]) * (t[2][1] - t[0][1]) - (t[2][0] - t[0][0]) * (t[1][1] - t[0][1])))
    options = {"ellipse": _to_polygon(pts, oval), "rect": _to_polygon(pts, corners), "triangle": _to_polygon(pts, triangle)}
    kind = min(options, key=options.get)
    if options[kind] > 0.05 * size:
        return None
    if kind == "triangle":
        return replace(m, kind=kind, points=tuple(triangle))
    if kind == "ellipse" and 0.8 < rx / ry < 1.25:
        r = (rx + ry) / 2
        return replace(m, kind="circle", points=((cx - r, cy - r), (cx + r, cy + r)))
    return replace(m, kind=kind, points=((left, top), (right, bottom)))


def _open(m, pts, length):
    start = pts[0]
    farthest = max(math.dist(start, p) for p in pts)
    tip = next(i for i, p in enumerate(pts) if math.dist(start, p) > 0.97 * farthest)     # the first time there
    far = math.dist(start, pts[tip])
    shaft = sum(math.dist(a, b) for a, b in zip(pts[:tip + 1], pts[1:tip + 1]))
    if far < 0.8 * shaft or max(_to_segment(p, start, pts[tip]) for p in pts[:tip + 1]) > 0.08 * far:
        return None
    head = length - shaft
    if head < 0.12 * far:
        return replace(m, kind="line", points=(start, pts[tip]))
    if head < 1.6 * far:
        return replace(m, kind="arrow", points=(start, pts[tip]))
    return None


