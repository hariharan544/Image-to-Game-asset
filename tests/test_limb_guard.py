"""The limb guard (forge_bpy.limb_guard): a veto on every region Forge cuts off, keeps as a row,
paints with fewer quads or makes rigid.

Measured on the test zoo's bodies against their ground truth: the ground contacts are the
feet, hooves, the snake's coil and the tentacle tips; a region that reaches the ground or is
the body itself is refused with its reason, a tail is not; the verdicts do not change at x0.01
and x100. Then the Step 4 plan: what the guard refuses is not cut, not painted, does not stop
the mirror when the mirror leaves it as it is, and the panel lists it under its own heading.
"""

import sys
from pathlib import Path

import pytest

bpy = pytest.importorskip("bpy")
HERE = Path(__file__).resolve().parent
for _p in (HERE, HERE.parent / "blender_scripts", HERE.parent / "blender_addon"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))


def _zoo(name, **kw):
    import bodies_zoo as Z
    return Z.ZOO[name](**kw)


def _truth(info, *names):
    import numpy as np
    lab, labels = info["truth"], info["labels"]
    return np.isin(lab, [labels.index(n) for n in names])


def _guard(ob, scale: float = 1.0):
    """The guard of a body measured in world space, optionally scaled about the origin."""
    import numpy as np

    from forge_bpy import limb_guard, parts
    arr = parts.MeshArrays(ob.data)
    arr.to_world(np.array(ob.matrix_world) @ np.diag([scale, scale, scale, 1.0]))
    return limb_guard.Guard(arr=arr)


def _owners(g, info) -> list:
    """The zoo owner each ground contact lies on (its most common label)."""
    import numpy as np
    lab, labels = info["truth"], info["labels"]
    return [labels[int(np.bincount(lab[c]).argmax())] for c in g.clusters]


@pytest.mark.parametrize("name, owners", [
    ("two_tails", ["leg_l", "leg_r"]),                         # a biped: two feet
    ("quadruped", ["leg_bl", "leg_br", "leg_fl", "leg_fr"]),   # four hooves
    ("naga", ["snake"]),                                       # one coil on the ground
    ("tentacles", None),                                       # every tentacle tip touches
])
def test_ground_contacts_are_the_feet(name, owners):
    from forge_bpy import limb_guard
    ob, info = _zoo(name)
    try:
        g = _guard(ob)
        found = _owners(g, info)
        if owners is None:
            assert len(found) >= 3 and all(o.startswith("tentacle") for o in found), found
        else:
            assert sorted(found) == owners, found
        assert g.standing
        # one implementation for Step 4 and the rig card: the module function says the same
        assert [c.tolist() for c in limb_guard.ground_clusters(ob.data)] == [c.tolist() for c in g.clusters]
        assert info["labels"][info["truth"][g.seed]] == "body"            # the trunk, not a limb
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)


def test_legs_and_the_body_are_refused_the_tail_is_not_at_any_scale():
    """A quadruped: each leg reaches the ground, the trunk is the body itself, the tail is a
    part. The same verdicts at x0.01 and x100 (every threshold is a ratio of a measured size)."""
    from forge_bpy import limb_guard as LG
    ob, info = _zoo("quadruped")
    try:
        legs = [_truth(info, n) for n in ("leg_bl", "leg_br", "leg_fl", "leg_fr")]
        tail = _truth(info, "tail")
        body = _truth(info, "body")
        base = None
        for s in (1.0, 0.01, 100.0):
            g = _guard(ob, s)
            got = ([g.check(m, "row") for m in legs] + [g.check(m, "cut") for m in legs]
                   + [g.check(tail, "cut"), g.check(body, "row"), g.check(tail, "paint")])
            assert all(v == (False, LG.WHY_GROUND) for v in got[:8]), got[:8]
            assert got[8] == (True, "") and got[10] == (True, ""), got
            assert got[9] == (False, LG.WHY_BODY), got[9]
            seen = (got, [c.tolist() for c in g.clusters], g.seed)
            assert base is None or seen == base, s
            base = seen
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)


