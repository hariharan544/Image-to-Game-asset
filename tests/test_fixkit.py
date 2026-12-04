"""Fix selected, the shared machinery (fixkit) and its groundwork in Step 4.

- Step 4 records what each point of the new mesh was fitted to (forge_fit_src): on the bull
  with its tail to the mirrored side, mirrored from the left (through retopo._run_qr with a
  QuadriFlow stand-in for Quad Remesher), the body carries 1, the weld band 2 and the tail 3 + k;
  the report has the fit target and the new mesh's fingerprint; the new mesh keeps only the
  attributes and properties the later steps read.
- Target looks up each point's own surface: a tail point lands on the real tail, not on the
  mirror image of the other side (which is not there); a body point on the mirrored side lands
  on the reflected kept side; the fit target measured without the report is the report's.
- diagnose finds each injected defect (a dent, a bump, a fold, a needle and a long face, a
  density jump, a flat corner, an opening; on a plate with a sharp crease at 30 degrees to the
  quads: the crease cut across and bends in the wrong place; a pole on the crease) and finds
  nothing on clean bodies.
- verify refuses a move that sinks a patch: the edit mesh is bit for bit as it was; a fix that
  passes is written back in Edit Mode; Undo last / Undo all restore bit-exact in Edit Mode.
- Edit Mode reads are current (bm_arrays; sync), patches follow the selection in every mode and
  leave out made and kept faces (their records INT8, BOOLEAN or INT), and everything gives the
  same answers at x0.01 and x100 and in a fresh process with another hash seed - on Step 4's own
  output (the bull) at x0.01, x100 and x7.3 too.
- The gate compares each face with itself before (a move-only fix that shrinks a face below
  0.3 of its area, or caves a quad in, is refused), judges gaps over a float-noise floor, and a
  local target crops the original by its polygons' extent (a box of 12 big triangles) and
  answers every lookup as the whole one does.
- Speed on an 84k-point original with a 24k-face new mesh: Find problems and one fix.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

bpy = pytest.importorskip("bpy")
HERE = Path(__file__).resolve().parent
for _p in (HERE, HERE.parent / "blender_scripts", HERE.parent / "blender_addon"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import bmesh
import numpy as np

MARK = "FIXKIT "


# ----------------------------------------------------------------------------- helpers

def _edit(ob):
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    return bmesh.from_edit_mesh(ob.data)


def _object_mode():
    if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")


def _geo(ob):
    from forge_bpy import fixkit as F
    bm = F.edit_bmesh(ob)
    if bm is not None:
        return F.Geo(bm, ob.data)
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    g = F.Geo(bm, ob.data)
    bm.free()
    return g


def _nearest_face(geo, p):
    C = np.array([geo.co[list(f)].mean(axis=0) for f in geo.faces])
    return int(np.argmin(np.linalg.norm(C - np.asarray(p), axis=1)))


def _inner_vertex(geo, f):
    """A corner of face f whose faces are all quads (4 of them): an inner point of the grid."""
    for v in geo.faces[f]:
        if len(geo.vert_faces[v]) == 4 and all(len(geo.faces[g]) == 4 for g in geo.vert_faces[v]):
            return int(v)
    return int(geo.faces[f][0])


def _bm_of(ob):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    return bm


def _write(ob, bm):
    bm.to_mesh(ob.data)
    ob.data.update()
    bm.free()


def inject(ob, kind: str, at) -> int:
    """Put one defect into the new mesh near point `at`; returns the face (index) it is on."""
    geo = _geo(ob)
    f0 = _nearest_face(geo, at)
    v = _inner_vertex(geo, f0)
    tol = geo.tol
    nrm = geo.vertex_normals([v])[0]
    bm = _bm_of(ob)
    if kind in ("dent", "bump"):
        # a point and its neighbours pushed 4 x tol in (out)
        ring = [v] + [int(geo.edges[e][0] if geo.edges[e][1] == v else geo.edges[e][1]) for e in geo.vert_edges[v]]
        s = -4.0 if kind == "dent" else 4.0
        from mathutils import Vector
        for w in ring:
            bm.verts[w].co += Vector(nrm * s * tol)
    elif kind == "fold":
        # a point moved past its neighbour (one and a half edges beyond it: its faces turn over)
        w = int(geo.edges[geo.vert_edges[v][0]][0] if geo.edges[geo.vert_edges[v][0]][1] == v
                else geo.edges[geo.vert_edges[v][0]][1])
        bm.verts[v].co = bm.verts[w].co + (bm.verts[w].co - bm.verts[v].co) * 1.5
    elif kind == "needle":
        # a quad split from a corner to 0.05 along the far edge
        f = bm.faces[f0]
        a, b, c = f.verts[0], f.verts[1], f.verts[2]
        e = bm.edges.get((b, c))
        _ne, nv = bmesh.utils.edge_split(e, b, 0.05)
        bmesh.utils.face_split(f, a, nv)
    elif kind == "density jump":
        f = bm.faces[f0]
        bmesh.ops.subdivide_edges(bm, edges=list(f.edges), cuts=3, use_grid_fill=True)
    elif kind == "flat corner":
        # a corner of a quad pulled almost onto the line of its two neighbours
        f = bm.faces[f0]
        lp = next(lp for lp in f.loops if lp.vert.index == v)
        a, b = lp.link_loop_prev.vert.co, lp.link_loop_next.vert.co
        mid = (a + b) * 0.5
        opp = lp.link_loop_next.link_loop_next.vert.co
        bm.verts[v].co = mid + (opp - mid) * 0.04
    elif kind == "defect":
        bmesh.ops.delete(bm, geom=[bm.faces[f0]], context="FACES_ONLY")
    else:
        raise ValueError(kind)
    _write(ob, bm)
    return f0


def _summary(findings) -> list:
    return [[f.kind, list(f.faces)] for f in findings]


# ----------------------------------------------------------------------------- Step 4's records (F0)

def _step4_bull(plan: bool = False):
    """The bull with its tail curling to the mirrored side (-X), mirrored from the left, through
    Step 4 (retopo._run_qr, QuadriFlow standing in for Quad Remesher). Returns plain arrays: the
    next test resets the scene."""
    import bodies
    import test_retopo_shape as T
    from forge_bpy import density, parts, retopo
    ob = bodies.bull(tail_r=0.035, tail_side=-0.30)
    ob.name = "Body_low"
    ob["forge_role"], ob["forge_part"] = "low", "Body"
    ob["forge_plan"] = {"parts": "a plan the high made"}            # (an object property the low inherits)
    me = ob.data
    density.write_split(me, parts.one_sided_parts(me))
    if plan:
        # the face held strict, as Step 4's plan holds it (steps.ensure_detail_maps): carve cuts
        # its creases in, and the fix kit judges creases there
        from forge_bpy import joints
        _f, lab, _n = density.region_factors(joints._verts(ob), joints.estimate(ob))
        density.write_strict(me, np.where(lab == 1, 0.35, 1.0))
    density.write_qr_density(me, np.zeros(len(me.vertices)))     # (a high-only attribute: the detail map)
    me["forge_onesided_planned"] = True
    high = me.copy()
    keep = retopo._qr_part
    retopo._qr_part = T._stand_in_qr()
    try:
        rep = T._run({"target_tris": 12000, "qr_timeout": 5, "symmetry": "left"})
    finally:
        retopo._qr_part = keep
    low = ob.data
    out = {"rep": rep["parts"]["Body"], "attrs": sorted(a.name for a in low.attributes),
           "mesh_props": sorted(low.keys()), "obj_props": sorted(ob.keys()), "low_fp_now": density.low_fp(low)}
    for key, m in (("low", low), ("high", high)):
        out[key] = {"co": bodies.coords(m), "faces": [tuple(p.vertices) for p in m.polygons]}
    out["fit"] = density.read_fit_src(low)
    out["split"] = density.read_split(high)
    a = high.attributes.get(density.STRICT_ATTR)
    out["strict"] = None
    if a is not None:
        out["strict"] = np.zeros(len(high.vertices), np.float32)
        a.data.foreach_get("value", out["strict"])
    return out


@pytest.fixture(scope="module")
def bull():
    return _step4_bull()


@pytest.fixture(scope="module")
def bull_plan():
    """The same with the face held strict as Step 4's plan holds it (carve on the head)."""
    return _step4_bull(plan=True)


def _rebuild(b):
    """The bull's Step 4 result and its original as objects again (low, high)."""
    import bodies
    from forge_bpy import density, fixkit
    fixkit.clear_cache()
    bpy.ops.wm.read_homefile(use_empty=True)
    lo = bpy.data.meshes.new("Body_low")
    lo.from_pydata(b["low"]["co"].tolist(), [], b["low"]["faces"])
    lo.update()
    density.write_fit_src(lo, b["fit"])
    if b.get("crease") is not None and len(b["crease"]):
        key = {tuple(sorted(e.vertices)): i for i, e in enumerate(lo.edges)}
        flags = np.zeros(len(lo.edges), bool)
        for a, c in b["crease"].tolist():
            i = key.get((min(a, c), max(a, c)))
            if i is not None:
                flags[i] = True
        lo.attributes.new(density.CREASE_ATTR, "BOOLEAN", "EDGE").data.foreach_set("value", flags)
    hi = bpy.data.meshes.new("Body")
    hi.from_pydata(b["high"]["co"].tolist(), [], b["high"]["faces"])
    hi.update()
    if b["split"] is not None:
        density.write_split(hi, b["split"])
    if b.get("strict") is not None:
        density.write_strict(hi, b["strict"])
    return bodies._pair(lo, hi)


def _step4_zoo(name: str, ai: bool = False, plan: bool = True) -> dict:
    """A zoo body (plain, or with the AI-like surface) through Step 4 (retopo._run_qr, QuadriFlow
    standing in for Quad Remesher, 8000 triangles, the mirror found by itself), with the face held
    strict as Step 4's plan holds it, or with no plan (a run with Detail focus 0, a body whose
    joints were not found): arrays, as _step4_bull."""
    import bodies
    import bodies_zoo as Z
    import test_retopo_shape as T
    from forge_bpy import density, joints, parts, retopo
    bpy.ops.wm.read_homefile(use_empty=True)
    ob, _info = Z.ZOO[name](**({"preset": "ai"} if ai else {}))
    ob.name = "Body_low"
    ob["forge_role"], ob["forge_part"] = "low", "Body"
    me = ob.data
    density.write_split(me, parts.one_sided_parts(me))
    if plan:
        _f, lab, _n = density.region_factors(joints._verts(ob), joints.estimate(ob))
        density.write_strict(me, np.where(lab == 1, 0.35, 1.0))
    high = me.copy()
    keep = retopo._qr_part
    retopo._qr_part = T._stand_in_qr()
    try:
        rep = T._run({"target_tris": 8000, "qr_timeout": 5, "symmetry": "auto"})
    finally:
        retopo._qr_part = keep
    low = ob.data
    cr = low.attributes.get(density.CREASE_ATTR)
    flags = np.zeros(len(low.edges), bool)
    if cr is not None:
        cr.data.foreach_get("value", flags)
    ev = np.array([e.vertices[:] for e in low.edges], np.int64).reshape(-1, 2)
    out = {"rep": rep["parts"]["Body"], "fit": density.read_fit_src(low), "split": density.read_split(high),
           "crease": ev[flags], "strict": None}
    for key, m in (("low", low), ("high", high)):
        out[key] = {"co": bodies.coords(m), "faces": [tuple(q.vertices) for q in m.polygons]}
    a = high.attributes.get(density.STRICT_ATTR)
    if a is not None:
        out["strict"] = np.zeros(len(high.vertices), np.float32)
        a.data.foreach_get("value", out["strict"])
    return out


@pytest.fixture(scope="module")
def zoo_outputs():
    """Clean Step 4 outputs of the zoo: the dragon with the plan's strict face, and the bat wings,
    plain and with the AI-like surface, with no plan."""
    return {"dragon": _step4_zoo("dragon"), "bat_wings no plan": _step4_zoo("bat_wings", plan=False),
            "bat_wings+ai no plan": _step4_zoo("bat_wings", ai=True, plan=False)}


def test_step4_records_the_fit_source_and_keeps_only_low_data(bull):
    from forge_bpy import density, retopo
    fit, r = bull["fit"], bull["rep"]
    vals = {int(k): int(n) for k, n in zip(*np.unique(fit, return_counts=True))}
    welded = r["joint"] == "welded"
    assert (welded or r["joint"].startswith("attached:")) and r["fit_target"]["mirror"] == "left", (
        r["joint"], r["fit_target"])
    # the body mirrored, the tail on its own piece. One skin: the weld band on the whole
    # original and no point without a record (a welded joint leaves no lid and no plug).
    # The tail attached (its joint not clean at this count): no band, and the only points
    # without a record are hidden in the other shell - the tail's plug in the body, the
    # body's points on the patched root under the tail
    assert vals.get(density.FIT_MIRRORED, 0) > 1000 and vals.get(density.FIT_PART + 1, 0) > 50, vals
    if welded:
        assert vals.get(density.FIT_WHOLE, 0) > 20 and vals.get(density.FIT_NONE, 0) == 0, vals
        assert set(vals) == {1, 2, 4}, vals
    else:
        import test_retopo_shape as T
        from mathutils.bvhtree import BVHTree

        from forge_bpy.appendages import _components
        co, faces = bull["low"]["co"], bull["low"]["faces"]
        ev = np.array([(f[i], f[i - 1]) for f in faces for i in range(len(f))], np.int64)
        lab = _components(len(co), ev[:, 0], ev[:, 1])
        trees = {s: BVHTree.FromPolygons([tuple(c) for c in co.tolist()], [f for f in faces if lab[f[0]] == s])
                 for s in np.unique(lab).tolist()}
        assert len(trees) == 2, len(trees)
        off = np.flatnonzero(fit == density.FIT_NONE)
        assert 0 < len(off) < vals[density.FIT_PART + 1], vals
        shows = [int(i) for i in off if not any(T._inside(t, co[i]) for s, t in trees.items() if s != lab[i])]
        assert not shows, f"{len(shows)} point(s) without a record show"
        assert set(vals) == {0, 1, 4}, vals
    assert r["low_fp"] == bull["low_fp_now"] and r["fit_target"]["x0"] == pytest.approx(0.0, abs=0.02)
    # only what the low needs: no high-only attribute, mesh or object property
    assert not [a for a in bull["attrs"] if a.startswith("forge_") and a not in retopo.LOW_ATTRS], bull["attrs"]
    assert density.QR_ATTR not in bull["attrs"] and "forge_fit_src" in bull["attrs"]
    assert not [k for k in bull["mesh_props"] if k.startswith("forge_")], bull["mesh_props"]
    assert "forge_plan" not in bull["obj_props"] and "forge_symmetry_x" in bull["obj_props"]


