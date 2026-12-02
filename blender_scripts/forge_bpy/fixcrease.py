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
    profile across dips or rises more than DEPTH x tol against the chord. The line runs from its
    first crease sample to its last (Line.cropped): a click that lay off the crease (no sharp
    point within SNAP x e) starts the path on the flat beside it; that stretch is dropped and the
    crease traced again between its own two ends, so the line neither keeps the hook where the
    path turned onto the crease nor depends on how far off the click was. A run of fewer than
    MIN_POINTS crease samples counts as none. Where two crease samples in a
    row lie more than GAP x e apart along the line (the crease fades out between), the stretch
    between is no crease: the line is shown, measured and followed as its crease runs
    (Line.runs), and the tools leave the stretch alone. A second line (the
    first line's edges costing OTHER_COST x) is offered as its part more than OTHER_AWAY x e
    from the first (its crossings back to the shared clicks are no crease), when that part's
    share of crease samples is at least OTHER_SHARP of the first's. Mirrored bodies: a click on
    the mirrored side is traced on the kept side and the line reflected back, as Step 4 fitted
    it.
  - Slide (L4a, move-only): for each crease run, the new mesh's edge path nearest it (a shortest
    path, cost = length + PATH_DIST x the distance to the run, within PATH_REACH x e of it); each of its
    points onto the line and back onto its own original, then two rings of neighbours relaxed
    along the surface; each move judged on its own (fixtools._put_back: worst corner, flattest
    corner (FLAT), area; its faces no farther from the original than the chord slack, no deeper
    dig), then the patch bound (G4). No triangles. Its edges on the line are marked forge_crease.
  - Cut (L4b, topology): where the crease turns more than the faces can follow (the chord rule:
    straight edges follow a turn of radius rho within tol only if no longer than
    sqrt(8 rho tol)), the faces the crease runs cross are made denser (one level, at most two:
    subdivide, n-gons and straight corners triangulated), the new points put on the original
    and relaxed; then the slide; then each edge the line crosses is split where it crosses (an
    end within CUT_END of the crossing is slid onto the line instead) and each face holding two
    consecutive crease points is split between them with one straight edge - carve's own cut
    (density.cut_between), never through extra points inside a face (R5: corners of 0.0 deg);
    then clean triangles (crease edges protected), one more relax round the new line, and once
    more round faces left with a corner under SHARP_CORNER (kept only where their shape gets
    better). The zone's edges already on the line are marked crease edges first, so every relax
    slides their points along the crease, never off it. All or nothing.
  - trace_selection(ob, target) -> (Line, other Line, rows): Follow crease's first press - two
    selected points are the clicks; with faces or an edge line, the two ends of the selection's
    strongest crease where it leaves the patch (clicks_of). Nothing changes yet; the panel shows
    the line (and the other one) as wire lines.
  - follow_fix(ob, target, line, base=None, words=None, both_sides=False) -> [IslandResult]:
    [Use it] / [Use the other line]. follow() on the line's own patch (line_patch: the faces
    within FOLLOW_REACH x e of it, + one ring), slide first, cut when the goal is not met (G7:
    the crease points the faces cut across, and FOCUS x e round them - Line.focus - within tol of
    an edge reach FOLLOWED or rise by FOLLOWED_GAIN, no new bend in the wrong place along it,
    nothing else worse: G1-G6); with Both sides the line reflected (twin_line) on its own
    transaction and gate. A refusal leaves the mesh bit for bit as it was and says why
    (why_not).
  - auto_lines(geo, patch, target, e) -> [Line]: the creases under the director's selection that
    its faces cut across, judged wherever they run (crease_runs: where='all' - Step 4's plan may
    leave the spot out of the face), each its run's own line (run_line).
  - auto_rungs(chain, base, lines, res): Auto fix's L4a / L4b on fixtools' chain, after L0-L3:
    for each line, its judged part traced again over the original's sharpest edges (with TRIM x e
    of crease beyond it), the slide, then the cut where the slide leaves it under FOLLOWED. A
    rung is kept only when it reaches the line's own goal (G7 above) and no finding of any kind
    covers more faces than before (crease_goal(auto=True)).
  - crease_rows / changed_rows / found_rows / why_not: the plain rows (at most 44 characters).

