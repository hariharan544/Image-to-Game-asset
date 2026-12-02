# Topology principles from the director's books

Extracted automatically from the two books the director supplied, each principle marked for
low-poly mobile game assets (applies / applies with changes / not for mobile), with how Forge
applies it and a check a program can run. Thresholds marked 'proposed' are Forge's, not the
books'. Used by the intent-first design (docs/plan/DESIGN_intent_pipeline.md).

## Topology Basics (Elementza 3D Art Training)

Topology Basics (Elementza 3D Art Training, 'Mesh Structure, Supportive Edges & Edge Flow') is a web article saved as a 6-page PDF. I read all six pages and looked at every figure. It is a short hard-surface primer for subdivision modelling. It defines topology as how edges are distributed and organised over a model, and it frames five diagnostic questions: is the flow proper, is the distribution even, is the mesh clean, is there pinching, and why does the subdivided mesh look deformed. One worked example runs through the whole text: a flat plate with a trapezoidal notch. Edges bunched near the notch and spread far apart elsewhere, fanning into the notch corners, distort the surface when it is subdivided and bent. An even grid of square quads removes the distortion but rounds every corner. Next come supportive edges: one or two per edge to tighten (two recommended), usually along the outline, made by extruding the outline outward or insetting it, so that after the plate gets thickness each outline edge sits between two supportive edges. Support edges close to a corner give a sharp corner and far ones a soft corner. Edge flow is then explained with a 'gravity' metaphor: edges should run in the direction you would walk down onto the outline. Edges that fight the shape are removed or redirected to meet the outline squarely, and the rest are spread evenly again. The article closes with four rules (start very low poly, keep edge distribution even, not too dense and not too sparse, add supportive edges, check edge flow) and notes that their order can vary. It gives no numbers except 'one or two, two recommended' support edges. It says nothing about triangle budgets, real-time normals, smoothing groups or hard edges, UV seams, baking, rigging or LODs. All game and mobile adaptations and thresholds below are Forge's own, are derived from the book's rules, and are marked as proposed.

15 principles: 4 apply, 10 apply with changes, 1 not for mobile.

### T1. Topology means how edges are distributed and organised over a model. Every mesh is judged by five questions: do the edges flow properly, is the edge distribution even, is the mesh clean, is there pinching, and does it distort when subdivided or bent?

- Applies to: all meshes: organic deforming, face, joints, hard surface, static props (pages 1, 6)
- Mobile game: applies adapted. For a 3-15k triangle mobile mesh, 'distorts when subdivided' becomes 'distorts when skinned and posed, when lit with smooth vertex normals, or when baked'. The other four questions hold unchanged.
- Why: Every visible defect the book shows (wavy surface, pinch, soft or crooked corners) comes from how edges are organised, so the same five checks catch it on any model.
- Forge applies it: Make Find problems and QA (fixkit Find problems, forge/qa.py, metrics.mesh_metrics) give one plain-words row per question per part: Flow, Spacing, Clean, Pinching, Bends. Each row is computed from the checks in T3-T14, so the director gets five answers instead of raw numbers.
- Check: Per-part report with five values. Flow: share of edges meeting crease or outline chains at 90 +/- 25 deg (T10). Spacing: 95th percentile of the neighbour face size ratio (T3). Clean: n-gons + non-manifold edges + doubled points + zero-area faces, which must be 0. Pinching: interior vertices with valence >= 6 plus fan vertices (T13). Bends: worst per-face strain over the range-of-motion poses (T14). A part passes only when all five pass.

### T2. The closer two edges are, the sharper that area becomes. Wide spacing gives a soft, rounded result.

- Applies to: subdivision surfaces (as written); smooth-shaded low poly and chamfers on hard surface (adapted) (pages 1, 3, 4)
- Mobile game: applies adapted. Without runtime subdivision, a low-poly crease is sharp only if a mesh edge lies exactly on it, and it shades hard only if that edge has split (hard) normals. 'Closer means sharper' still governs smooth shading: a narrow strip of faces with smooth normals turns the light quickly, which is how a game chamfer reads as sharp. Extra parallel edges added only to tighten a subdivision surface are wasted triangles on mobile.
- Why: Subdivision averages each face with its neighbours, so a narrow face leaves only a short distance for the surface to turn.
- Forge applies it: Crease cutting (fixcrease trace/slide/cut, rings.snap_to_crease) puts one edge chain on each source crease instead of adding tightening loops. Density boost (density.boost) never adds loops only to tighten. The UV step already runs shade_smooth_by_angle; it should also mark sharp every edge whose dihedral angle is above the smoothing angle.
- Check: Thin strips: quads whose short side is < 0.15 x local edge and whose long side is > 4 x the short side, running parallel to a crease (proposed; the book gives no numbers). Allowed only when tagged as an intended chamfer, otherwise flagged as a wasted tightening loop. Crease edges with dihedral above the smoothing angle that are not marked sharp: 0.

### T3. Edges must not be packed close at one end and spread wide at the other. A wide-to-narrow transition that leaves a big empty area with no edges distorts the surface, because there is not enough geometry to support the shape there. Fix it by adding edges so the spread becomes even.

- Applies to: all meshes; worst on curved and deforming surfaces (pages 1-2)
- Mobile game: applies. Holds directly on a game mesh. A large face next to tiny ones causes four problems: a shading smear (vertex normals interpolated across the long face), stretching when skinned, a long ray and cage gap in the normal-map bake, and sliver triangles after triangulation. Slivers also waste mobile GPU work, because thin triangles cover many 2x2 pixel blocks for few pixels. Adapted rule: density may change (more geometry at details), but only gradually.
- Why: The empty face has to span a sudden change of shape and warps. In the first figure the plate waves and pinches where the wide rows funnel into the notch.
- Forge applies it: In retopo, limit the gradient of the Quad Remesher density map (density.qr_density / write_qr_density): smooth the detail score (density._smooth) so the target edge length changes by at most about 2x per ring of faces. After crease and part cuts, step density with quad ladder patterns (2-to-1, 3-to-1) instead of fans. Find problems flags the zone; Auto fix adds a loop or relaxes.
- Check: For every pair of faces sharing an edge, size ratio sqrt(areaA/areaB) <= 2.0 for 95% of pairs and <= 3.0 for all (proposed). Per vertex, longest / shortest incident edge <= 3, outside intended crease rows. After triangulation, no triangle with a minimum angle < 15 deg (proposed). All measures are ratios to the local edge, so they hold at any scale.

### T4. Spread edges evenly so that faces look like squares (quads).

- Applies to: all retopology; most important for organic deforming parts, face and joints (pages 2)
- Mobile game: applies adapted. Applies to the quad mesh Forge builds before export: deformation, rig joint rings, UV straightening and LOD collapse all behave better on square quads. 'Even' means even within a density region. Forge deliberately puts smaller quads on details (face, hands, joints) and larger ones on flat areas: square everywhere, not equal size everywhere. Export triangulates anyway.
- Why: Square faces carry the surface evenly and bend without distortion. The even grid in the second figure removed the warping of the first.
- Forge applies it: Run Quad Remesher with adaptive size from the density map. After fitting (density.conform / carve), relax along the surface, projected back to the source (fixtools Smooth on surface), to square up the quads. Find problems ranks stretched or skewed quads.
- Check: Quad aspect (longest / shortest side): median <= 1.3, 95th percentile <= 2.0. Interior angles between 60 and 120 deg for 90% of quads. Edge-length coefficient of variation inside a region of constant target density <= 0.3. All thresholds proposed; the book gives none.

### T5. Edge distribution must be neither too dense nor too sparse. Even spread is not enough: the count must be high enough to carry the details and sharp corners, and no higher. A low count is easy to shape but cannot hold detail; a high count holds detail but is harder to control.

