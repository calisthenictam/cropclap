"""Connects the parts: camera, Arduino, states, windows and saving."""
from __future__ import annotations

import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QLockFile, QObject, QRunnable, QThreadPool, QTimer, Signal
from PySide6.QtGui import QAction, QCursor, QIcon, QImage
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from . import config as C
from .arduino import ArduinoLink
from .clap import ClapDetector
from .config import Settings, log, start_logging
from .camera_window import CameraWindow, camera_place
from .overlay import PINCH_TOOLS, Overlay
from .popup import Flash, SavedPopup, reveal
from .states import CHOOSING, EDITING, S, StateMachine
from .windows import Hotkeys

HIDE_MS = 130           # time Windows needs to really remove our windows from the screen
REST = 0.8              # seconds after a shot in which gestures start nothing


class SaveJob(QRunnable):
    """Writes the PNG away from the window thread, because a big screen takes a moment."""

    class Signals(QObject):
        done = Signal(bool, object, str)

    def __init__(self, image, path):
        super().__init__()
        self.image, self.path, self.signals = image, path, self.Signals()

    def run(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if not self.image.save(str(self.path), "PNG"):
                raise OSError(f"The picture could not be written to {self.path.parent}")
            self.signals.done.emit(True, self.path, "")
        except OSError as e:
            self.signals.done.emit(False, self.path, str(e))


def file_name(kind, now=None):
    now = now or datetime.now()
    return f"{C.APP_NAME}_{kind}_{now:%Y-%m-%d_%H-%M-%S}-{now.microsecond // 1000:03d}.png"


class Controller(QObject):
    state_changed = Signal(object)
    saved = Signal(object)
    arduino_status = Signal(str, str)
    camera_status = Signal(str, str)
    clap_seen = Signal(float, bool)     # time, and whether it counted
    gesture_seen = Signal(object)
    picture = Signal(QImage)            # the camera picture with the hands drawn in
    settings_changed = Signal(str)

    def __init__(self, settings, link=None, tracker_type=None):
        super().__init__()
        self.s = settings
        self.machine = StateMachine(self._changed)
        self.clap = ClapDetector(settings)
        self.overlay = self.popup = self.flash = self.tracker = self.dashboard = None
        self.tracker_type, self.rest_until = tracker_type, 0.0
        self.camera_text, self.arduino_text = ("off", "Camera off"), ("searching", "Looking for the Arduino…")
        self.previewing = False      # does the main window show the camera?
        self.mirror = CameraWindow(self)
        self.picture.connect(self._to_overlay)
        self.link = link or ArduinoLink(settings)
        self.link.status.connect(self._arduino)
        self.link.sound.connect(self._sound)
        self.link.burst.connect(self._burst)
        self.link.button.connect(self._button)

    def start(self):
        self.link.start()
        if self.s["gestures"]:
            self.start_camera()
        self.machine.go(S.STANDBY)

    def quit(self):
        self.stop_camera()
        self.mirror.close()
        self.link.stop()
        QThreadPool.globalInstance().waitForDone(5000)

    # ---- states
    @property
    def state(self):
        return self.machine.state

    def _changed(self, old, new):
        self.link.set_light(self.machine.light)
        self._engine_mode()
        self.state_changed.emit(new)

    def _engine_mode(self):
        if self.tracker:
            self.tracker.engine.mode = {
                S.STANDBY: "idle", S.GESTURE_DETECTED: "idle", S.CROPPING: "crop", S.CROP_LOCKING: "crop",
                S.CROP_LOCKED: "draw", S.ANNOTATING: "draw", S.CALIBRATING: "test"}.get(self.state, "off")

    def calibrate(self, on):
        if on:
            self.machine.go(S.CALIBRATING)
        elif self.state == S.CALIBRATING:
            self.machine.go(S.STANDBY)
        self.link.send("m1\n" if on else "m0\n")
        if not on:
            self.link.send("t0\n")

    # ---- camera
    def start_camera(self):
        if self.tracker:
            return
        if self.tracker_type is None:
            from .tracker import Tracker        # loads OpenCV only when it is needed
            self.tracker_type = Tracker
        self.tracker = self.tracker_type(self.s)
        self.tracker.picture.connect(self.picture)
        self.tracker.updated.connect(self._gesture)
        self.tracker.status.connect(self._camera)
        if self.dashboard:
            self.dashboard.watch(self.tracker)
        self._engine_mode()
        self.show_camera()
        self.tracker.start()

    def stop_camera(self):
        if self.tracker:
            t, self.tracker = self.tracker, None
            t.updated.disconnect(self._gesture)
            t.stop()
            self._camera("off", "Camera off")
            self.show_camera()

    def preview(self, on):
        """The main window says whether it shows the camera right now."""
        self.previewing = on
        self.show_camera()

    def show_camera(self):
        """You are in the corner all the time: painted on the layer while choosing and drawing, and in the small
        window at exactly the same place before and after. While the main window is open, you are in there."""
        small = bool(self.tracker) and self.s["camera_always"] and not self.previewing and not self.overlay
        self.mirror.setVisible(small)
        if self.tracker:
            self.tracker.preview = small or self.previewing or bool(self.overlay)

    def _to_overlay(self, image):
        if self.overlay:
            self.overlay.show_camera(image)

    def _camera(self, kind, text):
        self.camera_text = kind, text
        log.info("Camera: %s", text)
        self.camera_status.emit(kind, text)

    def change(self, key, value):
        """Every setting is changed here, so the right part hears about it."""
        if self.s[key] == value:
            return
        self.s[key] = value
        if key == "gestures":
            self.start_camera() if value else self.stop_camera()
        elif key == "camera" and self.tracker:
            self.stop_camera()
            self.start_camera()
        elif key == "camera_always":
            self.show_camera()
        elif key in ("clap_mode", "edge"):
            self.link.apply_settings()
        self.settings_changed.emit(key)

    def go_back(self):
        """Three fingers: one step back.
        Keyboard -> drawing -> the captured part without drawings -> choosing the area -> main window."""
        if self.state in EDITING:
            if self.overlay.typing:
                self.overlay.finish()
            elif self.overlay.history.marks:
                self.overlay.start_over()
            else:
                self._again()
            return
        self.cancel()
        self._rest()
        if self.dashboard:
            self.dashboard.bring()

    def _gesture(self, g):
        self.gesture_seen.emit(g)
        if g.fired == "three" and self.state in CHOOSING | EDITING | {S.STANDBY, S.GESTURE_DETECTED}:
            self.go_back()
            return
        if g.fired == "rock" and self.state in (S.STANDBY, S.GESTURE_DETECTED) and self.dashboard \
                and self.dashboard.isVisible() and not self.dashboard.isMinimized():
            log.info("Closed by hand sign")
            self.dashboard.leave()              # only from the main window, so it cannot happen by accident
            return
        if self.state in CHOOSING | EDITING and self.overlay:
            self.overlay.on_gesture(g)
            if self.tracker:
                self.tracker.engine.pinch_draws = self.overlay.tool in PINCH_TOOLS
                self.tracker.engine.can_grab = self.overlay.on_text is not None
            if g.locked and self.state in CHOOSING:
                self.lock()
        elif self.state in (S.STANDBY, S.GESTURE_DETECTED) and time.monotonic() > self.rest_until:
            if g.started:
                self.choose_area()
            elif g.waiting != (self.state == S.GESTURE_DETECTED):
                self.machine.go(S.GESTURE_DETECTED if g.waiting else S.STANDBY)

    # ---- Arduino
    def _arduino(self, kind, text):
        self.arduino_text = kind, text
        self.arduino_status.emit(kind, text)

    def _sound(self, t, knows_length):
        clap = self.clap.on_sound(t, knows_length)
        self.clap_seen.emit(t, clap is not None)
        self._clapped(clap)

    def _burst(self, edges, ms):
        clap = self.clap.on_burst(ms)
        log.info("Sound: %d ms, %d changes, %s, state %s", ms, edges, "clap" if clap is not None else "ignored", self.state.name)
        if clap is not None:
            self.clap_seen.emit(clap, True)
        self._clapped(clap)

    def _clapped(self, t):
        if t is None or not self.s["clap"]:
            return
        what = self.machine.on_clap()
        if what == "full":
            self.take_full()
        elif what == "crop":
            self.take_crop(t)

    def _button(self):
        """The optional push button: choose an area, or cancel."""
        if self.state in CHOOSING | EDITING:
            self.cancel()
        else:
            self.choose_area()

    # ---- screenshots
    def screen(self):
        """The monitor to capture. Normally the one where the CropClap window is, even while it is minimized."""
        want = self.s["capture_on"]
        if want == "app" and self.dashboard:
            return self.dashboard.screen()
        if want == "cursor":
            return QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        return next((x for x in QApplication.screens() if x.name() == want), QApplication.primaryScreen())

    def grab(self, screen) -> QImage:
        image = screen.grabWindow(0).toImage()
        if image.isNull():
            raise OSError("Windows did not give a picture of the screen.")
        image.setDevicePixelRatio(1)
        return image

    def _without_us(self, then):
        """Takes our own windows off the screen, runs then(), and brings them back."""
        if self.popup:
            self.popup.close()
        ours = [w for w in (self.dashboard, self.overlay, self.mirror) if w and w.isVisible() and not w.isMinimized()]
        for w in ours:
            w.setWindowOpacity(0)

        def go():
            try:
                then()
            except OSError as e:
                self._failed(str(e))
            finally:
                for w in (self.dashboard, self.overlay, self.mirror):
                    if w:
                        w.setWindowOpacity(1)
        QTimer.singleShot(HIDE_MS if ours or self.popup else 0, self, go)

    def take_full(self):
        if not self.machine.go(S.CAPTURING):
            return
        screen = self.screen()
        self._without_us(lambda: self._save(self.grab(screen), "Full", screen))

    def choose_area(self):
        if not self.machine.go(S.CROPPING):
            return
        if self.popup:
            self.popup.close()
        self.target = self.screen()
        self.locking = False
        o = self.overlay = Overlay(self.s, self.target)
        o.camera, o.camera_box = self.mirror.image, camera_place(self.s, self.target)
        o.lock_wanted.connect(self.lock)
        o.save_wanted.connect(self.take_crop)
        o.cancel_wanted.connect(self.cancel)
        o.recrop_wanted.connect(self._again)
        o.copy_wanted.connect(self._copy)
        o.marked.connect(lambda: self.machine.go(S.ANNOTATING))
        o.adjusting.connect(lambda on: self.machine.go(S.CROP_LOCKING if on else S.CROPPING))
        if self.dashboard and self.dashboard.isVisible() and not self.dashboard.isMinimized():
            self.dashboard.showMinimized()          # it would only cover what should be captured
        o.show()
        o.raise_()
        o.activateWindow()
        self.show_camera()

    def lock(self):
        """Freezes the chosen pixels. From here on moving hands cannot change the area any more."""
        if self.state not in CHOOSING or self.locking or not self.overlay.box:
            return
        self.locking, box, o = True, self.overlay.box, self.overlay
        if self.tracker:
            self.tracker.engine.middle = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2

        def freeze():
            if self.overlay is o and self.state in CHOOSING:
                o.edit(self.grab(self.target), box)
                self.machine.go(S.CROP_LOCKED)
            self.locking = False
        if self.tracker:
            self.tracker.engine.mode = "off"        # until the editor is there
        self._without_us(freeze)

    def _again(self):
        if self.state in EDITING and self.machine.go(S.CROPPING):
            self.overlay.choose()

    def _copy(self):
        self.overlay.finish()
        QApplication.clipboard().setImage(self.overlay.result())
        self.overlay.say("Copied")

    def cancel(self):
        if self.state in CHOOSING | EDITING:
            self._close_overlay()
            self._rest()
            self.machine.go(S.STANDBY)

    def take_crop(self, clap_time=None):
        if self.state not in EDITING:
            return
        self.overlay.finish(clap_time)
        self.before_save = self.state
        if self.machine.go(S.CAPTURING):
            self._save(self.overlay.result(), "Crop", self.target)

    def _save(self, image, kind, screen):
        self.machine.go(S.SAVING)
        path = Path(self.s.output_folder()) / file_name(kind)
        self.job, self.job_screen = SaveJob(image, path), screen
        self.job.setAutoDelete(False)
        self.job.signals.done.connect(self._written)
        QThreadPool.globalInstance().start(self.job)

    def _written(self, ok, path, why):
        job, self.job = self.job, None
        self._saved(job.image, path, self.job_screen) if ok else self._failed(why)

    def _saved(self, image, path, screen):
        log.info("Saved %s (%d x %d)", path, image.width(), image.height())
        self._close_overlay()
        if self.s["copy"]:
            QApplication.clipboard().setImage(image)
        self.machine.go(S.SUCCESS)
        self.flash = Flash(screen)
        self.flash.destroyed.connect(lambda _=None, w=self.flash: setattr(self, "flash", None) if self.flash is w else None)
        if self.s["notify"]:
            self.popup = SavedPopup(image, path, screen, "Saved and copied" if self.s["copy"] else "Saved")
            self.popup.copy_wanted.connect(lambda p: QApplication.clipboard().setImage(QImage(str(p))))
            # Only forget this one: the one before may be cleaned up later than the new one appears.
            self.popup.destroyed.connect(lambda _=None, w=self.popup: setattr(self, "popup", None) if self.popup is w else None)
            self.popup.show()
        self._rest()
        self.saved.emit(path)
        QTimer.singleShot(700, self, lambda: self.machine.go(S.STANDBY))     # as long as the green light

    def _failed(self, why):
        log.error("Not saved: %s", why)
        crop = self.overlay is not None and self.overlay.editing
        self.machine.go(S.ERROR)
        if crop:                                    # nothing is lost: the editor stays open
            self.overlay.say(f"Not saved. {why}")
            self.machine.go(self.before_save)
            return
        self._close_overlay()
        self.machine.go(S.STANDBY)
        if self.dashboard:
            self.dashboard.tell(f"Not saved. {why}")

    def _rest(self):
        self.rest_until = time.monotonic() + REST

    def _close_overlay(self):
        if self.overlay:
            o, self.overlay = self.overlay, None
            o.timer.stop()
            self.show_camera()          # first, so that you do not disappear for a moment
            o.close()


class Tray(QSystemTrayIcon):
    def __init__(self, control, dashboard):
        super().__init__(QIcon(str(C.ICON)))
        self.setToolTip(C.APP_NAME)
        self.menu = menu = QMenu()

        def add(text, action, checked=None):
            a = QAction(text, menu)
            if checked is not None:
                a.setCheckable(True)
                a.setChecked(checked)
                a.toggled.connect(action)
            else:
                a.triggered.connect(lambda: action())
            menu.addAction(a)
            return a
        add("Open dashboard", dashboard.bring)
        add("Choose an area", control.choose_area)
        add("Take full screenshot", lambda: QTimer.singleShot(250, control.take_full))      # let the menu close first
        menu.addSeparator()
        self.gestures = add("Hand gestures", lambda on: control.change("gestures", on), control.s["gestures"])
        self.camera = add("Camera in the corner", lambda on: control.change("camera_always", on), control.s["camera_always"])
        self.clap = add("Clap to capture", lambda on: control.change("clap", on), control.s["clap"])
        menu.addSeparator()
        add("Open screenshot folder", dashboard.open_folder)
        add("Quit", dashboard.leave)
        self.setContextMenu(menu)
        control.settings_changed.connect(lambda _: (self.gestures.setChecked(control.s["gestures"]), self.clap.setChecked(control.s["clap"]),
                                                     self.camera.setChecked(control.s["camera_always"])))
        self.activated.connect(lambda why: dashboard.bring() if why in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) else None)


