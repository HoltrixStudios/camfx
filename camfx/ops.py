# SPDX-License-Identifier: GPL-3.0-or-later
import bpy
from bpy.props import EnumProperty, FloatVectorProperty
from bpy_extras import view3d_utils
from mathutils import Vector
from . import look, moves, optics, rig, scene_state, space
from .cameras import CAMERAS


def camera_of(context):
    """The selected camera, or the scene camera."""
    ob = context.view_layer.objects.active if context.view_layer else None
    if ob and ob.type == "CAMERA" and ob.select_get():
        return ob
    cam = context.scene.camera
    return cam if cam and cam.type == "CAMERA" else None


def problem(cam):
    """One plain sentence when CamFX cannot work on this camera."""
    if not cam:
        return "No camera in this scene. Add one with Shift A, Camera"
    if cam.library or cam.override_library:
        return "This camera is linked from another file. Make it local first"
    if rig.user_data(cam).type != "PERSP":
        return "CamFX needs a normal lens. Set the camera's Lens Type to Perspective"
    return ""


def start(context, cam):
    """First use on this camera: working copy, helpers and a subject."""
    if rig.is_live(cam):
        return
    scene = context.scene
    context.view_layer.update()
    dg = context.evaluated_depsgraph_get()
    mat = space.world(cam, dg)
    data = cam.data
    (size, pa) = scene_state.user_size(scene)
    w, h = optics.frame_mm(data, size[0] * pa / size[1])
    obs = [cam.camfx.subject] if cam.camfx.subject else space.find_subject(
        scene, cam, dg, mat, [o for o in context.selected_objects if o.type != "CAMERA"], (w / 2 / data.lens, h / 2 / data.lens))
    fps = scene.render.fps / scene.render.fps_base
    rig.build(cam)
    fx = cam.camfx
    with rig.quiet():
        fx.lens, fx.fstop, fx.fstop0 = data.lens, max(0.1, data.dof.aperture_fstop), max(0.1, data.dof.aperture_fstop)
        fx.focus = "KEEP"
        fx.shutter = fx.shutter0 = 2 * fps
        fx.motion_blur = False
        v = scene.view_settings
        fx.warmth = v.white_balance_temperature if getattr(v, "use_white_balance", False) else 6500
        fx.pull_start = scene.frame_start
    rig.set_subject(cam, obs)
    rig.judge(cam, scene, guessed=not any(o.select_get() for o in obs))


class _Op:
    bl_options = {"REGISTER", "UNDO"}

    def target(self, context):
        cam = camera_of(context)
        text = problem(cam)
        if text:
            self.report({"WARNING"}, text)
            return None
        if rig.is_copy(cam):
            rig.adopt(cam, context.scene)
        return cam

    def execute(self, context):
        cam = self.target(context)
        return self.run(context, cam, context.scene) if cam else {"CANCELLED"}


class CAMFX_OT_apply(_Op, bpy.types.Operator):
    bl_idname = "camfx.apply"
    bl_label = "Apply"
    bl_description = "Turn your camera into this one. Your keyframes stay, and Remove brings everything back"

    def run(self, context, cam, scene):
        first = not (cam.camfx.on and cam.camfx.preset)      # a move or a focus may have come first: they bring no look
        start(context, cam)
        fx = cam.camfx
        c = CAMERAS[fx.pick]
        if first and not scene.camfx.hidden:
            look.switch_on(scene)
            if context.area and context.area.type == "VIEW_3D":
                look.turn(context.space_data, scene)
        data = rig.user_data(cam)
        with rig.quiet():
            fx.preset = fx.pick
            fx.lens, fx.own_lens, fx.lens_auto = c["lens"], True, True
            for name, value in c["look"].items():
                setattr(fx, name, value)
            fx.amount = 1.0
            fx.iso = fx.iso0 = c["iso"]
            fps = scene.render.fps / scene.render.fps_base
            fx.shutter = fx.shutter0 = c["shutter"] or 2 * fps
            fx.shutter_auto = not c["shutter"]
            fx.motion_blur = True
            if data.dof.use_dof and fx.focus in {"KEEP"}:
                fx.fstop = fx.fstop0 = max(0.1, data.dof.aperture_fstop)
                fx.own_fstop = False
            else:
                if fx.focus == "KEEP":
                    fx.focus = "SUBJECT"
                fx.fstop, fx.own_fstop = c["fstop"], True
        rig.make_room(cam, scene)
        rig.refresh(cam, scene, lead=True)
        if fx.own_fstop:
            context.view_layer.update()
            _cover_subject(cam, scene)
        if fx.note:
            self.report({"INFO"}, fx.note)
        elif scene.camfx.note:
            self.report({"WARNING"}, scene.camfx.note)
        return {"FINISHED"}


