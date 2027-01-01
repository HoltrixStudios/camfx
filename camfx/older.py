# SPDX-License-Identifier: GPL-3.0-or-later
"""The same look in Blender 4.2 to 4.4. The compositor there has no vector maths, no image coordinates and no 3D noise, so those are
made from the nodes it has. Also the warmth setting, which Blender itself has from 4.3 on.

The compositor of 4.2 lists every way through the nodes before it starts. Each time a picture is used twice that list doubles, and taking
it apart into red, green and blue makes it three times as long. So here the picture is used once wherever that is possible."""
import bpy
from mathutils import Matrix, Vector
from .maker import LUMA, SPEED, TAG, Maker, path

WARMTH = tuple(f"warm{i}" for i in range(9))
SAME = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
GRAIN = 0.908           # this noise is a little stronger than the one in newer versions
# pixels of the render: for a driver, because blur and textures take only numbers that are known before the nodes start
_R = dict(p="render.resolution_percentage", o="render.use_border", c="render.use_crop_to_border")
_WIDE = "floor(s*p/100)*(b-a if o and c else 1)", dict(_R, s="render.resolution_x", a="render.border_min_x", b="render.border_max_x")
_TALL = "floor(S*p/100)*(B-A if o and c else 1)", dict(_R, S="render.resolution_y", A="render.border_min_y", B="render.border_max_y")
_MIX = dict(ADD="ADD", SUBTRACT="SUBTRACT", MULTIPLY="MULTIPLY", SCALE="MULTIPLY", MAXIMUM="LIGHTEN")


def needed():
    return not hasattr(bpy.types, "CompositorNodeImageCoordinates")


def own_warmth():
    """True when Blender has no white balance, so the look has to do it."""
    return "use_white_balance" not in bpy.types.ColorManagedViewSettings.bl_rna.properties


# the colour of light by temperature, as Blender's own white balance has it: 1000000 / kelvin, u, v, slope
_LIGHT = ((0, .18006, .26352, -.24341), (10, .18066, .26589, -.25479), (20, .18133, .26846, -.26876), (30, .18208, .27119, -.28539),
          (40, .18293, .27407, -.30470), (50, .18388, .27709, -.32675), (60, .18494, .28021, -.35156), (70, .18611, .28342, -.37915),
          (80, .18740, .28668, -.40955), (90, .18880, .28997, -.44278), (100, .19032, .29326, -.47888), (125, .19462, .30141, -.58204),
          (150, .19962, .30921, -.70471), (175, .20525, .31647, -.84901), (200, .21142, .32312, -1.0182), (225, .21807, .32909, -1.2168),
          (250, .22511, .33439, -1.4512), (275, .23247, .33904, -1.7298), (300, .24010, .34308, -2.0637), (325, .24792, .34655, -2.4681),
          (350, .25591, .34951, -2.9641), (375, .26400, .35200, -3.5814), (400, .27218, .35407, -4.3633), (425, .28039, .35577, -5.3762),
          (450, .28863, .35714, -6.7262), (475, .29685, .35823, -8.5955), (500, .30505, .35907, -11.324), (525, .31320, .35968, -15.628),
          (550, .32129, .36011, -23.325), (575, .32931, .36038, -40.770), (600, .33724, .36051, -116.45))
_XYZ = Matrix(((0.4123908, 0.3575843, 0.1804808), (0.2126390, 0.7151687, 0.0721923), (0.0193308, 0.1191948, 0.9505322)))
_EYE = Matrix(((0.8951, 0.2664, -0.1614), (-0.7502, 1.7135, 0.0367), (0.0389, -0.0685, 1.0296)))


