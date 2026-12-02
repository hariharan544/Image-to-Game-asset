"""Steps 4-9 of the in-Blender workflow, clicked through on a test character.

Quad Remesher / UVPackmaster / Auto-Rig Pro are not installed here: the steps must fall
back (Blender remesher / packer) or stop with a clear message (rig), never crash.
"""

import importlib
import json
import sys
from pathlib import Path

import pytest

bpy = pytest.importorskip("bpy")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "blender_addon"))
sys.path.insert(0, str(ROOT / "blender_scripts"))


def test_steps_4_to_9(tmp_path):
    from forge_bpy import fixture

    F = importlib.import_module("forge_send")
    F.register()
    try:
        fixture.humanoid({"out": str(tmp_path / "h.glb")})      # body + sword + skeleton
        for o in list(bpy.data.objects):
            if o.type == "ARMATURE":
                bpy.data.objects.remove(o)
        body, sword = bpy.data.objects["Body"], bpy.data.objects["Sword"]
        for o in (body, sword):
            o.parent = None
            o.vertex_groups.clear()
            for m in list(o.modifiers):
                o.modifiers.remove(m)
        bpy.context.view_layer.update()
        for o in bpy.context.view_layer.objects:
            o.select_set(o.name in ("Body", "Sword"))
        bpy.ops.wm.save_as_mainfile(filepath=str(tmp_path / "hero.blend"))
        st = bpy.context.scene.forge_stage
        st.height_m = 1.8
        assert bpy.ops.forge.stage_collect() == {"FINISHED"}
        assert bpy.ops.forge.stage_approve_layout() == {"FINISHED"}
        assert bpy.ops.forge.stage_repair() == {"FINISHED"}
        assert bpy.ops.forge.stage_approve_repair() == {"FINISHED"}

        # 4 retopology (no Quad Remesher here -> Blender's remesher, reported as a fallback)
        st.budget = 4000
        from forge_send import steps as S
        split = dict(S.budget_split(st.budget, st.report))     # props SHARE the budget
        assert set(split) == {"body", "Sword"} and split["body"] > split["Sword"], split
        assert abs(sum(split.values()) - 4000) < 2 * S.MIN_TRIS_PER_PART, split
        assert bpy.ops.forge.step(action="retopo_map") == {"FINISHED"}, st.error
        assert "QR_Density" in bpy.data.objects["Body"].data.color_attributes
        assert bpy.data.objects["Body"].data.color_attributes.active_color_name == "QR_Density"
        assert bpy.ops.forge.step(action="retopo_map") == {"FINISHED"}            # hide again
        assert not bpy.data.objects["Body"].hide_get()          # no new mesh yet: the bull stays visible
        assert bpy.ops.forge.step(action="retopo_run") == {"FINISHED"}, st.error
        assert st.retopo == "review", st.error
        rep = json.loads(st.retopo_rep)
        assert set(rep["parts"]) == {"Body", "Sword"} and rep["total_tris"] <= 4000 * 1.1
        lows = [o for o in bpy.data.objects if o.get("forge_role") == "low"]
        assert len(lows) == 2 and all(o.name.endswith("_low") for o in lows)
        assert bpy.data.objects["Body_low"]["forge_symmetry_x"] and not bpy.data.objects["Sword_low"]["forge_symmetry_x"]
        assert bpy.data.objects["Body"].hide_get()                   # original kept, hidden
        bpy.ops.forge.step(action="retopo_compare")
        assert not bpy.data.objects["Body"].hide_get() and bpy.data.objects["Body"].location.x > 0
        # the original moves aside as one group (props stay on it)
        assert bpy.data.objects["Body"].location.x == bpy.data.objects["Sword"].location.x
        # running again while compared: symmetry must come from the real (centred) position
        assert bpy.ops.forge.step(action="retopo_run") == {"FINISHED"}, st.error
        assert bpy.data.objects["Body_low"]["forge_symmetry_x"]
        assert bpy.data.objects["Body"].location.x == 0
        bpy.ops.forge.step(action="retopo_compare")
        assert bpy.ops.forge.step(action="retopo_approve") == {"FINISHED"}
        assert bpy.data.objects["Body"].location.x == 0 and st.retopo == "approved"

        # 5 UVs
        lows = [o for o in bpy.data.objects if o.get("forge_role") == "low"]    # rebuilt by the 2nd run
        st.tex_size = "1024"
        assert bpy.ops.forge.step(action="uv_run") == {"FINISHED"} and st.uv == "review", st.error
        uv = json.loads(st.uv_rep)["parts"]
        assert all(r["has_uv"] and r["overlap_pct"] < 1.0 for r in uv.values()), uv
        bpy.ops.forge.step(action="uv_checker")
        assert all(o.data.materials[0].name == "FORGE_UV_CHECKER" for o in lows)
        assert bpy.ops.forge.step(action="uv_approve") == {"FINISHED"}
        assert all(o.data.materials[0].name != "FORGE_UV_CHECKER" for o in lows)

        # 6 bake (CPU here)
        assert bpy.ops.forge.step(action="bake_run") == {"FINISHED"} and st.bake == "review", st.error
        assert bpy.data.objects["Body"].hide_get() and bpy.data.objects["Sword"].hide_get()  # originals hidden
        bake = json.loads(st.bake_rep)["parts"]
        assert set(bake["Body"]["maps"]) == {"basecolor", "normal", "roughness", "metallic", "ao"}
        assert all(Path(p).exists() for p in bake["Body"]["maps"].values())
        assert bake["Body"]["bake_miss_ratio"] < 0.1
        mat = bpy.data.objects["Body_low"].data.materials[0]
        imgs = {n.image.name for n in mat.node_tree.nodes if n.type == "TEX_IMAGE"}
        assert {"T_Body_basecolor", "T_Body_normal"} <= imgs
        assert bpy.ops.forge.step(action="bake_approve") == {"FINISHED"}

        # 7 colour: Tripo round trip with the exported part (same shape) re-imported
        assert bpy.ops.forge.step(action="colour_tripo") == {"FINISHED"}
        glb = tmp_path / "hero_forge" / "retexture" / "Sword.glb"
        assert glb.exists()
        bpy.context.view_layer.objects.active = bpy.data.objects["Sword_low"]
        assert bpy.ops.forge.import_retexture(filepath=str(glb)) == {"FINISHED"}, st.error
        m = bpy.data.objects["Sword_low"].data.materials
        assert len(m) == 1 and {"T_Sword_basecolor", "T_Sword_normal"} <= {
            n.image.name for n in m[0].node_tree.nodes if n.type == "TEX_IMAGE"}
        assert len([o for o in bpy.data.objects if o.type == "MESH"]) == 4   # import cleaned up
        assert bpy.ops.forge.step(action="colour_approve") == {"FINISHED"}

        # 8 rig: Auto-Rig Pro missing -> clear message, nothing broken
        try:
            bpy.ops.forge.step(action="rig_place")
        except RuntimeError:
            pass
        assert "Auto-Rig Pro" in st.error and st.rig == "todo"

        # 9 export without a rig (static meshes) - Unreal + Unity
        S = importlib.import_module("forge_send.steps")
        bake_rep = json.loads(st.bake_rep)
        un = S.export_engine("unreal", bake_rep)
        ui = S.export_engine("unity", bake_rep, unity_budget=1500)
        assert Path(un["meshes"]["body"]).exists() and Path(ui["meshes"]["body"]).exists()
        assert any(p.endswith("_ORM.png") for p in un["textures"]["Body"].values())
        assert Path(un["preview"]).exists()
        names = sorted(o.name for o in bpy.data.objects if o.type == "MESH")
        assert names == ["Body", "Body_low", "Sword", "Sword_low"], names     # temp copies gone
    finally:
        F.unregister()


