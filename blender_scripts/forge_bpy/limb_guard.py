"""The limb guard: a veto on every region Forge cuts off, keeps as a row of its own, paints with
fewer quads or makes rigid. A cut never takes a leg, and a part is never the body itself.

What the guard knows about the body, all measured on the mesh (Z up):
  - Terminals, where the body's limbs end:
      * ground contacts: the surface within 3% of the body's height above its lowest point,
        gathered on a grid of 2% of the height into clusters (feet, hooves, a snake's coil,
        tentacle tips). A cluster holds at least 0.1% of the body's surface;
      * hand tips and the top of the head, but only the markers the rig context's joint check
        has verified (passed in as `verified`). Nothing here guesses them from a skeleton: a
        hand guessed at a sword's tip would make the sword a limb. Until that check exists no
        caller passes any, so a hand holding something is not protected by the guard yet;
      * the director's marks (`marks`).
  - The trunk seed: the body's thickest point, the vertex of greatest depth in a fixed sample of
    2000 points of its main shell (the shell with the most surface). Not a fixed box around the
    middle: that only fitted two legs. Depth is the shortest of five inward rays leaning up to
    45 degrees off the normal (parts.thickness's shape diameter is the median of a narrower
    cone): the rim of a thin wing, where rays run inside the sheet, and the fold where a tail
    leaves the rump, where the normal runs slantwise through the hips, never pass for the trunk.

check() refuses a region when
  - it holds a terminal, the terminal grown over the surface by its own radius (half the
    limb's thickness there): it reaches the ground, or holds the end of a limb;
  - taking it away cuts a terminal off from the trunk: it would take a leg with it. The search
    starts at the trunk seed, or, when the region holds the seed, at the deepest sampled point
    outside it; terminals that were never joined to the trunk (a piece of its own) are skipped;
  - it is larger than one part can be: a cut 15% of the body's surface, a single kept row
    35%, a part painted with fewer quads or made rigid 15% (one part, like a cut).
A body that does not stand (no ground contact, or more than 6) also refuses any cut above 5%
of the body: without feet to hold on to, the guard cannot tell a limb from a part, so only
small cuts go ahead. A refused region that holds the body's thickest point is reported as the
body itself.

The body is all of its shells: a leg made as a piece of its own still stands on the ground, and
the shares are of the whole surface. Every threshold is a ratio of a measured size (the body's
height, its surface, a limb's own thickness), so the verdicts are the same at x0.01 and x100.
Ties go to the lowest vertex index and no set or dict order decides a result.
"""

from __future__ import annotations

import numpy as np

GROUND_BAND = 0.03       # a vertex touches the ground within this share of the height
GROUND_CELL = 0.02       # ground contacts are gathered on a grid of this share of the height
GROUND_MIN = 0.001       # a contact holds at least this share of the body's surface
MAX_GROUND = 6           # more contacts than this: the body lies, sits or coils (not standing)
SEED_SAMPLE = 2000       # the trunk seed is the deepest of this many points of the main shell
SEED_TILT = 1.0          # the seed's rays lean this far off the inward normal (tan: 45 degrees)
DEPTH_STEP = 0.001       # seed depths are compared in steps of this share of the height
RADIUS_SAMPLE = 200      # a terminal's radius is measured on at most this many of its points
BAND_RINGS = 2           # the ring round a region is checked for one piece within this many rings
ALLOWANCE = {"cut": 0.15, "row": 0.35, "paint": 0.15, "rigid": 0.15}
NOT_STANDING_CUT = 0.05  # a body that does not stand: no cut above this share of the body
KINDS = tuple(ALLOWANCE)

# a refusal in plain words: the Step 4 panel lists refused regions under "looked like a part
# but reaches the ground / is the body (ignored)"
WHY_GROUND = "it reaches the ground: a leg or what the body stands on"
WHY_MARK = "it holds a point marked as the end of a limb"
WHY_LIMB_END = "it holds the end of a limb ({})"
WHY_BODY = "it is the body itself (it holds its thickest part)"
WHY_CUT_OFF = "it would cut a leg off the body"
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


