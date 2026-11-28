"""One cut verdict, measured on the ring where the cut will be made.

Before Step 4 cuts a part off the body (a tail, a trunk, a horn), it asks one question: can
this region be cut off cleanly and have its root hidden by a plug? The answer comes from the
ring itself - the closed line where the region meets the rest of the mesh - never from a name
or from how the region was found.

How:
  1. The ring. The region owns every face with a corner in it (as rescue.split_off cuts). The
     edges between its faces and the rest are chained into loops, walking round each vertex
     through the region's own faces, so two loops that touch at one vertex stay two loops.
  2. The fold. A cut looks best, and its plug hides best, in the fold where the part leaves
     the body. Each loop is moved to the cheapest closed path in a band of SNAP_RINGS rings on
     either side of it (snap_to_crease): an edge costs its length times exp(-SNAP_BETA x
     concavity), concavity from slightly smoothed normals (as density._detail_one measures
     detail), so the path is short and runs along the fold. The verdict is read there. A cut
     that also passes where the region ends stays there (it is never moved for nothing: the
     plug and the weld were made and checked on such rings); a ragged ring that fails where it
     is but passes at the fold is cut at the fold. When the band is not a clean ring round the
     part, the ring where the region ends is read (fall back to the unsnapped loop). The band
     is counted in rings of edges, so on a very fine mesh it is narrow against the part: there
     the fold is found only close to the ring, and a ragged ring further from it is refused
     (less change, never more).
  3. The measures of each loop (sections.loop_props for the loop's own properties):
       loops      how many places the region is joined to the rest: every loop counts, however
                  short (a thin strand on to the body still holds the part on); 0: a shell of
                  its own; 2 facing away from each other on one axis: the part passes through
                  something, like a grip
       Q          4 pi area / perimeter^2 of the loop smoothed SMOOTH_ROUNDS times and seen in
                  its own plane (an edge zigzag is no ragged root): 1 for a round root, small
                  for a slot or a ragged one. Q_raw is the plan's value on the loop as it is
                  (the ring_check table's ragged loop: Q_raw 0.15, Q 0.22)
       aspect     sqrt of the ratio of the loop points' two spreads: 1 round, small for a slot
       w_in       twice the largest circle inside the loop seen along its normal (a distance
                  map on a RASTER x RASTER grid): how thick the root really is
       planarity  rms distance of the loop from its plane, as a share of its radius
       star       the loop goes once round its centre after smoothing, as the plug's outline
                  does (rescue._star_radial): a cone plug from the axis can be built
       monotone   the loop turns back at most twice along its long axis (a wedge along the
                  middle of a slot cannot fold)
       slant      |n . a|: the loop's normal against the way the part leaves it (a, from the
                  ring to the middle of the part within three radii of it). Low: the part
                  leaves sideways, its root lies along the body
       neck       how far the part stands out beyond the ring's plane, against w_in. Low: a
                  pad lying on the body
       room       how deep the body goes under the ring (a ray from the ring's centre into
                  the body), against the root's radius (a slot: against half its width)
       girth      how much wider the body gets under the ring: slices every half root radius
                  for GIRTH_WALK radii, each across the line the body under the ring follows
                  (turned to follow a bend, or round a sharp elbow), against the ring's area. A
                  part meets the body where the body widens (sections.JUMP times and more) -
                  at once at a fold, or over a few radii where a long body tapers into its
                  tail; a ring round a limb that goes on past it as thin, straight or bent (the
                  forearm, under a hand grown into with its sword) is a cut across the limb,
                  not a root
       through    with one ring: straight on along the ring's axis, past the wide stretch under
                  it, the part comes out again as thick as it went in, the stretch between
                  thinner than the body's core (a grip through a fist, the blade side grown
                  alone) and not the ring's own mirror image (two tails out of one rump)
       core       the region holds the body's own thick core (CORE_SHARE of its measured
                  vertices thicker than CORE_THICK x the trunk) or the end of a limb
                  (limb_ends: limb_guard's terminals; while the limb guard is not there, the
                  ground band: a cut never reaches the ground). A limb guard that fails cuts
                  nothing
  4. The verdict: 'plug' (cut it, a cone plug fits), 'slot' (a long thin root: a wedge plug
     would fit, but split_off has only the cone for now, so a slot is kept with the body),
     'shell' (a piece of its own: taken whole) or 'none', with the first failing reason in
     plain words, in this order:
       'the limb check failed on this body: nothing is cut'
       'it takes part of the body itself'
       'it is joined to the body in N places' / 'it passes through the hand' (two rings)
       'its ring runs into a hole in the mesh' (an open ring: nothing below can be read)
       'it passes through the hand' (one ring: the part comes out again past the fist)
       'its ring cuts across a limb, not round the part's root'
       'its root lies along the body'
       'it sits flat on the body: no neck to cut at'
       'too little body under it to hide the joint'
       'its root is too irregular to cut cleanly'
     The first two and the cut across a limb (NOT_A_PART) say the region is the body or a
     limb, not a part: parts.one_sided_parts reads such a region with a twin as a pair in
     another pose. (A whole limb at its root reads 'plug' here - its ring is a real root; the
     plan keeps it as one of a pair, parts.has_twin or parts.twin_root.)
     rescue.split_off still makes the cut, and its own tests (a closed piece, a plug that
     neither shows nor folds) stay the final word.

Every threshold is a ratio of shapes (a loop against itself, a depth against a radius), so the
same body at x0.01 or x100 gets the same verdict. No set or dict order decides a result: loops
are walked from their lowest half-edge, ties go to the lowest vertex.

Calibration: done once on the test zoo and frozen; the numbers are in CALIBRATION below.
"""

from __future__ import annotations

import heapq
import math

import numpy as np

from . import sections

SNAP_RINGS = 3         # the crease is looked for within this many rings on either side of a loop
SNAP_BETA = 1.0        # how strongly the snapped loop prefers the fold (cost x exp(-beta concavity))
SNAP_NORMAL_ROUNDS = 3  # the normals are smoothed this many rounds before the fold is measured
SNAP_CAP = 4.0         # concavity counts up to this (in loop radii): a sharp notch is no free road
RASTER = 96            # w_in: the loop seen along its normal on a RASTER x RASTER grid
RASTER_PTS = 256       # ... resampled to at most this many points first
STAR_ROUNDS = 400      # the plug smooths its outline at most this many rounds (rescue._star_radial)
TURN_BACK = 0.05       # monotone: a turn back counts once it goes back this share of the length
FLOW_RADII = 3.0       # slant: the part's direction from its points within this many radii
COAXIAL = 0.8          # two loops on one axis: each normal within ~37 deg of the line between them
SMOOTH_ROUNDS = 4      # a loop is smoothed this many rounds along itself before its shape is read
CORE_THICK = 0.6       # core: thicker than this share of the trunk (grow_parts: "as thick as the trunk")
CORE_SHARE = 0.05      # ... on at least this share of the region's measured vertices
GROUND_BAND = 0.03     # no limb guard: the ground is within this share of the height above the
                       # lowest point (the limb guard's own band, limb_guard.GROUND_BAND)
LIMB_CHECK_FAILED = "limb check failed"   # limb_ends' kind when the limb guard is there but fails

# verdict cut-offs (shape ratios; see CALIBRATION)
SLANT_MIN = 0.62       # the part must leave its ring within 52 degrees of the ring's normal
NECK_MIN = 0.6         # it must stand out 0.6 root widths beyond the ring's plane
PLUG_Q = 0.55          # a round root: compact...
PLUG_ASPECT = 0.45     # ... not long and thin...
PLANAR_MAX = 0.36      # ... and nearly flat
ROOM_PLUG = 1.4        # the body goes at least 1.4 root radii deep under a round root
ROOM_SLOT = 1.4        # ... and 1.4 half-widths under a slot
GIRTH_STEP = 0.5       # girth: the body under the ring is sliced every half root radius...
GIRTH_WALK = 4.0       # ... for this many root radii, along the limb's own line...
GIRTH_TURN = (15.0, 30.0)   # ... each slice turned this many degrees from the last where a
                       # straight one grows or does not close (a tube bent round its own radius
                       # turns 29 degrees in half a radius)...
GIRTH_CORNER = (60.0, 90.0)   # ... and where none of those closes, this many, one root radius on
                       # (a sharp elbow turns at once)...
GIRTH_JUMP = sections.JUMP   # ... and a root is where a slice grows to this many times the
                       # root's area: where a limb meets the body its slice grows that much
GIRTH_BALL = sections.BALL_RADII   # ... looked at within this many root radii of the line
THROUGH_SLICES = 16    # passes through: the axis is sliced at most this many times

