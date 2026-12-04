"""Vehicle Step 4 (design 6.1, HS2): a generated car made game-ready from its crumpled skin.

A generated car arrives as one noisy skin of millions of triangles: hundreds of texture shells,
holes, double walls, an inside, windows, grille and lights melted into the same surface, the
wheels sometimes melted into the body. There are no clean panels to find, so it is rebuilt in
stages, each checked before it is kept:

1. Clean skin: the outer skin is made again as one closed surface from a signed distance grid
   whose voxel is one outline pixel (PIXELS across the model): holes close, broken edges,
   loose bits and double walls go. A part the closed surface lost outside it (an open sheet: a
   spoiler, a mirror's shell) is made again as a thin solid one voxel thick on each side. What
   lies deep inside the skin is the inside: it goes with 'Player gets in' off, and is made into
   its own closed piece with it on. Grooves narrower than half a target edge are closed (a
   closing of the grid): they only make thin triangles; the bakes bring them back.
2. Wheels: every round shape standing on the ground (a tyre's lower arc within ROUND of its
   radius of a circle, about an axis across the car) is cut out of the skin as its own piece,
   its pivot at the wheel centre and its spin axis across the car.
3. The budget is shared by the area seen from outside (what is never seen gets little). The
   body and wheels are first reduced together (the shape decides where triangles go, so the
   wheels' spokes are not starved); when that fails a check, each piece is reduced to its own
   share of the area seen. A reduction is Blender's collapse to a few times the target, then
   Forge's guarded collapse (no corner under SLIVER_DEG made), then thin triangles are mended
   by flips, snaps and collapses that each move the surface less than MEND target edges, and
   the last few on rods and knots thinner than a target edge are pinched (unknot).
4. Hard edges (SHARP_DEG and more) are sharp and seam; normals are weighted by face area and
   corner angle.

Every stage is checked before it is kept: a closed surface with no edge of three faces, the
outline from 8 views within OUTLINE_PX pixels (p99) of the original's, the surface within
SURFACE target edges (p99), no corner under SLIVER_DEG, at most THIN_SHARE_MAX of the model's
triangles on curves with one under GUARD_DEG, the triangles within BUDGET_TOL of the budget. A
stage that fails says what and where in plain words, and nothing of the run is written: the
mesh stays as it was.

Panel lines, grille, badges and lights come back in the detail and colour bakes (Steps 6 and 7)
from the original model, which stays untouched.

All work is done in the model's unit frame (its bounding box centre, its largest extent 1): the
same model at any scale gives the same result. Blender does the grids, its collapse, the
manifold booleans and the BVH trees, always on its own thread; the rest runs on a worker thread
that Stop ends at its next look.
"""
from __future__ import annotations

import math
import time

import numpy as np

from . import hardsurf as H
from .hardsurf import (EQ_TRI, FLAT_DEG, GUARD_DEG, OUTLINE_PX, PIXELS, SHARP_DEG, SLIVER_DEG, SURFACE, Frame,
                       Result, Topo, Stopped, _compact, _cross_area, _on_main, _tick, corner_angles)

__all__ = ["Car", "Stopped", "car_steps", "rebuild_car", "find_wheels", "mend"]

# ---------------------------------------------------------------------------------- thresholds
VOXEL_PX = 1.0         # the clean skin's voxel, in outline pixels (PIXELS across the model)
BAND = 3               # half width of the distance grids' narrow band, in voxels
LOST = 2.0             # a source face further than this many voxels off the first skin was lost by it
SHEET_VOXELS = 1.0     # ... lost outside it (an open sheet): made again this many voxels thick each side
CLOSE = 0.25           # grooves narrower than twice this many target edges are closed (P2.8: slivers)
CHIP_PX = 2.0          # a loose bit under this many outline pixels across is dropped
CAP_SHARE = 0.5        # an open border is a hole (capped for the grid) when a cap over it is smaller
                       # than this share of its shell's area; a larger one is an open sheet's edge
                       # (half a sphere, a dish, is a sheet: its cap is half its area)
CONTACT = 0.01         # a tyre stands within this share of the model size of the ground
ROUND = 0.02           # a wheel's tread lies within this share of its radius of a circle (rms) ...
ROUND_ARC = 120.0      # ... over this many degrees of its lower arc
WHEEL_MIN = 0.02       # a wheel's radius is at least this share of the model size ...
WHEEL_MAX = 0.25       # ... and at most this share
WHEEL_GAP = 1.5        # the cut round a wheel lies this many voxels outside its tread
WHEEL_SIDES = 64       # the cut is a round of this many sides
ROUND_VOXELS = 2.0     # a wheel turned is held to the surface gate, never finer than this many
                       # voxels: the skin rounds a sharp edge (a rim's lip, the tread's shoulder)
                       # by up to a voxel, differently at each angle to its grid, so the same edge
                       # turned a quarter can lie up to two voxels from where it was
TREAD = 0.8            # a wheel's tyre lies beyond this share of its radius from its axis (its rim
                       # and spokes within: a 35-series tyre's rim is three quarters of its radius)
SEED_X = 4.0           # a piece is first collapsed by Blender to this many times its share
MEND = 0.5 * SURFACE   # a mend moves the surface at most this many target edges (half the gate)
FOLD_DEG = 60.0        # a mend turning a face more than this folds the surface
THIN_SHARE_MAX = 0.01  # at most this share of the model's triangles on curves with a corner under
                       # GUARD_DEG (P14.4: 15 degrees on curves, where normals vary; 8 everywhere).
                       # A share of the whole model, as the budget is: a piece of a few hundred
                       # triangles would fail it on its first few
BUDGET_TOL = 0.10      # the whole model's triangles within this share of the budget
INSIDE_SCALE = 2.0     # what is never seen gets at least this many times the target edge
OUTLINE_MAX = 2.0      # the most the clean skin's outline may move anywhere, pixels: its voxel and one
                       # pixel of rounding (the p99 gate is OUTLINE_PX); grooves are closed no wider.
                       # The reduced model's may move further by what the surface gate lets the
                       # surface move: SURFACE target edges
SEEN_DIRS = 64         # directions the model is looked at from, for the budget shares
NAMES = ("body", "inside")
RUNGS = ("together", "by area seen")   # how the seen pieces share the budget, in the order tried


# ---------------------------------------------------------------------------------- mending

def _angles(P: np.ndarray) -> np.ndarray:
    """Corner angles (k, 3) in degrees of triangles given by their points P (k, 3, 3)."""
    out = np.empty(P.shape[:2])
    for k in range(3):
        u = P[:, (k + 1) % 3] - P[:, k]
        w = P[:, (k + 2) % 3] - P[:, k]
        out[:, k] = np.degrees(np.arctan2(np.linalg.norm(H.cross3(u, w), axis=1), (u * w).sum(1)))
    return out


