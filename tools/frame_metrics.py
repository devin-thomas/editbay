#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "uppercut-video-checks>=1.1.2"]
# ///
"""Per-frame curves for a video, and the picture faults that only show between frames.

The numbers behind "it feels static", "the cut is jarring", "the middle sags". Works on a finished render, a raw
capture before it is cut in, or a reference video you want to study.

Usage:
  frame_metrics.py VIDEO [--json out.json] [--csv out.csv] [--fps 30] [--hold-thr 0.004] [--cut-thr 0.12]
                   [--grid 4] [--active-share 0.12]
  frame_metrics.py VIDEO --gate blank,cut-frame,spike,stutter,flash,seam,hot-pixels [--plan qa/plan.json]
  frame_metrics.py CAPTURE.mp4 --gate stutter          a raw take, before it goes in the edit

Without --gate it measures and exits 0. With --gate it exits 1 and prints one FAULT line per fault, with its time.

Per frame (decoded once, downscaled to 192 px wide, values 0-1):
  diff        mean |frame - previous frame|              (motion energy)
  brightness  mean luma
  edges       share of pixels with a strong gradient     (detail / busyness)
  active      share of grid cells that move: their own diff is over hold-thr, and so is the change of their quarter-second
              average. Film grain laid over a still picture changes every frame and averages out, so it stays "held".

Summary:
  cuts, cuts_per_min, shots (start, end, mean luma, motion energy, layout group)
  holds_global    runs where diff <= hold-thr (the whole frame is still)
  holds_regional  runs where active < active-share: a small moving cursor keeps holds_global short while most of the
                  picture is frozen; this catches that
  frozen_per_30s, longest_hold, first_frame, last_frame, motion_energy_by_second
  static_joins    share of cuts with a still picture on both sides (0.3 s): the "slideshow" number
  repeated_layouts  share of shots whose arrangement matches an earlier shot's: the "same scene template" number

Gates (what each fails on; the thresholds are proven both ways in tests/gates):
  blank       2 s or more with nothing on screen, measured outside the caption band on half-second averages, so moving
              grain or a caption line over an empty background still counts as blank
  cut-frame   the first frame after a cut has another colour than the second, over most of the picture, while the picture is
              the same one: a clip whose grade was not ready (one renderer shipped 138 of 143 cuts like this)
  spike       one frame that holds something neither neighbour has: a flash of white, a stray disc, a panel that is blank, a
              frame of another shot. Fast motion is told apart by what surrounds it in time and place, so a limb, a sword or
              a passing car is none of these. A flash that is meant goes in the plan
  stutter     a moving picture that changes under a third as often as the frame rate, at a steady step (a throttled
              capture), or a single repeated frame inside a move
  flash       a planned one-frame event ("flash", "insert", "punch") that is not in the file, or lands on another frame
  seam        a join planned as "seamless" whose step is not the step of the frames either side of it
  hot-pixels  isolated bright pixels that come and go between frames (path-traced and PBR renders)

--plan is a JSON list of facts about the edit, in seconds: [{"kind": "hold", "from": 12, "to": 15.5}, {"kind": "flash",
"at": 4.2}]. verify_report.py writes it from the beat sheet. Kinds used here: hold, black, fade, blank (blank gate);
flash, insert, punch (at a time: checked); flicker (a range of intended one-frame changes); stepped (a range animated
on purpose at a low rate); seamless (at a time: checked).
"""
from __future__ import annotations

import argparse
import csv
import json
import sys

import numpy as np
import uppercut_video_checks as vc

from ffpin import FFMPEG, FFPROBE
from output_path import output_path

GATES = ("blank", "cut-frame", "spike", "stutter", "flash", "seam", "hot-pixels")
HOT_MEDIAN = 5   # lone bright pixels a frame, median over a shot


def runs(mask, fps, min_len):
    out, start = [], None
    for i, m in enumerate(list(mask) + [False]):
        if m and start is None:
            start = i
        elif not m and start is not None:
            if (i - start) / fps >= min_len:
                out.append({"start": round(start / fps, 3), "end": round(i / fps, 3),
                            "dur": round((i - start) / fps, 3)})
            start = None
    return out


def hot_pixels(video, s, cuts):
    """Median and largest hot-pixel count per shot, on a pair of full-size frames every half second."""
    info = vc.probe(video, ffprobe=FFPROBE)
    every, edges, counts = max(2, round(info.fps / 2)), [0, *cuts, s.count], {}
    frames = vc.gray_frames(video, info.width, info.height, select=f"lt(mod(n,{every}),2)", ffmpeg=FFMPEG)
    for k, (a, b) in enumerate(zip(frames, frames)):
        shot = max(i for i, e in enumerate(edges) if e <= k * every)
        counts.setdefault(shot, []).append(vc.hot_pixels(a, b))
    return [vc.Fault(s.time(edges[i]), f"{s.time(edges[i]):.2f}-{s.time(edges[i + 1]):.2f}s boils with lone bright pixels: "
                                       f"{np.median(c):.0f} a frame, {max(c)} at most")
            for i, c in sorted(counts.items()) if i + 1 < len(edges) and np.median(c) >= HOT_MEDIAN]


