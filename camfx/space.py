# SPDX-License-Identifier: GPL-3.0-or-later
"""Finding the subject, its size, and what stands in the camera's way."""
import math
import numpy as np
from mathutils import Matrix, Vector

SOLID = {"MESH", "CURVE", "SURFACE", "META", "FONT", "CURVES", "POINTCLOUD", "GREASEPENCIL"}
CURVED = {"CURVE", "SURFACE", "FONT"}


def evaluated(ob, dg):
    try:
        return ob.evaluated_get(dg)
    except (RuntimeError, ReferenceError):
        return ob


def world(ob, dg):
    return evaluated(ob, dg).matrix_world.copy()


def _has_surface(ob, dg):
    """Shapes without a single face, such as the controls of a character rig, never show in a picture."""
    if ob.instance_type == "COLLECTION" and ob.instance_collection:
        return True
    if ob.type == "MESH":
        if len(ob.data.polygons) or ob.particle_systems or any(m.type == "NODES" for m in ob.modifiers):
            return True
        # Reading the finished mesh makes Blender subdivide it, which is slow on heavy models, so only when nothing else can tell.
        return bool(ob.modifiers and len(evaluated(ob, dg).data.polygons))
    if ob.type == "CURVE":
        c = ob.data
        return bool(c.bevel_depth or c.extrude or c.bevel_object or c.bevel_mode == "PROFILE" or ob.modifiers or (c.dimensions == "2D" and c.fill_mode != "NONE"))
    return ob.type in SOLID


def _shows(ob, dg):
    return not ob.hide_render and ob.display_type not in {"WIRE", "BOUNDS"} and ob.visible_get() and _has_surface(ob, dg)


def family(ob, dg):
    """The object and the parts below it that show up in a picture. Hidden helper parts do not count."""
    parts = [c for c in ob.children_recursive if c.type in SOLID or c.instance_collection]
    seen = [c for c in parts if _shows(c, dg)]
    return [ob] + (seen or parts)


def _box(ob, dg):
    """The eight corners of an object in its own space."""
    e = evaluated(ob, dg)
    if ob.type in CURVED:
        # The box Blender gives for these also counts the radius of each point, 1 unit by default, however thin the tube is.
        try:
            me = e.to_mesh()
            co = np.empty(3 * len(me.vertices), dtype=np.float32) if me else ()
            if len(co):
                me.vertices.foreach_get("co", co)
        except RuntimeError:
            co = ()
        e.to_mesh_clear()
        if len(co):
            ends = co.reshape(-1, 3).min(axis=0).tolist(), co.reshape(-1, 3).max(axis=0).tolist()
            return [Vector((ends[i][0], ends[j][1], ends[k][2])) for i in (0, 1) for j in (0, 1) for k in (0, 1)]
    pts = [Vector(c) for c in e.bound_box]
    if max((p - pts[0]).length for p in pts) < 1e-9:
        pts = [Vector(c) for c in ob.bound_box]
    return pts


def _corners(ob, mat, dg, depth=0):
    out = []
    if ob.type in SOLID:
        out += [mat @ p for p in _box(ob, dg)]
    if ob.instance_type == "COLLECTION" and ob.instance_collection and depth < 4:
        top = mat @ Matrix.Translation(-ob.instance_collection.instance_offset)
        for o in ob.instance_collection.all_objects:
            out += _corners(o, top @ o.matrix_world, dg, depth + 1)
    return out


def bounds(obs, dg):
    """Middle and half size of these objects with their children, in world space."""
    pts = [p for ob in obs for o in family(ob, dg) for p in _corners(o, world(o, dg), dg)]
    if not pts:
        c = world(obs[0], dg).translation
        return c, Vector((0, 0, 0))
    lo = Vector([min(p[i] for p in pts) for i in range(3)])
    hi = Vector([max(p[i] for p in pts) for i in range(3)])
    return (lo + hi) / 2, (hi - lo) / 2


def _spread(n):
    """Directions evenly spread over a ball."""
    i = np.arange(n) + 0.5
    z, a = 1 - 2 * i / n, i * math.pi * (1 + math.sqrt(5))
    r = np.sqrt(1 - z * z)
    return np.stack((r * np.cos(a), r * np.sin(a), z), axis=1)


_AROUND = _spread(96)
_known = {}


