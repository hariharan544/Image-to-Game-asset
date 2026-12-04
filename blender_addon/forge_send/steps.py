"""Steps 4-9 of the in-Blender workflow (no UI). Each run_* returns a result dict or a
generator (it yields seconds to wait while an add-on engine works, then returns the dict);
stages_ui drives generators from a timer.

The mesh work reuses the pipeline's tested stage code (forge_bpy): a copy is installed
inside this add-on by `forge install-blender-addon`; in the repository it is imported
from blender_scripts/.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import bpy
from mathutils import Vector

from . import geometry as G


STATUS = {"text": ""}          # progress text of add-on side jobs (export...)


def fb():
    """The forge_bpy package (installed copy first, then the repository)."""
    try:
        from . import forge_bpy                     # noqa: F401
        return sys.modules[__package__ + ".forge_bpy"]
    except ImportError:
        root = Path(__file__).resolve().parents[2] / "blender_scripts"
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        import forge_bpy
        return forge_bpy


def _mod(name: str):
    import importlib
    pkg = fb()
    return importlib.import_module(f"{pkg.__name__}.{name}")


def C():
    return _mod("common")


def has_addon_op(path: str) -> bool:
    return _mod("addon_trial").has_op(path)


# ----------------------------------------------------------------------------- files

def work_dir() -> Path:
    """<blend folder>/<blend name>_forge - textures, exports, Tripo round trips."""
    if not bpy.data.filepath:
        raise RuntimeError("Save the .blend file first (Ctrl+S): textures and exports go next to it")
    p = Path(bpy.data.filepath)
    d = p.parent / f"{p.stem}_forge"
    d.mkdir(parents=True, exist_ok=True)
    return d


def asset_name() -> str:
    name = Path(bpy.data.filepath).stem if bpy.data.filepath else "asset"
    return C().safe_name(name).lower()


# ----------------------------------------------------------------------------- objects

def parts():
    return G.mesh_parts(bpy.context.scene)


def lows():
    return C().meshes_with_role("low")


def body_low():
    return next((o for o in lows() if G.kind(o) == "body"), None)


def _clear(role: str) -> None:
    for o in list(C().objects_with_role(role)):
        me = o.data if o.type == "MESH" else None
        bpy.data.objects.remove(o)
        if me is not None and me.users == 0:      # (a low can be a multi-million copy)
            bpy.data.meshes.remove(me)


def clear_rig() -> None:
    c = C()
    for o in list(bpy.data.objects):
        if o.type == "ARMATURE" and (o.get(c.ROLE_PROP) == "rig" or o.get("forge_arp") or o.get("forge_arp_helper")
                                     or o.get("forge_ref_rig")):
            bpy.data.objects.remove(o)
    for o in lows():
        for m in [m for m in o.modifiers if m.type == "ARMATURE"]:
            o.modifiers.remove(m)
        mw = o.matrix_world.copy()
        o.parent = None
        o.matrix_world = mw
        o.vertex_groups.clear()


# ----------------------------------------------------------------------------- step 4: retopology

def prepare_retopo(only=None, mirror: bool = True) -> list:
    """Approved parts become the hidden 'high' sources; fresh copies become the 'low' meshes.
    only: part names to redo; every other part keeps the new mesh it already has. mirror=False
    (a vehicle: both sides are kept) skips measuring how symmetric each part is."""
    c = C()
    clear_rig()
    _clear("lod")
    if only:
        for o in list(lows()):
            if o.get(c.PART_PROP) in only:
                me = o.data
                bpy.data.objects.remove(o)
                if me.users == 0:
                    bpy.data.meshes.remove(me)
    else:
        _clear("low")
    try:
        _mod("retopo").cleanup_jobs()             # first: retires the jobs of removed results
    except Exception:                             # noqa: BLE001
        pass
    # leftovers of a run that stopped half-way (rescue pieces, Quad Remesher results)
    for o in list(bpy.data.objects):
        if o.get("forge_rescue") or "_rescue" in o.name or o.name.startswith("Retopo_") \
                or o.get("forge_cage") or o.get("forge_qr_proxy"):
            bpy.data.objects.remove(o)
    for mod in ("retopo", "bake"):
        try:
            _mod(mod).STATUS["text"] = ""
        except Exception:                             # noqa: BLE001
            pass
    STATUS["text"] = ""
    if only:                                   # (parts not redone keep their fixes)
        _clear_fixes_of(only)
    else:
        clear_fixes()
    low_col = c.get_collection(c.LOW_COLLECTION)
    out = []
    ps = parts()
    for p in ps:
        p.location.x = 0.0                     # "Compare with original" may have moved it aside
    bpy.context.view_layer.update()            # matrix_world must see that before bounds are read
    for p in ps:
        part = c.safe_name(p.name)
        if only and part not in only:
            continue
        p[G.ROLE] = G.kind(p) or "prop"        # keep body/prop before forge_role becomes "high"
        p[c.PART_PROP] = part
        p[c.ROLE_PROP] = "high"
        low = c.duplicate(p, f"{part}_low")
        c.move_to_collection(low, low_col)
        low[c.ROLE_PROP] = "low"
        low[c.PART_PROP] = part
        low[G.ROLE] = p[G.ROLE]
        # mirror symmetry only for parts centred on the body's middle AND really symmetric;
        # never when the caller keeps both sides (a vehicle's hard-surface Step 4)
        sym, asym = auto_mirror(p) if mirror else (False, 1.0)
        low["forge_asymmetry"] = round(asym, 4)
        low["forge_symmetry_x"] = sym
        p.hide_set(True)
        out.append(low)
    return out


def ensure_detail_maps(strength: float, recompute: bool = False) -> int:
    """Detail map on every original part (kept on it: the director may paint over it)."""
    dens = _mod("density")
    n = 0
    for p in parts():
        me = p.data
        if recompute or dens.QR_ATTR not in me.color_attributes:
            factor = None
            if G.kind(p) == "body" and strength > 0:
                # spend the budget where it matters: face, hands, joints more; belly, back less
                try:
                    J = _mod("joints").estimate(p)
                    V = _mod("joints")._verts(p)
                    factor, lab, _names = dens.region_factors(V, J)
                    factor = factor ** strength
                    # the shape check is stricter on the face (label 1 = head)
                    import numpy as np
                    dens.write_strict(me, np.where(lab == 1, 0.35, 1.0))
                except Exception as exc:              # noqa: BLE001
                    print(f"[forge] region weights skipped: {exc}")
            dens.write_qr_density(me, dens.detail_score(me), strength, make_active=False, factor=factor)
            n += 1
    return n


RIGID_EDGE_FACTOR = 0.7     # rigid parts (horns): edges up to 1.4x longer, about half the quads


def _horn_radius(co_w, regions) -> tuple:
    """Per vertex: the distance to its horn's axis (inf off the horns) and which horn it is on
    (-1 = none). Returns (radius, horn id, horn names)."""
    import numpy as np
    r = np.full(len(co_w), np.inf)
    hid = np.full(len(co_w), -1, np.int32)
    names = []
    for a, m in regions:
        if a["kind"] != "horn" or not m.any():
            continue
        chain = np.asarray(a["chain"], np.float64)
        pts = co_w[m]
        rr = np.full(len(pts), np.inf)
        for c0, c1 in zip(chain[:-1], chain[1:]):           # distance to the part's axis
            d = c1 - c0
            t = np.clip(((pts - c0) @ d) / max(float(d @ d), 1e-12), 0.0, 1.0)
            rr = np.minimum(rr, np.linalg.norm(pts - (c0 + t[:, None] * d), axis=1))
        r[m] = np.minimum(r[m], rr)
        hid[m] = len(names)
        names.append(a["name"])
    return r, hid, names


def _rigid_factors(p, me, have, r, budget: int) -> tuple:
    """Edge factor per vertex for rigid parts (horns, where r is finite): fewer quads, as they
    never bend - but never so few that a face cuts the part's curve by more than half the bake
    cage's margin. A face of edge e on a curve of radius r sits e^2 / (8 r) inside it (the
    sagitta); past half the margin the bake rays start inside the original (dark stains at horn
    roots). The detail map's own value `have` is never raised. Without a budget the edge length
    is unknown: the plain rigid factor. Returns (factor, raised): raised marks the vertices
    where the curve kept the factor above the plain rigid factor."""
    import numpy as np
    fac = np.minimum(have, RIGID_EDGE_FACTOR)
    raised = np.zeros(len(have), bool)
    horn = np.isfinite(r)
    if budget <= 0 or not horn.any():
        return fac, raised
    # the edge length Quad Remesher aims for at factor 1 on this part: its share of the budget
    # spread over its surface, weighted by the detail map (factor f = f^2 the quads)
    nv, nf, nl = len(me.vertices), len(me.polygons), len(me.loops)
    farea = np.empty(nf, np.float32)
    me.polygons.foreach_get("area", farea)
    sc = float(np.prod(np.abs(np.array(p.matrix_world.to_scale()))) ** (2.0 / 3.0))
    lv = np.empty(nl, np.int32)
    me.loops.foreach_get("vertex_index", lv)
    lt = np.empty(nf, np.int32)
    me.polygons.foreach_get("loop_total", lt)
    varea = np.bincount(lv, weights=np.repeat(farea * sc / np.maximum(lt, 1), lt), minlength=nv)
    areas = {}
    for q in parts():
        qa = np.empty(len(q.data.polygons), np.float32)
        q.data.polygons.foreach_get("area", qa)
        areas[q.name] = float(qa.sum()) * float(np.prod(np.abs(np.array(q.matrix_world.to_scale()))) ** (2.0 / 3.0))
    own = max(float(varea.sum()), 1e-12)
    tris = max(budget * own / max(sum(areas.values()), own), MIN_TRIS_PER_PART)
    edge = float(np.sqrt(2.0 * float((varea * have ** 2).sum()) / tris))
    co = np.empty(nv * 3, np.float32)
    me.vertices.foreach_get("co", co)
    mw = np.array(p.matrix_world)
    co_w = co.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]
    diag = float(np.linalg.norm(co_w.max(axis=0) - co_w.min(axis=0)))
    sag = 0.5 * _mod("bake").CAGE_FLOOR_REL * diag            # half the cage's margin
    longest = 2.0 * np.sqrt(np.maximum(r[horn], 1e-9) * sag)  # edge whose sagitta is `sag`
    capped = np.minimum(have[horn], np.maximum(RIGID_EDGE_FACTOR, edge / longest))
    raised[horn] = capped > fac[horn] + 1e-6
    fac[horn] = capped
    return fac, raised


def _horn_label(raised, budget: int) -> str:
    """The plan's words for a horn: 'too curved' only when the curve test ran (a budget is
    known) and actually kept most of the horn above the plain rigid factor."""
    if budget > 0 and len(raised) and raised.mean() > 0.5:
        return "rigid, but too curved for fewer quads"
    return "rigid, fewer quads"


def _paint_horns(p, me, have, r, hid, names, budget: int, plan: dict) -> None:
    """Paint the horns' factors on the detail map, label them in the plan, and remember what was
    painted for which budget (so a later budget can redo the curve limit, _replan_horns)."""
    import numpy as np
    dens = _mod("density")
    fac, raised = _rigid_factors(p, me, have, r, budget)
    horn = hid >= 0
    dens.boost(me, horn, rings=0, edge_factor=fac)
    idx = np.nonzero(horn)[0]
    for i, name in enumerate(names):
        plan[name] = _horn_label(raised[hid == i], budget)
    me["forge_horn_plan"] = {"nv": len(me.vertices), "budget": int(budget), "names": list(names),
                             "idx": idx.tolist(), "hid": hid[idx].tolist(), "r": r[idx].tolist(),
                             "base": have[idx].tolist(), "fac": fac[idx].tolist()}


def _replan_horns(p, me, budget: int, plan: dict) -> bool:
    """The horns' curve limit depends on the face size the budget gives; when the budget has
    changed since the plan was made, the horn factors are made again for it - unless the
    director has painted over the horns since (their paint wins). True when repainted."""
    import numpy as np
    hp = me.get("forge_horn_plan")
    if (budget <= 0 or hp is None or int(hp.get("budget", 0)) == int(budget)
            or int(hp.get("nv", -1)) != len(me.vertices) or not len(hp.get("idx", []))):
        return False
    dens = _mod("density")
    idx = np.asarray(hp["idx"], np.int64)
    now = dens.vertex_factors(me)
    if np.abs(now[idx] - np.asarray(hp["fac"], np.float64)).max() > 0.05:
        return False                                  # painted over since: left as it is
    have = now.copy()
    have[idx] = np.asarray(hp["base"], np.float64)
    r = np.full(len(have), np.inf)
    r[idx] = np.asarray(hp["r"], np.float64)
    hid = np.full(len(have), -1, np.int32)
    hid[idx] = np.asarray(hp["hid"], np.int32)
    _paint_horns(p, me, have, r, hid, list(hp["names"]), budget, plan)
    return True


IGNORED = "ignored: "      # a plan entry the limb guard refused: it looked like a part, it is not one


def _mirror_keeps(arr, m, thick: float, co=None) -> bool:
    """The mirror leaves this region as it is: for most of it the mirror image lies on the
    surface, the region itself included (a pair of legs found as one region, a centred piece).
    co: the points in the frame the run mirrors in (_mirror_frame); arr.co when not given."""
    import numpy as np
    parts_mod = _mod("parts")
    co = arr.co if co is None else co
    idx = np.nonzero(m)[0]
    idx = idx[:: max(1, -(-len(idx) // 4000))]
    if not len(idx):
        return True
    cell = max(float(thick), 2.0 * arr.edge_len)
    return float(parts_mod.mirror_found(co, co[idx], cell).mean()) > 0.5


def _held_sides(arr, m, thick: float, co=None) -> dict:
    """The halves holding what the mirror would copy or delete of this region (parts.
    mirror_sides, on the points _mirror_keeps samples, within the same cell, in the same frame)."""
    import numpy as np
    co = arr.co if co is None else co
    idx = np.nonzero(m)[0]
    idx = idx[:: max(1, -(-len(idx) // 4000))]
    return _mod("parts").mirror_sides(co, co[idx], max(float(thick), 2.0 * arr.edge_len))


def _mirror_frame(p, me, arr, mirror: bool):
    """The plan's points in the frame the run mirrors in, so the plan's 'the mirror keeps,
    copies or deletes this' is the run's: for a side asked, across the body's own middle
    (density.mirror_plane, as the run measures it on the part's mesh, taken to world X - a body
    standing a little off X = 0 is mirrored across its middle, not across X = 0); Symmetry
    'auto' leaves the mirror to the remesher, across the part's X = 0 (arr.co as it is)."""
    import numpy as np
    dens = _mod("density")
    if not (mirror and dens.straddles_middle(me)):
        return arr.co
    x0 = float(dens.mirror_plane(me))
    x0w = float((np.array(p.matrix_world) @ np.array([x0, 0.0, 0.0, 1.0]))[0])
    co = arr.co.copy()
    co[:, 0] -= x0w
    return co


