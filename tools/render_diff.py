#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "uppercut-video-checks>=1.0.0"]
# ///
"""Prove that a new render changed only what it was meant to change, and put the old frames back where it did not.

Usage:
  render_diff.py OLD.mp4 NEW.mp4 --changed 12.0:15.5[,40:41.2] [--json out.json]     exit 1 on a change anywhere else
  render_diff.py OLD.mp4 NEW.mp4 --changed 12.0:15.5 --restore OUT.mp4               OLD with NEW's frames in those ranges
  render_diff.py OLD.mp4 EXCERPT.mp4 --at 12.0 --restore OUT.mp4                     OLD with a short excerpt laid in at 12 s
  render_diff.py RENDER.mp4 --stills FOLDER                                          the file against preview stills named
                                                                                     ...at-4.8s.png
Leave --changed out to compare the two files whole.

What is compared:
  length   frame count and frame rate
  picture  every frame, as the difference per 1/64-width block of the full-size picture. A block over 12/255, or a frame over
           4/255, is a change; an encode of the same picture stays under both. Changes are named by shot with the shot's mean
           luma in both files, so a shot that came out dark reads "luma 0.42 -> 0.21".
  sound    the audio packets; when they are not identical, the decoded sound in 0.1 s steps (a residual over a quarter of
           the signal and over -50 dBFS is a change)

--restore cuts on exact frames, keeps OLD's codec, pixel format and colour tags, and takes the sound the same way (a plain
copy of OLD's when the sound did not change). It then compares OUT with OLD outside the ranges, so its exit code is the
proof. Approved effects that live only in the finished file survive, which a fresh render of the project would lose.

--stills catches an animation that shows in the preview and not in the render: the still and the frame at its time are
compared as 1/64-width blocks after matching their overall level; over 12% of the blocks apart is a fault.
"""
import argparse, glob, json, os, re, subprocess, sys

import numpy as np
import uppercut_video_checks as vc

from ffpin import FFMPEG, FFPROBE
from output_path import output_path

RATE = 24000   # for comparing decoded sound


def probe(path):
    out = subprocess.run([FFPROBE, "-v", "error", "-show_streams", "-show_format", "-of", "json", path],
                         capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    d = json.loads(out)
    v = next(s for s in d["streams"] if s["codec_type"] == "video")
    a = next((s for s in d["streams"] if s["codec_type"] == "audio"), None)
    num, den = v["r_frame_rate"].split("/")
    return {"w": v["width"], "h": v["height"], "fps": float(num) / float(den), "rate": v["r_frame_rate"], "v": v, "a": a,
            "duration": float(d["format"]["duration"])}


def spans(spec):
    out = []
    for part in (spec or "").split(","):
        if part.strip():
            a, b = part.split(":")
            out.append((float(a), float(b)))
    for (a, b), (c, _) in zip(sorted(out), sorted(out)[1:]):
        if c < b:
            sys.exit(f"render_diff: the ranges {a:g}:{b:g} and {c:g} overlap")
    return sorted(out)


def audio_hash(path):
    r = subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-i", path, "-map", "0:a:0", "-c", "copy", "-f", "md5", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout.strip()


def sound_changes(old, new):
    return vc.sound_changes(vc.samples(old, RATE, ffmpeg=FFMPEG), vc.samples(new, RATE, ffmpeg=FFMPEG), RATE)


def compare(old, new, ranges):
    """(faults, summary) of everything that differs outside the ranges."""
    p, q, faults = probe(old), probe(new), []
    if abs(p["fps"] - q["fps"]) > 0.001:
        faults.append(vc.Fault(0.0, f"the new file runs at {q['fps']:g} fps, the old one at {p['fps']:g}"))
    count = lambda x: int(x["v"].get("nb_frames") or round(x["duration"] * x["fps"]))
    if count(p) != count(q):
        faults.append(vc.Fault(round(min(count(p), count(q)) / p["fps"], 3), f"the new file has {count(q)} frames, the old one {count(p)}"))
    changes = list(vc.frame_changes(old, new, ffmpeg=FFMPEG, ffprobe=FFPROBE))
    faults += vc.changes_outside(changes, p["fps"], ranges)
    outside = [c for i, c in enumerate(changes) if not vc.within(i / p["fps"], i / p["fps"], ranges, 0.5 / p["fps"])]
    same_packets, heard = p["a"] and q["a"] and audio_hash(old) == audio_hash(new), []
    if bool(p["a"]) != bool(q["a"]):
        faults.append(vc.Fault(0.0, "only one of the two files has sound"))
    elif p["a"] and not same_packets:
        heard = sound_changes(old, new)
        faults += [vc.Fault(a, f"the sound differs at {a:.1f}-{b:.1f}s") for a, b in heard if not vc.within(a, b, ranges, 0.15)]
    return sorted(faults), {
        "frames": len(changes), "changed_frames": int(vc.changed_frames(changes).sum()),
        "changed_outside": int(vc.changed_frames(outside).sum()),
        "largest_outside": round(max((c.block for c in outside), default=0.0) * 255, 2),
        "sound": "identical packets" if same_packets else f"{len(heard)} stretches differ" if p["a"] else "none"}


def encoder(v):
    """ffmpeg options that write the same kind of file as stream v, visually lossless."""
    tags = [x for key, flag in (("color_primaries", "-color_primaries"), ("color_transfer", "-color_trc"), ("color_space", "-colorspace"),
                                ("color_range", "-color_range")) if v.get(key) not in (None, "unknown") for x in (flag, v[key])]
    codec = {"hevc": ["-c:v", "libx265", "-crf", "12", "-tag:v", "hvc1"], "prores": ["-c:v", "prores_ks", "-profile:v", {
        "Proxy": "0", "LT": "1", "Standard": "2", "HQ": "3", "4444": "4", "XQ": "5"}.get(v.get("profile"), "3")]}.get(
        v["codec_name"], ["-c:v", "libx264", "-crf", "12", "-preset", "slow"])
    return [*codec, "-pix_fmt", v.get("pix_fmt", "yuv420p"), *tags]


def restore(old, new, ranges, out, at=None):
    """OLD outside the ranges, NEW inside them, cut on exact frames."""
    p = probe(old)
    fps, total = p["fps"], int(p["v"].get("nb_frames") or round(p["duration"] * p["fps"]))
    shift = round((at or 0.0) * fps)
    edges, pieces, here = [(round(a * fps), min(total, round(b * fps))) for a, b in ranges], [], 0
    for a, b in edges:
        pieces += [(0, here, a), (1, a, b)]
        here = b
    pieces = [x for x in pieces + [(0, here, total)] if x[2] > x[1]]
    graph = []
    for k, (src, a, b) in enumerate(pieces):
        o = shift if src else 0
        size = f"scale={p['w']}:{p['h']}," if src else ""
        graph.append(f"[{src}:v]trim=start_frame={a - o}:end_frame={b - o},setpts=PTS-STARTPTS,{size}setsar=1,format={p['v'].get('pix_fmt', 'yuv420p')}[v{k}]")
    graph.append("".join(f"[v{k}]" for k in range(len(pieces))) + f"concat=n={len(pieces)}:v=1:a=0[v]")
    q, sound_args = probe(new), []
    if p["a"]:
        moved = q["a"] and audio_hash(old) != audio_hash(new)
        if moved and at is None and sound_changes(old, new):
            for k, (src, a, b) in enumerate(pieces):
                graph.append(f"[{src}:a]atrim={a / fps:.6f}:{b / fps:.6f},asetpts=PTS-STARTPTS[a{k}]")
            graph.append("".join(f"[a{k}]" for k in range(len(pieces))) + f"concat=n={len(pieces)}:v=0:a=1[a]")
            sound_args = ["-map", "[a]", "-c:a", p["a"]["codec_name"] if p["a"]["codec_name"].startswith("pcm") else "aac", "-b:a", "320k"]
        else:
            sound_args = ["-map", "0:a:0", "-c:a", "copy"]
    r = subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-i", old, "-i", new, "-filter_complex", ";".join(graph),
                        "-map", "[v]", *sound_args, "-r", p["rate"], *encoder(p["v"]), "-movflags", "+faststart", out],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        sys.exit(f"render_diff: ffmpeg could not write {out}: {r.stderr.strip()[-600:]}")


