# SPDX-License-Identifier: GPL-3.0-or-later
"""Scene settings CamFX changes, with the user's own value kept beside each one."""
import json
import bpy
from . import look, older, optics
from .rig import animated, is_live

PATHS = ("render.resolution_x", "render.resolution_y", "render.use_motion_blur", "render.motion_blur_shutter",
         "view_settings.exposure", "view_settings.use_white_balance", "view_settings.white_balance_temperature",
         "render.use_compositing")
ABSENT = PATHS[5:7] if older.own_warmth() else ()       # Blender 4.2 has no white balance: there the look does it


def _get(scene, path):
    return scene.path_resolve(path)


def _set(scene, path, value):
    a, b = path.split(".")
    setattr(getattr(scene, a), b, value)


def _same(a, b):
    return a == b or (isinstance(a, float) or isinstance(b, float)) and abs(a - b) <= 1e-5 * max(1.0, abs(a), abs(b))


def _saved(scene):
    return json.loads(scene.camfx.saved or "{}")


def own(scene, path, saved=None):
    """The user's value. If the setting was changed after CamFX wrote it, the new value is the user's."""
    saved = _saved(scene) if saved is None else saved
    now = _get(scene, path)
    if path in saved and _same(now, saved[path][1]):
        return saved[path][0]
    return now


def user_size(scene):
    s = _saved(scene)
    r = scene.render
    x, y = own(scene, PATHS[0], s), own(scene, PATHS[1], s)
    # one side changed by hand means both numbers on screen are the user's
    if PATHS[0] in s and not (_same(r.resolution_x, s[PATHS[0]][1]) and _same(r.resolution_y, s[PATHS[1]][1])):
        x, y = r.resolution_x, r.resolution_y
    return (x, y), r.pixel_aspect_x / r.pixel_aspect_y


def write(scene, wants):
    saved = _saved(scene)
    size, _ = user_size(scene)
    mine = {PATHS[0]: size[0], PATHS[1]: size[1]}
    for path in [p for p in PATHS if p not in ABSENT]:
        base = mine.get(path, own(scene, path, saved))
        new = wants.get(path, base)
        if animated(scene, path):
            saved.pop(path, None)
            continue
        if not _same(_get(scene, path), new):
            _set(scene, path, new)
        if path in wants and (not _same(new, base) or path in PATHS[:2]):
            saved[path] = [base, _get(scene, path)]
        else:
            saved.pop(path, None)
    if PATHS[0] in saved and _same(*saved[PATHS[0]]) and _same(*saved[PATHS[1]]):
        del saved[PATHS[0]], saved[PATHS[1]]
    text = json.dumps(saved) if saved else ""
    if scene.camfx.saved != text:
        scene.camfx.saved = text


def live_cams(scene):
    return [o for o in scene.objects if o.type == "CAMERA" and is_live(o)]


def leads(cam, scene, take):
    """The scene has one frame shape and one exposure, so one camera decides: the last one the user worked on."""
    now = scene.camfx.owner
    if take or not now or now not in scene.objects or not is_live(scene.objects[now]):
        if now != cam.name:
            scene.camfx.owner = cam.name
        return True
    return now == cam.name


def apply(cam, scene, ratio):
    fx = cam.camfx
    wants = {}
    size, pa = user_size(scene)
    if abs(size[0] * pa / size[1] - ratio) > 2e-3 * ratio:
        wants[PATHS[0]], wants[PATHS[1]] = optics.fit_size(size, pa, ratio)
    fps = scene.render.fps / scene.render.fps_base
    if fx.motion_blur:
        wants[PATHS[2]] = True
        wants[PATHS[3]] = max(0.01, fps / shutter(fx, fps))
    if not fx.keep_brightness:
        wants[PATHS[4]] = max(-32.0, min(32.0, own(scene, PATHS[4]) + optics.stops(fx.fstop, fx.iso, shutter(fx, fps), fx.fstop0, fx.iso0, shutter(fx, fps, True))))
    if fx.own_warmth and not ABSENT:
        wants[PATHS[5]], wants[PATHS[6]] = True, fx.warmth
    if wants_look(fx) or warms(fx):
        wants[PATHS[7]] = True
    write(scene, wants)


def shutter(fx, fps, start=False):
    """1/x of a second. A 180 degree shutter follows the frame rate until the user sets a speed."""
    v = fx.shutter0 if start else fx.shutter
    return 2.0 * fps if fx.shutter_auto and v == fx.shutter0 else max(v, 0.01)


def wants_look(fx):
    return fx.on and not fx.lens_only and any(abs(a - b) > 1e-6 for a, b in zip(look.values(fx), look.NEUTRAL))


def warms(fx):
    return bool(ABSENT) and fx.on and fx.own_warmth


def _cuts(scene):
    """(first frame, camera) for every camera marker, or just the scene camera."""
    marks = {}
    for m in scene.timeline_markers:
        if m.camera:
            marks.setdefault(m.frame, m.camera)         # of two on the same frame Blender takes the first
    return sorted(marks.items(), key=lambda x: x[0]) or [(None, scene.camera)]


def sync_look(scene):
    """Puts the look in the compositor, follows the camera cuts, or takes it out when nobody uses it."""
    if not any(wants_look(o.camfx) or warms(o.camfx) for o in live_cams(scene)):
        look.take_out(scene)
        return ""
    problem = look.put_in(scene)
    if not problem:
        rows, warm = [], ()
        if ABSENT:
            first = scene.objects.get(scene.camfx.owner)
            warm = older.warmth(first.camfx.warmth) if first and warms(first.camfx) else older.SAME
        for frame, cam in _cuts(scene):
            ok = is_live(cam) and wants_look(cam.camfx)
            rows.append((frame, (look.values(cam.camfx) if ok else look.NEUTRAL[:look.COUNT]) + warm))
        look.write(scene, rows)
    if scene.camfx.note != problem:
        scene.camfx.note = problem
    return problem


def cut_signature(scene):
    return json.dumps([[f, c.name if c else ""] for f, c in _cuts(scene)])


def release(cam, scene):
    from .rig import refresh
    left = [o for o in live_cams(scene) if o != cam]
    if left:
        if scene.camfx.owner not in {o.name for o in left}:
            refresh(scene.camera if scene.camera in left else left[0], scene, lead=True)
        else:
            sync_look(scene)
        return
    saved = _saved(scene)
    own_size = user_size(scene)[0] == (scene.render.resolution_x, scene.render.resolution_y)       # asked before one side is back
    for path in PATHS:
        if path in saved and not animated(scene, path):
            if path in PATHS[:2] and own_size:
                continue
            if _same(_get(scene, path), saved[path][1]):
                _set(scene, path, saved[path][0])
    look.take_out(scene)
    look.restore_views(scene)
    for p in ("saved", "owner", "note", "cuts", "views", "views_own", "hidden"):
        scene.camfx.property_unset(p)
