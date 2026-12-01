#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy"]
# ///
"""Per-frame curves for a video: how much changed, how bright, how detailed, and where it holds still.

The numbers behind "it feels static", "the cut is jarring", "the middle sags". Works on a finished render
or on a reference video you want to study.

Usage:
  uv run frame_metrics.py VIDEO [--json out.json] [--csv out.csv] [--fps 30] [--hold-thr 0.004]
                               [--cut-thr 0.12] [--grid 4] [--active-share 0.12]

Per frame (downscaled to 192 px wide, grayscale, values 0-1):
  diff        mean |frame - previous frame|              (motion energy)
  brightness  mean luma
  edges       share of pixels with a strong gradient     (detail / busyness)
  active      share of grid cells whose own diff > hold-thr (how much of the frame is moving)

Summary:
  cuts            frames whose diff > cut-thr and > 4x the local median: hard cuts and flashes
  holds_global    runs where diff <= hold-thr (the whole frame is still)
  holds_regional  runs where active < active-share. A small moving cursor or a looping spinner keeps
                  holds_global short while most of the picture is frozen; this catches that.
  frozen_per_30s  seconds of regional hold per 30 s of video
  longest_hold    the single longest regional hold (quality bar: <= ~0.5 s outside intended end cards)
  first_frame     brightness and edge share of frame 0 (near-zero edges means a bare background, not a finished picture)
Exit 0 always: this measures, the critic judges.
"""
from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys

import numpy as np

W = 192


def probe(video):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height,r_frame_rate", "-of", "json", video],
        capture_output=True, text=True, check=True).stdout
    s = json.loads(out)["streams"][0]
    num, den = s["r_frame_rate"].split("/")
    return s["width"], s["height"], float(num) / float(den)


def frames(video, fps, w, h):
    cmd = ["ffmpeg", "-v", "error", "-i", video, "-vf", f"fps={fps},scale={w}:{h},format=gray",
           "-f", "rawvideo", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    size = w * h
    while True:
        buf = p.stdout.read(size)
        if len(buf) < size:
            break
        yield np.frombuffer(buf, np.uint8).reshape(h, w).astype(np.float32) / 255.0
    p.wait()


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


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--json")
    ap.add_argument("--csv")
    ap.add_argument("--fps", type=float, help="analysis rate (default: source fps, capped at 60)")
    ap.add_argument("--hold-thr", type=float, default=0.004)
    ap.add_argument("--cut-thr", type=float, default=0.12)
    ap.add_argument("--grid", type=int, default=4)
    ap.add_argument("--active-share", type=float, default=0.12)
    ap.add_argument("--min-hold", type=float, default=0.25, help="shortest hold worth listing (s)")
    a = ap.parse_args()

    sw, sh, sfps = probe(a.video)
    fps = a.fps or min(sfps, 60.0)
    h = max(2, int(round(W * sh / sw / 2)) * 2)
    g = a.grid
    rows = []
    prev = None
    for f in frames(a.video, fps, W, h):
        gy, gx = np.gradient(f)
        edges = float((np.hypot(gx, gy) > 0.08).mean())
        if prev is None:
            diff, active = 0.0, 1.0
        else:
            d = np.abs(f - prev)
            diff = float(d.mean())
            cells = [d[r * h // g:(r + 1) * h // g, c * W // g:(c + 1) * W // g].mean()
                     for r in range(g) for c in range(g)]
            active = float(np.mean(np.array(cells) > a.hold_thr))
        rows.append({"t": round(len(rows) / fps, 4), "diff": round(diff, 5),
                     "brightness": round(float(f.mean()), 4), "edges": round(edges, 4),
                     "active": round(active, 3)})
        prev = f
    if not rows:
        sys.exit("no frames decoded")

    diffs = np.array([r["diff"] for r in rows])
    cuts = []
    for i in range(1, len(rows)):
        local = np.median(diffs[max(1, i - 8):i + 9]) + 1e-4
        if diffs[i] > a.cut_thr and diffs[i] > 4 * local:
            cuts.append({"t": rows[i]["t"], "diff": rows[i]["diff"]})
    hg = runs([r["diff"] <= a.hold_thr for r in rows[1:]], fps, a.min_hold)
    hr = runs([r["active"] < a.active_share for r in rows[1:]], fps, a.min_hold)
    dur = len(rows) / fps
    frozen = sum(x["dur"] for x in hr)
    summary = {
        "video": a.video, "fps_analysed": fps, "duration": round(dur, 3), "frames": len(rows),
        "cuts": cuts, "cuts_per_min": round(len(cuts) / dur * 60, 1),
        "holds_global": hg, "holds_regional": hr,
        "frozen_per_30s": round(frozen / dur * 30, 2),
        "longest_hold": max(hr, key=lambda x: x["dur"]) if hr else None,
        "first_frame": {k: rows[0][k] for k in ("brightness", "edges")},
        "last_frame": {k: rows[-1][k] for k in ("brightness", "edges")},
        "motion_energy_by_second": [round(float(diffs[int(s * fps):int((s + 1) * fps)].mean()), 5)
                                    for s in range(int(np.ceil(dur)))],
    }
    if a.csv:
        with open(a.csv, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    if a.json:
        with open(a.json, "w") as fh:
            json.dump(summary, fh, indent=1)
    lh = summary["longest_hold"]
    print(f"{dur:.2f}s  cuts {len(cuts)} ({summary['cuts_per_min']}/min)  "
          f"frozen {summary['frozen_per_30s']}s per 30s  "
          f"longest hold {lh['dur'] if lh else 0}s{' at ' + str(lh['start']) if lh else ''}  "
          f"first-frame edges {rows[0]['edges']}")


if __name__ == "__main__":
    main()
