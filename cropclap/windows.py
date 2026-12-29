"""The few things that only exist on Windows: shortcuts that work everywhere, and starting with Windows."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QAbstractNativeEventFilter, QSettings

from . import config as C
from .config import log

WINDOWS = sys.platform == "win32"
MODIFIERS = {"alt": 1, "ctrl": 2, "shift": 4, "win": 8}
RUN = r"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run"


def parse_hotkey(text):
    """'Ctrl+Shift+A' -> (modifier bits, key code), or None."""
    *mods, key = [x.strip().lower() for x in text.split("+")]
    if not mods or any(m not in MODIFIERS for m in mods):
        return None
    if len(key) == 1 and key.isascii() and key.isalnum():
        code = ord(key.upper())
    elif key[:1] == "f" and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        code = 0x6F + int(key[1:])
    else:
        return None
    return sum(MODIFIERS[m] for m in set(mods)), code


class Hotkeys(QAbstractNativeEventFilter):
    def __init__(self, app):
        super().__init__()
        self.actions = {}
        if WINDOWS:
            app.installNativeEventFilter(self)

    def set(self, wanted):
        """wanted: list of (text, action). Returns the ones that another program already uses."""
        if not WINDOWS:
            return []
        import ctypes
        user32 = ctypes.windll.user32
        for number in self.actions:
            user32.UnregisterHotKey(None, number)
        self.actions, failed = {}, []
        for number, (text, action) in enumerate(wanted, 1):
            parsed = parse_hotkey(text)
            if parsed and user32.RegisterHotKey(None, number, parsed[0] | 0x4000, parsed[1]):    # 0x4000: no repeat
                self.actions[number] = action
            else:
                failed.append(text)
        return failed

    def nativeEventFilter(self, kind, message):
        if self.actions and kind == b"windows_generic_MSG":
            from ctypes import wintypes
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x0312 and msg.wParam in self.actions:
                self.actions[msg.wParam]()
        return False, 0


def to_front(window):
    """Windows lets no program in the background take the focus, but a window may still be put on top."""
    if WINDOWS:
        import ctypes
        place = ctypes.windll.user32.SetWindowPos
        place.argtypes = [ctypes.c_void_p, ctypes.c_void_p, *[ctypes.c_int] * 4, ctypes.c_uint]
        for layer in (-1, -2):      # above everything, and then normal again: it stays in front
            place(int(window.winId()), layer, 0, 0, 0, 0, 0x0043)       # keep size and place, and show it


def start_command():
    if C.FROZEN:
        return f'"{sys.executable}" --tray'
    python = Path(sys.executable).with_name("pythonw.exe")
    return f'"{python}" "{C.BUNDLE / "main.py"}" --tray'


def starts_with_windows():
    return WINDOWS and bool(QSettings(RUN, QSettings.NativeFormat).value(C.APP_NAME))


def set_start_with_windows(on):
    if WINDOWS:
        run = QSettings(RUN, QSettings.NativeFormat)
        run.setValue(C.APP_NAME, start_command()) if on else run.remove(C.APP_NAME)
        log.info("Start with Windows: %s", on)
