# Changelog

## 2.1.0

A command that runs the whole job. `editbay go` does every step that is a command, from the brief to the review page, and hands your agent the one step that isn't, with its instructions. `editbay next` says where a video stands.

- A step is done when the files say so. A check, a critic round and a delivery are recorded by the tools for the exact bytes they saw, so a new render opens the later steps again, and a report written by hand opens none.
- `editbay pass FILE` exits 0 when those exact bytes passed every check, wherever the copy lies. The review page titles any other video "Draft".
- In Claude Code the plugin now looks before a turn ends: a video the session put in `deliver/` without a passed check sends the agent back once, with the command to run.
- Every video has a list of its shots in words. The check writes a line per shot with its time into `LOOK.md`, your agent writes what each one shows, and `editbay shots` prints the list, so any agent can read a video without opening its pictures.
- A new render keeps the words of every shot that looks the same. A shot that was rendered again and looks nearly the same gets its old words to correct, behind `was:`. The check names only the sheets of open shots.
- One line pasted at shots that look different fails the check.
- Cuts between two fast shots are found. A music video with 133 shots counted as 113, so 20 went unmeasured and its pace read too slow.
- The contact sheets show the last frame of each shot. At 24 and 30 fps many showed the first frame of the next one.
- An input the checks can't find is named once: `editbay set mix=audio/master.wav`.
- `verify_report.py` prints a line as each check ends and keeps its result, so a run that was stopped goes on where it was. A change to the brief or the notes no longer measures the picture again.
- The one-frame and jitter checks no longer take fast motion for a fault. Two music videos filmed inside games went from 1,400 false alarms to none. The full check of a 172-second 4K file went from 8 minutes to a minute and a half on an Apple silicon desktop.
- `Picture: rendered` in `EDIT.md`: a game engine or a 3D renderer drew every picture, so the frames aren't read for private text. Words you name in `privacy.txt` are still looked for.
- Song mapping works again on a fresh install: numpy 2.6.0 (December 28) broke the library under it.
- `critic_gate.py` writes the critic's `brief.md` and copies the earlier findings into the round.

**What to change when you update**

- Critic rounds and reports from before 2.1.0 have no record. `editbay go` checks the file and opens the next round.

## 2.0.1

- `brand_logos.py --scene` leaves a name that is also an ordinary word alone, as the spoken track does: "Medium" on a board of model sizes no longer gets the Medium.com logo. `--allow medium` marks it where it means the brand.
- `board_build.py` finishes a first install that was interrupted. It used to take the half one for a whole one, and every export after it failed.
- `board_build.py render` draws whole Excalidraw scenes to PNG or SVG, with no steps file.
- `cutout.py` removes the background from several stills at once, shared between the machines in your config. One that fails is dropped, and its image goes to another.
- `thumbnail.py render` points at the places in a cut-out to look at: a hole where a held object was dropped, and a side the photo's edge cut straight.
- `logo_matte.py` runs on the `uppercut-alpha-matte` package. A glow that only adds light keeps its look on dark backgrounds, where it used to come out dimmer.

## 2.0.0

What months of real videos taught, brought back into the toolkit: seven new skills, more than 40 new tools, and a planted fault behind every check.

**What to change when you update**

- The `tts` block of the config has a new shape. `voice_profile.py config NAME --write` writes it.
- `verify_report.py VIDEO` replaces the long command with its flags, and exits 1 until every check the video has passes. Holds, fades, black and silence that belong to the edit go in `beats/beats.json` under `planned`.
- `EDIT.md` starts with the request, sentence by sentence. `edit_brief.py start EDIT.md` writes it.
- HyperFrames moves from 0.8.79 to 0.10.75 and needs Node 22.19. `hf_scaffold.py --hud` is gone, and the scaffold starts from a plain ground.
- A spoken phrase that anchors a cue and is said twice needs `occurrence`.

**New skills**

- `voice-clone`: your own narration voice from a phone recording, on an NVIDIA GPU, an Apple silicon Mac or another machine. Nothing is uploaded and nothing is paid for.
- `thumbnail`: several titled options, checked at the size people see them.
- `mobile-readability`: finds screen text a phone can't show, and the punch-in that fixes it.
- `diagram-build-up`: an Excalidraw drawing that appears piece by piece on the spoken word.
- `branded-logos`: official logos on the word that names them, 250 brands in the registry. You supply the logo files.
- `style-music-video`: performance takes placed on the song, cut on its hits, lip-sync measured in the render.
- `fmv-cutscene`: a pre-rendered story cutscene for a game, tested on viewers who know nothing about it.