def test_joint_guess_on_t_pose():
    from forge_bpy import fixture, joints
    from mathutils import Vector

    fixture.humanoid({"out": "/tmp/_forge_h.glb"})
    J = joints.estimate(bpy.data.objects["Body"])
    ref = {n: Vector(h) for n, p, h, t in fixture.UE_SKELETON}
    pairs = {"pelvis": "pelvis", "neck": "neck_01", "head": "head"}
    for s in "lr":
        for k in ("clavicle", "upperarm", "lowerarm", "hand", "thigh", "calf", "foot", "ball"):
            pairs[f"{k}_{s}"] = f"{k}_{s}"
    worst = max((J[k][0] - ref[v]).length for k, v in pairs.items())
    assert worst < 0.08 * 1.8, worst                       # within 8% of the body height
    assert J["hand_l"][0].x > 0 and J["hand_r"][0].x < 0 and J["_front"] == -1.0
    from forge_bpy.arp_rig import missing_joints, ref_targets
    assert not missing_joints(J)
    t = ref_targets(J, 0.0, 1.8)
    assert {"thumb1_ref.l", "index1_base_ref.l", "foot_heel_ref.r", "head_ref.x"} <= set(t)


def test_job_lock_lives_in_memory_and_stale_results_are_discarded():
    F = importlib.import_module("forge_send")
    F.register()
    try:
        L = importlib.import_module("forge_send.stages_late")
        st = bpy.context.scene.forge_stage
        st.repair = "approved"
        hits = []

        def slow():
            yield 0.01
            st.repair = "review"                      # the director re-opened step 3 meanwhile
            yield 0.01
            return {"ok": 1}
        L.run(st, "test job", slow, lambda st, r: hits.append(r))
        assert hits == [] and "discarded" in st.error and not L.job_running()
        L.run(st, "test job", lambda: {"ok": 2}, lambda st, r: hits.append(r))
        assert hits == [{"ok": 2}] and st.error == ""
        # a busy flag saved by add-on 1.2.0 is cleared when a file loads
        st.busy = "retopology"
        L._JOB["on_done"] = lambda *a: None
        L._on_load()
        assert st.busy == "" and not L.job_running()
        # while a job runs, step 2/3 buttons are disabled
        L._JOB["on_done"] = lambda *a: None
        assert not bpy.types.FORGE_OT_stage_reopen.poll(bpy.context)
        L._JOB.clear()
        assert bpy.types.FORGE_OT_stage_reopen.poll(bpy.context)
        # a long job: the panel shows it, Stop ends it and unlocks everything
        from unittest import mock

        def endless():
            while True:
                yield 1.0
        L._JOB.update({"gen": endless(), "on_done": lambda *a: None, "label": "retopology", "started": 0})
        L.S._mod("retopo").STATUS["text"] = "Body_low: rebuilding thin part 1"
        F.stages_ui.FORGE_PT_stages.draw(mock.MagicMock(), bpy.context)
        leftover = bpy.data.objects.new("Body_low_rescue0", bpy.data.meshes.new("r"))
        bpy.context.scene.collection.objects.link(leftover)
        assert bpy.ops.forge.stop_job() == {"FINISHED"}
        assert not L.job_running() and "Stopped" in st.error
        assert "Body_low_rescue0" not in bpy.data.objects and L.S._mod("retopo").STATUS["text"] == ""
        assert bpy.types.FORGE_OT_stage_reopen.poll(bpy.context)
    finally:
        F.unregister()


def test_detail_map_for_quad_remesher():
    import bmesh
    import numpy as np
    from forge_bpy import density as D

    # colour code = Quad Remesher's own density brush
    c = D.qr_colours(np.array([1.0, 4.0, 0.25, 2.0, 0.5]))
    assert np.allclose(c[0, :3], 1) and np.allclose(c[1, :3], (1, 0, 0)) and np.allclose(c[2, :3], (0, 1, 1))
    assert np.allclose(c[3, :3], (1, 2 / 3, 2 / 3)) and np.allclose(c[4, :3], (2 / 3, 1, 1))
    assert D.qr_density(np.array([0.0, 0.5, 1.0]), 0.0).tolist() == [1.0, 1.0, 1.0]   # strength 0: even

    # a box: corners and edges are detail, the middle of the faces is flat
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=2.0)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=40, use_grid_fill=True)
    me = bpy.data.meshes.new("box")
    bm.to_mesh(me)
    keep = me.color_attributes.new("Col", "BYTE_COLOR", "CORNER")       # the model's own colours
    me.color_attributes.active_color = keep
    s = D.detail_score(me)
    D.write_qr_density(me, s, 0.8, make_active=False)
    assert me.color_attributes.active_color_name == "Col"                 # model colours untouched
    co = np.array([v.co[:] for v in me.vertices])
    lv = np.array([l.vertex_index for l in me.loops])
    col = np.array([d.color_srgb[:] for d in me.color_attributes["QR_Density"].data])
    edge = ((np.abs(co) > 0.97).sum(1) >= 2)[lv]
    flat = ((np.abs(co) < 0.5).sum(1) >= 2)[lv]
    assert col[edge, 1].mean() < 0.85 and col[edge, 0].mean() > 0.95     # reddish: more quads
    assert col[flat, 0].mean() < 0.85 and col[flat, 2].mean() > 0.95     # cyan-ish: fewer quads
    # before remeshing it must be the only colour layer
    assert D.only_qr_density(me) and [a.name for a in me.color_attributes] == ["QR_Density"]