def run():
    from .dashboard import Dashboard
    start_logging()
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(C.APP_NAME)      # own icon in the taskbar
    app = QApplication(sys.argv[:1])
    app.setApplicationName(C.APP_NAME)
    app.setWindowIcon(QIcon(str(C.ICON)))
    app.setQuitOnLastWindowClosed(False)
    lock = QLockFile(str(Path(tempfile.gettempdir()) / f"{C.APP_NAME}.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        QMessageBox.information(None, C.APP_NAME, f"{C.APP_NAME} is already running. Its icon is next to the clock.")
        return
    settings = Settings()
    control = Controller(settings)
    window = control.dashboard = Dashboard(control)
    tray = Tray(control, window)
    tray.show()
    window.has_tray = QSystemTrayIcon.isSystemTrayAvailable()
    keys = Hotkeys(app)

    def set_keys(key=""):
        if key == "" or key.startswith("hotkey"):
            wanted = [(settings["hotkey_crop"], control.choose_area), (settings["hotkey_full"], control.take_full)]
            failed = keys.set(wanted if settings["hotkeys"] else [])
            if failed:
                window.tell("These shortcuts are used by another program or not valid: " + ", ".join(failed))
    control.settings_changed.connect(set_keys)
    set_keys()
    if not (settings["start_minimized"] or "--tray" in sys.argv) or not window.has_tray:
        window.show()
    control.start()
    app.aboutToQuit.connect(control.quit)
    code = app.exec()
    tray.hide()
    sys.exit(code)
