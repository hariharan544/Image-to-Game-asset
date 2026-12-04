"""Hard surface: one piece of a machine rebuilt along its panel lines (design 6.1).

A generated car is hundreds of loose shells: body panels, wheels, glass, trim. Each shell is a
piece, rebuilt here on its own at one target edge (a length; the caller solves it from the
triangle budget). The dense piece is split into regions:

- flat regions (P1.2: the normals within a 3 degree cone), rebuilt by a constrained Delaunay
  triangulation of their outline with interior points only where a corner would fall under 20
  degrees;
- curved regions (the rest), reduced by a guarded collapse that never makes a corner under 15
  degrees or turns a face over, and keeps a vertex every 22.5 degrees of a curve (16 a circle)
  wherever the change would show by half a pixel or more; finer detail is left to the bake.

A piece denser than ten times its share is first reduced to that by Blender's own collapse
(the seed, 6.1 step 4).

Region borders are the panel lines. They are traced on the dense mesh, given a vertex on every
corner (P9.4) and one every target edge, near-straight and near-round runs are snapped (P9.7),
and both regions on a border are built on the very same vertices, so the pieces join without a
gap. Open borders of the source stay open borders. Edges of about 60 degrees and more are marked
sharp and seam (P9.5, P11.6), with no support loops (P9.2); flat panels shade flat.

Every rebuild is checked before it is kept (gates: slivers, outline from 8 views, surface
distance, turned faces, open borders, mesh defects). A piece that fails falls down a ladder:
R1 region rebuild, R2 guarded collapse of the whole piece, R3 a plain reduction, flagged. A
refused rung changes nothing.

All lengths are ratios of the target edge or of the piece's size: the same piece at any scale
gives the same result. Work is done on numpy arrays in the piece's own unit frame (its bounding
box centre, its largest extent 1); Blender is touched to read and write a mesh, for its collapse
(the seed and R3), its constrained Delaunay triangulation and its BVH and KD trees.
"""
from __future__ import annotations

import math
import threading
import time

import numpy as np

# ---------------------------------------------------------------------------------- thresholds
FEATURE_DEG = 30.0     # a smoothed dihedral at or above this is a feature line (6.1 step 1)
FLAT_DEG = 3.0         # p95 normal spread of a flat region (P1.2)
CORE_DEG = 1.0         # a flat region's core turns less than this over half a target edge
SHARP_DEG = 60.0       # hard edge: sharp and seam (P9.5, P11.6)
CDT_DEG = 20.0         # flats are refined until no corner is under this
GUARD_DEG = 15.0       # the guarded collapse never makes a corner under this (P14.4)
SLIVER_DEG = 8.0       # no corner under this anywhere (P2.8)
CURVE_SHARE = 0.01     # at most this share of curved triangles with a corner under GUARD_DEG
FOLD_DEG = 60.0        # a collapse turning a face more than this folds the surface
BEND_DEG = 11.25       # a curved face tilts at most this from the surface at its corners:
                       # a curve keeps a vertex every 22.5 degrees, 16 a circle (P9.8)
LONG = 2.0             # a collapse makes no edge longer than this many target edges
FLIP_DEG = 10.0        # an edge is flipped only where its two faces turn less than this
THIN = 0.5             # a region narrower than this many target edges is a crease line
TINY = 0.25            # ... or smaller than this many target edges squared
FLAT_MIN = 1.0         # a flat region holds at least this many target edges squared
CORNER_DEG = 35.0      # a border turning this much over one target edge has a corner (P9.4)
SNAP = 0.03            # a border run within 3% of its length of a line or arc is snapped (P9.7)
SNAP_MOVE = 0.2        # ... moving no point more than this many target edges; a rung whose
                       # outline gate fails is made again with every snap held to half a pixel
QUAD_LO, QUAD_HI = 45.0, 135.0   # corners of a quad made of two flat triangles (P2.16)
PIXELS = 512           # outline check: pixels across the model's largest size
OUTLINE_PX = 1.0       # p99 outline difference, in pixels (P9.3)
SURFACE = 0.25         # p99 two-sided surface distance, in target edges
CHAIN_W = 10.0         # weight of a border's own quadric against the surface's
SEED = 10.0            # a piece denser than this many times its share is first reduced to it by
                       # Blender's collapse (6.1 step 4: seeded at 10x the target)
EQ_TRI = math.sqrt(3.0) / 4.0    # area of an equilateral triangle of edge 1

RUNGS = ("R1", "R2", "R3")


# ------------------------------------------------------------------------- running off Blender
# A whole model is worked on a thread of its own, so Blender stays free while it runs (the
# panel's Stop can be pressed): what the work says is passed on by a generator on Blender's
# thread, and the few calls into Blender (a temporary mesh for a tree, Blender's own collapse)
# are handed to that generator to run there. Stop sets a flag the long loops look at.

class Stopped(Exception):
    """The run was stopped from the panel."""


_CTX = threading.local()
STOP_WAIT = 1.0        # Stop waits this many seconds for the work to end, then hands the panel back
_ENDING: list = []     # worker threads stopped but still ending (a long array step has no look)


def ending() -> bool:
    """Whether a stopped run's worker is still ending: no new run may start next to it."""
    _ENDING[:] = [th for th in _ENDING if th.is_alive()]
    return bool(_ENDING)


def _tick() -> None:
    """In a long loop: end the run here when it was stopped."""
    run = getattr(_CTX, "run", None)
    if run is not None and run.stop:
        raise Stopped("stopped")


def _on_main(fn):
    """fn() on Blender's own thread: at once when already there, else handed to the run's
    generator and waited for."""
    run = getattr(_CTX, "run", None)
    if run is None:
        return fn()
    box: dict = {}
    ev = threading.Event()
    with run.lock:
        if run.stop:
            raise Stopped("stopped")
        run.calls.append((fn, box, ev))
    run.wake.set()
    ev.wait()
    if "exc" in box:
        raise box["exc"]
    return box["val"]


class _Run:
    def __init__(self):
        self.stop = False
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.calls: list = []
        self.said: list = []
        self.done = False
        self.value = None
        self.exc = None

    def say(self, text: str) -> None:
        _tick()
        with self.lock:
            self.said.append(text)
        self.wake.set()

    def serve(self, fail: bool = False) -> None:
        with self.lock:
            calls, self.calls = self.calls, []
        for fn, box, ev in calls:
            try:
                if fail:
                    raise Stopped("stopped")
                box["val"] = fn()
            except BaseException as exc:      # (handed back to the worker as it is)
                box["exc"] = exc
            ev.set()


def _threaded(work, *args, **kw):
    """Generator: work(*args, say=..., **kw) on a worker thread; yields what it says (or the
    last thing it said, every twentieth of a second, so the caller can let Blender run), runs
    its calls into Blender here and returns its value or raises its error. Closed early (Stop),
    it stops the work at its next look at the flag."""
    run = _Run()

    def body():
        _CTX.run = run
        try:
            run.value = work(*args, say=run.say, **kw)
        except BaseException as exc:          # (raised again on Blender's thread)
            run.exc = exc
        finally:
            run.done = True
            run.wake.set()
    th = threading.Thread(target=body, name="forge-hardsurf", daemon=True)
    last = "Hard surface: working"
    th.start()
    try:
        while True:
            run.wake.wait(0.05)
            run.wake.clear()
            run.serve()
            with run.lock:
                said, run.said = run.said, []
            for text in said:
                last = text
                yield text
            if run.done:
                th.join()
                if run.exc is not None:
                    raise run.exc
                return run.value
            if not said:
                yield last
    except GeneratorExit:
        # Stop: the work ends at its next look at the flag; a call it handed here is refused
        # (and no new one is taken: _on_main looks at the flag first). The panel is handed back
        # after STOP_WAIT at most; a worker still in a long array step is kept in _ENDING, and
        # ending() says so until it has ended
        run.stop = True
        end = time.monotonic() + STOP_WAIT
        while th.is_alive() and time.monotonic() < end:
            run.serve(fail=True)
            th.join(0.05)
        run.serve(fail=True)
        if th.is_alive():
            _ENDING.append(th)
        raise


# ------------------------------------------------------------------------------- small helpers

