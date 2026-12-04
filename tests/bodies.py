"""Test bodies shaped like the director's AI meshes (voxel-fused, one closed surface)."""

from __future__ import annotations

import bpy
import numpy as np

CURL = [(0, 0.0, 0.97), (0, 0.12, 0.95), (0.0, 0.22, 0.80), (0.02, 0.27, 0.62), (0.10, 0.28, 0.45),
        (0.28, 0.27, 0.36), (0.42, 0.25, 0.36)]


def curled_tail(curl: float = 1.0, r: float = 0.022, voxel: float = 0.008, path=None):
    """The humanoid fixture with a tail rooted inside the rump on the centre line, hanging
    straight down for a while, then curling to the side (+X for curl=1, -X for -1), with a
    tuft. Returns (body object, tail polyline)."""
    import bmesh
    from mathutils import Matrix, Vector

    from forge_bpy import fixture
    bpy.ops.wm.read_homefile(use_empty=True)
    fixture.humanoid({"out": "/tmp/_forge_curl.glb"})
    body = bpy.data.objects["Body"]
    bm = bmesh.new()
    bm.from_mesh(body.data)
    pts = [Vector((p[0] * curl, p[1], p[2])) for p in (path or CURL)]
    for a, b in zip(pts, pts[1:]):
        d = b - a
        m = Matrix.Translation((a + b) / 2) @ d.to_track_quat("Z", "Y").to_matrix().to_4x4()
        bmesh.ops.create_cone(bm, cap_ends=True, segments=12, radius1=r, radius2=r, depth=d.length + r, matrix=m)
    bmesh.ops.create_uvsphere(bm, u_segments=12, v_segments=8, radius=r * 2.2, matrix=Matrix.Translation(pts[-1]))
    bm.to_mesh(body.data)
    bm.free()
    mod = body.modifiers.new("v", "REMESH")
    mod.mode, mod.voxel_size = "VOXEL", voxel
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    me = bpy.data.meshes.new_from_object(body.evaluated_get(dg))
    body.modifiers.remove(mod)
    body.data = me
    return body, pts


def arc(pts, p):
    """(distance to the polyline, arc length at the nearest point)."""
    from mathutils import Vector
    best, acc = (1e9, 0.0), 0.0
    p = Vector(p)
    for a, b in zip(pts, pts[1:]):
        ab = b - a
        t = max(0.0, min(1.0, (p - a).dot(ab) / ab.length_squared))
        d = (p - (a + ab * t)).length
        if d < best[0]:
            best = (d, acc + t * ab.length)
        acc += ab.length
    return best


def biped(arm_dz: float = 0.0, tail: bool = False, res: float = 0.025):
    """A round cartoon biped (metaballs, T-pose). The right arm's hand is arm_dz higher than
    the left one: the pose asymmetry AI meshes have."""
    import bmesh
    from mathutils import Vector
    bpy.ops.wm.read_homefile(use_empty=True)
    mb = bpy.data.metaballs.new("mb")
    mb.resolution, mb.threshold = res, 0.6
    ob = bpy.data.objects.new("mb", mb)
    bpy.context.scene.collection.objects.link(ob)

    def ball(p, r, s=(1, 1, 1)):
        e = mb.elements.new(type="ELLIPSOID")
        e.co, e.radius = p, 1.0
        e.size_x, e.size_y, e.size_z = r * s[0], r * s[1], r * s[2]
        e.stiffness = 2.0

    def chain(a, b, r0, r1, n=14):
        a, b = Vector(a), Vector(b)
        for i in range(n + 1):
            t = i / n
            ball(a.lerp(b, t), (r0 * (1 - t) + r1 * t) * 2.0)
    ball((0, 0, 0.75), 0.75, (1, 0.9, 1.15))
    ball((0, 0, 1.45), 0.5)
    chain((0.3, 0, 1.05), (0.95, 0, 1.10), 0.13, 0.10)
    chain((-0.3, 0, 1.05), (-0.95, 0, 1.10 + arm_dz), 0.13, 0.10)
    for x in (1, -1):
        chain((0.2 * x, 0, 0.5), (0.22 * x, 0, 0.05), 0.16, 0.14, 8)
    if tail:
        chain((0, 0.35, 0.45), (0.25, 0.75, 0.25), 0.04, 0.03, 20)
        ball((0.28, 0.80, 0.24), 0.14)
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    bpy.data.objects.remove(ob)
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new("Body_low", me)
    bpy.context.scene.collection.objects.link(o)
    o["forge_role"], o["forge_part"] = "low", "Body"
    return o