- Applies to: triangle budgets for every asset class; LODs (pages 2)
- Mobile game: applies adapted. For a 3-15k triangle mobile asset, the upper bound is the class budget, and 'details' split in two. Detail that changes the silhouette or the deformation gets geometry. Surface detail (panel lines, wrinkles, bolts, seams) goes into the normal map. Density follows silhouette curvature and joints, not texture detail.
- Why: Too few edges bring the distortion back where details need geometry. Too many make the mesh hard to control and, on mobile, cost performance.
- Forge applies it: Use a retopo budget per class and per part (retopo._part_budgets, plan_parts budget split), and build the density map from the detail score weighted towards silhouette curvature and joint bands. Gate the result with shape_loss after retopo. If flat areas are over-dense while high-error areas are under-dense, move triangles by re-running Quad Remesher with a corrected density map.
- Check: density.shape_loss against the source within tol_rel 0.008 of model size (Forge's existing tolerance). Silhouette error <= 1 px at the closest gameplay camera distance, from 8 or more views (proposed). Triangle count within the class budget. On curved silhouettes, chord error per segment <= the tolerance (fixcrease.chord_limit). No face on a deforming or silhouette area spans more than about 30 deg of surface turn (proposed).

### T6. Start very low poly, then add geometry only where it is needed.

- Applies to: workflow (as written); as a result rule: an economical mesh and a clean LOD chain (pages 2, 4, 6)
- Mobile game: applies adapted. Nobody models by hand in Forge, so this becomes a rule about the result. The final mesh is the lowest count that holds shape and motion, every edge loop earns its place, and the lowest LOD still reads as the same shape. Coarse-to-fine also suits automatic retopo: build at a low budget, measure, then refine where the shape loss is largest.
- Why: A light mesh is easy to control and sets up the shape quickly. Geometry added later goes only where the shape asks for it.
- Forge applies it: First retopo pass at a low budget. Measure per-region shape loss and deformation demand, raise density only there (density.boost on the error mask), and re-run. Generate LODs (finalize.lods) from the same flow. Redundancy pass on static and flat areas: try dissolving each edge loop, and keep the dissolve only when shape, silhouette and normals stay within tolerance. The pass is transactional: a refused dissolve leaves the mesh exactly as it was.
- Check: Wasted loop: an edge loop whose dissolve changes Hausdorff distance by < 0.1% of model size, silhouette by < 0.5 px and normals by < 2 deg, and which is not in a joint band (proposed). Triangles in wasted loops <= 5% of the part budget.

### T7. Any edge or shape that must stay tight needs at least one, preferably two, supportive edges beside it, usually along the outline. They keep the main shape (the outline) from collapsing when subdivision is applied.

- Applies to: subdivision surfaces only; high-poly hard-surface modelling (pages 3-4, 6)
- Mobile game: not for game mobile. There is no runtime subdivision on mobile, so support loops on the game mesh only cost triangles and create thin strips. Their job is done instead by four things: (1) an edge chain exactly on the crease or outline; (2) that edge marked sharp (split normals) when the turn is large; (3) a UV seam on every hard edge, so the bake and the split normals agree; (4) detail baked from the AI dense mesh, which plays the role of the subdivided high poly. On large, close-camera vehicles and machines, one narrow chamfer row with weighted normals may replace the pair of support loops (one row, never two loops). Never add support loops.
- Why: Without them, subdivision rounds off and shrinks the outline and the corners.
- Forge applies it: Retopo and the fix tools never insert parallel tightening loops. Find problems flags any that exist (from Quad Remesher hard-edge splitting or crease cuts) so they can be dissolved. UV step: edges with dihedral above the smoothing angle (about 60-70 deg) are marked sharp and made seams. bake.py bakes with the same split normals. In Unity, import normals as 'Import' and calculate tangents with MikkTSpace so they match the bake.
- Check: Support-loop pairs (two edge chains parallel to a crease within 0.15 x local edge): 0 unless tagged as a chamfer. Edges marked sharp that are also UV seams: 100%. Edges with dihedral above the hard angle that are marked sharp: 100%. Book numbers for subdivision models: 1-2 support edges per tightened edge, 2 recommended. Target on the game mesh: 0.

### T8. The outline is the line that must keep its structure. Support it by extruding the outline outward or duplicating it inward. Once the shape has thickness, each outline edge should sit between two supportive edges, one on the face and one on the rim.

- Applies to: hard-surface plates and panels; thin parts (ears, fins, fenders, signs, blades, wings) (pages 3, 6)
- Mobile game: applies adapted. Keep the priority, drop the extra loops. A normal map cannot fix the silhouette, so the outline gets geometry first and flat interiors can stay sparse. A thin plate is built from two faces plus one rim row of quads across the thickness: one row, no inset loops. Rim border edges are hard when the turn is above the smoothing angle, and the rim gets its own UV strip or a seam. Very thin parts (thickness under about a quarter of the local edge) keep a single rim row, or become a two-sided card where the asset class allows it.
- Why: The outline carries the silhouette. With thickness, both the face side and the rim side need support so the rim edge stays crisp on both sides.
- Forge applies it: In part cutting and fitting, detect thin parts by comparing thickness with the local edge (part map, rings.inscribed_width), and retopo them with a rim exactly one face row deep. Weight silhouette edges above flat interiors in the density map. In the UV step, seam the rim borders where they are hard.
- Check: Silhouette of each part from 8-14 views at gameplay distance: pixel error <= 1 px or IoU >= 0.99 (proposed). Thin-part rims: exactly 1 face row across the thickness. Rim border edges with dihedral above the smoothing angle: marked sharp and seamed (100%).

### T9. A corner is sharp only when edges run close to it from both directions: support loops crossing into a small square at the corner, or meeting at a short 45 deg diagonal. Edges far from the corner make it round, so the spacing decides how sharp or soft each corner is.

- Applies to: hard-surface corners; subdivision (as written) (pages 4-6)
- Mobile game: applies adapted. In low poly, a sharp source corner needs a mesh vertex exactly on it, where the two crease chains meet. A rounded source corner needs only as many segments as its radius requires for the chord error. A corner quad may be split by one short diagonal, as in the book's figure, but never filled with a fan.
- Why: Subdivision rounds a corner over the distance to the nearest edges.
- Forge applies it: Crease cutting traces both crease chains to the corner and snaps a vertex onto the corner point (fixcrease trace + Snap). Rounded corners are resampled with fixcrease.chord_limit. Corner patterns come from a small fixed set (crossing square, one diagonal split), never fans.
- Check: For each source corner (a curvature peak, or two creases meeting): nearest mesh vertex within 0.2 x local edge, and both crease chains end at that vertex (proposed). For rounded corners: chord error <= tolerance, and segment count no more than the tolerance needs + 1.

### T10. Edge flow must follow the shape (the book's 'gravity flow'). Imagine gravity pulling towards the outline: the direction you would walk down onto each part of the outline is the direction the edges should run there. Edges meet the outline and creases squarely, and the loops next to the outline run parallel to it.

- Applies to: all: hard-surface creases and outlines; organic loops that follow the form (mouth, eye and joint rings) (pages 4-6)
- Mobile game: applies. Holds, and matters more at low counts. Aligned edges capture a crease or silhouette with the fewest triangles and shade cleanly; misaligned edges zig-zag across creases, giving stair-step silhouettes and broken shading. On deforming parts the same idea means loops wrap around a limb at the joint, perpendicular to the bone.
- Why: Edges that follow the shape support it. Edges that cut diagonally across the outline fight it, leaving corners soft and the surface uneven after subdivision.
- Forge applies it: Run Quad Remesher with hard-edge detection and the density map. Forge's crease trace and slide/cut then put edge chains on the creases, rings.snap_to_crease aligns part cuts, and joint rings are aligned for rigging. Find problems flags edges that cross a crease and edges that enter it at a slant.
- Check: Creases followed: fixcrease.followed fraction >= 0.9 per crease, with edges within 0.25 x local edge. Entry angle: >= 80% of edges with one end on a crease or outline chain meet its tangent at 90 +/- 25 deg (proposed). Parallel first loop: its distance to the crease has a coefficient of variation <= 0.25 along its length. Edges crossing a crease line: 0. Joint rings: plane normal within 20 deg of the bone axis (proposed).

### T11. To redirect flow: remove the edges that do not follow the shape, re-route the ones that run the wrong way, then bring edges back into the middle areas so everything is evenly spread again.

- Applies to: any local topology edit: crease cuts, part cuts, welds, fix tools (pages 5)
- Mobile game: applies. This is already the shape of Forge's fix loop. Every automatic cut or slide is followed by an even-spacing relax, projected onto the source, with crease and outline vertices locked, and the result is checked before it is kept.
- Why: Redirecting leaves crowded and empty areas behind. Spreading the edges again restores the even distribution of T3 and T4.
- Forge applies it: After fixcrease slide/cut, part cuts (parts.py, rings) and tail or neck welds, run a constrained relax (fixtools Smooth on surface) on the touched zone plus 2 rings. Project onto the source, lock crease and outline vertices, verify, and roll back if the zone got worse.
- Check: In the touched zone: edge-length coefficient of variation after the change <= before and <= 0.35; quad aspect 95th percentile <= 2.0; shape loss no more than 10% worse than before; no new n-gons; no new vertices with valence >= 6. If any check fails, the change is refused and the mesh is left exactly as it was.

### T12. While changing topology, keep it clean and keep quads.

- Applies to: deforming meshes most of all; retopology in general (pages 4, 6)
- Mobile game: applies adapted. The exported mesh is triangulated, so 'keep quads' is a rule for Forge's working mesh. Deforming parts (characters, animals, faces, joints) should be all quads so joint rings, range-of-motion checks and LODs work. On static props and flat hard-surface areas, triangles are acceptable where they do not change the shading. N-gons never reach export. Triangulation is fixed before the bake, so the bake and the game use the same triangles.
- Why: Quads keep loops continuous, so flow can be redirected and support edges added. Triangles and n-gons break loops and pinch under subdivision.
- Forge applies it: retopo._split_ngons removes n-gons. fixtools L2 'Clean triangles' joins triangle pairs into quads along crease edges. Triangulate before the bake (or bake on the triangulated mesh), so the tangent space matches Unity.
- Check: metrics.mesh_metrics: ngons == 0; non-manifold edges == 0. quad_ratio before export >= 0.95 on deforming parts and >= 0.85 elsewhere (proposed). Triangles inside joint bands: 0. Exported triangulation identical to the baked triangulation.

### T13. Do not converge many edges into one point. The first figure fans diagonal edges into the notch corners, and that is where pinching and distortion appear. Turn the flow with quad patterns placed away from the outline instead.

- Applies to: all; especially hard-surface corners and deforming zones (pages 1, 5-6)
- Mobile game: applies. Holds. High-valence vertices and fans cause smoothing artefacts under smooth normals and pinch when skinned. Redirection poles (vertices with 3 or 5 edges) are needed to turn flow, but they belong away from creases, away from the outline and outside joint bands.
- Why: A point where many edges meet carries faces of very unequal size and pulls the surface into a pinch.
- Forge applies it: Set Quad Remesher to favour quads and aligned singularities. Find problems flags vertices with valence >= 6 and fans. Auto fix replaces a fan with a ladder or a pair of poles, and moves poles out of joint bands.
- Check: Interior vertices with valence >= 6: 0 on deforming parts, <= 0.5% elsewhere (proposed). Fan vertices (3 or more triangles meeting there with a minimum angle < 20 deg): 0. Poles (valence 3 or 5) on crease or outline chains or inside a joint band: 0. Distance between poles >= 2 edges.

### T14. Check the result by applying subdivision and bending the shape. Good topology shows no distortion on the bent surface.

- Applies to: subdivision (as written); deforming meshes; shading of any mesh (pages 3, 6)
- Mobile game: applies adapted. Test under the game's real conditions instead of subdivision: deformation (pose the rig through its range of motion), shading (light the smooth-shaded low poly with and without the normal map) and silhouette (view the LODs at gameplay distance). Static props skip the bend test but keep the shading test.
- Why: Spacing and flow problems only show once the surface is smoothed and deformed.
- Forge applies it: For rigged assets, use the Step 8 motion_check (range-of-motion poses, principal_stretch, crossing_faces, skin strain). Add a shading check that compares low-poly vertex normals with the source normals before the bake, and render previews (finalize.previews) under a raking light.
- Check: Range of motion: per-face principal stretch within 0.7-1.4 (proposed); no crossing faces; no flipped faces. Shading before the normal map: interpolated low-poly normal within 15 deg of the source normal on 95% of samples (proposed). Baked normal map: no visible line at UV borders (colour difference across a seam below a small threshold).

### T15. Work in this order: start low poly, make the distribution even, add supportive edges, check the edge flow. The order can change (support edges can come after the flow), and the rules can be bent once they are understood.

- Applies to: pipeline order (pages 2, 4, 6)
- Mobile game: applies adapted. Forge's order: coarse retopo at budget (low poly) -> fit and even out (distribution) -> creases on edges, hard edges and seams (the mobile replacement for support edges) -> flow check and fixes -> verify shape, shading and motion. Because the rules can be bent, Forge treats them as scored findings with thresholds. Only cleanliness (n-gons, non-manifold edges, doubled points) is a hard failure.
- Why: Each step builds on the one before, but the rules are guidelines, not laws.
- Forge applies it: Encode this as the step order and as Find problems' ranking. Each step's checks run before the next step starts.
- Check: Every part passes the T3, T4 and T5 checks before crease cutting, the T10 checks after it, and the T14 checks before export. The QA report records which checks each part passed at each step.

### Figures worth remembering

- p1 (failure case): a flat plate shaped like a rectangle with a trapezoidal notch cut into its right side. Left, the wireframe: evenly spaced rows on the left half funnel into the notch, with diagonal edges fanning into the two notch corners, so spacing is wide on one side and narrow on the other. Middle: the plate subdivided and bent, with a yellow box around the distortion where the wide spacing meets the narrow one. Right: the smooth render shows the surface waving and pinching near the notch.
- p2: the same plate rebuilt as an even grid of near-square quads (4 columns by about 8 rows, the columns leaning to follow the notch walls). Subdivided, it has no distortion, but every corner, outer and notch, is rounded off.
- p3 top: three steps of adding supportive edges. The outline is highlighted in yellow; a red loop is inset just inside the outline (mitred diagonals at the outer corners); the plate is extruded to a thickness with a red support loop on the face and on the rim, so the outline edge sits between two supportive edges.
- p3 bottom: the thick plate bent into an arc, shown as cage, subdivided wire and smooth render. The surface has no distortion and the outline holds, but the corners are still soft.
- p4: two squares. Left (sharp): support loops hug every border; at three corners the two loops cross into a tiny square, and at the top-right corner they meet at a 45 deg diagonal. Right (soft): the nearest loops sit far from the border, so the subdivided corner becomes a large round curve. Spacing decides corner sharpness.
- p5 top: support loops crossing at the outer rectangle corners. After subdivision the outer corners are crisp, while the two notch corners stay rounded because their support loops do not cross near them.
- p5 middle ('gravity flow'): stick figures stand on the outline of the notch walls, and yellow arrows show the direction each edge should run, perpendicular into each wall segment: horizontal into the vertical wall, angled into the slanted walls. The right panel shows the edges that do not follow this direction removed.
- p5 bottom (redirect, then re-spread): a horizontal edge runs straight into the notch wall and edges near the slanted walls turn to meet them squarely. In the final panel, edges are added back into the middle areas, the loops wrap around the notch and the spacing is even again.
- p6 (final result): a quad grid whose loops wrap concentrically around the notch and meet the outline at right angles, with a tight border loop around the whole outline and a short diagonal splitting each outer corner quad. Subdivided and bent, every corner is crisp and the surface is clean. Below it is the four-rule summary.

## Mastering Topology and Hard Surface Modeling (ThomasColin3D), 122 pages

Thomas Colin's 122-page slide-style ebook is a Blender guide to hard-surface topology, written mainly for subdivision (Sub-D) modelling. Chapter 1 (pp. 5-29) covers theory. It compares Sub-D modelling with box modelling and explains quads, triangles and n-gons and when each is allowed. It also covers rerouting, reducing and ending edge loops with the 2:1 to 6:4:2:1 patterns, keeping detail in one area, pole types (3, 5 and 6+ edges), convex and concave corners, and bevel types, shapes and width. Chapter 2 (pp. 30-64) lists beginner errors: uneven density, messy booleans and density mismatches, pinching on curved surfaces and how to fix it by adding density and shrinkwrapping onto the original, support loops added in the wrong place, unapplied scale, triangles next to quads, how to subdivide flat and curved areas, inverted normals, non-manifold geometry (internal faces, single-vertex joins, stacked duplicates), and why a UV sphere is worse than a quad sphere. Chapter 3 (pp. 65-112) shows techniques: inset, bridge, mesh to curve, the LoopTools tools (Relax, Circle, Gstretch, Space, Curve), F2, rip, automerge with edge splitting, triangles to quads, spin and radial arrays, shrinkwrap with vertex groups, lattice, proportional editing, twist, extrude manifold, smooth vertices, poke, three ways to turn n-gons into quads, and a pre-export checklist covering scale, transforms, normals, merging, manifold geometry and UVs. Chapter 4 (pp. 113-119) describes his working order: for patterned models, start from the pattern's segment counts and use radial arrays; for models without patterns, start with simple shapes, then the contour, then matched edge counts, then an even fill. The book does not cover game budgets, LODs, smoothing groups, weighted normals, rigging or normal-map baking. Its support-loop and subdivision rules therefore have to be translated for a baked low-poly mobile asset. Where a rule below gives a threshold marked "proposed", the book gives no number.

36 principles: 15 apply, 20 apply with changes, 1 not for mobile.

### T1. How strict the topology must be depends on what happens to the mesh. A mesh that deforms or is subdivided needs all-quad, evenly spaced, well-flowing topology. A mesh that is neither deformed nor subdivided can use triangles and n-gons freely, because then only its shape and shading matter.

- Applies to: all asset types; it decides which rule set runs (pages 6, 9)
- Mobile game: applies adapted. Nothing is subdivided at runtime, so deformation is what decides. Skinned assets (characters, pedestrians, animals, animated props, doors, suspension parts) get the strict rules in their deforming zones and a relaxed set elsewhere. Static props and building pieces get the relaxed set: triangles are allowed, and they are judged only on silhouette, shading, bake quality and the triangle budget.
- Why: Quads deform and subdivide predictably. Triangles and n-gons only cause trouble where the surface bends, stretches or is subdivided.
- Forge applies it: The asset type the director chooses before Step 4 selects a rule profile. partmap.py regions and the joint positions (joints.py, rig brief) mark the deforming bands. Every check below reads the profile and the zone, so Find problems never reports a rule where it does not apply.
- Check: A profile is stored in the job before Step 4. Every finding is tagged deforming, curved-static or flat-static. Findings outside the zones where a rule applies are suppressed. Counts are reported per zone.

### T2. Triangles, n-gons, poles and uneven spacing are harmless on flat surfaces but cause pinching and shading artefacts on curved ones. Enforce the rules on curved areas and relax them on flat areas.

- Applies to: all; hard-surface panels in particular (pages 6, 9, 13, 76)
- Mobile game: applies. Measure flatness on the dense AI source, not on the low-poly. A baked normal map hides part of the shading error but not silhouette or skinning problems, so keep the split.
- Why: On a flat area all normals are equal, so the mesh arrangement does not show. On a curved area, interpolated normals reveal it.
- Forge applies it: For each low-poly face, measure the spread of source normals under its footprint (density.py already scores bending). Label each face flat or curved and pass the label to Find problems and to every rule below.
- Check: A face is flat when the 95th percentile of the angle between source normals in its footprint is 3 deg or less and the low-poly dihedrals around it are under 2 deg (both proposed). Triangles, n-gons and poles are reported separately for flat and curved faces.

### T3. Use quads in curved and deforming areas. Triangles belong only in flat, non-deforming areas.

- Applies to: organic deforming meshes, joints, curved surfaces (pages 6, 9, 84-85)
- Mobile game: applies adapted. The export is triangulated anyway. In deforming zones, quads matter for three reasons: edge loops exist for skinning, LOD reduction can work by loops, and Forge, not Unity, chooses the triangulation. Static props may keep triangles everywhere.
- Why: Quads keep surfaces smooth and deform predictably. Triangles in a bending area fold unpredictably.
- Forge applies it: Step 4 (Quad Remesher) gives quads. A fix tool clears triangles out of joint bands: first it joins adjacent triangle pairs (bmesh join_triangles with angle limits), then it slides the triangle along its loop by edge rotation, and as a last resort it does the 3-quad split (T21). Each fix is checked against the source fit. At export Forge triangulates every quad itself, choosing the diagonal that best matches the source.
- Check: In joint bands, triangles make up 2% or less of the faces, with none within one ring of the bend line (proposed). quad_ratio from metrics.mesh_metrics is reported per zone. At export, Forge's triangulation keeps the surface within the sag tolerance of T13.

### T4. N-gons (five or more sides) are acceptable only on flat surfaces. Turn the others into quads with tools: triangulate and then join triangles into quads, or delete the face and bridge or grid-fill the hole. Never connect vertices by hand.

- Applies to: all (pages 9, 107-111)
- Mobile game: applies adapted. The exported mesh must contain no n-gons at all, because Unity triangulates them blindly into fans and slivers when they are concave. Forge resolves every n-gon itself: flat convex ones with beauty triangulation, curved ones by turning them into quads.
- Why: N-gons cause shading issues and artefacts on curved surfaces, and their triangulation is undefined.
- Forge applies it: A resolution chain in cleanup and fixtools: (1) planar and convex: beauty-triangulate at export; (2) otherwise triangulate and join triangles into quads; (3) if triangles remain in a curved zone: delete and grid-fill when the boundary edge count is even, otherwise bridge. Each step is verified, and the change is rolled back if it fails.
- Check: metrics.ngons is 0 in the exported mesh. Before export, every n-gon must be planar (maximum vertex distance from its best-fit plane at most 1% of its mean edge length, proposed) and convex (every corner angle under 180 deg). Otherwise it is flagged.

### T5. Change density with local reroute, reduce or terminate patterns (2:1, 3:1, 4:2:1, 5:3:1, 6:4:2:1) so loops stop near the detail that needs them, instead of running across the whole model. The book calls this the most important topology skill.

- Applies to: all; detail regions such as the face, hands, vents and panels (pages 11-12, 115)
- Mobile game: applies. This matters even more within a 3-15k triangle budget. Each reduction pattern creates a 3/5-pole pair, so place it on a flat or hidden area (T7).
- Why: Loops that run across the model over-subdivide the sides, make polygon sizes uneven and waste polygons.
- Forge applies it: In Step 4, the density map (density.py qr_density and the region factors) lets density vary by region. Afterwards Find problems traces edge loops leaving detail regions and flags leaks. A fix tool inserts a 2:1 or 3:1 reduction at the border of the detail region, then reprojects and verifies.
- Check: Walk every edge loop. Flag it when, inside a low-detail region, its mean edge length stays below 0.5 times that region's target edge length (target = budget share / area) for more than three consecutive faces (proposed). Report the share of faces smaller than 0.5 times their region target.

### T6. Keep face size even, as if the mesh were a grid. Detail adds density only around itself, and the transition back is gradual, with no polygons of drastically different sizes side by side.

- Applies to: all (pages 12, 31, 33-35, 119)
- Mobile game: applies adapted. In a game asset, density follows importance: the face, hands and silhouette are denser, while undersides and hidden areas are sparse. Even size means even within a region of equal importance, with smooth transitions between regions.
- Why: Uneven density stretches textures, distorts under deformation and wastes budget.
- Forge applies it: Limit Quad Remesher's adaptive size per region in Step 4. Then run a relax pass (tangential smoothing, then reprojection onto the source) to even out sizes. Find problems flags sudden size jumps.
- Check: For edge-adjacent faces, the 95th percentile of the larger-to-smaller area ratio is at most 2.0 and the maximum at most 4.0 (proposed). Within each partmap region, the coefficient of variation of edge length is at most 0.35 (proposed). All values are ratios, so they work at any scale.

### T7. Poles (vertices with more or fewer than 4 edges) cannot be avoided; they redirect edge flow. There are three kinds: N-poles (3 edges, at corners and loop ends), E-poles (5 edges, where loops converge on curved areas) and 6+ poles. Keep poles away from curved and deforming areas, put them on flat or hidden areas, and minimise 6+ poles. On a flat area any number of edges can meet without harm.

- Applies to: organic deforming meshes, joints, the face, curved hard surfaces (pages 13-14)
- Mobile game: applies adapted. Without subdivision, a 3- or 5-edge pole costs little shading, and the baked normal map hides most of it. Pinching under skinning remains, though, and a 6+ pole on a curved area still shows. No pole inside a joint bend band, no 6+ pole on a curved face, and 3/5-edge poles are fine on flat or hidden areas and at the ends of reduction patterns.
- Why: Poles in the wrong place cause pinching, unpredictable deformation and shading artefacts.
- Forge applies it: Retopo: steer edge flow with Quad Remesher guides (marked feature edges, crease cuts). Post-pass: a fix tool moves poles out of joint bands along their loop by rotating edges, or dissolves a 3/5-pole pair, then reprojects and verifies. Pole counts per zone are added to metrics.mesh_metrics.
- Check: Count interior vertices with valence other than 4 (boundary vertices excluded). There are no poles within one ring of a joint's bend line (proposed) and no vertex with valence 6 or more on a curved face. Report poles per 100 faces per zone.

### T8. A latitude-longitude (UV) sphere has huge poles at the top and bottom that pinch, especially under shiny or rough materials. For round shapes use a quad sphere (a cube pushed into a sphere, with eight 3-edge corners) and push it onto the exact shape.

- Applies to: domes, heads, eyeballs, knobs, lamp globes, rounded caps (pages 60-64)
- Mobile game: applies adapted. On curved areas, no vertex should have valence 7 or more. A flat cap, such as a wheel face or a pipe end, may keep a triangle fan, because flat areas do not show poles (T2).
- Why: Many thin triangles meeting at one point give a pinched highlight.
- Forge applies it: When Forge builds caps (parts.py plug from ring, rescue.py tail root, the final gate's local rebuild), a curved cap gets a grid fill or the circle-in-grid layout of p74; only a flat cap gets a fan or n-gon. A fix tool replaces a fan on a curved area with a quad patch and reprojects.
- Check: No fans on curved regions, where a fan is a vertex with valence 7 or more whose faces are all triangles. Maximum valence on curved faces is at most 6 (5 preferred, proposed). A cap counts as flat when its maximum deviation from its best-fit plane is at most 2% of its radius (proposed).

### T9. A manifold mesh has every edge shared by exactly two faces, a clear inside and outside, and no holes. Non-manifold cases are edges with more than two faces, a vertex joining otherwise separate parts, internal faces or edges, and zero-thickness or stacked faces. The fixes are merge by distance, recalculate normals, delete loose geometry, and select non-manifold to find the rest.

- Applies to: all (pages 56-59, 112)
- Mobile game: applies adapted. Game assets may keep declared openings where nobody looks: a building piece's back, an underside resting on the ground, a car without an interior, or cut caps Forge declares. Edges with three or more faces, bowtie vertices, internal faces, duplicate faces and zero-area faces are never allowed.
- Why: Such geometry cannot exist as a solid. An internal face shows as a sharp line on a smooth surface because its edge has three faces, and non-manifold geometry breaks booleans, subdivision, bakes and exports.
- Forge applies it: The final gate (doubled points, overlapping faces, local rebuild of openings) plus the same checks after every cut, plug, weld and fix. A failure rolls the change back and gives a plain-words reason.
- Check: non_manifold_edges = 0 (metrics). Bowtie vertices (incident faces forming more than one fan) = 0. Duplicate faces (same vertex set) = 0. Overlapping coplanar faces (centres within 1% of the local edge length, normals within 1 deg of parallel) = 0. Loose vertices and edges = 0. Zero-area faces (under 1e-6 of the mean face area) = 0. Boundary edges = 0 except on declared openings.

### T10. Combining, booleans, spins, arrays and mirroring leave duplicate vertices and stacked faces that look fine until the mesh is subdivided or shaded. Always merge by distance and look for floating vertices, because they hide.

- Applies to: all; mirror, radial and part welds especially (pages 35, 59, 86-87, 112, 116)
- Mobile game: applies. The merge distance must be a ratio of the local edge length, never fixed metres (the book shows 0.001 m), so real thin details such as eyelids and lips are never welded, on small or large assets.
- Why: Duplicate vertices create invisible seams (split normals, cracks, wrong bakes), and stacked faces z-fight.
- Forge applies it: cleanup.py _clean_mesh, density.symmetrize, the rescue.py weld, radial arrays (T18) and export all merge at about 1e-3 times the local mean edge length (proposed), then check the result.
- Check: Unconnected vertex pairs closer than 1e-3 times the local mean edge length = 0. Vertices without faces = 0. Report the merge count; a large count points to an upstream bug.

### T11. Each operation must leave clean, closed geometry. A plain extrude beside perpendicular faces leaves internal faces, a hole, two unconnected vertices and overlapping edges; extrude manifold keeps it closed. Boolean results leave long thin triangles, n-gons, non-manifold edges and floating vertices. Boolean inputs must be watertight, with correct normals, no duplicates, no internal faces and no self-intersections, and the cutter's density must match the target's. Rebuild the messy area afterwards.

- Applies to: Forge's cut, plug, weld, crease-cut and fix operations (pages 32-35, 102-103)
- Mobile game: applies. This maps directly onto split_off, plug from ring, the tail-root weld and the crease cut.
- Why: Repairing afterwards is slow; the operation itself must produce clean geometry.
- Forge applies it: A transactional wrapper (already a director rule) runs the checks of T9, T10 and T12 on the touched region plus two rings before keeping any change. On failure it rolls back and says why.
- Check: In the touched region: non-manifold = 0, n-gons = 0, slivers = 0, loose vertices = 0. Across a cut or weld seam, the ratio of edge lengths on either side is between 0.67 and 1.5 (proposed; Forge already matches quad size at part roots).

### T12. No long thin triangles (slivers). They come from booleans and from insets on sparse curved surfaces, and they give shading streaks and pinching.

- Applies to: all (pages 32, 36)
- Mobile game: applies. On mobile, thin triangles also shade inefficiently on the GPU and collapse badly in LODs.
- Why: Interpolated normals change abruptly across a sliver, and the bake stretches texels along it.
- Forge applies it: Find problems flags slivers. A fix flips the diagonal by rotating an edge, collapses the shortest edge, or re-triangulates the pair, then checks the fit against the source.
- Check: After Forge's own triangulation: every triangle has a minimum interior angle of at least 8 deg and an aspect ratio (longest edge to height) of at most 8 (proposed). Every quad has a longest-to-shortest edge ratio of at most 4 and corner angles between 30 and 150 deg (proposed).

### T13. Curvature is easy to lose. Low density plus an inset on a curved surface gives long diagonal edges and visible pinching. The fix is more density, so the diagonals get shorter, plus a shrinkwrap onto a perfect copy of the original surface, which the book calls the industry standard. A plain subdivide is fine on flat areas but loses curvature on curved ones. Limit the shrinkwrap with a vertex group so parts that should not stick are left alone.

- Applies to: curved surfaces: organic and hard surface (car bodies) (pages 36-37, 49-51, 62-64, 89-93)
- Mobile game: applies adapted. Forge's perfect copy is the dense AI source, which is also the bake's high-poly. Every Forge edit that adds or moves vertices (density boost, crease cut, plug, relax, chamfer) is followed by a projection onto the source. A region mask (partmap, part ids) plays the role of the vertex group, so new caps and parts are not pulled onto the wrong surface.
- Why: Points created on flat facets sit inside the true curve, so the surface gets flat spots and dents.
- Forge applies it: Run density.conform and density.carve after every fix tool, on the touched region only, with masks from partmap.py and the split ids.
- Check: Each vertex is within 0.0012 times the model size of the source (density tol_rel). The sag of each face at its centre and edge midpoints is at most 4% of the edge length (conform max_rel). Both are Forge's current values. In curved zones, no face has an aspect ratio over 3 with its long axis across the curvature direction (proposed).

### T14. A bend needs enough segments. A bridge without enough cuts is just a straight connection, and the cut count and smoothness set the curvature. Twist and proportional deformation without enough geometry give uneven, pinched results.

- Applies to: tubes: tails, horns, trunks, limbs, pipes, cables, handles (pages 68-71, 98-99)
- Mobile game: applies adapted. Choose the ring count from the bend angle: segments at least bend angle divided by the maximum angle per segment, with a larger allowance for background assets, within the budget. For skinned tubes, judge the bent animation pose, not the rest pose.
- Why: A curve is drawn as a polyline: too few segments show facets or collapse.
- Forge applies it: Step 4 boosts density on strongly bent tubes (density.boost). sections.py and rings.py measure the ring planes. motion_check measures ring-to-ring angles in the range-of-motion poses. A fix adds a loop (loop cut plus reprojection) where the angle is too large.
- Check: Along a tube's centre line, the angle between consecutive ring planes is at most 20 deg for hero assets and 30 deg for background assets (proposed). Static tubes are measured at rest; skinned tubes at the peak range-of-motion pose.

### T15. Deformers (lattice, proportional editing, twist) only give smooth results when the mesh has enough geometry where it deforms; otherwise it pinches or bends unevenly.

- Applies to: joints of characters, animals and animated props (pages 94-99)
- Mobile game: applies adapted. The book gives no numbers. Common game practice, not the book, is three loops at hinge joints (one on the joint line and one on each side) and loops spread along twist zones (forearm, neck), all within the triangle budget.
- Why: Skinning is a deformer too: too few loops at a joint collapse its volume and break the silhouette.
- Forge applies it: Joint positions come from joints.py and the rig brief. Find problems counts the loops that encircle each joint band. A fix adds a loop or slides existing loops toward the joint, then reprojects. motion_check (skin strain, folds) verifies the result in the range-of-motion poses.
- Check: Within plus or minus 0.5 limb radius of a joint, at least three encircling loops at hinge joints and at least two at other joints (proposed). motion_check strain and fold values per region stay under their existing thresholds.

### T16. Edges along a loop must be evenly distributed. Relax evens out spacing and flow and removes small bumps while keeping the shape; Space spreads vertices evenly along a path, keeping its ends and shape; Smooth Vertices cleans up messy topology. Even spacing matters little on flat areas but a great deal on curved ones.

- Applies to: all curved surfaces (pages 72-77, 104)
- Mobile game: applies. The relax must move vertices only along the surface and then project them back onto the source, or the shape shrinks. HC (Humphrey-Clough) relaxing keeps the form better, as the book notes.
- Why: Uneven spacing causes shading waves, texture stretching and poor deformation.
- Forge applies it: Forge's Smooth fix tool plus a global relax after Step 4, limited to curved zones. Feature lines, part seams, UV seams and sharp lines stay pinned. Each relax is followed by projection onto the source (T13) and refused if density.shape_loss gets worse.
- Check: In curved regions, the coefficient of variation of edge length along each loop is at most 0.25 (proposed), and 95% of quads have every corner angle between 45 and 135 deg (proposed). density.shape_loss does not increase.

### T17. Feature lines should be clean: Gstretch makes a loop a straight line between its ends (followed by Space to even it out), Circle makes it a true circle, and Curve builds smooth surfaces from a few control points.

- Applies to: hard surface: vehicles, machines, props, building pieces (pages 74-79)
- Mobile game: applies adapted. Feature chains along sharp creases of the source that are nearly straight or nearly circular are snapped exactly to a line or circle fitted to the source, then spaced evenly. Organic assets are skipped.
- Why: Hard-surface objects read through clean straight and circular lines, so wobbles show in the silhouette and highlights.
- Forge applies it: fixcrease.py already traces crease lines. Add a straighten-or-round pass: fit a line or circle to the source crease points by least squares, snap the chain to it when the residual is small, space the vertices evenly, then verify the fit to the source.
- Check: Per feature chain, compute the residual to its best-fit line or circle divided by the chain length. Between 0.2% and 3% (proposed) means the line is meant to be straight or round but wobbles, so snap it. After snapping the residual must be under 0.2% and the source distance within tolerance.

### T18. Start a patterned model from its pattern, because the pattern fixes how many faces, vertices and edges are needed (the Oreo example: 90 outer sides, then 12, then 12). Model one copy and radial-array it, merge by distance, and keep one wedge for later edits. Reduce edges between rings with different counts so the centre does not get too dense, and do the patternless part last.

- Applies to: objects with rotational repetition: wheels, rims, fans, lamp heads, bins, columns, gears (pages 86-88, 114-116)
- Mobile game: applies adapted. Detect the order of rotational symmetry on the source. Pick each ring's segment count as a multiple of that order within the tier budget, and pick LOD counts that suit the repetition (the research plan's wheel kit uses 16/10/6 sides). Move between ring counts only with reduction patterns (T5).
- Why: The pattern's counts constrain everything else; starting elsewhere makes them impossible to match.
- Forge applies it: A new radial mode in Step 4: detect the symmetry order by testing rotations of 360/n deg against the source, retopologise one wedge, array it and weld (T10). Keep the result only if it fits the source at least as well as a plain retopology.
- Check: The detected order n repeats with a self-match error under 0.5% of the radius (proposed). Every ring's segment count is a multiple of n. The edge count changes between rings only through reduction patterns, with no triangles or n-gons there. The weld leaves no doubles.

### T19. For models without patterns, find the simple shapes first (circles around eyes and nostrils, the half circle of the nose), then build the main contour, then connect everything so all faces are quads. Align top edges with bottom edges and keep an equal number of edges everywhere so no triangle or n-gon is forced. Finally fill the remaining space with polygons of similar size.

- Applies to: organic and free-form shapes: faces, creatures, carved details (pages 117-119)
- Mobile game: applies. This order maps onto automatic retopology: feature loops first (eyes, mouth, nostrils, ear holes, wheel arches, windows), then the silhouette and part borders, then the fill.
- Why: If opposite sides of a region have different edge counts, a triangle or n-gon is forced somewhere.
- Forge applies it: Give Quad Remesher the feature loops as guides (face-kit loops, crease cutting), or cut them after retopology (fixcrease). Then run a parity check on the patches between feature loops: a region can be filled with quads only if its boundary edge count is even. Fix an odd boundary by adding one vertex on its feature loop at a flat or hidden spot.
- Check: Every detected feature has a closed edge loop around it within 0.5 times the local edge length of its border (proposed). Every patch bounded by feature loops and part seams has an even boundary edge count. On four-sided patches, opposite sides have equal counts or differ only through a reduction pattern.

### T20. Around openings and contained details, loops run in rings parallel to the rim, with spokes radiating out, and a ring of loops keeps the detail's density from spreading across the model. The book shows this with the LoopTools Circle in a grid, the slots in a plate, and the eye and nose rings on a carved dragon.

- Applies to: eyes, mouth, nostrils, holes, wheel arches, windows, vents (pages 12, 74, 117-118)
- Mobile game: applies. On faces, the rings are the deformation loops the mobile face plan needs (jaw, lids, six mouth shapes, blink). Hard-surface holes need one or two rings.
- Why: Ring loops give a clean rim, room for a hard edge and, on faces, the loops that deform for blinks and speech.
- Forge applies it: The face kit and crease cut build one or two rings around the eyes and mouth. Forge's plug from ring and Quad Remesher guides handle holes.
- Check: Each opening has at least one closed loop parallel to its rim on static assets and at least two on deforming ones such as eyelids and mouth, with an offset-spacing coefficient of variation of at most 0.3 (proposed). No pole sits on the first ring of a deforming opening.

### T21. Fix stray triangles locally. When two triangles sit next to a quad, do not add loops across the model; reroute them locally so the two triangles and the quad become three quads at the same density. A single triangle becomes three smaller quads when a loop is run through it.

- Applies to: curved and deforming zones (pages 46-48, 84-85)
- Mobile game: applies adapted. Only in curved or deforming zones (T1-T3). Leave triangles on flat static areas alone, and keep the local fix within budget.
- Why: Global loops waste polygons and spread the problem; a local fix keeps the density.
- Forge applies it: A fix tool tries, in order: (a) join two adjacent triangles into a quad when their shared edge's dihedral is under 10 deg and the result is convex; (b) slide the triangle along its loop by rotating edges into a flat or hidden area; (c) the three-quad split, with the new loop continued to a boundary or pole. Each step is verified for fit, sag and quad shape.
- Check: Triangles in curved and deforming zones are counted before and after. Each removed triangle adds at most three faces, and no n-gons appear.

### T22. Close gaps with proper quads (the F2 add-on), bridges or grid fill, not with a stray triangle or vertices joined by hand.

- Applies to: Forge plugs, caps and leftover openings (pages 74, 80-81, 109-111)
- Mobile game: applies. A curved cap gets a grid fill or the circle-in-grid layout (T8). A flat cap may be an n-gon that is beauty-triangulated at export.
- Why: Fills made of triangles or n-gons break flow and shading.
- Forge applies it: parts.py plug from ring and the final gate's local rebuild decide per cap: an even boundary count on a curved cap gets a grid fill; an odd count gets one extra rim vertex in a hidden spot, then a grid fill; a flat cap gets beauty triangulation.
- Check: Curved plugs have a quad ratio of at least 0.9 (proposed) and a maximum valence of at most 5. Plug faces are within the T6 size ratios of the rim faces.

### T23. Where two edges cross there must be a vertex: automerge with Split Edges & Faces adds one automatically.

- Applies to: all; welds and seams especially (pages 82-83)
- Mobile game: applies. In real-time rendering, T-junctions show as sparkling pixel cracks, and they upset the bake cage.
- Why: A vertex lying on an edge without being connected to it (a T-junction) leaves cracks and shading seams.
- Forge applies it: The final gate detects vertices lying on edges they do not belong to, and edges crossing inside faces, splits the edge at that point and welds.
- Check: Vertices within 1e-3 times the local mean edge length of an edge they are not part of in the same shell, with the projection falling inside that edge = 0.

### T24. Normals must face the right way (outward) and be consistent. Check face orientation and recalculate.

- Applies to: all (pages 53, 112)
- Mobile game: applies. Mirrored parts must have their negative scale applied and then their normals recalculated, because Unity culls back faces.
- Why: Inverted normals render black or invisible and break bakes and booleans.
- Forge applies it: cleanup and finalize recalculate normals. Every fix is verified afterwards. Mirrored objects get their scale applied, then their normals recalculated.
- Check: Winding is consistent: every manifold edge is traversed in opposite directions by its two faces. Every closed shell has positive signed volume. For open shells, rays cast from face centres along the normals: at least 95% escape to infinity (proposed).

### T25. Before modelling measurements and before export: apply scale and transforms (scaling in object mode makes bevels uneven), use real-world scale, and place the model at the world centre. The lattice is the exception: it is scaled in object mode.

- Applies to: all (pages 45, 54-55, 96, 112)
- Mobile game: applies. For Unity: 1 unit = 1 m, the origin at the ground contact for characters and props or at the axle centre for wheels, axes converted, and the real height written to the manifest. Forge measures everything as ratios after the scale is applied.
- Why: Unapplied scale distorts every width-based operation and confuses other programs.
- Forge applies it: finalize.export applies transforms, sets the origin by asset class and compares the size with the class range.
- Check: Scale is (1,1,1) and rotation is 0, within 1e-5. The origin follows the class rule. The size is within the class range, for example a person 1.4-2.1 m tall or a car 3.5-5.5 m long (proposed).

### T26. Nothing in real life is perfectly sharp: corners get a small bevel that catches light. Bevel widths must be uniform (turn loop slide off), a sharp profile (shape 1) keeps corners square, and you sharpen only the corners that need it instead of adding support loops everywhere; loop cuts in the wrong places stretch bevels and textures. Prefer real geometry to render-only bevels, and apply modifiers before export.

- Applies to: hard surface; smoothing / hard edges; baking (pages 19-24, 40-44)
- Mobile game: applies adapted. Support loops are a subdivision tool and do not belong on a mobile low-poly; the bevel highlight comes from the normal map baked from the source. This is an adaptation, not the book's text. An edge with a large dihedral (roughly 60 deg or more, proposed) becomes a hard edge (split normals) and must lie on a UV seam; medium angles stay smooth and the bake carries the bevel. Hard-surface edges that shape the silhouette at hero distance may get a one-segment chamfer of uniform width. The exported mesh is real geometry with no unapplied modifiers except the armature.
- Why: The light caught by a bevel sells a hard shape, but uneven widths or extra loops look wrong and waste polygons.
- Forge applies it: Step 5's uv.py angle_seams already puts seams on sharp edges. Add marking sharp edges by angle, using the source creases and the low-poly dihedral; a weighted-normal pass for hard-surface classes, applied before export; and a seam/sharp consistency check before the bake.
- Check: Every sharp edge is a UV seam (100%). No sharp edge has a dihedral under 30 deg (proposed; likely a mistake). Chamfer width varies by at most 0.1 coefficient of variation along a chamfer strip (proposed). No unapplied modifiers except the armature at export.

### T27. Every loop must earn its place. A professional sharpens only the corners that need it and reduces loops elsewhere, instead of cutting loops everywhere.

- Applies to: all; budget and LOD (pages 11, 40-44)
- Mobile game: applies. On static assets, a loop that adds no shape is waste. On skinned assets, keep the loops needed for deformation (T15) even if they add no shape at rest.
- Why: Extra loops cost polygons and add stretching without adding shape.
- Forge applies it: A post-pass after Step 4, and the LOD stage: test-dissolve each edge loop, reproject, and measure the shape change against the source. Outside joint bands, feature loops, UV seams and sharp lines, propose removing loops under the tolerance and report the triangles saved.
- Check: A loop is redundant when dissolving it changes the shape by less than 0.2% of the model size (Hausdorff distance to the source, proposed) and it is not in a joint band or on a feature line, seam or sharp line. Report the count of redundant loops and the triangles they cost.

### T28. Concave and convex corners are bevelled differently. A convex bevel subdivides cleanly as it is. A concave bevel needs its corner vertices connected in a particular way, otherwise the bevel distorts and textures stretch; the support loop behind it absorbs the distortion.

- Applies to: hard-surface chamfers at concave corners (pages 15-18)
- Mobile game: applies adapted. Relevant only when Forge keeps a chamfer as geometry (T26). At a concave chamfer corner, use the corner diamond or keep the corner triangles on a flat area, with no sliver across the corner.
- Why: Wrong routing at concave corners shows as pinching on curved surfaces.
- Forge applies it: When adding a one-segment chamfer, route concave corners with the diamond pattern, then run the sliver and fit checks.
- Check: At concave chamfer corners, no face has a corner angle under 30 deg or an aspect ratio over 4 (proposed), and the corner faces are within the source fit tolerance.

### T29. Put UV seams in less visible places.

- Applies to: UV unwrap (pages 25, 112)
- Mobile game: applies adapted. Seams also belong on hard edges (T26), along part borders and natural creases, under the arms, on the inside of legs and on undersides; never across the front of the face or along the top of the head. Allow for the third-person game camera.
- Why: Seams show as colour and normal-map discontinuities.
- Forge applies it: uv.py seam cost = visibility (ambient occlusion and sampling from typical camera directions) times length, preferring concave creases and hard edges. UVgami receives the same masks. Step 5 compares seam_ratio.
- Check: At most 15% of seam length lies in high-visibility areas with a visibility score over 0.6 (proposed). metrics.uv_layout seam_ratio is reported. No seam crosses the partmap 'face' front region.

### T30. UV islands should fill as much of the UV space as possible to get the best texture resolution.

- Applies to: UV packing, baking (pages 112)
- Mobile game: applies. Mobile texture memory is tight, so coverage matters even more. Padding must still be large enough for the mip levels in use, or colours bleed at distance.
- Why: Unused UV space is wasted texture memory and resolution.
- Forge applies it: UVPackmaster or UVgami pack with a margin set from the target resolution; the one-material atlas stage repacks parts.
- Check: UV coverage (metrics._coverage) is at least 0.70 (proposed). The minimum gap between islands is at least the padding in pixels for the target resolution, for example 4 px at 1K and 8 px at 2K (proposed).

### T31. Texel density must be the same everywhere; a checker texture shows it.

- Applies to: UV, baking (pages 112)
- Mobile game: applies adapted. Density is uniform within an asset except for declared boosts (a hero's face, the front of a car), and consistent per class across the world: the research plan proposes about 1024 px/m for hero faces, 512 for vehicles, 256-512 for props and 128-256 for buildings.
- Why: Mixed density looks blurry beside sharp areas and wastes resolution.
- Forge applies it: Step 5 already measures texel_density_cv and px/m. Islands are scaled to equalise density, with per-region boost factors from partmap.
- Check: texel_density_cv is at most 0.15 outside declared boost regions (proposed). px/m is within plus or minus 20% of the class target (proposed).

### T32. UVs must not overlap.

- Applies to: UV, normal and AO baking (pages 112)
- Mobile game: applies adapted. A unique baked normal or AO map needs no overlaps. To save budget, identical repeated parts (four wheels, a radial wedge, a mirrored half) may share UV space only as a declared stack, with matching bakes and the mirror tangent handled. The default is no overlap.
- Why: Overlaps put two surfaces on one texel, which corrupts unique bakes.
- Forge applies it: Step 5 packing, a rasterised overlap test, and declared stacks coming from the radial and mirror modes (T18).
- Check: Overlapping UV area = 0, excluding declared stacks (pixels covered by more than one triangle, rasterised at 1024). Flipped UV triangles (negative area) = 0 unless they belong to a declared mirror stack. Declared stacks match exactly.

### T33. Give the model a material with a proper name.

- Applies to: export (pages 112)
- Mobile game: applies adapted. Materials drive draw calls on mobile. The count per tier is capped (one for pedestrians and props, two or three for cars in the research plan), and names follow the manifest's category prefixes.
- Why: Other software and the engine identify and share materials by name.
- Forge applies it: finalize.export names materials from the asset id and role and checks the material count against the tier.
- Check: Every face has a material. The material count is at most the tier cap. Names match the naming pattern.

### T34. Pinching and pole artefacts show most under a shiny matcap and on rough or shiny materials, so judge surfaces under glossy shading.

- Applies to: baking, final shading check (pages 36, 60)
- Mobile game: applies adapted. Make it numeric after the bake: rebuild the final shading normal (the low-poly's interpolated normal plus the tangent-space normal map) and compare it with the source normal. Pinching shows as error concentrated around poles, slivers and long diagonals.
- Why: Glossy highlights magnify normal discontinuities that diffuse shading hides.
- Forge applies it: bake.py samples texels after baking, reconstructs the world normal, compares it with the source normal at the hit point, and writes a heat map for the review sheet. Find problems uses the hotspots to point at topology causes.
- Check: Per region, mean angular error is at most 5 deg and the 99th percentile at most 20 deg (proposed). Hotspots (connected texel areas over 20 deg larger than 0.5% of their island) are listed with their location.

### T35. Keep the original: duplicate the model before deforming it or adding detail, and prefer non-destructive workflows so the original shape can always be restored.

- Applies to: the whole pipeline (pages 89, 95, 97)
- Mobile game: applies. This matches Forge's rule that every automatic change is checked before it is kept and a refused change leaves the mesh exactly as it was. The untouched source is the reference for every fit check and for the bake.
- Why: Destructive edits cannot be undone once their result is found to be bad.
- Forge applies it: A transactional snapshot (a bmesh copy or undo point) around every tool. The source is kept read-only in the job.
- Check: After a refused change, the mesh hash (density.exact_hash or fingerprint) equals the hash from before. The source hash stays the same for the whole job.

### T36. Subdivision rules: in Sub-D modelling, triangles and n-gons turn into quads plus poles when subdivided; support loops and creases hold sharp edges; and a curved area must be subdivided with Catmull-Clark and creases, not a plain subdivide.

- Applies to: subdivision only (pages 6, 10, 40-44, 49-51)
- Mobile game: not for game mobile. There is no runtime subdivision on mobile, so do not add support loops to low-poly game meshes (T26, T27). This becomes relevant only if Forge ever builds a subdivided high-poly bake source for hard-surface assets from a clean cage; then these rules apply to that cage.
- Why: Subdivision rounds every edge unless it is held by support loops or creases.
- Forge applies it: None for the shipped mesh. If a subdivided bake source is ever built, apply the support-loop and crease rules to the cage before subdividing.
- Check: Shipped mesh: no edge loop that exists only as a support loop (covered by T27). Optional bake cage: every sharp feature edge is creased or has support loops on both sides.

### Figures worth remembering

- p11: loop reduction patterns drawn as quad strips: 6:4:2:1, 5:3:1, 4:2:1, 3:1 and 2:1 (right and left). Parallel loops merge into fewer loops over one or two rows, each merge creating a 3/5-edge pole pair.
- p12: localized topology. A plate with four round holes and five slots. On the left the slots' loops run to the plate edges, so the sides become dense and uneven. On the right the slots are wrapped by rings that contain their loops, and the sides stay even.
- p13-14: pole types. A cube corner is a 3-edge (N) pole; where a floor meets an extrusion is a 5-edge (E) pole; 6+ edges are the worst. On the Oreo's flat face, rings of 5-edge poles are harmless.
- p15-18: convex vs concave bevels. A convex corner bevel becomes a diamond face and subdivides cleanly. A concave corner needs its vertices connected behind the bevel in one of two shown ways, so the support loop absorbs the distortion.
- p10: a triangle and an n-gon after one subdivision level: all quads, but with a 3-edge pole at the triangle's centre and a 5-edge pole at the n-gon's centre.
- p36-37: pinching. An inset on a low-density sphere gives long diagonal edges and a visible pinch. A higher density plus a shrinkwrap onto a perfect sphere fixes it.
- p46-48: two triangles next to a quad become three quads with three added edges and two removed, at the same density, instead of loops across the model.
- p57-59: non-manifold examples. A sharp line on a smooth sphere caused by an internal face (an edge with three faces); two cubes joined at one vertex (pinch point after subdivision); a cylinder whose stacked duplicate faces turn into a lobed mess when subdivided.
- p60-64: a UV sphere's top pole pinches the highlight on a glossy red ball. A quad sphere (round cube preset, or a subdivided cube spherified or cast to a sphere) has eight 3-edge corners. A subdivided cube is not a true sphere until it is cast or spherified.
- p69-71: a bent pipe bridged between two rings with 10 cuts and smoothness 0.8, compared with a curve built from a single vertex with a bevel, which gives a clean 90-degree bend.
- p74: LoopTools Circle turns a 4x4 quad patch inside a grid into a circle with radial spokes: the circle-in-a-quad-grid layout for holes and round caps.
- p75-77: Gstretch straightens a jagged edge but leaves uneven spacing; Space then redistributes the vertices evenly along the line, keeping its ends.
- p84-85: a triangle split into three quads by a loop drawn through it (green line on a cylinder end), and two triangles at a cube edge turned into quads by a diamond reroute.
- p102-103: a plain extrude next to a perpendicular face leaves internal faces, a hole and unconnected vertices; extrude manifold keeps the mesh closed.
- p105-106: poke faces, then dissolving the straight edges, gives a quad grid rotated 45 degrees.
- p107-111: an n-gon arc strip in a disc turned into quads three ways: triangulate then tris-to-quads, delete and bridge edge loops, or delete and grid fill.
- p112: the modelling checklist before export (scale, centre, transforms, normals, merge, manifold, UVs, seams, coverage, texel density, no overlap, named material).
- p115-116: Oreo ring counts of 90 outer sides, then 12 and 12, with edge reduction between rings and one radial wedge arrayed 12 times.
- p117-119: carved dragon head. Red circles around the eyes and nose come first, then the green contour loop with matched spokes so top and bottom edge counts align, then a yellow fill with even-sized polygons.
