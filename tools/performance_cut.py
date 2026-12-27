#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy"]
# ///
"""Put an artist's performance takes into a cut planned on the song's hits, in sync, and check the render.

The cuts come from `beat_grid.py cuts` (one JSON per section). Each take's place in the song is footage/align/TAKE.json from
`av_align.py TAKE SONG --json`, where take time = song time * rate + offset; fill makes the ones that are not there yet.

Usage:
  performance_cut.py fill --cuts cut/hook1.json cut/verse1.json --takes footage/proxy/*.mp4 --song song.wav --out cut/cutlist.json
                     [--align footage/align] [--fps 24] [--setups setups.json] [--cutaways a.mp4 b.mp4]
      Fills every shot with the sharpest, steadiest, best-lit take that covers it, playing the moment of the performance that
      belongs to that moment of the song. The setup changes at every cut; when one has to follow itself the frame is 15%
      closer. Writes each shot's exposure, so dark and bright takes meet before the look goes on. setups.json is
      {"take": "setup"}; without it every take is its own. The first shot starts at frame 0, before the first section too.
      Exits 1 while a shot has no picture, with the length of clip to film or pass as --cutaways.
  performance_cut.py verify RENDER cut/cutlist.json [--shots 40] [--luma-spread 15]
      Compares the render's frames with the takes: lip-sync within one frame at the start and middle of each shot, a picture on
      screen at frame 0, the frame rate, and each shot's brightness against the film's median, with the exposure to set.
      Exits 1 with each fault.

The exposure rule is clip(log2(103 / luma) * 1.4, -0.6, 1.1): on one shoot a print-style look took a take with raw luma 60 down to
25 and one with 113 only to 110, and this brought every sampled shot to 45-100.
"""
import argparse, json, subprocess, sys
from pathlib import Path

import numpy as np

from ffpin import FFMPEG, FFPROBE
from output_path import output_path


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=1), encoding="utf-8")


def shots_from(cut_files, fps):
    """(start frame, end frame, section, hit) for the whole song, from 0, with one shot across any stretch no section covers."""
    sections = sorted((load(f)["window"][0], Path(f).stem, load(f)) for f in cut_files)
    frame = lambda t: int(np.floor(t * fps + 1e-6))  # the frame on screen when the hit sounds
    out, at = [], 0
    for start, name, data in sections:
        if frame(start) > at:
            out.append((at, frame(start), "open" if at == 0 else "between", ""))
        marks = [(max(at, frame(start)), "")] + [(frame(c["t"]), "+".join(c["on"]) if isinstance(c.get("on"), list) else str(c.get("on", ""))) for c in data["cuts"]]
        ends = [f for f, _ in marks[1:]] + [frame(data["window"][1])]
        out += [(f, e, name, on) for (f, on), e in zip(marks, ends) if e > f]
        at = out[-1][1]
    return out


