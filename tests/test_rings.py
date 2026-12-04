"""The cut verdict (forge_bpy.rings): one verdict per region Forge would cut off, measured on
the ring where the cut is made.

Pure numpy first: the loop measures on synthetic loops reproduce the table the plan checked
them on (the plan's ring_check table: round, oval, slot, ragged, crescent, a root leaving
sideways), the verdict's reasons come in the plan's order, and whole meshes built here (a body
narrowing into a tube, a rod fused through a fist, a low dome, a tube bent over along the body,
a thick tube on a thin plate, a ring round a tube that goes on, a ring past an elbow bent up to
90 degrees, a long body tapering into its tail, a rod through a fist judged on one side, twin
tubes out of one body, a fist between a rod and a thin strand, a shell of its own) give the
expected verdict at x0.01 and x100, and a bent arm still has a twin root where its straight twin
leaves the body; a ragged ring is cut at the fold, a clean one where it is;
without the limb guard a cut never reaches the ground, and a limb guard that fails cuts nothing.
Then the zoo, in Blender: the verdict the product reads agrees with rescue.split_off's own
outcome (three measures, each held), no cut holds a leg, a part standing on the ground or a
piece of an arm without a twin (checked against the zoo's ground truth, not against what the
verdict was given), today's welded tails stay plugs (plain and +ai), a sword grown into the hand
is never cut and the parts plan leaves the hand on the arm - straight or bent at the elbow, and
a plain arm bent at the elbow stays on the body - a sword through the fist is not cut at the
fist, a tail the body tapers into is still cut, a limb in another pose is a pair while two
fused tentacles are kept, a sword judged on itself is cut at the fist (through the fist: 'it
passes through the hand'), and the verdict is the same on every run.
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
    # the table's Q (4 pi A / L^2 on the loop as it is) is 0.15; the verdict reads Q on the loop
    # smoothed SMOOTH_ROUNDS times in its own plane (an edge zigzag is no ragged root), 0.22
    assert g["Q_raw"] == pytest.approx(0.15, abs=0.005) and g["Q"] == pytest.approx(0.22, abs=0.01)
    assert g["Q"] < R.PLUG_Q and not g["monotone"] and g["turns"] > 2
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
    (ROUND, {"core": True, "limb_check_failed": True}, "none", R.WHY_LIMB_CHECK),
    (ROUND, {"girth": 1.1}, "none", R.WHY_ACROSS),
    (ROUND, {"girth": 2.5}, "plug", ""),
    (ROUND, {"loops": 2, "through": True}, "none", R.WHY_THROUGH),
    (ROUND, {"through": True}, "none", R.WHY_THROUGH),          # (one ring: the rod comes out past the fist)
    (ROUND, {"through": True, "closed": False}, "none", R.WHY_OPEN),
    (ROUND, {"loops": 3}, "none", "it is joined to the body in 3 places"),
    (ROUND, {"loops": 0}, "shell", ""),
    (ROUND, {"closed": False}, "none", R.WHY_OPEN),
])
def test_the_verdict_and_its_first_failing_reason(loop, kw, kind, reason):
    assert R.decide(_met(loop, **kw)) == (kind, reason)


def test_reasons_come_in_the_plans_order():
    """The first failing test names the reason: the body itself before the places it is
    joined, before a root along the body, before no neck, before too little room."""
    m = _met(ROUND, flow=SIDEWAYS, neck=0.1, room=0.1)
    assert R.decide(m)[1] == R.WHY_ALONG
    assert R.decide(dict(m, girth=1.1))[1] == R.WHY_ACROSS
    assert R.decide(dict(m, girth=1.1, loops=2))[1] == "it is joined to the body in 2 places"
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


def grip(rod_r=0.03, fist_r=0.09, fist_h=0.12, rod_len=0.3, ramp=0.03, rod2_r=None):
    """A rod fused through a fist: rod, a short cone out to the fist, the fist, a cone back,
    rod again (one surface; rod2_r: the second rod's radius, else rod_r). Returns ((V, F), (z
    where the rod enters, z where it leaves))."""
    rod2_r = rod_r if rod2_r is None else rod2_r
    z1 = np.linspace(0, rod_len, 20)
    zc1 = rod_len + np.linspace(0, ramp, 6)[1:]
    zm = zc1[-1] + np.linspace(0, fist_h, 12)[1:]
    zc2 = zm[-1] + np.linspace(0, ramp, 6)[1:]
    z2 = zc2[-1] + np.linspace(0, rod_len, 20)[1:]
    t = np.linspace(0, 1, 6)[1:]
    z = np.concatenate([z1, zc1, zm, zc2, z2])
    r = np.concatenate([np.full(len(z1), rod_r), rod_r + (fist_r - rod_r) * t, np.full(len(zm), fist_r),
                        fist_r - (fist_r - rod2_r) * t, np.full(len(z2), rod2_r)])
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


@pytest.mark.parametrize("scale", [1.0, 0.01, 100.0])
def test_a_ring_round_a_limb_that_goes_on_is_not_a_root(scale):
    """A ring half way along the tube: the body under it goes on as thin as the ring (the
    forearm under a hand cut off with its sword), so it is a cut across a limb, not a root -
    at any scale. The whole tube, cut where it meets the round body, is a root (the slice
    under its ring is the body, far wider)."""
    VF, z0 = bottle()
    z = VF[0][:, 2]
    v = _verdict(VF, z > z0 + 0.2, scale)
    assert (v["kind"], v["reason"]) == ("none", R.WHY_ACROSS)
    assert v["metrics"]["girth"] == pytest.approx(1.0, abs=0.15)
    assert R.WHY_ACROSS in R.NOT_A_PART
    w = _verdict(VF, z > z0 + 0.03, scale)
    assert w["kind"] == "plug" and w["metrics"]["girth"] >= R.GIRTH_JUMP


def _sweep(path, radius, seg=32):
    """A closed tube of `radius` along a polyline (frames carried along it without twist),
    capped with a pole at each end; faces wound outward."""
    P = np.asarray(path, float)
    tang = np.gradient(P, axis=0)
    tang /= np.linalg.norm(tang, axis=1, keepdims=True)
    ref = np.array([1.0, 0, 0]) if abs(tang[0, 0]) < 0.9 else np.array([0, 1.0, 0])
    u = np.cross(tang[0], ref)
    us = [u / np.linalg.norm(u)]
    for i in range(1, len(P)):
        u = us[-1] - tang[i] * (us[-1] @ tang[i])
        us.append(u / np.linalg.norm(u))
    th = 2 * np.pi * np.arange(seg) / seg
    V = [P[0] - tang[0] * 0.5 * np.linalg.norm(P[1] - P[0])]
    for i in range(len(P)):
        v = np.cross(tang[i], us[i])
        V += [P[i] + radius * (math.cos(t) * us[i] + math.sin(t) * v) for t in th]
    V.append(P[-1] + tang[-1] * 0.5 * np.linalg.norm(P[-1] - P[-2]))
    top = len(V) - 1

    def ring(i, j):
        return 1 + i * seg + (j % seg)
    F = [[0, ring(0, j + 1), ring(0, j)] for j in range(seg)]
    for i in range(len(P) - 1):
        F += [[ring(i, j), ring(i, j + 1), ring(i + 1, j + 1), ring(i + 1, j)] for j in range(seg)]
    F += [[top, ring(len(P) - 1, j), ring(len(P) - 1, j + 1)] for j in range(seg)]
    return np.array(V), F


def bent_tube(angle, r=0.04, bend=1.5):
    """An upper arm, an elbow bent `angle` degrees round `bend` radii, a forearm. Returns
    ((V, F), end of the bend, the forearm's direction)."""
    a = math.radians(angle)
    Rb = bend * r
    up = [(x, 0.0, 0.0) for x in np.linspace(-0.4, 0.0, 40)]
    arc = [(Rb * math.sin(t), 0.0, Rb - Rb * math.cos(t)) for t in np.linspace(0, a, 12)[1:]]
    e = np.array(arc[-1])
    d = np.array([math.cos(a), 0.0, math.sin(a)])
    fore = [tuple(e + d * s) for s in np.linspace(0, 0.4, 40)[1:]]
    return _sweep(up + arc + fore, r), e, d


@pytest.mark.parametrize("angle", [30, 60, 90])
@pytest.mark.parametrize("past", [1.0, 2.0, 3.0])
def test_a_ring_round_a_bent_limb_is_not_a_root(angle, past):
    """A ring round the forearm one to three radii past an elbow bent up to 90 degrees round
    1.5 of its radii (a tight elbow): the slices under it follow the arm round the bend and stay
    as thin as the ring, so it is a cut across a limb (the hand with its sword taken off a bent
    arm), never a root. (A straight slice there runs into the bend and does not close: read
    alone, it would pass for the body widening.)"""
    VF, e, d = bent_tube(angle)
    v = _verdict(VF, (VF[0] - e) @ d > past * 0.04)
    assert (v["kind"], v["reason"]) == ("none", R.WHY_ACROSS), v["metrics"].get("girth")
    assert v["metrics"]["girth_walk"] == R.GIRTH_WALK


@pytest.mark.parametrize("scale", [0.01, 100.0])
def test_the_bent_limb_reads_the_same_at_any_scale(scale):
    VF, e, d = bent_tube(90)
    reg = (VF[0] - e) @ d > 0.04
    v, ref = _verdict(VF, reg, scale), _verdict(VF, reg)
    assert v["kind"] == ref["kind"] == "none" and v["reason"] == R.WHY_ACROSS
    assert v["metrics"]["girth"] == pytest.approx(ref["metrics"]["girth"], rel=1e-6)


@pytest.mark.parametrize("body_r, body_h", [(0.1, 0.6), (0.125, 0.6), (0.15, 1.0)])
def test_a_tail_where_the_body_tapers_into_it_is_a_root(body_r, body_h):
    """A long body narrowing into its tail over a few tail radii (a lizard, a fish, a dragon's
    rump: two to three tail radii wide, its length 2.4 to 3.3 times its width): the slices
    under the tail's ring stay close to its size for a radius or two, then the body widens past
    sections.JUMP times - a root, as today's cut takes it, not a limb that goes on."""
    VF, z0 = bottle(neck_r=0.05, body_r=body_r, body_h=body_h)
    v = _verdict(VF, VF[0][:, 2] > z0 + 0.03)
    assert v["kind"] == "plug", v["reason"]
    assert v["metrics"]["girth"] >= R.GIRTH_JUMP and v["metrics"]["girth_walk"] >= 1.0


def closed_fist(rod_r=0.03, fist_r=0.09, fist_h=0.12, rod_len=0.3, ramp=0.03):
    """A rod fused into a fist whose other side is closed (the grip ends inside the hand).
    Returns ((V, F), z where the rod enters)."""
    z1 = np.linspace(0, rod_len, 20)
    t = np.linspace(0, 1, 6)[1:]
    zc = rod_len + ramp * t
    zm = zc[-1] + np.linspace(0, fist_h, 12)[1:]
    zt = zm[-1] + 0.05 * t
    z = np.concatenate([z1, zc, zm, zt])
    r = np.concatenate([np.full(len(z1), rod_r), rod_r + (fist_r - rod_r) * t, np.full(len(zm), fist_r),
                        fist_r * np.sqrt(np.maximum(1 - t ** 2, 0.05))])
    return _revolve(z, r), rod_len


@pytest.mark.parametrize("scale", [1.0, 0.01, 100.0])
def test_a_rod_through_a_fist_judged_on_one_side_passes_through_the_hand(scale):
    """The finders grow one side of a held prop (the blade side of a sword whose grip runs on
    through the fist to a pommel): one ring, at the fist. Straight on along its axis, past the
    fist, the rod comes out again as thick as it went in, and the fist between is thinner than
    the body's core (CORE_THICK x the trunk): 'it passes through the hand', not a plug - so the
    blade is not cut off at the fist with the grip left in the hand. Without the trunk's
    thickness nothing tells a fist from the body: read as before (a plug). A rod whose fist is
    closed on the other side (the grip ends in the hand) is a plug."""
    VF, (z_in, z_out) = grip()
    z = VF[0][:, 2]
    v = _verdict(VF, z > z_out + 0.01, scale, t_body=1.0 * scale)
    assert (v["kind"], v["reason"]) == ("none", R.WHY_THROUGH) and v["metrics"]["through"]
    assert v["metrics"]["loops"] == 1
    assert _verdict(VF, z > z_out + 0.01, scale)["kind"] == "plug"            # (no trunk thickness)
    VF2, z2 = closed_fist()
    w = _verdict(VF2, VF2[0][:, 2] < z2 - 0.01, scale, t_body=1.0 * scale)
    assert w["kind"] == "plug" and not w["metrics"]["through"]


def test_twin_tubes_through_one_body_are_a_pair_not_a_grip():
    """The same rod and fist turned on its side and centred on the mirror plane (X = 0): two
    tubes out of one body, each the other's mirror image (two tails out of one rump, a pair of
    arms through the shoulders). One of them comes out where the other's ring is mirrored:
    a pair, not a grip - it stays a plug. Moved off the middle it is a grip again."""
    VF, (z_in, z_out) = grip()
    V, F = VF
    zmid = 0.5 * (z_in + z_out)
    side = np.stack([V[:, 2] - zmid, V[:, 1], V[:, 0] + 1.0], 1)
    v = _verdict((side, F), side[:, 0] > z_out - zmid + 0.01, t_body=1.0)
    assert v["kind"] == "plug" and not v["metrics"]["through"]
    off = side + [0.5, 0.0, 0.0]
    w = _verdict((off, F), off[:, 0] > z_out - zmid + 0.51, t_body=1.0)
    assert (w["kind"], w["reason"]) == ("none", R.WHY_THROUGH)


def _join(*meshes):
    V, F, n = [], [], 0
    for v, f in meshes:
        V.append(np.asarray(v, float))
        F += [[i + n for i in face] for face in f]
        n += len(v)
    return np.vstack(V), F


@pytest.mark.parametrize("scale", [1.0, 0.01, 100.0])
def test_a_limb_whose_twin_differs_still_has_a_twin_root(scale):
    """parts.twin_root: the right arm bent forward at the elbow, the left one straight - the
    two no longer match (parts.has_twin fails), but a limb about as thick as the right arm's
    root leaves the body where that root is mirrored (X -> -X): one of a pair, which the plan
    keeps instead of cutting at the shoulder. With no left arm, or for a root on the middle
    (a tail mirrors onto itself), there is no twin root."""
    from forge_bpy import parts
    r = 0.05
    body = _revolve(np.linspace(0.6, 1.4, 20), np.full(20, 0.2))
    left = _sweep([(0.2 + 0.6 * t, 0.0, 1.2) for t in np.linspace(0, 1, 30)], r)
    bend = [(-0.2 - 0.3 * t, 0.0, 1.2) for t in np.linspace(0, 1, 15)] + \
        [(-0.5 - 0.1 * math.sin(a), -0.1 + 0.1 * math.cos(a), 1.2) for a in np.linspace(0, math.pi / 2, 10)[1:]] + \
        [(-0.6, -0.1 - 0.3 * t, 1.2) for t in np.linspace(0, 1, 15)[1:]]
    right = _sweep(bend, r)
    ring = (np.array([-0.21, 0.0, 1.2]) * scale, np.array([1.0, 0.0, 0.0]), r * scale)
    both = _join(body, left, right)
    assert parts.twin_root((both[0] * scale, both[1]), ring)
    alone = _join(body, right)
    assert not parts.twin_root((alone[0] * scale, alone[1]), ring)
    tail = (np.array([0.0, 0.2, 0.8]) * scale, np.array([0.0, -1.0, 0.0]), r * scale)
    assert not parts.twin_root((both[0] * scale, both[1]), tail)


def test_a_thin_strand_on_to_the_body_is_a_second_place_it_is_joined():
    """A fist between a rod and a strand a fifth as thick that runs on: the strand still holds
    the part on, however short its ring - 'joined in 2 places', never a one-ring plug (split_off
    refuses such a piece: its root is two rings)."""
    VF, (z_in, z_out) = grip(rod2_r=0.006)
    z = VF[0][:, 2]
    v = _verdict(VF, (z > z_in + 0.01) & (z < z_out + 0.03))
    assert v["metrics"]["loops"] == 2
    assert (v["kind"], v["reason"]) == ("none", "it is joined to the body in 2 places")


def _no_limb_guard(monkeypatch):
    import forge_bpy
    monkeypatch.setitem(sys.modules, "forge_bpy.limb_guard", None)      # (import raises ImportError)
    monkeypatch.delattr(forge_bpy, "limb_guard", raising=False)


def test_without_the_limb_guard_a_cut_never_reaches_the_ground(monkeypatch):
    """No limb guard: the verdict stands in for its ground contacts with the band within
    GROUND_BAND of the height above the lowest point. A region reaching the ground is the body
    (a leg, what it stands on); the tube on top is still a plug."""
    _no_limb_guard(monkeypatch)
    VF, z0 = bottle()
    m = R.Mesh.of(VF)
    z = VF[0][:, 2]
    low = R.verdict(m, z < 0.04, snap=False)
    assert (low["kind"], low["reason"]) == ("none", R.WHY_CORE) and low["metrics"]["terminals"] == ["ground"]
    assert R.verdict(m, z > z0 + 0.03)["kind"] == "plug"
    (kind, idx), = R.limb_ends(m)
    assert kind == "ground" and (z[idx] <= z.min() + R.GROUND_BAND * np.ptp(z)).all()


def test_a_limb_guard_that_fails_cuts_nothing(monkeypatch):
    """The limb guard is there but fails on this body: nothing is cut, and the reason says so
    (never a silent 'plug' without the limb check)."""
    import types

    import forge_bpy
    fake = types.ModuleType("forge_bpy.limb_guard")

    def terminals(*_a, **_k):
        raise RuntimeError("no ground")
    fake.terminals = terminals
    monkeypatch.setitem(sys.modules, "forge_bpy.limb_guard", fake)
    monkeypatch.setattr(forge_bpy, "limb_guard", fake, raising=False)
    VF, z0 = bottle()
    v = R.verdict(R.Mesh.of(VF), VF[0][:, 2] > z0 + 0.03)
    assert (v["kind"], v["reason"]) == ("none", R.WHY_LIMB_CHECK)
    assert [k for k, _v in R.limb_ends(R.Mesh.of(VF))] == [R.LIMB_CHECK_FAILED]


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

# plain bodies, and the AI-like surface (+ai) of the welded tails closest to the cut-offs and of
# the one body whose verdict split_off overrules (dorsal_fin_quadruped+ai's tail)
ZOO = ["two_tails", "trunk", "dragon", "quadruped", "weapon_up", "weapon_in_hand", "one_wing", "tail_spikes",
       "dorsal_fin_quadruped", "bat_wings", "winged_tail", "cape", "hair_spikes", "one_wing_bat",
       "two_tails+ai", "quadruped+ai", "quadruped_shells+ai", "dorsal_fin_quadruped+ai", "trunk+ai"]
# poses the zoo itself does not hold (bodies_zoo options, off in the zoo): the hand with its
# sword on an arm bent 90 degrees at the elbow
VARIANTS = {"weapon_bent": ("weapon_in_hand", {"point": "up", "elbow": 90.0, "elbow_dir": "up"})}
ZOO += list(VARIANTS)
TAILS = {"two_tails": ["tail_l", "tail_r"], "trunk": ["trunk"], "dragon": ["tail"], "quadruped": ["tail"],
         "two_tails+ai": ["tail_l", "tail_r"], "trunk+ai": ["trunk"], "quadruped+ai": ["tail"],
         "quadruped_shells+ai": ["tail"]}
CONTACT = 0.01         # the test's own ground: a part of the zoo's truth that comes within this share
                       # of the height of the lowest point stands on the ground (sections.CONTACT_BAND,
                       # a foot's band; the verdict's own stand-in is a 3% band of vertices)


def _build(name, **opts):
    """A zoo body by its zoo_baseline name, "+ai" for the AI-like surface (a variant such as
    weapon_up is a generator with its own arguments), or a VARIANTS name."""
    import zoo_baseline as ZB
    if name in VARIANTS:
        key, extra = VARIANTS[name]
        opts = {**extra, **opts}
        name = key
    key, ai = name.split("+")[0], name.endswith("+ai")
    _n, gen, kw = next(b for b in ZB.BODIES + ZB.BODIES_V2 if b[0] == key)
    return ZB.generator(gen)(**kw, **(ZB.AI if ai else {}), **opts)


@pytest.fixture(scope="module")
def zoo_candidates():
    """Every region the product grows on the zoo bodies (appendages.find and one_sided_parts,
    through parts.grow_parts) with the verdict it read on its own limb ends (rings.limb_ends:
    nothing is handed to it here), split_off's own outcome on it, and the zoo's ground truth."""
    bpy = pytest.importorskip("bpy")
    from forge_bpy import appendages, joints, parts, rescue
    seen = []
    real_grow = parts.grow_parts

    def grow(arr, seeds, *a, **k):
        res = real_grow(arr, seeds, *a, **k)
        seen.extend((arr, r) for r in res if r is not None)
        return res
    parts.grow_parts = grow
    out = {}
    try:
        for name in ZOO:
            ob, info = _build(name)
            me = ob.data
            seen.clear()
            appendages.from_object(ob, joints.estimate(ob))
            parts.one_sided_parts(me)
            lab, labels = info["truth"], info["labels"]
            rows = []
            for arr, r in seen:
                m = r["mask"]
                if r.get("verdict") is None:
                    continue                          # (grew over the body: the grow step refuses it)
                m2 = me.copy()
                rep = []
                pieces = rescue.split_off(m2, m.astype(np.int32), rep)
                for _k, pm, _p in pieces:
                    bpy.data.meshes.remove(pm)
                bpy.data.meshes.remove(m2)
                vals, cnt = np.unique(lab[m], return_counts=True)
                z = arr.co[:, 2]
                low = z <= z.min() + CONTACT * np.ptp(z)
                rows.append({"mask": m, "ok": r["ok"], "why": r["why"], "verdict": r["verdict"],
                             "taken": len(pieces) == 1, "arr": arr, "lab": lab, "labels": list(labels),
                             "ground": np.isin(lab, np.unique(lab[low])), "ring": r.get("ring"),
                             "twin": parts.has_twin(arr, m, r["thickness"]) or parts.twin_root(arr, r.get("ring")),
                             "truth": {labels[int(v)]: int(c) / int(m.sum()) for v, c in zip(vals, cnt)}})
            out[name] = rows
            bpy.ops.wm.read_homefile(use_empty=True)
    finally:
        parts.grow_parts = real_grow
    return out


def test_the_verdict_agrees_with_split_off(zoo_candidates):
    """The verdict says 'cut' exactly when rescue.split_off takes the piece - measured three
    ways, each held to what it reads today so that a later recalibration cannot hide a drop:
    - over every region the product grows (the plan's literal 'candidates'): about 68% (on
      this fixture 69 of 102). The rest are mostly regions that are the body or a limb (legs and
      tentacles on the ground, a hand cut off with its sword): split_off would cut them, the
      verdict refuses them (rings.NOT_A_PART), as it must;
    - over the regions the verdict reads as parts (not NOT_A_PART): about 90%;
    - over those parts without the slots (a long thin root: split_off's narrower cone takes
      some, the plan waits for the wedge plug): at least 95%, the plan's figure.
    The plan asks 95% of the candidates; the verdict meets it on the parts without the slots
    only (rings.CALIBRATION states the deviation; the lead decides which measure stands). At
    most one disagreement cuts what split_off refuses (the finned quadruped's +ai tail); every
    other part is a safe refusal of a slot or of a pad with no neck."""
    from forge_bpy import rings
    allr = [r for rs in zoo_candidates.values() for r in rs]
    rows = [r for r in allr if r["verdict"]["reason"] not in rings.NOT_A_PART]
    rest = [r for r in rows if r["verdict"]["kind"] != "slot"]
    unsafe = [(r["why"], r["truth"]) for r in rows if r["ok"] and not r["taken"]]
    safe = [(r["why"], r["truth"]) for r in rows if not r["ok"] and r["taken"]]

    def share(rs):
        return sum(r["ok"] == r["taken"] for r in rs), len(rs)
    numbers = {"all regions": share(allr), "parts": share(rows), "parts without slots": share(rest)}
    print("verdict == split_off:", {k: f"{a}/{n} = {a / max(n, 1):.3f}" for k, (a, n) in numbers.items()})
    assert len(rows) >= 30
    for k, floor in (("all regions", 0.65), ("parts", 0.88), ("parts without slots", 0.95)):
        a, n = numbers[k]
        assert a >= floor * n, (k, a, n, numbers)
    assert len(unsafe) <= 1, unsafe
    assert all(w in (rings.WHY_SLOT, rings.WHY_FLAT) for w, _t in safe), safe


def test_no_cut_holds_a_leg_the_ground_or_part_of_an_arm(zoo_candidates):
    """Checked against the zoo's own ground truth, never against what the verdict was given:
    no region the verdict lets through holds a vertex of a leg, or of any part of the truth
    that stands on the ground (a part coming within CONTACT of the lowest point: a stricter
    band than the verdict's own, read per part, so a cut that took the upper half of a
    tentacle would show). A region holding a piece of an arm cut across it may read 'plug' only
    when it is one of a pair, which the plan never cuts (parts.has_twin, or parts.twin_root for
    a twin in another pose: the arm with the sword bent at the elbow, its twin straight)."""
    bad = []
    for name, rows in zoo_candidates.items():
        for r in rows:
            if not r["ok"]:
                continue
            m, lab, labels = r["mask"], r["lab"], r["labels"]
            for i, l in enumerate(labels):
                share = float((m & (lab == i)).sum()) / max(int((lab == i).sum()), 1)
                if l.startswith("leg") and share > 0:
                    bad.append((name, "leg", l, share, r["truth"]))
                if l.startswith("arm") and 0.01 < share < 0.95 and not r["twin"]:
                    bad.append((name, "arm cut across", l, share, r["truth"]))
            if (m & r["ground"]).any():
                bad.append((name, "ground", r["truth"]))
    assert not bad, bad


def test_todays_welded_tails_stay_plugs(zoo_candidates):
    """The tails Step 4 cuts and welds back today (two_tails, trunk, dragon, quadruped, and the
    AI-like surfaces whose tail roots lie nearest the slant cut-off) still read 'plug', and
    split_off takes them."""
    for name, tails in TAILS.items():
        for t in tails:
            got = [r for r in zoo_candidates[name] if r["truth"].get(t, 0) > 0.9]
            assert got, (name, t)
            for r in got:
                assert r["verdict"]["kind"] == "plug" and r["ok"] and r["taken"], (name, t, r["why"])


def test_a_sword_grown_into_the_hand_is_not_cut(zoo_candidates):
    """weapon_up and weapon_in_hand: the regions grown from the sword reach past the fist onto
    the forearm. Their ring goes round the forearm, which goes on past it as thin as the ring:
    'its ring cuts across a limb', or they are refused otherwise - never cut, so the hand stays
    on the arm."""
    from forge_bpy import rings
    for name in ("weapon_up", "weapon_in_hand"):
        grown = [r for r in zoo_candidates[name] if r["truth"].get("sword_r", 0) > 0.5]
        assert grown, name
        assert not any(r["ok"] for r in grown), [(r["why"], r["truth"]) for r in grown]
        assert any(r["verdict"]["reason"] == rings.WHY_ACROSS for r in grown), [r["why"] for r in grown]


BENT = {                # the arm bent at the elbow (bodies_zoo elbow, off in the zoo)
    "sword up, elbow up 90": {"point": "up", "elbow": 90.0, "elbow_dir": "up"},
    "short sword up, elbow forward 60": {"point": "up", "length": 0.4, "elbow": 60.0, "elbow_dir": "forward"},
    "sword forward, elbow up 90": {"point": "forward", "elbow": 90.0, "elbow_dir": "up"},
    "sword along the arm, elbow forward 90": {"point": "out", "elbow": 90.0, "elbow_dir": "forward"},
}


@pytest.mark.parametrize("name, opts", [("weapon_up", {}), ("weapon_in_hand", {})]
                         + [("weapon_in_hand", o) for o in BENT.values()]
                         + [("humanoid_raised_arm", {"arm_dz": 0.0, "elbow": 90.0, "elbow_dir": "forward"})],
                         ids=["weapon_up", "weapon_in_hand"] + list(BENT) + ["plain arm, elbow forward 90"])
def test_the_plan_never_cuts_the_hand_with_the_sword(name, opts):
    """The parts plan (steps.plan_parts) for Symmetry Left and Right: no planned cut holds a
    vertex of an arm. On weapon_up the sword's own region is refused at the fist, and the mirror
    test's wider region from the same sword (the hand with it) is not cut either. With the arm
    bent at the elbow the region grown from the sword ends at the elbow (its ring across the
    upper arm's end: the walk under it turns the corner and finds the arm going on) or takes
    the whole arm to the shoulder (a real root, but the other arm leaves the body where its
    root is mirrored: one of a pair whose twin differs, kept) - the hand stays on the arm and
    the arm on the body. A plain humanoid with one elbow bent likewise keeps both arms."""
    pytest.importorskip("bpy")
    import bpy
    import zoo_baseline as ZB
    from forge_bpy import density
    ob, info = _build(name, **opts)
    try:
        me = ob.data
        lab, labels = info["truth"], info["labels"]
        arm = np.isin(lab, [i for i, l in enumerate(labels) if l.startswith("arm")])
        S = ZB.as_forge_body(ob)
        for side in ("left", "right"):
            S.plan_parts(recompute=True, side=side)
            ids = density.read_split(me)
            assert ids is None or not (ids[arm] > 0).any(), (side, dict(ob["forge_plan"]))
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)