def _unit(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return v / np.where(n > 0, n, 1.0)


def cross3(u: np.ndarray, w: np.ndarray) -> np.ndarray:
    """Row-wise cross products of (k, 3) arrays: the same numbers as np.cross, without its
    per-call overhead (the reductions call it on many small batches)."""
    u0, u1, u2 = u[:, 0], u[:, 1], u[:, 2]
    w0, w1, w2 = w[:, 0], w[:, 1], w[:, 2]
    return np.stack([u1 * w2 - u2 * w1, u2 * w0 - u0 * w2, u0 * w1 - u1 * w0], 1)


def _cross_area(V: np.ndarray, F: np.ndarray):
    """(unit normals, areas) of triangles F."""
    c = cross3(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    a = np.linalg.norm(c, axis=1)
    return c / np.where(a > 0, a, 1.0)[:, None], 0.5 * a


def corner_angles(V: np.ndarray, F: np.ndarray) -> np.ndarray:
    """Corner angles (m, 3) in degrees of triangles F, robust for thin ones (atan2)."""
    P = V[F]
    out = np.empty((len(F), 3))
    for k in range(3):
        u = P[:, (k + 1) % 3] - P[:, k]
        w = P[:, (k + 2) % 3] - P[:, k]
        out[:, k] = np.degrees(np.arctan2(np.linalg.norm(cross3(u, w), axis=1), (u * w).sum(1)))
    return out


class Topo:
    """Edges of a triangle mesh: unique edges E (sorted pairs), each face's edges (corner k is
    the edge from F[:, k] to F[:, k+1]), each edge's face count and, for edges with exactly two
    faces, the face across each face edge (-1 for open and non-manifold edges)."""

    def __init__(self, F: np.ndarray, nv: int):
        m = len(F)
        a = F.ravel()
        b = np.roll(F, -1, axis=1).ravel()
        key = np.minimum(a, b).astype(np.int64) * nv + np.maximum(a, b)
        uk, inv, cnt = np.unique(key, return_inverse=True, return_counts=True)
        self.E = np.stack([uk // nv, uk % nv], 1)
        self.fe = inv.reshape(m, 3)
        self.count = cnt
        order = np.argsort(inv, kind="stable")
        start = np.concatenate([[0], np.cumsum(cnt)])
        nbr = np.full(m * 3, -1, np.int64)
        two = np.flatnonzero(cnt == 2)
        h0, h1 = order[start[two]], order[start[two] + 1]
        nbr[h0] = h1 // 3
        nbr[h1] = h0 // 3
        self.nbr = nbr.reshape(m, 3)
        self.key = uk
        self.nv = nv

    def edge_ids(self, a: np.ndarray, b: np.ndarray) -> np.ndarray:
        """Edge id of each (a, b) pair, -1 where there is no such edge."""
        k = np.minimum(a, b).astype(np.int64) * self.nv + np.maximum(a, b)
        i = np.searchsorted(self.key, k)
        i = np.minimum(i, len(self.key) - 1)
        return np.where(self.key[i] == k, i, -1)


def _components(n: int, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Connected component label (smallest member) of each of n elements joined by pairs (a, b)."""
    par = np.arange(n)
    a, b = np.asarray(a, np.int64), np.asarray(b, np.int64)
    if not len(a):
        return par

    def root(x):
        while True:
            p = par[x]
            q = par[p]
            if np.array_equal(p, q):
                return p
            par[x] = q
            x = q
    while True:
        _tick()
        ra, rb = root(a), root(b)
        diff = ra != rb
        if not diff.any():
            break
        lo, hi = np.minimum(ra[diff], rb[diff]), np.maximum(ra[diff], rb[diff])
        np.minimum.at(par, hi, lo)
    return root(np.arange(n))


class Frame:
    """The piece's unit frame: centre of its bounding box, its largest extent as 1."""

    def __init__(self, co: np.ndarray):
        lo, hi = co.min(0), co.max(0)
        self.c = 0.5 * (lo + hi)
        self.s = float((hi - lo).max()) or 1.0

    def to(self, co):
        return (np.asarray(co, np.float64) - self.c) / self.s

    def back(self, V):
        return np.asarray(V, np.float64) * self.s + self.c


# ----------------------------------------------------------------------------------- regions

def smoothed_normals(N: np.ndarray, A: np.ndarray, nbr: np.ndarray, iters: int) -> np.ndarray:
    """Face normals averaged with their neighbours (by area) a few times, never across a turn
    of FEATURE_DEG or more: noise goes, creases stay."""
    s = N.copy()
    cf = math.cos(math.radians(FEATURE_DEG))
    g = np.maximum(nbr, 0)
    for _ in range(iters):
        acc = s * A[:, None]
        for k in range(3):
            ng = s[g[:, k]]
            w = (nbr[:, k] >= 0) & ((ng * s).sum(1) >= cf)
            acc += np.where(w[:, None], ng * A[g[:, k]][:, None], 0.0)
        s = _unit(acc)
    return s


def _spread(s: np.ndarray, nbr: np.ndarray, link: np.ndarray, hops: int) -> np.ndarray:
    """How far (radians, about) the normals turn within `hops` faces of each face, not across
    feature lines: the range of each normal component over the neighbourhood."""
    lo, hi = s.copy(), s.copy()
    g = np.maximum(nbr, 0)
    for _ in range(hops):
        nlo, nhi = lo.copy(), hi.copy()
        for k in range(3):
            ok = link[:, k][:, None]
            nlo = np.where(ok, np.minimum(nlo, lo[g[:, k]]), nlo)
            nhi = np.where(ok, np.maximum(nhi, hi[g[:, k]]), nhi)
        lo, hi = nlo, nhi
    return np.linalg.norm(hi - lo, axis=1)


class Regions:
    """The dense piece split into flat and curved regions (6.1 step 1).

    label (m,) region of each face; flat (k,) whether each region is flat; normal (k, 3) and
    origin (k, 3) of each flat region's plane."""

    def __init__(self, V, F, L, topo: Topo | None = None, curved=()):
        self.V, self.F, self.L = V, F, L
        T = topo or Topo(F, len(V))
        self.topo = T
        m = len(F)
        N, A = _cross_area(V, F)
        self.N, self.A = N, A
        el = np.linalg.norm(V[T.E[:, 0]] - V[T.E[:, 1]], axis=1)
        e = float(np.median(el)) if len(el) else L
        it = int(np.clip(round((0.25 * L / max(e, 1e-12)) ** 2), 1, 25))
        s = smoothed_normals(N, A, T.nbr, it)
        self.S = s
        g = np.maximum(T.nbr, 0)
        cf = math.cos(math.radians(FEATURE_DEG))
        link = (T.nbr >= 0) & ((s[g] * s[:, None, :]).sum(2) > cf)          # not across a feature
        self.link = link
        hops = int(np.clip(math.ceil(0.5 * L / max(e, 1e-12)), 1, 12))
        core = _spread(s, T.nbr, link, hops) <= math.radians(CORE_DEG)
        label = np.full(m, -1, np.int64)
        cen = V[F].mean(1)
        # flat cores: joined across links where both faces are core
        fa = np.repeat(np.arange(m), 3)
        fb = T.nbr.ravel()
        ok = link.ravel() & core[fa] & core[np.maximum(fb, 0)]
        comp = _components(m, fa[ok], fb[ok])
        comp = np.where(core, comp, -1)
        ids, inv, cnt = np.unique(comp[core], return_inverse=True, return_counts=True)
        carea = np.bincount(inv, weights=A[core], minlength=len(ids))
        order = np.lexsort((ids, -carea))
        cosf = math.cos(math.radians(FLAT_DEG))
        flats_n, flats_o = [], []
        faces_of = {}
        corei = np.flatnonzero(core)
        sidx = np.argsort(inv, kind="stable")
        starts = np.concatenate([[0], np.cumsum(cnt)])
        for j in order.tolist():
            if carea[j] < FLAT_MIN * L * L * 0.25:
                continue
            mem = corei[sidx[starts[j]:starts[j + 1]]]
            if (label[mem] >= 0).any():
                mem = mem[label[mem] < 0]
            if not len(mem):
                continue
            n0 = _unit((s[mem] * A[mem, None]).sum(0))
            o0 = (cen[mem] * A[mem, None]).sum(0) / max(A[mem].sum(), 1e-300)
            # grow from the core over the faces within the cone of its plane
            reg = np.zeros(m, bool)
            reg[mem] = True
            front = mem
            while len(front):
                nb = T.nbr[front][link[front]]
                nb = np.unique(nb[(nb >= 0)])
                nb = nb[~reg[nb] & (label[nb] < 0)]
                nb = nb[((s[nb] @ n0) >= cosf) & (np.abs((cen[nb] - o0) @ n0) <= 0.1 * L)]
                reg[nb] = True
                front = nb
            rf = np.flatnonzero(reg)
            ra = A[rf].sum()
            if ra < FLAT_MIN * L * L:
                continue
            n1 = _unit((s[rf] * A[rf, None]).sum(0))
            ang = np.degrees(np.arccos(np.clip(s[rf] @ n1, -1, 1)))
            if _wpct(ang, A[rf], 95) > FLAT_DEG:
                continue
            k = len(flats_n)
            label[rf] = k
            flats_n.append(n1)
            flats_o.append((cen[rf] * A[rf, None]).sum(0) / ra)
            faces_of[k] = rf
        nflat = len(flats_n)
        # curved regions: what is left, joined across links
        rest = label < 0
        ok = link.ravel() & rest[fa] & rest[np.maximum(fb, 0)]
        comp = _components(m, fa[ok], fb[ok])
        u, inv2 = np.unique(comp[rest], return_inverse=True)
        label[rest] = nflat + inv2
        nreg = nflat + len(u)
        flat = np.zeros(nreg, bool)
        flat[:nflat] = True
        self.label, self.flat = label, flat
        self.normal = np.array(flats_n).reshape(-1, 3)
        self.origin = np.array(flats_o).reshape(-1, 3)
        self._dissolve()
        if len(curved):
            self.make_curved(curved)

    # thin strips (a rounded crease) and tiny islands are given to the regions round them
    def _weak(self):
        """Regions narrower than THIN or smaller than TINY that border another region."""
        T, L, lab = self.topo, self.L, self.label
        nreg = len(self.flat)
        area = np.bincount(lab, weights=self.A, minlength=nreg)
        el = np.linalg.norm(self.V[T.E[:, 0]] - self.V[T.E[:, 1]], axis=1)
        fl = np.repeat(lab, 3)
        other = np.where(T.nbr.ravel() >= 0, lab[np.maximum(T.nbr.ravel(), 0)], -1)
        border = other != fl
        perim = np.bincount(fl[border], weights=el[T.fe.ravel()[border]], minlength=nreg)
        width = 2.0 * area / np.maximum(perim, 1e-300)
        has_nb = np.bincount(fl[border & (other >= 0)], minlength=nreg) > 0
        return ((width < THIN * L) | (area < TINY * L * L)) & has_nb

    def _dissolve(self):
        T = self.topo
        for _ in range(6):
            lab = self.label
            weak = self._weak()
            if not weak.any():
                break
            gone = weak[lab]
            lab = np.where(gone, -1, lab)
            g = np.maximum(T.nbr, 0)
            nflat = int(self.flat.sum())
            away = -1e-6
            while (lab < 0).any():
                todo = np.flatnonzero(lab < 0)
                cand = lab[g[todo]]
                cand = np.where(T.nbr[todo] >= 0, cand, -1)
                # each face takes the neighbouring region whose surface it faces most alike; a
                # flat panel never takes a face that faces away from its plane (the far side of
                # a fold stays out of it)
                best = np.full(len(todo), -1, np.int64)
                bestd = np.full(len(todo), -2.0)
                for k in range(3):
                    c = cand[:, k]
                    to_flat = (c >= 0) & (c < nflat)
                    dn = (self.S[todo] * self.normal[np.clip(c, 0, max(nflat - 1, 0))]).sum(1) if nflat \
                        else np.zeros(len(todo))
                    c = np.where(to_flat & (dn < away), -1, c)
                    d = np.where(c >= 0, (self.S[todo] * self.S[g[todo, k]]).sum(1), -3.0)
                    better = (d > bestd) | ((d == bestd) & (c >= 0) & ((best < 0) | (c < best)))
                    best = np.where(better & (c >= 0), c, best)
                    bestd = np.where(better & (c >= 0), d, bestd)
                if not (best >= 0).any():
                    lab[todo] = self.label[todo]          # cut off from every other region
                    break
                lab[todo] = best
            self.label = self._renumber(lab)
        # a narrow flat region no neighbour could take (the rim of a thin plate) cannot be laid
        # out at the target edge without needle corners: it is rebuilt as a curved one
        narrow = np.flatnonzero(self._weak() & self.flat)
        if len(narrow):
            self.make_curved(narrow.tolist())

    def _renumber(self, lab):
        """Regions numbered 0.. again (flat ones first, in their old order)."""
        used = np.unique(lab)
        new = np.full(len(self.flat), -1, np.int64)
        new[used] = np.arange(len(used))
        fl = used[self.flat[used]]
        self.normal, self.origin = self.normal[fl], self.origin[fl]
        self.flat = self.flat[used]
        return new[lab]

    def make_curved(self, regs):
        """Treat the given flat regions as curved (their outline cannot be laid flat)."""
        regs = [r for r in regs if r < len(self.flat) and self.flat[r]]
        if not regs:
            return
        f = self.flat.copy()
        f[regs] = False
        keep = np.flatnonzero(f)
        self.normal, self.origin = self.normal[keep], self.origin[keep]
        order = np.concatenate([keep, np.flatnonzero(~f)])
        new = np.empty(len(f), np.int64)
        new[order] = np.arange(len(f))
        self.label = new[self.label]
        self.flat = f[order]


def _wpct(x: np.ndarray, w: np.ndarray, q: float) -> float:
    if not len(x):
        return 0.0
    o = np.argsort(x, kind="stable")
    c = np.cumsum(w[o])
    if c[-1] <= 0:
        return float(np.percentile(x, q))
    return float(x[o][min(np.searchsorted(c, q / 100.0 * c[-1]), len(x) - 1)])


# ------------------------------------------------------------------------------------ chains

def _edge_faces(T: Topo, m: int):
    """First and second face of each edge (-1 when it has fewer)."""
    eid = T.fe.ravel()
    order = np.argsort(eid, kind="stable")
    start = np.concatenate([[0], np.cumsum(T.count)])
    f0 = order[start[:-1]] // 3
    f1 = np.where(T.count >= 2, order[np.minimum(start[:-1] + 1, len(order) - 1)] // 3, -1)
    return f0, f1


def _interp(P: np.ndarray, s: np.ndarray, t: np.ndarray) -> np.ndarray:
    return np.stack([np.interp(t, s, P[:, k]) for k in range(3)], 1)


class Chain:
    """One region border between two junctions (or a closed loop): its dense vertices in order,
    the regions on its sides (b = -1 for an open border), its picked vertices (a vertex on every
    corner and one every target edge) and where each picked vertex snaps to."""

    def __init__(self, verts, edges, a, b, closed):
        self.verts = np.asarray(verts, np.int64)
        self.edges = np.asarray(edges, np.int64)
        self.a, self.b, self.closed = int(a), int(b), bool(closed)
        self.picks = np.zeros(0, np.int64)       # positions in verts that are pinned
        self.snap = {}                           # dense vertex -> snapped position
        self.final = None                        # output vertices in order, after the rebuild


def trace_chains(V, F, R: Regions, L: float, reg_scale=None) -> tuple:
    """(chains, junction mask, border edge mask) of the region borders and open borders of the
    dense piece (6.1 step 2)."""
    T = R.topo
    nv, m = len(V), len(F)
    lab = R.label
    nreg = len(R.flat)
    f0, f1 = _edge_faces(T, m)
    l0 = lab[f0]
    l1 = np.where(f1 >= 0, lab[np.maximum(f1, 0)], -1)
    cnt = T.count
    border = (cnt != 2) | (l0 != l1)
    # what kind of border each edge is: the pair of regions, an open border of one region, or
    # an edge of more than two faces
    lo, hi = np.minimum(l0, l1), np.maximum(l0, l1)
    kind = np.where(cnt == 2, lo * (nreg + 2) + hi, np.where(cnt == 1, l0 * (nreg + 2) + nreg + 1, -1))
    be = np.flatnonzero(border)
    ends = T.E[be]
    deg = np.bincount(ends.ravel(), minlength=nv)
    # incident border edges per vertex (sorted by edge id)
    vv = ends.ravel()
    ee = np.repeat(be, 2)
    o = np.lexsort((ee, vv))
    vv, ee = vv[o], ee[o]
    ptr = np.searchsorted(vv, np.arange(nv + 1))
    junction = np.zeros(nv, bool)
    junction[deg > 2] = True
    junction[(deg == 1)] = True
    two = np.flatnonzero(deg == 2)
    k0, k1 = kind[ee[ptr[two]]], kind[ee[ptr[two] + 1]]
    junction[two[(k0 != k1) | (k0 < 0)]] = True
    visited = np.zeros(len(cnt), bool)
    E = T.E
    chains = []
    eel = ee.tolist()
    ptrl = ptr.tolist()
    jl = junction

    def other(e, v):
        return int(E[e, 1]) if int(E[e, 0]) == v else int(E[e, 0])

    def side(e):
        if cnt[e] == 2:
            return int(lo[e]), int(hi[e])
        return int(l0[e]), -1

    for v in np.flatnonzero(junction).tolist():
        for e in eel[ptrl[v]:ptrl[v + 1]]:
            if visited[e]:
                continue
            pv, pe = [v], []
            cur, ce = v, e
            while True:
                visited[ce] = True
                pe.append(ce)
                nx = other(ce, cur)
                pv.append(nx)
                if jl[nx]:
                    break
                inc = eel[ptrl[nx]:ptrl[nx + 1]]
                e2 = inc[0] if inc[0] != ce else inc[1]
                if visited[e2]:
                    break
                cur, ce = nx, e2
            a, b = side(pe[0])
            chains.append(Chain(pv, pe, a, b, False))
    # closed loops with no junction: start at their lowest vertex, towards its lower neighbour
    for e in be.tolist():
        if visited[e]:
            continue
        pv, pe = [int(E[e, 0])], []
        cur, ce = int(E[e, 0]), e
        while not visited[ce]:
            visited[ce] = True
            pe.append(ce)
            nx = other(ce, cur)
            inc = eel[ptrl[nx]:ptrl[nx + 1]]
            pv.append(nx)
            cur, ce = nx, (inc[0] if inc[0] != ce else inc[1])
        pv = pv[:-1]
        i = int(np.argmin(pv))
        pv = pv[i:] + pv[:i]
        pe = pe[i:] + pe[:i]
        if pv[-1] < pv[1]:          # go round towards the lower neighbour
            pv = [pv[0]] + pv[1:][::-1]
            pe = pe[::-1]
        a, b = side(pe[0])
        ch = Chain(pv + [pv[0]], pe, a, b, True)
        chains.append(ch)
    return chains, junction, border


def _turning(P: np.ndarray, s: np.ndarray, h: float, closed: bool) -> np.ndarray:
    """Turning angle (degrees) of a polyline at each point, measured over h each way."""
    S = s[-1]
    if closed:
        ext = np.concatenate([P[:-1] - 0, P[:-1], P[:-1]])
        se = np.concatenate([s[:-1] - S, s[:-1], s[:-1] + S])
        back = _interp(ext, se, s - h)
        fwd = _interp(ext, se, s + h)
    else:
        back = _interp(P, s, np.maximum(s - h, 0.0))
        fwd = _interp(P, s, np.minimum(s + h, S))
    u, w = P - back, fwd - P
    nu, nw = np.linalg.norm(u, axis=1), np.linalg.norm(w, axis=1)
    c = (u * w).sum(1) / np.maximum(nu * nw, 1e-300)
    ang = np.degrees(np.arccos(np.clip(c, -1.0, 1.0)))
    return np.where((nu > 0) & (nw > 0), ang, 0.0)


def _fit_run(P: np.ndarray, L: float, snap: float = math.inf):
    """Where the points of a border run go when it is snapped (P9.7): onto the chord between its
    ends when it is near-straight, onto its circle when it is near-round, else None. No point
    moves more than `snap` (half a pixel of the outline check when the outline showed a snap: a
    straighter line there was a change of shape, not of noise)."""
    S = float(np.linalg.norm(np.diff(P, axis=0), axis=1).sum())
    if S <= 0 or len(P) < 3:
        return None
    tol = min(SNAP * S, SNAP_MOVE * L, snap)
    a, b = P[0], P[-1]
    d = b - a
    dd = float(d @ d)
    if dd > 0:
        t = np.clip(((P - a) @ d) / dd, 0.0, 1.0)
        on = a + t[:, None] * d
        if np.linalg.norm(P - on, axis=1).max() <= tol:
            return on
    # circle: plane of the run, then a least-squares circle in it
    c0 = P.mean(0)
    _u, sv, vt = np.linalg.svd(P - c0)
    if sv[0] <= 0:
        return None
    ex, ey, nz = vt[0], vt[1], vt[2]
    if np.abs((P - c0) @ nz).max() > tol:
        return None
    x, y = (P - c0) @ ex, (P - c0) @ ey
    M = np.stack([x, y, np.ones_like(x)], 1)
    try:
        sol, *_ = np.linalg.lstsq(M, x * x + y * y, rcond=None)
    except np.linalg.LinAlgError:
        return None
    cx, cy = sol[0] / 2, sol[1] / 2
    r2 = sol[2] + cx * cx + cy * cy
    if r2 <= 0:
        return None
    r = math.sqrt(r2)
    if r > 50 * S:
        return None
    dx, dy = x - cx, y - cy
    rr = np.hypot(dx, dy)
    if np.abs(rr - r).max() > tol or (rr <= 0).any():
        return None
    k = r / rr
    return c0 + (cx + dx * k)[:, None] * ex + (cy + dy * k)[:, None] * ey


def plan_chain(ch: Chain, V: np.ndarray, L: float, junction: np.ndarray, snap: float = math.inf) -> None:
    """Pick the chain's pinned vertices: its ends, a vertex on every corner (P9.4) and one every
    target edge between them; and where each snaps to (P9.7), moving no point more than `snap`."""
    P = V[ch.verts]
    seg = np.linalg.norm(np.diff(P, axis=0), axis=1)
    s = np.concatenate([[0.0], np.cumsum(seg)])
    S = float(s[-1])
    n = len(P)
    h = 0.5 * L
    # rounded so that the same chain at any scale ranks its corners the same way
    ang = np.round(_turning(P, s, h, ch.closed), 6)
    cand = [i for i in np.lexsort((np.arange(n), -ang)).tolist()
            if ang[i] >= CORNER_DEG and 0 < i < n - 1]
    corners = []
    for i in cand:
        if all(abs(s[i] - s[j]) >= h and (not ch.closed or S - abs(s[i] - s[j]) >= h) for j in corners):
            if ch.closed or (s[i] >= h and S - s[i] >= h):
                corners.append(i)
    corners.sort()
    if ch.closed and corners:
        # start the loop on its first corner
        i0 = corners[0]
        verts = np.concatenate([ch.verts[i0:-1], ch.verts[:i0 + 1]])
        ch.verts = verts
        ch.edges = np.concatenate([ch.edges[i0:], ch.edges[:i0]])
        P = V[verts]
        seg = np.linalg.norm(np.diff(P, axis=0), axis=1)
        s = np.concatenate([[0.0], np.cumsum(seg)])
        corners = sorted((c - i0) % (n - 1) for c in corners)
    stops = sorted(set([0, n - 1] + corners))
    picks = []
    runs = list(zip(stops, stops[1:]))
    nsegs = [max(1, int(math.floor((s[i1] - s[i0]) / L + 0.5 + 1e-9))) for i0, i1 in runs]
    if (ch.closed or ch.verts[0] == ch.verts[-1]) and sum(nsegs) < 3:
        # a loop (closed, or out of a junction and back) keeps three points at least: with two
        # the collapse can fold it onto itself
        k = int(np.argmax([s[i1] - s[i0] for i0, i1 in runs]))
        nsegs[k] += 3 - sum(nsegs)
    for (i0, i1), nseg in zip(runs, nsegs):
        Sr = s[i1] - s[i0]
        tie = 1e-9 * L      # near-ties always go the same way (a voxel mesh has many exact ones)
        prev = i0
        run = [i0]
        for j in range(1, nseg):
            t = s[i0] + j * Sr / nseg
            k = int(np.clip(np.searchsorted(s, t), 1, len(s) - 1))
            k = k if abs(s[k] - t) <= abs(s[k - 1] - t) + tie else k - 1
            k = max(k, prev + 1)
            if k >= i1:
                break
            run.append(k)
            prev = k
        run.append(i1)
        picks.extend(run[:-1])
        fit = _fit_run(P[i0:i1 + 1], L, snap)
        if fit is not None:
            for k in run[1:-1]:
                ch.snap[int(ch.verts[k])] = fit[k - i0]
    picks.append(n - 1)
    loop = ch.closed or ch.verts[0] == ch.verts[-1]
    while loop and len(set(ch.verts[picks].tolist())) < 3:
        # (a short or unevenly spaced loop: the point farthest along it from the picked ones)
        free = [i for i in range(1, n - 1) if ch.verts[i] not in set(ch.verts[picks].tolist())]
        if not free:
            break
        picks.append(max(free, key=lambda i: (min(min(abs(s[i] - s[j]), S - abs(s[i] - s[j])) for j in picks), -i)))
    ch.picks = np.array(sorted(set(picks)), np.int64)


# ---------------------------------------------------------------------------- guarded collapse

def _ranges(starts: np.ndarray, counts: np.ndarray) -> np.ndarray:
    """Concatenated aranges starts[i] .. starts[i] + counts[i]."""
    if not len(counts):
        return np.zeros(0, np.int64)
    tot = int(counts.sum())
    if tot == 0:
        return np.zeros(0, np.int64)
    rep = np.repeat(starts - np.concatenate([[0], np.cumsum(counts)[:-1]]), counts)
    return rep + np.arange(tot)


def _quadrics(V, F, cons):
    n = len(V)
    N, A = _cross_area(V, F)
    d = -(N * V[F[:, 0]]).sum(1)
    pl = np.concatenate([N, d[:, None]], 1)
    K = A[:, None, None] * pl[:, :, None] * pl[:, None, :]
    Q = np.zeros((n, 4, 4))
    for k in range(3):
        np.add.at(Q, F[:, k], K)
    if len(cons):
        # a border's own planes: through each border edge, square to its faces
        T = Topo(F, n)
        ids = T.edge_ids(cons[:, 0], cons[:, 1])
        f0, f1 = _edge_faces(T, len(F))
        for ff in (f0, f1):
            ok = ids >= 0
            f = ff[np.maximum(ids, 0)]
            ok &= f >= 0
            if not ok.any():
                continue
            u, w = V[cons[ok, 0]], V[cons[ok, 1]]
            e = w - u
            mpl = _unit(np.cross(e, N[f[ok]]))
            dd = -(mpl * u).sum(1)
            p = np.concatenate([mpl, dd[:, None]], 1)
            K2 = (CHAIN_W * (e * e).sum(1))[:, None, None] * p[:, :, None] * p[:, None, :]
            np.add.at(Q, cons[ok, 0], K2)
            np.add.at(Q, cons[ok, 1], K2)
    return Q


def _cons_keys(cons, n):
    ck = np.minimum(cons[:, 0], cons[:, 1]) * n + np.maximum(cons[:, 0], cons[:, 1])
    o = np.argsort(ck, kind="stable")
    return ck[o], cons[o, 2]


def _independent(fv, fr, count, n, rounds: int = 4) -> np.ndarray:
    """Which of `count` operations (ranked 0.. by preference) to take together: each touches the
    vertices fv (pairs fv, fr = operation); an operation is taken when no better one still in
    the running touches any of its vertices. A few passes, each taking the best of what is
    left (a maximal set, almost)."""
    taken = np.zeros(count, bool)
    out = np.zeros(count, bool)
    blocked = np.zeros(n, bool)
    alive = np.ones(count, bool)
    for _ in range(rounds):
        hit = np.bincount(fr[blocked[fv]], minlength=count) > 0
        alive &= ~hit & ~taken
        if not alive.any():
            break
        m = alive[fr]
        mr = np.full(n, count, np.int64)
        np.minimum.at(mr, fv[m], fr[m])
        lost = np.bincount(fr[m & (mr[fv] != fr)], minlength=count) > 0
        new = alive & ~lost
        if not new.any():
            break
        out |= new
        taken |= new
        blocked[fv[new[fr]]] = True
    return out


def _seg_gap(P0, P1, Q0, Q1) -> np.ndarray:
    """Shortest distance between segments P0-P1 and Q0-Q1 (row by row)."""
    d1, d2, r = P1 - P0, Q1 - Q0, P0 - Q0
    a, e = (d1 * d1).sum(1), (d2 * d2).sum(1)
    b, c, f = (d1 * d2).sum(1), (d1 * r).sum(1), (d2 * r).sum(1)
    den = a * e - b * b
    tiny = 1e-300
    s = np.where(den > 1e-12 * np.maximum(a * e, tiny), np.clip((b * f - c * e) / np.maximum(den, tiny), 0.0, 1.0), 0.0)
    t = (b * s + f) / np.maximum(e, tiny)
    lo, hi = t < 0.0, t > 1.0
    s = np.where(lo, np.clip(-c / np.maximum(a, tiny), 0.0, 1.0), np.where(hi, np.clip((b - c) / np.maximum(a, tiny), 0.0, 1.0), s))
    t = np.clip(t, 0.0, 1.0)
    return np.linalg.norm(P0 + d1 * s[:, None] - Q0 - d2 * t[:, None], axis=1)


def _flip_pass(V, F, flab, ck, n, cosf, mend: bool = False, reach: float = 0.0) -> int:
    """Delaunay edge flips on edges inside one region whose faces lie almost in one plane: a
    flip that raises the smallest corner and turns neither face over. When mending, an edge of
    a thin face may also flip where its faces turn up to twice BEND_DEG (one curve step), or
    where the old and the new edge pass within `reach` of each other (the flip moves the
    surface no more than that, however noisy a thin face's own normal is); a mending flip is
    checked against the two faces' area-weighted normal. Returns how many."""
    m = len(F)
    if m < 2:
        return 0
    T = Topo(F, n)
    f0, f1 = _edge_faces(T, m)
    e = np.flatnonzero((T.count == 2) & ~np.isin(T.key, ck))
    e = e[flab[f0[e]] == flab[f1[e]]]
    if not len(e):
        return 0
    a, b = f0[e], f1[e]
    N, _A = _cross_area(V, F)
    dot = (N[a] * N[b]).sum(1)
    near = dot >= math.cos(math.radians(FLIP_DEG))
    if mend:
        thin = corner_angles(V, F).min(1) < GUARD_DEG
        tt = thin[a] | thin[b]
        near |= tt & (dot >= math.cos(math.radians(2.0 * BEND_DEG)))
        if reach > 0.0:
            cand = np.flatnonzero(tt & ~near)
            if len(cand):
                pe, qe = T.E[e[cand], 0], T.E[e[cand], 1]
                re_ = F[a[cand]].sum(1) - pe - qe
                se_ = F[b[cand]].sum(1) - pe - qe
                near[cand] = _seg_gap(V[pe], V[qe], V[re_], V[se_]) <= reach
    e = e[near]
    a, b = f0[e], f1[e]
    if not len(e):
        return 0
    p, q = T.E[e, 0], T.E[e, 1]
    Fa = F[a]
    ka = np.argmax(Fa == p[:, None], axis=1)
    fwd = Fa[np.arange(len(e)), (ka + 1) % 3] == q
    p, q = np.where(fwd, p, q), np.where(fwd, q, p)
    r = Fa.sum(1) - p - q
    s = F[b].sum(1) - p - q
    ok = (r != s) & (T.edge_ids(r, s) < 0)
    na = np.stack([p, s, r], 1)
    nb = np.stack([s, q, r], 1)
    ang_old = np.minimum(corner_angles(V, F[a]).min(1), corner_angles(V, F[b]).min(1))
    ang_new = np.minimum(corner_angles(V, na).min(1), corner_angles(V, nb).min(1))
    ok &= ang_new > ang_old + 1e-6
    n1, a1 = _cross_area(V, na)
    n2, a2 = _cross_area(V, nb)
    if mend and reach > 0.0:
        Nq = _unit(N[a] * _A[a][:, None] + N[b] * _A[b][:, None])
        ok &= (a1 > 0) & (a2 > 0) & ((n1 * Nq).sum(1) >= cosf) & ((n2 * Nq).sum(1) >= cosf)
    else:
        ok &= (a1 > 0) & (a2 > 0) & ((n1 * N[a]).sum(1) >= cosf) & ((n2 * N[b]).sum(1) >= cosf)
    idx = np.flatnonzero(ok)
    if not len(idx):
        return 0
    gain = ang_new[idx] - ang_old[idx]
    o = np.lexsort((T.key[e[idx]], -np.round(gain, 9)))
    idx = idx[o]
    rk = np.arange(len(idx))
    fv = np.concatenate([a[idx], b[idx]])
    fr = np.concatenate([rk, rk])
    take = _independent(fv, fr, len(idx), m)
    idx = idx[take]
    # two flips never make the same new edge
    nk = np.minimum(r[idx], s[idx]) * n + np.maximum(r[idx], s[idx])
    _u, first = np.unique(nk, return_index=True)
    idx = idx[np.sort(first)]
    F[a[idx]] = na[idx]
    F[b[idx]] = nb[idx]
    return int(len(idx))


def _surface_normals(V, F, flab, S):
    """Each vertex's surface normal on each region round it (region-local, so a crease vertex
    has one per side): sorted keys vertex * k + region and their unit normals."""
    _N, A = _cross_area(V, F)
    k = int(flab.max()) + 1 if len(flab) else 1
    key = F.ravel() * k + np.repeat(flab, 3)
    u, inv = np.unique(key, return_inverse=True)
    acc = np.zeros((len(u), 3))
    np.add.at(acc, inv, np.repeat(S * A[:, None], 3, axis=0))
    return u, _unit(acc), k


def guarded_collapse(V, F, flab, pinned, cv, cons, target: int, L: float, guard: float = GUARD_DEG,
                     S=None, px: float = 0.0, sweep: bool = False):
    """Forge's guarded quadric collapse (6.1 step 4). Vertices are removed into a neighbour
    (half-edge collapses: no point moves) cheapest first, in rounds of collapses far enough
    apart not to touch each other, with Delaunay flips of near-flat edges between rounds. A
    collapse is refused when it would make a corner under `guard` degrees (unless the face had a
    smaller one already), an edge longer than LONG target edges, turn a face more than FOLD_DEG
    or break the surface (link condition), or tilt a face more than BEND_DEG from the surface
    normals at its corners (S: the dense faces' smoothed normals) where the removed point is
    more than `px` (half a pixel of the outline check) off the new faces: what no view can see
    is left to the bake. Pinned vertices stay; a vertex on a border (cv >= 0)
    only goes along its own border (cons rows: u, w, border id). Stops at `target` faces, then
    keeps removing border vertices that are not pinned until none can go, then mends what is
    left thin or turned over (a seed from Blender's collapse has some): the shortest edge of
    such a face goes first, under the same guard. `sweep` (the last sweep over a finished
    piece, see sweep_slivers) lets a corner of a thin face go into any neighbour, flips an edge
    of a thin face wherever the flip moves the surface less than half the surface gate, and
    keeps open-border points on their border.

    Returns (faces, their labels, border edges, rounds)."""
    n = len(V)
    F = np.asarray(F, np.int64).copy()
    flab = np.asarray(flab, np.int64).copy()
    cons = np.asarray(cons, np.int64).reshape(-1, 3).copy()
    Q = _quadrics(V, F, cons)
    qstep = 1e-9 * L ** 4
    cosf = math.cos(math.radians(FOLD_DEG))
    area_eps = 1e-10 * L * L
    bend = None if S is None else _surface_normals(V, F, flab, np.asarray(S, np.float64)) + (px,)
    phase = 0
    rounds = 0
    while rounds < 1000 and len(F):
        _tick()
        rounds += 1
        m = len(F)
        if phase == 0 and m <= target:
            phase = 1
        ck, cch = _cons_keys(cons, n)
        flips = _flip_pass(V, F, flab, ck, n, cosf, mend=(phase == 2), reach=0.5 * SURFACE * L if sweep else 0.0)
        sel = _collapse_round(V, F, flab, Q, pinned, cv, ck, cch, n, phase, target, guard, cosf,
                              area_eps, LONG * L, qstep, bend, sweep)
        if sel is None:
            if flips:
                continue
            if phase < 2:
                phase += 1
                continue
            break
        a_s, b_s = sel
        remap = np.arange(n)
        remap[a_s] = b_s
        Q[b_s] += Q[a_s]
        F = remap[F]
        live = (F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 2] != F[:, 0])
        F, flab = F[live], flab[live]
        if len(cons):
            cons[:, :2] = remap[cons[:, :2]]
            cons = cons[cons[:, 0] != cons[:, 1]]
    ck, _c = _cons_keys(cons, n)
    for _ in range(4):
        if not _flip_pass(V, F, flab, ck, n, cosf):
            break
    return F, flab, cons, rounds


def _collapse_round(V, F, flab, Q, pinned, cv, ck, cch, n, phase, target, guard, cosf, area_eps, longest,
                    qstep, bend, sweep: bool = False):
    """One round of collapses far enough apart not to touch: (removed, kept) or None."""
    m = len(F)
    T = Topo(F, n)
    E, cnt = T.E, T.count
    nE = len(E)
    bnd = np.zeros(n, bool)
    bnd[E[cnt == 1].ravel()] = True
    ca = np.concatenate([E[:, 0], E[:, 1]])
    cb = np.concatenate([E[:, 1], E[:, 0]])
    ce = np.concatenate([np.arange(nE), np.arange(nE)])
    ok = ~pinned[ca] & (cnt[ce] <= 2)
    if len(ck):
        pos = np.minimum(np.searchsorted(ck, T.key[ce]), len(ck) - 1)
        chain_e = np.where(ck[pos] == T.key[ce], cch[pos], -1)
    else:
        chain_e = np.full(len(ce), -1)
    isch = cv[ca] >= 0
    ok &= np.where(isch, chain_e == cv[ca], chain_e < 0)
    ok &= ~(bnd[ca] & bnd[cb] & (cnt[ce] == 2))
    if sweep:
        ok &= ~bnd[ca] | (cnt[ce] == 1)          # a border point only goes along its border
    if phase == 1:
        ok &= isch
    elif phase == 2:
        bad_f = corner_angles(V, F).min(1) < guard
        if bend is not None:
            Nf, _a = _cross_area(V, F)
            bad_f |= _tilt(V, F, Nf, flab, bend) < 0.0
        if sweep:
            # a corner of a thin face may go into any neighbour, not only along the thin face's
            # own edges (its own way out can be closed by the link condition)
            bv = np.zeros(n, bool)
            bv[F[bad_f].ravel()] = True
            ok &= bv[ca]
        else:
            be = np.zeros(nE, bool)
            be[T.fe[bad_f].ravel()] = True
            ok &= be[ce]
    idx = np.flatnonzero(ok)
    if not len(idx):
        return None
    # link condition: a and b share exactly the vertices opposite their edge
    o = np.lexsort((cb, ca))
    A_s, B_s = ca[o], cb[o]
    ptr = np.searchsorted(A_s, np.arange(n + 1))
    adjkey = A_s * n + B_s
    a_i, b_i = ca[idx], cb[idx]
    dega = ptr[a_i + 1] - ptr[a_i]
    rep = np.repeat(np.arange(len(idx)), dega)
    q = b_i[rep] * n + B_s[_ranges(ptr[a_i], dega)]
    pos = np.minimum(np.searchsorted(adjkey, q), len(adjkey) - 1)
    common = np.bincount(rep[adjkey[pos] == q], minlength=len(idx))
    idx = idx[common == cnt[ce[idx]]]
    if not len(idx):
        return None
    a_i, b_i = ca[idx], cb[idx]
    vh = np.concatenate([V[b_i], np.ones((len(idx), 1))], 1)
    cost = np.einsum("ki,kij,kj->k", vh, Q[a_i] + Q[b_i], vh)
    cq = np.round(np.maximum(cost, 0.0) / qstep)
    if phase == 2:
        cq = np.round(np.linalg.norm(V[a_i] - V[b_i], axis=1) / (1e-9 * longest))
    # each vertex's cheapest way out that passes the guard
    o = np.lexsort((b_i, cq, a_i))
    idx, a_i, b_i, cq = idx[o], a_i[o], b_i[o], cq[o]
    rows = np.arange(len(idx))
    if phase == 0:
        # the guard is the cost: weigh only what could be taken this round (four times what
        # is still needed, by each vertex's cheapest way out), and the rest if none of it passes
        firsts = cq[np.concatenate([[True], a_i[1:] != a_i[:-1]])]
        need = 4 * max(1, (m - target) // 2) + 64
        if need < len(firsts):
            thr = np.sort(firsts)[need]
            rows = np.flatnonzero(cq <= thr)
    bad = np.ones(len(idx), bool)
    bad[rows] = _guard_bad(V, F, a_i[rows], b_i[rows], guard, cosf, area_eps, longest, flab, bend,
                           mend=(phase == 2))
    if bad.all() and len(rows) < len(idx):
        rest = np.setdiff1d(np.arange(len(idx)), rows)
        bad[rest] = _guard_bad(V, F, a_i[rest], b_i[rest], guard, cosf, area_eps, longest, flab, bend)
    idx, a_i, b_i, cq = idx[~bad], a_i[~bad], b_i[~bad], cq[~bad]
    if not len(idx):
        return None
    first = np.concatenate([[True], a_i[1:] != a_i[:-1]])
    idx, a_i, b_i, cq = idx[first], a_i[first], b_i[first], cq[first]
    rem = cnt[ce[idx]]
    o = np.lexsort((a_i, cq))
    a_i, b_i, cq, rem = a_i[o], b_i[o], cq[o], rem[o]
    if phase == 0:
        # only the cheapest of what is still needed is open this round
        k = int(np.searchsorted(np.cumsum(rem), m - target, side="right"))
        keep = cq <= cq[max(1, min(len(cq), k)) - 1]
        a_i, b_i, rem = a_i[keep], b_i[keep], rem[keep]
    r = np.arange(len(a_i))
    dega = ptr[a_i + 1] - ptr[a_i]
    fv = np.concatenate([a_i, b_i, B_s[_ranges(ptr[a_i], dega)]])
    fr = np.concatenate([r, r, np.repeat(r, dega)])
    take = _independent(fv, fr, len(a_i), n)
    a_s, b_s, rem_s = a_i[take], b_i[take], rem[take]
    if phase == 0:
        k = max(1, int(np.searchsorted(np.cumsum(rem_s), m - target, side="right")))
        a_s, b_s = a_s[:k], b_s[:k]
    if not len(a_s):
        return None
    return a_s, b_s


def _longest(V, F):
    P = V[F]
    return np.max(np.stack([np.linalg.norm(P[:, k] - P[:, (k + 1) % 3], axis=1) for k in range(3)], 1), axis=1)


def _tilt(V, Fx, nx, lab, bend):
    """Smallest cosine between each face's normal and the surface normals at its corners."""
    u, un, k = bend[:3]
    out = np.ones(len(Fx))
    for c in range(3):
        key = Fx[:, c] * k + lab
        pos = np.minimum(np.searchsorted(u, key), len(u) - 1)
        hit = u[pos] == key
        out = np.where(hit, np.minimum(out, (un[pos] * nx).sum(1)), out)
    return out


def _guard_bad(V, F, a_i, b_i, guard, cosf, area_eps, longest=np.inf, flab=None, bend=None,
               mend: bool = False) -> np.ndarray:
    """Whether each collapse a -> b would fold a face, flatten one, make a new thin corner, a
    new edge longer than `longest` or a face tilted from the surface more than BEND_DEG. When
    mending (`mend`), a thin corner is allowed if the smallest corner round the point still
    grows (the thin faces the collapse removes count too), and a tilt is allowed while the
    removed point stays within half the surface gate of the new faces."""
    n = len(V)
    m = len(F)
    vf = F.ravel()
    o = np.argsort(vf, kind="stable")
    fid = o // 3
    ptr = np.searchsorted(vf[o], np.arange(n + 1))
    deg = ptr[a_i + 1] - ptr[a_i]
    bad = np.zeros(len(a_i), bool)
    rep_all = np.repeat(np.arange(len(a_i)), deg)
    fs_all = fid[_ranges(ptr[a_i], deg)]
    old_min = np.full(len(a_i), 180.0)
    new_min = np.full(len(a_i), 180.0)
    step = 1_000_000
    for s0 in range(0, len(rep_all), step):
        rep = rep_all[s0:s0 + step]
        fs = fs_all[s0:s0 + step]
        Fo = F[fs]
        if mend:
            np.minimum.at(old_min, rep, corner_angles(V, Fo).min(1))
        bb = b_i[rep][:, None]
        keep = ~(Fo == bb).any(1)
        rep, Fo = rep[keep], Fo[keep]
        Fn = np.where(Fo == a_i[rep][:, None], b_i[rep][:, None], Fo)
        no, _ao = _cross_area(V, Fo)
        nn, an = _cross_area(V, Fn)
        ango = corner_angles(V, Fo).min(1)
        angn = corner_angles(V, Fn).min(1)
        if mend:
            np.minimum.at(new_min, rep, angn)
            b = (an <= area_eps) | ((nn * no).sum(1) < cosf)
        else:
            b = (an <= area_eps) | ((nn * no).sum(1) < cosf) | ((angn < guard) & (angn < ango - 1e-9))
        ln = _longest(V, Fn)
        b |= (ln > longest) & (ln > _longest(V, Fo) + 1e-12)
        off = np.abs((nn * (V[a_i[rep]] - V[b_i[rep]])).sum(1))
        if mend:
            # a thin face costs more than a tilt: only keep the surface within half its gate
            b |= off > 0.5 * SURFACE * longest / LONG
        elif bend is not None:
            lab = flab[fs[keep]]
            cb = math.cos(math.radians(BEND_DEG))
            tn, to = _tilt(V, Fn, nn, lab, bend), _tilt(V, Fo, no, lab, bend)
            b |= (tn < cb) & (tn < to - 1e-9) & (off > bend[3])
        bad |= np.bincount(rep[b], minlength=len(a_i)) > 0
    del m
    if mend:
        bad |= (new_min < guard) & (new_min <= old_min + 1e-9)
    return bad


# ------------------------------------------------------------------------------- flat regions

def _basis(n: np.ndarray):
    """Two unit vectors square to n and to each other (u x v = n), chosen the same way always."""
    a = np.zeros(3)
    a[int(np.argmin(np.round(np.abs(n), 6)))] = 1.0      # rounded: an axis-aligned plane's tie
                                                         # goes the same way at every scale
    u = _unit(np.cross(a, n))
    return u, np.cross(n, u)


def _even_odd(P: np.ndarray, A: np.ndarray, B: np.ndarray) -> np.ndarray:
    """Whether each 2D point P lies inside the outline made of segments A-B (even-odd rule)."""
    if not len(P) or not len(A):
        return np.zeros(len(P), bool)
    inside = np.zeros(len(P), bool)
    step = max(1, 4_000_000 // max(len(A), 1))
    for s0 in range(0, len(P), step):
        p = P[s0:s0 + step]
        y = p[:, 1][:, None]
        ay, by = A[:, 1][None, :], B[:, 1][None, :]
        cross = (ay > y) != (by > y)
        t = (y - ay) / np.where(by != ay, by - ay, 1.0)
        x = A[:, 0][None, :] + t * (B[:, 0] - A[:, 0])[None, :]
        inside[s0:s0 + step] = ((cross & (x > p[:, 0][:, None])).sum(1) % 2) == 1
    return inside


def _signed2(P: np.ndarray, T: np.ndarray) -> np.ndarray:
    a, b, c = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    return (b - a)[:, 0] * (c - a)[:, 1] - (b - a)[:, 1] * (c - a)[:, 0]


def _angles2(P: np.ndarray, T: np.ndarray) -> np.ndarray:
    P3 = np.concatenate([P, np.zeros((len(P), 1))], 1)
    return corner_angles(P3, T)


class FlatFail(Exception):
    """A flat region whose outline cannot be laid flat (it crosses itself in its plane)."""


def _seg_dist(P: np.ndarray, A: np.ndarray, B: np.ndarray) -> np.ndarray:
    """Distance from each 2D point P to the nearest segment A-B."""
    if not len(P):
        return np.zeros(0)
    out = np.full(len(P), np.inf)
    d = B - A
    dd = np.maximum((d * d).sum(1), 1e-300)
    step = max(1, 2_000_000 // max(len(A), 1))
    for s0 in range(0, len(P), step):
        p = P[s0:s0 + step][:, None, :]
        t = np.clip(((p - A[None]) * d[None]).sum(2) / dd[None], 0.0, 1.0)
        q = A[None] + t[:, :, None] * d[None]
        out[s0:s0 + step] = np.linalg.norm(p - q, axis=2).min(1)
    return out


def _circle(P: np.ndarray, T: np.ndarray):
    """Circumcentres (t, 2) and radii of 2D triangles."""
    a, b, c = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    d = 2.0 * (a[:, 0] * (b[:, 1] - c[:, 1]) + b[:, 0] * (c[:, 1] - a[:, 1]) + c[:, 0] * (a[:, 1] - b[:, 1]))
    d = np.where(np.abs(d) > 1e-300, d, 1e-300)
    aa, bb, cc = (a * a).sum(1), (b * b).sum(1), (c * c).sum(1)
    ux = (aa * (b[:, 1] - c[:, 1]) + bb * (c[:, 1] - a[:, 1]) + cc * (a[:, 1] - b[:, 1])) / d
    uy = (aa * (c[:, 0] - b[:, 0]) + bb * (a[:, 0] - c[:, 0]) + cc * (b[:, 0] - a[:, 0])) / d
    cen = np.stack([ux, uy], 1)
    return cen, np.linalg.norm(a - cen, axis=1)


def _inside(T: np.ndarray, seg: np.ndarray, n: int) -> np.ndarray:
    """Which triangles (counter-clockwise) of a triangulation lie inside an outline whose
    segments seg (a, b) each have the inside on their left: the triangle holding a -> b is inside,
    and so is every triangle reached from one without crossing the outline. Purely by who
    touches whom: no point-in-polygon test, which slivers along a straight outline would fool."""
    if not len(T):
        return np.zeros(0, bool)
    Tp = Topo(T, n)
    sk = np.minimum(seg[:, 0], seg[:, 1]) * n + np.maximum(seg[:, 0], seg[:, 1])
    f0, f1 = _edge_faces(Tp, len(T))
    join = (Tp.count == 2) & ~np.isin(Tp.key, sk)
    comp = _components(len(T), f0[join], f1[join])
    he = np.stack([T.ravel(), np.roll(T, -1, axis=1).ravel()], 1)
    hk = he[:, 0] * n + he[:, 1]
    seed = np.isin(hk, seg[:, 0] * n + seg[:, 1]).reshape(-1, 3).any(1)
    return np.isin(comp, comp[seed])


def rebuild_flat(P3: np.ndarray, seg: np.ndarray, normal: np.ndarray, origin: np.ndarray, L: float,
                 surface=None):
    """Constrained Delaunay triangulation of a flat region's outline (6.1 step 3).

    P3 (k, 3): the outline's points; seg (s, 2): its segments (indices into P3) with the region
    on their left seen along `normal`, any number of loops (holes kept). Where a corner falls
    under CDT_DEG, or a triangle strays from the dense surface (`surface`: a BVH of the region, or None), points of a triangular grid at
    the target edge L (half a target edge clear of the outline) are added inside that triangle's
    circumcircle, and the outline is triangulated again (a short loop). Every outline segment
    must stay an edge. Returns (points (k + i, 3): the outline's then the new ones, lifted onto
    the dense surface; triangles (t, 3); corners still under CDT_DEG)."""
    from mathutils import Vector
    from mathutils.geometry import delaunay_2d_cdt
    u, v = _basis(normal)
    P2 = np.stack([(P3 - origin) @ u, (P3 - origin) @ v], 1)
    k0 = len(P2)
    SA, SB = P2[seg[:, 0]], P2[seg[:, 1]]
    skey = set((min(a, b), max(a, b)) for a, b in seg.tolist())
    # the grid: equilateral rows at the target edge, anchored on the region's own centre
    h = L * math.sqrt(3.0) / 2.0
    lo, hi = P2.min(0), P2.max(0)
    j = np.arange(math.floor(lo[1] / h) - 1, math.ceil(hi[1] / h) + 2)
    i = np.arange(math.floor(lo[0] / L) - 1, math.ceil(hi[0] / L) + 2)
    gi, gj = np.meshgrid(i, j)
    G = np.stack([(gi + 0.5 * (gj % 2)) * L, gj * h], -1).reshape(-1, 2)
    G = G[_even_odd(G, SA, SB)]
    G = G[_seg_dist(G, SA, SB) >= 0.5 * L]
    used = np.zeros(len(G), bool)
    pts = P2.copy()
    tol = 0.5 * SURFACE * L
    lifted = [p for p in P3]

    def lift(p2):
        p = origin + p2[0] * u + p2[1] * v
        if surface is not None:
            hit = surface.find_nearest(Vector(p))
            if hit[0] is not None:
                return np.array(hit[0])
        return p

    tris = np.zeros((0, 3), np.int64)
    left = 0
    stepped: set = set()
    for _it in range(12):
        out = delaunay_2d_cdt([Vector((float(x), float(y))) for x, y in pts],
                              [tuple(map(int, e)) for e in seg], [], 0, 1e-9 * L, True)
        verts, edges, faces, ov = out[0], out[1], out[2], out[3]
        if len(verts) != len(pts) or any(len(x) != 1 for x in ov):
            raise FlatFail("a flat panel's outline crosses itself")
        perm = np.array([x[0] for x in ov], np.int64)
        got = set((min(perm[a], perm[b]), max(perm[a], perm[b])) for a, b in edges)
        if not skey <= got:
            raise FlatFail("a flat panel lost part of its outline")
        T = perm[np.array(faces, np.int64).reshape(-1, 3)] if faces else np.zeros((0, 3), np.int64)
        sa = _signed2(pts, T)
        T = T[np.abs(sa) > 1e-12 * L * L]          # slivers of three points on one line
        sa = sa[np.abs(sa) > 1e-12 * L * L]
        T[sa < 0] = T[sa < 0][:, ::-1]
        T = T[_inside(T, seg, len(pts))]
        he = set(zip(T.ravel().tolist(), np.roll(T, -1, axis=1).ravel().tolist()))
        if not all((a, b) in he and (b, a) not in he for a, b in seg.tolist()):
            raise FlatFail("a flat panel's outline is not one clean border")
        tris = T
        ang = _angles2(pts, T)
        # the outline's own sharp corners: a boundary point whose whole inside angle is small
        tot = np.zeros(len(pts))
        np.add.at(tot, T.ravel(), ang.ravel())
        forced = (T < k0) & (tot[T] < CDT_DEG + 1e-6)
        todo = np.where(forced, 180.0, ang).min(1) < CDT_DEG
        if surface is not None and len(T):
            c3 = np.array(lifted)[T].mean(1)
            dev = np.array([surface.find_nearest(Vector(p))[3] or 0.0 for p in c3])
            todo |= dev > tol
        todo = np.flatnonzero(todo)
        left = len(todo)
        if not left:
            break
        cen, rad = _circle(pts, T[todo])
        free = np.flatnonzero(~used)
        add = np.zeros(len(G), bool)
        for s0 in range(0, len(todo), 256):
            d = np.linalg.norm(G[free][:, None, :] - cen[None, s0:s0 + 256], axis=2)
            add[free[(d < rad[None, s0:s0 + 256]).any(1)]] = True
        # where the outline has a short step (a border point the curved side kept), the grid is
        # too coarse: a thin triangle on such a step gets one point at the step's own scale
        # (once per step: no cascade), kept clear of the outline and of every point by half the
        # step, placed where the worst corner it makes with the triangle's three points is
        # largest: off the step's middle or, at a corner of the outline, off one of its ends
        small = []
        Tt = T[todo]
        el = np.stack([np.linalg.norm(pts[Tt[:, (k + 1) % 3]] - pts[Tt[:, k]], axis=1) for k in range(3)], 1)
        ks = np.argmin(el, 1)
        for t in np.flatnonzero(el[np.arange(len(Tt)), ks] < 0.5 * L).tolist():
            a, b = int(Tt[t, ks[t]]), int(Tt[t, (ks[t] + 1) % 3])
            if (min(a, b), max(a, b)) not in skey or (min(a, b), max(a, b)) in stepped:
                continue
            stepped.add((min(a, b), max(a, b)))
            c = int(Tt[t].sum()) - a - b
            e = pts[b] - pts[a]
            ln = float(np.hypot(e[0], e[1]))
            nrm = np.array([-e[1], e[0]]) / ln
            Q = [0.5 * (pts[a] + pts[b]) + nrm * (ln * h) for h in (math.sqrt(3.0) / 2.0, 1.5, 2.0)]
            for end, sgn in ((a, 1.0), (b, -1.0)):
                for rot in (-45.0, 45.0):
                    cr, sr = math.cos(math.radians(rot)), math.sin(math.radians(rot))
                    dvec = np.array([cr * nrm[0] - sr * nrm[1], sr * nrm[0] + cr * nrm[1]])
                    Q.extend(pts[end] + dvec * (ln * k) for k in (1.0, 1.5, 2.0, 3.0))
            Q = np.array(Q)
            ok = _even_odd(Q, SA, SB) & (_seg_dist(Q, SA, SB) >= 0.5 * ln)
            near = np.concatenate([pts, G[add]] + ([np.array(small)] if small else []))
            ok &= np.linalg.norm(near[None, :, :] - Q[:, None, :], axis=2).min(1) >= 0.5 * ln
            if not ok.any():
                continue
            Q = Q[ok]
            Pq = np.concatenate([pts[[a, b, c]], Q])
            star = np.array([[[0, 1, 3 + i], [1, 2, 3 + i], [2, 0, 3 + i]] for i in range(len(Q))]).reshape(-1, 3)
            worst = _angles2(Pq, star).min(1).reshape(-1, 3).min(1)
            small.append(Q[int(np.argmax(np.round(worst, 6)))])
        if small:
            small = np.array(small)
            # the grid keeps clear of these points as it keeps clear of the outline
            for q in small:
                used |= np.linalg.norm(G - q, axis=1) < 0.5 * L
        if not add.any() and not len(small):
            break
        used |= add
        new = np.concatenate([G[add], np.asarray(small).reshape(-1, 2)])
        pts = np.concatenate([pts, new])
        lifted.extend(lift(p) for p in new)
    return np.array(lifted), tris, left


# ------------------------------------------------------------------------------------ result

class Result:
    """A rebuilt piece in its unit frame: points V, triangles (the exported diagonals), the region
    of each triangle and whether each region is flat, the border edges it was built on, the
    triangle pairs that are quads and the sharp (= seam) edges."""

    def __init__(self, V, tris, region, flat, chain, rung):
        self.V = np.asarray(V, np.float64)
        self.tris = np.asarray(tris, np.int64).reshape(-1, 3)
        self.region = np.asarray(region, np.int64)
        self.flat = np.asarray(flat, bool)
        self.chain = np.asarray(chain, np.int64).reshape(-1, 2)
        self.rung = rung
        self.quads = np.zeros((0, 2), np.int64)
        self.sharp = np.zeros((0, 2), np.int64)
        self.info: dict = {}

    def curved_tris(self) -> np.ndarray:
        return ~self.flat[self.region] if len(self.flat) else np.ones(len(self.tris), bool)


def _walk(rows: np.ndarray, start: int, end: int, closed: bool, toward: int = -1) -> list:
    """The vertices of one border after the collapse, from start to end along its edges (a
    closed border goes round from start the way that meets `toward` first)."""
    nb: dict = {}
    for u, w in rows.tolist():
        nb.setdefault(u, []).append(w)
        nb.setdefault(w, []).append(u)

    def go(first):
        seq = [start, first]
        prev, cur = start, first
        for _ in range(len(rows) + 1):
            if cur == end:
                return seq
            nxt = [x for x in nb.get(cur, []) if x != prev]
            if len(nxt) != 1:
                return None
            prev, cur = cur, nxt[0]
            seq.append(cur)
        return None
    for first in sorted(nb.get(start, [])):
        seq = go(first)
        if seq is not None and (not closed or toward < 0 or toward in seq[:len(seq) // 2 + 1]):
            return seq
    raise FlatFail("a border broke in the collapse")


def _spread_left(ch: Chain, V) -> dict:
    """Where the border points the collapse could not remove go: evenly between the pinned
    points round them, along the border (on the snapped line when both ends snapped), so a
    flat panel's outline has no step much shorter than its neighbours (item 2: resampled)."""
    pick = set(ch.verts[ch.picks].tolist())
    f = ch.final.tolist()
    P = V[ch.verts]
    s = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))])
    at = {int(v): i for i, v in enumerate(ch.verts.tolist()[:-1] if ch.closed else ch.verts.tolist())}
    out = {}
    stops = [i for i, v in enumerate(f) if v in pick or i == 0 or i == len(f) - 1]
    for i0, i1 in zip(stops, stops[1:]):
        mid = f[i0 + 1:i1]
        if not mid:
            continue
        a, b = f[i0], f[i1]
        sa = s[at[a]]
        sb = s[-1] if (ch.closed and i1 == len(f) - 1) else s[at[b]]
        if sb <= sa:
            continue
        for j, v in enumerate(mid):
            t = (j + 1) / (len(mid) + 1)
            if a in ch.snap and b in ch.snap:
                out[v] = (1.0 - t) * ch.snap[a] + t * ch.snap[b]
            else:
                out[v] = _interp(P, s, np.array([sa + t * (sb - sa)]))[0]
    return out


def _move_guarded(Vn, F, moves: dict, guard: float) -> int:
    """Move border vertices to where they snap, each only if no face round it folds or gets a
    new thin corner. Returns how many moved."""
    if not moves or not len(F):
        return 0
    vf: dict = {}
    for f, tri in enumerate(F.tolist()):
        for v in tri:
            if v in moves:
                vf.setdefault(v, []).append(f)
    cosf = math.cos(math.radians(30.0))
    moved = 0
    for v in sorted(moves):
        fs = np.array(vf.get(v, []), np.int64)
        if not len(fs):
            Vn[v] = moves[v]
            moved += 1
            continue
        old = Vn[v].copy()
        no, _ = _cross_area(Vn, F[fs])
        ao = corner_angles(Vn, F[fs]).min(1)
        Vn[v] = moves[v]
        nn, an = _cross_area(Vn, F[fs])
        angn = corner_angles(Vn, F[fs]).min(1)
        if ((nn * no).sum(1) < cosf).any() or (an <= 0).any() or ((angn < guard) & (angn < ao - 1e-9)).any():
            Vn[v] = old
        else:
            moved += 1
    return moved


def _left_of(ch: Chain, r: int, F, label, f0, f1) -> bool:
    """Whether region r lies on the left of the chain going forward (its own faces wind the
    chain's first edge forward)."""
    e = int(ch.edges[0])
    u, w = int(ch.verts[0]), int(ch.verts[1])
    for f in (f0[e], f1[e]):
        if f >= 0 and label[f] == r:
            t = F[f].tolist()
            i = t.index(u)
            return t[(i + 1) % 3] == w
    raise FlatFail("a border lost its region")


def _pin_shared(chains, pinned, use) -> None:
    """A point on two borders (where they touch without a junction) is held like a junction:
    it can follow only one border, and moving it along that one would break the other."""
    inner = [ch.verts[1:-1] for ch, u in zip(chains, use) if u]
    if not inner:
        return
    allv = np.concatenate([np.unique(v) for v in inner])
    hits = np.bincount(allv, minlength=len(pinned))
    pinned |= hits[:len(pinned)] >= 2


def region_rebuild(V, F, L, *, scale=None, curved=(), px: float = 0.5 / PIXELS,
                   snap: float = math.inf) -> Result:
    """R1: the region rebuild of one dense piece (6.1 steps 1-5) at target edge L (unit frame).
    `scale` (per face, default 1) widens the target edge where faces are never seen."""
    from mathutils.bvhtree import BVHTree
    V = np.asarray(V, np.float64)
    F = np.asarray(F, np.int64)
    nv = len(V)
    sc = np.ones(len(F)) if scale is None else np.asarray(scale, np.float64)
    R = Regions(V, F, L, curved=curved)
    nreg = len(R.flat)
    rs = np.bincount(R.label, weights=R.A * sc, minlength=nreg) / np.maximum(
        np.bincount(R.label, weights=R.A, minlength=nreg), 1e-300)
    chains, junction, _border = trace_chains(V, F, R, L)
    pinned = junction.copy()
    curved_reg = ~R.flat
    touch = []
    for ch in chains:
        lc = L * min(rs[ch.a], rs[ch.b] if ch.b >= 0 else rs[ch.a])
        plan_chain(ch, V, lc, junction, snap)
        pinned[ch.verts[ch.picks]] = True
        touch.append(bool(curved_reg[ch.a] or (ch.b >= 0 and curved_reg[ch.b])))
    fc = curved_reg[R.label]
    cv = np.full(nv, -1, np.int64)
    cons = []
    T = R.topo
    _pin_shared(chains, pinned, touch)
    for i, ch in enumerate(chains):
        if not touch[i]:
            continue
        inner = ch.verts[1:-1]
        cv[inner[~pinned[inner]]] = i
        e = T.E[ch.edges]
        cons.append(np.concatenate([e, np.full((len(e), 1), i)], 1))
    cons = np.concatenate(cons) if cons else np.zeros((0, 3), np.int64)
    target = int(round((R.A[fc] / sc[fc] ** 2).sum() / (EQ_TRI * L * L)))
    Fc, lc_, cons_o, rounds = guarded_collapse(V, F[fc], R.label[fc], pinned, cv, cons, target, L,
                                               S=R.S[fc], px=px)
    Vn = V.copy()
    moves = {}
    for i, ch in enumerate(chains):
        if touch[i]:
            rows = cons_o[cons_o[:, 2] == i, :2]
            ch.final = np.array(_walk(rows, int(ch.verts[0]), int(ch.verts[-1]), ch.closed,
                                      int(ch.verts[ch.picks[1]])), np.int64)
        else:
            ch.final = ch.verts[ch.picks]
        for v in ch.final.tolist():
            if v in ch.snap:
                moves[v] = ch.snap[v]
        moves.update(_spread_left(ch, V))
    _move_guarded(Vn, Fc, moves, GUARD_DEG)
    faces = [Fc]
    labels = [lc_]
    newP = []
    nxt = nv
    unfixed = 0
    failed = []
    f0, f1 = _edge_faces(T, len(F))
    for r in np.flatnonzero(R.flat).tolist():
        _tick()
        pairs = []
        for ch in chains:
            if ch.a == r or ch.b == r:
                f = ch.final
                pr = np.stack([f[:-1], f[1:]], 1)
                pairs.append(pr if _left_of(ch, r, F, R.label, f0, f1) else pr[::-1, ::-1])
        if not pairs:
            failed.append(r)
            continue
        pairs = np.concatenate(pairs)
        ids, loc = np.unique(pairs, return_inverse=True)
        loc = loc.reshape(-1, 2)
        rf = np.flatnonzero(R.label == r)
        bvh = BVHTree.FromPolygons(V.tolist(), F[rf].tolist(), all_triangles=True)
        try:
            P, tr, stuck = rebuild_flat(Vn[ids], loc, R.normal[r], R.origin[r], L * rs[r], bvh)
        except FlatFail:
            failed.append(r)
            continue
        unfixed += stuck
        k0 = len(ids)
        gid = np.concatenate([ids, nxt + np.arange(len(P) - k0)])
        nxt += len(P) - k0
        newP.append(P[k0:])
        faces.append(gid[tr])
        labels.append(np.full(len(tr), r))
    if failed:
        raise FlatFail(failed)
    Vall = np.concatenate([Vn] + newP) if newP else Vn
    Fall = np.concatenate(faces) if faces else np.zeros((0, 3), np.int64)
    lab = np.concatenate(labels) if labels else np.zeros(0, np.int64)
    used = np.unique(Fall)
    remap = np.full(len(Vall), -1, np.int64)
    remap[used] = np.arange(len(used))
    chain = np.concatenate([np.stack([c.final[:-1], c.final[1:]], 1) for c in chains]) if chains \
        else np.zeros((0, 2), np.int64)
    chain = np.sort(remap[chain], axis=1)
    res = Result(Vall[used], remap[Fall], lab, R.flat, chain[(chain >= 0).all(1)], "R1")
    res.info = {"regions": int(nreg), "flat_regions": int(R.flat.sum()), "chains": len(chains),
                "collapse_rounds": int(rounds), "curved_target": target, "unfixed_flat": int(unfixed)}
    return res


def whole_collapse(V, F, L, *, scale=None, target=None, px: float = 0.5 / PIXELS,
                   snap: float = math.inf) -> Result:
    """R2: the guarded collapse of the whole piece as one region, open borders kept."""
    V = np.asarray(V, np.float64)
    F = np.asarray(F, np.int64)
    nv = len(V)
    sc = np.ones(len(F)) if scale is None else np.asarray(scale, np.float64)
    T = Topo(F, nv)
    _N, A = _cross_area(V, F)

    class _One:
        pass
    R = _One()
    R.topo, R.label, R.flat = T, np.zeros(len(F), np.int64), np.zeros(1, bool)
    chains, junction, _b = trace_chains(V, F, R, L)
    pinned = junction.copy()
    cv = np.full(nv, -1, np.int64)
    cons = []
    for ch in chains:
        plan_chain(ch, V, L, junction, snap)
        pinned[ch.verts[ch.picks]] = True
    _pin_shared(chains, pinned, [True] * len(chains))
    for i, ch in enumerate(chains):
        inner = ch.verts[1:-1]
        cv[inner[~pinned[inner]]] = i
        e = T.E[ch.edges]
        cons.append(np.concatenate([e, np.full((len(e), 1), i)], 1))
    cons = np.concatenate(cons) if cons else np.zeros((0, 3), np.int64)
    if target is None:
        target = int(round((A / sc ** 2).sum() / (EQ_TRI * L * L)))
    el = np.linalg.norm(V[T.E[:, 0]] - V[T.E[:, 1]], axis=1)
    e = float(np.median(el)) if len(el) else L
    S = smoothed_normals(_N, A, T.nbr, int(np.clip(round((0.25 * L / max(e, 1e-12)) ** 2), 1, 25)))
    Fc, lc_, cons_o, rounds = guarded_collapse(V, F, np.zeros(len(F), np.int64), pinned, cv, cons, target, L,
                                               S=S, px=px)
    for i, ch in enumerate(chains):
        ch.final = np.array(_walk(cons_o[cons_o[:, 2] == i, :2], int(ch.verts[0]), int(ch.verts[-1]),
                                  ch.closed, int(ch.verts[ch.picks[1]])), np.int64)
    used = np.unique(Fc)
    remap = np.full(nv, -1, np.int64)
    remap[used] = np.arange(len(used))
    chain = np.concatenate([np.stack([c.final[:-1], c.final[1:]], 1) for c in chains]) if chains \
        else np.zeros((0, 2), np.int64)
    chain = np.sort(remap[chain], axis=1)
    res = Result(V[used], remap[Fc], lc_, np.zeros(1, bool), chain[(chain >= 0).all(1)], "R2")
    res.info = {"collapse_rounds": int(rounds), "curved_target": int(target)}
    return res


def share(V, F, L, scale=None) -> int:
    """Triangles of the piece's surface at target edge L when every one is equilateral."""
    sc = np.ones(len(F)) if scale is None else np.asarray(scale, np.float64)
    _N, A = _cross_area(V, F)
    return int(round((A / sc ** 2).sum() / (EQ_TRI * L * L)))


def dense_edge(V, F, scale=None) -> float:
    """The target edge at which the piece's share is its own triangle count: no rebuild goes
    finer than its source."""
    sc = np.ones(len(F)) if scale is None else np.asarray(scale, np.float64)
    _N, A = _cross_area(V, F)
    return math.sqrt(float((A / sc ** 2).sum()) / (EQ_TRI * max(len(F), 1)))


def is_light(V, F, L, scale=None) -> bool:
    """Whether the piece has no more triangles than its share at edge L: a rebuild could only
    add triangles (6.1 pass-through: it is kept as it is when it passes the sliver gate)."""
    return len(F) <= share(V, F, L, scale)


def blender_collapse(V, F, target: int):
    """Blender's own quadric collapse of a triangle mesh to about `target` triangles:
    (points, triangles). (Run on Blender's own thread.)"""
    return _on_main(lambda: _blender_collapse(V, F, target))


def _blender_collapse(V, F, target: int):
    import bpy
    me = bpy.data.meshes.new("forge_hs_r3")
    ob = bpy.data.objects.new("forge_hs_r3", me)
    try:
        me.from_pydata(V.tolist(), [], F.tolist())
        bpy.context.scene.collection.objects.link(ob)
        mod = ob.modifiers.new("d", "DECIMATE")
        mod.decimate_type = "COLLAPSE"
        mod.ratio = float(min(1.0, max(target, 4) / max(len(F), 1)))
        mod.use_collapse_triangulate = True
        dg = bpy.context.evaluated_depsgraph_get()
        out = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
        co, tr = read_arrays(out)
        bpy.data.meshes.remove(out)
    finally:
        bpy.data.objects.remove(ob)
        bpy.data.meshes.remove(me)
    used = np.unique(tr)
    remap = np.full(len(co), -1, np.int64)
    remap[used] = np.arange(len(used))
    return co[used], remap[tr]


def plain_reduce(V, F, L, *, scale=None, target=None) -> Result:
    """R3: Blender's own collapse of the whole piece to its share, nothing more (flagged)."""
    V = np.asarray(V, np.float64)
    F = np.asarray(F, np.int64)
    if target is None:
        target = share(V, F, L, scale)
    co, tr = blender_collapse(V, F, target)
    T = Topo(tr, len(co))
    open_e = T.E[T.count == 1]
    res = Result(co, tr, np.zeros(len(tr), np.int64), np.zeros(1, bool), np.sort(open_e, axis=1), "R3")
    res.info = {"curved_target": int(target)}
    return res


# ------------------------------------------------------------------------------------ finish

def finish(res: Result) -> Result:
    """Quads of two triangles on the same flat (P2.16) and the hard edges, sharp and seam (P9.5,
    P11.6): every edge whose faces meet at SHARP_DEG or more. No support loops (P9.2)."""
    V, Tr = res.V, res.tris
    if not len(Tr):
        return res
    T = Topo(Tr, len(V))
    N, _A = _cross_area(V, Tr)
    f0, f1 = _edge_faces(T, len(Tr))
    two = np.flatnonzero(T.count == 2)
    dih = np.degrees(np.arccos(np.clip((N[f0[two]] * N[f1[two]]).sum(1), -1.0, 1.0)))
    res.sharp = T.E[two[dih >= SHARP_DEG]]
    # quads: an edge inside one flat region, off the borders
    ck = res.chain[:, 0] * len(V) + res.chain[:, 1] if len(res.chain) else np.zeros(0, np.int64)
    flat_t = res.flat[res.region] if len(res.flat) else np.zeros(len(Tr), bool)
    cand = two[(res.region[f0[two]] == res.region[f1[two]]) & flat_t[f0[two]] & ~np.isin(T.key[two], ck)]
    quads, score = [], []
    for e in cand.tolist():
        a, b = f0[e], f1[e]
        p, q = T.E[e]
        ta, tb = Tr[a].tolist(), Tr[b].tolist()
        ra = [x for x in ta if x != p and x != q][0]
        rb = [x for x in tb if x != p and x != q][0]
        i = ta.index(p)
        if ta[(i + 1) % 3] != q:
            p, q = q, p
        quad = np.array([p, rb, q, ra])
        P = V[quad]
        cor = []
        for k in range(4):
            u, w = P[(k + 1) % 4] - P[k], P[k - 1] - P[k]
            cor.append(math.degrees(math.atan2(np.linalg.norm(np.cross(u, w)), u @ w)))
        if min(cor) < QUAD_LO or max(cor) > QUAD_HI or abs(sum(cor) - 360.0) > 1e-3:
            continue
        other = corner_angles(V, np.array([[rb, q, ra], [ra, p, rb]])).min()
        if other < CDT_DEG:
            continue
        quads.append((a, b, e))
        score.append(max(abs(c - 90.0) for c in cor))
    used = np.zeros(len(Tr), bool)
    pairs = []
    for j in sorted(range(len(quads)), key=lambda j: (score[j], quads[j][2])):
        a, b, _e = quads[j]
        if used[a] or used[b]:
            continue
        used[a] = used[b] = True
        pairs.append((a, b))
    res.quads = np.array(pairs, np.int64).reshape(-1, 2)
    return res


def corner_normals(res: Result) -> np.ndarray:
    """Custom normals per triangle corner (m, 3, 3): averaged over the faces round each corner up
    to a sharp edge or an open border; where flat-region faces are among them, those alone count
    (flat panels shade flat), else by area and corner angle (weighted normals)."""
    V, Tr = res.V, res.tris
    m = len(Tr)
    T = Topo(Tr, len(V))
    N, A = _cross_area(V, Tr)
    ang = np.radians(corner_angles(V, Tr))
    sk = res.sharp[:, 0] * len(V) + res.sharp[:, 1] if len(res.sharp) else np.zeros(0, np.int64)
    smooth = (T.count == 2) & ~np.isin(T.key, sk)
    f0, f1 = _edge_faces(T, m)
    se = np.flatnonzero(smooth)
    ca, cb = [], []
    for side in (0, 1):
        v = T.E[se, side]
        ka = np.argmax(Tr[f0[se]] == v[:, None], axis=1)
        kb = np.argmax(Tr[f1[se]] == v[:, None], axis=1)
        ca.append(f0[se] * 3 + ka)
        cb.append(f1[se] * 3 + kb)
    fan = _components(m * 3, np.concatenate(ca), np.concatenate(cb))
    flat_t = res.flat[res.region] if len(res.flat) else np.zeros(m, bool)
    flat_c = np.repeat(flat_t, 3)
    has_flat = np.zeros(m * 3, bool)
    np.logical_or.at(has_flat, fan, flat_c)
    w = np.where(flat_c, ang.ravel(), (ang * A[:, None]).ravel())
    w = np.where(has_flat[fan] & ~flat_c, 0.0, w)
    acc = np.zeros((m * 3, 3))
    np.add.at(acc, fan, np.repeat(N, 3, axis=0) * w[:, None])
    out = _unit(acc[fan])
    bad = np.linalg.norm(out, axis=1) < 0.5
    out[bad] = np.repeat(N, 3, axis=0)[bad]
    return out.reshape(m, 3, 3)


# ------------------------------------------------------------------------------------- gates

# the 8 views of the outline check: from the corners of a cube round the piece
VIEWS = tuple(np.array((x, y, z)) / math.sqrt(3.0) for x in (-1.0, 1.0) for y in (-1.0, 1.0) for z in (-1.0, 1.0))


def _raster(P2: np.ndarray, F: np.ndarray, W: int, H: int) -> np.ndarray:
    """Which pixels (centres) of a W x H grid the triangles F of 2D points P2 (pixel units) cover."""
    mask = np.zeros((H, W), bool)
    if not len(F):
        return mask
    T = P2[F]
    x0 = np.clip(np.ceil(T[:, :, 0].min(1) - 0.5), 0, W).astype(np.int64)
    x1 = np.clip(np.floor(T[:, :, 0].max(1) - 0.5), -1, W - 1).astype(np.int64)
    y0 = np.clip(np.ceil(T[:, :, 1].min(1) - 0.5), 0, H).astype(np.int64)
    y1 = np.clip(np.floor(T[:, :, 1].max(1) - 0.5), -1, H - 1).astype(np.int64)
    w = np.maximum(x1 - x0 + 1, 0)
    h = np.maximum(y1 - y0 + 1, 0)
    cnt = w * h
    tid = np.flatnonzero(cnt > 0)
    step = 4_000_000
    i = 0
    while i < len(tid):
        _tick()
        c = np.cumsum(cnt[tid[i:]])
        j = i + max(1, int(np.searchsorted(c, step, side="right")))
        t = tid[i:j]
        k = cnt[t]
        rep = np.repeat(t, k)
        off = np.arange(int(k.sum())) - np.repeat(np.cumsum(k) - k, k)
        px = x0[rep] + off % w[rep]
        py = y0[rep] + off // w[rep]
        p = np.stack([px + 0.5, py + 0.5], 1)
        a, b, cc = T[rep, 0], T[rep, 1], T[rep, 2]

        def ef(u, v):
            return (v[:, 0] - u[:, 0]) * (p[:, 1] - u[:, 1]) - (v[:, 1] - u[:, 1]) * (p[:, 0] - u[:, 0])
        e0, e1, e2 = ef(a, b), ef(b, cc), ef(cc, a)
        ins = ((e0 >= 0) & (e1 >= 0) & (e2 >= 0)) | ((e0 <= 0) & (e1 <= 0) & (e2 <= 0))
        mask[py[ins], px[ins]] = True
        i = j
    return mask


def _outline(mask: np.ndarray) -> np.ndarray:
    inner = mask.copy()
    inner[1:, :] &= mask[:-1, :]
    inner[:-1, :] &= mask[1:, :]
    inner[:, 1:] &= mask[:, :-1]
    inner[:, :-1] &= mask[:, 1:]
    inner[0, :] = inner[-1, :] = False
    inner[:, 0] = inner[:, -1] = False
    return mask & ~inner


def _dist_to(mask: np.ndarray, K: int = 8) -> np.ndarray:
    """Pixel distance (chessboard) of every pixel to the set `mask`, K + 1 beyond K."""
    d = np.full(mask.shape, K + 1, np.int64)
    d[mask] = 0
    cur = mask.copy()
    for k in range(1, K + 1):
        nx = cur.copy()
        nx[1:, :] |= cur[:-1, :]
        nx[:-1, :] |= cur[1:, :]
        nx[:, 1:] |= cur[:, :-1]
        nx[:, :-1] |= cur[:, 1:]
        nx[1:, 1:] |= cur[:-1, :-1]
        nx[:-1, :-1] |= cur[1:, 1:]
        nx[1:, :-1] |= cur[:-1, 1:]
        nx[:-1, 1:] |= cur[1:, :-1]
        d[nx & ~cur] = np.minimum(d[nx & ~cur], k)
        cur = nx
    return d


def outline_error(Va, Fa, Vb, Fb, size: float, pixels: int = PIXELS) -> dict:
    """How far apart the outlines of two meshes are, seen from the 8 VIEWS with `pixels` across
    `size` (orthographic): p99 and largest pixel distance between the two outlines."""
    px = size / pixels
    dists = []
    worst = []
    for d in VIEWS:
        _tick()
        u, w = _basis(d)
        A2 = np.stack([Va @ u, Va @ w], 1) / px
        B2 = np.stack([Vb @ u, Vb @ w], 1) / px
        lo = np.minimum(A2.min(0), B2.min(0)) - 3
        hi = np.maximum(A2.max(0), B2.max(0)) + 3
        W, H = (int(math.ceil(x)) for x in (hi - lo))
        ma, mb = _raster(A2 - lo, Fa, W, H), _raster(B2 - lo, Fb, W, H)
        oa, ob = _outline(ma), _outline(mb)
        da, db = _dist_to(ob)[oa], _dist_to(oa)[ob]
        dd = np.concatenate([da, db])
        dists.append(dd)
        worst.append(int(dd.max()) if len(dd) else 0)
    allv = np.concatenate(dists) if dists else np.zeros(1)
    return {"p99": float(np.percentile(allv, 99)) if len(allv) else 0.0, "max": max(worst) if worst else 0}


def surface_error(Va, Fa, Vb, Fb, L: float, seen=None) -> dict:
    """Two-sided surface distance in target edges: from the new mesh's corners, edge middles and
    face centres to the source, and from the source's (seen) points to the new mesh: p99, max."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    ta = BVHTree.FromPolygons(Va.tolist(), Fa.tolist(), all_triangles=True)
    tb = BVHTree.FromPolygons(Vb.tolist(), Fb.tolist(), all_triangles=True)
    Tb = Topo(Fb, len(Vb))
    sb = np.concatenate([Vb[np.unique(Fb)], 0.5 * (Vb[Tb.E[:, 0]] + Vb[Tb.E[:, 1]]), Vb[Fb].mean(1)])
    fa = np.arange(len(Fa)) if seen is None else np.flatnonzero(seen)
    sa = np.concatenate([Va[np.unique(Fa[fa])], Va[Fa[fa]].mean(1)])
    if len(sa) > 60000:
        sa = sa[np.linspace(0, len(sa) - 1, 60000).astype(np.int64)]
    d1 = np.array([ta.find_nearest(Vector(p))[3] for p in sb]) if len(sb) else np.zeros(1)
    d2 = np.array([tb.find_nearest(Vector(p))[3] for p in sa]) if len(sa) else np.zeros(1)
    d = np.concatenate([d1, d2]) / L
    return {"p99": float(np.percentile(d, 99)), "max": float(d.max())}


def flipped_faces(Va, Fa, Vb, Fb, L: float = 0.0) -> int:
    """New faces that face the other way from the source surface under them. Where the source
    is thin (a tyre wall, a sheet with two sides), the nearest source face can be the far side:
    a face is only counted when no source face within SURFACE target edges of its nearest one
    faces its way."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    ta = BVHTree.FromPolygons(Va.tolist(), Fa.tolist(), all_triangles=True)
    N, A = _cross_area(Vb, Fb)
    c = Vb[Fb].mean(1)
    n = 0
    for i, (p, q, a) in enumerate(zip(c, N, A)):
        if i % 20000 == 0:
            _tick()
        if a <= 0:
            continue
        hit = ta.find_nearest(Vector(p))
        if hit[1] is None or float(np.dot(np.array(hit[1]), q)) >= 0.0:
            continue
        near = ta.find_nearest_range(Vector(p), hit[3] + SURFACE * L) if L > 0 else []
        if not any(float(np.dot(np.array(h[1]), q)) > 0.0 for h in near):
            n += 1
    return n


def _sample_edges(V, E, step):
    if not len(E):
        return np.zeros((0, 3))
    a, b = V[E[:, 0]], V[E[:, 1]]
    k = np.maximum(1, np.ceil(np.linalg.norm(b - a, axis=1) / step)).astype(np.int64)
    rep = np.repeat(np.arange(len(E)), k + 1)
    t = (np.arange(int((k + 1).sum())) - np.repeat(np.cumsum(k + 1) - (k + 1), k + 1)) / np.repeat(k, k + 1)
    return a[rep] + t[:, None] * (b - a)[rep]


def open_borders(Va, Fa, Vb, Fb, L: float) -> dict:
    """New open edges away from the source's open borders (a new hole), and source open borders
    no new open edge follows (closed over: a new cap)."""
    from mathutils.kdtree import KDTree
    Ta, Tb = Topo(Fa, len(Va)), Topo(Fb, len(Vb))
    ea, eb = Ta.E[Ta.count == 1], Tb.E[Tb.count == 1]
    tol = 0.35 * L
    pa, pb = _sample_edges(Va, ea, 0.1 * L), _sample_edges(Vb, eb, 0.1 * L)

    def far(src, dst):
        if not len(src):
            return 0
        if not len(dst):
            return len(src)
        kd = KDTree(len(dst))
        for i, p in enumerate(dst):
            kd.insert(p.tolist(), i)
        kd.balance()
        return int(sum(1 for p in src if kd.find(p.tolist())[2] > tol))
    return {"new_holes": far(pb, pa), "capped": far(pa, pb), "open_edges": int(len(eb)),
            "source_open_edges": int(len(ea))}


def sliver_counts(res: Result) -> dict:
    """Corners under SLIVER_DEG, and the share of curved triangles with a corner under GUARD_DEG,
    not counting corners the outline itself forces: a corner between two border edges of a
    triangle that is the only one of its region there."""
    V, Tr = res.V, res.tris
    if not len(Tr):
        return {"under8": 0, "curved_under15_share": 0.0, "forced": 0, "min_deg": 180.0}
    ang = np.round(corner_angles(V, Tr), 3)      # (to a thousandth of a degree, as a mesh stores it:
                                                 # a corner of 15 degrees is not under 15)
    ck = set((res.chain[:, 0] * len(V) + res.chain[:, 1]).tolist()) if len(res.chain) else set()
    nvv = len(V)

    def key(a, b):
        return min(a, b) * nvv + max(a, b)
    fan = {}
    for t, (tri, r) in enumerate(zip(Tr.tolist(), res.region.tolist())):
        for v in tri:
            fan[(v, r)] = fan.get((v, r), 0) + 1
    forced = np.zeros(ang.shape, bool)
    for t in np.flatnonzero(ang.min(1) < GUARD_DEG).tolist():
        tri = Tr[t].tolist()
        r = int(res.region[t])
        for k in range(3):
            v, a, b = tri[k], tri[(k + 1) % 3], tri[(k + 2) % 3]
            if key(v, a) in ck and key(v, b) in ck and fan[(v, r)] == 1:
                forced[t, k] = True
    eff = np.where(forced, 180.0, ang)
    curved = res.curved_tris()
    nc = int(curved.sum())
    return {"under8": int((eff < SLIVER_DEG).sum()),
            "curved_under15_share": float(((eff.min(1) < GUARD_DEG) & curved).sum() / nc) if nc else 0.0,
            "forced": int((forced & (ang < SLIVER_DEG)).sum()),
            "min_deg": float(eff.min())}


def check(V, F, res: Result, L: float, size: float = 1.0, seen=None, rough: bool = False) -> dict:
    """The gates (6.1 item 6) of a rebuilt piece against its dense source, all in the unit frame.
    `rough` (R3) only asks for a sound surface. Returns the measures, `ok` and the reasons in
    plain words."""
    g: dict = {"tris": int(len(res.tris))}
    why = []
    Tn = Topo(res.tris, len(res.V)) if len(res.tris) else None
    g["nonmanifold"] = int((Tn.count > 2).sum()) if Tn else 0
    g["loose"] = int(len(res.V) - len(np.unique(res.tris))) if len(res.tris) else int(len(res.V))
    if not len(res.tris):
        why.append("nothing was left")
    if g["nonmanifold"]:
        why.append(f"{g['nonmanifold']} edges with more than two faces")
    if g["loose"]:
        why.append(f"{g['loose']} loose points")
    ob = open_borders(V, F, res.V, res.tris, L) if len(res.tris) else {"new_holes": 0, "capped": 0}
    g.update(ob)
    if ob["new_holes"]:
        why.append("a new hole in the surface")
    if ob["capped"]:
        why.append("an open border was closed over")
    g["flipped"] = flipped_faces(V, F, res.V, res.tris, L) if len(res.tris) else 0
    if g["flipped"]:
        why.append(f"{g['flipped']} faces turned over")
    if len(res.tris):
        s = sliver_counts(res)
        g.update(s)              # (counted on every rung: the rows say every thin corner kept)
    if not rough and len(res.tris):
        if s["under8"]:
            why.append(f"{s['under8']} corners under {SLIVER_DEG:g} degrees")
        if s["curved_under15_share"] > CURVE_SHARE:
            why.append(f"{100 * s['curved_under15_share']:.1f}% thin triangles on curves")
        o = outline_error(V, F, res.V, res.tris, size)
        g["outline_px"], g["outline_max_px"] = o["p99"], o["max"]
        if o["p99"] > OUTLINE_PX:
            why.append(f"outline moved {o['p99']:.1f} pixels")
        d = surface_error(V, F, res.V, res.tris, L, seen)
        g["surface"], g["surface_max"] = d["p99"], d["max"]
        if d["p99"] > SURFACE:
            why.append("the surface moved")
    g["ok"] = not why
    g["why"] = why
    return g


# ------------------------------------------------------------------------------------ ladder

class Outcome:
    """What the ladder did with one piece: the kept result (world units) or None, the rung,
    the gates of every rung tried, and plain rows."""

    def __init__(self):
        self.result = None
        self.rung = None
        self.tried = []          # (rung, gates or None, reason)
        self.flagged = False
        self.frame = None

    def rows(self, where: str = "this piece") -> list:
        if self.rung == "R1":
            return [_fit(f"{where}: rebuilt along panel lines")]
        if self.rung == "R0":
            return [_fit(f"{where}: already light, kept as it is")]
        first = self.tried[0][2] if self.tried else ""
        if self.rung == "R2":
            return [_fit(f"{where}: plain reduction"), _fit(f"  ({first})")]
        if self.rung == "R3":
            return [_fit(f"{where}: rough, needs a look"), _fit(f"  ({first})")]
        return [_fit(f"{where}: kept as it was"), _fit(f"  ({first})")]


def _fit(text: str, n: int = 44) -> str:
    return text if len(text) <= n else text[:n - 3].rstrip() + "..."


def sweep_slivers(res: Result, L: float) -> Result:
    """The last sweep over a rebuilt piece (P2.8): corners under SLIVER_DEG that the seed left, or
    that feature lines closer together than the target edge make, are mended by flips and
    collapses that move the surface less than half its gate, with no feature line or region
    held fixed; open borders stay open. The borders the piece was built on are read again from
    its regions afterwards. A piece with no such corner comes back as it is."""
    V, F = res.V, res.tris
    if not len(F) or np.round(corner_angles(V, F), 3).min() >= SLIVER_DEG:
        return res
    n = len(V)
    Fc, lab, _c, _r = guarded_collapse(V, F, res.region, np.zeros(n, bool), np.full(n, -1, np.int64),
                                       np.zeros((0, 3), np.int64), len(F), L, guard=SLIVER_DEG, sweep=True)
    used = np.unique(Fc)
    remap = np.full(n, -1, np.int64)
    remap[used] = np.arange(len(used))
    Fn = remap[Fc]
    T = Topo(Fn, len(used))
    f0, f1 = _edge_faces(T, len(Fn))
    cut = (T.count == 1) | ((T.count == 2) & (lab[np.maximum(f0, 0)] != lab[np.maximum(f1, 0)]))
    out = Result(V[used], Fn, lab, res.flat, np.sort(T.E[cut], axis=1), res.rung)
    out.info = dict(res.info, swept=int(len(F) - len(Fn)))
    return out


def r1(V, F, L, scale=None, px: float = 0.5 / PIXELS, snap: float = math.inf):
    """R1 with its own retry: a flat region whose outline will not lie flat is rebuilt as a
    curved one instead (at most twice); then the last sweep over thin corners."""
    curved: list = []
    for _ in range(3):
        try:
            return sweep_slivers(region_rebuild(V, F, L, scale=scale, curved=curved, px=px, snap=snap), L)
        except FlatFail as exc:
            bad = exc.args[0] if exc.args and isinstance(exc.args[0], list) else None
            if not bad:
                raise
            curved = sorted(set(curved) | set(bad))
    return region_rebuild(V, F, L, scale=scale, curved=curved, px=px, snap=snap)


def r2(V, F, L, scale=None, target=None, px: float = 0.5 / PIXELS, snap: float = math.inf):
    return sweep_slivers(whole_collapse(V, F, L, scale=scale, target=target, px=px, snap=snap), L)


def r3(V, F, L, scale=None, target=None):
    return plain_reduce(V, F, L, scale=scale, target=target)


def rebuild(co, tris, edge: float, *, size: float | None = None, seen=None, scale=None, first=None,
            seeded=None) -> Outcome:
    """The ladder for one dense piece (world coordinates `co`, triangles `tris`) at target edge
    `edge` (world units). `size` is the model's largest size for the outline check (default the
    piece's own); `seen` (per face) limits the surface check to seen faces; `scale` (per face)
    widens the target edge where faces are never seen. `first` is R1's result (or the error it
    stopped on) when the caller already made it, on `seeded` (points, triangles, scale in the
    piece's unit frame). Nothing is changed in Blender."""
    out = Outcome()
    co = np.asarray(co, np.float64)
    F = np.asarray(tris, np.int64).reshape(-1, 3)
    fr = Frame(co)
    out.frame = fr
    V = fr.to(co)
    L = edge / fr.s
    sz = (size / fr.s) if size else 1.0
    target = None
    Vs, Fs, scs = seeded if seeded is not None else (V, F, scale)
    px = 0.5 * sz / PIXELS
    # a piece already lighter than its share is never rebuilt finer than its own source
    light = is_light(V, F, L, scale)
    L = max(L, dense_edge(V, F, scale))
    # R0: a piece with fewer triangles than its rebuild would have is kept as it is, when its own
    # triangles pass the sliver gate (6.1 pass-through)
    if first is None and not light:
        try:
            if Vs is V:
                Vs, Fs, scs = seed(V, F, L, scale)
            first = r1(Vs, Fs, L, scs, px)
        except Exception as exc:     # (said by R1's own rung below)
            first = exc
    n1 = len(F) + 1 if light else len(first.tris) if isinstance(first, Result) else share(V, F, L, scale)
    if len(F) < n1:
        res = finish(Result(V, F, np.zeros(len(F), np.int64), np.zeros(1, bool), _open_edges(F, len(V)), "R0"))
        g = check(V, F, res, L, sz, seen)
        if g["ok"]:
            res.V = fr.back(res.V)
            out.result, out.rung = res, "R0"
            out.tried.append(("R0", g, ""))
            return out
    tries = [(r, math.inf) for r in RUNGS]
    while tries:
        rung, snap = tries.pop(0)
        try:
            if rung != "R3" and Vs is V:
                Vs, Fs, scs = seed(V, F, L, scale)
            if rung == "R1" and first is not None and snap == math.inf:
                if isinstance(first, Exception):
                    raise first
                res = first
            elif rung == "R1":
                res = r1(Vs, Fs, L, scs, px, snap)
            elif rung == "R2":
                res = r2(Vs, Fs, L, scs, target, px, snap)
            else:
                # (from the dense piece: a second collapse of the seed can turn a face over)
                res = r3(V, F, L, scale, target)
            res = finish(res)
        except Exception as exc:     # a rung that breaks is refused, never kept
            out.tried.append((rung, None, _plain(exc)))
            continue
        g = check(V, F, res, L, sz, seen, rough=(rung == "R3"))
        if rung == "R1":
            target = len(res.tris)
        if not g["ok"] and rung != "R3" and snap == math.inf and g.get("outline_px", 0.0) > OUTLINE_PX:
            # the outline shows a snapped line: the same rung again, no snap moving a point more
            # than half a pixel (a straight panel line stays straight where no view sees it)
            tries.insert(0, (rung, px))
        if g["ok"]:
            res.V = fr.back(res.V)
            out.result, out.rung = res, rung
            out.flagged = rung == "R3"
            out.tried.append((rung, g, ""))
            return out
        out.tried.append((rung, g, g["why"][0]))
    out.flagged = True
    return out


def seed(V, F, L, scale=None):
    """The piece reduced by Blender's collapse to SEED times its share when it is denser than
    that (6.1 step 4), else as it is: (points, triangles, per-face scale)."""
    n = SEED * share(V, F, L, scale)
    if len(F) <= n:
        return V, F, scale
    co, tr = blender_collapse(V, F, int(n))
    if scale is not None:
        # each new face keeps the scale of the nearest source face
        from mathutils.kdtree import KDTree
        cen = V[F].mean(1)
        kd = KDTree(len(cen))
        for i, c in enumerate(cen.tolist()):
            kd.insert(c, i)
        kd.balance()
        sc = np.asarray(scale, np.float64)
        scale = np.array([sc[kd.find(c)[1]] for c in co[tr].mean(1).tolist()])
    return co, tr, scale


def edge_for(co, tris, count: int, *, size: float | None = None, scale=None, tol: float = 0.05,
             tries: int = 5) -> float:
    """The target edge (world units) at which R1 makes about `count` triangles of this piece
    (within `tol`, else the nearest of `tries` steps): a secant on the logarithms, starting
    from the equilateral share. Curves keep a vertex every 22.5 degrees, so a piece with tight
    curves needs a longer edge than its area alone says."""
    co = np.asarray(co, np.float64)
    F = np.asarray(tris, np.int64).reshape(-1, 3)
    fr = Frame(co)
    V = fr.to(co)
    sz = (size / fr.s) if size else 1.0
    px = 0.5 * sz / PIXELS
    _N, A = _cross_area(V, F)
    sc = np.ones(len(F)) if scale is None else np.asarray(scale, np.float64)
    L = math.sqrt(float((A / sc ** 2).sum()) / (EQ_TRI * max(count, 1)))

    def made(Lx):
        Vs, Fs, scs = seed(V, F, Lx, scale)
        try:
            return len(r1(Vs, Fs, Lx, scs, px).tris)
        except Exception:        # no rebuild at this edge: judge by the share
            return share(Vs, Fs, Lx, scs)
    pts = []
    for _ in range(tries):
        n = max(made(L), 1)
        pts.append((abs(math.log(n / count)), L, n))
        if abs(n / count - 1.0) <= tol:
            break
        if len(pts) >= 2 and pts[-1][2] != pts[-2][2] and pts[-1][1] != pts[-2][1]:
            k = (math.log(pts[-1][2]) - math.log(pts[-2][2])) / (math.log(pts[-1][1]) - math.log(pts[-2][1]))
            k = min(-0.5, max(-4.0, k))
        else:
            k = -2.0
        L = L * math.exp(math.log(count / n) / k)
    return min(pts)[1] * fr.s


def _plain(exc: Exception) -> str:
    if isinstance(exc, FlatFail):
        a = exc.args[0] if exc.args else ""
        return a if isinstance(a, str) else "a flat panel would not lie flat"
    return "the rebuild stopped on an error"


# ----------------------------------------------------------------------------------- Blender

def read_arrays(me):
    """(points float64 (n, 3), triangles (m, 3)) of a Blender mesh."""
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    me.calc_loop_triangles()
    tr = np.empty(len(me.loop_triangles) * 3, np.int64)
    me.loop_triangles.foreach_get("vertices", tr)
    return co.reshape(-1, 3), tr.reshape(-1, 3)


def write_mesh(me, res: Result) -> None:
    """Write a kept result into a Blender mesh: its faces (quads where two flat triangles pair),
    sharp and seam on the hard edges, custom normals (flat panels shade flat)."""
    V, Tr = res.V, res.tris
    cn = corner_normals(res)
    plain = getattr(res, "plain", None)
    plain = np.asarray(plain, bool) if plain is not None and len(plain) == len(Tr) else np.zeros(len(Tr), bool)
    cn[plain] = 0.0                              # (a zero custom normal keeps Blender's own)
    inq = np.full(len(Tr), -1, np.int64)
    for j, (a, b) in enumerate(res.quads.tolist()):
        inq[a] = j
        inq[b] = j
    tmat = getattr(res, "material", None)
    tmat = np.zeros(len(Tr), np.int64) if tmat is None else np.asarray(tmat, np.int64)
    polys, pnorm, preg, pmat = [], [], [], []
    done = set()
    for t in range(len(Tr)):
        j = inq[t]
        if j < 0:
            polys.append(Tr[t].tolist())
            pnorm.extend(cn[t].tolist())
            preg.append(int(res.region[t]))
            pmat.append(int(tmat[t]))
            continue
        if j in done:
            continue
        done.add(j)
        a, b = res.quads[j]
        ta, tb = Tr[a].tolist(), Tr[b].tolist()
        shared = [x for x in ta if x in tb]
        p, q = shared
        i = ta.index(p)
        if ta[(i + 1) % 3] != q:
            p, q = q, p
        ra = [x for x in ta if x not in shared][0]
        rb = [x for x in tb if x not in shared][0]
        quad = [p, rb, q, ra]
        nrm = {}
        for tt in (a, b):
            for k, v in enumerate(Tr[tt].tolist()):
                nrm[v] = cn[tt, k].tolist()
        polys.append(quad)
        pnorm.extend(nrm[v] for v in quad)
        preg.append(int(res.region[a]))
        pmat.append(int(tmat[a]))
    mats = [m for m in me.materials]
    me.clear_geometry()
    me.from_pydata(V.tolist(), [], polys)
    for m in mats:
        if m is not None and m.name not in [x.name for x in me.materials if x]:
            me.materials.append(m)
    me.update()
    if len(me.materials) > 1:
        me.polygons.foreach_set("material_index", np.minimum(np.array(pmat, np.int32), len(me.materials) - 1))
    me.polygons.foreach_set("use_smooth", np.ones(len(me.polygons), bool))
    ev = np.empty(len(me.edges) * 2, np.int64)
    me.edges.foreach_get("vertices", ev)
    ev = np.sort(ev.reshape(-1, 2), axis=1)
    nv = len(V)
    sk = res.sharp[:, 0] * nv + res.sharp[:, 1] if len(res.sharp) else np.zeros(0, np.int64)
    hard = np.isin(ev[:, 0] * nv + ev[:, 1], sk)
    me.edges.foreach_set("use_edge_sharp", hard)
    me.edges.foreach_set("use_seam", hard)
    a = me.attributes.get("forge_hs_region") or me.attributes.new("forge_hs_region", "INT", "FACE")
    a.data.foreach_set("value", np.array(preg, np.int32))
    if not plain.all():                          # (pieces kept as they were get none at all)
        me.normals_split_custom_set(pnorm)
    me.update()


def rebuild_mesh(me, edge: float, **kw) -> Outcome:
    """The ladder on a Blender mesh: the mesh is rewritten only when a rung's result passed its
    gates; otherwise it is left exactly as it was."""
    co, tr = read_arrays(me)
    out = rebuild(co, tr, edge, **kw)
    if out.result is not None:
        write_mesh(me, out.result)
    return out


# ===================================================================================== model
# A whole machine (6.1 with the HS1 parts of 6.2): its loose shells are the pieces, faces seen
# from no direction are removed (or get a coarser edge when the player gets in), one target edge
# is solved from the budget for the whole model, and every piece goes down its own ladder. All
# work is done in the model's unit frame (its bounding box centre, its largest extent 1), so the
# same model at any scale gives the same result.

SEAM = 0.05            # open-border points closer than this share of their local edge are one point
CHIP_PX = 2.0          # a piece under this many outline pixels across (at PIXELS) ...
CHIP_AREA = 1e-5       # ... and under this share of the model's area is a chip: dropped
SEEN_DIRS = 64         # directions over the whole sphere the model is looked at from
SEEN_STEP = 0.5        # ray spacing of each view, in target edges
REACH = 2.0            # seen faces reach this many target edges into unseen ones of their panel
UNSEEN_SCALE = 2.0     # 'Player gets in': never-seen faces get this many target edges
BUDGET_TOL = 0.10      # the whole model's triangles within this share of the budget
SOLVE_TOL = 0.05       # the edge solve stops when R1's total is this close to the budget
SOLVE_TRIES = 4        # ... or after this many measured totals
SOLVE_MAX = 2.0        # the edge never grows past this many times the even share's: a budget too
                       # small for some piece's curves is said, not paid for by every other piece


def _tree(V, F):
    """A BVH tree of triangles F (its face index is the row of F), built through a temporary
    mesh: lean on millions of faces. (Built on Blender's own thread.)"""
    return _on_main(lambda: _tree_main(V, F))


def _tree_main(V, F):
    import bpy
    from mathutils.bvhtree import BVHTree
    F = np.asarray(F, np.int64).reshape(-1, 3)
    me = bpy.data.meshes.new("forge_hs_tree")
    me.vertices.add(len(V))
    me.vertices.foreach_set("co", np.asarray(V, np.float32).ravel())
    me.loops.add(F.size)
    me.loops.foreach_set("vertex_index", F.ravel().astype(np.int32))
    me.polygons.add(len(F))
    me.polygons.foreach_set("loop_start", np.arange(0, F.size, 3, dtype=np.int32))
    me.update()
    ob = bpy.data.objects.new("forge_hs_tree", me)
    bpy.context.scene.collection.objects.link(ob)
    try:
        tree = BVHTree.FromObject(ob, bpy.context.evaluated_depsgraph_get())
    finally:
        bpy.data.objects.remove(ob)
        bpy.data.meshes.remove(me)
    return tree


def _local_edge(V, T: Topo) -> np.ndarray:
    """Mean length of the edges at each point."""
    n = len(V)
    el = np.linalg.norm(V[T.E[:, 0]] - V[T.E[:, 1]], axis=1)
    deg = np.bincount(T.E.ravel(), minlength=n)
    return np.bincount(T.E.ravel(), weights=np.repeat(el, 2), minlength=n) / np.maximum(deg, 1)


def weld_seams(V, F):
    """Open-border points lying on each other (closer than SEAM of their local edge) are one
    point: a seam the generator split (for its texture) is not a border. Points inside a surface
    are never merged, so shells that only touch stay apart, and a merge that would give an edge
    more than two faces is not made. Returns (point map, faces kept, points merged)."""
    V = np.asarray(V, np.float64)
    F = np.asarray(F, np.int64).reshape(-1, 3)
    n = len(V)
    rep = np.arange(n)
    if not len(F):
        return rep, np.zeros(0, bool), 0
    T = Topo(F, n)
    _tick()
    le = _local_edge(V, T)
    bv = np.unique(T.E[T.count == 1])
    if len(bv) >= 2:
        from mathutils.kdtree import KDTree
        P = V[bv].tolist()
        lb = (SEAM * le[bv]).tolist()
        kd = KDTree(len(bv))
        for i, p in enumerate(P):
            if i % 20000 == 0:
                _tick()
            kd.insert(p, i)
        _tick()
        kd.balance()
        a, b = [], []
        for i, p in enumerate(P):
            if i % 20000 == 0:
                _tick()
            for _c, j, d in kd.find_range(p, lb[i]):
                if j > i and d <= min(lb[i], lb[j]):
                    a.append(i)
                    b.append(j)
        if a:
            grp = _components(len(bv), np.array(a), np.array(b))
            rep[bv] = bv[grp]
    for _ in range(4):
        _tick()
        G = rep[F]
        keep = (G[:, 0] != G[:, 1]) & (G[:, 1] != G[:, 2]) & (G[:, 2] != G[:, 0])
        Tg = Topo(G[keep], n)
        bad = np.unique(Tg.E[Tg.count > 2])
        bad = bad[np.isin(bad, rep[rep != np.arange(n)])]
        if not len(bad):
            break
        undo = np.isin(rep, bad)          # every point of a merge that made a fan of 3+ faces
        rep[undo] = np.flatnonzero(undo)
    G = rep[F]
    keep = (G[:, 0] != G[:, 1]) & (G[:, 1] != G[:, 2]) & (G[:, 2] != G[:, 0])
    return rep, keep, int((rep != np.arange(n)).sum())


def shells(F, n: int) -> np.ndarray:
    """The shell of each face: faces sharing a point are one shell (label: its smallest point)."""
    F = np.asarray(F, np.int64).reshape(-1, 3)
    if not len(F):
        return np.zeros(0, np.int64)
    lab = _components(n, np.concatenate([F[:, 0], F[:, 0]]), np.concatenate([F[:, 1], F[:, 2]]))
    return lab[F[:, 0]]


def view_dirs(n: int = SEEN_DIRS) -> np.ndarray:
    """n directions spread evenly over the whole sphere (a Fibonacci spiral, always the same)."""
    i = np.arange(n) + 0.5
    z = 1.0 - 2.0 * i / n
    r = np.sqrt(np.maximum(0.0, 1.0 - z * z))
    phi = i * math.pi * (3.0 - math.sqrt(5.0))
    return np.stack([r * np.cos(phi), r * np.sin(phi), z], 1)


def _within(V, E, start: np.ndarray, radius: float) -> np.ndarray:
    """Points within `radius` of the `start` points along the edges E (shortest paths)."""
    return _distances(V, E, start, radius) <= radius


def _distances(V, E, start: np.ndarray, radius: float) -> np.ndarray:
    """Shortest-path length along the edges E from the `start` points to every point, up to
    `radius` (inf beyond)."""
    n = len(V)
    d = np.full(n, np.inf)
    d[start] = 0.0
    if not len(E):
        return d
    a = np.concatenate([E[:, 0], E[:, 1]])
    b = np.concatenate([E[:, 1], E[:, 0]])
    w = np.linalg.norm(V[a] - V[b], axis=1)
    o = np.argsort(a, kind="stable")
    a, b, w = a[o], b[o], w[o]
    ptr = np.searchsorted(a, np.arange(n + 1))
    front = np.flatnonzero(d == 0.0)
    while len(front):
        cnt = ptr[front + 1] - ptr[front]
        idx = np.repeat(ptr[front], cnt) + (np.arange(int(cnt.sum())) - np.repeat(np.cumsum(cnt) - cnt, cnt))
        nd = np.repeat(d[front], cnt) + w[idx]
        tgt = b[idx]
        ok = nd <= radius
        tgt, nd = tgt[ok], nd[ok]
        better = nd < d[tgt]
        tgt, nd = tgt[better], nd[better]
        if not len(tgt):
            break
        old = d.copy()
        np.minimum.at(d, tgt, nd)
        front = np.flatnonzero(d < old)
    return d


def seen_faces(V, F, edge: float, dirs: int = SEEN_DIRS, step: float = SEEN_STEP) -> np.ndarray:
    """Per face: is it the first surface along any ray of an orthographic grid (spacing `step`
    target edges) from any of `dirs` directions over the whole sphere? A face smaller than the
    ray spacing whose corners are all within one spacing of a hit face (along the surface) counts
    as seen (it can fall between the rays; a bigger one is hit when it shows). What is left
    out of the rest, and where it is cut, cut_unseen says."""
    from mathutils import Vector
    V = np.asarray(V, np.float64)
    F = np.asarray(F, np.int64).reshape(-1, 3)
    m = len(F)
    if not m:
        return np.zeros(0, bool)
    tree = _tree(V, F)
    s = step * edge
    lo, hi = V.min(0), V.max(0)
    c = 0.5 * (lo + hi)
    R = 0.5 * float(np.linalg.norm(hi - lo)) + s
    hit = np.zeros(m, bool)
    for d in view_dirs(dirs):
        _tick()
        u, w = _basis(d)
        pu, pw = (V - c) @ u, (V - c) @ w
        xs = np.arange(math.floor(pu.min() / s), math.ceil(pu.max() / s) + 1) * s
        ys = np.arange(math.floor(pw.min() / s), math.ceil(pw.max() / s) + 1) * s
        base = c - d * (R + s)
        dv = Vector(d.tolist())
        for x in xs.tolist():
            row = base + x * u
            for y in ys.tolist():
                h = tree.ray_cast(Vector((row + y * w).tolist()), dv, 2.0 * R + 2.0 * s)
                if h[2] is not None:
                    hit[h[2]] = True
    T = Topo(F, len(V))
    near = _within(V, T.E, np.unique(F[hit]), s)
    P = V[F]
    small = np.max([np.linalg.norm(P[:, k] - P[:, (k + 1) % 3], axis=1) for k in range(3)], axis=0) <= s
    return hit | (small & near[F].all(1))


class Cut:
    """What cut_unseen did to one piece: the points and faces kept (cut faces split), the
    source face of each, and how many faces were left out whole."""

    def __init__(self, V, F, src, removed: int, unseen):
        self.V, self.F, self.src, self.removed, self.unseen = V, F, src, removed, unseen


def cut_unseen(V, F, seen, edge: float, cut: bool = True) -> Cut:
    """The faces of one piece never seen from outside, from `seen` (seen_faces): the seen faces
    reach REACH target edges along their own panel (faces joined across edges that turn less
    than FEATURE_DEG) into what no ray hit, never across a feature line. A face of a panel no
    seen face reaches is left out whole (cut along the panel's feature lines); within a seen
    panel the cut follows the line where that reach ends, through the faces (each cut face
    split there, the new points on its edges), so its border is clean whatever the face size.
    (A smooth body with its cabin joined to the outer skin is one panel: the cabin deeper than
    the reach is left out, never kept whole for being joined.) A patch smaller than one target
    edge squared is too small to leave out at this edge and stays. With `cut` False nothing is
    cut: `unseen` alone says which faces are past the reach."""
    V = np.asarray(V, np.float64)
    F = np.asarray(F, np.int64).reshape(-1, 3)
    m, n = len(F), len(V)
    seen = np.asarray(seen, bool)
    T = Topo(F, n)
    N, A = _cross_area(V, F)
    f0, f1 = _edge_faces(T, m)
    two = T.count == 2
    smooth = two & ((N[f0] * N[np.maximum(f1, 0)]).sum(1) > math.cos(math.radians(FEATURE_DEG)))
    panel = _components(m, f0[smooth], f1[smooth])
    # distances from the seen faces along each panel: a corner (point, panel) per face corner
    key = F.ravel() * m + np.repeat(panel, 3)
    uk, node = np.unique(key, return_inverse=True)
    node = node.reshape(-1, 3)
    P = V[uk // m]
    E = np.concatenate([node[:, [0, 1]], node[:, [1, 2]], node[:, [2, 0]]])
    D = REACH * edge
    longest = float(_longest(V, F).max()) if m else 0.0
    dn = _distances(P, E, np.unique(node[seen]), D + longest)
    reached = np.isfinite(dn[node]).all(1)
    dv = np.full(n, np.inf)                      # each point: its nearest panel's distance
    np.minimum.at(dv, F.ravel(), dn[node].ravel())
    dc = dv[F]
    keep = reached & (dc < D).all(1)
    gone = ~reached | (dc >= D).all(1)
    # a patch left out (or cut) smaller than a target edge squared stays whole
    out = ~keep
    both = two & out[f0] & out[np.maximum(f1, 0)]
    comp = _components(m, f0[both], f1[both])
    area = np.bincount(comp, weights=np.where(out, A, 0.0), minlength=m)
    small = out & (area[comp] < edge * edge)
    keep |= small
    gone &= ~small
    split = ~keep & ~gone
    if not cut:
        return Cut(V, F, np.arange(m), int(gone.sum()), gone)
    # split each cut face along the line where the reach ends (kept side: distance under D). A
    # point within a quarter of its own edge length of the line is on it: the line goes through
    # the point itself, so no new point lies a hair off an old one (no needle faces)
    le = _local_edge(V, T)
    side = np.where(dv < D - 0.25 * le, -1, np.where(dv > D + 0.25 * le, 1, 0))
    newP, newF, newS = [], [F[keep]], [np.flatnonzero(keep)]
    pid: dict = {}

    def point(a, b):
        k = (min(a, b), max(a, b))
        if k not in pid:
            t = (D - dv[a]) / (dv[b] - dv[a])
            pid[k] = n + len(newP)
            newP.append(V[a] + t * (V[b] - V[a]))
        return pid[k]
    for f, tri in zip(np.flatnonzero(split).tolist(), F[split].tolist()):
        sd = [int(side[v]) for v in tri]
        if 1 not in sd:                           # (nothing past the line after all)
            newF.append(np.array([tri]))
            newS.append(np.array([f]))
            continue
        if -1 not in sd:
            continue
        poly = []                                 # the face clipped to the kept side
        for k in range(3):
            a, b = tri[k], tri[(k + 1) % 3]
            if sd[k] <= 0:
                poly.append(a)
            if sd[k] * sd[(k + 1) % 3] == -1:
                poly.append(point(a, b))
        if len(poly) >= 3:
            newF.append(np.array([[poly[0], poly[j], poly[j + 1]] for j in range(1, len(poly) - 1)]))
            newS.append(np.full(len(poly) - 2, f))
    Vn = np.concatenate([V, np.array(newP).reshape(-1, 3)])
    Fn = np.concatenate(newF).astype(np.int64)
    src = np.concatenate(newS).astype(np.int64)
    Vc, Fc = _compact(Vn, Fn)
    return Cut(Vc, Fc, src, int(gone.sum()), gone)


def place_words(lo, hi, mlo, mhi) -> str:
    """Where a piece (box lo-hi) sits on the model (box mlo-mhi), in plain words: 'the body'
    for one that spans most of it, else 'front left', 'roof', 'back right, low'... The model
    faces the negative end of its longer flat axis (Forge's front, -Y); left is the model's own."""
    lo, hi, mlo, mhi = (np.asarray(x, np.float64) for x in (lo, hi, mlo, mhi))
    ext = np.maximum(mhi - mlo, 1e-300)
    ax = 1 if ext[1] >= ext[0] else 0
    sx = 1 - ax
    if (hi - lo)[ax] >= 0.6 * ext[ax] and (hi - lo)[sx] >= 0.6 * ext[sx]:
        return "the body"
    rel = (0.5 * (lo + hi) - mlo) / ext
    words = []
    t = rel[ax]
    if t < 1.0 / 3.0:
        words.append("front")
    elif t > 2.0 / 3.0:
        words.append("back")
    s = rel[sx]
    if s < 1.0 / 3.0 or s > 2.0 / 3.0:
        # facing -Y the model's left is +X; facing -X it is -Y
        words.append("left" if (s > 2.0 / 3.0) == (ax == 1) else "right")
    h = rel[2]
    text = " ".join(words)
    if h > 2.0 / 3.0:
        return f"{text}, top" if text else "roof"
    if h < 1.0 / 3.0:
        return f"{text}, low" if text else "underside"
    return text or "middle"


class Piece:
    """One loose shell of the model: its source faces, its points and faces (model unit frame,
    compact), which faces are seen, the per-face edge scale, and what the ladder did."""

    def __init__(self, src: int, faces, V, F):
        self.src = src
        self.faces = np.asarray(faces, np.int64)      # ids into its source's faces
        self.V = V
        self.F = F
        self.seen = np.ones(len(F), bool)
        self.scale = None
        self.where = ""
        self.removed = 0
        self.joined = 0                               # split-seam points joined into it
        self.fr = Frame(V)
        self.seeded = None
        self.r1 = {}
        self.out = None
        self.dense = len(F)


def _dense_edge_of(p: Piece) -> float:
    """Piece p's dense edge in model units (the edge at which its share is its own count)."""
    return dense_edge(p.fr.to(p.V), p.F, p.scale) * p.fr.s


def _compact(V, F):
    used, inv = np.unique(F, return_inverse=True)
    return V[used], inv.reshape(-1, 3).astype(np.int64)


class Model:
    """What the hard-surface branch did with a whole model: pieces, chips, removed faces, the
    solved edge, the kept results per source (world units) and the rows."""

    def __init__(self):
        self.frame = None
        self.pieces: list = []
        self.chips = 0
        self.chip_tris = 0
        self.merged = 0
        self.removed = 0
        self.inside = 0          # pieces never seen at all
        self.gets_in = False
        self.edge = 0.0          # world units
        self.budget = 0
        self.results: list = []  # per source: Result in world units (or None: nothing left)
        self.tris = 0
        self.dense = 0           # triangles of the pieces as they came (after chips and unseen)
        self.gates: dict = {}
        self.times: dict = {}
        self.solve: list = []    # (edge, measured total)

    def rows(self) -> list:
        """(level, text) rows, each at most 44 characters; level 'ok', 'warn' or 'bad'."""
        out = []
        kept = [p for p in self.pieces if p.out is not None]
        r1 = sum(1 for p in kept if p.out.rung == "R1")
        r0 = sum(1 for p in kept if p.out.rung == "R0")
        if kept and r1 == len(kept):
            out.append(("ok", "Hard surface: rebuilt along panel lines"))
        elif kept and r0 == len(kept):
            out.append(("ok", "Hard surface: already light, kept as it is"))
        else:
            lvl = "ok" if kept and r1 + r0 == len(kept) else "warn"
            text = f"Hard surface: {r1:,} of {len(kept):,} pieces rebuilt"
            if r0:
                text = f"Hard surface: {r1:,} rebuilt, {r0:,} already light"
                text = text if len(text) <= 44 else f"Hard surface: {r1:,} rebuilt, {r0:,} light"
            out.append((lvl, _fit(text)))
        chips = f" ({self.chips:,} tiny chips dropped)" if self.chips else ""
        out.append(("", _fit(f"Pieces: {len(self.pieces):,}{chips}")))
        if self.merged:
            out.append(("", _fit(f"Split seams joined: {self.merged:,} points")))
        if self.gets_in:
            out.append(("", "Never seen from outside: kept, coarser"))
        elif self.removed:
            out.append(("", _fit(f"Never seen from outside: {self.removed:,} removed")))
        else:
            out.append(("", "Never seen from outside: none"))
        out.append(("", "Both sides kept (no mirror)"))
        g = self.gates
        if g.get("under8", 0):
            out.append(("bad", _fit(f"Slivers: {g['under8']} corners under 8 degrees")))
        else:
            out.append(("ok", "Slivers: none under 8 degrees"))
        px = g.get("outline_px")
        if px is not None:
            if px <= OUTLINE_PX:
                out.append(("ok", "Outline: within 1 pixel from 8 views"))
            else:
                out.append(("bad", _fit(f"Outline: {px:.1f} pixels off from 8 views")))
        within = 0 < self.dense <= self.budget and self.tris <= self.budget
        lvl = "ok" if within or abs(self.tris / max(self.budget, 1) - 1.0) <= BUDGET_TOL else "warn"
        out.append((lvl, _fit(f"Triangles: {self.tris:,} of {self.budget:,}")))
        if within:
            out.append(("", "  (under the budget as it came)"))
        if lvl == "warn" and self.tris > self.budget:
            if any(p.out is not None and p.out.result is None for p in self.pieces):
                out.append(("", "  (pieces kept as they were count in full)"))
            else:
                out.append(("", "  (its curves need more: raise Triangles)"))
        for p in self.pieces:
            if p.out is None or p.out.rung in ("R0", "R1"):
                continue
            lv = "warn" if p.out.rung == "R2" else "bad"
            for i, row in enumerate(p.out.rows(p.where)):
                out.append((lv if i == 0 else "", row))
            if p.out.result is None:         # what was still done to the piece kept as it was
                done = [w for w, k in (("seams joined", p.joined), ("unseen faces removed", p.removed)) if k]
                out.append(("", _fit(f"  (done: {', '.join(done)})" if done else "  (nothing changed on it)")))
        return out


def _assemble(parts: list):
    """One Result of several (each in the same units): points, faces, regions, quads and sharp
    edges offset."""
    V, T, reg, flat, ch, qd, sh, mat, pl = [], [], [], [], [], [], [], [], []
    nv = nf = nr = 0
    for r in parts:
        V.append(r.V)
        T.append(r.tris + nv)
        reg.append(r.region + nr)
        flat.append(r.flat)
        ch.append(r.chain + nv)
        qd.append(r.quads + nf)
        sh.append(r.sharp + nv)
        mat.append(getattr(r, "material", np.zeros(len(r.tris), np.int64)))
        pl.append(getattr(r, "plain", None) if getattr(r, "plain", None) is not None else np.zeros(len(r.tris), bool))
        nv += len(r.V)
        nf += len(r.tris)
        nr += len(r.flat)
    out = Result(np.concatenate(V) if V else np.zeros((0, 3)), np.concatenate(T) if T else np.zeros((0, 3)),
                 np.concatenate(reg) if reg else np.zeros(0), np.concatenate(flat) if flat else np.zeros(0, bool),
                 np.concatenate(ch) if ch else np.zeros((0, 2)), None)
    out.quads = np.concatenate(qd).reshape(-1, 2) if qd else np.zeros((0, 2), np.int64)
    out.sharp = np.concatenate(sh).reshape(-1, 2) if sh else np.zeros((0, 2), np.int64)
    out.material = np.concatenate(mat) if mat else np.zeros(0, np.int64)
    out.plain = np.concatenate(pl) if pl else np.zeros(0, bool)
    return out


def _open_edges(F, n: int) -> np.ndarray:
    T = Topo(F, n)
    return np.sort(T.E[T.count == 1], axis=1)


def _as_kept(p: Piece) -> Result:
    """A piece every rung refused, as it was: its source faces with no new sharp edge, seam or
    custom normal on them (`plain`: written with the mesh's own normals). What was still done to
    it (split seams joined, faces never seen removed) its rows say."""
    res = Result(p.V, p.F, np.zeros(len(p.F), np.int64), np.zeros(1, bool), _open_edges(p.F, len(p.V)), None)
    res.sharp = np.zeros((0, 2), np.int64)
    res.quads = np.zeros((0, 2), np.int64)
    res.plain = np.ones(len(p.F), bool)
    return res


def _materials(p: Piece, res: Result, mats) -> np.ndarray:
    """Each new face takes the material of the source face nearest to its centre."""
    if mats is None:
        return np.zeros(len(res.tris), np.int64)
    pm = np.asarray(mats, np.int64)[p.faces]
    if not len(pm) or (pm == pm[0]).all():
        return np.full(len(res.tris), pm[0] if len(pm) else 0, np.int64)
    from mathutils import Vector
    tree = _tree(p.V, p.F)
    out = np.empty(len(res.tris), np.int64)
    for i, c in enumerate(res.V[res.tris].mean(1).tolist()):
        h = tree.find_nearest(Vector(c))
        out[i] = pm[h[2]] if h[2] is not None else pm[0]
    return out


def model_steps(sources, budget: int, *, gets_in: bool = False):
    """Generator: the hard-surface branch for a whole model. `sources` is a list of (world
    points, triangles, material per triangle or None), one per mesh; `budget` the triangles for
    all of them together; `gets_in` keeps the faces never seen from outside (with a coarser
    edge) instead of removing them. Yields progress text, often (the work runs on a thread of
    its own); returns a Model. Nothing is changed in Blender. Closing it stops the work."""
    return (yield from _threaded(_model_work, sources, budget, gets_in=gets_in))


def _model_work(sources, budget: int, *, gets_in: bool = False, say=lambda _t: None):
    """model_steps' work; `say` passes progress text on."""
    M = Model()
    M.budget = int(budget)
    M.gets_in = bool(gets_in)
    t0 = time.time()
    srcs = [(np.asarray(co, np.float64), np.asarray(tr, np.int64).reshape(-1, 3), mt) for co, tr, mt in sources]
    allco = np.concatenate([s[0] for s in srcs]) if srcs else np.zeros((0, 3))
    if not len(allco):
        return M
    fr = Frame(allco)
    M.frame = fr
    say("Hard surface: finding the pieces")
    # 1. pieces: split seams joined, loose shells, tiny chips dropped
    raw = []
    for si, (co, tr, _mt) in enumerate(srcs):
        V = fr.to(co)
        rep, keep, merged = weld_seams(V, tr)
        M.merged += merged
        fid = np.flatnonzero(keep)
        G = rep[tr[keep]]
        lab = shells(G, len(V))
        # the points joined into each shell (its rows say so when the shell is kept as it was)
        lab_pt = np.full(len(V), -1, np.int64)
        lab_pt[G.ravel()] = np.repeat(lab, 3)
        moved = np.flatnonzero(rep != np.arange(len(V)))
        joined = dict(zip(*(x.tolist() for x in np.unique(lab_pt[rep[moved]], return_counts=True))))
        o = np.lexsort((fid, lab))
        lab_s, fid_s, G_s = lab[o], fid[o], G[o]
        cut = np.flatnonzero(np.diff(lab_s)) + 1
        for a, b in zip(np.concatenate([[0], cut]).tolist(), np.concatenate([cut, [len(lab_s)]]).tolist()):
            if b > a:
                Vp, Fp = _compact(V, G_s[a:b])
                raw.append(Piece(si, fid_s[a:b], Vp, Fp))
                raw[-1].joined = int(joined.get(int(lab_s[a]), 0))
    areas = np.array([_cross_area(p.V, p.F)[1].sum() for p in raw])
    total_area = float(areas.sum()) or 1.0
    pieces = []
    for p, a in zip(raw, areas.tolist()):
        size = float((p.V.max(0) - p.V.min(0)).max())
        if size < CHIP_PX / PIXELS and a < CHIP_AREA * total_area:
            M.chips += 1
            M.chip_tris += len(p.F)
            continue
        pieces.append(p)
    # the order a piece is worked in: biggest first, ties by source and first face
    pieces.sort(key=lambda p: (-len(p.F), p.src, int(p.faces[0])))
    M.times["pieces"] = time.time() - t0
    # 2. seen from outside
    t1 = time.time()
    L0 = math.sqrt(total_area / (EQ_TRI * max(M.budget, 1)))
    say("Hard surface: looking from every side")
    offs = np.cumsum([0] + [len(p.V) for p in pieces])
    Vall = np.concatenate([p.V for p in pieces]) if pieces else np.zeros((0, 3))
    Fall = np.concatenate([p.F + o for p, o in zip(pieces, offs[:-1].tolist())]) if pieces else np.zeros((0, 3), np.int64)
    seen = seen_faces(Vall, Fall, L0)
    fo = np.cumsum([0] + [len(p.F) for p in pieces])
    kept = []
    for i, p in enumerate(pieces):
        sp = seen[fo[i]:fo[i + 1]]
        if not sp.any() and not gets_in:
            M.inside += 1
            M.removed += len(p.F)
            continue
        c = cut_unseen(p.V, p.F, sp, L0, cut=not gets_in)
        if gets_in:
            p.seen = ~c.unseen
            p.scale = np.where(c.unseen, UNSEEN_SCALE, 1.0) if c.unseen.any() else None
            kept.append(p)
            continue
        if c.removed or len(c.F) != len(p.F):
            p.removed = c.removed
            M.removed += p.removed
            p.faces = p.faces[c.src]
            p.V, p.F = c.V, c.F
            p.fr = Frame(p.V)
        p.seen = np.ones(len(p.F), bool)
        kept.append(p)
    pieces = kept
    mlo, mhi = Vall.min(0), Vall.max(0)
    for p in pieces:
        p.where = place_words(p.V.min(0), p.V.max(0), mlo, mhi)
    M.pieces = pieces
    M.times["seen"] = time.time() - t1
    # 3. one target edge for the whole model, solved from the budget on R1's own counts
    t2 = time.time()
    area = sum(float((_cross_area(p.V, p.F)[1] / (1.0 if p.scale is None else p.scale ** 2)).sum()) for p in pieces)
    L = L_even = math.sqrt(area / (EQ_TRI * max(M.budget, 1)))
    M.dense = sum(len(p.F) for p in pieces)
    if M.dense <= M.budget and pieces:
        # within the budget as it came: every piece is tried as it is, none rebuilt finer
        L = min(_dense_edge_of(p) for p in pieces)
        M.solve.append((L * fr.s, M.dense))
    pts = []
    for k in range(0 if M.dense <= M.budget else SOLVE_TRIES):
        n = 0
        for j, p in enumerate(pieces):
            say(f"Hard surface: sizing ({k + 1}), piece {j + 1} of {len(pieces)}")
            n += _r1_count(p, L)
        n = max(n, 1)
        pts.append((abs(math.log(n / M.budget)), -L, n))
        M.solve.append((L * fr.s, n))
        if abs(n / M.budget - 1.0) <= SOLVE_TOL:
            break
        if n < M.budget and all(_light(p, L) for p in pieces):
            break                    # every piece is as light as it comes: a finer edge adds nothing
        if len(pts) >= 2 and pts[-1][2] == pts[-2][2]:
            break                    # the count no longer follows the edge
        if len(pts) >= 2 and pts[-1][1] != pts[-2][1]:
            kk = (math.log(pts[-1][2]) - math.log(pts[-2][2])) / (math.log(-pts[-1][1]) - math.log(-pts[-2][1]))
            kk = min(-0.5, max(-4.0, kk))
        else:
            kk = -2.0
        L_next = min(L * math.exp(math.log(M.budget / n) / kk), SOLVE_MAX * L_even)
        if L_next == L:
            break
        L = L_next
    if pts:
        L = -min(pts)[1]             # the closest total; on a tie the longer edge (fewer triangles)
    M.edge = L * fr.s
    M.times["solve"] = time.time() - t2
    # 4. the ladder, piece by piece
    t3 = time.time()
    for j, p in enumerate(pieces):
        say(f"Hard surface: piece {j + 1} of {len(pieces)}")
        p.out = rebuild(p.V, p.F, L, size=1.0, seen=p.seen, scale=p.scale, first=p.r1.get(L),
                        seeded=p.seeded[:3] if p.seeded else None)
        for q in p.r1:
            p.r1[q] = None                   # (the cached rebuilds are no longer needed)
    M.times["ladder"] = time.time() - t3
    # 5. the whole model: results per source, whole-model gates
    t4 = time.time()
    say("Hard surface: checking the whole model")
    per = [[] for _ in srcs]
    for p in pieces:
        res = p.out.result if p.out.result is not None else _as_kept(p)
        res.material = _materials(p, res, srcs[p.src][2])
        per[p.src].append(res)
    M.results = []
    for parts in per:
        if not parts:
            M.results.append(None)
            continue
        r = _assemble(parts)
        r.V = fr.back(r.V)
        M.results.append(r)
    M.tris = sum(len(r.tris) for r in M.results if r is not None)
    under8 = 0
    for p in pieces:              # every thin corner kept, whatever the rung (R3 and as it was too)
        g = p.out.tried[-1][1] if p.out.tried and p.out.result is not None else None
        if g is not None and "under8" in g:
            under8 += int(g["under8"])
        else:
            r = p.out.result
            V_, F_ = (p.V, p.F) if r is None else (r.V, r.tris)
            under8 += int((np.round(corner_angles(V_, F_), 3) < SLIVER_DEG).sum())
    M.gates["under8"] = under8
    newV = [fr.to(r.V) for r in M.results if r is not None]
    newF = [r.tris for r in M.results if r is not None]
    no = np.cumsum([0] + [len(v) for v in newV])
    if newV:
        Vn = np.concatenate(newV)
        Fn = np.concatenate([f + o for f, o in zip(newF, no[:-1].tolist())])
        so = np.cumsum([0] + [len(s[0]) for s in srcs])
        Vs = np.concatenate([fr.to(s[0]) for s in srcs])
        Fs = np.concatenate([s[1] + o for s, o in zip(srcs, so[:-1].tolist())])
        o = outline_error(Vs, Fs, Vn, Fn, 1.0)
        M.gates["outline_px"], M.gates["outline_max_px"] = o["p99"], o["max"]
    M.times["whole"] = time.time() - t4
    M.times["total"] = time.time() - t0
    return M


def _light(p: Piece, L: float) -> bool:
    """Whether piece p has no more triangles than its share at model edge L."""
    return is_light(p.fr.to(p.V), p.F, L / p.fr.s, p.scale)


def _r1_count(p: Piece, L: float) -> int:
    """R1's triangles for piece p at model edge L (cached; a rebuild that breaks counts its
    share). A piece already lighter than its share counts its own triangles and is not rebuilt
    (the ladder tries it as it is first). The piece is seeded once, again only when the edge has
    come down so far that the seed is under half of SEED times the share."""
    if L in p.r1:
        r = p.r1[L]
        return len(r.tris) if isinstance(r, Result) else int(p.r1.get(("n", L), 0))
    if _light(p, L):
        return len(p.F)
    V = p.fr.to(p.V)
    Lp = L / p.fr.s
    px = 0.5 / p.fr.s / PIXELS
    if p.seeded is None or len(p.seeded[1]) < 0.5 * SEED * share(V, p.F, Lp, p.scale) <= len(p.F):
        Vs, Fs, scs = seed(V, p.F, Lp, p.scale)
        p.seeded = (Vs, Fs, scs, Lp)
    Vs, Fs, scs, _ = p.seeded
    try:
        res = r1(Vs, Fs, Lp, scs, px)
        p.r1[L] = res
        return min(len(res.tris), len(p.F))      # (an already-light piece is kept: R0)
    except Exception as exc:          # counted by its share; the ladder says why
        p.r1[L] = exc
        n = min(share(Vs, Fs, Lp, scs), len(p.F))
        p.r1[("n", L)] = n
        return n


def rebuild_model(sources, budget: int, *, gets_in: bool = False) -> Model:
    """model_steps run to the end."""
    gen = model_steps(sources, budget, gets_in=gets_in)
    while True:
        try:
            next(gen)
        except StopIteration as stop:
            return stop.value
