#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "uppercut-video-checks>=1.1.2"]
# ///
"""Every-other-frame jitter: a picture that shakes back and forth by a fraction of a pixel at the frame rate.

Usage:
  jitter.py VIDEO [--limit 0.1] [--cuts cuts.json] [--every 5] [--json out.json]     every shot; exit 1 on jitter
  jitter.py VIDEO 12.0 13.5 [--moving] [--limit 0.1] [--json out.json]               one stretch, pair by pair

The shift between two frames is measured by phase correlation (Hann window, parabolic sub-pixel peak) at full size.

Every shot: a window of 25 frames in the middle of each shot (and every --every s of a long one), in a grid of 40 squares.
Jitter is the part of the shift that changes sign on every frame, after the smooth camera move is taken out, so a pan, a
handheld shot and footage shown at half the frame rate all measure near zero. A render that jitters moves the whole picture,
so a shot fails when a third of the picture takes the same step of --limit px or more. "share" is that part of the picture.
A dancer or a cape that alternates on its own is movement: with the most detailed square alone, 15 honest shots of two music
videos filmed inside games failed.

One stretch, on the most detailed square: prints each pair's shift, mean difference and high-frequency difference. Without --moving the stretch has a
static camera and any shift counts; with --moving the largest change between consecutive shifts counts.

Where the limit comes from: a CG master that kept one sub-frame of its motion blur per frame measured up to 0.977 px, and
its owner saw it at once; the corrected master measured 0.016 px.
"""
import argparse
import json
import sys

import numpy as np
import uppercut_video_checks as vc

from ffpin import FFMPEG, FFPROBE
from output_path import output_path

SPAN = 25   # frames per window


def read(video, info, t, count):
    return list(vc.gray_frames(video, info.width, info.height, start=t, count=count, ffmpeg=FFMPEG))


def windows(info, cuts, every):
    """(start, frames) of the windows to measure, in order."""
    edges, found, span, frame = [0.0, *sorted(cuts), info.duration], [], SPAN / info.fps, 1 / info.fps
    for a, b in zip(edges, edges[1:]):
        a, b = a + 2 * frame, b - 2 * frame
        if b - a < 9 * frame:
            continue
        count = max(1, int((b - a) // every))
        for k in range(count):
            mid = a + (b - a) * (k + 0.5) / count
            t = max(a, min(mid - span / 2, b - span))
            found.append((t, min(SPAN, int((b - t) * info.fps))))
    return found


def every_shot(video, limit, cuts, every):
    spans = windows(vc.probe(video, ffprobe=FFPROBE), cuts, every)
    return [{"t": round(t, 3), "px": round(s.pixels, 3), "share": round(s.share, 2), "ok": not s.visible(limit)}
            for (t, _), s in zip(spans, vc.shakes(video, spans, ffmpeg=FFMPEG, ffprobe=FFPROBE))]


def detail(x):
    return x[1:-1, 1:-1] * 4 - x[:-2, 1:-1] - x[2:, 1:-1] - x[1:-1, :-2] - x[1:-1, 2:]


def one_stretch(video, t0, t1, moving):
    info = vc.probe(video, ffprobe=FFPROBE)
    frames = read(video, info, t0, max(2, round((t1 - t0) * info.fps)))
    top, left, n = vc.detailed_square(frames[0])
    squares = [f[top:top + n, left:left + n].astype(np.float32) / 255 for f in frames]
    rows = []
    for i, (a, b) in enumerate(zip(squares, squares[1:])):
        dx, dy = vc.shift(a, b)
        rows.append({"t": round(t0 + i / info.fps, 4), "dx": round(dx, 3), "dy": round(dy, 3), "shift": round(float(np.hypot(dx, dy)), 3),
                     "mad": round(float(np.abs(b - a).mean()), 5), "hf": round(float(np.abs(detail(b) - detail(a)).mean()), 5)})
        if moving and i:
            rows[-1]["change"] = round(float(np.hypot(dx - rows[-2]["dx"], dy - rows[-2]["dy"])), 3)
    return rows, max((r.get("change", 0.0) if moving else r["shift"]) for r in rows)


def read_cuts(path):
    with open(path, encoding="utf-8") as fh:
        return [c["t"] if isinstance(c, dict) else c for c in json.load(fh)["cuts"]]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video"); ap.add_argument("t0", type=float, nargs="?"); ap.add_argument("t1", type=float, nargs="?")
    ap.add_argument("--limit", type=float, default=0.1); ap.add_argument("--moving", action="store_true")
    ap.add_argument("--cuts", help="JSON with a \"cuts\" list (scene_cuts.py, frame_metrics.py)")
    ap.add_argument("--every", type=float, default=5.0, help="one window per this many seconds of a long shot")
    ap.add_argument("--json", type=output_path)
    a = ap.parse_args()
    if a.t0 is not None and a.t1 is None:
        ap.error("give both ends of the stretch: VIDEO T0 T1")
    if a.t0 is not None:
        rows, worst = one_stretch(a.video, a.t0, a.t1, a.moving)
        for r in rows:
            print(json.dumps(r))
        bad = worst >= a.limit
        print(f"{'FAULT ' if bad else ''}{'largest change between shifts' if a.moving else 'largest shift'} {worst:.3f} px over "
              f"{a.t0:g}-{a.t1:g}s, limit {a.limit:g} px")
    else:
        cuts = read_cuts(a.cuts) if a.cuts else []
        rows = every_shot(a.video, a.limit, cuts, a.every)
        for r in rows:
            if not r["ok"]:
                print(f"FAULT jitter     {r['t']:.2f}s shakes {r['px']:.2f} px back and forth on every frame, "
                      f"over {r['share'] * 100:.0f}% of the picture")
        bad = any(not r["ok"] for r in rows)
        print(f"{len(rows)} windows, {sum(not r['ok'] for r in rows)} shake, limit {a.limit:g} px")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(rows, fh, indent=1)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
