# SPDX-License-Identifier: GPL-3.0-or-later
"""The look: one group in the compositor, right before the output.

Inside the group every number is read from a hidden object that belongs to the scene, so one group serves several scenes and
several cameras, and a cut on the timeline changes the look on the same frame."""
import json
import math
import bpy
from . import curves, older
from .maker import HOST, SPEED, TAG, Maker, path

GROUP = "CamFX Look"
TAPE_LINES = 240.0          # a home tape holds about this many lines from top to bottom
NAMES = ("bend", "fringe", "soft", "crisp", "edges", "contrast", "saturation", "red", "green", "blue", "fade", "grain", "grain_size",
         "grain_color", "smear", "tape")
NEUTRAL = (0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.0, 0.0, 0.0018, 0.3, 0.0, 0.0)
COUNT = len(NAMES)
if older.own_warmth():
    NAMES, NEUTRAL = NAMES + older.WARMTH, NEUTRAL + older.SAME


def values(fx):
    a = fx.amount
    iso = min(4.0, math.sqrt(fx.iso / max(fx.iso0, 1.0)))
    return (fx.bend * a, fx.fringe * a, max(0.0, -fx.sharpness) * a, max(0.0, fx.sharpness) * a, min(0.95, fx.edges * a),
            1 + (fx.contrast - 1) * a, max(0.0, 1 + (fx.saturation - 1) * a), *(max(0.0, 1 + (c - 1) * a) for c in fx.tint),
            fx.fade * a, min(2.0, fx.grain * a * iso), fx.grain_size, fx.grain_color, fx.smear * a, min(1.0, fx.tape * a))


# ---------------------------------------------------------------- the node group
GROUPS = "compositing_node_group" in bpy.types.Scene.bl_rna.properties      # from 5.0 the compositor of a scene is a node group


def _style():
    """Which kind of nodes this Blender has."""
    return "older" if older.needed() else "" if GROUPS else "4.5 alpha"      # another word here, and files with the nodes of before get new ones


def _find_group():
    return next((g for g in bpy.data.node_groups if g.get(TAG) == "look" and not g.library), None)


def make_group():
    g = _find_group()
    if g:
        return g
    g = bpy.data.node_groups.new(GROUP, "CompositorNodeTree")
    g[TAG] = "look"
    g.interface.new_socket("Image", in_out="INPUT", socket_type="NodeSocketColor")
    g.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    _fill(g)
    return g


def remake():
    """A file from another Blender version gets its group made again. Returns True when that was needed."""
    g = _find_group()
    if not g or g.get("style", "") == _style():
        return False
    g.nodes.clear()
    _fill(g)
    return True


