"""The limb guard: a veto on every region Forge cuts off, keeps as a row of its own, paints with
fewer quads, makes rigid, rigs as a chain of its own or names as a part. A cut never takes a
leg, never goes right through the body, and a part is never the body itself.

What the guard knows about the body, all measured on the mesh (Z up):
  - Terminals, where the body's limbs end:
      * ground contacts: the surface within 3% of the body's height above its lowest point.
        The pieces of that band joined by the mesh's edges, and pieces closer to each other
        than 2% of the height, are one contact (feet, hooves, a snake's coil, tentacle tips).
        Distances, not a grid: the count is the same whichever way the body faces. Every
        contact bigger than a crumb counts (CRUMB below: what the finest export cannot show),
        so a leg that ends in a point still stands on it; and a piece at least half the size
        of the biggest one always counts, so needle-thin feet are all contacts, and there is
        always at least one;
      * hand tips and the top of the head, but only the markers the rig context's joint check
        has verified (passed in as `verified`). Nothing here guesses them from a skeleton: a
        hand guessed at a sword's tip would make the sword a limb. Until that check exists
        (WP9) no caller passes any, so the arms and the head are protected only by the size
        cap (a cut takes at most 15% of the body) and by the rule that a cut leaves the body
        in one piece. A cut that takes a sword with the hand round its grip and part of the
        forearm is the ring verdict's to refuse (rings.py, U4: the ring lies across the
        forearm, not at a root) and the ledger's not to propose (U6: cut candidates come from
        the mirror's islands, not from growing while thin);
      * the director's marks (`marks`).
  - The trunk seed: the body's thickest point, the vertex of greatest depth in a fixed sample of
    2000 points of its main shell (the shell with the most surface). Not a fixed box around the
    middle: that only fitted two legs. Depth is the shortest of five inward rays leaning up to
    45 degrees off the normal (parts.thickness's shape diameter is the median of a narrower
    cone): the rim of a thin wing, where rays run inside the sheet, and the fold where a tail
    leaves the rump, where the normal runs slantwise through the hips, never pass for the trunk.
    A piece lying flat on the trunk (a sash, hair down the back) is as deep as the trunk under
    it, so the seed may lie on it: it is still a point of the trunk for the search below, and
    a region is called the body itself only when it is also bigger than a part can be.
  - Whether the body stands: 1 to 6 contacts, and not all of them under the trunk. A contact
    lies under the trunk when it comes within one trunk depth (the depth at the seed) of the
    trunk's middle there: a body lying on its back or its belly, or sitting, rests on its
    trunk, and its limbs then reach no ground.

What each kind of action is refused for (check()), from what the action can do to a limb:
  kind     what Forge does with the region   holds a      parts a terminal   leaves the body   too big
                                             terminal     from the trunk     in two pieces
  'cut'    takes it off the body             refused      refused            refused           > 15%
  'paint'  gives it fewer quads              refused      refused            refused           > 15%
  'rigid'  skins it to one stiff bone        refused      refused            refused           > 15%
  'part'   names it a part of its own        refused      refused            -                 -
  'chain'  rigs it with bones of its own     -            refused            -                 -
  'row'    keeps it as it is (protects it)   -            -                  -                 -
  - The body itself, for every kind: the region holds the trunk seed and covers more than one
    part can (15% of the body's surface): the trunk, not something on it.
  - Holds a terminal: the region holds a terminal grown over the surface by its own radius
    (half the limb's thickness there): it reaches the ground, or holds the end of a limb.
  - Parts a terminal from the trunk: taking the region away leaves a terminal outside it no
    longer joined to the trunk (a band round the thigh, a skirt fused round both legs). The
    search starts at the trunk seed, or, when the region holds the seed, at the deepest sampled
    point outside it. A terminal on a shell of its own (a leg made as a piece of its own) is
    searched for from its shell's point nearest the trunk, the end where the leg joins the
    body: a region holding that point but not the foot takes the leg off its foot.
  - Leaves the body in two pieces: taking the region away leaves more than a crumb of a shell
    it touches in a piece of its own, away from the rest of that shell (a sash or a band
    across the chest, a cut through the neck, a tail cut short of a spike on its ring). A part
    joins the body only at its root, so nothing lies beyond it but more of itself. This rule
    needs no terminal: it holds above the trunk seed as well as below it, where the search
    from the seed cannot see a band.
  - Too big: a cut, a lighter paint or a stiff bone takes one part, at most 15% of the body's
    surface. A row, a chain or a part may be as big as it is (a cape, a skirt, a snake's coil)
    unless it is the body itself.
  - 'cut' only: a body that does not stand (more than 6 contacts, or resting on its trunk)
    allows no cut above 5% of the body: without feet to hold on to, the guard cannot tell a
    limb from a part.
Why rows and chains are spared: keeping a region as it is takes nothing away, so a refused row
would only mean more change (the mirror would then change the region); a refused row means the
body itself, and the caller keeps it as it is all the same. A tentacle or a coil the body
stands on is still rigged as a chain; only a chain that is the body, or that runs across a leg,
is refused. A refused 'part' is listed under 'looked like a part but is not one' and stays with
the body: the mirror may run over it only where the mirror leaves it as it is (a leg found as a
part), so the refusal never adds change.

What the ground alone cannot tell (until verified foot markers or the director's marks exist):
  - a leg lifted off the ground holds no contact: a cut taking it is not refused here (a body
    standing on one leg, a leg raised for a kick), unless it is too big or splits the body;
  - a body on a base stands on the base: its legs above it hold no contact either;
  - a tail resting on the ground is a contact: it is never cut (kept, which is safe).

The shares are of the whole surface, every shell included. Every threshold is a ratio of a
measured size (the body's height, its surface, a limb's own thickness), and every ray is set
out in a frame that turns with the body, so the verdicts are the same at x0.01 and x100, moved,
and turned about the vertical. Measured radii and depths are compared in steps of 0.1% of the
height, so rounding in the ray casts decides nothing. Ties go to the lowest vertex index and no
set or dict order decides a result. Measuring is lazy: the ground contacts need no ray; the
trunk seed, whether the body stands and the terminals' radii (a BVH of the whole body) are
measured on the first check that needs them.
"""

