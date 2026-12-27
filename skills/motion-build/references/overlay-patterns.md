# Overlay patterns

| Pattern | When | How (scaffold kind or custom) |
|---|---|---|
| Card beside the face | a name, product, or claim while a person talks | `side-card` in the free zone on the side they point or look toward; icon + title + subtitle |
| Word highlight band | the line that is the point of the video | `word-highlight` in `bottom`: each word's marker grows as it is spoken |
| Lower third | who is speaking, where, a source | `lower-third`; hold the brand's read time |
| Step card + rail | teaching a sequence | `step` cards ("2. Ask the user") on one side with a `custom` rail of all steps on top, the active step lit |
| Bullet build | a list the voice walks through | `bullet`; items stagger on their anchors |
| Proof panel | "prove it on screen" | `image-panel` with a real screenshot or screen recording and an honest label |
| Lift | something small in the footage is named (a gauge, a button, a line of code) | `lift` with `crop`: that part of the footage, large, in sync |
| Takeover | a chapter change or a big number | `takeover` (`zone: full`, `cover_face` when over footage); footage under it ends where it starts |
| Brand mark | a promo or a series | `logo.bug` in the brand file: `{"file", "corner", "size_px"}`, up for the whole piece, inside the safe zone |
| Now-playing credit | the creator's own music plays | `now-playing` with `title`, `artist`, cover `src` and `tuck_on`: enters large, shrinks into its corner on the spoken phrase |
| Round pip face-cam | course-style: talking head shrinks to a corner over slides | custom: wrap the base video in a div and animate the wrapper's scale and x/y into a circle mask; never animate the timed video element itself |
| Split whiteboard | explain-it-simply edits | custom: left half a drawing surface (SVG paths revealed with stroke-dashoffset), right half the speaker |
| Captions | accessibility and shorts | `--captions WORDS`: one word lit at a time; 42 characters a line, 24 in portrait |
| Notation captions | game inputs, keys, formulas said aloud | `icons` in the caption options: `{"3 h": ["n/3.svg", "n/h.svg"]}`; the pictures appear on the word |
| End card | every deliverable | `end_card.py` after the render: one canonical image, checked on the last frame |

Legibility over footage: text never sits on moving footage without a card, a shadow band, or a dim behind it.
`face_clear.py --mode captions` measures it on the render, since a dark shot can turn white a second later.
Phone check: the smallest text must still read on a 390 px wide preview.

## Vertical re-layout

Treat 9:16 as a new layout. Text, cards and captions live in the delivery profile's safe zone. The default holds for
Shorts, Reels and TikTok together: x 120-888 and y 288-1248 on 1080x1920, ending at x 800 below y 840, where the button
rail is. Pictures and footage may run past it. `--remap left=upper,right=lower` moves a landscape sheet into the two
halves of that zone, above the captions; scale type for a phone.

## Vertical talking head

`--screen screen.mp4 --cutout talk.mp4 --captions words.json --size 1080x1920` stacks, top to bottom: the screen recording
as a card (1024x768 at y 150 for a 4:3 screen), the captions under it, and the presenter without the room at the bottom
(851 px wide from y 982). The screen is most of the picture. A presenter video is matted once with HyperFrames'
background removal, about ten minutes for two minutes of footage, and kept in `mattes/` under the hash of its source: a
new caption or card renders again without matting again. A stretch with no screen shows the presenter larger, with cards
above the head.

## Where a composited element sits in the shot

An element taken from a game, a render or another film gets a role in the scene, written in the cue's `treatment`:

| Place | What it needs |
|---|---|
| Behind the performer | a matte of the performer above it (`remove-background`), and the element's own light close to the room's |
| On a surface (a desk, the floor, a wall) | the surface tracked or a locked-off shot, a contact shadow, and a real size: about what the object would be there |
| On a hand or a path | the hand followed frame by frame; the effect starts on the gesture's extreme (`faces.py --gesture`) |
| As a gauge or meter | a fixed corner inside the safe zone, the same corner whenever it returns |
| Replacing the background | the performer's matte, and motion slower than the performer's |

The footage stays the subject: an element never covers the shot just to be seen. Plan its whole path, since a jump that
starts low leaves room above its top. When the shot comes back, the element is where it was. Render the layer alone and
run `face_clear.py --mode overlay --overlay layer.mov --faces media/NAME.faces.json [--same 2.0:9.5]`: it fails a layer
cut off by the frame, over the face, or in another place on the second visit.

## Plate colour

Compare a rendered frame with its source frame before building on a full-frame plate:
`face_clear.py --mode colour --source plate.mp4 --render draft.mp4`. In one project full bt709 tags made the browser draw
plates darker, and matrix-only tags (`-colorspace bt709` alone) kept them; in another an untagged clip looked off beside a
tagged one. The measurement settles it for the file in hand.
