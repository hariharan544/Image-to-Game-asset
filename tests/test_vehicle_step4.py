"""Step 4 for a vehicle (HS2) through the add-on, on the crumpled toy car.

V3: Step 4 for kind 'vehicle' goes through the vehicle path (forge_bpy.vehicle) and never reaches
Quad Remesher or QuadriFlow; the body's new mesh has its hard edges sharp and seam; each wheel
is an object of its own, named plainly, its origin at the wheel's middle and its X axis the spin
axis; the rows and the Step 4 box are at most 44 characters; Undo brings the original back
untouched and leaves no wheel behind. Stop in a long stage ends the work within seconds and
leaves nothing behind. A vehicle of two parts: the second part's faces join the body's new
mesh, its own new mesh goes (a row says so), and Steps 5 and 6 run on the result, the bake
reading both originals. (Any other kind still takes today's path: test_hardsurf_model.py.)
"""

import importlib
import json
import sys
import threading
import time
from functools import partial
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (HERE, ROOT / "blender_scripts", ROOT / "blender_addon"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

PX = 256
BUDGET = 6000
WHEELS = {"front right wheel": (-0.235, -0.32, 0.125), "front left wheel": (0.27, -0.32, 0.125),
          "back right wheel": (-0.27, 0.32, 0.125), "back left wheel": (0.27, 0.32, 0.125)}

bpy = pytest.importorskip("bpy")

from forge_bpy import density  # noqa: E402
from forge_bpy import hardsurf as H  # noqa: E402
from forge_bpy import vehicle as VH  # noqa: E402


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
    monkeypatch.setattr(VH, "car_steps", partial(VH.car_steps, pixels=PX))       # (fast)
    yield eng, calls
    fake_qr.uninstall()
    F.unregister()


def _scene(roof_box: bool = False):
    import bmesh

    import bodies_hs
    G = importlib.import_module("forge_send.geometry")
    car = bodies_hs.crumpled_car()
    col = bpy.data.collections.new("Forge Parts")
    bpy.context.scene.collection.children.link(col)
    parts = [(car, "body")]
    if roof_box:                                       # a second part: a box on the roof
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0)
        bmesh.ops.scale(bm, vec=(0.2, 0.3, 0.05), verts=bm.verts)
        bmesh.ops.translate(bm, vec=(0.0, 0.05, 0.39), verts=bm.verts)
        me = bpy.data.meshes.new("RoofBox")
        bm.to_mesh(me)
        bm.free()
        box = bpy.data.objects.new("RoofBox", me)
        bpy.context.scene.collection.objects.link(box)
        parts.append((box, "prop"))
    for ob, role in parts:
        mat = bpy.data.materials.new(ob.name + "_paint")
        ob.data.materials.append(mat)
        for c in list(ob.users_collection):
            c.objects.unlink(ob)
        col.objects.link(ob)
        ob[G.ROLE] = role
    st = bpy.context.scene.forge_stage
    st.repair, st.asset_kind, st.budget, st.gets_in = "approved", "vehicle", BUDGET, False
    bpy.context.view_layer.update()
    return car, st


def test_v3_vehicle_step4_goes_through_the_vehicle_path(addon):
    eng, calls = addon
    L = importlib.import_module("forge_send.stages_late")
    S = importlib.import_module("forge_send.steps")
    C = importlib.import_module("forge_bpy.common")
    car, st = _scene()
    before = density.exact_hash(car.data)
    assert bpy.ops.forge.step(action="retopo_run") == {"FINISHED"}, st.error
    assert st.retopo == "review", st.error
    assert calls == [] and eng.jobs == []                  # no Quad Remesher, no QuadriFlow
    rep = json.loads(st.retopo_rep)
    hs = rep["hardsurface"]
    assert hs["vehicle"] and hs["refused"] is None, hs["rows"]
    assert rep["parts"]["CrumpledCar"]["method"] == "vehicle"
    assert abs(rep["total_tris"] / BUDGET - 1.0) <= VH.BUDGET_TOL, rep["total_tris"]
    lows = {o.name: o for o in S.lows()}
    assert sorted(lows) == sorted(["CrumpledCar_low", *WHEELS]), sorted(lows)
    body = lows["CrumpledCar_low"]
    me = body.data
    sharp, seam = np.empty(len(me.edges), bool), np.empty(len(me.edges), bool)
    me.edges.foreach_get("use_edge_sharp", sharp)
    me.edges.foreach_get("use_seam", seam)
    assert sharp.any() and np.array_equal(sharp, seam)    # sharp edges reach Step 5 as seams
    for name, centre in WHEELS.items():
        w = lows[name]
        mw = np.array(w.matrix_world)
        assert np.linalg.norm(mw[:3, 3] - centre) <= 0.05 * 0.125, (name, mw[:3, 3])
        assert np.allclose(mw[:3, 0], (1.0, 0.0, 0.0), atol=1e-6)     # spin axis: X, across the car
        assert C.high_for(w) is not None and C.high_for(w).name == "CrumpledCar"   # baked from it
        co = np.array([v.co[:] for v in w.data.vertices])
        assert np.abs(co).max() < 0.14                                 # round its own middle
        assert rep["parts"][w.get("forge_part")]["method"] == "vehicle"
    assert car.hide_get() and density.exact_hash(car.data) == before
    rows = [t for _icon, t in L._retopo_rows(rep)]
    assert rows and all(len(r) <= 44 for r in rows), rows
    assert "Wheels: 4 found, each its own piece" in rows and any("Triangles:" in r for r in rows), rows
    from test_stage_late import _Layout
    lay = _Layout()
    L._draw_retopo(lay, st)                                # the Step 4 box as the panel draws it
    assert "Player gets in: no" in lay.labels and "Both sides kept (no mirror)" in lay.labels, lay.labels
    assert all(len(t) <= 44 for t in lay.labels), lay.labels
    assert lay.pressable("Undo retopology") == [True]

    assert bpy.ops.forge.step(action="retopo_undo") == {"FINISHED"}
    assert S.lows() == [] and not car.hide_get() and st.retopo == "todo"
    assert not any(n in bpy.data.objects for n in WHEELS)
    assert density.exact_hash(car.data) == before


