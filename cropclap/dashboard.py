"""The main window: overview, calibration, history and settings."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QFile, QObject, QRunnable, QSize, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QImage, QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QColorDialog, QComboBox, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                               QScrollArea, QSlider, QStackedWidget, QVBoxLayout, QWidget)

from . import config as C
from .arduino import Uploader, usb_ports
from .popup import reveal
from .states import S
from .windows import WINDOWS, parse_hotkey, set_start_with_windows, starts_with_windows, to_front

GREEN, AMBER, RED, GREY = "#34d399", "#fbbf24", "#f87171", "#7b8794"
STATE_TEXT = {
    S.INITIALIZING: "Starting…", S.STANDBY: "Ready", S.GESTURE_DETECTED: "Frame seen", S.CROPPING: "Choosing an area",
    S.CROP_LOCKING: "Hold still…", S.CROP_LOCKED: "Area locked", S.ANNOTATING: "Drawing", S.CAPTURING: "Taking the picture",
    S.SAVING: "Saving", S.SUCCESS: "Saved", S.CALIBRATING: "Calibrating (claps take no pictures)", S.ERROR: "Problem"}


def style(dark, accent):
    bg, side, card, line, text, soft, field = (
        ("#0f1318", "#0b0e12", "rgba(255,255,255,10)", "rgba(255,255,255,20)", "#eef2f6", "#93a0ad", "rgba(255,255,255,16)") if dark
        else ("#f4f6f8", "#e9edf1", "#ffffff", "#dde3e9", "#14191f", "#5d6975", "#eef1f4"))
    pic = lambda name: (C.BUNDLE / "assets" / f"{name}.png").as_posix()
    return f"""
    * {{ font-family: 'Segoe UI Variable', 'Segoe UI', 'Inter', 'DejaVu Sans'; font-size: 14px; color: {text}; }}
    #root, QDialog {{ background: {bg}; }}  #side {{ background: {side}; }}
    QScrollArea, #page, QStackedWidget {{ background: transparent; border: 0; }}
    #card {{ background: {card}; border: 1px solid {line}; border-radius: 16px; }}
    #title {{ font-size: 26px; font-weight: 600; }}  #name {{ font-size: 19px; font-weight: 700; }}
    #head {{ font-size: 15px; font-weight: 600; }}  #soft {{ color: {soft}; }}  #big {{ font-size: 18px; font-weight: 600; }}
    QPushButton {{ background: {field}; border: 1px solid {line}; border-radius: 10px; padding: 9px 16px; }}
    QPushButton:hover {{ border-color: {accent}; }}  QPushButton:disabled {{ color: {soft}; }}
    QPushButton#go {{ background: {accent}; color: #06201d; font-weight: 600; border: 0; }}
    QPushButton#nav {{ text-align: left; background: transparent; border: 0; padding: 11px 16px; color: {soft}; }}
    QPushButton#nav:checked {{ background: {field}; color: {text}; font-weight: 600; }}
    QComboBox, QLineEdit {{ background: {field}; border: 1px solid {line}; border-radius: 9px; padding: 7px 11px; min-height: 20px; }}
    QComboBox::drop-down {{ border: 0; width: 28px; }}  QComboBox::down-arrow {{ image: url({pic('down')}); width: 12px; height: 12px; }}
    QComboBox QAbstractItemView {{ background: {side}; border: 1px solid {line}; selection-background-color: {accent}; }}
    QSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: {line}; }}
    QSlider::sub-page:horizontal {{ background: {accent}; border-radius: 2px; }}
    QSlider::handle:horizontal {{ background: {text}; width: 16px; height: 16px; margin: -6px 0; border-radius: 8px; }}
    QCheckBox {{ spacing: 10px; }}
    QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 6px; border: 1px solid {soft}; background: {field}; }}
    QCheckBox::indicator:checked {{ background: {accent}; border-color: {accent}; image: url({pic('tick')}); }}
    QListWidget {{ background: transparent; border: 0; outline: 0; }}
    QListWidget::item {{ border-radius: 12px; padding: 8px; }}  QListWidget::item:selected {{ background: {field}; color: {text}; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; }}  QScrollBar::handle:vertical {{ background: {line}; border-radius: 5px; min-height: 30px; }}
    QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: transparent; }}
    QToolTip {{ background: {side}; color: {text}; border: 1px solid {line}; }}
    """


def label(text="", name="", wrap=False):
    w = QLabel(text)
    w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def button(text, action, main=False):
    b = QPushButton(text)
    b.setCursor(Qt.PointingHandCursor)
    if main:
        b.setObjectName("go")
    b.clicked.connect(lambda: action())
    return b


def card(title=""):
    f = QFrame()
    f.setObjectName("card")
    box = QVBoxLayout(f)
    box.setContentsMargins(20, 16, 20, 18)
    box.setSpacing(10)
    if title:
        box.addWidget(label(title, "head"))
    return f, box


class Status(QFrame):
    """A tile with a coloured dot, a name and what is going on."""

    def __init__(self, name):
        super().__init__()
        self.setObjectName("card")
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 14, 18, 14)
        self.head = label("", "soft")
        self.name = name
        self.text = label("", "big", wrap=True)
        box.addWidget(self.head)
        box.addWidget(self.text)
        box.addStretch()
        self.show_status(GREY, "…")

    def show_status(self, color, text):
        self.head.setText(f"<span style='color:{color}'>●</span>&nbsp; {self.name}")
        self.text.setText(text)


class Activity(QWidget):
    """Sounds of the last ten seconds, newest at the right. Filled bars counted as a clap."""

    def __init__(self, accent):
        super().__init__()
        self.accent, self.events, self.level = accent, [], 0
        self.setMinimumHeight(64)

    def add(self, t, counted):
        self.events = [e for e in self.events if t - e[0] < 10 and not (counted and e[0] == t)] + [(t, counted)]
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h, now = self.width(), self.height(), time.monotonic()
        p.setPen(QColor(128, 140, 152, 90))
        p.drawLine(0, h - 6, w, h - 6)
        p.setPen(Qt.NoPen)
        for t, counted in self.events:
            x = w - (now - t) / 10 * w
            tall = (h - 14) * (1 if counted else 0.5)
            p.setBrush(QColor(self.accent) if counted else QColor(140, 152, 164))
            p.drawRoundedRect(int(x) - 4, int(h - 6 - tall), 7, int(tall), 3, 3)


class Thumb(QRunnable):
    class Signals(QObject):
        ready = Signal(str, QImage)

    def __init__(self, path):
        super().__init__()
        self.path, self.signals = path, self.Signals()

    def run(self):
        r = QImageReader(self.path)
        size = r.size()
        if size.isValid():
            r.setScaledSize(size.scaled(230, 140, Qt.KeepAspectRatio))
        self.signals.ready.emit(self.path, r.read())


class Dashboard(QWidget):
    def __init__(self, control):
        super().__init__()
        self.c, self.s, self.has_tray, self.uploader = control, control.s, False, None
        self.setObjectName("root")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setWindowTitle(C.APP_NAME)
        self.setWindowIcon(QIcon(str(C.ICON)))
        self.resize(1040, 720)
        self.setMinimumSize(860, 600)
        self.pages = QStackedWidget()
        side = QWidget(objectName="side")
        side.setFixedWidth(208)
        nav = QVBoxLayout(side)
        nav.setContentsMargins(14, 22, 14, 18)
        nav.setSpacing(4)
        head = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(QIcon(str(C.ICON)).pixmap(30, 30))
        head.addWidget(logo)
        head.addWidget(label(C.APP_NAME, "name"), 1)
        nav.addLayout(head)
        nav.addSpacing(20)
        self.nav = QButtonGroup(self)
        for i, (text, build) in enumerate((("Dashboard", self._overview), ("Calibration", self._calibration),
                                           ("Screenshots", self._history), ("Settings", self._settings))):
            b = QPushButton(text, objectName="nav", checkable=True)
            self.nav.addButton(b, i)
            nav.addWidget(b)
            page = QWidget(objectName="page")
            box = QVBoxLayout(page)
            box.setContentsMargins(30, 26, 30, 26)
            box.setSpacing(16)
            box.addWidget(label(text, "title"))
            build(box)
            area = QScrollArea(widgetResizable=True)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            area.setWidget(page)
            area.viewport().setObjectName("page")
            self.pages.addWidget(area)
        nav.addStretch()
        self.note = label("", "soft", wrap=True)
        nav.addWidget(self.note)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(side)
        row.addWidget(self.pages, 1)
        self.nav.idClicked.connect(self.show_page)
        self.nav.button(0).setChecked(True)
        control.state_changed.connect(self._state)
        control.arduino_status.connect(self._arduino)
        control.camera_status.connect(self._camera)
        control.clap_seen.connect(self._clap)
        control.gesture_seen.connect(self._gesture)
        control.saved.connect(self._saved)
        control.picture.connect(self._picture)
        control.settings_changed.connect(self._setting)
        control.link.level.connect(self._level)
        self.clock = QTimer(self, interval=200)
        self.clock.timeout.connect(self._tick)
        self.clock.start()
        self.hands_at = 0.0
        self.apply_theme()
        self._state(control.state)
        self._arduino(*control.arduino_text)
        self._camera(*control.camera_text)

    # ---- pages
    def _overview(self, box):
        row = QHBoxLayout()
        self.mode = label("", "big")
        row.addWidget(self.mode, 1)
        self.setup = button("Set up Arduino…", self._upload)
        self.setup.hide()
        row.addWidget(self.setup)
        row.addWidget(button("Full screenshot", self.c.take_full))
        row.addWidget(button("Choose an area", self.c.choose_area, main=True))
        box.addLayout(row)
        row = QHBoxLayout()
        row.setSpacing(14)
        f, inner = card("Camera")
        self.live = QLabel("Camera off", alignment=Qt.AlignCenter)
        self.live.setFixedSize(416, 234)
        inner.addWidget(self.live)
        self.live_text = label("", "soft")
        inner.addWidget(self.live_text)
        row.addWidget(f)
        f, inner = card("Latest screenshot")
        self.latest = QLabel("Nothing yet. Clap once for the whole screen, or show a thumbs up to choose an area.")
        self.latest.setAlignment(Qt.AlignCenter)
        self.latest.setWordWrap(True)
        self.latest.setMinimumWidth(170)
        inner.addWidget(self.latest, 1)
        row.addWidget(f, 1)
        box.addLayout(row)
        grid = QGridLayout()
        grid.setSpacing(14)
        self.tiles = {n: Status(n) for n in ("Arduino", "Sound sensor", "Webcam", "Hand tracking")}
        for i, t in enumerate(self.tiles.values()):
            t.setMinimumHeight(84)
            grid.addWidget(t, i // 2, i % 2)
            grid.setColumnStretch(i % 2, 1)
            t.setMinimumWidth(240)
        box.addLayout(grid)
        f, inner = card()
        self.gestures_on = self._check(inner, "Hand gestures", "gestures")
        self.clap_on = self._check(inner, "Clap to capture", "clap")
        inner.addWidget(label("Thumbs up: choose an area.   Clap: whole screen.   Index and little finger, for a second: close CropClap.", "soft", True))
        self._check(inner, "Camera in the corner when this window is closed", "camera_always")
        box.addWidget(f)
        box.addStretch()

    def _calibration(self, box):
        box.addWidget(label("While this page is open, claps and hand signs only show up here. They take no pictures.", "soft", True))
        row = QHBoxLayout()
        row.setSpacing(14)
        f, inner = card("Camera")
        self.view = QLabel("Camera off", alignment=Qt.AlignCenter)
        self.view.setFixedSize(400, 226)
        inner.addWidget(self.view)
        self.seen = label("No hand", "soft")
        inner.addWidget(self.seen)
        inner.addStretch()
        row.addWidget(f)
        f, inner = card("Hand")
        self._slider(inner, "Pinch sensitivity", "pinch_down", 15, 45, 100)
        self._slider(inner, "Cursor speed", "cursor_speed", 0, 100)
        self._slider(inner, "Smoothing", "smoothing", 0, 100)
        self._slider(inner, "Tolerance while holding still", "stability", 8, 60, 1000)
        self._slider(inner, "Hold time to confirm (seconds)", "confirm_seconds", 5, 25, 10)
        inner.addStretch()
        row.addWidget(f, 1)
        box.addLayout(row)
        f, inner = card("Sound sensor")
        self.activity = Activity(self.s["accent"])
        inner.addWidget(self.activity)
        self.sound_text = label("", "soft")
        inner.addWidget(self.sound_text)
        inner.addWidget(label("Turn the small blue screw on the sensor until its second light is just off when it is quiet. "
                              "Then clap about an arm's length away: one tall bar per clap is right. No bar: turn a little towards "
                              "more sensitive. Bars when it is quiet: turn back.", "soft", True))
        self._slider(inner, "Pause after a clap (seconds)", "clap_cooldown", 5, 40, 10)
        self._check(inner, "Ignore long noises such as talking or music (needs the CropClap firmware)", "filter_noise")
        box.addWidget(f)
        f, inner = card("Arduino")
        self.board = label("", "soft", True)
        inner.addWidget(self.board)
        lights = QHBoxLayout()
        self.light_buttons = [button(t, lambda n=n: self._test_light(n)) for n, t in enumerate(("Lights normal", "Red", "Yellow", "Green"))]
        for b in self.light_buttons[1:] + self.light_buttons[:1]:
            lights.addWidget(b)
        lights.addStretch()
        self.upload = button("Upload firmware…", self._upload)
        lights.addWidget(self.upload)
        inner.addLayout(lights)
        box.addWidget(f)

    def _history(self, box):
        row = QHBoxLayout()
        for text, action in (("Open", self._open), ("Copy", self._copy), ("Show in folder", self._reveal), ("Delete", self._delete)):
            row.addWidget(button(text, action))
        row.addStretch()
        row.addWidget(button("Open folder", self.open_folder))
        box.addLayout(row)
        self.gallery = QListWidget(viewMode=QListWidget.IconMode, resizeMode=QListWidget.Adjust, movement=QListWidget.Static)
        self.gallery.setIconSize(QSize(230, 140))
        self.gallery.setGridSize(QSize(256, 190))
        self.gallery.setMinimumHeight(420)
        self.gallery.itemDoubleClicked.connect(lambda _: self._open())
        box.addWidget(self.gallery, 1)
        self.empty = label("No screenshots yet.", "soft")
        box.addWidget(self.empty)

    def _settings(self, box):
        f, inner = card("Screenshots")
        row = QHBoxLayout()
        self.folder = label(str(self.s.output_folder()), "soft", True)
        row.addWidget(self.folder, 1)
        row.addWidget(button("Change…", self._folder))
        inner.addLayout(row)
        screens = [("Monitor with the CropClap window", "app"), ("Main monitor", "primary"), ("Monitor with the mouse", "cursor"), *((x.name(), x.name()) for x in QApplication.screens())]
        self._choice(inner, "Monitor", "capture_on", screens)
        self._check(inner, "Copy to the clipboard", "copy")
        self._check(inner, "Show a small preview after saving", "notify")
        box.addWidget(f)
        f, inner = card("Hands")
        self._choice(inner, "Camera", "camera", [(f"Camera {i + 1}", i) for i in range(5)])
        self._choice(inner, "Confirm the area by", "confirm", [
            ("Holding still or pinching with both hands", "hold+pinch"), ("Holding still", "hold"),
            ("Pinching with both hands", "pinch"), ("Closing both hands to fists", "fists")])
        self._check(inner, "One-hand signs (thumbs up: choose an area or save; excellent sign: undo; three fingers: back here)", "one_hand")
        self._check(inner, "Mirror the camera, so that right is right", "mirror")
        self._check(inner, "Choose tools by resting the finger on them", "dwell")
        box.addWidget(f)
        f, inner = card("Clap")
        self._choice(inner, "Takes a picture after", "clap_mode", [("One clap", "single"), ("Two claps", "double")])
        self.port_box = self._choice(inner, "Arduino port", "port", self._ports())
        self._choice(inner, "Baud rate", "baud", [(str(b), b) for b in (9600, 57600, 115200)])
        self._choice(inner, "Sensor signal", "edge", [("Any change (safe choice)", 0), ("Rises on sound", 1), ("Falls on sound", 2)])
        box.addWidget(f)
        f, inner = card("Drawing")
        self._slider(inner, "Line thickness", "width", 1, 30)
        self._slider(inner, "Opacity (%)", "opacity", 10, 100)
        self._check(inner, "Tidy rough shapes when the pen rests at the end", "shape_recognition")
        self._check(inner, "Show small areas bigger while drawing (the file stays the same size)", "enlarge_small")
        box.addWidget(f)
        f, inner = card("App")
        self._choice(inner, "Look", "theme", [("Dark", "dark"), ("Light", "light")])
        row = QHBoxLayout()
        row.addWidget(label("Accent colour"), 1)
        row.addWidget(button("Choose…", self._accent))
        inner.addLayout(row)
        self._check(inner, "Open in the background, next to the clock", "start_minimized")
        start = QCheckBox("Start with Windows")
        start.setChecked(starts_with_windows())
        start.setEnabled(WINDOWS)
        start.toggled.connect(set_start_with_windows)
        inner.addWidget(start)
        self._check(inner, "Keyboard shortcuts in every program", "hotkeys")
        self._hotkey(inner, "Choose an area", "hotkey_crop")
        self._hotkey(inner, "Full screenshot", "hotkey_full")
        box.addWidget(f)
        box.addStretch()

    # ---- building blocks for settings
    def _check(self, box, text, key):
        w = QCheckBox(text)
        w.setChecked(bool(self.s[key]))
        w.toggled.connect(lambda on: self.c.change(key, on))
        self.c.settings_changed.connect(lambda k: w.setChecked(self.s[key]) if k == key else None)
        if key == "hotkeys":
            w.toggled.connect(lambda _: self.c.settings_changed.emit("hotkey"))
        box.addWidget(w)
        return w

    def _slider(self, box, text, key, low, high, scale=1):
        row, value = QHBoxLayout(), label("", "soft")
        row.addWidget(label(text), 1)
        row.addWidget(value)
        box.addLayout(row)
        w = QSlider(Qt.Horizontal, minimum=low, maximum=high)
        w.setValue(round(self.s[key] * scale))

        def changed(v):
            value.setText(f"{v / scale:g}")
            self.c.change(key, v / scale if scale > 1 else v)
            if key == "pinch_down":             # letting go always needs clearly more distance than pinching
                self.c.change("pinch_up", round(v / scale + 0.17, 2))
        w.valueChanged.connect(changed)
        value.setText(f"{w.value() / scale:g}")
        box.addWidget(w)

    def _choice(self, box, text, key, options):
        row, w = QHBoxLayout(), QComboBox()
        row.addWidget(label(text), 1)
        for name, value in options:
            w.addItem(name, value)
        w.setCurrentIndex(max(w.findData(self.s[key]), 0))
        w.setMinimumWidth(300)
        w.currentIndexChanged.connect(lambda _: w.currentData() is not None and self.c.change(key, w.currentData()))
        w.wheelEvent = lambda e: e.ignore()     # scrolling the page must not change settings
        row.addWidget(w)
        box.addLayout(row)
        return w

    def _hotkey(self, box, text, key):
        row, w = QHBoxLayout(), QLineEdit(self.s[key])
        w.setFixedWidth(300)

        def done():
            if parse_hotkey(w.text()):
                self.c.change(key, w.text().strip())
            else:
                w.setText(self.s[key])
                self.tell("A shortcut looks like Ctrl+Shift+A.")
        w.editingFinished.connect(done)
        row.addWidget(label(text), 1)
        row.addWidget(w)
        box.addLayout(row)

    def _ports(self):
        return [("Find it automatically", "auto"), *((f"{p.device}  {p.description}", p.device) for p in usb_ports())]

    # ---- news from the rest of the app
    def watch(self, tracker):
        tracker.fps.connect(self._fps)

    def _fps(self, n):
        if self.c.camera_text[0] == "on":
            self.tiles["Webcam"].show_status(GREEN, f"{self.c.camera_text[1]}, {n:.0f} fps")

    def _state(self, state):
        self.mode.setText(STATE_TEXT[state])

    def _arduino(self, kind, text):
        color = {"connected": GREEN, "searching": AMBER}.get(kind, RED)
        self.tiles["Arduino"].show_status(color, text)
        ok = kind == "connected"
        self.setup.setVisible("Set up Arduino" in text)
        self.tiles["Sound sensor"].show_status(GREEN if ok else GREY, "Listening" if ok else "Needs the Arduino")
        modern = self.c.link.modern
        self.board.setText(text + ("" if not ok else ". It runs the CropClap firmware." if modern else
                                   ". It runs the older ClapCrop sketch. That works; the CropClap firmware adds the noise filter, "
                                   "the live sensor view and the light test."))
        for b in self.light_buttons:
            b.setEnabled(ok and modern)

    def _camera(self, kind, text):
        self.tiles["Webcam"].show_status({"on": GREEN, "starting": AMBER, "off": GREY}.get(kind, RED), text)
        if kind != "on":
            self.view.setText(text)
            self.live.setText(text)
            self.live_text.setText("")
            self.tiles["Hand tracking"].show_status(GREY, "Off" if kind == "off" else "Waiting for the camera")
            self.seen.setText("")

    def _gesture(self, g):
        now = time.monotonic()
        if now - self.hands_at < 0.12 or not self.isVisible():
            return
        self.hands_at = now
        what = "Pinch" if g.pinching else {"palm": "Open hand", "peace": "Index + middle", "thumb": "Thumbs up", "fist": "Fist",
                                           "joined": "Two fingers together"}.get(g.sign, "")
        text = {0: "No hand in view", 1: "One hand", 2: "Two hands"}[min(g.hands, 2)]
        if g.waiting or g.started == "frame":
            what = "Frame"
        self.tiles["Hand tracking"].show_status(GREEN if g.hands else GREY, text)
        self.seen.setText(text + (f": {what}" if what else ""))
        self.live_text.setText(self.seen.text())

    def _picture(self, image):
        page = self.pages.currentIndex()
        if self.isVisible() and page < 2:
            view = self.view if page else self.live
            view.setPixmap(QPixmap.fromImage(image).scaled(view.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _clap(self, t, counted):
        self.activity.add(t, counted)
        if counted:
            self.tiles["Sound sensor"].show_status(GREEN, "Clap at " + time.strftime("%H:%M:%S"))

    def _level(self, level):
        self.activity.level = level

    def _tick(self):
        if self.pages.currentIndex() != 1 or not self.isVisible():
            return
        self.activity.update()
        sounds, now = self.c.clap.sounds, time.monotonic()
        last = f"{now - sounds[-1]:.1f} s ago" if sounds else "none yet"
        live = f"   Signal now: {'high' if self.activity.level else 'low'}" if self.c.link.modern else ""
        self.sound_text.setText(f"Last sound: {last}   In the last minute: {self.c.clap.per_minute(now)}{live}")

    def _saved(self, path):
        image = QImage(str(path))
        self.latest.setPixmap(QPixmap.fromImage(image).scaled(self.latest.width(), 230, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        if self.pages.currentIndex() == 2:
            self.load_history()

    def _setting(self, key):
        if key in ("theme", "accent"):
            self.apply_theme()

    def tell(self, text):
        self.note.setText(text)
        QTimer.singleShot(9000, self, lambda: self.note.setText("") if self.note.text() == text else None)

    def apply_theme(self):
        self.setStyleSheet(style(self.s["theme"] == "dark", self.s["accent"]))
        self.activity.accent = self.s["accent"]

    # ---- pages and window
    def show_page(self, i):
        self.pages.setCurrentIndex(i)
        self.nav.button(i).setChecked(True)
        self._attention()
        if i == 2:
            self.load_history()
        if i == 3:
            self.port_box.blockSignals(True)
            self.port_box.clear()
            for name, value in self._ports():
                self.port_box.addItem(name, value)
            self.port_box.setCurrentIndex(max(self.port_box.findData(self.s["port"]), 0))
            self.port_box.blockSignals(False)

    def _attention(self):
        """The camera picture and calibration run only while their page can really be seen."""
        seen, page = self.isVisible() and not self.isMinimized(), self.pages.currentIndex()
        self.c.preview(seen and page < 2)
        self.c.calibrate(seen and page == 1)

    def changeEvent(self, e):
        super().changeEvent(e)
        if hasattr(self, "hands_at"):
            self._attention()

    def showEvent(self, e):
        super().showEvent(e)
        self._attention()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._attention()

    def bring(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()
        to_front(self)

    def closeEvent(self, e):
        """Closing only hides the window. Quit is in the menu next to the clock."""
        if not self.has_tray:
            self.leave()
            return
        e.ignore()
        self.hide()

    def leave(self):
        """Really ends the app. quit() would first ask this window, which only hides itself (see closeEvent)."""
        QApplication.exit(0)

    # ---- actions
    def _test_light(self, n):
        self.c.link.send(f"t{n}\n")

    def _upload(self):
        port = self.c.link.port or next((p.device for p in usb_ports()), None)
        if not port:
            self.tell("No Arduino found. Plug in its USB cable.")
            return
        info = next((f"{p.description}" for p in usb_ports() if p.device == port), "")
        text = (f"This replaces the sketch on:\n\n{port}   {info}\n\nOnly go on if this is your Uno R3. "
                "The sketch that is on it now cannot be read back, so keep its source file if you still need it.")
        if QMessageBox.question(self, "Upload firmware", text, QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) != QMessageBox.Yes:
            return
        self.upload.setEnabled(False)
        self.setup.hide()
        self.board.setText("Uploading… Do not unplug the USB cable.")
        self.tiles["Arduino"].show_status(AMBER, "Uploading… Do not unplug it.")
        self.c.link.paused = True
        self.uploader = Uploader(port)
        self.uploader.done.connect(self._uploaded)
        QTimer.singleShot(1200, self.uploader.start)        # the port must be free first

    def _uploaded(self, ok, text):
        self.upload.setEnabled(True)
        self.c.link.paused = False
        self.board.setText(text)
        self.c.link.last_text = None        # say again what is connected now
        self.tiles["Arduino"].show_status(GREEN if ok else RED, "Uploaded. Connecting…" if ok else "Upload failed")
        if not ok:
            self.setup.show()
            QMessageBox.warning(self, "Upload failed", text)

    def _folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Where should screenshots go?", str(self.s.output_folder()))
        if folder:
            self.c.change("folder", folder)
            self.folder.setText(folder)

    def _accent(self):
        c = QColorDialog.getColor(QColor(self.s["accent"]), self, "Accent colour")
        if c.isValid():
            self.c.change("accent", c.name())

    def open_folder(self):
        folder = Path(self.s.output_folder())
        folder.mkdir(parents=True, exist_ok=True)
        reveal(folder)

    def load_history(self):
        self.gallery.clear()
        self.items, self.jobs = {}, []          # the jobs must live until their pictures arrive
        files = sorted(Path(self.s.output_folder()).glob(f"{C.APP_NAME}_*.png"), key=lambda f: f.stat().st_mtime, reverse=True)[:80]
        self.empty.setVisible(not files)
        blank = QPixmap(230, 140)
        blank.fill(QColor(128, 140, 152, 40))
        for f in files:
            _, kind, day, clock = f.stem.split("_", 3) if f.stem.count("_") >= 3 else ("", "", f.stem, "")
            item = QListWidgetItem(QIcon(blank), f"{day}  {clock[:5].replace('-', ':')}  {kind}")
            item.setData(Qt.UserRole, str(f))
            self.gallery.addItem(item)
            self.items[str(f)] = item
            job = Thumb(str(f))
            job.setAutoDelete(False)
            self.jobs.append(job)
            job.signals.ready.connect(self._thumb)
            QThreadPool.globalInstance().start(job)

    def _thumb(self, path, image):
        if path in self.items and not image.isNull():
            self.items[path].setIcon(QIcon(QPixmap.fromImage(image)))

    def _chosen(self):
        item = self.gallery.currentItem()
        if item is None:
            self.tell("Choose a screenshot first.")
            return None
        return Path(item.data(Qt.UserRole))

    def _open(self):
        if f := self._chosen():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(f)))

    def _copy(self):
        if f := self._chosen():
            QApplication.clipboard().setImage(QImage(str(f)))
            self.tell("Copied.")

    def _reveal(self):
        if f := self._chosen():
            reveal(f)

    def _delete(self):
        if (f := self._chosen()) and QMessageBox.question(
                self, "Delete", f"Move {f.name} to the recycle bin?") == QMessageBox.Yes:
            if not QFile.moveToTrash(str(f)):
                self.tell("The file could not be deleted.")
            self.load_history()