# Every one-sided part is taken off before the mirror and joined back after it (retopo): a part
# never stops the mirror. One with a clean cut is cut at its root (forge_split); every other one
# (no clean cut, a cut the limb guard refused, a raised one-sided bump) is cut out of the body
# where the mirror would copy it and rebuilt from the unmirrored original (forge_rebuild). Only
# the body itself, its parts off, not symmetric in shape or pose (retopo.body_asymmetry) keeps
# it unmirrored - said in one row, for a side asked and for Symmetry 'auto' alike.
REBUILT_ROW = "with the body (no clean cut): rebuilt after the mirror"
KEPT_ROW = "with the body (no clean cut): the mirror keeps it"
TWIN_ROW = "with the body (one of a pair, its twin differs)"
BUMP_ROW = "one-sided, rebuilt after the mirror"
TWIN_REBUILT_ROW = "its twin differs: both rebuilt after the mirror"
BODY_ROW = "the body"                  # the plan's row for the body itself, when not mirrored


def plan_for(side: str) -> str:
    """What a parts plan is made for: 'side' (left or right asked), 'auto' (Symmetry auto: the
    body is mirrored when it is symmetric once its one-sided parts are off) or 'none'."""
    return "side" if side in ("left", "right") else "auto" if side == "auto" else "none"


def _vertex_area(me):
    """Each vertex's share of the surface (a third / quarter of each face round it)."""
    import numpy as np
    fa = np.empty(len(me.polygons), np.float64)
    me.polygons.foreach_get("area", fa)
    lt = np.empty(len(me.polygons), np.int64)
    me.polygons.foreach_get("loop_total", lt)
    lv = np.empty(len(me.loops), np.int64)
    me.loops.foreach_get("vertex_index", lv)
    return np.bincount(lv, weights=np.repeat(fa / np.maximum(lt, 1), lt), minlength=len(me.vertices))


def auto_mirror(p) -> tuple:
    """Symmetry 'auto' for an original part: (Quad Remesher mirrors it, its asymmetry). Only a
    part centred on the body's middle AND really symmetric is mirrored: otherwise the remesher
    copies one-sided details (a notch in one ear) to the other side. Mostly symmetric (a notch
    in one ear, a scar): remeshed symmetric for even topology, then the fit to the original puts
    the one-sided details back."""
    lo, hi = G.world_bounds(p)
    size = max(hi - lo)
    centred = abs((lo.x + hi.x) / 2) < 0.02 * size
    asym = _mod("density").asymmetry(p.data) if centred else 1.0
    return bool(centred and asym < 0.10), asym


