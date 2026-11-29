"""Fix selected, the tools: Snap to original, Smooth on surface, clean triangles, the patch's own
tidy, Auto fix (the ladder L0-L3), Find problems and the plain words a row says (design
docs/plan/DESIGN_fix_tools.md, sections 5, 6.1, 6.2, 7; packages F2 and F3's engine).

Everything stands on fixkit: patches (the selection grown by one ring, its border pinned),
Target (each point's own original), diagnose (what is wrong), verify (the one gate) and the
transaction (a fix runs on a copy of the edit mesh and is written back only when the gate
passes, so a refused fix leaves the mesh bit for bit as it was).

  - Snap to original (6.2): every inner point onto its own original (along its normal both
    ways, Step 4's lookup rules), one light relax along the surface and a re-snap; then each
    move is judged on its own, in forge_id order among its neighbours as they are by then, and
    kept only if its faces come closer to the original both ways (no deeper dig) and keep
    their shape (corner floors, flattest corner, area); then the patch must lie no farther from
    the original than Step 4's own result there (G4 against the base): the moves that cost the
    most are put back until it does.
  - Smooth on surface (6.1): six rounds of a relax along the surface (the border pinned, points
    on a crease line slide along it only), each back onto the original; a move is kept when its
    faces stay within the chord slack of the original (FIT_SLACK x e) or no farther than they
    were, dig no deeper, and get a better shape; then the same patch bound.
  - Clean triangles (L2): pairs of triangles joined into quads (crease edges protected as seams
    while it runs), a diagonal turned where that raises the pair's smaller corner, the shortest
    side of a needle collapsed where both ends are free; all or nothing.
  - Tidy (L0): the patch's own doubled points, zero-length edges, faces lying on each other,
    openings and turned faces, on the patch only (never the whole mesh); all or nothing.
  - Auto fix (5): per island, diagnose, then the rungs L0 tidy, L1 snap, L2 clean triangles,
    L3 smooth (LADDER: the findings each is tried for; L3 also takes the dent or bump L1 left),
    each on the result of the last one the gate accepted, each verified with design G7 (a
    finding resolved, none added); the ladder stops when nothing is left. Nothing found, or no
    rung accepted: nothing changes (stray triangles alone are the tidy-up pass's, F9).
  - Find problems (7): a generator over the whole part (yields its progress, about every
    CHUNK_SECONDS of work, so Blender stays responsive and Stop works), skipping made and kept
    faces; spots ranked by what shows, the top TOP shown, the worst finding of each kind among
    them.
  - Place words (5, item 4): only words Forge has: a mark's own name where the face kit has
    marked the spot, a cut-off part by its name ("the tail", "the tail root" where it meets the
    body), a body region (density.region_labels) with its side, else the part's name.

Principles: sizes are ratios of the local edge (e_loc) or the part's size (tol), angles in
degrees; points and faces are always taken in forge_id order, never as a set of bmesh elements;
the same spot gives the same decisions at x0.01, x1 and x100 and under any PYTHONHASHSEED.

Entry points (F3's operator and panel, and F4-F8):
  tool_fix(ob, tool, target, patches_=None, base=None, words=None) -> [IslandResult]
      tool: 'snap' | 'smooth' | 'auto' (one transaction per island, one undo copy per call)
  run_tool(ob, patch, target, tool, base=None, goal=None) -> IslandResult (one island)
  auto_fix(ob, patch, target, base=None) -> IslandResult
  Snap / Smooth / CleanTriangles / Tidy: tools in fixkit's form, tool(work_bm, patch, target)
  find_problems(ob, target, words=None, chunk=CHUNK_SECONDS) -> generator; StopIteration.value
      is a Report (.spots ranked, .rows, .crease, .seconds)
  Words(ob, report_part=None, marks=None).place(geo, faces) -> 'the head, left'
  twin_seeds(geo, faces, target, e) -> face indices on the other side, or None
"""

from __future__ import annotations

import heapq
import math
import time

import bmesh
import bpy
import numpy as np

from . import density
from . import fixkit as K

# ----------------------------------------------------------------------------- measures (ratios, degrees)

SMOOTH_ROUNDS = 6        # rounds of the relax along the surface (6.1)
SMOOTH_STEP = 0.5        # each round moves a point this share of the way to its neighbours' middle
SMOOTH_GAIN = 0.05       # Smooth's own gain: the worst corner up, or the edge-length spread down, by this share
JUDGED = 3               # a point is judged again when a neighbour is put back, at most this many times
JOIN_ANGLE = 40.0        # deg: join_triangles' face and shape thresholds (L2)
DEGENERATE = 1e-3        # x e_loc: L2's zero-length edge
TWIN_REACH = 1.0         # x e_loc: a face's twin has its middle within one local edge of the face's mirror image
SIDE_SHARE = 0.02        # a spot this share of the part's size (or 2 e_loc) off the middle has a side
CHUNK_SECONDS = 0.1      # Find problems yields after about this much work
BLOCK_FACES = 240        # Find problems judges the part in blocks of about this many faces
GAP_FACES = 60           # ... and looks for dents in a block this many faces at a time
TOP = 10                 # spots listed and walked by Next / Previous
LADDER = {                 # Auto fix's rungs, in order, and the findings each one is tried for (design 5)
    "tidy": ("defect", "fold"),          # (a fold may be a face turned over: the winding flood)
    "snap": ("dent", "bump"),
    "clean": ("needle", "long face"),
    # (L3 also takes what L1 and L2 left: its relax and re-projection lift a dent the point-by-
    # point put-back of Snap cannot, and even out what clean triangles joined)
    "smooth": ("flat corner", "fold", "needle", "long face", "dent", "bump"),
}
PLURAL = {"dent": ("a dent", "dents"), "bump": ("a bump", "bumps"), "fold": ("a fold", "folds"),
          "crease cut across": ("a crease cut across", "creases cut across"),
          "bend in the wrong place": ("a bend in the wrong place", "bends in the wrong place"),
          "needle": ("a needle-thin face", "needle-thin faces"), "long face": ("a long thin face", "long thin faces"),
          "flat corner": ("a flat corner", "flat corners"), "pole on a crease": ("a pole on a crease", "poles on a crease"),
          "density jump": ("a jump in quad size", "jumps in quad size"), "defect": ("a hole or doubled face",
                                                                               "holes or doubled faces"),
          "painted full red": ("full-red paint", "full-red paint")}
CREASE_KINDS = ("crease cut across", "bend in the wrong place", "pole on a crease")   # (L4a / L4b's)
SHORT = {"dent": "a dent", "bump": "a bump", "fold": "a fold", "crease cut across": "a crease cut",
         "bend in the wrong place": "a bad bend", "needle": "thin faces", "long face": "thin faces",
         "flat corner": "a flat corner", "pole on a crease": "a crease pole", "density jump": "a size jump",
         "defect": "a hole", "painted full red": "red paint"}


def _count_words(kind: str, n: int) -> str:
    one, many = PLURAL[kind]
    return one if n == 1 else f"{n} {many}"


def _mm(x: float) -> str:
    v = 1000.0 * float(x)
    return f"{v:.2f}" if v < 1 else (f"{v:.1f}" if v < 100 else f"{v:.0f}")


# ----------------------------------------------------------------------------- the patch as local arrays

