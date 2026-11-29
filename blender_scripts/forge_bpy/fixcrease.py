"""Follow crease: an edge line of the new mesh along a sharp crease of the original (design
docs/plan/DESIGN_fix_tools.md 6.3, and Auto fix's rungs L4a / L4b in 5; package F4).

The director's notch at the bull's mouth corner: where the upper lip's overhang turns, the new
mesh's quads are larger than the crease's turn, so they run across it and draw the corner with a
few flat facets in steps. Along the straight part an edge line follows the crease; at the corner
none can. This module gives the corner its edge line:

  - trace(target, a, b, e, src): the crease between two clicks, found on the original (never on
    the plan: Follow crease works wherever the director points). A shortest path over the
    original's edges inside the ellipse whose foci are the clicks (sum of distances at most the
    click distance + TRACE_REACH x e), each edge costing its length x (1 + FLAT_COST x (1 - its
    sharpness)), sharpness = its dihedral against the ellipse's SHARP_PCT percentile; each click
    first snaps to the sharpest point of the original within SNAP x e. The path is smoothed (two
    3-point averages) and resampled every SAMPLE x e. A sample counts as crease where the
    original's normal turns SHARP degrees or more across it (fixkit's sharp crease, 4.3) and its
    profile across dips or rises more than DEPTH x tol against the chord. A second line (the
    first line's edges costing OTHER_COST x) is offered when it is at least OTHER_SHARP as sharp
    and lies more than OTHER_AWAY x e away. Mirrored bodies: a click on the mirrored side is
    traced on the kept side and the line reflected back, as Step 4 fitted it.
  - Slide (L4a, move-only): the new mesh's edge path nearest the line (a shortest path, cost =
    length + PATH_DIST x the distance to the line, within PATH_REACH x e of it); each of its
    points onto the line and back onto its own original, then two rings of neighbours relaxed
    along the surface; each move judged on its own (fixtools._put_back: worst corner, flattest
    corner (FLAT), area; its faces no farther from the original than the chord slack, no deeper
    dig), then the patch bound (G4). No triangles. Its edges on the line are marked forge_crease.
  - Cut (L4b, topology): where the crease turns more than the faces can follow (the chord rule:
    straight edges follow a turn of radius rho within tol only if no longer than
    sqrt(8 rho tol)), the faces the line crosses are made denser (one level, at most two:
    subdivide, n-gons and straight corners triangulated), the new points put on the original
    and relaxed; then the slide; then each edge the line crosses is split where it crosses (an
    end within CUT_END of the crossing is slid onto the line instead) and each face holding two
    consecutive crease points is split between them with one straight edge - carve's own cut
    (density.cut_between), never through extra points inside a face (R5: corners of 0.0 deg);
    then clean triangles (crease edges protected) and one more relax. All or nothing.
  - follow(ob, target, line, ...): the manual tool through the gate, slide first, cut if the goal
    is not met (G7: the share of the line's crease points within tol of an edge reaches
    FOLLOWED or rises by FOLLOWED_GAIN, and no new bend in the wrong place along it).
  - auto_line(geo, faces, target, e): the line for Auto fix's L4a / L4b: the crease run of a
    'crease cut across' finding, extended along its crease to where it leaves the patch, traced.

Principles: sizes are ratios of the local edge (e) or tol, angles in degrees; the original is
walked in vertex-id order and the new mesh in index order after fixkit.sort_new, ties broken by
id, so the same clicks give the same line and the same mesh at x0.01, x1 and x100 and under any
PYTHONHASHSEED.
"""

from __future__ import annotations

import heapq
import math

import bmesh
import numpy as np

from . import density
from . import fixkit as K
from . import fixtools as T

# ----------------------------------------------------------------------------- measures (ratios, degrees)

TRACE_REACH = 2.0      # x e: the trace's ellipse: sum of distances to the two clicks at most |ab| + this x e
FLAT_COST = 9.0        # an edge of the original with no bend costs (1 + this) x its length; a sharp one 1 x
SHARP_PCT = 99.0       # an edge this sharp (this percentile of the ellipse's dihedrals) or more counts as fully sharp
SNAP = 0.5             # x e: a click snaps to the sharpest point of the original within this
SAMPLE = 0.25          # x e: the line is resampled every this
END_DROP = 0.5         # x e: a traced end lying farther than this from the next smoothed point is dropped
OTHER_COST = 10.0      # the second line: the first line's edges cost this many times more
OTHER_SHARP = 0.7      # ... offered when at least this sharp as the first
OTHER_AWAY = 1.0       # ... and more than this x e away from it on average
DEPTH = 0.25           # x tol: a sample counts where the original's profile across it (+- e/2) dips or rises this much
PROFILE = 0.5          # x e: the half width of that profile
PATH_DIST = 4.0        # the slide's edge path: cost = length + this x the distance to the line
PATH_REACH = 2.5       # x e: ... over edges whose ends lie within this of the line
RING_ROUNDS = 3        # rounds of the relax on the two rings round the slid path (and after the cut)
CUT_END = 0.15         # a crossing within this share of an edge's end: that end is slid onto the line instead
DENSER_LEVELS = 2      # the faces the line crosses are made denser at most this many times
STRAIGHT = 170.0       # deg: a corner this straight (a split edge's middle) is triangulated after the subdivide
FOLLOWED = 0.8         # G7: the line's crease points within tol of an edge reach this share ...
FOLLOWED_GAIN = 0.25   # ... or rise by this much
MIN_POINTS = 3         # a line with fewer crease points than this is no crease


# ----------------------------------------------------------------------------- the line

