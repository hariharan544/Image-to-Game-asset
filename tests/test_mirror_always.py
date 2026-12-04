"""Step 4: the body is always mirrored, unless the body itself is not symmetric.

Every one-sided raised part (a tail lying against a leg with no clean cut, a strap, a pouch, a
horn missing on one side), on either half and at any size, is taken off before the mirror:
cut at its root when it has a clean cut, else cut out of the body; each root's opening is
filled with a smooth patch, the body mirrored from the half asked (or the cleaner one, Best)
and remeshed with symmetry, and each part remeshed on its own from the UNMIRRORED original and
joined back down its ladder (one skin, its own piece with the root sunk or showing, or the
original part reduced). A part's failure never unmirrors the body and no part is lost. Only
the body itself, its parts off, not symmetric (a raised arm) is left unmirrored, said in one
row. The same decisions and points at any scale and hash seed."""
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

bpy = pytest.importorskip("bpy")

from test_retopo_shape import _rows_of, _run  # noqa: E402

HERE = Path(__file__).resolve().parent
if str(HERE.parent / "blender_addon") not in sys.path:
    sys.path.insert(0, str(HERE.parent / "blender_addon"))       # (the add-on's steps plan the parts)
ARGS = {"target_tris": 20000, "qr_timeout": 5, "carve": False, "shape_check": False}
S1 = {"face": True, "tail_leg": 1}             # nose, mouth, horns, ears, the tail against the +X leg
S2 = {"strap": 1, "pouch": -1, "horns": (1,)}  # a strap on +X, a pouch on -X, the -X horn missing
TAIL_R = 0.016                                 # bull()'s tail radius near its end (the thinnest)
BAND = 4                                       # a part's join band: this many local edges round it


def _sym_qr(scale: float = 1.0, fail=None):
    """The remesher stand-in (Blender's QuadriFlow) as Quad Remesher behaves: with the body's
    symmetry on (forge_symmetry_x) its result is symmetric (QuadriFlow's own symmetry opens
    seams, so the result is mirrored from its right half). QuadriFlow fails on some budgets
    (a 'wrong init' that comes and goes with the count): one quad count 2% either side is tried,
    as the add-on's remesher would simply work. Run on the model brought back to scale 1
    (QuadriFlow refuses a mesh with edges a few thousandths of a millimetre long). fail: a
    name part whose remesh is made to fail."""
    import bmesh
    from mathutils import Matrix

    from forge_bpy import density, retopo

    def qr(obj, quads, args, timeout):
        yield 0.0
        if fail and fail in obj.name:
            return False
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        bmesh.ops.scale(bm, vec=(1.0 / scale,) * 3, verts=bm.verts)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=2.5e-4)
        bmesh.ops.dissolve_degenerate(bm, dist=2.5e-4, edges=bm.edges)
        bm.to_mesh(obj.data)
        bm.free()
        obj.data.update()
        keep = obj.data.copy()
        sym = bool(obj.get("forge_symmetry_x"))
        obj["forge_symmetry_x"] = False
        ok = False
        try:
            for f in (1.0, 1.02, 0.98):
                if retopo._quadriflow(obj, max(int(quads * 2 * f), 200), {"symmetry_x": False,
                                                                           "preserve_hard_edges": False}):
                    ok = True
                    break
                old = obj.data
                obj.data = keep.copy()
                if old.users == 0:
                    bpy.data.meshes.remove(old)
        finally:
            obj["forge_symmetry_x"] = sym
            bpy.data.meshes.remove(keep)
        if ok and sym:
            density.symmetrize(obj.data, "right")
        if scale != 1.0:
            obj.data.transform(Matrix.Scale(scale, 4))
            obj.data.update()
        return ok
    return qr