def _cross(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Row-wise cross product (np.cross costs more than the sum on a few rows)."""
    return np.stack([a[:, 1] * b[:, 2] - a[:, 2] * b[:, 1], a[:, 2] * b[:, 0] - a[:, 0] * b[:, 2],
                     a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]], axis=1)


class _Mini:
    """Some faces on a set of points, read like fixkit.Geo for the face lookups and the shape
    measures (co, faces, normals, centres, side_lengths, fit, made; angles when asked)."""

    def __init__(self, P: np.ndarray, faces: list, fit: np.ndarray):
        self.co = P
        self.faces = faces
        self.fit = fit
        self.made = np.zeros(len(faces), bool)
        lt = np.fromiter((len(f) for f in faces), np.int64, len(faces))
        self.lt = lt
        self.ls = np.cumsum(lt) - lt
        self.lv = np.fromiter((v for f in faces for v in f), np.int64, int(lt.sum()))
        nl = len(self.lv)
        off = np.arange(nl) - np.repeat(self.ls, lt)
        start = np.repeat(self.ls, lt)
        tot = np.repeat(lt, lt)
        self.nxt = start + (off + 1) % np.maximum(tot, 1)
        self.prv = start + (off - 1) % np.maximum(tot, 1)
        self.lf = np.repeat(np.arange(len(faces)), lt)
        self._angles = None
        if len(faces):
            Q = P[self.lv]
            self._q, self._qn = Q, Q[self.nxt]
            n = np.add.reduceat(_cross(Q, self._qn), self.ls, axis=0)
            ln = np.sqrt((n * n).sum(axis=1))[:, None]
            self.normals = np.where(ln > 0, n / np.where(ln > 0, ln, 1.0), 0.0)
            self.areas = 0.5 * ln[:, 0]
            self.centres = np.add.reduceat(Q, self.ls, axis=0) / lt[:, None]
            d = Q - self._qn
            self.sides = np.sqrt((d * d).sum(axis=1))
        else:
            self.normals = self.centres = np.zeros((0, 3))
            self.areas = self.sides = np.zeros(0)
            self._angles = np.zeros(0)

    @property
    def angles(self) -> np.ndarray:
        """Per corner, in degrees, signed against the face's normal (a caved-in corner reads over
        180), as fixkit.Geo.angles."""
        if self._angles is None:
            Q = self._q
            a = self.co[self.lv[self.prv]] - Q
            b = self._qn - Q
            cr = _cross(a, b)
            ang = np.degrees(np.arctan2(np.sqrt((cr * cr).sum(axis=1)), (a * b).sum(axis=1)))
            turn = (_cross(-a, b) * self.normals[self.lf]).sum(axis=1)
            ok = ((a * a).sum(axis=1) > 0) & ((b * b).sum(axis=1) > 0)
            self._angles = np.where(ok, np.where(turn < 0.0, 360.0 - ang, ang), 0.0)
        return self._angles

    def side_lengths(self, fi):
        s = int(self.ls[fi])
        return self.sides[s:s + int(self.lt[fi])]

    def shape(self) -> dict:
        """worst corner, flattest quad corner, caved-in faces, edge-length spread (CV)."""
        if not len(self.faces):
            return {"worst": 180.0, "flat": 0.0, "caved": 0, "cv": 0.0}
        ang = self.angles
        lo = np.minimum.reduceat(ang, self.ls)
        hi = np.maximum.reduceat(ang, self.ls)
        quad = self.lt == 4
        s = self.sides
        return {"worst": float(min(180.0, lo.min())), "flat": float(hi[quad].max()) if quad.any() else 0.0,
                "caved": int(((hi > K.REFLEX) & (self.lt > 3)).sum()),
                "cv": float(s.std() / s.mean()) if s.mean() > 0 else 0.0}


class _Local:
    """A patch of a work bmesh as small arrays: its points (local index; .vi their bmesh index,
    .vid their forge_id), faces (local corner tuples), which points may move (inner), each
    point's faces and neighbours, the crease lines through it, fit sources."""

    def __init__(self, bm, patch: K.Patch):
        g = K.Geo(bm)
        self.geo = g
        self.bm = bm
        fi = K.patch_faces(g, patch)
        self.fi = fi
        verts = sorted({v for f in fi for v in g.faces[f]}, key=lambda v: int(g.vid[v]))
        self.vi = np.array(verts, np.int64)
        loc = {v: j for j, v in enumerate(verts)}
        self.loc = loc
        self.faces = [tuple(loc[v] for v in g.faces[f]) for f in fi]
        self.P0 = g.co[self.vi].copy() if len(verts) else np.zeros((0, 3))
        self.fit = g.fit[self.vi].copy() if len(verts) else np.zeros(0, np.int64)
        self.vid = g.vid[self.vi] if len(verts) else np.zeros(0, np.int64)
        inner = set(int(k) for k in patch.inner)
        self.inner = np.array([int(k) in inner for k in self.vid.tolist()], bool)
        n = len(verts)
        self.vfaces: list = [[] for _ in range(n)]
        nb: list = [set() for _ in range(n)]
        for j, f in enumerate(self.faces):
            for a, b in zip(f, f[1:] + f[:1]):
                self.vfaces[a].append(j)
                nb[a].add(b)
                nb[b].add(a)
        self.nbrs = [sorted(s, key=lambda w: int(self.vid[w])) for s in nb]
        self.crease_nb: list = [[] for _ in range(n)]
        for f in fi:
            for e in g.face_edges[f]:
                if g.crease[e]:
                    a, b = (int(x) for x in g.edges[e])
                    if a in loc and b in loc:
                        ja, jb = loc[a], loc[b]
                        if jb not in self.crease_nb[ja]:
                            self.crease_nb[ja].append(jb)
                            self.crease_nb[jb].append(ja)
        self.e = patch.e_loc or K.e_local(g, fi)
        self.tol = g.tol
        self.size = g.size

    def around(self, j: int) -> list:
        """The faces within two rings of point j's own (those that can cover the original its
        faces cover, also after a move of a few edges), kept."""
        if not hasattr(self, "_around"):
            self._around = {}
        out = self._around.get(j)
        if out is None:
            cur = set(self.vfaces[j])
            for _r in range(2):
                cur |= {g for f in list(cur) for v in self.faces[f] for g in self.vfaces[v]}
            out = self._around[j] = sorted(cur)
        return out

    def mini(self, P, faces_idx=None) -> _Mini:
        if faces_idx is None:
            return _Mini(P, self.faces, self.fit)
        return _Mini(P, [self.faces[j] for j in faces_idx], self.fit)

    def normals(self, P) -> np.ndarray:
        """Each point's normal: its faces' (area-weighted) normals summed."""
        m = self.mini(P)
        out = np.zeros((len(P), 3))
        if len(m.faces):
            w = m.normals * m.areas[:, None]
            np.add.at(out, m.lv, w[m.lf])
        ln = np.linalg.norm(out, axis=1, keepdims=True)
        return np.where(ln > 0, out / np.where(ln > 0, ln, 1.0), 0.0)

    def write(self, P) -> int:
        """The points that moved (as float32, what the mesh holds) into the bmesh."""
        self.bm.verts.ensure_lookup_table()
        new32, old32 = P.astype(np.float32), self.P0.astype(np.float32)
        moved = np.flatnonzero(np.any(new32 != old32, axis=1) & self.inner)
        for j in moved.tolist():
            self.bm.verts[int(self.vi[j])].co = P[j].tolist()
        return len(moved)


def _project(loc: _Local, target: K.Target, P: np.ndarray, which: np.ndarray) -> np.ndarray:
    """The points in `which` onto their own original (Target.project: along the normal both
    ways, Step 4's lookup rules); a point with no original within reach stays."""
    out = P.copy()
    idx = np.flatnonzero(which)
    if not len(idx):
        return out
    N = loc.normals(P)[idx]
    # a point whose faces are turned over (its normal against the original's at its nearest
    # point, within reach) looks for its original the way the original faces
    near = target.nearest_many(P[idx], loc.fit[idx], K.REACH * loc.e)
    back = near.found & ((near.no * N).sum(axis=1) < 0.0)
    N[back] *= -1.0
    Q, _n, ok = target.project(P[idx], N, loc.fit[idx], loc.e)
    out[idx[ok]] = Q[ok]
    return out


def _relax(loc: _Local, P: np.ndarray, step: float) -> np.ndarray:
    """One round of the relax along the surface on the inner points: each moves `step` of the
    way to its neighbours' middle, less the part along its normal; a point on one crease line
    (two crease edges) slides along that line only, a crease's end or crossing stays."""
    N = loc.normals(P)
    out = P.copy()
    for j in np.flatnonzero(loc.inner).tolist():
        nb = loc.nbrs[j]
        if not nb:
            continue
        d = P[nb].mean(axis=0) - P[j]
        cn = loc.crease_nb[j]
        if cn:
            if len(cn) != 2:
                continue
            t = P[cn[0]] - P[cn[1]]
            tl = float(np.linalg.norm(t))
            if tl <= 0.0:
                continue
            t /= tl
            d = t * float(d @ t)
        else:
            d = d - N[j] * float(d @ N[j])
        out[j] = P[j] + step * d
    return out


def _measure(loc: _Local, target: K.Target, P: np.ndarray, faces_idx) -> tuple:
    """Of some faces: (distances from samples on them to the original, the original points
    under the samples, how deep they dig into the original at most)."""
    m = loc.mini(P, faces_idx)
    looks = K._face_looks(m, range(len(m.faces)), target)
    outs, under, dig = [], [], 0.0
    for fi in range(len(m.faces)):
        r = looks.get(fi)
        if r is None:
            continue
        co, no, dist, ok = r.near
        for k in range(len(r.pts)):
            if not ok[k]:
                continue
            if float(no[k] @ r.nv) > 0.0:
                dig = max(dig, -float((r.pts[k] - co[k]) @ no[k]))
            if k >= r.k:
                outs.append(float(dist[k]))
                under.append(K._under(r, k - r.k, co[k]))
    return m, outs, under, dig


def _both_ways(loc, target, A, B, faces_idx, j=None) -> tuple:
    """(out A, back A, dig A, out B, back B, dig B) of a point's faces in two states: out from
    samples on them to the original; back from the original points under the samples of both
    states to the patch's surface round them in each (the faces within two rings of point j's,
    or all the patch's: the original a moved face no longer covers is covered by its neighbours,
    or not at all)."""
    _ma, oa, ua, da = _measure(loc, target, A, faces_idx)
    _mb, ob, ub, db = _measure(loc, target, B, faces_idx)
    pts = ua + ub
    near = loc.around(j) if j is not None else list(range(len(loc.faces)))
    idx = range(len(near))
    back_a = K._rms(K._back(loc.mini(A, near), idx, pts))
    back_b = K._rms(K._back(loc.mini(B, near), idx, pts))
    return K._rms(oa), back_a, da, K._rms(ob), back_b, db


def _shape_ok(loc, A, faces_idx, orig: dict) -> bool:
    """The corner and area rules of design 4.5 for a point's faces: worst corner at least
    min(their worst before, ANGLE_FLOOR), flattest at most max(their flattest before, FLAT), no
    face caved in that was not, none under AREA_FLOOR x its area before."""
    m = loc.mini(A, faces_idx)
    s = m.shape()
    o = orig["mini"]
    if "lo" not in orig:
        orig["lo"] = np.minimum.reduceat(o.angles, o.ls)
        orig["hi"] = np.maximum.reduceat(o.angles, o.ls)
    lo = min(float(orig["lo"][faces_idx].min()), 180.0)
    quad = o.lt[faces_idx] == 4
    hi_f = orig["hi"][faces_idx]
    hi = float(hi_f[quad].max()) if quad.any() else 0.0
    caved0 = int(((hi_f > K.REFLEX) & (o.lt[faces_idx] > 3)).sum())
    if (s["worst"] < min(lo, K.ANGLE_FLOOR) and s["worst"] < lo) or (s["flat"] > max(hi, K.FLAT) and s["flat"] > hi) \
            or s["caved"] > caved0:
        return False
    a0 = np.minimum(o.areas[faces_idx], loc.e * loc.e)
    return not bool(np.any((a0 > 0) & (m.areas < K.AREA_FLOOR * a0)))


def _rule_closer(loc, target, A, B, faces_idx, j) -> bool:
    """Snap's rule (the dent work's): the point's faces strictly closer to the original both
    ways (over the float-noise floor), and no deeper into it (than tol, or than before)."""
    oa, ba, da, ob, bb, db = _both_ways(loc, target, A, B, faces_idx, j)
    floor = K.FIT_FLOOR * loc.tol
    return oa <= ob + floor and ba <= bb + floor and oa + ba < ob + bb - floor and da <= max(db, loc.tol)


def _rule_slack(loc, target, A, B, faces_idx, j) -> bool:
    """Smooth's rule (6.1, R7): the point's faces stay within the chord slack of the original
    (FIT_SLACK x e) or no farther than they were, dig no deeper (than tol, or than before), and
    get a better shape: a larger worst corner or a smaller spread of edge lengths."""
    oa, ba, da, ob, bb, db = _both_ways(loc, target, A, B, faces_idx, j)
    slack = K.FIT_SLACK * loc.e
    if oa > max(ob, slack) or ba > max(bb, slack) or da > max(db, loc.tol):
        return False
    sa, sb = loc.mini(A, faces_idx).shape(), loc.mini(B, faces_idx).shape()
    return sa["worst"] > sb["worst"] + 1e-9 or sa["cv"] < sb["cv"] - 1e-12


def _bending(loc: _Local, P0: np.ndarray, P1: np.ndarray) -> set:
    """The moved points whose move bends their faces: it differs from their neighbours' mean move
    by more than density.FIT_CHECK of the local edge (Step 4's fit, _keep_closer: a point that
    moves with its neighbours only carries its faces along)."""
    move = P1 - P0
    out = set()
    for j in np.flatnonzero(loc.inner).tolist():
        if not np.any(move[j]) or not loc.nbrs[j]:
            continue
        rest = move[loc.nbrs[j]].mean(axis=0)
        if float(np.linalg.norm(move[j] - rest)) > density.FIT_CHECK * loc.e:
            out.add(j)
    return out