CALIBRATION = """
Calibrated once on the test zoo (tests/bodies_zoo.py: the 37 first-zoo bodies and the 3 zoo-v2
bodies, plain and +ai, 80 meshes) and frozen. Candidates: every region appendages.find and
parts.one_sided_parts ask the verdict about on them (334: 303 and 31; regions the grow step
already refuses as grown over the body are not asked), each also cut on its own by
rescue.split_off, whose outcome (piece taken, or refused) the verdict must predict for a part.
Two configurations, the same numbers in both: the branch alone (limb ends: the ground band) and
with the limb guard's ground contacts (U3). Each gap below is between the most extreme region
split_off takes and the most extreme one it refuses (or one the plan must keep); the cut-off
sits inside it, in its middle where the plan gave no value of its own.

- SLANT_MIN 0.62. The least slanted root split_off refuses for its slant is a blade along the
  forearm at 0.57 (0.52 on its +ai surface; capes 0.07-0.48); the most slanted roots the plan
  cuts and welds back are the +ai quadruped tails at 0.69 and 0.75 (the plain ones 0.80 and
  up; under the zoo's AI warp with other seeds, more noise or more blend, the lowest seen is
  0.686). The cut-off sits in that gap, 0.57-0.69. Inside it lie only roots refused for
  another reason: three cape pieces split_off refuses (0.637-0.656) and a +ai cape pad it takes
  (0.67), all with no neck. The two tails of tests/bodies.py that lie along the body as they
  leave it (kept with the body by design) read 0.49 on their ring and 0.55 at the fold. (The
  plan's 0.5 would let the blade through.)
- NECK_MIN 0.6 (the plan's value). The shortest neck split_off takes on a root the verdict cuts
  is 0.98 (a lump at the front of the dragon's head; tails, horns and spikes 1.3 and up); arm
  stubs lying on a bat wing are refused at 0.35, cape pads at 0.20 and 0.22 (one +ai cape pad
  at 0.16 is taken by split_off: the verdict keeps it, less change).
- PLUG_Q 0.55, PLUG_ASPECT 0.45 (the plan's values; the round family). Round roots split_off
  takes read Q 0.84 and up and aspect 0.59 and up; ragged roots it refuses read Q 0.40 at most
  (aspect >= 0.45), roots lying flat aspect 0.42 at most. Long roots split_off takes with its
  narrower cone shapes read aspect 0.41-0.42 (Q 0.55-0.57: an elephant's ear, a second wing
  pair) down to 0.23 (dragon wings): they read 'slot', kept with the body until the wedge plug,
  safe refusals.
- PLANAR_MAX 0.36, the middle of the gap. The least flat root split_off takes is 0.28 (an
  elephant's ear, a slot; round roots 0.12 at most); the flattest ragged root it refuses is
  0.44 (a wing of the second pair, +ai). (Close to the plan's 0.35.) A thick tail curled off a
  round rump (tests/bodies.py) reads 0.38 where it grew to and 0.16 at the fold: it is cut at
  the fold.
- ROOM_PLUG 1.4 (and ROOM_SLOT 1.4 half-widths; the plan's value). The shallowest body under a
  root the verdict cuts is 3.4 radii (the dragon's head lump); a wing root on a thin back reads
  0.34 radii (0.85 half-widths) and is refused. Nothing falls between.
- GIRTH_JUMP 1.8 = sections.JUMP, read on a walk of GIRTH_WALK 4 root radii in half-radius
  steps (GIRTH_STEP), each slice turned up to 30 degrees to follow a bend (GIRTH_TURN), or up to
  90 degrees one radius on round a sharp elbow (GIRTH_CORNER). Under every ring split_off takes
  as a plug (56) the body widens past JUMP within one radius (the lowest girth 2.07: a lump of
  the +ai dragon's head). Rings round a limb that goes on stay at 1.31-1.63 all the way: bat-wing
  and winged arms cut across (1.31), a blade with half the forearm (1.34), the sword grown into
  the hand, ringed on the forearm (1.58-1.63). Beyond the zoo (tests/test_rings.py and the
  bodies_zoo elbow option): a ring one to three radii past an elbow bent up to 90 degrees round
  1.5 of its radii reads 1.08-1.12, the zoo's arm bent 90 degrees at a sharp elbow and ringed
  there 1.30-1.35 (read straight at 1 and 2 radii, such a slice ran into the bend and did not
  close, which passed for a root: the hand with its sword was cut off a bent arm); a tail where
  a long body (2-3 tail radii wide, 2.4-3.3 times as long as wide) tapers into it widens past
  JUMP at 2-3 radii (2.18-2.61): a root, cut as before the verdict (read at 1 and 2 radii it was
  1.11-1.73: refused). The price of the longer walk: a ring across a limb within about 3.5
  radii of where the limb meets the body reads as a root (the zoo's straight arm ringed on the
  upper arm: 1.83). Such a limb has a twin; the plan never cuts it (parts.has_twin, twin_root).
- CORE_THICK x t_body also bounds 'it passes through the hand' with one ring: the zoo's sword
  whose grip runs on through the fist (bodies_zoo weapon through=True) comes out 0.32 trunk
  thicknesses past where the fist widened; the body between a pair of limbs (the torso between
  the shoulders, a rump between two tails, a head between horns) is 1 to 1.4 thick, and its far
  limb is the ring's own mirror image as well. No zoo region reads 'through'.
- CORE_THICK 0.6 of the trunk on CORE_SHARE 0.05 of the region. This deviates from the plan
  ('any vertex thicker than 0.5 x the trunk'): the thickness is measured with rays, and the rays
  from a root's vertices run into the body. Read the plan's way, 14 of the 71 regions the
  verdict cuts would be refused: the elephant's trunk (50-76 such vertices at its root in the
  face), antlers and a horn (1-8), the welded quadruped_shells tail (2), arms at the shoulder,
  the dragon's head lump (35-38). Regions refused for their thickness alone hold 6.4-28% of
  their measured vertices above 0.6 of the trunk (a lump of the finned quadruped's body, arms
  with their shoulder, a cannon on a shoulder); the most a region the verdict cuts holds is
  4.2% (the dragon's head lump). 0.05 sits between. 0.6 is the ratio grow_parts already reads
  as 'as thick as the trunk: not a part'.
- GROUND_BAND 0.03 of the height: the limb guard's own band (limb_guard.GROUND_BAND). It finds
  the same limb ends on the zoo as the limb guard's ground contacts: no verdict differs.
- Every loop counts as a place the region is joined (no length cut-off): on the zoo, the 12
  regions with a short loop besides their root are all refused anyway (wings joined at the
  back and the arm, cape pieces, a fin, a shield on the forearm).

Result, verdict against split_off (the product's own verdicts through parts.grow_parts):
- over all 334 regions: 227 agree (68%). The rest are mostly the limbs split_off would cut:
- refused as the body or a limb (NOT_A_PART): 114 (legs and tentacles reaching the ground,
  regions holding the body: 103; rings across a limb: 11), of which split_off would cut 97.
  These are the verdict's to refuse, not split_off's to cut.
- read as parts: 210 of 220 agree (95.5%). The one cut split_off refuses is the +ai tail of the
  finned quadruped (round, flat, room enough: its plain twin is taken - split_off's own plug
  test falls the other way on the noise). The nine refusals split_off would have cut: slots
  (dragon wings, a second wing pair, elephant ears: 8) and the flat +ai cape pad (1). All 53
  parts joined in 2+ places are refused by split_off too.
- no region the verdict cuts holds a vertex of a leg or of the ground band, or a piece of an
  arm cut across it without a twin (zoo ground truth). A whole arm at the shoulder reads 'plug'
  (its ring is a real root): with a matching twin (parts.has_twin) it is a pair; with a twin
  in another pose or holding something (an arm bent at the elbow, an arm with its sword: no
  match) parts.twin_root finds the twin leaving the body at the ring's mirror image, and the
  plan keeps it. Before this, the claim held only for straight arms: a bent arm, with or
  without a sword, was cut off at the shoulder.
- the walk under the ring, the turns round a bend or an elbow and the one-ring 'through'
  change none of these 334 verdicts (both configurations): the numbers above stand.
- the plan asks the verdict to agree with split_off on 95% of the candidates. Read literally
  (every region) it is 68%; on the parts 95.5% here (tests/test_rings.py's 20 bodies: 90%);
  on the parts without the slots 98%. The test holds all three; which one the plan meant is
  the lead's to decide.
- the fold changed 8 verdicts: elephant ears and two dorsal fins read 'slot' at the fold
  (ragged where they grew to), and the bird-wing arms, cut across where they grew to, read
  'plug' at the shoulder (twins). Before (the old ring tests): 250 of 379 agreed over all
  candidates, 105 cut parts split_off refused (every 'plan != run' line of the zoo).
"""