def _cover_subject(cam, scene):
    """Up close a real lens blurs most of a product. Close the f-stop until the front half of it is sharp, up to f/22."""
    from .props import _optics
    fx = cam.camfx
    depth = 1.8 * min(fx.half)
    with rig.quiet():
        if depth > 0:
            unit, limit, dist = _optics(cam)
            n = optics.fstop_for_depth(cam.data.lens, depth, dist, limit) / unit
            fx.fstop = max(fx.fstop, min(22.0, n))
        fx.fstop0 = fx.fstop
    rig.refresh(cam, scene, full=False, lead=True)


class CAMFX_OT_remove(_Op, bpy.types.Operator):
    bl_idname = "camfx.remove"
    bl_label = "Remove"
    bl_description = "Take CamFX off this camera and put everything back as it was"

    def execute(self, context):
        cam = camera_of(context)
        if not cam or not cam.camfx.on:
            self.report({"WARNING"}, "This camera has no CamFX on it")
            return {"CANCELLED"}
        if rig.is_copy(cam):
            rig.adopt(cam, context.scene)
        rig.remove(cam)
        if not scene_state.live_cams(context.scene):
            look.turn_back()
        context.view_layer.update()
        return {"FINISHED"}


# ---------------------------------------------------------------- moves
def _fill(m, kind, start_at, scene, first):
    fps = scene.render.fps / scene.render.fps_base
    with rig.quiet():
        m.kind = kind
        m.start = start_at
        n = max(2, round(moves.SECONDS[kind] * fps))
        left = scene.frame_end - start_at
        if kind == "HANDHELD":
            n = max(left, 2)
        elif left >= 0.3 * fps:
            n = min(n, left)
        m.length = n
        m.strength = 1.0
        m.gain = m.fit = m.real = 1.0
        m.back = 0.0
        m.ease = "SNAP" if kind in {"CRASH", "WHIP"} else "SMOOTH"
        ways = moves.DIRECTIONS.get(kind, moves.NO_DIRECTION)
        m.way = ways[0][0] if first else {"WHIP": "ROUND", "CRASH": "IN"}.get(kind, ways[0][0])


class CAMFX_OT_move_apply(_Op, bpy.types.Operator):
    bl_idname = "camfx.move_apply"
    bl_label = "Apply Move"
    bl_description = "Use this move. It replaces the selected move, and a shake goes on top of it"

    def run(self, context, cam, scene):
        start(context, cam)
        fx = cam.camfx
        kind = fx.move_pick
        i = next((i for i, m in enumerate(fx.moves) if m.kind == kind), None)
        if i is None and kind not in moves.SHAKES and 0 <= fx.active < len(fx.moves) and fx.moves[fx.active].kind not in moves.SHAKES:
            i = fx.active
        if i is None and kind not in moves.SHAKES:
            i = next((i for i, m in enumerate(fx.moves) if m.kind not in moves.SHAKES), None)
        if i is None:
            m = fx.moves.add()
            i = len(fx.moves) - 1
            at = scene.frame_start
            with rig.quiet():
                m.seed = 1 + i
        else:
            m, at = fx.moves[i], fx.moves[i].start
        _fill(m, kind, at, scene, at <= scene.frame_start)
        fx.active = i
        rig.refresh(cam, scene, lead=True)
        if fx.note:
            self.report({"INFO"}, fx.note)
        return {"FINISHED"}


