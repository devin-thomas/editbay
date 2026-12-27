# HyperFrames notes (house rules and gotchas)

Contract (verify details in `/hyperframes-core`):
- Root: `data-composition-id`, `data-width`, `data-height`, `data-duration`, and **`data-fps="60"`** (without it,
  snapshots quantize to 30 fps).
- Every timed element: `data-start`, `data-duration`, `class="clip"`. `data-track-index` is display-only in Studio.
- One paused GSAP timeline per composition, registered as `window.__timelines["<composition-id>"]`; positions are
  absolute seconds (`tl.to(el, vars, 12.4)`).
- Deterministic only: no `Date.now()`, no `Math.random()` (use a seeded generator), no network fetches mid-render.
- `<video>` muted, audio as a separate `<audio>`; editbay uses one `<audio>` carrying the finished mix.

## One note, one short render

- A note on one moment costs that moment: `hf.py render hf/ -o renders/note-3.mp4 --cue C07` (or `--window 77.9:98.2`).
  The frames match the full film's (largest difference 0.17 of 255 on a 2.9 s cue, 4.6 s against 12 s for the whole
  piece) and the audio is that part of the mix. Try every note of a round this way, lettered variants where the note is
  open, and render the film once when the picks are in.
- Start a render in the background and use one `hf.py wait OUT`; do the next independent step meanwhile (thumbnail,
  captions, description). Every poll costs a turn.
- `OUT.render.json` says which run, project and version made the file. `hf.py refresh OUT` renders again only when a
  source, a font, the version or the file itself has changed; use it to resume after a restart or a full disk.
- `--host NAME` renders on a machine from the config and brings the file back checked. Place renders by CPU: frames are
  browser captures and x264, and at 4K an Apple silicon Mac did 5.8 fps where a 12-core PC did 2.4 with its GPU at 4%.
  "Capture stalled" in a log is a retry; "Render failed" and the exit code are final. When every render stalls at frame
  0 on a Mac that has been up for days, restart it.
- Before a loop that keeps or rolls back by comparing renders, run `hf.py repeat OUT` once. It lists the frames that
  differ between two renders of the same project: that is the noise every later comparison has to allow for. 0.10.75
  gave 0 of 180 on the pin fixture and 0 of 90 on a page that calls `Math.random()`, which it seeds.

## The version

- `tools/hf_version.py` holds the one pinned version; `hf.py` and `hf_scaffold.py` read it. HyperFrames publishes several
  versions a day, so the pin moves on purpose: `uv run $EB/tools/hf_pin_check.py --versions OLD,NEW [--host NAME]` renders
  two graded clips, a one-frame flash, a font, a transparent clip and a mix, and compares the first frame after each cut
  with the second. Move the pin when the new version passes and every listed difference is explained.
- Colour grading needs 0.8.193 or later: 0.8.145 drew the first frame of the second graded clip without its grade.
  0.8.79 left the first frame of a transparent clip empty.
- 0.10 and later need Node 22.19. Text is drawn in the weights the page links: a body at 400 with only 650 and 800 linked
  comes out semibold, as in a browser (0.8.79 put a regular weight in). Link every weight you use.
- A file outside the project folder (`../shared/look.css`) is a 404 in 0.10, and for styles and scripts the render still
  exits 0. `hf.py render` lets in the ones the pages name; for `check`, `snapshot` and `preview`, keep them in the project.
- `preview` needs the link it prints: `hf.py preview --background`, then `hf.py preview --status --json` for a fresh one.

## Looking before rendering

- `hf.py snapshot hf/ --review -o qa/review` makes three kinds of sheet from the page itself: every beat, every cut from
  0.2 s before to 0.2 s after, and the film at phone size. Describe each beat in one sentence as a stranger would, naming
  every object; a shape you have to explain has failed.
- `check` now has a `craft` section: lines gone before they can be read, stretches where nothing changes, text under 28
  px, an empty first frame, and labels outside the safe zones of vertical platforms. They are warnings with a time and a
  selector. Fix each one, or mark a wanted hold with `data-hold` and captions with `data-track-kind="captions"`.
- When a person may have edited `hf/` by hand: `hf.py history --since mine --who editbay` shows what they changed. Begin
  your turn with `hf.py history begin --who editbay --label "<plan>"`, change one element with `hf.py timeline ... --plan`
  and then without it, and end with `hf.py history end`. Edit that project in place from then on; scaffolding it again
  would write over their work.

## Gotchas that each cost a re-render