WHY_CORE = "it takes part of the body itself"
WHY_PLACES = "it is joined to the body in {} places"
WHY_THROUGH = "it passes through the hand"
WHY_ACROSS = "its ring cuts across a limb, not round the part's root"
WHY_ALONG = "its root lies along the body"
WHY_FLAT = "it sits flat on the body: no neck to cut at"
WHY_ROOM = "too little body under it to hide the joint"
WHY_RAGGED = "its root is too irregular to cut cleanly"
WHY_OPEN = "its ring runs into a hole in the mesh"
WHY_LIMB_CHECK = "the limb check failed on this body: nothing is cut"
WHY_EMPTY = "nothing to cut"
WHY_SLOT = "its root is a long thin slot: no hidden plug fits it yet"

CUTTABLE = ("plug", "shell")  # what split_off can cut today (a slot needs the wedge plug)
NOT_A_PART = (WHY_CORE, WHY_ACROSS)   # refusals saying the region is the body or a limb, not a part


# ---------------------------------------------------------------------------------------
# the mesh, as the few arrays the verdict reads

class Mesh:
    """Vertices, vertex normals, edges and faces as numpy arrays (faces as Blender keeps
    them: a start and a size per face into one list of corners)."""

    def __init__(self, co, nrm, ev, ls, lt, lv):
        self.co = np.asarray(co, np.float64).reshape(-1, 3)
        self.nrm = np.asarray(nrm, np.float64).reshape(-1, 3)
        self.ev = np.asarray(ev, np.int64).reshape(-1, 2)
        self.ls = np.asarray(ls, np.int64)
        self.lt = np.asarray(lt, np.int64)
        self.lv = np.asarray(lv, np.int64)
        self.n = len(self.co)
        self._edge_len = None
        self._face_of = None
        self._adj = None

    @classmethod
    def of(cls, src) -> "Mesh":
        """From a Mesh, a parts.MeshArrays (its space kept), a Blender mesh, or a tuple
        (vertices, faces) of plain arrays (faces: one list of corner indices per face)."""
        if isinstance(src, Mesh):
            return src
        if hasattr(src, "lv") and hasattr(src, "co"):
            return cls(src.co, src.nrm, src.ev, src.ls, src.lt, src.lv)
        if hasattr(src, "polygons") and hasattr(src, "vertices"):
            from .parts import MeshArrays
            a = MeshArrays(src)
            return cls(a.co, a.nrm, a.ev, a.ls, a.lt, a.lv)
        V, F = src
        return cls.from_faces(V, F)

    @classmethod
    def from_faces(cls, V, F) -> "Mesh":
        V = np.asarray(V, np.float64).reshape(-1, 3)
        F = [list(map(int, f)) for f in F]
        lt = np.array([len(f) for f in F], np.int64)
        ls = np.concatenate([[0], np.cumsum(lt)[:-1]]).astype(np.int64) if len(F) else np.zeros(0, np.int64)
        lv = np.array([v for f in F for v in f], np.int64)
        nxt = np.arange(len(lv)) + 1
        last = ls + lt - 1
        nxt[last] = ls
        a, b = lv, lv[nxt]
        e = np.unique(np.sort(np.stack([a, b], axis=1), axis=1), axis=0) if len(lv) else np.zeros((0, 2), np.int64)
        nrm = np.zeros_like(V)
        for f in F:                                  # Newell normals, area-weighted at the corners
            P = V[f]
            fn = 0.5 * np.cross(P, np.roll(P, -1, axis=0)).sum(axis=0)
            nrm[f] += fn
        ln = np.linalg.norm(nrm, axis=1, keepdims=True)
        nrm = np.where(ln > 0, nrm / np.maximum(ln, 1e-300), 0.0)
        return cls(V, nrm, e, ls, lt, lv)

    @property
    def edge_len(self) -> float:
        """Median edge length."""
        if self._edge_len is None:
            ev = self.ev
            w = np.linalg.norm(self.co[ev[:, 0]] - self.co[ev[:, 1]], axis=1) if len(ev) else np.ones(1)
            self._edge_len = float(np.median(w)) or 1e-12
        return self._edge_len

    def adjacency(self) -> tuple:
        """The vertex graph as (start of each vertex's neighbours, neighbours), built once:
        walks over it cost what they visit, not the whole mesh (AI meshes have millions of
        vertices)."""
        if self._adj is None:
            a = np.concatenate([self.ev[:, 0], self.ev[:, 1]])
            b = np.concatenate([self.ev[:, 1], self.ev[:, 0]])
            o = np.argsort(a * max(self.n, 1) + b, kind="stable")    # (each vertex's neighbours in order)
            self._adj = (np.searchsorted(a[o], np.arange(self.n + 1)), b[o])
        return self._adj

    def neighbours(self, idx: np.ndarray) -> tuple:
        """(neighbour, the vertex of idx it neighbours) for every edge out of idx."""
        start, nb = self.adjacency()
        idx = np.asarray(idx, np.int64)
        s, e = start[idx], start[idx + 1]
        cnt = e - s
        if not len(idx) or not cnt.sum():
            return np.zeros(0, np.int64), np.zeros(0, np.int64)
        pos = np.repeat(s - (np.cumsum(cnt) - cnt), cnt) + np.arange(int(cnt.sum()))
        return nb[pos], np.repeat(idx, cnt)

    def corner_next(self) -> np.ndarray:
        """For each corner, the next corner of its face."""
        nxt = np.arange(len(self.lv)) + 1
        nxt[self.ls + self.lt - 1] = self.ls
        return nxt

    def face_of(self) -> np.ndarray:
        """For each corner, its face."""
        if self._face_of is None:
            self._face_of = np.repeat(np.arange(len(self.ls)), self.lt)
        return self._face_of

    def owned(self, region: np.ndarray) -> np.ndarray:
        """The faces the region takes: those with a corner in it (rescue.split_off's rule)."""
        if not len(self.ls):
            return np.zeros(0, bool)
        return np.maximum.reduceat(region[self.lv].astype(np.int8), self.ls) > 0


def _mask(region, n: int) -> np.ndarray:
    r = np.asarray(region)
    if r.dtype == bool and r.shape == (n,):
        return r.copy()
    m = np.zeros(n, bool)
    m[r.astype(np.int64).ravel()] = True
    return m


def _rings_from(m: "Mesh", start: np.ndarray, limit: int, allowed=None) -> np.ndarray:
    """Hop distance from `start` (a bool mask) over the edges, up to `limit` (-1 beyond),
    through `allowed` vertices only when given."""
    d = np.full(m.n, -1, np.int64)
    d[start] = 0
    front = np.nonzero(start)[0]
    for k in range(1, limit + 1):
        nb, _src = m.neighbours(front)
        nb = np.unique(nb)
        nb = nb[d[nb] < 0]
        if allowed is not None:
            nb = nb[allowed[nb]]
        if not len(nb):
            break
        d[nb] = k
        front = nb
    return d


def _flood(m: "Mesh", seeds: np.ndarray, allowed: np.ndarray) -> np.ndarray:
    """Every allowed vertex joined to the seeds through allowed vertices."""
    out = seeds & allowed
    front = np.nonzero(out)[0]
    while len(front):
        nb, _src = m.neighbours(front)
        nb = np.unique(nb)
        nb = nb[allowed[nb] & ~out[nb]]
        out[nb] = True
        front = nb
    return out


# ---------------------------------------------------------------------------------------
# 1. the loops where the region meets the rest