def check(gate, video, s, cuts, plan):
    """The faults of one gate, with the plan's facts of the edit applied."""
    ranges = lambda *kinds: [(p["from"], p["to"]) for p in plan if p["kind"] in kinds and "from" in p]
    events = [p for p in plan if p["kind"] in ("flash", "insert", "punch") and "at" in p]
    times = [p["at"] for p in events]
    if gate == "blank":
        return vc.blank_stretches(s, planned=ranges("hold", "black", "fade", "blank"))
    if gate == "cut-frame":
        return vc.odd_first_frames(s, cuts, planned=ranges("flicker", "fade"), events=times)
    if gate == "spike":
        return vc.one_frame_spikes(s, cuts, planned=ranges("flicker"), events=times)
    if gate == "stutter":
        return vc.stutter(s, cuts, planned=ranges("stepped"))
    if gate == "flash":
        found = [vc.missing_event(s, p["at"], name=f"{p.get('id') or 'the planned'} {p['kind']}", frames=max(1, round(p.get("frames", 1))),
                                  returns=p["kind"] == "flash") for p in events]
    elif gate == "seam":
        found = [vc.broken_seam(s, p["at"]) for p in plan if p["kind"] == "seamless" and "at" in p]
    else:
        found = hot_pixels(video, s, cuts)
    return [f for f in found if f]


def shots(s, cuts):
    """Every shot with its mean luma, motion energy and layout group (shots with one number share an arrangement)."""
    out, edges, seen = [], [0, *cuts, s.count], []
    for a, b in zip(edges, edges[1:]):
        k = min(int((a + b) / 2 / s.fps / s.half), len(s.layouts) - 1)
        lay = s.layouts[k] if k >= 0 else np.zeros((8, 8))
        group = next((g for g, other in enumerate(seen) if np.abs(other - lay).mean() < 0.02 and vc.likeness(other, lay) > 0.92), None)
        if group is None:
            seen.append(lay)
            group = len(seen) - 1
        out.append({"start": s.time(a), "end": s.time(b), "luma": round(float(s.luma[a:b].mean()), 4),
                    "motion": round(float(s.difference[a + 1:b].mean()) if b - a > 1 else 0.0, 5), "layout": group})
    return out


def summarise(video, s, a, cuts):
    hg = runs(s.difference[1:] <= a.hold_thr, s.fps, a.min_hold)
    hr = runs(s.active[1:] < a.active_share, s.fps, a.min_hold)
    table, k = shots(s, cuts), max(2, round(0.3 * s.fps))
    still = lambda d: len(d) > 0 and float(np.max(d)) <= a.hold_thr
    joined = [still(s.difference[max(1, c - k):c]) and still(s.difference[c + 1:c + k]) for c in cuts]
    return {
        "video": video, "fps_analysed": s.fps, "duration": round(s.duration, 3), "frames": s.count,
        "cuts": [{"t": s.time(c), "diff": round(float(s.difference[c]), 5)} for c in cuts],
        "cuts_per_min": round(len(cuts) / s.duration * 60, 1), "shots": table,
        "holds_global": hg, "holds_regional": hr,
        "frozen_per_30s": round(sum(x["dur"] for x in hr) / s.duration * 30, 2),
        "longest_hold": max(hr, key=lambda x: x["dur"]) if hr else None,
        "static_joins": round(sum(joined) / len(joined), 2) if joined else 0.0,
        "repeated_layouts": round(1 - len({x["layout"] for x in table}) / len(table), 2),
        "first_frame": {"brightness": round(float(s.luma[0]), 4), "edges": round(float(s.edges[0]), 4)},
        "last_frame": {"brightness": round(float(s.luma[-1]), 4), "edges": round(float(s.edges[-1]), 4)},
        "motion_energy_by_second": [round(float(s.difference[int(i * s.fps):int((i + 1) * s.fps)].mean()), 5)
                                    for i in range(int(np.ceil(s.duration - 1e-6)))],
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--json", type=output_path)
    ap.add_argument("--csv", type=output_path)
    ap.add_argument("--fps", type=float, help="analysis rate (default: every frame of the file; the gates need that)")
    ap.add_argument("--hold-thr", type=float, default=0.004)
    ap.add_argument("--cut-thr", type=float, default=0.12)
    ap.add_argument("--grid", type=int, default=4)
    ap.add_argument("--active-share", type=float, default=0.12)
    ap.add_argument("--min-hold", type=float, default=0.25, help="shortest hold worth listing (s)")
    ap.add_argument("--gate", help=f"comma list of {', '.join(GATES)}: exit 1 on a fault")
    ap.add_argument("--plan", help="JSON list of planned holds, fades, flashes (see above)")
    a = ap.parse_args()
    wanted = [g.strip() for g in (a.gate or "").split(",") if g.strip()]
    if set(wanted) - set(GATES):
        ap.error(f"--gate takes {', '.join(GATES)}")
    plan = []
    if a.plan:
        with open(a.plan, encoding="utf-8") as fh:
            plan = json.load(fh)

    s = vc.FrameSeries.read(a.video, fps=a.fps, still=a.hold_thr, grid=a.grid, ffmpeg=FFMPEG, ffprobe=FFPROBE)
    cuts = s.cuts(a.cut_thr)
    summary = summarise(a.video, s, a, cuts)
    summary["faults"] = {g: [{"t": f.time, "text": f.text} for f in check(g, a.video, s, cuts, plan)] for g in wanted}
    if a.csv:
        with open(a.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["t", "diff", "brightness", "edges", "active"])
            w.writerows([round(i / s.fps, 4), *(round(float(c[i]), 5) for c in (s.difference, s.luma, s.edges, s.active))]
                        for i in range(s.count))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, indent=1)
    for g, faults in summary["faults"].items():
        for f in faults:
            print(f"FAULT {g:10} {f['text']}")
    lh = summary["longest_hold"]
    print(f"{s.duration:.2f}s  cuts {len(cuts)} ({summary['cuts_per_min']}/min)  "
          f"frozen {summary['frozen_per_30s']}s per 30s  "
          f"longest hold {lh['dur'] if lh else 0}s{' at ' + str(lh['start']) if lh else ''}  "
          f"first-frame edges {summary['first_frame']['edges']}")
    sys.exit(1 if any(summary["faults"].values()) else 0)


if __name__ == "__main__":
    main()