def _normals(P: np.ndarray):
    c = H.cross3(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    a = np.linalg.norm(c, axis=1)
    return c / np.where(a > 0, a, 1.0)[:, None], 0.5 * a


class _Mesh:
    """A triangle mesh being mended: faces F (dead rows -1), each point's faces (as the pass
    began; a point whose faces changed is locked for the rest of the pass)."""

    def __init__(self, V, F):
        self.V = np.asarray(V, np.float64).copy()
        self.F = np.asarray(F, np.int64).copy()
        self.index()

    def index(self) -> None:
        live = np.flatnonzero(self.F[:, 0] >= 0)
        vf = self.F[live].ravel()
        o = np.argsort(vf, kind="stable")
        self.vf = live[o // 3]
        self.ptr = np.searchsorted(vf[o], np.arange(len(self.V) + 1))
        self.lock = np.zeros(len(self.V), bool)

    def faces(self, v: int) -> list:
        return [f for f in self.vf[self.ptr[v]:self.ptr[v + 1]].tolist() if self.F[f, 0] >= 0]

    def ring(self, v: int) -> set:
        out = set()
        for f in self.faces(v):
            out.update(self.F[f].tolist())
        out.discard(v)
        return out


def _try_collapse(M: _Mesh, u: int, v: int, move: float, cosf: float, eps: float, mid: bool = False):
    """Half-edge collapse u -> v (no point moves) or, with `mid`, both into the middle of the edge
    (a short edge between two turns of the surface): (new local min corner, changes) or None."""
    Fu = M.faces(u)
    both = [f for f in Fu if v in M.F[f].tolist()]
    if len(both) != 2:
        return None
    ru, rv = M.ring(u), M.ring(v)
    opp = set()
    for f in both:
        opp.update(x for x in M.F[f].tolist() if x != u and x != v)
    if ru & rv != opp:
        return None                                  # (the link condition)
    # u must be inside the surface: every edge at u has two faces
    cnt: dict = {}
    for f in Fu:
        for x in M.F[f].tolist():
            if x != u:
                cnt[x] = cnt.get(x, 0) + 1
    if any(c != 2 for c in cnt.values()):
        return None
    keep = [f for f in Fu if f not in both]
    if mid:
        keep += [f for f in M.faces(v) if f not in both]
    if not keep:
        return None
    Fo = M.F[keep]
    Fn = np.where(Fo == u, v, Fo)
    pv = 0.5 * (M.V[u] + M.V[v]) if mid else M.V[v]
    Po = M.V[Fo]
    Pn = M.V[Fn]
    Pn[Fn == v] = pv
    no, _ao = _normals(Po)
    nn, an = _normals(Pn)
    if (an <= eps).any() or ((nn * no).sum(1) < cosf).any():
        return None
    # how far the surface moves: the old point off each new face it went into
    gone = np.where((Fo == u).any(1), u, v)
    if np.abs((nn * (M.V[gone] - pv)).sum(1)).max() > move:
        return None
    old = min(_angles(M.V[M.F[list(set(Fu) | (set(M.faces(v)) if mid else set()))]]).min(), 180.0)
    new = _angles(Pn).min()
    if new <= old + 1e-9:
        return None
    return new, ("collapse", u, v, keep, Fn, both, pv if mid else None)


def _opposite(M: _Mesh, a: int, b: int):
    """The two faces on edge a-b, oriented (a, b, c) and (b, a, d): (f1, c, f2, d) or None."""
    fs = [f for f in M.faces(a) if b in M.F[f].tolist()]
    if len(fs) != 2:
        return None
    out = []
    for f in fs:
        t = M.F[f].tolist()
        i = t.index(a)
        if t[(i + 1) % 3] == b:
            out.append(("ab", f, t[(i + 2) % 3]))
        else:
            out.append(("ba", f, t[(i + 1) % 3]))
    kinds = {k for k, _f, _x in out}
    if kinds != {"ab", "ba"}:
        return None
    f1, c = next((f, x) for k, f, x in out if k == "ab")
    f2, d = next((f, x) for k, f, x in out if k == "ba")
    if c == d:
        return None
    return f1, c, f2, d


def _try_flip(M: _Mesh, a: int, b: int, move: float, cosf: float, eps: float, snap: bool):
    """Flip edge a-b to c-d; with `snap`, c also moves onto a-b (a thin cap lying along it)."""
    o = _opposite(M, a, b)
    if o is None:
        return None
    f1, c, f2, d = o
    if d in M.ring(c):
        return None
    P = M.V
    pc = P[c]
    if snap:
        ab = P[b] - P[a]
        t = float(np.clip(((pc - P[a]) @ ab) / max(ab @ ab, 1e-300), 0.05, 0.95))
        pc = P[a] + t * ab
        if np.linalg.norm(pc - P[c]) > move:
            return None
    else:
        if H._seg_gap(P[[a]], P[[b]], P[[c]], P[[d]])[0] > move:
            return None
    new = np.array([[a, d, c], [d, b, c]])
    Pn = P[new].copy()
    Pn[:, 2] = pc
    nn, an = _normals(Pn)
    old_f = [f1, f2]
    no, ao = _normals(P[M.F[old_f]])
    ref = H._unit((no * ao[:, None]).sum(0, keepdims=True))[0] if not snap else no[1]
    if (an <= eps).any() or (nn @ ref < cosf).any():
        return None
    around = []
    if snap:
        around = [f for f in M.faces(c) if f != f1]
        Fa = M.F[around]
        Pa = P[Fa].copy()
        Pa[Fa == c] = pc
        na, aa = _normals(Pa)
        n0, _a0 = _normals(P[Fa])
        if len(around) and ((aa <= eps).any() or ((na * n0).sum(1) < cosf).any()):
            return None
    else:
        Pa = np.zeros((0, 3, 3))
    old = _angles(P[M.F[old_f + around]]).min()
    nw = min(_angles(Pn).min(), _angles(Pa).min() if len(Pa) else 180.0)
    if nw <= old + 1e-9:
        return None
    return nw, ("flip", f1, f2, new, c, pc if snap else None, around)


def _apply(M: _Mesh, op) -> None:
    if op[0] == "collapse":
        _k, u, v, keep, Fn, both, pv = op
        touched = set(M.F[keep].ravel().tolist()) | set(M.F[both].ravel().tolist())
        M.F[keep] = Fn
        M.F[both] = -1
        if pv is not None:
            M.V[v] = pv
    else:
        _k, f1, f2, new, c, pc, around = op
        touched = set(M.F[[f1, f2] + list(around)].ravel().tolist())
        M.F[f1], M.F[f2] = new[0], new[1]
        if pc is not None:
            M.V[c] = pc
    M.lock[list(touched)] = True


def mend(V, F, L: float, below: float = SLIVER_DEG, share: float = 0.0, rounds: int = 200, move=None):
    """Thin triangles mended in place (P2.8, P14.4): every triangle with a corner under `below`
    degrees (or, with `share`, until no more than that share of all triangles has one) gets
    the best of: a flip of one of its edges, a snap of its widest corner onto the edge across
    (a thin cap lying along an edge), or a collapse of one of its edges into an end or its middle. Each
    change must raise the smallest corner round it, turn no face more than FOLD_DEG and move
    the surface less than `move` (MEND target edges). A change that mends the triangle comes
    first, then one that keeps the triangle count (a flip or snap before a collapse), then the
    widest smallest corner. A thin triangle that no such change mends stays and is counted.
    Worst first, the same order in every run.

    Returns (points, triangles, counts) with unused points dropped."""
    M = _Mesh(V, F)
    move = MEND * L if move is None else float(move)
    cosf = math.cos(math.radians(FOLD_DEG))
    eps = 1e-10 * L * L
    done = {"flips": 0, "snaps": 0, "collapses": 0, "rounds": 0}
    for _r in range(rounds):
        _tick()
        live = np.flatnonzero(M.F[:, 0] >= 0)
        mn = np.round(_angles(M.V[M.F[live]]).min(1), 9)
        bad = mn < below
        if share > 0.0 and bad.sum() <= share * len(live):
            break
        if not bad.any():
            break
        order = live[bad][np.lexsort((live[bad], mn[bad]))]
        M.index()
        did = 0
        for f in order.tolist():
            if M.F[f, 0] < 0:
                continue
            t = M.F[f].tolist()
            if M.lock[t].any():
                continue
            P = M.V[t]
            ang = _angles(P[None])[0]
            best = None
            cands = []
            for k in range(3):
                a, b = t[(k + 1) % 3], t[(k + 2) % 3]          # the edge across corner k
                cands.append(("flip", a, b, False))
                if ang[k] > 90.0:
                    cands.append(("flip", a, b, True))
                cands.append(("collapse", a, b, False))
                cands.append(("collapse", b, a, False))
                cands.append(("collapse", a, b, True))
            for kind, a, b, snap in cands:
                # every point the change would touch must be free this round
                if kind == "collapse":
                    if M.lock[list(M.ring(a) | {a} | (M.ring(b) if snap else set()))].any():
                        continue
                    r = _try_collapse(M, a, b, move, cosf, eps, mid=snap)
                else:
                    o = _opposite(M, a, b)
                    if o is None:
                        continue
                    pts = {a, b, o[1], o[3]} | (M.ring(o[1]) if snap else set())
                    if M.lock[list(pts)].any():
                        continue
                    r = _try_flip(M, a, b, move, cosf, eps, snap)
                if r is None:
                    continue
                rank = (r[0] >= below, kind != "collapse", r[0])
                if best is None or rank[:2] > best[0][:2] or (rank[:2] == best[0][:2] and r[0] > best[0][2] + 1e-9):
                    best = (rank, r[1], kind, snap)
            if best is None:
                continue
            _apply(M, best[1])
            did += 1
            if best[2] == "collapse":
                done["collapses"] += 1
            elif best[3]:
                done["snaps"] += 1
            else:
                done["flips"] += 1
        done["rounds"] += 1
        if not did:
            break
    Fl = M.F[M.F[:, 0] >= 0]
    Vc, Fc = _compact(M.V, Fl)
    return Vc, Fc, done


def _fans(F, alive, w: int):
    """The faces round point w (alive ones), as closed fans: lists of faces, or None when an edge
    at w has more than two faces or one (not a clean surface)."""
    nxt, face = {}, {}
    for g in np.flatnonzero(alive & (F == w).any(1)).tolist():
        t = F[g].tolist()
        i = t.index(w)
        p, q = t[(i + 1) % 3], t[(i + 2) % 3]
        if p in nxt:
            return None
        nxt[p], face[p] = q, g
    if sorted(nxt) != sorted(nxt.values()):
        return None
    fans, seen = [], set()
    for start in sorted(nxt):
        if start in seen:
            continue
        fan, x = [], start
        while x not in seen:
            seen.add(x)
            fan.append(face[x])
            x = nxt[x]
        fans.append(fan)
    return fans


def _pinch(V, F, u: int, v: int, mid: bool, move: float, cosf: float, eps: float):
    """Collapse u -> v (or both into the middle) where the surface is a rod or knot too thin for
    a plain collapse (u and v share more neighbours than the two faces on the edge): faces laid
    back to back by it (the same corners, turned opposite ways) bound nothing and go, and a point
    where two fans of faces now meet is split, one point per fan (the rod is pinched to a point
    there; the surface stays closed). Made only when no face turns more than FOLD_DEG, the
    surface moves at most `move`, the smallest corner round it rises and the whole stays closed
    with no edge of three faces. Returns (points, triangles) or None."""
    inc_u = np.flatnonzero((F == u).any(1))
    inc_v = np.flatnonzero((F == v).any(1))
    both = np.intersect1d(inc_u, inc_v)
    if len(both) != 2:
        return None
    Fn = F.copy()
    Fn[Fn == u] = v
    alive = np.ones(len(F), bool)
    alive[both] = False
    near = np.union1d(inc_u, inc_v)
    near = near[alive[near]]
    pairs: dict = {}
    for g in near.tolist():
        pairs.setdefault(tuple(sorted(Fn[g].tolist())), []).append(g)
    touched = {v}
    for gs in pairs.values():
        if len(gs) == 1:
            continue
        a, b = Fn[gs[0]].tolist(), Fn[gs[1]].tolist()
        if len(gs) != 2 or b not in ([a[0], a[2], a[1]], [a[2], a[1], a[0]], [a[1], a[0], a[2]]):
            return None
        alive[gs] = False
        touched.update(a)
    V2 = np.asarray(V, np.float64).copy()
    pv = 0.5 * (V2[u] + V2[v]) if mid else V2[v].copy()
    V2[v] = pv
    extra = []
    for w in sorted(touched):
        fans = _fans(Fn, alive, w)
        if fans is None:
            return None
        for fan in fans[1:]:
            n = len(V2) + len(extra)
            extra.append(V2[w])
            for g in fan:
                Fn[g][Fn[g] == w] = n
    if extra:
        V2 = np.concatenate([V2, np.array(extra)])
    ch = near[alive[near]]
    if not len(ch):
        return None
    no, _ao = _normals(np.asarray(V, np.float64)[F[ch]])
    nn, an = _normals(V2[Fn[ch]])
    if (an <= eps).any() or ((nn * no).sum(1) < cosf).any():
        return None
    gone = [u, v] if mid else [u]
    for x in gone:
        on = (F[ch] == x).any(1)
        if on.any() and np.abs((nn[on] * (V[x] - V2[Fn[ch][on]][:, 0])).sum(1)).max() > move:
            return None
    old = _angles(np.asarray(V, np.float64)[F[np.concatenate([near, both])]]).min()
    if _angles(V2[Fn[ch]]).min() <= old + 1e-9:
        return None
    Fk = Fn[alive]
    if _open_and_broken(V2, Fk) != (0, 0):
        return None
    return V2, Fk


def unknot(V, F, L: float, move: float, rounds: int = 64):
    """The last thin triangles (a corner under SLIVER_DEG) that no flip, snap or plain collapse
    mends, on rods and knots thinner than a target edge: each, worst first, gets the first
    _pinch of its edges (the shortest first) that passes its checks. Returns (points,
    triangles, how many were made)."""
    V, F = np.asarray(V, np.float64), np.asarray(F, np.int64)
    cosf = math.cos(math.radians(FOLD_DEG))
    eps = 1e-10 * L * L
    done = 0
    for _r in range(rounds):
        _tick()
        ang = corner_angles(V, F)
        mn = np.round(ang.min(1), 9)
        bad = np.flatnonzero(mn < SLIVER_DEG)
        if not len(bad):
            break
        made = None
        for f in bad[np.lexsort((bad, mn[bad]))].tolist():
            t = F[f].tolist()
            el = [float(np.linalg.norm(V[t[(k + 1) % 3]] - V[t[k]])) for k in range(3)]
            for k in sorted(range(3), key=lambda k: (round(el[k] / L, 9), k)):
                a, b = t[k], t[(k + 1) % 3]
                for u, w, mid in ((a, b, False), (b, a, False), (a, b, True)):
                    made = _pinch(V, F, u, w, mid, move, cosf, eps)
                    if made is not None:
                        break
                if made is not None:
                    break
            if made is not None:
                break
        if made is None:
            break
        V, F = made
        done += 1
    V, F = _compact(V, F)
    return V, F, done


# ----------------------------------------------------------------------------- Blender's side

def _temp_object(name: str, V, F=None):
    """A temporary object of points V (and triangles F), linked to the scene. (Main thread.)"""
    import bpy
    V = np.asarray(V, np.float32).reshape(-1, 3)
    me = bpy.data.meshes.new(name)
    me.vertices.add(len(V))
    me.vertices.foreach_set("co", V.ravel())
    if F is not None and len(F):
        F = np.asarray(F, np.int32).reshape(-1, 3)
        me.loops.add(F.size)
        me.loops.foreach_set("vertex_index", F.ravel())
        me.polygons.add(len(F))
        me.polygons.foreach_set("loop_start", np.arange(0, F.size, 3, dtype=np.int32))
    me.update()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def _drop(*obs) -> None:
    import bpy
    for ob in obs:
        if ob is None:
            continue
        me = ob.data
        bpy.data.objects.remove(ob)
        if me is not None and me.users == 0:
            bpy.data.meshes.remove(me)


def _evaluated(ob, attr: str = ""):
    """(points, triangles, the float point attribute `attr` or None) of ob with its modifiers."""
    import bpy
    dg = bpy.context.evaluated_depsgraph_get()
    out = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    try:
        co, tr = H.read_arrays(out)
        val = None
        a = out.attributes.get(attr) if attr else None
        if a is not None:
            val = np.empty(len(out.vertices), np.float32)
            a.data.foreach_get("value", val)
    finally:
        bpy.data.meshes.remove(out)
    return co, tr, val


def _tree_of(name: str):
    import bpy
    ng = bpy.data.node_groups.new(name, "GeometryNodeTree")
    ng.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    return ng, ng.nodes.new("NodeGroupInput"), ng.nodes.new("NodeGroupOutput")


def _sdf_main(V, F, h: float, *, points=None, radius: float = 0.0, level: float = 0.0):
    """(Main thread.) The surface at distance `level` (outside: positive) of a signed distance
    grid of voxel h: of the mesh V, F (none when F is None), joined with balls of `radius` round
    `points`. Returns (points, triangles)."""
    import bpy
    band = int(math.ceil(abs(level) / h)) + BAND
    ob = _temp_object("forge_vh_src", V if F is not None else np.zeros((0, 3)), F)
    po = _temp_object("forge_vh_pts", points) if points is not None and len(points) else None
    ng, gi, go = _tree_of("forge_vh_sdf")
    try:
        N, Lk = ng.nodes, ng.links
        last = None
        if F is not None:
            sdf = N.new("GeometryNodeMeshToSDFGrid")
            sdf.inputs["Voxel Size"].default_value = h
            sdf.inputs["Band Width"].default_value = band
            Lk.new(gi.outputs[0], sdf.inputs["Mesh"])
            last = sdf.outputs[0]
        if po is not None:
            info = N.new("GeometryNodeObjectInfo")
            info.inputs["Object"].default_value = po
            m2p = N.new("GeometryNodeMeshToPoints")
            m2p.inputs["Radius"].default_value = radius
            Lk.new(info.outputs["Geometry"], m2p.inputs["Mesh"])
            p2s = N.new("GeometryNodePointsToSDFGrid")
            p2s.inputs["Radius"].default_value = radius
            p2s.inputs["Voxel Size"].default_value = h
            Lk.new(m2p.outputs["Points"], p2s.inputs["Points"])
            if last is None:
                last = p2s.outputs[0]
            else:
                un = N.new("GeometryNodeSDFGridBoolean")
                un.operation = "UNION"                    # (one many-input socket)
                Lk.new(last, un.inputs[1])
                Lk.new(p2s.outputs[0], un.inputs[1])
                last = un.outputs[0]
        if last is None:
            return np.zeros((0, 3)), np.zeros((0, 3), np.int64)
        g2m = N.new("GeometryNodeGridToMesh")
        g2m.inputs["Threshold"].default_value = level
        g2m.inputs["Adaptivity"].default_value = 0.0
        Lk.new(last, g2m.inputs["Grid"])
        Lk.new(g2m.outputs[0], go.inputs[0])
        mod = ob.modifiers.new("forge_vh", "NODES")
        mod.node_group = ng
        co, tr, _v = _evaluated(ob)
    finally:
        _drop(ob, po)
        bpy.data.node_groups.remove(ng)
    return co, tr


def _distance_main(P, Vs, Fs, h: float) -> np.ndarray:
    """(Main thread.) The signed distance (negative inside, held at BAND voxels beyond the band)
    of the closed mesh Vs, Fs at each point P, from its grid of voxel h."""
    import bpy
    at = _temp_object("forge_vh_at", P)
    sk = _temp_object("forge_vh_skin", Vs, Fs)
    ng, gi, go = _tree_of("forge_vh_dist")
    try:
        N, Lk = ng.nodes, ng.links
        info = N.new("GeometryNodeObjectInfo")
        info.inputs["Object"].default_value = sk
        sdf = N.new("GeometryNodeMeshToSDFGrid")
        sdf.inputs["Voxel Size"].default_value = h
        sdf.inputs["Band Width"].default_value = BAND
        Lk.new(info.outputs["Geometry"], sdf.inputs["Mesh"])
        smp = N.new("GeometryNodeSampleGrid")
        smp.data_type = "FLOAT"
        Lk.new(sdf.outputs[0], smp.inputs["Grid"])
        Lk.new(N.new("GeometryNodeInputPosition").outputs[0], smp.inputs["Position"])
        st = N.new("GeometryNodeStoreNamedAttribute")
        st.data_type = "FLOAT"
        st.domain = "POINT"
        st.inputs["Name"].default_value = "forge_vh_d"
        Lk.new(gi.outputs[0], st.inputs["Geometry"])
        Lk.new(smp.outputs[0], st.inputs["Value"])
        Lk.new(st.outputs[0], go.inputs[0])
        mod = at.modifiers.new("forge_vh", "NODES")
        mod.node_group = ng
        _co, _tr, val = _evaluated(at, "forge_vh_d")
    finally:
        _drop(at, sk)
        bpy.data.node_groups.remove(ng)
    if val is None or len(val) != len(P):
        raise RuntimeError("the distance grid could not be read")
    return val.astype(np.float64)


def _no_fins(V, F):
    """A boolean's result without its fins: where the cut grazed the surface it can leave a
    triangle twice, back to back (a sheet of no thickness, its edges shared by four faces). Copies
    of a triangle facing opposite ways cancel in pairs (the solid's volume does not change); what
    is left of them is kept once per copy facing the same way, which a plain doubled face leaves
    once. The points no face uses go too. Returns (points, triangles, how many faces went)."""
    V, F = np.asarray(V, np.float64), np.asarray(F, np.int64)
    if not len(F):
        return V, F, 0
    _u, inv, cnt = np.unique(np.sort(F, 1), axis=0, return_inverse=True, return_counts=True)
    inv = inv.ravel()
    if cnt.max() < 2:
        return V, F, 0
    a, b, c = F[:, 0], F[:, 1], F[:, 2]
    turn = np.sign((b - a) * (c - a) * (c - b))           # +1 / -1: which way the corners run
    net = np.zeros(len(cnt), np.int64)
    np.add.at(net, inv, turn)
    keep = cnt[inv] < 2
    for g in np.flatnonzero(cnt > 1):
        if net[g] == 0:
            continue
        same = np.flatnonzero((inv == g) & (turn == np.sign(net[g])))
        keep[same[0]] = True                    # a doubled face (no fin) is kept, once
    gone = int((~keep).sum())
    V2, F2 = _compact(V, F[keep])
    return V2, F2, gone


def _cut_main(V, F, cuts, shapes=None):
    """(Main thread.) Manifold booleans of the closed mesh V, F with the closed meshes `cuts` and
    `shapes` (per cut, a list of closed solids, joined; the cuts when None): (the mesh less all
    the cuts, [the mesh within each joined shape])."""
    skin = _temp_object("forge_vh_skin", V, F)
    cobs, parts = [], []
    try:
        for cv, cf in cuts:
            cobs.append(_temp_object("forge_vh_cut", cv, cf))
        sobs = cobs
        if shapes is not None:
            sobs = []
            for solids in shapes:
                obs = []
                for sv, sf in solids:
                    obs.append(_temp_object("forge_vh_shape", sv, sf))
                    parts.append(obs[-1])
                for o in obs[1:]:
                    m = obs[0].modifiers.new("forge_vh_join", "BOOLEAN")
                    m.operation = "UNION"
                    m.solver = "MANIFOLD"
                    m.object = o
                sobs.append(obs[0])
        for c in cobs:
            m = skin.modifiers.new("forge_vh_cut", "BOOLEAN")
            m.operation = "DIFFERENCE"
            m.solver = "MANIFOLD"
            m.object = c
        body = _evaluated(skin)[:2]
        skin.modifiers.clear()
        inner = []
        for c in sobs:
            m = skin.modifiers.new("forge_vh_cut", "BOOLEAN")
            m.operation = "INTERSECT"
            m.solver = "MANIFOLD"
            m.object = c
            inner.append(_evaluated(skin)[:2])
            skin.modifiers.remove(m)
    finally:
        _drop(skin, *cobs, *parts)
    return body, inner


# ----------------------------------------------------------------------------- small helpers

def _peak_mb() -> float:
    """The process's peak memory so far, in MB (0 where it cannot be read)."""
    import sys
    try:
        import resource
        r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return r / 2 ** 20 if sys.platform == "darwin" else r / 1024
    except Exception:                                    # noqa: BLE001  (Windows)
        pass
    try:
        import ctypes
        from ctypes import wintypes

        class _PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + \
                       [(k, ctypes.c_size_t) for k in ("PeakWorkingSetSize", "WorkingSetSize",
                                                       "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
                                                       "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage",
                                                       "PagefileUsage", "PeakPagefileUsage")]
        pmc = _PMC()
        pmc.cb = ctypes.sizeof(_PMC)
        ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
        return pmc.PeakWorkingSetSize / 2 ** 20
    except Exception:                                    # noqa: BLE001
        return 0.0


def _area(V, F) -> float:
    return float(_cross_area(V, F)[1].sum()) if len(F) else 0.0


def _volume(V, F) -> float:
    P = V[F]
    return float(np.einsum("ij,ij->i", P[:, 0], np.cross(P[:, 1], P[:, 2])).sum() / 6.0)


def _labelled_shells(F, n: int):
    """(shell label per face, the labels in a fixed order: by their smallest point)."""
    lab = H.shells(F, n)
    return lab, np.unique(lab)


def _caps(V, F, lab=None):
    """Caps over the holes of a skin: every open border that closes into a loop, capped by a fan
    from its middle, when the cap is under CAP_SHARE of its shell's area (a larger one is an
    open sheet's edge, left open). The caps only seal the distance grid (a hole wider than its
    band would let the outside in); the bakes bring what was behind them back. Returns (middle
    points, cap triangles indexing V then the middles, holes capped). lab: F's shell labels,
    when known."""
    F = np.asarray(F, np.int64)
    if not len(F):
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64), 0
    d = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    n = len(V)
    key = np.sort(d[:, 0] * n + d[:, 1])
    rev = d[:, 1] * n + d[:, 0]
    at = np.minimum(np.searchsorted(key, rev), len(key) - 1)
    open_ = d[key[at] != rev]                          # (no face has the edge the other way)
    del key, rev, at
    if not len(open_):
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64), 0
    # the loops: from each point, its one open edge on (a point with two is left alone)
    starts, cnt = np.unique(open_[:, 0], return_counts=True)
    single = set(starts[cnt == 1].tolist())
    nxt = {int(a): int(b) for a, b in open_.tolist() if a in single}
    if lab is None:
        lab, _ids = _labelled_shells(F, n)
    shell_of = np.full(n, -1, np.int64)
    shell_of[F.ravel()] = np.repeat(lab, 3)
    _N, A = _cross_area(V, F)
    sarea = np.bincount(lab, weights=A)
    seen = set()
    mids, tris = [], []
    for i, a0 in enumerate(sorted(nxt)):
        if i % 4096 == 0:
            _tick()
        if a0 in seen:
            continue
        loop = [a0]
        seen.add(a0)
        b = nxt.get(a0)
        while b is not None and b != a0 and b not in seen:
            loop.append(b)
            seen.add(b)
            b = nxt.get(b)
        if b != a0 or len(loop) < 3:
            continue                                   # (not a clean loop: left open)
        c = V[loop].mean(0)
        P = V[loop]
        Q = np.roll(P, -1, 0)
        cap = 0.5 * float(np.linalg.norm(np.cross(Q - c, P - c), axis=1).sum())
        if cap >= CAP_SHARE * sarea[shell_of[a0]]:
            continue
        m = n + len(mids)
        mids.append(c)
        tris += [[q, p, m] for p, q in zip(loop, loop[1:] + loop[:1])]
    if not mids:
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64), 0
    return np.array(mids), np.array(tris, np.int64), len(mids)


