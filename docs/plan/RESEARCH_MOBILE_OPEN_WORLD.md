# From Forge to a GTA-like mobile game in Unity: what we have, what is missing, and the fastest path

Prepared 2 December 2026 for the creative director. This report pulls together nine research areas: mobile Unity, characters, vehicles, city, animation, textures, pipeline, AI 3D generation, and game systems and production tools. It also uses a read of the Forge repository (docs/ARCHITECTURE.md, docs/plan/BUILD_ORDER.md, docs/plan/UNIVERSAL_PLAN.md section 14, docs/FEATURE_ROADMAP.md, forge/spec.py, guides/profiles). Prices are from store pages and vendor pages as of today, and many were sale prices. Wherever a number is a proposal and not a published figure, it says so. Effort sizes assume one developer working with AI help: **S** = up to 3 days, **M** = 1-2 weeks, **L** = 3-5 weeks, **XL** = 6 weeks or more.

---

## 1. The answer in one page

**Where you are.** Forge does one thing well: it turns one image into one good-looking, rigged, checked asset. So far it has been tuned on creatures and characters. Texture Map Maker is good at tiling materials. Tripo, ElevenLabs and Nano Banana are already connected.

**What a GTA-like phone game is limited by.** On a phone, how detailed one model is rarely decides whether the game runs. What decides it is:
- how many separate things the phone draws per frame (draw calls),
- how much texture memory it holds,
- how much processor time the moving people and cars cost,
- how fast the world streams in and out of memory.

A city is about 90% buildings, roads, props, cars and pedestrians, and these must share a small number of materials and textures. Today Forge does the opposite: every part of every asset gets its own texture set and its own material.

**The six things between today's tools and a playable vertical slice**

1. **Forge stops at a folder of FBX files.** Nothing builds the Unity prefab (the ready-to-place object), the material, the colliders, the LOD switch distances or the compression settings. Nothing checks that the asset arrives in Unity correctly. Every asset needs hand work in Unity, and nothing enforces the mobile rules. Every one of the nine researchers raised this. **Fix:** a manifest file per asset, a Forge Unity Importer package, and a Forge Gate (an automatic import check). This is the single biggest speed-up.
2. **Forge makes one-off creatures, but the city needs mass-produced hard-surface content that shares materials.** **Fix:**
   - a static "fast lane" for props;
   - one material per asset;
   - shared atlases for families of props;
   - a collision stage;
   - modular building kits on trim sheets (never whole buildings from AI);
   - a vehicle recipe that swaps the AI's wheels for clean kit wheels.
3. **People do not share a skeleton.** Each character has its own rig, so animations, ragdolls and crowd bakes cannot be shared. **Fix:** one "City Human" master skeleton, a "ped mode" that fits every generated person onto it, tint masks for colour variety, and cheap pedestrian tiers.
4. **There is no animation library.** The slice needs about 100-130 clips and the full game 150-300. Forge only checks that a rig bends. **Fix:** an Animation Bench that retargets clips onto the master skeleton, cleans them and checks them. Fill it from Tripo presets, Mixamo, the free Quaternius CC0 library and phone-video mocap, then clean up in Cascadeur.
5. **Game systems.** Most of these should be bought: traffic, car physics, the on-foot shooter controller, roads, dialogue and quests, saving, cameras and touch controls. Four things must be built because nothing reliable exists: the police/wanted system, a mission framework, a minimap baker and world streaming cells.
6. **Nothing is measured on a real phone.** Every per-frame budget in this report is a proposal until you measure it. **Fix:** three reference phones and a fixed benchmark route from week 2.

**The current plan also points the wrong way for this game.** The next items are creature rigging (WP3-WP17), the face kit and detail paint. Every asset is also processed twice: Forge's default engine list in forge/spec.py is `["unreal", "unity"]`, so retopo through export runs once for Unreal and once for Unity. Fix selected (FX1-FX3) is finished, so this is a natural moment to change direction.

**The fastest path (my call)**
- **Weeks 0-2: set up.**
  - Switch Forge to Unity only.
  - Pin Unity 6.3 LTS with URP Forward+, Vulkan on Android and Metal on iOS, and 30 fps as the baseline.
  - Buy the core packages (about 400-700 USD).
  - Buy three test phones.
  - Block out a grey-box city with cheap bought placeholder art, so gameplay work starts on day one in parallel with Forge work.
- **Weeks 1-6: the "Forge reaches Unity" bridge.** Manifest, importer, Gate, a cost card per asset, one-material atlas, colliders, LOD distances, and the static fast lane. Run a "city zoo" test of Tripo P2, Tripo H3.1, Meshy 7.5 and Rodin on cars, street props and shopfronts.
- **Weeks 5-14: three content lines replace the placeholders.** City kit, vehicles, people plus animation.
- **Weeks 8-18: systems and slice assembly.** Wanted level, one mission, getting in and out of cars, HUD and minimap, audio, performance work.
- **Timing:** a playable slice at 30 fps on a mid-range phone around week 16-20 with two developers (one on Forge, one on Unity gameplay) plus the director. With one developer, roughly double. This is an estimate.

**What not to do**
- Do not generate whole buildings or a whole city with AI.
- Do not build traffic AI, road tools, car physics, dialogue, saving or a lightmapper yourselves.
- Do not wait for Unity's new animation system or for motion matching.
- Do not keep processing every asset for Unreal.
- Do not rely on GPU Resident Drawer or baked occlusion culling on low-end phones.
- Do not build on Tencent's Hunyuan open models: their licence excludes the EU, the UK and South Korea.

**Cost picture**
- **Tripo:** about 0.30-0.50 USD per prop and about 1-2.50 USD per finished rigged character. The slice is about 200 assets including retries, so roughly 150-400 USD.
- **ElevenLabs:** 22-99 USD a month.
- **Core packages:** about 400-700 USD one-off.
- **Three phones:** about 600-1,000 USD.
- **Unity Personal:** free under 200,000 USD of revenue and funding.

The real bottleneck is director review time and developer time, not credits.

**Words used in this report**
- **Draw call:** one "draw this" command from the processor to the graphics chip. Each separate material on each object costs at least one.
- **SetPass call:** a change of shader or material state. These are more expensive than draw calls.
- **LOD:** level of detail. Cheaper versions of a model that are swapped in at distance.
- **Atlas:** one texture that holds the textures of many parts or objects.
- **Trim sheet:** a texture made of strips (window frame, kerb, cornice) that many building pieces map onto.
- **Tiling material:** a texture that repeats seamlessly, such as brick or asphalt.
- **HLOD:** a whole city block merged into one cheap mesh for viewing from far away.
- **Impostor:** a flat card that shows a pre-rendered picture of an object from the right angle.
- **VAT / BAT:** vertex or bone animation textures. Animation is stored in a texture so hundreds of pedestrians can be drawn cheaply in one go.
- **ASTC:** the texture compression format phones use.
- **Addressables:** Unity's system for packaging content so it can load, unload and download separately.
- **Prefab:** a ready-made Unity object with its mesh, materials, colliders and scripts.
- **Manifest:** a small data file Forge writes next to each asset describing exactly what it is.
- **GPU Resident Drawer (GRD) and SRP Batcher:** Unity features that cut the cost of drawing many objects.
- **Humanoid / Generic rig:** Unity's two ways to animate a skeleton. Humanoid lets animations move between characters; Generic is cheaper.

---

## 2. The vertical slice: the smallest playable thing that proves the vision

**Goal.** One small, believable piece of city where you can walk, fight, steal a car, drive through traffic, get chased by police and finish one mission. It must run at a steady 30 fps on a mid-range Android phone. If it plays well and runs well, the rest is volume, and volume is what Forge is for.

**In scope**
- **Map:** about 250 x 250 m, a 2 x 2 block area. One main road with a traffic-light junction, two side streets, an alley, a small park corner and a garage or gas station.
- **Player on foot:** walk, run, sprint, jump, punch, one melee weapon (a bat), one pistol, hit reactions, and death followed by a respawn.
- **Cars:** enter and exit (left side; right side optional), drive, carjack an NPC driver, bail out.
- **Traffic:** 15-25 active cars with traffic lights.
- **Pedestrians:** 15-20 visible. They walk, idle, use phones, flee and cower.
- **Police:** wanted levels 1-2 with patrol cars and officers on foot, pursuit, and losing the police.
- **One mission:** "steal a specific car, lose the police, deliver it to the garage", with a phone call and a cutscene line at the start.
- **HUD:** touch controls, a minimap, a wanted indicator under your own name and icon, and mission text.
- **Audio:** one radio station, pedestrian barks (short reaction lines), police chatter, and car, weapon and ambience sounds.
- **Lighting and saving:** fixed time of day (one directional light), plus saving and loading.

**Out of scope for the slice**
- day and night
- bikes, boats and aircraft
- shops and interiors
- multiplayer
- vehicle deformation damage (loose panels and a dirt mask only)
- swimming
- more than one district style

**Success criteria (proposed, confirm on your phones)**