Principles: sizes are ratios of the local edge (e) or tol, angles in degrees; the original is
walked in vertex-id order and the new mesh in index order after fixkit.sort_new, ties broken by
id. Two path costs or distances within TIE_E x e of each other are a tie (the float noise of the
model's scale, never its last bits, would choose otherwise): a shortest path takes, from its end
back, the lowest-index neighbour within that of the cheapest; a line sample as near to two faces
lies on the edge they share and belongs to that edge, not to either face. So the same clicks give the same line and the same
mesh at x0.01, x1 and x100 and under any PYTHONHASHSEED.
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
GAP = 1.1              # x e: crease samples farther apart than this along a line are two runs (the stretch
                       # between is no crease; just over four sample steps, whatever the line's own step)
OTHER_COST = 10.0      # the second line: the first line's edges cost this many times more
OTHER_SHARP = 0.7      # ... offered when at least this sharp as the first (the share of its samples that are crease)
OTHER_AWAY = 1.0       # ... and more than this x e away from it on average (its part that far from the first)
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
FOCUS = 1.0            # x e: a line is judged where its faces do not follow it, and this far along it beyond
TRIM = 2.0             # x e: Auto fix's line runs this far beyond that part (on the crease the faces follow)
SHARP_CORNER = 30.0    # deg: after the cut, faces with a corner under this are evened out once more
TIE = 1e-6             # x the line's length: two places on a line this near in distance are a tie (float noise
                       # of float32 coordinates is about 1e-7 of them)
TIE_E = 1e-3           # x e: two path costs, or a point's distances to two faces, this near are a tie (the float
                       # noise of float32 coordinates summed along a path is up to about 1e-5 e; a difference
                       # this small is no difference in shape)


# ----------------------------------------------------------------------------- the line

class Line:
    """A traced crease, low space: pts (n, 3) every SAMPLE x e along it; crease (n,) the samples
    that count as crease (sharp and deep enough); sharp: the path's mean sharpness (0-1); src: the
    fit source it was traced on; e: the local edge it was traced at; rho (n,): the turn radius at
    each sample (inf on a straight part); judge (n,): the samples a fix is judged on (focus())."""

    __slots__ = ("crease", "e", "judge", "length", "near", "pts", "rho", "sharp", "src")

    def __init__(self, pts, crease, sharp, src, e):
        self.pts = np.asarray(pts, np.float64).reshape(-1, 3)
        self.crease = np.asarray(crease, bool)
        self.sharp = float(sharp)
        self.src = int(src)
        self.e = float(e)
        seg = np.linalg.norm(np.diff(self.pts, axis=0), axis=1)
        self.length = float(seg.sum())
        self.rho = _turn_radius(self.pts, e)
        self.judge = np.ones(len(self.pts), bool)
        self.near = np.zeros(len(self.pts))        # per sample: how far along the line to one not followed

    @property
    def points(self) -> np.ndarray:
        """The samples that count as crease (and are judged)."""
        return self.pts[self.crease & self.judge]

    def focus(self, geo: K.Geo, faces, margin: float | None = None) -> int:
        """Judge the line only where the faces do not follow it yet: its crease samples farther
        than tol from every edge of the faces, and those within `margin` x e of them along the
        line (FOCUS) - a crease followed along most of its run but cut across at a corner is
        judged at the corner, not diluted by the run. With every sample followed, all are
        judged. Returns how many samples are not followed."""
        margin = FOCUS if margin is None else margin
        self.judge = np.ones(len(self.pts), bool)
        self.near = np.zeros(len(self.pts))
        E = K._patch_edges(geo, list(faces))
        if not len(E) or not self.crease.any():
            return 0
        d = K._seg_dist(self.pts, geo.co[E[:, 0]], geo.co[E[:, 1]])
        off = self.crease & (d > geo.tol)
        if not off.any():
            return 0
        s = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(self.pts, axis=0), axis=1))])
        so = s[off]
        self.near = np.min(np.abs(s[:, None] - so[None, :]), axis=1)
        self.judge = self.near <= margin * self.e * (1.0 + 1e-9)
        return int(off.sum())

    def copy(self) -> Line:
        out = Line(self.pts.copy(), self.crease.copy(), self.sharp, self.src, self.e)
        out.judge, out.near = self.judge.copy(), self.near.copy()
        return out

    def runs(self) -> list:
        """The line's crease runs, as (start, end) sample indices (end exclusive): from one crease
        sample to the next while no two in a row lie more than GAP x e apart along the line (the
        stretch between is no crease). Runs of a single sample left out."""
        return [(a, b) for a, b in _runs(self.pts, self.crease, self.e) if b - a >= 2]

    def pieces(self) -> list:
        """The points of each crease run (what the tools follow, and what is shown)."""
        return [self.pts[a:b] for a, b in self.runs()]

    @property
    def crease_length(self) -> float:
        """The length of the crease runs (the stretches between them are no crease)."""
        return float(sum(np.linalg.norm(np.diff(P, axis=0), axis=1).sum() for P in self.pieces()))

    def cropped(self) -> Line:
        """The line from its first crease sample to its last: a traced end that is no crease (the
        stretch from a click off the crease to it) dropped, a run of fewer than MIN_POINTS crease
        samples counting as no crease. A line with no crease left comes back whole, with none."""
        c = self.crease.copy()
        for a, b in _runs(self.pts, c, self.e):
            if int(c[a:b].sum()) < MIN_POINTS:
                c[a:b] = False
        idx = np.flatnonzero(c)
        if not len(idx):
            return Line(self.pts, c, self.sharp, self.src, self.e)
        a, b = int(idx[0]), int(idx[-1]) + 1
        return Line(self.pts[a:b], c[a:b], self.sharp, self.src, self.e)

    def trimmed(self, margin: float | None = None) -> Line:
        """The part of the line (after focus()) where the faces cut across the crease, and
        `margin` x e (TRIM) beyond it each way - Auto fix's line: its edge path starts and ends
        on the crease where the faces already follow it, a little more than the part judged."""
        margin = TRIM if margin is None else margin
        idx = np.flatnonzero(self.near <= margin * self.e * (1.0 + 1e-9))
        if not len(idx) or (idx[0] == 0 and idx[-1] == len(self.pts) - 1):
            return self
        a, b = int(idx[0]), int(idx[-1]) + 1
        return Line(self.pts[a:b], self.crease[a:b], self.sharp, self.src, self.e)

    def reflected(self, target: K.Target) -> Line:
        """The same line on the other side of the mirror plane (Both sides)."""
        P = target.to_low(target.reflect(target.to_high(self.pts)))
        out = Line(P, self.crease.copy(), self.sharp, self.src, self.e)
        out.judge = self.judge.copy()
        return out

    def as_dict(self) -> dict:
        return {"pts": np.round(self.pts, 9).tolist(), "crease": self.crease.astype(int).tolist(),
                "sharp": round(self.sharp, 4), "src": self.src, "e": self.e}

    @classmethod
    def from_dict(cls, d: dict) -> Line:
        return cls(np.asarray(d["pts"], np.float64), np.asarray(d["crease"], bool), d["sharp"], d["src"], d["e"])


def _runs(P: np.ndarray, crease: np.ndarray, e: float) -> list:
    """Runs of crease samples along a line (points P), as (start, end) indices, end exclusive:
    two crease samples in a row more than GAP x e apart along it start a new run."""
    idx = np.flatnonzero(np.asarray(crease, bool))
    if not len(idx):
        return []
    s = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))])
    brk = np.flatnonzero(np.diff(s[idx]) > GAP * e)
    first = np.concatenate([[0], brk + 1])
    last = np.concatenate([brk, [len(idx) - 1]])
    return [(int(idx[i]), int(idx[j]) + 1) for i, j in zip(first.tolist(), last.tolist())]


def _dist_to(P: np.ndarray, pieces: list) -> np.ndarray:
    """Each point's distance to the nearest of some polylines (inf with none)."""
    P = np.asarray(P, np.float64).reshape(-1, 3)
    out = np.full(len(P), np.inf)
    for R in pieces:
        A, B = _segments(R)
        out = np.minimum(out, K._seg_dist(P, A, B))
    return out


def _lowest_near_min(values, keys, floor: float) -> int:
    """The position of the lowest key among the values within `floor` of their least: a tie
    to the float noise of the model's scale goes to the lower key, never to the last bits."""
    values = np.asarray(values, np.float64)
    near = np.flatnonzero(values <= values.min() + floor)
    return int(near[np.argmin(np.asarray(keys)[near])])


def _shortest(n: int, nbrs, a: int, b: int | None, floor: float) -> tuple:
    """Shortest paths from node a over a graph (nbrs(u) -> [(v, cost)], symmetric, every cost
    over `floor`): (dist, reached, back) - back(v) gives the path from a to v ([] when not
    reached). Dijkstra for the distances
    (stopping at b when given); each step of a path back to a then goes to the lowest-index
    neighbour whose distance + cost comes within `floor` of the node's own (two costs that agree
    to the float noise of the model's scale are a tie), so the path never depends on the last
    bits of the coordinates or on the order the heap met equal costs."""
    dist = np.full(n, np.inf)
    prev = np.full(n, -1, np.int64)
    done = np.zeros(n, bool)
    dist[a] = 0.0
    heap = [(0.0, a)]
    while heap:
        d, u = heapq.heappop(heap)
        if done[u]:
            continue
        done[u] = True
        if u == b:
            break
        for v, c in nbrs(u):
            nd = d + c
            if nd < dist[v]:
                dist[v] = nd
                prev[v] = u
                heapq.heappush(heap, (nd, v))

    def back(v: int) -> list:
        if not done[v]:
            return []
        out = [v]
        seen = {v}
        while out[-1] != a:
            w = out[-1]
            cand = [u for u, c in nbrs(w) if done[u] and u not in seen and dist[u] + c <= dist[w] + floor]
            # (a degenerate graph - two points on the same spot - may leave none: the heap's own)
            u = min(cand) if cand else int(prev[w])
            if u < 0 or u in seen:
                return []
            out.append(u)
            seen.add(u)
        return out[::-1]
    return dist, done, back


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

    def snap(self, p: np.ndarray, radius: float, floor: float) -> int:
        """The sharpest vertex within radius of p (ties: the nearer - to `floor` -, then the
        lower id); the nearest vertex when none is that near."""
        d = np.linalg.norm(self.co - p, axis=1)
        near = np.flatnonzero(d <= radius)
        if not len(near):
            return int(_lowest_near_min(d, self.ids, floor))
        cls = np.round(self.vsharp[near] / K.ANGLE_RES)
        near = near[cls == cls.max()]
        return int(near[_lowest_near_min(d[near], self.ids[near], floor)])

    def path(self, a: int, b: int, cost: np.ndarray, floor: float) -> tuple:
        """The cheapest path a -> b: (vertex list, edge list), or ([], []) when there is none.
        Costs within `floor` are a tie, going to the lower local index (the original's vertex
        order)."""
        def nbrs(u):
            s, t = self.adj_s[u], self.adj_s[u + 1]
            return zip(self.adj_v[s:t].tolist(), cost[self.adj_e[s:t]].tolist())
        _dist, _done, back = _shortest(len(self.ids), lambda u: list(nbrs(u)), a, b, floor)
        vs = back(b)
        if len(vs) < 2:
            return [], []
        es = []
        for u, v in zip(vs, vs[1:]):
            s, t = self.adj_s[u], self.adj_s[u + 1]
            k = int(np.flatnonzero(self.adj_v[s:t] == v)[0])
            es.append(int(self.adj_e[s + k]))
        return vs, es


