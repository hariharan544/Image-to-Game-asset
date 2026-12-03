"""Step 4: a small one-sided part with no clean cut no longer stops the mirror.

The bull with a thin strap leaving its left flank and looping back onto it (joined to the body
at both ends: no clean cut) asks for the mirror from either side. The body is mirrored from the
half without the strap, and the strap is rebuilt on its own from the unmirrored original and
joined back - kept only when every check passes; else the result is, bit for bit, what the run
made before the rule (the strap stops the mirror), with a row saying why. A no-clean-cut part on
the middle line never stops the mirror; big ones, a limb whose twin differs and a region the
limb guard refused still do. The same decisions and points at any scale and hash seed."""
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

bpy = pytest.importorskip("bpy")

from test_retopo_shape import _rows_of, _run, _stand_in_qr  # noqa: E402

HERE = Path(__file__).resolve().parent
if str(HERE.parent / "blender_addon") not in sys.path:
    sys.path.insert(0, str(HERE.parent / "blender_addon"))       # (the add-on's steps plan the parts)
STRAP_R = 0.014                       # the fixture's strap radius (bodies.bull, strap_r)
# a budget whose body quads are finer than the strap is wide (at 12,000 the strap is under two
# quads across, its second root finds no body faces to weld to and the join is refused)
ARGS = {"target_tris": 20000, "qr_timeout": 5, "carve": False, "shape_check": False}


def _scaled_qr(scale: float = 1.0):
    """The stand-in remesher (test_retopo_shape._stand_in_qr) for the model scaled by `scale`,
    run on the mesh brought back to the size it has at scale 1 and then scaled again: Blender's
    QuadriFlow refuses a mesh whose edges are a few thousandths of a millimetre long (as the
    bull's are at 1/100), where the add-on's remesher works at any size."""
    import bmesh
    from mathutils import Matrix

    from forge_bpy import retopo

    def qr(obj, quads, args, timeout):
        yield 0.0
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        bmesh.ops.scale(bm, vec=(1.0 / scale,) * 3, verts=bm.verts)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=2.5e-4)
        bmesh.ops.dissolve_degenerate(bm, dist=2.5e-4, edges=bm.edges)
        bm.to_mesh(obj.data)
        bm.free()
        obj.data.update()
        ok = retopo._quadriflow(obj, max(int(quads * 2), 200), {"symmetry_x": False, "preserve_hard_edges": False})
        if scale != 1.0:
            obj.data.transform(Matrix.Scale(scale, 4))
            obj.data.update()
        return ok
    return qr


class _Replay:
    """The stand-in remesher, recorded at scale 1 and played back at another scale. QuadriFlow
    is chaotic: an input that differs by float noise (scaling a mesh by 100 and back moves its
    points by 1e-7 of its size), or a budget one quad apart (a count rounded down from 8648.99
    or 8649.01), gives another mesh. The add-on's remesher is outside Forge; what Forge controls
    is what it hands the remesher and what it does with the result. So each call at another
    scale must hand over the same mesh (within a millionth of the model's size, scaled back) and
    the same budget (within one quad), and gets the scale-1 result, scaled."""

    def __init__(self):
        self.calls: list = []
        self.scale = None

    def remesher(self, scale: float):
        real = _scaled_qr(scale)
        self.scale, n = scale, [0]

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
            assert co.shape == co1.shape and np.abs(co - co1).max() <= 1e-6 * size, (scale, i, co.shape, co1.shape)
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


def _strap_bull(side: str, scale: float = 1.0, strap: int = 1):
    """The bull with the strap on +X (left), planned for `side` as the panel plans it, then
    named as the run sees it. (ob, plan, steps module, the original mesh kept)."""
    import bodies
    import zoo_baseline as ZB
    ob = bodies.bull(strap=strap)
    if scale != 1.0:
        ob.data.transform(__import__("mathutils").Matrix.Scale(scale, 4))
        ob.data.update()
    S = ZB.as_forge_body(ob)
    plan = dict(S.plan_parts(recompute=True, side=side))
    rows = S.plan_rows()
    ob.name = "Body_low"
    ob["forge_role"], ob["forge_part"] = "low", "Body"
    src = ob.data.copy()
    src.use_fake_user = True
    return ob, plan, rows, src


def _wrapped(rows) -> list:
    """Plan rows as the panel draws them (stages_late._wrapped, 44 wide)."""
    import importlib
    late = importlib.import_module("forge_send.stages_late")
    return [t for line in rows for _i, t in late._wrapped("NONE", line, first="   ", rest="     ")]


