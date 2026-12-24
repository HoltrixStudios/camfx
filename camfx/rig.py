# SPDX-License-Identifier: GPL-3.0-or-later
"""The hidden helpers that sit between the user's camera and the picture.

The user's camera object keeps its own keyframes, parent and constraints. Two or three constraints at the end of its list add the
moves on top. Its camera data is swapped for a working copy and swapped back on Remove, so the original is never edited.

W twin of the user's camera without the moves   C middle of the subject          D middle of the subject seen from W
P frame at the subject, turned towards W         A orbit, rise and distance       H frame at W            N turn on the spot
B shake and re-aim in camera space               X focus point                    K all numbers and the baked curves"""
import json
import math
import bpy
from mathutils import Matrix, Vector
from . import moves, optics, space
from .cameras import CAMERAS

TAG = "cfx"
PRE = ".CamFX "
CONS = ("CamFX Turn", "CamFX Move", "CamFX Shake")
MANAGED = {"lens", "sensor_width", "sensor_height", "sensor_fit", "clip_start", "clip_end", "name", "angle", "angle_x", "angle_y",
           "lens_unit", "type"}
SLOTS = ("k", "w", "c", "d", "p", "a", "h", "n", "b", "f1", "f2", "x")
NUMBERS = moves.CHANNELS + ("lk", "fp", "lens", "near", "fw", "fr", "zx", "zy", "ex", "u", "v", "dist", "room", "e1", "e2", "s1", "s",
                            "z", "zf", "k", "up", "q", "ua")


class quiet:
    """While this is open, changing a setting from code does not trigger a refresh."""
    depth = 0

    def __enter__(self):
        quiet.depth += 1

    def __exit__(self, *_):
        quiet.depth -= 1


# ---------------------------------------------------------------- small helpers
def is_live(cam):
    return bool(cam and cam.type == "CAMERA" and cam.camfx.on and cam.camfx.k and cam.camfx.w and cam.data.get(TAG))


def user_data(cam):
    """The camera data the user made."""
    return cam.camfx.w.data if is_live(cam) else cam.data


def has_moves(cam):
    return any(c.name in CONS for c in cam.constraints)


def animated(idb, path):
    ad = idb.animation_data
    if not ad:
        return False
    if any(d.data_path == path for d in ad.drivers):
        return True
    strips = [(ad.action, getattr(ad, "action_slot", None))]
    strips += [(s.action, getattr(s, "action_slot", None)) for t in ad.nla_tracks if not t.mute for s in t.strips if s.action]
    return any(fc.data_path == path for act, slot in strips if act and slot for fc in curves_of(act, slot))


def curves_of(action, slot):
    for layer in action.layers:
        for strip in layer.strips:
            bag = strip.channelbag(slot)
            if bag:
                yield from bag.fcurves


def num(k, name):
    return k, f'["{name}"]'


def _source(spec):
    """How one driver variable is read: kind, first thing, what of it, space or second thing."""
    if len(spec) == 3:
        return "TRANSFORMS", spec[0], spec[1], spec[2]
    if not isinstance(spec[1], str):
        return "LOC_DIFF", spec[0], "", spec[1]
    if spec[1][:4] in {"LOC_", "SCAL"}:
        return "TRANSFORMS", spec[0], spec[1], "WORLD_SPACE"
    return "SINGLE_PROP", spec[0], spec[1], ""


def _reads(v, kind, first, what, extra):
    t = v.targets[0]
    if v.type != kind or t.id != first:
        return False
    if kind == "LOC_DIFF":
        return v.targets[1].id == extra
    if kind == "TRANSFORMS":
        return t.transform_type == what and t.transform_space == extra
    return t.data_path == what


def drive(owner, path, expr, index=-1, **variables):
    """Sets a driver. When the same one is there already nothing is touched, so moving a slider stays cheap in heavy scenes."""
    want = {name: _source(spec) for name, spec in variables.items()}
    ad = owner.animation_data
    old = ad.drivers.find(path, index=max(index, 0)) if ad else None
    if old and old.driver.expression == expr and {v.name for v in old.driver.variables} == set(want) and all(
            _reads(v, *want[v.name]) for v in old.driver.variables):
        return
    if old:
        ad.drivers.remove(old)
    fc = owner.driver_add(path, index) if index >= 0 else owner.driver_add(path)
    while fc.modifiers:
        fc.modifiers.remove(fc.modifiers[0])
    d = fc.driver
    d.type = "SCRIPTED"
    for name, (kind, first, what, extra) in want.items():
        v = d.variables.new()
        v.name = name
        v.type = kind
        t = v.targets[0]
        if kind == "SINGLE_PROP":
            if not isinstance(first, bpy.types.Object):
                t.id_type = first.id_type
            t.id, t.data_path = first, what
        elif kind == "TRANSFORMS":
            t.id, t.transform_type, t.transform_space = first, what, extra
        else:
            t.id, v.targets[1].id = first, extra
    d.expression = expr


def _helper(cam, key):
    ob = bpy.data.objects.new(f"{PRE}{key.upper()} {cam.name}", None)
    ob[TAG] = 1
    ob["cfx_cam"] = cam.name
    ob.hide_render = True
    setattr(cam.camfx, key, ob)
    return ob


# ---------------------------------------------------------------- building
def _strip(ob):
    chosen = ob.constraints.active
    chosen = chosen.name if chosen else ""
    for con in [c for c in ob.constraints if c.name.split(".")[0] in CONS]:
        ob.constraints.remove(con)
    if chosen in ob.constraints:
        ob.constraints.active = ob.constraints[chosen]