def test_palette_has_the_texture_colours_not_darker_ones():
    import numpy as np
    sys.path.insert(0, str(ROOT / "blender_addon"))
    S = importlib.import_module("forge_send.steps")
    px = np.zeros((64, 64, 4), np.float32)
    px[..., :3] = (0.70, 0.40, 0.25)            # fur
    px[:20, :, :3] = (0.85, 0.65, 0.50)         # belly
    px[50:, 50:, :3] = (0.35, 0.18, 0.10)       # a dark spot
    cols = S.palette_colours(px, k=6)
    assert np.allclose(cols[0], (0.70, 0.40, 0.25), atol=0.02)      # most used first
    for want in ((0.85, 0.65, 0.50), (0.35, 0.18, 0.10)):
        assert any(np.allclose(c, want, atol=0.03) for c in cols), cols
    img = bpy.data.images.new("T_x_basecolor", 64, 64)
    img.pixels.foreach_set(px.ravel())
    pal = S.texture_palette(img)
    assert pal.name == "Forge colours" and 3 <= len(pal.colors) <= 12


def test_mirror_image_uv_islands_are_turned_round():
    """A mirrored half unwraps as a mirror-image island: checker text reads backwards and the
    normal-map tangents flip. Every island ends up the right way round, in the same box."""
    import bmesh
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "blender_scripts"))
    from forge_bpy import uv as U
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=4, y_segments=4, size=1.0)
    me = bpy.data.meshes.new("flipuv")
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new("flipuv", me)
    bpy.context.scene.collection.objects.link(o)
    layer = me.uv_layers.new(name="UVMap")
    for l in me.loops:                              # mirror-image UVs: u = 1 - x
        x, y, _z = me.vertices[l.vertex_index].co
        layer.data[l.index].uv = (0.5 - x * 0.25, 0.5 + y * 0.25)
    before = [tuple(d.uv) for d in layer.data]
    assert U.unflip_islands(o) == 1
    after = [tuple(d.uv) for d in me.uv_layers.active.data]
    assert min(u for u, _v in after) == pytest.approx(min(u for u, _v in before))
    assert max(u for u, _v in after) == pytest.approx(max(u for u, _v in before))
    assert U.unflip_islands(o) == 0                 # now the right way round


def test_redo_only_the_selected_parts_keeps_the_others():
    """'Run for selected parts only': the prop is remeshed again, the body's new mesh is not
    touched, and the prop gets the same budget share as in a full run."""
    import bmesh
    S = importlib.import_module("forge_send.steps")
    G = importlib.import_module("forge_send.geometry")
    bpy.ops.wm.read_homefile(use_empty=True)
    col = bpy.data.collections.new("Forge Parts")
    bpy.context.scene.collection.children.link(col)

    def part(name, kind, r, loc):
        bm = bmesh.new()
        bmesh.ops.create_icosphere(bm, subdivisions=5, radius=r)
        me = bpy.data.meshes.new(name)
        bm.to_mesh(me)
        bm.free()
        o = bpy.data.objects.new(name, me)
        o.location = loc
        col.objects.link(o)
        o[G.ROLE] = kind
        return o
    part("Body", "body", 1.0, (0, 0, 1))
    part("Bell", "prop", 0.3, (2, 0, 1))
    bpy.context.view_layer.update()
    rep = S.run_retopo(4000, use_qr=False, detail=0.0)
    full = {k: v["budget"] for k, v in rep["parts"].items()}
    body_low = next(o for o in S.lows() if o.get("forge_part") == "Body")
    body_mesh, body_faces = body_low.data.name, len(body_low.data.polygons)
    rep2 = S.run_retopo(4000, use_qr=False, detail=0.0, only=["Bell"])
    assert set(rep2["parts"]) == {"Bell"}
    assert rep2["parts"]["Bell"]["budget"] == full["Bell"]           # same share as a full run
    body_low = next(o for o in S.lows() if o.get("forge_part") == "Body")
    assert body_low.data.name == body_mesh and len(body_low.data.polygons) == body_faces
    assert len(S.lows()) == 2 and not S.missing_lows()
    assert S.part_names([body_low]) == ["Body"]


def _arp_like_rig():
    """An armature with Auto-Rig Pro's control names in a T-pose (ARP itself needs a UI)."""
    bpy.ops.wm.read_homefile(use_empty=True)
    a = bpy.data.armatures.new("rig")
    o = bpy.data.objects.new("rig", a)
    bpy.context.scene.collection.objects.link(o)
    o["forge_arp"] = True
    bpy.context.view_layer.objects.active = o
    bpy.ops.object.mode_set(mode="EDIT")
    bones = {"c_spine_01.x": ((0, 0, 0.95), (0, 0, 1.15)), "c_spine_02.x": ((0, 0, 1.15), (0, 0, 1.35)),
             "c_neck.x": ((0, 0, 1.35), (0, 0, 1.45)), "c_head.x": ((0, 0, 1.45), (0, 0, 1.7)),
             "c_hand_ik.l": ((0.8, 0, 1.4), (0.9, 0, 1.4)), "c_foot_ik.l": ((0.1, -0.1, 0.05), (0.1, -0.2, 0.05))}
    for s, x in (("l", 1), ("r", -1)):
        bones[f"c_shoulder.{s}"] = ((0.05 * x, 0, 1.4), (0.2 * x, 0, 1.4))
        bones[f"c_arm_fk.{s}"] = ((0.2 * x, 0, 1.4), (0.5 * x, 0, 1.4))
        bones[f"c_forearm_fk.{s}"] = ((0.5 * x, 0, 1.4), (0.8 * x, 0, 1.4))
        bones[f"c_thigh_fk.{s}"] = ((0.1 * x, 0, 0.9), (0.1 * x, 0, 0.5))
        bones[f"c_leg_fk.{s}"] = ((0.1 * x, 0, 0.5), (0.1 * x, 0, 0.1))
        bones[f"c_ear_01.{s}"] = ((0.12 * x, 0, 1.6), (0.25 * x, 0, 1.62))
    for i in range(3):
        bones[f"c_tail_0{i}.x"] = ((0, 0.15 + 0.15 * i, 0.9 - 0.1 * i), (0, 0.3 + 0.15 * i, 0.8 - 0.1 * i))
    for n, (h, t) in bones.items():
        b = a.edit_bones.new(n)
        b.head, b.tail = h, t
    bpy.ops.object.mode_set(mode="OBJECT")
    o.pose.bones["c_hand_ik.l"]["ik_fk_switch"] = 0.0
    return o


