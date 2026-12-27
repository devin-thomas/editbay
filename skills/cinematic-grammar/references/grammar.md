# Grammar

Rule names refer to the `rules/`, `blueprints/` and `transitions/` folders of HyperFrames' own `hyperframes-animation` skill (install HyperFrames' skills with `uv run $EB/tools/hf.py skills update`). "Camera layer" means a wrapper element around the scene: move it, and the content stays put.

## Mood map (starting sets)

| Intent | Size | Move | Angle | Lens | Light | Color | Exit |
|---|---|---|---|---|---|---|---|
| Reveal / awe | wide → extreme wide | pull-out or crane up | low → eye | wide | backlight, rim | warm highlights | hold, then match cut |
| Tension / unease | close, off-center | slow push-in | dutch or high | long | hard side key, deep shadow | desaturated, cool | smash cut |
| Intimacy / trust | close-up | none or slow drift | eye level | long, shallow focus | soft key, wrap | warm, low contrast | dissolve |
| Power / confidence | medium, centered | slow push-in | low | normal | top key, rim | high contrast | whip or match cut |
| Energy / launch | alternating close and wide | fast push, whip pans | varied | wide | bright, even | saturated brand | cut on beat |
| Clarity / explain | medium or insert | none, or track with subject | eye or overhead | normal | flat, even | neutral + one accent | push transition |
| Nostalgia / memory | medium | slow drift | eye | normal, soft | haze, bloom | faded, warm grade | fade or dissolve |
| Scale / spectacle | extreme wide | orbit or flythrough | high → overhead | wide | directional sun | natural | continuous move into next |

## Shot size

| Name | Reads as | Build |
|---|---|---|
| Extreme wide | place, scale, loneliness | camera layer at scale 0.5-0.7; subject under 10% of the frame |
| Wide | context, geography | subject fills 25-40% |
| Medium | action plus some context | subject fills 50-70% (default for UI demos) |
| Close-up | emotion, importance | subject fills 80%+ and crops its own edges |
| Insert / detail | "look at this" | `coordinate-target-zoom`, or a punch-in (hyperframes-keyframes) |

## Camera move

| Name | Reads as | Build |
|---|---|---|
| Push-in (dolly in) | growing importance or tension | scale the camera layer 1 → 1.08-1.25, `power2.inOut`; 3D: `camera.position.z` on the timeline |
| Pull-out | reveal, context, release | reverse of push-in; `zoom-out-workspace-reveal` |
| Pan / tilt | scanning, following | translate the camera layer; `spatial-pan-stations` |
| Tracking | alongside the subject, momentum | the camera layer follows the subject's x with a lag |
| Crane / pedestal | rise into revelation | translateY plus scale; 3D: camera y with lookAt fixed |
| Orbit (arc) | inspection, hero product | `orbit-3d-entry`; Three.js: camera on a circle, keep the angle 35-55° |
| Flythrough | journey, scale | `3d-camera-flight`, `camera-journey`, `multi-phase-camera` |
| Whip pan | sudden shift, energy | `motion-blur-streak` across the seam, 6-10 frames |
| Dolly zoom (vertigo) | realization, dread | background scales up while the subject's scale holds (CSS layers), or 3D `fov` and `z` moving in opposite directions |
| Handheld | urgency, documentary | seeded noise on x/y/rotation at small amplitude (seeded, never `Math.random`) |
| Locked-off | calm, observation | no camera move; motion only in the subject |

## Angle

| Name | Reads as | Build |
|---|---|---|
| Eye level | neutral, honest | default |
| Low | power, heroism | 3D: camera below the subject, looking up; 2D: perspective tilt `rotateX(-8deg)` on the camera layer |
| High | vulnerability, overview | the reverse |
| Overhead (top-down) | pattern, plan, map | flat layout; 3D: camera straight down on small objects only (never on a large surface) |
| Dutch | unease, instability | camera layer `rotate(4-10deg)` |
| POV | put the viewer inside | cursor or UI from the user's view; `camera-cursor-tracking` |

## Lens

| Name | Reads as | Build |
|---|---|---|
| Wide (short focal length) | space, energy, distortion near the edges | 3D `fov` 60-80; 2D: larger parallax spread between layers |
| Normal | natural | `fov` 40-50 |
| Long (telephoto) | compression, voyeur, intimacy | `fov` 15-25 with the camera far back; 2D: small parallax spread |
| Shallow focus | isolate the subject | `depth-of-field-blur`: blur the background layers |
| Rack focus | shift attention between two things | animate blur from subject A to subject B |

## Light (in 3D, or as 2D gradients and glows)

| Name | Reads as | Build |
|---|---|---|
| Soft key + rim | premium product | Three.js: large-area key at 45° to one side, rim light behind, low fill |
| Hard side key | drama, tension | a single directional light at 80-90°, deep shadows |
| Backlight / silhouette | mystery, reveal | light behind the subject; bloom (`ambient-glow-bloom`) |
| Top light | interrogation, power | directional light from above |
| Even / flat | clarity, UI | ambient plus a hemisphere light |
| Practical glow | warmth, place | point lights at the objects; `ambient-glow-bloom` |

## Color and grade

| Name | Reads as | Build |
|---|---|---|
| Teal / orange | blockbuster warmth | shadows lean cool, highlights warm; overlay a gradient with a blend mode |
| Desaturated cool | tension, clinical | CSS `saturate(.6)` plus a cool tint |
| Monochrome + one accent | focus | grayscale everything except the brand accent |
| Faded / lifted blacks | memory, nostalgia | raise the black point; `media-use` LUTs for footage (if installed) |
| High contrast | confidence, punch | `contrast(1.2)` and deep blacks |

## Transition (how a shot leaves)

| Name | Reads as | Build |
|---|---|---|
| Hard cut | energy, time skip | cut on a beat |
| Match cut | continuity of idea | same shape, size, and position on both sides of the cut; `card-morph-anchor`, `scale-swap-transition` |
| Smash cut | shock, contrast | a loud cut to the opposite energy |
| Foreground wipe | seamless carry | an object moves toward the camera and fills the frame with the next scene already underneath (`transitions/css-cover`) |
| Whip | speed | see Whip pan |
| Dissolve | passage of time, softness | `transitions/css-dissolve` |
| Push | sequence, next step | `transitions/css-push` |
| Iris / radial | playful focus | `transitions/css-radial` |
| Glitch | digital, disruption | `chromatic-glitch` |