def open_edges(me) -> tuple:
    """(boundary edges, edges with more than two faces)."""
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(me)
    b = sum(1 for e in bm.edges if e.is_boundary)
    nm = sum(1 for e in bm.edges if len(e.link_faces) > 2)
    bm.free()
    return b, nm


def coords(me) -> np.ndarray:
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    return co.reshape(-1, 3).astype(np.float64)


BULL_RUMP = 0.27                             # bull()'s rump (belly ball): its half-width along X


def bull(voxel: float = 0.008, tail_side: float = 0.30, leg_x: float = 0.15, leg_r: float = 0.075,
         ear_z: float = 0.76, tail_r: float = 0.022, tail_root_dx: float = 0.0, strap: int = 0,
         strap_r: float = 0.014, strap_scale: float = 1.0, face: bool = False, tail_leg: int = 0,
         horns: tuple = (1, -1), pouch: int = 0, fin: bool = False):
    """A round cartoon bull (fat belly, big neckless head with a muzzle, short legs, T-pose arms
    with hand balls, horns going sideways then up, flat ears under them, thin tail with a tuft
    curling to +X by tail_side; tail_r: the tail's radius at its root; tail_root_dx: the whole
    tail moved that far along +X, its root off the middle line - the director's bull, whose tail
    sits on one side; a quarter of BULL_RUMP puts its cut wholly on that side); strap: a thin
    strap leaving the flank and looping back onto it (joined to the body at both ends: no clean
    cut) on +X (1), on -X (-1), or none (0) - a small one-sided part, strap_r thick, its path
    scaled by strap_scale about its first point. face: two nostril holes in the muzzle's front
    and a mouth crease under them (pits and a groove pressed into the surface, symmetric).
    tail_leg: the tail instead lies against the back of the leg on +X (1) or -X (-1), its tuft
    fused to the thigh (joined at both ends: no clean cut). horns: the sides that have a horn
    (+X 1, -X -1). pouch: a flat pouch on the hip on +X (1) or -X (-1). fin: a thin crest on the
    back's middle line (its own mirror image)."""
    import bmesh
    from mathutils import Matrix, Vector
    bpy.ops.wm.read_homefile(use_empty=True)
    bm = bmesh.new()

    def ball(c, r, s=(1, 1, 1)):
        m = Matrix.Translation(c) @ Matrix.Diagonal((r * s[0], r * s[1], r * s[2], 1))
        bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=16, radius=1.0, matrix=m)

    def tube(a, b, r1, r2=None):
        a, b = Vector(a), Vector(b)
        d = b - a
        m = Matrix.Translation((a + b) / 2) @ d.to_track_quat("Z", "Y").to_matrix().to_4x4()
        bmesh.ops.create_cone(bm, cap_ends=True, segments=16, radius1=r1, radius2=r1 if r2 is None else r2,
                              depth=d.length, matrix=m)

    def path(pts, radii):
        for (a, b), (r1, r2) in zip(zip(pts, pts[1:]), zip(radii, radii[1:])):
            tube(a, b, r1, r2)
            ball(b, r2)
    ball((0, 0, 0.42), BULL_RUMP, (1.0, 0.95, 1.05))
    ball((0, -0.02, 0.74), 0.17, (1.05, 1.0, 0.95))
    ball((0, -0.17, 0.70), 0.09, (1.1, 0.8, 0.7))
    for x in (1, -1):
        tube((0.15 * x, 0, 0.56), (0.50 * x, 0, 0.56), 0.065, 0.05)
        ball((0.55 * x, 0, 0.56), 0.07, (1.2, 0.9, 0.7))
        tube((leg_x * x, 0, 0.22), (leg_x * x, 0, 0.03), leg_r, leg_r)
        ball((leg_x * x, -0.03, 0.035), leg_r, (1.0, 1.4, 0.46))
        if x in horns:
            path([(0.11 * x, -0.02, 0.84), (0.22 * x, -0.02, 0.87), (0.27 * x, -0.02, 0.93), (0.26 * x, -0.02, 1.0)],
                 [0.04, 0.035, 0.025, 0.006])
        m = Matrix.Translation((0.24 * x, 0.0, ear_z)) @ Matrix.Rotation(-0.25 * x, 4, "Y") @ \
            Matrix.Diagonal((0.09, 0.012, 0.04, 1))
        bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=12, radius=1.0, matrix=m)
    s, dx = tail_side, tail_root_dx
    k = tail_r / 0.022
    if tail_leg:
        t = tail_leg
        path([(0.0, 0.24, 0.30), (0.05 * t, 0.29, 0.22), (0.12 * t, 0.17, 0.17), (leg_x * t, 0.10, 0.15)],
             [0.022 * k, 0.018 * k, 0.016 * k, 0.016 * k])
        ball((leg_x * t, 0.085, 0.14), 0.03, (1.2, 0.8, 1.0))
    else:
        path([(dx, 0.24, 0.30), (0.02 + dx, 0.33, 0.20), (s * 0.4 + dx, 0.37, 0.11), (s + dx, 0.36, 0.09)],
             [0.022 * k, 0.018 * k, 0.016 * k, 0.016 * k])
        ball((s + 0.05 + dx, 0.36, 0.11), 0.05, (1.3, 0.8, 0.9))
    if pouch:
        ball((0.25 * pouch, 0.06, 0.36), 0.065, (0.55, 1.0, 1.1))
    if fin:
        ball((0.0, 0.08, 0.68), 0.16, (0.06, 1.0, 0.35))
    if strap:
        pts = [(0.24 * strap, -0.02, 0.50), (0.33 * strap, -0.05, 0.44), (0.34 * strap, -0.06, 0.34),
               (0.25 * strap, -0.05, 0.28)]
        if strap_scale != 1.0:
            pts = [tuple(a + (b - a) * strap_scale for a, b in zip(pts[0], q)) for q in pts]
        path(pts, [strap_r] * 4)
    me = bpy.data.meshes.new("b")
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new("Body", me)
    bpy.context.scene.collection.objects.link(ob)
    mod = ob.modifiers.new("v", "REMESH")
    mod.mode, mod.voxel_size = "VOXEL", voxel
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    ob.data = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    ob.modifiers.remove(mod)
    if face:
        _press_face(ob.data)
    zmin = min(v.co.z for v in ob.data.vertices)
    for v in ob.data.vertices:
        v.co.z -= zmin
    return ob


