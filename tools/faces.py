#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10,<3.14"
# dependencies = ["opencv-python-headless>=4.8,<5", "numpy"]  # 5.x dropped the bundled Haar cascades
# ///
"""Where is the face? Face boxes over time, a keep-clear zone for overlays, and a vertical (9:16) crop path. Also: at
which frame does a hand or head movement turn (--gesture)?

Usage:
  faces.py VIDEO [--every 0.5] [--start S --end E] [--json faces.json] [--sheet faces.jpg]
                 [--follow 0-12.5=left,12.5-20=right]
  faces.py VIDEO --gesture 0.30,0.55,0.50,0.95 --start 33 --end 35 --json media/bob.gestures.json
Output JSON (all boxes are fractions of the frame, x0,y0,x1,y1):
  samples:     [{t, faces: [[x0,y0,x1,y1,score]]}]
  keep_clear:  union of the face boxes over the whole range, padded 12% (overlays stay outside it)
  found_by:    face (in one sample in seven, or fewer in one place); else profile (a turned head); else skin tone (one steady patch of the size of a head); else centred speaker:
               nobody was found, and keep_clear is where a speaker in the middle of the frame has the head and shoulders.
               --speaker x0,y0,x1,y1 (fractions, read off the sheet) sets the place by eye.
  free_zones:  left / right / top / bottom strips that never touch keep_clear, for side cards and lower thirds
  crop_9x16:   [{t, x0}] smoothed left edge of a full-height 9:16 window centred on the face (for vertical cuts)
  several:     [start, end] ranges where two or more people are in frame, and their share of the samples
With two people in frame the crop needs to know whom to follow: --follow gives a range and left, middle, right or
largest. Until every such range has one, the ranges and the command are printed, everything but the crop is written, and
the exit code is 1; an automatic pick framed someone who was not speaking.
Detector: OpenCV's bundled Haar cascades, frontal then profile (no model download). They miss small faces;
look at --sheet before trusting a zone, and pass --pad to widen it.
--gesture x0,y0,x1,y1: the box around the hand at --start. It is followed on every frame, and each turn of its path is
listed as {"t", "frame", "kind": lowest | highest | leftmost | rightmost}. A beat sheet cue lands on one with
"gesture": {"file": "media/bob.gestures.json", "kind": "lowest"}.
"""
import argparse, json, os, subprocess, sys, tempfile

import cv2
import numpy as np

from ffpin import FFMPEG, FFPROBE
from output_path import output_path

# Where a speaker in the middle of the frame has the head and shoulders: clear of burned captions at the foot of a portrait
# frame's safe zone (y 0.5625), punched in to 1.35 as well.
CENTRED = {"portrait": [0.22, 0.28, 0.78, 0.54], "landscape": [0.32, 0.08, 0.68, 0.70]}
SKIN_SIZE, SKIN_SHAPE, SKIN_FILL = (0.008, 0.2), (0.6, 1.7), 0.6  # a head: share of the frame, height over width, share of its box
SECOND_FACE, TURN = 0.25, 0.012  # a second face counts from a quarter of the largest; a turn is 1.2% of the frame height


def frames(video, every, start, end):
    tmp = tempfile.mkdtemp(prefix="faces_")
    cmd = [FFMPEG, "-nostdin", "-v", "error", "-y"]
    if start:
        cmd += ["-ss", str(start)]
    if end:
        cmd += ["-to", str(end)]
    cmd += ["-i", video, "-vf", f"fps=1/{every},scale=960:-2", os.path.join(tmp, "f_%05d.jpg")]
    subprocess.run(cmd, check=True)
    for i, f in enumerate(sorted(os.listdir(tmp))):
        yield (start or 0) + i * every, cv2.imread(os.path.join(tmp, f))