def plan_parts(recompute: bool = False, side: str = "", paint: bool = True, budget: int = 0) -> dict:
    """The parts plan, made ONCE and used by the run (what the director sees is what runs):
    - thin parts without a twin (tail, antenna, trunk) are cut at their neck and remeshed on
      their own, then joined back (welded into one skin where the joint comes out clean);
    - for a mirrored body (a side asked, or Symmetry 'auto'), EVERY one-sided part is taken off
      before the mirror and joined back after it, on either half, at any size: one with a clean
      cut is cut the same way; any other (no clean cut - it rests against a leg -, a cut the
      limb guard refused, a raised one-sided bump) is cut out of the body and rebuilt from the
      unmirrored original after the mirror (forge_rebuild). A part never stops the mirror; its
      own mirror image (a fin on the middle line, read across the plane the run mirrors in) is
      left as it is. Pairs in another pose are not parts;
    - only the body itself, its parts off, not symmetric in shape or pose (a turned head, a
      bent pose: retopo.body_asymmetry) is left unmirrored, said in one row
      (forge_mirror_blocked). In Symmetry 'auto' the mirror-only cuts then go: nothing is cut
      for a mirror that does not happen;
    - thick rigid parts (horns) get fewer quads, as far as their curve allows (the root keeps
      the body's density); ears stay with the body;
    - the limb guard has the last word on every one of them: a region it refuses for what the
      plan would do with it (a cut, a lighter paint or a part's name, for a region that reaches
      the ground, lies across a leg, runs across the body, is too big or is the body) is not a
      part. It is not cut, painted or kept apart, and is listed as ignored with the reason; the
      body's own measure decides the mirror over it.
      The guard changes nothing but what it refuses: every region the finder reported, refused
      or not, still takes the face's strict tolerance off itself (forge_strict back to 1 over
      the region and 3 rings round it, as before the guard), so no refusal adds crease carving
      or a stricter shape check where the joint guess put the face on a leg or the body.
    Stored on the body mesh (forge_split + forge_rebuild + forge_plan); the panel lists it in
    Step 4."""
    import numpy as np
    dens = _mod("density")
    parts_mod = _mod("parts")
    retopo = _mod("retopo")
    out = {}
    for p in parts():
        if G.kind(p) != "body":
            continue
        me = p.data
        mirror = side in ("left", "right")
        made_for = plan_for(side)
        if (not recompute and dens.SPLIT_ATTR in me.attributes and "forge_plan" in p
                and str(me.get("forge_plan_for", "")) == made_for):
            plan = dict(p["forge_plan"])         # (an EMPTY plan is a plan too)
            if _replan_horns(p, me, budget, plan):
                p["forge_plan"] = plan
            return plan
        first_plan = "forge_plan_for" not in me and "forge_plan_mirror" not in me
        arr = parts_mod.MeshArrays(me)
        arr.to_world(np.array(p.matrix_world))   # the same space the parts were measured in
        mirrored = made_for != "none" and dens.straddles_middle(me)
        mco = _mirror_frame(p, me, arr, mirrored)    # (... and the frame the run mirrors in)
        # the limb ends a cut may never take, worked out once for every region of this plan
        terms = _mod("rings").limb_ends(arr)
        J = _mod("joints").estimate(p)
        apps = _mod("appendages").from_object(p, J, terminals=terms)
        ids = np.zeros(len(me.vertices), np.int32)
        names: dict = {}                         # part id -> its name (the panel names it so)
        k = 0
        regions = []
        guard = _mod("limb_guard").Guard(arr=arr)    # measured once, asked for every region
        found = np.zeros(len(me.vertices), bool)     # every region the finder reported
        rm: list = []
        not_cut: list = []                       # masks the mirror test must not cut again below
        rebuilds: list = []                      # (name, mask): cut out and rebuilt after the mirror
        mirror_only = np.zeros(len(me.vertices), bool)   # cut only for the mirror (dropped if none)

        def twin_root(ring) -> bool:
            if not rm:                          # (the ring mesh: once, when first needed)
                rm.append(_mod("rings").Mesh.of(arr))
            return parts_mod.twin_root(rm[0], ring)

        def to_rebuild(m) -> tuple:
            """(the region a rebuild may take, '') or (None, why): the guard's word on it as a
            part; one that only reaches into a limb end's zone is taken without that zone (the
            rest stays with the limb)."""
            ok, why = guard.check(m, "part")
            if ok:
                return m, ""
            t = guard.off_ends(m)
            if t.any() and not np.array_equal(t, m) and guard.check(t, "part")[0]:
                return t, ""
            return None, why
        every: list = []                         # (name, mask) of every region found, refused or not
        for a in apps:
            m = np.zeros(len(me.vertices), bool)
            m[a["vert_idx"]] = True
            found |= m
            every.append((a["name"], m))
            thick = a.get("thickness", a["width"])
            twin = parts_mod.has_twin(arr, m, thick)
            one_sided = bool(a.get("thin") and not twin and a["kind"] not in ("ear", "horn"))
            # what the plan would do with it: cut it off, paint it lighter (a horn), or name it a
            # part (left with the body, or rebuilt when it has no clean cut). A leg found as a
            # part is not one; the plan keeps it with the body all the same
            what = "cut" if one_sided and a.get("cut_ok", True) else \
                "paint" if a["kind"] == "horn" else "part"
            ok, why = guard.check(m, what)
            if not ok and one_sided and what == "part" and mirrored:
                # one-sided with no clean cut, for a mirror: rebuilt without a limb end's zone
                t, _w = to_rebuild(m)
                if t is not None:
                    m, ok = t, True
            if not ok:
                # not a part: nothing is done to it, it stays with the body (the body's own
                # measure decides the mirror over it, and a raised one-sided piece of it is
                # rebuilt as a bump below)
                out[a["name"]] = IGNORED + why
                if one_sided:
                    not_cut.append(m)
                continue
            regions.append((a, m))
            # split only thin parts WITHOUT a twin; paired ears/horns stay with the mirrored
            # body, where they come out symmetric without extra seams near the face
            if one_sided and not a.get("cut_ok", True):
                # one-sided and thin, but no clean cut (it rests against a leg...): its own mirror
                # image (a fin on the middle line, a pair found as one region) is left as it is
                # by the mirror; any other is cut out and rebuilt after the mirror. _mirror_keeps
                # alone (most of it) is not enough here: a cape whose fold rests on one calf
                # mirrors onto itself for 96% and the mirror would still copy or delete the fold
                not_cut.append(m)
                held = _held_sides(arr, m, thick, mco)
                if _mirror_keeps(arr, m, thick, mco) and not any(held.values()):
                    out[a["name"]] = KEPT_ROW
                    continue
                rebuilds.append((a["name"], m))
                out[a["name"]] = REBUILT_ROW
            elif one_sided and twin_root(a.get("ring")):
                # one of a pair whose twin no longer matches it (an arm bent at the elbow): a
                # limb, never cut at its root; the body's own measure decides the mirror
                not_cut.append(m)
                out[a["name"]] = TWIN_ROW
            elif one_sided:
                k += 1
                ids[m & (ids == 0)] = k
                names[str(k)] = a["name"]
                out[a["name"]] = "separate (cut at its root)"
            elif a["kind"] == "horn":
                out[a["name"]] = "rigid, fewer quads"
            else:
                out[a["name"]] = "with the body"
        blocked = ""
        if mirrored:
            rep: list = []
            kept: list = []
            # a part whose cut was refused above is not cut again when found a second time
            # (grown wider by the mirror test: the hand with the sword)
            extra = parts_mod.one_sided_parts(me, taken=ids, arr=arr, report=rep, terminals=terms,
                                              refused=not_cut, kept=kept)
            for kk in [int(x) for x in np.unique(extra) if x > 0]:
                m = extra == kk
                name = next((a["name"] for a, am in regions if (am & m).sum() > 0.3 * m.sum()), f"part_{kk}")
                where = "left" if float(mco[m, 0].mean()) > 0 else "right"
                label = name if not name.startswith("part_") else f"part on the {where}"
                if guard.check(m, "cut")[0]:
                    out[name] = "separate: one-sided, cut off for the mirror"
                    ids[m & (ids == 0)] = kk
                    mirror_only |= ids == kk
                    names[str(kk)] = name
                    continue
                t, why = to_rebuild(m)
                if t is not None:
                    rebuilds.append((label, t))
                    out[label] = REBUILT_ROW
                else:
                    out[label] = IGNORED + why
            for m, why in kept:
                # one-sided, no clean cut found by the mirror test: rebuilt after the mirror
                if not m.any():
                    continue
                where = "left" if float(mco[m, 0].mean()) > 0 else "right"
                if why == parts_mod.TWIN_DIFFERS:
                    out[f"{where} side differs"] = TWIN_ROW[len("with the body ("):-1]
                    continue
                label = f"part on the {where}"
                t, gwhy = to_rebuild(m)
                if t is not None:
                    rebuilds.append((label, t))
                    out[label] = REBUILT_ROW
                else:
                    out[label] = IGNORED + gwhy
            for kind, c, why in rep:
                if kind == "pair":
                    out[f"{'left' if c[0] > 0 else 'right'} side differs"] = why
            me["forge_onesided_planned"] = True
        elif "forge_onesided_planned" in me:
            del me["forge_onesided_planned"]
        me["forge_plan_mirror"] = mirror
        me["forge_plan_for"] = made_for
        # every part to rebuild, then each raised one-sided bump not on a part (either half); the
        # body itself measured with all of them off: not symmetric, it is not mirrored
        rb_ids = np.zeros(len(me.vertices), np.int32)
        rb_names: dict = {}
        rb_cells: dict = {}

        def add_rebuild(name, m):
            j = len(rb_names) + 1
            take = m & (rb_ids == 0) & (ids == 0)
            if take.any():
                rb_ids[take] = j
                rb_names[str(j)] = name
                rb_cells[str(j)] = 2.0 * arr.edge_len / max(arr.size, 1e-30)   # (a share of the model's size)
        for name, m in rebuilds:
            add_rebuild(name, m)
        if mirrored:
            bumps, asym = retopo.mirror_plan(me, (ids > 0) | (rb_ids > 0), int(budget) or None,
                                             take=lambda m: to_rebuild(m)[0])
            for m, name in bumps:
                # a bump that is mostly a region the finder named (a tail resting on a leg, its
                # twin test fooled by the body under it) takes that name and row; each twin of a
                # pair of another shape (a horn and a stub) is one too, rebuilt with its pair
                row = TWIN_REBUILT_ROW if name.startswith("twin on the") else BUMP_ROW
                name = next((n for n, am in every if (am & m).sum() > 0.3 * m.sum() and n not in rb_names.values()
                             and n not in names.values()), name)
                add_rebuild(name, m)
                out[name] = row
            if not asym["symmetric"]:
                blocked = retopo.not_symmetric_words(asym)
                out[BODY_ROW] = f"NOT mirrored, {retopo.asym_reason(asym)}"
                for n_ in [n_ for n_ in out if n_.endswith(" side differs")]:
                    out[n_] = "kept as it is"            # (the body is not mirrored: no side is used)
                if made_for == "auto":
                    # Symmetry 'auto' cuts nothing for a mirror that does not happen
                    ids[mirror_only] = 0
                    names = {kk: v for kk, v in names.items() if (ids == int(kk)).any()}
                    rb_ids[:] = 0
                    rb_names, rb_cells = {}, {}
                    for n_ in list(out):
                        if out[n_] in (REBUILT_ROW, BUMP_ROW, TWIN_REBUILT_ROW,
                                       "separate: one-sided, cut off for the mirror"):
                            out[n_] = "with the body (not mirrored)"
        dens.write_rebuild(me, rb_ids, rb_names, rb_cells)
        if blocked:
            me["forge_mirror_blocked"] = blocked[:120]
        elif "forge_mirror_blocked" in me:
            del me["forge_mirror_blocked"]
        dens.write_split(me, ids)
        me["forge_split_names"] = names
        # rigid horns: half the quads (they never deform, only their shape matters)
        horn = np.zeros(len(me.vertices), bool)
        for a, m in regions:
            if a["kind"] == "horn":
                horn |= m
        if horn.any() and dens.QR_ATTR in me.color_attributes and (paint or first_plan):
            # only the horn itself: its root ring keeps the body's density (a coarse root makes
            # the bake rays start inside the original there). Only on a fresh map: re-planning
            # for another side must not wipe the director's paint
            r, hid, names = _horn_radius(arr.co, regions)
            _paint_horns(p, me, dens.vertex_factors(me), r, hid, names, budget, out)
        # face creases are carved on the FACE only: ear, horn and tail roots are not creases.
        # Over every region found, the guard's refusals included: a refused region keeps what
        # the plan did before the guard (the guard changes nothing but what it refuses)
        sa = me.attributes.get(dens.STRICT_ATTR)
        if sa is not None and found.any() and (paint or first_plan):
            sv = np.empty(len(me.vertices), np.float32)
            sa.data.foreach_get("value", sv)
            sv[dens._dilate(found, me, 3)] = 1.0
            sa.data.foreach_set("value", sv)
        p["forge_plan"] = out
    return out


def show_side(p, side: str) -> None:
    """Preview: the part as if made from its left (+X) or right side, mirrored ('' = original)."""
    m = p.modifiers.get("FORGE_side")
    if not side:
        if m is not None:
            p.modifiers.remove(m)
        return
    if m is None:
        m = p.modifiers.new("FORGE_side", "MIRROR")
    m.use_axis = (True, False, False)
    m.use_bisect_axis = (True, False, False)
    m.use_bisect_flip_axis = (side == "right", False, False)
    m.use_mirror_merge = True


def show_detail_map(on: bool) -> None:
    """Show the originals coloured by the detail map: red = more quads, cyan = fewer, white = normal."""
    dens = _mod("density")
    for p in parts():
        me = p.data
        if dens.QR_ATTR not in me.color_attributes:
            continue
        if on:
            p["forge_prev_color"] = me.color_attributes.active_color_name or ""
            me.color_attributes.active_color_name = dens.QR_ATTR
        else:
            prev = p.get("forge_prev_color", "")
            if prev and prev in me.color_attributes:
                me.color_attributes.active_color_name = prev
    new = lows()
    for p in parts():                     # with new meshes present the map view swaps them
        p.hide_set(bool(new) and not on)
    for o in new:
        o.hide_set(on)


def prepare_maps(detail: float, recompute: bool = False, side: str = "", budget: int = 0) -> int:
    """Detail map AND parts plan together, so the map the director sees (Show / Paint) is the
    map Quad Remesher gets: the plan paints the horns lighter on top of the detail map."""
    n = ensure_detail_maps(detail, recompute=recompute) if detail > 0 else 0
    # measure the parts where they are: "Compare with original" may have moved them aside
    moved = [(p, p.location.x) for p in parts() if p.location.x]
    for p, _x in moved:
        p.location.x = 0.0
    if moved:
        bpy.context.view_layer.update()
    try:
        fresh = recompute or n > 0
        plan_parts(recompute=fresh, side=side, paint=fresh, budget=budget)   # a fresh map needs the plan again
    except Exception as exc:                          # noqa: BLE001 - remeshing still works without
        print(f"[forge] parts plan failed: {exc}")
        for p in parts():
            if G.kind(p) == "body":
                p["forge_plan"] = {"parts plan failed": str(exc)[:80]}
    finally:
        for p, x in moved:
            p.location.x = x
        if moved:
            bpy.context.view_layer.update()
    return n