MUZZLE = (0.0, -0.17, 0.70)                  # bull()'s muzzle ball: its centre and radii
MUZZLE_R = (0.099, 0.072, 0.063)
NOSTRIL = (0.035, 0.715, 0.018, 0.016)       # x (either side), z, radius, depth of each nostril
MOUTH = (0.665, 0.07, 0.009, 0.008)          # the crease's middle z, half width, half breadth, depth


def _press_face(me) -> None:
    """Two nostril pits and a smiling mouth groove pressed into the muzzle's front (along each
    point's normal), both symmetric across X = 0."""
    co = np.array([v.co[:] for v in me.vertices])
    nrm = np.array([v.normal[:] for v in me.vertices])
    front = co[:, 1] < MUZZLE[1] - 0.6 * MUZZLE_R[1]
    push = np.zeros(len(co))
    nx, nz, nr, nd = NOSTRIL
    for sx in (1.0, -1.0):
        d2 = ((co[:, 0] - sx * nx) ** 2 + (co[:, 2] - nz) ** 2) / nr ** 2
        push = np.maximum(push, np.where(front & (d2 < 1.0), nd * (1.0 - d2) ** 2, 0.0))
    mz, mw, mb, md = MOUTH
    curve = mz + 2.0 * co[:, 0] ** 2
    t2 = ((co[:, 2] - curve) / mb) ** 2
    end = np.clip((np.abs(co[:, 0]) - mw) / mb, 0.0, None) ** 2
    push = np.maximum(push, np.where(front & (t2 + end < 1.0), md * (1.0 - t2 - end) ** 2, 0.0))
    co -= nrm * push[:, None]
    me.vertices.foreach_set("co", co.ravel())
    me.update()


def face_mask(me, margin: float = 1.5) -> np.ndarray:
    """The points of bull(face=True)'s nose and mouth: within `margin` of a nostril's or the
    crease's own size of either, on the muzzle's front."""
    co = coords(me)
    front = co[:, 1] < MUZZLE[1] - 0.6 * MUZZLE_R[1]
    nx, nz, nr, _nd = NOSTRIL
    near = np.zeros(len(co), bool)
    for sx in (1.0, -1.0):
        near |= np.hypot(co[:, 0] - sx * nx, co[:, 2] - nz) < margin * nr
    mz, mw, mb, _md = MOUTH
    near |= (np.abs(co[:, 2] - (mz + 2.0 * co[:, 0] ** 2)) < margin * mb) & (np.abs(co[:, 0]) < mw + margin * mb)
    return near & front