def _fill(g):
    if _style():
        g["style"] = _style()
    elif "style" in g:
        del g["style"]
    m = older.Older(g) if older.needed() else Maker(g)
    src = m.start(m.node("NodeGroupInput").outputs[0])
    v = {n: m.value(n, d, path(n)) for n, d in zip(NAMES, NEUTRAL)}

    # tape: every line sits a little to the side of the next one, most at the bottom where the tape head switches
    across, low, _ = m.xyz(m.place(src))
    line = m.math("MULTIPLY", low, TAPE_LINES)
    now = m.math("MULTIPLY", m.node("CompositorNodeSceneTime").outputs["Frame"], SPEED)
    foot = m.math("MAXIMUM", m.math("SUBTRACT", 1.0, m.math("DIVIDE", low, 0.035)), 0.0)
    # a torn band that wanders up the picture
    away = m.math("ABSOLUTE", m.math("SUBTRACT", low, m.math("FRACT", m.math("ADD", m.math("MULTIPLY", now, 0.0041), 0.55))))
    band = m.math("MAXIMUM", m.math("SUBTRACT", 1.0, m.math("DIVIDE", away, 0.03)), 0.0)
    row = m.math("FLOOR", line)
    jump = m.by_row(row, now)          # its own for every line, so nothing bends like rubber
    fine, slow = m.by_line(line, TAPE_LINES, now, 1, 0.5), m.by_line(line, TAPE_LINES, now, 40.0, 1.0)
    push = m.math("ADD", m.math("ADD", m.math("MULTIPLY", fine, 0.0065), m.math("MULTIPLY", slow, 0.006)),
                  m.math("ADD", m.math("MULTIPLY", foot, m.math("ADD", 0.05, m.math("MULTIPLY", fine, 0.10))),
                         m.math("MULTIPLY", m.math("MULTIPLY", band, jump), 0.014)))
    seen = m.seen_height(src)
    img = m.sideways(src, m.math("MULTIPLY", m.math("MULTIPLY", push, v["tape"]), seen), across, low, v["tape"])

    bent = img = m.lens(img, v["bend"], v["fringe"])
    height = m.height(img)
    alpha = m.node("CompositorNodeSeparateColor")
    m.put(alpha.inputs[0], img)
    alpha = alpha.outputs["Alpha"]

    # Blender's blur does nothing below 2 pixels. Smaller ones use 2 pixels and less of it, so a small preview looks like the final size.
    # soft lens
    size = m.math("MULTIPLY", m.math("MULTIPLY", v["soft"], 0.0085), height)
    part = m.math("MINIMUM", m.math("POWER", m.math("DIVIDE", size, 2.0), 2.0), 1.0)
    img = m.mix(img, m.blur(img, height, 0.0085, least=2.0, by=("soft", v["soft"])), part)
    # tape colour: the colour is smeared sideways, the brightness stays. A bright spot counts no more than white, or it would
    # throw a hard coloured ring around itself
    # from here on everything works on the picture as bright as it is seen, so a scene that is set darker or brighter with Blender's
    # own Exposure gets the same look. The end of the group takes it out again
    level = m.math("POWER", 2.0, m.value("exposure", 0.0, "view_settings.exposure"))
    img = m.vec("SCALE", img, scale=level)
    light = m.light(img)
    wide = m.blur(m.vec("SCALE", img, scale=m.math("DIVIDE", 1.0, m.math("MAXIMUM", light, 1.0))), height, 0.05, flat=0.08, by=("smear", v["smear"]))
    smeared = m.vec("SCALE", wide, scale=m.math("DIVIDE", light, m.math("MAXIMUM", m.light(wide), 1e-6)))
    # crisp edges, worked out on square roots so bright spots do not get black rings
    root = m.vec("MAXIMUM", smeared, (0.0, 0.0, 0.0))
    root = m.root(root)
    near = m.math("MULTIPLY", 0.0016, height)
    part = m.math("MINIMUM", m.math("DIVIDE", near, 2.0), 1.0)
    root = m.away(root, m.blur(root, height, 0.0016, least=2.0), m.math("MULTIPLY", m.math("MULTIPLY", v["crisp"], part), 1.1))
    rgb = m.square(m.vec("MAXIMUM", root, (0.0, 0.0, 0.0)))

    # darker towards the corners
    pos = m.vec("SUBTRACT", m.place(bent), (0.5, 0.5, 0.0))
    r2 = m.math("MULTIPLY", m.vec("DOT_PRODUCT", pos, pos), 2.0)
    rgb = m.vec("SCALE", rgb, scale=m.math("POWER", m.math("SUBTRACT", 1.0, v["edges"]), m.math("POWER", r2, 1.3)))

    # colour
    rgb = m.vec("MULTIPLY", rgb, m.join(v["red"], v["green"], v["blue"]))
    rgb = m.saturation(rgb, v["saturation"])
    rgb = m.vec("MAXIMUM", rgb, (0.0, 0.0, 0.0))
    rgb = m.contrast(rgb, v["contrast"])
    up = m.math("MULTIPLY", v["fade"], 0.035)
    rgb = m.vec("ADD", rgb, m.join(up, up, up))

    # grain: a new pattern every frame, strongest where film and sensors show it, a little in the blacks
    time = m.node("CompositorNodeSceneTime").outputs["Frame"]
    wide = m.math("MULTIPLY", v["grain_size"], height)
    cell = m.math("DIVIDE", 1.0, m.math("MAXIMUM", wide, 0.35))
    grain = m.math("MULTIPLY", v["grain"], m.math("MINIMUM", m.math("MULTIPLY", v["grain_size"], seen), 1.0))      # grains smaller than a pixel melt together
    one, many = m.grain(bent, cell, time)
    plain = m.join(one, one, one)
    noise = m.vec("ADD", plain, m.vec("SCALE", m.vec("SUBTRACT", many, plain), scale=v["grain_color"]))
    stops = m.vec("SCALE", noise, scale=m.math("MULTIPLY", grain, 4.0))
    rgb = m.brighter(rgb, stops)
    rgb = m.vec("ADD", rgb, m.vec("SCALE", noise, scale=m.math("MULTIPLY", grain, 0.03)))
    rgb = m.vec("MAXIMUM", rgb, (0.0, 0.0, 0.0))

    # tape: noise in long flat streaks, a few white dropouts, a noisy band and a torn strip at the bottom
    streak = m.streaks(across, line, TAPE_LINES, now)
    rgb = m.vec("SCALE", rgb, scale=m.math("POWER", 2.0, m.math("MULTIPLY", streak, m.math("MULTIPLY", v["tape"], m.math("ADD", m.math("ADD", 0.6, foot), m.math("MULTIPLY", band, 2.0))))))
    drop = m.specks(across, row, TAPE_LINES, now, 3.0, 91.7)
    need = m.math("SUBTRACT", 0.37, m.math("ADD", m.math("MULTIPLY", foot, 0.25), m.math("MULTIPLY", band, 0.10)))
    white = m.math("MULTIPLY", m.math("MINIMUM", m.math("MAXIMUM", m.math("MULTIPLY", m.math("SUBTRACT", drop, need), 8.0), 0.0), 1.0),
                   m.math("MULTIPLY", v["tape"], 0.55))
    # the band is a storm of short broken specks, long and short ones on top of each other, so it hides the picture and never bends it
    spot = m.math("ADD", m.specks(across, row, TAPE_LINES, now, 14.0, 17.3), m.math("MULTIPLY", m.specks(across, row, TAPE_LINES, now, 70.0, 17.3), 0.8))
    spot = m.math("MULTIPLY", m.math("SUBTRACT", spot, m.math("SUBTRACT", 0.42, m.math("MULTIPLY", band, 0.42))), 3.5)
    spot = m.math("MULTIPLY", m.math("MULTIPLY", m.math("MINIMUM", m.math("MAXIMUM", spot, 0.0), 1.0), m.math("MINIMUM", m.math("MULTIPLY", band, 4.0), 1.0)),
                  m.math("MULTIPLY", v["tape"], 0.9))
    white = m.math("ADD", white, spot)
    rgb = m.vec("ADD", rgb, m.join(white, white, white))
    rgb = m.vec("SCALE", rgb, scale=m.math("DIVIDE", 1.0, level))
    if older.own_warmth():
        rgb = older.warm(m, rgb, [v[n] for n in older.WARMTH])

    # see-through renders stay see-through
    m.t.links.new(m.finish(rgb, alpha), m.node("NodeGroupOutput").inputs[0])


