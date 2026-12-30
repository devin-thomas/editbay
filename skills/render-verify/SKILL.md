---
name: render-verify
description: Verify a rendered video before anyone watches it. One command finds the project around the file, runs every gate that kind of video has (composition, spec, black, holds, silence, loudness, blank stretches, one-frame faults, stutter, jitter, beat alignment, words and word times, captions against the voice, mix sync, cut edges, faces, the closing words on the last frame, private text, review notes) and says PASS or prints each fault with its time and the next command; then the agent looks at every shot, repairs, and proves nothing else changed. Use after every render and before delivery, and whenever asked to check, QA, verify, proof, or review a video.
---

# Render verify

The first render is a draft. The agent watches its own output the way an editor would, fixes what it finds, and
only then hands it over.

Paths: `$EB` is the editbay root, the folder holding `skills/` and `tools/` (`../..` from this skill's folder). Tools run
as `uv run $EB/tools/<tool>.py`. Hand-run `ffmpeg` uses the pinned one:
`export PATH="$(uv run $EB/tools/ffpin.py --dir):$PATH"` first.

## 1. Check the composition before rendering

A fault is cheap in the HTML and expensive after a render:

```bash
uv run $EB/tools/hf.py check hf/ --json --at-transitions
uv run $EB/tools/text_check.py hf/ --brand BRAND.json
```

Fix what they name in the HTML. Render proofs at the final size, frame rate and sample count: a fault that comes from
accumulating frames shows only there. The review copy is the published picture; ids, timecodes and notes go on a sheet in
`qa/`, keyed by time.

**Done when:** both exit 0.

## 2. Run the one command

```bash
uv run $EB/tools/verify_report.py renders/review.mp4
```

`editbay go` runs it on the project's video, and its verdict is what lets that file on to the critic and the delivery. It finds the composition, words, script, cut list, beat grid, mix, captions, faces, brand, privacy patterns, review notes
and delivery profile in the project folder, makes what is missing (a transcript of the render, a face map, preview stills),
runs every gate this video has a part for, prints a line as each one ends, and writes `qa/REPORT.md` with the file's sha256 and the editbay version. PASS
comes from this command and covers these exact bytes. Run it again on every new file: a remux, a platform encode and a
master are new files.

A hold, fade, black, quiet stretch or one-frame flash that is part of the edit goes in `beats/beats.json`, where the build
and the check both read it:

```json
"planned": [{"kind": "hold", "from": 38.0, "to": 42.5}, {"kind": "flash", "at": 4.2, "id": "snare 1"}]
```

An input it can't find is named once, `editbay set mix=audio/master.wav`, and every later run has it. A run that was stopped
goes on where it was, and a change to the brief or the notes measures the picture no second time.

What each gate measures, its thresholds and its usual fixes: [references/gates.md](references/gates.md).

The first run on a file ends in FAIL with the `look` gate open: its next line names the sheets to open and the `LOOK.md` to fill
in. That is step 3.

**Done when:** `look` is the only gate left, or every other fault it printed is on the repair list for step 4.

## 3. Look at every shot

Open the sheets the command names in one go: `qa/shots_*.jpg` (each shot from its first frame to its last) and
`qa/cuts_*.jpg` (five frames around every cut). `qa/LOOK.md` has a line per shot with its time. Write behind each time what the
picture shows, so that someone who reads the lines and nothing else knows the video: who or what, where, what moves, the words
on screen.

```
3f9a1c07be42
0:00.00-0:04.10 title "Ship it" over the desk shot, logo top left, all of it sharp
0:04.10-0:09.35 the terminal types `npm run build`; the cursor moves in every frame of the strip
```

A line is for one shot: with other times than its shot it counts for nothing. A shot that an earlier render had too comes with the words it had there. A line that opens with `was:` has the words of a shot
that looked nearly the same: look at it now, correct them and take `was:` off. The command names only the sheets of open shots. `editbay shots` prints the whole list: read that when you need to know what a video shows.

Compare each line with its beat in `beats/BEATS.md`: the right content, moving where it should move, numbers on screen that
agree with the narration. Read the smallest text at phone width (`contact_sheet.py renders/review.mp4 --at TIMES --width 390`).
Anything that differs from the plan joins the repair list with its time. Run the command again: the `look` gate passes when every
shot has its words, and shots that look different have different ones.

**Done when:** `look` passes.

## 4. Repair

1. **Find every instance first.** One reported fault is a sample. When the owner names a fault (a clipped word, a misspelt
   name, one ungraded frame), search the whole file for that kind: all cut edges, all caption words, all first frames. List
   them with their times, tell the owner the count, and fix them in one render. When no gate would have caught it, add the
   check: a row in `verify_report.py` and a planted fault in `tests/gates/`.
2. **Fix the cause** in the plan, the HTML or the mix. The fix changes the picture or sound the fault is about.
3. **Prove the rest is untouched.** Name the ranges the repair touches:

   ```bash
   uv run $EB/tools/verify_report.py renders/review-2.mp4 --against renders/review.mp4 --changed 12.0:15.5
   ```

   A drift anywhere else is named by shot, with the `render_diff.py ... --restore OUT.mp4` command that puts the old frames
   back. For a small change to an approved file, render only the excerpt and lay it in:
   `render_diff.py KEPT.mp4 EXCERPT.mp4 --at 12.0 --restore OUT.mp4`. Read the steps that made the file first (cards or
   grades added after the render); the splice keeps them.
4. Log each pass in `qa/REPAIRS.md`: the fault, how many of its kind, the fix, the measurement before and after.

The render budget is two repair renders per verify run, or the number in `EDIT.md`. A repair replaces the kept file when its
gate now passes and `unchanged` passes too; otherwise the kept file stays. A fault still there after two passes gets
another method: rebuild that scene, or take its source another way, and prove it on an excerpt
(`hf.py render hf/ --window A:B -o renders/fix.mp4`, which the budget does not count) laid in with `--restore`.
`HUMAN_QUEUE.md` takes only a choice between two finished versions. Outputs already being made from a kept file are
finished from it before it changes.

**Done when:** the command prints `PASS` on the repaired file.

## 5. Close the notes and hand over

Every note in `review/notes.json` gets the change it asks for, then `"state": "done"` and `"evidence"`: the file and time
that show it. The `review-notes` gate reads them. Lead the hand-over with the verdict line, the repairs made with their
counts, and the path of the report.

**Done when:** `verify_report.py` prints `PASS` for the file being handed over.

## Checklist

- [ ] `verify_report.py` prints `PASS` for the exact file being handed over
- [ ] `qa/LOOK.md` says what every shot shows, with its time
- [ ] Every fault was searched for across the whole file before its repair
- [ ] Each repair passed `unchanged` outside its ranges
- [ ] Every review note is done, with evidence