def make_twin(cam, data):
    old = cam.camfx.w
    w = cam.copy()
    w.name = f"{PRE}W {cam.name}"
    w[TAG] = 1
    w.data = data
    _strip(w)
    w.camfx.on = False
    for s in SLOTS:
        setattr(w.camfx, s, None)
    w.camfx.subject = None
    w.camfx.moves.clear()
    w.camfx.others.clear()
    if old:
        old.user_remap(w)
        bpy.data.objects.remove(old)
    cam.camfx.w = w
    return w


def build(cam):
    """Swap in the working copy and make the helpers. Nothing visible changes yet."""
    with quiet():
        _build(cam)


def _build(cam):
    """Blender turns driver results between 0 and 0.0001 into 0, which would make small motion stick and small numbers vanish. So turns
    are written one full turn back, shifts one unit back, and nothing that is divided by may get that small."""
    fx = cam.camfx
    data = cam.data
    copy = data.copy()
    copy.name = f"{data.name} CamFX"
    copy[TAG] = 1
    make_twin(cam, data)
    cam.data = copy
    for s in SLOTS:
        if s != "w":
            _helper(cam, s)
    k, w, c, d, p, a, h, n, b = (getattr(fx, s) for s in ("k", "w", "c", "d", "p", "a", "h", "n", "b"))
    for name in NUMBERS:
        k[name] = 0.0
    k["zx"] = k["zy"] = k["s1"] = k["s"] = k["zf"] = k["z"] = k["room"] = 1.0
    k["fw"], k["lens"] = 36.0, data.lens

    for i, ax in enumerate("XYZ"):
        drive(p, "location", "v", i, v=(c, "LOC_" + ax))
        drive(h, "location", "v", i, v=(w, "LOC_" + ax))
        drive(fx.x, "location", "a+(b-a)*t", i, a=(fx.f1, "LOC_" + ax), b=(fx.f2, "LOC_" + ax), t=num(k, "fp"))
        drive(a, "scale", "s", i, s=num(k, "s"))
        drive(b, "scale", "1/max(s,.000001)", i, s=num(k, "s"))
        drive(b, "location", "n*d*s/max(q,.000001)-1", i, n=num(k, "t" + "xyz"[i]), d=num(k, "dist"), s=num(k, "s"), q=(w, "SCALE_AVG"))
    b.delta_location = (1, 1, 1)
    drive(p, "rotation_euler", "atan2(b-d,a-c)-2*pi", 2, a=(w, "LOC_X"), b=(w, "LOC_Y"), c=(c, "LOC_X"), d=(c, "LOC_Y"))
    d.parent = w
    con = d.constraints.new("COPY_LOCATION")
    con.target = c
    drive(k, '["dist"]', "d", d=(w, c))
    seen = "max(-2,min(2,a/-z)) if z<-.000001 else 0"
    drive(k, '["u"]', seen, a=(d, "LOC_X", "LOCAL_SPACE"), z=(d, "LOC_Z", "LOCAL_SPACE"))
    drive(k, '["v"]', seen, a=(d, "LOC_Y", "LOCAL_SPACE"), z=(d, "LOC_Z", "LOCAL_SPACE"))
    drive(k, '["room"]', "max(1-n/max(d,.000001),.001)", n=num(k, "near"), d=num(k, "dist"))
    drive(k, '["e1"]', "exp(a+b)-1", a=num(k, "lk"), b=num(k, "lo"))
    drive(k, '["e2"]', "exp(a+b+c)-1", a=num(k, "lk"), b=num(k, "lo"), c=num(k, "ld"))
    for out, src in (("s1", "e1"), ("s", "e2")):
        drive(k, f'["{out}"]', "1+(e if e>0 else e/pow(1+pow(-e/r,10),.1))", e=num(k, src), r=num(k, "room"))
    drive(k, '["z"]', "s/max(t,.000001)*exp(c)", s=num(k, "s"), t=num(k, "s1"), c=num(k, "lc"))
    drive(k, '["q"]', "u*u/(x*x)+v*v/(y*y)", u=num(k, "u"), v=num(k, "v"), x=num(k, "zx"), y=num(k, "zy"))
    drive(k, '["zf"]', "sqrt(max(z*z*(1+q)-q,.25*z*z,.0001))", z=num(k, "z"), q=num(k, "q"))
    drive(k, '["ua"]', "asin(max(-1,min(1,u/(z*x)*sqrt((1+u*u+v*v)/((1+u*u)*(1+q/(z*z)))))))", u=num(k, "u"), v=num(k, "v"), z=num(k, "zf"),
          x=num(k, "zx"), q=num(k, "q"))
    drive(k, '["up"]', "asin(max(-1,min(1,(a-b)/max(d,.000001))))", a=(w, "LOC_Z"), b=(c, "LOC_Z"), d=num(k, "dist"))
    drive(a, "rotation_euler", "z-2*pi", 2, z=num(k, "zr"))
    drive(a, "rotation_euler", "-e/pow(1+pow(abs(e)/max(1.48-b if e>0 else b+1.48,.001),4),.25)-2*pi", 1, e=num(k, "el"), b=num(k, "up"))
    drive(n, "rotation_euler", "p-2*pi", 2, p=num(k, "pan"))
    drive(b, "rotation_euler", "atan(n*k)+atan2(v,sqrt(1+u*u)*cos(a))-atan(v/(z*y))-2*pi", 0, n=num(k, "rx"), k=num(k, "k"), v=num(k, "v"),
          u=num(k, "u"), a=num(k, "ua"), z=num(k, "zf"), y=num(k, "zy"))
    drive(b, "rotation_euler", "atan(n*k)-atan(u)+a-2*pi", 1, n=num(k, "ry"), k=num(k, "k"), u=num(k, "u"), a=num(k, "ua"))
    drive(b, "rotation_euler", "r-2*pi", 2, r=num(k, "rz"))
    fx.on = True