def _put_back(loc: _Local, target: K.Target, P0: np.ndarray, P1: np.ndarray, rule, only=None) -> tuple:
    """Each moved point judged on its own, in forge_id order, among its neighbours as they are
    by then (design 4.5): kept if its faces keep their shape (_shape_ok) and pass `rule`, else
    put back where it was; when one is put back its moved neighbours are judged again (at most
    JUDGED times each). Returns (points, how many were put back)."""
    cur = P1.copy()
    moved = [j for j in np.flatnonzero(loc.inner).tolist() if np.any(P1[j] != P0[j]) and (only is None or j in only)]
    mset = set(moved)
    orig = {"mini": loc.mini(P0)}
    heap = [(int(loc.vid[j]), j) for j in moved]
    heapq.heapify(heap)
    queued = set(moved)
    judged = np.zeros(len(P0), np.int64)
    while heap:
        _k, j = heapq.heappop(heap)
        queued.discard(j)
        if judged[j] >= JUDGED:
            continue
        judged[j] += 1
        fs = loc.vfaces[j]
        A = cur.copy()
        A[j] = P1[j]
        B = cur.copy()
        B[j] = P0[j]
        keep = _shape_ok(loc, A, fs, orig) and rule(loc, target, A, B, fs, j)
        new = P1[j] if keep else P0[j]
        if np.any(new != cur[j]):
            cur[j] = new
            for w in loc.nbrs[j]:
                if w in mset and w not in queued and judged[w] < JUDGED:
                    heapq.heappush(heap, (int(loc.vid[w]), w))
                    queued.add(w)
    back = sum(1 for j in moved if np.all(cur[j] == P0[j]))
    return cur, back


def _patch_fit(loc, target, P0, P, base) -> tuple:
    """G4 for the patch (design 4.5): (ok, measures) - the both-ways gap at most FIT_GROWTH x
    before's and x Step 4's own result there (the base region), over the float-noise floor."""
    idx = list(range(len(loc.faces)))
    mb, ma = loc.mini(P0), loc.mini(P)
    out_b, ub, _mb = K._out_under(mb, idx, target)
    out_a, ua, _ma = K._out_under(ma, idx, target)
    floor = K.FIT_FLOOR * loc.tol
    fit_b = K._rms(out_b) + K._rms(K._back(mb, idx, ub + ua))
    fit_a = K._rms(out_a) + K._rms(K._back(ma, idx, ua + ub))
    ok = fit_a <= K.FIT_GROWTH * fit_b + floor
    meas = {"fit_before": fit_b, "fit_after": fit_a}
    if base is not None:
        bf = K.base_region(base, ma, idx, loc.e)
        if bf:
            out_0, _u0, _m0 = K._out_under(base, bf, target)
            fit_0 = K._rms(out_0) + K._rms(K._back(base, bf, ua))
            fit_a0 = K._rms(out_a) + K._rms(K._back(ma, idx, ua))
            meas["fit_base"], meas["fit_after_vs_base"] = fit_0, fit_a0
            ok = ok and (fit_a0 <= K.FIT_GROWTH * fit_0 + floor or fit_a <= fit_b + floor)
    return ok, meas


def _bound(loc: _Local, target: K.Target, P0: np.ndarray, P: np.ndarray, base) -> tuple:
    """After the per-point pass, the patch as a whole must pass G4 (against before and against
    Step 4's own result): the kept moves that cost the most fit are put back, the costliest
    first, in growing groups (1, 1, 2, 4, ...), until it does - all of them at worst. Returns
    (points, how many were put back)."""
    ok, _m = _patch_fit(loc, target, P0, P, base)
    if ok:
        return P, 0
    kept = [j for j in np.flatnonzero(loc.inner).tolist() if np.any(P[j] != P0[j])]
    cost = []
    for j in kept:
        B = P.copy()
        B[j] = P0[j]
        oa, ba, _da, ob, bb, _db = _both_ways(loc, target, P, B, loc.vfaces[j], j)
        cost.append(((oa + ba) - (ob + bb), int(loc.vid[j]), j))
    cost.sort(key=lambda c: (-c[0], c[1]))
    cur = P.copy()
    done, size = 0, 1
    while done < len(cost):
        for _c, _k, j in cost[done:done + size]:
            cur[j] = P0[j]
        done = min(len(cost), done + size)
        if _patch_fit(loc, target, P0, cur, base)[0]:
            return cur, done
        size = size if done <= 1 else size * 2
    return P0.copy(), len(cost)


# ----------------------------------------------------------------------------- the tools

class Tool:
    """A tool in fixkit's form: tool(work_bm, patch, target) changes the stamped work copy.
    .topology: it changes faces (all or nothing; new elements sorted by place); .info: what it
    did, for the rows; .goal(): its own G7 (the manual buttons; Auto fix asks 'auto')."""

    name = ""
    topology = False

    def __init__(self, base=None):
        self.base = base
        self.info: dict = {}

    def goal(self) -> K.Goal:
        return K.Goal("auto")


class Snap(Tool):
    """Snap to original (design 6.2)."""

    name = "snap"

    def __call__(self, bm, patch, target):
        loc = _Local(bm, patch)
        P0 = loc.P0
        P = _project(loc, target, P0, loc.inner)
        P = _relax(loc, P, SMOOTH_STEP)
        P = _project(loc, target, P, loc.inner)
        cur, back = _put_back(loc, target, P0, P, _rule_closer, only=_bending(loc, P0, P))
        cur, back2 = _bound(loc, target, P0, cur, self.base)
        self.info.update(moved=loc.write(cur), put_back=back + back2, tried=int(loc.inner.sum()))

    def goal(self) -> K.Goal:
        """The both-ways gap falls by at least 2% (over the float-noise floor), or a dent or a
        bump goes."""
        def check(before, after, m):
            cb, ca = K.counts(before), K.counts(after)
            fewer = ca["dent"] + ca["bump"] < cb["dent"] + cb["bump"]
            closer = m.get("fit_after", 0.0) <= 0.98 * m.get("fit_before", 0.0) - m.get("fit_floor", 0.0)
            return fewer or closer
        return K.Goal("fit", check=check)


class Smooth(Tool):
    """Smooth on surface (design 6.1)."""

    name = "smooth"

    def __call__(self, bm, patch, target):
        loc = _Local(bm, patch)
        P0 = loc.P0
        P = P0.copy()
        for _r in range(SMOOTH_ROUNDS):
            P = _relax(loc, P, SMOOTH_STEP)
            P = _project(loc, target, P, loc.inner)
        cur, back = _put_back(loc, target, P0, P, _rule_slack)
        cur, back2 = _bound(loc, target, P0, cur, self.base)
        s0, s1 = loc.mini(P0).shape(), loc.mini(cur).shape()
        self.info.update(moved=loc.write(cur), put_back=back + back2, tried=int(loc.inner.sum()),
                         worst=(s0["worst"], s1["worst"]), cv=(s0["cv"], s1["cv"]))

    def goal(self) -> K.Goal:
        """A finding resolved and none added, or - none added - a measurable gain in shape
        (_shape_gain: the worst corner never lower). G4 holds: verify."""
        return _smooth_goal(self)


def _shape_gain(info: dict) -> bool:
    """Smooth's own gain (design 6.1, measured): it moved something, the worst corner is not
    lower, and the worst corner rose or the spread of edge lengths (CV) fell by SMOOTH_GAIN of
    itself at least - a relax that trades a corner for evener edges is no gain."""
    w0, w1 = info.get("worst", (0.0, 0.0))
    c0, c1 = info.get("cv", (0.0, 0.0))
    if info.get("moved", 0) <= 0 or w1 < w0 - 1e-9:
        return False
    return w1 >= (1.0 + SMOOTH_GAIN) * w0 or c1 <= (1.0 - SMOOTH_GAIN) * c0


def _smooth_goal(tool) -> K.Goal:
    """G7 for Smooth on surface: Auto's (a finding resolved, none added), or no finding added and
    its own shape gain (_shape_gain)."""
    auto = K.Goal("auto")

    def check(before, after, m):
        if auto.reached(before, after, m):
            return True
        cb, ca = K.counts(before), K.counts(after)
        return all(ca[k] <= cb[k] for k in K.KINDS) and _shape_gain(tool.info)
    return K.Goal("none", check=check)


def _ids(bm):
    return bm.verts.layers.int.get(K.ID_LAYER), bm.faces.layers.int.get(K.ID_LAYER)


def _patch_elems(bm, patch) -> tuple:
    """The patch's faces and points of a work bmesh, in forge_id order."""
    vl, fl = _ids(bm)
    pf = set(int(k) for k in patch.faces)
    pv = set(int(k) for k in patch.verts)
    faces = sorted((f for f in bm.faces if f[fl] in pf), key=lambda f: f[fl])
    verts = sorted((v for v in bm.verts if v[vl] in pv), key=lambda v: v[vl])
    return faces, verts


def _key_edge(e, vl):
    a, b = e.verts[0][vl], e.verts[1][vl]
    return (min(a, b), max(a, b))


