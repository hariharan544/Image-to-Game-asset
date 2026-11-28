"""Fix selected: the shared machinery for fixing part of Step 4's new mesh (the low).

The director selects a spot on the new mesh in Edit Mode (faces, an edge line or points) and
a tool repairs only that spot. This module is what every tool stands on; the tools themselves,
the panel and the operator come later (docs/plan/DESIGN_fix_tools.md, F2-F10):

  - patches(bm): the selection, grown by one ring, split into islands. Made faces (no original
    under them), kept faces and points with no fit record are left out and pinned; the outer
    ring is pinned. Size cap and the disc test.
  - Target: "the original" for each point - the surface Step 4 fitted it to (forge_fit_src:
    the mirrored body, the whole original at a weld band and in fallbacks, or its own cut-off
    part), with the same lookup rules as Step 4's fit (facing, reach, a ray that runs on down a
    groove stands for nothing). Whole-part trees are built once and cached; per patch, cropped
    trees of the original round it.
  - diagnose(bm, patch, target): what is wrong in a patch (design 4.4): defects, dents and
    bumps, folds, a crease of the original cut across by big faces, bends in the wrong place,
    needles, long faces, flat corners, poles on a crease, density jumps, and the painted-full-
    red annotation.
  - verify(before, after, patch, target, ...): the one gate every tool passes (G1-G7), against
    the state before the fix and against Step 4's own result (FORGE_fixbase_<part>), so ten
    small fixes in one place cannot drift.
  - Transaction: a fix runs on a copy of the edit mesh with stable ids (forge_id); a fix that
    passes is written back into the edit mesh without leaving Edit Mode; one that does not
    leaves the mesh bit for bit as it was.
  - sync(ob), bm_arrays(bm): Edit Mode reads. In Edit Mode the Mesh datablock keeps the mesh
    as it was when Edit Mode was entered: everything here reads the edit bmesh directly, or
    calls sync(ob) (ob.update_from_editmode()) before a copy, a fingerprint or a hash.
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
      target.crease_points(centres, radius, e, src) -> {"co", "no", "dir", "edge"}
  F2 tools (Snap, Smooth, the Auto fix ladder)
      run_fix(ob, patch, target, tool, goal=Goal(...), base=None) -> Verdict
          tool(work_bmesh, patch, target) changes the stamped work copy; the gate decides.
      or by hand: tx = Transaction(ob); tx.work (forge_id on points and faces), tx.before_geo(),
          tx.work_geo(); verify(before, after, patch, target, base=base_geo(ob), goal) ->
          Verdict(.ok, .failed, .rows, .measures); tx.commit() / tx.abort()
      sort_new(bm) after a topology op (old elements by forge_id, new ones by place)
      diagnose(geo_or_bm, patch, target, kinds=None, crease=None, faces=None, e=None) -> [Finding]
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
ID_LAYER = "forge_id"                # POINT / FACE INT on a work copy: index + 1 (0 = made by the op)
# (forge_made and forge_fix_keep are 32-bit: bmesh's Python API reads no 8-bit layer. A mesh that
# carries them as INT8 or BOOLEAN is read from the synced Mesh instead.)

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
BEND = 20.0              # deg: a low edge bending this much ...
BEND_HALF = 1.0 / 8.0    # ... where the original turns less than half as much across +- e/8
FOLD_DIHEDRAL = 100.0    # deg: a dihedral over this where the original turns less than FOLD_TURN is a fold
FOLD_TURN = 45.0
FIT_GROWTH = 1.02        # G4: the both-ways gap at most this x the base region's and x before
AREA_FLOOR = 0.3         # G6: no face under this x its own area before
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


def bm_arrays(bm) -> tuple:
    """The bmesh in density._mesh_arrays' layout, in its own order: coordinates (float32 (n, 3)),
    edges (int32 (m, 2)), each face's corner count and the corners (from each face's first
    loop). density.hash_arrays of these equals density.exact_hash of the Mesh the bmesh is
    written to."""
    bm.verts.index_update()
    co = np.array([v.co[:] for v in bm.verts], np.float32).reshape(-1, 3)
    ev = np.array([(e.verts[0].index, e.verts[1].index) for e in bm.edges], np.int32).reshape(-1, 2)
    lt = np.array([len(f.loops) for f in bm.faces], np.int32)
    lv = np.array([lp.vert.index for f in bm.faces for lp in f.loops], np.int32)
    return co, ev, lt, lv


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
    """forge_id on every vertex and face: its index + 1 (an element an op makes gets 0)."""
    for seq in (bm.verts, bm.faces):
        lay = seq.layers.int.get(ID_LAYER) or seq.layers.int.new(ID_LAYER)
        seq.index_update()
        for el in seq:
            el[lay] = el.index + 1


def id_places(bm) -> dict:
    """Where each stamped element is now: a point's exact coordinates, a face's corner ids in
    order. Taken right after stamp_ids; mark_new compares with it."""
    vl, fl = bm.verts.layers.int.get(ID_LAYER), bm.faces.layers.int.get(ID_LAYER)
    return {"v": {v[vl]: tuple(v.co) for v in bm.verts},
            "f": {f[fl]: tuple(lp.vert[vl] for lp in f.loops) for f in bm.faces}}


def mark_new(bm, places: dict) -> int:
    """After a bmesh op: forge_id 0 on every element the op made or changed. Ops copy custom
    data into what they make (subdivide_edges gives a new point a neighbour's value, R2), so a
    copied id is not proof of an old element: a point keeps its id only if it is the first one
    carrying it that sits exactly where that point was, a face only if its corners are the same
    points in the same order. Returns how many were marked new."""
    vl, fl = bm.verts.layers.int.get(ID_LAYER), bm.faces.layers.int.get(ID_LAYER)
    n = 0
    seen = set()
    for v in bm.verts:
        k = v[vl]
        if k and k not in seen and places["v"].get(k) == tuple(v.co):
            seen.add(k)
            continue
        if k:
            v[vl] = 0
            n += 1
    seen = set()
    for f in bm.faces:
        k = f[fl]
        if k and k not in seen and places["f"].get(k) == tuple(lp.vert[vl] for lp in f.loops):
            seen.add(k)
            continue
        if k:
            f[fl] = 0
            n += 1
    return n


def drop_ids(bm) -> None:
    for seq in (bm.verts, bm.faces):
        lay = seq.layers.int.get(ID_LAYER)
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

class Geo:
    """A read of a bmesh (the edit mesh or a work copy) for measuring: coordinates (float64 of
    the float32 points), faces, edges, the records (fit source, crease edges, made and kept
    faces) and stable ids (forge_id where stamped, else index + 1). Built in one pass, in mesh
    order; holds no bmesh element."""

    def __init__(self, bm, me=None):
        bm.verts.index_update()
        bm.edges.index_update()
        bm.faces.index_update()
        self.co = np.array([v.co[:] for v in bm.verts], np.float32).astype(np.float64).reshape(-1, 3)
        n = len(self.co)
        vl, fl = bm.verts.layers.int.get(ID_LAYER), bm.faces.layers.int.get(ID_LAYER)
        self.vid = np.array([v[vl] for v in bm.verts] if vl is not None else np.arange(1, n + 1), np.int64)
        self.faces = [tuple(lp.vert.index for lp in f.loops) for f in bm.faces]
        m = len(self.faces)
        self.fid = np.array([f[fl] for f in bm.faces] if fl is not None else np.arange(1, m + 1), np.int64)
        self.edges = np.array([(e.verts[0].index, e.verts[1].index) for e in bm.edges], np.int64).reshape(-1, 2)
        self.edge_faces = [[f.index for f in e.link_faces] for e in bm.edges]
        self.face_edges = [[lp.edge.index for lp in f.loops] for f in bm.faces]
        fit = bm.verts.layers.int.get(FIT_ATTR)
        self.has_fit = fit is not None
        # (a low made before Step 4 wrote the record is read as fitted to the whole original)
        self.fit = np.array([v[fit] for v in bm.verts], np.int64) if fit is not None else np.full(n, 2, np.int64)
        cr = bm.edges.layers.bool.get(CREASE_ATTR)
        self.crease = np.array([e[cr] for e in bm.edges], bool) if cr is not None else np.zeros(len(self.edges), bool)
        self.made = self._face_flag(bm, MADE_ATTR, me)
        self.keep = self._face_flag(bm, KEEP_ATTR, me)
        self.select_mode = set(bm.select_mode)
        self.vsel = np.array([v.select for v in bm.verts], bool)
        self.esel = np.array([e.select for e in bm.edges], bool)
        self.fsel = np.array([f.select for f in bm.faces], bool)
        self.vert_faces: list = [[] for _ in range(n)]
        for fi, f in enumerate(self.faces):
            for v in f:
                self.vert_faces[v].append(fi)
        self.vert_edges: list = [[] for _ in range(n)]
        for ei, (a, b) in enumerate(self.edges):
            self.vert_edges[a].append(ei)
            self.vert_edges[b].append(ei)
        self.edge_index = {(int(min(a, b)), int(max(a, b))): i for i, (a, b) in enumerate(self.edges)}
        mins = self.co.min(axis=0) if n else np.zeros(3)
        maxs = self.co.max(axis=0) if n else np.zeros(3)
        self.size = float(np.linalg.norm(maxs - mins)) or 1.0
        self.tol = TOL_REL * self.size
        self._normals = None

    def _face_flag(self, bm, name, me) -> np.ndarray:
        m = len(self.faces)
        lay = bm.faces.layers.int.get(name)
        if lay is not None:
            return np.array([f[lay] != 0 for f in bm.faces], bool)
        if me is not None:                       # (an 8-bit or boolean record: from the synced Mesh)
            a = me.attributes.get(name)
            if a is not None and a.domain == "FACE" and len(a.data) == m:
                vals = np.zeros(m, np.int32 if a.data_type != "BOOLEAN" else bool)
                a.data.foreach_get("value", vals)
                return vals != 0
        return np.zeros(m, bool)

    # -- per face
    def face_normal(self, fi) -> np.ndarray:
        P = self.co[list(self.faces[fi])]
        n = np.zeros(3)
        for a, b in zip(P, np.roll(P, -1, axis=0)):
            n += np.cross(a, b)
        ln = float(np.linalg.norm(n))
        return n / ln if ln > 0 else n

    @property
    def normals(self) -> np.ndarray:
        """Unit normal of every face (Newell's sum, all faces at once)."""
        if self._normals is None:
            lt = np.array([len(f) for f in self.faces], np.int64)
            if not len(lt):
                self._normals = np.zeros((0, 3))
                return self._normals
            lv = np.fromiter((v for f in self.faces for v in f), np.int64, int(lt.sum()))
            ls = np.cumsum(lt) - lt
            nxt = np.arange(1, len(lv) + 1)
            nxt[ls + lt - 1] = ls
            n = np.add.reduceat(np.cross(self.co[lv], self.co[lv[nxt]]), ls, axis=0)
            ln = np.linalg.norm(n, axis=1, keepdims=True)
            self._normals = np.where(ln > 0, n / np.where(ln > 0, ln, 1.0), 0.0)
        return self._normals

    def vertex_normals(self, verts) -> np.ndarray:
        out = np.zeros((len(verts), 3))
        N = self.normals
        for i, v in enumerate(verts):
            s = N[self.vert_faces[v]].sum(axis=0) if self.vert_faces[v] else np.zeros(3)
            ln = float(np.linalg.norm(s))
            out[i] = s / ln if ln > 0 else s
        return out

    def face_area(self, fi) -> float:
        P = self.co[list(self.faces[fi])]
        n = np.zeros(3)
        for a, b in zip(P, np.roll(P, -1, axis=0)):
            n += np.cross(a, b)
        return 0.5 * float(np.linalg.norm(n))

    def corners(self, fi) -> list:
        """Corner angles of a face, in degrees."""
        P = self.co[list(self.faces[fi])]
        k = len(P)
        out = []
        for i in range(k):
            a, b = P[i - 1] - P[i], P[(i + 1) % k] - P[i]
            la, lb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
            if la <= 0 or lb <= 0:
                out.append(0.0)
                continue
            out.append(math.degrees(math.acos(float(np.clip(np.dot(a, b) / (la * lb), -1.0, 1.0)))))
        return out

    def side_lengths(self, fi) -> np.ndarray:
        P = self.co[list(self.faces[fi])]
        return np.linalg.norm(P - np.roll(P, -1, axis=0), axis=1)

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
            for i, c in enumerate(self.co):
                kd.insert(c, i)
            kd.balance()
            self._kd = kd
        return self._kd

    def face_by_id(self) -> dict:
        return {int(k): i for i, k in enumerate(self.fid) if k}

    def vert_by_id(self) -> dict:
        return {int(k): i for i, k in enumerate(self.vid) if k}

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
        return self._pn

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

    def crop_tree(self, key, centres: np.ndarray, radius: float):
        """A tree of the source's polygons with a corner within `radius` of the points (high
        space), with the map back to the original's polygons. None when nothing is that near."""
        if not len(centres):
            return None
        lo, hi = centres.min(axis=0) - radius, centres.max(axis=0) + radius
        box = np.all((self.co >= lo) & (self.co <= hi), axis=1)
        cand = np.flatnonzero(box)
        if not len(cand):
            return None
        from mathutils.kdtree import KDTree
        kd = KDTree(len(centres))
        for i, c in enumerate(centres):
            kd.insert(c, i)
        kd.balance()
        near = np.zeros(len(self.co), bool)
        for v in cand:
            if kd.find(self.co[v])[2] <= radius:
                near[v] = True
        m = (np.maximum.reduceat(near[self.lv].astype(np.int8), self.ls) > 0) & self.poly_mask(key)
        polys = np.flatnonzero(m)
        if not len(polys):
            return None
        return self._sub_tree(polys)

    def vertex_factors(self) -> np.ndarray | None:
        """The detail map's edge factor per point of the original (None without a map)."""
        if self.factors is None:
            self.factors = density.vertex_factors(self.me) if density.QR_ATTR in self.me.color_attributes \
                else False
        return None if self.factors is False else self.factors


class Hit:
    __slots__ = ("co", "dist", "index", "no")

    def __init__(self, co, no, index, dist):
        self.co, self.no, self.index, self.dist = co, no, index, dist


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
    target.local(points, radius): the same with cropped trees round the points (per patch)."""

    def __init__(self, src: _Source, l2h, region=None):
        self.src = src
        self.l2h = l2h
        self.h2l = None if l2h is None else np.linalg.inv(l2h)
        self.region = region
        self._trees: dict = {}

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
        out = D @ np.linalg.inv(self.l2h[:3, :3])     # normals: inverse transpose
        return out / np.maximum(np.linalg.norm(out, axis=-1, keepdims=True), 1e-300)

    def dir_to_low(self, D: np.ndarray) -> np.ndarray:
        D = np.asarray(D, np.float64)
        if self.h2l is None:
            return D
        out = D @ np.linalg.inv(self.h2l[:3, :3])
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

    # -- trees
    @staticmethod
    def key_of(src: int):
        if src == density.FIT_MIRRORED:
            return "kept"
        if src >= density.FIT_PART:
            return ("part", int(src) - density.FIT_PART)
        return "whole"

    def tree_for(self, src: int):
        """(tree, polygon map or None) for fit source `src` (high space)."""
        key = self.key_of(int(src))
        if key == "kept" and not self.mirrored:
            key = "whole"
        if key not in self._trees:
            t = None
            if self.region is not None:
                P, r = self.region
                Ph = self.to_high(P)
                if key == "kept":
                    side = self.on_mirrored_side(Ph)
                    Ph = np.where(side[:, None], self.reflect(Ph), Ph)
                t = self.src.crop_tree(key, Ph, r)
                if t is None:
                    t = (None, None)
            else:
                t = self.src.tree(key)
            self._trees[key] = t
        return self._trees[key]

    # -- queries (one point, high space in, low space out)
    def _prep(self, p_low, src):
        ph = self.to_high(np.asarray(p_low, np.float64).reshape(1, 3))[0]
        flip = bool(int(src) == density.FIT_MIRRORED and self.mirrored and self.on_mirrored_side(ph))
        if flip:
            ph = self.reflect(ph)
        return ph, flip

    def _back(self, h, flip):
        if h[0] is None:
            return None
        co = np.array(h[0][:], np.float64)
        no = np.array(h[1][:], np.float64)
        if flip:
            co = self.reflect(co)
            no = no * np.array([-1.0, 1.0, 1.0])
        return Hit(self.to_low(co.reshape(1, 3))[0], self.dir_to_low(no.reshape(1, 3))[0], h[2], float(h[3]))

    def _dist_scale(self) -> float:
        """Low distances per high distance (1 unless the objects differ in scale)."""
        if self.h2l is None:
            return 1.0
        return float(abs(np.linalg.det(self.h2l[:3, :3])) ** (1.0 / 3.0))

    def nearest(self, p_low, src: int, reach: float | None = None) -> Hit | None:
        """The nearest point of the point's own surface (any facing), or None."""
        from mathutils import Vector
        tree, pmap = self.tree_for(src)
        if tree is None:
            return None
        ph, flip = self._prep(p_low, src)
        s = self._dist_scale()
        h = tree.find_nearest(Vector(ph), reach / s) if reach is not None else tree.find_nearest(Vector(ph))
        h = _remap(h, pmap)
        hit = self._back(h, flip)
        if hit is not None:
            hit.dist *= s
        return hit

    def ray(self, p_low, d_low, src: int, reach: float) -> Hit | None:
        from mathutils import Vector
        tree, pmap = self.tree_for(src)
        if tree is None:
            return None
        ph, flip = self._prep(p_low, src)
        dh = self.dir_to_high(np.asarray(d_low, np.float64).reshape(1, 3))[0]
        if flip:
            dh = dh * np.array([-1.0, 1.0, 1.0])
        s = self._dist_scale()
        h = _remap(tree.ray_cast(Vector(ph), Vector(dh), reach / s), pmap)
        hit = self._back(h, flip)
        if hit is not None:
            hit.dist *= s
        return hit

    def surface(self, p_low, n_low, src: int, e: float) -> Hit | None:
        """The point's own surface, by Step 4's rules: along the normal both ways, the nearest
        hit facing it within REACH x e; the nearest facing point instead when the ray found none
        or ran on (farther than STAND_FOR x the nearest + FIT_SLACK x e); None when nothing
        facing it lies within reach (a point pushed through a thin part)."""
        n = np.asarray(n_low, np.float64)
        reach = REACH * e
        best = None
        for s in (1.0, -1.0):
            h = self.ray(p_low, n * s, src, reach)
            if h is not None and float(np.dot(h.no, n)) > FACING and (best is None or h.dist < best.dist):
                best = h
        near = self.nearest(p_low, src, reach)
        if near is not None and float(np.dot(near.no, n)) <= 0.0:
            near = None
        if best is not None and near is not None and best.dist > STAND_FOR * near.dist + FIT_SLACK * e:
            best = near
        return best if best is not None else near

    def project(self, P, N, S, E) -> tuple:
        """Each point onto its own surface (surface()): (points, normals, found mask), low space."""
        P = np.asarray(P, np.float64).reshape(-1, 3)
        out, nout = P.copy(), np.zeros_like(P)
        ok = np.zeros(len(P), bool)
        for i in range(len(P)):
            h = self.surface(P[i], N[i], int(S[i]), float(E[i] if np.ndim(E) else E))
            if h is not None:
                out[i], nout[i], ok[i] = h.co, h.no, True
        return out, nout, ok

    # -- the original's creases
    def crease_points(self, centres_low: np.ndarray, radius: float, e: float, src: int) -> dict:
        """Points of the original's sharp creases within `radius` of the points (low space), for
        fit source `src`: the midpoints of the original's edges whose faces meet at SHARP degrees
        or more, kept where the original's normal turns SHARP degrees or more across
        +- SHARP_HALF x e (sampled every SHARP_STEP x e across) - a crease at the low's own scale,
        not a fold of the original's finer facets. Returns {'co', 'no', 'dir' (along the crease),
        'edge' (the original's two vertex ids, for chaining)}, low space."""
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
        key = self.key_of(int(src))
        if key == "kept" and not self.mirrored:
            key = "whole"
        lo, hi = Ph.min(axis=0) - radius, Ph.max(axis=0) + radius
        box = np.all((S.co >= lo) & (S.co <= hi), axis=1)
        pm = (np.maximum.reduceat(box[S.lv].astype(np.int8), S.ls) > 0) & S.poly_mask(key)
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
        sharp = np.degrees(np.arccos(dots)) >= SHARP
        mid = 0.5 * (S.co[ea] + S.co[eb])
        # only near the points asked about
        from mathutils.kdtree import KDTree
        kd = KDTree(len(Ph))
        for i, c in enumerate(Ph):
            kd.insert(c, i)
        kd.balance()
        keep = [i for i in np.flatnonzero(sharp) if kd.find(mid[i])[2] <= radius]
        if not keep:
            return empty
        tree, _pmap = self.tree_for(src)
        if tree is None:
            return empty
        from mathutils import Vector
        half = SHARP_HALF * e / self._dist_scale()
        step = SHARP_STEP * e / self._dist_scale()
        offs = [k * step for k in range(-int(half / step + 1e-9), int(half / step + 1e-9) + 1)]
        co, no, dr, ed = [], [], [], []
        for i in keep:
            n = na[i] + nb[i]
            ln = float(np.linalg.norm(n))
            if ln <= 1e-12:
                continue
            n /= ln
            d = S.co[eb[i]] - S.co[ea[i]]
            dl = float(np.linalg.norm(d))
            if dl <= 0:
                continue
            d /= dl
            u = np.cross(n, d)
            ns = []
            for t in offs:
                h = tree.find_nearest(Vector(mid[i] + u * t), 2.0 * half + dl)
                if h[0] is not None:
                    ns.append(np.array(h[1][:]))
            if len(ns) < 2:
                continue
            Nn = np.array(ns)
            turn = math.degrees(math.acos(float(np.clip((Nn @ Nn.T).min(), -1.0, 1.0))))
            if turn < SHARP:
                continue
            co.append(mid[i])
            no.append(n)
            dr.append(d)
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


def _remap(h, pmap):
    if h[0] is None or pmap is None:
        return h
    return (h[0], h[1], int(pmap[h[2]]), h[3])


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

def _face_samples(geo: Geo, fi) -> tuple:
    """(corners, unit normal, samples: the middle and each side's middle, longest side)."""
    P = geo.co[list(geo.faces[fi])]
    n = geo.normals[fi]
    sides = list(zip(P, np.roll(P, -1, axis=0)))
    samples = [P.mean(axis=0)] + [(a + b) * 0.5 for a, b in sides]
    return P, n, samples, max(float(np.linalg.norm(a - b)) for a, b in sides) or 1e-9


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


def face_gaps(geo: Geo, faces, target: Target, tol: float | None = None) -> dict:
    """The dent gate's measure on some faces: face -> its worst signed gap (- inside: a dent,
    + outside: a bump) where it lies off its own original by more than it can explain: more
    than DENT_RATIO x its chord error (e x turn / 8, the turn of the original's normal under
    it) and more than tol, where the original under it is one smooth sheet (within half the gap
    of a plane: a face over a crease it bridges has the floor under some samples and the rim
    under others - detail it does not follow, not a dent it made)."""
    tol = geo.tol if tol is None else tol
    out = {}
    for fi in faces:
        if not judged(geo, fi):
            continue
        src = face_source(geo, fi)
        P, nv, samples, reach = _face_samples(geo, fi)
        ns, under, worst = [], [], 0.0
        for k, pv in enumerate(list(P) + samples):
            h = target.nearest(pv, src)
            if h is None or float(np.dot(h.no, nv)) <= 0.0:
                continue
            ns.append(h.no)
            if k < len(P):
                under.append(h.co)
                continue
            gap = float(np.dot(pv - h.co, h.no))
            if abs(gap) > abs(worst):
                worst = gap
            best = None
            for s_ in (1.0, -1.0):
                r = target.ray(pv, nv * s_, src, reach)
                if r is not None and float(np.dot(r.no, nv)) > 0.0 and (best is None or r.dist < best.dist):
                    best = r
            under.append((best or h).co)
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
    else the nearest)."""
    outs, under = [], []
    for fi in faces:
        if not judged(geo, fi):
            continue
        src = face_source(geo, fi)
        _P, nv, samples, reach = _face_samples(geo, fi)
        for pv in samples:
            near = target.nearest(pv, src)
            if near is None:
                continue
            outs.append(near.dist)
            best = None
            for s in (1.0, -1.0):
                h = target.ray(pv, nv * s, src, reach)
                if h is not None and float(np.dot(h.no, nv)) > 0.0 and (best is None or h.dist < best.dist):
                    best = h
            under.append((best or near).co)
    return outs, under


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
    outs, under = _out_under(geo, faces, target)
    back = _back(geo, faces, list(under) + (list(others) if others is not None else []))
    return _rms(outs), _rms(back), under


def _turn_across(target: Target, mid, u, half, src) -> float | None:
    """How much the original's normal turns (deg) between mid - u x half and mid + u x half."""
    a = target.nearest(mid - u * half, src, 4.0 * half + 1e-30)
    b = target.nearest(mid + u * half, src, 4.0 * half + 1e-30)
    if a is None or b is None:
        return None
    return math.degrees(math.acos(float(np.clip(np.dot(a.no, b.no), -1.0, 1.0))))


def _seg_dist(P: np.ndarray, A: np.ndarray, B: np.ndarray) -> np.ndarray:
    """Distance from each point of P to the nearest of the segments A-B: (len(P),)."""
    if not len(A) or not len(P):
        return np.full(len(P), np.inf)
    AB = B - A
    L = np.maximum((AB * AB).sum(axis=1), 1e-300)
    out = np.full(len(P), np.inf)
    for i in range(0, len(P), 256):
        Q = P[i:i + 256]
        t = np.clip(((Q[:, None, :] - A[None]) * AB[None]).sum(axis=2) / L[None], 0.0, 1.0)
        C = A[None] + t[..., None] * AB[None]
        out[i:i + 256] = np.linalg.norm(Q[:, None, :] - C, axis=2).min(axis=1)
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
             e: float | None = None) -> list:
    """What is wrong in a patch (design 4.4), as findings sorted by kind and then by face id.
    patch None (and no faces): every judged face of the part (Find problems). faces: face
    indices of geo to judge instead (a work copy's patch, its new faces included). Made faces
    and points with no fit record are never judged. kinds: only these kinds. crease: crease
    points to use (_patch_creases); found here when None. e: the local edge (patch.e_loc, else
    measured)."""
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
        gaps = face_gaps(geo, judged_faces, target, tol)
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
    cp = None
    if need_crease:
        cp = crease if crease is not None else _patch_creases(geo, judged_faces, target, e)
    if "crease cut across" in want and cp is not None:
        found += _cut_across(geo, judged_faces, target, cp, tol, e)
    if "bend in the wrong place" in want and cp is not None:
        found += _wrong_bends(geo, judged_faces, target, cp, e)
    shape = _shape_faults(geo, judged_faces)
    for kind in ("needle", "long face", "flat corner"):
        if kind in want and shape[kind]:
            found += _group(geo, kind, shape[kind], lambda i, v, k=kind: _shape_words(k, len(i)),
                            lambda v: 0.0, lambda v: float(max(v)))
    if "pole on a crease" in want and cp is not None:
        found += _crease_poles(geo, judged_faces, cp, e, fs, patch)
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


