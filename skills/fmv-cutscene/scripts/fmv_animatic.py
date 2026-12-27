#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow>=10", "uppercut-rawvideo-encoder>=1.0.0", "uppercut-contact-sheet>=1.0.0"]
# ///
"""Cut an animatic from a shot list and its pictures, and make the numbered sheets blind viewers read.

Usage:
  fmv_animatic.py shots.json --out DIR                     check the list, write DIR/animatic.mp4 and DIR/viewers_01.jpg...
  fmv_animatic.py shots.json --out DIR --film FILM [--every 0.7]     viewer sheets from the blocked or finished film

shots.json (assets/shots.json is a filled example):
  {"fps": 24, "duration": 42.0, "size": [1440, 1080], "music": "score.wav", "hits": [16.17, 23.17],
   "shots": [{"id": 1, "start": 0.0, "picture": "pictures/01.jpg", ...}, ...]}
Paths are relative to shots.json. Seconds throughout. A shot runs until the next one starts.

The animatic is still pictures with hard cuts on the exact frame, over the score. Nothing moves, so what is judged is the
story and the order. Viewer sheets carry frame numbers only: no titles, times or shot names, because a title answers the
question the viewer is being asked.

Exits 1 with every fault and its fix when: shots do not start at 0 in rising order inside the duration; a shot is shorter
than --shortest (0.9 s); a score hit lands close to a cut but not on it (more than one frame, up to 0.2 s); a picture is
missing or has another shape than the film.

Where the numbers come from: the 42 s, 18-shot cutscene this was written after ran shots of 0.97 to 4.0 s (mean 2.33). Its
hits sat on a cut or 0.67 s inside a shot, and measured within 0.02 s of their marks in the finished film. A viewer saw 20
frames a sheet, 0.7 s apart.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))
from ffpin import FFMPEG  # noqa: E402  (also puts the pinned ffmpeg first on PATH for the contact-sheet package)

from PIL import Image, ImageOps  # noqa: E402
from uppercut_contact_sheet import Tile, frame_times, grab_frame, probe_duration, save_paged  # noqa: E402
from uppercut_rawvideo_encoder import RawVideoEncoder  # noqa: E402

NEAR = 0.2       # a hit this close to a cut was meant to land on it
CROP = 0.02      # pictures this close to the film's shape are cropped to it


def faults_in(spec, root, shortest):
    shots, fps, duration = spec["shots"], spec["fps"], spec["duration"]
    width, height = spec["size"]
    starts = [s["start"] for s in shots]
    faults = []
    if not starts or starts[0] != 0:
        faults.append("the first shot must start at 0")
    for shot, start, end in zip(shots, starts, starts[1:] + [duration]):
        if end - start < shortest:
            faults.append(f"shot {shot['id']} lasts {end - start:.2f} s ({start} to {end}); give it {shortest} s or more, or join it to its neighbour")
        picture = root / shot["picture"]
        if not picture.is_file():
            faults.append(f"shot {shot['id']}: no picture at {picture}; draw it or point \"picture\" at the file")
            continue
        with Image.open(picture) as im:
            shape = im.width / im.height
        if abs(shape / (width / height) - 1) > CROP:
            faults.append(f"shot {shot['id']}: {picture.name} is {im.width}x{im.height}, the film is {width}x{height}; redraw or crop it to {width}:{height} so the framing you judge is the framing you ship")
    for hit in spec.get("hits", []):
        if not 0 <= hit < duration:
            faults.append(f"hit at {hit} s is outside the {duration} s film")
            continue
        cut = min(starts, key=lambda s: abs(s - hit), default=0)
        if 1 / fps < abs(cut - hit) <= NEAR:
            faults.append(f"hit at {hit} s is {abs(cut - hit):.2f} s from the cut at {cut} s; move the cut to {hit}")
    return faults


def describe(spec):
    shots, fps = spec["shots"], spec["fps"]
    starts = [s["start"] for s in shots]
    lengths = [b - a for a, b in zip(starts, starts[1:] + [spec["duration"]])]
    print(f"{len(shots)} shots in {spec['duration']} s: mean {sum(lengths) / len(lengths):.2f} s, shortest {min(lengths):.2f} s, longest {max(lengths):.2f} s")
    for hit in spec.get("hits", []):
        index = max(i for i, s in enumerate(starts) if s <= hit + 1 / fps)
        gap = hit - starts[index]
        where = "on the cut into" if abs(gap) <= 1 / fps else f"{gap:.2f} s inside"
        print(f"hit {hit} s: {where} shot {shots[index]['id']}")


def animatic(spec, root, out):
    size, fps = tuple(spec["size"]), spec["fps"]
    marks = [round(s["start"] * fps) for s in spec["shots"]] + [round(spec["duration"] * fps)]
    sound = {}
    if spec.get("music"):
        sound = {"extra_inputs": ["-i", str(root / spec["music"])],
                 "output_args": ["-map", "0:v", "-map", "1:a", "-af", "apad", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                                 "-t", str(spec["duration"]), "-movflags", "+faststart"]}
    with RawVideoEncoder(out / "animatic.mp4", size, fps, crf=18, preset="medium", ffmpeg=FFMPEG, **sound) as video:
        for shot, first, last in zip(spec["shots"], marks, marks[1:]):
            with Image.open(root / shot["picture"]) as im:
                frame = ImageOps.fit(im.convert("RGB"), size, Image.Resampling.LANCZOS).tobytes()
            for _ in range(last - first):
                video.write(frame)
    print(out / "animatic.mp4")


def viewer_sheets(pictures, size, out):
    for old in out.glob("viewers_*.jpg"):
        old.unlink()
    cell = (460, round(460 * size[1] / size[0]))
    tiles = [Tile(im, str(n)) for n, im in enumerate(pictures, 1)]
    for page in save_paged(tiles, str(out / "viewers"), 20, cols=4, cell=cell, fit="contain"):
        print(page)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("shots", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--film", type=Path, help="make the viewer sheets from this film")
    parser.add_argument("--every", type=float, default=0.7, help="seconds between a film's frames on the sheets")
    parser.add_argument("--shortest", type=float, default=0.9, help="shortest shot allowed, seconds")
    args = parser.parse_args()
    spec, root = json.loads(args.shots.read_text(encoding="utf-8")), args.shots.resolve().parent
    args.out.mkdir(parents=True, exist_ok=True)

    if args.film:
        length = probe_duration(args.film)
        times = [t for t in frame_times(length, every=args.every) if t < length]
        viewer_sheets([grab_frame(args.film, t, 460) for t in times], spec["size"], args.out)
        return 0

    faults = faults_in(spec, root, args.shortest)
    if faults:
        print("\n".join(f"FAIL {f}" for f in faults), file=sys.stderr)
        return 1
    describe(spec)
    animatic(spec, root, args.out)
    pictures = [ImageOps.fit(Image.open(root / s["picture"]).convert("RGB"), tuple(spec["size"])) for s in spec["shots"]]
    viewer_sheets(pictures, spec["size"], args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