def best_side_job(detail: float, budget: int = 0):
    """Symmetry 'Best' as a job: the parts plan for a mirrored body first (its parts are taken
    off before the mirror: they are not measured), then retopo.best_side -> (side, why in plain
    words): the half with less surface noise."""
    body = G.body_of(parts())
    if body is None:
        return "left", ""
    if plan_needed("left"):
        STATUS["text"] = "finding the extra parts (tail, horns, ears...)"
        yield 0.1
        prepare_maps(detail, side="left", budget=budget)
    STATUS["text"] = "measuring which half is cleaner"
    yield 0.1
    try:
        return _mod("retopo").best_side(body.data, budget=int(budget) or None)
    finally:
        STATUS["text"] = ""


def plan_needed(side: str) -> bool:
    """The parts plan has to be (re)made: no plan yet, or the mirroring choice changed."""
    for p in parts():
        if G.kind(p) == "body":
            me = p.data
            return not (_mod("density").SPLIT_ATTR in me.attributes and "forge_plan" in p
                        and str(me.get("forge_plan_for", "")) == plan_for(side))
    return False


def prepare_maps_job(detail: float, recompute: bool = False, side: str = "", budget: int = 0):
    """prepare_maps as a job: the panel shows what is going on (on a dense AI mesh finding
    the parts takes a minute or two) and Stop works between the steps."""
    STATUS["text"] = "detail map + finding the extra parts (tail, horns, ears...)"
    yield 0.1
    n = prepare_maps(detail, recompute=recompute, side=side, budget=budget)
    STATUS["text"] = ""
    return n


def part_words(name) -> str:
    """A found part's name in plain words ('tail2' -> 'second tail'): appendages.plain_name."""
    return _mod("appendages").plain_name(name)


# what the limb guard refused: a leg, the body, a band across it, or too big for one part. The
# plan does nothing to it in Step 4 (it stays with the body); Step 8 may still rig a limb the
# body stands on (a tentacle) as a chain
IGNORED_HEAD = "Looked like a part but is not one (stays with the body):"


def plan_rows() -> list:
    """The parts plan as short panel lines, parts in plain words (read-only: safe in draw).
    What the limb guard refused comes last, under its own heading, each with its reason."""
    body = None
    for p in parts():
        if G.kind(p) == "body":
            body = p
    plan = dict(body.get("forge_plan", {})) if body is not None else {}
    groups: dict = {}
    for name, what in plan.items():
        groups.setdefault(str(what), []).append(str(name))
    rows = [f"{', '.join(part_words(n) for n in sorted(v))}: {k}" for k, v in sorted(groups.items())
            if not k.startswith(IGNORED)]
    gone = [f"{', '.join(part_words(n) for n in sorted(v))}: {k[len(IGNORED):]}" for k, v in sorted(groups.items())
            if k.startswith(IGNORED)]
    return rows + ([IGNORED_HEAD] + gone if gone else [])


MIN_TRIS_PER_PART = 300


def budget_split(budget: int, report_json: str) -> list:
    """How the Triangles budget divides between the parts: by surface area, like the run
    (props share the budget; they do not add to it). [(label, tris)], largest first; empty
    when the Step 3 report does not cover every part (read-only: safe in draw)."""
    import json
    try:
        rep = json.loads(report_json or "{}")
    except ValueError:
        return []
    ps = parts()
    areas = {p.name: rep.get(p.name, {}).get("area") for p in ps}
    if not ps or any(a is None for a in areas.values()):
        return []
    total = sum(areas.values()) or 1.0
    out = [("body" if G.kind(p) == "body" else p.name[:18],
            max(int(budget * areas[p.name] / total), MIN_TRIS_PER_PART)) for p in ps]
    return sorted(out, key=lambda x: -x[1])


def part_names(objs) -> list:
    """Forge part names of the given objects (new meshes or originals)."""
    c = C()
    out = []
    names = {c.safe_name(p.name): p for p in parts()}
    for o in objs:
        part = o.get(c.PART_PROP)
        if not part and o in names.values():
            part = c.safe_name(o.name)
        if part in names and part not in out:
            out.append(part)
    return out


def missing_lows() -> list:
    """Parts that have no new mesh yet (e.g. after redoing only some parts). A part a vehicle's
    Step 4 joined into the body's new mesh has one: the body's."""
    c = C()
    have = set()
    for o in lows():
        have.add(o.get(c.PART_PROP))
        have.update(c.joined_parts(o))
    return [c.safe_name(p.name) for p in parts() if c.safe_name(p.name) not in have]


def run_retopo(budget: int, use_qr: bool = True, detail: float = 0.8, symmetry: str = "auto", only=None,
               kind: str = "", gets_in: bool = False):
    if kind == "vehicle":
        # a vehicle (design 6.1, HS2): the whole car made again from its skin, each wheel its own
        # piece, both sides kept; no remesher, no detail map, no mirror. Always the whole car:
        # its parts become one body, so one part cannot be redone alone
        for p in parts():
            show_side(p, "")
        prepare_retopo(None, mirror=False)
        return _mod("retopo").run({"method": "vehicle", "target_tris": int(budget), "gets_in": bool(gets_in),
                                   "min_tris_per_part": MIN_TRIS_PER_PART})
    if use_qr:
        prepare_maps(detail, side=symmetry, budget=budget)
    for p in parts():                                  # a side preview must not reach the remesher
        show_side(p, "")
    prepare_retopo(only)
    if not (use_qr and detail > 0):              # no map: QR spreads quads by curvature only
        dens = _mod("density")
        for o in lows():
            a = o.data.color_attributes.get(dens.QR_ATTR)
            if a is not None:
                o.data.color_attributes.remove(a)
    args = {"method": "quadremesher" if use_qr else "quadriflow", "target_tris": int(budget),
            "symmetry": symmetry, "only": list(only or []),
            "min_tris_per_part": MIN_TRIS_PER_PART, "qr_timeout": 900, "shape_retries": 1}
    return _mod("retopo").run(args)


# Step 5's jobs. Compare engines puts every mesh back as it was, hidden or shown and selected or
# not, also on Stop: Stop must not show a part the director hid.
UV_JOB = "UV unwrap + pack"
UV_COMPARE_JOB = "comparing UV engines"
KEEPS_VISIBILITY = (UV_COMPARE_JOB, "looking for problems")     # (Find problems changes nothing)


def stop_cleanup(label: str = "") -> None:
    """After Stop: drop half-done pieces and results, show the original parts again (not after a
    job that puts visibility back itself: a part the director hid stays hidden)."""
    if "retopo" in label:
        undo_retopo()                     # a half-done retopology is of no use: start clean
    o = bpy.data.objects.get("FORGE_fix_before")   # (the fix box's Show before goes too)
    if o is not None:
        bpy.data.objects.remove(o)
    try:
        _mod("retopo").cleanup_jobs()     # first: retires the jobs of removed results
    except Exception:                     # noqa: BLE001
        pass
    for o in list(bpy.data.objects):
        if o.get("forge_rescue") or "_rescue" in o.name or o.name.startswith("Retopo_") \
                or o.get("forge_qr_proxy"):
            bpy.data.objects.remove(o)
    try:
        retopo = _mod("retopo")
        retopo.cleanup_jobs()
        retopo.STATUS["text"] = ""
    except Exception:                                 # noqa: BLE001
        pass
    if label not in KEEPS_VISIBILITY:
        new = lows()
        for p in parts():                 # with new meshes present the originals stay hidden
            p.hide_set(bool(new))
        for o in new:
            o.hide_set(False)
    try:                                  # back to normal viewport colours
        for area in bpy.context.screen.areas:
            if area.type == "VIEW_3D":
                area.spaces.active.shading.color_type = "MATERIAL"
    except (AttributeError, TypeError):
        pass


def mark_defects(me) -> int:
    """Select exactly the faults of a mesh (object mode; edit mode shows them): open edges,
    edges of 3+ faces, wire edges, stray points, faces lying on each other, doubled points."""
    import numpy as np
    rescue = _mod("rescue")
    ne, nv, nf = len(me.edges), len(me.vertices), len(me.polygons)
    le = np.empty(len(me.loops), np.int64)
    me.loops.foreach_get("edge_index", le)
    per_edge = np.bincount(le, minlength=ne)
    lv = np.empty(len(me.loops), np.int64)
    me.loops.foreach_get("vertex_index", lv)
    ev = np.empty(ne * 2, np.int64)
    me.edges.foreach_get("vertices", ev)
    ev = ev.reshape(-1, 2)
    e_sel = per_edge != 2
    f_sel = rescue.stacked_faces(me)
    v_sel = rescue.doubled_points(me)
    used = np.zeros(nv, bool)
    used[lv] = True
    v_sel |= ~used
    v_sel[ev[e_sel].ravel()] = True
    if f_sel.any():
        fs = np.empty(nf, np.int64)
        me.polygons.foreach_get("loop_start", fs)
        ft = np.empty(nf, np.int64)
        me.polygons.foreach_get("loop_total", ft)
        for i in np.flatnonzero(f_sel):
            v_sel[lv[fs[i]:fs[i] + ft[i]]] = True
    e_sel |= v_sel[ev[:, 0]] & v_sel[ev[:, 1]]
    me.vertices.foreach_set("select", v_sel)
    me.edges.foreach_set("select", e_sel)
    me.polygons.foreach_set("select", f_sel)
    me.update()
    return int(e_sel.sum())


def clay_lows() -> None:
    """Plain grey on the new meshes until the bake (the original's material would show the
    density colours and confuse)."""
    mat = bpy.data.materials.get("FORGE_clay") or bpy.data.materials.new("FORGE_clay")
    mat.diffuse_color = (0.62, 0.62, 0.62, 1.0)
    for o in lows():
        o.data.materials.clear()
        o.data.materials.append(mat)
        a = o.data.color_attributes.get("QR_Density")
        if a is not None:
            o.data.color_attributes.remove(a)


def _clear_fixes_of(only) -> None:
    try:
        fk = _mod("fixkit")
        for part in only:
            fk.clear_part(str(part))
        fk.clear_cache()
    except Exception:                                 # noqa: BLE001
        pass


def undo_retopo() -> None:
    clear_rig()
    _clear("lod")
    _clear("low")
    clear_fixes()
    for p in parts():
        p.location.x = 0.0
        p.hide_set(False)
        for k in (C().ROLE_PROP,):
            if k in p:
                del p[k]


# ----------------------------------------------------------------------------- step 5: UVs

def _uv_args(texture_size: int, use_uvpm: bool, use_uvgami: bool, engine: str = "AUTO",
             split: str = "AUTO", winner: str = "") -> dict:
    return {"packer": "uvpackmaster" if use_uvpm else "blender", "method": "angle_seams",
            "unwrapper": "uvgami" if use_uvgami else "blender",
            "texture_size": int(texture_size), "margin_px": 8, "uvpm_search_time": 3,
            "uvgami_engine": engine or "AUTO", "partuv_split": split or "AUTO", "uvgami_auto": winner or ""}


