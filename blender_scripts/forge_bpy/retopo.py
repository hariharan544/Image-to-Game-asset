"""Stage: retopology - rebuild every low part to a clean mesh inside the triangle budget.

Methods (chosen by the guide, changed by the supervisor on retry):
  quadremesher      Exoside Quad Remesher (paid add-on; best edge flow). Needs a windowed
                    Blender with user add-ons; the orchestrator arranges that. Falls back
                    to QuadriFlow per part when the add-on is missing, fails or times out.
  quadriflow        Blender's built-in quad remesher (needs a manifold mesh)
  voxel_quadriflow  voxel remesh first to force a manifold, then QuadriFlow
  decimate          collapse decimation - always works, triangles not quads
The chain falls through to the next method when one fails.
"""

from __future__ import annotations

import time

import bmesh
import bpy

from . import common as C

CHAIN = {
    "quadremesher": ["quadriflow", "voxel_quadriflow", "decimate"],   # fallback after QR
    "quadriflow": ["quadriflow", "voxel_quadriflow", "decimate"],
    "voxel_quadriflow": ["voxel_quadriflow", "decimate"],
    "decimate": ["decimate"],
}


def _surface_area(obj) -> float:
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    area = sum(f.calc_area() for f in bm.faces)
    bm.free()
    return area


def _replace_mesh(obj, src_mesh) -> None:
    old = obj.data
    obj.data = src_mesh
    if old.users == 0:
        bpy.data.meshes.remove(old)


def _quadriflow(obj, target_tris: int, opts: dict) -> bool:
    C.select_only(obj)
    try:
        res = bpy.ops.object.quadriflow_remesh(
            mode="FACES",
            target_faces=max(int(target_tris / 2), 50),   # quads -> 2 tris each
            use_mesh_symmetry=bool(obj.get("forge_symmetry_x", opts.get("symmetry_x", False))),
            use_preserve_sharp=bool(opts.get("preserve_hard_edges", True)),
            use_preserve_boundary=True,
            preserve_attributes=False,
            smooth_normals=False,
            seed=int(opts.get("seed", 0)),
        )
    except RuntimeError:
        return False
    return "FINISHED" in res and len(obj.data.polygons) > 0


def _voxel(obj, target_tris: int) -> None:
    area = max(_surface_area(obj), 1e-9)
    # pick a voxel size giving ~4x the target face count before QuadriFlow reduces it
    voxel = (area / max(target_tris * 4, 100)) ** 0.5
    mod = obj.modifiers.new("forge_voxel", "REMESH")
    mod.mode = "VOXEL"
    mod.voxel_size = voxel
    mod.adaptivity = 0.0
    C.apply_modifier(obj, mod.name)


def _decimate(obj, target_tris: int) -> bool:
    current = C.tri_count(obj)
    if current <= target_tris:
        return True
    mod = obj.modifiers.new("forge_decimate", "DECIMATE")
    mod.decimate_type = "COLLAPSE"
    mod.ratio = max(target_tris / current, 0.001)
    mod.use_collapse_triangulate = True
    if obj.get("forge_symmetry_x"):
        # a mirrored body stays mirrored (its middle is x = 0 while Step 4 works on it)
        mod.use_symmetry = True
        mod.symmetry_axis = "X"
    C.apply_modifier(obj, mod.name)
    return True


def _retopo_part(obj, target_tris: int, method: str, opts: dict) -> str:
    backup = obj.data.copy()
    for step in CHAIN.get(method, CHAIN["quadriflow"]):
        # each attempt starts from the cleaned AI mesh
        _replace_mesh(obj, backup.copy())
        try:
            if step == "quadriflow" and _quadriflow(obj, target_tris, opts):
                break
            if step == "voxel_quadriflow":
                _voxel(obj, target_tris)
                if _quadriflow(obj, target_tris, opts):
                    break
            if step == "decimate" and _decimate(obj, target_tris):
                break
        except RuntimeError:
            continue
    else:
        step = "failed"
    bpy.data.meshes.remove(backup)
    # remeshing drops vertex groups / UVs; stale modifiers stay (armature) on purpose
    obj.vertex_groups.clear()
    return step


def _targets(args: dict):
    """The new meshes to make now, and each one's triangle budget. Redoing only some parts
    gives each the SAME share of the whole budget it gets in a full run (shares from the
    original parts' areas), so redoing the props never takes triangles from the body."""
    lows = C.meshes_with_role("low")
    total = int(args["target_tris"])
    scale = float(args.get("budget_scale", 1.0))
    min_part = int(args.get("min_tris_per_part", 150))
    only = set(args.get("only") or [])
    if not only:
        return lows, _part_budgets(lows, total, scale, min_part)
    from .rescue import area
    highs = {o.get(C.PART_PROP): o for o in C.meshes_with_role("high")}
    areas = {k: area(h.data) for k, h in highs.items()}
    tot = sum(areas.values()) or 1.0
    todo = [o for o in lows if o.get(C.PART_PROP) in only]
    budgets = {o.name: max(int(total * scale * areas.get(o.get(C.PART_PROP), 0.0) / tot), min_part) for o in todo}
    return todo, budgets


def _part_budgets(lows, total_budget: int, budget_scale: float, min_part: int) -> dict:
    areas = {o.name: _surface_area(o) for o in lows}
    total_area = sum(areas.values()) or 1.0
    return {o.name: max(int(total_budget * budget_scale * areas[o.name] / total_area), min_part) for o in lows}


ROUND_EDGES = 8          # a round part needs at least this many edges around to stay round
MIN_PIECE_QUADS = 64


def _plug_radius(plug) -> float:
    return float(plug[6]) if plug and len(plug) >= 7 else 0.0


def _piece_edge(edge: float, plug) -> float:
    """The quad size for a cut-off part: the body's quad size where it attaches, never so
    coarse that the part's round root gets fewer than ROUND_EDGES edges around."""
    import math
    r = _plug_radius(plug)
    return min(edge, 2 * math.pi * r / ROUND_EDGES) if r > 0 else edge


def _quads_for(area: float, edge: float) -> int:
    return max(MIN_PIECE_QUADS, int(area / max(edge, 1e-9) ** 2))


def _local_edge(me, plug) -> float | None:
    """Median length of the body's edges around a part's root (where it will sit). Looks
    wider when the neighbourhood is too small to measure."""
    import numpy as np
    r = _plug_radius(plug)
    if r <= 0 or not len(me.edges):
        return None
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    ev = np.empty(len(me.edges) * 2, np.int32)
    me.edges.foreach_get("vertices", ev)
    ev = ev.reshape(-1, 2)
    root = np.array(plug[:3], np.float32)
    d = np.linalg.norm((co[ev[:, 0]] + co[ev[:, 1]]) / 2 - root, axis=1)
    length = np.linalg.norm(co[ev[:, 0]] - co[ev[:, 1]], axis=1)
    for reach in (3.0, 6.0, 12.0):
        m = d < reach * r
        if m.sum() >= 12:
            return float(np.median(length[m]))
    return None


SIDES = ("left", "right")
OTHER = {"left": "right", "right": "left"}


def _said_parts(names) -> str:
    """Plan names of parts in plain words ('extra_l' -> 'the left extra part')."""
    from .appendages import plain_name
    return ", ".join("the " + plain_name(n) for n in names if n) or "a one-sided part"


# one side only: a pad, a pouch, a loose piece beside the body, or a piece grown out of the middle
# lying on one half (a ponytail, a tail resting against a leg; one across the middle is not a bump)
BUMP_CLASSES = ("add-on", "loose", "off-centre")
IN_PART = 0.5                        # an island mostly on a planned part is that part (cut, joined back)


def one_sided_bumps(me, budget: int | None = None, ids=None, isl=None) -> dict:
    """The uncut one-sided bumps that mirroring from each side would copy onto the other:
    {'left': [island...], 'right': [island...]}. symmetry.islands that matter at this budget
    (significant), of one side only (BUMP_CLASSES, lying on one half) and sticking out past the
    other side - the
    bare place facing a bump sinks in and is never one. An island lying mostly on a planned
    part (ids > 0) is that part: it is cut off and joined back, never copied. Mirroring from a
    side copies its bumps (the fit to the original does not take a copy back off); a bump on
    the dropped side comes back with the fit."""
    import numpy as np
    from . import symmetry
    out = {"left": [], "right": []}
    for isl in (symmetry.islands(me, budget=budget) if isl is None else isl):
        if not (isl["significant"] and isl["cls"] in BUMP_CLASSES and isl.get("sticks_out")):
            continue
        if ids is not None and len(ids) == len(me.vertices) and \
                float((np.asarray(ids)[isl["verts"]] > 0).mean()) > IN_PART:
            continue
        s = {"+X": "left", "-X": "right"}.get(isl["side"])
        if s:
            out[s].append(isl)
    return out


# The body itself, its one-sided parts taken off, is mirrored unless it is not symmetric in shape
# or pose: where the two sides differ beyond the body's own noise (symmetry.islands, significant
# at the budget) as a pair in another pose ('posed'), a pair of another shape ('differ') or a
# middle that is not its own mirror image ('off-centre': a turned head) - over this share of its
# surface. Measured on the test zoo: one raised arm differs over 9% of the surface on each side;
# a symmetric body with an AI mesh's noise and skew shows no such island at all (2% is the
# acceptance line the zoo's +ain bodies are read at). One-sided parts and bumps are not counted:
# they are cut off and joined back (their islands lie on them).
ASYM_CLASSES = ("posed", "differ", "off-centre")
ASYM_SHARE = 0.02
# A pair of another shape ('differ': a full horn and a stub) is no pose: each twin is a one-sided
# part of its own, whatever its share of the body - mirrored, one would be copied over the other
# (measured: the stub side stood 12.8 quad edges off its original). Both are taken off and rebuilt
# from the original (mirror_plan) where the limb guard lets a rebuild take them; one it does not
# (a tentacle on the ground) keeps the body unmirrored whatever its size (body_asymmetry)
TWIN_CLASSES = ("differ",)


def body_asymmetry(me, parts=None, budget: int | None = None, isl=None) -> dict:
    """How far the body itself is from symmetric, its one-sided parts (`parts`: a bool per
    vertex) taken off: {'share': the share of its surface in islands of ASYM_CLASSES that do not
    lie mostly (IN_PART) on a part, 'where': the largest one's place in plain words, 'what':
    its class, 'symmetric': share <= ASYM_SHARE and no pair of another shape (TWIN_CLASSES)
    left on it}. Unread (no mirror plane, an error) is not symmetric."""
    import numpy as np
    from . import symmetry
    out = {"share": 0.0, "where": "", "what": "", "symmetric": True}
    try:
        isl = symmetry.islands(me, budget=budget) if isl is None else isl
    except Exception as exc:                            # noqa: BLE001 - unread is not symmetric
        print(f"[forge] body symmetry not read: {exc}")
        return {"share": 1.0, "where": "", "what": "unread", "symmetric": False}
    fa = np.empty(len(me.polygons), np.float64)
    me.polygons.foreach_get("area", fa)
    total = float(fa.sum()) or 1.0
    on = np.asarray(parts, bool) if parts is not None and len(parts) == len(me.vertices) else None
    big = None
    twin = None
    for i in isl:
        if not i["significant"] or i["cls"] not in ASYM_CLASSES:
            continue
        if on is not None and float(on[i["verts"]].mean()) > IN_PART:
            continue
        out["share"] += float(i["area"]) / total
        if big is None or i["area"] > big["area"]:
            big = i
        if i["cls"] in TWIN_CLASSES and (twin is None or i["area"] > twin["area"]):
            twin = i
    out["share"] = round(out["share"], 4)
    out["symmetric"] = out["share"] <= ASYM_SHARE and twin is None
    if out["share"] <= ASYM_SHARE and twin is not None:
        big = twin                          # (what keeps it unmirrored: the pair left on it)
    if big is not None:
        out["where"], out["what"] = str(big.get("words", "")), str(big["cls"])
    return out


ASYM_WORDS = {"posed": "a pose differs", "differ": "a shape differs", "off-centre": "the middle is turned"}


def asym_reason(a: dict) -> str:
    """What differs from side to side and where, in plain words ('a pose differs (upper body)')."""
    what = ASYM_WORDS.get(a.get("what", ""), "its sides differ")
    where = str(a.get("where", "")).split(",")[0].strip()
    return what + (f" ({where})" if where else "")


def not_symmetric_words(a: dict) -> str:
    """The plan's and the run's reason for leaving a body unmirrored, in plain words."""
    return f"not symmetric: {asym_reason(a)}"


def mirror_plan(me, parts, budget: int | None = None, take=None) -> tuple:
    """What a mirror needs beyond the parts found (`parts`: a bool per vertex), from one read
    of the body's symmetry: ([(mask, name)]: each raised one-sided bump not on a part
    (one_sided_bumps, either half), grown one ring so its cut lies on the skin round it - cut
    out before the mirror and rebuilt from the original after it, as a part with no clean cut;
    the body's own asymmetry (body_asymmetry), every part and bump off). A flat one-sided
    detail (a scar, a painted mark) is no bump: the fit and the bake from the unmirrored
    original keep it. take(mask): the region a rebuild may take of a bump, or None (the limb
    guard's word, in the plan); a bump not taken stays with the body and is measured with it."""
    import numpy as np
    from . import symmetry
    from . import density as _dens
    n = len(me.vertices)
    on = np.zeros(n, bool) if parts is None or len(parts) != n else np.asarray(parts, bool).copy()
    try:
        isl = symmetry.islands(me, budget=budget)
    except Exception as exc:                            # noqa: BLE001 - unread is not symmetric
        print(f"[forge] body symmetry not read: {exc}")
        return [], {"share": 1.0, "where": "", "what": "unread", "symmetric": False}
    bumps = []
    sides = one_sided_bumps(me, budget, ids=on.astype(np.int32), isl=isl)
    for s in SIDES:
        for b in sorted(sides[s], key=lambda i: int(np.min(i["verts"]))):
            m = np.zeros(n, bool)
            m[np.asarray(b["verts"], np.int64)] = True
            m = _dens._dilate(m, me, 1) & ~on
            if m.any() and take is not None:
                m = take(m)
            if m is not None and m.any():
                bumps.append((m, f"bump on the {s}"))
                on |= m
    # each twin of a pair of another shape (TWIN_CLASSES: a horn and a stub), on either half: a
    # one-sided part of its own, taken off and rebuilt from the original like a bump (one the
    # guard does not let go stays on the body, which body_asymmetry then keeps unmirrored)
    pairs = [i for i in isl if i["significant"] and i["cls"] in TWIN_CLASSES
             and float(on[np.asarray(i["verts"], np.int64)].mean()) <= IN_PART]
    for i in sorted(pairs, key=lambda i: int(np.min(i["verts"]))):
        m = np.zeros(n, bool)
        m[np.asarray(i["verts"], np.int64)] = True
        m = _dens._dilate(m, me, 1) & ~on
        if m.any() and take is not None:
            m = take(m)
        if m is not None and m.any():
            s = {"+X": "left", "-X": "right"}.get(i["side"], "middle")
            bumps.append((m, f"twin on the {s}"))
            on |= m
    return bumps, body_asymmetry(me, on, budget, isl=isl)


def _vertex_area(me):
    """Each vertex's share of the surface (its share of each face round it)."""
    import numpy as np
    fa = np.empty(len(me.polygons), np.float64)
    me.polygons.foreach_get("area", fa)
    lt = np.empty(len(me.polygons), np.int64)
    me.polygons.foreach_get("loop_total", lt)
    lv = np.empty(len(me.loops), np.int64)
    me.loops.foreach_get("vertex_index", lv)
    return np.bincount(lv, weights=np.repeat(fa / np.maximum(lt, 1), lt), minlength=len(me.vertices))


def surface_noise(me, skip=None) -> dict:
    """Each half's surface noise: every point's distance to a smoothed copy of the surface (two
    rounds of neighbour averaging), over the median edge, area-weighted, on each half away from
    the middle band (two median edges, across the body's own mirror plane) and off `skip` (a
    bool per vertex: the parts, cut off before the mirror). {'left': n, 'right': n}."""
    import numpy as np
    from . import density as _dens
    co, _nrm, ev = _dens._arrays(me)
    n = len(co)
    if n == 0 or not len(ev):
        return {"left": 0.0, "right": 0.0}
    sm = np.stack([_dens._smooth(co[:, k], ev, n, 2) for k in range(3)], axis=1)
    edge = float(np.median(np.linalg.norm(co[ev[:, 0]] - co[ev[:, 1]], axis=1))) or 1.0
    d = np.linalg.norm(co - sm, axis=1) / edge
    w = _vertex_area(me)
    x = co[:, 0] - (_dens.mirror_plane(me) if _dens.straddles_middle(me) else 0.0)
    use = np.ones(n, bool) if skip is None else ~_dens._dilate(np.asarray(skip, bool), me, 2)
    out = {}
    for s, m in (("left", x > 2 * edge), ("right", x < -2 * edge)):
        m = m & use
        out[s] = float((d[m] * w[m]).sum() / max(float(w[m].sum()), 1e-300)) if m.any() else 0.0
    return out


