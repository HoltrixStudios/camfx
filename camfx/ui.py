# SPDX-License-Identifier: GPL-3.0-or-later
import bpy
from . import look, moves, ops, rig, scene_state
from .cameras import CAMERAS

ICONS = {k[0]: k[3] for k in moves.KINDS}


class _Side:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Polyember"


def _cam(context):
    cam = ops.camera_of(context)
    return cam if cam and not ops.problem(cam) else None


class CAMFX_PT_main(_Side, bpy.types.Panel):
    bl_idname = "CAMFX_PT_main"
    bl_label = "CamFX"

    def draw(self, context):
        col = self.layout.column()
        cam = ops.camera_of(context)
        text = ops.problem(cam)
        if text:
            box = col.box().column(align=True)
            for line in _wrap(text, 34):
                box.label(text=line, icon="INFO" if line == _wrap(text, 34)[0] else "BLANK1")
            if cam and cam.camfx.on:
                col.operator("camfx.remove", icon="X")
            return
        fx = cam.camfx
        live = rig.is_live(cam)
        col.label(text=cam.name, icon="CAMERA_DATA")
        col.prop(fx, "pick", text="")
        row = col.row(align=True)
        row.scale_y = 1.4
        row.operator("camfx.apply", icon="CHECKMARK")
        if live:
            row.operator("camfx.remove", text="", icon="X")
        if not live:
            return
        for note in (fx.note, context.scene.camfx.note):
            for i, line in enumerate(_wrap(note, 36) if note else ()):
                col.label(text=line, icon="INFO" if i == 0 else "BLANK1")
        why = look.missing(context.space_data) if scene_state.wants_look(fx) and not context.scene.camfx.hidden else ""
        if why:
            box = col.box().column()
            box.label(text=why, icon="INFO")
            box.operator("camfx.show_look", icon="SHADING_RENDERED")
        r = context.scene.render
        if fx.preset in CAMERAS:
            col.label(text=f"{CAMERAS[fx.preset]['name']}, {r.resolution_x} x {r.resolution_y}")
            col.prop(fx, "lens_only")
            if not fx.lens_only:
                col.prop(fx, "amount")
        row = col.row()
        row.enabled = not rig.animated(rig.user_data(cam), "lens")
        row.prop(fx, "lens", text="Lens (mm)" if row.enabled else "Lens has your keyframes")
        row = col.row(align=True)
        row.prop(fx, "subject", text="")
        row.operator("camfx.subject", text="", icon="EYEDROPPER")
        if fx.others:
            col.label(text=f"and {len(fx.others)} more part{'s' if len(fx.others) > 1 else ''}")


class CAMFX_PT_moves(_Side, bpy.types.Panel):
    bl_label = "Moves"
    bl_parent_id = "CAMFX_PT_main"

    @classmethod
    def poll(cls, context):
        return _cam(context) is not None

    def draw(self, context):
        col = self.layout.column()
        cam = _cam(context)
        fx, scene = cam.camfx, context.scene
        col.prop(fx, "move_pick", text="")
        row = col.row(align=True)
        row.operator("camfx.move_apply", icon="CHECKMARK")
        if fx.moves:
            row.operator("camfx.move_after", icon="ADD")
        if not fx.moves:
            return
        row = col.row()
        row.template_list("CAMFX_UL_moves", "", fx, "moves", fx, "active", rows=2)
        row.operator("camfx.move_remove", text="", icon="REMOVE")
        if not 0 <= fx.active < len(fx.moves):
            return
        m = fx.moves[fx.active]
        row = col.row(align=True)
        row.prop(m, "start")
        row.prop(m, "length")
        col.prop(m, "strength", slider=True)
        if m.kind in moves.DIRECTIONS:
            col.prop(m, "way")
        if m.kind in moves.SHAKES:
            col.prop(m, "seed")
        else:
            col.prop(m, "ease")
        fps = scene.render.fps / scene.render.fps_base
        text = moves.describe(m)
        col.label(text=f"{m.length / fps:.1f} s" + (f", {text}" if text else ""))
        back = moves.describe_back(m)
        if back:
            col.label(text=back, icon="INFO")
            if moves.closes_in(m) and m.start > scene.frame_start:
                col.label(text=f"Stays there until frame {m.start}", icon="INFO")
        if m.start + m.length > scene.frame_end:
            col.label(text=f"Ends after your last frame ({scene.frame_end})", icon="INFO")
        if m.kind == "CRASH" and m.way == "LAND" and m.start > scene.frame_start:
            col.label(text=f"Stays wide until frame {m.start}", icon="INFO")
        if m.kind == "WHIP" and m.way.startswith("IN") and m.start > scene.frame_start:
            col.label(text=f"Looks away until frame {m.start}", icon="INFO")