def _samples(V, F, step: float) -> np.ndarray:
    """Points over the triangles F no further than `step` apart: their corners and, on a
    triangle longer than `step`, a grid of points across it."""
    if not len(F):
        return np.zeros((0, 3))
    P = V[F]
    e = np.max([np.linalg.norm(P[:, k] - P[:, (k + 1) % 3], axis=1) for k in range(3)], axis=0)
    n = np.maximum(1, np.ceil(e / step)).astype(np.int64)
    out = [V[np.unique(F)]]
    for k in np.unique(n[n > 1]).tolist():
        B = np.array([(i / k, j / k, 1.0 - (i + j) / k) for i in range(k + 1) for j in range(k + 1 - i)])
        out.append(np.einsum("bk,fkd->fbd", B, P[n == k]).reshape(-1, 3))
    return np.concatenate(out)


def _face_samples(V, F, step: float):
    """Points over each triangle of F no further than `step` apart (its corners and, on a
    triangle longer than `step`, a grid across it), with the triangle each lies on."""
    if not len(F):
        return np.zeros((0, 3)), np.zeros(0, np.int64)
    P = V[F]
    e = np.max([np.linalg.norm(P[:, k] - P[:, (k + 1) % 3], axis=1) for k in range(3)], axis=0)
    n = np.maximum(1, np.ceil(e / step)).astype(np.int64)
    pts, fid = [], []
    for k in np.unique(n).tolist():
        m = np.flatnonzero(n == k)
        B = np.array([(i / k, j / k, 1.0 - (i + j) / k) for i in range(k + 1) for j in range(k + 1 - i)])
        pts.append(np.einsum("bk,fkd->fbd", B, P[m]).reshape(-1, 3))
        fid.append(np.repeat(m, len(B)))
    return np.concatenate(pts), np.concatenate(fid)


def _lost_outside(U, Fs, used, longest, Vk, Fk, h: float):
    """What the skin Vk, Fk lost outside it: every point of the source U, Fs more than LOST voxels
    outside it (a part thinner than the voxel, an open sheet). A point inside a triangle lies at
    most its distance to the nearest corner further out than that corner, under half the
    triangle's longest edge (`longest`): so only the triangles longer than twice the room their
    corners leave can hide one (a thin rod's long sides, its ends on the body), and only they are
    sampled across, at half a voxel. Returns (each point's signed distance, 0 where unused; the
    points lost; the triangles holding one)."""
    dv = np.zeros(len(U))
    dv[used] = _on_main(lambda: _distance_main(U[used], Vk, Fk, h))
    cand = np.flatnonzero(longest > 2.0 * (LOST * h - dv[Fs].max(1)))
    if not len(cand):
        return dv, np.zeros((0, 3)), cand
    S, sf = _face_samples(U, Fs[cand], 0.5 * h)
    ds = _on_main(lambda: _distance_main(S, Vk, Fk, h))
    lost = ds > LOST * h
    return dv, S[lost], cand[np.unique(sf[lost])]


def _clean_shells(V, F, h: float):
    """A grid's mesh without its tiny shells (under CHIP_PX outline pixels across) and its cavity
    walls (closed shells facing inward: never seen). Returns (points, triangles, shells dropped)."""
    if not len(F):
        return V, F, 0
    lab, ids = _labelled_shells(F, len(V))
    keep = np.zeros(len(F), bool)
    dropped = 0
    for s in ids.tolist():
        m = lab == s
        P = V[np.unique(F[m])]
        if float(np.linalg.norm(P.max(0) - P.min(0))) < CHIP_PX * h / VOXEL_PX or _volume(V, F[m]) <= 0.0:
            dropped += 1
            continue
        keep |= m
    Vc, Fc = _compact(V, F[keep]) if keep.any() else (np.zeros((0, 3)), np.zeros((0, 3), np.int64))
    return Vc, Fc, dropped


