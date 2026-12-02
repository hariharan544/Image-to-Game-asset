# Forge: standing rules from the director

The director is a creative director, not a modeler. They are available to answer questions,
choose between options and review results. They do not do manual modeling, retopology,
painting or rigging work. Every tool must reach a good result on its own, fix its own mistakes
by logic it can explain, and ask the director only for decisions (what the asset is, how it
moves, which option looks right), never for hand work.

- Improve the tools, never hand-fix one model's bug. Fix the mechanism by principle.
- Topology follows docs/plan/PRINCIPLES.md (the director's four topology books, merged by
  topic, each rule with its mobile-game fit, how Forge applies it and a measurable check).
- Build universal tools: no constants tuned to one body; sizes as ratios of the local edge or
  the model size; the same result at any scale and in any run.
- Ask first, then build: an asset's type and intended use (hero, story NPC, pedestrian,
  animal, vehicle, machine, animated prop, static prop, building piece), how it moves, where
  its joints are and how close the camera gets decide its topology, rig and budgets.
- The game is a GTA-like open world for mobile, built in Unity (URP). Unity is the target;
  Unreal-only work is paused. See docs/plan/RESEARCH_MOBILE_OPEN_WORLD.md.
- Quality over speed: no buggy outputs. Every automatic change is checked before it is kept;
  a refused change leaves the mesh exactly as it was and says why in plain words.
- Panel rows are plain words, at most 44 characters each.
- Explain in plain words; give minimal PowerShell commands run in the project folder
  (Documents\Image-to-Game-asset). After a pull, the add-on is installed again
  with `.venv\Scripts\forge.exe install-blender-addon` (Blender closed).
- No AI model names or identifiers in code, comments, tests or commit messages.
- Keep usage lean: one build job at a time, a review per job, fixes only for real findings.