class Line:
    """A traced crease, low space: pts (n, 3) every SAMPLE x e along it; crease (n,) the samples
    that count as crease (sharp and deep enough); sharp: the path's mean sharpness (0-1); src: the
    fit source it was traced on; e: the local edge it was traced at; rho (n,): the turn radius at
    each sample (inf on a straight part)."""

    __slots__ = ("crease", "e", "length", "pts", "rho", "sharp", "src")

    def __init__(self, pts, crease, sharp, src, e):
        self.pts = np.asarray(pts, np.float64).reshape(-1, 3)
        self.crease = np.asarray(crease, bool)
        self.sharp = float(sharp)
        self.src = int(src)
        self.e = float(e)
        seg = np.linalg.norm(np.diff(self.pts, axis=0), axis=1)
        self.length = float(seg.sum())
        self.rho = _turn_radius(self.pts, e)

    @property
    def points(self) -> np.ndarray:
        """The samples that count as crease."""
        return self.pts[self.crease]

    def reflected(self, target: K.Target) -> Line:
        """The same line on the other side of the mirror plane (Both sides)."""
        P = target.to_low(target.reflect(target.to_high(self.pts)))
        return Line(P, self.crease.copy(), self.sharp, self.src, self.e)

    def as_dict(self) -> dict:
        return {"pts": np.round(self.pts, 9).tolist(), "crease": self.crease.astype(int).tolist(),
                "sharp": round(self.sharp, 4), "src": self.src, "e": self.e}

    @classmethod
    def from_dict(cls, d: dict) -> Line:
        return cls(np.asarray(d["pts"], np.float64), np.asarray(d["crease"], bool), d["sharp"], d["src"], d["e"])


def _turn_radius(P: np.ndarray, e: float) -> np.ndarray:
    """Per sample: the radius of the line's turn there, over a window of about one e (the angle
    between the chords to the samples half an e before and after): inf where it runs straight."""
    n = len(P)
    out = np.full(n, np.inf)
    if n < 3:
        return out
    seg = np.linalg.norm(np.diff(P, axis=0), axis=1)
    step = float(np.median(seg)) or e * SAMPLE
    k = max(1, int(round(0.5 * e / step)))
    for i in range(n):
        a, b = max(0, i - k), min(n - 1, i + k)
        if a == i or b == i:
            continue
        u, w = P[i] - P[a], P[b] - P[i]
        lu, lw = float(np.linalg.norm(u)), float(np.linalg.norm(w))
        if lu <= 0 or lw <= 0:
            continue
        ang = math.acos(float(np.clip(u @ w / (lu * lw), -1.0, 1.0)))
        if ang > 1e-9:
            out[i] = 0.5 * (lu + lw) / ang
    return out


def chord_limit(rho, tol: float):
    """The longest straight edge that follows a turn of radius rho within tol (the chord rule)."""
    return np.sqrt(8.0 * np.asarray(rho, np.float64) * tol)


# ----------------------------------------------------------------------------- the trace on the original

class _Graph:
    """The original's edges inside the trace's ellipse (high space): vertex ids (sorted), edges as
    local index pairs, their lengths and dihedrals (deg; 0 where an edge has not two faces)."""

    def __init__(self, src: K._Source, key, A: np.ndarray, B: np.ndarray, reach: float):
        self.ok = False
        blo, bhi = src.poly_boxes()
        c, r = 0.5 * (A + B), 0.5 * reach
        m = np.all((bhi >= c - r) & (blo <= c + r), axis=1) & src.poly_mask(key)
        polys = np.flatnonzero(m)
        if not len(polys):
            return
        loops, F, nxt = src.poly_loops(polys)
        a, b = src.lv[loops], src.lv[nxt]
        lo, hi = np.minimum(a, b), np.maximum(a, b)
        order = np.lexsort((F, hi, lo))
        lo, hi, F = lo[order], hi[order], F[order]
        first = np.ones(len(lo), bool)
        first[1:] = (lo[1:] != lo[:-1]) | (hi[1:] != hi[:-1])
        start = np.flatnonzero(first)
        cnt = np.diff(np.append(start, len(lo)))
        E = np.column_stack([lo[start], hi[start]])
        dih = np.zeros(len(E))
        two = np.flatnonzero(cnt == 2)
        if len(two):
            PN = src.poly_normals()
            fa, fb = F[start[two]], F[start[two] + 1]
            dih[two] = np.degrees(np.arccos(np.clip((PN[fa] * PN[fb]).sum(axis=1), -1.0, 1.0)))
        V = np.unique(E)
        P = src.co[V]
        inside = np.linalg.norm(P - A, axis=1) + np.linalg.norm(P - B, axis=1) <= reach
        li = np.searchsorted(V, E)
        keep = inside[li[:, 0]] & inside[li[:, 1]]
        E, dih, li = E[keep], dih[keep], li[keep]
        if not len(E):
            return
        used = np.unique(li)
        remap = np.full(len(V), -1, np.int64)
        remap[used] = np.arange(len(used))
        self.ids = V[used]
        self.co = src.co[self.ids]
        self.edges = remap[li]
        self.dih = dih
        self.length = np.linalg.norm(self.co[self.edges[:, 0]] - self.co[self.edges[:, 1]], axis=1)
        sharp = dih[dih > 0]
        self.d_full = float(np.percentile(sharp, SHARP_PCT)) if len(sharp) else 0.0
        # each vertex's sharpness: its sharpest edge
        self.vsharp = np.zeros(len(self.ids))
        np.maximum.at(self.vsharp, self.edges[:, 0], dih)
        np.maximum.at(self.vsharp, self.edges[:, 1], dih)
        n = len(self.ids)
        both = np.concatenate([self.edges, self.edges[:, ::-1]])
        ei = np.concatenate([np.arange(len(self.edges))] * 2)
        order = np.lexsort((both[:, 1], both[:, 0]))
        self.adj_v = both[order, 1]
        self.adj_e = ei[order]
        self.adj_s = np.concatenate([[0], np.cumsum(np.bincount(both[:, 0], minlength=n))])
        self.ok = True

    def sharpness(self, edges) -> np.ndarray:
        if self.d_full <= 0:
            return np.zeros(len(edges))
        return np.minimum(1.0, self.dih[edges] / self.d_full)

    def cost(self) -> np.ndarray:
        return self.length * (1.0 + FLAT_COST * (1.0 - self.sharpness(np.arange(len(self.edges)))))

    def snap(self, p: np.ndarray, radius: float) -> int:
        """The sharpest vertex within radius of p (ties: the nearer, then the lower id); the
        nearest vertex when none is that near."""
        d = np.linalg.norm(self.co - p, axis=1)
        near = np.flatnonzero(d <= radius)
        if not len(near):
            return int(np.argmin(d))
        best = np.lexsort((self.ids[near], d[near], -np.round(self.vsharp[near] / K.ANGLE_RES)))
        return int(near[best[0]])

    def path(self, a: int, b: int, cost: np.ndarray) -> tuple:
        """The cheapest path a -> b: (vertex list, edge list), or ([], []) when there is none.
        Ties go to the lower local index (the original's vertex order)."""
        n = len(self.ids)
        dist = np.full(n, np.inf)
        prev_v = np.full(n, -1, np.int64)
        prev_e = np.full(n, -1, np.int64)
        dist[a] = 0.0
        heap = [(0.0, a)]
        done = np.zeros(n, bool)
        while heap:
            d, u = heapq.heappop(heap)
            if done[u]:
                continue
            done[u] = True
            if u == b:
                break
            s, t = self.adj_s[u], self.adj_s[u + 1]
            for v, ei in zip(self.adj_v[s:t].tolist(), self.adj_e[s:t].tolist()):
                nd = d + float(cost[ei])
                if nd < dist[v] or (nd == dist[v] and u < prev_v[v]):
                    dist[v] = nd
                    prev_v[v] = u
                    prev_e[v] = ei
                    heapq.heappush(heap, (nd, v))
        if not done[b]:
            return [], []
        vs, es = [b], []
        while vs[-1] != a:
            es.append(int(prev_e[vs[-1]]))
            vs.append(int(prev_v[vs[-1]]))
        return vs[::-1], es[::-1]


