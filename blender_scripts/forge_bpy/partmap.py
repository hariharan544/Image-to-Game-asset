"""The body's parts, found by thickness and shape alone: a core, parts in one piece, sub-parts.

How thick the surface is at a point (its shape diameter: how far a small cone of inward rays
travels before it leaves the surface again) tells the body's main mass from what grows out of
it, with no skeleton and no guess about what kind of body it is:

  - The core is the body's main mass: the connected region at least half as thick as the
    trunk, the trunk's thickness being the 90th percentile on the largest thick region. A
    head on a thin neck is not core: it sits on a part, with its horns and ears.
  - A part is one connected region outside the core. One thin connected region is one part:
    a membrane wing with its finger bones is one wing, a cape is one cape. A limb that only
    leans on a sheet (a leg a skirt rests on, an arm at the edge of a cape) is a part of its
    own: much thicker than the sheet, with a root of its own all round on the core, and
    round by itself.
  - A sub-part is one level down, found the same way: inside a part, the part's own core is
    the stretch from its root to its stem (its thinnest stretch near the root) and where it is
    at least half as thick as its own trunk (the 90th percentile past the stem); what grows
    out of that is a sub-part: spikes on a tail, horns, a trunk, ears and hair spikes on a head.
    (The plan measured the own core against the stem's thickness; against the part's own
    trunk past its stem, a head on a thin neck is the core of its part and its horns and ears
    grow out of it, where half the neck's thickness would take the whole head as core.)
  - A region that reaches out less than its own thickness is a bump on its host, not a part.
    The end of a part that just tapers is still the part (all of the part beyond where it
    starts, and as thick as its host there: a tentacle's last third); it is a sub-part of its
    own only when it widens again past a narrowing (a head on a neck, a hand on a wrist).
  - Shape per point, read on its own part's surface within twice its thickness: a sheet
    (wing, cape, skirt), a tube (arm, tail) or a blob. A part takes the shape most of its
    area has. The label is read at the point's own scale, so a thin fin or a spike can read
    'blob'; flatness (below) is the sheet test that decisions use.
  - Clearance: how far the surface is from the next surface along its outward normal. A sheet
    lying close to the body (a cape a few centimetres off the back) reads close.

Per part it measures (descriptors, for the classes and the rig later): shape, length, girth
profile (level loops of the distance from the root, chained by sections.loops), flatness
(median thickness / twice the median loop radius: about 1 for a tube, small for a sheet),
elongation, taper, straightness, tips, area, how much of it lies close to another surface,
where its root sits on the core (height third, front or back, centre line or side), and
whether it is thin for the triangle budget (fewer than ROUND_EDGES quads of the budget's size
fit round its stem, so the remesher could not keep it round).

exclusion_mask() gives the joint guess the vertices to leave out, per VERTEX: sheets hanging
off the core (wings, capes, skirts, fins, also when made as shells of their own), add-ons that
stick out on one side, beyond their nearest narrowing (a held sword, a shield, a cannon; the
hand that holds it and the bare place on the other side stay), and shells that are not body:
a base, a halo, a staff through a fist, a shield strapped on. A leg under a skirt stays: only
the skirt's sheet goes; a head, hands or boots made as shells of their own stay.

Principles:
  - Every threshold is a ratio of a measured size: thickness, girth, a part's own length, the
    budget's quad size. The same body at x0.01 or x100 gives the same parts.
  - The structure is read on a proxy of the surface: the mesh's vertices gathered into cells
    of an even grid (about SAMPLES cells; a little more where a cell holds two pieces), each
    connected piece of mesh inside a cell one proxy point at its lowest vertex. Two surfaces
    that only pass through the same cell stay apart. Every vertex takes the answer of its
    proxy point ("carried by cell"). The walks and loops cost what the proxy costs; the rays
    and the vertex grouping still grow with the mesh (about 3 s at 80k vertices, 7 s at 340k).
  - Deterministic: proxy points are the lowest vertex of their piece, ties go to the lowest
    index, parts are numbered by area then by their lowest vertex. No set or dict order
    decides a result.
  - Measure, don't name: shapes and descriptors only, never kinds.
  - Fail toward less: where a measure is unsure (no loop to measure, too few points) the
    answer is the plainer one: no sub-part, not thin for the budget, not left out.
  - The body is never looked for on a flat slab the rest stands on (a figurine's base made as
    its own piece); a base modelled in one piece with the body is flagged in notes.
  - Detection only: nothing here changes the mesh.

Coordinates are the mesh's own unless a matrix is given. Where a direction matters, Forge's
convention holds: Z is up, the character faces -Y, and its left is +X.
"""

from __future__ import annotations

import heapq
import math

import numpy as np

from . import sections

SAMPLES = 50_000         # the proxy has about this many cells (thickness rays go from each)
CORE_SHARE = 0.5         # the core is at least this share of the trunk's thickness
TRUNK_PERCENTILE = 90    # the trunk's thickness: this percentile on the largest thick region
CORE_PEER = 0.5          # another thick region at least this share of the largest one's area is core too
SHAPE_REACH = 2.0        # a point's shape is read on the surface within this many of its thicknesses
SHEET = 4.0              # sheet: the middle spread at least this many times the smallest
TUBE_ROUND = 2.0         # tube: the two smaller spreads within this ratio of each other...
TUBE_LONG = 3.0          # ...and the long spread at least this many times the middle one
SUB_CORE = 0.5           # a part's own core: at least this share of its own trunk's thickness (and
                         # a limb leaning on a sheet, or a bone in it: at least 1 / SUB_CORE the sheet)
BUMP = 1.0               # what reaches out less than this many of its own thicknesses is a bump
LEVELS = 16              # level loops measured along a part, from its root to its farthest point
STEM_TIE = 1.1           # the stem: the first level near the root within this of the thinnest there
WIDENS = 1.2             # a part's end is a sub-part only when it widens again by this past its root
OWN_END = 0.9            # ...and it is the part's end when it holds this share of the part beyond its start
CLOSE = 2.0              # a point lies close to another surface within this many of its thicknesses
NEIGHBOURS = 16          # the ring median reads at most this many neighbours of a point
ROUND_EDGES = 8          # (retopo.ROUND_EDGES) a round part needs this many edges round to stay round
FINEST = 30_000          # triangles of the finest export target (Unreal): its quad size is e_ref
SPECK = 8                # a shell of fewer proxy points is a speck: no rays, its smallest extent is its thickness
SHAPES = ("blob", "sheet", "tube")
BLOB, SHEET_ID, TUBE = 0, 1, 2
ADD_ON = ("add-on", "addon", "add_on", "one-sided")  # island classes exclusion_mask leaves out
STICKS_OUT = 0.5         # ...when at least this share of the island sticks out past the other side
PINCH = 0.9              # girths within this share of the narrowest count as the same narrowing
FLAT = 0.35              # a part flatter than this (flatness) is a sheet: a wing, a cape, a skirt, a fin
STEP = 2.0 / 3.0         # a part's end goes on from its host at least this thick (a horn starts at
                         # most about half as thick as the head it grows from)
PIECE = 0.02             # a piece of a shell outside the body counts when it holds this share of the shell
MIRROR_SHARE = 0.5       # a shell mirrors onto what at least this share of its mirror image lands on
TWIN = 0.25              # two shells of the same area and spreads within this share are a twin pair
SLAB = 0.25              # a flat slab: at most this share as tall as it is wide (a figurine's base)
MIRROR_SAMPLES = 256     # points of a shell whose mirror image is looked up
LOOP_CELLS = 2.0         # a loop narrower than this many proxy spacings in radius is too coarse to
                         # tell a widening from noise


# ---------------------------------------------------------------------------------------
# the result

class PartMap:
    """What build() measured.

    Per vertex (arrays as long as the mesh's vertex list):
      t          thickness: shape diameter, carried from the proxy, after a two-ring median
      clearance  distance along the outward normal to the next surface (inf: open air)
      close      lies close to another surface: clearance under CLOSE x its own thickness
      core       on the core
      shape      0 blob, 1 sheet, 2 tube (SHAPES), read within SHAPE_REACH x the thickness
      part       0 on the core, k >= 1 on part k, -1 hidden (a shell buried in the body, or a
                 vertex on no face)
      sub        k >= 1 on sub-part k (subparts[k - 1]["parent"] is its part), 0 otherwise
      shell      index into shells, -1 for a vertex on no face
      root_dist  distance over the surface from its part's root (0 on the core, inf hidden)
    Per part and sub-part: parts[k - 1], subparts[k - 1], dicts (see _describe). shells: one
    dict per shell (see _shell_census: kind main / buried / crossing / touching / loose,
    touches_core, held, holds, through, mirror, base, leaves, part). notes: plain-words
    warnings (a core that looks like a base modelled with the body).
    Sizes: area (A), size (H: sections.body_size), T_trunk, e_ref (the finest export target's
    quad size), e (the budget's quad size), budget."""

    def __init__(self, n: int):
        self.n = n
        self.t = np.zeros(n)
        self.clearance = np.full(n, np.inf)
        self.close = np.zeros(n, bool)
        self.core = np.zeros(n, bool)
        self.shape = np.zeros(n, np.int8)
        self.part = np.full(n, -1, np.int32)
        self.sub = np.zeros(n, np.int32)
        self.shell = np.full(n, -1, np.int32)
        self.root_dist = np.full(n, np.inf)
        self.parts: list = []
        self.subparts: list = []
        self.shells: list = []
        self.A = self.H = self.T_trunk = self.e_ref = self.e = 0.0
        self.budget = None
        self.main_shell = -1
        self.x0 = 0.0
        self.notes: list = []        # plain-words warnings about this map (a base fused to the body)
        self.proxy = None            # the proxy (for exclusion_mask and the tests)
        self.node = None             # proxy point of each vertex (-1: on no face)
        # the same per proxy point (what exclusion_mask reads)
        self._t_node = self._clr_node = self._shape_node = None
        self._part_node = self._sub_node = self._core_node = self._root_node = None

    def part_mask(self, k: int) -> np.ndarray:
        """Vertices of part k."""
        return self.part == k

    def sub_mask(self, k: int) -> np.ndarray:
        """Vertices of sub-part k."""
        return self.sub == k

    def summary(self) -> list:
        """One plain line per part and sub-part (for logs)."""
        out = [f"core: {int(self.core.sum())} vertices, trunk {self.T_trunk:.4g} thick; quad size "
               f"{self.e:.4g} (budget {self.budget})"]
        for d in self.parts + self.subparts:
            host = "core" if d["level"] == 1 else f"part {d['parent']}"
            out.append(f"{'part' if d['level'] == 1 else '  sub'} {d['id']} on {host}: {d['shape']}, "
                       f"{d['n']} vertices, length {d['length']:.3g}, flatness {d['flatness']:.2f}, "
                       f"elongation {d['elongation']:.2f}, taper {d['taper']:.2f}, tips {d['tips']}, "
                       f"root {' '.join(d['root_words'])}"
                       + (", thin for the budget" if d["thin_for_budget"] else ""))
        return out


