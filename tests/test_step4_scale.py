"""Step 4 on a multi-million-face original: every part is checked only round itself.

The director's real bull (4.9 million triangles, four one-sided parts) froze Blender for 47+
minutes joining its parts: the checks after each join asked the WHOLE original - one of them
(the second-skin share, _doubled) looped in Python over all 4.9 million faces, 15 minutes a
call, with no yield for Stop. Now each part's checks ask a window of the original (and of the
body the remesher got) round the part (retopo._Near), a lid's crossing check looks only round
the lid (rescue._faces_near), the long work yields between its stages, and Step 4 as a whole
has a time limit: reached, every mesh goes back exactly as it came in and one row (44 at most)
names the slow part.

These tests hold the rule: the window answers exactly as the whole original does; detail far
from a part does not reach its window; the lid shaped round the lid alone is the same patch;
the time limit puts everything back and says which part."""
import numpy as np
import pytest

bpy = pytest.importorskip("bpy")

from test_mirror_rebuild import ARGS, _strap_bull  # noqa: E402
from test_retopo_shape import _run, _stand_in_qr  # noqa: E402


def _bull_parts():
    """The strap bull's original (its plan's forge_rebuild region: the strap), a stand-in for
    the remeshed body (a reduced copy) and the strap's plugs. (src, region, body, plugs, edge)."""
    from forge_bpy import density, rescue, retopo
    ob, _plan, _rows, src = _strap_bull("right")
    region = density.read_rebuild(src) > 0
    assert region.any()
    low = src.copy()
    lo = bpy.data.objects.new("forge_test_low", low)
    bpy.context.scene.collection.objects.link(lo)
    retopo._decimate(lo, 6000)
    pme = rescue.extract(src, region, grow_rings=retopo.REBUILD_RINGS, name="forge_test_part")
    plugs = retopo._plugs_of(pme)
    edge = retopo._piece_edge(retopo._local_edge(lo.data, plugs[0]) or retopo._median_edge(lo.data), plugs[0])
    bpy.data.meshes.remove(pme)
    return ob, src, region, lo, plugs, edge


def _free(*ids):
    for x in ids:
        if isinstance(x, bpy.types.Object):
            me = x.data
            bpy.data.objects.remove(x)
            if me.users == 0:
                bpy.data.meshes.remove(me)
        elif isinstance(x, bpy.types.Mesh):
            x.use_fake_user = False
            if x.users == 0:
                bpy.data.meshes.remove(x)


def test_a_part_checked_round_itself_is_judged_as_against_the_whole_original():
    """Every check a part's join runs - where the part takes over the body (_taken_place), how
    far the result stands off the original (_part_fit, with the body's inside test on its closed
    window), the corners round its roots (_join_faults), a second sheet of skin (_doubled) -
    gives the same answer on the part's window (_Near) as on the whole original and body."""
    from forge_bpy import retopo
    ob, src, region, lo, plugs, edge = _bull_parts()
    body = src.copy()
    near = retopo._Near(src, body, region, plugs, edge, tag="t")
    try:
        me = lo.data
        a = retopo._taken_place(me, src, region, edge)
        b = retopo._taken_place(me, near.full, near.region, edge)
        assert (a == b).all() and a.any(), (int(a.sum()), int(b.sum()))
        fa = retopo._part_fit(me, src, region, body, edge)
        fb = retopo._part_fit(me, near.full, near.region, near.body, edge)
        assert fa == pytest.approx(fb, abs=1e-9), (fa, fb)
        ja = retopo._join_faults(me, src, body, plugs, edge)
        jb = retopo._join_faults(me, near.full, near.body, plugs, edge)
        assert ja == jb, (ja, jb)
        pts = retopo._co(src)[region]
        assert retopo._doubled(src, edge, pts) == pytest.approx(
            retopo._doubled(near.full, edge, retopo._co(near.full)[near.region]), rel=1e-9)
    finally:
        near.free()
        _free(lo, body, src, ob)