def _smooth_resample(P: np.ndarray, step: float, drop: float) -> np.ndarray:
    """Two 3-point averages (the ends kept), an end farther than `drop` from the next smoothed
    point dropped, then points every `step` along it (both ends kept)."""
    P = np.asarray(P, np.float64)
    for _r in range(2):
        if len(P) < 3:
            break
        Q = P.copy()
        Q[1:-1] = (P[:-2] + P[1:-1] + P[2:]) / 3.0
        P = Q
    while len(P) > 2 and np.linalg.norm(P[0] - P[1]) > drop:
        P = P[1:]
    while len(P) > 2 and np.linalg.norm(P[-1] - P[-2]) > drop:
        P = P[:-1]
    seg = np.linalg.norm(np.diff(P, axis=0), axis=1)
    s = np.concatenate([[0.0], np.cumsum(seg)])
    L = float(s[-1])
    if L <= 0:
        return P[:1]
    n = max(1, int(round(L / step)))
    t = np.linspace(0.0, L, n + 1)
    return np.column_stack([np.interp(t, s, P[:, k]) for k in range(3)])


def _query(target: K.Target, a, b, src: int) -> tuple:
    """(clicks in high space, on the side the trace runs on; the source key; flipped): both
    clicks on the mirrored side of a mirrored body are traced on the kept side (reflected); clicks
    on both sides of the middle are traced on the whole original."""
    P = np.vstack([a, b]).astype(np.float64)
    Ph, flip = target._query_points(P, [src, src])
    if flip[0] != flip[1]:
        return target.to_high(P), "whole", False
    return Ph, target._key(src), bool(flip[0])


def _trace_one(target, a, b, e, src, avoid=None) -> tuple:
    """(line points low space, mean sharpness, graph, path edges) of the cheapest path, or None."""
    Ph, key, flip = _query(target, a, b, src)
    sc = target._dist_scale()
    eh = e / sc
    A, B = Ph
    g = _Graph(target.src, key, A, B, float(np.linalg.norm(A - B)) + TRACE_REACH * eh)
    if not g.ok:
        return None
    cost = g.cost()
    if avoid is not None and len(avoid):
        cost = cost.copy()
        cost[avoid] *= OTHER_COST
    va, vb = g.snap(A, SNAP * eh), g.snap(B, SNAP * eh)
    if va == vb:
        return None
    vs, es = g.path(va, vb, cost)
    if len(vs) < 2:
        return None
    sharp = float((g.sharpness(np.asarray(es)) * g.length[es]).sum() / max(g.length[es].sum(), 1e-300))
    P = _smooth_resample(g.co[vs], SAMPLE * eh, END_DROP * eh)
    if flip:
        P = target.reflect(P)
    return target.to_low(P), sharp, g, es


def _crease_samples(target: K.Target, P: np.ndarray, src: int, e: float, tol: float) -> np.ndarray:
    """Which samples of a line count as crease: the original's normal turns at least SHARP
    degrees across +- SHARP_HALF x e there (fixkit's sharp crease), and its profile across
    (+- PROFILE x e) dips or rises more than DEPTH x tol against the chord between its ends."""
    n = len(P)
    if n < 2:
        return np.zeros(n, bool)
    Tn = np.zeros_like(P)
    Tn[1:-1] = P[2:] - P[:-2]
    Tn[0], Tn[-1] = P[1] - P[0], P[-1] - P[-2]
    Tn /= np.maximum(np.linalg.norm(Tn, axis=1, keepdims=True), 1e-300)
    S = np.full(n, int(src), np.int64)
    N, ok = target.normal_at_many(P, S, K.SMOOTH * K.SHARP_HALF * e, K.REACH * e)
    U = np.cross(N, Tn)
    ul = np.linalg.norm(U, axis=1, keepdims=True)
    ok &= ul[:, 0] > 1e-9
    U = U / np.maximum(ul, 1e-300)
    turn = K._turns_across(target, P, U, K.SHARP_HALF * e, S)
    sharp = np.isfinite(turn) & (turn >= K.SHARP)
    w = PROFILE * e
    h = target.nearest_many(np.vstack([P - U * w, P, P + U * w]), np.concatenate([S, S, S]), K.REACH * e)
    q0, q1, q2 = h.co[:n], h.co[n:2 * n], h.co[2 * n:]
    found = h.found[:n] & h.found[n:2 * n] & h.found[2 * n:]
    dev = np.abs(((q1 - 0.5 * (q0 + q2)) * N).sum(axis=1))
    return ok & found & sharp & (dev > DEPTH * tol)


