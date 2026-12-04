"""Step 4: a one-sided part with no clean cut never stops the mirror.

The bull with a thin strap leaving its left flank and looping back onto it (joined to the body
at both ends: no clean cut) asks for the mirror from either side. The strap is cut out of the
body, its roots patched, the body mirrored from the side asked, and the strap rebuilt on its own
from the unmirrored original and joined back down its ladder. A no-clean-cut part on the middle
line is kept by the mirror. A big part, a limb whose twin differs, a planned cut on the other
half or a second one-sided part no longer stop the mirror either: only the body itself, its
parts off, not symmetric does (tests/test_mirror_always.py has the rule's own tests: the bull
with a face and a tail on its leg, several parts, failures down the ladder, scale and seeds)."""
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
    asked half: cut out, its roots patched, the body mirrored from the left all the same). The
    body comes out mirrored from the side asked, the strap is there (95% of its original points
    within half its radius of the new mesh - a collapsed strap stands about a radius off - all
    within its radius), joined by a rung of the ladder with its own row, the mesh clean, every
    row 44 wide at most. Best measures the halves with the strap off: alike, the left."""
    from forge_bpy import rescue, retopo
    for side in ("right", "left"):
        ob, plan, prows, src, r = _run_strap(side, monkeypatch)
        try:
            assert plan["extra_l"] == "with the body (no clean cut): rebuilt after the mirror", plan
            assert "forge_mirror_blocked" not in src, src.get("forge_mirror_blocked")
            if side == "right":
                best = retopo.best_side(src.copy())
                assert best == ("left", "both halves alike"), best
            assert max(len(t) for t in _wrapped(prows)) <= 44, prows
            rows = _rows_of(r)
            assert ob.get("forge_symmetry_x") and r["fit_target"]["mirror"] == side, (r["fit_target"], rows)
            assert r["mirror_side"] == {"asked": side, "used": side, "why": "as asked"}, r["mirror_side"]
            assert f"    Mirrored from {side}: as asked" in rows, rows
            (j,) = r["rebuilt"]
            assert j["name"] == "extra_l" and j["rung"] in retopo.RUNG_WORDS, j
            assert f"    Left extra part: {retopo.RUNG_WORDS[j['rung']]}" in rows, rows
            off = _strap_off(src, ob.data)
            assert np.percentile(off, 95) <= 0.5 * STRAP_R and off.max() <= STRAP_R, (off.max(), np.percentile(off, 95))
            assert rescue.mesh_defects(ob.data) == (0, 0, 0) and not r["stacked"], r
            assert r["tris_after"] <= ARGS["target_tris"] * retopo.REBUILD_OVER, r["tris_after"]
            assert max(len(t) for t in rows) <= 44, rows
        finally:
            src.use_fake_user = False
            bpy.data.meshes.remove(src)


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
def test_a_part_no_longer_stops_the_mirror(monkeypatch, case):
    """M4 (the rule before: these stopped the mirror): a big one-sided part with no clean cut
    (one_wing's wing, 19% of the body) is rebuilt after the mirror; the small strap when it is
    a limb whose twin differs is rebuilt as a one-sided bump; a region the limb guard refused
    stays with the body, and the body's own measure decides the mirror over it - not mirrored
    only when the body, with it, is not symmetric, said in the body's own row."""
    import bodies_zoo as Z
    import zoo_baseline as ZB
    from forge_bpy import appendages, density, limb_guard, parts
    if case == "big":
        ob, _info = Z.ZOO["one_wing"]()
        S = ZB.as_forge_body(ob)
        name, row = "back_extra_l", S.REBUILT_ROW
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
            row = S.BUMP_ROW
        else:
            monkeypatch.setattr(limb_guard.Guard, "check", lambda self, m, what: (False, limb_guard.WHY_GROUND))
            row = S.IGNORED + limb_guard.WHY_GROUND
    try:
        for side in ("left", "right"):
            plan = dict(S.plan_parts(recompute=True, side=side))
            assert plan[name] == row, (side, plan)
            blocked = str(ob.data.get("forge_mirror_blocked", ""))
            if case == "guard":
                # (kept with the body, the strap makes it lopsided: the body's measure says so)
                assert blocked.startswith("not symmetric") == plan.get("the body", "").startswith("NOT mirrored, ")
            else:
                assert not blocked and "the body" not in plan, (side, plan)
                assert density.read_rebuild(ob.data) is not None and (density.read_rebuild(ob.data) > 0).any()
            assert max(len(t) for t in _wrapped(S.plan_rows())) <= 44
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


def test_a_cut_on_the_other_half_is_patched_and_mirrored(monkeypatch):
    """Review (the rule before: no half was clean, not mirrored): the strap on the left and a
    planned cut (the tail's) whose lid lies on the right. Lids no longer decide: each root's
    opening is patched into the surface round it, the body is mirrored from the side asked,
    the tail joined back and the strap rebuilt - every part there, the mesh clean."""
    from forge_bpy import rescue
    for side in ("right", "left"):
        monkeypatch.setattr(__import__("forge_bpy").retopo, "_qr_part", _stand_in_qr())
        ob, S, plan, prows = _cut_and_strap_bull(side)
        assert plan["extra_l"] == S.REBUILT_ROW and "forge_mirror_blocked" not in ob.data, plan
        assert max(len(t) for t in _wrapped(prows)) <= 44, prows
        r = _run(dict(ARGS, symmetry=side))["parts"]["Body"]
        rows = _rows_of(r)
        assert ob.get("forge_symmetry_x") and r["fit_target"]["mirror"] == side, rows
        assert [j["name"] for j in r["rebuilt"]] == ["extra_l"], r["rebuilt"]
        assert r.get("joints") or r.get("separate_parts"), r.keys()
        assert rescue.mesh_defects(ob.data) == (0, 0, 0) and max(len(t) for t in rows) <= 44, rows
        bpy.ops.wm.read_homefile(use_empty=True)


def test_two_one_sided_parts_with_no_clean_cut_are_both_rebuilt():
    """Review (the rule before: one stopped the mirror for both): a thick strap (joined to the
    body in two places) and the tail beside it, both one-sided with no clean cut. Neither stops
    the mirror: both are planned for a rebuild after it, the body not blocked."""
    import bodies
    import zoo_baseline as ZB
    from forge_bpy import density
    ob = bodies.bull(strap=1, strap_r=0.05, strap_scale=1.3)
    try:
        S = ZB.as_forge_body(ob)
        plan = dict(S.plan_parts(recompute=True, side="right"))
        rebuilt = [n for n, w in plan.items() if w in (S.REBUILT_ROW, S.BUMP_ROW)]
        assert len(rebuilt) >= 2 and "forge_mirror_blocked" not in ob.data, plan
        names = set(dict(ob.data.get("forge_rebuild_names") or {}).values())
        assert set(rebuilt) <= names and (density.read_rebuild(ob.data) > 0).any(), (rebuilt, names)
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


def test_auto_mirrors_a_symmetric_body_and_rebuilds_its_part(monkeypatch):
    """Review, Symmetry 'auto' (the rule before: the remesher mirrored by itself and a lost
    part was rebuilt only if the shape check saw it): the body, its strap off, is symmetric,
    so it is cut, mirrored from the cleaner half and welded as for a side asked, then fitted to
    the body as it is: the strap is there, its row says how it was joined, the side and why in
    one row."""
    import bodies
    import zoo_baseline as ZB
    from forge_bpy import rescue, retopo
    monkeypatch.setattr(retopo, "_qr_part", _mirroring_qr())
    ob = bodies.bull(strap=1)
    S = ZB.as_forge_body(ob)
    plan = dict(S.plan_parts(recompute=True, side="auto"))
    assert plan["extra_l"] == S.REBUILT_ROW and "forge_mirror_blocked" not in ob.data, plan
    ob.name = "Body_low"
    ob["forge_role"], ob["forge_part"] = "low", "Body"
    src = ob.data.copy()
    src.use_fake_user = True
    try:
        r = _run(dict(ARGS, symmetry="auto"))["parts"]["Body"]
        rows = _rows_of(r)
        assert ob.get("forge_symmetry_x") and r["mirror_side"]["used"] in retopo.SIDES, (r.get("mirror_side"), rows)
        assert f"    Mirrored from {r['mirror_side']['used']}: {r['mirror_side']['why']}" in rows, rows
        (j,) = r["rebuilt"]
        assert j["name"] == "extra_l" and f"    Left extra part: {retopo.RUNG_WORDS[j['rung']]}" in rows, (j, rows)
        off = _strap_off(src, ob.data)
        assert np.percentile(off, 95) <= 0.5 * STRAP_R, np.percentile(off, 95) / STRAP_R
        assert rescue.mesh_defects(ob.data) == (0, 0, 0) and max(len(t) for t in rows) <= 44, rows
    finally:
        src.use_fake_user = False
        bpy.data.meshes.remove(src)
