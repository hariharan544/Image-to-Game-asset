"""Fix selected: the shared machinery for fixing part of Step 4's new mesh (the low).

The director selects a spot on the new mesh in Edit Mode (faces, an edge line or points) and
a tool repairs only that spot. This module is what every tool stands on; the tools themselves
and Find problems are in fixtools (F2), the panel and the operator in the add-on's fix_ui (F3);
Follow crease and the rest come later (docs/plan/DESIGN_fix_tools.md, F4-F10):

  - patches(bm): the selection, grown by one ring, split into islands. Made faces (no original
    under them), kept faces and points with no fit record are left out and pinned; the outer
    ring is pinned. Size cap and the disc test.
  - Target: "the original" for each point - the surface Step 4 fitted it to (forge_fit_src:
    the mirrored body, the whole original at a weld band and in fallbacks, or its own cut-off
    part), with the same lookup rules as Step 4's fit (facing, reach, a ray that runs on down a
    groove stands for nothing). Whole-part trees are built once and cached; per patch, cropped
    trees of the original round it (every polygon that comes near, by its extent; a lookup the
    crop cannot answer for sure goes to the whole tree, so a crop never changes an answer).
    The original's normal at a point is averaged over its facets within a small disc, so the
    bend and fold tests move smoothly with the point (the same findings at any scale).
  - diagnose(bm, patch, target): what is wrong in a patch (design 4.4): defects, dents and
    bumps, folds, a crease of the original cut across by big faces, bends in the wrong place,
    needles, long faces, flat corners, poles on a crease, density jumps, and the painted-full-
    red annotation. The crease kinds are calibrated on Step 4's own output (X7, _crease_lines):
    a crease is judged only where Step 4's plan holds the original strictly (the face: where
    carve cuts creases in and crease_kept measures them; nowhere when there is no plan - Step 4
    then cuts and measures no crease, and the bake keeps them all), it must run at least one
    local edge, and it counts as cut across
    only where the new mesh does not come within tol of it (Step 4's crease_kept rule); bends
    and poles count only next to such a run.
  - verify(before, after, patch, target, ...): the one gate every tool passes (G1-G7), against
    the state before the fix and against Step 4's own result (FORGE_fixbase_<part>), so ten
    small fixes in one place cannot drift. Each face is compared with itself before (forge_was:
    the same points, moved or not) for its area; corners are signed, so a caved-in face is
    seen; a gap is judged over a float-noise floor.
  - Transaction: a fix runs on a copy of the edit mesh with stable ids (forge_id: unchanged;
    forge_was: the element it continues); a fix that passes is written back into the edit mesh
    without leaving Edit Mode; one that does not leaves the mesh bit for bit as it was.
  - sync(ob), bm_arrays(bm): Edit Mode reads. In Edit Mode the Mesh datablock keeps the mesh
    as it was when Edit Mode was entered (and its attribute data reads empty): everything here
    reads the edit bmesh - written to a temporary Mesh and read with foreach_get (_Written), so
    every record of every data type is read, fast - or calls sync(ob)
    (ob.update_from_editmode()) before a copy, a fingerprint or a hash.
  - The undo stack: Undo last fix / Undo all fixes restore into the edit mesh bit-exact, in
    Edit Mode.

Principles: every size is a ratio of the local edge (e_loc), the part's size (tol = 0.0012 x
size) or an angle in degrees, so the same spot gives the same findings and decisions at x0.01,
x1 and x100; elements are always taken in mesh (forge_id) order, never as a set of bmesh
elements, so results do not depend on memory addresses or PYTHONHASHSEED.

Entry points for the later pieces (as defined below):
  Reading the low and the selection
      geo = Geo(bm, me=None)                       # one read of a bmesh: points, faces, records, ids
      patches(geo_or_bm, grow=1, include_kept=False, cap=CAP_SHARE, part_word="the body",
              seeds=None) -> [Patch]               # .faces/.inner/.border/.pinned (stable ids),
                                                   # .points, .disc, .refused, .rows, .e_loc
  The original
      target = Target.for_low(low, high, fit_target=None)   # fit_target: Step 4 report's
      target.local(points_low, radius) -> Target   # cropped trees round a patch (CROP x e_loc)
      target.surface(p, n, src, e) / project(P, N, S, E) -> (points, normals, found)
      target.nearest(p, src, reach) / ray(p, d, src, reach) -> Hit(co, no, index, dist) | None
      target.normal_at(p, src, radius, reach) -> the original's normal there, smoothed
      many points at once: nearest_many / ray_many / surface_many -> Hits (arrays),
          normal_at_many -> (normals, found)
      target.crease_points(centres, radius, e, src) -> {"co", "no", "dir", "edge"}
  F2 tools (Snap, Smooth, the Auto fix ladder)
      run_fix(ob, patch, target, tool, goal=Goal(...), base=None) -> Verdict
          tool(work_bmesh, patch, target) changes the stamped work copy; the gate decides.
      or by hand: tx = Transaction(ob); tx.work (forge_id on points and faces), tx.before_geo(),
          tx.work_geo(); verify(before, after, patch, target, base=base_geo(ob), goal) ->
          Verdict(.ok, .failed, .rows, .measures); tx.commit() / tx.abort()
      sort_new(bm, tx.places) after a topology op (old elements by forge_id, new ones by place)
      diagnose(geo_or_bm, patch, target, kinds=None, crease=None, faces=None, e=None, gaps=None)
          -> [Finding]
      face_gaps(geo, faces, target), fit_gap(geo, faces, target), counts(findings)
  F3 panel and operator
      Patch.rows, Verdict.rows, Finding.words (every row at most 44 characters), RED_ADVICE,
      undo_last(ob), undo_all(ob), undo_count(ob), make_base(ob) (call it when Step 4 is done:
      until then the base is taken before the first fix), base_mesh(ob), clear_part(part),
      clear_all(), clear_cache() (prepare_retopo, undo_retopo and load_post call these),
      diagnose(geo, None, target) over the whole part for Find problems.
  F4 Follow crease
      Target.crease_points, the findings 'crease cut across' (Finding.points: its crease points,
      .extra["followed"]: the share within tol) and 'bend in the wrong place', Target.project.
  F1b (log, hand edits)
      sync(ob), bm_arrays(bm), bm_hash(bm), bm_fingerprint(bm) / mesh_fingerprint(ob): the
      ordered fingerprint (density.fingerprint_arrays) of the edit mesh as it is now.
"""

from __future__ import annotations

import math

import bmesh
import bpy
import numpy as np

from . import density

# ----------------------------------------------------------------------------- records

FIT_ATTR = density.FIT_SRC_ATTR      # POINT INT: 0 none, 1 mirrored body, 2 whole original, 3 + k part k
CREASE_ATTR = density.CREASE_ATTR    # EDGE BOOL: carve's and Follow crease's lines
MADE_ATTR = "forge_made"             # FACE INT: 0 has an original under it, 1 face kit, 2 another builder
KEEP_ATTR = "forge_fix_keep"         # FACE INT: 1 = kept as it is by the director
FIX_ATTR = "forge_fix"               # FACE INT: id of the fix that last made or changed the face
ID_LAYER = "forge_id"                # POINT / FACE INT on a work copy: index + 1 (0 = made or changed by the op)
WAS_LAYER = "forge_was"              # POINT / FACE INT on a work copy: the element it continues - the same
                                     # point, or the same face on the same points - moved or not (0 = made)
# (Every record is read through a temporary Mesh the bmesh is written to, so forge_made and
# forge_fix_keep may be INT, INT8 or BOOLEAN - bmesh's Python API reads no 8-bit layer, and in
# Edit Mode the Mesh's own attribute data is empty - in Edit Mode as out of it.)

UNDO_PREFIX = "FORGE_fixundo_"       # FORGE_fixundo_<part>_<k>: the low before fix k (fake user)
BASE_PREFIX = "FORGE_fixbase_"       # FORGE_fixbase_<part>: the low exactly as Step 4 left it
UNDO_KEEP = 8                        # undo copies kept per part

# ----------------------------------------------------------------------------- measures (ratios, degrees)

TOL_REL = 0.0012         # tol = this x the part's size (carve / crease_kept / the dent gate)
REACH = 4.0              # a lookup reaches this many local edges
FACING = density.FACING  # a hit counts only if its face turns at most ~78 deg from the point's normal
STAND_FOR = 1.5          # a ray hit this many times farther than the nearest point is not this point's surface
FIT_SLACK = 0.05         # ... beyond that, a hit may lie this share of the edge farther (chord size)
CROP = 4.0               # per patch, the original within this many local edges is cropped
CAP_SHARE = 0.15         # a patch over this share of the part's faces is refused
DENT_RATIO = 3.0         # a face may lie this many times its chord error off the original
ANGLE_FLOOR = 20.0       # deg: no fix makes a corner below this (or below the Step 4 result's own there)
FLAT = 160.0             # deg: no fix makes a corner above this (or above the Step 4 result's own there)
NEEDLE = 12.0            # deg: a face corner under this is a needle
NEEDLE_CREASE = 8.0      # deg: on carve's crease faces only a corner under this counts
LONG = 4.0               # longest / shortest edge of a face over this: a long face
JUMP = 2.0               # a face's mean edge over this (or under its inverse) x its neighbours' median
SHARP = 25.0             # deg: the original's normal turns this much across +- e/16: a sharp crease
SHARP_HALF = 1.0 / 16.0  # (the half width of the sharpness test, x e)
SHARP_STEP = 1.0 / 40.0  # (sampled every this x e across)
RUN = 3                  # crease points in a row, not followed, make a 'crease cut across'
CREASE_LINE = 1.0        # x e: a crease is a line an edge loop could follow only if it runs at least one
                         # local edge (its points' extent along the line); shorter is a dimple of the
                         # original's own facets
CREASE_WHERE = "strict"  # crease points are taken only where Step 4's plan holds the original strictly
                         # (the face), none when the original carries no plan ("all": everywhere)
STRICT_BELOW = 0.999     # a strict factor under this is the plan's strict region
BEND = 20.0              # deg: a low edge bending this much ...
BEND_HALF = 1.0 / 8.0    # ... where the original turns less than half as much across +- e/8
FOLD_DIHEDRAL = 100.0    # deg: a dihedral over this where the original turns less than FOLD_TURN is a fold
ANGLE_RES = 1e-3         # deg: a bend or a turn is compared with its limit at this resolution, above the
                         # float noise of the coordinates it is measured from (about 1e-4 deg: a bend of
                         # exactly 100 deg reads 99.9999 at one scale and 100.0001 at another)
FOLD_TURN = 45.0
SMOOTH = 0.5             # the original's normal under a point: its facets' normals averaged over a disc
                         # of this x the half width of the test it is for, round the foot (so a point
                         # on a facet border, or over a groove, does not jump to one facet: the
                         # measure moves smoothly with the point)
FIT_GROWTH = 1.02        # G4: the both-ways gap at most this x the base region's and x before ...
FIT_FLOOR = 0.01         # ... + this x tol (a gap of float noise, where the low lies on the original, is no gap)
AREA_FLOOR = 0.3         # G6: no face under this x its own area before (the same face, by its points)
REFLEX = 181.0           # deg: a corner over this is turned inwards: a caved-in face (a straight corner,
                         # 180 give or take the floats' last bits - a point on a side - is not)
FULL_RED = 4.0           # Quad Remesher's full red: edges 4x shorter (16x the quads)
RED_SHARE = 0.9          # painted full red: a factor at least this share of full red
PANEL_WIDTH = 44         # every row for the director at most this many characters

KINDS = ("defect", "dent", "bump", "fold", "crease cut across", "bend in the wrong place", "needle",
         "long face", "flat corner", "pole on a crease", "density jump", "painted full red")

_CACHE: dict = {}        # Target data per original: (high name, mesh id, vertices, faces, fit target) -> _Source
_BASES: dict = {}        # the Step 4 base of a part, read once: ("base", mesh name, fingerprint) -> Geo


def clear_cache() -> None:
    """Forget every cached lookup of an original (Run / Undo retopology, a file load)."""
    _CACHE.clear()
    _BASES.clear()


# ----------------------------------------------------------------------------- plain rows

def wrap(text: str, width: int = PANEL_WIDTH) -> list:
    """Plain words broken into rows of at most `width` characters (at spaces)."""
    rows, cur = [], ""
    for w in str(text).split():
        if cur and len(cur) + 1 + len(w) > width:
            rows.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}" if cur else w
    if cur:
        rows.append(cur)
    return rows


def _mm(x: float) -> str:
    v = 1000.0 * float(x)
    return f"{v:.1f}" if v < 100 else f"{v:.0f}"


# ----------------------------------------------------------------------------- Edit Mode reads

def sync(ob):
    """Make ob.data current: in Edit Mode the Mesh keeps the mesh as it was when Edit Mode was
    entered (a copy, fingerprint or hash of it would read that old mesh). The edit bmesh stays
    valid. Returns the Mesh."""
    if ob is not None and ob.mode == "EDIT":
        ob.update_from_editmode()
    return ob.data


def edit_bmesh(ob):
    """The object's edit bmesh (in Edit Mode), else None."""
    if ob is None or ob.mode != "EDIT":
        return None
    return bmesh.from_edit_mesh(ob.data)


class _Written:
    """The bmesh written to a temporary Mesh (to_mesh keeps every element's order and every
    attribute of every type; about 2 ms per 20k faces), for foreach_get reads - also of the edit
    bmesh in Edit Mode, where the Mesh's own attribute data is empty. Removed on exit."""

    def __init__(self, bm):
        self.bm = bm
        self.me = None

    def __enter__(self):
        self.me = bpy.data.meshes.new("forge_fix_read")
        try:
            self.bm.to_mesh(self.me)
        except BaseException:
            bpy.data.meshes.remove(self.me)       # (no temporary mesh is ever left behind)
            self.me = None
            raise
        return self.me

    def __exit__(self, et, ev, tb):
        if self.me is not None:
            bpy.data.meshes.remove(self.me)
            self.me = None
        return False


def bm_arrays(bm) -> tuple:
    """The bmesh in density._mesh_arrays' layout, in its own order: coordinates (float32 (n, 3)),
    edges (int32 (m, 2)), each face's corner count and the corners (from each face's first
    loop). density.hash_arrays of these equals density.exact_hash of the Mesh the bmesh is
    written to (it is read from exactly that Mesh)."""
    with _Written(bm) as me:
        return density._mesh_arrays(me)


def bm_hash(bm) -> str:
    return density.hash_arrays(*bm_arrays(bm))


def bm_fingerprint(bm, ordered: bool = True) -> tuple:
    return density.fingerprint_arrays(*bm_arrays(bm), ordered=ordered)


def mesh_hash(ob) -> str:
    """exact_hash of the low as it is now (the edit mesh in Edit Mode)."""
    bm = edit_bmesh(ob)
    return bm_hash(bm) if bm is not None else density.exact_hash(ob.data)


def mesh_fingerprint(ob, ordered: bool = True) -> tuple:
    bm = edit_bmesh(ob)
    return bm_fingerprint(bm, ordered) if bm is not None else density.fingerprint(ob.data, ordered)


# ----------------------------------------------------------------------------- stable ids

def stamp_ids(bm) -> None:
    """forge_id and forge_was on every vertex and face: its index + 1 (an element an op makes
    gets 0 from mark_new)."""
    for seq in (bm.verts, bm.faces):
        for name in (ID_LAYER, WAS_LAYER):
            if seq.layers.int.get(name) is None:
                seq.layers.int.new(name)
        idl, wl = seq.layers.int.get(ID_LAYER), seq.layers.int.get(WAS_LAYER)
        seq.index_update()
        for el in seq:
            el[idl] = el[wl] = el.index + 1


def _layer_ids(seq, name) -> np.ndarray | None:
    lay = seq.layers.int.get(name)
    if lay is None:
        return None
    return np.fromiter((el[lay] for el in seq), np.int64, len(seq))


def _by_ids(ids: np.ndarray, vals: np.ndarray, fill) -> np.ndarray:
    """An array indexed by id: vals at each id, `fill` elsewhere (ids are small: index + 1)."""
    top = int(ids.max()) + 1 if len(ids) else 1
    out = np.full((top,) + vals.shape[1:], fill, vals.dtype)
    ok = ids > 0
    out[ids[ok]] = vals[ok]
    return out


def id_places(bm) -> dict:
    """Where each stamped element is now: a point's exact coordinates, a face's corner ids in
    order (arrays indexed by forge_id). Taken right after stamp_ids; mark_new compares with it."""
    with _Written(bm) as me:
        co, _ev, lt, lv = density._mesh_arrays(me)
    vid, fid = _layer_ids(bm.verts, ID_LAYER), _layer_ids(bm.faces, ID_LAYER)
    lt = lt.astype(np.int64)
    corner = vid[lv.astype(np.int64)] if len(lv) else np.zeros(0, np.int64)
    start = np.cumsum(lt) - lt
    return {"co": _by_ids(vid, co.astype(np.float32), np.nan), "lt": _by_ids(fid, lt, -1),
            "ls": _by_ids(fid, start, 0), "lv": corner}


def _cyclic(t: tuple) -> tuple:
    """A face's corners from its lowest one, in its own order (the same face whatever loop it
    starts from)."""
    if not t:
        return t
    i = t.index(min(t))
    return t[i:] + t[:i]


def _first_of(mask: np.ndarray, ids: np.ndarray) -> np.ndarray:
    """Of the elements in `mask`, the first carrying each id (a mask)."""
    idx = np.flatnonzero(mask)
    out = np.zeros(len(mask), bool)
    if len(idx):
        _u, first = np.unique(ids[idx], return_index=True)
        out[idx[first]] = True
    return out


def _at_place(places: dict, ids: np.ndarray, co: np.ndarray) -> np.ndarray:
    pco = places["co"]
    ok = (ids > 0) & (ids < len(pco))
    out = np.zeros(len(ids), bool)
    if ok.any():
        out[ok] = np.all(co[ok] == pco[ids[ok]], axis=1)
    return out