def _bull(side: str, kw: dict, scale: float = 1.0):
    """bodies.bull(**kw), planned for `side` as the panel plans it (Best: the plan for a mirror,
    then the cleaner half), then named as the run sees it. (ob, plan, plan rows, side, the
    original kept)."""
    import bodies
    import zoo_baseline as ZB

    from forge_bpy import retopo
    ob = bodies.bull(**kw)
    if scale != 1.0:
        ob.data.transform(__import__("mathutils").Matrix.Scale(scale, 4))
        ob.data.update()
    S = ZB.as_forge_body(ob)
    plan = dict(S.plan_parts(recompute=True, side="left" if side == "best" else side))
    rows = S.plan_rows()
    if side == "best":
        side, why = retopo.best_side(ob.data)
        rows = rows + [f"Best: {side} ({why})"]
    ob.name = "Body_low"
    ob["forge_role"], ob["forge_part"] = "low", "Body"
    src = ob.data.copy()
    src.use_fake_user = True
    return ob, plan, rows, side, src


def _go(side, kw, monkeypatch, qr=None, scale: float = 1.0):
    from forge_bpy import retopo
    monkeypatch.setattr(retopo, "_qr_part", qr or _sym_qr(scale))
    ob, plan, prows, used, src = _bull(side, kw, scale)
    r = _run(dict(ARGS, symmetry=used))["parts"]["Body"]
    return ob, plan, prows, used, src, r


def _free(src):
    src.use_fake_user = False
    bpy.data.meshes.remove(src)


def _wrapped(rows) -> list:
    """Plan rows as the panel draws them (stages_late._wrapped, 44 wide)."""
    import importlib
    late = importlib.import_module("forge_send.stages_late")
    return [t for line in rows for _i, t in late._wrapped("NONE", line, first="   ", rest="     ")]


def _kd(pts):
    from mathutils.kdtree import KDTree
    t = KDTree(len(pts))
    for i, q in enumerate(pts):
        t.insert(q, i)
    t.balance()
    return t


def _part_points(src) -> np.ndarray:
    """The original's points of every part taken off (cut, or cut out and rebuilt)."""
    from forge_bpy import density
    m = np.zeros(len(src.vertices), bool)
    for ids in (density.read_rebuild(src), density.read_split(src)):
        if ids is not None:
            m |= ids > 0
    return np.array([v.co[:] for v in src.vertices])[m]


def mirror_shares(me, x0: float, src, face=None) -> dict:
    """How mirrored the result is: on the body's own shell (the largest), the share of points
    whose mirror image across x = x0 is a point of the mesh within 1e-3 of the local edge -
    outside every part's join band (BAND local edges round the original part, or round its
    mirror image), and on the face (`face`: a mask on the result)."""
    import bmesh
    co = np.array([v.co[:] for v in me.vertices])
    co[:, 0] -= x0
    ev = np.array([e.vertices[:] for e in me.edges])
    el = np.linalg.norm(co[ev[:, 0]] - co[ev[:, 1]], axis=1)
    loc, cnt = np.zeros(len(co)), np.zeros(len(co))
    for j in (0, 1):
        np.add.at(loc, ev[:, j], el)
        np.add.at(cnt, ev[:, j], 1)
    loc /= np.maximum(cnt, 1)
    kd = _kd(co)
    d = np.array([kd.find((-p[0], p[1], p[2]))[2] for p in co])
    ok = d <= 1e-3 * loc
    bm = bmesh.new()
    bm.from_mesh(me)
    shell = np.zeros(len(co), int) - 1
    n = 0
    for v in bm.verts:
        if shell[v.index] >= 0:
            continue
        stack = [v]
        shell[v.index] = n
        while stack:
            for e in stack.pop().link_edges:
                for u in e.verts:
                    if shell[u.index] < 0:
                        shell[u.index] = n
                        stack.append(u)
        n += 1
    bm.free()
    main = shell == np.bincount(shell).argmax()
    pp = _part_points(src)
    band = np.zeros(len(co), bool)
    if len(pp):
        pp[:, 0] -= x0
        kp = _kd(pp)
        dp = np.array([kp.find(p)[2] for p in co])
        dm = np.array([kp.find((-p[0], p[1], p[2]))[2] for p in co])
        band = (dp < BAND * loc) | (dm < BAND * loc)
    out = {"outside": float(ok[main & ~band].mean()), "points": int((main & ~band).sum()),
           "shells": int(n), "all": float(ok.mean())}
    if face is not None:
        out["face"] = float(ok[face].mean())
        out["face_points"] = int(face.sum())
    return out