# ---------------------------------------------------------------------------------------
# entry points

def build(me, budget=None, matrix=None, samples: int = SAMPLES) -> PartMap:
    """The part map of a Blender mesh. budget: the triangle budget the body will be remeshed
    to (thin_for_budget); None means the finest export target (FINEST). matrix: measure in
    that space (4x4, e.g. the object's world matrix) instead of the mesh's own."""
    from . import parts as P
    arr = P.MeshArrays(me)
    if matrix is not None:
        arr.to_world(np.asarray(matrix, float))
    T = sections.tris(arr)
    return from_arrays(arr.co, arr.nrm, T, budget, samples)


def from_arrays(V, N, T, budget=None, samples: int = SAMPLES) -> PartMap:
    """The part map of vertices V (n, 3), outward vertex normals N (n, 3) and triangles T
    (m, 3). Thickness and clearance need Blender's BVH (mathutils); the rest is numpy."""
    V = np.asarray(V, float)
    N = np.asarray(N, float)
    T = np.asarray(T, np.int64).reshape(-1, 3)
    pm = PartMap(len(V))
    pm.budget = budget
    if not len(V) or not len(T):
        return pm
    px = _Proxy(V, N, T, samples)
    pm.proxy, pm.node = px, px.node
    if not px.m:
        return pm
    pm.A = float(px.area.sum())
    pm.H = sections.body_size(V, px.T_orig)
    pm.e_ref = math.sqrt(pm.A / (FINEST / 2.0))
    pm.e = math.sqrt(pm.A / (float(budget) / 2.0)) if budget else pm.e_ref
    t, clr = _rays(px, pm.H)
    t = _ring_median(t, px, passes=2)
    _structure(pm, px, t, clr)
    return pm


# ---------------------------------------------------------------------------------------
# the proxy: one point per connected piece of mesh in each grid cell

class _Proxy:
    """The surface gathered into grid cells. Each connected piece of mesh inside a cell is one
    point, at its lowest vertex (the vertex's own position and normal). Points are linked
    where a mesh edge crosses from one piece to another, and a triangle with its corners in
    three different pieces is a proxy triangle. Exactly coincident vertices (a seam of a
    glTF import) count as one vertex."""

    def __init__(self, V, N, T, samples):
        n = len(V)
        self.V_orig = V
        canon = _canon(V)
        Tw = canon[T]
        Tw = Tw[(Tw[:, 0] != Tw[:, 1]) & (Tw[:, 1] != Tw[:, 2]) & (Tw[:, 2] != Tw[:, 0])]
        self.T_orig = Tw
        A_, B_, C_ = V[Tw[:, 0]], V[Tw[:, 1]], V[Tw[:, 2]]
        tri_area = 0.5 * np.linalg.norm(np.cross(B_ - A_, C_ - A_), axis=1)
        self.tri_area = tri_area
        varea = np.bincount(Tw.ravel(), weights=np.repeat(tri_area / 3.0, 3), minlength=n)
        used = np.zeros(n, bool)
        used[Tw.ravel()] = True
        E = _edges(Tw, n)
        total = float(tri_area.sum())
        cell = math.sqrt(total / max(int(samples), 1)) if total > 0 else 1.0
        lo = V[used].min(axis=0) if used.any() else np.zeros(3)
        q = np.floor((V - lo) / cell).astype(np.int64)
        q = np.maximum(q, 0)
        dims = q[used].max(axis=0) + 1 if used.any() else np.ones(3, np.int64)
        key = (q[:, 0] * dims[1] + q[:, 1]) * dims[2] + q[:, 2]
        same = key[E[:, 0]] == key[E[:, 1]]
        piece = sections._components(n, E[same, 0], E[same, 1])
        piece = piece[canon]
        vnode = np.full(n, -1, np.int64)
        reps, inv = np.unique(piece[used], return_inverse=True)     # each piece's lowest vertex
        vnode[used] = inv.reshape(-1)
        vnode = vnode[canon]                       # a doubled vertex goes with its twin
        self.node = vnode
        self.rep = reps                            # the vertex each proxy point stands on
        self.m = m = len(reps)
        self.P = V[reps]
        self.Nrm = N[reps]
        self.area = np.bincount(vnode[used], weights=varea[used], minlength=m)
        ne = vnode[E]
        ne = ne[(ne[:, 0] != ne[:, 1])]
        self.E = _unique_pairs(np.sort(ne, axis=1), m)
        tn = vnode[Tw]
        ok = (tn[:, 0] != tn[:, 1]) & (tn[:, 1] != tn[:, 2]) & (tn[:, 2] != tn[:, 0])
        tn = tn[ok]
        if len(tn):
            st = np.sort(tn, axis=1)
            code = (st[:, 0] * m + st[:, 1]) * m + st[:, 2]
            _, first = np.unique(code, return_index=True)
            tn = tn[np.sort(first)]
        self.T = tn
        self.cell = cell
        self.edge_len = float(np.median(np.linalg.norm(V[E[:, 0]] - V[E[:, 1]], axis=1))) if len(E) else cell
        w = np.linalg.norm(self.P[self.E[:, 0]] - self.P[self.E[:, 1]], axis=1) if len(self.E) else np.zeros(0)
        self.indptr, self.nbr, self.w = _csr(m, self.E, w)
        self.lists = (self.indptr.tolist(), self.nbr.tolist(), self.w.tolist())   # for the Python walks
        self.shell = sections._components(m, self.E[:, 0], self.E[:, 1]) if len(self.E) else np.arange(m)
        # each original triangle's shell (for the rays: a shell is measured against itself)
        self.tri_shell = self.shell[vnode[Tw[:, 0]]]


def _canon(V) -> np.ndarray:
    """For each vertex, the lowest-numbered vertex at exactly the same position."""
    o = np.lexsort((V[:, 2], V[:, 1], V[:, 0]))
    Vs = V[o]
    new = np.ones(len(V), bool)
    new[1:] = (Vs[1:] != Vs[:-1]).any(axis=1)
    grp = np.cumsum(new) - 1
    first = o[np.nonzero(new)[0]]
    canon = np.empty(len(V), np.int64)
    canon[o] = first[grp]
    return canon


def _unique_pairs(E, n) -> np.ndarray:
    if not len(E):
        return np.zeros((0, 2), np.int64)
    code = E[:, 0] * n + E[:, 1]
    u = np.unique(code)
    return np.stack([u // n, u % n], axis=1)


def _edges(T, n) -> np.ndarray:
    e = np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]])
    e = np.sort(e, axis=1)
    e = e[e[:, 0] != e[:, 1]]
    return _unique_pairs(e, n)


def _csr(m, E, w):
    """Neighbour lists (sorted by neighbour id) of a graph with edges E and lengths w."""
    a = np.concatenate([E[:, 0], E[:, 1]])
    b = np.concatenate([E[:, 1], E[:, 0]])
    ww = np.concatenate([w, w])
    o = np.lexsort((b, a))
    a, b, ww = a[o], b[o], ww[o]
    indptr = np.zeros(m + 1, np.int64)
    indptr[1:] = np.cumsum(np.bincount(a, minlength=m))
    return indptr, b, ww


# ---------------------------------------------------------------------------------------
# thickness and clearance (Blender's BVH)

