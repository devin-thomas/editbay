# Routes

Every route starts with the brief and ends with render-verify, delivery-pack and skill-retro. "Host" is the machine that
runs transcription, cloned voice and downloads (a GPU workstation when there is one); the rest runs where renders run.

| Request | Chain | Host work |
|---|---|---|
| Edit my talking-head video (graphics, B-roll, polish) | footage-intake, transcript-reconcile, rough-cut, lock the cut, beat-sheet (faces), broll-sourcing, branded-logos (when products are named), sound-bed, motion-build, render-verify (face-clear), delivery-pack | ASR |
| I will record it, help me plan: talking to camera, a live build, a course segment | [on-camera-outline.md](on-camera-outline.md): outline, three to five simple slides, a guide page for the phone; after the recording, the talking-head route | ASR |
| Cut my mistakes and pauses only | footage-intake, transcript-reconcile, rough-cut (FCPXML for the editor) | ASR |
| Show each product's logo when I say its name | transcript-reconcile (brand spellings in the glossary), branded-logos, render-verify | ASR |
| Narrated explainer from a script or topic | voiceover, transcript-reconcile (script as third source), beat-sheet, broll-sourcing, sound-bed, motion-build, render-verify, delivery-pack | cloned voice, ASR |
| Vertical short that explains one thing | [shorts-explainer.md](shorts-explainer.md): voice or the host's take, transcript-reconcile, beat-sheet, app-capture, broll-sourcing, sound-bed, motion-build at 1080x1920, film-critic, delivery-pack (9:16) | cloned voice, ASR |
| Music video from performance footage: takes of an artist rapping, singing or playing to a track | style-music-video (sync, weighted hits, cut plan, exposure), footage-intake, motion-build, render-verify, delivery-pack | stems |
| Plan a music video shoot: shot list, frame rates, lighting | style-music-video, [plan-the-shoot.md](../../style-music-video/references/plan-the-shoot.md); after the shoot, `av_align.py` shows which parts of the song each take covers | |
| Music promo on a supplied song: app or product trailer, sizzle reel, intro, outro, interstitial, ident (16:9 and 9:16) | style-music-promo (map the track first: `track_map.py`), app-capture (real product UI, synced by its own clock), sound-bed, beat-sheet (bars, lyric anchors), broll-sourcing (catalog art; glass-logo plates via `glass_logo.py`), motion-build, render-verify (beat-align and clock sync), delivery-pack (both aspects) | stems; Blender plates take longest, so settle the aspects before rendering them |
| Showreel, sting, or music-led piece | reference-to-style (when a reference is given) or a style skill, sound-bed (bed first: the grid drives the cuts), beat-sheet (beat cues), motion-build, render-verify (beat-align), delivery-pack | |
| Funny, personality-driven talking head | style-edit-talks-back on the talking-head route | ASR |
| A pre-rendered story cutscene for a game | fmv-cutscene | the 3D render, on the GPU |
| Another pre-rendered 3D shot: a product in 3D, a title sequence | cinematic-grammar (a shot spec per beat), a three.js or Blender project that renders every frame from its time, sound-bed, render-verify, film-critic on the master, delivery-pack | the 3D render, on the GPU |
| Reel from a big folder (event, streams) | footage-intake (big folders), transcript-reconcile (turbo), candidate selection, rough-cut per select, beat-sheet, sound-bed, motion-build, render-verify, delivery-pack | extraction and ASR, where the files live |
| Clip page: many short posts from long footage, on a schedule | short-form-clip-pipeline (rights and owner approval first), then per clip: rough-cut or a written ffmpeg spec, motion-build when it needs graphics, delivery-pack (9:16) | posting runs in the owner's tool |
| Captions only on existing footage | transcript-reconcile, then HyperFrames `/embedded-captions` or delivery-pack captions | ASR |
| "Make something like this video" | reference-to-style, then the showreel route with the new style | |
| Change something in a video you delivered | [revision-round.md](revision-round.md) | |

## What each kind of piece is judged on

- **A promo, trailer or showcase** sells a feeling. Name one finished reference in the brief and compare the draft with
  it side by side. Plan real product or game material, camera or depth movement in most shots, a transition that carries a shape,
  colour or motion across each chapter change, a different layout per scene, and one hero moment that gets room.
- **An explainer** teaches. One idea on screen at a time, a label where it helps, and the thing itself behind every
  claim.

## With any route

- Motion or generated shots: cinematic-grammar names the shot for each beat before motion-build or a video-model
  prompt.
- HyperFrames' own workflows (`/talking-head-recut`, `/music-to-video`, `/faceless-explainer`,
  `/product-launch-video`) suit a request that is exactly one of theirs. Keep the brief, render-verify and delivery-pack
  around them.