def _constraints(cam, wanted):
    fx = cam.camfx
    have = [c for c in cam.constraints if c.name in CONS]
    if not wanted:
        _strip(cam)
        return
    last = [c.name for c in cam.constraints][-3:]
    if len(have) == 3 and tuple(last) == CONS:
        return
    _strip(cam)
    chosen = cam.constraints.active
    for name, target, frame, mix in ((CONS[0], fx.n, fx.h, "BEFORE_FULL"), (CONS[1], fx.a, fx.p, "BEFORE_FULL"), (CONS[2], fx.b, None, "AFTER_FULL")):
        c = cam.constraints.new("COPY_TRANSFORMS")
        c.name = name
        c.show_expanded = False
        c.target = target
        c.target_space = "WORLD"
        c.mix_mode = mix
        if frame:
            c.owner_space = "CUSTOM"
            c.space_object = frame
    if chosen:
        cam.constraints.active = chosen


# ---------------------------------------------------------------- following the user's edits
_PLAIN = ("location", "rotation_mode", "rotation_euler", "rotation_quaternion", "rotation_axis_angle", "scale", "delta_location",
          "delta_rotation_euler", "delta_rotation_quaternion", "delta_scale", "parent_type", "parent_bone", "matrix_parent_inverse")


def _same(a, b):
    if isinstance(a, Matrix):
        return all(_same(x, y) for x, y in zip(a, b))
    try:
        return all(abs(x - y) < 1e-6 for x, y in zip(a, b)) and len(a) == len(b)
    except TypeError:
        return a == b


def _copyable(con):
    for p in con.bl_rna.properties:
        if not p.is_readonly and p.type != "COLLECTION" and p.identifier not in {"active", "show_expanded", "is_override_data"}:
            yield p.identifier


def mirror(cam):
    """Bring the twin in line with the user's camera. Returns True when something was different."""
    w = cam.camfx.w
    mine = [c for c in cam.constraints if c.name not in CONS]
    theirs = list(w.constraints)
    a, b = cam.animation_data, w.animation_data
    if ([c.type for c in mine] != [c.type for c in theirs] or cam.parent != w.parent or bool(a) != bool(b)
            or (a and (a.action != b.action or a.action_slot != b.action_slot or len(a.drivers) != len(b.drivers)
                       or len(a.nla_tracks) != len(b.nla_tracks)))):
        make_twin(cam, w.data)
        return True
    changed = False
    for name in _PLAIN:
        x = getattr(cam, name)
        if not _same(x, getattr(w, name)):
            setattr(w, name, x)
            changed = True
    for c1, c2 in zip(mine, theirs):
        for name in _copyable(c1):
            x = getattr(c1, name)
            if not _same(x, getattr(c2, name)):
                setattr(c2, name, x)
                changed = True
    return changed


def user_matrix(cam, dg):
    """Where the user's own animation puts the camera at this frame."""
    return space.world(cam.camfx.w if is_live(cam) and has_moves(cam) else cam, dg)


# ---------------------------------------------------------------- subject
def set_subject(cam, obs):
    fx = cam.camfx
    with quiet():
        fx.subject = obs[0] if obs else None
        fx.others.clear()
        for o in obs[1:]:
            fx.others.add().ob = o


def subjects(cam, scene):
    fx = cam.camfx
    return [o for o in [fx.subject] + [i.ob for i in fx.others] if o and o.users_scene]


def _pin(ob, spot):
    ob["hung"] = 0
    ob["spot"] = list(spot)
    ob.parent = None
    ob.matrix_parent_inverse = Matrix()
    ob.location = spot


def _hang(ob, parent):
    if ob.parent != parent:
        ob.parent = parent
        ob.matrix_parent_inverse = Matrix()


def attach(ob, parent, spot, dg):
    """Hang a helper on an object at a world position, so it follows that object."""
    _hang(ob, parent)
    m = space.world(parent, dg)
    if abs(m.determinant()) < 1e-18:
        _pin(ob, spot)
        return
    here = m.inverted() @ spot
    if (ob.location - here).length > 1e-9 * max(1.0, here.length):
        ob.location = here
    ob["spot"] = list(spot)
    ob["hung"] = 1


def let_go(cam, scene, dg):
    """When the subject or a focus object is deleted, its last position stays the target."""
    fx = cam.camfx
    for ob in (fx.c, fx.f1, fx.f2):
        if not ob or not ob.get("hung"):
            continue
        if ob.parent and ob.parent.users_scene:
            now = space.world(ob, dg).translation
            if (now - Vector(ob["spot"])).length > 1e-9:
                ob["spot"] = list(now)
            continue
        _pin(ob, Vector(ob["spot"]))
        if ob == fx.c:
            rest = [i.ob for i in fx.others if i.ob and i.ob.users_scene]
            set_subject(cam, rest)
            fx.lost = not rest
    return fx.lost


def _view_of(scene):
    return bpy.context.view_layer if bpy.context.scene == scene else scene.view_layers[0]


def _your_view(cam, scene):
    """Your own camera: place, half the size of its picture one metre away, and shift."""
    from . import scene_state
    data = user_data(cam)
    size, pa = scene_state.user_size(scene)
    w, h = optics.frame_mm(data, size[0] * pa / size[1])
    shift = [2 * s * max(w, h) / v for s, v in zip((data.shift_x, data.shift_y), (w, h))]
    return user_matrix(cam, _view_of(scene).depsgraph), (w / 2 / data.lens, h / 2 / data.lens), shift