def _off(src, me, region_pts) -> np.ndarray:
    """Distance from each original point of a part to the result's surface."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    tree = BVHTree.FromPolygons([v.co[:] for v in me.vertices], [tuple(p.vertices) for p in me.polygons])
    return np.array([tree.find_nearest(Vector(p))[3] for p in region_pts])


@pytest.mark.parametrize("side", ["right", "left", "best"])
def test_the_bull_is_mirrored_with_its_tail_on_either_half(monkeypatch, side):
    """S1: the bull with a nose (two nostril holes), a mouth crease, horns, ears and its tail
    lying against the back of the left leg (no clean cut). Right, Left and Best are all
    mirrored: outside the tail's join band at least 99% of the body's points have their mirror
    point within 1e-3 of the local edge, on the nose and mouth every one; the tail is there
    (its original points near the result), the mesh clean, every row 44 wide at most, one row
    for the side and why and one for the tail."""
    import bodies

    from forge_bpy import rescue, retopo
    ob, plan, prows, used, src, r = _go(side, S1, monkeypatch)
    try:
        assert "forge_mirror_blocked" not in src, src.get("forge_mirror_blocked")
        tail = [n for n, w in plan.items() if n == "tail"]
        assert tail and "rebuilt after the mirror" in plan["tail"], plan
        assert max(len(t) for t in _wrapped(prows)) <= 44, prows
        why = "as asked"
        if side == "best":
            # (the panel's Best gives its reason to the run's row: stages_late._best_why)
            import importlib
            importlib.import_module("forge_send.stages_late")._best_why(r, prows[-1])
            why = "both halves alike"
            assert used == "left" and prows[-1] == "Best: left (both halves alike)", prows
        rows = _rows_of(r)
        assert max(len(t) for t in rows) <= 44, rows
        assert ob.get("forge_symmetry_x") and r["fit_target"]["mirror"] == used, (r["fit_target"], rows)
        assert r["mirror_side"]["used"] == used, r["mirror_side"]
        assert f"    Mirrored from {used}: {why}" in rows, rows
        (j,) = r["rebuilt"]
        assert j["name"] == "tail" and j["rung"] in retopo.RUNG_WORDS, j
        assert f"    Tail: {retopo.RUNG_WORDS[j['rung']]}" in rows, rows
        assert rescue.mesh_defects(ob.data) == (0, 0, 0) and not r["stacked"], r
        assert r["tris_after"] <= ARGS["target_tris"] * retopo.REBUILD_OVER, r["tris_after"]
        sh = mirror_shares(ob.data, r["fit_target"]["x0"], src, bodies.face_mask(ob.data))
        assert sh["outside"] >= 0.99 and sh["face"] == 1.0 and sh["face_points"] > 20, sh
        off = _off(src, ob.data, _part_points(src))
        assert np.percentile(off, 95) <= 0.5 * TAIL_R and off.max() <= 2 * TAIL_R, \
            (np.percentile(off, 95) / TAIL_R, off.max() / TAIL_R)
    finally:
        _free(src)


def test_several_one_sided_parts_on_both_halves(monkeypatch):
    """S2: a strap on the left, a pouch on the right and the right horn missing (the left one
    is one-sided): mirrored from the right, every part there (its original points near the
    result) and joined by a rung of the ladder, one row each, the mesh clean."""
    from forge_bpy import rescue, retopo
    ob, plan, prows, used, src, r = _go("right", S2, monkeypatch)
    try:
        assert "forge_mirror_blocked" not in src and max(len(t) for t in _wrapped(prows)) <= 44, prows
        assert ob.get("forge_symmetry_x") and r["fit_target"]["mirror"] == "right", _rows_of(r)
        rows = _rows_of(r)
        assert max(len(t) for t in rows) <= 44, rows
        got = r["rebuilt"]
        names = [j["name"] for j in got]
        assert "extra_l" in names and "horn_l" in names and any("right" in n for n in names), names
        for j in got:
            assert j["rung"] in retopo.RUNG_WORDS, j
            assert any(t.strip().endswith(retopo.RUNG_WORDS[j["rung"]]) for t in rows), (j, rows)
        assert rescue.mesh_defects(ob.data) == (0, 0, 0) and not r["stacked"], r
        off = _off(src, ob.data, _part_points(src))
        assert np.percentile(off, 95) <= 0.5 * TAIL_R and off.max() <= 2 * TAIL_R, \
            (np.percentile(off, 95) / TAIL_R, off.max() / TAIL_R)
    finally:
        _free(src)


def _fp(me) -> tuple:
    co = np.array([v.co[:] for v in me.vertices])
    return co.shape, round(float(co.sum()), 9), len(me.polygons)


@pytest.mark.parametrize("fail", ["remesh", "checks"])
def test_a_failed_part_never_unmirrors_and_is_never_lost(monkeypatch, fail):
    """S3: the tail's remesh made to fail, or every check of its rungs (one skin W1/W2, then its
    own piece): the body stays mirrored, the tail falls down the ladder to the original part
    reduced (never lost), and each refused rung leaves the mesh exactly as it was before that
    rung (fingerprints at the start of each rung are the same)."""
    from forge_bpy import rescue, retopo
    seen: list = []
    if fail == "checks":
        real_weld = retopo._weld_roots

        def weld(obj, *a, **k):
            seen.append(("weld", _fp(obj.data)))
            return real_weld(obj, *a, **k)
        monkeypatch.setattr(retopo, "_weld_roots", weld)
        monkeypatch.setattr(retopo, "_part_checks", lambda *a, **k: "its rebuilt shape is off the original")
    real_attach = rescue.attach

    def attach(t, p):
        seen.append(("attach", _fp(t.data)))
        return real_attach(t, p)
    monkeypatch.setattr(rescue, "attach", attach)
    qr = _sym_qr(fail="_rebuild") if fail == "remesh" else None
    ob, _plan, _prows, used, src, r = _go("right", S1, monkeypatch, qr)
    try:
        rows = _rows_of(r)
        assert ob.get("forge_symmetry_x") and r["fit_target"]["mirror"] == "right", rows
        (j,) = r["rebuilt"]
        assert j["rung"] == "original" and "    Tail: original kept, reduced" in rows, (j, rows)
        if fail == "remesh":
            assert j["tried"] == ["its remesh failed"], j
            assert [w for w, _f in seen] == ["attach"], seen
        else:
            assert any(t.startswith("welded W") and t.endswith("off the original") for t in j["tried"]), j
            assert "own piece: its rebuilt shape is off the original" in j["tried"], j
            assert [w for w, _f in seen] == ["weld", "attach", "attach"], seen
            assert len({f for _w, f in seen}) == 1, seen
        off = _off(src, ob.data, _part_points(src))
        assert np.percentile(off, 95) <= 0.5 * TAIL_R and off.max() <= 2 * TAIL_R, \
            (np.percentile(off, 95) / TAIL_R, off.max() / TAIL_R)
        assert rescue.mesh_defects(ob.data) == (0, 0, 0) and max(len(t) for t in rows) <= 44, rows
    finally:
        _free(src)


def test_only_a_body_not_symmetric_itself_stays_unmirrored(monkeypatch):
    """S4: a humanoid with one arm raised (a pose: the body itself, no part, differs) is not
    mirrored, said in one row of the plan and of the run; the bull with a thin fin on its
    back's middle line (its own mirror image) is mirrored, the fin kept by the mirror."""
    import bodies
    import bodies_zoo as Z
    import zoo_baseline as ZB

    from forge_bpy import rescue, retopo
    plain = bodies.bull()                     # (the fin: the points of the bull with it off the bull without)
    plain_co = [v.co[:] for v in plain.data.vertices]
    plain_faces = [tuple(p.vertices) for p in plain.data.polygons]
    bpy.ops.wm.read_homefile(use_empty=True)
    monkeypatch.setattr(retopo, "_qr_part", _sym_qr())
    ob, _info = Z.ZOO_V2["humanoid_raised_arm"]()
    S = ZB.as_forge_body(ob)
    plan = dict(S.plan_parts(recompute=True, side="right"))
    assert str(ob.data.get("forge_mirror_blocked", "")).startswith("not symmetric: a pose differs"), plan
    assert plan["the body"].startswith("NOT mirrored, a pose differs"), plan
    assert max(len(t) for t in _wrapped(S.plan_rows())) <= 44
    ob.name = "Body_low"
    ob["forge_role"], ob["forge_part"] = "low", "Body"
    r = _run(dict(ARGS, symmetry="right"))["parts"]["Body"]
    rows = _rows_of(r)
    text = " ".join(" ".join(rows).split())
    assert not ob.get("forge_symmetry_x") and not r["fit_target"]["mirror"], rows
    assert "not mirrored, the body is not symmetric: a pose differs" in text, rows
    assert max(len(t) for t in rows) <= 44, rows
    bpy.ops.wm.read_homefile(use_empty=True)
    ob, plan, prows, used, src, r = _go("right", {"fin": True}, monkeypatch)
    try:
        assert "forge_mirror_blocked" not in src and "the body" not in plan, plan
        assert ob.get("forge_symmetry_x") and r["fit_target"]["mirror"] == "right", _rows_of(r)
        assert rescue.mesh_defects(ob.data) == (0, 0, 0)
        from mathutils import Vector
        from mathutils.bvhtree import BVHTree
        t = BVHTree.FromPolygons(plain_co, plain_faces)
        fin = np.array([v.co[:] for v in src.vertices])
        fin = fin[np.array([t.find_nearest(Vector(p))[3] > 2 * TAIL_R for p in fin])]
        assert len(fin) > 10 and np.percentile(_off(src, ob.data, fin), 95) <= 0.5 * TAIL_R, len(fin)
    finally:
        _free(src)


