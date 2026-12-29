"""The one place that says what may happen when. Anything not listed is refused."""
from __future__ import annotations

from enum import Enum, auto

from .config import log


class S(Enum):
    INITIALIZING = auto()
    STANDBY = auto()
    GESTURE_DETECTED = auto()
    CROPPING = auto()
    CROP_LOCKING = auto()
    CROP_LOCKED = auto()
    ANNOTATING = auto()
    CAPTURING = auto()
    SAVING = auto()
    SUCCESS = auto()
    CALIBRATING = auto()
    ERROR = auto()


ALLOWED = {
    S.INITIALIZING: {S.STANDBY, S.ERROR},
    S.STANDBY: {S.GESTURE_DETECTED, S.CROPPING, S.CAPTURING, S.CALIBRATING, S.ERROR},
    S.GESTURE_DETECTED: {S.STANDBY, S.CROPPING, S.CAPTURING, S.CALIBRATING, S.ERROR},
    S.CROPPING: {S.CROP_LOCKING, S.CROP_LOCKED, S.STANDBY, S.ERROR},
    S.CROP_LOCKING: {S.CROPPING, S.CROP_LOCKED, S.STANDBY, S.ERROR},
    S.CROP_LOCKED: {S.ANNOTATING, S.CAPTURING, S.CROPPING, S.STANDBY, S.ERROR},
    S.ANNOTATING: {S.CAPTURING, S.CROPPING, S.STANDBY, S.ERROR},
    S.CAPTURING: {S.SAVING, S.ERROR},
    S.SAVING: {S.SUCCESS, S.ERROR},
    S.SUCCESS: {S.STANDBY},
    S.CALIBRATING: {S.STANDBY, S.ERROR},
    # After a failed save the marks are still there, so the editor may come back.
    S.ERROR: {S.STANDBY, S.CROP_LOCKED, S.ANNOTATING},
}
CHOOSING = {S.CROPPING, S.CROP_LOCKING}
EDITING = {S.CROP_LOCKED, S.ANNOTATING}
LIGHTS = {S.CROPPING: "A", S.CROP_LOCKING: "A", S.CROP_LOCKED: "L", S.ANNOTATING: "L", S.SUCCESS: "S"}


class StateMachine:
    def __init__(self, changed=lambda old, new: None):
        self.state, self.changed = S.INITIALIZING, changed

    def go(self, new: S) -> bool:
        old = self.state
        if new not in ALLOWED[old]:
            log.debug("Refused %s -> %s", old.name, new.name)
            return False
        self.state = new
        self.changed(old, new)
        return True

    def on_clap(self) -> str | None:
        """What one clap means right now: 'full', 'crop' or nothing."""
        if self.state in (S.STANDBY, S.GESTURE_DETECTED):
            return "full"
        return "crop" if self.state in EDITING else None

    @property
    def light(self):
        return LIGHTS.get(self.state, "I")