# ---------------------------------------------------------------- takes
def gray(args, w=64, h=36, vf=""):
    raw = subprocess.run([FFMPEG, "-nostdin", "-v", "error", *args, "-an", "-vf", f"{vf}scale={w}:{h}:flags=area,format=gray", "-f", "rawvideo", "-"],
                         capture_output=True).stdout
    n = w * h
    return np.frombuffer(raw[:len(raw) // n * n], np.uint8).reshape(-1, h, w).astype(np.float32)


def quality(path, rate=6):
    f = gray(["-i", str(path)], 128, 72, f"fps={rate},")
    edge = -4 * f[:, 1:-1, 1:-1] + f[:, :-2, 1:-1] + f[:, 2:, 1:-1] + f[:, 1:-1, :-2] + f[:, 1:-1, 2:]
    move = np.concatenate([[0], np.abs(np.diff(f, axis=0)).mean(axis=(1, 2))]) if len(f) else np.zeros(0)
    return {"rate": rate, "sharp": [round(float(x), 2) for x in edge.reshape(len(f), -1).var(axis=1)],
            "motion": [round(float(x), 2) for x in move], "luma": [round(float(np.median(x)), 1) for x in f]}


def score(q, a, b):
    z = lambda k: (np.array(q[k]) - np.mean(q[k])) / (np.std(q[k]) + 1e-6)
    i, j = int(a * q["rate"]), max(int(a * q["rate"]) + 1, int(np.ceil(b * q["rate"])))
    good, luma = (z("sharp") - z("motion"))[i:j], np.array(q["luma"])[i:j]
    if not len(good):
        return None
    # a shot is as good as its worst moment; near-black frames lose
    return float(0.5 * good.mean() + 0.5 * np.percentile(good, 15) - np.clip((60 - luma) / 30, 0, None).mean()), float(np.median(luma))


def exposure(luma):
    return round(float(np.clip(np.log2(103 / max(luma, 1.0)) * 1.4, -0.6, 1.1)), 2)


def duration(path):
    d = json.loads(subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
                                  capture_output=True, text=True, encoding="utf-8").stdout)
    return float(d["format"]["duration"])


def fill(a):
    setups, faults, takes = load(a.setups) if a.setups else {}, [], {}
    for file in a.takes:
        name, place = Path(file).stem, Path(a.align) / f"{Path(file).stem}.json"
        if not place.exists():
            place.parent.mkdir(parents=True, exist_ok=True)
            r = subprocess.run(["uv", "run", "-q", str(Path(__file__).with_name("av_align.py")), file, a.song, "--json", str(place)],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
            said = (r.stdout + r.stderr).strip().splitlines()
            print(f"{name}: {said[-1] if said else 'no answer from av_align.py'}")
        if not place.exists():
            faults.append(f"{name}: its sound does not place it on the song. Find one word in the picture and write "
                          f'{place.as_posix()}: {{"kind": "one offset", "offset": <take time minus song time>, "rate": 1.0}}')
            continue
        g = load(place)
        if g["kind"] == "uneven":  # the playback was stopped and started again inside this take
            faults.append(f"{name}: the playback restarts inside the take. Split the file at the jump av_align.py names and pass both parts")
            continue
        takes[name] = {"file": file, "offset": g["offset"], "rate": g["rate"], "seconds": duration(file)}
    cache = Path(a.out).parent / "quality.json"
    q = load(cache) if cache.exists() else {}
    for f in [t["file"] for t in takes.values()] + a.cutaways:
        if f not in q:
            q[f] = quality(f)
    save(cache, q)
    shots, used, last, turn = shots_from(a.cuts, a.fps), {}, None, 0
    names, rows = {setups.get(t, t) for t in takes}, []
    for n, (f0, f1, section, on) in enumerate(shots, 1):
        start, end = f0 / a.fps, f1 / a.fps
        row = {"n": n, "section": section, "start_frame": f0, "end_frame": f1, "start": round(start, 4), "end": round(end, 4), "on": on}
        fits = []
        for name, t in takes.items():
            m0, m1 = start * t["rate"] + t["offset"], end * t["rate"] + t["offset"]
            if m0 < 0 or m1 > t["seconds"] + 0.02 or (got := score(q[t["file"]], m0, m1)) is None:
                continue
            setup = setups.get(name, name)
            fits.append((setup != last, got[0] - 0.35 * used.get(setup, 0) / n * len(names), name, setup, m0, got[1]))
        if fits:
            fresh, _, name, setup, m0, luma = max(fits)
            row |= {"take": name, "file": takes[name]["file"], "synced": True, "punch": 1.0 if fresh else 1.15}
        else:
            room = {c: len(q[c]["luma"]) / q[c]["rate"] - (end - start) - 0.1 for c in a.cutaways}
            long = [c for c in a.cutaways if room[c] >= 0]
            setup = None
            if long:
                c = long[turn % len(long)]
                m0 = turn * 1.7 % max(0.05, room[c])
                turn, setup, luma = turn + 1, Path(c).stem, score(q[c], m0, m0 + end - start)[1]
                row |= {"take": setup, "file": c, "synced": False, "punch": 1.0}
            else:
                faults.append(f"shot {n} ({start:.2f}-{end:.2f} s, {section}) has no picture: pass a clip of {end - start + 0.2:.1f} s or longer as --cutaways")
        if setup:
            row |= {"setup": setup, "media_start": round(m0, 4), "luma": round(luma, 1), "exposure": exposure(luma)}
            used[setup] = used.get(setup, 0) + 1
        last = setup
        rows.append(row)
    save(a.out, {"fps": a.fps, "frames": rows[-1]["end_frame"], "shots": rows})
    for s in dict.fromkeys(r["section"] for r in rows):
        mine = [r for r in rows if r["section"] == s]
        seen = {r["setup"] for r in mine if "setup" in r}
        print(f"{s}: {mine[0]['start']:.2f}-{mine[-1]['end']:.2f} s, {len(mine)} shots from {len(seen)} setups"
              + (" (film a second setup for this part on the next shoot)" if len(seen) < 2 and len(mine) > 1 else ""))
    finish(faults, f"{len(rows)} shots -> {a.out}")


# ---------------------------------------------------------------- verify
def level(f):
    f = f[..., 5:-5, 9:-9]  # inside a letterbox and away from the edges a closer frame trims
    f = f - f.mean(axis=(-2, -1), keepdims=True)
    return f / (f.std(axis=(-2, -1), keepdims=True) + 1e-6)


def verify(a):
    cut, fps = load(a.cutlist), load(a.cutlist)["fps"]
    faults, lumas = [], {}
    v = json.loads(subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=avg_frame_rate", "-of", "json", a.render],
                                  capture_output=True, text=True, encoding="utf-8").stdout)["streams"][0]["avg_frame_rate"].split("/")
    if abs(float(v[0]) / float(v[1]) - fps) > 0.01:
        faults.append(f"the render is {float(v[0]) / float(v[1]):.3f} fps; render at {fps}")
    still = lambda frame: gray(["-ss", f"{max(0, frame - 0.5) / fps:.4f}", "-i", a.render, "-frames:v", "1"])
    first = still(0)
    if not len(first) or first[0].std() < 3:
        faults.append("frame 0 is blank: start the first shot, or a title over it, at 0.0 s")
    shots = [s for s in cut["shots"] if s.get("take")]
    pick = [shots[i] for i in sorted({round(i) for i in np.linspace(0, len(shots) - 1, min(a.shots, len(shots)))})]
    for s in pick:
        middle, worst = (s["start_frame"] + s["end_frame"]) // 2, 0
        for frame in (s["start_frame"], middle):
            got = still(frame)
            if not len(got):
                faults.append(f"shot {s['n']}: the render ends before frame {frame}")
                break
            media = s["media_start"] + (frame - s["start_frame"]) / fps
            begin = max(0.0, media - 0.5)
            r = (level(gray(["-ss", f"{begin:.4f}", "-t", "1.0", "-i", s["file"]], vf=f"fps={fps},")) * level(got)[0]).mean(axis=(1, 2))
            want = min(len(r) - 1, round((media - begin) * fps))
            off = 0 if r.max() - r[want] < 0.003 else int(np.argmax(r)) - want
            worst = max(worst, off, key=abs)
            if frame == middle:
                lumas[s["n"]] = float(np.median(got[0][5:-5, 9:-9]))
        if abs(worst) > 1:
            faults.append(f"shot {s['n']} at {s['start']:.2f} s shows {s['take']} {worst:+d} frames from sync: set its media start to {s['media_start']}")
    if lumas:
        mid = float(np.median(list(lumas.values())))
        for s in pick:
            y = lumas.get(s["n"], mid)
            if abs(y - mid) > a.luma_spread:
                faults.append(f"shot {s['n']} at {s['start']:.2f} s has luma {y:.0f}, the film's median is {mid:.0f}: set its exposure to "
                              f"{s['exposure'] + 2.2 * np.log2(mid / max(y, 1)):+.2f}")
    finish(faults, f"{len(pick)} shots checked: in sync within one frame, brightness within {a.luma_spread:g} of the median, picture at frame 0")


def finish(faults, ok):
    for f in faults:
        print("FIX", f)
    print(f"{len(faults)} to fix" if faults else f"PASS: {ok}")
    sys.exit(1 if faults else 0)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f, v = sub.add_parser("fill"), sub.add_parser("verify")
    f.add_argument("--cuts", nargs="+", required=True); f.add_argument("--takes", nargs="+", required=True); f.add_argument("--song", required=True)
    f.add_argument("--align", default="footage/align"); f.add_argument("--out", type=output_path, required=True)
    f.add_argument("--fps", type=float, default=24); f.add_argument("--setups"); f.add_argument("--cutaways", nargs="+", default=[])
    v.add_argument("render"); v.add_argument("cutlist"); v.add_argument("--shots", type=int, default=40); v.add_argument("--luma-spread", type=float, default=15)
    a = ap.parse_args()
    {"fill": fill, "verify": verify}[a.cmd](a)


if __name__ == "__main__":
    main()