def _outermost(pts):
    """The few points that make up the outline of a shape, whatever side it is seen from."""
    if len(pts) <= len(_AROUND):
        return pts
    best, at = np.full(len(_AROUND), -np.inf), np.zeros(len(_AROUND), dtype=np.int64)
    for i in range(0, len(pts), 16384):        # small blocks: several times quicker on millions of points
        far = pts[i:i + 16384] @ _AROUND.T
        k = far.argmax(axis=0)
        top = far[k, np.arange(len(k))]
        new = top > best
        best[new], at[new] = top[new], k[new] + i
    return pts[np.unique(at)]


def _skin(ob, dg, rough=False):
    """Outline points of one object in its own space. The box is used when modifiers change the shape. Rough: a few hundred points of a heavy one, quick."""
    box = np.array(_box(ob, dg), dtype=np.float64)
    if ob.type != "MESH" or len(ob.data.vertices) < 4:
        return box
    lo, hi = box.min(axis=0), box.max(axis=0)
    key = (ob.name_full, len(ob.data.vertices), *np.round(np.concatenate((lo, hi)), 6).tolist())
    count = len(ob.data.vertices)
    if rough and count > 20000 and key not in _known:
        co = np.array([ob.data.vertices[i].co for i in range(0, count, count // 500)], dtype=np.float64)
        slack = 0.2 * np.linalg.norm(hi - lo) + 1e-9
        return co if np.abs(co.min(axis=0) - lo).max() < slack and np.abs(co.max(axis=0) - hi).max() < slack else box
    if key not in _known:
        co = np.empty(3 * len(ob.data.vertices), dtype=np.float32)
        ob.data.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3).astype(np.float64)
        slack = 0.04 * np.linalg.norm(hi - lo) + 1e-9
        same = np.abs(co.min(axis=0) - lo).max() < slack and np.abs(co.max(axis=0) - hi).max() < slack
        if len(_known) > 2000:
            _known.clear()
        _known[key] = _outermost(co) if same else box
    return _known[key]


def outline(obs, dg, turning=False, rough=False):
    """Points that show how much of the picture these objects fill, in world space."""
    out = []
    for ob in obs:
        for o in family(ob, dg):
            if o.instance_type == "COLLECTION" and o.instance_collection:
                out.append(np.array(_corners(o, world(o, dg), dg), dtype=np.float64).reshape(-1, 3))
            elif o.type in SOLID:
                m = np.array(world(o, dg), dtype=np.float64)
                out.append(_skin(o, dg, rough) @ m[:3, :3].T + m[:3, 3])
    pts = np.concatenate(out) if out else np.empty((0, 3))
    if turning and len(pts):
        mid = (pts.min(axis=0) + pts.max(axis=0)) / 2
        turns = [np.array(Matrix.Rotation(i * math.pi / 8, 3, "Z")) for i in range(16)]
        pts = np.concatenate([(pts - mid) @ t.T + mid for t in turns])
    return _outermost(pts)


def fill(pts, eye, turn, half_view, shift=(0.0, 0.0), bend=0.0, fringe=0.0):
    """How far these points reach in the picture: 1 is the edge, more is cut off."""
    p = (pts - np.array(eye)) @ np.array(turn)
    depth = -p[:, 2]
    if not len(p) or depth.min() <= 1e-9:
        return math.inf
    q = p[:, :2] / depth[:, None] / np.array(half_view) - np.array(shift)
    far = float(np.abs(q).max())
    if far > 1 or not (bend or fringe):
        return far
    return float(np.abs(q / (1 + bend * (q * q).sum(axis=1))[:, None]).max()) * bend_zoom(bend, fringe)


def bend_zoom(bend, fringe=0.0):
    """How much Blender's lens bend enlarges the middle of the picture so that no empty corners show."""
    most = max(bend + fringe / 4, bend - fringe / 4)
    return 1 + 2 * most if most > 0 else 1 + most


def exit_distance(half, direction):
    """From the middle of a box to its surface in this direction."""
    d = direction.normalized() if direction.length > 1e-12 else Vector((1, 0, 0))
    return min((half[i] / abs(d[i]) for i in range(3) if abs(d[i]) > 1e-9), default=0.0)


def encloses(eye, mid, half, air=0.0, room=0.0):
    """Is this point inside the box? With air the box is larger by that part of its size, and room is the part of the way to its
    middle that must be left over to count as outside."""
    away = eye - mid
    return half.length > 1e-9 and away.length * (1 - room) <= exit_distance(half, away) + air * half.length


def _open_air(ob):
    """Things a camera can pass: guides, objects that do not render, and pure smoke or fog boxes."""
    if ob.hide_render or ob.display_type in {"WIRE", "BOUNDS"} or ob.type == "VOLUME":
        return True
    mats = [s.material for s in ob.material_slots if s.material]
    if not mats:
        return False
    for m in mats:
        if not m.node_tree:
            return False
        outs = [n for n in m.node_tree.nodes if n.type == "OUTPUT_MATERIAL"]
        if not outs or any(n.inputs["Surface"].is_linked for n in outs):
            return False
    return True


def hit(scene, dg, start, end, skip=()):
    """First solid object between two points: (distance, object, point) or None."""
    d = end - start
    total = d.length
    if total < 1e-9:
        return None
    d /= total
    done = 0.0
    for _ in range(24):
        ok, loc, _n, _i, ob, _m = scene.ray_cast(dg, start + d * done, d, distance=total - done)
        if not ok:
            return None
        o = ob.original if ob.original else ob
        far = (loc - start).length
        if o not in skip and not _open_air(o):
            return far, o, loc
        done = far + max(total * 1e-5, 1e-6)
        if done >= total:
            return None
    return None


class Barriers:
    """The boxes of everything in the scene. Blender prepares a whole mesh before the first ray can hit it, which takes long on
    heavy models, so rays are only sent where a box is in the way."""

    def __init__(self, dg):
        self.dg, self.boxes = dg, None

    def _read(self):
        out, known = [], {}
        for inst in self.dg.object_instances:
            ob = inst.object
            if ob.type not in SOLID:
                continue
            slow = ob.type in CURVED
            box = known.get(ob.name_full) if slow else None
            if box is None:
                pts = _box(ob, self.dg)
                box = Vector([min(p[i] for p in pts) for i in range(3)]), Vector([max(p[i] for p in pts) for i in range(3)])
                if slow:
                    known[ob.name_full] = box
            try:
                out.append((inst.matrix_world.inverted(), *box))
            except ValueError:
                continue
        return out

    def between(self, start, end):
        if self.boxes is None:
            self.boxes = self._read()
        return any(_crosses(inv @ start, inv @ end, lo, hi) for inv, lo, hi in self.boxes)


def _crosses(a, b, lo, hi):
    """Does the line from a to b touch this box, made a hair larger?"""
    pad = 1e-3 * (hi - lo).length + 1e-6
    near, far = 0.0, 1.0
    for i in range(3):
        d, l, h = b[i] - a[i], lo[i] - pad - a[i], hi[i] + pad - a[i]
        if abs(d) < 1e-12:
            if l > 0 or h < 0:
                return False
            continue
        t0, t1 = sorted((l / d, h / d))
        near, far = max(near, t0), min(far, t1)
        if near > far:
            return False
    return True


def view_axis(mat):
    return -(mat.to_3x3().col[2]).normalized()


def _is_ground(half, dist):
    """Floors and backdrops are not the subject."""
    return max(half) > 3.0 * max(dist, 1e-6)


def aim(cam):
    """The object this camera is told to follow or to focus on."""
    for con in cam.constraints:
        t = getattr(con, "target", None)
        if con.type in {"TRACK_TO", "DAMPED_TRACK", "LOCKED_TRACK"} and t and not con.mute:
            return t
    return cam.data.dof.focus_object if cam.data.dof.use_dof else None


def find_subject(scene, cam, dg, mat, selected=(), tan=(0.36, 0.2), follow=True):
    """Best guess at what the camera looks at. Returns a list of objects."""
    if follow and aim(cam):
        return [aim(cam)]
    ok = [o for o in selected if o is not cam and (o.type in SOLID or o.type == "EMPTY") and o.name in scene.objects]
    if ok:
        roots = [o for o in ok if not any(p in ok for p in _parents(o))]
        c, h = bounds(roots, dg)
        if not _is_ground(h, (c - mat.translation).length):
            return roots
    eye, best, seen, ranked = mat.translation, None, [], []
    inv = mat.normalized().inverted()
    for o in scene.objects:
        if o.type not in SOLID and not o.instance_collection:
            continue
        if not _shows(o, dg) or _open_air(o):
            continue
        c, h = _own_bounds(o, dg)
        if h.length < 1e-9 or _is_ground(h, (c - eye).length) or _around(eye, c, h):
            continue
        seen.append((o, c, h))
        p = inv @ c
        if p.z > -1e-6:
            continue
        x, y = p.x / -p.z / tan[0], p.y / -p.z / tan[1]
        if abs(x) > 1.05 or abs(y) > 1.05:
            continue
        size = h.length / -p.z / tan[0]
        if size > 1.2:                      # bigger than the picture: more likely a wall or a table
            size = 1.44 / size * (0.2 if min(h) < 0.02 * max(h) else 1.0)
        score = size * math.exp(-1.5 * (x * x + y * y))
        ranked.append((score, o, c, h))
        if best is None or score > best[0]:
            best = ranked[-1]
    if best is None:
        return []
    front = [r for r in ranked if r is not best and r[0] > 0.5 * best[0] and _before(eye, r, best)]
    best = max(front, key=lambda r: r[0], default=best)
    top = best[1]
    while top.parent and top.parent is not cam and top.parent.name in scene.objects:
        c, h = bounds([top.parent], dg)
        if _around(eye, c, h) or _is_ground(h, (c - eye).length):
            break
        top = top.parent
    return [top] if top is not best[1] else _touching(best[1:], seen)


NEAR = 3.0          # metres. Closer than this it is a product on a table, whatever stands around it
BUILDING = 10.0     # metres, half the size. Things this large belong to a place, unless they stand alone


def surrounds(obs, dg, mat, view, shift):
    """Much larger than the picture: walls, ground or sky, not something the camera looks at."""
    return fill(outline(obs, dg, rough=True), mat.translation, mat.to_3x3().normalized(), view, shift) > 1.5


def big_scene(scene, dg, mat, obs, mid, half, view, shift):
    """Is this a picture of a place, such as a landscape, a street or a room, and not of one thing? A few times the distance to one part of
    a place takes the camera out of it. The subject is then larger than the picture, or a building or hill among other things, or a small
    part of a picture full of larger things."""
    metre = scene.unit_settings.scale_length if scene.unit_settings.system != "NONE" else 1.0
    size, eye, turn = half.length, mat.translation, mat.to_3x3().normalized()
    if (mid - eye).length * metre < NEAR:
        return False
    if size < 1e-9:
        return True
    larger = surrounds(obs, dg, mat, view, shift)
    if larger and size * metre > 3.5:
        return True
    share, most = _in_picture(dg, {o for ob in obs for o in family(ob, dg)}, eye, turn, view, shift)
    return most > 3 * size and (larger or share < 0.2) or most > 0 and size * metre > BUILDING


WIDEST = 1.5        # the strongest lens bend shows this much more in the corners


def spare(scene, dg, mat, view, shift, far):
    """How much more than your picture the corners can show before the end of the set comes in: 1 is nothing, WIDEST is all a lens bend asks for.
    Emptiness counts as new when it lies lower than all emptiness you already see, so sky over a landscape is fine."""
    eye, turn = mat.translation, mat.to_3x3().normalized()

    def empty(x, y):
        """Height of this look into the scene if nothing is there, else None."""
        d = (turn @ Vector(((x + shift[0]) * view[0], (y + shift[1]) * view[1], -1))).normalized()
        return None if hit(scene, dg, eye, eye + d * far) else d.z

    seen = [e for x in range(-4, 5) for y in range(-3, 4) if (e := empty(x / 4, y / 3)) is not None]
    low = min(seen, default=math.inf) - 0.02
    edge = [(x / 4, y) for x in range(-4, 5) for y in (-1, 1)] + [(x, y / 2) for x in (-1, 1) for y in (-1, 0, 1)]
    whole = view[0] ** 2 + view[1] ** 2
    for step in range(5, 0, -1):
        more = (WIDEST - 1) * step / 5
        grown = (1 + more * ((x * view[0]) ** 2 + (y * view[1]) ** 2) / whole for x, y in edge)       # a bend shows most in the corners
        if not any((e := empty(x * g, y * g)) is not None and e < low for (x, y), g in zip(edge, grown)):
            return 1 + more
    return 1.0


def _in_picture(dg, own, eye, turn, view, shift):
    """Part of the picture these objects take, and half the size of the largest other solid thing in it. Boxes only, so it stays quick."""
    known, inv, lo, hi, size, mine = {}, [], [], [], [], []
    for inst in dg.object_instances:
        ob = inst.object
        if ob.type not in SOLID:
            continue
        if ob.name_full not in known:
            pts = np.array(_box(ob, dg))
            known[ob.name_full] = None if _open_air(ob.original) else (pts.min(axis=0), pts.max(axis=0))
        box = known[ob.name_full]
        if not box:
            continue
        m = np.array(inst.matrix_world)
        if abs(np.linalg.det(m[:3, :3])) < 1e-30:
            continue
        edge = np.sort(np.linalg.norm(m[:3, :3], axis=0) * (box[1] - box[0]) / 2)
        inv.append(np.linalg.inv(m)[:3])
        lo.append(box[0] - 1e-6)
        hi.append(box[1] + 1e-6)
        size.append(0.0 if edge[0] < 0.02 * edge[2] else np.linalg.norm(edge))        # floors, walls and backdrops do not count
        mine.append(ob.original in own or bool(inst.parent and inst.parent.original in own))
    if not inv:
        return 1.0, 0.0
    inv, lo, hi, size, mine = (np.array(x) for x in (inv, lo, hi, size, mine))
    start = inv[:, :, :3] @ np.array(eye) + inv[:, :, 3]
    inside = ((start > lo) & (start < hi)).all(axis=1)
    seen, hits, rays = inside.copy(), 0, [(x / 8 - 0.9375, y / 4.5 - 0.8889) for x in range(16) for y in range(9)]
    for x, y in rays:
        d = inv[:, :, :3] @ np.array(turn @ Vector(((x + shift[0]) * view[0], (y + shift[1]) * view[1], -1)))
        d[np.abs(d) < 1e-12] = 1e-12
        a, b = (lo - start) / d, (hi - start) / d
        near, far = np.minimum(a, b).max(axis=1), np.maximum(a, b).min(axis=1)
        near[(near > far) | (near < 0) | inside] = np.inf
        i = int(near.argmin())
        if near[i] < np.inf:
            seen[i] = True
            hits += bool(mine[i])
    return hits / len(rays), float(size[seen & ~mine].max(initial=0.0))


def _around(eye, c, h):
    return all(abs(eye[i] - c[i]) <= h[i] for i in range(3))


def _before(eye, a, b):
    """Does a stand clearly in front of b, with b right behind its middle? Then a is the product and b is decoration."""
    gap = 0.02 * (a[3] + b[3]).length
    apart = any(abs(a[2][i] - b[2][i]) > a[3][i] + b[3][i] + gap for i in range(3))
    d, far = a[2] - eye, (b[2] - eye).length
    return apart and d.length < far and _crosses(eye, eye + d.normalized() * 2 * far, b[2] - b[3], b[2] + b[3])


def _touching(first, seen):
    """A lid on its jar, a cap on its bottle: loose parts that touch count as one product, up to a sensible size."""
    lo, hi = first[1] - first[2], first[1] + first[2]
    limit, group = 2.5 * first[2].length, [first[0]]
    rest = sorted((s for s in seen if s[0] is not first[0]), key=lambda s: (s[1] - first[1]).length)[:400]
    grew = True
    while grew:
        grew = False
        for s in list(rest):
            a, b = s[1] - s[2], s[1] + s[2]
            gap = 0.02 * (hi - lo).length
            if any(a[i] > hi[i] + gap or b[i] < lo[i] - gap for i in range(3)):
                continue
            l2 = Vector([min(lo[i], a[i]) for i in range(3)])
            h2 = Vector([max(hi[i], b[i]) for i in range(3)])
            if (h2 - l2).length / 2 > limit or s[2].length > 1.5 * first[2].length:
                continue
            lo, hi, grew = l2, h2, True
            group.append(s[0])
            rest.remove(s)
    return group


def _own_bounds(o, dg):
    pts = _corners(o, world(o, dg), dg) or [world(o, dg).translation]
    lo = Vector([min(p[i] for p in pts) for i in range(3)])
    hi = Vector([max(p[i] for p in pts) for i in range(3)])
    return (lo + hi) / 2, (hi - lo) / 2


def _parents(o):
    while o.parent:
        o = o.parent
        yield o


def swing(offset, turn, lift, scale):
    """Camera position around the subject after an orbit, a rise and a change of distance."""
    d = offset.length
    if d < 1e-9:
        return offset.copy()
    az = math.atan2(offset.y, offset.x) + turn
    el = math.asin(max(-1.0, min(1.0, offset.z / d)))
    el += soft(lift, max(1.48 - el if lift > 0 else el + 1.48, 0.001), 4)
    return Vector((math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el))) * d * scale


def soft(x, room, power):
    """x, bent so that it never goes past the room there is."""
    return x / (1 + (abs(x) / room) ** power) ** (1 / power)


def closer(log_scale, near, dist):
    """Distance factor for a wanted log scale that never goes nearer than allowed."""
    e = math.exp(log_scale) - 1
    if e >= 0:
        return 1 + e
    return 1 + soft(e, max(1 - near / max(dist, 1e-6), 0.001), 10)
