import random

import pytest
from fakehand import ASPECT, hand

from cropclap.gestures import GestureEngine, active_area, is_open, palm_center, is_corner, sign_of, without_doubles

DT = 1 / 30


class Player:
    def __init__(self, settings, mode):
        self.e, self.t = GestureEngine(settings), 10.0
        self.e.mode = mode

    def __call__(self, hands, seconds=DT, noise=0.0):
        """Shows the same hands for a while. Returns everything that happened."""
        out = []
        for _ in range(max(round(seconds / DT), 1)):
            self.t += DT
            seen = [[(x + random.gauss(0, noise), y + random.gauss(0, noise)) for x, y in h] for h in hands]
            out.append(self.e.update(seen, ASPECT, self.t))
        return out


def flat(h):
    return [(x * ASPECT, y) for x, y in h]


def frame(x=0.25, y=0.6, u=0.75, v=0.3):
    """Two opposite L shapes: one hand upright, the other upside down, like framing a photo."""
    return [hand("corner", x, y), hand("corner", u, v, flip=True, down=True)]


@pytest.mark.parametrize("pose", ["palm", "three", "rock", "peace", "joined", "thumb", "fist"])
@pytest.mark.parametrize("flip", [False, True])
@pytest.mark.parametrize("size", [0.1, 0.35])
def test_signs(pose, flip, size):
    assert sign_of(flat(hand(pose, flip=flip, size=size))) == pose


@pytest.mark.parametrize("pose", ["palm", "peace", "joined", "thumb", "fist", "pinch", "point"])
def test_only_an_l_is_a_corner(pose):
    assert is_corner(flat(hand("corner")))
    assert not is_corner(flat(hand(pose)))


def test_frame_must_be_held_before_it_starts(settings):
    show = Player(settings, "idle")
    assert not any(g.started for g in show(frame(), 0.2))
    assert [g.started for g in show(frame(), 0.3)].count("frame") >= 1


def test_one_hand_reported_twice_counts_once():
    twice = [hand("palm", 0.4, 0.4), hand("palm", 0.41, 0.42)]
    assert without_doubles(twice, ASPECT) == twice[:1]
    assert len(without_doubles(frame(), ASPECT)) == 2
    assert len(without_doubles([hand("palm", 0.4), hand("palm", 0.6, flip=True)], ASPECT)) == 2


def test_one_hand_or_pointing_does_not_start(settings):
    show = Player(settings, "idle")
    assert not any(g.started for g in show([hand("corner")], 2))
    assert not any(g.started for g in show([hand("point"), hand("point", 0.8, flip=True)], 2))


def test_peace_sign_and_thumb(settings):
    show = Player(settings, "idle")
    assert [g.started for g in show([hand("peace")], 1.5)].count("sign") == 1
    show([], 1)
    assert [g.started for g in show([hand("thumb")], 1.5)].count("sign") == 1
    settings["one_hand"] = False
    show = Player(settings, "idle")
    assert not any(g.started or g.fired for g in show([hand("peace")], 2))


def test_holding_still_locks_after_a_second(settings):
    show = Player(settings, "crop")
    out = show(frame(), 0.9, noise=0.002)
    assert out[-1].box and not any(g.locked for g in out) and 0.5 < out[-1].progress < 1
    assert any(g.locked for g in show(frame(), 0.5, noise=0.002))


def test_moving_resizes_and_restarts_the_countdown(settings):
    show = Player(settings, "crop")
    small = show(frame(0.35, 0.55, 0.65, 0.4), 0.6)[-1].box
    out = [show(frame(0.35 - i * .006, 0.55 + i * .004, 0.65 + i * .006, 0.4 - i * .004))[0] for i in range(40)]
    big = out[-1].box
    assert not any(g.locked for g in out)
    assert big[0] < small[0] and big[1] < small[1] and big[2] > small[2] and big[3] > small[3]


