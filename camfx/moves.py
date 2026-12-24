# SPDX-License-Identifier: GPL-3.0-or-later
"""The moves, as plain curves over time.

Distances are parts of the camera to subject distance and angles are angles, so the same curves fit a ring and a car.
Channels: lo log distance, ld log distance matched by the lens, lc log zoom, zr orbit, el elevation, pan turn on the spot,
rx ry shake in half frame widths, rz roll, tx ty tz shake shift in parts of the distance."""
import math
import numpy as np

CHANNELS = ("lo", "ld", "lc", "zr", "el", "pan", "rx", "ry", "rz", "tx", "ty", "tz")

KINDS = [
    ("PUSH", "Push In", "Glides closer to the subject. Stops before it touches", "FORWARD", 0),
    ("PULL", "Pull Out", "Glides back from the subject", "BACK", 1),
    ("ORBIT", "Orbit", "Circles around the subject", "ORIENTATION_GIMBAL", 2),
    ("SLIDE", "Slide", "Slides sideways in a straight line while the subject stays in place", "ARROW_LEFTRIGHT", 3),
    ("RISE", "Rise", "Lifts like a crane while the subject stays in place", "SORT_DESC", 4),
    ("DOLLY", "Dolly Zoom", "Moves in while the lens goes wide. The subject keeps its size, the background changes", "VIEW_CAMERA", 5),
    ("CRASH", "Crash Zoom", "Very fast lens zoom that snaps to a stop", "VIEWZOOM", 6),
    ("WHIP", "Whip Pan", "Very fast turn that lands on the subject", "FILE_REFRESH", 7),
    ("HANDHELD", "Handheld", "Loose, irregular motion of a camera held by a person. Goes on top of other moves", "VIEW_PAN", 8),
    ("IMPACT", "Impact Shake", "One hard knock that dies out. Goes on top of other moves", "FORCE_TURBULENCE", 9),
]
NAMES = {k[0]: k[1] for k in KINDS}
SHAKES = {"HANDHELD", "IMPACT"}
SECONDS = dict(PUSH=4, PULL=4, ORBIT=5, SLIDE=4, RISE=4, DOLLY=3, CRASH=0.5, WHIP=0.6, IMPACT=0.8, HANDHELD=10)

_LR = [("RIGHT", "Right", "Camera travels to its right", 0), ("LEFT", "Left", "Camera travels to its left", 1)]
_IO = [("IN", "In", "Camera moves closer, lens goes wide", 0), ("OUT", "Out", "Camera moves back, lens goes long", 1)]
DIRECTIONS = {
    "ORBIT": _LR,
    "SLIDE": _LR,
    "RISE": [("UP", "Up", "Camera goes up", 0), ("DOWN", "Down", "Camera goes down", 1)],
    "DOLLY": _IO,
    "CRASH": [("LAND", "In, to your framing", "Stays wide until Start, then snaps in to the picture you framed. Put it at the first frame or right after a cut", 0),
              ("IN", "In, past your framing", "Snaps from your picture to a detail in the middle", 1), ("OUT", "Out", "Zoom out", 2)],
    "WHIP": [("IN_LEFT", "In from left", "Looks away to the left until Start, then whips onto the subject. Put it at the first frame or right after a cut", 0),
             ("IN_RIGHT", "In from right", "Looks away to the right until Start, then whips onto the subject. Put it at the first frame or right after a cut", 1),
             ("ROUND", "Full turn", "Spins once around and lands back on the subject. Works in the middle of a shot", 2),
             ("OUT_LEFT", "Out to left", "Whips away from the subject and stays there. Put it right before a cut", 3),
             ("OUT_RIGHT", "Out to right", "Whips away from the subject and stays there. Put it right before a cut", 4)],
}
NO_DIRECTION = [("NONE", "None", "", 0)]
EASES = [("SMOOTH", "Smooth", "Starts and stops softly", 0), ("LINEAR", "Even", "Same speed all the way", 1),
         ("START", "Slow start", "Starts softly, ends at full speed", 2), ("END", "Slow end", "Starts at full speed, stops softly", 3),
         ("SNAP", "Snap", "Very fast, with a small settle at the end", 4)]