def _rays(px: _Proxy, H: float):
    """Thickness (shape diameter, parts.thickness: the median of a cone of five inward rays)
    and clearance (one ray along the outward normal) at every proxy point. A shell is
    measured against itself only, so a shell buried in the trunk does not make the trunk
    thin; clearance sees every shell. A speck (fewer than SPECK points) gets its own
    smallest extent as its thickness."""
    from types import SimpleNamespace

    from . import parts as P
    m = px.m
    t = np.full(m, float(H))
    clr = np.full(m, np.inf)
    a = SimpleNamespace(co=px.P, nrm=px.Nrm, size=float(H))      # what parts.thickness reads
    shells, counts = np.unique(px.shell, return_counts=True)
    whole = None                                   # the tree of every triangle, built once
    for s, c in zip(shells.tolist(), counts.tolist()):
        idx = np.nonzero(px.shell == s)[0]
        if c < SPECK:
            ext = px.P[idx].max(axis=0) - px.P[idx].min(axis=0)
            t[idx] = float(ext.min()) if len(idx) > 1 else 0.0
            continue
        on = px.tri_shell == s
        if on.all():
            whole = whole or _local_tree(px, px.T_orig)
            tree = whole
        else:
            tree = _local_tree(px, px.T_orig[on])
        if tree is None:
            continue
        t[idx] = P.thickness(a, tree, idx, float(H))
    if len(px.T_orig):
        whole = whole or _local_tree(px, px.T_orig)
        if whole is not None:
            clr = _clearance(px, whole, float(H))
    return t, clr


def _local_tree(px: _Proxy, tri):
    """A BVH of the given original triangles, built from their own vertices only."""
    from mathutils.bvhtree import BVHTree
    if not len(tri):
        return None
    vid, inv = np.unique(tri, return_inverse=True)
    return BVHTree.FromPolygons(px.V_orig[vid].tolist(), inv.reshape(-1, 3).tolist())


def _clearance(px: _Proxy, tree, limit: float) -> np.ndarray:
    """Distance from each proxy point along its outward normal to the next surface."""
    n = px.Nrm.copy()
    ln = np.linalg.norm(n, axis=1)
    ok = ln > 1e-12
    n[ok] /= ln[ok, None]
    out = np.full(px.m, np.inf)
    orig = px.P + n * (1e-5 * limit)
    ray = tree.ray_cast
    O = orig[ok].tolist()
    D = n[ok].tolist()
    d = [math.inf] * len(O)
    for j, (o, dd) in enumerate(zip(O, D)):
        h = ray(o, dd, limit)
        if h[0] is not None:
            d[j] = h[3]
    out[ok] = d
    return out


def _ring_median(x, px: _Proxy, passes: int = 2) -> np.ndarray:
    """Each point's median with its neighbours (at most NEIGHBOURS, the lowest ids), twice:
    a two-ring median that takes the odd ray that escaped through a gap (AI noise) out."""
    x = np.asarray(x, float).copy()
    m = px.m
    deg = np.minimum(np.diff(px.indptr), NEIGHBOURS)
    if not m or not deg.max():
        return x
    rows = np.repeat(np.arange(m), deg)
    cols = np.arange(len(rows)) - np.repeat(np.cumsum(deg) - deg, deg)
    src = px.nbr[np.repeat(px.indptr[:-1], deg) + cols]
    for _ in range(passes):
        M = np.full((m, int(deg.max()) + 1), np.nan)
        M[:, 0] = x
        M[rows, cols + 1] = x[src]
        x = np.nanmedian(M, axis=1)
    return x


# ---------------------------------------------------------------------------------------
# shape per point

def _shapes(P, R, w=None, group=None) -> np.ndarray:
    """Shape of the surface around each point P[i] within about R[i]: the spreads (the
    eigenvalues of the covariance) of the proxy points in a box of side 2 R[i] round it give
    a sheet (the middle spread >= SHEET x the smallest), a tube (the two smaller within
    TUBE_ROUND of each other, the largest >= TUBE_LONG x the middle) or a blob. With
    `group`, a point reads only the points of its own group (its part): two legs side by side
    would read as one flat sheet.

    The boxes come from grids of cells of size g, sqrt(2) apart in size: a point reads the
    3 x 3 x 3 cells round its own cell in the grid whose g is nearest to 2 R / 3, so every
    point costs the same whatever its size, and each grid's cell sums are made once."""
    P = np.asarray(P, float)
    R = np.asarray(R, float)
    m = len(P)
    out = np.zeros(m, np.int8)
    if m < 4:
        return out
    c = P.mean(axis=0)
    Q = P - c
    ext = float((Q.max(axis=0) - Q.min(axis=0)).max())
    span = np.maximum(2.0 * R / 3.0, 1e-12)
    g0 = max(float(np.min(span)), ext * 1e-6)
    lev = np.round(2.0 * np.log2(span / g0)).astype(np.int64)
    lev = np.clip(lev, 0, None)
    lo = Q.min(axis=0)
    mom = np.stack([np.ones(m), Q[:, 0], Q[:, 1], Q[:, 2], Q[:, 0] * Q[:, 0], Q[:, 0] * Q[:, 1],
                    Q[:, 0] * Q[:, 2], Q[:, 1] * Q[:, 1], Q[:, 1] * Q[:, 2], Q[:, 2] * Q[:, 2]], axis=1)
    if w is not None:
        mom = mom * np.asarray(w, float)[:, None]
    mom = np.concatenate([mom, np.ones((m, 1))], axis=1)       # (and how many points)
    offs = np.array([(dx, dy, dz) for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)], np.int64)
    gid = None
    if group is not None:
        gid = np.unique(np.asarray(group), return_inverse=True)[1].reshape(-1).astype(np.int64)
    for L in np.unique(lev).tolist():
        g = g0 * 2.0 ** (L / 2.0)
        q = np.floor((Q - lo) / g).astype(np.int64) + 1
        dims = q.max(axis=0) + 2
        key = (q[:, 0] * dims[1] + q[:, 1]) * dims[2] + q[:, 2]
        cells = int(dims[0] * dims[1] * dims[2])
        if gid is not None:
            key = key + gid * cells
        uk, inv = np.unique(key, return_inverse=True)
        inv = inv.reshape(-1)
        S = np.zeros((len(uk), 11))
        for j in range(11):
            S[:, j] = np.bincount(inv, weights=mom[:, j], minlength=len(uk))
        sel = np.nonzero(lev == L)[0]
        qs = q[sel]
        acc = np.zeros((len(sel), 11))
        for dx, dy, dz in offs.tolist():
            k2 = ((qs[:, 0] + dx) * dims[1] + (qs[:, 1] + dy)) * dims[2] + (qs[:, 2] + dz)
            if gid is not None:
                k2 = k2 + gid[sel] * cells
            j = np.clip(np.searchsorted(uk, k2), 0, len(uk) - 1)
            hit = uk[j] == k2
            acc[hit] += S[j[hit]]
        cnt = np.maximum(acc[:, 0], 1e-300)
        mu = acc[:, 1:4] / cnt[:, None]
        C = np.empty((len(sel), 3, 3))
        C[:, 0, 0] = acc[:, 4] / cnt - mu[:, 0] * mu[:, 0]
        C[:, 0, 1] = C[:, 1, 0] = acc[:, 5] / cnt - mu[:, 0] * mu[:, 1]
        C[:, 0, 2] = C[:, 2, 0] = acc[:, 6] / cnt - mu[:, 0] * mu[:, 2]
        C[:, 1, 1] = acc[:, 7] / cnt - mu[:, 1] * mu[:, 1]
        C[:, 1, 2] = C[:, 2, 1] = acc[:, 8] / cnt - mu[:, 1] * mu[:, 2]
        C[:, 2, 2] = acc[:, 9] / cnt - mu[:, 2] * mu[:, 2]
        ev = np.linalg.eigvalsh(C)                    # ascending: l3 <= l2 <= l1
        l3 = np.maximum(ev[:, 0], 0.0)
        l2 = np.maximum(ev[:, 1], 0.0)
        l1 = np.maximum(ev[:, 2], 0.0)
        lab = np.zeros(len(sel), np.int8)
        sheet = l2 >= SHEET * l3
        tube = (l2 < TUBE_ROUND * l3) & (l1 >= TUBE_LONG * l2)
        lab[sheet] = SHEET_ID
        lab[tube & ~sheet] = TUBE
        lab[acc[:, 10] < 4] = BLOB
        out[sel] = lab
    return out


# ---------------------------------------------------------------------------------------
# graph helpers on the proxy

def _components(px: _Proxy, keep: np.ndarray) -> np.ndarray:
    """Connected components of the kept proxy points (label = lowest point; -1 elsewhere)."""
    E = px.E
    e = E[keep[E[:, 0]] & keep[E[:, 1]]]
    lab = sections._components(px.m, e[:, 0], e[:, 1]) if len(e) else np.arange(px.m)
    return np.where(keep, lab, -1)


def _dijkstra(px: _Proxy, sources, allowed: np.ndarray) -> np.ndarray:
    """Shortest distance over the proxy's edges from any source, through allowed points only
    (inf where unreached). Ties go to the lower point id."""
    d = np.full(px.m, np.inf)
    src = np.asarray(sources, np.int64)
    src = src[allowed[src]]
    if not len(src):
        return d
    ip, nb, ww = px.lists
    ok = allowed.tolist()
    dist = [math.inf] * px.m
    heap = []
    for s in np.unique(src).tolist():
        dist[s] = 0.0
        heap.append((0.0, s))
    heapq.heapify(heap)
    pop, push = heapq.heappop, heapq.heappush
    while heap:
        du, u = pop(heap)
        if du > dist[u]:
            continue
        for j in range(ip[u], ip[u + 1]):
            v = nb[j]
            if not ok[v]:
                continue
            nd = du + ww[j]
            if nd < dist[v]:
                dist[v] = nd
                push(heap, (nd, v))
    d[:] = dist
    return d


