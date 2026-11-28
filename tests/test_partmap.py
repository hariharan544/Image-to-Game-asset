"""The part map (partmap.py): thickness, the core, parts in one piece, sub-parts, descriptors and
the joint guess's exclusion mask, on the test bodies (bodies.py) and a few zoo bodies
(bodies_zoo.py). Zoo bodies are built at the coarse voxel where that keeps their parts (the
same as test_zoo_bodies), at the zoo's own voxel where small parts (spikes) need it."""

import math
import sys
from pathlib import Path

import numpy as np
import pytest

bpy = pytest.importorskip("bpy")
HERE = Path(__file__).resolve().parent
for _p in (HERE, HERE.parent / "blender_scripts"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from forge_bpy import partmap as PM  # noqa: E402

COARSE = 0.016         # the zoo's coarse voxel (test_zoo_bodies): the same parts in a quarter of the time
FINE = 0.008           # the zoo's own voxel: spikes a few centimetres thick stay apart
_BODIES: dict = {}


def _arrays(me):
    from forge_bpy import parts, sections
    arr = parts.MeshArrays(me)
    return arr.co.copy(), arr.nrm.copy(), sections.tris(arr)


def zoo(name, voxel=COARSE, **kw):
    """(arrays, info, truth, part map) of a zoo body, built once per session (the next body
    clears the scene, so only arrays are kept)."""
    key = (name, voxel, tuple(sorted(kw.items())))
    if key not in _BODIES:
        import bodies_zoo as Z
        ob, info = Z.ZOO[name](voxel=voxel, **kw)
        V, N, T = _arrays(ob.data)
        lab = Z.truth(ob.data)
        _BODIES[key] = ((V, N, T), info, lab, PM.from_arrays(V, N, T, budget=40000))
    return _BODIES[key]


def truth(info, lab, name):
    return lab == info["labels"].index(name)


def best(pm, mask):
    """(IoU, level, descriptor) of the part or sub-part that overlaps the mask best."""
    out = (0.0, 0, None)
    for level, labels, descs in ((1, pm.part, pm.parts), (2, pm.sub, pm.subparts)):
        for k in np.unique(labels[mask]).tolist():
            if k <= 0:
                continue
            m = labels == k
            iou = float((m & mask).sum()) / float((m | mask).sum())
            if iou > out[0]:
                out = (iou, level, descs[k - 1])
    return out


def shares(pm, ex, info, lab):
    """Share of each truth owner's vertices that the mask leaves out."""
    return {nm: float(ex[lab == i].mean()) for i, nm in enumerate(info["labels"]) if (lab == i).any()}


def limbs(info):
    return [nm for nm in info["limbs"]] + ["body"]


def ai():
    """The zoo's AI-like surface (blend and noise), as zoo_baseline runs its '+ai' bodies."""
    import zoo_baseline as ZB
    return dict(ZB.AI)


def owner(pm, info, lab, mask):
    """The truth owner of most of the vertices in mask."""
    return info["labels"][int(np.bincount(lab[mask], minlength=len(info["labels"])).argmax())]


def joined(*meshes):
    """(V, N, T) of several (V, N, T) meshes as one mesh, and each vertex's mesh number."""
    off, out = 0, ([], [], [], [])
    for k, (V, N, T) in enumerate(meshes):
        out[0].append(V)
        out[1].append(N)
        out[2].append(np.asarray(T) + off)
        out[3].append(np.full(len(V), k))
        off += len(V)
    return np.vstack(out[0]), np.vstack(out[1]), np.vstack(out[2]), np.concatenate(out[3])


def _evaluated(ob):
    """(V, N, T) of an object with its modifiers applied, in world space."""
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    me.transform(ob.matrix_world)
    return _arrays(me)


# ---------------------------------------------------------------------------------------
# parts in one piece, shape and flatness

def test_each_wing_is_one_flat_part_off_the_core_and_leaves_the_joint_guess():
    _a, info, lab, pm = zoo("bat_wings")
    for w in ("wing_l", "wing_r"):
        m = truth(info, lab, w)
        iou, level, d = best(pm, m)
        assert iou >= 0.9 and level == 1, (w, iou)
        assert d["flatness"] < 0.35 and d["shape"] == "sheet", d
        assert float((m & pm.core).mean()) / float(m.mean()) <= 0.05
        assert d["root_words"][1] == "back" and d["root_words"][2] == ("left" if w == "wing_l" else "right")
    for nm in ("arm_l", "arm_r", "leg_l", "leg_r"):
        iou, level, d = best(pm, truth(info, lab, nm))
        assert iou >= 0.8 and level == 1 and d["flatness"] > 0.5, (nm, iou, d["flatness"])
    ex = PM.mask_from(pm)
    sh = shares(pm, ex, info, lab)
    assert sh["wing_l"] >= 0.8 and sh["wing_r"] >= 0.8, sh
    assert all(sh[nm] <= 0.01 for nm in limbs(info)), sh


def test_the_exclusion_mask_keeps_the_legs_under_the_skirt():
    """A skirt resting on both thighs: the legs are parts of their own (a limb that only
    leans on a sheet is not the sheet), and the joint guess loses the skirt, never a leg."""
    _a, info, lab, pm = zoo("skirt", FINE)
    skirt = truth(info, lab, "skirt")
    iou, level, d = best(pm, skirt)
    assert level == 1 and d["flatness"] < 0.35 and iou >= 0.5, (iou, d["flatness"])
    for leg in ("leg_l", "leg_r"):
        m = truth(info, lab, leg)
        assert float((pm.part[m] == d["id"]).mean()) < 0.2          # the legs are not the skirt's part
    ex = PM.mask_from(pm)
    sh = shares(pm, ex, info, lab)
    assert sh["skirt"] >= 0.5, sh
    assert all(sh[nm] <= 0.01 for nm in limbs(info)), sh


def test_a_cape_is_one_part_and_the_limbs_it_touches_are_their_own():
    _a, info, lab, pm = zoo("cape")
    iou, level, d = best(pm, truth(info, lab, "cape"))
    assert iou >= 0.85 and level == 1 and d["flatness"] < 0.35, (iou, d["flatness"])
    assert d["root_words"][1:] == ("back", "centre")
    for nm in ("arm_l", "arm_r", "leg_l", "leg_r"):
        iou_l, _lv, dl = best(pm, truth(info, lab, nm))
        assert iou_l >= 0.8 and dl["id"] != d["id"], (nm, iou_l)
    sh = shares(pm, PM.mask_from(pm), info, lab)
    assert sh["cape"] >= 0.8 and all(sh[nm] <= 0.01 for nm in limbs(info)), sh


@pytest.mark.xfail(strict=True, reason="open (U11, U2): at the zoo voxel the skirt's top fuses with the "
                   "hips, so the skirt part is 0.57-0.59 of the skirt and the core holds 0.27-0.30 of it, "
                   "against the plan's IoU 0.6 and core share 0.05")
def test_the_skirt_meets_the_plans_iou_and_core_share():
    _a, info, lab, pm = zoo("skirt", FINE)
    skirt = truth(info, lab, "skirt")
    iou, _lv, _d = best(pm, skirt)
    assert iou >= 0.6 and float((skirt & pm.core).sum()) / float(skirt.sum()) <= 0.05


@pytest.mark.xfail(strict=True, reason="open (U11): the core holds 0.06 of the cape where it rests on "
                   "the shoulders, against the plan's 0.05")
def test_the_cape_meets_the_plans_core_share():
    _a, info, lab, pm = zoo("cape")
    cape = truth(info, lab, "cape")
    assert float((cape & pm.core).sum()) / float(cape.sum()) <= 0.05


# ---------------------------------------------------------------------------------------
# sub-parts

def test_spikes_on_the_head_and_on_a_tail_are_sub_parts():
    _a, info, lab, pm = zoo("hair_spikes", FINE)
    found = [best(pm, truth(info, lab, nm)) for nm in info["labels"] if nm.startswith("spike_")]
    assert sum(1 for iou, level, _d in found if iou >= 0.5 and level == 2) >= 10, [round(f[0], 2) for f in found]
    _a, info, lab, pm = zoo("tail_spikes", FINE)
    iou, level, tail = best(pm, truth(info, lab, "tail"))
    assert iou >= 0.7 and level == 1 and tail["flatness"] > 0.5 and tail["root_words"][1] == "back"
    found = [best(pm, truth(info, lab, nm)) for nm in info["labels"] if nm.startswith("spike_")]
    hits = [d for iou, level, d in found if iou >= 0.5 and level == 2]
    assert len(hits) >= 3 and all(d["parent"] == tail["id"] for d in hits), [round(f[0], 2) for f in found]


def test_a_trunk_and_ears_on_the_head_are_sub_parts_of_the_head():
    _a, info, lab, pm = zoo("trunk")
    iou, level, d = best(pm, truth(info, lab, "trunk"))
    assert iou >= 0.8 and level == 2 and d["flatness"] > 0.5 and d["elongation"] > 3, (iou, d)
    head = pm.parts[d["parent"] - 1]
    assert head["root_words"][0] == "high"
    for ear in ("ear_l", "ear_r"):
        iou_e, level_e, de = best(pm, truth(info, lab, ear))
        assert iou_e >= 0.7 and level_e == 2 and de["parent"] == head["id"] and de["flatness"] < 0.35


def test_a_tail_or_a_tentacle_that_only_tapers_has_no_sub_part():
    """The end of a part that just tapers is still the part, also on a curved tube whose
    levels of the root distance cut it obliquely (tentacles, two tails, the snake of a naga),
    with and without the AI-like surface. (Two tentacles fused at their base are one part with
    two ends, each a branch, until the attachments step splits them: not asserted here.)"""
    for name, kw in (("tentacles", {}), ("tentacles", ai()), ("two_tails", {}), ("two_tails", ai()), ("naga", {})):
        _a, info, lab, pm = zoo(name, **kw)
        for d in pm.parts:
            m = pm.part == d["id"]
            nm = owner(pm, info, lab, m)
            single = float((lab[m] == info["labels"].index(nm)).mean()) >= 0.9
            if single and nm != "body" and nm not in info["limbs"]:
                assert not d["subparts"], (name, kw, nm, [pm.subparts[j - 1]["n"] for j in d["subparts"]])


def test_back_spines_are_found_one_by_one():
    _a, info, lab, pm = zoo("back_spines", FINE)
    found = [best(pm, truth(info, lab, nm)) for nm in info["labels"] if nm.startswith("spike_")]
    assert sum(1 for iou, _lv, _d in found if iou >= 0.5) >= 5, [round(f[0], 2) for f in found]


def test_dragon_wings_tail_and_horns():
    _a, info, lab, pm = zoo("dragon")
    for w in ("wing_l", "wing_r"):
        iou, level, d = best(pm, truth(info, lab, w))
        assert iou >= 0.9 and level == 1 and d["flatness"] < 0.35
    iou, level, d = best(pm, truth(info, lab, "tail"))
    assert iou >= 0.9 and level == 1 and d["flatness"] > 0.5 and d["elongation"] > 8
    assert d["root_words"][1:] == ("back", "centre")
    for h in ("horn_l", "horn_r"):
        iou, level, d = best(pm, truth(info, lab, h))
        assert iou >= 0.6 and level == 2 and d["taper"] < 0.8, (h, iou, d["taper"])     # a horn narrows


# ---------------------------------------------------------------------------------------
# what the joint guess leaves out: shells and add-on islands

def test_a_held_staff_and_a_halo_are_shells_that_leave_the_joint_guess():
    _a, info, lab, pm = zoo("held_staff")
    kinds = sorted((s["kind"], s["touches_core"]) for s in pm.shells)
    assert kinds == [("crossing", False), ("loose", False), ("main", True)], kinds
    sh = shares(pm, PM.mask_from(pm), info, lab)
    assert sh["staff_r"] == 1.0 and sh["halo"] == 1.0, sh
    assert all(sh[nm] == 0.0 for nm in limbs(info)), sh
    # with the AI-like surface the halo grazes the head (a crossing shell): it holds no part's
    # end and has no twin, so it still goes; the staff comes out of the fist on both sides
    _a, info, lab, pm = zoo("held_staff", **ai())
    sh = shares(pm, PM.mask_from(pm), info, lab)
    assert sh["staff_r"] == 1.0 and sh["halo"] == 1.0, (sh, pm.shells)
    assert all(sh[nm] == 0.0 for nm in limbs(info)), sh


def _hand_island(info, lab, V, cls="add-on", significant=True):
    """The sword and the hand that holds it as one island, in symmetry.islands' format."""
    hand = truth(info, lab, "arm_r") & (np.linalg.norm(V - np.asarray(info["joints_hint"]["hand_r"]), axis=1) < 0.09)
    verts = np.nonzero(truth(info, lab, "sword_r") | hand)[0].astype(np.int64)
    return hand, {"verts": verts, "side": "-X", "cls": cls, "significant": significant, "area": 0.0,
                  "s_share": 1.0}


def test_a_held_sword_goes_beyond_its_narrowing_and_the_hand_stays():
    (V, _N, _T), info, lab, pm = zoo("weapon_in_hand")
    hand, isl = _hand_island(info, lab, V)
    ex = PM.mask_from(pm, [isl])
    sword = truth(info, lab, "sword_r")
    assert float(ex[sword].mean()) >= 0.7, float(ex[sword].mean())
    assert float(ex[hand].mean()) <= 0.1, float(ex[hand].mean())
    assert float(ex[~(sword | hand)].mean()) == 0.0
    # only significant add-ons count
    for other in (_hand_island(info, lab, V, significant=False)[1], _hand_island(info, lab, V, cls="posed")[1]):
        assert not PM.mask_from(pm, [other]).any()


def _mirror_footprint(V, src, x0, tol):
    """The vertices (outside src) whose mirror image across x = x0 lies within tol of src: where
    an add-on's mirror image lands on the bare other side (symmetry.islands gives that place an
    island of its own, 'add-on' but not sticking out)."""
    from mathutils.kdtree import KDTree
    idx = np.nonzero(src)[0]
    kd = KDTree(len(idx))
    for i in idx.tolist():
        kd.insert(V[i].tolist(), i)
    kd.balance()
    out = np.zeros(len(V), bool)
    for i in np.nonzero(~src)[0].tolist():
        d = kd.find((2.0 * x0 - V[i, 0], V[i, 1], V[i, 2]))[2]
        out[i] = d is not None and d <= tol
    return out


def test_an_add_on_goes_but_the_bare_place_its_mirror_image_lands_on_stays():
    """A shield on the left forearm is an add-on island that sticks out; where its mirror image
    lands, on the bare right forearm, symmetry.islands finds a second 'add-on' island that does
    not stick out (s_share 0). Only the first leaves the joint guess. An island that does not
    say whether it sticks out is left in (fail toward less)."""
    (V, _N, T), info, lab, pm = zoo("forearm_shield")
    shield = truth(info, lab, "shield_l")
    edge = float(np.median(np.linalg.norm(V[T[:, 0]] - V[T[:, 1]], axis=1)))
    foot = _mirror_footprint(V, shield, pm.x0, 3.0 * edge)
    assert float(foot[truth(info, lab, "arm_r")].sum()) >= 0.5 * foot.sum() > 0
    isl = [{"verts": np.nonzero(shield)[0], "cls": "add-on", "significant": True, "s_share": 1.0,
            "sticks_out": True, "side": "+X"},
           {"verts": np.nonzero(foot)[0], "cls": "add-on", "significant": True, "s_share": 0.0,
            "sticks_out": False, "side": "-X"}]
    sh = shares(pm, PM.mask_from(pm, isl), info, lab)
    assert sh["shield_l"] >= 0.8, sh
    assert all(sh[nm] <= 0.01 for nm in limbs(info)), sh
    unknown = {"verts": np.nonzero(foot)[0], "cls": "add-on", "significant": True}
    assert np.array_equal(PM.mask_from(pm, [unknown]), PM.mask_from(pm))


def _metaballs(balls, res=0.025):
    """(V, N, T) of ellipsoid metaballs (centre, radius, (sx, sy, sz)) fused into one surface."""
    import bmesh
    mb = bpy.data.metaballs.new("mb")
    mb.resolution, mb.threshold = res, 0.6
    ob = bpy.data.objects.new("mb", mb)
    bpy.context.scene.collection.objects.link(ob)
    for p, r, sz in balls:
        e = mb.elements.new(type="ELLIPSOID")
        e.co, e.radius = p, 1.0
        e.size_x, e.size_y, e.size_z = r * sz[0], r * sz[1], r * sz[2]
        e.stiffness = 2.0
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    bpy.data.objects.remove(ob)
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    return _arrays(me)


def _chain(a, b, r0, r1, n=14):
    a, b = np.asarray(a, float), np.asarray(b, float)
    return [(tuple(a + (b - a) * i / n), 2.0 * (r0 + (r1 - r0) * i / n), (1, 1, 1)) for i in range(n + 1)]


# a figure made of metaballs (Z up, facing -Y): torso, arms, legs, neck, head, hands
TORSO = [((0, 0, 0.75), 0.75, (1, 0.9, 1.15))]
ARMS = _chain((0.3, 0, 1.05), (0.95, 0, 1.10), 0.13, 0.10) + _chain((-0.3, 0, 1.05), (-0.95, 0, 1.10), 0.13, 0.10)
LEGS = _chain((0.2, 0, 0.5), (0.22, 0, 0.05), 0.16, 0.14, 8) + _chain((-0.2, 0, 0.5), (-0.22, 0, 0.05), 0.16, 0.14, 8)
NECK = _chain((0, 0, 1.25), (0, 0, 1.55), 0.07, 0.07, 10)
HEAD = [((0, 0, 1.62), 0.5, (1, 1, 1))]
HANDS = [((0.98 * x, 0, 1.10), 0.28, (1.2, 0.6, 1.0)) for x in (1, -1)]


def test_a_head_and_hands_made_as_shells_of_their_own_stay_in_the_joint_guess():
    """A head pushed onto its neck and a hand on each arm's end, each a shell of its own, cap
    the end of a part (the neck goes into the head; hand and arm's end overlap) and have a
    mirror image (the head itself, the hands each other): they stay. A staff through a fist
    comes out on both sides and goes. Turned a quarter turn from Forge's facing, the hands
    are a pair again once the mirror plane is given (symmetry.fit_plane's x0 and yaw)."""
    bpy.ops.wm.read_homefile(use_empty=True)
    body = _metaballs(TORSO + ARMS + LEGS + NECK)
    head = _metaballs(HEAD)
    hands = [_metaballs([b_]) for b_ in HANDS]
    V, N, T, k = joined(body, head, *hands)
    pm = PM.from_arrays(V, N, T, budget=40000)
    ex = PM.mask_from(pm)
    for i, nm in enumerate(("body", "head", "hand_l", "hand_r")):
        assert float(ex[k == i].mean()) == 0.0, (nm, [(s_["kind"], s_["mirror"], s_["holds"], s_["held"])
                                                     for s_ in pm.shells])
    kinds = {s_["id"]: s_ for s_ in pm.shells}
    hs = [kinds[int(np.bincount(pm.shell[k == i][pm.shell[k == i] >= 0]).argmax())] for i in (2, 3)]
    assert all(h["mirror"] == "twin" and not h["through"] and not h["leaves"] for h in hs), hs
    hd = kinds[int(np.bincount(pm.shell[k == 1][pm.shell[k == 1] >= 0]).argmax())]
    assert hd["mirror"] == "self" and not hd["through"] and hd["holds"] > hd["held"], hd
    # a quarter turn about Z, the mirror plane given: the same answer
    c, s = 0.0, 1.0
    R = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])
    pm90 = PM.from_arrays(V @ R.T, N @ R.T, T, budget=40000, plane={"x0": 0.0, "yaw": math.pi / 2, "pivot_y": 0.0})
    assert not PM.mask_from(pm90).any() and sorted(s_["mirror"] for s_ in pm90.shells) == ["self", "self", "twin", "twin"]
    # a staff through the right hand (crossing the arm's end) comes out on both sides: it goes
    staff = _metaballs(_chain((-0.95, 0, 0.55), (-0.95, 0, 1.65), 0.035, 0.035, 22))
    V2, N2, T2, k2 = joined(_metaballs(TORSO + ARMS + LEGS + NECK + HEAD), staff)
    pm2 = PM.from_arrays(V2, N2, T2, budget=40000)
    st = [s_ for s_ in pm2.shells if s_["kind"] != "main"]
    assert len(st) == 1 and st[0]["through"] and st[0]["leaves"], st
    ex2 = PM.mask_from(pm2)
    assert float(ex2[k2 == 1].mean()) == 1.0 and float(ex2[k2 == 0].mean()) == 0.0


