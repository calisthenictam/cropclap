"""The full-screen layer: first the area is chosen on it, then the lifted picture is marked."""
from __future__ import annotations

import time
from dataclasses import replace

import cv2
import numpy as np
from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QColorDialog, QWidget

from . import marks as M
from .config import COLORS
from .icons import draw_icon

NAMES = {"select": "Select and move (V)", "pen": "Pen (P)", "handwriting": "Handwriting (W)", "highlighter": "Highlighter (H)",
         "line": "Line (L)", "arrow": "Arrow (A)", "rect": "Rectangle (R)", "circle": "Circle (C)", "ellipse": "Ellipse (O)",
         "triangle": "Triangle (G)", "freeform": "Free shape (F)", "text": "Text (T)", "eraser": "Eraser (E)", "undo": "Undo",
         "redo": "Redo", "clear": "Clear all", "recrop": "Choose again", "cancel": "Cancel", "save": "Save",
         "thinner": "Thinner", "thicker": "Thicker", "fainter": "More see-through", "stronger": "Less see-through",
         "hue": "Any colour", "more": "Colour window"}
KEYS = {Qt.Key_V: "select", Qt.Key_P: "pen", Qt.Key_W: "handwriting", Qt.Key_H: "highlighter", Qt.Key_L: "line",
        Qt.Key_A: "arrow", Qt.Key_R: "rect", Qt.Key_C: "circle", Qt.Key_O: "ellipse", Qt.Key_G: "triangle",
        Qt.Key_F: "freeform", Qt.Key_T: "text", Qt.Key_E: "eraser"}
CAREFUL = {"clear", "recrop", "cancel"}     # by hand these take longer, so a clap cannot press them
HOLD, TIDY_AFTER, BEFORE_CLAP = 0.6, 0.6, 0.4
CHOOSE, CHOOSE_CAREFUL = 0.4, 1.0        # seconds index and middle finger rest on a button before it is pressed
REPEATING = {"thinner", "thicker", "fainter", "stronger"}
AIR_KEYS = ["1234567890", "qwertzuiop", "asdfghjklß", "yxcvbnmäöü", ".,?!-:@/()"]
LIFT = 1.04
TEXT_COLOR = "#101216"                     # typed text starts black, whatever colour the pen has
PINCH_TOOLS = M.SHAPES | {"select"}         # pulled open with a pinch, like the first frame


def pixel_rect(box, width, height):
    l, t, r, b = (round(v * n) for v, n in zip(box, (width, height, width, height)))
    l, t = min(max(l, 0), width - 1), min(max(t, 0), height - 1)
    return l, t, max(min(r, width) - l, 1), max(min(b, height) - t, 1)