def _depth(arr, tree, idx: np.ndarray, limit: float, tilt: float = SEED_TILT) -> np.ndarray:
    """How deep the body is under each vertex: the SHORTEST of 5 inward rays, along the inward
    normal and leaning `tilt` off it four ways (parts.thickness takes the median of a narrower
    cone: the shape diameter). At the rim of a thin sheet (a wing's edge) some rays run inside
    the sheet and travel far, and in the fold where a tail leaves the rump the normal runs
    slantwise through the hips; the shortest of a wide cone is the ball that fits under the
    vertex, so neither passes for the trunk. A ray that leaves the body (a crease, a normal
    turned outward) means no depth is known there: 0."""
    from mathutils import Vector
    idx = np.asarray(idx, np.int64)
    out = np.zeros(len(idx))
    if tree is None or not len(idx):
        return out
    n = -arr.nrm[idx]
    ln = np.linalg.norm(n, axis=1)
    ok = ln > 1e-9
    n[ok] /= ln[ok, None]
    ref = np.where(np.abs(n[:, 2:3]) < 0.9, [[0.0, 0.0, 1.0]], [[1.0, 0.0, 0.0]])
    a = np.cross(n, ref)
    a /= np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-12)
    b = np.cross(n, a)
    dirs = np.stack([n, n + tilt * a, n - tilt * a, n + tilt * b, n - tilt * b], axis=1)
    dirs /= np.maximum(np.linalg.norm(dirs, axis=2, keepdims=True), 1e-12)
    orig = arr.co[idx] + n * (1e-5 * arr.size)
    ray = tree.ray_cast
    for j in np.nonzero(ok)[0]:
        o = Vector(orig[j])
        best = float(limit)
        for r in range(5):
            h = ray(o, Vector(dirs[j, r]), limit)
            if h[0] is None:
                best = 0.0
                break
            best = min(best, h[3])
        out[j] = best
    return out