def test_a_region_that_cuts_a_leg_off_or_is_too_big_is_refused():
    """A band round the thigh holds no foot, but taking it away leaves the foot cut off from
    the body; both arms with the head are more than one part can be (a kept row may be that
    big); the whole body below the shoulders is the body itself."""
    import numpy as np

    from forge_bpy import limb_guard as LG
    ob, info = _zoo("two_tails")
    try:
        g = _guard(ob)
        z = g.arr.co[:, 2]
        leg = _truth(info, "leg_l")
        zl = z[leg]
        thigh = leg & (z > np.percentile(zl, 60)) & (z < np.percentile(zl, 75))
        assert g.check(thigh, "cut") == (False, LG.WHY_CUT_OFF)
        big = _truth(info, "arm_l", "arm_r") | (_truth(info, "body") & (z > 0.8 * g.H))
        share = float(g.area[big].sum()) / g.body_area
        assert 0.15 < share < 0.35, share
        assert g.check(big, "cut") == (False, LG.WHY_SHARE.format(share, 0.15))
        assert g.check(big, "row") == (True, "")
        assert g.check(_truth(info, "body"), "row") == (False, LG.WHY_BODY)
        # a hand is not a terminal until the rig context verifies it: a small cut there goes ahead
        arm = _truth(info, "arm_r")
        hand = arm & (g.arr.co[:, 0] < np.percentile(g.arr.co[arm, 0], 15))
        assert g.check(hand, "cut") == (True, "")
        assert g.check(np.nonzero(_truth(info, "tail_l"))[0], "cut") == (True, "")      # indices work too
        with pytest.raises(ValueError):
            g.check(hand, "carve")
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)


def test_marks_and_verified_markers_are_terminals_and_nothing_is_guessed():
    """bodies.biped with its tail: only the feet are terminals unless the director marks a
    point or the rig context's joint check verifies a hand. The tail is accepted until a mark
    sits on it; a region holding a verified hand is refused."""
    import numpy as np

    import bodies
    from forge_bpy import appendages, joints, limb_guard as LG, parts
    ob = bodies.biped(tail=True)
    try:
        me = ob.data
        kinds = [k for k, _v in LG.terminals(me)]
        assert kinds == ["ground", "ground"], kinds
        apps = appendages.from_object(ob, joints.estimate(ob))
        tail = next(a for a in apps if a["kind"] == "tail")
        g = LG.Guard(me)
        assert g.check(tail["vert_idx"], "cut") == (True, "")
        one = parts.one_sided_parts(me)
        assert one.any() and g.check(one == 1, "cut") == (True, "")
        tip = np.asarray(tail["chain"][-1])
        assert LG.check(me, tail["vert_idx"], "cut", terminals=[("mark", tip)])[0] is False
        assert LG.Guard(me, marks=[("tail tip", tip)]).check(tail["vert_idx"], "cut") == (False, LG.WHY_MARK)
        co = bodies.coords(me)
        hand = co[:, 0] < co[:, 0].min() + 0.1                     # the right hand's tip (-X)
        g2 = LG.Guard(me, verified={"hand_r": co[np.argmin(co[:, 0])]})
        assert g2.check(hand, "cut") == (False, LG.WHY_LIMB_END.format("hand r"))
        assert [k for k, _v in LG.terminals(me, verified={"hand_r": co[np.argmin(co[:, 0])]})] == \
            ["ground", "ground", "hand_r"]
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)


