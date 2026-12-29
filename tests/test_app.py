"""The whole app from hand and clap to the saved file, with a simulated camera, Arduino and screen."""
import time
from pathlib import Path

import pytest
from fakehand import ASPECT, hand
from PySide6.QtCore import QObject, QPoint, QPointF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from cropclap.app import Controller, Tray
from cropclap.dashboard import Dashboard
from cropclap.gestures import GestureEngine
from cropclap.states import S
from cropclap.windows import parse_hotkey


class FakeLink(QObject):
    status, sound, burst = Signal(str, str), Signal(float, bool), Signal(int, int)
    level, button = Signal(int), Signal()
    modern, port, paused = True, "COM5", False

    def __init__(self):
        super().__init__()
        self.lights, self.sent = [], []

    def start(self): self.status.emit("connected", "Connected on COM5")
    def stop(self): pass
    def set_light(self, x): self.lights.append(x)
    def send(self, x): self.sent.append(x)
    def apply_settings(self): self.sent.append("settings")


class FakeTracker(QObject):
    updated, picture, status, fps = Signal(object), Signal(QImage), Signal(str, str), Signal(float)

    def __init__(self, settings):
        super().__init__()
        self.engine, self.preview = GestureEngine(settings), False

    def start(self): self.status.emit("on", "1280 × 720")
    def stop(self): pass


