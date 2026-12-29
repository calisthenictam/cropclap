import math
import random

import pytest
from PySide6.QtGui import QColor, QImage, QPainter

from cropclap.marks import SHAPES, History, Mark, erased, hit, moved, paint, path_of, scaled, tidy


def draw(*marks, size=300):
    img = QImage(size, size, QImage.Format_RGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    paint(p, marks)
    p.end()
    return img


@pytest.mark.parametrize("kind", ["pen", "handwriting", "highlighter", "freeform", *SHAPES])
def test_every_tool_leaves_ink(qt, kind):
    pts = ((50, 50), (120, 90), (200, 180)) if kind in ("pen", "handwriting", "highlighter", "freeform") else ((50, 50), (200, 180))
    m = Mark(kind, pts)
    blank = draw()
    assert draw(m) != blank
    p = path_of(m).pointAtPercent(0.4)
    assert hit(m, p.x() + 3, p.y(), slack=5) and not hit(m, 290, 10, slack=5)


def test_text(qt):
    assert draw(Mark("text", ((20, 20),), text="Hällo\nWorld")) != draw()


def test_highlighter_keeps_what_is_below(qt):
    img = QImage(100, 100, QImage.Format_RGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    p.fillRect(40, 0, 20, 100, QColor("black"))
    paint(p, [Mark("highlighter", ((0, 50), (50, 50), (100, 50)), "#ffd12e", 5)])
    p.end()
    assert img.pixelColor(50, 50).lightness() < 120 < img.pixelColor(20, 50).lightness()
    assert img.pixelColor(20, 50) != QColor("white")


def test_strokes_are_not_joined(qt):
    img = draw(Mark("pen", ((20, 20), (30, 60), (20, 100))), Mark("pen", ((200, 20), (210, 60), (200, 100))))
    assert all(img.pixelColor(x, 60) == QColor("white") for x in range(45, 190))


def test_history():
    h = History()
    a, b = Mark("line", ((0, 0), (9, 9))), Mark("rect", ((0, 0), (9, 9)))
    h.push([a])
    h.push([a, b])
    h.undo()
    assert h.marks == (a,)
    h.redo()
    assert h.marks == (a, b)
    h.undo()
    h.push([b])
    h.redo()
    assert h.marks == (b,)
    for _ in range(9):
        h.undo()
    assert h.marks == ()


def test_only_what_the_hands_did_just_before_the_clap_is_dropped():
    h = History()
    a, b, c = (Mark("line", ((0, 0), (i, 9))) for i in range(3))
    h.push([a], began=10.0)
    h.push([a, b], began=12.0)
    h.push([a, b, c], began=14.8)
    h.drop_since(14.6)
    assert h.marks == (a, b)
    h.push([a, b, c])               # by mouse: always kept
    h.drop_since(0)
    assert h.marks == (a, b, c)


def test_eraser_cuts_lines_and_removes_shapes(qt):
    line = Mark("pen", tuple((x, 50) for x in range(0, 200, 10)))
    left, right = erased([line], 100, 50, 10)
    assert max(p[0] for p in left.points) < 90 and min(p[0] for p in right.points) > 110
    assert erased([Mark("rect", ((0, 0), (100, 100)))], 0, 50, 5) == ()
    assert len(erased([Mark("rect", ((0, 0), (100, 100)))], 50, 50, 5)) == 1


def test_move_and_resize(qt):
    m = moved(Mark("rect", ((10, 10), (30, 30))), 5, 5)
    assert m.points == ((15, 15), (35, 35))
    assert scaled(m, (15, 15), (35, 35), (55, 75)).points == ((15, 15), (55, 75))


def rough(points, wobble=3, steps=25):
    random.seed(4)
    out = []
    for a, b in zip(points, points[1:]):
        out += [(a[0] + (b[0] - a[0]) * i / steps + random.uniform(-wobble, wobble),
                 a[1] + (b[1] - a[1]) * i / steps + random.uniform(-wobble, wobble)) for i in range(steps)]
    return Mark("pen", tuple(out))


def oval(rx, ry):
    return [(200 + rx * math.cos(i / 6), 200 + ry * math.sin(i / 6)) for i in range(38)]


@pytest.mark.parametrize("kind, points", [
    ("circle", oval(80, 84)), ("ellipse", oval(120, 60)),
    ("rect", [(50, 50), (250, 55), (247, 180), (52, 176), (51, 52)]),
    ("triangle", [(150, 40), (250, 210), (45, 205), (149, 42)]),
    ("line", [(20, 20), (300, 90)]),
    ("arrow", [(20, 150), (260, 150), (220, 115), (258, 150), (222, 186)])])
def test_rough_shapes_become_clean(kind, points):
    steps = 2 if kind in ("circle", "ellipse") else 25
    assert tidy(rough(points, steps=steps)).kind == kind


def test_handwriting_is_left_alone():
    s = [(100 + 40 * math.sin(i / 3), 40 + i * 4) for i in range(40)]
    assert tidy(Mark("pen", tuple(s))) is None
    assert tidy(Mark("pen", ((1, 1), (2, 2)))) is None
