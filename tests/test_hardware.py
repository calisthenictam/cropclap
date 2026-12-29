import time

import pytest
from serial import SerialException

from cropclap.arduino import ArduinoLink, LineReader
from cropclap.clap import ClapDetector
from cropclap.states import S, StateMachine


def wait(qt, ok, seconds=4):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not ok():
        qt.processEvents()
        time.sleep(0.01)
    return ok()


class FakeUno:
    """Behaves like the sketch: answers ? and v, remembers the light."""

    def __init__(self, modern=True, silent=False):
        self.modern, self.silent, self.out, self.got, self.gone = modern, silent, b"", b"", False

    def write(self, data):
        if self.gone:
            raise SerialException("unplugged")
        self.got += data
        if b"?" in data and not self.silent:
            self.out += b"CLAPCROP1\r\n"
        if b"v\n" in data and self.modern and not self.silent:
            self.out += b"CROPCLAP 1\r\n"

    def read(self, _):
        if self.gone:
            raise SerialException("unplugged")
        data, self.out = self.out, b""
        if not data:
            time.sleep(0.005)
        return data

    def close(self):
        pass


class Port:
    def __init__(self, name):
        self.device = name


@pytest.fixture
def link(qt, settings):
    made = []

    def make(boards):
        def connect(name):
            if isinstance(boards[name], Exception):
                raise boards[name]
            return boards[name]
        x = ArduinoLink(settings, ports=lambda: [Port(n) for n in boards], connect=connect)
        x.HANDSHAKE, x.BOOT = 0.6, 0
        x.log, x.claps, x.bursts = [], [], []
        x.status.connect(lambda *a: x.log.append(a))
        x.sound.connect(lambda *a: x.claps.append(a))
        x.burst.connect(lambda *a: x.bursts.append(a))
        x.start()
        made.append(x)
        return x
    yield make
    for x in made:
        x.stop()


def test_lines_survive_being_split():
    r = LineReader()
    assert r.feed(b"SOU") == [] and r.feed(b"ND\r\nBURST 4 8") == ["SOUND"] and r.feed(b"0\n\xff\n") == ["BURST 4 80"]


def test_finds_the_right_port(qt, link):
    uno = FakeUno()
    x = link({"COM1": FakeUno(silent=True), "COM5": uno})
    assert wait(qt, lambda: ("connected", "Connected on COM5") in x.log)
    x.set_light("A")
    assert wait(qt, lambda: b"A" in uno.got)
    uno.out += b"SOUND\r\nBURST 6 40\r\n"
    assert wait(qt, lambda: x.bursts) and x.claps[0][1] is True


def test_older_sketch_works_without_upload(qt, link):
    uno = FakeUno(modern=False)
    x = link({"COM3": uno})
    assert wait(qt, lambda: x.port == "COM3")
    x.set_light("A")            # the older sketch cannot blink, so the app does it
    assert wait(qt, lambda: uno.got.count(b"L") >= 2 and uno.got.count(b"A") >= 1)
    x.send("t1\n")
    uno.out += b"SOUND\n"
    assert wait(qt, lambda: x.claps) and x.claps[0][1] is False
    assert b"t1" not in uno.got


def test_new_firmware_is_noticed_when_it_speaks_first(qt, link):
    uno = FakeUno()
    uno.out = b"CLAPCROP1\r\n"
    x = link({"COM3": uno})
    assert wait(qt, lambda: x.modern) and wait(qt, lambda: b"q350" in uno.got)


def test_unplugging_and_coming_back(qt, link):
    boards = {"COM3": FakeUno()}
    x = link(boards)
    assert wait(qt, lambda: x.port == "COM3")
    boards["COM3"].gone = True
    assert wait(qt, lambda: any("unplugged" in t for _, t in x.log))
    boards["COM3"] = FakeUno()
    assert wait(qt, lambda: [k for k, _ in x.log].count("connected") == 2)


def test_busy_port_is_explained(qt, link):
    x = link({"COM3": SerialException("PermissionError(13, 'Access is denied.')")})
    assert wait(qt, lambda: any("used by another program" in t for _, t in x.log))


def test_one_clap_counts_once(settings):
    settings["filter_noise"] = False
    c = ClapDetector(settings)
    assert c.on_sound(10) == 10
    assert c.on_sound(10.4) is None and c.on_sound(11.1) is None
    assert c.on_sound(11.3) == 11.3


def test_long_noise_is_not_a_clap(settings):
    c = ClapDetector(settings)
    assert c.on_sound(10) is None and c.on_burst(1800) is None
    assert c.on_sound(12) is None and c.on_burst(45) == 12
    assert c.on_burst(45) is None
    assert c.on_sound(20, knows_length=False) == 20


def test_double_clap(settings):
    settings["clap_mode"], settings["filter_noise"] = "double", False
    c = ClapDetector(settings)
    assert c.on_sound(10) is None and c.on_sound(10.5) == 10.5
    assert c.on_sound(20) is None and c.on_sound(23) is None and c.on_sound(23.6) == 23.6


def test_what_a_clap_means():
    m = StateMachine()
    assert m.on_clap() is None
    m.go(S.STANDBY)
    assert m.on_clap() == "full"
    assert not m.go(S.SAVING)
    m.go(S.CROPPING)
    assert m.on_clap() is None and m.light == "A"
    m.go(S.CROP_LOCKING)
    assert m.on_clap() is None
    m.go(S.CROP_LOCKED)
    assert m.on_clap() == "crop" and m.light == "L"
    m.go(S.ANNOTATING)
    assert m.on_clap() == "crop"
    m.go(S.CAPTURING)
    assert m.on_clap() is None
    m.go(S.SAVING), m.go(S.SUCCESS)
    assert m.light == "S" and m.on_clap() is None
    m.go(S.STANDBY), m.go(S.CALIBRATING)
    assert m.on_clap() is None and m.light == "I"