def run_uv(texture_size: int, use_uvpm: bool = True, use_uvgami: bool = True, engine: str = "AUTO",
           split: str = "AUTO", winner: str = ""):
    """engine: Step 5's Unwrap engine ('AUTO' or a UVgami engine id); winner: the engine that won
    Compare engines for this model (what Auto uses; OptCuts when there is none).
    The checker comes off first: it puts one material in every slot, so neither Forge nor UVgami
    would see where two materials meet (material seams would stay off). It comes back on after."""
    checker = checker_off()
    args = _uv_args(texture_size, use_uvpm, use_uvgami, engine, split, winner)
    try:
        rep = _mod("uv").run(args)
    except BaseException:
        _checker_back(checker)
        raise
    if not hasattr(rep, "__next__"):
        rep["uvgami"] = uvgami_status()
        _checker_back(checker)
        return rep

    def gen():
        try:                                  # (Stop closes the job: the checker comes back too)
            out = yield from rep
            out["uvgami"] = uvgami_status()
            return out
        finally:
            _checker_back(checker)
    return gen()


def run_uv_compare(texture_size: int, use_uvpm: bool = True, split: str = "AUTO"):
    """Compare engines: a generator; returns {'rows', 'winner', 'why', 'report', 'meshes'}.
    The checker comes off before the meshes are held (see run_uv), and back on after."""
    checker = checker_off()
    args = _uv_args(texture_size, use_uvpm, True, "AUTO", split, "")

    def gen():
        try:                                  # (Stop closes the job: the checker comes back too)
            out = yield from _mod("uv").compare(args)
            if out.get("report"):
                out["report"]["uvgami"] = uvgami_status()
            return out
        finally:
            _checker_back(checker)
    return gen()


def uvgami_status() -> str:
    try:
        return _mod("uv").uvgami_status()
    except Exception as exc:                          # noqa: BLE001
        return str(exc)


def uv_engines() -> list:
    """UVgami's engines for the panel: [{'id', 'label', 'installed'}] ([] without UVgami)."""
    try:
        return _mod("uv").uvgami_engines()
    except Exception:                                 # noqa: BLE001
        return []


def uv_engine_plan(choice: str, winner: str = "", split: str = "AUTO") -> dict:
    """What Unwrap + pack will use: {'engine', 'label', 'note'} (engine '' = no UVgami engine)."""
    try:
        uv = _mod("uv")
        eid, note = uv.resolve_engine(choice, winner, ahead=True)          # (read before the run)
        sp, sp_note = uv.resolve_split(split, ahead=True) if eid == "PARTUV" else ("", "")
        return {"engine": eid, "label": uv.engine_label(eid, sp) if eid else "",
                "note": " ".join(n for n in (note, sp_note) if n)}
    except Exception as exc:                          # noqa: BLE001
        return {"engine": "", "label": "", "note": str(exc)}


def uv_fingerprint() -> dict:
    """{part: [faces, ordered fingerprint]} of the new meshes: a comparison made on other meshes
    is marked as older (a fix that only moves points changes the fingerprint, not the faces)."""
    return _mod("uv").meshes_now(lows())


def low_fingerprints() -> dict:
    """{part: the ordered fingerprint} of the new meshes, for the reports of Steps 5 and 6."""
    dens = _mod("density")
    return {str(o.get(C().PART_PROP)): dens.low_fp(o.data) for o in lows()}


def clear_fixes() -> None:
    """Run retopology / Undo retopology: the fix tools' undo copies, Step 4 bases and lookup
    cache go with the new meshes they were made for."""
    try:
        _mod("fixkit").clear_all()
    except Exception:                                 # noqa: BLE001
        pass


def _duration(seconds: float) -> str:
    s = int(round(seconds))
    return f"{s} s" if s < 60 else f"{s // 60} min {s % 60:02d} s"


def compare_warning(last_seconds: float = 0.0) -> tuple:
    """(how many unwraps, plain warning) before Compare engines runs."""
    names = [e["label"] for e in uv_engines() if e["installed"]]
    n = len(names)
    text = f"Unwraps the model {n} times ({', '.join(names)}) and packs each."
    if last_seconds:
        text += f" The last unwrap took {_duration(last_seconds)}: expect about {_duration(n * last_seconds)}."
    else:
        text += " Each takes about as long as Unwrap + pack."
    return n, text + " The best result stays on the model."


CHECKER = "FORGE_UV_CHECKER"


def toggle_checker() -> bool:
    """Show a UV grid on every low mesh (squares should look square and even). Returns state.
    The checker goes into each material slot in turn and the slots get their own materials back:
    the faces keep their material numbers (clearing the slots would set every face to the first
    material in Blender 5, and the borders between materials would be gone for good)."""
    objs = lows()
    on = not any("forge_checker" in o for o in objs)
    if on:
        img = bpy.data.images.get(CHECKER) or bpy.data.images.new(CHECKER, 1024, 1024)
        img.generated_type = "COLOR_GRID"
        mat = bpy.data.materials.get(CHECKER) or bpy.data.materials.new(CHECKER)
        mat.use_nodes = True
        nt = mat.node_tree
        bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
        tex = nt.nodes.get("checker") or nt.nodes.new("ShaderNodeTexImage")
        tex.name = "checker"
        tex.image = img
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        for o in objs:
            slots = o.data.materials
            o["forge_checker"] = ",".join(m.name if m else "" for m in slots)
            if not len(slots):
                slots.append(mat)
            for i in range(len(slots)):
                slots[i] = mat
    else:
        for o in objs:
            if "forge_checker" not in o:
                continue
            names = str(o["forge_checker"])
            slots = o.data.materials
            if not names:                         # it had no material
                slots.clear()
            for i, n in enumerate(names.split(",") if names else []):
                if i < len(slots):
                    slots[i] = bpy.data.materials.get(n) if n else None
            del o["forge_checker"]
    return on


def checker_off() -> bool:
    """The parts' own materials back. True when the checker was on."""
    if any("forge_checker" in o for o in lows()):
        toggle_checker()
        return True
    return False


def _checker_back(was_on: bool) -> None:
    if was_on and not any("forge_checker" in o for o in lows()):
        toggle_checker()


# ----------------------------------------------------------------------------- step 6: bake

COLOUR_MAPS = ("basecolor", "roughness", "metallic")
DETAIL_MAPS = ("normal", "ao")


def run_bake(texture_size: int, samples: int = 16, device: str = "GPU"):
    """Normal + AO from the repaired mesh; colour / roughness / metal from the original
    texture (the pre-repair copy when a part was welded solid, since welding drops UVs).

    The cage is fitted to the visible shape (the welded solid when there is one) and reused by
    both passes; every texel's ray is checked and the ones without a clean hit are filled from
    their own UV island (counted before the fill, for the panel)."""
    checker_off()
    c, bake = C(), _mod("bake")
    bake.clear_fit_cache()                     # Step 4/5 may have moved the new mesh since
    tex_dir = work_dir() / "textures"
    args = {"texture_size": int(texture_size), "texture_dir": str(tex_dir), "samples": samples,
            "device": device, "cage_extrusion_ratio": 0.01, "margin_px": 16, "fitted_cage": True,
            "validate_hits": True}
    swapped = {}
    for h in c.meshes_with_role("high"):
        src = bpy.data.meshes.get(h.get(G.BACKUP, "")) if h.get(G.BACKUP) else None
        if src is not None and not h.data.uv_layers and src.uv_layers:
            swapped[h.name] = h.data
    # the welded solid is the visible shape: the cage fits it, and the colour pass uses it to
    # leave out the original's buried pieces
    args["solid_meshes"] = {name: me.name for name, me in swapped.items()}
    try:
        rep1 = yield from bake.run_iter({**args, "maps": list(DETAIL_MAPS)})
        for name in swapped:                              # colour from the original texture
            h = bpy.data.objects[name]
            h.data = bpy.data.meshes[h[G.BACKUP]]
        rep2 = yield from bake.run_iter({**args, "maps": list(COLOUR_MAPS)})
    finally:                                   # also when a pass fails or Stop closes the job
        for name, mesh in swapped.items():
            bpy.data.objects[name].data = mesh
        hide_highs()
        bake.clear_fit_cache()                 # frees the originals' ray trees
    return finish_bake(rep1, rep2)


def hide_highs() -> None:
    """Baking selects (and so un-hides) the originals; they would sit on top of the new model."""
    for h in C().meshes_with_role("high"):
        h.hide_set(True)


def finish_bake(*reports) -> dict:
    bake = _mod("bake")
    out = {}
    for rep in reports:
        for part, r in rep.get("parts", {}).items():
            e = out.setdefault(part, {"maps": {}, "bake_misses": {}})
            if "skipped" in r:
                e["skipped"] = r["skipped"]
                continue
            e["maps"].update(r.get("maps", {}))
            e["bake_misses"].update(r.get("bake_misses", {}))
            if "metallic_cleanup" in r:
                e["metallic_cleanup"] = r["metallic_cleanup"]
            for k, v in (r.get("specks_removed") or {}).items():
                e.setdefault("specks_removed", {})[k] = v
            for k, v in (r.get("cage_refilled") or {}).items():
                e.setdefault("cage_refilled", {})[k] = v
            # share of texels without a clean hit, per map (measured before the fill)
            for k, v in (r.get("invalid_texels") or {}).items():
                e.setdefault("invalid_texels", {})[k] = v
            for k, v in (r.get("invalid_kinds") or {}).items():
                kinds = e.setdefault("invalid_kinds", {})
                kinds[k] = max(kinds.get(k, 0.0), v)
            if "both_ways" in r:                # texels the check could not judge front / back
                e["both_ways"] = max(e.get("both_ways", 0.0), r["both_ways"])
            if "cage" in r:                     # the same fit serves both passes
                old = e.get("cage", {})
                e["cage"] = {**r["cage"], "unenclosed": max(int(old.get("unenclosed", 0)),
                                                            int(r["cage"].get("unenclosed", 0)))}
            if "buried_faces_removed" in r:
                e["buried_faces_removed"] = r["buried_faces_removed"]
            if "baked_from" in r:               # (a new mesh made from several parts' originals)
                e["baked_from"] = r["baked_from"]
    for low in lows():
        part = low.get(C().PART_PROP)
        e = out.get(part)
        if not e or not e["maps"]:
            continue
        e["bake_miss_ratio"] = round(max(e["bake_misses"].values(), default=0.0), 4)
        if e.get("invalid_texels"):
            e["invalid_texels_max"] = round(max(e["invalid_texels"].values()), 4)
        imgs = {}
        for k, path in e["maps"].items():
            img = bpy.data.images.get(f"T_{part}_{k}")
            if img is None or img.filepath_raw != path:
                img = bpy.data.images.load(path, check_existing=True)
            imgs[k] = img
        old = list(low.data.materials)
        bake._final_material(low, imgs)
        for m in old:
            if m and m.users == 0:
                bpy.data.materials.remove(m)
    return {"parts": out}


# ----------------------------------------------------------------------------- step 7: colour