def make_room(cam, scene):
    """In a big scene a strong lens bend shows more in the corners. Measures once how much more there is before the set ends."""
    fx = cam.camfx
    if fx.stay and not fx.spare and space.bend_zoom(*look_bend(fx)) > LITTLE:
        view = _view_of(scene)
        view.update()
        with quiet():
            fx.spare = space.spare(scene, view.depsgraph, *_your_view(cam, scene), user_data(cam).clip_end)


INSIDE = "The camera stands inside that object, so CamFX looks for the subject itself"


def judge(cam, scene, guessed=False):
    """In a big scene the camera must stay where it is: there is no single thing to step closer to, and it would leave the set.
    Something the camera stands inside, such as hilly ground or a room, is no subject: then it is chosen as if nothing was selected.
    Returns True when that happened."""
    fx = cam.camfx
    view = _view_of(scene)
    view.update()
    dg = view.depsgraph
    mat, half_view, shift = _your_view(cam, scene)
    with quiet():
        obs = subjects(cam, scene)
        mid, half, _ = place_subject(cam, scene, dg, mat)
        found = obs
        if obs and half.length < 1e-9:       # an empty: the thing next to it tells
            found = space.find_subject(scene, cam, dg, mat, (), half_view, follow=False)
            if found:
                mid, half = space.bounds(found, dg)
        fx.stay = space.big_scene(scene, dg, mat, found, mid, half, half_view, shift)
        fx.spare = 0.0
        if fx.stay and guessed and obs and found is obs and obs[0] != space.aim(cam) and space.surrounds(obs, dg, mat, half_view, shift):
            set_subject(cam, [])       # moves and focus then use what is in the middle of the picture
            obs = []
        # in a big scene also when there is hardly room to go closer, such as just above hilly ground. 0.12 as in _nearest
        around = obs and found is obs and space.encloses(mat.translation, mid, half, *((0.12, LEAST * 0.35) if fx.stay else ()))
        if around:
            set_subject(cam, [] if guessed else space.find_subject(scene, cam, dg, mat, (), half_view, follow=False))
    if around:
        judge(cam, scene, guessed=True)
        return True
    make_room(cam, scene)
    return False


def place_subject(cam, scene, dg, mat):
    """Puts C in the middle of the subject. Returns middle, half size, moving or not."""
    fx = cam.camfx
    obs = subjects(cam, scene)
    if obs:
        mid, half = space.bounds(obs, dg)
        attach(fx.c, obs[0], mid, dg)
        fx.half = half
        moving = any(o.animation_data or o.parent or o.constraints or o.rigid_body for o in obs)
        fx.lost = False
        return mid, half, moving
    if fx.lost and fx.c.get("spot"):
        return Vector(fx.c["spot"]), Vector(fx.half), False
    data = user_data(cam)
    far = data.dof.focus_distance if data.dof.use_dof else 0.0
    ray = space.view_axis(mat)
    if far <= 0:
        for low in (0, 0.25, 0.5, 0.75):        # with nothing but sky in the middle, the ground below it
            to = ray - mat.to_3x3().col[1].normalized() * low * 0.5 * data.sensor_width / data.lens * 9 / 16
            h = space.hit(scene, dg, mat.translation, mat.translation + to * data.clip_end)
            if h:
                break
        far = (h[2] - mat.translation).dot(ray) if h else 10.0
    fx.half = (0, 0, 0)
    fx.c["hung"] = 0
    _hang(fx.c, fx.w)
    sc = max(sum(abs(x) for x in mat.to_scale()) / 3, 1e-6)
    fx.c.location = (0, 0, -far / sc)
    fx.c["spot"] = list(mat.translation + ray * far)
    return mat.translation + ray * far, Vector((0, 0, 0)), False


# ---------------------------------------------------------------- limits
def _walk(scene, dg, path, margin, solid):
    """How far along the path the camera can go, 0 to 1, and what stopped it."""
    total = sum((b - a).length for a, b in zip(path, path[1:]))
    done = 0.0
    for a, b in zip(path, path[1:]):
        step = b - a
        if step.length < 1e-9:
            continue
        end = b + step.normalized() * margin
        h = space.hit(scene, dg, a, end) if solid.between(a, end) else None
        if h:
            return max(0.0, min(1.0, (done + h[0] - margin) / max(total, 1e-9))), h[1]
        done += step.length
    return 1.0, None


class _Framing:
    """How much of the picture the subject fills, for the user's own shot and for the camera at any point of a move."""

    def __init__(self, cam, pts, mat, mid, near, view0, view1):
        fx, k, data = cam.camfx, cam.camfx.k, user_data(cam)
        self.pts, self.mid, self.near = pts, mid, near
        self.off = mat.translation - mid
        self.dist = self.off.length
        self.turn = mat.to_3x3().normalized()
        self.view, self.zoom = view1, (k["zx"], k["zy"])
        self.bend, self.fringe = look_bend(fx)
        self.shift = [2 * s * max(view1) / v for s, v in zip((data.shift_x, data.shift_y), view1)]
        shift0 = [2 * s * max(view0) / v for s, v in zip((data.shift_x, data.shift_y), view0)]
        c = self.turn.transposed() @ -self.off
        self.at = Vector((c.x / -c.z, c.y / -c.z, -1.0)) if c.z < -1e-9 else None
        self.before = space.fill(pts, mat.translation, self.turn, view0, shift0) if self.at and len(pts) else math.inf

    def fill(self, v, base):
        s1, s = (space.closer(x, self.near, self.dist) for x in (base + v["lo"], base + v["lo"] + v["ld"]))
        z = s / s1 * math.exp(v["lc"])
        off = space.swing(self.off, v["zr"], v["el"], s)
        yaw = Matrix.Rotation(math.atan2(self.off.y, self.off.x), 3, "Z")
        lift = math.asin(max(-1.0, min(1.0, off.z / off.length))) - math.asin(max(-1.0, min(1.0, self.off.z / self.dist)))
        turn = yaw @ Matrix.Rotation(v["zr"], 3, "Z") @ Matrix.Rotation(-lift, 3, "Y") @ yaw.transposed() @ self.turn
        aim = Vector((self.at.x / (z * self.zoom[0]), self.at.y / (z * self.zoom[1]), -1.0))
        turn = turn @ aim.rotation_difference(self.at).to_matrix()
        return space.fill(self.pts, self.mid + off, turn, [x / z for x in self.view], self.shift, self.bend, self.fringe)

    def smallest(self, fn, limit, lo, hi):
        """The value nearest to lo where fn is within the limit. fn falls from lo to hi."""
        if fn(lo) <= limit:
            return lo
        for _ in range(22):
            x = (lo + hi) / 2
            lo, hi = (lo, x) if fn(x) <= limit else (x, hi)
        return hi