@pytest.mark.parametrize("clip", ["rom", "walk", "idle", "tail"])
def test_sample_animations_play_on_the_rig_and_stop_cleanly(clip):
    S = importlib.import_module("forge_send.steps")
    rig = _arp_like_rig()
    rep = S.sample_animation(clip)
    sc = bpy.context.scene
    assert rep["frames"] == S.CLIP_LENGTH[clip] and sc.frame_end == rep["frames"]
    assert rig.animation_data.action.name == f"FORGE_pose_{clip}"
    assert rig.pose.bones["c_hand_ik.l"]["ik_fk_switch"] == 1.0         # FK while it plays
    if clip in ("walk", "idle", "tail", "rom"):
        assert any(b.startswith("c_tail_") for b in rep["controls"]), rep["controls"]

    def tail_of(bone, f):
        sc.frame_set(f)
        bpy.context.view_layer.update()
        return rig.matrix_world @ rig.pose.bones[bone].tail
    first = [tuple(round(x, 4) for x in tail_of(b, 1)) for b in rep["controls"]]
    last = [tuple(round(x, 4) for x in tail_of(b, rep["frames"] + 1)) for b in rep["controls"]]
    assert first == last                                                # loops cleanly
    if clip == "walk":
        q = rep["frames"] // 4
        assert tail_of("c_thigh_fk.l", 1 + q).y < -0.05 < 0.05 < tail_of("c_thigh_fk.l", 1 + 3 * q).y
        assert tail_of("c_arm_fk.l", 1).z < 1.3                         # arms lowered, not T-pose
    S.pose_test_stop()
    assert rig.animation_data.action is None and "forge_pose_switches" not in rig
    assert rig.pose.bones["c_hand_ik.l"]["ik_fk_switch"] == 0.0


def _rot_deg(pb) -> float:
    import math
    q = pb.rotation_quaternion
    return math.degrees(2 * math.acos(min(1.0, abs(q.w))))


def test_rom_poses_go_out_hold_and_come_back_to_rest():
    """Every range-of-motion pose starts and ends at rest inside its own window (no snap from
    the full pose back to rest), reaches its full pose at the peak, and the clip names it."""
    import math
    S = importlib.import_module("forge_send.steps")
    rig = _arp_like_rig()
    S.sample_animation("rom")
    sc = bpy.context.scene
    pb = rig.pose.bones
    used = [b for b in pb if rig.animation_data.action and b.name != "c_hand_ik.l"]
    for i in range(len(S.ROM_POSES)):
        for f in (1 + i * S.ROM_WINDOW, (i + 1) * S.ROM_WINDOW):          # first and last frame
            sc.frame_set(f)
            worst = max(_rot_deg(b) for b in used)
            assert worst < 1e-4, (S.ROM_POSES[i][0], f, worst)
    by_name = dict(S.ROM_POSES)
    peaks = dict((name, f) for f, name in S.clip_peaks("rom"))
    assert set(peaks) == {n for n, m in S.ROM_POSES if m}
    for name, f in peaks.items():
        sc.frame_set(f)
        assert S.clip_pose("rom", f)[1:] == (name, 1.0)
        for bone, _axis, deg in by_name[name]:
            if "*" in bone or bone not in pb:
                continue
            assert abs(_rot_deg(pb[bone]) - abs(deg)) < 0.5, (name, bone, _rot_deg(pb[bone]), deg)
    # smooth: no control turns more than a third of its pose between two frames
    prev = None
    for f in range(1, S.CLIP_LENGTH["rom"] + 2):
        sc.frame_set(f)
        now = {b.name: b.rotation_quaternion.copy() for b in used}
        if prev:
            step = max(math.degrees(now[n].rotation_difference(prev[n]).angle) for n in now)
            assert step < 125 / 3, (f, step)
        prev = now
    # the frames the director's report named
    assert [S.clip_pose("rom", f)[1] for f in (21, 85, 177)] == ["arms up", "elbows", "look round"]
    S.pose_test_stop()


def _tail_at(rig, bone, f=None):
    if f is not None:
        bpy.context.scene.frame_set(f)
    bpy.context.view_layer.update()
    return rig.matrix_world @ rig.pose.bones[bone].tail, rig.matrix_world @ rig.pose.bones[bone].head


def test_rom_poses_move_the_way_their_names_say():
    """The character faces -Y: 'arms forward' and 'elbows' bring the hands to the front, the
    thigh swings forward and the shin back, the shoulder takes about a third of 'arms up', and
    the walk's elbows bend on their hinge (about Z), not sideways."""
    import math
    S = importlib.import_module("forge_send.steps")
    rig = _arp_like_rig()
    S.sample_animation("rom")
    peak = {name: f for f, name in S.clip_peaks("rom")}
    for s in "lr":
        t, h = _tail_at(rig, f"c_arm_fk.{s}", peak["arms forward"])
        assert t.y < h.y - 0.2, (s, t, h)
        t, h = _tail_at(rig, f"c_arm_fk.{s}", peak["arms back"])
        assert t.y > h.y + 0.1, (s, t, h)
        t, h = _tail_at(rig, f"c_forearm_fk.{s}", peak["elbows"])
        assert t.y < h.y - 0.2, (s, t, h)                               # flexed, not hyperextended
        sh_t, sh_h = _tail_at(rig, f"c_shoulder.{s}", peak["arms up"])
        ar_t, ar_h = _tail_at(rig, f"c_arm_fk.{s}", peak["arms up"])
        lift = lambda a, b: math.degrees(math.atan2(a.z - b.z, abs(a.x - b.x)))     # noqa: E731
        assert 20 < lift(sh_t, sh_h) < 33 and 75 < lift(ar_t, ar_h) <= 90, (lift(sh_t, sh_h), lift(ar_t, ar_h))
    t, h = _tail_at(rig, "c_thigh_fk.l", peak["leg forward and back"])
    assert t.y < h.y - 0.2
    t, h = _tail_at(rig, "c_leg_fk.l", peak["leg forward and back"])
    assert t.y > h.y + 0.2
    S.sample_animation("walk")
    for f in (1, 9, 17, 25):
        for s, x in (("l", 1), ("r", -1)):
            t, h = _tail_at(rig, f"c_forearm_fk.{s}", f)
            assert abs(t.z - h.z) < 1e-4 and t.y < h.y - 0.05, (s, f, t, h)    # about Z, forward
    assert [S.clip_pose("walk", f)[1] for f in (1, 9, 17, 25)] == list(S.WALK_PHASES)
    # the pose test uses the same table (same signs)
    S.pose_test()
    t, h = _tail_at(rig, "c_forearm_fk.l", 30)
    assert t.y < h.y - 0.1
    t, h = _tail_at(rig, "c_arm_fk.r", 30)
    assert t.y < h.y - 0.1
    S.pose_test_stop()