def _shape_words(kind: str, n: int) -> str:
    one, many = {"needle": ("a needle-thin face", "needle-thin faces"),
                 "long face": ("a long thin face", "long thin faces"),
                 "flat corner": ("a face with a flat corner", "faces with a flat corner")}[kind]
    return one if n == 1 else f"{n} {many}"


RED_ADVICE = ("This area is painted full red. It takes", "quads from the rest and leaves thin",
              "triangles where the red ends. Make it", "lighter (orange) and run Step 4 again.")


def _folds(geo: Geo, faces, target: Target, e: float) -> list:
    """A face whose normal points against the original's under it, or an edge bending over
    FOLD_DIHEDRAL where the original turns less than FOLD_TURN across it."""
    bad = {}
    for fi in faces:
        src = face_source(geo, fi)
        _P, nv, samples, _reach = _face_samples(geo, fi)
        h = target.nearest(samples[0], src, REACH * e)
        if h is not None and float(np.dot(h.no, nv)) < 0.0:
            bad[fi] = 180.0
    fs = set(faces)
    N = geo.normals
    for ei in sorted({x for f in faces for x in geo.face_edges[f]}):
        lf = geo.edge_faces[ei]
        if len(lf) != 2 or not (lf[0] in fs or lf[1] in fs):
            continue
        ang = math.degrees(math.acos(float(np.clip(np.dot(N[lf[0]], N[lf[1]]), -1.0, 1.0))))
        if ang <= FOLD_DIHEDRAL:
            continue
        a, b = geo.co[geo.edges[ei][0]], geo.co[geo.edges[ei][1]]
        n = N[lf[0]] + N[lf[1]]
        ln = float(np.linalg.norm(n))
        d = b - a
        dl = float(np.linalg.norm(d))
        if ln <= 1e-12 or dl <= 0:
            u = N[lf[0]]
        else:
            u = np.cross(n / ln, d / dl)
        turn = _turn_across(target, 0.5 * (a + b), u, BEND_HALF * e, face_source(geo, lf[0]))
        if turn is not None and turn < FOLD_TURN:
            for f in lf:
                if f in fs:
                    bad[f] = max(bad.get(f, 0.0), ang)
    return _group(geo, "fold", bad, lambda i, v: "a fold (faces turned over)" if len(i) < 3 else
                  f"a fold ({len(i)} faces turned over)", lambda v: 0.0, lambda v: max(v) / 90.0)