NOISE_TIE = 0.02          # halves whose noise differs by less than this share are alike


def best_side(me, budget: int | None = None) -> tuple:
    """Symmetry 'Best': (side, why in plain words). Every one-sided part is cut off before the
    mirror and joined back after it (its root patched), so what a mirror copies is the bare
    body: the cleaner half is copied - the one with less surface noise (surface_noise, off the
    planned parts). Halves alike within NOISE_TIE: the left (a fixed choice)."""
    import numpy as np
    from . import density as _dens
    skip = np.zeros(len(me.vertices), bool)
    for ids in (_dens.read_split(me), _dens.read_rebuild(me)):
        if ids is not None:
            skip |= ids > 0
    nz = surface_noise(me, skip)
    hi = max(nz.values())
    if hi <= 0 or (hi - min(nz.values())) / hi < NOISE_TIE:
        return "left", "both halves alike"
    s = "left" if nz["left"] < nz["right"] else "right"
    return s, f"{round(100 * (hi - nz[s]) / hi)}% less noise"


def _symmetric_part(me, ids, k: int) -> bool:
    """A part kept with the body (its cut refused) that is its own mirror image (a fin, a crest
    on the middle line): mirroring leaves it as it is. Tested on its own points, within about
    its own spacing."""
    import numpy as np
    from .parts import mirror_found
    if ids is None:
        return False
    m = np.asarray(ids) == k
    if m.sum() < 8:
        return False
    co = np.empty(len(me.vertices) * 3, np.float64)
    me.vertices.foreach_get("co", co)
    P = co.reshape(-1, 3)[m]
    ev = np.empty(len(me.edges) * 2, np.int64)
    me.edges.foreach_get("vertices", ev)
    ev = ev.reshape(-1, 2)
    inside = m[ev[:, 0]] & m[ev[:, 1]]
    cell = 2.0 * float(np.median(np.linalg.norm(co.reshape(-1, 3)[ev[inside, 0]] - co.reshape(-1, 3)[ev[inside, 1]],
                                                axis=1))) if inside.any() else 0.0
    return cell > 0 and float(np.mean(mirror_found(P, P, cell))) >= 0.95


def _split_ngons(obj) -> int:
    """Engines want tris and quads only; remeshers occasionally leave a few n-gons."""
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    ngons = [f for f in bm.faces if len(f.verts) > 4]
    if ngons:
        bmesh.ops.triangulate(bm, faces=ngons, quad_method="BEAUTY", ngon_method="BEAUTY")
        bm.to_mesh(obj.data)
        obj.data.update()
    bm.free()
    return len(ngons)


# What the new mesh keeps of what it inherited from the original (common.duplicate copies the
# high's mesh and every object property): only what the later steps and the fix tools read. The
# rest is the high's (the parts plan, the detail map, the strict face region, the cut records)
# and stays on the high, which never changes after Step 3; a copy on the low would go stale.
LOW_ATTRS = ("forge_fit_src", "forge_crease", "forge_made", "forge_fix", "forge_fix_keep")
LOW_MESH_PROPS = ()              # (forge_* mesh properties the low keeps: none)
HIGH_OBJECT_PROPS = ("forge_plan", "forge_fix_recipes", "forge_face_recipe", "forge_face_marks")


def _keep_low_data(obj) -> list:
    """Drop the high's leftovers from a new mesh: every forge_* attribute but LOW_ATTRS, the
    detail map, every forge_* mesh property but LOW_MESH_PROPS, and the high-only object
    properties. Geometry is not touched. Returns what was dropped."""
    from .density import QR_ATTR
    me = obj.data
    gone = []
    for a in [a for a in me.attributes if (a.name.startswith("forge_") and a.name not in LOW_ATTRS)
              or a.name == QR_ATTR]:
        gone.append(a.name)
        me.attributes.remove(me.attributes[gone[-1]])
    keys = list(me.keys())
    for k in [k for k in keys if k.startswith("forge_") and k not in LOW_MESH_PROPS]:
        gone.append(k)
        del me[k]
    for k in [k for k in HIGH_OBJECT_PROPS if k in obj]:
        gone.append(k)
        del obj[k]
    return gone


def _finish_part(obj, part_budget: int, used: str, before: int, report: dict, quad_method: bool,
                 joined: bool = False, mirrored: bool = False) -> None:
    _keep_low_data(obj)
    split = _split_ngons(obj)
    after = C.tri_count(obj)
    over = 0
    # never exceed budget: final safety decimate (QR re-runs smaller first, see _qr_part).
    # Not on a mesh that already holds parts remeshed on their own and joined to it: each
    # part was held to its own share, and a collapse here crumples the joints - reported.
    # Nor on a mirrored body fitted to its original and moved back from its mirror frame: it was
    # reduced while still mirrored (_qr_one_try), and a collapse now pairs no point with its
    # mirror image (the mirrored topology is lost) - reported
    if after > part_budget * 1.05:
        if joined or mirrored:
            over = after - part_budget
        else:
            _decimate(obj, part_budget)
            after = C.tri_count(obj)
            used += "+decimate"
    for p in obj.data.polygons:
        p.use_smooth = True
    report[obj.get(C.PART_PROP)] = {"budget": part_budget, "tris_before": before,
                                    "tris_after": after, "method": used, "ngons_split": split}
    if over:
        report[obj.get(C.PART_PROP)]["over_budget"] = int(over)
        if mirrored and not joined:
            report[obj.get(C.PART_PROP)]["over_keeps"] = "mirror"


def _lid_faces(capped):
    """Faces of a capped body that close a cut (every corner on the cut's ring or its fan:
    forge_rim, written by rescue.split_off): not part of the original."""
    import numpy as np
    a = capped.attributes.get("forge_rim")
    nf = len(capped.polygons)
    if a is None or a.domain != "POINT" or a.data_type != "INT" or not nf:
        return np.zeros(nf, bool)
    rim = np.zeros(len(capped.vertices), np.int32)
    a.data.foreach_get("value", rim)
    ls = np.empty(nf, np.int64)
    capped.polygons.foreach_get("loop_start", ls)
    lv = np.empty(len(capped.loops), np.int64)
    capped.loops.foreach_get("vertex_index", lv)
    return np.minimum.reduceat((rim[lv] > 0).astype(np.int8), ls) > 0


def _plug_faces(piece):
    """Faces of a cut-off piece that belong to its plug (a corner from forge_plug_first on: the
    plug reaches into the body, hidden; it is not part of the original)."""
    import numpy as np
    nf = len(piece.polygons)
    first = piece.get("forge_plug_first")
    if first is None or not nf:
        return np.zeros(nf, bool)
    ls = np.empty(nf, np.int64)
    piece.polygons.foreach_get("loop_start", ls)
    lv = np.empty(len(piece.loops), np.int64)
    piece.loops.foreach_get("vertex_index", lv)
    return np.maximum.reduceat((lv >= int(first)).astype(np.int8), ls) > 0


def _unfitted(me, surface, faces_off, tree=None) -> int:
    """forge_fit_src 0 on the points of `me` whose nearest point of the surface they were fitted
    to lies on one of its faces_off (a lid, a plug: not the original). Only the record changes."""
    import numpy as np
    from mathutils import Vector

    from . import density as _dens
    if not faces_off.any() or not len(me.vertices):
        return 0
    tree = tree or _dens.source_tree(surface)
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    fit = _dens.read_fit_src(me)
    n = 0
    for i, p in enumerate(co.reshape(-1, 3)):
        h = tree.find_nearest(Vector(p))
        if h[0] is not None and faces_off[h[2]]:
            fit[i] = _dens.FIT_NONE
            n += 1
    if n:
        _dens.write_fit_src(me, fit)
    return n


def _opts(args: dict) -> dict:
    return {"symmetry_x": args.get("symmetry_x", False),
            "preserve_hard_edges": args.get("preserve_hard_edges", True),
            "seed": args.get("seed", 0)}


def _shell_count(obj) -> int:
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.verts.ensure_lookup_table()
    seen, shells = set(), 0
    for v in bm.verts:
        if v.index in seen:
            continue
        shells += 1
        stack = [v]
        while stack:
            cur = stack.pop()
            if cur.index in seen:
                continue
            seen.add(cur.index)
            stack.extend(e.other_vert(cur) for e in cur.link_edges)
    bm.free()
    return shells


def _displace(obj, dist: float) -> None:
    mod = obj.modifiers.new("forge_offset", "DISPLACE")
    mod.direction = "NORMAL"
    mod.mid_level = 0.0
    mod.strength = dist
    C.select_only(obj)
    bpy.ops.object.modifier_move_to_index(modifier=mod.name, index=0)
    bpy.ops.object.modifier_apply(modifier=mod.name)


def _fuse(obj, voxel_rel: float, max_tris: int, close_rel: float = 0.006) -> dict:
    """Melt all shells of a part into ONE watertight surface (voxel remesh), like a sculptor's
    DynaMesh before ZRemesher. Closes the gaps between touching pieces, open paper-thin parts
    (hair spikes) and holes, and drops buried duplicate geometry. The original detail is not
    lost: it is baked back from the untouched high mesh."""
    shells_before = _shell_count(obj)
    size = max(obj.dimensions) or 1.0
    close = size * close_rel
    if close > 0:                     # morphological close: inflate so touching pieces overlap ...
        _displace(obj, close)
    mod = obj.modifiers.new("forge_fuse", "REMESH")
    mod.mode = "VOXEL"
    mod.voxel_size = max(size * voxel_rel, 1e-4)
    mod.adaptivity = 0.0
    mod.use_smooth_shade = True
    C.select_only(obj)
    bpy.ops.object.modifier_move_to_index(modifier=mod.name, index=0)
    bpy.ops.object.modifier_apply(modifier=mod.name)
    if close > 0:                     # ... and deflate back to the original size
        _displace(obj, -close)
    if C.tri_count(obj) > max_tris:                 # keep the remesher's input reasonable
        _decimate(obj, max_tris)
    return {"shells_before": shells_before, "shells_after": _shell_count(obj),
            "voxel_size_m": round(size * voxel_rel, 5), "gap_closed_m": round(close * 2, 5)}


def run(args: dict):
    """Returns the result dict, or a generator (Quad Remesher waits on its engine)."""
    fused = {}
    if args.get("fuse_shells"):
        skip = set(args.get("detachable_parts", []))      # props are often hard-surface: keep edges
        for obj in C.meshes_with_role("low"):
            if obj.get(C.PART_PROP) not in skip:
                fused[obj.get(C.PART_PROP)] = _fuse(obj, float(args.get("fuse_voxel_rel", 0.004)),
                                                    int(args.get("fuse_max_tris", 400000)),
                                                    float(args.get("fuse_close_rel", 0.006)))
    res = _dispatch(args)
    if not fused:
        return res
    if isinstance(res, dict):
        res["fused"] = fused
        return res

    def wrap():
        out = yield from res
        out["fused"] = fused
        return out
    return wrap()


def _dispatch(args: dict):
    method = args.get("method", "quadriflow")
    if method == "vehicle":
        return _run_vehicle(args)
    if method == "hardsurface":
        return _run_hardsurface(args)
    if method == "quadremesher":
        from .addon_trial import has_op
        if has_op("qremesher.remesh") and hasattr(bpy.context.scene, "qremesher"):
            return _run_qr(args)
    return _run_builtin(args)


def _bounds(me):
    import numpy as np
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    return (co.min(axis=0), co.max(axis=0)) if len(co) else None


def _same_place(src_me, new_me, tol: float = 0.2) -> bool:
    """The remeshed part still covers the original's box (within 20% of its size)."""
    import numpy as np
    a, b = _bounds(src_me), _bounds(new_me)
    if a is None or b is None:
        return False
    size = float(np.linalg.norm(a[1] - a[0])) or 1.0
    return float(np.abs(a[0] - b[0]).max()) < tol * size and float(np.abs(a[1] - b[1]).max()) < tol * size


def _run_builtin(args: dict) -> dict:
    method = args.get("method", "quadriflow")
    lows, budgets = _targets(args)
    report: dict = {}
    for obj in lows:
        before = C.tri_count(obj)
        if before <= budgets[obj.name] and not args.get("always_remesh", False):
            used = "kept (already within budget)"       # e.g. a low-poly prop
        else:
            keep = obj.data.copy()
            used = _retopo_part(obj, budgets[obj.name], method, _opts(args))
            if not _same_place(keep, obj.data):
                # the built-in remesher sometimes collapses thin boxes (measured: a sword came
                # back elsewhere, 91% bake misses): reduce the original instead
                _replace_mesh(obj, keep.copy())
                _decimate(obj, budgets[obj.name])
                used += ">broken>decimate"
            bpy.data.meshes.remove(keep)
        if method == "quadremesher":
            used = "quadremesher-unavailable>" + used
        from . import density as _dens
        _dens.write_fit_src(obj.data, _dens.FIT_WHOLE)   # (remeshed from the original as it is)
        _finish_part(obj, budgets[obj.name], used, before, report, True)
        r = report[obj.get(C.PART_PROP)]
        r["fit_target"] = {"mirror": "", "x0": 0.0, "side": str(args.get("symmetry", "auto"))}
        r["low_fp"] = _dens.low_fp(obj.data)
    return {"parts": report, "total_tris": sum(r["tris_after"] for r in report.values())}


def _run_hardsurface(args: dict):
    """Generator: a vehicle's new meshes rebuilt as one model by hardsurf (design 6.1): one
    target edge from the budget for all of them, each loose shell a piece down its own ladder.
    Returns the report: per part as the other methods, plus 'hardsurface' (rows, counts)."""
    import numpy as np

    from . import density as _dens
    from . import hardsurf as H
    from . import rescue
    lows, budgets = _targets(args)
    lows = sorted(lows, key=lambda o: o.name)
    total = int(sum(budgets[o.name] for o in lows))
    srcs = []
    for obj in lows:
        co, tr = H.read_arrays(obj.data)
        mw = np.array(obj.matrix_world, np.float64)
        pi = np.empty(len(obj.data.loop_triangles), np.int64)
        obj.data.loop_triangles.foreach_get("polygon_index", pi)
        mi = np.empty(len(obj.data.polygons), np.int64)
        obj.data.polygons.foreach_get("material_index", mi)
        srcs.append((co @ mw[:3, :3].T + mw[:3, 3], tr, mi[pi]))
    gen = H.model_steps(srcs, total, gets_in=bool(args.get("gets_in")))
    try:
        while True:
            try:
                STATUS["text"] = next(gen)
            except StopIteration as stop:
                M = stop.value
                break
            yield 0.01
    finally:
        gen.close()          # (Stop: the work ends at its next look; nothing was changed yet)
    STATUS["text"] = "Hard surface: writing the new meshes"
    report: dict = {}
    for i, obj in enumerate(lows):
        before = C.tri_count(obj)
        res = M.results[i] if M.results else None
        if res is not None:
            inv = np.linalg.inv(np.array(obj.matrix_world, np.float64))
            res.V = res.V @ inv[:3, :3].T + inv[:3, 3]
            H.write_mesh(obj.data, res)
        else:
            obj.data.clear_geometry()          # every face of it was inside, never seen
        _keep_low_data(obj)
        _dens.write_fit_src(obj.data, _dens.FIT_WHOLE)
        d = rescue.mesh_defects(obj.data)
        part = obj.get(C.PART_PROP)
        report[part] = {"budget": int(budgets[obj.name]), "tris_before": before, "tris_after": C.tri_count(obj),
                        "method": "hardsurface", "open_edges": int(d[0]), "bad_edges": int(d[1]),
                        "loose": int(d[2]), "low_fp": _dens.low_fp(obj.data),
                        "fit_target": {"mirror": "", "x0": 0.0, "side": "none"}}
    hs = {"rows": M.rows(), "pieces": len(M.pieces), "chips": M.chips, "removed": M.removed,
          "inside": M.inside, "merged": M.merged, "edge": M.edge, "tris": M.tris, "budget": M.budget,
          "gets_in": M.gets_in, "gates": M.gates, "times": {k: round(v, 2) for k, v in M.times.items()},
          "rungs": {p.where + f" #{j}": p.out.rung for j, p in enumerate(M.pieces)}}
    return {"parts": report, "total_tris": sum(r["tris_after"] for r in report.values()), "hardsurface": hs}


def _sources(lows) -> list:
    """(world points, triangles, material per triangle) of each mesh, for hardsurf / vehicle."""
    import numpy as np

    from . import hardsurf as H
    srcs = []
    for obj in lows:
        co, tr = H.read_arrays(obj.data)
        mw = np.array(obj.matrix_world, np.float64)
        pi = np.empty(len(obj.data.loop_triangles), np.int64)
        obj.data.loop_triangles.foreach_get("polygon_index", pi)
        mi = np.empty(len(obj.data.polygons), np.int64)
        obj.data.polygons.foreach_get("material_index", mi)
        srcs.append((co @ mw[:3, :3].T + mw[:3, 3], tr, mi[pi]))
    return srcs