def test_findings_name_the_pose_they_were_found_in():
    S = importlib.import_module("forge_send.steps")
    L = importlib.import_module("forge_send.stages_late")
    rep = {"frames": 61, "grade": "fail", "worst_frame": 85, "checks": {
        "joints": {"grade": "fail", "value": 0.12, "frame": 85, "where": "left forearm"},
        "skin": {"grade": "fail", "stretch": 3.4, "frame": 177, "where": "left ear", "squash": 0.2,
                 "squash_frame": 21, "squash_where": "left shoulder"},
        "crossing": {"grade": "fail", "value": 523, "frame": 85, "at_rest": 0},
        "weights": {"grade": "pass", "points": 10, "unweighted": 0, "over": {"Unity": 0, "Unreal": 0}}}}
    S._attach_poses(rep, "rom")
    assert rep["checks"]["joints"]["pose"]["name"] == "elbows"
    assert rep["checks"]["joints"]["pose"]["bend_deg"] > 100
    assert rep["checks"]["skin"]["pose"]["name"] == "look round"
    assert rep["checks"]["skin"]["squash_pose"]["name"] == "arms up"
    assert rep["worst_pose"]["name"] == "elbows"
    text = "\n".join(t for _i, t in L._anim_rows(rep))
    assert "left forearm thins to 12%" in text and "pose 'elbows'" in text and "(frame 85)" in text, text
    assert "pose 'look round'" in text and "pose 'arms up'" in text, text
    assert max(len(t) for _i, t in L._anim_rows(rep)) <= 60


def test_animation_check_runs_on_the_clip_and_reads_in_plain_words():
    """Step 8 'Check it automatically': the clip goes on, its frames are measured, the panel
    rows say what breaks and where; the rig is left as it was."""
    import bmesh
    from mathutils import Matrix
    S = importlib.import_module("forge_send.steps")
    L = importlib.import_module("forge_send.stages_late")
    rig = _arp_like_rig()
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=12, radius1=0.06, radius2=0.06, depth=0.6,
                          matrix=Matrix.Translation((0.5, 0, 1.4)) @ Matrix.Rotation(1.5708, 4, "Y"))
    side = [e for e in bm.edges if abs(e.verts[0].co.x - e.verts[1].co.x) > 0.3]
    bmesh.ops.subdivide_edges(bm, edges=side, cuts=19, use_grid_fill=True)
    me = bpy.data.meshes.new("Arm")
    bm.to_mesh(me)
    bm.free()
    arm_mesh = bpy.data.objects.new("Body_low", me)
    bpy.context.scene.collection.objects.link(arm_mesh)
    arm_mesh["forge_role"], arm_mesh["forge_part"], arm_mesh["forge_kind"] = "low", "Body", "body"
    gu, gf = arm_mesh.vertex_groups.new(name="c_arm_fk.l"), arm_mesh.vertex_groups.new(name="c_forearm_fk.l")
    for v in me.vertices:
        w = min(max((v.co.x - 0.45) / 0.1, 0.0), 1.0)
        if w < 1:
            gu.add([v.index], 1 - w, "REPLACE")
        if w > 0:
            gf.add([v.index], w, "REPLACE")
    arm_mesh.modifiers.new("Armature", "ARMATURE").object = rig
    gen = S.check_animation_job("rom")
    try:
        while True:
            next(gen)
    except StopIteration as stop:
        rep = stop.value
    assert rep["clip"] == "rom" and rep["frames"] >= 40, rep
    assert set(rep["checks"]) == {"joints", "skin", "crossing", "weights"}
    peaks = {f for f, _n in S.clip_peaks("rom")}
    assert rep["frames"] == len(set(range(1, 196, 4)) | peaks) > 49     # every pose at its peak too
    assert rep["skinning"] == {"preserve_volume": False}
    for k in ("joints", "skin", "crossing"):
        if rep["checks"][k].get("frame") is not None:
            assert rep["checks"][k]["pose"]["name"] == S.clip_pose("rom", rep["checks"][k]["frame"])[1]
    assert rig.animation_data.action.name == "FORGE_pose_rom"          # the clip is on to look at
    rows = L._anim_rows(rep)
    assert rows and all(isinstance(t, str) for _i, t in rows)
    assert max(len(t) for _i, t in rows) <= 60
    # the worst finding per place, each with the pose it was found in
    for r in rep["regions"]:
        for f in r["findings"]:
            if f.get("frame") is not None:
                assert f["pose"]["name"] == S.clip_pose("rom", f["frame"])[1], f
    assert rep["measured_as"]["blend"] == "linear"
    assert rep["grade"] in ("pass", "warn", "fail")
    if rep["grade"] != "pass":
        assert rep["worst_frame"] and 1 <= rep["worst_frame"] <= S.CLIP_LENGTH["rom"]
    S.pose_test_stop()


def test_step4_report_says_how_each_cut_off_part_was_joined():
    """Plain words: one skin, or its own piece with the reason and what to do; an overrun
    that was left as it is (a joined mesh is never decimated). Every row fits the sidebar
    (44 characters: a longer label is cut off at the right edge, losing what to do)."""
    L = importlib.import_module("forge_send.stages_late")
    base = {"method": "quadremesher+1 part(s) separate", "tris_before": 90000, "tris_after": 30000,
            "separate_parts": 1}

    def said(rep):
        rows = [t for _i, t in L._retopo_rows({"parts": {"Body": rep}})]
        assert max(len(t) for t in rows) <= L.PANEL_WIDTH, max(rows, key=len)
        return " ".join(" ".join(t.split()) for t in rows)
    welded = said({**base, "joint": "welded", "joints": [{"part": 1, "joint": "welded"}]})
    assert "joined into the body as one skin" in welded, welded
    kept = said({**base, "joint": "attached: thin faces", "over_budget": 450,
                 "joints": [{"part": 1, "joint": "attached: thin faces"}]})
    assert "kept as its own piece" in kept, kept
    assert "needle-thin faces" in kept and "hidden inside the body" in kept
    assert "450 tris over the budget" in kept and "run again" in kept, kept
    assert "attached:" not in kept and "(thin faces)" not in kept                     # no codes shown
    # a part that does not reach into the body is not "hidden inside" it; parts are named as
    # in the parts plan; a weld with folds left near the root says so
    two = said({**base, "separate_parts": 2, "joint": "attached: no overlap",
                "joints": [{"part": 1, "joint": "attached: no overlap", "name": "tail"},
                           {"part": 2, "joint": "welded", "name": "antenna_l", "folds_near": 12}]})
    assert "the tail: kept as its own piece" in two, two
    assert "does not reach into the body" in two and "hidden inside" not in two
    assert "check its root" in two, two
    assert "the left antenna: joined into the body as one skin" in two, two
    assert "12 folded faces near its root" in two and "paint it denser and run again" in two, two
    assert "part_" not in two and "cut-off part 1" not in two, two
    coarse = said({**base, "joint": "attached: off the surface",
                   "joints": [{"part": 1, "joint": "attached: off the surface"}]})
    assert "cut across the fold" in coarse and "more triangles" in coarse, coarse
    # a plug that still shows next to the body is not 'hidden inside the body: nothing to do'
    shows = said({**base, "joint": "attached: thin faces",
                  "joints": [{"part": 1, "joint": "attached: thin faces", "plug_shows": 0.08}]})
    assert "part of its root shows next to the body" in shows and "nothing to do" not in shows, shows
    # names of parts the finder counts and sides: plain words, the number kept
    named = said({**base, "separate_parts": 3, "joint": "attached: thin faces",
                  "joints": [{"part": 1, "joint": "welded", "name": "tail2"},
                             {"part": 2, "joint": "welded", "name": "extra_l2"},
                             {"part": 3, "joint": "welded", "name": "back_extra"}]})
    assert "the second tail:" in named and "the second left extra part:" in named, named
    assert "the part on the back:" in named and "extra l" not in named, named
    # every other row of a busy report fits too
    said({**base, "symmetry": False, "asymmetry_pct": 12.5, "creases": {"left_pct": 95, "right_pct": 60,
                                                                       "carved_tris": 1234},
          "piece_fallbacks": ["voxel + QuadriFlow"], "open_edges": 12, "bad_edges": 3, "loose": 1, "stacked": 4,
          "tidied": {"welded": 12, "stacked": 3, "rebuilt": True},
          "split_kept": ["the tail: its root is too long and thin, or lies along the body, for a hidden plug: "
                         "kept with the body", "not mirrored: the cut for the tail sits to one side of the "
                                               "middle, mirroring would copy it to the other side"],
          "shape": {"lost_pct": 3.2, "max_gap_pct": 4.1, "detail_only": True, "refined": 2, "rescued": 1}})


