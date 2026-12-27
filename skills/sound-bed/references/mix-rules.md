# Mix rules

## Levels

- Targets: -16 LUFS integrated for narrated explainers, -14 for reels and shorts; true peak -1.5 dBTP on the mix so
  the AAC encode stays under -1.0.
- Voice to bed: at least 12 LU between the voice and the bed in every sentence, its first second included
  (`--min-separation`). Mixes that passed review: a bed 12-13 dB under the voice on shorts, about 20 dB under on the
  first ones (a -24 LUFS lo-fi bed ducked further by sidechain). The default duck of 14 dB lands in that range.
  Game or app audio under talk sits at about 0.3 volume.
- Effects: -8 to -12 dB relative to the mix for entrances; impacts can go to -6 on a lock-up. `mix.py` holds each one
  between 20 LU under what plays with it and 3 LU over the voice.
- Measured references: other people's reels often master at -12 LUFS with -0.6 dBTP peaks; match the platform target,
  not the reference.

## Placement

- An effect's loudest moment lands on its cue (`"align": "peak"`), so a riser arrives on the hit. A sound that starts
  quietly or repeats (typing) takes `"align": "onset"`. Beat-sheet cues sit 50 ms ahead of the picture: sound that
  lands exactly with the frame reads as late.
- One sound per idea. A sound on every element is noise, and repeated identical whooshes read as a template.
- A feature effect gets room: `"solo": true` drops the bed from 0.3 s before it until 0.2 s after, with a 0.8 s
  release. `"duck_db": 8` dips it part of the way.
- Pre-drop gap: silence the bed for half a beat before the biggest hit (`beat_bed.py --gaps`).

## Beds

- One music source at any moment. A track ends and reaches silence before the next begins; no crossfades. A sting
  plays alone in the gap.
- One track can be re-cut on bar lines: the next bed starts where the last ends with `"splice": true`, and
  `"start_bar"` enters the file on a downbeat of its grid.
- `"points"` automates level: lift a quiet breakdown, or raise the bed after the voice ends.

```json
{"beds": [
  {"file": "a.wav", "from": 0, "to": 18.0, "grid": "a.grid.json", "start_bar": 9, "gain_db": -8},
  {"file": "a.wav", "from": 18.0, "to": 30.0, "start": 61.5, "splice": true, "points": [[24, 0], [25, 6]]},
  {"file": "b.wav", "from": 33.0, "to": 45.0, "gain_db": -10}
]}
```

## Supplied songs

- Mark it `--song` (or `"song": true`). Nothing sounds before its first note, not a swell, click or tone. Nothing is
  added to the song: no echo or reverb. It is mastered by one gain, never compressed.
- Ending on an event: `echo_tail.py --stop S` fades the song into it and stops (`--fade-from F` sets where the fade
  starts). The last hit of a generated bed rings 1.5-2.5 s under the end card.