def _wheel_object(body, piece):
    """A wheel's own object next to the body's new mesh: named plainly ('front left wheel'), its
    origin at the wheel's middle, its X axis the spin axis (across the car), Z up; the body's
    materials; baked (Steps 6, 7) from the body's original (forge_high_part)."""
    import numpy as np
    from mathutils import Matrix

    from . import hardsurf as H
    x = np.asarray(piece.axis, np.float64)
    z = np.array((0.0, 0.0, 1.0))
    y = np.cross(z, x)
    R = np.stack([x, y, z], 1)                       # columns: the object's axes in the world
    me = bpy.data.meshes.new(piece.name)
    for m in body.data.materials:
        me.materials.append(m)
    ob = bpy.data.objects.new(piece.name, me)
    (body.users_collection[0] if body.users_collection else bpy.context.scene.collection).objects.link(ob)
    M = np.eye(4)
    M[:3, :3], M[:3, 3] = R, piece.pivot
    ob.matrix_world = Matrix(M.tolist())
    res = piece.result
    res.V = (res.V - piece.pivot) @ R                # world = R local + pivot
    H.write_mesh(me, res)
    ob[C.ROLE_PROP] = "low"
    ob[C.PART_PROP] = C.safe_name(piece.name)
    ob["forge_high_part"] = body.get(C.PART_PROP)
    for k in ("forge_kind", "forge_asymmetry"):
        if k in body:
            ob[k] = body[k]
    ob["forge_symmetry_x"] = False
    ob["forge_wheel_radius"] = float(piece.wheel.R * piece.scale)
    return ob


def _run_vehicle(args: dict):
    """Generator: a vehicle's Step 4 (design 6.1, HS2): the whole car made again from its skin by
    vehicle.car_steps, one closed body and each wheel its own piece. The body (with the inside,
    when the player gets in) goes into the body part's new mesh (the largest when no part is the
    body); the other parts' new meshes go (their faces are in the body now: the body and the
    wheels name them in JOINED_PROP, so Steps 5 to 7 and the export never meet an empty mesh, and
    the bake reads every original); each wheel becomes an object of its own. A refused run
    writes nothing: every new mesh stays a copy of its original, and the rows say why.
    Returns the report: per part as the other methods (the joined parts listed in
    'hardsurface'.'joined'), plus 'hardsurface' (the rows)."""
    import numpy as np

    from . import density as _dens
    from . import hardsurf as H
    from . import rescue
    from . import vehicle as VH
    lows = sorted(C.meshes_with_role("low"), key=lambda o: o.name)
    total = int(args["target_tris"])
    befores = {o.name: C.tri_count(o) for o in lows}
    gen = VH.car_steps(_sources(lows), total, gets_in=bool(args.get("gets_in")))
    try:
        while True:
            try:
                STATUS["text"] = next(gen)
            except StopIteration as stop:
                car = stop.value
                break
            yield 0.01
    finally:
        gen.close()          # (Stop: the work ends at its next look; nothing was changed yet)
    report: dict = {}
    wrote = []
    joined = []
    if car.refused is None and lows:
        STATUS["text"] = "Vehicle: writing the new meshes"
        bodies = [o for o in lows if o.get("forge_kind") == "body"] or lows
        body = max(bodies, key=lambda o: (befores[o.name], o.name))
        keep = [p for p in car.pieces if p.wheel is None]
        res = H._assemble([p.result for p in keep]) if len(keep) > 1 else keep[0].result
        inv = np.linalg.inv(np.array(body.matrix_world, np.float64))
        res.V = res.V @ inv[:3, :3].T + inv[:3, 3]
        H.write_mesh(body.data, res)
        joined = [o.get(C.PART_PROP) for o in lows if o is not body]
        for o in [o for o in lows if o is not body]:
            _remove_object(o)                      # (its faces are in the body's new mesh)
        lows = [body]
        if joined:
            body[C.JOINED_PROP] = "\n".join(joined)
        for p in car.pieces:
            if p.wheel is not None:
                p.scale = car.frame.s
                wrote.append(_wheel_object(body, p))
                if joined:
                    wrote[-1][C.JOINED_PROP] = "\n".join(joined)
    for obj in lows + wrote:
        _keep_low_data(obj)
        _dens.write_fit_src(obj.data, _dens.FIT_WHOLE)
        d = rescue.mesh_defects(obj.data)
        part = obj.get(C.PART_PROP)
        method = "vehicle" if car.refused is None else "vehicle (not rebuilt)"
        report[part] = {"budget": int(total if obj is lows[0] else 0), "tris_before": befores.get(obj.name, 0),
                        "tris_after": C.tri_count(obj), "method": method, "open_edges": int(d[0]),
                        "bad_edges": int(d[1]), "loose": int(d[2]), "low_fp": _dens.low_fp(obj.data),
                        "fit_target": {"mirror": "", "x0": 0.0, "side": "none"}}
    pieces = [{"name": p.name, "kind": p.kind, "share": p.share, "tris": p.checks.get("tris", 0),
               "pivot": None if p.pivot is None else [round(float(v), 6) for v in p.pivot],
               "axis": None if p.axis is None else [float(v) for v in p.axis]} for p in car.pieces]
    hs = {"rows": car.rows(), "vehicle": True, "pieces": pieces, "wheels": car.wheels_found,
          "holes": car.holes, "loose": car.loose, "sheets": car.sheets, "inside_faces": car.inside_faces,
          "tris": car.tris, "budget": car.budget, "gets_in": car.gets_in, "gates": car.gates,
          "times": car.times, "peak_mb": car.peak, "refused": list(car.refused) if car.refused else None,
          "rung": car.rung, "tried": car.tried, "joined": joined}
    return {"parts": report, "total_tris": sum(r["tris_after"] for r in report.values()), "hardsurface": hs}


# ----------------------------------------------------------------------------- Quad Remesher

# Quad Remesher jobs. The engine runs outside Blender and imports its result later as a new
# object "Retopo_<input name>", hiding the input. Principles:
#   - never recognise the result by predicting a long derived name: every job remeshes a
#     temporary copy named with a short, unique, never reused token, so the result name is
#     short (no length cut by the engine) and cannot clash with anything;
#   - track jobs, not names: a job that timed out or was stopped stays "abandoned" until its
#     late result shows up and is removed - it can never be taken for the current job;
#   - a wait is sized to the work, says what it waits for, and leaves the scene clean.
_QR_JOBS: dict = {}            # token -> {"state": "running" | "abandoned", "t": start, "limit": s}
_QR_SEQ = [0]
STATUS = {"text": ""}          # what the running job is doing, for the panel


def _qr_token() -> str:
    import os
    _QR_SEQ[0] += 1
    return f"fq{os.getpid() % 1000:03d}_{_QR_SEQ[0]:05d}z"      # fixed width: no prefix clashes


def _result_base(name: str) -> str | None:
    """The input name a result object stands for ("Retopo_<input>", maybe ".001")."""
    if not name.startswith("Retopo_"):
        return None
    base = name[7:]
    head, dot, tail = base.rpartition(".")
    if dot and tail.isdigit():
        base = head
    return base


def _is_result_of(o, token: str) -> bool:
    return _result_base(o.name) == token


def _short(name: str) -> str:
    return name if len(name) <= 26 else f"{name[:16]}~{name[-7:]}"


def _activate_collection_of(obj) -> None:
    def find(lc, col):
        if lc.collection == col:
            return lc
        for ch in lc.children:
            hit = find(ch, col)
            if hit:
                return hit
        return None
    try:
        col = obj.users_collection[0]
        lc = find(bpy.context.view_layer.layer_collection, col)
        if lc is not None:
            bpy.context.view_layer.active_layer_collection = lc
    except (IndexError, AttributeError, RuntimeError):
        pass


def _remove_object(o) -> None:
    me = o.data if o.type == "MESH" else None
    bpy.data.objects.remove(o)
    if me is not None and me.users == 0:
        bpy.data.meshes.remove(me)


def _purge_late_results(max_age: float = 7200.0) -> int:
    """Remove late results of abandoned jobs (and forget jobs too old to still deliver)."""
    n = 0
    now = time.time()
    for token, job in list(_QR_JOBS.items()):
        if job["state"] != "abandoned":
            continue
        late = [o for o in bpy.data.objects if _is_result_of(o, token)]
        for o in late:
            _remove_object(o)
            n += 1
        if late or now - job["t"] > max_age:
            _QR_JOBS.pop(token, None)
    return n


def cleanup_jobs() -> None:
    """Stop / a new run: temporary copies and stray results never stay in the scene, and a
    job whose result is removed here is retired with it (nobody waits for it any more)."""
    _purge_late_results()
    for o in list(bpy.data.objects):
        if o.get("forge_qr_proxy") or (o.name.startswith("Retopo_") and o.type == "MESH"):
            base = _result_base(o.name)
            if base in _QR_JOBS:
                _QR_JOBS.pop(base, None)
            _remove_object(o)


def _poll_late() -> float | None:
    """Timer while abandoned jobs exist: a result the engine delivers while Blender is idle
    (after a timeout or Stop) is removed at once, not left on top of the review mesh."""
    try:
        _purge_late_results()
    except ReferenceError:
        pass
    return 2.0 if any(j["state"] == "abandoned" for j in _QR_JOBS.values()) else None


def _watch_late() -> None:
    try:
        if not bpy.app.timers.is_registered(_poll_late):
            bpy.app.timers.register(_poll_late, first_interval=2.0, persistent=False)
    except (AttributeError, ValueError):
        pass


def _wait_limit(obj, timeout: float) -> float:
    """Seconds to wait for this input: a tail piece is done in seconds, a 5-million-triangle
    body can take many minutes."""
    return float(min(timeout, max(120.0, 60.0 + len(obj.data.polygons) / 5000.0)))


def _qr_part(obj, quads: int, args: dict, timeout: float):
    """Generator: remesh `obj` with Quad Remesher, replace its mesh with the result.
    Returns True on success. The engine works on a temporary copy named with a job token."""
    from .addon_trial import view3d_override
    if args.get("_qr_refused"):
        return False                      # it refused once (licence / engine): don't wait again
    label = STATUS["text"] or f"{_short(obj.name)}: Quad Remesher"
    # an abandoned job may still be running in the engine: let it finish first (bounded)
    t_wait = time.time()
    while any(j["state"] == "abandoned" and time.time() - j["t"] < j.get("limit", 120) for j in _QR_JOBS.values()) \
            and time.time() - t_wait < 120:
        STATUS["text"] = f"waiting for the previous Quad Remesher run {int(time.time() - t_wait)} s"
        yield 0.5
        _purge_late_results()
    for j in _QR_JOBS.values():
        if j["state"] == "abandoned":
            j["limit"] = 0                # waited enough for it: never wait for it again
    _purge_late_results()
    STATUS["text"] = label
    s = bpy.context.scene.qremesher
    s.target_count = max(int(quads), 20)
    token = _qr_token()
    proxy = bpy.data.objects.new(token, obj.data.copy())
    proxy.matrix_world = obj.matrix_world.copy()
    (obj.users_collection[0] if obj.users_collection else bpy.context.scene.collection).objects.link(proxy)
    proxy["forge_qr_proxy"] = True
    from .density import only_qr_density
    painted = only_qr_density(proxy.data)          # detail map (red = more quads, cyan = fewer)
    s.adaptive_size = float(args.get("qr_adaptive_size", 75.0 if painted else 50.0))
    # with a density map, keep the total near the budget and let the map move quads around
    s.adapt_quad_count = not painted
    s.use_vertex_color = painted
    s.use_materials = False
    s.use_normals = False
    # organic shapes: the angle detector smooths away soft creases; the map handles them
    s.autodetect_hard_edges = bool(args.get("preserve_hard_edges", not painted))
    s.symmetry_x = bool(obj.get("forge_symmetry_x", args.get("symmetry_x", False)))
    s.symmetry_y = s.symmetry_z = False
    C.select_only(proxy)
    _activate_collection_of(proxy)        # Quad Remesher imports its result into the active one
    before = {o.as_pointer() for o in bpy.data.objects}
    limit = _wait_limit(obj, timeout)
    job = {"state": "running", "t": time.time(), "limit": limit}
    result = None
    try:
        ov = view3d_override()
        if not ov:
            return False
        try:
            with bpy.context.temp_override(**ov):
                res = bpy.ops.qremesher.remesh()
        except RuntimeError:
            return False
        if not ({"RUNNING_MODAL", "FINISHED"} & set(res)):
            args["_qr_refused"] = True
            return False
        _QR_JOBS[token] = job
        t0, last, stable = time.time(), None, 0
        while time.time() - t0 < limit:
            yield 0.5
            STATUS["text"] = f"{label} - {int(time.time() - t0)} s"
            _purge_late_results()
            new = [o for o in bpy.data.objects if o.as_pointer() not in before and o.type == "MESH"
                   and not o.get("forge_qr_proxy")]
            mine = [o for o in new if _is_result_of(o, token)]
            if not mine:
                # second line of defence: the engine named it differently. One new result
                # object, in the copy's place, while the copy got hidden: that is ours
                others = {t for t in _QR_JOBS if t != token}
                cands = [o for o in new if o.name.startswith("Retopo_") and _result_base(o.name) not in others]
                if len(cands) == 1 and proxy.hide_get() and _same_place(proxy.data, cands[0].data, 0.25):
                    print(f"[forge] Quad Remesher named its result {cands[0].name!r} (expected Retopo_{token})")
                    mine = cands
            if mine:
                faces = sum(len(o.data.polygons) for o in mine)
                stable = stable + 1 if faces == last else 0
                last = faces
                if stable >= 2:
                    result = max(mine, key=lambda o: len(o.data.polygons))
                    break
        if result is None:
            return False
        # bring the result into the low object (keeps its name, part tag, parent, modifiers)
        mesh = result.data.copy()
        mesh.transform(obj.matrix_world.inverted() @ result.matrix_world)
        _replace_mesh(obj, mesh)
        for o in [o for o in bpy.data.objects if o.as_pointer() not in before and o.type == "MESH"
                  and (_is_result_of(o, token) or o == result)]:
            _remove_object(o)
        obj.hide_set(False)
        obj.vertex_groups.clear()
        return True
    finally:
        # timed out, refused, or stopped (the generator was closed): the copy goes; a job the
        # engine may still finish stays registered so its late result is removed, never taken
        if result is None and token in _QR_JOBS:
            _QR_JOBS[token]["state"] = "abandoned"
            _watch_late()
        else:
            _QR_JOBS.pop(token, None)
        try:
            _remove_object(proxy)
        except ReferenceError:            # already removed (Stop cleaned the scene)
            pass
        STATUS["text"] = label


STEP_LIMIT = 1800.0      # seconds Step 4 as a whole may take (args 'step_limit'): reached, it is undone.
                         # Twice the panel's longest single remesher wait (qr_timeout 900 s): a 5-million-
                         # triangle body remeshes in minutes, its parts join in seconds each
AT = {"what": ""}        # what Step 4 is working on now, in plain words (the time limit's row)


def _at(what: str) -> None:
    AT["what"] = what


def _part_words(k, name) -> str:
    """A part by its name in the parts plan, in plain words ('the left extra part')."""
    from .appendages import plain_name
    return f"the {plain_name(name)}" if name and not str(name).startswith("part_") else f"one-sided part {k}"


def limit_row(minutes: int, what: str) -> str:
    """The time limit's row: the slow part named, in at most 44 characters."""
    row = f"Over {minutes} min at {what or 'Step 4'}"
    return row if len(row) <= 44 else f"Over {minutes} min: Step 4 too slow"


def _run_qr(args: dict):
    """Generator: every part through Quad Remesher. Step 4 as a whole has a time limit
    (`step_limit` seconds, else STEP_LIMIT): reached, the running
    work is closed (its temporaries freed, as by Stop), every mesh goes back exactly as it came
    in, and the report says which part was too slow ('timed_out', with its row)."""
    lows, budgets = _targets(args)
    timeout = float(args.get("qr_timeout", 300))
    limit = float(args.get("step_limit", STEP_LIMIT))
    report: dict = {}
    came_in = {o.name: o.data.copy() for o in lows}          # (exactly as each mesh came in)
    names_in = {o.name: o.data.name for o in lows}
    props_in = {o.name: {k: (o[k].to_dict() if hasattr(o[k], "to_dict") else o[k].to_list()
                             if hasattr(o[k], "to_list") else o[k]) for k in o.keys()} for o in lows}

    def put_back(o) -> None:
        _replace_mesh(o, came_in[o.name].copy())
        o.data.name = names_in[o.name]
        for k in [k for k in o.keys() if k not in props_in[o.name]]:
            del o[k]
        for k, v in props_in[o.name].items():
            o[k] = v
    t0 = time.time()
    _at("")
    try:
        for obj in lows:
            _at(f"the {_short(obj.name)} remesh" if len(lows) > 1 else "the body remesh")
            gen = _qr_one(obj, budgets[obj.name], args, timeout, report)
            try:
                while True:
                    try:
                        wait = next(gen)
                    except StopIteration:
                        break
                    if time.time() - t0 > limit:
                        gen.close()                       # (its finally frees what it made)
                        for o in lows:
                            put_back(o)
                        minutes = max(1, int(round(limit / 60)))
                        return {"parts": {}, "total_tris": 0,
                                "timed_out": {"minutes": minutes, "what": AT["what"],
                                              "seconds": round(time.time() - t0, 1),
                                              "row": limit_row(minutes, AT["what"])}}
                    yield wait
            finally:
                gen.close()
        return {"parts": report, "total_tris": sum(r["tris_after"] for r in report.values())}
    finally:
        for me in came_in.values():
            bpy.data.meshes.remove(me)