@pytest.mark.parametrize("name, words", [("humanoid_raised_arm", "a pose differs"),
                                         ("tentacles", "a shape differs")])
def test_a_limb_in_another_pose_or_shape_is_the_body_itself(name, words):
    """The cut and the mirror are two decisions. The raised arm's one-sided region holds its
    shoulder: never cut ('it takes part of the body itself'). Two tentacles fused into one on
    one side reach the ground: never cut either. Neither is a part the mirror can take off:
    it is the body itself that is not symmetric (another pose, another shape), the one reason
    the body is not mirrored - said for the body, from either side, and the twin rows no
    longer say a side is used."""
    pytest.importorskip("bpy")
    import bpy
    import zoo_baseline as ZB
    ob, _info = _build(name)
    try:
        S = ZB.as_forge_body(ob)
        for side in ("left", "right"):
            S.plan_parts(recompute=True, side=side)
            plan = dict(ob["forge_plan"])
            blocked = str(ob.data.get("forge_mirror_blocked") or "")
            assert blocked.startswith("not symmetric") and words in blocked, (side, blocked, plan)
            assert plan["the body"].startswith(f"NOT mirrored, {words}"), plan
            assert not any("chosen side is used" in str(w) for w in plan.values()), plan
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)


def test_a_sword_judged_on_itself_is_cut_at_the_fist(zoo_candidates):
    """weapon_up: a sword fused into the fist, its grip ending inside the hand (one ring, not
    two: there is no 'passes through' here). Judged on the sword itself - the part of the body
    that has no mirror image, as the mirror-difference islands will hand it over - the verdict
    is a plug at the fist, and nothing of the hand or the arm is in it."""
    from forge_bpy import parts
    ob, info = _build("weapon_up")
    try:
        arr = parts.MeshArrays(ob.data)
        arr.to_world(np.array(ob.matrix_world))
        lab, labels = info["truth"], info["labels"]
        sword = lab == labels.index("sword_r")
        v = R.verdict(arr, sword)
        assert v["kind"] == "plug" and v["metrics"]["loops"] == 1, v["reason"]
        assert not (v["region"] & (lab == labels.index("arm_r"))).any()
    finally:
        import bpy
        bpy.ops.wm.read_homefile(use_empty=True)