# ---------------------------------------------------------------- in and out of the user's compositor
def _ours(tree):
    return [n for n in tree.nodes if n.type == "GROUP" and n.node_tree and n.node_tree.get(TAG) == "look"]


def _outputs(tree):
    """The sockets that the picture goes into. Blender 4 does not tell which of several Composite nodes is used, so there it is all of them."""
    if not GROUPS:
        ends = [n.inputs["Image"] for n in tree.nodes if n.type == "COMPOSITE"]
        return [e for e in ends if e.is_linked] or ends[:1]
    outs = [n for n in tree.nodes if n.type == "GROUP_OUTPUT"]
    node = next((n for n in outs if n.is_active_output), outs[0] if outs else None)
    if not node:
        return []
    colors = [s for s in node.inputs if s.type == "RGBA"]
    return [s for s in colors if s.name == "Image"][:1] or colors[:1]


def _own_tree(scene):
    """The compositor of this scene, made when there is none."""
    if not GROUPS:
        return _switch_on(scene)
    tree = scene.compositing_node_group
    if tree is None:
        tree = bpy.data.node_groups.new("CamFX Compositor", "CompositorNodeTree")
        tree[TAG] = "tree"
        tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
        layers, end = tree.nodes.new("CompositorNodeRLayers"), tree.nodes.new("NodeGroupOutput")
        layers.scene = scene
        end.location = (600, 0)
        tree.links.new(layers.outputs["Image"], end.inputs[0])
        scene.compositing_node_group = tree
    return tree


def _switch_on(scene):
    """Blender 4: a scene can have nodes that are switched off. Those must not start to work on the picture, so the look then gets
    the plain render, and _switch_off joins the user's nodes again."""
    tree = scene.node_tree
    if scene.use_nodes and tree:
        return tree
    if tree and (_ours(tree) or tree.get(TAG)):
        scene.use_nodes = True
        return tree
    fresh = not tree or not tree.nodes
    scene.use_nodes = True
    tree = scene.node_tree
    if fresh:
        if not tree.nodes:
            layers, end = tree.nodes.new("CompositorNodeRLayers"), tree.nodes.new("CompositorNodeComposite")
            end.location = (600, 0)
            tree.links.new(layers.outputs["Image"], end.inputs["Image"])
        tree[TAG], tree["cfx_nodes"] = "tree", len(tree.nodes)
        return tree
    ends = _outputs(tree)
    layers = tree.nodes.new("CompositorNodeRLayers")
    layers.scene, layers[TAG], layers.label = scene, "off", "CamFX Render"
    for end in ends:
        if end.is_linked:
            a = end.links[0].from_socket
            end.node["cfx_was"] = [a.node.name, a.identifier]
        else:
            end.node["cfx_was"] = ["", ""]
        layers.location = (end.node.location.x - 500, end.node.location.y - 160)
        tree.links.new(layers.outputs["Image"], end)
    if not ends:
        tree.nodes.remove(layers)
    return tree


