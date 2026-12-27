---
name: beat-sheet
description: Plan the beats of an edit before building anything. Turns a transcript (or a music grid) and a brief into cues anchored to spoken words or musical beats ("when I say X, show Y, there, like this, because Z"), resolves them to exact times, checks read time by word count, sources for every number and name, zones, hidden footage, gaps and face keep-clear, and writes the motion assertions the verifier enforces. Use when planning motion graphics, overlays, B-roll placement, captions emphasis, cut points on music, or a storyboard for a video; after transcript-reconcile or rough-cut, before motion-build.
---

# Beat sheet

The beat sheet is where taste becomes checkable. Every visual event is anchored to a word the viewer hears or a beat
they feel, placed in a zone that keeps the face clear, and held long enough to read. The build follows the sheet;
the verifier holds the build to it.

Paths: `$EB` is the editbay root, the folder holding `skills/` and `tools/` (`../..` from this skill's folder). Tools run as `uv run $EB/tools/<tool>.py`.

## 1. Gather the spine

- A piece with a cut: `edl.py --check-lock cut/` says whether the cut is still the one that was agreed. `cut/JUMPS.json`
  lists the joins where the head jumps, with `punch-in` cues that hide them. `jump_cover.py cut/ --beats beats/beats.json
  --fix beats/beats.json` puts one in the sheet for each jump nothing hides; without `--fix` it names them and exits 1.
- Voice-led pieces: the word array on the timeline the build will use (`cut/words.cut.json` after a rough cut,
  `narration/words.words.json` for narration, `transcript/final.words.json` for untouched footage). While the cut is
  still moving, name the source's words and `"edl": "../cut/edl.json"` instead: every cue follows the next re-cut.
- Music-led pieces: `beat_grid.py grid --bpm B --duration D --fps F --json beats/grid.json` for music you control,
  or `beat_grid.py detect track.wav --json beats/grid.json` for a track you were given; it
  prints the drift of its fit. One overlay per syllable: `track_map.py SONG --out map.json --onsets A:B` gives the
  times, and each cue takes `"at": <time>`.
- Footage with a face: `faces.py SRC --json media/NAME.faces.json` gives the keep-clear box and free zones.
- A cue that belongs to a hand or body movement: `faces.py SRC --gesture x0,y0,x1,y1 --start S --end E --json
  media/bob.gestures.json` lists the frame of every turn (lowest, highest, leftmost, rightmost).
- The facts: every number and name that will be on screen, with the exact words of a primary source and its link.
- The brand profile (read time, allowed and forbidden devices, what the creator is called on screen) and the style
  skill, if one applies.

**Done when:** the words or grid, the face zones (if any), the sources and the brand profile are in hand.

## 2. Write the cues

One cue per visual event in `beats/beats.json`. The anatomy, from the brief's own words where possible:
- **anchor**: the phrase that triggers it ("Fable 5.1"), a beat index for music-led cues, or a gesture in the footage.
  Effects that answer a movement go on the movement's extreme, then get compared with the beat.
- **kind and content**: side-card, lower-third, title, bullet, word-highlight, image-panel, lift, now-playing, pip,
  takeover, sfx (sound with no picture). A heading says what the thing is in plain words, on one line; a detail worth
  showing goes in it.
- **source**: for any number or name in the content, the source's words and link. Keep its qualifier ("up to").
- **zone**: where it lives (left/right/top/bottom/center/full/pip-*), chosen from the free zones; pointing and gaze
  in the footage decide sides ("I point left, so the card enters from the left")
- **treatment**: what keeps it legible over footage (a glass or solid card behind text), and its enter/exit
- **why**: the story reason; a cue without a why is decoration
- **status**: `proposed`, then the creator's `approved` or `rejected`. Every render of a stretch, excerpts included,
  carries all approved cues in it.

Show what is being said while it is said: one visual per idea, held until the next idea. In a portrait piece something
relevant is on screen at every moment (a capture, a callout, a diagram). When a clip's own moment matters (the card is
drawn, the button is pressed), give its second as `key_second` and the clip is placed so that moment lands on the word.