def _open_and_broken(V, F):
    T = Topo(F, len(V))
    return int((T.count == 1).sum()), int((T.count > 2).sum())


def _curved(V, F) -> np.ndarray:
    """Triangles on a curve: those with a neighbour turned from them by FLAT_DEG or more but
    less than SHARP_DEG (across a hard edge the normals are split, on a flat they are one)."""
    F = np.asarray(F, np.int64)
    if not len(F):
        return np.zeros(0, bool)
    T = Topo(F, len(V))
    N, _a = _cross_area(V, F)
    f0, f1 = H._edge_faces(T, len(F))
    d = np.degrees(np.arccos(np.clip((N[f0] * N[np.maximum(f1, 0)]).sum(1), -1.0, 1.0)))
    bend = (f1 >= 0) & (d >= FLAT_DEG) & (d < SHARP_DEG)
    return bend[T.fe].any(1)


ROW = 44               # a panel row's characters


def _wrap(level: str, text: str) -> list:
    """A sentence as panel rows of at most ROW characters, wrapped between words (never cut):
    the level on the first row only, the rest indented two more."""
    import textwrap
    lead = text[:len(text) - len(text.lstrip(" "))]
    lines = textwrap.wrap(text.strip(), ROW, initial_indent=lead, subsequent_indent=lead + "  ",
                          break_long_words=True) or [lead]
    return [(level if i == 0 else "", t) for i, t in enumerate(lines)]


def _place_words(P, lo, hi) -> str:
    """Where a point of the car is, in plain words: front, middle or back; left, right or the
    centre; the top or the bottom (thirds of the car's box; its front is the negative end of
    its length, as the wheels are named)."""
    ext = np.maximum(hi - lo, 1e-30)
    a = 1 if ext[1] >= ext[0] else 0
    s = 1 - a
    t = (np.asarray(P, np.float64) - lo) / ext
    along = "front" if t[a] < 1 / 3 else ("back" if t[a] > 2 / 3 else "middle")
    left = t[s] > 0.5 if a == 1 else t[s] < 0.5
    side = "centre" if abs(t[s] - 0.5) < 1 / 6 else ("left" if left else "right")
    height = "top " if t[2] > 2 / 3 else ("bottom " if t[2] < 1 / 3 else "")
    return f"{height}{along} {side}"


# ----------------------------------------------------------------------------- outline check

def _mask(P2, F, W: int, Hh: int, E=None) -> np.ndarray:
    """The pixels a mesh covers (P2: its points in pixels): those whose centre a triangle covers,
    and those its edges pass through, so a thin part (an open sheet seen edge on) is drawn at
    least one pixel wide, as the outline of a closed skin of it is. E: its edges, when known."""
    m = H._raster(P2, F, W, Hh)
    if E is None:
        E = Topo(F, len(P2)).E
    # the edges, sampled at most half a pixel apart: their ends (the mesh's points) ...
    used = np.zeros(len(P2), bool)
    used[np.asarray(F, np.int64).ravel()] = True
    _put(m, P2[used])
    # ... and the points between, on the edges longer than that
    a, b = P2[E[:, 0]], P2[E[:, 1]]
    n = np.ceil(2.0 * np.abs(b - a).max(1)).astype(np.int64)
    long = np.flatnonzero(n >= 2)
    a, b, n = a[long], b[long], n[long]
    rep = np.repeat(np.arange(len(n)), n - 1)
    k = np.arange(len(rep)) - np.repeat(np.cumsum(n - 1) - (n - 1), n - 1) + 1
    _put(m, a[rep] + (k / n[rep])[:, None] * (b[rep] - a[rep]))
    return m


def _put(m: np.ndarray, P: np.ndarray) -> None:
    """Marks the pixels the points P (pixel units) lie in."""
    Q = np.floor(P).astype(np.int64)
    ok = (Q[:, 0] >= 0) & (Q[:, 0] < m.shape[1]) & (Q[:, 1] >= 0) & (Q[:, 1] < m.shape[0])
    m[Q[ok, 1], Q[ok, 0]] = True


class _Views(list):
    """The outline check's views (a list of (u, w, origin, W, H, mask)), with the source (src:
    points and triangles, to say where a difference lies), its box and the pixels across it."""
    src = None
    box = None
    pixels = PIXELS


def _views(V, F, pixels: int = PIXELS):
    """The 8 views of the outline check fixed on the source, `pixels` across the model: per view
    (u, w, origin, W, H, mask)."""
    px = 1.0 / pixels
    E = Topo(F, len(V)).E
    out = _Views()
    out.src = (V, F)
    out.box = (V.min(0), V.max(0)) if len(V) else (np.zeros(3), np.zeros(3))
    out.pixels = pixels
    for d in H.VIEWS:
        _tick()
        u, w = H._basis(d)
        A2 = np.stack([V @ u, V @ w], 1) / px
        lo = A2.min(0) - 8.0
        W, Hh = (int(math.ceil(x)) for x in (A2.max(0) + 8.0 - lo))
        out.append((u, w, lo, W, Hh, _mask(A2 - lo, F, W, Hh, E)))
    return out


def _outline_vs(views, V, F, pixels: int = PIXELS) -> dict:
    """How far the outline of V, F is from the source's (views), in pixels. p99: of the distance
    from each outline pixel of one to the other's outline. max: how far a pixel of one silhouette
    lies from the other silhouette, the most it moved anywhere (a pinhole or a speck counts by its
    own size, not by how far it lies from the edge). p99_at, max_at: (view, pixel) of the worst
    difference of each (the view whose own p99 is the largest, for p99)."""
    px = 1.0 / pixels
    E = Topo(F, len(V)).E
    dists, far, far_at, worst, worst_at = [], 0.0, None, -1.0, None
    for k, (u, w, lo, W, Hh, ma) in enumerate(views):
        _tick()
        B2 = np.stack([V @ u, V @ w], 1) / px - lo
        mb = _mask(B2, F, W, Hh, E)
        oa, ob = H._outline(ma), H._outline(mb)
        da, db = H._dist_to(ob), H._dist_to(oa)
        dk = np.concatenate([da[oa], db[ob]])
        dists.append(dk)
        if len(dk):
            pk = float(np.percentile(dk, 99))
            if pk > worst:
                both = np.where(oa, da, 0) + np.where(ob, db, 0)
                worst, worst_at = pk, (k, np.unravel_index(int(np.argmax(both)), both.shape))
        mv, at = _moved_at(ma, mb)
        if mv > far or far_at is None:
            far, far_at = mv, (k, at)
    d = np.concatenate(dists) if dists else np.zeros(1)
    return {"p99": float(np.percentile(d, 99)) if len(d) else 0.0, "max": far,
            "p99_at": worst_at, "max_at": far_at, "mesh": (V, F)}


def _moved_at(ma: np.ndarray, mb: np.ndarray):
    """How far (pixels, chessboard; 9 is 9 or more) a pixel of one silhouette lies from the
    other silhouette, the most the outline moved anywhere, and that pixel (row, column)."""
    if not ma.any() and not mb.any():
        return 0.0, (0, 0)
    if not ma.any() or not mb.any():
        m = ma if ma.any() else mb
        return float(max(ma.shape)), tuple(int(x) for x in np.argwhere(m)[0])
    da = np.where(ma, H._dist_to(mb), 0)
    db = np.where(mb, H._dist_to(ma), 0)
    both = np.maximum(da, db)
    at = np.unravel_index(int(np.argmax(both)), both.shape)
    return float(both[at]), (int(at[0]), int(at[1]))


def _moved(ma: np.ndarray, mb: np.ndarray) -> float:
    """How far (pixels, chessboard; 9 is 9 or more) a pixel of one silhouette lies from the
    other silhouette: the most the outline moved anywhere."""
    return _moved_at(ma, mb)[0]


def _behind(P, F, u, w, lo, px: float, x: float, y: float):
    """The middle of the surface points of P, F seen behind the 2D pixel point (x, y) of a view
    (u, w, origin lo, pixel px), or None: on each triangle that covers it or passes within half
    a pixel's diagonal of it (a thin part is drawn a pixel wide), its point nearest there."""
    P, F = np.asarray(P, np.float64), np.asarray(F, np.int64)
    if not len(F):
        return None
    A = np.stack([P @ u, P @ w], 1) / px - lo
    X, Y = A[:, 0][F], A[:, 1][F]
    r = 0.75
    m = np.flatnonzero((X.min(1) <= x + r) & (X.max(1) >= x - r) & (Y.min(1) <= y + r) & (Y.max(1) >= y - r))
    del X, Y
    if not len(m):
        return None
    T = A[F[m]]                                     # (k, 3, 2)
    Q = P[F[m]]                                     # (k, 3, 3)
    q = np.array([x, y])
    best = np.full(len(m), np.inf)
    pt = np.zeros((len(m), 3))
    # inside the triangle: the point itself
    d1, d2 = T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]
    det = d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]
    ok = np.abs(det) > 1e-12
    dd = np.where(ok, det, 1.0)
    e = q - T[:, 0]
    b1 = (e[:, 0] * d2[:, 1] - e[:, 1] * d2[:, 0]) / dd
    b2 = (d1[:, 0] * e[:, 1] - d1[:, 1] * e[:, 0]) / dd
    ins = ok & (b1 >= 0) & (b2 >= 0) & (b1 + b2 <= 1)
    best[ins] = 0.0
    pt[ins] = Q[ins, 0] + b1[ins, None] * (Q[ins, 1] - Q[ins, 0]) + b2[ins, None] * (Q[ins, 2] - Q[ins, 0])
    # near an edge: the nearest point of the edge
    for i in range(3):
        a2, b2_ = T[:, i], T[:, (i + 1) % 3]
        ab = b2_ - a2
        t = np.clip(((q - a2) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-24), 0.0, 1.0)
        dist = np.linalg.norm(a2 + t[:, None] * ab - q, axis=1)
        better = dist < best
        best[better] = dist[better]
        pt[better] = Q[better, i] + t[better, None] * (Q[better, (i + 1) % 3] - Q[better, i])
    near = best <= r
    return pt[near].mean(0) if near.any() else None


def _where(views, at, pieces=None, mesh=None) -> str:
    """Where an outline difference lies, in plain words: the piece there when it is a wheel,
    else the part of the car (front, middle, back; left, right; top, bottom), and the view. at:
    (view, pixel); the surface behind the pixel is the source's, or else mesh's (the result)."""
    if at is None or views.src is None:
        return ""
    k, (r, c) = at
    u, w, lo, _W, _H, _m = views[k]
    px = 1.0 / views.pixels                       # (the unit frame: the model is 1 across)
    found = None
    for VF in (views.src, mesh):
        if VF is not None:
            found = _behind(VF[0], VF[1], u, w, lo, px, c + 0.5, r + 0.5)
        if found is not None:
            break
    if found is None:
        return f"view {k + 1} of {len(views)}"
    if pieces:
        best, bd = None, math.inf
        for p in pieces:
            if p.result is None or not len(p.result.V):
                continue
            d = float(np.linalg.norm(p.result.V - found, axis=1).min())
            if d < bd:
                best, bd = p, d
        if best is not None and best.kind == "wheel":
            return f"{best.name.replace('the ', '')}, view {k + 1} of {len(views)}"
    return f"{_place_words(found, *views.box)}, view {k + 1} of {len(views)}"


def _outline_fail(what: str, o: dict, most: float, views, pieces=None):
    """The outline refusal: the measure that failed with its limit, in plain words, and where."""
    allowed = f"{most:.1f}".rstrip("0").rstrip(".")
    if o["p99"] > OUTLINE_PX:
        why = f"{what} {o['p99']:.0f} px off, {OUTLINE_PX:.0f} allowed"
        at = o["p99_at"]
    else:
        why = f"{what} moved {o['max']:.0f} px, {allowed} allowed"
        at = o["max_at"]
    return why, _where(views, at, pieces, o.get("mesh"))


# ----------------------------------------------------------------------------- wheels

class Wheel:
    """A wheel found on the skin (unit frame): its centre, radius, the side coordinates of its
    inner and outer faces and the axes (a: along the car, s: across it)."""

    def __init__(self, centre, R: float, xi: float, xo: float, a: int, s: int, rms: float):
        self.centre = np.asarray(centre, np.float64)
        self.R = float(R)
        self.xi, self.xo = float(xi), float(xo)
        self.a, self.s = a, s
        self.rms = float(rms)
        self.name = ""

    @property
    def side(self) -> float:
        return 1.0 if self.xo >= self.xi else -1.0