def _wpercentile(x, w, p: float) -> float:
    """The p-th percentile of x weighted by w."""
    x = np.asarray(x, float)
    w = np.asarray(w, float)
    if not len(x):
        return 0.0
    o = np.argsort(x, kind="stable")
    cw = np.cumsum(w[o])
    if cw[-1] <= 0:
        return float(np.percentile(x, p))
    k = int(np.searchsorted(cw, p / 100.0 * cw[-1]))
    return float(x[o][min(k, len(x) - 1)])


def _touching(px: _Proxy, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Points of set a with a neighbour in set b."""
    E = px.E
    out = np.zeros(px.m, bool)
    x = a[E[:, 0]] & b[E[:, 1]]
    out[E[x, 0]] = True
    x = a[E[:, 1]] & b[E[:, 0]]
    out[E[x, 1]] = True
    return out


# ---------------------------------------------------------------------------------------
# core, parts, sub-parts

def _structure(pm: PartMap, px: _Proxy, t: np.ndarray, clr: np.ndarray) -> None:
    m = px.m
    area = px.area
    # a separate flat slab the rest stands on (a figurine's base) is never the body's core
    slab = _support_slabs(px)
    body = ~slab if (~slab).any() else np.ones(m, bool)
    # the core: iterate the trunk's thickness on the largest thick region
    T_ = _wpercentile(t[body], area[body], TRUNK_PERCENTILE)
    for _ in range(6):
        thick = (t >= CORE_SHARE * T_) & body
        lab = _components(px, thick)
        if not thick.any():
            break
        ids, inv = np.unique(lab[thick], return_inverse=True)
        a = np.bincount(inv.reshape(-1), weights=area[thick], minlength=len(ids))
        big = int(ids[int(np.argmax(a))])
        T2 = _wpercentile(t[lab == big], area[lab == big], TRUNK_PERCENTILE)
        if abs(T2 - T_) <= 1e-9 * max(T_, 1e-300) or T2 == T_:
            T_ = T2
            break
        T_ = T2
    thick = (t >= CORE_SHARE * T_) & body
    lab = _components(px, thick)
    core = np.zeros(m, bool)
    main = -1
    if thick.any():
        ids, inv = np.unique(lab[thick], return_inverse=True)
        a = np.bincount(inv.reshape(-1), weights=area[thick], minlength=len(ids))
        k = int(np.argmax(a))
        main = int(px.shell[ids[k]])
        for i in np.nonzero(a >= CORE_PEER * a[k])[0].tolist():
            if px.shell[ids[i]] == main:
                core |= lab == ids[i]
    else:
        main = int(px.shell[int(np.argmax(np.where(body, area, -1.0)))])
    pm.T_trunk = float(T_)
    if core.any() and _is_slab(px.P[core], px.P[px.shell == main][:, 2].min()):
        # (a base modelled in one piece with the body: its thick rim is the core. Nothing here
        # tells the base from the body yet, so the part map says so instead of guessing)
        pm.notes.append("the core is a flat slab at the bottom of the body (a base or stand "
                        "modelled with it?): its parts may be wrong")
    on_main = px.shell == main
    # parts on the main shell: connected regions outside the core; bumps go back to the core
    for _ in range(3):
        free = on_main & ~core
        border = _touching(px, free, core)
        d0 = _dijkstra(px, np.nonzero(border)[0], free)
        comp = _components(px, free)
        changed = False
        for c in np.unique(comp[free]).tolist():
            sel = comp == c
            reach = float(np.max(np.where(np.isfinite(d0[sel]), d0[sel], 0.0)))
            tm = float(np.median(t[sel]))
            if reach < BUMP * tm:
                core |= sel
                changed = True
        if not changed:
            break
    free = on_main & ~core
    comp = _split_leaning(px, free, core, t)
    # shells other than the main one
    pm.x0 = float(np.median(px.P[core, 0])) if core.any() else float(np.median(px.P[:, 0]))
    shells = _shell_census(px, main, core, t, pm.x0, slab)
    # number the parts: by area (largest first), then by lowest point
    groups = []
    for c in np.unique(comp[free]).tolist():
        sel = comp == c
        groups.append((sel, None))
    for sh in shells:
        if sh["kind"] in ("main", "buried"):
            continue
        groups.append((px.shell == sh["id"], sh))
    order = sorted(range(len(groups)), key=lambda i: (-float(area[groups[i][0]].sum()),
                                                      int(np.argmax(groups[i][0]))))
    part = np.full(m, -1, np.int32)
    part[core] = 0
    root_dist = np.full(m, np.inf)
    root_dist[core] = 0.0
    frame = _core_frame(px, core, pm.x0)
    descs = []
    for k, i in enumerate(order, start=1):
        sel, sh = groups[i]
        part[sel] = k
        if sh is None:
            root = _touching(px, sel, core)
            root = _main_root(px, root)
        else:
            sh["part"] = k
            root = sel & sh["root"]
            if not root.any():
                cen = frame["centre"]
                idx = np.nonzero(sel)[0]
                root = np.zeros(m, bool)
                root[idx[int(np.argmin(np.linalg.norm(px.P[idx] - cen, axis=1)))]] = True
        d = _dijkstra(px, np.nonzero(root)[0], sel)
        d[~sel] = np.inf
        root_dist[sel] = np.where(np.isfinite(d[sel]), d[sel], 0.0)
        desc = _describe(px, sel, root, root_dist, t, clr, pm, frame)
        desc.update(id=k, parent=0, level=1, shell=sh["kind"] if sh else "main",
                    touches_core=bool(sh["touches_core"]) if sh else True)
        descs.append(desc)
    # sub-parts, one level down
    sub = np.zeros(m, np.int32)
    subs = []
    for desc in descs:
        k = desc["id"]
        for sel_s, root_s in _subparts(px, part == k, root_dist, t, desc):
            subs.append((k, sel_s, root_s))
    subs.sort(key=lambda s: (s[0], -float(area[s[1]].sum()), int(np.argmax(s[1]))))
    sub_descs = []
    sub_dist = np.full(m, np.inf)
    for j, (k, sel_s, root_s) in enumerate(subs, start=1):
        sub[sel_s] = j
        d = _dijkstra(px, np.nonzero(root_s)[0], sel_s)
        sub_dist[sel_s] = np.where(np.isfinite(d[sel_s]), d[sel_s], 0.0)
        desc = _describe(px, sel_s, root_s, sub_dist, t, clr, pm, frame)
        desc.update(id=j, parent=k, level=2, shell=descs[k - 1]["shell"],
                    touches_core=descs[k - 1]["touches_core"])
        sub_descs.append(desc)
        descs[k - 1]["subparts"].append(j)
    # shape per point, read within its own part or sub-part; each takes its majority
    grp = np.where(part >= 0, part, -1).astype(np.int64) * (len(sub_descs) + 1) + sub
    shape = _shapes(px.P, SHAPE_REACH * t, px.area, grp)
    for desc in descs:
        _shape_of(desc, (part == desc["id"]) & (sub == 0), shape, area)
    for desc in sub_descs:
        _shape_of(desc, sub == desc["id"], shape, area)
    # per vertex, carried by cell
    v = px.node
    has = v >= 0
    vi = np.where(has, v, 0)
    pm.t = np.where(has, t[vi], 0.0)
    pm.clearance = np.where(has, clr[vi], np.inf)
    pm.close = pm.clearance < CLOSE * pm.t
    pm.core = has & core[vi]
    pm.shape = np.where(has, shape[vi], BLOB).astype(np.int8)
    pm.part = np.where(has, part[vi], -1).astype(np.int32)
    pm.sub = np.where(has, sub[vi], 0).astype(np.int32)
    pm.shell = np.where(has, px.shell[vi], -1).astype(np.int32)
    pm.root_dist = np.where(has, root_dist[vi], np.inf)
    pm.parts, pm.subparts = descs, sub_descs
    pm.main_shell = main
    for sh in shells:
        sh.pop("root", None)
        sh["verts"] = int((pm.shell == sh["id"]).sum())
    pm.shells = shells
    pm._t_node, pm._clr_node, pm._shape_node = t, clr, shape
    pm._part_node, pm._sub_node, pm._core_node, pm._root_node = part, sub, core, root_dist


def _border(px: _Proxy, a: np.ndarray, b: np.ndarray) -> float:
    """Length of the proxy edges between point sets a and b."""
    E = px.E
    x = (a[E[:, 0]] & b[E[:, 1]]) | (a[E[:, 1]] & b[E[:, 0]])
    return float(np.linalg.norm(px.P[E[x, 0]] - px.P[E[x, 1]], axis=1).sum())


def _split_leaning(px: _Proxy, free: np.ndarray, core: np.ndarray, t: np.ndarray) -> np.ndarray:
    """Group the points outside the core into parts (label = the part's lowest point, -1
    elsewhere). One thin connected region is one part. But a region of it at least
    1 / SUB_CORE times as thick as the region's thin quarter (its 25th percentile) is a part
    of its own when it has a root of its own on the core (it meets the core along at least
    its own girth, pi x its thickness), reaches out from there at least its own thickness, and
    is a limb by itself (round it, its loops are at least half as wide as it is thick): a leg
    a skirt rests on, an arm at the edge of a cape, a calf a cape's fold lies on. A wing's
    finger bones are neither that much thicker than its membrane nor round by themselves, and
    a head reaches the core only through its neck, so they stay with their part. What is left
    of the thin region is still one part where it reaches the core, even in pieces (a skirt's
    front and back, parted where it rests on the legs); a piece that no longer reaches the
    core (a shield on a forearm) goes to the part it shares the longest border with."""
    area = px.area
    comp = _components(px, free)
    out = comp.copy()
    for c in np.unique(comp[free]).tolist():
        C = comp == c
        t_low = _wpercentile(t[C], area[C], 25)
        thick = C & (t >= t_low / SUB_CORE)
        if not thick.any() or thick.sum() == C.sum():
            continue
        lab = _components(px, thick)
        taken = np.zeros(px.m, bool)
        for r in np.unique(lab[thick]).tolist():
            R = lab == r
            band = _touching(px, R, core)
            if not band.any():
                continue
            tR = float(np.median(t[R]))
            # its own root: it meets the core all round (along at least its own girth), not
            # with one flank like a bone inside a membrane
            if _border(px, R, core) < math.pi * tR:
                continue
            dR = _dijkstra(px, np.nonzero(band)[0], R)
            reach = float(np.max(np.where(np.isfinite(dR[R]), dR[R], 0.0)))
            if reach < BUMP * tR:
                continue
            # and a limb of its own: round it, its loops are at least half as wide as it is
            # thick (a strip of bone cut out of a membrane is not)
            rs = [x["r"] for x in _levels(px, R, np.where(R, dR, np.inf), t, reach)]
            rs = np.array([r for r in rs if np.isfinite(r) and r > 0])
            if not len(rs) or tR > float(np.median(rs)) * 2.0 / SUB_CORE:
                continue
            taken |= R
            out[R] = r
        if not taken.any():
            continue
        rest = C & ~taken
        lab2 = _components(px, rest)
        # what is left of the thin region stays one part where it reaches the core, even when
        # the limbs it rested on part it in pieces (a skirt's front and back)
        rooted = [q for q in np.unique(lab2[rest]).tolist() if _touching(px, lab2 == q, core).any()]
        if rooted:
            lab2[np.isin(lab2, rooted) & rest] = min(rooted)
        out[rest] = lab2[rest]
        E = px.E
        for q in np.unique(lab2[rest]).tolist():
            Q = lab2 == q
            if _touching(px, Q, core).any():
                continue
            a = np.concatenate([out[E[Q[E[:, 0]] & ~Q[E[:, 1]] & C[E[:, 1]], 1]],
                                out[E[Q[E[:, 1]] & ~Q[E[:, 0]] & C[E[:, 0]], 0]]])
            if len(a):
                vals, cnt = np.unique(a, return_counts=True)
                out[Q] = int(vals[int(np.argmax(cnt))])
    return out


def _main_root(px: _Proxy, band: np.ndarray) -> np.ndarray:
    """Of a part's points next to the core, the connected piece of the band that runs
    longest (its root; the others are contacts). Pieces are linked through the band and its
    one ring, so a band one point wide still holds together."""
    if not band.any():
        return band
    grow = band.copy()
    E = px.E
    x = band[E[:, 0]] | band[E[:, 1]]
    grow[E[x, 0]] = True
    grow[E[x, 1]] = True
    lab = _components(px, grow)
    ids = np.unique(lab[band])
    if len(ids) == 1:
        return band
    size = [float(px.area[band & (lab == i)].sum()) for i in ids.tolist()]
    best = int(ids[int(np.argmax(size))])
    return band & (lab == best)


def _core_frame(px: _Proxy, core: np.ndarray, x0: float) -> dict:
    P = px.P[core] if core.any() else px.P
    w = px.area[core] if core.any() else px.area
    lo, hi = P.min(axis=0), P.max(axis=0)
    cen = (w[:, None] * P).sum(axis=0) / max(float(w.sum()), 1e-300)
    return {"lo": lo, "hi": hi, "centre": cen, "x0": x0}


def _support_slabs(px: _Proxy) -> np.ndarray:
    """The proxy points of shells that are a flat slab the rest of the model stands on (a
    figurine's base, a stand): lying flat, at most SLAB as tall as it is wide (Z is up), with
    every other shell above its middle and the rest's centre over it. Never the body's core."""
    out = np.zeros(px.m, bool)
    shells = np.unique(px.shell)
    if len(shells) < 2:
        return out
    for s in shells.tolist():
        sel = px.shell == s
        rest = ~sel
        if sel.sum() < SPECK or not rest.any():
            continue
        P = px.P[sel]
        lo, hi = P.min(axis=0), P.max(axis=0)
        if not _is_slab(P, float(lo[2])):
            continue
        Pr = px.P[rest]
        wr = px.area[rest]
        if float(Pr[:, 2].min()) < 0.5 * float(lo[2] + hi[2]) or float(wr.sum()) <= 0:
            continue
        c = (wr[:, None] * Pr).sum(axis=0) / float(wr.sum())
        if lo[0] <= c[0] <= hi[0] and lo[1] <= c[1] <= hi[1]:
            out |= sel
    return out


def _is_slab(P, floor: float) -> bool:
    """Points P make a flat slab lying at the floor height: at most SLAB as tall as the
    narrower of its two widths, its lowest point the floor (within its own height)."""
    if len(P) < SPECK:
        return False
    lo, hi = P.min(axis=0), P.max(axis=0)
    ext = hi - lo
    height = float(ext[2])
    return bool(height <= SLAB * float(min(ext[0], ext[1])) and float(lo[2]) <= floor + height)


def _inside_of(tree, P) -> tuple:
    """For points P against a closed surface (a BVH): inside (the nearest face's normal points
    away), the distance to it, and that face's index (-1: none found)."""
    n = len(P)
    ins = np.zeros(n, bool)
    dist = np.full(n, np.inf)
    face = np.full(n, -1, np.int64)
    for i, p in enumerate(np.asarray(P, float).tolist()):
        hit = tree.find_nearest(p)
        if hit[0] is None:
            continue
        loc, nrm, fi, d = hit
        ins[i] = (p[0] - loc[0]) * nrm[0] + (p[1] - loc[1]) * nrm[1] + (p[2] - loc[2]) * nrm[2] < 0
        dist[i] = d
        face[i] = fi
    return ins, dist, face


def _shell_census(px: _Proxy, main: int, core: np.ndarray, t: np.ndarray, x0: float, slab: np.ndarray) -> list:
    """Each shell other than the main one, against the main shell:
      kind          buried (all inside it), crossing (partly inside: a staff through a fist, a
                    head pushed onto its neck), touching (outside, within two edges of it) or
                    loose (a halo);
      touches_core  inside or within two edges of the core;
      held          share of its area inside the main shell (a staff's grip inside the fist);
      holds         the main shell's area inside it, as a share of its own area (the top of a
                    neck inside a head, an arm's end inside a hand, a leg's inside a boot);
      through       outside the main shell it is two or more pieces (a staff or a sword
                    through a fist: both ends come out), not one (a head on its neck);
      mirror        'self' (its mirror image across the body's middle x0 lands on itself: a
                    head, a belt), 'twin' (on another shell or on the body: a pair of hands or
                    boots; or another shell of the same area and spreads, posed elsewhere) or
                    'one-sided';
      base          a flat slab the rest stands on (slab: _support_slabs);
      leaves        it leaves the joint guess (exclusion_mask): a base; a loose shell; or one
                    that is not on the core and either comes through the body (a held staff)
                    or neither holds the end of a part (more of the body inside it than of it
                    inside the body) nor has a twin: a halo grazing the head, a shield strapped
                    to a forearm, a torch held at its end. A head on its neck, a helmet, a
                    pair of hands or boots stay."""
    from mathutils.bvhtree import BVHTree
    from mathutils.kdtree import KDTree
    out = []
    shells = np.unique(px.shell)
    area = px.area
    sarea = {s: float(area[px.shell == s].sum()) for s in shells.tolist()}
    order = sorted(shells.tolist(), key=lambda s: (-sarea[s], s))
    tri_main = px.T_orig[px.tri_shell == main]
    tree = None
    core_tri = None
    if len(tri_main) and len(shells) > 1:
        vid, inv = np.unique(tri_main, return_inverse=True)
        tree = BVHTree.FromPolygons(px.V_orig[vid].tolist(), inv.reshape(-1, 3).tolist())
        vcore = core[px.node[tri_main]]
        core_tri = vcore.sum(axis=1) >= 2
    tol = 2.0 * px.edge_len
    kd = None
    stats = None
    if len(shells) > 1:
        kd = KDTree(px.m)
        for i, p in enumerate(px.P.tolist()):
            kd.insert(p, i)
        kd.balance()
        stats = _shell_spreads(px, shells)
    on_main = px.shell == main
    for s in order:
        sel = px.shell == s
        if s == main:
            out.append({"id": s, "kind": "main", "touches_core": True, "held": 0.0, "holds": 0.0,
                        "through": False, "mirror": "self", "base": False, "leaves": False, "part": 0,
                        "root": np.zeros(px.m, bool)})
            continue
        idx = np.nonzero(sel)[0]
        inside = np.zeros(px.m, bool)
        near = np.zeros(px.m, bool)
        on_core = np.zeros(px.m, bool)
        holds = 0.0
        if tree is not None:
            ins, dist, fi = _inside_of(tree, px.P[idx])
            inside[idx] = ins
            near[idx] = ~ins & (dist <= tol)
            on_core[idx] = (ins | (dist <= tol)) & (fi >= 0) & core_tri[np.maximum(fi, 0)]
            # the main shell inside this one (only points within its box can be)
            lo, hi = px.P[idx].min(axis=0) - tol, px.P[idx].max(axis=0) + tol
            cand = np.nonzero(on_main & (px.P >= lo).all(axis=1) & (px.P <= hi).all(axis=1))[0]
            stree = _local_tree(px, px.T_orig[px.tri_shell == s])
            if len(cand) and stree is not None:
                ins_m = _inside_of(stree, px.P[cand])[0]
                holds = float(area[cand[ins_m]].sum())
        n_in = int(inside[idx].sum())
        if n_in == len(idx):
            kind = "buried"
        elif n_in:
            kind = "crossing"
        elif near[idx].any():
            kind = "touching"
        else:
            kind = "loose"
        a_s = max(sarea[s], 1e-300)
        held = float(area[inside].sum()) / a_s
        # outside the main shell: one piece (it caps something) or two or more (it comes through)
        through = False
        if n_in:
            outside = sel & ~inside
            lab = _components(px, outside)
            big = 0
            for c in np.unique(lab[outside]).tolist():
                q = lab == c
                if q.sum() >= SPECK and float(area[q].sum()) >= PIECE * a_s:
                    big += 1
            through = big >= 2
        mirror = _mirror_of(px, kd, s, idx, t, x0, sarea, order, main, stats)
        base = bool(slab[idx].all())
        touches = bool(on_core[idx].any())
        holds_end = holds / a_s > held
        leaves = base or kind == "loose" or (
            kind != "buried" and not touches and (through or not (holds_end or mirror == "twin")))
        out.append({"id": s, "kind": kind, "touches_core": touches, "held": held, "holds": holds / a_s,
                    "through": through, "mirror": mirror, "base": base, "leaves": bool(leaves),
                    "part": -1, "root": inside | near})
    return out


def _shell_spreads(px: _Proxy, shells: np.ndarray) -> dict:
    """Per shell id: its centre and its three spreads (standard deviations along its principal
    axes, smallest first) over its proxy points."""
    _, inv = np.unique(px.shell, return_inverse=True)
    inv = inv.reshape(-1)
    k = len(shells)
    cnt = np.maximum(np.bincount(inv, minlength=k).astype(float), 1.0)
    P = px.P
    mu = np.stack([np.bincount(inv, weights=P[:, j], minlength=k) for j in range(3)], axis=1) / cnt[:, None]
    C = np.empty((k, 3, 3))
    for a in range(3):
        for b in range(a, 3):
            c = np.bincount(inv, weights=P[:, a] * P[:, b], minlength=k) / cnt - mu[:, a] * mu[:, b]
            C[:, a, b] = C[:, b, a] = c
    sp = np.sqrt(np.maximum(np.linalg.eigvalsh(C), 0.0))
    return {int(sid): (mu[i], sp[i]) for i, sid in enumerate(shells.tolist())}


def _mirror_of(px: _Proxy, kd, s: int, idx: np.ndarray, t: np.ndarray, x0: float, sarea: dict,
               order: list, main: int, stats: dict | None) -> str:
    """Where a shell's mirror image across the body's middle (x = x0; left is +X) lands: on
    itself ('self'), on another shell or the body ('twin'), or nowhere ('one-sided'). A shell
    of the same area and spreads on the other side is a twin in another pose (a raised hand)."""
    if kd is None or not len(idx):
        return "one-sided"
    step = max(1, len(idx) // MIRROR_SAMPLES)
    smp = idx[::step]
    tol = max(2.0 * px.cell, 0.5 * float(np.median(t[idx])))
    hits = []
    for p in px.P[smp].tolist():
        _co, j, d = kd.find((2.0 * x0 - p[0], p[1], p[2]))
        hits.append(int(px.shell[j]) if j is not None and d <= tol else -1)
    hits = np.asarray(hits)
    if float((hits == s).mean()) >= MIRROR_SHARE:
        return "self"
    if float(((hits >= 0) & (hits != s)).mean()) >= MIRROR_SHARE:
        return "twin"
    # a twin in another pose: about the same area and spreads, its middle on the other side
    if stats is None or len(idx) < SPECK:
        return "one-sided"
    c, sp = stats[s]
    for o in order:
        if o in (s, main) or abs(sarea[o] / max(sarea[s], 1e-300) - 1.0) > TWIN:
            continue
        cq, sq = stats[o]
        if (cq[0] - x0) * (c[0] - x0) < 0 and np.all(np.abs(sq - sp) <= TWIN * np.maximum(sp, 1e-300)):
            return "twin"
    return "one-sided"


def _levels(px: _Proxy, sel: np.ndarray, dist: np.ndarray, t: np.ndarray, length: float):
    """Level loops of the distance from the root along a part: LEVELS levels evenly from the
    root to the farthest point. Per level: its distance, the girth (perimeter / 2 pi of its
    longest loop, closed loops first), the loop count, the longest loop's centre, and the
    median thickness of the part's points near that level."""
    out = []
    if length <= 0:
        return out
    Tm = px.T[sel[px.T].all(axis=1)] if len(px.T) else np.zeros((0, 3), np.int64)
    dl = length / LEVELS
    for k in range(LEVELS):
        c = length * (k + 0.5) / LEVELS
        near = sel & (np.abs(dist - c) <= 0.5 * dl)
        tk = float(np.median(t[near])) if near.any() else float("nan")
        r, nloops, cen = float("nan"), 0, None
        if len(Tm):
            segs, keys = _level_cut(px.P, Tm, dist, c)
            lps = sections.loops(segs, keys) if len(segs) else []
            if lps:
                closed = [lp for lp in lps if lp["closed"]]
                pool = closed or lps
                per = [_perimeter(lp) for lp in pool]
                j = int(np.argmax(per))
                r = per[j] / (2.0 * math.pi)
                nloops = len(closed)
                cen = sections.loop_props(pool[j])["centroid"]
        out.append({"d": c, "r": r, "loops": nloops, "t": tk, "centre": cen})
    return out


def _perimeter(lp: dict) -> float:
    """Length of a sections.loops() loop (a closed one goes back to its start)."""
    P = np.vstack([lp["pts"], lp["pts"][:1]]) if lp["closed"] else lp["pts"]
    return float(np.linalg.norm(np.diff(P, axis=0), axis=1).sum())


def _level_cut(V, T, f, c):
    """Where the per-vertex field f crosses the value c on the triangles T, as sections.cut
    gives a plane's crossing: (segs, keys), one segment per crossed triangle, each end on a
    mesh edge (low id, high id) at exactly the same point for both triangles sharing it. A
    vertex exactly at c counts as below."""
    up = f[T] > c
    cnt = up.sum(axis=1)
    hit = (cnt == 1) | (cnt == 2)
    if not hit.any():
        return np.zeros((0, 2, 3)), np.zeros((0, 2, 2), np.int64)
    Tt, upt = T[hit], up[hit]
    lone_up = upt.sum(axis=1) == 1
    lone = np.where(lone_up, np.argmax(upt, axis=1), np.argmin(upt, axis=1))
    r = np.arange(len(Tt))
    L, A, B = Tt[r, lone], Tt[r, (lone + 1) % 3], Tt[r, (lone + 2) % 3]
    e_la = np.sort(np.stack([L, A], axis=1), axis=1)
    e_bl = np.sort(np.stack([B, L], axis=1), axis=1)
    keys = np.stack([np.where(lone_up[:, None], e_la, e_bl), np.where(lone_up[:, None], e_bl, e_la)], axis=1)
    ek = keys.reshape(-1, 2)
    a_up = f[ek[:, 0]] > c
    hi = np.where(a_up, ek[:, 0], ek[:, 1])
    lo = np.where(a_up, ek[:, 1], ek[:, 0])
    fh, fl = f[hi], f[lo]
    s = (c - fl) / np.where(fh != fl, fh - fl, 1.0)
    X = V[lo] + s[:, None] * (V[hi] - V[lo])
    return X.reshape(-1, 2, 3), keys


def _tips(px: _Proxy, sel: np.ndarray, dist: np.ndarray, rise: float) -> int:
    """How many ends the part has: peaks of the distance from the root that rise at least
    `rise` above where they join a higher peak (an antler's tines count, a lump on a tube
    does not). At least one for a part with any point."""
    idx = np.nonzero(sel & np.isfinite(dist))[0]
    if not len(idx):
        return 0
    order = idx[np.lexsort((idx, -dist[idx]))]
    parent = {}
    peak = {}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    ip, nb, _w = px.lists
    tips = 1
    dl = dist.tolist()
    for u in order.tolist():
        roots = []
        for j in range(ip[u], ip[u + 1]):
            v = nb[j]
            if v in parent:
                rv = find(v)
                if rv not in roots:
                    roots.append(rv)
        parent[u] = u
        if not roots:
            peak[u] = dl[u]
            continue
        roots.sort(key=lambda r_: (-peak[r_], r_))
        top = roots[0]
        for r_ in roots[1:]:
            if peak[r_] - dl[u] >= rise:
                tips += 1
            parent[r_] = top
        parent[u] = top
    return tips


def _shape_of(desc: dict, sel: np.ndarray, shape: np.ndarray, area: np.ndarray) -> None:
    """A part's shape: the one most of its area has (a part with sub-parts: without them)."""
    a = float(area[sel].sum())
    shares = [float(area[sel & (shape == s)].sum()) / max(a, 1e-300) for s in range(3)]
    desc["shape"] = SHAPES[int(np.argmax(shares))]
    desc["shape_share"] = dict(zip(SHAPES, shares))


def _describe(px: _Proxy, sel, root, dist, t, clr, pm: PartMap, frame) -> dict:
    """The descriptors of one part (or sub-part): its points `sel`, its root points `root`,
    the distance from its root `dist`. Its shape comes later (_shape_of).

      n, area        proxy points, surface area
      length         the farthest distance over its surface from its root
      girth          per level (LEVELS, root to tip): (distance, loop radius = perimeter /
                     2 pi of its longest loop, closed loops, median thickness there)
      t_median       median thickness; t_stem, r_stem: thickness and loop radius at the stem
                     (the thinnest level in the first quarter, the first within STEM_TIE)
      flatness       t_median / (2 x the median loop radius): about 1 for a tube, small for
                     a sheet (a membrane's loop wraps its whole width)
      elongation     length / (2 x the median loop radius)
      taper          the loop radius of the last quarter / r_stem (a horn narrows, a tube
                     keeps its girth)
      straightness   chord / path of the loop centres from the stem to the tip
      tips           ends: peaks of the distance from the root (_tips)
      close_share    share of its area lying close to another surface (CLOSE)
      root, r_root, root_words   centre and spread of its root, where it sits (_root_words)
      thin_for_budget  2 pi r_stem < ROUND_EDGES x the budget's quad size: the remesher
                     could not keep it round at the body's quad size. Parts and sub-parts
                     alike: a horn or an ear thin for a small budget is a candidate too
      stem_share     t_stem / the body's trunk thickness T_trunk: how thin it is against the
                     body, whatever the budget (today's cut rule reads thickness against the
                     body's size)"""
    area = px.area
    a = float(area[sel].sum())
    d = np.where(sel, dist, np.nan)
    length = float(np.nanmax(d)) if sel.any() else 0.0
    if not np.isfinite(length):
        length = 0.0
    tmed = _wpercentile(t[sel], area[sel], 50) if sel.any() else 0.0
    lv = _levels(px, sel, dist, t, length)
    rs = np.array([x["r"] for x in lv], float)
    ts = np.array([x["t"] for x in lv], float)
    good = np.isfinite(rs) & (rs > 0)
    r_med = float(np.median(rs[good])) if good.any() else float("nan")
    # the stem: the thinnest level near the root, in the first quarter (the first one within
    # STEM_TIE of it): past that, what sits on the part (a shield on a forearm) would count
    half = max(1, LEVELS // 4)
    first = np.isfinite(ts[:half])
    k_stem = None
    if first.any():
        tmin = float(np.nanmin(ts[:half]))
        for k in range(half):
            if np.isfinite(ts[k]) and ts[k] <= STEM_TIE * tmin:
                k_stem = k
                break
    t_stem = float(ts[k_stem]) if k_stem is not None else tmed
    r_stem = float(rs[k_stem]) if k_stem is not None and good[k_stem] else float("nan")
    if not np.isfinite(r_stem) and good.any():
        r_stem = float(rs[good][0])
    flat = tmed / (2.0 * r_med) if np.isfinite(r_med) and r_med > 0 else float("nan")
    elong = length / (2.0 * r_med) if np.isfinite(r_med) and r_med > 0 else float("nan")
    outer = good & (np.arange(len(rs)) >= int(0.75 * LEVELS))
    taper = float(np.median(rs[outer])) / r_stem if outer.any() and np.isfinite(r_stem) and r_stem > 0 \
        else float("nan")
    cs = [x["centre"] for x in lv[(k_stem or 0):] if x["centre"] is not None]
    straight = float("nan")
    if len(cs) >= 2:
        C = np.asarray(cs)
        arc = float(np.linalg.norm(np.diff(C, axis=0), axis=1).sum())
        straight = float(np.linalg.norm(C[-1] - C[0])) / arc if arc > 0 else 1.0
    tips = _tips(px, sel, dist, max(tmed, length / LEVELS))
    rp = px.P[root] if root.any() else px.P[sel][:1]
    rw = area[root] if root.any() else np.ones(len(rp))
    rc = (rw[:, None] * rp).sum(axis=0) / max(float(rw.sum()), 1e-300)
    r_root = float(np.sqrt(np.average(((rp - rc) ** 2).sum(axis=1), weights=rw))) if len(rp) > 1 else 0.0
    close = float(area[sel & (clr < CLOSE * t)].sum()) / max(a, 1e-300)
    thin = bool(np.isfinite(r_stem) and r_stem > 0 and 2.0 * math.pi * r_stem < ROUND_EDGES * pm.e)
    return {
        "n": int(sel.sum()), "area": a, "shape": SHAPES[BLOB], "shape_share": {},
        "length": length, "t_median": tmed, "t_stem": t_stem, "r_stem": r_stem, "r_median": r_med,
        "girth": [(float(x["d"]), float(x["r"]), int(x["loops"]), float(x["t"])) for x in lv],
        "flatness": float(flat), "elongation": float(elong), "taper": float(taper),
        "straightness": float(straight), "tips": int(tips), "close_share": close,
        "root": tuple(float(x) for x in rc), "r_root": r_root,
        "root_words": _root_words(rc, r_root, frame),
        "thin_for_budget": thin, "stem_share": float(t_stem / pm.T_trunk) if pm.T_trunk > 0 else float("nan"),
        "subparts": [],
        "_stem_d": float(lv[k_stem]["d"]) if k_stem is not None and lv else 0.0,
        "_dl": length / LEVELS if length > 0 else 0.0,
    }


def _root_words(rc, r_root: float, frame: dict) -> tuple:
    """Where a root sits on the core: height third (low / middle / high), front / middle /
    back (the character faces -Y), and centre line or side (left is +X)."""
    lo, hi, cen, x0 = frame["lo"], frame["hi"], frame["centre"], frame["x0"]
    hz = max(float(hi[2] - lo[2]), 1e-300)
    f = (float(rc[2]) - float(lo[2])) / hz
    height = "low" if f < 1 / 3 else ("middle" if f < 2 / 3 else "high")
    hy = max(0.5 * float(hi[1] - lo[1]), 1e-300)
    g = (float(rc[1]) - float(cen[1])) / hy
    depth = "front" if g < -1 / 3 else ("back" if g > 1 / 3 else "middle")
    hx = max(0.5 * float(hi[0] - lo[0]), 1e-300)
    dx = float(rc[0]) - x0
    side = "centre" if abs(dx) <= max(0.5 * r_root, hx / 6.0) else ("left" if dx > 0 else "right")
    return (height, depth, side)


def _subparts(px: _Proxy, sel: np.ndarray, dist: np.ndarray, t: np.ndarray, desc: dict) -> list:
    """The sub-parts of one part, found the way the parts are found on the body, one level
    down. The part's own trunk is the TRUNK_PERCENTILE of its thickness past its stem (a
    head past its neck, a tail past the rump's fillet); its own core is the stretch from its
    root to its stem, with its largest region at least SUB_CORE of its own trunk, any such
    region that touches that stretch, and whatever runs between two of these pieces (a tail
    between the rump and its tuft). What grows out of the part's own core is a sub-part
    (horns, a trunk and ears on a head, spikes on a tail, a shield on a forearm), unless it is
    a bump (it reaches out less than its own thickness) or the part's own end that only tapers
    (_own_end, and it never widens again: _widens)."""
    if not sel.any():
        return []
    stem_d = desc["_stem_d"] + desc["_dl"]
    past = sel & (dist >= desc["_stem_d"])
    if not past.any():
        return []
    T_own = _wpercentile(t[past], px.area[past], TRUNK_PERCENTILE)
    if not np.isfinite(T_own) or T_own <= 0:
        return []
    stretch = sel & (dist <= stem_d)
    own = sel & (t >= SUB_CORE * T_own) & ~stretch
    lab = _components(px, own)
    keep = np.zeros(px.m, bool)
    if own.any():
        ids, inv = np.unique(lab[own], return_inverse=True)
        a = np.bincount(inv.reshape(-1), weights=px.area[own], minlength=len(ids))
        keep |= lab == ids[int(np.argmax(a))]
        near = np.unique(lab[_touching(px, own, stretch)])
        keep |= np.isin(lab, near[near >= 0]) & own
    subcore = stretch | keep
    rest = sel & ~subcore
    comp = _components(px, rest)
    # a stretch between two pieces of the part's own core (a tail between the rump and its
    # tuft, a neck below a head) is part of that core, not something growing out of it
    pieces = _components(px, subcore)
    for c in np.unique(comp[rest]).tolist():
        q = comp == c
        if len(np.unique(pieces[_touching(px, subcore, q)])) >= 2:
            subcore |= q
    rest = sel & ~subcore
    comp = _components(px, rest)
    out = []
    dl = max(desc["_dl"], 1e-300)
    for c in np.unique(comp[rest]).tolist():
        q = comp == c
        root = _touching(px, q, subcore)
        if not root.any():
            continue
        dq = _dijkstra(px, np.nonzero(root)[0], q)
        reach = float(np.max(np.where(np.isfinite(dq[q]), dq[q], 0.0)))
        tq = float(np.median(t[q]))
        if reach < BUMP * tq:
            continue
        if _own_end(px, sel, dist, t, q, dq, root, subcore, reach, dl) and not _widens(px, q, dq, reach):
            continue
        out.append((q, root))
    return out


def _own_end(px: _Proxy, sel, dist, t, q, dq, root, subcore, reach: float, dl: float) -> bool:
    """Is region q the part's own end, which only goes on from the part's own core (a tail's
    or a tentacle's tapering last third), rather than something growing out of it?

      - it is all of the part that lies beyond where it starts: at least OWN_END of the part's
        area farther from the part's root than q's root ring reaches (a horn has the rest of
        the head beside it, one of two legs hanging from a body the other leg). Measured beyond the ring's
        farthest point, so a curved tube, whose levels of the root distance cut it obliquely,
        is read the same as a straight one;
      - and it goes on at its host's thickness: where it starts it is at least STEP as thick
        as the host round its root (a spike or a horn starts much thinner than the head it
        grows from; a tube that tapers is about as thick on both sides of the line)."""
    d_r = float(np.max(dist[root]))
    beyond = sel & (dist > d_r)
    a_b = float(px.area[beyond].sum())
    if a_b <= 0 or float(px.area[beyond & q].sum()) < OWN_END * a_b:
        return False
    host = _touching(px, subcore, q)
    start = q & (dq <= min(dl, reach))
    if not host.any() or not start.any():
        return False
    return float(np.median(t[start])) >= STEP * float(np.median(t[host]))


def _widens(px: _Proxy, q: np.ndarray, dq: np.ndarray, reach: float) -> bool:
    """Does the region get wider again (a head past a neck, a hand past a wrist) rather than
    only taper (a tail's end)? Its girth per level of the distance from where it starts
    (closed loops first) must either rise by WIDENS above a narrowing past its start (at most
    PINCH of the start), for two levels running, or stay WIDENS above its start for a
    quarter of its length. A curved tube's first levels cut it obliquely and read a little
    wider for a level or two; that is not widening. Nor is a change in a loop of fewer than
    about a dozen proxy points (its radius under LOOP_CELLS spacings): too coarse to read."""
    Tm = px.T[q[px.T].all(axis=1)] if len(px.T) else np.zeros((0, 3), np.int64)
    if not len(Tm) or reach <= 0:
        return False
    per = []
    for k in range(LEVELS):
        c = reach * (k + 0.5) / LEVELS
        segs, keys = _level_cut(px.P, Tm, np.where(q, dq, np.inf), c)
        lps = sections.loops(segs, keys) if len(segs) else []
        closed = [lp for lp in lps if lp["closed"]]
        pool = closed or lps
        per.append(max(_perimeter(lp) for lp in pool) if pool else float("nan"))
    per = np.array(per)
    vals = per[np.isfinite(per) & (per > 0)]
    if len(vals) < 3:
        return False
    fine = 2.0 * math.pi * LOOP_CELLS * max(px.cell, px.edge_len)   # the shortest loop read
    # wider than its start over a quarter of its length (a hand from its wrist on)
    run = best = 0
    for x in ((vals >= WIDENS * vals[0]) & (vals[0] >= fine)).tolist():
        run = run + 1 if x else 0
        best = max(best, run)
    if best >= max(2, LEVELS // 4):
        return True
    # wider again past a narrowing narrower than its start (a forearm, its wrist, the hand)
    low = math.inf
    for i in range(1, len(vals) - 2):
        low = min(low, float(vals[i]))
        if fine <= low <= PINCH * float(vals[0]) and min(float(vals[i + 1]), float(vals[i + 2])) >= WIDENS * low:
            return True
    return False


# ---------------------------------------------------------------------------------------
# what the joint guess leaves out

def exclusion_mask(me, pm: PartMap | None = None, islands=None, budget=None, matrix=None) -> np.ndarray:
    """Per vertex, True where the joint guess should not look:
      - sheets hanging off the core: every point of a part on the core that is flatter than
        FLAT and leaves the core as a sheet (its stem no thicker than twice its median: wings,
        capes, skirts, fins), where it is thinner than twice that median, so its own thin
        bones go with it and anything much thicker in it stays (a leg a skirt rests on). The
        same for a sheet modelled as a shell of its own that touches the core (a cape or a
        skirt made apart from the body). A hand is a sheet on a tube and stays, and so does
        an ear on the head. (Flatness is the sheet test here, not the shape label: a fin's
        shape can read 'blob' where its flatness still says sheet);
      - significant add-on islands that stick out (symmetry.islands: dicts with verts, cls,
        significant, s_share or sticks_out), beyond their nearest narrowing: a sword leaving
        the fist, a shield, a cannon. The hand that holds it stays, and so does the bare place
        on the other side where the add-on's mirror image lands (it does not stick out);
      - shells that leave (_shell_census): a base the body stands on, a loose shell (a halo),
        and a shell off the core that comes through the body (a held staff), or that neither
        holds the end of a part nor has a twin (a halo grazing the head, a shield strapped on).
        A head, hands or boots modelled as shells stay.
    pm: a part map of this mesh (build(me) when None)."""
    pm = pm if pm is not None else build(me, budget=budget, matrix=matrix)
    return mask_from(pm, islands)


def mask_from(pm: PartMap, islands=None) -> np.ndarray:
    """exclusion_mask() of a part map already built."""
    out = np.zeros(pm.n, bool)
    px = pm.proxy
    if px is None or not px.m:
        return out
    node_ex = np.zeros(px.m, bool)
    part, t = pm._part_node, pm._t_node
    for desc in pm.parts:
        # a sheet that leaves the core itself: flat, and its stem no thicker than twice the
        # sheet (a shield on a forearm makes the arm's part flat, but its stem is the arm).
        # On the body's own shell, or a shell of its own on the core (a cape made apart)
        if not (desc["shell"] == "main" or desc["touches_core"]) or not desc["flatness"] < FLAT \
                or not desc["t_stem"] < desc["t_median"] / SUB_CORE:
            continue
        sel = part == desc["id"]
        # the sheet and its own thin bones go; anything much thicker in it (a leg a skirt
        # rests on, the root's fillet on the core) stays
        node_ex |= sel & (t < desc["t_median"] / SUB_CORE)
    for sh in pm.shells:
        if sh.get("leaves"):
            node_ex |= px.shell == sh["id"]
    v = px.node
    has = v >= 0
    out[has] = node_ex[v[has]]
    for isl in islands or []:
        out |= _island_beyond_narrowing(pm, isl)
    return out


def _sticks_out(isl: dict) -> bool:
    """Does the island stick out past the other side (symmetry.islands' sticks_out, or its
    s_share at least STICKS_OUT)? Unknown is no: fail toward less."""
    if "sticks_out" in isl:
        return bool(isl["sticks_out"])
    s = isl.get("s_share")
    try:
        return s is not None and float(s) >= STICKS_OUT
    except (TypeError, ValueError):
        return False


def _island_beyond_narrowing(pm: PartMap, isl) -> np.ndarray:
    """The vertices of a significant add-on island that sticks out, beyond its nearest
    narrowing.

    An add-on island that does not stick out (s_share under STICKS_OUT) is the bare place
    where the other side's add-on would land - skin of a forearm, a shoulder - and stays.
    Distance over the island from where it meets the rest of the surface; level loops of it
    give the girth. The narrowing is the narrowest loop in the island's first half (the
    first one within PINCH of it, so the nearest), where the girth then holds (the rest is
    not much narrower): a sword leaving the fist narrows right there, and everything past it
    goes. A pad or a shield only widens from where it sits, and a blade lying along a forearm
    only tapers: there is no neck, so all of it goes. Vertices the island does not hold
    (the hand round a sword's grip, when the island stops at the fist) are never touched.
    Where the girth cannot be measured (no proxy point, no border, no loops) nothing goes."""
    out = np.zeros(pm.n, bool)
    if not isinstance(isl, dict) or not isl.get("significant"):
        return out
    cls = str(isl.get("cls", "")).lower()
    if cls not in ADD_ON or not _sticks_out(isl):
        return out
    verts = np.asarray(isl.get("verts", []))
    if verts.dtype == bool and len(verts) == pm.n:
        verts = np.nonzero(verts)[0]
    verts = verts.astype(np.int64).reshape(-1)
    verts = verts[(verts >= 0) & (verts < pm.n)]
    if not len(verts):
        return out
    px = pm.proxy
    vin = np.zeros(pm.n, bool)
    vin[verts] = True
    has = px.node >= 0
    share = np.bincount(px.node[has], weights=vin[has].astype(float), minlength=px.m)
    cnt = np.bincount(px.node[has], minlength=px.m)
    q = (cnt > 0) & (share >= 0.5 * cnt)
    if not q.any():
        return out
    root = _touching(px, q, ~q)
    if not root.any():
        return out
    d = _dijkstra(px, np.nonzero(root)[0], q)
    fin = q & np.isfinite(d)
    if not fin.any():
        return out
    reach = float(d[fin].max())
    Tm = px.T[q[px.T].all(axis=1)] if len(px.T) else np.zeros((0, 3), np.int64)
    if reach <= 0 or not len(Tm):
        return out
    rs = []
    for k in range(LEVELS):
        c = reach * (k + 0.5) / LEVELS
        segs, keys = _level_cut(px.P, Tm, np.where(q, d, np.inf), c)
        lps = sections.loops(segs, keys) if len(segs) else []
        closed = [lp for lp in lps if lp["closed"]]
        pool = closed or lps
        rs.append(max(_perimeter(lp) for lp in pool) if pool else float("nan"))
    rs = np.array(rs)
    half = rs[: LEVELS // 2]
    ok = np.isfinite(half)
    if not ok.any():
        return out
    rmin = float(half[ok].min())
    k = next(i for i in range(len(half)) if ok[i] and half[i] <= rmin / PINCH)
    past = rs[k + 1:]
    past = past[np.isfinite(past)]
    cut = 0.0
    if len(past) and float(np.median(past)) >= PINCH * float(rs[k]):
        cut = reach * (k + 0.5) / LEVELS                    # a neck: what is past it goes
    beyond = q & (d >= cut)
    vo = np.zeros(pm.n, bool)
    vo[has] = beyond[px.node[has]]
    return vo & vin