| Measure | Target |
|---|---|
| Frame time | 30 fps locked (33.3 ms) on the mid-range reference phone, after a 20-30 minute heat test |
| Draw calls in a busy street view | at most about 150 (low and mid phones), about 250 on high-end |
| SetPass calls | as few as possible (one guide says under 80; Meta aims for one for all static geometry) |
| Triangles on screen | about 200-300k on mid-range, about 150k on low-end |
| Memory | 1.0 GB or less in total on 4 GB phones, with textures at about 300 MB or less |
| First download | under about 500 MB (Google Play's base module limit is 500 MB; content goes into install-time packs) |

Example draw-call breakdown for a street view (a proposal, to show how the budget is spent):

| Item | Draw calls |
|---|---|
| Buildings and roads, using kit atlases and merged per block | 40-60 |
| Props, shared atlas and instanced | 15-25 |
| About 20 cars at 1-2 each | about 30 |
| About 15 pedestrians at 1 each | 15 |
| Player | 2 |
| Sky, ground and water | 5 |
| UI | 10 |
| Short-distance sun shadows | 20-30 |
| **Total** | **about 150** |

**Asset list for the slice**

| Asset | Count | Budget per asset (proposed) | Made by |
|---|---|---|---|
| Player character | 1 | 12-15k triangles; one 2K atlas (mask map at 1K); 1-2 materials (body, alpha hair); at most 60 bones (Auto-Rig Pro Humanoid export has 59); 4 bone influences; face = jaw bone + lids + 6 mouth shapes + blink | Forge (hero path) |
| Story NPCs (mission giver, car owner) | 2 | 7-8k triangles, 1K, 1 material, at most 45 bones | Forge |
| Street pedestrian bases | 8-12 bases x 3-4 tint variants = 30-40 looks | LOD0 3-5k / LOD1 about 50% / LOD2 600-1,000; 1K or 512 atlas; 1 material; at most 35 bones at LOD0, 25 at LOD1+; 4 then 2 influences | Forge ped mode |
| Police officer | 2 looks | street-ped tier plus hat and holster sockets | Forge ped mode |
| Drivable car bases | 4 (sedan, hatchback, sports, van or pickup) | Player-drivable: 10-15k LOD0, 1K atlas; as traffic: 3-5k, 512 atlas; 4 LODs, the last 150-300 triangles; 2-3 materials (body with paint mask and emissive lights, glass, a wheel material shared by all cars) | Forge vehicle recipe |
| Car variants (police from sedan, taxi from hatchback, liveries) | 3-4 | same mesh, attachment kit plus paint set | Forge variants |
| Paint colours | 8-16 material variants | no new textures | tint shader |
| Wheel kit | 3-4 tyre and rim styles x 3 LODs (16/10/6 sides) | one shared atlas | Forge (made once) |
| Interior proxies | 2 (2-seat, 4-seat) | 300-800 triangles each, shown at LOD0 only | Forge (made once) |
| Building kit, one district style | 30-60 modular pieces (walls, window walls, doors, corners, cornices, roof edges, 3 shopfronts, balcony, fire escape, AC units, pipes) | 100-1,500 triangles per piece; trim sheet + tiling materials at 256-512 px per metre; 1-3 shared materials | Forge kit builder + Texture Map Maker |
| Assembled buildings | 10-16 | made from the kit; merged far proxy per block | Blender building generator |
| Landmark building | 1 | 5-15k, unique 1-2K bake + impostor | Forge |
| Roads | 2 road types, 1-2 junction types, kerbs, crossings | road-tool meshes | EasyRoads3D |
| Tiling materials | 20-30 (asphalt, concrete, brick, plaster, glass, metal shutter, kerb, roof) | 512-1K, mobile pack | Texture Map Maker + Nano Banana |
| Trim sheets | 2-3 | 2K | Texture Map Maker trim mode |
| Signage and decal atlas | 1 atlas with 40-60 items (shop signs, posters, graffiti, road signs, markings) | one alpha atlas, mesh quads | Nano Banana + atlas tool |
| Street props | 40-60 (lamp post, traffic light, bench, bin, hydrant, bollard, bus stop, news box, barrier, cone, dumpster, mailbox, parking meter, sign posts, planters, crates, pallets, vending machine) | 200-2,000 triangles; packed into 2-3 shared atlases | Forge static fast lane |
| Weapons and hand props | 3-4 (pistol, bat, phone, maybe SMG) | 1-3k, 512-1K | Forge fast lane |
| Trees and bushes | 3-4 trees, 2 bushes, with impostors | alpha cards kept to a minimum | bought or picked set |
| City animal (optional, playing to Forge's strength) | 0-1 (dog or pigeons) | street-ped tier | Forge creature path |
| Animation clips | about 100-130: locomotion 30-40, vehicle 15-20, combat 25-30, pedestrian 15-20, police 5-10 | at most 200 KB per clip, 30 fps source | Animation Bench |
| Audio | about 300 barks and mission lines, 80-100 sound effects, 4 engine loops (one per vehicle class), 1 radio station (5-6 songs, DJ links, 4 fake ads) | streamed audio for radio | ElevenLabs batch pipeline |
| UI | HUD, baked minimap image, wanted icon (own design), mission panel | | Unity |

Rough texture memory for this list, from Unity's ASTC bits-per-pixel figures plus one third for mipmaps:

| Item | Estimate |
|---|---|
| Player | about 8 MB |
| 10 pedestrian bases at 1K | about 20 MB |
| 6 cars | about 12 MB |
| City trims and tiling materials | about 55 MB |
| Two 4K prop atlases | about 60 MB |
| **Total** | **about 160-200 MB**, inside the 300 MB target |

---

## 3. Forge improvements, stage by stage

### 3.1 Concept (stage 1)

| Change | Impact | Effort | Why |
|---|---|---|---|
| **A-pose gate for people.** A Nano Banana prompt recipe redraws any concept as a neutral A-pose front view with arms and legs apart. An automatic check of arm angle, leg spacing and facing runs before any Tripo credit is spent. | High | S | AI generators return clothed people with arms on the body. That breaks rigging, outfit splitting and shared skeletons. Rodin's T/A-pose switch is the fallback generator if the redraw is unreliable. |
| **Vehicle preflight.** Clean side, front, back and top orthographic views: flat light, no reflections, wheels straight, doors closed, plain background, badges and plate text removed, reshaped enough to be a fictional car. Also flat-colour ID images (paint, glass, lights, tyres) of the same views. | High | S | Most hard-surface failures start with a bad input image. The ID images later become paint and glass masks, and debadging is legal protection. |
| **Prop preflight and batch concept grid.** One object, fully in frame, clean background; duplicate check by image hash; the director approves 30 concepts in one grid. | Medium | M | At city volume, per-asset checkpoints are the bottleneck. |
| **Brand and look-alike screen.** The local vision model flags readable brand text, logos, real car shapes, celebrity faces and Rockstar-like typography. Provenance is recorded per asset. | Medium | M | This is the main legal exposure for a crime game with cars and billboards. |

### 3.2 Generate (stage 2)

| Change | Impact | Effort | Why |
|---|---|---|---|
| **Generator profile per asset type.** Characters and creatures keep Tripo H3.1 (v3.1-20260211) plus the full Forge pipeline. Static props, weapons and street furniture try Tripo P2 (P2-20260801: native quads 48-25,000, or triangles 48-50,000) with `face_limit` set to the Forge tier budget, then skip straight to a light check and UV. Vehicle bodies: test P2 against H3.1 + `generate_parts`/segment + complete, and keep the better per car class. | High | M | In 2026 vendors started generating game-budget meshes directly (Tripo P1/P2, Meshy 7.5 low-poly with baked normal, Rodin Low-Poly 200-10,000 faces). This could remove retopo for most of the city. No independent test exists, so measure it yourself. Note: P2 cannot make parts. |
| **City zoo test.** The same 15-20 images (car, motorbike, shopfront, lamp post, bin, pistol, pedestrian, the bull) go through Tripo H3.1, Tripo P2, and by manual upload Meshy 7.5 and Rodin Gen-2.5, then through Forge metrics and a side-by-side sheet. | High | M | Every ranking found is a vendor or affiliate blog. The only car wheel-separation rating comes from a Meshy employee's article (Tripo v3.1 "frequently" keeps four wheels separate, Rodin "inconsistently", Meshy 6 "often merges"). |
| **Vendor version watchdog.** At start-up, compare the configured Tripo model, texture and rig versions with Tripo's published list. | High | S | Tripo retired v2.5-20250123 on 1 Dec 2026 (requests now fail with HTTP 400, code 2015). Meshy retires Meshy 7 geometry on 31 Dec 2026. **Repo check done:** Forge's defaults are H3.1 and rig v3.0-20260909, and there is no v2.5 pin in forge/spec.py. The watchdog is still worth having. |
| **Always delight textures.** Use texture v3.5 with `delight` on every generation; today it is only used in the parts path in forge/tripo_stage.py. | Medium | S | Baked-in lighting is the most common AI texture fault, and it shows badly under game lighting. |
| **Tripo Smart Segmentation trial** with a text hint such as "separate the wheels and doors from the body" (0.55 USD per model). | Medium | S | Labelled parts may beat Forge's geometric part map on cars and dressed people. Availability on Tripo's own API (not only Alibaba's) is unverified. |
| **Rig spec test.** Tripo rig v3.0 with `spec: unity` against the current route (the `unreal` spec, mapped to Humanoid) on 5 pedestrians. | Medium | S | When both engines are on, the shared generate stage rigs in the Unreal spec. With Unity only, it uses the `unity` spec from guides/profiles/engines/unity.yaml. Do the test before you switch. For people, the master skeleton (section 3.7) will come from Auto-Rig Pro anyway. |
| **Multi-vendor adapter.** Meshy as a second backend, plus a supervisor action "regenerate with another model" with a visible cost cap (0.30-0.70 USD per retry). | Medium | M | Removes single-vendor risk; a bad generation is retried elsewhere instead of going to the director. Phase 4. |
| **Tripo throughput.** Respect per-category concurrency (image generation including image-to-multiview: 1 at a time by default; H-series: 10; P-series: 5; rig: 10). Poll status in batches with `POST /v3/tasks/list` and obey Retry-After. Ask Tripo support to raise the image-generation limit. | Medium | S (in Forge Queue) | The concept step is the throughput bottleneck at 1 job at a time. |

### 3.3 Cleanup (stage 3)

| Change | Impact | Effort | Why |
|---|---|---|---|
| **Real-world scale, facing and origin check by class.** Sedan about 4.5 m long and 1.8 m wide, wheel radius 0.30-0.35 m; people 1.5-1.95 m; doors 2.1 m. Unity forward is +Z. Pivot at bottom-centre (characters, props), on the ground between the wheels (cars), or at a grid corner (kit pieces). | High | S | Section 14's "scale/facing check" (R2-5). Wrong scale breaks physics, traffic, road tools and line-ups. Note that Tripo P2 exports facing +X by default. |
| **Wheel finder and wheel swap.** Fit cylinders to find each wheel (centre, axle, radius, width), delete the AI wheel, cap the arch, and drop in a kit wheel scaled to the measurement. Reuse Forge's mirror plane to force equal radii per axle. | High | L | AI wheels are the main vehicle failure (fused, oval, wobbly). WheelForge's author measured tutorial-style setups 178 mm and 8.6° off, against 0.2 mm and 0.4° when the origins are corrected. |
| **Anatomy flags (R2-1)** on every generated human, plus a baked underwear layer on base bodies. | Medium | S | Needed for app-store age ratings. |
| **Fused-prop removal for pedestrians.** Phones and bags fused into hands, using U15 "held props" logic. | Medium | M | Generated people often hold things; you want those as sockets plus separate props. |

### 3.4 Retopo (stage 4)

| Change | Impact | Effort | Why |
|---|---|---|---|
| **Hard-surface branch.** Planar or angle-based reduction that keeps hard edges, weighted normals, forced X symmetry ("mirror the better half", with exceptions such as exhausts), straightening of near-straight feature lines, removal of unseen faces (undersides, backs against walls), and checks for no long thin triangles and under 65,535 vertices. | High | L | Quad Remesher is an organic remesher: it softens panel edges and wastes triangles on flat walls. The roadmap had this at M2/M9; bring it forward. |
| **Pass-through when the generator already delivers quads within budget** (Tripo P2): clean and mirror only. | High | S | The biggest possible speed-up for props. |
| **Tripo Retopology v3 as a supervisor fallback** for failed parts and hard-surface assets: 500-20,000 triangles or 500-10,000 quads, 0.35 / 0.40 USD. | Medium | M | A cheap rescue path. Run Forge's fit and cut checks on the result. Use it before rigging only; the docs do not say whether skin weights survive. |
| **Outfit splitter** on top of rings.py and partmap.py. Standard seam rings at the neck (phase 1), then waist, wrists and ankles (phase 2), each with a fixed vertex count; hidden skin removed; caps; garment class labels. | High | L | Turns 40 generated pedestrians into hundreds of combinations and reuses Forge's best Step 4 work. Phase 1 (neck only, for head swaps) is enough for the slice. |
| **Finish and freeze Fix selected.** FX1-FX3, including Follow crease, are done. Freeze F5-F10. | - | - | Follow crease becomes the base for tracing door and bonnet gaps on cars, so it is reused. |

### 3.5 UV (stage 5)

| Change | Impact | Effort | Why |
|---|---|---|---|
| **One material per asset for Unity.** After bake, repack all non-detachable parts into one UV space with UVPackmaster (area weighted by texel density), re-bake or resample, and write one material. Alpha or emissive parts get a second material only when needed. | High | M | Draw calls come from materials. Today a 5-part character is 5 materials and 5+ draw calls. This is R2-5 / M8 "mobile atlas", moved to the front. |
| **Kit atlas mode.** Pack 10-40 small props into one shared 2K/4K atlas at a fixed texel density and export them all pointing at one URP material. | High | L | One material for a whole street-furniture family is the biggest draw-call saving for a city. Meta's open-world sample fit all static geometry into a single 4096 atlas. |
| **Fixed-slot pedestrian atlas.** Head, torso, legs, shoes, hair and hands always occupy the same rectangle, with more pixels for the face. | High | M | Lets parts swap without repacking. Needed for the Ped Mixer (phase 2 of people). |
| **Trim-sheet and tiling UV mapper (no-bake route).** World-scale box/planar UVs onto library tiling materials; snap face strips onto trim-sheet rows; material ids come from the kit material library. | High | L | Building pieces should not be baked at all; texture memory stays flat as the city grows. |
| **Texel density by class.** Hero face about 1024 px/m, vehicles about 512, props 256-512, buildings 128-256 via tiling. Texture size follows from real size, with a warning when a 2K map is spent on a bench. | Medium | S | Forge checks density per asset (default 512 px/m) but not across the world. The roadmap already notes the bull at 2504 against a 1024 target. |
| **Lightmap UV2** with xatlas (already available through UVgami) for static assets, only if baked lighting is chosen. Otherwise the importer's "Generate Lightmap UVs" flag. | Medium | S | Needed by Baked Lit materials and lightmaps; same UVs on every LOD. |
| **PartUV.** Already exposed in Forge's UVgami panel (forge_bpy/uv.py lists the PartUV engine). Compare chart count and stretch on two characters. | Low | S | Nothing to build. |

### 3.6 Bake (stage 6)

| Change | Impact | Effort | Why |
|---|---|---|---|
| **Tint mask bake.** An RGBA region mask (R main garment or car paint, G second garment, B accent, A skin or hair), from Tripo segments or colour clusters. Albedo is neutralised in masked zones, and suggested palettes are written out. | High | M | Gives 3-4 colour variants per pedestrian and many car colours at almost no memory. Variants should be material variants, not MaterialPropertyBlock (which breaks SRP batching and GPU Resident Drawer). |
| **Vehicle masks.** Faces classified as paint, trim, glass, light, tyre, rim and chrome from the projected ID images plus colour clustering. One packed mask (paint, emissive channels for head, brake, indicators and reverse, dirt and scratch); glass split into its own material; body paint flattened so the shader can tint it; plate text and badges erased. | High | L | One car mesh gives every traffic colour, working lights and cheap damage in one material. |
| **Mask map at half size by default on mobile** (for example 1K base colour with a 512 MetallicSmoothness). | Medium | S | Arm: dropping roughness and metallic from 1024 to 512 is often invisible. |
| **Delight check.** Correlation between base-colour brightness and baked AO or up-facing normals; a high value means baked-in light. | Medium | S | Turns "looks shadowy" into a number the supervisor can act on. |
| **Retexture adapter with an A/B sheet.** Pluggable back ends that all write to Forge's own UVs: TexPro (local, 13 USD, about 1024 px, no normal map), Meshy Retexture with `enable_original_uv` (cloud, 2K/4K/8K PBR, 10-15 credits), Tripo HD texture, StableGen (free, SDXL path for commercial use). Compared on sharpness, seam colour difference and a baked-light score. | Medium | L | Tripo's 2K textures are often soft. Phase 4, after the slice. |
| **View-space upscaler.** Render 6-8 views, upscale each (Real-ESRGAN for bulk, SeedVR2 for heroes at about 12-16 GB VRAM), project back with angle-weighted blending, rebuild gutters. Base colour only. | Medium | M | Upscaling a UV atlas directly creates seam artefacts. |
| **Detail normal** blended over the baked normal (reoriented normal mapping), produced by Texture Map Maker atlas mode and baked in. | Medium | M | Adds micro detail without URP's extra Detail Inputs texture samples. |

### 3.7 Rig and skin (stage 7)

| Change | Impact | Effort | Why |
|---|---|---|---|
| **City Human master skeleton + skeleton lock.** A fixed Auto-Rig Pro configuration and bone list with Unity Humanoid names, T/A-pose rest, root bone at the origin, and 2-3 proportion classes (male, female, heavy). The export fails if the bone names, count or rest pose differ from the master. One shared Unity Avatar. | High | M | Clips, ragdoll, IK, part seams and crowd bakes are then made once for everybody. Unity still advises about 30 bones for mobile, and Forge's 75-bone warning is too loose for pedestrians. |
| **Ped mode conform.** Fit the master rig to any generated human, transfer weights onto it, export with the shared Avatar. | High | L | Without it every pedestrian is an island. |
| **Robust weight transfer for clothing** (inpainting-based, the SIGGRAPH Asia 2023 method), with skirts and coats routed to extra bones or rigid-follow. | Medium | M | Nearest-face transfer smears at armpits, the crotch and loose garments. |
| **Crowd/Generic export option**, 2 influences, bones as a blocking gate in ped mode (at most 35 at LOD0, 25 at LOD1+). | High | S | Unity: a Humanoid rig costs 30-50% more processor time than Generic. Player and story cast stay Humanoid so bought controllers and clips retarget. |
| **Pivots and sockets step for rigid parts (vehicles).** Replaces skinning: wheel axles, steering axis, door, bonnet and boot hinges, steering column; sockets for seats, door entry, exits, exhaust, lights and plates. The director confirms or flips each gizmo with one click. | High | M | Vehicles in Unity are rigid hierarchies driven by transforms, not bones. |
| **Ragdoll and hitbox export.** Capsules per bone from the Step 4 part map, joint limits from Step 8's range-of-motion envelope, mass by volume; built once per proportion class. | Medium | M | Reuses measurements Forge already takes. A GTA-like needs ragdolls from the first playable. |
| **Mobile face.** Jaw hinge from the face shape (R2-3), two lid bones, a fixed 6-viseme set (open, wide, round, closed M/B/P, F/V, smile) plus blink with fixed names, made from bones and baked to shape keys. Street pedestrians get jaw plus blink only, with no shapes at LOD1+. The ARKit 52 set is reserved for cutscene heroes. | Medium | M | Meta recommends precomputed visemes on mobile. Fixed names let a lip-sync baker drive any face. |
| **Hand pose library.** 5-6 stored poses (relaxed, fist, pistol, rifle fore-grip, steering wheel, phone) as one-frame additive clips. NPC LODs never animate fingers. | Medium | S | Fixes the "mitten hands" look when aiming and steering. |

### 3.8 Animation (Step 8 and a new stage)

| Change | Impact | Effort | Why |
|---|---|---|---|
| **Animation Bench (new stage).** Intake of FBX/BVH/GLB/NPZ, then retarget to the master skeleton, then clean (foot lock from contact detection, floor snap, loop closing by pose and velocity blend, smoothing, trim), then in-place and root-motion variants, then motion QA rows, then a preview beside the source, then director approval, then export with metadata (speed in m/s, loop, foot contacts, events, provenance). | High | XL (slice minimum: L) | This is the missing half of "game-ready". With one skeleton, every clip is done once for the whole city. First probe whether Auto-Rig Pro's Remap operators can be scripted (undocumented); if not, write a direct bone-map retarget for humanoids. |
| **Game pose pack check.** 20-30 poses from the real clips (seated driving, two-hand aim, deep crouch, overhead reach, sprint extreme, cower, ragdoll limits) run through the existing per-frame skin checks. | High | S | Tests the rig on what the game actually plays; the checks already exist. |
| **Motion metrics.** Foot slide (cm), floor penetration, loop pop, root drift, speed, jitter and hand-through-body, each with clamped supervisor knobs (foot-lock strength, smoothing, loop-blend frames). | High | M | Bought and AI clips arrive with these faults. |
| **Root motion rules by clip category**, with Unity import settings generated automatically. | High | M | Unity Humanoid recomputes the root from the body's centre, so results differ from Blender unless set on purpose. |
| **Posture and variety generator.** Additive slouch, proud, heavy, hurried and limp layers; stride and speed scaling; breathing as an additive clip (R2-5). | Medium | S | Varied crowds from a handful of one-pose clips. |
| **Clip library dashboard.** Every needed clip by status (missing, sourced, cleaned, approved, in Unity), with source, licence, size and a "what to film next" list. | Medium | S | Coverage at a glance for a non-animator, and licence provenance enforced (Mixamo forbids redistributing raw files and ML training; Cascadeur and DeepMotion free tiers are non-commercial). |

### 3.9 LODs (stage 8)

| Change | Impact | Effort | Why |
|---|---|---|---|
| **Switch distances.** LODGroup screen-height thresholds computed from real size and the "keep triangles above about 10 pixels" rule, written to the manifest. | High | M | Today Unity's default distances apply. |
| **Chains per asset type.** Vehicles and buildings: 4 levels + cull. Small props: 2 + cull, and no LODs at all under about 300 triangles. Skinned: 3 levels, then a VAT tier (later). | High | M | Android/Arm guidance: halve triangles per level and do not LOD simple objects. Forge's 1 / 0.4 / 0.15 fits characters. |
| **Skinned LODs with bone removal.** LOD1 drops finger, face, toe and twist bones and uses 2 influences; the lowest LOD uses BaseMap only. Moved from M10 to now. | High | M | Unity's automatic Mesh LOD ignores skin weights and still skins LOD0, so only Forge can do this. |
| **Material LOD.** The last LOD drops the normal map and switches to Simple Lit or Baked Lit with a smaller texture. | Medium | M | Distance cost is shader cost as much as triangles. |
| **Vehicle LOD rules.** LOD1 drops interior and underbody; LOD2 has 6-8 sided wheels, opaque glass and doors merged into the body; LOD3 is a 150-300 triangle shell; plus a separate shadow proxy. | Medium | M | Traffic is mostly seen at LOD2-3. |
| **Mesh LOD flag** for static props (Unity 6.2+), as an option. Never combine it with a LODGroup on one object. | Low | S | Trial in Phase 4. Static batching and GPU instancing always draw LOD0 with Mesh LOD. |

### 3.10 Metrics, previews and review (stages 9-11)

| Change | Impact | Effort | Why |
|---|---|---|---|
| **Cost card per asset** in metrics and REVIEW.md: draw calls (materials x LODs), ASTC megabytes with mips per map, bones and influences per LOD, collider shapes, vertices under 65,535, and pass/fail per tier. | High | S | Turns this report's budgets into gates the director can read. |
| **New budget tiers.** Add `ped_street` (3-5k, 1K/512, at most 35 bones) and `ped_crowd` (600-1,000, 256-512, at most 25 bones). Change the vehicle mobile row from 20k / 8k / 3k to about 12k / 4k / 2k. Per-tier texture caps: hero 10 MB, standard 3 MB, background 0.6 MB (proposed). | High | S | Current tiers were set for single characters, not a crowded street. |
| **Batch line-up review sheets.** Pedestrians side by side at phone distance (5, 20 and 50 m, silhouettes, tints, LOD switches); props at true scale next to a 1.8 m figure; one review per batch of 20-50. | High | S-M | 100 pedestrians at two checkpoints each would be 200 manual reviews. |
| **Kit-level report.** Texel density, albedo and roughness histograms; total triangles, materials and memory against a district budget. | Medium | M | Per-asset QA cannot catch a district drifting in style or over budget. |
| **Vehicle checks.** Axle origin error under 1 mm, axle tilt under 0.5°, equal radius per axle within 1%, at most 3 materials, hull at most 255 triangles. | Medium | M | These come from WheelForge's measurements and Unity's convex collider limit. |
| **Unity render beside the Blender render** in the review (from the Forge Gate). | High | (in Gate) | Shows what will actually ship. |

### 3.11 Export (stage 12)

| Change | Impact | Effort | Why |
|---|---|---|---|
| **forge_manifest.json v1 + naming.py + deterministic .meta GUIDs.** The manifest records asset id, category, class (skinned, static or vehicle), tier, real height, forward/up, triangles, vertices and screen heights per LOD, materials and their maps with colour space, avatar type, bone count, sockets, colliders, Addressables group and labels, district, content hash, Forge version, Tripo task ids and licence/provenance. Category prefixes: `ch_`, `veh_`, `prop_`, `wpn_`, `bld_`, `env_`. Unity file ids (GUIDs) are derived from asset id + file role, so re-exports keep every scene reference. | High | M | Everything else (importer, Gate, Board, Queue) reads only this file. A re-export that creates new GUIDs silently breaks every scene that uses the asset. |
| **Collision stage.** Box, capsule or sphere first; else one convex hull under 255 triangles; else 2-8 CoACD hulls; simplified non-convex meshes only for static buildings. Exported as `_COL_n` meshes with manifest entries; the importer turns them into colliders and strips their renderers. | High | M | Forge exports no collision. Render meshes must never be used as colliders on mobile; a shipped mobile open world found thousands of static colliders cost milliseconds per streamed tile. |
| **Vehicles as rigid hierarchies.** body, wheel_fl/fr/rl/rr, door_fl and so on, bonnet, boot, glass and light objects named for the traffic system (BlinkersLeft, BlinkersRight, FrontLights, RearLights, ReverseLights, StopLights). No armature for Unity. | High | M | Unity drives wheels by transforms, and rigid MeshRenderers batch. This matches Gley's prefab contract. |
| **Device tiers and shader profiles in unity.yaml.** Low, mid and high tiers. Unity Lit for hero characters and vehicles; Simple Lit (no metallic input, so it needs a specular/smoothness pack) for dynamic props and pedestrians; Baked Lit for static world geometry. Plus a no-normal-map variant for the low tier. | High | M | Unity 6.6 manual: "On lower-end mobile platforms, use the Baked Lit shader for static objects and the Simple Lit shader for dynamic objects." |
| **Static flags, shadow casting per LOD and Addressables labels** in the manifest. Small props and far LODs cast no shadow. | Medium | S | Shadows add draw calls. Labels map to streaming groups and Play Asset Delivery packs. |
| **Small GLB per asset for review** in the Forge Board. | Low | S | Unity's glTF importer is not suitable for the main path (no Mecanim clip setup, Humanoid not covered), so FBX stays the delivery format. |

### 3.12 Supervisor
- Map each engine_report issue to a clamped action (rules are simple; effort M):
  - wrong scale or axis: `export_fix_axes`
  - bone influences reduced: `skin_limit_influences`
  - texture over budget: `export_downsize_texture`
  - too many materials: `uv_merge_atlas`
  - more than 65,535 vertices: `retopo_lower_budget`
- Add vehicle and static rule sets once those stages exist ("wheels fused: rerun with segmentation hint"; "asymmetric: mirror the better half"; "hull too heavy: lower hull triangles"). Effort M.
- Add a car, a street prop, a building piece and a dressed pedestrian to the fixture set now. Effort S. The first city assets would otherwise hit untested paths.

### 3.13 What to STOP or pause

**Stop now**
- **Processing every asset for Unreal.** Set the default `engines` in forge/spec.py (and the guides) to `["unity"]`. This roughly halves Blender stage time per asset. Keep the engine abstraction in the code; do not delete it.
- **Unreal-only work:** DirectX normal maps, ORM packing, `SK_`/`SM_` naming, AAA 80k tiers and 8 influences, Chaos vehicle wheel bones, the Lyra retarget fixture, the UE physics plugin, UE groom, and the Unreal half of R2-4. Any AAA-only items in M11+ (correctives, wrinkle maps, translucency classes) stay paused unless the art style needs them.

**Pause until after the slice (creature-specific)**
- WP13-WP15 (four-legged guided mode and estimator, bird, snake, extra arms)
- R2-2 shoulder girdle
- hooves and foot-roll pivots
- U16 wedge plug (wings, fins)
- U19 lift-off pads
- WP16 local AI read of the concept
- R1 structure research line
- M6 fur and mane cards
- WP8 ear and tail chains (keep the bull's 5x ear-stretch fix only as a regression test if creatures stay in the game)
- Face kit FK6-FK12
- Fix selected F5-F10
- Detail paint DP2-DP3

**Keep a small creature lane alive** for 1-3 city animals later. Creatures are Forge's strength and can give the game a signature: stray dogs, pigeons, a zoo mission.

### 3.14 How this changes the existing plan

| Plan item | New status | Reason |
|---|---|---|
| Fix selected FX1-FX3 | Done (per task list); keep | Follow crease is reused for car panel gaps and mouth corners |
| Fix selected F5-F10 | Pause | Not on the slice's path |
| Face kit FK-A to FK-C | Reshape into the "mobile face" (jaw hinge + lids + 6 visemes + blink with fixed names); mouth interior, teeth and tongue only for player and story cast; Phase 2-3, after the bridge | A street full of pedestrians needs jaw + blink, not mouth bags |
| Face kit FK6-FK12 | Pause | Hero-creature detail |
| Detail paint DP1 | Keep only the "unpainted = today" safety test | Protects current output |
| Detail paint DP2-DP3 | Pause | Hero-quality tuning; not a mobile blocker |
| U0-U4, U6, U10, U11 (Step 4 machine, part map) | Keep | The outfit splitter, hidden-skin removal and cut verdicts are built on rings.py and partmap.py |
| U14 "ledger travels / export manifest" | Merge into forge_manifest.json v1 (Phase 1) | One manifest, not two |
| U15 held props | Keep, re-aimed at props fused into pedestrians' hands | Generated people hold phones and bags |
| U17-U19 | Pause | Creature and armour cases |
| WP0 (ARP probe), WP6 (ARP limbs + export type), WP7 (Step 8 card), WP9 (joint checks), WP11 (props as sockets), WP12 (failures point to a joint), WP17 (acceptance) | Keep, re-aimed at the City Human skeleton and its 2-3 proportion classes | These are the humanoid core |
| WP1-WP5, WP10 | Keep only the parts the master skeleton fit needs | Measurements and facing still matter for conform |
| WP8, WP13-WP16 | Pause | Creature chains and estimators |
| R2-1 anatomy flags | Phase 2 (S) | App-store ratings for humans |
| R2-2 shoulder girdle | Pause | Quadrupeds |
| R2-3 jaw hinge | Phase 2, as part of the mobile face | Jaw-bone visemes |
| R2-4 engine import check | **Phase 1, top priority, Unity only** (Forge Gate) | Unanimous across the researchers |
| R2-5 mobile atlas | **Phase 1** | Draw calls |
| R2-5 scale/facing/origin check | **Phase 1** | Physics, traffic and road tools depend on it |
| R2-5 save points and crash-safe resume | Phase 1-2 (needed by Forge Queue) | Overnight batches |
| R2-5 vehicle data | **Phase 2**, expanded into the vehicle manifest | Cars are the most-seen asset in the genre |
| R2-5 breathing | Additive clip in the Animation Bench (S) | Cheap and adds life |
| R2-5 hooves | Pause | Creatures |
| Roadmap M8 (mobile materials, tint masks, atlas), M9 vehicle data / collision / lightmap UV, M10 Unity import / skinned LODs / ragdoll / avatar / starter animations, M11 crowds VAT/BAT and impostors | Pull forward into Phases 1-4 as listed in section 8 | These are the GTA-like critical path |

---

## 4. New Forge asset types and tools to build

### A. The bridge to Unity (Phase 1, do first)

| Tool | What | Why | Effort |
|---|---|---|---|
| **forge_manifest.json + naming.py + deterministic .meta writer** | Versioned sidecar schema (section 3.11), naming rules, stable GUIDs | Single source of truth and stable identity for hundreds of re-exported assets | M |
| **Forge Unity Importer (UPM package)** | An AssetPostprocessor that only acts on folders with a manifest. It sets ModelImporter options (scale 1, bake axis conversion, 16-bit index, Read/Write off, mesh compression, Humanoid or Generic avatar, material import off). It sets texture options (sRGB off for masks, normal map type, max size per tier, ASTC per map and platform: 6x6 colour, 5x5 or 4x4 normal, 6x6-8x8 mask, mip streaming on). It builds the URP material from 2-3 master shaders, the prefab (LODGroup with computed distances, colliders from `_COL`, sockets), static and shadow flags, a ForgeAsset ScriptableObject and the Addressables entry and labels. Vehicle module: Rigidbody, WheelColliders (raised by half the suspension distance), hull collider, light objects, plate quads, and adapters for Gley traffic and the chosen car controller. Pedestrian module: shared Avatar template and a PedDefinition. Presets hold the human-editable defaults. | Removes all per-asset clicking and guarantees the mobile and GPU Resident Drawer rules (one shared DOTS-instancing shader, no MaterialPropertyBlock, Mesh Renderer only for statics) | L |
| **Forge Gate (engine import check, R2-4)** | A small pinned Unity project (same version, URP asset and importer as the game, because Unity allows one instance per project). Forge runs `Unity.exe -batchmode -projectPath ForgeGate -executeMethod Forge.Gate.Run -forgeBundle <dir> -logFile <log> -quit` without `-nographics` so it can render. It writes engine_report.json and exits with 0, 1 or 2 (pass, fail, crash). It runs 13 checks (list below), plus a fixture set (humanoid, bull, vehicle, prop, building) that runs before any Unity or Forge upgrade. | Blender cannot see what Unity actually does at import: dropped influences, axis conversion, compression, magenta materials | L |
| **Master shader set (URP, SRP-Batcher compatible)** | Character/Vehicle (Lit, RGBA tint mask, emissive channels, dirt and wreck blend); Prop (Simple Lit, tint); World (Baked Lit or Simple Lit, tiling or texture array, vertex-colour tint and dirt) | Every Forge asset lands on one of three shaders, so shader variants stay few and batching works. A developer writes it once. | M |
| **Cost card + scene budget calculator** | Per-asset card (section 3.10). The calculator takes a phone class and a typical street (N pedestrians, cars, props, buildings) and derives per-category budgets for the Forge mobile table. | Budgets come from the frame down, not from one character up | S + S |
| **Device benchmark harness / Asset Zoo** | A Unity scene with a fixed walk-and-drive route (pattern of Meta's BenchmarkWalker) that logs frame time, batches, SetPass calls, triangles, memory and thermal state on 3 reference phones. It also runs as a Firebase Test Lab game loop. A weekly "asset zoo" build spawns the week's assets. | The only honest test of mobile budgets; no public GTA-mobile or Genshin-mobile numbers exist to copy | M |
| **Library rules as nightly tests** | EditMode tests + Unity Project Auditor in batch mode over the whole project, with a one-page plain-words report | Catches hand-made drift: texture sizes, wrong shaders, shader variant growth | S |

The 13 Gate checks:
1. The import log is clean (no "bone influences reduced", "degenerate tangents" or "no avatar" warnings).
2. Height within 2% of the manifest; root scale 1; root rotation identity.
3. A front marker lies on +Z and up is +Y.
4. Pivot at bottom-centre (minimum y within 1 cm of 0).
5. Triangles and vertices per LOD match the manifest within 1%; no mesh over 65,535 vertices; sub-mesh count equals the expected material count.
6. LODGroup has the right count and screen heights.
7. Bone count, at most 4 influences, and when requested Avatar `isValid` and `isHuman` with the required bones mapped; sockets present.
8. One clip sampled at 3 poses; skinned bounds stay within 1.5x the rest bounds.
9. The shader is a studio master shader, maps are assigned, nothing is magenta, and linear flags are correct.
10. ASTC per platform, size within the tier cap, mipmaps on, runtime memory under budget.
11. Convex colliders of at most 255 faces where the class needs them.
12. A lit render compared with the Blender preview (catches a flipped normal-map green channel).
13. Turntable, LOD strip and pose strip rendered for the review.

### B. Static city content

| Tool | What | Why | Effort |
|---|---|---|---|
| **Static fast lane ("prop factory")** | A batch mode for prop, weapon and environment types: a folder of images or a CSV of prompts goes through Tripo P2 / smart low-poly, cleanup, hard-surface reduce or pass-through, kit-atlas UV, bake, LODs, collision and export. The supervisor retries, there is one contact-sheet review per batch, and assets auto-approve when every number is green. Target: under 10 minutes of machine time and zero director clicks after concept approval. | A city needs hundreds of props; the character-grade, checkpointed path cannot produce them | L |
| **Kit atlas packer** | Repacks N finished assets into one shared texture set at a fixed texel density with UVPackmaster (already owned), rewrites UVs, binds one URP material, and reports atlas fill | Pushes static geometry toward one material per district | L |
| **Modular building kit builder** | The director picks a district style from Nano Banana concept sheets. The tool lays out a standard piece list (wall, window wall, door, corner, cornice, roof edge, shopfront, balcony, fire escape) on a fixed grid (for example 4 m x 3 m), maps them onto trim sheets plus 2-3 tiling materials, adds vertex-colour tint and dirt and instancing-friendly pivots, and exports the kit plus a Buildify/SkyscrapX-compatible collection so buildings can be generated from footprints. Tripo is used only for ornaments, rooftop clutter and signage props. | Buildings are about 80% of what the player sees; image-to-3D of a whole building gives a fused blob with baked windows and no sharing | XL |
| **Trim-sheet and tiling UV mapper** | Section 3.5 | Texture a building without a bake | L |
| **HLOD block baker + impostor baker (Blender)** | Merges a block's or cell's far LODs into one mesh (under 65,535 vertices) with one small baked atlas. Box-like building proxies (under about 100 triangles) with the facade baked into a shared "far city" atlas. Octahedral impostors for the landmark and trees, or Amplify Impostors in Unity. | Distant city must be a handful of draw calls (Unity Labs: HLOD cut a city test from 1,487 to 6 draw calls). Unity's HLOD tools are stale, and Forge already owns bake and atlas code. | L |
| **Facade, signage and decal atlas maker** | Nano Banana generates shop signs, billboards, posters, graffiti, road markings and traffic signs into one alpha atlas, placed as mesh quads snapped to surfaces. It also makes room atlases or cubemaps for an interior-mapping window shader. | Signage and lit windows make a generic city read as a specific place. This is pure image work the director can drive, and it avoids the URP decal pass (which Unity says to minimise on mobile). | M |
| **City material library** | 20-30 tiling materials for the slice (40-80 for the game) plus 2-3 trim sheets, at a fixed real-world scale, with a Unity material preset, optionally as Texture2DArrays (test ASTC arrays on device first) | Memory stays flat as the city grows | S (batch) - L (full) |
| **Interior-mapping window shader** | Buy HoloInterior (URP, mobile mode) or write a one-day Shader Graph version. Ground-floor shopfronts only on low-end phones; elsewhere a flat lit-window texture with an emission mask. | Big visual return for almost no triangles | S |
| **Unity city cell builder and streamer** | An editor tool that cuts the world into grid cells saved as addressable scenes at near, mid and far detail, plus a runtime loader (Meta's pattern: far levels load first, at most 4 async operations per frame, 1 mesh unload per frame, recalculate only after the camera moves 1 m, show the parent LOD until children load) | Streaming is unavoidable for an open world on phones; script it from day one. The shipped mobile case study said its 1 km tiles should have been smaller. | L (Phase 4; the slice fits in memory without it) |

### C. Vehicles

| Tool | What | Why | Effort |
|---|---|---|---|
| **Vehicle preflight images** | Section 3.1 | The cheapest fix in the whole chain | S |
| **Wheel finder and wheel swap** | Section 3.3 | Perfect cylinders on exact axles; every wheel in the game batches on one material | L |
| **Wheel kit** | 8-12 tyre and rim styles (city, sport, off-road, truck, later bike), each with 16/10/6-sided LODs on one atlas | One-time work that removes wheel modelling forever | M |
| **Panel, glass and light splitter** | Labels faces from projected ID images plus colour; traces door, bonnet and boot gaps with Follow crease; cuts chosen panels off with capped edges and hinge pivots | Detachable doors, a glass material, emissive lights and a paint mask in one pass; nothing off the shelf does this on AI meshes | XL (slice: glass, lights and paint mask only, L) |
| **Hard-surface retopo branch** | Section 3.4 | Straight lines and exact symmetry | L |
| **Pivots and sockets step** | Section 3.7, plus a motion check: spin each wheel 360°, steer ±35°, open doors 70°, flag intersections | Replaces Auto-Rig Pro and animation checks for vehicles | M |
| **Vehicle manifest section** | Per wheel: centre, axle, radius, width, steer and drive flags, suspension travel. Per vehicle: mass from size class, low and slightly forward centre of mass, wheelbase, track, seat/door/exit sockets, hinge axes, light positions, exhaust, hull file, class, handling preset, seat-height class (low, normal, high, bike). | One source of truth for physics, traffic and enter/exit animation | S |
| **Collision hull maker** | Body hull under 255 triangles (aim for 60-120) lifted clear of the road; CoACD 2-4 hulls for trucks, buses and boats; a box set for traffic | Unity does not allow concave colliders on moving bodies | S |
| **Vehicle mask bakes + URP vehicle shader** | Section 3.6; ships with a palette of 8-16 colour material variants | Colours, working lights and cheap damage in one material | M |
| **Headless Unity drive test** | Batch mode: drop the car, drive 30-50 m, steer and brake; report wheel offset, axle lean, hop, pull, ride height, triangles, materials and batches. Results go back to the QA gate. | The difference between "a mesh" and "a car that drives"; WheelForge's "Check" is the model | M |
| **Vehicle LOD and proxy builder** | Section 3.9 | Traffic frame rate | M |
| **Interior proxy kit** | Shared low interiors (2-seat, 4-seat, van, truck cab) fitted to the cabin volume, with steering-wheel pivot and seat sockets | AI gives no usable interior | M |
| **Plate and badge system** | Removes AI text before bake; plate quads on sockets with a shared plate atlas (random per traffic car); fictional make badges from a decal sheet | Legal safety and clean text | S |
| **Variant and fleet batch** | One base car gives taxi, police, ambulance and delivery versions through attachment kits (light bar, taxi sign, roof rack, spoiler) and livery sets, sharing mesh, hull and vehicle data; batch runs overnight | 30-60 vehicles without new generations | M |
| **Damage kit (later)** | Tier 1 for all cars: dirt and scratch mask plus a burnt-wreck material. Tier 2 for drivable cars: detachable doors, bonnet, boot and bumpers with hinge and break data and capped inner faces. Tier 3 for the player car only: vertex deformation on LOD0. | GTA-style damage at mobile cost; vertex deformation cost scales with vertex count | L |
| **Sub-type templates (later)** | Bike (2 wheels, fork axis, lean, rider sockets), boat (waterline, 4-8 float points, propeller, rudder), helicopter (rotor hubs, skids), plane (propeller, flaps, gear) | Reuses the same pivot, socket and manifest tools | L |

### D. People

| Tool | What | Why | Effort |
|---|---|---|---|
| **City Human rig template + skeleton lock** | Section 3.7 | Prerequisite for shared clips, ragdoll and crowd bakes | M |
| **A-pose gate** | Section 3.1 | Stops paying for models that cannot be rigged or split | S |
| **Ped mode conform** | Section 3.7 | Every pedestrian on one Avatar | L |
| **Tint mask baker** | Section 3.6; also exported by Texture Map Maker | 30-40 looks from 8-12 bases | M |
| **Outfit splitter** | Section 3.4 | Hundreds of combinations later | L |
| **Fixed-slot pedestrian atlas packer** | Section 3.5 | Swappable parts without repacking | M |
| **Ped Mixer** | A recipe-driven combiner of body type, head, hair, top, bottom, shoes and tint, with rules (district, wealth, weather, gang colours). Outputs one skinned mesh and one atlas per pedestrian, either in a Blender batch or as a Unity tool. UMA 2 or Synty Sidekick can stand in while it is built. | The crowd-variety machine | L |
| **Hair cap and card tool** | An opaque hair cap (300-800 triangles) plus a few alpha-tested edge cards with their own tint channel; 10-15 shared styles; try Keratin (about 20 USD) for the card atlas first | Hair is the strongest variety signal after clothing colour; shells and blended alpha are too costly on phones | M |
| **Body-type refit** | Refits one outfit across the 4-6 base bodies (male/female x slim, average, heavy, with height by uniform scale 0.92-1.08) and re-transfers weights | Multiplies outfits by body types | M |
| **Ped batch mode + line-up sheet** | A recipe file (archetype, gender, body type, district, outfit prompt) drives N pedestrians from concept to export, with one line-up review per batch | Director time | S-M |
| **Crowd baker (bone-matrix texture)** | Bakes the pedestrian clip set once per proportion class into one bone-matrix texture; writes 2-influence bone indices and weights into spare UVs at LOD1+; ships a URP Shader Graph subgraph and a small instanced crowd renderer with per-instance clip, time offset and speed | Unity's own guidance (Aug 2026): skinned meshes with Animator handle "a few dozen" characters; baked animation plus instancing handles thousands. With a shared skeleton the bake is a one-time cost. | L (Phase 4; GPU Instancer Pro Crowd Animations is the bought shortcut) |
| **Viseme baker** | Takes ElevenLabs audio plus its character-level timestamps, maps letters to the 6-viseme set with smoothing and loudness for jaw amount, and writes a tiny curve asset per line (jaw, shapes, blinks, head nods) | Lip sync with zero runtime audio analysis; thousands of barks | M |

### E. Animation, audio and production

| Tool | What | Why | Effort |
|---|---|---|---|
| **Animation Bench** | Section 3.8 | The clip library | XL |
| **Vehicle interaction kit** | Door handle, seat, wheel-grip and exit sockets; a check that seats the master human in each car and reports head and knee clipping; a clip family per seat-height class with door-grab frames for Unity target matching; hand IK targets on the wheel | Getting in and out of cars is the genre's defining action and the place where the character and vehicle pipelines must agree | L |
| **SOMA bridge (Kimodo + GEM-X)** | Converter from NVIDIA's 77-joint SOMA output (NPZ) to the master skeleton as BVH/FBX, with front-ends "type a prompt + draw a path" (Kimodo) and "drop a phone video" (GEM-X) | Two local, private, no-fee motion sources that fit the 16 GB card (Kimodo under 3 GB with the text encoder on the CPU) and avoid the non-commercial SMPL body-model trap. **Read the NVIDIA Open Model License first.** GEM-X's renderer is Linux-only, so Windows may need WSL. | M (Phase 4) |
| **Voice and bark batch pipeline** | Reads the dialogue script (one row per line id with character and emotion), calls ElevenLabs once per line with a saved voice per character, normalises loudness, names files by line id, bakes viseme data and imports into Unity; reruns only changed lines | Thousands of short lines cannot be made by hand in a web page | M |
| **Radio station builder** | Songs from Eleven Music (3 s to 5 min), DJ links and fake ads by speech, jingles by sound effects, assembled into one long compressed stream per station with a cue sheet so play starts at a time-of-day offset | Radio is a genre signature that normally needs licensed music; one file per station keeps memory low | M |
| **Forge Queue** | SQLite job table with states per stage, resumable. Cloud lane respects Tripo concurrency, a monthly credit cap and a per-asset retry cap, and estimates cost before a batch. One "GPU token" so only one of Cycles bake, FLUX texturing or the vision LLM runs at a time on 16 GB. CPU workers for headless Blender stages. Night mode leaves a morning review list. | 10-30 assets per night on the one PC without overspending or running out of video memory | L |
| **Forge Board** | A local web page: assets by state, Blender and Unity renders side by side, a GLB spin view (model-viewer), numbers against budget in plain words, Approve / Redo with note / Reject keys, a batch concept grid, and a weekly cost and throughput summary. Verdicts feed the training recorder. | At volume the director is the bottleneck | L |
| **Generator bake-off harness** | Section 3.2 | Evidence before choosing a route per asset type | M |
| **Content budget dashboard** | Sums per-asset size estimates by district and delivery pack and compares them with store limits and your own first-install target | Stops the build growing past limits unnoticed | S |

### F. Game-side tools to build (nothing reliable exists to buy)
- **Wanted and police system (L).** Crime events raise heat on 1-5 levels under your own name and icon. Spawners place patrol cars and officers ahead of the player. Search state with last-seen position and cooldown. Pursuit driving through the Gley traffic API. Gley states that chase AI is not included.
- **Mission framework template (L).** Trigger, objectives (go to, steal car, lose police, eliminate, deliver), fail conditions, checkpoints, rewards, save hooks and map blips. Authored as data or in the dialogue tool so the director can write missions. 8-10 reusable objective types.
- **Minimap and map baker (M).** Renders the city top-down into tiles plus a road mask, writes icon positions, and draws GPS routes from the traffic waypoint graph. A second live camera can cost up to 1 ms on low-end phones.

---

## 5. Texture Map Maker: exactly what to add, and how it plugs into Forge

**The core problem.** Every pass wraps (REPEAT). That is right for tiling city materials, which are half of the game, but wrong on a model's UV atlas, where it bleeds across islands and gutters.

**Additions, in build order**

1. **Atlas mode (L).**
   - Island-mask input: a PNG from Forge's existing per-texel island map in bake.py, plus Forge's part-ID map.
   - CLAMP sampling.
   - Mask-normalised blur pyramid, so no pass mixes pixels from another island.
   - Gutter padding and dilation after every map: 8-16 px at 2K, scaled with the mip count.
   - Per-island tangent handling for normals.
   - A "blend over baked normal" input using reoriented normal mapping, with a strength slider.
   - Metal and roughness picks per island or per part ID.
   - A seam check view that lights the model across seams.
2. **Tint mask export (M).** Uses the existing "pick up to 4 colours" logic to write an RGBA region mask and a neutralised albedo for pedestrians, cars and shopfronts.
3. **Vehicle packed mask (S, once atlas mode exists).** Paint, emissive channels, dirt and glass from picked colours.
4. **Unity mobile preset (S).**
   - AO multiplied into BaseMap.
   - MetallicSmoothness one size smaller than the base map.
   - An optional specular/smoothness pack for Simple Lit.
   - OpenGL normal.
   - 512 or 1K default size.
   - An albedo range check that flags pixels outside a sane PBR range.
5. **ASTC preview and size readout (M).** Show the real compressed look and megabytes at 4x4, 5x5, 6x6 and 8x8. Arm's astcenc is open source (Apache-2.0). A ready WebAssembly build is unverified; the fallback is for Forge to run the astcenc command line and send the preview back.
6. **Headless command line (M).** A Node command that runs a settings JSON over a folder, so Forge can call it per asset inside the supervisor loop.
7. **Trim-sheet mode (M).**
   - Compose a sheet from strips: brick course, concrete band, metal frame, window frame, kerb, gutter, pipe.
   - Each row wraps in X and clamps in Y.
   - Height, normal, roughness and metallic per strip, with bevel and edge-wear profiles.
   - Exports the strip layout as JSON, so Forge's UV mapper can snap faces to rows.
8. **City material library batch (S).**
   - A Nano Banana tile image becomes a seamless, delit 512/1K material set.
   - It carries real-world tiling size metadata (256-512 px per metre).
   - It can export Texture2DArray-ready sets (test ASTC arrays on device first).
   - Covers asphalt, concrete, brick, plaster, metal shutter, glass, kerb and roof.
9. **Manifest snippet (S).** Material id, map roles, colour space and tiling size in metres, so the same Forge Unity Importer builds tiling materials and a material-library ScriptableObject.

**How it plugs in**
- **Model route:**
  1. Forge bake writes base colour, normal, the island mask and the part-ID map.
  2. The Texture Map Maker command line in atlas mode adds detail normal, tint mask and per-ID roughness and metal.
  3. Forge export packs the maps per the Unity profile and writes the manifest.
  4. The Forge Unity Importer builds the material.
- **City route:**
  1. Texture Map Maker produces the library (tiling materials, trim sheets and their JSON layout).
  2. Forge's trim/tiling UV mapper assigns building faces to library material ids.
  3. The importer builds one shared material per library entry.

**Related tools**
- **TextureCraft** (MIT or Apache-2.0, very active, with a command line and an MCP server, but no 0.1.0 release yet). Try it now as the future layer stack (wear, dirt, decals) instead of building one. Pin a commit and do not depend on it yet.
- **MaterialCraft:** watch it.
- **Ubisoft CHORD:** only a quality yardstick, because its licence is research-only.

---

## 6. Third-party tools and assets

Prices are list prices with sale prices where seen (December 2026). "Asset Store EULA" means the Unity Asset Store licence, which is per seat. Check each store page before buying.

### Adopt now

| Tool | Cost | Licence | Local / cloud | Gap it closes |
|---|---|---|---|---|
| Unity 6.3 LTS + URP (Forward+, SRP Batcher, Addressables 2.x + Addressables for Android, Mipmap Streaming, Adaptive Performance 5.1, Cinemachine 3, Input System on-screen controls, Animation Rigging, Test Framework) | Free (Personal under 200k USD revenue and funding; Pro 2,310 USD per seat per year above that) | Unity | Local | Engine baseline. 6.3 LTS was released Dec 2025 with support to Dec 2027; stay on it for the slice. |
| Gley Mobile Traffic System v3 (3.6.8, 26 Nov 2026) | 129 USD (64.50 on sale) | Asset Store EULA | Local | Traffic built for mobile: pooled cars, traffic lights, lane changes, vehicle lights and engine sound, full source. Defines the car prefab contract Forge exports to. |
| EasyRoads3D Pro v3 (v3.2.4f5, Jun 2026) | 45 USD (22.50) | Asset Store EULA | Local | Roads, junctions, kerbs and roadside objects; Unity 6 / URP 17 stated |
| Mesh Baker (v3.40.x, 2026) | 79 USD (39.50) | Asset Store EULA | Local | Atlas and merge for bought or mixed assets; interim HLOD cells |
| Dialogue System for Unity (2.3.5, 25 Nov 2026) | 95 USD (47.50) | Asset Store EULA | Local | Dialogue, barks, quest log, cutscene sequencer and save in one; imports Yarn, Ink and Twine |
| Easy Save 3 | 59 USD (29.50) | Asset Store EULA | Local | Save and load |
| Invector Third Person Shooter Template (3.2.0, 13 Nov 2026) | 89.99 USD (44.99) | Asset Store EULA | Local | Player on foot: movement, shooting, melee, inventory, ragdoll, simple AI, mobile controls. Pick this or Game Creator 2, not both. |
| Realistic Car Controller Pro (v3.5.1 LTS, Oct 2026) | 50 USD (25) | Asset Store EULA | Local | Drivable player car. The most widely used controller in mobile Unity games; its damage, lights and mobile-input features were not confirmed. |
| Auto-Rig Pro 3.79, UVPackmaster 4, UVgami, Quad Remesher (owned) | Owned | Commercial | Local | Master skeleton, atlases, UV |
| CoACD | Free | MIT or Apache-2.0 (check the repo LICENSE) | Local, Python | Collision stage |
| Cascadeur Indie | 19 USD/month or 96 USD/year (revenue under 100k); Pro 49 USD/month or 396 USD/year | Commercial | Local | Cleanup and authoring of clips nobody sells (car entry per seat height, vaults, get-ups) |
| Quaternius Universal Animation Library 1 and 2 (about 250 clips) | Free | CC0 | Local | Fully redistributable starter clips and test poses |
| Mixamo | Free | Adobe terms: no raw redistribution, no ML training | Cloud | Standard locomotion and combat clips (manual download, no API) |
| Tripo (connected): H3.1, rig v3.0, retarget presets, segmentation and completion | 0.10-0.50 USD per task | Paid plan: commercial | Cloud | Characters, rigs and a first clip set. The old v1.0 biped rig has 101 presets (phone call, hit reactions, sit, swim) but they need the old rig. |
| ElevenLabs (connected): speech, voice design, sound effects, music | Starter 6 USD / Creator 22 / Pro 99 per month | Commercial from Starter; read the music terms per plan | Cloud | Voices, barks, radio, sound effects (40 credits per second, clips up to 30 s). Pin model ids: SFX v2 is removed 1 Mar 2027 and music_v1 on 31 Jan 2027. |
| Nano Banana (connected) | Existing | Existing | Cloud | Pose and vehicle preflight, ID masks, facades, signs, tile sources |
| Arm astcenc | Free | Apache-2.0 | Local | ASTC preview in Forge and Texture Map Maker |
| Real-ESRGAN | Free | BSD-3 (check); community models vary | Local | Bulk base-colour upscale |
| Unity Version Control (UVCS) | Free to 25 GB per organisation plus 100 GB egress; no per-seat charge since 1 Mar 2026 | Commercial | Cloud | Version control for the Unity project, with file locking. Access is blocked the moment a free limit is passed without a card on file. |
| Firebase Test Lab | Free 30 min/day on physical phones, then 5 USD per device hour | Service | Cloud | Nightly benchmark on phones you do not own |
| Google model-viewer | Free | Apache-2.0 | Local web | Spin view in the Forge Board |

### Try (time-boxed tests)

| Tool | Cost | Licence | Local / cloud | Gap / note |
|---|---|---|---|---|
| Tripo P2 / P1 | 0.20-0.30 USD (official table) or 100 credits (third parties); check the console | Commercial | Cloud | Props without retopo. Quality on cars and characters is untested. |
| Tripo Retopology v3, Smart UV, Smart Segmentation | 0.35-0.40, 0.20, 0.55-0.85 USD | Commercial | Cloud | Retopo fallback; labelled parts |
| Meshy 7.5 + Retexture API + rigging | Pro 12 USD/month yearly for 1,000 credits; retexture 10-15 credits; rig 5 credits | Paid: customer-owned; free tier is CC BY 4.0 | Cloud | Second generator and benchmark; texturing that keeps your UVs; a direct `unity_humanoid` rig |
| Rodin Gen-2.5 (web app only) | About 0.25-0.50 USD per model; API needs Business, about 120 USD/month (third-party figure) | Commercial | Cloud | Hard-surface candidate in the city zoo; symmetry toggle; T/A-pose switch |
| WheelForge (Blender + Unity, 1.0) | 8.44 USD | GPL add-on / MIT Unity scripts (the page does not reconcile the two) | Local | A reference for wheel origins, the 250-face hull and the drive test. Blender 5.3 and headless use unconfirmed. |
| Easy Collision PRO | 12.99 USD | GPL-3.0 | Local | Collision shapes with Unity 255-triangle checks. Headless use undocumented. |
| NWH Vehicle Physics 2 (14.3.1, Sep 2026) | 60 USD (30) | Asset Store EULA | Local | Fallback for the player car if RCC's feel fails; motorcycles and trailers |
| Amplify Impostors (v1.0.4, May 2026) | 60 USD | Asset Store EULA | Local | Landmark and tree impostors. A review reported URP bake failure on 6000.0.43; test on 6.3. |
| GPU Instancer Pro – Crowd Animations | 90 USD | Asset Store EULA | Local | Crowd shortcut if plain skinned pedestrians miss budget; needs compute, so test on a low-end phone |
| Synty POLYGON City | About 20 USD | Synty licence | Local | Grey-box city on day one and a reference for shared-palette kits |
| Fantastic City Generator | 150 USD sale (300 list) | Asset Store EULA | Local | Alternative instant grey-box city; its art sets the look, so scaffold only |
| CiDy 2 | About 89 USD | Asset Store EULA | Local | Draw roads and get blocks filled with your prefabs. Unity 6 status unclear (listings say Apr 2023 vs Oct 2025). |
| Synty Sidekick Modern Civilians | 199.99 USD; free starter pack | Synty EULA (check the AI-modification terms) | Local | Placeholder or final pedestrians if the style is stylised; reference for part slots, tint and combined-mesh bake |
| MPFB 2 (MakeHuman for Blender, 2.0.17, Jul 2026) | Free | Code GPLv3; assets believed CC0 (verify) | Local | 4-6 base bodies with identical topology and UVs for the master skeleton |
| UMA 2 | Free | Asset Store | Local | Possible runtime Ped Mixer stand-in; heavy, so test URP mobile |
| Character Creator 5 + ActorMIXER | About 299 USD + 199 USD | Commercial | Local (Windows) | Only if the director chooses a realistic style: clean humans on one skeleton |
| Robust Weight Transfer | Free / pay what you want | Check the repo | Local | Garment weights (paid alternatives at 25-30 USD) |
| Keratin Hair Card Studio | About 20 USD | Commercial | Local | Hair card atlas for 10-15 shared styles |
| Faceit / RealFace Rig | About 60 / 29 USD | Commercial | Local | ARKit shapes for player and cutscene heroes only |
| uLipSync | Free | MIT (verify) | Local | Fallback lip sync for lines that are not pre-baked; bakes to clips |
| TexPro "AI Texturing" | 13 USD (20 list) | Add-on GPL-3.0; outputs commercial; LoRA not redistributable | Local (8 GB+) | Retexture onto Forge UVs; about 1024 px; no normal map; no batch API |
| StableGen | Free | GPL-3.0; use the SDXL path (Qwen Image is research-licensed, Bria FIBO is CC BY-NC) | Local (8-16 GB) | Free retexture and masked regional edits |
| TextureCraft | Free | MIT or Apache-2.0 | Local | Layer stack, smart materials, mesh-map bakes; pre-0.1 |
| SeedVR2 | Free | Not checked | Local (12-16 GB) | Hero upscales |
| Buildify / SkyscrapX | Free | Check each | Local (Blender) | Buildings from footprints plus your kit; check Blender 5.3 |
| Blosm | Free base | GPL; OSM data is ODbL (attribution) | Local | Street-layout tracing reference; never ship its buildings or Google tiles |
| World Streamer 2 | About 66 USD | Asset Store EULA | Local | Ready streaming, compared with a custom Addressables loader built from Meta's sample |
| Meta Unity-AssetStreaming sample | Free | Meta sample licence (check before copying code) | Local | Reference design for grid streaming, merged lightmaps and a benchmark walker |
| Unity AI Animation Generator | About 12 Unity credits per second of text-to-motion | Unity AI terms (beta) | Cloud | Quick filler clips straight into Unity (bypasses Forge QA) |
| Rokoko Vision / Move One / Autodesk Flow Studio | 12-28 USD/month; 18 USD/month; free tier | Commercial (Rokoko Vision terms not stated) | Cloud | Phone-video mocap: Rokoko for bulk, Move for hero clips |
| NVIDIA Kimodo + GEM-X | Free | Code Apache-2.0; weights under the NVIDIA Open Model License (read it); avoid the SMPL-X checkpoint | Local | Private text-to-motion with path control, and video mocap |
| Unity Project Auditor, Unity Accelerator | Free | Unity | Local | Nightly rules; import cache shared between the Gate and game projects |
| Unity official MCP server (beta) | Subscription or trial (price unverified) | Unity | Local + cloud account | AI-assisted importer coding and scene assembly; not a replacement for the deterministic Gate |
| GPU Resident Drawer + GPU occlusion culling | Included | Unity | Local | High-tier Vulkan/Metal option only; measure, because it raises GPU load on low-end and occlusion can cost more than it saves |
| Adaptive Probe Volumes (per-vertex mode) | Included | Unity | Local | Lights moving cars and people across the world; mobile performance unproven |
| Unity Mesh LOD (6.2+) | Included | Unity | Local | Static props only, Phase 4 |
| Interior-mapping shader (HoloInterior or similar) | Low | Asset Store EULA | Local | Windows with fake rooms |
| Sloyd | Free; 15-50 USD/month | Commercial on paid plans | Cloud | Generic low-poly props (crates, barrels, fences) |
| Arcade Bike Physics (Pro) | 10 USD (50) | Asset Store EULA | Local | When bikes are scheduled |
| SkinTokens (VAST) | Free | MIT | Local (14 GB) | Second-opinion skeleton for city animals |
| JLPM22 MotionMatching | Free | MIT | Local | Player-only motion matching after the slice; needs long continuous mocap |
| Diversion | Free indie (100 GB, first 5 users) | Commercial | Cloud | If UVCS storage fills |
| GameAnalytics | Free; Pro 49 USD/month | Service | Cloud | Soft-launch funnels |

### Watch

| Tool | Why it is not "try" yet |
|---|---|
| DOTS Traffic City (120 USD) | Higher density, but ECS/DOTS raises the skill bar; phones cannot draw thousands anyway |
| Unity Megacity Metro, Unity Vehicles package (experimental) | DOTS-based samples and experiments; wrong bet for shipping fast |
| Unity HLODSystem (and fork) | Right idea but stale since 2024 and "not production ready" |
| MaterialCraft, UltraTex, PartField, HoloPart | Early, unclear licence or VRAM |
| Hunyuan3D-Part, Hunyuan 3.x hosted | Licence territory limits; no quad/low-poly output |
| TRELLIS.2 / Pixal3D (MIT, native in ComfyUI) | Good licence, but 24 GB in the README and triangle-soup output; a free backup generator if it fits the 4080 Super |
| Rodin API | Expensive until the city zoo proves it |
| Audio2Face-3D | Cutscene faces later; no Unity plugin |
| Final IK, PuppetMaster | Buy only if Animation Rigging is too slow for car entry, or for stumble reactions (heavy: one report says 60 puppets took 120 fps to 2) |
| Bakery GPU Lightmapper (55 USD) | Only if fixed time of day or baked interiors |
| GPU Instancer Pro (non-crowd), KitBash3D Cargo, World Labs Marble | Overlap with Unity built-ins / high-poly / single fused mesh |
| AccuRIG 2, Clothy3D, AI garment research | Manual or unproven |
| Apple Background Assets | Required for iOS later; Unity support unverified |
| Unity LevelPlay, Dynamic Water Physics 2, aircraft controllers | Later systems |
| MxM fork, QuickMagic, DeepMotion, Simplygon / InstaLOD, GPU ECS Animation Baker | No clear advantage found |
| Unity's new animation system | No date; no motion matching at first |

### Skip

| Tool | Why |
|---|---|
| Unity AutoLOD, Kinematica | Abandoned |
| Hunyuan3D 2.1 open weights and Hunyuan3D-Paint 2.1 | The licence excludes EU, UK and South Korea, and texturing needs 21 GB |
| HY-Motion | 24-26 GB VRAM; no loops or in-place clips |
| Meshy 6 for vehicles | Merges wheels |
| MeshAnything V2 / DeepMesh | Non-commercial or low face caps |
| Anything World | Overlaps existing rigging; revenue-tiered cost |
| Impact Deformable | Unmaintained since 2019 |
| Blender car rig add-ons | Produce Blender animation, not engine data |
| Houdini | Unless a technical artist joins |
| CityEngine | 2,200-4,200 USD per year, GIS-focused |
| Substance subscription | Artist skill needed; AI features removed in Sampler 5.1.3 |
| Materialize | Texture Map Maker already covers it |
| Ubisoft CHORD | Research-only licence |
| Ready Player Me, Meshcapade | Shut down (31 Jan 2026 and 18 Apr 2026) |
| Amplify Animation Pack | No longer sold |
| SALSA | Runtime cost; Unity 6 error reported |
| SUPIR | 24 GB |
| Built-in Unity Terrain trees | Halved frame rate in the shipped mobile case; use mesh terrain chunks with at most 3-4 ground textures |
| Baked occlusion culling as the city plan | Deprecated for projects created in Unity 6.7+, and one occlusion data set at a time does not fit streaming |
| MaterialPropertyBlock for colour variation | Breaks batching |
| iOS On-Demand Resources | Deprecated as of iOS 27; new apps using it refused from early 2027 |
| Paid Blender city generators (PBG2, Nodee, iCity) as game geometry | Render-oriented; skyline concepts only |
| Git LFS for the Unity project | Fine for Forge code; clumsy locking for artists |
| GameCI, Perforce | Until there is a second machine or a bigger team |

**Core purchase total:** about 410 USD at seen sale prices, about 700 USD at list. That covers Gley, EasyRoads3D, Mesh Baker, Dialogue System, Easy Save, Invector, RCC Pro, Cascadeur Indie for a year, WheelForge, Easy Collision and POLYGON City. Optional tests add about 250-450 USD: NWH, Amplify Impostors, GPU Instancer Crowd, Keratin, TexPro, and Sidekick if the style fits.

---

## 7. Beyond assets: game systems and production tools

| System | Proven option (decision) | Notes |
|---|---|---|
| Player on foot | Invector Shooter Template + Unity Animation Rigging (foot IK, aim, look-at) + Cinemachine 3 | Game Creator 2 (79.99 USD, no-code, add-on modules) is the alternative if the director wants to wire logic visually; accept its lock-in if so |
| Player car | RCC Pro (fallback NWH VP2) | Traffic cars use Gley's cheap simulation. When the player steals one, swap in the controller component. The importer builds both prefab variants from one manifest. The hand-over is unverified, so test it in week 3. |
| Traffic | Gley Mobile Traffic System v3 (+ its pedestrian system or the Complete City bundle) | Vendor claims 300 pooled cars on a phone. Plan for 15-25 in the slice and 20-40 visible later, with 3-4 LODs each. Three simulation levels: player car with full wheels, near traffic with raycast suspension, far traffic on rails. |
| Pedestrians and reactions | Gley pedestrian system for navigation and crossings; own scripts for flee, cower and watch | Full skinned Animator only for the nearest 10-15 (Animator culling "Cull Completely" off-screen); VAT tier later |
| Police / wanted | **Build** (section 4F) | No maintained package found |
| Missions | **Build** the framework on Dialogue System's quest system | Director-authorable objective types |
| Dialogue, barks, cutscenes | Dialogue System + Timeline + Cinemachine; voice from the ElevenLabs batch; lip sync from the viseme baker | Yarn Spinner 3.3 if writers prefer script files (Dialogue System imports Yarn) |
| Combat, weapons, ragdoll | Invector + ragdoll built from Forge's manifest (CharacterJoints) | At most 2-4 active ragdolls at once on mobile, then freeze and pool (estimate) |
| World streaming | Slice: one scene. Later: Addressables grid cells (Meta pattern) or World Streamer 2; HLOD proxies from Forge | Floating origin not needed for a city under 2-3 km |
| Roads and layout | EasyRoads3D + hand layout; Blosm for tracing real street proportions | Roads sit about 4 cm above terrain to avoid flicker |
| Map, minimap, GPS | **Build** the baker | One gameplay camera only |
| Touch input and HUD | Unity Input System on-screen stick and buttons (draw your own art; isolated mode against jitter) | The same input map serves controller and keyboard |
| Camera | Cinemachine 3 | Free; bundled with the Editor from 6.6 |
| Save | Easy Save 3 | Encryption and cloud tags available |
| Audio | ElevenLabs (barks, chatter, radio, sound effects, engine loops per class); Unity audio mixer | FMOD/Wwise not researched; not needed for the slice |
| Lighting | One directional light, light probes (try APV per-vertex), AO baked into BaseMap, short shadow distance, blob shadows for crowds | Fixed time of day for the slice. Day/night needs a decision (section 8). URP limits: 8 extra lights per object, 32 per camera, 16 on OpenGL ES 3.0. |
| Performance and heat | Adaptive Performance 5.1 wired to Android's thermal API (lower LOD, resolution and traffic density before throttling); benchmark harness; 3 physical phones (one low-end Android, one mid-range Android, one iPhone); Firebase Test Lab nightly | Run 20-30 minute heat tests per tier |
| Shaders | 2-3 master shaders; strip unused URP features in every URP Asset; stripping logs on; pre-warm shaders | One developer reported shader memory dropping from 1.2 GB to 30 MB after stripping (anecdote) |
| Delivery (Android) | Addressables + Play Asset Delivery. **Verified today:** base module 500 MB; each asset pack 1.5 GB; install-time total 4 GB; fast-follow and on-demand total 30 GB; app maximum 34 GB (compressed). One researcher's older figures (200 MB base, 4 GB on-demand) are outdated. | Unity puts only code and the first scene in the base module, so make a tiny boot scene. Fast-follow and on-demand need custom packs via `com.unity.addressables.android`. |
| Delivery (iOS) | App maximum 4 GB uncompressed. Do not use On-Demand Resources. Plan Apple-hosted Background Assets (200 GB, 200 packs) or Addressables with your own CDN. | Android-first slice recommended |
| Version control and storage | UVCS for the Unity repo (Diversion if storage grows). Forge code stays in Git. Forge job folders on a local disk or NAS with retention (keep raw Tripo output, final .blend and manifest; delete intermediate stage .blends after approval) plus a nightly backup. | Plan about 15-40 MB per hero asset and 3-10 MB per prop in the Unity repo: about 3-8 GB per month at 300 assets (estimate) |
| Production tracking | Forge Board, clip library dashboard, content budget dashboard | One page each for the director |
| Analytics and monetisation (after the slice) | GameAnalytics (free); Unity LevelPlay if ads | Loot boxes need published odds (Apple 3.1.1); simpler to sell direct items or a season pass. Store fees 15% (Apple Small Business Program up to 1M USD; Google 15% on the first 1M USD, new fee structure from 30 Jun 2026 in the US, EEA and UK; check the live page). |
| Development speed | Claude Code + Unity MCP (beta) or the community MCP for Unity to write the importer, wanted system and mission tools | Keep the Gate deterministic, not AI-driven |
| Localisation, age rating (IARC), multiplayer | Not researched | Treat the slice as single-player; keep line ids in the dialogue system so localisation is possible later |

---

## 8. Phased roadmap

Assumes two developers (Forge/pipeline and Unity gameplay) plus the director, working with AI help. Calendar weeks are estimates; with one developer, roughly double them.

### Phase 0: Decide and set up (weeks 0-2)

| Item | Effort | Depends on |
|---|---|---|
| Director decisions (list below) | - | - |
| Forge `engines` default set to `["unity"]`; pause the items in section 3.13 | S | Decision 3 |
| Pin Unity 6.3 LTS, URP Forward+, Vulkan/Metal, 30 fps; tiny boot scene; Addressables groups from day one | S | - |
| Buy the core packages; buy 3 reference phones | S | Budget decision |
| Grey-box city with POLYGON City or Fantastic City Generator + EasyRoads3D; Invector player; RCC car; Gley traffic with placeholder cars | M | Packages |
| Benchmark route skeleton + first numbers on the 3 phones | S | Grey box |
| Tripo rig `unity` spec test on 5 people; vendor watchdog | S | - |
| Version control (UVCS) and Forge job storage rules | S | - |
| Working game name and city name; brand screen rules | S | Decision 4 |

### Phase 1: Forge reaches Unity (weeks 1-6)

| Item | Effort | Depends on |
|---|---|---|
| forge_manifest.json v1, naming.py, deterministic .meta | M | Phase 0 |
| Forge Unity Importer v1 (statics and characters) | L | Manifest |
| Forge Gate v1 (13 checks, fixture set) | L | Importer |
| Cost card + new tiers (ped_street, ped_crowd, revised vehicle row) | S | Manifest |
| One-material atlas merge (R2-5) | M | - |
| Collision stage v1 (primitives, convex hull, CoACD) | M | Manifest |
| LOD switch distances + per-type chains + skinned bone-removal LODs | M | Manifest |
| Scale, facing and origin check by class | S | - |
| Master shader set (Lit/tint, Simple Lit, Baked Lit) | M | - |
| Static fast lane v1 + city zoo test (Tripo P2 vs H3.1 vs Meshy 7.5 vs Rodin) | L + M | Importer, Gate |
| Texture Map Maker: Unity mobile preset + command line + atlas mode v1 | M + L | Island mask export from Forge |
| Save points / crash-safe resume | S-M | - |

**Phase 1 exit test:** a prop, a person and a car each go from image to a Unity prefab with zero clicks, pass the Gate, and show up in the weekly asset zoo build on the phones.

### Phase 2: Three content lines (weeks 5-14), in parallel

| Line | Items | Effort | Depends on |
|---|---|---|---|
| City | Hard-surface retopo branch; kit atlas packer; trim-sheet mode in Texture Map Maker; city material library (20-30); modular building kit (one style, 30-60 pieces) + Buildify/SkyscrapX assembly; signage atlas; 40-60 props via the fast lane; interior window shader; landmark + impostor | L + L + M + S + XL + M + (batch) + S | Phase 1 |
| Vehicles | Vehicle preflight; wheel finder/swap + wheel kit; glass/light/paint-mask split (slice level); pivots and sockets; vehicle manifest; hull maker; vehicle shader and colour variants; importer vehicle module + Gley/RCC adapters; headless drive test; vehicle LODs; interior proxies; plates and badges; variants (police, taxi) | S + L + M + L + M + S + S + M + L + M + M + M + S + M | Phase 1 |
| People + animation | City Human skeleton + lock; A-pose gate; ped mode conform; tint mask baker; Generic/crowd export; anatomy flags; robust weight transfer; hair cap; ped batch + line-up sheet; Animation Bench (slice minimum) fed by Tripo presets, Mixamo, Quaternius, Rokoko/Move tests and Cascadeur; game pose pack check; motion metrics; root motion rules; hand poses; ragdoll export; vehicle interaction sockets | M + S + L + M + S + S + M + M + S-M + L + S + M + M + S + M + M | Phase 1 (skeleton first) |

### Phase 3: Slice assembly and systems (weeks 8-18)

| Item | Effort | Depends on |
|---|---|---|
| Car enter/exit and carjack (vehicle interaction kit + Animation Rigging hand IK) | L | Vehicle sockets, clips |
| Wanted/police system v1 (levels 1-2) | L | Gley, Invector |
| Mission framework + the slice mission | L | Dialogue System |
| Minimap baker + HUD + touch controls | M | City layout |
| Mobile face + viseme baker + voice/bark batch + radio station 1 | M + M + M + M | Face kit reshape, ElevenLabs plan |
| Lighting pass (probes/APV test, AO, shadows) | M | City content |
| Adaptive Performance + heat tests + Firebase Test Lab nightly | M | Benchmark harness |
| Swap all placeholders for Forge content; performance pass against the section 2 targets | M | Phase 2 |
| **Slice review with the director** | - | All of the above |

### Phase 4: Scale up (months 5-9)

| Item | Effort | Depends on |
|---|---|---|
| Outfit splitter (all rings), fixed-slot atlas, Ped Mixer, body-type refit | L + M + L + M | Ped mode |
| Crowd bone-matrix baker (or adopt GPU Instancer Crowd) | L | Master skeleton, clip set |
| HLOD block baker + impostor baker; city cell builder/streamer | L + L | Kit pipeline |
| Forge Queue + Forge Board | L + L | Manifest, Gate |
| Retexture adapter (TexPro, Meshy, Tripo HD, StableGen) + view-space upscaler | L + M | - |
| Multi-vendor generate adapter | M | City zoo results |
| Damage kit; bikes (sub-type + Arcade Bike Physics) | L + L | Vehicle line |
| SOMA bridge (after licence read); JLPM22 motion matching for the player (optional) | M | Animation Bench |
| Second and third district styles; day/night if chosen | XL | Kit builder |
| Unity Mesh LOD trial on props; GPU Resident Drawer high-tier tests | S + S | Benchmarks |

### Phase 5: Production and soft launch (month 9 onward)
- Play Asset Delivery packs per district.
- iOS Background Assets or a CDN.
- Analytics and monetisation decision.
- Store compliance (names, icons, keywords, loot-box odds).
- Legal review.
- Boats and helicopters.
- City animals.
- Localisation.
- Unity LTS upgrade plan: re-run the Gate fixture set before switching to 6.7 LTS, and note the baked-occlusion deprecation.

### Calls made where the research disagreed

| Topic | Disagreement | Decision and reason |
|---|---|---|
| Draw-call budget | 100-150 (blogs), 200-300 (mid with SRP Batcher), Meta's "under 100 static / about 200 total" | Target about 150 on low and mid phones and 250 on high, then measure. The numbers converge, and a tighter target protects the low tier. |
| Pedestrian bones | 25-35 street, 10-15 far crowd, 20-25 crowd | At most 35 at LOD0, 25 at LOD1+, with the far tier baked to VAT. Bones at distance only matter if skinned; VAT removes that cost. |
| Vehicle triangles | Forge 20k/8k/3k vs proposed 12k/5k/2.5k vs player 8-15k / traffic 3-5k | Player car 10-15k, traffic 3-5k, parked 1.5-3k, last LOD 150-300. An open world shows 15-30 cars at once. |
| GPU Resident Drawer | "Main lever" vs "high tier only" | Make every static asset GRD-compatible (free: shared shader, no MaterialPropertyBlock, Mesh Renderer) but do not depend on it. The baseline is SRP Batcher + LODGroup, which works on every tier; GRD only after a device test. |
| Forge LODs vs Unity Mesh LOD | Mesh LOD could replace Forge LODs for statics | Forge LODs + LODGroup for all slice content. Mesh LOD ignores skins and conflicts with static batching and instancing; trial on props in Phase 4. |
| Lighting | Lightmaps for hero blocks vs probes | Probes + baked AO + one directional light for the slice. Keeps day/night possible, avoids bake time and memory; lightmap UV2 stays available. |
| Traffic | Gley v3 vs DOTS Traffic City | Gley. GameObject-based, built for mobile, updated 26 Nov 2026, simple prefab contract Forge can export to. |
| Player car physics | RCC Pro vs NWH VP2 | RCC Pro first (arcade-leaning, cheap, most used on mobile); NWH if its feel or bikes fail. A one-day test on the mid-range phone decides. |
| On-foot controller | Invector vs Game Creator 2 | Invector. Shooting, melee and ragdoll in one package, updated Nov 2026, listed with mobile controls. Game Creator 2 only if no-code authoring outweighs lock-in. |
| Dialogue | Dialogue System vs Yarn Spinner | Dialogue System. Barks, quests, sequencer and save in one, and it imports Yarn files. |
| Pedestrian source | Build a ped factory vs buy Sidekick, CC5 or MPFB | Forge ped mode on an Auto-Rig Pro master skeleton, with MPFB as the free base-body source. Sidekick or CC5 only if the chosen art style matches them. This uses Forge's strengths while avoiding one-off rigs. |
| Rig source for people | Tripo `spec: unity` vs Auto-Rig Pro master | Auto-Rig Pro master: deterministic and owned. Tripo's rig stays as a weight and joint hint. |
| Buildings | Tripo P2 (vendor claims "modular architectural components") vs procedural kit | Kit + trim sheets + footprint generator. Image-to-3D is still poor for whole buildings; P2 only for ornaments and clutter. |
| Google Play size limits | 200 MB base / 4 GB on-demand vs 500 MB / 30 GB | 500 MB / 1.5 GB per pack / 4 GB install-time / 30 GB on-demand, verified on Google's page today. |
| Crowd tech for the slice | VAT from the start vs later | Slice: 15-20 skinned pedestrians with bone-reduced LODs and Animator culling. VAT in Phase 4, or adopt GPU Instancer Crowd earlier if the device test fails. |

### Decisions only the director can make
1. **Art style:** stylised or realistic. This decides whether bought kits (Synty) can be final art, the pedestrian source (Sidekick vs MPFB vs CC5), texture budgets and the face approach.
2. **Minimum device and frame rate.** Recommended: 4 GB RAM phones and up, Vulkan/Metal only (about 85% of active Android devices; drops the OpenGL-ES-only tail), 30 fps baseline with 60 fps on high tier.
3. **Unity only:** confirm stopping all Unreal processing and Unreal-only plans.
4. **Identity:** game name, city name, logo, radio brands, car makes. Budget for a trademark lawyer before launch.
5. **Time of day:** fixed (recommended for the slice) or day/night later. This decides the lighting path.
6. **Team:** add a Unity gameplay developer. Forge work alone fills one developer, and the roadmap's own estimate before this pivot was 70-90 weeks for one person.
7. **Scope:** single-player only for the slice (recommended).
8. **Platform order:** Android first (recommended, given iOS ODR changes) or both.
9. **Monetisation model:** premium or free-to-play. Can wait until after the slice, but it affects loot boxes, ads and store fees.
10. **Spending:** core packages about 400-700 USD; services about 50-150 USD/month (ElevenLabs, a Meshy test month, a mocap test month); phones about 600-1,000 USD; Tripo credits about 150-400 USD for the slice.
11. **Launch map size:** for example 2-4 km² across 2-3 district styles. This sets how much streaming and HLOD work Phase 4 needs.

---

## 9. Risks and how to reduce them

| Risk | Type | Why it matters | Mitigation |
|---|---|---|---|
| Budgets are guesses | Technical | No public GTA-mobile or Genshin-mobile numbers exist; every per-frame budget here is a proposal | 3 reference phones and the benchmark route from week 2; Firebase Test Lab nightly; feed measured numbers back into Forge's profiles |
| Overheating and throttling | Performance | Open-world phone games fail after 10-20 minutes, not in the first minute | Heat tests per tier; Adaptive Performance scales LOD, resolution and traffic density; 30 fps lock |
| Too many draw calls from one-material-per-part content | Performance | The current Forge output multiplies draw calls | One-material merge, kit atlases, shared master shaders, HLOD; the cost card blocks offenders |
| Skinned crowds eat the processor | Performance | Skinned meshes with Animator top out at "a few dozen"; Humanoid costs 30-50% more than Generic | 10-15 full skinned near the player, Generic rig and 2 influences on crowd LODs, Animator culling, VAT tier later |
| Texture memory | Performance | Unique 1-2K sets per building blow the 600 MB-1.2 GB envelope (third-party figures) | Tiling and trim materials, ASTC per map, mipmap streaming with a budget, half-size masks, per-tier caps in the Gate |
| Alpha overdraw (hair, foliage, glass, fences) | Performance | Transparent objects cost more GPU time and rarely batch | Opaque by default; alpha test, not blend; hair caps; dark opaque glass on traffic cars |
| Physics cost | Performance | Thousands of colliders per streamed tile cost milliseconds; crash barriers were a major cost in the shipped case | Primitive colliders first, merged per cell; never render meshes as colliders |
| Streaming hitches | Performance | Loading and unloading cause stutters | Meta pattern: throttled async loads, gradual unloads, parent LOD until children load; smaller cells |
| Shader variant explosion | Performance | Memory and load time | 2-3 master shaders, URP feature stripping, nightly Project Auditor |
| GPU Resident Drawer / Vulkan behaviour on low-end, GPU skinning issues on Vulkan | Technical | Unity notes extra GPU load on low-end; an open issue reports high skinning time on Vulkan | SRP Batcher + LODGroup baseline; profile CPU vs GPU skinning per phone |
| Unity version churn | Technical | 6.7 deprecates baked occlusion for new projects; importer and URP property names change | Pin 6.3 LTS; run the Gate fixture set before any upgrade; no design around baked occlusion |
| Bought packages lag Unity 6 or conflict (traffic car to player car hand-over) | Technical | Store descriptions were often empty; compatibility came from snapshots | Buy on sale, test in week 1-3, keep alternatives (NWH, Game Creator 2, World Streamer 2) |
| AI mesh quality on vehicles and buildings is unproven | Technical | Only vendor claims and one Meshy-employee comparison | City zoo test before integrating; wheel swap and hard-surface branch instead of rescuing AI geometry; kits instead of AI buildings |
| Vendor model retirement or price changes | Technical / cost | Tripo v2.5 was retired with a hard error on 1 Dec 2026; Meshy 7 geometry retires 31 Dec 2026 | Version watchdog; multi-vendor adapter; per-model results recorded |
| "GTA-like" trade dress and trademarks | Legal | Google bans titles or icons "so similar to existing products that users may be misled"; Apple 4.1(c) bans another developer's brand in the name or icon; using someone's mark as your own brand loses the parody defence (Jack Daniel's v. VIP, US Supreme Court 2023) | Own name, logo, city, characters, fonts, cover layout and wanted icon. No "GTA", "Grand Theft", "Vice", "San Andreas" or Rockstar-like art anywhere, including store keywords and screenshots. The genre itself has long-running examples (Gameloft's Gangstar since 2006, an inference, not legal advice). **Get a lawyer before launch.** |
| Real car designs, logos, plates, brands and celebrity faces in AI output | Legal | AI copies what it sees | Vehicle preflight debadges and reshapes; plate/badge system with fictional makes; brand and look-alike screen; provenance per asset |
| Generator and model licences | Legal | Hunyuan community licence excludes the EU, UK and South Korea and has a 1M-MAU clause; SMPL-based mocap is often non-commercial; Mixamo forbids raw redistribution and ML training; Cascadeur and DeepMotion free tiers and Tripo and Meshy free-tier outputs are non-commercial or attribution; NVIDIA Open Model License unread; Synty EULA on AI modification unread | Licence gate in the manifest (block unknown or non-commercial sources); paid plans only for anything shipped; read the NVIDIA, Synty and ElevenLabs music terms before relying on them |
| Music | Legal | Radio is a genre staple; real songs are expensive | Original Eleven Music tracks on a paid plan; never prompt for a real artist or song; read the music terms |
| Store policy | Legal | Loot-box odds (Apple 3.1.1); content ratings for crime and violence (IARC not researched); anatomy in generated humans | Sell direct items; anatomy flags and underwear base layers; research ratings before soft launch |
| OpenStreetMap data | Legal | ODbL attribution and share-alike on the data | Use OSM only as a tracing reference; do not ship OSM-derived geometry, or attribute properly |
| API credit spend | Cost | Retries multiply cost; image-to-multiview runs one at a time | Forge Queue with a monthly cap, per-asset retry cap and cost estimate before a batch; reuse jobs ("variant" re-colour costs no 3D generation). Expected about 150-500 USD/month at 300 assets with 1.5 attempts each (pipeline estimate). |
| Service sprawl | Cost | Several monthly subscriptions creep up | Time-box trials (one month of Meshy, one of a mocap service) and cancel unless a test wins |
| Storage limits | Cost | UVCS blocks access at 25 GB without a card | Card on file, retention rules, Diversion as an alternative |
| Director time | Production | Two checkpoints per asset do not scale to hundreds | Batch concept grids, line-up reviews, auto-approve when all numbers are green, Forge Board |
| Plan drift back to creature perfection | Production | The current plan is creature-heavy | Section 3.14 status table; re-plan after the slice with measured director time per asset |

---

## 10. Sources and what could not be verified

### Sources (deduplicated)

**Forge repository (read by the researchers and the lead)**
- /home/user/Image-to-Game-asset/docs/ARCHITECTURE.md
- /home/user/Image-to-Game-asset/docs/plan/BUILD_ORDER.md
- /home/user/Image-to-Game-asset/docs/plan/UNIVERSAL_PLAN.md (section 14)
- /home/user/Image-to-Game-asset/docs/FEATURE_ROADMAP.md
- /home/user/Image-to-Game-asset/docs/research/mechanical.md
- /home/user/Image-to-Game-asset/docs/research/animation-workflow.md
- /home/user/Image-to-Game-asset/docs/research/gap-01-skeleton-standard-retargeting-and-real-animation-t.md
- /home/user/Image-to-Game-asset/docs/research/gap-08-crowds-vat-impostors-and-skinned-performance-at-sc.md
- /home/user/Image-to-Game-asset/docs/research/video-ai-addons-roundup.md
- /home/user/Image-to-Game-asset/blender_scripts/forge_bpy/finalize.py
- /home/user/Image-to-Game-asset/blender_scripts/forge_bpy/uv.py
- /home/user/Image-to-Game-asset/forge/spec.py
- /home/user/Image-to-Game-asset/forge/tripo_stage.py
- /home/user/Image-to-Game-asset/guides/profiles/engines/unity.yaml
- /home/user/Image-to-Game-asset/guides/profiles/asset_types/vehicle.yaml
- /home/user/Image-to-Game-asset/guides/profiles/asset_types/environment.yaml
- /home/user/Image-to-Game-asset/guides/profiles/asset_types/prop.yaml
- (Texture Map Maker zip) TextureMapMaker/README.md

**Unity documentation, blogs and packages**
- https://docs.unity.com/en-us/engine/6000.3/manual/analysis/graphics-performance-profiling/in-urp/reduce-draw-calls-urp/reduce-rendering-work-on-cpu/gpu-resident-drawer
- https://docs.unity.com/en-us/engine/6000.3/manual/analysis/graphics-performance-profiling/in-urp/reduce-draw-calls-urp/reduce-rendering-work-on-cpu/make-object-compatible-gpu-rendering
- https://docs.unity3d.com/6000.3/Documentation/Manual/urp/gpu-resident-drawer.html
- https://docs.unity3d.com/Manual/urp/gpu-resident-drawer.html
- https://docs.unity3d.com/6000.2/Documentation/Manual/urp/gpu-culling.html
- https://docs.unity3d.com/6000.2/Documentation/Manual/lod/mesh-lod-introduction.html
- https://docs.unity3d.com/Manual/lod/mesh-lod-introduction.html
- https://docs.unity.com/en-us/engine/6000.3/manual/analysis/graphics-performance-profiling/lod/mesh-lod/mesh-lod-introduction
- https://docs.unity.com/en-us/engine/current/manual/analysis/graphics-performance-profiling/lod/mesh-lod/mesh-lod-introduction
- https://docs.unity.com/en-us/engine/7000.0/manual/cameras/occlusion-culling/scene-loading
- https://docs.unity.com/en-us/engine/6000.6/manual/cameras/occlusion-culling/scene-loading
- https://docs.unity3d.com/Manual/urp/probevolumes-concept.html
- https://activation.unity3d.com/roadmap/1972-adaptive-probe-volumes-apv-per-vertex-quality
- https://docs.unity3d.com/Manual/urp/lighting/light-limits-in-urp.html
- https://docs.unity3d.com/Manual/urp/shader-stripping.html
- https://docs.unity.com/en-us/engine/current/manual/render-pipelines/universal-render-pipeline/introduction/configure-for-better-performance
- https://docs.unity.com/en-us/engine/6000.3/manual/materials-and-shaders/textures/texture-loading/texture-streaming/configure
- https://docs.unity.com/en-us/engine/6000.6/manual/materials-and-shaders/textures/texture-loading/texture-streaming/configure
- https://docs.unity.com/en-us/engine/6000.3/manual/materials-and-shaders/textures/textures-getting-started/texture-compression-formats/texture-choose-format-by-platform
- https://docs.unity3d.com/2023.2/Documentation/Manual/texture-compression-formats.html
- https://learn.unity.com/tutorial/texture-size-color-space-and-compression-6266
- https://docs.unity.com/en-us/engine/6000.6/manual/visual-effects/decals/renderer-feature-decal/reference
- https://docs.unity3d.com/Manual/class-MeshCollider.html
- https://docs.unity3d.com/2020.3/Documentation/Manual/class-MeshCollider.html
- https://docs.unity3d.com/Manual/WheelColliderTutorial.html
- https://docs.unity3d.com/Manual/class-WheelCollider.html
- https://docs.unity3d.com/ScriptReference/MeshDeformation.GPUBatched.html
- https://docs.unity3d.com/ScriptReference/ModelImporterAnimationCompression.Optimal.html
- https://docs.unity.com/en-us/engine/6000.3/manual/assets-and-media/asset-types/models/creating-dccassets/using-humanoid-chars
- https://docs.unity3d.com/Manual/ModelingOptimizedCharacters.html
- https://docs.unity3d.com/2019.4/Documentation/Manual/ModelingOptimizedCharacters.html
- https://docs.unity.com/en-us/engine/current/manual/assets-and-media/asset-types/models/creating-dccassets/modeling-optimized-characters
- https://docs.unity.com/en-us/engine/current/manual/animation-section/animation-mecanim/mecanim-peformanceand-optimization
- https://docs.unity3d.com/Manual/MecanimPeformanceandOptimization.html
- https://docs.unity.com/en-us/engine/6000.3/manual/assets-and-media/asset-types/models/importing/fbximporter-model
- https://docs.unity.com/en-us/engine/6000.3/manual/assets-and-media/asset-types/models/importing/importing-model-files
- https://docs.unity.com/en-us/engine/current/manual/unity-editor/command-line-arguments/editor
- https://docs.unity.com/en-us/engine/current/manual/whats-new/unity63
- https://docs.unity.com/en-us/engine/6000.3/manual/platform-specific/android/developing/application-size-restrictions/play-asset-delivery
- https://docs.unity.com/en-us/engine/6000.3/manual/platform-specific/android/developing/application-size-restrictions/play-asset-delivery/asset-packs-in-unity
- https://docs.unity3d.com/Manual/Presets.html
- https://docs.unity3d.com/Manual/project-auditor/run-from-command-line.html
- https://docs.unity3d.com/Packages/com.unity.test-framework@latest
- https://docs.unity3d.com/Packages/com.unity.addressables@2.7/manual/AddressableAssetsOverview.html
- https://docs.unity3d.com/Packages/com.unity.addressables@2.7/manual/build-scripting-builds.html
- https://docs.unity3d.com/Packages/com.unity.addressables@2.1/api/UnityEditor.AddressableAssets.Settings.AddressableAssetSettings.CreateOrMoveEntry.html
- https://docs.unity3d.com/Packages/com.unity.cloud.gltfast@6.17/manual/features.html
- https://docs.unity3d.com/Packages/com.unity.cinemachine@3.1/manual/index.html
- https://docs.unity3d.com/Packages/com.unity.inputsystem@1.14/manual/OnScreen.html
- https://docs.unity3d.com/Packages/com.unity.adaptiveperformance@5.1/manual/index.html
- https://docs.unity3d.com/Packages/com.unity.animation.rigging@1.3/manual/index.html
- https://docs.unity3d.com/Packages/com.unity.kinematica@0.8/manual/index.html
- https://docs.unity3d.com/Packages/com.unity.ai.generators@1.0/manual/Animation/animation-overview.html
- https://docs.unity.com/ai/credits/credits-about
- https://docs.unity.com/en-us/grow/levelplay
- https://unity.com/how-to/mobile-game-optimization-tips-part-2
- https://unity.com/blog/games/optimize-your-mobile-game-performance-expert-tips-on-graphics-and-assets
- https://unity.com/resources/mobile-xr-web-game-performance-optimization-unity-6
- https://unity.com/blog/engine-platform/addressables-planning-and-best-practices
- https://unity.com/blog/engine-platform/extended-q-a-optimizing-memory-and-build-size-with-addressables
- https://unity.com/en/blog/rendering-at-scale-efficient-strategies-for-massive-object-counts
- https://unity.com/blog/unity-6-3-lts-is-now-available
- https://unity.com/blog/unity-industry-product-releases-2026
- https://unity.com/blog/unity-ai-mcp-how-to-get-started
- https://unity.com/products/pricing-updates
- https://unity.com/pricing/compare-plans/unity-cloud
- https://blog.unity.com/technology/unity-labs-autolod-experimenting-with-automatic-performance-improvements
- https://support.unity.com/hc/en-us/articles/34748492914964-Understanding-Unity-DevOps-charges
- https://discussions.unity.com/t/unity-devops-updates-in-2026/1711090
- https://discussions.unity.com/t/unity-6-gpu-resident-drawer-gpu-occlusion-cullling-compatibility-with-android/1539448
- https://discussions.unity.com/t/animation-status-update-summer-2025/1672386
- https://discussions.unity.com/t/animation-status-update-q1-2025-gdc-roadmap/1614718
- https://discussions.unity.com/t/unite-tokyo-2026-keynote-live-now/1742100?page=2
- https://discussions.unity.com/t/unity-vehicles-experimental-package-now-available/1636923
- https://discussions.unity.com/t/what-would-be-an-ideal-poly-count-for-a-mobile-racing-game/673701
- https://discussions.unity.com/t/how-much-is-too-much-for-mobiles/638162
- https://discussions.unity.com/t/any-clever-trick-for-tall-grass-on-mobile-quest/811738
- https://github.com/Unity-Technologies/HLODSystem
- https://github.com/Unity-Technologies/AutoLOD
- https://github.com/Unity-Technologies/megacity-metro

**Google, Android, Arm, NVIDIA, Apple, Meta**
- https://developer.android.com/games/optimize/geometry
- https://developer.android.com/games/optimize/textures
- https://developer.android.com/games/optimize/adpf
- https://developer.android.com/topic/performance/rendering/overdraw
- https://developer.android.com/ndk/guides/graphics/android-vulkan-profile
- https://developer.android.com/guide/playcore/asset-delivery
- https://support.google.com/googleplay/android-developer/answer/9859372 (re-checked by the lead today)
- https://support.google.com/googleplay/android-developer/answer/9888374
- https://support.google.com/googleplay/android-developer/answer/112622
- https://developer.nvidia.com/astc-texture-compression-for-game-assets
- https://github.com/ARM-software/astc-encoder
- https://developer.apple.com/help/app-store-connect/reference/maximum-build-file-sizes/
- https://developer.apple.com/help/app-store-connect/reference/on-demand-resources-size-limits
- https://developer.apple.com/help/app-store-connect/reference/apple-hosted-asset-pack-size-limits
- https://developer.apple.com/app-store/review/guidelines/
- https://developer.apple.com/app-store/small-business-program/
- https://developers.meta.com/horizon/documentation/unity/unity-sample-asset-streaming/
- https://developers.meta.com/horizon/documentation/unity/po-assetstreaming/
- https://developers.meta.com/horizon/resources/device-optimization-comparison/
- https://developers.meta.com/horizon/documentation/unity/unity-mobile-performance-intro/
- https://developers.meta.com/horizon/documentation/unity/audio-ovrlipsync-precomputed-unity/
- https://github.com/oculus-samples/Unity-AssetStreaming
- https://firebase.google.com/docs/test-lab/usage-quotas-pricing
- https://modelviewer.dev

**AI 3D generation, rigging and parts**
- https://developers.tripo3d.ai/
- https://developers.tripo3d.ai/en/pricing
- https://developers.tripo3d.ai/en/docs
- https://developers.tripo3d.ai/en/docs/models-and-versions
- https://developers.tripo3d.ai/en/docs/generation-image-to-model/p
- https://developers.tripo3d.ai/en/docs/animations-rig
- https://developers.tripo3d.ai/en/docs/mesh-decimate
- https://developers.tripo3d.com/en/docs/animations-rig
- https://developers.tripo3d.com/en/docs/animations-retarget
- https://developers.tripo3d.com/en/docs/mesh-complete
- https://developers.tripo3d.com/en/docs/rate-limits.md
- https://developers.tripo3d.com/en/docs/billing
- https://developers.tripo3d.com/en/models/p1
- https://developers.tripo3d.com/en/pricing
- https://help.aliyun.com/en/model-studio/tripo-smart-segmentation-api-reference
- https://help.aliyun.com/en/model-studio/tripo-segmentation-api-reference
- https://www.scenario.com/blog/tripo-segmentation-3d-mesh-editable-parts-scenario
- https://docs.scenario.com/get-started/generation/3d-model-generation/3d-model-generation-tripo-ai
- https://www.prnewswire.com/news-releases/tripo-ai-releases-latest-model-tripo-p2-0--advancing-ai-3d-generation-with-production-ready-assets-302885481.html
- https://3dprintingindustry.com/news/native-quad-meshes-arrive-in-ai-3d-generation-with-tripo-p2-0-255368/
- https://blog.sandbase.ai/tripo-h3-5-preview-pricing-2026/
- https://docs.meshy.ai/api/rigging
- https://docs.meshy.ai/api/pricing
- https://docs.meshy.ai/api/changelog
- https://docs.meshy.ai/en/api/changelog
- https://docs.meshy.ai/en/api/retexture
- https://docs.meshy.ai/en/api/pricing
- https://www.meshy.ai/blog
- https://www.meshy.ai/pricing
- https://www.meshy.ai/compare
- https://hyper3d.ai/changelog
- https://docs.hyper3d.ai/
- https://fal.ai/models/fal-ai/hyper3d/rodin/v2/api
- https://help.scenario.com/articles/6155258011-rodin-hyper3d-models-the-essentials
- https://hackernoon.com/how-i-stress-tested-3-ai-3d-generators-on-the-same-inputs-what-the-numbers-actually-show
- https://www.3daistudio.com/blog/rodin-2-5-vs-tripo-vs-hunyuan-3d-comparison
- https://www.3daistudio.com/blog/best-3d-model-generation-apis-2026
- https://agentpedia.codes/blog/best-ai-3d-model-generators-meshy-tripo-hunyuan3d-2026
- https://vi3w.in/guides/best-open-source-3d-ai-2027
- https://app.cinevva.com/guides/ai-3d-model-generation-timeline-2026
- https://app.cinevva.com/guides/free-character-animations-rigging
- https://triposr.org/blog/hunyuan3d-versions
- https://respawnstack.com/tools/hunyuan3d
- https://inker.si/blog/best-ai-3d-model-generators-2026
- https://fuser.studio/articles/best-ai-3d-model-generators
- https://blog.comfy.org/p/trellis2-and-pixal3d-are-now-native
- https://github.com/microsoft/TRELLIS.2
- https://github.com/TencentARC/Pixal3D
- https://github.com/Tencent-Hunyuan/Hunyuan3D-2.1
- https://raw.githubusercontent.com/Tencent-Hunyuan/Hunyuan3D-2.1/main/README.md
- https://github.com/Tencent-Hunyuan/Hunyuan3D-2.1/tree/main/hy3dpaint
- https://github.com/Tencent-Hunyuan/Hunyuan3D-Part
- https://huggingface.co/tencent/Hunyuan3D-Part
- https://github.com/VAST-AI-Research/SkinTokens
- https://github.com/VAST-AI-Research/UniRig
- https://raw.githubusercontent.com/VAST-AI-Research/UniRig/main/README.md
- https://github.com/VAST-AI-Research/HoloPart
- https://github.com/EricWang12/PartUV
- https://github.com/zhaorw02/DeepMesh
- https://github.com/buaacyw/MeshAnythingV2
- https://research.nvidia.com/labs/toronto-ai/partfield-release
- https://arxiv.org/abs/2502.09615
- https://arxiv.org/pdf/2508.10898
- https://arxiv.org/html/2509.06784v4
- https://arxiv.org/html/2604.05070v1
- https://arxiv.org/abs/2611.03143
- https://everythinguniver.se/pricing
- https://www.sloyd.ai/
- https://www.sloyd.ai/blog/ai-3d-model-generator-pricing
- https://docs.worldlabs.ai/marble/export/mesh

**Characters**
- https://syntystore.com/products/modern-civilians-sidekick-modular-characters
- https://syntystore.com/products/sidekick-character-creator
- https://syntystore.com/pages/sidekicks-changelog
- https://assetstore.unity.com/packages/3d/characters/uma-2-35611
- https://www.reallusion.com/character-creator/
- https://www.cgchannel.com/2025/08/reallusion-releases-character-creator-5/
- https://www.reallusion.com/auto-rig/accurig/
- https://www.cgchannel.com/2025/07/rig-and-animate-3d-characters-for-free-with-accurig-2-0/
- https://extensions.blender.org/add-ons/mpfb/
- https://static.makehumancommunity.org/mpfb/releases/release_2017.html
- https://blendermarket.com/products/auto-rig-pro
- https://www.mixamo.com
- https://avatarsdk.com/blog/2026/08/31/avatar-platforms-2026-whos-alive-whos-gone/
- https://genies.com/blog/ready-player-me-discontinued-alternatives
- https://github.com/sentfromspacevr/robust-weight-transfer
- https://digitalproduction.com/2025/04/04/weight-no-more-streamlining-blenders-weight-painting-with-robust-weight-transfer/
- https://superhivemarket.com/products/weight-transfer-addon
- https://www.cgchannel.com/2025/10/free-tool-clothy3d-studio-auto-fits-clothing-to-3d-characters/
- https://arxiv.org/html/2602.16502
- https://arxiv.org/html/2504.01483v4
- https://arxiv.org/pdf/2503.12052
- https://superhivemarket.com/products/hair-card-studio
- https://superhivemarket.com/products/faceit
- https://superhivemarket.com/products/realface-rig
- https://developer.microsoft.com/en-us/games/articles/2025/10/automated-asset-optimization-for-mobile-games-with-simplygon/
- https://azurgames.com/blog/optimizing-midcore-games-balancing-high-quality-graphics-and-performance-polygon-management
- https://jamiescofed.wordpress.com/unit-66-3d-modelling/constraints/
- https://polycount.com/discussion/47904/what-is-the-average-poly-count

**Vehicles**
- https://superhivemarket.com/products/wheelforge
- https://superhivemarket.com/products/wheelforge/faq
- https://superhivemarket.com/products/easy-collision-pro
- https://github.com/SarahWeiii/CoACD
- https://gley.gitbook.io/mobile-traffic-system
- https://gley.gitbook.io/mobile-traffic-system/setup-guide/vehicle-implementation
- https://gleygames.com/traffic-system/
- https://assetstore.unity.com/packages/tools/behavior-ai/mobile-traffic-system-v3-305800
- https://assetstore.unity.com/packages/tools/behavior-ai/mobile-traffic-system-194888
- https://assetstore.unity.com/packages/tools/behavior-ai/urban-traffic-pedestrian-system-285687
- https://assetstore.unity.com/packages/templates/systems/dots-traffic-city-220203
- https://dotstrafficcity.readthedocs.io/
- https://assetstore.unity.com/packages/tools/physics/realistic-car-controller-pro-178967
- https://assetstore.unity.com/packages/tools/physics/nwh-vehicle-physics-2-166252
- https://marketplace.unity.com/packages/tools/physics/unicar-unity-vehicle-physics-109649
- https://assetstore.unity.com/packages/tools/physics/arcade-bike-physics-224528
- https://assetstore.unity.com/packages/tools/physics/dynamic-water-physics-2-147990
- https://marketplace.unity.com/packages/tools/physics/easy-aircraft-controls-151246
- https://assetstore.unity.com/packages/tools/physics/impact-deformable-4799
- https://80.lv/articles/a-realistic-vehicle-damage-system-created-in-unity
- https://forums.unrealengine.com/t/awbmegames0-mobile-optimize-free-low-poly-cars/2624138
- https://developer.microsoft.com/games/articles/2025/12/level-of-detail-vehicle-models-simplygon/
- https://launch-control-documentation.readthedocs.io/

**City**
- https://www.gamedeveloper.com/programming/open-world-on-mobile-with-unity
- https://assetstore.unity.com/packages/tools/terrain/easyroads3d-pro-v3-469
- https://assetstore.unity.com/packages/tools/level-design/cidy-2-55298
- https://assetstore.unity.com/packages/3d/environments/urban/fantastic-city-generator-157625
- https://assetstore.unity.com/packages/tools/modeling/mesh-baker-5017
- https://assetstore.unity.com/packages/tools/utilities/amplify-impostors-119877
- https://assetstore.unity.com/packages/tools/level-design/bakery-gpu-lightmapper-122218
- https://assetstore.unity.com/packages/tools/utilities/gpu-instancer-pro-290293
- https://assetstore.unity.com/packages/tools/terrain/world-streamer-2-176482
- https://marketplace.unity.com/packages/tools/terrain/world-streamer-2-176482
- https://assetstore.unity.com/packages/slug/312207
- https://assetstore.unity.com/packages/tools/terrain/microsplat-96478
- https://baogames.itch.io/skyscrapx
- https://superhivemarket.com/products/pbg-2
- https://80.lv/articles/long-awaited-procedural-city-generator-for-blender-is-now-available
- https://github.com/vvoovv/blosm
- https://www.sidefx.com/tutorials/city-building-with-osm-data/
- https://www.sidefx.com/faq/question/houdini-engine-plugin-free-for-unity-and-unreal/
- https://www.cgchannel.com/2026/07/esri-releases-cityengine-2026/
- https://kitbash3d.com/pages/cargo-pricing
- https://syntystore.com/products/polygon-city-pack
- https://about.my.games/blog/397-trim-sheets-tilemaps-and-terrain-how-we-remaster-game-maps
- https://www.patreon.com/posts/lets-talk-about-94999921
- https://dev.to/tamtranngoc/why-mesh-terrain-is-often-a-better-choice-than-unity-terrain-for-stylized-mobile-projects-1hja
- https://github.com/Ocean-View-Games/unity-mobile-performance-architecture/blob/main/docs/mobile-optimisation-guide.md
- https://oceanviewgames.co.uk/blog/posts/mobile-game-porting-guide
- https://nugglet.github.io/posts/2022/12/console_graphics_rendering_pipeline_genshin_impact
- https://www.docswell.com/s/UnityJapan/KWRPQ5-210617-unity-dojo20211mihoyozhenzhongyi

**Animation**
- https://raw.githubusercontent.com/JLPM22/MotionMatching/main/README.md
- https://motion-matching-for-unity.readthedocs.io/en/latest/
- https://uthana.com/blog/uthana-in-unity-ai
- https://mocaponline.com/blogs/mocap-news/mobile-game-animation-guide
- https://cascadeur.com/plans
- https://cascadeur.com/blog/view/cascadeur-2025-2-brings-massive-ai-inbetweening-workflow-upgrades
- https://rokoko.com/pricing/
- https://www.rokoko.com/insights/the-future-of-motion-capture
- https://help.move.ai/en/articles/8851451-move-one-pricing
- https://docs.move.ai/knowledge/move-ai-pricing-plans-credits
- https://www.autodesk.com/products/flow-studio
- https://www.quickmagic.ai
- https://www.itechguides.com/products/quickmagic/pricing/
- https://www.deepmotion.com/faq
- https://github.com/nv-tlabs/kimodo
- https://github.com/NVlabs/gem-x
- https://huggingface.co/nvidia/GEM-X/blob/main/README.md
- https://github.com/Tencent-Hunyuan/HY-Motion-1.0
- https://arxiv.org/html/2512.23464
- https://community.adobe.com/t5/mixamo-discussions/mixamo-faq-licensing-royalties-ownership-eula-and-tos/td-p/13234775
- https://quaternius.com/packs/universalanimationlibrary.html
- https://assetstore.unity.com/packages/tools/animation/gpu-instancer-pro-crowd-animations-323280
- https://assetstore.unity.com/packages/tools/animation/gpu-ecs-animation-baker-250425
- https://assetstore.unity.com/packages/tools/animation/mesh-animator-animate-massive-crowds-26009
- https://80.lv/articles/free-tool-for-baking-vertex-animation-textures-directly-in-unity
- https://assetstore.unity.com/packages/tools/animation/final-ik-14290
- https://assetstore.unity.com/packages/tools/physics/puppetmaster-48977
- https://assetstore.unity.com/packages/3d/animations/amplify-animation-pack-207911
- https://80.lv/articles/ai-motion-capture-startup-meshcapade-now-part-of-epic-games

**Audio and lip sync**
- https://elevenlabs.io/pricing
- https://elevenlabs.io/docs/overview/capabilities/sound-effects
- https://elevenlabs.io/docs/overview/capabilities/music
- https://elevenlabs.io/docs/api-reference/text-to-speech/convert-with-timestamps
- https://github.com/hecomi/uLipSync
- https://developer.nvidia.com/blog/nvidia-open-sources-audio2face-animation-model
- https://assetstore.unity.com/packages/tools/animation/salsa-lipsync-suite-148442

**Textures and materials**
- https://github.com/storytold/texturecraft
- https://github.com/storytold/materialcraft
- https://getartcraft.com/
- https://superhivemarket.com/products/ai-texturing
- https://github.com/yiboz2001/UltraTex
- https://github.com/sakalond/StableGen
- https://github.com/BoundingBoxSoftware/Materialize
- https://www.cgchannel.com/2018/10/free-tool-materialize-converts-photos-to-pbr-materials
- https://github.com/ubisoft/ComfyUI-Chord
- https://blog.comfy.org/p/ubisoft-open-sources-the-chord-model
- https://www.adobe.com/products/substance3d/apps/sampler.html
- https://helpx.adobe.com/substance-3d-sampler/release-notes/all-changes.html
- https://github.com/xinntao/Real-ESRGAN
- https://github.com/ByteDance-Seed/SeedVR
- https://seedvr2.net/blog/comparisons/best-ai-upscaler-comparison-topaz-flashvsr-seedvr2-supir-2026
- https://aiofm.info/en/guides/ai-image-upscaling
- https://create.roblox.com/docs/tutorials/curriculums/environmental-art/develop-polished-assets
- https://uvpackmaster.com/

**Game systems, pipeline and production**
- https://assetstore.unity.com/packages/tools/game-toolkits/invector-third-person-controller-shooter-template-84583
- https://assetstore.unity.com/packages/tools/game-toolkits/game-creator-2-203069
- https://assetstore.unity.com/packages/tools/game-toolkits/dialogue-system-for-unity-11672
- https://www.pixelcrushers.com/dialogue-system/
- https://www.yarnspinner.dev/
- https://assetstore.unity.com/packages/tools/utilities/easy-save-the-complete-save-game-data-serializer-system-768
- https://gameanalytics.com/pricing/
- https://pypi.org/p/mcpforunityserver
- https://game.ci/docs/github/activation/
- https://www.diversion.dev/pricing
- https://docs.github.com/en/billing/concepts/product-billing/git-lfs
- https://www.perforce.com/resources/vcs/helix-core-pricing
- https://en.wikipedia.org/wiki/Jack_Daniel%27s_Properties,_Inc._v._VIP_Products_LLC
- https://en.wikipedia.org/wiki/Grand_Theft_Auto_clone

### What could not be verified (folded together from all nine areas)

**Search coverage**
- The shared web-search budget ran out during the run. The AI 3D researcher made 4 searches, the pipeline researcher stopped part-way, and the game-systems researcher made none.
- Those areas rest on direct page reads, so coverage of niche or very recent tools is thinner.

**Not researched at all**
- Anchorpoint, Odin Validator, Blender 5.x FBX exporter changes.
- Opsive controllers, FMOD/Wwise, Unity Cloud Build, BrowserStack/AWS Device Farm, Unity Gaming Services.
- IARC age ratings, localisation, multiplayer.
- Road Architect, SceneCity, Gaia, MapMagic.
- CSM, Kaedim, Avaturn, MetaPerson.

**Performance numbers**
- No public numbers exist for the GTA mobile ports, Genshin Impact mobile, COD Mobile or PUBG Mobile (polygons, draw distance, pedestrian and car counts, streaming).
- The only shipped mobile open-world case study with numbers (TruckSimulation 16) dates from 2015-2017 on Unity 4/5.
- All per-frame budgets are proposals built from Arm, Meta Quest, Unity and blog figures. This covers draw calls, triangles, memory ceilings, crowd and traffic counts, pedestrian and vehicle triangles, bones, texture caps, clip counts and ragdoll limits.
- The "100-150 draw calls" rule comes from blogs. Meta's figures are for Quest headsets and conflict between Meta pages.
- The memory ceilings (600-700 MB / 0.9-1.2 GB) come from third-party guides.
- Per-texture megabytes are the researchers' arithmetic from Unity's ASTC bits-per-pixel table.
- ASTC device coverage: Google still says "over 75%".
- No iOS memory limits were found.

**Unity behaviour**
- The Unity 6 optimisation e-book PDF was not read.
- The 255-triangle convex MeshCollider limit is confirmed only in the 2018.4-2020.3 manuals.
- The newest LTS status is unclear: 6.3 LTS is assumed; 6.7 LTS was reported as "due this quarter" or in beta; a 7000.0 docs branch exists.
- Mesh LOD's limitation list differs between versions.
- Baked occlusion deprecation is noted on the 7000.0 page for projects created in 6.7+, with no named replacement.
- Not confirmed:
  - whether Skinned Mesh Renderers are excluded from GPU Resident Drawer (implied);
  - GRD's real low-end performance and its fallback on OpenGL-ES-only devices;
  - APV per-vertex performance on phones;
  - MaterialPropertyBlock's interaction with SRP Batcher and GRD (from prior knowledge);
  - Unity 6.3's per-renderer shader user value for tinting (seen as an API name by one researcher and only as a forum title by another; use material variants until confirmed);
  - Simple Lit having no metallic input (from knowledge);
  - Texture2DArray with ASTC performance on mobile;
  - mesh decals being cheaper than URP decals (no benchmark);
  - Apple Background Assets support in Unity and Addressables;
  - whether Unity Personal runs unattended in batch mode on a Hub-signed-in PC (expected yes);
  - exact ModelImporter property names for Mesh LOD and the exact Unity 6.3 import warning texts.

**Tripo, Meshy, Rodin and other AI vendors**
- Tripo P2 quality on vehicles and characters is untested, and its price conflicts between sources (0.20-0.30 USD vs 100 credits).
- Tripo H3.5 Preview is known only from third parties.
- Smart Segmentation availability on Tripo's own API is unconfirmed.
- Also unconfirmed for Tripo: refunds for failed tasks; whether the texture task can paint onto Forge's own UVs; the real rig and retarget credit costs and preset-clip commercial terms; the bone count of the `unity` spec; no T/A-pose generation parameter was found.
- Meshy 7.5 details come from a blog index and one article; Meshy's dollar price per credit is unknown.
- Rodin pricing and terms are third-party figures.
- Hunyuan 3.6 is known from one article. Hunyuan licence territory comes from secondary sources.
- TRELLIS.2 and Pixal3D on a 16 GB Windows card are unconfirmed.
- No independent test of any AI generator on vehicles or buildings exists. The wheel-separation ratings come from a Meshy employee. The list of typical AI car failures is from experience.
- Whether any vendor retopology preserves skin weights is unknown.

**Licences not read directly**
- CoACD (MIT vs Apache-2.0), UniRig, PartField, PartUV, Hunyuan3D-Part (terms and VRAM).
- uLipSync, Yarn Spinner, Real-ESRGAN, astcenc, SeedVR2, glTFast, model-viewer, MCP for Unity.
- NVIDIA Open Model License (Kimodo, GEM-X), HY-Motion, the MxM fork.
- Synty EULA on AI-made parts, UMA 2, MPFB assets as CC0.
- WheelForge (GPL vs MIT); Easy Collision's headless use.
- ElevenLabs music terms per plan; Rokoko Vision commercial terms.
- Mixamo terms (from an Adobe community FAQ, not the official terms page).
- Cascadeur free-tier rules (plans reportedly changed 4 Nov 2026).

**Store packages**
- Prices and Unity 6 compatibility come from store snapshots, several on sale and some with empty descriptions.
- Gley prices and benchmarks are not public, and whether v3 itself uses raycast suspension is unconfirmed.
- RCC Pro features, NWH damage, Invector and Game Creator 2 mobile performance, Game Creator 2 modules, CiDy 2 on Unity 6, Fantastic City Generator features, Bakery on Unity 6, the World Streamer 2 price and Amplify Impostors URP bakes on Unity 6 are unconfirmed.
- Whether any maintained police/wanted asset or "GTA starter kit" exists for Unity 6 could not be searched.

**Animation**
- The ARP Remap operators' scriptability is unknown and needs a probe on the director's PC.
- Kimodo and GEM-X have no FBX/BVH exporter, and GEM-X on Windows is unconfirmed.
- Unity's new animation system has no release date; its "60-86% less mobile CPU" figure is Unity's own single test.
- Move AI's credits per second conflict between its own pages. DeepMotion and QuickMagic prices come from aggregators.
- The mocap vendor's mobile animation-memory guide contains an arithmetic error.

**Pipeline and storage**
- UVCS pay-as-you-go rate above 25 GB; Unity Asset Manager's free storage after March 2026; the GitHub LFS free allowance (seen on a non-English page); Perforce's free storage cap; the Unity AI subscription price.
- Per-asset repository sizes are estimates.

**Legal**
- No lawsuits or takedowns against GTA-like mobile games were found, and case law was not searched.
- Nothing in this report is legal advice.

**Repository facts checked by the lead today**
- Forge's default `engines` is `["unreal", "unity"]` (forge/spec.py).
- Default generation is H3.1 v3.1-20260211 and rig v3.0-20260909; no v2.5 pin was found in forge/spec.py.
- The Unity profile already sets `spec: unity` and AO into BaseMap.
- The UVgami panel already offers PartUV (forge_bpy/uv.py).
- The vehicle mobile row is 20k / 8k / 3k triangles.
- Fix selected FX1-FX3 is complete per the task list.
- "No atlas-merge code" rests on a keyword search, not a full read.
- Google Play size limits were re-verified on Google's page: 500 MB base, 1.5 GB per pack, 4 GB install-time, 30 GB on-demand/fast-follow, 34 GB maximum.