class CleanTriangles(Tool):
    """Clean triangles, L2 (design 5): join triangle pairs into quads with crease edges
    protected, turn a diagonal that raises the pair's smaller corner, collapse the shortest
    side of a needle left where both ends are free, drop zero-length edges. All or nothing."""

    name = "clean"
    topology = True

    def __call__(self, bm, patch, target):
        from mathutils.geometry import area_tri  # noqa: F401  (bmesh only here)
        vl, fl = _ids(bm)
        crease = bm.edges.layers.bool.get(K.CREASE_ATTR)
        inner = set(int(k) for k in patch.inner)
        faces, _verts = _patch_elems(bm, patch)
        edges = sorted({e for f in faces for e in f.edges}, key=lambda e: _key_edge(e, vl))
        is_crease = {e: bool(crease is not None and e[crease]) for e in edges}
        tris0 = sum(len(f.verts) - 2 for f in faces)
        stray0 = sum(1 for f in faces if len(f.verts) == 3 and not any(is_crease[e] for e in f.edges))
        # 1 join, crease edges kept as seams while it runs (cmp_seam refuses to join across)
        seams = [(e, e.seam) for e in edges]
        for e in edges:
            if is_crease[e]:
                e.seam = True
        tri = [f for f in faces if len(f.verts) == 3]
        if len(tri) > 1:
            bmesh.ops.join_triangles(bm, faces=tri, cmp_seam=True, cmp_sharp=False, cmp_uvs=False,
                                     cmp_vcols=False, cmp_materials=False,
                                     angle_face_threshold=math.radians(JOIN_ANGLE),
                                     angle_shape_threshold=math.radians(JOIN_ANGLE))
        for e, was in seams:
            if e.is_valid:
                e.seam = was
        joined = tris0 - sum(len(f.verts) - 2 for f in self._faces(bm, patch))
        # 2 turn diagonals of triangle pairs where that raises the smaller corner
        turned = self._rotate(bm, patch, crease)
        # 3 collapse the shortest side of a needle left, both ends free and off any crease
        collapsed = self._collapse(bm, patch, crease, inner)
        # 4 zero-length edges between free points
        e_loc = patch.e_loc
        es = [e for e in sorted({e for f in self._faces(bm, patch) for e in f.edges}, key=lambda e: _key_edge(e, vl))
              if e.verts[0][vl] in inner and e.verts[1][vl] in inner]
        if es:
            bmesh.ops.dissolve_degenerate(bm, edges=es, dist=DEGENERATE * e_loc)
        after = [f for f in self._faces(bm, patch) if f.is_valid]
        stray1 = sum(1 for f in after if len(f.verts) == 3 and not (crease is not None and any(e[crease] for e in f.edges)))
        self.info.update(joined=joined, turned=turned, collapsed=collapsed, stray=(stray0, stray1))

    @staticmethod
    def _faces(bm, patch):
        """The patch's faces now: every face whose id is the patch's or new (0)."""
        _vl, fl = _ids(bm)
        pf = set(int(k) for k in patch.faces)
        return [f for f in bm.faces if f.is_valid and (f[fl] in pf or f[fl] == 0)]

    def _rotate(self, bm, patch, crease) -> int:
        vl, _fl = _ids(bm)

        def smallest(tris):
            out = 180.0
            for a, b, c in tris:
                for p, q, r in ((a, b, c), (b, c, a), (c, a, b)):
                    u, w = q - p, r - p
                    if u.length == 0 or w.length == 0:
                        return 0.0
                    out = min(out, math.degrees(u.angle(w)))
            return out
        turned = 0
        cand = sorted({e for f in self._faces(bm, patch) if len(f.verts) == 3 for e in f.edges},
                      key=lambda e: _key_edge(e, vl))
        mine = set(self._faces(bm, patch))
        for e in cand:
            if not e.is_valid or len(e.link_faces) != 2 or (crease is not None and e[crease]) or e.seam:
                continue
            f1, f2 = e.link_faces
            if len(f1.verts) != 3 or len(f2.verts) != 3 or f1 not in mine or f2 not in mine:
                continue
            a, b = e.verts
            c = next(v for v in f1.verts if v not in (a, b))
            d = next(v for v in f2.verts if v not in (a, b))
            if c == d or bm.edges.get((c, d)) is not None:
                continue
            now = smallest([(a.co, b.co, c.co), (a.co, b.co, d.co)])
            then = smallest([(c.co, d.co, a.co), (c.co, d.co, b.co)])
            # the turned pair must stay on the same side (no fold): the new diagonal crosses the old one
            n1 = (b.co - a.co).cross(c.co - a.co)
            n2 = (d.co - c.co).cross(a.co - c.co)
            n3 = (c.co - d.co).cross(b.co - d.co)
            if n1.length == 0 or n2.dot(n3) <= 0 or then <= now + 1e-6:
                continue
            res = bmesh.utils.edge_rotate(e, False)
            if res is not None:
                turned += 1
                mine = set(self._faces(bm, patch))
        return turned

    def _collapse(self, bm, patch, crease, inner) -> int:
        vl, _fl = _ids(bm)
        done = 0
        while True:
            best = None
            for f in sorted(self._faces(bm, patch), key=lambda f: tuple(sorted(v[vl] for v in f.verts))):
                if len(f.verts) != 3:
                    continue
                ang = min(math.degrees(lp.calc_angle()) for lp in f.loops)
                if ang >= K.NEEDLE:
                    continue
                e = min(f.edges, key=lambda x: (x.calc_length(), _key_edge(x, vl)))
                ends = e.verts
                if not all(v[vl] in inner for v in ends):
                    continue
                if crease is not None and any(x[crease] for v in ends for x in v.link_edges):
                    continue
                best = e
                break
            if best is None or done >= 32:
                return done
            bmesh.ops.collapse(bm, edges=[best], uvs=True)
            done += 1


class Tidy(Tool):
    """Tidy, L0 (design 5): on the patch's own elements only - doubled points welded (onto a
    pinned point where one is pinned), zero-length edges between free points dissolved, of faces
    lying on each other the biggest kept, openings among the patch's edges filled, faces turned
    to agree with the pinned ones round the patch, loose edges and points dropped. Never the
    whole mesh (rescue.tidy works on every point). All or nothing."""

    name = "tidy"
    topology = True

    def __call__(self, bm, patch, target):
        from . import rescue
        vl, fl = _ids(bm)
        inner = set(int(k) for k in patch.inner)
        faces, verts = _patch_elems(bm, patch)
        co = np.array([v.co[:] for v in bm.verts]) if len(bm.verts) else np.zeros((1, 3))
        spot = max(float(np.abs(co).max()) * 3e-6, 1.5e-5 * (float(np.abs(co).max()) or 1.0))
        # (rescue.same_spot_tolerance's measure, as a share of the model's own coordinates)
        keep = [v for v in verts if v[vl] not in inner]
        tm = bmesh.ops.find_doubles(bm, verts=verts, keep_verts=keep, dist=spot)["targetmap"]
        tm = {a: b for a, b in sorted(tm.items(), key=lambda kv: kv[0][vl]) if a[vl] in inner}
        if tm:
            bmesh.ops.weld_verts(bm, targetmap=tm)
        faces = CleanTriangles._faces(bm, patch)
        es = [e for e in sorted({e for f in faces for e in f.edges}, key=lambda e: _key_edge(e, vl))
              if e.verts[0][vl] in inner and e.verts[1][vl] in inner]
        if es:
            bmesh.ops.dissolve_degenerate(bm, edges=es, dist=spot)
        # faces lying on each other, among the patch's: the biggest stays
        faces = CleanTriangles._faces(bm, patch)
        groups: dict = {}
        for f in faces:
            vs = sorted(v[vl] if v[vl] else -1 - v.index for v in f.verts)
            import itertools
            for c in (itertools.combinations(vs, 3) if len(vs) <= 8 else []):
                groups.setdefault(c, []).append(f)
        kill = []
        for g in groups.values():
            g = list(dict.fromkeys(g))
            if len(g) > 1:
                best = max(g, key=lambda f: (len(f.verts), f.calc_area(), -f[fl]))
                kill += [f for f in g if f is not best and f not in kill]
        if kill:
            bmesh.ops.delete(bm, geom=sorted(kill, key=lambda f: f[fl]), context="FACES_ONLY")
        # openings: each whole opening (a loop of open edges) one of the patch's faces lies on,
        # when every point of it is the patch's or on a face next to the patch (an opening that
        # runs on beyond that - the rim of a one-layer sheet - is the part's own and stays open)
        faces = CleanTriangles._faces(bm, patch)
        pv = set(int(k) for k in patch.verts)
        # (... or on a face next to them: a hole the patch's ring reaches round)
        pv |= {w[vl] for f in faces for v in f.verts for g in v.link_faces for w in g.verts}
        seeds_e = [e for e in sorted({e for f in faces for e in f.edges}, key=lambda e: _key_edge(e, vl))
                   if e.is_boundary]
        open_e, seen = [], set()
        for s0 in seeds_e:
            if s0 in seen:
                continue
            comp, stack = [], [s0]
            while stack:
                e = stack.pop()
                if e in seen:
                    continue
                seen.add(e)
                comp.append(e)
                for v in e.verts:
                    stack += [x for x in v.link_edges if x.is_boundary and x not in seen]
            if all(v[vl] in pv or v[vl] == 0 for e in comp for v in e.verts):
                open_e += sorted(comp, key=lambda e: _key_edge(e, vl))
        added = 0
        if open_e:
            res = bmesh.ops.holes_fill(bm, edges=open_e, sides=0)
            made = list(res.get("faces", []))
            ng = [f for f in made if len(f.verts) > 4]
            if ng:
                made = [f for f in made if len(f.verts) <= 4] + \
                    list(bmesh.ops.triangulate(bm, faces=ng, quad_method="BEAUTY", ngon_method="BEAUTY")["faces"])
            added = sum(len(f.verts) - 2 for f in made if f.is_valid)
        self._wind(bm, patch)
        # loose edges and points among the patch's
        wire = [e for e in bm.edges if not e.link_faces and any(v[vl] in inner for v in e.verts)]
        if wire:
            bmesh.ops.delete(bm, geom=sorted(wire, key=lambda e: _key_edge(e, vl)), context="EDGES")
        loose = [v for v in bm.verts if not v.link_faces and (v[vl] in inner or v[vl] == 0)]
        if loose:
            bmesh.ops.delete(bm, geom=sorted(loose, key=lambda v: v[vl]), context="VERTS")
        self.info.update(welded=len(tm), stacked=len(kill), filled=len(open_e), tris_added=added)
        del rescue

    @staticmethod
    def _wind(bm, patch) -> None:
        """Each patch face turned to agree with its neighbours, by a flood from the pinned faces
        round the patch (in id order): across a shared edge, two faces agree when they run along
        it in opposite directions."""
        from collections import deque
        vl, fl = _ids(bm)
        mine = sorted(CleanTriangles._faces(bm, patch),
                      key=lambda f: (f[fl] == 0, f[fl], tuple(sorted(v[vl] for v in f.verts))))
        ms = set(mine)

        def start(f, e):
            for lp in f.loops:
                if lp.edge == e:
                    return lp.vert
            return None
        flip: dict = {}
        queue = deque()
        for f in mine:
            for e in sorted(f.edges, key=lambda x: _key_edge(x, vl)):
                if len(e.link_faces) == 2:
                    g = e.link_faces[0] if e.link_faces[1] == f else e.link_faces[1]
                    if g not in ms:
                        queue.append((f, e, g))
        while queue:
            f, e, g = queue.popleft()
            if f in flip:
                continue
            gs = start(g, e)
            if flip.get(g, False):
                gs = e.other_vert(gs)
            flip[f] = start(f, e) is gs                      # (the same way along it: turned over)
            for e2 in sorted(f.edges, key=lambda x: _key_edge(x, vl)):
                if len(e2.link_faces) == 2:
                    h = e2.link_faces[0] if e2.link_faces[1] == f else e2.link_faces[1]
                    if h in ms and h not in flip:
                        queue.append((h, e2, f))
        turn = [f for f in mine if flip.get(f)]
        if turn:
            bmesh.ops.reverse_faces(bm, faces=turn)