def ease(kind, t):
    t = np.clip(t, 0.0, 1.0)
    if kind == "LINEAR":
        return t
    if kind == "START":
        return t ** 2.2
    if kind == "END":
        return 1 - (1 - t) ** 2.2
    if kind == "SNAP":
        q = np.clip(t / 0.62, 0, 1)
        x = np.clip((t - 0.46) / 0.54, 0, 1)
        return q * q * q * (q * (6 * q - 15) + 10) + 0.4 * x * x * (1 - x) ** 2
    return t * t * t * (t * (6 * t - 15) + 10)


def _noise(t, freq, seed):
    """Smooth irregular curve, about -1 to 1, that does not repeat."""
    g = np.random.RandomState(seed & 0x7FFFFFFF).uniform(-1, 1, 8192)
    x = t * freq + (seed % 977) * 0.137
    i = np.floor(x).astype(np.int64)
    f = x - i
    u = f * f * f * (f * (6 * f - 15) + 10)
    return 2.0 * ((1 - u) * g[i % 8192] * f + u * g[(i + 1) % 8192] * (f - 1)) * 1.4


def closes_in(m):
    """Moves that make the subject bigger in the picture and could cut it off."""
    return m.kind == "PUSH" or m.kind == "DOLLY" and m.way != "OUT"


def amount(m, gain=1.0):
    """Size of a move in the units of its channel. Up to strength 1 the whole subject stays in the picture, above that it goes tighter."""
    s = m.strength
    if closes_in(m):
        s = min(s, 1.0) * m.fit + max(s - 1.0, 0.0)
    s *= gain
    k = m.kind
    return {"PUSH": -0.43 * s, "PULL": 0.43 * s, "ORBIT": math.radians(45) * s, "SLIDE": 0.36 * s, "RISE": math.radians(25) * s,
            "DOLLY": -0.60 * s, "CRASH": 0.80 * s, "WHIP": math.radians(80) * s}.get(k, s) * \
        (-1 if m.way in {"LEFT", "DOWN", "OUT"} else 1)


def goes_around(m):
    """Moves that show the subject from another side, where it can be wider or taller than in the user's own shot."""
    return m.kind in {"ORBIT", "SLIDE", "RISE"}


def away(m, p, gain=1.0):
    """How much of the step back is used at progress p. A full circle ends where it began."""
    if m.kind != "ORBIT":
        return gain * np.asarray(p, dtype=np.float64)
    turn = np.abs(amount(m, gain) * np.asarray(p, dtype=np.float64))
    if abs(amount(m)) > 2 * math.pi + 1e-6:
        turn = np.minimum(turn, math.pi)
    return np.sin(turn / 2)


def reach(m):
    """Where a move that closes in ends at strength 1, before it is made to fit."""
    return {"PUSH": {"lo": -0.43}, "DOLLY": {"ld": -0.60}}[m.kind]


def describe(m):
    a = amount(m, m.gain)
    k = m.kind
    if closes_in(m):
        a = (amount(m) - m.back) * m.gain
    a *= m.real
    if k in {"PUSH", "PULL"}:
        return f"{abs(math.exp(a) - 1) * 100:.0f}% {'further away' if k == 'PULL' else 'closer'}"
    if k in {"ORBIT", "RISE"}:
        return f"{abs(math.degrees(a)):.0f} degrees"
    if k == "SLIDE":
        return f"{abs(a) * 100:.0f}% of the distance"
    if k == "DOLLY":
        return f"{abs(math.exp(a) - 1) * 100:.0f}% {'further away' if m.way == 'OUT' else 'closer'}, lens matched"
    if k == "CRASH":
        return f"{math.exp(a):.1f}x zoom" + (", ends on your framing" if m.way == "LAND" else "")
    if k == "WHIP":
        return "360 degrees" if m.way == "ROUND" else f"{math.degrees(a):.0f} degrees"
    return ""


def describe_back(m):
    """What the camera adds by itself to keep the subject in the picture."""
    if closes_in(m):
        back, text = m.back, "Starts {:.0f}% further back to have room"
    elif goes_around(m):
        back, text = m.back * float(np.max(away(m, np.linspace(0, 1, 33), m.gain))), "Steps back {:.0f}% to keep all of it in"
    else:
        return ""
    back = (math.exp(back) - 1) * 100
    return text.format(back) if back >= 0.5 else ""


