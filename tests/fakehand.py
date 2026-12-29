"""Builds believable 21-point hands so that gestures can be tested without a camera."""
ASPECT, S = 16 / 9, 0.22       # S: palm length as a share of the picture height
MCP = {"index": (-.30, -.95), "middle": (-.05, -1.0), "ring": (.18, -.93), "pinky": (.40, -.80)}
LEAN = {"index": -.18, "middle": .10, "ring": .1, "pinky": .2}
UP = {"palm": list(MCP), "pinch": ["middle", "ring", "pinky"], "pinch_l": [], "corner": ["index"], "point": ["index"],
      "peace": ["index", "middle"], "joined": ["index", "middle"], "three": ["index", "middle", "ring"], "rock": ["index", "pinky"], "thumb": [], "fist": []}


def hand(pose, x=0.5, y=0.5, flip=False, size=S, down=False):
    """x, y: where the index fingertip is in the camera picture, 0..1. flip: the other hand. down: upside down."""
    p = [(0, 0), (-.3, -.2), (-.5, -.45), (-.65, -.7), (-.8, -.9)]
    for name, (mx, my) in MCP.items():
        dx = LEAN[name]
        if name in UP[pose]:
            p += [(mx, my), (mx + dx * .5, my - .45), (mx + dx * .8, my - .7), (mx + dx, my - .95)]
        else:
            p += [(mx, my), (mx, my - .35), (mx, my - .1), (mx, my + .2)]
    if pose in ("pinch", "pinch_l"):
        p[6:9] = [(-.42, -1.35), (-.58, -1.35), (-.66, -1.15)]
        p[3:5] = [(-.6, -.8), (-.68, -1.05)]
    if pose == "corner":
        p[3:5] = [(-.85, -.75), (-1.1, -.95)]
    if pose == "thumb":
        p[3:5] = [(-.45, -1.35), (-.45, -1.8)]
    if pose in ("peace", "fist", "point", "joined", "three", "rock"):
        p[3:5] = [(-.3, -.6), (-.05, -.6)]
    if pose == "joined":
        p[10:13] = [(-.12, -1.45), (-.18, -1.7), (-.27, -1.95)]
    p = [(-a if flip else a, -b if down else b) for a, b in p]
    tx, ty = p[8]
    return [(x + (a - tx) * size / ASPECT, y + (b - ty) * size) for a, b in p]