def _solid(ob, thick=None):
    """(V, N, T) of an object, solidified to thick (None: as it is), triangulated."""
    if thick:
        m = ob.modifiers.new("s", "SOLIDIFY")
        m.thickness, m.offset = thick, 0.0
    ob.modifiers.new("t", "TRIANGULATE")
    return _evaluated(ob)


def _cape_cloth(V, info, thick=None):
    """A cape hanging from the shoulders down the back of a zoo humanoid (V its vertices,
    info its zoo info), dipping into the back at the top: a grid of one layer, or solidified
    to thick."""
    hint = info["joints_hint"]
    sh = 0.5 * (np.asarray(hint["shoulder_l"]) + np.asarray(hint["shoulder_r"]))
    pel = np.asarray(hint["pelvis"])
    near = np.abs(V[:, 2] - sh[2]) < 0.03
    yb = float(V[near & (np.abs(V[:, 0]) < 0.1), 1].max())        # the back at shoulder height
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=40, y_subdivisions=60, size=1.0)
    ob = bpy.context.active_object
    co = np.array([v.co[:] for v in ob.data.vertices])
    u, w = co[:, 0] + 0.5, co[:, 1] + 0.5
    xyz = np.stack([(u - 0.5) * 0.42, yb - 0.01 + 0.25 * w ** 1.5, sh[2] - 0.02 - w * (sh[2] - pel[2] + 0.35)], axis=1)
    for v, p in zip(ob.data.vertices, xyz):
        v.co = p
    ob.data.update()
    return _solid(ob, thick)


