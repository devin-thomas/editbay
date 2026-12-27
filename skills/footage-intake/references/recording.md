# Before and during a recording

## The recording card

Send it as soon as the script has a shape: one page, filled in for this piece. Then ask for a 20-second test before any real take.

```
Say:      the opening line, then two or three points from the beat list (not a script to read)
Camera:   landscape, lens at eye height, 4K at 60 fps, HDR off, Auto FPS off, exposure and focus locked
Framing:  head and shoulders with space above the hair and on both sides (a vertical crop is taken from this)
Light:    soft, slightly above the lens and to one side; look for glare on glasses
Sound:    the microphone close and out of the middle of the frame; camera sound stays on (it is how the two are lined up)
Start:    five seconds of silence, one clear clap in view, then talk
Files:    send the unmodified original (phone: Share > Export Unmodified Original > Files), and the mic file
```

## The test take

1. `media_probe.py TAKE.mov --expect-fps 60`: the rate that was shot is the rate that arrived.
2. `av_align.py TAKE.mov MIC.wav --out media/test-synced.mov`: one offset or a steady drift, and full coverage.
3. `contact_sheet.py media/test-synced.mov --count 6`: headroom, light, glare, anything private behind the speaker.
4. Send the synced preview back with what to change. The creator judges sync, framing and light on 20 seconds, not after
   an hour of takes.

## Screen, camera and sound at once

Record every source to its own file at its native size and 60 fps, and combine them in the edit.

| File | Holds | Why |
|---|---|---|
| `screen` | the display, no camera bubble | the crop and the layout stay open |
| `webcam` | the camera, not keyed | the key can be redone |
| `audio` track 1 | the microphone, straight from its input | a monitor mix has the desktop sound in it for good |
| `audio` track 2 | desktop sound | it can be lowered, ducked or left out |

- Put the microphone on the screen and camera files too: they line up by sound even when they start a second apart.
- In OBS, one recording makes one file; the Source Record plugin adds a recording filter to each source. Wear headphones when a
  take plays sound.
- Check the setup with an 8-second take while the desktop plays something:
  `media_probe.py TAKE_FOLDER --expect-files screen.mp4,webcam.mp4,audio.mp4 --expect-fps 60 --capture`. The microphone track
  stays at the room's noise while the desktop track peaks.
- Cut them together with `cut_render.py --streams` (rough-cut, step 3).

## Which capture to use

Take the first that the program offers. The further down, the more can go wrong: focus, scaling, dropped lines, another
window in front, a late start.

1. **The program's own frames.** An emulator's frame dump or movie recording, a game engine's movie mode (Unreal's Movie Render
   Queue, Unity Recorder, Godot's `--write-movie`), a browser page through HyperFrames or the browser's own screencast, an
   Electron window's off-screen frames, a simulator's `recordVideo`.
2. **An off-screen render** of the same scene or page.
3. **Window capture.**
4. **The whole screen.** A locked or sleeping display records black.

Render above the delivery size and scale down: small text and thin lines survive. When a program is new here, find its frame
output first and add the working command to this list. Then judge the file by its content:
`media_probe.py CAPTURE --capture --expect-frames N`, with N from the program's own clock.