def _same_corners(places: dict, owner_ids: np.ndarray, corner_ids: np.ndarray, lt: np.ndarray,
                  ls: np.ndarray, cyclic: bool) -> np.ndarray:
    """Per face: are its corners (corner_ids, by face lt / ls) those of face owner_ids[f] when
    stamped, in the same order (cyclic: from any corner)?"""
    plt, pls, plv = places["lt"], places["ls"], places["lv"]
    out = np.zeros(len(owner_ids), bool)
    ok = (owner_ids > 0) & (owner_ids < len(plt))
    ok[ok] &= plt[owner_ids[ok]] == lt[ok]
    f = np.flatnonzero(ok)
    if not len(f):
        return out
    cnt = lt[f]
    off = np.arange(int(cnt.sum())) - np.repeat(np.cumsum(cnt) - cnt, cnt)
    now = corner_ids[np.repeat(ls[f], cnt) + off]
    old = plv[np.repeat(pls[owner_ids[f]], cnt) + off]
    eq = np.ones(len(f), bool)
    if len(now):
        eq = np.logical_and.reduceat(now == old, np.cumsum(cnt) - cnt)
    out[f] = eq
    if cyclic:
        for j in np.flatnonzero(~eq).tolist():           # (a face that starts from another corner)
            fi, k = int(f[j]), int(owner_ids[f[j]])
            a = tuple(corner_ids[ls[fi]:ls[fi] + lt[fi]].tolist())
            b = tuple(plv[pls[k]:pls[k] + plt[k]].tolist())
            out[fi] = _cyclic(a) == _cyclic(b)
    return out


def mark_new(bm, places: dict) -> int:
    """After a bmesh op: forge_id 0 on every element the op made or changed, forge_was 0 on
    every element it made. Ops copy custom data into what they make (subdivide_edges gives a new
    point a neighbour's value, R2), so a copied value is not proof of an old element.

    forge_id (unchanged, bit for bit): a point keeps it only if it is the first one carrying it
    that sits exactly where that point was, a face only if its corners are the same points in
    the same order (by forge_id: a face with a moved corner is changed).
    forge_was (the same element, moved or not): a point keeps it if it is the only one carrying
    it, or of several the first exactly where that point was; a face if its corners, by
    forge_was, are the old face's points in the same turn (from any corner), and it is the
    first so. So the gate can compare a face a move-only fix changed with itself before (its
    area, its corners). Running it again changes nothing. Returns how many were marked new or
    changed."""
    with _Written(bm) as me:
        co, _ev, lt, lv = density._mesh_arrays(me)
    lt, lv = lt.astype(np.int64), lv.astype(np.int64)
    ls = np.cumsum(lt) - lt
    vid, vw = _layer_ids(bm.verts, ID_LAYER), _layer_ids(bm.verts, WAS_LAYER)
    fid, fw = _layer_ids(bm.faces, ID_LAYER), _layer_ids(bm.faces, WAS_LAYER)
    if vid is None:
        return 0                                   # (not stamped: nothing to tell apart)
    zero = {}
    keep = _first_of(_at_place(places, vid, co), vid)
    zero["v", ID_LAYER] = np.flatnonzero((vid > 0) & ~keep)
    vid = np.where(keep, vid, 0)
    if vw is not None:
        cnt = np.bincount(vw[vw > 0], minlength=int(vw.max()) + 1 if len(vw) else 1)
        keep = (vw > 0) & ((cnt[vw] == 1) | _first_of(_at_place(places, vw, co), vw))
        zero["v", WAS_LAYER] = np.flatnonzero((vw > 0) & ~keep)
        vw = np.where(keep, vw, 0)
    if fid is not None:
        keep = _first_of(_same_corners(places, fid, vid[lv] if len(lv) else lv, lt, ls, False), fid)
        zero["f", ID_LAYER] = np.flatnonzero((fid > 0) & ~keep)
    if fw is not None and vw is not None:
        keep = _first_of(_same_corners(places, fw, vw[lv] if len(lv) else lv, lt, ls, True), fw)
        zero["f", WAS_LAYER] = np.flatnonzero((fw > 0) & ~keep)
    for (dom, name), idx in zero.items():
        if not len(idx):
            continue
        seq = bm.verts if dom == "v" else bm.faces
        seq.ensure_lookup_table()
        lay = seq.layers.int.get(name)
        for i in idx.tolist():
            seq[i][lay] = 0
    return int(len(zero.get(("v", ID_LAYER), ())) + len(zero.get(("f", ID_LAYER), ())))


def drop_ids(bm) -> None:
    for seq in (bm.verts, bm.faces):
        for name in (ID_LAYER, WAS_LAYER):
            lay = seq.layers.int.get(name)
            if lay is not None:
                seq.layers.int.remove(lay)


def _place_step(bm) -> float:
    co = np.array([v.co[:] for v in bm.verts]) if len(bm.verts) else np.zeros((1, 3))
    size = float((co.max(axis=0) - co.min(axis=0)).max()) or 1.0
    return math.ldexp(1.0, math.frexp(density.FINGERPRINT_STEP * size)[1] - 1)


def sort_new(bm, places: dict | None = None) -> None:
    """After a topology op: old elements by (0, forge_id), new ones (forge_id 0) by where they
    are - their place on a grid of the mesh's size, then their neighbours' places (two points
    on one spot told apart the way density._vertex_names does) - so the same op gives the same
    order on every run. .index is never trusted across an op. places: id_places() from before
    the op (mark_new is run first)."""
    if places is not None:
        mark_new(bm, places)
    step = _place_step(bm)
    vl = bm.verts.layers.int.get(ID_LAYER)
    fl = bm.faces.layers.int.get(ID_LAYER)

    def q(co):
        return tuple(round(c / step) for c in co)

    def vkey(v):
        k = v[vl] if vl is not None else 0
        if k:
            return (0, k, (), ())
        return (1, 0, q(v.co), tuple(sorted(q(e.other_vert(v).co) for e in v.link_edges)))

    def fkey(f):
        k = f[fl] if fl is not None else 0
        if k:
            return (0, k, (), ())
        return (1, 0, q(f.calc_center_median()), tuple(sorted(q(v.co) for v in f.verts)))
    # (BMElemSeq.sort takes a number per element: each element's rank in the order wanted)
    for seq, key in ((bm.verts, vkey), (bm.faces, fkey)):
        rank = {el: i for i, el in enumerate(sorted(seq, key=key))}
        seq.sort(key=lambda el: rank[el])
        seq.index_update()
    n = len(bm.verts)
    bm.edges.sort(key=lambda e: min(e.verts[0].index, e.verts[1].index) * n + max(e.verts[0].index, e.verts[1].index))
    bm.edges.index_update()


# ----------------------------------------------------------------------------- the low as arrays

class _Rows:
    """A list of lists kept flat (each row's values one after another): rows[i] is a list,
    made when asked for - a fix reads the rows round its patch, not all of them."""

    __slots__ = ("_s", "_v")

    def __init__(self, vals: list, starts: list):
        self._v, self._s = vals, starts

    def __getitem__(self, i):
        return self._v[self._s[i]:self._s[i + 1]]

    def __len__(self):
        return len(self._s) - 1

    def __iter__(self):
        v, s = self._v, self._s
        for i in range(len(s) - 1):
            yield v[s[i]:s[i + 1]]


def _grouped(keys: np.ndarray, vals: np.ndarray, n: int) -> _Rows:
    """For each key 0..n-1: its values, ascending."""
    order = np.lexsort((vals, keys))
    starts = np.concatenate([[0], np.cumsum(np.bincount(keys, minlength=n))])
    return _Rows(vals[order].tolist(), starts.tolist())


class Geo:
    """A read of a bmesh (the edit mesh or a work copy) for measuring: coordinates (float64 of
    the float32 points), faces, edges, the records (fit source, crease edges, made and kept
    faces) and stable ids (forge_id where stamped, else index + 1; was_vid / was_fid: forge_was,
    the element each continues, moved or not). Read in one pass through a temporary Mesh the
    bmesh is written to (foreach_get, in mesh order), so a record of any data type is read, in
    Edit Mode too; holds no bmesh element.

    Per face, as flat arrays over the corners (lt: corner count, ls: first corner, lv: the
    points, le: the edges): side lengths, corner angles (signed against the face's normal: a
    corner turned inwards reads over 180 deg), areas, normals and centres - each computed once."""

    def __init__(self, bm, me=None):
        bm.verts.index_update()
        bm.edges.index_update()
        bm.faces.index_update()
        with _Written(bm) as tm:
            self._read(tm)
        n, m = len(self.co), len(self.lt)
        vl, fl = bm.verts.layers.int.get(ID_LAYER), bm.faces.layers.int.get(ID_LAYER)
        vw, fw = bm.verts.layers.int.get(WAS_LAYER), bm.faces.layers.int.get(WAS_LAYER)
        # (forge_id is read from the bmesh: to_mesh writes one of two layers of the same name)
        self.vid = np.array([v[vl] for v in bm.verts], np.int64) if vl is not None else np.arange(1, n + 1)
        self.fid = np.array([f[fl] for f in bm.faces], np.int64) if fl is not None else np.arange(1, m + 1)
        self.was_vid = np.array([v[vw] for v in bm.verts], np.int64) if vw is not None else self.vid.copy()
        self.was_fid = np.array([f[fw] for f in bm.faces], np.int64) if fw is not None else self.fid.copy()
        self.select_mode = set(bm.select_mode)
        mins = self.co.min(axis=0) if n else np.zeros(3)
        maxs = self.co.max(axis=0) if n else np.zeros(3)
        self.size = float(np.linalg.norm(maxs - mins)) or 1.0
        self.tol = TOL_REL * self.size
        self._normals = None
        self._areas = None
        self._angles = None
        self._sides = None
        self._centres = None
        self._edge_index = None

    def _read(self, me) -> None:
        nv, ne, nf, nl = len(me.vertices), len(me.edges), len(me.polygons), len(me.loops)
        co = np.empty(nv * 3, np.float32)
        me.vertices.foreach_get("co", co)
        self.co = co.reshape(-1, 3).astype(np.float64)
        ev = np.empty(ne * 2, np.int32)
        me.edges.foreach_get("vertices", ev)
        self.edges = ev.reshape(-1, 2).astype(np.int64)
        self.ls = np.empty(nf, np.int32)
        me.polygons.foreach_get("loop_start", self.ls)
        self.lt = np.empty(nf, np.int32)
        me.polygons.foreach_get("loop_total", self.lt)
        self.ls, self.lt = self.ls.astype(np.int64), self.lt.astype(np.int64)
        self.lv = np.empty(nl, np.int32)
        me.loops.foreach_get("vertex_index", self.lv)
        self.le = np.empty(nl, np.int32)
        me.loops.foreach_get("edge_index", self.le)
        self.lv, self.le = self.lv.astype(np.int64), self.le.astype(np.int64)
        self.lf = np.repeat(np.arange(nf, dtype=np.int64), self.lt)        # each corner's face
        off = np.arange(nl, dtype=np.int64) - np.repeat(self.ls, self.lt)
        tot = np.repeat(self.lt, self.lt)
        start = np.repeat(self.ls, self.lt)
        self.nxt = start + (off + 1) % np.maximum(tot, 1)                  # the next corner round its face
        self.prv = start + (off - 1) % np.maximum(tot, 1)
        LV, LS, LT = self.lv.tolist(), self.ls.tolist(), self.lt.tolist()
        self.faces = [tuple(LV[s:s + t]) for s, t in zip(LS, LT)]
        self.face_edges = _Rows(self.le.tolist(), LS + [nl])
        # each point's faces, each edge's faces, each point's edges: ascending (grouped by sorting)
        self.vert_faces = _grouped(self.lv, self.lf, nv)
        self.edge_faces = _grouped(self.le, self.lf, ne)
        ei = np.arange(ne, dtype=np.int64)
        self.vert_edges = _grouped(self.edges.T.ravel(), np.concatenate([ei, ei]), nv)
        att = {(a.name, a.domain): a for a in me.attributes}

        def read(name, domain, count, dtype):
            a = att.get((name, domain))
            if a is None or a.data_type not in ("INT", "INT8", "BOOLEAN", "FLOAT") or len(a.data) != count:
                return None
            out = np.zeros(count, {"INT": np.int32, "INT8": np.int8, "BOOLEAN": bool, "FLOAT": np.float32}[a.data_type])
            if count:
                a.data.foreach_get("value", out)
            return out.astype(dtype)
        fit = read(FIT_ATTR, "POINT", nv, np.int64)
        self.has_fit = fit is not None
        # (a low made before Step 4 wrote the record is read as fitted to the whole original)
        self.fit = fit if fit is not None else np.full(nv, density.FIT_WHOLE, np.int64)
        cr = read(CREASE_ATTR, "EDGE", ne, bool)
        self.crease = cr if cr is not None else np.zeros(ne, bool)
        made = read(MADE_ATTR, "FACE", nf, np.float64)
        keep = read(KEEP_ATTR, "FACE", nf, np.float64)
        self.made = made != 0 if made is not None else np.zeros(nf, bool)
        self.keep = keep != 0 if keep is not None else np.zeros(nf, bool)
        for key, name, dom, count in (("vsel", ".select_vert", "POINT", nv), ("esel", ".select_edge", "EDGE", ne),
                                      ("fsel", ".select_poly", "FACE", nf)):
            s = read(name, dom, count, bool)
            setattr(self, key, s if s is not None else np.zeros(count, bool))

    # -- per face, all faces at once (computed once)
    def _newell(self) -> np.ndarray:
        if not len(self.lt):
            return np.zeros((0, 3))
        return np.add.reduceat(np.cross(self.co[self.lv], self.co[self.lv[self.nxt]]), self.ls, axis=0)

    @property
    def normals(self) -> np.ndarray:
        """Unit normal of every face (Newell's sum)."""
        if self._normals is None:
            n = self._newell()
            ln = np.linalg.norm(n, axis=1, keepdims=True)
            self._normals = np.where(ln > 0, n / np.where(ln > 0, ln, 1.0), 0.0)
            self._areas = 0.5 * ln[:, 0] if len(ln) else np.zeros(0)
        return self._normals

    @property
    def areas(self) -> np.ndarray:
        if self._areas is None:
            _ = self.normals
        return self._areas

    @property
    def normal_ok(self) -> np.ndarray:
        """Per face: its normal is its own, not float noise - its height (twice its area over
        its longest side) is above the float-noise floor (FIT_FLOOR x tol). A face that has
        collapsed onto a line (Step 4 leaves a few) has a normal made of the coordinates' last
        bits, which turn with the model's scale; it is judged by its shape (a needle), never by
        which way it faces."""
        if getattr(self, "_normal_ok", None) is None:
            if not len(self.lt):
                self._normal_ok = np.zeros(0, bool)
            else:
                longest = np.maximum.reduceat(self.sides, self.ls)
                self._normal_ok = 2.0 * self.areas > FIT_FLOOR * self.tol * longest
        return self._normal_ok

    @property
    def sides(self) -> np.ndarray:
        """Per corner: the length of the side from it to the next corner."""
        if self._sides is None:
            self._sides = np.linalg.norm(self.co[self.lv] - self.co[self.lv[self.nxt]], axis=1)
        return self._sides

    @property
    def angles(self) -> np.ndarray:
        """Per corner: its angle in degrees, signed against the face's normal: a corner the
        outline turns the other way at (a face caved in there) reads 360 minus its opening."""
        if self._angles is None:
            P = self.co[self.lv]
            a = self.co[self.lv[self.prv]] - P
            b = self.co[self.lv[self.nxt]] - P
            cr = np.cross(a, b)
            ang = np.degrees(np.arctan2(np.linalg.norm(cr, axis=1), (a * b).sum(axis=1)))
            # the turn at a corner, against the face's normal: < 0 where the outline turns back
            turn = (np.cross(-a, b) * self.normals[self.lf]).sum(axis=1)
            ok = (np.linalg.norm(a, axis=1) > 0) & (np.linalg.norm(b, axis=1) > 0)
            ang = np.where(turn < 0.0, 360.0 - ang, ang)
            self._angles = np.where(ok, ang, 0.0)
        return self._angles

    @property
    def centres(self) -> np.ndarray:
        if self._centres is None:
            if not len(self.lt):
                self._centres = np.zeros((0, 3))
            else:
                self._centres = np.add.reduceat(self.co[self.lv], self.ls, axis=0) / self.lt[:, None]
        return self._centres

    def face_normal(self, fi) -> np.ndarray:
        return self.normals[fi]

    def vertex_normals(self, verts) -> np.ndarray:
        out = np.zeros((len(verts), 3))
        N = self.normals
        for i, v in enumerate(verts):
            s = N[self.vert_faces[v]].sum(axis=0) if self.vert_faces[v] else np.zeros(3)
            ln = float(np.linalg.norm(s))
            out[i] = s / ln if ln > 0 else s
        return out

    def face_area(self, fi) -> float:
        return float(self.areas[fi])

    def corners(self, fi) -> list:
        """Corner angles of a face, in degrees (signed: a caved-in corner reads over 180)."""
        s = int(self.ls[fi])
        return self.angles[s:s + int(self.lt[fi])].tolist()

    def side_lengths(self, fi) -> np.ndarray:
        s = int(self.ls[fi])
        return self.sides[s:s + int(self.lt[fi])]

    def face_ring(self, faces, rings: int = 1) -> list:
        """Faces sharing a vertex with `faces`, `rings` rings out (without `faces`)."""
        have = {int(f) for f in faces}
        cur = sorted(have)
        out: list = []
        for _ in range(rings):
            nxt = sorted({g for f in cur for v in self.faces[f] for g in self.vert_faces[v]} - have)
            have.update(nxt)
            out += nxt
            cur = nxt
        return sorted(out)

    def kdtree(self):
        """A KD-tree of every point (built once)."""
        if getattr(self, "_kd", None) is None:
            from mathutils.kdtree import KDTree
            kd = KDTree(len(self.co))
            for i, c in enumerate(self.co.tolist()):
                kd.insert(c, i)
            kd.balance()
            self._kd = kd
        return self._kd

    def face_by_id(self) -> dict:
        return {int(k): i for i, k in enumerate(self.fid.tolist()) if k}

    def vert_by_id(self) -> dict:
        return {int(k): i for i, k in enumerate(self.vid.tolist()) if k}

    @property
    def edge_index(self) -> dict:
        if self._edge_index is None:
            self._edge_index = {(min(a, b), max(a, b)): i for i, (a, b) in enumerate(self.edges.tolist())}
        return self._edge_index

    def edge_of(self, a, b):
        return self.edge_index.get((min(a, b), max(a, b)))


def e_local(geo: Geo, faces) -> float:
    """The local edge: the median edge of the faces in the two rings outside the patch (the
    patch's own when there are none)."""
    ring = geo.face_ring(faces, 2)
    src = ring if ring else list(faces)
    es = sorted({e for f in src for e in geo.face_edges[f]})
    if not es:
        return geo.size * 1e-3
    E = geo.edges[es]
    return float(np.median(np.linalg.norm(geo.co[E[:, 0]] - geo.co[E[:, 1]], axis=1))) or geo.size * 1e-3