def test_a_cape_and_a_skirt_made_as_shells_of_their_own_leave_the_joint_guess():
    """Clothing modelled apart from the body (a solidified cape dipping into the back, a cone
    skirt round the hips) is a sheet on a shell that touches the core: it leaves the joint
    guess like a cape or a skirt fused to the body, and the body stays."""
    (V, N, T), info, lab, _pm = zoo("horns_asym")
    pel = np.asarray(info["joints_hint"]["pelvis"])
    bpy.ops.wm.read_homefile(use_empty=True)
    cape = _cape_cloth(V, info, 0.024)
    near = np.abs(V[:, 2] - (pel[2] + 0.05)) < 0.02
    cy = float(np.median(V[near, 1]))
    rw = float(np.max(np.hypot(V[near, 0], V[near, 1] - cy)))
    bpy.ops.mesh.primitive_cone_add(vertices=64, radius1=rw + 0.17, radius2=rw - 0.01, depth=0.42,
                                    end_fill_type="NOTHING", location=(0, cy, pel[2] + 0.05 - 0.21))
    ob = bpy.context.active_object
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.subdivide(number_cuts=12)
    bpy.ops.object.mode_set(mode="OBJECT")
    skirt = _solid(ob, 0.022)
    for cloth in (cape, skirt):
        V2, N2, T2, k = joined((V, N, T), cloth)
        pm = PM.from_arrays(V2, N2, T2, budget=40000)
        ex = PM.mask_from(pm)
        assert float(ex[k == 1].mean()) >= 0.9, [(s_["kind"], s_["touches_core"]) for s_ in pm.shells]
        sh_ = shares(pm, ex[k == 0], info, lab)
        assert all(sh_[nm] <= 0.01 for nm in limbs(info)), sh_


