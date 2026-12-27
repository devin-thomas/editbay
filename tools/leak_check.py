#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10,<3.14"
# dependencies = ["uppercut-screen-text @ https://github.com/uppercut-labs/py-kit/releases/download/uppercut-screen-text%401.0.1/uppercut_screen_text-1.0.1-py3-none-any.whl"]
# ///
"""OCR a video and fail when private text is readable on screen, past a cover by even one frame.

Usage:
  uv run leak_check.py VIDEO [--patterns FILE ...] [--windows A:B,C:D] [--json OUT] [--pad 0.5] [--edge 0.6]
                             [--step 0.25]

  --patterns  (repeat it for more files) one regular expression per line (case-insensitive, "#" starts a comment): the words of a private
              page, names a blind comparison must not show, an email rule such as
              [\\w.+-]+@(?!example\\.com)[\\w-]+\\.\\w+ . These are built in and always checked: localhost, loopback
              addresses (127.x, 0.0.0.0, [::1]), private addresses (10.x, 172.16-31.x, 192.168.x, 169.254.x,
              100.64-127.x) and tailnet names (*.ts.net).
  --windows   the covered stretches of the program, in seconds. Every frame within --edge seconds of each end of a
              cover is read, on both sides of it.

Which frames are read: every frame at the window edges, one every --step seconds elsewhere, the first and last
frame, and the frame where a still picture suddenly changes (a tab switch or a popup lasting a few frames). Once a
frame hits, every frame back to the previous read and forward to the next clean one is read, so each hit has its
exact first and last frame. A part of the picture that has not changed reuses its reading. Every frame is decoded.

For each hit it prints the matched text, its frames, its box, and the cover window that hides it (the hit plus
--pad seconds each side), then the ffmpeg command that paints the covers and the command that re-checks the result.
Exit 0: nothing matched. Exit 1: a hit, or the file does not decode to its own frame count. Exit 2: bad input.

The reading, the frame selection and the patterns are the uppercut-screen-text package (OCR engine, measured recall
and speed in its README). The 0.5 s pad comes from a real edit: cover windows ending on the scan's last detected
frame let 5 to 14 frames through in 3 segments.
"""
import argparse
import json
import shlex
import sys
from pathlib import Path

from uppercut_screen_text import check, cover_command, load_patterns, merge

from ffpin import FFMPEG, FFPROBE
from output_path import output_path


def die(message):
    print(message, file=sys.stderr)
    sys.exit(2)


def parse_windows(text):
    out = []
    for part in filter(None, (p.strip() for p in (text or "").split(","))):
        try:
            a, b = (float(v) for v in part.split(":"))
        except ValueError:
            die(f"--windows takes A:B,C:D in seconds, not {part!r}")
        if not 0 <= a < b:
            die(f"--windows {part!r}: the start must be 0 or later and before the end")
        out.append((a, b))
    return out


def span(window):
    return f"{window[0]:.3f}:{window[1]:.3f}"


def shown(command):
    return " ".join(shlex.quote(c) for c in command)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--patterns", action="append", default=[], metavar="FILE")
    ap.add_argument("--windows", help="covered stretches, A:B,C:D seconds")
    ap.add_argument("--json", type=output_path)
    ap.add_argument("--pad", type=float, default=0.5, help="seconds a cover overshoots each end of a hit")
    ap.add_argument("--edge", type=float, default=0.6, help="seconds around each cover end read frame by frame")
    ap.add_argument("--step", type=float, default=0.25, help="seconds between reads elsewhere")
    a = ap.parse_args()
    if a.step <= 0 or a.pad < 0 or a.edge < 0:
        die("--step must be above 0, --pad and --edge 0 or more")
    try:
        patterns = [p for n, name in enumerate(a.patterns or [None]) for p in load_patterns(name, private_network=n == 0)]
    except (OSError, ValueError) as e:
        die(f"patterns file: {e}")
    windows = parse_windows(a.windows)
    video = Path(a.video)
    if not video.is_file() or not video.stat().st_size:
        print(f"FAIL {video}: the file is missing or empty. Render it again, then run this check again.")
        sys.exit(1)
    try:
        report = check(video, patterns, windows, pad=a.pad, edge=a.edge, step=a.step, ffmpeg=FFMPEG,
                       ffprobe=FFPROBE)
    except ValueError as e:
        print(f"FAIL {video}: {e}\nRender it again, then run this check again.")
        sys.exit(1)
    command = recheck = None
    if report.leaks:
        command = cover_command(video, report.covers, ffmpeg=FFMPEG)
        recheck = ["uv", "run", str(Path(__file__).resolve()), command[-1]]
        recheck += [part for name in a.patterns for part in ("--patterns", name)]
        recheck += ["--windows", ",".join(span(w) for w in merge([*windows, *report.covers]))]
    if a.json:
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        Path(a.json).write_text(json.dumps({**report.as_dict(), "cover_command": command,
                                            "recheck_command": recheck}, indent=1), encoding="utf-8")
    print(f"{video.name}: {report.frames_decoded} of {report.frames} frames decoded, {report.frames_read} read, "
          f"{len(report.leaks)} leak(s)")
    for leak in report.leaks:
        x0, y0, x1, y1 = leak.box
        where = f", inside the declared cover {span(leak.inside_cover)}" if leak.inside_cover else ""
        print(f"  LEAK {leak.first:.3f}-{leak.end:.3f} s ({leak.frames} frame(s){where}): {leak.pattern}: "
              f"{' | '.join(leak.texts)!r}\n       box x={x0} y={y0} w={x1 - x0} h={y1 - y0}; cover {span(leak.cover)}")
    if command:
        print("Cover in the edit (cut list or composition) with these windows: "
              + ",".join(span(c) for c in report.covers))
        print("Or paint them black into this file:\n  " + shown(command) + "\nThen re-check:\n  " + shown(recheck))
    if report.short:
        print(f"FAIL the file decodes {report.frames_decoded} of its {report.frames} frames. Render it again, then "
              "run this check again.")
    sys.exit(0 if report.ok else 1)


if __name__ == "__main__":
    main()