def _clusters(P2: np.ndarray, cell: float) -> np.ndarray:
    """Labels of 2D points joined when their cells (of size `cell`) touch, corners included."""
    c = np.floor((P2 - P2.min(0)) / cell).astype(np.int64)
    big = int(c[:, 1].max()) + 3
    key = c[:, 0] * big + c[:, 1]
    uk, inv = np.unique(key, return_inverse=True)
    a, b = [], []
    for dx, dy in ((1, 0), (0, 1), (1, 1), (1, -1)):
        q = uk + dx * big + dy
        pos = np.minimum(np.searchsorted(uk, q), len(uk) - 1)
        hit = uk[pos] == q
        a.append(np.flatnonzero(hit))
        b.append(pos[hit])
    lab = H._components(len(uk), np.concatenate(a), np.concatenate(b))
    return lab[inv]


def find_wheels(V, F, h: float) -> list:
    """The wheels of a closed skin (unit frame, z up): every cluster of points standing on the
    ground whose lower envelope, seen along the axis across the car, lies on a circle (rms
    within ROUND of its radius over ROUND_ARC degrees of its lower arc) of a radius between
    WHEEL_MIN and WHEEL_MAX of the model size, touching the ground. Its outer face is the
    outermost point within 0.9 radius of its axis; its inner face lies as far inside its middle."""
    V = np.asarray(V, np.float64)
    if not len(V):
        return []
    lo, hi = V.min(0), V.max(0)
    ext = hi - lo
    size = float(ext.max())
    a = 1 if ext[1] >= ext[0] else 0
    s = 1 - a
    z0 = float(lo[2])
    P = V[V[:, 2] < z0 + CONTACT * size]
    if not len(P):
        return []
    lab = _clusters(P[:, [a, s]], 2.0 * h)
    ids = np.unique(lab)
    mids = np.array([[np.round(P[lab == k, a].mean() / h), np.round(P[lab == k, s].mean() / h)] for k in ids])
    order = ids[np.lexsort((mids[:, 1], mids[:, 0]))]
    half_arc = math.radians(0.5 * ROUND_ARC)
    out = []
    for k in order.tolist():
        _tick()
        Q = P[lab == k]
        sl, sh = float(Q[:, s].min()), float(Q[:, s].max())
        ms = 0.5 * (sl + sh)
        ac = 0.5 * float(Q[:, a].min() + Q[:, a].max())
        B = V[(np.abs(V[:, s] - ms) < 0.25 * max(sh - sl, 2.0 * h)) & (np.abs(V[:, a] - ac) < WHEEL_MAX * size)]
        bins = np.floor((B[:, a] - ac) / h).astype(np.int64)
        ub, ib = np.unique(bins, return_inverse=True)
        zmin = np.full(len(ub), np.inf)
        np.minimum.at(zmin, ib, B[:, 2])
        ea = (ub + 0.5) * h + ac
        w = max(0.5 * float(Q[:, a].max() - Q[:, a].min()), 2.0 * h)
        R = zc = None
        for _ in range(8):
            m = np.abs(ea - ac) < w
            if m.sum() < 5:
                R = None
                break
            y_, z_ = ea[m], zmin[m]
            sol = np.linalg.lstsq(np.stack([y_, z_, np.ones_like(y_)], 1), y_ ** 2 + z_ ** 2, rcond=None)[0]
            ac, zc = 0.5 * float(sol[0]), 0.5 * float(sol[1])
            R = math.sqrt(max(float(sol[2]) + ac * ac + zc * zc, 0.0))
            w = R * math.sin(half_arc)
        if R is None or not (WHEEL_MIN * size <= R <= WHEEL_MAX * size):
            continue
        if abs(zc - R - z0) > CONTACT * size:
            continue                                     # (not standing on the ground)
        m = np.abs(ea - ac) < w
        if m.sum() < 0.8 * (2.0 * w / h):
            continue                                     # (the lower arc is not whole)
        rms = float(np.sqrt(np.mean((np.hypot(ea[m] - ac, zmin[m] - zc) - R) ** 2)))
        if rms > ROUND * R:
            continue
        side = 1.0 if ms >= 0.5 * (lo[s] + hi[s]) else -1.0
        inr = np.hypot(V[:, a] - ac, V[:, 2] - zc) < 0.9 * R
        xs = V[inr, s] * side
        xs = xs[xs >= ms * side]
        if not len(xs):
            continue
        xo = float(xs.max()) * side
        xi = 2.0 * ms - xo
        if abs(xo - xi) < 2.0 * h:
            continue
        c = np.zeros(3)
        c[a], c[s], c[2] = ac, ms, zc
        out.append(Wheel(c, R, xi, xo, a, s, rms / R))
    _name_wheels(out, lo, hi)
    return out


def _name_wheels(wheels: list, lo, hi) -> None:
    """Plain names: front/back (and middle) along the car, left/right across it. The car faces
    the negative end of its length (Forge's front, -Y); facing -Y its left is +X, facing -X it
    is -Y."""
    if not wheels:
        return
    a, s = wheels[0].a, wheels[0].s
    mid_s = 0.5 * (lo[s] + hi[s])
    for left in (True, False):
        side = [w for w in wheels if ((w.centre[s] > mid_s) == (a == 1)) == left]
        side.sort(key=lambda w: w.centre[a])
        for i, w in enumerate(side):
            if i == 0:
                where = "front"
            elif i == len(side) - 1:
                where = "back"
            else:
                where = "middle" if len(side) == 3 else f"middle {i}"
            w.name = f"{where} {'left' if left else 'right'} wheel"


def _cylinder(w: Wheel, lo, hi, h: float):
    """The closed cut round wheel w: a round of WHEEL_SIDES sides, WHEEL_GAP voxels outside its
    tread, from as far inside its inner face to beyond the car's side."""
    x0, x1 = _cut_span(w, lo, hi, h)
    return _rod(w, x0, x1, w.R + WHEEL_GAP * h)


def _cut_span(w: Wheel, lo, hi, h: float):
    """Where the cut round wheel w runs across the car: from as far inside its inner face as the
    cut lies outside its tread, to beyond the car's side."""
    x0 = w.xi - w.side * WHEEL_GAP * h
    x1 = (hi[w.s] if w.side > 0 else lo[w.s]) + w.side * 0.05
    return x0, x1


def _band_points(w: Wheel, lo, hi, h: float):
    """Where wheel w's tyre is measured: on its lower arc (ROUND_ARC degrees about straight down,
    the arc find_wheels found round, where nothing of the body touches it), in sectors four
    voxels long at the tread, at every voxel of radius from two voxels inside TREAD of its radius
    to two beyond the cut round its tread, in slices one voxel thick across the cut's span.
    Returns (points (slices x radii x sectors, 3), slice middles, radii)."""
    x0, x1 = _cut_span(w, lo, hi, h)
    xa, xb = min(x0, x1), max(x0, x1)
    xs = xa + (np.arange(max(int(math.ceil((xb - xa) / h)), 1)) + 0.5) * h
    ra = TREAD * w.R - 2.0 * h
    rs = ra + np.arange(int(math.ceil((w.R + (WHEEL_GAP + 2.0) * h - ra) / h)) + 1) * h
    half = math.radians(0.5 * ROUND_ARC)
    k = max(8, int(math.ceil(2.0 * half * w.R / (4.0 * h))))
    th = -half + (np.arange(k) + 0.5) * (2.0 * half / k)
    X, Rr, T = np.meshgrid(xs, rs, th, indexing="ij")
    P = np.zeros((X.size, 3))
    P[:, w.s] = X.ravel()
    P[:, w.a] = w.centre[w.a] + (Rr * np.sin(T)).ravel()
    P[:, 2] = w.centre[2] - (Rr * np.cos(T)).ravel()
    return P, xs, rs


def tyre_band(sd, xs, rs, h: float):
    """The tyre's cross-section as its lower arc shows it: `sd` the skin's signed distance at
    _band_points (slices x radii x sectors). A point of a slice is in the tyre where the skin
    holds it in most sectors (the median: a stray bit in a few sectors does not count); per
    slice, the innermost and outermost radius where that holds, read where the distance crosses
    nothing between two voxels (the innermost None when it reaches the lowest radius measured:
    the tyre runs on into its rim). Returns ([slice index], [inner radius or None], [outer])."""
    med = np.median(sd, axis=2)
    idx, rin, rout = [], [], []
    for i in range(len(xs)):
        js = np.flatnonzero(med[i] < 0.0)
        if not len(js):
            continue
        jo, ji = int(js[-1]), int(js[0])
        if jo + 1 < len(rs):
            m0, m1 = med[i, jo], med[i, jo + 1]
            ro = float(rs[jo] + h * m0 / (m0 - m1))
        else:
            ro = float(rs[-1])
        if ji > 0:
            m0, m1 = med[i, ji - 1], med[i, ji]
            ri = float(rs[ji - 1] + h * m0 / (m0 - m1))
        else:
            ri = None
        idx.append(i)
        rin.append(ri)
        rout.append(ro)
    return idx, rin, rout


def _rod(w: Wheel, x0: float, x1: float, r: float):
    """The closed round of radius r about wheel w's axis (WHEEL_SIDES sides) from x0 to x1
    across the car."""
    n = WHEEL_SIDES
    t = 2.0 * math.pi * np.arange(n) / n
    ring = np.zeros((n, 3))
    ring[:, w.a] = w.centre[w.a] + r * np.cos(t)
    ring[:, 2] = w.centre[2] + r * np.sin(t)
    A, B = ring.copy(), ring.copy()
    A[:, w.s], B[:, w.s] = x0, x1
    ca, cb = w.centre.copy(), w.centre.copy()
    ca[w.s], cb[w.s] = x0, x1
    Vc = np.concatenate([A, B, [ca, cb]])
    Fc = []
    for i in range(n):
        j = (i + 1) % n
        Fc += [[i, j, n + j], [i, n + j, n + i], [2 * n, j, i], [2 * n + 1, n + i, n + j]]
    Fc = np.array(Fc, np.int64)
    if _volume(Vc, Fc) < 0.0:
        Fc = Fc[:, ::-1].copy()
    return Vc, Fc


def _lathe(w: Wheel, X, rin, rout):
    """The closed solid between the radii rin < rout at the places X across the car, turned about
    wheel w's axis (WHEEL_SIDES sides): two tubes joined by a flat ring at each end."""
    n, m = WHEEL_SIDES, len(X)
    t = 2.0 * math.pi * np.arange(n) / n
    rings = []
    for rr in (rout, rin):
        for x, r in zip(X, rr):
            ring = np.zeros((n, 3))
            ring[:, w.a] = w.centre[w.a] + r * np.cos(t)
            ring[:, 2] = w.centre[2] + r * np.sin(t)
            ring[:, w.s] = x
            rings.append(ring)
    V = np.concatenate(rings)
    i = np.arange(n)
    j = (i + 1) % n
    F = []
    for k in range(m - 1):
        o0, o1, i0, i1 = k * n, (k + 1) * n, (m + k) * n, (m + k + 1) * n
        F += [np.stack([o0 + i, o0 + j, o1 + j], 1), np.stack([o0 + i, o1 + j, o1 + i], 1),
              np.stack([i0 + i, i1 + j, i0 + j], 1), np.stack([i0 + i, i1 + i, i1 + j], 1)]
    o, ii = 0, m * n
    F += [np.stack([o + j, o + i, ii + i], 1), np.stack([o + j, ii + i, ii + j], 1)]
    o, ii = (m - 1) * n, (2 * m - 1) * n
    F += [np.stack([o + i, o + j, ii + j], 1), np.stack([o + i, ii + j, ii + i], 1)]
    F = np.concatenate(F).astype(np.int64)
    if _volume(V, F) < 0.0:
        F = F[:, ::-1].copy()
    return V, F


def _hub_span(V, F, w: Wheel, lo_x: float, hi_x: float, h: float):
    """Across the car, where wheel w's lower arc has any surface within TREAD of its radius from
    its axis (its rim, spokes, hub), within lo_x..hi_x: (from, to), or None."""
    T = TREAD * w.R
    near = (V[:, w.s] >= lo_x - h) & (V[:, w.s] <= hi_x + h) & (V[:, 2] <= w.centre[2] + h) \
        & (np.abs(V[:, w.a] - w.centre[w.a]) <= T + h)
    faces = np.flatnonzero(near[F].any(1))
    if not len(faces):
        return None
    S, _f = _face_samples(V, F[faces], 0.5 * h)
    ya, za = S[:, w.a] - w.centre[w.a], S[:, 2] - w.centre[2]
    m = (np.hypot(ya, za) < T) & (np.abs(np.arctan2(ya, -za)) <= math.radians(0.5 * ROUND_ARC)) \
        & (S[:, w.s] >= lo_x) & (S[:, w.s] <= hi_x)
    if not m.any():
        return None
    return float(S[m, w.s].min()), float(S[m, w.s].max())


