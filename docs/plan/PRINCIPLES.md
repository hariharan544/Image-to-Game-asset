# Forge topology principles (four books, by topic)

## 0. How to use this file
This file merges four books by topic, for Forge's mobile assets (GTA-like open world, Unity URP, 3-15k triangles).

**Books:**
- **E**: Topology Basics (Elementza).
- **C**: Mastering Topology and Hard Surface Modeling (ThomasColin3D).
- **PP**: Pushing Points Topology Workbook Vol 1-2 (William Vaughan).
- **SC**: Squeaky Clean Topology in Blender (M. Stepping, 2022), section 15.

**Citations:** [E-T3 p.1], [C-T7 p.13], [PP-WA01 V1 p.10].
- "V1 p.N" is a Vol 1 file page (printed N-5); "V2 p.N" is a Vol 2 printed page.
- PP ids: WA = V1 p.1-54; V = V1 p.55-119; PPE = V1 p.120-130 and V2 p.47-60; W2a = V2 p.1-20; PPW2-B = V2 p.21-46.
- Figure tags (section 13): [E-D#], [C-D#], [PP1a/PP1b/PPc/PP2a/PP2b-L#].
- Merged rules cite every source.

**Marks:**
- Mobile game: Applies / Applies with changes / Not for mobile (kept in its topic so nobody re-adds it).
- (proposed): the threshold is Forge's own; the books give few numbers.
- Unmarked numbers are a book's, or Forge's tolerances: shape loss 0.008 of model size; 0.0012 x size per vertex; sag 4%.

**Words:** "le" = local mean edge length (all sizes are ratios, so checks are scale-free); "zone" = deforming (joints, face rings, blend shapes, damage), curved, flat static, or glossy (paint, glass, chrome, wet skin); "joint band" = within 0.5 limb radius of a bend; "pole" = an interior vertex with other than 4 edges; "black dot" = one with 2; "gate" = every change runs on a copy and is checked, and a refusal leaves the mesh unchanged, with a reason.

**Tiers:**

| Tier | Triangles |
|---|---|
| Hero | 12-15k |
| Story NPC | 7-8k |
| Pedestrian | LOD0 3-5k (crowd 600-1,000) |
| Car | 10-15k (traffic 3-5k) |
| Prop | 200-2,000 |
| Building piece | 100-1,500 |

**For the director:** this section, the headings, and section 14.

## 1. What a mesh is for decides the rules

### 1.1 Strictness follows what the mesh does
- Rule: Deforming (or subdivided) meshes need all-quad, even, flowing topology; others are judged on shape and shading only. PP's three kinds: static (still clean: "you never know when you'll be asked to make a car dance"), deforming, and sculpt base (even, unstretched faces).
- Sources: [C-T1 p.6, 9], [PP-WA01 V1 p.10, 16]
- Mobile game: Applies with changes. Per-part deform_kind: none, rigid moving (doors, wheels; cut at the pivot), skinned, damage (car panels), or blend shapes. The sculpt-base spacing rule covers everything code deforms without bones.
- Forge applies it: The ask-first step stores type, tier and deform_kind before Step 4, which picks the rule profile; partmap and joints mark the bands.
- Check: deform_kind set for every part; findings suppressed outside their zone; damage panels: edge <= 5% of vehicle length, aspect p95 <= 2.5 (proposed); blend shapes: size ratio <= 2.0 for 95%.

### 1.2 Flat versus curved
- Rule: Triangles, n-gons, poles and uneven spacing are harmless on flats but pinch on curves.
- Sources: [C-T2 p.6, 9, 13, 76]
- Mobile game: Applies. Measure on the dense source.
- Forge applies it: Label faces from the spread of source normals (density bending score).
- Check: Flat = p95 normal spread <= 3° and dihedrals < 2° (proposed).

### 1.3 Hero versus background
- Rule: Rings, loops, sides and budgets follow tier and camera distance; references are guides.
- Sources: [PP-W2a-13 V2 p.2, 12], [PP-WA12 V1 p.16], [C-T14 p.68-71], [PP-V28 V1 p.109]
- Mobile game: Applies with changes (14.10).
- Forge applies it: The tier sets budgets, ring sets and limits.
- Check: Every count check reads the tier.

## 2. Clean mesh basics

### 2.1 Manifold
- Rule: Two faces per edge, no holes, no internal faces (an internal face shows as a sharp line), no bowties or stacked faces. Fix: merge, recalculate normals, delete loose, select non-manifold.
- Sources: [C-T9 p.56-59, 112]
- Mobile game: Applies with changes: declared unseen openings are allowed.
- Forge applies it: The final gate after every cut, plug, weld and fix.
- Check: All = 0: non-manifold edges, bowties, duplicates, coplanar overlaps (1% le, 1°), loose elements, zero-area faces (< 1e-6 of mean).

### 2.2 Doubled points
- Rule: Booleans, spins, arrays and mirroring leave hidden duplicates; always merge and hunt floaters.
- Sources: [C-T10 p.35, 59, 86-87, 112, 116]
- Mobile game: Applies. Merge at 1e-3 le (proposed), never the book's 0.001 m, so lips never weld.
- Forge applies it: Cleanup, welds, arrays, export.
- Check: Unjoined pairs < 1e-3 le = 0; merge count reported.

### 2.3 T-junctions
- Rule: Crossing edges need a vertex.
- Sources: [C-T23 p.82-83]
- Mobile game: Applies (pixel cracks, cage errors).
- Forge applies it: The final gate splits and welds.
- Check: Vertices within 1e-3 le of a foreign edge = 0.

### 2.4 Black dots
- Rule: Two-edge interior vertices hide as quads in statistics (from auto-retopo and spins); always dissolve them.
- Sources: [PP-V2 V1 p.57-62, 78, 80]
- Mobile game: Applies: they kink shading and break loop walking.
- Forge applies it: dissolve_verts after Step 4, after every fix, and at the gate.
- Check: = 0; face pairs sharing 2+ edges = 0.

### 2.5 Normals
- Rule: Consistent outward normals.
- Sources: [C-T24 p.53, 112]
- Mobile game: Applies; apply mirror scale first (Unity culls back faces).
- Forge applies it: Cleanup and finalize recalculate.
- Check: Consistent winding; positive closed volume; >= 95% of open-shell rays escape (proposed).

### 2.6 Scale, transforms, origin
- Rule: Apply scale and transforms before measuring or export; real scale; world centre (the lattice is the exception).
- Sources: [C-T25 p.45, 54-55, 96, 112]
- Mobile game: Applies. 1 unit = 1 m; origin at ground (axle for wheels).
- Forge applies it: finalize.export.
- Check: Scale 1 and rotation 0 (1e-5); person 1.4-2.1 m, car 3.5-5.5 m (proposed).

### 2.7 Operations leave clean geometry
- Rule: Plain extrudes by perpendicular faces leave internal faces (use extrude manifold); booleans need watertight, clean, density-matched inputs, and the messy area rebuilt.
- Sources: [C-T11 p.32-35, 102-103]
- Mobile game: Applies (split_off, plug, weld, crease cut).
- Forge applies it: Transactions check 2.1, 2.2, 2.8 and 4.7 on the region plus 2 rings.
- Check: Region defects = 0; seam edge ratio 0.67-1.5 (proposed).

### 2.8 No slivers
- Rule: No long thin triangles (from booleans, insets on sparse curves).
- Sources: [C-T12 p.32, 36], [E-T3 p.1-2]
- Mobile game: Applies; they also waste GPU work and break LODs.
- Forge applies it: Rotate, collapse or re-triangulate, then check the fit.
- Check: Triangle angle >= 8° and aspect <= 8 (C); E asks 15° (14.4); quad edge ratio <= 4, corners 30-150° (proposed).

### 2.9 Quads where the surface bends
- Rule: Quads on curved and deforming areas; triangles only on flat static ones; stay clean while editing.
- Sources: [C-T3 p.6, 9, 84-85], [E-T12 p.4, 6]
- Mobile game: Applies with changes: a working-mesh rule (skinning and LODs use loops; Forge picks the triangulation).
- Forge applies it: Joint triangles are joined, slid by rotation, or 3-quad split.
- Check: quad_ratio >= 0.95 deforming, >= 0.85 elsewhere (proposed); joint triangles 0 (E) or <= 2% off the bend ring (C): 14.5.

### 2.10 N-gons never reach export
- Rule: N-gons only on flats; convert with tools, never by hand.
- Sources: [C-T4 p.9, 107-111]
- Mobile game: Applies with changes: 0 n-gons in export (Unity fans them into slivers).
- Forge applies it: Planar convex: beauty-triangulate; else split by count (2.11); else grid fill or bridge (the last rung, 14.9).
- Check: Export n-gons = 0; planar (<= 1% of edge) and convex (proposed).

### 2.11 Split n-gons by side count
- Rule: Even counts give quads, odd leave one triangle ("removes any and all control" otherwise).
  - 5: quad + triangle.
  - 6: one split (3 directions; keep the flow), or a centre point minus the X, or weld opposite edges.
  - 7: quad + 5-gon, then quad + triangle.
  - 8: centre point minus 4 diagonals, 2x2 (text p.45 says two; figure four).
  - 9: 4 quads + 1 triangle.
  - 10: 6 quads.
  - 24-cap: refill.

  Poke an even 2k-gon and drop alternate spokes for k quads.
- Sources: [PP-WA08 V1 p.40-49], [PP-V26 V1 p.74, 75, 79, 84]
- Mobile game: Applies with changes: in deforming, curved and glossy zones instead of _split_ngons' beauty triangulation (14.15). A centre of n/2 edges: 4 is pole-free; n >= 12 grid-filled.
- Forge applies it: Splits continue outside edges; odd leftovers go to 2.16.
- Check: Triangles = n mod 2; centre <= 5; splits within 25° (proposed).

### 2.12 Forge picks every diagonal
- Rule: A triangle is always flat; warped quads render as holes; after "Triple", reconfigure the diagonals.
- Sources: [PP-WA03 V1 p.20], [PP-V25 V1 p.56], [E-T12 p.4, 6]
- Mobile game: Applies: Blender, the bake and Unity share diagonals.
- Forge applies it: Warp > 10°: the diagonal with less sag (deforming: at the peak pose; glossy: by normal error; flat: the shorter); triangulate before the bake.
- Check: Warp > 30° at rest on curves = 0 (proposed); exported = baked triangles.

### 2.13 Triangles come in pairs
- Rule: Lone triangles are hardest; even sets become quads; plan even counts ("Gilligan's island").
- Sources: [PP-WA04 V1 p.21, 26, 41, 44, 46], [PP-WA15 V1 p.21, 41, 46]
- Mobile game: Applies. 3T + 4Q = 2E, and a patch's odd faces share the parity of its border, so every triangle has a partner. Forge makes all ring and cap counts even.
- Forge applies it: Find problems pairs odd faces (cheap paths, avoiding joints and creases).
- Check: Odd faces mod 2 = border mod 2; Forge rings even; triangles from Forge cuts = 0.

### 2.14 Least invasive fix first
- Rule: Reuse edges; delete-and-refill (Fill Quads, Bridge) is the last resort; fix triangles locally, never with loops across the model.
- Sources: [PP-WA07 V1 p.28-29, 48], [C-T21 p.46-48, 84-85]
- Mobile game: Applies (C: with changes; curved and deforming zones only).
- Forge applies it: Ladder: join edge, spin, path re-pair, row collapse or slice, grid fill. C: join if the dihedral is < 10°; slide to a hidden flat; 3-quad split.
- Check: Rung named; grid fills <= 10% (proposed); <= 3 faces added per triangle.

### 2.15 Remove a single triangle
- Rule: A triangle ends a loop. Remove it by:
  1. deleting a loop;
  2. collapsing the ring to a border;
  3. cutting a pair and deleting the shared edge;
  4. loop-slicing (3 directions).

  Chase it first, by spins or a temporary turn; a triangle-quad edge does not return after 3 spins.
- Sources: [PP-WA05 V1 p.22-25], [PP-WA10 V1 p.53-54], [C-T21 p.46-48]
- Mobile game: Applies with changes: end at a partner, an opening or a hidden flat; remove rows where dense, add (~2 triangles per face) where sparse.
- Forge applies it: fixtools L2 scores the moves on copies.
- Check: No n-gons; ratio <= 2.0; shape <= 10% worse; chase <= 8 faces (proposed).

### 2.16 Pair two triangles
- Rule: Two triangles are a quad in disguise: delete a shared edge; cut a bowtie (6-edge point); collapse or slice in-loop pairs; "Triple" a path and re-pair (the author's favourite); or spin one to the other. C: 2 triangles + a quad = 3 quads.
- Sources: [PP-WA06 V1 p.26-37], [PP-V3 V1 p.55, 56, 74, 75], [C-T21 p.46-48, 84-85]
- Mobile game: Applies (V3: with changes). The path method keeps points: 2 triangles + n quads become n+1 quads.
- Forge applies it: "Pair triangles": minimum-weight matching, re-pair, projected smooth, corner spins.
- Check: Exported triangles unchanged; corners 45-135°; zone triangles 0 (even count) or 1 hidden (odd).

### 2.17 Leftovers go where they cannot hurt
- Rule: Leftover triangles and n-gons sit in flats, away from borders, creases and deforming areas.
- Sources: [PP-WA16 V1 p.38, 40]
- Mobile game: Applies; glossy counts as visible.
- Forge applies it: Chases end on still flats.
- Check: Near edges or joints: 0 deforming, <= 2% static (proposed).

## 3. Density and size changes

### 3.1 Change size gradually
- Rule: No packed-to-wide jumps (E's plate warps where rows funnel into the notch); detail adds density only round itself, then back gradually.
- Sources: [E-T3 p.1-2], [C-T6 p.12, 31, 33-35, 119]
- Mobile game: Applies (C: with changes). Jumps smear shading, stretch skin and break bakes; denser face, hands and silhouette are fine if gradual.
- Forge applies it: density._smooth caps the change at 2x per ring; ladders, not fans; a projected relax.
- Check: E: linear ratio <= 2.0 (95%), <= 3.0 max. C: area ratio <= 2.0 (95%), <= 4.0 max; region edge CV <= 0.35 (proposed). Decision: 14.3.

### 3.2 Square quads within a region
- Rule: Spread edges evenly so faces are squares.
- Sources: [E-T4 p.2]
- Mobile game: Applies with changes: square, not equal size (14.2).
- Forge applies it: Adaptive size plus a projected relax.
- Check: Aspect median <= 1.3, p95 <= 2.0; corners 60-120° for 90%; CV <= 0.3 (proposed).

### 3.3 Enough density, no more
- Rule: Enough edges for details and corners, no more.
- Sources: [E-T5 p.2]
- Mobile game: Applies with changes: within the class budget; surface detail goes to the normal map.
- Forge applies it: Budgets per part; density weighted to silhouette and joints.
- Check: Loss <= 0.008; silhouette <= 1 px from 8 views (proposed); chord <= chord_limit.

### 3.4 Every loop earns its place
- Rule: Start very low poly; add only where needed; sharpen only the corners that need it.
- Sources: [E-T6 p.2, 4, 6], [C-T27 p.11, 40-44]
- Mobile game: Applies (E: with changes): the lowest count that holds shape and motion; keep deformation loops.
- Forge applies it: A transactional redundancy pass outside joints, features, seams and sharps.
- Check: E: Hausdorff < 0.1%, silhouette < 0.5 px, normals < 2°; C: < 0.2% (all proposed; 14.6).

### 3.5 Reduction patterns
- Rule: Local reductions stop loops near their detail ("most important skill", C). C: 2:1, 3:1, 4:2:1, 5:3:1, 6:4:2:1 (each merge a 3/5 pole pair). PP units: 1:1, 2:1 diagonal, 2:1 turn, 3:1, 4:1, 4:2 trapezoid, 4:2 kite, 5:1 via 5:3, 5:3; combinations 3:2, 5:2, 8:3, 8:4, 10:4, 12:5, 14:6.
- Sources: [C-T5 p.11-12, 115], [PP-V16 V1 p.104-106]
- Mobile game: Applies: "Poly" versions, poles on hidden flats.
- Forge applies it: Leak flagging; a unit library and planner.
- Check: Leak = > 3 faces below 0.5 x target (proposed); units <= 2 rows, >= 3 edges apart.

### 3.6 Join rows with different counts
- Rule: Inset the centre faces on the smaller side, delete the front faces and bridge (any even difference: 6 to 4, 10 to 6); repeat >= 3 rows deeper.
- Sources: [PP-V15 V1 p.95-96]
- Mobile game: Applies to welds and plugs.
- Forge applies it: Odd difference: add a hidden vertex first.
- Check: No triangles; poles >= 3 apart; seam ratio 0.67-1.5.

### 3.7 Density follows deformation, not area
- Rule (PP figures): Dense eye, nose and mouth rings; large cheek and skull quads; hands and face several times denser than the body; shafts ~2:1-3:1 along the bone; elbow V, knee oval; flat hard-surface strips up to ~10:1.
- Sources: [PP-WA19 V1 p.7, 15-16], [PP-PPE8 V1 p.120, 121, 125, 128; V2 p.60]
- Mobile game: Applies with changes: cheek edges ~3x lid edges; twist zones keep rings.
- Forge applies it: Region factors; trial ring removal on shafts.
- Check: Cheek/lip 2.5-4; shaft median <= 2.0; joints <= 1.3; straight tubes <= 4; flats unlimited with angles >= 8°; face and hands >= 3x torso (proposed; 14.2).

### 3.8 Add detail locally
- Rule: "Think globally, detail locally": rows die in features (columella rows end in the nostrils); "when possible, choose to localize the detail" (head-round loops waste rows at the back); slice chosen strips (step 20); the first control loop is eye-cheekbone; 10% adding, 90% adjusting.
- Sources: [PP-V14 V1 p.92-93], [PP-W2a-09 V2 p.9, 10, 20], [PP-PPW2-B05 V2 p.23], [PP-PPE5 V2 p.49-50]
- Mobile game: Applies (V14, B05, PPE5: with changes): end loops in rings or reductions, not over the crown (14.14).
- Forge applies it: Density requests; refuse loops that leak.
- Check: Loop ends on rings; loss -30% per 100 triangles; back/front head edge >= 1.5 (proposed).

### 3.9 Curvature needs density and projection
- Rule: Insets on sparse curves pinch: add density and shrinkwrap onto a perfect copy ("industry standard"), masked.
- Sources: [C-T13 p.36-37, 49-51, 62-64, 89-93]
- Mobile game: Applies with changes: the copy is the dense source.
- Forge applies it: conform and carve after every fix.
- Check: Within 0.0012 x size; sag <= 4%.

### 3.10 Even spacing along loops
- Rule: Space loop edges evenly (Relax, Space).
- Sources: [C-T16 p.72-77, 104]
- Mobile game: Applies: relax on the surface, then project.
- Forge applies it: Curved-zone relax, features pinned.
- Check: Loop CV <= 0.25; 95% of quads 45-135° (proposed).

## 4. Poles

### 4.1 Pole kinds and the 5-edge limit
- Rule: C: 3-, 5- and 6+-poles (worst); any number on flats. PP: never more than 5 edges; place poles (a skull-top 3-pole). E: no edge fans into one point.
- Sources: [C-T7 p.13-14], [PP-WA11 V1 p.17, 27], [E-T13 p.1, 5-6]
- Mobile game: Applies (C, WA11: with changes): no 6+ on smooth faces except hard-rim caps and tiny tips (14.1); poles off joints and creases.
- Forge applies it: Auto fix splits 6+ points and moves poles to still areas.
- Check: 6+ = 0 (E: 0.5%); fans = 0; poles >= 2 apart (14.12).

### 4.2 Place poles strategically
- Rule: Few poles, off surface edges (dents, worst when shiny), never touching (one spin splits a pair).
- Sources: [PP-V5 V1 p.68, 69, 81, 82]
- Mobile game: Applies.
- Forge applies it: Pole energy = sum |valence - 4| x weight (3 on creases and the centre line, 2 joints and curves, 1 flat) + 2 per pole-pole edge + 4 per 6+.
- Check: Creases pole-free; poles <= 3% deforming, <= 6% elsewhere (proposed).

### 4.3 Fixes add no poles
- Rule: The spun edge matters: one choice made two new 5-poles, another none.
- Sources: [PP-V7 V1 p.70]
- Mobile game: Applies.
- Forge applies it: Reject candidates that add 2-ring poles.
- Check: New poles = 0; energy falls.

### 4.4 Move and remove 3-poles
- Rule: Recipes: 3 quads become 2; a 4-polygon step becomes 3; two poles (6 polygons) become 4; a lens vanishes; chase a pole one loop per spin; move down (spin, collapse) or up (bevel, collapse, slice).
- Sources: [PP-V4 V1 p.59-62, 71, 72, 78, 80]
- Mobile game: Applies. Index: sum(4 - valence) + sum(4 - sides) = 4 x Euler characteristic (8 for a sphere), so poles vanish only with an opposite defect.
- Forge applies it: 2-ring rewrite rules ("Move pole").
- Check: The index sum is unchanged after every fix.

### 4.5 Clear a 6-pole
- Rule: One rotation clears the jaw-line 6-pole under the ear; otherwise collapse 2-4 faces into a point and rejoin (step 34: 8 triangles, 4 deletes; "ideal").
- Sources: [PP-PPE4 V2 p.47], [PP-PPW2-B13 V2 p.37]
- Mobile game: Applies; only the end state counts.
- Forge applies it: "Spin edge" scores sum((valence - 4)^2); the fallback is pointmerge.
- Check: Deforming 6+ = 0; aspect p95 <= 2.0; faces not up.

### 4.6 Collapse a ring through a pole
- Rule: Collapsing the rings through both sides of a pole removes it with a strip.
- Sources: [PP-V27 V1 p.76, 78]
- Mobile game: Applies; it saves triangles.
- Forge applies it: Used when the strip is redundant (3.4).
- Check: Hausdorff < 0.1%.

### 4.7 Poles at extrusion bases
- Rule: Extrusions leave base poles (the tragus 6-pole, steps 34-36); check every extrude.
- Sources: [PP-PPW2-B14 V2 p.36-38]
- Mobile game: Applies (bases are joints).
- Forge applies it: Check base rings after plugs and welds.
- Check: No 6+ within 1 ring of a base.

### 4.8 Centre line and symmetry
- Rule: No pole on the centre line; quad loops on both sides (5 X fixes; mirrored spins are the favourite). Slice a loop onto the plane, or rings go odd. Model with symmetry; a centre strip until the centerline step (V2 p.49).
- Sources: [PP-V6 V1 p.73-77], [PP-PPE3 V2 p.49], [PP-W2a-11 V2 p.7, 15]
- Mobile game: Applies (W2a-11: with changes; the end state): the mirror weld makes 6-poles; a centre loop enables mirrored UVs, shapes and weights.
- Forge applies it: Spin-away or bevel-slice at the plane; bisect straddlers.
- Check: Plane valence != 4 = 0; 99% twins within 1e-3 le (PPE3: 0.01; 14.18).

### 4.9 Round shapes
- Rule: UV-sphere poles pinch when shiny; use quad spheres (8 corner 3-poles).
- Sources: [C-T8 p.60-64]
- Mobile game: Applies with changes: flat caps may fan; eyeballs (14.7) and tips (8.2) are exceptions.
- Forge applies it: Curved caps get a grid or circle-in-grid ([C-D11]).
- Check: Curved fans = 0; flat = <= 2% of radius off plane (proposed).

### 4.10 Caps
- Rule: Fill with quads. An 8-sided cap is an 8-gon, a fan, a 2x2 or a 3x1; an a x b grid fits N = 2(a + b).
- Sources: [C-T22 p.74, 80-81, 109-111], [PP-V18 V1 p.117]
- Mobile game: Applies (V18: with changes): flat caps are n-gons (N - 2 triangles); curved caps grids (12: 3x3; 16: 4x4); no SubD rim ring.
- Forge applies it: Plugs pick a + b = N/2.
- Check: Curved plug quad ratio >= 0.9 (proposed); 4 corner 3-poles.

### 4.11 Domes: a quad at the apex
- Rule: Bulges (chest, kneecap, bolt) have rings round an apex quad: ~8 spokes, ~3 rings, corner poles on flatter ground.
- Sources: [PP-PPE10 V1 p.122, 126, 127]
- Mobile game: Applies with changes: 2 rings; tiny bolts baked.
- Forge applies it: Apex poles replaced by circle-in-grid caps.
- Check: Apex inside a quad; poles >= 2 rings out (proposed).

## 5. Edge loops and flow

### 5.1 Flow follows the shape
- Rule: "Gravity flow": edges meet the outline and creases squarely; the first loop runs parallel.
- Sources: [E-T10 p.4-6]
- Mobile game: Applies (hip and shoulder: 14.8).
- Forge applies it: Crease trace, slide, cut.
- Check: followed >= 0.9; 80% of edges at 90 +/- 25°; joint rings within 20° of the bone (proposed).

### 5.2 Redirect, then re-spread
- Rule: Remove fighting edges, reroute, then re-spread evenly.
- Sources: [E-T11 p.5]
- Mobile game: Applies.
- Forge applies it: A projected relax of the zone plus 2 rings.
- Check: CV <= 0.35; shape <= 10% worse.

### 5.3 Spin an edge
- Rule: "The art of topology is the ability to control the flow of geometry by redirecting edge and polygon loops." A spin reroutes flow with no new faces: quad edges have 3 positions, triangle edges 2; one spin turns two loops 90° (used at the nose wing, head top, ear helix). Never spin edges sharing a vertex together.
- Sources: [PP-WA09 V1 p.36-37, 51-53], [PP-V1 V1 p.55-66, 69-72, 77, 81], [PP-PPW2-B01 V2 p.21, 22, 33, 38]
- Mobile game: Applies: free, and IDs are kept.
- Forge applies it: "Turn edges" searches up to 3 spins, scored by pole energy and alignment.
- Check: Counts unchanged; energy lower; corners >= 30° (proposed).

### 5.4 Turn flow 45°
- Rule: Planned pole clusters: the four-pole construct, X (3 to 4: two 3-poles and two 5-poles), Y (2 to 3: one 3-pole); e.g. in front of the ear.
- Sources: [PP-V8 V1 p.79, 89, 90, 94]
- Mobile game: Applies: on low-motion skin only.
- Forge applies it: Templates where loops are 30-60° off target.
- Check: Field error < 15° (proposed).

### 5.5 Loops copy muscles
- Rule: Loops copy the muscles (~5-6 lip loops on the reference, ~3 on the cage) and ease selection.
- Sources: [PP-WA12 V1 p.7, 16-17]
- Mobile game: Applies with changes: loops only where the face moves; also rig, seam and LOD handles.
- Forge applies it: Tier guides; a loop walker.
- Check: Mouth loops: hero 3, NPC 2, background 1; eye: 3 / 2 (proposed; 14.10).

### 5.6 Keep loops continuous
- Rule: Judge a pole fix by the loop it makes ("more importantly creates a clean loop"; "sets us up for future edits").
- Sources: [PP-PPW2-B03 V2 p.21, 22, 33]
- Mobile game: Applies with changes: Forge's later steps need continuous loops.
- Forge applies it: A continuity pass.
- Check: Needed loops closed (100%).

### 5.7 Rings round openings
- Rule: Openings and details get rim-parallel rings that contain their density.
- Sources: [C-T20 p.12, 74, 117-118]
- Mobile game: Applies: face rings are rig loops; holes take 1-2.
- Forge applies it: Face kit, crease cuts, plugs.
- Check: >= 1 ring static, >= 2 deforming; CV <= 0.3 (proposed).

### 5.8 Group inset makes a ring
- Rule: A "Group" inset (99.9% of the time, "extremely important") rings any island with quads, changing nothing outside; use it where edge bevels fail (the laugh line). Corners add 3/5 pole pairs.
- Sources: [PP-V9 V1 p.84, 85, 91-93], [PP-W2a-03 V2 p.11, 14, 16-17]
- Mobile game: Applies: one quad per border edge.
- Forge applies it: "Ring round area": inset, slide, project, gate.
- Check: Faces = border edges; poles only at corners.

### 5.9 Ring counts from blocks
- Rule: A k x k block gives a 4k ring (2x2 for 8, 4x4 for 16); a x b gives 2(a + b). PP: eye 3x2 (10), mouth 3x3 (12), ear 3 (8), neck 12 faces (~14).
- Sources: [PP-V10 V1 p.63, 97, 98], [PP-PPW2-B07 V2 p.25, 27, 29, 45]
- Mobile game: Applies: N a multiple of 4; heroes double the face rings (eye 16-20, mouth 20-24).
- Forge applies it: "Cut round feature"; minimums (proposed): eye 10/16, mouth 12/20, ear 8, neck 12-16 (14.10).
- Check: Even rings; circle residual <= 2% (proposed).

### 5.10 Ridges by moving loops
- Rule: Move existing loops onto ridges (antihelix, lips: "no new geometry").
- Sources: [PP-PPW2-B15 V2 p.39, 43]
- Mobile game: Applies.
- Forge applies it: Slide the nearest loop first.
- Check: Ridges followed >= 70% (proposed).

### 5.11 Folds: lens loop
- Rule: Bevel a few edges (round level 1) and collapse the ends; push the lens in or out.
- Sources: [PP-V21 V1 p.99]
- Mobile game: Applies with changes: only silhouette or joint folds; the rest baked.
- Forge applies it: Valleys > 0.5 le (proposed) get a lens.
- Check: Lens aspect <= 4.

## 6. Faces
Rings from the opening outward:
- **Eye:** rim, lid, orbit, mask.
- **Mouth:** rim (wet line), lip border, mouth ring, inner laugh + nose, laugh line.

### 6.1 Eyes

#### 6.1.1 Eye layout
- Rule: Inset a 3x2 block per eye, inset again into a slit, and make lids and cavity like the mouth (steps 22, 23, 42). Four loops surround it: margin, lid, orbit, bridge-cheek. Each lid has 3 spans; corner edges exit along the eye axis. The lid margin has 2-3 thickness loops; dense heads have 5-6 socket rings.
- Sources: [PP-PPW2-B09 V2 p.25, 26, 44], [PP-PPE11 V2 p.56-58; V1 p.120, 122]
- Mobile game: Applies with changes. Painted eyes: rim + 1 ring. Blinking eyes: 3 rings + a pocket. Heroes: rim >= 16; 1 thickness ring.
- Forge applies it: The face kit guides the rim; turns align the exits.
- Check: Loops >= 2 static, >= 3 blinking; rim even, >= 10 NPC or >= 16 hero; exits within 20° (proposed); no rim poles.

#### 6.1.2 Eye mask
- Rule: Inset 10 faces (2x5) over both eyes and the bridge: a ring that "protects the geometry that makes up the eyes", with a U at each temple.
- Sources: [PP-W2a-04 V2 p.11, 20]
- Mobile game: Applies with changes: lid weights reach 0 on it; none on crowd LODs; ~14 edges; one per eye on side-eyed animals.
- Forge applies it: "Ring round area" within ~1.8 r of each eye, snapped to the brow and cheek valleys.
- Check: Loop at 1.3-2.2 r; >= 3 inner rings hero (opening >= 12), >= 2 street; blink moves it < 1% of r (proposed).

#### 6.1.3 Eyeball
- Rule: A separate sphere with its pole at the pupil on the gaze axis; iris and pupil sit on rings.
- Sources: [PP-W2a-14 V2 p.2], [PP-PPE11 V2 p.56-58]
- Mobile game: Applies (PPE11: with changes): 12 x 8 truncated (face kit); against C: 14.7.
- Forge applies it: face_parts eyeball with the pole on the measured axis and a ring at the iris.
- Check: Pole within 2° (PPE11: 5°); iris within 0.25 ring spacing (W2a-14: 0.5) (14.18).

### 6.2 Mouth

#### 6.2.1 Mouth layout and cavity
- Rule: Inset a 3x3 block and flatten it into a slit; inset again for the lips; push 3 times for the cavity (3 rings + 3x3 cap); shape the lips with no new geometry; close the mouth if there are no teeth (steps 24, 39-41). Loops: wet line, lip border, mouth ring, nose-and-mouth loop.
- Sources: [PP-PPW2-B10 V2 p.27, 40-43]
- Mobile game: Applies with changes: a cavity (~90 triangles) only when the jaw opens; closed mouths keep slit + ring; bind pose with lips touching.
- Forge applies it: Face kit 6.2-6.3; the outer loop is traced from the cheek-muzzle valley.
- Check: Rim even >= 12 NPC, >= 20 hero; >= 2 loops per lip; gap <= 1% of width (proposed).

#### 6.2.2 Mouth rings before the lips
- Rule: Inset the island twice more inside the laugh line (inner laugh + nose, then "the first loop that will be used for the mouth"): three rings before any lip.
- Sources: [PP-W2a-06 V2 p.13, 18]
- Mobile game: Applies with changes (proposed): hero 3, street 2, crowd 0.
- Forge applies it: Template or ring passes; the slit is cut along the inner ring.
- Check: Nested loops per tier; no poles on the inner 2.

#### 6.2.3 Laugh line
- Rule: Inset the lower face's 9 faces: a ring round mouth, nose base and chin, closing under the chin; "highly recommended" on "any and all characters you plan on animating".
- Sources: [PP-W2a-05 V2 p.12, 18]
- Mobile game: Applies with changes: wherever the mouth moves (not crowd LODs); jaw weights end on it; it rings muzzles.
- Forge applies it: "Ring round area" ~0.4 W outside the mouth corners, slid onto the nasolabial crease.
- Check: 0.2-0.6 W outside the corners; smile strain outside 0.9-1.1 (proposed).

### 6.3 Nose

#### 6.3.1 Nose column
- Rule: Inset an 11-face inverted T: side loops joining over the crown, plus a base pair. Shape by moving vertices only: width alone gives button to monster noses.
- Sources: [PP-W2a-07 V2 p.14, 15, 20]
- Mobile game: Applies with changes: noses do not deform; keep the loops for the profile; the column is the snout ridge on muzzles.
- Forge applies it: Template, or guides from the nose-tip landmark.
- Check: Side chains followed >= 0.9; profile within 1 px (proposed).

#### 6.3.2 Tip ring and nostrils
- Rule: Bevel the 10 edges round the tip and wings ("many ways to tackle any operation"); inset 3 faces for the nostril ring; one quad per nostril (4-quad wall).
- Sources: [PP-W2a-08 V2 p.16-19]
- Mobile game: Applies with changes: keep the tip ring (~10-12 edges); nostril holes on heroes only (~10 faces each).
- Forge applies it: Trace the alar crease and cut; hero pockets gated like eye pockets.
- Check: Street holes = 0; hero pockets <= 10 faces (proposed); nose quad ratio >= 0.95.

#### 6.3.3 Wrap each wing
- Rule: Spin the edge along each wing crease and delete 2 edges per side (steps 17-18).
- Sources: [PP-PPW2-B04 V2 p.21, 28]
- Mobile game: Applies with changes: one ring per wing; snouts too.
- Forge applies it: The valley tracer, plus the redundancy test.
- Check: Crease followed >= 70% (proposed).

### 6.4 Ears

#### 6.4.1 Outer ear and root
- Rule:
  - PP2b: inset a 3-face strip and extrude it; settle its size at once; inset the rim twice; one spin makes the helix (steps 26-30).
  - PP1b: from 2 quads, inset 3 times; one spin gives a 'g' spiral; insets of 3, 3 and 4 give 8 rim segments; an X wraps the cheek; stay in the footprint ("do not add geometry where it is not needed").
  - PPc: a helix tube round a concha inside a base ring, with poles behind and below.
- Sources: [PP-PPW2-B11 V2 p.29-33], [PP-V13 V1 p.65, 93, 94, 109, 111], [PP-PPE14 V2 p.47-48, 58; V1 p.121]
- Mobile game: Applies with changes: root, extrusion, one rim and a concha dip; the rest baked; ~40-80 triangles pedestrian, ~150 hero (proposed).
- Forge applies it: Cut the ear and weld an even 8-12 root; cap density at the root; helix for heroes only.
- Check: Root even 8-12 (14.13); ear <= 6% (NPC) or 12% (hero) of the head; rigged ears >= 2 loops (proposed).

#### 6.4.2 Inner-ear geometry
- Rule: The book models the concha (9 faces x2), canal (3), tragus (1) and antihelix (a moved loop) (steps 31-37).
- Sources: [PP-PPW2-B12 V2 p.34-39]
- Mobile game: Not for mobile: bake it; it costs poles (step 34).
- Forge applies it: The ear budget stays at flap level.
- Check: Hollows show in the bake (> 10°, proposed).

### 6.5 Core ring set and head budgets

#### 6.5.1 Core face loops
- Rule: A plain grid plus nested rings: 2 per eye; a mask over both eyes; 3 mouth rings; an inner laugh + nose ring (round the mouth and nostrils); a laugh line (plus the tip, down the nasolabial fold, under the lip). Poles only at ring corners (cheek, temple, chin side). On an 8x8 grid: mask 6x2 (16-ring), eyes 2x2 (2 rings of 8), mouth 4x4 (four 16-rings round 16 lip quads); the laugh line touches the mask; the ears sit outside.
- Sources: [PP-PPE1 V2 p.51, 54, 55, 58; V1 p.120, 122, 126], [PP-V11 V1 p.100-101, 109-111]
- Mobile game: Applies with changes: ~136 quads (~272 triangles); face kit 12+ for the inner ring; muzzles and beaks adapt.
- Forge applies it: Paint 6 region materials and run Quad Remesher with use_materials = True (False today), or use the template; a ring walker names missing rings.
- Check: Containment of mask, inner laugh and laugh line; N_eye a multiple of 4, >= 8 (V11 N_mouth = 2 x N_eye; 14.10); four corner 5-poles per stack; CV <= 0.3.

#### 6.5.2 Head numbers
- Rule: The 668-quad cage (~1,336 triangles; 2,672 subdivided) "already holds" all core loops: eye 8 edges (16 subdivided), mouth ~12, neck 12-14 round with ~3 rings. All PP heads are SubD cages (step 16 ~200 quads; PP2b ~400-700).
- Sources: [PP-PPE2 V2 p.48, 51, 54], [PP-W2a-15 V2 p.5]
- Mobile game: PPE2 Applies (a mobile-sized head; no need for the 16-edge Unreal rim). W2a-15 Not for mobile: cage counts need SubD; take the layout, size by tier, bake the rest.
- Forge applies it: Animated heads >= ~1.3k triangles; rim by head budget 8/12/16 (<= 1.5k / <= 3k / above) (proposed; 14.10).
- Check: Eye even >= 8; mouth even >= 12; pedestrian set <= 1.5k (proposed).

#### 6.5.3 Grid on the features first
- Rule: Lay a mouth loop, three eye-band loops, and a loop in front of each ear before the rings; rings forced across a feature-blind grid make poles.
- Sources: [PP-W2a-10 V2 p.8-10]
- Mobile game: Applies (also a car's beltline).
- Forge applies it: Template loops moved to the measured heights, or guides.
- Check: A loop within 0.25 le of the mouth line (proposed).

#### 6.5.4 Face pole zones
- Rule: Inset corners make the poles (5 outside, 3 inside): cheekbone, temples, above the bridge, under the jaw, the forehead corners. Eye and mouth loops stay pole-free.
- Sources: [PP-W2a-12 V2 p.3, 11-14, 20], [PP-PPW2-B08 V2 p.25, 26, 28, 44]
- Mobile game: Applies (B08: with changes): corner poles on the 2nd ring or further out.
- Forge applies it: Builders place them; Find problems flags rim poles.
- Check: Ring poles = 0; poles in the 5 zones; <= 4 pairs per ring (proposed).

#### 6.5.5 Ring set per tier
- Rule: Facial topology serves modelling, UVs, rig, animation and rendering; expression loops on "any and all characters you plan on animating".
- Sources: [PP-W2a-13 V2 p.2, 12], [PP-PPE1 V2 p.54], [PP-V11 V1 p.100], [PP-WA12 V1 p.16], [PP-W2a-04 V2 p.11], [PP-W2a-06 V2 p.13], [PP-PPW2-B09 V2 p.25], [PP-PPW2-B10 V2 p.27]
- Mobile game: Applies with changes: the books' tier sets differ; Forge's table is in 14.10 and 14.11.
- Forge applies it: The tier picks the ring set; LODs without face bones collapse the rings first.
- Check: Required rings closed; mask and laugh-line triangles <= ~25% of the head (proposed).

### 6.6 Cartoon and stylised heads
- Rule: Same core loops; exaggeration is shape only ("as long as you keep the topology the same, you'll end up in good shape"). Figures: plate ears; 8-10 mouth rings; hair locks; a ringed cartoon car face.
- Sources: [PP-W2a-01 V2 p.15, 20], [PP-PPE7 V2 p.52, 54], [PP-PPE13 V2 p.57]; [PPc-L8], [PPc-L9], [PPc-L10], [PP1a-L8]
- Mobile game: Applies with changes: tier rings (14.10).
- Forge applies it: The template with a shape-only warp (12.9).
- Check: 6.5 checks.

### 6.7 Animal muzzles and beaks
- Rule: Lion and ape: muzzle pulled from the mouth group, nostril rings at the tip, lip-pad islands, ears last. The laugh line rings the muzzle; the column is the snout ridge; wing rings serve snouts; beaks use the mouth rings as the border; side eyes get a mask each.
- Sources: [PP-V12 V1 p.114], [PP-PPE1 V2 p.54], [PP-W2a-05 V2 p.12], [PP-W2a-07 V2 p.14], [PP-PPW2-B04 V2 p.21], [PP-W2a-04 V2 p.11], [PP-W2a-01 V2 p.15]; [PP1b-L34], [PP1a-L4]
- Mobile game: Applies with changes: one template per body plan; usually no cavity.
- Forge applies it: The template variant by face kind.
- Check: A muzzle ring; a mask per eye.

## 7. Body and joints

### 7.1 Joints need loops
- Rule: Deformers (lattice, twist, skinning) need geometry where they bend, or volume collapses.
- Sources: [C-T15 p.94-99]
- Mobile game: Applies with changes: 3 loops at hinges (game practice), spread loops on twist zones.
- Forge applies it: Joints from joints.py; loops added or slid; motion_check verifies.
- Check: Within 0.5 radius: >= 3 loops at hinges, >= 2 elsewhere (proposed).

### 7.2 Neck and jaw line
- Rule: Inset 12 faces under the head and push out the neck; the ring follows the jaw to the ear and skull base (steps 43-44). The jaw loop runs chin, under the ear, round the back; ~3 rings to the collar.
- Sources: [PP-PPW2-B16 V2 p.45-46], [PP-PPE14 V2 p.47-48, 58; V1 p.121]
- Mobile game: Applies (PPE14: with changes): jaw weights end here; the neck is 12-16 points.
- Forge applies it: Trace the under-jaw valley; jaw weight 1 in the mouth rings, 0 past the jaw loop + 1 ring (proposed).
- Check: Loop within 0.5 le of the valley over 70%; >= 3 neck loops (proposed).

### 7.3 Knee, elbow, hip, shoulder
- Rule:
  - Knee: bunched rings, a kneecap ring, 1-2 rings on the shafts.
  - Elbow: a V to the tip, with a pole.
  - Hip: the top ring follows the groin crease, inner thighs meet in a U.
  - Shoulder: rings over the deltoid, the pole pair on the front chest inside the armpit.
- Sources: [PP-PPE9 V1 p.120, 121; V2 p.60], [PP-WA19 V1 p.7, 15-16]
- Mobile game: Applies (14.8).
- Forge applies it: 3 rings per knee and elbow; hip and shoulder rings snapped to the crease.
- Check: >= 3 rings; tilt <= 45° on the crease; no poles at the shoulder pivot (proposed).

### 7.4 Limbs and torso
- Rule: Limb tubes have rings perpendicular to the bone, bunched at joints; muscles get following loops; the torso and legs ~8 columns; clothing as shells; the logo in its own island.
- Sources: [PP-V24 V1 p.66, 82, 102, 119], [PP-WA19 V1 p.7]; [PP1a-L5], [PPc-L12], [PPc-L13], [PPc-L14], [PP1b-L38]
- Mobile game: Applies with changes: tubes 6-8 sides pedestrian, 8-12 hero; hidden skin under rigid shells may be deleted (proposed).
- Forge applies it: Sides by tier; motion_check finds hidden skin.
- Check: Constant ring counts; deleted faces never visible.

### 7.5 Hands
- Rule: ~8-sided fingers with knuckle pairs; the nail is an inset of 2 quads; columns run onto the back; reductions at the knuckles and in the palm; the thumb ringed with a base pole; the wrist has few columns.
- Sources: [PP-V23 V1 p.88, 96, 115], [PP-PPE17 V1 p.120, 121, 130; V2 p.60]
- Mobile game: Applies with changes: hero 6 sides (8 close-up), 3 loops per knuckle; pedestrian 4-6 sides, 2 loops; far mittens (proposed); nails are texture; wrist 8-10.
- Forge applies it: Knuckle bands; finger guides; palm poles (3.5); fist pose.
- Check: Even 4-8 sides; no knuckle-band poles; wrist 8-12 (proposed).

### 7.6 Wrist, ankle, feet
- Rule: No book gives an ankle or foot layout: use 7.1, a wrist of 10-12 columns, and the shoe figures (sole band, rolled collar, flat laces; dense: eyelet rings).
- Sources: [C-T15 p.94-99], [PP-V23 V1 p.115], [PP-V24 V1 p.119], [PP-PPE16 V1 p.124]; [PPc-L16], [PP1a-L5]
- Mobile game: Applies with changes (proposed): ankle >= 2 loops (3 hero); shoes are rigid shells with one rim row; details baked.
- Forge applies it: Bands from joints.py.
- Check: Ankle >= 2 loops (proposed).

## 8. Creatures and animals

### 8.1 Bends need segments
- Rule: Too few cuts give a straight link (C's pipe: 10 cuts, 0.8 smoothness); twist without geometry pinches.
- Sources: [C-T14 p.68-71, 98-99]
- Mobile game: Applies with changes: rings = bend / max angle; judged in the bent pose.
- Forge applies it: density.boost; ring angles measured in poses.
- Check: Ring-to-ring <= 20° hero, 30° background (proposed).

### 8.2 Tapering parts
- Rule: Locks, spikes, curls, pointed ears, horns and tails are their own tubes or plates, shrinking to one tip vertex; curls ~8 sides.
- Sources: [PP-PPE13 V2 p.57, 60; V1 p.123, 126, 127]; [PP1a-L7], [PPc-L9], [PPc-L18]
- Mobile game: Applies with changes: 4-6 sides; tiny tip fans allowed (14.1).
- Forge applies it: Appendage tubes; a fan below 0.5 le radius, else a quad cap.
- Check: Tip valence <= 6 (proposed).

### 8.3 Quadrupeds
- Rule: Creature limbs follow the human rules; eyes in rings; round patches for pads and spikes; ringed horns and toes.
- Sources: [C-T15 p.94-99], [PP-PPE9 V1 p.120-121], [PP-V24 V1 p.66, 82, 102], [PP-PPE17 V1 p.120]; [PP1a-L3], [PP1a-L4], [PP1a-L7]
- Mobile game: Applies with changes: hock and carpus as hinges (proposed).
- Forge applies it: joints.py per body plan.
- Check: 7.1 and 7.3 per joint.

### 8.4 Wings and fins
- Rule: No book covers wings. Thin parts are plates with one rim row; moving flaps have joint roots.
- Sources: [E-T8 p.3, 6], [PP-PPE13 V2 p.57], [PP-PPW2-B11 V2 p.29-33]
- Mobile game: Applies with changes (proposed): the bone edge is a tube, the membrane a plate.
- Forge applies it: Thin-part detection.
- Check: Rims 1 row.

### 8.5 Armour and gear
- Rule: Armour, pads and emblems are riveted shells; ropes are tubes; a lens carries 8 bolts.
- Sources: [PP-PPE12 V1 p.126-127; V2 p.60], [PP-PPE10 V1 p.126-127]; [PPc-L14], [PPc-L18]
- Mobile game: Applies with changes: same-material shells; rivets baked.
- Forge applies it: As 10.1, with one-bone weights (proposed).
- Check: Each shell on one bone (proposed).

### 8.6 Animal ears
- Rule: Movable ears are flaps with joint-ring roots, 1-2 loops above, and rims front and back.
- Sources: [PP-PPW2-B11 V2 p.29-33], [PP-V13 V1 p.65, 93-94]
- Mobile game: Applies with changes.
- Forge applies it: Cut and weld with an 8-12 ring.
- Check: >= 2 loops; no root pole.

## 9. Hard surface

### 9.1 Closer edges, sharper surface
- Rule: Close edges sharpen; wide spacing rounds.
- Sources: [E-T2 p.1, 3, 4]
- Mobile game: Applies with changes: a crease needs an edge on it plus split normals; tightening loops are waste.
- Forge applies it: One chain per crease; mark sharps.
- Check: Thin strips (< 0.15 le) only as chamfers (proposed).

### 9.2 No support loops
- Rule (SubD): 1-2 support edges per tight edge, 2 recommended (E); triangles and n-gons become poles under SubD; hold edges via polygon-loop or "Square" bevels; creasing does not travel between programs.
- Sources: [E-T7 p.3-4, 6], [C-T36 p.6, 10, 40-44, 49-51], [PP-V22 V1 p.86, 87, 117], [PP-WA13 V1 p.18], [PP-W2a-15 V2 p.5]
- Mobile game: Not for mobile: use an edge on the crease, hard normals, a seam and the bake; one chamfer row on close hero vehicles (14.16).
- Forge applies it: Never add support loops; ~60-70° edges become sharp and seams; MikkTSpace.
- Check: Support pairs = 0 unless chamfers; sharp = seam (100%).

### 9.3 Outline first; one rim row
- Rule: The outline carries the silhouette; support it so outline edges sit between face and rim supports.
- Sources: [E-T8 p.3, 6]
- Mobile game: Applies with changes: plates are two faces plus one rim row; below 1/4 le thick, a card.
- Forge applies it: Thin-part detection; rim seams.
- Check: Silhouette <= 1 px from 8-14 views (proposed).

### 9.4 Corners
- Rule: Corners are sharp only with edges hugging them (a crossing square or a 45° diagonal).
- Sources: [E-T9 p.4-6]
- Mobile game: Applies with changes: a vertex on the corner; one diagonal split; never a fan.
- Forge applies it: fixcrease corner snap.
- Check: A vertex within 0.2 le of each corner (proposed).

### 9.5 Bevels and hard edges
- Rule: Nothing is perfectly sharp: use small uniform bevels only where needed; prefer real geometry.
- Sources: [C-T26 p.19-24, 40-44]
- Mobile game: Applies with changes: the bake carries bevels; ~60°+ edges are hard and seamed (proposed); one hero chamfer.
- Forge applies it: Angle seams and sharps; weighted normals.
- Check: Sharp = seam; no sharp edge under 30° (proposed).

### 9.6 Concave chamfer corners
- Rule: Convex bevel corners make a diamond; concave ones need routing behind the bevel.
- Sources: [C-T28 p.15-18]
- Mobile game: Applies with changes, for kept chamfers only.
- Forge applies it: Diamond routing.
- Check: No corner < 30° (proposed).

### 9.7 Clean feature lines
- Rule: Straighten (Gstretch, Space), round (Circle), curve (Curve).
- Sources: [C-T17 p.74-79]
- Mobile game: Applies with changes: snap near-straight or round creases.
- Forge applies it: A least-squares fit.
- Check: Residual 0.2-3% means snap (proposed).

### 9.8 Radial objects
- Rule: Start from the pattern (Oreo 90/12/12): one wedge, arrayed; reduce between rings. Radial reduction 16 to 8 with 4 units 90° apart.
- Sources: [C-T18 p.86-88, 114-116], [PP-V17 V1 p.107-108]
- Mobile game: Applies (C: with changes): counts are multiples of the symmetry order (wheel kit 16/10/6).
- Forge applies it: A radial mode, kept if it fits as well.
- Check: Self-match < 0.5% (proposed).

### 9.9 Contained details
- Rule: Screws and buttons sit in octagon rings with 8 spokes; repeats (5 spokes, lug nuts, 8 bolts) in their own rings; arches get rim loops; doors are sparse grids.
- Sources: [PP-V19 V1 p.108, 118], [PP-PPE15 V1 p.124-126, 128]
- Mobile game: Applies with changes: bake small screws and tread; model only silhouette details (N = 8, 12-16 hero).
- Forge applies it: < 2 le across means bake (proposed).
- Check: N a multiple of 4; no fans.

### 9.10 Lettering
- Rule: Letters can be spun into grids (practise A-Z).
- Sources: [PP-V20 V1 p.64, 116, 119]
- Mobile game: Not for mobile: logos are texture; only big sign letters get geometry.
- Forge applies it: Never cuts emblems.
- Check: Logo outline loops = 0.

### 9.11 Glossy surfaces
- Rule: PP: all quads even on flats ("just because you can, doesn't mean you should"); C: judge under glossy shading.
- Sources: [PP-WA02 V1 p.14, 40, 49], [C-T34 p.36, 60]
- Mobile game: Applies with changes: glossy zones get quad-based diagonals (14.1).
- Forge applies it: Glossy tags; diagonals by normal error; bake heat maps.
- Check: Quad ratio >= 0.98; normals <= 3° (95%); bake mean <= 5°, p99 <= 20° (proposed).

## 10. Accessories, clothing and shells

### 10.1 Separate shells
- Rule: Accessories float as closed shells, never cut in (belts, watches, buttons, glasses, capes, brows, piercings); the body keeps its flow.
- Sources: [PP-PPE12 V1 p.120-124, 126, 127; V2 p.56, 60], [PP-V24 V1 p.66, 82, 102, 119]
- Mobile game: Applies with changes: silhouette shells share the material (one draw call); small details baked; Forge decides each.
- Forge applies it: Bake or split by height above the body; the body is retopo'd bare.
- Check: < 0.5 le high or < 4 faces means baked; shells closed, floating <= 0.1 le (proposed).

### 10.2 Cloth edges
- Rule: Hems, cuffs and collars are turned-over edges with 2-4 tight loops.
- Sources: [PP-PPE16 V1 p.120-122, 124; V2 p.60], [E-T8 p.3, 6]
- Mobile game: Applies with changes: one rim row; the fold baked.
- Forge applies it: Thin-border detection.
- Check: Hems 1 row.

## 11. UVs, baking and export

### 11.1 Seams where nobody looks
- Rule: Put seams in less visible places.
- Sources: [C-T29 p.25, 112]
- Mobile game: Applies with changes: hard edges, borders, underarms; never across the face front.
- Forge applies it: Seam cost = visibility x length.
- Check: <= 15% of seams in visible areas (proposed).

### 11.2 Fill UV space
- Rule: Fill the UV space.
- Sources: [C-T30 p.112]
- Mobile game: Applies, with mip padding.
- Forge applies it: UVPackmaster or UVgami.
- Check: Coverage >= 0.70; 4 px at 1K, 8 at 2K (proposed).

### 11.3 Even texel density
- Rule: Same texel density everywhere.
- Sources: [C-T31 p.112]
- Mobile game: Applies with changes: hero faces ~1024 px/m, vehicles 512, props 256-512, buildings 128-256.
- Forge applies it: Step 5 scaling.
- Check: CV <= 0.15; +/-20% of target (proposed).

### 11.4 No overlaps
- Rule: UVs must not overlap.
- Sources: [C-T32 p.112]
- Mobile game: Applies with changes: declared stacks only (wheels, mirrors).
- Forge applies it: A raster test.
- Check: Overlap = 0 outside stacks.

### 11.5 Named materials
- Rule: Name materials properly.
- Sources: [C-T33 p.112]
- Mobile game: Applies with changes: 1 material for pedestrians and props, 2-3 for cars; manifest prefixes.
- Forge applies it: Export naming.
- Check: Count <= cap.

### 11.6 Sharpness Unity can read
- Rule: Creasing is program-specific; put sharpness in the geometry.
- Sources: [PP-WA13 V1 p.18]
- Mobile game: Applies with changes: split normals plus seams.
- Forge applies it: A round-trip FBX test.
- Check: Normals within 0.5° (100%).

### 11.7 Pre-export checklist
- Rule: C: scale, centre, transforms, normals, merge, manifold, UVs, seams, coverage, density, no overlap, named material. Forge adds: bake on the export triangulation, sharp = seam, MikkTSpace.
- Sources: [C-T25 p.112], [C-T9 p.112], [C-T24 p.112], [C-T10 p.112], [C-T29 p.112], [C-T30 p.112], [C-T31 p.112], [C-T32 p.112], [C-T33 p.112], [E-T12 p.4, 6], [PP-V25 V1 p.56]; [C-D17]
- Mobile game: Applies.
- Forge applies it: finalize.export gate.
- Check: All items pass.

## 12. Templates and process

### 12.1 Five questions
- Rule: Does it flow, is it even, is it clean, does it pinch, does it distort when bent?
- Sources: [E-T1 p.1, 6]
- Mobile game: Applies with changes: "bent" means skinned, shaded or baked.
- Forge applies it: QA rows: Flow, Spacing, Clean, Pinching, Bends.
- Check: All five pass.

### 12.2 Order of work
- Rule: E: low poly, even, support, flow; the order may change and rules bend. C: simple shapes, then contour, then matched counts (unequal sides force triangles), then even fill.
- Sources: [E-T15 p.2, 4, 6], [C-T19 p.117-119]
- Mobile game: Applies (E: with changes): coarse retopo, fit, creases and seams, fixes, verify.
- Forge applies it: Step order; a parity vertex for odd borders.
- Check: Even patch borders.

### 12.3 Coarse to fine
- Rule: Start with a 6-quad cube, subdivide once (24); stay light; "10% creating, 90% moving" (step 21); settle features early (step 28).
- Sources: [PP-W2a-02 V2 p.5, 20], [PP-PPW2-B06 V2 p.24, 28, 31, 40]
- Mobile game: Applies with changes: fit level by level, relaxing after each change.
- Forge applies it: Gated levels.
- Check: Loss never rises; rings move < 0.1 radius (proposed).

### 12.4 Keep the original
- Rule: Work non-destructively.
- Sources: [C-T35 p.89, 95, 97]
- Mobile game: Applies.
- Forge applies it: Snapshots; a read-only source.
- Check: Hash unchanged after a refusal.

### 12.5 Recipes judged by their end state
- Rule: Fixes are short operation sequences, sometimes through worse states ("take a few steps back to move forward"); a second ear spin fixed the first (steps 35-36).
- Sources: [PP-WA20 V1 p.7, 28, 36], [PP-PPW2-B02 V2 p.38]
- Mobile game: Applies: gate the end state.
- Forge applies it: Named recipes on copies; <= 3-turn searches.
- Check: Recipe named; exact abort.

### 12.6 Find every problem
- Rule: Find hidden problems too, and colour them.
- Sources: [PP-WA14 V1 p.22]
- Mobile game: Applies with changes: rank by visibility in motion (mouth, armpits, open doors).
- Forge applies it: Scan all faces over poses.
- Check: All faces scanned.

### 12.7 Show the topology
- Rule: "You can't judge a book by its cover."
- Sources: [PP-WA17 V1 p.16]
- Mobile game: Applies: wireframe sheets.
- Forge applies it: Defects coloured.
- Check: >= 4 wire views (proposed).

### 12.8 Verify under game conditions
- Rule: Subdivide and bend; no distortion.
- Sources: [E-T14 p.3, 6]
- Mobile game: Applies with changes: poses, shading and LOD silhouettes.
- Forge applies it: motion_check; pre-bake normals.
- Check: Stretch 0.7-1.4; normals within 15° (proposed).

### 12.9 One template per head
- Rule: One topology, shape-only changes; the same steps and loops for every head (~15 minutes each). Order: box, quad sphere, grid, mask and eyes, mouth, nose, ears last.
- Sources: [PP-PPE7 V2 p.52, 54], [PP-W2a-01 V2 p.15, 20], [PP-V12 V1 p.112-114]
- Mobile game: Applies (W2a-01, V12: with changes): the key open-world rule. Shared topology per tier shares UVs, mouth shapes, weights and LODs; corner poles on the skull back (proposed).
- Forge applies it: Landmark warp (including a nose tip), pinned fit, scored against Quad Remesher.
- Check: Connectivity identical; loss <= 0.008; no flips.

### 12.10 Light cage and LODs
- Rule: Work on the light cage; subdivide later; keep it (668 to 2,672).
- Sources: [PP-WA18 V1 p.15-16], [PP-PPE6 V2 p.51]
- Mobile game: Applies with changes: heroes only, offline LOD0 = the cage subdivided once (4:1, 14.17).
- Forge applies it: A finalize.lods option.
- Check: LOD0 = 4x the cage; <= 4 influences.

### 12.11 Templates compete
- Rule: References are not the only answer.
- Sources: [PP-V28 V1 p.109], [E-T15 p.6]
- Mobile game: Applies.
- Forge applies it: Templates compete with Quad Remesher on the checks.
- Check: Both scores logged.

## 13. Layouts written out in words
These are the figures in words, by body area. Counts are approximate cage (SubD) counts; the named entry holds the rule.

**13.1 Head**
- Core sheet [PPc-L1] (V2 p.54): the six region types of 6.5.1; mask corner poles at the outer brow and outer cheek.
- 8x8 grid [PP1b-L30] (V1 p.100-101): mask 6x2 (16-ring); eyes 2x2 (2 rings of 8); mouth 4x4 (four 16-rings round 16 lip quads). Four 5-poles outside and four 3-poles inside each stack; the ear sits outside.
- Totals [PPc-L2] (V2 p.51): 668 quads (2,672 subdivided); eye 8 edges (16 subdivided); mouth ~12; neck 12-14 round, 3 rings below the jaw.
- Density [PP2b-L10]: 400-700 quads; heroes double the face rings.
- Low cage [PP1a-L1] (V1 p.16): eye 10-12 edges with ~3 rings; mouth ~3 rings; wing rings and a nasolabial loop; a bridge strip; skull quads 3-4x lid edges; ear rim and base rings.
- Reference head [PP1a-L2] (V1 p.17): 5-6 lip loops and 5-6 eye rings; a skull-top 3-pole at a 90° turn.
- [PP1a-L6] (V1 p.8): cheek loops crowd into the mouth corner.
- Alien [PP1a-L3] (V1 p.15): almond eyes with 3-4 rings.
- Dense heads:
  - [PP1b-L33] (V1 p.109-111): 6-8 eye loops, ~8 mouth loops, ear root with 1-2 head rings;
  - [PPc-L7] (V2 p.58): 5-6 socket rings, pupil pole, temple 5-poles;
  - [PPc-L15] (V1 p.123): smile folds.
- Finished head [PP2a-L13] (V2 p.3): 5-6 eye rings meeting in one corner vertex, 9-10 lid spokes; mouth 4-5 upper and 3-4 lower rings; a cheekbone 5-pole.
- [PP2b-L4] (V2 p.28): slits of 3 spans in tight, lid and orbit rings; poles at the upper forehead corners.

**13.2 Head building order**
- [PP2a-L1] (V2 p.5): a 6-quad cube becomes 24.
- [PP2a-L2] (V2 p.6): chin extrusion.
- [PP2a-L3] (V2 p.7): centre strip.
- [PP2a-L4] (V2 p.8-10): mouth loop, 3 eye loops, side loops.
- [PP2a-L12] (V2 p.20): ~200 quads, 2-column skull back.
- [PP1b-L34] (V1 p.112-113): box to quad sphere to rings, nose, ears (row 6), mouth.
- [PP2b-L2] (V2 p.22): top 5-poles spun into an arch.
- [PP2b-L3] (V2 p.23): nostril-to-nostril slice.
- [PPc-L4] (V2 p.49): centre loop.
- [PPc-L5] (V2 p.50): eye-cheek ring.

**13.3 Eyes, mouth, nose, ears**
- Eyes:
  - [PP2a-L5] (V2 p.11): 10-face mask, ~14-ring.
  - [PP2b-L5] (V2 p.25): 3x2, ring 10, horizontal corner exits.
  - [PPc-L3] (V2 p.51): slit 8, two almond rings.
  - [PP2a-L14] (V2 p.2), [PPc-L8] (V2 p.56), [PPc-L9] (V2 p.57): eyeball pole at the pupil.
- Mouth:
  - [PP2a-L6] (V2 p.12): laugh line from 3x3, ~12-ring.
  - [PP2a-L7] (V2 p.13): three rounded rectangles.
  - [PP2b-L6] (V2 p.27, 41-43): ring 12, 3-span slit, cavity of 3 rings + 3x3.
  - [PP1b-L24] (V1 p.91): laugh line by inset.
- Nose:
  - [PP2a-L8] (V2 p.14): 11-face T.
  - [PP2a-L9] (V2 p.15): shape-only noses.
  - [PP2a-L10] (V2 p.16): 10-edge tip ring.
  - [PP2a-L11] (V2 p.18): 3-face nostril ring, one-quad nostrils.
  - [PP2b-L1] (V2 p.21): wing wrap.
  - [PP1b-L25] (V1 p.92): columella rows.
- Ears:
  - [PP1b-L10] (V1 p.65): 1x2 spiral, root 6.
  - [PP1b-L26] (V1 p.93): rim of 8, front X.
  - [PP2b-L7] (V2 p.29-39): root 8, helix spin, bowl, canal, tragus 6-pole collapse (8 triangles), two spins, antihelix.
  - [PPc-L13] (V1 p.121): helix tube in a base ring.
  - [PPc-L10] (V2 p.55): plate ears.
  - [PPc-L18] (V1 p.126): elf plate.

**13.4 Neck, body, limbs, hands, feet**
- Neck and jaw:
  - [PP2b-L8] (V2 p.45): 12 faces, ~14-ring under the jaw.
  - [PPc-L6] (V2 p.47): jaw-line 6-pole spun.
  - [PPc-L13] (V1 p.121): jaw loop to the back, chest pole pair, crotch U loops.
- Body and limbs:
  - [PP1a-L5] (V1 p.7): elbow V, kneecap oval, 2:1 shafts, 8-10 rings per finger.
  - [PPc-L12] (V1 p.120): 8 torso columns, armpit 5-pole pair, 3:1 legs, groin ring.
  - [PPc-L11] (V1 p.122): breast apex quad (8 spokes, 3 rings), collar 2-3 and hem 3-4 loops.
  - [PPc-L14] (V2 p.60): kneecap ring, strips, loincloth tips.
  - [PP1b-L38] (V1 p.119): sparse limbs, shells.
  - [PPc-L20] (V1 p.130): strip arm, thumb ring.
- Hands and feet:
  - [PP1b-L35] (V1 p.115): 8-sided fingers with ~14 rings, knuckle pairs, a middle-finger kite, thumb base pole, wrist 10-12.
  - [PP1b-L22] (V1 p.88): nail in an 8-quad loop.
  - [PPc-L16] (V1 p.124): shoes (7.6).

**13.5 Creatures**
- [PP1a-L4] (V1 p.14): giraffe.
- [PP1a-L7] (V1 p.9-49): eye rings, round patches, horn and tail rings, frog belly oval.
- [PPc-L18] (V1 p.126-127): lens bolts, ropes, armour shells.
- [PPc-L9] (V2 p.57): hair locks.
- [PPc-L8] (V2 p.56): 8-10 mouth rings, boxy chin.
- [PP2a-L14] (V2 p.2): cowboy shells, embossed boots (baked).

**13.6 Hard surface**
- [PP1a-L8] (V1 p.40, 47): quad car panels, ringed lights and arches.
- [PPc-L19] (V1 p.128): 5-spoke rim, ringed lug nuts, torus tyre, arch loops, sparse doors.
- [PPc-L17] (V1 p.125): wrench teeth rings, 10:1 strips.
- [PP1b-L37] (V1 p.118): octagon screw rings with 8 spokes, 12-16-sided heads.
- [PP1b-L32] (V1 p.107-108): 16 to 8 radial units; remote.
- [PP1b-L36] (V1 p.117): caps (4.10).
- Hold edges (not for mobile):
  - [PP1a-L10] (V1 p.18): ball, dome, cylinder, rounded cube.
  - [PP1b-L20] (V1 p.86): bevelled holds.
  - [PP1b-L21] (V1 p.87): tooth.
- [PP1b-L11] (V1 p.69): chamfer-strip poles.
- [PP1b-L9] (V1 p.64): letters.
- [PP1a-L9] (V1 p.15): quad sphere.

**13.7 Operators**
- Bevels and rings:
  - [PP1b-L18] (V1 p.84): bevel types.
  - [PP1b-L19] (V1 p.85): island rings = border count (a face 4, a 1x3 line 8).
  - [PP2b-L9] (V2 p.25): inset corner poles.
  - [PP1b-L28] (V1 p.97): 8-edge holes.
  - [PP1b-L8] (V1 p.63): spun ring.
  - [PP1b-L29] (V1 p.99): lens.
- Density:
  - [PP1b-L31] (V1 p.104): reductions.
  - [PP1b-L27] (V1 p.95): 6 to 4, 10 to 6.
  - [PP1b-L23] (V1 p.89): Y and X.
  - [PP1b-L16] (V1 p.79): four-pole flow.
- Spins:
  - [PP1a-L16] (V1 p.51): 3 positions.
  - [PP1a-L17] (V1 p.53): corridor loop.
  - [PP1a-L18] (V1 p.54): chase.
  - [PP1b-L1], [PP1b-L2], [PP1b-L3], [PP1b-L4], [PP1b-L5], [PP1b-L6], [PP1b-L7] (V1 p.55-62): spin and pole exercises (4.4).
- Pole recipes:
  - [PP1b-L12] (V1 p.70): good and bad spins.
  - [PP1b-L13] (V1 p.71): chase.
  - [PP1b-L14] (V1 p.73): centre X.
  - [PP1b-L15] (V1 p.78): move down and up.
  - [PP1b-L17] (V1 p.81): touching 5-poles.
- Triangles and n-gons:
  - [PP1a-L11] (V1 p.20): warped quad.
  - [PP1a-L12] (V1 p.22): lone triangle.
  - [PP1a-L13] (V1 p.27): bowtie.
  - [PP1a-L14] (V1 p.30): row pairs.
  - [PP1a-L15] (V1 p.37): L path.
  - [PP1a-L19] (V1 p.41): n-gon table (2.11).

**13.8 E and C diagrams**
- E (the notched plate):
  - [E-D1] (p.1): fan into the notch.
  - [E-D2] (p.2): even grid, round corners.
  - [E-D3] (p.3): supports.
  - [E-D4] (p.3): bent plate.
  - [E-D5] (p.4): sharp and soft corners.
  - [E-D6] (p.5): crossed corner loops.
  - [E-D7] (p.5): gravity flow.
  - [E-D8] (p.5): re-spread.
  - [E-D9] (p.6): final grid.
- C:
  - [C-D1] (p.11): reductions.
  - [C-D2] (p.12): contained slots.
  - [C-D3] (p.13): pole types.
  - [C-D4] (p.15): bevel corners.
  - [C-D5] (p.10): subdivided poles.
  - [C-D6] (p.36): pinch fix.
  - [C-D7] (p.46): 3 quads.
  - [C-D8] (p.57): non-manifold.
  - [C-D9] (p.60): sphere types.
  - [C-D10] (p.69): pipe bend.
  - [C-D11] (p.74): circle in grid.
  - [C-D12] (p.75): Gstretch and Space.
  - [C-D13] (p.84): reroutes.
  - [C-D14] (p.102): extrude manifold.
  - [C-D15] (p.105): 45° grid.
  - [C-D16] (p.107): n-gon fixes.
  - [C-D17] (p.112): checklist.
  - [C-D18] (p.115): Oreo.
  - [C-D19] (p.117): dragon.

## 14. Where the books disagree, and Forge's decision

| # | Conflict | Decision for Forge | Reason |
|---|---|---|---|
| 14.1 | Triangles, fans and 6+ poles: C allows them on flats [C-T2 p.6], [C-T7 p.13], [C-T8 p.60]; E allows 0.5% [E-T13 p.5]; PP all quads, never more than 5 edges [PP-WA02 V1 p.14], [PP-WA11 V1 p.17], [PP-V5 V1 p.68]; PP tips fan [PP-PPE13 V2 p.57] | 6+ = 0 on smooth faces; fans only on hard-rim flat caps or tips < 0.5 le; matte flats may keep triangles; glossy and deforming zones quad-based | Smooth normals and skinning dimple at 6+ points; reflections zig-zag |
| 14.2 | Quad aspect: E 1.3 everywhere [E-T4 p.2]; PP shafts 2-3:1, strips 10:1 [PP-WA19 V1 p.7], [PP-PPE8 V1 p.120] | By zone: joints 1.3, curved p95 2.0, shafts 2.0, straight tubes 4, flats free | Long quads hold straight shapes cheaply |
| 14.3 | Size ratio: E linear 2/3 [E-T3 p.1]; C area 2/4 [C-T6 p.12] | C in deforming, curved and glossy zones; E on flats | Jumps hurt only where normals vary |
| 14.4 | Slivers: E 15° [E-T3 p.1]; C and PP 8° [C-T12 p.32], [PP-PPE8 V1 p.120] | 15° on curves and deforming zones; an 8° floor everywhere | Slivers show where normals vary |
| 14.5 | Joint triangles: E 0 [E-T12 p.4]; C 2% [C-T3 p.6] | Heroes 0; pedestrians C's limit | Close cameras show every fold |
| 14.6 | Redundant loops: E 0.1% + 0.5 px + 2° [E-T6 p.2]; C 0.2% [C-T27 p.11]; PP 0.1% [PP-V27 V1 p.76] | Auto-dissolve under E's tests; 0.1-0.2% listed only | Hausdorff misses silhouettes |
| 14.7 | Eyeballs: C quad sphere [C-T8 p.60]; PP UV sphere posed at the pupil [PP-W2a-14 V2 p.2], [PP-PPE11 V2 p.56] | UV sphere on the gaze axis, 12 x 8 | The pinch hides in the pupil |
| 14.8 | Joint rings: E within 20° of the bone [E-T10 p.4]; PP hip and shoulder on the crease [PP-PPE9 V1 p.120] | Hinges 20°; hip and shoulder up to 45° on the crease | Ball joints fold on creases |
| 14.9 | Grid fill: C routine [C-T4 p.9], [C-T22 p.74]; PP last resort [PP-WA07 V1 p.28] | Last rung for repairs (<= 10%); by design for new caps | Keep good flow |
| 14.10 | Face rims and rings: [PP-PPE2 V2 p.51] eye 8; [PP-PPW2-B07 V2 p.25], [PP-PPW2-B09 V2 p.25], [PP-PPW2-B10 V2 p.27] eye 10/16, mouth 12/20-24; [PP-V11 V1 p.100] N_mouth = 2 x N_eye; [PP-W2a-04 V2 p.11] Unity >= 12; [PP-W2a-06 V2 p.13] mouth 3/2; [PP-PPE1 V2 p.54]; [PP-WA12 V1 p.16]; [PP-W2a-13 V2 p.2] | Hero: eye 16, 3 rings, mask; mouth 24, 5 rings; nostrils; cavity. Story NPC: eye 12, 3 rings; mouth 16, 4 rings. Street: eye 12, 2 rings, mask; mouth 12, 2 rings. LOD1 and crowd: no rings. All even. | Blinking lids need 12 (face kit); a 2x mouth is too costly below heroes |
| 14.11 | Unanimated heads: PPE1 keeps rings [PP-PPE1 V2 p.54]; W2a-13 forbids them [PP-W2a-13 V2 p.2] | Collapse; keep nose, mouth and jaw lines | Unmoved rings buy nothing |
| 14.12 | Pole spacing: E 2 [E-T13 p.5]; PP reductions 3 apart, poles never touching [PP-V15 V1 p.95], [PP-V5 V1 p.68] | Reductions >= 3 apart; others >= 2; no touching on deforming parts | Stacked poles pinch |
| 14.13 | Ear root: 6-12 [PP-V13 V1 p.65]; 8-12 [PP-PPW2-B11 V2 p.29] | Even 8-12 | 8 is the smallest round root |
| 14.14 | Loops over the crown: PP examples [PP-PPW2-B05 V2 p.23], [PP-PPE5 V2 p.49], [PP-W2a-09 V2 p.9]; C stops them [C-T5 p.11] | Follow C | The skull back is hidden |
| 14.15 | N-gons: beauty fans (C-style) [C-T4 p.9]; PP count splits [PP-WA08 V1 p.40], [PP-V26 V1 p.74] | Split by count on deforming, curved and glossy zones | Fans break loops |
| 14.16 | Support loops: all books [E-T7 p.3], [C-T36 p.6], [PP-V22 V1 p.86], [PP-PPE16 V1 p.120], [PP-PPE15 V1 p.124], [PP-W2a-15 V2 p.5]; chamfer [C-T26 p.19] | None; one chamfer row on hero hard surface | No runtime SubD |
| 14.17 | Hero LOD0: subdivide [PP-WA18 V1 p.15], [PP-PPE6 V2 p.51]; never [PP-W2a-15 V2 p.5] | Offline heroes only, applied | Shares loops at 4:1 |
| 14.18 | Tolerances: twins 1e-3 [PP-W2a-11 V2 p.7] vs 0.01 [PP-PPE3 V2 p.49]; eye pole 2° vs 5°; edge CV 0.3 [E-T4 p.2] / 0.35 [C-T6 p.12], [E-T11 p.5] / 0.25 [C-T16 p.72]; corners 30-150° [C-T12 p.32]; normals [E-T14 p.3] | Stricter value on export; CVs by scope | Forge places these itself |

## 15. Fifth book: Squeaky Clean Topology in Blender (M. Stepping, 2022)

Cited as [SC-n]. Read in full on 2026-12-03. Most of it confirms the rules above; what it adds
or sharpens is listed here.

### 15.1 Three geometric rules, checked by walking loops [SC-1]
- Rule: every edge loop ends at an open border or closes on itself; a loop never crosses
  itself; a loop never spirals (goes round a tube and comes back one row off). A spiral comes
  from a face-count mismatch and is fixed by shifting faces where the mismatch starts.
- Mobile game: Applies. Spirals ruin limb bending, bevels and UVs.
- Forge applies it: Find problems walks every loop from every quad edge (the book's loop-cut
  test) and reports spirals and self-crossings by place.
- Check: a loop walked round a limb returns to its start vertex after one turn; loops
  revisiting a face = 0; spirals = 0.

### 15.2 A pole marks where two grids meet; at most five edges [SC-2]
- Rule: every pole sits at a corner where two grids join; never more than five edges.
  Confirms 4.x. Find a model's grids by finding its poles.
- Check: valence above 5 = 0 (deforming), as in section 4.

### 15.3 Deformation rule 1: edges follow the bend axis [SC-3]
- Rule: ring edges lie along the axis of deformation (rings round a limb sit across the
  bone). Confirms the joint rules of section 7.
- Check: as section 7 (ring plane against the bone axis).

### 15.4 Hinge joints: more geometry on the stretched side [SC-4]
- Rule: on an elbow or knee the outside of the bend stretches and the inside crease
  compresses, while the sides barely change. Put the small faces on the outside, the large
  faces in the crease, and the transition on the sides: about half way round the limb, with at
  least one row of faces above and below the crease loop. Adding loops evenly only crowds the
  crease.
- Mobile game: Applies with changes: the same face count, redistributed (no extra budget).
- Forge applies it: joint bands (design IA8) grade ring spacing round a hinge from the bend
  direction the brief and markers give.
- Check: on a hinge joint, mean edge length along the limb on the stretch side <= 0.75 x the
  crease side (proposed); Step 8 strain at the peak pose no worse than an even layout.

### 15.5 Deformation rule 2: twist runs along the edge flow; enough loops [SC-5]
- Rule: the twist axis lies along the loops running down a limb; too few loops between the
  fixed and turning ends gives candy-wrappering, fixed by more loops and by spreading the
  twist across them (forearm, upper arm, neck).
- Check: loops between wrist and elbow >= the twist ring count of section 7 (proposed);
  Step 8 twist test without collapse.

### 15.6 Deformation rule 3: one row of faces between a pole and a bend [SC-6]
- Rule: always at least one row of faces between a pole and an area of deformation; move
  the armpit and hip poles away from the joint (a 5-edge pole has no edges lined up and
  cannot bend cleanly in more than one direction).
- Check: poles inside a joint band or within one face row of its crease loop = 0.

### 15.7 Cloth: even, near-square quads, enough of them [SC-7]
- Rule: cloth and soft bodies need evenly sized, close to square quads, enough for the detail,
  and the three deformation rules. Confirms section 3.

### 15.8 UVs as a topology test [SC-8]
- Rule: seams go on corners, creases or grid joins; where a grid join has no crease, move the
  seam to the nearest crease or joint. If an unwrap still warps with good seams, a topology
  rule was broken earlier. Texel density is controlled by island scale.
- Forge applies it: UV stretch after Step 5 feeds back to Find problems as a topology finding
  at that place.
- Check: islands with stretch above the Step 5 limit report the topology rule they break.

### 15.9 Start where the detail is [SC-9]
- Rule: retopology starts at the areas of detail and connects outward: on a head the eyes,
  nose and mouth (loops round every hole first), then the face, then the rest; on a body the
  hand, then the shoulder, then the hip, then the joins. Confirms section 12.

### 15.10 Hard-surface normals: smooth by angle plus marked sharp edges [SC-10]
- Rule: shade smooth by angle and mark sharp every edge that must stay crisp but falls under
  the angle. Confirms section 9 and E-T2.

### 15.11 Cutting triangles without hurting shape or bending [SC-11]
- Rule: after a clean quad mesh exists, remove faces that do not add to the shape: merge
  edge loops (vertex slide) in flat areas between the detailed ones. On a deforming mesh,
  leave detail areas and deforming areas alone and merge loops where little bends (side and
  back of the head, back, the front of the neck from chin to chest). Put the triangles a merge
  leaves away from bends (above the brow, before the wrist and the shoulder). Never make a
  pole with more than five edges. On arms and legs never remove loops that go round the limb
  (they carry the twist and the bend); merge every other pair of loops running along it
  instead. Stop when the saving no longer justifies the work (the book's character went from
  11,976 to 10,240 triangles, 14.5%, with no visible change).
- Mobile game: Applies: this is the rule for reaching a tier budget and for LODs.
- Forge applies it: a loop-merge reducer after Step 4 and for LODs: merges loops in
  low-bend, low-detail zones (from the brief, joint bands and the face map), places the merge
  triangles outside bands, keeps every ring round a limb, refuses a merge that makes a pole
  above five edges or moves the shape beyond tolerance.
- Check: rings round each limb unchanged in count; poles above 5 = 0; merge triangles inside
  joint bands or face rings = 0; shape distance to the original within Step 4's tolerance.