# ----------------------------------------------------------------------------- one island through the gate

class IslandResult:
    """What a tool did on one island: ok (written), rows (one to three plain rows, at most 44
    characters each), the verdicts of the rungs tried, the measures for the log."""

    def __init__(self):
        self.ok = False
        self.rows: list = []
        self.verdicts: list = []
        self.log: dict = {}
        self.where = ""
        self.side = ""
        self.red = False          # thin triangles where full-red paint ends: the advice rows (design 7.4)

    def __repr__(self):
        return f"IslandResult(ok={self.ok}, rows={self.rows})"


def _findings_of(dicts: list) -> list:
    return [K.Finding(d["kind"], d["faces"], d.get("size_mm", 0.0), d.get("severity", 0.0), d.get("words", ""))
            for d in dicts]


def _repatch(geo: K.Geo, face_idx: list, like: K.Patch) -> K.Patch:
    """The patch in a work copy whose ids were stamped again (index + 1): its faces, its border
    (points with a face outside it, pinned), its inner points (the rest, less those with no fit
    record or on a made or kept face)."""
    p = K.Patch()
    fs = set(int(f) for f in face_idx)
    verts = sorted({v for f in fs for v in geo.faces[f]})
    border = [v for v in verts if any(g not in fs for g in geo.vert_faces[v])]
    bset = set(border)
    out_mask = geo.made | geo.keep
    pinned = np.zeros(len(geo.co), bool)
    pinned[geo.fit == density.FIT_NONE] = True
    for f in np.flatnonzero(out_mask):
        pinned[list(geo.faces[f])] = True
    p.faces = sorted(int(geo.fid[f]) for f in fs)
    sel = set(like.selected)
    p.selected = p.faces if not sel else [k for k in p.faces]
    p.verts = [int(geo.vid[v]) for v in verts]
    p.border = [int(geo.vid[v]) for v in border]
    p.pinned = [int(geo.vid[v]) for v in verts if pinned[v] and v not in bset]
    p.inner = [int(geo.vid[v]) for v in verts if v not in bset and not pinned[v]]
    p.loops, p.euler = K._shape(geo, sorted(fs))
    p.share, p.points, p.left_out, p.e_loc = like.share, like.points, like.left_out, like.e_loc
    return p


class _Chain:
    """One island's fix as one transaction: rungs run one after another on the work copy, each
    on the result of the last one the gate accepted, each verified against the state before it
    and against Step 4's own result (the base). The edit mesh is written once, at commit."""

    def __init__(self, ob, patch: K.Patch, target: K.Target, base):
        self.ob = ob
        self.tx = K.Transaction(ob)
        self.target, self.base = target, base
        self.patch0 = patch
        self.patch = patch
        self.before0 = self.tx.before_geo()
        self.geo = self.before0
        self.places = self.tx.places
        self.findings = None
        self.accepted: list = []
        self.face_map = np.asarray(self.before0.fid, np.int64).copy()   # each face: its id in before0 (0: new)

    def step(self, tool: Tool, goal: K.Goal) -> K.Verdict:
        cand = self.tx.work.copy()
        try:
            tool(cand, self.patch, self.target)
        except (RuntimeError, ValueError, IndexError) as ex:
            cand.free()
            v = K.Verdict()
            v.fail("G2", "Left as it was: the repair did not work")
            v.measures["error"] = str(ex)[:120]
            return v
        if tool.info.get("tris_added"):
            # (a tool that closes an opening says how many triangles it laid in it: G6 allows those)
            goal.tris = max(int(goal.tris), int(tool.info["tris_added"]))
        if tool.topology:
            K.sort_new(cand, self.places)
        K.mark_new(cand, self.places)
        after = K.Geo(cand)
        v = K.verify(self.geo, after, self.patch, self.target, base=self.base, goal=goal,
                     findings_before=self.findings)
        if not v.ok:
            cand.free()
            return v
        # accepted: the candidate is the work copy, stamped again (index + 1) for the next rung
        face_idx = np.flatnonzero((after.fid == 0) | np.isin(after.fid, np.asarray(self.patch.faces, np.int64)))
        was = after.was_fid.copy()
        prev = self.face_map
        self.face_map = np.where((was > 0) & (was <= len(prev)), prev[np.clip(was - 1, 0, max(len(prev) - 1, 0))], 0)
        old = self.tx.work
        self.tx.work = cand
        old.free()
        K.stamp_ids(cand)
        self.places = K.id_places(cand)
        self.geo = K.Geo(cand)
        self.patch = _repatch(self.geo, face_idx.tolist(), self.patch0)
        self.findings = _findings_of(v.measures["findings_after"])
        self.accepted.append((tool, v))
        return v

    def commit(self, undo: bool) -> None:
        self.tx.commit(undo=undo)

    def abort(self) -> None:
        self.tx.abort()


def _off(geo_b, faces_b, geo_a, faces_a, target) -> tuple:
    """How far a patch lies off its original before and after, on the same original points: the
    mean of the two ways' root-mean-square gaps (model units)."""
    ob, ub, _m = K._out_under(geo_b, faces_b, target)
    oa, ua, _m = K._out_under(geo_a, faces_a, target)
    b = 0.5 * (K._rms(ob) + K._rms(K._back(geo_b, faces_b, ub + ua)))
    a = 0.5 * (K._rms(oa) + K._rms(K._back(geo_a, faces_a, ua + ub)))
    return b, a


def _changed(chain: _Chain) -> tuple:
    """(faces changed, of them beyond the selection, triangles before, after) of a chain."""
    g0, g1 = chain.before0, chain.geo
    by0 = g0.face_by_id()
    sel = set(int(k) for k in chain.patch0.selected)
    pf1 = K.patch_faces(g1, chain.patch)
    changed = beyond = 0
    for f in pf1:
        k = int(chain.face_map[f]) if f < len(chain.face_map) else 0
        i = by0.get(k) if k else None
        same = i is not None and g0.faces[i] and len(g0.faces[i]) == len(g1.faces[f]) and \
            np.array_equal(g0.co[list(g0.faces[i])].astype(np.float32), g1.co[list(g1.faces[f])].astype(np.float32))
        if not same:
            changed += 1
            beyond += int(k != 0 and k not in sel)
    pf0 = K.patch_faces(g0, chain.patch0)
    return changed, beyond, K._tris(g0, pf0), K._tris(g1, pf1)


def _changed_row(changed: tuple) -> list:
    n, beyond, t0, t1 = changed
    dt = t1 - t0
    tri = f", {dt:+d} triangles" if dt else ""
    blend = f" ({beyond} to blend in)" if beyond else ""
    return K.wrap(f"{n} face{'' if n == 1 else 's'} changed{blend}{tri}")


def _result_rows(res: IslandResult, before: list, after: list, off: tuple, changed: tuple, place: str,
                 crease: dict | None = None) -> None:
    """One to four rows: what was fixed and where (a crease the crease rungs gave an edge line:
    how much of it is followed now, and before); what is still here, right after it, so a fix
    of one finding is never read as the fix of the one left; how far off the original before
    and after; how many faces changed."""
    cb, ca = K.counts(before), K.counts(after)
    gone = [(k, cb[k] - ca[k]) for k in K.KINDS if cb[k] > ca[k]]
    if crease and crease.get("accepted") and crease["followed"][1] > crease["followed"][0] + 1e-9:
        # (a crease the rungs gave an edge line: the headline says how much more of it is followed)
        from . import fixcrease as FC
        f0, f1 = crease["followed"]
        rows = FC.crease_rows(place, f0, f1)
        other = [(k, n) for k, n in gone if k not in CREASE_KINDS]
        if other:
            rows += K.wrap("Also fixed " + ", ".join(_count_words(k, n) for k, n in other[:2]))[:1]
        rows += _left_row(ca)
        rows += K.wrap(f"{_mm(off[1])} mm off the original (was {_mm(off[0])} mm)")
        rows += FC.changed_rows(changed)
        res.rows = rows[:4]
        return
    else:
        what = ", ".join(_count_words(k, n) for k, n in gone[:2]) or "the shape"
        rows = K.wrap(f"{_cap(place)}: fixed {what}" if place else f"Fixed {what}")[:2]
    rows += _left_row(ca)
    rows += K.wrap(f"{_mm(off[1])} mm off the original (was {_mm(off[0])} mm)")
    rows += _changed_row(changed)
    res.rows = rows[:4]


def _left_row(ca: dict) -> list:
    """'Still here: a dent, a crease cut' - what is left, in one row of at most 44 characters."""
    left = [k for k in K.KINDS if ca[k]]
    if not left:
        return []
    words = list(dict.fromkeys(SHORT[k] for k in left))
    row = "Still here: " + words[0]
    for w in words[1:]:
        if len(row) + 2 + len(w) > K.PANEL_WIDTH:
            break
        row += ", " + w
    return [row]


def _stray(geo: K.Geo, faces) -> int:
    """Triangles among the faces that are not on a crease line (carve's and Follow crease's own
    triangles are meant): a quad mesh's leftovers, which clean triangles may join."""
    n = 0
    for f in faces:
        if len(geo.faces[f]) == 3 and not any(geo.crease[e] for e in geo.face_edges[f]):
            n += 1
    return n


