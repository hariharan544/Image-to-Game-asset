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


def _hand_island(info, lab, V, cls="add-on", significant=True):
    """The sword and the hand that holds it as one island, in symmetry.islands' format."""
    hand = truth(info, lab, "arm_r") & (np.linalg.norm(V - np.asarray(info["joints_hint"]["hand_r"]), axis=1) < 0.09)
    verts = np.nonzero(truth(info, lab, "sword_r") | hand)[0].astype(np.int64)
    return hand, {"verts": verts, "side": "r", "cls": cls, "significant": significant, "area": 0.0}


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


# ---------------------------------------------------------------------------------------
# thin for the budget

def test_thin_for_the_budget_follows_the_budgets_quad_size():
    """2 pi r_stem < ROUND_EDGES x e, e = sqrt(area / (budget / 2)): a smaller budget makes
    more parts thin, and the tails (thinner) turn thin at a larger budget than any limb."""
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
