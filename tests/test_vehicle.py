"""Vehicle Step 4 (forge_bpy.vehicle, HS2) on the crumpled toy car (bodies_hs.crumpled_car).

V1: the clean skin is closed (no open edge, no edge of three faces); the box inside the body is
gone with 'Player gets in' off and kept as its own closed piece with it on; the four wheels (one
melted into the body) are pieces of their own, named plainly, each pivot within 5% of the
wheel's radius of its middle and its spin axis across the car, and round (its tyre turned a
quarter and half a turn about its pivot lies within the surface gate of itself, the melted wheel
too, whose tread the body held; the run's own check never finer than ROUND_VOXELS); the
triangles within 10% of the budget; no corner under 8 degrees and at most 1% thin triangles on
curves; the outline within 1 pixel (p99); every edge of 60 degrees or more is sharp; the rows at
most 44 characters, wrapped between words; a refusal says its number, its limit and where. A
rod thinner than a voxel (an antenna) is kept.

V2: a stage made to fail refuses the run with a plain row naming it, and Step 4 then leaves the
new mesh exactly the original.

(The same result at every scale and hash seed: test_vehicle_same.py. Step 4's dispatch, Undo and
Stop: test_vehicle_step4.py.) The car is run at PX pixels across (the outline check and the
skin's voxel) to keep the tests fast; the add-on runs at hardsurf.PIXELS.
"""