def _smooth_resample(P: np.ndarray, step: float) -> np.ndarray:
    """Two 3-point averages (the ends kept), then points every `step` along it (both ends
    kept). (A traced end that is no crease is dropped afterwards, by the crease test: Line.cropped.)"""
    P = np.asarray(P, np.float64)
    for _r in range(2):
        if len(P) < 3:
            break
        Q = P.copy()
        Q[1:-1] = (P[:-2] + P[1:-1] + P[2:]) / 3.0
        P = Q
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


def _edge_keys(pairs) -> np.ndarray:
    """One int per edge of the original, from its two vertex ids (the lower first)."""
    p = np.sort(np.asarray(pairs, np.int64).reshape(-1, 2), axis=1)
    return (p[:, 0] << 32) + p[:, 1]


def _trace_one(target, a, b, e, src, avoid=None) -> tuple:
    """(line points low space, mean sharpness, graph, the path's edges as the original's vertex
    id pairs) of the cheapest path, or None. avoid: id pairs of edges that cost OTHER_COST x."""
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
        cost[np.isin(_edge_keys(g.ids[g.edges]), _edge_keys(avoid))] *= OTHER_COST
    floor = TIE_E * eh
    va, vb = g.snap(A, SNAP * eh, floor), g.snap(B, SNAP * eh, floor)
    if va == vb:
        return None
    vs, es = g.path(va, vb, cost, floor)
    if len(vs) < 2:
        return None
    sharp = float((g.sharpness(np.asarray(es)) * g.length[es]).sum() / max(g.length[es].sum(), 1e-300))
    P = _smooth_resample(g.co[vs], SAMPLE * eh)
    if flip:
        P = target.reflect(P)
    return target.to_low(P), sharp, g, g.ids[g.edges[np.asarray(es, np.int64)]]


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
    a, b = np.asarray(a, np.float64), np.asarray(b, np.float64)
    first = _trace_one(target, a, b, e, src)
    if first is None:
        return None, None
    P, sharp, g, es = first
    # (its ends that are no crease - from a click that lay off the crease to it - dropped)
    line = Line(P, _crease_samples(target, P, src, e, tol), sharp, src, e).cropped()
    if len(line.pts) < len(P) and int(line.crease.sum()) >= MIN_POINTS:
        # (a click off the crease: traced again between the two ends of its crease, which lie on
        # it - so the line neither ends in the hook where the path from the click turned onto
        # the crease, nor depends on how far off the click was)
        again = _trace_one(target, line.pts[0], line.pts[-1], e, src)
        if again is not None:
            P2, sharp2, _g2, es2 = again
            line2 = Line(P2, _crease_samples(target, P2, src, e, tol), sharp2, src, e).cropped()
            if int(line2.crease.sum()) >= MIN_POINTS:
                P, es, line = P2, es2, line2
                a, b = line.pts[0], line.pts[-1]
    other = None
    second = _trace_one(target, a, b, e, src, avoid=np.asarray(es))
    if second is not None and len(P) > 1:
        # (the second path leaves the clicks with the first and crosses over to its own crease:
        # the other line is its part more than OTHER_AWAY x e from the first, from its first
        # crease sample there to its last - the crossings to the shared clicks are no crease)
        P2 = second[0]
        c2 = _crease_samples(target, P2, src, e, tol)
        apart = K._seg_dist(P2, P[:-1], P[1:]) > OTHER_AWAY * e
        own = np.flatnonzero(c2 & apart)
        if len(own) >= MIN_POINTS:
            Q, cq = P2[own[0]:own[-1] + 1], c2[own[0]:own[-1] + 1]
            share0 = float(line.crease.mean()) if len(line.crease) else 0.0
            away = float(np.mean(K._seg_dist(Q, P[:-1], P[1:])))
            if float(cq.mean()) >= OTHER_SHARP * share0 and away > OTHER_AWAY * e:
                other = Line(Q, cq, float(cq.mean()), src, e).cropped()
                if int(other.crease.sum()) < MIN_POINTS:
                    other = None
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


def _nearest_on_line(Q: np.ndarray, line_pts: np.ndarray, e: float | None = None) -> tuple:
    """Per point: (its nearest point on the line, the distance along the line there). A point as
    near to two places of the line (to TIE_E x e, or TIE x the line's length with no e: a point
    on a symmetric line's axis, or inside a tight turn, as near to both its legs) takes the
    first along the line, so the last bits of a float (the model's scale) never choose."""
    A, B = _segments(line_pts)
    AB = B - A
    L2 = np.maximum((AB * AB).sum(axis=1), 1e-300)
    seg = np.sqrt(L2)
    s0 = np.concatenate([[0.0], np.cumsum(seg)])[:-1]
    floor = TIE_E * e if e else TIE * float(seg.sum())
    out = np.zeros_like(Q)
    s = np.zeros(len(Q))
    for i, q in enumerate(Q):
        t = np.clip(((q - A) * AB).sum(axis=1) / L2, 0.0, 1.0)
        C = A + t[:, None] * AB
        d = np.sqrt(((C - q) ** 2).sum(axis=1))
        j = int(np.flatnonzero(d <= d.min() + floor)[0])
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
    floor = K.FIT_FLOOR * loc.tol          # (two gaps that agree to float noise are the same gap)
    return oa <= max(ob, slack) + floor and ba <= max(bb, slack) + floor and da <= max(db, loc.tol) + floor


def _onto(target: K.Target, z: _Zone, Q: np.ndarray, idx) -> np.ndarray:
    """Points onto their own original: the nearest point within reach (a point on the line is on
    the crease already; this takes off the smoothing's last bit)."""
    idx = np.asarray(idx, np.int64)
    if not len(idx):
        return Q
    h = target.nearest_many(Q, z.fit[idx], K.REACH * z.e)
    return np.where(h.found[:, None], h.co, Q)


def _relax_some(z: _Zone, target: K.Target, P: np.ndarray, which: np.ndarray, rounds: int,
                line: Line | None = None) -> np.ndarray:
    """Smooth on surface's relax (fixtools._relax: crease points slide along their crease only)
    on some of the zone's movable points, each round back onto the original. A point on a crease
    run of the line (within tol of it) that is not on a crease edge stays where it is: a relax
    never takes a point off the crease (one on a crease edge slides along it)."""
    keep = z.inner
    pieces = line.pieces() if line is not None else []
    if pieces:
        free = np.array([len(c) == 0 for c in z.crease_nb], bool)
        which = which & ~((_dist_to(P, pieces) <= z.tol) & free)
    z.inner = keep & which
    try:
        for _r in range(rounds):
            P = T._relax(z, P, T.SMOOTH_STEP)
            P = T._project(z, target, P, z.inner)
    finally:
        z.inner = keep
    return P