**Cutting**

- Edges snap to pauses in the voice's pitch, and each one is checked on the source at every render. A transcript completes a clipped word, so it can't show one.
- A retake hidden inside one long transcript word is heard again: ten of ten planted ones were found.
- A cut proves its words: one that is said and not listed, or listed and not said, fails with the command that repairs it.
- A jump left uncovered in the finished picture fails with the cue to add.
- Every removal has an id, so one can be put back without moving the rest. `cut_review.py` makes a phone page that plays each join and what came out of it.
- Footage keeps its own frame rate. FCPXML keeps the camera's timecode. A separate microphone is lined up with the camera, clock drift included.

**On screen**

- `text_check.py --dwell` measures how long each line can be read and what crosses it, and `--fix` writes the times that work.
- One caption grouping for burned captions and subtitle files, with numerals and names kept together.
- A caption matches its word however the recogniser split it, a caption fix that matches nothing stops the build, and numbers can stay spoken.
- Burned captions stand on a backing and keep off the speaker's face, and a check fails them when they do not. The scaffold fits its text to every zone.
- One safe zone per delivery profile, read by every tool that places or checks text.

**Sound**

- Peaky speech reaches its loudness target: -14.0 LUFS where it used to land at -16.6 to -18.2.
- Tempo is fitted: a 142.01 BPM song reads 142.00, and half-time readings are corrected.
- A song that changes tempo gets a beat grid for each section, so cuts stay on the beat through a slowed intro or a second beat. One tempo held at least 90% of the song for 66% of several hundred real songs; section by section it holds for 86%.
- Reading the beats of an hour of audio takes 4 GB of memory. The step that estimates tempo used to need more than 10 GB for four minutes.
- `mix.py` keeps one piece of music playing at a time, makes room for effects, and measures every effect and sentence.
- `voiceover_check.py` fails one wrong, missing or extra word, and accepts "$200" for "two hundred dollars".
- The free draft voice installs itself on first use.

**Checking and changing**

- The report reads the last frame for the words the request ends on, works from the picture when no face is found, takes captions only from the project's own record, and asks for a line per shot in `LOOK.md`.
- A video that is damaged or cut off fails. ffmpeg skips what it cannot read and still exits 0, so such a file used to pass.
- New checks: blank picture under a voice, a first frame without its colour grade, stutter, jitter, one-frame flashes, private text on screen, captions against the voice, and a voice that is missing.
- `hf.py render --cue ID` renders one moment. `render_diff.py` proves that a change touched only its own seconds and puts the old frames back where it did not.
- `remux_audio.py` keeps every frame. It used to drop the last few when the mix was shorter than the picture.

**Delivery**

- Each file is measured and corrected against its profile, verified, and recorded with how it was made.
- `share.py` makes size-capped copies and sends them to a folder, a cloud drive or a phone. `review_page.py` puts a cut on a page made for a phone, and turns the notes into a list the next render has to answer.
- Generated video is written up as a request by default, with a placeholder in the cut.

A retro saves its lessons in your own configuration, and the next brief prints them.

One test starts from a raw take and runs the documented commands through to the delivered file, so the skills and the tools can't drift apart.

Works on Windows: text is read and written as UTF-8, and no tool looks for `python3`. A cut-down ffmpeg that a desktop app put on the PATH is passed over. Tools that start at the same moment no longer crash each other's compiled code.

## 1.1.0

Three skills join: `cinematic-grammar` (named shots per beat), `film-critic` (blind critic rounds capped at three by `critic_gate.py`, with `frame_metrics.py`) and `short-form-clip-pipeline` (rights and quality gates, owner approval of first posts, post health and a share-rate scoreboard, run by `clip_pipeline.py`). `video-director` routes to them. The tools have standard-library tests in `tests/`.

## 1.0.1

`render-verify` and `video-director` now carry hard bounds: a stop time, a render budget and a three-round review cap, written into `EDIT.md` before any render. Only a reproduced defect sends work back, taste notes go to `HUMAN_QUEUE.md`, and a delivered master stays frozen until every output from it is finished.

## 1.0.0

First release. The plugin, its skills and the read-only remote MCP are versioned 1.0.0.

## Public preparation

Prepared a history-free distribution boundary, a neutral showcase, explicit hosted-document publication, and a combined showcase/MCP deployment configuration.

Publication, production deployment, and host-specific media acceptance remain separate release steps. No historical production logs or personal workflow records are included here.
