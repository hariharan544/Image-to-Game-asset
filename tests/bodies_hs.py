"""Hard-surface test bodies (forge_bpy.hardsurf): dense, AI-like meshes of machined shapes.

crate: a bevelled box with a recessed panel on its front, voxel-remeshed like a generated mesh
(the critique's hs_slivers body, kept small enough for a fast test). Its dense surface has flat
faces, rounded bevel strips, rounded corners and the recess's creases, which voxel remeshing
softens over about one voxel.

toy_car: one mesh of loose shells like a generated car (1 long along Y, front at -Y): a bevelled,
voxel-remeshed body; a bonnet made double-walled (a solidified plate sunk a little into the
body, so its inner wall and the body under it are never seen); four wheels, each a tyre and a
rim shell; two thin flat glass shells; a box fully inside the body; a spoiler that is an open
sheet, made of two halves whose points are doubled along the seam between them; and tiny chips.

crumpled_car: the toy car as a generated car really arrives (HS2): the same shells, but the front
right wheel (Forge's front is -Y, so its right is -X) melted into the body (tyre, rim and body
voxel-remeshed as one shell) and round holes cut through the body's skin.

cabin_car: a closed car body in one shell whose cabin is part of its skin: a tub sunk through the
roof, its rim and floor rounded so that the cabin joins the outer skin with no edge turning 30
degrees or more; a glass plate over the opening (its own shell), so the cabin is never seen.
"""

import math

import bmesh
import bpy
import numpy as np


