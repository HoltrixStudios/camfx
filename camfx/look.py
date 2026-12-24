# SPDX-License-Identifier: GPL-3.0-or-later
"""The look: one group in the compositor, right before the output.

Inside the group every number is read from a hidden object that belongs to the scene, so one group serves several scenes and
several cameras, and a cut on the timeline changes the look on the same frame."""
import math
import bpy

TAG = "cfx"
GROUP = "CamFX Look"
HOST = "cfx_look"
TAPE_LINES = 240.0          # a home tape holds about this many lines from top to bottom
NAMES = ("bend", "fringe", "soft", "crisp", "edges", "contrast", "saturation", "red", "green", "blue", "fade", "grain", "grain_size",
         "grain_color", "smear", "tape")
NEUTRAL = (0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.0, 0.0, 0.0018, 0.3, 0.0, 0.0)


def values(fx):
    a = fx.amount
    iso = min(4.0, math.sqrt(fx.iso / max(fx.iso0, 1.0)))
    return (fx.bend * a, fx.fringe * a, max(0.0, -fx.sharpness) * a, max(0.0, fx.sharpness) * a, min(0.95, fx.edges * a),
            1 + (fx.contrast - 1) * a, max(0.0, 1 + (fx.saturation - 1) * a), *(max(0.0, 1 + (c - 1) * a) for c in fx.tint),
            fx.fade * a, min(2.0, fx.grain * a * iso), fx.grain_size, fx.grain_color, fx.smear * a, min(1.0, fx.tape * a))