def _switch_off(scene):
    """Blender 4: the nodes of the scene as they were. What the user built on top since then stays, and stays on."""
    tree = scene.node_tree
    if tree.get(TAG) == "tree":
        if len(tree.nodes) == tree.get("cfx_nodes"):
            scene.use_nodes = False
        del tree[TAG], tree["cfx_nodes"]
    mine = [n for n in tree.nodes if n.get(TAG) == "off"]
    for n in mine:
        ends = [l.to_socket for l in n.outputs["Image"].links]
        if ends and all(e.node.get("cfx_was") for e in ends):
            scene.use_nodes = False
        tree.nodes.remove(n)
    for n in tree.nodes if mine else ():
        was = n.get("cfx_was")
        if was:
            a = tree.nodes.get(was[0])
            a = next((s for s in a.outputs if s.identifier == was[1]), None) if a else None
            if a and not n.inputs["Image"].is_linked:
                tree.links.new(a, n.inputs["Image"])
            del n["cfx_was"]


def put_in(scene):
    """Adds the look in front of the output. Returns a message when that is not possible."""
    tree = _own_tree(scene)
    if tree.library:
        return "Look not added: your compositor is linked from another file"
    ends = _outputs(tree)
    if not ends:
        return "Look not added: your compositor has no image output"
    mine = _ours(tree)
    if mine and all(e.is_linked and e.links[0].from_node in mine and e.links[0].from_node.inputs[0].is_linked for e in ends):
        return ""
    for n in mine:
        _bridge(tree, n)
    if not any(e.is_linked for e in ends):
        return "Look not added: nothing is connected to your compositor output"
    for end in ends:
        src = end.links[0].from_socket
        n = tree.nodes.new("CompositorNodeGroup")
        n.node_tree = make_group()
        n.name = n.label = GROUP
        n.location = (end.node.location.x - 200, end.node.location.y - 160)
        n.select = False
        tree.links.new(src, n.inputs[0])
        tree.links.new(n.outputs[0], end)
    return ""


def _bridge(tree, n):
    """Takes a node out and joins what was on both sides of it."""
    src = n.inputs[0].links[0].from_socket if n.inputs[0].is_linked else None
    ends = [l.to_socket for l in n.outputs[0].links]
    tree.nodes.remove(n)
    if src:
        for e in ends:
            tree.links.new(src, e)


def take_out(scene):
    host = scene.get(HOST)
    if host is not None:
        del scene[HOST]
        # a file from before 5.0 counts one user too many
        if isinstance(host, bpy.types.Object) and host.get(TAG) and (host.users == 0 or not host.users_collection and all(s.get(HOST) != host for s in bpy.data.scenes)):
            _drop_host(host)
    if GROUPS:
        used = {s.compositing_node_group for s in bpy.data.scenes if s.get(HOST) and s.compositing_node_group}
        for tree in [t for t in bpy.data.node_groups if t.bl_idname == "CompositorNodeTree" and not t.library and t not in used]:
            for n in _ours(tree):
                _bridge(tree, n)
            if tree.get(TAG) == "tree" and len(tree.nodes) == tree.get("cfx_nodes", 2):
                for s in bpy.data.scenes:
                    if s.compositing_node_group == tree:
                        s.compositing_node_group = None
                bpy.data.node_groups.remove(tree)
    else:
        for s in [s for s in bpy.data.scenes if s.node_tree and not s.library and not s.get(HOST)]:
            mine = _ours(s.node_tree)
            for n in mine:
                _bridge(s.node_tree, n)
            if mine or s.node_tree.get(TAG):
                _switch_off(s)
    g = _find_group()
    if g and g.users == 0:
        bpy.data.node_groups.remove(g)
        older.drop_textures()


def _drop_host(host):
    act = host.animation_data.action if host.animation_data else None
    bpy.data.objects.remove(host)
    if act and act.get(TAG) and act.users == 0:
        bpy.data.actions.remove(act)