def test_target_follows_the_fit_source(bull):
    """The design's check: a tail point (fitted to its own piece) snaps onto the real tail; looked
    up as mirrored body (the reflection of the kept side, where no tail is) it would land more
    than tol away. A body point on the mirrored side lands on the reflected kept side; a weld
    band point on the whole original. Without the report, the same fit target is measured."""
    from forge_bpy import density
    from forge_bpy import fixkit as F
    from mathutils import Vector
    low, high = _rebuild(bull)
    tg = F.Target.for_low(low, high, bull["rep"]["fit_target"])
    assert F.Target.for_low(low, high, None).src.mirror == "left"
    assert F.Target.for_low(low, high, None).src.x0 == pytest.approx(tg.src.x0, abs=1e-9)
    geo = _geo(low)
    fit = geo.fit
    size, tol = geo.size, geo.tol
    nrm = geo.vertex_normals(range(len(geo.co)))
    whole = density.source_tree(high.data)
    e = float(np.median(np.linalg.norm(geo.co[geo.edges[:, 0]] - geo.co[geo.edges[:, 1]], axis=1)))
    tail = np.flatnonzero(fit == density.FIT_PART + 1)
    tail = tail[geo.co[tail, 0] < -0.1]                          # (out along the tail, off the root)
    on_real, wrong = [], []
    for i in tail:
        h = tg.surface(geo.co[i], nrm[i], int(fit[i]), e)
        assert h is not None
        on_real.append(whole.find_nearest(Vector(h.co))[3])
        w = tg.surface(geo.co[i], nrm[i], density.FIT_MIRRORED, e)
        wrong.append(np.inf if w is None else float(np.linalg.norm(w.co - h.co)))
    assert len(tail) > 30 and max(on_real) < 1e-6 * size, (len(tail), max(on_real) / size)
    assert np.mean(np.array(wrong) > tol) > 0.9, np.mean(np.array(wrong) > tol)
    kept, _pm = tg.tree_for(density.FIT_MIRRORED)
    body = np.flatnonzero((fit == density.FIT_MIRRORED) & (geo.co[:, 0] < -0.05))
    for i in body[:: max(1, len(body) // 40)]:
        h = tg.nearest(geo.co[i], density.FIT_MIRRORED)
        q = geo.co[i] * np.array([-1.0, 1.0, 1.0]) + np.array([2.0 * tg.src.x0, 0.0, 0.0])
        k = np.array(kept.find_nearest(Vector(q))[0][:])
        assert np.allclose(h.co, k * np.array([-1.0, 1.0, 1.0]) + np.array([2.0 * tg.src.x0, 0, 0]), atol=1e-7 * size)
    band = np.flatnonzero(fit == density.FIT_WHOLE)
    for i in band[:10]:
        h = tg.nearest(geo.co[i], density.FIT_WHOLE)
        assert np.allclose(h.co, np.array(whole.find_nearest(Vector(geo.co[i]))[0][:]), atol=1e-7 * size)
    # Compare with original moves the high aside: the lookups do not move with it
    high.location.x = 3.0
    bpy.context.view_layer.update()
    moved = F.Target.for_low(low, high, bull["rep"]["fit_target"])
    for i in tail[:5]:
        assert np.array_equal(moved.nearest(geo.co[i], int(fit[i])).co, tg.nearest(geo.co[i], int(fit[i])).co)
    high.location.x = 0.0
    bpy.context.view_layer.update()
    # cropped per patch: the same hits as the whole-part trees near the patch
    loc = tg.local(geo.co[tail[:20]], 4.0 * e)
    for i in tail[:20]:
        a, b = tg.nearest(geo.co[i], int(fit[i])), loc.nearest(geo.co[i], int(fit[i]))
        assert np.allclose(a.co, b.co, atol=1e-7 * size) and a.index == b.index


def test_source_tree_from_object_gives_the_same_hits():
    """density.source_tree builds in C (FromObject) only where that is the very same tree: a
    triangle mesh. Every hit (point, normal, index, distance) equals FromPolygons'; a quad mesh
    keeps FromPolygons (its triangles differ)."""
    import bodies
    from forge_bpy import density
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    ob = bodies.bull()
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    tri = bpy.data.meshes.new("tri")
    bm.to_mesh(tri)
    bm.free()
    rng = np.random.default_rng(3)
    for me in (tri, ob.data):
        a = BVHTree.FromPolygons([v.co.copy() for v in me.vertices], [tuple(p.vertices) for p in me.polygons])
        b = density.source_tree(me)
        co = np.array([v.co[:] for v in me.vertices])
        P = co[rng.integers(0, len(co), 500)] + rng.normal(0, 0.01, (500, 3))
        D = rng.normal(0, 1, (500, 3))
        for p, d in zip(P, D):
            x, y = a.find_nearest(Vector(p)), b.find_nearest(Vector(p))
            assert tuple(x[0]) == tuple(y[0]) and tuple(x[1]) == tuple(y[1]) and x[2] == y[2] and x[3] == y[3]
            x, y = a.ray_cast(Vector(p), Vector(d), 1.0), b.ray_cast(Vector(p), Vector(d), 1.0)
            assert (x[0] is None) == (y[0] is None)
            if x[0] is not None:
                assert tuple(x[0]) == tuple(y[0]) and tuple(x[1]) == tuple(y[1]) and x[2] == y[2]
    assert not [o for o in bpy.data.objects if o.name.startswith("forge_source_tree")]


def test_carve_marks_its_crease_edges():
    """carve cuts a narrow groove (a smile on a head, narrower than the quads, which cross it
    diagonally) in along new edges and marks them forge_crease: the edges joining its crossing
    points - each runs between two points carve made, and lies in the groove."""
    import test_retopo_shape as T
    from forge_bpy import density
    from mathutils import Vector
    src, floor, size = T._grooved_head()
    low = T._rotated_quad_sphere(0.06)
    nv0 = len(low.vertices)
    res = density.carve(low, src)
    a = low.attributes.get(density.CREASE_ATTR)
    assert a is not None and a.domain == "EDGE" and a.data_type == "BOOLEAN"
    flags = np.zeros(len(low.edges), bool)
    a.data.foreach_get("value", flags)
    assert res["splits"] > 20 and flags.sum() > 10, (res, int(flags.sum()))
    ev = np.array([e.vertices[:] for e in low.edges])[flags]
    assert (ev >= nv0).all()                                   # (both ends are carve's new points)
    co = np.array([v.co[:] for v in low.vertices])
    fl = np.array([v.co[:] for v in src.vertices])[floor]
    from mathutils.kdtree import KDTree
    kd = KDTree(len(fl))
    for i, c in enumerate(fl):
        kd.insert(c, i)
    kd.balance()
    mids = 0.5 * (co[ev[:, 0]] + co[ev[:, 1]])
    near = np.array([kd.find(Vector(m))[2] for m in mids])
    assert np.median(near) < 0.03 * size, np.median(near) / size


# ----------------------------------------------------------------------------- Edit Mode reads

def test_edit_mode_reads_are_current_and_patches_follow_the_selection():
    """R1: in Edit Mode the Mesh keeps the mesh as it was on entering; bm_arrays reads the edit
    mesh (its hash is the synced Mesh's), sync makes the Mesh current, and a change made in Edit
    Mode is seen by diagnose. Patches: faces, edges or points; made and kept faces left out and
    pinned; points with no fit record pinned; the size cap's row; the disc test."""
    import bodies
    from forge_bpy import density
    from forge_bpy import fixkit as F
    low, high = bodies.sphere_pair()
    h0 = density.exact_hash(low.data)
    bm = _edit(low)
    geo = F.Geo(bm)
    f0 = _nearest_face(geo, (0.0, -1.0, 0.0))
    v = _inner_vertex(geo, f0)
    bm.verts.ensure_lookup_table()
    bm.verts[v].co -= bm.verts[v].normal * (6 * geo.tol)
    bmesh.update_edit_mesh(low.data)
    assert density.exact_hash(low.data) == h0                         # (stale: as on entering)
    hb = F.bm_hash(bm)
    assert hb != h0 and F.mesh_hash(low) == hb
    tg = F.Target.for_low(low, high)
    p = F.patches(F.Geo(bm), seeds=[f0])[0]
    assert "dent" in F.counts(F.diagnose(bm, p, tg)) and F.counts(F.diagnose(bm, p, tg))["dent"] == 1
    F.sync(low)
    assert density.exact_hash(low.data) == hb and low.mode == "EDIT" and bm.is_valid
    assert F.bm_fingerprint(bm) == density.fingerprint(low.data)
    # -- selection in each mode
    for f in bm.faces:
        f.select_set(False)
    bm.faces.ensure_lookup_table()
    bm.select_mode = {"FACE"}
    bm.faces[f0].select_set(True)
    ps = F.patches(F.Geo(bm))
    assert len(ps) == 1 and ps[0].selected == [f0 + 1] and len(ps[0].faces) == 9 and ps[0].disc, ps
    assert len(ps[0].inner) == 4 and len(ps[0].border) == 12 and ps[0].grown() == 8
    bm.faces[f0].select_set(False)
    bm.select_mode = {"EDGE"}
    e0 = bm.faces[f0].edges[0]
    e0.select_set(True)
    ps = F.patches(F.Geo(bm))
    assert len(ps) == 1 and len(ps[0].selected) == 2, ps
    e0.select_set(False)
    bm.select_mode = {"VERT"}
    bm.verts[v].select_set(True)
    w = bm.faces[f0 + 1].verts[0] if bm.faces[f0 + 1].verts[0].index != v else bm.faces[f0 + 1].verts[1]
    w.select_set(True)
    ps = F.patches(F.Geo(bm))
    assert ps[0].points == sorted([v + 1, w.index + 1]) and len(ps[0].selected) >= 4
    for x in bm.verts:
        x.select_set(False)
    bm.select_flush_mode()
    _object_mode()
    # -- made and kept faces left out and pinned; no fit record pinned
    me = low.data
    made = np.zeros(len(me.polygons), np.int32)
    made[f0] = 1
    me.attributes.new(F.MADE_ATTR, "INT", "FACE").data.foreach_set("value", made)
    keep = np.zeros(len(me.polygons), np.int32)
    nb = [g for g in _geo(low).face_ring([f0], 1)][:2]
    keep[nb] = 1
    me.attributes.new(F.KEEP_ATTR, "INT", "FACE").data.foreach_set("value", keep)
    fit = density.read_fit_src(me)
    far = _nearest_face(_geo(low), (0.0, 1.0, 0.0))
    fit[_geo(low).faces[far][0]] = 0
    density.write_fit_src(me, fit)
    geo = _geo(low)
    p = F.patches(geo, seeds=[f0] + nb + [far])
    made_ids = {f0 + 1}
    kept_ids = {f + 1 for f in nb}
    assert all(not (set(q.faces) & (made_ids | kept_ids)) for q in p), p
    assert p[0].left_out == {"made": 1, "kept": 2}
    pinned = {int(geo.vid[x]) for x in geo.faces[f0]}
    assert all(not (set(q.inner) & pinned) for q in p)
    nofit = int(geo.vid[geo.faces[far][0]])
    assert all(nofit not in q.inner for q in p) and any(nofit in q.pinned or nofit in q.border for q in p)
    assert F.patches(geo, seeds=[f0])[0].rows == ["Nothing to fix here: these faces have no", "original under them."]
    # the cap: a patch over 15% of the part is refused, in rows of 44
    big = F.patches(geo, seeds=list(range(0, len(geo.faces), 2)))
    assert any(q.refused == "too big" for q in big)
    for q in big:
        assert all(len(r) <= 44 for r in q.rows)
    # the disc test: a band all the way round is not a disc
    band = [i for i, f in enumerate(geo.faces) if 0.2 < geo.co[list(f)].mean(axis=0)[2] < 0.45]
    pb = F.patches(geo, seeds=band, grow=0, cap=1.0)
    assert len(pb) == 1 and pb[0].loops == 2 and pb[0].euler == 0 and not pb[0].disc
    assert pb[0].disc_rows() == ["This goes all the way round: select one side", "of it."]


# ----------------------------------------------------------------------------- diagnose

DEFECTS = ["dent", "bump", "fold", "needle", "long face", "density jump", "flat corner", "defect"]
INJECT = {"long face": "needle"}       # (the needle split makes a long face too)


def _patch_round(ob, f0, grow=2):
    from forge_bpy import fixkit as F
    geo = _geo(ob)
    return geo, F.patches(geo, seeds=[f0], grow=grow)[0]


@pytest.mark.parametrize("kind", DEFECTS)
def test_diagnose_finds_each_injected_defect(kind):
    """On the clean quad sphere, the patch round a spot has no finding; with the defect put in,
    diagnose finds that kind there (and on the bull's Step 4 belly, where Step 4's own result is
    the reference, the count of that kind goes up)."""
    import bodies
    from forge_bpy import fixkit as F
    at = (-0.35, -0.85, 0.35)
    low, high = bodies.sphere_pair()
    tg = F.Target.for_low(low, high)
    geo = _geo(low)
    f0 = _nearest_face(geo, at)
    _g, p = _patch_round(low, f0)
    assert F.diagnose(geo, p, tg) == [], F.diagnose(geo, p, tg)
    inject(low, INJECT.get(kind, kind), at)
    geo = _geo(low)
    f1 = _nearest_face(geo, at)
    _g, p = _patch_round(low, f1)
    found = F.diagnose(geo, p, tg)
    assert F.counts(found)[kind] >= 1, (kind, found)
    for f in found:
        assert len(f.words) <= 44 and f.faces and set(f.faces) <= set(p.faces)


def test_diagnose_on_step4_output_finds_injected_defects(bull):
    """The bull's Step 4 result (mirrored body, the belly on the mirrored side): each injected
    kind adds a finding of that kind to the patch."""
    from forge_bpy import fixkit as F
    at = (-0.12, -0.24, 0.42)
    for kind in ("dent", "fold", "needle", "density jump"):
        low, high = _rebuild(bull)
        tg = F.Target.for_low(low, high, bull["rep"]["fit_target"])
        geo = _geo(low)
        f0 = _nearest_face(geo, at)
        _g, p = _patch_round(low, f0)
        before = F.counts(F.diagnose(geo, p, tg))
        inject(low, kind, at)
        geo = _geo(low)
        _g, p = _patch_round(low, _nearest_face(geo, at))
        after = F.counts(F.diagnose(geo, p, tg))
        assert after[kind] > before[kind], (kind, before, after)


def test_crease_cut_across_and_bends_in_the_wrong_place():
    """A sharp crease (60 deg) at 30 deg to the quads: diagnose finds it cut across (its points
    farther than tol from every edge, in runs) and the faces bent where the original is not
    (the stepped facets). The same crease lying on a grid line is followed: neither finding.
    A point of 5 edges on that followed crease is a pole on a crease."""
    import bodies
    from forge_bpy import fixkit as F
    low, high = bodies.crease_plate(theta=30.0)
    tg = F.Target.for_low(low, high)
    geo = _geo(low)
    inner = [i for i, f in enumerate(geo.faces) if np.abs(geo.co[list(f)][:, :2]).max() < 0.75]
    p = F.patches(geo, seeds=inner, grow=0, cap=1.0)[0]
    c = F.counts(F.diagnose(geo, p, tg))
    assert c["crease cut across"] >= 1 and c["bend in the wrong place"] >= 1, c
    cut = next(f for f in F.diagnose(geo, p, tg) if f.kind == "crease cut across")
    assert cut.extra["followed"] < 0.5 and len(cut.points) >= F.RUN
    low, high = bodies.crease_plate(theta=0.0, offset=(0.0, 0.0))
    tg = F.Target.for_low(low, high)
    geo = _geo(low)
    p = F.patches(geo, seeds=inner, grow=0, cap=1.0)[0]
    assert F.diagnose(geo, p, tg) == [], F.diagnose(geo, p, tg)
    # a pole on the crease the faces follow (one quad on it split along its diagonal: a point of
    # 5 edges) shows nothing wrong: the faces show the crease within tol (calibration X7)
    f0 = _nearest_face(geo, (0.25, 0.08, 0.0))
    bm = _bm_of(low)
    f = bm.faces[f0]
    on = [lp for lp in f.loops if abs(lp.vert.co.y) < 1e-6]
    a = on[0].vert
    bmesh.utils.face_split(f, a, on[0].link_loop_next.link_loop_next.vert)
    _write(low, bm)
    geo = _geo(low)
    inner = [i for i, f in enumerate(geo.faces) if np.abs(geo.co[list(f)][:, :2]).max() < 0.75]
    p = F.patches(geo, seeds=inner, grow=0, cap=1.0)[0]
    found = F.counts(F.diagnose(geo, p, tg))
    assert found["pole on a crease"] == 0 and sum(found.values()) == 0, found
    # ... on a crease the faces cut across, a pole is a pole on a crease: a quad the crease run
    # crosses split along its diagonal
    low, high = bodies.crease_plate(theta=30.0)
    tg = F.Target.for_low(low, high)
    geo = _geo(low)
    inner = [i for i, f in enumerate(geo.faces) if np.abs(geo.co[list(f)][:, :2]).max() < 0.75]
    p = F.patches(geo, seeds=inner, grow=0, cap=1.0)[0]
    cut = next(f for f in F.diagnose(geo, p, tg) if f.kind == "crease cut across")
    by = geo.face_by_id()
    f0 = next(by[k] for k in cut.faces if len(geo.faces[by[k]]) == 4 and
              all(len(geo.vert_faces[v]) == 4 for v in geo.faces[by[k]]))
    bm = _bm_of(low)
    f = bm.faces[f0]
    bmesh.utils.face_split(f, f.verts[0], f.verts[2])
    _write(low, bm)
    geo = _geo(low)
    inner = [i for i, f in enumerate(geo.faces) if np.abs(geo.co[list(f)][:, :2]).max() < 0.75]
    p = F.patches(geo, seeds=inner, grow=0, cap=1.0)[0]
    assert F.counts(F.diagnose(geo, p, tg))["pole on a crease"] >= 1


def test_painted_full_red_is_an_annotation_with_the_advice():
    """Thin triangles where full-red detail paint on the original ends: the finding carries the
    advice (four rows of at most 44 characters); the same thin triangles away from the paint
    have none."""
    import bodies
    from forge_bpy import density
    from forge_bpy import fixkit as F
    low, high = bodies.sphere_pair()
    co = bodies.coords(high.data)
    density.boost(high.data, co[:, 2] > 0.3, rings=0, edge_factor=4.0)      # the top painted full red
    tg = F.Target.for_low(low, high)
    for at, want in (((0.0, -0.95, 0.3), 1), ((0.0, -0.95, -0.3), 0)):
        inject(low, "needle", at)
        geo = _geo(low)
        p = F.patches(geo, seeds=[_nearest_face(geo, at)], grow=2)[0]
        found = F.diagnose(geo, p, tg)
        red = [f for f in found if f.kind == "painted full red"]
        assert len(red) == want and F.counts(found)["needle"] >= 1, (at, found)
        for f in red:
            assert f.extra["advice"] == F.RED_ADVICE and all(len(r) <= 44 for r in F.RED_ADVICE)


def test_nothing_found_on_clean_bodies():
    """False positives: a quad sphere on its smooth original, the plate whose crease a grid
    line follows, and the same sphere at x0.01 and x100 - no finding of any kind, part-wide."""
    import bodies
    from forge_bpy import fixkit as F
    found = {}
    for name, make in (("sphere", lambda: bodies.sphere_pair()), ("sphere x0.01", lambda: bodies.sphere_pair(0.01)),
                       ("sphere x100", lambda: bodies.sphere_pair(100.0)),
                       ("plate on its crease", lambda: bodies.crease_plate(theta=0.0, offset=(0.0, 0.0)))):
        low, high = make()
        tg = F.Target.for_low(low, high)
        geo = _geo(low)
        # (the plate's own open rim is an opening by definition: its inside is judged)
        judged = None if "plate" not in name else \
            [i for i, f in enumerate(geo.faces) if np.abs(geo.co[list(f)][:, :2]).max() < 0.85]
        found[name] = F.counts(F.diagnose(geo, None, tg, faces=judged))
    assert all(sum(c.values()) == 0 for c in found.values()), found


# ----------------------------------------------------------------------------- verify, transactions, undo

def _sink(depth):
    def tool(bm, patch, target):
        from forge_bpy import fixkit as F
        lay = bm.verts.layers.int.get(F.ID_LAYER)
        inner = set(patch.inner)
        bm.normal_update()
        for v in bm.verts:
            if v[lay] in inner:
                v.co -= v.normal * depth
    return tool


def _snap(bm, patch, target):
    """Each inner point back onto its own surface (a stand-in for Snap to original)."""
    from forge_bpy import fixkit as F
    lay = bm.verts.layers.int.get(F.ID_LAYER)
    fit = bm.verts.layers.int.get(F.FIT_ATTR)
    inner = set(patch.inner)
    bm.normal_update()
    vs = [v for v in bm.verts if v[lay] in inner]
    P = np.array([v.co[:] for v in vs])
    N = np.array([v.normal[:] for v in vs])
    out, _n, ok = target.project(P, N, [v[fit] for v in vs], patch.e_loc)
    for v, q, k in zip(vs, out, ok):
        if k:
            v.co = q


def test_refused_fix_leaves_the_mesh_bit_identical_and_a_good_one_is_written_in_edit_mode():
    import bodies
    from forge_bpy import fixkit as F
    low, high = bodies.sphere_pair()
    F.make_base(low)                                   # (Step 4's result)
    at = (-0.35, -0.85, 0.35)
    inject(low, "dent", at)
    bm = _edit(low)
    tg = F.Target.for_low(low, high)
    geo = F.Geo(bm)
    p = F.patches(geo, seeds=[_nearest_face(geo, at)], grow=2)[0]
    h0 = F.bm_hash(bm)
    v = F.run_fix(low, p, tg, _sink(4 * geo.tol))
    assert not v.ok and "G4" in v.failed and v.rows and all(len(r) <= 44 for r in v.rows), v
    bm = bmesh.from_edit_mesh(low.data)
    assert F.bm_hash(bm) == h0 and F.undo_count(low) == 0
    assert bm.verts.layers.int.get(F.ID_LAYER) is None and bm.faces.layers.int.get(F.ID_LAYER) is None
    # G1: a tool that moves a point outside the patch (its pinned border) is refused too
    border = set(p.border)

    def nudge_border(bm, patch, target):
        lay = bm.verts.layers.int.get(F.ID_LAYER)
        for x in bm.verts:
            if x[lay] in border:
                x.co.x += 1e-3 * geo.size
                break
    v = F.run_fix(low, p, tg, nudge_border)
    assert not v.ok and "G1" in v.failed and F.bm_hash(bmesh.from_edit_mesh(low.data)) == h0, v
    # ... and one that cuts a face outside the patch (the op copies ids into what it makes:
    # mark_new still sees the face changed)
    outside = min(set(range(1, len(geo.faces) + 1)) - set(p.faces))

    def cut_outside(bm, patch, target):
        lay = bm.faces.layers.int.get(F.ID_LAYER)
        f = next(f for f in bm.faces if f[lay] == outside)
        bmesh.ops.subdivide_edges(bm, edges=list(f.edges), cuts=1, use_grid_fill=True)
    v = F.run_fix(low, p, tg, cut_outside)
    assert not v.ok and "G1" in v.failed and F.bm_hash(bmesh.from_edit_mesh(low.data)) == h0, v
    v = F.run_fix(low, p, tg, _snap)
    assert v.ok, (v, v.measures.get("findings"))
    bm = bmesh.from_edit_mesh(low.data)
    assert low.mode == "EDIT" and F.bm_hash(bm) != h0 and F.undo_count(low) == 1
    assert bm.verts.layers.int.get(F.ID_LAYER) is None
    assert F.counts(F.diagnose(F.Geo(bm), p, tg))["dent"] == 0
    _object_mode()


def test_new_elements_are_sorted_by_place():
    """After a topology op on a work copy, sort_new puts the old elements in forge_id order and
    the new ones by where they are: the same op made in another order gives the same mesh."""
    import bodies
    from forge_bpy import fixkit as F
    low, _high = bodies.sphere_pair()
    out = []
    for flip in (False, True):
        bm = _bm_of(low)
        F.stamp_ids(bm)
        places = F.id_places(bm)
        fl = bm.faces.layers.int.get(F.ID_LAYER)
        faces = [f for f in bm.faces if f[fl] in (10, 11, 12)]
        edges = sorted({e for f in faces for e in f.edges}, key=lambda e: tuple(sorted(v.index for v in e.verts)))
        bmesh.ops.subdivide_edges(bm, edges=edges[::-1] if flip else edges, cuts=1, use_grid_fill=True)
        F.sort_new(bm, places)
        vl = bm.verts.layers.int.get(F.ID_LAYER)
        ids = [v[vl] for v in bm.verts]
        k = ids.index(0)
        assert ids[:k] == list(range(1, k + 1)) and not any(ids[k:])
        F.drop_ids(bm)
        out.append(F.bm_hash(bm))
        bm.free()
    assert out[0] == out[1]


def test_undo_restores_bit_exact_in_edit_mode():
    import bodies
    from forge_bpy import fixkit as F
    low, high = bodies.sphere_pair()
    F.make_base(low)
    h_base = F.mesh_hash(low)
    spots = ((-0.35, -0.85, 0.35), (0.6, -0.6, -0.5))
    for at in spots:
        inject(low, "bump", at)
    bm = _edit(low)
    tg = F.Target.for_low(low, high)
    hashes = [F.bm_hash(bm)]
    for at in spots:
        geo = F.Geo(bm)
        p = F.patches(geo, seeds=[_nearest_face(geo, at)], grow=2)[0]
        assert F.run_fix(low, p, tg, _snap).ok
        bm = bmesh.from_edit_mesh(low.data)
        hashes.append(F.bm_hash(bm))
    assert len(set(hashes)) == 3 and F.undo_count(low) == 2
    assert F.undo_last(low) and low.mode == "EDIT"
    bm = bmesh.from_edit_mesh(low.data)
    assert F.bm_hash(bm) == hashes[1] and F.undo_count(low) == 1
    F.sync(low)
    from forge_bpy import density
    assert density.exact_hash(low.data) == hashes[1]
    assert F.undo_all(low) and low.mode == "EDIT"
    bm = bmesh.from_edit_mesh(low.data)
    assert F.bm_hash(bm) == h_base and F.undo_count(low) == 0
    assert not F.undo_last(low)
    _object_mode()
    F.clear_part("Body")
    assert F.base_mesh(low) is None


def _plate_face(theta=0.0):
    """The crease plate (the crease on a grid line), a face on its flat side (z = 0) and the
    patch round it (9 faces; the face's 4 corners are the inner points)."""
    import bodies
    low, high = bodies.crease_plate(theta=theta, offset=(0.0, 0.0))
    geo = _geo(low)
    f0 = _nearest_face(geo, (-0.55, -0.55, 0.0))
    return low, high, geo, f0


def _move_tool(moves: dict):
    """A move-only 'fix': point id -> its new place."""
    from mathutils import Vector

    def tool(bm, patch, target):
        from forge_bpy import fixkit as F
        lay = bm.verts.layers.int.get(F.ID_LAYER)
        for v in bm.verts:
            if v[lay] in moves:
                v.co = Vector(moves[v[lay]])
    return tool


def test_gate_compares_each_face_with_itself_and_sees_caved_in_faces():
    """A move-only fix changes faces without changing their points: the gate still knows each
    face (forge_was) and compares its area with its own before (and the local quad's) - a face
    shrunk to 0.29 of its area (convex, square corners, no other gate touched) is refused by G6. A corner pushed past
    the line of its neighbours caves the quad in: its corner reads over 180 degrees (signed
    against the face's normal), diagnose calls it a face caved in at a corner, and a fix that
    makes one - while it fixes a long face - is refused. Both leave the mesh bit for bit."""
    from forge_bpy import fixkit as F
    # -- a convex shrink: the face's corners drawn in to its middle, to 0.29 of its area (its
    # neighbours stay well shaped: no needle, long face, flat corner or density jump)
    low, high, geo, f0 = _plate_face()
    F.make_base(low)
    tg = F.Target.for_low(low, high)
    p = F.patches(geo, seeds=[f0], grow=1)[0]
    corners = geo.faces[f0]
    assert {int(geo.vid[x]) for x in corners} == set(p.inner)
    mid = geo.co[list(corners)].mean(axis=0)
    moves = {int(geo.vid[x]): mid + (geo.co[x] - mid) * np.sqrt(0.29) for x in corners}
    bm = _edit(low)
    h0 = F.bm_hash(bm)
    v = F.run_fix(low, p, tg, _move_tool(moves), goal=F.Goal("none"))
    m = v.measures
    assert not v.ok and v.failed == ["G6"], (v, m.get("shape"))
    assert m["area_smallest"] == pytest.approx(0.29, abs=0.005)
    assert all(m["shape_faces"]["after"][k] == m["shape_faces"]["before"][k] == 0 for k in F.SHAPE_KINDS), m
    sa = m["shape"]["after"]
    assert sa["caved"] == 0 and sa["worst"] > 45 and sa["flat"] < F.FLAT, sa      # (only the area rule)
    assert F.bm_hash(bmesh.from_edit_mesh(low.data)) == h0
    _object_mode()
    # -- a caved-in quad: a long face fixed, another corner pushed into a dart
    low, high, geo, f0 = _plate_face()
    a, bv, c, d = geo.faces[f0]
    bm = _bm_of(low)
    home = bm.verts[bv].co.copy()
    nb = [e.other_vert(bm.verts[bv]).co.copy() for e in bm.verts[bv].link_edges]
    bm.verts[bv].co = home + (nb[0] - home) * 0.7                 # a long face, in the plane
    _write(low, bm)
    F.clear_all()
    F.make_base(low)
    geo = _geo(low)
    tg = F.Target.for_low(low, high)
    p = F.patches(geo, seeds=[f0], grow=1)[0]
    assert "long face" in F.counts(F.diagnose(geo, p, tg)) and F.counts(F.diagnose(geo, p, tg))["long face"]
    dart = geo.co[a] + (geo.co[c] - geo.co[a]) * 0.32
    tool = _move_tool({int(geo.vid[bv]): np.array(home[:]), int(geo.vid[c]): dart})
    bm = _edit(low)
    h0 = F.bm_hash(bm)
    v = F.run_fix(low, p, tg, tool, goal=F.Goal("auto"))
    assert not v.ok and "G6" in v.failed, v
    assert v.measures["shape"]["after"]["caved"] == 1 and v.measures["shape"]["before"]["caved"] == 0
    # (its area: 0.32 of the local quad's - the long face it was is larger than a quad, and a face
    # coming back from stretched is no sliver; the caved-in corner is what refuses it)
    assert v.measures["area_smallest"] < 0.5
    assert F.bm_hash(bmesh.from_edit_mesh(low.data)) == h0
    _object_mode()
    # the dart as a mesh: its corner reads over 180, and diagnose names it
    bm = _bm_of(low)
    bm.verts[bv].co = home
    bm.verts[c].co = dart
    _write(low, bm)
    geo = _geo(low)
    ang = geo.corners(f0)
    assert max(ang) > 200.0 and sum(ang) == pytest.approx(360.0, abs=1e-6), ang
    flat = [f for f in F.diagnose(geo, p, tg) if f.kind == "flat corner"]
    assert flat and "caved in" in flat[0].words and len(flat[0].words) <= 44, flat
    assert F.caved(geo, range(len(geo.faces))) == [f0]


def _box_pair(hi_cuts=0, lo_cuts=30):
    """An original of big faces (a 1 m box of 12 triangles) and a fine quad grid on it."""
    import bodies
    bpy.ops.wm.read_homefile(use_empty=True)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    if hi_cuts:
        bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=hi_cuts, use_grid_fill=True)
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    hi = bpy.data.meshes.new("box_high")
    bm.to_mesh(hi)
    bm.free()
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=lo_cuts, use_grid_fill=True)
    lo = bpy.data.meshes.new("box_low")
    bm.to_mesh(lo)
    bm.free()
    lo.attributes.new("forge_fit_src", "INT", "POINT").data.foreach_set("value", np.full(len(lo.vertices), 2, np.int32))
    return bodies._pair(lo, hi)