def test_detail_far_from_a_part_does_not_reach_its_window():
    """The window is the part's own size: a dense mass of faces far from the part (a third of a
    million faces two body sizes away) leaves the part's window exactly as it was - the
    checks cost what the part costs, whatever the original holds elsewhere. The window's
    margin is in the part's quad edges: the same window at any scale."""
    import bmesh
    from mathutils import Matrix

    from forge_bpy import retopo
    ob, src, region, lo, plugs, edge = _bull_parts()
    big = src.copy()
    bm = bmesh.new()
    bm.from_mesh(big)
    bmesh.ops.create_icosphere(bm, subdivisions=8, radius=0.3, matrix=Matrix.Translation((3.0, 0.0, 0.5)))
    bm.to_mesh(big)
    bm.free()
    region_big = np.concatenate([region, np.zeros(len(big.vertices) - len(region), bool)])
    assert len(big.polygons) > len(src.polygons) + 300000
    n0 = retopo._Near(src, None, region, plugs, edge, tag="a")
    n1 = retopo._Near(big, None, region_big, plugs, edge, tag="b")
    k = 3.0
    scaled = src.copy()
    scaled.transform(Matrix.Scale(k, 4))
    n2 = retopo._Near(scaled, None, region, [[*(np.array(p[:3]) * k), *p[3:6], p[6] * k] for p in plugs],
                      edge * k, tag="c")
    try:
        assert len(n1.full.polygons) == len(n0.full.polygons) and (n1.region == n0.region).all()
        assert len(n2.full.polygons) == len(n0.full.polygons)
    finally:
        for n in (n0, n1, n2):
            n.free()
        _free(lo, big, scaled, src, ob)


def test_a_lid_checked_round_itself_is_the_same_patch(monkeypatch):
    """patch_lids's crossing check looks only at the faces that can reach the moved ones
    (rescue._faces_near): the lids it shapes, and every point of the result, are exactly
    those of the check against every face of the body."""
    from forge_bpy import rescue
    ob, src, region, lo, _plugs, _edge = _bull_parts()
    me = src.copy()
    try:
        assert rescue.cut_out(me, {1: region}, [])
        whole = me.copy()
        got = rescue.patch_lids(me)
        monkeypatch.setattr(rescue, "_near_of", lambda _me, _bm: None)
        was = rescue.patch_lids(whole)
        assert got == was and got["patched"] >= 1, (got, was)
        assert len(me.vertices) == len(whole.vertices)
        assert np.array_equal(rescue_co(me), rescue_co(whole))
    finally:
        _free(lo, me, src, ob)
        if "whole" in locals():
            _free(whole)