def own_path(cam):
    """The user's camera moves or zooms by itself, so how much it shows differs from frame to frame."""
    data = user_data(cam)
    if any(x.animation_data and (x.animation_data.action or x.animation_data.drivers or x.animation_data.nla_tracks)
           for x in (data, cam.camfx.w, *space._parents(cam))):
        return True
    return any(c.name not in CONS and not c.mute and c.type in {"FOLLOW_PATH", "COPY_LOCATION", "COPY_TRANSFORMS", "CHILD_OF", "ARMATURE",
                                                               "TRANSFORM", "ACTION", "PIVOT", "CLAMP_TO", "TRANSFORM_CACHE", "CAMERA_SOLVER"}
               for c in cam.constraints)


def look_bend(fx):
    return (0.0, 0.0) if fx.lens_only else (max(-0.999, min(1.0, fx.bend * fx.amount)), max(0.0, min(1.0, fx.fringe * fx.amount)))


LITTLE = 1.05       # a lens bend this weak shows no more than a hair of what is beside your picture
START = dict(lo=0.0, ld=0.0, lc=0.0, zr=0.0, el=0.0)
FULL = 0.90         # part of the picture the subject may fill at the end of a move
LEAST = 0.25        # a move is never made weaker than this part of its normal size
MOST_BACK = 1.5     # longest step back during a move, as a log distance


def _step_back(framing, m, at, lk):
    """How far the camera backs off during a move around the subject, so that a wider or taller side still fits."""
    limit = max(FULL, framing.fill(at, lk) * 1.001)
    back = 0.0
    n = 24 if m.kind != "ORBIT" else max(24, math.ceil(abs(math.degrees(moves.amount(m))) / 3))
    for i in range(1, n + 1):
        p = i / n
        w = float(moves.away(m, p))
        v = dict(at)
        for name, x in moves.parts(m, p).items():
            v[name] += float(x)

        def wider(more):
            return framing.fill(dict(v, lo=v["lo"] + (more - m.back) * w), lk)
        if w > 1e-3 and wider(back) > limit:
            back = framing.smallest(wider, limit, back, MOST_BACK)
    return back


def _fit_moves(cam, framing, lk):
    """Moves that close in end with the whole subject in the picture at strength 1. When that leaves no room to travel, the first move
    of a shot starts further back instead, so it is always as long as normal. Moves around the subject step back where it gets wider.
    Returns the names of those that cannot."""
    tight = []
    at = dict(START)
    order = sorted((m for m in cam.camfx.moves if m.kind not in moves.SHAKES), key=lambda i: i.start)
    for m in order:
        fit, back = 1.0, 0.0
        if moves.closes_in(m) and framing.before <= 1.0:
            limit = max(FULL, framing.fill(at, lk))
            full = moves.reach(m)

            def after(less):
                v = dict(at)
                for name, x in full.items():
                    v[name] += x * (1 - less)
                return framing.fill(v, lk)
            fit = 1 - framing.smallest(after, limit, 0.0, 1.0)
            if m == order[0]:
                back = sum(abs(x) for x in full.values()) * min(m.strength, 1.0) * (1 - fit)
            elif fit < LEAST:
                fit = LEAST
                tight.append(moves.NAMES[m.kind])
        if abs(m.fit - fit) > 1e-6:
            m.fit = fit
        if moves.goes_around(m) and framing.before <= 1.0:
            back = _step_back(framing, m, at, lk)
        if abs(m.back - back) > 1e-6:
            m.back = back
        if m.kind != "WHIP":
            for name, x in moves.parts(m, 1.0).items():
                at[name] += float(x)
    return tight


def _limits(cam, scene, dg, mat, mid, near):
    """Shortens every move that would run into something."""
    fx = cam.camfx
    off = mat.translation - mid
    dist = off.length
    margin = 0.04 * dist
    at = dict(lo=0.0, ld=0.0, zr=0.0, el=0.0)
    lk = fx.k["lk"]
    solid = space.Barriers(dg)

    def spot(v, base):
        return mid + space.swing(off, v["zr"], v["el"], space.closer(base + v["lo"] + v["ld"], near, dist))
    stopped = []
    if abs(lk) > 1e-9:
        q, ob = _walk(scene, dg, [spot(at, lk * i / 8) for i in range(9)], margin, solid)
        if ob:
            lk *= q
            stopped.append(ob.name)
    for m in sorted(fx.moves, key=lambda i: i.start):
        gain = 1.0
        if m.kind not in moves.SHAKES and m.kind not in {"WHIP", "CRASH"}:
            if moves.closes_in(m) and m.back > 1e-6:
                q, ob = _walk(scene, dg, [spot(dict(at, lo=at["lo"] + m.back * i / 8), lk) for i in range(9)], margin, solid)
                if ob:
                    m.back *= q
                    stopped.append(ob.name)
            path = []
            for i in range(17):
                v = dict(at)
                for name, x in moves.parts(m, i / 16).items():
                    v[name] += float(x)
                path.append(spot(v, lk))
            gain, ob = _walk(scene, dg, path, margin, solid)
            if ob:
                stopped.append(ob.name)
            for name, x in moves.parts(m, 1.0, gain).items():
                at[name] += float(x)
        if abs(m.gain - gain) > 1e-6:
            m.gain = gain
    fx.k["lk"] = lk
    return stopped


