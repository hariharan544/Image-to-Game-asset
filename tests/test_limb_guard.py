"""The limb guard (forge_bpy.limb_guard): a veto on every region Forge cuts off, keeps as a row,
paints with fewer quads, makes rigid, rigs as a chain or names as a part.

Measured on the test zoo's bodies against their ground truth, and on hand-built bodies whose
right verdict is known: the ground contacts are the feet, hooves, the snake's coil and the
tentacle tips, whichever way the body faces, also when a leg ends in a point; a body lying on
its back does not stand; a region that reaches the ground, cuts a leg off (also a leg made as a
shell of its own) or is the body itself is refused with its reason, a tail is not; a cut that
runs across the body (a sash, a band round the chest or the neck, above the trunk seed as below
it) is refused; a row kept as it is and a chain are not refused for what the body stands on;
the verdicts and the grown terminals do not change at x0.01 and x100 or when the body is turned;
a guard is never changed by a check. Then the Step 4 plan: what the guard refuses is not cut,
not painted, does not stop the mirror when the mirror leaves it as it is, still loses the face's
strict tolerance as before the guard, and the panel lists it under its own heading; today's good
cuts still go ahead; the run's own one-sided cut and Step 8's chains ask the guard the same way.
The sword cuts that take part of the right arm (weapon_in_hand, weapon_up) are still open: strict
expected failures until the ring verdict and the ledger stop proposing them.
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


def test_a_region_that_runs_across_the_body_is_refused():
    """A part joins the body only at its root. sash_diagonal's sash holds the trunk seed and has
    both feet on one side of it, so the search from the deepest point it leaves free still finds
    them; but taking it away leaves the right arm and half the trunk loose. Bands round the chest
    and the neck above the seed cut the body in two the same way, while the same bands below the
    seed already cut the legs off. Kept as rows they are fine; the tails are still parts."""
    import numpy as np

    from forge_bpy import limb_guard as LG
    ob, info = _zoo("sash_diagonal")
    try:
        g = _guard(ob)
        sash = _truth(info, "sash")
        assert sash[g.seed]                       # the seed lies on the sash, flat on the trunk
        loose = g._cut_off(sash)
        assert 0.2 < loose < 0.4, loose           # the right arm and the upper trunk on that side
        assert g.check(sash, "cut") == (False, LG.WHY_SPLIT.format(loose))
        assert g.check(sash, "paint") == (False, LG.WHY_BAND.format(loose))
        assert g.check(sash, "rigid") == (False, LG.WHY_BAND.format(loose))
        assert g.check(sash, "row") == (True, "")
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)
    ob, info = _zoo("two_tails")
    try:
        g = _guard(ob)
        co, H = g.arr.co, g.H
        z = co[:, 2]
        lab, labels = info["truth"], info["labels"]
        zs = z[g.seed]
        arms = _truth(info, "arm_l", "arm_r")
        za, zt = float(z[arms].min()), float(z[arms].max())
        assert za - zs > 0.05 * H, (za - zs) / H  # room for a band between the seed and the arms
        # the neck: the narrowest slice of the body above the arms
        body = _truth(info, "body")
        levels = [zt + k * 0.01 * H for k in range(1, 15)]
        neck = min(levels, key=lambda zz: float(np.ptp(co[body & (np.abs(z - zz) < 0.005 * H), 0])))
        bands = {"chest": np.abs(z - 0.5 * (zs + za)) < 0.01 * H, "neck": np.abs(z - neck) < 0.01 * H}
        for name, band in bands.items():
            assert not band[g.seed] and set(np.unique(lab[band]).tolist()) == {labels.index("body")}, name
            loose = g._cut_off(band)
            assert loose > 0.02, (name, loose)
            assert g.check(band, "cut") == (False, LG.WHY_SPLIT.format(loose)), name
            assert g.check(band, "row") == (True, ""), name
        below = np.abs(z - (zs - 0.1 * H)) < 0.01 * H
        assert g.check(below, "cut") == (False, LG.WHY_CUT_OFF)
        for t in ("tail_l", "tail_r"):
            assert g._cut_off(_truth(info, t)) == 0.0 and g.check(_truth(info, t), "cut") == (True, ""), t
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)


def test_grown_terminals_do_not_depend_on_which_way_the_body_faces_or_its_scale():
    """A terminal is grown by the limb's own radius, measured with rays that turn with the body:
    the grown hooves of the quadruped and feet of the biped are the same vertices at every turn
    about the vertical and at x0.01 and x100 (parts.thickness sets the rays on a sole out from
    world X, which grew a hoof by 50 vertices at 45 degrees). So a region right at the edge of a
    grown foot gets one verdict, however the body is turned."""
    import numpy as np
    for name in ("quadruped", "two_tails"):
        ob, info = _zoo(name)
        try:
            base = None
            for yaw, s in ((0.0, 1.0), (30.0, 1.0), (45.0, 1.0), (135.0, 1.0), (0.0, 0.01), (0.0, 100.0)):
                g = _guard(ob, s, yaw)
                grown = [np.nonzero(t[2])[0].tolist() for t in g.terms]
                radii = [round(g.radius(t[1]) / g.H, 6) for t in g.terms]
                if base is None:
                    base = (grown, radii)
                    ev = g.arr.ev
                    inside = np.any([t[2] for t in g.terms], axis=0)
                    edge = np.zeros(g.n, bool)                    # the ring just outside a grown foot
                    edge[ev[inside[ev[:, 0]] != inside[ev[:, 1]]].ravel()] = True
                    edge &= ~inside
                    want = g.check(edge, "cut")
                else:
                    assert (grown, radii) == base, (name, yaw, s, radii, base[1])
                    assert g.check(edge, "cut") == want, (name, yaw, s)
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


def _table(legs: int):
    """A slab on `legs` thin legs (voxel-remeshed into one shell)."""
    import math

    import bmesh
    from mathutils import Matrix
    bpy.ops.wm.read_homefile(use_empty=True)
    bm = bmesh.new()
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


def _blobs(elems, res: float = 0.025, turn=None):
    """One shell meshed from metaball balls [(centre, size, name)], triangulated, optionally turned
    (a 4x4 Matrix). Returns the mesh and each vertex's owner: the ball it lies closest to,
    relative to that ball's size."""
    import bmesh
    import numpy as np
    mb = bpy.data.metaballs.new("mb")
    mb.resolution, mb.threshold = res, 0.6
    o = bpy.data.objects.new("mb", mb)
    bpy.context.scene.collection.objects.link(o)
    for p, r, _name in elems:
        e = mb.elements.new(type="BALL")
        e.co, e.radius, e.stiffness = p, r, 2.0
    me = bpy.data.meshes.new_from_object(o.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    bpy.data.objects.remove(o)
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    co = np.array([v.co[:] for v in me.vertices])
    cen = np.array([p for p, _r, _n in elems], float)
    rad = np.array([r for _p, r, _n in elems], float)
    names = np.array([n for _p, _r, n in elems], object)
    own = names[np.argmin(np.linalg.norm(co[:, None, :] - cen[None], axis=2) / rad, axis=1)]
    if turn is not None:
        me.transform(turn)
    return me, own


def _limb(a, b, r0, r1, n, name):
    """Balls along a straight limb from a to b, their size going from r0 to r1."""
    import numpy as np
    a, b = np.asarray(a, float), np.asarray(b, float)
    return [(tuple(a + (b - a) * i / n), r0 + (r1 - r0) * i / n, name) for i in range(n + 1)]


def _biped(legs=(True, True), shins: float = 0.12):
    """A blob biped about 1.9 high, its sole at z 0 when the shins do not end in a point: a
    trunk, a head, both arms straight out, and the legs asked for (left at +X). `shins` is the
    size of the balls at the bottom of each shin (a small one: a leg that ends in a point)."""
    el = [((0, 0, 1.1), 0.42, "body"), ((0, 0, 0.85), 0.36, "body"), ((0, 0, 1.75), 0.24, "head")]
    el += _limb((0.3, 0, 1.3), (0.95, 0, 1.3), 0.13, 0.1, 10, "arm_l") + \
        _limb((-0.3, 0, 1.3), (-0.95, 0, 1.3), 0.13, 0.1, 10, "arm_r")
    for x, on in ((1, legs[0]), (-1, legs[1])):
        if on:
            el += _limb((0.18 * x, 0, 0.7), (0.2 * x, 0, 0.12), 0.17, shins, 12, "leg_l" if x > 0 else "leg_r")
    return el


def _object(me, name="Body"):
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    return o


@pytest.mark.parametrize("legs", [8, 0])
def test_a_body_that_does_not_stand_allows_only_small_cuts(legs):
    """More than 6 contacts (a slab on 8 legs), or resting on its trunk (a ball lying on the
    ground: its one contact lies under it): only cuts up to 5% of the body go ahead (a kept
    row keeps its own allowance)."""
    import numpy as np

    from forge_bpy import limb_guard as LG
    if legs:
        ob = _table(legs)
    else:
        bpy.ops.wm.read_homefile(use_empty=True)
        me, _own = _blobs([((0, 0, 0.5), 0.5, "body")], res=0.03)
        ob = _object(me)
    try:
        g = _guard(ob)
        if legs:
            assert len(g.clusters) > LG.MAX_GROUND, len(g.clusters)
        else:
            assert len(g.clusters) == 1 and g._under_trunk(g.clusters[0])
        assert not g.standing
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


def _mid_sized(g, m) -> bool:
    """The region covers more than the 5% a body that does not stand may lose, less than one part."""
    from forge_bpy import limb_guard as LG
    share = float(g.area[m].sum()) / g.body_area
    return LG.NOT_STANDING_CUT < share < LG.ONE_PART


def test_legs_that_end_in_a_point_stand_and_a_body_lying_on_its_back_does_not():
    """Shins tapering to a point touch the ground with very little surface: still one contact
    per leg (a crumb is less than four quads of the finest export), so the legs are refused.
    The same biped standing on round feet lets an arm be cut (until the rig context verifies
    the hands, an arm is protected only by the size cap); lying on its back, it rests on its
    trunk and does not stand, so the arm is refused (no cut above 5%), a hand still is not."""
    import math

    import numpy as np
    from mathutils import Matrix

    from forge_bpy import limb_guard as LG
    bpy.ops.wm.read_homefile(use_empty=True)
    el = _biped(legs=(False, False))
    for x, name in ((1, "leg_l"), (-1, "leg_r")):        # long shins tapering to a point
        el += _limb((0.18 * x, 0, 0.7), (0.2 * x, 0, 0.35), 0.17, 0.12, 6, name) + \
            _limb((0.2 * x, 0, 0.35), (0.2 * x, 0, -0.4), 0.07, 0.012, 16, name)
    me, own = _blobs(el, res=0.012)
    try:
        g = _guard(_object(me))
        assert sorted(str(own[c[0]]) for c in g.clusters) == ["leg_l", "leg_r"], [own[c[0]] for c in g.clusters]
        # each point touches less than 0.1% of the surface (the minimum a contact used to need)
        assert max(float(g.area[c].sum()) for c in g.clusters) < 0.001 * g.body_area
        assert g.standing
        assert g.check(own == "leg_l", "cut") == (False, LG.WHY_GROUND)
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)
    for lying in (False, True):
        bpy.ops.wm.read_homefile(use_empty=True)
        me, own = _blobs(_biped(), turn=Matrix.Rotation(math.radians(-90), 4, "X") if lying else None)
        try:
            g = _guard(_object(me))
            arm = own == "arm_r"
            x = g.arr.co[:, 0]
            hand = arm & (x < np.percentile(x[arm], 20))
            assert g.standing is (not lying), [str(own[c[0]]) for c in g.clusters]
            assert _mid_sized(g, arm)
            if lying:
                assert all(g._under_trunk(c) for c in g.clusters)
                ok, why = g.check(arm, "cut")
                assert not ok and why.startswith("the body does not stand"), why
            else:
                assert g.check(arm, "cut") == (True, "")
            assert g.check(hand, "cut") == (True, "")
        finally:
            bpy.ops.wm.read_homefile(use_empty=True)


