"""Rules of the whole-model hard-surface step (forge_bpy.hardsurf.model_steps).

- A budget above what the model has: no piece is rebuilt finer than its own source, the edge
  solve does not keep shrinking, and the rows say the model was under the budget as it came.
- Thin corners are counted on every kept result, whatever its rung: the Slivers row never says
  'none' over a rough or kept piece that has them.
- Never seen from outside: a closed body whose cabin is joined smoothly to its outer skin (one
  panel) loses the cabin, cut cleanly, and keeps it with 'Player gets in'.
- The work runs off Blender's thread: the generator comes back often, and closing it (Stop)
  ends the work.
- The rows count pieces kept as they were light apart from rebuilt ones; a piece every rung
  refused is written with no new sharp edge, seam or custom normal, and its rows say what was
  still done to it.
"""

import importlib
import json
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parent
for _p in (HERE, HERE.parent / "blender_scripts", HERE.parent / "blender_addon"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

bpy = pytest.importorskip("bpy")

import bodies_hs  # noqa: E402
from forge_bpy import hardsurf as H  # noqa: E402
from test_hardsurf_model import _vehicle_scene, addon  # noqa: E402,F401


def _toy():
    bpy.ops.wm.read_homefile(use_empty=True)
    ob = bodies_hs.toy_car()
    return H.read_arrays(ob.data)


def _boom(*_a, **_k):
    raise RuntimeError("forced failure")


def test_a_budget_above_the_model_keeps_it_as_it_came():
    """The toy car (about 16k triangles) at 40,000: one measured total, no piece rebuilt finer
    than its own source, done in seconds (it used to shrink the edge every step until memory
    ran out)."""
    co, tris = _toy()
    t = time.time()
    M = H.rebuild_model([(co, tris, None)], 40000)
    assert time.time() - t < 120
    assert len(M.solve) == 1 and M.dense <= 40000, M.solve
    assert M.tris <= M.dense, (M.tris, M.dense)
    for p in M.pieces:
        assert p.out.result is not None and len(p.out.result.tris) <= len(p.F), (p.where, p.out.tried)
    texts = [t for _lv, t in M.rows()]
    assert "  (under the budget as it came)" in texts, texts
    assert all(len(t) <= 44 for t in texts)


def test_light_pieces_are_not_rebuilt_while_sizing(monkeypatch):
    """A piece with no more triangles than its share counts its own triangles: R1 is not run."""
    co, tris = _toy()
    calls = []
    real = H.r1
    monkeypatch.setattr(H, "r1", lambda *a, **k: calls.append(len(a[1])) or real(*a, **k))
    p = H.Piece(0, np.arange(len(tris)), co, tris)
    L = H.dense_edge(co, tris) * 0.5                  # finer than the source: the piece is light
    assert H._r1_count(p, L) == len(tris) and calls == []


def test_slivers_row_counts_every_rung(monkeypatch):
    """R1 and R2 refused everywhere: what R3 keeps has thin corners, and the row says so."""
    monkeypatch.setattr(H, "r1", _boom)
    monkeypatch.setattr(H, "r2", _boom)
    co, tris = _toy()
    M = H.rebuild_model([(co, tris, None)], 6000)
    rungs = [p.out.rung for p in M.pieces]
    assert "R3" in rungs, rungs
    true = 0
    for p in M.pieces:
        r = p.out.result
        V, F = (p.V, p.F) if r is None else (r.V, r.tris)
        true += int((np.round(H.corner_angles(V, F), 3) < H.SLIVER_DEG).sum())
    assert true > 0 and M.gates["under8"] > 0, (true, M.gates)
    rows = M.rows()
    assert ("bad", f"Slivers: {M.gates['under8']} corners under 8 degrees") in rows, rows
    assert ("ok", "Slivers: none under 8 degrees") not in rows


def _cabin(gets_in: bool):
    bpy.ops.wm.read_homefile(use_empty=True)
    ob = bodies_hs.cabin_car()
    co, tris = H.read_arrays(ob.data)
    return H.rebuild_model([(co, tris, None)], 3000, gets_in=gets_in)


def _deep(M):
    """Result points deep in the cabin: inside its opening, under the rim's reach, above the
    floor."""
    w, d, depth = bodies_hs.CABIN
    P = np.concatenate([r.V for r in M.results if r is not None])
    return ((np.abs(P[:, 0]) < 0.5 * w) & (np.abs(P[:, 1]) < 0.5 * d) & (P[:, 2] < 0.375 - 0.1)
            & (P[:, 2] > 0.375 - depth - 0.01))


def test_cabin_joined_to_the_skin_is_left_out():
    """The cabin is one panel with the outer skin: it goes all the same, cut cleanly (the body
    is still rebuilt along its panel lines), and the outline does not move."""
    M = _cabin(False)
    body = max(M.pieces, key=lambda p: p.dense)
    assert body.removed > 1000 and M.removed >= body.removed, (body.removed, M.removed)
    assert not _deep(M).any()
    assert body.out.rung == "R1", body.out.tried
    assert M.gates["outline_px"] <= H.OUTLINE_PX, M.gates
    assert f"Never seen from outside: {M.removed:,} removed" in [t for _lv, t in M.rows()]


def test_cabin_kept_when_the_player_gets_in():
    M = _cabin(True)
    assert M.removed == 0 and _deep(M).sum() >= 8
    body = max(M.pieces, key=lambda p: p.dense)
    assert body.scale is not None and (body.scale > 1.0).any()          # (coarser, not removed)


def test_cut_follows_a_line_not_the_faces():
    """A flat grid whose far half no ray sees: the cut runs along one straight line through the
    faces (its new open border is straight), whatever the faces' size."""
    n = 12
    xs = np.linspace(0.0, 1.0, n + 1)
    V = np.array([(x, y, 0.0) for y in xs for x in xs])
    F = []
    for j in range(n):
        for i in range(n):
            a = j * (n + 1) + i
            F += [[a, a + 1, a + n + 2], [a, a + n + 2, a + n + 1]]
    F = np.array(F)
    seen = V[F].mean(1)[:, 0] < 0.3
    c = H.cut_unseen(V, F, seen, 0.1)
    assert c.removed > 0 and len(c.F) < len(F)
    T = H.Topo(c.F, len(c.V))
    ob = np.unique(T.E[T.count == 1])
    # (off the grid's own border rows, where the seen side itself ends a cell short)
    inner = ob[(c.V[ob, 0] > 0.05) & (c.V[ob, 0] < 0.95) & (c.V[ob, 1] > 1.0 / n) & (c.V[ob, 1] < 0.99)]
    assert len(inner) >= n                            # the cut border, inside the grid
    assert np.ptp(c.V[inner, 0]) <= 0.1 * (1.0 / n)   # all on one line x = const
    assert H.corner_angles(c.V, c.F).min() > 5.0      # and no needle faces along it


def test_the_work_comes_back_often_and_stops_when_closed(monkeypatch):
    """A step that runs for seconds without a word (as a big body's collapse does): the
    generator still comes back every fraction of a second, so Blender gets its turn between;
    closing it (the panel's Stop) in that step hands the panel back within STOP_WAIT, and the
    work ends soon after (ending() says so until then)."""
    co, tris = _toy()
    real = H.seen_faces
    monkeypatch.setattr(H, "seen_faces", lambda *a, **k: (time.sleep(3.0), real(*a, **k))[1])
    gen = H.model_steps([(co, tris, None)], 6000)
    gaps, last, said = [], time.time(), ""
    while "piece 1 of" not in said:
        said = next(gen)
        now = time.time()
        gaps.append(now - last)
        last = now
    gen.close()
    assert max(gaps) < 1.5, max(gaps)
    while H.ending():
        time.sleep(0.05)
    gen = H.model_steps([(co, tris, None)], 6000)
    while "looking from every side" not in next(gen):
        pass
    t = time.time()
    gen.close()                                        # (the panel's Stop, in the long step)
    took = time.time() - t
    assert took < H.STOP_WAIT + 0.5, took
    while H.ending() and time.time() - t < 30.0:       # (the step's 3 s, then its next look)
        time.sleep(0.05)
    assert not H.ending()
    assert not any(th.name == "forge-hardsurf" and th.is_alive() for th in threading.enumerate())


def test_rows_count_light_pieces_apart():
    M = H.Model()
    M.budget = M.tris = 1000
    for rung in ("R1", "R1", "R0"):
        p = H.Piece(0, [0], np.zeros((3, 3)), np.array([[0, 1, 2]]))
        p.out = H.Outcome()
        p.out.rung, p.out.result = rung, object()
        M.pieces.append(p)
    rows = M.rows()
    assert rows[0] == ("ok", "Hard surface: 2 rebuilt, 1 already light"), rows


def test_kept_as_it_was_gets_nothing_new(addon, monkeypatch):
    """Every rung refused on every piece: the new mesh is the source faces with no sharp edge,
    no seam and no custom normals; the rows say what was still done; the Step 4 rows show the
    mirror row once. (Step 4 for a vehicle now takes the vehicle path, so the hard-surface
    method is run here directly, as an optional rung.)"""
    monkeypatch.setattr(H, "r1", _boom)
    monkeypatch.setattr(H, "r2", _boom)
    monkeypatch.setattr(H, "r3", _boom)
    real = H.check

    def no_r0(V, F, res, *a, **k):                    # (the light pieces refused too)
        g = real(V, F, res, *a, **k)
        if res.rung == "R0":
            g["ok"], g["why"] = False, ["forced failure"]
        return g
    monkeypatch.setattr(H, "check", no_r0)
    from forge_bpy import retopo
    L = importlib.import_module("forge_send.stages_late")
    S = importlib.import_module("forge_send.steps")
    car, st = _vehicle_scene()
    S.prepare_retopo(None, mirror=False)
    gen = retopo.run({"method": "hardsurface", "target_tris": int(st.budget), "gets_in": False,
                      "min_tris_per_part": S.MIN_TRIS_PER_PART})
    while True:
        try:
            next(gen)
        except StopIteration as stop:
            rep = stop.value
            break
    me = S.lows()[0].data
    sharp, seam = np.empty(len(me.edges), bool), np.empty(len(me.edges), bool)
    me.edges.foreach_get("use_edge_sharp", sharp)
    me.edges.foreach_get("use_seam", seam)
    assert not sharp.any() and not seam.any()
    assert not me.has_custom_normals
    rows = [t for _lv, t in rep["hardsurface"]["rows"]]
    assert "the body: kept as it was" in rows, rows
    i = rows.index("the body: kept as it was")
    assert rows[i + 2] == "  (done: unseen faces removed)", rows[i:i + 3]
    assert all(len(t) <= 44 for t in rows)
    shown = [t for _icon, t in L._retopo_rows(json.loads(json.dumps(rep)))]
    assert shown.count("Both sides kept (no mirror)") == 1, shown
    assert all(len(t) <= 44 for t in shown), shown