def test_screen_edges_can_be_reached(settings):
    left, top, right, bottom = active_area("frame", 0)
    assert left > 0.0 and top > 0.0 and right < 1.0 and bottom < 1.0
    show = Player(settings, "crop")
    assert show(frame(0.06, 0.9, 0.94, 0.08), 1)[-1].box == pytest.approx((0, 0, 1, 1), abs=0.01)


def test_order_of_hands_does_not_matter(settings):
    show = Player(settings, "crop")
    a = show(frame(), 0.5)[-1].box
    boxes = [show(frame()[::(-1) ** i])[0].box for i in range(20)]
    assert all(b == pytest.approx(a, abs=0.02) for b in boxes)


def test_short_loss_is_forgiven(settings):
    show = Player(settings, "crop")
    box = show(frame(), 0.5)[-1].box
    assert show([], 0.3)[-1].box == box
    assert show([frame()[0]], 0.1)[-1].box == box
    assert any(g.locked for g in show(frame(), 0.8))


def test_closing_both_hands_locks_the_area_from_before(settings):
    settings["confirm"] = "pinch"
    show = Player(settings, "crop")
    out = show(frame(), 2)
    assert not any(g.locked for g in out)
    before = out[-1].box
    pinched = [hand("pinch_l", 0.228, 0.765), hand("pinch_l", 0.772, 0.135, flip=True, down=True)]
    locked = [g for g in show(pinched, 0.5) if g.locked]
    assert locked and locked[0].box == pytest.approx(before, abs=0.005)


def test_clapping_never_locks_or_changes_the_area(settings):
    show = Player(settings, "crop")
    box = show(frame(), 0.5)[-1].box
    out = []
    for i in range(12):
        k = i / 11
        out += show([hand("palm", 0.25 + .23 * k), hand("palm", 0.75 - .23 * k, flip=True)])
    assert not any(g.locked for g in out)
    assert out[-1].box == pytest.approx(box, abs=0.01)


def palm_at(pose, x, y, **more):
    """The hand with the middle of its palm at x, y."""
    a, b = palm_center(hand(pose, 0.5, 0.5, **more))
    return hand(pose, 0.5 + x - a, 0.5 + y - b, **more)


def test_one_hand_crop(settings):
    show = Player(settings, "crop")
    show([palm_at("palm", 0.35, 0.45)], 0.4)
    corner = show([palm_at("palm", 0.35, 0.45)], 0.3)[-1].corners[0]
    show([palm_at("pinch", 0.35, 0.45)], 0.3)
    for i in range(20):
        show([palm_at("pinch", 0.35 + .3 * i / 19, 0.45 + .2 * i / 19)])
    show([palm_at("pinch", 0.65, 0.65)], 0.2)
    locked = [g for g in show([palm_at("palm", 0.65, 0.65)], 1.4) if g.locked]
    assert locked
    l, t, r, b = locked[0].box
    assert (l, t) == pytest.approx(corner, abs=0.02)            # it starts exactly where the cursor stopped
    assert r - l > 0.2 and b - t > 0.12


@pytest.mark.parametrize("flip", [False, True])
@pytest.mark.parametrize("pose", ["fist", "three", "rock", "peace", "joined", "thumb", "pinch", "pinch_l", "point", "corner"])
def test_only_an_open_hand_moves_the_cursor(settings, pose, flip):
    assert is_open(flat(hand("palm", flip=flip))) and not is_open(flat(hand(pose, flip=flip)))
    show = Player(settings, "draw")
    show([palm_at("palm", 0.4, 0.5, flip=flip)], 0.5)
    out = [show([palm_at("palm", 0.4 + i * .01, 0.5, flip=flip)])[0].cursor for i in range(15)]
    assert out[-1][0] > out[0][0] + 0.05
    stopped = show([palm_at(pose, 0.55, 0.5, flip=flip)])[0].cursor
    if pose in ("fist", "three", "peace", "thumb"):
        out = [show([palm_at(pose, 0.55 - i * .01, 0.5 + i * .005, flip=flip)])[0].cursor for i in range(20)]
        assert all(c == pytest.approx(stopped, abs=1e-6) for c in out)


