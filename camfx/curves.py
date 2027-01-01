# SPDX-License-Identifier: GPL-3.0-or-later
"""The curves of an action. From Blender 4.4 on they sit in layers, one set for every user of the action. Before that there is one plain list."""


def of(action, slot):
    """All curves of one user."""
    if not hasattr(action, "layers"):
        yield from action.fcurves
        return
    for layer in action.layers if slot else ():
        for strip in layer.strips:
            bag = strip.channelbag(slot)
            if bag:
                yield from bag.fcurves


def lists(action):
    """Every list of curves in the action."""
    if not hasattr(action, "layers"):
        return [action.fcurves]
    return [bag.fcurves for layer in action.layers for strip in layer.strips for bag in strip.channelbags]


def ensure(action, idb, path):
    if hasattr(action, "fcurve_ensure_for_datablock"):
        return action.fcurve_ensure_for_datablock(idb, path)
    return action.fcurves.find(path) or action.fcurves.new(path)