def parts(m, p, gain=1.0):
    """Channel values of a non-shake move at progress p."""
    a, k = amount(m, gain), m.kind
    if closes_in(m):
        return {"lo" if k == "PUSH" else "ld": a * p + m.back * (1 - gain * p)}
    if k == "PULL":
        return {"lo": a * p}
    if k == "ORBIT":
        return {"zr": a * p, "lo": m.back * away(m, p, gain)}
    if k == "SLIDE":
        th = np.arctan(a * p)
        return {"zr": th, "lo": m.back * away(m, p, gain) - np.log(np.cos(th))}
    if k == "RISE":
        return {"el": a * p, "lo": m.back * away(m, p, gain)}
    if k == "DOLLY":
        return {"ld": a * p}
    if k == "CRASH":
        return {"lc": a * (p - 1) if m.way == "LAND" else a * p}
    if k == "WHIP":
        a = abs(a)
        return {"pan": {"IN_LEFT": a * (1 - p), "IN_RIGHT": -a * (1 - p), "OUT_LEFT": a * p, "OUT_RIGHT": -a * p}.get(m.way, 2 * math.pi * p)}
    return {}


def _handheld(m, f, fps, first, last):
    t = (f - m.start) / fps
    n = m.length / fps
    s, q = m.strength, m.seed * 131
    fade = min(0.5, n / 3)
    env = np.where((t >= 0) & (t <= n), 1.0, 0.0)
    if m.start > first:
        env = env * ease("SMOOTH", t / fade)
    if m.start + m.length < last:
        env = env * ease("SMOOTH", (n - t) / fade)
    lively = 0.7 + 0.5 * np.abs(_noise(t, 0.21, q + 9))      # calmer and busier moments
    drift = [_noise(t, 0.33, q + 1), _noise(t, 0.29, q + 2)]
    late = [_noise(t - 0.16, 0.33, q + 1), _noise(t - 0.16, 0.29, q + 2)]   # the body follows the turn a little later
    sway = [_noise(t, 1.05, q + 3), _noise(t, 1.22, q + 4)]
    fine = [_noise(t, 4.6, q + 5), _noise(t, 5.3, q + 6)]
    e = env * s
    return {
        "ry": e * (0.058 * drift[0] + lively * (0.0190 * sway[0] + 0.0038 * fine[0])),
        "rx": e * (0.047 * drift[1] + lively * (0.0200 * sway[1] + 0.0044 * fine[1])),
        "rz": e * np.radians(0.42 * _noise(t, 0.37, q + 7) + 0.10 * lively * _noise(t, 1.6, q + 8)),
        "tx": e * (0.0048 * late[0] + 0.0028 * _noise(t, 0.52, q + 10)),
        "ty": e * (-0.0036 * late[1] + 0.0030 * _noise(t, 0.61, q + 11)),
        "tz": e * 0.0035 * _noise(t, 0.44, q + 12),
    }


def _impact(m, f, fps):
    t = (f - m.start) / fps
    n = max(m.length / fps, 1e-6)
    x = np.clip(t / n, 0, 1)
    env = np.where(t > 0, np.exp(-4.0 * x) * (1 - x) ** 1.5, 0.0) * m.strength
    q = m.seed * 131
    kick = np.exp(-t.clip(0) * 9)
    return {
        "rx": env * (0.075 * kick * np.cos(2 * math.pi * 5.5 * t) + 0.075 * _noise(t, 8.0, q + 21)),
        "ry": env * 0.085 * _noise(t, 7.1, q + 22),
        "rz": env * np.radians(3.4) * _noise(t, 6.3, q + 23),
        "tx": env * 0.012 * _noise(t, 6.7, q + 24),
        "ty": env * (-0.014 * kick + 0.010 * _noise(t, 7.4, q + 25)),
        "tz": env * 0.008 * _noise(t, 5.9, q + 26),
    }


def bake(items, fps, first, last):
    """All moves together, one value per frame. Returns the frames and the channels that are in use."""
    if not items:
        return None, {}
    a = min(m.start for m in items) - 1
    b = max(m.start + m.length for m in items) + 1
    f = np.arange(a, b + 1, dtype=np.float64)
    out = {}
    for m in items:
        if m.kind == "HANDHELD":
            add = _handheld(m, f, fps, first, last)
        elif m.kind == "IMPACT":
            add = _impact(m, f, fps)
        else:
            add = parts(m, ease(m.ease, (f - m.start) / max(m.length, 1)), m.gain)
        for k, v in add.items():
            out[k] = out.get(k, 0.0) + v
    return f, {k: v for k, v in out.items() if np.any(np.abs(v) > 1e-12)}