def loops(mesh, region) -> list:
    """The closed lines where the region's faces meet the rest of the mesh, as
    [{"verts": vertex indices in order, "closed": bool}], each walked with the region's own
    faces on its left (for a mesh wound outward the loop's vector area then points from the
    body into the part). A loop that touches another at one vertex stays a loop of its own:
    at such a vertex the walk goes on through the region's faces. Openings of the mesh itself
    (an open tip) are not cut lines. Loops come longest first, ties by lowest vertex."""
    m = Mesh.of(mesh)
    region = _mask(region, m.n)
    if not region.any() or not len(m.ls):
        return []
    fown = m.owned(region)
    lv, ls, lt = m.lv, m.ls, m.lt
    near = np.zeros(m.n, bool)
    near[lv[np.repeat(fown, lt)]] = True
    fl = np.maximum.reduceat(near[lv].astype(np.int8), ls) > 0       # faces around the region's faces
    cm = np.repeat(fl, lt)
    corners = np.nonzero(cm)[0]
    nxt = m.corner_next()
    src, dst = lv[corners], lv[nxt[corners]]
    face = m.face_of()[corners]
    own = fown[face]
    n = m.n
    ukey = np.minimum(src, dst) * n + np.maximum(src, dst)
    uk, inv = np.unique(ukey, return_inverse=True)
    inv = inv.ravel()
    n_oth = np.bincount(inv, weights=(~own).astype(np.float64), minlength=len(uk))
    cut = own & (n_oth[inv] > 0)                     # a region's half-edge with a face of the rest
    if not cut.any():
        return []
    # the region's own half-edges by (start, end), to turn round a vertex through its faces
    hk = src * n + dst
    o_idx = np.nonzero(own)[0]
    o_key = hk[o_idx]
    order = np.lexsort((o_idx, o_key))
    o_key, o_idx = o_key[order], o_idx[order]

    def pos_of(c: int) -> int | None:
        """The local id of corner c (corners is sorted)."""
        j = int(np.searchsorted(corners, c))
        return j if j < len(corners) and corners[j] == c else None
    ci = np.nonzero(cut)[0]                                         # cut half-edges (local ids)
    cs, cd = src[ci], dst[ci]
    out_order = np.lexsort((cd, cs))
    ci, cs, cd = ci[out_order], cs[out_order], cd[out_order]
    by_start: dict = {}
    for i, s in zip(ci.tolist(), cs.tolist()):
        by_start.setdefault(s, []).append(i)

    def next_cut(h: int) -> int | None:
        """The cut half-edge after h: the next one out of its end vertex, turning through the
        region's faces (at a vertex where two loops touch, the one of this loop)."""
        v = int(dst[h])
        outs = by_start.get(v, [])
        if len(outs) == 1:
            return outs[0]
        if not outs:
            return None
        cur = h
        for _ in range(64):
            c = pos_of(int(nxt[corners[cur]]))
            if c is None:
                break
            if cut[c]:
                return c
            # the region's half-edge running the other way, in another of its faces
            k = int(dst[c]) * n + int(src[c])
            j = int(np.searchsorted(o_key, k))
            if j >= len(o_key) or o_key[j] != k:
                break
            cur = int(o_idx[j])
        return min(outs, key=lambda x: int(dst[x]))
    used = set()
    out = []
    for h0 in ci.tolist():
        if h0 in used:
            continue
        seq, h, closed = [], h0, False
        while True:
            used.add(h)
            seq.append(int(src[h]))
            h2 = next_cut(h)
            if h2 is None:
                break
            if h2 == h0:
                closed = True
                break
            if h2 in used:
                break
            h = h2
        if len(seq) >= 2:
            out.append({"verts": np.asarray(seq, np.int64), "closed": closed})
    co = m.co

    def perim(lp):
        P = co[lp["verts"]]
        P1 = np.roll(P, -1, axis=0) if lp["closed"] else P[1:]
        return float(np.linalg.norm(P1 - P[: len(P1)], axis=1).sum())
    for lp in out:
        lp["perimeter"] = perim(lp)
    out.sort(key=lambda lp: (-round(lp["perimeter"] / max(m.edge_len, 1e-300), 6), int(lp["verts"].min())))
    return out


# ---------------------------------------------------------------------------------------
# 2. the fold

def _local_edges(m: Mesh, idx: np.ndarray) -> np.ndarray:
    """The edges with both ends in idx (sorted vertex indices), as positions into idx."""
    inside = np.zeros(m.n, bool)
    inside[idx] = True
    nb, src = m.neighbours(idx)
    keep = inside[nb] & (src < nb)
    return np.stack([np.searchsorted(idx, src[keep]), np.searchsorted(idx, nb[keep])], axis=1)


def concavity(m: Mesh, idx: np.ndarray, scale: float, rounds: int = SNAP_NORMAL_ROUNDS) -> np.ndarray:
    """How sharply the surface folds inward at each vertex of idx (sorted indices; 0 where it
    bulges): the normals are averaged with their neighbours `rounds` times (density._detail_one
    measures detail on such slightly smoothed normals), then the most inward bend along any of
    a vertex's edges, per unit length, times `scale` (a length: the result has no unit),
    capped at SNAP_CAP. One value per vertex of idx."""
    idx = np.asarray(idx, np.int64)
    e = _local_edges(m, idx)
    k = len(idx)
    v = m.nrm[idx].copy()
    if not len(e):
        return np.zeros(k)
    deg = np.maximum(np.bincount(e[:, 0], minlength=k) + np.bincount(e[:, 1], minlength=k), 1).astype(np.float64)
    for _ in range(rounds):
        acc = np.zeros_like(v)
        for j in range(3):
            acc[:, j] = np.bincount(e[:, 0], weights=v[e[:, 1], j], minlength=k) + \
                np.bincount(e[:, 1], weights=v[e[:, 0], j], minlength=k)
        v = 0.5 * v + 0.5 * acc / deg[:, None]
    v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-300)
    co = m.co[idx]
    d = co[e[:, 1]] - co[e[:, 0]]
    l2 = np.maximum((d * d).sum(axis=1), 1e-300)
    bend = ((v[e[:, 1]] - v[e[:, 0]]) * d).sum(axis=1) / l2       # + bulging, - folding in
    kmin = np.full(k, np.inf)
    np.minimum.at(kmin, e[:, 0], bend)
    np.minimum.at(kmin, e[:, 1], bend)
    kmin[~np.isfinite(kmin)] = 0.0
    return np.clip(-kmin * scale, 0.0, SNAP_CAP)


def snap_to_crease(mesh, region, loop, walls=None, beta: float = SNAP_BETA, rings: int = SNAP_RINGS):
    """The cheapest closed path round the part within `rings` rings of `loop` (vertex indices
    in order): each edge costs its length times exp(-beta x concavity), so the path runs
    short and along the fold where the part leaves the body. Returns the new loop's vertices
    in order, or None when the loop stays: no cheaper path, or no clean band round it.
    `walls`: vertices the band may not use (the region's other loops)."""
    m = Mesh.of(mesh)
    region = _mask(region, m.n)
    L = np.asarray(loop, np.int64)
    k = len(L)
    if k < 3:
        return None
    onL = np.zeros(m.n, bool)
    onL[L] = True
    wall = _mask(walls, m.n) & ~onL if walls is not None else np.zeros(m.n, bool)
    # rings round the loop, then which side of it each one lies on
    reach = rings + SNAP_NORMAL_ROUNDS + 1
    d = _rings_from(m, onL, reach, allowed=~wall)
    near = (d >= 1) & ~wall
    part = _flood(m, region & near, near)
    body = near & ~part
    if not part.any() or not body.any():
        return None
    d_in = int(d[part].max())
    k_in = min(rings, d_in - 1)
    if k_in < 0:
        return None
    band = onL | (part & (d <= k_in)) | (body & (d <= rings))
    bidx = np.nonzero(band)[0]
    el = _local_edges(m, bidx)                       # (band edges, as positions into bidx)
    # position round the loop of every band vertex: that of its nearest loop vertex (ties: the
    # lowest), so a step over the loop's start is a step once round
    t = np.full(len(bidx), -1, np.int64)
    t[np.searchsorted(bidx, L)] = np.arange(k)
    big = np.iinfo(np.int64).max
    for _r in range(rings + 1):
        lo = np.full(len(bidx), big)
        a, b = el[:, 0], el[:, 1]
        sel = (t[a] >= 0) & (t[b] < 0)
        np.minimum.at(lo, b[sel], t[a[sel]])
        sel = (t[b] >= 0) & (t[a] < 0)
        np.minimum.at(lo, a[sel], t[b[sel]])
        new = (lo < big) & (t < 0)
        if not new.any():
            break
        t[new] = lo[new]
    if (t < 0).any():
        return None
    scale = float(sections.loop_props(m.co[L])["perimeter"]) / (2 * math.pi)
    widx = np.nonzero(d >= 0)[0]                     # (the band and a few rings round it)
    c = concavity(m, widx, scale)[np.searchsorted(widx, bidx)]
    la, lb = el[:, 0], el[:, 1]
    a, b = bidx[la], bidx[lb]
    length = np.linalg.norm(m.co[b] - m.co[a], axis=1)
    cost = length * np.exp(-beta * 0.5 * (c[la] + c[lb]))
    dt = t[lb] - t[la]
    w = np.where(dt < -k / 2, 1, np.where(dt > k / 2, -1, 0))       # crossing the loop's start
    # the original loop's own cost (a closed path of the same kind)
    ekey = {}
    for i, (x, y) in enumerate(zip(a.tolist(), b.tolist())):
        ekey[(x, y)] = i
        ekey[(y, x)] = i
    c0 = 0.0
    for i in range(k):
        j = ekey.get((int(L[i]), int(L[(i + 1) % k])))
        if j is None:
            return None
        c0 += cost[j]
    adj: dict = {}
    for i, (x, y) in enumerate(zip(a.tolist(), b.tolist())):
        adj.setdefault(x, []).append((y, float(cost[i]), int(w[i])))
        adj.setdefault(y, []).append((x, float(cost[i]), -int(w[i])))
    sources = sorted(set(int(v) for v in np.concatenate([b[w == 1], a[w == -1]]).tolist()))
    best, best_path = c0 * (1 - 1e-9), None
    for s in sources:
        dist = {(s, 0): 0.0}
        prev = {}
        heap = [(0.0, s, 0)]
        while heap:
            dv, v, lay = heapq.heappop(heap)
            if dv >= best:
                break
            if dv > dist.get((v, lay), math.inf):
                continue
            if v == s and lay == 1:
                path = [(v, lay)]
                while path[-1] != (s, 0):
                    path.append(prev[path[-1]])
                verts = [p[0] for p in reversed(path)][:-1]
                if len(set(verts)) == len(verts) and len(verts) >= 3:
                    best, best_path = dv, verts
                break
            for u, cu, wu in adj.get(v, ()):
                l2 = lay + wu
                if l2 not in (0, 1):
                    continue
                nd = dv + cu
                if nd < dist.get((u, l2), math.inf) - 1e-15:
                    dist[(u, l2)] = nd
                    prev[(u, l2)] = (v, lay)
                    heapq.heappush(heap, (nd, u, l2))
    if best_path is None:
        return None
    return np.asarray(best_path, np.int64)


