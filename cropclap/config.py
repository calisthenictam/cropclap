"""The name, the fixed facts and every setting. Change APP_NAME to rename the whole app."""
from __future__ import annotations

import json
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

APP_NAME = "CropClap"
VERSION = "1.0"

FROZEN = getattr(sys, "frozen", False)
BUNDLE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))     # read-only files
HOME = Path.home() / "AppData" / "Local" / APP_NAME if FROZEN else BUNDLE           # settings and logs

MODEL_PATH = BUNDLE / "models" / "hand_landmarker.task"
MODEL_SHA256 = "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"
FIRMWARE_HEX = BUNDLE / "firmware" / "CropClapUno.hex"
ICON = BUNDLE / "assets" / "cropclap.ico"

COLORS = ["#ff3b48", "#2fd36b", "#2f86ff", "#ffd12e", "#ff8a1f", "#a855f7", "#ffffff", "#101216"]

DEFAULTS = {
    # screenshots
    "folder": "", "capture_on": "app", "copy": True, "notify": True,
    # camera
    "camera": 0, "gestures": True, "mirror": True, "camera_always": True, "camera_spot": "16,16", "camera_width": 1280, "camera_height": 720,
    # gestures. Distances are shares of the hand size, so they work near and far.
    "pinch_down": 0.25, "pinch_up": 0.42,
    "cursor_speed": 35,             # 0..100: lower is slower and finer
    "smoothing": 50,                # 0..100: higher is steadier, lower is quicker
    "stability": 0.022,             # how still the frame must be held, as a share of the screen
    "activate_seconds": 0.25, "confirm_seconds": 1.0, "lost_seconds": 0.4,
    "confirm": "hold+pinch",        # hold, pinch, hold+pinch or fists
    "one_hand": True,               # thumbs up or index + middle = choose an area
    "dwell": False, "dwell_seconds": 0.8,
    # clap
    "clap": True, "clap_mode": "single", "clap_cooldown": 1.2, "filter_noise": True, "edge": 0,
    "port": "auto", "baud": 115200,
    # drawing
    "color": COLORS[0], "width": 5, "opacity": 100, "shape_recognition": True, "enlarge_small": False,
    # app
    "theme": "dark", "accent": "#2dd4bf", "start_minimized": False,
    "hotkey_crop": "Ctrl+Shift+A", "hotkey_full": "Ctrl+Shift+S", "hotkeys": True,
}


class Settings:
    """Reads and writes config/settings.json. Unknown or broken values fall back to the default."""

    def __init__(self, path=None):
        self.path = Path(path) if path else HOME / "config" / "settings.json"
        self.data = dict(DEFAULTS)
        try:
            saved = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            saved = {}
        for key, value in (saved.items() if isinstance(saved, dict) else ()):
            default = DEFAULTS.get(key)
            number = isinstance(default, (int, float)) and not isinstance(default, bool)
            if key in DEFAULTS and (type(value) is type(default) or number and type(value) in (int, float)):
                self.data[key] = value

    def __getitem__(self, key):
        return self.data[key]

    def __setitem__(self, key, value):
        if key not in DEFAULTS:
            raise KeyError(key)
        if self.data[key] != value:
            self.data[key] = value
            self.save()

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            part = self.path.with_suffix(".tmp")
            part.write_text(json.dumps(self.data, indent=2), "utf-8")
            part.replace(self.path)
        except OSError as e:
            log.warning("Settings could not be saved: %s", e)

    def output_folder(self) -> Path:
        if self.data["folder"]:
            return Path(self.data["folder"])
        from PySide6.QtCore import QStandardPaths
        return Path(QStandardPaths.writableLocation(QStandardPaths.PicturesLocation)) / APP_NAME


log = logging.getLogger("cropclap")


def start_logging():
    log.setLevel(logging.INFO)
    try:
        (HOME / "logs").mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(HOME / "logs" / "cropclap.log", maxBytes=500_000, backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(handler)
    except OSError:
        pass
    sys.excepthook = lambda kind, e, tb: log.error("Unexpected error", exc_info=(kind, e, tb))
