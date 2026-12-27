---
name: rough-cut
description: Rough-cut talking footage on word boundaries. Removes dead air, standalone fillers, and retakes, moves every cut into a real pause (found on pitch, so breaths are not speech) and onto a frame, reads again what the transcript hides, renders frame-exact with sample-exact audio, proves every edge on the source (no clipped word, no long join), gives the creator a phone page to hear each join and put anything back, locks the cut before graphics, and exports FCPXML for Resolve or Final Cut. Use when asked to cut mistakes, silences, pauses, ums, retakes, or dead space, to tighten a recording, to assemble voice takes, or to prepare a clean take for graphics. Needs a reconciled transcript (transcript-reconcile).
---

# Rough cut

Cut what the speaker would cut, keep the breath that makes it sound human, and prove every join is clean. The plan is
data (an EDL and a keep list) that a person can change by id before anything renders.

Paths: `$EB` is the editbay root, the folder holding `skills/` and `tools/` (`../..` from this skill's folder). Tools run as `uv run $EB/tools/<tool>.py`.
Hand-run `ffmpeg` uses the pinned one: `export PATH="$(uv run $EB/tools/ffpin.py --dir):$PATH"` first.

## 1. Check the inputs

- `transcript/final.json` from transcript-reconcile, on the SOURCE timeline. A raw Whisper pass is not enough: its
  invented words become cuts in the wrong places, and it tidies away ums. Its large-v3 pass is run `--verbatim` for a cut.
- `uv run $EB/tools/media_probe.py SOURCE`: when it prints a `conform:` line, run that line and cut the conformed file.
  It keeps the source's own frame rate.
- A separate microphone: `uv run $EB/tools/av_align.py CAMERA MIC --out media/synced.mov`, and cut `synced.mov`.

**Done when:** the transcript is reconciled and the source needs no conforming.

## 2. Plan

```bash
uv run $EB/tools/cut_plan.py transcript/final.json --media SOURCE --out cut/
```

Every cut goes in through this tool, hand-picked ones too. Three ways to add material:

- **A take recorded later** (an outro, a pickup): `--append outro.mp4=outro.json`. It gets the same filler, dead-air and
  edge treatment as the rest.
- **Parts in a new order** (a promo from a rambling take, a voice-led piece from several takes): `--selects selects.json`,
  `[{"quote": "...", "reason": "...", "beat": "..."}, {"gap": 3.0, "label": "insert"}, {"source": "take2.wav",
  "transcript": "take2.json", "quote": "..."}]` in output order. A quote finds its own range; `in`/`out` (first word's start,
  last word's end) pick one of several, and are checked against the quote. A gap is an exact slot for an insert. Audio-only
  takes make a voice track and `words.cut.json` on one edit clock (`--fps 60`): every picture cue reads its times there.
- **A cut list made elsewhere** (`[[in, out], ...]`): step 3 checks and renders it as it is.

Read `cut/KEEP-LIST.md` in full, top to bottom:

- **Decide**: pauses left in because the picture moves (silent typing, a demo), a sound like a laugh is in them, or a voice
  speaks with no words. Look at the strip, then `--cut` or `--restore` each.
- **Listen here**: words over 1.2 s and wordless voice, read again on their own. Whisper prints an immediate retake once
  and hides the second take inside one long word; what was found is in the plan already.
- **Takes of the same line**, and suggested retakes: `--cut` a suggestion, or `--use-take t1:2` to swap.
- **Every removal**, longest first: would the speaker cut this? `--protect 12.0-15.5` holds a punchline's pause.

```bash
uv run $EB/tools/cut_plan.py --replan cut/edl.json --restore r12,r18 --cut r7 --use-take t1:2
```

Replanning keeps earlier decisions and moves nothing you did not name. Pacing guide:
[references/pacing.md](references/pacing.md).

**Done when:** "Decide" is empty and every suggestion has been cut or read and left in.

## 3. Render and prove the cut

```bash
uv run $EB/tools/cut_render.py cut/edl.json --fcpxml cut/cut.fcpxml
```

One command renders, checks each edge on the source (speech through a cut, an edge in a closure like "dot|com", speech just
past an out, a join over 0.5 s), checks each join in the render, and counts the frames. Exit 1 prints a `fix:` line: run it,
then render again. A plan whose transcript or source has changed stops first and prints the command that plans again.
`--verify-only` checks a hand-made list without rendering (`cut_render.py ranges.json --source SRC --verify-only`).

Files recorded alongside the source (screen, camera, system audio) are cut on the same frames with `--streams streams.json`
(crop, size, offset, covered windows, ducking; format in `cut_render.py --help`).

**Done when:** cut_render exits 0 with "no findings".

## 4. Verify the words and the picture

```bash
uv run $EB/tools/transcript_diff.py cut/words.cut.json cut/cut.mp4
uv run $EB/tools/contact_sheet.py cut/cut.mp4 --joins
uv run $EB/tools/av_qa.py cut/cut.mp4 --expect-fps FPS --min-silence 1.0
```

transcript_diff transcribes the cut, then each join in a window of its own (a whole-file pass hides "the the"), and fails on
a missing, doubled or filler word, and on a word the cut says that `words.cut.json` lacks: captions would skip it. An extra
word counts when the voice there, read again on its own, says it. The `fix:` line reads that stretch of the source again,
plans and renders; run it, then check again. The sheets show frames, level and words on one
axis at each join: a word box cut by the red line, a gray spike, or a picture that jumps is a finding. `cut/JUMPS.json` holds
`punch-in` cues that hide every visible jump: they go into `beats/beats.json` as they are, and the `jump-joins` gate fails a
build that leaves one open.

**Done when:** transcript_diff and av_qa exit 0, every sheet has been read, and the jump cues are in the brief.

## 5. Settle the cut, then lock it

Words and order are settled on the bare cut; the same note after graphics costs a rebuild.

```bash
uv run $EB/tools/cut_review.py cut/edl.json          # cut/review/: open it on a phone or send the folder's link
uv run $EB/tools/cut_plan.py --replan cut/edl.json --decisions cut/review/decisions.json
uv run $EB/tools/cut_plan.py --lock cut/edl.json --by NAME
```

The page plays each join and what came out of it, and saves what to put back, cut, or swap. Apply it, repeat steps 3 and 4,
then lock. In an autonomous run, lock with `--by agent` after step 4 and send the page with the first review.
`cut/LOCK.json` names the exact plan; beats, captions and graphics are built on that cut, and a plan changed after the lock
is locked again before they are rebuilt.

For a vertical cut with screen shots, run [mobile-readability](../mobile-readability/SKILL.md) on the cut list now, so
recaptures happen before the build.

**Done when:** `uv run $EB/tools/edl.py --check-lock cut/` exits 0.

## 6. Hand off

`cut/cut.mp4` (review), `cut/cut.fcpxml` (Resolve: File > Import > Timeline; it points at the original source with its camera
timecode, so the editor keeps full quality), `cut/words.cut.json` (words on the cut's clock, for captions and beats),
`cut/edl.json`, `cut/LOCK.json`, `cut/KEEP-LIST.md`, `cut/JUMPS.json`.

**Done when:** the brief points at the cut and its retimed words.

## Checklist

- [ ] Reconciled transcript in; source conformed at its own rate
- [ ] Keep list read; "Decide" empty; suggestions settled
- [ ] cut_render exits 0: edges, joins and frame count
- [ ] transcript_diff exits 0; join sheets read; jump cues handed on
- [ ] Cut accepted and locked before any graphics