class _Replay:
    """The remesher, recorded at scale 1 and played back at another scale. QuadriFlow is chaotic
    (float noise in its input gives another mesh); Forge controls what it hands the remesher
    and what it does with the result. So each call at another scale must hand over the same
    mesh (within a millionth of the model's size, scaled back) and budget (within one quad),
    and gets the scale-1 result, scaled."""

    def __init__(self):
        self.calls: list = []

    def remesher(self, scale: float):
        real = _sym_qr(1.0)
        n = [0]

        def qr(obj, quads, args, timeout):
            co = np.array([v.co[:] for v in obj.data.vertices]) / scale
            if scale == 1.0:
                ok = yield from real(obj, quads, args, timeout)
                self.calls.append((co, int(quads), ok, np.array([v.co[:] for v in obj.data.vertices]),
                                   [tuple(p.vertices) for p in obj.data.polygons]))
                return ok
            yield 0.0
            i, n[0] = n[0], n[0] + 1
            assert i < len(self.calls), f"remesher call {i + 1} at x{scale} was not made at x1"
            co1, q1, ok, out, faces = self.calls[i]
            size = float(np.ptp(co1, axis=0).max())
            assert co.shape == co1.shape and np.abs(co - co1).max() <= 1e-6 * size, (scale, i)
            assert abs(int(quads) - q1) <= 1, (scale, i, quads, q1)
            me = bpy.data.meshes.new(obj.data.name + "_replay")
            me.from_pydata((out * scale).tolist(), [], faces)
            me.update()
            old = obj.data
            obj.data = me
            if old.users == 0:
                bpy.data.meshes.remove(old)
            return ok
        return qr