def _nearest(cam, mid, half, mat, moving):
    """Closest the camera may come to the middle of the subject."""
    off = mat.translation - mid
    if half.length < 1e-9:
        return 0.05 * off.length
    if moving or cam.animation_data or cam.parent or any(c.name not in CONS for c in cam.constraints):
        reach = half.length
    else:
        turns = [0.0]
        for m in cam.camfx.moves:
            for name, x in moves.parts(m, 1.0).items():
                if name == "zr":
                    turns += [float(x) * i / 12 for i in range(1, 13)]
        reach = max(space.exit_distance(half, space.swing(off, t, 0, 1)) for t in turns)
    return reach + 0.12 * half.length


def _travel(cam, off, near):
    """Which part of each move the camera really makes: it never passes its stop distance and never tips over the top. For the panel."""
    fx, dist, at = cam.camfx, off.length, dict(lo=0.0, el=0.0)

    def place(v, kind):
        if kind == "RISE":
            return math.asin(max(-1.0, min(1.0, space.swing(off, 0.0, v["el"], 1.0).z / max(dist, 1e-9))))
        return math.log(space.closer(fx.k["lk"] + v["lo"], near, dist))
    for m in sorted(fx.moves, key=lambda i: i.start):
        real = 1.0
        if m.kind not in moves.SHAKES and m.kind not in {"WHIP", "CRASH"}:
            a, b = dict(at), dict(at)
            for v, p in ((a, 0.0), (b, 1.0)):
                for name, x in moves.parts(m, p, m.gain).items():
                    name = "lo" if name == "ld" else name
                    v[name] = v.get(name, 0.0) + float(x)
            at = b
            asked = b["el"] - a["el"] if m.kind == "RISE" else b["lo"] - a["lo"]
            if m.kind in {"PUSH", "PULL", "DOLLY", "RISE"} and abs(asked) > 1e-6:
                real = (place(b, m.kind) - place(a, m.kind)) / asked
                real = 1.0 if abs(real - 1) < 0.01 else real
        if abs(m.real - real) > 1e-6:
            m.real = real


# ---------------------------------------------------------------- refresh
def write_curves(cam, scene):
    fx = cam.camfx
    k = fx.k
    fps = scene.render.fps / scene.render.fps_base
    frames, ch = moves.bake(list(fx.moves), fps, scene.frame_start, scene.frame_end)
    out = {n: (frames, v) for n, v in ch.items()}
    if fx.focus == "PULL":
        import numpy as np
        f = np.arange(fx.pull_start - 1, fx.pull_start + fx.pull_length + 2, dtype=np.float64)
        out["fp"] = (f, moves.ease(fx.pull_ease, (f - fx.pull_start) / max(fx.pull_length, 1)))
    ad = k.animation_data_create()
    if out and not ad.action:
        act = bpy.data.actions.new(f"{PRE}{cam.name}")
        act[TAG] = 1
        ad.action = act
    elif not out and ad.action:
        act = ad.action
        ad.action = None
        bpy.data.actions.remove(act)
    if out:
        import numpy as np
        act = ad.action
        for name in moves.CHANNELS + ("fp",):
            fc = act.fcurve_ensure_for_datablock(k, f'["{name}"]') if name in out else None
            if fc is None:
                for layer in act.layers:
                    for strip in layer.strips:
                        for bag in strip.channelbags:
                            old = bag.fcurves.find(f'["{name}"]')
                            if old:
                                bag.fcurves.remove(old)
                k[name] = 0.0
                continue
            f, v = out[name]
            fc.keyframe_points.clear()
            fc.keyframe_points.add(len(f))
            co = np.empty(2 * len(f), dtype=np.float32)
            co[0::2], co[1::2] = f, v
            fc.keyframe_points.foreach_set("co", co)
            fc.keyframe_points.foreach_set("interpolation", np.ones(len(f), dtype=np.int32))
            fc.update()
        now = scene.frame_current_final
        for name, (f, v) in out.items():
            k[name] = float(np.interp(now, f, v))
    else:
        for name in moves.CHANNELS + ("fp",):
            k[name] = 0.0


def _lens(cam):
    """Lens, sensor and depth of field on the working copy."""
    fx, k, data, mine = cam.camfx, cam.camfx.k, user_data(cam), cam.data
    keyed = animated(data, "lens")
    base = num(k, "lens") if fx.own_lens and not keyed else (data, "lens")
    if fx.own_lens and not keyed:
        k["lens"] = fx.lens
    drive(mine, "lens", "l*z", l=base, z=num(k, "zf"))
    drive(k, '["k"]', "w/(2*max(l*z,.001))", w=num(k, "fw"), l=base, z=num(k, "zf"))