def warmth(kelvin, tint=10.0):
    """Three rows of three: what Blender's white balance does to red, green and blue."""
    mired = min(max(1e6 / kelvin, 1e-3), 600.0)
    i = next(i for i, e in enumerate(_LIGHT) if e[0] >= mired)
    a, b = _LIGHT[i - 1], _LIGHT[i]
    f = (mired - a[0]) / (b[0] - a[0])
    side = Vector((1.0, a[3])).normalized().lerp(Vector((1.0, b[3])).normalized(), f).normalized() * tint / 3000.0
    u, v = a[1] + (b[1] - a[1]) * f - side.x, a[2] + (b[2] - a[2]) * f - side.y
    x, y = 3 * u / (2 * u - 8 * v + 4), 2 * v / (2 * u - 8 * v + 4)
    light, white = _EYE @ Vector((x / y, 1.0, (1 - x - y) / y)), _EYE @ (_XYZ @ Vector((1.0, 1.0, 1.0)))
    m = _XYZ.inverted() @ _EYE.inverted() @ Matrix.Diagonal([w / c for w, c in zip(white, light)]) @ _EYE @ _XYZ
    return tuple(c for row in m for c in row)


def warm(m, rgb, v):
    """Red, green and blue, each times what it adds to all three."""
    parts = [m.vec("SCALE", m.join(v[i], v[i + 3], v[i + 6]), scale=c) for i, c in enumerate(m.xyz(rgb))]
    return m.vec("ADD", m.vec("ADD", parts[0], parts[1]), parts[2])


def _texture(key, kind, **props):
    """The textures are data of their own. They go when the look goes."""
    t = next((t for t in bpy.data.textures if t.get(TAG) == key and not t.library), None)
    if not t:
        t = bpy.data.textures.new(f".CamFX {key}", kind)
        t[TAG] = key
        for k, v in props.items():
            setattr(t, k, v)
    return t


def drop_textures():
    for t in [t for t in bpy.data.textures if t.get(TAG) and not t.library and t.users == 0]:
        bpy.data.textures.remove(t)


