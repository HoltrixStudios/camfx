# SPDX-License-Identifier: GPL-3.0-or-later
"""Keeps CamFX in step when the user changes something outside its panel. Pictures do not depend on this: what was
worked out last is stored in the file."""
import bpy
from bpy.app.handlers import persistent
from . import look, rig, scene_state

_busy = False
_later = set()
_used = {}


def _rendering():
    try:
        return bpy.app.is_job_running("RENDER")
    except (AttributeError, TypeError):
        return False


def _playing():
    wm = bpy.context.window_manager
    return any(w.screen.is_animation_playing for w in wm.windows) if wm else False


def _flush():
    global _busy
    if _rendering() or _playing():
        return 0.25 if _later else None
    todo = list(_later)
    _later.clear()
    _busy = True
    try:
        for cam_name, scene_name in todo:
            cam, scene = bpy.data.objects.get(cam_name), bpy.data.scenes.get(scene_name)
            if cam and scene and rig.is_live(cam) and cam.name in scene.objects:
                rig.refresh(cam, scene)
    finally:
        _busy = False
    return None


def _soon(cam, scene):
    _later.add((cam.name, scene.name))
    if not bpy.app.background and not bpy.app.timers.is_registered(_flush):
        bpy.app.timers.register(_flush, first_interval=0.25)


def _copies(cams):
    """Cameras that were duplicated and still use the helpers of the first one."""
    seen = set()
    for cam in sorted(cams, key=rig.is_copy):
        k = cam.camfx.k
        if k in seen or rig.is_copy(cam):
            yield cam
            continue
        seen.add(k)
        if k.get("cfx_cam") != cam.name:
            k["cfx_cam"] = cam.name


def sync(scene, dg=None):
    global _busy
    if _busy or rig.quiet.depth:
        return
    cams = [o for o in scene.objects if o.type == "CAMERA" and o.camfx.on]
    if not cams and not scene.camfx.owner and scene.get(look.HOST) is None:
        return
    _busy = True
    try:
        _sync(scene, dg, cams)
    finally:
        _busy = False


def _sync(scene, dg, cams):
    quietly = _rendering() or _playing()
    if not quietly:
        for cam in list(_copies([c for c in cams if rig.is_live(c)])):
            rig.adopt(cam, scene)
    cams = [c for c in cams if rig.is_live(c)]
    if not cams:
        if not quietly:
            scene_state.release(None, scene)
        return
    moved = {u.id.original for u in dg.updates if isinstance(u.id, bpy.types.Object) and (u.is_updated_transform or u.is_updated_geometry)} if dg and not quietly else set()
    for cam in cams:
        fx = cam.camfx
        if dg:
            was = fx.lost
            if rig.let_go(cam, scene, dg) and not was:
                rig.refresh(cam, scene, full=False)
        if not quietly:
            if rig.mirror(cam) or (moved and any(o in moved for o in rig.subjects(cam, scene))):
                _soon(cam, scene)
            if scene.camfx.owner not in scene.objects:
                scene_state.leads(cam, scene, False)
        if fx.sig != rig.signature(cam, scene):
            rig.refresh(cam, scene, full=not quietly)
    now = scene_state.cut_signature(scene)
    if scene.camfx.cuts != now:
        scene.camfx.cuts = now
        scene_state.sync_look(scene)


@persistent
def on_update(scene, dg):
    sync(scene, dg)


@persistent
def on_frame(scene, _dg=None):
    global _busy
    if _busy or rig.quiet.depth:
        return
    _busy = True
    try:
        for cam in [o for o in scene.objects if o.type == "CAMERA" and rig.is_live(o)]:
            if cam.camfx.sig != rig.signature(cam, scene):
                rig.refresh(cam, scene, full=False)
    finally:
        _busy = False


@persistent
def on_load(*_):
    _later.clear()
    _used.clear()
    look._closed.clear()
    look._turned.clear()
    if look.remake():           # saved by another Blender version
        for s in bpy.data.scenes:
            for cam in scene_state.live_cams(s):
                rig.refresh(cam, s, full=False)


@persistent
def before_undo(*_):
    _used.clear()
    _used.update({s.session_uid: (s.camfx.views, s.camfx.views_own) for s in bpy.data.scenes if s.camfx.owner})


@persistent
def after_undo(*_):
    """When undo or redo brings CamFX back or takes it off, the 3D views follow."""
    for s in bpy.data.scenes:
        was = s.session_uid in _used
        if s.camfx.owner and not was:
            look.open_views(s)
        elif was and not s.camfx.owner and _used[s.session_uid][0]:
            look.close_views(s, _used[s.session_uid][1])


HOOKS = (("depsgraph_update_post", on_update), ("frame_change_pre", on_frame), ("render_init", on_frame), ("load_post", on_load),
         ("undo_pre", before_undo), ("redo_pre", before_undo), ("undo_post", after_undo), ("redo_post", after_undo))


def register():
    for name, fn in HOOKS:
        lst = getattr(bpy.app.handlers, name)
        if fn not in lst:
            lst.append(fn)


def unregister():
    for name, fn in HOOKS:
        lst = getattr(bpy.app.handlers, name)
        if fn in lst:
            lst.remove(fn)
    if bpy.app.timers.is_registered(_flush):
        bpy.app.timers.unregister(_flush)
    _later.clear()