def trace(target: K.Target, a, b, e: float, src: int, tol: float) -> tuple:
    """The crease between two clicks a, b (low space) on the original of fit source `src`, at the
    local edge e: (Line or None, the other Line or None). See the module's notes."""
    first = _trace_one(target, np.asarray(a, np.float64), np.asarray(b, np.float64), e, src)
    if first is None:
        return None, None
    P, sharp, g, es = first
    line = Line(P, _crease_samples(target, P, src, e, tol), sharp, src, e)
    other = None
    second = _trace_one(target, np.asarray(a, np.float64), np.asarray(b, np.float64), e, src, avoid=np.asarray(es))
    if second is not None:
        P2, sharp2, _g2, _es2 = second
        away = float(np.mean(K._seg_dist(P2, P[:-1], P[1:]))) if len(P) > 1 else 0.0
        if sharp2 >= OTHER_SHARP * sharp and away > OTHER_AWAY * e:
            other = Line(P2, _crease_samples(target, P2, src, e, tol), sharp2, src, e)
    return line, other


# ----------------------------------------------------------------------------- the line against the new mesh

def _segments(line_pts: np.ndarray) -> tuple:
    P = np.asarray(line_pts, np.float64).reshape(-1, 3)
    if len(P) < 2:
        P = np.vstack([P, P])
    return P[:-1], P[1:]


def _edge_arrays(faces: list) -> np.ndarray:
    """The unique edges (sorted pairs) of some faces given as tuples of point indices."""
    es = {(min(a, b), max(a, b)) for f in faces for a, b in zip(f, f[1:] + f[:1])}
    return np.array(sorted(es), np.int64).reshape(-1, 2)


def followed(P: np.ndarray, faces: list, pts: np.ndarray, tol: float) -> float:
    """The share of the crease points `pts` within tol of an edge of the faces (points P)."""
    if not len(pts):
        return 1.0
    E = _edge_arrays(faces)
    if not len(E):
        return 0.0
    d = K._seg_dist(np.asarray(pts, np.float64), P[E[:, 0]], P[E[:, 1]])
    return float((d <= tol).mean())


def _nearest_on_line(Q: np.ndarray, line_pts: np.ndarray) -> tuple:
    """Per point: (its nearest point on the line, the distance along the line there)."""
    A, B = _segments(line_pts)
    AB = B - A
    L2 = np.maximum((AB * AB).sum(axis=1), 1e-300)
    seg = np.sqrt(L2)
    s0 = np.concatenate([[0.0], np.cumsum(seg)])[:-1]
    out = np.zeros_like(Q)
    s = np.zeros(len(Q))
    for i, q in enumerate(Q):
        t = np.clip(((q - A) * AB).sum(axis=1) / L2, 0.0, 1.0)
        C = A + t[:, None] * AB
        d = ((C - q) ** 2).sum(axis=1)
        j = int(np.argmin(d))
        out[i] = C[j]
        s[i] = s0[j] + t[j] * seg[j]
    return out, s


def line_bends(geo: K.Geo, faces, target: K.Target, line: Line, e: float) -> int:
    """Bends in the wrong place along a traced line (fixkit's rule, with the line's crease points
    in place of the plan's): low edges bending BEND degrees or more where the original turns less
    than half as much across them, next to a crease point the faces do not show (farther than tol
    from every edge and from the surface)."""
    pts = line.points
    if not len(pts) or not len(faces):
        return 0
    n = len(pts)
    cp = {"co": pts, "no": np.zeros((n, 3)), "dir": np.zeros((n, 3)),
          "edge": np.column_stack([np.arange(n), np.arange(1, n + 1)]).astype(np.int64),
          "face": np.zeros(n, np.int64), "surf": np.full(n, np.inf)}
    E = K._patch_edges(geo, list(faces) + geo.face_ring(faces, 1))
    d = K._seg_dist(pts, geo.co[E[:, 0]], geo.co[E[:, 1]]) if len(E) else np.full(n, np.inf)
    off = d > geo.tol
    lines = {"line": np.ones(n, bool), "off": off, "cut": off.copy(), "dist": d, "chains": []}
    found = K._wrong_bends(geo, faces, target, cp, e, lines)
    return sum(len(f.faces) for f in found)


# ----------------------------------------------------------------------------- the zone of a work copy