def _strap_off(src, result) -> np.ndarray:
    """Distance from every original strap point (the plan's forge_rebuild region) to the result."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree

    from forge_bpy import density
    ids = density.read_rebuild(src)
    co = np.array([v.co[:] for v in src.vertices])[ids > 0]
    tree = BVHTree.FromPolygons([v.co[:] for v in result.vertices], [tuple(p.vertices) for p in result.polygons])
    return np.array([tree.find_nearest(Vector(p))[3] for p in co])


def _run_strap(side: str, monkeypatch, scale: float = 1.0, qr=None):
    from forge_bpy import retopo
    monkeypatch.setattr(retopo, "_qr_part", qr or _stand_in_qr())
    ob, plan, prows, src = _strap_bull(side, scale)
    r = _run(dict(ARGS, symmetry=side))["parts"]["Body"]
    return ob, plan, prows, src, r


def test_the_strap_is_rebuilt_after_the_mirror_from_either_side(monkeypatch):
    """M1: Right asked (the strap lies on the half not kept) and Left asked (it lies on the
    asked half: mirrored from the right, said in one row). The body comes out mirrored, the
    strap is there (95% of its original points within half its radius of the new mesh - a
    collapsed strap stands about a radius off - all within its radius; the run's own check
    within REBUILD_FIT of its quad edge), the mesh clean, every row 44 wide at most. Both runs
    mirror from the right: the very same mesh. Best takes the right, and says why in one row."""
    from forge_bpy import rescue, retopo
    got = {}
    for side in ("right", "left"):
        ob, plan, prows, src, r = _run_strap(side, monkeypatch)
        try:
            assert plan["extra_l"] == "with the body (no clean cut): rebuilt after the mirror", plan
            assert "forge_mirror_blocked" not in src, src.get("forge_mirror_blocked")
            if side == "right":
                best = retopo.best_side(src.copy())
                assert best[0] == "right" and best[1].endswith("on the left"), best    # (a bump, or a part)
                assert len(f"Best: {best[0]} ({best[1]})") <= 44
            assert max(len(t) for t in _wrapped(prows)) <= 44, prows
            rows = _rows_of(r)
            text = " ".join(" ".join(rows).split())
            assert ob.get("forge_symmetry_x") and r["fit_target"]["mirror"] == "right", (r["fit_target"], rows)
            assert "not mirrored" not in text.lower() and "rebuild_refused" not in r, rows
            (j,) = r["rebuilt"]
            assert j["name"] == "extra_l" and (j["joint"] == "fused" or j["joint"].startswith("welded W")), j
            assert j["fit"]["p95"] <= retopo.REBUILD_FIT[0] and j["fit"]["max"] <= retopo.REBUILD_FIT[1], j
            assert j["join"]["min_angle"] >= rescue.MIN_JOINT_ANGLE and not j["join"]["flipped"], j
            assert "the left extra part: rebuilt after the mirror" in text, rows
            off = _strap_off(src, ob.data)
            # (collapsed, most of it would stand about a radius off; missing, more than that. Its
            # roots stand off most: the union's crease where the original had a fillet)
            assert np.percentile(off, 95) <= 0.5 * STRAP_R and off.max() <= STRAP_R, (off.max(), np.percentile(off, 95))
            assert rescue.mesh_defects(ob.data) == (0, 0, 0) and not r["stacked"], r
            assert r["tris_after"] <= ARGS["target_tris"] * retopo.REBUILD_OVER, r["tris_after"]
            assert max(len(t) for t in rows) <= 44, rows
            got[side] = (r, rows, np.array([v.co[:] for v in ob.data.vertices]))
        finally:
            src.use_fake_user = False
            bpy.data.meshes.remove(src)
    (rl, rows_l, co_l), (rr, rows_r, co_r) = got["left"], got["right"]
    assert rl["mirror_side"]["used"] == "right" and rl["mirror_side"]["parts"] == ["extra_l"], rl["mirror_side"]
    assert "Mirrored from right: left extra part is on left" in " ".join(" ".join(rows_l).split()), rows_l
    assert "mirror_side" not in rr and not any("Mirrored from" in t for t in rows_r), rows_r
    assert co_l.shape == co_r.shape and np.array_equal(co_l, co_r)


@pytest.mark.parametrize("gate", ["shape", "join"])
def test_a_failed_check_keeps_todays_unmirrored_result_bit_for_bit(monkeypatch, gate):
    """M2: a check forced to fail (the rebuilt strap's shape, or its join's corners). Nothing of
    the try is kept: the mesh is, bit for bit, what the run makes from the plan as it was before
    the rule (the strap stops the mirror), with one row more saying why."""
    from forge_bpy import density, retopo
    if gate == "shape":
        monkeypatch.setattr(retopo, "_part_fit", lambda *a, **k: {"p95": 9.0, "max": 9.0, "near": 0})
        why = "its rebuilt shape is off the original"
    else:
        monkeypatch.setattr(retopo, "_join_faults",
                            lambda *a, **k: ("its join has needle-thin or flipped faces", {"min_angle": 1.0}))
        why = "its join has needle-thin or flipped faces"
    out = []
    for rule in ("new", "old"):
        monkeypatch.setattr(retopo, "_qr_part", _stand_in_qr())
        ob, _plan, _prows, src = _strap_bull("right")
        try:
            if rule == "old":            # the plan before the rule: the strap stops the mirror
                density.write_rebuild(ob.data, np.zeros(len(ob.data.vertices), np.int32))
                ob.data["forge_mirror_blocked"] = "extra_l"
            r = _run(dict(ARGS, symmetry="right"))["parts"]["Body"]
            fit = density.read_fit_src(ob.data)
            out.append((r, _rows_of(r), np.array([v.co[:] for v in ob.data.vertices]),
                        [tuple(p.vertices) for p in ob.data.polygons], fit))
        finally:
            src.use_fake_user = False
            bpy.data.meshes.remove(src)
    (r, rows, co, faces, fit), (r0, rows0, co0, faces0, fit0) = out
    assert not r["fit_target"]["mirror"] and r["rebuild_refused"]["why"] == why, r.get("rebuild_refused")
    assert co.shape == co0.shape and np.array_equal(co, co0) and faces == faces0
    assert np.array_equal(fit, fit0)
    extra = [k for k in r["split_kept"] if k not in r0["split_kept"]]
    assert extra == [f"the left extra part: not rebuilt cleanly after the mirror ({why})"], r["split_kept"]
    assert "not mirrored: the left extra part could not be cut off" in r["split_kept"], r["split_kept"]
    assert max(len(t) for t in rows) <= 44, rows


@pytest.mark.parametrize("shift", [0.0, 0.02])
def test_a_part_on_the_middle_line_does_not_stop_the_mirror(monkeypatch, shift):
    """M3: the dorsal fin (a thin part on the middle line, its own mirror image, no clean cut)
    is kept with the body and the mirror goes on: no block, its row says the mirror keeps it,
    and the run mirrors the body with nothing to rebuild. The same with the body standing off
    X = 0 by 2% of its size: the run mirrors across the body's own middle, and the plan reads
    what the mirror keeps across that plane too (across X = 0 the centred fin looked one-sided:
    blocked at 1%, at 2% 'rebuilt' over its own mirror image and refused)."""
    import bodies_zoo as Z
    import zoo_baseline as ZB
    from mathutils import Matrix

    from forge_bpy import density, rescue, retopo
    monkeypatch.setattr(retopo, "_qr_part", _stand_in_qr())
    ob, _info = Z.ZOO["dorsal_fin"]()
    try:
        if shift:
            co = np.array([v.co[:] for v in ob.data.vertices])
            ob.data.transform(Matrix.Translation((shift * float(np.ptp(co, axis=0).max()), 0.0, 0.0)))
            ob.data.update()
        S = ZB.as_forge_body(ob)
        plan = dict(S.plan_parts(recompute=True, side="right"))
        kept = [n for n, w in plan.items() if "no clean cut" in str(w)]
        assert kept and all(plan[n] == "with the body (no clean cut): the mirror keeps it" for n in kept), plan
        assert "forge_mirror_blocked" not in ob.data and density.read_rebuild(ob.data) is None, plan
        assert max(len(t) for t in _wrapped(S.plan_rows())) <= 44
        ob.name = "Body_low"
        ob["forge_role"], ob["forge_part"] = "low", "Body"
        r = _run(dict(ARGS, symmetry="right"))["parts"]["Body"]
        assert ob.get("forge_symmetry_x") and r["fit_target"]["mirror"] == "right", r.get("split_kept")
        assert "rebuilt" not in r and rescue.mesh_defects(ob.data) == (0, 0, 0)
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)


def _fake_strap(ob):
    """The strap as the finder's only region (taken from the plan's own rebuild mask)."""
    from forge_bpy import density
    idx = np.flatnonzero(density.read_rebuild(ob.data) > 0)
    return [{"name": "extra_l", "kind": "extra", "thin": True, "cut_ok": True, "vert_idx": idx, "width": 2 * STRAP_R,
             "thickness": 2 * STRAP_R, "chain": [(0, 0, 0)] * 6, "verts": len(idx), "ring": None}]


@pytest.mark.parametrize("case", ["big", "twin", "guard"])
def test_what_stopped_the_mirror_before_still_does(monkeypatch, case):
    """M4: a big one-sided part with no clean cut (one_wing's wing, 19% of the body), the same
    small strap when it is a limb whose twin differs, or a region the limb guard refused: the
    body is still not mirrored, said in the plan's row, and nothing is planned for a rebuild."""
    import bodies_zoo as Z
    import zoo_baseline as ZB
    from forge_bpy import appendages, density, limb_guard, parts
    if case == "big":
        ob, _info = Z.ZOO["one_wing"]()
        S = ZB.as_forge_body(ob)
        name, row = "back_extra_l", "with the body (no clean cut): body NOT mirrored"
    else:
        import bodies
        ob = bodies.bull(strap=1)
        S = ZB.as_forge_body(ob)
        S.plan_parts(recompute=True, side="right")
        fake = _fake_strap(ob)
        monkeypatch.setattr(appendages, "from_object", lambda *a, **k: fake)
        name = "extra_l"
        if case == "twin":
            monkeypatch.setattr(parts, "twin_root", lambda *a, **k: True)
            row = "with the body (one of a pair, its twin differs): body NOT mirrored"
        else:
            monkeypatch.setattr(limb_guard.Guard, "check", lambda self, m, what: (False, limb_guard.WHY_GROUND))
            row = S.IGNORED + limb_guard.WHY_GROUND + ": body NOT mirrored"
    try:
        for side in ("left", "right"):
            plan = dict(S.plan_parts(recompute=True, side=side))
            assert plan[name] == row, (side, plan)
            assert name in str(ob.data.get("forge_mirror_blocked")), (side, ob.data.get("forge_mirror_blocked"))
            assert density.read_rebuild(ob.data) is None, side
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)