def narrow_rump(tail_r: float = 0.06, body_r: float = 0.075, voxel: float = 0.006):
    """A thick tail leaving a narrow body sideways near its rounded end (lizard-like: the
    body there is only about 1.25 tail radii wide). Returns (object, split ids: the tail = 1)."""
    import bmesh
    from mathutils import Matrix, Vector
    bpy.ops.wm.read_homefile(use_empty=True)
    bm = bmesh.new()

    def tube(a, b, r):
        a, b = Vector(a), Vector(b)
        d = b - a
        m = Matrix.Translation((a + b) / 2) @ d.to_track_quat("Z", "Y").to_matrix().to_4x4()
        bmesh.ops.create_cone(bm, cap_ends=True, segments=16, radius1=r, radius2=r, depth=d.length, matrix=m)
    tube((0, -0.4, 0.3), (0, 0.10, 0.3), body_r)
    bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=16, radius=body_r,
                              matrix=Matrix.Translation((0, 0.10, 0.3)))
    tube((0.0, 0.05, 0.3), (0.25, 0.10, 0.3), tail_r)
    tube((0.25, 0.10, 0.3), (0.40, 0.30, 0.3), tail_r * 0.8)
    me = bpy.data.meshes.new("b")
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new("Body", me)
    bpy.context.scene.collection.objects.link(ob)
    mod = ob.modifiers.new("v", "REMESH")
    mod.mode, mod.voxel_size = "VOXEL", voxel
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    ob.data = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    ob.modifiers.remove(mod)
    co = coords(ob.data)
    return ob, (co[:, 0] > body_r * 1.25).astype(np.int32)


def ragged(me, ids, k, seed, p=0.35, rings=6):
    """A part border made ragged the way thickness noise at a fillet makes it: border
    vertices flip in or out at random, then the biggest piece is kept and what it encloses
    filled (as parts._finish_part does)."""
    from forge_bpy.appendages import _components
    from forge_bpy.density import _dilate
    rng = np.random.default_rng(seed)
    R = ids == k
    inner = ~_dilate(~R, me, rings)
    band = _dilate(R, me, rings) & ~inner & ((ids == 0) | R)
    R2 = R ^ (band & (rng.random(len(R)) < p))
    ev = np.empty(len(me.edges) * 2, np.int32)
    me.edges.foreach_get("vertices", ev)
    ev = ev.reshape(-1, 2).astype(np.int64)
    e_in = R2[ev[:, 0]] & R2[ev[:, 1]]
    lab = _components(len(R2), ev[e_in, 0], ev[e_in, 1])
    u, c = np.unique(lab[R2], return_counts=True)
    R2 &= lab == u[np.argmax(c)]
    e_out = ~R2[ev[:, 0]] & ~R2[ev[:, 1]]
    lab2 = _components(len(R2), ev[e_out, 0], ev[e_out, 1])
    u2, c2 = np.unique(lab2[~R2], return_counts=True)
    R2 |= ~R2 & (lab2 != u2[np.argmax(c2)])
    out = ids.copy()
    out[R] = 0
    out[R2] = k
    return out


MUZZLE = (0.0, -0.17, 0.70)                  # bull()'s muzzle ball: centre and radii
MUZZLE_R = (0.099, 0.072, 0.063)


def _taubin(me, passes: int, lam: float = 0.5, mu: float = -0.53) -> None:
    """Smoothing that does not shrink: rounds the sharp creases where voxel-fused balls meet
    into the soft fillets an AI mesh has there."""
    co = coords(me)
    ev = np.empty(len(me.edges) * 2, np.int32)
    me.edges.foreach_get("vertices", ev)
    ev = ev.reshape(-1, 2).astype(np.int64)
    n = len(co)
    deg = np.maximum(np.bincount(ev[:, 0], minlength=n) + np.bincount(ev[:, 1], minlength=n), 1)[:, None]
    for _ in range(passes):
        for f in (lam, mu):
            s = np.zeros_like(co)
            for k in range(3):
                s[:, k] = np.bincount(ev[:, 0], weights=co[ev[:, 1], k], minlength=n) + \
                    np.bincount(ev[:, 1], weights=co[ev[:, 0], k], minlength=n)
            co = co + f * (s / deg - co)
    me.vertices.foreach_set("co", co.astype(np.float32).ravel())
    me.update()