class _Zone(T._Local):
    """fixtools._Local, read straight from the work bmesh (no forge_id needed on new points): the
    patch's faces as they are now (its own by forge_id, and every face an op made or changed:
    forge_id 0 after fixkit.mark_new), in index order (fixkit.sort_new makes it the same on every
    run); which points may move: the patch's inner points and the points an op made inside it."""

    def __init__(self, bm, patch: K.Patch, e: float, tol: float, size: float):
        vl, fl = T._ids(bm)
        bm.verts.index_update()
        bm.faces.index_update()
        pf = set(int(k) for k in patch.faces)
        faces = [f for f in bm.faces if f[fl] in pf or f[fl] == 0]
        zone = set(faces)
        inner = set(int(k) for k in patch.inner)
        verts = sorted({v for f in faces for v in f.verts}, key=lambda v: v.index)
        self.bm = bm
        self.bmfaces = faces
        self.bmverts = verts
        self.vi = np.array([v.index for v in verts], np.int64)
        loc = {v.index: j for j, v in enumerate(verts)}
        self.loc = loc
        self.fi = [f.index for f in faces]
        self.faces = [tuple(loc[v.index] for v in f.verts) for f in faces]
        self.P0 = np.array([v.co[:] for v in verts], np.float64).reshape(-1, 3)
        fl_fit = bm.verts.layers.int.get(K.FIT_ATTR)
        self.fit = np.array([v[fl_fit] for v in verts], np.int64) if fl_fit is not None else \
            np.full(len(verts), density.FIT_WHOLE, np.int64)
        self.vid = self.vi + 1
        self.inner = np.array([(v[vl] in inner) or (v[vl] == 0 and all(g in zone for g in v.link_faces))
                               for v in verts], bool)
        n = len(verts)
        self.vfaces: list = [[] for _ in range(n)]
        nb: list = [set() for _ in range(n)]
        for j, f in enumerate(self.faces):
            for a, b in zip(f, f[1:] + f[:1]):
                self.vfaces[a].append(j)
                nb[a].add(b)
                nb[b].add(a)
        self.nbrs = [sorted(s) for s in nb]
        crease = bm.edges.layers.bool.get(K.CREASE_ATTR)
        self.crease_nb: list = [[] for _ in range(n)]
        if crease is not None:
            for f in faces:
                for ed in f.edges:
                    if ed[crease]:
                        a, b = loc.get(ed.verts[0].index), loc.get(ed.verts[1].index)
                        if a is not None and b is not None and b not in self.crease_nb[a]:
                            self.crease_nb[a].append(b)
                            self.crease_nb[b].append(a)
        # a point an op made takes the fit source its neighbours mostly have (0: none recorded)
        for j in np.flatnonzero(self.fit == density.FIT_NONE).tolist():
            if self.inner[j]:
                vals = [int(self.fit[w]) for w in self.nbrs[j] if self.fit[w] != density.FIT_NONE]
                if vals:
                    self.fit[j] = max(set(vals), key=lambda x: (vals.count(x), -x))
        self.e, self.tol, self.size = float(e), float(tol), float(size)

    def edges(self) -> np.ndarray:
        return _edge_arrays(self.faces)

    def border(self) -> np.ndarray:
        """Points on the zone's outline (a face outside it)."""
        zone = set(self.bmfaces)
        return np.array([any(g not in zone for g in v.link_faces) for v in self.bmverts], bool)


def _size(bm) -> float:
    """The part's size as fixkit.Geo measures it (its box's diagonal)."""
    co = np.array([v.co[:] for v in bm.verts], np.float64).reshape(-1, 3)
    if not len(co):
        return 1.0
    return float(np.linalg.norm(co.max(axis=0) - co.min(axis=0))) or 1.0


def _write_fit(bm, z: _Zone) -> None:
    """The fit source of points an op made (fixkit reads it to judge them), as _Zone chose it."""
    lay = bm.verts.layers.int.get(K.FIT_ATTR)
    if lay is None:
        return
    for j, v in enumerate(z.bmverts):
        if z.inner[j] and v[lay] != z.fit[j]:
            v[lay] = int(z.fit[j])


def _rule_follow(loc, target, A, B, faces_idx, j) -> bool:
    """Follow crease's fit rule for one move: its faces no farther from the original either way
    than they were or than the chord slack (FIT_SLACK x e), and no deeper into it (than tol, or
    than before). Its shape is judged by fixtools._shape_ok (worst and flattest corner, area)."""
    oa, ba, da, ob, bb, db = T._both_ways(loc, target, A, B, faces_idx, j)
    slack = K.FIT_SLACK * loc.e
    return oa <= max(ob, slack) and ba <= max(bb, slack) and da <= max(db, loc.tol)


def _onto(target: K.Target, z: _Zone, Q: np.ndarray, idx) -> np.ndarray:
    """Points onto their own original: the nearest point within reach (a point on the line is on
    the crease already; this takes off the smoothing's last bit)."""
    idx = np.asarray(idx, np.int64)
    if not len(idx):
        return Q
    h = target.nearest_many(Q, z.fit[idx], K.REACH * z.e)
    return np.where(h.found[:, None], h.co, Q)


def _relax_some(z: _Zone, target: K.Target, P: np.ndarray, which: np.ndarray, rounds: int) -> np.ndarray:
    """Smooth on surface's relax (fixtools._relax: crease points slide along their crease only)
    on some of the zone's movable points, each round back onto the original."""
    keep = z.inner
    z.inner = keep & which
    try:
        for _r in range(rounds):
            P = T._relax(z, P, T.SMOOTH_STEP)
            P = T._project(z, target, P, z.inner)
    finally:
        z.inner = keep
    return P


def _rings(z: _Zone, seeds, n: int) -> np.ndarray:
    m = np.zeros(len(z.P0), bool)
    cur = set(int(j) for j in seeds)
    have = set(cur)
    for _r in range(n):
        cur = {w for j in cur for w in z.nbrs[j]} - have
        have |= cur
    m[sorted(have)] = True
    return m


def _path(z: _Zone, line_pts: np.ndarray, P: np.ndarray) -> list:
    """The zone's edge path nearest the line, between the points nearest its two ends."""
    A, B = _segments(line_pts)
    dist = K._seg_dist(P, A, B)
    reach = PATH_REACH * z.e
    E = z.edges()
    if not len(E):
        return []
    ok = (dist[E[:, 0]] <= reach) & (dist[E[:, 1]] <= reach)
    E = E[ok]
    if not len(E):
        return []
    mid = K._seg_dist(0.5 * (P[E[:, 0]] + P[E[:, 1]]), A, B)
    cost = np.linalg.norm(P[E[:, 0]] - P[E[:, 1]], axis=1) + PATH_DIST * mid
    used = np.unique(E)
    d0 = np.linalg.norm(P[used] - line_pts[0], axis=1)
    d1 = np.linalg.norm(P[used] - line_pts[-1], axis=1)
    a = int(used[np.lexsort((used, d0))[0]])
    b = int(used[np.lexsort((used, d1))[0]])
    if a == b:
        return []
    n = len(P)
    adj: list = [[] for _ in range(n)]
    for (u, v), c in zip(E.tolist(), cost.tolist()):
        adj[u].append((v, c))
        adj[v].append((u, c))
    dist_ = np.full(n, np.inf)
    prev = np.full(n, -1, np.int64)
    dist_[a] = 0.0
    heap = [(0.0, a)]
    done = np.zeros(n, bool)
    while heap:
        d, u = heapq.heappop(heap)
        if done[u]:
            continue
        done[u] = True
        if u == b:
            break
        for v, c in sorted(adj[u]):
            nd = d + c
            if nd < dist_[v] or (nd == dist_[v] and u < prev[v]):
                dist_[v] = nd
                prev[v] = u
                heapq.heappush(heap, (nd, v))
    if not done[b]:
        return []
    out = [b]
    while out[-1] != a:
        out.append(int(prev[out[-1]]))
    return out[::-1]


