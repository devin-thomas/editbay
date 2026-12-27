---
name: voiceover
description: Script to narration you can time against, in the creator's own cloned voice when configured. Keeps one written script and derives the spoken line, generates one sentence per TTS request with one seed per beat, keeps every take, checks each sentence's words, pace and sound against the script, picks the best take, and hands written words with their heard times to captions and the beat sheet. Runs on this machine's GPU, on another machine over ssh, or with a free draft voice. Use when a video needs a voiceover, narration, or TTS, when a faceless explainer needs a voice, or when someone wants to rehearse a script's timing. To make a cloned voice first, use voice-clone.
---

# Voiceover

Pace is set when the voice is generated, never by stretching audio afterwards. Cloned voices read fast in one shot
(171-215 wpm measured); one request per sentence with one seed per beat, joined with 0.4 s, reads about 144 wpm.
It also keeps failures small: a garbled sentence is said again alone, and the rest stays byte-identical.

Paths: `$EB` is the editbay root, the folder holding `skills/` and `tools/` (`../..` from this skill's folder). Tools run as `uv run $EB/tools/<tool>.py`.
Voices are entries under `tts.voices` in `~/.config/editbay/config.json` or the project's `editbay.json`.

## 1. Write the script

Write it the way it reads on screen: "$3.2 billion", "1991", "C++", "50%". The tool derives the line the voice reads, and
captions keep yours. One paragraph per beat, tagged `[B01]`, in sentences under about 25 words. Cues go in brackets
(`[VISUAL: ...]`, `[SFX: ...]`, across lines too), `~~~cue ... ~~~` blocks, notes (`>`), headings, or lines beginning
`On-screen:`, `Pronunciation:` or `Metadata:`; they are filed in `narration/script-metadata.md`.

A name the voice gets wrong is a term in `transcript/glossary.json` with a `spoken` reading:
`{"canonical": "Kemeny", "spoken": "KEM uh nee", "variants": ["Kemeni"], "why": "name"}`. Let the speaker confirm the
readings once. Voice and tone come from the brand profile (`voice`). Guide: [references/script-craft.md](references/script-craft.md).

```bash
uv run $EB/tools/voiceover.py script.md --out narration --glossary transcript/glossary.json --dry-run
```

The dry run needs no voice yet.

**Done when:** the dry run prints every spoken line as the voice should say it, and only those lines.

## 2. Choose the voice

`--voice-config NAME` picks a voice; without it, the config's `tts.default_voice`. A creator's cloned voice comes from
`voice-clone`, and its profile holds whose voice it is, who approved it, when, and for which projects.
`voice_profile.py check NAME` proves the whole chain before the job. For draft timing, `--engine hyperframes` speaks with
Kokoro on any machine: its first run installs it into `~/.config/editbay/draft-voice-env` and downloads the 340 MB model.
`--engine say` uses the voices of macOS.

Disclosure is per platform, text and place (`none`, `description` or `screen`), in the voice's config entry; the default is
one line in the description. narration.json carries it to delivery.

**Done when:** `voice_profile.py check NAME` exits 0, or the timing draft uses `--engine`.

## 3. Generate

```bash
uv run $EB/tools/voiceover.py script.md --out narration --voice-config NAME --glossary transcript/glossary.json
```

The voice's entry says where it runs: `local` on this machine, `remote` over ssh. Either way the runner takes that
machine's GPU lock, loads the model once, and says only what changed: a take is reused when its words, voice, reference,
model, settings and seed all match. A remote job works in a folder named `STORY--PRODUCER` (`--story-slug`,
`--producer-callsign`), so two narrations on one host stay apart.

While another job holds the GPU, the runner waits in line for up to 45 minutes and prints who holds it. Run it in the
background and carry on with the edit: narrate the same script into another folder with a draft engine for timing, and
swap in the cloned takes when they land. If the wait runs out, the same command rejoins the line with every finished
sentence kept.

**Done when:** `narration/narration.wav` and `narration/narration.json` exist.

## 4. Check and select

Transcribe `narration.wav` once, after the TTS job so they do not share the GPU (transcript-reconcile step 2; turbo is
enough), then:

```bash
uv run $EB/tools/voiceover_check.py narration/narration.json transcript/t.turbo.json --glossary transcript/glossary.json
uv run $EB/tools/voice_takes.py select narration
```

The check compares what was heard with what should have been said, both in one normal form. One real word difference
fails a sentence: a dropped "never", "and" for "in". Spelling differences pass and are printed. It also flags pace
(120-200 wpm while speaking), clipping, gaps, cut-off ends, and sentences that stand out in level or pitch.

A failing sentence prints a ready `--redo` list. Each redo adds a take beside the earlier ones; transcribe and check
again. When the same words fail twice, the check prints the recogniser's own text: a spelling goes in the glossary's
variants, a wrong sound gets a `spoken` reading. After two re-rolls the sentence is the problem, and the third take
prints its history with two rewrites to try.

`select` compares the checked takes and joins the best one of each sentence. Its table is the narration's result.

**Done when:** `voice_takes.py select narration` exits 0: every sentence has a take with 0 wrong words, a pace inside the
limits and no signal fault. The whole narration reads at 140-165 wpm.

## 5. Hand off timings

`voiceover_check.py` writes `narration/words.words.json` when every sentence passes: the script's written words with the
times they were heard. beat-sheet anchors to it and captions display it, so "40 times" is spoken "forty times" and
captioned "40 times". When `select` changed a take, transcribe and check once more first.

**Done when:** `narration/words.words.json` is newer than `narration.wav`.

## 6. Rehearsal, when a person will read it

```bash
uv run $EB/tools/voiceover.py script.md --out narration --rehearsal cut.mp4
```

`rehearsal.mp4` is the cut without sound, captioned at the narration's pace (leave the video out for plain captions).
`CARD.md` holds at most ten short bullets. Send both to the speaker's phone before the take.

**Done when:** the speaker has both files.

## Checklist

- [ ] Dry run read: spoken lines right, cues filed
- [ ] `voice_profile.py check` exits 0; disclosure set for each platform
- [ ] `voiceover_check.py` exits 0
- [ ] `voice_takes.py select` exits 0; whole narration 140-165 wpm
- [ ] `words.words.json` handed to the beat sheet
