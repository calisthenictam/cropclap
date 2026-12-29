"""Decides which sounds count as a clap. No hardware here, so it can be tested."""
from __future__ import annotations

from collections import deque

LONGEST_CLAP = 400          # ms. A clap is over quickly; talking, music and vacuum cleaners are not
DOUBLE = (0.12, 1.1)        # seconds between the two claps of a double clap


class ClapDetector:
    def __init__(self, settings):
        self.s = settings
        self.waiting = None         # a sound whose length is not known yet
        self.first = None           # first clap of a double clap
        self.last_clap = -99.0
        self.sounds = deque(maxlen=200)     # times of all sounds, for the calibration page

    def on_sound(self, t, knows_length=True):
        """A sound started. Returns the time of the clap if it already counts, else None."""
        self.sounds.append(t)
        if self.s["filter_noise"] and knows_length:
            self.waiting = t
            return None
        return self._count(t)

    def on_burst(self, ms):
        """The sound ended after this many milliseconds."""
        t, self.waiting = self.waiting, None
        return self._count(t) if t is not None and ms <= LONGEST_CLAP else None

    def _count(self, t):
        if t - self.last_clap < self.s["clap_cooldown"]:
            return None
        if self.s["clap_mode"] == "double":
            first, self.first = self.first, t
            if first is None or not DOUBLE[0] <= t - first <= DOUBLE[1]:
                return None
            self.first = None
        self.last_clap = t
        return t

    def per_minute(self, now):
        return sum(1 for t in self.sounds if now - t <= 60)