def _mark(bm, z: _Zone, P: np.ndarray, pairs, line_pts: np.ndarray, tol: float) -> int:
    """forge_crease on the zone edges (local point pairs) whose two ends lie within tol of the line."""
    lay = bm.edges.layers.bool.get(K.CREASE_ATTR)
    if lay is None:
        return 0
    A, B = _segments(line_pts)
    n = 0
    for a, b in pairs:
        if max(K._seg_dist(P[[a, b]], A, B)) <= tol:
            ed = bm.edges.get((z.bmverts[a], z.bmverts[b]))
            if ed is not None and not ed[lay]:
                ed[lay] = True
                n += 1
    return n


def slide(bm, patch: K.Patch, target: K.Target, line: Line, base=None, size=None) -> dict:
    """L4a on a work bmesh (crease layer present): the zone's edge path nearest the line onto it,
    two rings relaxed, each move judged, the patch bound; its edges on the line marked. Returns
    what it did (moved, put back, followed before / after, the path's length)."""
    size = size or _size(bm)
    tol = K.TOL_REL * size
    z = _Zone(bm, patch, patch.e_loc or line.e, tol, size)
    P0 = z.P0
    pts = line.points
    f0 = followed(P0, z.faces, pts, tol)
    path = _path(z, line.pts, P0)
    info = {"followed": (f0, f0), "moved": 0, "put_back": 0, "path": len(path)}
    if len(path) < 2:
        return info
    P1 = P0.copy()
    mov = [j for j in path if z.inner[j]]
    if mov:
        Q, _s = _nearest_on_line(P0[mov], line.pts)
        P1[mov] = _onto(target, z, Q, mov)
    ring = _rings(z, path, 2) & ~np.isin(np.arange(len(P0)), path)
    P1 = _relax_some(z, target, P1, ring, RING_ROUNDS)
    cur, back = T._put_back(z, target, P0, P1, _rule_follow)
    cur, back2 = T._bound(z, target, P0, cur, base)
    info["moved"] = z.write(cur)
    info["put_back"] = back + back2
    info["followed"] = (f0, followed(cur, z.faces, pts, tol))
    info["marked"] = _mark(bm, z, cur, list(zip(path, path[1:])), line.pts, tol)
    return info


# ----------------------------------------------------------------------------- the tools (through fixtools' gate)

def _fid(bm):
    return bm.faces.layers.int.get(K.ID_LAYER)


def _crease_layer(bm):
    """The forge_crease edge layer of a work copy (made before any element is held: a new layer
    invalidates them)."""
    return bm.edges.layers.bool.get(K.CREASE_ATTR) or bm.edges.layers.bool.new(K.CREASE_ATTR)


def crease_goal(tool, auto: bool = False) -> K.Goal:
    """G7 for Follow crease (6.3, 4): the line's crease points within tol of an edge reach FOLLOWED
    or rise by FOLLOWED_GAIN, no more bends in the wrong place along the line, no dent, bump or fold
    added (G3 and G5 hold them too). With auto (Auto fix's L4a / L4b): Auto's own goal - a finding
    resolved, none added - or, none added, the line's goal."""
    base_auto = K.Goal("auto")

    def check(before, after, m):
        cb, ca = K.counts(before), K.counts(after)
        if auto and base_auto.reached(before, after, m):
            return True
        if any(ca[k] > cb[k] for k in ("dent", "bump", "fold") + ((K.KINDS) if auto else ())):
            return False
        f0, f1 = tool.info.get("followed", (0.0, 0.0))
        b0, b1 = tool.info.get("bends", (0, 0))
        return b1 <= b0 and f1 > f0 + 1e-9 and (f1 >= FOLLOWED - 1e-9 or f1 >= f0 + FOLLOWED_GAIN - 1e-9)
    return K.Goal("none", check=check)


class Slide(T.Tool):
    """Follow crease, slide mode (L4a): move-only."""

    name = "crease slide"

    def __init__(self, base=None, line: Line | None = None, auto: bool = False):
        super().__init__(base)
        self.line = line
        self.auto = auto

    def __call__(self, bm, patch, target):
        _crease_layer(bm)
        size = _size(bm)
        g0 = K.Geo(bm)
        f_ids = K.patch_faces(g0, patch)
        b0 = line_bends(g0, f_ids, target, self.line, patch.e_loc or self.line.e)
        self.info.update(slide(bm, patch, target, self.line, self.base, size))
        g1 = K.Geo(bm)
        self.info["bends"] = (b0, line_bends(g1, K.patch_faces(g1, patch), target, self.line,
                                             patch.e_loc or self.line.e))

    def goal(self) -> K.Goal:
        return crease_goal(self, self.auto)


# ----------------------------------------------------------------------------- cut mode

def _dense(line: Line, step: float) -> tuple:
    """The line resampled every `step`, with each new sample's turn radius (the nearest sample's)."""
    P = line.pts
    seg = np.linalg.norm(np.diff(P, axis=0), axis=1)
    s = np.concatenate([[0.0], np.cumsum(seg)])
    if s[-1] <= 0:
        return P.copy(), line.rho.copy()
    t = np.linspace(0.0, s[-1], max(2, int(math.ceil(s[-1] / step)) + 1))
    Q = np.column_stack([np.interp(t, s, P[:, k]) for k in range(3)])
    j = np.clip(np.searchsorted(s, t), 0, len(P) - 1)
    jm = np.clip(j - 1, 0, len(P) - 1)
    near = np.where(np.abs(s[jm] - t) < np.abs(s[j] - t), jm, j)
    return Q, line.rho[near]