# ----------------------------------------------------------------------------- selection -> patches

class Patch:
    """One island of the working patch. Elements are stable ids (forge_id: index + 1 in the
    mesh the patch was read from), so a patch read from the edit mesh applies to a work copy.

    faces / selected: patch faces, and those of the selection itself (both sorted by id);
    verts: all points of the patch faces; border: points with a face outside the patch (pinned);
    pinned: points pinned for another reason (no fit record, on a made or kept face);
    inner: the points a tool may move. loops, euler: border loops and V - E + F (a disc has one
    loop and 1). share: the patch's faces against the part's. points: exactly two selected
    points (Follow crease's start and end), else []. left_out: faces left out by reason.
    refused / rows: a plain reason (rows of at most 44 characters) when it cannot be fixed."""

    def __init__(self):
        self.faces: list = []
        self.selected: list = []
        self.verts: list = []
        self.border: list = []
        self.pinned: list = []
        self.inner: list = []
        self.loops = 0
        self.euler = 0
        self.share = 0.0
        self.points: list = []
        self.left_out = {"made": 0, "kept": 0}
        self.refused = ""
        self.rows: list = []
        self.e_loc = 0.0

    @property
    def disc(self) -> bool:
        return self.loops == 1 and self.euler == 1

    def disc_rows(self) -> list:
        """The refusal of a tool that needs a disc (Rebuild, the graft), or []."""
        return [] if self.disc else wrap("This goes all the way round: select one side of it.")

    def grown(self) -> int:
        return len(self.faces) - len(self.selected)

    def __repr__(self):
        return f"Patch({len(self.faces)} faces, {len(self.inner)} inner, loops {self.loops}, euler {self.euler})"


def _selection_faces(geo: Geo) -> tuple:
    """(seed faces, two points or []) from the selection, in any select mode: faces; the faces on
    both sides of selected edges; the one-ring of selected points."""
    mode = geo.select_mode
    fsel = np.flatnonzero(geo.fsel)
    if "FACE" in mode and len(fsel):
        return sorted(int(f) for f in fsel), []
    esel = np.flatnonzero(geo.esel)
    if "EDGE" in mode and len(esel):
        return sorted({f for e in esel for f in geo.edge_faces[e]}), []
    vsel = np.flatnonzero(geo.vsel)
    if len(vsel):
        pts = [int(geo.vid[v]) for v in vsel] if len(vsel) == 2 else []
        return sorted({f for v in vsel for f in geo.vert_faces[v]}), pts
    if len(fsel):
        return sorted(int(f) for f in fsel), []
    return [], []


def _islands(geo: Geo, faces) -> list:
    """Faces that share a corner, grouped; each group sorted, groups by their lowest id."""
    faces = sorted(int(f) for f in faces)
    parent = {f: f for f in faces}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    by_vert: dict = {}
    for f in faces:
        for v in geo.faces[f]:
            if v in by_vert:
                a, b = find(by_vert[v]), find(f)
                if a != b:
                    parent[max(a, b)] = min(a, b)
            else:
                by_vert[v] = f
    groups: dict = {}
    for f in faces:
        groups.setdefault(find(f), []).append(f)
    return sorted(groups.values(), key=lambda g: min(int(geo.fid[f]) for f in g))


def _shape(geo: Geo, faces) -> tuple:
    """(border loops, V - E + F) of a set of faces."""
    fs = set(faces)
    verts = {v for f in faces for v in geo.faces[f]}
    edges = sorted({e for f in faces for e in geo.face_edges[f]})
    border = [e for e in edges if sum(1 for g in geo.edge_faces[e] if g in fs) == 1]
    # loops: connected groups of border edges
    parent = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for e in border:
        a, b = (int(x) for x in geo.edges[e])
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    loops = len({find(int(geo.edges[e][0])) for e in border})
    return loops, len(verts) - len(edges) + len(faces)


def patches(geo_or_bm, grow: int = 1, include_kept: bool = False, cap: float = CAP_SHARE,
            part_word: str = "the body", seeds=None) -> list:
    """The selection as working patches, one per island (faces sharing a corner), in order of
    their lowest face id. Each is the selection grown by `grow` rings; its outer border is
    pinned. Left out of every patch and pinned: made faces (forge_made != 0: no original under
    them), kept faces (forge_fix_keep, unless include_kept), and points with no fit record
    (forge_fit_src 0). A patch over `cap` of the part's faces is refused (Patch.refused /
    rows). seeds: face indices to use instead of the selection (Find problems' spots)."""
    geo = geo_or_bm if isinstance(geo_or_bm, Geo) else Geo(geo_or_bm)
    if seeds is None:
        seeds, points = _selection_faces(geo)
    else:
        seeds, points = sorted(int(f) for f in seeds), []
    out_mask = geo.made | (geo.keep if not include_kept else np.zeros(len(geo.faces), bool))
    left = {"made": int(sum(1 for f in seeds if geo.made[f])),
            "kept": int(sum(1 for f in seeds if geo.keep[f] and not geo.made[f])) if not include_kept else 0}
    seeds = [f for f in seeds if not out_mask[f]]
    if not seeds:
        p = Patch()
        p.left_out = left
        p.points = points
        if left["made"] or left["kept"]:
            p.refused = "left out"
            p.rows = wrap("These faces are kept as they are." if left["kept"] and not left["made"]
                          else "Nothing to fix here: these faces have no original under them.")
        else:
            p.refused = "nothing selected"
            p.rows = wrap("Select an area first, or press Find problems.")
        return [p]
    grown = set(seeds)
    cur = list(seeds)
    for _ in range(grow):
        nxt = sorted({g for f in cur for v in geo.faces[f] for g in geo.vert_faces[v]
                      if not out_mask[g]} - grown)
        grown.update(nxt)
        cur = nxt
    pinned_v = np.zeros(len(geo.co), bool)
    pinned_v[geo.fit == density.FIT_NONE] = True
    for f in np.flatnonzero(out_mask):
        pinned_v[list(geo.faces[f])] = True
    nfaces = max(1, int((~geo.made).sum()))
    out = []
    seed_set = set(seeds)
    for isl in _islands(geo, grown):
        fs = set(isl)
        p = Patch()
        p.faces = sorted(isl, key=lambda f: int(geo.fid[f]))
        p.selected = [f for f in p.faces if f in seed_set]
        verts = sorted({v for f in isl for v in geo.faces[f]})
        border = [v for v in verts if any(g not in fs for g in geo.vert_faces[v])]
        bset = set(border)
        p.verts = [int(geo.vid[v]) for v in verts]
        p.border = [int(geo.vid[v]) for v in border]
        p.pinned = [int(geo.vid[v]) for v in verts if pinned_v[v] and v not in bset]
        p.inner = [int(geo.vid[v]) for v in verts if v not in bset and not pinned_v[v]]
        p.loops, p.euler = _shape(geo, isl)
        p.share = len(isl) / nfaces
        p.points = points
        p.left_out = left
        p.e_loc = e_local(geo, isl)
        p.faces = [int(geo.fid[f]) for f in p.faces]
        p.selected = [int(geo.fid[f]) for f in p.selected]
        if p.share > cap:
            p.refused = "too big"
            p.rows = wrap(f"That is {round(100 * p.share)}% of {part_word}: select a smaller area, "
                          f"or use Run retopology for big changes.")
        out.append(p)
    return out


def patch_faces(geo: Geo, patch: Patch) -> list:
    """The patch's faces as indices into geo (by forge_id)."""
    by = geo.face_by_id()
    return [by[k] for k in patch.faces if k in by]


def patch_verts(geo: Geo, ids) -> list:
    by = geo.vert_by_id()
    return [by[k] for k in ids if k in by]


# ----------------------------------------------------------------------------- the original (Target)

class _Source:
    """The original's arrays and whole-part trees, cached per original and fit target."""

    def __init__(self, high, fit_target: dict, parts_cut):
        me = high.data
        if high.mode == "EDIT":
            high.update_from_editmode()
        nv, nf = len(me.vertices), len(me.polygons)
        co = np.empty(nv * 3, np.float32)
        me.vertices.foreach_get("co", co)
        self.co32 = co.reshape(-1, 3)
        self.co = self.co32.astype(np.float64)
        self.ls = np.empty(nf, np.int64)
        me.polygons.foreach_get("loop_start", self.ls)
        self.lt = np.empty(nf, np.int64)
        me.polygons.foreach_get("loop_total", self.lt)
        self.lv = np.empty(len(me.loops), np.int64)
        me.loops.foreach_get("vertex_index", self.lv)
        self.split = density.read_split(me)
        sa = me.attributes.get(density.STRICT_ATTR)
        self.strict = None                    # Step 4's plan: where the original is held strictly (the face)
        if sa is not None and sa.domain == "POINT" and sa.data_type == "FLOAT" and len(sa.data) == nv:
            self.strict = np.empty(nv, np.float32)
            sa.data.foreach_get("value", self.strict)
        self.me = me
        self.name = high.name
        self.fit_target = dict(fit_target or {})
        self.mirror = str(self.fit_target.get("mirror") or "")
        self.x0 = float(self.fit_target.get("x0") or 0.0)
        self.sign = 1.0 if self.mirror == "left" else -1.0
        self.parts_cut = sorted(int(k) for k in parts_cut)
        size = float(np.linalg.norm(self.co.max(axis=0) - self.co.min(axis=0))) if nv else 1.0
        self.size = size or 1.0
        self.trees: dict = {}
        self.factors = None
        self._pn = None
        self._pa = None
        self._box = None

    def alive(self) -> bool:
        try:
            return len(self.me.vertices) == len(self.co)
        except ReferenceError:
            return False

    def poly_normals(self) -> np.ndarray:
        """Unit normal of every polygon of the original (Newell's sum, once)."""
        if self._pn is None:
            nl = len(self.lv)
            nxt = np.arange(1, nl + 1)
            if len(self.ls):
                nxt[self.ls + self.lt - 1] = self.ls
            P, Q = self.co[self.lv], self.co[self.lv[nxt]] if nl else self.co[:0]
            cr = np.cross(P, Q) if nl else np.zeros((0, 3))
            n = np.add.reduceat(cr, self.ls, axis=0) if len(self.ls) else np.zeros((0, 3))
            ln = np.linalg.norm(n, axis=1, keepdims=True)
            self._pn = np.where(ln > 0, n / np.where(ln > 0, ln, 1.0), 0.0)
            self._pa = 0.5 * ln[:, 0] if len(ln) else np.zeros(0)
        return self._pn

    def poly_areas(self) -> np.ndarray:
        if self._pa is None:
            self.poly_normals()
        return self._pa

    def poly_boxes(self) -> tuple:
        """Each polygon's bounding box (lo (nf, 3), hi (nf, 3)), once."""
        if self._box is None:
            if len(self.ls):
                P = self.co[self.lv]
                self._box = (np.minimum.reduceat(P, self.ls, axis=0), np.maximum.reduceat(P, self.ls, axis=0))
            else:
                self._box = (np.zeros((0, 3)), np.zeros((0, 3)))
        return self._box

    def poly_loops(self, polys: np.ndarray) -> tuple:
        """(loop indices, the polygon of each, the next loop round its polygon) of some polygons."""
        polys = np.asarray(polys, np.int64)
        cnt = self.lt[polys]
        if not len(polys):
            z = np.zeros(0, np.int64)
            return z, z, z
        start = np.repeat(self.ls[polys], cnt)
        first = np.repeat(np.cumsum(cnt) - cnt, cnt)
        off = np.arange(int(cnt.sum())) - first
        loops = start + off
        owner = np.repeat(polys, cnt)
        nxt = start + (off + 1) % np.repeat(cnt, cnt)
        return loops, owner, nxt

    def poly_mask(self, key) -> np.ndarray:
        """Which of the original's polygons stand for fit source `key`: 'whole'; 'kept' (the
        body's kept side: a corner on it, cut-off parts' own faces left out); ('part', k): the
        faces whose corners all carry forge_split == k (the whole original when it has none)."""
        nf = len(self.ls)
        if key == "whole" or nf == 0:
            return np.ones(nf, bool)
        if key == "kept":
            on = self.sign * (self.co[:, 0] - self.x0) >= 0.0
            m = np.maximum.reduceat(on[self.lv].astype(np.int8), self.ls) > 0
            if self.split is not None and self.parts_cut:
                cut = np.isin(self.split, self.parts_cut)
                m &= ~(np.minimum.reduceat(cut[self.lv].astype(np.int8), self.ls) > 0)
            return m
        k = int(key[1])
        if self.split is None:
            return np.ones(nf, bool)
        own = (self.split == k)
        m = np.minimum.reduceat(own[self.lv].astype(np.int8), self.ls) > 0
        return m if m.any() else np.ones(nf, bool)

    def tree(self, key):
        """The whole-part tree of a fit source (built once): the original itself through
        density.source_tree (FromObject when that gives the same tree), a kept-side or part
        crop through a temporary mesh. Returns (tree, polygon map or None)."""
        if key not in self.trees:
            if key == "whole":
                self.trees[key] = (density.source_tree(self.me), None)
            else:
                mask = self.poly_mask(key)
                if mask.all():
                    self.trees[key] = self.tree("whole")
                else:
                    self.trees[key] = self._sub_tree(np.flatnonzero(mask))
        return self.trees[key]

    def _sub_tree(self, polys: np.ndarray):
        """A tree of some of the original's polygons (through a temporary mesh written with
        foreach_set, so the tree is built in C), with the map back to the original's indices."""
        loops = self.poly_loops(polys)[0]
        used = np.unique(self.lv[loops]) if len(loops) else np.zeros(0, np.int64)
        remap = np.full(len(self.co), -1, np.int64)
        remap[used] = np.arange(len(used))
        tmp = bpy.data.meshes.new("forge_fix_crop")
        try:
            tmp.vertices.add(len(used))
            tmp.vertices.foreach_set("co", self.co32[used].ravel())
            tmp.loops.add(len(loops))
            tmp.loops.foreach_set("vertex_index", remap[self.lv[loops]].astype(np.int32))
            tmp.polygons.add(len(polys))
            lt = self.lt[polys].astype(np.int32)
            tmp.polygons.foreach_set("loop_start", (np.cumsum(lt) - lt).astype(np.int32))
            tmp.update(calc_edges=True)
            tree = density.source_tree(tmp)
        finally:
            bpy.data.meshes.remove(tmp)
        return tree, polys

    def crop(self, key, centres: np.ndarray, radius: float):
        """A cropped tree round some points (high space): every polygon of the source whose own
        box comes within `radius` of the points' box - so every polygon within `radius` of a
        point is in it, however big the original's faces are - with the map back to the
        original's polygons and the points (a KD-tree, for the reach check of _Crop). None when
        no polygon is that near."""
        centres = np.asarray(centres, np.float64).reshape(-1, 3)
        if not len(centres) or not len(self.ls):
            return None
        lo, hi = centres.min(axis=0) - radius, centres.max(axis=0) + radius
        blo, bhi = self.poly_boxes()
        m = np.all((bhi >= lo) & (blo <= hi), axis=1) & self.poly_mask(key)
        polys = np.flatnonzero(m)
        if not len(polys):
            return None
        tree, pmap = self._sub_tree(polys)
        from mathutils.kdtree import KDTree
        kd = KDTree(len(centres))
        for i, c in enumerate(centres.tolist()):
            kd.insert(c, i)
        kd.balance()
        return _Crop(tree, pmap, kd, float(radius))

    def crop_tree(self, key, centres: np.ndarray, radius: float):
        """(tree, polygon map) of crop(), or None."""
        c = self.crop(key, centres, radius)
        return None if c is None else (c.tree, c.pmap)

    def vertex_factors(self) -> np.ndarray | None:
        """The detail map's edge factor per point of the original (None without a map)."""
        if self.factors is None:
            self.factors = density.vertex_factors(self.me) if density.QR_ATTR in self.me.color_attributes \
                else False
        return None if self.factors is False else self.factors


class _Crop:
    """The original cropped round a patch: a tree of every polygon within `radius` of the patch
    points (and more), the map back to the original's polygons, and the patch points. A lookup
    from p answered within radius - |p - its nearest patch point| is the whole tree's own answer
    (nothing nearer can lie outside the crop); any other is asked of the whole tree."""

    __slots__ = ("kd", "pmap", "radius", "tree")

    def __init__(self, tree, pmap, kd, radius):
        self.tree, self.pmap, self.kd, self.radius = tree, pmap, kd, radius

    def room(self, v) -> float:
        return self.radius - self.kd.find(v)[2]


class Hit:
    __slots__ = ("co", "dist", "index", "no")

    def __init__(self, co, no, index, dist):
        self.co, self.no, self.index, self.dist = co, no, index, dist


class Hits:
    """Lookups of many points at once (low space): co, no (n, 3), index (the original's polygon,
    -1 when none), dist (n,), found (n,) bool. hits[i] is the Hit or None."""

    __slots__ = ("co", "dist", "found", "index", "no")

    def __init__(self, n: int):
        self.co, self.no = np.zeros((n, 3)), np.zeros((n, 3))
        self.index = np.full(n, -1, np.int64)
        self.dist = np.full(n, np.inf)
        self.found = np.zeros(n, bool)

    def __len__(self):
        return len(self.found)

    def __getitem__(self, i):
        if not self.found[i]:
            return None
        return Hit(self.co[i].copy(), self.no[i].copy(), int(self.index[i]), float(self.dist[i]))