def _base(top, r=0.6, h=0.15):
    """(V, N, T) of a round figurine base of radius r and height h, its top at height top."""
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cylinder_add(vertices=96, radius=r, depth=h, location=(0, 0, top - 0.5 * h))
    ob = bpy.context.active_object
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.subdivide(number_cuts=4)
    bpy.ops.mesh.quads_convert_to_tris()
    bpy.ops.object.mode_set(mode="OBJECT")
    return _evaluated(ob)


def _speck(c, s=0.004):
    """(V, N, T) of a tiny tetrahedron at c: a stray fragment, as AI meshes have."""
    V = np.asarray(c, float) + s * np.array([[1, 1, 1], [1, -1, -1], [-1, 1, -1], [-1, -1, 1.0]])
    return V, V - np.asarray(c, float), np.array([[0, 1, 2], [0, 3, 1], [0, 2, 3], [1, 3, 2]])


def test_a_base_under_the_feet_is_not_the_body():
    """A thick figurine base made as its own piece, the feet standing on it, is never the core:
    the parts stay as without it, and the base leaves the joint guess. The same with a stray
    fragment below the base, and with the feet sunk into it deeper than half its height."""
    (V, N, T), info, lab, ref = zoo("horns_asym")
    zmin = float(V[:, 2].min())
    on_it = _base(zmin)
    for extra in ([on_it], [on_it, _speck((0.3, 0.3, zmin - 0.14))], [_base(zmin + 0.09)]):
        V2, N2, T2, k = joined((V, N, T), *extra)
        pm = PM.from_arrays(V2, N2, T2, budget=40000)
        assert pm.T_trunk == pytest.approx(ref.T_trunk, rel=0.03), len(extra)
        base = [s_ for s_ in pm.shells if s_["base"]]
        assert len(base) == 1 and base[0]["leaves"], pm.shells
        for nm in ("arm_l", "leg_l", "horn_l"):
            m = np.zeros(len(V2), bool)
            m[: len(V)] = truth(info, lab, nm)
            assert best(pm, m)[0] >= best(ref, truth(info, lab, nm))[0] - 0.05, nm
        ex = PM.mask_from(pm)
        assert float(ex[k == 1].mean()) == 1.0
        assert not ex[k == 0][np.isin(lab, [info["labels"].index(n) for n in limbs(info)])].any()