Schema, cue kinds, and worked examples: [references/beats-format.md](references/beats-format.md). Mode comes from the
brief: **strict** (only the cues listed) or **open** (the agent may add flourishes, each marked `"origin": "agent"`
with its why, so the creator can veto it on the sheet).

**Done when:** every moment the brief asks for has a cue, every cue has a why, and agent-added cues are marked.

For a blind comparison, no logo, label, file name or code excerpt identifies an entry before the reveal: put the names
in `privacy.txt` and run `leak_check.py` on the judging section.

Before polish, make three rough first-three-second openings and compare them for a clear news statement. If the piece
uses curiosity, list each question in `beats/OPEN-LOOPS.json` with `question`, `setup_time`, and `payoff_time`.

## 3. Resolve and check

```bash
uv run $EB/tools/beats_check.py beats/beats.json --brand BRAND.json --open-loops beats/OPEN-LOOPS.json --strict
```

Each error prints the value that fixes it:

| Error | Fix it prints |
|---|---|
| text up for less than 0.3 s a word, or under 1 s; contact details or a call to action under 5 s | `hold_min`, or the word count that fits |
| a number or name with no source, or without the source's qualifier | the `source` entry to add |
| a full-frame card over footage, or footage flashing beside one | the times that show the footage |
| an anchor not found, or said more than once with no `occurrence` | the nearest phrases, or each time it is said |
| a clip shorter than its cue | the hold that fits, or `"fill": "loop"` |
| over 2.5 s with nothing on screen in a portrait piece | the words spoken there |
| a cue that runs past the piece, or the closing cue gone before the last frame (what the request ends on, or a cue up in the last second) | the `hold`, `tail` or start that takes it to the last frame |
| an approved cue missing from the build (`--in hf/index.html [--window A:B]`) | the cue and its time |

`--strict` makes a warning exit 1 too. Each one names the change that settles it: text under the brand's read time
(`hold_min`), two cues in one zone (move one, or set `overlay_of` on the one that belongs on top), three texts at once
or within a second, a picture that returns within a minute with no word calling it back, cues that run backwards, a zone
over the face (move it, or set `"cover_face": true` for a deliberate takeover). `BEATS.md` lists every number the voice
says, with whether a source has it: check those too, since a speaker can repeat an old figure. Music-led cuts land on
beats or half-beats; a flurry of sub-beat cuts belongs just before a resolve, not in the middle of a read. Open-loop
checks fail a missing payoff or a payoff at two seconds or less after setup.

**Done when:** `beats_check.py --strict` exits 0: every error and warning is settled by the change it asks for or by its
field (`hold_min`, `overlay_of`, `cover_face`).

## 4. Hand off

`beats/beats.resolved.json` (exact times, the build's input), `beats/BEATS.md` (the table and a per-zone timeline, the
review surface for the creator, with a status column), and `beats/<composition>.motion.json` (every cue appears by its
start + 0.5 s, stays in frame, keeps its order: `hf.py check` enforces it automatically when the sidecar sits next to
the composition). Show the creator `BEATS.md` before building when the brief asks for a review. After a draft render,
`beats_check.py beats/beats.json --shown renders/draft.mp4 --shown-out qa/shown.jpg` prints each cue's picture over the
words said during it; have someone who did not pick the pictures read that sheet and name any that show something else.

**Done when:** the three files exist and the motion sidecar is copied next to the composition it describes.

## Checklist

- [ ] Spine on the right timeline (post-cut words, narration words, or the music grid)
- [ ] Every requested moment has a cue with anchor, zone, treatment, and why
- [ ] Every number and name on screen has its source; spoken numbers checked
- [ ] `beats_check.py --strict` exits 0
- [ ] Motion sidecar placed next to the composition
- [ ] Three rough openings compared before polish; open loops have a payoff more than 2 s after setup
