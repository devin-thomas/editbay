# Finishing shots and reviewing them

## The hardest shot

Usually it is a hand on a prop: in the sample story, the keeper's hand bringing the match to the wick. Finish it first,
because the body, clothing and tests built for it carry the other shots.

- **Change the prop until the body can use it.** A bar across your own chest can't be gripped, because the forearm comes in
  parallel to it. Give the prop a handle and lean it toward the hand; 18 degrees was enough on the measured shot.
- **Solve contact on every frame.** Each finger closes until the hand meets the prop. Test at every half frame. The
  measured shot passed with no finger floating during the grip, the hand pressing at most 1.9 mm into the prop, and the
  wrist within 28 degrees sideways.
- **Build one body under one garment.** A good hand on an arm made of a tube beside a separate chest looks detached. One
  figure with one simulated garment fixes it.
- **Let the action travel.** The shoulder rises before the effort, chest and hips drop with it, the free arm answers two
  frames late. A still hip under a moving chest looks dead.
- **Compare with the version before.** A simulated garment can lose the stitching and creases an earlier one had, and
  only a side-by-side shows it. A reviewer who sees the new version alone will pass it.

## When it doesn't look real

1. Go through the film shot by shot and list what breaks belief, each with its time and what a real one does. A
   42 s film gave 15 findings.
2. For each finding, make a fixed reference still from the same frame, with a note on what to copy from it.
3. Group the findings by cause in the scene code before fixing any. Those 15 came from three shared causes and a few
   single faults: an effect with no source, a hero made of one fused mesh, and wide sets that were flat paintings the hero
   could not shadow or light. A fault that returns after each repair has a cause above it.
4. When the causes sit in the story or staging, go back to stage 2. The findings become the new film's acceptance list.

| Looks fake | Looks real |
| --- | --- |
| Water or fog that starts from nowhere, near white at night (197 of 255 beside a wall at 55) | It comes from a visible source, stays dark, and is bright only where it breaks or where the lamps that are there light it |
| Water or fog that stops at a straight line, or passes through the hero | It breaks round legs and props, spills over edges, and leaves a mark where it touched: foam rings, wet contact, a swirl |
| The hero stands evenly, arms hanging, in a strong wind | Weight on one leg, a lean, moving cloth, reflection and contact shadow at the boots |
| An aimed prop that points 7 degrees up at a target 33 degrees up | Eyes, prop, beam or shot, and the place it lands on one line |
| A hero who ignores something huge going past | A look up, a crouch, an arm raised |
| Flames that start away from what is burning | Flames from the wick or burner, smoke and heat off the surfaces near it, light that falls off |
| A close-up in warm darkness between cold night shots | The same weather, sky and lamps blurred behind it |
| Lightning that changes level on every frame | One flash decaying over 6 to 10 frames |
| A crowd in a neat oval | A ragged surge with stragglers and a few large ones near the lens |

## Render rules

- Any frame renders alone and twice the same. Values that a shot scales are reset to their built value on every call.
- Judge at the final motion-blur setting. A blur fault can pass on sheets made with 2 and 4 samples a frame and
  still shake the master: one moved it by up to 0.98 px, which a person sees at once. The fixed master measured 0.016 px.
- The measured masters used 32 blur samples a frame at 24 fps and 24 at 30 fps. Fast bright lights broke into rungs at 10, and the
  fastest frames of a close-up needed 64.
- Watch blur across cuts: a sample taken after the cut smears the first frame.
- Dark shots are judged at the smallest playing size.

## The cutscene review bar

Put this in the critic's `brief.md` in place of the general bar. Give the critic the film, this table and one paragraph
of story. Allow one finding per shot.

| Bar | Measured by |
| --- | --- |
| Exact length and frame rate; no black or freeze outside the fades | `av_qa.py` |
| No visible fault: broken surfaces, see-through or vanishing things, popping, jitter | runs of consecutive frames in every shot, the jitter gate |
| The hero is one clothed person in every shot | crops of shoulders, hands, feet and costume across shots |
| The film's big material behaves and has scale | runs of frames where it meets the hero, edges and props |
| The story reads with sound off | the story test |
| Hero, prop, threat and action read at the smallest size | a copy at that size |
| Loudness, true peak, no pops, each hit on its mark | `loudness.py`, and onset times against the score |
| It beats the scene it replaces | the two at the same moments, side by side |

Two rounds on the measured opening gave 18 findings, two of them serious, then 12 fixed, 6 partly fixed and one new
fault: a creature that vanished in plain view because it was hidden while still moving. Fix that kind at once, and check
the frames around it.

| Who | What they tend to catch |
| --- | --- |
| Reviewers | Broken surfaces, effects passing through the hero, a pinched arm, a jump cut, strobing light, things that vanish |
| The creator | Shaking frames, a prop that changes for no reason, a detached arm, a move that goes up and sideways before it goes forward |

Reviewers find what is broken. The creator finds what is wrong with the action and the story, so show them motion early,
and quote their words to the reviewer who checks the fix.

## Restaging an action

Give a big action four parts: set, build, release, and something to go toward. When the keeper heaves the lamp room door
open against the wind, for example, both hands and the back foot are planted before the hit, the wind strikes on the hit,
the body holds against it for 0.93 s, and then it goes through on one flat line toward a goal that is in frame. Without
the hold the viewer feels no force, and without the goal the move has no direction. Keep the camera beside the hero until
they are gone, so the pose is not hidden by the effects around it.
