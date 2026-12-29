"""Webcam and hand tracking on their own thread, so the windows never wait for the camera."""
from __future__ import annotations

import hashlib
import os
import sys
import time

os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")     # otherwise some webcams open slowly

import cv2
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

from . import config as C
from .config import log
from .gestures import GestureEngine, active_area, describe, without_doubles

BONES = [(0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8), (5, 9), (9, 10), (10, 11), (11, 12),
         (9, 13), (13, 14), (14, 15), (15, 16), (13, 17), (17, 18), (18, 19), (19, 20), (0, 17)]


class HandDetector:
    def __init__(self):
        from mediapipe.tasks.python import BaseOptions, vision      # slow to load, so only when needed
        data = C.MODEL_PATH.read_bytes()
        if hashlib.sha256(data).hexdigest() != C.MODEL_SHA256:
            raise RuntimeError("The hand model file is damaged. Copy the models folder again.")
        import mediapipe as mp
        self.mp, self.last_ms = mp, -1
        # Bytes instead of a path avoid trouble with special characters in folder names.
        self.landmarker = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_buffer=data), running_mode=vision.RunningMode.VIDEO, num_hands=2,
            min_hand_detection_confidence=0.6, min_hand_presence_confidence=0.6, min_tracking_confidence=0.6))

    def detect(self, rgb, t):
        self.last_ms = max(int(t * 1000), self.last_ms + 1)     # timestamps must always increase
        image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb)
        found = self.landmarker.detect_for_video(image, self.last_ms)
        hands = [[(p.x, p.y) for p in hand] for hand in found.hand_landmarks]
        return without_doubles(hands, rgb.shape[1] / rgb.shape[0])

    def close(self):
        self.landmarker.close()


def draw_hands(rgb, hands, sensitivity, pinch_down, drawing=False):
    """Shows what the computer sees: 21 points on each hand and the sign it reads from them."""
    h, w = rgb.shape[:2]
    left, top, right, bottom = active_area("palm" if drawing else "point", sensitivity)
    cv2.rectangle(rgb, (int(left * w), int(top * h)), (int(right * w), int(bottom * h)), (120, 132, 150), 1, cv2.LINE_AA)
    for hand in hands:
        pts = [(int(x * w), int(y * h)) for x, y in hand]
        for a, b in BONES:
            cv2.line(rgb, pts[a], pts[b], (235, 240, 245), 2, cv2.LINE_AA)
        for i, q in enumerate(pts):
            tip = i in (4, 8)
            cv2.circle(rgb, q, 8 if tip else 4, (45, 212, 191) if tip else (255, 190, 60), -1, cv2.LINE_AA)
        text = describe([(x * w / h, y) for x, y in hand], pinch_down, drawing)
        (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.7, 2)
        x = min(max(min(a for a, _ in pts), 6), max(w - tw - 14, 6))
        y = min(max(min(b for _, b in pts) - 16, th + 12), h - 12)
        cv2.rectangle(rgb, (x - 6, y - th - 7), (x + tw + 6, y + 8), (16, 20, 26), -1)
        cv2.putText(rgb, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (45, 212, 191), 2, cv2.LINE_AA)


class Tracker(QThread):
    updated = Signal(object)            # Gesture, for every camera picture
    picture = Signal(QImage)            # only while a preview is visible
    status = Signal(str, str)           # 'on', 'off', 'starting' or 'error', and a text
    fps = Signal(float)

    def __init__(self, settings):
        super().__init__()
        self.s, self.engine = settings, GestureEngine(settings)
        self.preview = False

    def stop(self):
        self.requestInterruption()
        self.wait(5000)

    def _open(self):
        backends = [cv2.CAP_DSHOW, cv2.CAP_MSMF] if sys.platform == "win32" else [cv2.CAP_ANY]
        sizes = [(self.s["camera_width"], self.s["camera_height"]), (640, 480)]
        for backend in backends:
            for width, height in sizes:
                cap = cv2.VideoCapture(int(self.s["camera"]), backend)
                if cap.isOpened():
                    # MJPG first: many webcams only reach 30 pictures a second at 720p with it.
                    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
                    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
                    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
                    cap.set(cv2.CAP_PROP_FPS, 30)
                    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                    if cap.read()[0]:
                        return cap
                cap.release()
        return None

    def run(self):
        detector = None
        try:
            self.status.emit("starting", "Starting the camera…")
            detector = HandDetector()
            while not self.isInterruptionRequested():
                cap = self._open()
                if cap is None:
                    self.status.emit("error", "The camera did not open. Close other apps that use it, or check "
                                              "Windows Settings > Privacy > Camera. Trying again.")
                    self._nap(3)
                    continue
                try:
                    self._watch(cap, detector)
                finally:
                    cap.release()
        except Exception as e:
            log.exception("Hand tracking stopped")
            self.status.emit("error", f"Hand tracking stopped: {e}")
            return
        finally:
            if detector:
                detector.close()
        self.status.emit("off", "Camera off")

    def _nap(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not self.isInterruptionRequested():
            time.sleep(0.05)

    def _watch(self, cap, detector):
        """Reads pictures until the camera is stopped or unplugged."""
        misses, count, since = 0, 0, time.monotonic()
        last_hand, last_look = since, 0.0
        self.status.emit("on", f"{int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))} × {int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))}")
        while not self.isInterruptionRequested():
            ok, frame = cap.read()
            t = time.monotonic()
            if not ok:
                misses += 1
                if misses > 30:
                    self.status.emit("error", "The camera stopped. Waiting for it to come back.")
                    self.updated.emit(self.engine.update([], 1.6, t))
                    self._nap(1.5)
                    return
                time.sleep(0.03)
                continue
            misses, count = 0, count + 1
            if t - since >= 1:
                self.fps.emit(count / (t - since))
                count, since = 0, t
            # Nobody has raised a hand for a while: look only ten times a second to save power.
            if self.engine.mode == "idle" and t - last_hand > 5 and t - last_look < 0.1 and not self.preview:
                continue
            last_look = t
            if frame.shape[1] > 640:        # the model works on a small picture anyway
                frame = cv2.resize(frame, (640, round(frame.shape[0] * 640 / frame.shape[1])), interpolation=cv2.INTER_AREA)
            rgb = cv2.cvtColor(cv2.flip(frame, 1) if self.s["mirror"] else frame, cv2.COLOR_BGR2RGB)
            hands = [] if self.engine.mode == "off" and not self.preview else detector.detect(rgb, t)
            if hands:
                last_hand = t
            h, w = rgb.shape[:2]
            self.updated.emit(self.engine.update(hands, w / h, t))
            if self.preview:
                draw_hands(rgb, hands, self.s["cursor_speed"], self.s["pinch_down"], self.engine.mode == "draw")
                self.picture.emit(QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy())