def _stride(idx: np.ndarray, k: int) -> np.ndarray:
    """At most k of the indices, evenly spread (always the same ones)."""
    step = max(1, -(-len(idx) // k))
    return idx[::step]


class Guard:
    """The guard's measurements of one body, made once and shared by every check: its height
    and ground, the ground contacts, the trunk seed and the terminals. `arr` is a
    parts.MeshArrays in the space the regions were found in (normally world space); `marks`
    the director's marks and `verified` the joint markers the rig context's joint check
    verified (see terminals())."""

    def __init__(self, me=None, arr=None, marks=None, verified=None):
        from .parts import MeshArrays
        if arr is None:
            arr = MeshArrays(me)
        self.arr = arr
        n = self.n = arr.n
        self.area = vertex_area(arr)
        self.body_area = float(self.area.sum()) or 1e-12
        ev = arr.ev
        self.shell = _components(n, ev[:, 0], ev[:, 1]) if n else np.zeros(0, np.int64)
        if n:                                   # the main shell: the most surface (ties: lowest label)
            labs, inv = np.unique(self.shell, return_inverse=True)
            self.main = self.shell == labs[int(np.argmax(np.bincount(inv.ravel(), weights=self.area)))]
        else:
            self.main = np.zeros(0, bool)
        z = arr.co[:, 2] if n else np.zeros(1)
        self.ground = float(z.min())
        self.H = max(float(z.max() - z.min()), 1e-12)
        self._tree = None
        self._adj = None
        self._sample = None
        self._joined = None
        self.clusters = self._ground_clusters()
        self.standing = 1 <= len(self.clusters) <= MAX_GROUND
        self.terms = self._terminals(marks, verified)

    @property
    def seed(self) -> int:
        """The trunk seed (a vertex index; -1 for an empty mesh), measured on first use."""
        s = self.sample()
        return int(s[0]) if len(s) else -1

    # ---- measurements -------------------------------------------------------------------
    def tree(self):
        """BVH of all the faces (built once, on first use)."""
        if self._tree is None:
            self._tree = self.arr.local_tree(np.ones(self.n, bool))
        return self._tree

    def _ground_clusters(self) -> list:
        arr = self.arr
        if not self.n:
            return []
        idx = np.nonzero(arr.co[:, 2] < self.ground + GROUND_BAND * self.H)[0]
        q = np.floor((arr.co[idx, :2] - arr.co[idx, :2].min(axis=0)) / (GROUND_CELL * self.H)).astype(np.int64)
        cells, inv = np.unique(q, axis=0, return_inverse=True)
        inv = inv.ravel()
        # occupied cells that touch (8 neighbours) are one contact
        w = int(cells[:, 1].max()) + 3
        key = cells[:, 0] * w + cells[:, 1]               # (sorted: np.unique sorts the cells)
        a, b = [], []
        for dx, dy in ((1, -1), (1, 0), (1, 1), (0, 1)):
            nk = key + dx * w + dy
            j = np.clip(np.searchsorted(key, nk), 0, len(key) - 1)
            hit = key[j] == nk
            a.append(np.nonzero(hit)[0])
            b.append(j[hit])
        lab = _components(len(cells), np.concatenate(a), np.concatenate(b))[inv]
        out = []
        for c in np.unique(lab):
            v = idx[lab == c]
            if float(self.area[v].sum()) >= GROUND_MIN * self.body_area:
                out.append(np.sort(v).astype(np.int64))
        out.sort(key=lambda v: int(v[0]))
        return out

    def sample(self) -> np.ndarray:
        """The seed sample of the main shell, deepest first. Depths within DEPTH_STEP of the
        height of each other are equal (the lowest index first): rounding in the ray casts
        never decides which point is the seed, at any scale."""
        if self._sample is None:
            idx = np.nonzero(self.main)[0]
            if not len(idx):
                self._sample = np.zeros(0, np.int64)
            else:
                smp = _stride(idx, SEED_SAMPLE)
                d = _depth(self.arr, self.tree(), smp, 2.0 * self.H)
                q = np.floor(d / (DEPTH_STEP * self.H) + 0.5).astype(np.int64)
                self._sample = smp[np.lexsort((smp, -q))]
        return self._sample

    def radius(self, verts) -> float:
        """Half the shape diameter around these vertices: the limb's own radius there."""
        from .parts import thickness
        v = np.asarray(verts, np.int64)
        if not len(v):
            return 0.0
        t = thickness(self.arr, self.tree(), _stride(v, RADIUS_SAMPLE), 2.0 * self.H)
        return 0.5 * float(np.median(t))

    def _grown(self, core: np.ndarray, r: float) -> np.ndarray:
        """The vertices within r of `core` over the surface: inside the ball of radius r around
        it and joined to it through that ball (a tail tip hanging near a foot is not the foot)."""
        from mathutils.kdtree import KDTree
        co = self.arr.co
        out = np.zeros(self.n, bool)
        out[core] = True
        if r <= 0 or not len(core):
            return out
        lo, hi = co[core].min(axis=0) - r, co[core].max(axis=0) + r
        cand = np.nonzero(np.all((co >= lo) & (co <= hi), axis=1) & ~out)[0]
        if not len(cand):
            return out
        kd = KDTree(len(core))
        for i, p in zip(core.tolist(), co[core].tolist()):
            kd.insert(p, i)
        kd.balance()
        near = np.fromiter((kd.find(p)[2] <= r for p in co[cand].tolist()), bool, len(cand))
        ball = out.copy()
        ball[cand[near]] = True
        ev = self.arr.ev
        e = ev[ball[ev[:, 0]] & ball[ev[:, 1]]]
        lab = _components(self.n, e[:, 0], e[:, 1])
        return ball & np.isin(lab, np.unique(lab[core]))

    def _terminals(self, marks, verified) -> list:
        """[(kind, core vertices, grown vertices)]: kind 'ground', 'mark' or the verified
        marker's name ('hand_l', 'head_top'...)."""
        out = [("ground", c, self._grown(c, self.radius(c))) for c in self.clusters]
        for name, where in _points(verified):
            v = self._vertices(where)
            out.append((str(name), v, self._grown(v, self.radius(v))))
        for _name, where in _points(marks):
            v = self._vertices(where)
            out.append(("mark", v, self._grown(v, self.radius(v))))
        return out

    def set_terminals(self, terms) -> None:
        """Use these terminals ([(kind, vertex indices or a point)]) instead of the measured."""
        self.terms = []
        for k, where in terms:
            v = self._vertices(where)
            self.terms.append((str(k), v, self._grown(v, self.radius(v))))
        self._joined = None

    def _vertices(self, where) -> np.ndarray:
        """Vertex indices, or the vertices nearest the given point(s)."""
        w = np.asarray(where)
        if w.dtype.kind == "f" and w.shape[-1:] == (3,):
            co = self.arr.co
            return np.unique([int(np.argmin(((co - p) ** 2).sum(axis=1))) for p in w.reshape(-1, 3)]).astype(np.int64)
        return np.unique(w.astype(np.int64).ravel())

    def _adjacency(self) -> tuple:
        """The vertex graph as (start of each vertex's neighbours, neighbours), built once."""
        if self._adj is None:
            ev = self.arr.ev
            a = np.concatenate([ev[:, 0], ev[:, 1]])
            b = np.concatenate([ev[:, 1], ev[:, 0]])
            o = np.lexsort((b, a))
            self._adj = (np.searchsorted(a[o], np.arange(self.n + 1)), b[o])
        return self._adj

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
        round them); False only means the full search over the surface must decide."""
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

    def joined(self) -> list:
        """The terminals joined to the trunk over the surface (indices into self.terms)."""
        if self._joined is None:
            every = list(range(len(self.terms)))
            ok = self._reached(self.seed, np.zeros(self.n, bool), every)
            self._joined = [i for i, r in zip(every, ok) if r]
        return self._joined

    # ---- the verdict --------------------------------------------------------------------
    def check(self, region, kind: str) -> tuple:
        """(ok, reason): may Forge act on this region as `kind` ('cut', 'row', 'paint',
        'rigid')? reason is '' when it may, else the first refusal in plain words."""
        if kind not in ALLOWANCE:
            raise ValueError(f"unknown kind {kind!r}: one of {', '.join(KINDS)}")
        R = _mask(region, self.n)
        if not R.any():
            return True, ""
        for tk, _core, grown in self.terms:
            if (R & grown).any():
                if tk == "ground":
                    return False, WHY_GROUND
                if tk == "mark":
                    return False, WHY_MARK
                return False, WHY_LIMB_END.format(tk.replace("_", " "))
        body = 0 <= self.seed and bool(R[self.seed])
        joined = self.joined()
        if joined:
            # from the trunk seed, or from the deepest sampled point the region leaves free
            smp = self.sample()
            free = np.nonzero(~R[smp])[0]
            seed = int(smp[free[0]]) if len(free) else -1
            if seed < 0 or not (self._leaves_one_piece(R) or all(self._reached(seed, R, joined))):
                return False, WHY_BODY if body else WHY_CUT_OFF
        share = float(self.area[R].sum()) / self.body_area
        limit = ALLOWANCE[kind]
        if share > limit:
            return False, WHY_BODY if body else WHY_SHARE.format(share, limit)
        if kind == "cut" and not self.standing and share > NOT_STANDING_CUT:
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
    lowest vertex. One implementation for Step 4 and the rig card (WP3)."""
    return Guard(me, arr).clusters


def terminals(me, marks=None, verified=None, arr=None) -> list:
    """[(kind, int64 vertex indices)]: the ground contacts ('ground'), then the joint markers
    the rig context's joint check verified (under their own names: 'hand_l', 'head_top'...),
    then the director's marks ('mark').
    `verified`: {marker: point or vertex indices}, only markers whose check passed. This is the
    hook for the rig context's joint check: nothing is guessed when it is None, and no caller
    passes any until that check exists. `marks`: [(name, point or vertex indices)]."""
    g = Guard(me, arr, marks=marks, verified=verified)
    return [(k, core) for k, core, _grown in g.terms]


def trunk_seed(me, arr=None) -> int:
    """The body's thickest point (a vertex index): where the search for what is still joined
    to the body starts."""
    return Guard(me, arr).seed


def check(me, region, kind: str, terminals=None, arr=None, guard: Guard | None = None) -> tuple:
    """(ok, reason) for one region (a bool mask or vertex indices) Forge would act on as `kind`:
    'cut', 'row', 'paint' or 'rigid'. `terminals` replaces the measured ones when given
    ([(kind, vertex indices or a point)], as terminals() returns them); `guard` reuses the
    measurements of a Guard of the same mesh (one per plan: checking a region is then cheap)."""
    g = guard or Guard(me, arr)
    if terminals is not None:
        g.set_terminals(terminals)
    return g.check(region, kind)
