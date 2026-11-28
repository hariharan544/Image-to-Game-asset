"""Where the left and the right of a body really differ, measured on the surface itself.

Step 4 makes a body symmetric. Before it mirrors anything, it needs to know where the two
sides already match (those areas can be made exactly symmetric) and where they do not (a
shoulder pad, a broken horn, a sash, a ponytail swept to one side, a sword in one hand).
This module measures that, with no part detector and no names:

  - fit_plane: where the mirror plane is (offset and a turn about the vertical), and whether
    the body has one at all;
  - shells: every separate piece of the mesh, inside the body (buried), poking through it
    (crossing), resting on it (touching) or apart from it (loose), and whether it is its own
    mirror image, has a twin, or is one-sided;
  - field: for sample points all over the surface, how far the mirror image of the point lies
    from the surface (d), whether it sticks out past the other side or sinks into it (s), the
    body's own noise floor, and the tolerance below which a difference is noise (tau_keep);
    also the same with the body's skew taken out (an AI mesh's sides shifted a few
    millimetres against each other), where a one-sided bump the skew hides shows;
  - islands: the connected areas that differ, each with its side, size, depth, where it is,
    its counterpart on the other side and its class (an add-on on one side, a posed pair, a
    pair that differs, off-centre on the middle, a loose piece), and whether it is big enough
    to matter at the chosen triangle budget ('faint' islands, seen only with the skew taken
    out, are kept as modelled but never significant).

What it cannot see (measured on the zoo humanoid, 2 m^2, a one-sided bump 6 cm across, its
mesh's edges 0.6 finest quad edges long): on a clean surface a bump is an island from 8-12 mm
(it must reach 1.5 tau_keep, and tau_keep is at least half the finest quad edge, 5.5 mm
here). On an AI-like surface whose sides are also shifted 2-4 mm against each other (zoo
'+ain'), facing front or back a bump is significant from 8 mm; facing sideways, where the
skew shows, from 8 mm where the skew shifts it further out (a hip), from 16 mm on the flanks
(kept as modelled, a faint island, from 4 mm on one of them), and not up to 20 mm where the
skew shifts the sides the other way by about 8 mm (a thigh: kept faint from 12 mm). A 3 mm relief is below
tau_keep and is no island at all: the plan's tolerance, not a gap in the measure. Islands
are closed and opened by about one finest quad edge, so the same holds on meshes finer or
coarser than the zoo's - down to edges about as long as the finest quad edge (measured at
0.6 and 1.2); a mesh coarser than the finest export target cannot hold a bump 6 cm across.

Principles:
  - Every threshold is a ratio of a measured size: the body's area, its own noise floor, the
    quad size of the finest export target, the local thickness. The same body at x0.01 or x100
    gives the same islands; so does the same body turned a few degrees about the vertical.
  - The field does not depend on the budget. Only an island's significance does.
  - Sampling and every choice are deterministic: cells are picked by position, ties go to the
    lowest index, and no set or dict order decides a result.
  - Pure numpy on arrays. Inside Blender, nearest points and rays come from mathutils' BVH;
    without Blender, the same queries run on a grid of triangles (for tests on built meshes).
    Both give the same answers.
  - When unsure, report less difference: a sample whose mirror image cannot be told from
    noise is a match.

Conventions: Z is up, the character faces -Y, its left is +X. Inputs are a Blender mesh or a
Surface built from arrays (V, faces).
"""

from __future__ import annotations

import math

import numpy as np

# ----------------------------------------------------------------------------- measures
PLANE_SAMPLES = 4000      # the plane is fitted on about this many points spread over the surface
PLANE_COARSE = 4          # ... its coarse search on every 4th of them
PLANE_SHIFT = 0.03        # the plane is looked for within this share of the body's size from x = 0
PLANE_YAW = math.radians(8.0)   # ... turned at most this much about the vertical
PLANE_FINE = 0.25         # the coarse search stops at a quarter of the finest quad edge
PLANE_EXACT = 1e-6        # a mirror image within this share of the size of the surface matches it exactly
PLANE_STILL = 1e-3        # the refinement stops once a step moves the image less than this share of a quad edge
PLANE_TURN_GAIN = 0.01    # a turn is made only where it makes 1% more of the surface match
PLANE_REACH = 2.0         # the refinement's weights reach 0 at a difference of 2 finest quad edges,
NARROW = 2.0              # ... then at twice the plane's largest noise level, where that is less
PLANE_NARROW_STOP = 0.9   # ... until a narrowing step changes the reach by under a tenth
NO_PLANE = 0.5            # below this share of matched surface the body has no mirror plane
FIELD_SAMPLES = 200_000   # the field is measured on about this many points spread over the surface
NORMAL_AGREE = 0.3        # a mirror image facing another way than the surface it lands on is no match
NOISE_PCT = 80            # the noise floor is the median distance of the closer 80% of the samples
NOISE_TIMES = 3.0         # below this many noise floors a difference is noise
NOISE_CAP = 2.0           # ... but a difference deeper than 2 finest quad edges is never noise
AXIS_FACING = 0.7         # the noise floor along an axis is measured where the surface faces it...
AXIS_SHARE = 0.01         # ... on at least 1% of the samples (and 50)
AXIS_MIN = 50
SHIFT_EDGES = 8.0         # the skew is measured as the median shift over cubes 8 finest quad edges across,
SHIFT_FILL = 0.1          # ... each holding at least a tenth of the samples a flat patch across it would
EXPORT_QUADS = 15000      # the finest export target (Unreal, 30k triangles) in quads
KEEP_EDGE = 0.5           # a difference half the finest quad edge deep is worth keeping
KEEP_THICK = 0.25         # ... on a thin part, a quarter of its thickness
SEED_F = 1.5              # an island starts where the difference is 1.5 tolerances...
GROW_F = 0.75             # ... and grows while it is more than 0.75 of one
CLOSE_EDGES = 1.0         # islands are closed, then opened, by about one finest quad edge (in whole rings
                          # of the mesh's edges, at least one: 1-2 rings on the zoo's meshes)
MIN_EDGES = 2.0           # an island is at least (2 e_ref)^2 in area
SIG_EDGE = 0.5            # significant at a budget: deeper than half its quad edge...
SIG_AREA = 4.0            # ... and at least 4 of its quads in area
FOOT_EDGES = 2.0          # an island's footprint: points within 2 median edges of its mirror image
PAIR_SHARE = 0.3          # two islands pair when one's footprint covers 30% of the other,
PAIR_CENTRE = 0.5         # ... or their middles mirror within half the longer one's length
TUBE_RIM = 1.5            # the end of a part: the surface 1.5 island lengths around it is a tube wall,
TUBE_WALL = 0.25          # ... facing across the island (mean squared cosine at most this),
TUBE_THIN = 0.5           # ... and thinner than half the trunk (the part map's core rule)
TRUNK_SAMPLES = 2000      # the trunk's thickness is measured on about this many points
POSED_TOL = 0.25          # a posed pair: area, length and thickness within 25%
SHELL_SAMPLES = 200       # a shell is tested on at most this many points
SHELL_EDGES = 2.0         # a shell closer than 2 median edges to the body touches it
SHELL_SURE = 0.02         # a shell is buried when no more than 2% of it is outside, crossing above 2% in
PAIRS = 1_000_000         # the numpy engine checks at most this many (point, triangle) pairs at once
PARITY_STEP = 1e-6        # a parity ray steps this share of the size past each hit
THICK_REACH = 4.0         # thickness is measured up to 4 finest quad edges (enough for tau_keep)
_RAYS = ((0.37, 0.53, 0.76), (-0.61, 0.29, -0.73), (0.12, -0.95, 0.28))   # parity rays (no axis)


# ----------------------------------------------------------------------------- arrays

def _unit_rows(a: np.ndarray) -> np.ndarray:
    ln = np.linalg.norm(a, axis=1, keepdims=True)
    return np.divide(a, ln, out=np.zeros_like(a), where=ln > 0)


def _fan(faces) -> tuple:
    """Triangles (fan from each face's first corner) and each triangle's face."""
    T, owner = [], []
    for i, f in enumerate(faces):
        f = [int(v) for v in f]
        for j in range(1, len(f) - 1):
            T.append((f[0], f[j], f[j + 1]))
            owner.append(i)
    return np.array(T, np.int64).reshape(-1, 3), np.array(owner, np.int64)


def _face_edges(faces) -> np.ndarray:
    e = set()
    for f in faces:
        f = [int(v) for v in f]
        for a, b in zip(f, f[1:] + f[:1]):
            e.add((min(a, b), max(a, b)))
    return np.array(sorted(e), np.int64).reshape(-1, 2)


class Surface:
    """A mesh as arrays, measured once: positions V, triangles T, edges, normals per triangle
    and per vertex (area-weighted), area per vertex, the total area, the size (largest side of
    the box) and the median edge. `engine` answers nearest-point and ray queries."""

    def __init__(self, V, T, edges=None, engine: str = "auto"):
        self.V = np.ascontiguousarray(np.asarray(V, np.float64).reshape(-1, 3))
        self.T = np.ascontiguousarray(np.asarray(T, np.int64).reshape(-1, 3))
        self.n = len(self.V)
        if edges is None:
            e = np.sort(np.concatenate([self.T[:, [0, 1]], self.T[:, [1, 2]], self.T[:, [2, 0]]]), axis=1)
            edges = np.unique(e, axis=0) if len(e) else np.zeros((0, 2), np.int64)
        self.ev = np.asarray(edges, np.int64).reshape(-1, 2)
        A, B, C = self.V[self.T[:, 0]], self.V[self.T[:, 1]], self.V[self.T[:, 2]]
        cr = np.cross(B - A, C - A)
        self.FA = 0.5 * np.linalg.norm(cr, axis=1)
        self.FN = _unit_rows(cr)
        vn = np.zeros((self.n, 3))
        for k in range(3):
            np.add.at(vn, self.T[:, k], cr)
        self.VN = _unit_rows(vn)
        self.VA = np.bincount(self.T.ravel(), weights=np.repeat(self.FA / 3.0, 3), minlength=self.n)
        self.area = float(self.FA.sum())
        self.size = float((self.V.max(axis=0) - self.V.min(axis=0)).max()) if self.n else 1.0
        if len(self.ev):
            self.edge = float(np.median(np.linalg.norm(self.V[self.ev[:, 0]] - self.V[self.ev[:, 1]], axis=1)))
        else:
            self.edge = 0.0
        self.engine_kind = engine
        self._engine = None

    @classmethod
    def from_mesh(cls, me, engine: str = "auto") -> "Surface":
        """The Blender mesh's arrays (its own loop triangles and edges)."""
        n = len(me.vertices)
        co = np.empty(n * 3, np.float32)
        me.vertices.foreach_get("co", co)
        me.calc_loop_triangles()
        T = np.empty(len(me.loop_triangles) * 3, np.int32)
        me.loop_triangles.foreach_get("vertices", T)
        ev = np.empty(len(me.edges) * 2, np.int32)
        me.edges.foreach_get("vertices", ev)
        return cls(co.reshape(-1, 3), T.reshape(-1, 3), ev.reshape(-1, 2), engine)

    @classmethod
    def from_faces(cls, V, faces, engine: str = "auto") -> "Surface":
        """From positions and a list of faces (any number of corners each)."""
        T, _ = _fan(faces)
        return cls(V, T, _face_edges(faces), engine)

    @property
    def engine(self):
        if self._engine is None:
            self._engine = _make_engine(self.V, self.T, self.engine_kind)
        return self._engine