- Animate transforms and opacity (`x`, `y`, `scale`, `rotation`, `opacity`). Letter-spacing, width, top/left snap
  to whole pixels and fail lint (`gsap_non_transform_motion`).
- A reveal that finishes early and then holds a static frame fails `sweep_static` in check: keep one element alive
  (something that belongs to the scene).
- Tag footage plates matrix-only (`-colorspace bt709`): full colour tags make Chrome colour-manage them darker.
- **No `backdrop-filter`:** it makes HyperFrames fall back to screenshot capture (a 4K render
  took ~3 min with blurred cards versus ~80 s at 1080p). Use a solid or semi-opaque surface colour instead; the
  scaffold must not emit `backdrop-filter: blur(...)`.
- **Burned captions:** animate each `.cap-line .w` span with opacity and colour only. Put any x/y/scale
  motion on the `.cap-line` wrapper so custom GSAP motion cannot overwrite a word's caption state.
- `check` skips the layout pass while lint has errors: re-run it once lint is clean, or overlaps stay hidden.
- Run checks through `tools/hf.py check ... --check-timeout 180`. When the browser prints nothing for that long, the wrapper stops it,
  exits 124 and emits JSON with `status: "PENDING"`, `phase`, `child_command`, and the last output. Fix the phase it names
  (a scene that never settles, a file that does not load) and run it again.
- Before a 4K render, `hf.py` prints free disk, the one-worker and multi-worker temporary-frame estimates, and the
  worker recommendation. Let it append `--workers 1` when auto workers do not fit; an explicit count is a warning to
  fix before rendering. One-worker streaming is the safe default near the estimate.
- `hf_scaffold.py --extra-css scenes.css` inlines that file into `index.html`. The generated HTML is the runtime source:
  rerun the scaffold after editing `scenes.css`, or patch the marked inline block and record the repair.
- For a 16:9 captioned proof, pass the same verified word array to `hf_scaffold.py --captions` and assert that the
  generated HTML contains `.cap-line` cues before rendering. Captions are a separate lower band, not an afterthought.
- Count-ups are seek-safe only when each value is a discrete timed clip or a proxy value derived from the current
  timeline time. Extract a mid-hold frame after seeking and confirm it is not the initial value; a live DOM counter that
  only worked after playing from frame 0 is a failure.
- Overlapping full-frame scene sections are intentional only with `data-layout-ignore` on every overlapping section and
  a note in the beat/build record explaining the crossfade. Everything else keeps passing the layout check.
- Maximum render rate is 240 fps. Motion blur: render two 240 fps passes offset by half a frame (`--variables`) and
  blend 8 samples per output frame with `tmix`, then master to ProRes 4444.
- Alpha overlays: `--format mov` (ProRes 4444) or `webm`; 4:2:2 dims saturated footage at seams, use 4:4:4.
- `h264_nvenc` into `.mkv` dropped a frame once; `-frames:v`/`-t` can cut the last audio packets: end streams with
  trim/atrim inside the filter graph.
- Kill leftover `chrome-headless-shell` processes after an interrupted render (check what they belong to first).
- Fonts: Google Fonts links load before capture; for renders that must match elsewhere, vendor the fonts into the
  project (the package ships `hyperframes-localize-fonts`) or use `--docker`.
- Studio for humans: `uv run $EB/tools/hf.py preview --background` (agent-safe), `--status`, `--stop`.
- **Put the mix back after every render** with `tools/remux_audio.py RENDER MIX --out FINAL`: it keeps every frame, fits
  the audio to the picture and measures the encoded file. A render lowers a mix whose peaks pass its ceiling: with peaks
  at 0 to +1 dBTP, 0.8.79 took the whole mix down 1.5 to 1.9 LU and 0.10.75 limits the peaks (0.2 to 0.6 LU); at or
  under -1.0 dBTP both left it within 0.1 LU. `--master --target -14` takes audio that is not at its level yet, such as a
  render's own -24 LUFS sound, through fit, loudness, one encode and measurement in that order.
- `--resolution landscape-4k` renders the same composition at 2x device scale: the way to make a 4K master from a
  1080p layout (fixed-pixel CSS stays correct).
- **Caption colors:** scaffold-generated caption tweens use explicit hex values, not `var(--muted)` or
  `var(--accent)`. Capture a mid-caption frame where a highlighted word should be visible; first/last frames are not
  enough.
- **Holds:** keep intentional hook holds in the motion sidecar; a scene whose DOM starts after a 3 s hook must
  not assert that it appears by 0.5 s. Sample the full transition set before delivery.