def _table(legs: int, spike: bool = False):
    """A slab on `legs` thin legs, or (spike) a ball balanced on a needle: a body that does not
    stand on feet (more than 6 ground contacts / none big enough)."""
    import math

    import bmesh
    from mathutils import Matrix
    bpy.ops.wm.read_homefile(use_empty=True)
    bm = bmesh.new()
    if spike:
        bmesh.ops.create_uvsphere(bm, u_segments=32, v_segments=16, radius=0.5,
                                  matrix=Matrix.Translation((0, 0, 0.8)))
        bmesh.ops.create_cone(bm, cap_ends=True, segments=8, radius1=0.004, radius2=0.004, depth=0.5,
                              matrix=Matrix.Translation((0, 0, 0.25)))
    else:
        bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Translation((0, 0, 0.5)) @ Matrix.Diagonal((2.0, 1.0, 0.2, 1)))
        for i in range(legs):
            a = 2 * math.pi * i / legs
            bmesh.ops.create_cone(bm, cap_ends=True, segments=12, radius1=0.04, radius2=0.04, depth=0.42,
                                  matrix=Matrix.Translation((0.85 * math.cos(a), 0.4 * math.sin(a), 0.21)))
    me = bpy.data.meshes.new("t")
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new("Table", me)
    bpy.context.scene.collection.objects.link(ob)
    mod = ob.modifiers.new("v", "REMESH")
    mod.mode, mod.voxel_size = "VOXEL", 0.012
    dg = bpy.context.evaluated_depsgraph_get()
    ob.data = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    ob.modifiers.remove(mod)
    return ob


@pytest.mark.parametrize("legs, spike", [(8, False), (0, True)])
def test_a_body_that_does_not_stand_allows_only_small_cuts(legs, spike):
    """No ground contact, or more than 6: only cuts up to 5% of the body go ahead (a kept row
    keeps its own allowance)."""
    import numpy as np

    from forge_bpy import limb_guard as LG
    ob = _table(legs, spike)
    try:
        g = _guard(ob)
        assert not g.standing and (len(g.clusters) > LG.MAX_GROUND if legs else not g.clusters), len(g.clusters)
        co = g.arr.co
        d = np.linalg.norm(co - co[np.argmax(co[:, 2])], axis=1)        # caps round the top
        o = np.argsort(d, kind="stable")
        acc = np.cumsum(g.area[o]) / g.body_area
        small = d <= d[o[np.searchsorted(acc, 0.02)]]
        big = d <= d[o[np.searchsorted(acc, 0.08)]]
        assert g.check(small, "cut") == (True, "")
        ok, why = g.check(big, "cut")
        assert not ok and why.startswith("the body does not stand"), why
        assert g.check(big, "row") == (True, "")
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)


def _plan(name, side, **kw):
    import zoo_baseline as ZB
    ob, info = _zoo(name, **kw)
    S = ZB.as_forge_body(ob)
    if side == "auto":
        S.prepare_maps(0.8, recompute=True, side="auto")
    else:
        S.plan_parts(recompute=True, side=side)
    return ob, info, S


def test_the_plan_does_not_cut_both_legs_off_a_one_winged_body():
    """one_wing: the finder's 'extra' holds both legs and a third of the body. The plan used to
    cut it; now it is ignored with its reason, nothing on the legs is cut, and it does not stop
    the mirror (mirrored, the legs stay legs): only the wing still does."""
    import numpy as np

    from forge_bpy import density
    ob, info, S = _plan("one_wing", "left")
    try:
        plan = dict(ob["forge_plan"])
        assert plan["extra"] == S.IGNORED + "it reaches the ground: a leg or what the body stands on", plan
        ids = density.read_split(ob.data)
        assert ids is None or not ids[_truth(info, "leg_l", "leg_r")].any()
        assert ob.data.get("forge_mirror_blocked") == "back_extra_l"
        rows = S.plan_rows()
        assert rows[-2:] == [S.IGNORED_HEAD, "extra part: it reaches the ground: a leg or what the body stands on"], rows
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)


def test_the_plan_keeps_the_legs_and_the_head_of_a_four_legged_body():
    """quadruped with loose and buried shells: its back legs found as 'snout' are ignored (they
    reach the ground), the 'horn' painted over the head and neck is the body itself (no lighter
    paint there); the tail is still cut."""
    ob, info, S = _plan("quadruped", "auto", shells=2)
    try:
        plan = dict(ob["forge_plan"])
        assert plan["snout_l"].startswith(S.IGNORED + "it reaches the ground") and \
            plan["snout_r"] == plan["snout_l"], plan
        assert plan["horn_l"] == S.IGNORED + "it is the body itself (it holds its thickest part)", plan
        assert plan["snout"].startswith("separate"), plan
        assert "horn_l" not in list((ob.data.get("forge_horn_plan") or {}).get("names", [])), plan
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)