def surface(me) -> Surface:
    """A Surface for a Blender mesh, or the Surface itself."""
    return me if isinstance(me, Surface) else Surface.from_mesh(me)


def voxel_sample(V: np.ndarray, area: float, count: int, mask=None) -> tuple:
    """About `count` points spread evenly over a surface of that area: the space is cut into
    cubes of side sqrt(area / count) and each cube that holds vertices gives one, the vertex
    nearest its centre (ties: the lowest point by x, y, z, then the lowest index - never the
    order the vertices came in). Returns (sample vertex indices, ascending; for every vertex
    the position of its cube's sample in that list, -1 outside `mask`)."""
    V = np.asarray(V, np.float64)
    idx = np.arange(len(V)) if mask is None else np.nonzero(mask)[0]
    owner = np.full(len(V), -1, np.int64)
    if not len(idx):
        return np.zeros(0, np.int64), owner
    P = V[idx]
    lo = P.min(axis=0)
    # (a piece with no area: cubes no smaller than a billionth of its spread, not a division by 0)
    cell = max(math.sqrt(max(area, 0.0) / max(count, 1)), 1e-9 * float((P.max(axis=0) - lo).max()), 1e-300)
    q = np.floor((P - lo) / cell).astype(np.int64)
    dims = q.max(axis=0) + 1
    if float(dims[0]) * float(dims[1]) * float(dims[2]) < 2.0 ** 62:
        key = (q[:, 0] * dims[1] + q[:, 1]) * dims[2] + q[:, 2]
    else:                                            # (a huge, thin spread of cubes)
        key = np.unique(q, axis=0, return_inverse=True)[1].ravel()
    dc = ((P - (lo + (q + 0.5) * cell)) ** 2).sum(axis=1)
    order = np.lexsort((idx, P[:, 2], P[:, 1], P[:, 0], dc, key))
    ks = key[order]
    first = np.ones(len(order), bool)
    first[1:] = ks[1:] != ks[:-1]
    cube = np.cumsum(first) - 1
    pick = idx[order[first]]
    rank = np.argsort(pick, kind="stable")           # samples ascending by vertex index
    pos = np.empty(len(pick), np.int64)
    pos[rank] = np.arange(len(pick))
    owner[idx[order]] = pos[cube]
    return pick[rank], owner