def auto_fix(ob, patch: K.Patch, target: K.Target, base=None, place: str = "", undo: bool = True) -> IslandResult:
    """Auto fix on one island (design 5): diagnose, then the ladder L0 tidy (holes, doubled
    faces), L1 snap (dents, bumps), L2 clean triangles (needles, long faces), L3 smooth on
    surface (flat corners, folds, and what L1 and L2 left: a dent Snap's point-by-point put-back
    could not lift, a needle not joined away; and after an accepted L2, to even out the faces it
    joined), each verified on the result of the last accepted rung with design G7: a finding
    resolved and none added (L3 after L2 may also count its own measured gain in shape). It stops
    as soon as nothing is left, but for L3 after L2.
    Nothing found, or no rung accepted: the mesh is not touched (a spot's stray triangles or
    uneven quads alone are not findings: they are the tidy-up pass's, F9)."""
    res = IslandResult()
    res.where = place
    if patch.refused:
        res.rows = list(patch.rows)
        return res
    base = base if base is not None else K.base_geo(ob)
    chain = _Chain(ob, patch, target, base)
    try:
        f0 = K.diagnose(chain.before0, patch, target)
        chain.findings = f0
        fb = K.patch_faces(chain.before0, patch)
        stray0 = _stray(chain.before0, fb)
        sh0 = _Mini(chain.before0.co, [chain.before0.faces[f] for f in fb], chain.before0.fit).shape()
        res.red = bool(K.counts(f0)["painted full red"])
        # the creases the faces cut across under the director's selection (L4a / L4b), wherever
        # the crease runs: the director pointed at the spot (Step 4's plan may leave it out of
        # the face - on a neckless cartoon head it leaves the mouth line out)
        from . import fixcrease as FC
        lines = FC.auto_lines(chain.before0, patch, target, patch.e_loc or K.e_local(chain.before0, fb))
        if not f0 and not lines:
            off = _off(chain.before0, fb, chain.before0, fb, target)[0]
            thin = "no thin triangles" if not K._shape_faults(chain.before0, fb)["needle"] else "thin faces Forge made"
            res.rows = K.wrap(f"Nothing wrong found here ({_mm(off)} mm from the original, {thin})")
            chain.abort()
            return res
        joined = False
        for rung in LADDER:
            c = K.counts(chain.findings)
            if not any(c[k] for k in LADDER[rung]) and not (rung == "smooth" and joined):
                continue
            tool = {"tidy": Tidy, "snap": Snap, "clean": CleanTriangles, "smooth": Smooth}[rung](base)
            # (after clean triangles resolved a finding, L3 evens out the faces it joined: its own
            # measurable gain then counts too - design 5's 'after L2')
            v = chain.step(tool, _smooth_goal(tool) if rung == "smooth" and joined else K.Goal("auto"))
            res.verdicts.append((rung, v.ok, list(v.failed)))
            joined = joined or (rung == "clean" and v.ok)
        crease = FC.auto_rungs(chain, base, lines, res)
        if not chain.accepted:
            chain.abort()
            only_g7 = all(set(failed) <= {"G7"} for _r, _ok, failed in res.verdicts)
            why = ("nothing here Auto fix can repair yet" if not res.verdicts else
                   "no repair took the problem away" if only_g7 else "no repair fixed it without harm")
            res.rows = K.wrap(f"{_cap(place)}: left as it was" if place else "Left as it was") + K.wrap(why)
            if crease.get("tried"):
                # (the crease rungs were tried: say what went wrong and what to try instead)
                res.rows = (res.rows + FC.why_not([(t, f) for t, f in crease["tried"] if f]))[:4]
            res.log = {"findings": [K.counts(f0), K.counts(f0)], "rungs": res.verdicts,
                       "crease": {k: v for k, v in crease.items() if k != "tried"}}
            return res
        fa = K.patch_faces(chain.geo, chain.patch)
        off = _off(chain.before0, fb, chain.geo, fa, target)
        ch = _changed(chain)
        _result_rows(res, f0, chain.findings, off, ch, place, crease)
        stray1 = _stray(chain.geo, fa)
        sh1 = _Mini(chain.geo.co, [chain.geo.faces[f] for f in fa], chain.geo.fit).shape()
        res.log = {"findings": [K.counts(f0), K.counts(chain.findings)], "fit_mm": [1000 * off[0], 1000 * off[1]],
                   "faces_changed": ch[0], "beyond": ch[1], "tris_delta": ch[3] - ch[2], "rungs": res.verdicts,
                   "put_back": sum(t.info.get("put_back", 0) for t, _v in chain.accepted),
                   "patch_faces": [int(k) - 1 for k in patch.faces],
                   "topology": any(t.topology for t, _v in chain.accepted),
                   "stray": [stray0, stray1], "worst": [sh0["worst"], sh1["worst"]],
                   "crease": {k: v for k, v in crease.items() if k != "tried"}}
        chain.commit(undo)
        res.ok = True
        return res
    finally:
        if not chain.tx.done:
            chain.abort()


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _refusal_rows(place: str, v: K.Verdict) -> list:
    """'The head, left: left as it was' and the gate's reason ('it got farther from the
    original'), each at most 44 characters."""
    why = v.rows[0] if v.rows else "Left as it was: nothing got better"
    why = why.split(": ", 1)[1] if ": " in why else why
    return K.wrap(f"{_cap(place)}: left as it was" if place else "Left as it was") + K.wrap(f"({why})")


def run_tool(ob, patch: K.Patch, target: K.Target, tool: str, base=None, place: str = "",
             undo: bool = True) -> IslandResult:
    """A manual tool on one island: 'snap' (Snap to original) or 'smooth' (Smooth on surface),
    through the gate with the tool's own goal; or 'auto'."""
    if tool == "auto":
        return auto_fix(ob, patch, target, base, place, undo)
    res = IslandResult()
    res.where = place
    if patch.refused:
        res.rows = list(patch.rows)
        return res
    base = base if base is not None else K.base_geo(ob)
    t = {"snap": Snap, "smooth": Smooth}[tool](base)
    chain = _Chain(ob, patch, target, base)
    try:
        f0 = K.diagnose(chain.before0, patch, target)
        chain.findings = f0
        v = chain.step(t, t.goal())
        res.verdicts.append((tool, v.ok, list(v.failed)))
        if not v.ok:
            chain.abort()
            res.rows = _refusal_rows(place, v)
            res.log = {"failed": list(v.failed), "measures": {k: v.measures.get(k) for k in ("fit_before", "fit_after")}}
            return res
        fb, fa = K.patch_faces(chain.before0, patch), K.patch_faces(chain.geo, chain.patch)
        off = _off(chain.before0, fb, chain.geo, fa, target)
        ch = _changed(chain)
        word = {"snap": "Snapped to the original", "smooth": "Smoothed on the surface"}[tool]
        head = f"{place[:1].upper() + place[1:]}: " if place else ""
        rows = K.wrap(head + (word[0].lower() + word[1:] if head else word))
        if tool == "smooth":
            w0, w1 = t.info.get("worst", (0, 0))
            rows += K.wrap(f"worst corner {w1:.0f} deg (was {w0:.0f} deg)")
        rows += K.wrap(f"{_mm(off[1])} mm off the original (was {_mm(off[0])} mm)")
        rows += _changed_row(ch)
        res.rows = rows[:4]
        res.log = {"findings": [K.counts(f0), K.counts(chain.findings)], "fit_mm": [1000 * off[0], 1000 * off[1]],
                   "faces_changed": ch[0], "beyond": ch[1], "tris_delta": ch[3] - ch[2],
                   "put_back": t.info.get("put_back", 0), "patch_faces": [int(k) - 1 for k in patch.faces],
                   "topology": False}
        chain.commit(undo)
        res.ok = True
        return res
    finally:
        if not chain.tx.done:
            chain.abort()


# ----------------------------------------------------------------------------- the selection, both sides

def _face_keys(geo: K.Geo, faces) -> list:
    """Each face by its corners' exact places (a key that survives another fix written back)."""
    out = []
    for f in faces:
        P = geo.co[list(geo.faces[f])].astype(np.float32)
        out.append(tuple(sorted(map(bytes, (p.tobytes() for p in P)))))
    return out


def _faces_of_keys(geo: K.Geo, keys: list) -> list:
    want = set(keys)
    out = []
    for f, k in enumerate(_face_keys(geo, range(len(geo.faces)))):
        if k in want:
            out.append(f)
    return out


def twin_seeds(geo: K.Geo, faces, target: K.Target, e: float) -> list | None:
    """The faces on the other side of the mirror plane (x = x0 of the fit target) that mirror
    `faces`: per face, the face whose middle lies nearest the mirror image of its middle, within
    TWIN_REACH x e. None when the body was not mirrored, a face has no twin that near, or the
    twins fall on the selection itself (it touches the middle line)."""
    if not target.mirrored or not len(faces):
        return None
    from mathutils.kdtree import KDTree
    C = geo.centres
    kd = KDTree(len(C))
    for i, c in enumerate(C.tolist()):
        kd.insert(c, i)
    kd.balance()
    mine = set(int(f) for f in faces)
    Q = target.to_low(target.reflect(target.to_high(C[sorted(mine)])))
    out = []
    for q in Q.tolist():
        _co, i, d = kd.find(q)
        if i is None or d > TWIN_REACH * e or int(i) in mine:
            return None
        out.append(int(i))
    return sorted(set(out))


def tool_fix(ob, tool: str, target: K.Target, base=None, words=None, both_sides: bool = False,
             include_kept: bool = False, seeds=None) -> list:
    """The operator's one call: the selection (or seeds: face indices) as patches, each island
    fixed on its own (in order of its lowest face id; one transaction each, one undo copy for
    the whole call), then, with both_sides on a mirrored body, the twin of each island on its
    own transaction and gate. Returns [IslandResult] (.side 'left' / 'right' / '')."""
    bm = K.edit_bmesh(ob)
    own = bm is None
    if own:
        bm = bmesh.new()
        bm.from_mesh(ob.data)
    try:
        geo = K.Geo(bm)
    finally:
        if own:
            bm.free()
    ps = K.patches(geo, include_kept=include_kept, part_word=words.part if words else "the body", seeds=seeds)
    if len(ps) == 1 and ps[0].refused:
        r = IslandResult()
        r.rows = list(ps[0].rows)
        return [r]
    jobs = []
    for p in ps:
        sel = K.patch_faces(geo, p)
        seeds_sel = [f for f in sel if int(geo.fid[f]) in set(p.selected)]
        side = words.side(geo, seeds_sel) if words else ""
        jobs.append((p, _face_keys(geo, seeds_sel), side, p.e_loc))
        if both_sides and target.mirrored:
            tw = twin_seeds(geo, seeds_sel, target, p.e_loc)
            if tw:
                jobs.append((None, _face_keys(geo, tw), words.side(geo, tw) if words else "", p.e_loc))
    out = []
    undo = True
    moved_faces = False
    base = base if base is not None else K.base_geo(ob)
    for p, keys, side, e in jobs:
        if p is None or out:
            # (after a fix written back the ids are new: the island is found again by its faces)
            g = K.Geo(K.edit_bmesh(ob)) if ob.mode == "EDIT" else _geo_of(ob)
            seeds_now = _faces_of_keys(g, keys)
            if not seeds_now:
                continue
            p = K.patches(g, seeds=seeds_now, include_kept=include_kept,
                          part_word=words.part if words else "the body")[0]
            geo_now = g
        else:
            geo_now = geo
        place = words.place(geo_now, K.patch_faces(geo_now, p)) if words else ""
        loc_t = target.local(geo_now.co[K.patch_verts(geo_now, p.verts)], K.CROP * (p.e_loc or e)) \
            if p.verts else target
        r = run_tool(ob, p, loc_t, tool, base=base, place=place, undo=undo)
        r.side = side
        if moved_faces:
            r.log.pop("patch_faces", None)      # (its faces are numbered after an earlier fix made new ones)
        moved_faces = moved_faces or bool(r.ok and r.log.get("topology"))
        undo = undo and not r.ok
        out.append(r)
    return out