class CAMFX_OT_move_after(_Op, bpy.types.Operator):
    bl_idname = "camfx.move_after"
    bl_label = "Add After"
    bl_description = "Add this move so that it starts when the last one ends"

    def run(self, context, cam, scene):
        start(context, cam)
        fx = cam.camfx
        ends = [m.start + m.length for m in fx.moves if m.kind not in moves.SHAKES]
        at = max(ends) if ends else scene.frame_start
        m = fx.moves.add()
        with rig.quiet():
            m.seed = len(fx.moves)
        _fill(m, fx.move_pick, at, scene, not ends)
        fx.active = len(fx.moves) - 1
        rig.refresh(cam, scene, lead=True)
        if fx.note:
            self.report({"INFO"}, fx.note)
        return {"FINISHED"}


class CAMFX_OT_move_remove(_Op, bpy.types.Operator):
    bl_idname = "camfx.move_remove"
    bl_label = "Remove Move"
    bl_description = "Take out the selected move"

    def run(self, context, cam, scene):
        fx = cam.camfx
        if not rig.is_live(cam) or not 0 <= fx.active < len(fx.moves):
            return {"CANCELLED"}
        fx.moves.remove(fx.active)
        fx.active = max(0, min(fx.active, len(fx.moves) - 1))
        rig.refresh(cam, scene, lead=True)
        return {"FINISHED"}


# ---------------------------------------------------------------- subject and focus
class CAMFX_OT_subject(_Op, bpy.types.Operator):
    bl_idname = "camfx.subject"
    bl_label = "Use Selected"
    bl_description = "Make the selected objects the subject. With nothing selected, CamFX finds what the camera looks at"

    def run(self, context, cam, scene):
        start(context, cam)
        fx = cam.camfx
        obs = [o for o in context.selected_objects if o.type != "CAMERA"]
        dg = context.evaluated_depsgraph_get()
        guessed = not obs
        if obs:
            obs = [o for o in obs if not any(p in obs for p in space._parents(o))]
        else:
            data = rig.user_data(cam)
            (size, pa) = scene_state.user_size(scene)
            w, h = optics.frame_mm(data, size[0] * pa / size[1])
            obs = space.find_subject(scene, cam, dg, rig.user_matrix(cam, dg), (), (w / 2 / data.lens, h / 2 / data.lens))
        if not obs:
            self.report({"WARNING"}, "The camera does not look at anything. Select your object and press again")
            return {"CANCELLED"}
        with rig.quiet():
            fx.lost = False
        rig.set_subject(cam, obs)
        inside = rig.judge(cam, scene, guessed) and not guessed
        rig.refresh(cam, scene, lead=True)
        if inside:
            fx.note = rig.INSIDE
        return {"FINISHED"}