- **Portrait safe stack:** with a fixed caption band, positioned wrappers that have `left` and `right` use
  `width: auto`, rail nodes reflow vertically, and non-narrated notes under the caption band move or hide. Browser
  layout can pass while the encoded review fails, so inspect a portrait contact sheet after re-layout.
- **Orientation-aware text:** use the landscape `min_readable` threshold for a 1920x1080 composition and the
  portrait phone threshold for 1080x1920; do not apply the portrait minimum to both orientations.
- **Phone-safe labels:** secondary labels in a fixed progression card use short tokens such as `BASE`, `GROW`,
  `CAP`, and `NEW`; test the actual 170 px card at phone size before approving longer labels.
- **Blend fallback:** treat `mix-blend-mode` as an explicit render-cost choice. Replace nonessential grain
  with a non-blended texture; when blending is essential, record the screenshot fallback and budget its measured render
  time.
- **Local brand paths:** when CSS is copied into a local HyperFrames root, normalize `../fonts` references to
  `/brand/fonts/...` (or another path inside the root) and fail on missing local stylesheets before rendering.
- **Caption layering:** when burned captions intentionally sit over a scene card, allow overlap only on the
  caption text nodes or their caption zone, so the rest of the scene stays checked.
- **Portrait reflow:** after late portrait CSS changes, rerun the transition layout check, not just a hero
  snapshot; sampled transitions catch caption-to-artwork and inter-scene overlaps.
- **Readable utility type:** run the brand text gate before delivery; design portrait utility labels and
  diagram nodes at the full 36 px minimum, using two lines or wider nodes so every line passes.
- **Persistent shell lanes:** after widening a source chip, inspect frame 0 and every persistent-bug hold;
  reserve a separate upper-right chip lane and keep the bug at its brand anchor so opaque cards cannot cover shell art.
- **Caption allowances:** a caption wrapper's allowance does not reliably cover the evidence beneath it. Mark
  the caption layer and each intentionally covered evidence element with explicit `data-layout-ignore` (or the narrow
  caption-overlap attribute), then keep the text and visual gates mandatory.
- **Cue stacks:** cues sharing a visual zone need explicit lanes, or the previous cue must fade before the next
  enters (for example, a 0.18 s crossfade). Record intentional full-frame overlap on every overlapping section and in
  the beat record.
- **Warnings still need evidence:** duplicate-media, nested-cue, and caption-tween warnings are not blockers by
  themselves, but record their exact classes and require clean `hf.py check`, text gates, and encoded proof before render
  approval. Rerun the transition check after the final layout repair.
- **Generated caption spacing:** join caption word spans with literal whitespace and quote every generated
  attribute selector. Capture a mid-caption highlighted word to prove the gaps and selector path render correctly.
- **Hide with opacity, never visibility:** the runtime manages visibility on every timed clip, and GSAP
  `visibility`/`autoAlpha` toggles on elements inside clips left HUD counters hidden after backward seeks
  (GSAP alone seeked them right). Step an element out with opacity fromTo pairs
  (`tl.fromTo(el, {opacity: 1}, {opacity: 0, duration: 0, immediateRender: false}, t)`). HyperFrames' lint catches
  this only on clip elements; `hf.py check` fails it anywhere in a timeline script (`seek-visibility`).
- **Clip edges on the frame grid:** write `data-start`/`data-duration` as k/fps with 6 decimals. The
  renderer snaps a clip edge to its frame only within 0.001 frames: 94.967 (3 decimals) for frame 5698 at 60 fps
  (94.96667) stayed a frame late, and two cutaways opened on one black frame. `hf_scaffold.py` writes frame times;
  `hf.py check` fails any edge off the grid (`frame-grid`).
- **Embedded fonts only:** name families HyperFrames maps (JetBrains Mono, Inter, ...; the compiler lists
  them) in `font-family` longhands (a `var()` in one is fine; `font:` shorthands are not read). A
  `'ui-monospace, monospace'` stack has no mapping, so each machine rendered its own face; the compiler only warns on
  stderr, and `hf.py check` makes it an error (`font-mapping`). A brand with no mono font gets JetBrains Mono from
  the scaffold.
- **Nothing before 0:** a tween placed at a negative time (`tl.to(el, vars, -0.6)`, easy to write when shifting
  the phase of an ambient loop) makes GSAP move every other tween later. A box due at x 252 at 1.5 s had not moved. Start
  it at 0 and set the phase in the from values; `hf.py check` fails the call (`negative-position`).
