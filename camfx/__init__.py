# SPDX-License-Identifier: GPL-3.0-or-later
"""CamFX: real camera presets, focus and exposure, and one-click camera moves."""
import bpy
from . import live, ops, props, ui

CLASSES = props.CLASSES + ops.CLASSES + ui.CLASSES


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Object.camfx = bpy.props.PointerProperty(type=props.CAMFX_PG_camera)
    bpy.types.Scene.camfx = bpy.props.PointerProperty(type=props.CAMFX_PG_scene)
    live.register()


def unregister():
    live.unregister()
    del bpy.types.Scene.camfx
    del bpy.types.Object.camfx
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
