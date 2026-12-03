# Intent-first assets for Forge: the asset brief, topology by intent, faces, hard surface and logical correction

This design is for the lead and the builders. It was written on 2026-12-02 against branch `claude/practical-mayer-4j450w` and **revised the same day after the critique**. Section 15 lists every critique point and what was done about it.

**How references are written here.**
- **P3.7** means PRINCIPLES.md section 3.7. **P14.10** is a decision row in its section 14.
- **[R1]-[R5]** are this round's research findings: R1 topology rules, R2 guided retopology, R3 intake, R4 faces, R5 correction.
- **[M§3.7]** is RESEARCH_MOBILE_OPEN_WORLD.md, **[FK§6]** is DESIGN_face_kit.md, **[FX§5]** is DESIGN_fix_tools.md, **[DP§3.2]** is DESIGN_detail_paint.md and **[UP U5]** is UNIVERSAL_PLAN.md.
- A number marked *(proposal)* is Forge's own. It starts as a warning and becomes a gate only after calibration (section 13).
- Each acceptance item says where it runs:
  - **[CI]**: synthetic bodies in background Blender, with the stand-in remesher (IA0).
  - **[CI-real]**: the director's Tripo files, with no Quad Remesher, run by the builders.
  - **[PC]**: needs Quad Remesher, Auto-Rig Pro, UVgami or Unity, so it runs on the director's PC in a batched run (section 9).

---

## 0. For the director (plain words)

- **Forge asks first.** Before any retopology, one short box asks what the model is: hero, story character, pedestrian, animal, vehicle, machine, moving prop, still prop or building piece. It also asks how close the camera gets and what the model must do (walk, talk, open a door).
- **Every answer is already filled in.** Forge fills each answer from what it measured. You confirm with one click or change it. The box has at most 9 rows. For the bull you would change about three of them.
- **Joints are dots on the model.** Forge shows joints and face points as dots. You drag a dot only when it is wrong. "No neck" is a valid answer.
- **What your answers decide:**
  - A face that talks gets closed rings round the eyes and mouth.
  - An ear that only turns gets no more quads than the body.
  - Every bend gets the rings it needs to stay smooth when bent.
  - Every bend gets the bones it needs to keep its thickness. Rings alone cannot do that, so Forge plans both.
- **The bull, fixed by the tools, not by hand:**
  - **Mirroring.** The tail is on the side you picked, so Forge mirrors from the other side and tells you so in one row. The tail is then joined back on. If the join would fold, the tail stays its own piece with its root sunk into the body.
  - **Ears.** Each ear is found as one part and turns at the root. It gets the body's quad size.
  - **Eyes and mouth.** The mouth line is cut first and the rings are built round the cut. The mouth corner then cannot step. Where the nostrils sit just above the lip, one ring goes round them.
  - **The face** is found from the eyes and mouth, never from a neck guess.
  - **Auto fix** either keeps a verified fix or tells you, one line per attempt, what stopped it. It may rebuild the whole mouth when you selected part of it, and it says so.
- **Every change is checked.** A refused change leaves the model exactly as it was and says why. You are only asked for decisions. You never do hand work.
- **What you will be asked to run.** Builders cannot run Quad Remesher, so about six times over the plan you run one command in the project folder and send back the result folder:
  ```
  git pull
  .venv\Scripts\forge.exe install-blender-addon
  .venv\Scripts\forge.exe pc-run pc1
  ```
  Blender opens by itself and needs no clicks.
- **Decisions only you can make:**
  - Confirm that your Quad Remesher licence allows commercial use.
  - Later, how the pedestrian base body is made: Forge builds it (the default), you buy one, or you hire someone once.
  - One phone test in Unity, before every talking character gets mouth shapes.
- **Order of work:**
  1. Mirroring that never refuses because of a tail (first; useful on its own).
  2. A test stand-in for Quad Remesher, so builders can test everything.
  3. The brief.
  4. Parts found as one piece each.
  5. Spending quads by motion.
  6. An honest checker.
  7. Your first PC run.
  8. The face found from its features.
  9. Eye and mouth rings.
  10. Auto fix that escalates.
  11. Joint dots.
  12. Joint rings.
  13. Bones and tests driven by the brief.
  14. The full face (teeth, tongue, lids).
  15. The Unity link.
  16. Props, buildings, vehicles and machines.
  17. Pedestrians.
- **How long.** The bull's whole path to a tested rig is about 13-14 weeks of build work at one job at a time. Everything here is about 31 weeks.

---

## 1. The bull: each failure, its cause in the code, and the fix

| What the director saw | Cause (measured in the code) | Fixed by |
|---|---|---|
| Not mirrored because the tail sits on the chosen side (95.png) | <ul><li>`retopo._lids_mirror_onto_skin` (retopo.py:179) refuses when the lid closing the tail's cut lies on the kept side.</li><li>Forge never tried the other side, although the code already handles it: tests/test_retopo_shape.py:953 shows the same tail mirrored from the right "mirrors as before".</li><li>At 30k the tail weld was then refused ("kept as its own piece", 96.webp).</li></ul> | IA2a: mirror from the side without a lid and say so; a weld ladder ending in a sunk-root shell (4.6). IA2b covers a body with lids on both halves |
| No rings round the eyes and mouth | <ul><li>Quad Remesher (QR) follows curvature: `_qr_part` sets `use_materials = False` and `use_normals = False` (retopo.py:662-663).</li><li>No remesher makes face rings on its own [R1, R2].</li><li>A ring stack on a closed (uncut) lip line cannot be all-quad: its corners get valence 2 (critique experiment `slit_ring.py`).</li></ul> | IA5: cut the opening first, attach its inside, then build the rings (5.3, P6.2.1). IA1 tells Step 4 the face tier |
| Ears far denser than needed | <ul><li>`density.detail_score` (curvature) × `REGION_W["head"] = 1.5` (density.py:341).</li><li>`rig_brief.PART_KINDS` gives ears the motion `bends`, so even a motion budget would skin them.</li><li>The appendage finder splits each ear in two ("left ear, second left ear", 95.png).</li></ul> | IA1 (ears default to `root`), IA-P (each ear one part), IA1b (stiff and root parts at the body's quad size, 4.2) |
| Stepped facets at the mouth corner | No edge lies on the lip line, and carve never sees most of the mouth because it is labelled body (next row) | IA5: the opening is cut along the traced lip line, so the rim *is* the lip line. IA4: the face label |
| Mouth labelled "body" | `joints.estimate` assumes a T-pose biped. On a neckless head it puts the neck at mouth height, and `density.region_labels` (density.py:344) cuts head from body there (BUILD_ORDER, "carried from 1.15.5") | IA4: the face region comes from the eye and mouth marks, with two witnesses (5.2) |
| Auto fix on a band refused everything (97.webp) | <ul><li>Rungs L0-L3 move points, but the real fault is missing topology.</li><li>Every candidate failed G6 ("faces got a worse shape", fixkit.py:2669).</li><li>Any topology rung would also fail G1 (nothing outside moves, fixkit.py:2742) and G6 (`JUMP = 2.0`, `LONG = 4.0`, fixkit.py:127-132), because a face stack is graded about 3× on purpose.</li></ul> | IA6: a separate topology gate set (T1-T6, 7.1); the patch grows to the feature's stack; one row per refused rung (7.3) |
| 30k triangles on the "Unreal" target | No intent | IA1: Unity tiers, hero 12-15k (3.7) |

The bull is an **upright cartoon animal in T-pose** (97.webp), not a four-legged animal. Its brief:
- role **hero** (the first test, close-up), body plan `upright_animal`, neck **none**, face **talks**;
- tail **swings** (4 bones, one-sided, left), ears **turn at the root**, horns **stiff**;
- must do: walk/run, idle, talk, emote.

---

## 2. Decisions in one place

| # | Decision | Evidence |
|---|---|---|
| D1 | The brief is Step 1, and Step 4 refuses to run without one. "Use defaults" creates one in one click; migrated files get one built from their own values | CLAUDE.md "ask first"; P1.1 (deform_kind before Step 4); R3 (every working auto-rigger asks first) |
| D2 | Quads follow motion, then shape. <ul><li>Fixed terms come from the brief: stiff and root-turning parts at the body's quad size, joint bands, chain rings and face stacks.</li><li>A shape term fills the rest of the budget.</li><li>The camera acts through the tier, ring sides, the face set, joint ring counts and LODs. It does not move quads within a budget (stated plainly in 4.2)</li></ul> | P3.3, P3.7, P8.6, P14.13; R1 (Roblox head 37% / torso 16% / limbs 12%) |
| D3 | **Method by type** (4.1): <ul><li>guided QR plus constructed face stacks plus a ring repair ladder for characters and animals;</li><li>a template wrap for pedestrians;</li><li>a head template that competes with stacks on human heads;</li><li>a sliver-free hard-surface branch for everything rigid</li></ul> | R1, R2; P12.9, P12.11, P6.5.1; M§3.4; the critique's `hs_slivers.py` |
| D4 | Face rings are **constructed after the opening is cut and its inside attached**, so rims are interior and corners have valence 4. Counts follow P14.10, rounded to multiples of 4 | P6.1.1, P6.2.1 (the books ring a block of faces, never a bare edge chain), P5.9, P14.10; the critique's `slit_ring.py` |
| D5 | One-sided parts **never block** a mirror: <ul><li>mirror from the side without a cut lid and say so (IA2a);</li><li>a per-region source only when both halves carry lids (IA2b, after U5 and U6);</li><li>a refused weld ends in a sunk-root shell, never in a broken skin</li></ul> | R1, R2, R3, R5 (mirror from the clean side); test_retopo_shape.py:953; 96.webp |
| D6 | The face region comes from **features** (eyes, mouth). Two witnesses are on by default, and disagreement becomes a confirm question | R4; CLAUDE.md; the critique (a containment gate alone is circular) |
| D7 | **Thickness is the skeleton's job; smoothness is the rings' job.** <ul><li>Under Unity's linear blending a joint keeps cos(A/2) of its thickness at any ring count (the critique's `lbs_rings.py`: 1-20 rings all give 0.707 / 0.574 / 0.259 at 90° / 110° / 150°; `motion_check._lbs_floor`, motion_check.py:1201).</li><li>Bones per joint come from cos(A/2k); rings per joint come from the bent outline (P8.1, P3.3).</li><li>Step 8 is the proof, judged against the floor of the chosen bone layout</li></ul> | R5; P8.1, P12.8 |
| D8 | Every check has three verdicts (pass / fail / cannot judge), a place, the brief line it protects and a principle id. <ul><li>Point-moving fixes pass G1-G7.</li><li>Topology-changing fixes pass T1-T6.</li><li>Only verified results are kept</li></ul> | R5 (validate and repair); fixkit G1/G6 were written for moving points |
| D9 | Project-level choices are asked once: crowd rig type, building grid, master skeleton, tier budgets. **The director is never asked about any game** | R3 |
| D10 | **Determinism up to the remesher's input**: brief, plan, density map, guides and proxy fingerprint are identical over runs. After QR, result classes are compared. Rungs that call QR are marked non-repeatable | UNIVERSAL_PLAN.md:1784 ("Quad Remesher's own output is not deterministic") |
| D11 | **No QR setting changes before the PC probe.** One guide encoding is chosen by one shared probe (X1 = detail-paint D6 = face-kit FK-X3) | DP§3.2; FK§5 "Edge guides" |
| D12 | **Builders test on a stand-in, the director runs QR.** IA0 adds a density- and guide-aware stand-in remesher for CI and a one-command PC batch runner. Every acceptance item is labelled | tests/fake_qr.py returns its input unchanged; QR needs a window with a 3D view (retopo.py:678-680) |
| D13 | Blender's Python stays numpy + bmesh. <ul><li>Heavy third-party maths (trimesh registration, CoACD, FLIP, learned voters) runs in Forge's own `.venv` as a subprocess, with npz files in between.</li><li>The heat-method geodesics and the weight least-squares use Forge's own numpy conjugate-gradient solver</li></ul> | The critique (no scipy in Blender's Python) |
| D14 | The pedestrian base is built by Forge from a CC0 base by default. Buying or hiring is the director's decision, taken only if Forge's base fails its gates | CLAUDE.md (no hand work); R2 |

---

## 3. The asset brief

### 3.1 What it is and where it lives

**Storage.**
- `brief.json` in the job folder is the source of truth.
- A copy with its hash sits on the asset's collection (`forge_brief`).
- Every high (each `tripo_node`; the real bull has five, 95.png) carries `forge_brief_hash`, so a step can tell which brief it read.

**What it replaces and extends.**
- It replaces the Step 1 box: `stages_ui.KINDS` (biped / quadruped / creature / prop / vehicle) is retired.
- It wires in `rig_brief.py` and `body_plans.py`. Today only `addon_trial.py` imports them; the add-on does not.
- The character section *is* the rig brief, and it keeps the rig brief's merge precedence (`RANKS`: you > step1 > job > strong measurement > tripo > ai > weak measurement > default).
- `body_plans.py` gives the body plans, markers and the 6-question cap (`MAX_QUESTIONS`).
- Role profiles are data, not code. `guides/profiles/roles/<role>.yaml` holds the tiers, ring sets, bone caps, thickness targets, LOD chain, face default and which checks run.

```json
{
  "version": 1, "made_with": {"high_fp": "...", "forge": "1.17.0"},
  "role": "hero", "tier": "hero", "camera": "close", "style": "cartoon",
  "size_m": 1.9, "size_to": "head_top", "front": "-Y",
  "symmetry": {"mode": "yes_except", "side": "left", "one_sided": ["tail"]},
  "body_plan": "upright_animal", "neck": "none",
  "face": "talks", "teeth": "auto", "eyes": "build",
  "hands": "mitten", "fingers": 0,
  "parts": [
    {"id": "tail",  "kind": "tail", "motion": "swings", "bones": 4, "one_sided": true},
    {"id": "ear_l", "kind": "ear",  "motion": "root"},
    {"id": "ear_r", "kind": "ear",  "motion": "root"},
    {"id": "horn_l","kind": "horn", "motion": "stiff"},
    {"id": "horn_r","kind": "horn", "motion": "stiff"}],
  "does": ["walk_run", "idle", "talk", "emote"],
  "markers": {"skull_base": {"at": [0, 0.02, 1.41], "source": "measured", "sure": 0.82, "confirmed": true}},
  "sources": {"role": "you", "body_plan": "tripo+measured", "face": "default"},
  "reads": {}
}
```

**Versioning.**
- Each step stores the brief version and the fields it read (`reads`).
- Changing an answer marks stale only the steps that depend on it (map in 3.6).
- Export refuses when a step used an older value of a field it depends on [R3].