def mouth_head(depth: float = 0.005, width: float = 0.003, voxel: float = 0.004, refine: int = 2,
               phi=(12.0, 112.0), elev=(-62.0, -32.0), fade: float = 0.25, narrow: float = 0.4,
               profile: str = "v"):
    """bull() (belly, neckless head, muzzle, horns, ears, arms, legs, tail) with a lower lip
    under the muzzle, fused, its joins softened to fillets and the mouth made finer (an AI mesh
    is dense everywhere). A mouth line on each side: a V groove `depth` deep and `width` wide each
    side of its line, running round the muzzle from `phi[0]` (deg from the front) to `phi[1]`
    and from `elev[0]` (deg below the muzzle's middle: its front end runs into the concave join
    of lip and muzzle, under the nostril) to `elev[1]` (its back end rises to the mouth corner).
    It fades to nothing over the last `fade` of its length at both ends, narrowing to `narrow`
    of its width. `profile`: the groove's cross-section - "v" (straight walls to a sharp floor),
    "u" (a flat floor between steep walls) or "over" (the upper lip's side steep, almost an
    overhang, the lower side a long slope). Returns (object, the same mesh without the mouth
    line, groove depth per vertex)."""
    import math

    import bmesh
    from mathutils import Matrix, Vector
    from mathutils.bvhtree import BVHTree
    from mathutils.kdtree import KDTree
    bpy.ops.wm.read_homefile(use_empty=True)
    bm = bmesh.new()

    def ball(c, s, u=24, v=16):
        m = Matrix.Translation(c) @ Matrix.Diagonal((s[0], s[1], s[2], 1))
        bmesh.ops.create_uvsphere(bm, u_segments=u, v_segments=v, radius=1.0, matrix=m)

    def tube(a, b, r1, r2):
        a, b = Vector(a), Vector(b)
        d = b - a
        m = Matrix.Translation((a + b) / 2) @ d.to_track_quat("Z", "Y").to_matrix().to_4x4()
        bmesh.ops.create_cone(bm, cap_ends=True, segments=16, radius1=r1, radius2=r2, depth=d.length, matrix=m)

    def path(pts, radii):
        for (a, b), (r1, r2) in zip(zip(pts, pts[1:]), zip(radii, radii[1:])):
            tube(a, b, r1, r2)
            ball(b, (r2, r2, r2))
    ball((0, 0, 0.42), (0.27, 0.2565, 0.2835))
    ball((0, -0.02, 0.74), (0.1785, 0.17, 0.1615), 64, 48)
    ball(MUZZLE, MUZZLE_R, 64, 48)
    ball((0, -0.15, 0.645), (0.08, 0.06, 0.03), 64, 48)          # the lower lip
    for x in (1, -1):
        tube((0.15 * x, 0, 0.56), (0.50 * x, 0, 0.56), 0.065, 0.05)
        ball((0.55 * x, 0, 0.56), (0.084, 0.063, 0.049))
        tube((0.15 * x, 0, 0.22), (0.15 * x, 0, 0.03), 0.075, 0.075)
        ball((0.15 * x, -0.03, 0.035), (0.075, 0.105, 0.0345))
        path([(0.11 * x, -0.02, 0.84), (0.22 * x, -0.02, 0.87), (0.27 * x, -0.02, 0.93), (0.26 * x, -0.02, 1.0)],
             [0.04, 0.035, 0.025, 0.006])
        m = Matrix.Translation((0.24 * x, 0.0, 0.76)) @ Matrix.Rotation(-0.25 * x, 4, "Y") @ \
            Matrix.Diagonal((0.09, 0.012, 0.04, 1))
        bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=12, radius=1.0, matrix=m)
    path([(0, 0.24, 0.30), (0.02, 0.33, 0.20), (0.12, 0.37, 0.11), (0.30, 0.36, 0.09)], [0.022, 0.018, 0.016, 0.016])
    ball((0.35, 0.36, 0.11), (0.065, 0.04, 0.045))
    me = bpy.data.meshes.new("head")
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new("Head", me)
    bpy.context.scene.collection.objects.link(ob)
    mod = ob.modifiers.new("v", "REMESH")
    mod.mode, mod.voxel_size = "VOXEL", voxel
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    ob.data = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    ob.modifiers.remove(mod)
    me = ob.data
    _taubin(me, 20)
    mc = np.array(MUZZLE)
    if refine:
        bm = bmesh.new()
        bm.from_mesh(me)
        es = [e for e in bm.edges if (e.verts[0].co - Vector(mc)).length < 0.15]
        bmesh.ops.subdivide_edges(bm, edges=es, cuts=refine, use_grid_fill=True)
        bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 4])
        bm.to_mesh(me)
        bm.free()
        me.update()
        _taubin(me, 3)
    smooth = me.copy()
    co = coords(me)
    nr = np.empty(len(co) * 3, np.float32)
    me.vertices.foreach_get("normal", nr)
    nr = nr.reshape(-1, 3).astype(np.float64)
    tree = BVHTree.FromPolygons([Vector(c) for c in co], [tuple(p.vertices) for p in me.polygons])
    rad = np.array(MUZZLE_R)
    dense, dense_u = [], []
    for side in (1, -1):
        pts = []
        for t in np.linspace(0.0, 1.0, 361):
            p = math.radians(side * (phi[0] + (phi[1] - phi[0]) * t))
            e = math.radians(elev[0] + (elev[1] - elev[0]) * t)
            d = np.array([rad[0] * math.sin(p) * math.cos(e), -rad[1] * math.cos(p) * math.cos(e),
                          rad[2] * math.sin(e)])
            d /= np.linalg.norm(d)
            h = tree.ray_cast(Vector(mc + d * 0.001), Vector(d), 1.0)
            pts.append(np.array(h[0][:]))
        pts = np.array(pts)
        s = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
        for i in range(len(pts) - 1):
            k = max(1, int((s[i + 1] - s[i]) / (width * 0.1)))
            for j in range(k):
                dense.append(pts[i] + (pts[i + 1] - pts[i]) * j / k)
                dense_u.append((s[i] + (s[i + 1] - s[i]) * j / k) / s[-1])
    kd = KDTree(len(dense))
    for i, p in enumerate(dense):
        kd.insert(Vector(p), i)
    kd.balance()
    off = np.zeros(len(co))
    for i in np.nonzero(np.linalg.norm(co - mc, axis=1) < 0.2)[0]:
        q, j, d = kd.find(Vector(co[i]))
        u = dense_u[j]
        taper = float(np.clip(min(u, 1.0 - u) / fade, 0.0, 1.0))
        taper = taper * taper * (3 - 2 * taper)
        w = width * (narrow + (1.0 - narrow) * taper)
        if profile == "u":
            x = (d / w) ** 4
        elif profile == "over":
            x = d / (0.35 * w) if co[i][2] > q[2] else d / (2.0 * w)
        else:
            x = d / w
        if x < 1.0:
            off[i] = depth * taper * (1.0 - x)
    me.vertices.foreach_set("co", (co - nr * off[:, None]).astype(np.float32).ravel())
    me.update()
    return ob, smooth, off