SEED_RUN = r"""
import sys, json
sys.path[:0] = [{wt!r} + "/blender_addon", {wt!r} + "/blender_scripts", {wt!r} + "/tests"]
import numpy as np
import test_mirror_always as M
from test_retopo_shape import _run
from forge_bpy import retopo
retopo._qr_part = M._sym_qr()
ob, plan, rows, used, src = M._bull("right", M.S1)
r = _run(dict(M.ARGS, symmetry=used))["parts"]["Body"]
np.save({out!r}, np.array([v.co[:] for v in ob.data.vertices]))
print("RESULT " + json.dumps({{"plan": plan, "mirror": r["fit_target"]["mirror"],
                              "rungs": [j["rung"] for j in r.get("rebuilt", [])]}}, sort_keys=True))
"""


def test_the_same_decisions_and_points_at_any_scale_and_hash_seed(monkeypatch, tmp_path):
    """S5: the S1 bull mirrored from the right at 1/100 and 100 times its size, and in two
    processes with other hash seeds: the same plan, the same decisions (mirrored, the tail's
    rung), the same face count and the same points, scaled back, within a millionth of the
    model's size - bit for bit across hash seeds.

    Known limit, measured: where the stand-in remesher folds the surface onto itself (in the
    crease between the arm and the body it leaves two sheets 1/50 of an edge apart), a point's
    normal is the near-cancelling sum of opposite faces and the fit to the original turns with
    float noise: there (4 points on each side, 0.1% of them) the points stand up to 1e-4 of the
    model's size apart at another scale, and the weld after them lists some points in another
    order (so the points are compared order-free)."""
    res = {}
    replay = _Replay()
    for scale in (1.0, 0.01, 100.0):
        ob, plan, _prows, used, src, r = _go("right", S1, monkeypatch, replay.remesher(scale), scale)
        try:
            res[scale] = (plan, r["fit_target"]["mirror"], [j["rung"] for j in r.get("rebuilt", [])],
                          np.array([v.co[:] for v in ob.data.vertices]) / scale, len(ob.data.polygons))
        finally:
            _free(src)
    base = res[1.0]
    size = float(np.ptp(base[3], axis=0).max())
    assert base[1] == "right" and base[2], base[:3]
    for scale in (0.01, 100.0):
        got = res[scale]
        assert got[:3] == base[:3] and got[4] == base[4], (scale, got[:3], base[:3])
        assert got[3].shape == base[3].shape, scale
        kd = _kd(got[3])
        off = np.array([kd.find(q)[2] for q in base[3]]) / size
        assert (off <= 1e-6).mean() >= 0.998 and off.max() <= 2e-4, (scale, (off > 1e-6).sum(), off.max())
    wt = str(HERE.parent)
    outs = []
    for seed in ("0", "12345"):
        npy = str(tmp_path / f"co_{seed}.npy")
        env = dict(os.environ, PYTHONHASHSEED=seed)
        p = subprocess.run([sys.executable, "-c", SEED_RUN.format(wt=wt, out=npy)], env=env, cwd=wt,
                           capture_output=True, text=True, timeout=600)
        line = [t for t in p.stdout.splitlines() if t.startswith("RESULT ")]
        assert p.returncode == 0 and line, p.stderr[-2000:]
        outs.append((json.loads(line[0][7:]), np.load(npy)))
    (d0, c0), (d1, c1) = outs
    assert d0 == d1 and d0["mirror"] == "right" and d0["plan"] == base[0] and d0["rungs"] == base[2], (d0, d1)
    assert c0.shape == c1.shape == base[3].shape and np.array_equal(c0, c1)
    assert np.abs(c0 - base[3]).max() <= 1e-6 * size


