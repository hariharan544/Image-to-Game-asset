"""Hard-surface core (forge_bpy.hardsurf) on one piece.

A1: a bevelled crate with a recessed panel, voxel-remeshed like a generated mesh
(bodies_hs.crate), rebuilt at the edge that gives TARGET triangles: no corner under 8 degrees and
at most 1% of curved triangles under 15; the count within 10% of the target; the outline within
1 pixel at 512 from 8 views; every feature line of the source followed by new edges; sharp edges
are seams (all of them) and every edge of 60 degrees or more is sharp; no mesh defects. The same
counts and the same coordinates (scaled) at x0.01, x1 and x100, and under two PYTHONHASHSEED
values.

A3: a forced R1 failure falls to R2 with its row, a forced R2 failure to R3; a piece every rung
refuses (one breaks, one fails its gates) is left bit-identical and says why.
"""

import hashlib
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parent
for _p in (HERE, HERE.parent / "blender_scripts", HERE.parent / "blender_addon"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

TARGET = 4000          # triangles for the crate (a close static prop)
VOXEL = 0.02           # the crate's voxel, as a share of its size (about 31k dense triangles)
MARK = "HARDSURF-DIGEST "


def _digest(res) -> str:
    h = hashlib.sha1()
    for a in (res.V, res.tris, res.quads, res.sharp, res.region):
        a = np.ascontiguousarray(a)
        h.update(str(a.shape).encode())
        h.update(a.tobytes())
    return h.hexdigest()


def _r1(H, co, tris, edge):
    """R1 as the ladder runs it: in the unit frame, on the seeded piece."""
    fr = H.Frame(co)
    V, L = fr.to(co), edge / fr.s
    Vs, Fs, _s = H.seed(V, tris, L)
    return H.finish(H.r1(Vs, Fs, L, None, 0.5 / H.PIXELS))


def _child(edge: float) -> None:
    """Run in a fresh process: the crate's R1 rebuild at `edge`, printed as a digest."""
    import bpy
    import bodies_hs
    from forge_bpy import hardsurf as H
    bpy.ops.wm.read_homefile(use_empty=True)
    ob = bodies_hs.crate(voxel=VOXEL)
    co, tris = H.read_arrays(ob.data)
    print(MARK + json.dumps({"digest": _digest(_r1(H, co, tris, edge))}), flush=True)


if __name__ == "__main__":
    _child(float(sys.argv[1]))
    sys.exit(0)

bpy = pytest.importorskip("bpy")

import bodies_hs  # noqa: E402
from forge_bpy import density, rescue  # noqa: E402
from forge_bpy import hardsurf as H  # noqa: E402


@pytest.fixture(scope="module")
def crate():
    bpy.ops.wm.read_homefile(use_empty=True)
    ob = bodies_hs.crate(voxel=VOXEL)
    co, tris = H.read_arrays(ob.data)
    edge = H.edge_for(co, tris, TARGET)
    out = H.rebuild(co, tris, edge)
    return {"ob": ob, "co": co, "tris": tris, "edge": edge, "out": out}


def _written(res):
    me = bpy.data.meshes.new("hs_low")
    H.write_mesh(me, res)
    return me


# ------------------------------------------------------------------------------------- A1

def test_a1_gates_and_budget(crate):
    """R1 keeps the crate: slivers, count, outline and surface within their gates."""
    out = crate["out"]
    assert out.rung == "R1", out.tried
    g = out.tried[-1][1]
    assert g["under8"] == 0 and g["min_deg"] >= H.SLIVER_DEG
    assert g["curved_under15_share"] <= H.CURVE_SHARE
    assert abs(len(out.result.tris) / TARGET - 1.0) <= 0.10, len(out.result.tris)
    assert g["outline_px"] <= 1.0 and g["outline_max_px"] <= 1.0
    assert g["surface"] <= H.SURFACE
    assert g["flipped"] == 0 and g["new_holes"] == 0 and g["capped"] == 0
    assert out.rows("crate") == ["crate: rebuilt along panel lines"]
    assert all(len(r) <= 44 for r in out.rows())


def test_a1_feature_lines_followed(crate):
    """Every feature edge of the dense source (faces turning FEATURE_DEG or more) has a new
    edge within a quarter of a target edge."""
    co, tris, edge = crate["co"], crate["tris"], crate["edge"]
    res = crate["out"].result
    T = H.Topo(tris, len(co))
    N, _A = H._cross_area(co, tris)
    f0, f1 = H._edge_faces(T, len(tris))
    two = (f0 >= 0) & (f1 >= 0)
    turn = np.degrees(np.arccos(np.clip((N[np.maximum(f0, 0)] * N[np.maximum(f1, 0)]).sum(1), -1, 1)))
    feat = np.flatnonzero(two & (turn >= H.FEATURE_DEG))
    assert len(feat) > 50                     # the recess's creases are there to be followed
    P = 0.5 * (co[T.E[feat, 0]] + co[T.E[feat, 1]])
    Tn = H.Topo(res.tris, len(res.V))
    d = np.full(len(P), np.inf)
    for s0 in range(0, len(Tn.E), 2000):
        e = Tn.E[s0:s0 + 2000]
        d = np.minimum(d, H._seg_dist(P, res.V[e[:, 0]], res.V[e[:, 1]]))
    assert d.max() <= H.SURFACE * edge, (d.max() / edge)


def test_a1_sharp_is_seam_and_no_defects(crate):
    res = crate["out"].result
    me = _written(res)
    try:
        n = len(me.edges)
        sharp = np.empty(n, bool)
        seam = np.empty(n, bool)
        me.edges.foreach_get("use_edge_sharp", sharp)
        me.edges.foreach_get("use_seam", seam)
        assert sharp.any()
        assert np.array_equal(sharp, seam)
        assert rescue.mesh_defects(me) == (0, 0, 0)
        # every edge whose faces meet at SHARP_DEG or more is hard
        ev = np.empty(n * 2, np.int64)
        me.edges.foreach_get("vertices", ev)
        ev = ev.reshape(-1, 2)
        T = H.Topo(res.tris, len(res.V))
        N, _A = H._cross_area(res.V, res.tris)
        f0, f1 = H._edge_faces(T, len(res.tris))
        ang = np.degrees(np.arccos(np.clip((N[f0] * N[f1]).sum(1), -1, 1)))
        hard = {tuple(e) for e in np.sort(T.E[ang >= H.SHARP_DEG], axis=1).tolist()}
        got = {tuple(e) for e in np.sort(ev[sharp], axis=1).tolist()}
        assert hard <= got
    finally:
        bpy.data.meshes.remove(me)


def test_a1_same_at_every_scale(crate):
    co, tris, edge = crate["co"], crate["tris"], crate["edge"]
    base = crate["out"].result
    for k in (0.01, 100.0):
        out = H.rebuild(co * k, tris, edge * k)
        assert out.rung == "R1", (k, out.tried)
        r = out.result
        assert np.array_equal(r.tris, base.tris) and np.array_equal(r.quads, base.quads)
        assert np.array_equal(r.sharp, base.sharp)
        size = float((co.max(0) - co.min(0)).max())
        assert np.abs(r.V / k - base.V).max() <= 1e-6 * size, k


def test_a1_same_under_two_hash_seeds(crate):
    here = _r1(H, crate["co"], crate["tris"], crate["edge"])
    assert np.array_equal(here.tris, crate["out"].result.tris)        # what the ladder kept
    got = []
    for seed in ("0", "4242"):
        env = {**os.environ, "PYTHONHASHSEED": seed}
        child = subprocess.run([sys.executable, str(Path(__file__).resolve()), repr(crate["edge"])], env=env,
                               capture_output=True, text=True, timeout=900, check=False)
        line = next((ln for ln in child.stdout.splitlines() if ln.startswith(MARK)), None)
        assert line is not None, child.stdout[-2000:] + child.stderr[-2000:]
        got.append(json.loads(line[len(MARK):])["digest"])
    assert got[0] == got[1] == _digest(here)


# ------------------------------------------------------------------------------------- A3

def _boom(*_a, **_k):
    raise RuntimeError("forced failure")


def test_a3_r1_failure_falls_to_r2(crate, monkeypatch):
    co, tris = crate["co"], crate["tris"]
    keep = co.copy(), tris.copy()
    monkeypatch.setattr(H, "r1", _boom)
    out = H.rebuild(co, tris, crate["edge"])
    assert out.tried[0] == ("R1", None, "the rebuild stopped on an error")
    assert out.rung == "R2" and not out.flagged, out.tried
    rows = out.rows("crate")
    assert rows == ["crate: plain reduction", "  (the rebuild stopped on an error)"]
    assert all(len(r) <= 44 for r in rows)
    assert np.array_equal(co, keep[0]) and np.array_equal(tris, keep[1])     # input untouched


def test_a3_r2_failure_falls_to_r3(crate, monkeypatch):
    monkeypatch.setattr(H, "r1", _boom)
    monkeypatch.setattr(H, "r2", _boom)
    out = H.rebuild(crate["co"], crate["tris"], crate["edge"])
    assert [t[0] for t in out.tried] == ["R1", "R2", "R3"]
    assert out.rung == "R3" and out.flagged, out.tried
    assert out.rows("crate") == ["crate: rough, needs a look", "  (the rebuild stopped on an error)"]


def test_a3_refused_everywhere_leaves_the_piece_bit_identical(crate, monkeypatch):
    """R1 hands back a result that fails its gates (faces turned over), R2 and R3 break: the
    mesh is not touched and the rows say why."""
    me = crate["ob"].data.copy()
    try:
        before = density.exact_hash(me)

        def turned(V, F, L, scale=None, px=0.0):
            res = H.Result(V, np.asarray(F)[:, ::-1].copy(), np.zeros(len(F), np.int64), np.zeros(1, bool),
                           np.zeros((0, 2), np.int64), "R1")
            res.info = {}
            return res
        monkeypatch.setattr(H, "r1", turned)
        monkeypatch.setattr(H, "r2", _boom)
        monkeypatch.setattr(H, "r3", _boom)
        out = H.rebuild_mesh(me, crate["edge"])
        assert out.result is None and out.rung is None and out.flagged
        assert out.tried[0][2].endswith("faces turned over")
        assert density.exact_hash(me) == before
        rows = out.rows("crate")
        assert rows[0] == "crate: kept as it was" and "turned over" in rows[1]
        assert all(len(r) <= 44 for r in rows)
    finally:
        bpy.data.meshes.remove(me)


def test_seed_keeps_small_pieces_and_reduces_dense_ones(crate):
    """Blender's collapse seeds only a piece denser than SEED times its share, to that."""
    fr = H.Frame(crate["co"])
    V, F = fr.to(crate["co"]), crate["tris"]
    L = crate["edge"] / fr.s
    Vs, Fs, _s = H.seed(V, F, 0.5 * L)
    assert Vs is V and Fs is F                        # within ten times its share at half the edge
    Vs, Fs, _s = H.seed(V, F, L)
    n = H.SEED * H.share(V, F, L)
    assert len(Fs) < len(F) and abs(len(Fs) / n - 1.0) < 0.1
    assert math.isfinite(float(Vs.sum()))