def _put_back(z: _Zone, target: K.Target, P0: np.ndarray, P1: np.ndarray, rule) -> tuple:
    """fixtools._put_back on the moves longer than TIE_E x e: a point a relax left where it was
    but for float noise has not moved (judged as moved at one scale and not at another, it would
    change the order and the outcome of the judging, and so the mesh)."""
    still = np.linalg.norm(P1 - P0, axis=1) <= TIE_E * z.e
    return T._put_back(z, target, P0, np.where(still[:, None], P0, P1), rule)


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
    """The zone's edge path nearest a crease run, between the points nearest its two ends (ties
    within TIE_E x e to the lower index, at the ends and along the path)."""
    A, B = _segments(line_pts)
    dist = K._seg_dist(P, A, B)
    reach = PATH_REACH * z.e
    floor = TIE_E * z.e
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
    a = int(used[_lowest_near_min(d0, used, floor)])
    b = int(used[_lowest_near_min(d1, used, floor)])
    if a == b:
        return []
    n = len(P)
    adj: list = [[] for _ in range(n)]
    for (u, v), c in zip(E.tolist(), cost.tolist()):
        adj[u].append((v, c))
        adj[v].append((u, c))
    _dist, _done, back = _shortest(n, lambda u: adj[u], a, b, floor)
    return back(b)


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
    # (each crease run its own path: a stretch of the line that is no crease is left alone)
    paths = [(p, R) for p, R in ((_path(z, R, P0), R) for R in line.pieces()) if len(p) >= 2]
    info = {"followed": (f0, f0), "moved": 0, "put_back": 0, "path": sum(len(p) for p, _R in paths)}
    if not paths:
        return info
    P1 = P0.copy()
    on: list = []
    for path, R in paths:
        mov = [j for j in path if z.inner[j]]
        if mov:
            Q, _s = _nearest_on_line(P0[mov], R, z.e)
            P1[mov] = _onto(target, z, Q, mov)
        on += path
    ring = _rings(z, on, 2) & ~np.isin(np.arange(len(P0)), on)
    P1 = _relax_some(z, target, P1, ring, RING_ROUNDS, line)
    cur, back = _put_back(z, target, P0, P1, _rule_follow)
    cur, back2 = T._bound(z, target, P0, cur, base)
    info["moved"] = z.write(cur)
    info["put_back"] = back + back2
    info["followed"] = (f0, followed(cur, z.faces, pts, tol))
    info["marked"] = sum(_mark(bm, z, cur, list(zip(path, path[1:])), R, tol) for path, R in paths)
    return info


# ----------------------------------------------------------------------------- the tools (through fixtools' gate)

def _fid(bm):
    return bm.faces.layers.int.get(K.ID_LAYER)


def _crease_layer(bm):
    """The forge_crease edge layer of a work copy (made before any element is held: a new layer
    invalidates them)."""
    return bm.edges.layers.bool.get(K.CREASE_ATTR) or bm.edges.layers.bool.new(K.CREASE_ATTR)


def crease_goal(tool, auto: bool = False) -> K.Goal:
    """G7 for Follow crease (6.3, 4) and for Auto fix's crease rungs (L4a / L4b, 5): the line's
    crease points within tol of an edge reach FOLLOWED or rise by FOLLOWED_GAIN, no more bends
    in the wrong place along the line, no dent, bump or fold added (G3 and G5 hold them too).
    With auto, also no finding of any kind on more faces than before (fixkit.face_counts: two
    spots merging into one bigger spot is no finding resolved). A crease rung is kept only for
    the crease it gives an edge line - Auto's own goal (a finding resolved, by its count) is not
    enough: it would keep a slide that follows the crease no better."""
    def check(before, after, m):
        if auto:
            fb, fa = K.face_counts(before), K.face_counts(after)
            if any(fa[k] > fb[k] for k in K.KINDS):
                return False
        else:
            cb, ca = K.counts(before), K.counts(after)
            if any(ca[k] > cb[k] for k in ("dent", "bump", "fold")):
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
    """The line's crease runs resampled every `step` (the stretches between them left out),
    with each new sample's turn radius (the nearest sample's)."""
    QQ, RR = [np.zeros((0, 3))], [np.zeros(0)]
    for a, b in line.runs():
        P, rho = line.pts[a:b], line.rho[a:b]
        seg = np.linalg.norm(np.diff(P, axis=0), axis=1)
        s = np.concatenate([[0.0], np.cumsum(seg)])
        if s[-1] <= 0:
            QQ.append(P.copy())
            RR.append(rho.copy())
            continue
        t = np.linspace(0.0, s[-1], max(2, int(math.ceil(s[-1] / step)) + 1))
        QQ.append(np.column_stack([np.interp(t, s, P[:, k]) for k in range(3)]))
        j = np.clip(np.searchsorted(s, t), 0, len(P) - 1)
        jm = np.clip(j - 1, 0, len(P) - 1)
        RR.append(rho[np.where(np.abs(s[jm] - t) < np.abs(s[j] - t), jm, j)])
    return np.vstack(QQ), np.concatenate(RR)


def _nearest_faces(tree, q, reach: float, floor: float) -> list:
    """Every face of a BVH tree as near to q as the nearest one (to `floor`), within reach: a
    point on the edge two faces share is as near to both - the float noise of the model's scale
    never picks one of them (_along then gives it to that edge)."""
    from mathutils import Vector
    v = Vector(q)
    h = tree.find_nearest(v, reach)
    if h[0] is None:
        return []
    return sorted({int(h[2])} | {int(x[2]) for x in tree.find_nearest_range(v, h[3] + floor)})


def _along(tree, faces_pts: list, q, reach: float, floor: float) -> tuple:
    """Where a line sample lies on some faces (a BVH tree over them; their point index tuples):
    ([the face it lies in], []) - or, when it is as near to two faces as to one (to `floor`: on
    the edge they share), ([], [that edge as a sorted point pair]); at a point several faces
    share, ([], []). The float noise of the model's scale never picks one of the faces."""
    fs = _nearest_faces(tree, q, reach, floor)
    if len(fs) < 2:
        return fs, []
    common = set.intersection(*({(min(a, b), max(a, b)) for a, b in zip(faces_pts[f], faces_pts[f][1:] + faces_pts[f][:1])}
                                for f in fs))
    return [], sorted(common)


def _faces_crossed(z: _Zone, line: Line) -> tuple:
    """Where the line's crease runs go through the zone: ({local face index: the tightest turn
    radius of a sample inside it}, {local point pair: that of a sample on that edge}). A sample
    on the edge two faces share (as near to both, to TIE_E x e) does not cross either: that edge
    is what follows the line there, so the chord rule asks it, not the faces either side, to be
    short enough. (Counting such a sample for both faces makes the slope beside crease_corner's
    rim denser too: 40 against 28 triangle faces, a fan of slivers under the corner, worst
    corner 22 against 25.5 deg - though the cut then passes on 15 of 18 crease shapes against
    11.)"""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    faces: dict = {}
    edges: dict = {}
    if not z.faces:
        return faces, edges
    tree = BVHTree.FromPolygons([Vector(p) for p in z.P0.tolist()], z.faces)
    Q, rho = _dense(line, z.e / 16.0)
    for q, r in zip(Q.tolist(), rho.tolist()):
        fs, es = _along(tree, z.faces, q, 0.5 * z.e, TIE_E * z.e)
        for f in fs:
            faces[f] = min(faces.get(f, math.inf), r)
        for ed in es:
            edges[ed] = min(edges.get(ed, math.inf), r)
    return faces, edges


def _inside_edge(ed, zone: set) -> bool:
    return all(g in zone for g in ed.link_faces) and len(ed.link_faces) == 2