def _cut_and_strap_bull(side: str):
    """The strap on the left (+X) and the tail's root moved off the middle to the right (its
    cut's lid wholly on the right half), planned for `side`, then named as the run sees it."""
    import bodies
    import zoo_baseline as ZB
    ob = bodies.bull(strap=1, tail_side=-0.30, tail_root_dx=-0.25 * bodies.BULL_RUMP)
    S = ZB.as_forge_body(ob)
    plan = dict(S.plan_parts(recompute=True, side=side))
    rows = S.plan_rows()
    ob.name = "Body_low"
    ob["forge_role"], ob["forge_part"] = "low", "Body"
    return ob, S, plan, rows


def test_a_cut_on_the_other_half_stops_the_mirror_in_the_plan_and_the_run(monkeypatch):
    """Review: the strap on the left and a planned cut (the tail's) whose lid lies on the right
    leave no half to mirror from: the run cannot rebuild the strap. The plan says so ('body NOT
    mirrored', never 'rebuilt after the mirror'), the run does not mirror, and its rows say what
    each half holds - never that the strap could not be cut off. The result is, bit for bit,
    the run of the plan before the rule (the strap stops the mirror)."""
    from forge_bpy import density, rescue, retopo
    got = {}
    for side in ("right", "left", "old"):
        monkeypatch.setattr(retopo, "_qr_part", _stand_in_qr())
        ob, S, plan, prows = _cut_and_strap_bull("right" if side == "old" else side)
        if side == "old":                   # the plan before the rule: the strap stops the mirror
            density.write_rebuild(ob.data, np.zeros(len(ob.data.vertices), np.int32))
            ob.data["forge_mirror_blocked"] = "extra_l"
        else:
            assert plan["extra_l"] == S.LID_ROW, plan
            assert "rebuilt after the mirror" not in " ".join(prows), prows
            assert "forge_mirror_blocked" not in ob.data, ob.data.get("forge_mirror_blocked")
            assert max(len(t) for t in _wrapped(prows)) <= 44, prows
        r = _run(dict(ARGS, symmetry="right" if side == "old" else side))["parts"]["Body"]
        rows = _rows_of(r)
        got[side] = (r, np.array([v.co[:] for v in ob.data.vertices]), [tuple(p.vertices) for p in ob.data.polygons],
                     density.read_fit_src(ob.data))
        if side == "old":
            continue
        text = " ".join(" ".join(rows).split())
        other = {"right": "left", "left": "right"}[side]
        assert not ob.get("forge_symmetry_x") and not r["fit_target"]["mirror"], rows
        assert "could not be cut off" not in text and "rebuilt" not in r and "rebuild_refused" not in r, rows
        assert f"not mirrored from the {other} either:" in text and "the left extra part" in text, rows
        assert ("not mirrored: the left extra part lies on the left half" in text) == (side == "left"), rows
        assert rescue.mesh_defects(ob.data) == (0, 0, 0) and max(len(t) for t in rows) <= 44, rows
    (r, co, faces, fit), (_r0, co0, faces0, fit0) = got["right"], got["old"]
    assert co.shape == co0.shape and np.array_equal(co, co0) and faces == faces0 and np.array_equal(fit, fit0)


