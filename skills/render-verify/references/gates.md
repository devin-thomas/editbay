# Gates

`verify_report.py VIDEO` runs the rows that fit the video. `tests/gates/` holds one good clip and one planted fault for each, so
a gate that stops catching its fault turns the suite red: `uv run tests/gates/run.py`.

| Gate | Fails on | Usual fix |
|---|---|---|
| hyperframes-check | overlaps, contrast under AA, runtime errors, a broken motion sidecar | contrast: the finding's `suggestedColor`; animate x/y/scale/opacity; keep one element alive through long holds |
| text | text under the brand's phone minimum, a word split over two lines, a line held too short to read | widen the box, raise the size, lengthen the hold |
| debug-labels | an element with `data-debug` in the composition | move the label to a sheet in `qa/`, keyed by time |
| preview | the frame at a preview still's time differs over more than 12% of the picture. The stills are the newest `hf.py snapshot` taken after the page was written; without one the command takes them | an animation that runs in the preview and stands still in the render: animate a wrapper element |
| av-qa | size, fps, length, weight; black; a picture still for over 2 s; silence over 2 s; an opening or closing frame that is only background; clicks; audio and video of different length | end streams with trim/atrim in the graph; plan the hold in the beat sheet, or give it something to do |
| loudness | integrated loudness over 1 LU from the delivery profile's `target_lufs`, or true peak over `true_peak` | master the mix, remux; AAC adds about 0.3 dB of peak |
| blank | 2 s or more with nothing outside the caption band, even under moving grain | bring the scene's content back over those seconds |
| cut-frame | the first frame of a shot has another colour than the second, on the same picture (over 5/255) | the clip's grade was not ready: start the clip a frame early under the shot before it, or render with the current HyperFrames |
| spike | one frame that differs from both neighbours, down to a disc of about a sixteenth of the width | render the frame again; plan an intended one as `flash` |
| stutter | a moving picture that changes under a third as often as the frame rate, or a single repeated frame in a steady move | record the take with its window on screen and background throttling off; conform the frame rate |
| jitter | a shake of 0.1 px or more that flips on every frame | keep every sub-frame; one sample pattern for all frames |
| hot-pixels | five or more lone bright pixels a frame that come and go (3D and canvas pictures) | clamp the brightest samples, or more of them |
| planned-flashes | a planned flash, insert or punch-in that is absent or on another frame | write clip times as frame/fps with six decimals |
| seams | a join planned as `seamless` that skips or repeats source frames | open the second piece on the next source frame |
| beat-align | a hard cut over one frame from a beat (half-beats when the sheet uses them) | move the clip boundary to the beat |
| style | shot lengths, cuts, the share of cuts in the last third, frozen time or motion outside the style's `acceptance.json` | recut toward the numbers |
| voice | no audio track, a voice under -50 dBFS, or 1.5 s of planned speech that is silent | wire the narration into the mix, remux |
| mix-offset | the file's sound over 40 ms from the mix in any of five windows, start to end | `remux_audio.py` |
| words | an expected word that is missing or changed, or a word the voice says that the word list lacks | the command it prints reads that stretch of the source again, plans the cut and renders it; then rebuild on the new cut |
| word-times | one word in ten 0.15 s or more from its planned time, or a third of the piece drifting | place the voice at its planned start; remux |
| captions | a line over 0.05 s before or 0.15 s after its first word, measured on the sound | the `--fix` command it prints moves every line onto its word; for burned captions it retimes the word file, then builds and renders again |
| keep-edges | a cut edge in speech or in a closure, speech just past an out, a join holding over 0.5 s of breath | plan the edge again |
| jump-joins | a join of the cut where the picture jumps and no punch-in edge or full-frame picture hides it, or a cue for it that the render does not show | the command it prints adds the punch-ins, builds and renders again |
| cut-lock | the cut list changed after it was accepted | show the new cut, lock it again |
| face-clear | an overlay on the speaker's face. When the footage shows no face, the area `faces.py` found by a turned head or by skin tone, else the middle of the frame, where a centred speaker sits | move the card to a free zone; plan a takeover with `cover_face`; give a speaker no detector finds a box: `faces.py CUT --speaker X0,Y0,X1,Y1 --json FILE` |
| closing-text | the last frame, read by OCR, lacks the words the request ends on, or those of the sheet's last cue when it is up in the last second; or they are caught fading out | `beats_check.py` prints the hold that takes the cue to the last frame |
| caption-look | a burned caption on the face, or a word under 3:1 against the frame behind it | build again with the command it prints: the scaffold sets captions on a backing, clear of the face |
| leak | a word of `privacy.txt` or of the config's `privacy_patterns` file, or a private address, readable on any frame | cover those frames with the command it prints |
| end-card | the last frame is not the brand's card | `end_card.py` lays it on |
| disclosure | the brief, the brand or a `screen` placement in `narration.json` puts the voice disclosure on screen and the composition does not hold it | add the line where the brief places it |
| look | a shot with no words in `LOOK.md`; one line at several shots whose pictures differ | open the sheets it names, write what each of those shots shows |
| request | a sentence of the request with no row or file in `EDIT.md` | do it and name its file |
| review-notes | an open note with no `question` sent back, or one done with no evidence | make the change, then name the file and time that show it |
| unchanged | a picture or sound that differs from the kept version outside the declared ranges | the `--restore` command it prints |
| editbay-version | an installed copy, or one of the config's `checkouts`, is newer than the editbay that ran | run the command it prints |

## Reading the words gates

Whisper completes a cut-off word from context, so `words` shows what is missing and `keep-edges` shows what is clipped. The
transcript of the render is made with proper names as its only hint: a recogniser that is given the script repeats the script,
whatever was said. It also stamps the first word after a pause 0.2 to 0.3 s early, which is why `captions` measures the sound.

## Tools on their own

- `frame_metrics.py TAKE.mp4 --gate stutter` on every capture before it goes in the edit: stream fps says nothing about how
  often the picture changes.
- `av_qa.py A.mp4 --must-differ B.mp4` on two takes that should show a difference; `--expect-size` and `--expect-frames` on raw
  takes.
- `render_diff.py OLD NEW` for any two versions.
- `edit_project.py VIDEO` prints what the command will find. Captions are the words the composition draws, else a subtitle file in
  `captions/`, listed in `deliver/manifest.json` or named in `EDIT.md`.

## Planned facts

`"planned"` in `beats/beats.json`, in seconds on the render's clock. Ranges (`from`, `to`): `hold`, `black`, `fade`, `blank`,
`silence`, `flicker` (intended one-frame changes), `stepped` (animated at a low rate on purpose), `takeover`. Moments (`at`):
`flash`, `insert`, `punch`, `seamless`. A cue of kind `end-card` is a hold. Moments are checked in the file, so planning one is
also a test. `--allow-black`, `--allow-freeze` and `--allow-silence` take the same ranges as `start:end,start:end`.

## Adding a gate

1. Write the planted fault in `tests/gates/` and see it fail to be caught.
2. Measure it in a tool that exits 1 and prints one `FAULT` line with the time.
3. Add one row to `GATES` in `tools/verify_report.py`: name, which videos have it, the tool, how to run it, how to fix it.
