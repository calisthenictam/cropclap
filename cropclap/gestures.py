"""Turns hand landmarks into framing, pinches and signs. No camera and no window here.

Grown out of AirShot's gesture engine: same pinch, same one-hand signs, same smoothing. New are the
two-hand frame, the drawing signs and the protection against the clap itself.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

WRIST, THUMB_TIP, INDEX_MCP, INDEX_TIP, MIDDLE_MCP, MIDDLE_TIP, PINKY_MCP = 0, 4, 5, 8, 9, 12, 17
FINGERS = {"index": (6, 8), "middle": (10, 12), "ring": (14, 16), "pinky": (18, 20)}
JOINED, SPREAD = 0.33, 0.42     # index to middle fingertip: together erases, apart selects
RELEASE_ROLLBACK = 0.10         # opening or closing the fingers nudges the cursor; undo that much
SIGN_SECONDS, UNDO_SECONDS, BACK_SECONDS = 0.6, 0.5, 0.9
PEN_FRAMES = {"pen": 4, "erase": 5, "select": 3, "pinch": 2}


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def hand_size(p):
    # The larger of palm length and palm width, so tilting the hand matters less.
    return max(_dist(p[WRIST], p[MIDDLE_MCP]), 1.4 * _dist(p[INDEX_MCP], p[PINKY_MCP]), 1e-6)


def pinch_ratio(p):
    return _dist(p[THUMB_TIP], p[INDEX_TIP]) / hand_size(p)


def reach(p):
    """How far each fingertip reaches from the wrist, compared with its middle joint."""
    return {n: _dist(p[tip], p[WRIST]) / max(_dist(p[pip], p[WRIST]), 1e-6) for n, (pip, tip) in FINGERS.items()}


def is_corner(p, already=False):
    """Thumb and index finger make an L. A corner that is already held may get sloppy."""
    r, gap = reach(p), pinch_ratio(p)
    if already:
        return r["index"] > 1.0 and gap > 0.45
    folded = sum(r[n] < 1.1 for n in ("middle", "ring", "pinky"))
    thumb_out = _dist(p[THUMB_TIP], p[INDEX_MCP]) > 0.45 * hand_size(p)
    return r["index"] > 1.13 and folded >= 2 and thumb_out and gap > 0.65


def sign_of(p):
    """'palm', 'ok', 'rock', 'three', 'peace', 'thumb', 'fist', 'joined' or None."""
    size, r, gap = hand_size(p), reach(p), pinch_ratio(p)
    straight = {n for n, v in r.items() if v > 1.15}
    curled = {n for n, v in r.items() if v < 1.0}
    if gap < 0.3 and min(r["middle"], r["ring"], r["pinky"]) > 1.1:
        return "ok"                 # thumb and index finger make a ring, the other three stand up
    if len(straight) == 4:
        return "palm" if gap > 0.5 else None
    if {"index", "pinky"} <= straight and max(r["middle"], r["ring"]) < min(1.1, r["index"] - 0.12, r["pinky"] - 0.05):
        return "rock"
    if {"index", "middle", "ring"} <= straight and r["pinky"] < min(1.1, r["ring"] - 0.12):
        return "three"
    if {"index", "middle"} <= straight and max(r["ring"], r["pinky"]) < 1.1 and gap > 0.42:
        between = _dist(p[INDEX_TIP], p[MIDDLE_TIP]) / size
        return "peace" if between > SPREAD else "joined" if between < JOINED else None
    # In a pinch the index tip reaches forward; in a fist it is tucked at its knuckle.
    if len(curled) == 4 and _dist(p[INDEX_TIP], p[INDEX_MCP]) < 0.45 * size:
        if gap < 0.15 and r["index"] > 0.88:
            return None             # the tips touch: a pinch with the other fingers closed
        if _dist(p[THUMB_TIP], p[INDEX_MCP]) < 0.6 * size:
            return "fist"
        if p[THUMB_TIP][1] < min(q[1] for i, q in enumerate(p) if i not in (3, 4)) - 0.25 * size:
            return "thumb"
    return None


def is_pinch(p, limit):
    """The tips of thumb and index finger touch. In a fist they can be close too, but the index finger is tucked in."""
    r = reach(p)
    others_up = sum(r[n] > 1.1 for n in ("middle", "ring", "pinky")) >= 2
    return pinch_ratio(p) < limit and (others_up or r["index"] > 0.88) and sign_of(p) != "fist"


def is_open(p, already=False):
    """An open hand, which moves the cursor. A hand that is already moving it may get a bit sloppy."""
    r = reach(p)
    return min(r.values()) > (1.06 if already else 1.13) and pinch_ratio(p) > (0.35 if already else 0.45)


def palm_center(h):
    """The middle of the palm. It stays where it is while the fingers open and close."""
    return sum(h[i][0] for i in (0, 5, 9, 13, 17)) / 5, sum(h[i][1] for i in (0, 5, 9, 13, 17)) / 5


def pen_sign(p, active=None):
    """The signs for drawing: 'pen' (only the index finger is up), 'erase' (index and middle finger held
    together), 'select' (both apart) or None. A sign that is already active may get a bit sloppy."""
    r = reach(p)
    index, middle, ring, pinky = (r[n] for n in ("index", "middle", "ring", "pinky"))
    between = _dist(p[INDEX_TIP], p[MIDDLE_TIP]) / hand_size(p)
    if active == "pen" and index > 1.0 and middle < 1.15 and ring < 1.15:
        return "pen"
    if active in ("erase", "select") and min(index, middle) > 1.0 and ring < 1.15:
        apart = between > (SPREAD if active == "erase" else JOINED)
        return "select" if apart else "erase"
    # The closed fingers may be loose, as long as they are clearly shorter than the raised ones.
    if index > 1.1 and max(middle, ring, pinky) < min(1.1, index - 0.2):
        return "pen"
    raised = min(index, middle)
    if raised > 1.1 and max(ring, pinky) < min(1.1, raised - 0.2):
        return "erase" if between < JOINED else "select" if between > SPREAD else None
    return None


SIGN_NAMES = {"palm": "Open hand", "peace": "Index + middle", "thumb": "Thumbs up", "fist": "Fist", "joined": "Two fingers",
              "ok": "Excellent", "three": "Three fingers",
              "rock": "Index and little finger"}


def without_doubles(hands, aspect):
    """The tracker sometimes reports one hand twice. Two hands in nearly the same place are one hand."""
    kept = []
    for h in hands:
        p = [(x * aspect, y) for x, y in h]
        if all(sum(map(_dist, p, q)) / 21 > 0.6 * max(hand_size(p), hand_size(q)) for _, q in kept):
            kept.append((h, p))
    return [h for h, _ in kept]


def describe(p, pinch_down=0.25, drawing=False):
    """What one hand is doing, in words, for the camera picture."""
    if drawing and sign_of(p) == "ok":
        return "Excellent"
    if is_pinch(p, pinch_down):
        return "Pinch"
    if is_corner(p) and not drawing:
        return "L corner"
    return "Index finger" if pen_sign(p) == "pen" else SIGN_NAMES.get(sign_of(p), "Hand")


class OneEuro:
    """Smooths a value: steady when slow, responsive when fast (Casiez et al., 2012)."""

    def __init__(self, min_cutoff=1.2, beta=6.0):
        self.min_cutoff, self.beta = min_cutoff, beta
        self.x = self.t = None
        self.dx = 0.0

    @staticmethod
    def _alpha(cutoff, dt):
        r = 2 * math.pi * cutoff * dt
        return r / (r + 1)

    def __call__(self, x, t):
        if self.x is None or t <= self.t:
            self.x, self.t = x, t
            return x
        dt = t - self.t
        self.dx += self._alpha(1.0, dt) * ((x - self.x) / dt - self.dx)
        self.x += self._alpha(self.min_cutoff + self.beta * abs(self.dx), dt) * (x - self.x)
        self.t = t
        return self.x


class Smooth2D:
    # Steadiness at rest and quickness when moving, for smoothing = 50.
    PROFILES = {"crop": (0.9, 4.0), "draw": (1.7, 9.0), "palm": (1.1, 5.0)}

    def __init__(self, profile, smoothing=50):
        cutoff, beta = self.PROFILES[profile]
        k = 2 ** ((50 - smoothing) / 25)        # 0 = four times quicker, 100 = four times steadier
        self.x, self.y = OneEuro(cutoff * k, beta * k), OneEuro(cutoff * k, beta * k)

    def __call__(self, p, t):
        return self.x(p[0], t), self.y(p[1], t)


def active_area(kind, sensitivity):
    """The part of the camera picture that covers the whole screen: left, top, right, bottom.
    Smaller means less arm movement. The edges stay inside the picture, so they are reachable."""
    k = (sensitivity - 50) / 50
    w, h, middle = {"frame": (0.78, 0.72, 0.47), "point": (0.62, 0.52, 0.42), "palm": (0.62, 0.50, 0.56)}[kind]
    w, h = w * (1 - 0.25 * k), h * (1 - 0.25 * k)
    return 0.5 - w / 2, max(middle - h / 2, 0.02), 0.5 + w / 2, middle + h / 2


def in_screens(p, area):
    """The same as to_screen, but it goes on beyond the edges."""
    left, top, right, bottom = area
    return (p[0] - left) / (right - left), (p[1] - top) / (bottom - top)


def to_screen(p, area):
    left, top, right, bottom = area
    return (min(max((p[0] - left) / (right - left), 0.0), 1.0),
            min(max((p[1] - top) / (bottom - top), 0.0), 1.0))


class Pointer:
    """Moves the cursor steadily: always at the same speed, a bit slower than the hand.

    It follows the movement of the hand, not its place in the picture. So it never jumps, and when the hand
    has reached the end of its way you can change the sign, move back and go on, like lifting a mouse.
    """

    def __init__(self, settings):
        self.s = settings
        self.spot = self.raw = self.t = self.anchor = self.smooth = None
        self.trail = deque()            # where it was during the last moments

    def move(self, target, t, anchor):
        """target: where the hand is, measured in screens. anchor: which part of the hand that is."""
        if anchor != self.anchor:       # another part of the hand is followed now: that is no movement
            self.anchor, self.raw = anchor, None
            self.smooth = Smooth2D("palm" if anchor == "palm" else "draw", self.s["smoothing"])
        new = self.smooth(target, t)
        if self.spot is None:
            self.spot = min(max(new[0], 0.0), 1.0), min(max(new[1], 0.0), 1.0)
        elif self.raw is not None:
            speed = 0.55 + 0.9 * self.s["cursor_speed"] / 100
            self.spot = (min(max(self.spot[0] + (new[0] - self.raw[0]) * speed, 0.0), 1.0),
                         min(max(self.spot[1] + (new[1] - self.raw[1]) * speed, 0.0), 1.0))
        self.raw = new
        self._remember(t)
        return self.spot

    def _remember(self, t):
        self.trail.append((t, self.spot))
        while t - self.trail[0][0] > 0.6:
            self.trail.popleft()

    def hold(self, t, start):
        """Stays where it is while the hand changes its sign. start: where to begin the very first time."""
        self.spot = self.spot or start
        self.anchor = self.raw = None
        self._remember(t)
        return self.spot

    def put(self, spot):
        self.spot = spot

    def before(self, t, fallback):
        for when, spot in reversed(self.trail):
            if t - when >= RELEASE_ROLLBACK:
                return spot
        return fallback


@dataclass
class Gesture:
    hands: int = 0
    cursor: tuple | None = None     # 0..1 across the screen
    pinching: bool = False
    action: str | None = None       # while drawing: 'pen', 'erase', 'select' or 'pinch'
    event: str | None = None        # 'down', 'up' or 'cancel', on the picture where it happens
    started: str | None = None      # 'frame' or 'sign' when choosing an area should begin
    waiting: bool = False           # a frame is seen, but not yet long enough
    box: tuple | None = None        # left, top, right, bottom in 0..1
    corners: tuple = ()             # fingertip spots to show
    progress: float = 0.0           # 0..1 of the confirmation
    locked: bool = False
    fired: str | None = None        # a sign that was held long enough
    sign: str | None = None
    clapping: bool = False          # two hands are moving together


class HandPicker:
    """Stays with one hand when two are visible, so a resting hand never takes over."""

    def __init__(self):
        self.spot, self.seen = None, 0.0

    def pick(self, hands, t):
        if self.spot is not None and t - self.seen > 0.5:
            self.spot = None
        if not hands:
            return None
        if self.spot is None:
            chosen = min(hands, key=lambda h: h[INDEX_TIP][1])      # the raised hand
        else:
            chosen = min(hands, key=lambda h: _dist(h[MIDDLE_MCP], self.spot))
            if _dist(chosen[MIDDLE_MCP], self.spot) > 0.3:
                return None
        self.spot, self.seen = chosen[MIDDLE_MCP], t
        return chosen


class GestureEngine:
    """mode: 'idle' waits for a frame or sign, 'crop' changes the area, 'draw' marks it,
    'test' only shows what it sees, 'off' does nothing."""

    def __init__(self, settings):
        self.s = settings
        self.mode = self._mode = "idle"
        self.middle = None
        self.can_grab = False           # the cursor is on a text, which a pinch can carry away
        self.pinch_draws = False        # shapes are pulled open with a pinch, like the first frame
        self.picker = HandPicker()
        self._begin()

    def _begin(self):
        self.pinch, self.action, self.candidate = False, None, None
        self.pinch_start, self.pulled, self.moving = None, False, False
        self.blocked = True             # what is already pinched does not count after a change of mode
        self.frames = 0
        self.pointer = Pointer(self.s)
        self.seen = None
        self.cursor = None
        self.sign, self.sign_since, self.sign_done = None, 0.0, False
        self.frame_since = None
        self.tracks = [None, None]      # the two corner hands: (raw spot, smoother)
        self.framing = self.framed_at = None
        self.box, self.boxes = None, deque()
        self.anchor, self.still_since = None, None
        self.closing = None
        self.drag = None
        self.gaps = deque()             # recent distances between the two hands
        self.clap_until = 0.0

    def update(self, hands, aspect, t):
        """hands: lists of 21 (x, y) in 0..1 of the mirrored picture. aspect: width / height."""
        if self.mode != self._mode:
            self._mode = self.mode
            held = self.sign if self.sign_done else None
            self._begin()
            if held:                    # one step for each time a sign is made, however long it is held
                self.sign, self.sign_done = held, True
            if self._mode == "draw" and self.middle:
                self.pointer.put(self.middle)       # start in the middle of the chosen area
        g = Gesture(hands=len(hands))
        if self._mode == "off":
            return g
        flat = [[(x * aspect, y) for x, y in h] for h in hands]     # equal scale in both directions
        g.clapping = self._clapping(flat, t)
        signs = [sign_of(p) for p in flat]
        if self._mode in ("idle", "test"):
            self._idle(g, flat, signs, t)
        if self._mode == "test":        # the calibration page shows everything and starts nothing
            self._pinch(g, hands[0] if hands else None, flat[0] if flat else None, t)
            g.sign = next((s for s in signs if s), None)
        elif self._mode == "idle":
            pass
        elif self._mode == "crop":
            self._crop(g, hands, flat, signs, t)
        else:
            self._draw(g, hands, aspect, t)
        return g

    # ---- things that work in every mode
    def _clapping(self, flat, t):
        """Two hands close together, or closing in quickly. Nothing new may start then."""
        if len(flat) == 2:
            a, b = flat
            gap = _dist(a[MIDDLE_MCP], b[MIDDLE_MCP]) / max(hand_size(a), hand_size(b))
            self.gaps.append((t, gap))
            while t - self.gaps[0][0] > 0.12:
                self.gaps.popleft()
            speed = (self.gaps[0][1] - gap) / max(t - self.gaps[0][0], 0.06)
            if gap < 1.6 or (gap < 4 and speed > 6):
                self.clap_until = t + 0.4
        else:
            self.gaps.clear()
        return self._clap_near(t)

    def _clap_near(self, t):
        return t < self.clap_until

    def _hold_sign(self, g, sign, t, seconds=SIGN_SECONDS):
        if sign != self.sign:
            self.sign, self.sign_since, self.sign_done = sign, t, False
        g.sign = sign
        if sign and not self.sign_done and t - self.sign_since >= seconds:
            self.sign_done = True
            g.fired = sign

    # ---- waiting
    def _idle(self, g, flat, signs, t):
        if len(flat) == 2 and all(is_corner(p) for p in flat) and not g.clapping:
            self.frame_since = self.frame_since or t
            g.waiting = True
            if t - self.frame_since >= self.s["activate_seconds"]:
                g.started, self.frame_since = "frame", None
        else:
            self.frame_since = None
        if self.s["one_hand"]:
            sign = signs[0] if len(flat) == 1 and signs[0] in ("peace", "thumb", "three", "rock") else None
            self._hold_sign(g, sign, t, BACK_SECONDS if sign in ("three", "rock") else SIGN_SECONDS)
            if g.fired in ("peace", "thumb"):
                g.started = "sign"

    # ---- choosing the area
    def _crop(self, g, hands, flat, signs, t):
        corners = len(flat) == 2 and all(is_corner(p, self.framing) for p in flat) and not g.clapping
        if corners:
            self._frame(g, hands, t)
        elif self.framing:
            if len(flat) == 2 and self._confirm_by_closing(g, flat, signs, t):
                return
            if t - self.framed_at > self.s["lost_seconds"]:
                self.framing = None
                self.tracks = [None, None]
                self.anchor = None
        elif self.s["one_hand"] and len(flat) <= 1 and (self.framed_at is None or t - self.framed_at > 1.0):
            self._drag_box(g, hands, flat, t)
        if self.s["one_hand"]:
            self._hold_sign(g, "three" if len(flat) == 1 and signs[0] == "three" else None, t, BACK_SECONDS)
        g.box = self.box
        if g.progress >= 1.0 and self.box:
            g.locked = True

    def _frame(self, g, hands, t):
        area = active_area("frame", self.s["cursor_speed"])
        tips = [h[INDEX_TIP] for h in hands]
        a, b = self.tracks
        # Keep each corner with its own hand, whatever order the tracker reports them in.
        if a and _dist(tips[0], a[0]) + _dist(tips[1], b[0]) > _dist(tips[1], a[0]) + _dist(tips[0], b[0]):
            tips.reverse()
        if not a:
            a, b = [(None, Smooth2D("crop", self.s["smoothing"])) for _ in tips]
        self.tracks = [(tips[0], a[1]), (tips[1], b[1])]
        p, q = [track[1](to_screen(tip, area), t) for tip, track in zip(tips, self.tracks)]
        g.corners = (p, q)
        self.framing, self.framed_at, self.closing, self.drag = True, t, None, None
        box = min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1])
        if box[2] - box[0] < 0.02 or box[3] - box[1] < 0.02:
            return
        self.box = box
        self.boxes.append((t, box))
        while t - self.boxes[0][0] > 1.0:
            self.boxes.popleft()
        if "hold" in self.s["confirm"]:
            self._hold_still(g, box, t)

    def _hold_still(self, g, box, t):
        if self.anchor is None or max(abs(a - b) for a, b in zip(self.anchor, box)) > self.s["stability"]:
            self.anchor, self.still_since = box, t
        g.progress = min((t - self.still_since) / self.s["confirm_seconds"], 1.0)

    def _confirm_by_closing(self, g, flat, signs, t):
        """Both hands pinch (or make a fist): take the area from just before the fingers moved."""
        kind = self.s["confirm"]
        closing = [pinch_ratio(p) < 0.45 for p in flat]
        closed = [s == "fist" for s in signs] if kind == "fists" else [
            "pinch" in kind and pinch_ratio(p) < self.s["pinch_down"] + 0.05 for p in flat]
        if not (any(closing) or any(closed)) or g.clapping:
            self.closing = None
            return False
        if self.closing is None:
            self.closing = [t, None]
            before = [b for when, b in self.boxes if t - when >= 0.2]
            self.box = before[-1] if before else self.box
        self.framed_at = t                  # still busy with the frame
        if all(closed):
            self.closing[1] = self.closing[1] or t
            g.progress = min((t - self.closing[1]) / 0.15, 1.0)
        elif t - self.closing[0] > 1.0:
            self.closing = None
            return False
        g.box, g.locked = self.box, g.progress >= 1.0
        return True

    def _drag_box(self, g, hands, flat, t):
        """With one hand: go to a corner with the open hand, pinch, pull, let go. Pinch again to redo it."""
        event = self._pinch(g, hands[0] if hands else None, flat[0] if flat else None, t)
        if event == "down":
            self.drag, self.box, self.still_since = self.cursor, None, None
        elif self.drag:
            p, q = self.drag, (g.cursor or self.cursor)
            box = min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1])
            self.box = box if box[2] - box[0] > 0.02 and box[3] - box[1] > 0.02 else None
            if event == "up":
                self.drag, self.still_since = None, t if self.box else None
        elif self.box and self.still_since is not None:
            g.progress = min((t - self.still_since) / self.s["confirm_seconds"], 1.0)
        g.corners = (g.cursor,) if g.cursor else ()

    # ---- drawing
    def _draw(self, g, hands, aspect, t):
        hand = self.picker.pick(hands, t)
        if hand is None:
            self._draw_without_hand(g, t)
            return
        p = [(x * aspect, y) for x, y in hand]
        self.seen = t
        sign = self._pinch_sign(p) if self.pinch_draws or self.can_grab or self.action == "pinch" \
            else pen_sign(p, self.action)
        self._follow(hand, p, t, self.action if sign == self.action else None)
        if self.action and sign != self.action:
            self.action, g.event = None, "up"
            self.cursor = self._before(t)
            self.pointer.put(self.cursor)
            self.candidate, self.frames = None, 0
        elif self.action is None:
            self._start_action(g, sign)
            if g.event and self.action == "pinch":
                self.pinch_start, self.pulled = (self.cursor, t), False
        elif self.action == "pinch":
            self._undo_with_still_pinch(g, p, t)
        g.cursor, g.action = self.cursor, self.action
        if self.s["one_hand"] and g.event != "cancel":
            held = sign_of(p) if len(hands) == 1 and not self.action and sign != "pinch" else None
            wait = {"thumb": SIGN_SECONDS, "ok": UNDO_SECONDS, "three": BACK_SECONDS}
            held = held if held in wait else None
            self._hold_sign(g, held, t, wait.get(held, SIGN_SECONDS))
            if held in ("ok", "three") and not self.sign_done:
                g.progress = (t - self.sign_since) / wait[held]

    def _pinch_sign(self, p):
        if is_pinch(p, self.s["pinch_up" if self.action == "pinch" else "pinch_down"]):
            return "pinch"
        sign = pen_sign(p, self.action)
        return None if sign == "pen" and self.pinch_draws else sign     # the index finger alone draws no shapes

    def _undo_with_still_pinch(self, g, p, t):
        """The excellent sign is also a pinch. Pulling makes a shape; holding it still means undo."""
        spot, since = self.pinch_start
        self.pulled = self.pulled or max(abs(self.cursor[0] - spot[0]), abs(self.cursor[1] - spot[1])) > 0.025
        if self.pulled or not self.s["one_hand"] or sign_of(p) != "ok":
            return
        g.progress = (t - since) / 0.8
        if g.progress >= 1:
            g.progress, g.event, g.fired = 0.0, "cancel", "ok"
            self.action, self.blocked, self.sign_done = None, True, True
            self.sign = "ok"                        # one undo for each time the sign is made

    def _start_action(self, g, sign):
        """A sign must be seen a few times in a row, and a sign from before must be let go first."""
        if sign is None:
            self.blocked = False
        if sign is None or self.blocked or g.clapping:
            self.candidate, self.frames = None, 0
            return
        self.frames = self.frames + 1 if sign == self.candidate else 1
        self.candidate = sign
        if self.frames >= PEN_FRAMES[sign]:
            self.action, g.event = sign, "down"
            self.candidate, self.frames = None, 0

    def _follow(self, hand, p, t, action=None):
        """While something is drawn, erased or pulled, the finger leads. Otherwise only an open hand moves
        the cursor, and with every other sign it stays exactly where it is."""
        if action in ("pen", "erase", "pinch"):
            x, y = hand[INDEX_TIP]
            if action == "erase":           # the eraser sits between the two fingertips
                x, y = (x + hand[MIDDLE_TIP][0]) / 2, (y + hand[MIDDLE_TIP][1]) / 2
            target = in_screens((x, y), active_area("point", self.s["cursor_speed"]))
            self.moving = False
            self.cursor = self.pointer.move(target, t, action)
            return
        target = in_screens(palm_center(hand), active_area("palm", self.s["cursor_speed"]))
        self.moving = action is None and is_open(p, self.moving)
        self.cursor = self.pointer.move(target, t, "palm") if self.moving else self.pointer.hold(t, to_screen(palm_center(hand), active_area("palm", self.s["cursor_speed"])))

    def _draw_without_hand(self, g, t):
        if self.seen is not None and t - self.seen <= self.s["lost_seconds"]:
            g.cursor, g.action = self.cursor, self.action
            return
        if self.action:
            g.event, g.cursor = "up", self.cursor
        self.action = self.candidate = self.seen = None
        self.frames, self.blocked, self.moving = 0, True, False     # the cursor waits where it was

    def _pinch(self, g, hand, p, t):
        """Moves the cursor and reports when a pinch starts and ends."""
        if hand is None:
            if self.seen is not None and t - self.seen <= self.s["lost_seconds"]:
                g.cursor, g.pinching = self.cursor, self.pinch
                return None
            event = "up" if self.pinch else None
            self.pinch = False
            self.blocked, self.seen, self.frames = True, None, 0
            self.moving = False
            g.cursor = self.cursor if event else None
            return event
        closed = is_pinch(p, self.s["pinch_up" if self.pinch else "pinch_down"])
        self.seen = t
        self._follow(hand, p, t, "pinch" if self.pinch and closed else None)
        event = None
        if self.pinch:
            if not closed:
                self.pinch, event = False, "up"
                self.cursor = self._before(t)
                self.pointer.put(self.cursor)
        elif not closed:
            self.blocked, self.frames = False, 0
        elif self.blocked or g.clapping:
            self.frames = 0
        else:
            self.frames += 1
            if self.frames >= PEN_FRAMES["pinch"]:
                self.pinch, event, self.frames = True, "down", 0
        g.cursor, g.pinching = self.cursor, self.pinch
        return event

    def _before(self, t):
        return self.pointer.before(t, self.cursor)