def _region_inside(m: Mesh, region: np.ndarray, old: np.ndarray, new_walls: np.ndarray) -> np.ndarray | None:
    """The region bounded by new loops (`new_walls`, each within SNAP_RINGS rings of the old
    loops `old`): everything joined to the region's inner part without crossing them. None when
    they do not close it off: the part's side then reaches the body beyond the band."""
    d = _rings_from(m, old, SNAP_RINGS + 2)
    inner = region & ~new_walls
    if not inner.any():
        return None
    deep = inner & ((d < 0) | (d > SNAP_RINGS))
    if not deep.any():
        deep = inner & (d == d[inner].max())
    allowed = ~new_walls & (region | ((d >= 0) & (d <= SNAP_RINGS + 1)))
    out = _flood(m, deep, allowed)
    if (out & ~region & (d == SNAP_RINGS + 1)).any():
        return None
    return out


# ---------------------------------------------------------------------------------------
# 3. the measures of one loop

def _resample(P: np.ndarray, k: int) -> np.ndarray:
    """At most k points evenly along the closed polyline P."""
    if len(P) <= k:
        return P
    seg = np.linalg.norm(np.roll(P, -1, axis=0) - P, axis=1)
    s = np.concatenate([[0.0], np.cumsum(seg)])
    want = np.linspace(0.0, s[-1], k, endpoint=False)
    i = np.clip(np.searchsorted(s, want, side="right") - 1, 0, len(P) - 1)
    f = (want - s[i]) / np.maximum(seg[i], 1e-300)
    return P[i] + f[:, None] * (np.roll(P, -1, axis=0)[i] - P[i])


def inscribed_width(q: np.ndarray, grid: int = RASTER) -> float:
    """Twice the radius of the largest circle inside the closed 2D polygon q (k, 2): a
    distance map over a grid x grid raster of its box."""
    q = _resample(np.asarray(q, float), RASTER_PTS)
    lo, hi = q.min(axis=0), q.max(axis=0)
    if not np.all(hi > lo):
        return 0.0
    xs = np.linspace(lo[0], hi[0], grid)
    ys = np.linspace(lo[1], hi[1], grid)
    X, Y = np.meshgrid(xs, ys)
    px, py = X.ravel(), Y.ravel()
    inside = sections._in_polygon(q[:, 0], q[:, 1], px, py)
    if not inside.any():
        return 0.0
    px, py = px[inside], py[inside]
    a = q
    b = np.roll(q, -1, axis=0)
    ab = b - a
    l2 = np.maximum((ab ** 2).sum(axis=1), 1e-300)
    best = np.full(len(px), np.inf)
    for j in range(0, len(a), 64):                   # (in chunks: a big loop on a big raster)
        A, AB, L2 = a[j:j + 64], ab[j:j + 64], l2[j:j + 64]
        wx = px[:, None] - A[None, :, 0]
        wy = py[:, None] - A[None, :, 1]
        t = np.clip((wx * AB[None, :, 0] + wy * AB[None, :, 1]) / L2[None, :], 0.0, 1.0)
        dx = wx - t * AB[None, :, 0]
        dy = wy - t * AB[None, :, 1]
        best = np.minimum(best, np.sqrt(dx * dx + dy * dy).min(axis=1))
    return 2.0 * float(best.max())


def _is_star(a: np.ndarray) -> bool:
    """The 2D offsets a (k, 2) go once round the origin, always the same way, never through it."""
    th = np.arctan2(a[:, 1], a[:, 0])
    d = np.diff(np.append(th, th[0]))
    d = (d + math.pi) % (2 * math.pi) - math.pi
    return bool((np.all(d > 0) or np.all(d < 0)) and abs(abs(d.sum()) - 2 * math.pi) < 1e-3
                and np.all(np.linalg.norm(a, axis=1) > 1e-12))


def star_offsets(r: np.ndarray, rounds: int = STAR_ROUNDS):
    """The 2D offsets r (k, 2) of a loop from its axis, smoothed along the loop until the loop
    goes once round the axis, always the same way (star-shaped: a fan from the axis then never
    folds). (smoothed offsets, rounds it took), or None when it never does within `rounds`.
    The plug's own outline is made with this (rescue._star_radial), so the verdict and the plug
    agree on which rings a cone can close."""
    r = np.asarray(r, float)
    if len(r) < 3:
        return None
    for i in range(rounds):
        if _is_star(r):
            return r, i
        r = 0.5 * r + 0.25 * (np.roll(r, 1, axis=0) + np.roll(r, -1, axis=0))
    return None


def star_rounds(r: np.ndarray, rounds: int = STAR_ROUNDS) -> int | None:
    """How many smoothing rounds star_offsets needs for these offsets (None: never)."""
    got = star_offsets(r, rounds)
    return None if got is None else got[1]


def turns_back(s: np.ndarray, slack: float = TURN_BACK) -> int:
    """How often a closed sequence of positions along an axis turns back, counting a turn only
    once it has gone back `slack` of the whole range (a jagged edge does not count)."""
    s = np.asarray(s, float)
    if len(s) < 3:
        return 0
    h = slack * float(s.max() - s.min())
    if h <= 0:
        return 0
    i0 = int(np.argmin(s))                           # start at the lowest point: going up
    s = np.roll(s, -i0)
    turns, up, ext = 0, True, s[0]
    for x in np.append(s[1:], s[0]):
        if up:
            if x > ext:
                ext = x
            elif ext - x > h:
                turns, up, ext = turns + 1, False, x
        else:
            if x < ext:
                ext = x
            elif x - ext > h:
                turns, up, ext = turns + 1, True, x
    return turns + (0 if up else 1)                  # (back down at the start: its lowest point)


def smooth_loop(P: np.ndarray, rounds: int = SMOOTH_ROUNDS) -> np.ndarray:
    """The loop with each point moved halfway to the middle of its two neighbours, `rounds`
    times: a loop that runs along mesh edges zigzags at the scale of one edge, which would read
    as a ragged root. Wider bumps (a ragged cut many edges long) stay."""
    P = np.asarray(P, float)
    if len(P) < 5:
        return P
    for _ in range(rounds):
        P = 0.5 * P + 0.25 * (np.roll(P, 1, axis=0) + np.roll(P, -1, axis=0))
    return P