def _two_lid_ball(scale: float):
    """A ball with two cuts closed (cut_out): one round the +X pole, one round the +Y pole."""
    import bmesh
    from forge_bpy import rescue
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=32, v_segments=16, radius=scale)
    me = bpy.data.meshes.new("lid_ball")
    bm.to_mesh(me)
    bm.free()
    co = np.array([v.co[:] for v in me.vertices]) / scale
    assert rescue.cut_out(me, {1: co[:, 0] > 0.85, 2: co[:, 1] > 0.85}) == [1, 2]
    return me


@pytest.mark.parametrize("scale", [0.01, 1.0, 100.0])
def test_a_lid_that_cannot_be_shaped_leaves_the_mesh_as_it_was(monkeypatch, scale):
    """A refused lid patch keeps no trace: with every try of every lid refused the mesh is
    exactly as it came (no rings of quads left inset in a flat lid - an inset of a long narrow
    lid crosses itself); with one lid refused, that lid is exactly as it came and the other
    is shaped. At any size."""
    from forge_bpy import rescue
    real = rescue._shape_lid
    refuse = {"x": True, "y": True}

    def shape(bm, comp, rad, free):
        c = np.mean([v.co[:] for f in comp for v in f.verts], axis=0)
        if refuse["x" if c[0] > c[1] else "y"]:
            return False
        return real(bm, comp, rad, free)
    monkeypatch.setattr(rescue, "_shape_lid", shape)
    for refused in ({"x": True, "y": True}, {"x": True, "y": False}):
        refuse.update(refused)
        me = _two_lid_ball(scale)
        try:
            before = np.array([v.co[:] for v in me.vertices])
            faces = [tuple(p.vertices) for p in me.polygons]
            out = rescue.patch_lids(me)
            after = np.array([v.co[:] for v in me.vertices])
            if refuse["y"]:
                assert out == {"patched": 0, "flat": 2}, out
                assert after.shape == before.shape and np.array_equal(after, before)
                assert [tuple(p.vertices) for p in me.polygons] == faces
            else:
                assert out == {"patched": 1, "flat": 1}, out
                xs = lambda a: a[a[:, 0] > 0.8 * scale]                         # noqa: E731
                assert np.array_equal(xs(after), xs(before)), (len(xs(after)), len(xs(before)))
                assert len(after) > len(before) and rescue.mesh_defects(me) == (0, 0, 0)
        finally:
            bpy.data.meshes.remove(me)