def test_the_cursor_waits_when_the_hand_leaves(settings):
    show = Player(settings, "draw")
    c = show([palm_at("palm", 0.45, 0.5)], 0.6)[-1].cursor
    show([], 2)
    assert show([palm_at("fist", 0.7, 0.7)], 0.3)[-1].cursor == pytest.approx(c, abs=0.001)


def events(out):
    return [(g.event, g.action) for g in out if g.event]


@pytest.mark.parametrize("pose, action", [("point", "pen"), ("corner", "pen"), ("joined", "erase"), ("peace", "select")])
@pytest.mark.parametrize("flip", [False, True])
def test_signs_for_drawing(settings, pose, action, flip):
    show = Player(settings, "draw")
    assert not events(show([hand("palm", flip=flip)], 0.5))         # an open hand only moves
    assert events(show([hand(pose, flip=flip)], 1, noise=0.002)) == [("down", action)]
    assert events(show([hand("fist", flip=flip)], 0.3)) == [("up", None)]


def test_changing_the_sign_ends_the_line(settings):
    show = Player(settings, "draw")
    show([hand("palm")], 0.3)
    out = show([hand("point")], 0.5) + show([hand("peace")], 0.5) + show([hand("joined")], 0.5) + show([hand("point")], 0.5)
    assert events(out) == [("down", "pen"), ("up", None), ("down", "select"), ("up", None), ("down", "erase"), ("up", None), ("down", "pen")]


def test_a_sign_from_before_does_not_draw(settings):
    show = Player(settings, "crop")
    show([hand("corner")], 0.4)
    show.e.mode = "draw"
    assert not events(show([hand("corner")], 1))        # the framing hand still has its index finger up
    show([hand("palm")], 0.2)
    assert events(show([hand("point")], 0.3)) == [("down", "pen")]


def test_short_loss_keeps_the_line_and_long_loss_ends_it(settings):
    show = Player(settings, "draw")
    show([hand("palm")], 0.3)
    show([hand("point")], 0.3)
    assert all(g.action == "pen" for g in show([], 0.3))
    assert events(show([], 0.5)) == [("up", None)]


def test_excellent_sign_undoes_and_a_fist_does_not(settings):
    show = Player(settings, "draw")
    show([hand("palm")], 0.3)
    show([hand("point")], 0.3)
    assert not any(g.fired for g in show([hand("fist")], 3))
    out = show([hand("pinch")], 1.5, noise=0.002)       # this test hand pinches with three fingers up
    assert [g.fired for g in out if g.fired] == ["ok"] and not events(out)
    show([hand("palm")], 0.3)
    assert [g.fired for g in show([hand("pinch")], 1) if g.fired] == ["ok"]


def test_shapes_are_pulled_with_a_pinch(settings):
    show = Player(settings, "draw")
    show.e.pinch_draws = True
    show([hand("palm", 0.4, 0.4)], 0.4)
    assert not events(show([hand("point", 0.4, 0.4)], 1))           # only pinching makes a shape
    before = show([hand("palm", 0.4, 0.4)], 0.4)[-1].cursor
    start = show([hand("pinch", 0.41, 0.44)], 0.2)
    assert events(start) == [("down", "pinch")]
    first = next(g for g in start if g.event).cursor
    assert first == pytest.approx(before, abs=0.001)                # it starts where the hand pointed
    out = []
    for i in range(20):
        out += show([hand("pinch", 0.41 + i * .01, 0.44 + i * .005)])
    out += show([hand("pinch", 0.6, 0.535)], 2)                     # resting at the end is not an undo
    assert not any(g.event or g.fired for g in out) and out[-1].cursor[0] > first[0] + 0.1
    assert events(show([hand("palm", 0.6, 0.5)], 0.3)) == [("up", None)]