def test_a_flat_body_with_small_shells_on_top_is_the_body_not_a_base():
    """A flat creature lying flat (a ray, a flatfish) with its eyes and a fin made as shells of
    their own on top: the small shells do not stand on it as a body stands on a base, so the
    flat body is the body (it holds the core) and the eyes stay with it."""
    bpy.ops.wm.read_homefile(use_empty=True)
    body = _metaballs([((0, 0, 0.10), 1.0, (1.0, 0.8, 0.12))], res=0.02)
    eyes = [_metaballs([((0.3 * x, -0.45, 0.205), 0.07, (1, 1, 1))], res=0.01) for x in (1, -1)]
    fin = _metaballs(_chain((0, 0.1, 0.20), (0, 0.5, 0.24), 0.04, 0.03, 8), res=0.01)
    V, N, T, k = joined(body, *eyes, fin)
    pm = PM.from_arrays(V, N, T, budget=40000)
    ex = PM.mask_from(pm)
    assert not any(s_["base"] for s_ in pm.shells), pm.shells
    assert int(np.bincount(pm.shell[k == 0][pm.shell[k == 0] >= 0]).argmax()) == pm.main_shell
    assert float(pm.core[k == 0].mean()) >= 0.5 and not pm.core[k > 0].any()
    assert float(ex[k == 0].mean()) < 0.5 and not ex[(k == 1) | (k == 2)].any()


def test_a_one_layer_cape_or_cards_made_apart_have_no_thickness_and_never_take_the_core():
    """A ray that meets nothing measures nothing. A one-layer cape made as its own shell (the
    grid of the cape test without its solidify) is measured against itself and never meets
    itself again; counted as the body's size, it took the core once it held a tenth of the
    area. It is open: never core, a sheet that leaves the joint guess. The same for a mop of
    one-layer cards on the head and shoulders, together a third of the model's area."""
    (V, N, T), info, lab, ref = zoo("horns_asym")
    bpy.ops.wm.read_homefile(use_empty=True)
    cape = _cape_cloth(V, info)
    V2, N2, T2, k = joined((V, N, T), cape)
    pm = PM.from_arrays(V2, N2, T2, budget=40000)
    assert pm.T_trunk == pytest.approx(ref.T_trunk, rel=0.02)
    assert not pm.core[k == 1].any() and not pm.measured[k == 1].any()
    assert [s_["open"] for s_ in pm.shells if s_["kind"] != "main"] == [True]
    for nm in ("arm_l", "leg_l"):
        m = np.zeros(len(V2), bool)
        m[: len(V)] = truth(info, lab, nm)
        assert best(pm, m)[0] >= best(ref, truth(info, lab, nm))[0] - 0.05, nm
    ex = PM.mask_from(pm)
    assert float(ex[k == 1].mean()) >= 0.9
    assert not ex[: len(V)][np.isin(lab, [info["labels"].index(n) for n in limbs(info)])].any()
    # cards: one-layer strips on the head and the shoulders, each its own shell, pushed into the body
    rng = np.random.default_rng(7)
    top = V[V[:, 2] > np.percentile(V[:, 2], 75)]
    cards = []
    for _ in range(120):
        p, d = top[rng.integers(len(top))], rng.normal(size=3)
        d[2] = abs(d[2]) + 0.5
        d /= np.linalg.norm(d)
        side = np.cross(d, (0.0, 0.0, 1.0))
        side /= max(np.linalg.norm(side), 1e-9)
        g = np.array([p + d * (0.25 * i / 6 - 0.02) + side * 0.05 * j / 2 for i in range(7) for j in (-1, 0, 1)])
        tri = [(3 * i + j, 3 * i + j + 1, 3 * i + j + 4) for i in range(6) for j in range(2)] + \
              [(3 * i + j, 3 * i + j + 4, 3 * i + j + 3) for i in range(6) for j in range(2)]
        cards.append((g, np.tile(np.cross(d, side), (len(g), 1)), np.array(tri)))
    V3, N3, T3, k3 = joined((V, N, T), *cards)
    pm3 = PM.from_arrays(V3, N3, T3, budget=40000)
    assert pm3.proxy.area[pm3.proxy.shell != pm3.main_shell].sum() >= 0.3 * pm3.A
    assert pm3.T_trunk == pytest.approx(ref.T_trunk, rel=0.05) and not pm3.core[k3 > 0].any()
    assert float(pm3.core[k3 == 0].mean()) >= 0.8 * float(ref.core.mean())
    ex3 = PM.mask_from(pm3)
    assert not ex3[: len(V)][np.isin(lab, [info["labels"].index(n) for n in limbs(info)])].any()