def export_for_retexture() -> Path:
    """Low meshes (with our UVs) as one GLB per part, for Tripo Studio's texture tool."""
    d = work_dir() / "retexture"
    d.mkdir(exist_ok=True)
    c = C()
    for o in lows():
        c.select_only(o)
        kw = dict(filepath=str(d / f"{o.get(c.PART_PROP)}.glb"), export_format="GLB", use_selection=True)
        try:
            bpy.ops.export_scene.gltf(**kw, export_animations=False)
        except TypeError:
            bpy.ops.export_scene.gltf(**kw)
    return d


def _fit_to(src, target) -> None:
    """Uniform scale + move `src` so its bounding box matches `target` (Tripo re-centres models)."""
    G.apply_transform(src)
    slo, shi = G.world_bounds(src)
    tlo, thi = G.world_bounds(target)
    s = max(thi - tlo) / max(max(shi - slo), 1e-9)
    from mathutils import Matrix
    src.data.transform(Matrix.Translation((tlo + thi) / 2) @ Matrix.Scale(s, 4) @ Matrix.Translation(-(slo + shi) / 2))
    src.data.update()


def import_retexture(path: str, part: str, texture_size: int, samples: int = 16, device: str = "GPU") -> dict:
    """Bake the colour of a re-textured model (same shape) onto our low mesh's UVs."""
    c, bake = C(), _mod("bake")
    low = next((o for o in lows() if o.get(c.PART_PROP) == part), None)
    if low is None:
        raise RuntimeError(f"no low mesh for part {part}")
    before = {o.name for o in bpy.data.objects}
    ext = os.path.splitext(path)[1].lower()
    if ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=path)
    elif ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=path)
    else:
        raise RuntimeError("pick a .glb, .gltf or .fbx file")
    new = [o for o in bpy.data.objects if o.name not in before]
    meshes = [o for o in new if o.type == "MESH"]
    if not meshes:
        raise RuntimeError("the file has no mesh")
    src = meshes[0]
    if len(meshes) > 1:
        c.select_only(*meshes, active=src)
        bpy.ops.object.join()
    for o in new:
        if o.name in bpy.data.objects and o != src and o.type != "MESH":
            bpy.data.objects.remove(o)
    _fit_to(src, low)
    # bake against the re-textured model instead of the original high
    old_high = c.high_for(low)
    if old_high is not None:
        old_high[c.ROLE_PROP] = "high_keep"
    src[c.ROLE_PROP] = "high"
    src[c.PART_PROP] = part
    others = [o for o in lows() if o != low]
    for o in others:
        o[c.ROLE_PROP] = "low_keep"
    try:
        rep = bake.run({"texture_size": int(texture_size), "texture_dir": str(work_dir() / "textures"),
                        "samples": samples, "device": device, "cage_extrusion_ratio": 0.01,
                        "margin_px": 16, "maps": list(COLOUR_MAPS)})
    finally:
        for o in others:
            o[c.ROLE_PROP] = "low"
        if old_high is not None:
            old_high[c.ROLE_PROP] = "high"
        bpy.data.objects.remove(src)
        hide_highs()
    # one material again with the new colour and the earlier normal / AO maps
    imgs = {k: bpy.data.images.get(f"T_{part}_{k}") for k in COLOUR_MAPS + DETAIL_MAPS}
    imgs = {k: v for k, v in imgs.items() if v is not None}
    old = list(low.data.materials)
    bake._final_material(low, imgs)
    for m in old:
        if m and m.users == 0:
            bpy.data.materials.remove(m)
    return rep


def paint_setup(obj) -> str:
    """Texture Paint on the part's base colour map."""
    c = C()
    part = obj.get(c.PART_PROP)
    img = bpy.data.images.get(f"T_{part}_basecolor")
    if img is None:
        raise RuntimeError("bake the textures first (step 6)")
    c.select_only(obj)
    bpy.ops.object.mode_set(mode="TEXTURE_PAINT")
    ip = bpy.context.scene.tool_settings.image_paint
    ip.mode = "IMAGE"
    ip.canvas = img
    pal = texture_palette(img)
    try:
        ip.palette = pal
    except (AttributeError, TypeError):
        pass
    if pal.colors:
        first = tuple(pal.colors[0].color)
        ups = bpy.context.scene.tool_settings.unified_paint_settings
        for target in (ups, getattr(ip, "brush", None)):
            try:
                target.color = first
            except (AttributeError, TypeError):
                pass
    return img.name


def palette_colours(px: "np.ndarray", k: int = 12, samples: int = 40000, seed: int = 0) -> list:
    """The texture's main colours (k-means on a sample of its texels), most used first."""
    import numpy as np
    rgb = px.reshape(-1, px.shape[-1])[:, :3]
    if len(rgb) == 0:
        return []
    rng = np.random.default_rng(seed)
    pts = rgb[rng.choice(len(rgb), min(samples, len(rgb)), replace=False)].astype(np.float64)
    cen = pts[rng.choice(len(pts), min(k, len(pts)), replace=False)]
    for _ in range(15):
        lab = np.argmin(((pts[:, None, :] - cen[None]) ** 2).sum(-1), axis=1)
        for i in range(len(cen)):
            sel = pts[lab == i]
            if len(sel):
                cen[i] = sel.mean(axis=0)
    counts = np.bincount(lab, minlength=len(cen))
    order = np.argsort(-counts)
    out = []
    for i in order:
        c = cen[i]
        if counts[i] == 0 or any(np.abs(c - np.array(o)).max() < 0.03 for o in out):
            continue                                  # skip near-duplicates
        out.append(tuple(float(x) for x in c))
    return out


def texture_palette(img, k: int = 12):
    """A swatch palette of the part's own colours: the eyedropper in paint mode samples the
    LIT screen (shadows make every pick darker); swatches are the true texture colours."""
    import numpy as np
    w, h = img.size
    px = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(px)
    cols = palette_colours(px.reshape(h, w, 4), k)
    name = "Forge colours"
    pal = bpy.data.palettes.get(name) or bpy.data.palettes.new(name)
    while pal.colors:
        pal.colors.remove(pal.colors[0])
    for c in cols:
        pal.colors.new().color = c
    return pal


def save_painted() -> int:
    n = 0
    for img in bpy.data.images:
        if img.name.startswith("T_") and img.is_dirty and img.filepath_raw:
            img.save()
            n += 1
    return n


# ----------------------------------------------------------------------------- step 8: rig

def _guarded_parts(body, apps) -> tuple:
    """The parts found on the new body mesh that the limb guard lets Step 8 rig (a chain) or
    keep rigid (a horn), and {name: why} for those it refuses. A chain is refused only when it
    is the body itself or lies across a leg (no tail chain over the hips and both thighs); a
    tentacle or a coil the body stands on is still rigged. A rigid part is refused also when
    it reaches the ground (no stiff leg, no rigid head)."""
    import numpy as np
    if not apps:
        return apps, {}
    parts_mod = _mod("parts")
    arr = parts_mod.MeshArrays(body.data)
    arr.to_world(np.array(body.matrix_world))
    guard = _mod("limb_guard").Guard(arr=arr)
    keep, ignored = [], {}
    for a in apps:
        ok, why = guard.check(np.asarray(a["vert_idx"], np.int64), "rigid" if a["kind"] == "horn" else "chain")
        if ok:
            keep.append(a)
        else:
            ignored[a["name"]] = f"not a part (ignored): {why}"
    return keep, ignored


def place_joints() -> dict:
    """Guess the joints from the body's T-pose and put Auto-Rig Pro's reference bones there."""
    if not has_addon_op("arp.append_arp"):
        raise RuntimeError("Auto-Rig Pro is not enabled (Edit > Preferences > Add-ons)")
    body = body_low()
    if body is None:
        raise RuntimeError("no body mesh: finish step 4 first")
    clear_rig()
    joints = _mod("joints").estimate(body)
    rig, report = _mod("arp_rig").place(joints, lows(), {"arp_preset": "human"})
    # tail, ears... found on the body become Auto-Rig Pro limbs; face bones stay off for now
    try:
        apps = _mod("appendages").from_object(body, joints)
    except Exception as exc:                          # noqa: BLE001
        apps = []
        report["extras_error"] = str(exc)
    apps, ignored = _guarded_parts(body, apps)
    report["extras"] = _mod("arp_rig").add_extras(rig, apps, {})
    report["extras"].setdefault("skipped", {}).update(ignored)
    # each rigged appendage's surface, for the bind: its bones must not move the body around it
    try:
        report["extras"]["regions"] = _mod("arp_rig").store_regions(body, apps, report["extras"].get("chains", []))
    except Exception as exc:                          # noqa: BLE001
        report["extras"].setdefault("errors", []).append(f"appendage surfaces: {exc}")
    # a chain Auto-Rig Pro added that no part was found for (its second ear): no skin at the bind
    body[_mod("arp_rig").STRAY_PROP] = ",".join(report["extras"].get("stray", []))
    rig["forge_ref_rig"] = True
    report["ref_rig"] = rig.name
    return report


def ref_rig():
    return next((o for o in bpy.data.objects if o.type == "ARMATURE" and o.get("forge_ref_rig")
                 and not o.get("forge_arp")), None)


def edit_joints() -> None:
    rig = ref_rig()
    if rig is None:
        raise RuntimeError("place the joints first")
    C().select_only(rig)
    rig.show_in_front = True
    bpy.ops.object.mode_set(mode="EDIT")
    rig.data.use_mirror_x = True             # move a left joint, the right one follows


def build_rig(max_influences: int = 8) -> dict:
    rig = ref_rig()
    if rig is None:
        raise RuntimeError("place the joints first")
    C().ensure_object_mode()
    body = [o for o in lows() if G.kind(o) == "body"]
    props = [o for o in lows() if G.kind(o) != "body"]
    rep = _mod("arp_rig").finish(rig, body, props, {"max_influences": max_influences})
    arm = bpy.data.objects.get(rep["rig"])
    if arm is not None and "forge_ref_rig" in arm:
        del arm["forge_ref_rig"]
    w = {}
    metrics = _mod("metrics")
    for o in body:
        w[o.get(C().PART_PROP)] = metrics.weight_metrics(o, max_influences)
    rep["weights"] = w
    bad = [p for p, m in w.items() if not m.get("weighted")]
    if bad:
        raise RuntimeError(f"Auto-Rig Pro did not skin {', '.join(bad)} - check the joints and build again")
    return rep


def final_rig():
    return next((o for o in bpy.data.objects if o.type == "ARMATURE" and o.get("forge_arp")), None)