def _faces_crossed(z: _Zone, line: Line) -> dict:
    """The zone's faces the line runs through (local index -> the tightest turn radius there)."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    out: dict = {}
    if not z.faces:
        return out
    tree = BVHTree.FromPolygons([Vector(p) for p in z.P0.tolist()], z.faces)
    Q, rho = _dense(line, z.e / 16.0)
    for q, r in zip(Q.tolist(), rho.tolist()):
        h = tree.find_nearest(Vector(q), 0.5 * z.e)
        if h[0] is not None:
            f = int(h[2])
            out[f] = min(out.get(f, math.inf), r)
    return out


def _inside_edge(ed, zone: set) -> bool:
    return all(g in zone for g in ed.link_faces) and len(ed.link_faces) == 2


def _project_made(bm, z: _Zone, target: K.Target) -> tuple:
    """The points an op just made (forge_was 0), onto their own original; then those and the ring
    round them relaxed along the surface. Returns (points before, after)."""
    wl = bm.verts.layers.int.get(K.WAS_LAYER)
    made = np.array([v[wl] == 0 for v in z.bmverts], bool) if wl is not None else np.zeros(len(z.P0), bool)
    made &= z.inner
    P0 = z.P0.copy()
    if not made.any():
        return P0, P0
    P = P0.copy()
    P = T._project(z, target, P, made)
    ring = _rings(z, np.flatnonzero(made), 1) & z.inner
    P = _relax_some(z, target, P, ring, RING_ROUNDS)
    return P0, P


def _denser(bm, patch, target, line: Line, base, size: float, places: dict) -> int:
    """The faces the line crosses made denser where their edges are longer than the chord rule
    allows for the line's turn there (one level, at most DENSER_LEVELS): their inner edges split
    once (grid fill, an inner point where two sides of a quad are split), faces of more than four
    corners or with a straight corner (a split edge's middle) triangulated, the new points onto the
    original, relaxed with the ring round them, each move judged (fixtools._put_back). Returns how
    many edges were split."""
    tol = K.TOL_REL * size
    split = 0
    for _level in range(DENSER_LEVELS):
        z = _Zone(bm, patch, patch.e_loc or line.e, tol, size)
        crossed = _faces_crossed(z, line)
        zone = set(z.bmfaces)
        want = []
        seen = set()
        for f in sorted(crossed):
            lim = float(chord_limit(crossed[f], tol))
            for ed in z.bmfaces[f].edges:
                if ed in seen or not _inside_edge(ed, zone):
                    continue
                if ed.calc_length() > lim:
                    seen.add(ed)
                    want.append(ed)
        if not want:
            break
        want.sort(key=lambda ed: (min(ed.verts[0].index, ed.verts[1].index), max(ed.verts[0].index, ed.verts[1].index)))
        res = bmesh.ops.subdivide_edges(bm, edges=want, cuts=1, use_grid_fill=True, quad_corner_type="INNER_VERT")
        split += len(want)
        del res
        K.sort_new(bm, places)
        z = _Zone(bm, patch, patch.e_loc or line.e, tol, size)
        tri = [f for f in z.bmfaces if len(f.verts) > 4 or
               (len(f.verts) > 3 and max(math.degrees(lp.calc_angle()) for lp in f.loops) > STRAIGHT)]
        if tri:
            bmesh.ops.triangulate(bm, faces=tri, quad_method="BEAUTY", ngon_method="BEAUTY")
            K.sort_new(bm, places)
            z = _Zone(bm, patch, patch.e_loc or line.e, tol, size)
        _write_fit(bm, z)
        P0, P1 = _project_made(bm, z, target)
        # (the made points' own place is the flat middle of an edge: judged from there)
        cur, _back = T._put_back(z, target, P0, P1, _rule_follow)
        z.write(cur)
    return split


def _sides(z: _Zone, P: np.ndarray, line_pts: np.ndarray) -> tuple:
    """Per point: (signed distance across the line in the surface - which side it lies on -, its
    distance along the line, whether its nearest line point is inside the line, not at an end)."""
    Q, s = _nearest_on_line(P, line_pts)
    A, B = _segments(line_pts)
    L = float(np.linalg.norm(B - A, axis=1).sum())
    Tn = np.zeros_like(P)
    seg = B - A
    segl = np.linalg.norm(seg, axis=1)
    cum = np.concatenate([[0.0], np.cumsum(segl)])
    j = np.clip(np.searchsorted(cum, s, side="right") - 1, 0, len(seg) - 1)
    Tn = seg[j] / np.maximum(segl[j], 1e-300)[:, None]
    N = z.normals(P)
    side = ((P - Q) * np.cross(Tn, N)).sum(axis=1)
    inside = (s > 1e-9 * L) & (s < L * (1.0 - 1e-9))
    return side, s, inside


def _cut(bm, patch, target, line: Line, base, size: float, places: dict) -> dict:
    """Straight chords along the line: each inner edge of the zone the line crosses split where it
    crosses (an end within CUT_END of the crossing slid onto the line instead, when its faces keep
    their shape), the new point onto the line and its original; then every two crease points next
    to each other along the line that share a face joined by one straight edge (density.cut_between,
    carve's own join). Returns {'split', 'slid', 'joined'}."""
    tol = K.TOL_REL * size
    z = _Zone(bm, patch, patch.e_loc or line.e, tol, size)
    P = z.P0.copy()
    A, B = _segments(line.pts)
    dist = K._seg_dist(P, A, B)
    side, s, inside = _sides(z, P, line.pts)
    on = dist <= tol
    zone = set(z.bmfaces)
    near = dist <= 1.5 * z.e
    cross = []                                    # (a, b, t) local points, t from a
    for a, b in z.edges().tolist():
        if on[a] or on[b] or not (inside[a] and inside[b] and near[a] and near[b]) or side[a] * side[b] >= 0:
            continue
        ed = bm.edges.get((z.bmverts[a], z.bmverts[b]))
        if ed is None or not _inside_edge(ed, zone):
            continue
        lo, hi = 0.0, 1.0
        ga = side[a]
        for _i in range(40):
            mid = 0.5 * (lo + hi)
            q = P[a] + (P[b] - P[a]) * mid
            sm = _sides(z, q[None], line.pts)[0][0]
            if (sm < 0) == (ga < 0):
                lo = mid
            else:
                hi = mid
        cross.append((a, b, 0.5 * (lo + hi)))
    slid = 0
    orig = {"mini": z.mini(P)}
    ends = {}
    for a, b, t in cross:
        for v, tt in ((a, t), (b, 1.0 - t)):
            if tt < CUT_END and z.inner[v] and v not in ends:
                Q = P.copy()
                q, _sv = _nearest_on_line(P[[v]], line.pts)
                Q[v] = _onto(target, z, q, [v])[0]
                if T._shape_ok(z, Q, z.vfaces[v], orig):
                    P = Q
                    ends[v] = True
                    slid += 1
    z.write(P)
    # the splits (edges whose crossing is not at a slid end)
    todo = []
    for a, b, t in cross:
        if a in ends or b in ends:
            continue
        ed = bm.edges.get((z.bmverts[a], z.bmverts[b]))
        if ed is None:
            continue
        q = P[a] + (P[b] - P[a]) * t
        qq, _sq = _nearest_on_line(q[None], line.pts)
        todo.append((ed, z.bmverts[a], t, qq[0], int(z.fit[a])))
    lay_fit = bm.verts.layers.int.get(K.FIT_ATTR)
    made = []
    for ed, va, t, q, fit in todo:
        _ne, nv = bmesh.utils.edge_split(ed, va, float(t))
        nv.co = q.tolist()
        if lay_fit is not None and nv[lay_fit] == density.FIT_NONE:
            nv[lay_fit] = fit
        made.append(nv)
    if made:
        Pm = np.array([v.co[:] for v in made], np.float64)
        fits = np.array([v[lay_fit] if lay_fit is not None else density.FIT_WHOLE for v in made], np.int64)
        h = target.nearest_many(Pm, fits, K.REACH * z.e)
        for v, ok, c in zip(made, h.found.tolist(), h.co.tolist()):
            if ok:
                v.co = c
    # the crease points in order along the line: points on it before, slid ends, new points
    crease = _crease_layer(bm)
    pts = [z.bmverts[j] for j in np.flatnonzero(on & inside).tolist()] + [z.bmverts[j] for j in sorted(ends)] + made
    if not pts:
        return {"split": 0, "slid": slid, "joined": 0}
    Pc = np.array([v.co[:] for v in pts], np.float64)
    _q, sc = _nearest_on_line(Pc, line.pts)
    order = np.lexsort((Pc[:, 2], Pc[:, 1], Pc[:, 0], sc))
    pairs = [(pts[order[i]], pts[order[i + 1]]) for i in range(len(order) - 1)]
    fl = _fid(bm)
    pf = set(int(k) for k in patch.faces)
    joined = density.cut_between(bm, pairs, crease, faces=lambda f: f[fl] in pf or f[fl] == 0)
    return {"split": len(made), "slid": slid, "joined": joined}


class Cut(T.Tool):
    """Follow crease, cut mode (L4b): topology, all or nothing."""

    name = "crease cut"
    topology = True

    def __init__(self, base=None, line: Line | None = None, auto: bool = False):
        super().__init__(base)
        self.line = line
        self.auto = auto

    def __call__(self, bm, patch, target):
        _crease_layer(bm)
        size = _size(bm)
        tol = K.TOL_REL * size
        places = K.id_places(bm)
        line = self.line
        e = patch.e_loc or line.e
        g0 = K.Geo(bm)
        f0_ids = K.patch_faces(g0, patch)
        tris0 = K._tris(g0, f0_ids)
        b0 = line_bends(g0, f0_ids, target, line, e)
        z0 = _Zone(bm, patch, e, tol, size)
        fol0 = followed(z0.P0, z0.faces, line.points, tol)
        split = _denser(bm, patch, target, line, self.base, size, places)
        sl = slide(bm, patch, target, line, self.base, size)
        K.sort_new(bm, places)
        cut = _cut(bm, patch, target, line, self.base, size, places)
        z = _Zone(bm, patch, e, tol, size)
        tri = [f for f in z.bmfaces if len(f.verts) > 4]
        if tri:
            bmesh.ops.triangulate(bm, faces=tri, quad_method="BEAUTY", ngon_method="BEAUTY")
        K.sort_new(bm, places)
        # clean triangles (crease edges protected), on the zone as it is now
        T.CleanTriangles(self.base)(bm, _zone_patch(bm, patch), target)
        K.sort_new(bm, places)
        # one more relax: crease points slide along their crease only
        z = _Zone(bm, patch, e, tol, size)
        P1 = _relax_some(z, target, z.P0.copy(), z.inner, RING_ROUNDS)
        cur, _back = T._put_back(z, target, z.P0, P1, _rule_follow)
        z.write(cur)
        g1 = K.Geo(bm)
        z = _Zone(bm, patch, e, tol, size)
        f1_ids = sorted(set(K.patch_faces(g1, patch)) | set(np.flatnonzero(g1.fid == 0).tolist()))
        self.info.update(denser=split, slide=sl, cut=cut, followed=(fol0, followed(z.P0, z.faces, line.points, tol)),
                         bends=(b0, line_bends(g1, f1_ids, target, line, e)))
        self.info["tris_added"] = max(0, K._tris(g1, f1_ids) - tris0)

    def goal(self) -> K.Goal:
        return crease_goal(self, self.auto)


def _zone_patch(bm, patch: K.Patch) -> K.Patch:
    """The patch with its inner points as they are now in the work copy: its own inner ids, and
    (for fixtools' tools, which take ids) nothing new - a made point carries id 0."""
    return patch
