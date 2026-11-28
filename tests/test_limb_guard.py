"""The limb guard (forge_bpy.limb_guard): a veto on every region Forge cuts off, keeps as a row,
paints with fewer quads, makes rigid, rigs as a chain or names as a part.

Measured on the test zoo's bodies against their ground truth: the ground contacts are the
feet, hooves, the snake's coil and the tentacle tips, whichever way the body faces; a region
that reaches the ground or is the body itself is refused with its reason, a tail is not; a row
kept as it is and a chain are not refused for what the body stands on; the verdicts do not
change at x0.01 and x100; a guard is never changed by a check. Then the Step 4 plan: what the
guard refuses is not cut, not painted, does not stop the mirror when the mirror leaves it as it
is, and the panel lists it under its own heading; today's good cuts still go ahead; the run's
own one-sided cut and Step 8's chains ask the guard the same way. The sword cut that takes part
of the right arm (weapon_in_hand) is still open: a strict expected failure until the ring
verdict and the ledger stop proposing it.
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


def _guard(ob, scale: float = 1.0, yaw: float = 0.0):
    """The guard of a body measured in world space, optionally scaled about the origin and
    turned `yaw` degrees about the vertical."""
    import math

    import numpy as np

    from forge_bpy import limb_guard, parts
    c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    turn = np.array([[c, -s, 0, 0], [s, c, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1.0]])
    arr = parts.MeshArrays(ob.data)
    arr.to_world(np.array(ob.matrix_world) @ turn @ np.diag([scale, scale, scale, 1.0]))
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


def test_ground_contacts_and_the_seed_do_not_depend_on_which_way_the_body_faces():
    """chibi's feet stand 0.043 of its height apart: contacts gathered on a grid merged them
    into one when the body was turned 30 or 45 degrees. Gathered by distance, the same two
    contacts and the same trunk seed come out at every turn (the seed's rays turn with the body)."""
    ob, info = _zoo("chibi")
    try:
        base = None
        for yaw in (0.0, 30.0, 45.0, -17.0):
            g = _guard(ob, yaw=yaw)
            seen = ([c.tolist() for c in g.clusters], g.seed)
            assert sorted(_owners(g, info)) == ["leg_l", "leg_r"], (yaw, _owners(g, info))
            assert base is None or seen == base, yaw
            base = seen
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)


def test_legs_and_the_body_are_refused_the_tail_is_not_at_any_scale():
    """A quadruped: each leg reaches the ground (no cut, no lighter paint, not a part of its own;
    kept as it is a leg is fine: that takes nothing away), the trunk is the body itself, the tail
    is a part. The same verdicts at x0.01 and x100 (every threshold is a ratio of a measured
    size). A check never changes the guard it is asked through."""
    from forge_bpy import limb_guard as LG
    ob, info = _zoo("quadruped")
    try:
        legs = [_truth(info, n) for n in ("leg_bl", "leg_br", "leg_fl", "leg_fr")]
        tail = _truth(info, "tail")
        body = _truth(info, "body")
        base = None
        for s in (1.0, 0.01, 100.0):
            g = _guard(ob, s)
            got = ([g.check(m, "part") for m in legs] + [g.check(m, "cut") for m in legs]
                   + [g.check(tail, "cut"), g.check(body, "row"), g.check(tail, "paint")]
                   + [g.check(m, "row") for m in legs])
            assert all(v == (False, LG.WHY_GROUND) for v in got[:8]), got[:8]
            assert got[8] == (True, "") and got[10] == (True, ""), got
            assert got[9] == (False, LG.WHY_BODY), got[9]
            assert all(v == (True, "") for v in got[11:]), got[11:]
            seen = (got, [c.tolist() for c in g.clusters], g.seed)
            assert base is None or seen == base, s
            base = seen
        # terminals given for one call are that call's: the shared guard keeps its own
        g = _guard(ob)
        assert LG.check(None, legs[0], "cut", terminals=[], guard=g) == (True, "")
        assert g.check(legs[0], "cut") == (False, LG.WHY_GROUND)
        assert [k for k, _c, _g in g.terms] == ["ground"] * 4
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
        for kind in ("paint", "rigid", "part", "chain"):
            assert g.check(thigh, kind) == (False, LG.WHY_ACROSS), kind
        assert g.check(thigh, "row") == (True, "")          # kept as it is: nothing is taken
        # a closed band round the chest kept as a row (a belt): nothing is taken either
        body = _truth(info, "body")
        zb = z[body]
        chest = body & (z > np.percentile(zb, 70)) & (z < np.percentile(zb, 74))
        assert g.check(chest, "row") == (True, "")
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