# ---- small one-sided parts with no clean cut, rebuilt after the mirror (forge_rebuild) ----
REBUILD_RINGS = 0        # rings of the body taken round a part's root. After the mirror the skin under
                         # the part is clean and whole: a ring taken with the part would lay a second
                         # skin over it, the two crossing in slivers (measured on the strap bull: 2
                         # rings left flipped faces and 10.6 deg corners, 1 ring stood 1.2 quad edges
                         # off). With none, each root's plug goes straight into the solid and the
                         # union crosses the skin steeply: one clean line (42 deg corners)
AUTO_RINGS = 2           # ... in Symmetry 'auto' the remesher's stub of the part lies there: taken
                         # with the part and pulled into its plugs, as the thin-part rescue does
REBUILD_FIT = (0.5, 1.0)  # the rebuilt part may stand off the original by at most this many of its own
                         # quad edges (95 % of its points, every point). A quad edge across a round
                         # part of ROUND_EDGES edges is off the true surface by about 0.08 of an edge
                         # (the chord), so half an edge is six chords: a part collapsed, swollen or
                         # moved is caught, a part as round as the remesher makes it is not
REBUILD_NEAR = 2.0       # the result's points this many of the part's quad edges from it are judged
REBUILD_OVER = 1.05      # the whole mesh may go over its triangle budget by at most this (as the body)
FLIPPED = -0.5           # a join face turned more than 120 deg from the surface under its corners is
                         # flipped (one across the fold between part and body lies near 90 deg)


def _plugs_of(me) -> list:
    """A rebuilt piece's plugs (rescue.extract), the widest first: [plug, ...]; [None] without one."""
    if "forge_plugs" in me:
        f = [float(x) for x in me["forge_plugs"]]
        return sorted([f[i:i + 7] for i in range(0, len(f) - 6, 7)], key=lambda q: -q[6])
    return [[float(x) for x in me["forge_plug"]]] if "forge_plug" in me else [None]


def _co(me):
    import numpy as np
    co = np.empty(len(me.vertices) * 3, np.float64)
    me.vertices.foreach_get("co", co)
    return co.reshape(-1, 3)


def _faces_tree(me, faces):
    """A BVH tree of some faces of a mesh (faces: a bool per face). All of them: built through
    a bmesh (rescue._tree_of: no Python list per point and face)."""
    import numpy as np
    from mathutils.bvhtree import BVHTree
    faces = np.asarray(faces, bool)
    if len(faces) and faces.all():
        from .rescue import _tree_of
        return _tree_of(me)
    co = _co(me)
    ls = np.empty(len(me.polygons), np.int64)
    me.polygons.foreach_get("loop_start", ls)
    lt = np.empty(len(me.polygons), np.int64)
    me.polygons.foreach_get("loop_total", lt)
    lv = np.empty(len(me.loops), np.int64)
    me.loops.foreach_get("vertex_index", lv)
    sel = np.flatnonzero(faces)
    return BVHTree.FromPolygons([tuple(c) for c in co.tolist()],
                                [tuple(lv[ls[f]:ls[f] + lt[f]].tolist()) for f in sel])


def _region_faces(me, region):
    """Faces of `me` with every corner in `region` (a bool per vertex)."""
    import numpy as np
    ls = np.empty(len(me.polygons), np.int64)
    me.polygons.foreach_get("loop_start", ls)
    lv = np.empty(len(me.loops), np.int64)
    me.loops.foreach_get("vertex_index", lv)
    return np.minimum.reduceat(region[lv].astype(np.int8), ls) > 0 if len(ls) else np.zeros(0, bool)


NEAR_MARGIN = 2 * 2.0 + 1.0  # (twice REBUILD_NEAR, + 1) the original round a part is taken this many of the
                         # part's quad edges past it: no check looks further than twice REBUILD_NEAR
                         # past the part, so every nearest point it asks for lies inside
WELD_LOOPS = 1.5 * 4.0   # the weld cuts its loops within 1.5 of its reach (4 root radii, rescue._weld) of a
                         # root: every point it asks the original about lies within this many root radii
NEAR = "forge_near"      # a window's own record: (centre xyz, the radius within which it stands for the whole)


def _near_window(me, centre, reach: float, close: bool = False, name: str = "forge_near"):
    """The faces of `me` with a corner within `reach` of `centre` as a new mesh, and per vertex
    of the new mesh the vertex of `me` it is (_submesh, index). A part's checks ask for the
    nearest point of the original only round the part: on a multi-million-face original a
    tree of the whole costs minutes and gigabytes per part, a window of it a fraction of a
    second. `close`: the openings the window's cut made are filled (ray parity needs a closed
    surface; the fill lies on the window's rim, NEAR_MARGIN past anything judged). The window
    records where it stands for the whole (NEAR: within reach - NEAR_MARGIN / 2 of its centre
    every point's nearest original point lies inside it)."""
    import numpy as np

    from . import rescue as R
    co = _co(me)
    take = np.linalg.norm(co - np.asarray(centre, np.float64), axis=1) < reach
    ls = np.empty(len(me.polygons), np.int64)
    me.polygons.foreach_get("loop_start", ls)
    lv = np.empty(len(me.loops), np.int64)
    me.loops.foreach_get("vertex_index", lv)
    faces = np.maximum.reduceat(take[lv].astype(np.int8), ls) > 0 if len(ls) else np.zeros(0, bool)
    sub, used = R._submesh(me, take, faces=faces, index=True)
    sub.name = name
    if close and len(sub.polygons):
        bm = bmesh.new()
        try:
            bm.from_mesh(sub)
            rim = [e for e in bm.edges if e.is_boundary]
            if rim:
                res = bmesh.ops.holes_fill(bm, edges=rim, sides=0)
                ng = [f for f in res.get("faces", []) if len(f.verts) > 3]
                if ng:
                    bmesh.ops.triangulate(bm, faces=ng)
                bm.to_mesh(sub)          # (holes_fill adds faces only: the points stay as they were)
                sub.update()
        finally:
            bm.free()
    return sub, used


class _Near:
    """One part's window on the original (`full`, its `region` carried over) and on the body as
    the remesher got it (`body`, closed): all a part's checks need, taken round the part - its
    points, and every root out to where the weld cuts (WELD_LOOPS root radii) - NEAR_MARGIN of
    its quad edges further. Sizes are the part's own: the same window at any
    scale. free() removes both meshes."""

    def __init__(self, full_me, body_me, region, plugs, edge: float, tag: str = ""):
        import numpy as np
        region = np.asarray(region, bool)
        pts = _co(full_me)[region]
        c = pts.mean(axis=0) if len(pts) else np.zeros(3)
        r = float(np.linalg.norm(pts - c, axis=1).max()) if len(pts) else 0.0
        for p in plugs or []:
            if p:
                r = max(r, float(np.linalg.norm(np.asarray(p[:3]) - c)) + WELD_LOOPS * _plug_radius(p))
        self.centre, self.reach = c, r + NEAR_MARGIN * edge
        self.full, used = _near_window(full_me, c, self.reach, name=f"forge_near_full{tag}")
        self.region = region[used]
        self.full[NEAR] = [*map(float, c), self.reach - 0.5 * NEAR_MARGIN * edge]
        self.body = None
        if body_me is not None:
            self.body, _u = _near_window(body_me, c, self.reach, close=True, name=f"forge_near_body{tag}")
            self.body[NEAR] = list(self.full[NEAR])

    def free(self) -> None:
        for m in (self.full, self.body):
            if m is not None:
                bpy.data.meshes.remove(m)
        self.full = self.body = None


def _within_window(full_me, pts):
    """Per point: does `full_me` (a window, NEAR) stand for the whole original there? Every point
    on a whole mesh."""
    import numpy as np
    w = full_me.get(NEAR)
    if w is None:
        return np.ones(len(pts), bool)
    return np.linalg.norm(np.asarray(pts, np.float64) - np.array(w[:3]), axis=1) < float(w[3])


def _dist(tree, pts):
    import numpy as np
    from mathutils import Vector
    out = np.empty(len(pts))
    for i, p in enumerate(pts.tolist()):
        h = tree.find_nearest(Vector(p))
        out[i] = h[3] if h[0] is not None else np.inf
    return out


def _taken_place(me, full_me, region, edge, pts=None, band: float | None = None):
    """The points of the mirrored body standing where a rebuilt part takes over (a bool per
    vertex of `me`): those whose nearest point of the original belongs to the part (`region`) and
    lies more than REBUILD_NEAR of the part's quad edges from its root (where the part meets the
    rest of the original). There the original holds the part and nothing else, so the mirror's
    copy of the other side (a bare hand where the original grips a sword) would lie under or
    through the part: it is cut away and the part joined in its place. A part standing off the
    skin (a tail) owns no point of the body beyond its root: nothing is cut. `pts`: other points
    to judge than `me`'s own (their mirror images: the mirror's copy of the part); `band`: the
    root band kept, in length (0: the part's whole place)."""
    import numpy as np
    from mathutils.kdtree import KDTree
    region = np.asarray(region, bool)
    pts = _co(me) if pts is None else np.asarray(pts, np.float64)
    out = np.zeros(len(pts), bool)
    if not region.any() or not len(pts) or edge <= 0:
        return out
    co_o = _co(full_me)
    ev = np.empty(len(full_me.edges) * 2, np.int64)
    full_me.edges.foreach_get("vertices", ev)
    ev = ev.reshape(-1, 2)
    cross = region[ev[:, 0]] != region[ev[:, 1]]
    root = np.unique(np.where(region[ev[cross, 0]], ev[cross, 0], ev[cross, 1]))
    if not len(root):
        return out
    kr = KDTree(len(root))
    for i, j in enumerate(root.tolist()):
        kr.insert(co_o[j], i)
    kr.balance()
    ko = KDTree(len(co_o))
    for i, p in enumerate(co_o.tolist()):
        ko.insert(p, i)
    ko.balance()
    band = REBUILD_NEAR * edge if band is None else float(band)
    seen = _within_window(full_me, pts)     # (a window of the original answers only round its part)
    for i, p in enumerate(pts.tolist()):
        if not seen[i]:
            continue
        j = ko.find(p)[1]
        if region[j] and (band <= 0 or kr.find(co_o[j])[2] > band):
            out[i] = True
    return out


UNCUT = "forge_uncut_"      # + part key: a part left in the body through the mirror, and the mirror's copy


def _mark_uncut(me, full_me, uncut: dict) -> None:
    """A part that could not be cut out of the body before the mirror stays in it: the mirror
    copies it onto the other half. Marked on the remesher's result while it is still mirrored
    (its middle at x = 0, before the fit moves each side onto its own original): every point
    whose nearest original point lies on the part, and every point whose mirror image does (the
    copy), the part's whole place (no root band: the body as if the part had been cut out
    before the mirror). A float attribute per part (UNCUT + key, 1 on the place)."""
    import numpy as np
    pts = _co(me)
    mir = pts * np.array([-1.0, 1.0, 1.0])
    edge = _median_edge(me) or 1e-3                     # (the remesher's quad size: the window's margin)
    for k, region in sorted(uncut.items()):
        near = _Near(full_me, None, region, [], edge, tag=f"u{int(k)}")      # (the original round the part)
        try:
            m = _taken_place(me, near.full, near.region, 1.0, band=0.0) | \
                _taken_place(me, near.full, near.region, 1.0, pts=mir, band=0.0)
        finally:
            near.free()
        name = f"{UNCUT}{int(k)}"
        if name in me.attributes:
            me.attributes.remove(me.attributes[name])
        a = me.attributes.new(name, "FLOAT", "POINT")
        a.data.foreach_set("value", m.astype(np.float32))


def _uncut_marks(me, k):
    """The place marked for part k by _mark_uncut (a bool per vertex), or None."""
    import numpy as np
    a = me.attributes.get(f"{UNCUT}{int(k)}")
    if a is None or a.domain != "POINT":
        return None
    v = np.zeros(len(me.vertices), np.float32)
    a.data.foreach_get("value", v)
    return v > 0.5


def _clear_place(obj, full_me, region, edge, rec, mask=None, band: float | None = None) -> bool:
    """Cut the body's own copy out where a rebuilt part takes over (_taken_place, or `mask`: a
    part left in the body through the mirror and the mirror's copy of it, _mark_uncut), its
    opening closed with a lid (rescue.cut_out), before the part is joined. A part left in the
    body leaves a whole place: its lids are shaped into the surface round them (rescue.
    patch_lids), as a part cut off before the mirror leaves its root. Kept only when the cut
    leaves no more openings or faces on faces than before; else the body stays exactly as it
    was (False)."""
    from . import rescue as R
    m = _taken_place(obj.data, full_me, region, edge, band=band) if mask is None else mask
    if not m.any():
        return True
    keep = obj.data.copy()
    had_rim = "forge_rim" in obj.data.attributes
    try:
        d0 = _defects(obj.data)
        rep: list = []
        got = R.cut_out(obj.data, {1: m}, rep)
        if got and mask is not None and not had_rim:
            pat = R.patch_lids(obj.data)
            if pat.get("flat"):
                rec["tried"].append(f"{pat['flat']} lid(s) of its place left flat")
        if not had_rim and "forge_rim" in obj.data.attributes:
            obj.data.attributes.remove(obj.data.attributes["forge_rim"])
        if not got or any(x > y for x, y in zip(_defects(obj.data), d0)):
            _replace_mesh(obj, keep.copy())
            rec["tried"].append("its place on the body could not be cleared")
            return False
        rec["cleared"] = int(m.sum())
        return True
    finally:
        bpy.data.meshes.remove(keep)


