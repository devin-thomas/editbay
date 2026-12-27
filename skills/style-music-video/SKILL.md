---
name: style-music-video
description: A music video cut from an artist's performance takes, where the lips stay in sync and every cut lands on a hit that means something. Places each take on the song from its own sound, weighs the song's hits (section starts, drums returning, claps, kicks, sung lines), plans shots of varied length on them, evens out exposure before one film look, and proves sync in the render. 24 fps, with a picture from frame one. Use when asked to make or edit a music video, cut performance footage to a song, sync takes, plan a music video shoot or shot list, or re-cut a performance video. For a product promo or ident on a song, use style-music-promo.
---

# Style: music video

The artist performed the song many times; the edit chooses which performance the viewer sees at each moment. The song
decides when to change it.

Status: accepted on a finished music video. The tools here are that build's scripts rewritten for any song.

Paths: `$EB` is the editbay root, the folder holding `skills/` and `tools/` (`../..` from this skill's folder). Tools run as
`uv run $EB/tools/<tool>.py`. Composition time is song time. Planning a shoot comes first when there is no footage yet:
[references/plan-the-shoot.md](references/plan-the-shoot.md).

## Grammar

1. **24 fps, everywhere.** Takes, composition and render. Every cut sits on a 24 fps frame.
2. **A picture at frame one.** The first shot, or a title over moving footage, starts at 0.0 s, and the first change comes within
   the opening bars.
3. **Every cut lands on a hit that means something:** a section starting, drums coming back, a clap, a kick, a bass note, a line
   beginning. The heavier the hit, the more it earns a cut.
4. **Lengths vary with the energy.** Hooks 1-4 beats a shot, verses 2-8, intros and outros 4-16. A row of equal shots reads as a
   machine, so consecutive lengths differ. Let two or three verse shots run for 2-4 bars, straight through the lines inside
   them.
5. **Lips stay locked.** A take plays from song time minus its offset. A shot without lips (hands, street, crowd) can play from
   anywhere.
6. **A new setup at every cut.** When the same one has to follow itself, reframe about 15% closer.
7. **One look for the whole video,** over takes whose exposure already agrees.
8. **Decorate the snare.** A 1-2 frame insert, a flash, a hard punch-in of about 9%, or a stutter (the same 5 frames two or three
   times) lands on a clap, at least 1.2 s apart, mostly in hooks. Transitions are hard cuts.
9. **Ideas come from the lyrics, the footage and the artist's own words.**

## 1. Bring the takes in

footage-intake, then make constant 24 fps copies (`ffmpeg -i take.mov -vf fps=24 -fps_mode cfr -crf 16 -g 12 proxy/take.mp4`): a
variable-rate phone take drifts against the song. A slow-motion take shot at 60 or 120 fps is conformed with
`setpts=2.5*PTS` or `setpts=5*PTS` before `fps=24`.

Each take is placed on the song from the playback its own microphone heard. `performance_cut.py fill` does this for every take in step
3; run it for one take now to check the sound is good enough:

```bash
uv run $EB/tools/av_align.py footage/proxy/street.mp4 song.wav --json footage/align/street.json
```

It prints the offset, the drift, and the part of the song the take has no picture for, so count the takes that cover the
whole song. When the playback was stopped and started again inside a take, split the file at the jump it names. For a
slow-motion or silent take, find one word in the picture and write the JSON by hand: take time minus song time.

**Done when:** one take has an offset, and you know how many cover the whole song.

## 2. Map the song

```bash
uv run $EB/tools/track_map.py song.wav --separate --words --fps 24 --out beats/map.json --md beats/MAP.md --hits beats/hits.json
```

Fit the tempo on the stems: from the full mix, trap can read at half speed or an eighth off. The first downbeat in
`MAP.md` falls on the kick, in every tempo section it lists: a slowed intro has its own grid and its own downbeat. `hits.json` weighs each moment by what happens there: a section starting, drums coming back, a clap, a
line beginning, a kick, a bass note.

**Done when:** the heaviest hits are moments you would point at in the song.

## 3. Plan the cut

Choose the cuts section by section, with the shot range (shortest:usual:longest, in seconds) its energy asks for. At 142 BPM
a beat is 0.42 s, so a hook runs 0.4:0.85:1.75 and a verse 0.8:1.7:3.45; scale by your beat.

```bash
uv run $EB/tools/beat_grid.py cuts --hits beats/hits.json --window 30.6:40.8 --shot 0.4:0.85:1.75 --fps 24 --json cut/hook1.json
uv run $EB/tools/performance_cut.py fill --cuts cut/hook1.json cut/verse1.json --takes footage/proxy/*.mp4 --song song.wav \
  --setups footage/setups.json --cutaways footage/proxy/hands.mp4 --out cut/cutlist.json
```

`setups.json` is `{"take": "location or framing"}`. Every shot gets a take, its start in that take, a framing and an exposure, and the
first shot starts at frame 0. Then edit the rows that need a person's eye: the held verse shots, and each line that needs its own
picture. Show the creator a plain cut from this list first, with no effects.

**Done when:** `fill` prints PASS and the creator has seen the plain cut.

## 4. Build and grade

motion-build turns the cut list into clips on one timeline: `data-start` from `start`, `data-media-start` from
`media_start`, scale from `punch`. Then [references/grade.md](references/grade.md): apply each shot's `exposure`, then one look over
everything. Add the snare decorations last.

**Done when:** the composition holds every row of the cut list and one look.

## 5. Prove it

```bash
uv run $EB/tools/performance_cut.py verify renders/draft.mp4 cut/cutlist.json
```

It compares render frames with the takes and fails a shot more than one frame out of sync, a blank first frame, the wrong
frame rate, or a shot whose brightness is far from the rest, with the value to set. Then render-verify, with the master song put
back at unity gain (`remux_audio.py`).

**Done when:** `verify` and render-verify pass on the delivered file.

## 6. Feed the next shoot

`fill` names the sections with one setup. Write what the edit lacked into `footage/NEXT-SHOOT.md`: parts with few takes, inserts
borrowed from performance shots, dark locations, b-roll that had to loop.

**Done when:** the list has a count beside each item.

## Checklist

- [ ] Takes at constant 24 fps, each placed on the song
- [ ] Tempo and first downbeat confirmed on the drum stem; sections have an energy
- [ ] At least 90% of cuts on a hit; lengths vary; the first shot starts at frame 0
- [ ] Exposure evened before one look
- [ ] Lip-sync within one frame, measured on the render
- [ ] What the footage lacked is written down for the next shoot
