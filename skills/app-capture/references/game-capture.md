# Game and emulator capture

Footage of a game comes from the program itself where it can, and the person at the computer notices nothing.

## Source, best first

1. **The program's own frame output.** An emulator's frame or AV dump of an input movie, an engine's offline render, a
   replay exporter, a libretro core run headless. Every frame is there once, at native size, with no window at all.
2. **A window capture** of that one window (never the whole display, which picks up crash dialogs, notifications and
   other windows).
3. A display capture only when nothing else can see the picture; crop it to the game and read every contact sheet for
   foreign windows.

Capture-software scene changes (adding or repointing a source) are agreed in the brief, before the session.

## Input

- Play from deterministic input: a TAS movie, a replay file, a script the emulator loads. The take can be recorded
  again, at a new length, with the same result.
- For live control, post key messages to the game's own window. Global keystrokes land wherever the person is typing.
- Choose a scene the game renders live. Boot and intro demos are often pre-rendered video.
- To get a clean plate (no HUD, no constant jumping, one character still), script it: a save state plus memory or input
  edits.

## The window

- Launch a window that takes no focus: no activation, no foreground call, no always-on-top. Hidden is best; otherwise a
  place the person is not working.
- Start muted. The soundtrack comes from the program's audio dump or the edit.

Released tools for this, to use before writing a capture script:

| Job | Tool |
|---|---|
| Start a Windows program without taking focus, muted, kept on one display, or on a desktop that is never shown | [NoActivate](https://github.com/uppercut-labs/ps-kit/tree/main/packages/no-activate) (`Start-NoActivate -Mute`, `Invoke-OnPrivateDesktop`, `Get-ForegroundPid` to prove focus stayed put) |
| Run an emulator headless with an isolated profile, muted, play an input movie, grab its window, stop only that process | [`@uppercut-labs/emulator-session`](https://github.com/uppercut-labs/game-kit/tree/main/packages/emulator-session) |
| Run a libretro core with no window or audio device and scripted pad input | [libretro-guest-probe](https://github.com/uppercut-labs/game-kit/tree/main/packages/libretro-guest-probe) |
| Capture one window on macOS or Windows | [mac-window-tools](https://github.com/uppercut-labs/game-kit/tree/main/packages/mac-window-tools), [`uppercut-windows-window-capture`](https://github.com/uppercut-labs/py-kit/tree/main/packages/uppercut-windows-window-capture) |

Some programs take focus whatever they are asked; run those on a private desktop or a second machine.

## Picture

- Native resolution and aspect. Stretching to a widescreen window is visible at once.
- Record lossless or near-lossless (`-c:v ffv1`, or `libx264 -qp 0`), at the game's frame rate. Upscale in the edit by a
  whole number with nearest-neighbour for pixel art.
- Label emulator footage as emulator footage.

## Check every take

```bash
uv run $EB/tools/sim_take.py check takes/g1.mkv --size 640x480 --fps 60 --seconds 12 \
  --scene stills/stage2.png --at 2 --motion 3:9 --max-hold 3
```

- `--size`: the game's native size.
- `--seconds` and `--fps`: every frame arrived.
- `--scene`: a still of the intended screen, so a title screen or the wrong stage fails.
- `--motion`: repeated frames during movement (a 60 fps game recorded at 30, or dropped frames) fail as stutter.
- `--max-hold`: a source that froze.
- An empty or one-colour file fails on its own.

Then read a contact sheet of the take for dialogs, notifications and foreign windows, and confirm no process you
started is still running.

**Done when:** each take passes the check, its sheet is read, the foreground window is the one the person left there,
and no launched process remains.