def write(scene, rows):
    """rows: (first frame, values). One row without a frame means no cuts."""
    host = scene.get(HOST)
    if not isinstance(host, bpy.types.Object) or any(s != scene and s.get(HOST) == host for s in bpy.data.scenes):
        host = bpy.data.objects.new(f".CamFX Look {scene.name}", None)
        host[TAG] = 1
        for n, v in zip(NAMES, NEUTRAL):
            host[n] = v
        scene[HOST] = host
        _find_group().update_tag()
    act = host.animation_data.action if host.animation_data else None
    if len(rows) == 1:
        if act:
            host.animation_data_clear()
            bpy.data.actions.remove(act)
        for n, v in zip(NAMES, rows[0][1]):
            host[n] = float(v)
    else:
        ad = host.animation_data_create()
        if not act:
            act = ad.action = bpy.data.actions.new(f".CamFX Look {scene.name}")
            act[TAG] = 1
        now = scene.frame_current
        for i, n in enumerate(NAMES):
            fc = curves.ensure(act, host, f'["{n}"]')
            fc.keyframe_points.clear()
            fc.keyframe_points.add(len(rows))
            for kp, (frame, vals) in zip(fc.keyframe_points, rows):
                kp.co = (frame, vals[i])
                kp.interpolation = "CONSTANT"
            fc.update()
            host[n] = float(fc.evaluate(now))
    host.update_tag()


# ---------------------------------------------------------------- viewport
def _views():
    """Every 3D view with its name, in all workspaces: the look has to be there as well after a change to Shading or Animation."""
    for screen in bpy.data.screens:
        for i, area in enumerate(screen.areas):
            if area.type == "VIEW_3D":
                yield f"{screen.name}|{i}", area.spaces.active.shading


def views():
    return [s for _name, s in _views()]


def showing():
    return any(s.use_compositor != "DISABLED" for s in views())


# Blender's undo brings back the scene but never the 3D views. So CamFX remembers which views it switched off, while Blender is open.
_closed = {}


def switch_on(scene):
    """Shows the look in every 3D view that has the compositor off. Views where the user had it on are remembered and stay on after Remove."""
    off = [s for s in views() if s.use_compositor == "DISABLED"]
    if not off:
        return
    if not scene.camfx.views:
        scene.camfx.views_own = json.dumps([name for name, s in _views() if s.use_compositor == "CAMERA"])
        scene.camfx.views = True
    for s in off:
        s.use_compositor = "CAMERA"


def missing(space):
    """Why this 3D view cannot show the look, or nothing."""
    if space is None or space.type != "VIEW_3D":
        return ""
    if space.shading.type in {"WIREFRAME", "SOLID"}:
        return "Solid view can't show the look" if space.shading.type == "SOLID" else "Wireframe can't show the look"
    if space.shading.use_compositor == "DISABLED":
        return "The look is off in this view"
    if space.region_3d and space.region_3d.view_perspective != "CAMERA" and space.shading.use_compositor == "CAMERA":
        return "Look through the camera to see it"
    return ""


_turned = {}        # views CamFX took out of Solid, and what they were


def turn(space, scene):
    """Makes this 3D view show the look: through the camera, and a light mode in Cycles."""
    sh = space.shading
    if sh.type in {"WIREFRAME", "SOLID"}:
        was = sh.type
        sh.type = "MATERIAL" if scene.render.engine == "CYCLES" else "RENDERED"
        _turned[sh.as_pointer()] = (was, sh.type)
    if space.region_3d:
        space.region_3d.view_perspective = "CAMERA"
    scene.camfx.hidden = False
    switch_on(scene)


def turn_back():
    for s in views():
        was, now = _turned.get(s.as_pointer(), ("", ""))
        if was and s.type == now:
            s.type = was
    _turned.clear()


def close_views(scene, own=None):
    own = json.loads((scene.camfx.views_own if own is None else own) or "[]")
    mine = [s for name, s in _views() if s.use_compositor == "CAMERA" and name not in own]
    _closed[scene.session_uid] = {s.as_pointer() for s in mine}
    for s in mine:
        s.use_compositor = "DISABLED"


def open_views(scene):
    """Shows the look again in the views CamFX switched off, and in no other."""
    mine = _closed.pop(scene.session_uid, ())
    for screen in bpy.data.screens if mine else ():
        for area in screen.areas:
            s = area.spaces.active.shading if area.type == "VIEW_3D" else None
            if s and s.as_pointer() in mine and s.use_compositor == "DISABLED":
                s.use_compositor = "CAMERA"
                scene.camfx.views = True


def restore_views(scene):
    if scene.camfx.views:
        close_views(scene)
    else:
        _closed.pop(scene.session_uid, None)