def _geo_of(ob) -> K.Geo:
    bm = K.edit_bmesh(ob)
    if bm is not None:
        return K.Geo(bm)
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    try:
        return K.Geo(bm)
    finally:
        bm.free()


# ----------------------------------------------------------------------------- place words

class Words:
    """The place words Forge has for a spot on a part's new mesh (design 5, item 4):
      - a face kit mark the spot is on ('the left mouth corner'): the low's or the original's
        object property forge_face_marks, [{"name", "co"}] in the low's space (written by the
        face kit, Step 4b; nothing else in Forge knows where a mouth is);
      - a cut-off part by its name ('the tail'), 'the tail root' where the spot reaches the body
        or the weld band (fit sources 1 or 2 next to the part's 3 + k);
      - on the body, the region of density.region_labels from the joint guess (head, body, arms,
        hands, legs, feet: one arm, one hand ... with its side), when the guess finds the limbs
        (at least three regions); else the part's own name;
      - a side ('left' = +X, the character's own left) when the spot lies off the mirror plane
        (x0 of the fit target) by more than SIDE_SHARE of the part's size or two local edges.
    Built once per part and read many times (no mesh is written here)."""

    REGION_ONE = {"arms": "arm", "hands": "hand", "legs": "leg", "feet": "foot"}

    def __init__(self, ob, part_names: dict | None = None, marks=None, x0: float | None = None,
                 body: bool | None = None):
        self.part = f"the {str(ob.get('forge_part') or ob.name).replace('_', ' ').lower()}"
        self.names = {int(k): str(v) for k, v in (part_names or {}).items()}
        self.marks = list(marks if marks is not None else (_json_prop(ob, "forge_face_marks") or []))
        self.x0 = x0
        g = _geo_of(ob)
        self.size = g.size
        is_body = body if body is not None else str(ob.get("forge_kind") or ob.get("forge_part") or "").lower() in (
            "body",)
        self.labels = None
        if is_body and len(g.co) > 50:
            try:
                from . import joints
                lab = density.region_labels(g.co, joints.estimate_points(g.co))
                if len(np.unique(lab)) >= 3:
                    self.labels = lab
            except Exception:                              # noqa: BLE001 - no words, never no fix
                self.labels = None
        self.part_is_body = is_body

    def side(self, geo: K.Geo, faces) -> str:
        if self.x0 is None or not len(faces):
            return ""
        c = geo.centres[list(faces)].mean(axis=0)
        e = K.e_local(geo, list(faces))
        off = float(c[0]) - float(self.x0)
        if abs(off) <= max(SIDE_SHARE * self.size, 2.0 * e):
            return ""
        return "left" if off > 0 else "right"

    def place(self, geo: K.Geo, faces) -> str:
        faces = [int(f) for f in faces]
        if not faces:
            return self.part
        side = self.side(geo, faces)
        c = geo.centres[faces].mean(axis=0)
        e = K.e_local(geo, faces)
        for m in self.marks:
            try:
                if float(np.linalg.norm(np.asarray(m["co"], np.float64) - c)) <= 2.0 * e:
                    return str(m["name"])
            except (KeyError, TypeError, ValueError):
                continue
        verts = sorted({v for f in faces for v in geo.faces[f]})
        fit = geo.fit[verts]
        parts = sorted({int(x) - density.FIT_PART for x in fit.tolist() if x >= density.FIT_PART})
        if parts:
            k = max(parts, key=lambda p: (int((fit == density.FIT_PART + p).sum()), -p))
            name = self.names.get(k) or "cut-off part"
            root = bool(np.isin(fit, (density.FIT_MIRRORED, density.FIT_WHOLE)).any())
            word = f"the {name}{' root' if root else ''}"
            return f"{word}, {side}" if side and name not in ("left", "right") and side not in name else word
        if self.labels is not None and len(self.labels) == len(geo.co):
            lab = self.labels[verts]
            r = int(np.bincount(lab, minlength=len(density.REGION_NAMES)).argmax())
            word = density.REGION_NAMES[r]
            if word in self.REGION_ONE:
                return f"the {side} {self.REGION_ONE[word]}" if side else f"the {word}"
            return f"the {word}, {side}" if side else f"the {word}"
        return f"{self.part}, {side}" if side else self.part


def _json_prop(ob, key):
    import json
    v = ob.get(key)
    if v is None:
        return None
    try:
        return json.loads(v) if isinstance(v, str) else v.to_list() if hasattr(v, "to_list") else list(v)
    except (ValueError, TypeError):
        return None


# ----------------------------------------------------------------------------- Find problems

class Spot:
    """One spot Find problems lists: faces (indices of the mesh it was read from), ids, the
    findings on it by kind, its score (what shows: the worst severity times the spot's area in
    local quads), where (place words), rows."""

    __slots__ = ("counts", "faces", "ids", "score", "severity", "where", "words", "worst")

    def as_dict(self) -> dict:
        return {"faces": list(self.faces), "counts": dict(self.counts), "score": round(self.score, 4),
                "where": self.where, "words": self.words}


class Report:
    def __init__(self):
        self.spots: list = []
        self.rows: list = []
        self.crease = None
        self.seconds = 0.0
        self.faces = 0
        self.fingerprint = ""
        self.red = False

    def as_dict(self) -> dict:
        return {"spots": [s.as_dict() for s in self.spots], "rows": list(self.rows), "faces": self.faces,
                "seconds": round(self.seconds, 2), "fingerprint": self.fingerprint, "red": self.red}


def _morton(q: np.ndarray) -> np.ndarray:
    """Each cell's place along a Z-order curve (its three cell numbers' bits interleaved): cells
    next on the curve are next to each other in space."""
    out = np.zeros(len(q), np.int64)
    for bit in range(11):
        for axis in range(3):
            out |= ((q[:, axis] >> bit) & 1) << (3 * bit + axis)
    return out