from __future__ import annotations

import copy

import numpy as np

GROUND_BAND = 0.03       # a vertex touches the ground within this share of the height
GROUND_GAP = 0.02        # ground pieces closer than this share of the height are one contact
CRUMB = 4.0 / 15000      # a crumb: less of the surface than four quads of the finest export
                         # (Unreal 30k triangles: 15000 quads), (2 e_ref)^2 - the remesh cannot
                         # show it. Smaller ground pieces are no contact (unless the biggest is as
                         # small); smaller pieces a region leaves loose do not count as cut off
MAX_GROUND = 6           # more contacts than this: too many to tell the feet from what else
                         # rests on the ground (a spider's eight legs): the body does not stand
ON_TRUNK = 1.0           # a contact within this many trunk depths of the trunk's middle at the
                         # seed lies under the trunk: the body rests on it (lying, sitting)
SEED_SAMPLE = 2000       # the trunk seed is the deepest of this many points of the main shell
SEED_TILT = 1.0          # the seed's rays lean this far off the inward normal (tan: 45 degrees)
RADIUS_TILT = 0.45       # a limb's radius: the shape diameter's narrower cone (parts.thickness)
DEPTH_STEP = 0.001       # depths and radii are compared in steps of this share of the height
RADIUS_SAMPLE = 200      # a terminal's radius is measured on at most this many of its points
BAND_RINGS = 2           # the ring round a region is checked for one piece within this many rings
ONE_PART = 0.15          # one part: a cut, a lighter paint or a stiff bone takes at most this
                         # share; a region holding the trunk seed and bigger is the body itself
NOT_STANDING_CUT = 0.05  # a body that does not stand: no cut above this share of the body

# kind: (refused when it holds a terminal, refused when it parts a terminal from the trunk,
#        refused when it leaves the body in two pieces,
#        its allowance: None = as big as it is, unless it is the body itself)
RULES = {
    "cut": (True, True, True, ONE_PART),
    "paint": (True, True, True, ONE_PART),
    "rigid": (True, True, True, ONE_PART),
    "part": (True, True, False, None),
    "chain": (False, True, False, None),
    "row": (False, False, False, None),
}
ALLOWANCE = {k: v[3] for k, v in RULES.items()}
KINDS = tuple(RULES)

# a refusal in plain words: the Step 4 panel lists refused regions under "looked like a part but
# is not one (stays with the body)"
WHY_GROUND = "it reaches the ground: a leg or what the body stands on"
WHY_MARK = "it holds a point marked as the end of a limb"
WHY_LIMB_END = "it holds the end of a limb ({})"
WHY_BODY = "it is the body itself (it holds its thickest part)"
WHY_CUT_OFF = "it would cut a leg off the body"
WHY_ACROSS = "it lies across a leg: a foot would be cut off from the body"
WHY_SPLIT = "cutting it off would leave {:.1%} of the body loose"
WHY_BAND = "{:.1%} of the body hangs on it: a part has nothing beyond it"
WHY_SHARE = "it covers {:.0%} of the body, more than one part can ({:.0%})"
WHY_LYING = "the body does not stand on the ground: no cut over {:.0%} of it (this is {:.0%})"