def _part_fit(me, full_me, region, body_me, edge) -> dict:
    """How far a rebuilt part stands off the original, in its quad edges: the part's own points
    (the original's, inside `region`) to the new mesh, and the new mesh's points near the part
    to what they should lie on (the original part, or the body as the remesher got it). Points
    hidden inside the body (an own piece's plug under the skin) do not show: not judged."""
    import numpy as np
    from mathutils.kdtree import KDTree
    pts = _co(full_me)[region]
    pts = pts[:: max(1, -(-len(pts) // 3000))]
    a = _dist(_faces_tree(me, np.ones(len(me.polygons), bool)), pts) / edge
    new = _co(me)
    kd = KDTree(len(pts))
    for i, p in enumerate(pts.tolist()):
        kd.insert(p, i)
    kd.balance()
    near = np.array([kd.find(p)[2] < REBUILD_NEAR * edge for p in new.tolist()], bool)
    # (the original near the part: the part and the skin round its root, with its fillet)
    from .rescue import _tree_of
    ref = _tree_of(full_me, pts.mean(axis=0), float(np.linalg.norm(pts - pts.mean(axis=0), axis=1).max())
                   + 2 * REBUILD_NEAR * edge)
    b = _dist(ref, new[near]) / edge
    if body_me is not None and len(b):
        from .rescue import _parity_inside
        t_body = _faces_tree(body_me, np.ones(len(body_me.polygons), bool))
        b = np.minimum(b, _dist(t_body, new[near]) / edge)
        shows = np.array([not (d > 1.0 and _parity_inside(t_body, q)) for d, q in zip(b, new[near].tolist())], bool)
        b = b[shows]
    both = np.concatenate([a, b])
    return {"p95": float(np.percentile(both, 95)) if len(both) else 0.0,
            "max": float(both.max()) if len(both) else 0.0, "near": int(near.sum())}


def _join_faults(me, full_me, body_me, plugs, edge) -> tuple:
    """Faces round the part's roots (within 1.6 of its radius and two of its quad edges): a
    corner under MIN_JOINT_ANGLE, or a face turned against the surface it lies on (the original,
    or the body as the remesher got it). (why or '', {'faces', 'min_angle', 'flipped'})."""
    import math

    import numpy as np
    from mathutils import Vector

    from .rescue import MIN_JOINT_ANGLE
    co = _co(me)
    roots = [(np.array(p[:3]), 1.6 * float(p[6]) + 2 * edge) for p in plugs if p]
    stats = {"faces": 0, "min_angle": 180.0, "flipped": 0}
    if not roots:
        return "", stats
    trees = [_faces_tree(full_me, np.ones(len(full_me.polygons), bool))]
    if body_me is not None:
        trees.append(_faces_tree(body_me, np.ones(len(body_me.polygons), bool)))
    for f in me.polygons:
        vs = list(f.vertices)
        pts = co[vs]
        if not any((np.linalg.norm(pts - r, axis=1) < reach).any() for r, reach in roots):
            continue
        stats["faces"] += 1
        n = len(vs)
        for i in range(n):
            a, b = pts[i - 1] - pts[i], pts[(i + 1) % n] - pts[i]
            la, lb = np.linalg.norm(a), np.linalg.norm(b)
            ang = 0.0 if la < 1e-12 or lb < 1e-12 else \
                math.degrees(math.acos(max(-1.0, min(1.0, float(a @ b) / (la * lb)))))
            stats["min_angle"] = min(stats["min_angle"], ang)
        # the surface under the face: the mean of the normals where each corner lies (a face
        # across a narrow fold - a strap's underside to the skin - has corners on both sides
        # and lies across it, never against it; a face turned inside out has them all against)
        ref = Vector()
        for p in pts.tolist():
            hits = [t.find_nearest(Vector(p)) for t in trees]
            h = min((x for x in hits if x[0] is not None), key=lambda x: x[3], default=None)
            if h is not None:
                ref += h[1]
        if ref.length > 1e-12 and f.normal.dot(ref.normalized()) < FLIPPED:
            stats["flipped"] += 1
    stats["min_angle"] = round(stats["min_angle"], 2)
    if stats["min_angle"] < MIN_JOINT_ANGLE or stats["flipped"]:
        return "its join has needle-thin or flipped faces", stats
    return "", stats


def _halves(me, plugs):
    """A remeshed part joined to the body at two roots, parted between them along its own
    edges (each face to the root it lies nearer to, along the line between them): [(half
    mesh, its root's plug)], each half one piece with one opening; None when it does not part
    so (then the part is not welded)."""
    import numpy as np

    from . import rescue as R
    if len(plugs) != 2 or not all(plugs):
        return None
    a, b = np.array(plugs[0][:3]), np.array(plugs[1][:3])
    n = b - a
    if np.linalg.norm(n) <= 1e-12:
        return None
    n /= np.linalg.norm(n)
    fc = np.empty(len(me.polygons) * 3, np.float64)
    me.polygons.foreach_get("center", fc)
    side = (fc.reshape(-1, 3) - (a + b) / 2) @ n > 0
    out = []
    for want, pl in ((False, plugs[0]), (True, plugs[1])):
        hm = R._submesh(me, np.zeros(len(me.vertices), bool), faces=side == want)
        bm = bmesh.new()
        try:
            bm.from_mesh(hm)
            opening = [e for e in bm.edges if e.is_boundary]
            bm.faces.ensure_lookup_table()
            seen, stack = set(), [bm.faces[0]] if len(bm.faces) else []
            while stack:
                f = stack.pop()
                if f in seen:
                    continue
                seen.add(f)
                stack.extend(g for e in f.edges for g in e.link_faces if g not in seen)
            one = len(seen) == len(bm.faces) and len(R._loops_of(bm, opening)) == 1 and \
                not any(len(e.link_faces) > 2 for e in bm.edges)
        finally:
            bm.free()
        if not one:
            bpy.data.meshes.remove(hm)
            for m, _p in out:
                bpy.data.meshes.remove(m)
            return None
        out.append((hm, pl))
    return out


def _weld_roots(obj, piece, src, plugs, body_me, full_me, trees, edge) -> tuple:
    """Weld a rebuilt part into the body at each root with the weld ladder's one-skin rungs
    (rescue._weld, W1 then W2); a part at two roots is parted between them first and its halves
    put back together where they were parted (the same points). ('welded W1+W2' or '', what
    was tried). On '' the body is exactly as it came in."""
    from . import density as D
    from . import rescue as R
    halves = [(piece.data.copy(), plugs[0])] if len(plugs) == 1 else _halves(piece.data, plugs)
    if halves is None:
        return "", ["not parted into one piece per root"]
    keep = obj.data.copy()
    made, tried, rungs = [], [], []
    from mathutils import Vector
    t_body = R._tree_of(body_me)
    try:
        for i, (hm, pl) in enumerate(halves):
            if len(halves) > 1:                   # (a new mesh: its fit record written again)
                D.write_fit_src(hm, D.FIT_WHOLE)
                _unfitted(hm, src, _plug_faces(src))
            ho = bpy.data.objects.new(f"{obj.name}_root{i}", hm)
            ho.matrix_world = obj.matrix_world.copy()
            for col in obj.users_collection:
                col.objects.link(ho)
            made.append(ho)
            one = src.copy()
            # (the weld looks for the joint round the root: the plug's root on the region's
            # border can stand off the skin - a strap's tube - so it is taken where the skin is)
            hit = t_body.find_nearest(Vector(pl[:3]))
            one["forge_plug"] = ([*hit[0], *pl[3:]] if hit[0] is not None else list(pl))
            try:
                for rung, (room, part_room, join) in enumerate(R.WELD_RUNGS, 1):
                    try:
                        why, _loops = R._weld(obj, ho, one, body_me, full_me, trees, room, part_room, join)
                    except (RuntimeError, ValueError) as ex:
                        why = f"error {str(ex)[:60]}"
                    if why is None:
                        rungs.append(f"W{rung}")
                        break
                    tried.append(f"root {i + 1} W{rung}: {why}")
                    if why in R.NO_JOINT:
                        break
            finally:
                bpy.data.meshes.remove(one)
            if len(rungs) <= i:
                _replace_mesh(obj, keep.copy())
                return "", tried
        if len(halves) > 1:
            # the halves meet again where they were parted: the very same points, welded
            bm = bmesh.new()
            try:
                bm.from_mesh(obj.data)
                rim = R._in_order(bm, {v for e in bm.edges if e.is_boundary for v in e.verts})
                bmesh.ops.remove_doubles(bm, verts=rim, dist=1e-6 * max(edge, 1e-12))
                bm.to_mesh(obj.data)
            finally:
                bm.free()
            obj.data.update()
            if R.mesh_defects(obj.data)[:2] != R.mesh_defects(keep)[:2]:
                _replace_mesh(obj, keep.copy())
                return "", tried + ["its halves did not meet again"]
        return "welded " + "+".join(rungs), tried
    finally:
        for o in made:
            m = o.data
            bpy.data.objects.remove(o)
            if m.users == 0:
                bpy.data.meshes.remove(m)
        bpy.data.meshes.remove(keep)


def _defects(me) -> tuple:
    from . import rescue as R
    d = R.mesh_defects(me)
    return (*d, int(R.stacked_faces(me).sum()) + int(R.doubled_points(me).sum()))


def _rebuild_one(obj, k, pme, plugs, region, quads, args, timeout, body_me, full_me, budget, keep_tmp,
                 trees, weld_ok=True):
    """Generator: rebuild one planned part on its own (from `pme`, rescue.extract of the
    unmirrored original), join it to `obj` and check it. Returns (why, record): why '' when
    kept; else the mesh of `obj` is exactly as it came in."""
    from . import density as D
    from . import rescue as R
    edge = _local_edge(obj.data, plugs[0]) or float(args.get("_rb_edge", 0.0)) or None
    if edge is None:
        return "its size near the body could not be read", {"part": int(k)}
    e_p = _piece_edge(edge, plugs[0])
    src = keep_tmp(pme.copy())
    piece = bpy.data.objects.new(f"{obj.name}_rebuild{k}", pme)
    piece.matrix_world = obj.matrix_world.copy()
    piece["forge_rescue"] = True
    for col in obj.users_collection:
        col.objects.link(piece)
    piece["forge_symmetry_x"] = False
    rec = {"part": int(k)}
    d0 = _defects(obj.data)
    try:
        STATUS["text"] = f"{_short(obj.name)}: rebuilding one-sided part {k} after the mirror"
        okp = yield from _qr_part(piece, quads, args, timeout)
        if not okp:
            return "its remesh failed", rec
        D.conform(piece.data, src, relax=1)
        for a in list(piece.data.color_attributes):      # no detail-map colours on the result
            piece.data.color_attributes.remove(a)
        D.write_fit_src(piece.data, D.FIT_WHOLE)            # (fitted to the original as it is)
        _unfitted(piece.data, src, _plug_faces(src))       # (its plug, hidden in the body, is not)
        if D.read_fit_src(obj.data) is None:
            D.write_fit_src(obj.data, D.FIT_MIRRORED)
        STATUS["text"] = f"{_short(obj.name)}: joining one-sided part {k} to the body"
        yield 0.05
        how, tried = "", []
        if weld_ok and body_me is not None and plugs[0] is not None:
            # the weld ladder's rungs that make one skin (W1, W2) at each root, on copies; a
            # part joined at two roots (a strap) is parted between them first, one root each
            how, tried = _weld_roots(obj, piece, src, plugs, body_me, full_me, trees, e_p)
        if not how:
            # no weld: one surface by a boolean union (Symmetry 'auto': the remesher's stub of
            # the part, left on the body, is pulled into each plug first)
            if R.fuse(obj, piece, plugs=[p for p in plugs if p] if body_me is None else []) != "fused":
                return "it could not be joined", dict(rec, tried=tried)
            how = "fused"
        rec.update(joint=how, tried=tried) if tried else rec.update(joint=how)
        yield 0.0                                         # (Stop gets its turn between the stages)
        d1 = _defects(obj.data)
        if any(x > y for x, y in zip(d1, d0)):
            R.tidy(obj.data)                                 # (the final gate's own tidy, judged now)
            d1 = _defects(obj.data)
        rec["defects"] = list(d1)
        if any(x > y for x, y in zip(d1[:3], d0[:3])):
            return "its join left openings", rec
        if d1[3] > d0[3]:
            return "its join left faces on faces", rec
        yield 0.0
        fit = _part_fit(obj.data, full_me, region, body_me, e_p)
        rec["fit"] = {"p95": round(fit["p95"], 3), "max": round(fit["max"], 3)}
        if fit["p95"] > REBUILD_FIT[0] or fit["max"] > REBUILD_FIT[1]:
            return "its rebuilt shape is off the original", rec
        yield 0.0
        bad, rec["join"] = _join_faults(obj.data, full_me, body_me, plugs, e_p)
        if bad:
            return bad, rec
        yield 0.0
        if C.tri_count(obj) > budget * REBUILD_OVER:
            return "it would go over the triangle budget", rec
        # the points on and round the part were fitted to the original as it is
        import numpy as np
        fs = D.read_fit_src(obj.data)
        if fs is None:
            fs = np.full(len(obj.data.vertices), D.FIT_MIRRORED, np.int32)
        near = _dist(_faces_tree(full_me, _region_faces(full_me, region)), _co(obj.data)) < 1.5 * e_p
        fs = np.where(near & (fs != D.FIT_NONE), D.FIT_WHOLE, fs).astype(np.int32)
        D.write_fit_src(obj.data, fs)
        return "", rec
    finally:
        names = {piece.data.name, src.name}
        bpy.data.objects.remove(piece)
        for n in names:
            m = bpy.data.meshes.get(n)
            if m is not None and m.users == 0:
                bpy.data.meshes.remove(m)


def _median_edge(me) -> float:
    import numpy as np
    co = _co(me)
    ev = np.empty(len(me.edges) * 2, np.int64)
    me.edges.foreach_get("vertices", ev)
    ev = ev.reshape(-1, 2)
    return float(np.median(np.linalg.norm(co[ev[:, 0]] - co[ev[:, 1]], axis=1))) if len(ev) else 0.0


# a part's way into the body, best first (rescue's weld ladder): one skin at each root (W1, W2),
# its own piece with its root sunk in the body (W3) or showing (W4), and the floor: the original
# part itself, reduced to its share (never lost). One row each in the panel
RUNG_WORDS = {"W1": "joined as one skin", "W2": "joined as one skin (re-cut)",
              "W3": "own piece, root sunk", "W4": "own piece, root shows",
              "original": "original kept, reduced",
              "mirrored": "kept as the mirror made it",
              "laid": "the mirror's skin laid on it"}


SHEET = 0.5              # two sheets of skin closer than half a quad edge along their normal are one skin
                         # doubled: the remesher's own surface is that far off the original (REBUILD_FIT),
                         # so no closer sheet can stand for anything but the same surface twice (it
                         # shades as one flickering skin and the bake cannot tell the two apart)
DOUBLED_SHARE = 0.25     # a rung may add a second sheet under at most this share of the part's own area
                         # (the plug's wall meets the body's skin along the root ring: a ring of faces)


def _doubled(me, edge: float, pts) -> float:
    """The area of the faces round `pts` (within REBUILD_NEAR of `edge` of one) with another face
    of the mesh within SHEET of `edge` along their normal, in front or behind, sharing no corner
    with them: a second sheet of skin."""
    import numpy as np
    from mathutils import Vector
    from mathutils.kdtree import KDTree

    from .rescue import _tree_of
    if not len(me.polygons) or not len(pts) or edge <= 0:
        return 0.0
    pts = np.asarray(pts, np.float64)
    reach = REBUILD_NEAR * edge
    # (only faces whose centre lies in the points' box, grown by the reach, can be near one: the
    # rest are never looked at - a Python loop over every face of a multi-million-face original
    # took a quarter of an hour)
    fc = np.empty(len(me.polygons) * 3, np.float64)
    me.polygons.foreach_get("center", fc)
    fc = fc.reshape(-1, 3)
    lo, hi = pts.min(axis=0) - reach, pts.max(axis=0) + reach
    cand = np.flatnonzero(((fc >= lo) & (fc <= hi)).all(axis=1))
    if not len(cand):
        return 0.0
    kd = KDTree(len(pts))
    for i, p in enumerate(pts.tolist()):
        kd.insert(p, i)
    kd.balance()
    cand = [int(f) for f in cand if kd.find(fc[f])[2] <= reach]
    if not cand:
        return 0.0
    tree = _tree_of(me)                     # (built in C through a bmesh: hit indices are face indices)
    fn = np.empty(len(me.polygons) * 3, np.float64)
    me.polygons.foreach_get("normal", fn)
    fn = fn.reshape(-1, 3)
    fa = np.empty(len(me.polygons), np.float64)
    me.polygons.foreach_get("area", fa)
    polys = me.polygons
    out = 0.0
    for f in cand:
        c, n = Vector(fc[f]), Vector(fn[f])
        own = set(polys[f].vertices)
        for sgn in (1.0, -1.0):
            hit = tree.ray_cast(c + n * (sgn * 1e-4 * edge), n * sgn, SHEET * edge)
            if hit[0] is not None and hit[2] != f and not (own & set(polys[hit[2]].vertices)):
                out += float(fa[f])
                break
    return out


def _lay_on(obj, full_me, region, edge, rec) -> bool:
    """A part's first way back, before anything is cut or rebuilt: the mirrored body's own points
    where the original holds the part (_taken_place, its whole place) laid onto the original -
    moved (density.conform, the place's rim held), the topology the mirror's. A low part (a stub
    where its twin is a horn, a pad) or the other side's own skin under a part's mirrored root
    (a twin place: _twin_places) comes back so; a raised part (a tail) does not (the body's
    points there cannot reach round it: refused by the fit). Checked before it is kept: no more
    openings, faces on faces or doubled points; the original part within REBUILD_FIT of the
    result; no face turned against the original under it (FLIPPED); no moved face crossing
    another. Refused: exactly as it was (False)."""
    import numpy as np
    from mathutils.bvhtree import BVHTree

    from . import density as D
    from . import rescue as R
    me = obj.data
    m = _taken_place(me, full_me, region, edge, band=0.0)
    if m.sum() < 3:
        return False
    ls = np.empty(len(me.polygons), np.int64)
    me.polygons.foreach_get("loop_start", ls)
    lt = np.empty(len(me.polygons), np.int64)
    me.polygons.foreach_get("loop_total", lt)
    lv = np.empty(len(me.loops), np.int64)
    me.loops.foreach_get("vertex_index", lv)
    faces = np.maximum.reduceat(m[lv].astype(np.int8), ls) > 0
    sub = R._submesh(me, m, faces=faces)
    used = np.unique(lv[np.concatenate([np.arange(ls[f], ls[f] + lt[f]) for f in np.flatnonzero(faces)])])
    keep = me.copy()
    try:
        d0 = _defects(me)
        tree = _faces_tree(full_me, _region_faces(full_me, D._dilate(np.asarray(region, bool), full_me, 2)))
        D.conform(sub, full_me, max_rel=1.0, relax=2, tree=tree)
        new = _co(sub)
        co = _co(me)
        move = m[used]
        co[used[move]] = new[move]
        me.vertices.foreach_set("co", co.astype(np.float32).ravel())
        me.update()
        why = ""
        if any(x > y for x, y in zip(_defects(me), d0)):
            why = "laid on the original: it left openings or faces on faces"
        if not why:
            fit = _part_fit(me, full_me, region, None, edge)
            rec["laid_fit"] = {"p95": round(fit["p95"], 3), "max": round(fit["max"], 3)}
            if fit["p95"] > REBUILD_FIT[0] or fit["max"] > REBUILD_FIT[1]:
                why = "laid on the original: off it"
        if not why:
            t_o = _faces_tree(full_me, np.ones(len(full_me.polygons), bool))
            for f in np.flatnonzero(faces).tolist():
                p = me.polygons[f]
                h = t_o.find_nearest(p.center)
                if h[0] is not None and p.normal.dot(h[1]) < FLIPPED:
                    why = "laid on the original: a face turned over"
                    break
        if not why:
            polys = [tuple(p.vertices) for p in me.polygons]
            cl = [tuple(c) for c in _co(me).tolist()]
            moved = BVHTree.FromPolygons(cl, [polys[f] for f in np.flatnonzero(faces)])
            ids = np.flatnonzero(faces)
            whole = BVHTree.FromPolygons(cl, polys)
            if any(not (set(polys[ids[i]]) & set(polys[j])) for i, j in moved.overlap(whole)):
                why = "laid on the original: faces cross"
        if why:
            _replace_mesh(obj, keep.copy())
            rec["tried"].append(why)
            return False
        rec["laid"] = int(move.sum())
        return True
    finally:
        bpy.data.meshes.remove(keep)
        bpy.data.meshes.remove(sub)


def _part_checks(obj, d0, full_me, region, body_me, e_p, plugs, budget, rec, joined: bool,
                 sheet0: float | None = None, shape: bool = True) -> str:
    """The checks a part's rung passes before it is kept: no more openings or faces on faces
    than before it (the final gate's own tidy judged now), its shape against the unmirrored
    original (REBUILD_FIT; not for the original part itself, `shape` False), for a join its
    corners (_join_faults), for its own piece no second sheet of skin over the body (_doubled:
    at most DOUBLED_SHARE of the part's area more than `sheet0`, before the rung), and the
    triangle budget. '' when kept, else why."""
    import numpy as np

    from . import rescue as R
    d1 = _defects(obj.data)
    if any(x > y for x, y in zip(d1, d0)):
        R.tidy(obj.data)
        d1 = _defects(obj.data)
    rec["defects"] = list(d1)
    if any(x > y for x, y in zip(d1[:3], d0[:3])):
        return "its join left openings"
    if d1[3] > d0[3]:
        return "its join left faces on faces"
    if sheet0 is not None:
        # (sheets the original itself has that close there - a blade laid flat on an arm - are
        # the original's own shape, not a second skin)
        region = np.asarray(region, bool)
        fa = np.empty(len(full_me.polygons), np.float64)
        full_me.polygons.foreach_get("area", fa)
        own = float(fa[_region_faces(full_me, region)].sum())
        pts = _co(full_me)[region]
        has = _doubled(full_me, e_p, pts)
        dbl = _doubled(obj.data, e_p, pts) - sheet0 - has
        rec["doubled"] = round(dbl / max(own, 1e-300), 3)
        rec["doubled_own"] = round(has / max(own, 1e-300), 3)
        if dbl > DOUBLED_SHARE * own:
            return "it lies as a second skin over the body"
    if shape:
        fit = _part_fit(obj.data, full_me, region, body_me, e_p)
        rec["fit"] = {"p95": round(fit["p95"], 3), "max": round(fit["max"], 3)}
        if fit["p95"] > REBUILD_FIT[0] or fit["max"] > REBUILD_FIT[1]:
            return "its rebuilt shape is off the original"
    if joined:
        bad, rec["join"] = _join_faults(obj.data, full_me, body_me, plugs, e_p)
        if bad:
            return bad
    if C.tri_count(obj) > budget * REBUILD_OVER:
        return "it would go over the triangle budget"
    return ""


def _join_part(obj, k, pme, plugs, region, quads, args, timeout, body_me, full_me, budget, keep_tmp, trees,
               uncut: bool = False, twin: bool = False):
    """Generator, once the mirrored body is remeshed: one part taken off before the mirror (or
    lying on the half it drops) - `pme`, rescue.extract of the UNMIRRORED original with a plug
    at each root - remeshed on its own at the body's quad size where it sits and joined down
    the ladder (RUNG_WORDS): W1/W2 one skin at each root (_weld_roots), W3/W4 its own piece in
    the same mesh, root sunk in the body; the floor, the original part reduced to its share as
    its own piece. Each rung is checked (_part_checks) before it is kept; a refused rung leaves
    the mesh exactly as it was before it. A part never stops the mirror and is never lost.
    `uncut`: the part could not be cut out before the mirror and stayed in the body: its place
    and the mirror's copy of it on the other half (_mark_uncut) are cleared first; when they
    cannot be, the body keeps the part as the mirror made it (rung 'mirrored', said so).
    First of all (not `uncut`) the mirrored body's own points at the part's place are laid on
    the original part (_lay_on, rung 'laid': the mirror's topology kept) - a low part or a
    patch of skin comes back so.
    `twin`: the other side's own skin under a part's mirrored root (_twin_places) - skin, not
    a part: not laid on, its whole place is cleared and it is joined as one skin, or as its own
    piece only where it lies as no second skin over the body; else the mirror's copy stays as
    it was (rung 'mirrored'): skin laid over skin is never kept.
    The floor, the original part reduced, is checked too (its shape is the original's): refused,
    the part's whole place is cleared and it is tried again; refused again, it is kept all the
    same - never lost - and its record says why ('unchecked').
    Returns its record ({'part', 'rung', 'tried', ...})."""
    import numpy as np

    from . import density as D
    from . import rescue as R
    rec = {"part": int(k), "tried": []}
    edge = _local_edge(obj.data, plugs[0]) or _median_edge(obj.data) or 1e-3
    e_p = _piece_edge(edge, plugs[0])
    # every check below asks the original, and the body as the remesher got it, only round this
    # part: a window of each (_Near), never the whole multi-million-face meshes
    STATUS["text"] = f"{_short(obj.name)}: one-sided part {k}: the original round it"
    yield 0.0
    near = _Near(full_me, body_me, region, plugs, e_p, tag=str(k))
    full_me, body_me, region = near.full, near.body, near.region
    trees = {}                                        # (the capped body's tree: this part's window)
    src = keep_tmp(pme.copy())                        # (the part as the original has it, with its plugs)
    piece = bpy.data.objects.new(f"{obj.name}_rebuild{k}", pme)
    piece.matrix_world = obj.matrix_world.copy()
    piece["forge_rescue"] = True
    for col in obj.users_collection:
        col.objects.link(piece)
    piece["forge_symmetry_x"] = False
    d0 = None

    def fitted_near():
        """The points on and round the part were fitted to the original as it is."""
        fs = D.read_fit_src(obj.data)
        if fs is None:
            fs = np.full(len(obj.data.vertices), D.FIT_MIRRORED, np.int32)
        near = _dist(_faces_tree(full_me, _region_faces(full_me, region)), _co(obj.data)) < 1.5 * e_p
        D.write_fit_src(obj.data, np.where(near & (fs != D.FIT_NONE), D.FIT_WHOLE, fs).astype(np.int32))

    def own_piece(m) -> None:
        """`m` joined to the body as its own shell (sealed, tidied), fitted to the original."""
        D.write_fit_src(m, D.FIT_WHOLE)
        _unfitted(m, src, _plug_faces(src))          # (its plug, hidden in the body, is not)
        ob = bpy.data.objects.new(f"{obj.name}_own{k}", m)
        ob.matrix_world = obj.matrix_world.copy()
        try:
            R.attach(obj, ob)
        finally:
            bpy.data.objects.remove(ob)
    try:
        # where the original holds the part and nothing else, the body's own copy goes first
        keep0 = keep_tmp(obj.data.copy())                # (the body as the mirror left it)
        if not uncut and _lay_on(obj, full_me, region, e_p, rec):
            rec["rung"], rec["joint"] = "laid", "with the body"
            fitted_near()
            return rec
        yield 0.0                                         # (Stop gets its turn between the stages)
        if twin:
            _clear_place(obj, full_me, region, e_p, rec, band=0.0)
        elif uncut:
            marks = _uncut_marks(obj.data, k)
            if marks is None or not _clear_place(obj, full_me, region, e_p, rec, mask=marks):
                rec["tried"].append("it stayed in the body through the mirror")
                rec["rung"], rec["joint"] = "mirrored", "with the body"
                return rec
        else:
            _clear_place(obj, full_me, region, e_p, rec)
        yield 0.0
        d0 = _defects(obj.data)
        pts = _co(full_me)[np.asarray(region, bool)]
        sheet0 = _doubled(obj.data, e_p, pts)
        yield 0.0
        if D.read_fit_src(obj.data) is None:
            D.write_fit_src(obj.data, D.FIT_MIRRORED)
        STATUS["text"] = f"{_short(obj.name)}: one-sided part {k} on its own"
        okp = yield from _qr_part(piece, quads, args, timeout)
        if okp:
            D.conform(piece.data, src, relax=1)
            for a in list(piece.data.color_attributes):      # no detail-map colours on the result
                piece.data.color_attributes.remove(a)
            D.write_fit_src(piece.data, D.FIT_WHOLE)            # (fitted to the original as it is)
            _unfitted(piece.data, src, _plug_faces(src))       # (its plug, hidden in the body, is not)
        else:
            rec["tried"].append("its remesh failed")
        STATUS["text"] = f"{_short(obj.name)}: joining one-sided part {k} to the body"
        yield 0.05
        if okp and body_me is not None and plugs[0] is not None:
            keep = keep_tmp(obj.data.copy())
            how, tried = _weld_roots(obj, piece, src, plugs, body_me, full_me, trees, e_p)
            rec["tried"] += tried
            yield 0.0
            if how:
                why = _part_checks(obj, d0, full_me, region, body_me, e_p, plugs, budget, rec, True)
                yield 0.0
                if why:
                    _replace_mesh(obj, keep.copy())
                    rec["tried"].append(f"{how}: {why}")
                else:
                    rec["rung"] = "W2" if "W2" in how else "W1"
                    rec["joint"] = how
                    fitted_near()
                    return rec
        if okp:
            keep = keep_tmp(obj.data.copy())
            sunk, shows = R.sunk_root(obj, piece, plugs[0]) if plugs[0] is not None else (0.0, 1.0)
            own_piece(keep_tmp(piece.data.copy()))
            yield 0.0
            why = _part_checks(obj, d0, full_me, region, body_me, e_p, plugs, budget, rec, False, sheet0)
            yield 0.0
            if why:
                _replace_mesh(obj, keep.copy())
                rec["tried"].append(f"own piece: {why}")
            else:
                rec["rung"] = "W3" if sunk >= R.SUNK_RINGS and shows <= R.PLUG_SHOWS else "W4"
                rec["joint"] = "own piece"
                rec["sunk"] = round(float(sunk), 2)
                if shows > R.PLUG_SHOWS:
                    rec["plug_out"] = round(float(shows), 3)
                return rec
        if twin:
            # (skin, not a part: no copy of the original laid over the body - the mirror's own
            # copy stays, exactly as it was)
            _replace_mesh(obj, keep0.copy())
            rec["rung"], rec["joint"] = "mirrored", "with the body"
            return rec
        # the floor: the part as the original has it, reduced to its share, its own piece -
        # checked like every rung; refused, its whole place is cleared (the original part's root
        # no longer lies on the body's copy) and it is tried again; refused again, kept all the
        # same: a part is never lost
        red = keep_tmp(src.copy())
        ro = bpy.data.objects.new(f"{obj.name}_reduced{k}", red)
        ro.matrix_world = obj.matrix_world.copy()
        for col in obj.users_collection:
            col.objects.link(ro)
        try:
            if C.tri_count(ro) > 2 * quads:
                _decimate(ro, 2 * quads)
            red = ro.data
        finally:
            bpy.data.objects.remove(ro)
        rec["rung"], rec["joint"] = "original", "own piece"
        keep = keep_tmp(obj.data.copy())
        own_piece(keep_tmp(red.copy()))
        yield 0.0
        why = _part_checks(obj, d0, full_me, region, body_me, e_p, plugs, budget, rec, False, sheet0, shape=False)
        if not why:
            return rec
        yield 0.0
        rec["tried"].append(f"original kept: {why}")
        _replace_mesh(obj, keep.copy())
        if _clear_place(obj, full_me, region, e_p, rec, band=0.0):
            d0, sheet0 = _defects(obj.data), _doubled(obj.data, e_p, pts)
        own_piece(keep_tmp(red.copy()))
        yield 0.0
        why = _part_checks(obj, d0, full_me, region, body_me, e_p, plugs, budget, rec, False, sheet0, shape=False)
        if why:
            rec["unchecked"] = why                          # (kept all the same: never lost)
        return rec
    finally:
        names = {piece.data.name, src.name}
        bpy.data.objects.remove(piece)
        for n in names:
            m = bpy.data.meshes.get(n)
            if m is not None and m.users == 0:
                bpy.data.meshes.remove(m)
        near.free()


def _rebuild_lost(obj, rb_ids, full_me, args, timeout, budget, keep_tmp):
    """Generator, Symmetry 'auto' (the remesher mirrored the body itself, the fit and the
    thin-part rescue put the one-sided details back): a planned part the result lost is rebuilt
    the same way, kept only when every check passes and the part comes out closer to the
    original than it was; else the mesh is exactly as it was. Lost = a share of it is missing:
    more than 5% of its points stand off by more than REBUILD_FIT's half quad edge (its p95).
    One point standing further off (the crease of a root the rescue rebuilt) is not a lost
    part: judged by it, a part already back would be remeshed again and, refused, reported
    missing while it is there. Returns a record per part judged."""
    import math

    import numpy as np

    from . import rescue as R
    out = []
    for k in sorted(int(x) for x in np.unique(rb_ids) if x > 0):
        region = rb_ids == k
        if not region.any():
            continue
        pme = keep_tmp(R.extract(full_me, region, grow_rings=AUTO_RINGS, name=f"forge_rebuild_{k}"))
        plugs = _plugs_of(pme)
        edge = _local_edge(obj.data, plugs[0])
        if not edge:
            out.append({"part": k, "kept": False, "why": "its size near the body could not be read"})
            continue
        e_p = _piece_edge(edge, plugs[0])
        yield 0.0
        near = _Near(full_me, None, region, plugs, e_p, tag=str(k))     # (the original round the part)
        try:
            was = _part_fit(obj.data, near.full, near.region, None, e_p)
            if was["p95"] <= REBUILD_FIT[0]:
                continue                                    # the result has it: nothing to do
            keep = keep_tmp(obj.data.copy())
            quads = _quads_for(R.area(pme), e_p)
            why, rec = yield from _rebuild_one(obj, k, pme, plugs, near.region, quads, args, timeout, None,
                                               near.full, budget, keep_tmp, {}, weld_ok=False)
        finally:
            near.free()
        if not why and rec.get("fit", {}).get("p95", math.inf) >= was["p95"]:
            why = "its rebuilt shape is no closer to the original"
        rec.update(was={"p95": round(was["p95"], 3), "max": round(was["max"], 3)}, kept=not why)
        if why:
            _replace_mesh(obj, keep.copy())                 # (exactly as it was)
            rec["why"] = why
        out.append(rec)
    return out


def _qr_one(obj, budget: int, args: dict, timeout: float, report: dict):
    """One part through Quad Remesher (generator)."""
    return (yield from _qr_one_try(obj, budget, args, timeout, report))


RB_CUT = 1000             # a part whose planned cut was refused is rebuilt as part RB_CUT + k
RB_TWIN = 2000            # the other side's own skin under part k, rebuilt as part RB_TWIN + k


def _twin_places(full_me, mirrored_me, rebuild, taken, kept: str, cell: float, tol: float) -> list:
    """The other side's own skin where the mirror copies a part's cut: for each part to rebuild
    that reaches into the kept half, the points of the original on the dropped half whose mirror
    image falls on that part (their nearest original point belongs to it). The mirror puts a copy
    of the part's patched root there; where that copy stands off the original by more than `tol`
    somewhere (a lid across the wrist where the other hand was), that side's own skin is rebuilt
    from the original as a part of its own, else the copy is kept. `taken`: a bool per original
    point already cut or rebuilt. [(k, region, name)]."""
    import numpy as np
    from mathutils.kdtree import KDTree
    co = _co(full_me)
    sign = 1.0 if kept == "left" else -1.0
    drop = (-sign * co[:, 0] > cell) & ~np.asarray(taken, bool)
    if not drop.any():
        return []
    kd = KDTree(len(co))
    for i, p in enumerate(co.tolist()):
        kd.insert(p, i)
    kd.balance()
    idx = np.flatnonzero(drop)
    near = np.array([kd.find((-co[i, 0], co[i, 1], co[i, 2]))[1] for i in idx.tolist()], np.int64)
    t_m = _faces_tree(mirrored_me, np.ones(len(mirrored_me.polygons), bool))
    out = []
    for k, region, _n in rebuild:
        if not _reaches(co, region, sign, cell):
            continue
        t = np.zeros(len(co), bool)
        t[idx[np.asarray(region, bool)[near]]] = True
        if t.sum() < 8 or float(_dist(t_m, co[t]).max()) <= tol:
            continue
        out.append((RB_TWIN + int(k), t, f"{OTHER[kept]} side as it was"))
    return out


def _reaches(co, region, sign: float, cell: float) -> bool:
    """Some of the region lies on the half `sign` keeps (beyond `cell` of the middle)."""
    import numpy as np
    return bool(region.any()) and bool((sign * co[np.asarray(region, bool), 0] > cell).any())


def _qr_one_try(obj, budget: int, args: dict, timeout: float, report: dict):
    """One part through Quad Remesher (generator). Every temporary mesh of the part is freed
    in the end, also when the director presses Stop half-way (each is a copy of a part that
    can have millions of vertices).

    A body mirrored (a side asked; or Symmetry 'auto' on a body its plan found symmetric once its
    one-sided parts are off) is cut, mirrored and welded: every one-sided part is taken off -
    those with a clean cut by split_off, every other one (no clean cut, a cut refused) cut out
    of the body where the mirror would copy it - each root's lid shaped into the surface round
    it (rescue.patch_lids), the body mirrored from the kept side and remeshed with symmetry,
    then each part remeshed on its own and joined back down its ladder (_join_part, from the
    unmirrored original). A part never stops the mirror: only the body itself not symmetric
    (the plan's measure, body_asymmetry) does. In 'auto' the mirrored body is then fitted to
    the body as it is, so each side keeps its own shape while the topology stays mirrored."""
    temp: list = []

    def keep_tmp(me):
        temp.append(me.name)
        return me
    try:
        before = C.tri_count(obj)
        backup = keep_tmp(obj.data.copy())
        headroom = float(args.get("carve_headroom", 0.94))
        target = budget * headroom / 2              # quads; room left for carving
        # ---- plan before remeshing: take the one-sided parts off, make the body symmetric
        # from the kept side. The remesher then gets a clean symmetric body
        from . import density as _dens
        from . import rescue as _rescue
        import numpy as np
        full_backup = None
        split_pieces = []
        split_report: list = []
        split_names: dict = {}                      # part k -> 'the tail' (for the report)
        side = str(args.get("symmetry", "auto"))
        # Symmetry 'auto' on a body planned for it (its one-sided parts found, the body itself
        # measured symmetric): the same cut, mirror and weld, from the cleaner side
        blocked = str(backup.get("forge_mirror_blocked") or "")
        # a plan from before every one-sided part came off names a part here: a part never
        # stops the mirror now, so the run looks for the one-sided parts itself
        stale = bool(blocked) and not blocked.startswith("not symmetric")
        if stale:
            blocked = ""
        planned_auto = side not in SIDES and side != "none" and backup.get("forge_plan_for") == "auto" \
            and bool(backup.get("forge_onesided_planned")) and not stale
        auto_cut = planned_auto and not blocked
        if planned_auto and not auto_cut:
            split_report.append((0, f"not mirrored, the body is {blocked}"))
        fit_body = None
        kept = side                                 # the side mirrored from
        mirror_rec = None                           # which side, and why
        # the director's side applies to parts that straddle the body's middle (body, collar,
        # bell on the chest). A part off to one side (a prop laid out beside the body, an
        # earring) has no mirror twin across X = 0: mirroring it would make a second copy
        mirror = (side in SIDES or auto_cut) and _dens.straddles_middle(backup)
        # mirror across the body's own middle, measured from its symmetry (not its box):
        # work in a frame where that middle is x = 0, and move the result back at the end
        shift = _dens.mirror_plane(backup) if mirror else 0.0
        if abs(shift) > 1e-6:
            from mathutils import Matrix
            backup.transform(Matrix.Translation((-shift, 0.0, 0.0)))
            backup.update()
        ids = _dens.read_split(backup) if args.get("split_thin", True) else None
        rb_ids = _dens.read_rebuild(backup) if args.get("split_thin", True) else None
        rebuild: list = []                          # (k, region on the original, name): joined after the mirror
        uncut: dict = {}                            # k -> region: no cut before the mirror (cleared after it)
        rb_names = {k: v for k, v in dict(backup.get("forge_rebuild_names") or {}).items() if v}
        if mirror and (stale or not backup.get("forge_onesided_planned")):
            # (normally the parts plan made these decisions and the director saw them; this is
            # for a body that never had a plan) the one-sided parts are found now: those with a
            # clean cut are cut, the others rebuilt; the limb guard's refusals stay with the
            # body, and the body itself is measured as the plan measures it
            from .limb_guard import Guard
            kept_m: list = []
            extra = _dens.one_sided_parts(backup, ids, kept=kept_m)
            guard = Guard(backup) if extra.any() or kept_m else None
            for k in [int(x) for x in np.unique(extra) if x > 0]:
                ok, gwhy = guard.check(extra == k, "cut")
                if not ok:
                    extra[extra == k] = 0
                    split_report.append((0, f"a found part stays with the body ({gwhy})"))
            ids = np.where(extra > 0, extra, ids if ids is not None else 0).astype(np.int32)
            ids = ids if ids.any() else None
            rbx = np.zeros(len(backup.vertices), np.int32) if rb_ids is None else rb_ids.copy()
            from .parts import TWIN_DIFFERS
            for m, why in kept_m:
                if why != TWIN_DIFFERS and guard.check(m, "part")[0]:
                    j = int(rbx.max()) + 1
                    rbx[m & (rbx == 0) & ((ids if ids is not None else rbx * 0) == 0)] = j
                    rb_names[str(j)] = f"part on the {'left' if float(_co(backup)[m, 0].mean()) > 0 else 'right'}"
            parts_m = (ids > 0 if ids is not None else np.zeros(len(backup.vertices), bool)) | (rbx > 0)
            bumps, asym = mirror_plan(backup, parts_m, budget)
            for m, name in bumps:
                j = int(rbx.max()) + 1
                rbx[m & (rbx == 0)] = j
                rb_names[str(j)] = name
            rb_ids = rbx if rbx.any() else None
            if not asym["symmetric"]:
                blocked = not_symmetric_words(asym)
        if mirror and blocked:
            # the body itself is not symmetric (a turned head, a bent pose): not mirrored
            mirror = False
            if side in SIDES:
                split_report.append((0, f"not mirrored, the body is {blocked}"))
        if mirror and side not in SIDES:
            kept, why = best_side(backup, budget)
            mirror_rec = {"asked": side, "used": kept, "why": why}
        elif mirror:
            mirror_rec = {"asked": side, "used": side, "why": "as asked"}
        if ids is not None or mirror:
            full_backup = backup
            backup = keep_tmp(full_backup.copy())
            if mirror:
                _rescue._write_int(backup, "forge_src_index", np.arange(1, len(backup.vertices) + 1))
            if ids is not None:
                STATUS["text"] = f"{_short(obj.name)}: cutting off the parts (tail...)"
                yield 0.05
                split_pieces = _rescue.split_off(backup, ids, split_report)
                for _k, pme, _p in split_pieces:
                    keep_tmp(pme)
            from .appendages import plain_name
            names = {k: "the " + plain_name(v) for k, v in dict(full_backup.get("forge_split_names") or {}).items()
                     if v}
            split_names = names
            if mirror:
                # a part whose cut was refused: its own mirror image (a fin on the middle line)
                # is left as it is by the mirror; any other is rebuilt from the original
                for k, _why in [(k, w) for k, w in split_report if k]:
                    if _symmetric_part(full_backup, ids, k):
                        split_report.append((0, "still mirrored: the part kept with the body is symmetric"))
                        continue
                    rebuild.append((RB_CUT + int(k), ids == k, str(dict(full_backup.get("forge_split_names") or {})
                                                                  .get(str(k), ""))))
                if rb_ids is not None:
                    for k in sorted(int(x) for x in np.unique(rb_ids) if x > 0):
                        rebuild.append((k, rb_ids == k, str(rb_names.get(str(k), ""))))
                # the body without its parts: each part the mirror would copy (one reaching into
                # the kept half) is cut out; the others go with the half the mirror drops
                co_f = _co(full_backup)
                cell = 2.0 * _median_edge(full_backup)
                src_ix = _rescue._read_int(backup, "forge_src_index") - 1
                on = src_ix >= 0
                masks = {}
                for k, region, _n in rebuild:
                    m = np.zeros(len(backup.vertices), bool)
                    m[on] = region[src_ix[on]]
                    masks[k] = m
                out_rep: list = []
                if masks:
                    STATUS["text"] = f"{_short(obj.name)}: taking the one-sided parts off the body"
                    yield 0.05
                    _rescue.cut_out(backup, masks, out_rep)
                # a part that cannot be cut out stays in the body through the mirror. On the half
                # the mirror drops it goes with that half; reaching into the kept half it is
                # copied onto the other: it and the copy are cleared once the body is remeshed
                # (still mirrored: _mark_uncut, then _join_part) and the part joined back from
                # the original like every other. Neither the side asked nor the mirror changes
                # for a part
                refused = {int(k) for k, _w in out_rep}
                sign = 1.0 if kept == "left" else -1.0
                uncut = {k: r for k, r, _n in rebuild if int(k) in refused and _reaches(co_f, r, sign, cell)}
                if uncut:
                    said = _said_parts([n for k, _r, n in rebuild if k in uncut])
                    split_report.append((0, f"{said}: taken off after the mirror (no cut before it)"))
            if mirror:
                # every root's lid on the kept half shaped into the surface round it: the mirror
                # copies skin, never a lid (rule: lids no longer decide the side)
                patched = _rescue.patch_lids(backup, kept)
                if patched.get("flat"):
                    split_report.append((0, f"{patched['flat']} cut root(s) left flat (no smooth patch fit)"))
                if "forge_src_index" in backup.attributes:
                    backup.attributes.remove(backup.attributes["forge_src_index"])
                fit_body = None
                if side not in SIDES:
                    fit_body = keep_tmp(backup.copy())          # ('auto': the body as it is, parts off)
                STATUS["text"] = f"{_short(obj.name)}: making it symmetric from the {kept} side"
                yield 0.05
                _dens.symmetrize(backup, kept)
                obj["forge_symmetry_x"] = True
                if rebuild:
                    # where the mirror copies a part's patched root over the other side's own
                    # skin and that copy is off it (a hand gripping a sword, mirrored from its
                    # side: a lid where the other hand was), that skin is rebuilt from the
                    # original too
                    import math
                    taken = np.zeros(len(full_backup.vertices), bool)
                    for _k, region, _n in rebuild:
                        taken |= np.asarray(region, bool)
                    if ids is not None:
                        taken |= np.asarray(ids) > 0
                    e_q = math.sqrt(max(_rescue.area(full_backup), 1e-12) / max(target, 1.0))
                    # (a part left in the body is copied whole, and the copy cleared after the
                    # remesh: no other side's skin to rebuild for it)
                    rebuild += _twin_places(full_backup, backup, [r for r in rebuild if r[0] not in uncut], taken,
                                            kept, cell, REBUILD_FIT[1] * e_q)
            elif "forge_src_index" in backup.attributes:
                backup.attributes.remove(backup.attributes["forge_src_index"])
            _replace_mesh(obj, backup.copy())
        qr_in = backup                              # what the remesher gets (made symmetric)
        if mirror and side not in SIDES and fit_body is not None:
            backup = fit_body                       # ('auto': fitted to the body as it is)
        if side == "none" or (side in SIDES and not mirror) or (auto_cut and not mirror):
            obj["forge_symmetry_x"] = False
        piece_quads: list = []
        whole = target                              # quads for the body AND its cut-off parts
        if split_pieces:
            # a cut-off part gets the SAME quad size as the body (one quad size across the
            # joint), never too coarse to stay round. Its share comes out of the body's
            # budget: reserved now from the body's average quad size, settled once the body
            # is remeshed from the quad size the body really has where the part sits (what a
            # part does not use goes back to the body). Parts never take more than half: then
            # each gives up the same share of its reserve, so body + parts stay in the budget
            import math
            e_avg = math.sqrt(max(_rescue.area(full_backup), 1e-12) / max(target, 1.0))
            piece_quads = [int(1.1 * _quads_for(_rescue.area(pm), _piece_edge(e_avg, p)))
                           for _k, pm, p in split_pieces]
            if sum(piece_quads) > 0.5 * whole:
                piece_quads = [max(MIN_PIECE_QUADS, int(q * 0.5 * whole / sum(piece_quads))) for q in piece_quads]
                # each part's floor: ROUND_EDGES edges round its root. Below it a part turns
                # angular (six thin tentacles at a low count): say so, with the count that fits
                floors = [_quads_for(_rescue.area(pm), 2 * math.pi * _plug_radius(p) / ROUND_EDGES)
                          if _plug_radius(p) > 0 else MIN_PIECE_QUADS for _k, pm, p in split_pieces]
                short = sum(1 for q, f in zip(piece_quads, floors) if q < 0.9 * f)
                if short:
                    need = int(round(4 * sum(floors) / headroom, -3))
                    split_report.append((0, f"at this triangle count {short} of the cut-off parts cannot stay "
                                            f"round: raise Triangles to about {need:,}"))
            target = max(whole - sum(piece_quads), whole * 0.5)
        rb_pieces: list = []                        # (k, piece, its plugs widest first, region)
        rb_quads: list = []
        if rebuild and mirror:
            # each part taken off: taken from the UNMIRRORED original (rescue.extract, a plug at
            # each root going under the mirrored body's skin), remeshed on its own at the body's
            # quad size where it sits; its quads come out of the body's budget, like a cut part's
            import math
            t_cap = _rescue._tree_of(backup)                # (the body as fitted: the plugs go under its skin)
            for k, region, _n in rebuild:
                pm = keep_tmp(_rescue.extract(full_backup, region, grow_rings=REBUILD_RINGS, name=f"forge_rebuild_{k}",
                                              inward=True, into=t_cap))
                rb_pieces.append((k, pm, _plugs_of(pm), region))
            e_avg = math.sqrt(max(_rescue.area(full_backup), 1e-12) / max(whole, 1.0))
            rb_quads = [int(1.1 * _quads_for(_rescue.area(pm), _piece_edge(e_avg, pl[0])))
                        for _k, pm, pl, _r in rb_pieces]
            target = max(target - sum(rb_quads), whole * 0.5)

        def rb_settle() -> list:
            """Each part to rebuild: its quads at the body's quad size where it sits (at most its reserve)."""
            asks = []
            for (_k, pm, pl, _r), reserved in zip(rb_pieces, rb_quads):
                edge = _local_edge(obj.data, pl[0])
                asks.append(min(reserved, _quads_for(_rescue.area(pm), _piece_edge(edge, pl[0]))) if edge else reserved)
            return asks

        def settle() -> list:
            """Each part's quads from the body's quad size where it sits (at most its reserve)."""
            asks = []
            for (_k, pm, plug), reserved in zip(split_pieces, piece_quads):
                edge = _local_edge(obj.data, plug)       # the body's quad size where it sits
                asks.append(min(reserved, _quads_for(_rescue.area(pm), _piece_edge(edge, plug)))
                            if edge else reserved)
            return asks
        # the body's own share of the triangles: the whole budget minus what the cut-off parts
        # reserved (each part's share is enforced where it is set)
        share = 2 * target / headroom
        fit = {"tree": None, "fitted": False, "carve": {}, "capped": False}

        def _cap():
            """The body alone over its share of the triangles (the budget, less what its parts take
            at its quad size), reduced now: still the remesher's mirrored result, in the frame where
            its middle is x = 0. Only there does a collapse keep a mirrored body mirrored; once the
            fit has moved each side onto its own original, or the body is moved back, no point has
            its mirror image any more (measured: 100% of the points paired before, 5% after)."""
            lim = 2 * (whole - sum(settle()) - sum(rb_settle())) / headroom if (split_pieces or rb_pieces) \
                else float(budget)
            if C.tri_count(obj) > lim * 1.05:
                _split_ngons(obj)
                _decimate(obj, int(lim))
                fit["capped"] = True

        def _mark():
            """A part left in the body through the mirror, and the mirror's copy of it, marked on the
            remesher's result while it is still mirrored (_mark_uncut): cleared when it is joined."""
            if uncut and mirror and full_backup is not None:
                _mark_uncut(obj.data, full_backup, uncut)

        def _fit():
            """Fit to the original, then cut narrow face creases in (local, adds only)."""
            from .density import carve, conform, source_tree
            _cap()
            _mark()
            if fit["tree"] is None:
                fit["tree"] = source_tree(backup)
            if args.get("conform", True):
                conform(obj.data, backup, relax=int(args.get("conform_relax", 2)), tree=fit["tree"])
            if args.get("carve", True):
                fit["carve"] = carve(obj.data, backup, fit["tree"])
            fit["fitted"] = True
        STATUS["text"] = f"{_short(obj.name)}: Quad Remesher"
        ok = yield from _qr_part(obj, target, args, timeout)
        used = "quadremesher"
        if not ok and mirror:
            # no result for the mirrored body: the fallback chain remeshes the same symmetric
            # body (the mirror stays - neither a part nor this failure unmirrors it)
            _replace_mesh(obj, qr_in.copy())
            step = _retopo_part(obj, int(2 * target), "quadremesher", _opts(args))
            ok = step != "failed" and len(obj.data.polygons) > 0
            used = f"quadremesher-failed>{step}"
            if ok:
                _dens.symmetrize(obj.data, kept)            # (the fallback's result made mirrored too)
            else:
                _replace_mesh(obj, qr_in.copy())
        got = C.tri_count(obj) if ok else 0
        # what counts: the body's triangles alone, or - with cut-off parts - the body and its
        # parts at the body's quad size where each sits (known now: what a part reserved and
        # will not use is the body's, and a re-run scales body and parts together, one quad
        # size across each joint)
        have, aim, low = got, share, 0.7
        if ok and (split_pieces or rb_pieces):
            have, aim, low = got + 2 * sum(settle()) + 2 * sum(rb_settle()), 2 * whole / headroom, 0.85
        if ok and (have > aim * 1.05 or have < aim * low):
            # QR's count is a target, not a cap (and a density map can make it undershoot):
            # one corrected re-run before any decimation
            target = target * (aim / max(have, 1)) * (0.95 if have > aim else 1.0)
            first = keep_tmp(obj.data.copy())
            _replace_mesh(obj, qr_in.copy())
            STATUS["text"] = f"{_short(obj.name)}: Quad Remesher again (triangle count)"
            if (yield from _qr_part(obj, target, args, timeout)):
                used = "quadremesher(rerun)"
            else:
                _replace_mesh(obj, first.copy())    # (no second result: the first one stays)
        if ok and args.get("conform", True):
            # fit to the original: after a symmetric remesh this restores one-sided details
            STATUS["text"] = f"{_short(obj.name)}: fitting to the original, carving face creases"
            _at("the fit to the original")
            yield 0.05
            _fit()
        shape = None
        if ok and args.get("shape_check", True):
            # did a thin part (tail, tuft, nail tip) collapse? paint it denser and run again
            from .density import boost, shape_loss
            tol = float(args.get("shape_tolerance", 0.008))
            max_lost = float(args.get("shape_max_lost", 0.002))
            face_max = float(args.get("face_max_lost", 0.004))   # share of the face area
            shape = shape_loss(backup, obj.data, tol)
            shape["refined"] = 0
            shape["rescued"] = 0
            for _ in range(int(args.get("shape_retries", 1))):
                face_only = shape["lost_ratio"] < max_lost and shape.get("face_lost", 0) >= face_max
                if shape["lost_ratio"] < max_lost and not face_only:
                    break
                if not face_only and obj.get("forge_symmetry_x"):
                    break      # a thin part lost while mirrored: rebuild just that part (below)
                boost(backup, shape["mask"])          # includes flattened face details
                keep = keep_tmp(obj.data.copy())
                _replace_mesh(obj, qr_in.copy())
                STATUS["text"] = (f"{_short(obj.name)}: face details flattened, Quad Remesher again denser there"
                                  if face_only else f"{_short(obj.name)}: shape lost, Quad Remesher again with more detail")
                ok2 = yield from _qr_part(obj, target, args, timeout)
                if not ok2:
                    _replace_mesh(obj, keep)
                    break
                bpy.data.meshes.remove(keep)
                fit["fitted"] = False
                if face_only:
                    # (with a thin part lost, fitting would pull the stub towards it before the
                    # rebuild; only face refinement is fitted here - the rest at the end)
                    _fit()
                refined = shape["refined"] + 1
                shape = shape_loss(backup, obj.data, tol)
                shape["refined"] = refined
                shape["rescued"] = 0
                used = "quadremesher(face-refined)" if face_only else "quadremesher(shape-fixed)"
            # the thin-part rebuild is for real thin parts only, never pieces of the face
            is_prop = obj.get("forge_kind") == "prop"
            if is_prop and shape["lost_ratio"] >= max_lost:
                # a prop's lost bits are fine surface detail (curls, rope twist): the bake keeps
                # them as a normal map. Gluing rebuilt pieces on only leaves lumps and openings.
                # A big gap (a spear tip gone) is a lost SHAPE: it stays red, paint and re-run
                shape["detail_only"] = shape.get("max_rel", 0.0) < 0.03
            if shape["lost_ratio"] >= max_lost and args.get("shape_rescue", True) and not is_prop:
                # still missing: retopologize each lost region on its own and fuse it back -
                # kept only if the mesh comes out at least as clean as it went in
                from . import rescue
                total_area = max(rescue.area(backup), 1e-9)
                rescued = 0
                before_rescue = keep_tmp(obj.data.copy())
                defects0 = rescue.mesh_defects(obj.data)
                for ri, region in enumerate(rescue.regions(backup, shape.get("mask_thin", shape["mask"]))[:4]):
                    piece_me = rescue.extract(backup, region)
                    plug = list(piece_me["forge_plug"]) if "forge_plug" in piece_me else None
                    quads = max(150, int(target * 3 * rescue.area(piece_me) / total_area))
                    piece = bpy.data.objects.new(f"{obj.name}_rescue{ri}", piece_me)
                    piece.matrix_world = obj.matrix_world.copy()   # its mesh is in obj's space
                    piece["forge_rescue"] = True
                    for col in obj.users_collection:
                        col.objects.link(piece)
                    STATUS["text"] = f"{_short(obj.name)}: rebuilding thin part {ri + 1} (tail, horn...)"
                    ok3 = yield from _qr_part(piece, quads, args, timeout)
                    if ok3:
                        rescue.fuse(obj, piece, plug)
                        rescued += 1
                    # the remesher swaps the piece's mesh (and frees the old one): look both up by name
                    mesh_names = {piece.data.name}
                    bpy.data.objects.remove(piece)
                    for name in mesh_names:
                        m = bpy.data.meshes.get(name)
                        if m is not None and m.users == 0:
                            bpy.data.meshes.remove(m)
                d1 = rescue.mesh_defects(obj.data)
                if rescued and (d1[0] > defects0[0] or d1[1] > defects0[1]):
                    _replace_mesh(obj, before_rescue.copy())   # it made openings: undo it
                    rescued = 0
                    shape["rescue_undone"] = True
                if rescued:
                    refined, shape = shape["refined"], shape_loss(backup, obj.data, tol)
                    shape["refined"], shape["rescued"] = refined, rescued
                    used = "quadremesher(rescued)"
            if (shape["lost_ratio"] >= max_lost and obj.get("forge_symmetry_x") and not shape.get("rescued")
                    and not mirror):                             # never override the director's side
                # last resort: the thin-part rebuild could not bring it back. A run WITHOUT
                # mirroring (it re-rolls the whole mesh: the mirrored face is usually better,
                # which is why this comes last)
                obj["forge_symmetry_x"] = False
                keep = keep_tmp(obj.data.copy())
                _replace_mesh(obj, qr_in.copy())
                STATUS["text"] = f"{_short(obj.name)}: shape lost while mirrored, Quad Remesher without mirror"
                ok2 = yield from _qr_part(obj, target, args, timeout)
                if ok2:
                    bpy.data.meshes.remove(keep)
                    _fit()
                    flags = {k2: shape.get(k2) for k2 in ("detail_only", "rescue_undone")}
                    shape = shape_loss(backup, obj.data, tol)
                    shape["refined"], shape["rescued"] = 1, 0
                    shape.update({k2: v2 for k2, v2 in flags.items() if v2})
                    used = "quadremesher(no-mirror)"
                else:
                    _replace_mesh(obj, keep)
        if not ok:
            _replace_mesh(obj, (full_backup or backup).copy())
            for _k, pme, _p in split_pieces:      # the fallback keeps the whole original
                if pme.users == 0:
                    bpy.data.meshes.remove(pme)
            split_pieces = []
            obj["forge_symmetry_x"] = False       # (the original is not the mirrored body)
            used = "quadremesher-failed>" + _retopo_part(obj, budget, "quadremesher", _opts(args))
        # the surface each point was fitted to (forge_fit_src, read by the fix tools): the body
        # as the remesher got it - made symmetric from the kept side, or the original as it is
        # (no mirror, or the fallback, which remeshes the whole unmirrored original). Cut-off
        # parts and the weld band are written where they are fitted (below, rescue._bridge)
        _dens.write_fit_src(obj.data, _dens.FIT_MIRRORED if ok and mirror and side in SIDES else _dens.FIT_WHOLE)
        if ok and split_pieces:
            # the lids that closed the cuts are not on the original: points fitted to a lid
            # have no fit record (0: the fix tools pin them and do not judge them)
            _unfitted(obj.data, backup, _lid_faces(backup), fit["tree"])
        piece_fallbacks: list = []
        joints: list = []
        if ok and not fit["fitted"]:
            _cap()                                        # (not fitted: reduced here, still mirrored)
            _mark()
        if ok and not fit["fitted"] and args.get("carve", True):
            from .density import carve, source_tree       # rescued / unfitted result: carve only
            fit["carve"] = carve(obj.data, backup, fit["tree"] or source_tree(backup))
        if fit["capped"]:
            # the body alone was over its share: reduced before its fit (_cap). Once a part is
            # joined to it nothing is decimated (a collapse there crumples the joint)
            used += "+decimate"
        if ok and split_pieces:
            from .density import conform
            part_names = dict((full_backup or backup).get("forge_split_names") or {})
            trees: dict = {}                          # (the capped body's tree, once for all parts)
            for (k, pme, plug), quads in zip(split_pieces, settle()):
                src = pme.copy()
                piece = bpy.data.objects.new(f"{obj.name}_part{k}", pme)
                piece.matrix_world = obj.matrix_world.copy()
                piece["forge_rescue"] = True
                for col in obj.users_collection:
                    col.objects.link(piece)
                piece["forge_symmetry_x"] = False
                _at(_part_words(k, part_names.get(str(k), "")))
                STATUS["text"] = f"{_short(obj.name)}: thin part {k} on its own (tail...)"
                okp = yield from _qr_part(piece, quads, args, timeout)
                if okp:
                    conform(piece.data, src, relax=1)
                else:
                    # no Quad Remesher result: Blender's own quad remesher, then a reduced copy
                    _replace_mesh(piece, src.copy())
                    how = _retopo_part(piece, quads * 2, "quadriflow", _opts(args))
                    if how != "decimate" and not _same_place(src, piece.data):
                        _replace_mesh(piece, src.copy())
                        _decimate(piece, quads * 2)
                        how = "decimate"
                    piece_fallbacks.append({"quadriflow": "QuadriFlow", "voxel_quadriflow": "voxel + QuadriFlow",
                                            "decimate": "a reduced copy"}.get(how, "the cut piece as it was"))
                for a in list(piece.data.color_attributes):   # no detail-map colours on the result
                    piece.data.color_attributes.remove(a)
                _dens.write_fit_src(piece.data, _dens.FIT_PART + int(k))   # (fitted to its own piece)
                _unfitted(piece.data, src, _plug_faces(src))     # (its plug, hidden in the body, is not)
                STATUS["text"] = f"{_short(obj.name)}: joining thin part {k} to the body"
                yield 0.05
                info: dict = {}
                _rescue.weld(obj, piece, src, backup, full_backup or backup, info, trees)
                joints.append({"part": k, "joint": info.get("joint", "attached"), "loops": info.get("loops", []),
                               "name": str(part_names.get(str(k), ""))})
                for key in ("rung", "tried", "sunk", "plug_out"):         # (the weld ladder's outcome)
                    if info.get(key):
                        joints[-1][key] = info[key]
                if info.get("rung") == "W4":
                    # not joined, and its own shell would show: the director's decision. Twice the
                    # triangles make every quad edge 1/sqrt(2) as long - the joint band's chord
                    # across the root's fold half as deep, the body's opening nearer the part's ring
                    joints[-1]["raise_to"] = int(-(-2 * int(args["target_tris"]) // 1000) * 1000)
                if info.get("folds_near"):
                    joints[-1]["folds_near"] = int(info["folds_near"])
                shows = float(src.get("forge_plug_shows", 0.0))
                if info.get("joint", "attached") != "welded" and shows > _rescue.PLUG_SHOWS:
                    joints[-1]["plug_shows"] = round(shows, 3)        # (its hidden root is not all hidden)
                names = {piece.data.name, src.name}
                bpy.data.objects.remove(piece)
                for n in names:
                    m = bpy.data.meshes.get(n)
                    if m is not None and m.users == 0:
                        bpy.data.meshes.remove(m)
            used += f"+{len(split_pieces)} part(s) separate"
        rebuilt: list = []
        if ok and mirror and rb_pieces:
            # the mirrored body is done: each part taken off is remeshed on its own and joined
            # back down its ladder (_join_part); a part never unmirrors the body, never is lost
            trees: dict = {}
            names_rb = {k: n for k, _r, n in rebuild}
            for (k, pme, plugs, region), q in zip(rb_pieces, rb_settle()):
                _at(_part_words(k if k < RB_CUT else k % RB_CUT, names_rb.get(k, "")))
                rec = yield from _join_part(obj, k, pme, plugs, region, q, args, timeout, backup, full_backup,
                                            budget, keep_tmp, trees, uncut=k in uncut, twin=k >= RB_TWIN)
                rec["name"] = names_rb.get(k, "")
                rebuilt.append(rec)
            used += f"+{len(rebuilt)} part(s) rebuilt"
        rb_auto: list = []
        if ok and side == "auto" and not mirror and rb_ids is not None and obj.get("forge_symmetry_x") \
                and args.get("shape_check", True):
            # Symmetry 'auto': the remesher mirrored the body by itself, the fit and the
            # thin-part rescue put the one-sided details back. A planned part still lost (a
            # share of it missing, _rebuild_lost) is rebuilt the same way; kept only when every
            # check passes and the part comes out closer to the original, else the mesh stays
            _at("a part the remesh lost")
            rb_auto = yield from _rebuild_lost(obj, rb_ids, full_backup or backup, args, timeout, budget,
                                               keep_tmp)
            for j in rb_auto:
                j["name"] = str(dict((full_backup or backup).get("forge_rebuild_names") or {}).get(str(j["part"]), ""))
            if any(j.get("kept") for j in rb_auto):
                used += f"+{sum(1 for j in rb_auto if j.get('kept'))} part(s) rebuilt"
        crease = {}
        if ok and args.get("carve", True):
            from .density import crease_kept
            crease = crease_kept(backup, obj.data)
        bpy.data.meshes.remove(backup)
        if full_backup is not None:
            bpy.data.meshes.remove(full_backup)
        if abs(shift) > 1e-6:
            from mathutils import Matrix
            obj.data.transform(Matrix.Translation((shift, 0.0, 0.0)))
            obj.data.update()
        _finish_part(obj, budget, used, before, report, True,
                     joined=bool(split_pieces) or bool(rebuilt) or any(j.get("kept") for j in rb_auto),
                     mirrored=bool(ok and obj.get("forge_symmetry_x")))
        r = report[obj.get(C.PART_PROP)]
        if rebuilt or rb_auto:
            r["rebuilt"] = rebuilt + rb_auto
        if joints:
            r["joints"] = joints
            bad = [j["joint"] for j in joints if j["joint"] != "welded"]
            r["joint"] = bad[0] if bad else "welded"
            if len(joints) == 1:
                r["joint_loops"] = joints[0]["loops"]
        # final gate: a game mesh must be closed. Small leftovers (doubles on a seam, a stray
        # point, a little hole) are tidied; anything bigger is reported and can be shown
        # (faces lying on each other and doubled points count too: the bake, the skinning
        # and UVgami - which puts UVs back by position - all need every face in its own place)
        def stacked():
            return int(_rescue.stacked_faces(obj.data).sum()) + int(_rescue.doubled_points(obj.data).sum())
        d = _rescue.mesh_defects(obj.data)
        st = stacked()
        if any(d) or st:
            fixed = _rescue.tidy(obj.data)
            if any(fixed.values()):
                r["tidied"] = fixed
            d = _rescue.mesh_defects(obj.data)
            st = stacked()
        r["open_edges"], r["bad_edges"], r["loose"] = int(d[0]), int(d[1]), int(d[2])
        r["stacked"] = st
        # what the fix tools need to reproduce the fit: the mirror (the kept side and the plane,
        # x = x0 in the part's own space) and the new mesh exactly as Step 4 left it
        r["fit_target"] = {"mirror": kept if ok and mirror and side in SIDES else "", "x0": float(shift), "side": side}
        if mirror_rec is not None:
            r["mirror_side"] = dict(mirror_rec, used=mirror_rec["used"] if ok and mirror else "")
        r["low_fp"] = _dens.low_fp(obj.data)
        r["separate_parts"] = len(split_pieces)
        if piece_fallbacks:
            r["piece_fallbacks"] = piece_fallbacks
        if split_report:
            r["split_kept"] = [f"{split_names[str(k)]}: {why}" if k and split_names.get(str(k)) else why
                               for k, why in split_report]
        if crease or fit["carve"]:
            report[obj.get(C.PART_PROP)]["creases"] = {**crease, "carved_tris": fit["carve"].get("added", 0)}
        if shape is not None:
            report[obj.get(C.PART_PROP)]["shape"] = {
                "lost_pct": round(100 * shape["lost_ratio"], 2), "max_gap_pct": round(100 * shape["max_rel"], 2),
                "face_lost_pct": round(100 * shape.get("face_lost", 0.0), 2),
                "refined": shape["refined"], "rescued": shape.get("rescued", 0),
                "detail_only": bool(shape.get("detail_only")), "rescue_undone": bool(shape.get("rescue_undone"))}
    finally:
        for name in temp:
            m = bpy.data.meshes.get(name)
            if m is not None and m.users == 0:
                bpy.data.meshes.remove(m)