def test_a_segmented_body_keeps_every_segment():
    """A robot or an action figure: each segment its own shell, crossing only the segment
    before it (forearm in upper arm, hand on forearm, shin in thigh, foot on shin, a tail in
    two pieces). Every segment is body: it meets a body shell and has a twin or goes on from
    it as thick as it. A staff through the right hand still comes through and goes. Arms a
    little off the shoulders (meeting nothing) are a pair and stay; a halo meeting nothing
    goes."""
    bpy.ops.wm.read_homefile(use_empty=True)
    segs = [_metaballs(TORSO + NECK + HEAD)]
    for x in (1, -1):
        segs += [_metaballs(_chain((0.35 * x, 0, 1.05), (0.68 * x, 0, 1.08), 0.12, 0.11, 10)),
                 _metaballs(_chain((0.64 * x, 0, 1.08), (0.95 * x, 0, 1.10), 0.10, 0.09, 10)),
                 _metaballs([((0.99 * x, 0, 1.10), 0.26, (1.2, 0.6, 1.0))]),
                 _metaballs(_chain((0.2 * x, 0, 0.55), (0.21 * x, 0, 0.30), 0.16, 0.15, 8)),
                 _metaballs(_chain((0.21 * x, 0, 0.33), (0.22 * x, 0, 0.08), 0.14, 0.13, 8)),
                 _metaballs([((0.22 * x, -0.06, 0.05), 0.32, (1.0, 1.4, 0.6))])]
    segs += [_metaballs(_chain((0, 0.30, 0.50), (0, 0.95, 0.35), 0.09, 0.08, 10)),
             _metaballs(_chain((0, 0.90, 0.36), (0, 1.30, 0.30), 0.08, 0.07, 8))]
    staff = _metaballs(_chain((-0.99, 0, 0.55), (-0.99, 0, 1.65), 0.035, 0.035, 22))
    V, N, T, k = joined(*segs, staff)
    pm = PM.from_arrays(V, N, T, budget=40000)
    ex = PM.mask_from(pm)
    kept = [round(float(ex[k == i].mean()), 2) for i in range(len(segs))]
    assert kept == [0.0] * len(segs), (kept, [(s_["kind"], s_["mirror"], s_["host"], s_["goes_on"]) for s_ in pm.shells])
    assert float(ex[k == len(segs)].mean()) == 1.0
    # arms a little off the shoulders, a halo above the head: neither meets the body
    arms = [_metaballs(_chain((0.62 * x, 0, 1.06), (0.95 * x, 0, 1.10), 0.12, 0.10, 10)) for x in (1, -1)]
    halo = _metaballs([((0.3 * math.cos(a), 0.3 * math.sin(a), 2.25), 0.06, (1, 1, 1))
                       for a in np.linspace(0, 2 * math.pi, 64, endpoint=False)])
    V2, N2, T2, k2 = joined(_metaballs(TORSO + LEGS + NECK + HEAD), *arms, halo)
    pm2 = PM.from_arrays(V2, N2, T2, budget=40000)
    ex2 = PM.mask_from(pm2)
    assert not ex2[k2 <= 2].any() and float(ex2[k2 == 3].mean()) == 1.0, pm2.shells


def test_a_torso_made_only_as_a_shirt_is_the_body_there():
    """Game assets often keep only the clothing where the body is covered: the torso is a
    shirt (a solidified open tube) with the head, arms and legs pushed into it. The shirt is
    a sheet the other body shells hang on, so it stays, and so do the legs that meet only it."""
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=0.30, depth=0.75, end_fill_type="NOTHING",
                                        location=(0, 0, 0.95))
    ob = bpy.context.active_object
    ob.scale = (1.0, 0.75, 1.0)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.subdivide(number_cuts=20)
    bpy.ops.object.mode_set(mode="OBJECT")
    shirt = _solid(ob, 0.02)
    head = _metaballs(_chain((0, 0, 1.22), (0, 0, 1.40), 0.07, 0.07, 6) + [((0, 0, 1.50), 0.42, (1, 1, 1))])
    arms = [_metaballs(_chain((0.18 * x, 0, 1.18), (0.85 * x, 0, 1.10), 0.07, 0.055, 16)) for x in (1, -1)]
    legs = [_metaballs(_chain((0.12 * x, 0, 0.75), (0.14 * x, 0, 0.02), 0.11, 0.08, 16)) for x in (1, -1)]
    V, N, T, k = joined(shirt, head, *arms, *legs)
    pm = PM.from_arrays(V, N, T, budget=40000)
    ex = PM.mask_from(pm)
    assert not ex.any(), [(s_["kind"], s_["host"], s_["carries"], s_["leaves"]) for s_ in pm.shells]