def _patch_creases(geo: Geo, faces, target: Target, e: float) -> dict:
    """Crease points of the original under the patch faces, per fit source, with the patch
    face each lies on (the nearest low face within e)."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    out = {"co": [], "no": [], "dir": [], "edge": [], "face": []}
    if not faces:
        return {k: np.array(v) for k, v in out.items()}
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
        C = np.array([geo.co[list(geo.faces[f])].mean(axis=0) for f in fl])
        radius = max(float(geo.side_lengths(f).max()) for f in fl)
        cp = target.crease_points(C, radius, e, src)
        for i in range(len(cp["co"])):
            p = Vector(cp["co"][i])
            h = low.find_nearest(p, e)
            if h[0] is None:
                continue
            # a point on an edge is as near to the faces on both sides: the lowest of them, so
            # the last bits of a float (the model's scale) never pick the face
            near = [owner[x[2]] for x in low.find_nearest_range(p, h[3] + 1e-6 * e)] or [owner[h[2]]]
            near = [g for g in near if g in fs and face_source(geo, g) == src]
            if not near:
                continue
            f = min(near, key=lambda g: int(geo.fid[g]))
            out["co"].append(cp["co"][i])
            out["no"].append(cp["no"][i])
            out["dir"].append(cp["dir"][i])
            out["edge"].append(cp["edge"][i] + 10 ** 12 * (src + 1))   # (chains within one source)
            out["face"].append(f)
    return {"co": np.array(out["co"]).reshape(-1, 3), "no": np.array(out["no"]).reshape(-1, 3),
            "dir": np.array(out["dir"]).reshape(-1, 3), "edge": np.array(out["edge"], np.int64).reshape(-1, 2),
            "face": np.array(out["face"], np.int64)}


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


def _cut_across(geo: Geo, faces, target: Target, cp: dict, tol: float, e: float) -> list:
    """Crease points of the original on the patch farther than tol from every low edge, in runs
    of at least RUN along the crease: big faces cut across the crease (the stepped notch)."""
    if not len(cp["co"]):
        return []
    E = _patch_edges(geo, faces + geo.face_ring(faces, 1))
    d = _seg_dist(cp["co"], geo.co[E[:, 0]], geo.co[E[:, 1]])
    off = np.flatnonzero(d > tol)
    out = []
    for chain in _chains(cp["edge"], off):
        if len(chain) < RUN:
            continue
        fl = sorted({int(cp["face"][i]) for i in chain})
        worst = float(d[chain].max())
        share = len(chain) / max(1, len(cp["co"]))
        out.append(Finding("crease cut across", [int(geo.fid[f]) for f in fl], 1000.0 * worst, worst / tol,
                           f"crease cut across ({len(chain)} points)", points=cp["co"][chain],
                           extra={"followed": round(float((d <= tol).mean()), 4), "points": len(chain),
                                  "share": round(share, 4)}))
    return out


def _wrong_bends(geo: Geo, faces, target: Target, cp: dict, e: float) -> list:
    """A low edge bending BEND degrees or more where the original turns less than half as much
    across it, with a sharp crease of the original within one e: the faceting of a crease the
    faces cut across. The original's turn is measured right across the edge (+- BEND_HALF x e,
    clear of a crease beside it) and taken over the same span as the low's own bend (between its
    two faces' middles): where the original curves smoothly (a horn, a limb) the low bends with
    it at every edge and that is no fault; where it is flat across the edge, the bend belongs to
    the crease beside it."""
    if not len(cp["co"]):
        return []
    from mathutils.kdtree import KDTree
    kd = KDTree(len(cp["co"]))
    for i, c in enumerate(cp["co"]):
        kd.insert(c, i)
    kd.balance()
    fs = set(faces)
    N = geo.normals
    bad, pts = {}, {}
    for ei in sorted({x for f in faces for x in geo.face_edges[f]}):
        lf = geo.edge_faces[ei]
        if len(lf) != 2 or not (lf[0] in fs and lf[1] in fs):
            continue
        ang = math.degrees(math.acos(float(np.clip(np.dot(N[lf[0]], N[lf[1]]), -1.0, 1.0))))
        if ang < BEND:
            continue
        a, b = geo.co[geo.edges[ei][0]], geo.co[geo.edges[ei][1]]
        mid = 0.5 * (a + b)
        if kd.find(mid)[2] > e:
            continue
        n = N[lf[0]] + N[lf[1]]
        ln = float(np.linalg.norm(n))
        d = b - a
        dl = float(np.linalg.norm(d))
        if ln <= 1e-12 or dl <= 0:
            continue
        u = np.cross(n / ln, d / dl)
        turn = _turn_across(target, mid, u, BEND_HALF * e, face_source(geo, lf[0]))
        if turn is None:
            continue
        c0 = geo.co[list(geo.faces[lf[0]])].mean(axis=0)
        c1 = geo.co[list(geo.faces[lf[1]])].mean(axis=0)
        span = abs(float(np.dot(c1 - c0, u)))
        if turn * span / (2.0 * BEND_HALF * e) >= 0.5 * ang:
            continue
        for f in lf:
            bad[f] = max(bad.get(f, 0.0), ang)
        pts[ei] = mid
    return _group(geo, "bend in the wrong place", bad,
                  lambda i, v: "bent where the original is not" if len(i) <= 2 else
                  f"{len(i)} faces bent where the original is not",
                  lambda v: 0.0, lambda v: max(v) / BEND)


def _shape_faults(geo: Geo, faces) -> dict:
    """needle (a corner under NEEDLE deg), long face (longest / shortest side over LONG), flat
    corner (a quad corner over FLAT): face -> its measure. Faces with a crease edge (carve's or
    Follow crease's own lines) only for a corner under NEEDLE_CREASE."""
    out = {"needle": {}, "long face": {}, "flat corner": {}}
    for fi in faces:
        ang = geo.corners(fi)
        on_crease = any(geo.crease[x] for x in geo.face_edges[fi])
        lo = min(ang)
        if on_crease:
            if lo < NEEDLE_CREASE:
                out["needle"][fi] = NEEDLE / max(lo, 1e-6)
            continue
        if lo < NEEDLE:
            out["needle"][fi] = NEEDLE / max(lo, 1e-6)
        sl = geo.side_lengths(fi)
        if float(sl.min()) <= 0 or float(sl.max()) / float(sl.min()) > LONG:
            out["long face"][fi] = float(sl.max()) / max(float(sl.min()), 1e-300) / LONG
        if len(ang) == 4 and max(ang) > FLAT:
            out["flat corner"][fi] = max(ang) / FLAT
    return out


def irregular(geo: Geo, v) -> bool:
    """A pole: a point whose faces cannot all have their regular corners round it (their
    regular corners, 180 (k - 2) / k for a k-gon, do not add up to 360 degrees): on quads a
    point of other than 4 edges, on triangles of other than 6, 2 quads + 3 triangles regular."""
    tot = sum(180.0 * (len(geo.faces[f]) - 2) / len(geo.faces[f]) for f in geo.vert_faces[v])
    return abs(tot - 360.0) > 1e-6


def _crease_poles(geo: Geo, faces, cp: dict, e: float, fs, patch) -> list:
    """An inner pole (irregular(): on quads a point of other than 4 edges) whose faces a crease
    of the original crosses."""
    if not len(cp["co"]):
        return []
    crossed = {int(f) for f in cp["face"]}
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
    mean = {}

    def m(f):
        if f not in mean:
            mean[f] = float(np.mean(geo.side_lengths(f)))
        return mean[f]
    for fi in faces:
        nb = sorted({g for x in geo.face_edges[fi] for g in geo.edge_faces[x] if g != fi})
        if not nb:
            continue
        med = float(np.median([m(g) for g in nb]))
        r = m(fi) / med if med > 0 else math.inf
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
             "G7": "Left as it was: nothing got better"}


