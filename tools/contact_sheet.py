#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["uppercut-contact-sheet>=1.1.0", "uppercut-video-checks>=1.1.2", "uppercut-av-align>=1.0.0", "numpy"]
# ///
"""Labelled contact sheets and cut strips: the cheapest way for an agent (or a person) to *look* at a video.

One sheet beats N single-frame views: attaching an image re-prices the whole context, so batch checks.

Modes (pick one):
  --at T,T,...       these moments (seconds or mm:ss / hh:mm:ss): contact_sheet.py VIDEO --at 1.2,3.4
  --around T,T,...   a strip per moment: frames at -2f, -1f, 0, +1f, +2f (cut / transition checks)
  --every S          one frame every S seconds (overview; 2 s for a 30 s piece, 5-10 s for long talks)
  --count N          N frames evenly spaced
  --cuts FILE.json   --around every cut in a scene_cuts.py JSON
  --joins            every join of a rendered cut (its times come from the <name>.render.json beside it), with sound
--audio with --around, --cuts or --joins draws picture, sound and words on one time axis, 1.5 s each side: ten frames
(the two in the middle are the last before the cut and the first after it), the level in dB (green where a voice sounds,
gray where none does), and the words of --words FILE.json at their times. A clipped word, a click and a jump all show in
the same picture. --joins takes words.cut.json from the cut's folder by itself.
VIDEO may be a folder of frames (snapshots named with their time, "...at-1.5s.png", or in name order): one sheet of them.

Usage:
  contact_sheet.py cut/cut.mp4 --joins
  contact_sheet.py VIDEO --every 5 --out sheets/overview
The grids and strips are drawn by the uppercut-contact-sheet package.
Writes OUT_01.jpg, OUT_02.jpg, ... (rows x cols per sheet) and prints the paths. OUT defaults to <video>.sheet.
"""
import argparse, base64, json, os, re, sys

from PIL import Image
import uppercut_video_checks as vc

from ffpin import FFMPEG, FFPROBE   # also puts the pinned ffmpeg first on PATH, where the sheet package looks for it
from output_path import output_path
from uppercut_contact_sheet import (Tile, Word, frame_times, format_time as label, parse_time, probe_duration, probe_fps,
                                    save_image, save_paged, stack, tiles_from_paths, video_strip)

LOOK = dict(fit="contain", bg="#141414", fg="#ffe600", pad=4)


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def read_words(path):
    """Timed words from a word array or a transcript with segments."""
    d = read_json(path)
    if isinstance(d, list):
        return [Word(w["start"], w["end"], w["text"]) for w in d]
    return [Word(w[0], w[1], w[2].strip()) for s in d["segments"] for w in s.get("words") or []]


def tiles_at(video, moments, width, prints=None):
    """moments: [(second, caption)]. A moment past the end shows the last frame. prints: a JSON file that gets each picture as
    24 x 24 cells of colour, by which shot_text.py knows a shot again in another render."""
    pictures = [Image.fromarray(p) for p in vc.pictures_at(video, [t for t, _ in moments], width, ffmpeg=FFMPEG, ffprobe=FFPROBE)]
    if prints:
        with open(prints, "w", encoding="utf-8") as f:
            json.dump([base64.b64encode(p.convert("RGB").resize((24, 24), Image.Resampling.BOX).tobytes()).decode() for p in pictures], f)
    return [Tile(p, cap) for p, (_, cap) in zip(pictures, moments)]


def grid(tiles, a, cols, title):
    first = next(t.image for t in tiles if t.image)
    cell = (a.width, round(a.width * first.height / first.width))
    return [str(p) for p in save_paged(tiles, a.out, cols * a.rows, title=title, cols=cols, cell=cell, **LOOK)]