class CAMFX_OT_focus(_Op, bpy.types.Operator):
    bl_idname = "camfx.focus"
    bl_label = "Click to Focus"
    bl_description = "Click something in the view to focus on it. The focus follows that object"

    slot: EnumProperty(items=[("ONE", "Focus", ""), ("A", "A", ""), ("B", "B", "")], options={"SKIP_SAVE", "HIDDEN"})
    origin: FloatVectorProperty(size=3, options={"SKIP_SAVE", "HIDDEN"})
    direction: FloatVectorProperty(size=3, options={"SKIP_SAVE", "HIDDEN"})

    @classmethod
    def description(cls, _context, props):
        return {"A": "Click the spot where the focus starts", "B": "Click the spot where the focus ends"}.get(props.slot, cls.bl_description)

    def invoke(self, context, _event):
        if not self.target(context):
            return {"CANCELLED"}
        if not context.area or context.area.type != "VIEW_3D":
            self.report({"WARNING"}, "Use this in the 3D view")
            return {"CANCELLED"}
        context.window.cursor_modal_set("EYEDROPPER")
        context.workspace.status_text_set("Click what should be sharp. Esc to cancel")
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _end(self, context):
        context.window.cursor_modal_restore()
        context.workspace.status_text_set(None)

    def modal(self, context, event):
        if event.type in {"ESC", "RIGHTMOUSE"}:
            self._end(context)
            return {"CANCELLED"}
        if event.type == "LEFTMOUSE" and event.value == "PRESS":
            self._end(context)
            for region in context.area.regions if context.area else ():
                x, y = event.mouse_x - region.x, event.mouse_y - region.y
                if region.type == "WINDOW" and 0 <= x < region.width and 0 <= y < region.height:
                    view = context.area.spaces.active.region_3d
                    self.origin = view3d_utils.region_2d_to_origin_3d(region, view, (x, y))
                    self.direction = view3d_utils.region_2d_to_vector_3d(region, view, (x, y))
                    return self.execute(context)
            return {"CANCELLED"}
        return {"PASS_THROUGH"} if event.type in {"MIDDLEMOUSE", "WHEELUPMOUSE", "WHEELDOWNMOUSE"} else {"RUNNING_MODAL"}

    def run(self, context, cam, scene):
        d = Vector(self.direction)
        if d.length < 1e-9:
            self.report({"WARNING"}, "Click on an object in the 3D view")
            return {"CANCELLED"}
        start(context, cam)
        dg = context.evaluated_depsgraph_get()
        o = Vector(self.origin)
        ok, loc, _n, _i, ob, _m = scene.ray_cast(dg, o, d.normalized())
        if not ok:
            self.report({"WARNING"}, "Nothing there to focus on. Click on an object")
            return {"CANCELLED"}
        fx = cam.camfx
        ob = ob.original or ob
        with rig.quiet():
            if self.slot != "B":
                rig.attach(fx.f1, ob, loc, dg)
            if self.slot != "A":
                rig.attach(fx.f2, ob, loc, dg)
            fx.focus = "POINT" if self.slot == "ONE" else "PULL"
            if not fx.own_fstop:
                fx.own_fstop = not rig.animated(rig.user_data(cam), "dof.aperture_fstop")
        rig.refresh(cam, scene, lead=True)
        if self.slot == "A" and fx.f2.get("spot") is None:
            self.report({"INFO"}, "Now pick B")
        return {"FINISHED"}


class CAMFX_OT_view_look(bpy.types.Operator):
    bl_idname = "camfx.view_look"
    bl_label = "Show Look in View"
    bl_description = "Show grain, bend and colour in the 3D view. Works in Material Preview and Rendered mode, looking through the camera"

    def execute(self, context):
        on = look.showing()
        for s in look.views():
            s.use_compositor = "DISABLED" if on else "CAMERA"
        context.scene.camfx.views, context.scene.camfx.hidden = not on, on
        return {"FINISHED"}


class CAMFX_OT_show_look(bpy.types.Operator):
    bl_idname = "camfx.show_look"
    bl_label = "Show the Look"
    bl_description = "Look through the camera in this view, with the grain, sharpness, colour and bend of your camera"

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == "VIEW_3D"

    def execute(self, context):
        look.turn(context.space_data, context.scene)
        return {"FINISHED"}


class CAMFX_OT_refresh(_Op, bpy.types.Operator):
    bl_idname = "camfx.refresh"
    bl_label = "Update"
    bl_description = "Measure the subject and the space around it again"

    def run(self, context, cam, scene):
        if not rig.is_live(cam):
            return {"CANCELLED"}
        rig.judge(cam, scene)
        rig.refresh(cam, scene, lead=True)
        return {"FINISHED"}


CLASSES = (CAMFX_OT_apply, CAMFX_OT_remove, CAMFX_OT_move_apply, CAMFX_OT_move_after, CAMFX_OT_move_remove, CAMFX_OT_subject, CAMFX_OT_focus,
           CAMFX_OT_view_look, CAMFX_OT_show_look, CAMFX_OT_refresh)
