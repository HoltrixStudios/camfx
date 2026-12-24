# SPDX-License-Identifier: GPL-3.0-or-later
"""Lens and frame arithmetic. No Blender data is changed here."""
import math


def display_ratio(render):
    x = render.resolution_x * render.pixel_aspect_x
    y = render.resolution_y * render.pixel_aspect_y
    return x / max(y, 1e-9)


def frame_mm(data, ratio):
    """Width and height of the part of the sensor that ends up in the picture."""
    fit = data.sensor_fit
    if fit == "HORIZONTAL" or (fit == "AUTO" and ratio >= 1):
        w = data.sensor_width
        return w, w / ratio
    h = data.sensor_height if fit == "VERTICAL" else data.sensor_width
    return h * ratio, h


def crop(sensor, ratio):
    """Largest frame of this shape inside the sensor. A tall frame means the camera is turned on its side."""
    sw, sh = sensor
    if ratio < 1:
        sw, sh = sh, sw
    w = min(sw, sh * ratio)
    return w, w / ratio


def fit_size(size, pixel_aspect, ratio):
    """Render size of this shape that is never larger than the size the user had."""
    x, y = size
    r = ratio / pixel_aspect
    if x / y > r:
        w, h = y * r, y
    else:
        w, h = x, x / r
    return max(4, 2 * round(w / 2)), max(4, 2 * round(h / 2))


def blur_limit(w, h):
    """Largest blur spot, in metres on the sensor, that still reads as sharp."""
    return math.hypot(w, h) / 1500.0 / 1000.0


def sharp_depth(lens, fstop, dist, limit):
    """Depth of the sharp zone. Same lens model as Blender's own depth of field."""
    f = lens / 1000.0
    x = fstop * limit * dist / (f * f)
    return math.inf if x >= 1 else 2 * dist * x / (1 - x * x)


def fstop_for_depth(lens, depth, dist, limit):
    f = lens / 1000.0
    x = (math.sqrt(dist * dist + depth * depth) - dist) / max(depth, 1e-12)
    return x * f * f / (limit * max(dist, 1e-9))


def stops(fstop, iso, shutter, fstop0, iso0, shutter0):
    """How many stops brighter than the starting exposure. Shutter is the x of 1/x."""
    return math.log2((shutter0 / shutter) * (iso / iso0) * (fstop0 / fstop) ** 2)