def _components(n: int, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    from .appendages import _components as comp
    return comp(n, a, b)


def _mask(region, n: int) -> np.ndarray:
    """A region as a boolean mask over the n vertices (a mask or vertex indices)."""
    r = np.asarray(region)
    if r.dtype == bool:
        if len(r) != n:
            raise ValueError(f"region mask has {len(r)} entries for {n} vertices")
        return r.copy()
    m = np.zeros(n, bool)
    if r.size:
        m[r.astype(np.int64).ravel()] = True
    return m


def vertex_area(arr) -> np.ndarray:
    """Each vertex's share of the surface: an equal part of every face around it."""
    from .sections import tris
    T, poly = tris(arr, with_poly=True)
    out = np.zeros(arr.n)
    if not len(T):
        return out
    co = arr.co
    ta = 0.5 * np.linalg.norm(np.cross(co[T[:, 1]] - co[T[:, 0]], co[T[:, 2]] - co[T[:, 0]]), axis=1)
    fa = np.bincount(poly, weights=ta, minlength=len(arr.lt))
    return np.bincount(arr.lv, weights=np.repeat(fa / np.maximum(arr.lt, 1), arr.lt), minlength=arr.n)


def _rays(arr, tree, idx: np.ndarray, limit: float, centre, tilt: float) -> tuple:
    """Five inward rays from each vertex: along the inward normal and leaning `tilt` off it four
    ways. Returns (distances: one row of 5 per vertex, inf where a ray leaves the body;
    ok: the vertex has a normal). The four leaning rays are set out from the vertical (across
    the slope), and on a surface facing up or down (a back, a belly, a sole) from the line to
    `centre`, the body's middle: they turn with the body, so what they measure does not depend
    on which way it faces (parts.thickness sets them out from world X there)."""
    from mathutils import Vector
    idx = np.asarray(idx, np.int64)
    d = np.full((len(idx), 5), np.inf)
    n = -arr.nrm[idx] if len(idx) else np.zeros((0, 3))
    ln = np.linalg.norm(n, axis=1)
    ok = ln > 1e-9
    if tree is None or not len(idx):
        return d, ok
    n[ok] /= ln[ok, None]
    span = max(float(np.ptp(arr.co[:, 2])), 1e-12)     # the height: the same whichever way it faces
    ref = np.tile([0.0, 0.0, 1.0], (len(idx), 1))
    flat = np.abs(n[:, 2]) >= 0.9
    if flat.any():
        c = arr.co.mean(axis=0) if centre is None else np.asarray(centre, float)
        rad = arr.co[idx[flat]] - c
        rad[:, 2] = 0.0
        lr = np.linalg.norm(rad, axis=1)
        far = lr > 1e-9 * span
        rad[far] /= lr[far, None]
        rad[~far] = [1.0, 0.0, 0.0]                 # (a vertex right above the middle)
        ref[flat] = rad
    a = np.cross(n, ref)
    a /= np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-12)
    b = np.cross(n, a)
    dirs = np.stack([n, n + tilt * a, n - tilt * a, n + tilt * b, n - tilt * b], axis=1)
    dirs /= np.maximum(np.linalg.norm(dirs, axis=2, keepdims=True), 1e-12)
    orig = arr.co[idx] + n * (1e-5 * span)
    ray = tree.ray_cast
    for j in np.nonzero(ok)[0]:
        o = Vector(orig[j])
        for r in range(5):
            h = ray(o, Vector(dirs[j, r]), limit)
            if h[0] is not None:
                d[j, r] = h[3]
    return d, ok


def _depth(arr, tree, idx: np.ndarray, limit: float, centre=None, tilt: float = SEED_TILT) -> np.ndarray:
    """How deep the body is under each vertex: the SHORTEST of 5 inward rays (_rays), along the
    inward normal and leaning `tilt` off it four ways (parts.thickness takes the median of a
    narrower cone: the shape diameter). At the rim of a thin sheet (a wing's edge) some rays
    run inside the sheet and travel far, and in the fold where a tail leaves the rump the
    normal runs slantwise through the hips; the shortest of a wide cone is the ball that fits
    under the vertex, so neither passes for the trunk. A ray that leaves the body (a crease, a
    normal turned outward) means no depth is known there: 0."""
    d, ok = _rays(arr, tree, idx, limit, centre, tilt)
    out = np.zeros(len(d))
    hit = ok & np.isfinite(d).all(axis=1)
    out[hit] = d[hit].min(axis=1)
    return out


def _diameter(arr, tree, idx: np.ndarray, limit: float, centre=None) -> np.ndarray:
    """The shape diameter at each vertex, as parts.thickness measures it (the median of a cone
    of 5 inward rays; a ray that meets nothing counts as `limit`), but with the cone set out
    in the frame that turns with the body (_rays)."""
    d, ok = _rays(arr, tree, idx, limit, centre, RADIUS_TILT)
    d = np.minimum(d, float(limit))
    out = np.full(len(d), float(limit))
    out[ok] = np.median(d[ok], axis=1)
    return out