@pytest.mark.parametrize("style", ["long", "hang"])
def test_a_tail_the_body_tapers_into_is_still_cut(style):
    """A quadruped whose tail leaves the rump twice its own thickness and narrows along its
    length (bodies_zoo quadruped tail_root=2, off in the zoo: the body tapers into it). The
    walk under its ring sees the body widen past sections.JUMP: a root, so the plan cuts the
    tail off and welds it back as before, and the cut holds the tail alone."""
    pytest.importorskip("bpy")
    import bpy
    import bodies_zoo as Z
    import zoo_baseline as ZB
    from forge_bpy import density, parts
    seen = []
    real = parts.grow_parts

    def grow(arr, seeds, *a, **k):
        res = real(arr, seeds, *a, **k)
        seen.extend(r for r in res if r is not None)
        return res
    ob, info = Z.ZOO["quadruped"](tail_root=2.0, tail_style=style)
    parts.grow_parts = grow
    try:
        me = ob.data
        lab, labels = info["truth"], info["labels"]
        tail = lab == labels.index("tail")
        ZB.as_forge_body(ob).plan_parts(recompute=True, side="left")
        ids = density.read_split(me)
        assert ids is not None, dict(ob["forge_plan"])
        cut = [ids == k for k in np.unique(ids[tail]) if k > 0]
        assert len(cut) == 1 and (cut[0] & tail).sum() >= 0.9 * tail.sum() and (cut[0] & ~tail).sum() <= 0.05 * cut[0].sum()
        grown = [r for r in seen if "verdict" in r and (r["mask"] & tail).sum() > 0.9 * r["mask"].sum()]
        assert grown and all(r["verdict"]["kind"] == "plug" and r["verdict"]["metrics"]["girth"] >= R.GIRTH_JUMP
                             for r in grown)
    finally:
        parts.grow_parts = real
        bpy.ops.wm.read_homefile(use_empty=True)