def test_another_block_stops_the_mirror_for_a_small_part_too():
    """Review: a small one-sided part with no clean cut (the tail, beside a thick strap) next to
    another part that stops the mirror (the strap, joined to the body in two places). The body
    is not mirrored, so the small part is not planned for a rebuild: its row says 'body NOT
    mirrored' like the other's, and both are what stops the mirror (the run's input)."""
    import bodies
    import zoo_baseline as ZB
    from forge_bpy import density
    ob = bodies.bull(strap=1, strap_r=0.05, strap_scale=1.3)
    try:
        S = ZB.as_forge_body(ob)
        plan = dict(S.plan_parts(recompute=True, side="right"))
        small = [n for n, w in plan.items() if str(w).startswith("with the body (no clean cut)")]
        assert small and all(plan[n] == "with the body (no clean cut): body NOT mirrored" for n in small), plan
        blocked = str(ob.data.get("forge_mirror_blocked"))
        assert all(n in blocked for n in small) and len(blocked.split(",")) > len(small), (blocked, plan)
        assert density.read_rebuild(ob.data) is None and "rebuilt" not in " ".join(S.plan_rows()), plan
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)


def _mirroring_qr():
    """The stand-in remesher that, like Quad Remesher with its symmetry on (forge_symmetry_x),
    makes the result symmetric: the strap on +X is gone from what it gives back (a rebuilt
    piece is remeshed as it is)."""
    from forge_bpy import density
    base = _stand_in_qr()

    def qr(obj, quads, args, timeout):
        if obj.get("forge_symmetry_x") and "_rebuild" not in obj.name:
            density.symmetrize(obj.data, "right")
        return (yield from base(obj, quads, args, timeout))
    return qr