import importlib
import json
import sys
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (HERE, ROOT / "blender_scripts", ROOT / "blender_addon"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

PX = 256               # pixels across the model (the add-on: hardsurf.PIXELS)
BUDGET = 6000          # triangles for the whole car
INSIDE_BOX = ((-0.06, 0.04, 0.21), (0.06, 0.16, 0.29))     # the box fully inside the body
WHEELS = {"front right wheel": (-0.235, -0.32, 0.125), "front left wheel": (0.27, -0.32, 0.125),
          "back right wheel": (-0.27, 0.32, 0.125), "back left wheel": (0.27, 0.32, 0.125)}
RADIUS = 0.125

bpy = pytest.importorskip("bpy")

from forge_bpy import density  # noqa: E402
from forge_bpy import hardsurf as H  # noqa: E402
from forge_bpy import vehicle as VH  # noqa: E402


def _source():
    import bodies_hs
    bpy.ops.wm.read_homefile(use_empty=True)
    ob = bodies_hs.crumpled_car()
    return H.read_arrays(ob.data)


def _run(gets_in: bool = False, budget: int = BUDGET):
    co, tris = _source()
    return VH.rebuild_car([(co, tris, None)], budget, gets_in=gets_in, pixels=PX)


@pytest.fixture(scope="module")
def car():
    return _run()


def _inside(P, box):
    lo, hi = np.asarray(box[0]), np.asarray(box[1])
    return ((P > lo) & (P < hi)).all(1)


# ------------------------------------------------------------------------------------- V1

def test_v1_passes_every_check(car):
    C = car
    assert C.refused is None, C.rows()
    assert abs(C.tris / BUDGET - 1.0) <= VH.BUDGET_TOL, C.tris
    g = C.gates
    assert g["outline_px"] <= H.OUTLINE_PX and g["outline_max_px"] <= g["outline_max_allowed_px"], g
    assert g["skin_outline_px"] <= H.OUTLINE_PX and g["skin_outline_max_px"] <= VH.OUTLINE_MAX, g
    assert g["under8"] == 0 and g["thin_share"] <= VH.THIN_SHARE_MAX, g
    assert g["surface"] <= H.SURFACE, g
    for p in C.pieces:
        r = p.result
        assert VH._open_and_broken(r.V, r.tris) == (0, 0), p.name        # closed, no edge of 3 faces
        assert H.corner_angles(r.V, r.tris).min() >= H.SLIVER_DEG, p.name
    rows = [t for _lv, t in C.rows()]
    assert all(len(t) <= 44 for t in rows), rows
    assert "Clean skin: 5 holes closed" in rows, rows
    assert "Loose bits: 3 dropped" in rows, rows
    assert "Wheels: 4 found, each its own piece" in rows, rows
    assert "Outline: within 1 pixel from 8 views" in rows, rows
    assert "Slivers: none under 8 degrees" in rows, rows
    assert any(t.startswith("Triangles: ") and t.endswith(f" of {BUDGET:,}") for t in rows), rows


def test_v1_wheels_are_pieces_with_their_pivots(car):
    wheels = {p.name: p for p in car.pieces if p.kind == "wheel"}
    assert sorted(wheels) == sorted(WHEELS), sorted(wheels)
    for name, centre in WHEELS.items():
        p = wheels[name]
        assert np.linalg.norm(p.pivot - np.asarray(centre)) <= 0.05 * RADIUS, (name, p.pivot)
        assert np.allclose(p.axis, (1.0, 0.0, 0.0)), (name, p.axis)            # across the car
        V = p.result.V                                                           # (world units)
        assert np.abs(V[:, 0] - centre[0]).max() < RADIUS                        # the wheel only
        assert np.linalg.norm(V[:, 1:] - np.asarray(centre)[1:], axis=1).max() < 1.1 * RADIUS


def _turned_off(V, F, centre, a: int, R: float, step: float) -> float:
    """How far the tyre of the closed wheel V, F (its surface beyond 0.8 R from its axis, across
    the car, through `centre`) lies from the wheel once turned a quarter and half a turn about
    that axis: p99 of the distance over points `step` apart."""
    from mathutils.bvhtree import BVHTree
    V, F = np.asarray(V, np.float64), np.asarray(F, np.int64)
    A, B, C = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    n = np.ceil(np.maximum(np.linalg.norm(B - A, axis=1), np.linalg.norm(C - A, axis=1)) / step).astype(int)
    rng = np.random.default_rng(0)
    pick = np.repeat(np.arange(len(F)), np.maximum(n, 1) ** 2)
    u, v = rng.random(len(pick)), rng.random(len(pick))
    flip = u + v > 1.0
    u[flip], v[flip] = 1.0 - u[flip], 1.0 - v[flip]
    P = np.concatenate([V, A[pick] + u[:, None] * (B - A)[pick] + v[:, None] * (C - A)[pick]])
    y, z = P[:, a] - centre[a], P[:, 2] - centre[2]
    out = np.hypot(y, z) > 0.8 * R
    bvh = BVHTree.FromPolygons(V.tolist(), F.tolist())
    d = []
    for deg in (90.0, 180.0):
        c, s = np.cos(np.radians(deg)), np.sin(np.radians(deg))
        Q = P[out].copy()
        Q[:, a] = centre[a] + y[out] * c - z[out] * s
        Q[:, 2] = centre[2] + y[out] * s + z[out] * c
        d += [bvh.find_nearest(q)[3] for q in Q.tolist()]
    return float(np.percentile(d, 99))


def test_v1_wheels_are_round(car):
    """The front right wheel was melted into the body: the clean skin's closing fused its tread to
    the body above its axle. Each wheel, as cut, turned a quarter and half a turn about its pivot,
    lies within the surface gate of itself (the gate the reduction then keeps it within)."""
    h = 1.0 / PX                                                                 # (unit frame)
    assert car.gates["wheel_round"] <= car.gates["wheel_round_allowed"], car.gates
    for p in car.pieces:
        if p.kind != "wheel":
            continue
        w = p.wheel
        L = p.L / car.frame.s
        off = _turned_off(p.V, p.F, w.centre, w.a, w.R, 0.5 * h)
        assert off <= H.SURFACE * L, (p.name, round(off / h, 2), round(H.SURFACE * L / h, 2))


def test_v1_hard_edges_are_sharp(car):
    for p in car.pieces:
        r = p.result
        T = H.Topo(r.tris, len(r.V))
        N, _a = H._cross_area(r.V, r.tris)
        f0, f1 = H._edge_faces(T, len(r.tris))
        d = np.degrees(np.arccos(np.clip((N[f0] * N[f1]).sum(1), -1.0, 1.0)))
        want = {tuple(e) for e in T.E[d >= H.SHARP_DEG].tolist()}
        have = {tuple(sorted(e)) for e in r.sharp.tolist()}
        assert want == have, p.name


def test_v1_inside_removed_when_the_player_does_not_get_in(car):
    P = np.concatenate([p.result.V for p in car.pieces])
    assert not _inside(P, INSIDE_BOX).any()
    assert "Inside: removed (player does not get in)" in [t for _lv, t in car.rows()]


def test_v1_inside_kept_when_the_player_gets_in():
    C = _run(gets_in=True)
    assert C.refused is None, C.rows()
    inside = [p for p in C.pieces if p.kind == "inside"]
    assert len(inside) == 1
    r = inside[0].result
    assert VH._open_and_broken(r.V, r.tris) == (0, 0)
    lo, hi = np.asarray(INSIDE_BOX[0]), np.asarray(INSIDE_BOX[1])
    near = ((r.V > lo - 2.0 / PX) & (r.V < hi + 2.0 / PX)).all(1)     # (grown by its thin-solid voxel)
    assert near.sum() >= 8                                             # the box's corners at least
    assert "Inside: kept as its own piece" in [t for _lv, t in C.rows()]
    assert abs(C.tris / BUDGET - 1.0) <= VH.BUDGET_TOL, C.tris


def _knot():
    """A closed rod of triangular cross-section with a knot in its middle: two points a hundredth
    of its length apart, each joined to both rings round it (as a generated car's thin rods
    come out of a collapse). Plain flips and collapses cannot mend its thin triangles: every
    collapse of the short edge would pinch the rod, every flip folds it."""
    a0, a1, a2, b0, b1, b2, u, v = range(8)
    patch = [(a1, u, a0), (a1, v, u), (a1, a2, v), (v, a2, a0), (u, b0, b1), (u, v, b0), (a0, u, b1),
             (b0, v, b2), (v, a0, b1), (b2, v, b1)]
    ang = np.radians([90.0, 210.0, 330.0])
    P = [[0.0, 0.1 * np.cos(t), 0.1 * np.sin(t)] for t in ang]
    P += [[0.2, 0.1 * np.cos(t), 0.1 * np.sin(t)] for t in ang + np.radians(30.0)]
    P += [[0.1, 0.0, 0.05], [0.11, 0.0, 0.06]]
    F = [list(f) for f in patch]
    edges = {(f[k], f[(k + 1) % 3]) for f in F for k in range(3)}
    back = {b: a for a, b in edges if (b, a) not in edges}       # the rod's two open ends
    for end in ([a0, a1, a2], [b0, b1, b2]):          # ... each closed by a point
        m = len(P)
        P.append(list(np.mean([P[i] for i in end], 0)))
        F += [[x, back[x], m] for x in end]
    return np.array(P), np.array(F, np.int64)


def test_v1_a_knot_on_a_thin_rod_is_pinched():
    V, F = _knot()
    assert VH._open_and_broken(V, F) == (0, 0) and (H.corner_angles(V, F) < H.SLIVER_DEG).any()
    L = 0.2
    Vm, Fm, _m = VH.mend(V, F, L, move=H.SURFACE * L)
    assert (H.corner_angles(Vm, Fm) < H.SLIVER_DEG).any()             # what the plain mends leave
    Vu, Fu, made = VH.unknot(V, F, L, H.SURFACE * L)
    assert made >= 1 and H.corner_angles(Vu, Fu).min() >= H.SLIVER_DEG
    assert VH._open_and_broken(Vu, Fu) == (0, 0)                      # still closed, no edge of 3
    # a pinch that would move the surface further than allowed is not made: nothing changes
    V0, F0, none = VH.unknot(V, F, L, 0.0)
    assert none == 0 and np.array_equal(V0, V) and np.array_equal(F0, F)


def test_v1_a_shell_of_two_faces_is_dropped():
    """Two faces back to back (a reduction can leave such a pair) bound nothing: the reduction
    drops them, counts them, and keeps the closed rod beside them (pinched at its knot)."""
    V, F = _knot()
    n = len(V)
    V2 = np.vstack([V, [[0.1, 0.5, 0.0], [0.15, 0.5, 0.0], [0.1, 0.55, 0.0]]])
    F2 = np.vstack([F, [[n, n + 1, n + 2], [n, n + 2, n + 1]]])
    res, _L, counts = VH._reduce(V2, F2, len(F2))
    assert counts.get("dropped") == 1 and res.V[:, 1].max() <= 0.1 + 1e-9    # only the rod is left
    assert VH._open_and_broken(res.V, res.tris) == (0, 0)
    assert np.bincount(H.shells(res.tris, len(res.V)))[H.shells(res.tris, len(res.V))].min() >= 4


def test_v1_a_cut_leaves_no_fin():
    """Where the wheel cut grazes the surface, the boolean can leave a triangle twice, back to
    back (a fin: its edges have four faces, so the piece is not closed). The fin goes and the
    solid is closed again; a face doubled the same way round is kept once (it is no fin)."""
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], float)
    F = np.array([[0, 2, 1], [0, 1, 3], [1, 2, 3], [0, 3, 2]])
    fin = np.vstack([F, [[1, 2, 3], [1, 3, 2]]])
    assert VH._open_and_broken(V, fin)[1] > 0
    V2, F2, gone = VH._no_fins(V, fin)
    assert gone == 2 and VH._open_and_broken(V2, F2) == (0, 0)
    V3, F3, gone3 = VH._no_fins(V, np.vstack([F, [[2, 3, 1]]]))
    assert gone3 == 1 and VH._open_and_broken(V3, F3) == (0, 0)
    V4, F4, gone4 = VH._no_fins(V, F)
    assert gone4 == 0 and np.array_equal(F4, F)