def test_the_plan_never_cuts_a_sword_that_passes_through_the_fist():
    """The zoo's sword with its grip running on through the fist to a pommel, pointing
    forward: the finders grow the blade side alone, one ring at the fist. Its axis comes out
    again past the fist as the grip and pommel: 'it passes through the hand' - the blade is not
    cut off with the grip left in the hand. The mirror still goes on: the sword is neither
    copied nor lost, it is rebuilt from the original after the mirror (nearly all of it in the
    rebuild map), from either side."""
    pytest.importorskip("bpy")
    import bpy
    import bodies_zoo as Z
    import zoo_baseline as ZB
    from forge_bpy import density
    ob, info = Z.ZOO["weapon_in_hand"](point="forward", through=True)
    try:
        me = ob.data
        lab, labels = info["truth"], info["labels"]
        sword = lab == labels.index("sword_r")
        S = ZB.as_forge_body(ob)
        for side in ("left", "right"):
            S.plan_parts(recompute=True, side=side)
            ids = density.read_split(me)
            assert ids is None or not (ids[sword] > 0).any(), (side, dict(ob["forge_plan"]))
            assert not me.get("forge_mirror_blocked"), (side, dict(ob["forge_plan"]))
            rb = density.read_rebuild(me)
            assert rb is not None and (rb[sword] > 0).mean() >= 0.95, (side, dict(ob["forge_plan"]))
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)


