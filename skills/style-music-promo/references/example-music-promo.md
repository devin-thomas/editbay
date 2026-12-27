# Worked example: a trailer for a music player app

A made-up brief with real timings, to show how a map becomes an edit.

Brief: a 30-40 s "Coming soon" trailer for a phone and tablet music player, on one supplied song at 125 BPM. The song plays
from the app itself, the app's icon becomes a liquid-glass object that fills, the tablet is shown with real taps, and the
maker's mark closes it. Then a 9:16 cut.

## What the map says

125.0 BPM (period 0.48005 s), first beat 0.058 s. Bars 1-8 intro (vocals and melody, no drums), bars 9-16 hook (808 on
beat 1 of odd bars and beat 2 of even bars, clap on beat 3, 8th hats), bars 17-18 break (drums and bass out), bar 19 the
verse. A musician may call 8 bars at this tempo "a sixteen": settle the count in bars before you plan. Two lyric anchors in
the hook (song 25.10-25.80 s and 28.54-29.64 s) can each time a transformation.

## Decisions, and why they work

- The song starts at T 1.442 so beat 0 lands at T 1.500: every beat is 1.5 + 0.48005k in the edit.
- The cold open is a macro on the song row and mini player: the real tap, then the play icon flips to pause on the
  first note, then the camera pulls back. Frame 0 is the app, not black.
- The icon push: the phone's own close animation shrinks the app into its home-screen icon; the edit pushes into that icon
  and cuts under a flash to the glass icon's first frame at the same size.
- The drop coincides with the camera diving into the liquid, then a white flash into the cover wall; the phone's
  catalog fling is recorded so that it is already moving on the downbeat.
- Real taps land on the beat: one tab on bar 11's downbeat, the next on its clap, the tablet's sidebar folding on bar 12's
  clap.
- The two lyric anchors swap the devices; the flurry sits in bar 15; the second swap brings back the phone for the pause.
- Nothing sounds before the song's first note (T 0-1.442). A swell or a tap click there is heard as a wrong first note.
- The song fades, linearly, from the end of the last lyric line (T 31.482) to zero at the real pause (song 31.313 s, 53 ms
  after beat 65, T 32.755). The lockup is silent apart from the pause-tap click, and the closing mark's hit rings out on
  bar 19's downbeat. Glow pulses keep the rhythm through the silence (T 33.406, 33.886, 34.366). No echo or reverb is added
  to the song: it would change a finished piece of music.

## What it costs

Plan for about 13 simulator takes to keep 5, three rounds of timestamp fixes on the simulator video, and one full plate
re-render. Blender plates take longest: about 900 frames per aspect at 7-12 s each on a laptop GPU. The HyperFrames
render of the whole piece takes 2-3 min.