def test_a_tapering_prop_whose_island_holds_the_hand_leaves_the_hand():
    """A dagger tapering from the fist to its point, fused in the right hand. When the add-on
    island holds the hand too (the fist differs from the open hand), the island caps the arm
    (it holds the arm's whole end past the wrist): the dagger, a sub-part of its own, goes, and
    the hand stays, though the blade narrows on and on. An island of the dagger alone caps
    nothing (the fist goes on past where it starts) and goes, but for its first half level at
    the fist (the island's edge, where it is least sure). Nothing outside the island is
    touched. (An island holding a band of skin round the dagger's foot instead, with no
    narrowing between them, loses the band with the dagger: not asserted.)"""
    from mathutils.bvhtree import BVHTree
    bpy.ops.wm.read_homefile(use_empty=True)
    figure = TORSO + ARMS + LEGS + NECK + HEAD + HANDS
    V0, _N0, T0 = _metaballs(figure, res=0.02)
    bpy.ops.wm.read_homefile(use_empty=True)
    V, N, T = _metaballs(figure + _chain((-0.98, -0.06, 1.10), (-0.98, -0.65, 1.10), 0.05, 0.008, 18), res=0.02)
    tree = BVHTree.FromPolygons(V0.tolist(), T0.tolist())
    added = np.array([tree.find_nearest(p)[3] for p in V.tolist()]) > 0.01
    hand = (np.linalg.norm(V - np.array([-0.98, 0, 1.10]), axis=1) < 0.18) & ~added
    far = added & (V[:, 1] < -0.30)
    pm = PM.from_arrays(V, N, T, budget=40000)

    def isl(m):
        return [{"verts": np.nonzero(m)[0], "cls": "add-on", "significant": True, "s_share": 1.0, "side": "-X"}]
    ex = PM.mask_from(pm, isl(added | hand))
    assert float(ex[far].mean()) >= 0.95 and float(ex[hand].mean()) <= 0.05, (float(ex[far].mean()), float(ex[hand].mean()))
    assert not ex[~(added | hand)].any()
    ex = PM.mask_from(pm, isl(added))
    assert float(ex[far].mean()) >= 0.95 and float(ex[added].mean()) >= 0.85, float(ex[added].mean())
    assert not ex[~added].any()


# ---------------------------------------------------------------------------------------
# thin for the budget

def test_thin_for_the_budget_follows_the_budgets_quad_size():
    """2 pi r_stem < ROUND_EDGES x e, e = sqrt(area / (budget / 2)): a smaller budget makes
    more parts thin, and the tails (thinner) turn thin at a larger budget than any limb. This
    checks the rule and its order only (the budget between tails and limbs is read from the
    data); whether the rule selects today's cut parts at the run's budget, the plan's
    acceptance item, is the strict xfail below."""
    (V, N, T), info, lab, pm = zoo("two_tails")
    assert PM.ROUND_EDGES == 8                                 # retopo.ROUND_EDGES (retopo needs bpy at import)
    from forge_bpy import retopo
    assert PM.ROUND_EDGES == retopo.ROUND_EDGES

    def b_max(d):
        r = d["r_stem"]
        return 2.0 * pm.A / (2.0 * math.pi * r / PM.ROUND_EDGES) ** 2
    owner = {}
    for d in pm.parts:
        vals, cnt = np.unique(lab[pm.part == d["id"]], return_counts=True)
        owner[info["labels"][int(vals[np.argmax(cnt)])]] = d
        e = math.sqrt(pm.A / (40000 / 2.0))
        assert d["thin_for_budget"] == (2 * math.pi * d["r_stem"] < PM.ROUND_EDGES * e)
    tails = [b_max(owner[n]) for n in ("tail_l", "tail_r")]
    others = [b_max(d) for n, d in owner.items() if n not in ("tail_l", "tail_r")]
    assert min(tails) > max(others), (tails, others)
    small = PM.from_arrays(V, N, T, budget=int(0.5 * (min(tails) + max(others))))
    thin = sorted(n for n, d in owner.items() if small.parts[d["id"] - 1]["thin_for_budget"])
    assert thin == ["tail_l", "tail_r"]
    # sub-parts are candidates too: none here (a tail's tapering end is the tail, not a sub-part)
    assert not [d for d in small.subparts if d["thin_for_budget"]], small.subparts


@pytest.mark.xfail(strict=True, reason="open (lead decision): 2 pi r_stem < 8 e selects no part at the "
                   "run's 40k budget, where today's product cuts the tails (thin against the body's size)")
def test_thin_for_the_budget_selects_todays_cut_tails_at_the_runs_budget():
    _a, info, lab, pm = zoo("two_tails")
    thin = [d for d in pm.parts + pm.subparts if d["thin_for_budget"]]
    owners = sorted(info["labels"][int(np.bincount(lab[(pm.part == d["id"]) if d["level"] == 1 else
                                                       (pm.sub == d["id"])]).argmax())] for d in thin)
    assert owners == ["tail_l", "tail_r"]


# ---------------------------------------------------------------------------------------
# the test bodies of bodies.py

def test_the_tail_of_the_round_biped_and_of_the_bull_is_one_tube_part_at_the_back():
    import bodies
    for make in (lambda: bodies.biped(arm_dz=0.2, tail=True), lambda: bodies.bull(tail_side=0.30)):
        ob = make()                                             # (each one clears the scene)
        pm = PM.build(ob.data, matrix=np.array(ob.matrix_world))
        co = np.array([v.co[:] for v in ob.data.vertices])
        tails = [d for d in pm.parts if d["root_words"][1:] == ("back", "centre") and d["root_words"][0] == "low"]
        assert len(tails) == 1, [d["root_words"] for d in pm.parts]
        d = tails[0]
        assert d["flatness"] > 0.5 and d["elongation"] > 3 and d["shape"] == "tube"
        assert co[pm.part == d["id"], 1].mean() > 0.2           # behind the body (it faces -Y)
        assert not d["subparts"]                                # a tuft at its end is still the tail