def _fix_scene():
    """A Step 4 result as the panel sees it: the quad sphere on its original (the body), its
    report, Step 4 in review; the fix base taken as Step 4's Done takes it."""
    sys.path.insert(0, str(ROOT / "tests"))
    import bodies
    from forge_bpy import density
    low, high = bodies.sphere_pair()
    low["forge_kind"] = high["forge_kind"] = "body"
    col = bpy.data.collections.new("Forge Parts")
    bpy.context.scene.collection.children.link(col)
    col.objects.link(high)
    st = bpy.context.scene.forge_stage
    st.repair, st.retopo = "approved", "review"
    st.retopo_rep = json.dumps({"parts": {"Body": {
        "tris_after": 3000, "open_edges": 0, "bad_edges": 0, "loose": 0, "stacked": 0,
        "fit_target": {"mirror": "", "x0": 0.0, "side": ""}, "low_fp": density.low_fp(low.data)}}})
    importlib.import_module("forge_send.stages_late")._fix_bases()
    return low, high, st


def test_fix_box_shows_when_no_part_is_marked_body():
    """A Tripo multi-part model whose parts were never marked body or prop (the director's bull:
    tripo_node_* parts): the box 'Fix part of the new mesh' still shows, on the largest new mesh,
    while another object is active."""
    F = importlib.import_module("forge_send")
    F.register()
    try:
        from forge_send import fix_ui
        low, high, st = _fix_scene()
        del low["forge_kind"], high["forge_kind"]
        bpy.context.view_layer.objects.active = high
        assert fix_ui.the_low(bpy.context) is low
        rows = fix_ui.rows_for_test(st, bpy.context)
        assert "Select the area" in rows and "Follow crease" in rows, rows
    finally:
        F.unregister()