def components(n: int, ev: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Connected pieces of the masked vertices along the edges: each masked vertex gets the
    lowest vertex index of its piece, the others -1."""
    from .appendages import _components
    keep = mask[ev[:, 0]] & mask[ev[:, 1]]
    lab = _components(n, ev[keep, 0], ev[keep, 1])
    return np.where(mask, lab, -1)


def dilate(mask: np.ndarray, ev: np.ndarray, rings: int) -> np.ndarray:
    m = mask.copy()
    for _ in range(rings):
        grow = m[ev[:, 0]] | m[ev[:, 1]]
        m[ev[grow, 0]] = True
        m[ev[grow, 1]] = True
    return m


def erode(mask: np.ndarray, ev: np.ndarray, rings: int) -> np.ndarray:
    return ~dilate(~mask, ev, rings)


# ----------------------------------------------------------------------------- queries

def _closest_on_tris(P, A, B, C):
    """Closest point to each P on the triangle (A, B, C) of its row (Ericson's regions)."""
    ab, ac, ap = B - A, C - A, P - A
    d1, d2 = (ab * ap).sum(1), (ac * ap).sum(1)
    bp = P - B
    d3, d4 = (ab * bp).sum(1), (ac * bp).sum(1)
    cp = P - C
    d5, d6 = (ab * cp).sum(1), (ac * cp).sum(1)
    va = d3 * d6 - d5 * d4
    vb = d5 * d2 - d1 * d6
    vc = d1 * d4 - d3 * d2
    den = va + vb + vc
    with np.errstate(divide="ignore", invalid="ignore"):
        v = np.where(den != 0, vb / den, 0.0)
        w = np.where(den != 0, vc / den, 0.0)
        out = A + v[:, None] * ab + w[:, None] * ac            # inside the face
        # edges
        m = (vc <= 0) & (d1 >= 0) & (d3 <= 0)
        t = np.where(m, d1 / np.where(d1 - d3 != 0, d1 - d3, 1), 0)
        out[m] = (A + t[:, None] * ab)[m]
        m2 = (vb <= 0) & (d2 >= 0) & (d6 <= 0)
        t = np.where(m2, d2 / np.where(d2 - d6 != 0, d2 - d6, 1), 0)
        out[m2] = (A + t[:, None] * ac)[m2]
        m3 = (va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0)
        t = np.where(m3, (d4 - d3) / np.where((d4 - d3) + (d5 - d6) != 0, (d4 - d3) + (d5 - d6), 1), 0)
        out[m3] = (B + t[:, None] * (C - B))[m3]
    # corners last (they win over the edge tests they also pass)
    out[(d1 <= 0) & (d2 <= 0)] = A[(d1 <= 0) & (d2 <= 0)]
    mb = (d3 >= 0) & (d4 <= d3)
    out[mb] = B[mb]
    mc = (d6 >= 0) & (d5 <= d6)
    out[mc] = C[mc]
    return out


def _barycentric(P, A, B, C):
    """Barycentric weights of points P (on or near) the triangles of their rows."""
    v0, v1, v2 = B - A, C - A, P - A
    d00, d01, d11 = (v0 * v0).sum(1), (v0 * v1).sum(1), (v1 * v1).sum(1)
    d20, d21 = (v2 * v0).sum(1), (v2 * v1).sum(1)
    den = d00 * d11 - d01 * d01
    with np.errstate(divide="ignore", invalid="ignore"):
        v = np.where(den != 0, (d11 * d20 - d01 * d21) / den, 1 / 3)
        w = np.where(den != 0, (d00 * d21 - d01 * d20) / den, 1 / 3)
    return np.stack([1 - v - w, v, w], axis=1)


def _ray_tris(O, D, A, B, C, tmin: float):
    """Distance along each ray (O, D) to the triangle of its row, inf where it misses."""
    e1, e2 = B - A, C - A
    p = np.cross(D, e2)
    det = (e1 * p).sum(1)
    ok = np.abs(det) > 1e-300
    inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
    s = O - A
    u = (s * p).sum(1) * inv
    q = np.cross(s, e1)
    v = (D * q).sum(1) * inv
    t = (e2 * q).sum(1) * inv
    hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > tmin)
    return np.where(hit, t, np.inf)


def _ranges(starts, ends):
    """Every index in [starts[i], ends[i]) with i: (item, index), flattened."""
    c = np.maximum(ends - starts, 0)
    tot = int(c.sum())
    item = np.repeat(np.arange(len(c)), c)
    off = np.repeat(np.cumsum(c) - c, c)
    return item, np.repeat(starts, c) + (np.arange(tot) - off)


class _GridEngine:
    """Nearest points and rays in plain numpy: the triangles filed on cubes (each in every cube
    its box overlaps). A query looks in the 27 cubes around it; one whose answer lies farther
    than a cube is asked again on cubes twice the size, so every answer is the true nearest
    point."""

    def __init__(self, V, T):
        self.V, self.T = V, T
        self.A, self.B, self.C = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
        self.tmin = np.minimum(np.minimum(self.A, self.B), self.C)
        self.tmax = np.maximum(np.maximum(self.A, self.B), self.C)
        self.lo = V.min(axis=0) if len(V) else np.zeros(3)
        span = float((V.max(axis=0) - V.min(axis=0)).max()) if len(V) else 1.0
        # cubes about 2 triangles across (by mean area: a few slivers do not shrink them)
        mean_area = 0.5 * float(np.linalg.norm(np.cross(self.B - self.A, self.C - self.A), axis=1).mean()) \
            if len(T) else 1.0
        self.cell0 = max(2.0 * math.sqrt(2.0 * mean_area), 1e-9 * max(span, 1e-300))
        self.span = max(span, self.cell0)
        self.grids: dict = {}
        self.scale = max(span, 1e-300)

    def _grid(self, cell: float):
        if cell not in self.grids:
            qlo = np.floor((self.tmin - self.lo) / cell).astype(np.int64)
            qhi = np.floor((self.tmax - self.lo) / cell).astype(np.int64)
            n = qhi - qlo + 1
            cnt = n.prod(axis=1)
            tri = np.repeat(np.arange(len(self.T)), cnt)
            k = np.arange(int(cnt.sum())) - np.repeat(np.cumsum(cnt) - cnt, cnt)
            nn = n[tri]
            ix = qlo[tri, 0] + k // (nn[:, 1] * nn[:, 2])
            iy = qlo[tri, 1] + (k // nn[:, 2]) % nn[:, 1]
            iz = qlo[tri, 2] + k % nn[:, 2]
            key = self._key(np.stack([ix, iy, iz], axis=1))
            o = np.argsort(key, kind="stable")
            self.grids[cell] = (key[o], tri[o])
        return self.grids[cell]

    @staticmethod
    def _key(q):
        q = q + 2 ** 20
        return (q[:, 0] << 42) | (q[:, 1] << 21) | q[:, 2]

    def _ranges27(self, Q, cell: float):
        """For each query, the index ranges of the triangles in the 27 cubes around it."""
        keys, _tris = self._grid(cell)
        q = np.floor((Q - self.lo) / cell).astype(np.int64)
        A, B = [], []
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    k = self._key(q + np.array([dx, dy, dz]))
                    A.append(np.searchsorted(keys, k, "left"))
                    B.append(np.searchsorted(keys, k, "right"))
        return np.stack(A, 1), np.stack(B, 1)

    def _batches(self, Q, cell: float):
        """Queries in batches of at most PAIRS candidate (query, triangle) pairs: (positions,
        query of each pair, triangle of each pair)."""
        _keys, tris = self._grid(cell)
        A, B = self._ranges27(Q, cell)
        cnt = (B - A).sum(1)
        start = 0
        while start < len(Q):
            stop = start + 1 + int(np.searchsorted(np.cumsum(cnt[start + 1:]), PAIRS - cnt[start], "right"))
            it, pos = _ranges(A[start:stop].ravel(), B[start:stop].ravel())
            it, tr = it // 27, tris[pos]
            key = np.unique(it * len(self.T) + tr)        # (a triangle filed in several of the cubes: once)
            yield np.arange(start, stop), key // len(self.T), key % len(self.T)
            start = stop

    def nearest(self, Q, limit: float | None = None, exact: bool = True):
        Q = np.asarray(Q, np.float64).reshape(-1, 3)
        best = np.full(len(Q), np.inf)
        bt = np.full(len(Q), -1, np.int64)
        bp = np.zeros_like(Q)
        todo = np.arange(len(Q))
        cell = self.cell0
        while len(todo) and len(self.T):
            for sel, it, tr in self._batches(Q[todo], cell):
                if not len(it):
                    continue
                sel = todo[sel]
                cp = _closest_on_tris(Q[sel][it], self.A[tr], self.B[tr], self.C[tr])
                d = np.linalg.norm(Q[sel][it] - cp, axis=1)
                o = np.lexsort((tr, d, it))                  # per query: nearest, then lowest triangle
                it, d, tr, cp = it[o], d[o], tr[o], cp[o]
                first = np.ones(len(it), bool)
                first[1:] = it[1:] != it[:-1]
                g = sel[it[first]]
                better = d[first] < best[g]
                g = g[better]
                best[g] = d[first][better]
                bt[g] = tr[first][better]
                bp[g] = cp[first][better]
            todo = todo[~(best[todo] <= cell)]
            if cell > 4 * self.span or (limit and not exact and cell > limit):
                break
            cell *= 2.0
        if limit and not exact:
            far = best > limit
            best[far], bt[far] = np.inf, -1
        return bp, bt, best

    def ray_first(self, O, D, limit: float, tris: bool = False):
        """Distance to the first triangle along each ray within `limit` (inf: none); with tris,
        also that triangle (-1: none; ties: the lowest). The rays march in steps of one cube:
        each step looks only at the triangles in the 27 cubes around the step's middle (a
        triangle the step crosses lies within half a cube of it)."""
        O = np.asarray(O, np.float64).reshape(-1, 3)
        D = np.asarray(D, np.float64).reshape(-1, 3)
        out = np.full(len(O), np.inf)
        hit = np.full(len(O), -1, np.int64)
        if not len(O) or not len(self.T):
            return (out, hit) if tris else out
        h = cell = self.cell0
        active = np.arange(len(O))
        t0 = 0.0
        while len(active) and t0 < limit:
            t1 = min(t0 + h, limit)
            mid = O[active] + D[active] * (0.5 * (t0 + t1))
            for sel, it, tr in self._batches(mid, cell):
                if not len(it):
                    continue
                g = active[sel][it]
                t = _ray_tris(O[g], D[g], self.A[tr], self.B[tr], self.C[tr], 0.0)
                t = np.where((t >= t0) & (t <= t1), t, np.inf)
                o = np.lexsort((tr, t, g))                   # per ray: nearest, then lowest triangle
                g, t, tr = g[o], t[o], tr[o]
                first = np.ones(len(g), bool)
                first[1:] = g[1:] != g[:-1]
                g, t, tr = g[first], t[first], tr[first]
                better = t < out[g]
                out[g[better]] = t[better]
                hit[g[better]] = tr[better]
            active = active[~np.isfinite(out[active])]
            t0 = t1
        return (out, hit) if tris else out

    def ray_crossings(self, O, D):
        """How many times each ray (O, D) crosses the surface (hits at the same distance once)."""
        O = np.asarray(O, np.float64).reshape(-1, 3)
        D = np.asarray(D, np.float64).reshape(-1, 3)
        out = np.zeros(len(O), np.int64)
        m = len(self.T)
        step = max(1, PAIRS // max(m, 1))
        for c0 in range(0, len(O), step):
            k = len(O[c0:c0 + step])
            t = _ray_tris(np.repeat(O[c0:c0 + step], m, 0), np.repeat(D[c0:c0 + step], m, 0),
                          np.tile(self.A, (k, 1)), np.tile(self.B, (k, 1)), np.tile(self.C, (k, 1)), 0.0)
            t = t.reshape(k, m)
            for i in range(k):
                h = np.sort(t[i][np.isfinite(t[i])])
                if len(h):
                    out[c0 + i] = 1 + int((np.diff(h) > 2 * PARITY_STEP * self.scale).sum())
        return out


class _BVHEngine:
    """The same queries on mathutils' BVH tree (inside Blender)."""

    def __init__(self, V, T):
        from mathutils.bvhtree import BVHTree
        self.V, self.T = V, T
        self.tree = BVHTree.FromPolygons(V.tolist(), T.tolist(), all_triangles=True) if len(T) else None
        self.scale = float((V.max(axis=0) - V.min(axis=0)).max()) if len(V) else 1.0

    def nearest(self, Q, limit: float | None = None, exact: bool = True):
        Q = np.asarray(Q, np.float64).reshape(-1, 3)
        bp = np.zeros_like(Q)
        bt = np.full(len(Q), -1, np.int64)
        best = np.full(len(Q), np.inf)
        if self.tree is None:
            return bp, bt, best
        fn = self.tree.find_nearest
        QL = Q.tolist()
        todo = range(len(Q))
        for lim in ([limit] if limit else []) + ([None] if exact or not limit else []):
            miss = []
            for i in todo:
                h = fn(QL[i]) if lim is None else fn(QL[i], lim)
                if h[0] is None:
                    miss.append(i)
                else:
                    bp[i] = h[0]
                    bt[i] = h[2]
                    best[i] = h[3]
            todo = miss
        return bp, bt, best

    def ray_first(self, O, D, limit: float, tris: bool = False):
        O = np.asarray(O, np.float64).reshape(-1, 3)
        D = np.asarray(D, np.float64).reshape(-1, 3)
        out = np.full(len(O), np.inf)
        hit = np.full(len(O), -1, np.int64)
        if self.tree is None:
            return (out, hit) if tris else out
        rc = self.tree.ray_cast
        for i, (o, d) in enumerate(zip(O.tolist(), D.tolist())):
            h = rc(o, d, limit)
            if h[0] is not None:
                out[i] = h[3]
                hit[i] = h[2]
        return (out, hit) if tris else out

    def ray_crossings(self, O, D):
        from mathutils import Vector
        O = np.asarray(O, np.float64).reshape(-1, 3)
        D = np.asarray(D, np.float64).reshape(-1, 3)
        out = np.zeros(len(O), np.int64)
        if self.tree is None:
            return out
        eps = PARITY_STEP * self.scale                 # (above the tree's float precision)
        rc = self.tree.ray_cast
        for i, (o, d) in enumerate(zip(O.tolist(), D.tolist())):
            o, d = Vector(o), Vector(d)
            n = 0
            for _ in range(4096):
                h = rc(o, d)
                if h[0] is None:
                    break
                if n == 0 or h[3] > 2 * eps:          # (the same face met again right away: once)
                    n += 1
                o = h[0] + d * eps
            out[i] = n
        return out


def _make_engine(V, T, kind: str):
    if kind == "auto":
        try:
            import mathutils.bvhtree  # noqa: F401
            kind = "bvh"
        except ImportError:
            kind = "numpy"
    return _BVHEngine(V, T) if kind == "bvh" else _GridEngine(V, T)


def _hit_normals(S: Surface, H, tri):
    """The surface's smooth normal at each hit (its triangle's vertex normals, interpolated):
    on a sharp edge it is the edge's own normal, not one face's."""
    ok = tri >= 0
    out = np.zeros_like(H)
    if ok.any():
        t = S.T[tri[ok]]
        b = _barycentric(H[ok], S.V[t[:, 0]], S.V[t[:, 1]], S.V[t[:, 2]])
        n = (b[:, :1] * S.VN[t[:, 0]] + b[:, 1:2] * S.VN[t[:, 1]] + b[:, 2:] * S.VN[t[:, 2]])
        n = _unit_rows(n)
        bad = np.linalg.norm(n, axis=1) == 0
        n[bad] = S.FN[tri[ok]][bad]
        out[ok] = n
    return out


def thickness(S: Surface, idx, limit: float) -> np.ndarray:
    """Shape diameter at the given vertices, as parts.thickness measures it: the median distance
    a cone of 5 inward rays travels before it meets the surface again (rays that meet nothing
    within `limit` count as limit)."""
    idx = np.asarray(idx, np.int64)
    out = np.full(len(idx), float(limit))
    if not len(idx) or not len(S.T):
        return out
    n = -S.VN[idx]
    ok = np.linalg.norm(n, axis=1) > 0
    ref = np.where(np.abs(n[:, 2:3]) < 0.9, [[0.0, 0.0, 1.0]], [[1.0, 0.0, 0.0]])
    a = _unit_rows(np.cross(n, ref))
    b = np.cross(n, a)
    dirs = np.stack([n, n + 0.45 * a, n - 0.45 * a, n + 0.45 * b, n - 0.45 * b], axis=1)
    dirs = dirs / np.maximum(np.linalg.norm(dirs, axis=2, keepdims=True), 1e-300)
    orig = S.V[idx] + n * (1e-5 * S.size)
    hits = S.engine.ray_first(np.repeat(orig, 5, 0), dirs.reshape(-1, 3), limit).reshape(-1, 5)
    hits = np.minimum(hits, limit)
    out[ok] = np.median(hits[ok], axis=1)
    return out


# ----------------------------------------------------------------------------- the mirror plane

def _plane_matrix(x0: float, yaw: float, pivot_y: float) -> np.ndarray:
    """World to mirror frame: the plane through (x0, pivot_y) turned by yaw about Z becomes
    x = 0; the pivot's y stays where it is."""
    c, s = math.cos(yaw), math.sin(yaw)
    R = np.array([[c, s, 0.0], [-s, c, 0.0], [0.0, 0.0, 1.0]])           # turn by -yaw
    M = np.eye(4)
    M[:3, :3] = R
    M[:3, 3] = -R @ np.array([x0, pivot_y, 0.0]) + np.array([0.0, pivot_y, 0.0])
    return M


def to_frame(V, plane: dict) -> np.ndarray:
    """Points in the mirror frame of a plane from fit_plane (the plane is x = 0 there)."""
    M = np.asarray(plane["matrix"], np.float64)
    return np.asarray(V, np.float64) @ M[:3, :3].T + M[:3, 3]


def from_frame(V, plane: dict) -> np.ndarray:
    M = np.asarray(plane["matrix"], np.float64)
    return (np.asarray(V, np.float64) - M[:3, 3]) @ M[:3, :3]


class _Frame:
    """A surface seen in the mirror frame of a plane: positions and normals moved there, and
    mirror queries answered by the surface's own (world) tree - the frame is a rigid move, so
    distances are the same in both."""

    def __init__(self, S: Surface, plane: dict):
        M = np.asarray(plane["matrix"], np.float64)
        self.S, self.R, self.t = S, M[:3, :3], M[:3, 3]
        self.V = S.V @ self.R.T + self.t
        self.N = S.VN @ self.R.T

    def mirror_hits(self, P, near: float | None = None) -> tuple:
        """For points P in the frame: their mirror images Q, the nearest surface points H to
        them, the triangles, the distances and the surface's smooth normals there (frame).
        `near`: most images are expected this close (looked for there first: faster)."""
        Q = np.asarray(P, np.float64) * [-1.0, 1.0, 1.0]
        H, tri, d = self.S.engine.nearest((Q - self.t) @ self.R, near)
        hn = _hit_normals(self.S, H, tri) @ self.R.T
        return Q, H @ self.R.T + self.t, tri, d, hn


def _no_plane(why: str) -> dict:
    return {"x0": 0.0, "yaw": 0.0, "pivot_y": 0.0, "matrix": np.eye(4).tolist(), "cost": 0.0, "noise": 0.0,
            "matched_share": 0.0, "mode": "none", "why": why}


def fit_plane(me, samples: int = PLANE_SAMPLES, max_shift: float = PLANE_SHIFT,
              max_yaw: float = PLANE_YAW) -> dict:
    """Where the body's mirror plane is, measured from its own symmetry (not its box): offset
    x0 and a turn (yaw, radians) about the vertical, through the line x = x0, y = pivot_y.

    Coarse to fine on the median distance from the mirror image of each sample point to the
    surface (one-sided parts are a minority and do not move a median): x0 within max_shift of
    the size around x = 0, then the turn, then both halved in turn. A median sits on the
    densest group of distances, which an AI mesh's slight skew splits into two (one side a few
    millimetres forward, the other back): so the fit goes on with a robust least-squares
    refinement (point-to-surface distances, weights that drop to 0 for points that do not match
    at all: first at 2 finest quad edges, then at twice the plane's own largest noise level
    where that is less, so a part whose mirror image lands near the surface pulls the plane no
    more than the noise of the matching surface allows), which lands between the skew's two
    groups, on their mean. The turn is kept only where the surface
    calls for it - where it makes at least 1% more of the surface match than no turn does, both
    read at the stricter of their two noise levels; otherwise it is 0 and the offset is fitted
    again (a round body matches at every turn, and its facets would pick one at random). Last,
    the offset moves to where the skew's two ways balance: the median shift of the surface
    shifted one way equals that of the surface shifted the other (the mean sits nearer the way
    more of the surface is shifted; the balance keeps every shift, and the field's level for
    them, as small as it can be). Nothing pulls the plane toward x = 0 or any other place: the
    same body moved anywhere gets the same plane, moved with it.

    matched_share: the share of the sample whose mirror image lands on the surface (facing the
    same way) within the protection tolerance, max(the noise floor's level, half the finest
    export quad edge) - what field() will not mark as different before it takes out the skew -
    with the noise term never above 2 finest quad edges (else a body whose sides mostly differ
    would have a noise floor as large as its differences and call itself matched). Below 0.5
    the body has no mirror plane: mode 'none', and 'why' says so (and, when a plane beyond the
    search matches, that the body is placed far off its own middle: the search keeps to 3% of
    the size around x = 0).
    (Read at 3 x the plain median, the share could never fall below 0.5: half of any sample
    lies within one median.)"""
    S = surface(me)
    if S.n == 0 or not len(S.T) or S.area <= 0:
        return _no_plane("no surface to mirror (no faces with any area)")
    idx, _ = voxel_sample(S.V, S.area, samples)
    P, N = S.V[idx], S.VN[idx]
    pivot_y = float(np.median(P[:, 1]))
    eng = S.engine
    size = S.size
    coarse = np.arange(0, len(P), PLANE_COARSE)

    def mirrored(x0, yaw, sel=None):
        n = np.array([math.cos(yaw), math.sin(yaw), 0.0])
        k = float(n @ np.array([x0, pivot_y, 0.0]))
        p = P if sel is None else P[sel]
        h = p @ n - k
        return p - 2.0 * h[:, None] * n, n

    def cost(x0, yaw):
        M, _ = mirrored(x0, yaw, coarse)
        return float(np.median(np.minimum(eng.nearest(M, span, exact=False)[2], span)))

    span = max_shift * size
    xs = np.linspace(-span, span, 13)
    xs[6] = 0.0
    x0 = float(min(xs, key=lambda x: (cost(x, 0.0), abs(x))))
    ys = np.linspace(-max_yaw, max_yaw, 17)
    ys[8] = 0.0
    yaw = float(min(ys, key=lambda y: (cost(x0, y), abs(y))))
    sx, sy = xs[1] - xs[0], ys[1] - ys[0]
    best = cost(x0, yaw)
    # (down to a quarter of the finest quad edge, at half the body's size for the turn: the
    # refinement below takes it from there)
    e_ref = math.sqrt(S.area / EXPORT_QUADS)
    fine_x, fine_y = PLANE_FINE * e_ref, PLANE_FINE * e_ref / (0.5 * size)
    while sx > fine_x or sy > fine_y:
        sx, sy = 0.5 * sx, 0.5 * sy
        for dx, dy in ((-sx, 0.0), (sx, 0.0), (0.0, -sy), (0.0, sy)):
            c = cost(x0 + dx, yaw + dy)
            if c < best:
                best, x0, yaw = c, x0 + dx, yaw + dy
    # robust least squares: Gauss-Newton on the signed point-to-surface distances, Tukey weights
    # that reach 0 at 2 finest export quad edges (scaled by the residuals' own spread they would
    # keep the fit on one of the skew's two groups). A wide low bulge on one side, lower than
    # that, pulls the plane by a share of its height: on a body that lopsided the plane of the
    # whole moves with it (by far less than the field's keep tolerance)
    reach = PLANE_REACH * e_ref

    def refine(x0, yaw, turn: bool, reach: float = reach):
        """(x0, yaw) after Gauss-Newton steps; with turn False the offset alone moves."""
        for _ in range(30):
            M, n = mirrored(x0, yaw)
            H, tri, d = eng.nearest(M, reach, exact=False)
            hn = _hit_normals(S, H, tri)
            nm = N - 2.0 * (N @ n)[:, None] * n
            agree = ((nm * hn).sum(1) > NORMAL_AGREE) & (tri >= 0)
            r = np.where(tri >= 0, ((M - H) * hn).sum(1), 0.0)       # (no surface within reach: weight 0)
            if agree.sum() < 10 or float(np.median(np.abs(r[agree]))) <= PLANE_EXACT * size:
                return x0, yaw                        # matches exactly: nothing to refine
            w = np.where(agree & (np.abs(r) < reach), (1.0 - (r / reach) ** 2) ** 2, 0.0)
            # derivatives of the mirror image along the hit normal, by x0 and by the turn
            nt = np.array([-math.sin(yaw), math.cos(yaw), 0.0])
            pv = np.array([x0, pivot_y, 0.0])
            hp = (P - pv) @ n
            dM_dx = 2.0 * math.cos(yaw) * np.ones(len(P))[:, None] * n[None]      # d(k)/dx0 = cos(yaw)
            dM_dy = -2.0 * (((P - pv) @ nt)[:, None] * n[None] + hp[:, None] * nt[None])
            J = np.stack([(dM_dx * hn).sum(1), (dM_dy * hn).sum(1)], axis=1)
            if not turn:
                J = J[:, :1]
            A = (J * w[:, None]).T @ J
            g = (J * w[:, None]).T @ r
            if abs(np.linalg.det(A)) <= 1e-30 * max(float(np.trace(A)) ** 2, 1e-300):
                return x0, yaw
            step = -np.linalg.solve(A, g)
            x0 = x0 + float(step[0])
            yaw = yaw + (float(step[1]) if turn else 0.0)
            if abs(step[0]) + (abs(step[1]) * 0.5 * size if turn else 0.0) < PLANE_STILL * e_ref:
                break
        return x0, yaw

    def measure(x0, yaw):
        """The mirror's match across a plane: distances, noise floor (and its level per
        sample), matched share."""
        M, n = mirrored(x0, yaw)
        H, tri, d = eng.nearest(M, reach)
        hn = _hit_normals(S, H, tri)
        nm = N - 2.0 * (N @ n)[:, None] * n
        agree = (nm * hn).sum(1) > NORMAL_AGREE
        nt = np.array([-math.sin(yaw), math.cos(yaw), 0.0])
        nf = np.stack([N @ n, N @ nt, N[:, 2]], axis=1)
        r = np.where(tri >= 0, ((M - H) * hn).sum(1), 0.0)
        hx = hn @ n
        way = _ways(r, np.stack([hx, hn @ nt, hn[:, 2]], axis=1))
        noise, axes, levels, floor = _noise_floor(d, agree, nf, way)
        floor = _noise_term(floor, e_ref)
        tol = np.maximum(floor, KEEP_EDGE * e_ref)
        # the shift across the plane where the surface faces across it (w = -r / n_x: a move of
        # the plane by dk along its normal changes every one by -2 dk)
        side = agree & (tri >= 0) & (np.abs(nf[:, 0]) >= AXIS_FACING) & (np.abs(hx) >= AXIS_FACING)
        w = np.where(side, -r / np.where(side, hx, 1.0), 0.0)
        return {"d": d, "agree": agree, "noise": noise, "axes": axes, "levels": levels, "floor": floor,
                "tol": tol, "share": _share(d, agree, tol), "w": w,
                "skew": side & (np.abs(w) <= min(levels[0], NOISE_CAP * e_ref))}

    def balance(m) -> float:
        """How far to move the plane along its normal so that the skew's two ways are equally
        large: the median shift of the samples shifted one way against that of those shifted
        the other way (each way's samples within the shift's own level: deeper ones are parts).
        0 where either way has fewer than 50 samples."""
        pos = m["w"][m["skew"] & (m["w"] > 0)]
        neg = m["w"][m["skew"] & (m["w"] < 0)]
        if len(pos) < AXIS_MIN or len(neg) < AXIS_MIN:
            return 0.0
        return 0.25 * (float(np.median(pos)) + float(np.median(neg)))

    x0, yaw = refine(x0, yaw, True)
    m = measure(x0, yaw)
    # the weights then narrow to the plane's own noise: they reach 0 at twice its largest noise
    # level (never past 2 finest quad edges), refined again until they stop narrowing - a part
    # whose mirror image lands within 2 quad edges of the surface pulls the plane less once it
    # is read against the noise of the surface that matches. An AI mesh's skew lies within its
    # own level and keeps its weight
    for _ in range(4):
        r2 = min(reach, NARROW * max(m["levels"]))
        if r2 >= PLANE_NARROW_STOP * reach or r2 <= 0.0:
            break
        reach = r2
        x0, yaw = refine(x0, yaw, True, reach)
        m = measure(x0, yaw)
    if yaw != 0.0:
        # a turn is made only where the surface calls for it: it must make a measurable share
        # more of the surface match than no turn does (a round body matches at every turn, and
        # its facets pick one at random); else the offset is fitted again with none. Both are
        # read at one tolerance, the stricter of their two noise levels at each point: a wrong
        # plane's error shows as noise and widens its own floor, so at its own floor it would
        # match more of the surface than the right one does. (At the field's keep tolerance,
        # half the finest quad edge, a turn of a few tenths of a degree that moves a long
        # body's ends by millimetres - many noise floors - would hardly change the share)
        x00 = refine(x0, 0.0, False, reach)[0]
        m0 = measure(x00, 0.0)
        tol = np.minimum(m["floor"], m0["floor"])
        if _share(m["d"], m["agree"], tol) - _share(m0["d"], m0["agree"], tol) < PLANE_TURN_GAIN:
            x0, yaw, m = x00, 0.0, m0
    # an AI mesh's skew shifts some of the body one way across the plane and some the other;
    # least squares lands on the mean, nearer the way more surface is shifted. The plane is then
    # moved to where the two ways balance (the middle between them): every shift is as small as
    # it can be, and so is the field's level for them (see _noise_floor). It moves only among
    # the planes the body's noise cannot tell from the least-squares one (the mirror image's
    # move, twice the plane's, within 3 noise floors): a part on one side that leans one way's
    # median never moves it further
    lim = 0.5 * NOISE_TIMES * m["noise"]
    moved = 0.0
    for _ in range(4):
        dk = min(max(balance(m), -lim - moved), lim - moved)
        if abs(dk) <= PLANE_STILL * e_ref:
            break
        moved += dk
        x0 += dk / math.cos(yaw)
        m = measure(x0, yaw)
    share = m["share"]
    why = ""
    if share < NO_PLANE:
        why = f"left and right differ too much to mirror ({round(100 * share)}% match)"
        # (is there a plane beyond the search? planes across the whole width of the body, on
        # the coarse sample: a body placed far off its own middle - a sword held out to one
        # side moves the box's centre by decimetres - is told apart from one with none)
        lo, hi = float(P[:, 0].min()), float(P[:, 0].max())
        wide = [x for x in np.linspace(lo, hi, 25).tolist() if abs(x) > span]
        if wide:
            def far_cost(x):
                M, _n = mirrored(x, 0.0, coarse)
                return float(np.median(eng.nearest(M)[2]))
            xw = refine(min(wide, key=lambda x: (far_cost(x), abs(x))), 0.0, False)[0]
            mw = measure(xw, 0.0)
            if mw["share"] >= NO_PLANE:
                why += (f"; a plane {round(100 * abs(xw))} cm off x = 0, beyond the search ({round(100 * max_shift)}% "
                        f"of the body's size), matches {round(100 * mw['share'])}%: the body is placed far off its "
                        f"own middle")
    out = {"x0": float(x0), "yaw": float(yaw), "pivot_y": pivot_y,
           "matrix": _plane_matrix(x0, yaw, pivot_y).tolist(), "cost": float(np.median(m["d"])),
           "noise": m["noise"], "noise_axes": m["axes"], "noise_levels": m["levels"], "matched_share": share,
           "mode": "mirror" if share >= NO_PLANE else "none", "why": why}
    return out


def _share(d: np.ndarray, agree: np.ndarray, tol: np.ndarray) -> float:
    """The share of samples whose mirror image lands on the surface, facing its way, within tol."""
    return float((agree & (d <= tol)).mean()) if len(d) else 0.0


def _closer(dd: np.ndarray) -> np.ndarray:
    """The distances below their 80th percentile (unmatched samples count as farther than any)."""
    srt = np.sort(dd)
    low = srt[:max(1, int(math.ceil(NOISE_PCT / 100.0 * len(srt))))] if len(srt) else srt
    return low[np.isfinite(low)]


def _noise(dd: np.ndarray) -> float:
    """The noise floor: the median of the distances below their 80th percentile (unmatched
    samples count as farther than any)."""
    low = _closer(dd)
    return float(np.median(low)) if len(low) else 0.0


def _noise_term(floor: np.ndarray, e_ref: float) -> np.ndarray:
    """The noise floor's level (3 noise floors, see _noise_floor), but never more than 2 finest
    quad edges: a difference that deep is a part, not noise, however noisy the rest of the body
    is (a body whose sides mostly differ would otherwise call everything noise)."""
    return np.minimum(floor, NOISE_CAP * e_ref)


def _level(low: np.ndarray) -> float:
    """The level below which shifts like these are noise: their median plus 3 times their
    median distance from it."""
    med = float(np.median(low))
    return med + NOISE_TIMES * float(np.median(np.abs(low - med)))


def _noise_floor(d: np.ndarray, agree: np.ndarray, nf: np.ndarray, way: np.ndarray | None = None) -> tuple:
    """(noise, noise per axis, level per axis, level per sample). `noise` is the plan's noise
    floor over all samples; below 3 of it a difference is noise (its level).

    An AI mesh's two sides are often shifted against each other by a few millimetres (a skew):
    it shows only where the surface faces the way it is shifted - across the plane it doubles,
    facing front or up it hardly shows - so one number either misses it or blinds the field
    everywhere. The same is measured per axis of the mirror frame (x across the plane, y front
    to back, z up) on the samples facing mostly along it (|n_k| >= 0.7), as a shift along that
    axis (u = d / |n_k|, the closer 80% of them): its median is the axis's noise, and its level
    is that median plus 3 times their median distance from it. A shift bunches its distances
    around its own size rather than around 0, so 3 medians would set the level at about twice
    the largest shift; for noise around 0 the two are about the same.

    A skew shifts some of the body one way and some the other (one leg forward of its mirror
    image, the other leg back), and a plane a little off the middle - closer than the noise can
    tell - adds the same shift to both: one group's shifts grow, the other's shrink. Read
    together, the larger group can pull the level under the other group's shifts. So with
    `way` (per sample and axis, the sign of the mirror image's shift along that axis) each way
    is also read on its own (the closer 80% of it, when it holds at least 50 samples), and the
    axis takes the highest of the levels: a plane error within the noise then moves the level
    with the shifts it makes, and never turns one of the skew's groups into islands. A way read
    on its own raises the level by no more than such a plane error can (it moves each way by up
    to 3 noise floors, one up and one down: 6 in all): on a body that matches but for a part on
    one side, a plane off by a hair puts all the matching surface in one way and leaves the
    other to the part, whose depth is no noise level.

    A sample's level is the one its facing shows, sqrt(sum (level_k n_k)^2), never under 3
    overall noise floors. An axis with too few samples facing it takes the overall level."""
    dd = np.where(agree, d, np.inf)
    noise = _noise(dd)
    base = NOISE_TIMES * noise
    axes, levels = [], []
    for k in range(3):
        a = np.abs(nf[:, k])
        m = a >= AXIS_FACING
        u = dd[m] / a[m] if m.sum() >= max(AXIS_MIN, AXIS_SHARE * len(d)) else np.zeros(0)
        low = _closer(u)
        if len(low):
            axes.append(max(float(np.median(low)), noise))
            lev = _level(low)
            if way is not None:
                sg = way[m, k]
                top = lev + 2.0 * NOISE_TIMES * noise
                for one in (sg >= 0, sg <= 0):       # (an exact match, 0, counts in both)
                    lw = _closer(u[one]) if one.sum() >= AXIS_MIN else np.zeros(0)
                    if len(lw):
                        lev = max(lev, min(_level(lw), top))
            levels.append(max(lev, base))
        else:
            axes.append(noise)
            levels.append(base)
    floor = np.sqrt(((np.asarray(levels)[None, :] * nf) ** 2).sum(1))
    return noise, [float(x) for x in axes], [float(x) for x in levels], np.maximum(floor, base)


def _ways(r: np.ndarray, hn: np.ndarray) -> np.ndarray:
    """Per sample and axis of the mirror frame, which way its mirror image is shifted along the
    axis (the sign of -r / n_k, r the signed distance where the image lands, along the normal
    there n): a plane off the middle by a little shifts every image the same way, whichever way
    the surface faces."""
    return np.sign(-r[:, None] * hn)


# ----------------------------------------------------------------------------- shells

def shells(me, plane: dict | None = None) -> list:
    """Every separate piece of the mesh (connected through its faces), the largest by area
    first ('main'), then the others by area. Each other piece is tested on at most 200 points
    spread over it: a 3-ray parity vote against the main piece says which points lie inside it.
    All inside: 'buried' (hidden, never counts as a difference); some: 'crossing' (a staff
    through a fist); none, but closer than 2 median edges: 'touching'; else 'loose' (a halo).
    Then a mirror test, in the plane's frame: 'self' when most of its mirror image lands on
    itself, 'twin' when on one other piece (its index in 'twin'), else 'one-sided'. One-sided
    loose and crossing pieces never pass through the mirror.

    Each: verts (sorted int64), kind, mirror, twin, area, inside_share, gap (to the main piece)."""
    S = surface(me)
    if S.n == 0 or not len(S.T) or S.area <= 0:
        return []                                   # (no faces, or none with any area: no pieces)
    lab = components(S.n, S.ev, np.ones(S.n, bool))
    roots, inv = np.unique(lab, return_inverse=True)
    area = np.bincount(inv, weights=S.VA, minlength=len(roots))
    order = sorted(range(len(roots)), key=lambda i: (-area[i], int(roots[i])))
    pl = plane if plane is not None else fit_plane(S)
    F = _Frame(S, pl)
    tri_shell = inv[S.T[:, 0]]
    e_ref = math.sqrt(max(S.area, 1e-300) / EXPORT_QUADS)
    base = NOISE_TIMES * float(pl.get("noise", 0.0))
    levels = np.asarray(pl.get("noise_levels") or [base] * 3, np.float64)
    main = order[0]
    main_eng = _make_engine(S.V, S.T[tri_shell == main], S.engine_kind) if len(order) > 1 else None
    out = []
    for rank, i in enumerate(order):
        verts = np.nonzero(inv == i)[0].astype(np.int64)
        rec = {"verts": verts, "area": float(area[i]), "kind": "main" if rank == 0 else "", "mirror": "",
               "twin": None, "inside_share": 0.0, "gap": 0.0}
        mask = inv == i
        smp, _ = voxel_sample(F.V, float(area[i]), SHELL_SAMPLES, mask)
        P = S.V[smp]
        if rank > 0:
            votes = np.zeros(len(P), np.int64)
            for d in _RAYS:
                D = np.tile(np.asarray(d, float) / np.linalg.norm(d), (len(P), 1))
                votes += main_eng.ray_crossings(P, D) % 2
            inside = votes >= 2
            share_in = float(inside.mean()) if len(P) else 0.0
            gap = float(main_eng.nearest(P)[2].min()) if len(P) else math.inf
            rec["inside_share"], rec["gap"] = share_in, gap
            if share_in >= 1.0 - SHELL_SURE:
                rec["kind"] = "buried"
            elif share_in > SHELL_SURE:
                rec["kind"] = "crossing"
            else:
                rec["kind"] = "touching" if gap <= SHELL_EDGES * S.edge else "loose"
        # where its mirror image lands (within the field's own tolerance for its facing)
        _Q, _H, tri, d, _hn = F.mirror_hits(F.V[smp])
        floor = np.maximum(np.sqrt(((levels[None, :] * F.N[smp]) ** 2).sum(1)), base)
        on = tri_shell[np.maximum(tri, 0)]
        good = (tri >= 0) & (d <= np.maximum(_noise_term(floor, e_ref), KEEP_EDGE * e_ref))
        if len(P) and (good & (on == i)).mean() >= 0.5:
            rec["mirror"] = "self"
        else:
            cnt = np.bincount(on[good], minlength=len(roots)) if good.any() else np.zeros(len(roots), np.int64)
            j = int(np.argmax(cnt)) if len(cnt) else -1
            if j >= 0 and j != i and len(P) and cnt[j] >= 0.5 * len(P):
                rec["mirror"], rec["twin"] = "twin", j
            else:
                rec["mirror"] = "one-sided"
        out.append(rec)
    # twins as positions in this list
    pos = {i: k for k, i in enumerate(order)}
    for rec in out:
        if rec["twin"] is not None:
            rec["twin"] = pos[rec["twin"]]
    return out


# ----------------------------------------------------------------------------- the field

def _empty_field(S: Surface, pl: dict, sh: list, budget, samples: int) -> dict:
    """The field of a mesh with no surface to measure (no faces, or none with any area)."""
    z, zi = np.zeros(0), np.zeros(0, np.int64)
    e_ref = math.sqrt(max(S.area, 1e-300) / EXPORT_QUADS)
    s0, v0, vs0 = np.zeros(0, np.int8), np.zeros(S.n), np.zeros(S.n, np.int8)
    return {"plane": pl, "shells": sh, "surface": S, "Vf": S.V.copy(), "Nf": S.VN.copy(), "samples": zi,
            "owner": np.full(S.n, -1, np.int64), "d": z, "s": s0, "f": z, "t": z, "tau_keep": z,
            "matched": np.zeros(0, bool), "hit": np.zeros((0, 3)), "floor": z, "noise": 0.0, "noise_axes": [0.0] * 3,
            "noise_levels": [0.0] * 3, "shift": z, "shift_known": np.zeros(0, bool), "d_left": z, "s_left": s0,
            "f_left": z, "tau_left": z, "noise_left": 0.0, "noise_levels_left": [0.0] * 3, "e_ref": e_ref,
            "e": math.sqrt(max(S.area, 1e-300) / (budget / 2.0)) if budget else e_ref, "budget": budget,
            "area": S.area, "cell": math.sqrt(max(S.area, 1e-300) / max(samples, 1)),
            "vd": v0, "vs": vs0, "vf": v0, "vd_left": v0, "vs_left": vs0, "vf_left": v0, "hidden": np.zeros(S.n, bool)}


def _sheet_match(F: _Frame, Q: np.ndarray, nm: np.ndarray, limit: np.ndarray, cand: np.ndarray) -> np.ndarray:
    """For the mirror images Q (frame) of the samples `cand`, with their mirrored normals nm: the
    distance along nm, either way, to a surface facing the same way (> 0.3) within `limit`
    (per sample), else inf. An image that landed just inside a thin sheet - nearest the sheet's
    far face, which faces the other way - finds the face it belongs to this way."""
    out = np.full(len(Q), np.inf)
    idx = np.nonzero(cand)[0]
    if not len(idx):
        return out
    O = (Q[idx] - F.t) @ F.R                         # (the surface's own tree answers in the world)
    D = nm[idx] @ F.R
    lim = float(limit[idx].max())
    for sgn in (1.0, -1.0):
        dist, tri = F.S.engine.ray_first(O, sgn * D, lim, tris=True)
        ok = tri >= 0
        H = O + sgn * D * np.where(ok, dist, 0.0)[:, None]
        hn = _hit_normals(F.S, H, tri) @ F.R.T
        good = ok & ((nm[idx] * hn).sum(1) > NORMAL_AGREE) & (dist <= limit[idx])
        out[idx] = np.where(good, np.minimum(out[idx], dist), out[idx])
    return out


def _local_shift(P: np.ndarray, w: np.ndarray, use: np.ndarray, side: float, kmin: float) -> tuple:
    """A smooth estimate of the shift w at every point P (mirror frame), from the points `use`:
    the median of w over cubes of the given side in the folded frame (|x|, y, z: a point and
    its mirror image share a cube, as they share the shift), blended between the cube centres
    around each point (trilinear weights over the cubes that hold at least kmin points).
    Returns (W, known): known where at least one such cube is around the point."""
    Q = np.column_stack([np.abs(P[:, 0]), P[:, 1], P[:, 2]]) if len(P) else np.zeros((0, 3))
    W = np.zeros(len(P))
    if not len(P) or not use.any():
        return W, np.zeros(len(P), bool)
    lo = Q.min(axis=0) - side
    key = _GridEngine._key(np.floor((Q[use] - lo) / side).astype(np.int64))
    wu = w[use]
    o = np.lexsort((wu, key))                      # by cube, then by shift (medians by position)
    ks, ws = key[o], wu[o]
    start = np.nonzero(np.r_[True, ks[1:] != ks[:-1]])[0]
    cnt = np.diff(np.r_[start, len(ks)])
    med = 0.5 * (ws[start + (cnt - 1) // 2] + ws[start + cnt // 2])
    good = cnt >= kmin
    ukey, umed = ks[start][good], med[good]
    if not len(ukey):
        return W, np.zeros(len(P), bool)
    g = (Q - lo) / side - 0.5                       # in cube units, from the cube centres
    b = np.floor(g).astype(np.int64)
    t = g - b
    wt = np.zeros(len(P))
    for dx in (0, 1):
        for dy in (0, 1):
            for dz in (0, 1):
                k = _GridEngine._key(b + np.array([dx, dy, dz]))
                pos = np.minimum(np.searchsorted(ukey, k), len(ukey) - 1)
                hit = ukey[pos] == k
                a = (t[:, 0] if dx else 1.0 - t[:, 0]) * (t[:, 1] if dy else 1.0 - t[:, 1]) * \
                    (t[:, 2] if dz else 1.0 - t[:, 2])
                W[hit] += a[hit] * umed[pos[hit]]
                wt[hit] += a[hit]
    known = wt > 0
    W[known] /= wt[known]
    return W, known


def field(me, budget: int | None = None, plane: dict | None = None, sh: list | None = None,
          samples: int = FIELD_SAMPLES) -> dict:
    """How far the mirror image of the surface lies from the surface, all over it.

    About 200k sample points (one per cube of side sqrt(area / 200k); every vertex takes its
    cube's values). For each sample p, in the frame of the mirror plane: q = mirror(p), and the
    nearest surface point to q:
      d  the distance (0 where the surface is its own mirror image);
      s  +1 where q lies outside the surface (p sticks out past the other side), -1 inside;
      matched: the mirrored normal faces the same way as the surface it lands on (> 0.3).
    Tolerances (budget-free; the budget only sets e, for significance):
      noise    the median d of the closer 80% of the samples (the body's own asymmetry);
      noise_axes / noise_levels  the same along each axis of the mirror frame, and the level
               below which a difference along it is noise (see _noise_floor: an AI mesh's
               skew shows where the surface faces sideways);
      floor    per sample, the level its facing shows, never under 3 noise floors and never
               above 2 e_ref: deeper than that, a difference is a part, however noisy the body
               is;
      e_ref    sqrt(area / 15000), the quad edge of the finest export target (Unreal 30k);
      e        sqrt(area / (budget / 2)) at the chosen budget (e_ref without one);
      tau_keep max(floor, min(0.5 e_ref, 0.25 t)) per sample, t the local thickness (measured
               only where d > floor): a difference smaller than that is noise or below what
               any export can hold;
      f        d / tau_keep. A sample that faces the wrong way and lies beyond the growing
               threshold of an island counts as different whatever its distance, unless a
               surface facing its way lies within tau_keep along its facing (its image sits
               just inside a thin sheet the skew shifted: _sheet_match).
    The same once the skew is taken out (d_left, s_left, tau_left, f_left, noise_left,
    noise_levels_left; per vertex vd_left, vs_left, vf_left). The skew - an AI mesh's two sides
    shifted against each other across the plane by a few millimetres, smoothly, more here and
    less there - shows on surfaces facing sideways as a shift w = d / |n_x|, the same on a point
    and its mirror image. Where enough such samples are near, it is measured (the median shift
    over cubes 8 finest quad edges across, blended between them, from the samples within the
    shift's own level: deeper ones are parts, not skew) and taken out of d, so a one-sided bump
    the skew hid (shifted the other way under it) shows. Elsewhere d stays as it is. The skew
    over a cube is an estimate, off by a few millimetres where it changes within the cube: what
    only this field shows is kept as modelled, never significant (islands: 'faint').
    Returns those per sample ('samples': their vertex indices; 'owner': per vertex its
    sample's position; 'hit': where each mirror image meets the surface; 'shift',
    'shift_known': the skew taken out, and where it was measured), per vertex ('vd', 'vs', 'vf'),
    'hidden' (vertices of buried pieces), the plane, the shells, the Surface ('surface', as
    given) and the vertices and normals in the mirror frame ('Vf', 'Nf')."""
    S = surface(me)
    pl = plane if plane is not None else fit_plane(S)
    sh = sh if sh is not None else shells(S, pl)
    if S.n == 0 or not len(S.T) or S.area <= 0:
        return _empty_field(S, pl, sh, budget, samples)
    F = _Frame(S, pl)
    e_ref = math.sqrt(max(S.area, 1e-300) / EXPORT_QUADS)
    e = math.sqrt(max(S.area, 1e-300) / (budget / 2.0)) if budget else e_ref
    hidden = np.zeros(S.n, bool)
    for rec in sh:
        if rec["kind"] == "buried":
            hidden[rec["verts"]] = True
    idx, owner = voxel_sample(F.V, S.area, samples)
    cell = math.sqrt(max(S.area, 1e-300) / max(samples, 1))
    Np = F.N[idx]
    M, H, tri, d0, hn = F.mirror_hits(F.V[idx], MIN_EDGES * e_ref)
    agree = (Np * [-1.0, 1.0, 1.0] * hn).sum(1) > NORMAL_AGREE
    r = np.where(tri >= 0, ((M - H) * hn).sum(1), 0.0)
    noise, axes, levels, floor0 = _noise_floor(d0, agree, Np, _ways(r, hn))
    s = np.where(r >= 0, 1, -1).astype(np.int8)
    # the skew: the shift across the plane, w = -r / n_x on samples facing sideways (r the
    # signed distance along the normal where the image lands), from those within the shift's
    # own level, blended over cubes 8 finest quad edges across, and taken out of d
    nx = hn[:, 0]
    side = agree & (tri >= 0) & (np.abs(nx) >= AXIS_FACING)
    w = np.where(side, -r / np.where(side, nx, 1.0), 0.0)
    side_len = SHIFT_EDGES * e_ref
    W, known = _local_shift(F.V[idx], w, side & (np.abs(w) <= min(levels[0], NOISE_CAP * e_ref)), side_len,
                            SHIFT_FILL * (side_len / cell) ** 2)
    fix = known & agree & (tri >= 0)
    r1 = r + W * nx
    d1 = np.where(fix, np.sqrt(np.maximum(d0 * d0 - r * r, 0.0) + r1 * r1), d0)
    s1 = np.where(np.where(fix, r1, r) >= 0, 1, -1).astype(np.int8)
    noise_left, _axes_left, levels_left, floor1 = _noise_floor(d1, agree, Np, _ways(np.where(fix, r1, r), hn))
    floor = _noise_term(floor0, e_ref)
    floor1 = _noise_term(np.where(known, floor1, floor0), e_ref)
    t = np.full(len(idx), np.inf)
    need = (d0 > floor) | (d1 > floor1)
    if need.any():
        t[need] = thickness(S, idx[need], THICK_REACH * e_ref)
    keep = np.minimum(KEEP_EDGE * e_ref, KEEP_THICK * t)
    tau = np.maximum(np.maximum(floor, keep), 1e-12 * S.size)
    tau1 = np.maximum(np.maximum(floor1, keep), 1e-12 * S.size)
    f, f1 = d0 / tau, d1 / tau1
    # a mirror image whose nearest surface faces another way counts as different whatever its
    # distance - unless a surface facing its way lies within the tolerance along its facing:
    # the image sits just inside a thin sheet (a fin, a skirt, an ear) that the skew shifted by
    # about half its thickness, nearest the sheet's other face
    odd, odd1 = ~agree & (f > GROW_F), ~agree & (f1 > GROW_F)
    ds = _sheet_match(F, M, Np * [-1.0, 1.0, 1.0], np.maximum(tau, tau1), odd | odd1)
    f = np.where(odd, np.where(ds <= tau, np.maximum(d0, ds) / tau, np.inf), f)
    f1 = np.where(odd1, np.where(ds <= tau1, np.maximum(d1, ds) / tau1, np.inf), f1)
    return {"plane": pl, "shells": sh, "surface": S, "Vf": F.V, "Nf": F.N, "samples": idx, "owner": owner,
            "d": d0, "s": s, "f": f, "t": t, "tau_keep": tau, "matched": agree, "hit": H, "floor": floor,
            "noise": noise, "noise_axes": axes, "noise_levels": levels,
            "shift": np.where(known, W, 0.0), "shift_known": known, "d_left": d1, "s_left": s1, "f_left": f1,
            "tau_left": tau1, "noise_left": noise_left, "noise_levels_left": levels_left,
            "e_ref": e_ref, "e": e, "budget": budget, "area": S.area, "cell": cell,
            "vd": d0[owner], "vs": s[owner], "vf": f[owner], "vd_left": d1[owner], "vs_left": s1[owner],
            "vf_left": f1[owner], "hidden": hidden}


# ----------------------------------------------------------------------------- islands

def islands(me, fld: dict | None = None, budget: int | None = None, joints: dict | None = None) -> list:
    """The connected areas where the two sides differ, largest first.

    Hysteresis on the field (an island starts where f > 1.5 and grows along the edges while
    f > 0.75), then closed and opened by about one finest quad edge, in rings of edges
    (close_rings: small gaps filled, specks and slivers dropped). Islands smaller than (2 e_ref)^2 and islands on buried pieces are
    dropped. Then the same on the field with the body's skew taken out (f_left), away from
    those islands: 'faint' islands, a difference the skew hid (a bump on a flank where the
    two sides are also shifted the other way). The skew taken out is an estimate - over a
    few centimetres it can be off by a few millimetres - so a faint island is kept as
    modelled but never significant, and faint islands are paired and classed among
    themselves. Each island:
      verts        sorted int64 vertex indices;
      side         '+X' (the character's left), '-X', or 'straddles' (across the middle);
      area, depth  its area and its largest d;
      extent       its length (the longest axis of its spread), 'axes' all three;
      s_share      the share of its area that sticks out past the other side;
      words        where it is, in plain words;
      counterpart  the island its mirror image covers most (or that covers it most), or None;
                   'pairs' all such islands (a footprint covering 30% either way, or middles
                   that mirror onto each other: see _pair);
      cls          'add-on' (one side only), 'posed' (a pair of the same shape in another
                   pose), 'differ' (a pair of another shape), 'off-centre' (on the middle but
                   not its own mirror image), 'loose' (a separate one-sided piece);
      significant  deep and large enough to matter at this budget: depth > max(3 noise, 0.5 e)
                   and area >= 4 e^2 (e of fld's budget, or of `budget` if given); never for
                   a faint island;
      faint        found only once the skew was taken out (its depth and s_share are read
                   there too).
    A body with no mirror plane (mode 'none') has no islands: there is nothing to measure
    across, and nothing will be mirrored."""
    fld = fld if fld is not None else field(me, budget)
    if not len(fld["samples"]) or fld["plane"].get("mode") == "none":
        return []                                   # (no surface to measure, or no mirror plane to measure across)
    if budget is not None and budget != fld.get("budget"):
        fld = dict(fld, budget=budget, e=math.sqrt(fld["area"] / (budget / 2.0)))
    S = fld["surface"]
    rings = close_rings(S, fld["e_ref"])
    mask = _hysteresis(S, fld["vf"], rings)
    faint = np.zeros(S.n, bool)
    if "vf_left" in fld:
        # what only the field with the skew taken out sees, apart from the islands above
        faint = _hysteresis(S, fld["vf_left"], rings) & ~dilate(mask, S.ev, rings)
        faint = dilate(erode(faint, S.ev, rings), S.ev, rings)
    min_area = (MIN_EDGES * fld["e_ref"]) ** 2
    shell_of = np.full(S.n, -1, np.int64)
    for k, rec in enumerate(fld["shells"]):
        shell_of[rec["verts"]] = k
    groups = []
    for m, is_faint in ((mask, False), (faint, True)):
        lab = components(S.n, S.ev, m)
        inside = np.nonzero(lab >= 0)[0]
        order = inside[np.argsort(lab[inside], kind="stable")]      # vertices grouped by island
        cuts = np.nonzero(np.diff(lab[order]))[0] + 1
        grp = []
        for v in (np.split(order, cuts) if len(order) else []):
            v = np.sort(v).astype(np.int64)
            a = float(S.VA[v].sum())
            if a < min_area or S.VA[v][fld["hidden"][v]].sum() > 0.5 * a:
                continue
            grp.append(_describe(S, fld, v, a, shell_of, joints, is_faint))
        # (each kind paired and classed among its own: a faint island never changes the class
        # of one the field sees with the skew in it)
        grp.sort(key=lambda isl: (-isl["area"], int(isl["verts"][0])))
        _pair(S, fld, grp)
        for isl in grp:
            isl["significant"] = significant(isl, fld)
        _classify(S, fld, grp)
        groups.append(grp)
    out = sorted(groups[0] + groups[1], key=lambda isl: (-isl["area"], int(isl["verts"][0])))
    pos = {}
    for g, grp in enumerate(groups):
        for k, isl in enumerate(grp):
            pos[(g, k)] = next(j for j, o in enumerate(out) if o is isl)
    for g, grp in enumerate(groups):
        for isl in grp:
            isl["pairs"] = [pos[(g, b)] for b in isl["pairs"]]
            isl["cover"] = {pos[(g, b)]: c for b, c in isl["cover"].items()}
            if isl["counterpart"] is not None:
                isl["counterpart"] = pos[(g, isl["counterpart"])]
    return out


def close_rings(S: Surface, e_ref: float) -> int:
    """How many rings of edges islands are closed and opened by: the whole number nearest to one
    finest quad edge (e_ref) over the mesh's median edge, at least one. A length, not a count:
    the same body meshed finer or coarser loses the same specks and keeps the same bumps (the
    plan's 2 rings are 0.9-1.4 finest quad edges on the zoo's meshes)."""
    return max(1, int(math.floor(CLOSE_EDGES * e_ref / max(S.edge, 1e-300) + 0.5)))


def _hysteresis(S: Surface, vf: np.ndarray, rings: int) -> np.ndarray:
    """Vertices in islands of the field vf: seeds where f > 1.5, grown along the edges while
    f > 0.75, then closed and opened by `rings` rings of edges (close_rings)."""
    seed, grow = vf > SEED_F, vf > GROW_F
    lab = components(S.n, S.ev, grow)
    seeded = np.unique(lab[seed & grow])
    mask = np.isin(lab, seeded) & grow
    mask = erode(dilate(mask, S.ev, rings), S.ev, rings)     # close
    return dilate(erode(mask, S.ev, rings), S.ev, rings)     # open


def significant(isl: dict, fld: dict, budget: int | None = None) -> bool:
    """Is the island deep and large enough to matter at this budget (the field's own, or the
    one given): deeper than max(3 noise, half the budget's quad edge), and at least 4 of its
    quads in area. Only significant islands turn the remesher's symmetry off, get a row of
    their own or become cut candidates; smaller ones are kept as modelled, grouped. A faint
    island (found only with the skew taken out, an estimate) is never significant."""
    if isl.get("faint"):
        return False
    e = math.sqrt(fld["area"] / (budget / 2.0)) if budget else fld["e"]
    return bool(isl["depth"] > max(NOISE_TIMES * fld["noise"], SIG_EDGE * e) and isl["area"] >= SIG_AREA * e * e)


def _describe(S: Surface, fld: dict, v: np.ndarray, a: float, shell_of, joints, faint: bool = False) -> dict:
    V = fld["Vf"][v]
    w = S.VA[v]
    pos = float(w[V[:, 0] > 0].sum()) / max(a, 1e-300)
    side = _side(V, w, a, fld)
    c = (V * w[:, None]).sum(0) / max(w.sum(), 1e-300)
    X = V - c
    ev, evec = np.linalg.eigh((X * w[:, None]).T @ X / max(w.sum(), 1e-300))
    proj = X @ evec[:, ::-1]
    axes = proj.max(0) - proj.min(0)
    vs = fld["vs_left" if faint else "vs"][v]
    sh = np.bincount(shell_of[v], weights=w, minlength=len(fld["shells"]))
    return {"verts": v, "side": side, "area": a, "depth": float(fld["vd_left" if faint else "vd"][v].max()),
            "extent": float(axes[0]), "axes": [float(x) for x in axes], "centre": c.tolist(),
            "s_share": float(w[vs > 0].sum()) / max(a, 1e-300), "pos_share": pos,
            "shell": int(np.argmax(sh)), "words": _words(fld["Vf"], c, side, joints, V),
            "counterpart": None, "pairs": [], "cls": "", "significant": False, "faint": faint}


def _side(V, w, a, fld) -> str:
    """'+X', '-X' or 'straddles': across the middle, with a real share on each side (more than
    the noise-floor band around the plane)."""
    band = max(NOISE_TIMES * fld["noise"], KEEP_EDGE * fld["e_ref"])
    pos = float(w[V[:, 0] > band].sum()) / max(a, 1e-300)
    neg = float(w[V[:, 0] < -band].sum()) / max(a, 1e-300)
    if min(pos, neg) >= 0.1:
        return "straddles"
    return "+X" if float(w[V[:, 0] > 0].sum()) >= 0.5 * a else "-X"


def _words(Vall, c, side: str, joints, V) -> str:
    """Where an island is, in plain words: the body region from the joints when there are any
    (density.region_labels), else the height third, the side and front or back."""
    lo, hi = Vall.min(axis=0), Vall.max(axis=0)
    sd = {"+X": "left", "-X": "right", "straddles": "middle"}[side]
    if joints:
        try:
            from .density import REGION_NAMES, region_labels
            lab = region_labels(V, joints)
            reg = REGION_NAMES[int(np.bincount(lab, minlength=len(REGION_NAMES)).argmax())]
            return f"{sd} {reg}" if side != "straddles" else f"{reg}, across the middle"
        except (KeyError, IndexError, TypeError, ValueError):
            pass
    h = (c[2] - lo[2]) / max(hi[2] - lo[2], 1e-300)
    third = "upper" if h > 2 / 3 else ("lower" if h < 1 / 3 else "middle")
    face = "front" if c[1] < 0.5 * (lo[1] + hi[1]) else "back"
    if side == "straddles":
        return f"{third} body, across the middle, {face}"
    return f"{third} body, {sd} side, {face}"


class _VertexGrid:
    """The vertices on cubes of a given side, to find those near a set of points."""

    def __init__(self, V: np.ndarray, r: float):
        self.V, self.r = V, r
        self.lo = V.min(0) - 4 * r
        kv = _GridEngine._key(np.floor((V - self.lo) / r).astype(np.int64))
        self.o = np.argsort(kv, kind="stable")
        self.ks = kv[self.o]

    def near(self, Q: np.ndarray) -> np.ndarray:
        """A mask of the vertices within r of any of the points Q."""
        out = np.zeros(len(self.V), bool)
        q = np.floor((Q - self.lo) / self.r).astype(np.int64)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    k = _GridEngine._key(q + np.array([dx, dy, dz]))
                    a = np.searchsorted(self.ks, k, "left")
                    b = np.searchsorted(self.ks, k, "right")
                    it, pos = _ranges(a, b)
                    cand = self.o[pos]
                    out[cand[np.linalg.norm(self.V[cand] - Q[it], axis=1) <= self.r]] = True
        return out


def _footprint(grid: _VertexGrid, fld: dict, v: np.ndarray) -> np.ndarray:
    """The island's footprint on the other side (a vertex mask): the vertices within 2 median
    edges of where its mirror image meets the surface - the nearest surface point of each of
    its samples' mirror images. Where the mirror image lands on the surface that is the image
    itself; where it lands in the air (a horn, a raised arm) or inside a part (the bare skin
    under a shoulder pad), it is the surface nearest to it - so a fused part's bare
    counterpart and a stub under a big horn's image are found, where a fixed radius around the
    image would find nothing."""
    smp = np.unique(fld["owner"][v])
    smp = smp[smp >= 0]
    if not len(smp):
        return np.zeros(len(grid.V), bool)
    return grid.near(fld["hit"][smp])


def _pair(S: Surface, fld: dict, isl: list) -> None:
    """Counterparts by footprint overlap: island a's mirror footprint covering 30% of b's area
    (or b's covering 30% of a's) pairs them - this pairs a stub with a big horn, where the
    distance between their middles does not. Two islands on opposite sides whose middles
    mirror onto each other within half the longer one's length pair too (a limb raised far
    above its twin). The counterpart is the pair covered most."""
    if not isl:
        return
    grid = _VertexGrid(fld["Vf"], max(FOOT_EDGES * S.edge, fld["cell"]))
    feet = [_footprint(grid, fld, i["verts"]) for i in isl]
    cover = np.zeros((len(isl), len(isl)))
    for a, fa in enumerate(feet):
        for b, ib in enumerate(isl):
            if a != b:
                cover[a, b] = float(S.VA[ib["verts"]][fa[ib["verts"]]].sum()) / max(ib["area"], 1e-300)
    for a, ia in enumerate(isl):
        both = np.maximum(cover[a], cover[:, a])
        both[a] = 0.0
        # (or their middles mirror onto each other within half the longer one's length: a limb
        # raised far above its twin, whose mirror image lands in the air nowhere near it)
        ca = np.asarray(ia["centre"]) * [-1.0, 1.0, 1.0]
        for b, ib in enumerate(isl):
            if b != a and ib["side"] != ia["side"] and "straddles" not in (ia["side"], ib["side"]) and \
                    np.linalg.norm(ca - np.asarray(ib["centre"])) < PAIR_CENTRE * max(ia["extent"], ib["extent"]):
                both[b] = max(both[b], PAIR_SHARE)
        ia["pairs"] = [int(b) for b in np.nonzero(both >= PAIR_SHARE)[0]]
        if ia["pairs"]:
            ia["counterpart"] = int(max(ia["pairs"], key=lambda b: (both[b], -b)))
        ia["cover"] = {int(b): round(float(both[b]), 3) for b in ia["pairs"]}


def _classify(S: Surface, fld: dict, isl: list) -> None:
    """Each island's class (it sets the wording and the default; the geometry decides):
      'loose'       on a separate piece that is one-sided;
      'off-centre'  across the middle, or grown out of a part on the middle (its rim reaches
                    across it where the surface is a part, not the trunk): a sash, a ponytail,
                    a coil;
      then by whether it sticks out past the other side (s) and what its counterpart is:
      'posed'       both stick out, of the same shape (area, length, thickness within 25%);
      'differ'      both stick out but differ, or the counterpart is the end of a part that
                    the other side's image goes on past (a stub under a big horn's image);
      'add-on'      only one side has it (the counterpart, if any, is bare body: a pad, a
                    wing, a shield).
    An island that sinks in (the bare place where the other side's part would land, or the
    stub) takes the class of the island that sticks out over it."""
    for i in isl:
        i["sticks_out"] = i["s_share"] >= 0.5
        sh = fld["shells"][i["shell"]] if fld["shells"] else None
        if sh is not None and sh["kind"] != "main" and sh["mirror"] == "one-sided":
            i["cls"] = "loose"
        elif i["side"] == "straddles" or _reaches_middle(S, fld, i):
            i["cls"] = "off-centre"
    for i in isl:
        if i["cls"] or not i["sticks_out"]:
            continue
        j = isl[i["counterpart"]] if i["counterpart"] is not None else None
        if j is None or j["cls"] in ("loose",):
            i["cls"] = "add-on"
        elif j["sticks_out"]:
            i["cls"] = "posed" if _same_shape(S, fld, i, j) else "differ"
        elif _tube_end(S, fld, j):
            i["cls"] = "differ"
        else:
            i["cls"] = "add-on"
    for i in isl:
        if i["cls"]:
            continue
        over = [b for b in i["pairs"] if isl[b]["cls"] and isl[b]["sticks_out"]]
        if over:
            i["cls"] = isl[max(over, key=lambda b: (i["cover"].get(b, 0.0), isl[b]["area"], -b))]["cls"]
        else:
            i["cls"] = "add-on"


def _rim(S: Surface, isl: dict, width: float) -> np.ndarray:
    """The band of vertices just outside the island, about `width` wide (in rings of edges)."""
    m = np.zeros(S.n, bool)
    m[isl["verts"]] = True
    rings = int(max(1, math.ceil(width / max(S.edge, 1e-300))))
    return dilate(m, S.ev, rings) & ~m


def _reaches_middle(S: Surface, fld: dict, isl: dict) -> bool:
    """Does the island grow out of a part on the middle (a ponytail from the back of the head)?
    With its rim (2 finest quad edges wide) it holds surface on both sides of the plane beyond
    the noise band, and the surface there, near the middle, is a part: thinner than half the
    trunk (the part map's core rule). A pad that only comes near the middle across the belly
    beside it is not."""
    band = max(NOISE_TIMES * fld["noise"], KEEP_EDGE * fld["e_ref"])
    m = np.zeros(S.n, bool)
    m[isl["verts"]] = True
    m |= _rim(S, isl, MIN_EDGES * fld["e_ref"])
    x = fld["Vf"][:, 0]
    if not ((x[m] > band).any() and (x[m] < -band).any()):
        return False
    near = np.nonzero(m & (np.abs(x) <= max(band, MIN_EDGES * fld["e_ref"])))[0]
    if not len(near):
        return False
    pick, _ = voxel_sample(fld["Vf"][near], float(S.VA[near].sum()), SHELL_SAMPLES)
    return float(np.median(thickness(S, near[pick], S.size))) <= TUBE_THIN * _trunk_thickness(S, fld)


def _tube_end(S: Surface, fld: dict, isl: dict) -> bool:
    """Is the island the end of a part of its own - a stub's cap under a big horn's mirror
    image - rather than bare body under the image of a part on the other side? Both sink into
    that image; what differs is the surface around them. Around an end (a rim 1.5 times the
    island's length wide) the surface is a tube wall: its normals run across the way the island
    faces (their mean squared cosine with it at most 0.25), and the tube is a part: thinner
    than half the trunk (the part map's own core rule: the trunk is the 90th percentile of
    thickness over the surface). Bare skin under a pad carries on the way it faces (a back,
    a hip), runs round a limb that crosses it (a forearm), or is the trunk (a shoulder)."""
    v = isl["verts"]
    w = S.VA[v]
    nu = (S.VN[v] * w[:, None]).sum(0)
    if np.linalg.norm(nu) <= 0.3 * max(w.sum(), 1e-300):
        return False                                  # (faces every way: not a cap)
    nu = nu / np.linalg.norm(nu)
    rim = _rim(S, isl, TUBE_RIM * isl["extent"])
    if rim.sum() < 10:
        return False
    wb = S.VA[rim]
    if float((((S.VN[rim] @ nu) ** 2) * wb).sum()) > TUBE_WALL * max(float(wb.sum()), 1e-300):
        return False
    ri = np.nonzero(rim)[0]
    pick, _ = voxel_sample(fld["Vf"][ri], float(wb.sum()), SHELL_SAMPLES)
    t_rim = float(np.median(thickness(S, ri[pick], S.size)))
    return t_rim <= TUBE_THIN * _trunk_thickness(S, fld)


def _trunk_thickness(S: Surface, fld: dict) -> float:
    """The trunk's thickness: the 90th percentile of thickness over about 2000 points spread
    over the surface (measured once per field)."""
    if "t_trunk" not in fld:
        pick, _ = voxel_sample(fld["Vf"], S.area, TRUNK_SAMPLES)
        fld["t_trunk"] = float(np.percentile(thickness(S, pick, S.size), 90)) if len(pick) else 0.0
    return fld["t_trunk"]


def _same_shape(S: Surface, fld: dict, a: dict, b: dict) -> bool:
    """Area, length and mean thickness within 25% of each other."""
    def near(x, y):
        return abs(x - y) <= POSED_TOL * max(abs(x), abs(y), 1e-300)
    if not (near(a["area"], b["area"]) and near(a["extent"], b["extent"])):
        return False
    ta = _mean_thickness(S, fld, a)
    tb = _mean_thickness(S, fld, b)
    return near(ta, tb)


def _mean_thickness(S: Surface, fld: dict, isl: dict) -> float:
    v = isl["verts"]
    pick, _ = voxel_sample(fld["Vf"][v], isl["area"], SHELL_SAMPLES)
    return float(np.mean(thickness(S, v[pick], max(isl["extent"], S.edge))))
