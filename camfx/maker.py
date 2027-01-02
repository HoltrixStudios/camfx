# SPDX-License-Identifier: GPL-3.0-or-later
"""Makes the nodes of the look. This is the one for Blender 4.5 and up, see older.py for the others."""
import bpy

TAG = "cfx"
HOST = "cfx_look"
SPEED = 3.173           # how much the tape noise changes from frame to frame
LUMA = (0.2126, 0.7152, 0.0722)
# the lens node of Blender 4.5 fills in what is see-through, from 5.0 on it does not. For 4.2 to 4.4 see older.py
FILLS = hasattr(bpy.types, "CompositorNodeImageCoordinates") and "compositing_node_group" not in bpy.types.Scene.bl_rna.properties


def path(name):
    """Where the scene keeps a number of the look."""
    return f'["{HOST}"]["{name}"]'


def menu(n, name, value):
    if name in n.inputs:
        try:
            n.inputs[name].default_value = value
        except TypeError:
            pass


class Maker:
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

    def xyz(self, vec):
        n = self.node("ShaderNodeSeparateXYZ")
        self.put(n.inputs[0], vec)
        return n.outputs[0], n.outputs[1], n.outputs[2]

    def root(self, vec):
        if "POWER" in bpy.types.ShaderNodeVectorMath.bl_rna.properties["operation"].enum_items:
            return self.vec("POWER", vec, (0.5, 0.5, 0.5))
        return self.join(*(self.math("SQRT", c) for c in self.xyz(vec)))

    def value(self, name, neutral, path):
        """A number that is read from the scene that is being rendered."""
        n = self.node("ShaderNodeValue", name)
        n.name = name
        n.outputs[0].default_value = neutral
        self.drive(n.outputs[0], -1, "v", neutral, v=path)
        return n.outputs[0]

    def drive(self, sock, index, expr, neutral, **paths):
        d = sock.driver_add("default_value", index).driver
        d.expression = expr
        for key, path in paths.items():
            v = d.variables.new()
            v.name = key
            v.type = "CONTEXT_PROP"
            t = v.targets[0]
            t.context_property = "ACTIVE_SCENE"
            t.data_path = path
            t.use_fallback_value = True
            t.fallback_value = neutral

    # ------------------------------------------------ size and place
    def place(self, img):
        """Where a pixel is, 0 to 1 from left to right and from bottom to top."""
        n = self.node("CompositorNodeImageCoordinates")
        self.put(n.inputs[0], img)
        return n.outputs["Normalized"]

    def height(self, img):
        n = self.node("CompositorNodeImageInfo")
        self.put(n.inputs[0], img)
        return self.xyz(n.outputs["Dimensions"])[1]

    seen_height = height

    # ------------------------------------------------ picture
    def blur(self, img, height, share, least=0.0, flat=1.0, by=None):
        """share: size as a part of the height. flat: how much less it blurs up and down. by: name and value of the setting that it follows."""
        size = self.math("MULTIPLY", self.math("MULTIPLY", by[1], share) if by else share, height)
        if least:
            size = self.math("MAXIMUM", size, least)
        n = self.node("CompositorNodeBlur")
        self.put(n.inputs["Image"], img)
        self.put(n.inputs["Size"], self.join(size, self.math("MULTIPLY", size, flat) if flat != 1 else size))
        menu(n, "Type", "Gaussian")
        return n.outputs[0]

    def sideways(self, img, pixels, across, _up, _tape):
        """Moves every pixel sideways by its own distance. The edge of the picture is stretched into the gap."""
        n = self.node("CompositorNodeDisplace", "Uneven tape lines")
        self.put(n.inputs["Image"], img)
        if "Extension X" in n.inputs:
            self.put(n.inputs["Displacement"], self.join(pixels))
            menu(n, "Extension X", "Extend")
            menu(n, "Extension Y", "Extend")
        else:
            width = self.width(img)
            at = self.math("MULTIPLY", across, width)
            pixels = self.math("MINIMUM", pixels, self.math("SUBTRACT", at, 0.5))
            pixels = self.math("MAXIMUM", pixels, self.math("ADD", self.math("SUBTRACT", at, width), 0.5))
            self.put(n.inputs["Vector"], self.join(pixels))
            n.inputs["X Scale"].default_value = n.inputs["Y Scale"].default_value = 1.0
        return n.outputs[0]

    def width(self, img):
        n = self.node("CompositorNodeImageInfo")
        self.put(n.inputs[0], img)
        return self.xyz(n.outputs["Dimensions"])[0]

    def lens(self, img, bend, fringe):
        out = self._lens(img, bend, fringe)
        if not FILLS:
            return out
        # what is see-through goes through a lens of its own and is put back. The fringe takes red, green and blue from three places
        alpha = self.node("CompositorNodeSeparateColor")
        self.put(alpha.inputs[0], img)
        alpha = alpha.outputs["Alpha"]
        bent = self._lens(self.join(alpha, alpha, alpha), bend, fringe)
        n = self.node("CompositorNodeSetAlpha", mode="REPLACE_ALPHA")
        self.put(n.inputs["Image"], out)
        self.put(n.inputs["Alpha"], self.vec("DOT_PRODUCT", bent, (0.25, 0.5, 0.25)))
        return n.outputs[0]

    def _lens(self, img, bend, fringe):
        n = self.node("CompositorNodeLensdist", "Lens bend and colour fringe")
        self.put(n.inputs["Image"], img)
        self.put(n.inputs["Distortion"], bend)
        self.put(n.inputs["Dispersion"], fringe)
        if "Fit" in n.inputs:
            n.inputs["Fit"].default_value = True
        else:
            n.use_fit = True
        return n.outputs[0]

    def mix(self, a, b, part):
        return self.vec("ADD", self.vec("SCALE", a, scale=self.math("SUBTRACT", 1.0, part)), self.vec("SCALE", b, scale=part))

    def light(self, rgb):
        return self.vec("DOT_PRODUCT", rgb, LUMA)

    def square(self, rgb):
        return self.vec("MULTIPLY", rgb, rgb)

    def away(self, a, b, much):
        """a, further away from b."""
        return self.vec("ADD", a, self.vec("SCALE", self.vec("SUBTRACT", a, b), scale=much))

    def saturation(self, rgb, much):
        grey = self.light(rgb)
        grey = self.join(grey, grey, grey)
        return self.vec("ADD", grey, self.vec("SCALE", self.vec("SUBTRACT", rgb, grey), scale=much))

    def contrast(self, rgb, much):
        """Around middle grey."""
        return self.join(*(self.math("MULTIPLY", self.math("POWER", self.math("DIVIDE", c, 0.18), much), 0.18) for c in self.xyz(rgb)))

    def brighter(self, rgb, stops):
        return self.join(*(self.math("MULTIPLY", c, self.math("POWER", 2.0, s)) for c, s in zip(self.xyz(rgb), self.xyz(stops))))

    def start(self, img):
        return img

    def finish(self, rgb, alpha):
        red, green, blue = self.xyz(rgb)
        pack = self.node("CompositorNodeCombineColor")
        limit = self.math("MINIMUM", self.math("MAXIMUM", alpha, 0.0), 1.0)
        solid = self.math("GREATER_THAN", alpha, 0.0)
        for i, c in enumerate((red, green, blue)):
            self.put(pack.inputs[i], self.math("MULTIPLY", c, solid))
        self.put(pack.inputs["Alpha"], limit)
        return pack.outputs[0]

    # ------------------------------------------------ noise, between about -0.5 and 0.5
    def _wave(self, at, scale):
        n = self.node("ShaderNodeTexNoise", noise_dimensions="3D")
        self.put(n.inputs["Vector"], at)
        n.inputs["Scale"].default_value = scale
        n.inputs["Detail"].default_value = 0.0
        return self.math("SUBTRACT", n.outputs[0], 0.5)

    def by_line(self, line, _lines, now, slower, scale):
        """Changes softly from line to line."""
        return self._wave(self.join(self.math("DIVIDE", line, slower) if slower != 1 else line, now), scale)

    def by_row(self, row, now):
        """Its own for every line."""
        return self._wave(self.join(self.math("MULTIPLY", row, 7.31), now), 0.9)

    def _wide(self, across, lines):
        return self.math("DIVIDE", self.math("MULTIPLY", across, lines), 110.0)          # long, so they never cross into a weave

    def streaks(self, across, line, lines, now):
        """Long and flat."""
        return self._wave(self.join(self._wide(across, lines), line, now), 0.9)

    def specks(self, across, row, lines, now, fine, start):
        """Along the line, another set for every line. fine: how short they are."""
        return self._wave(self.join(self.math("MULTIPLY", self._wide(across, lines), fine), self.math("ADD", self.math("MULTIPLY", row, 5.37), start), now), 0.9)

    def grain(self, img, cell, time):
        """Two layers of fine noise, grey and in colour."""
        at = self.node("CompositorNodeImageCoordinates")
        self.put(at.inputs[0], img)
        n = self.node("ShaderNodeTexNoise", "Grain", noise_dimensions="4D")
        self.put(n.inputs["Vector"], self.vec("SCALE", at.outputs["Pixel"], scale=cell))
        self.put(n.inputs["W"], self.math("MULTIPLY", time, 7.317))
        n.inputs["Scale"].default_value = 0.71
        n.inputs["Detail"].default_value = 1.0
        return self.math("SUBTRACT", n.outputs[0], 0.5), self.vec("SUBTRACT", n.outputs["Color"], (0.5, 0.5, 0.5))