def test_v1_outline_moves_by_a_pinhole_size():
    """The outline's largest difference is how far a silhouette moved: a pinhole inside one
    counts one pixel, not how far it lies from the edge; a side grown 3 pixels counts 3."""
    a = np.zeros((40, 40), bool)
    a[5:35, 5:35] = True
    b = a.copy()
    b[20, 20] = False
    assert VH._moved(a, b) == 1.0
    c = a.copy()
    c[5:35, 35:38] = True
    assert VH._moved(a, c) == 3.0


def _box(lo, hi):
    """A closed box (8 points, 12 triangles, outward)."""
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    V = np.array([(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)], np.float64)
    F = np.array([(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
                  (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)], np.int64)
    return V, F


def test_v1_rows_wrap_between_words():
    """A row longer than the panel is wrapped between words, never cut: every row at most 44
    characters, every word kept, the level on the first row only."""
    C = VH.Car()
    long = "Wheels: the front right wheel could not be measured on its lower arc"
    VH._say_rows(C, ("warn", long), ("", "  (" + long + ")"))
    rows = C.rows()
    assert all(len(t) <= 44 for _lv, t in rows), rows
    assert " ".join(t.strip() for _lv, t in rows) == long + " (" + long + ")", rows
    assert [lv for lv, _t in rows][:2] == ["warn", ""], rows


def test_v1_outline_refusal_says_the_limit_and_where():
    """An outline refusal says the number that failed with its limit, and where: the part of the
    car (front, back; left, right; top) and the view."""
    V, F = _box((-0.225, -0.5, -0.125), (0.225, 0.5, 0.125))
    views = VH._views(V, F, 128)
    W = V.copy()
    W[np.argmax(W @ (1.0, -1.0, 1.0))] += (0.06, -0.06, 0.06)        # the top front left corner out
    o = VH._outline_vs(views, W, F, 128)
    why, where = VH._outline_fail("Outline:", o, 2.0, views)
    if o["p99"] > H.OUTLINE_PX:
        assert why == f"Outline: {o['p99']:.0f} px off, {H.OUTLINE_PX:.0f} allowed", why
    else:
        assert why == f"Outline: moved {o['max']:.0f} px, 2 allowed", why
    assert where.startswith("top front left, view ") and where.endswith(" of 8"), where
    C = VH.Car()
    C.refuse(why, where)
    rows = [t for _lv, t in C.rows()]
    assert rows[1:] == ["  " + why, f"  ({where})"] and all(len(t) <= 44 for t in rows), rows


def test_v1_a_thin_antenna_is_kept():
    """A rod thinner than the skin's voxel (an antenna, 0.77 voxels across at PX) has faces whose
    corners all lie on the closed skin (at its foot and its tip) while their middles are lost:
    the clean skin keeps it as a thin solid, the run passes, and the antenna is still there."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    co, tris = _source()
    t = 0.77 / PX
    Va, Fa = _box((0.15 - t / 2, 0.1 - t / 2, 0.37), (0.15 + t / 2, 0.1 + t / 2, 0.48))
    C = VH.rebuild_car([(np.concatenate([co, Va]), np.concatenate([tris, Fa + len(co)]), None)], BUDGET,
                       pixels=PX)
    assert C.refused is None, C.rows()
    rows = [t for _lv, t in C.rows()]
    assert "Thin parts: 2 made thin solids" in rows or "Thin parts: 1 made thin solids" in rows, rows
    whole = H._assemble([p.result for p in C.pieces])
    tree = BVHTree.FromPolygons(whole.V.tolist(), whole.tris.tolist())
    h = C.frame.s / PX
    P = VH._samples(Va, Fa, 0.25 * h)
    near = np.array([tree.find_nearest(Vector(q))[3] < 2.0 * h for q in P.tolist()])
    assert near.mean() >= 0.95, near.mean()


# ------------------------------------------------------------------------------------- V2

def _refused(C, what: str, where: str = ""):
    rows = [t for _lv, t in C.rows()]
    assert C.refused is not None and rows[0] == "Vehicle: not rebuilt, mesh kept as it was", rows
    assert rows[1] == "  " + what, rows
    if where:
        assert rows[2] == f"  ({where})", rows
    assert all(len(t) <= 44 for t in rows), rows
    assert all(p.result is None for p in C.pieces)


def test_v2_clean_skin_failure(monkeypatch):
    monkeypatch.setattr(VH, "_sdf_main", lambda *a, **k: (np.zeros((0, 3)), np.zeros((0, 3), np.int64)))
    _refused(_run(), "Clean skin: no closed surface came out")


def test_v2_wheels_failure(monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("forced")
    monkeypatch.setattr(VH, "find_wheels", boom)
    _refused(_run(), "Wheels: stopped on an error")


def test_v2_reduction_failure(monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("forced")
    monkeypatch.setattr(VH, "_reduce", boom)
    _refused(_run(), "Reducing: stopped on an error", "the body and 4 wheels")


def test_v2_a_wheel_not_round_stays_in_the_body(monkeypatch):
    """A wheel whose tyre, turned, does not lie on itself within the surface gate is not cut
    off: the wheels stay in the body and the row says which wheel failed."""
    real = VH._round_off

    def off(Vw, Fw, w, h):
        return float("inf") if w.name == "front right wheel" else real(Vw, Fw, w, h)

    def boom(*_a, **_k):
        raise RuntimeError("forced")
    monkeypatch.setattr(VH, "_round_off", off)
    monkeypatch.setattr(VH, "_reduce", boom)            # (the run ends after the wheels)
    C = _run()
    rows = [t for _lv, t in C.rows()]
    assert "Wheels: 4 found, left in the body" in rows, rows
    assert "  (the front right wheel is not round)" in rows, rows
    assert [p.kind for p in C.pieces] == ["body"], [p.name for p in C.pieces]


def test_v2_checks_failure(monkeypatch):
    """A reduction that leaves slivers (Blender's collapse alone) is refused by the checks."""
    def crude(V, F, share):
        co, tr = H.blender_collapse(V, F, share)
        res = H.Result(co, tr, np.zeros(len(tr), np.int64), np.zeros(1, bool), np.zeros((0, 2), np.int64), "V")
        L = (VH._area(V, F) / (H.EQ_TRI * share)) ** 0.5
        return H.finish(res), L, {}
    monkeypatch.setattr(VH, "_reduce", crude)
    C = _run()
    assert C.refused is not None and C.refused[0].startswith(("Slivers: ", "Thin on curves: ")), C.rows()
    _refused(C, C.refused[0], C.refused[1])
    rung, fail = next((r, f) for r, f in C.tried if f)                  # the first rung that failed
    assert tuple(fail) == tuple(C.refused) and C.gates == C.rung_gates[rung], (C.tried, C.gates)


def test_v2_step4_keeps_the_mesh_as_it_was(monkeypatch):
    """Through Step 4: a refused run leaves the new mesh a copy of the original, every row plain."""
    import bodies_hs
    S = importlib.import_module("forge_send.steps")
    G = importlib.import_module("forge_send.geometry")
    F = importlib.import_module("forge_send")
    F.register()
    try:
        bpy.ops.wm.read_homefile(use_empty=True)
        monkeypatch.setattr(VH, "_sdf_main", lambda *a, **k: (np.zeros((0, 3)), np.zeros((0, 3), np.int64)))
        car = bodies_hs.crumpled_car()
        for c in list(car.users_collection):
            c.objects.unlink(car)
        col = bpy.data.collections.new("Forge Parts")
        bpy.context.scene.collection.children.link(col)
        col.objects.link(car)
        car[G.ROLE] = "body"
        bpy.context.view_layer.update()
        before = density.exact_hash(car.data)
        rep = S.run_retopo(BUDGET, use_qr=False, detail=0.0, kind="vehicle")
        while not isinstance(rep, dict):                # (a generator: Step 4 drives it)
            try:
                next(rep)
            except StopIteration as stop:
                rep = stop.value
        lows = S.lows()
        assert len(lows) == 1 and density.exact_hash(lows[0].data) == before
        assert density.exact_hash(car.data) == before
        part = rep["parts"][lows[0].get("forge_part")]
        assert part["method"] == "vehicle (not rebuilt)" and part["tris_after"] == part["tris_before"]
        rows = [t for _lv, t in rep["hardsurface"]["rows"]]
        assert rows[:2] == ["Vehicle: not rebuilt, mesh kept as it was", "  Clean skin: no closed surface came out"]
        json.dumps(rep)                                  # (the report is saved as text)
    finally:
        F.unregister()