def _wheel_shapes(V, F, w: Wheel, sd, xs, rs, h: float):
    """What of the skin is wheel w, as closed solids to be joined: within TREAD of its radius,
    everything over the slices where its lower arc has anything that near its axis (its rim,
    spokes and hub, whatever is fused to them); beyond, its tyre as tyre_band measured it,
    turned about its axis, half a voxel (the skin's own rounding) further out and in, never
    beyond the cut round its tread. Where the closing or the generator fused the tyre to its
    arch or to the body inside it, the wheel there is the turned shape of its free lower arc.
    Returns the solids, or None (no tyre measured)."""
    idx, rin, rout = tyre_band(sd, xs, rs, h)
    if not idx:
        return None
    m = 0.5 * h
    T = TREAD * w.R
    top = w.R + WHEEL_GAP * h
    lo_x, hi_x = float(xs[0] - 0.5 * h), float(xs[-1] + 0.5 * h)
    shapes = []
    hub = _hub_span(V, F, w, lo_x, hi_x, h)
    if hub is not None:
        xa, xb = max(hub[0] - m, lo_x), min(hub[1] + m, hi_x)
        if xb - xa > h:
            shapes.append(_rod(w, xa, xb, T))
    # beyond: each run of slices with tyre, turned
    runs, cur = [], [0]
    for q in range(1, len(idx)):
        if idx[q] == idx[q - 1] + 1:
            cur.append(q)
        else:
            runs.append(cur)
            cur = [q]
    runs.append(cur)
    for run in runs:
        ro = np.minimum(np.array([rout[q] for q in run]) + m, top)
        ri = np.array([T - h if rin[q] is None or rin[q] - m <= T + h else rin[q] - m for q in run])
        ok = ro > ri + 0.5 * h
        if not ok.any():
            continue
        x = xs[[idx[q] for q in run]]
        X = np.concatenate([[max(x[0] - 0.5 * h - m, lo_x)], x, [min(x[-1] + 0.5 * h + m, hi_x)]])
        ro = np.maximum(ro, ri + 0.5 * h)
        shapes.append(_lathe(w, X, np.concatenate([[ri[0]], ri, [ri[-1]]]),
                             np.concatenate([[ro[0]], ro, [ro[-1]]])))
    return shapes or None


def _round_off(Vw, Fw, w: Wheel, h: float) -> float:
    """How far the wheel's tyre (beyond TREAD of its radius from its axis) lies from the wheel
    itself once turned a quarter and half a turn about its axis (p99 of the distance, model
    units, over points a voxel apart): 0 for a wheel that is round."""
    P, _f = _face_samples(Vw, Fw, h)
    ya, za = P[:, w.a] - w.centre[w.a], P[:, 2] - w.centre[2]
    out = np.hypot(ya, za) > TREAD * w.R
    if not out.any():
        return 0.0
    turned = []
    for deg in (90.0, 180.0):
        c, sn = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        Q = P[out].copy()
        Q[:, w.a] = w.centre[w.a] + ya[out] * c - za[out] * sn
        Q[:, 2] = w.centre[2] + ya[out] * sn + za[out] * c
        turned.append(Q)
    Q = np.concatenate(turned)
    d = np.abs(_on_main(lambda: _distance_main(Q, Vw, Fw, h)))
    return float(np.percentile(d, 99))


# ----------------------------------------------------------------------------- the car

class CarPiece:
    """One piece of the rebuilt car: the body, a wheel or the inside. V, F: as it came to the
    reduction (unit frame); result: the reduced piece (world units after the run); pivot and
    axis: a wheel's centre and spin axis (world)."""

    def __init__(self, name: str, kind: str, V, F, wheel: Wheel | None = None):
        self.name, self.kind = name, kind
        self.V, self.F = V, F
        self.wheel = wheel
        self.area = _area(V, F)
        self.seen = 0.0
        self.share = 0
        self.L = 0.0
        self.result = None
        self.pivot = None
        self.axis = None
        self.checks: dict = {}
        self.mends: dict = {}
        self.round = 0.0           # (a wheel: how far its tyre lies from itself turned, p99, unit frame)


class Car:
    """What the vehicle Step 4 did with a model: the pieces, what the clean skin closed and
    dropped, the wheels, the checks, the times and peak memory per stage, and the rows."""

    def __init__(self):
        self.frame = None
        self.budget = 0
        self.gets_in = False
        self.pieces: list = []
        self.holes = 0
        self.loose = 0
        self.sheets = 0
        self.cavities = 0
        self.inside_faces = 0
        self.wheels_found = 0
        self.wheel_why = ""
        self.tris = 0
        self.gates: dict = {}
        self.times: dict = {}
        self.peak: dict = {}
        self.refused = None          # (what failed, where) when nothing of the run may be kept
        self.stage = ""              # the stage running (what a failure on an error names)
        self.where = ""              # ... and the piece
        self.done: list = []         # rows of the stages that passed
        self.rung = None             # how the budget was spread in the result kept (RUNGS)
        self.tried: list = []        # (rung, what failed or None), in the order tried
        self.rung_checks: dict = {}  # each rung's checks per piece (for a harness to compare)
        self.rung_gates: dict = {}   # ... and its gates (the report gives those of the rung named)

    @property
    def results(self) -> list:
        return [p.result for p in self.pieces]

    def refuse(self, what: str, where: str = "") -> "Car":
        """Nothing of the run is kept: the results are dropped, the rows say why."""
        self.refused = (what, where)
        self.refused_results = [p.result for p in self.pieces]     # (for a harness to look at)
        for p in self.pieces:
            p.result = None
        return self

    def rows(self) -> list:
        """(level, text) rows, each at most 44 characters; level 'ok', 'warn', 'bad' or ''."""
        out = []
        if self.refused is not None:
            what, where = self.refused
            out.append(("bad", "Vehicle: not rebuilt, mesh kept as it was"))
            out += _wrap("bad", f"  {what}")
            if where:
                out += _wrap("", f"  ({where})")
        out += self.done
        return out


def _say_rows(C: Car, *rows) -> None:
    for lv, t in rows:
        C.done += _wrap(lv, t)


def _clock(C: Car, stage: str, t: float, add: bool = False) -> None:
    C.times[stage] = round((C.times.get(stage, 0.0) if add else 0.0) + time.time() - t, 2)
    C.peak[stage] = round(_peak_mb(), 1)


# ----------------------------------------------------------------------------- the work

def car_steps(sources, budget: int, *, gets_in: bool = False, pixels: int = PIXELS):
    """Generator: the vehicle Step 4 for a whole model. `sources` is a list of (world points,
    triangles, material per triangle or None), one per mesh; `budget` the triangles for all of
    them together; `gets_in` keeps the inside as its own piece. Yields progress text, often
    (the work runs on a thread of its own); returns a Car. Nothing is changed in Blender.
    Closing it stops the work. `pixels`: the outline check's pixels across the model, which also
    sets the clean skin's voxel (VOXEL_PX of them); fewer is coarser and faster (tests)."""
    return (yield from H._threaded(_car_work, sources, budget, gets_in=gets_in, pixels=int(pixels)))


def rebuild_car(sources, budget: int, *, gets_in: bool = False, pixels: int = PIXELS) -> Car:
    """car_steps run to its end (tests, scripts)."""
    gen = car_steps(sources, budget, gets_in=gets_in, pixels=pixels)
    while True:
        try:
            next(gen)
        except StopIteration as stop:
            return stop.value


def _car_work(sources, budget: int, *, gets_in: bool = False, pixels: int = PIXELS, say=lambda _t: None) -> Car:
    """car_steps' work. A stage that fails on an error is refused like one whose checks failed:
    its row names the stage (and the piece), and nothing of the run is kept."""
    C = Car()
    try:
        return _car_stages(C, sources, budget, gets_in, pixels, say)
    except Stopped:
        raise
    except MemoryError:
        return C.refuse(f"{C.stage}: ran out of memory", C.where)
    except Exception as exc:                          # noqa: BLE001  (said, not raised)
        print(f"[forge] vehicle: {C.stage} failed: {exc!r}")
        return C.refuse(f"{C.stage}: stopped on an error", C.where)


