#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""A generated video clip is a request the creator fills, and the cut renders with a placeholder until it arrives.

Usage:
  clip_request.py mode [--project DIR]
      Prints the video_generation setting: "request" (the default) or "api". DIR/editbay.json wins over
      ~/.config/editbay/config.json (EDITBAY_CONFIG names another file).
  clip_request.py add assets/video-requests.json --id ID --beat TEXT --seconds S --shows TEXT --prompt TEXT
                      [--aspect 16:9] [--size 1920x1080] [--fps 60]
      Records the request (the same id is replaced), writes the placeholder clip beside the list at exactly the
      beat's length and size, and rewrites video-requests.md: the page to hand the creator, one paste-ready
      prompt per clip. The cut places the file named in the entry.
  clip_request.py deliver assets/video-requests.json --id ID FILE
      Conforms the creator's clip to the request's size, rate and length and puts it where the placeholder was, so
      the cut needs no edit.
  clip_request.py check assets/video-requests.json
      Every request has its file, at the requested size and length. Exit 1 names what is wrong and the command.
Exit 0: done. Exit 1: a fault. Exit 2: bad input.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import editbay_config
from ffpin import FFMPEG, FFPROBE

MODES = ("request", "api")


def die(message):
    print(message, file=sys.stderr)
    sys.exit(2)


def mode(project):
    value = editbay_config.load(None, project or ".")[0].get("video_generation", "request")
    if value not in MODES:
        die(f"video_generation is {value!r}; set it to one of: {', '.join(MODES)}")
    return value


def load(path):
    path = Path(path)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"requests": []}


def conform(source, entry, out):
    w, h = entry["size"]
    cmd = [FFMPEG, "-nostdin", "-v", "error", "-y", *source, "-vf",
           f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps={entry['fps']:g},"
           f"tpad=stop_mode=clone:stop_duration={entry['seconds']:g},format=yuv420p",
           "-frames:v", str(round(entry["seconds"] * entry["fps"])), "-an", "-c:v", "libx264", "-crf", "16", "-g", "1",
           str(out)]
    if subprocess.run(cmd).returncode:
        die(f"ffmpeg failed writing {out}")


def page(data):
    lines = ["# Video clips to generate", ""]
    for e in data["requests"]:
        w, h = e["size"]
        lines += [f"## {e['id']}: {e['shows']}", "",
                  f"{e['seconds']:g} seconds, {e['aspect']}, {w}x{h}. Plays at: {e['beat']}.", "",
                  "```text", e["prompt"], "```", ""]
    return "\n".join(lines)


def add(a):
    path, data = Path(a.list), load(a.list)
    try:
        w, h = (int(v) for v in a.size.lower().split("x"))
        x, y = (float(v) for v in a.aspect.split(":"))
    except ValueError:
        die("--size is WIDTHxHEIGHT and --aspect is X:Y")
    if abs(w / h - x / y) > 0.02:
        die(f"--size {a.size} is not {a.aspect}: give both for the frame the cut uses")
    if a.seconds <= 0 or not a.prompt.strip():
        die("--seconds must be above 0 and --prompt must hold the text to paste")
    entry = {"id": a.id, "beat": a.beat, "seconds": a.seconds, "aspect": a.aspect, "size": [w, h], "fps": a.fps,
             "shows": a.shows, "prompt": a.prompt, "file": f"video-requests/{a.id}.mp4", "delivered": False}
    out = path.parent / entry["file"]
    out.parent.mkdir(parents=True, exist_ok=True)
    conform(["-f", "lavfi", "-i", f"color=c=0x3a3f4b:s={w}x{h}:r={a.fps:g},drawbox=x=iw/20:y=ih/20:w=iw*9/10:"
             "h=ih*9/10:color=0xf2c14e:t=8"], entry, out)
    data["requests"] = [e for e in data["requests"] if e["id"] != a.id] + [entry]
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
    path.with_suffix(".md").write_text(page(data), encoding="utf-8", newline="\n")
    print(f"{a.id}: placeholder {out}; prompt in {path.with_suffix('.md')}")


def deliver(a):
    path, data = Path(a.list), load(a.list)
    entry = next((e for e in data["requests"] if e["id"] == a.id), None)
    if not entry:
        die(f"no request {a.id!r} in {path}")
    if not Path(a.file).is_file():
        die(f"no such file: {a.file}")
    conform(["-i", a.file], entry, path.parent / entry["file"])
    entry["delivered"] = True
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
    print(f"{a.id}: the creator's clip is at {path.parent / entry['file']}")


def check(a):
    path, data = Path(a.list), load(a.list)
    faults = []
    for e in data["requests"]:
        f = path.parent / e["file"]
        r = subprocess.run([FFPROBE, "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height,nb_read_frames", "-of", "csv=p=0", str(f)], capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        want = f"{e['size'][0]},{e['size'][1]},{round(e['seconds'] * e['fps'])}"
        if r.stdout.strip() != want:
            faults.append(f"{e['id']}: {f} is {r.stdout.strip() or 'missing'}, the beat needs {want} (width, height, "
                          f"frames). Write it again with clip_request.py add, or deliver.")
    for fault in faults:
        print("FAIL", fault)
    waiting = sum(not e["delivered"] for e in data["requests"])
    if not faults:
        print(f"ok: {len(data['requests'])} clip(s) ready to render, {waiting} still a placeholder")
    sys.exit(1 if faults else 0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("mode"); m.add_argument("--project")
    d = sub.add_parser("add"); d.add_argument("list")
    for name in ("--id", "--beat", "--shows", "--prompt"):
        d.add_argument(name, required=True)
    d.add_argument("--seconds", type=float, required=True); d.add_argument("--aspect", default="16:9")
    d.add_argument("--size", default="1920x1080"); d.add_argument("--fps", type=float, default=60)
    g = sub.add_parser("deliver"); g.add_argument("list"); g.add_argument("--id", required=True); g.add_argument("file")
    c = sub.add_parser("check"); c.add_argument("list")
    a = ap.parse_args()
    if a.cmd == "mode":
        print(mode(a.project))
    else:
        {"add": add, "deliver": deliver, "check": check}[a.cmd](a)


if __name__ == "__main__":
    main()