def test_local_target_answers_as_the_whole_one_on_a_coarse_original():
    """Target.local crops the original round a patch by its polygons' extent: on a box of 12
    big triangles (no corner near the patch) the crop still holds the face under it, and every
    lookup - from the patch points and from points far beyond the crop - gives the whole
    target's own answer (a lookup the crop cannot answer for sure goes to the whole tree). So
    the dent is found and a fix that sinks the patch is refused through the local target too."""
    from forge_bpy import fixkit as F
    low, high = _box_pair()
    F.make_base(low)
    at = (0.1, -0.5, 0.1)
    inject(low, "dent", at)
    geo = _geo(low)
    p = F.patches(geo, seeds=[_nearest_face(geo, at)], grow=2)[0]
    whole = F.Target.for_low(low, high)
    pts = geo.co[F.patch_verts(geo, p.verts)]
    loc = whole.local(pts, F.CROP * p.e_loc)
    tree, pmap = loc.tree_for(2)
    assert tree is not None and pmap is not None and len(pmap) < len(high.data.polygons)
    nrm = geo.vertex_normals(F.patch_verts(geo, p.verts))
    e = p.e_loc
    for off in (0.0, 0.5, 2.0, 6.0, 40.0):                   # (40 e: far outside the crop)
        P = pts + nrm * off * e
        S = np.full(len(P), 2)
        for a, b in ((whole.nearest_many(P, S), loc.nearest_many(P, S)),
                     (whole.ray_many(P, -nrm, S, 50 * e), loc.ray_many(P, -nrm, S, 50 * e)),
                     (whole.surface_many(P, nrm, S, e), loc.surface_many(P, nrm, S, e))):
            assert np.array_equal(a.found, b.found) and np.array_equal(a.index, b.index), off
            assert np.array_equal(a.co, b.co) and np.array_equal(a.dist, b.dist), off
    assert _summary(F.diagnose(geo, p, loc)) == _summary(F.diagnose(geo, p, whole))
    assert F.counts(F.diagnose(geo, p, loc))["dent"] == 1
    bm = _edit(low)
    h0 = F.bm_hash(bm)
    v = F.run_fix(low, p, loc, _sink(4 * geo.tol), goal=F.Goal("none"))
    assert not v.ok and "G4" in v.failed and v.measures["fit_after"] > v.measures["fit_before"] > 0, v
    assert F.bm_hash(bmesh.from_edit_mesh(low.data)) == h0
    _object_mode()