**Migration** (the critique's point 26).
- A saved file migrates once, and its brief is written with **the values its approved steps were built with**: face `none`, the budget as built, and the side as built.
- The role comes from the old kind: biped → story character with body plan person; quadruped → animal; creature → animal with body plan custom; prop → still prop; vehicle → vehicle.
- Nothing turns stale until the director changes an answer. Approved steps stay approved [FK§2].

### 3.2 Layer A: four questions for every asset

| # | Panel row (≤ 44 characters) | Choices | Default | Pre-filled from |
|---|---|---|---|---|
| A1 | `What is it?` | hero · story character · pedestrian · animal · vehicle · machine · moving prop · still prop · building piece | from the evidence | <ul><li>Tripo rig-check: riggable, plus 7 rig types (0 credits per the docs example).</li><li>The part map (IA-P): ground-reaching tube twins mean legs; wheels by cylinder fit.</li><li>The Step 1 concept.</li></ul> When sources disagree, a red row asks (rig_brief `DISAGREE`) |
| A2 | `How close does the camera get?` | close-up · gameplay · street · far only | by role (3.7) | the role |
| A3 | `Same left and right?` | yes · yes, except ticked parts · no | yes when `symmetry.fit_plane` finds a plane | one-sided parts from `symmetry.islands` plus the part map, pre-ticked |
| A4 | `Size and front` | metres (and what it measures to), front arrow with turn buttons | class default: person 1.75 m, car 4.5 m long, door 2.1 m [M§3.3] | Step 2 height; feet or toe direction; Tripo P2 exports +X (turn it) |

Whether the asset moves is not asked: the role implies it. A still statue of a person is a still prop.

### 3.3 Layer B: per role, at most five rows, all pre-filled

**Hero, story character and pedestrian** (any body plan from `body_plans.ORDER`):

| Row | Choices | Default by role (hero / story / pedestrian) | Pre-fill |
|---|---|---|---|
| `Body` (the neck is shown in this row and answered on the marker screen, 3.4) | person · upright animal · four legs · bird · snake · many arms · other; neck: yes · no neck | measured | `body_plans` match() on part-map descriptors, plus Tripo rig-check; "no neck" when no narrowing is found |
| `Face` | none · jaw and blink · talks · cutscene | talks / talks / jaw and blink | a helmet, mask or no mouth found → none is offered |
| `Hands` | fingers · mitten · fist only | fingers / mitten / mitten | finger count from the part map |
| `Extra parts (n)`: one row that opens a list, one line per part | stiff · turns at the root · swings (N bones) · bends · follows cloth | the kind default (3.3a); ears `root` | the part map (IA-P) |
| `Must do` (ticks) | walk/run · crouch · sit/drive · climb · hold weapon · talk · emote · look round | hero: all; story: walk/run, sit, talk, look; pedestrian: walk/run, sit, cower, look | the role |

- **Pedestrian.** `Body` becomes `Body class: male · female · heavy` (the master-skeleton proportion class). Everything else is locked to the master skeleton [M§3.7].
- **Animal** (a creature that is not a talking character):
  - `Body`: four legs · two legs + wings · snake · fish · many legs, plus neck;
  - `Face`: none · jaw and blink (default jaw and blink);
  - `Extra parts`;
  - `Must do`: walk/run · idle · attack · eat · sit/lie · fly.
  - Hind legs default to the 3-bone leg (hock) for dogs, cats and hoofed animals [R3].

**Vehicle:**
- `Kind`: car · van/truck · motorbike · bicycle · boat · aircraft.
- `Wheels`: count and steer, pre-filled by the wheel finder.
- `Opens`: none · front doors · all doors · bonnet · boot. Default none for traffic; front doors when the player gets in.
- `Player gets in`: yes/no.
- `Damage`: none (mobile default) · detachable panels.

**Machine:**
- `Moving pieces (n)`: one row that opens a list, one line per piece the part map proposes. Each line gives turns · slides · hinge · telescopes, the range (default 90° for a hinge, a full turn for a rotor), the parent, and loops or plays once.
- `Soft parts`: none · hoses/cables.

**Moving prop:**
- `Bends or turns/slides`.
- `Hinge or anchor` (one dot).
- `Range and loop`.
- `Player touches it`.

**Still prop:**
- `Size on screen`: hand item · street furniture · landmark.
- `Collision`: none · box · hull.
- `Stands on`: ground · wall · table.
- `Used many times`.
- A pistol is a still prop of kind hand item with a grip socket. Ticking "slide and trigger move" makes it a moving prop.

**Building piece:**
- `Piece`: wall · corner · floor · roof · frame · trim · small building.
- `Joins on`.
- `Facade only · enterable`.
- `Kit texture`.
- The grid is a project setting.

**UX rules** [R3: NN/g wizard guidelines]:
- **At most 9 rows** (4 + 5). A list of parts or pieces is one row that opens.
- A fast path: `Same as last <role>`.
- Answers are saved after every click.
- Buttons are named after where they lead: `Check the joints`, `See the plan`.
- Every question has `not sure`, which means the default.
- A run with every default finishes with no prompt (the no-prompt test, IA1, [CI]).

### 3.3a The brief's words mapped onto the rig brief (critique point 13)

| Brief | `rig_brief` today | Change in IA1 |
|---|---|---|
| stiff | `stiff` | — |
| turns at the root | (none) | add `root` ("Turns at the root") to `MOTIONS`; `KIND_MOTION["ear"]` becomes `root` (from `bends`) |
| swings (N bones) | `swings` | — |
| bends | `bends` | kept for trunks, tentacles and floppy ears |
| follows cloth | (none) | `swings` plus a new `cloth: true` field |
| part of the head / not a part | `head` / `not_part` | — |
| face none / jaw and blink / talks / cutscene | `head_one` / `jaw` / `full` | jaw and blink → `jaw` + blink; talks → `full` + `shapes: mobile`; cutscene → `full` + `shapes: arkit52` |
| face default | `head_one`, sure 1.0 (rig_brief.py:90) | the role profile's default at rank `default`, so the role decides |
| export | `humanoid` for upright plans (lead's choice) | kept. Extra chains are driven as described in 5.5 |

### 3.4 Markers: joints and face points

Forge proposes and the director confirms [R3]. The screen reuses `body_plans.MARKERS`, `QUESTION_ORDER` and `CRITICAL`, and takes over the screen and click parts of WP9-WP10 [UP].

1. **Dots come from Forge's own geometry:**
   - part-map tubes and narrowings (IA-P);
   - `limb_guard.ground_clusters` (feet);
   - `sections.py` cross-sections (WP1);
   - face marks (5.2);
   - `joints.estimate` only as the T-pose fallback.
2. **Mirror is on by default.** Centre dots (skull base, pelvis, jaw hinge) are locked to the measured plane.
3. **Dots snap to the centre of the limb's cross-section**, so a 2D drag is enough. Knees and elbows sit 0.15 r toward the outside of the bend *(proposal)*.
4. **Plain names.** `No neck` (the head's split then comes from the skull-base dot and the face marks) and `No jaw (lips only)` are choices.
5. **Counts are numbers, not positions:** tail bones, fingers, legs.
6. **When to ask:**
   - A dot becomes a click question only if it is critical and sure < 0.7, with at most 6 questions (`MAX_QUESTIONS`).
   - An optional learned voter (X9) marks a dot `please check` when it disagrees by more than 10% of limb length.

**Face points:** mouth corners, mouth centre, eye centres, jaw hinge (sure ≤ 0.5, so it is shown) and chin. They come from face marks (5.2).

### 3.5 The preview: before any quad is spent

`See the plan` shows:
- the dots;
- the **triangle share per part** (planned now; after Step 4, planned against got);
- the **face stacks** drawn as curves on the model (5.3);
- the **joint bands** with their ring count and sides (4.3), and the **bones per joint** (k);
- a **bend preview**: a temporary bone-heat bind on a voxel-remeshed proxy of 80-100k triangles, with three poses per ticked animation, in 10 s or less. The bind took 2.4 s at 80k triangles and 15.4 s at 254k in the critique's `heat_bind.py`. The PC timing is checked in IA7.

A wrong dot is caught for the price of a preview [R3].

### 3.6 How each answer flows

| Answer | Budget | Topology (Step 4) | Rig (Step 8) | Face | LODs | Checks |
|---|---|---|---|---|---|---|
| Role | tier triangles, texture, materials (3.7) | rule profile (P1.1, P1.3) | family (Humanoid · Generic · rigid hierarchy · none); bone cap; thickness target | default face tier | chain (3.7) | cost card gates |
| Camera | tol (4.2); texel density (P11.3) | ring sides (P7.4); joint ring angle θ (4.3) | — | ring set tier (P14.10) | switch heights from the 10-pixel rule [R1] | silhouette ≤ 1 px (P3.3); triangles ≥ 10 px |
| Same left and right | — | mirror side and weld (4.6) | mirrored dots | mirrored stacks, each rim on its own side | — | twins (4.6) |
| Size and front | texel density | — | export scale, root | — | distances | Unity Gate height ±2%, +Z forward |
| Body plan and neck | joint list | joint bands (4.3) | Auto-Rig Pro (ARP) limb options (`rig_brief.plan`) | face search region | — | one ring check per joint |
| Face | stack room (fixed) | stacks per P14.10 (5.3) | jaw, lids, eye bones | kit (5.4) | rings collapse at LOD1 (P14.11) | ring walk; open, close, blink |
| Hands | hand share | finger bands (P7.5) | finger bones | — | finger bones dropped at LOD1 [M§3.9] | knuckle rings |
| Part motion | stiff/root: body quad size with the cage and round caps (4.2); swings: chain rings | root ring 8-12 (P14.13), ≥ 2 loops (P8.6); chain rings (P8.1) | chain bones or stiff; springs for chains on a Humanoid (5.5) | — | chain bones dropped at LOD2 | density ratio; ring count; curl test |
| Must do | ranges → rings n_j and bones k_j (4.3) | ring count from the bent outline | helper and twist bones from cos(A/2k) | talk adds mouth shapes | — | one Step 8 pose per tick at range +10% |
| Opens / moves (hard surface) | — | cut at pivot, caps (P4.10) | hinge empties, rigid hierarchy | — | doors merge at LOD2 [M§3.9] | sweep with no crossings |

| Field changed | Steps marked stale |
|---|---|
| `role`, `camera` | 4 to 9 |
| `symmetry` | 4 to 9 |
| `face` | 4 (stacks), 4b, 5 to 9 |
| `does`, `markers` | 4 (bands) and 8 |
| `size_m` | 3 (scale) onward |
| `parts[].motion` | 4 (budget) and 8 |

### 3.7 Unity mobile tiers (the role profiles)

| Role | Camera | Triangles at LOD0 | LOD chain | Texture | Materials | Bones LOD0 / LOD1+ (helpers included) | Thickness target t | Influences | Face | Avatar |
|---|---|---|---|---|---|---|---|---|---|---|
| Hero | close-up | 12-15k | 1 / 0.4 / 0.15 | 2K (mask 1K) | 1-2 | ≤ 60 / ≤ 45 | 0.80 | 4 | talks | Humanoid for person and upright plans, with springs for extra chains (5.5); Generic otherwise |
| Story character | gameplay | 7-8k | 1 / 0.4 / 0.15 | 1K | 1 | ≤ 45 / ≤ 30 | 0.75 | 4 | talks | same as hero |
| Pedestrian | street | 3-5k (crowd 600-1,000) | 1 / 0.5 / 0.2 | 1K or 512 | 1 | ≤ 35 / ≤ 25 | none (the skinning floor is accepted) | 4, then 2 | jaw + blink, LOD0 only | project setting |
| Animal | gameplay | 3-5k (8k close) | 1 / 0.4 / 0.15 | 1K | 1 | ≤ 45 / ≤ 30 | 0.70 | 4 | jaw + blink | Generic |
| Vehicle | gameplay | drivable 12k, traffic 4k, last LOD 150-300 | 4 + cull | 1K / 512 | 2-3 | 0 (rigid hierarchy) | — | — | none | — |
| Machine | gameplay | 1-4k | 2-3 + cull | 512-1K | 1 | ≤ 10 rigid | — | 1 | none | Generic, no root motion |
| Moving prop | street | 200-2,000 | 2 + cull | shared atlas | 1 | ≤ 5 | — | 1 (chains 2) | none | Generic, no root motion |
| Still prop | street | 200-2,000 (hand item 1-3k) | 2 + cull; none under 300 | atlas, 256-512 px/m | 1 | 0 | — | — | none | — |
| Building piece | street | 100-1,500 (landmark 5-15k) | 4 + cull, or HLOD | trim sheet + tiling, 128-256 px/m | 1-3, shared | 0 | — | — | none | — |

- **Sources:** ARCHITECTURE.md, the PRINCIPLES tiers table, M§2, M§3.7, M§3.9 and M§3.10. VRChat mobile (Good 10k, 1 skinned mesh) and Roblox (10,742 triangles) are reference points on the cost card [R1].
- **Thickness targets** are proposals, calibrated in X8.
- **Changes to `guides/profiles`:**
  - add `ped_street` and `ped_crowd`;
  - change the vehicle mobile row from 20k / 8k / 3k to 12k / 4k / 2k [M§3.10];
  - keep hero / standard / background as aliases.

### 3.8 The Step 1 box for the bull (9 answer rows, each ≤ 44 characters)

```
Step 1 · Brief
What is it?      Hero
Camera           Close-up
Body             Upright animal, no neck
Face             Talks (jaw, lids, mouth)
Hands            Mitten
Extra parts (5)  Tail, ears, horns  >
Must do          Walk, idle, talk, emote
Same both sides  Yes, except the tail
Size             1.9 m tall, front checked
[Check the joints]   [See the plan]
```
`Extra parts` opens:
```
  Tail (left side)   Swings, 4 bones
  Ears (2)           Turn at the root
  Horns (2)          Stiff
```

---

## 4. Topology by intent

### 4.1 Method per asset type, and why

| Type | Method | Evidence and principle |
|---|---|---|
| Hero and story character, human | <ul><li>**Body:** guided QR (density from 4.2; guides in the encoding PC-1 picks: joint ring planes, part roots, the mirror line, the stack hole borders, the mask, the laugh line), then the checker and the ring repair ladder (4.4).</li><li>**Head:** ring stacks (5.3) compete with a wrapped head template. The better score wins.</li></ul> | <ul><li>Clothes and hair vary too much for a body template on cast characters.</li><li>Templates are studio practice [R2, R4]; P12.9, P12.11.</li><li>P6.5.1 says "run QR with `use_materials` ... or use the template"; the encoding is settled by the probe (D11).</li></ul> |
| Pedestrian | Template wrap onto class bases (4.5); falls back to guided QR when the wrap fails its gates | P12.9 ("the key open-world rule"); M§3.4, M§3.5, M§3.7; R2 |
| Animal and creature (bull, dog, dragon, troll, mutant) | Guided QR, ring stacks for the face, ring repair. A whole-body template per body plan only when one exists | No CC0 quadruped base of comparable quality [R2]; P6.7 is met for the face by the parametric stack |
| Vehicle, machine, moving prop | Hard-surface branch (section 6): cut moving parts at pivots, kit wheels, the sliver-free region rebuild, weighted normals; Tripo P2 passed through when it is already within budget and passes the sliver gate | P9.1-P9.5, P14.16; M§3.4 |
| Still prop, building piece | Region rebuild or pass-through; buildings snap to the grid and take trim UVs | P1.1, P9.3, P11.3 |

QuadGuide (explicit loops; one month old, scripting unknown) and QuadWild with a Forge direction field stay **experiments** (X4, X5).

### 4.2 Budget split: motion first, then shape

**Per-vertex target edge** e(x) for a vertex x of the dense source, in part p:

| Where | Target edge | Principle |
|---|---|---|
| Joint band (4.3) | e = c_j = 2π r_j / m_j: square quads with m_j sides | P7.4, P14.2, P3.2 |
| Chain (tail, trunk, ponytail) | chain ring spacing c (4.3), along its whole length | P8.1 |
| Face stack disc | not set by QR: Forge deletes QR's faces there (5.3). QR gets the stack's outer-ring edge, so the hole border matches the stack | P3.1 |
| Stiff or root-turning part | **e = min( max(e_shape, e_floor), e_cage, e_round )** | P3.7, P8.2, P8.6 |
| Everything else (bending skin outside bands) | e_shape | P3.3, P3.9 |

**The terms:**
- **Shape term** (P3.3, P3.9; called "shape", not "silhouette"):
  - `e_shape = sqrt(8 R⁺ tol) × v(x)`.
  - R⁺ = 1 / max(largest convex principal curvature, 0), smoothed at the part's thickness. Concave valleys never reach the outline, so they take the part's mean. Their detail goes to the bake, except feature creases that face stacks or carve own.
  - `tol = max(1 px at d_cam, 0.0012 × model size)`. One pixel at distance d is 1.07e-3 × d (60° field of view, 1080 px high, *proposal*).
  - `d_cam` = 0.8 m close-up, 3 m gameplay, 10 m street, 30 m far *(proposal)*.
  - v(x) = 2 − o(x), where o(x) is the share of the 8 P3.3 views in which x lies within 2 le of the outline. Outline points keep the chord rule; points that never reach the outline get up to 2× longer edges *(proposal, X6)*.
- **Floor** (P3.7: "density follows deformation"): `e_floor` = the body's mean edge. A stiff or root-turning part is never denser than the body by default.
- **Cage cap:** `e_cage = sqrt(4 r_c × margin)`. This is today's `steps._rigid_factors` rule (steps.py:227): a face's sag e²/(8 r_c) stays under half the bake cage's margin, or bake rays start inside the original (dark stains at horn roots). It now covers every stiff and root part, not only horns.
- **Round sides:** `e_round = 2π r / m_round`. m_round is the even number of sides the outline needs at tol, `π / acos(1 − tol / r)`, clamped to:
  - [4, 6] for story, street and animal (P8.2: "4-6 sides");
  - [4, 8] for heroes (a departure, section 14).

  `retopo.ROUND_EDGES = 8` becomes this tier value.
- **Precedence.** e_cage and e_round are hard limits (never coarser). e_floor is the default (never finer unless a cap forces it). e_shape can only make a stiff part coarser than the floor.
- **Root rings:** an even 8-12 ring at every cut root (P14.13), and ≥ 2 loops above it for parts that turn (P8.6).

**Scaling to the budget.**
1. `Q = Σ area / e(x)²` over the source triangles of **all** highs of the asset.
2. Fixed terms (bands, chains, stacks, caps, root rings) are never scaled.
3. A global factor k scales e_shape and e_floor until Q equals the budget quads minus the face-kit room [FK§11]. Three fixed-point passes settle e_floor, because the body's mean depends on k.
4. If the fixed terms alone exceed the budget, one decision row appears: `Asked motion needs 1,200 more triangles` with `Raise to 16.2k` or `Drop "deep crouch"`.
5. **Per object:** each object's budget is Σ Q over its own vertices. This replaces `retopo._part_budgets` (retopo.py:130, an area split across the `tripo_node` objects).

**What the camera does, plainly.**
- The camera answer acts through the tier (the budget), ring sides, the joint ring angle, the face ring set and LOD switch heights.
- Within a fixed budget it does not move quads between shape regions: tol is one number, and k rescales it.
- The silhouette check at d_cam (P3.3) is a verification gate. A failure raises the budget row.

**Into Quad Remesher.**
- QR density = `e_mean / e(x)`, clamped to QR's documented 0.25-4 [R2]. Grading is ≤ 2× per ring through `density._smooth` (P3.1; P14.3: area ratio ≤ 2.0 for 95%, ≤ 4 maximum in deforming zones).
- **Today's QR settings stay** until PC-1 (D11): `adaptive_size` 75 and `adapt_quad_count` off when a map is painted (retopo.py:656-661). Every call goes through `retopo._qr_settings` [DP D0].
- The director's paint multiplies on top. When detail-paint D2 lands, `make_field` composes them.

**Share bands** (guard rails; a warning when outside ±5 points; *proposals* from Roblox [R1] and P6.4.1):

| Part | Hero, talks, fingers | Story, talks, mitten | Pedestrian | Upright cartoon animal hero (bull) |
|---|---|---|---|---|
| Head, all of it | 30-37% | 28-35% | 20-25% | 30-37% |
| of which face stacks | 10-13% | 6-9% | 4-6% | 10-13% |
| of which ears (both) | ≤ 4% (≤ 12% of the head, P6.4.1) | ≤ 3% | ≤ 2% | ≤ 4% |
| Hands | 12-16% (5-6% mitten) | 5-6% | 4-6% | 5-8% |
| Torso | 15-18% | 16-20% | 18-22% | 15-18% |
| Arms | 10-12% | 10-12% | 10-12% | 10-12% |
| Legs and feet | 18-22% | 18-22% | 20-25% | 15-20% |
| Tail (chain) | — | — | — | 3-6% |
| Hair | 5-10% | 5-8% | 4-8% | — |

- Step 4 shows this table before the run (planned) and after it (got). It replaces today's `region_tris` row ("head 37%, bod…ms 16%…", 95.png).
- **Departure from P3.7** ("face and hands ≥ 3× torso"): mitten hands get ≥ 1.5×.

### 4.3 Joints: rings for smoothness, bones for thickness

**Two facts decide the design.**
1. **Rings do not keep thickness.** Under Unity's linear skinning, every ring in a joint band blends the same two bones. The joint keeps cos(A/2) of its thickness whatever the ring count. The critique's experiment measured 0.707, 0.574 and 0.259 at 90°, 110° and 150° for 1 to 20 rings, and `motion_check._lbs_floor` already marks cos(turn/2) as the method's own loss. Thickness is the skeleton's job.
2. **Rings decide how smoothly the bent outline turns**, and they give the weight ramp vertices to act on (P8.1: "judged in the bent pose").

**Bones per joint, from the range.**
- A_j is the largest bend any ticked animation needs, +10%: walk/run gives a knee of 110° → 121°; crouch 150° → 165°; sit/drive gives a hip of 100° → 110°; climb gives a shoulder of 170° → 187°, capped at 180°. T_j is the asked twist.
- `k_j = ceil( A_j / (2 acos(t_tier)) )` segments share the bend, so k − 1 fan or helper bones each turn A/k. The joint then keeps cos(A/(2k)).
- Twist uses the same rule: `k_t = ceil( T_j / (2 acos(t_tier)) )` twist segments.
- t_tier is in 3.7 (hero 0.80, so 2 acos(0.80) = 73.7°).
- Bones are added in order of the worst predicted loss, up to the tier's bone cap.
- When the cap binds:
  - heroes may get corrective shapes (≤ 4 *(proposal)*, cost checked in X7);
  - otherwise a decision row: `Left knee keeps 49% at run: add a bone?`.
- **Examples:**

  | Joint | Bend | k | Kept thickness |
  |---|---|---|---|
  | Hero knee, walk/run | 121° | 2 (one fan bone) | cos(30.3°) = 0.86 |
  | Hero knee, crouch | 165° | 3 | 0.89 |
  | Hero forearm twist | 90° | 2 (one twist bone) | 0.92 |
  | Pedestrian knee, walk/run | 121° | 1 | 0.49, the floor, accepted at street distance |

- **Unity:**
  - Under a Generic avatar, helper bones are baked into every clip.
  - Under Humanoid, retargeted clips do not carry non-human bones [R3, R4]. One small Forge runtime component drives each helper as a share of its joint's rotation, read from the manifest (`helpers`, section 8).
  - Twist and fan options go to ARP through WP6 (`arp_limb_options`).
  - Helper and twist bones drop at LOD1.

**Rings per joint, from the bent outline.**
- With the joint's weight ramp spread over its band, the outline turns by about φ = A_j / (n_j − 1) from ring to ring. Step 8 measures φ on the posed mesh.
- The allowed angle:
  ```
  θ_j = max( 2 acos(1 − tol_pose / r_j),  360° / m_j )
  ```
  - The first term keeps the bent outer arc within tol_pose (P3.3 applied in the bent pose, P8.1's measure).
  - The second says the bend need not be smoother along the limb than the limb is round.
  - tol_pose = 2 px at d_joint, with d_joint = max(d_cam, 3 m) for body joints (a close-up frames the head, not the knees) *(proposal, X8)*.
- `n_j = clamp( 1 + ceil(A_j / θ_j),  n_min,  n_max )`:
  - n_min = 3 at hinges and ball joints (P7.1);
  - n_min = 2 at story and street wrists and ankles (P7.6);
  - n_max = 6 hero, 5 story, 4 street and animal *(proposal)*. When n_max binds, a warning row gives the outline error.
- **Chains** keep P8.1's angles (≤ 20° hero, ≤ 30° otherwise, ring to ring when bent) and rings ≥ bones + 1.
- **Examples:**

  | Joint | tol_pose / r | θ | n |
  |---|---|---|---|
  | Bull hero knee (r ≈ 0.12 m, m = 12, 121°) | 6.4 mm / 0.12 m | 37.6° | 5 |
  | Human story knee (r ≈ 0.06 m, m = 8) | 6.4 mm / 0.06 m | 53° | 4 |
  | Pedestrian knee (10 m, m = 6) | 21 mm / 0.06 m | 100° | 3 |

**Band layout** (this settles the conflict between P7.1, P7.4 and P14.2):
- Rings are spaced at **c_j = 2π r_j / m_j**, the around-edge of the limb's m_j sides. Band quads are square, so the joint aspect is ≤ 1.3 by construction (P14.2).
- m_j = even(2π r_j / e_body), clamped to P7.4 (hero 8-12, story 8, pedestrian 6-8). It stays constant along the limb (P7.4: constant ring counts), so shafts need no reduction poles at band borders (P4.2).
- The band length is L_j = (n_j − 1) c_j, centred on the joint.
- **Departure from P7.1's window** ("within 0.5 radius: ≥ 3 loops"):
  - Three rings within ±0.5 r means a spacing of 0.5 r. With 8 sides that gives aspect 1.57, and with 6 sides 2.1, against P14.2's 1.3, so the three rules cannot all hold.
  - Forge keeps P7.4 and P14.2 and counts P7.1's rings within the planned band (at least ±0.5 r).
  - Three rings at 8 sides span ±0.79 r; at 6 sides ±1.05 r. Research R1 also counts within ±1 radius.
- Bands that would overlap (short, thick limbs such as the bull's legs) merge into one evenly ringed zone at the finer spacing.
- **Delivery:** inside a band QR gets e = c_j, which asks for square quads of the right size. One scalar density per vertex is enough here. QR cannot place a ring on a chosen plane, so the ring centre plane is a guide (4.4), and the checker and repair ladder put the rings there.
- **Ring geometry:**
  - closed, perpendicular to the bone within 20° at hinges and 45° on the crease at hips and shoulders (P14.8);
  - the same vertex count as their neighbours (no spiral);
  - the inside/outside spacing fan (0.7× / 1.3×) is a proposal, verified by Step 8 [R1].
- **Weights:** the joint's weight ramp must span its band: ≥ 80% of the vertices with weights 0.1-0.9 lie inside it *(proposal)*. Rings without a ramp are wasted.

| Joint kind | n_min hero / story / street | Layout | Principle |
|---|---|---|---|
| Hinge (elbow, knee, stifle, hock, carpus) | 3 / 3 / 3 | Rings bunched; the elbow is a V to the tip with its pole off the bend; the kneecap is an oval | P7.1, P7.3, P8.3 |
| Ball (shoulder, hip) | 3 / 3 / 3 | Rings follow the crease, tilt ≤ 45°. Shoulder: rings over the deltoid, the pole pair on the front chest inside the armpit. Hip: the top ring on the groin crease, inner thighs meet in a U | P7.3, P14.8 |
| Neck | 3 / 3 / 2, 12-16 points | The jaw loop runs chin, ear, skull base | P7.2 |
| Wrist, ankle | 3 / 2 / 2 | Wrist 8-12 columns | P7.5, P7.6 |
| Finger knuckle | 3, 6 sides (8 close-up) / 2 / 0 | Knuckle pairs; the thumb base pole sits in the palm | P7.5 |
| Spine | 1 per spine bone + 1 | Rings across the trunk | R1, P7.4 |
| Chain | ≥ bones + 1; ≤ 20° / 30° when bent | Ring sides constant or reduced by clean units toward the tip (P3.5); a tip fan only under 0.5 le (P14.1) | P8.1, P8.2 |
| Ear turning at the root | even 8-12 root, ≥ 2 loops | The root ring is the weld ring | P8.6, P14.13 |

- **Poles** (P4.1, P4.2, P4.3, P14.12):
  - no pole with 6 or more edges on smooth skin;
  - no pole inside a band or within one face row of a band ring, rim or lip line;
  - pole energy falls with every fix;
  - reductions ≥ 3 apart; other poles ≥ 2 apart.
- **Triangles:**
  - quads ≥ 0.95 in deforming zones (P2.9);
  - joint triangles 0 on heroes, ≤ 2% on pedestrians (P14.5);
  - leftover triangles are paired (P2.16) or chased onto still flats (P2.17).

### 4.4 Guided remesh: guides, verification and the repair ladder

1. **Guides.** These curves are cut exactly into the proxy QR receives (the source triangles are cut along each curve first):
   - joint ring centre planes (cross-sections of the source);
   - part-root rings;
   - the mirror line (P4.8);
   - each stack's hole border;
   - the mask (P6.1.2), the laugh line (P6.2.3) and the jaw line (P7.2).

   **The encoding is not chosen here.** PC-1 runs the shared probe (X1 = DP D6 = FK-X3) and compares:
   - (a) no guides;
   - (b) `sharp_edge` plus `use_normals` on the proxy (the detail-paint primary encoding; `custom_normal` removed first, [DP§3.2]);
   - (c) material regions. A closed curve splits the surface into two regions, so it needs no strip. Open lines (the mouth line, a partial laugh line) need a strip, whose second border is an unwanted loop [DP§3.2].

   Forge adopts the encoding the evidence picks and changes no QR setting before then.
2. **Density** comes from 4.2.
3. **Verify** with the checker (IA3):
   - a guide is met when ≥ 95% of samples along it lie within 0.25 le of a closed edge chain;
   - a band is met when it holds n_j closed rings.
4. **Repair ladder, least invasive first** (P2.14). Each rung is a transaction under the topology gates T1-T6 (7.1):
   - **J1 slide:** slide the nearest loop onto the plane; no new geometry (P5.10).
   - **J2 bisect:** on a tube only (one closed cross-section, P7.4), cut a ring with `bmesh.ops.bisect_plane`, then join, rotate and dissolve back to quads (P2.15, P2.16).
   - **J3 subdivide:** `bmesh.ops.subdivide_edgering` between two neighbouring rings.
   - **J4 re-run the part** with band density ×1.4. This calls QR, so it is not repeatable; both fingerprints are logged.
   - **J5 re-run with more budget**, taken from stiff parts.
   - When every rung refuses: one row per rung (7.3).
5. **Face stacks are protected.** The face stage (5.3) runs after every joint repair and part re-run. If a re-run is asked for later, the face stage runs again: stacks are rebuilt deterministically from the marks, and the row says so.
6. **If PC-1 coverage on joints is below 80%,** J2 and J3 carry the loops and the QuadGuide probe (X4) runs.

### 4.5 Template wrapping (pedestrians)

**Class bases.**
- There is one topology per proportion class (male, female, heavy). It is built to P6.5.1 and P7 at 3-5k LOD0 and carries:
  - the master-skeleton weights;
  - the street ring set (P14.10);
  - fixed-slot UVs [M§3.5].
- Each topology has shape-key starts for clothing silhouettes: **fitted** (t-shirt, jeans) and **loose top** (hoodie, jacket). P12.9 asks for shape-only changes, so UVs, mouth shapes, weights and LODs stay shared across silhouettes.
- **Long garments** (coat, skirt, dress) change the leg topology. They are refused to guided QR until a "long" variant exists.
- Hair is a separate shell (P10.1) or baked; ponytails are chains.

**Who makes the base** (D14, a director decision):
1. **Forge builds it (default).** It runs the MPFB/MakeHuman or Blender Studio CC0 base through its own guided QR, ring stacks and joint bands at pedestrian tier, then freezes the result as the template. No hand work.
2. Buy a licensed game-ready base.
3. Hire a modeller once.

(2) and (3) are offered only if (1) fails its gates.

**Fit.**
1. Rigid alignment from the markers.
2. Non-rigid ICP with landmark pairs (trimesh `nricp_amberg`, in Forge's `.venv` as a subprocess, D13; licence checked in IA14a). The pairs come from the confirmed markers and face marks.
3. `density.conform`.
4. The fit gate, measured after the conform:
   - p95 distance ≤ 0.5% of height;
   - flips 0, self-crossings 0;
   - quad stretch against the template < 2 on 99% of faces;
   - landmark residual < 1 le;
   - fit loss ≤ 0.008.

**Refusal.** A different body plan or a long garment falls back to guided QR plus stacks. The row names the gate and the value.

**City scale** [M§3.4, §3.5, §3.6, §3.10]:
- the outfit splitter, phase 1: a fixed-count neck ring for head swaps;
- the fixed-slot pedestrian atlas;
- tint-mask bake;
- batch line-up review sheets, 20-50 pedestrians per batch at 5, 20 and 50 m.

All of these are in IA14b.

**Head template for cast humans.** It is wrapped the same way and competes with ring stacks on the same checks (P12.11). Both scores are logged; within 5%, the director picks from two renders.

### 4.6 Symmetry: mirror from the clean side, weld or sink, verify

**IA2a: side choice** (S, on today's code):
1. After the existing cuts (split and plug, under `rings.verdict`), run `retopo._lids_mirror_onto_skin` for both sides.
2. If the chosen side would copy a lid and the other would not, mirror from the other side. Row: `Mirrored from right: tail cut is on left`. The director's side is a preference.
3. `Best` picks a lid-free side first, then the side with fewer significant unmatched islands (`symmetry.islands`).
4. The fit to the original (`density.conform`, retopo.py:919 "restores one-sided details") brings back one-sided detail on the dropped side, and its share is reported (today's "3.9% one-sided detail", 95.png).
5. If both sides would copy a lid (cuts on both halves that do not mirror onto each other), the result is today's "not mirrored", with numbers per side and the hash unchanged, until IA2b.

**Weld outcomes after the mirror**, each a transaction with the existing weld validation and rollback. The real bull's weld was refused at 30k: "at this triangle count the joint would cut across the fold at its root" (96.webp).
- **W1:** weld at the planned root ring.
- **W2:** re-cut the root one body ring further out and weld with the row-join rule (P3.6).
- **W3: sunk-root shell.** The part stays its own closed shell inside the same mesh and material (no extra draw call; P10.1):
  - its root ring sits ≥ 1 body ring inside the skin, as it already does on the bull;
  - the sunk zone's weights are transferred from the body, so it moves with the pelvis;
  - Step 8's swing test must show no visible opening: rays from 8 views at every swing pose see no gap.

  Row: `Tail: own piece, root sunk 1 ring in body`.
- **W4:** none pass. The part is not joined, and a decision row appears: `Raise triangles to N to join as one skin`.

**IA2b: per-region source** (after U5 keep-around and U6 ledger; only for lids on both halves):
- Everything comes from the chosen half, except each plug or protected patch (+2 rings), which takes its skin from the opposite half.
- Each root ring is re-cut where the original projects, then welded by W1-W4.

**Twins, measured so the gates agree** (the critique's point 6):
- **Topological twins:** the mirror map is a graph automorphism of the low outside listed parts, weld rings and one ring around them. Every vertex has a twin of the same valence, and every edge maps to an edge. Gate 100% (P4.8).
- **Positional twins:** measured on the mirrored remesh **before** the fit: 99% within 1e-3 le (P4.8, P14.18).
- **Restored detail:** after the fit, the share of vertices moved more than 1e-3 le and the largest move are reported as their own number, never as a twin failure.
- **The plane:** valence ≠ 4 on the plane = 0 (P4.8).

**Asymmetric designs** (the mutant): A3 = no. Joints are confirmed per side with the marker mirror off, and every eye gets its own stack and mask.

### 4.7 LODs by intent

- **Face rings.** Pedestrian LOD1 and the crowd collapse face rings first, keeping the nose, mouth and jaw lines (P14.11). Face bones and shapes are dropped [M§3.9].
- **Joint rings.**
  - Departure from P7.1: LOD1 keeps 2 rings and LOD2 keeps 1 (the pivot ring). At the switch distance a bend is under about 10 px across.
  - Finger, twist and helper bones drop at LOD1; influences go to 2 on pedestrians.
- **Hero LOD0** may be the cage subdivided once (4:1, offline; P12.10, P14.17).
- **Kit objects** are made at their own counts per LOD [FK§11]. Hard-surface LODs follow 6.2.

---

## 5. Faces

### 5.1 Face tiers, and the default by type

| Tier | Rig | Topology (P14.10) | Defaults |
|---|---|---|---|
| none | head moves as one | rings collapsed; nose, mouth and jaw lines kept (P14.11) | vehicle, machine, prop, building; helmet or mask |
| jaw and blink | `Jaw`, `LidUpper.L/R`, `LidLower.L/R` (or one blink shape), `Eye.L/R`. Pedestrians: LOD0 only | street set; mouth cut with a dark bag | pedestrian, animal |
| talks (the mobile face) | jaw + lids + eyes + **6 mouth shapes** `mouth_A`..`mouth_F` (+ `mouth_G` for F/V) + `blink_L`, `blink_R` | story set, or hero set when the camera is close-up | story character; hero |
| cutscene | adds the 52 ARKit shapes (FaceKeys trial, later) | hero set | asked per hero only |

- **Unity Humanoid** keeps only jaw and eye face bones. Lids and mouth are authored with ARP bones, then **baked to shape keys**. Generic rigs may keep lid bones [R4].
- **Live shapes:** no more than 3 at once (the mouth pair plus blink) [R4].
- **Lip sync** is baked offline: ElevenLabs with timestamps, then Rhubarb on the WAV with the script, then a cue track per line [R4].
- **Beaks:** jaw only [FK§6.7, P6.7].

### 5.2 Finding the face from its features, with two witnesses

**Witness 1, the face marks** [FK§4]. `face_marks.find` runs **before Step 4**, inside `plan_parts`, on the head part (the part-map head blob, or the region above the confirmed skull-base dot). It uses:
- the valley-line mouth score;
- the sphere fit (points and normals) for the eye caps;
- the corners, the mouth depth L_U and a hinge guess.

**Witness 2, geometric and on by default** (it shares no measurement with witness 1):
- **mirror:** the mouth line maps onto itself across the measured plane within 10% of W, and the eyes are a mirror pair within 10% of their distance. Skipped when A3 = no;
- **layout:** the eyes are above the mouth along the head's up axis, both lie in the facing half, and the chin is below the mouth;
- **part map:** the head blob contains all of them.

**Witness 3, rendered views (optional, a switch):**
- Render front and three-quarter views, run landmark or segmentation models (in `.venv`, D13) and ray-cast back.
- Human-landmark evidence is dropped for non-human heads [R4: OmniFaceRig recipe].
- It is the default witness for asymmetric heads, where the mirror test cannot run.

**Disagreement.** Witnesses that differ by more than 10% of head width give one confirm question: `Is this the mouth?` with Yes, or Show me (one click on the mouth). This is a decision, not hand work.

**The face label.**
- The label is the union of each stack disc (the eye aperture out to 1.8 r; the mouth line out to 0.6 W beyond the corners) and their hull on the surface.
- `density.region_labels` gains `face`; carve, Follow crease and Find problems read it.
- **Gates:**
  - **correctness:** on fixtures with known truth (IA4), the mark error is within limits, and a decoy (deep nostril valleys above the lip, as on the bull) is rejected;
  - **containment:** 100% of the mouth line and both apertures lie inside `face`. The label is built from the marks, so containment checks the labelling, not the marks.
- **Neckless heads:** the head/body split is the skull-base dot plus the face hull, never a height cut.

### 5.3 Openings and ring stacks: cut first, then rings

**Counts** (P14.10; all multiples of 4, P5.9 and P6.5.1; minimums):

| Tier | Eye rim N | Eye rings | Mask | Mouth rim N | Mouth rings | Laugh line | Nostrils | Inside | Triangles (estimate) |
|---|---|---|---|---|---|---|---|---|---|
| Hero | 16 | 3 + lid thickness ring | yes | 24 | 5 | yes | rings (P6.3.2) | bag | about 560 |
| Story | 12 | 3 | yes | 16 | 4 | yes | shape only | bag | about 340 |
| Street (pedestrian, animal) | 12 | 2 | yes | 12 | 2 | yes | shape only | dark bag | about 200 |
| LOD1 and crowd | collapsed | | | | | | | | 0 |

- On long muzzles, `N_mouth = 4 ceil(L_line / (4 e_face))`; P14.10 gives the minimum.
- Side-set eyes get a mask each (P6.1.2, P6.7).

**Construction** (on the low, after QR and the joint repairs; one transaction per feature under T1-T6):
1. **Hole.**
   - The hole is the union of whole QR quads whose centres lie in the stack's planned disc, grown by whole faces until its border is one simple loop with no triangle on it.
   - Every quad adds an even number of border edges, so the border count M is even. N is a multiple of 4, so N − M is always even.
   - The stitch is therefore P3.6's inset and bridge; the face needs no parity vertex. `density.cut_between` is not used here, because it leaves n-gons (density.py:964).
2. **Cut the opening before any ring** (P6.1.1, P6.2.1: the books ring a block of faces, never a bare edge chain).
   - **Mouth:** FK3's slit cut along the traced lip line (Follow crease, FX3). The upper and lower rims become two boundary chains that share the two corner vertices; each gets N/2 edges (P6.5.4).
   - **Eye:** the aperture curve from the sphere fit [FK§4.4]. The rim gets N vertices, two of them at the canthi, with corner exits along the eye axis (P6.1.1).
3. **Attach the inside, so every rim vertex is interior.**
   - **Mouth:** the inner lip ring (the wet line rolled in, P6.2.1), then a short dark bag: 2 rings and a cap whose poles sit at the throat end (P6.2.1 cavity, about 90 triangles; P4.10). The bind pose has the lips touching.
   - **Eye:** a lid-thickness ring rolled inward (P6.1.1), then a grid cap fitted to the original eyeball surface (P4.10). The cap's corner 3-poles lie on the inner ring, inside the eye. The eye looks as before until FK4 puts in the pocket and eyeball.
   - Every rim vertex, including the mouth corners, now has two rim edges, one spoke out and one edge in: valence 4. Black dots (P2.4) = 0.
4. **Rings outward:**
   - level sets of surface distance from the rim, using the heat method with Forge's own numpy CG solver on a head proxy of about 50k triangles (D13);
   - ring spacing equals the local target edge, graded ×1.25 per ring (P3.1; P3.7: cheek edges about 3× lid edges);
   - N points per ring at equal arc length, with phases aligned so spokes run radially;
   - all quads, with no pole inside the stack (P5.7, P6.5.4).
5. **Features that collide** (the bull's nostrils sit one or two quads above the lip line, 97.webp):
   - **Priority:** mouth > eyes > nostrils for talks; eyes > mouth for jaw and blink.
   - **Enclose:** the rings that pass below an obstacle are the lip rings. The first ring that meets a nostril becomes the "inner laugh + nose" ring and goes round both nostrils (P6.5.1, P6.2.2). Further rings go round the mouth and nostrils together. Nostril rings are built inside that ring on heroes only (P6.3.2); otherwise the nostril is shape, carried by conform and the bake.
   - **Compress:** if fewer than the tier's inner two rings fit below an obstacle, their spacing compresses down to 0.5 × the target edge (aspect ≤ 2 on curves, P14.2).
   - **Reduce:** a lower-priority stack drops outer rings down to its tier minimum. Stacks never overlap.
   - **Tier down:** if the minimums still collide, the lower tier is offered with an honest row: `Mouth: 4 rings, not 5 (nostrils)`.
   - Stop rule: a stack ends at its last simple, closed ring. If it falls short of the tier, the row says `This face can blink but not talk` and offers the lower tier.
6. **Outer coarse rings** (mask, laugh line, jaw line) use the PC-1 guide encoding. P5.8's group inset ("Ring round area") is their repair rung.
7. **Stitch** the outer ring (N) to the hole border (M) by P3.6. The 3-pole and 5-pole corners go on ring 2 or further out, in the P6.5.4 zones (cheekbone, temple, above the bridge, under the jaw, forehead corners), at least 3 apart (P14.12).
8. **Fit:** `density.conform` and `carve` with the rims pinned, then a projected relax (P3.9, P3.10).
9. **Mirror:** mirror the topology. Then pin each rim to **its own side's** aperture (each eye's own sphere fit) before the fit, so an asymmetric original keeps each eye where it is.
10. **Gates** (T1-T6 plus these):
    - counts exact; rings closed;
    - rim corners valence 4; black dots 0; no pole on the rims or the inner two mouth rings;
    - lid rim balance 0.67-1.5;
    - the lip line on edges with no L-step [FK§6.2];
    - face fit ≤ 0.008 × size and ≤ 1.1× the unguided fit;
    - folds 0; topological twins 100% in the face;
    - triangles within the planned stack room ±10%.

**This is P12.9's template idea, generated rather than hand-authored.** Every face of a tier shares its vertex order round the openings, so mouth shapes, lid weights and the LOD collapse are authored once.

**This reorders the face kit.** FK3's slit cut and FK4's aperture cut move into IA5, before the rings. FK3's full bag (throat rings, measured gap) and FK4's pocket, eyeball and lids follow in IA10, replacing the stubs from step 3.

The stepped mouth corner cannot recur: the rim is the traced crease. The check is `bend in the wrong place` = 0 along the mouth line [FX§4.4].

### 5.4 The full face kit on top of the rings, in order by type

| Step | Hero | Story | Pedestrian | Animal | Source |
|---|---|---|---|---|---|
| 1. Face marks and label | yes | yes | yes (template head: the marks give its landmarks) | yes | IA4 |
| 2. Openings cut, stubs, ring stacks | hero set | story set | street set (on the template) | street set (muzzle variant: the laugh line rings the muzzle, P6.7) | IA5 |
| 3. Full mouth bag, inner lips, throat | yes | yes | dark bag stays | bag; teeth if visible | FK3 (rest), IA10 |
| 4. Teeth and tongue | realistic or cartoon | cartoon band | none | archetype: long or short muzzle, flat; beak none | FK5 |
| 5. Eyeballs, pocket and lids | yes | yes | simple (LOD0) | if lids exist | FK4 (rest) |
| 6. Kit objects kept out of UV packing; kit bake route | yes | yes | yes | yes | FK5b, FK7 |
| 7. ARP face, baked shapes | jaw, lids, eyes, 6-7 shapes, blink | same | jaw and blink | jaw and blink | FK8 |
| 8. Face checks | all | all | jaw and blink | jaw and blink | FK9, IA9 |
| 9. Unity variants and manifest | yes | yes | yes | yes | FK10 |
| 10. Cutscene 52 | optional | — | — | — | R4 |

- The Step 4b panel (FK2) and the face bodies (FK11) grow with every step.
- FK6 is retired: IA1b and IA5 replace it. FK12 (Edit the face) comes later.

**Face checks** [FK§10, R4]:
- the mouth opens three ways (0.15, 0.30, 0.45 W) with no hole and no tearing;
- teeth and tongue penetration 0 at rest and with the jaw open; the figure is reported for every shape;
- closed lids cover ≥ 99% of the rays inside the aperture;
- the brow and cheek beyond the lid band move ≤ 0.05 r;
- looking ±25° makes no crossings;
- every M, B and P cue closes the lips (gap ≤ 1% of W).

A face that fails is exported with the face switched off and a row saying why, **never with a broken blink**.

### 5.5 Unity, extra chains and performance

- Shape and bone names are fixed for every asset (5.1). The manifest lists them, and the Gate checks they are present.
- **Extra chains on a Humanoid** (the bull's tail and ears; a ponytail). Humanoid retargeting drives only the human bones [R3]:
  - With shared clips, the chains are driven at runtime by a Forge spring component (stiffness, damping and limits from the brief).
  - With clips authored for this character, the chain curves are kept through the avatar mask's transform list.
  - The manifest lists each chain and how it is driven. The Gate checks the bones exist and sit outside the Humanoid mapping.
  - Upright animals with no extra chains are plain Humanoid; four-legged animals are Generic.
- **X7** (one phone test) decides whether talking characters get a separate head mesh: bones only, against 9 shapes on the body mesh, against 9 shapes on a head mesh, with up to 4 hero corrective shapes included [R4].

---

## 6. Hard-surface types

### 6.1 Shared hard-surface branch: region rebuild, no slivers

Plain planar or collapse decimation fails the sliver gate. In the critique's `hs_slivers.py`, a bevelled crate at 272k triangles came out with:
- planar dissolve at 2°: 10.2% of triangles with a corner under 8°;
- planar dissolve at 5°: 17.0%;
- collapse to a ratio of 0.02: 25%.

Forge's own method:
1. **Regions.**
   - The dense source is split into flat regions (P1.2: p95 normal spread ≤ 3°) and curved regions.
   - The split runs along feature edges: smoothed dihedral ≥ 30°.
2. **Feature lines.**
   - Region borders are traced.
   - Near-straight and near-round lines are snapped (P9.7).
   - They are resampled at the target edge, with a vertex on every corner (P9.4).
3. **Flat regions.**
   - Constrained Delaunay triangulation of the resampled border (`mathutils.geometry.delaunay_2d_cdt`).
   - Interior points are added on a grid at the target edge wherever a corner falls under 20° (a short refinement loop, *proposal*).
   - Pairs on the same flat may become quads (P2.16).
4. **Curved regions.** X11 decides between:
   - **QR on the region alone**, with `use_normals` if the probe allows it;
   - **a guarded collapse:** quadric edge collapse that refuses any collapse making a corner under 15° or flipping a face. It is Forge's own numpy code, seeded from Blender's collapse at 10× the target.
5. **Finish.**
   - Delaunay edge flips within flat regions: the shape is unchanged and the smallest angle rises.
   - Then the sliver gate: 0 corners under 8°, and ≤ 1% under 15° on curves (P2.8, P14.4).

The rest of the branch:
- **Pass-through:** a Tripo P2 mesh already within budget is passed through only if it also passes the sliver gate.
- **Mirror:** the better half is mirrored as in 4.6, with listed exceptions (an exhaust).
- **Edges.**
  - A crease gets an edge on it plus split normals.
  - **No support loops** (P9.2, P14.16); one chamfer row only on close hero vehicles.
  - Edges of about 60° and above are sharp **and** a seam (P9.5, P11.6: sharp = seam 100%).
  - Weighted normals on.
- **Waste and detail.**
  - The waste-loop pass dissolves loops under E's tests (P3.4, P14.6).
  - Small details (screws, tread, lettering) are baked (P9.9, P9.10).
  - Radial counts are multiples of the symmetry order (P9.8; wheel kit 16 / 10 / 6).
- **Triangulation:** triangulate before the bake and export the same triangles (P2.12, P11.7).
- **Unseen faces** (undersides, backs against walls) are deleted when the brief says the asset is never seen from there.

### 6.2 Vehicles

1. **Wheels.**
   - Cylinders are fitted (centre, axle, radius, width), with equal radii per axle across the plane.
   - The AI wheel is deleted and the arch capped (P4.10).
   - A kit wheel (16 / 10 / 6 sides per LOD) goes in at the measured size [M§3.3, M§4.C].
2. **Doors, bonnet and boot: found automatically.**
   - **Gap finder:**
     - valley lines on the body shell (`creases.auto_lines` [DP§3.3]; built in IA12 if not yet there);
     - closed into panel outlines: a loop of valley at least 0.5 le deep that bounds 0.3-1.5 m² *(proposal)*;
     - the hinge edge pre-filled by kind: doors front, bonnet rear, boot top.
   - Each found panel is shown with its hinge line and swing arrow. The director confirms each with **one click** (`Yes` / `Not a door` / `Flip swing`).
   - Follow crease (`fixcrease.trace`) then cuts the confirmed outline with no clicks, and the panel is capped (P4.10). A hinge empty goes on the hinge line.
3. **Glass and lights.**
   - Glass is split into its own material.
   - Light objects get the traffic system's names (`BlinkersLeft`, `StopLights`, …) [M§3.11].
   - Plates and badges are replaced by plate quads on sockets.
3a. **Enterable cars made with open doors** (TEST_ASSET_PROMPTS 1b). When the model arrives with its doors, bonnet and boot open, each is found as its own shell (or cut at its hinge seam) and becomes a moving part with a hinge empty on its measured hinge line, swung back to closed for the rest pose; the inner panels and frames come from the model, not invented. Window openings with no glass get a glass cap (one ring of faces on the opening, its own see-through material). A car made with closed, fused doors can still get cut doors (item 2), but its inner panels and frames are generated simple caps, so open doors are the preferred input for a car the player enters.
4. **Interior.** `Player gets in` adds an interior proxy (300-800 triangles) with a steering-wheel pivot and seat and door sockets.
5. **Hierarchy.** Root → body → `wheel_fl/fr/rl/rr`, `door_*`, `bonnet`, `boot`. Each moving part is its own object with its origin on its own axis and scale 1. **No armature.**
6. **Collision.** A body hull ≤ 255 triangles (aim for 60-120), lifted clear of the road; boxes for traffic [Unity MeshCollider limit].
7. **LODs.**
   - LOD1 drops the interior and the underbody.
   - LOD2 has 6-8-sided wheels, opaque glass and doors merged into the body.
   - LOD3 is a 150-300-triangle shell, plus a separate shadow proxy [M§3.9].

### 6.3 Machines and moving props

- **Pieces.** Moving pieces come from the part map (IA-P). Each is cut and capped into a closed shell (P4.10, P2.7) with one parent, weighted 100% to one bone or made a transform (P8.5).
- **Axes.**
  - A hinge axis is fitted to the hinge edge, a turning axis to a fitted cylinder, a slide axis to a piston or rail.
  - Each is shown as an arrow to confirm or flip. The range comes from the brief.
  - A gap or overlap stays at the hinge, so nothing opens when it turns [R1].
- **Soft parts** (hoses, cables, rubber boots) follow the chain rule (P8.1) or are baked stiff.
- **The mechanical hand is a machine.** Finger segments are rigid pieces on hinges; each piston is a pair of slide pieces with an aim constraint. No skinning.
- **Animation.** Transform curves on a Generic rig, no root motion, no scale curves [R3].

### 6.4 Still props

- Budget by screen size only: silhouette ≤ 1 px at the camera class (P3.3), triangles ≥ 10 px at the nearest distance [R1]. No LOD under 300 triangles.
- **Pivot:** the base centre (ground) or the back centre (wall).
- **Collision:**
  1. primitives first;
  2. then one hull ≤ 255 triangles;
  3. then 2-8 CoACD hulls (in `.venv`, D13) only for concave props the player touches.

  Outward inflation is measured [R5].
- `Used many times` sends the prop to the kit atlas [M§3.5].
- **Hand items** (the pistol) get a grip socket and 1-3k triangles.
- **Accessories on characters** (cap, backpack, watch, headphones) are separate closed shells with the same material (P10.1), on a socket or weighted to one bone (P8.5). The body under them is retopologised bare.

### 6.5 Building pieces

- The bounding box is a multiple of the grid step (±1 mm). Vertices on joining edges lie on the grid plane and match the neighbour profile. The pivot is on a grid point.
- Trim-sheet and tiling UVs, with no unique bake. Texel density within ±10% of the kit value (P11.3: 128-256 px/m).
- Flat backs are deleted when the piece is facade only.

### 6.6 Types not in v1, and where they go

| Type | Brief today | Later work |
|---|---|---|
| Vegetation, trees | still prop with `Sways in wind` | vertex-colour wind mask and shader sway (no bones); cards or an impostor as the last LOD |
| Modular outfits, hair cards | pedestrian outfit splitter (IA14b); hair as solid chunks or a few cards, ≤ 1 alpha material [R1] | waist, wrist and ankle seam rings [M§3.4 phase 2] |
| Crowd LOD, impostors, vertex animation textures | `ped_crowd` profile | mobile research M11 (Phase 4) |
| Destructible props | `Damage: breakable` reserved | pre-fractured pieces with sockets |
| Decals and signage | building piece kinds `trim`, `sign` | decal quads on the kit atlas |
| Enterable interiors | building piece `enterable` reserved (v1 is facade only) | interior shell kit |
| Riders and mounts | vehicle `Player gets in` (seat sockets) | animal + seat socket + rider IK targets |

---

## 7. Logical correction

### 7.1 One registry of checks and fixes, two gate sets

**Checks and fixes.**
- A `Check` holds:
  - `id`, `principle` (for example "P7.1") and `brief_line` (for example "does: crouch");
  - `scope` (part, joint, region);
  - `measure() → value`, `limit`, `verdict` (pass / fail / cannot judge);
  - `where`: a part-map name or region word, plus faces.
- A `Fix` is bound to one check, with `rung`, `kind` (move / topology / re-run), `apply()` and `repeatable` (false when it calls QR).
- After a fix, the same check and the fix's gate set run again. Only then is the fix kept.
- The registry wraps what exists: `fixkit.diagnose` and `verify`, `rings.verdict`, `limb_guard.check`, `motion_check`, `topo_check` (IA3) and the Gate.

**Point gates (G1-G7, unchanged)** are for fixes that move points: Snap, Smooth, L0-L4, slides.

**Topology gates (T1-T6, new)** are for fixes that build, cut or re-run: a stack rebuild, ring insertion, stitching, welds, part re-runs. G1 and G6 cannot judge them: a stack is graded about 3× on purpose, and its stitch adds reduction rows (fixkit.py:127-132, :2742, :2868-2880).
- **T1 region:** changes stay inside the declared region plus a one-face stitch border. The declared region is the feature's stack disc, the joint band or the part, and it may grow past the director's selection. The row says so: `Rebuilt whole mouth: your band is inside`.
- **T2 built region:**
  - its own counts and closure (the ring walk);
  - edges within ±25% of the **planned** target field (this replaces G6's neighbour `JUMP`);
  - aspect by zone (P14.2: joints 1.3, curved p95 2.0);
  - corners ≥ 15° on curves and ≥ 8° on flats (P14.4);
  - no pole with 6+ edges (P14.1); black dots 0 (P2.4).
- **T3 border:**
  - the stitch follows P3.6;
  - poles stay ≥ 1 row off rims and band rings (P4.2, P6.5.4);
  - reductions ≥ 3 apart (P14.12);
  - the pole index sum is unchanged (P4.4).
- **T4 fit:** shape loss in the region ≤ 0.008 × size and ≤ 1.1× before; vertices within 0.0012 × size after conform (P3.9).
- **T5 hygiene:** P2.1-P2.8; folds 0; no self-crossing (BVH overlap).
- **T6 goal:** the finding is resolved, and no new finding appears outside the region.
- G2 (opens the mesh) and G5 (dent or bump) also apply to topology fixes.

**Cannot judge.** A cannot-judge verdict always becomes a wider measurement or one question. It is never a silent pass and never a silent "body" label [R5].

**Two witnesses for every label that steers tools** (neck, face, mouth, eye, limb, tail, wheel): two independent measurements that agree within 10% of the local size, or the verdict is cannot judge [R5]. 5.2 applies this to the face.

### 7.2 Checks generated from the brief

| Brief line | Check | Limit | Principle |
|---|---|---|---|
| role, tier | triangles, bones, influences, materials, texture size; GPU vertices < 65,535 | 3.7 | P1.3; R1 |
| camera | silhouette error from 8 views; median triangle area at `d_cam`; LOD switch heights | ≤ 1 px; ≥ 10 px | P3.3; R1 |
| symmetry yes or yes-except | topological twins outside parts and welds; positional twins on the mirrored remesh before the fit; plane poles; restored one-sided share (reported only) | 100%; ≥ 99% within 1e-3 le; 0 | P4.8, P14.18 |
| each stiff or root part | density against the body, except where the cage or round caps bind (reported); root ring | ≤ 1.0× (warning at 1.5×); even 8-12, ≥ 2 loops when it turns | P3.7, P8.6, P14.13 |
| each swinging part, each chain | closed rings; ring-to-ring angle when bent | ≥ bones + 1; ≤ 20° hero, 30° other | P8.1 |
| each joint | rings in the planned band; band aspect; tilt; poles within 1 row; quads; joint triangles; weight ramp inside the band | n_j (4.3); ≤ 1.3; ≤ 20° hinge, ≤ 45° ball; 0; ≥ 0.95; 0 hero, ≤ 2% pedestrian; ≥ 80% | P7.1 (window per 14), P7.4, P14.2, P14.8, P4.2, P2.9, P14.5 |
| face tier | ring walk: rim N, rings, closure, rim poles, rim corner valence, black dots, lid balance, lip line on edges | 5.3 | P14.10, P6.1.1, P6.2.1, P6.5.4, P2.4 |
| face ≠ none | marks correct (fixtures), witnesses agree, label contains the mouth and eyes | 5.2; 100% | 5.2 |
| face jaw or talks | opens three ways, teeth inside, lids close, nothing else moves, look ±25° | 5.4 | FK§10 |
| each "must do" tick | its poses at range +10% with Unity skinning (4 influences): thickness against the floor of the chosen layout; bent outline φ; stretch p95; folds; crossings | ≥ cos(A/2k) − `LBS_MARGIN`; ≤ θ_j; 1.5 / 2.0; ≤ 1%; ≤ 1% (`motion_check.LIMITS`) | P8.1, P12.8; R5 |
| twist range T | predicted kept radius cos(T / 2k_t) against measured | ±0.1 (X8) | R5 |
| sunk-root shell | opening visible from 8 views at every swing pose | 0 | 4.6 |
| vehicle | wheel origin; axle tilt; radius per axle; door sweep crossings; hull triangles; materials | ≤ 1 mm and ≤ 1% r; ≤ 0.5°; 1%; 0; ≤ 255; ≤ 3 | M§3.10 |
| machine, moving prop | closed shells, one parent; pivot on the fitted axis; sweep crossings; one-bone weights | ≤ 1% r and ≤ 1°; 0 | P8.5; R1 |
| still prop | bones; pivot; collider count; slivers | 0; ≤ 1% of size; ≤ cap; 0 under 8° | R3, P14.4 |
| building piece | box against grid; join edges on the plane; texel density | ±1 mm; ±10% | P11.3; R3 |
| every step | hygiene | P2.1-P2.8 all 0 | P2 |
| every step | determinism up to the remesher's input: brief hash, plan JSON, density hash, guide hash, proxy fingerprint (`density.fingerprint`) | identical over two runs; after QR, the same verdicts and counts within ±3%; with the stand-in, identical hashes | R5; UNIVERSAL_PLAN.md:1784 |

### 7.3 Correction ladders: least invasive first, verified, rolled back

The principles are P2.14 (least invasive first), P12.5 (judge recipes by their end state) and P12.4 (keep the original).

| Finding | Rungs, in order | Gates |
|---|---|---|
| Missing joint ring | J1 slide (P5.10) → J2 bisect on a tube → J3 subdivide between rings → J4 part re-run (QR, not repeatable) → J5 re-run with more budget | J1: G; J2-J5: T |
| Tilted ring | projected relax with the ring pinned to its plane → spins (P5.3, ≤ 3) | G |
| Pole in a band, rim or crease | move pole by 2-ring recipes (P4.4) or a spin chase (P5.3); clear a 6-pole (P4.5) | G, then T for recipes that change faces |
| Missing or short face rings (the bull's band) | **L6: rebuild that feature's stack** (5.3), with the patch grown to the stack disc → local densify, then the stack (chibi faces) → lower tier with an honest row | T |
| Stepped crease | Follow crease: slide (L4a) → cut (L4b) [FX§6.3] | G (L4a), T (L4b) |
| Stiff part too dense | part re-run at its floor → redundancy pass (P3.4, P14.6) | T |
| Twins missing | Match other side (F6) → re-mirror the region (4.6) | T |
| Lone triangle | pair (P2.16) → chase onto a flat (P2.15, P2.17) | G |
| Weld refused after the mirror | W1 → W2 → W3 sunk-root shell → W4 row (4.6) | T |
| Step 8 joint failure | stray weights removed, influences capped at 4 and renormalised → zone smoothing → zone weights refitted to the Corrective Smooth target (own numpy least squares) → helper or twist bone from the predicted floor (ARP) → add a ring (row 1) → **move the pivot** → corrective shapes, heroes only, capped | Step 8 re-run |

**Joint or weights?** If both sides of the joint fail the same way, or the best weight fit still fails, the pivot is wrong. Forge then searches along the limb axis in steps of 2% of limb length and keeps the lowest score. Otherwise the weights are wrong [R5].

**Normal for this skeleton.** A joint whose thickness is at its layout's floor (cos(A/2k)) is not a defect. The plan's job is to choose k, and a row says so: `Knee fan bone: keeps 86% (one bone: 49%)`.

**Transaction rule:**
- Snapshot, apply, measure, and keep only if the target improved **and** no gate of the rung's set got worse.
- Otherwise restore bit for bit: the hash after equals the hash before.
- Auto fix ends in one of two states: a kept, verified fix, or one row per rung giving rung, gate, value and limit. "Refused everything" with no numbers is itself a failing test.
- `diagnose` reads the face label and the brief. On the bull's selected mouth band, its first finding is "Mouth: 0 rings, needs 5 (talks)", so the ladder starts at L6, not at Snap.

### 7.4 Plain-word rows (each ≤ 44 characters)

The template: what and where, measured against the limit, what was done, the result, the cost. Place words come from the part map, the face label and marker names, never from indices.

```
Left knee: 2 rings, needs 5 (bends 121°)
Added 3 rings: bent outline 1.6 px (was 6)
Knee fan bone: keeps 86% (one bone: 49%)
Left eye: 16-point rim, 3 rings + mask
Mouth: 5 rings; ring 3 rounds the nostrils
Rebuilt whole mouth: your band is inside
Not changed: new ring cut the kneecap
  (2.1 mm off, limit 1.4 mm)
Mirrored from right: tail cut is on left
Tail: own piece, root sunk 1 ring in body
Ears: 0.9x the body's quads (was 3.1x)
```

### 7.5 What the director is asked (decisions only)

- Confirm the brief: role, camera, face, "must do".
- Confirm or drag dots, only when one is unsure (≤ 6).
- `Is this the mouth?` when the face witnesses disagree.
- `Both sides differ: mirror from left or right, or keep both?`. This is asked only when both halves carry lids, after IA2b.
- A budget conflict: raise the budget, or drop an animation.
- `Left knee keeps 49% at run: add a bone?` when the bone cap binds.
- Confirm each found door or hinge (one click).
- Pick between two verified candidates (template or stack) when the scores are within 5%.
- Approve or veto the automatic pose sheet:
  - a turntable;
  - the worst pose per joint;
  - each ticked animation;
  - the previous approved version beside it (image difference [R5]).
- Once each:
  - confirm the Quad Remesher licence tier allows commercial output;
  - choose how the pedestrian base is made (D14);
  - the QuadGuide purchase, only if X4 shows it is scriptable;
  - run the PC batches and the phone test (section 9).

The director is never asked to move vertices, paint, draw loops or fix weights.

### 7.6 Fixtures, determinism and history

- **Validation gym.** Every check and every rung has a known-bad fixture and its clean twin in `tests/` [R5]. The check must fire on the bad one and stay quiet on the twin. Every T gate has a fixture that fails only that gate. A new bug from a director asset becomes a fixture before it is fixed.
- **Determinism** follows D10. CI runs on the stand-in compare full hashes. PC runs compare result classes and log both fingerprints for every QR call.
- **History.** Every run stores its check table with the tool version and the brief hash. The zoo dashboard compares runs, and a new failure across many bodies after a code change is a tool regression.

---

## 8. How it fits what exists

| Item | Reuse / change / retire |
|---|---|
| `rig_brief.py`, `body_plans.py` (WP2, not wired into the add-on) | **Wire and change:** the asset brief wraps the rig brief and keeps `merge` precedence and the markers. `MOTIONS` gains `root`; `KIND_MOTION["ear"]` becomes `root`; the face mapping and the role-driven face default follow 3.3a |
| `stages_ui.KINDS`, `asset_kind` | **Retire** (migration in 3.1). `art_style` and `symmetry` stay; the symmetry side becomes a preference (4.6) |
| `steps.plan_parts` | **Change:** reads the brief; the budget planner (4.2); stacks, bands and guides planned; side choice (IA2a) |
| `retopo._part_budgets` | **Retire:** per-object budgets come from the plan (Σ Q per object) |
| `retopo._qr_settings` [DP D0] | **Reuse:** every QR call goes through it, with today's values until PC-1 |
| `retopo._qr_part` | **Change:** guides in the encoding PC-1 picks; density from the plan |
| `retopo.ROUND_EDGES` | **Change:** a tier value (6 story, street and animal; 8 hero) |
| `steps._rigid_factors` | **Reuse:** its cage cap becomes `e_cage` for every stiff and root part |
| `density.detail_score` | **Change:** the convex shape term with view weight (4.2) |
| `density.REGION_W`, `JOINT_WEIGHT`, `region_factors` | **Retire** (curvature × T-pose regions) |
| `density.region_labels` | **Change:** labels from the part map, markers and face marks, plus `face` |
| `density.cut_between` | **Keep** as carve's join. **Not used** for stack borders, because it leaves n-gons (density.py:964) |
| `joints.estimate` | **Keep** as the T-pose fallback dot proposal; WP4 v2 later |
| `appendages.py` | **Keep** for names, matched onto part-map parts by overlap (IA-P) until U12 |
| `partmap.py` (U10, nothing imports it) | **Wire it** (IA-P): per-vertex part ids, the head part, descriptors |
| `symmetry.py` (U2) | **Reuse:** half scores and islands; side choice (IA2a) |
| `retopo._lids_mirror_onto_skin` | **Reuse** as the side test in IA2a. IA2b removes the need for it on bodies with lids on both halves |
| `rings.py` (U4) | **Reuse:** cut verdict, `loops` on the high |
| New `topo_check.py` | Reads the low: bands, ring walk, poles, topological twins, density per part, slivers |
| `limb_guard.py` (U3) | **Reuse:** its veto also covers stack discs and bands |
| `fixkit.py`, `fixtools.py`, `fixcrease.py` | **Reuse:** G1-G7 stay for point fixes. **Add:** T1-T6, L6, J1-J5, patch growth, rows per rung |
| `motion_check.py` | **Reuse:** Unity skinning and `_lbs_floor`, extended to k segments; poses from the brief; bent-outline φ; face clips (FK9) |
| `arp_rig.py`, `arp_limb_options.py` | **Reuse:** twist and fan counts and export type from the brief, through WP6 |
| `tests/fake_qr.py` | **Change (IA0):** a default remesh that honours density and guides |
| Face kit FK0-FK12 | <ul><li>FK1 → IA4.</li><li>FK3's slit cut and FK4's aperture cut → IA5.</li><li>FK3 and FK4's remaining work, FK0, FK2, FK5, FK5b, FK7, FK8, FK9, FK10 and FK11 → IA10.</li><li>FK6 retired. FK12 later.</li></ul> |
| Detail paint | DP1's density-aware fake folds into IA0. D2 `make_field` composes paint with the plan later. `creases.auto_lines` [DP§3.3] is built in IA12 if not yet there |
| UNIVERSAL_PLAN | <ul><li>WP9 and the screen part of WP10 → IA7.</li><li>WP6 is a dependency of IA9.</li><li>U5 and U6 are dependencies of IA2b.</li><li>IA-P takes only the part-map wiring from U11/U12; class names stay in U12.</li><li>WP13 and WP14 come later, fed by markers.</li></ul> |

**Dependencies (D13).**
- Blender's Python keeps numpy and bmesh only.
- The heat-method geodesics and the weight fits use Forge's own numpy conjugate-gradient solver on sparse matrix products (`np.add.at`).
- trimesh registration, CoACD, FLIP and optional learned voters run in Forge's `.venv` as subprocesses with npz files in between. Their licences are checked in the package that adds them.

**Unity bridge** [M§4.A]. `forge_manifest.json` v1 gains:

```json
"brief":   {"version": 1, "role": "hero", "tier": "hero", "camera": "close",
            "body_plan": "upright_animal", "face": "talks", "does": ["walk_run","idle","talk","emote"]},
"avatar":  {"type": "Humanoid", "root": "root.x"},
"face":    {"bones": ["Jaw","Eye.L","Eye.R"],
            "shapes": ["mouth_A","mouth_B","mouth_C","mouth_D","mouth_E","mouth_F","blink_L","blink_R"]},
"helpers": [{"bone": "knee_fan.l", "follows": "shin.l", "share": 0.5}],
"chains":  [{"bones": ["tail.1","tail.2","tail.3","tail.4"], "drive": "spring"},
            {"bones": ["ear.l"], "drive": "spring"}, {"bones": ["ear.r"], "drive": "spring"}],
"joints_tested": {"knee_l": {"range": 121, "bones": 2, "floor": 0.86, "kept": 0.87}},
"lod":     {"screen_heights": [0.42, 0.14, 0.05]},
"sockets": [], "pivots": [], "colliders": []
```

The Forge Gate [M§4.A, its 13 checks] adds checks from the brief:
- the avatar type equals the brief, and `isHuman` when it is Humanoid;
- chain bones exist and sit outside the Humanoid mapping; helper drivers are present;
- one clip per tick, sampled at 3 poses (skinned bounds ≤ 1.5× rest);
- face shapes present by name;
- influences 4, or 2 at pedestrian LOD1+;
- vehicle wheel pivots ≤ 1 mm;
- hulls ≤ 255 triangles;
- still assets have 0 bones.

---

## 9. Testing: CI and the director's PC

**[CI]** (builders, minutes, background Blender):
- the stand-in remesher (IA0);
- synthetic bodies (`tests/bodies.py`: `bull`, `mouth_head`, `biped(tail=True)`, `crease_corner`, `sphere_pair`);
- the zoo (`ZOO`, `ZOO_V2`, `bodies_zoo.truth`);
- the validation gym;
- no-prompt default briefs;
- full-hash determinism.

The stand-in proves Forge's own logic: plan, guides written, checks, repairs and gates. It does not prove what Quad Remesher does.

**[CI-real]:** the director's Tripo files, uploaded once into the test-asset folder, on steps that need no Quad Remesher (part map, face marks, hard-surface rebuild, wraps).

**[PC]:** Quad Remesher, ARP, UVgami, Unity.
- Quad Remesher needs a window with a 3D view (retopo.py:678-680: `view3d_override`), so these runs open Blender with a window and need no clicks.
- Each run is one command, `.venv\Scripts\forge.exe pc-run <name>`. It writes `share\pc_runs\<name>\report.json` and a review sheet, which the director uploads with `tools\split_files.py`.

| Run | After | Contents | Director time |
|---|---|---|---|
| PC-1 | IA1b, IA3 | <ul><li>X1 shared guide probe (= DP D6 = FK-X3) on the bull, zoo `quadruped` and `humanoid_raised_arm`;</li><li>D6's per-kind hard-edge trial;</li><li>the real bull at 15k with its brief (shares, ears, mirror side, weld outcome);</li><li>timings</li></ul> | about 30 min, mostly waiting |
| PC-2 | IA6 | <ul><li>the real bull's face stacks;</li><li>Auto fix on the director's band from 97.webp;</li><li>dog and troll heads;</li><li>the FK0 ARP face-switch probe rerun</li></ul> | about 20 min |
| PC-3 | IA9 | <ul><li>the bull end to end through Step 8;</li><li>joints and Step 8 on humans 11-13, dog 7, troll 10;</li><li>ARP fan and twist bones</li></ul> | about 40 min |
| PC-4 | IA10 | the face kit on the bull, troll and humans; X7 phone test in Unity | about 40 min + phone test |
| PC-5 | IA11-IA13 | X11's QR variant; vehicles, machines and props through ARP-free export and UVgami | about 30 min |
| PC-6 | IA14, IA15 | pedestrians; the Unity Gate on the bull, dog, car 2 and crate | about 40 min |

---

## 10. Work packages, in build order

Sizes are in agent-days: S ≤ 1, M 2-3, L 4-5. One builder and one reviewer per job, one job at a time.

| # | Package | Size | Depends on | Fixes for the bull |
|---|---|---|---|---|
| 1 | **IA2a** Mirror from the clean side, weld ladder | S (1) | — | refused mirror |
| 2 | **IA0** Stand-in remesher (density + guides) and `pc-run` | L (5) | — (DP1's fake folds in) | makes every later item testable |
| 3 | **IA1** Brief v1 (wires the rig brief) | L (5) | — | the brief; ears `root`; face `talks` |
| 4 | **IA-P** Part map wired into `plan_parts` | L (4) | U10, U3 (done) | each ear one part; head part |
| 5 | **IA1b** Budget by motion v1 | M (3) | IA1, IA-P, IA0 | ears; shares; multi-node budgets |
| 6 | **IA3** Topology checker core and gym | M (3) | IA0 | honest rows |
| — | **PC-1** | run | IA1b, IA3 | guide encoding decided |
| 7 | **IA4** Face from features, two witnesses | L (5) | IA1, IA-P | mislabel |
| 8 | **IA5** Openings and ring stacks, T gates | L + M (7) | IA4, IA3, X2, FX3 (done); PC-1 for the guided outer rings | rings; stepped corner |
| 9 | **IA6** Correction registry and ladders | L (4) | IA3, IA5 | Auto fix |
| — | **PC-2** | run | IA6 | |
| 10 | **IA7** Marker screen and bend preview | L + L (9) | IA1, IA-P, WP1 (done) | joints; no neck |
| 11 | **X8** Bent-outline and skinning-floor calibration | S (1) | IA3, IA7 | sets θ and t |
| 12 | **IA8** Joint bands | L + M (7) | IA7, IA6, PC-1, X8 | bend loops |
| 13 | **IA9** Step 8 by the brief and the bone plan | L (5) | IA8, WP6 (L, 5) | proof per animation; fan bones; chains |
| — | **PC-3** | run | IA9 | |
| 14 | **IA10** Face kit on the rings | about 32 (10a L+L, 10b L+L, 10c L+M, FK11 M-L) | IA5, IA9, FK0 | blink and open |
| — | **PC-4** + X7 | run | IA10 | |
| 15 | **IA15** Unity bridge brief block and Gate checks | M (3) | IA1, IA9, the bridge [M§4.A] | export |
| 16 | **X11 + IA11** Still props and building pieces | S + L (6) | IA1, IA3 | — |
| 17 | **IA12** Vehicles (with the gap finder) | L + M (7) | IA11 | — |
| 18 | **IA13** Machines and moving props | L (5) | IA11, IA-P | — |
| — | **PC-5** | run | IA13 | |
| 19 | **IA14a** Pedestrian class bases and wrap | L (5) | IA5, IA8, X3, D14 decision | — |
| 20 | **IA14b** Outfit splitter (neck), fixed-slot atlas, tint masks, line-up sheets | L + L (10) | IA14a, IA-P | — |
| — | **PC-6** | run | IA14b, IA15 | |
| 21 | **IA2b** Per-region mirror source | L (5) | U5 (L, 5), U6 (L, 5) | lids on both halves |

**Totals:**
- about 131 agent-days of IA packages;
- 15 days of dependencies from the other plans (WP6, U5, U6);
- about 8 days of required experiments (X2, X3, X8, X11), plus up to 7 optional (X4, X5, X9);
- about 155-160 agent-days in all, plus six PC runs and one phone test.

At one job at a time and about 5 agent-days a week:
- **the bull's path (IA2a to IA9, PC-1 to PC-3, WP6, X2, X8):** about 67 agent-days, roughly 13-14 weeks;
- **the face kit:** about 7 more weeks;
- **everything:** about 31 weeks.

The lead may move IA15 earlier if the Unity bridge itself lands earlier; no dependency breaks.

### IA2a Mirror from the clean side (S), shippable alone

**Contents:**
- 4.6 IA2a steps 1-5: side choice by `_lids_mirror_onto_skin` on both sides; `Best` prefers a lid-free side; one row.
- Weld outcomes W1-W4, including the sunk-root shell and its Step 8 opening check.
- A new fixture: `bodies.bull(tail_root_dx=…)`, with the tail root off the middle line by a quarter of the rump's half-width.

**Acceptance:**
1. **[CI]** The off-centre bull with side left (the tail side) mirrors from the right, with the row `Mirrored from right: tail cut is on left`. There is no "NOT mirrored" row. The tail ends W1, W2 or W3, with its row.
2. **[CI]** The same body with side right and with Best gives the same result class as item 1.
3. **[CI]** The `curled_tail` fixture at dx 0.025 (test_retopo_shape.py:953) flips to the right from the left; right and dx 0 behave as before.
4. **[CI]** A body with lids on both halves (a left pouch plus a right weapon) stays unmirrored with numbers per side, and its hash is unchanged.
5. **[CI]** The U1 zoo gates are no worse.
6. **[PC, PC-1]** The real bull mirrors from the right with the tail welded or sunk, and the row says which.

### IA0 Stand-in remesher and PC runner (L)

**Contents:**
- `tests/fake_qr.py` gets a default remesh with these properties:
  - isotropic remeshing to the per-vertex target edge from `QR_Density` (split, collapse, flip and tangential relax), then triangles paired into quads (P2.16);
  - guides in any encoding become locked feature edges;
  - `symmetry_x` honoured;
  - deterministic;
  - an adversarial switch that drops a seeded 20% of guide coverage.
- `forge.exe pc-run <name>`.

**Acceptance:**
1. **[CI]** On a sphere with a ×2 density band, quads per area inside / outside the band = 4 ± 15%.
2. **[CI]** Guides on `quadruped` give 100% coverage, or 80% ± 2% with the adversarial switch.
3. **[CI]** Two runs give identical hashes. A 50k-triangle proxy remeshes to 5k quads in ≤ 20 s.
4. **[CI]** Under `symmetry_x`, topological twins are 100%.
5. **[PC]** `pc-run smoke` runs one zoo body through real QR and writes the report with no clicks.

### IA1 Brief v1 (L)

**Contents:**
- `asset_brief.py`: schema, defaults, pre-fill, validation, version and `reads`.
- `guides/profiles/roles/*.yaml`.
- The Step 1 box (3.8), with `Same as last`.
- Migration with as-built values.
- The rig brief wired in, with the 3.3a changes.
- Step 4 refuses to run without a brief.
- The brief drives today's mechanisms:
  - rigid factors for every stiff or root part (today only horns);
  - the Step 8 pose list;
  - the ARP export type.
- X10 (Tripo rig-check against the true type).

No QR setting changes.

**Acceptance:**
1. **[CI]** All 9 roles × 3 bodies complete with no prompt, and `brief.json` validates.
2. **[CI]** The synthetic bull's default brief gives ears `root`, horns `stiff`, tail `swings` (one-sided, ticked) and neck `none`. Choosing hero gives face `talks`. The director changes ≤ 3 answers.
3. **[CI]** A 1.15.x saved file migrates; every approved step stays approved and not stale.
4. **[CI]** Rows ≤ 44 characters; ≤ 9 rows per box.
5. **[CI]** The existing rig_brief tests pass, and merge precedence is unchanged.
6. **[PC, PC-1]** The panel records the time the director takes to fill in the bull's brief: under a minute.

### IA-P Part map wired (L)

**Contents:**
- `partmap` is called in `plan_parts`.
- A per-vertex part id is stored on each high, plus the head part and descriptors.
- Appendage names are matched by overlap.
- Limb-guard vetoes are applied.

**Acceptance:**
1. **[CI]** On zoo bodies with truth, part ids agree with the truth on ≥ 95% of vertices for every part ≥ 1% of area.
2. **[CI]** The synthetic bull has 2 ears (one part each), 2 horns, 1 tail, and a head part that contains both eyes and the muzzle.
3. **[CI]** Plan equals run (U0) is unchanged; U10's timing gate holds.
4. **[CI-real]** The real bull lists each ear once, and its parts by name.

### IA1b Budget by motion v1 (M)

**Contents:** 4.2 without the joint and face terms: floors, the cage and round caps, root rings, the shape term with view weight, the share table planned against got, per-object budgets, and X6.

**Acceptance:**
1. **[CI]** Synthetic bull at 15k:
   - ear quads per area ≤ 1.0× the body mean outside root rings. Today's curvature split is recorded; ≥ 2.5× is expected;
   - horns ≤ 1.0× except where a cap binds, which is reported;
   - shape loss ≤ 0.008 × size and ≤ 1.10× the curvature split's loss.
2. **[CI]** Shares within ±5 points of the plan on `quadruped`, `dragon`, `ponytail_side`, `two_tails` and `horns_asym`.
3. **[CI]** A five-object bull gets per-object budgets equal to Σ Q per object, summing to the total ±1%.
4. **[CI]** Plan JSON, density hash and proxy fingerprint are identical over two runs. The result class is the same at scale ×0.01 and ×100.
5. **[CI]** `_qr_settings` returns today's values.
6. **[PC, PC-1]** The real bull at Unity hero 15k: ears ≤ 4% of triangles; head 30-37%.

### IA3 Topology checker core and validation gym (M)

**Contents:**
- `topo_check.py`, read-only: density per part against the plan, poles, topological and positional twins, quads per zone, slivers and hygiene.
- A generic ring walker and band counter, tested on fixtures with known curves. IA4, IA5 and IA7 connect it to real marks and joints.
- Rows in the Step 4 review and in Find problems.

**Acceptance:**
1. **[CI]** The gym has ≥ 24 fixtures (12 checks × bad and clean): 0 misses, 0 false alarms.
2. **[CI-real]** The director's saved 30k bull low (supplied once) reports:
   - ear density above 1.5×;
   - topological twins under 100%;
   - `bend in the wrong place` > 0 on the mouth;
   - after IA4: eye rings 0 < 3 and mouth rings 0 < 5.
3. **[CI]** ≤ 2 s on 30k triangles.

### IA4 Face from features (L)

**Contents:** FK1 `face_marks` in `plan_parts`; witnesses 1 and 2 on by default and witness 3 behind a switch (5.2); the face label; the neckless split; at most 3 questions.

**Acceptance:**
1. **[CI]** On `mouth_head`, the synthetic bull and six new bodies (neckless cartoon muzzle, human, long jaw, side eyes, beak, helmet), plus a decoy with deep nostril valleys above the lip:
   - the mouth line lies within 0.25 e_ref of the truth over ≥ 90% of its length;
   - eye centre ≤ 5% r, radius ≤ 3% r;
   - the decoy valley is rejected on every run.
2. **[CI]** The witnesses agree on every symmetric body. The asymmetric body gives ≤ 1 confirm question.
3. **[CI]** The label contains 100% of the mouth line and both apertures. The neckless split uses no height cut.
4. **[CI]** The helmet body gives `Skip the face`.
5. **[CI-real]** The real bull's mouth is 100% labelled face (today about half).

### IA5 Openings and ring stacks (L + M)

**Contents:** 5.3 steps 1-10; the T1-T6 gate set and its fixtures; X2 (level sets against a warped patch) inside; the outer coarse rings by the PC-1 encoding, or the P5.8 inset rung.

**Acceptance:**
1. **[CI]** On the synthetic bull, `mouth_head` and the face bodies, on stand-in and QuadriFlow lows, at the hero, story and street tiers: counts exactly as P14.10, all multiples of 4; rings closed 100%.
2. **[CI]**
   - Rim corners valence 4; black dots 0; rim poles 0.
   - Poles on the inner two mouth rings 0.
   - Transition poles only on ring 2 or further out, ≥ 3 apart.
3. **[CI]** Lid balance 0.67-1.5; the lip line with no L-step; `bend in the wrong place` 0 on the mouth line.
4. **[CI]** Face fit ≤ 0.008 × size and ≤ 1.1× unguided; topological twins 100%. On an asymmetric head, each rim lies within 0.25 le of its own side's aperture.
5. **[CI]** On the bull's nostril fixture, ≥ 2 mouth rings pass below the nostrils and the next ring goes round them. Stacks never overlap. Any tier cut carries its row.
6. **[CI]** Every T gate has a fixture that fails only it.
7. **[CI]** Pass rate ≥ 90% across bodies × tiers. Every failure is a clean refusal with an unchanged hash.
8. **[PC, PC-2]** The real bull:
   - eyes: 16-point rim, 3 rings + mask;
   - mouth: 24-point rim, 5 rings (or the collision row);
   - no stepped corner.

### IA6 Correction registry and ladders (L)

**Contents:** 7.1, 7.3 and 7.6: the registry, rows per rung, L6, J1-J5 wiring, patch growth, run history and the repeatable flag.

**Acceptance:**
1. **[CI]** Each rung (L0-L4, L6, J1-J5, W1-W4) has a fixture on which it is the first rung that passes: ≥ 12 fixtures.
2. **[CI]** Auto fix on a QuadriFlow `mouth_head` low with no rings, with a band selected inside the mouth, ends in one of two ways:
   - the mouth stack rebuilt (2, 4 or 5 rings by tier), with the patch grown and the row saying so;
   - one row per rung giving rung, gate, value and limit.
3. **[CI]** Refusal hash equality 100%. Rungs that do not call QR are identical over two runs; QR rungs log both fingerprints.
4. **[PC, PC-2]** The director's band on the real bull: the mouth is rebuilt, or every rung is listed with its gate and number.

### IA7 Marker screen and bend preview (L + L)

**Contents:** 3.4 and 3.5; the question list (WP9's part) and click answering (WP10's screen part); `sections.py` snapping.

**Acceptance:**
1. **[CI]** On zoo bodies with truth:
   - ≥ 90% of critical dots within 10% of limb length;
   - mirror pairs within 1% of size;
   - snapped dots within 0.25 r of the cross-section centre.
2. **[CI]** ≤ 6 click questions per body.
3. **[CI]** The neckless bull is proposed `No neck`, with the skull-base dot locked to the plane.
4. **[CI]** The bend preview runs in ≤ 10 s on an 80-100k proxy. **[PC, PC-3]** It is timed again on the director's PC.

### X8 Calibration before joint bands (S)

On zoo bodies rigged by Step 8, vary the ring count (2-6) and the bones (k = 1-3) at each joint, and measure:
- the bent-outline error against φ;
- the kept thickness against cos(A/2k).

This sets tol_pose, n_max and t_tier for IA8 and IA9.

**[CI]**

### IA8 Joint bands (L + M)

**Contents:** 4.3 and 4.4 for every confirmed joint and chain: band layout, guides, verification, J1-J5 and the face-stage re-run rule.

**Acceptance:**
1. **[CI]** On zoo `humanoid_raised_arm`, `quadruped`, `four_arms`, `dragon`, `naga`, `trunk`, `tentacles`, `ponytail_side` and the synthetic bull, every hinge has:
   - n_j closed rings in its band;
   - band aspect ≤ 1.3;
   - tilt ≤ 20° (ball joints ≤ 45°);
   - poles within 1 row: 0.
2. **[CI]** Chains: rings ≥ bones + 1; ring to ring ≤ 20° / 30° when bent.
3. **[CI]** The bent outline φ ≤ θ_j at the ticked range on ≥ 95% of joints.
4. **[CI]** With the stand-in's adversarial switch, the ladder reaches the count on ≥ 95% of joints. Face stacks keep their hash, or are rebuilt with the row.
5. **[CI]** Triangles within the budget ±3%; fit ≤ 1.05× unguided.
6. **[PC, PC-3]** On real humans 11-13, dog 7, troll 10 and the bull: guide coverage ≥ 95%, or the repair reached the count.

### IA9 Step 8 by the brief and the bone plan (L)

**Contents:**
- the pose list from the ticks, with ranges +10%;
- the bone plan by cos(A/2k), within the cap and with its decision row;
- Unity skinning with 4 influences;
- floor-relative grading;
- prediction rows;
- helper drivers and chain springs in the manifest.

**Acceptance:**
1. **[CI]** 100% of ticks and confirmed joints are covered.
2. **[CI]** Bones follow the rule and respect the cap. A bound cap gives the decision row.
3. **[CI]** On the synthetic bull hero after IA8, every joint and pose has:
   - thickness ≥ cos(A/2k) − `LBS_MARGIN`;
   - stretch p95 ≤ 1.5;
   - folds 0 and crossings 0.

   Knees and elbows with one fan bone keep ≥ 0.84 at their ticked range.
4. **[CI]** The prediction holds within ±0.1 on ≥ 80% of joints.
5. **[CI]** On the Humanoid bull, the tail and ear chains are listed as springs outside the Humanoid mapping, and the helpers are listed with their shares.
6. **[PC, PC-3]** The real bull gives the same numbers.

### IA10 Face kit on the rings (about 32 agent-days)

**Contents:**
- **10a:** FK0 probe, FK2 panel, the rest of FK3 (full bag, inner lips, throat, measured gap) and the rest of FK4 (pocket, sunk eyeball, lids).
- **10b:** FK5 teeth, tongue and eyeball meshes; FK5b Step 5 kit handling; FK7 the kit bake route.
- **10c:** FK8 ARP face and baked shapes; FK9 checks; FK10 Unity variants.
- **FK11** face bodies grow with each part.

**Acceptance** ([FK§10] plus R4):
1. **[CI]** Three openings with no hole.
2. **[CI]** Teeth penetration 0 at rest and with the jaw open.
3. **[CI]** Lid coverage ≥ 99%; movement beyond the band ≤ 0.05 r; looking ±25° makes no crossings.
4. **[CI]** ≤ 3 shapes live per lip-sync frame.
5. **[PC, PC-4]** The ARP face switch is accepted, or the `cc_` fallback is used [FK§9.5].
6. **[PC, PC-4]** On Unity re-import, the jaw and eye bones and all shape names are present.

### IA15 Unity bridge (M)

**Contents:** section 8's manifest block and the Gate checks from the brief.

**Acceptance** **[PC, PC-6]**, on the bull, dog, car 2 and crate:
1. The avatar type equals the brief.
2. Chain and helper drivers are present.
3. One clip per tick is sampled.
4. Shapes are present.
5. Influences are correct.
6. Pivots ≤ 1 mm.
7. Hulls ≤ 255 triangles.
8. LOD heights follow the 10-pixel rule.

### X11 and IA11 Still props and building pieces (S + L)

**X11** **[CI, CI-real; QR variant PC-5]** compares the 6.1 methods on the critique's crate, the bin (5) and the wall (17):
- region rebuild;
- guarded collapse;
- QR on curved regions.

It measures slivers, silhouette, triangles and time, then sizes IA11.

**IA11 contents:** 6.1, 6.4 and 6.5.

**IA11 acceptance** **[CI-real]**, on crate 4, bin 5, chair 6 (in parts and as one mesh), wall 17 and pistol 18:
1. Triangles within the tier.
2. **Slivers:** 0 corners under 8°; ≤ 1% under 15° on curves.
3. **Edges:** support loops 0; sharp equals seam 100%; normals round-trip within 0.5°.
4. Silhouette ≤ 1 px from 8 views.
5. **Collision:** a primitive, or a hull ≤ 255 triangles.
6. Pivot within 1% of size.
7. **Wall:** box a multiple of the grid ±1 mm; join edges on the plane ±1 mm.
8. No LOD under 300 triangles.

### IA12 Vehicles (L + M)

**Contents:** 6.2, including the gap finder.

**Acceptance:**
1. **[CI-real]** On car 1 (with interior, in parts and as one mesh), car 2 and motorbike 3, the wheels are:
   - separate objects;
   - origin ≤ 1 mm and ≤ 1% r;
   - axle tilt ≤ 0.5°;
   - radius equal per axle within 1%;
   - 16 / 10 / 6 sides per LOD.
2. **[CI-real]** Car 1's doors are found automatically: 4 of 4 for "all doors", 2 for "front doors". There is ≤ 1 confirm click per door. A 70° sweep has 0 crossings and the gap is closed at 0°.
3. **[CI-real]** Hull ≤ 255 triangles; materials ≤ 3; LOD3 150-300 triangles.
4. **[PC, PC-5/6]** After the Unity Gate: +Z forward, scale 1.

### IA13 Machines and moving props (L)

**Contents:** 6.3.

**Acceptance** **[CI-real]**, on press 15, barrier 16, mechanical hand 14 and bin lid 5:
1. Each moving piece is a closed shell with one parent.
2. Pivot ≤ 1% r and ≤ 1°.
3. A full-range sweep has 0 crossings and closes at rest.
4. Rigid pieces are 100% on one bone; piston slide axes ≤ 1°.
5. No scale curves.

### IA14a Pedestrian class bases and wrap (L)

**Contents:** 4.5: the base built by the D14 route, the wrap and conform, the gates, refusal and the head competition.

**Acceptance:**
1. **[CI-real]** On humans 11 and 13 in the fitted and loose-top classes, the wrap gates pass after conform:
   - p95 ≤ 0.5% of height;
   - flips 0;
   - stretch < 2 on 99% of faces;
   - landmark residual < 1 le.
2. **[CI-real]** Connectivity is identical across every pedestrian of a class.
3. **[CI-real]** Long garments are refused, with the row naming the gate.
4. **[PC, PC-6]** Pedestrian LOD0 3-5k triangles and ≤ 35 bones. The fallback rate is reported, and both head-competition scores are logged.

### IA14b City-scale pedestrians (L + L)

**Contents:** [M§3.4, §3.5, §3.6, §3.10]:
- the outfit splitter, phase 1 (a fixed-count neck ring);
- the fixed-slot atlas;
- the tint-mask bake;
- batch line-up sheets.

**Acceptance:**
1. **[CI-real]** The neck ring has the same vertex count on every pedestrian of a class, and heads swap with 0 gaps.
2. **[CI-real]** Atlas slots are identical across pedestrians.
3. **[CI-real]** Tint masks cover the RGBA regions with ≤ 2% bleed.
4. **[PC, PC-6]** One line-up sheet per batch of 20-50.

### IA2b Per-region mirror source (L)

**Contents:** 4.6 IA2b.

**Acceptance:**
1. **[CI]** A body with lids on both halves mirrors:
   - topological twins 100% outside parts and welds;
   - every part welded or sunk;
   - fit ≤ 0.0012 × size.
2. **[CI]** The U1 zoo gates are no worse.

---

## 11. Test plan on the director's models

**Fast tests** run in CI (section 9). **Real tests** run on the director's Tripo models (dense originals, GLB), each with its default brief and one variant. The director only reviews the sheets.

| # | Model | Brief (default, then variant) | What it stresses | Key pass numbers |
|---|---|---|---|---|
| 0 | **Cartoon bull** (first) | hero, upright animal, no neck, talks, tail swings (left, one-sided), ears turn at the root, horns stiff; variant: story at 8k | everything in section 1 | <ul><li>mirrored from the right, with the row; tail W1/W2 or sunk-root shell with 0 visible opening at every swing pose;</li><li>topological twins 100% outside the tail and weld; positional twins ≥ 99% within 1e-3 le before the fit; restored share reported;</li><li>each ear one part, ≤ 1.0× body density, ≤ 4% of triangles;</li><li>eyes: 16-point rim, 3 rings + mask; mouth: 24-point rim, 5 rings, ≥ 2 below the nostrils (or the honest collision row); rim corners valence 4; rim poles 0;</li><li>mouth 100% labelled face; crease bends 0;</li><li>every hinge has n_j rings with band aspect ≤ 1.3; knees and elbows with a fan bone keep ≥ 0.84 at walk/run; tail and ears as springs;</li><li>blink ≥ 99% (after IA10);</li><li>0 hand edits</li></ul> |
| 1 | Car with interior (in parts / one mesh) | vehicle, car, front doors open, player gets in | wheels, the door finder, interior, glass | IA12 numbers; doors found with ≤ 1 click each; interior dropped at LOD1 |
| 2 | Car without interior | vehicle, traffic | 4k budget, opaque glass | 3-5k; LOD3 150-300 |
| 3 | Motorbike | vehicle, motorbike | thin spokes, fork steer axis | 2 wheels; fork axis ≤ 1°; spokes baked (P9.9) |
| 4 | Wooden crate | still prop, repeated | gaps baked, flats, slivers | ≤ 800 triangles; 0 corners under 8°; support loops 0; box collider |
| 5 | Street bin with lid | moving prop (lid hinge); variant: still | hinge cut and cap | lid sweep 0 crossings; pivot ≤ 1% r |
| 6 | Chair (in parts / one mesh) | still prop | slats, slivers, both inputs | the same result class from both inputs |
| 7 | German Shepherd | animal, four legs, jaw and blink, tail swings, ears turn at the root | hock, stifle, carpus; muzzle face | n_j rings per joint; fan bones at stifles within the cap; street face set; muzzle laugh line; Generic |
| 8 | Asymmetric mutant | story, person, symmetric = no, three eyes | no mirror; three eye stacks; uneven legs | no mirror attempted; three stacks, each closed and each on its own aperture; joints per side; ≤ 1 face confirm question |
| 9 | Baby dragon pet | animal, four legs, folded wings (chain), tail chain | wings as chains, big eyes | wing hinge rings; chain angle ≤ 30°; eye rings scaled to lid travel |
| 10 | Stone troll | story, person, big hands (fingers) | hand share, heavy limbs | hands 12-16%; knuckle rings; crouch knee n_j ≥ 4 with k = 2 |
| 11 | Human male | pedestrian (template, fitted); variant: hero (guided) | template wrap; head competition | wrap gates; 3-5k; ≤ 35 bones; street face set |
| 12 | Human female, ponytail | story, ponytail swings; variant: pedestrian (loose-top class) | a chain on the head; layered clothes | ponytail rings ≥ bones + 1; cloth rings ≥ body rings at joints |
| 13 | Human with accessories | hero, fingers | separate shells, sockets | cap, bag and watch as shells (P10.1), one bone each; body bare under them |
| 14 | Mechanical hand | machine | hinges and pistons, no skin | every segment rigid; pistons slide ≤ 1° |
| 15 | Hydraulic press | machine | piston slide, lever hinge, valve turn | three axes confirmed; sweep 0 crossings |
| 16 | Barrier gate | moving prop | one hinge, long arm | arm hinge ≤ 1°; 90° sweep clear |
| 17 | Wall piece | building piece, joins left and right | grid, flat back, slivers | box ±1 mm; join edges on the plane; trim UVs; 0 corners under 8° |
| 18 | Pistol | still prop, hand item; variant: slide moves | small hard surface | 1-3k triangles; grip socket; slide axis when it moves |

**Every model also gets:** hygiene P2 all 0; determinism up to the remesher's input; refusal hashes equal; the pose sheet beside the previous version.

---

## 12. Risks

| Risk | Mitigation |
|---|---|
| QR guides are unreliable on organic Tripo meshes | The checker verifies every guide; J2 and J3 insert rings; X4 QuadGuide probe; one encoding chosen by PC-1 |
| The stand-in behaves unlike QR, so CI passes and the PC fails | Its adversarial mode exercises the repairs; a PC run at every milestone; result-class comparison logged |
| Cutting the openings in Step 4 makes Step 4 heavier | One transaction per feature; the stubs are small (about 90 triangles of bag); clean refusal with an unchanged hash |
| Level-set rings touch the brow, or the face is too small (chibi) | Stop at the last simple ring; the collision rules; the lower tier with an honest row; a patch template competes (X2) |
| Helper bones cost bones and need a runtime driver on Humanoid | Bones are added by worst predicted loss within the cap; pedestrians get none; the driver is one component reading the manifest; Generic for animals |
| A thickness target is unreachable within the bone cap | A decision row; capped hero corrective shapes; X7 measures their cost |
| A refused weld leaves a seam | W1-W4, ending in the sunk-root shell checked by Step 8's opening test |
| The brief becomes a chore | Pre-filled, `Same as last`, ≤ 9 rows, auto-confirm when sure ≥ 0.7, ≤ 6 click questions |
| Wrong pre-fill (the bull taken as a quadruped) | Two sources; a red row on disagreement; the bend preview catches wrong dots before Step 4 |
| The template wrap fails on clothed Tripo humans | Class bases with silhouette shapes; refusal gates; guided fallback; fallback rate tracked |
| Proposed numbers (θ, t, shares, tilt) are wrong | Warnings until calibrated (X6, X8); then gates |
| The region rebuild fails on curved Tripo props | X11 before IA11 is sized; QR on curved regions as the alternative |
| The QR licence tier does not allow commercial output | Asked of the director before PC-1 |
| About 155 agent-days stretch the builders | The bull's path first (about 13-14 weeks); profiles are data; one registry; hard surface after the character core |
| Third-party add-ons lag Blender 5.3 | Own code first; add-ons only as competitors behind the same checks; heavy libraries in `.venv` |

---

## 13. Experiments before committing to a method

| # | Experiment | Size | Run before | Decides |
|---|---|---|---|---|
| X1 (= DP D6 = FK-X3) | **[PC, PC-1]** No guides, against `sharp_edge` + `use_normals`, against material regions and strips. On the bull, zoo `quadruped` and `humanoid_raised_arm`: 6 joint ring planes, 3 part roots, the mirror line, 2 eye borders, the mouth border. Measures coverage, closure and time | S | IA5's outer rings, IA8 | The encoding. Coverage ≥ 95% on joints: guides adopted. Below 80%: J2 and J3 carry the loops, and X4 runs |
| X2 | **[CI]** Ring stacks by level sets on the bull head, a dog head and a human head: rings simple to 1.5 r, stitch poles, fit | M | inside IA5 | Level sets, or a warped patch template |
| X3 | **[CI-real]** Head template (nricp in `.venv`) against ring stacks on humans 11-13 | M | IA14a | The head route for humans |
| X4 | **[PC]** QuadGuide probe (only if X1 < 80%): operators from script, runs locally, Mirror X, quality on the zoo | S | IA8 | A second engine; the 25 EUR purchase is the director's decision |
| X5 | QuadWild Bi-MDF with a Forge field (`.rosy` along bones, `.sharp` at rings): limb flow angle p90 | M | none (research line) | Watch, or adopt for limbs |
| X6 | **[CI]** Budget by motion against by curvature at equal budget on 10 zoo bodies: loss, silhouette px, ear density; the view weight on and off | S | inside IA1b | The share bands; v(x) |
| X7 | **[PC, PC-4]** Phone test: face bones only, against 9 shapes on the body mesh, against 9 shapes on a head mesh, with up to 4 corrective shapes (Unity URP, mid-range phone) | S + a director run | IA10's shapes | Separate head mesh; the corrective cap |
| X8 | **[CI]** Bent-outline error against φ, and kept thickness against cos(A/2k), over ring counts 2-6 and k 1-3 on the zoo | S | IA8 | tol_pose, n_max, t_tier |
| X9 | Learned joint voters (UniRig, multi-view keypoints) against geometry on the zoo | M | only if IA7 < 90% | A third witness for dots |
| X10 | **[CI-real]** Tripo rig-check against the true type on the 18 test models | S | inside IA1 | Its weight in the pre-fill |
| X11 | **[CI, CI-real; QR variant PC-5]** Hard-surface reduction methods (6.1) on the crate, bin and wall | S | IA11 | The method and IA11's size |

---

## 14. Where the design departs from PRINCIPLES.md, and why

1. **P7.1's ring window.**
   - P7.1 asks for ≥ 3 loops within ±0.5 r. With P7.4's 6-12 sides that cannot meet P14.2's joint aspect of 1.3: 8 sides give 1.57 and 6 sides 2.1.
   - Forge keeps P7.4 and P14.2 (square band quads) and counts P7.1's minimum within the planned band (at least ±0.5 r; R1 counts within ±1 r).
2. **Hinge ring angle (P8.1).**
   - Chains keep P8.1's 20° / 30°.
   - Hinges and balls use the angle the bent outline needs at the tier's camera (P3.3 in the bent pose), with a floor of 360°/m. P8.1's 20° would put 7 rings on a hero knee at 121°, more than the outline needs.
3. **Joint rings at LODs (P7.1).** LOD1 keeps 2 rings and LOD2 keeps 1. Past the switch distance a bend is under about 10 px across, which matches P14.11's collapse.
4. **Ring counts above 3 (P7.1).** n_j can exceed 3 for large ranges; P7.1 is a minimum.
5. **Thickness from bones, not rings.** No principle says rings keep volume. P7.1's "or volume collapses" is met by bones: under linear skinning, rings cannot keep thickness (D7). Pedestrians accept the skinning floor at street distance, and P12.8 still verifies it.
6. **Face template (P12.9).** Non-human heads use the parametric stack instead of a hand-authored head. It keeps P12.9's aim (fixed topology per tier, shape-only change), and human heads still compete with a template (P12.11).
7. **Hands (P3.7: "face and hands ≥ 3× torso").** Mitten hands get ≥ 1.5×, because they do not bend at the fingers.
8. **Mouth ring N (P14.10).** On long muzzles N grows with the line length, rounded to a multiple of 4 (P5.9, P6.5.1). P14.10's counts are minimums.
9. **Mask and laugh line (P6.1.2, P6.2.3).** These are guides first (in the PC-1 encoding), with P5.8's inset as the repair rung, as P6.5.1's own "Forge applies it" says.
10. **Twins (P4.8, P14.18).** Positions are checked on the mirrored remesh before the fit. The fit restores the original's one-sided detail on purpose, so after it only topological twins are gated.
11. **Round sides for stiff tapering parts (P8.2: 4-6).** Heroes may use up to 8, today's `ROUND_EDGES`, when the outline at the close-up tolerance needs it.

Everything else follows the principles as written, and the ids are cited where each rule is applied.

**Not a departure: the stack order.** Cutting the opening before the rings *follows* P6.1.1 and P6.2.1: the books inset a block of faces and flatten it into a slit, so the rims always enclose faces. The first version broke this by ringing a bare edge chain.

---

## 15. Changes after critique

| # | Problem (severity) | What changed | Evidence |
|---|---|---|---|
| 1 | Joint-ring maths wrong: cos(a/2) is a bone rule, not a ring rule (high) | <ul><li>4.3 rewritten: bones from cos(A/2k) for thickness; rings from the bent outline (P8.1, P3.3).</li><li>The Step 8 gate is relative to the layout's floor.</li><li>The 7.4 "86% thickness" row is deleted.</li><li>X8 moved before IA8.</li><li>IA9's numbers and the manifest (`helpers`) follow from this; D7 is new</li></ul> | the critique's `lbs_rings.py`; `motion_check._lbs_floor` (motion_check.py:1201) |
| 2 | Isotropic joint term against side counts; P7.1, P7.4 and P14.2 conflict (high) | <ul><li>Accepted, with a different fix: band rings are spaced at the around-edge 2πr/m, so band quads are square and an isotropic density is exactly what is needed.</li><li>The band length follows from n.</li><li>P7.1's window widens to the band (section 14, item 1).</li><li>Ring planes come from guides plus repair. Neither widening to a fixed ±1 r nor allowing aspect 2 was needed</li></ul> | The arithmetic in 4.3; `density.write_qr_density` is one scalar per vertex |
| 3 | A closed mouth gives valence-2 corners; IA5 came before the cut (high) | 5.3: cut the opening, attach the inside, then build the rings; black-dot and corner-valence gates added; FK3's slit and FK4's aperture cut moved into IA5. This follows P6.1.1 and P6.2.1 | the critique's `slit_ring.py`; P6.2.1 |
| 4 | IA2's test body did not reproduce the failure; hidden U5/U6 dependencies; the simple fix was missing (high) | <ul><li>IA2 split. IA2a (S, first, no dependencies): mirror from the lid-free side, tested on an off-centre-root bull and on `curled_tail`.</li><li>The weld ladder W1-W4 defines a refused weld (sunk-root shell).</li><li>IA2b (per-region source) is kept for bodies with lids on both halves, after U5 and U6. That case has no clean side, so the simple fix cannot cover it</li></ul> | test_retopo_shape.py:953 (left [1], right []); 96.webp; `two_tails` has one-sided parts on both halves |
| 5 | The determinism gate is impossible after QR (high) | D10 and 7.2: determinism up to the remesher's input (brief, plan, density, guides, proxy fingerprint); result classes after QR; QR rungs marked non-repeatable with both fingerprints logged | UNIVERSAL_PLAN.md:1784 |
| 6 | Positional twins contradict the fit (high) | 4.6: topological twin map (100%); positions only on the mirrored remesh before the fit; the restored one-sided share reported separately; section 14, item 10 | retopo.py:919; 95.png "3.9% one-sided detail" |
| 7 | G1/G6 would refuse the topology rungs (high) | 7.1: a new gate set T1-T6 (planned grading instead of the neighbour `JUMP`, a declared region that can grow, stitch rules); a fixture per T gate; IA6 acceptance includes patch growth | fixkit.py:127-132, 2742, 2868-2880; 97.webp |
| 8 | Hard-surface reduction fails its own sliver gate (high) | 6.1: a region rebuild (constrained Delaunay with refinement on flats; QR or a guarded collapse on curves; Delaunay flips); X11 runs before IA11 is sized | the critique's `hs_slivers.py` (10-25% under 8°) |
| 9 | Acceptance assumed builders can run QR; "headless" was wrong (high) | <ul><li>IA0 added (stand-in remesher and `pc-run`).</li><li>Every acceptance item is labelled CI, CI-real or PC.</li><li>Section 9 schedules six PC runs, one command each.</li><li>"Headless" became "no-prompt"</li></ul> | tests/fake_qr.py; retopo.py:678-680; BUILD_ORDER DP1 |
| 10 | Two standing QR decisions reversed (medium) | D11 and 4.4: no QR setting changes before PC-1; X1 merged with DP D6 and FK-X3; `adaptive_size` stays at 75 when painted; encoding-agnostic guides | DESIGN_detail_paint.md 3.2; DESIGN_face_kit.md §5 |
| 11 | The stiff-part formula contradicted its acceptance; the cage cap was lost; ROUND_EDGES against P8.2 (medium) | 4.2: e = min(max(e_shape, e_floor), e_cage, e_round) with stated precedence; `_rigid_factors`' cap kept for every stiff part; round sides 4-6 (hero up to 8, section 14, item 11); acceptance rewritten | steps.py:201-270; retopo.py:136; P8.2 |
| 12 | The camera had no effect on the split; curvature still drove bending parts (medium) | 4.2 says plainly what the camera does; the term is renamed a shape term, uses convex curvature only and gets a view-occupancy weight v(x) (X6) | the formula in the old 4.2 |
| 13 | The ear default did not exist; vocabulary mismatch with the rig brief (medium) | 3.3a mapping table; `root` added to `MOTIONS`; ears default to `root`; the face default comes from the role; IA1 acceptance 2 tests the bull's defaults | rig_brief.py:90-135 |
| 14 | `_part_budgets` not replaced; the brief's storage unclear (medium) | 4.2: per-object budgets from Σ Q; section 8 row; 3.1 storage (job folder, collection, a hash on each high) | retopo.py:130-133; 95.png (5 tripo_node parts) |
| 15 | `partmap.py` not wired by any package (medium) | IA-P added before IA1b and IA4, with zoo gates and the bull's ears as one part each | no importer of partmap; 95.png "left ear, second left ear" |
| 16 | Packages undersized; hidden dependencies (medium) | Re-sized against FK§16 and UNIVERSAL_PLAN §6 (about 131 + 15 + 8-15 agent-days); WP6, U5, U6, FK0, FK2, FK7 and FK11 listed; a calendar with the PC runs | DESIGN_face_kit.md §16; UNIVERSAL_PLAN.md §6 |
| 17 | Package order and joint-rung order wrong (medium) | IA1 is the brief only; IA1b has floors only; joint terms in IA8, face terms in IA5; IA3 ships its generic parts first; IA9 depends on IA8; rungs ordered J1 → J2 bisect → J3 subdivide → J4 re-run → J5 budget; face stacks rebuilt after any re-run | P2.14 |
| 18 | Stitch through `cut_between`; parity; colliding features (medium) | <ul><li>Holes made of whole quads always have an even border, so N − M is even, no parity vertex is needed in the face, and `cut_between` is not used.</li><li>A collision ladder (enclose, compress, reduce, tier down) follows P6.5.1's "inner laugh + nose" ring.</li><li>The suggested parity vertices under the jaw were rejected as unnecessary</li></ul> | density.py:964-972; 97.webp nostrils |
| 19 | The second witness was off; the containment gate is circular (medium) | 5.2: a geometric second witness on by default; disagreement gives one confirm question; a correctness gate on truth fixtures, including a nostril decoy | Research R4 |
| 20 | Pedestrians did not scale to a city (medium) | 4.5 and IA14a/b: class bases with clothing-silhouette shapes; the outfit splitter, fixed-slot atlas, tint masks and line-up sheets; the base made by Forge from CC0 by default, buy or hire as a director decision | M§3.4, §3.5, §3.6, §3.10; R2 |
| 21 | Door cutting hid hand work (medium) | 6.2: an automatic gap finder (valley lines closed into panels); one confirm click per door; Follow crease cuts with no clicks | fixcrease.trace needs two points; DP§3.3 not built |
| 22 | Humanoid cannot animate the tail and ears (medium) | 5.5: springs for shared clips, avatar-mask curves for the character's own clips; manifest `chains`; Gate checks | Research R3, R4 |
| 23 | Bend preview time tight (low) | 3.5: an 80-100k voxel proxy; timed on the PC in IA7 | the critique's `heat_bind.py` |
| 24 | The bull's box had 12 rows (low) | Parts fold into one row that opens a list; the neck is shown in the Body row and answered on the marker screen; the bull's box has 9 rows | 3.8 |
| 25 | N even rather than a multiple of 4; mirrored rims off the real eye (low) | N rounded to a multiple of 4; topology mirrored, each rim pinned to its own side's aperture | P5.9, P6.5.1 |
| 26 | Migration would mark every asset stale (low) | Migrated briefs take the as-built values | 3.1 |
| 27 | New Python dependencies; QR licence unrecorded (low) | D13: own numpy CG for heat and weight fits; trimesh, CoACD and FLIP in `.venv`; the QR licence confirmation is a director decision before PC-1 | no scipy in Blender's Python; Research R2 |

**Items the critique listed as missing, and where they now are:**
- Part-map wiring: IA-P.
- A CI stand-in and labelled acceptance: IA0, section 9.
- A replacement for `_part_budgets` and brief storage: 4.2, 3.1.
- Topology gates: 7.1.
- Helper and twist bones from the range: 4.3.
- An off-centre bull fixture and the weld-refusal plan: IA2a, 4.6.
- The simple mirror fix: IA2a.
- FK7, FK2, FK11: IA10.
- Colliding features: 5.3 step 5.
- Door gap detection: 6.2.
- Humanoid chains: 5.5.
- Pedestrians at scale: 4.5, IA14b.
- Types not covered: 6.6.
- One guide encoding by one probe: D11, X1.
- Dependencies and the QR licence: D13, 7.5.
- Migration values: 3.1.

**Kept unchanged because the critique found them sound:**
- ask first;
- every answer pre-filled;
- spend quads by motion;
- build the face rings rather than hope for them;
- verify every change and roll back on refusal;
- two witnesses for labels;
- the hard-surface rules (no support loops, sharp = seam, kit wheels, rigid hierarchies);
- the Unity tiers;
- the test plan built on the director's 18 models with the bull first.

---

**Code and documents this design builds on** (all under /home/user/Image-to-Game-asset):

- **Add-on:**
  - `blender_addon/forge_send/steps.py` (`plan_parts`, `_rigid_factors`)
  - `blender_addon/forge_send/stages_ui.py` (`KINDS`)
  - `blender_addon/forge_send/stages_late.py`
- **Blender scripts:**
  - `blender_scripts/forge_bpy/retopo.py` (`_qr_part`, `_lids_mirror_onto_skin`, `_part_budgets`, `ROUND_EDGES`)
  - `blender_scripts/forge_bpy/density.py` (`region_labels`, `REGION_W`, `detail_score`, `cut_between`, `fingerprint`)
  - `blender_scripts/forge_bpy/joints.py`, `symmetry.py`, `partmap.py`, `rings.py`, `limb_guard.py`, `sections.py`, `appendages.py`
  - `blender_scripts/forge_bpy/fixkit.py` (G1-G7, constants), `fixtools.py`, `fixcrease.py`
  - `blender_scripts/forge_bpy/motion_check.py` (`_lbs_floor`, `LIMITS`)
  - `blender_scripts/forge_bpy/rig_brief.py` (`MOTIONS`, `PART_KINDS`), `body_plans.py`
  - `blender_scripts/forge_bpy/arp_rig.py`, `arp_limb_options.py`
- **Tests:**
  - `tests/bodies.py`, `tests/bodies_zoo.py`
  - `tests/fake_qr.py`
  - `tests/test_retopo_shape.py`
- **Documents:**
  - `CLAUDE.md`
  - `docs/plan/PRINCIPLES.md`
  - `docs/plan/BUILD_ORDER.md`
  - `docs/plan/DESIGN_face_kit.md`, `docs/plan/DESIGN_fix_tools.md`, `docs/plan/DESIGN_detail_paint.md`
  - `docs/plan/RESEARCH_MOBILE_OPEN_WORLD.md`
  - `docs/plan/UNIVERSAL_PLAN.md`
  - `docs/plan/TEST_ASSET_PROMPTS.md`