def _stride(idx: np.ndarray, k: int) -> np.ndarray:
    """At most k of the indices, evenly spread (always the same ones)."""
    step = max(1, -(-len(idx) // k))
    return idx[::step]


def _kdtree(co: np.ndarray, idx: np.ndarray):
    from mathutils.kdtree import KDTree
    kd = KDTree(len(idx))
    for i, p in zip(idx.tolist(), co[idx].tolist()):
        kd.insert(p, i)
    kd.balance()
    return kd


def _within(co: np.ndarray, a: np.ndarray, tree_b, lo_b: np.ndarray, hi_b: np.ndarray, r: float) -> bool:
    """Is some point of the vertices `a` within r of the points in tree_b (their box lo_b..hi_b)?"""
    p = co[a]
    near = np.all((p >= lo_b - r) & (p <= hi_b + r), axis=1)
    for q in p[near].tolist():
        if tree_b.find(q)[2] <= r:
            return True
    return False


class Guard:
    """The guard's measurements of one body, made once and shared by every check: its height
    and ground, the ground contacts, the trunk seed and the terminals. `arr` is a
    parts.MeshArrays in the space the regions were found in (normally world space); `marks`
    the director's marks and `verified` the joint markers the rig context's joint check
    verified (see terminals()). Asking a guard never changes it: with_terminals() gives another
    guard sharing the same measurements."""

    def __init__(self, me=None, arr=None, marks=None, verified=None):
        from .parts import MeshArrays
        if arr is None:
            arr = MeshArrays(me)
        self.arr = arr
        n = self.n = arr.n
        self.area = vertex_area(arr)
        self.body_area = float(self.area.sum()) or 1e-12
        z = arr.co[:, 2] if n else np.zeros(1)
        self.ground = float(z.min())
        self.H = max(float(z.max() - z.min()), 1e-12)
        # the coordinates the KD-trees (single precision) are built on: from the body's middle,
        # so a body far from the origin gets the same nearest distances as one at it
        self._kco = arr.co - arr.co.mean(axis=0) if n else arr.co
        # measurements shared with every guard made from this one (with_terminals)
        self._cache: dict = {}
        self.clusters = self._ground_clusters()
        self._cores = [("ground", c) for c in self.clusters] + \
            [(str(k), self._vertices(w)) for k, w in _points(verified)] + \
            [("mark", self._vertices(w)) for _k, w in _points(marks)]
        self._terms = None
        self._joined = None
        self._anchors = None

    def with_terminals(self, terms) -> "Guard":
        """Another guard of the same body (its measurements shared) whose terminals are these
        ([(kind, vertex indices or a point)], as terminals() returns them) instead of the
        measured ones. This guard is left as it was. Whether the body stands stays measured."""
        g = copy.copy(self)
        g._cores = [(str(k), self._vertices(w)) for k, w in (terms or [])]
        g._terms = None
        g._joined = None
        g._anchors = None
        return g

    @property
    def seed(self) -> int:
        """The trunk seed (a vertex index; -1 for an empty mesh), measured on first use."""
        s = self.sample()
        return int(s[0]) if len(s) else -1

    @property
    def standing(self) -> bool:
        """Does the body stand on the ground: 1 to MAX_GROUND contacts, not all of them under
        the trunk (measured on first use: it needs the trunk seed)."""
        if "standing" not in self._cache:
            ok = 1 <= len(self.clusters) <= MAX_GROUND
            if ok and self.seed >= 0:
                ok = not all(self._under_trunk(c) for c in self.clusters)
            self._cache["standing"] = bool(ok)
        return self._cache["standing"]

    @property
    def terms(self) -> list:
        """[(kind, core vertices, grown vertices)]: kind 'ground', 'mark' or the verified
        marker's name ('hand_l', 'head_top'...); grown = the core grown by its own radius
        (measured on first use: it needs the body's BVH)."""
        if self._terms is None:
            self._terms = [(k, v, self._grown(v, self.radius(v))) for k, v in self._cores]
        return self._terms

    # ---- measurements -------------------------------------------------------------------
    def tree(self):
        """BVH of all the faces (built once, on first use)."""
        if "tree" not in self._cache:
            self._cache["tree"] = self.arr.local_tree(np.ones(self.n, bool))
        return self._cache["tree"]

    def centre(self) -> np.ndarray:
        """The body's middle: the area-weighted mean of its vertices (turns with the body)."""
        if "centre" not in self._cache:
            self._cache["centre"] = (self.area[:, None] * self.arr.co).sum(axis=0) / self.body_area
        return self._cache["centre"]

    def shells(self) -> np.ndarray:
        """Each vertex's shell (the lowest vertex index of the piece joined by edges)."""
        if "shells" not in self._cache:
            ev = self.arr.ev
            self._cache["shells"] = _components(self.n, ev[:, 0], ev[:, 1]) if self.n else \
                np.zeros(0, np.int64)
        return self._cache["shells"]

    def _main(self) -> np.ndarray:
        """The main shell (the most surface; ties: the lowest label), as a mask."""
        if "main" not in self._cache:
            if not self.n:
                self._cache["main"] = np.zeros(0, bool)
            else:
                shell = self.shells()
                labs, inv = np.unique(shell, return_inverse=True)
                big = labs[int(np.argmax(np.bincount(inv.ravel(), weights=self.area)))]
                self._cache["main"] = shell == big
        return self._cache["main"]

    def _ground_clusters(self) -> list:
        """The ground contacts: the band's pieces joined over the mesh's edges, then pieces
        closer than GROUND_GAP of the height joined (single linkage on true distances, so no
        grid and no axis decides: the same contacts whichever way the body faces). A crumb is
        no contact, unless the biggest piece is hardly bigger (feet that end in needle points):
        a piece holding half the biggest piece's surface always is one."""
        arr = self.arr
        if not self.n:
            return []
        band = arr.co[:, 2] < self.ground + GROUND_BAND * self.H
        co = self._kco
        idx = np.nonzero(band)[0]
        ev = arr.ev
        e = ev[band[ev[:, 0]] & band[ev[:, 1]]]
        local = np.full(self.n, -1, np.int64)
        local[idx] = np.arange(len(idx))
        lab = _components(len(idx), local[e[:, 0]], local[e[:, 1]])
        o = np.argsort(lab, kind="stable")
        roots, start = np.unique(lab[o], return_index=True)
        pieces = np.split(idx[o], start[1:])            # each piece sorted by vertex index
        P = len(pieces)
        lo = np.array([co[p].min(axis=0) for p in pieces])
        hi = np.array([co[p].max(axis=0) for p in pieces])
        r = GROUND_GAP * self.H
        parent = np.arange(P)

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        trees: dict = {}
        # sweep along x: only pieces whose boxes come within r can be within r
        ox = np.lexsort((np.arange(P), lo[:, 0]))
        lox = lo[ox, 0]
        for a_pos in range(P):
            i = int(ox[a_pos])
            end = int(np.searchsorted(lox, hi[i, 0] + r, side="right"))
            for j in ox[a_pos + 1:end].tolist():
                if np.any(lo[j] - r > hi[i]) or np.any(lo[i] - r > hi[j]):
                    continue
                ri, rj = find(i), find(j)
                if ri == rj:
                    continue
                small, big = (i, j) if (len(pieces[i]), i) < (len(pieces[j]), j) else (j, i)
                if big not in trees:
                    trees[big] = _kdtree(co, pieces[big])
                if _within(co, pieces[small], trees[big], lo[big], hi[big], r):
                    parent[max(ri, rj)] = min(ri, rj)
        groups: dict = {}
        for i in range(P):
            groups.setdefault(int(find(i)), []).append(pieces[i])
        cand = [np.sort(np.concatenate(groups[g])).astype(np.int64) for g in sorted(groups)]
        size = [float(self.area[v].sum()) for v in cand]
        least = min(CRUMB * self.body_area, 0.5 * max(size))
        out = [v for v, a in zip(cand, size) if a >= least]
        out.sort(key=lambda v: int(v[0]))
        return out

    def sample(self) -> np.ndarray:
        """The seed sample of the main shell, deepest first. Depths within DEPTH_STEP of the
        height of each other are equal (the lowest index first): rounding in the ray casts
        never decides which point is the seed, at any scale."""
        if "sample" not in self._cache:
            idx = np.nonzero(self._main())[0]
            if not len(idx):
                self._cache["sample"] = np.zeros(0, np.int64)
                self._cache["seed_depth"] = 0.0
            else:
                smp = _stride(idx, SEED_SAMPLE)
                d = _depth(self.arr, self.tree(), smp, 2.0 * self.H, self.centre())
                q = np.floor(d / (DEPTH_STEP * self.H) + 0.5).astype(np.int64)
                o = np.lexsort((smp, -q))
                self._cache["sample"] = smp[o]
                self._cache["seed_depth"] = float(q[o[0]]) * DEPTH_STEP * self.H
        return self._cache["sample"]

    def seed_depth(self) -> float:
        """How deep the trunk is at the seed (in steps of DEPTH_STEP of the height)."""
        self.sample()
        return self._cache["seed_depth"]

    def _trunk_mid(self):
        """The trunk's middle at the seed: half its depth in from the seed, along the inward
        normal (None for an empty mesh or no depth)."""
        s, d = self.seed, self.seed_depth()
        if s < 0 or d <= 0:
            return None
        nrm = -np.asarray(self.arr.nrm[s], float)
        ln = float(np.linalg.norm(nrm))
        return self.arr.co[s] + (nrm / ln if ln > 1e-12 else 0.0) * 0.5 * d

    def _under_trunk(self, contact: np.ndarray) -> bool:
        """Does this contact lie under the trunk: within ON_TRUNK trunk depths of the trunk's
        middle at the seed?"""
        mid = self._trunk_mid()
        if mid is None:
            return False
        far = float(np.min(np.linalg.norm(self.arr.co[contact] - mid, axis=1)))
        return far <= ON_TRUNK * self.seed_depth()

    def radius(self, verts) -> float:
        """Half the shape diameter around these vertices: the limb's own radius there (its
        rays turn with the body; compared in steps of DEPTH_STEP of the height)."""
        v = np.asarray(verts, np.int64)
        if not len(v):
            return 0.0
        t = _diameter(self.arr, self.tree(), _stride(v, RADIUS_SAMPLE), 2.0 * self.H, self.centre())
        step = DEPTH_STEP * self.H
        return float(np.floor(0.5 * float(np.median(t)) / step + 0.5)) * step

    def _grown(self, core: np.ndarray, r: float) -> np.ndarray:
        """The vertices within r of `core` over the surface: inside the ball of radius r around
        it and joined to it through that ball (a tail tip hanging near a foot is not the foot)."""
        co = self._kco
        out = np.zeros(self.n, bool)
        out[core] = True
        if r <= 0 or not len(core):
            return out
        lo, hi = co[core].min(axis=0) - r, co[core].max(axis=0) + r
        cand = np.nonzero(np.all((co >= lo) & (co <= hi), axis=1) & ~out)[0]
        if not len(cand):
            return out
        kd = _kdtree(co, core)
        near = np.fromiter((kd.find(p)[2] <= r for p in co[cand].tolist()), bool, len(cand))
        ball = out.copy()
        ball[cand[near]] = True
        ev = self.arr.ev
        e = ev[ball[ev[:, 0]] & ball[ev[:, 1]]]
        lab = _components(self.n, e[:, 0], e[:, 1])
        return ball & np.isin(lab, np.unique(lab[core]))

    def _vertices(self, where) -> np.ndarray:
        """Vertex indices, or the vertices nearest the given point(s)."""
        w = np.asarray(where)
        if w.dtype.kind == "f" and w.shape[-1:] == (3,):
            co = self.arr.co
            return np.unique([int(np.argmin(((co - p) ** 2).sum(axis=1))) for p in w.reshape(-1, 3)]).astype(np.int64)
        return np.unique(w.astype(np.int64).ravel())

    def _adjacency(self) -> tuple:
        """The vertex graph as (start of each vertex's neighbours, neighbours), built once."""
        if "adj" not in self._cache:
            ev = self.arr.ev
            a = np.concatenate([ev[:, 0], ev[:, 1]])
            b = np.concatenate([ev[:, 1], ev[:, 0]])
            o = np.lexsort((b, a))
            self._cache["adj"] = (np.searchsorted(a[o], np.arange(self.n + 1)), b[o])
        return self._cache["adj"]

    def _reached(self, seed: int, blocked: np.ndarray, which: list) -> list:
        """Which of the terminals (indices into self.terms) a search over the surface from
        `seed` reaches without stepping on `blocked`. Stops once all of them are reached."""
        if seed < 0 or blocked[seed]:
            return [False] * len(which)
        start, nb = self._adjacency()
        owner = np.full(self.n, -1, np.int64)
        for i in which:
            core = self.terms[i][1]
            owner[core[owner[core] < 0]] = i
        got = {i: False for i in which}
        left = len(which)
        seen = blocked.copy()
        seen[seed] = True
        front = np.array([seed], np.int64)
        while len(front) and left:
            for i in np.unique(owner[front]):
                if i >= 0 and not got[int(i)]:
                    got[int(i)] = True
                    left -= 1
            s, e = start[front], start[front + 1]
            cnt = e - s
            k = np.repeat(s - np.cumsum(cnt) + cnt, cnt) + np.arange(int(cnt.sum()))
            nxt = np.unique(nb[k])
            front = nxt[~seen[nxt]]
            seen[front] = True
        if left:                         # (a terminal whose points all belong to another one)
            reach = seen & ~blocked
            for i in which:
                got[i] = got[i] or bool(reach[self.terms[i][1]].any())
        return [got[i] for i in which]

    def _leaves_one_piece(self, R: np.ndarray) -> bool:
        """Taking R away leaves the rest of every shell it touches in one piece: the vertices
        just outside R are joined to each other within a narrow band round it. Every piece left
        over would hold some of those vertices, so then there is only one, and whatever was
        joined to the trunk still is. A quick, exact answer when True (a tail, a horn: one ring
        round them); False only means a full search must decide (the search for the terminals,
        the count of the pieces left: _cut_off)."""
        ev = self.arr.ev
        a_in, b_in = R[ev[:, 0]], R[ev[:, 1]]
        x = a_in != b_in
        outer = np.unique(np.where(a_in[x], ev[x, 1], ev[x, 0]))
        if not len(outer):
            return True                          # whole shells: nothing else loses a link
        band = np.zeros(self.n, bool)
        band[outer] = True
        for _ in range(BAND_RINGS):
            e = (band[ev[:, 0]] | band[ev[:, 1]]) & ~a_in & ~b_in
            band[ev[e].ravel()] = True
        idx = np.nonzero(band)[0]
        local = np.full(self.n, -1, np.int64)
        local[idx] = np.arange(len(idx))
        e = ev[band[ev[:, 0]] & band[ev[:, 1]]]
        lab = _components(len(idx), local[e[:, 0]], local[e[:, 1]])
        return len(np.unique(lab[local[outer]])) == 1

    def _cut_off(self, R: np.ndarray) -> float:
        """The share of the body's surface that taking R away leaves loose: every piece of a
        shell R touches, other than the biggest piece of that shell (the rest of it). 0 at
        once when the ring round R is in one piece."""
        if self._leaves_one_piece(R):
            return 0.0
        ev = self.arr.ev
        shell = self.shells()
        sel = np.isin(shell, np.unique(shell[R])) & ~R
        idx = np.nonzero(sel)[0]
        if not len(idx):
            return 0.0
        local = np.full(self.n, -1, np.int64)
        local[idx] = np.arange(len(idx))
        e = ev[sel[ev[:, 0]] & sel[ev[:, 1]]]
        lab = _components(len(idx), local[e[:, 0]], local[e[:, 1]])
        pieces, inv = np.unique(lab, return_inverse=True)    # (a piece's label is one of its own)
        size = np.bincount(inv.ravel(), weights=self.area[idx])
        own = shell[idx[pieces]]
        loose = 0.0
        for s in np.unique(own):
            a = size[own == s]
            loose += float(a.sum() - a.max())
        return loose / self.body_area

    def joined(self) -> list:
        """The terminals joined to the trunk over the surface (indices into self.terms)."""
        if self._joined is None:
            every = list(range(len(self.terms)))
            ok = self._reached(self.seed, np.zeros(self.n, bool), every)
            self._joined = [i for i, r in zip(every, ok) if r]
        return self._joined

    def anchors(self) -> dict:
        """{terminal index: anchor vertex} for the terminals on a shell of their own (not joined
        to the trunk: a leg made as a piece of its own): the anchor is the point of that shell
        nearest the trunk's middle at the seed, the end where the leg joins the body (not
        merely where it comes nearest the body's surface: a thigh may touch the belly halfway
        down). Distances in steps of DEPTH_STEP of the height, ties to the lowest index. A
        terminal is on the shell holding most of its surface."""
        if self._anchors is None:
            joined = set(self.joined())
            loose = [i for i in range(len(self.terms)) if i not in joined]
            self._anchors = {}
            mid = self._trunk_mid()
            if loose and mid is not None:
                shell = self.shells()
                step = DEPTH_STEP * self.H
                for i in loose:
                    core = self.terms[i][1]
                    labs, inv = np.unique(shell[core], return_inverse=True)
                    s = labs[int(np.argmax(np.bincount(inv.ravel(), weights=self.area[core])))]
                    pts = np.nonzero(shell == s)[0]
                    d = np.linalg.norm(self.arr.co[pts] - mid, axis=1)
                    q = np.floor(d / step + 0.5).astype(np.int64)
                    self._anchors[i] = int(pts[np.lexsort((pts, q))[0]])
        return self._anchors

    def _parts_terminal(self, R: np.ndarray) -> bool:
        """Does taking R away leave a terminal outside it no longer joined to where its limb
        joins the body (the trunk seed; for a terminal on a shell of its own, that shell's
        anchor)?"""
        # the terminals the region leaves outside it (one it holds is the hold rule's)
        need = [i for i in self.joined() if not R[self.terms[i][1]].any()]
        one_piece = None
        if need:
            # from the trunk seed, or from the deepest sampled point the region leaves free
            smp = self.sample()
            free = np.nonzero(~R[smp])[0]
            start = int(smp[free[0]]) if len(free) else -1
            if start < 0:
                return True
            one_piece = self._leaves_one_piece(R)
            if not (one_piece or all(self._reached(start, R, need))):
                return True
        shell = self.shells()
        touched = np.unique(shell[R])
        for i, anchor in sorted(self.anchors().items()):
            if R[self.terms[i][1]].any() or not np.isin(shell[anchor], touched):
                continue
            if R[anchor]:
                return True                      # it holds the end where the leg joins the body
            if one_piece is None:
                one_piece = self._leaves_one_piece(R)
            if not (one_piece or self._reached(anchor, R, [i])[0]):
                return True
        return False

    # ---- the verdict --------------------------------------------------------------------
    def off_ends(self, region):
        """The region without the limb ends' zones (each terminal grown as check grows it): what
        Forge may take of a region that only reaches into one (a tail whose tuft rests on a
        leg near its hoof); the rest belongs to that limb and stays with the body."""
        R = _mask(region, self.n).copy()
        for _tk, _core, grown in self.terms:
            R &= ~grown
        return R

    def check(self, region, kind: str) -> tuple:
        """(ok, reason): may Forge act on this region as `kind` ('cut', 'paint', 'rigid',
        'part', 'chain' or 'row'; see the module's table)? reason is '' when it may, else the
        first refusal in plain words. A refused 'row' is the body itself: the caller keeps it
        as it is all the same (keeping takes nothing away)."""
        if kind not in RULES:
            raise ValueError(f"unknown kind {kind!r}: one of {', '.join(KINDS)}")
        holds_terminal, parts_terminal, one_piece, limit = RULES[kind]
        R = _mask(region, self.n)
        if not R.any():
            return True, ""
        if holds_terminal:
            for tk, _core, grown in self.terms:
                if (R & grown).any():
                    if tk == "ground":
                        return False, WHY_GROUND
                    if tk == "mark":
                        return False, WHY_MARK
                    return False, WHY_LIMB_END.format(tk.replace("_", " "))
        share = float(self.area[R].sum()) / self.body_area
        if share > ONE_PART and 0 <= self.seed and bool(R[self.seed]):
            return False, WHY_BODY
        if parts_terminal and self._parts_terminal(R):
            return False, WHY_CUT_OFF if kind == "cut" else WHY_ACROSS
        if one_piece:
            loose = self._cut_off(R)
            if loose > CRUMB:
                return False, (WHY_SPLIT if kind == "cut" else WHY_BAND).format(loose)
        if limit is not None and share > limit:
            return False, WHY_SHARE.format(share, limit)
        if kind == "cut" and share > NOT_STANDING_CUT and not self.standing:
            return False, WHY_LYING.format(NOT_STANDING_CUT, share)
        return True, ""


def _points(spec) -> list:
    """Marks or verified markers as [(name, vertex indices or a point)], in a fixed order:
    a dict by its sorted keys, a list as given (bare entries are named mark0, mark1...)."""
    if not spec:
        return []
    if isinstance(spec, dict):
        return [(str(k), spec[k]) for k in sorted(spec, key=str)]
    out = []
    for i, s in enumerate(spec):
        if isinstance(s, (tuple, list)) and len(s) == 2 and isinstance(s[0], str):
            out.append((s[0], s[1]))
        else:
            out.append((f"mark{i}", s))
    return out


# ---- the module's functions (each makes the measurements it needs) ---------------------------

def ground_clusters(me, arr=None) -> list:
    """The body's ground contacts: sorted int64 vertex indices per contact, ordered by their
    lowest vertex. One implementation for Step 4 and the rig card (WP3). No ray is cast."""
    return Guard(me, arr).clusters


def terminals(me, marks=None, verified=None, arr=None) -> list:
    """[(kind, int64 vertex indices)]: the ground contacts ('ground'), then the joint markers
    the rig context's joint check verified (under their own names: 'hand_l', 'head_top'...),
    then the director's marks ('mark'). No ray is cast.
    `verified`: {marker: point or vertex indices}, only markers whose check passed. This is the
    hook for the rig context's joint check (WP9): nothing is guessed when it is None, and no
    caller passes any until that check exists. Verified feet would also cover what the ground
    cannot see (a lifted leg, legs standing on a base). `marks`: [(name, point or vertex
    indices)]."""
    return [(k, core) for k, core in Guard(me, arr, marks=marks, verified=verified)._cores]


def trunk_seed(me, arr=None) -> int:
    """The body's thickest point (a vertex index): where the search for what is still joined
    to the body starts."""
    return Guard(me, arr).seed


def check(me, region, kind: str, terminals=None, arr=None, guard: Guard | None = None) -> tuple:
    """(ok, reason) for one region (a bool mask or vertex indices) Forge would act on as `kind`:
    'cut', 'paint', 'rigid', 'part', 'chain' or 'row'. `terminals` replaces the measured ones
    for this call ([(kind, vertex indices or a point)], as terminals() returns them); `guard`
    reuses the measurements of a Guard of the same mesh (one per plan: checking a region is
    then cheap). The guard passed in is never changed."""
    g = guard or Guard(me, arr)
    if terminals is not None:
        g = g.with_terminals(terminals)
    return g.check(region, kind)