@pytest.mark.parametrize("name, part, verdicts", [
    # a tentacle the body stands on: no cut, not a part of its own, but kept as it is and rigged
    ("tentacles", "tentacle_6", {"cut": "ground", "part": "ground", "row": "", "chain": ""}),
    ("naga", "snake", {"cut": "ground", "row": "", "chain": ""}),          # the coil, 53% of the body
    ("skirt", "skirt", {"row": "", "chain": "across"}),                    # fused round both legs
    ("cape", "cape", {"row": "", "cut": "share"}),                         # 45% of the body, not the trunk
])
def test_rows_and_chains_are_not_refused_for_what_the_body_stands_on(name, part, verdicts):
    """Keeping a region as it is takes nothing away, so a row is refused only when it is the
    body itself: not for touching the ground, not for running round a leg, not for its size.
    A chain is refused when it lies across a leg, not for reaching the ground."""
    from forge_bpy import limb_guard as LG
    ob, info = _zoo(name)
    try:
        g = _guard(ob)
        m = _truth(info, part)
        share = float(g.area[m].sum()) / g.body_area
        want = {"": (True, ""), "ground": (False, LG.WHY_GROUND), "across": (False, LG.WHY_ACROSS),
                "share": (False, LG.WHY_SHARE.format(share, LG.ONE_PART))}
        assert {k: g.check(m, k) for k in verdicts} == {k: want[v] for k, v in verdicts.items()}
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)


def test_step8_rigs_the_tentacles_and_not_a_tail_across_the_legs():
    """Step 8 (place_joints) asks the guard before it rigs a chain: a tentacle the body stands on
    keeps its chain; bat_wings' 'tail' (the hips and both thighs) is refused as lying across a
    leg, so no tail chain is rigged over the legs."""
    import numpy as np

    import zoo_baseline as ZB
    from forge_bpy import appendages, joints, limb_guard as LG
    for name, kept, refused in (("tentacles", "tail", None), ("bat_wings", None, "tail")):
        ob, info = _zoo(name)
        try:
            S = ZB.as_forge_body(ob)
            apps = appendages.from_object(ob, joints.estimate(ob))
            keep, ignored = S._guarded_parts(ob, apps)
            names = [a["name"] for a in keep]
            if kept:
                a = next(a for a in apps if a["name"] == kept)
                assert kept in names and kept not in ignored, ignored
                assert info["labels"][int(np.bincount(info["truth"][a["vert_idx"]]).argmax())].startswith("tentacle")
            if refused:
                assert refused not in names and ignored[refused] == "not a part (ignored): " + LG.WHY_ACROSS, ignored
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


@pytest.mark.parametrize("side", ["left", "right"])
def test_the_plan_does_not_cut_both_legs_off_a_one_winged_body(side):
    """one_wing: the finder's 'extra' holds both legs and a third of the body. The plan used to
    cut it; now it is ignored with its reason, nothing on the legs is cut, and it does not stop
    the mirror (mirrored, the legs stay legs): only the wing still does, from either side."""
    from forge_bpy import density
    ob, info, S = _plan("one_wing", side)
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


def test_a_leg_found_as_a_part_without_a_clean_cut_does_not_stop_the_mirror():
    """bird_wings with an AI-like surface: the legs no longer match exactly, so the finder
    reports the right leg as a one-sided part it cannot cut. It is a leg (it reaches the ground),
    not a part: the plan keeps it with the body, and as the mirror leaves a leg as it is (its twin
    is there), the body is still mirrored."""
    ob, info, S = _plan("bird_wings", "left", blend=0.03, noise=0.004)
    try:
        plan = dict(ob["forge_plan"])
        assert plan["extra"] == S.IGNORED + "it reaches the ground: a leg or what the body stands on", plan
        assert "forge_mirror_blocked" not in ob.data, ob.data.get("forge_mirror_blocked")
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)