class Target:
    """What each point of the new mesh is compared with: the surface Step 4 fitted it to.

    Per point, its fit source (forge_fit_src): 1 the mirrored body - on the kept side the
    original's kept side, on the mirrored side the same reflected across x = x0 (the query
    reflected, the hit reflected back, its normal too); 2 the whole original as it is; 3 + k the
    original's faces of cut-off part k (forge_split == k on the high). The low's points are
    brought into the high's own space with its matrix (the offset Compare with original gives
    it removed, as prepare_retopo does), and hits back into the low's.

    Lookup rules, as Step 4's fit: a hit counts only if it faces the point (FACING) within
    REACH local edges; a ray hit farther than STAND_FOR x the nearest point (+ FIT_SLACK x e) is
    not this point's surface, the nearest facing point is used instead. So a wing or an ear
    never snaps to its far side.

    Target.for_low(low, high, fit_target): fit_target is the Step 4 report's
    {mirror: 'left' | 'right' | '', x0, side}; without it, it is measured (density.mirror_plane,
    the same measure Step 4 used, and the kept side from where the low lies on the original).
    target.local(points, radius): the same with cropped trees round the points (per patch); a
    lookup the crop cannot answer for sure (the point too far out) is asked of the whole tree,
    so a local target answers every lookup as the whole one does.

    Every lookup has a many-points form (nearest_many, ray_many, surface_many, normal_at_many:
    one pass, arrays in and out) and a one-point form (nearest, ray, surface, normal_at)."""

    def __init__(self, src: _Source, l2h, region=None):
        self.src = src
        self.l2h = l2h
        self.h2l = None if l2h is None else np.linalg.inv(l2h)
        # (normals go through the inverse transpose; kept, not inverted per lookup)
        self._nl2h = None if l2h is None else np.linalg.inv(l2h[:3, :3])
        self._nh2l = None if l2h is None else np.linalg.inv(self.h2l[:3, :3])
        self._scale = 1.0 if self.h2l is None else float(abs(np.linalg.det(self.h2l[:3, :3])) ** (1.0 / 3.0))
        self.region = region
        self._trees: dict = {}
        self.faces_cache: dict = {}          # per face of a low: its samples' lookups (measures on a patch)

    # -- construction
    @classmethod
    def for_low(cls, low, high, fit_target: dict | None = None, fit=None):
        """fit: the low's fit sources (else read from its mesh, synced first in Edit Mode)."""
        if fit is None:
            bm = edit_bmesh(low)
            if bm is not None:
                lay = bm.verts.layers.int.get(FIT_ATTR)
                fit = np.array([v[lay] for v in bm.verts], np.int64) if lay is not None else None
            else:
                fit = density.read_fit_src(low.data)
        fit = np.zeros(0, np.int64) if fit is None else np.asarray(fit, np.int64)
        parts_cut = sorted({int(v) - density.FIT_PART for v in np.unique(fit) if v >= density.FIT_PART})
        l2h = _low_to_high(low, high)
        ft = dict(fit_target) if fit_target else None
        if ft is None:
            ft = {"mirror": "", "x0": 0.0, "side": ""}
            if (fit == density.FIT_MIRRORED).any():
                ft["x0"] = float(density.mirror_plane(high.data))
                ft["mirror"] = _kept_side(low, high, fit, ft["x0"], l2h)
                ft["side"] = ft["mirror"]
        # (the mesh's session id too: a scene read anew can hold another mesh of the same name)
        key = (high.name, getattr(high.data, "session_uid", 0), len(high.data.vertices), len(high.data.polygons),
               str(ft.get("mirror") or ""), repr(float(ft.get("x0") or 0.0)), tuple(parts_cut))
        src = _CACHE.get(key)
        if src is not None and not src.alive():
            src = None
        if src is None:
            src = _CACHE[key] = _Source(high, ft, parts_cut)
        return cls(src, l2h)

    def local(self, points_low: np.ndarray, radius: float) -> Target:
        """The same target with trees cropped to the original within `radius` of the points
        (the low's space) and of their mirror images (for the kept side)."""
        return Target(self.src, self.l2h, region=(np.asarray(points_low, np.float64).reshape(-1, 3), float(radius)))

    # -- spaces
    def to_high(self, P: np.ndarray) -> np.ndarray:
        P = np.asarray(P, np.float64)
        return P if self.l2h is None else P @ self.l2h[:3, :3].T + self.l2h[:3, 3]

    def to_low(self, P: np.ndarray) -> np.ndarray:
        P = np.asarray(P, np.float64)
        return P if self.h2l is None else P @ self.h2l[:3, :3].T + self.h2l[:3, 3]

    def dir_to_high(self, D: np.ndarray) -> np.ndarray:
        D = np.asarray(D, np.float64)
        if self.l2h is None:
            return D
        out = D @ self._nl2h                         # normals: inverse transpose
        return out / np.maximum(np.linalg.norm(out, axis=-1, keepdims=True), 1e-300)

    def dir_to_low(self, D: np.ndarray) -> np.ndarray:
        D = np.asarray(D, np.float64)
        if self.h2l is None:
            return D
        out = D @ self._nh2l
        return out / np.maximum(np.linalg.norm(out, axis=-1, keepdims=True), 1e-300)

    @property
    def mirrored(self) -> bool:
        return self.src.mirror in ("left", "right")

    def reflect(self, P: np.ndarray) -> np.ndarray:
        """Mirror points across the plane x = x0 (high space)."""
        Q = np.array(P, np.float64)
        Q[..., 0] = 2.0 * self.src.x0 - Q[..., 0]
        return Q

    def on_mirrored_side(self, Ph: np.ndarray) -> np.ndarray:
        return self.src.sign * (np.asarray(Ph)[..., 0] - self.src.x0) < 0.0

    def _dist_scale(self) -> float:
        """Low distances per high distance (1 unless the objects differ in scale)."""
        return self._scale

    # -- trees
    @staticmethod
    def key_of(src: int):
        if src == density.FIT_MIRRORED:
            return "kept"
        if src >= density.FIT_PART:
            return ("part", int(src) - density.FIT_PART)
        return "whole"

    def _key(self, src: int):
        key = self.key_of(int(src))
        return "whole" if key == "kept" and not self.mirrored else key

    def _lookup(self, key) -> tuple:
        """(crop or None, (whole-part tree, polygon map)) of a fit source key."""
        if key not in self._trees:
            crop = None
            if self.region is not None:
                P, r = self.region
                Ph = self.to_high(P)
                if key == "kept":
                    side = self.on_mirrored_side(Ph)
                    Ph = np.where(side[:, None], self.reflect(Ph), Ph)
                crop = self.src.crop(key, Ph, r / self._scale)
            self._trees[key] = (crop, self.src.tree(key))
        return self._trees[key]

    def tree_for(self, src: int):
        """(tree, polygon map or None) for fit source `src` (high space): the crop of a local
        target (the whole-part tree where nothing is near), else the whole-part tree."""
        crop, whole = self._lookup(self._key(src))
        return (crop.tree, crop.pmap) if crop is not None else whole

    # -- lookups in high space (points already on the kept side), one source key at a time
    def _near_h(self, key, Ph, reach) -> list:
        """Per point: (co, no, polygon, dist) of the nearest original point within reach (None:
        no limit), or None."""
        from mathutils import Vector
        crop, (tree, pmap) = self._lookup(key)
        out = []
        for i, p in enumerate(Ph.tolist()):
            v = Vector(p)
            r = None if reach is None else float(reach[i])
            if crop is not None:
                room = crop.room(v)
                h = crop.tree.find_nearest(v) if r is None else crop.tree.find_nearest(v, r)
                if h[0] is not None and h[3] <= room:
                    out.append((h[0], h[1], int(crop.pmap[h[2]]), h[3]))
                    continue
                if h[0] is None and r is not None and r <= room:
                    out.append(None)
                    continue
            if tree is None:
                out.append(None)
                continue
            h = tree.find_nearest(v) if r is None else tree.find_nearest(v, r)
            out.append(None if h[0] is None else (h[0], h[1], int(pmap[h[2]]) if pmap is not None else h[2], h[3]))
        return out

    def _ties_h(self, key, Ph, D0, eps) -> list:
        """Per point: every polygon of the original as near as its nearest one (within D0 + eps,
        high space), [(co, no, polygon)] by polygon, the nearest point of each."""
        from mathutils import Vector
        crop, (tree, pmap) = self._lookup(key)
        out = []
        for p, d0 in zip(Ph.tolist(), np.asarray(D0, np.float64).tolist()):
            v = Vector(p)
            R = d0 + eps
            if crop is not None and R <= crop.room(v):
                res, pm = crop.tree.find_nearest_range(v, R), crop.pmap
            elif tree is not None:
                res, pm = tree.find_nearest_range(v, R), pmap
            else:
                out.append([])
                continue
            best: dict = {}
            for h in res:
                k = int(pm[h[2]]) if pm is not None else int(h[2])
                if k not in best or h[3] < best[k][3]:
                    best[k] = h
            out.append([(best[k][0], best[k][1], k) for k in sorted(best)])
        return out

    def nearest_ties_many(self, P, S, D, eps: float) -> tuple:
        """Per point (low space; D: its distance to its nearest original point): every polygon of
        its own original as near as that one, within eps. A nearest-point lookup picks one of
        them by the last bits of the coordinates - over the original's sharp crease, between the
        two sides of a thin sheet - and so by the model's scale; a test that looks at all of them
        does not. Returns flat arrays (point, co, no, polygon), ordered by point then polygon,
        low space (few objects: a whole part's samples are kept)."""
        Ph, flip = self._query_points(P, S)
        D = np.broadcast_to(np.asarray(D, np.float64), (len(Ph),)) / self._scale
        owner, cos, nos, polys = [], [], [], []
        for key, idx in self._groups(S, len(Ph)).items():
            res = self._ties_h(key, Ph[idx], D[idx], eps / self._scale)
            for i, row in zip(idx, res):
                for h in row:
                    owner.append(i)
                    cos.append(h[0][:])
                    nos.append(h[1][:])
                    polys.append(h[2])
        if not owner:
            return np.zeros(0, np.int64), np.zeros((0, 3)), np.zeros((0, 3)), np.zeros(0, np.int64)
        own = np.asarray(owner, np.int64)
        co, no = np.asarray(cos, np.float64), np.asarray(nos, np.float64)
        poly = np.asarray(polys, np.int64)
        fl = flip[own]
        if fl.any():
            co[fl] = self.reflect(co[fl])
            no[fl, 0] *= -1.0
        co, no = self.to_low(co), self.dir_to_low(no)
        order = np.lexsort((poly, own))
        return own[order], co[order], no[order], poly[order]

    def _ray_h(self, key, Ph, Dh, reach) -> list:
        """Per point: (co, no, polygon, dist) of the first original surface along the direction
        within reach, or None."""
        from mathutils import Vector
        crop, (tree, pmap) = self._lookup(key)
        out = []
        for i, (p, d) in enumerate(zip(Ph.tolist(), Dh.tolist())):
            v, dv, r = Vector(p), Vector(d), float(reach[i])
            if crop is not None:
                room = crop.room(v)
                h = crop.tree.ray_cast(v, dv, r)
                if h[0] is not None and h[3] <= room:
                    out.append((h[0], h[1], int(crop.pmap[h[2]]), h[3]))
                    continue
                if h[0] is None and r <= room:
                    out.append(None)
                    continue
            if tree is None:
                out.append(None)
                continue
            h = tree.ray_cast(v, dv, r)
            out.append(None if h[0] is None else (h[0], h[1], int(pmap[h[2]]) if pmap is not None else h[2], h[3]))
        return out

    def _smooth_h(self, key, Q, D0, rho) -> np.ndarray:
        """The original's normal under points (high space; D0: each point's distance to the
        original): its polygons' normals within rho of the foot, weighted (1 - (s / rho)^2)^2 x
        the polygon's area (at most the disc's). s is a polygon's offset along the surface from the
        foot, sqrt(d^2 - d0^2) with d its distance from the point itself - on a flat original
        exactly the distance from the foot - so no foot point is ever picked: where a point sits
        over a groove (as near to both sides) both sides count alike, and the normal moves
        smoothly with the point everywhere, also as the point crosses from one facet's reach to
        the next."""
        from mathutils import Vector
        crop, (tree, pmap) = self._lookup(key)
        PN, PA = self.src.poly_normals(), self.src.poly_areas()
        cap = math.pi * rho * rho
        out = np.zeros((len(Q), 3))
        for i, (q, d0) in enumerate(zip(Q.tolist(), np.asarray(D0, np.float64).tolist())):
            v = Vector(q)
            R = math.sqrt(d0 * d0 + rho * rho)
            if crop is not None and R <= crop.room(v):
                res, pm = crop.tree.find_nearest_range(v, R), crop.pmap
            elif tree is not None:
                res, pm = tree.find_nearest_range(v, R), pmap
            else:
                continue
            best: dict = {}
            for h in res:
                k = int(pm[h[2]]) if pm is not None else int(h[2])
                if k not in best or h[3] < best[k]:
                    best[k] = h[3]
            if not best:
                continue
            ks = sorted(best)
            d = np.array([best[k] for k in ks])
            d0 = min(d0, float(d.min()))
            # (in s^2 = d^2 - d0^2, never s: its square root would blow the float32 noise of the
            # tree's distances up near the foot)
            s2 = np.maximum(d * d - d0 * d0, 0.0) / (rho * rho)
            w = (1.0 - np.minimum(s2, 1.0)) ** 2 * np.minimum(PA[ks], cap)
            s = w @ PN[ks]
            ln = float(np.linalg.norm(s))
            out[i] = s / ln if ln > 0 else PN[ks[0]]
        return out

    # -- lookups (low space in and out)
    def _groups(self, S, n: int) -> dict:
        """The points by the tree their fit source looks in: key -> their indices, ascending."""
        S = np.broadcast_to(np.asarray(S, np.int64), (n,))
        groups: dict = {}
        for s in np.unique(S).tolist():
            groups.setdefault(self._key(s), []).append(np.flatnonzero(S == s))
        return {k: np.sort(np.concatenate(v)).tolist() for k, v in groups.items()}

    def _query_points(self, P, S) -> tuple:
        """(high-space points, on the kept side where mirrored, flip mask, source per point)."""
        P = np.asarray(P, np.float64).reshape(-1, 3)
        S = np.broadcast_to(np.asarray(S, np.int64), (len(P),))
        Ph = self.to_high(P)
        flip = np.zeros(len(P), bool)
        if self.mirrored:
            flip = (S == density.FIT_MIRRORED) & self.on_mirrored_side(Ph)
            if flip.any():
                Ph = np.where(flip[:, None], self.reflect(Ph), Ph)
        return Ph, flip

    def _fill(self, out: Hits, idx, res, flip) -> None:
        """Write high-space results back into low-space hits."""
        got = [j for j, h in enumerate(res) if h is not None]
        if not got:
            return
        ii = np.asarray(idx, np.int64)[got]
        co = np.array([res[j][0][:] for j in got], np.float64)
        no = np.array([res[j][1][:] for j in got], np.float64)
        fl = flip[ii]
        if fl.any():
            co[fl] = self.reflect(co[fl])
            no[fl, 0] *= -1.0
        out.co[ii] = self.to_low(co)
        out.no[ii] = self.dir_to_low(no)
        out.index[ii] = [res[j][2] for j in got]
        out.dist[ii] = [res[j][3] * self._scale for j in got]
        out.found[ii] = True

    def nearest_many(self, P, S, reach=None) -> Hits:
        """The nearest point of each point's own surface (any facing), within reach (None: no
        limit; a number or one per point)."""
        Ph, flip = self._query_points(P, S)
        out = Hits(len(Ph))
        R = None if reach is None else np.broadcast_to(np.asarray(reach, np.float64), (len(Ph),)) / self._scale
        for key, idx in self._groups(S, len(Ph)).items():
            res = self._near_h(key, Ph[idx], None if R is None else R[idx])
            self._fill(out, idx, res, flip)
        return out

    def ray_many(self, P, D, S, reach) -> Hits:
        """The first surface of each point's own original along a direction, within reach."""
        Ph, flip = self._query_points(P, S)
        Dh = self.dir_to_high(np.asarray(D, np.float64).reshape(-1, 3))
        if flip.any():
            Dh = Dh.copy()
            Dh[flip, 0] *= -1.0
        out = Hits(len(Ph))
        R = np.broadcast_to(np.asarray(reach, np.float64), (len(Ph),)) / self._scale
        for key, idx in self._groups(S, len(Ph)).items():
            res = self._ray_h(key, Ph[idx], Dh[idx], R[idx])
            self._fill(out, idx, res, flip)
        return out

    def normal_at_many(self, P, S, radius, reach=None) -> tuple:
        """The original's normal under each point (its own surface), averaged over its facets
        within `radius` of the foot (low space; _smooth_h): (normals (n, 3), found: the original
        within reach)."""
        Ph, flip = self._query_points(P, S)
        out = np.zeros((len(Ph), 3))
        found = np.zeros(len(Ph), bool)
        R = None if reach is None else np.broadcast_to(np.asarray(reach, np.float64), (len(Ph),)) / self._scale
        rho = float(radius) / self._scale
        for key, idx in self._groups(S, len(Ph)).items():
            res = self._near_h(key, Ph[idx], None if R is None else R[idx])
            got = [j for j, h in enumerate(res) if h is not None]
            if not got:
                continue
            ii = np.asarray(idx, np.int64)[got]
            N = self._smooth_h(key, Ph[ii], [res[j][3] for j in got], rho)
            fl = flip[ii]
            if fl.any():
                N[fl, 0] *= -1.0
            out[ii] = self.dir_to_low(N)
            found[ii] = True
        return out, found

    def surface_many(self, P, N, S, E) -> Hits:
        """Each point's own surface by Step 4's rules (surface())."""
        P = np.asarray(P, np.float64).reshape(-1, 3)
        N = np.asarray(N, np.float64).reshape(-1, 3)
        E = np.broadcast_to(np.asarray(E, np.float64), (len(P),))
        reach = REACH * E
        up, down = self.ray_many(P, N, S, reach), self.ray_many(P, -N, S, reach)
        near = self.nearest_many(P, S, reach)
        out = Hits(len(P))
        for i in range(len(P)):
            best = None
            for h in (up, down):
                if h.found[i] and float(h.no[i] @ N[i]) > FACING and (best is None or h.dist[i] < best.dist[i]):
                    best = h
            nr = near if near.found[i] and float(near.no[i] @ N[i]) > 0.0 else None
            if best is not None and nr is not None and best.dist[i] > STAND_FOR * nr.dist[i] + FIT_SLACK * E[i]:
                best = nr
            use = best if best is not None else nr
            if use is not None:
                out.co[i], out.no[i], out.index[i], out.dist[i] = use.co[i], use.no[i], use.index[i], use.dist[i]
                out.found[i] = True
        return out

    # -- one point
    def nearest(self, p_low, src: int, reach: float | None = None) -> Hit | None:
        """The nearest point of the point's own surface (any facing), or None."""
        return self.nearest_many(np.asarray(p_low, np.float64).reshape(1, 3), [int(src)], reach)[0]

    def ray(self, p_low, d_low, src: int, reach: float) -> Hit | None:
        return self.ray_many(np.asarray(p_low, np.float64).reshape(1, 3),
                             np.asarray(d_low, np.float64).reshape(1, 3), [int(src)], reach)[0]

    def normal_at(self, p_low, src: int, radius: float, reach: float | None = None) -> np.ndarray | None:
        N, ok = self.normal_at_many(np.asarray(p_low, np.float64).reshape(1, 3), [int(src)], radius, reach)
        return N[0] if ok[0] else None

    def surface(self, p_low, n_low, src: int, e: float) -> Hit | None:
        """The point's own surface, by Step 4's rules: along the normal both ways, the nearest
        hit facing it within REACH x e; the nearest facing point instead when the ray found none
        or ran on (farther than STAND_FOR x the nearest + FIT_SLACK x e); None when nothing
        facing it lies within reach (a point pushed through a thin part)."""
        return self.surface_many(np.asarray(p_low, np.float64).reshape(1, 3),
                                 np.asarray(n_low, np.float64).reshape(1, 3), [int(src)], float(e))[0]

    def project(self, P, N, S, E) -> tuple:
        """Each point onto its own surface (surface()): (points, normals, found mask), low space."""
        P = np.asarray(P, np.float64).reshape(-1, 3)
        h = self.surface_many(P, N, S, E)
        out = np.where(h.found[:, None], h.co, P)
        return out, h.no, h.found.copy()

    def _prep(self, p_low, src):
        ph = self.to_high(np.asarray(p_low, np.float64).reshape(1, 3))[0]
        flip = bool(int(src) == density.FIT_MIRRORED and self.mirrored and self.on_mirrored_side(ph))
        if flip:
            ph = self.reflect(ph)
        return ph, flip

    # -- the original's creases
    def crease_points(self, centres_low: np.ndarray, radius: float, e: float, src: int, where: str | None = None) -> dict:
        """Points of the original's sharp creases within `radius` of the points (low space), for
        fit source `src`: the midpoints of the original's edges whose faces meet at SHARP degrees
        or more, kept where the original's normal turns SHARP degrees or more across
        +- SHARP_HALF x e (sampled every SHARP_STEP x e across; the normal at each sample
        averaged over its facets within SMOOTH x the half width, so the test moves smoothly with
        the model's last float bits) - a crease at the low's own scale, not a fold of the
        original's finer facets. The original's polygons are taken by their extent (any polygon
        whose box comes within radius), not by their corners. where: 'strict' (only where Step
        4's plan holds the original strictly, none without a plan) or 'all' (everywhere: Follow
        crease, and Auto fix's crease rungs on the director's own selection); CREASE_WHERE when
        None. Returns {'co', 'no', 'dir' (along the crease), 'edge' (the original's two vertex
        ids, for chaining)}, low space."""
        from mathutils.kdtree import KDTree
        centres_low = np.asarray(centres_low, np.float64).reshape(-1, 3)
        empty = {"co": np.zeros((0, 3)), "no": np.zeros((0, 3)), "dir": np.zeros((0, 3)),
                 "edge": np.zeros((0, 2), np.int64)}
        if not len(centres_low):
            return empty
        S = self.src
        Ph = self.to_high(centres_low)
        flip = int(src) == density.FIT_MIRRORED and self.mirrored
        if flip:
            side = self.on_mirrored_side(Ph)
            Ph = np.where(side[:, None], self.reflect(Ph), Ph)
        key = self._key(int(src))
        rh = radius / self._scale
        lo, hi = Ph.min(axis=0) - rh, Ph.max(axis=0) + rh
        blo, bhi = S.poly_boxes()
        pm = np.all((bhi >= lo) & (blo <= hi), axis=1) & S.poly_mask(key)
        polys = np.flatnonzero(pm)
        if not len(polys):
            return empty
        # edge -> faces among the cropped polygons
        loops, F, nxt = S.poly_loops(polys)
        A, B = S.lv[loops], S.lv[nxt]
        lo_v, hi_v = np.minimum(A, B), np.maximum(A, B)
        order = np.lexsort((F, hi_v, lo_v))
        lo_v, hi_v, F = lo_v[order], hi_v[order], F[order]
        same = (lo_v[1:] == lo_v[:-1]) & (hi_v[1:] == hi_v[:-1])
        pair = np.flatnonzero(same)
        if not len(pair):
            return empty
        fa, fb = F[pair], F[pair + 1]
        ea, eb = lo_v[pair], hi_v[pair]
        PN = S.poly_normals()
        na, nb = PN[fa], PN[fb]
        dots = np.clip((na * nb).sum(axis=1), -1.0, 1.0)
        sharp = np.flatnonzero(np.degrees(np.arccos(dots)) >= SHARP)
        if (CREASE_WHERE if where is None else where) == "strict":
            # where Step 4's plan holds the original strictly (the face: carve cuts its creases
            # in, its rows measure how many it keeps); elsewhere a crease the remesher bridges
            # goes into the detail bake's normal map, as Step 4 says. With no plan (a prop, a
            # run with Detail focus 0, a body whose joints were not found) Step 4 cuts and
            # measures no crease at all (carve: 'no strict region'; crease_kept: {}), so none
            # is judged here either.
            if S.strict is None:
                return empty
            st = S.strict < STRICT_BELOW
            sharp = sharp[st[ea[sharp]] & st[eb[sharp]]]
        if not len(sharp):
            return empty
        mid = 0.5 * (S.co[ea] + S.co[eb])
        # only near the points asked about
        kd = KDTree(len(Ph))
        for i, c in enumerate(Ph.tolist()):
            kd.insert(c, i)
        kd.balance()
        keep = np.array([i for i in sharp.tolist() if kd.find(mid[i].tolist())[2] <= rh], np.int64)
        if not len(keep):
            return empty
        n = na[keep] + nb[keep]
        ln = np.linalg.norm(n, axis=1)
        d = S.co[eb[keep]] - S.co[ea[keep]]
        dl = np.linalg.norm(d, axis=1)
        ok = (ln > 1e-12) & (dl > 0)
        keep, n, d, ln, dl = keep[ok], n[ok], d[ok], ln[ok], dl[ok]
        if not len(keep):
            return empty
        n = n / ln[:, None]
        d = d / dl[:, None]
        u = np.cross(n, d)
        half = SHARP_HALF * e / self._scale
        step = SHARP_STEP * e / self._scale
        ks = list(range(-int(half / step + 1e-9), int(half / step + 1e-9) + 1))
        if len(ks) < 2:
            return empty
        # every sample of every edge in one pass: the nearest original point, then its normal
        Q = (mid[keep][:, None, :] + u[:, None, :] * (np.array(ks, np.float64) * step)[None, :, None]).reshape(-1, 3)
        reach = np.repeat(2.0 * half + dl, len(ks))
        res = self._near_h(key, Q, reach)
        got = np.array([h is not None for h in res], bool)
        D0 = np.array([h[3] if h is not None else 0.0 for h in res], np.float64)
        Nn = np.zeros_like(Q)
        if got.any():
            Nn[got] = self._smooth_h(key, Q[got], D0[got], SMOOTH * half)
        Nn = Nn.reshape(len(keep), len(ks), 3)
        got = got.reshape(len(keep), len(ks))
        co, no, dr, ed = [], [], [], []
        for j, i in enumerate(keep.tolist()):
            g = Nn[j][got[j]]
            if len(g) < 2:
                continue
            turn = math.degrees(math.acos(float(np.clip((g @ g.T).min(), -1.0, 1.0))))
            if turn < SHARP:
                continue
            co.append(mid[i])
            no.append(n[j])
            dr.append(d[j])
            ed.append((int(ea[i]), int(eb[i])))
        if not co:
            return empty
        co, no, dr = np.array(co), np.array(no), np.array(dr)
        if flip:
            # (the crease points of the kept side stand for both sides: each asked-about point on
            # the mirrored side gets the reflected ones)
            ref = self.reflect(co)
            Pc = self.to_high(centres_low)
            mside = self.on_mirrored_side(Pc)
            out_co, out_no, out_d, out_e = [], [], [], []
            if (~mside).any():
                out_co.append(co), out_no.append(no), out_d.append(dr), out_e.append(np.array(ed))
            if mside.any():
                m = np.array([-1.0, 1.0, 1.0])
                out_co.append(ref), out_no.append(no * m), out_d.append(dr * m)
                out_e.append(np.array(ed) + len(S.co))          # (other ids: never chained across)
            co, no, dr = np.concatenate(out_co), np.concatenate(out_no), np.concatenate(out_d)
            ed = np.concatenate(out_e)
        return {"co": self.to_low(co), "no": self.dir_to_low(no), "dir": self.dir_to_low(dr),
                "edge": np.asarray(ed, np.int64).reshape(-1, 2)}

    def factors_near(self, p_low, radius: float, src: int) -> np.ndarray:
        """The detail map's edge factors (Quad Remesher's colour code) of the original's points
        within `radius` of a point."""
        fac = self.src.vertex_factors()
        if fac is None:
            return np.zeros(0)
        ph, _flip = self._prep(p_low, src)
        r = radius / self._dist_scale()
        box = np.flatnonzero(np.all(np.abs(self.src.co - ph) <= r, axis=1))
        d = np.linalg.norm(self.src.co[box] - ph, axis=1)
        return fac[box[d <= r]]