def _ball(radius: float, name: str):
    import bmesh
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=48, v_segments=24, radius=radius)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return me


@pytest.mark.parametrize("scale", [0.01, 1.0, 100.0])
def test_a_rebuilt_part_s_plug_stops_under_the_skin_not_at_the_far_wall(scale):
    """A part rebuilt after the mirror is plugged under the body's skin along its root's axis.
    A wide root whose middle is already under the skin (a shoulder pad, a pouch, a tail lying
    on a thigh) plugs in only its own depth: it never runs on to the body's far wall (measured:
    a shoulder pad's plug reached the crotch, a tail's went through the thigh - inside the
    body, it shows when the body moves). A root standing off the skin still goes down under
    it. At any size."""
    from forge_bpy import rescue
    body = _ball(scale, "plug_body")
    shell = _ball(1.3 * scale, "plug_shell")
    pieces = []
    try:
        tree = rescue._tree_of(body)
        co = np.array([v.co[:] for v in body.vertices]) / scale
        pm = rescue.extract(body, co[:, 2] > 0.75, grow_rings=0, name="plug_wide", inward=True, into=tree)
        pieces.append(pm)
        pz = np.array([v.co[2] for v in pm.vertices]) / scale
        root_z, r = pm["forge_plug"][2] / scale, pm["forge_plug"][6] / scale
        assert pm["forge_plug"][5] > 0.99, list(pm["forge_plug"])            # (its axis: up, into the part)
        assert pz.min() >= root_z - 1.3 * r and pz.min() > -0.2, (pz.min(), root_z, r)
        cs = np.array([v.co[:] for v in shell.vertices]) / (1.3 * scale)
        pm = rescue.extract(shell, cs[:, 2] > 0.95, grow_rings=0, name="plug_off", inward=True, into=tree)
        pieces.append(pm)
        pz = np.array([v.co[2] for v in pm.vertices]) / scale
        root_z = pm["forge_plug"][2] / scale
        assert root_z > 1.0 and pz.min() < 1.0 and pz.min() > 0.0, (root_z, pz.min())
        # a root wider than the body is thick (a shield on a forearm, a cape on the legs): its
        # plug stays inside the body, shallower, never out through the far side
        flat = _ball(scale, "plug_flat")
        pieces.append(flat)
        flat.transform(__import__("mathutils").Matrix.Diagonal((1.0, 1.0, 0.25, 1.0)))
        flat.update()
        tree = rescue._tree_of(flat)
        cf = np.array([v.co[:] for v in flat.vertices]) / scale
        pm = rescue.extract(flat, cf[:, 2] > 0.2, grow_rings=0, name="plug_thin", inward=True, into=tree)
        pieces.append(pm)
        pts = [v.co.copy() for v in pm.vertices][int(pm["forge_plug_first"]):]
        eps = 1e-5 * pm["forge_plug"][6]
        assert pts and all(rescue._parity_inside(tree, q, eps) for q in pts), len(pts)
    finally:
        for m in pieces + [body, shell]:
            bpy.data.meshes.remove(m)