def _depth(cam, scene, dist, half):
    fx, k, data, mine = cam.camfx, cam.camfx.k, user_data(cam), cam.data
    ratio = max(scene.unit_settings.scale_length, 1e-9) if scene.unit_settings.system != "NONE" else 1.0
    mode = fx.focus
    ready = fx.f1.get("spot") is not None
    if mode == "POINT" and not ready or mode == "PULL" and not (ready and fx.f2.get("spot") is not None):
        mode = "SUBJECT"
    k["fr"] = 0.8 * min(half)
    if mode in {"POINT", "PULL"} or mode == "KEEP" and data.dof.focus_object:
        mine.driver_remove("dof.focus_distance")
    if mode == "KEEP":
        mine.dof.use_dof = data.dof.use_dof
        mine.dof.focus_object = data.dof.focus_object
        mine.dof.focus_subtarget = data.dof.focus_subtarget
        if not data.dof.focus_object:
            _drive_focus(mine, "max(o+a-b,.0001)", o=(data, "dof.focus_distance"), a=(cam, fx.c), b=(fx.w, fx.c))
    elif mode == "SUBJECT":
        mine.dof.use_dof = True
        mine.dof.focus_object = None
        _drive_focus(mine, "max(a-r,.0001)", a=(cam, fx.c), r=num(k, "fr"))
    else:
        if mode == "POINT":
            k["fp"] = 0.0
        mine.dof.use_dof = True
        mine.dof.focus_object = fx.x
        mine.dof.focus_subtarget = ""
    if fx.own_fstop and not animated(data, "dof.aperture_fstop"):
        mine.dof.aperture_fstop = max(0.1, min(128.0, fx.fstop * ratio))
    else:
        mine.dof.aperture_fstop = data.dof.aperture_fstop


def _drive_focus(mine, expr, **v):
    drive(mine, "dof.focus_distance", expr, **v)


def wanted_ratio(cam, scene_size, pa):
    """Shape of the picture for the chosen camera."""
    fx = cam.camfx
    now = scene_size[0] * pa / scene_size[1]
    if fx.shape == "KEEP" or (fx.shape == "OWN" and fx.preset not in CAMERAS):
        return now
    r = CAMERAS[fx.preset]["frame"] if fx.shape == "OWN" else dict(S16_9=16 / 9, S239=2.39, S1_1=1.0, S4_5=0.8, S9_16=9 / 16)[fx.shape]
    if fx.shape == "OWN" and now < 1:
        r = 1 / r
    return r


def refresh(cam, scene, full=True, lead=False):
    """Works everything out again from the settings. Safe to call any number of times."""
    if is_live(cam):
        with quiet():
            _refresh(cam, scene, full, lead)


def _refresh(cam, scene, full, lead):
    from . import scene_state
    fx = cam.camfx
    k, data, mine = fx.k, user_data(cam), cam.data
    view = _view_of(scene)
    size, pa = scene_state.user_size(scene)
    ratio0 = size[0] * pa / size[1]
    leads = scene_state.leads(cam, scene, lead)
    ratio = wanted_ratio(cam, size, pa) if leads else optics.display_ratio(scene.render)
    w0, h0 = optics.frame_mm(data, ratio0)
    if fx.preset in CAMERAS:
        w1, h1 = optics.crop(CAMERAS[fx.preset]["sensor"], ratio)
        mine.sensor_fit, mine.sensor_width, mine.sensor_height = "HORIZONTAL", w1, h1
    else:
        mine.sensor_fit, mine.sensor_width, mine.sensor_height = data.sensor_fit, data.sensor_width, data.sensor_height
        w1, h1 = optics.frame_mm(data, ratio)
    if leads:
        scene_state.apply(cam, scene, ratio)
    keyed = animated(data, "lens")
    stay = fx.stay and fx.keep_size
    if fx.lens_auto and fx.preset in CAMERAS:
        same = data.lens * min(w1 / w0, h1 / h0) / min(space.bend_zoom(*look_bend(fx)), fx.spare or LITTLE)      # the lens that shows what your own camera showed, and never the end of the set
        lens = max(same, 1.0) if stay else CAMERAS[fx.preset]["lens"]
        if abs(fx.lens - lens) > 1e-4:
            fx.lens = lens
        if stay:
            grow = (data.lens if keyed else lens) / same        # your keyframes, or no lens this short: the sensor makes up for it
            w1, h1 = w1 * grow, h1 * grow
            mine.sensor_width, mine.sensor_height = w1, h1
    k["fw"] = w1
    l1 = fx.lens if fx.own_lens and not keyed else data.lens
    zx, zy = (w0 / data.lens) / (w1 / l1), (h0 / data.lens) / (h1 / l1)
    keep = fx.keep_size and not stay and (abs(zx - 1) > 1e-4 or abs(zy - 1) > 1e-4 or abs(look_bend(fx)[0]) > 1e-4)
    k["zx"], k["zy"] = (zx, zy) if keep else (1.0, 1.0)
    want = math.log(max(zx, zy)) if keep else 0.0
    wanted = bool(fx.moves) or keep
    if full:
        view.update()
        dg = view.depsgraph
        mirror(cam)
        mat = user_matrix(cam, dg)
        mid, half, moving = place_subject(cam, scene, dg, mat)
        k["near"] = _nearest(cam, mid, half, mat, moving) + 2 * min(data.clip_start, 0.02 * half.length)
        obs = subjects(cam, scene)
        turning = any(x.animation_data or x.constraints or x.rigid_body for o in obs for x in (o, *space._parents(o)))
        for spin in (True, False) if turning else (False,):
            framing = _Framing(cam, space.outline(obs, dg, spin), mat, mid, k["near"],
                               (w0 / 2 / data.lens, h0 / 2 / data.lens), (w1 / 2 / l1, h1 / 2 / l1))
            if framing.before <= 1.0:
                break
        if own_path(cam):
            framing.before = math.inf       # the result must not depend on the frame that happens to be open
        if stay:
            framing.before = math.inf       # no steps back to fit a whole house or hill
        if keep and framing.before <= 1.0:
            want = framing.smallest(lambda x: framing.fill(START, x), framing.before * 1.005, want, want + 4.0)
        elif keep:
            want += math.log(space.bend_zoom(*look_bend(fx)))
        k["lk"] = want
        tight = _fit_moves(cam, framing, want)
        stopped = _limits(cam, scene, dg, mat, mid, k["near"])
        _travel(cam, mat.translation - mid, k["near"])
        dist = (mat.translation - mid).length
        k["dist"] = dist
        out = max([0.0] + [moves.amount(m, m.gain) for m in fx.moves if m.kind in {"PULL", "DOLLY"}] + [m.back for m in fx.moves]) + max(0.0, k["lk"])
        least = min([0.0] + [moves.amount(m, m.gain) for m in fx.moves if m.kind in {"PUSH", "DOLLY"}]) + min(0.0, k["lk"])
        if stopped:
            fx.note = "Stopped short of " + ", ".join(dict.fromkeys(stopped))
        elif least < -1e-4 and k["near"] >= 0.99 * dist:
            fx.note = "The camera is already as close as it can go"
        elif tight:
            fx.note = f"The subject already fills the picture, so {tight[0]} ends tighter than the whole of it"
        elif stay and fx.own_lens:
            fx.note = "Big scene: camera stays, lens adapts" if fx.lens_auto else "Big scene: the camera stays put"
        else:
            fx.note = ""
        gap = max(space.closer(least, k["near"], dist) * dist - half.length, k["near"] - space.exit_distance(half, mat.translation - mid), 0.0)
        mine.clip_start = max(gap * 0.25, 1e-5) if half.length > 0 and gap < data.clip_start * 1.5 else data.clip_start
        mine.clip_end = max(data.clip_end, (dist + half.length) * math.exp(out) * 4) if half.length > 0 else data.clip_end
        fx.far = dist
    write_curves(cam, scene)
    _lens(cam)
    _depth(cam, scene, fx.far, fx.half)
    _constraints(cam, wanted)
    fx.sig = signature(cam, scene)
    for o in (k, mine, cam):
        o.update_tag()
    scene_state.sync_look(scene)


