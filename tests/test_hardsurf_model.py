"""Hard-surface branch on a whole model (forge_bpy.hardsurf.model_steps) and Step 4 for vehicles.

A2: a toy car of loose shells (bodies_hs.toy_car): every piece seen from outside passes its gates
(no corner under 8 degrees, the outline within 1 pixel, no new hole, no open border closed over);
the tiny chips are dropped and counted; with 'Player gets in' off the box inside the body and the
bonnet's wall inside the body are removed, with it on they stay; the spoiler's open border stays
open; the triangles within 10% of the budget; the same result at x0.01, x1 and x100 and under two
PYTHONHASHSEED values.

A4: Step 4 for kind 'vehicle' goes through the hard-surface branch and never reaches Quad Remesher
or QuadriFlow; sharp edges are seams on the new mesh; the rows are at most 44 characters; Undo
brings the original back untouched. Any other kind still takes today's path.
"""

import hashlib
import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (HERE, ROOT / "blender_scripts", ROOT / "blender_addon"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

BUDGET = 6000          # triangles for the whole toy car
MARK = "HARDSURF-MODEL "
INSIDE_BOX = ((-0.06, 0.04, 0.21), (0.06, 0.16, 0.29))     # the box fully inside the body
BONNET = (0.0, -0.3, 0.36)                                  # the bonnet plate's middle
SPOILER = (0.0, 0.46, 0.42)                                 # the spoiler's middle


def _digest(M) -> str:
    h = hashlib.sha1()
    for r in M.results:
        if r is None:
            h.update(b"none")
            continue
        for a in (r.V, r.tris, r.quads, r.sharp):
            a = np.ascontiguousarray(a)
            h.update(str(a.shape).encode())
            h.update(a.tobytes())
    return h.hexdigest()


def _run(scale: float = 1.0, gets_in: bool = False):
    import bpy
    import bodies_hs
    from forge_bpy import hardsurf as H
    bpy.ops.wm.read_homefile(use_empty=True)
    ob = bodies_hs.toy_car()
    co, tris = H.read_arrays(ob.data)
    return co, tris, H.rebuild_model([(co * scale, tris, None)], BUDGET, gets_in=gets_in)


def _child() -> None:
    """Run in a fresh process: the toy car at the budget, printed as a digest."""
    _co, _tris, M = _run()
    print(MARK + json.dumps({"digest": _digest(M), "tris": int(M.tris)}), flush=True)


if __name__ == "__main__":
    _child()
    sys.exit(0)

bpy = pytest.importorskip("bpy")

from forge_bpy import density  # noqa: E402
from forge_bpy import hardsurf as H  # noqa: E402


@pytest.fixture(scope="module")
def car():
    co, tris, M = _run()
    return {"co": co, "tris": tris, "M": M}


def _piece_near(M, point):
    """The piece whose source faces' middle is nearest `point` (model units = world here)."""
    def mid(p):
        return M.frame.back(p.V).mean(0)
    return min(M.pieces, key=lambda p: float(np.linalg.norm(mid(p) - np.asarray(point))))


def _points(M):
    return np.concatenate([r.V for r in M.results if r is not None])


def _inside(P, box):
    lo, hi = np.asarray(box[0]), np.asarray(box[1])
    return ((P > lo) & (P < hi)).all(1)


# ------------------------------------------------------------------------------------- A2

def test_a2_every_seen_piece_passes_its_gates(car):
    M = car["M"]
    kept = [p for p in M.pieces if p.out is not None and p.out.result is not None]
    assert len(kept) == len(M.pieces) >= 10                        # (the inside box is not a piece)
    body = max(M.pieces, key=lambda p: p.dense)
    assert body.out.rung == "R1", body.out.tried                    # rebuilt along its panel lines
    for p in kept:
        assert p.out.rung in ("R0", "R1", "R2"), (p.where, p.out.tried)
        g = p.out.tried[-1][1]
        assert g["ok"] and g["under8"] == 0, (p.where, g)
        assert g["outline_px"] <= H.OUTLINE_PX and g["new_holes"] == 0 and g["capped"] == 0, (p.where, g)
    assert M.gates["under8"] == 0 and M.gates["outline_px"] <= H.OUTLINE_PX, M.gates
    assert abs(M.tris / BUDGET - 1.0) <= H.BUDGET_TOL, M.tris
    rows = M.rows()
    assert all(len(t) <= 44 for _lv, t in rows), rows
    texts = [t for _lv, t in rows]
    assert "Slivers: none under 8 degrees" in texts and "Outline: within 1 pixel from 8 views" in texts
    assert f"Triangles: {M.tris:,} of {BUDGET:,}" in texts, texts


def test_a2_feature_lines_followed(car):
    """As A1, on every piece rebuilt along its panel lines (the body among them): each feature
    edge of its source (faces turning FEATURE_DEG or more) has a new edge within a quarter of a
    target edge."""
    M = car["M"]
    L = M.edge / M.frame.s
    done = 0
    for p in M.pieces:
        if p.out.rung != "R1":
            continue
        T = H.Topo(p.F, len(p.V))
        N, _A = H._cross_area(p.V, p.F)
        f0, f1 = H._edge_faces(T, len(p.F))
        two = (f0 >= 0) & (f1 >= 0)
        turn = np.degrees(np.arccos(np.clip((N[np.maximum(f0, 0)] * N[np.maximum(f1, 0)]).sum(1), -1, 1)))
        feat = np.flatnonzero(two & (turn >= H.FEATURE_DEG))
        P = 0.5 * (p.V[T.E[feat, 0]] + p.V[T.E[feat, 1]])
        res = p.out.result
        Tn = H.Topo(res.tris, len(res.V))
        d = np.full(len(P), np.inf)
        for s0 in range(0, len(Tn.E), 2000):
            e = Tn.E[s0:s0 + 2000]
            d = np.minimum(d, H._seg_dist(P, res.V[e[:, 0]], res.V[e[:, 1]]))
        assert not len(d) or d.max() <= H.SURFACE * L, (p.where, d.max() / L)
        done += len(feat)
    assert done > 50                          # (the body's panel lines are there to be followed)


def test_a2_chips_dropped_and_counted(car):
    M = car["M"]
    assert M.chips == 3
    assert f"Pieces: {len(M.pieces)} (3 tiny chips dropped)" in [t for _lv, t in M.rows()]
    P = _points(M)
    for k in range(3):
        c = np.array((0.235, -0.2 + 0.2 * k, 0.2))
        assert np.linalg.norm(P - c, axis=1).min() > 0.005


def test_a2_never_seen_is_removed(car):
    M = car["M"]
    assert M.inside >= 1 and M.removed > 0
    assert not _inside(_points(M), INSIDE_BOX).any()                 # the inside box is gone
    bonnet = _piece_near(M, BONNET)
    assert bonnet.removed > 0 and len(bonnet.F) < bonnet.dense       # its wall inside the body
    assert f"Never seen from outside: {M.removed:,} removed" in [t for _lv, t in M.rows()]


def test_a2_player_gets_in_keeps_the_inside():
    _co, _tris, M = _run(gets_in=True)
    assert M.removed == 0 and M.inside == 0
    assert _inside(_points(M), INSIDE_BOX).sum() >= 8                 # the inside box stays
    bonnet = _piece_near(M, BONNET)
    assert len(bonnet.F) == bonnet.dense
    assert "Never seen from outside: kept, coarser" in [t for _lv, t in M.rows()]
    assert all(p.out is not None and p.out.result is not None for p in M.pieces)


def test_a2_open_borders_stay_open(car):
    """The spoiler is an open sheet in two halves doubled along its middle: the doubled points
    are joined into one sheet and its outer border stays open."""
    M = car["M"]
    assert M.merged >= 5
    sp = _piece_near(M, SPOILER)
    assert H._open_edges(sp.F, len(sp.V)).shape[0] > 0                # (one sheet, open)
    g = sp.out.tried[-1][1]
    assert g["open_edges"] > 0 and g["capped"] == 0 and g["new_holes"] == 0, g
    for p in M.pieces:
        if p.out is None:
            continue
        src_open = H._open_edges(p.F, len(p.V)).shape[0]
        new_open = H._open_edges(p.out.result.tris, len(p.out.result.V)).shape[0]
        assert (src_open > 0) == (new_open > 0), (p.where, src_open, new_open)


def test_a2_same_at_every_scale(car):
    M = car["M"]
    size = float((car["co"].max(0) - car["co"].min(0)).max())
    for k in (0.01, 100.0):
        _co, _tris, Mk = _run(scale=k)
        assert Mk.tris == M.tris and Mk.chips == M.chips and Mk.removed == M.removed, k
        assert [p.out.rung if p.out else None for p in Mk.pieces] == [p.out.rung if p.out else None for p in M.pieces]
        assert Mk.rows() == M.rows(), k
        for a, b in zip(Mk.results, M.results):
            assert np.array_equal(a.tris, b.tris) and np.array_equal(a.sharp, b.sharp), k
            assert np.abs(a.V / k - b.V).max() <= 1e-6 * size, k


def test_a2_same_under_two_hash_seeds(car):
    procs = []
    for seed in ("0", "4242"):
        env = {**os.environ, "PYTHONHASHSEED": seed}
        procs.append(subprocess.Popen([sys.executable, str(Path(__file__).resolve())], env=env,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
    got = []
    for pr in procs:
        out, err = pr.communicate(timeout=900)
        line = next((ln for ln in out.splitlines() if ln.startswith(MARK)), None)
        assert line is not None, out[-2000:] + err[-2000:]
        got.append(json.loads(line[len(MARK):])["digest"])
    assert got[0] == got[1] == _digest(car["M"])


def test_a2_over_budget_row_says_why():
    """Over the budget because a piece was kept as it was: the row says so, not 'raise
    Triangles'."""
    M = H.Model()
    M.budget, M.tris = 1000, 50000
    p = H.Piece(0, [0], np.zeros((3, 3)), np.array([[0, 1, 2]]))
    p.where, p.out = "the body", H.Outcome()
    p.out.tried = [("R1", None, "the rebuild stopped on an error")]
    M.pieces = [p]
    texts = [t for _lv, t in M.rows()]
    assert "  (pieces kept as they were count in full)" in texts and all(len(t) <= 44 for t in texts)
    assert "the body: kept as it was" in texts


# ------------------------------------------------------------------------------------- A4

@pytest.fixture()
def addon(monkeypatch):
    import fake_qr
    from forge_bpy import retopo
    F = importlib.import_module("forge_send")
    F.register()
    bpy.ops.wm.read_homefile(use_empty=True)
    eng = fake_qr.install()
    calls = []
    monkeypatch.setattr(retopo, "_quadriflow", lambda *a, **k: calls.append("quadriflow") or False)
    monkeypatch.setattr(retopo, "_qr_part", lambda *a, **k: calls.append("quad remesher") or None)
    yield eng, calls
    fake_qr.uninstall()
    F.unregister()


def _vehicle_scene():
    import bodies_hs
    G = importlib.import_module("forge_send.geometry")
    car = bodies_hs.toy_car()
    for c in list(car.users_collection):
        c.objects.unlink(car)
    col = bpy.data.collections.new("Forge Parts")
    bpy.context.scene.collection.children.link(col)
    col.objects.link(car)
    car[G.ROLE] = "body"
    st = bpy.context.scene.forge_stage
    st.repair, st.asset_kind, st.budget, st.gets_in = "approved", "vehicle", BUDGET, False
    bpy.context.view_layer.update()
    return car, st


def test_a4_vehicle_step4_goes_through_hard_surface(addon):
    eng, calls = addon
    L = importlib.import_module("forge_send.stages_late")
    S = importlib.import_module("forge_send.steps")
    car, st = _vehicle_scene()
    before = density.exact_hash(car.data)
    assert bpy.ops.forge.step(action="retopo_run") == {"FINISHED"}, st.error
    assert st.retopo == "review", st.error
    assert calls == [] and eng.jobs == []                  # no Quad Remesher, no QuadriFlow
    rep = json.loads(st.retopo_rep)
    assert rep["parts"]["ToyCar"]["method"] == "hardsurface"
    hs = rep["hardsurface"]
    assert hs["chips"] == 3 and hs["removed"] > 0 and not hs["gets_in"]
    assert abs(rep["total_tris"] / BUDGET - 1.0) <= H.BUDGET_TOL, rep["total_tris"]
    lows = S.lows()
    assert len(lows) == 1 and lows[0].get("forge_part") == "ToyCar"
    me = lows[0].data
    sharp, seam = np.empty(len(me.edges), bool), np.empty(len(me.edges), bool)
    me.edges.foreach_get("use_edge_sharp", sharp)
    me.edges.foreach_get("use_seam", seam)
    assert sharp.any() and np.array_equal(sharp, seam)    # sharp edges reach Step 5 as seams
    assert car.hide_get() and density.exact_hash(car.data) == before
    rows = [t for _icon, t in L._retopo_rows(rep)]
    assert rows and all(len(r) <= 44 for r in rows), rows
    assert any("Triangles:" in r for r in rows) and any("Hard surface" in r for r in rows), rows
    from test_stage_late import _Layout
    lay = _Layout()
    L._draw_retopo(lay, st)                                # the Step 4 box as the panel draws it
    assert "Player gets in: no" in lay.labels and "Both sides kept (no mirror)" in lay.labels, lay.labels
    assert all(len(t) <= 44 for t in lay.labels), lay.labels
    assert lay.pressable("Undo retopology") == [True]

    assert bpy.ops.forge.step(action="retopo_undo") == {"FINISHED"}
    assert S.lows() == [] and not car.hide_get() and st.retopo == "todo"
    assert density.exact_hash(car.data) == before


def test_a4_other_kinds_keep_todays_step4(monkeypatch):
    """A biped's Step 4 never reaches the hard-surface branch."""
    import bmesh
    from forge_bpy import retopo
    S = importlib.import_module("forge_send.steps")
    G = importlib.import_module("forge_send.geometry")
    bpy.ops.wm.read_homefile(use_empty=True)

    def boom(*_a, **_k):
        raise AssertionError("hard surface reached")
    monkeypatch.setattr(retopo, "_run_hardsurface", boom)
    col = bpy.data.collections.new("Forge Parts")
    bpy.context.scene.collection.children.link(col)
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=4, radius=1.0)
    me = bpy.data.meshes.new("Body")
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new("Body", me)
    col.objects.link(o)
    o[G.ROLE] = "body"
    bpy.context.view_layer.update()
    rep = S.run_retopo(2000, use_qr=False, detail=0.0, kind="biped")
    assert "hardsurface" not in rep and rep["parts"]["Body"]["method"] != "hardsurface"