def test_excellent_sign_still_undoes_with_a_shape_tool(settings):
    show = Player(settings, "draw")
    show.e.pinch_draws = True
    show([hand("palm")], 0.4)
    out = show([hand("pinch")], 3, noise=0.001)
    assert [g.event for g in out if g.event] == ["down", "cancel"] and [g.fired for g in out if g.fired] == ["ok"]
    show([hand("palm")], 0.3)
    assert [g.fired for g in show([hand("pinch")], 1.5) if g.fired] == ["ok"]


def test_no_new_line_while_hands_come_together(settings):
    show = Player(settings, "draw")
    show([hand("palm", 0.3), hand("palm", 0.8, flip=True)], 0.3)
    out = []
    for i in range(10):
        k = i / 9
        out += show([hand("point", 0.3 + .18 * k), hand("palm", 0.8 - .28 * k, flip=True)])
    assert not any(g.event == "down" for g in out[3:])


def glide(show, pose, a, b, seconds, place=hand):
    n = round(seconds / DT)
    return [show([place(pose, a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n)])[0] for i in range(1, n + 1)]


def test_the_cursor_is_steady(settings):
    random.seed(1)
    show = Player(settings, "draw")
    show([hand("palm")], 1)
    still = [g.cursor[0] for g in show([hand("palm")], 3, noise=0.002)]
    assert max(still) - min(still) < 0.008                      # 15 pixels on a Full HD screen


def test_the_speed_is_always_the_same(settings):
    way = []
    for seconds in (0.4, 1.0, 3.0):
        show = Player(settings, "draw")
        a = show([hand("palm", 0.45)], 0.5)[-1].cursor[0]
        path = [g.cursor[0] for g in glide(show, "palm", (0.45, 0.5), (0.55, 0.5), seconds)]
        assert all(y >= x - 1e-9 for x, y in zip(path, path[1:]))       # never back, never a jump
        way.append(show([hand("palm", 0.55)], 0.8)[-1].cursor[0] - a)
    assert max(way) - min(way) < 0.006
    assert 0.7 * 0.1 / 0.62 < way[0] < 0.87 * 0.1 / 0.62        # a bit slower than it was at first


def test_going_on_after_lifting_the_hand_reaches_the_edge(settings):
    show = Player(settings, "draw")
    show([palm_at("palm", 0.5, 0.55)], 0.5)
    for _ in range(3):
        c = glide(show, "palm", (0.35, 0.55), (0.7, 0.55), 1, palm_at)[-1].cursor
        after = glide(show, "fist", (0.7, 0.55), (0.35, 0.55), 0.5, palm_at)[-1].cursor
        assert after == pytest.approx(c, abs=0.01)              # the closed hand goes back without the cursor
    assert after[0] > 0.98


def test_drawing_keeps_its_shape_at_any_speed(settings):
    lengths = []
    for seconds in (0.6, 2.5):
        show = Player(settings, "draw")
        show([hand("point", 0.4)], 0.1)
        show([hand("palm", 0.4)], 0.3)
        start = show([hand("point", 0.4)], 0.4)[-1].cursor[0]
        glide(show, "point", (0.4, 0.5), (0.6, 0.5), seconds)
        lengths.append(show([hand("point", 0.6)], 0.4)[-1].cursor[0] - start)
    assert lengths[0] == pytest.approx(lengths[1], rel=0.05) and lengths[0] > 0.1


def test_lower_cursor_speed_is_slower(settings):
    way = []
    for level in (10, 90):
        settings["cursor_speed"] = level
        show = Player(settings, "draw")
        a = show([hand("palm")], 0.5)[-1].cursor[0]
        way.append(glide(show, "palm", (0.5, 0.5), (0.58, 0.5), 1.5)[-1].cursor[0] - a)
    assert way[0] < 0.8 * way[1]


def test_three_fingers(settings):
    show = Player(settings, "draw")
    show([hand("palm")], 0.3)
    out = show([hand("three")], 2, noise=0.002)
    assert [g.fired for g in out if g.fired] == ["three"] and not events(out)
    show([hand("palm")], 0.3)
    assert not any(g.fired for g in show([hand("three")], 0.6))     # passing by is not enough
