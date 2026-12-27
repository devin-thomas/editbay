---
name: app-capture
description: Capture real product footage for an edit. Scripted performances on the iOS Simulator (iPhone and iPad) synced to the soundtrack by the app's own Now Playing clock; a website or web app recorded in real Mobile Safari at 60 fps with one dense scroll; and game or emulator footage from the program's own frame output, without taking focus or making sound. Includes the checks every take passes (wrong scene, repeated or frozen frames, stutter, empty files, private text). Use when a trailer, promo, demo, short, explainer or music video needs genuine product UI, web pages or gameplay rather than mock-ups, or when a web page shot is too small to read on a phone.
---

# App capture

The product is the proof: film the real thing doing the real task, from the current build.

| Footage | Route |
|---|---|
| A native iOS app, synced to a song | stages 1-5 below: a UI test plays the song in the app and acts on song time |
| A website or web app | [Web pages in the simulator](#web-pages-in-the-simulator) |
| A game or an emulator | [references/game-capture.md](references/game-capture.md) |

Paths: `$EB` is the editbay root, the folder holding `skills/` and `tools/` (`../..` from this skill's folder). Tools run
as `uv run $EB/tools/<tool>.py`. The performer template is in [assets/driver/](assets/driver/).

## Every take

- Run the real task in the real product. When the edit compresses waiting time, put a "sped up" label on those
  frames; leave the product's own delays at their real speed everywhere else.
- Every change on screen has a visible cause (a touch mark, a cursor on the control, text being typed) and the take
  runs on to its result.
- Name the subject of each take and give it a time box in minutes; a ten-second shot is not an afternoon.
- Record the build (commit or release) and the source address with the file in the asset ledger.
- Check it, then look at it on a contact sheet:

```bash
uv run $EB/tools/sim_take.py check takes/A1.mov --scene stills/expected.png --motion 3.0:7.5 --max-hold 4
uv run $EB/tools/leak_check.py takes/A1.mov --patterns privacy.txt
```

## 1. Set the stage

- Build the app you are filming fresh and install it on each simulator (`xcrun simctl install <udid> App.app`); note the
  commit. Fix brand bugs you notice before filming (a sheet that ignores the accent colour, a 100 px hero image):
  filming a bug makes it canon.
- Appearance and status bar: `xcrun simctl ui <udid> appearance dark` and
  `xcrun simctl status_bar <udid> override --time "9:41" --batteryState charged --batteryLevel 100 --wifiBars 3 --cellularBars 4`.
  Clear the overrides when done.
- Devices: an iPhone in portrait and an iPad in landscape (sidebar layouts only appear there). Know where the app's icon
  sits on the home screen if a shot uses it; the test runner installs its own icon there (patch it in the edit with a
  crop of the same wallpaper slot taken with the runner uninstalled).

**Done when:** both simulators show the current build, dark, at 9:41, and the song plays in the app by hand.

## 2. Write the performance

Copy `$EB/skills/app-capture/assets/driver/` into the project (`driver/`), set `APP_BUNDLE_ID`, adapt `startSong()` to
the app's path to the track, and write one `testTake…` per take from the edit's beat sheet: the shots you need, each at
a song time. The base class skips XCTest's idle waits (without this every gesture lands 1-2 s late while music plays),
logs every action, schedules with `at(song_seconds)`, and refines song zero from the Now Playing clock. Patterns,
helpers and the traps that cost takes: [references/performance-driver.md](references/performance-driver.md).

**Done when:** each needed shot has a scheduled action in a take, and a dry run passes (`xcodegen generate`, then a probe
test printing `app.debugDescription` for the screens you touch).

## 3. Record takes

```bash
cd driver && ./take.sh <udid> A1 Takes/testTakeBookends      # -> takes/A1.mov, .clock, .events, .xcodebuild.log
```

Record several takes cheaply (each is ~1 min) instead of fixing one: a take that drifted or hit the wrong element is
evidence for the next. Contact-sheet every take (`contact_sheet.py takes/A1.mov --every 1.5`) and read it before syncing.

**Done when:** every shot in the beat sheet exists in some take, looked at on a sheet.

## 4. Sync and align

```bash
uv run $EB/tools/sim_take.py sync takes/A1.mov --roi X,Y,W,H --start A --end B --thr 0.5   # offset = video - song
uv run $EB/tools/sim_take.py align takes/A1.mov --offset 23.618 --lead 3 --duration 41 --all-intra --out hf/assets/takes/A1.mp4
uv run $EB/tools/sim_take.py events --clock takes/A1.clock --events takes/A1.events --offset 23.618 --json takes/A1.touch.json
uv run $EB/tools/sim_take.py changes takes/A1.mov --roi X,Y,W,H --start A --end B --offset 23.618   # exact pause frame
```

Sync on a window where Now Playing is settled (not while the sheet animates), in each Now Playing window of the take
(a streaming stall shows up as a changed offset). Never convert simulator video with a plain `trim`: the recordings are
sparse VFR with DTS far behind PTS and a naive cut shifts content 0.8-2.7 s early. Details and the segment math the
edit uses (synced vs anchored segments): [references/sync-and-align.md](references/sync-and-align.md).

**Done when:** every take has an offset with spread under 0.07 s, an aligned constant-fps file, and a touch JSON.

## 5. Hand to the edit

The composition places segments from the aligned files: a **synced** segment (any shot where a clock, progress bar or
counter is visible) uses file time = trailer time - song start + lead; an **anchored** segment pins a logged event to a
beat. Touch indicators come from the touch JSON, drawn 0.09 s after each logged call. After render, run the sync gate:
OCR the in-app clock or listen counter off rendered frames and compare with the soundtrack.

**Done when:** the render's sync gate passes on every Now Playing shot, and the touch overlays sit on real taps.

## Web pages in the simulator

Real Safari draws the mobile layout, so text that is unreadable as desktop footage reads on a phone. Needs a Mac with
Xcode, an iOS runtime and `xcodegen`; use a simulator device of its own so other work's simulators stay untouched.
Deploy first and record the public address: `web_take.sh` fails a local one, and the leak check reads the frames.

```bash
ACTIONS="wait:1;drag:up:900:4;wait:1;tap:Get started;wait:2" BUILD=<commit> \
  $EB/skills/app-capture/assets/web-driver/web_take.sh takes/w1.mp4 12 https://example.com/pricing
uv run $EB/tools/sim_take.py events --clock takes/w1.clock --events takes/w1.events --offset 0 --json takes/w1.touch.json
uv run $EB/tools/sim_take.py check takes/w1.mp4 --seconds 12 --fps 60 --motion 1.5:6.0
```

- **One dense gesture per scroll.** `drag:up:<points>:<seconds>` is a press-drag at constant speed, touching only the page;
  over about 520 points it becomes several with a short rest between, the way a thumb scrolls. It holds at
  the end. 200-300 points a second reads as deliberate. Several coarse swipes read as hard steps, and opening `#anchor`
  addresses jumps with a blank flash.
- **60 fps** (24 for a cinematic or music piece). The recorder writes a frame only when the screen changes; the script
  holds frames to a constant rate. `check --motion A:B` over the gesture fails stutter and jumps.
- **Cut from frames.** Effects show on screen about 0.6 s after their logged time and taps about 1.4 s after (measured
  with XCUITest, which waits for the page to idle).
- A smooth pan over a full-page screenshot in the composition is the other smooth route for a page with nothing to tap.

**Done when:** the take is `seconds x fps` frames, passes `check` and the leak check, and every tap shows its result.

## Checklist

- [ ] Every take: real task, visible cause and result, `check` and leak check pass, build and address in the ledger
- [ ] Fresh build, dark, 9:41, brand bugs fixed before filming
- [ ] Performer skips quiescence; takes schedule on song time; events logged
- [ ] Takes looked at on sheets; runner icon patched if the home screen shows
- [ ] Offsets measured on the app's clock; aligned with `sim_take.py align`, never a naive trim
- [ ] Synced segments for any visible clock; sync gate passes on the render