def screen_picture(w, h):
    img = QImage(w, h, QImage.Format_RGB32)
    p = QPainter(img)
    for x in range(0, w, 40):
        for y in range(0, h, 40):
            p.fillRect(x, y, 40, 40, QColor(x * 255 // w, y * 255 // h, 90 + (x + y) // 40 % 2 * 70))
    p.end()
    return img


class App:
    """scale 1.5 stands for a screen with 150 % Windows scaling."""

    def __init__(self, settings, scale=1.5):
        self.s = settings
        self.link = FakeLink()
        self.c = Controller(settings, self.link, FakeTracker)
        size = QApplication.primaryScreen().size()
        self.shot = screen_picture(round(size.width() * scale), round(size.height() * scale))
        self.c.grab = lambda _: self.shot.copy()
        self.c.start()
        self.seen = []
        self.c.state_changed.connect(self.seen.append)
        self.t = time.monotonic()

    @property
    def files(self):
        return sorted(Path(self.s["folder"]).glob("*.png"))

    def wait(self, ok, ms=3000):
        end = time.monotonic() + ms / 1000
        while not ok():
            assert time.monotonic() < end, f"still {self.c.state}"
            QTest.qWait(10)

    def clap(self, ms=45):
        self.link.sound.emit(time.monotonic(), True)
        self.link.burst.emit(8, ms)

    def show(self, hands, seconds=1 / 30):
        for _ in range(max(round(seconds * 30), 1)):
            self.t += 1 / 30
            self.c._gesture(self.c.tracker.engine.update(hands, ASPECT, self.t))

    def to_editor(self):
        self.show(frame(), 0.4)
        assert self.c.state == S.CROPPING
        self.show(frame(), 1.2)
        self.wait(lambda: self.c.state == S.CROP_LOCKED)
        QTest.qWait(330)


def frame():
    return [hand("corner", 0.3, 0.65), hand("corner", 0.7, 0.3, flip=True, down=True)]


@pytest.fixture
def app(qt, settings):
    a = App(settings)
    yield a
    a.c._close_overlay()
    if a.c.popup:
        a.c.popup.close()
    a.c.quit()


def test_clap_saves_the_whole_screen(app):
    app.clap()
    app.wait(lambda: app.files)
    app.wait(lambda: app.c.state == S.STANDBY)
    assert len(app.files) == 1 and "_Full_" in app.files[0].name
    assert QImage(str(app.files[0])).convertToFormat(QImage.Format_RGB32) == app.shot
    assert QApplication.clipboard().image().size() == app.shot.size()
    assert app.seen == [S.CAPTURING, S.SAVING, S.SUCCESS, S.STANDBY] and app.link.lights[-2:] == ["S", "I"]


def test_works_with_camera_off_and_echo_makes_no_second_picture(app):
    app.c.change("gestures", False)
    app.clap(), app.clap(), app.clap()
    app.wait(lambda: app.c.state == S.STANDBY and app.files)
    app.clap()
    QTest.qWait(300)
    assert len(app.files) == 1


def test_noise_and_switched_off_clap_do_nothing(app):
    app.clap(ms=2000)
    app.c.change("clap", False)
    app.c.clap.last_clap = -99
    app.clap()
    QTest.qWait(200)
    assert not app.files and app.c.state == S.STANDBY


def test_frame_draw_clap(app):
    app.to_editor()
    o = app.c.overlay
    box = o.box
    app.show([hand("palm", 0.4, 0.4)], 0.3)
    for i in range(20):
        app.show([hand("point", 0.4 + i * .008, 0.4 + i * .004)])
    app.show([hand("palm", 0.56, 0.48)], 0.3)
    assert app.c.state == S.ANNOTATING and len(o.history.marks) == 1
    o.history.states = [(m, t - 5 if t else 0) for m, t in o.history.states]      # drawn a while ago
    for i in range(10):         # the hands come together: nothing may change
        k = i / 9
        app.show([hand("palm", 0.25 + .23 * k), hand("palm", 0.75 - .23 * k, flip=True)])
    app.clap()
    app.wait(lambda: app.files)
    app.wait(lambda: app.c.state == S.STANDBY)
    saved = QImage(str(app.files[0]))
    w, h = app.shot.width(), app.shot.height()
    l, t, r, b = (round(v * n) for v, n in zip(box, (w, h, w, h)))
    assert "_Crop_" in app.files[0].name and (saved.width(), saved.height()) == (r - l, b - t)
    original = app.shot.copy(l, t, r - l, b - t)
    different = [(x, y) for x in range(0, saved.width(), 3) for y in range(0, saved.height(), 3)
                 if saved.pixelColor(x, y) != original.pixelColor(x, y)]
    assert different and len(different) < saved.width() * saved.height() / 9 * 0.05      # only the thin line
    assert {S.CROPPING, S.CROP_LOCKING, S.CROP_LOCKED, S.ANNOTATING, S.SUCCESS} <= set(app.seen)
    assert "A" in app.link.lights and "L" in app.link.lights


def test_no_marks_means_exact_pixels(app):
    app.to_editor()
    box = app.c.overlay.box
    app.clap()
    app.wait(lambda: app.files and app.c.state == S.STANDBY)
    w, h = app.shot.width(), app.shot.height()
    l, t, r, b = (round(v * n) for v, n in zip(box, (w, h, w, h)))
    assert QImage(str(app.files[0])).convertToFormat(QImage.Format_RGB32) == app.shot.copy(l, t, r - l, b - t)


def test_the_picture_is_frozen(app):
    app.to_editor()
    before = app.c.overlay.result()
    app.shot.fill(QColor("red"))
    assert app.c.overlay.result() == before


def test_clap_while_choosing_or_calibrating_is_ignored(app):
    app.show(frame(), 0.5)
    app.clap()
    QTest.qWait(150)
    assert app.c.state in (S.CROPPING, S.CROP_LOCKING) and not app.files
    app.c.cancel()
    app.c.calibrate(True)
    app.c.clap.last_clap = -99
    app.clap()
    QTest.qWait(150)
    assert app.c.state == S.CALIBRATING and not app.files and "m1\n" in app.link.sent


def test_a_stroke_started_by_the_clap_itself_is_dropped(app):
    app.to_editor()
    o = app.c.overlay
    app.show([hand("palm", 0.4, 0.4)], 0.2)
    app.show([hand("point", 0.4, 0.4)], 0.2)
    app.show([hand("point", 0.5, 0.45)], 0.1)
    assert o.now is not None
    o.finish(clap_time=time.monotonic())
    assert o.now is None and o.history.marks == ()


def rest(app, pose, q, seconds):
    """The hand goes to a place on the screen and stays there while real time passes. Like a person, it
    looks at the cursor and corrects itself. With signs that do not move the cursor it just keeps still."""
    o, end = app.c.overlay, time.monotonic() + seconds
    x, y = getattr(app, "hand_at", (0.5, 0.4))
    while time.monotonic() < end and app.c.overlay:
        app.show([hand(pose, x, y)])
        c = app.c.tracker.engine.cursor
        if c and pose in ("palm", "point", "joined", "pinch"):
            x += (q.x() / (o.width() - 1) - c[0]) * 0.3
            y += (q.y() / (o.height() - 1) - c[1]) * 0.25
            x, y = min(max(x, .02), .98), min(max(y, .02), .98)
        app.hand_at = x, y
        QTest.qWait(15)


def test_victory_sign_chooses_and_the_index_finger_does_not(app):
    app.to_editor()
    o = app.c.overlay
    app.show([], 0.6)
    places = o.buttons()
    rest(app, "palm", places["rect"].center(), 0.6)
    rest(app, "point", places["rect"].center(), 0.8)
    assert o.tool == "pen" and not o.history.marks
    rest(app, "palm", places["rect"].center(), 0.2)
    rest(app, "peace", places["rect"].center(), 0.9)
    assert o.tool == "rect"
    rest(app, "palm", places["#2f86ff"].center(), 0.6)
    rest(app, "peace", places["#2f86ff"].center(), 0.4)
    assert o.color == "#2f86ff"
    rest(app, "palm", o.card().center(), 0.6)
    rest(app, "peace", o.card().center(), 0.5)
    assert not o.history.marks and not o.now               # the victory sign never draws
    rest(app, "palm", places["cancel"].center(), 0.7)
    rest(app, "peace", places["cancel"].center(), 0.6)
    assert app.c.overlay
    rest(app, "peace", places["cancel"].center(), 1.4)
    assert app.c.state == S.STANDBY


def test_typing_with_the_hand(app):
    app.to_editor()
    o = app.c.overlay
    app.show([], 0.6)
    rest(app, "palm", o.buttons()["text"].center(), 0.4)
    rest(app, "peace", o.buttons()["text"].center(), 0.3)
    assert o.typing and o.air                                       # the keyboard is there at once
    assert not any(r.intersects(o.buttons()["pen"]) for r in o.air_keys().values())
    for key in "hi":
        rest(app, "palm", o.air_keys()[key].center(), 0.5)          # moving over keys types nothing
        rest(app, "peace", o.air_keys()[key].center(), 0.2)
    assert o.typing.text == "hi"
    rest(app, "palm", o.air_keys()["x"].center(), 0.9)
    assert o.typing.text == "hi"
    rest(app, "pinch", o.air_keys()["x"].center(), 0.8)             # excellent sign: last letter away
    assert o.typing.text == "h"
    before = o.typing.points[0]
    free = QPointF(o.card().right() - 60, o.card().top() + 40)
    rest(app, "palm", free, 0.4)
    rest(app, "point", free, 0.5)
    assert o.typing.points[0][0] > before[0] + 50
    rest(app, "palm", o.air_keys()["done"].center(), 0.5)
    rest(app, "peace", o.air_keys()["done"].center(), 0.2)
    assert not o.typing and o.history.marks[-1].text == "h"
    rest(app, "pinch", o.card().center(), 0.9)                      # now it undoes the text
    assert not o.history.marks


def test_arrow_and_select_with_a_pinch(app):
    app.to_editor()
    o = app.c.overlay
    app.show([], 0.6)
    o.press_button("arrow")
    c = o.card().center()
    rest(app, "palm", c + QPointF(-80, -40), 0.5)
    rest(app, "pinch", c + QPointF(-80, -40), 0.25)
    rest(app, "pinch", c + QPointF(60, 40), 0.7)
    rest(app, "palm", c + QPointF(60, 40), 0.3)
    m, = o.history.marks
    assert m.kind == "arrow" and m.points[1][0] - m.points[0][0] > 100 * o.unit
    rest(app, "palm", c, 0.4)
    rest(app, "pinch", c, 1.3)                                      # held still: undo, and no tiny arrow
    assert o.history.marks == ()


def test_three_fingers_go_one_step_back(app):
    d = app.c.dashboard = Dashboard(app.c)
    d.has_tray = True
    d.show()
    app.show([hand("thumb")], 0.9)
    assert app.c.state == S.CROPPING and d.isMinimized()
    app.show([], 0.3)
    app.show([hand("three")], 1.2)                          # while choosing
    assert app.c.state == S.STANDBY and not d.isMinimized() and app.c.overlay is None
    d.showMinimized()
    app.c.rest_until = 0
    app.show([], 0.3)
    app.to_editor()
    app.show([], 0.6)
    app.c.overlay._start_air_text()
    app.c.overlay._type("a")
    app.show([hand("three")], 4)                            # keyboard -> drawing, only one step however long
    assert app.c.state == S.ANNOTATING and not app.c.overlay.typing and app.c.overlay.history.marks[-1].text == "a"
    app.show([hand("palm")], 0.3)
    o, before = app.c.overlay, app.c.overlay.base.copy()
    app.show([hand("three")], 4)                            # drawing -> the captured part, clean
    assert app.c.overlay is o and o.editing and o.history.marks == () and o.result() == before.convertToFormat(QImage.Format_RGB32) and o.tool == "pen"
    o.press_button("redo") if o.history.at < len(o.history.states) - 1 else o.press_button("undo")
    assert len(o.history.marks) == 1                        # not lost for good
    app.show([hand("palm")], 0.3)
    app.show([hand("three")], 1.2)
    app.show([hand("palm")], 0.3)
    app.show([hand("three")], 4)                            # nothing drawn -> choosing the area
    assert app.c.state == S.CROPPING and not app.c.overlay.editing and d.isMinimized()
    app.show([hand("palm")], 0.3)
    app.show([hand("three")], 1.2)                          # choosing -> main window
    assert app.c.state == S.STANDBY and not d.isMinimized() and not app.files
    d.showMinimized()
    app.clap()
    app.wait(lambda: app.files and app.c.state == S.STANDBY)
    app.c.rest_until = 0
    app.show([], 0.3)
    app.show([hand("three")], 1.2)                          # after a screenshot
    assert not d.isMinimized() and app.c.state == S.STANDBY
    app.c.dashboard = None


def test_your_whole_way(app, monkeypatch):
    """Clap, the camera stays, three fingers for the main window, index and little finger to close."""
    d = app.c.dashboard = Dashboard(app.c)
    d.has_tray = True
    d.show()
    closed = []
    monkeypatch.setattr(d, "leave", lambda: closed.append(1))
    app.show([hand("thumb")], 0.9)
    app.show([], 0.3)
    app.to_editor() if app.c.state == S.STANDBY else (app.show(frame(), 1.4), app.wait(lambda: app.c.state == S.CROP_LOCKED))
    app.show([], 0.6)
    app.show([hand("rock")], 2)
    app.clap()
    app.wait(lambda: app.files and app.c.state == S.STANDBY)
    assert app.c.mirror.isVisible() and d.isMinimized()     # you are still in the corner
    app.c.rest_until = 0
    app.show([hand("rock")], 2)
    assert not closed                                       # not while the main window is away
    app.show([hand("three")], 1.2)
    assert not d.isMinimized()
    app.c.rest_until = 0
    app.show([hand("palm")], 0.3)
    app.show([hand("rock")], 3)
    assert closed == [1]
    app.c.dashboard = None


@pytest.mark.parametrize("how", ["sign", "menu"])
def test_the_app_really_ends(tmp_path, how):
    """Runs the real program in its own process, without any shortcuts."""
    import subprocess
    import sys
    root = Path(__file__).resolve().parent.parent
    code = f"""
import sys
sys.path[:0] = [{str(root)!r}, {str(root / "tests")!r}]
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QSystemTrayIcon
import cropclap.config as C
C.HOME = Path({str(tmp_path)!r})
import cropclap.app as A, test_app as T
from fakehand import hand
C.APP_NAME = "Test{how}"
QSystemTrayIcon.isSystemTrayAvailable = staticmethod(lambda: True)
made = []
real = A.Controller.__init__
def init(self, settings):
    real(self, settings, T.FakeLink(), T.FakeTracker)
    made.append(self)
    QTimer.singleShot(300, go)
A.Controller.__init__ = init
def go():
    c = made[0]
    assert c.dashboard.isVisible() and c.dashboard.has_tray
    if {how!r} == "menu":
        c.dashboard.leave()
        return
    t = [100.0]
    def frame():
        t[0] += 1 / 30
        if c.tracker:
            c._gesture(c.tracker.engine.update([hand("rock")], 16 / 9, t[0]))
    c.timer = QTimer(c, interval=5)
    c.timer.timeout.connect(frame)
    c.timer.start()
A.run()
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=25)
    assert done.returncode == 0, done.stderr[-800:]


def test_text_is_black_and_can_be_dragged_with_a_pinch(app):
    from cropclap.overlay import TEXT_COLOR
    app.to_editor()
    o = app.c.overlay
    app.show([], 0.6)
    o.press_button("#2f86ff")
    rest(app, "palm", o.buttons()["text"].center(), 0.5)
    rest(app, "peace", o.buttons()["text"].center(), 0.3)
    for key in "hello":
        o._type(key)
    assert o.typing.color == TEXT_COLOR and o.color == "#2f86ff"

    def on_screen(m):
        r, c, k = M_bounds(m), o.card(), o.card().width() / o.base.width()
        return QPointF(c.x() + r.center().x() * k, c.y() + r.center().y() * k)
    from cropclap.marks import bounds as M_bounds
    a = on_screen(o.typing)
    rest(app, "palm", a, 0.7)                               # while the keyboard is open
    rest(app, "pinch", a, 0.2)
    rest(app, "pinch", a + QPointF(120, 40), 0.8)
    rest(app, "palm", a + QPointF(120, 40), 0.3)
    b = on_screen(o.typing)
    assert b.x() - a.x() > 80 and 10 < b.y() - a.y() < 70 and o.typing.text == "hello"
    o._type("done")
    o.press_button("pen")                                   # and later, even with the pen
    rest(app, "palm", b, 0.7)
    rest(app, "pinch", b, 0.2)
    rest(app, "pinch", b + QPointF(-60, 60), 0.8)
    rest(app, "palm", b + QPointF(-60, 60), 0.3)
    m, = o.history.marks
    d = on_screen(m)
    assert m.kind == "text" and m.color == TEXT_COLOR and d.x() < b.x() - 30 and d.y() > b.y() + 30
    assert o.tool == "pen" and o.selected is None
    free = o.card().center() + QPointF(0, 60)
    rest(app, "palm", free, 0.6)
    rest(app, "pinch", free + QPointF(80, 0), 0.4)          # a pinch beside it draws nothing with the pen
    rest(app, "palm", free, 0.3)
    assert len(o.history.marks) == 1
    o.typing = None
    o._start_air_text()
    o._type("x")
    o.press_button("#ff3b48")
    assert o.typing.color == "#ff3b48" and o.color == "#2f86ff"     # a colour chosen now is for this text


def test_two_fingers_erase(app):
    from cropclap.marks import Mark
    app.to_editor()
    o = app.c.overlay
    app.show([], 0.6)
    w, h = o.base.width(), o.base.height()
    o.history.push([Mark("pen", tuple((w * i / 40, h / 2) for i in range(41)), width=5)])
    rest(app, "palm", o.card().center(), 0.3)
    rest(app, "joined", o.card().center(), 0.5)
    rest(app, "palm", o.card().center(), 0.3)
    assert len(o.history.marks) == 2 and o.tool == "pen"    # the line has a gap now, and the pen is still chosen


def test_failed_save_keeps_the_drawing(app, tmp_path):
    app.to_editor()
    (tmp_path / "file").write_text("x")
    app.s["folder"] = str(tmp_path / "file" / "sub")
    app.clap()
    app.wait(lambda: S.ERROR in app.seen)
    assert app.c.state == S.CROP_LOCKED and "Not saved" in app.c.overlay.message
    app.s["folder"] = str(tmp_path / "good")
    app.c.take_crop()
    app.wait(lambda: app.files)


def middle(o, dx=0, dy=0):
    c = o.card().center()
    return QPoint(round(c.x()) + dx, round(c.y()) + dy)


def drag(o, a, b):
    QTest.mousePress(o, Qt.LeftButton, Qt.NoModifier, a)
    for i in range(1, 9):
        QTest.mouseMove(o, a + (b - a) * i / 8)
        o.move(QPointF(a + (b - a) * i / 8))
    QTest.mouseRelease(o, Qt.LeftButton, Qt.NoModifier, b)


@pytest.fixture
def editor(app):
    app.c.choose_area()
    o = app.c.overlay
    o.box = o.shown = (0.2, 0.2, 0.8, 0.7)
    QTest.keyClick(o, Qt.Key_Space)
    app.wait(lambda: app.c.state == S.CROP_LOCKED)
    QTest.qWait(330)
    return app, o


def test_mouse_and_keys(editor):
    app, o = editor
    kinds = {Qt.Key_P: "pen", Qt.Key_H: "highlighter", Qt.Key_R: "rect", Qt.Key_C: "circle", Qt.Key_A: "arrow", Qt.Key_L: "line"}
    for key, kind in kinds.items():
        QTest.keyClick(o, key)
        drag(o, middle(o, -60, -40), middle(o, 50, 40))
        assert o.history.marks[-1].kind == kind
    QTest.keyClick(o, Qt.Key_Z, Qt.ControlModifier)
    assert len(o.history.marks) == 5
    QTest.keyClick(o, Qt.Key_Y, Qt.ControlModifier)
    assert len(o.history.marks) == 6
    QTest.keyClick(o, Qt.Key_C, Qt.ControlModifier)
    assert QApplication.clipboard().image().size() == o.result().size()
    QTest.keyClick(o, Qt.Key_T)
    QTest.mouseClick(o, Qt.LeftButton, Qt.NoModifier, middle(o))
    QTest.keyClicks(o, "Hello craps")       # letters are text now, not shortcuts
    QTest.keyClick(o, Qt.Key_Return)
    assert o.history.marks[-1].text == "Hello craps" and o.tool == "text"
    QTest.keyClick(o, Qt.Key_Space)
    app.wait(lambda: app.files)


def test_select_move_resize_delete(editor):
    app, o = editor
    QTest.keyClick(o, Qt.Key_R)
    drag(o, middle(o, -60, -40), middle(o, 60, 40))
    QTest.keyClick(o, Qt.Key_V)
    before = o.history.marks[0]
    drag(o, middle(o, -60, 0), middle(o, -30, 20))
    after = o.history.marks[0]
    assert after.points[0][0] > before.points[0][0] and after.points[0][1] > before.points[0][1]
    drag(o, middle(o, 90, 60), middle(o, 120, 90))
    assert o.history.marks[0].points[1][0] > after.points[1][0]
    o.press_button("#2f86ff")
    assert o.history.marks[0].color == "#2f86ff"
    QTest.keyClick(o, Qt.Key_Delete)
    assert o.history.marks == ()


def test_every_toolbar_button(editor):
    app, o = editor
    for name, r in o.buttons().items():
        assert o.rect().contains(r.toAlignedRect()), name
        if name not in ("more", "recrop", "cancel", "save"):
            o.press(r.center())
    o.press_button("cancel", by_hand=True)
    assert app.c.state in (S.CROP_LOCKED, S.ANNOTATING)      # a short pinch is not enough
    QTest.qWait(800)
    assert app.c.state == S.STANDBY


def test_recrop(editor):
    app, o = editor
    o.press_button("recrop")
    assert app.c.state == S.CROPPING and not o.editing and o.box is None


def test_rough_circle_becomes_clean_when_resting(editor):
    import math
    app, o = editor
    c = o.card().center()
    pts = [QPointF(c.x() + 60 * math.cos(i / 5), c.y() + 62 * math.sin(i / 5)) for i in range(32)]
    o.press(pts[0])
    for q in pts:
        o.move(q)
    QTest.qWait(750)
    o.release()
    assert o.history.marks[-1].kind == "circle"


def test_air_keyboard(editor):
    app, o = editor
    o.tool = "text"
    o.press(QPointF(middle(o)), "hand")
    o.release()
    for key in ("ABC", "h", "i", "space", "x", "delete", "done"):
        o.press(o.air_keys()[key].center(), "hand")
        o.release()
    assert o.history.marks[-1].text == "Hi "


def test_mouse_choice_and_scaling(app):
    app.c.choose_area()
    o = app.c.overlay
    w, h = o.width(), o.height()
    a, b = QPoint(w // 4, h // 4), QPoint(w // 2, h // 2)
    drag_choose(o, a, b)
    app.wait(lambda: app.c.state == S.CROP_LOCKED)
    assert (o.base.width(), o.base.height()) == (round(w / 2 * 1.5) - round(w / 4 * 1.5), round(h / 2 * 1.5) - round(h / 4 * 1.5))


def drag_choose(o, a, b):
    QTest.mousePress(o, Qt.LeftButton, Qt.NoModifier, a)
    QTest.mouseMove(o, b)
    QTest.mouseRelease(o, Qt.LeftButton, Qt.NoModifier, b)


def test_whole_and_tiny_areas_fit(app):
    for box in ((0, 0, 1, 1), (0.5, 0.5, 0.502, 0.502), (0.9, 0, 1, 1)):
        app.c.choose_area()
        app.c.overlay.box = box
        app.c.lock()
        app.wait(lambda: app.c.state == S.CROP_LOCKED)
        o = app.c.overlay
        assert o.rect().contains(o.card().toRect())
        assert o.card().bottom() < o.buttons()["pen"].top()
        o.grab()
        app.c.cancel()


def test_dashboard_and_tray(app):
    d = app.c.dashboard = Dashboard(app.c)
    d.has_tray = True
    tray = Tray(app.c, d)
    d.show()
    for i in range(4):
        d.show_page(i)
        assert (app.c.state == S.CALIBRATING) == (i == 1)
        d.grab()
    d.show_page(1)
    d.close()                   # hides it, and calibration ends with it
    assert not d.isVisible() and app.c.state == S.STANDBY
    tray.gestures.setChecked(False)
    assert app.c.tracker is None and not d.gestures_on.isChecked()
    app.clap()                  # works while hidden
    app.wait(lambda: app.files and app.c.state == S.STANDBY)
    d.show()
    d.show_page(2)
    assert d.gallery.count() == 1
    app.c.change("theme", "light")
    app.c.dashboard = None
    d.has_tray = True
    d.close()


def test_you_can_always_see_yourself(app):
    cam = app.c.mirror
    assert cam.isVisible() and app.c.tracker.preview            # no main window yet: the small one shows you
    d = app.c.dashboard = Dashboard(app.c)
    d.has_tray = True
    d.show()
    assert not cam.isVisible() and app.c.tracker.preview        # the main window shows you instead
    app.c.tracker.picture.emit(screen_picture(640, 360))
    assert not d.live.pixmap().isNull()
    d.hide()
    assert cam.isVisible()
    app.c.tracker.picture.emit(screen_picture(640, 360))
    assert cam.image is not None
    cam.grab()
    QTest.mouseClick(cam, Qt.LeftButton, Qt.NoModifier, QPoint(cam.width() - 20, 20))
    assert cam.isVisible()                                      # a click cannot make it disappear
    app.c.change("camera_always", False)                        # only the menu can
    assert not cam.isVisible() and not app.c.tracker.preview
    app.to_editor()                                             # you are there even with the small window off
    red = QImage(640, 360, QImage.Format_RGB32)
    red.fill(QColor("red"))
    app.c.tracker.picture.emit(red)
    o = app.c.overlay
    assert app.c.tracker.preview and o.grab().toImage().pixelColor(100, 100) == QColor("red")
    assert not cam.isVisible() and o.result() == o.base.convertToFormat(QImage.Format_RGB32)
    app.c.cancel()
    app.c.change("camera_always", True)
    assert cam.isVisible()
    app.c.change("gestures", False)
    assert not cam.isVisible()
    app.c.dashboard = None


def test_the_camera_stays_at_its_place_and_a_popup_says_it_worked(app):
    cam = app.c.mirror
    app.c.tracker.picture.emit(screen_picture(640, 360))
    before = cam.geometry()
    assert cam.isVisible() and (before.x(), before.y()) == (16, 16)
    app.to_editor()
    o = app.c.overlay
    assert not cam.isVisible() and o.camera is not None and o.camera_box.toRect().translated(o.pos()) == before
    app.clap()
    app.wait(lambda: app.files and app.c.state == S.STANDBY)
    assert cam.isVisible() and cam.geometry() == before and cam.image is not None
    assert app.c.popup and app.c.popup.isVisible() and app.c.popup.path == app.files[0]
    app.c.clap.last_clap = -99
    app.clap()                                              # a second one at once: its popup must stay too
    app.wait(lambda: len(app.files) == 2 and app.c.state == S.STANDBY)
    QTest.qWait(300)
    assert app.c.popup and app.c.popup.isVisible() and app.c.popup.path == app.files[1]
    QTest.mousePress(cam, Qt.LeftButton, Qt.NoModifier, QPoint(50, 50))
    cam.move(300, 120)
    QTest.mouseRelease(cam, Qt.LeftButton, Qt.NoModifier, QPoint(50, 50))
    app.c.choose_area()
    assert app.c.overlay.camera_box.topLeft().toPoint() == QPoint(300, 120)      # it follows you


def test_thumbs_up_chooses_an_area_and_the_app_disappears(app):
    d = app.c.dashboard = Dashboard(app.c)
    d.has_tray = True
    d.show()
    app.show([hand("thumb")], 0.9)
    assert app.c.state == S.CROPPING and not app.files
    assert d.isMinimized() and app.c.tracker.preview                # the app is gone, you are still there
    assert app.c.target is d.screen()
    app.show([], 0.3)
    app.show(frame(), 1.4)
    app.wait(lambda: app.c.state == S.CROP_LOCKED)
    app.show([], 0.6)
    app.show([hand("thumb")], 0.9)                                  # while drawing it saves
    app.wait(lambda: app.files)
    assert "_Crop_" in app.files[0].name
    app.c.dashboard = None


def test_settings_survive_restart_and_damage(settings):
    from cropclap.config import DEFAULTS, Settings
    settings["width"] = 9
    assert Settings(settings.path)["width"] == 9
    settings.path.write_text('{"width": "wide", "port": 3, "unknown": 1, "smoothing": 70}')
    again = Settings(settings.path)
    assert again["width"] == DEFAULTS["width"] and again["port"] == "auto" and again["smoothing"] == 70
    settings.path.write_text("not json")
    assert Settings(settings.path).data == DEFAULTS


def test_hotkeys():
    assert parse_hotkey("Ctrl+Shift+A") == (6, 65) and parse_hotkey("alt + F5") == (1, 0x74)
    assert parse_hotkey("A") is None and parse_hotkey("Ctrl+Nonsense") is None and parse_hotkey("") is None