def _car_stages(C: Car, sources, budget: int, gets_in: bool, pixels: int, say) -> Car:
    C.stage = "Clean skin"
    C.budget = int(budget)
    C.gets_in = bool(gets_in)
    t_all = time.time()
    srcs = [(np.asarray(co, np.float64).reshape(-1, 3), np.asarray(tr, np.int64).reshape(-1, 3), mt)
            for co, tr, mt in sources]
    off = np.cumsum([0] + [len(s[0]) for s in srcs])
    allco = np.concatenate([s[0] for s in srcs]) if srcs else np.zeros((0, 3))
    allF = np.concatenate([s[1] + off[i] for i, s in enumerate(srcs)]) if srcs else np.zeros((0, 3), np.int64)
    if not len(allF) or C.budget < 1:
        return C.refuse("Clean skin: the model has no faces" if not len(allF) else "Triangles: no budget")
    fr = Frame(allco)
    C.frame = fr
    U = fr.to(allco)
    del allco
    h = VOXEL_PX / pixels

    # ------------------------------------------------------------------------ 1. clean skin
    t = time.time()
    say("Vehicle: cleaning the skin")
    rep, keep, _merged = H.weld_seams(U, allF)
    _tick()
    Fw = rep[allF][keep]
    lab, ids = _labelled_shells(Fw, len(U))
    _tick()
    lo_s = np.full((len(U), 3), np.inf)
    hi_s = np.full((len(U), 3), -np.inf)
    for k in range(3):
        np.minimum.at(lo_s, lab, U[Fw[:, k]])
        np.maximum.at(hi_s, lab, U[Fw[:, k]])
    diag = np.linalg.norm(hi_s[ids] - lo_s[ids], axis=1)
    chips = ids[diag < CHIP_PX / pixels]
    C.loose = int(len(chips))
    live = ~np.isin(lab, chips)
    Fs = Fw[live]
    mids, caps, C.holes = _caps(U, Fs, lab[live])
    del Fw, lab, lo_s, hi_s
    Uc = np.concatenate([U, mids]) if len(mids) else U
    Fc = np.concatenate([Fs, caps]) if len(caps) else Fs       # (what the grids are made of)
    del mids, caps
    _tick()
    say("Vehicle: clean skin, first pass")
    tt = time.time()
    Vk, Fk = _on_main(lambda: _sdf_main(Uc, Fc, h))
    if not len(Fk):
        _clock(C, "skin", t)
        return C.refuse("Clean skin: no closed surface came out")
    used = np.unique(Fs)
    say("Vehicle: clean skin, what it lost")
    longest = np.zeros(len(Fs))
    for k in range(3):
        longest = np.maximum(longest, np.linalg.norm(U[Fs[:, (k + 1) % 3]] - U[Fs[:, k]], axis=1))
    dv, pts, thin = _lost_outside(U, Fs, used, longest, Vk, Fk, h)
    lost_in = dv[Fs].max(1) < -LOST * h
    del dv
    C.inside_faces = int(lost_in.sum())
    pts = pts if len(pts) else None
    C.times["skin_first"] = round(time.time() - tt, 2)
    tt = time.time()
    # the closing: never wider than the outline may move (OUTLINE_MAX pixels)
    L0 = math.sqrt(max(_area(Vk, Fk), 1e-30) / (EQ_TRI * C.budget))
    close = min(CLOSE * L0, OUTLINE_MAX * h)
    C.gates["close_px"] = round(close / h, 3)
    if pts is not None:
        # the open sheets: balls SHEET_VOXELS round every point of them, joined to the skin
        say("Vehicle: clean skin, open sheets")
        Vk, Fk = _on_main(lambda: _sdf_main(Uc, Fc, h, points=pts, radius=SHEET_VOXELS * h))
    if close >= 0.5 * h:
        # each shell grown by `close`, then shrunk back: grooves in it narrower than twice
        # that fill; two shells are never joined (a gap between parts shows in the outline)
        say("Vehicle: clean skin, closing grooves")
        Vk, Fk, _c = _clean_shells(Vk, Fk, h)
        lab, ids = _labelled_shells(Fk, len(Vk))
        parts = []
        for k, sid in enumerate(ids.tolist()):
            Vp, Fp = _compact(Vk, Fk[lab == sid])
            Vg, Fg = _on_main(lambda: _sdf_main(Vp, Fp, h, level=close))
            Vp, Fp = _on_main(lambda: _sdf_main(Vg, Fg, h, level=-close))
            parts.append((Vp, Fp))
            del Vg, Fg
        off = np.cumsum([0] + [len(p[0]) for p in parts])
        Vk = np.concatenate([p[0] for p in parts]) if parts else np.zeros((0, 3))
        Fk = np.concatenate([p[1] + off[i] for i, p in enumerate(parts)]) if parts else np.zeros((0, 3), np.int64)
        del parts
    del pts
    C.times["skin_close"] = round(time.time() - tt, 2)
    tt = time.time()
    Vk, Fk, C.cavities = _clean_shells(Vk, Fk, h)
    # what a grid pass after the first one lost (the closing, a rod about a voxel thick the
    # first pass caught narrower than it is): made a thin solid the same way, then checked
    say("Vehicle: clean skin, what the closing lost")
    _dv, pts, thin2 = _lost_outside(U, Fs, used, longest, Vk, Fk, h)
    del _dv
    if len(pts):
        Vk, Fk = _on_main(lambda: _sdf_main(Vk, Fk, h, points=pts, radius=SHEET_VOXELS * h))
        Vk, Fk, _c = _clean_shells(Vk, Fk, h)
        thin = np.union1d(thin, thin2)
    del pts, longest
    if len(thin):
        _sl, sid = _labelled_shells(Fs[thin], len(U))
        C.sheets = int(len(sid))
    C.times["skin_lost"] = round(time.time() - tt, 2)
    n_open, n_bad = _open_and_broken(Vk, Fk)
    if not len(Fk) or n_open or n_bad:
        _clock(C, "skin", t)
        return C.refuse(f"Clean skin: {n_open} open, {n_bad} broken edges")
    say("Vehicle: clean skin, checking the outline")
    views = _views(U, Fs, pixels)
    o = _outline_vs(views, Vk, Fk, pixels)
    C.gates["skin_outline_px"], C.gates["skin_outline_max_px"] = o["p99"], o["max"]
    C.times["skin_check"] = round(time.time() - tt, 2)
    if o["p99"] > OUTLINE_PX or o["max"] > OUTLINE_MAX:
        _clock(C, "skin", t)
        return C.refuse(*_outline_fail("Clean skin: outline", o, OUTLINE_MAX, views))
    inside = None
    if C.gets_in and lost_in.any():
        say("Vehicle: the inside")
        pts = _samples(U, Fs[lost_in], 0.5 * h)
        Vi, Fi = _on_main(lambda: _sdf_main(None, None, h, points=pts, radius=SHEET_VOXELS * h))
        del pts
        Vi, Fi, _c = _clean_shells(Vi, Fi, h)
        if len(Fi):
            n_open, n_bad = _open_and_broken(Vi, Fi)
            if n_open or n_bad:
                _clock(C, "skin", t)
                return C.refuse(f"Inside: {n_open} open, {n_bad} broken edges", "the inside")
            inside = (Vi, Fi)
    holes = f"Clean skin: {C.holes:,} holes closed" if C.holes else "Clean skin: closed, no holes"
    _say_rows(C, ("ok", holes))
    if C.loose:
        _say_rows(C, ("", f"Loose bits: {C.loose:,} dropped"))
    if C.sheets:
        _say_rows(C, ("", f"Thin parts: {C.sheets:,} made thin solids"))
    if C.gets_in:
        _say_rows(C, ("", "Inside: kept as its own piece" if inside is not None else "Inside: none found"))
    elif C.inside_faces:
        _say_rows(C, ("", "Inside: removed (player does not get in)"))
    _clock(C, "skin", t)

    # ------------------------------------------------------------------------ 2. wheels
    C.stage = "Wheels"
    t = time.time()
    say("Vehicle: finding the wheels")
    lo, hi = Vk.min(0), Vk.max(0)
    wheels = find_wheels(Vk, Fk, h)
    C.wheels_found = len(wheels)
    pieces = []
    if wheels:
        say(f"Vehicle: cutting {len(wheels)} wheels")
        # the body loses a round a little larger than each tread, across its whole span; the
        # wheel is what of the skin lies within its own shape turned about its axis (a band the
        # closing fused over the tread, above the axle, belongs to neither)
        cuts = [_cylinder(w, lo, hi, h) for w in wheels]
        round_max = max(SURFACE * L0, ROUND_VOXELS * h)
        C.gates["wheel_round_allowed"] = round(round_max / L0, 3)                 # (target edges)
        bands = [_band_points(w, lo, hi, h) for w in wheels]
        sd = _on_main(lambda: _distance_main(np.concatenate([b[0] for b in bands]), Vk, Fk, h))
        shapes, at = [], 0
        for w, (P, xs, rs) in zip(wheels, bands):
            _tick()
            d = sd[at:at + len(P)].reshape(len(xs), len(rs), -1)
            at += len(P)
            shapes.append(_wheel_shapes(Vk, Fk, w, d, xs, rs, h))
        if any(sh is None for sh in shapes):
            w = wheels[[sh is None for sh in shapes].index(True)]
            C.wheel_why = f"the {w.name} could not be measured"
        else:
            try:
                (Vb, Fb), inner = _on_main(lambda: _cut_main(Vk, Fk, cuts, shapes))
                pieces = _wheel_pieces(Vb, Fb, inner, wheels, h, round_max)
            except Stopped:
                raise
            except Exception as exc:                     # noqa: BLE001  (said, not raised)
                print(f"[forge] vehicle: the wheel cut failed: {exc!r}")
                pieces, C.wheel_why = [], "the cut failed"
            if not C.wheel_why and isinstance(pieces, str):
                pieces, C.wheel_why = [], pieces
    if pieces:
        C.gates["wheel_round"] = round(max(p.round for p in pieces[1:]) / L0, 3)     # (target edges)
        _say_rows(C, ("ok", f"Wheels: {len(wheels)} found, each its own piece"))
    else:
        pieces = [CarPiece("the body", "body", Vk, Fk)]
        if wheels:
            _say_rows(C, ("warn", f"Wheels: {len(wheels)} found, left in the body"), ("", f"  ({C.wheel_why})"))
        else:
            _say_rows(C, ("warn", "Wheels: none found on the ground"))
    if inside is not None:
        pieces.append(CarPiece("the inside", "inside", *inside))
    C.pieces = pieces
    _clock(C, "wheels", t)

    # ------------------------------------------------------------------------ 3. shares, reduction
    # The budget is shared by area seen (what is never seen: its area at INSIDE_SCALE times the
    # target edge). The seen pieces, the body and the wheels, are first reduced together: one
    # collapse over all of them spends each triangle where it keeps the shape best, so a wheel's
    # spokes are not starved by how little of them is seen. When that result fails a check,
    # each seen piece is reduced to its own share of the area seen. The first result that passes
    # every check is kept; when none does, the first one's failure is said.
    C.stage = "Reducing"
    t = time.time()
    say("Vehicle: sharing the budget")
    shown = [p for p in pieces if p.kind != "inside"]
    seen = _seen_areas(shown, L0)
    for p, sa in zip(shown, seen):
        p.seen = float(sa)
    wts = np.array([max(p.seen, p.area / INSIDE_SCALE ** 2) for p in pieces])
    shares = np.floor(C.budget * wts / wts.sum()).astype(np.int64)
    shares[int(np.argmax(wts))] += C.budget - int(shares.sum())
    for p, sh in zip(pieces, shares.tolist()):
        p.share = max(int(sh), 4)
    _clock(C, "shares", t)
    C.times["reduce"] = C.times["checks"] = 0.0
    t = time.time()
    for p in pieces:
        if p.kind == "inside":
            say("Vehicle: reducing the inside")
            C.where = p.name
            p.result, p.L, p.mends = _reduce(p.V, p.F, p.share)
    _clock(C, "reduce", t)
    names = "the body" if len(shown) == 1 else f"the body and {len(shown) - 1} wheels"
    first = first_rung = None
    for rung in RUNGS if len(shown) > 1 else RUNGS[-1:]:
        t = time.time()
        C.stage = "Reducing"
        if rung == "together":
            say(f"Vehicle: reducing {names} together")
            C.where = names
            res, L, counts = _reduce(*_joined([(p.V, p.F) for p in shown]), sum(p.share for p in shown))
            parts = _split_back(res, shown)
            lost = [p.name for p, r in zip(shown, parts) if r is None]
            for p, r in zip(shown, parts):
                p.result, p.L, p.mends = r, L, counts
        else:
            lost = []
            for i, p in enumerate(shown):
                say(f"Vehicle: reducing {p.name} ({i + 1} of {len(shown)})")
                C.where = p.name
                p.result, p.L, p.mends = _reduce(p.V, p.F, p.share)
        _clock(C, "reduce", t, add=True)
        t = time.time()
        C.stage, C.where = "Checks", ""
        say("Vehicle: checking the result")
        fail = ("Reducing: nothing of it was left", lost[0]) if lost else _checks(C, pieces, views, pixels)
        _clock(C, "checks", t, add=True)
        C.tried.append((rung, list(fail) if fail else None))
        C.rung_checks[rung] = {p.name: dict(p.checks) for p in pieces}
        C.rung_gates[rung] = dict(C.gates)
        if fail is None:
            C.rung = rung
            break
        if first is None:
            first, first_rung = fail, rung
    C.times["total"] = round(time.time() - t_all, 2)
    C.peak["total"] = round(_peak_mb(), 1)
    if C.rung is None:
        C.gates = dict(C.rung_gates.get(first_rung, C.gates))     # (the numbers of the rung said)
        return C.refuse(*first)
    if len(shown) > 1:
        _say_rows(C, ("", "Budget: body and wheels reduced together" if C.rung == "together"
                      else "Budget: each piece by the area seen"))
    _say_rows(C, ("", "Both sides kept (no mirror)"),
              ("ok", f"Triangles: {C.tris:,} of {C.budget:,}"),
              ("ok", "Outline: within 1 pixel from 8 views"),
              ("ok", "Slivers: none under 8 degrees"),
              ("ok", f"Thin on curves: {100 * C.gates['thin_share']:.1f}% under 15 degrees"),
              ("ok", f"Surface: within {C.gates['surface']:.2f} of a target edge"),
              ("", "Hard edges (60 degrees+): sharp and seam"),
              ("", "Panel lines, lights: baked in Steps 6, 7"))
    # world units: points back, a wheel's pivot at its centre, its spin axis across the car
    for p in pieces:
        p.result.V = fr.back(p.result.V)
        p.L *= fr.s
        if p.wheel is not None:
            p.pivot = fr.back(p.wheel.centre[None])[0]
            ax = np.zeros(3)
            ax[p.wheel.s] = 1.0
            p.axis = ax
    return C


def _checks(C: Car, pieces: list, views, pixels: int):
    """The checks of the reduced pieces: each closed with no edge of three faces, no corner under
    SLIVER_DEG, its surface within SURFACE target edges of what it came from (p99); of the whole
    car's triangles on curves at most THIN_SHARE_MAX thin (a corner under GUARD_DEG; a refusal
    names the piece with the largest share); its outline within OUTLINE_PX (p99) of the source's
    from 8 views, and moved at most the clean skin's largest difference plus what SURFACE target
    edges show as; the triangles within BUDGET_TOL of the budget. Fills p.checks and C.gates;
    returns None, or (what failed, where)."""
    for p in pieces:
        _tick()
        r = p.result
        ang = corner_angles(r.V, r.tris)
        n_open, n_bad = _open_and_broken(r.V, r.tris)
        surf = H.surface_error(p.V, p.F, r.V, r.tris, p.L)
        cur = _curved(r.V, r.tris)
        p.checks = {"tris": int(len(r.tris)), "under8": int((ang < SLIVER_DEG).sum()),
                    "curved": int(cur.sum()), "thin_curved": int(((ang.min(1) < GUARD_DEG) & cur).sum()),
                    "min_deg": float(ang.min()) if len(ang) else 180.0, "open": n_open, "broken": n_bad,
                    "surface": surf["p99"], "surface_max": surf["max"], "sharp": int(len(r.sharp))}
    C.tris = int(sum(p.checks["tris"] for p in pieces))
    whole = H._assemble([p.result for p in pieces])
    o = _outline_vs(views, whole.V, whole.tris, pixels)
    omax = OUTLINE_MAX + SURFACE * min(p.L for p in pieces) * pixels
    C.gates.update({"outline_px": o["p99"], "outline_max_px": o["max"], "outline_max_allowed_px": round(omax, 3),
                    "under8": int(sum(p.checks["under8"] for p in pieces)),
                    "thin_share": float(sum(p.checks["thin_curved"] for p in pieces)
                                        / max(sum(p.checks["curved"] for p in pieces), 1)),
                    "surface": float(max(p.checks["surface"] for p in pieces)),
                    "open": int(sum(p.checks["open"] for p in pieces)),
                    "broken": int(sum(p.checks["broken"] for p in pieces))})
    for p in pieces:
        k = p.checks
        if k["open"] or k["broken"]:
            return f"Not closed: {k['open']} open, {k['broken']} broken edges", p.name
        if k["under8"]:
            return f"Slivers: {k['under8']} corners under 8 degrees", p.name
        if k["surface"] > SURFACE:
            return f"Surface: {k['surface']:.2f} target edges off, {SURFACE:.2f} allowed", p.name
    if C.gates["thin_share"] > THIN_SHARE_MAX:
        worst = max(pieces, key=lambda p: (p.checks["thin_curved"] / max(p.checks["curved"], 1), -pieces.index(p)))
        return (f"Thin on curves: {100 * C.gates['thin_share']:.1f}% under 15 degrees, "
                f"{100 * THIN_SHARE_MAX:.0f}% allowed"), worst.name
    if o["p99"] > OUTLINE_PX or o["max"] > omax:
        return _outline_fail("Outline:", o, omax, views, pieces)
    if abs(C.tris / C.budget - 1.0) > BUDGET_TOL:
        return f"Triangles: {C.tris:,} of {C.budget:,}, {100 * BUDGET_TOL:.0f}% off allowed", ""
    return None