def _project_made(bm, z: _Zone, target: K.Target, line: Line | None = None) -> tuple:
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
    P = _relax_some(z, target, P, ring, RING_ROUNDS, line)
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
        crossed, along = _faces_crossed(z, line)
        zone = set(z.bmfaces)
        want = []
        seen = set()
        cand = [(ed, crossed[f]) for f in sorted(crossed) for ed in z.bmfaces[f].edges]
        cand += [(bm.edges.get((z.bmverts[a], z.bmverts[b])), along[(a, b)]) for a, b in sorted(along)]
        for ed, r in cand:
            if ed is None or ed in seen or not _inside_edge(ed, zone):
                continue
            if ed.calc_length() > float(chord_limit(r, tol)):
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
        P0, P1 = _project_made(bm, z, target, line)
        # (the made points' own place is the flat middle of an edge: judged from there)
        cur, _back = _put_back(z, target, P0, P1, _rule_follow)
        z.write(cur)
    return split


def _sides(z: _Zone, P: np.ndarray, line_pts: np.ndarray, N: np.ndarray | None = None) -> tuple:
    """Per point: (signed distance across the line in the surface - which side it lies on -, its
    distance along the line, whether its nearest line point is inside the line, not at an end).
    N: the surface normal at each point (the zone's own point normals when None: P is then the
    zone's points)."""
    Q, s = _nearest_on_line(P, line_pts, z.e)
    A, B = _segments(line_pts)
    L = float(np.linalg.norm(B - A, axis=1).sum())
    Tn = np.zeros_like(P)
    seg = B - A
    segl = np.linalg.norm(seg, axis=1)
    cum = np.concatenate([[0.0], np.cumsum(segl)])
    j = np.clip(np.searchsorted(cum, s, side="right") - 1, 0, len(seg) - 1)
    Tn = seg[j] / np.maximum(segl[j], 1e-300)[:, None]
    N = z.normals(P) if N is None else N
    side = ((P - Q) * np.cross(Tn, N)).sum(axis=1)
    inside = (s > 1e-9 * L) & (s < L * (1.0 - 1e-9))
    return side, s, inside


def _cut(bm, patch, target, R: np.ndarray, base, size: float, places: dict, e: float) -> dict:
    """Straight chords along one crease run (points R, local edge e): each inner edge of the zone
    it crosses split where it crosses (an end within CUT_END of the crossing slid onto the run
    instead, when its faces keep their shape), the new point onto the run and its original; then
    every two crease points next to each other along the run that share a face joined by one
    straight edge (density.cut_between, carve's own join). Returns {'split', 'slid', 'joined'}."""
    tol = K.TOL_REL * size
    z = _Zone(bm, patch, e, tol, size)
    P = z.P0.copy()
    A, B = _segments(R)
    dist = K._seg_dist(P, A, B)
    NZ = z.normals(P)
    side, s, inside = _sides(z, P, R, NZ)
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
        # (one normal for the whole edge, so its two ends and every point between are judged alike)
        nab = NZ[a] + NZ[b]
        nab = (nab / max(float(np.linalg.norm(nab)), 1e-300))[None]
        ga = _sides(z, P[[a]], R, nab)[0][0]
        gb = _sides(z, P[[b]], R, nab)[0][0]
        if ga * gb >= 0:
            continue
        for _i in range(40):
            mid = 0.5 * (lo + hi)
            q = P[a] + (P[b] - P[a]) * mid
            sm = _sides(z, q[None], R, nab)[0][0]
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
                q, _sv = _nearest_on_line(P[[v]], R, e)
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
        qq, _sq = _nearest_on_line(q[None], R, e)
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
    _q, sc = _nearest_on_line(Pc, R, e)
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
        # (the zone's edges that already lie on the line are its crease edges from the start: the
        # relaxes below slide their points along it, never off it)
        pieces = line.pieces()
        for R in pieces:
            _mark(bm, z0, z0.P0, [tuple(x) for x in z0.edges().tolist()], R, tol)
        split = _denser(bm, patch, target, line, self.base, size, places)
        sl = slide(bm, patch, target, line, self.base, size)
        K.sort_new(bm, places)
        # (each crease run cut on its own: a stretch of the line that is no crease is left alone)
        cut = {"split": 0, "slid": 0, "joined": 0}
        for R in pieces:
            for k, n in _cut(bm, patch, target, R, self.base, size, places, e).items():
                cut[k] += n
            K.sort_new(bm, places)
        z = _Zone(bm, patch, e, tol, size)
        tri = [f for f in z.bmfaces if len(f.verts) > 4]
        if tri:
            bmesh.ops.triangulate(bm, faces=tri, quad_method="BEAUTY", ngon_method="BEAUTY")
        K.sort_new(bm, places)
        # clean triangles (crease edges protected), on the zone as it is now
        T.CleanTriangles(self.base)(bm, _zone_patch(bm, patch), target)
        K.sort_new(bm, places)
        # one more relax, on the points an op made and those of the new line, and two rings round
        # them (crease points slide along their crease only; the rest of the patch stays)
        z = _Zone(bm, patch, e, tol, size)
        wl = bm.verts.layers.int.get(K.WAS_LAYER)
        seeds = [j for j, v in enumerate(z.bmverts) if z.crease_nb[j] or (wl is not None and v[wl] == 0)]
        P1 = _relax_some(z, target, z.P0.copy(), _rings(z, seeds, 2) if seeds else z.inner, RING_ROUNDS, line)
        cur, _back = _put_back(z, target, z.P0, P1, _rule_follow)
        z.write(cur)
        # the faces the cut left with a sharp corner (under SHARP_CORNER): their points and the
        # ring round them relaxed again, each move kept only if their faces get a better shape
        # (Smooth on surface's own rule: within the chord slack of the original, no deeper)
        z = _Zone(bm, patch, e, tol, size)
        m = z.mini(z.P0)
        lo = np.minimum.reduceat(m.angles, m.ls) if len(m.ls) else np.zeros(0)
        sharp = sorted({v for j in np.flatnonzero(lo < SHARP_CORNER).tolist() for v in z.faces[j]})
        if sharp:
            P2 = _relax_some(z, target, z.P0.copy(), _rings(z, sharp, 1), RING_ROUNDS, line)
            cur, _back = _put_back(z, target, z.P0, P2, T._rule_slack)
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


# ----------------------------------------------------------------------------- where the line runs: clicks, selections, findings

FOLLOW_REACH = 1.0      # x e: Follow crease's patch: the faces whose middle lies within this of the line (+ one ring)
LINE_SAME = 0.5         # x e: two traced lines whose points lie this near each other on average are one line


def _run_graph(edge_pairs: np.ndarray, idx) -> dict:
    """Crease points (indices idx) joined where their edges of the original share a vertex."""
    by_vert: dict = {}
    for i in idx:
        for v in edge_pairs[i].tolist():
            by_vert.setdefault(int(v), []).append(int(i))
    adj: dict = {int(i): set() for i in idx}
    for group in by_vert.values():
        for a in group:
            for b in group:
                if a != b:
                    adj[a].add(b)
    return adj


def _walk(co: np.ndarray, adj: dict, s: int, floor: float) -> tuple:
    """Shortest paths along a run from point s: (distance per point reached, back(v): the path
    from s to v), ties within `floor` to the lower index (_shortest)."""
    n = len(co)

    def nbrs(u):
        return [(w, float(np.linalg.norm(co[u] - co[w]))) for w in sorted(adj[u])]
    dist, done, back = _shortest(n, nbrs, s, None, floor)
    return {int(i): float(dist[i]) for i in np.flatnonzero(done)}, back