@pytest.mark.parametrize("case", ["rescued", "lost"])
def test_auto_says_a_part_is_lost_only_when_it_is(monkeypatch, case):
    """Review, Symmetry 'auto': the remesher mirrors the body by itself and drops the strap.
    'rescued': the thin-part rescue puts it back (a single point of a root's crease stands
    more than a quad edge off): the strap is there, nothing is rebuilt again, no row says it
    was lost. 'lost': the shape check lets the loss pass (neither the rescue nor the run
    without the mirror steps in): the strap is rebuilt and kept, or the row says it is lost -
    and then it really is missing from the result."""
    import bodies
    import zoo_baseline as ZB
    from forge_bpy import rescue, retopo
    monkeypatch.setattr(retopo, "_qr_part", _mirroring_qr())
    ob = bodies.bull(strap=1)
    S = ZB.as_forge_body(ob)
    plan = dict(S.plan_parts(recompute=True, side=""))
    assert plan["extra_l"] == S.AUTO_REBUILT_ROW, plan
    ob.name = "Body_low"
    ob["forge_role"], ob["forge_part"] = "low", "Body"
    ob["forge_symmetry_x"] = True                      # (Quad Remesher's own mirror, as for a centred body)
    src = ob.data.copy()
    src.use_fake_user = True
    try:
        args = dict(ARGS, symmetry="auto", shape_check=True)
        if case == "lost":
            args.update(shape_max_lost=1.0, face_max_lost=1.0)
        r = _run(args)["parts"]["Body"]
        rows = _rows_of(r)
        text = " ".join(" ".join(rows).split())
        off = _strap_off(src, ob.data)
        there = np.percentile(off, 95) <= 0.5 * STRAP_R
        said_lost = "the left extra part: lost in the remesh, not rebuilt" in text
        assert said_lost == (not there), (np.percentile(off, 95) / STRAP_R, rows, r.get("rebuilt"))
        if case == "rescued":
            assert there and "rebuilt" not in r, (r.get("rebuilt"), rows)
        else:
            (j,) = r["rebuilt"]
            assert j["was"]["p95"] > retopo.REBUILD_FIT[0] and (j["kept"] == there), j
        assert rescue.mesh_defects(ob.data) == (0, 0, 0) and max(len(t) for t in rows) <= 44, rows
    finally:
        src.use_fake_user = False
        bpy.data.meshes.remove(src)


