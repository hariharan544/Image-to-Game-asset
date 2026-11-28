"""Where the two sides of a body differ (forge_bpy/symmetry.py): the mirror plane, the shell
census, the mirror-match field and its islands, counterparts and classes.

The pure part needs no Blender. It runs the numpy toys the plan was checked on, with the same
verdicts as those toys: universal/mirror_toy.py and mirror_toy_onesided.py (a closed outline
with a long horn on one side and a short stub, or nothing, on the other, and mild asymmetric
noise - here swept into a slab) and director/gate_check.py (implicit bodies - a plain body, a
shoulder pad, a diagonal sash, a side ponytail, a big horn and a stub, a raised arm, a centred
fin - made into one surface with surface nets). Everything is computed on arrays; only the
nearest-point and ray queries come from an engine: mathutils' BVH when Blender can be
imported (faster), else the module's own numpy grid. A test holds the two to the same
answers and the same islands.

The Blender part runs zoo bodies (tests/bodies_zoo.py): recall on the parts a mirror would
copy or delete, false protection on bodies that match, the classes, the plane on an AI-like
skewed surface, the same islands at x0.01, x100 and turned 3 degrees, and the speed."""

import math
import os
import sys
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parent
for _p in (HERE.parent / "blender_scripts", HERE, HERE.parent / "blender_addon"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from forge_bpy import symmetry as SY  # noqa: E402

try:                              # (mathutils comes with Blender's module: the faster engine)
    import bpy  # noqa: F401
    HAVE_BVH = True
except ImportError:
    HAVE_BVH = False

VOX = 0.012                      # the director toys' voxel (as gate_check.py)
# the toys take about 8 minutes on the numpy engine (26 s on Blender's BVH): without Blender
# they run only when asked (FORGE_NUMPY_TOYS=1); the engines' answers are held to each other
# by test_numpy_engine_answers_as_blenders_bvh
toy = pytest.mark.skipif(not HAVE_BVH and not os.environ.get("FORGE_NUMPY_TOYS"),
                         reason="the toys take minutes on the numpy engine: set FORGE_NUMPY_TOYS=1")


# ----------------------------------------------------------------------------- the director's toys
# (director/gate_check.py: capsules and spheres joined by a smooth minimum, Z up, the left at +X)

def _cap(p, a, b, r):
    a, b = np.asarray(a, float), np.asarray(b, float)
    ab = b - a
    t = np.clip(((p - a) @ ab) / (ab @ ab), 0, 1)
    return np.linalg.norm(p - (a + t[:, None] * ab), axis=1) - r


def _sph(p, c, r):
    return np.linalg.norm(p - np.asarray(c, float), axis=1) - r


def _smin(a, b, k=0.03):
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0, 1)
    return b * (1 - h) + a * h - k * h * (1 - h)


def _prims(kind):
    P = {"torso": lambda p: _cap(p, (0, 0, 0.95), (0, 0, 1.40), 0.17),
         "head": lambda p: _sph(p, (0, 0, 1.62), 0.12),
         "neck": lambda p: _cap(p, (0, 0, 1.40), (0, 0, 1.55), 0.06),
         "arm_l": lambda p: _cap(p, (0.17, 0, 1.38), (0.80, 0, 1.38), 0.05),
         "arm_r": (lambda p: _cap(p, (-0.17, 0, 1.38), (-0.62, 0, 1.80), 0.05)) if kind == "raised_arm"
         else (lambda p: _cap(p, (-0.17, 0, 1.38), (-0.80, 0, 1.38), 0.05)),
         "leg_l": lambda p: _cap(p, (0.09, 0, 0.95), (0.11, 0, 0.06), 0.07),
         "leg_r": lambda p: _cap(p, (-0.09, 0, 0.95), (-0.11, 0, 0.06), 0.07)}
    if kind == "pauldron":
        P["pauldron_l"] = lambda p: np.maximum(_sph(p, (0.24, 0, 1.40), 0.095), -(p[:, 2] - 1.36))
    elif kind == "sash":
        n = np.array([0.55, 0, -0.83])
        n /= np.linalg.norm(n)
        c = np.array([0, 0, 1.17])
        P["sash"] = lambda p: np.maximum(np.maximum(np.abs((p - c) @ n) - 0.04,
                                                    np.linalg.norm(p[:, :2], axis=1) - 0.19),
                                         np.maximum(p[:, 2] - 1.42, 0.93 - p[:, 2]))
    elif kind == "ponytail":
        P["ponytail"] = lambda p: _cap(p, (0.07, 0.10, 1.64), (0.13, 0.12, 1.30), 0.035)
    elif kind == "horns_asym":
        P["horn_l"] = lambda p: _cap(p, (0.08, 0, 1.70), (0.22, 0, 1.92), 0.03)
        P["horn_r"] = lambda p: _cap(p, (-0.08, 0, 1.70), (-0.13, 0, 1.78), 0.03)
    elif kind == "fin":
        P["fin"] = lambda p: np.maximum(np.abs(p[:, 0]) - 0.012, _cap(p, (0, 0.17, 1.05), (0, 0.17, 1.35), 0.07))
    return P


def _sdf(kind):
    P = _prims(kind)
    names = list(P)

    def f(p):
        vals = np.stack([P[n](p) for n in names], 1)
        d = vals[:, 0]
        for i in range(1, len(names)):
            d = _smin(d, vals[:, i])
        return d, vals.argmin(1)
    return f, names