def test_the_curled_tail_fixture_keeps_its_tuft():
    import bodies
    ob, _pts = bodies.curled_tail(1.0)
    pm = PM.build(ob.data, matrix=np.array(ob.matrix_world))
    tails = [d for d in pm.parts if d["root_words"][1] == "back"]
    assert len(tails) == 1 and not tails[0]["subparts"] and tails[0]["shape"] == "tube"


# ---------------------------------------------------------------------------------------
# principles: scale, order, doubled vertices, fail toward less

def test_the_same_parts_at_a_hundredth_and_a_hundred_times_the_size():
    (V, N, T), _info, _lab, ref = zoo("tail_spikes", FINE)
    for s in (0.01, 100.0):
        pm = PM.from_arrays(V * s, N, T, budget=40000)
        assert np.array_equal(pm.part, ref.part) and np.array_equal(pm.sub, ref.sub)
        assert np.array_equal(pm.core, ref.core)
        assert float((pm.shape == ref.shape).mean()) >= 0.999
        assert abs(pm.T_trunk / (s * ref.T_trunk) - 1) < 1e-4
        for a, b in zip(ref.parts + ref.subparts, pm.parts + pm.subparts):
            assert a["thin_for_budget"] == b["thin_for_budget"] and a["tips"] == b["tips"]
            assert a["root_words"] == b["root_words"]
            for key in ("flatness", "elongation", "taper", "straightness"):
                assert b[key] == pytest.approx(a[key], rel=2e-3, nan_ok=True), key
            assert b["length"] == pytest.approx(s * a["length"], rel=2e-3)


def test_the_same_answer_every_time():
    (V, N, T), _info, _lab, ref = zoo("cape")
    pm = PM.from_arrays(V, N, T, budget=40000)
    for key in ("t", "clearance", "core", "shape", "part", "sub", "root_dist"):
        assert np.array_equal(getattr(pm, key), getattr(ref, key)), key
    assert repr(pm.parts) == repr(ref.parts) and repr(pm.subparts) == repr(ref.subparts)


def test_doubled_vertices_along_a_seam_change_nothing():
    """A seam with doubled vertices (a glTF import) is one surface: the part map of the welded
    mesh, carried to the doubles."""
    import bmesh

    import bodies
    ob = bodies.biped(tail=True)
    V, N, T = _arrays(ob.data)
    ref = PM.from_arrays(V, N, T)
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bm.verts.ensure_lookup_table()
    seam = [e for e in bm.edges if all(abs(v.co.x) < 0.02 for v in e.verts)]
    bmesh.ops.split_edges(bm, edges=seam)
    me2 = bpy.data.meshes.new("seam")
    bm.to_mesh(me2)
    bm.free()
    V2, N2, T2 = _arrays(me2)
    assert len(V2) > len(V)
    pm = PM.from_arrays(V2, N2, T2)
    assert len(pm.parts) == len(ref.parts) and len(pm.shells) == len(ref.shells) == 1
    # the first len(V) vertices are the old ones, in their old order
    assert float((pm.part[: len(V)] == ref.part).mean()) >= 0.995


def test_nothing_to_measure_gives_no_parts():
    pm = PM.from_arrays(np.zeros((0, 3)), np.zeros((0, 3)), np.zeros((0, 3), np.int64))
    assert pm.parts == [] and not PM.mask_from(pm).any()
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=0.5)
    ob = bpy.context.active_object
    pm = PM.build(ob.data)
    assert pm.core.all() and pm.parts == [] and not PM.mask_from(pm).any()


# ---------------------------------------------------------------------------------------
# pieces (numpy)

def _cylinder(r=1.0, h=4.0, k=48, rows=40):
    a = np.linspace(0, 2 * np.pi, k, endpoint=False)
    z = np.linspace(0, h, rows)
    V = np.array([(r * np.cos(t), r * np.sin(t), zz) for zz in z for t in a])
    T = []
    for i in range(rows - 1):
        for j in range(k):
            p, q = i * k + j, i * k + (j + 1) % k
            T += [(p, q, p + k), (q, q + k, p + k)]
    return V, np.array(T, np.int64)


def test_a_level_loop_of_a_tube_is_its_girth():
    from forge_bpy import sections
    V, T = _cylinder(r=0.3)
    segs, keys = PM._level_cut(V, T, V[:, 2], 1.7)
    lps = sections.loops(segs, keys)
    assert len(lps) == 1 and lps[0]["closed"]
    assert PM._perimeter(lps[0]) / (2 * np.pi) == pytest.approx(0.3, rel=0.01)


def test_shapes_of_a_plate_a_rod_and_a_ball():
    rng = np.random.default_rng(1)
    g = np.linspace(-1, 1, 41)
    plate = np.array([(x, y, s * 0.05) for x in g for y in g for s in (-1, 1)])
    a = np.linspace(0, 2 * np.pi, 16, endpoint=False)
    rod = np.array([(0.05 * np.cos(t), 0.05 * np.sin(t), z) for z in np.linspace(-1, 1, 200) for t in a])
    ball = rng.normal(size=(4000, 3))
    ball /= np.linalg.norm(ball, axis=1, keepdims=True)
    # each read at SHAPE_REACH x its own thickness (plate and rod 0.1 thick, the ball 2 across)
    for P, R, want, edge in ((plate, 0.2, PM.SHEET_ID, 0.5), (rod, 0.2, PM.TUBE, 0.5), (ball, 4.0, PM.BLOB, 1.1)):
        lab = PM._shapes(P, np.full(len(P), R))
        inner = np.linalg.norm(P - P.mean(axis=0), axis=1) < edge      # (away from a plate's or rod's ends)
        assert float((lab[inner] == want).mean()) >= 0.9, (want, np.bincount(lab[inner], minlength=3))