def from_folder(a):
    """A folder of snapshots, by the time in their names ("...at-1.5s.png"), else by name."""
    time_of = lambda f: re.search(r"at-([\d.]+?)s?\.\w+$", f)
    files = [f for f in os.listdir(a.video) if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))]
    if not files:
        raise SystemExit(f"contact_sheet: no pictures in {a.video}")
    files.sort(key=lambda f: (0, float(time_of(f).group(1)), f) if time_of(f) else (1, 0.0, f))
    names = [label(float(time_of(f).group(1))) if time_of(f) else os.path.splitext(f)[0] for f in files]
    return grid(tiles_from_paths([os.path.join(a.video, f) for f in files], names), a, a.cols, os.path.basename(os.path.normpath(a.video)))


def strips(a, centers, per=4):
    """Picture, level and words around each cut, four to a sheet."""
    from speech import HOP, Speech
    sp = Speech.load(a.video)
    words = read_words(a.words) if a.words else []
    voiced = lambda t: bool(0 <= int(t / HOP) < len(sp.speech) and sp.speech[int(t / HOP)])
    out = []
    for s in range(0, len(centers), per):
        out.append(f"{a.out}_{s // per + 1:02d}.jpg")
        save_image(stack([video_strip(a.video, t, words, voiced=voiced) for t in centers[s:s + per]]), out[-1])
    return out


def from_video(a):
    if a.joins:
        stem = os.path.splitext(a.video)[0]
        a.around = ",".join(str(j["t"]) for j in read_json(stem + ".render.json")["joins"])
        beside = os.path.join(os.path.dirname(stem), "words.cut.json")
        a.audio, a.words = True, a.words or (beside if os.path.exists(beside) else None)
        if not a.around:
            return ["no joins: one take, uncut"]
    last, fps, name = probe_duration(a.video), probe_fps(a.video), os.path.basename(a.video)
    if a.every or a.count:
        times = frame_times(last, every=a.every, count=a.count, start=a.start, end=a.end)
        return grid(tiles_at(a.video, [(t, label(t)) for t in times], a.width), a, a.cols, name)
    if a.at:
        moments = [(t, label(t)) for t in map(parse_time, filter(str.strip, a.at.split(",")))]
        return grid(tiles_at(a.video, moments, a.width, a.prints), a, a.cols, name)
    if a.cuts:
        centers = [c["t"] if isinstance(c, dict) else c for c in read_json(a.cuts)["cuts"]]
    else:
        centers = [parse_time(x) for x in a.around.split(",") if x.strip()]
    if not centers:
        return ["no cuts"]
    if a.audio:
        return strips(a, centers)
    # Five frames around each cut, one cut to a row. A seek lands on the first frame at or after its time: ask just before.
    moments = [(t + (k - 0.1) / fps, f"{label(t)} {k:+d}f") for t in centers for k in (-2, -1, 0, 1, 2)]
    return grid(tiles_at(a.video, moments, a.width), a, 5, name)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video"); ap.add_argument("--out", type=output_path)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--every", type=float); g.add_argument("--count", type=int)
    g.add_argument("--at"); g.add_argument("--around"); g.add_argument("--cuts")
    g.add_argument("--joins", action="store_true", help="every join of a rendered cut, with sound and words")
    ap.add_argument("--audio", action="store_true", help="draw level and words under the frames of each cut")
    ap.add_argument("--words", help="word array or transcript on this video's clock")
    ap.add_argument("--cols", type=int, default=4); ap.add_argument("--rows", type=int, default=4)
    ap.add_argument("--width", type=int, default=480, help="tile width in px")
    ap.add_argument("--prints", type=output_path, help="with --at: also write each picture as 24 x 24 cells, base64 in a JSON list")
    ap.add_argument("--start", type=float, default=0); ap.add_argument("--end", type=float)
    a = ap.parse_args()

    folder = os.path.isdir(a.video)
    if not folder and not (a.every or a.count or a.at or a.around or a.cuts or a.joins):
        ap.error("pick a mode: --at, --around, --every, --count, --cuts or --joins")
    a.out = a.out or os.path.splitext(a.video.rstrip("/\\"))[0] + ".sheet"
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    print("\n".join(from_folder(a) if folder else from_video(a)))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