def _object(name: str, me):
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def crate(voxel: float = 0.012, size: float = 0.6, bevel: float = 0.05, recess: float = 0.04):
    """A box `size` across with every edge bevelled (3 rows, `bevel` x size wide) and a panel
    recessed into its front (-Y) face by `recess` x size, voxel-remeshed at `voxel` x size."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=size)
    bmesh.ops.bevel(bm, geom=bm.edges[:], offset=bevel * size, segments=3, affect="EDGES", profile=0.5)
    front = min(bm.faces, key=lambda f: (f.normal.y, -f.calc_area()))
    bmesh.ops.inset_region(bm, faces=[front], thickness=0.2 * size, depth=0.0)
    # the panel goes straight in: walls square to the face
    ext = bmesh.ops.extrude_face_region(bm, geom=[front])
    moved = [v for v in ext["geom"] if isinstance(v, bmesh.types.BMVert)]
    bmesh.ops.translate(bm, verts=moved, vec=(0.0, recess * size, 0.0))
    bmesh.ops.delete(bm, geom=[front], context="FACES")
    me = bpy.data.meshes.new("crate_src")
    bm.to_mesh(me)
    bm.free()
    ob = _object("Crate", me)
    mod = ob.modifiers.new("v", "REMESH")
    mod.mode = "VOXEL"
    mod.voxel_size = voxel * size
    dg = bpy.context.evaluated_depsgraph_get()
    dense = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    ob.modifiers.remove(mod)
    ob.data = dense
    bpy.data.meshes.remove(me)
    dense.name = "crate"
    return ob


# ------------------------------------------------------------------------------------- toy car

def _arrays(bm):
    bm.verts.index_update()
    co = np.array([v.co[:] for v in bm.verts], np.float64)
    faces = [[v.index for v in f.verts] for f in bm.faces]
    bm.free()
    return co, faces


def _voxel(co, faces, voxel: float):
    me = bpy.data.meshes.new("vx")
    me.from_pydata(co.tolist(), [], faces)
    ob = _object("vx", me)
    mod = ob.modifiers.new("v", "REMESH")
    mod.mode = "VOXEL"
    mod.voxel_size = voxel
    dg = bpy.context.evaluated_depsgraph_get()
    dense = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    bpy.data.objects.remove(ob)
    bpy.data.meshes.remove(me)
    bm = bmesh.new()
    bm.from_mesh(dense)
    bpy.data.meshes.remove(dense)
    return _arrays(bm)


def _box(size, centre, cuts: int = 0, rot=None):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=size, verts=bm.verts)
    if cuts:
        bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=cuts, use_grid_fill=True)
    co, faces = _arrays(bm)
    if rot is not None:
        co = co @ np.asarray(rot, np.float64).T
    return co + np.asarray(centre, np.float64), faces


def _plate(w: float, d: float, t: float, centre, nx: int, ny: int, rot=None):
    """A closed plate w x d (nx x ny cells), t thick, its rim one row of faces; centre is the
    middle of its lower wall."""
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=nx, y_segments=ny, size=0.5)
    bmesh.ops.scale(bm, vec=(w, d, 1.0), verts=bm.verts)
    ext = bmesh.ops.extrude_face_region(bm, geom=bm.faces[:])
    moved = [v for v in ext["geom"] if isinstance(v, bmesh.types.BMVert)]
    bmesh.ops.translate(bm, verts=moved, vec=(0.0, 0.0, t))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    co, faces = _arrays(bm)
    if rot is not None:
        co = co @ np.asarray(rot, np.float64).T
    return co + np.asarray(centre, np.float64), faces


def _rot_x(deg: float):
    a = math.radians(deg)
    return [[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]]


def _torus(R: float, r: float, centre, nu: int = 24, nv: int = 12):
    """A tyre: a torus round the X axis."""
    co, faces = [], []
    for i in range(nu):
        a = 2 * math.pi * i / nu
        for j in range(nv):
            b = 2 * math.pi * j / nv
            rr = R + r * math.cos(b)
            co.append((r * math.sin(b), rr * math.cos(a), rr * math.sin(a)))
    for i in range(nu):
        for j in range(nv):
            a, b = i * nv + j, i * nv + (j + 1) % nv
            c, d = ((i + 1) % nu) * nv + (j + 1) % nv, ((i + 1) % nu) * nv + j
            faces.append([a, b, c, d])
    return np.array(co) + np.asarray(centre, np.float64), faces


def _disc(r: float, depth: float, centre, n: int = 24):
    """A rim: a closed cylinder round the X axis, its caps fanned to a middle point."""
    co = []
    for x in (-0.5 * depth, 0.5 * depth):
        for i in range(n):
            a = 2 * math.pi * i / n
            co.append((x, r * math.cos(a), r * math.sin(a)))
    co += [(-0.5 * depth, 0.0, 0.0), (0.5 * depth, 0.0, 0.0)]
    faces = [[i, (i + 1) % n, n + (i + 1) % n, n + i] for i in range(n)]
    faces += [[2 * n, (i + 1) % n, i] for i in range(n)]
    faces += [[2 * n + 1, n + i, n + (i + 1) % n] for i in range(n)]
    return np.array(co) + np.asarray(centre, np.float64), faces


def _sheet(x0, x1, y0, y1, z0, nx: int, ny: int, bend: float):
    """An open sheet over x0..x1, y0..y1 at height z0, bent up by `bend` towards y1."""
    co, faces = [], []
    for j in range(ny + 1):
        for i in range(nx + 1):
            x = x0 + (x1 - x0) * i / nx
            t = j / ny
            co.append((x, y0 + (y1 - y0) * t, z0 + bend * t * t))
    for j in range(ny):
        for i in range(nx):
            a = j * (nx + 1) + i
            faces.append([a, a + 1, a + nx + 2, a + nx + 1])
    return np.array(co), faces


CABIN = (0.24, 0.40, 0.18)       # the cabin's opening (x, y) and depth below the roof


def cabin_car(voxel: float = 0.012):
    """The cabin car as one mesh object 'CabinCar' (see the module text): the body (one shell,
    0.45 x 1.0 x 0.25, its roof at z 0.375) and the glass plate over its cabin."""
    w, d, depth = CABIN
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(0.45, 1.0, 0.25), verts=bm.verts)
    bmesh.ops.bevel(bm, geom=bm.edges[:], offset=0.03, segments=3, affect="EDGES", profile=0.5)
    top = max(bm.faces, key=lambda f: (round(f.normal.z, 6), f.calc_area()))
    ins = bmesh.ops.inset_region(bm, faces=[top], thickness=0.05, depth=0.0)
    for v in top.verts:                       # the opening w x d in the roof's middle
        v.co.x = math.copysign(0.5 * w, v.co.x)
        v.co.y = math.copysign(0.5 * d, v.co.y)
    ext = bmesh.ops.extrude_face_region(bm, geom=[top])
    moved = [v for v in ext["geom"] if isinstance(v, bmesh.types.BMVert)]
    bmesh.ops.translate(bm, verts=moved, vec=(0.0, 0.0, -depth))
    bmesh.ops.delete(bm, geom=[top], context="FACES")
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    # every edge of the cabin rounded: its rim, its corners and its floor (6 rows over 90 degrees)
    cab = [e for e in bm.edges if all(abs(v.co.x) <= 0.5 * w + 1e-6 and abs(v.co.y) <= 0.5 * d + 1e-6
                                      for v in e.verts)]
    bmesh.ops.bevel(bm, geom=cab, offset=0.035, segments=6, affect="EDGES", profile=0.5)
    del ins
    co, faces = _arrays(bm)
    co += (0.0, 0.0, 0.25)
    parts = [_voxel(co, faces, voxel)]
    # the glass over the opening, a hair above the roof
    parts.append(_plate(w + 0.12, d + 0.12, 0.008, (0.0, 0.0, 0.376), 12, 18))
    return _join("CabinCar", parts)


def _join(name: str, parts):
    """One mesh object of triangles from (points, faces) parts, the same in every run (Blender's
    extrude and triangulate order faces by memory address): each face starts at its lowest
    point, keeps its winding and is fanned from there; the faces in sorted order."""
    co, faces, off = [], [], 0
    for c, f in parts:
        co.append(c)
        canon = sorted(tuple(face[i:] + face[:i]) for face in (list(x) for x in f)
                       for i in [face.index(min(face))])
        faces += [[face[0] + off, face[k] + off, face[k + 1] + off] for face in canon for k in range(1, len(face) - 1)]
        off += len(c)
    me = bpy.data.meshes.new(name)
    me.from_pydata(np.concatenate(co).tolist(), [], faces)
    me.update()
    return _object(name, me)


def toy_car(voxel: float = 0.02, chips: int = 3):
    """The toy car as one mesh object 'ToyCar' (see the module text). Its shells, in order: body,
    bonnet, 4 tyres, 4 rims, 2 glass, the inside box, the spoiler's two halves, the chips."""
    parts = []
    # body: a bevelled box 0.45 x 1.0 x 0.25, its bottom at z 0.125, voxel-remeshed
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(0.45, 1.0, 0.25), verts=bm.verts)
    bmesh.ops.bevel(bm, geom=bm.edges[:], offset=0.03, segments=3, affect="EDGES", profile=0.5)
    co, faces = _arrays(bm)
    co += (0.0, 0.0, 0.25)
    parts.append(_voxel(co, faces, voxel))
    # bonnet: a plate 0.36 x 0.3 (6 x 5 cells), 0.03 thick, its lower half inside the body's top
    parts.append(_plate(0.36, 0.30, 0.03, (0.0, -0.3, 0.375 - 0.015), 6, 5))
    # wheels: tyre (torus) and rim (cylinder in its hole), clear of the body's sides
    for x in (-0.27, 0.27):
        for y in (-0.32, 0.32):
            parts.append(_torus(0.09, 0.035, (x, y, 0.125)))
    for x in (-0.27, 0.27):
        for y in (-0.32, 0.32):
            parts.append(_disc(0.055, 0.04, (x, y, 0.125)))
    # glass: thin flat plates leaning back over the body's top
    parts.append(_plate(0.36, 0.16, 0.008, (0.0, -0.08, 0.47), 36, 16, rot=_rot_x(55.0)))
    parts.append(_plate(0.36, 0.14, 0.008, (0.0, 0.30, 0.46), 36, 14, rot=_rot_x(-55.0)))
    # a box fully inside the body
    parts.append(_box((0.12, 0.12, 0.08), (0.0, 0.1, 0.25)))
    # the spoiler: an open sheet behind the roof, in two halves doubled along x = 0
    parts.append(_sheet(-0.2, 0.0, 0.42, 0.5, 0.40, 8, 4, 0.04))
    parts.append(_sheet(0.0, 0.2, 0.42, 0.5, 0.40, 8, 4, 0.04))
    # tiny chips: small tetrahedra just off the body's side
    for k in range(chips):
        c = np.array((0.235, -0.2 + 0.2 * k, 0.2))
        tet = np.array([(0, 0, 0), (0.0015, 0, 0), (0, 0.0015, 0), (0, 0, 0.0015)]) + c
        parts.append((tet, [[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]]))
    co, faces, off = [], [], 0
    for c, f in parts:
        co.append(c)
        # one mesh of triangles, as a generated car arrives, the same in every run (Blender's
        # extrude and triangulate order faces by memory address): each face starts at its lowest
        # point, keeps its winding and is fanned from there; the faces in sorted order
        canon = sorted(tuple(face[i:] + face[:i]) for face in (list(x) for x in f)
                       for i in [face.index(min(face))])
        faces += [[face[0] + off, face[k] + off, face[k + 1] + off] for face in canon for k in range(1, len(face) - 1)]
        off += len(c)
    me = bpy.data.meshes.new("ToyCar")
    me.from_pydata(np.concatenate(co).tolist(), [], faces)
    me.update()
    return _object("ToyCar", me)


