"""Finds the Uno, listens to the sound sensor and sets the lights. Runs on its own thread.

Works with the CropClap sketch and also with the older ClapCrop sketch, so nothing has to be uploaded.
"""
from __future__ import annotations

import queue
import subprocess
import sys
import time
from pathlib import Path

import serial
from PySide6.QtCore import QThread, Signal
from serial.tools import list_ports

from . import config as C
from .config import log

HELLO, VERSION = "CLAPCROP1", "CROPCLAP"
KNOWN_USB = {0x2341, 0x2A03, 0x1A86, 0x0403, 0x10C4}     # Arduino and the usual USB chips of copies
UNO = {(0x2341, 0x0043), (0x2341, 0x0001), (0x2A03, 0x0043), (0x2341, 0x0243)}


def usb_ports():
    """USB serial ports only, most likely Uno first. Bluetooth ports are never opened."""
    ports = [p for p in list_ports.comports() if p.vid is not None]
    return sorted(ports, key=lambda p: ((p.vid, p.pid) not in UNO, p.vid not in KNOWN_USB, p.device))


class LineReader:
    def __init__(self):
        self.rest = b""

    def feed(self, data: bytes):
        *lines, self.rest = (self.rest + data).split(b"\n")
        self.rest = self.rest[-200:]
        texts = (x.decode("ascii", "ignore").strip() for x in lines)
        return [x for x in texts if x]