class Older(Maker):
    def node(self, kind, label="", **props):
        return super().node(kind.replace("ShaderNode", "CompositorNode"), label, **props)

    def vec(self, op, a, b=None, scale=None):
        if op == "DOT_PRODUCT":
            x, y, z = (self.math("MULTIPLY", p, q) for p, q in zip(self.xyz(a), self.xyz(b)))
            return self.math("ADD", self.math("ADD", x, y), z)
        n = self.node("CompositorNodeMixRGB", blend_type=_MIX[op])
        n.inputs[0].default_value = 1.0
        for s, v in zip(n.inputs[1:], (a, scale if op == "SCALE" else b)):
            self.put(s, v if isinstance(v, bpy.types.NodeSocket) else (*v, 1.0) if isinstance(v, tuple) else (v, v, v, 1.0))
        return n.outputs[0]

    def xyz(self, v):
        return v if isinstance(v, tuple) else super().xyz(v)

    def power(self, rgb, much):
        n = self.node("CompositorNodeGamma")
        self.put(n.inputs[0], rgb)
        self.put(n.inputs[1], much)
        return n.outputs[0]

    def root(self, rgb):
        return self.power(rgb, 0.5)

    def square(self, rgb):
        return self.power(rgb, 2.0)

    def contrast(self, rgb, much):
        return self.vec("SCALE", self.power(self.vec("SCALE", rgb, scale=1 / 0.18), much), scale=0.18)

    def light(self, rgb):
        n = self.node("CompositorNodeRGBToBW")
        self.put(n.inputs[0], rgb)
        return n.outputs[0]

    def away(self, a, b, much):
        return self.vec("SUBTRACT", self.vec("SCALE", a, scale=self.math("ADD", much, 1.0)), self.vec("SCALE", b, scale=much))

    def saturation(self, rgb, much):
        return self.vec("ADD", self.vec("SCALE", rgb, scale=much), self.math("MULTIPLY", self.light(rgb), self.math("SUBTRACT", 1.0, much)))

    def brighter(self, rgb, stops):
        return self.vec("MULTIPLY", rgb, self.join(*(self.math("POWER", 2.0, s) for s in self.xyz(stops))))

    def start(self, img):
        self.came = img
        self.sized = self.node("CompositorNodeSetAlpha", mode="REPLACE_ALPHA")
        return self.sized.outputs[0]

    def finish(self, rgb, alpha):
        # In a cropped render a texture takes the size of the whole frame, unless it first meets the picture. So the picture passes all of them
        # before anything else, and gets its own alpha back.
        own = self.node("CompositorNodeSeparateColor")
        self.put(own.inputs[0], self.came)
        met = self.came
        for n in [n for n in self.t.nodes if n.bl_idname == "CompositorNodeTexture"]:
            met = self._alpha(met, n.outputs["Value"])
        self.put(self.sized.inputs["Image"], met)
        self.put(self.sized.inputs["Alpha"], own.outputs["Alpha"])
        solid = self.vec("SCALE", rgb, scale=self.math("GREATER_THAN", alpha, 0.0))
        return self._alpha(solid, self.math("MINIMUM", self.math("MAXIMUM", alpha, 0.0), 1.0))

    # ------------------------------------------------ size and place
    def _ramp(self, up):
        n = self.node("CompositorNodeTexture", "Bottom to top" if up else "Left to right")
        n.texture = _texture("Up" if up else "Across", "BLEND", use_flip_axis="VERTICAL" if up else "HORIZONTAL")
        return n.outputs["Value"]

    def place(self, _img):
        return self.join(self._ramp(False), self._ramp(True))

    def height(self, _img):
        """Pixels of the render, known before anything is worked out."""
        n = self.node("CompositorNodeValue", "Render height")
        self.drive(n.outputs[0], -1, _TALL[0], 1.0, **_TALL[1])
        return n.outputs[0]

    def _seen(self, up):
        """Pixels of the picture that is being worked on, also in the 3D view: one over the step from each pixel to the next."""
        ramp = self._ramp(up)
        last = self.node("CompositorNodeTranslate", wrap_axis="YAXIS" if up else "XAXIS")
        self.put(last.inputs["Image"], ramp)
        last.inputs["Y" if up else "X"].default_value = 1.0
        mean = self.node("CompositorNodeLevels", "Height" if up else "Width", channel="RED")
        self.put(mean.inputs[0], self.math("MAXIMUM", self.math("SUBTRACT", ramp, last.outputs[0]), 0.0))
        m = mean.outputs["Mean"]
        return self.math("DIVIDE", self.math("ADD", 1.0, self.math("SQRT", self.math("SUBTRACT", 1.0, self.math("MULTIPLY", m, 4.0)))),
                         self.math("MULTIPLY", m, 2.0))

    def seen_height(self, _img):
        return self._seen(True)

    def width(self, _img):
        return self._seen(False)

    # ------------------------------------------------ picture
    def blur(self, img, _height, share, least=0.0, flat=1.0, by=None):
        """As a part of the height, so the 3D view blurs as much as the render."""
        n = self.node("CompositorNodeBlur", filter_type="GAUSS", use_relative=True, aspect_correction="X", factor_x=100.0, factor_y=100.0 * flat)
        self.put(n.inputs["Image"], img)
        self.drive(n.inputs["Size"], -1, f"max({'v*' if by else ''}{share},{least}/({_TALL[0]}))", 0.0, **_TALL[1], **(dict(v=path(by[0])) if by else {}))
        return n.outputs[0]

    def sideways(self, img, pixels, across, up, tape):
        """Takes the two pixels next to the spot and mixes them. The Displace node of 4.2 is half a pixel off without a graphics card."""
        width = self.width(img)
        whole = self.math("FLOOR", pixels)
        at = self.math("SUBTRACT", across, self.math("DIVIDE", whole, width))
        edge = self.math("DIVIDE", 0.25, width)
        near, next_to = (self._pick(img, self.math("MINIMUM", self.math("MAXIMUM", a, edge), self.math("SUBTRACT", 1.0, edge)), up)
                         for a in (at, self.math("SUBTRACT", at, self.math("DIVIDE", 1.0, width))))
        return self._over(img, self._over(near, next_to, self.math("SUBTRACT", pixels, whole)), self.math("GREATER_THAN", tape, 0.0))

    def lens(self, img, bend, fringe):
        """Here the lens node fills in what is see-through. So that goes through a lens of its own, and is put back."""
        alpha = self.node("CompositorNodeSeparateColor")
        self.put(alpha.inputs[0], img)
        bent = super().lens(self.vec("SCALE", alpha.outputs["Alpha"], scale=1.0), bend, fringe)
        alpha = self.light(self.vec("MULTIPLY", bent, tuple(part / luma for part, luma in zip((0.25, 0.5, 0.25), LUMA))))
        return self._alpha(super().lens(img, bend, fringe), alpha)

    def _alpha(self, img, alpha):
        n = self.node("CompositorNodeSetAlpha", mode="REPLACE_ALPHA")
        self.put(n.inputs["Image"], img)
        self.put(n.inputs["Alpha"], alpha)
        return n.outputs[0]

    def _over(self, a, b, part):
        n = self.node("CompositorNodeMixRGB", blend_type="MIX")
        for s, v in zip(n.inputs, (part, a, b)):
            self.put(s, v)
        return n.outputs[0]

    # ------------------------------------------------ noise
    def _clouds(self, x, y, turn, more=0.0, key="Noise", depth=0, **paths):
        """Smooth noise. x and y: how many waves fit in the picture, turn: how much it changes from frame to frame."""
        n = self.node("CompositorNodeTexture", "Noise")
        n.texture = _texture(key, "CLOUDS", noise_basis="IMPROVED_PERLIN", noise_scale=1.0, noise_depth=depth)
        n.inputs["Offset"].default_value = (1.0, 1.0, 0.0)
        self.drive(n.inputs["Offset"], 2, f"f*{turn}+{more}", 1.0, f="frame_current")
        n.inputs["Scale"].default_value = (1.0, 1.0, 1.0)
        for i, v in enumerate((x, y)):
            if isinstance(v, str):
                self.drive(n.inputs["Scale"], i, v, 1.0, **paths)
            else:
                n.inputs["Scale"].default_value[i] = v / 2
        return n.outputs["Value"]

    def _pick(self, img, x, y):
        """The value of another picture at this spot, 0 to 1."""
        n = self.node("CompositorNodeMapUV", filter_type="NEAREST")
        self.put(n.inputs["Image"], img)
        self.put(n.inputs["UV"], self.join(x, y, 1.0))
        return n.outputs[0]

    def by_line(self, _line, lines, now, slower, scale):
        return self.math("SUBTRACT", self._clouds(0.0, lines / slower * scale, SPEED * scale, slower * 0.77), 0.5)

    def by_row(self, row, now):
        spots = self._clouds(20.0, 20.0, SPEED * 0.9, 60.3)
        return self.math("SUBTRACT", self._pick(spots, *(self.math("FRACT", self.math("MULTIPLY", row, k)) for k in (0.7548777, 0.5698403))), 0.5)

    def streaks(self, _across, _line, lines, now):
        return self.math("SUBTRACT", self._clouds(lines / 110.0 * 0.9, lines * 0.9, SPEED * 0.9, 90.1), 0.5)

    def specks(self, across, row, lines, now, fine, start):
        many = self._clouds(lines / 110.0 * fine * 0.9, 120.0, SPEED * 0.9, start + fine)
        return self.math("SUBTRACT", self._pick(many, across, self.math("FRACT", self.math("ADD", self.math("MULTIPLY", row, 0.618034), start))), 0.5)

    def grain(self, _img, _cell, _time):
        across, up = (f"0.355*{side[0]}/max(g*{_TALL[0]},0.35)" for side in (_WIDE, _TALL))
        r, g, b = (self.math("MULTIPLY", self.math("SUBTRACT", self._clouds(across, up, 7.317, more, "Grain", 1, g=path("grain_size"), **{**_WIDE[1], **_TALL[1]}), 0.5), GRAIN)
                   for more in (0.0, 85.37, 170.71))
        return r, self.join(r, g, b)