def _ends(co: np.ndarray, edge_pairs: np.ndarray, idx, floor: float = 0.0) -> tuple:
    """The two ends of a run of crease points (indices idx into co; points next to each other
    share a vertex of the original, edge_pairs): the two points farthest apart along the run (a
    shortest-path diameter; distances within `floor` a tie, to the lower index), so a crease that
    turns (a corner, a U) still gives its own two ends."""
    idx = [int(i) for i in idx]
    if len(idx) < 2:
        return (idx[0], idx[0]) if idx else (None, None)
    adj = _run_graph(edge_pairs, idx)

    def far(s):
        dist, _back = _walk(co, adj, s, floor)
        keys = sorted(dist)
        return keys[_lowest_near_min([-dist[i] for i in keys], keys, floor)]
    a = far(min(idx))
    b = far(a)
    return (a, b) if a <= b else (b, a)


def run_line(target: K.Target, cp: dict, idx, e: float, src: int, tol: float) -> Line | None:
    """A crease run's own line (Auto fix's: the run is known point by point, so it is not traced
    again between its far ends - a corner can lie outside the trace's ellipse): its points in
    order along the run between its two ends (the shortest path along it), smoothed and
    resampled as a traced line is, its samples judged as crease by the same test."""
    idx = [int(i) for i in idx]
    floor = TIE_E * e
    a, b = _ends(cp["co"], cp["edge"], idx, floor)
    if a is None or a == b:
        return None
    _dist, back = _walk(cp["co"], _run_graph(cp["edge"], idx), a, floor)
    path = back(b)
    if len(path) < 2:
        return None
    P = _smooth_resample(cp["co"][path], SAMPLE * e)
    if len(P) < 2:
        return None
    return Line(P, _crease_samples(target, P, src, e, tol), 1.0, src, e).cropped()


def crease_runs(geo: K.Geo, faces, target: K.Target, e: float) -> tuple:
    """The original's sharp creases under some faces, wherever they run (not only where Step 4's
    plan holds the original strictly: Follow crease works where the director points): (crease
    points, fixkit._crease_lines of them). Made faces and points with no fit record are left
    out, as everywhere."""
    fs = [int(f) for f in faces if K.judged(geo, f)]
    cp = K._patch_creases(geo, fs, target, e, where="all")
    return cp, K._crease_lines(geo, fs, cp, geo.tol, e)


def _line_chain(cp: dict, lines: dict, chain) -> list:
    """The whole run of crease points (a 'line' chain: it runs at least one e) holding a cut run."""
    full = K._chains(cp["edge"], np.flatnonzero(lines["line"]))
    first = int(chain[0])
    return next((c for c in full if first in c), list(chain))


def clicks_of(geo: K.Geo, patch: K.Patch, target: K.Target, e: float):
    """Follow crease's two ends for a selection (design 6.3, 1): two selected points are the start
    and the end; with faces or an edge line, the two ends of the selection's strongest crease
    where it leaves the patch (the run with the most points the faces cut across, then the
    longest). (a, b) in low space, or None when the selection holds no crease."""
    if patch.points and len(patch.points) == 2:
        by = geo.vert_by_id()
        a, b = (by.get(int(k)) for k in patch.points)
        if a is not None and b is not None:
            return geo.co[a].copy(), geo.co[b].copy()
    cp, lines = crease_runs(geo, K.patch_faces(geo, patch), target, e)
    full = K._chains(cp["edge"], np.flatnonzero(lines["line"]))
    if not full:
        return None
    best = max(full, key=lambda c: (int(lines["off"][c].sum()), K._extent(cp["co"][c]), -min(c)))
    i, j = _ends(cp["co"], cp["edge"], best, TIE_E * e)
    if i is None or i == j:
        return None
    return cp["co"][i].copy(), cp["co"][j].copy()


def auto_lines(geo: K.Geo, patch: K.Patch, target: K.Target, e: float) -> list:
    """The lines for Auto fix's crease rungs (L4a / L4b): each crease under the patch that its
    faces cut across (a 'crease cut across' run, judged wherever the crease runs: the director
    selected the spot), traced between the two ends of its whole run in the patch. Lines that
    come out the same are kept once. [Line], in the order of their runs."""
    cp, lines = crease_runs(geo, K.patch_faces(geo, patch), target, e)
    out: list = []
    done: set = set()
    for chain in lines["chains"]:
        whole = _line_chain(cp, lines, chain)
        key = tuple(sorted(whole))
        if key in done:
            continue
        done.add(key)
        src = _src_of(geo, cp, whole)
        line = run_line(target, cp, whole, e, src, geo.tol)
        if line is None or int(line.crease.sum()) < MIN_POINTS:
            continue
        if any(_same(line, x, e) for x in out):
            continue
        out.append(line)
    return out


def _src_of(geo: K.Geo, cp: dict, idx) -> int:
    """The fit source most of a run's faces were fitted to."""
    vals = [K.face_source(geo, int(cp["face"][i])) for i in idx]
    return max(sorted(set(vals)), key=lambda s: vals.count(s)) if vals else density.FIT_WHOLE


def _same(a: Line, b: Line, e: float) -> bool:
    if len(a.pts) < 2 or len(b.pts) < 2:
        return False
    d = K._seg_dist(a.pts, b.pts[:-1], b.pts[1:])
    return float(d.mean()) <= LINE_SAME * e


def line_patch(geo: K.Geo, line: Line, e: float, part_word: str = "the body") -> K.Patch | None:
    """Follow crease's patch for a line: the faces whose middle lies within FOLLOW_REACH x e of
    its crease runs, grown by one ring (fixkit.patches: made, kept and unrecorded faces left
    out; the size cap). The island holding most of them; None when the line runs over no face."""
    if len(line.pts) < 2 or not len(geo.faces):
        return None
    d = _dist_to(geo.centres, line.pieces() or [line.pts])
    seeds = np.flatnonzero(d <= FOLLOW_REACH * e).tolist()
    if not seeds:
        return None
    ps = K.patches(geo, seeds=seeds, part_word=part_word)
    if not ps:
        return None
    if len(ps) == 1:
        return ps[0]
    sset = set(int(geo.fid[f]) for f in seeds)
    return max(ps, key=lambda p: (len(sset & set(p.faces)), -min(p.faces) if p.faces else 0))


def local_edge(geo: K.Geo, pts: np.ndarray) -> float:
    """The local edge round some points of the new mesh (the faces whose middle lies within two
    of the median edge of the part: fixkit.e_local)."""
    pts = np.asarray(pts, np.float64).reshape(-1, 3)
    if not len(geo.faces):
        return 0.0
    med = float(np.median(geo.sides)) if len(geo.sides) else 0.0
    d = np.min(np.linalg.norm(geo.centres[:, None, :] - pts[None, :, :], axis=2), axis=1)
    near = np.flatnonzero(d <= 2.0 * med)
    if not len(near):
        near = np.array([int(np.argmin(d))])
    return K.e_local(geo, near.tolist())


# ----------------------------------------------------------------------------- measures and rows

def line_measures(geo: K.Geo, faces, line: Line) -> dict:
    """A line against some faces of the new mesh: the share of its crease points within tol of
    an edge (followed), and how far they lie from the nearest edge on average (model units)."""
    pts = line.points
    E = K._patch_edges(geo, list(faces))
    if not len(pts) or not len(E):
        return {"followed": 0.0 if len(pts) else 1.0, "mean": 0.0, "n": int(len(pts))}
    d = K._seg_dist(pts, geo.co[E[:, 0]], geo.co[E[:, 1]])
    return {"followed": float((d <= geo.tol).mean()), "mean": float(d.mean()), "n": int(len(pts))}