def _wheel_pieces(Vb, Fb, inner, wheels: list, h: float, round_max: float = math.inf):
    """The body and wheel pieces after the cut (without fins: _no_fins), each checked: closed, no
    edge of three faces, a wheel holding its centre and round (its tyre turned a quarter and half
    a turn about its axis lies within `round_max` of itself, p99: the surface gate, never finer
    than ROUND_VOXELS). A bit the cut left on the body round a wheel (outside the cut round its
    tread) is part of neither: it would not turn with the wheel, and the wheel would not be round
    with it; it goes (the outline check sees it if it showed). Returns the pieces, or the reason
    (text) they are not used."""
    Vb, Fb, _n = _no_fins(Vb, Fb)
    if not len(Fb):
        return "nothing of the body was left"
    lab, ids = _labelled_shells(Fb, len(Vb))
    areas = np.array([_area(Vb, Fb[lab == s]) for s in ids])
    main = ids[int(np.argmax(areas))]
    body_keep = lab == main
    for s in ids.tolist():
        if s == main:
            continue
        P = Vb[np.unique(Fb[lab == s])]
        home = -1
        for j, w in enumerate(wheels):
            r = np.hypot(P[:, w.a] - w.centre[w.a], P[:, 2] - w.centre[2])
            x = (P[:, w.s] - w.xi) * w.side
            if (r <= w.R + 3.0 * WHEEL_GAP * h).all() and (x >= -2.0 * WHEEL_GAP * h).all():
                home = j
                break
        if home < 0:
            body_keep |= lab == s
    Vbody, Fbody = _compact(Vb, Fb[body_keep])
    n_open, n_bad = _open_and_broken(Vbody, Fbody)
    if n_open or n_bad:
        return f"the body is not closed after the cut ({n_open + n_bad} edges)"
    out = [CarPiece("the body", "body", Vbody, Fbody)]
    for w, (Vw, Fw) in zip(wheels, inner):
        _tick()
        Vw, Fw, _n = _no_fins(Vw, Fw)
        if not len(Fw):
            return f"nothing came out for the {w.name}"
        n_open, n_bad = _open_and_broken(Vw, Fw)
        if n_open or n_bad:
            return f"the {w.name} is not closed after the cut"
        lo, hi = Vw.min(0), Vw.max(0)
        if ((w.centre < lo - h) | (w.centre > hi + h)).any():
            return f"the {w.name} does not hold its centre"
        p = CarPiece(w.name, "wheel", Vw, Fw, w)
        p.round = _round_off(Vw, Fw, w, h)
        if p.round > round_max:
            return f"the {w.name} is not round"
        out.append(p)
    return out


def _joined(meshes: list):
    """Points and triangles of several meshes as one."""
    off = np.cumsum([0] + [len(V) for V, _F in meshes])
    V = np.concatenate([np.asarray(V, np.float64) for V, _F in meshes])
    F = np.concatenate([np.asarray(F, np.int64) + off[i] for i, (_V, F) in enumerate(meshes)])
    return V, F


def _split_back(res: Result, pieces: list) -> list:
    """The reduced shells of pieces reduced together, back to their pieces: a collapse never
    joins two shells, so each reduced shell came from one piece; it goes to the piece most of
    its points lie nearest to (a vote, ties to the lower piece). A piece no shell went to gets
    None. Hard edges are found again per piece."""
    from mathutils.kdtree import KDTree
    V = np.concatenate([p.V for p in pieces])
    owner = np.concatenate([np.full(len(p.V), i) for i, p in enumerate(pieces)])
    kd = KDTree(len(V))
    for i, q in enumerate(V.tolist()):
        kd.insert(q, i)
    kd.balance()
    near = np.array([owner[kd.find(q)[1]] for q in res.V.tolist()], np.int64)
    lab, ids = _labelled_shells(res.tris, len(res.V))
    to = np.zeros(len(res.tris), np.int64)
    for s in ids.tolist():
        m = lab == s
        votes = np.bincount(near[np.unique(res.tris[m])], minlength=len(pieces))
        to[m] = int(np.argmax(votes))
    out = []
    for i in range(len(pieces)):
        Fi = res.tris[to == i]
        if not len(Fi):
            out.append(None)
            continue
        Vi, Fi = _compact(res.V, Fi)
        r = Result(Vi, Fi, np.zeros(len(Fi), np.int64), np.zeros(1, bool), np.zeros((0, 2), np.int64), "V")
        out.append(H.finish(r))
    return out


def _seen_areas(pieces: list, step: float) -> np.ndarray:
    """The area of each piece seen from outside: rays `step` apart from SEEN_DIRS directions
    over the whole sphere; the mean area a piece shows, times 4 (a convex shape seen whole
    shows a quarter of its area on average), so a piece seen whole counts its full area."""
    from mathutils import Vector
    if not pieces:
        return np.zeros(0)
    V = np.concatenate([p.V for p in pieces])
    off = np.cumsum([0] + [len(p.V) for p in pieces])
    F = np.concatenate([p.F + off[i] for i, p in enumerate(pieces)])
    pid = np.concatenate([np.full(len(p.F), i) for i, p in enumerate(pieces)])
    tree = H._tree(V, F)
    lo, hi = V.min(0), V.max(0)
    c = 0.5 * (lo + hi)
    R = 0.5 * float(np.linalg.norm(hi - lo)) + step
    corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]) - c
    hits = np.zeros(len(pieces))
    for d in H.view_dirs(SEEN_DIRS):
        _tick()
        u, w = H._basis(d)
        pu, pw = corners @ u, corners @ w
        xs = np.arange(math.floor(pu.min() / step), math.ceil(pu.max() / step) + 1) * step
        ys = np.arange(math.floor(pw.min() / step), math.ceil(pw.max() / step) + 1) * step
        base = c - d * (R + step)
        dv = Vector(d.tolist())
        for x in xs.tolist():
            row = base + x * u
            for y in ys.tolist():
                hit = tree.ray_cast(Vector((row + y * w).tolist()), dv, 2.0 * R + 2.0 * step)
                if hit[2] is not None:
                    hits[pid[hit[2]]] += 1
    return 4.0 * hits * step * step / SEEN_DIRS


def _delaunay(V, F) -> int:
    """Delaunay flips on near-flat edges (hardsurf's flip pass) until none helps: how many."""
    cosf = math.cos(math.radians(FOLD_DEG))
    flab = np.zeros(len(F), np.int64)
    ck = np.zeros(0, np.int64)
    done = 0
    for _ in range(200):
        _tick()
        k = H._flip_pass(V, F, flab, ck, len(V), cosf)
        done += k
        if not k:
            break
    return done


def split_long(V, F, longest: float, passes: int = 64):
    """Flats made even (P2.8): a quadric collapse fills a flat with a few needles across it.
    Delaunay flips first, then every edge longer than `longest` is split in its middle (the
    longest first, no two in one face at a time), flips again, until no edge is longer. A
    middle of an edge lies on the surface on a flat, and within the collapse's own error
    elsewhere. Returns (points, triangles)."""
    V = np.asarray(V, np.float64).copy()
    F = np.asarray(F, np.int64).copy()
    for _ in range(passes):
        _delaunay(V, F)
        T = Topo(F, len(V))
        el = np.linalg.norm(V[T.E[:, 0]] - V[T.E[:, 1]], axis=1)
        cand = np.flatnonzero((el > longest) & (T.count == 2))
        if not len(cand):
            break
        f0, f1 = H._edge_faces(T, len(F))
        order = cand[np.lexsort((cand, -np.round(el[cand] / longest, 9)))]
        used = np.zeros(len(F), bool)
        pick = []
        for e in order.tolist():
            a, b = f0[e], f1[e]
            if used[a] or used[b]:
                continue
            used[a] = used[b] = True
            pick.append(e)
        pick = np.array(pick, np.int64)
        m = len(V) + np.arange(len(pick))
        V = np.concatenate([V, 0.5 * (V[T.E[pick, 0]] + V[T.E[pick, 1]])])
        new = []
        for faces in (f0[pick], f1[pick]):
            Fo = F[faces]
            p, q = T.E[pick, 0][:, None], T.E[pick, 1][:, None]
            on = (Fo == p) | (Fo == q)
            k = np.argmax(~on, axis=1)                   # the corner across the edge
            r = Fo[np.arange(len(faces)), k]
            x = Fo[np.arange(len(faces)), (k + 1) % 3]
            y = Fo[np.arange(len(faces)), (k + 2) % 3]
            F[faces] = np.stack([x, m, r], 1)
            new.append(np.stack([m, y, r], 1))
        F = np.concatenate([F] + new)
    _delaunay(V, F)
    return V, F


def _reduce(V, F, share: int):
    """A closed piece reduced to `share` triangles: Blender's collapse to SEED_X times it, thin
    triangles mended, Forge's guarded collapse to the share (no corner under SLIVER_DEG made),
    mended again (under SLIVER_DEG, then under GUARD_DEG moving the surface up to its gate, so the
    few left lie where no change keeps the surface: along hard edges and narrow bends). When the mends
    took more than half the budget's tolerance, the guarded collapse runs once more aiming as
    much higher. Rods and knots still thin are pinched; shells of fewer than 4 triangles (two
    faces back to back, bounding nothing) are dropped. Hard edges are found last. Returns
    (Result, target edge, mend counts)."""
    V, F = np.asarray(V, np.float64), np.asarray(F, np.int64)
    A = _area(V, F)
    L = math.sqrt(max(A, 1e-30) / (EQ_TRI * share))
    seed = int(SEED_X * share)
    co, tr = (V, F) if len(F) <= seed else H.blender_collapse(V, F, seed)
    co, tr = split_long(co, tr, H.LONG * L)
    V1, F1, m1 = mend(co, tr, L)
    n = len(V1)
    counts = {"seed": int(len(tr)), "mend_seed": m1}

    def down(target):
        Fc, _l, _c, rounds = H.guarded_collapse(V1, F1, np.zeros(len(F1), np.int64), np.zeros(n, bool),
                                                np.full(n, -1, np.int64), np.zeros((0, 3), np.int64), target, L,
                                                guard=SLIVER_DEG)
        V2, F2 = _compact(V1, Fc)
        V3, F3, m3 = mend(V2, F2, L)
        V4, F4, m4 = mend(V3, F3, L, below=GUARD_DEG, move=SURFACE * L)
        return V4, F4, {"target": int(target), "guarded": int(len(Fc)), "rounds": int(rounds),
                        "mend8": m3, "mend15": m4}

    V4, F4, mm = down(min(share, len(F1)))
    if len(F4) < share * (1.0 - 0.5 * BUDGET_TOL) and len(F1) > share:
        V4, F4, mm = down(min(int(round(share * share / max(len(F4), 1))), len(F1)))
    counts.update(mm)
    if (corner_angles(V4, F4) < SLIVER_DEG).any():
        # the last few: a mend that may move the surface up to its gate
        V4, F4, counts["mend_last"] = mend(V4, F4, L, move=SURFACE * L)
    if (corner_angles(V4, F4) < SLIVER_DEG).any():
        # ... and on a rod or knot thinner than that, a pinch
        V4, F4, counts["unknot"] = unknot(V4, F4, L, SURFACE * L)
    # a shell of fewer than 4 triangles bounds nothing (two faces back to back): it goes
    lab = H.shells(F4, len(V4))
    small = np.bincount(lab, minlength=len(V4))[lab] < 4
    if small.any() and not small.all():
        counts["dropped"] = int(len(np.unique(lab[small])))
        V4, F4 = _compact(V4, F4[~small])
    res = Result(V4, F4, np.zeros(len(F4), np.int64), np.zeros(1, bool), np.zeros((0, 2), np.int64), "V")
    res = H.finish(res)
    return res, L, counts