def _pair(lo, hi, name="Body"):
    """Link a new mesh and its original as Step 4 leaves them (roles, part name)."""
    out = []
    for me, role, nm in ((lo, "low", f"{name}_low"), (hi, "high", name)):
        ob = bpy.data.objects.new(nm, me)
        bpy.context.scene.collection.objects.link(ob)
        ob["forge_role"], ob["forge_part"] = role, name
        out.append(ob)
    return out[0], out[1]


def sphere_pair(scale: float = 1.0, cuts: int = 16, subdivisions: int = 6):
    """A smooth sphere of radius `scale` (the original: an icosphere, triangles) and a quad
    sphere on it (the new mesh: a cube's grid pushed onto it, every point on the original),
    fit source 'whole original'. Returns (low, high)."""
    import bmesh
    from mathutils.bvhtree import BVHTree
    bpy.ops.wm.read_homefile(use_empty=True)
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=subdivisions, radius=scale)
    hi = bpy.data.meshes.new("sphere_high")
    bm.to_mesh(hi)
    bm.free()
    tree = BVHTree.FromPolygons([v.co.copy() for v in hi.vertices], [tuple(p.vertices) for p in hi.polygons])
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=2.0)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=cuts, use_grid_fill=True)
    for v in bm.verts:
        v.co = tree.find_nearest(v.co.normalized() * scale)[0]
    lo = bpy.data.meshes.new("sphere_low")
    bm.to_mesh(lo)
    bm.free()
    lo.attributes.new("forge_fit_src", "INT", "POINT").data.foreach_set("value", np.full(len(lo.vertices), 2, np.int32))
    return _pair(lo, hi)