HOLES = ((0.225, 0.0, 0.25), (-0.225, 0.1, 0.25), (0.1, 0.5, 0.25), (-0.1, -0.5, 0.25), (0.0, 0.0, 0.125))


def crumpled_car(voxel: float = 0.02, chips: int = 3, hole: float = 0.025):
    """The crumpled car as one mesh object 'CrumpledCar' (see the module text). Its shells, in
    order: the body with the front right wheel (centre (-0.235, -0.32, 0.125), radius 0.125)
    melted into its side and a hole of radius `hole` round each point of HOLES; the bonnet; three
    tyres and three rims (front left, back right, back left); two glass; the inside box; the
    spoiler's two halves; the chips."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(0.45, 1.0, 0.25), verts=bm.verts)
    bmesh.ops.bevel(bm, geom=bm.edges[:], offset=0.03, segments=3, affect="EDGES", profile=0.5)
    co, faces = _arrays(bm)
    co += (0.0, 0.0, 0.25)
    # the front right wheel pushed 0.035 into the body's side: one surface with it once remeshed
    tc, tf = _torus(0.09, 0.035, (-0.235, -0.32, 0.125))
    rc, rf = _disc(0.055, 0.04, (-0.235, -0.32, 0.125))
    co = np.concatenate([co, tc, rc])
    n0, n1 = len(co) - len(tc) - len(rc), len(co) - len(rc)
    faces = faces + [[i + n0 for i in f] for f in tf] + [[i + n1 for i in f] for f in rf]
    bc, bf = _voxel(co, faces, voxel)
    # holes: every face with a point within `hole` of a hole's middle goes
    bf = [f for f in bf if min(float(np.linalg.norm(bc[f] - np.asarray(h), axis=1).min()) for h in HOLES) > hole]
    parts = [(bc, bf)]
    parts.append(_plate(0.36, 0.30, 0.03, (0.0, -0.3, 0.375 - 0.015), 6, 5))
    wheels = [(0.27, -0.32), (-0.27, 0.32), (0.27, 0.32)]
    for x, y in wheels:
        parts.append(_torus(0.09, 0.035, (x, y, 0.125)))
    for x, y in wheels:
        parts.append(_disc(0.055, 0.04, (x, y, 0.125)))
    parts.append(_plate(0.36, 0.16, 0.008, (0.0, -0.08, 0.47), 36, 16, rot=_rot_x(55.0)))
    parts.append(_plate(0.36, 0.14, 0.008, (0.0, 0.30, 0.46), 36, 14, rot=_rot_x(-55.0)))
    parts.append(_box((0.12, 0.12, 0.08), (0.0, 0.1, 0.25)))
    parts.append(_sheet(-0.2, 0.0, 0.42, 0.5, 0.40, 8, 4, 0.04))
    parts.append(_sheet(0.0, 0.2, 0.42, 0.5, 0.40, 8, 4, 0.04))
    for k in range(chips):
        c = np.array((0.235, -0.2 + 0.2 * k, 0.2))
        tet = np.array([(0, 0, 0), (0.0015, 0, 0), (0, 0.0015, 0), (0, 0, 0.0015)]) + c
        parts.append((tet, [[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]]))
    return _join("CrumpledCar", parts)