def test_fix_box_in_edit_mode():
    """The Step 4 box 'Fix part of the new mesh', clicked through headless (design 11, F3): the
    operator is UNDO only with a hidden tool property; Select the area puts the new mesh in Edit
    Mode; Auto fix on the spot's faces writes the fix in Edit Mode (one undo copy, a log entry,
    rows of at most 44 characters); Show before toggles the orange wire; Undo last fix puts the
    mesh back bit for bit; Find problems runs as the Step runner's job and selects its worst
    spot; Next walks the list; Keep as is keeps the selection, Auto fix leaves it alone and a
    manual tool asks first; Undo all fixes is Step 4's result again. The panel draws all along
    without reading the mesh. Approve: a face deleted by hand blocks it with the open edges
    counted again; after Undo all fixes it goes through."""
    from unittest import mock

    import bmesh
    import numpy as np
    sys.path.insert(0, str(ROOT / "tests"))
    import test_fixkit as TF

    F = importlib.import_module("forge_send")
    F.register()
    try:
        from forge_bpy import fixkit as K
        from forge_send import fix_ui
        from forge_send import steps as S
        assert fix_ui.FORGE_OT_fix.bl_options == {"UNDO"}
        props = bpy.ops.forge.fix.get_rna_type().properties["tool"]
        assert props.is_hidden and props.is_skip_save
        low, high, st = _fix_scene()
        assert K.base_mesh(low) is not None                  # (taken when Step 4 is done)
        AT = (-0.35, -0.85, 0.35)
        TF.inject(low, "dent", AT)

        def draw():
            with mock.patch.object(K, "Geo", side_effect=AssertionError("the panel read the mesh")), \
                    mock.patch.object(K, "_Written", side_effect=AssertionError("the panel read the mesh")):
                F.stages_ui.FORGE_PT_stages.draw(mock.MagicMock(), bpy.context)
            rows = fix_ui.rows_for_test(st, bpy.context)
            assert all(len(r) <= 44 for r in rows), [r for r in rows if len(r) > 44]
        S.C().select_only(low)
        draw()
        assert bpy.ops.forge.fix(tool="select") == {"FINISHED"} and low.mode == "EDIT"
        bm = bmesh.from_edit_mesh(low.data)
        geo = K.Geo(bm)
        tg = K.Target.for_low(low, high)
        TF._select(low, TF._findings_faces(geo, TF._nearest_face(geo, AT), tg))
        h0 = K.bm_hash(bmesh.from_edit_mesh(low.data))
        assert bpy.ops.forge.fix(tool="auto") == {"FINISHED"}, st.error
        s = fix_ui.STATE["Body"]
        assert low.mode == "EDIT" and "fixed a dent" in s["rows"][0].lower(), s["rows"]
        assert K.bm_hash(bmesh.from_edit_mesh(low.data)) != h0 and K.undo_count(low) == 1 and fix_ui.fix_count(low) == 1
        log = json.loads(low[fix_ui.LOG_PROP])
        assert log[0]["tool"] == "auto" and log[0]["fp_before"] == h0
        draw()
        assert bpy.ops.forge.fix(tool="show_before") == {"FINISHED"} and bpy.data.objects.get(fix_ui.BEFORE)
        o = bpy.data.objects[fix_ui.BEFORE]
        assert o.display_type == "WIRE" and o.show_in_front and o.hide_select and len(o.data.polygons)
        draw()
        assert bpy.ops.forge.fix(tool="undo_last") == {"FINISHED"} and low.mode == "EDIT"
        assert K.bm_hash(bmesh.from_edit_mesh(low.data)) == h0 and fix_ui.fix_count(low) == 0
        assert bpy.data.objects.get(fix_ui.BEFORE) is None
        # Find problems: the Step runner's job (driven at once headless), its worst spot selected
        assert bpy.ops.forge.fix(tool="find") == {"FINISHED"}, st.error
        rep = s["report"]
        assert rep.spots and "dent" in rep.spots[0].counts and s["index"] == 0, (rep.rows, s)
        assert all(len(r) <= 44 for r in rep.rows) and rep.rows[0].startswith("1 spot found")
        sel = [f.index for f in bmesh.from_edit_mesh(low.data).faces if f.select]
        assert sel == sorted(rep.spots[0].faces)
        assert bpy.ops.forge.fix(tool="next") == {"FINISHED"} and s["index"] == 0      # (one spot: it wraps)
        draw()
        # Keep as is, then Auto fix leaves the kept faces, a manual tool asks first
        assert bpy.ops.forge.fix(tool="keep") == {"FINISHED"} and s["kept_rows"], s
        h1 = K.bm_hash(bmesh.from_edit_mesh(low.data))
        assert bpy.ops.forge.fix(tool="auto") == {"FINISHED"}
        assert K.bm_hash(bmesh.from_edit_mesh(low.data)) == h1 and "kept" in " ".join(s["rows"]), s["rows"]
        assert bpy.ops.forge.fix(tool="smooth") == {"FINISHED"} and s["question"], s
        draw()
        assert bpy.ops.forge.fix(tool="leave_kept") == {"FINISHED"} and not s["question"]
        assert K.bm_hash(bmesh.from_edit_mesh(low.data)) == h1
        # a face deleted by hand blocks Approve, the counts refreshed
        bm = bmesh.from_edit_mesh(low.data)
        bm.faces.ensure_lookup_table()
        bmesh.ops.delete(bm, geom=[bm.faces[5]], context="FACES_ONLY")
        bmesh.update_edit_mesh(low.data)
        try:
            bpy.ops.forge.step(action="retopo_approve")
        except RuntimeError:
            pass                                              # (the operator reports the error)
        assert st.retopo == "review" and "4 open edges since your edits" in st.error, st.error
        r = json.loads(st.retopo_rep)["parts"]["Body"]
        assert r["now"]["open_edges"] == 4 and r["open_edges"] == 0     # (Step 4's own count is kept)
        assert s["block"] and all(len(r) <= 44 for r in s["block"])
        draw()
        TF._edit(low)
        assert bpy.ops.forge.fix(tool="undo_all") == {"FINISHED"}
        assert K.mesh_hash(low) == K.bm_hash(_base_bm(K.base_mesh(low)))
        assert bpy.ops.forge.step(action="retopo_approve") == {"FINISHED"} and st.retopo == "approved"
        assert st.error == "" and np.isfinite(len(low.data.polygons))
    finally:
        F.unregister()


def test_approve_blocks_every_press_and_rows_follow_undo():
    """Design 4.8: Approve compares every press with Step 4's own counts, so a hole or a doubled
    face made since the run blocks it each time it is pressed, until it is gone - a re-check
    never moves the yardstick. The Step 4 rows show the counts measured again; Undo all fixes
    measures again, and once the mesh is Step 4's own the rows say it is clean, the block is gone
    and Approve goes through."""
    import bmesh
    sys.path.insert(0, str(ROOT / "tests"))
    import test_fixkit as TF

    F = importlib.import_module("forge_send")
    F.register()
    try:
        from forge_bpy import rescue
        from forge_send import fix_ui
        from forge_send import stages_late as L
        from forge_send import steps as S

        def approve():
            try:
                return bpy.ops.forge.step(action="retopo_approve")
            except RuntimeError:
                return {"CANCELLED"}                         # (the operator reports the error)

        def not_clean(st):
            return [str(x) for x in L._retopo_rows(json.loads(st.retopo_rep)) if "not clean" in str(x)]

        for case in ("delete", "duplicate", "object mode"):
            bpy.ops.wm.read_homefile(use_empty=True)
            low, high, st = _fix_scene()
            S.C().select_only(low)
            if case == "object mode":                          # (no fix logged: the fingerprint differs)
                bm = bmesh.new()
                bm.from_mesh(low.data)
                bm.faces.ensure_lookup_table()
                bmesh.ops.delete(bm, geom=[bm.faces[5]], context="FACES_ONLY")
                bm.to_mesh(low.data)
                bm.free()
            else:
                assert bpy.ops.forge.fix(tool="select") == {"FINISHED"}
                bm = bmesh.from_edit_mesh(low.data)
                bm.faces.ensure_lookup_table()
                if case == "delete":
                    bmesh.ops.delete(bm, geom=[bm.faces[5]], context="FACES_ONLY")
                else:
                    bmesh.ops.duplicate(bm, geom=[bm.faces[5]])
                bmesh.update_edit_mesh(low.data)
            assert not not_clean(st)
            for press in range(3):
                assert approve() == {"CANCELLED"}, (case, press)
                assert st.retopo == "review" and "4 open edges since your edits" in st.error, (case, press, st.error)
                r = json.loads(st.retopo_rep)["parts"]["Body"]
                assert r["open_edges"] == 0 and r["stacked"] == 0 and r["now"]["open_edges"] == 4, (case, r)
                assert not_clean(st) and "4 open" in not_clean(st)[0], not_clean(st)
            if case == "duplicate":
                assert r["now"]["stacked"] > 0 and "doubled" in st.error
            TF._edit(low)
            assert bpy.ops.forge.fix(tool="undo_all") == {"FINISHED"}
            importlib.import_module("forge_bpy.fixkit").sync(low)
            assert int(rescue.mesh_defects(low.data)[0]) == 0
            assert not not_clean(st), not_clean(st)
            assert "now" not in json.loads(st.retopo_rep)["parts"]["Body"]
            s = fix_ui.state("Body")
            assert not s["block"] and st.error == "", (s["block"], st.error)
            assert approve() == {"FINISHED"} and st.retopo == "approved", case
    finally:
        F.unregister()


def _base_bm(me):
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(me)
    return bm