class CAMFX_PT_focus(_Side, bpy.types.Panel):
    bl_label = "Focus and Exposure"
    bl_parent_id = "CAMFX_PT_main"

    @classmethod
    def poll(cls, context):
        return _cam(context) is not None

    def draw(self, context):
        col = self.layout.column()
        cam = _cam(context)
        fx = cam.camfx
        col.operator("camfx.focus", icon="EYEDROPPER").slot = "ONE"
        if not rig.is_live(cam):
            return
        col.row().prop(fx, "focus", expand=True)
        if fx.focus == "PULL":
            row = col.row(align=True)
            row.operator("camfx.focus", text="A set" if fx.f1.get("spot") else "Pick A", icon="EYEDROPPER").slot = "A"
            row.operator("camfx.focus", text="B set" if fx.f2.get("spot") else "Pick B", icon="EYEDROPPER").slot = "B"
            row = col.row(align=True)
            row.prop(fx, "pull_start")
            row.prop(fx, "pull_length")
            col.prop(fx, "pull_ease")
        sub = col.column()
        sub.enabled = cam.data.dof.use_dof
        if cam.data.dof.use_dof and fx.sharp_cm >= 1e6:
            sub.label(text="Sharp all the way to the horizon", icon="INFO")
        else:
            sub.prop(fx, "sharp_cm")
        if rig.animated(rig.user_data(cam), "dof.aperture_fstop"):
            sub.label(text="f-stop has your keyframes", icon="INFO")
        else:
            sub.prop(fx, "fstop")
            if fx.own_fstop and cam.data.dof.use_dof and not 0.1001 < cam.data.dof.aperture_fstop < 127.9:
                sub.label(text="This is as far as Blender's blur goes", icon="INFO")
        col.separator()
        row = col.row(align=True)
        row.prop(fx, "iso")
        row.prop(fx, "shutter")
        col.prop(fx, "keep_brightness")
        col.prop(fx, "motion_blur")
        col.prop(fx, "warmth")


class CAMFX_PT_more(_Side, bpy.types.Panel):
    bl_label = "More"
    bl_parent_id = "CAMFX_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        cam = _cam(context)
        return cam is not None and rig.is_live(cam)

    def draw(self, context):
        col = self.layout.column()
        fx = _cam(context).camfx
        col.prop(fx, "shape")
        col.prop(fx, "keep_size")
        col.operator("camfx.view_look", text="Hide Look in View" if look.showing() else "Show Look in View", icon="SHADING_RENDERED")
        sub = col.column()
        sub.active = not fx.lens_only
        for name in ("grain", "grain_size", "grain_color", "sharpness", "bend", "fringe", "edges", "contrast", "saturation", "tint", "fade", "smear", "tape"):
            sub.prop(fx, name)
        col.operator("camfx.refresh", icon="FILE_REFRESH")


class CAMFX_PT_link(_Side, bpy.types.Panel):
    bl_label = ""
    bl_parent_id = "CAMFX_PT_main"
    bl_options = {"HIDE_HEADER"}

    def draw(self, _context):
        self.layout.operator("wm.url_open", text="More add-ons", icon="URL").url = "https://polyember.com/?s=addon-camfx-site#addons"


class CAMFX_UL_moves(bpy.types.UIList):
    def draw_item(self, context, layout, _data, item, _icon, _active, _prop, _index=0, _flag=0):
        row = layout.row()
        row.label(text=moves.NAMES[item.kind], icon=ICONS[item.kind])
        row.label(text=f"{item.start} to {item.start + item.length}")


def _wrap(text, width):
    lines, line = [], ""
    for word in text.split():
        if line and len(line) + len(word) + 1 > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    return lines + [line]


CLASSES = (CAMFX_UL_moves, CAMFX_PT_main, CAMFX_PT_moves, CAMFX_PT_focus, CAMFX_PT_more, CAMFX_PT_link)