class ArduinoLink(QThread):
    status = Signal(str, str)           # 'connected', 'searching' or 'error', and a text for people
    sound = Signal(float, bool)         # time, and whether a BURST line will follow
    burst = Signal(int, int)            # edges, milliseconds
    level = Signal(int)
    button = Signal()

    HANDSHAKE, SILENCE, PING = 6.0, 5.0, 1.0
    BOOT = 2.0          # opening the port restarts an Uno; its start-up program must not be disturbed

    def __init__(self, settings, ports=usb_ports, connect=None):
        super().__init__()
        self.s, self.ports = settings, ports
        self.connect_port = connect or (lambda name: serial.Serial(name, self.s["baud"], timeout=0.03, write_timeout=0.5))
        self.todo = queue.Queue()
        self.light, self.sent = "I", None
        self.modern, self.port, self.paused = False, None, False
        self.last_text = self.last_seen = None

    # Called from the window's thread. They only leave a note, so they never wait.
    def set_light(self, letter):
        self.light = letter

    def send(self, text):
        self.todo.put(text)

    def apply_settings(self):
        self.send(f"p{int(self.s['edge'])}\n")
        self.send(f"q{120 if self.s['clap_mode'] == 'double' else 350}\n")

    def stop(self):
        self.requestInterruption()
        self.wait(3000)

    def _say(self, kind, text):
        if (kind, text) != self.last_text:
            self.last_text = (kind, text)
            log.info("Arduino: %s", text)
            self.status.emit(kind, text)

    def _nap(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not self.isInterruptionRequested():
            time.sleep(0.05)

    def run(self):
        while not self.isInterruptionRequested():
            if self.paused:
                self._nap(0.2)
                continue
            wanted = self.s["port"]
            found = self.ports()
            names = [p.device for p in found] if wanted == "auto" else [wanted]
            seen = ", ".join(f"{p.device} ({getattr(p, 'description', '')}, {getattr(p, 'hwid', '')})" for p in found) or "none"
            if seen != self.last_seen:          # helps to find out which board is connected
                self.last_seen = seen
                log.info("USB serial ports: %s", seen)
            if not names:
                self._say("searching", "No Arduino found. Plug in its USB cable.")
                self._nap(1.5)
                continue
            for name in names:
                if self.isInterruptionRequested() or self.paused:
                    break
                self._try(name)
            else:
                self._nap(1.5)

    def _try(self, name):
        try:
            device = self.connect_port(name)
        except (OSError, ValueError) as e:
            busy = isinstance(e, PermissionError) or "denied" in str(e).lower()
            self._say("error", f"{name} is used by another program. Close Arduino's Serial Monitor or ClapCrop."
                      if busy else f"{name} could not be opened.")
            return
        try:
            self._talk(device, name)
        except (OSError, serial.SerialException) as e:
            log.info("Serial connection ended: %s", e)
            self._say("searching", "The Arduino was unplugged. Waiting for it to come back.")
        finally:
            self.port = None
            try:
                device.close()
            except OSError:
                pass

    def _talk(self, device, name):
        reader, known = LineReader(), False
        start = heard = time.monotonic()
        pinged, blink, self.sent, self.modern = 0.0, 0.0, None, False
        while not self.isInterruptionRequested() and not self.paused:
            now = time.monotonic()
            if self.s["port"] not in ("auto", name):
                return
            if not known and now - start > self.HANDSHAKE:
                self._say("error", f"{name} answers, but not with a {C.APP_NAME} sketch. "
                                   "If this is your Uno, click Set up Arduino.")
                return
            if known and now - heard > self.SILENCE:
                self._say("searching", "The Arduino stopped answering. Trying again.")
                return
            if now - pinged > (self.PING if known else 0.4) and (known or now - start > self.BOOT):
                pinged = now
                device.write(b"?" if self.modern else b"?v\n")      # the older sketch ignores the v
            if known:
                blink = self._lights(device, now, blink)
                while not self.todo.empty():
                    text = self.todo.get()
                    if self.modern:     # the older sketch only knows the light letters
                        device.write(text.encode())
            for line in reader.feed(device.read(256)):
                now = time.monotonic()
                if line == HELLO or line.startswith(VERSION):
                    heard = now
                    if line.startswith(VERSION) and not self.modern:
                        self.modern = True
                        self.apply_settings()
                        if known:
                            self._say("connected", f"Connected on {name}")
                    if not known:
                        known, self.port = True, name
                        self._say("connected", f"Connected on {name}")
                elif known:
                    self._event(line, now)
        if known:
            device.write(b"I")

    def _lights(self, device, now, blink):
        letter = self.light
        if letter == "A" and not self.modern and now - blink > 0.45:
            self.sent, blink = ("L" if self.sent != "L" else "A"), now      # blink for the older sketch
            device.write(self.sent.encode())
        elif letter != self.sent and (letter != "A" or self.modern):
            device.write(letter.encode())
            self.sent = letter
        return blink

    def _event(self, line, now):
        word, *rest = line.split()
        try:
            if word == "SOUND":
                self.sound.emit(now, self.modern)
            elif word == "BURST":
                self.burst.emit(int(rest[0]), int(rest[1]))
            elif word == "D":
                self.level.emit(int(rest[0]))
            elif word == "BUTTON":
                self.button.emit()
        except (IndexError, ValueError):
            log.info("Unreadable line from the Arduino: %r", line)


AVRDUDE_URL = "https://downloads.arduino.cc/tools/avrdude-6.3.0-arduino18-i686-w64-mingw32.zip"
AVRDUDE_SHA256 = "0781f4183e91a9783c2330035520144ab76b8f75c0a9f7a25877c063bc984c4d"


def find_avrdude():
    """avrdude and its config from an installed Arduino IDE, or the copy downloaded before."""
    base = Path.home() / "AppData" / "Local" / "Arduino15" / "packages" / "arduino" / "tools" / "avrdude"
    for folder in [*sorted(base.glob("*"), reverse=True), C.HOME / "tools" / "avrdude"]:
        exe, conf = folder / "bin" / "avrdude.exe", folder / "etc" / "avrdude.conf"
        if exe.exists() and conf.exists():
            return exe, conf
    return None


class Uploader(QThread):
    """Puts our sketch on the Uno. The caller has already asked the user and named the port."""
    done = Signal(bool, str)

    def __init__(self, port):
        super().__init__()
        self.port = port

    def run(self):
        try:
            tool = find_avrdude() or self._download()
            result = subprocess.run(
                [str(tool[0]), "-C", str(tool[1]), "-p", "atmega328p", "-c", "arduino", "-P", self.port,
                 "-b", "115200", "-D", "-U", f"flash:w:{C.FIRMWARE_HEX.name}:i"],
                cwd=C.FIRMWARE_HEX.parent, capture_output=True, timeout=60,
                creationflags=0x08000000 if sys.platform == "win32" else 0)
            text = result.stderr.decode(errors="replace")
            log.info("avrdude: %s", text)
            if result.returncode:
                raise RuntimeError(text.strip()[-400:] or "The Uno did not answer.")
            self.done.emit(True, "The firmware is on the Uno and was verified.")
        except Exception as e:
            self.done.emit(False, str(e))

    @staticmethod
    def _download():
        import hashlib
        import io
        import urllib.request
        import zipfile
        with urllib.request.urlopen(AVRDUDE_URL, timeout=30) as r:
            data = r.read()
        if hashlib.sha256(data).hexdigest() != AVRDUDE_SHA256:
            raise RuntimeError("The downloaded upload tool is damaged. Please try again.")
        (C.HOME / "tools").mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            z.extractall(C.HOME / "tools")
        tool = find_avrdude()
        if not tool:
            raise RuntimeError("The upload tool could not be unpacked.")
        return tool