def _held(side: str, monkeypatch):
    """The test zoo's weapon_in_hand (a sword gripped in the right hand: the plan rebuilds the hand
    with the sword, it has no clean cut), planned for `side` and run with the remesher stand-in.
    (the run's record, the result mesh, the original kept, the rebuilt region on it)."""
    import zoo_baseline as ZB

    from forge_bpy import density, retopo
    monkeypatch.setattr(retopo, "_qr_part", _sym_qr())
    ob, _info = ZB.generator("weapon_in_hand")()
    S = ZB.as_forge_body(ob)
    S.plan_parts(recompute=True, side=side)
    rb = density.read_rebuild(ob.data)
    ob.name = "Body_low"
    ob["forge_role"], ob["forge_part"] = "low", "Body"
    src = ob.data.copy()
    src.use_fake_user = True
    r = _run(dict(ARGS, symmetry=side))["parts"]["Body"]
    return r, ob.data, src, (rb > 0) if rb is not None else np.zeros(len(src.vertices), bool)


def _place_area(me, src, region, band) -> float:
    """The area of `me` standing where the original holds only the part (`region`): faces whose
    centre's nearest original point belongs to the part, farther than `band` from its root."""
    from forge_bpy import retopo
    co = retopo._co(src)
    kd = _kd(co)
    ev = np.array([e.vertices[:] for e in src.edges], np.int64)
    root = np.unique(ev[region[ev[:, 0]] != region[ev[:, 1]]].ravel())
    root = root[region[root]]
    kr = _kd(co[root])
    total = 0.0
    for f in me.polygons:
        j = kd.find(f.center)[1]
        if region[j] and kr.find(co[j])[2] > band:
            total += f.area
    return total


@pytest.mark.parametrize("side", ["left", "right", "auto"])
def test_a_part_that_holds_skin_comes_back_once_and_the_other_side_keeps_its_own(monkeypatch, side):
    """A sword gripped in one hand: the plan rebuilds the hand with the sword (no clean cut), so
    the part holds skin the mirror also makes. Mirrored from the free hand's side (left, or
    Best), the mirror's bare hand where the gripping hand is would double it: that copy is cut
    away and the part joined in its place - the result there is one skin (its area as the
    original's, within 8%; with the copy left it was 16% more), never two, and no opening is
    left. Mirrored from the gripping side (right), the mirror would copy the cut's
    patched root over the other hand: that hand is rebuilt from the original, so no limb loses
    its end."""
    from forge_bpy import rescue, retopo
    r, me, src, region = _held(side, monkeypatch)
    try:
        assert region.any()
        assert r.get("open_edges", 0) == 0 and r.get("bad_edges", 0) == 0, r
        assert rescue.mesh_defects(me)[:2] == (0, 0)
        recs = {j["name"]: j for j in r.get("rebuilt", [])}
        assert all(j.get("rung") for j in recs.values()), recs
        edge = retopo._median_edge(me)
        a0 = _place_area(src, src, region, retopo.REBUILD_NEAR * edge)
        a1 = _place_area(me, src, region, retopo.REBUILD_NEAR * edge)
        assert a1 <= 1.08 * a0, (round(a1 / a0, 3), recs)
        co_o = retopo._co(src)
        # the free hand's place, mirrored from the gripping hand's: the original's points there
        # all lie on the result (within a quad edge)
        tree = retopo._faces_tree(me, np.ones(len(me.polygons), bool))
        kd = _kd(co_o)
        mirror_of_part = np.zeros(len(co_o), bool)
        for i in np.flatnonzero(region):
            mirror_of_part[kd.find((-co_o[i, 0], co_o[i, 1], co_o[i, 2]))[1]] = True
        other = mirror_of_part & ~region
        assert other.sum() > 50
        off = retopo._dist(tree, co_o[other])
        assert float(np.percentile(off, 95)) < edge and float(off.max()) < 3 * edge, \
            (round(float(np.percentile(off, 95)) / edge, 3), round(float(off.max()) / edge, 3), recs)
        if side == "right":
            assert any(n.endswith("side as it was") for n in recs), recs
    finally:
        _free(src)
        bpy.ops.wm.read_homefile(use_empty=True)