def found_rows(line: Line | None, other: Line | None) -> list:
    """The rows under Follow crease once a line is traced (each at most 44 characters)."""
    if line is None:
        return K.wrap("No crease found between those points.") + K.wrap("Click closer to it, or select across it.")
    rows = K.wrap(f"Crease found: {_mm_len(line.crease_length)} long (orange).")
    if other is not None:
        rows += K.wrap(f"Another one: {_mm_len(other.crease_length)} long (blue).")
    return rows


def _mm_len(x: float) -> str:
    v = 1000.0 * float(x)
    return f"{v:.1f} mm" if v < 100 else f"{v:.0f} mm"


# ----------------------------------------------------------------------------- the manual tool and Auto fix's rungs

def why_not(tried: list) -> list:
    """Plain rows for a crease repair the gate refused (each at most 44 characters): what went
    wrong with the best try, and what the director can do. tried: [(tool, failed gates)]."""
    if not tried:
        return []
    bent = any(t.info.get("followed", (0.0, 0.0))[1] >= FOLLOWED - 1e-9 and
               t.info.get("bends", (0, 0))[1] > t.info.get("bends", (0, 0))[0] for t, _f in tried)
    shape = any(set(f) & {"G3", "G6"} for _t, f in tried)
    if bent:
        why = "Following it bent the faces beside it."
    elif shape:
        why = "Following it left the faces too thin."
    else:
        why = "The faces here could not reach it."
    return K.wrap(why) + K.wrap("Try Follow crease on its two ends.")


def needs_cut(geo: K.Geo, faces, line: Line) -> bool:
    """L4b's condition (design 5): a face the line crosses (or the edge it runs along) has a side
    longer than the chord rule allows for the line's turn there (sqrt(8 rho tol)): straight
    edges that long cannot follow the turn within tol, however the points slide."""
    fs = [int(f) for f in faces]
    if not fs or len(line.pts) < 2:
        return False
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    ids: dict = {}
    polys = []
    for f in fs:
        polys.append([ids.setdefault(int(v), len(ids)) for v in geo.faces[f]])
    inv = np.array(sorted(ids, key=ids.get), np.int64)
    tree = BVHTree.FromPolygons([Vector(geo.co[v]) for v in inv], polys)
    Q, rho = _dense(line, line.e / 16.0)
    sides = np.maximum.reduceat(geo.sides, geo.ls) if len(geo.ls) else np.zeros(0)
    for q, r in zip(Q.tolist(), rho.tolist()):
        if not np.isfinite(r):
            continue
        lim = float(chord_limit(r, geo.tol))
        on, along = _along(tree, polys, q, 0.5 * line.e, TIE_E * line.e)
        if any(float(sides[fs[f]]) > lim for f in on) or \
                any(float(np.linalg.norm(geo.co[inv[a]] - geo.co[inv[b]])) > lim for a, b in along):
            return True
    return False


def crease_rows(place: str, f0: float, f1: float) -> list:
    """'The head: crease followed 85% (was 59%)' - in one row of at most 44 characters, or the
    place on a row of its own when the two do not fit together."""
    what = f"rease followed {round(100 * f1)}% (was {round(100 * f0)}%)"
    if not place:
        return ["C" + what]
    row = f"{place[:1].upper() + place[1:]}: c{what}"
    return [row] if len(row) <= K.PANEL_WIDTH else K.wrap(f"{place[:1].upper() + place[1:]}:")[:1] + ["C" + what]


def changed_rows(changed: tuple) -> list:
    """'14 faces changed, +26 triangles' in one row (the faces beyond the selection named when
    that still fits)."""
    n, beyond, t0, t1 = changed
    dt = t1 - t0
    tri = f", {dt:+d} triangles" if dt else ""
    row = f"{n} face{'' if n == 1 else 's'} changed ({beyond} to blend in){tri}" if beyond else ""
    return [row] if row and len(row) <= K.PANEL_WIDTH else [f"{n} face{'' if n == 1 else 's'} changed{tri}"]


def _place_rows(place: str, m0: dict, m1: dict) -> list:
    return crease_rows(place, m0["followed"], m1["followed"])


def follow(ob, patch: K.Patch | None, target: K.Target, line: Line | None, base=None, place: str = "",
           undo: bool = True) -> T.IslandResult:
    """Follow crease on one island (design 6.3): slide mode first (move-only, no triangles); cut
    mode when the slide does not reach the goal (the line's crease points within tol of an edge
    reach FOLLOWED, or rise by FOLLOWED_GAIN, with no new bend in the wrong place along it, and
    nothing else made worse: G1-G6). Each through the gate on a copy; a refused fix leaves the
    mesh bit for bit as it was. Rows: how much of the crease is followed now and before, how far
    off the original, how many faces changed and the triangles added."""
    res = T.IslandResult()
    res.where = place
    if line is None or patch is None:
        res.rows = found_rows(None, None)
        return res
    if patch.refused:
        res.rows = list(patch.rows)
        return res
    base = base if base is not None else K.base_geo(ob)
    chain = T._Chain(ob, patch, target, base)
    line = line.copy()                      # (its focus is this fix's own)
    try:
        f0 = K.diagnose(chain.before0, patch, target)
        chain.findings = f0
        fb = K.patch_faces(chain.before0, patch)
        if not line.focus(chain.before0, fb):
            chain.abort()
            res.rows = K.wrap(f"{place[:1].upper() + place[1:]}: crease" if place else "This crease") + \
                K.wrap("is followed already: nothing to do.")
            res.rows = K.wrap(" ".join(res.rows))
            res.log = {"followed": [1.0, 1.0], "line": line.as_dict()}
            return res
        m0 = line_measures(chain.before0, fb, line)
        last = None
        tried = []
        for mode, cls in (("slide", Slide), ("cut", Cut)):
            tool = cls(base, line)
            v = chain.step(tool, tool.goal())
            res.verdicts.append((mode, v.ok, list(v.failed)))
            tried.append((tool, list(v.failed)))
            last = v
            if v.ok:
                break
        if not chain.accepted:
            chain.abort()
            res.rows = (K.wrap(f"{place[:1].upper() + place[1:]}: left as it was" if place else "Left as it was")
                        + why_not(tried)[:1] or T._refusal_rows(place, last))
            if len(res.rows) < 2:
                res.rows = T._refusal_rows(place, last)
            res.log = {"failed": [list(x[2]) for x in res.verdicts], "followed": [m0["followed"], m0["followed"]],
                       "line": line.as_dict()}
            return res
        tool, _v = chain.accepted[-1]
        fa = K.patch_faces(chain.geo, chain.patch)
        m1 = line_measures(chain.geo, fa, line)
        off = T._off(chain.before0, fb, chain.geo, fa, target)
        ch = T._changed(chain)
        rows = _place_rows(place, m0, m1)
        rows += K.wrap(f"{T._mm(off[1])} mm off the original (was {T._mm(off[0])} mm)")
        rows += changed_rows(ch)
        res.rows = rows[:4]
        res.log = {"findings": [K.counts(f0), K.counts(chain.findings)], "fit_mm": [1000 * off[0], 1000 * off[1]],
                   "faces_changed": ch[0], "beyond": ch[1], "tris_delta": ch[3] - ch[2],
                   "put_back": tool.info.get("put_back", 0) if tool.name == "crease slide" else
                   tool.info.get("slide", {}).get("put_back", 0),
                   "patch_faces": [int(k) - 1 for k in patch.faces], "topology": bool(tool.topology),
                   "mode": "cut" if tool.topology else "slide", "followed": [m0["followed"], m1["followed"]],
                   "mean": [m0["mean"], m1["mean"]], "line": line.as_dict()}
        chain.commit(undo)
        res.ok = True
        return res
    finally:
        if not chain.tx.done:
            chain.abort()


