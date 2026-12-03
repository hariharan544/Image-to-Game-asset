# Test assets: what to generate in Tripo

These models are Forge's real test set: every tool is tuned and checked on them, not only on
synthetic test bodies. One model per kind; each one tests something different.

## How to generate each one

- Text to 3D (or your own concept image), the highest detail Tripo offers, PBR texture on.
- Do NOT use Tripo's low-poly or quad output: Forge does its own retopology and needs the dense
  original.
- Where Tripo offers "generate in parts", make the car, the chair and the machines both ways
  (one in parts, one as a single mesh): Forge must handle both.
- Download as GLB. Keep the concept image or the front view Tripo made.
- To send them here: put the GLB files (and images) in the project's `share` folder and run
  `.venv\Scripts\python tools\split_files.py`, then upload everything in `share\parts`, at most
  five files per message.

## The prompts

1. **Car with interior** (player car: you sit in it)
   > A modern four-door city sedan car, realistic game asset, doors closed, front wheels straight, clear glass windows showing a detailed interior with front and rear seats, a steering wheel and a dashboard, separate wheels with tyres and rims, headlights and tail lights, a license plate area, no driver, single object, no ground plane, centered.

1b. **Enterable car** (doors, bonnet and boot open, so their insides and the frames exist)
   > A modern four-door city sedan car, realistic game asset, all four doors, the bonnet and the boot opened on their hinges so the inside of each door, the door frames and the sills are visible, a full interior with seats, a steering wheel, a dashboard and pedals, no glass in the windows or the windscreen, separate wheels with tyres and rims, no driver, single object, no ground plane, centered.

   Why: a car the player gets into needs doors that open. A car generated with closed doors
   has no inner door panels and no door frames, so they would have to be invented. With the
   doors open the AI makes them, and Forge cuts each door off at its hinge. Glass is left out
   on purpose: Forge adds it back as its own see-through part over each window opening.

2. **Car without interior** (traffic car: seen from outside only)
   > A compact hatchback car, realistic game traffic vehicle, doors closed, wheels straight, dark tinted opaque windows with no interior, separate wheels with tyres and rims, headlights and tail lights, single object, no ground plane, centered.

3. **Motorbike** (thin parts, spokes, handlebars)
   > A street motorcycle, realistic game asset, standing upright with both wheels straight, no rider, handlebars straight, single object, no ground plane, centered.

4. **Wooden box**
   > A wooden storage crate, game prop, planks with small gaps between them and metal corner brackets, closed lid, realistic worn wood, single object, no ground plane.

5. **Normal street prop**
   > A metal street trash bin with a hinged lid, city game prop, realistic, slightly dirty paint, single object, no ground plane.

6. **Chair**
   > A wooden dining chair with four straight legs, a flat seat and a backrest with vertical slats, realistic game prop, single object, no ground plane.

7. **Realistic dog** (four legs)
   > A realistic adult German Shepherd dog standing in a neutral pose on all four legs, legs straight and slightly apart, head looking forward, mouth closed, ears up, tail hanging relaxed, short fur, full body visible, no ground plane.

8. **Mutated creature with no symmetry**
   > A mutated creature with no symmetry: one oversized muscular arm and one thin withered arm, bony growths on one side of a hunched back only, three eyes placed unevenly, a lopsided jaw, standing on two legs of different lengths, dark fantasy game enemy, full body, no ground plane.

9. **Larger-than-life stylized mythical pet**
   > A cute stylized baby dragon pet with a large head, big eyes, short horns, small wings folded on its back and a long tail, standing on four legs in a neutral pose, mouth closed, cartoon game style, full body, no ground plane.

10. **Large stylized mythical creature** (heavy, big hands and feet)
    > A giant stylized stone troll with huge hands and feet, a big belly, small tusks and a heavy brow, standing upright in an A-pose with arms 45 degrees down and away from the body, mouth closed, cartoon game style, full body, no ground plane.

11. **Human male**
    > A realistic adult man, average build, casual city clothes: a t-shirt, jeans and sneakers, short hair, standing in an A-pose with arms 45 degrees down and away from the body, legs slightly apart, feet flat on the ground, palms facing down, fingers apart, mouth closed, eyes open, neutral face, symmetric, full body, no ground plane.

12. **Human female** (long hair, separate clothing layers)
    > A realistic adult woman, average build, casual city clothes: a hoodie, trousers and sneakers, long hair tied back in a ponytail, standing in an A-pose with arms 45 degrees down and away from the body, legs slightly apart, feet flat on the ground, palms facing down, fingers apart, mouth closed, eyes open, neutral face, symmetric, full body, no ground plane.

13. **Human with accessories** (things that are separate pieces)
    > A realistic young man wearing a baseball cap, a backpack, a wristwatch and headphones around his neck, casual clothes, standing in an A-pose with arms 45 degrees down and away from the body, mouth closed, full body, no ground plane.

14. **Mechanical hand**
    > A robotic mechanical hand and forearm, hard-surface sci-fi, visible finger joints with hinges and pistons, metal and rubber parts, fingers straight and spread, palm facing down, single object, no ground plane.

15. **Machine with moving parts**
    > A small industrial hydraulic press machine with a piston that moves up and down, a pull lever on the side and a round valve wheel, realistic game prop, single object, no ground plane.

16. **Animated prop** (one hinge)
    > A parking barrier gate: a control box with a long red and white striped barrier arm attached to it by a hinge, arm horizontal, realistic city game prop, single object, no ground plane.

17. **Building piece** (modular, straight edges)
    > A modular building wall section for a city game: a 4 metre wide brick wall piece with one window and one door, flat back, straight edges and square corners, realistic, no ground plane.

18. **Weapon**
    > A semi-automatic pistol, realistic game weapon, side view, single object, no hands, no ground plane.

The bull stays the first test subject.
