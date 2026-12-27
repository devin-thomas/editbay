---
name: broll-sourcing
description: Source the images, clips, logos, and screen captures an edit needs, with provenance for every file. A clip or link the creator supplies goes on its beat first; then captures of the real thing (software moving in real time from the current build, pages with their fonts loaded and a public address), official brand assets, licensed stock, and generation, where a generated video is a paste-ready request with a placeholder. Ends on a ledger gate and a private-text check. Use when an edit needs B-roll, screenshots, screen recordings, logos, stills, generated images or clips, or "proof on screen" for a claim.
---

# B-roll sourcing

Proof beats illustration. When the narration makes a claim, the best B-roll is the real thing captured; an official
asset comes next; stock and generation fill gaps and say what they are. Every file on screen has a ledger entry, and
the gate fails the build when one does not.

Paths: `$EB` is the editbay root, the folder holding `skills/` and `tools/` (`../..` from this skill's folder). Tools run as `uv run $EB/tools/<tool>.py`.
Hand-run `ffmpeg` uses the pinned one: `export PATH="$(uv run $EB/tools/ffpin.py --dir):$PATH"` first.
Paid providers, their costs, and the free routes: `$EB/docs/PROVIDERS.md`.

## 1. List what each cue needs

From the beat sheet, list every cue that shows media: what it must prove or illustrate, its zone and size, how long it
holds, whether it is a capture of something real or an illustration, and its source. Write the list in
`assets/NEEDS.md`, including anything only the creator can provide, so they hear it before the build.

**Done when:** every media cue has a need, a size, "real" or "illustration", and a source.

## 2. The creator supplied a clip or a link

Their clip is on its beat before the first rough cut. Fetch the named seconds, conform, and log source and credit:

```bash
yt-dlp --download-sections "*1:12-1:15" --force-keyframes-at-cuts --merge-output-format mp4 \
  -o "assets/clips/challenger.%(ext)s" "<link>"
uv run $EB/tools/asset_ledger.py add assets/ledger.json assets/clips/challenger.mp4 --kind capture \
  --source "<link>" --note "supplied by the creator, 1:12-1:15" --label "credit: <owner>"
```

Conform to the delivery frame rate with every frame a keyframe (`-vf fps=60 -g 1`) and place it on the beat they named.

**Done when:** each supplied clip is in `assets/`, credited in the ledger, and visible in the first rough cut.

## 3. Capture the real things

- **Software is shown moving.** When the point is that it works, script its real interactions and record them in real
  time from the current build (Playwright or CDP video, an app's own test hooks, an emulator input script):
  [app-capture](../app-capture/SKILL.md). Note the build in the ledger. A still with a slow pan suits documents.
- **Websites:** `uv run $EB/tools/hf.py capture URL --skip-vision -o assets/capture/NAME` (screenshots, assets,
  video manifest; `--skip-vision` keeps frames from being sent to an AI captioner). For a scripted screenshot or
  recording, run [assets/fonts_ready.js](assets/fonts_ready.js) in the page first: it awaits `document.fonts.ready` and
  fails a page drawn in a fallback font.
- **Public address only.** Deploy, then capture the live page. `uv run $EB/tools/sim_take.py public-url URL`.
- **A page read in silence** (no interaction): pan a full-page capture in the composition (seek-safe, sharp,
  re-timeable). Capture at 1280 px wide so text reads inside a half-frame card.
- **Terminals and app flows:** record at the delivery size or larger, 60 fps, a tight viewport.
- **Time compressed** (a long run shown in seconds): put "sped up" on those frames.
- Contact-sheet every capture and look (`contact_sheet.py`), then check screen text at phone size:
  [mobile-readability](../mobile-readability/SKILL.md). Privacy pass: [references/screen-privacy.md](references/screen-privacy.md).

**Done when:** every "real" need has a capture that was looked at, recorded in the ledger as `capture`.

## 4. Official assets, then stock

Logos and product imagery from the owner's press or brand page (record the page and terms), used as the owner allows:
unaltered colours, clear space, no implied endorsement. Stock from licensed libraries (Pexels, Pixabay, Mixkit): record
the licence per file. Brand rules win: a brand that forbids stock footage gets captures or motion instead.

**Done when:** each official or stock file has a licence or terms note in the ledger.

## 5. Generate what cannot be captured

HyperFrames motion on stills (parallax, camera moves, masks) covers most "moving B-roll"; local image models on a GPU
host or a Mac make illustrations. A paid still needs an estimate approved in `HUMAN_QUEUE.md`; two attempts per asset,
then change the plan.

**Generated video** follows the `video_generation` setting (`uv run $EB/tools/clip_request.py mode --project .`):

- `request` (default): the clip is a request the creator fills in their own video tool. The cut renders with the
  placeholder, and their clip drops into the same file.

```bash
uv run $EB/tools/clip_request.py add assets/video-requests.json --id server-wakes --seconds 4 --aspect 16:9 \
  --size 1920x1080 --beat "12.4 s, 'the server wakes'" --shows "a dark server rack lighting up" \
  --prompt "Slow dolly toward a dark server rack as its status lights come on, shallow depth of field, no text"
uv run $EB/tools/clip_request.py deliver assets/video-requests.json --id server-wakes ~/Downloads/clip.mp4
uv run $EB/tools/clip_request.py check assets/video-requests.json
```

  Hand them `assets/video-requests.md`: each beat, duration, aspect and a ready-to-paste prompt.
- `api`: generate through a provider with an approved estimate, at the same duration and size.

Generated media is an illustration: label it on screen when it could be mistaken for a capture. Ledger it with prompt,
tool and cost. Details: [references/sourcing-notes.md](references/sourcing-notes.md).

**Done when:** every generated file is in the ledger, and every requested clip passes `clip_request.py check`.

## 6. Gate

```bash
uv run $EB/tools/asset_ledger.py check assets/ledger.json --composition hf/
# If unused templates are copied into hf/, add an explicit ignore:
uv run $EB/tools/asset_ledger.py check assets/ledger.json --composition hf/ --ignore 'brand/shell/snippets/**'
uv run $EB/tools/leak_check.py renders/review.mp4 --patterns privacy.txt
```

The ledger follows files the composition actually loads; nested `url()` references inside a `data:` SVG are not media.

**Done when:** both exit 0: every file has provenance, licences where needed and labels on generated media, and no
private text is readable in the render.

## Checklist

- [ ] Needs listed per cue with a source; supplied clips on their beats in the first rough cut
- [ ] Software moving, from the current build; fonts loaded; public address; "sped up" where compressed
- [ ] Official and stock assets with licence notes; brand rules respected
- [ ] Generated video requested (or through the API when the config says so); generated media labelled
- [ ] Ledger gate and leak check pass