def _blocks(geo: K.Geo, faces: list, size: int) -> list:
    """The faces in blocks of about `size` neighbours: a grid on the part's box, made fine
    enough that no cell holds more than a quarter of `size` faces, its cells taken along a
    Z-order curve and gathered until a block has `size` faces. Each block is one compact piece
    of surface, so its lookups stay local, and about the same work (a block is the work done
    between two yields: a surface fills few of a box's cells, so a grid of n / size cells in all
    would leave blocks of hundreds of faces on a dense mesh)."""
    if not faces:
        return []
    C = geo.centres[faces]
    lo, hi = C.min(axis=0), C.max(axis=0)
    span = np.maximum(hi - lo, 1e-30)
    side = 1
    while True:
        q = np.minimum(((C - lo) / span * side).astype(np.int64), side - 1)
        key = _morton(q)
        if side >= 1024 or np.unique(key, return_counts=True)[1].max() <= max(1, size // 4):
            break
        side *= 2
    fa = np.asarray(faces, np.int64)
    order = np.lexsort((fa, key))
    _cells, counts = np.unique(key[order], return_counts=True)
    # (cells gathered along the curve until a block has `size` faces: a loop over cells, not faces)
    cuts, n = [], 0
    for c in counts.tolist():
        if n >= size:
            cuts.append(n)
            n = 0
        n += c
    ends = np.cumsum(cuts)
    return [np.sort(part).tolist() for part in np.split(fa[order], ends) if len(part)]


def find_problems(ob, target: K.Target, words: Words | None = None, chunk: float = CHUNK_SECONDS,
                  top: int = TOP):
    """Find problems over the whole part (design 7), as a generator: it yields its progress (0 to
    1) after about `chunk` seconds of work at a time and returns a Report (StopIteration.value).
    It reads the mesh once at the start and changes nothing, so stopping it leaves nothing to
    undo. Made and kept faces are skipped; carve's and Follow crease's own thin triangles are
    not counted (diagnose). The part is judged in compact blocks, each with one ring round it
    as context (a finding on a block's edge is seen whole); the crease points of all blocks are
    put together, and the crease runs cut across are found over the whole part. Spots: the
    findings' faces in islands (sharing a corner), ranked by what shows - the worst severity
    times the spot's area in local quads (a large dent before a single thin face), ties by the
    number of findings, then the lowest id - the top `top` listed, the worst spot of each kind
    among them (_each_kind_shown). The work yields between blocks, and inside a block between
    its crease points and every GAP_FACES faces of its dent test."""
    t_start = time.process_time()
    rep = Report()
    bm = K.edit_bmesh(ob)
    own = bm is None
    if own:
        bm = bmesh.new()
        bm.from_mesh(ob.data)
    try:
        geo = K.Geo(bm)
    finally:
        if own:
            bm.free()
    yield 0.0
    tick = time.process_time()
    # (the fingerprint of what was read, from the read itself: bm_hash's layout, no second read)
    rep.fingerprint = density.hash_arrays(geo.co, geo.edges, geo.lt, geo.lv)
    rep.faces = len(geo.faces)
    fit_none = geo.fit == density.FIT_NONE
    bad = np.maximum.reduceat(fit_none[geo.lv].astype(np.int8), geo.ls) > 0 if len(geo.ls) else np.zeros(0, bool)
    judged = np.flatnonzero(~geo.made & ~geo.keep & ~bad).tolist()

    def due():
        return time.process_time() - tick >= chunk
    yield 0.02
    tick = time.process_time()
    for src in sorted({K.face_source(geo, f) for f in judged[:: max(1, len(judged) // 500)]} | {density.FIT_WHOLE}):
        target.tree_for(src)
        if due():
            yield 0.05
            tick = time.process_time()
    blocks = _blocks(geo, judged, BLOCK_FACES)
    if due():
        yield 0.07
        tick = time.process_time()
    jset = set(judged)
    by_id = geo.face_by_id()
    if due():
        yield 0.09
        tick = time.process_time()
    flags: dict = {k: {} for k in K.KINDS}
    crease_pts: dict = {}
    keys_cp = ("co", "no", "dir", "edge", "face", "surf")
    local = set(K.KINDS) - {"crease cut across", "bend in the wrong place", "pole on a crease"}
    for b, block in enumerate(blocks):
        ctx = sorted(set(block) | ({g for g in geo.face_ring(block, 1) if g in jset}))
        e_b = K.e_local(geo, block)
        cp = K._patch_creases(geo, ctx, target, e_b)
        bset = set(block)
        for i in range(len(cp["co"])):
            if int(cp["face"][i]) in bset:
                key = tuple(int(x) for x in cp["edge"][i])
                if key not in crease_pts:
                    crease_pts[key] = ({k: cp[k][i] for k in keys_cp}, e_b)
        if due():
            yield 0.1 + 0.7 * (b + 0.3) / max(1, len(blocks))
            tick = time.process_time()
        gaps = {}
        for i in range(0, len(block), GAP_FACES):
            # (the dent test looks up every sample of a face three ways: the block's faces a few
            # at a time, a yield between them when due)
            gaps.update(K.face_gaps(geo, block[i:i + GAP_FACES], target))
            if due():
                yield 0.1 + 0.7 * (b + 0.3 + 0.4 * (i + GAP_FACES) / len(block)) / max(1, len(blocks))
                tick = time.process_time()
        found = K.diagnose(geo, None, target, kinds=local, faces=ctx, e=e_b, crease=cp, gaps=gaps)
        for fd in found:
            for k in fd.faces:
                fi = by_id.get(int(k))
                if fi is not None and fi in bset:
                    prev = flags[fd.kind].get(fi)
                    if prev is None or fd.severity > prev[1]:
                        flags[fd.kind][fi] = (fd.size_mm, fd.severity, fd.extra)
        if due():
            yield 0.1 + 0.7 * (b + 1) / max(1, len(blocks))
            tick = time.process_time()
    # the crease runs over the whole part (each block's points, put together)
    items = sorted(crease_pts.items())
    cp = {k: np.array([it[1][0][k] for it in items]) for k in keys_cp}
    for k, shape in (("co", (-1, 3)), ("no", (-1, 3)), ("dir", (-1, 3)), ("edge", (-1, 2))):
        cp[k] = np.asarray(cp[k], np.int64 if k == "edge" else np.float64).reshape(shape)
    cp["face"] = np.asarray(cp["face"], np.int64)
    cp["surf"] = np.asarray(cp["surf"], np.float64)
    rep.crease = cp
    yield 0.85
    tick = time.process_time()
    if len(cp["co"]):
        e_pt = np.array([it[1][1] for it in items], np.float64)
        lines = K._crease_lines(geo, judged, cp, geo.tol, e_pt)
        yield 0.88
        tick = time.process_time()
        by_id = geo.face_by_id()
        owner = cp["face"]
        for b, block in enumerate(blocks):
            ctx = sorted(set(block) | ({g for g in geo.face_ring(block, 1) if g in jset}))
            sel = np.isin(owner, np.asarray(ctx, np.int64))
            if not sel.any():
                continue
            sub = {k: v[sel] for k, v in cp.items()}
            lsub = {"line": lines["line"][sel], "off": lines["off"][sel], "cut": lines["cut"][sel],
                    "dist": lines["dist"][sel], "chains": []}
            e_b = K.e_local(geo, block)
            found = K._wrong_bends(geo, ctx, target, sub, e_b, lsub) + \
                K._crease_poles(geo, ctx, sub, e_b, set(ctx), None, lsub)
            bset = set(block)
            for fd in found:
                for k in fd.faces:
                    fi = by_id.get(int(k))
                    if fi is not None and fi in bset:
                        prev = flags[fd.kind].get(fi)
                        if prev is None or fd.severity > prev[1]:
                            flags[fd.kind][fi] = (fd.size_mm, fd.severity, fd.extra)
            if due():
                yield 0.88 + 0.08 * (b + 1) / max(1, len(blocks))
                tick = time.process_time()
        for fd in K._cut_across(geo, judged, target, cp, geo.tol, e_pt, lines):
            for k in fd.faces:
                fi = by_id.get(int(k))
                if fi is not None:
                    flags["crease cut across"][fi] = (fd.size_mm, fd.severity, fd.extra)
    yield 0.97
    rep.spots, rep.red = _rank(geo, flags, words)
    rep.spots = _each_kind_shown(rep.spots, top)
    rep.rows = _report_rows(rep, top)
    rep.seconds = time.process_time() - t_start
    return rep


SEVERITY_CAP = 50.0      # a spot's severity, in tol, at most this (a degenerate face is not infinitely worse)
SCORE_DIGITS = 3         # spots are ranked by their scores to this many significant digits (then by findings, id):
                         # a sliver's side lengths carry 1e-5 of float noise, which turns with the scale


def _visible(kind: str, sev: float, e: float, tol: float) -> float:
    """How far off the eye sees a finding, in tol: a dent, a bump or a crease cut across by how
    far the faces lie off the original (their own severities); a fold turns faces over, as
    visible as a dent half a local edge deep; the shape faults (thin faces, flat corners, jumps
    in quad size, bends, poles) a tol each, a little more the worse they are (their ratio past
    the limit, up to 4)."""
    if kind in ("dent", "bump", "crease cut across"):
        v = sev
    elif kind == "fold":
        v = 0.5 * e / tol
    elif kind == "defect":
        v = SEVERITY_CAP
    else:
        v = min(max(sev, 1.0), 4.0)
    return float(min(max(v, 0.0), SEVERITY_CAP))


def _rank(geo: K.Geo, flags: dict, words: Words | None) -> tuple:
    """Spots: each kind's flagged faces in islands (sharing a corner), and the islands of
    different kinds that share a face put together (a fold with its flat corner is one spot; two
    findings that only touch are two). Ranked by what shows: holes and doubled faces first (they
    stop the later steps), then the worst finding's visible size in tol (_visible) times the
    spot's area in local quads, ties by the number of findings, then the lowest id."""
    red = bool(flags.get("painted full red"))
    groups = []                                    # (kind, faces)
    for k in K.KINDS:
        if flags[k]:
            for isl in K._islands(geo, list(flags[k])):
                groups.append((k, isl))
    if not groups:
        return [], red
    parent = list(range(len(groups)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    owner: dict = {}
    for gi, (_k, isl) in enumerate(groups):
        for f in isl:
            if f in owner:
                a, b = find(owner[f]), find(gi)
                if a != b:
                    parent[max(a, b)] = min(a, b)
            else:
                owner[f] = gi
    merged: dict = {}
    for gi in range(len(groups)):
        merged.setdefault(find(gi), []).append(gi)
    sides = np.maximum.reduceat(geo.sides, geo.ls) if len(geo.ls) else np.zeros(0)
    spots = []
    for members in merged.values():
        sp = Spot()
        faces = sorted({f for gi in members for f in groups[gi][1]})
        sp.faces = faces
        sp.ids = [int(geo.fid[f]) for f in faces]
        e = float(np.median(sides[faces])) or 1e-30
        sp.counts, worst, hole = {}, 0.0, False
        sp.severity = {}
        for gi in members:
            k, isl = groups[gi]
            sp.counts[k] = sp.counts.get(k, 0) + 1
            sev = max(flags[k][f][1] for f in isl)
            sp.severity[k] = max(sp.severity.get(k, 0.0), sev)
            worst = max(worst, _visible(k, sev, e, geo.tol))
            hole = hole or k == "defect"
        sp.counts = {k: sp.counts[k] for k in K.KINDS if k in sp.counts}
        area = float(geo.areas[faces].sum()) / (e * e)
        sp.worst = worst
        sp.score = (2.0 if hole else 1.0) * max(worst, 1.0) * max(area, 1.0)
        sp.where = words.place(geo, faces) if words else ""
        sp.words = ", ".join(_count_words(k, n) for k, n in sp.counts.items())
        spots.append((not hole, sp))
    # (scores that agree to SCORE_DIGITS significant digits - 0.1%: the same size to the eye -
    # are a tie, broken by what does not turn with the model's scale)
    spots.sort(key=lambda hs: (hs[0], -float(f"{hs[1].score:.{SCORE_DIGITS}g}"), -sum(hs[1].counts.values()),
                               min(hs[1].ids)))
    return [sp for _h, sp in spots], red


def _each_kind_shown(spots: list, top: int) -> list:
    """The ranked spots, but the worst finding of each kind the part has (its own severity: the
    thinnest needle, the flattest corner, the largest jump) is in a spot among the `top` shown:
    a thin face or a flat corner is no deeper than a tol, so by size alone a part with many
    dents would never show its worst needle. Those spots and the best of the rest make up the
    top, in rank order; the rest follow in rank order. Ties go to the higher-ranked spot."""
    best: dict = {}
    for i, sp in enumerate(spots):
        for k, v in (getattr(sp, "severity", None) or {}).items():
            if k not in best or float(f"{v:.{SCORE_DIGITS}g}") > best[k][0]:
                best[k] = (float(f"{v:.{SCORE_DIGITS}g}"), i)
    keep = set(sorted({i for _v, i in best.values()})[:top])
    for i in range(len(spots)):
        if len(keep) >= top:
            break
        keep.add(i)
    return [spots[i] for i in sorted(keep)] + [spots[i] for i in range(len(spots)) if i not in keep]


def _report_rows(rep: Report, top: int) -> list:
    """At most four rows (plus the painted-red advice): how many spots, then per place what is
    there (in short words, the most first), worst places first."""
    n = len(rep.spots)
    if not n:
        return ["Nothing found that needs a fix."]
    rows = [f"{n} spot{'s' if n != 1 else ''} found, worst first ({min(n, top)} shown):"]
    by_place: dict = {}
    order = []
    for sp in rep.spots[:top]:
        w = sp.where or "the new mesh"
        if w not in by_place:
            by_place[w] = {}
            order.append(w)
        for k, c in sp.counts.items():
            by_place[w][k] = by_place[w].get(k, 0) + c
    for w in order[:3]:
        bits = sorted(by_place[w].items(), key=lambda kv: (-kv[1], K.KINDS.index(kv[0])))
        row = f"{w}:"
        for k, c in bits:
            word = _count_words(k, c)
            if len(row) + 2 + len(word) > K.PANEL_WIDTH:
                break
            row += (" " if row.endswith(":") else ", ") + word
        rows.append(row if not row.endswith(":") else (f"{w}: " + SHORT[bits[0][0]])[:K.PANEL_WIDTH])
    if rep.red:
        rows += list(K.RED_ADVICE)
    return [r[:K.PANEL_WIDTH] for r in rows]


def spot_rows(spot: Spot, i: int, n: int) -> list:
    """The rows for the spot Next / Previous is on."""
    head = f"{i + 1} of {n}: {spot.where}" if spot.where else f"{i + 1} of {n}"
    return K.wrap(head)[:1] + K.wrap(spot.words)[:2]