def test_the_original_turns_smoothly_under_a_point():
    """The original's normal at a point (Target.normal_at: its facets within a small disc,
    weighted) moves smoothly as the point crosses a facet border; the nearest facet's own normal
    jumps by the facets' bend. So the bend and fold tests do not flip on the model's last
    float bits."""
    import bodies
    from forge_bpy import fixkit as F
    low, high = bodies.sphere_pair(subdivisions=3)
    tg = F.Target.for_low(low, high)
    S = tg.src
    PN = S.poly_normals()
    loops, owner, nxt = S.poly_loops(np.arange(len(S.ls)))
    A, B = S.lv[loops], S.lv[nxt]
    lo_v, hi_v = np.minimum(A, B), np.maximum(A, B)
    order = np.lexsort((owner, hi_v, lo_v))
    lo_v, hi_v, own = lo_v[order], hi_v[order], owner[order]
    pair = np.flatnonzero((lo_v[1:] == lo_v[:-1]) & (hi_v[1:] == hi_v[:-1]))
    seen, jumps = 0, []
    for k in pair[:: max(1, len(pair) // 60)].tolist():
        a, b, f, g = int(lo_v[k]), int(hi_v[k]), int(own[k]), int(own[k + 1])
        mid = 0.5 * (S.co[a] + S.co[b])
        bend = np.degrees(np.arccos(np.clip(PN[f] @ PN[g], -1, 1)))
        u = np.cross(PN[f] + PN[g], S.co[b] - S.co[a])
        u /= np.linalg.norm(u)
        eps = 1e-7 * S.size
        p, q = mid + u * eps, mid - u * eps
        hp, hq = tg.nearest(p, 2), tg.nearest(q, 2)
        if hp.index == hq.index:
            continue
        na, nb = tg.normal_at(p, 2, 0.01 * S.size), tg.normal_at(q, 2, 0.01 * S.size)
        smooth = np.degrees(np.arccos(np.clip(na @ nb, -1, 1)))
        jump = np.degrees(np.arccos(np.clip(hp.no @ hq.no, -1, 1)))
        seen += 1
        jumps.append((bend, jump, smooth))
    assert seen >= 10, seen
    for bend, jump, smooth in jumps:
        assert jump > 0.5 * bend and smooth < 1e-3 * bend + 1e-6, (bend, jump, smooth)
    # a point over a groove (the crease plate's floor meeting its 60 deg ramp), as near to both
    # sides: its nearest point jumps from the floor to the ramp as it moves by 1e-7 of the size
    # (the foot is farther from the groove than the disc reaches), the normal under it does not
    low, high = bodies.crease_plate(theta=0.0, offset=(0.0, 0.0))
    tg = F.Target.for_low(low, high)
    size = tg.src.size
    n1, n2 = np.array([0.0, 0.0, 1.0]), np.array([0.0, -np.sin(np.radians(60)), np.cos(np.radians(60))])
    bis = (n1 + n2) / np.linalg.norm(n1 + n2)
    w = np.cross(bis, [1.0, 0.0, 0.0])
    radius = 0.01 * size
    for x in (-0.31, 0.0, 0.47):
        Q = np.array([x, 0.0, 0.0]) + bis * 0.2
        assert abs(Q[1]) > 2.0 * radius                     # (the foot's disc does not reach the groove)
        eps = 1e-7 * size
        p, q = Q + w * eps, Q - w * eps
        hp, hq = tg.nearest(p, 2), tg.nearest(q, 2)
        assert hp.index != hq.index
        jump = np.degrees(np.arccos(np.clip(hp.no @ hq.no, -1, 1)))
        na, nb = tg.normal_at(p, 2, radius), tg.normal_at(q, 2, radius)
        smooth = np.degrees(np.arccos(np.clip(na @ nb, -1, 1)))
        assert jump > 50.0 and smooth < 1e-3 * jump, (x, jump, smooth)
        sides = [np.degrees(np.arccos(np.clip(na @ n, -1, 1))) for n in (n1, n2)]
        assert all(15.0 < a < 45.0 for a in sides), (x, sides)    # (both sides count, neither alone)


def test_same_findings_on_step4_output_at_any_scale(bull, bull_plan):
    """Universality on real Step 4 output: the bull's low and original (mirrored body, side
    tail) scaled together by 0.01, 100 and 7.3 give, part-wide, the same findings on the same
    faces as at x1 - with the face held strict as Step 4's plan holds it (the creases judged
    there), and with no plan (no crease judged: Step 4 cuts and measures none). The output has
    faces collapsed onto a line (their normals are float noise, which turns with the scale) and
    points over the original's creases as near to two of its facets: neither decides a finding."""
    from forge_bpy import fixkit as F
    from mathutils import Matrix
    CREASE = {"bend in the wrong place", "crease cut across", "pole on a crease"}
    for b, plan in ((bull_plan, True), (bull, False)):
        out = {}
        for s in (1.0, 0.01, 100.0, 7.3):
            low, high = _rebuild(b)
            for o in (low, high):
                o.data.transform(Matrix.Scale(s, 4))
                o.data.update()
            ft = dict(b["rep"]["fit_target"])
            ft["x0"] = float(ft["x0"]) * s
            tg = F.Target.for_low(low, high, ft)
            out[s] = _summary(F.diagnose(_geo(low), None, tg))
        kinds = {f[0] for f in out[1.0]}
        assert {"fold", "dent"} <= kinds, kinds
        assert (CREASE & kinds) if plan else not (CREASE & kinds), (plan, kinds)
        for s in (0.01, 100.0, 7.3):
            assert out[s] == out[1.0], (plan, s, [f for f in out[s] if f not in out[1.0]][:4],
                                        [f for f in out[1.0] if f not in out[s]][:4])


def test_no_gap_is_judged_below_the_floats_where_the_low_lies_on_the_original():
    """On a flat area the new mesh lies on exactly, both gaps are float noise: G4 judges growth
    over a floor (FIT_FLOOR x tol), so in-plane fixes that improve the shape are not refused as
    'farther from the original', and a Snap there finds nothing to gain (G7) rather than a
    random ratio of noise."""
    from forge_bpy import fixkit as F
    from mathutils import Vector
    rng = np.random.default_rng(11)
    refused = []
    for _t in range(8):
        low, high, geo, f0 = _plate_face()
        vtx = geo.faces[f0][2]
        bm = _bm_of(low)
        home = bm.verts[vtx].co.copy()
        d = rng.normal(0, 1, 2)
        d /= np.linalg.norm(d)
        bm.verts[vtx].co = home + Vector((d[0], d[1], 0.0)) * (0.05 + 0.6 * rng.random()) * (2.0 / 12)
        _write(low, bm)
        F.clear_all()
        F.make_base(low)
        geo = _geo(low)
        tg = F.Target.for_low(low, high)
        p = F.patches(geo, seeds=[f0], grow=1)[0]
        q = geo.co[vtx] + (np.array(home[:]) - geo.co[vtx]) * 0.5
        v = F.run_fix(low, p, tg, _move_tool({int(geo.vid[vtx]): q}), goal=F.Goal("none"))
        assert v.measures["fit_before"] < 1e-3 * geo.tol and v.measures["fit_after"] < 1e-3 * geo.tol
        if "G4" in v.failed:
            refused.append(v.measures)
        if v.ok:
            F.undo_last(low)
        # a Snap on a patch already on the original: nothing to gain
        w = F.run_fix(low, p, tg, _snap, goal=F.Goal("fit"))
        assert not w.ok and w.failed == ["G7"], w
    assert not refused, refused


@pytest.mark.parametrize("dtype", ["INT8", "BOOLEAN", "INT"])
def test_made_and_kept_records_of_any_type_are_read_in_edit_mode(dtype):
    """forge_made and forge_fix_keep as the face kit may write them (INT8, BOOLEAN or INT) are
    read in Edit Mode, where every fix runs: the made face and the kept faces are left out of
    the patch whether it is read from the edit bmesh, a Geo of it or a fix's before state."""
    import bodies
    from forge_bpy import fixkit as F
    low, high = bodies.sphere_pair()
    me = low.data
    geo = _geo(low)
    f0 = _nearest_face(geo, (0.0, -1.0, 0.0))
    nb = geo.face_ring([f0], 1)[:2]
    np_type = {"INT8": np.int8, "BOOLEAN": bool, "INT": np.int32}[dtype]
    for name, faces in ((F.MADE_ATTR, [f0]), (F.KEEP_ATTR, nb)):
        vals = np.zeros(len(me.polygons), np_type)
        vals[faces] = 1
        me.attributes.new(name, dtype, "FACE").data.foreach_set("value", vals)
    bm = _edit(low)
    for src in (bm, F.Geo(bm)):
        ps = F.patches(src, seeds=[f0] + nb)
        assert ps[0].left_out == {"made": 1, "kept": 2} and ps[0].refused == "left out", (dtype, ps)
        assert ps[0].rows and all(len(r) <= 44 for r in ps[0].rows)
        q = F.patches(src, seeds=geo.face_ring([f0], 2))
        assert all(not ({f0 + 1} | {f + 1 for f in nb}) & set(x.faces) for x in q), dtype
    tx = F.Transaction(low)
    before = tx.before_geo()
    assert before.made[f0] and before.keep[nb].all() and before.made.sum() == 1 and before.keep.sum() == 2
    work = tx.work_geo()
    assert work.made[f0] and work.keep[nb].all()
    tx.abort()
    _object_mode()


def test_fix_speed_on_a_dense_body():
    """Speed on an 84k-point original (the zoo dragon, triangulated) and a 24k-face new mesh on
    it: Find problems (diagnose over the whole part) and one Snap through the gate on a 250-face
    patch, in this process's CPU time (other jobs on the machine do not count)."""
    import time
    import bodies_zoo as Z
    from forge_bpy import density, retopo
    from forge_bpy import fixkit as F
    bpy.ops.wm.read_homefile(use_empty=True)
    high, _info = Z.ZOO["dragon"](voxel=0.008, blend=0.03, noise=0.004, tris=True)
    hme = high.data
    low = bpy.data.objects.new("Body_low", hme.copy())
    bpy.context.scene.collection.objects.link(low)
    retopo._retopo_part(low, 24000, "quadriflow", {"symmetry_x": False, "preserve_hard_edges": False})
    lo = low.data
    tree = density.source_tree(hme)
    for v in lo.vertices:
        v.co = tree.find_nearest(v.co)[0]
    lo.update()
    density.write_fit_src(lo, density.FIT_WHOLE)
    high.name = "Body"
    for ob, role in ((low, "low"), (high, "high")):
        ob["forge_role"], ob["forge_part"] = role, "Body"
    assert len(hme.vertices) > 60000 and len(lo.polygons) > 20000
    F.make_base(low)
    bm = _edit(low)
    geo = F.Geo(bm)
    tg = F.Target.for_low(low, high)
    tg.tree_for(density.FIT_WHOLE)
    F.base_geo(low)
    t = time.process_time()
    F.diagnose(geo, None, tg)
    part = time.process_time() - t
    C = np.array([geo.co[list(f)].mean(axis=0) for f in geo.faces])
    f0 = int(np.argmin(np.linalg.norm(C - geo.co[np.argmax(geo.co[:, 2])], axis=1)))
    p = F.patches(geo, seeds=list(np.argsort(np.linalg.norm(C - C[f0], axis=1))[:220]), grow=1)[0]
    assert 200 <= len(p.faces) <= 320, len(p.faces)
    loc = tg.local(geo.co[F.patch_verts(geo, p.verts)], F.CROP * p.e_loc)
    fix = []
    for _k in range(2):
        t = time.process_time()
        v = F.run_fix(low, p, loc, _snap, goal=F.Goal("none"))
        fix.append(time.process_time() - t)
        assert v.ok, v
        F.undo_last(low)
    _object_mode()
    # (design 12: Find problems about 10 s on the bull, one fix under 0.5 s; measured here about
    # 4 s and 0.45 s, against 20 s and 1.0 s before the lookups were batched and cached)
    assert part < 10.0 and min(fix) < 0.75, (part, fix)


# ----------------------------------------------------------------------------- the same everywhere

def _run_record(scale: float) -> dict:
    """Findings and gate decisions on the sphere (each defect put in, in turn) and the crease
    plate, at one scale; ids and kinds only (the measures scale with the model)."""
    import bodies
    from forge_bpy import fixkit as F
    out = {}
    at = (-0.35, -0.85, 0.35)
    for kind in ("dent", "fold", "needle", "density jump", "flat corner"):
        low, high = bodies.sphere_pair(scale)
        tg = F.Target.for_low(low, high)
        F.make_base(low)
        inject(low, kind, tuple(scale * x for x in at))
        geo = _geo(low)
        p = F.patches(geo, seeds=[_nearest_face(geo, tuple(scale * x for x in at))], grow=2)[0]
        rec = {"patch": [p.faces, p.inner, p.border], "found": _summary(F.diagnose(geo, p, tg))}
        bm = _edit(low)
        v = F.run_fix(low, p, tg, _snap)
        rec["verdict"] = [v.ok, v.failed]
        rec["hash_changed"] = F.bm_hash(bmesh.from_edit_mesh(low.data)) != F.bm_hash(bm) if not v.ok else True
        _object_mode()
        out[kind] = rec
    low, high = bodies.crease_plate(scale=scale, theta=30.0)
    tg = F.Target.for_low(low, high)
    geo = _geo(low)
    inner = [i for i, f in enumerate(geo.faces) if np.abs(geo.co[list(f)][:, :2]).max() < 0.75 * scale]
    p = F.patches(geo, seeds=inner, grow=0, cap=1.0)[0]
    out["crease"] = _summary(F.diagnose(geo, p, tg))
    # the fix tools (F2): Auto fix, Snap, Smooth on each defect, the selection its findings' faces
    for kind, tool in (("dent", "auto"), ("dent", "snap"), ("needle", "auto"), ("fold", "auto"),
                       ("flat corner", "smooth"), ("defect", "auto")):
        low, high = bodies.sphere_pair(scale)
        F.make_base(low)
        at = tuple(scale * x for x in (-0.35, -0.85, 0.35))
        inject(low, kind, at)
        res = _tool_on_findings(low, high, at, tool)
        geo = F.Geo(bmesh.from_edit_mesh(low.data))
        out[f"{tool} on {kind}"] = {"ok": [r.ok for r in res], "rungs": [r.verdicts for r in res],
                                    "faces": [tuple(f) for f in geo.faces],
                                    "co": np.round(geo.co / scale, 4).tolist(),
                                    "log": [{k: r.log.get(k) for k in ("faces_changed", "beyond", "tris_delta", "stray",
                                                                      "findings")} for r in res]}
        _object_mode()
    return json.loads(json.dumps(out))


def test_same_answers_at_any_scale_and_in_a_fresh_process():
    first = _run_record(1.0)
    assert first["dent"]["found"] and first["crease"], first
    for scale in (0.01, 100.0):
        other = _run_record(scale)
        assert other == first, (scale, other, first)
    env = {**os.environ, "PYTHONHASHSEED": "4242"}
    child = subprocess.run([sys.executable, str(Path(__file__).resolve())], env=env, capture_output=True,
                           text=True, timeout=600, check=False)
    line = next((ln for ln in child.stdout.splitlines() if ln.startswith(MARK)), None)
    assert line is not None, child.stdout[-2000:] + child.stderr[-2000:]
    assert json.loads(line[len(MARK):]) == first


# ----------------------------------------------------------------------------- the fix tools (F2)

def _select(ob, faces):
    bm = bmesh.from_edit_mesh(ob.data)
    bm.faces.ensure_lookup_table()
    for f in bm.faces:
        f.select_set(False)
    bm.select_mode = {"FACE"}
    for f in faces:
        bm.faces[int(f)].select_set(True)
    bm.select_flush_mode()
    bmesh.update_edit_mesh(ob.data)


def _findings_faces(geo, f0, tg, grow=2):
    """The faces of what diagnose finds round face f0 (the spot Find problems would select)."""
    from forge_bpy import fixkit as F
    p = F.patches(geo, seeds=[f0], grow=grow)[0]
    by = geo.face_by_id()
    return sorted({by[k] for fd in F.diagnose(geo, p, tg) for k in fd.faces}) or [f0]


def _tool_on_findings(low, high, at, tool, ft=None, **kw):
    """In Edit Mode: select what is wrong round `at`, run the tool (fixtools.tool_fix)."""
    from forge_bpy import fixkit as F
    from forge_bpy import fixtools as T
    bm = _edit(low)
    geo = F.Geo(bm)
    tg = F.Target.for_low(low, high, ft)
    _select(low, _findings_faces(geo, _nearest_face(geo, at), tg))
    return T.tool_fix(low, tool, tg, **kw)


def _outside(geo, keep_faces):
    """Points of the faces outside `keep_faces` (and their ring): (index, exact coordinates)."""
    ring = set(keep_faces) | set(geo.face_ring(list(keep_faces), 2))
    vs = sorted({v for f in range(len(geo.faces)) if f not in ring for v in geo.faces[f]})
    return {int(geo.vid[v]): geo.co[v].astype(np.float32).tobytes() for v in vs}


TOOLS_FOR = [("dent", "auto"), ("dent", "snap"), ("dent", "smooth"), ("bump", "auto"), ("bump", "snap"),
             ("fold", "auto"), ("fold", "smooth"), ("needle", "auto"), ("needle", "smooth"), ("needle", "snap"),
             ("flat corner", "auto"), ("flat corner", "smooth"), ("flat corner", "snap"), ("defect", "auto")]


@pytest.mark.parametrize("kind,tool", TOOLS_FOR)
def test_each_tool_mends_an_injected_defect_and_makes_nothing_worse(kind, tool):
    """The quad sphere on its original, one defect put in (design 13): the spot's findings
    selected in Edit Mode, the tool makes the finding go and adds none; the patch lies no
    farther from the original than before; every point beyond the patch is bit for bit as it
    was; one undo copy, Edit Mode kept, the rows at most 44 characters."""
    import bodies
    from forge_bpy import fixkit as F
    low, high = bodies.sphere_pair()
    F.make_base(low)
    at = (-0.35, -0.85, 0.35)
    inject(low, kind, at)
    bm = _edit(low)
    geo = F.Geo(bm)
    tg = F.Target.for_low(low, high)
    sel = _findings_faces(geo, _nearest_face(geo, at), tg)
    p = F.patches(geo, seeds=sel)[0]
    before = F.counts(F.diagnose(geo, p, tg))
    outside = _outside(geo, F.patch_faces(geo, p))
    _object_mode()
    res = _tool_on_findings(low, high, at, tool)
    assert len(res) == 1 and res[0].ok, (kind, tool, res[0].rows, res[0].verdicts)
    assert low.mode == "EDIT" and F.undo_count(low) == 1
    assert all(len(r) <= 44 for r in res[0].rows) and 1 <= len(res[0].rows) <= 4, res[0].rows
    geo = F.Geo(bmesh.from_edit_mesh(low.data))
    p2 = F.patches(geo, seeds=[_nearest_face(geo, at)], grow=3)[0]
    after = F.counts(F.diagnose(geo, p2, tg))
    want = "needle" if kind == "needle" else kind
    assert after[want] < max(before[want], 1) and after[want] == 0, (kind, tool, before, after)
    assert all(after[k] <= before[k] for k in F.KINDS), (kind, tool, before, after)
    fb, fa = res[0].log["fit_mm"]
    assert fa <= fb * F.FIT_GROWTH + 1e-6, (fb, fa)
    now = {c.astype(np.float32).tobytes() for c in geo.co}
    moved = [k for k, c in outside.items() if c not in now]       # (by place: a topology fix renumbers)
    assert not moved, moved[:5]
    _object_mode()


def test_a_refused_fix_leaves_the_mesh_bit_identical():
    """A fix the gate refuses changes nothing: a jump in quad size (no F2 tool for it), Snap on
    a hole (nothing gets better), a tool that sinks the patch, and a tool that breaks: the edit
    mesh's hash is as before, no undo copy, no stable-id layer left, the reason in plain rows."""
    import bodies
    from forge_bpy import fixkit as F
    from forge_bpy import fixtools as T
    for kind, tool in (("density jump", "auto"), ("density jump", "auto creases"), ("defect", "snap"),
                       ("dent", "sink"), ("dent", "break")):
        low, high = bodies.sphere_pair()
        if tool == "auto creases":
            # (crease edges as carve leaves them on any Step 4 output: Auto fix may not tidy round the
            # jump and call that a fix - design G7, a finding resolved and none added)
            flags = np.zeros(len(low.data.edges), bool)
            flags[::29] = True
            low.data.attributes.new(F.CREASE_ATTR, "BOOLEAN", "EDGE").data.foreach_set("value", flags)
            tool = "auto"
        F.make_base(low)
        at = (-0.35, -0.85, 0.35)
        inject(low, kind, at)
        bm = _edit(low)
        h0 = F.bm_hash(bm)
        keep = T.Snap.__call__
        if tool == "sink":
            def sink(self, bm, patch, target):
                _sink(6 * F.Geo(bm).tol)(bm, patch, target)
            T.Snap.__call__ = sink
        elif tool == "break":
            def broken(self, bm, patch, target):
                raise RuntimeError("an op failed")
            T.Snap.__call__ = broken
        try:
            _object_mode()
            res = _tool_on_findings(low, high, at, "snap" if tool in ("sink", "break") else tool)
        finally:
            T.Snap.__call__ = keep
        bm = bmesh.from_edit_mesh(low.data)
        assert not any(r.ok for r in res) and F.bm_hash(bm) == h0, (kind, tool, [r.rows for r in res])
        assert F.undo_count(low) == 0 and bm.verts.layers.int.get(F.ID_LAYER) is None
        assert res[0].rows and all(len(r) <= 44 for r in res[0].rows) and "Left as it was" in res[0].rows[0], res
        _object_mode()


def test_clean_triangles_keeps_crease_edges_and_tidy_stays_in_its_patch():
    """L2 joins the triangles of a patch into quads but never across a crease edge (carve's own
    line, forge_crease, protected as a seam while it runs): the crease edge count is unchanged.
    L0 closes an opening the patch reaches round and leaves one elsewhere open (the patch only)."""
    import bodies
    from forge_bpy import density
    from forge_bpy import fixkit as F
    from forge_bpy import fixtools as T
    low, high = bodies.crease_plate(theta=0.0, offset=(0.0, 0.0), n_lo=24)
    bm = _bm_of(low)
    mid = [f for f in bm.faces if np.abs(np.array(f.calc_center_median()[:2])).max() < 0.3]
    bmesh.ops.triangulate(bm, faces=mid, quad_method="FIXED")
    crease = bm.edges.layers.bool.get(density.CREASE_ATTR) or bm.edges.layers.bool.new(density.CREASE_ATTR)
    for e in bm.edges:                 # the diagonals on one row of faces, as carve would mark its cut
        a, b = (v.co for v in e.verts)
        e[crease] = abs(a.x - b.x) > 1e-6 and abs(a.y - b.y) > 1e-6 and abs(min(a.y, b.y)) < 1e-6 and max(a.y, b.y) < 0.1
    n_crease = sum(1 for e in bm.edges if e[crease])
    _write(low, bm)
    assert n_crease >= 4
    F.make_base(low)
    bm = _edit(low)
    geo = F.Geo(bm)
    tris = [f for f in range(len(geo.faces)) if len(geo.faces[f]) == 3 and np.abs(geo.centres[f][:2]).max() < 0.13]
    _select(low, tris)
    tg = F.Target.for_low(low, high)
    # (no finding here: Auto fix leaves the triangles alone; the rung itself, through its gate)
    h0 = F.bm_hash(bmesh.from_edit_mesh(low.data))
    res = T.tool_fix(low, "auto", tg)
    assert not res[0].ok and F.bm_hash(bmesh.from_edit_mesh(low.data)) == h0, res[0].rows
    p = F.patches(F.Geo(bmesh.from_edit_mesh(low.data)))[0]
    chain = T._Chain(low, p, tg, F.base_geo(low))
    tool = T.CleanTriangles(chain.base)
    v = chain.step(tool, F.Goal("none"))
    assert v.ok and tool.info["stray"][1] < tool.info["stray"][0], (v.failed, tool.info)
    chain.commit(True)
    geo = F.Geo(bmesh.from_edit_mesh(low.data))
    assert int(geo.crease.sum()) == n_crease
    assert all(len(geo.edge_faces[e]) == 2 for e in np.flatnonzero(geo.crease))   # (each still an edge line)
    _object_mode()
    # L0: two openings, one in the selected spot, one far away
    low, high = bodies.sphere_pair()
    F.make_base(low)
    inject(low, "defect", (-0.35, -0.85, 0.35))
    inject(low, "defect", (0.6, 0.6, -0.5))
    open0 = bodies.open_edges(low.data)[0]
    res = _tool_on_findings(low, high, (-0.35, -0.85, 0.35), "auto")
    assert res[0].ok and res[0].log["tris_delta"] == 2, res[0].rows
    F.sync(low)
    assert open0 == 8 and bodies.open_edges(low.data)[0] == 4        # (the other one stays open)
    _object_mode()


def test_ten_smooth_fixes_do_not_drift_from_step4s_result():
    """G4 and G6 against Step 4's own result (design 4.5): ten Smooth on surface fixes on one area
    never take it farther than 1.02 x the base region's gap, nor its worst corner below
    min(base's, 20 deg)."""
    import bodies
    from forge_bpy import fixkit as F
    from forge_bpy import fixtools as T
    low, high = bodies.sphere_pair()
    F.make_base(low)
    bm = _edit(low)
    geo = F.Geo(bm)
    f0 = _nearest_face(geo, (-0.35, -0.85, 0.35))
    sel = [f0] + geo.face_ring([f0], 1)
    tg = F.Target.for_low(low, high)
    base = F.base_geo(low)
    p0 = F.patches(geo, seeds=sel)[0]
    bf = F.base_region(base, geo, F.patch_faces(geo, p0), p0.e_loc)
    o0 = T._off(base, bf, base, bf, tg)[0]
    w0 = F._shape_stats(base, bf)["worst"]
    for _k in range(10):
        _select(low, sel)
        T.tool_fix(low, "smooth", tg)
        geo = F.Geo(bmesh.from_edit_mesh(low.data))
        p = F.patches(geo, seeds=sel)[0]
        pf = F.patch_faces(geo, p)
        assert T._off(geo, pf, geo, pf, tg)[0] <= F.FIT_GROWTH * o0 + F.FIT_FLOOR * geo.tol
        assert F._shape_stats(geo, pf)["worst"] >= min(w0, F.ANGLE_FLOOR) - 1e-9
    _object_mode()


def test_place_words():
    """Rows name the spot with the words Forge has: the cut-off part by its name, and its root
    where it meets the body; a body region with its side; a face kit mark when there is one."""
    import bodies
    from forge_bpy import fixtools as T
    low, high = bodies.sphere_pair()
    low["forge_kind"] = "body"
    geo = _geo(low)
    w = T.Words(low, x0=0.0, body=False)
    left = [_nearest_face(geo, (0.9, -0.3, 0.0))]
    right = [_nearest_face(geo, (-0.9, -0.3, 0.0))]
    mid = [_nearest_face(geo, (0.0, -1.0, 0.0))]
    assert w.side(geo, left) == "left" and w.side(geo, right) == "right" and w.side(geo, mid) == ""
    assert w.place(geo, left) == "the body, left" and w.place(geo, mid) == "the body"
    marks = [{"name": "the left mouth corner", "co": list(geo.centres[left[0]])}]
    assert T.Words(low, x0=0.0, marks=marks, body=False).place(geo, left) == "the left mouth corner"
    # a cut-off part: its points carry fit source 3 + k; the root where it meets the body's
    from forge_bpy import density
    fit = geo.fit.copy()
    tail = [f for f in range(len(geo.faces)) if geo.centres[f][2] < -0.6]
    for f in tail:
        fit[list(geo.faces[f])] = density.FIT_PART + 1
    density.write_fit_src(low.data, fit)
    geo = _geo(low)
    w = T.Words(low, part_names={1: "tail"}, x0=0.0, body=False)
    deep = [_nearest_face(geo, (0.0, 0.0, -1.0))]
    ts = set(tail)
    root = min((f for f in range(len(geo.faces)) if f not in ts and any(geo.fit[v] > 2 for v in geo.faces[f])),
               key=lambda f: np.linalg.norm(geo.centres[f] - np.array([0.0, -0.8, -0.6])))
    assert w.place(geo, deep) == "the tail" and w.place(geo, [root]) == "the tail root", \
        (w.place(geo, deep), w.place(geo, [root]))


def test_both_sides_fixes_each_side_on_its_own(bull):
    """On the bull's Step 4 output (mirrored from the left), a dent put in on both sides: with
    Both sides, Snap to original fixes the selected side and its mirror image, each through its
    own gate, one undo copy for the press; a twin with nothing to snap is left as it was while
    the selected side is fixed."""
    from forge_bpy import fixkit as F
    from forge_bpy import fixtools as T
    for both in ("two dents", "one dent"):
        low, high = _rebuild(bull)
        ft = bull["rep"]["fit_target"]
        at = (-0.12, -0.24, 0.42)
        inject(low, "dent", at)
        if both == "two dents":
            inject(low, "dent", (0.12, -0.24, 0.42))
        F.make_base(low)
        words = T.Words(low, x0=float(ft["x0"]), body=False)
        res = _tool_on_findings(low, high, at, "snap", ft=ft, both_sides=True, words=words)
        assert len(res) == 2 and {r.side for r in res} == {"left", "right"}, [(r.side, r.rows) for r in res]
        assert res[0].ok and res[0].side == "right"
        assert res[1].ok == (both == "two dents"), (both, res[1].rows)
        assert F.undo_count(low) == 1
        _object_mode()
    # Auto fix: the twin side with nothing wrong (Step 4's own triangles) is not touched
    low, high = _rebuild(bull)
    ft = bull["rep"]["fit_target"]
    at, twin = (-0.12, -0.24, 0.42), (0.12, -0.24, 0.42)
    inject(low, "dent", at)
    F.make_base(low)
    geo = _geo(low)
    f_twin = _nearest_face(geo, twin)
    ring = [f_twin] + geo.face_ring([f_twin], 3)
    keep = {v: geo.co[v].astype(np.float32).tobytes() for f in ring for v in geo.faces[f]}
    words = T.Words(low, x0=float(ft["x0"]), body=False)
    res = _tool_on_findings(low, high, at, "auto", ft=ft, both_sides=True, words=words)
    assert res[0].ok and not res[1].ok and res[1].rows[0].startswith("Nothing wrong found"), [r.rows for r in res]
    now = {c.astype(np.float32).tobytes() for c in F.Geo(bmesh.from_edit_mesh(low.data)).co}
    assert all(c in now for c in keep.values())
    _object_mode()


def _step4_mouth(whole: bool = True) -> dict:
    """mouth_head through Step 4 (the dent work's own run: a QuadriFlow stand-in for Quad
    Remesher at the face's quad size, conform and carve, the whole face strict - or, with whole
    False, the face as Step 4's own plan marks it: region_labels' head, which on this neckless
    head leaves the mouth line out), and the stand-in itself before any fit (the mouth line
    bridged): arrays, for both."""
    import bodies
    import test_fit_dents as T4
    from forge_bpy import common, density, joints, retopo
    ob, smooth, _off = bodies.mouth_head()
    qco, qfaces = T4._stand_in(smooth)
    co = bodies.coords(ob.data)
    head = density.region_labels(co, joints.estimate_points(co)) == 1
    if whole:
        head |= (co[:, 2] > 0.58) & (np.abs(co[:, 0]) < 0.17)
    face = head & (np.abs(co[:, 0]) < 0.17) & (co[:, 2] < 0.82)
    density.write_strict(ob.data, np.where(face, 0.35, 1.0))
    hi = {"co": co, "faces": [tuple(p.vertices) for p in ob.data.polygons], "strict": np.where(face, 0.35, 1.0)}
    qr = bpy.data.meshes.new("qr")
    qr.from_pydata(qco.tolist(), [], qfaces)
    qr.update()
    ob["forge_role"], ob["forge_part"] = "low", "Body"

    def fake(obj, quads, args, timeout):
        yield 0.0
        retopo._replace_mesh(obj, qr.copy())
        return True
    retopo._qr_part, keep = fake, retopo._qr_part
    try:
        tris = sum(len(p.vertices) - 2 for p in qr.polygons)
        gen = retopo._run_qr({"target_tris": int(tris / 0.94), "qr_timeout": 5, "shape_check": False})
        try:
            while True:
                next(gen)
        except StopIteration as stop:
            rep = stop.value
    finally:
        retopo._qr_part = keep
    assert common.tri_count(ob) > 0.9 * tris
    me = ob.data
    cr = me.attributes.get(density.CREASE_ATTR)
    flags = np.zeros(len(me.edges), bool)
    if cr is not None:
        cr.data.foreach_get("value", flags)
    ev = np.array([e.vertices[:] for e in me.edges], np.int64).reshape(-1, 2)
    return {"high": hi, "ft": rep["parts"]["Body"].get("fit_target"),
            "low": {"co": bodies.coords(me), "faces": [tuple(p.vertices) for p in me.polygons],
                    "fit": density.read_fit_src(me), "crease": ev[flags]},
            "standin": {"co": qco, "faces": qfaces, "fit": np.full(len(qco), density.FIT_WHOLE), "crease": None}}


@pytest.fixture(scope="module")
def mouth():
    return _step4_mouth()


@pytest.fixture(scope="module")
def mouth_product():
    return _step4_mouth(whole=False)


def _rebuild_mouth(m, which="low"):
    import bodies
    from forge_bpy import density, fixkit
    fixkit.clear_cache()
    bpy.ops.wm.read_homefile(use_empty=True)
    d = m[which]
    lo = bpy.data.meshes.new("Body_low")
    lo.from_pydata(np.asarray(d["co"]).tolist(), [], d["faces"])
    lo.update()
    density.write_fit_src(lo, d["fit"])
    if d["crease"] is not None and len(d["crease"]):
        key = {tuple(sorted(e.vertices)): i for i, e in enumerate(lo.edges)}
        flags = np.zeros(len(lo.edges), bool)
        for a, b in d["crease"].tolist():
            if (min(a, b), max(a, b)) in key:
                flags[key[(min(a, b), max(a, b))]] = True
        lo.attributes.new(density.CREASE_ATTR, "BOOLEAN", "EDGE").data.foreach_set("value", flags)
    hi = bpy.data.meshes.new("Body")
    hi.from_pydata(m["high"]["co"].tolist(), [], m["high"]["faces"])
    hi.update()
    density.write_strict(hi, m["high"]["strict"])
    return bodies._pair(lo, hi)


def _mouth_corners(high):
    """The two mouth corners of mouth_head (where its mouth lines end, up at the back)."""
    import math

    import bodies
    from forge_bpy import density
    from mathutils import Vector
    tree = density.source_tree(high.data)
    mc, rad = np.array(bodies.MUZZLE), np.array(bodies.MUZZLE_R)
    out = []
    for side in (1, -1):
        p, e = math.radians(side * 112.0), math.radians(-32.0)
        d = np.array([rad[0] * math.sin(p) * math.cos(e), -rad[1] * math.cos(p) * math.cos(e), rad[2] * math.sin(e)])
        d /= np.linalg.norm(d)
        out.append(np.array(tree.ray_cast(Vector(mc + d * 0.001), Vector(d), 1.0)[0][:]))
    return out


def test_auto_fix_on_the_mouth_corners_of_step4_output(mouth):
    """mouth_head through Step 4 (carve on, the whole face strict): at each mouth corner Auto fix
    either finds nothing wrong and leaves the mesh bit for bit as it was (design 5: stray
    triangles and uneven quads alone are not findings - they are the tidy-up pass's, F9), or
    finds a crease under the selection the faces cut across (judged wherever it runs: the
    director selected the spot) and gives it an edge line through the gate (L4a / L4b); carve's
    crease edges are never lost. On the stand-in before the fit, where the quads cut across the
    mouth line, Auto fix finds the crease cut across and tries the crease rungs: a fix through
    the gate, or the mesh left bit for bit as it was with the reason in plain rows."""
    import time

    from forge_bpy import fixkit as F
    from forge_bpy import fixtools as T
    for which in ("low", "standin"):
        low, high = _rebuild_mouth(mouth, which)
        F.make_base(low)
        n_crease = int(_geo(low).crease.sum())
        bm = _edit(low)
        tg = F.Target.for_low(low, high, mouth["ft"] if which == "low" else None)
        for c in _mouth_corners(high):
            geo = F.Geo(bmesh.from_edit_mesh(low.data))
            sel = [f for f in range(len(geo.faces)) if np.linalg.norm(geo.centres[f] - c) < 0.02]
            _select(low, sel)
            h0 = F.bm_hash(bmesh.from_edit_mesh(low.data))
            u0 = F.undo_count(low)                  # (a fix taken at the other corner keeps its undo copy)
            t = time.process_time()
            res = T.tool_fix(low, "auto", tg)
            dt = time.process_time() - t
            r = res[0]
            changed = F.bm_hash(bmesh.from_edit_mesh(low.data)) != h0
            if r.ok:
                assert changed and r.rows[0].startswith("Crease followed"), r.rows
                f0, f1 = r.log["crease"]["followed"]
                assert f1 >= min(0.8, f0 + 0.25) - 1e-9, (f0, f1)
            else:
                assert not changed and F.undo_count(low) == u0, r.rows
                if which == "low" and not any(v[0].startswith("crease") for v in r.verdicts):
                    assert r.rows[0].startswith("Nothing wrong found here"), r.rows
            if which == "standin":
                assert "crease cut across" in {k for v in r.log["findings"] for k, n in v.items() if n} or \
                    any(v[0] == "crease slide" for v in r.verdicts), r.log
                assert any(v[0] == "crease slide" for v in r.verdicts), r.verdicts
            assert all(len(x) <= 44 for x in r.rows) and len(r.rows) <= 4 and dt < 10.0, (r.rows, dt)
        assert int(F.Geo(bmesh.from_edit_mesh(low.data)).crease.sum()) >= n_crease
        _object_mode()


def test_find_problems_on_step4_output(mouth):
    """Find problems over the whole part, as a generator (design 7): on mouth_head before the fit
    (the stand-in: its mouth lines bridged by the quads), both mouth corners are among the top
    three spots, as creases cut across; on Step 4's own output (carve kept the lines) no crease
    finding is listed. It yields at least every 0.5 s of CPU (about every 0.1 s by design) and,
    stopped after its first yield, has changed nothing."""
    import time

    from forge_bpy import fixkit as F
    from forge_bpy import fixtools as T
    low, high = _rebuild_mouth(mouth, "standin")
    tg = F.Target.for_low(low, high)
    h0 = F.mesh_hash(low)
    gen = T.find_problems(low, tg)
    next(gen)
    gen.close()
    assert F.mesh_hash(low) == h0
    gen = T.find_problems(low, tg)
    gaps, t = [], time.process_time()
    try:
        while True:
            p = next(gen)
            gaps.append((time.process_time() - t, p))
            t = time.process_time()
    except StopIteration as stop:
        rep = stop.value
    # (about every 0.1 s; the one longer step is building the original's lookup, one call in C:
    # its yield reports 0.05)
    assert len(gaps) >= 5 and max(g for g, _p in gaps) < 0.5, gaps
    assert max(g for g, p in gaps if p != 0.05) < 0.25, [x for x in gaps if x[0] >= 0.25]
    assert len(rep.spots) and len(rep.rows) <= 4 + len(F.RED_ADVICE) and all(len(r) <= 44 for r in rep.rows)
    geo = _geo(low)
    for c in _mouth_corners(high):
        near = {f for f in range(len(geo.faces)) if np.linalg.norm(geo.centres[f] - c) < 0.02}
        rank = next(i for i, s in enumerate(rep.spots) if near & set(s.faces))
        assert rank < 3 and "crease cut across" in rep.spots[rank].counts, (rank, rep.spots[rank].counts)
    assert F.mesh_hash(low) == h0
    low, high = _rebuild_mouth(mouth)
    rep = _drain(T.find_problems(low, F.Target.for_low(low, high, mouth["ft"])))
    kinds = {k for s in rep.spots for k in s.counts}
    assert not kinds & {"crease cut across", "bend in the wrong place", "pole on a crease"}, kinds


def test_find_problems_judges_creases_only_where_step4_holds_them(zoo_outputs):
    """X7, by Step 4's own principle: a crease is judged only where Step 4's plan holds the
    original strictly (the face), where carve cuts creases in and Step 4's rows measure how many
    it keeps; with no plan Step 4 cuts and measures none, and the bake keeps them. So on clean
    Step 4 output with no plan (the bat wings, plain and AI-like: before, 14-20 crease findings
    each and nine or ten of the top ten spots), and on the dragon with its plan, Find problems
    lists no crease finding."""
    from forge_bpy import fixkit as F
    from forge_bpy import fixtools as T
    CREASE = {"crease cut across", "bend in the wrong place", "pole on a crease"}
    for name, b in zoo_outputs.items():
        low, high = _rebuild(b)
        assert (high.data.attributes.get("forge_strict") is None) == name.endswith("no plan")
        rep = _drain(T.find_problems(low, F.Target.for_low(low, high, b["rep"].get("fit_target"))))
        kinds = {k for sp in rep.spots for k in sp.counts}
        assert not kinds & CREASE, (name, [sp.counts for sp in rep.spots[:10]])
        assert all(len(r) <= 44 for r in rep.rows)


def test_find_problems_gives_the_same_spots_at_any_scale(zoo_outputs):
    """The zoo dragon's clean Step 4 output (a face collapsed onto a line, points over the
    original's sharp creases and between a thin sheet's two sides) and its original scaled
    together by 0.01 and 100: Find problems lists the same spots, of the same kinds, on the same
    faces, the ten it shows in the same order."""
    from forge_bpy import fixkit as F
    from forge_bpy import fixtools as T
    from mathutils import Matrix
    b = zoo_outputs["dragon"]
    out = {}
    for s in (1.0, 0.01, 100.0):
        low, high = _rebuild(b)
        for o in (low, high):
            o.data.transform(Matrix.Scale(s, 4))
            o.data.update()
        ft = dict(b["rep"].get("fit_target") or {})
        if "x0" in ft:
            ft["x0"] = float(ft["x0"]) * s
        rep = _drain(T.find_problems(low, F.Target.for_low(low, high, ft or None)))
        out[s] = [(tuple(sp.faces), tuple(sorted(sp.counts.items()))) for sp in rep.spots]
    assert len(out[1.0]) > T.TOP
    for s in (0.01, 100.0):
        # every spot, and the ten listed in their order (further down, spots of the same size to
        # 0.1% may take turns: a sliver's sides carry the coordinates' float noise)
        diff = next((i for i, (x, y) in enumerate(zip(out[1.0], out[s])) if x != y), None)
        assert sorted(out[s]) == sorted(out[1.0]) and out[s][:T.TOP] == out[1.0][:T.TOP], \
            (s, len(out[1.0]), len(out[s]), diff, diff is not None and (out[1.0][diff][1], out[s][diff][1]))


def _drain(gen):
    try:
        while True:
            next(gen)
    except StopIteration as stop:
        return stop.value


def test_find_problems_ranks_injected_defects_and_skips_kept_and_made_faces(bull_plan):
    """The bull's Step 4 output (its face held strict, as Step 4's plan holds it) with a dent, a
    fold, a needle and a hole put in apart: each is listed, the hole first, the dent and the fold
    in the top ten; a spot
    marked Keep as is, and faces Forge made (forge_made), are never listed."""
    from forge_bpy import fixkit as F
    from forge_bpy import fixtools as T
    low, high = _rebuild(bull_plan)
    ft = bull_plan["rep"]["fit_target"]
    spots = {"dent": (-0.12, -0.24, 0.42), "fold": (0.15, -0.2, 0.3), "needle": (0.0, 0.25, 0.45),
             "defect": (0.2, 0.15, 0.5)}
    for kind, at in spots.items():
        inject(low, kind, at)
    tg = F.Target.for_low(low, high, ft)
    rep = _drain(T.find_problems(low, tg))
    geo = _geo(low)
    ranks = {}
    for kind, at in spots.items():
        f = _nearest_face(geo, at)
        near = set(geo.face_ring([f], 2)) | {f}
        ranks[kind] = next((i for i, s in enumerate(rep.spots) if near & set(s.faces)), None)
    # every one is listed; the hole first, the dent and the fold in the top ten (a needle is a
    # thin streak: it ranks with Step 4's own spots of the same size, about tenth here)
    assert all(r is not None for r in ranks.values()), (ranks, [s.words for s in rep.spots[:12]])
    assert ranks["defect"] == 0 and ranks["dent"] < T.TOP and ranks["fold"] < T.TOP, ranks
    # the worst finding of every kind the part has is among the ten shown (by its own measure:
    # the thinnest needle, the flattest corner - by size alone they would rank behind every dent)
    shown = rep.spots[:T.TOP]
    for k in {k for sp in rep.spots for k in sp.counts}:
        worst = max(sp.severity.get(k, 0.0) for sp in rep.spots)
        assert any(sp.severity.get(k, 0.0) >= worst * (1 - 1e-3) for sp in shown), (k, worst)
    # keep the dent's spot, mark the fold's faces made: neither is listed again
    me = low.data
    keep = np.zeros(len(me.polygons), np.int32)
    made = np.zeros(len(me.polygons), np.int32)
    keep[rep.spots[ranks["dent"]].faces] = 1
    made[rep.spots[ranks["fold"]].faces] = 1
    me.attributes.new(F.KEEP_ATTR, "INT", "FACE").data.foreach_set("value", keep)
    me.attributes.new(F.MADE_ATTR, "INT", "FACE").data.foreach_set("value", made)
    rep2 = _drain(T.find_problems(low, F.Target.for_low(low, high, ft)))
    listed = {f for s in rep2.spots for f in s.faces}
    assert not listed & set(np.flatnonzero(keep).tolist()) and not listed & set(np.flatnonzero(made).tolist())


def _push_in(low, at, depth):
    """A dent `depth` x tol deep: the point nearest `at` and its neighbours pushed in along its
    normal."""
    from mathutils import Vector
    geo = _geo(low)
    v = _inner_vertex(geo, _nearest_face(geo, at))
    nrm = geo.vertex_normals([v])[0]
    nb = [int(geo.edges[e][0] if geo.edges[e][1] == v else geo.edges[e][1]) for e in geo.vert_edges[v]]
    bm = _bm_of(low)
    for w in [v] + nb:
        bm.verts[w].co += Vector(nrm * -depth * geo.tol)
    _write(low, bm)


def test_auto_fix_lifts_deep_dents_on_step4_output(bull):
    """The bull's Step 4 output with a dent 12 tol deep at five seeded spots, its findings
    selected. Snap to original's point-by-point put-back can lift a dent only part of the way
    or refuse it (it would fold it); Auto fix then goes on to Smooth on surface for what Snap
    left, so wherever Snap or Smooth alone takes the dent away, Auto fix does too (at four
    spots of the five here), never fewer than Snap, adds nothing, and its first row names the
    dent. Where nothing takes it away, Auto fix says so and changes nothing. (Step 4 now
    gives the bull as clean quads, no longer reduced to triangles: Snap alone lifts all four.)"""
    from forge_bpy import fixkit as F
    low, _high = _rebuild(bull)
    co = bodies_coords(low)
    rng = np.random.default_rng(11)
    spots = [tuple(co[int(i)]) for i in rng.integers(0, len(co), 5)]
    gone = {}
    for at in spots:
        for tool in ("snap", "smooth", "auto"):
            low, high = _rebuild(bull)
            F.make_base(low)
            _push_in(low, at, 12.0)
            h0 = F.mesh_hash(low)
            r = _tool_on_findings(low, high, at, tool, ft=bull["rep"]["fit_target"])[0]
            if r.ok:
                b, a = r.log["findings"]
                gone[at, tool] = bool(b["dent"] and not a["dent"])
            else:
                F.sync(low)
                assert F.mesh_hash(low) == h0
                gone[at, tool] = False
            if tool == "auto" and r.ok:
                assert all(a[k] <= b[k] for k in F.KINDS), (at, b, a, r.verdicts)
                assert "dent" in r.rows[0] and all(len(x) <= 44 for x in r.rows), r.rows
                assert r.log["fit_mm"][1] < 0.25 * r.log["fit_mm"][0], r.log["fit_mm"]
            elif tool == "auto":
                assert r.rows[0] == "Left as it was", r.rows
            _object_mode()
        assert gone[at, "auto"] or not (gone[at, "snap"] or gone[at, "smooth"]), (at, gone)
    assert sum(gone[at, "auto"] for at in spots) >= 4, gone
    assert sum(gone[at, "snap"] for at in spots) <= sum(gone[at, "auto"] for at in spots), gone


def bodies_coords(ob):
    import bodies
    return bodies.coords(ob.data)


def test_auto_fix_speed_and_on_the_bull(bull):
    """A 300-face Auto fix on the bull's Step 4 output (a dent and a needle put in), the
    original's lookups built: the ladder (snap, clean triangles, smooth) under 2 s of CPU (CI
    limit 5 s); the dent and the needle are gone."""
    import time

    from forge_bpy import fixkit as F
    from forge_bpy import fixtools as T
    low, high = _rebuild(bull)
    at = (-0.12, -0.24, 0.42)
    for kind in ("dent", "needle"):
        inject(low, kind, at)
    F.make_base(low)
    bm = _edit(low)
    tg = F.Target.for_low(low, high, bull["rep"]["fit_target"])
    geo = F.Geo(bm)
    C = geo.centres
    f0 = _nearest_face(geo, at)
    _select(low, list(np.argsort(np.linalg.norm(C - C[f0], axis=1))[:230]))
    p = F.patches(F.Geo(bmesh.from_edit_mesh(low.data)))[0]
    assert 250 <= len(p.faces) <= 360, len(p.faces)
    tg.tree_for(1)
    F.base_geo(low)
    t = time.process_time()
    res = T.tool_fix(low, "auto", tg)
    dt = time.process_time() - t
    r = res[0]
    assert r.ok and r.log["findings"][1]["dent"] == 0 and r.log["findings"][1]["needle"] == 0, (r.rows, r.log)
    assert dt < 5.0, dt
    _object_mode()


def test_compare_with_original_works_in_edit_mode():
    """The Step 4 button Compare with original does not leave Edit Mode (a spot is being fixed)."""
    import bodies
    import forge_send as FS
    FS.register()
    try:
        from forge_send import geometry as G
        low, high = bodies.sphere_pair()
        col = bpy.data.collections.new(G.PARTS_COLLECTION)
        bpy.context.scene.collection.children.link(col)
        col.objects.link(high)
        high.hide_set(True)
        _edit(low)
        assert bpy.ops.forge.step(action="retopo_compare") == {"FINISHED"}
        assert low.mode == "EDIT" and not high.hide_get() and high.location.x > 0
        assert bpy.ops.forge.step(action="retopo_compare") == {"FINISHED"}
        assert low.mode == "EDIT" and high.hide_get()
        _object_mode()
    finally:
        FS.unregister()


# ----------------------------------------------------------------------------- Follow crease (F4)

K56 = float(np.tan(np.radians(56.0)))                    # crease_corner's slope beyond its rim
# crease_corner: two clicks on the surface 0.3 e outside the rim, round its corner (0.54 e from the
# rim in 3D: beyond the trace's snap radius, so the path starts on the slope beside the crease)
CLICKS = ((0.23, -0.15, -0.03 * K56), (-0.15, 0.23, -0.03 * K56))


def _corner(scale: float = 1.0, **kw):
    import bodies
    from forge_bpy import fixkit as F
    F.clear_cache()
    low, high = bodies.crease_corner(scale=scale, **kw)
    F.make_base(low)
    return low, high


def _rim_dist(P, scale=1.0, x0=0.2, y0=0.2, rho=0.12):
    """crease_corner's true rim (single corner): each point's distance to it."""
    P = np.asarray(P, np.float64) / scale
    cx, cy = x0 - rho, y0 - rho
    out = []
    for x, y, z in P:
        qx, qy = x - cx, y - cy
        if qx > 0 and qy > 0:
            d = abs(np.hypot(qx, qy) - rho)
        elif qx > 0:
            d = abs(x - x0)
        elif qy > 0:
            d = abs(y - y0)
        else:
            d = min(abs(x - x0), abs(y - y0))
        out.append(np.hypot(d, z))
    return np.array(out) * scale


def _trace_corner(low, high, scale=1.0, clicks=CLICKS, ft=None, src=2):
    from forge_bpy import fixcrease as C
    from forge_bpy import fixkit as F
    tg = F.Target.for_low(low, high, ft)
    geo = _geo(low)
    a, b = (np.array(c) * scale for c in clicks)
    line, other = C.trace(tg, a, b, 0.1 * scale, src, geo.tol)
    return tg, line, other


def _region(geo, line, e, reach=2.0):
    from forge_bpy import fixkit as F
    d = F._seg_dist(geo.centres, line.pts[:-1], line.pts[1:])
    return np.flatnonzero(d <= reach * e).tolist()


def _crease_counts(geo, faces, tg, e):
    """Crease findings on some faces, judged wherever the crease runs (Follow crease's own view)."""
    from forge_bpy import fixcrease as C
    from forge_bpy import fixkit as F
    cp, _l = C.crease_runs(geo, faces, tg, e)
    c = F.counts(F.diagnose(geo, None, tg, faces=faces, e=e, crease=cp))
    return {k: c[k] for k in ("crease cut across", "bend in the wrong place")}


def test_trace_finds_the_crease_and_the_other_line():
    """Two clicks on the surface 0.3 e off the rim of crease_corner, round its corner (beyond the
    snap radius: the path starts on the slope beside the crease): the line between them on the
    original lies on the rim (at most 0.15 e from it, design 13) and far nearer on average than
    the straight line between the clicks - the stretch from each click to the crease is no
    crease and is dropped (6.3), so every sample is crease; its rows fit 44 characters. Clicks a
    whole local edge off give the same line. One crease: no other line. A step with two parallel
    sharp rims (a ledge 1.5 e wide): the line on the near rim and the other line offered on the
    far rim. With no plan on the original the same line is found: Follow crease does not depend
    on the plan."""
    from forge_bpy import fixcrease as C
    for plan in (True, False):
        low, high = _corner(plan=plan)
        _tg, line, other = _trace_corner(low, high)
        d = _rim_dist(line.pts)
        a, b = (np.array(c) for c in CLICKS)
        straight = _rim_dist([a + (b - a) * t for t in np.linspace(0.0, 1.0, 50)])
        assert d.max() <= 0.15 * 0.1 and d.mean() < 0.2 * straight.mean(), (plan, d.max(), d.mean(), straight.mean())
        assert other is None and int(line.crease.sum()) == len(line.pts), (plan, line.crease)
        rows = C.found_rows(line, other)
        assert rows[0].startswith("Crease found:") and all(len(r) <= 44 for r in rows), rows
        far = ((0.3, -0.15, -0.1 * K56), (-0.15, 0.3, -0.1 * K56))      # (1 e off the rim, on the slope)
        _tg, line1, _o = _trace_corner(low, high, clicks=far)
        assert _rim_dist(line1.pts).max() <= 0.15 * 0.1 and bool(line1.crease.all()), (plan, _rim_dist(line1.pts).max())
        assert abs(line1.crease_length - line.crease_length) <= 0.1, (line1.crease_length, line.crease_length)
    low, high = _corner(ledge=1.5)
    _tg, line, other = _trace_corner(low, high, clicks=((0.23, -0.85, -0.03), (0.23, -0.05, -0.03)))
    assert other is not None, "no other line on a step with two rims"
    assert np.abs(line.pts[:, 0] - 0.2).max() < 0.015 and np.abs(other.pts[:, 0] - 0.35).max() < 0.015, \
        (line.pts[:, 0], other.pts[:, 0])
    rows = C.found_rows(line, other)
    assert len(rows) == 2 and rows[1].startswith("Another one:") and all(len(r) <= 44 for r in rows), rows


def test_follow_crease_slides_where_it_can_and_cuts_where_it_must():
    """Slide mode (L4a): a straight sharp crease at 10 deg to the quads is followed by sliding an
    edge line onto it - no triangles, no corner over 160 deg. Cut mode (L4b): at crease_corner's
    rim, which turns inside a quad or two, the slide cannot reach the goal (the gate refuses it,
    G7); the cut makes the faces there denser by the chord rule, slides, splits them with straight
    edges along the crease and relaxes: the corner's crease points within tol of an edge rise
    past 80%, the mesh comes at least 35% closer to the original there, the worst corner stays
    over 20 deg (no point cut in inside a face, R5's 0.0 deg slivers), the triangles it adds are
    in the row, and the crease is no longer cut across nor bent in the wrong place."""
    import bodies
    from forge_bpy import fixcrease as C
    from forge_bpy import fixkit as F
    low, high = bodies.crease_plate(theta=10.0, n_lo=24)
    F.make_base(low)
    tg = F.Target.for_low(low, high)
    geo = _geo(low)
    e = F.e_local(geo, list(range(len(geo.faces))))
    cp, _l = C.crease_runs(geo, [i for i, f in enumerate(geo.faces) if np.abs(geo.co[list(f)][:, :2]).max() < 0.3],
                           tg, e)
    i, j = C._ends(cp["co"], cp["edge"], range(len(cp["co"])), C.TIE_E * e)
    line, _o = C.trace(tg, cp["co"][i], cp["co"][j], e, 2, geo.tol)
    res = C.follow_fix(low, tg, line)
    r = res[0]
    assert r.ok and r.verdicts == [("slide", True, [])] and r.log["tris_delta"] == 0, (r.rows, r.verdicts)
    assert r.log["followed"][1] >= 0.8 and r.log["followed"][0] < 0.25, r.log["followed"]
    after = _geo(low)
    assert F._shape_stats(after, list(range(len(after.faces))))["flat"] <= F.FLAT
    assert r.rows[0].startswith("Crease followed") and all(len(x) <= 44 for x in r.rows), r.rows
    # the corner: slide refused, cut taken
    low, high = _corner()
    tg, line, _o = _trace_corner(low, high)
    e = 0.1
    geo = _geo(low)
    reg0 = _region(geo, line, e)
    before = _crease_counts(geo, reg0, tg, e)
    assert before["crease cut across"] >= 1 and before["bend in the wrong place"] >= 1, before
    t0 = F._tris(geo, list(range(len(geo.faces))))
    res = C.follow_fix(low, tg, line)
    r = res[0]
    assert r.ok and [v[:2] for v in r.verdicts] == [("slide", False), ("cut", True)], r.verdicts
    assert "G7" in r.verdicts[0][2], r.verdicts
    f0, f1 = r.log["followed"]
    assert f1 >= 0.8 and f1 >= f0 + 0.25, (f0, f1)
    assert r.log["fit_mm"][1] <= 0.65 * r.log["fit_mm"][0], r.log["fit_mm"]
    after = _geo(low)
    reg1 = _region(after, line, e)
    assert F._shape_stats(after, reg1)["worst"] >= F.ANGLE_FLOOR
    assert r.log["tris_delta"] > 0 and F._tris(after, list(range(len(after.faces)))) - t0 == r.log["tris_delta"]
    assert f"+{r.log['tris_delta']}" in " ".join(r.rows) and all(len(x) <= 44 for x in r.rows), r.rows
    assert _crease_counts(after, reg1, tg, e) == {"crease cut across": 0, "bend in the wrong place": 0}
    assert int(after.crease.sum()) > 0                    # (the new line is marked: forge_crease)


def test_a_refused_follow_crease_leaves_the_mesh_bit_identical():
    """In Edit Mode, a Follow crease whose goal is never reached (both modes refused by the gate)
    leaves the edit mesh bit for bit as it was, no undo copy, and says so in plain rows."""
    from unittest import mock

    from forge_bpy import fixcrease as C
    from forge_bpy import fixkit as F
    low, high = _corner()
    tg, line, _o = _trace_corner(low, high)
    bm = _edit(low)
    h0 = F.bm_hash(bm)
    never = F.Goal("none", check=lambda b, a, m: False)
    with mock.patch.object(C, "crease_goal", lambda tool, auto=False: never):
        res = C.follow_fix(low, tg, line)
    assert not res[0].ok and [v[1] for v in res[0].verdicts] == [False, False], res[0].verdicts
    assert F.bm_hash(bmesh.from_edit_mesh(low.data)) == h0 and F.undo_count(low) == 0
    assert res[0].rows[0] == "Left as it was" and all(len(x) <= 44 for x in res[0].rows), res[0].rows
    _object_mode()


def _select_points(low, pts):
    """In Edit Mode, select the points of the new mesh nearest some (x, y) places, nothing else."""
    bm = _edit(low)
    bm.verts.ensure_lookup_table()
    co = np.array([v.co[:] for v in bm.verts])
    ends = {int(np.argmin(np.linalg.norm(co[:, :2] - np.array(p), axis=1))) for p in pts}
    bm.select_mode = {"VERT"}
    for f in bm.faces:
        f.select_set(False)
    for v in bm.verts:
        v.select_set(v.index in ends)
    bmesh.update_edit_mesh(low.data)


def test_follow_crease_from_points_a_quad_off_the_crease():
    """The director selects two points of the new mesh a grid line (1 e) off the crease, on the
    slope below it - no sharp point of the original lies within the snap radius of either, so the
    path starts on the slope. The stretches from the points to the crease are no crease and are
    dropped, and the crease traced again between its own ends (design 6.3): the line lies on the
    rim, is as long as the one between two points on the rim (its row says so), and Follow crease
    follows it as it does that one."""
    from forge_bpy import fixcrease as C
    from forge_bpy import fixkit as F
    out = {}
    for name, pts in (("on", ((0.2, -0.1), (-0.1, 0.2))), ("off", ((0.3, -0.1), (-0.1, 0.3)))):
        low, high = _corner()
        tg = F.Target.for_low(low, high)
        _select_points(low, pts)
        line, _other, rows = C.trace_selection(low, tg)
        assert line is not None and rows[0].startswith("Crease found:"), (name, rows)
        assert _rim_dist(line.pts).max() <= 0.15 * 0.1 and bool(line.crease.all()), (name, _rim_dist(line.pts).max())
        res = C.follow_fix(low, tg, line)
        _object_mode()
        out[name] = (line.crease_length, rows, res[0])
    (l_on, _rows_on, r_on), (l_off, rows_off, r_off) = out["on"], out["off"]
    assert abs(l_off - l_on) <= 0.1, (l_on, l_off, rows_off)                 # (within one local edge)
    for r in (r_on, r_off):
        assert r.ok and r.log["followed"][1] >= 0.8, (r.rows, r.verdicts)


def test_follow_crease_leaves_a_crease_that_fades_out_alone():
    """A crease that dies out round the corner (crease_corner(fade=1): the slope fades to nothing
    over one local edge along the second leg) and a click well past where it ends: the line runs
    from crease to crease (the stretch past its end is no crease and is dropped), and Follow
    crease changes nothing on the flat beyond it. A line whose crease fades out in its middle is
    two crease runs (Line.runs, a gap of more than GAP x e): the tools follow and densify along
    each run and leave the stretch between them alone; a gap of one local edge is bridged."""
    from forge_bpy import fixcrease as C
    from forge_bpy import fixkit as F
    low, high = _corner(fade=1.0)
    tg = F.Target.for_low(low, high)
    geo = _geo(low)
    line, _o = C.trace(tg, (0.2, -0.15, 0.0), (-0.45, 0.2, 0.0), 0.1, 2, geo.tol)
    assert line is not None and bool(line.crease[0]) and bool(line.crease[-1]), line.crease
    end_x = float(line.pts[line.crease][:, 0].min())
    assert end_x > -0.1, end_x                                    # (it stops near where the crease dies)

    def beyond(co):
        m = (co[:, 0] < end_x - 0.15) & (np.abs(co[:, 1] - 0.2) < 0.25)
        return {tuple(np.round(c, 6)) for c in co[m]}
    before = beyond(geo.co)
    res = C.follow_fix(low, tg, line)
    assert res[0].ok, (res[0].rows, res[0].verdicts)
    assert beyond(_geo(low).co) == before
    # runs: a line on the rim with its crease samples cut out over 1.5 e in its middle
    low, high = _corner()
    tg, line, _o = _trace_corner(low, high)
    n = len(line.pts)
    gap = np.zeros(n, bool)
    mid = n // 2
    gap[mid - 3:mid + 3] = True                                    # (6 samples: 1.75 e between crease samples)
    cut = C.Line(line.pts, line.crease & ~gap, line.sharp, line.src, line.e)
    assert cut.runs() == [(0, mid - 3), (mid + 3, n)], cut.runs()
    assert len(cut.pieces()) == 2 and cut.crease_length < line.crease_length - 0.1
    bridged = C.Line(line.pts, line.crease & ~((np.arange(n) >= mid - 1) & (np.arange(n) < mid + 2)), line.sharp,
                     line.src, line.e)
    assert bridged.runs() == [(0, n)]                              # (a gap of one local edge is bridged)
    Q, _rho = C._dense(cut, 0.1 / 16.0)                           # (where the cut makes faces denser)
    assert C._dist_to(Q, cut.pieces()).max() <= 1e-9 and C._dist_to(line.pts[mid - 2:mid + 2], [Q]).min() > 0.02
    # (an end that is no crease goes, and with it a lone crease sample 1.5 e out: a run of one)
    tail = C.Line(np.vstack([line.pts, line.pts[-1] + (line.pts[-1] - line.pts[-2]) * np.arange(1, 9)[:, None]]),
                  np.concatenate([line.crease, [False] * 5 + [True] + [False] * 2]), line.sharp, line.src, line.e)
    cropped = tail.cropped()
    assert len(cropped.pts) == n and bool(cropped.crease.all()), (len(cropped.pts), n)


def test_crease_rungs_keep_only_a_crease_followed_better():
    """Auto fix keeps a crease rung (L4a / L4b) only for the crease it gives an edge line: the
    line's crease points followed reach the goal or rise by FOLLOWED_GAIN, and no finding covers
    more faces than before (two bend spots merging into one bigger spot is no finding resolved).
    On a crease that dies out round the corner (crease_corner(fade=1)), Auto fix's slide that
    followed the crease no better (20% -> 20%) but merged two bend spots is no longer kept: the
    mesh is left as it was and the row says so."""
    from forge_bpy import fixcrease as C
    from forge_bpy import fixkit as F
    from forge_bpy import fixtools as T

    class _Tool:
        info: dict = {}
    t = _Tool()
    bend = "bend in the wrong place"
    before = [F.Finding(bend, range(1, 4)), F.Finding(bend, range(10, 36)), F.Finding("crease cut across", range(40, 56))]
    merged = [F.Finding(bend, range(1, 31)), F.Finding("crease cut across", range(40, 55))]
    goal = C.crease_goal(t, auto=True)
    t.info = {"followed": (0.2, 0.2), "bends": (0, 0)}
    assert not goal.reached(before, merged, {})                    # (one spot fewer, no gain)
    t.info = {"followed": (0.5, 1.0), "bends": (1, 0)}
    assert not goal.reached(before, merged, {})                    # (a gain, but a bend on more faces)
    assert goal.reached(before, [F.Finding(bend, range(1, 4))], {})
    t.info = {"followed": (0.5, 0.6), "bends": (1, 0)}
    assert not goal.reached(before, [], {})                        # (all findings gone, too little gain)
    low, high = _corner(fade=1.0)
    tg = F.Target.for_low(low, high)
    geo = _geo(low)
    seeds = [f for f in range(len(geo.faces)) if np.linalg.norm(geo.centres[f][:2] - np.array([0.15, 0.15])) < 0.15]
    h0 = F.mesh_hash(low)
    r = T.tool_fix(low, "auto", tg, seeds=seeds)[0]
    tried = [v for v in r.verdicts if v[0].startswith("crease")]
    assert tried and not any(ok for _n, ok, _f in tried), r.verdicts
    assert not r.ok and F.mesh_hash(low) == h0, r.rows
    assert not any(x.startswith("Crease followed") for x in r.rows) and all(len(x) <= 44 for x in r.rows), r.rows


def test_follow_crease_on_both_sides():
    """Both sides on a mirrored body with a corner each side (crease_corner(both=True), fitted as
    the mirrored body, its slope 50 deg): the line found on one side is followed on the other
    too, each side its own transaction and gate. With the other side's cut forced to fail, the
    first side keeps its fix and the other is left bit for bit as it was."""
    from unittest import mock

    from forge_bpy import fixcrease as C
    from forge_bpy import fixkit as F
    ft = {"mirror": "left", "x0": 0.0, "side": "left"}
    clicks = ((0.43, -0.15, -0.03), (0.07, 0.23, -0.03))
    low, high = _corner(both=True, phi=50.0)
    tg, line, _o = _trace_corner(low, high, clicks=clicks, ft=ft, src=1)
    assert tg.mirrored and C.twin_line(tg, line) is not None
    res = C.follow_fix(low, tg, line, both_sides=True)
    assert len(res) == 2 and all(r.ok for r in res), [(r.rows, r.verdicts) for r in res]
    assert all(r.log["followed"][1] >= 0.8 for r in res), [r.log["followed"] for r in res]
    geo = _geo(low)
    for ln in (line, C.twin_line(tg, line)):
        assert _crease_counts(geo, _region(geo, ln, 0.1), tg, 0.1)["crease cut across"] == 0
    # one side failing does not undo the other
    low, high = _corner(both=True, phi=50.0)
    tg, line, _o = _trace_corner(low, high, clicks=clicks, ft=ft, src=1)
    tw = C.twin_line(tg, line)
    keep_twin = {tuple(np.round(c, 6)) for c in _geo(low).co if c[0] < -0.05}
    real = C.Cut.__call__
    calls = []

    def second_fails(self, bm, patch, target):
        calls.append(1)
        if len(calls) > 1:
            raise RuntimeError("forced")
        return real(self, bm, patch, target)
    with mock.patch.object(C.Cut, "__call__", second_fails):
        res = C.follow_fix(low, tg, line, both_sides=True)
    assert res[0].ok and not res[1].ok, [(r.rows, r.verdicts) for r in res]
    geo = _geo(low)
    assert {tuple(np.round(c, 6)) for c in geo.co if c[0] < -0.05} == keep_twin
    assert _crease_counts(geo, _region(geo, line, 0.1), tg, 0.1)["crease cut across"] == 0
    assert _crease_counts(geo, _region(geo, tw, 0.1), tg, 0.1)["crease cut across"] >= 1


def test_auto_fix_reaches_the_crease_corner():
    """Auto fix on faces round crease_corner's corner (design 5, L4a / L4b): the crease is found
    under the selection (a 'crease cut across' run), the slide is tried first and refused, the
    cut is taken; the row says how much of the crease is followed now; the crease is neither cut
    across nor bent in the wrong place any more. The same with no plan on the original: the
    director's selection is enough (Step 4's plan may leave the spot out of the face)."""
    from forge_bpy import fixkit as F
    from forge_bpy import fixtools as T
    for plan in (True, False):
        low, high = _corner(plan=plan)
        tg, line, _o = _trace_corner(low, high)
        geo = _geo(low)
        seeds = [f for f in range(len(geo.faces)) if np.linalg.norm(geo.centres[f][:2] - np.array([0.15, 0.15])) < 0.15]
        res = T.tool_fix(low, "auto", tg, seeds=seeds)
        r = res[0]
        assert r.ok and ("crease cut", True, []) in r.verdicts, (plan, r.rows, r.verdicts)
        assert r.rows[0].startswith("Crease followed") and all(len(x) <= 44 for x in r.rows), r.rows
        f0, f1 = r.log["crease"]["followed"]
        assert f1 >= 0.8 and f0 < 0.7, (f0, f1)
        geo = _geo(low)
        assert _crease_counts(geo, _region(geo, line, 0.1), tg, 0.1) == {"crease cut across": 0,
                                                                          "bend in the wrong place": 0}


def test_crease_rungs_reach_the_mouth_corners_on_steps_own_marking(mouth_product):
    """mouth_head through Step 4 with the face as Step 4's own plan marks it (on this neckless
    cartoon head region_labels puts the neck at mouth height: the mouth line is left out of the
    face, so Step 4 neither cuts it nor judges it there, and Find problems' crease findings -
    judged where the plan holds the original strictly - find nothing at the corners). Auto fix on
    a selection round each corner still reaches the crease: it finds the run the faces cut across
    under the selection and tries the slide and the cut. Each try is a fix through the gate
    (the crease followed to the goal) or the mesh left bit for bit as it was, with the reason and
    what to try in plain rows. Follow crease from two clicks at the ends of that run does the
    same, on the line's own patch."""
    from forge_bpy import fixcrease as C
    from forge_bpy import fixkit as F
    from forge_bpy import fixtools as T
    low, high = _rebuild_mouth(mouth_product)
    F.make_base(low)
    tg = F.Target.for_low(low, high, mouth_product["ft"])
    reached = 0
    for c in _mouth_corners(high):
        for tool in ("auto", "crease"):
            geo = _geo(low)
            sel = [f for f in range(len(geo.faces)) if np.linalg.norm(geo.centres[f] - c) < 0.03]
            p = F.patches(geo, seeds=sel)[0]
            plan = F.counts(F.diagnose(geo, p, tg))
            assert not plan["crease cut across"] and not plan["bend in the wrong place"], plan
            lines = C.auto_lines(geo, p, tg, p.e_loc)
            assert lines, "no crease found under the selection"
            h0 = F.mesh_hash(low)
            if tool == "auto":
                res = T.tool_fix(low, "auto", tg, seeds=sel)
                tried = [v for v in res[0].verdicts if v[0].startswith("crease")]
            else:
                ref = lines[0].copy()
                ref.focus(geo, F.patch_faces(geo, p))
                P = ref.pts[ref.judge]
                line, _o = C.trace(tg, P[0], P[-1], p.e_loc, C._src_near(geo, np.vstack([P[0], P[-1]])), geo.tol)
                res = C.follow_fix(low, tg, line)
                tried = res[0].verdicts
            r = res[0]
            assert tried, (tool, r.rows, r.verdicts)
            reached += 1
            assert all(len(x) <= 44 for x in r.rows) and len(r.rows) <= 4, r.rows
            if r.ok:
                assert r.rows[0].startswith("Crease followed") and F.mesh_hash(low) != h0, r.rows
            else:
                assert F.mesh_hash(low) == h0, r.rows
                assert set(r.rows) & {"Following it bent the faces beside it.", "Following it left the faces too thin.",
                                      "The faces here could not reach it."}, r.rows
    assert reached == 4


def _crease_record(scale: float) -> dict:
    """Follow crease and Auto fix on crease_corner at one scale (clicks on the surface beside the
    crease), and Auto fix on its tight variant (radius 0.6 e: the line runs along and across the
    faces' edges, where a sample is as near to two faces, and the paths have equal costs):
    decisions, faces and the points divided by the scale (rounded to float32's own precision)."""
    from forge_bpy import fixcrease as C
    from forge_bpy import fixtools as T
    out = {}
    for tool, kw in (("follow", {}), ("auto", {}), ("auto_r0.6", {"radius": 0.6})):
        low, high = _corner(scale, **kw)
        tg, line, other = _trace_corner(low, high, scale)
        if tool == "follow":
            res = C.follow_fix(low, tg, line)
        else:
            geo = _geo(low)
            seeds = [f for f in range(len(geo.faces))
                     if np.linalg.norm(geo.centres[f][:2] / scale - np.array([0.15, 0.15])) < 0.15]
            res = T.tool_fix(low, "auto", tg, seeds=seeds)
        geo = _geo(low)
        out[tool] = {"line": np.round(line.pts / scale, 5).tolist(), "other": other is None,
                     "ok": [r.ok for r in res], "rungs": [r.verdicts for r in res],
                     "faces": [list(f) for f in geo.faces], "co": np.round(geo.co / scale, 5).tolist(),
                     "log": [{k: r.log.get(k) for k in ("faces_changed", "beyond", "tris_delta")} for r in res]}
    return json.loads(json.dumps(out))


def _same_record(a: dict, b: dict) -> list:
    """What differs between two crease records: everything exactly, the points (divided by the
    scale) to float32's own precision (a coordinate on a rounding edge of the 5th decimal)."""
    out = []
    for t in a:
        for k in a[t]:
            if k in ("co", "line"):
                A, B = np.array(a[t][k]), np.array(b[t][k])
                if A.shape != B.shape or not np.allclose(A, B, rtol=0.0, atol=2e-5):
                    out.append((t, k))
            elif a[t][k] != b[t][k]:
                out.append((t, k, a[t][k], b[t][k]))
    return out


def test_follow_crease_same_at_any_scale_and_in_a_fresh_process():
    """The same clicks give the same line, the same decisions and the same mesh (divided by the
    scale) at x0.01, x1 and x100, and in a fresh process with another hash seed."""
    first = _crease_record(1.0)
    assert first["follow"]["ok"] == [True] and first["auto"]["ok"] == [True], first
    for scale in (0.01, 100.0):
        assert _same_record(first, _crease_record(scale)) == [], scale
    env = {**os.environ, "PYTHONHASHSEED": "777"}
    child = subprocess.run([sys.executable, str(Path(__file__).resolve()), "crease"], env=env, capture_output=True,
                           text=True, timeout=600, check=False)
    line = next((ln for ln in child.stdout.splitlines() if ln.startswith(MARK)), None)
    assert line is not None, child.stdout[-2000:] + child.stderr[-2000:]
    assert json.loads(line[len(MARK):]) == first


def test_auto_fix_says_when_full_red_paint_left_thin_triangles():
    """Design 7.4: Auto fix on thin triangles where full-red detail paint ends marks its result
    (IslandResult.red: the panel adds the four advice rows); the same thin triangles away from
    the paint do not."""
    import bodies
    from forge_bpy import density
    from forge_bpy import fixkit as F
    from forge_bpy import fixtools as T
    for at, want in (((0.0, -0.95, 0.3), True), ((0.0, -0.95, -0.3), False)):
        low, high = bodies.sphere_pair()
        co = bodies.coords(high.data)
        density.boost(high.data, co[:, 2] > 0.3, rings=0, edge_factor=4.0)
        F.make_base(low)
        inject(low, "needle", at)
        res = _tool_on_findings(low, high, at, "auto")
        assert any(r.red for r in res) == want, (at, [(r.rows, r.red) for r in res])
        assert all(len(x) <= 44 for x in F.RED_ADVICE)
        _object_mode()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "crease":
        print(MARK + json.dumps(_crease_record(1.0)))
    else:
        print(MARK + json.dumps(_run_record(1.0)))
