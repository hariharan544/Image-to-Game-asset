"""The cut verdict (forge_bpy.rings): one verdict per region Forge would cut off, measured on
the ring where the cut is made.

Pure numpy first: the loop measures on synthetic loops reproduce the table the plan checked
them on (the plan's ring_check table: round, oval, slot, ragged, crescent, a root leaving
sideways), the verdict's reasons come in the plan's order, and whole meshes built here (a body
narrowing into a tube, a rod fused through a fist, a low dome, a tube bent over along the body,
a thick tube on a thin plate, a shell of its own) give the expected verdict at x0.01 and x100;
a ragged ring is cut at the fold, a clean one where it is. Then the zoo, in Blender: the
verdict the product reads agrees with rescue.split_off's own outcome, no cut holds a limb end
or the body's core, today's welded tails stay plugs, a sword judged on itself is cut at the
fist, and the verdict is the same on every run.
"""

import math
import sys
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parent
for _p in (HERE, HERE.parent / "blender_scripts", HERE.parent / "blender_addon"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from forge_bpy import rings as R  # noqa: E402

# ---------------------------------------------------------------------------------------
# synthetic loops (the plan's ring_check table)

_T = np.linspace(0, 2 * np.pi, 120, endpoint=False)
ROUND = np.stack([0.05 * np.cos(_T), 0.05 * np.sin(_T), 0 * _T], 1)
OVAL = np.stack([0.07 * np.cos(_T), 0.04 * np.sin(_T), 0 * _T], 1)
SLOT = np.stack([0.12 * np.cos(_T), 0.016 * np.sin(_T), 0 * _T], 1)              # a wing-like root
RAGGED = np.stack([(0.05 + 0.02 * np.sin(9 * _T)) * np.cos(_T), (0.05 + 0.02 * np.sin(9 * _T)) * np.sin(_T),
                   0.01 * np.sin(5 * _T)], 1)
CRESCENT = np.concatenate([np.stack([0.12 * np.cos(u), 0.12 * np.sin(u), 0 * u], 1)
                           for u in [np.linspace(0.2, np.pi - 0.2, 60)]] +
                          [np.stack([0.09 * np.cos(u), 0.09 * np.sin(u), 0 * u], 1)
                           for u in [np.linspace(np.pi - 0.2, 0.2, 60)]])
UP = np.array([0.0, 0.0, 1.0])
SIDEWAYS = np.array([1.0, 0.0, 0.2]) / np.linalg.norm([1.0, 0.0, 0.2])


def test_loop_measures_reproduce_the_ring_check_table():
    """The measures the plan checked on synthetic loops (its ring_check table): a round
    root is round, a slot is long and thin, a ragged root is not monotone, a crescent is not
    star-shaped, a root the part leaves sideways has a low slant."""
    r = R.measure(ROUND, flow=UP)
    assert r["Q"] == pytest.approx(1.0, abs=0.01) and r["aspect"] == pytest.approx(1.0, abs=0.01)
    assert r["w_in"] == pytest.approx(0.098, abs=0.003) and r["star"] and r["star_raw"] and r["monotone"]
    assert r["slant"] == pytest.approx(1.0, abs=0.01) and r["planarity"] < 0.01
    s = R.measure(SLOT, flow=UP)
    assert s["Q"] == pytest.approx(0.31, abs=0.02) and s["aspect"] == pytest.approx(0.13, abs=0.01)
    assert s["w_in"] == pytest.approx(0.032, abs=0.002) and s["star"] and s["monotone"]
    o = R.measure(OVAL, flow=UP)
    assert o["Q"] > 0.85 and 0.5 < o["aspect"] < 0.6 and o["star"] and o["monotone"]
    g = R.measure(RAGGED, flow=UP)
    assert g["Q"] < 0.25 and not g["monotone"] and g["turns"] > 2
    c = R.measure(CRESCENT, flow=UP)
    assert not c["star"] and not c["star_raw"] and c["monotone"]
    w = R.measure(ROUND, flow=SIDEWAYS)
    assert w["slant"] == pytest.approx(0.20, abs=0.01)


def test_smoothing_along_the_loop_reads_a_zigzag_edge_path_as_round():
    """A ring that runs along mesh edges zigzags at the scale of one edge: it must read as the
    round root it is (the verdict smooths a few rounds along the loop), while a ragged root
    stays ragged."""
    zig = ROUND * (1.0 + 0.08 * np.where(np.arange(len(ROUND)) % 2 == 0, 1.0, -1.0))[:, None]
    raw = sections_q(zig)
    assert raw < 0.5
    assert R.measure(zig)["Q"] > 0.95
    assert R.measure(RAGGED)["Q"] < 0.25


def sections_q(P):
    from forge_bpy import sections
    return sections.loop_props(P)["roundness"]


def _met(P, **kw):
    m = R.measure(P, flow=kw.pop("flow", UP))
    m.update({"loops": 1, "closed": True, "core": False, "neck": 3.0, "room": 3.0, "room_slot": 6.0})
    m.update(kw)
    return m


@pytest.mark.parametrize("loop, kw, kind, reason", [
    (ROUND, {}, "plug", ""),
    (OVAL, {}, "plug", ""),
    (SLOT, {}, "slot", R.WHY_SLOT),
    (RAGGED, {}, "none", R.WHY_RAGGED),
    (CRESCENT, {}, "slot", R.WHY_SLOT),                 # a curved slot: no cone, but a wedge down its middle
    (CRESCENT, {"flow": SIDEWAYS}, "none", R.WHY_ALONG),
    (ROUND, {"flow": SIDEWAYS}, "none", R.WHY_ALONG),
    (ROUND, {"neck": 0.3}, "none", R.WHY_FLAT),
    (ROUND, {"room": 0.8}, "none", R.WHY_ROOM),
    (SLOT, {"room_slot": 0.8}, "none", R.WHY_ROOM),
    (ROUND, {"core": True}, "none", R.WHY_CORE),
    (ROUND, {"loops": 2, "through": True}, "none", R.WHY_THROUGH),
    (ROUND, {"loops": 3}, "none", "it is joined to the body in 3 places"),
    (ROUND, {"loops": 0}, "shell", ""),
    (ROUND, {"closed": False}, "none", R.WHY_RAGGED),
])
def test_the_verdict_and_its_first_failing_reason(loop, kw, kind, reason):
    assert R.decide(_met(loop, **kw)) == (kind, reason)


def test_reasons_come_in_the_plans_order():
    """The first failing test names the reason: the body itself before the places it is
    joined, before a root along the body, before no neck, before too little room."""
    m = _met(ROUND, flow=SIDEWAYS, neck=0.1, room=0.1)
    assert R.decide(m)[1] == R.WHY_ALONG
    assert R.decide(dict(m, loops=2))[1] == "it is joined to the body in 2 places"
    assert R.decide(dict(m, loops=2, core=True))[1] == R.WHY_CORE
    assert R.decide(_met(ROUND, neck=0.1, room=0.1))[1] == R.WHY_FLAT


# ---------------------------------------------------------------------------------------
# whole meshes, built here (surfaces of revolution about Z; faces wound outward)

def _revolve(z, r, seg=32, bend=None):
    """A closed surface of revolution: profile (z_i, r_i) from the bottom to the top, poles
    added, `seg` points round each ring. bend(z): sideways offset of each ring."""
    z, r = np.asarray(z, float), np.asarray(r, float)
    th = 2 * np.pi * np.arange(seg) / seg
    V = [[0.0, 0.0, z[0] - 0.5 * (z[1] - z[0])]]
    for zi, ri in zip(z, r):
        dx = bend(zi) if bend else 0.0
        V += [[ri * math.cos(t) + dx, ri * math.sin(t), zi] for t in th]
    V.append([bend(z[-1]) if bend else 0.0, 0.0, z[-1] + 0.5 * (z[-1] - z[-2])])
    V = np.array(V)
    top = len(V) - 1

    def ring(i, j):
        return 1 + i * seg + (j % seg)
    F = [[0, ring(0, j + 1), ring(0, j)] for j in range(seg)]
    for i in range(len(z) - 1):
        F += [[ring(i, j), ring(i, j + 1), ring(i + 1, j + 1), ring(i + 1, j)] for j in range(seg)]
    F += [[top, ring(len(z) - 1, j), ring(len(z) - 1, j + 1)] for j in range(seg)]
    return V, F


def _body(h=0.6, rb=0.3, steps=30):
    z = np.linspace(0.0, h, steps)
    r = rb * np.sqrt(np.clip(1 - ((z - h / 2) / (h / 2)) ** 2, 0.03, 1))
    return z[:-1], r[:-1]


def _fillet(z0, r_from, r_to, length=0.06, k=12):
    t = np.linspace(0, 1, k)
    return z0 + length * t, r_to + (r_from - r_to) * (1 - t) ** 2


def bottle(neck_r=0.05, neck_len=0.4, body_h=0.6, body_r=0.3, bend=None):
    """A round body that narrows through a concave fold into a tube (a tail on a rump).
    Returns ((V, F), z where the tube starts)."""
    zb, rb = _body(body_h, body_r)
    zf, rf = _fillet(body_h, rb[-1], neck_r)
    zn = zf[-1] + np.linspace(0, neck_len, 30)[1:]
    return _revolve(np.concatenate([zb, zf, zn]), np.concatenate([rb, rf, np.full(len(zn), neck_r)]),
                    bend=bend), zf[-1]


def grip(rod_r=0.03, fist_r=0.09, fist_h=0.12, rod_len=0.3, ramp=0.03):
    """A rod fused through a fist: rod, a short cone out to the fist, the fist, a cone back,
    rod again (one surface). Returns ((V, F), (z where the rod enters, z where it leaves))."""
    z1 = np.linspace(0, rod_len, 20)
    zc1 = rod_len + np.linspace(0, ramp, 6)[1:]
    zm = zc1[-1] + np.linspace(0, fist_h, 12)[1:]
    zc2 = zm[-1] + np.linspace(0, ramp, 6)[1:]
    z2 = zc2[-1] + np.linspace(0, rod_len, 20)[1:]
    t = np.linspace(0, 1, 6)[1:]
    z = np.concatenate([z1, zc1, zm, zc2, z2])
    r = np.concatenate([np.full(len(z1), rod_r), rod_r + (fist_r - rod_r) * t, np.full(len(zm), fist_r),
                        fist_r - (fist_r - rod_r) * t, np.full(len(z2), rod_r)])
    return _revolve(z, r), (rod_len, zc2[-1])


def _verdict(VF, region, scale=1.0, **kw):
    V, F = VF
    return R.verdict(R.Mesh.of((np.asarray(V) * scale, F)), region, terminals=[], **kw)


@pytest.mark.parametrize("scale", [1.0, 0.01, 100.0])
def test_a_tube_on_a_round_body_is_a_plug_at_any_scale(scale):
    VF, z0 = bottle()
    v = _verdict(VF, VF[0][:, 2] > z0 + 0.03, scale)
    m = v["metrics"]
    assert v["kind"] == "plug" and v["reason"] == "", v["reason"]
    assert m["loops"] == 1 and m["Q"] > 0.95 and m["slant"] > 0.95 and m["neck"] > 3 and m["room"] > 3
    ref = _verdict(VF, VF[0][:, 2] > z0 + 0.03)["metrics"]
    for k in ("Q", "aspect", "planarity", "slant", "neck", "room"):
        assert m[k] == pytest.approx(ref[k], rel=1e-6), k


def test_a_ragged_ring_is_cut_at_the_fold_a_clean_one_where_it_is():
    """A region whose border zigzags up and down the tube cannot be cut where it is (too
    irregular). The ring is moved to the cheapest closed path in a band of rings round it,
    edges along the fold costing least: there it is one flat round ring, a plug, and the cut is
    made there. A clean ring that passes where it is stays there (a cut is never moved for
    nothing)."""
    VF, z0 = bottle()
    V = VF[0]
    z, th = V[:, 2], np.arctan2(V[:, 1], V[:, 0])
    ragged = z > z0 + 0.04 + 0.03 * np.sign(np.sin(4 * th))
    v = _verdict(VF, ragged)
    assert v["here"] == {"kind": "none", "reason": R.WHY_RAGGED}
    assert v["snapped"] and v["kind"] == "plug" and v["metrics"]["planarity"] < 0.05
    ring = R.loops(R.Mesh.of(VF), v["region"])[0]["verts"]
    assert abs(float(np.median(z[ring])) - z0) < 0.01 and np.ptp(z[ring]) < 0.01    # at the fold, flat
    assert v["region"][z > z0 + 0.1].all()                                        # the part is all there
    assert _verdict(VF, ragged, snap=False)["kind"] == "none"                     # (read where it is)
    clean = z > z0 + 0.02
    v = _verdict(VF, clean)
    assert v["kind"] == "plug" and (v["region"] == clean).all()


def test_a_ring_that_fails_at_the_fold_is_not_cut_where_it_is(monkeypatch):
    """Both rings must pass: when the fold reads 'it sits flat on the body', the clean ring a
    few rings up the part is not cut either, and the fold's reason is given."""
    VF, z0 = bottle()
    clean = VF[0][:, 2] > z0 + 0.02
    real = R._judge
    calls = []

    def judge(m, reg, terms, thick, t_body, lps=None, within=None):
        out = real(m, reg, terms, thick, t_body, lps, within)
        calls.append(out["kind"])
        if len(calls) == 2:                          # (the fold's verdict)
            out["kind"], out["reason"] = "none", R.WHY_FLAT
        return out
    monkeypatch.setattr(R, "_judge", judge)
    monkeypatch.setattr(R, "_snap_all", lambda m, reg, lps: (lps, reg, True))
    v = _verdict(VF, clean)
    assert calls == ["plug", "plug"] and (v["kind"], v["reason"]) == ("none", R.WHY_FLAT)


def test_a_rod_through_a_fist_passes_through_the_hand():
    """A rod fused through a fist: the rod's two pieces meet the fist in two loops on one
    axis, the rod leaving each away from the other: 'it passes through the hand', and the fist
    stays (no plug). A rod fused to the fist on one side only is a plug."""
    VF, (z_in, z_out) = grip()
    z = VF[0][:, 2]
    v = _verdict(VF, (z < z_in - 0.01) | (z > z_out + 0.01))
    assert v["metrics"]["loops"] == 2 and v["metrics"]["through"]
    assert (v["kind"], v["reason"]) == ("none", R.WHY_THROUGH)
    assert _verdict(VF, z > z_out + 0.01)["kind"] == "plug"


def test_a_part_between_two_loops_is_joined_in_two_places():
    """The fist between two rods is the reverse: the region bridges its two loops (a membrane
    from the back to the arm), not a grip: 'joined to the body in 2 places'."""
    VF, (z_in, z_out) = grip()
    z = VF[0][:, 2]
    v = _verdict(VF, (z > z_in + 0.01) & (z < z_out - 0.01))
    assert v["metrics"]["loops"] == 2 and not v["metrics"]["through"]
    assert v["reason"] == "it is joined to the body in 2 places"


def test_a_low_dome_sits_flat_on_the_body():
    """A shallow cap on a round body: its edge is a round ring, but it stands out less than
    0.6 of its width: no neck to cut at."""
    VF, _z0 = bottle()
    z = VF[0][:, 2]
    v = _verdict(VF, z < 0.04, snap=False)
    assert (v["kind"], v["reason"]) == ("none", R.WHY_FLAT)


def test_a_part_leaving_at_a_slant_lies_along_the_body():
    """The same tube bent over right after its root, so it runs along the body's top: its
    root's normal is across the way it leaves."""
    z_root = 0.66

    def bend(z):
        return 0.0 if z <= z_root else 6.0 * (z - z_root)
    VF, z0 = bottle(bend=bend)
    v = _verdict(VF, VF[0][:, 2] > z0 + 0.01, snap=False)
    assert v["metrics"]["slant"] < R.SLANT_MIN
    assert (v["kind"], v["reason"]) == ("none", R.WHY_ALONG)


def test_a_thick_tube_on_a_thin_plate_has_no_room_for_a_plug():
    VF, z0 = bottle(neck_r=0.15, body_h=0.04, body_r=0.4)
    v = _verdict(VF, VF[0][:, 2] > z0 + 0.03, snap=False)
    assert v["metrics"]["room"] < R.ROOM_PLUG
    assert (v["kind"], v["reason"]) == ("none", R.WHY_ROOM)


def test_a_shell_of_its_own_and_the_whole_mesh():
    VF, z0 = bottle()
    V, F = VF
    n = len(V)
    V2 = np.vstack([V, V + [2.0, 0, 0]])
    F2 = F + [[i + n for i in f] for f in F]
    v = R.verdict(R.Mesh.of((V2, F2)), np.arange(n, 2 * n), terminals=[])
    assert v["kind"] == "shell" and v["metrics"]["loops"] == 0
    assert R.verdict(R.Mesh.of(VF), np.ones(n, bool), terminals=[])["reason"] == R.WHY_CORE


def test_a_region_holding_a_limb_end_or_the_thick_core_is_the_body():
    VF, z0 = bottle()
    reg = VF[0][:, 2] > z0 + 0.03
    tip = int(np.argmax(VF[0][:, 2]))
    v = R.verdict(R.Mesh.of(VF), reg, terminals=[("ground", np.array([tip]))])
    assert (v["kind"], v["reason"]) == ("none", R.WHY_CORE) and v["metrics"]["terminals"] == ["ground"]
    idx = np.nonzero(reg)[0]
    thick = {int(i): 1.0 for i in idx[: max(1, int(0.1 * len(idx)))]}
    thick.update({int(i): 0.1 for i in idx[int(0.1 * len(idx)):]})
    v = R.verdict(R.Mesh.of(VF), reg, terminals=[], thick=thick, t_body=1.0)
    assert v["reason"] == R.WHY_CORE
    thick = {int(i): 0.1 for i in idx}
    assert R.verdict(R.Mesh.of(VF), reg, terminals=[], thick=thick, t_body=1.0)["kind"] == "plug"


def test_loops_walk_round_a_vertex_where_two_loops_touch():
    """Two regions that touch the rest at one shared vertex still give one loop each, closed."""
    VF, (z_in, z_out) = grip()
    z = VF[0][:, 2]
    lps = R.loops(R.Mesh.of(VF), (z < z_in - 0.01) | (z > z_out + 0.01))
    assert len(lps) == 2 and all(lp["closed"] for lp in lps)
    assert all(len(set(lp["verts"].tolist())) == len(lp["verts"]) for lp in lps)


def test_the_verdict_does_not_depend_on_the_order_it_is_asked_in():
    VF, z0 = bottle()
    reg = VF[0][:, 2] > z0 + 0.02
    a = _verdict(VF, reg)
    _verdict(VF, VF[0][:, 2] < 0.04)
    b = _verdict(VF, reg)
    assert a["kind"] == b["kind"] and (a["region"] == b["region"]).all()
    assert {k: a["metrics"][k] for k in ("Q", "neck", "room")} == {k: b["metrics"][k] for k in ("Q", "neck", "room")}


# ---------------------------------------------------------------------------------------
# the zoo, in Blender: the verdict the product reads (parts.grow_parts) against split_off

ZOO = ["two_tails", "trunk", "dragon", "quadruped", "weapon_up", "one_wing", "tail_spikes", "dorsal_fin_quadruped",
       "bat_wings", "winged_tail", "cape", "hair_spikes", "one_wing_bat", "bat_wings_shells"]
TAILS = {"two_tails": ["tail_l", "tail_r"], "trunk": ["trunk"], "dragon": ["tail"], "quadruped": ["tail"]}


def _build(name, **opts):
    """A zoo body by its zoo_baseline name (a variant such as weapon_up is a generator with
    its own arguments)."""
    import bodies_zoo as Z
    import zoo_baseline as ZB
    _n, gen, kw = next(b for b in ZB.BODIES if b[0] == name)
    return Z.ZOO[gen](**kw, **opts)


def _ground(arr):
    """The ground contacts the limb guard (limb_guard.terminals) reads, or until it is there a
    stand-in: the surface within 3% of the body's height above its lowest point."""
    try:
        from forge_bpy import limb_guard
        return limb_guard.terminals(None, arr=arr)
    except ImportError:
        z = arr.co[:, 2]
        return [("ground", np.nonzero(z < z.min() + 0.03 * (z.max() - z.min()))[0])]


@pytest.fixture(scope="module")
def zoo_candidates():
    """Every region the product grows on the zoo bodies (appendages.find and one_sided_parts,
    through parts.grow_parts) with the verdict it read, and split_off's own outcome on it."""
    bpy = pytest.importorskip("bpy")
    from forge_bpy import appendages, joints, parts, rescue
    import forge_bpy.rings as rings_mod
    seen = []
    real_grow, real_terms = parts.grow_parts, rings_mod._terminals_of
    terms_now = {}

    def grow(arr, seeds, *a, **k):
        res = real_grow(arr, seeds, *a, **k)
        seen.extend((arr, r) for r in res if r is not None)
        return res
    parts.grow_parts = grow
    rings_mod._terminals_of = lambda me, terminals: terminals if terminals is not None else terms_now["t"]
    out = {}
    try:
        for name in ZOO:
            ob, info = _build(name)
            me = ob.data
            arr = parts.MeshArrays(me)
            arr.to_world(np.array(ob.matrix_world))
            terms_now["t"] = _ground(arr)
            seen.clear()
            appendages.from_object(ob, joints.estimate(ob))
            parts.one_sided_parts(me)
            rows = []
            for a, r in seen:
                m = r["mask"]
                m2 = me.copy()
                rep = []
                pieces = rescue.split_off(m2, m.astype(np.int32), rep)
                for _k, pm, _p in pieces:
                    bpy.data.meshes.remove(pm)
                bpy.data.meshes.remove(m2)
                lab, labels = info["truth"], info["labels"]
                vals, cnt = np.unique(lab[m], return_counts=True)
                rows.append({"mask": m, "ok": r["ok"], "why": r["why"], "verdict": r.get("verdict"),
                             "taken": len(pieces) == 1, "terms": terms_now["t"], "arr": arr,
                             "truth": {labels[int(v)]: int(c) / int(m.sum()) for v, c in zip(vals, cnt)}})
            out[name] = rows
            bpy.ops.wm.read_homefile(use_empty=True)
    finally:
        parts.grow_parts, rings_mod._terminals_of = real_grow, real_terms
    return out


def _decided_by_the_ring(row) -> bool:
    v = row["verdict"]
    return v is not None and not v["metrics"].get("core")


def test_the_verdict_agrees_with_split_off(zoo_candidates):
    """On every region the product grows (a part refused as the body itself or a limb aside:
    split_off cuts legs, the limb guard does not), the verdict says 'cut' exactly when split_off
    takes the piece, in 95% of the cases; and every disagreement fails safe but one at most."""
    rows = [r for rs in zoo_candidates.values() for r in rs if _decided_by_the_ring(r)]
    agree = sum(r["ok"] == r["taken"] for r in rows)
    unsafe = [(r["why"], r["truth"]) for r in rows if r["ok"] and not r["taken"]]
    assert len(rows) >= 30
    assert agree >= 0.95 * len(rows), (agree, len(rows), unsafe)
    assert len(unsafe) <= 1, unsafe


def test_no_cut_holds_a_limb_end_or_the_core(zoo_candidates):
    for name, rows in zoo_candidates.items():
        for r in rows:
            if not r["ok"] or r["verdict"] is None:
                continue
            assert not r["verdict"]["metrics"].get("core"), (name, r["truth"])
            for _k, idx in r["terms"]:
                assert not r["mask"][np.asarray(idx, np.int64)].any(), (name, r["truth"])


def test_todays_welded_tails_stay_plugs(zoo_candidates):
    """The tails Step 4 cuts and welds back today (two_tails, trunk, dragon, quadruped) still
    read 'plug', and split_off takes them."""
    for name, tails in TAILS.items():
        for t in tails:
            got = [r for r in zoo_candidates[name] if r["truth"].get(t, 0) > 0.9]
            assert got, (name, t)
            for r in got:
                assert r["verdict"]["kind"] == "plug" and r["ok"] and r["taken"], (name, t, r["why"])


def test_a_sword_judged_on_itself_is_cut_at_the_fist(zoo_candidates):
    """weapon_up: a sword fused into the fist, its grip ending inside the hand (one ring, not
    two: there is no 'passes through' here). The regions grown from it today reach past the fist
    onto the wrist; judged on the sword itself - the part of the body that has no mirror image,
    as the mirror-difference islands will hand it over - the verdict is a plug at the fist, and
    nothing of the hand or the arm is in it."""
    from forge_bpy import parts
    ob, info = _build("weapon_up")
    try:
        arr = parts.MeshArrays(ob.data)
        arr.to_world(np.array(ob.matrix_world))
        lab, labels = info["truth"], info["labels"]
        sword = lab == labels.index("sword_r")
        v = R.verdict(arr, sword, terminals=_ground(arr))
        assert v["kind"] == "plug" and v["metrics"]["loops"] == 1, v["reason"]
        assert not (v["region"] & (lab == labels.index("arm_r"))).any()
    finally:
        import bpy
        bpy.ops.wm.read_homefile(use_empty=True)


def test_the_verdict_is_the_same_on_every_run(zoo_candidates):
    for name in ("two_tails", "weapon_up"):
        for r in zoo_candidates[name]:
            v = R.verdict(r["arr"], r["mask"], terminals=r["terms"])
            again = R.verdict(r["arr"], r["mask"], terminals=r["terms"])
            assert (v["kind"], v["reason"]) == (again["kind"], again["reason"])
            assert {k: x for k, x in v["metrics"].items() if isinstance(x, float)} == \
                {k: x for k, x in again["metrics"].items() if isinstance(x, float)}