def detect(video, every, start, end):
    det = cv2.CascadeClassifier(os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml"))
    samples, last = [], None
    for t, img in frames(video, every, start, end):
        h, w = img.shape[:2]
        gray = cv2.equalizeHist(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
        found, _, weights = det.detectMultiScale3(gray, scaleFactor=1.1, minNeighbors=6, minSize=(w // 20, w // 20),
                                                  outputRejectLevels=True)
        faces = sorted(([x / w, y / h, (x + fw) / w, (y + fh) / h, float(s)] for (x, y, fw, fh), s in zip(found, weights)),
                       key=lambda b: -(b[2] - b[0]) * (b[3] - b[1]))
        samples.append({"t": round(t, 2), "faces": [[round(v, 4) for v in b] for b in faces]})
        last = img
    return samples, last


def profile_faces(img):
    """A head turned to either side, as fractions of the frame."""
    det = cv2.CascadeClassifier(os.path.join(cv2.data.haarcascades, "haarcascade_profileface.xml"))
    h, w = img.shape[:2]
    gray, out = cv2.equalizeHist(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)), []
    for picture, mirrored in ((gray, False), (cv2.flip(gray, 1), True)):
        for x, y, fw, fh in det.detectMultiScale(picture, 1.1, 6, minSize=(w // 14, w // 14)):
            x = w - x - fw if mirrored else x
            out.append([x / w, y / h, (x + fw) / w, (y + fh) / h, 1.0])
    return out


def skin_patch(img):
    """The largest patch of skin tone with the size and shape of a head, as fractions of the frame."""
    small = cv2.GaussianBlur(cv2.resize(img, (320, round(320 * img.shape[0] / img.shape[1]))), (5, 5), 0)
    h, w = small.shape[:2]
    mask = cv2.inRange(cv2.cvtColor(small, cv2.COLOR_BGR2YCrCb), (60, 138, 80), (245, 178, 127))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    heads = [(x, y, bw, bh, area) for x, y, bw, bh, area in stats[1:]
             if SKIN_SIZE[0] <= area / (w * h) <= SKIN_SIZE[1] and SKIN_SHAPE[0] <= bh / bw <= SKIN_SHAPE[1] and area >= SKIN_FILL * bw * bh]
    if not heads:
        return []
    x, y, bw, bh, _ = max(heads, key=lambda b: b[4])
    return [[x / w, y / h, (x + bw) / w, (y + bh) / h, 1.0]]


def steady(samples):
    """The same patch, in the same place, in at least half of the samples: a person sitting there, not a passing colour."""
    seen = [s["faces"][0] for s in samples if s["faces"]]
    if len(seen) < max(2, len(samples) / 2):
        return False
    centres = np.array([[(b[0] + b[2]) / 2, (b[1] + b[3]) / 2] for b in seen])
    return bool((np.abs(centres - np.median(centres, axis=0)).max(axis=1) < 0.12).mean() >= 0.8)


def believable(samples):
    """Faces in one sample in seven, or fewer that are in the same place: a pattern in a wall is read as a face now and then."""
    seen = [s["faces"][0] for s in samples if s["faces"]]
    same = lambda a, b: min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])
    return len(seen) >= len(samples) / 7 or sum(any(same(a, b) for b in seen if b is not a) for a in seen) > len(seen) / 2


def look_again(video, every, start, end):
    """(samples, how) for footage with no frontal face in it; ([], "") when nobody is found."""
    pictures = list(frames(video, every, start, end))
    for how, find in (("profile", profile_faces), ("skin tone", skin_patch)):
        samples = [{"t": round(t, 2), "faces": [[round(float(v), 4) for v in b] for b in find(img)]} for t, img in pictures]
        if steady(samples):
            return samples, how
    return [], ""


def zones(kc):
    return {"left": [0, 0, kc[0], 1], "right": [kc[2], 0, 1, 1], "top": [0, 0, 1, kc[1]], "bottom": [0, kc[3], 1, 1]}


def people(sample):
    """The faces of the people in the shot: the largest, and any at least a quarter of its size."""
    area = lambda b: (b[2] - b[0]) * (b[3] - b[1])
    return [f for f in sample["faces"] if area(f) >= SECOND_FACE * area(sample["faces"][0])]


def steady_box(boxes):
    """The union of a face's boxes without the detector's outliers."""
    b = np.array(boxes)
    dev = np.abs(b - np.median(b, axis=0)).sum(axis=1)
    keep = b[dev <= np.percentile(dev, 90)]
    return [keep[:, 0].min(), keep[:, 1].min(), keep[:, 2].max(), keep[:, 3].max()]


def parse_follow(text):
    out = []
    for part in filter(None, (text or "").split(",")):
        span, who = part.split("=")
        lo, hi = span.split("-")
        if who not in ("left", "middle", "right", "largest"):
            raise SystemExit(f"--follow {part}: use left, middle, right or largest")
        out.append((float(lo), float(hi), who))
    return out


def pick(sample, who):
    if who == "largest":
        return sample["faces"][0]
    across = sorted(people(sample), key=lambda b: b[0] + b[2])
    return across[{"left": 0, "right": -1, "middle": len(across) // 2}[who]]


def summarise(samples, every, pad, follow):
    """keep_clear, free_zones, several and, when it is clear whom to follow, crop_9x16. Also the ranges still to decide."""
    found = [s for s in samples if s["faces"]]
    res = {"detected_in": f"{len(found)}/{len(samples)}"}
    if not found:
        return res, []
    slots = {}
    for s in found:
        across = sorted(people(s), key=lambda b: b[0] + b[2])
        for k, f in enumerate(across):
            slots.setdefault((len(across), k), []).append(f[:4])
    seen = np.array([steady_box(b) for key, b in slots.items() if len(b) >= max(1, 0.05 * len(found))])
    x0, y0, x1, y1 = seen[:, 0].min(), seen[:, 1].min(), seen[:, 2].max(), seen[:, 3].max()
    pw, ph = (x1 - x0) * pad, (y1 - y0) * pad
    kc = [round(float(v), 4) for v in (max(0, x0 - pw), max(0, y0 - ph), min(1, x1 + pw), min(1, y1 + ph))]
    res["keep_clear"] = kc
    res["free_zones"] = zones(kc)
    chosen = lambda t: next((who for lo, hi, who in follow if lo <= t <= hi), None)
    ranges, open_ranges = [], []
    for s in samples:
        if len(people(s) if s["faces"] else []) < 2:
            continue
        for target in [ranges] + ([open_ranges] if not chosen(s["t"]) else []):
            if target and s["t"] - target[-1][1] <= 2.5 * every:
                target[-1][1] = s["t"]
            else:
                target.append([s["t"], s["t"]])
    res["several"] = {"ranges": ranges, "share": round(sum(len(people(s)) > 1 for s in found) / len(samples), 3)}
    if open_ranges and res["several"]["share"] > 0.05:
        return res, open_ranges
    # 9:16 window over a 16:9 frame is (9/16)^2 = 0.316 of the width; centre it on the face, smoothed.
    win = (9 / 16) * (9 / 16)
    first = pick(found[0], chosen(found[0]["t"]) or "largest")
    crop, last, who_was = [], (first[0] + first[2]) / 2, None
    for s in samples:
        who = chosen(s["t"])
        face = pick(s, who or "largest") if s["faces"] else None
        c = (face[0] + face[2]) / 2 if face else last
        last = c if who != who_was else 0.8 * last + 0.2 * c  # a new person is a cut, not a pan
        who_was = who
        crop.append({"t": s["t"], "x0": round(float(np.clip(last - win / 2, 0, 1 - win)), 4)})
    res["crop_9x16"] = crop
    return res, []


def gray_frames(video, start, end, width=640):
    d = json.loads(subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate",
                                   "-of", "json", video], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout)["streams"][0]
    num, den = d["r_frame_rate"].split("/")
    height = round(width * d["height"] / d["width"] / 2) * 2
    cmd = [FFMPEG, "-nostdin", "-v", "error"] + (["-ss", str(start)] if start else []) + ["-i", video] + (["-t", str(end - (start or 0))] if end else [])
    raw = subprocess.run(cmd + ["-vf", f"scale={width}:{height},format=gray", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, height, width), float(num) / float(den)


def follow_box(imgs, box):
    """The path (x, y in px) of what is in the box on the first frame, by optical flow on the points that move the most."""
    h, w = imgs[0].shape
    mask = np.zeros((h, w), np.uint8)
    mask[int(box[1] * h):int(box[3] * h), int(box[0] * w):int(box[2] * w)] = 255
    points = cv2.goodFeaturesToTrack(imgs[0], 120, 0.01, 4, mask=mask)
    if points is None:
        raise SystemExit("--gesture: nothing to follow in that box at --start; draw it around the hand")
    path, alive = [points[:, 0]], np.ones(len(points), bool)
    for a, b in zip(imgs, imgs[1:]):
        points, ok, _ = cv2.calcOpticalFlowPyrLK(a, b, points.astype(np.float32), None, winSize=(25, 25), maxLevel=3)
        alive &= ok[:, 0] == 1
        path.append(points[:, 0])
    if alive.sum() < 3:
        raise SystemExit("--gesture: the movement was lost; use a shorter --start/--end around it")
    track = np.array(path)[:, alive]
    moved = np.ptp(track, axis=0).sum(axis=1)
    return np.median(track[:, moved >= np.median(moved)], axis=1)


def turns(values, least):
    """Where a path turns by at least `least` on both sides (an end of the range counts as a side): [(index, +1 | -1)]."""
    found, side = [], 0
    low = high = 0
    for i, v in enumerate(values):
        if v < values[low]:
            low = i
        if v > values[high]:
            high = i
        if side >= 0 and values[high] - v >= least:
            if high > 0:
                found.append((high, 1))
            side, low, high = -1, i, i
        elif side <= 0 and v - values[low] >= least:
            if low > 0:
                found.append((low, -1))
            side, low, high = 1, i, i
    return found


def gestures(video, box, start, end):
    imgs, fps = gray_frames(video, start, end)
    path = follow_box(imgs, box)
    first, least, out = round((start or 0) * fps), TURN * imgs[0].shape[0], []
    for axis, names in ((1, {1: "lowest", -1: "highest"}), (0, {1: "rightmost", -1: "leftmost"})):
        for i, way in turns(path[:, axis], least):
            level = [k for k in range(len(path)) if abs(path[k, axis] - path[i, axis]) < 0.25 and abs(k - i) < fps / 6]
            i = round(np.mean(level))  # the middle of a held turn
            out.append({"t": round((first + i) / fps, 4), "frame": first + i, "kind": names[way]})
    return {"video": video, "fps": fps, "box": box, "extremes": sorted(out, key=lambda x: x["frame"])}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video"); ap.add_argument("--every", type=float, default=0.5)
    ap.add_argument("--start", type=float); ap.add_argument("--end", type=float)
    ap.add_argument("--pad", type=float, default=0.12); ap.add_argument("--json", type=output_path); ap.add_argument("--sheet", type=output_path)
    ap.add_argument("--speaker", metavar="X0,Y0,X1,Y1", help="where the head and shoulders are, as fractions, when no detector finds them")
    ap.add_argument("--follow", help="whom the 9:16 crop follows: START-END=left|middle|right|largest, comma separated")
    ap.add_argument("--gesture", metavar="X0,Y0,X1,Y1", help="box around the hand at --start, as fractions")
    a = ap.parse_args()
    if a.gesture:
        res = gestures(a.video, [float(v) for v in a.gesture.split(",")], a.start, a.end)
        for x in res["extremes"]:
            print(f"{x['t']:8.3f}s  frame {x['frame']}  {x['kind']}")
        if a.json:
            json.dump(res, open(a.json, "w", encoding="utf-8"), indent=1)
        print(f"{len(res['extremes'])} turns" + (f" -> {a.json}" if a.json else ""))
        sys.exit(0 if res["extremes"] else 1)
    samples, last_img = detect(a.video, a.every, a.start, a.end)
    if not samples:
        raise SystemExit(f"faces: no frame of {a.video} could be read; check it with media_probe.py {a.video}")
    faces_in, how = f"{sum(bool(s['faces']) for s in samples)}/{len(samples)}", "face"
    if not any(s["faces"] for s in samples) or not believable(samples):
        again, how = look_again(a.video, a.every, a.start, a.end)
        samples = again or [{**s, "faces": []} for s in samples]
    found, undecided = summarise(samples, a.every, a.pad, parse_follow(a.follow))
    if a.speaker or not how:
        h, w = last_img.shape[:2]
        box = [float(v) for v in a.speaker.split(",")] if a.speaker else CENTRED["portrait" if h > w else "landscape"]
        how, middle, win = "the sheet" if a.speaker else "centred speaker", (box[0] + box[2]) / 2, (9 / 16) ** 2
        found.update(keep_clear=box, free_zones=zones(box))
        found.setdefault("crop_9x16", [{"t": s["t"], "x0": round(float(np.clip(middle - win / 2, 0, 1 - win)), 4)} for s in samples])
    res = {"video": a.video, "every": a.every, "samples": samples, **found, "detected_in": faces_in, "found_by": how}
    if a.sheet and last_img is not None and "keep_clear" in res:
        img = last_img.copy(); h, w = img.shape[:2]
        kc = res["keep_clear"]
        cv2.rectangle(img, (int(kc[0] * w), int(kc[1] * h)), (int(kc[2] * w), int(kc[3] * h)), (0, 0, 255), 3)
        for s in samples:
            for f in s["faces"][:1]:
                cv2.rectangle(img, (int(f[0] * w), int(f[1] * h)), (int(f[2] * w), int(f[3] * h)), (0, 255, 0), 1)
        cv2.putText(img, "red = keep clear, green = detections", (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        cv2.imwrite(a.sheet, img)
    if a.json:
        json.dump(res, open(a.json, "w", encoding="utf-8"), indent=1)
    print(f"faces detected in {res['detected_in']} samples; keep_clear {res['keep_clear']}, from the " + {
        "face": "faces", "profile": "turned heads", "skin tone": "head-sized patch of skin tone", "the sheet": "box given with --speaker"}.get(
        how, f"middle of the frame, where a centred speaker sits. Look at {a.sheet or 'a sheet (--sheet faces.jpg)'}; when the speaker is "
             f"somewhere else, give the box: faces.py {a.video} --speaker X0,Y0,X1,Y1 --json {a.json or 'faces.json'}"))
    if undecided:
        spans = [f"{lo:g}-{hi + a.every:g}" for lo, hi in undecided]
        print(f"two or more people in {res['several']['share']:.0%} of the samples ({', '.join(spans)} s); the 9:16 crop needs whom to follow:\n"
              f"  faces.py {a.video} --json {a.json or 'faces.json'} --follow " + ",".join(f"{s}=left" for s in spans) + "   (left, middle, right or largest)")
        sys.exit(1)


if __name__ == "__main__":
    main()