# ---------------------------------------------------------------- the node group
class _Maker:
    def __init__(self, tree):
        self.t, self.x = tree, 0

    def node(self, kind, label="", **props):
        n = self.t.nodes.new(kind)
        n.location = (self.x % 2400, -260 * (self.x // 2400))
        n.label = label
        self.x += 190
        for k, v in props.items():
            setattr(n, k, v)
        return n

    def put(self, sock, v):
        if isinstance(v, bpy.types.NodeSocket):
            self.t.links.new(v, sock)
        else:
            sock.default_value = v

    def math(self, op, a, b=None, c=None):
        n = self.node("ShaderNodeMath", operation=op)
        for i, v in enumerate((a, b, c)):
            if v is not None:
                self.put(n.inputs[i], v)
        return n.outputs[0]

    def vec(self, op, a, b=None, scale=None):
        n = self.node("ShaderNodeVectorMath", operation=op)
        self.put(n.inputs[0], a)
        if b is not None:
            self.put(n.inputs[1], b)
        if scale is not None:
            self.put(n.inputs["Scale"], scale)
        return n.outputs["Value"] if op in {"DOT_PRODUCT", "LENGTH"} else n.outputs["Vector"]

    def join(self, x, y=0.0, z=0.0):
        n = self.node("ShaderNodeCombineXYZ")
        for i, v in enumerate((x, y, z)):
            self.put(n.inputs[i], v)
        return n.outputs[0]

    def blur(self, img, sx, sy):
        n = self.node("CompositorNodeBlur")
        self.t.links.new(img, n.inputs["Image"])
        self.put(n.inputs["Size"], self.join(sx, sy))
        _menu(n, "Type", "Gaussian")
        return n.outputs[0]


def _menu(n, name, value):
    if name in n.inputs:
        try:
            n.inputs[name].default_value = value
        except TypeError:
            pass


def _value(m, name, neutral, path=""):
    n = m.node("ShaderNodeValue", name)
    n.name = name
    out = n.outputs[0]
    out.default_value = neutral
    d = out.driver_add("default_value").driver
    d.expression = "v"
    v = d.variables.new()
    v.name = "v"
    v.type = "CONTEXT_PROP"
    t = v.targets[0]
    t.context_property = "ACTIVE_SCENE"
    t.data_path = path or f'["{HOST}"]["{name}"]'
    t.use_fallback_value = True
    t.fallback_value = neutral
    return out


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
    m = _Maker(g)
    src = m.node("NodeGroupInput").outputs[0]
    v = {n: _value(m, n, d) for n, d in zip(NAMES, NEUTRAL)}

    # tape: every line sits a little to the side of the next one, most at the bottom where the tape head switches
    grid = m.node("CompositorNodeImageCoordinates")
    m.put(grid.inputs[0], src)
    low = m.node("ShaderNodeSeparateXYZ")
    m.put(low.inputs[0], grid.outputs["Normalized"])
    line = m.math("MULTIPLY", low.outputs[1], TAPE_LINES)
    now = m.math("MULTIPLY", m.node("CompositorNodeSceneTime").outputs["Frame"], 3.173)
    foot = m.math("MAXIMUM", m.math("SUBTRACT", 1.0, m.math("DIVIDE", low.outputs[1], 0.035)), 0.0)
    # a torn band that wanders up the picture
    away = m.math("ABSOLUTE", m.math("SUBTRACT", low.outputs[1], m.math("FRACT", m.math("ADD", m.math("MULTIPLY", now, 0.0041), 0.55))))
    band = m.math("MAXIMUM", m.math("SUBTRACT", 1.0, m.math("DIVIDE", away, 0.03)), 0.0)
    row = m.math("FLOOR", line)
    jump = _wave(m, m.join(m.math("MULTIPLY", row, 7.31), now), 0.9)          # its own for every line, so nothing bends like rubber
    fine, slow = _wave(m, m.join(line, now), 0.5), _wave(m, m.join(m.math("DIVIDE", line, 40.0), now), 1.0)
    tall = m.node("ShaderNodeSeparateXYZ")
    box = m.node("CompositorNodeImageInfo")
    m.put(box.inputs[0], src)
    m.put(tall.inputs[0], box.outputs["Dimensions"])
    push = m.math("ADD", m.math("ADD", m.math("MULTIPLY", fine, 0.0065), m.math("MULTIPLY", slow, 0.006)),
                  m.math("ADD", m.math("MULTIPLY", foot, m.math("ADD", 0.05, m.math("MULTIPLY", fine, 0.10))),
                         m.math("MULTIPLY", m.math("MULTIPLY", band, jump), 0.014)))
    shift = m.node("CompositorNodeDisplace", "Uneven tape lines")
    m.put(shift.inputs["Image"], src)
    m.put(shift.inputs["Displacement"], m.join(m.math("MULTIPLY", m.math("MULTIPLY", push, v["tape"]), tall.outputs[1])))
    _menu(shift, "Extension X", "Extend")
    _menu(shift, "Extension Y", "Extend")

    lens = m.node("CompositorNodeLensdist", "Lens bend and colour fringe")
    m.put(lens.inputs["Image"], shift.outputs[0])
    m.put(lens.inputs["Distortion"], v["bend"])
    m.put(lens.inputs["Dispersion"], v["fringe"])
    lens.inputs["Fit"].default_value = True
    img = lens.outputs[0]

    info = m.node("CompositorNodeImageInfo")
    m.put(info.inputs[0], img)
    dims = m.node("ShaderNodeSeparateXYZ")
    m.put(dims.inputs[0], info.outputs["Dimensions"])
    height = dims.outputs[1]
    alpha = m.node("CompositorNodeSeparateColor")
    m.put(alpha.inputs[0], img)
    alpha = alpha.outputs["Alpha"]

    # Blender's blur does nothing below 2 pixels. Smaller ones use 2 pixels and less of it, so a small preview looks like the final size.
    # soft lens
    size = m.math("MULTIPLY", m.math("MULTIPLY", v["soft"], 0.0085), height)
    wide = m.math("MAXIMUM", size, 2.0)
    part = m.math("MINIMUM", m.math("POWER", m.math("DIVIDE", size, 2.0), 2.0), 1.0)
    img = m.vec("ADD", m.vec("SCALE", img, scale=m.math("SUBTRACT", 1.0, part)), m.vec("SCALE", m.blur(img, wide, wide), scale=part))
    # tape colour: the colour is smeared sideways, the brightness stays. A bright spot counts no more than white, or it would
    # throw a hard coloured ring around itself
    # from here on everything works on the picture as bright as it is seen, so a scene that is set darker or brighter with Blender's
    # own Exposure gets the same look. The end of the group takes it out again
    level = m.math("POWER", 2.0, _value(m, "exposure", 0.0, "view_settings.exposure"))
    img = m.vec("SCALE", img, scale=level)
    side = m.math("MULTIPLY", m.math("MULTIPLY", v["smear"], 0.05), height)
    luma = (0.2126, 0.7152, 0.0722)
    light = m.vec("DOT_PRODUCT", img, luma)
    wide = m.blur(m.vec("SCALE", img, scale=m.math("DIVIDE", 1.0, m.math("MAXIMUM", light, 1.0))), side, m.math("MULTIPLY", side, 0.08))
    smeared = m.vec("SCALE", wide, scale=m.math("DIVIDE", light, m.math("MAXIMUM", m.vec("DOT_PRODUCT", wide, luma), 1e-6)))
    # crisp edges, worked out on square roots so bright spots do not get black rings
    root = m.vec("MAXIMUM", smeared, (0.0, 0.0, 0.0))
    root = m.vec("POWER", root, (0.5, 0.5, 0.5)) if _has_vector_power() else m.join(*(m.math("SQRT", c) for c in _xyz(m, root)))
    near = m.math("MULTIPLY", 0.0016, height)
    part = m.math("MINIMUM", m.math("DIVIDE", near, 2.0), 1.0)
    near = m.math("MAXIMUM", near, 2.0)
    edge = m.vec("SUBTRACT", root, m.blur(root, near, near))
    root = m.vec("MAXIMUM", m.vec("ADD", root, m.vec("SCALE", edge, scale=m.math("MULTIPLY", m.math("MULTIPLY", v["crisp"], part), 1.1))), (0.0, 0.0, 0.0))
    rgb = m.vec("MULTIPLY", root, root)

    # darker towards the corners
    at = m.node("CompositorNodeImageCoordinates")
    m.put(at.inputs[0], lens.outputs[0])
    pos = m.vec("SUBTRACT", at.outputs["Normalized"], (0.5, 0.5, 0.0))
    r2 = m.math("MULTIPLY", m.vec("DOT_PRODUCT", pos, pos), 2.0)
    rgb = m.vec("SCALE", rgb, scale=m.math("POWER", m.math("SUBTRACT", 1.0, v["edges"]), m.math("POWER", r2, 1.3)))

    # colour
    rgb = m.vec("MULTIPLY", rgb, m.join(v["red"], v["green"], v["blue"]))
    grey = m.vec("DOT_PRODUCT", rgb, luma)
    grey = m.join(grey, grey, grey)
    rgb = m.vec("ADD", grey, m.vec("SCALE", m.vec("SUBTRACT", rgb, grey), scale=v["saturation"]))
    rgb = m.vec("MAXIMUM", rgb, (0.0, 0.0, 0.0))
    rgb = m.join(*(m.math("MULTIPLY", m.math("POWER", m.math("DIVIDE", c, 0.18), v["contrast"]), 0.18) for c in _xyz(m, rgb)))
    up = m.math("MULTIPLY", v["fade"], 0.035)
    rgb = m.vec("ADD", rgb, m.join(up, up, up))

    # grain: a new pattern every frame, strongest where film and sensors show it, a little in the blacks
    time = m.node("CompositorNodeSceneTime").outputs["Frame"]
    wide = m.math("MULTIPLY", v["grain_size"], height)
    cell = m.math("DIVIDE", 1.0, m.math("MAXIMUM", wide, 0.35))
    grain = m.math("MULTIPLY", v["grain"], m.math("MINIMUM", wide, 1.0))      # grains smaller than a pixel melt together
    pat = m.node("ShaderNodeTexNoise", "Grain", noise_dimensions="4D")
    m.put(pat.inputs["Vector"], m.vec("SCALE", at.outputs["Pixel"], scale=cell))
    m.put(pat.inputs["W"], m.math("MULTIPLY", time, 7.317))
    pat.inputs["Scale"].default_value = 0.71
    pat.inputs["Detail"].default_value = 1.0
    one = m.math("SUBTRACT", pat.outputs[0], 0.5)
    many = m.vec("SUBTRACT", pat.outputs["Color"], (0.5, 0.5, 0.5))
    plain = m.join(one, one, one)
    noise = m.vec("ADD", plain, m.vec("SCALE", m.vec("SUBTRACT", many, plain), scale=v["grain_color"]))
    stops = m.vec("SCALE", noise, scale=m.math("MULTIPLY", grain, 4.0))
    rgb = m.join(*(m.math("MULTIPLY", c, m.math("POWER", 2.0, s)) for c, s in zip(_xyz(m, rgb), _xyz(m, stops))))
    rgb = m.vec("ADD", rgb, m.vec("SCALE", noise, scale=m.math("MULTIPLY", grain, 0.03)))
    rgb = m.vec("MAXIMUM", rgb, (0.0, 0.0, 0.0))

    # tape: noise in long flat streaks, a few white dropouts, a noisy band and a torn strip at the bottom
    wide = m.math("DIVIDE", m.math("MULTIPLY", low.outputs[0], TAPE_LINES), 110.0)          # long, so they never cross into a weave
    streak = _wave(m, m.join(wide, line, now), 0.9)
    rgb = m.vec("SCALE", rgb, scale=m.math("POWER", 2.0, m.math("MULTIPLY", streak, m.math("MULTIPLY", v["tape"], m.math("ADD", m.math("ADD", 0.6, foot), m.math("MULTIPLY", band, 2.0))))))
    drop = _wave(m, m.join(m.math("MULTIPLY", wide, 3.0), m.math("ADD", m.math("MULTIPLY", row, 5.37), 91.7), now), 0.9)
    need = m.math("SUBTRACT", 0.37, m.math("ADD", m.math("MULTIPLY", foot, 0.25), m.math("MULTIPLY", band, 0.10)))
    white = m.math("MULTIPLY", m.math("MINIMUM", m.math("MAXIMUM", m.math("MULTIPLY", m.math("SUBTRACT", drop, need), 8.0), 0.0), 1.0),
                   m.math("MULTIPLY", v["tape"], 0.55))
    # the band is a storm of short broken specks, long and short ones on top of each other, so it hides the picture and never bends it
    at_row = m.math("ADD", m.math("MULTIPLY", row, 5.37), 17.3)
    spot = m.math("ADD", _wave(m, m.join(m.math("MULTIPLY", wide, 14.0), at_row, now), 0.9),
                  m.math("MULTIPLY", _wave(m, m.join(m.math("MULTIPLY", wide, 70.0), at_row, now), 0.9), 0.8))
    spot = m.math("MULTIPLY", m.math("SUBTRACT", spot, m.math("SUBTRACT", 0.42, m.math("MULTIPLY", band, 0.42))), 3.5)
    spot = m.math("MULTIPLY", m.math("MULTIPLY", m.math("MINIMUM", m.math("MAXIMUM", spot, 0.0), 1.0), m.math("MINIMUM", m.math("MULTIPLY", band, 4.0), 1.0)),
                  m.math("MULTIPLY", v["tape"], 0.9))
    white = m.math("ADD", white, spot)
    rgb = m.vec("ADD", rgb, m.join(white, white, white))
    rgb = m.vec("SCALE", rgb, scale=m.math("DIVIDE", 1.0, level))

    # see-through renders stay see-through
    red, green, blue = _xyz(m, rgb)
    pack = m.node("CompositorNodeCombineColor")
    limit = m.math("MINIMUM", m.math("MAXIMUM", alpha, 0.0), 1.0)
    seen = m.math("GREATER_THAN", alpha, 0.0)
    for i, c in enumerate((red, green, blue)):
        m.put(pack.inputs[i], m.math("MULTIPLY", c, seen))
    m.put(pack.inputs["Alpha"], limit)
    m.t.links.new(pack.outputs[0], m.node("NodeGroupOutput").inputs[0])
    return g


def _wave(m, at, scale):
    """Smooth noise between about -0.5 and 0.5."""
    n = m.node("ShaderNodeTexNoise", noise_dimensions="3D")
    m.put(n.inputs["Vector"], at)
    n.inputs["Scale"].default_value = scale
    n.inputs["Detail"].default_value = 0.0
    return m.math("SUBTRACT", n.outputs[0], 0.5)


def _has_vector_power():
    return "POWER" in bpy.types.ShaderNodeVectorMath.bl_rna.properties["operation"].enum_items


def _xyz(m, vec):
    n = m.node("ShaderNodeSeparateXYZ")
    m.put(n.inputs[0], vec)
    return n.outputs[0], n.outputs[1], n.outputs[2]


# ---------------------------------------------------------------- in and out of the user's compositor
def _ours(tree):
    return [n for n in tree.nodes if n.type == "GROUP" and n.node_tree and n.node_tree.get(TAG) == "look"]


def _output(tree):
    outs = [n for n in tree.nodes if n.type == "GROUP_OUTPUT"]
    node = next((n for n in outs if n.is_active_output), outs[0] if outs else None)
    if not node:
        return None
    colors = [s for s in node.inputs if s.type == "RGBA"]
    return next((s for s in colors if s.name == "Image"), colors[0] if colors else None)


def put_in(scene):
    """Adds the look in front of the output. Returns a message when that is not possible."""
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
    if tree.library:
        return "Look not added: your compositor is linked from another file"
    end = _output(tree)
    if not end:
        return "Look not added: your compositor has no image output"
    mine = _ours(tree)
    if mine and end.is_linked and end.links[0].from_node in mine and mine[0].inputs[0].is_linked:
        return ""
    for n in mine:
        _bridge(tree, n)
    if not end.is_linked:
        return "Look not added: nothing is connected to your compositor output"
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
        if isinstance(host, bpy.types.Object) and host.get(TAG) and host.users == 0:
            _drop_host(host)
    used = {s.compositing_node_group for s in bpy.data.scenes if s.get(HOST) and s.compositing_node_group}
    for tree in [t for t in bpy.data.node_groups if t.bl_idname == "CompositorNodeTree" and not t.library and t not in used]:
        for n in _ours(tree):
            _bridge(tree, n)
        if tree.get(TAG) == "tree" and len(tree.nodes) == 2:
            for s in bpy.data.scenes:
                if s.compositing_node_group == tree:
                    s.compositing_node_group = None
            bpy.data.node_groups.remove(tree)
    g = _find_group()
    if g and g.users == 0:
        bpy.data.node_groups.remove(g)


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
            fc = act.fcurve_ensure_for_datablock(host, f'["{n}"]')
            fc.keyframe_points.clear()
            fc.keyframe_points.add(len(rows))
            for kp, (frame, vals) in zip(fc.keyframe_points, rows):
                kp.co = (frame, vals[i])
                kp.interpolation = "CONSTANT"
            fc.update()
            host[n] = float(fc.evaluate(now))
    host.update_tag()


# ---------------------------------------------------------------- viewport
def views():
    wm = bpy.context.window_manager
    for win in wm.windows if wm else ():
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                yield area.spaces.active.shading


def showing():
    return any(s.use_compositor != "DISABLED" for s in views())


# Blender's undo brings back the scene but never the 3D views. So CamFX remembers which views it switched off, while Blender is open.
_closed = {}


def close_views(scene):
    mine = [s for s in views() if s.use_compositor == "CAMERA"]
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