def measure(P, flow=None, part_pts=None, depth=None) -> dict:
    """The measures of one closed loop P (k, 3), with the loop's own vector area as its normal
    (sections.loop_props):
      Q, aspect, w_in, planarity, r (radius of a disc of the loop's area), perimeter, normal,
      centroid; star_raw (the loop itself goes once round its centre), star_rounds and star
      (after the plug's smoothing), turns and monotone (along the loop's long axis);
    and, when given, slant (|normal . flow|, flow the way the part leaves the loop), neck (how
    far part_pts stand out beyond the loop's plane, against w_in) and room (depth: how deep
    the body goes under the loop, against r; room_slot: against half of w_in)."""
    P0 = np.asarray(P, float)
    P = smooth_loop(P0)
    lp = sections.loop_props(P)
    n, c = lp["normal"], P.mean(axis=0)
    u, v = lp["u"], lp["v"]
    q = np.stack([(P - c) @ u, (P - c) @ v], axis=1)
    w_in = inscribed_width(q)
    # star: on the loop itself, round its own centre, as the plug sees it
    c0 = P0.mean(axis=0)
    q0 = np.stack([(P0 - c0) @ u, (P0 - c0) @ v], axis=1)
    th = np.unwrap(np.arctan2(q0[:, 1], q0[:, 0]))
    dth = np.diff(np.append(th, th[0] + 2 * np.pi * np.sign(th[-1] - th[0] or 1)))
    star_raw = bool(np.all(dth > 0) or np.all(dth < 0))
    sr = star_rounds(q0)
    xm = q - q.mean(axis=0)
    _lo, _hi, (ex, ey) = sections._eig2(float(xm[:, 0] @ xm[:, 0]), float(xm[:, 0] @ xm[:, 1]),
                                        float(xm[:, 1] @ xm[:, 1]))
    turns = turns_back(q @ np.array([ex, ey]))
    # roundness seen along the normal: the loop's area against its length in its own plane (a
    # ring that goes up and down over a curved rump is as round as it looks from the part;
    # how far it leaves its plane is planarity's business)
    L2 = float(np.linalg.norm(np.roll(q, -1, axis=0) - q, axis=1).sum())
    Q = 4.0 * math.pi * float(lp["area"]) / (L2 * L2) if L2 > 0 else 0.0
    out = {"Q": Q, "Q_raw": float(sections.loop_props(P0)["roundness"]), "aspect": float(lp["aspect_pts"]), "w_in": w_in,
           "planarity": float(lp["off_plane"]), "r": float(lp["r"]), "perimeter": float(lp["perimeter"]),
           "normal": n, "centroid": c, "star_raw": star_raw, "star_rounds": sr, "star": sr is not None,
           "turns": int(turns), "monotone": bool(turns <= 2)}
    if flow is not None:
        f = np.asarray(flow, float)
        ln = float(np.linalg.norm(f))
        out["slant"] = abs(float(n @ f)) / ln if ln > 0 else 0.0
    if part_pts is not None and len(part_pts):
        h = (np.asarray(part_pts, float) - c) @ n
        side = 1.0 if flow is None or float(n @ np.asarray(flow, float)) >= 0 else -1.0
        out["neck"] = float(max(0.0, (h * side).max())) / max(w_in, 1e-300)
    if depth is not None:
        out["depth"] = float(depth)
        out["room"] = float(depth) / max(out["r"], 1e-300)
        out["room_slot"] = float(depth) / max(0.5 * w_in, 1e-300)
    return out


# ---------------------------------------------------------------------------------------
# 4. the verdict

def decide(m: dict) -> tuple:
    """(kind, reason) from the measures of a region (see verdict): 'plug', 'slot', 'shell' or
    'none', with the first failing reason in plain words."""
    if m.get("limb_check_failed"):
        return "none", WHY_LIMB_CHECK
    if m.get("core"):
        return "none", WHY_CORE
    nl = int(m.get("loops", 0))
    if nl == 0:
        return "shell", ""
    if nl >= 2:
        return "none", WHY_THROUGH if m.get("through") else WHY_PLACES.format(nl)
    if not m.get("closed", True):
        return "none", WHY_OPEN                      # (no plane, no depth, no shape to read)
    if m.get("through"):
        return "none", WHY_THROUGH                   # (one ring: the part comes out past the fist)
    if m.get("girth", math.inf) < GIRTH_JUMP:
        return "none", WHY_ACROSS
    if m.get("slant", 1.0) < SLANT_MIN:
        return "none", WHY_ALONG
    if m.get("neck", math.inf) < NECK_MIN:
        return "none", WHY_FLAT
    round_ = m["Q"] >= PLUG_Q and m["aspect"] >= PLUG_ASPECT and m["star"] and m["planarity"] <= PLANAR_MAX
    if round_:
        if m.get("room", math.inf) < ROOM_PLUG:
            return "none", WHY_ROOM
        return "plug", ""
    if m["monotone"] and m["aspect"] < PLUG_ASPECT and m["planarity"] <= PLANAR_MAX:
        if m.get("room_slot", math.inf) < ROOM_SLOT:
            return "none", WHY_ROOM
        return "slot", WHY_SLOT
    return "none", WHY_RAGGED


def _through(a: dict, b: dict) -> bool:
    """Two loops on one axis with the part leaving each of them away from the other: the body
    between them is a sleeve the part passes through (a grip through a hand). A part between
    its two loops (a membrane from the back to the arm) bridges them instead."""
    n1, n2 = a["normal"], b["normal"]                 # (each pointing into the part)
    d = b["centroid"] - a["centroid"]
    ln = float(np.linalg.norm(d))
    if ln <= 0:
        return False
    d = d / ln
    r1, r2 = max(a["r"], 1e-300), max(b["r"], 1e-300)
    return (float(n1 @ d) <= -COAXIAL and float(n2 @ d) >= COAXIAL and max(r1, r2) <= 2.0 * min(r1, r2))