def crease_plate(scale: float = 1.0, theta: float = 30.0, phi: float = 60.0, n_lo: int = 12, n_hi: int = 240,
                 offset=(0.03, -0.02), plan: bool = True):
    """A plate with a sharp crease (the original's surface turns `phi` degrees across a straight
    line at `theta` degrees to the new mesh's quads), and a quad grid of n_lo x n_lo on it, every
    point on the original. The original's own grid runs along the crease, so the crease is
    sharp at its resolution. At theta 0 with offset (0, 0) the crease lies on a grid line of the
    new mesh (followed); at any other angle big faces cut across it (the stepped notch). With
    `plan`, the original is held strictly all over, as Step 4's plan holds a face (the fix kit
    judges creases only there). Returns (low, high)."""
    import math
    bpy.ops.wm.read_homefile(use_empty=True)
    t = math.radians(theta)
    du, dv = np.array([math.cos(t), math.sin(t)]), np.array([-math.sin(t), math.cos(t)])
    k = math.tan(math.radians(phi))
    c0 = np.array(offset, np.float64)

    def z(xy):
        return k * np.maximum((xy - c0) @ dv, 0.0)
    m = n_hi
    s = np.linspace(-1.6, 1.6, m + 1)
    U, V = np.meshgrid(s, s, indexing="ij")
    XY = c0 + U.reshape(-1, 1) * du + V.reshape(-1, 1) * dv
    co = np.column_stack([XY, z(XY)])
    keep = np.all(np.abs(co[:, :2]) <= 1.25, axis=1)
    faces = []
    for i in range(m):
        for j in range(m):
            a, b, c, d = i * (m + 1) + j, (i + 1) * (m + 1) + j, (i + 1) * (m + 1) + j + 1, i * (m + 1) + j + 1
            for f in ((a, b, c), (a, c, d)):
                if keep[list(f)].all():
                    faces.append(f)
    used = np.unique(np.array(faces).ravel())
    remap = np.full(len(co), -1, np.int64)
    remap[used] = np.arange(len(used))
    hi = bpy.data.meshes.new("plate_high")
    hi.from_pydata((co[used] * scale).tolist(), [], [tuple(int(remap[x]) for x in f) for f in faces])
    hi.update()
    if plan:
        hi.attributes.new("forge_strict", "FLOAT", "POINT").data.foreach_set(
            "value", np.full(len(hi.vertices), 0.35, np.float32))
    g = np.linspace(-1.0, 1.0, n_lo + 1)
    X, Y = np.meshgrid(g, g, indexing="ij")
    XY = np.column_stack([X.ravel(), Y.ravel()])
    lco = np.column_stack([XY, z(XY)])
    lf = [(i * (n_lo + 1) + j, (i + 1) * (n_lo + 1) + j, (i + 1) * (n_lo + 1) + j + 1, i * (n_lo + 1) + j + 1)
          for i in range(n_lo) for j in range(n_lo)]
    lo = bpy.data.meshes.new("plate_low")
    lo.from_pydata((lco * scale).tolist(), [], lf)
    lo.update()
    lo.attributes.new("forge_fit_src", "INT", "POINT").data.foreach_set("value", np.full(len(lo.vertices), 2, np.int32))
    return _pair(lo, hi)


