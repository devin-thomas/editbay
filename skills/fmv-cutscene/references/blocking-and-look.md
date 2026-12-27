# Blocking in 3D and setting the look

## Why the blocked film comes before finished pictures

Separately drawn pictures drift. Across sixteen drawings of one treatment the main prop had three shapes, the set changed
height, effects started before anything caused them, and stone became wooden planks. Viewers read drift as story: a prop
that differs between two pictures seems to have moved by itself. In one 3D set there is one lighthouse, one lamp and one
moor, so the only things that change are the ones the story changes.

It also finds faults no drawing shows: a hero who reaches with the wrong arm, a prop that is out of reach, a moving part
that passes through the beam that holds it, and background objects that cross the set at 140 m/s.

## Build it

1. **One file of plain numbers** for the staging: shot starts, hits, positions, the paths of the hero, props, effects
   and creatures, in metres and seconds, each a function of film time. It imports no renderer, so tests can read it and a
   second film can be made from it: a version for weaker machines can reuse every cut, camera and timing.
2. **One set** of plain boxes at true distances, with the hero at their real build. Painted targets copy the stand-in,
   so a squat mannequin gives a child-sized hero.
3. **One camera entry per shot**: from, to, vertical field of view. Compose in the shape and at the smallest size players
   see. When a wider version exists, everything that matters stays inside the narrow one.
4. **Real quantities for the big event.** Work out where the light, water, fire or crowd comes from, how far it reaches
   and how fast it moves, with a textbook formula where one exists. On the measured opening the formula gave a front
   moving at 11.2 m/s that settled 0.2 m below the hero's floor, and that decided the staging. When the source is never
   chosen, the effect contradicts itself from shot to shot and every review finds it again.

## Staging tests

Write each world fact and each creator's note as a test over film time. These are worth having in most films:

| Test | Guards against |
| --- | --- |
| Shot starts equal the approved list | A cut moved by accident after approval |
| Shots follow on, fill the film and last at least 0.9 s | Gaps and flashes |
| Each hit sits on its cut, or inside its shot | A hit that lands on nothing |
| The main prop changes once, in one direction, and never changes back (the lamp is dark, then lit) | Props that seem to act by themselves |
| Nothing moving covers more than 4.25 m in a frame at 24 fps | Teleporting |
| Every threat is in its place at the central act, and accounted for before the shot ends | Threats that vanish off screen |
| The danger never passes through the hero, and clears them by a set distance (5 m on the measured opening) | Impossible survival |
| The hand is on the prop while it moves it, planted feet and fists stay put | Floating and sliding |
| The hero's big move stays on one line, climbs under 0.5 m before it reaches its first landmark, and starts only after the release | An approved note undone later |
| The giant shows above the fog in shot 1 | A setup nobody sees |

Freeze the shot list when the creator approves the blocked film. After that a cut moves only on their word. Cameras and
acting inside a shot can still improve: a whole action can be restaged with no cut moved.

## The look

Paint a target over a frame of each important shot: 12 of 18 on the measured opening. Give the image model exactly two images, the blocked
frame for camera, set and light, and the model sheet for the hero. Start every still from its own blocked frame, since a
still made from another still carries its mistakes. Put each beside its frame on the look sheet with what to take from it.

Builders match the target's mood, material and density. Position, scale and shape come from the blocked film.

Light the finished film as one set: one fixed key, a cool low fill, warm practical lamps, with materials at true
albedo (wet concrete 0.1 to 0.2, old steel 0.05 to 0.15). Paint skies and flat texture maps. A painting projected through
a camera fixes that camera and its light, and it can leave a doubled hero or a second lamp post in another crop.
