---
name: motion-build
description: Build the motion for an edit in HyperFrames from a checked beat sheet. Scaffolds a composition with exact cue timing and the brand's tokens (a plain ground, cards beside the face, legible type, captions, transform-only motion, one mixed audio track), then layers taste on top, and gates it with hyperframes check and a timed text check before rendering drafts and masters. Use when adding motion graphics, overlays, captions, lower thirds, kinetic type, or animated scenes to a video, or building a motion piece from a beat sheet; after beat-sheet, before render-verify. HyperFrames' own skills own the authoring contract; this skill owns editbay's conventions.
---

# Motion build

The beat sheet decided what happens when; this builds it. Scaffold first so timing and legibility are right by
construction, then spend taste on the scenes that carry the idea. HyperFrames' skills (`/hyperframes`,
`/hyperframes-core`, `/hyperframes-animation`, `/hyperframes-cli`) are the reference for anything this file does
not say; install them with `uv run $EB/tools/hf.py skills update`, once, when
installing editbay.

Paths: `$EB` is the editbay root, the folder holding `skills/` and `tools/` (`../..` from this skill's folder). Tools run as `uv run $EB/tools/<tool>.py`.

## 1. Scaffold

```bash
uv run $EB/tools/hf_scaffold.py --beats beats/beats.resolved.json --brand BRAND.json --out hf/ \
  --audio sound/mix.wav [--base media/talk.mp4] [--captions cut/words.cut.json --caption-options beats/captions.json --faces media/talk.faces.json] \
  [--screen media/screen.mp4 --cutout media/talk.mp4] [--profile shorts] [--background flat|grid|glow] \
  [--look NAME] [--asset NAME=PATH ...]   # --look: for a brand whose JSON defines "looks"
```

It runs `hyperframes init` if needed, copies media into `hf/assets/`, writes `hf/index.html` (one element per cue,
id = cue id, timed with `data-start`/`data-duration`), and copies the beat sheet's motion sidecar next to it. Brand
tokens become CSS variables. Audio is the finished mix from sound-bed (the base video is muted), so loudness is decided
in one place. What the scaffold settles:

- **Ground:** flat, in the brand's `background.color`; plain black for the shipped brands. A grid or glow appears when the
  brand's `background.style` or `--background` asks for it.
- **Headings:** one line that names the thing. A label in the sheet is written into the heading.
- **Safe zone:** cards, captions and the brand mark stay inside the delivery profile's `safe_zone`, button rail included.
- **Captions:** the lines `captions.py` makes, the same for the burned captions and the subtitle file: names kept
  with their numbers, each up at least 1 s. `beats/captions.json` holds this video's `fixes`, `keep` phrases, `icons`
  (notation drawn as pictures) and `numbers`: `numerals` ("3 tools", the default) or `spoken` ("three tools").
  `--numbers` on the scaffold or on `captions.py --options` writes that choice there. A fix that matches nothing stops the build
  and names the closest words. Each line stands on a backing that keeps its words readable over any footage, at the foot
  of the safe zone, or above the speaker when the face is there. The face map is the beat sheet's `faces`, or made
  from `--base`. When it finds nobody and someone is on camera, the tool says where to write their box.
- **Fit:** type is set smaller when a zone is too small for its words, down to the brand's phone minimum. A text that still
  does not fit is named, to be shortened.
- **Jumps in the cut:** a `punch-in` cue scales the footage at its join.
- **Brand mark:** `logo.bug` in the brand file puts the mark in its corner for the whole piece.

For a brand with `looks`, the look's and the shell's stylesheets and fonts are copied under the render root, with font URLs
as `/brand/fonts/...`; a missing stylesheet stops the scaffold and names the file. Pass approved evidence or logo files with repeatable
`--asset NAME=PATH` and keep the extension in `NAME` (for example, `logo.png=assets/logo.png`); rerunning the scaffold
preserves existing project-local assets.

**Done when:** `hf/index.html` exists and `uv run $EB/tools/hf.py lint hf/` reports no errors.

## 2. Dress the scenes

Keep the scaffold's timing; change the look. Replace defaults where the idea needs a custom scene (`kind: custom`
cues carry their own `html` and `js`, with `S` and `E` bound to the cue's start and end). House rules and the
gotchas that each cost a re-render: [references/hyperframes-notes.md](references/hyperframes-notes.md). Patterns for
the common overlays, the vertical talking-head layout and where a composited element sits in a shot:
[references/overlay-patterns.md](references/overlay-patterns.md).

Read every on-screen line once as copy: it says what the thing is or does, in plain words, one heading per card. Colours
and faces come from the brand file, logos keep their own colours, and a colour taken from the footage for an effect goes
in the brand's `palette.effects`. For a component that repeats (a card face, a row, a node), render one still at 390 px
wide and answer two written questions about it, such as "can each rank be read?" and "does any line cross a letter?",
before making the rest.

**Done when:** every cue's scene says its idea at a glance, and every flourish you added is in the beat sheet with
`"origin": "agent"`.

## 3. Check before rendering

```bash
uv run $EB/tools/hf.py check hf/ --json --at 0 --at-transitions --check-timeout 180
uv run $EB/tools/text_check.py hf/ --brand BRAND.json --beats beats/beats.resolved.json --dwell
uv run $EB/tools/brand_logos.py --check-screen hf/
uv run $EB/tools/hf.py snapshot hf/ --at 1.2,4.8,9.5
```

Run HyperFrames only through `hf.py`: it pins the version and removes paid-service keys from the environment, so no
frame can go to a vision API (it also adds `--describe false` to snapshots). `check` runs lint, runtime, layout,
contrast, and the motion sidecar in one pass; when lint fails it skips layout, so re-run it after lint is clean. Fix
errors in the HTML; an overlap the design is built on carries `data-layout-allow-overlap`.

`text_check` fails small text, split words, text outside the safe zone, labels above headings, colours and fonts the brand
does not have, numbers without their source, and right-to-left text without a direction. `--dwell` plays the timeline and
times every line: 0.3 s a word and never under 1 s fully visible, and nothing moving across it. A finding about time prints the
start and end that fix it, one about place the move that does; `--fix --beats beats/beats.json` writes them into the composition and the sheet and measures
again. Run it before the first render: reading time and crossings were 8 of the 9 blocking faults in three reviewed
shorts. `--check-screen` lists brand names on boards, tables and cards that have no logo beside them. Snapshots at hero moments
are the cheap look before a render; read them together. Each `snapshot` writes a folder of its own under
`hf/.hyperframes/artifacts/snapshots/` and prints its path.

The version is pinned in `tools/hf_version.py` for check and render alike. Keep intentional hook holds in the motion sidecar honest: a scene whose DOM starts after a three-second hook cannot assert
that it appears by 0.5 s. Sample transitions even when the full pass is slower.

**Done when:** `check` exits 0, `text_check --dwell` passes, and the hero snapshots look like the plan.

## 4. Render drafts, then the master

```bash
cd hf && uv run $EB/tools/hf.py render --fps 60 --quality draft -o ../renders/draft.mp4       # iterate
cd hf && uv run $EB/tools/hf.py render --cue C12 -o ../renders/note.mp4                       # one changed moment
cd hf && uv run $EB/tools/hf.py render --fps 60 --quality high -o ../renders/review.mp4       # to render-verify
```

Drafts for iteration, `high` for review and delivery; `--docker` when the render must match another machine
bit-for-bit. Masters above 1080p (4K for YouTube): render at the master size, then make the review copy by
downscaling, never the reverse. Motion blur, ProRes 4444, and alpha overlays: see the notes.

On the render, over footage: `face_clear.py --mode captions --render renders/review.mp4 --text qa/text.json --faces media/talk.faces.json` (the
text from `text_check.py --dwell --json qa/text.json`) measures each line, and each word of a caption, against the pixels
behind it on both sides of every cut, and fails a caption on the face. verify_report runs it on the captions. A sprite or effect rendered on its own goes through `--mode overlay`, which follows it over its whole path. The end
card goes on last: `end_card.py renders/review.mp4 renders/final.mp4 --brand BRAND.json` lays the canonical image over the
last seconds and proves the last frame.

**Done when:** `renders/review.mp4` exists at the profile's size and fps, and render-verify has it.

## Checklist

- [ ] Scaffolded from the resolved beat sheet; motion sidecar beside the composition
- [ ] Scenes dressed; agent flourishes recorded in the beat sheet
- [ ] `hf.py check` clean and `text_check.py --dwell` passing; hero snapshots read (hf.py adds `--describe false`)
- [ ] Captions checked against the footage behind them; the end card is the canonical image
- [ ] Review render at the delivery profile handed to render-verify