def _drive(gen):
    while hasattr(gen, "__next__"):
        try:
            next(gen)
        except StopIteration as stop:
            return stop.value
    return gen


def test_v3_two_parts_go_through_steps_4_to_6(addon, tmp_path, monkeypatch):
    """The roof box's faces join the body's new mesh: its own new mesh goes, a row says so, no
    part is said to have no new mesh, and Steps 5 and 6 run on every new mesh (none empty), the
    body and the wheels baked from both originals. Undo brings both originals back."""
    L = importlib.import_module("forge_send.stages_late")
    S = importlib.import_module("forge_send.steps")
    C = importlib.import_module("forge_bpy.common")
    car, st = _scene(roof_box=True)
    box = bpy.data.objects["RoofBox"]
    before = (density.exact_hash(car.data), density.exact_hash(box.data))
    assert bpy.ops.forge.step(action="retopo_run") == {"FINISHED"}, st.error
    assert st.retopo == "review", st.error
    rep = json.loads(st.retopo_rep)
    assert rep["hardsurface"]["refused"] is None, rep["hardsurface"]["rows"]
    assert rep["hardsurface"]["joined"] == ["RoofBox"]
    lows = {o.name: o for o in S.lows()}
    assert sorted(lows) == sorted(["CrumpledCar_low", *WHEELS]), sorted(lows)
    assert all(len(o.data.polygons) for o in lows.values())
    assert S.missing_lows() == [] and "RoofBox" not in rep["parts"]
    rows = [t for _icon, t in L._retopo_rows(rep)]
    assert "    RoofBox: joined into the body" in rows and all(len(r) <= 44 for r in rows), rows
    for o in lows.values():
        assert [h.name for h in C.highs_for(o)] == ["CrumpledCar", "RoofBox"], o.name

    uv = _drive(S.run_uv(256, use_uvpm=False, use_uvgami=False))
    assert sorted(uv["parts"]) == sorted(o.get("forge_part") for o in lows.values()), uv["parts"]
    assert all(r.get("has_uv") for r in uv["parts"].values()), uv["parts"]
    monkeypatch.setattr(S, "work_dir", lambda: tmp_path)       # (the textures: the test's folder)
    bake = _drive(S.run_bake(64, samples=1, device="CPU"))
    for part, r in bake["parts"].items():
        assert sorted(r["maps"]) == sorted(["normal", "ao", "basecolor", "roughness", "metallic"]), (part, r)
        assert r["baked_from"] == ["CrumpledCar", "RoofBox"], (part, r)
    assert "forge_bake_joined" not in bpy.data.objects

    assert bpy.ops.forge.step(action="retopo_undo") == {"FINISHED"}
    assert S.lows() == [] and not car.hide_get() and not box.hide_get()
    assert (density.exact_hash(car.data), density.exact_hash(box.data)) == before


def test_v3_stop_ends_a_long_stage(monkeypatch):
    """The panel's Stop (closing the generator) during the reduction, the longest stage: the
    panel is handed back within STOP_WAIT, the work ends soon after (its thread gone), and the
    generator came back often until then."""
    import bodies_hs
    bpy.ops.wm.read_homefile(use_empty=True)
    co, tris = H.read_arrays(bodies_hs.crumpled_car().data)
    gen = VH.car_steps([(co, tris, None)], BUDGET, pixels=PX)
    gaps, last, said = [], time.time(), ""
    while "reducing the body" not in said:
        said = next(gen)
        now = time.time()
        gaps.append(now - last)
        last = now
    t = time.time()
    gen.close()
    took = time.time() - t
    assert took < H.STOP_WAIT + 0.5, took
    while H.ending() and time.time() - t < 30.0:
        time.sleep(0.05)
    assert not any(th.name == "forge-hardsurf" and th.is_alive() for th in threading.enumerate())
    print(f"longest wait between yields {max(gaps):.2f} s; Stop handed back in {took:.2f} s")


def test_v3_stop_hands_back_while_a_step_has_no_look(addon):
    """Stop while the work is in a long step that never looks at the flag (an array step on a big
    model): the panel is handed back within STOP_WAIT, and the job stays busy (no new step can
    start next to the work) until the work has ended; then it is free."""
    L = importlib.import_module("forge_send.stages_late")
    release = threading.Event()

    def work(say):
        say("a long step")
        release.wait(30.0)                             # (no look at the flag)
        return 1
    gen = H._threaded(work)
    assert next(gen) == "a long step"
    t = time.time()
    gen.close()
    took = time.time() - t
    try:
        assert took < H.STOP_WAIT + 0.5, took
        assert H.ending() and L.job_running() and L.job_label() == L.ENDING_JOB
    finally:
        release.set()
    while H.ending() and time.time() - t < 10.0:
        time.sleep(0.02)
    assert not H.ending() and not L.job_running() and L.job_label() == ""