def _basis_without_offset(high):
    """The high's world matrix with location.x at 0: Compare with original moves the high aside
    by location.x; the fit was made with it at 0 (prepare_retopo)."""
    from mathutils import Matrix
    mw = high.matrix_world.copy()
    basis = high.matrix_basis.copy()
    b0 = basis.copy()
    b0.translation.x = basis.translation.x - high.location.x
    try:
        return mw @ basis.inverted() @ b0
    except ValueError:
        return Matrix(mw)


def _low_to_high(low, high):
    """4x4 numpy matrix from the low's space to the high's (None when it is the identity)."""
    m = np.array(_basis_without_offset(high).inverted() @ low.matrix_world, np.float64)
    if np.allclose(m, np.eye(4), rtol=0.0, atol=1e-12):
        return None
    return m


def _kept_side(low, high, fit, x0, l2h) -> str:
    """Which side the mirrored body kept, from the low itself: on the kept side its points lie
    on the original, on the other on its reflection - the side with the smaller median gap."""
    from mathutils import Vector
    bm = edit_bmesh(low)
    if bm is not None:
        P = np.array([v.co[:] for v in bm.verts], np.float64)
    else:
        P = np.empty(len(low.data.vertices) * 3, np.float32)
        low.data.vertices.foreach_get("co", P)
        P = P.reshape(-1, 3).astype(np.float64)
    if l2h is not None:
        P = P @ l2h[:3, :3].T + l2h[:3, 3]
    sel = np.flatnonzero(np.asarray(fit) == density.FIT_MIRRORED)
    sel = sel[:: max(1, len(sel) // 2000)]
    tree = density.source_tree(high.data)
    gaps = {"left": [], "right": []}
    for i in sel:
        side = "left" if P[i, 0] > x0 else "right"
        gaps[side].append(tree.find_nearest(Vector(P[i]))[3])
    ml = float(np.median(gaps["left"])) if gaps["left"] else math.inf
    mr = float(np.median(gaps["right"])) if gaps["right"] else math.inf
    return "left" if ml <= mr else "right"


# ----------------------------------------------------------------------------- measures on a patch

def face_source(geo: Geo, fi) -> int:
    """A face's fit source: its corners' most common one (a tie: the whole original if one of
    them has it, else the lowest)."""
    vals = [int(geo.fit[v]) for v in geo.faces[fi]]
    best = max(vals.count(x) for x in set(vals))
    tied = sorted(x for x in set(vals) if vals.count(x) == best)
    return density.FIT_WHOLE if density.FIT_WHOLE in tied and len(tied) > 1 else tied[0]


def judged(geo: Geo, fi) -> bool:
    """A face is judged unless it is made (no original) or a corner has no fit record."""
    return not geo.made[fi] and all(geo.fit[v] != density.FIT_NONE for v in geo.faces[fi])


class _FaceLook:
    """The lookups of one face's samples (Target.faces_cache): its corners and samples (the
    middle and each side's middle) to the nearest point of its own original, and the samples
    along its normal both ways within its longest side."""

    __slots__ = ("k", "near", "nv", "pts", "reach", "src", "down", "up", "ties")


_FACE_CACHE_MAX = 200000


def _face_looks(geo: Geo, faces, target: Target) -> dict:
    """face -> _FaceLook for judged faces, every lookup made in one pass and kept on the target
    by the face's exact corners and source: a face that did not change between two states (the
    base region, the ring of a patch) is looked up once."""
    cache = target.faces_cache
    if len(cache) > _FACE_CACHE_MAX:
        cache.clear()
    out, todo = {}, []
    for fi in faces:
        fi = int(fi)
        if not judged(geo, fi):
            continue
        src = face_source(geo, fi)
        P = geo.co[list(geo.faces[fi])]
        key = (src, P.tobytes())
        rec = cache.get(key)
        if rec is None:
            rec = _FaceLook()
            rec.ties = None
            rec.src, rec.k = src, len(P)
            rec.nv = geo.normals[fi].copy()
            rec.pts = np.vstack([P, geo.centres[fi][None], 0.5 * (P + np.roll(P, -1, axis=0))])
            rec.reach = float(geo.side_lengths(fi).max()) or 1e-9
            cache[key] = rec
            todo.append(rec)
        out[fi] = rec
    if todo:
        P = np.vstack([r.pts for r in todo])
        S = np.concatenate([np.full(len(r.pts), r.src, np.int64) for r in todo])
        near = target.nearest_many(P, S)
        Q = np.vstack([r.pts[r.k:] for r in todo])
        QN = np.vstack([np.repeat(r.nv[None], len(r.pts) - r.k, axis=0) for r in todo])
        QS = np.concatenate([np.full(len(r.pts) - r.k, r.src, np.int64) for r in todo])
        QR = np.concatenate([np.full(len(r.pts) - r.k, r.reach) for r in todo])
        up, down = target.ray_many(Q, QN, QS, QR), target.ray_many(Q, -QN, QS, QR)
        a = b = 0
        for r in todo:
            n, m = len(r.pts), len(r.pts) - r.k
            r.near = (near.co[a:a + n], near.no[a:a + n], near.dist[a:a + n], near.found[a:a + n])
            r.up = (up.co[b:b + m], up.no[b:b + m], up.dist[b:b + m], up.found[b:b + m])
            r.down = (down.co[b:b + m], down.no[b:b + m], down.dist[b:b + m], down.found[b:b + m])
            a, b = a + n, b + m
    return out


def _face_ties(looks: dict, faces, target: Target, eps: float) -> None:
    """The tied polygons (Target.nearest_ties_many) of every sample of the faces' lookups that
    has none yet, in one pass; kept on each lookup as (first row of each sample, co, no) arrays,
    rows by sample then polygon."""
    todo = [looks[f] for f in faces if f in looks and looks[f].ties is None]
    if not todo:
        return
    P = np.vstack([r.pts for r in todo])
    S = np.concatenate([np.full(len(r.pts), r.src, np.int64) for r in todo])
    D = np.concatenate([np.where(r.near[3], r.near[2], 0.0) for r in todo])
    found = np.concatenate([r.near[3] for r in todo])
    own, co, no, _poly = target.nearest_ties_many(P, S, D, eps)
    keep = found[own] if len(own) else np.zeros(0, bool)
    own, co, no = own[keep], co[keep], no[keep]
    a = 0
    for r in todo:
        n = len(r.pts)
        lo, hi = np.searchsorted(own, [a, a + n])
        k = own[lo:hi] - a
        r.ties = (np.searchsorted(k, np.arange(n + 1)), co[lo:hi], no[lo:hi])
        a += n


def _under(r: _FaceLook, j: int, fallback):
    """The original under sample j of a face: along its normal both ways within its size, the
    nearer hit facing it, else `fallback` (the nearest point)."""
    best, bd = None, math.inf
    for co, no, dist, ok in (r.up, r.down):
        if ok[j] and float(no[j] @ r.nv) > 0.0 and dist[j] < bd:
            best, bd = co[j], dist[j]
    return fallback if best is None else best


def face_gaps(geo: Geo, faces, target: Target, tol: float | None = None) -> dict:
    """The dent gate's measure on some faces: face -> its worst signed gap (- inside: a dent,
    + outside: a bump) where it lies off its own original by more than it can explain: more
    than DENT_RATIO x its chord error (e x turn / 8, the turn of the original's normal under
    it) and more than tol, where the original under it is one smooth sheet (within half the gap
    of a plane: a face over a crease it bridges has the floor under some samples and the rim
    under others - detail it does not follow, not a dent it made)."""
    tol = geo.tol if tol is None else tol
    out = {}
    looks = _face_looks(geo, faces, target)
    nok = geo.normal_ok
    _face_ties(looks, [int(f) for f in faces if nok[int(f)]], target, FIT_FLOOR * geo.tol)
    for fi in faces:
        r = looks.get(int(fi))
        if r is None or not nok[int(fi)]:
            continue
        _co, _no, _dist, ok = r.near
        start, tco, tno = r.ties
        tface = tno @ r.nv > 0.0 if len(tno) else np.zeros(0, bool)
        ns, under, worst = [], [], 0.0
        for k in range(len(r.pts)):
            # every polygon as near as the nearest that faces the face (not the one a lookup
            # happens to pick: over a crease or between a thin sheet's sides that is float noise),
            # the foot on the lowest of them
            rows = [j for j in range(start[k], start[k + 1]) if tface[j]] if ok[k] else []
            if not rows:
                continue
            ns += [tno[j] for j in rows]
            c, n = tco[rows[0]], tno[rows[0]]
            if k < r.k:
                under.append(c)
                continue
            gap = float((r.pts[k] - c) @ n)
            if abs(gap) > abs(worst):
                worst = gap
            under.append(_under(r, k - r.k, c))
        if len(ns) < 2 or not worst:
            continue
        N = np.array(ns)
        turn = math.acos(float(np.clip((N @ N.T).min(), -1.0, 1.0)))
        e = float(np.mean(geo.side_lengths(fi)))
        if abs(worst) <= max(DENT_RATIO * e * turn / 8.0, tol):
            continue
        U = np.array(under) - np.mean(under, axis=0)
        sheet = np.linalg.svd(U, full_matrices=False)[2][-1]
        if float(np.abs(U @ sheet).max()) * 2.0 <= abs(worst):
            out[int(fi)] = worst
    return out


def _rms(xs) -> float:
    return float(np.sqrt(np.mean(np.square(xs)))) if len(xs) else 0.0


def _out_under(geo: Geo, faces, target: Target) -> tuple:
    """From samples on the faces to the original: (distances to the nearest original point,
    the original points under the samples - along the face's normal within its size, facing,
    else the nearest - and how many samples of judged faces found no original at all)."""
    outs, under, missing = [], [], 0
    looks = _face_looks(geo, faces, target)
    for fi in faces:
        r = looks.get(int(fi))
        if r is None:
            continue
        co, _no, dist, ok = r.near
        for k in range(r.k, len(r.pts)):
            if not ok[k]:
                missing += 1
                continue
            outs.append(float(dist[k]))
            under.append(_under(r, k - r.k, co[k]))
    return outs, under, missing


def _back(geo: Geo, faces, pts) -> list:
    """From original points back to the faces: the distance to the nearest of them."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    ids: dict = {}
    tris = []
    for fi in faces:
        k = [ids.setdefault(int(v), len(ids)) for v in geo.faces[fi]]
        tris += [(k[0], k[j], k[j + 1]) for j in range(1, len(k) - 1)]
    if not tris or not len(pts):
        return []
    local = BVHTree.FromPolygons([Vector(geo.co[v]) for v in ids], tris)
    return [local.find_nearest(Vector(p))[3] for p in pts]


def fit_gap(geo: Geo, faces, target: Target, others=None) -> tuple:
    """The both-ways gap of some faces to their original (the dent work's measure): from
    samples on the faces to the original (the nearest point), and from the original under the
    samples (along the face's normal within its size, else the nearest point) back to the faces;
    each the root-mean-square. `others`: original points to measure back from as well (the
    points under another state's faces, so two states are compared on the same original
    points). Returns (out_rms, back_rms, the original points used)."""
    outs, under, _missing = _out_under(geo, faces, target)
    back = _back(geo, faces, list(under) + (list(others) if others is not None else []))
    return _rms(outs), _rms(back), under


def _turns_across(target: Target, mids, us, half, srcs) -> np.ndarray:
    """How much the original's normal turns (deg) between mid - u x half and mid + u x half, per
    row: the normal at each end the original's under it (within 4 x half), averaged over its
    facets within SMOOTH x half of the foot (Target.normal_at_many), so the turn moves smoothly
    with the points (a sample on a facet border or over a groove does not jump by the facets'
    bend). nan where an end finds no original."""
    mids = np.asarray(mids, np.float64).reshape(-1, 3)
    if not len(mids):
        return np.zeros(0)
    us = np.asarray(us, np.float64).reshape(-1, 3)
    S = np.asarray(srcs, np.int64)
    P = np.vstack([mids - us * half, mids + us * half])
    N, ok = target.normal_at_many(P, np.concatenate([S, S]), SMOOTH * half, 4.0 * half + 1e-30)
    n = len(mids)
    dots = np.clip((N[:n] * N[n:]).sum(axis=1), -1.0, 1.0)
    out = _angle_res(np.degrees(np.arccos(dots)))
    return np.where(ok[:n] & ok[n:], out, np.nan)


def _turn_across(target: Target, mid, u, half, src) -> float | None:
    """How much the original's normal turns (deg) between mid - u x half and mid + u x half."""
    t = _turns_across(target, [mid], [u], half, [src])[0]
    return None if not np.isfinite(t) else float(t)


def _seg_dist(P: np.ndarray, A: np.ndarray, B: np.ndarray) -> np.ndarray:
    """Distance from each point of P to the nearest of the segments A-B: (len(P),). Exact: per
    point, the segment whose middle is nearest bounds the answer; only segments whose middle
    lies within that bound + half the longest segment can be nearer, and only those are
    measured."""
    if not len(A) or not len(P):
        return np.full(len(P), np.inf)
    from mathutils.kdtree import KDTree
    AB = B - A
    L = np.maximum((AB * AB).sum(axis=1), 1e-300)
    M = 0.5 * (A + B)
    reach = 0.5 * float(np.sqrt(L.max()))
    kd = KDTree(len(M))
    for i, c in enumerate(M.tolist()):
        kd.insert(c, i)
    kd.balance()

    def dist(q, idx):
        t = np.clip(((q - A[idx]) * AB[idx]).sum(axis=1) / L[idx], 0.0, 1.0)
        return np.linalg.norm(q - (A[idx] + t[:, None] * AB[idx]), axis=1)
    out = np.empty(len(P))
    for i, q in enumerate(P.tolist()):
        q = np.array(q)
        j = kd.find(q)[1]
        d0 = float(dist(q, np.array([j]))[0])
        cand = np.array([x[1] for x in kd.find_range(q, d0 + reach)] + [j], np.int64)
        out[i] = float(dist(q, cand).min())
    return out


def _defect_faces(geo: Geo, faces) -> dict:
    """Open, broken and wire edges, faces lying on each other and doubled points among the
    patch's own elements: {'open', 'broken', 'loose', 'stacked', 'doubled'} -> faces."""
    import itertools
    fs = set(faces)
    out = {"open": [], "broken": [], "loose": [], "stacked": [], "doubled": []}
    edges = sorted({e for f in faces for e in geo.face_edges[f]})
    for e in edges:
        n = len(geo.edge_faces[e])
        if n == 1:
            out["open"] += [f for f in geo.edge_faces[e] if f in fs]
        elif n > 2:
            out["broken"] += [f for f in geo.edge_faces[e] if f in fs]
    verts = sorted({v for f in faces for v in geo.faces[f]})
    for v in verts:
        if any(not geo.edge_faces[e] for e in geo.vert_edges[v]):
            out["loose"] += [f for f in geo.vert_faces[v] if f in fs]
    groups: dict = {}
    around = sorted(fs | set(geo.face_ring(faces, 1)))
    for f in around:
        vs = sorted(geo.faces[f])
        combos = (itertools.combinations(vs, 3) if len(vs) <= 8
                  else [tuple(sorted((vs[i], vs[(i + 1) % len(vs)], vs[(i + 2) % len(vs)]))) for i in range(len(vs))])
        for c in combos:
            groups.setdefault(c, []).append(f)
    for g in groups.values():
        g = sorted(set(g))
        if len(g) > 1:
            out["stacked"] += [f for f in g if f in fs]
    if verts:
        tol = 3e-6 * float(np.abs(geo.co).max() or 1.0)
        P = geo.co[verts]
        kd = geo.kdtree()
        for j, v in enumerate(verts):
            if len(kd.find_range(P[j], tol)) > 1:
                out["doubled"] += [f for f in geo.vert_faces[v] if f in fs]
    return {k: sorted(set(v)) for k, v in out.items()}


def defect_counts(geo: Geo, faces) -> dict:
    """Counts for G2: open and broken edges, loose points, stacked faces, doubled points."""
    d = _defect_faces(geo, faces)
    fs = set(faces)
    edges = sorted({e for f in faces for e in geo.face_edges[f]})
    return {"open": sum(1 for e in edges if len(geo.edge_faces[e]) == 1),
            "broken": sum(1 for e in edges if len(geo.edge_faces[e]) > 2),
            "loose": len(d["loose"]), "stacked": len([f for f in d["stacked"] if f in fs]),
            "doubled": len(d["doubled"])}


# ----------------------------------------------------------------------------- findings

class Finding:
    """One thing wrong in a patch: kind (KINDS), faces (stable ids, sorted), size_mm (the
    measure in thousandths of the model's unit: mm for a model in metres), severity (a ratio,
    for ranking), words (one plain row, at most 44 characters), points (crease points it is
    about, low space), extra (the measures)."""

    __slots__ = ("extra", "faces", "kind", "points", "severity", "size_mm", "words")

    def __init__(self, kind, faces, size_mm=0.0, severity=0.0, words="", points=None, extra=None):
        self.kind, self.faces, self.size_mm, self.severity = kind, sorted(int(f) for f in faces), float(size_mm), \
            float(severity)
        self.words = words[:PANEL_WIDTH]
        self.points = np.zeros((0, 3)) if points is None else np.asarray(points, np.float64).reshape(-1, 3)
        self.extra = dict(extra or {})

    def key(self) -> tuple:
        return (KINDS.index(self.kind), self.faces[0] if self.faces else 0, self.faces)

    def as_dict(self) -> dict:
        return {"kind": self.kind, "faces": list(self.faces), "size_mm": round(self.size_mm, 4),
                "severity": round(self.severity, 4), "words": self.words}

    def __repr__(self):
        return f"Finding({self.kind!r}, {len(self.faces)} faces, {self.words!r})"


def _group(geo: Geo, kind: str, faces_vals: dict, words, size_of, sev_of, extra_of=None) -> list:
    """Faces of one kind in islands (sharing a corner): one finding each."""
    if not faces_vals:
        return []
    out = []
    for isl in _islands(geo, list(faces_vals)):
        vals = [faces_vals[f] for f in isl]
        ids = [int(geo.fid[f]) for f in isl]
        out.append(Finding(kind, ids, size_of(vals), sev_of(vals), words(isl, vals),
                           extra=extra_of(isl, vals) if extra_of else None))
    return out


def diagnose(geo_or_bm, patch: Patch | None, target: Target, kinds=None, crease=None, faces=None,
             e: float | None = None, gaps: dict | None = None) -> list:
    """What is wrong in a patch (design 4.4), as findings sorted by kind and then by face id.
    patch None (and no faces): every judged face of the part (Find problems). faces: face
    indices of geo to judge instead (a work copy's patch, its new faces included). Made faces
    and points with no fit record are never judged. kinds: only these kinds. crease: crease
    points to use (_patch_creases); found here when None. e: the local edge (patch.e_loc, else
    measured). gaps: face_gaps of these faces when the caller has them."""
    geo = geo_or_bm if isinstance(geo_or_bm, Geo) else Geo(geo_or_bm)
    if faces is None:
        faces = list(range(len(geo.faces))) if patch is None else patch_faces(geo, patch)
    faces = sorted(int(f) for f in faces if not geo.made[f])
    want = set(KINDS if kinds is None else kinds)
    if not faces:
        return []
    if e is None:
        e = patch.e_loc if patch is not None and patch.e_loc else e_local(geo, faces)
    tol = geo.tol
    fs = set(faces)
    found: list = []
    if "defect" in want:
        d = _defect_faces(geo, faces)
        bad = {}
        for k in ("open", "broken", "loose", "stacked", "doubled"):
            for f in d[k]:
                bad.setdefault(f, []).append(k)
        if bad:
            def dw(isl, vals):
                kinds_ = sorted({k for v in vals for k in v})
                return {"open": "an opening here", "broken": "an edge of 3 faces here",
                        "loose": "a loose edge or point here", "stacked": "faces lying on each other",
                        "doubled": "doubled points here"}[kinds_[0]] if len(kinds_) == 1 else "holes or doubled faces here"
            found += _group(geo, "defect", bad, dw, lambda v: 0.0, lambda v: float(len(v)))
    judged_faces = [f for f in faces if judged(geo, f)]
    if want & {"dent", "bump"}:
        if gaps is None:
            gaps = face_gaps(geo, judged_faces, target, tol)
        gaps = {f: g for f, g in gaps.items() if f in fs}
        dents = {f: g for f, g in gaps.items() if g < 0}
        bumps = {f: g for f, g in gaps.items() if g > 0}
        if "dent" in want:
            found += _group(geo, "dent", dents, lambda i, v: f"a dent {_mm(max(-x for x in v))} mm deep",
                            lambda v: 1000.0 * max(-x for x in v), lambda v: max(-x for x in v) / tol)
        if "bump" in want:
            found += _group(geo, "bump", bumps, lambda i, v: f"a bump {_mm(max(v))} mm high",
                            lambda v: 1000.0 * max(v), lambda v: max(v) / tol)
    if "fold" in want:
        found += _folds(geo, judged_faces, target, e)
    need_crease = want & {"crease cut across", "bend in the wrong place", "pole on a crease"}
    cp = lines = None
    if need_crease:
        cp = crease if crease is not None else _patch_creases(geo, judged_faces, target, e)
        lines = _crease_lines(geo, judged_faces, cp, tol, e)
    if "crease cut across" in want and cp is not None:
        found += _cut_across(geo, judged_faces, target, cp, tol, e, lines)
    if "bend in the wrong place" in want and cp is not None:
        found += _wrong_bends(geo, judged_faces, target, cp, e, lines)
    shape = _shape_faults(geo, judged_faces)
    for kind in ("needle", "long face", "flat corner"):
        if kind in want and shape[kind]:
            found += _group(geo, kind, shape[kind],
                            lambda i, v, k=kind: _shape_words(k, len(i), any(x * FLAT > REFLEX for x in v)),
                            lambda v: 0.0, lambda v: float(max(v)))
    if "pole on a crease" in want and cp is not None:
        found += _crease_poles(geo, judged_faces, cp, e, fs, patch, lines)
    jumps = {}
    if want & {"density jump", "painted full red"}:
        jumps = _jumps(geo, judged_faces)
        if "density jump" in want and jumps:
            found += _group(geo, "density jump", jumps, lambda i, v: "quads jump in size here",
                            lambda v: 0.0, lambda v: float(max(v)))
    if "painted full red" in want:
        red = _painted_red(geo, sorted(set(shape["needle"]) | set(jumps)), target, e)
        if red:
            found += _group(geo, "painted full red", red, lambda i, v: "painted full red here",
                            lambda v: 0.0, lambda v: 1.0,
                            extra_of=lambda i, v: {"advice": RED_ADVICE})
    found.sort(key=Finding.key)
    return found


def _shape_words(kind: str, n: int, caved: bool = False) -> str:
    if kind == "flat corner" and caved:
        return "a face caved in at a corner" if n == 1 else f"{n} faces caved in at a corner"
    one, many = {"needle": ("a needle-thin face", "needle-thin faces"),
                 "long face": ("a long thin face", "long thin faces"),
                 "flat corner": ("a face with a flat corner", "faces with a flat corner")}[kind]
    return one if n == 1 else f"{n} {many}"


RED_ADVICE = ("This area is painted full red. It takes", "quads from the rest and leaves thin",
              "triangles where the red ends. Make it", "lighter (orange) and run Step 4 again.")


def _dihedrals(geo: Geo, edges) -> np.ndarray:
    """The angle (deg) between the two faces of each edge (nan for an edge without two, or with
    a face whose normal is float noise: Geo.normal_ok)."""
    out = np.full(len(edges), np.nan)
    nok = geo.normal_ok
    two = [i for i, ei in enumerate(edges) if len(geo.edge_faces[ei]) == 2 and nok[geo.edge_faces[ei][0]]
           and nok[geo.edge_faces[ei][1]]]
    if two:
        F = np.array([geo.edge_faces[edges[i]] for i in two], np.int64)
        N = geo.normals
        out[two] = _angle_res(np.degrees(np.arccos(np.clip((N[F[:, 0]] * N[F[:, 1]]).sum(axis=1), -1.0, 1.0))))
    return out


def _angle_res(deg):
    """Angles (deg) at ANGLE_RES: the resolution limits are compared at."""
    return np.round(np.asarray(deg, np.float64) / ANGLE_RES) * ANGLE_RES


def _across(geo: Geo, ei) -> tuple:
    """(middle, the direction across the edge in its faces' mean plane, or None)."""
    lf = geo.edge_faces[ei]
    N = geo.normals
    a, b = geo.co[geo.edges[ei][0]], geo.co[geo.edges[ei][1]]
    n = N[lf[0]] + N[lf[1]]
    ln = float(np.linalg.norm(n))
    d = b - a
    dl = float(np.linalg.norm(d))
    if ln <= 1e-12 or dl <= 0:
        return 0.5 * (a + b), None
    return 0.5 * (a + b), np.cross(n / ln, d / dl)


def _folds(geo: Geo, faces, target: Target, e: float) -> list:
    """A face whose normal points against the original's under it (the original's normal at
    the face's middle, averaged over its facets within SMOOTH x e / 8 of the foot), or an
    edge bending over FOLD_DIHEDRAL where the original turns less than FOLD_TURN across it."""
    bad = {}
    faces = [int(f) for f in faces]
    nok = geo.normal_ok
    turned = [f for f in faces if nok[f]]          # (a face collapsed onto a line faces no way)
    if turned:
        S = [face_source(geo, f) for f in turned]
        Nn, ok = target.normal_at_many(geo.centres[turned], S, SMOOTH * BEND_HALF * e, REACH * e)
        dots = (Nn * geo.normals[turned]).sum(axis=1)
        for f, d, k in zip(turned, dots.tolist(), ok.tolist()):
            if k and d < 0.0:
                bad[f] = 180.0
    fs = set(faces)
    edges = [ei for ei in sorted({x for f in faces for x in geo.face_edges[f]})
             if len(geo.edge_faces[ei]) == 2 and (geo.edge_faces[ei][0] in fs or geo.edge_faces[ei][1] in fs)]
    ang = _dihedrals(geo, edges)
    cand = [(ei, float(a)) for ei, a in zip(edges, ang.tolist()) if a > FOLD_DIHEDRAL]
    mids, us, srcs = [], [], []
    for ei, _a in cand:
        m, u = _across(geo, ei)
        mids.append(m)
        us.append(u if u is not None else geo.normals[geo.edge_faces[ei][0]])
        srcs.append(face_source(geo, geo.edge_faces[ei][0]))
    turns = _turns_across(target, mids, us, BEND_HALF * e, srcs) if cand else []
    for (ei, a), t in zip(cand, turns):
        if np.isfinite(t) and t < FOLD_TURN:
            for f in geo.edge_faces[ei]:
                if f in fs:
                    bad[f] = max(bad.get(f, 0.0), a)
    return _group(geo, "fold", bad, lambda i, v: "a fold (faces turned over)" if len(i) < 3 else
                  f"a fold ({len(i)} faces turned over)", lambda v: 0.0, lambda v: max(v) / 90.0)


def _patch_creases(geo: Geo, faces, target: Target, e: float, where: str | None = None) -> dict:
    """Crease points of the original under the patch faces, per fit source, with the patch
    face each lies on (the nearest low face within e). where: as Target.crease_points."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    out = {"co": [], "no": [], "dir": [], "edge": [], "face": [], "surf": []}
    if not faces:
        return _crease_arrays(out)
    by_src: dict = {}
    for f in faces:
        by_src.setdefault(face_source(geo, f), []).append(f)
    ring = sorted(set(faces) | set(geo.face_ring(faces, 1)))
    ids: dict = {}
    tris, owner = [], []
    for f in ring:
        k = [ids.setdefault(int(v), len(ids)) for v in geo.faces[f]]
        for j in range(1, len(k) - 1):
            tris.append((k[0], k[j], k[j + 1]))
            owner.append(f)
    low = BVHTree.FromPolygons([Vector(geo.co[v]) for v in ids], tris)
    fs = set(faces)
    for src in sorted(by_src):
        fl = by_src[src]
        C = geo.centres[fl]
        radius = float(np.maximum.reduceat(geo.sides, geo.ls)[fl].max())
        cp = target.crease_points(C, radius, e, src, where)
        for i in range(len(cp["co"])):
            p = Vector(cp["co"][i])
            h = low.find_nearest(p, e)
            if h[0] is None:
                continue
            # a point on an edge is as near to the faces on both sides: the lowest of them, so
            # the last bits of a float (the model's scale) never pick the face (as near: within
            # the float-noise floor, FIT_FLOOR x tol, above the coordinates' own rounding)
            near = [owner[x[2]] for x in low.find_nearest_range(p, h[3] + FIT_FLOOR * geo.tol)] or [owner[h[2]]]
            near = [g for g in near if g in fs and face_source(geo, g) == src]
            if not near:
                continue
            f = min(near, key=lambda g: int(geo.fid[g]))
            out["co"].append(cp["co"][i])
            out["no"].append(cp["no"][i])
            out["dir"].append(cp["dir"][i])
            out["edge"].append(cp["edge"][i] + 10 ** 12 * (src + 1))   # (chains within one source)
            out["face"].append(f)
            out["surf"].append(float(h[3]))                           # (how far the low's surface is)
    return _crease_arrays(out)


def _crease_arrays(out: dict) -> dict:
    return {"co": np.array(out["co"], np.float64).reshape(-1, 3), "no": np.array(out["no"], np.float64).reshape(-1, 3),
            "dir": np.array(out["dir"], np.float64).reshape(-1, 3),
            "edge": np.array(out["edge"], np.int64).reshape(-1, 2), "face": np.array(out["face"], np.int64),
            "surf": np.array(out["surf"], np.float64)}


def _extent(P: np.ndarray) -> float:
    """How far some points reach along their own main direction (a line's length; the same
    however the line lies)."""
    P = np.asarray(P, np.float64).reshape(-1, 3)
    if len(P) < 2:
        return 0.0
    Q = P - P.mean(axis=0)
    axis = np.linalg.svd(Q, full_matrices=False)[2][0]
    t = Q @ axis
    return float(t.max() - t.min())


def _crease_lines(geo: Geo, faces, cp: dict, tol: float, e: float) -> dict:
    """Which crease points stand for a crease the faces should show (design 4.4, calibrated on
    Step 4's own output, X7):
      line: points of a crease that runs at least CREASE_LINE x e (an edge loop could follow
            it; a shorter run is a dimple of the original's own facets, below the faces' size);
      off:  points the new mesh does not show: farther than tol from every edge of the patch
            and from its surface (Step 4's crease_kept rule: within tol of the new mesh is kept;
            a face passing over a crease point within tol shows it, edge or no edge);
      cut:  off points in runs of at least RUN along the crease that themselves reach
            CREASE_LINE x e (the faces cut across the crease, not one point of it).
    Also 'dist' (to the nearest edge) and 'chains' (the cut runs). e: the local edge, one for
    all points or one per point (a run is held to the median of its points')."""
    n = len(cp["co"])
    ee = np.broadcast_to(np.asarray(e, np.float64), (n,)) if n else np.zeros(0)
    out = {"line": np.zeros(n, bool), "off": np.zeros(n, bool), "cut": np.zeros(n, bool),
           "dist": np.full(n, np.inf), "chains": []}
    if not n:
        return out
    E = _patch_edges(geo, list(faces) + geo.face_ring(faces, 1))
    d = _seg_dist(cp["co"], geo.co[E[:, 0]], geo.co[E[:, 1]])
    surf = cp.get("surf")
    surf = d if surf is None or len(surf) != n else np.asarray(surf, np.float64)
    out["dist"] = d
    out["off"] = (d > tol) & (surf > tol)
    for chain in _chains(cp["edge"], range(n)):
        if _extent(cp["co"][chain]) >= CREASE_LINE * float(np.median(ee[chain])):
            out["line"][chain] = True
    for chain in _chains(cp["edge"], np.flatnonzero(out["off"] & out["line"])):
        if len(chain) >= RUN and _extent(cp["co"][chain]) >= CREASE_LINE * float(np.median(ee[chain])):
            out["cut"][chain] = True
            out["chains"].append(chain)
    return out


def _chains(edge_pairs: np.ndarray, sel) -> list:
    """Crease points (indices `sel`) whose original edges share a vertex, chained."""
    sel = [int(i) for i in sel]
    parent = {i: i for i in sel}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    by_vert: dict = {}
    for i in sel:
        for v in edge_pairs[i]:
            v = int(v)
            if v in by_vert:
                a, b = find(by_vert[v]), find(i)
                if a != b:
                    parent[max(a, b)] = min(a, b)
            else:
                by_vert[v] = i
    groups: dict = {}
    for i in sel:
        groups.setdefault(find(i), []).append(i)
    return [sorted(g) for g in sorted(groups.values(), key=min)]


def _patch_edges(geo: Geo, faces) -> np.ndarray:
    es = sorted({x for f in faces for x in geo.face_edges[f]})
    return geo.edges[es] if es else np.zeros((0, 2), np.int64)


def _cut_across(geo: Geo, faces, target: Target, cp: dict, tol: float, e: float, lines: dict | None = None) -> list:
    """Crease points of the original on the patch the new mesh does not show (farther than tol
    from every edge and from its surface), in runs of at least RUN along a crease line that
    reach at least CREASE_LINE x e (_crease_lines): big faces cut across the crease (the stepped
    notch)."""
    if not len(cp["co"]):
        return []
    lines = lines if lines is not None else _crease_lines(geo, faces, cp, tol, e)
    d = lines["dist"]
    out = []
    for chain in lines["chains"]:
        fl = sorted({int(cp["face"][i]) for i in chain})
        worst = float(d[chain].max())
        share = len(chain) / max(1, len(cp["co"]))
        out.append(Finding("crease cut across", [int(geo.fid[f]) for f in fl], 1000.0 * worst, worst / tol,
                           f"crease cut across ({len(chain)} points)", points=cp["co"][chain],
                           extra={"followed": round(float((d <= tol).mean()), 4), "points": len(chain),
                                  "share": round(share, 4)}))
    return out


def _wrong_bends(geo: Geo, faces, target: Target, cp: dict, e: float, lines: dict | None = None) -> list:
    """A low edge bending BEND degrees or more where the original turns less than half as much
    across it, with a crease the faces cut across within one e (a point of a 'crease cut across'
    run: _crease_lines; next to a crease the faces show, the bend is the crease's own): the
    faceting of a crease the faces cut across. The original's turn is measured right across the
    edge (+- BEND_HALF x e, clear of a crease beside it; _turns_across) and taken over the same
    span as the low's own bend (between its two faces' middles): where the original curves
    smoothly (a horn, a limb) the low bends with it at every edge and that is no fault; where it
    is flat across the edge, the bend belongs to the crease beside it."""
    if not len(cp["co"]):
        return []
    lines = lines if lines is not None else _crease_lines(geo, faces, cp, geo.tol, e)
    near = np.flatnonzero(lines["cut"])
    if not len(near):
        return []
    from mathutils.kdtree import KDTree
    kd = KDTree(len(near))
    for i, c in enumerate(cp["co"][near].tolist()):
        kd.insert(c, i)
    kd.balance()
    fs = set(int(f) for f in faces)
    edges = [ei for ei in sorted({x for f in fs for x in geo.face_edges[f]})
             if len(geo.edge_faces[ei]) == 2 and geo.edge_faces[ei][0] in fs and geo.edge_faces[ei][1] in fs]
    ang = _dihedrals(geo, edges)
    cand, mids, us, srcs = [], [], [], []
    for ei, a in zip(edges, ang.tolist()):
        if not a >= BEND:
            continue
        m, u = _across(geo, ei)
        if u is None or kd.find(m.tolist())[2] > e:
            continue
        cand.append((ei, a))
        mids.append(m)
        us.append(u)
        srcs.append(face_source(geo, geo.edge_faces[ei][0]))
    if not cand:
        return []
    turns = _turns_across(target, mids, us, BEND_HALF * e, srcs)
    C = geo.centres
    bad = {}
    for (ei, a), t, u in zip(cand, turns.tolist(), us):
        if not np.isfinite(t):
            continue
        lf = geo.edge_faces[ei]
        span = abs(float(np.dot(C[lf[1]] - C[lf[0]], u)))
        if t * span / (2.0 * BEND_HALF * e) >= 0.5 * a:
            continue
        for f in lf:
            bad[f] = max(bad.get(f, 0.0), a)
    return _group(geo, "bend in the wrong place", bad,
                  lambda i, v: "bent where the original is not" if len(i) <= 2 else
                  f"{len(i)} faces bent where the original is not",
                  lambda v: 0.0, lambda v: max(v) / BEND)


def _shape_faults(geo: Geo, faces) -> dict:
    """needle (a corner under NEEDLE deg), long face (longest / shortest side over LONG), flat
    corner (a quad corner over FLAT, or any face's corner over REFLEX: caved in): face -> its
    measure. Faces with a crease edge (carve's or Follow crease's own lines) only for a corner
    under NEEDLE_CREASE. Corners are signed (Geo.angles), so a caved-in quad is seen."""
    out = {"needle": {}, "long face": {}, "flat corner": {}}
    faces = np.asarray(sorted(int(f) for f in faces), np.int64)
    if not len(faces):
        return out
    ls, lt = geo.ls, geo.lt
    lo = np.minimum.reduceat(geo.angles, ls)[faces]
    hi = np.maximum.reduceat(geo.angles, ls)[faces]
    smin = np.minimum.reduceat(geo.sides, ls)[faces]
    smax = np.maximum.reduceat(geo.sides, ls)[faces]
    crease = np.maximum.reduceat(geo.crease[geo.le].astype(np.int8), ls)[faces] > 0 if len(geo.crease) \
        else np.zeros(len(faces), bool)
    k = lt[faces]
    for f, a, b, s0, s1, c, n in zip(faces.tolist(), lo.tolist(), hi.tolist(), smin.tolist(), smax.tolist(),
                                     crease.tolist(), k.tolist()):
        if c:
            if a < NEEDLE_CREASE:
                out["needle"][f] = NEEDLE / max(a, 1e-6)
            continue
        if a < NEEDLE:
            out["needle"][f] = NEEDLE / max(a, 1e-6)
        if s0 <= 0 or s1 / s0 > LONG:
            out["long face"][f] = s1 / max(s0, 1e-300) / LONG
        if (n == 4 and b > FLAT) or (n > 4 and b > REFLEX):
            out["flat corner"][f] = b / FLAT
    return out


def caved(geo: Geo, faces) -> list:
    """Faces with a corner turned inwards (over REFLEX degrees: a caved-in face)."""
    faces = np.asarray(sorted(int(f) for f in faces), np.int64)
    if not len(faces):
        return []
    hi = np.maximum.reduceat(geo.angles, geo.ls)[faces]
    return faces[(hi > REFLEX) & (geo.lt[faces] > 3)].tolist()


def irregular(geo: Geo, v) -> bool:
    """A pole: a point whose faces cannot all have their regular corners round it (their
    regular corners, 180 (k - 2) / k for a k-gon, do not add up to 360 degrees): on quads a
    point of other than 4 edges, on triangles of other than 6, 2 quads + 3 triangles regular."""
    tot = sum(180.0 * (len(geo.faces[f]) - 2) / len(geo.faces[f]) for f in geo.vert_faces[v])
    return abs(tot - 360.0) > 1e-6


def _crease_poles(geo: Geo, faces, cp: dict, e: float, fs, patch, lines: dict | None = None) -> list:
    """An inner pole (irregular(): on quads a point of other than 4 edges) whose faces a crease
    the new mesh does not show crosses (a point of a 'crease cut across' run: _crease_lines). A
    pole on a crease the faces do show (within tol: carve's line, an edge loop along it) shows
    nothing wrong."""
    if not len(cp["co"]):
        return []
    lines = lines if lines is not None else _crease_lines(geo, faces, cp, geo.tol, e)
    crossed = {int(f) for f in cp["face"][lines["cut"]]}
    if not crossed:
        return []
    border = set()
    for f in faces:
        for v in geo.faces[f]:
            if any(g not in fs for g in geo.vert_faces[v]):
                border.add(v)
    bad = {}
    for v in sorted({v for f in faces for v in geo.faces[f]} - border):
        if not irregular(geo, v) or geo.fit[v] == density.FIT_NONE or \
                any(len(geo.edge_faces[x]) != 2 for x in geo.vert_edges[v]):
            continue                         # (a point on an open border has its own count)
        hit = [f for f in geo.vert_faces[v] if f in crossed]
        if hit:
            for f in geo.vert_faces[v]:
                if f in fs:
                    bad[f] = max(bad.get(f, 0.0), abs(len(geo.vert_edges[v]) - 4))
    return _group(geo, "pole on a crease", bad, lambda i, v: "a point of 3 or 5+ edges on a crease",
                  lambda v: 0.0, lambda v: float(max(v)))


def _jumps(geo: Geo, faces) -> dict:
    """A face whose mean edge is over JUMP x, or under 1 / JUMP x, the median of its
    neighbours' (faces across its edges)."""
    out = {}
    if not len(geo.lt):
        return out
    mean = (np.add.reduceat(geo.sides, geo.ls) / geo.lt).tolist()
    for fi in faces:
        nb = sorted({g for x in geo.face_edges[fi] for g in geo.edge_faces[x] if g != fi})
        if not nb:
            continue
        vals = sorted(mean[g] for g in nb)
        h = len(vals) // 2
        med = vals[h] if len(vals) % 2 else 0.5 * (vals[h - 1] + vals[h])
        r = mean[fi] / med if med > 0 else math.inf
        if r > JUMP or r < 1.0 / JUMP:
            out[fi] = max(r, 1.0 / r if r > 0 else math.inf) / JUMP
    return out


def _painted_red(geo: Geo, faces, target: Target, e: float) -> dict:
    """Needles or density jumps along the edge of full-red paint on the original: some of the
    original's points within e have a detail factor of at least RED_SHARE of full red and some
    do not."""
    out = {}
    for fi in faces:
        c = geo.co[list(geo.faces[fi])].mean(axis=0)
        f = target.factors_near(c, e, face_source(geo, fi))
        if len(f) and float(f.max()) >= RED_SHARE * FULL_RED and float(f.min()) < RED_SHARE * FULL_RED:
            out[fi] = 1.0
    return out


def counts(findings) -> dict:
    """Findings per kind."""
    out = {k: 0 for k in KINDS}
    for f in findings:
        out[f.kind] += 1
    return out


SHAPE_KINDS = ("needle", "long face", "flat corner", "density jump")


def face_counts(findings) -> dict:
    """Faces per kind (G6 counts faces: a fix that merges two needle spots into one bigger
    spot has not made fewer needles)."""
    out = {k: 0 for k in KINDS}
    for f in findings:
        out[f.kind] += len(f.faces)
    return out


# ----------------------------------------------------------------------------- the gate (verify)

class Verdict:
    """The gate's answer: ok, the gates failed ('G1'..'G7'), one to three plain rows (each at
    most 44 characters) and the measures."""

    def __init__(self):
        self.ok = True
        self.failed: list = []
        self.rows: list = []
        self.measures: dict = {}

    def fail(self, gate: str, row: str) -> None:
        self.ok = False
        if gate not in self.failed:
            self.failed.append(gate)
            if len(self.rows) < 3:
                self.rows.append(row[:PANEL_WIDTH])

    def __repr__(self):
        return f"Verdict(ok={self.ok}, failed={self.failed}, rows={self.rows})"


GATE_ROWS = {"G1": "Left as it was: it moved faces outside", "G2": "Left as it was: it would open the mesh",
             "G3": "Left as it was: it made a fold", "G4": "Left as it was: farther from the original",
             "G5": "Left as it was: it made a dent or a bump", "G6": "Left as it was: faces got a worse shape",
             "G7": "Left as it was: nothing got better", "G4-none": "Left as it was: no original found here"}


def _shape_stats(geo: Geo, faces) -> dict:
    """worst: the smallest corner; flat: the flattest quad corner (signed: a caved-in corner
    reads over 180); caved: faces with a corner turned inwards."""
    faces = np.asarray(sorted(int(f) for f in faces), np.int64)
    if not len(faces):
        return {"worst": 180.0, "flat": 0.0, "caved": 0}
    lo = np.minimum.reduceat(geo.angles, geo.ls)[faces]
    hi = np.maximum.reduceat(geo.angles, geo.ls)[faces]
    quad = geo.lt[faces] == 4
    return {"worst": float(min(180.0, lo.min())), "flat": float(hi[quad].max()) if quad.any() else 0.0,
            "caved": len(caved(geo, faces))}


class Goal:
    """What a tool must reach (G7). kind 'auto': at least one finding resolved and none added;
    'fit': the both-ways gap falls by at least `gain` (and by more than the float-noise floor,
    FIT_FLOOR x tol); 'none': no goal (the other gates only). tris: how many more triangles
    the tool may add (the triangle count may not grow otherwise). border_jump: density jumps on
    the patch's border ring are exempt up to this ratio (Denser, Coarser)."""

    def __init__(self, kind: str = "auto", gain: float = 0.02, tris: int = 0, border_jump: float = 0.0,
                 check=None):
        self.kind, self.gain, self.tris, self.border_jump, self.check = kind, gain, tris, border_jump, check

    def reached(self, before: list, after: list, measures: dict) -> bool:
        if self.check is not None:
            return bool(self.check(before, after, measures))
        if self.kind == "none":
            return True
        if self.kind == "fit":
            b, a = measures.get("fit_before", 0.0), measures.get("fit_after", 0.0)
            return a <= (1.0 - self.gain) * b - measures.get("fit_floor", 0.0)
        cb, ca = counts(before), counts(after)
        return sum(ca.values()) < sum(cb.values()) and all(ca[k] <= cb[k] for k in KINDS)


def _tris(geo: Geo, faces) -> int:
    return sum(len(geo.faces[f]) - 2 for f in faces)


def _by_id(ids_from: np.ndarray, ids_to: np.ndarray) -> np.ndarray:
    """For each id of ids_from: its index in ids_to (-1 where absent; 0 ids never match)."""
    out = np.full(len(ids_from), -1, np.int64)
    nz = np.flatnonzero(ids_to)
    if not len(nz) or not len(ids_from):
        return out
    order = nz[np.argsort(ids_to[nz], kind="stable")]
    keys = ids_to[order]
    pos = np.searchsorted(keys, ids_from)
    pos = np.clip(pos, 0, len(keys) - 1)
    hit = (keys[pos] == ids_from) & (ids_from != 0)
    out[hit] = order[pos[hit]]
    return out


def _corner_index(geo: Geo, faces: np.ndarray) -> np.ndarray:
    """The corner (loop) indices of some faces, one face after another."""
    faces = np.asarray(faces, np.int64)
    cnt = geo.lt[faces]
    if not len(faces):
        return np.zeros(0, np.int64)
    return np.repeat(geo.ls[faces], cnt) + (np.arange(int(cnt.sum())) - np.repeat(np.cumsum(cnt) - cnt, cnt))


def verify(before: Geo, after: Geo, patch: Patch, target: Target, base: Geo | None = None,
           goal: Goal | None = None, findings_before=None, findings_after=None) -> Verdict:
    """The one gate for every tool (design 4.5): the candidate `after` (a work copy, forge_id
    stamped) against `before` (the mesh just before this fix) and `base` (the low exactly as
    Step 4 left it, FORGE_fixbase), over the patch faces. Passes only if all hold:
      G1 nothing outside moves: every point and face outside the patch, and every made or
         pinned one, keeps its coordinates and corners bit for bit (by forge_id);
      G2 no new defects (open, broken, loose, stacked, doubled) on the patch + one ring;
      G3 no new folds; G5 no new dent or bump (not more faces off the original beyond their
         allowance, none deeper);
      G4 the both-ways gap at most FIT_GROWTH x before's, + FIT_FLOOR x tol (float noise where
         the low lies on the original is not a gap), and at most FIT_GROWTH x the base region's
         - or, where the patch lies beyond Step 4's own result (a defect made since), no farther
         than before at all; samples that find no original cannot be judged: a fix whose patch
         finds none is refused;
      G6 worst corner >= min(base worst, ANGLE_FLOOR), flattest <= max(base flattest, FLAT) - or
         no worse than before where it already was past them -, no
         face caved in that was not (a corner over REFLEX), no face under AREA_FLOOR x its own
         area before and of the local quad (e x e) (the same face by its points, forge_was: a
         move-only fix that shrinks a face is seen), needle / long / flat / jump counts not up,
         triangles not up (beyond
         goal.tris);
      G7 the goal (Goal).
    findings_before / after: diagnose() results when the caller has them."""
    v = Verdict()
    goal = goal or Goal("auto")
    movable = np.asarray(sorted(set(int(k) for k in patch.inner)), np.int64)
    pf_ids = set(int(k) for k in patch.faces)
    # -- G1, by forge_id
    j = _by_id(before.vid, after.vid)
    fixed = ~np.isin(before.vid, movable)
    gone = fixed & (j < 0)
    if gone.any():
        v.fail("G1", GATE_ROWS["G1"])
    else:
        jj = j[fixed]
        if len(jj) and not np.array_equal(before.co[fixed].astype(np.float32), after.co[jj].astype(np.float32)):
            v.fail("G1", GATE_ROWS["G1"])
    if "G1" not in v.failed:
        # every face outside the patch: there by id, on the same points in the same order
        bi = np.flatnonzero((before.fid != 0) & ~np.isin(before.fid, np.asarray(sorted(pf_ids), np.int64)))
        q = _by_id(before.fid[bi], after.fid)
        if (q < 0).any() or (before.lt[bi] != after.lt[np.maximum(q, 0)]).any():
            v.fail("G1", GATE_ROWS["G1"])
        elif len(bi) and not np.array_equal(before.vid[before.lv[_corner_index(before, bi)]],
                                            after.vid[after.lv[_corner_index(after, q)]]):
            v.fail("G1", GATE_ROWS["G1"])
    # the patch in each state: its faces by id, plus the faces the op made or changed (id 0)
    bf, af = before.face_by_id(), after.face_by_id()
    a_faces = sorted([af[k] for k in patch.faces if k in af] + np.flatnonzero(after.fid == 0).tolist())
    b_faces = sorted(bf[k] for k in patch.faces if k in bf)
    # -- G2 (patch + one ring)
    db = defect_counts(before, sorted(set(b_faces) | set(before.face_ring(b_faces, 1))))
    da = defect_counts(after, sorted(set(a_faces) | set(after.face_ring(a_faces, 1))))
    v.measures["defects"] = {"before": db, "after": da}
    if any(da[k] > db[k] for k in db):
        v.fail("G2", GATE_ROWS["G2"])
    # -- findings (the dent gate's measure once per state: G5 uses the same)
    e = patch.e_loc or e_local(before, b_faces)
    gb = face_gaps(before, b_faces, target)
    ga = face_gaps(after, a_faces, target)
    if findings_before is None:
        findings_before = diagnose(before, None, target, faces=b_faces, e=e, gaps=gb)
    if findings_after is None:
        findings_after = diagnose(after, None, target, faces=a_faces, e=e, gaps=ga)
    cb, ca = counts(findings_before), counts(findings_after)
    v.measures["findings"] = {"before": cb, "after": ca}
    if ca["fold"] > cb["fold"]:
        v.fail("G3", GATE_ROWS["G3"])
    # -- G4: each pair of states on the same original points (those under both)
    floor = FIT_FLOOR * before.tol
    v.measures["fit_floor"] = floor
    out_b, ub, miss_b = _out_under(before, b_faces, target)
    out_a, ua, miss_a = _out_under(after, a_faces, target)
    v.measures["fit_missing"] = {"before": miss_b, "after": miss_a}
    judged_a = sum(1 for f in a_faces if judged(after, f))
    if judged_a and (not out_a or miss_a > miss_b):
        v.fail("G4", GATE_ROWS["G4-none"])     # (nothing to measure against is no pass)
    fit_b = _rms(out_b) + _rms(_back(before, b_faces, ub + ua))
    fit_a = _rms(out_a) + _rms(_back(after, a_faces, ua + ub))
    v.measures["fit_before"], v.measures["fit_after"] = fit_b, fit_a
    if fit_a > FIT_GROWTH * fit_b + floor:
        v.fail("G4", GATE_ROWS["G4"])
    base_faces = base_region(base, after, a_faces, e) if base is not None else []
    if base_faces:
        # (the base region reaches a little past the patch: measured back from the original
        # under the patch only, so both cover the same original)
        out_0, _u0, _m0 = _out_under(base, base_faces, target)
        fit_0 = _rms(out_0) + _rms(_back(base, base_faces, ua))
        fit_a0 = _rms(out_a) + _rms(_back(after, a_faces, ua))
        v.measures["fit_base"], v.measures["fit_after_vs_base"] = fit_0, fit_a0
        # (beyond Step 4's own result - a hand edit, a defect made since - a fix may still bring
        # the patch closer, but may not let it drift farther at all: no 2% allowance there)
        if fit_a0 > FIT_GROWTH * fit_0 + floor and fit_a > fit_b + floor:
            v.fail("G4", GATE_ROWS["G4"])
    # -- G5
    v.measures["gaps"] = {"before": len(gb), "after": len(ga)}
    # (no new dent or bump: not more faces off the original beyond their allowance, none deeper -
    # a dent Step 4 made beside the spot may stay as it was)
    if ga and (len(ga) > len(gb) or max(abs(x) for x in ga.values()) > max(abs(x) for x in gb.values()) + floor):
        v.fail("G5", GATE_ROWS["G5"])
    # -- G6
    s_before = _shape_stats(before, b_faces)
    sb = _shape_stats(base, base_faces) if base_faces else s_before
    sa = _shape_stats(after, a_faces)
    v.measures["shape"] = {"base": sb, "before": s_before, "after": sa}
    # (a corner already past the floor or the ceiling before this fix - a defect made since Step
    # 4 - may stay as it is or get better, never worse)
    if sa["worst"] < min(sb["worst"], ANGLE_FLOOR) and sa["worst"] < s_before["worst"]:
        v.fail("G6", GATE_ROWS["G6"])
    if sa["flat"] > max(sb["flat"], FLAT) and sa["flat"] > s_before["flat"]:
        v.fail("G6", GATE_ROWS["G6"])
    if sa["caved"] > s_before["caved"]:
        v.fail("G6", GATE_ROWS["G6"])
    # the same face before and after (forge_was: its points, moved or not), its area: shrunk to a
    # sliver - under AREA_FLOOR of its own area before and of the local quad's (e x e; a face a
    # fold stretched may come back to its size)
    small = 1.0
    quad = e * e
    for q in a_faces:
        k = int(after.was_fid[q])
        i = bf.get(k) if k in pf_ids else None
        if i is None:
            continue
        a0 = min(float(before.areas[i]), quad)
        if a0 > 0.0:
            small = min(small, float(after.areas[q]) / a0)
    v.measures["area_smallest"] = small
    if small < AREA_FLOOR:
        v.fail("G6", GATE_ROWS["G6"])
    fb, fa = face_counts(findings_before), face_counts(findings_after)
    jb, ja = fb["density jump"], fa["density jump"]
    if goal.border_jump:
        ja = _jumps_beyond(after, a_faces, patch, goal.border_jump)
    v.measures["shape_faces"] = {"before": {k: fb[k] for k in SHAPE_KINDS}, "after": {k: fa[k] for k in SHAPE_KINDS}}
    for kind in ("needle", "long face", "flat corner"):
        if fa[kind] > fb[kind]:
            v.fail("G6", GATE_ROWS["G6"])
    if ja > jb:
        v.fail("G6", GATE_ROWS["G6"])
    tb, ta = _tris(before, b_faces), _tris(after, a_faces)
    v.measures["tris"] = {"before": tb, "after": ta}
    if ta > tb + int(goal.tris):
        v.fail("G6", GATE_ROWS["G6"])
    # -- G7
    if not goal.reached(findings_before, findings_after, v.measures):
        v.fail("G7", GATE_ROWS["G7"])
    v.measures["findings_before"] = [f.as_dict() for f in findings_before]
    v.measures["findings_after"] = [f.as_dict() for f in findings_after]
    return v


def _jumps_beyond(geo: Geo, faces, patch: Patch, limit: float) -> int:
    """Density jumps, those on the patch's border ring exempt up to `limit`."""
    j = _jumps(geo, faces)
    border_ids = set(patch.border)
    n = 0
    for f, r in j.items():
        on_border = any(int(geo.vid[v]) in border_ids for v in geo.faces[f])
        if on_border and r * JUMP <= limit:
            continue
        n += 1
    return n


def base_region(base: Geo, geo: Geo, faces, e: float) -> list:
    """The base faces (FORGE_fixbase) whose centre lies within e of the patch faces' points."""
    from mathutils.kdtree import KDTree
    kd = getattr(base, "_face_kd", None)
    if kd is None:
        kd = KDTree(len(base.faces))
        for i, c in enumerate(base.centres.tolist()):
            kd.insert(c, i)
        kd.balance()
        base._face_kd = kd                       # (kept with the base read: built once per part)
    faces = [int(f) for f in faces]
    pts = geo.centres[faces].tolist() + [geo.co[v].tolist() for f in faces for v in geo.faces[f]]
    out = set()
    for p in pts:
        for _co, i, _d in kd.find_range(p, e):
            out.add(int(i))
    return sorted(out)


# ----------------------------------------------------------------------------- transactions

class Transaction:
    """One fix (design 4.6): the tool runs on `work`, a copy of the edit mesh with forge_id on
    every point and face; verify() checks it; commit() writes it back into the edit mesh (Edit
    Mode stays on) after pushing an undo copy, abort() throws it away - the edit mesh is never
    touched before commit, so a refused fix leaves it bit for bit as it was (and no forge_id is
    ever left on it). Out of Edit Mode it works on the Mesh the same way."""

    def __init__(self, ob):
        self.ob = ob
        self.edit = ob.mode == "EDIT"
        sync(ob)                     # (the Mesh current: a record read from it matches the edit mesh)
        if self.edit:
            self.bm = bmesh.from_edit_mesh(ob.data)
            self._own = False
        else:
            self.bm = bmesh.new()
            self.bm.from_mesh(ob.data)
            self._own = True
        self.hash_before = bm_hash(self.bm)
        self.work = self.bm.copy()
        stamp_ids(self.work)
        self.places = id_places(self.work)
        self._before = None
        self.done = False

    def before_geo(self) -> Geo:
        """The mesh before the fix, with the ids the work copy was stamped with (index + 1)."""
        if self._before is None:
            self._before = Geo(self.bm)
        return self._before

    def work_geo(self) -> Geo:
        """The work copy as it is now, with what the tool made or changed marked new (id 0)."""
        mark_new(self.work, self.places)
        return Geo(self.work, self.ob.data)

    def commit(self, undo: bool = True) -> None:
        if self.done:
            return
        if bm_hash(self.bm) != self.hash_before:
            self.abort()
            raise RuntimeError("the mesh changed while the fix was being made")
        if undo:
            push_undo(self.ob)
        make_base(self.ob)
        drop_ids(self.work)
        tmp = bpy.data.meshes.new("forge_fix_tmp")
        try:
            self.work.to_mesh(tmp)
            if self.edit:
                self.bm.clear()
                self.bm.from_mesh(tmp)
                bmesh.update_edit_mesh(self.ob.data, loop_triangles=True, destructive=True)
            else:
                self.bm.clear()
                self.bm.from_mesh(tmp)
                self.bm.to_mesh(self.ob.data)
                self.ob.data.update()
        finally:
            bpy.data.meshes.remove(tmp)
        self._finish()

    def abort(self) -> None:
        self._finish()

    def _finish(self):
        if self.done:
            return
        self.done = True
        self.work.free()
        if self._own:
            self.bm.free()

    def __enter__(self):
        return self

    def __exit__(self, et, ev, tb):
        if not self.done:
            self.abort()
        return False


def run_fix(ob, patch: Patch, target: Target, tool, goal: Goal | None = None, base: Geo | None = None) -> Verdict:
    """One fix through the gate: tool(work_bmesh, patch, target) changes the work copy (it may
    raise: the fix is then refused); verify() decides; the edit mesh is written only if it
    passes. Returns the verdict (Verdict.rows say why in plain words)."""
    tx = Transaction(ob)
    try:
        before = tx.before_geo()
        try:
            tool(tx.work, patch, target)
        except (RuntimeError, ValueError) as ex:
            tx.abort()
            v = Verdict()
            v.fail("G2", "Left as it was: the repair did not work")
            v.measures["error"] = str(ex)[:120]
            return v
        after = tx.work_geo()
        v = verify(before, after, patch, target, base=base if base is not None else base_geo(ob), goal=goal)
        if v.ok:
            tx.commit()
        else:
            tx.abort()
        return v
    finally:
        if not tx.done:
            tx.abort()


# ----------------------------------------------------------------------------- undo stack (F1b, undo only)

def part_of(ob) -> str:
    from .common import PART_PROP, safe_name
    return safe_name(str(ob.get(PART_PROP) or ob.name))


def _undo_meshes(part: str) -> list:
    pre = f"{UNDO_PREFIX}{part}_"
    out = []
    for me in bpy.data.meshes:
        if me.name.startswith(pre) and me.name[len(pre):].isdigit():
            out.append((int(me.name[len(pre):]), me))
    return [me for _k, me in sorted(out)]


def undo_count(ob) -> int:
    return len(_undo_meshes(part_of(ob)))


def base_mesh(ob):
    return bpy.data.meshes.get(BASE_PREFIX + part_of(ob))


def make_base(ob):
    """FORGE_fixbase_<part>: the low exactly as Step 4 left it (taken before the first fix;
    Step 4's Done may call it at once). Returns it."""
    me = base_mesh(ob)
    if me is None:
        sync(ob)
        me = ob.data.copy()
        me.name = BASE_PREFIX + part_of(ob)
        me.use_fake_user = True
        me["forge_fixbase_fp"] = density.low_fp(me)
    return me


def base_geo(ob) -> Geo | None:
    me = base_mesh(ob)
    if me is None:
        return None
    key = ("base", me.name, density.low_fp(me))
    g = _BASES.get(key)
    if g is None:
        bm = bmesh.new()
        bm.from_mesh(me)
        g = _BASES[key] = Geo(bm, me)
        bm.free()
    return g


def push_undo(ob):
    """Before an applied fix: the low as it is now (synced) as FORGE_fixundo_<part>_<k>, with a
    fake user so it survives a save; the last UNDO_KEEP are kept."""
    part = part_of(ob)
    sync(ob)
    have = _undo_meshes(part)
    k = (int(have[-1].name.rsplit("_", 1)[1]) + 1) if have else 1
    me = ob.data.copy()
    me.name = f"{UNDO_PREFIX}{part}_{k:04d}"
    me.use_fake_user = True
    have.append(me)
    while len(have) > UNDO_KEEP:
        bpy.data.meshes.remove(have.pop(0))
    return me


def _restore(ob, me) -> None:
    """Put a stored copy back, bit-exact: into the edit bmesh in Edit Mode (bm.clear(),
    from_mesh, update_edit_mesh - Edit Mode stays on), else into the Mesh."""
    if ob.mode == "EDIT":
        bm = bmesh.from_edit_mesh(ob.data)
        bm.clear()
        bm.from_mesh(me)
        bmesh.update_edit_mesh(ob.data, loop_triangles=True, destructive=True)
    else:
        bm = bmesh.new()
        bm.from_mesh(me)
        bm.to_mesh(ob.data)
        bm.free()
        ob.data.update()


def undo_last(ob) -> bool:
    """Undo last fix: the newest undo copy goes back into the low, bit-exact; the copy is
    dropped. False when there is none."""
    have = _undo_meshes(part_of(ob))
    if not have:
        return False
    me = have[-1]
    _restore(ob, me)
    bpy.data.meshes.remove(me)
    return True


def undo_all(ob) -> bool:
    """Undo all fixes: the low exactly as Step 4 left it; the undo copies are dropped."""
    me = base_mesh(ob)
    if me is None:
        return False
    _restore(ob, me)
    for m in _undo_meshes(part_of(ob)):
        bpy.data.meshes.remove(m)
    return True


def clear_part(part: str) -> None:
    """Drop a part's undo copies and base (Run retopology / Undo retopology)."""
    for m in _undo_meshes(part):
        bpy.data.meshes.remove(m)
    me = bpy.data.meshes.get(BASE_PREFIX + part)
    if me is not None:
        bpy.data.meshes.remove(me)


def clear_all() -> None:
    for m in [m for m in bpy.data.meshes if m.name.startswith((UNDO_PREFIX, BASE_PREFIX))]:
        bpy.data.meshes.remove(m)
    clear_cache()