def crease_corner(scale: float = 1.0, n_lo: int = 20, radius: float = 1.2, phi: float = 56.0, step: float = 1.0 / 12.0,
                  both: bool = False, valley: bool = False, plan: bool = True, shift=(0.0, 0.0), ledge: float = 0.0,
                  fade: float = 0.0):
    """The director's mouth-corner notch, made plain (design R5): a plateau whose sharp rim runs
    straight along two lines of the new mesh's quads and turns between them round a corner of
    `radius` local edges (the rim turns inside one or two quads at the coarse size). Along the
    straight parts an edge line of the new mesh follows the rim; at the corner its big quads cut
    across it, in steps.

    The new mesh is an n_lo x n_lo quad grid on [-1, 1]^2 (local edge e = 2 / n_lo), every point
    on the original (fit source 'whole original'; 'mirrored body' with `both`). The plateau is
    the region x <= X0, y <= Y0 (|x| <= X0 with `both`: two mirrored corners, for Both sides) at
    height 0; beyond its rim the surface falls (rises with `valley`: a groove's floor) at `phi`
    degrees (R5's slope, 56 deg, by default), so the original's normal turns `phi` degrees
    across the rim. With `ledge` > 0 the slope ends `ledge` local edges beyond the rim on a
    second, parallel rim and the surface runs flat again below it: a step with two sharp
    creases (the upper lip's edge and the slit's floor), for the trace's second line. With
    `fade` > 0 the slope fades to nothing over `fade` local edges along the second leg, from the
    corner's end: the crease dies out where it turns (single corner only). The rim's
    legs lie on the grid lines x = X0 and y = Y0 (moved by `shift` local edges). The original is
    a constrained triangulation of a grid `step` x e fine with the rims laid in as edges, so each
    rim is sharp at its own resolution (a crease the original's facets cut across would be
    smeared over two edges). With `plan` the original is held strict all over (as Step 4's plan
    holds a face). Returns (low, high)."""
    import math

    from mathutils import Vector
    from mathutils.geometry import delaunay_2d_cdt
    bpy.ops.wm.read_homefile(use_empty=True)
    e = 2.0 / n_lo
    rho = radius * e
    x0 = 0.2 + shift[0] * e
    y0 = 0.2 + shift[1] * e
    if both:
        x0 = 0.4 + shift[0] * e
    k = math.tan(math.radians(phi)) * (1.0 if valley else -1.0)
    cx, cy = x0 - rho, y0 - rho
    band = ledge * e if ledge > 0 else math.inf

    def dist(xy):
        """Signed distance from the plateau's rim (> 0 outside)."""
        x = np.abs(xy[:, 0]) if both else xy[:, 0]
        y = xy[:, 1]
        qx, qy = x - cx, y - cy
        corner = (qx > 0) & (qy > 0)
        return np.where(corner, np.hypot(qx, qy) - rho, np.maximum(x - x0, y - y0))

    def height(xy):
        h = k * np.minimum(np.maximum(dist(xy), 0.0), band)
        if fade > 0 and not both:
            # (along the second leg, x < cx: the slope's factor falls from 1 at the corner's end
            # to 0 at fade local edges beyond it)
            h = h * np.clip(1.0 - (cx - xy[:, 0]) / (fade * e), 0.0, 1.0)
        return h
    lim = 1.25
    h = step * e
    g = np.arange(-lim, lim + 0.5 * h, h)
    X, Y = np.meshgrid(g, g, indexing="ij")
    pts = np.column_stack([X.ravel(), Y.ravel()])

    def run(p, q):
        """Points from p towards q, about h apart, q left out (the next piece starts there)."""
        n = max(1, int(math.ceil(math.dist(p, q) / h)))
        return [(p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t) for t in np.arange(n) / n]

    def rim_line(off):
        """The rim (off = 0) or the ledge's rim (off > 0) as one polyline: legs and corner arcs,
        about h apart."""
        r = rho + off

        def arc(c, a0, a1):
            n = max(3, int(math.ceil(abs(a1 - a0) * r / h)))
            return [(c[0] + r * math.cos(a), c[1] + r * math.sin(a)) for a in a0 + (a1 - a0) * np.arange(n) / n]
        line = run((x0 + off, -lim), (x0 + off, cy)) + arc((cx, cy), 0.0, 0.5 * math.pi)
        if both:
            line += run((cx, y0 + off), (-cx, y0 + off)) + arc((-cx, cy), 0.5 * math.pi, math.pi) + \
                run((-x0 - off, cy), (-x0 - off, -lim))
            line.append((-x0 - off, -lim))
        else:
            line += run((cx, y0 + off), (-lim, y0 + off)) + [(-lim, y0 + off)]
        return line
    rim = [rim_line(0.0)] + ([rim_line(band)] if ledge > 0 else [])
    rim_pts = np.array([p for line in rim for p in line], np.float64)
    # (grid points within half a step of a rim go: the rim's own points stand there)
    from mathutils.kdtree import KDTree
    kd = KDTree(len(rim_pts))
    for i, p in enumerate(rim_pts.tolist()):
        kd.insert((p[0], p[1], 0.0), i)
    kd.balance()
    far = np.array([kd.find((p[0], p[1], 0.0))[2] > 0.5 * h for p in pts.tolist()], bool)
    pts = pts[far]
    verts = [Vector((float(a), float(b))) for a, b in pts.tolist()]
    edges = []
    for line in rim:
        lp = np.array(line, np.float64)
        ok = np.abs(lp).max(axis=1) <= lim
        start = len(verts)
        verts += [Vector((float(a), float(b))) for a, b in lp[ok].tolist()]
        n = int(ok.sum())
        edges += [(start + i, start + i + 1) for i in range(n - 1)]
    out = delaunay_2d_cdt(verts, edges, [], 0, 1e-9 * h)
    vco = np.array([v[:] for v in out[0]], np.float64)
    tris = [tuple(f) for f in out[2]]
    co = np.column_stack([vco, height(vco)]) * scale
    hi = bpy.data.meshes.new("corner_high")
    hi.from_pydata(co.tolist(), [], tris)
    hi.update()
    if plan:
        hi.attributes.new("forge_strict", "FLOAT", "POINT").data.foreach_set(
            "value", np.full(len(hi.vertices), 0.35, np.float32))
    gl = np.linspace(-1.0, 1.0, n_lo + 1)
    X, Y = np.meshgrid(gl, gl, indexing="ij")
    XY = np.column_stack([X.ravel(), Y.ravel()])
    lco = np.column_stack([XY, height(XY)]) * scale
    lf = [(i * (n_lo + 1) + j, (i + 1) * (n_lo + 1) + j, (i + 1) * (n_lo + 1) + j + 1, i * (n_lo + 1) + j + 1)
          for i in range(n_lo) for j in range(n_lo)]
    lo = bpy.data.meshes.new("corner_low")
    lo.from_pydata(lco.tolist(), [], lf)
    lo.update()
    lo.attributes.new("forge_fit_src", "INT", "POINT").data.foreach_set(
        "value", np.full(len(lo.vertices), 1 if both else 2, np.int32))
    return _pair(lo, hi)
