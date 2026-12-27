# Plan the shoot

Work backwards from the cut: the planner can use a take only where it covers the whole shot, so coverage decides what the
edit can do. Counts are for a song of about three minutes.

## Agree on four things

One sentence of what the video is; the kind of edit; the locations; the moments that must be on camera. Offer three ideas drawn from
the lyrics and what the artist said, each with one frame described, and develop the one they pick.

## What to film

| Footage | How much | What the edit does with it |
|---|---|---|
| Setups (a place and a framing) | 4-6 | A new picture at every cut |
| Full-song lip-sync passes | 2 or more per setup: one wide or medium, one close | Any moment can be covered from any setup |
| A moving pass: handheld, following the energy | 2 | Fast cuts in the hooks that carry motion across |
| A held pass: locked or a very slow push, a whole verse | 1 per verse | Shots of 2-4 bars |
| Inserts of 2-4 s: hands, jewellery, shoes, signs, eyes, objects from the lyrics | 30 or more | One- and two-frame inserts on the snare, section starts |
| B-roll with no lips | 8-12 clips of 8 s or longer | Intro, outro, parts with no lead vocal |
| Slow motion | 1-2 moments per hook | One gesture held across a bar |
| A clean plate, camera locked, nobody in it | 5 s per locked setup | Compositing |

One shoot had two full passes out of fifteen takes, no inserts and 4-5 s of b-roll: the verses had few choices, 31 inserts were taken
from performance shots, and the title section looped.

## Shot list

One row per shot: id, section and song time, setup, angle, size, lens, camera move with its start and end frame, what the
performer does on which beat, capture fps, light, lip-sync or not, what the edit uses it for, priority, takes, shortest useful length.
Every section has two priority-A shots, and every must-have moment has its own. Name files `<shot>_T<take>`.

Whip in and whip out at the head and tail of every take: they become transitions made in the camera. Ask for sharp gestures on the
snare. For a wide letterbox keep eyes in the middle three quarters of the frame.

## Camera

| Capture fps | In a 24 fps video | Good for | Lip-sync | Light |
|---|---|---|---|---|
| 24 | real time | performance | yes | |
| 48 | 2x slower | a smooth float | yes, with the song played at 2x | 1 stop more |
| 60 | 2.5x slower | a hook accent | short phrases, song at 2.5x | 1.3 stops more |
| 120 | 5x slower | one gesture across a bar | a held word | 2.3 stops more |
| 240 | 10x slower | smoke, liquid, hair | | 3.3 stops more |

- Lock the frame rate at 24.00. Phones vary it in low light until automatic frame rate is off.
- Shutter at half the frame time (1/48 at 24 fps), or the nearest speed that keeps mains-powered lights from flickering: 1/60 where mains is 60 Hz,
  1/50 where it is 50 Hz.
- Lock ISO, white balance and focus per setup. Film in 4K, so a closer frame stays sharp.
- **Record sound on every take, with the song playing loud near the camera.** That sound is what places the take on the song.
- Sped-up playback for slow motion with lips: `ffmpeg -i song.wav -af atempo=2.0 playback-2x.wav`. Practise the phrase first.
- Action needed for a slow-motion shot is its length in the edit times the factor, plus 2 s.

## Light

Light faces for the look you will use. A print-style look needs a face at about 50-65% brightness, so bring a battery LED with a warm
gel for night exteriors, and put the extra stops into the slow-motion setups. Write one line per setup: key, fill, lamps in
the frame, colour.

## After the shoot

Line up the takes with `av_align.py` on location or the same night: it says which parts of the song each take covers, so count the full
passes. `media_probe.py` names variable-rate takes. Then `performance_cut.py fill` shows the sections with one setup,
while there is still time for a pickup.