def test_a_leg_made_as_a_shell_of_its_own_is_protected_above_the_foot():
    """A biped whose left leg is a separate shell pushed into the hip: the foot is a contact, and
    the leg is searched for from its end nearest the trunk. Its upper part (all but the
    foot) and a band round its thigh would take the leg off its foot: refused as a cut and as a
    chain; the whole leg reaches the ground; kept as a row all is fine."""
    import bmesh
    import numpy as np

    from forge_bpy import limb_guard as LG
    bpy.ops.wm.read_homefile(use_empty=True)
    me, own = _blobs(_biped(legs=(False, True)))
    leg, own_leg = _blobs(_limb((0.18, 0, 0.7), (0.2, 0, 0.12), 0.17, 0.12, 12, "leg_l"))
    n0 = len(me.vertices)
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.from_mesh(leg)
    bm.to_mesh(me)
    bm.free()
    try:
        g = _guard(_object(me))
        loose = np.zeros(g.n, bool)
        loose[n0:] = True
        z = g.arr.co[:, 2]
        assert len(g.clusters) == 2 and g.standing
        assert g._main()[g.seed] and not loose[g.seed]
        anchors = g.anchors()
        assert len(anchors) == 1 and loose[next(iter(anchors.values()))]
        # the end nearest the trunk, the hip (not where the thigh merely comes near the belly)
        za = z[next(iter(anchors.values()))]
        assert za > z[loose].min() + 0.8 * float(np.ptp(z[loose])), za
        upper = loose & (z > z[loose].min() + 0.25)
        thigh = loose & (np.abs(z - 0.5) < 0.03)
        assert g.check(loose, "cut") == (False, LG.WHY_GROUND)
        assert g.check(upper, "cut") == (False, LG.WHY_CUT_OFF)
        assert g.check(thigh, "cut") == (False, LG.WHY_CUT_OFF)
        assert g.check(upper, "chain") == (False, LG.WHY_ACROSS)
        assert g.check(upper, "row") == (True, "") and g.check(thigh, "row") == (True, "")
        assert g.check(loose, "chain") == (True, "")            # the whole leg rigged: nothing parted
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
    the mirror (mirrored, the legs stay legs). Nor does the wing, from either side: with no
    clean cut, it is rebuilt from the original after the mirror (nearly all of it in the
    rebuild map, none of it cut)."""
    from forge_bpy import density
    ob, info, S = _plan("one_wing", side)
    try:
        plan = dict(ob["forge_plan"])
        assert plan["extra"] == S.IGNORED + "it reaches the ground: a leg or what the body stands on", plan
        ids = density.read_split(ob.data)
        assert ids is None or not ids[_truth(info, "leg_l", "leg_r")].any()
        assert not ob.data.get("forge_mirror_blocked"), ob.data.get("forge_mirror_blocked")
        wing = _truth(info, "wing_l")
        rb = density.read_rebuild(ob.data)
        assert rb is not None and (rb[wing] > 0).mean() >= 0.95 and (ids is None or not ids[wing].any()), plan
        assert plan["back_extra_l"] == "with the body (no clean cut): rebuilt after the mirror", plan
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


@pytest.mark.parametrize("kw", [{}, {"point": "up"}], ids=["weapon_in_hand", "weapon_up"])
def test_the_sword_cut_does_not_take_the_arm(kw):
    """weapon_in_hand (the sword held out) and weapon_up (held up), mirrored from the left: no
    region the plan cuts holds 5% or more of a limb. Today one_sided_parts grows the sword's cut
    into the forearm (17% and 10% of arm_r) and the guard has no terminal there (hands are
    terminals only once verified; an arm is protected only by the size cap and the one-piece
    rule). The ring verdict (rings.verdict) now refuses the cut through the hand, so neither
    cut takes the arm."""
    from forge_bpy import density
    ob, info, S = _plan("weapon_in_hand", "left", **kw)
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


def test_a_refused_region_still_loses_the_faces_strict_tolerance():
    """quadruped_shells: the joint guess puts the face's strict tolerance (0.35) over half the
    body, and the plan took it off every region the finder reported. The guard refuses the
    'horn' over the head and neck (the body itself) and the back legs found as a snout; those
    regions still lose it as before the guard (no more crease carving, no stricter shape check
    because of a refusal)."""
    import numpy as np

    from forge_bpy import appendages, density, joints
    ob, info, S = _plan("quadruped", "auto", shells=2)
    try:
        me = ob.data
        plan = dict(ob["forge_plan"])
        refused = [n for n, v in plan.items() if str(v).startswith(S.IGNORED)]
        assert {"horn_l", "snout_l", "snout_r"} <= set(refused), plan
        sv = np.empty(len(me.vertices), np.float32)
        me.attributes[density.STRICT_ATTR].data.foreach_get("value", sv)
        apps = {a["name"]: a for a in appendages.from_object(ob, joints.estimate(ob))}
        for n in refused:
            v = np.asarray(apps[n]["vert_idx"], np.int64)
            assert (sv[v] == 1.0).all(), (n, int((sv[v] < 1.0).sum()))
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)


def test_the_runs_own_one_sided_cut_asks_the_guard(monkeypatch):
    """A body that never had a plan, mirrored from the left: the run looks for one-sided parts
    itself (retopo._qr_one). One that reaches the ground is not cut: it stays with the body,
    one row gives the guard's reason, and it never stops the mirror (mirrored from the left as
    asked; the one-sided tail is rebuilt from the original, not copied); nothing is left on
    the mesh."""
    import numpy as np

    from forge_bpy import common, density, limb_guard as LG, retopo
    from test_retopo_shape import _body_with_tail, _qr_keeping_shells
    o = _body_with_tail()
    co = np.array([v.co[:] for v in o.data.vertices])
    foot = co[:, 2] < co[:, 2].min() + 0.15                  # where the ball stands on the ground

    def one_sided(me, taken=None, **kw):
        return foot.astype(np.int32)
    monkeypatch.setattr(density, "one_sided_parts", one_sided)

    def qr(obj, quads, args, timeout):
        yield 0.0
        # (QuadriFlow drops the loose tail cone for some exact inputs; Quad Remesher keeps
        # every shell, as this stand-in does)
        return _qr_keeping_shells(obj, max(int(quads * 2), 600))
    monkeypatch.setattr(retopo, "_qr_part", qr)
    gen = retopo._run_qr({"target_tris": common.tri_count(o), "qr_timeout": 5, "symmetry": "left",
                          "carve": False, "shape_check": False, "split_thin": False})
    try:
        while True:
            next(gen)
    except StopIteration as stop:
        rep = stop.value
    r = rep["parts"]["Body"]
    rows = [w for w in r.get("split_kept", []) if "stays with the body" in w]
    assert rows == [f"a found part stays with the body ({LG.WHY_GROUND})"], r.get("split_kept")
    assert not any("not mirrored" in w for w in r.get("split_kept", [])), r.get("split_kept")
    assert o.get("forge_symmetry_x") and r["mirror_side"]["used"] == "left"
    assert "forge_mirror_blocked" not in o.data
    v = np.array([x.co[:] for x in o.data.vertices])
    assert v[:, 0].max() > 1.8                                # the one-sided tail is still there
    assert v[:, 0].min() > -1.5                               # (and not copied to the other side)