def _body_tris(m: Mesh, owned: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> np.ndarray:
    """Fan triangles (k, 3) of the faces the region does not take that have a corner in the
    box [lo, hi]: the body next to a ring, as the slices and rays under it see it."""
    co = m.co
    near = ((co >= lo) & (co <= hi)).all(axis=1)
    f = np.nonzero(~owned & (np.maximum.reduceat(near[m.lv].astype(np.int8), m.ls) > 0))[0]
    k = np.maximum(m.lt[f] - 2, 0)
    poly = np.repeat(f, k)
    j = np.arange(int(k.sum())) - np.repeat(np.cumsum(k) - k, k)
    base = m.ls[poly]
    return np.stack([m.lv[base], m.lv[base + j + 1], m.lv[base + j + 2]], axis=1).reshape(-1, 3)


def _room(m: Mesh, owned: np.ndarray, c: np.ndarray, into_body: np.ndarray, reach: float) -> float:
    """How deep the body goes under a ring: from its centre c along into_body, to where the
    ray leaves the body (faces the region does not take, within `reach` of c). `reach` when
    it does not leave within it."""
    co = m.co
    T = _body_tris(m, owned, c - reach, c + reach)
    if not len(T):
        return reach
    t, nr = sections.ray_hits(co, T, c, into_body, sheets=None)
    entered = None
    for ti, s in zip(t.tolist(), (nr @ into_body).tolist()):
        if ti > reach:
            break
        if s < 0 and entered is None:
            entered = ti                             # (the centre lay outside: the ray goes in here)
        elif s > 0:
            return ti - (entered or 0.0)
    return reach


class _Near:
    """Triangles T of a mesh, handed out by how near they come to a point: only those that
    can reach a ball round it (a slice within the ball reads the same from them, and costs
    what the ball holds, not the whole neighbourhood)."""

    def __init__(self, co: np.ndarray, T: np.ndarray):
        self.T = T
        P = co[T]                                    # (k, 3 corners, 3)
        self.c = P.mean(axis=1)
        self.rad = np.sqrt(((P - self.c[:, None, :]) ** 2).sum(axis=2).max(axis=1))

    def at(self, p: np.ndarray, ball: float) -> np.ndarray:
        d2 = ((self.c - p) ** 2).sum(axis=1)
        return self.T[d2 <= (ball + self.rad) ** 2]


def _slice_ratio(co: np.ndarray, T: np.ndarray, p: np.ndarray, n: np.ndarray, ball: float, area: float):
    """(the slice's loop round p as a share of `area`, the loop): the slice through p across
    n, within `ball` of p. inf when it does not close round p there; (inf, None) when no
    surface comes within the ball. (sections.loop_at's own pick of the loop round p,
    without the shells round it, which the girth does not read.)"""
    n = sections._unit(n)
    segs, keys, _tid = sections._cut(co, T, sections._valid(T), p, n)
    if not len(segs):
        return math.inf, None
    sec = sections._Slice(segs, keys, p, n).within(ball)
    solid = [lp for lp in sec if not lp["hole"]]
    if not solid:
        return math.inf, None
    held = [lp for lp in solid if lp["closed"] and lp["contains"](p)]
    if not held:
        return math.inf, solid[0]
    lp = min(held, key=lambda x: float(x["area"]))
    return float(lp["area"]) / area, lp


def _tilted(a: np.ndarray, deg: float) -> list:
    """The directions `deg` degrees off a, eight ways round it (a fixed frame from a alone,
    so the same a always gives the same list)."""
    u, v = sections._basis(a)
    t = math.radians(deg)
    return [math.cos(t) * a + math.sin(t) * (math.cos(k * math.pi / 4) * u + math.sin(k * math.pi / 4) * v)
            for k in range(8)]


def _under(m: Mesh, owned: np.ndarray, c: np.ndarray, into_body: np.ndarray, r: float, t_body=None) -> dict:
    """What lies under a ring (centre c, radius r, into_body its normal into the body), read
    on the faces the region does not take:
      girth    how much wider the body gets: the largest of its slices against the ring's
               area, walking in from the ring GIRTH_STEP root radii at a time for GIRTH_WALK
               radii. Each slice is across the limb's own line: the walk goes on from the
               middle of the last slice, the way the slices have gone so far. Where a straight
               slice grows or does not close (it runs into a bend), the slices turned
               GIRTH_TURN degrees are tried and the narrowest that closes kept (a tube's own
               section is its narrowest); where none of them closes (a sharp elbow, where the
               slice still meets the region's cut opening), the slices GIRTH_CORNER degrees off
               one radius on, the narrowest that closes and goes on as thick a step further.
               A limb that goes on past the ring (the forearm under
               a hand cut off with the sword it holds, straight or bent at the elbow) stays
               about as big as the ring all the way; under a root the body widens
               sections.JUMP times or more within it, or no slice closes round the line within
               GIRTH_BALL radii - also where the body narrows into the part over a few radii
               (a lizard's tail). inf when it widens past every slice that could close.
      walk     how many root radii the walk went before the body widened (GIRTH_WALK: it
               never did)
      through  the part passes through what it is fused into: going on straight along the
               ring's axis, past the wide stretch under the ring, the part comes out again on
               the other side as thick as it went in (a slice round the axis within JUMP of
               the ring's area), and the wide stretch between is thinner than the body's core
               (CORE_THICK x t_body along the axis): a grip through a fist. Through the body
               itself (two tails out of one rump, a pair of arms through the shoulders) is no
               grip. Read only when the body widened and t_body is known."""
    out = {"girth": math.inf, "walk": 0.0, "through": False}
    if r <= 0:
        return out
    co = m.co
    area = math.pi * r * r
    ball = GIRTH_BALL * r
    step = GIRTH_STEP * r
    reach = (GIRTH_WALK + GIRTH_BALL) * r
    T = _body_tris(m, owned, c - reach, c + reach)
    if not len(T):
        return out
    near = _Near(co, T)
    g, p0, a = 0.0, np.asarray(c, float), np.asarray(into_body, float)
    widened = False
    last = 1.0
    lag = 1.0 / math.cos(math.radians(GIRTH_TURN[0]))
    for k in range(int(round(GIRTH_WALK / GIRTH_STEP))):
        p = p0 + step * a
        Tp = near.at(p, ball)
        ratio, lp = _slice_ratio(co, Tp, p, a, ball, area)
        n_used = a
        # wider than the last by more than a slice turned the smallest turn would be: the line
        # may bend here, and the narrowest of the turned slices is the limb's own section. A
        # straight slice that still closes is compared with the small turns; one that does not
        # (a bend, a sharp elbow, or the body under a root) with the bigger ones
        if not ratio <= last * lag:
            best = (ratio, lp, a) if ratio < GIRTH_JUMP else None
            for deg in GIRTH_TURN if best is not None else GIRTH_TURN[1:]:
                for nt in _tilted(a, deg):
                    rt, lt = _slice_ratio(co, Tp, p, nt, ball, area)
                    if rt < GIRTH_JUMP and (best is None or rt < best[0]):
                        best = (rt, lt, nt)
            if best is None:
                # a sharp elbow: the limb goes on the other way one radius on, past the corner
                # (where the slice still meets the cut opening of the region), and on again as
                # thick a step further (the corner's own cap shrinks away there)
                cand = []
                for deg in GIRTH_CORNER:
                    for nt in _tilted(a, deg):
                        q = p0 + 2.0 * step * nt
                        rt, lt = _slice_ratio(co, near.at(q, ball), q, nt, ball, area)
                        if rt < GIRTH_JUMP:
                            cand.append((rt, len(cand), lt, nt))
                for rt, _i, lt, nt in sorted(cand, key=lambda x: (x[0], x[1])):
                    q = np.asarray(lt["centroid"], float) + step * nt
                    if 1.0 <= _slice_ratio(co, near.at(q, ball), q, nt, ball, area)[0] * GIRTH_JUMP < GIRTH_JUMP ** 2:
                        best = (rt, lt, nt)
                        break
            if best is None:
                g = max(g, ratio)
                widened = True
                break
            ratio, lp, n_used = best
        g = max(g, ratio)
        last = ratio
        cen = np.asarray(lp["centroid"], float)
        if n_used is not a:
            a = n_used                               # (turned: the limb goes on across the kept slice)
        else:
            d = cen - p0
            ln = float(np.linalg.norm(d))
            a = d / ln if ln > 0.25 * step else a
        p0 = cen
        out["walk"] = (k + 1) * GIRTH_STEP
    out["girth"] = g
    if widened and t_body:
        out["through"] = _passes_through(m, owned, c, into_body, r, float(t_body), out["walk"])
    return out


def _passes_through(m: Mesh, owned: np.ndarray, c: np.ndarray, a: np.ndarray, r: float, t_body: float,
                    walk: float) -> bool:
    """The part comes out again past the wide stretch under its ring (see _under: through):
    straight on along a from the ring's centre c, slices every GIRTH_STEP radii (at most
    THROUGH_SLICES of them), first wide (the body under the ring, or nothing round the axis
    within the ball), then again within JUMP of the ring's area round the axis on two slices
    in a row, the first within CORE_THICK x t_body of where it widened."""
    far = CORE_THICK * t_body
    length = (walk + GIRTH_STEP) * r + far
    step = max(GIRTH_STEP * r, length / THROUGH_SLICES)
    ball = GIRTH_BALL * r
    area = math.pi * r * r
    end = c + length * a
    T = _body_tris(m, owned, np.minimum(c, end) - ball, np.maximum(c, end) + ball)
    if not len(T):
        return False
    near = _Near(m.co, T)
    twin = np.array([-c[0], c[1], c[2]])             # the ring's mirror image (X: left-right)
    wide_at, out_at, out_c = None, None, None
    s = step
    while s <= length + 1e-12 * length:
        p = c + s * a
        ratio, lp = _slice_ratio(m.co, near.at(p, ball), p, a, ball, area)
        if ratio >= GIRTH_JUMP or not math.isfinite(ratio):     # (wide, or nothing round the axis)
            if wide_at is None:
                wide_at = s
            out_at = None
        elif wide_at is not None and ratio * GIRTH_JUMP >= 1.0:
            if out_at is None:
                out_at, out_c = s, np.asarray(lp["centroid"], float)
            elif s - out_at >= GIRTH_STEP * r * 0.999:
                # it comes out as a tube (a cap of the body's far side shrinks to nothing
                # within a step); its own twin coming out where the ring's mirror image is
                # (two tails out of one rump, a pair of arms) is a pair, not a grip
                return out_at - wide_at <= far and float(np.linalg.norm(out_c - twin)) > 2.0 * r
        else:
            out_at = None
        if wide_at is not None and s - wide_at > far and out_at is None:
            return False
        s += step
    return False


def _thick_core(region: np.ndarray, thick, t_body) -> tuple:
    """(share of the region's measured vertices thicker than CORE_THICK x the trunk, how many
    were measured). `thick`: {vertex: thickness} or an array over the mesh (NaN: unmeasured)."""
    if t_body is None or thick is None:
        return 0.0, 0
    idx = np.nonzero(region)[0]
    if isinstance(thick, dict):
        vals = np.array([thick[i] for i in idx.tolist() if i in thick], float)
    else:
        vals = np.asarray(thick, float)[idx]
        vals = vals[np.isfinite(vals)]
    if not len(vals):
        return 0.0, 0
    return float((vals > CORE_THICK * float(t_body)).mean()), len(vals)


def ground_band(me) -> list:
    """The stand-in for the limb guard's ground contacts while it is not there: every vertex
    within GROUND_BAND of the body's height above its lowest point (Z is up), as one 'ground'
    limb end. A region that reaches the ground is a leg, or what the body stands on."""
    co = Mesh.of(me).co
    if not len(co):
        return []
    z = co[:, 2]
    h = float(z.max() - z.min())
    if h <= 0:
        return []
    return [("ground", np.nonzero(z <= z.min() + GROUND_BAND * h)[0].astype(np.int64))]


def limb_ends(me, terminals=None) -> list:
    """The limb ends a cut may never take, as [(kind, vertex indices)]:
    - those given;
    - else limb_guard.terminals (ground contacts and verified joint markers) when the limb
      guard is there;
    - else the ground band (ground_band): the thickness core alone would let a leg through,
      so without the guard a cut never reaches the ground (fail toward less change).
    When the limb guard is there but fails, [(LIMB_CHECK_FAILED, no vertices)]: the verdict
    then cuts nothing, and says so."""
    if terminals is not None:
        return terminals
    try:
        from . import limb_guard
    except ImportError:
        return ground_band(me)
    try:
        if hasattr(me, "polygons"):
            return limb_guard.terminals(me)
        return limb_guard.terminals(None, arr=Mesh.of(me) if isinstance(me, tuple) else me)
    except Exception:                                   # noqa: BLE001 (any failure: cut nothing)
        return [(LIMB_CHECK_FAILED, np.zeros(0, np.int64))]



def verdict(me, region, terminals=None, thick=None, t_body=None, snap: bool = True) -> dict:
    """Can `region` (a bool mask or vertex indices) be cut off the mesh cleanly, its root
    hidden by a plug? `me`: a Blender mesh, a parts.MeshArrays (measured in its own space), a
    Mesh, or (vertices, faces) arrays.

    The verdict is read on the ring moved to the fold (snap_to_crease); when there is no clean
    band round the ring to look in, on the ring where the region ends. Where the cut is made:
    - the ring where the region ends, when it passes too: a cut that can be made where the
      detector found it is not moved (the plug and the weld were made and checked there);
    - the fold, when only the fold passes (a ragged ring a few rings from a clean fold);
    - nowhere, when the fold fails - even if the ring where the region ends would pass.

    Returns {"kind": 'plug' | 'slot' | 'shell' | 'none', "reason": plain words ('' for a plug
    or a shell), "loops": [{"verts", "closed", measures...}] of the ring that was read,
    "metrics": the measures the verdict read, "region": the region to cut (the region as given,
    or bounded by the fold), "snapped": whether the fold was read, "here": the verdict on the
    ring where the region ends}.

    terminals: [(kind, vertex indices)] limb ends; None: limb_ends' own (the limb guard's when
    it is there, else the ground band). Every region is checked against them before its ring
    is read, so the fold never makes a cut that reaches a limb end. thick / t_body: the
    region's measured thickness ({vertex: thickness} or a per-vertex array) and the trunk's
    (parts.trunk_thickness): with both, a region thicker than CORE_THICK of the trunk on
    CORE_SHARE of it is the body itself."""
    m = Mesh.of(me)
    reg = _mask(region, m.n)
    terms = limb_ends(me, terminals)
    v = _judge(m, reg, terms, thick, t_body)
    v["here"] = {"kind": v["kind"], "reason": v["reason"]}
    if not snap or not v["loops"] or v["metrics"].get("core"):
        return v
    lps, reg2, moved = _snap_all(m, reg, v["loops"])
    if not moved:
        return v
    # (the thickness the caller measured: only on the region itself - the grow step also
    # measured the thick body next to it, where it stopped)
    f = _judge(m, reg2, terms, thick, t_body, lps, within=reg)
    f["snapped"] = True
    f["here"] = v["here"]
    if f["kind"] in CUTTABLE and v["kind"] in CUTTABLE:
        f["region"] = reg                            # (both pass: the cut stays where it was found)
    return f


def _judge(m: Mesh, reg: np.ndarray, terms, thick, t_body, lps=None, within=None) -> dict:
    """verdict() on the ring as it is (its loops when the caller has them); the thickness core
    read on the vertices of `within` only, when given."""
    res = {"kind": "none", "reason": WHY_EMPTY, "loops": [], "metrics": {}, "region": reg, "snapped": False}
    if not reg.any() or reg.all():
        if reg.all():
            res["reason"] = WHY_CORE
            res["metrics"] = {"core": True}
        return res
    met: dict = {}
    share, measured = _thick_core(reg if within is None else reg & within, thick, t_body)
    met["core_share"], met["core_measured"] = share, measured
    failed = any(str(k) == LIMB_CHECK_FAILED for k, _v in (terms or ()))
    held = [str(k) for k, v in terms if str(k) != LIMB_CHECK_FAILED and reg[np.asarray(v, np.int64)].any()] \
        if terms else []
    met["terminals"] = held
    met["limb_check_failed"] = failed
    met["core"] = bool(share >= CORE_SHARE or held or failed)
    if lps is None:
        lps = loops(m, reg)
    # every line where the region meets the rest is a place it is joined, however short: a thin
    # strand on to the body still holds the part on (a mesh's own openings are no cut lines)
    real = lps
    met["loops"] = len(real)
    if not real or met["core"]:
        res["kind"], res["reason"] = decide(met)
        res["metrics"] = met
        res["loops"] = lps
        return res
    owned = m.owned(reg)
    for lp in real:
        P = m.co[lp["verts"]]
        lp0 = sections.loop_props(smooth_loop(P))
        c = smooth_loop(P).mean(axis=0)
        flow, near = _flow(m, reg, lp["verts"], lp0["r"], c)
        n = lp0["normal"]
        if flow is not None and float(n @ flow) < 0:
            n = -n                                   # (pointing into the part)
        # how deep the body goes under the ring, looked for within four of its radii (deeper
        # than that is room enough)
        reach = max(4.0 * lp0["r"], 2.0 * m.edge_len)
        depth = _room(m, owned, c, -n, reach) if lp["closed"] else 0.0
        mm = measure(P, flow=flow, part_pts=m.co[reg], depth=depth)
        mm["normal"] = n
        mm["flow_pts"] = int(near)
        lp.update(mm)
    main = real[0]
    met.update({k: main[k] for k in ("Q", "aspect", "w_in", "planarity", "r", "star", "star_raw", "star_rounds",
                                     "turns", "monotone", "slant", "neck", "room", "room_slot", "depth")
                if k in main})
    met["closed"] = all(lp["closed"] for lp in real)
    if len(real) == 1 and main["closed"]:
        u = _under(m, owned, main["centroid"], -main["normal"], main["r"], t_body)
        met["girth"], met["girth_walk"], met["through"] = u["girth"], u["walk"], u["through"]
    if len(real) == 2:
        met["through"] = _through(real[0], real[1])
    res["kind"], res["reason"] = decide(met)
    res["metrics"] = met
    res["loops"] = lps
    return res


def _flow(m: Mesh, reg: np.ndarray, verts: np.ndarray, r: float, c: np.ndarray):
    """The way the part leaves a loop: from the loop's centre to the middle of the part's
    vertices within FLOW_RADII x r of the loop over the surface (rings of edges). (direction
    or None, how many vertices it rests on)."""
    onL = np.zeros(m.n, bool)
    onL[verts] = True
    k = int(min(max(math.ceil(FLOW_RADII * r / max(m.edge_len, 1e-300)), 2), 200))
    d = _rings_from(m, onL, k, allowed=reg | onL)
    near = reg & (d >= 1)
    if not near.any():
        return None, 0
    f = m.co[near].mean(axis=0) - c
    ln = float(np.linalg.norm(f))
    return (f / ln if ln > 0 else None), int(near.sum())


def _snap_all(m: Mesh, reg: np.ndarray, lps: list) -> tuple:
    """Every loop moved to its crease, the region rebuilt inside the new loops and its loops
    measured again. (loops, region, moved); the old ones when anything does not close."""
    walls_all = np.zeros(m.n, bool)
    for lp in lps:
        walls_all[lp["verts"]] = True
    new_walls = np.zeros(m.n, bool)
    moved = False
    for lp in lps:
        if not lp["closed"]:
            new_walls[lp["verts"]] = True
            continue
        others = walls_all.copy()
        others[lp["verts"]] = False
        nl = snap_to_crease(m, reg, lp["verts"], walls=others if others.any() else None)
        if nl is None:
            new_walls[lp["verts"]] = True
        else:
            new_walls[nl] = True
            moved = True
    if not moved:
        return lps, reg, False
    new = _region_inside(m, reg, walls_all, new_walls)
    if new is None or not new.any():
        return lps, reg, False
    lps2 = loops(m, new)
    if len(lps2) != len(lps):
        return lps, reg, False                       # (the snap changed how it is joined: keep the old)
    return lps2, new, True
