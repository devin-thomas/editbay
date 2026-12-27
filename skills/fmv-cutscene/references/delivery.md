# Sound, masters and playing it in the game

## Sound

Keep the game's score, so its hits place the cuts. Three hits held the measured 42 s opening, at 16.17 s,
23.17 s and 34.33 s, with the biggest last. Write new effects for the new pictures; an effects bed made for the old cuts lands
on nothing. Pull the sound back just before the biggest hit. A visible strike far from the camera, such as
lightning or a giant's footstep, is heard 0.3 s after it is seen.

Measured on the finished film: -14.1 LUFS, -1.1 dBTP, hits within 0.02 s of their marks. Measurement can't judge the
balance of rain, effects and score, so ask the creator to listen when they watch.

## Masters

| Master | Setting on the measured opening | Used for |
| --- | --- | --- |
| Viewing | 1440x1080, 24 fps, H.264, with the mix | Watching and review |
| Game | 1440x1080, 30 distinct frames a second, lossless video and PCM sound | Every encode |

Render the game master in the shape the game shows. Render at the rate the game plays, since a 24 fps film converted to 30
stutters. A crop of the viewing master is a different picture: a fault such as a doubled hero can sit in the 4:3 game
version alone, and reviewers who were given the widescreen one never see it.

## Encodes

- Start a new group of pictures at every cut.
- Rain, spray, drifting fog and crowds cost the most bits, and dark gradients break first. Look at those shots first in every encode.
- Set the bitrate by playing it. On one software-decoding console 2.2 Mbit/s skipped 14 of 1,260 pictures and showed 138
  late; 1.75 Mbit/s played them all on time. A similar machine skipped 87 and showed 289 late, and played clean at 1.65.
- When pictures drop, measure the player before lowering the film. One console showed 1,044 of 1,260 because its player
  read, unpacked, decoded and showed each picture in turn and lost disc sectors. Overlapping those steps gave 1,258 of
  1,258 at the full 30 a second, so there was no need to settle for 20.
- A machine far below the others can play its own film made from the same staging file: same cuts, cameras and sound, with
  the game's own models drawn offline at high resolution and far more objects than it could draw live.

## Prove it in the game

On each machine or its emulator, from power-on:

1. The film plays inside the game's normal flow and the next screen appears.
2. The game counts pictures shown, late and skipped. The target is all shown, none late.
3. Sound against picture is measured at several cuts from start to end, so drift shows.
4. Skipping works from the first moment, and the game's state afterwards equals the state after watching.
5. With the film file missing or damaged, the game goes on to the next screen.

Do the game's main machine first, then the rest one at a time from the same frozen master.