def blurred(image: QImage, scale) -> QImage:
    """About 20 screen pixels of blur, made on a quarter-size copy because that is much faster."""
    small = image.scaled(max(image.width() // 4, 1), max(image.height() // 4, 1), Qt.IgnoreAspectRatio,
                         Qt.SmoothTransformation).convertToFormat(QImage.Format_RGB32)
    w, h = small.width(), small.height()
    data = np.frombuffer(small.constBits(), np.uint8).reshape(h, small.bytesPerLine() // 4, 4)[:, :w]
    soft = np.ascontiguousarray(cv2.GaussianBlur(data, (0, 0), 20 * scale / 4 / 2))
    return QImage(soft.data, w, h, 4 * w, QImage.Format_RGB32).copy()


class Overlay(QWidget):
    lock_wanted = Signal()          # the area is chosen
    save_wanted = Signal()
    cancel_wanted = Signal()
    recrop_wanted = Signal()
    copy_wanted = Signal()
    marked = Signal()               # the first mark was made
    adjusting = Signal(bool)        # the confirmation countdown started or stopped

    def __init__(self, settings, screen):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.s = settings
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.camera, self.camera_box = None, QRectF(16, 16, 288, 162)      # you, and where
        self.capital = False            # the next key of the air keyboard is a capital letter
        self.setMouseTracking(True)
        self.setGeometry(screen.geometry())
        self.accent = QColor(settings["accent"])
        self.tool, self.color = "pen", settings["color"]
        self.anim = QVariantAnimation(self, duration=260, startValue=0.0, endValue=1.0, easingCurve=QEasingCurve.OutCubic)
        self.anim.valueChanged.connect(lambda _: self.update())
        self.timer = QTimer(self, interval=16, timerType=Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.choose()

    # ---- choosing the area
    def choose(self):
        self.editing = False
        self.box = self.shown = None        # chosen area and the one on screen, which glides after it
        self.corners, self.progress = (), 0.0
        self.mouse_from = None
        self.base = self.back = self.soft = self.scene = None
        self._reset_editor()
        self.setCursor(Qt.CrossCursor)
        self.update()

    def show_camera(self, image):
        self.camera = image
        self.update(self.camera_box.toAlignedRect().adjusted(-3, -3, 3, 3))

    def _reset_editor(self):
        self.history, self.now, self.began, self.source = M.History(), None, None, None
        self.times, self.still = [], None
        self.erasing = self.drag = self.selected = None
        self.typing, self.air, self.placing = None, False, False
        self.on_text, self.grip = None, (0.0, 0.0)      # the text under the cursor: its number, or -1 for the open one
        self.cursor = self.cursor_to = None
        self.action, self.undoing = None, 0.0
        self.hover, self.hover_since, self.holding = None, 0.0, None
        self.layer = None
        self.message, self.message_until = "", 0.0

    # ---- marking it
    def edit(self, shot: QImage, box):
        """shot is the whole screen in real pixels. The chosen part is frozen from here on."""
        self.choose()
        self.base = shot.copy(*pixel_rect(box, shot.width(), shot.height()))
        self.base.setDevicePixelRatio(1)
        self.back = QPixmap.fromImage(shot)
        self.soft = QPixmap.fromImage(blurred(shot, shot.width() / max(self.width(), 1)))
        l, t, w, h = pixel_rect(box, shot.width(), shot.height())
        k = self.width() / shot.width()
        self.origin = QRectF(l * k, t * k, w * k, h * k)
        self.editing, self.box = True, box
        self.unsetCursor()
        self.anim.start()

    def card(self) -> QRectF:
        """Where the lifted picture is: a little bigger than the area, moved only if it would not fit."""
        room = QRectF(self.rect()).adjusted(24, 58, -24, -150)
        w, h = self.origin.width(), self.origin.height()
        scale = min(LIFT, room.width() / w, room.height() / h)
        if self.s["enlarge_small"]:
            scale = min(max(scale, 560 / max(w, h)), room.width() / w, room.height() / h)
        r = QRectF(0, 0, w * scale, h * scale)
        r.moveCenter(self.origin.center())
        r.moveLeft(min(max(r.left(), room.left()), room.right() - r.width()))
        r.moveTop(min(max(r.top(), room.top()), room.bottom() - r.height()))
        return r

    def to_picture(self, q: QPointF):
        r = self.card()
        return (min(max((q.x() - r.x()) / r.width(), 0), 1) * self.base.width(),
                min(max((q.y() - r.y()) / r.height(), 0), 1) * self.base.height())

    @property
    def unit(self):
        """Picture pixels for one screen point, so a line looks equally thick on every picture."""
        return self.base.width() / self.card().width()

    def result(self) -> QImage:
        """Only the frozen pixels and the marks, in the original size."""
        image = self.base.convertToFormat(QImage.Format_RGB32)
        p = QPainter(image)
        M.paint(p, self.history.marks)
        p.end()
        return image

    def finish(self, clap_time=None):
        """Settles open work before saving. What the hands started just before a clap is forgotten."""
        limit = clap_time - BEFORE_CLAP if clap_time is not None else None
        if self.now or self.erasing or self.drag:
            if limit is not None and self.source == "hand" and self.began > limit:
                self.now = self.erasing = self.drag = None
            else:
                self.release()
        self._end_typing()
        if limit is not None:
            self.history.drop_since(limit)
        self.layer = None

    def say(self, text):
        self.message, self.message_until = text, time.monotonic() + 3
        self.update()

    # ---- toolbar
    def buttons(self):
        """name -> place. The first row has the tools, the second the colours and sizes."""
        first = [*M.TOOLS, None, "undo", "redo", "clear", "recrop", "cancel", "save"]
        second = [*COLORS, "hue", "more", None, "thinner", "width", "thicker", None, "fainter", "opacity", "stronger"]
        size = min(44.0, (self.width() - 60) / 20.5)
        wide = {None: 0.35, "hue": 3.0, "width": 1.1, "opacity": 1.3}
        places = {}
        for row, names in enumerate((first, second)):
            total = sum(wide.get(n, 1) for n in names) * size
            x, y = (self.width() - total) / 2, self.height() - 118 + row * (size + 4)
            for n in names:
                w = wide.get(n, 1) * size
                if n:
                    places[n] = QRectF(x + 2, y + 2, w - 4, size - 4)
                x += w
        return places

    def press_button(self, name, q=None, by_hand=False):
        if by_hand and name in CAREFUL:
            self.holding = name, time.monotonic()
            return
        if self.typing and name in (*COLORS, "hue"):       # the colour is meant for the open text
            if name == "hue":
                r = self.buttons()["hue"]
                name = QColor.fromHsvF(min(max((q.x() - r.x()) / r.width(), 0), 0.999), 0.85, 0.98).name()
            self.typing = replace(self.typing, color=name)
            self.update()
            return
        self._end_typing()
        if name in M.TOOLS:
            self.tool, self.selected = name, None
        elif name in COLORS:
            self._set_color(name)
        elif name == "hue" and q is not None:
            r = self.buttons()["hue"]
            self._set_color(QColor.fromHsvF(min(max((q.x() - r.x()) / r.width(), 0), 0.999), 0.85, 0.98).name())
        elif name == "more":
            c = QColorDialog.getColor(QColor(self.color), self, "Colour")
            if c.isValid():
                self._set_color(c.name())
        elif name in ("thinner", "thicker"):
            self.s["width"] = min(max(self.s["width"] + (1 if name == "thicker" else -1), 1), 30)
            self._restyle(width=self.s["width"] * self.unit)
        elif name in ("fainter", "stronger"):
            self.s["opacity"] = min(max(self.s["opacity"] + (10 if name == "stronger" else -10), 10), 100)
            self._restyle(opacity=self.s["opacity"] / 100)
        elif name == "undo":
            self.history.undo()
        elif name == "redo":
            self.history.redo()
        elif name == "clear":
            self.history.push(())
        elif name in ("recrop", "cancel", "save"):
            {"recrop": self.recrop_wanted, "cancel": self.cancel_wanted, "save": self.save_wanted}[name].emit()
            return
        if name in ("undo", "redo", "clear"):
            self.selected = None
        self.layer = None
        self.update()

    def _set_color(self, color):
        self.color = color
        self.s["color"] = color
        self._restyle(color=color)

    def _restyle(self, **change):
        """With a mark selected, colour and size change that mark."""
        if self.selected is not None:
            marks = list(self.history.marks)
            marks[self.selected] = replace(marks[self.selected], **change)
            self.history.push(marks)

    # ---- one pointer for the mouse and the hand
    def press(self, q: QPointF, source="mouse"):
        self.source, self.began = source, time.monotonic()
        if self.typing and self.air:
            key = next((k for k, r in self.air_keys().items() if r.contains(q)), None)
            if key:
                self._type(key)
                return
        name = next((n for n, r in self.buttons().items() if r.contains(q)), None)
        if name:
            self.press_button(name, q, by_hand=source == "hand")
            return
        if self.typing:
            self._end_typing()
        if not self.card().contains(q):
            return
        x, y = self.to_picture(q)
        style = dict(color=self.color, width=self.s["width"] * self.unit, opacity=self.s["opacity"] / 100)
        if self.tool == "select":
            self._grab(x, y)
        elif self.tool == "eraser":
            self.erasing = self.history.marks
            self._erase(x, y)
        elif self.tool == "text":
            self.typing, self.air = M.Mark("text", ((x, y),), **{**style, "color": TEXT_COLOR}), source == "hand"
        else:
            self.now = M.Mark(self.tool, ((x, y),), **style)
            self.times, self.still = [self.began], (q, self.began)
        self.update()

    def move(self, q: QPointF):
        if not (self.now or self.drag or self.erasing is not None):
            return
        x, y = self.to_picture(q)
        t = time.monotonic()
        if self.erasing is not None:
            self._erase(x, y)
        elif self.drag:
            self._drag(x, y)
        elif self.still is None:
            pass                                    # already tidied: wait for the release
        elif self.now.kind in M.FREEHAND or self.now.kind == "freeform":
            last = self.now.points[-1]
            if abs(x - last[0]) + abs(y - last[1]) >= self.unit:
                self.now = replace(self.now, points=self.now.points + ((x, y),))
                self.times.append(t)
        else:
            self.now = replace(self.now, points=(self.now.points[0], (x, y)))
        if self.still and (q - self.still[0]).manhattanLength() > 10:
            self.still = q, t
        self.update()

    def release(self):
        began = self.began if self.source == "hand" else None
        self.holding = None
        if self.erasing is not None:
            marks, self.erasing = self.erasing, None
            self.history.push(marks, began)
        elif self.drag:
            self.drag = None
            self.history.push(self.moving, began)
            if self.tool != "select":
                self.selected = None
        elif self.now:
            m, self.now = self.now, None
            if self.source == "hand" and m.kind in M.FREEHAND and self.still:
                # Opening the fingers pulls the last bit of the line away: leave it out.
                limit = time.monotonic() - 0.08
                keep = max(sum(w <= limit for w in self.times), 1)
                m = replace(m, points=m.points[:keep])
            small = m.kind in M.SHAPES and max(abs(a - b) for a, b in zip(m.points[0], m.points[-1])) < 8 * self.unit
            if m.kind in M.FREEHAND or len(m.points) > 1 and not small:
                self.history.push([*self.history.marks, m], began)
                self.marked.emit()
        self.layer = None
        self.update()

    def _erase(self, x, y):
        self.erasing = M.erased(self.erasing, x, y, 16 * self.unit)
        self.layer = None

    def _grab(self, x, y):
        marks, slack = self.history.marks, 10 * self.unit
        if self.selected is not None:
            r = M.bounds(marks[self.selected])
            corners = [r.topLeft(), r.topRight(), r.bottomRight(), r.bottomLeft()]
            for i, c in enumerate(corners):
                if abs(c.x() - x) < 1.6 * slack and abs(c.y() - y) < 1.6 * slack:
                    o = corners[(i + 2) % 4]
                    self.drag, self.moving = ("size", (o.x(), o.y()), (c.x(), c.y())), marks
                    return
        self.selected = next((i for i in reversed(range(len(marks))) if M.hit(marks[i], x, y, slack)), None)
        if self.selected is not None:
            self.drag, self.moving = ("move", (x, y), None), marks

    def _drag(self, x, y):
        kind, a, b = self.drag
        m = self.history.marks[self.selected]
        m = M.moved(m, x - a[0], y - a[1]) if kind == "move" else M.scaled(m, a, b, (x, y))
        self.moving = tuple(m if i == self.selected else old for i, old in enumerate(self.history.marks))
        self.layer = None

    # ---- text
    def air_keys(self):
        """Keys to pinch, for typing without a keyboard. They stay clear of the text itself."""
        size = min(68.0, self.width() / 14, (self.height() - 260) / 7)
        rows = [*AIR_KEYS, None]
        x0 = (self.width() - 10 * size) / 2
        r = self.card()
        text_y = r.y() + self.typing.points[0][1] / self.base.height() * r.height()
        y0 = 60 if text_y > self.height() * 0.45 else self.height() - 140 - len(rows) * size
        keys = {c: QRectF(x0 + i * size + 2, y0 + j * size + 2, size - 4, size - 4)
                for j, row in enumerate(rows) if row for i, c in enumerate(row)}
        y = y0 + len(AIR_KEYS) * size + 2
        for name, start, wide in (("ABC", 0, 1.5), ("space", 1.5, 4.5), ("delete", 6, 2), ("done", 8, 2)):
            keys[name] = QRectF(x0 + start * size + 2, y, wide * size - 4, size - 4)
        return keys

    def _start_air_text(self):
        """Text was chosen by hand: open the keyboard at once. The index finger moves the text later."""
        spot = self.base.width() * 0.08, self.base.height() * 0.15
        self.typing = M.Mark("text", (spot,), TEXT_COLOR, self.s["width"] * self.unit, self.s["opacity"] / 100)
        self.air = True
        self.say("Index + middle presses a key.   Pinch on the text to move it")

    def _type(self, key):
        text = self.typing.text
        if key == "done":
            self._end_typing()
        elif key == "ABC":
            self.capital = not self.capital
        else:
            if key == "delete":
                text = text[:-1]
            else:
                text += " " if key == "space" else key.upper() if self.capital else key
                self.capital = False
            self.typing = replace(self.typing, text=text)
        self.update()

    def _end_typing(self):
        if self.typing:
            m, self.typing, self.air = self.typing, None, False
            if m.text.strip():
                self.history.push([*self.history.marks, m])
                self.marked.emit()
            self.layer = None
            self.update()

    # ---- the hand
    def on_gesture(self, g):
        if self.mouse_from is not None or (self.source == "mouse" and (self.now or self.drag or self.erasing is not None)):
            return
        if not self.editing:
            self.corners = tuple(self._spot(c) for c in g.corners)
            if g.box:
                self.box = g.box
            if (g.progress > 0.12) != (self.progress > 0.12):
                self.adjusting.emit(g.progress > 0.12)
            self.progress = g.progress
            return
        self.cursor_to = self._spot(g.cursor) if g.cursor else None
        if g.action != self.action:
            self.hover_since = time.monotonic()
        self.action, self.undoing = g.action, g.progress
        if g.event == "down" or not self.action:
            self.on_text = self._text_at(self.cursor_to) if self.cursor_to is not None else None
        if g.event == "down":
            # Closing the fingers moves the tip a little; start where the cursor was seen.
            self.cursor = self.cursor_to if self.cursor is None else self.cursor
            if g.action == "pinch" and self.on_text is not None:
                self._grab_text(self.cursor_to)
            elif g.action == "pen" or g.action == "pinch" and self.tool in PINCH_TOOLS:
                self._hand_down(self.cursor_to)
            elif g.action == "erase":
                before, self.tool = self.tool, "eraser"
                self._hand_down(self.cursor_to)
                self.tool = before
            elif g.action == "select":
                self._choose_now(g)
        elif g.event == "cancel":                       # it was the excellent sign, not a shape
            self.now = self.drag = self.layer = self.selected = None
            self.placing = False
        elif g.event == "up":
            self.placing = False
            self.release()
        elif self.placing and self.cursor_to is not None:
            self._place_text(self.cursor_to)
        elif self.cursor_to is not None and self.action in ("pen", "erase", "pinch"):
            self.move(self.cursor_to)
        if g.fired == "thumb":
            self.save_wanted.emit()
        elif g.fired == "ok":
            if self.typing and self.typing.text:
                self._type("delete")
            else:
                self.press_button("undo")
                self.say("Undone")

    def start_over(self):
        """Back to the captured part as it was before anything was drawn. Redo is still possible."""
        self.press_button("clear")
        self.tool = "pen"
        self.say("Back to your captured part. Redo brings the drawing back")

    def _hand_down(self, spot):
        """Fingers draw only on the picture. Buttons belong to index and middle finger."""
        if not self.card().contains(spot) or self._target(spot):
            return
        if self.typing and self.air and self.tool == "text":
            self.placing, self.grip = True, (0.0, 0.0)
            self._place_text(spot)
        else:
            self.press(spot, "hand")

    def _text_at(self, spot):
        if not self.card().contains(spot) or self._target(spot):
            return None
        x, y = self.to_picture(spot)
        slack = 14 * self.unit
        if self.typing:
            return -1 if self.typing.text and M.hit(self.typing, x, y, slack) else None
        marks = self.history.marks
        return next((i for i in reversed(range(len(marks))) if marks[i].kind == "text" and M.hit(marks[i], x, y, slack)), None)

    def _grab_text(self, spot):
        """A pinch on a text picks it up, whichever tool is chosen. Letting go puts it down."""
        x, y = self.to_picture(spot)
        if self.on_text == -1:
            self.placing, self.grip = True, (self.typing.points[0][0] - x, self.typing.points[0][1] - y)
            return
        self.source, self.began, self.selected = "hand", time.monotonic(), self.on_text
        self.drag, self.moving = ("move", (x, y), None), self.history.marks

    def _place_text(self, spot):
        if self.typing:
            x, y = self.to_picture(spot)
            self.typing = replace(self.typing, points=((x + self.grip[0], y + self.grip[1]),))
        self.update()

    def _choose_now(self, g):
        """Index and middle finger press the key or button that the cursor is on."""
        target = self._target(self.cursor_to)
        if target and target[1] not in CAREFUL:
            self.hover = target
            self._press_target(target, self.cursor_to, time.monotonic())

    def _press_target(self, target, spot, t):
        kind, name = target
        # Letters and plus/minus go on while the finger rests; everything else happens once per visit.
        self.hover_since = t + 0.9 if kind == "key" else t if name in REPEATING else t + 1e9
        if kind == "key":
            self._type(name)
            return
        self.press_button(name, spot)
        if name == "text":
            self._start_air_text()

    def _target(self, spot):
        """The button or air key at this place: ('button' or 'key', name), or None."""
        if self.air and self.typing:
            for name, r in self.air_keys().items():
                if r.contains(spot):
                    return "key", name
        return next((("button", n) for n, r in self.buttons().items() if r.contains(spot)), None)

    def _wait(self):
        """How long the finger must rest on the button under it, or None if resting does nothing."""
        kind, name = self.hover
        if self.action == "select":
            return CHOOSE_CAREFUL if name in CAREFUL else CHOOSE
        if self.s["dwell"] and self.action is None and name not in CAREFUL:
            return self.s["dwell_seconds"]
        return None

    def _spot(self, c):
        return QPointF(c[0] * (self.width() - 1), c[1] * (self.height() - 1))

    def tick(self):
        """About sixty times a second: glide, count down, and notice what rests."""
        t = time.monotonic()
        if not self.editing:
            if self.box and self.shown != self.box:
                gap = max(abs(a - b) for a, b in zip(self.shown, self.box)) if self.shown else 0
                self.shown = self.box if not self.shown or gap < 0.0006 else \
                    tuple(a + (b - a) * 0.45 for a, b in zip(self.shown, self.box))
            self.update()
            return
        if self.cursor_to is None:
            self.cursor = None
        else:
            self.cursor = self.cursor_to if self.cursor is None else self.cursor + (self.cursor_to - self.cursor) * 0.35       # glides between two camera pictures
        if self.holding and t - self.holding[1] > HOLD:
            name, self.holding = self.holding[0], None
            self.press_button(name)
            return
        if self.still and self.now and self.now.kind == "pen" and self.s["shape_recognition"] \
                and t - self.still[1] > TIDY_AFTER and len(self.now.points) > 9:
            clean = M.tidy(self.now)
            self.still = (self.still[0], t) if clean is None else None
            self.now = clean or self.now
        self._hover(t)
        if self.cursor is not None or self.holding or self.typing or self.message:
            self.update()

    def _hover(self, t):
        spot = self.cursor or (QPointF(self.mapFromGlobal(self.cursor_pos())) if self.underMouse() else None)
        target = self._target(spot) if spot is not None else None
        if target != self.hover:
            self.hover, self.hover_since = target, t
            self.update()
        elif target and self.cursor is not None and (wait := self._wait()) and t - self.hover_since > wait:
            self._press_target(target, spot, t)

    @staticmethod
    def cursor_pos():
        from PySide6.QtGui import QCursor
        return QCursor.pos()

    # ---- mouse and keyboard
    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        if self.editing:
            self.press(e.position())
        else:
            self.mouse_from, self.box, self.progress = e.position(), None, 0.0

    def mouseMoveEvent(self, e):
        if self.editing:
            if e.buttons() & Qt.LeftButton:
                self.move(e.position())
        elif self.mouse_from is not None:
            r = QRectF(self.mouse_from, e.position()).normalized().intersected(QRectF(self.rect()))
            if r.width() > 6 and r.height() > 6:
                self.box = self.shown = (r.left() / self.width(), r.top() / self.height(),
                                         r.right() / self.width(), r.bottom() / self.height())

    def mouseReleaseEvent(self, e):
        if self.editing:
            self.release()
        elif self.mouse_from is not None:
            self.mouse_from = None
            if self.box:
                self.lock_wanted.emit()

    def keyPressEvent(self, e):
        k, ctrl = e.key(), bool(e.modifiers() & Qt.ControlModifier)
        if self.typing and not ctrl:
            if k == Qt.Key_Escape:
                self.typing, self.air = None, False
            elif k in (Qt.Key_Return, Qt.Key_Enter) and not e.modifiers() & Qt.ShiftModifier:
                self._end_typing()
            elif k in (Qt.Key_Return, Qt.Key_Enter):
                self.typing = replace(self.typing, text=self.typing.text + "\n")
            elif k == Qt.Key_Backspace:
                self.typing = replace(self.typing, text=self.typing.text[:-1])
            elif e.text() and e.text().isprintable():
                self.typing = replace(self.typing, text=self.typing.text + e.text())
            self.update()
        elif k == Qt.Key_Escape:
            self.cancel_wanted.emit()
        elif k in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            if self.editing:
                self.save_wanted.emit()
            elif self.box:
                self.lock_wanted.emit()
        elif not self.editing:
            pass
        elif ctrl and k in (Qt.Key_Z, Qt.Key_Y):
            redo = k == Qt.Key_Y or e.modifiers() & Qt.ShiftModifier
            self.press_button("redo" if redo else "undo")
        elif ctrl and k == Qt.Key_C:
            self.copy_wanted.emit()
        elif k in (Qt.Key_Delete, Qt.Key_Backspace) and self.selected is not None:
            self.history.push(m for i, m in enumerate(self.history.marks) if i != self.selected)
            self.selected = self.layer = None
            self.update()
        elif not ctrl and k in KEYS:
            self.press_button(KEYS[k])

    # ---- painting
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        if self.editing:
            self._paint_editor(p)
        else:
            self._paint_choosing(p)
        self._paint_camera(p)
        p.end()

    def _paint_camera(self, p):
        """You and your hands. It is only painted on this layer, so it can never get into a screenshot."""
        if self.camera is None:
            return
        spots = [self.cursor] if self.editing else self.corners
        near = self.camera_box.adjusted(-24, -24, 24, 24)
        p.setOpacity(0.2 if any(s is not None and near.contains(s) for s in spots) else 1)     # see what is below it
        w, h = self.camera.width(), self.camera.height()
        s = max(self.camera_box.width() / w, self.camera_box.height() / h)
        cut = QRectF((w - self.camera_box.width() / s) / 2, (h - self.camera_box.height() / s) / 2, self.camera_box.width() / s, self.camera_box.height() / s)
        shape = QPainterPath()
        shape.addRoundedRect(self.camera_box, 12, 12)
        p.save()
        p.setClipPath(shape)
        p.drawImage(self.camera_box, self.camera, cut)
        p.restore()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(self.accent, 1.5))
        p.drawPath(shape)
        p.setOpacity(1)

    def _font(self, p, px, bold=False):
        f = p.font()
        f.setFamilies(["Segoe UI Variable", "Segoe UI", "Inter", "DejaVu Sans"])
        f.setPixelSize(px)
        f.setBold(bold)
        p.setFont(f)

    def _pill(self, p, text, center: QPointF, px=14):
        self._font(p, px)
        w = p.fontMetrics().horizontalAdvance(text) + 32
        r = QRectF(center.x() - w / 2, center.y() - px - 2, w, 2 * px + 4)
        r.moveLeft(min(max(r.left(), 8), self.width() - w - 8))
        r.moveTop(min(max(r.top(), 8), self.height() - r.height() - 8))
        p.setPen(QPen(QColor(255, 255, 255, 34), 1))
        p.setBrush(QColor(16, 20, 26, 226))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.setPen(QColor("#f2f5f8"))
        p.drawText(r, Qt.AlignCenter, text)

    def _paint_choosing(self, p):
        p.fillRect(self.rect(), QColor(8, 12, 18, 112))
        if self.shown:
            w, h = self.width(), self.height()
            l, t, r, b = self.shown
            box = QRectF(l * w, t * h, (r - l) * w, (b - t) * h)
            p.setCompositionMode(QPainter.CompositionMode_Source)
            p.fillRect(box, QColor(0, 0, 0, 1))         # not quite empty, so that clicks stay here
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            p.setBrush(Qt.NoBrush)
            for width, alpha in ((9, 26), (5, 52), (1.6, 255)):
                c = QColor(self.accent)
                c.setAlpha(alpha)
                p.setPen(QPen(c, width))
                p.drawRect(box)
            self._corner_handles(p, box)
            k = self.devicePixelRatioF()
            self._pill(p, f"{round(box.width() * k)} × {round(box.height() * k)}", QPointF(box.center().x(), box.bottom() + 24), 13)
            if self.progress > 0:
                self._ring(p, box.center(), 26, self.progress)
        for c in self.corners:
            self._dot(p, c, False)
        self._pill(p, "Frame with both hands and hold still.   One hand: open hand moves, pinch and pull.   Three fingers: back", QPointF(self.width() / 2, 36))

    def _corner_handles(self, p, box):
        n = min(22.0, box.width() / 3, box.height() / 3)
        p.setPen(QPen(QColor("white"), 3.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for corner, sx, sy in ((box.topLeft(), 1, 1), (box.topRight(), -1, 1), (box.bottomRight(), -1, -1), (box.bottomLeft(), 1, -1)):
            p.drawPolyline([corner + QPointF(sx * n, 0), corner, corner + QPointF(0, sy * n)])

    def _ring(self, p, center, radius, part):
        r = QRectF(center.x() - radius, center.y() - radius, 2 * radius, 2 * radius)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(16, 20, 26, 150))
        p.drawEllipse(r)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(self.accent, 5, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(r.adjusted(5, 5, -5, -5), 90 * 16, -int(360 * 16 * part))

    def _dot(self, p, c, active):
        p.setPen(QPen(QColor(0, 0, 0, 120), 4))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(c, 9, 9)
        p.setPen(QPen(QColor("white"), 2.2))
        p.setBrush(QColor(self.color) if active else QColor(255, 255, 255, 40))
        p.drawEllipse(c, 6 if active else 9, 6 if active else 9)

    def _hand_cursor(self, p):
        """Shows what the hand is doing: a coloured pen dot, the eraser's size, or a ring that fills up."""
        if self.action == "erase":
            p.setPen(QPen(QColor("white"), 2))
            p.setBrush(QColor(255, 255, 255, 50))
            p.drawEllipse(self.cursor, 16, 16)
            return
        waited = (time.monotonic() - self.hover_since) / self._wait() if self.hover and self._wait() else 0
        if self.undoing > 0.25:
            waited = self.undoing
        if 0 < waited <= 1:
            self._ring(p, self.cursor, 22, waited)
        self._dot(p, self.cursor, self.action in ("pen", "pinch"))

    def _paint_backdrop(self, p, k, card):
        p.drawPixmap(self.rect(), self.back)
        p.setOpacity(k)
        p.drawPixmap(self.rect(), self.soft)
        p.fillRect(self.rect(), QColor(8, 12, 18, 88))
        p.setPen(Qt.NoPen)
        for i in range(44, 0, -2):                      # soft shadow, a bit lower than the card
            p.setBrush(QColor(0, 0, 0, 5))
            p.drawRoundedRect(card.adjusted(-i, 14 - i, i, 14 + i), i + 8, i + 8)
        p.setOpacity(1)

    def _paint_editor(self, p):
        k = self.anim.currentValue() if self.anim.state() == QVariantAnimation.Running else 1.0
        end = self.card()
        card = QRectF(*(a + (b - a) * k for a, b in zip(self.origin.getRect(), end.getRect())))
        if k < 1:
            self._paint_backdrop(p, k, card)
            self._paint_picture(p, card, 9 * k)
            return
        if self.scene is None:                          # this part never changes, so it is painted once
            ratio = self.devicePixelRatioF()
            self.scene = QPixmap(self.size() * ratio)
            self.scene.setDevicePixelRatio(ratio)
            q = QPainter(self.scene)
            q.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            self._paint_backdrop(q, 1, card)
            self._paint_picture(q, card, 9)
            q.end()
        p.drawPixmap(0, 0, self.scene)
        self._paint_marks(p, card)
        self._paint_toolbar(p)
        if self.air and self.typing:
            self._paint_air_keys(p)
        if self.cursor is not None:
            self._hand_cursor(p)
        if self.holding:
            self._ring(p, self.buttons()[self.holding[0]].center(), 26, (time.monotonic() - self.holding[1]) / HOLD)
        if time.monotonic() > self.message_until:
            self.message = ""
        how = "Pinch and pull draws" if self.tool in PINCH_TOOLS else "Index finger draws"
        help_ = f"Open hand moves.   Index + middle selects.   {how}.   Excellent sign undoes.   Three fingers: one step back.   Clap saves"
        if self.on_text is not None and self.cursor is not None and self.action is None:
            help_ = "Pinch and pull to move the text"
        self._pill(p, self.message or help_, QPointF(self.width() / 2, 32))

    def _paint_picture(self, p, card, radius):
        path = QPainterPath()
        path.addRoundedRect(card, radius, radius)
        p.save()
        p.setClipPath(path)
        p.drawImage(card, self.base)
        p.restore()
        p.setPen(QPen(QColor(255, 255, 255, 60), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)

    def _paint_marks(self, p, card):
        """Finished marks are kept as one layer; only the mark being made is painted anew."""
        ratio = self.devicePixelRatioF()
        k = card.width() / self.base.width()
        if self.layer is None:
            self.layer = QPixmap(max(int(card.width() * ratio), 1), max(int(card.height() * ratio), 1))
            self.layer.fill(Qt.transparent)
            q = QPainter(self.layer)
            q.scale(k * ratio, k * ratio)
            M.paint(q, self.erasing if self.erasing is not None else self.moving if self.drag else self.history.marks)
            q.end()
        p.drawPixmap(card, self.layer, QRectF(self.layer.rect()))
        p.save()
        p.setClipRect(card)
        p.translate(card.topLeft())
        p.scale(k, k)
        if self.now:
            M.paint(p, [self.now])
        if self.typing:
            caret = "|" if time.monotonic() % 1 < 0.55 else ""
            M.paint(p, [replace(self.typing, text=self.typing.text + caret)])
        marks = self.moving if self.drag else self.history.marks
        if self.on_text is not None and self.cursor is not None and self.selected is None:     # it can be picked up
            text = self.typing if self.on_text == -1 else marks[self.on_text] if self.on_text < len(marks) else None
            if text:
                n = 6 * self.unit
                p.setPen(QPen(self.accent, 1.5 / k, Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawRect(M.bounds(text).adjusted(-n, -n, n, n))
        if self.selected is not None and self.selected < len(marks):
            r, n = M.bounds(marks[self.selected]), 5 / k
            p.setPen(QPen(self.accent, 1.5 / k, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(r)
            p.setPen(QPen(self.accent, 1.5 / k))
            p.setBrush(QColor("white"))
            for c in (r.topLeft(), r.topRight(), r.bottomRight(), r.bottomLeft()):
                p.drawEllipse(c, n, n)
        p.restore()

    def _paint_toolbar(self, p):
        places = self.buttons()
        whole = places["select"].united(places["save"]).united(places[COLORS[0]]).united(places["stronger"]).adjusted(-12, -8, 12, 8)
        p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        p.setBrush(QColor(17, 21, 28, 232))
        p.drawRoundedRect(whole, 18, 18)
        self._font(p, 13, True)
        for name, r in places.items():
            on = name == self.tool
            if name in COLORS or name == "hue":
                self._paint_swatch(p, name, r)
                continue
            if name in ("width", "opacity"):
                p.setPen(QColor("#cfd6de"))
                p.drawText(r, Qt.AlignCenter, f"{self.s['width']}" if name == "width" else f"{self.s['opacity']}%")
                continue
            p.setPen(Qt.NoPen)
            p.setBrush(self.accent if on or name == "save" else QColor(255, 255, 255, 30 if ("button", name) == self.hover else 0))
            p.drawRoundedRect(r, 11, 11)
            icon = {"thinner": "minus", "fainter": "minus", "thicker": "plus", "stronger": "plus", "more": "plus"}.get(name, name)
            dark = on or name == "save"
            dim = name == "undo" and not self.history.at or name == "redo" and self.history.at == len(self.history.states) - 1
            draw_icon(p, icon, r, "#0c1116" if dark else "#69727d" if dim else "#ff8b93" if name == "cancel" else "#e6ebf0")
        if self.hover and self.hover[1] in NAMES:
            r = places[self.hover[1]]
            self._pill(p, NAMES[self.hover[1]], QPointF(r.center().x(), whole.top() - 22), 13)

    def _paint_swatch(self, p, name, r):
        if name == "hue":
            from PySide6.QtGui import QLinearGradient
            bar = r.adjusted(4, r.height() / 2 - 8, -4, -r.height() / 2 + 8)
            grad = QLinearGradient(bar.topLeft(), bar.topRight())
            for i in range(7):
                grad.setColorAt(i / 6, QColor.fromHsvF(min(i / 6, 0.999), 0.85, 0.98))
            p.setPen(Qt.NoPen)
            p.setBrush(grad)
            p.drawRoundedRect(bar, 8, 8)
            if self.color not in COLORS:
                x = bar.left() + bar.width() * max(QColor(self.color).hsvHueF(), 0)
                p.setPen(QPen(QColor("white"), 2.5))
                p.setBrush(QColor(self.color))
                p.drawEllipse(QPointF(x, bar.center().y()), 10, 10)
            return
        if name == self.color:
            p.setPen(QPen(QColor("white"), 2.4))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(r.center(), 15, 15)
        p.setPen(QPen(QColor(255, 255, 255, 90), 1))
        p.setBrush(QColor(name))
        p.drawEllipse(r.center(), 10.5, 10.5)

    def _paint_air_keys(self, p):
        self._font(p, 20)
        for name, r in self.air_keys().items():
            over = self.cursor is not None and r.contains(self.cursor)
            p.setPen(QPen(QColor(255, 255, 255, 40), 1))
            p.setBrush(self.accent if over or (name == "ABC" and self.capital) else QColor(17, 21, 28, 225))
            p.drawRoundedRect(r, 9, 9)
            p.setPen(QColor("#0c1116" if over else "white"))
            label = {"space": "space", "delete": "delete", "done": "done"}.get(name, name.upper() if self.capital else name)
            p.drawText(r, Qt.AlignCenter, label)
