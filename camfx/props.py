# SPDX-License-Identifier: GPL-3.0-or-later
import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, PointerProperty,
                       StringProperty)
from . import moves, optics, rig
from .cameras import ITEMS


def _live(self, context, full):
    """Every setting lands here, so every slider is live."""
    cam = self.id_data
    if rig.quiet.depth or not rig.is_live(cam):
        return
    scene = context.scene
    if cam.name not in scene.objects:
        scene = next((s for s in bpy.data.scenes if cam.name in s.objects), scene)
    if rig.is_copy(cam):
        rig.adopt(cam, scene)
    rig.refresh(cam, scene, full=full, lead=True)


def touch(self, context):
    _live(self, context, True)


def touch_light(self, context):
    """For settings that do not move the camera: nothing in the scene is measured again."""
    _live(self, context, False)


def _own(flag, full=False):
    def update(self, context):
        if not rig.quiet.depth:
            setattr(self, flag, True)
        _live(self, context, full)
    return update


def _lens(self, context):
    if not rig.quiet.depth:
        self.own_lens, self.lens_auto = True, False
    touch(self, context)


def _shutter(self, context):
    if not rig.quiet.depth:
        self.shutter_auto = False
    touch_light(self, context)


def _new_subject(self, context):
    if not rig.quiet.depth:
        self.others.clear()
        self.lost = False
        cam = self.id_data
        if rig.is_live(cam) and cam.name in context.scene.objects and rig.judge(cam, context.scene):
            touch(self, context)
            self.note = rig.INSIDE
            return
    touch(self, context)


def _ways(self, _context):
    return moves.DIRECTIONS.get(self.kind, moves.NO_DIRECTION)


def focus_reading(cam):
    """Focus distance as Blender last worked it out, in scene units."""
    dof = cam.data.dof
    if dof.focus_object:
        m = cam.matrix_world.normalized().inverted()
        return max(abs((m @ dof.focus_object.matrix_world.translation).z), 1e-6)
    return max(dof.focus_distance, 1e-6)


def _optics(cam):
    scene = bpy.context.scene
    unit = scene.unit_settings.scale_length if scene.unit_settings.system != "NONE" else 1.0
    w, h = optics.frame_mm(cam.data, optics.display_ratio(scene.render))
    return max(unit, 1e-9), optics.blur_limit(w, h), focus_reading(cam)


def sharp_get(self):
    cam = self.id_data
    if cam.type != "CAMERA":
        return 0.0
    unit, limit, dist = _optics(cam)
    return min(optics.sharp_depth(cam.data.lens, cam.data.dof.aperture_fstop, dist, limit) * unit * 100, 1e7)


def sharp_set(self, value):
    cam = self.id_data
    if cam.type != "CAMERA" or not rig.is_live(cam):
        return
    unit, limit, dist = _optics(cam)
    n = optics.fstop_for_depth(cam.data.lens, max(value, 1e-4) / 100 / unit, dist, limit)
    self.fstop = max(0.1, min(128.0, n / unit))


class CAMFX_PG_link(bpy.types.PropertyGroup):
    ob: PointerProperty(type=bpy.types.Object)


class CAMFX_PG_move(bpy.types.PropertyGroup):
    kind: EnumProperty(name="Move", items=moves.KINDS, update=touch)
    start: IntProperty(name="Start", description="First frame of the move", default=1, min=-100000, max=1000000, update=touch)
    length: IntProperty(name="Length", description="How many frames the move takes", default=96, min=1, max=100000, soft_max=1000, update=touch)
    strength: FloatProperty(name="Strength", description="How far or how strong. 1 is the normal amount", default=1.0, min=0.0, max=10.0,
                            soft_max=3.0, update=touch)
    ease: EnumProperty(name="Ease", description="How the move starts and stops", items=moves.EASES, update=touch_light)
    way: EnumProperty(name="Direction", description="Which way the camera goes", items=_ways, update=touch)
    seed: IntProperty(name="Take", description="Another number gives another irregular motion", default=1, min=1, max=9999, update=touch_light)
    gain: FloatProperty(default=1.0, options={"HIDDEN"})
    fit: FloatProperty(default=1.0, options={"HIDDEN"})
    back: FloatProperty(default=0.0, options={"HIDDEN"})
    real: FloatProperty(default=1.0, options={"HIDDEN"})