def test_a_lid_plate_solved_sparse_is_the_dense_solution():
    """A lid's thin plate (the uniform Laplacian over its free points, two rings held) solved
    sparse (rescue._sparse_lstsq: a few entries per row) is the dense least-squares solution -
    on the real bull's lid it was 0.4 s against 260 s and 5,000 x 4,600 dense numbers."""
    from forge_bpy import rescue
    rng = np.random.default_rng(3)
    n = 30
    held = lambda k: min(k // n, k % n, n - 1 - k // n, n - 1 - k % n) < 2       # noqa: E731
    order = sorted(range(n * n), key=held)
    pos = {k: p for p, k in enumerate(order)}
    free = sum(1 for k in order if not held(k))
    rows = [k for k in order if min(k // n, k % n, n - 1 - k // n, n - 1 - k % n) >= 1]
    X = np.c_[np.array([[k // n, k % n] for k in order], float), rng.normal(0.0, 0.3, len(order))]
    ri, ci, va = [], [], []
    for r, k in enumerate(rows):
        i, j = divmod(k, n)
        nb = [a * n + b for a, b in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1))]
        ri.append(r), ci.append(pos[k]), va.append(-1.0)
        for w in nb:
            ri.append(r), ci.append(pos[w]), va.append(1.0 / len(nb))
    ri, ci, va = np.array(ri), np.array(ci), np.array(va)
    A = np.zeros((len(rows), len(order)))
    np.add.at(A, (ri, ci), va)
    dense, *_ = np.linalg.lstsq(A[:, :free], -A[:, free:] @ X[free:], rcond=None)
    h = ci >= free
    rhs = -np.stack([np.bincount(ri[h], va[h] * X[ci[h], k], minlength=len(rows)) for k in range(3)], 1)
    sparse = rescue._sparse_lstsq(ri[~h], ci[~h], va[~h], len(rows), free, rhs, X[:free])
    assert np.abs(sparse - dense).max() < 1e-7 * n


def rescue_co(me):
    co = np.empty(len(me.vertices) * 3, np.float64)
    me.vertices.foreach_get("co", co)
    return co


class _Clock:
    """retopo's clock, made to jump past the time limit once a part's join begins."""

    def __init__(self, real):
        self.real, self.offset = real, 0.0

    def time(self):
        return self.real.time() + self.offset

    def __getattr__(self, name):
        return getattr(self.real, name)


def test_the_time_limit_puts_every_mesh_back_and_names_the_slow_part(monkeypatch):
    """Step 4 reaches its time limit while the left strap is being joined: the run is closed
    (its temporaries freed), the body is exactly as it came in - every point, its mesh's name,
    its properties - no mesh of the run is left behind, and the report's one row (44 at most)
    names the strap. The panel undoes it as Stop does and shows the row first."""
    import time as _time

    from forge_bpy import retopo
    monkeypatch.setattr(retopo, "_qr_part", _stand_in_qr())
    clock = _Clock(_time)
    monkeypatch.setattr(retopo, "time", clock)
    real_near = retopo._Near

    def slow_near(*a, **k):
        clock.offset += 10 * retopo.STEP_LIMIT                # (the part's join takes "too long")
        return real_near(*a, **k)
    monkeypatch.setattr(retopo, "_Near", slow_near)
    ob, _plan, _rows, src = _strap_bull("right")
    try:
        co0 = rescue_co(ob.data)
        name0, keys0 = ob.data.name, sorted(ob.keys())
        meshes0 = {m.name for m in bpy.data.meshes}
        res = _run(dict(ARGS, symmetry="right"))
        t = res.get("timed_out")
        assert t and not res["parts"], res
        assert "left extra part" in t["what"], t
        assert len(t["row"]) <= 44 and "left extra part" in t["row"], t["row"]
        assert np.array_equal(rescue_co(ob.data), co0)
        assert ob.data.name == name0 and sorted(ob.keys()) == keys0
        assert {m.name for m in bpy.data.meshes} == meshes0
        assert not any(o.name.startswith(("forge_near", "Retopo_")) or o.get("forge_rescue") for o in bpy.data.objects)
    finally:
        _free(src, ob)


def test_the_panel_undoes_a_timed_out_run_as_stop_does(monkeypatch):
    """The panel's Step 4 job ends with the time limit's report: undone as Stop undoes it
    (stop_cleanup), the step back to 'todo', and the error box's first row (44 wide) is the
    limit's row naming the part."""
    import importlib
    import sys
    import textwrap
    from pathlib import Path
    root = str(Path(__file__).resolve().parent.parent / "blender_addon")
    if root not in sys.path:
        sys.path.insert(0, root)
    late = importlib.import_module("forge_send.stages_late")
    calls = []
    monkeypatch.setattr(late.S, "stop_cleanup", lambda label="": calls.append(label))

    class St:
        retopo, retopo_rep, error = "review", "{}", ""
    st = St()
    assert not late._timed_out(st, {"parts": {}}) and not calls
    row = "Over 30 min at the left extra part"
    assert late._timed_out(st, {"timed_out": {"row": row}})
    assert calls == ["retopo"] and st.retopo == "todo" and st.retopo_rep == "{}"
    assert textwrap.wrap(st.error, 44)[0].startswith(row), st.error


def test_the_limit_row_fits_the_panel():
    """The row names the slow part in plain words; a name too long for 44 characters gives a
    shorter row, never a cut one."""
    from forge_bpy import retopo
    assert retopo.limit_row(30, "the left extra part") == "Over 30 min at the left extra part"
    long = retopo.limit_row(30, "the " + retopo._part_words(7, "back_extra3")[4:] + " and more words")
    assert len(long) <= 44 and long.startswith("Over 30 min")
    for k, name in ((1, "extra_l"), (12, "back_extra12"), (3, ""), (4, "part_4")):
        assert len(retopo.limit_row(30, retopo._part_words(k, name))) <= 44