# ----------------------------------------------------------------------------- test poses
# Poses made in Python on the rig's own FK controls: no outside animation files, no licences.
# A move is (control, WORLD axis, degrees). The character faces -Y and its left is +X; the
# turn follows the right-hand rule about the world axis, so for the left arm (along +X)
# Z -80 swings it forward (-Y) and Y -80 raises it, and the right side mirrors the sign.
# Auto-Rig Pro's elbow hinge (c_forearm_fk local Z) is about world Z in the T-pose. Each move
# becomes the control's own rotation, so the same table works on any Auto-Rig Pro rig.
# "c_tail_*.x" means every link of that chain; a pair of degrees (40, -40) is taken link by
# link (a wave). Controls the rig does not have are skipped.
ARM_DOWN = 65.0                                  # T-pose arms lowered to a relaxed A-pose
ROM_POSES = [
    ("rest", []),
    # the shoulder rises with the arm (about a third of it): a realistic test pose
    ("arms up", [("c_shoulder.l", "Y", -80 / 3), ("c_shoulder.r", "Y", 80 / 3),
                 ("c_arm_fk.l", "Y", -80), ("c_arm_fk.r", "Y", 80)]),
    ("arms down", [("c_arm_fk.l", "Y", ARM_DOWN), ("c_arm_fk.r", "Y", -ARM_DOWN)]),
    ("arms forward", [("c_arm_fk.l", "Z", -80), ("c_arm_fk.r", "Z", 80)]),
    ("arms back", [("c_arm_fk.l", "Z", 40), ("c_arm_fk.r", "Z", -40)]),
    ("elbows", [("c_forearm_fk.l", "Z", -120), ("c_forearm_fk.r", "Z", 120)]),
    ("arm twist", [("c_arm_fk.l", "X", 70), ("c_arm_fk.r", "X", -70)]),
    ("leg forward and back", [("c_thigh_fk.l", "X", -80), ("c_leg_fk.l", "X", 100),
                              ("c_thigh_fk.r", "X", 35)]),
    ("legs apart", [("c_thigh_fk.l", "Y", -40), ("c_thigh_fk.r", "Y", 40)]),
    ("bend forward", [("c_spine_01.x", "X", 25), ("c_spine_02.x", "X", 25)]),
    ("spine twist", [("c_spine_01.x", "Z", 30), ("c_spine_02.x", "Z", 30)]),
    ("look round", [("c_neck.x", "X", -30), ("c_head.x", "Z", 60)]),
    ("tail and ears", [("c_tail_*.x", "Z", (40, -40)), ("c_ear_*.l", "Y", 30), ("c_ear_*.r", "Y", -30)]),
]
ROM_WINDOW = 15                                  # frames per pose: out, hold, back to rest
ROM_RISE = 0.4                                   # out over the first 40 % of a window, back over the last 40 %
# pose test: (range-of-motion pose, share of it) per key frame - the same table as the clip
POSES = {
    15: [("arms up", 0.75), ("look round", 0.5)],
    30: [("arms forward", 50 / 80), ("elbows", 0.5), ("bend forward", 0.4)],
    45: [("leg forward and back", 0.6)],
}
FK_SWITCHES = (("c_hand_ik.l", "c_hand_ik.r", "c_foot_ik.l", "c_foot_ik.r"), "ik_fk_switch")


def _chain(pb, prefix: str, side: str = "") -> list:
    """Auto-Rig Pro chain controls in order (c_tail_00.x, c_tail_01.x... / c_ear_01.l...)."""
    import re
    out = []
    for n in pb.keys():
        m = re.match(rf"^{re.escape(prefix)}(\d+)(\.[xlr])$", n)
        if m and (not side or m.group(2) == side):
            out.append((int(m.group(1)), n))
    return [n for _i, n in sorted(out)]


def _expand(moves, pb, share: float = 1.0) -> list:
    """[(control, axis, degrees)] for this rig: chain patterns become their links, scaled."""
    out = []
    for bone, axis, deg in moves:
        if "*" in bone:
            prefix, side = bone.split("*", 1)
            links = _chain(pb, prefix, side)
        else:
            links = [bone]
        for i, b in enumerate(links):
            d = deg[i % len(deg)] if isinstance(deg, tuple) else deg
            out.append((b, axis, d * share))
    return out