def _nets(sdf, lo, hi, vox):
    """Surface nets (gate_check.surface_nets), each quad turned to face out of the solid."""
    xs = [np.arange(lo[i], hi[i] + vox, vox) for i in range(3)]
    nx, ny, nz = map(len, xs)
    G = np.stack(np.meshgrid(*xs, indexing="ij"), -1).reshape(-1, 3)
    S = np.concatenate([sdf(G[c:c + 300_000])[0] for c in range(0, len(G), 300_000)]).reshape(nx, ny, nz)
    inside = S < 0
    c8 = [inside[i:nx - 1 + i, j:ny - 1 + j, k:nz - 1 + k] for i in (0, 1) for j in (0, 1) for k in (0, 1)]
    cell = np.logical_or.reduce(c8) & ~np.logical_and.reduce(c8)
    cid = -np.ones(cell.shape, np.int64)
    idx = np.argwhere(cell)
    cid[cell] = np.arange(len(idx))
    acc, num = np.zeros((len(idx), 3)), np.zeros(len(idx))
    base = np.array(lo, float)
    for a in ((0, 0, 0), (0, 1, 0), (0, 0, 1), (0, 1, 1), (1, 0, 0), (1, 1, 0), (1, 0, 1), (1, 1, 1)):
        for ax in range(3):
            if a[ax]:
                continue
            b = list(a)
            b[ax] = 1
            ia, ib = idx + np.array(a), idx + np.array(b)
            sa, sb = S[ia[:, 0], ia[:, 1], ia[:, 2]], S[ib[:, 0], ib[:, 1], ib[:, 2]]
            m = (sa < 0) != (sb < 0)
            t = sa[m] / (sa[m] - sb[m])
            acc[m] += base + vox * (ia[m] + t[:, None] * (ib[m] - ia[m]))
            num[m] += 1
    V = acc / np.maximum(num, 1)[:, None]
    F = []
    for ax in range(3):
        o1, o2 = [(1, 2), (0, 2), (0, 1)][ax]
        sh = [0, 0, 0]
        sh[ax] = 1
        ch = np.argwhere(inside[:nx - sh[0], :ny - sh[1], :nz - sh[2]] != inside[sh[0]:, sh[1]:, sh[2]:])
        ok = np.ones(len(ch), bool)
        cs = []
        for d1, d2 in ((0, 0), (1, 0), (1, 1), (0, 1)):
            q = ch.copy()
            q[:, o1] -= d1
            q[:, o2] -= d2
            ok &= (q >= 0).all(1) & (q[:, 0] < nx - 1) & (q[:, 1] < ny - 1) & (q[:, 2] < nz - 1)
            q = np.clip(q, 0, [nx - 2, ny - 2, nz - 2])
            cs.append(cid[q[:, 0], q[:, 1], q[:, 2]])
        cs = np.stack(cs, 1)
        F.append(cs[ok & (cs >= 0).all(1)])
    F = np.concatenate(F)
    # face out of the solid: along the implicit function's gradient at the quad's middle
    c = V[F].mean(1)
    n = np.cross(V[F[:, 2]] - V[F[:, 0]], V[F[:, 3]] - V[F[:, 1]])
    h = 0.25 * vox
    g = np.stack([sdf(c + h * np.eye(3)[i])[0] - sdf(c - h * np.eye(3)[i])[0] for i in range(3)], 1)
    flip = (n * g).sum(1) < 0
    F[flip] = F[flip][:, ::-1]
    return V, F


_TOYS: dict = {}


def director_toy(kind):
    """(Surface on the numpy engine, owner name per vertex) of a gate_check.py body."""
    if kind not in _TOYS:
        sdf, names = _sdf(kind)
        V, F = _nets(sdf, (-0.95, -0.35, -0.02), (0.95, 0.40, 1.98), VOX)
        _TOYS[kind] = (V, F, np.array(names)[sdf(V)[1]])
    V, F, owner = _TOYS[kind]
    return SY.Surface.from_faces(V, F), owner