@pytest.mark.parametrize("name, cut, ignored", [
    ("two_tails", ["tail", "tail2"], {}),
    ("dragon", ["extra2"], {"extra": "it lies across a leg: a foot would be cut off from the body"}),
    ("held_staff", ["back_extra_r"], {"back_extra": "it lies across a leg: a foot would be cut off from the body"}),
])
def test_the_plan_still_makes_todays_good_cuts(name, cut, ignored):
    """The guard takes nothing good away: two_tails' two tails, the dragon's tail and the staff
    in held_staff's hand are still cut at their root (each holds no limb); the regions over the
    hips and thighs the finder also reported are named ignored, with their reason."""
    import numpy as np

    from forge_bpy import density
    ob, info, S = _plan(name, "left")
    try:
        plan = dict(ob["forge_plan"])
        ids = density.read_split(ob.data)
        names = {v: int(k) for k, v in dict(ob.data.get("forge_split_names") or {}).items()}
        for n in cut:
            assert plan[n] == "separate (cut at its root)", plan
            region = ids == names[n]
            for limb in info["limbs"]:
                t = _truth(info, limb)
                assert float((region & t).sum()) < 0.05 * t.sum(), (n, limb)
        for n, why in ignored.items():
            assert plan[n] == S.IGNORED + why, plan
        assert not np.any([str(v).startswith(S.IGNORED) for k, v in plan.items() if k not in ignored]), plan
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="open (moved to U6 with U4's ring verdict; the guard's own hand "
                   "protection waits for WP9's verified hand markers): the one-sided cut of the sword "
                   "takes 17% of the right arm, and the guard does not guess hands")
def test_the_sword_cut_does_not_take_the_arm():
    """weapon_in_hand mirrored from the left: no region the plan cuts holds 5% or more of a limb.
    Today one_sided_parts grows the sword's cut into the forearm (17% of arm_r) and the guard has
    no terminal there (hands are terminals only once verified). It turns into a pass, and the
    marker must go, when the ring verdict refuses the cut through the hand or the ledger cuts
    only the mirror's island."""
    from forge_bpy import density
    ob, info, S = _plan("weapon_in_hand", "left")
    try:
        ids = density.read_split(ob.data)
        held = {}
        if ids is not None:
            for k in sorted(set(ids.tolist()) - {0}):
                for limb in info["limbs"]:
                    t = _truth(info, limb)
                    share = float(((ids == k) & t).sum() / t.sum())
                    if share >= 0.05:
                        held[(k, limb)] = round(share, 3)
        assert not held, held
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)


def test_the_runs_own_one_sided_cut_asks_the_guard(monkeypatch):
    """A body that never had a plan, mirrored from the left: the run looks for one-sided parts
    itself (retopo._qr_one). One that reaches the ground is not cut, the body is not mirrored,
    and the one 'not mirrored' row gives the guard's reason; nothing is left on the mesh."""
    import numpy as np

    from forge_bpy import common, density, limb_guard as LG, retopo
    from test_retopo_shape import _body_with_tail
    o = _body_with_tail()
    co = np.array([v.co[:] for v in o.data.vertices])
    foot = co[:, 2] < co[:, 2].min() + 0.15                  # where the ball stands on the ground

    def one_sided(me, taken=None, **kw):
        return foot.astype(np.int32)
    monkeypatch.setattr(density, "one_sided_parts", one_sided)

    def qr(obj, quads, args, timeout):
        yield 0.0
        return retopo._quadriflow(obj, max(int(quads * 2), 600), {})
    monkeypatch.setattr(retopo, "_qr_part", qr)
    gen = retopo._run_qr({"target_tris": common.tri_count(o), "qr_timeout": 5, "symmetry": "left",
                          "carve": False, "shape_check": False, "split_thin": False})
    try:
        while True:
            next(gen)
    except StopIteration as stop:
        rep = stop.value
    r = rep["parts"]["Body"]
    rows = [w for w in r.get("split_kept", []) if "not mirrored" in w]
    assert rows == [f"not mirrored: a one-sided part was not cut ({LG.WHY_GROUND})"], r.get("split_kept")
    assert not o.get("forge_symmetry_x")
    assert "forge_mirror_blocked" not in o.data
    v = np.array([x.co[:] for x in o.data.vertices])
    assert v[:, 0].max() > 1.8                                # the one-sided tail is still there