def _local_rotation(arm, bone: str, turns):
    """The control's own rotation for world turns [(axis, degrees)] applied in order."""
    import math

    from mathutils import Quaternion
    axes = {"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1)}
    q = Quaternion()
    for axis, deg in turns:
        q = Quaternion(Vector(axes[axis]), math.radians(deg)) @ q        # later = outer
    rest = arm.data.bones[bone].matrix_local.to_3x3()
    return (rest.inverted() @ q.to_matrix() @ rest).to_quaternion()


def _smooth(t: float) -> float:
    t = min(max(t, 0.0), 1.0)
    return t * t * (3.0 - 2.0 * t)


def _rom_window(f: int) -> tuple:
    """(pose index, share of the pose 0..1) at frame f of the range-of-motion clip. Each pose
    goes out from rest, holds, and comes back to rest inside its own window: poses never
    blend into each other and never snap back, and every window starts and ends at rest."""
    k = (int(f) - 1) % CLIP_LENGTH["rom"]
    i, j = divmod(k, ROM_WINDOW)
    frac = j / (ROM_WINDOW - 1)
    if frac < ROM_RISE:
        w = _smooth(frac / ROM_RISE)
    elif frac <= 1.0 - ROM_RISE:
        w = 1.0
    else:
        w = _smooth((1.0 - frac) / ROM_RISE)
    return i, w


WALK_PHASES = ("left leg passing", "left leg forward", "right leg passing", "right leg forward")


def clip_pose(clip: str, f: int) -> tuple:
    """(index, name, share 0..1) of what the clip shows at frame f: the range-of-motion pose
    and how far into it, the phase of the walk; name "" for clips without named poses."""
    n = CLIP_LENGTH[clip]
    if clip == "rom":
        i, w = _rom_window(f)
        return i, ROM_POSES[i][0], w
    if clip == "walk":
        q = int(round(4.0 * ((int(f) - 1) % n) / n)) % 4
        return q, WALK_PHASES[q], 1.0
    return 0, "", 1.0


def clip_peaks(clip: str) -> list:
    """[(frame, name)]: the frame where each pose of the clip is fully reached."""
    n = CLIP_LENGTH[clip]
    if clip == "rom":
        mid = (ROM_WINDOW - 1) // 2
        return [(1 + i * ROM_WINDOW + mid, name) for i, (name, moves) in enumerate(ROM_POSES) if moves]
    if clip == "walk":
        return [(1 + q * n // 4, WALK_PHASES[q]) for q in range(4)]
    return []


def pose_info(clip: str, f) -> dict | None:
    """What a finding at frame f was looking at: {name, weight, bend_deg} (bend_deg = the largest
    turn of the pose's controls at that frame; None when the clip has no table of poses)."""
    if f is None:
        return None
    i, name, w = clip_pose(clip, int(f))
    bend = None
    if clip == "rom":
        degs = [abs(d) for _b, _a, deg in ROM_POSES[i][1] for d in (deg if isinstance(deg, tuple) else (deg,))]
        bend = int(round(max(degs) * w)) if degs else 0
    return {"name": name, "weight": round(float(w), 2), "bend_deg": bend}


def _attach_poses(node, clip: str) -> None:
    """Every 'frame' / '<x>_frame' in a report gets its 'pose' / '<x>_pose' next to it."""
    import numbers
    if isinstance(node, dict):
        for k in list(node):
            v = node[k]
            if (k == "frame" or k.endswith("_frame")) and isinstance(v, numbers.Integral) \
                    and not isinstance(v, bool):
                node["pose" if k == "frame" else k[:-len("frame")] + "pose"] = pose_info(clip, v)
            elif isinstance(v, (dict, list)):
                _attach_poses(v, clip)
    elif isinstance(node, list):
        for x in node:
            _attach_poses(x, clip)


def pose_test() -> dict:
    """Key a few extreme poses on the rig's FK controls and play them."""
    arm = final_rig()
    if arm is None:
        raise RuntimeError("build the rig first")
    if "forge_pose_switches" in arm:            # pressed twice: restore first, then start again
        pose_test_stop()
    C().select_only(arm)
    bpy.ops.object.mode_set(mode="POSE")
    pb = arm.pose.bones
    names, prop = FK_SWITCHES
    saved = {}
    for n in names:
        if n in pb and prop in pb[n]:
            saved[n] = pb[n][prop]
            pb[n][prop] = 1.0                                 # FK so rotations drive the limbs
    arm["forge_pose_switches"] = saved
    if arm.animation_data is None:
        arm.animation_data_create()
    act = bpy.data.actions.new("FORGE_pose_test")
    arm.animation_data.action = act
    by_name = dict(ROM_POSES)
    keys = {}
    for frame, picks in POSES.items():
        turns: dict = {}
        for pose, share in picks:
            for b, axis, deg in _expand(by_name[pose], pb, share):
                if b in pb and abs(deg) > 1e-6:
                    turns.setdefault(b, []).append((axis, deg))
        keys[frame] = turns
    used = sorted({b for t in keys.values() for b in t})
    sc = bpy.context.scene

    def rest_all(frame):
        for b in pb:
            b.rotation_mode = "QUATERNION"
            b.rotation_quaternion = (1, 0, 0, 0)
        for n in used:
            pb[n].keyframe_insert("rotation_quaternion", frame=frame)

    rest_all(1)
    for frame, turns in keys.items():
        for b in pb:
            b.rotation_quaternion = (1, 0, 0, 0)
        for n, t in turns.items():
            pb[n].rotation_mode = "QUATERNION"
            pb[n].rotation_quaternion = _local_rotation(arm, n, t)
        for n in used:
            pb[n].keyframe_insert("rotation_quaternion", frame=frame)
    rest_all(60)
    sc.frame_start, sc.frame_end = 1, 60
    sc.frame_set(1)
    bpy.ops.object.mode_set(mode="OBJECT")
    return {"controls_moved": used}


# ----------------------------------------------------------------------------- sample animations
# Test clips on the rig's FK controls, frame by frame, in the same WORLD-axis convention as the
# poses above. What each clip is for is in CLIPS (shown in the panel).
CLIPS = {
    "rom": ("Range of motion", "Every joint to its limit, one after another: look for tearing, "
            "collapsing elbows/knees/shoulders, twisting wrists, props leaving the body"),
    "walk": ("Walk cycle", "A plain walk on the spot: knees, hips, shoulders and the belly in motion; "
             "the tail and ears follow"),
    "idle": ("Idle (breathing)", "Slow breathing, a look around, a tail sway: what the player sees most"),
    "tail": ("Tail and ears", "A wave down the tail and ear flicks: links bend smoothly, no kinks"),
}
CLIP_LENGTH = {"rom": len(ROM_POSES) * ROM_WINDOW, "walk": 32, "idle": 120, "tail": 96}   # rom: 13 x 15


def _clip_frame(clip: str, f: int, pb) -> dict:
    """{control: [(world axis, degrees), ...]} for this frame of the clip."""
    import math
    n = CLIP_LENGTH[clip]
    ph = 2 * math.pi * (f - 1) / n
    tail = _chain(pb, "c_tail_")
    ears = {s: _chain(pb, "c_ear_", "." + s) for s in "lr"}
    out: dict = {}

    def add(bone, axis, deg):
        if bone in pb and abs(deg) > 1e-6:
            out.setdefault(bone, []).append((axis, deg))

    def arms_down(swing_l=0.0, swing_r=0.0):
        add("c_arm_fk.l", "Y", ARM_DOWN)
        add("c_arm_fk.r", "Y", -ARM_DOWN)
        add("c_arm_fk.l", "X", swing_l)
        add("c_arm_fk.r", "X", swing_r)

    if clip == "walk":
        s, c = math.sin(ph), math.cos(ph)
        add("c_thigh_fk.l", "X", -25 * s)                     # forward = -X for a -Y facing body
        add("c_thigh_fk.r", "X", 25 * s)
        add("c_leg_fk.l", "X", 5 + 45 * max(0.0, c))         # knee bends while the leg swings
        add("c_leg_fk.r", "X", 5 + 45 * max(0.0, -c))
        arms_down(20 * s, -20 * s)                           # arms swing against the legs
        add("c_forearm_fk.l", "Z", -15)                      # elbows a little bent, on the hinge
        add("c_forearm_fk.r", "Z", 15)
        for b in ("c_spine_02.x", "c_spine_01.x"):
            add(b, "Z", 4 * s)
        add("c_neck.x", "Z", -3 * s)
        for i, b in enumerate(tail):
            add(b, "Z", 12 * math.sin(ph - 0.7 * i))
        for side, sign in (("l", 1), ("r", -1)):
            for b in ears[side]:
                add(b, "Y", sign * 6 * math.sin(2 * ph))
    elif clip == "idle":
        s = math.sin(ph)
        arms_down(2 * s, 2 * s)
        add("c_spine_02.x", "X", 2.5 * s)                    # breathing
        add("c_head.x", "Z", 12 * math.sin(ph / 1.0 + 0.5) * max(0.0, math.sin(ph / 2)))
        add("c_head.x", "X", -3 * s)
        for i, b in enumerate(tail):
            add(b, "Z", 7 * math.sin(ph - 0.5 * i))
        for side, sign in (("l", 1), ("r", -1)):
            for b in ears[side]:
                add(b, "Y", sign * 4 * max(0.0, math.sin(3 * ph)) ** 4 * 3)
    elif clip == "tail":
        for i, b in enumerate(tail):
            add(b, "Z", 25 * math.sin(ph - 0.7 * i))
            add(b, "X", 10 * math.sin(2 * ph - 0.7 * i))
        for side, sign in (("l", 1), ("r", -1)):
            for b in ears[side]:
                add(b, "Y", sign * 20 * math.sin(2 * ph))
    elif clip == "rom":
        # one pose per window, out from rest and back: each joint toward its limit
        i, w = _rom_window(f)
        for bone, axis, deg in _expand(ROM_POSES[i][1], pb, w):
            add(bone, axis, deg)
    return out


def _clip_keys(clip: str) -> list:
    """The frames keyed: every other frame, each pose's peak, the ends of every pose window,
    and length+1 (= frame 1) for a clean loop."""
    n = CLIP_LENGTH[clip]
    keys = set(range(1, n + 1, 2)) | {f for f, _ in clip_peaks(clip)} | {n + 1}
    if clip == "rom":
        for i in range(len(ROM_POSES)):
            keys |= {1 + i * ROM_WINDOW, (i + 1) * ROM_WINDOW}
    return sorted(keys)


def sample_animation(clip: str = "rom") -> dict:
    """Key a test clip on the rig's FK controls and set the scene to play it in a loop."""
    if clip not in CLIPS:
        raise ValueError(f"unknown clip {clip!r}")
    arm = final_rig()
    if arm is None:
        raise RuntimeError("build the rig first")
    if "forge_pose_switches" in arm:              # another clip is on: restore first
        pose_test_stop()
    C().select_only(arm)
    bpy.ops.object.mode_set(mode="POSE")
    pb = arm.pose.bones
    names, prop = FK_SWITCHES
    saved = {}
    for nm in names:
        if nm in pb and prop in pb[nm]:
            saved[nm] = pb[nm][prop]
            pb[nm][prop] = 1.0                    # FK so rotations drive the limbs
    arm["forge_pose_switches"] = saved
    if arm.animation_data is None:
        arm.animation_data_create()
    act = bpy.data.actions.new(f"FORGE_pose_{clip}")
    arm.animation_data.action = act
    length = CLIP_LENGTH[clip]
    frames = _clip_keys(clip)
    poses = {f: _clip_frame(clip, f if f <= length else 1, pb) for f in frames}
    used = sorted({b for p in poses.values() for b in p})
    for f in frames:
        for b in used:
            pb[b].rotation_mode = "QUATERNION"
            pb[b].rotation_quaternion = _local_rotation(arm, b, poses[f].get(b, []))
            pb[b].keyframe_insert("rotation_quaternion", frame=f)
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end = 1, length               # frame length+1 == frame 1: a clean loop
    sc.frame_set(1)
    bpy.ops.object.mode_set(mode="OBJECT")
    return {"clip": clip, "frames": length, "controls": used}


def animated_meshes(arm) -> list:
    """The new meshes the rig moves: skinned to it, or pinned to one of its bones."""
    return [o for o in lows() if o.parent is arm
            or any(m.type == "ARMATURE" and m.object is arm for m in o.modifiers)]


def check_animation_job(clip: str):
    """Generator: put the clip on (if it is not), measure about 48 of its frames plus the
    frame where each pose is fully reached, return the report (motion_check: joints, skin,
    faces passing through faces, weights and Unity's bone limit). rep["regions"] lists the
    worst finding per place (left elbow, tail root, left ear touches left upper arm...), contact
    at a bend as information. Every finding carries the pose it was found in."""
    if clip not in CLIPS:
        raise ValueError(f"unknown clip {clip!r}")
    arm = final_rig()
    if arm is None:
        raise RuntimeError("build the rig first")
    act = arm.animation_data.action if arm.animation_data else None
    if act is None or act.name != f"FORGE_pose_{clip}":
        sample_animation(clip)
    scr = bpy.context.screen
    if scr is not None and scr.is_animation_playing:
        bpy.ops.screen.animation_cancel(restore_frame=False)
    objs = animated_meshes(arm)
    if not objs:
        raise RuntimeError("no mesh is skinned to the rig: build the rig again")
    length = CLIP_LENGTH[clip]
    frames = sorted(set(range(1, length + 1, max(1, length // 48))) | {f for f, _ in clip_peaks(clip)})
    gen = _mod("motion_check").check(arm, objs, frames)
    try:
        while True:
            share = next(gen)
            STATUS["text"] = f"checking {CLIPS[clip][0].lower()}: {int(100 * share)} %"
            yield 0.01
    except StopIteration as stop:
        rep = stop.value
    finally:
        STATUS["text"] = ""
    rep.pop("per_frame", None)
    rep["clip"] = clip
    _attach_poses(rep, clip)
    # how the rig blends bones: engines play linear blending, never Preserve Volume
    rep["skinning"] = {"preserve_volume": any(
        m.use_deform_preserve_volume for o in objs for m in o.modifiers
        if m.type == "ARMATURE" and m.object is arm)}
    return rep


def pose_test_stop() -> None:
    arm = final_rig()
    if arm is None:
        return
    if bpy.context.screen and bpy.context.screen.is_animation_playing:
        bpy.ops.screen.animation_cancel(restore_frame=False)
    if arm.animation_data and arm.animation_data.action and arm.animation_data.action.name.startswith("FORGE_pose"):
        act = arm.animation_data.action
        arm.animation_data.action = None
        bpy.data.actions.remove(act)
    for b in arm.pose.bones:
        b.rotation_quaternion = (1, 0, 0, 0)
        b.rotation_euler = (0, 0, 0)
        b.location = (0, 0, 0)
    for n, v in dict(arm.get("forge_pose_switches", {})).items():
        if n in arm.pose.bones:
            arm.pose.bones[n]["ik_fk_switch"] = v
    if "forge_pose_switches" in arm:
        del arm["forge_pose_switches"]
    bpy.context.scene.frame_set(1)


# ----------------------------------------------------------------------------- step 9: export

ENGINE_LODS = {"unreal": [1.0, 0.5, 0.25, 0.125], "unity": [1.0, 0.5, 0.25]}
ENGINE_INFLUENCES = {"unreal": 8, "unity": 4}


def _texture_maps(bake_report: dict) -> dict:
    return {part: r.get("maps", {}) for part, r in bake_report.get("parts", {}).items()}


def export_engine(engine: str, bake_report: dict, unity_budget: int = 0) -> dict:
    """LODs + engine FBX + packed textures. For Unity a lighter copy is made and removed again."""
    c, fin = C(), _mod("finalize")
    pose_test_stop()
    checker_off()
    c.ensure_object_mode()
    out_dir = work_dir() / "export" / engine
    originals = lows()
    temp = []
    try:
        if engine == "unity":
            # mobile: a lighter copy (the Unreal meshes and their 8-bone weights stay untouched)
            total = sum(c.tri_count(o) for o in originals)
            ratio = min(1.0, unity_budget / max(total, 1)) if unity_budget else 1.0
            for o in originals:
                d = c.duplicate(o, f"{o.name}_unity")
                temp.append(d)
                d[c.ROLE_PROP] = "low"
                o[c.ROLE_PROP] = "low_keep"
                if ratio < 0.98:
                    mod = d.modifiers.new("forge_mobile", "DECIMATE")
                    mod.ratio = ratio
                    mod.use_collapse_triangulate = True
                    c.select_only(d)
                    bpy.ops.object.modifier_move_to_index(modifier=mod.name, index=0)
                    bpy.ops.object.modifier_apply(modifier=mod.name)
        arm = c.find_armature()
        if arm is not None:
            deform = {b.name for b in arm.data.bones if b.use_deform}
            from importlib import import_module
            skin = import_module(f"{fb().__name__}.skin")
            for o in lows():
                if o.vertex_groups:            # (continuous: no tear where the 4th/5th bones swap)
                    skin._cleanup_weights(o, ENGINE_INFLUENCES[engine], 0.01, deform, continuous=True)
        _clear("lod")
        lods = fin.lods({"lod_ratios": ENGINE_LODS[engine]})
        files = fin.export({"engine": engine, "asset_name": asset_name(), "export_dir": str(out_dir),
                            "texture_maps": _texture_maps(bake_report), "detachable_parts": [],
                            "unity_pipeline": "urp", "ao_into_basecolor": engine == "unity"})
        files["lods"] = lods.get("parts", {})
    finally:
        _clear("lod")
        for d in temp:
            bpy.data.objects.remove(d)
        for o in originals:
            o[c.ROLE_PROP] = "low"
            o.name = f"{o.get(c.PART_PROP)}_low"
    return files


def open_folder(path: Path) -> bool:
    import subprocess
    try:
        if sys.platform == "win32":
            os.startfile(str(path))            # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
        return True
    except OSError:
        print(f"[forge] folder: {path}")
        return False


def scene_ground_ok() -> bool:
    b = body_low()
    if b is None:
        return False
    lo, _ = G.world_bounds(b)
    return abs(lo.z) < 0.01 * max(b.dimensions)

