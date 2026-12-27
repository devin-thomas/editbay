---
name: sound-bed
description: "Sound for an edit: a music bed at an exact tempo (generated with its beat grid, or a supplied track measured for one), a bed plan where music never overlaps music, synthesised SFX placed on the beat sheet's cues, music ducked under the voice, a mix mastered to the delivery target, and measured checks that every effect is heard, the voice stays on top and each picture event has its sound. Use when a video needs music, sound effects, sound design, ducking, a mix, cuts on hits, or loudness to spec (-14 LUFS for reels and shorts, -16 for narrated explainers); before motion-build renders its review cut."
---

# Sound bed

Sound is half of what reads as "editing". The bed sets pace, SFX punctuate what the eye sees, the voice wins, and the
file that ships is measured.

Paths: `$EB` is the editbay root, the folder holding `skills/` and `tools/` (`../..` from this skill's folder). Tools
run as `uv run $EB/tools/<tool>.py`. `TARGET` is the delivery profile's `target_lufs` in config (-14 for reels and
shorts, -16 for a narrated explainer): the mix, the remux and the check all take the same number. Music policy comes
from the brand (`audio.music_policy`).

## 1. Choose the music

In order of preference, subject to the brand's music policy: the creator's own tracks; a generated bed from
`beat_bed.py` (original, deterministic, exact grid); CC0 or CC BY tracks with credit written into the delivery notes.
Generated-by-API music (Suno through kie.ai, ElevenLabs Music) is a paid, opt-in route: estimate the cost in
`HUMAN_QUEUE.md` first. A bed is a clean track file (the master, a download, or a separate recording of the music
alone), so no menu clicks or interface sounds come with it.

Put about three candidates over the draft and pick by ear:

```bash
uv run $EB/tools/mix.py --out sound/previews --duration DUR --voice narration/narration.wav --audition a.mp3 b.mp3 c.mp3
uv run $EB/tools/beat_bed.py --bpm 104 --sections intro:2,build:2,main:8,outro:2 --style pulse --out sound/bed --end-hit
```

**Done when:** `sound/previews/` holds a mix per candidate (or the creator named the track), and its licence is written
down.

## 2. Measure the track

```bash
uv run $EB/tools/beat_grid.py detect track.wav --json sound/track.grid.json
uv run $EB/tools/track_map.py track.wav --separate --words --out sound/map.json --md sound/MAP.md --hits sound/hits.json
```

`beat_grid.py` gives the tempo fitted to the onsets, the beats and the drift. A song with a slowed intro or outro, or a second beat,
gets a grid for each section: both tools print the sections, and cuts follow them. Keep a fractional tempo as measured: a
song that was detuned or sped up after it was made has one. `track_map.py` adds bars, sections,
groove and weighted hits: use it to choose where the track is entered (where it picks up) and where cuts go.
`--compare reference.mp3` puts band balance, width and onset density beside a reference.

Cuts follow the hits and vary:

```bash
uv run $EB/tools/beat_grid.py cuts --hits sound/hits.json --window 0:30 --shot 0.8:1.7:3.45 --json beats/cuts.json
uv run $EB/tools/beat_grid.py align --cuts beats/cuts.json --beats sound/track.grid.json --hits sound/hits.json
```

`align` prints each on-beat rate beside its chance baseline, and fails a cut list whose shots are all one length.

**Done when:** a grid JSON exists (and a hit list for a music-led piece), and the printed tempo matches the track.

## 3. Effects and events

`uv run $EB/tools/sfx_synth.py --out sound/sfx` makes a deterministic palette (whoosh, click, tick, pop, impact, riser,
shimmer, glitch, type, ding, swell). Put an `sfx` name on the cues that earn one: entrances get a whoosh or click, a
lock-up gets an impact, a list item gets a tick, a reveal gets a shimmer. One sound per idea. Placement, levels and bed
plans: [references/mix-rules.md](references/mix-rules.md).

List the picture moments that need a sound (a hit, a breach, a lock-up) in `beats/events.json` as
`[{"t": 25.125, "id": "breach"}]`.

**Done when:** every `sfx` in the beat sheet names a file in `sound/sfx/`, and the events are listed.

## 4. Mix

```bash
uv run $EB/tools/mix.py --out sound/mix.wav --duration DUR --voice narration/narration.wav \
  --music sound/bed.wav --music-gain -8 --duck 14 --sfx beats/beats.resolved.json --sfx-dir sound/sfx \
  --sentences narration/narration.json --target TARGET --tp -1.5
```

A voice cut from footage goes in as `--voice cut/cut.mp4` without `--sentences`: its own pauses mark the sentences.

Several pieces of music go in a bed plan (`--music-map sound/beds.json`). A supplied song is marked `--song`: nothing
sounds before its first note and it is mastered by gain alone. The mix reports the bed under the voice per sentence
(floor 12 LU) and each effect against the voice and music, and exits 1 with the change that fixes each failure.
Apply it and run again.

**Done when:** `mix.py` exits 0: the master is within 1 LU of the target under the true-peak ceiling, every sentence is
clear of the bed, and every effect is audible and under the voice.

## 5. Hand to the build and check what shipped

The composition plays `sound/mix.wav` as its only audio. HyperFrames changes the rendered audio level (by -1.4 to
-1.8 dB in our measurements, sometimes not at all), so put the mastered mix back after each render:

```bash
uv run $EB/tools/remux_audio.py renders/review.mp4 sound/mix.wav --out renders/final.mp4 --target TARGET --tp -1.0
uv run $EB/tools/beat_grid.py events renders/final.mp4 --events beats/events.json
uv run $EB/tools/loudness.py renders/final.mp4 --target TARGET --tp -1.0
```

A file the creator cut outside editbay gets the same two measurements, and a master with
`uv run $EB/tools/loudness.py IN --normalize OUT --target TARGET --tp -1.0` when it misses.

**Done when:** the delivered file measures on target and every event has its sound.

## Checklist

- [ ] Music source allowed by the brand; licence recorded; previews heard; grid exists
- [ ] One sound per idea on the cues; picture events listed
- [ ] One music source at any moment; no sting while a bed plays; nothing before a song's first note
- [ ] `mix.py` exit 0; delivered file passes `loudness.py` and `beat_grid.py events`