def _geo_now(ob) -> K.Geo:
    return T._geo_of(ob)


def twin_line(target: K.Target, line: Line) -> Line | None:
    """Both sides: the line reflected across the mirror plane (the two clicks reflected, traced
    on the same kept side: the same line, mirrored), or None when the body is not mirrored or the
    line lies on the middle (its reflection within one e of itself)."""
    if not target.mirrored or line is None or len(line.pts) < 2:
        return None
    tw = line.reflected(target)
    if _same(tw, line, 2.0 * line.e) or float(K._seg_dist(tw.pts, line.pts[:-1], line.pts[1:]).min()) <= line.e:
        return None
    return tw


def follow_fix(ob, target: K.Target, line: Line, base=None, words=None, both_sides: bool = False) -> list:
    """The operator's call for [Use it]: Follow crease along `line` on its own patch, then, with
    both_sides on a mirrored body, along the reflected line on the other side (its own
    transaction and gate: one side failing does not undo the other). One undo copy for the
    call. Returns [IslandResult] (.side 'left' / 'right' / '')."""
    jobs = [line]
    if both_sides:
        tw = twin_line(target, line)
        if tw is not None:
            jobs.append(tw)
    base = base if base is not None else K.base_geo(ob)
    out = []
    undo = True
    for ln in jobs:
        geo = _geo_now(ob)
        p = line_patch(geo, ln, ln.e, part_word=words.part if words else "the body")
        place = words.place(geo, K.patch_faces(geo, p)) if words and p is not None and not p.refused else ""
        side = words.side(geo, K.patch_faces(geo, p)) if words and p is not None and not p.refused else ""
        loc_t = target.local(geo.co[K.patch_verts(geo, p.verts)], K.CROP * (p.e_loc or ln.e)) \
            if p is not None and p.verts else target
        r = follow(ob, p, loc_t, ln, base=base, place=place, undo=undo)
        r.side = side
        if out and out[-1].ok and out[-1].log.get("topology"):
            r.log.pop("patch_faces", None)
        undo = undo and not r.ok
        out.append(r)
    return out


def trace_selection(ob, target: K.Target) -> tuple:
    """Follow crease's first press: the selection's two ends (clicks_of) and the line between
    them on the original, plus the other line. (Line or None, other Line or None, rows)."""
    geo = _geo_now(ob)
    ps = K.patches(geo)
    if not ps or ps[0].refused == "nothing selected":
        return None, None, K.wrap("Select the two points where the crease starts and ends.")
    p = ps[0]
    pts = []
    if p.points and len(p.points) == 2:
        by = geo.vert_by_id()
        pts = [geo.co[by[int(k)]] for k in p.points if int(k) in by]
    e = local_edge(geo, np.array(pts)) if pts else (p.e_loc or K.e_local(geo, K.patch_faces(geo, p)))
    ends = clicks_of(geo, p, target, e)
    if ends is None:
        return None, None, K.wrap("No crease found here: select its two ends.")
    a, b = ends
    src = _src_near(geo, np.vstack([a, b]))
    line, other = trace(target, a, b, e, src, geo.tol)
    if line is None or int(line.crease.sum()) < MIN_POINTS:
        return None, None, found_rows(None, None)
    return line, other, found_rows(line, other)


def _src_near(geo: K.Geo, P: np.ndarray) -> int:
    """The fit source of the points of the new mesh nearest some points (the clicks)."""
    vals = []
    for p in np.asarray(P, np.float64).reshape(-1, 3):
        j = int(np.argmin(np.linalg.norm(geo.co - p, axis=1)))
        if geo.fit[j] != density.FIT_NONE:
            vals.append(int(geo.fit[j]))
    return max(sorted(set(vals)), key=lambda s: vals.count(s)) if vals else density.FIT_WHOLE


def _judged_line(target: K.Target, geo: K.Geo, faces, line: Line) -> Line | None:
    """Auto fix's line for a run (focused): the crease traced between the two ends of its judged
    part (the part the faces cut across, and FOCUS x e beyond: Line.trimmed) as Follow crease
    traces it between two clicks - over the original's sharpest edges, so where the run is a
    band of sharp edges (a groove's floor and its rims) the line keeps to the sharpest; the
    run's own line when the trace finds no crease there."""
    part = line.trimmed().cropped()
    if len(part.pts) < 2 or int(part.crease.sum()) < MIN_POINTS:
        return None
    traced, _other = trace(target, part.pts[0], part.pts[-1], line.e, line.src, geo.tol)
    if traced is not None and int(traced.crease.sum()) >= MIN_POINTS:
        traced.focus(geo, faces)
        return traced
    part.focus(geo, faces)
    return part


def auto_rungs(chain, base, lines: list, res) -> dict:
    """Auto fix's crease rungs (design 5) on a fixtools._Chain, after L0-L3, for each line
    (auto_lines) its faces do not follow yet (under FOLLOWED of its crease points within tol of
    an edge): L4a, the slide (move-only, no triangles); then L4b, the cut, where the crease is
    still under FOLLOWED followed (the design also asks that the faces it crosses be longer than
    the chord rule allows for its turn: here that rule decides where the cut makes them denser
    first, and needs_cut is logged as 'chord'). Each through the gate with the line's own goal
    and no finding on more faces (crease_goal(auto=True)). Returns {'accepted', 'followed':
    (before, after) over all the lines' crease points, 'modes': the rungs accepted}."""
    out = {"accepted": False, "followed": (1.0, 1.0), "modes": [], "lines": len(lines)}
    if not lines:
        return out
    pts_b = pts_a = n = 0
    fb = K.patch_faces(chain.before0, chain.patch0)
    for line in lines:
        line = line.copy()
        if not line.focus(chain.before0, fb):
            continue
        line = _judged_line(chain.target, chain.before0, fb, line)
        if line is None:
            continue
        m_first = line_measures(chain.before0, fb, line)
        fa = K.patch_faces(chain.geo, chain.patch)
        m0 = line_measures(chain.geo, fa, line)
        if m0["followed"] < FOLLOWED:
            tool = Slide(base, line, auto=True)
            v = chain.step(tool, tool.goal())
            res.verdicts.append(("crease slide", v.ok, list(v.failed)))
            out.setdefault("tried", []).append((tool, list(v.failed)))
            if v.ok:
                out["modes"].append("slide")
            fa = K.patch_faces(chain.geo, chain.patch)
            m1 = line_measures(chain.geo, fa, line)
            out.setdefault("chord", []).append(bool(needs_cut(chain.geo, fa, line)))
            # (L4b whenever the slide leaves the crease under FOLLOWED, as the manual tool's cut
            # mode: the chord rule says where it makes the faces denser first; a crease the
            # faces could follow but that runs in a groove narrower than them cannot be slid
            # onto without digging the skin beside it - it needs its own cut edges)
            if m1["followed"] < FOLLOWED:
                tool = Cut(base, line, auto=True)
                v = chain.step(tool, tool.goal())
                res.verdicts.append(("crease cut", v.ok, list(v.failed)))
                out.setdefault("tried", []).append((tool, list(v.failed)))
                if v.ok:
                    out["modes"].append("cut")
        fa = K.patch_faces(chain.geo, chain.patch)
        m_last = line_measures(chain.geo, fa, line)
        k = max(1, m_first["n"])
        pts_b += m_first["followed"] * k
        pts_a += m_last["followed"] * k
        n += k
    out["accepted"] = bool(out["modes"])
    out["followed"] = (pts_b / n, pts_a / n) if n else (1.0, 1.0)
    return out