def signature(cam, scene):
    r = scene.render
    return json.dumps([r.fps, round(r.fps_base, 5), r.resolution_x, r.resolution_y, round(r.pixel_aspect_x, 4), round(r.pixel_aspect_y, 4),
                       scene.frame_start, scene.frame_end, [c.name for c in cam.constraints], round(scene.unit_settings.scale_length, 9)])


# ---------------------------------------------------------------- taking it out
def _keep_edits(cam):
    """Settings the user changed on the working copy that CamFX does not touch go back to the original data."""
    data, mine = user_data(cam), cam.data
    if data.library:
        return
    for a, b in ((mine, data), (mine.stereo, data.stereo)):
        for p in a.bl_rna.properties:
            if p.is_readonly or p.identifier in MANAGED or p.type not in {"FLOAT", "INT", "BOOLEAN", "ENUM"}:
                continue
            if p.identifier.startswith(("custom_", "use_fake", "use_extra")) or animated(data, p.identifier):
                continue
            try:
                x = getattr(a, p.identifier)
                if not _same(x, getattr(b, p.identifier)):
                    setattr(b, p.identifier, x)
            except (AttributeError, TypeError, ValueError):
                pass


def remove(cam, scenes=None):
    with quiet():
        _remove(cam, scenes)


def _remove(cam, scenes):
    from . import scene_state
    fx = cam.camfx
    mine, data = cam.data, user_data(cam)
    if is_live(cam):
        _keep_edits(cam)
    _strip(cam)
    if data != mine:
        cam.data = data
        if mine.get(TAG) and mine.users == 0:
            bpy.data.cameras.remove(mine)
    act = fx.k.animation_data.action if fx.k and fx.k.animation_data else None
    helpers = [getattr(fx, s) for s in SLOTS if getattr(fx, s)]
    clear(cam)
    for o in helpers:
        if o.get(TAG):
            bpy.data.objects.remove(o)
    if act and act.get(TAG):
        bpy.data.actions.remove(act)
    for sc in scenes or [s for s in bpy.data.scenes if cam.name in s.objects] or list(bpy.data.scenes):
        scene_state.release(cam, sc)
    cam.update_tag()


def clear(cam):
    fx = cam.camfx
    for p in fx.bl_rna.properties:
        if p.identifier not in {"rna_type", "name", "pick", "move_pick", "sharp_cm"} and not (p.is_readonly and p.type != "COLLECTION"):
            if p.type == "COLLECTION":
                getattr(fx, p.identifier).clear()
            else:
                fx.property_unset(p.identifier)


def is_copy(cam):
    """True for a duplicated camera that still uses the helpers of the first one."""
    if not is_live(cam):
        return False
    k = cam.camfx.k
    first = bpy.data.objects.get(k.get("cfx_cam", ""))
    return bool(first and first != cam and first.type == "CAMERA" and first.camfx.k == k)


def adopt(cam, scene):
    """A duplicated camera arrives with the helpers of the first one. Give it its own."""
    fx = cam.camfx
    data, mine = fx.w.data, cam.data
    _strip(cam)
    cam.data = data
    if mine.get(TAG) and mine.users == 0:
        bpy.data.cameras.remove(mine)
    for s in SLOTS:
        setattr(fx, s, None)
    fx.on = False
    if fx.focus in {"POINT", "PULL"}:
        with quiet():
            fx.focus = "SUBJECT"
    build(cam)
    refresh(cam, scene)