def _shape_stats(geo: Geo, faces) -> dict:
    worst, flat = 180.0, 0.0
    for f in faces:
        a = geo.corners(f)
        worst = min(worst, min(a))
        if len(a) == 4:
            flat = max(flat, max(a))
    return {"worst": worst, "flat": flat}


class Goal:
    """What a tool must reach (G7). kind 'auto': at least one finding resolved and none added;
    'fit': the both-ways gap falls by at least `gain`; 'none': no goal (the other gates only).
    tris: how many more triangles the tool may add (the triangle count may not grow otherwise).
    border_jump: density jumps on the patch's border ring are exempt up to this ratio (Denser,
    Coarser)."""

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
            return a <= (1.0 - self.gain) * b
        cb, ca = counts(before), counts(after)
        return sum(ca.values()) < sum(cb.values()) and all(ca[k] <= cb[k] for k in KINDS)


def _tris(geo: Geo, faces) -> int:
    return sum(len(geo.faces[f]) - 2 for f in faces)


def verify(before: Geo, after: Geo, patch: Patch, target: Target, base: Geo | None = None,
           goal: Goal | None = None, findings_before=None, findings_after=None) -> Verdict:
    """The one gate for every tool (design 4.5): the candidate `after` (a work copy, forge_id
    stamped) against `before` (the mesh just before this fix) and `base` (the low exactly as
    Step 4 left it, FORGE_fixbase), over the patch faces. Passes only if all hold:
      G1 nothing outside moves: every point and face outside the patch, and every made or
         pinned one, keeps its coordinates and corners bit for bit (by forge_id);
      G2 no new defects (open, broken, loose, stacked, doubled) on the patch + one ring;
      G3 no new folds; G5 no new dent or bump (or fewer and smaller);
      G4 the both-ways gap at most FIT_GROWTH x the base region's and x before's;
      G6 worst corner >= min(base worst, ANGLE_FLOOR), flattest <= max(base flattest, FLAT), no
         face under AREA_FLOOR x its own area before, needle / long / flat / jump counts not up,
         triangles not up (beyond goal.tris);
      G7 the goal (Goal).
    findings_before / after: diagnose() results when the caller has them."""
    v = Verdict()
    goal = goal or Goal("auto")
    movable = set(patch.inner)
    pf_ids = set(patch.faces)
    # -- G1, by forge_id
    bv, av = before.vert_by_id(), after.vert_by_id()
    bf, af = before.face_by_id(), after.face_by_id()
    for k, i in bv.items():
        j = av.get(k)
        if j is None:
            if k not in movable:
                v.fail("G1", GATE_ROWS["G1"])
                break
            continue
        if k not in movable and not np.array_equal(before.co[i].astype(np.float32), after.co[j].astype(np.float32)):
            v.fail("G1", GATE_ROWS["G1"])
            break
    if "G1" not in v.failed:
        for k, i in bf.items():
            if k in pf_ids:
                continue
            j = af.get(k)
            if j is None or [int(before.vid[x]) for x in before.faces[i]] != [int(after.vid[x]) for x in after.faces[j]]:
                v.fail("G1", GATE_ROWS["G1"])
                break
    # the patch in each state: its faces by id, plus the faces the op made (id 0) - or, for a
    # face count unchanged, the same ids
    a_faces = sorted([af[k] for k in patch.faces if k in af] + [j for j, k in enumerate(after.fid) if k == 0])
    b_faces = sorted(bf[k] for k in patch.faces if k in bf)
    # -- G2 (patch + one ring)
    db = defect_counts(before, sorted(set(b_faces) | set(before.face_ring(b_faces, 1))))
    da = defect_counts(after, sorted(set(a_faces) | set(after.face_ring(a_faces, 1))))
    v.measures["defects"] = {"before": db, "after": da}
    if any(da[k] > db[k] for k in db):
        v.fail("G2", GATE_ROWS["G2"])
    # -- findings
    e = patch.e_loc or e_local(before, b_faces)
    if findings_before is None:
        findings_before = diagnose(before, None, target, faces=b_faces, e=e)
    if findings_after is None:
        findings_after = diagnose(after, None, target, faces=a_faces, e=e)
    cb, ca = counts(findings_before), counts(findings_after)
    v.measures["findings"] = {"before": cb, "after": ca}
    if ca["fold"] > cb["fold"]:
        v.fail("G3", GATE_ROWS["G3"])
    # -- G4: each pair of states on the same original points (those under both)
    out_b, ub = _out_under(before, b_faces, target)
    out_a, ua = _out_under(after, a_faces, target)
    fit_b = _rms(out_b) + _rms(_back(before, b_faces, ub + ua))
    fit_a = _rms(out_a) + _rms(_back(after, a_faces, ua + ub))
    v.measures["fit_before"], v.measures["fit_after"] = fit_b, fit_a
    if fit_a > FIT_GROWTH * fit_b:
        v.fail("G4", GATE_ROWS["G4"])
    base_faces = base_region(base, after, a_faces, e) if base is not None else []
    if base_faces:
        # (the base region reaches a little past the patch: measured back from the original
        # under the patch only, so both cover the same original)
        out_0, _u0 = _out_under(base, base_faces, target)
        fit_0 = _rms(out_0) + _rms(_back(base, base_faces, ua))
        fit_a0 = _rms(out_a) + _rms(_back(after, a_faces, ua))
        v.measures["fit_base"], v.measures["fit_after_vs_base"] = fit_0, fit_a0
        if fit_a0 > FIT_GROWTH * fit_0:
            v.fail("G4", GATE_ROWS["G4"])
    # -- G5
    gb = face_gaps(before, b_faces, target)
    ga = face_gaps(after, a_faces, target)
    v.measures["gaps"] = {"before": len(gb), "after": len(ga)}
    if ga and not (len(ga) < len(gb) and max(abs(x) for x in ga.values()) < max(abs(x) for x in gb.values())):
        v.fail("G5", GATE_ROWS["G5"])
    # -- G6
    sb = _shape_stats(base, base_faces) if base_faces else _shape_stats(before, b_faces)
    sa = _shape_stats(after, a_faces)
    v.measures["shape"] = {"base": sb, "after": sa}
    if sa["worst"] < min(sb["worst"], ANGLE_FLOOR) or sa["flat"] > max(sb["flat"], FLAT):
        v.fail("G6", GATE_ROWS["G6"])
    for k, j in af.items():
        i = bf.get(k)
        if i is not None and k in pf_ids and after.face_area(j) < AREA_FLOOR * before.face_area(i):
            v.fail("G6", GATE_ROWS["G6"])
            break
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
        for i, f in enumerate(base.faces):
            kd.insert(base.co[list(f)].mean(axis=0), i)
        kd.balance()
        base._face_kd = kd                       # (kept with the base read: built once per part)
    pts = [geo.co[list(geo.faces[f])].mean(axis=0) for f in faces] + \
        [geo.co[v] for f in faces for v in geo.faces[f]]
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
        """The mesh before the fix, read from the stamped copy as it was handed out."""
        if self._before is None:
            tmp = self.bm.copy()
            stamp_ids(tmp)
            self._before = Geo(tmp, self.ob.data)
            tmp.free()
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