def outline_slab(horn=0.9, stub=0.3, n=360, layers=10, depth=0.6, seed=0, engine="auto"):
    """universal/mirror_toy.py's closed outline (radius 1, mild asymmetric noise, a horn at
    angle 0.6 on +X and a stub at pi - 0.6 on -X), in the x-z plane, swept along y into a
    slab with flat ends. Faces wind outward."""
    rng = np.random.default_rng(seed)
    t = np.linspace(0, 2 * np.pi, 4000, endpoint=False)
    r = 1.0 + 0.004 * rng.standard_normal(4000).cumsum() / 30

    def bump(c, w, h):
        d = np.angle(np.exp(1j * (t - c)))
        return h * np.clip(1 - (d / w) ** 2, 0, None) ** 0.5
    r = r + bump(0.6, 0.12, horn) + (bump(np.pi - 0.6, 0.12, stub) if stub else 0.0)
    keep = np.arange(0, 4000, 4000 // n)
    x, z = r[keep] * np.cos(t[keep]), r[keep] * np.sin(t[keep])
    m = len(x)
    ys = np.linspace(-depth / 2, depth / 2, layers)
    rings = [np.stack([x, np.full(m, y), z], 1) for y in ys]
    # each flat end: rings shrinking to the middle (quads, no long slivers)
    shrink = np.linspace(1.0, 0.0, 12)[1:-1]
    ends = [[np.stack([k * x, np.full(m, y), k * z], 1) for k in shrink] for y in (ys[0], ys[-1])]
    V = np.concatenate(rings + ends[0] + ends[1] + [[[0, ys[0], 0], [0, ys[-1], 0]]])
    F = []

    def strip(r0, r1, flip):
        for i in range(m):
            j = (i + 1) % m
            q = (r0 * m + i, r1 * m + i, r1 * m + j, r0 * m + j)
            F.append(q[::-1] if flip else q)
    for L in range(layers - 1):
        strip(L, L + 1, False)                              # (along y, then along the outline: out)
    for e, (first, flip) in enumerate(((0, True), (layers - 1, False))):
        base = layers + e * len(shrink)
        chain = [first] + list(range(base, base + len(shrink)))
        for r0, r1 in zip(chain, chain[1:]):
            strip(r0, r1, flip)                             # the end at -y faces -y, at +y faces +y
        c, last = len(V) - 2 + e, chain[-1]
        for i in range(m):
            j = (i + 1) % m
            F.append((c, last * m + i, last * m + j) if flip else (c, last * m + j, last * m + i))
    return SY.Surface.from_faces(V, F, engine=engine)


def _at(isls, isl):
    """The position of an island in the list (by identity: islands hold arrays)."""
    return next(k for k, i in enumerate(isls) if i is isl)


def _owner_share(isl, owner):
    names, k = np.unique(owner[isl["verts"]], return_counts=True)
    return dict(zip(names.tolist(), (k / k.sum()).round(3).tolist()))


def _found(isls, owner, name, side=None):
    """The island holding most of `name`'s surface (optionally on one side), or None."""
    best = None
    for i in isls:
        s = _owner_share(i, owner).get(name, 0.0)
        if s >= 0.5 and (side is None or i["side"] == side) and (best is None or i["area"] > best["area"]):
            best = i
    return best


# ----------------------------------------------------------------------------- pure part: the toys

@toy
def test_toy_outline_horn_and_stub_are_two_paired_islands():
    """mirror_toy.py's verdict: two islands, the horn on +X (0.6 deep: as far as the horn
    reaches past the stub) and the stub on -X (0.147 deep), each the other's counterpart. The
    horn sticks out past the other side, the stub sinks into the horn's mirror image."""
    S = outline_slab()
    isl = SY.islands(S, SY.field(S))
    assert len(isl) == 2, [(i["side"], i["depth"]) for i in isl]
    horn = next(i for i in isl if i["side"] == "+X")
    stub = next(i for i in isl if i["side"] == "-X")
    assert abs(horn["depth"] - 0.600) < 0.06 and abs(stub["depth"] - 0.147) < 0.04, (horn["depth"], stub["depth"])
    assert horn["counterpart"] == _at(isl, stub) and stub["counterpart"] == _at(isl, horn)
    assert horn["s_share"] > 0.9 and stub["s_share"] < 0.1


@toy
def test_toy_outline_one_sided_horn_is_an_add_on_with_its_bare_counterpart():
    """mirror_toy_onesided.py's verdict: the horn on +X (0.9 deep) and the bare outline under
    its mirror image on -X (0.121 deep: the horn's root width), paired. The bare place is no
    part of its own: both are an add-on on one side."""
    S = outline_slab(stub=0.0)
    isl = SY.islands(S, SY.field(S))
    assert len(isl) == 2, [(i["side"], i["depth"]) for i in isl]
    horn = next(i for i in isl if i["side"] == "+X")
    bare = next(i for i in isl if i["side"] == "-X")
    assert abs(horn["depth"] - 0.900) < 0.09 and abs(bare["depth"] - 0.121) < 0.04, (horn["depth"], bare["depth"])
    assert horn["counterpart"] == _at(isl, bare) and bare["counterpart"] == _at(isl, horn)
    assert horn["cls"] == bare["cls"] == "add-on"


@toy
@pytest.mark.parametrize("kind", ["plain", "fin"])
def test_director_toy_that_matches_has_no_island(kind):
    """gate_check.py: the plain body and the centred fin (its own mirror image) have no island:
    nothing is protected and the plane is found where the body is."""
    S, _owner = director_toy(kind)
    fld = SY.field(S)
    assert fld["plane"]["mode"] == "mirror" and abs(fld["plane"]["x0"]) < 0.25 * VOX
    assert SY.islands(S, fld) == []


@toy
@pytest.mark.parametrize("kind, part, side, cls", [
    ("pauldron", "pauldron_l", "+X", "add-on"),
    ("ponytail", "ponytail", "+X", None),
    ("horns_asym", "horn_l", "+X", "differ"),
    ("raised_arm", "arm_r", "-X", "posed"),
])
def test_director_toy_differences_are_found_and_paired(kind, part, side, cls):
    """gate_check.py's verdicts: the one-sided part is an island of its own, and it pairs with an
    island on the other side - the bare place under its mirror image (pauldron, ponytail), the
    stub (horns: pairing by footprint, which centroid distance missed), the other arm (raised
    arm). Classes as the plan has them."""
    S, owner = director_toy(kind)
    isl = SY.islands(S, SY.field(S))
    i = _found(isl, owner, part, side)
    assert i is not None, [(j["side"], _owner_share(j, owner)) for j in isl]
    assert i["significant"] and i["counterpart"] is not None
    j = isl[i["counterpart"]]
    assert j["side"] != i["side"]
    if cls:
        assert i["cls"] == j["cls"] == cls, (i["cls"], j["cls"])


@toy
def test_director_toy_sash_is_off_centre():
    """gate_check.py's sash: the band is not its own mirror image on either side of the middle;
    the islands lie along it on both sides, and they are off-centre (a part across the middle)."""
    S, owner = director_toy("sash")
    isl = SY.islands(S, SY.field(S))
    on = [i for i in isl if _owner_share(i, owner).get("sash", 0.0) >= 0.3]
    assert on and {s for i in on for s in (["+X", "-X"] if i["side"] == "straddles" else [i["side"]])} == {"+X", "-X"}
    assert all(i["cls"] == "off-centre" for i in on), [i["cls"] for i in on]


@toy
def test_islands_do_not_depend_on_scale():
    """The same body at x0.01 and x100: the same islands, sides, classes and significance."""
    S, _owner = director_toy("pauldron")
    ref = SY.islands(S, SY.field(S, 40000))

    def key(isls):
        return [(i["side"], i["cls"], i["significant"], i["verts"].tolist()) for i in isls]
    for k in (0.01, 100.0):
        T = SY.Surface(S.V * k, S.T, S.ev)
        assert key(SY.islands(T, SY.field(T, 40000))) == key(ref), k


@toy
def test_plane_found_off_the_middle_and_turned():
    """A body 2 cm off x = 0 and turned 3 degrees about the vertical: the plane is found where
    it is (well within the finest quad edge), and the islands are the same as on the body
    set straight."""
    S, _owner = director_toy("pauldron")
    ref = SY.islands(S, SY.field(S))
    a = math.radians(3.0)
    R = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
    T = SY.Surface(S.V @ R.T + [0.02, 0.0, 0.0], S.T, S.ev)
    pl = SY.fit_plane(T)
    e_ref = math.sqrt(T.area / SY.EXPORT_QUADS)
    assert abs(math.degrees(pl["yaw"]) - 3.0) < 0.1, math.degrees(pl["yaw"])
    x_mid = 0.02 - math.sin(a) * pl["pivot_y"]             # where the turned middle crosses y = pivot
    assert abs(pl["x0"] - x_mid) < 0.1 * e_ref, (pl["x0"], x_mid)
    got = SY.islands(T, SY.field(T, plane=pl))
    assert [(i["side"], i["cls"]) for i in got] == [(i["side"], i["cls"]) for i in ref]
    for i, j in zip(got, ref):
        assert len(np.intersect1d(i["verts"], j["verts"])) >= 0.95 * max(len(i["verts"]), len(j["verts"]))


@toy
def test_no_plane_when_left_and_right_differ_too_much():
    """A body made of parts that are all off to one side, pointing different ways: most of its
    mirror image lands nowhere near it. No plane: mode 'none', with the share in the reason."""
    def sdf(p):
        d = np.stack([_cap(p, (0.0, 0, 0.5), (0.8, 0, 0.5), 0.1), _cap(p, (0.4, 0, 0.5), (0.4, -0.7, 0.5), 0.08),
                      _cap(p, (0.7, 0, 0.5), (0.7, 0, 1.3), 0.09)], 1)
        out = d[:, 0]
        for k in (1, 2):
            out = _smin(out, d[:, k])
        return out, np.zeros(len(p), int)
    V, F = _nets(sdf, (-0.2, -0.9, 0.2), (1.0, 0.2, 1.5), 0.02)
    S = SY.Surface.from_faces(V, F)
    pl = SY.fit_plane(S)
    assert pl["mode"] == "none" and pl["matched_share"] < SY.NO_PLANE, pl["matched_share"]
    assert f"{round(100 * pl['matched_share'])}% match" in pl["why"]
    assert SY.islands(S, SY.field(S, 40000, pl)) == []          # (no plane: nothing measured across one)


def _ellipsoid(nu, nv, a=0.22, b=0.16, c=0.85):
    """A closed smooth ellipsoid standing on z = 0 (nu around, nv from pole to pole), exactly its
    own mirror image across x = 0 (no vertex on the plane)."""
    th = np.linspace(0, math.pi, nv + 1)[1:-1]
    ph = np.linspace(0, 2 * math.pi, nu, endpoint=False) + math.pi / nu
    T, P = np.meshgrid(th, ph, indexing="ij")
    V = np.stack([a * np.sin(T) * np.cos(P), b * np.sin(T) * np.sin(P), c * np.cos(T)], -1).reshape(-1, 3)
    V = np.vstack([V, [[0, 0, c], [0, 0, -c]]])
    top, bot, rows = len(V) - 2, len(V) - 1, nv - 1
    F = []
    for i in range(rows - 1):
        for j in range(nu):
            a0, a1 = i * nu + j, i * nu + (j + 1) % nu
            b0, b1 = (i + 1) * nu + j, (i + 1) * nu + (j + 1) % nu
            F += [(a0, b0, b1), (a0, b1, a1)]
    for j in range(nu):
        F += [(top, (j + 1) % nu, j), (bot, (rows - 1) * nu + j, (rows - 1) * nu + (j + 1) % nu)]
    V[:, 2] += c
    return V, F


@toy
@pytest.mark.parametrize("where", [(0.08, -0.16, 0.85), (0.22, 0.0, 0.85)])
def test_one_sided_bump_is_found_at_any_mesh_density(where):
    """A clean ellipsoid body (2 m tall) with a one-sided bump 6 cm across and 16 mm high, facing
    front or sideways, meshed with edges about 1.2 and 0.6 finest export quad edges long: the
    bump is a significant island either way. Islands are closed and opened by a length (about
    one finest quad edge), not by a count of edge rings - two rings of the coarse mesh's edges
    were wider than the bump's core and opened it away."""
    for nu, nv in ((160, 96), (320, 192)):
        V, F = _ellipsoid(nu, nv)
        S0 = SY.Surface.from_faces(V, F)
        c = S0.V[np.argmin(np.linalg.norm(S0.V - np.asarray(where), axis=1))]
        S, core = _bump(S0, np.linalg.norm(S0.V - c, axis=1) < 1e-9, 0.016)
        isl = SY.islands(S, SY.field(S, 40000))
        sig = np.zeros(S.n, bool)
        for i in isl:
            sig[i["verts"]] |= i["significant"]
        assert sig[core].mean() >= 0.8, (nu, S.edge / math.sqrt(S.area / SY.EXPORT_QUADS), sig[core].mean())


def test_sheet_match_finds_the_face_a_shifted_thin_sheet_belongs_to():
    """A thin sheet (10 mm) on the middle, shifted 3.75 mm along x (as a skew shifts a fin):
    the mirror image of its -x face lands inside the sheet, 2.5 mm from that same face (facing
    the other way: no match) and 7.5 mm from the +x face it belongs to. Looked for along its
    own facing, the +x face is found at 7.5 mm; with a tolerance under that, none is."""
    t, s = 0.010, 0.00375
    V = np.array([[x, y, z] for x in (s - t / 2, s + t / 2) for y in (-0.2, 0.2) for z in (0.0, 0.4)])
    F = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    S = SY.Surface.from_faces(V, F, engine="numpy")
    Fr = SY._Frame(S, _plane_x(0.0))
    p = np.array([[s - t / 2, 0.0, 0.2]])                  # on the -x face, facing -x
    Q = p * [-1.0, 1.0, 1.0]
    nm = np.array([[1.0, 0.0, 0.0]])                         # its normal mirrored
    got = SY._sheet_match(Fr, Q, nm, np.array([0.01]), np.array([True]))
    assert abs(got[0] - 2 * s) < 1e-9, got
    assert SY._sheet_match(Fr, Q, nm, np.array([0.007]), np.array([True]))[0] == np.inf


def test_samples_of_a_piece_with_no_area_are_still_cubes():
    """voxel_sample on points with no area (a collapsed piece): cubes no smaller than a
    billionth of the points' spread - no division by a vanishing cube, no warning."""
    import warnings
    V = np.array([[0.0, 0.0, 0.0], [0.1, 0.0, 0.0], [0.2, 0.0, 0.0], [0.2, 0.0, 0.0]])
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        idx, owner = SY.voxel_sample(V, 0.0, 200)
    assert idx.tolist() == [0, 1, 2] and owner.tolist() == [0, 1, 2, 2]


def _ball(c, r, n=12):
    """A closed UV sphere (faces out)."""
    V = [(0, 0, -r)]
    for i in range(1, n):
        th = math.pi * i / n - math.pi / 2
        for j in range(2 * n):
            ph = math.pi * j / n
            V.append((r * math.cos(th) * math.cos(ph), r * math.cos(th) * math.sin(ph), r * math.sin(th)))
    V.append((0, 0, r))
    V = np.array(V) + c
    F, m = [], 2 * n
    for j in range(m):
        F.append((0, 1 + (j + 1) % m, 1 + j))
    for i in range(n - 2):
        for j in range(m):
            a, b = 1 + i * m + j, 1 + i * m + (j + 1) % m
            F.append((a, b, b + m, a + m))
    top = len(V) - 1
    for j in range(m):
        F.append((top, 1 + (n - 2) * m + j, 1 + (n - 2) * m + (j + 1) % m))
    return V, F


def _joined(*meshes):
    V, F, off = [], [], 0
    for v, f in meshes:
        V.append(v)
        F += [tuple(int(k) + off for k in face) for face in f]
        off += len(v)
    return np.concatenate(V), F


@toy
def test_shell_census_kinds_and_mirror_classes():
    """The pieces of a mesh: the body (main), a ball inside it (buried), a rod through its side
    (crossing), a ball resting on it (touching), a pair of earrings beside it (loose twins),
    a gem off to one side and a halo-like ball over the middle (loose: one-sided, self)."""
    body = _ball((0, 0, 1.0), 0.5, 16)
    V, F = _joined(body, _ball((0, 0, 1.0), 0.15),                                   # buried
                   _ball((0.0, -0.45, 1.3), 0.09),                                    # crossing (half in)
                   _ball((0.0, 0.0, 1.5 + 0.06), 0.06),                               # touching the top
                   _ball((0.8, 0, 1.0), 0.05), _ball((-0.8, 0, 1.0), 0.05),           # loose twins
                   _ball((0.9, 0.3, 0.4), 0.07),                                      # loose, one-sided
                   _ball((0.0, 0.0, 1.9), 0.08))                                      # loose, over the middle
    S = SY.Surface.from_faces(V, F)
    sh = SY.shells(S)
    got = [(s["kind"], s["mirror"]) for s in sh]
    assert got[0] == ("main", "self") and len(got) == 8
    assert sorted(got[1:]) == [("buried", "self"), ("crossing", "self"), ("loose", "one-sided"), ("loose", "self"),
                               ("loose", "twin"), ("loose", "twin"), ("touching", "self")], got
    assert [s["area"] for s in sh] == sorted((s["area"] for s in sh), reverse=True)       # largest first
    twins = [k for k in range(1, 8) if got[k] == ("loose", "twin")]
    assert sh[twins[0]]["twin"] == twins[1] and sh[twins[1]]["twin"] == twins[0]


@toy
def test_samples_do_not_depend_on_vertex_order():
    """The field's sample points are picked by position: the same mesh with its vertices in
    another order gives the same points, the same field and the same islands (as positions)."""
    S, _owner = director_toy("ponytail")
    rng = np.random.default_rng(3)
    perm = rng.permutation(S.n)
    inv = np.empty_like(perm)
    inv[perm] = np.arange(S.n)
    T = SY.Surface(S.V[perm], inv[S.T], inv[S.ev])
    a, b = SY.field(S), SY.field(T)
    pa = S.V[a["samples"]]
    pb = T.V[b["samples"]]
    oa, ob = np.lexsort(pa.T[::-1]), np.lexsort(pb.T[::-1])
    assert np.array_equal(pa[oa], pb[ob])
    assert np.allclose(a["d"][oa], b["d"][ob], atol=1e-12)
    ia, ib = SY.islands(S, a), SY.islands(T, b)
    assert [sorted(map(tuple, S.V[i["verts"]].round(9))) for i in ia] == \
        [sorted(map(tuple, T.V[i["verts"]].round(9))) for i in ib]


@toy
def test_noise_floor_follows_the_way_the_surface_faces():
    """The outline slab with no horn, its right half pushed up to 3 mm along x (a skew across
    the plane): the noise floor across the plane (x) sees the skew, the one facing the slab's
    flat ends (y) does not, and the skew does not turn into an island."""
    S = outline_slab(horn=0.0, stub=0.0)
    V = S.V.copy()
    V[V[:, 0] < 0, 0] -= 0.003 * np.sin(3 * V[V[:, 0] < 0, 2]) ** 2
    T = SY.Surface(V, S.T, S.ev)
    fld = SY.field(T)
    nx, ny, _nz = fld["noise_axes"]
    assert nx > 2 * ny and nx >= 0.25 * 0.003
    assert SY.islands(T, fld) == []


@pytest.mark.parametrize("engine", ["numpy", "auto"])
def test_meshes_with_no_surface_give_no_plane_no_pieces_no_islands(engine):
    """Points without faces, and faces without area (all on one line): no plane (mode 'none'),
    no pieces, an empty field and no islands - quickly, without building a search grid over
    nothing."""
    V = np.array([[0.0, 0.0, 0.0], [0.1, 0.0, 0.0], [0.2, 0.0, 0.0], [0.3, 0.0, 0.0]])
    for T in (np.zeros((0, 3), np.int64), np.array([[0, 1, 2], [1, 2, 3]])):
        S = SY.Surface(V, T, engine=engine)
        pl = SY.fit_plane(S)
        assert pl["mode"] == "none" and pl["matched_share"] == 0.0
        assert SY.shells(S) == []
        fld = SY.field(S, 40000)
        assert len(fld["samples"]) == 0 and fld["noise"] == 0.0 and len(fld["vf"]) == S.n
        assert SY.islands(S, fld) == [] and SY.islands(S) == []


@pytest.mark.skipif(not HAVE_BVH, reason="mathutils (Blender) is not available to compare with")
def test_numpy_engine_answers_as_blenders_bvh():
    """The numpy grid engine and mathutils' BVH give the same nearest points, first ray hits and
    ray crossings, and the whole chain (plane, field, islands) the same answer on a toy."""
    small = dict(n=180, layers=8)
    a, b = outline_slab(engine="numpy", **small), outline_slab(engine="bvh", **small)
    rng = np.random.default_rng(5)
    Q = a.V[rng.choice(a.n, 400, replace=False)] * [-1, 1, 1] + rng.normal(0, 0.05, (400, 3))
    _pa, ta, da = a.engine.nearest(Q)
    _pb, tb, db = b.engine.nearest(Q)
    assert np.allclose(da, db, atol=1e-5 * a.size)
    D = rng.normal(0, 1, (400, 3))
    D /= np.linalg.norm(D, axis=1, keepdims=True)
    ra, rb = a.engine.ray_first(Q, D, 0.5), b.engine.ray_first(Q, D, 0.5)
    assert np.array_equal(np.isfinite(ra), np.isfinite(rb)) and np.allclose(ra[np.isfinite(ra)], rb[np.isfinite(rb)],
                                                                             atol=1e-5 * a.size)
    assert np.array_equal(a.engine.ray_crossings(Q[:60], D[:60]), b.engine.ray_crossings(Q[:60], D[:60]))
    pa, pb = SY.fit_plane(a), SY.fit_plane(b)
    e_ref = math.sqrt(a.area / SY.EXPORT_QUADS)                  # (a flat cost: the same to the search's step)
    assert abs(pa["x0"] - pb["x0"]) <= SY.PLANE_FINE * e_ref and abs(pa["matched_share"] - pb["matched_share"]) < 0.01
    fa, fb = SY.field(a, plane=pb), SY.field(b, plane=pb)
    assert np.allclose(fa["d"], fb["d"], atol=1e-5 * a.size)
    ia, ib = SY.islands(a, fa), SY.islands(b, fb)
    def key(isls):
        return [(i["side"], i["cls"], i["verts"].tolist()) for i in isls]
    assert key(ia) == key(ib)


# ----------------------------------------------------------------------------- Blender part: zoo bodies

def zoo_body(key, variant=""):
    """A zoo body (tests/zoo_baseline.py's list) in a variant: '' plain, '+ai', '+ain'."""
    pytest.importorskip("bpy")
    import zoo_baseline as zb
    zb._setup(HERE.parent)
    _key, gen, kw = {b[0]: b for b in zb.BODIES + zb.BODIES_V2}[key]
    return zb.generator(gen)(**kw, **{"": {}, "+ai": zb.AI, "+ain": zb.AIN}[variant])


def zoo_mirror_off(S, info, name):
    """The zoo's own mirror-off vertices of a part (bodies_zoo._mirror_share): its mirror image
    across x = 0 lies farther than max(1.5 voxels, a quarter of the local radius) from the
    surface."""
    import bodies_zoo as Z
    e = info["appendages"][name]
    idx = np.nonzero(info["truth"] == info["labels"].index(name))[0]
    d = S.engine.nearest(S.V[idx] * [-1.0, 1.0, 1.0])[2]
    r_loc = Z._seg_project(S.V[idx], e["path"])[0] if e.get("path") is not None else np.full(len(idx), 0.08)
    cap = 0.5 * float(e.get("thickness") or 0.0) or 0.08
    return idx[d > np.maximum(1.5 * info["voxel"], 0.25 * np.minimum(r_loc, cap))]


@pytest.mark.parametrize("key, variant, part, cls", [
    ("shoulder_pauldron", "", "pauldron_l", "add-on"),
    ("one_wing_bat", "+ai", "wing_l", "add-on"),
    ("horns_asym", "+ain", "horn_l", "differ"),
    ("horns_asym", "", "horn_r", "differ"),
    ("ponytail_side", "+ain", "ponytail", "off-centre"),
    ("naga", "+ai", "snake", "off-centre"),
    ("pouch_small", "+ain", "pouch_l", "add-on"),
    ("held_staff", "", "staff_r", "loose"),
])
def test_zoo_parts_a_mirror_would_damage_are_islands_of_their_class(key, variant, part, cls):
    """Recall: the islands cover at least 80% of the zoo's mirror-off vertices of every part a
    mirror would copy or delete, and the part's island has the plan's class (an add-on on one
    side, a pair that differs, off-centre on the middle, a loose piece)."""
    ob, info = zoo_body(key, variant)
    S = SY.Surface.from_mesh(ob.data)
    isl = SY.islands(S, SY.field(S, 40000))
    prot = np.zeros(S.n, bool)
    for i in isl:
        prot[i["verts"]] = True
    off = zoo_mirror_off(S, info, part)
    assert len(off) and prot[off].mean() >= 0.8, prot[off].mean()
    lab = info["truth"] == info["labels"].index(part)
    mine = max(isl, key=lambda i: lab[i["verts"]].sum())
    assert mine["cls"] == cls and mine["significant"], (mine["cls"], mine["words"])


def test_zoo_raised_arm_is_a_posed_pair():
    """One arm raised 20 cm: two islands, the arms, each the other's counterpart, of the same
    shape in another pose - posed (the chosen side may win for both)."""
    ob, info = zoo_body("humanoid_raised_arm", "+ai")
    S = SY.Surface.from_mesh(ob.data)
    isl = SY.islands(S, SY.field(S, 40000))
    arms = {n: max(isl, key=lambda i: (info["truth"][i["verts"]] == info["labels"].index(n)).sum())
            for n in ("arm_l", "arm_r")}
    a, b = arms["arm_l"], arms["arm_r"]
    assert a is not b and a["cls"] == b["cls"] == "posed"
    assert isl[a["counterpart"]] is b and isl[b["counterpart"]] is a


@pytest.mark.parametrize("key, variant", [("dorsal_fin", "+ain"), ("dorsal_fin_quadruped", ""), ("four_arms", "+ai"),
                                          ("bat_wings_shells", "+ain"), ("tail_spikes", "")])
def test_zoo_bodies_that_match_have_no_false_protection(key, variant):
    """False protection: on bodies whose parts are pairs or centred, the significant islands
    cover under 2% of the surface whose mirror image matches (the zoo's own tolerance). The
    dorsal fin, its own mirror image, gives no island (on +ain only faint ones, where the skew
    taken out was a few millimetres off: never significant, and on under a tenth of the fin);
    a loose one-sided shell is an island of class 'loose' (it is not matched: it is no false
    protection)."""
    ob, info = zoo_body(key, variant)
    S = SY.Surface.from_mesh(ob.data)
    fld = SY.field(S, 40000)
    isl = SY.islands(S, fld)
    d = S.engine.nearest(S.V * [-1.0, 1.0, 1.0])[2]
    matched = d <= 1.5 * info["voxel"]
    sig = np.zeros(S.n, bool)
    for i in isl:
        if i["significant"]:
            sig[i["verts"]] = True
    assert S.VA[sig & matched].sum() < 0.02 * S.area, S.VA[sig & matched].sum() / S.area
    if key.startswith("dorsal_fin"):
        assert [i for i in isl if not i["faint"]] == []
        fin = info["truth"] == info["labels"].index("fin")
        on = np.zeros(S.n, bool)
        for i in isl:
            on[i["verts"]] = True
        assert S.VA[fin & on].sum() < 0.1 * S.VA[fin].sum()
    if key == "bat_wings_shells":
        kinds = [(s["kind"], s["mirror"]) for s in fld["shells"][1:]]
        assert sorted(kinds) == [("buried", "self"), ("loose", "one-sided")], kinds
        assert [i["cls"] for i in isl if not i["faint"]] == ["loose"]


def test_zoo_halo_is_a_loose_shell_that_mirrors_onto_itself():
    """held_staff: the staff is a separate piece through the fist (crossing, one-sided: it never
    passes through the mirror) and the halo a loose piece over the head that is its own mirror
    image - no island, nothing to protect."""
    ob, info = zoo_body("held_staff")
    S = SY.Surface.from_mesh(ob.data)
    sh = SY.shells(S)
    got = {info["labels"][int(np.bincount(info["truth"][s["verts"]]).argmax())]: (s["kind"], s["mirror"])
           for s in sh[1:]}
    assert got == {"staff_r": ("crossing", "one-sided"), "halo": ("loose", "self")}, got


def _placed(S, how):
    """The surface moved along x: by a number of metres, or 'bbox' (centred on its box along x, as
    the product's assemble step places a body). Returns (surface, where the built plane is now)."""
    dx = -0.5 * float(S.V[:, 0].min() + S.V[:, 0].max()) if how == "bbox" else float(how)
    return SY.Surface(S.V + [dx, 0.0, 0.0], S.T, S.ev), dx


def _plane_x(x0):
    return {"x0": x0, "yaw": 0.0, "pivot_y": 0.0, "matrix": SY._plane_matrix(x0, 0.0, 0.0).tolist()}


@pytest.mark.parametrize("key", ["four_arms", "chibi", "shoulder_pauldron"])
def test_plane_lands_between_the_two_sides_of_an_ai_skew_wherever_the_body_is(key):
    """+ain: the body built symmetric about x = 0, then skewed: a point and its mirror image move
    the same way along x (median 3 mm, at most 4), some of the body one way, some the other. The
    median of the mirror distances sits on one of the skew's two ways (about 3 mm off, where the
    old plane landed); the fit lands between them, within 3 noise floors of the plane the body
    was built about (twice the offset: the mirror image's move), and does not turn. The same
    body moved 2 mm, 3.3 mm the other way, or centred on its box as the product places it: the
    fit moves with it (to a tenth of a noise floor) - nothing pulls it to x = 0.
    density.mirror_plane gives the same offset, and the whole fit with_yaw."""
    pytest.importorskip("bpy")
    import bodies_zoo as Z
    from forge_bpy import density
    ob, _info = zoo_body(key, "+ain")
    S0 = SY.Surface.from_mesh(ob.data)
    noise = SY.field(S0, 40000, _plane_x(0.0))["noise"]
    errs = []
    for how in (0.0, 0.002, -0.0033, "bbox"):
        S, true = _placed(S0, how)
        pl = SY.fit_plane(S)
        err = pl["x0"] - true
        assert abs(err) <= 0.5 * Z.SKEW and abs(math.degrees(pl["yaw"])) < 0.1, (how, err, math.degrees(pl["yaw"]))
        assert 2 * abs(err) <= SY.NOISE_TIMES * noise, (how, err, noise)
        errs.append(err)
    assert max(errs) - min(errs) < 0.1 * noise, (errs, noise)
    pl = SY.fit_plane(S0)
    assert density.mirror_plane(ob.data) == pl["x0"]
    full = density.mirror_plane(ob.data, with_yaw=True)
    assert full["x0"] == pl["x0"] and full["yaw"] == pl["yaw"] and full["mode"] == "mirror"


def test_zoo_body_placed_far_off_its_middle_has_no_plane_and_says_why():
    """A body holding a sword out to one side, centred on its box as the product's assemble step
    places it: its own plane lies about 40 cm off x = 0, beyond the search (3% of its size). No
    plane is found (mode 'none'), the reason says a plane beyond the search matches, and there
    are no islands - nothing is measured across a plane that is not there."""
    ob, _info = zoo_body("weapon_in_hand")
    S, true = _placed(SY.Surface.from_mesh(ob.data), "bbox")
    assert true > 0.3, true
    pl = SY.fit_plane(S)
    assert pl["mode"] == "none" and "placed far off its own middle" in pl["why"], pl["why"]
    assert SY.islands(S, SY.field(S, 40000, pl)) == []


@pytest.mark.parametrize("key, variant", [("dorsal_fin", "+ain"), ("dorsal_fin_quadruped", "+ain"), ("chibi", "+ain"),
                                          ("one_wing_bat", "+ain"), ("horns_asym", "+ain"), ("naga", "+ain")])
def test_zoo_islands_do_not_depend_on_where_the_body_is_placed(key, variant):
    """The same body moved 2 mm along x, and centred on its box as the product's assemble step
    places it (the plane it was built about then lies 0.1-4 mm off x = 0): the same islands -
    vertices, sides, classes, significance - as where the zoo built it, and the significant
    ones cover under 2% of the surface whose mirror image matches. The dorsal fin, its own
    mirror image, gives no island at any placement (on +ain only faint ones)."""
    ob, info = zoo_body(key, variant)
    S0 = SY.Surface.from_mesh(ob.data)
    ref = SY.islands(S0, SY.field(S0, 40000))
    d = S0.engine.nearest(S0.V * [-1.0, 1.0, 1.0])[2]
    one = np.zeros(S0.n, bool)
    for n, e in info["appendages"].items():
        if e["symmetry"] in ("one-sided", "pair_asym", "centre_asym"):
            one |= info["truth"] == info["labels"].index(n)
    matched = (d <= 1.5 * info["voxel"]) & ~one
    for how in (0.002, "bbox"):
        S, _true = _placed(S0, how)
        got = SY.islands(S, SY.field(S, 40000))
        assert [(i["side"], i["cls"], i["significant"], i["faint"]) for i in got] == \
            [(i["side"], i["cls"], i["significant"], i["faint"]) for i in ref], how
        for i, j in zip(got, ref):
            both = len(np.intersect1d(i["verts"], j["verts"]))
            assert both >= 0.97 * max(len(i["verts"]), len(j["verts"])), (how, both, len(i["verts"]), len(j["verts"]))
        sig = np.zeros(S.n, bool)
        for i in got:
            sig[i["verts"]] |= i["significant"]
        assert S.VA[sig & matched].sum() < 0.02 * S.area, (how, S.VA[sig & matched].sum() / S.area)
        if key.startswith("dorsal_fin"):
            assert [i for i in got if not i["faint"]] == [], how


def test_zoo_islands_do_not_change_with_scale_or_a_small_turn():
    """The same zoo body at x0.01, at x100 and turned 3 degrees about the vertical: the plane
    follows the turn, and the islands (vertices, sides, classes, significance) stay the same."""
    pytest.importorskip("bpy")
    from mathutils import Matrix
    ob, _info = zoo_body("shoulder_pauldron", "+ai")
    me = ob.data
    S = SY.Surface.from_mesh(me)
    ref = SY.islands(S, SY.field(S, 40000))
    for M, yaw in ((Matrix.Scale(0.01, 4), 0.0), (Matrix.Scale(100.0, 4), 0.0),
                   (Matrix.Rotation(math.radians(3.0), 4, "Z"), 3.0)):
        m2 = me.copy()
        m2.transform(M)
        T = SY.Surface.from_mesh(m2)
        fld = SY.field(T, 40000)
        assert abs(math.degrees(fld["plane"]["yaw"]) - yaw) < 0.05
        got = SY.islands(T, fld)
        assert [(i["side"], i["cls"], i["significant"]) for i in got] == \
            [(i["side"], i["cls"], i["significant"]) for i in ref]
        for i, j in zip(got, ref):
            both = len(np.intersect1d(i["verts"], j["verts"]))
            assert both >= 0.97 * max(len(i["verts"]), len(j["verts"])), (both, len(i["verts"]), len(j["verts"]))


def test_speed_on_an_80k_vertex_body():
    """Plane, shells, field and islands on the zoo's largest body (the dragon, 84k vertices)
    take under 3 s of processor time."""
    import time
    ob, _info = zoo_body("dragon", "+ai")
    assert len(ob.data.vertices) >= 80_000
    t = time.process_time()
    S = SY.Surface.from_mesh(ob.data)
    SY.islands(S, SY.field(S, 40000))
    assert time.process_time() - t < 3.0, time.process_time() - t


def _turned(S, degrees):
    a = math.radians(degrees)
    R = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
    return SY.Surface(S.V @ R.T, S.T, S.ev)


@pytest.mark.parametrize("key, variant, part, degrees", [("quadruped_shells", "+ai", "tail", (0.2, 0.5, 1.0)),
                                                          ("naga", "+ain", "snake", (0.5, 1.0)),
                                                          ("dragon", "+ai", None, (0.1, 0.2))])
def test_zoo_small_turn_is_found_on_a_body_with_an_off_centre_part(key, variant, part, degrees):
    """A body with a part off the middle (a tail swept to one side, a snake's coil), or a long
    body (the dragon, 2.5 m), turned only a few tenths of a degree to 1 degree about the
    vertical: a long body's ends then move by millimetres, many noise floors. Under the unturned
    plane the turn's error reads as noise and widens that plane's own noise floor, so each plane
    is judged at the stricter of their two noise levels (not at the keep tolerance, half a quad
    edge, which hardly sees a few millimetres): the turn is found (within 0.05 degree), the
    islands still cover at least 80% of the part's mirror-off vertices (measured on the body set
    straight, same vertices), the significant islands have the same classes as on the body set
    straight, and on the dragon none appear. (The +ain coil's turn under 0.5 degree moves the
    ends less than its noise level, 20 mm: it is not found, and no island comes of it.)"""
    ob, info = zoo_body(key, variant)
    S = SY.Surface.from_mesh(ob.data)
    off = zoo_mirror_off(S, info, part) if part else None
    ref = sorted(i["cls"] for i in SY.islands(S, SY.field(S, 40000)) if i["significant"])
    for deg in degrees:
        T = _turned(S, deg)
        fld = SY.field(T, 40000)
        assert abs(math.degrees(fld["plane"]["yaw"]) - deg) < 0.05, (deg, math.degrees(fld["plane"]["yaw"]))
        isl = SY.islands(T, fld)
        prot = np.zeros(T.n, bool)
        for i in isl:
            prot[i["verts"]] = True
        if part:
            assert prot[off].mean() >= 0.8, (deg, prot[off].mean())
        assert sorted(i["cls"] for i in isl if i["significant"]) == ref, deg


def _bump(S, centre_mask, height, radius=0.06):
    """The surface with a one-sided bump (a cos^2 profile `radius` wide, `height` high) pushed
    out along the normals around the outermost (largest x) vertex of centre_mask; and the
    bump's core (where it is over half its height)."""
    c = S.V[centre_mask][np.argmax(S.V[centre_mask][:, 0])]
    n0 = S.VN[np.argmin(np.linalg.norm(S.V - c, axis=1))]
    r = np.linalg.norm(S.V - c, axis=1)
    w = np.where((r < radius) & ((S.VN @ n0) > 0.3), np.cos(0.5 * math.pi * r / radius) ** 2, 0.0)
    return SY.Surface(S.V + (height * w)[:, None] * S.VN, S.T, S.ev), w > 0.5


def test_ain_one_sided_bump_on_a_side_facing_surface_is_protected():
    """+ain humanoid: its sides shifted 2-4 mm against each other (most of it shows across the
    plane, on surfaces facing sideways), plus a one-sided bump 6 cm across and 16 mm high.
    On the left flank it is a significant island. On the outer left thigh, where the skew
    shifts the sides the other way by about half the bump (the bump is about 8 mm off its
    mirror image there, under the noise floor's level for sideways surfaces), it is still kept
    as modelled: a faint island, found once the skew is taken out (never significant). The
    significant islands elsewhere cover under 2% of the surface."""
    pytest.importorskip("bpy")
    import bodies_zoo as Z
    import zoo_baseline as zb
    zb._setup(HERE.parent)
    ob, _info = Z.compose("plainhum", "humanoid", [], 0.008, **zb.AIN)
    S = SY.Surface.from_mesh(ob.data)
    V = S.V
    side = (np.abs(V[:, 1]) < 0.03) & (V[:, 0] > 0)
    for where, band in (("flank", (1.0, 1.1)), ("thigh", (0.6, 0.7))):
        T, core = _bump(S, side & (V[:, 2] > band[0]) & (V[:, 2] < band[1]), 0.016)
        isl = SY.islands(T, SY.field(T, 40000))
        prot, sig = np.zeros(T.n, bool), np.zeros(T.n, bool)
        for i in isl:
            prot[i["verts"]] = True
            sig[i["verts"]] |= i["significant"]
        c = T.V[core].mean(0)                       # (the bump and the footprint of its mirror image)
        near = np.minimum(np.linalg.norm(T.V - c, axis=1), np.linalg.norm(T.V - c * [-1.0, 1.0, 1.0], axis=1)) < 0.12
        assert T.VA[sig & ~near].sum() < 0.02 * T.area, (where, T.VA[sig & ~near].sum() / T.area)
        if where == "flank":
            assert sig[core].mean() >= 0.5, sig[core].mean()
        else:
            assert prot[core].mean() >= 0.8, prot[core].mean()