SHAPES = [("OWN", "Camera's own", "The picture shape this camera records", 0), ("KEEP", "Keep mine", "Leave your render size alone", 1),
          ("S16_9", "16:9", "Wide video", 2), ("S239", "2.39:1", "Cinema wide", 3), ("S1_1", "1:1", "Square", 4),
          ("S4_5", "4:5", "Tall post", 5), ("S9_16", "9:16", "Phone video", 6)]
FOCUS = [("KEEP", "Mine", "Leave the focus as you set it", 0), ("SUBJECT", "Subject", "Focus stays on the subject", 1),
         ("POINT", "Point", "Focus stays on the spot you clicked", 2), ("PULL", "A to B", "Focus moves from spot A to spot B", 3)]


class CAMFX_PG_camera(bpy.types.PropertyGroup):
    on: BoolProperty()
    pick: EnumProperty(name="Camera", description="Camera to copy. Press Apply to use it", items=ITEMS)
    preset: StringProperty()
    note: StringProperty()
    sig: StringProperty()

    lens_only: BoolProperty(name="Lens only", description="Use the sensor and lens of the camera without its look", update=touch)
    keep_size: BoolProperty(name="Keep subject size", default=True, update=touch,
                            description="When the lens or sensor changes, the camera steps closer or further so the subject stays as big as it was")
    shape: EnumProperty(name="Shape", description="Shape of the picture. Your render size is never made larger, and Remove brings it back",
                        items=SHAPES, update=touch)
    lens: FloatProperty(name="Lens", description="Focal length in millimetres. Low is wide, high is close", default=50, min=1, max=2000, soft_min=2,
                        soft_max=300, precision=1, step=50, update=_lens)
    own_lens: BoolProperty()
    lens_auto: BoolProperty()
    stay: BoolProperty()
    spare: FloatProperty()

    amount: FloatProperty(name="Look", description="How much of the camera's look is used", default=1, min=0, max=2, soft_max=1, subtype="FACTOR", update=touch)
    grain: FloatProperty(name="Grain", description="Film grain or sensor noise, new on every frame", min=0, max=1, subtype="FACTOR", update=touch_light)
    grain_size: FloatProperty(name="Grain size", description="Size of the grain compared with the picture height", default=0.0018, min=0.0005, max=0.02,
                              precision=4, step=0.02, update=touch_light)
    grain_color: FloatProperty(name="Colour noise", description="0 is grey grain, 1 is coloured noise", default=0.3, min=0, max=1, subtype="FACTOR", update=touch_light)
    sharpness: FloatProperty(name="Sharpness", description="Below zero is a soft lens, above zero is a sharpened picture", min=-1, max=1, subtype="FACTOR", update=touch_light)
    bend: FloatProperty(name="Lens bend", description="Above zero bulges like an action camera, below zero pinches", min=-0.5, max=1, soft_max=0.5,
                        precision=3, step=1, update=touch)
    fringe: FloatProperty(name="Colour fringe", description="Red and blue edges towards the corners", min=0, max=0.2, soft_max=0.05, precision=3, step=0.1, update=touch_light)
    edges: FloatProperty(name="Edge darkening", description="Darker corners", min=0, max=1, subtype="FACTOR", update=touch_light)
    contrast: FloatProperty(name="Contrast", description="1 changes nothing", default=1, min=0.3, max=2, update=touch_light)
    saturation: FloatProperty(name="Colour", description="Strength of the colours. 1 changes nothing, 0 is black and white", default=1, min=0, max=2, update=touch_light)
    tint: FloatVectorProperty(name="Tint", description="Colour cast of the camera. White changes nothing", subtype="COLOR", size=3, default=(1, 1, 1), min=0, max=2, update=touch_light)
    fade: FloatProperty(name="Faded blacks", description="Lifts the dark parts like old film and tape", min=0, max=1, subtype="FACTOR", update=touch_light)
    smear: FloatProperty(name="Colour smear", description="Colour bleeds sideways like on tape", min=0, max=1, subtype="FACTOR", update=touch_light)

    tape: FloatProperty(name="Tape lines", description="Uneven lines, streaks and a torn strip at the bottom, like a worn home tape", min=0, max=1, subtype="FACTOR", update=touch_light)

    fstop: FloatProperty(name="f-stop", description="Low blurs the background more. High keeps more in focus", default=2.8, min=0.1, max=128,
                         soft_min=0.95, soft_max=22, precision=1, step=10, update=_own("own_fstop"))
    own_fstop: BoolProperty()
    iso: FloatProperty(name="ISO", description="Higher adds grain. With Keep brightness off it also brightens the picture", default=800, min=6, max=409600,
                       soft_min=50, soft_max=25600, precision=0, step=10000, update=touch_light)
    shutter: FloatProperty(name="Shutter 1/", description="Part of a second. A low number gives more motion blur", default=48, min=0.1, max=32000,
                           soft_min=8, soft_max=2000, precision=0, step=100, update=_shutter)
    shutter_auto: BoolProperty(default=True)
    fstop0: FloatProperty(default=2.8)
    iso0: FloatProperty(default=800)
    shutter0: FloatProperty(default=48)
    keep_brightness: BoolProperty(name="Keep brightness", default=True, update=touch_light,
                                  description="ISO, shutter and f-stop change blur and grain only. Off, they also brighten and darken like on a real camera")
    motion_blur: BoolProperty(name="Motion blur", description="Blur fast motion as long as the shutter is open", default=True, update=touch_light)
    warmth: FloatProperty(name="Warmth", description="In Kelvin. 6500 changes nothing, higher is warmer, lower is cooler", default=6500, min=1800, max=20000,
                          soft_min=2500, soft_max=12000, precision=0, step=10000, update=_own("own_warmth"))
    own_warmth: BoolProperty()

    focus: EnumProperty(name="Focus", items=FOCUS, update=touch_light)
    pull_start: IntProperty(name="Start", description="Frame where the focus begins to move", default=1, min=-100000, max=1000000, update=touch_light)
    pull_length: IntProperty(name="Length", description="How many frames the focus takes from A to B", default=36, min=1, max=100000, soft_max=500, update=touch_light)
    pull_ease: EnumProperty(name="Ease", items=moves.EASES, update=touch_light)
    sharp_cm: FloatProperty(name="Sharp zone (cm)", description="How deep the sharp part is, in centimetres. Changing it sets the f-stop", min=0, max=1e7,
                            soft_max=1000, precision=2, step=10, get=sharp_get, set=sharp_set)

    subject: PointerProperty(type=bpy.types.Object, name="Subject", description="What the camera keeps in frame", update=_new_subject)
    others: CollectionProperty(type=CAMFX_PG_link)
    lost: BoolProperty()
    half: FloatVectorProperty(size=3)
    far: FloatProperty(default=1.0)

    moves: CollectionProperty(type=CAMFX_PG_move)
    active: IntProperty(name="Move")
    move_pick: EnumProperty(name="Move", description="Move to use. Press Apply Move", items=moves.KINDS)

    k: PointerProperty(type=bpy.types.Object)
    w: PointerProperty(type=bpy.types.Object)
    c: PointerProperty(type=bpy.types.Object)
    d: PointerProperty(type=bpy.types.Object)
    p: PointerProperty(type=bpy.types.Object)
    a: PointerProperty(type=bpy.types.Object)
    h: PointerProperty(type=bpy.types.Object)
    n: PointerProperty(type=bpy.types.Object)
    b: PointerProperty(type=bpy.types.Object)
    f1: PointerProperty(type=bpy.types.Object)
    f2: PointerProperty(type=bpy.types.Object)
    x: PointerProperty(type=bpy.types.Object)


class CAMFX_PG_scene(bpy.types.PropertyGroup):
    owner: StringProperty()
    saved: StringProperty()
    note: StringProperty()
    cuts: StringProperty()
    views: BoolProperty()
    views_own: StringProperty()
    hidden: BoolProperty()


CLASSES = (CAMFX_PG_link, CAMFX_PG_move, CAMFX_PG_camera, CAMFX_PG_scene)