def test_fix_box_both_sides_only_on_a_mirrored_body_and_find_stops():
    """The Both sides checkbox shows only when Step 4 mirrored the part (from the report: the
    panel reads no mesh); Find problems' job stops on Stop and leaves the mesh as it was."""
    from unittest import mock

    F = importlib.import_module("forge_send")
    F.register()
    try:
        from forge_bpy import fixkit as K
        from forge_send import fix_ui
        from forge_send import stages_late as L
        low, high, st = _fix_scene()
        assert not fix_ui._mirrored(st, low)
        rep = json.loads(st.retopo_rep)
        rep["parts"]["Body"]["fit_target"] = {"mirror": "left", "x0": 0.0, "side": "left"}
        st.retopo_rep = json.dumps(rep)
        assert fix_ui._mirrored(st, low)
        layout = mock.MagicMock()
        F.stages_ui.FORGE_PT_stages.draw(mock.MagicMock(layout=layout), bpy.context)
        h0 = K.mesh_hash(low)
        # Stop: the job is stopped after its first step (in Blender a timer drives it)
        target = fix_ui._target(st, low)
        gen = fix_ui._find_job(low, target, None, "Body")
        L._JOB.update({"gen": gen, "on_done": lambda *a: None, "label": fix_ui.FIND_JOB, "started": 0})
        next(gen)
        assert bpy.ops.forge.stop_job() == {"FINISHED"} and not L.job_running()
        assert K.mesh_hash(low) == h0 and "Stopped" in st.error
    finally:
        F.unregister()


class _Layout:
    """A layout that records what draw() puts in it: each operator button with its text, tool and
    whether it can be pressed (every enclosing row enabled)."""

    def __init__(self, parent=None):
        self.enabled = True
        self.scale_y = 1.0
        self.parent = parent
        self.buttons = parent.buttons if parent is not None else []
        self.labels = parent.labels if parent is not None else []

    def _on(self):
        return self.enabled and (self.parent is None or self.parent._on())

    def row(self, align=False):
        return _Layout(self)

    column = box = row

    def label(self, text="", icon=""):
        self.labels.append(text)

    def prop(self, *a, **k):
        pass

    def operator(self, op, text="", icon="", depress=False):
        from types import SimpleNamespace
        props = SimpleNamespace(tool="", kept="", action="")
        self.buttons.append((text, props, self))
        return props

    def pressable(self, text):
        return [b._on() for t, _p, b in self.buttons if t == text]


def test_follow_crease_in_the_fix_box():
    """Follow crease in the Step 4 box (design 6.3, 11): greyed outside Edit Mode (and refused
    there); with two points selected it finds the crease on the original and shows it as a wire
    line in front of the new mesh, with its rows and [Use it] - nothing changed yet; [Use it]
    writes the fix (one undo copy, a log entry, the row says how much of the crease is followed)
    and removes the line; Undo last fix puts the mesh back bit for bit. Every row fits 44
    characters, the painted-red advice too."""
    import bmesh
    import numpy as np
    sys.path.insert(0, str(ROOT / "tests"))
    import bodies

    F = importlib.import_module("forge_send")
    F.register()
    try:
        from forge_bpy import density
        from forge_bpy import fixkit as K
        from forge_send import fix_ui
        from forge_send import steps as S
        low, high = bodies.crease_corner()
        low["forge_kind"] = high["forge_kind"] = "body"
        col = bpy.data.collections.new("Forge Parts")
        bpy.context.scene.collection.children.link(col)
        col.objects.link(high)
        st = bpy.context.scene.forge_stage
        st.repair, st.retopo = "approved", "review"
        st.retopo_rep = json.dumps({"parts": {"Body": {
            "tris_after": 800, "open_edges": 0, "bad_edges": 0, "loose": 0, "stacked": 0,
            "fit_target": {"mirror": "", "x0": 0.0, "side": ""}, "low_fp": density.low_fp(low.data)}}})
        importlib.import_module("forge_send.stages_late")._fix_bases()
        S.C().select_only(low)

        def draw():
            lay = _Layout()
            fix_ui.draw(lay, st, bpy.context)
            rows = fix_ui.rows_for_test(st, bpy.context)
            assert all(len(r) <= 44 for r in rows), [r for r in rows if len(r) > 44]
            return lay
        lay = draw()
        assert lay.pressable("Follow crease") == [False]
        try:
            out = bpy.ops.forge.fix(tool="crease")
        except RuntimeError:
            out = {"CANCELLED"}
        assert out == {"CANCELLED"}
        assert bpy.ops.forge.fix(tool="select") == {"FINISHED"} and low.mode == "EDIT"
        assert draw().pressable("Follow crease") == [True]
        bm = bmesh.from_edit_mesh(low.data)
        bm.verts.ensure_lookup_table()
        co = np.array([v.co[:] for v in bm.verts])
        ends = [int(np.argmin(np.linalg.norm(co[:, :2] - np.array(p), axis=1))) for p in ((0.2, -0.1), (-0.1, 0.2))]
        for f in bm.faces:
            f.select_set(False)
        bm.select_mode = {"VERT"}
        for v in bm.verts:
            v.select_set(v.index in ends)
        bmesh.update_edit_mesh(low.data)
        h0 = K.bm_hash(bmesh.from_edit_mesh(low.data))
        assert bpy.ops.forge.fix(tool="crease") == {"FINISHED"}, st.error
        s = fix_ui.STATE["Body"]
        assert s["crease"] and s["crease"]["line"] is not None and s["crease"]["rows"][0].startswith("Crease found:")
        o = bpy.data.objects.get(fix_ui.CREASE)
        assert o is not None and o.type == "CURVE" and o.show_in_front and o.hide_select
        assert K.bm_hash(bmesh.from_edit_mesh(low.data)) == h0 and fix_ui.fix_count(low) == 0   # (nothing yet)
        lay = draw()
        assert lay.pressable("Use it") == [True] and not lay.pressable("Use the other line")
        assert bpy.ops.forge.fix(tool="crease_use") == {"FINISHED"}, st.error
        assert K.bm_hash(bmesh.from_edit_mesh(low.data)) != h0 and K.undo_count(low) == 1 and fix_ui.fix_count(low) == 1
        assert "crease followed" in s["rows"][0].lower(), s["rows"]
        assert json.loads(low[fix_ui.LOG_PROP])[-1]["tool"] == "crease"
        assert bpy.data.objects.get(fix_ui.CREASE) is None and not s["crease"]
        s["advice"] = list(K.RED_ADVICE)
        draw()
        assert bpy.ops.forge.fix(tool="undo_last") == {"FINISHED"}
        assert K.bm_hash(bmesh.from_edit_mesh(low.data)) == h0 and fix_ui.fix_count(low) == 0
        bpy.ops.object.mode_set(mode="OBJECT")
    finally:
        F.unregister()