SEED_RUN = r"""
import sys, json
sys.path[:0] = [{wt!r} + "/blender_addon", {wt!r} + "/blender_scripts", {wt!r} + "/tests"]
import numpy as np
import test_mirror_rebuild as M
from test_retopo_shape import _run
from forge_bpy import retopo
retopo._qr_part = M._scaled_qr(1.0)
ob, plan, rows, src = M._strap_bull("right")
r = _run(dict(M.ARGS, symmetry="right"))["parts"]["Body"]
np.save({out!r}, np.array([v.co[:] for v in ob.data.vertices]))
print("RESULT " + json.dumps({{"plan": plan, "mirror": r["fit_target"]["mirror"], "rebuilt": r.get("rebuilt"),
                              "kept": r.get("split_kept")}}, sort_keys=True))
"""


def _nearest(pts, other) -> np.ndarray:
    """Each point's distance to the nearest point of `other` (the order of the points aside)."""
    from mathutils.kdtree import KDTree
    t = KDTree(len(other))
    for i, q in enumerate(other):
        t.insert(q, i)
    t.balance()
    return np.array([t.find(q)[2] for q in pts])


def test_the_same_decisions_and_points_at_any_scale_and_hash_seed(monkeypatch, tmp_path):
    """M5: the strap bull at 1/100 and 100 times its size, and in two processes with other hash
    seeds: the same plan, the same decisions (mirrored from the right, the strap rebuilt) and
    the same points (scaled back, within a millionth of the model's size). At another scale the
    remesher gets what it got at x1 and gives back its x1 result, scaled (_Replay).

    Known limit, measured: the weld lays its joint band on the NEAREST point of the original,
    which jumps between the body and the part where a smoothed point sits as near to both (the
    crease at the root); float noise of 1e-7 decides it. So at another scale the points within
    a few edges of the strap's roots stand up to a third of the strap's radius apart (both
    results pass every check), every other point lies where it lay at x1, and the points come
    in another order there (compared here order-free)."""
    from forge_bpy import density
    res = {}
    replay = _Replay()
    strap = None
    for scale in (1.0, 0.01, 100.0):
        ob, plan, _prows, src, r = _run_strap("right", monkeypatch, scale, replay.remesher(scale))
        try:
            if strap is None:
                strap = np.array([v.co[:] for v in src.vertices])[density.read_rebuild(src) > 0]
            res[scale] = (plan, r["fit_target"]["mirror"], [j["joint"] for j in r.get("rebuilt", [])],
                          r.get("split_kept"), np.array([v.co[:] for v in ob.data.vertices]) / scale,
                          len(ob.data.polygons))
        finally:
            src.use_fake_user = False
            bpy.data.meshes.remove(src)
    base = res[1.0]
    size = float(np.ptp(base[4], axis=0).max())
    assert base[1] == "right" and base[2], base[:4]
    away = _nearest(base[4], strap) > 6 * STRAP_R          # (not within a few edges of the strap)
    for scale in (0.01, 100.0):
        got = res[scale]
        assert got[:4] == base[:4], (scale, got[:4], base[:4])
        assert got[4].shape == base[4].shape and got[5] == base[5], scale
        off = _nearest(base[4], got[4])
        assert off[away].max() <= 1e-6 * size, (scale, off[away].max() / size)
        assert off.max() <= STRAP_R, (scale, off.max() / STRAP_R)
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
    assert d0 == d1 and d0["mirror"] == "right" and d0["plan"] == base[0], (d0, d1)
    assert c0.shape == c1.shape == base[4].shape and np.array_equal(c0, c1)
    assert np.abs(c0 - base[4]).max() <= 1e-6 * size
