#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Cut a finished master to another shape, framing each shot on its subject: same cuts, same audio.

Usage:
  reframe.py MASTER --size 1080x1920 -o short.mp4 [--faces faces.json] [--shots shots.json] [--cuts cuts.json]
                    [--json plan.json]
The window has the new shape at the source's full height (or width) and holds still through a shot. Its place per shot:
the shots.json override [{"at": seconds, "x": 0.3}] (x, or y for a taller crop, is the window's centre as a fraction),
else the middle of the face in faces.json (faces.py --json), else the middle of the frame. Cuts come from
scene_cuts.py --json, run here when --cuts is absent. A face that leaves the window is named with the range that keeps
it and nothing is encoded; exit 1.
Title cards designed for the wide frame are laid out again in the composition, moved by whole bars of the beat grid so
each title word still lands on its sung word.
"""
import argparse, json, os, statistics, subprocess, sys, tempfile

from ffpin import FFMPEG
from share import probe
from output_path import output_path

HERE = os.path.dirname(os.path.abspath(__file__))


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("master"); ap.add_argument("--size", required=True); ap.add_argument("-o", "--out", type=output_path, required=True)
    ap.add_argument("--faces"); ap.add_argument("--shots"); ap.add_argument("--cuts"); ap.add_argument("--json", type=output_path)
    a = ap.parse_args()
    out_w, out_h = (int(x) for x in a.size.lower().split("x"))
    info = probe(a.master)
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    width, height = video["width"], video["height"]
    duration = float(info["format"]["duration"])
    num, _, den = video["r_frame_rate"].partition("/")
    fps = float(num) / float(den or 1)
    wide = width / height > out_w / out_h  # crop the sides, else the top and bottom
    window = round((height * out_w / out_h if wide else width * out_h / out_w) / 2) * 2
    full, axis = (width, "x") if wide else (height, "y")
    lo, hi = (0, 2) if wide else (1, 3)
    if a.cuts:
        cuts = load(a.cuts)["cuts"]
    else:
        with tempfile.TemporaryDirectory() as tmp:
            found = os.path.join(tmp, "cuts.json")
            subprocess.run([sys.executable, os.path.join(HERE, "scene_cuts.py"), a.master, "--json", found], check=True,
                           capture_output=True)
            cuts = load(found)["cuts"]
    cuts = sorted(float(c["t"] if isinstance(c, dict) else c) for c in cuts)
    edges = [0.0, *[c for c in cuts if 0 < c < duration], duration]
    samples = load(a.faces)["samples"] if a.faces else []
    overrides = load(a.shots) if a.shots else []
    plan, problems = [], []
    for n, (start, end) in enumerate(zip(edges, edges[1:]), 1):
        boxes = [s["faces"][0] for s in samples if start <= s["t"] < end and s["faces"]]
        face = [statistics.median(b[i] for b in boxes) * full for i in (lo, hi)] if boxes else None
        chosen = next((o[axis] for o in overrides if start <= o["at"] < end and axis in o), None)
        centre = chosen * full if chosen is not None else sum(face) / 2 if face else full / 2
        offset = int(round(min(max(centre - window / 2, 0), full - window) / 2) * 2)
        plan.append({"shot": n, "start": round(start, 3), "end": round(end, 3), axis: offset,
                     "framed_on": "override" if chosen is not None else "face" if face else "middle"})
        if face and (face[0] < offset - 1 or face[1] > offset + window + 1):
            span = f"face spans {face[0] / full:.2f}-{face[1] / full:.2f}, window {offset / full:.2f}-{(offset + window) / full:.2f}"
            if face[1] - face[0] > window:
                problems.append(f"shot {n} ({start:.2f}-{end:.2f} s): {span}; the face is wider than the window, so this "
                                "shot needs a wider output shape or its own layout")
            else:
                low, high = (face[1] - window / 2) / full, (face[0] + window / 2) / full
                problems.append(f"shot {n} ({start:.2f}-{end:.2f} s): {span}; set {axis} between {max(low, 0):.2f} and "
                                f"{min(high, 1):.2f} for this shot in shots.json")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(plan, f, indent=1)
    for p in plan:
        print(f"shot {p['shot']:3} {p['start']:8.2f}-{p['end']:8.2f} s  {axis}={p[axis]:5}  {p['framed_on']}")
    for p in problems:
        print("FAIL", p)
    if problems:
        return 1
    half = 0.5 / fps  # a cut's time is its first frame: switch half a frame early so that frame is already framed
    terms = []
    for i, p in enumerate(plan):
        gate = ([f"gte(t,{p['start'] - half:.4f})"] if i else []) + (
            [f"lt(t,{p['end'] - half:.4f})"] if i < len(plan) - 1 else [])
        terms.append("*".join([str(p[axis]), *gate]))
    moving = "+".join(terms)
    crop = f"crop={window}:{height}:x='{moving}':y=0" if wide else f"crop={width}:{window}:x=0:y='{moving}'"
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-i", a.master, "-vf",
                    f"{crop},scale={out_w}:{out_h}:flags=lanczos,setsar=1", "-c:v", "libx264", "-crf", "17", "-preset",
                    "medium", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", a.out], check=True)
    print(a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