def stills(video, folder):
    p, faults, seen = probe(video), [], 0
    bw, bh = vc.grid_size(p["w"], p["h"])
    for path in sorted(glob.glob(os.path.join(folder, "*"))):
        m = re.search(r"at-(\d+(?:\.\d+)?)s\.(?:png|jpe?g|webp)$", path)
        if not m or float(m[1]) >= p["duration"]:
            continue
        t, pair = float(m[1]), []
        for args in (["-ss", f"{t:.4f}", "-i", video], ["-i", path]):
            raw = subprocess.run([FFMPEG, "-nostdin", "-v", "error", *args, "-frames:v", "1", "-vf",
                                  f"scale={bw}:{bh}:flags=area,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
            pair.append(np.frombuffer(raw, np.uint8).astype(np.float32) / 255)
        if len(pair[0]) != len(pair[1]) or not len(pair[0]):
            continue
        seen += 1
        share = vc.picture_gap(*pair)
        if share > 0.12:
            faults.append(vc.Fault(t, f"the frame at {t:.2f}s is not the preview's: {share * 100:.0f}% of the picture differs "
                                      f"({os.path.basename(path)})"))
    if not seen:
        faults.append(vc.Fault(0.0, f"no still in {folder} is named with its time (...at-4.8s.png)"))
    return faults, {"stills": seen}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("old"); ap.add_argument("new", nargs="?"); ap.add_argument("--changed", default="", help="start:end ranges in seconds")
    ap.add_argument("--at", type=float, help="NEW is an excerpt that starts here, in seconds")
    ap.add_argument("--restore", type=output_path, metavar="OUT"); ap.add_argument("--stills", metavar="FOLDER"); ap.add_argument("--json", type=output_path)
    a = ap.parse_args()
    ranges = spans(a.changed)
    if a.stills:
        faults, summary = stills(a.old, a.stills)
    elif not a.new:
        ap.error("give the new file, or --stills")
    else:
        if a.at is not None:
            ranges = [(a.at, a.at + probe(a.new)["duration"])]
            if not a.restore:
                ap.error("--at lays an excerpt in: add --restore OUT")
        if a.restore:
            if not ranges:
                ap.error("--restore needs --changed (or --at): the ranges to take from the new file")
            restore(a.old, a.new, ranges, a.restore, a.at)
            print(f"wrote {a.restore}")
        faults, summary = compare(a.old, a.restore or a.new, ranges)
    for f in faults:
        print(f"FAULT unchanged  {f.time:.2f}s {f.text}")
    print(", ".join(f"{k.replace('_', ' ')} {v}" for k, v in summary.items()))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"changed": ranges, **summary, "faults": [{"t": f.time, "text": f.text} for f in faults]}, fh, indent=1)
    sys.exit(1 if faults else 0)


if __name__ == "__main__":
    main()