@pytest.mark.parametrize("point", ["up", "forward"])
def test_a_sword_through_the_fist_judged_on_itself_passes_through_the_hand(point):
    """The zoo's sword with its grip running on through the fist to a pommel (bodies_zoo.weapon
    through=True). Judged on the sword itself (blade side and pommel side: two rings on one
    axis, the sword leaving each away from the other) the verdict reads 'it passes through the
    hand', and the hand stays. (The finders today grow either the blade side alone - cut at
    the fist, the pommel left in the hand - or the sword with the hand, refused; the through-
    hand cut with a rebuilt grip is the held-prop work's.)"""
    pytest.importorskip("bpy")
    import bpy
    import bodies_zoo as Z
    from forge_bpy import parts
    ob, info = Z.ZOO["weapon_in_hand"](point=point, through=True)
    try:
        arr = parts.MeshArrays(ob.data)
        arr.to_world(np.array(ob.matrix_world))
        lab, labels = info["truth"], info["labels"]
        v = R.verdict(arr, lab == labels.index("sword_r"))
        assert v["metrics"]["loops"] == 2 and v["metrics"].get("through"), v["reason"]
        assert (v["kind"], v["reason"]) == ("none", R.WHY_THROUGH)
    finally:
        bpy.ops.wm.read_homefile(use_empty=True)


def test_the_verdict_is_the_same_on_every_run(zoo_candidates):
    for name in ("two_tails", "weapon_up"):
        for r in zoo_candidates[name]:
            v = R.verdict(r["arr"], r["mask"])
            again = R.verdict(r["arr"], r["mask"])
            assert (v["kind"], v["reason"]) == (again["kind"], again["reason"])
            assert {k: x for k, x in v["metrics"].items() if isinstance(x, float)} == \
                {k: x for k, x in again["metrics"].items() if isinstance(x, float)}
