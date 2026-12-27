#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10,<3.14"
# dependencies = ["opencv-python-headless>=4.8,<5", "numpy"]  # 5.x dropped the bundled Haar cascades
# ///
"""Prove on the pixels that overlays keep off the face, captions read over the footage, and layers stay in the frame.

Modes:
  diff     (base footage plays unchanged under the overlays) compare the keep-clear box between the source and the
           render at each sample; a large difference inside the box means something was drawn over the face.
  detect   (the base is zoomed, punched-in, or reframed) run face detection on the render; a sample where the source
           shows a face but the render shows none means the face was covered or pushed out of frame.
  area     (nobody's face was found, and the base is graded, zoomed or punched in) find the keep-clear area of the source in
           the render, take out the zoom and the grade, and compare what is left.
  captions (text over footage) sample every text on the encoded frame at its start, at its end, every 0.25 s between and
           on both sides of each cut: at least half of its box has to stand 3:1 off the text's own colour, and with
           --faces no text sits on a mouth and no caption on a face. Each word of a caption is measured on its own, in every
           colour and opacity it is held in. White text is fine on a dark shot and gone on a white page a second later.
  overlay  (a sprite, prop or effect rendered on its own with alpha) read its bounds on every frame: it may come in and
           leave through an edge, but a layer that is inside, touches an edge and comes back was cut off (a jump whose top
           leaves the picture). With --faces its visible pixels keep off the face; a layer already matted behind the
           performer has none there. --same A:B compares its place at two times, for a shot that comes back.
  colour   (a plate shown whole) the average colour of the render against its source: full colour tags on a plate once
           made the browser draw it darker.

Usage:
  face_clear.py --source SRC.mp4 --render OUT.mp4 --faces faces.json [--mode diff|detect|area] [--every 0.5]
                [--offset 0.0] [--skip 10.0-12.5,...] [--json face_clear.json]
  face_clear.py --mode captions --render OUT.mp4 --text qa/text.json [--faces faces.json [--source SRC.mp4]] [--cuts cuts.json]
                [--only-captions]      --source: the footage the face map was made of, when its shape is not the render's
                qa/text.json is what text_check.py --dwell --json wrote; cuts.json is scene_cuts.py's
  face_clear.py --mode overlay --overlay layer.mov [--faces faces.json] [--same 2.0:9.5]
  face_clear.py --mode colour --source plate.mp4 --render OUT.mp4 [--offset 3.2] [--box 0,0,1,1]
--offset: render time = source time + offset (a render with a 1 s intro card uses --offset 1.0).
--skip: render-time ranges where covering the face is intentional (a full-screen takeover).
Exit 1 when any sample fails.
"""
import argparse, json, os, subprocess, sys, tempfile

import cv2
import numpy as np

import safe_zone
from ffpin import FFMPEG, FFPROBE
from output_path import output_path

CONTRAST, CLEAR_SHARE, TEXT_EVERY = 3.0, 0.5, 0.25
FACE_SHARE, SAME_PLACE, COLOUR_MAX = 0.03, 0.015, 4.0


def frame(path, t, w=640):
    tmp = os.path.join(tempfile.mkdtemp(), "f.png")
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", path, "-frames:v", "1",
                    "-vf", f"scale={w}:-2", tmp], check=True)
    return cv2.imread(tmp)


def duration(path):
    return float(subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                                capture_output=True, text=True, encoding="utf-8", errors="replace").stdout)


def area_change(src, ren, box):
    """How much of the box is something else in the render, 0-255, once a zoom of up to 1.35 and a grade are taken out."""
    h, w = src.shape[:2]
    ren = cv2.resize(ren, (w, h))
    grey = lambda im: cv2.GaussianBlur(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    x0, y0, x1, y1 = int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)
    patch, best = grey(src)[y0:y1, x0:x1], (-2.0, 1.0, (x0, y0))
    rx, ry = max(0, x0 - w // 5), max(0, y0 - h // 5)  # a punch-in moves the area by less than a fifth of the frame
    near = grey(ren)[ry:y1 + h // 5, rx:x1 + w // 5]
    for zoom in np.arange(1.0, 1.36, 0.03):
        cut = cv2.resize(patch, None, fx=zoom, fy=zoom)[:near.shape[0], :near.shape[1]]
        _, score, _, at = cv2.minMaxLoc(cv2.matchTemplate(near, cut, cv2.TM_CCOEFF_NORMED))
        best = max(best, (score, float(zoom), (at[0] + rx, at[1] + ry)))
    _, zoom, (ax, ay) = best
    want = cv2.resize(src[y0:y1, x0:x1], None, fx=zoom, fy=zoom)
    got = ren[ay:ay + want.shape[0], ax:ax + want.shape[1]].astype(float)
    want, left = want[:got.shape[0], :got.shape[1]].astype(float), np.zeros(got.shape[:2])
    for c in range(3):  # the grade is one line per channel; what is drawn on top is off that line and is left out of the fit
        a, b, keep = want[..., c].ravel(), got[..., c].ravel(), np.ones(got[..., c].size, bool)
        for _ in range(4):
            if np.ptp(a[keep]) < 2:
                gain, lift = 1.0, float(np.median(b[keep] - a[keep]))
            else:
                gain, lift = np.polyfit(a[keep], b[keep], 1)
            if not 0.5 <= gain <= 2:  # no grade: something flat is drawn there
                gain, lift = 1.0, float(np.median(b - a))
            off = np.abs(b - gain * a - lift)
            keep = off <= max(6.0, 1.5 * float(np.median(off)))
        left += off.reshape(left.shape) / 3
    return float(left.mean())


def luminance(rgb):
    c = np.asarray(rgb, dtype=float) / 255
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return c @ np.array([0.2126, 0.7152, 0.0722])


def readable_share(pixels_bgr, colour):
    """How much of a text's box stands off from the text's own colour at 3:1 or more."""
    behind, ink = luminance(pixels_bgr[..., ::-1]), float(luminance(colour))
    ratio = (np.maximum(behind, ink) + 0.05) / (np.minimum(behind, ink) + 0.05)
    return float((ratio >= CONTRAST).mean())


def text_times(start, end, cuts, every=TEXT_EVERY):
    inner = [start + 0.1, end - 0.1] + [start + k * every for k in range(1, int((end - start) / every) + 1)]
    inner += [t for c in cuts if start < c < end for t in (c - 0.04, c + 0.04)]
    return sorted({round(t, 3) for t in inner if start < t < end})


def face_at(faces, t):
    """The main face box nearest in time, as fractions, when one was found within a second."""
    near = [s for s in faces.get("samples", []) if s["faces"] and abs(s["t"] - t) <= 1.0]
    return min(near, key=lambda s: abs(s["t"] - t))["faces"][0][:4] if near else None


def mouth_of(face):
    x0, y0, x1, y1 = face
    return [x0 + 0.2 * (x1 - x0), y0 + 0.62 * (y1 - y0), x1 - 0.2 * (x1 - x0), y0 + 0.95 * (y1 - y0)]


def covered(box, face):
    """The share of the face under the box."""
    w, h = min(box[2], face[2]) - max(box[0], face[0]), min(box[3], face[3]) - max(box[1], face[1])
    return max(w, 0) * max(h, 0) / ((face[2] - face[0]) * (face[3] - face[1]))


def weakest_word(img, text, canvas):
    """(share of its box that stands off, word) of the caption word that reads worst, in the colours it is held in."""
    (W, H), (h, w), worst = canvas, img.shape[:2], (1.0, "")
    for word in text["words"]:
        x0, y0, x1, y1 = (v / s for v, s in zip(word["box"], (W, H, W, H)))
        crop = img[max(0, int(y0 * h)):int(np.ceil(y1 * h)), max(0, int(x0 * w)):int(np.ceil(x1 * w))]
        for *ink, opacity in word["inks"] if crop.size else []:
            behind = crop[..., ::-1].astype(float)
            drawn = luminance(opacity * np.array(ink) + (1 - opacity) * behind)
            back = luminance(behind)
            share = float(((np.maximum(back, drawn) + 0.05) / (np.minimum(back, drawn) + 0.05) >= CONTRAST).mean())
            worst = min(worst, (share, word["text"]))
    return worst


def touches(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def check_captions(a):
    report = json.load(open(a.text, encoding="utf-8"))
    faces = json.load(open(a.faces, encoding="utf-8")) if a.faces else None
    cuts = [c["t"] if isinstance(c, dict) else c for c in json.load(open(a.cuts, encoding="utf-8"))["cuts"]] if a.cuts else []
    if not report.get("dwell"):
        sys.exit(f"{a.text} has no timed texts; write it with: text_check.py hf/ --dwell --json {a.text}")
    W, H = report["canvas"]
    place = lambda box: box
    if a.source:
        footage = safe_zone.video_size(a.source)
        place = lambda box: [v / s for v, s in zip(safe_zone.covering(box, footage, W, H), (W, H, W, H))]
    how = (faces or {}).get("found_by", "face")
    drawn = bool(faces) and not any(s["faces"] for s in faces.get("samples", [])) and faces.get("keep_clear")  # an area with no face box in it
    wanted = {}
    for text in report["dwell"]:
        if a.only_captions and not text.get("caption"):
            continue
        for t in text_times(text["start"], text["end"], cuts):
            wanted.setdefault(t, []).append(text)
    rows = []
    for t in sorted(wanted):
        img = frame(a.render, t, 960)
        h, w = img.shape[:2]
        for text in wanted[t]:
            x0, y0, x1, y1 = (v / s for v, s in zip(text["box"], (W, H, W, H)))
            crop = img[max(0, int(y0 * h)):int(np.ceil(y1 * h)), max(0, int(x0 * w)):int(np.ceil(x1 * w))]
            share = readable_share(crop, text["colour"]) if crop.size and text.get("colour") else 1.0
            word = ""
            if text.get("words"):
                share, word = weakest_word(img, text, (W, H))
            face = (face_at(faces, t - a.offset) or drawn or None) if faces else None
            face = place(face) if face else None
            mouth = bool(face) and how != "centred speaker" and touches([x0, y0, x1, y1], mouth_of(face))
            over = covered([x0, y0, x1, y1], face) if face and text.get("caption") else 0.0
            rows.append({"t_render": t, "text": text["text"], "caption": bool(text.get("caption")), "word": word, "readable": round(share, 2),
                         "over_mouth": mouth, "over_face": round(over, 2), "ok": share >= CLEAR_SHARE and not mouth and over <= FACE_SHARE})
    again = f"build it again with hf_scaffold.py --captions WORDS.json --faces {a.faces or 'FACES.json'}, which "

    def fault(r):
        if r["over_face"] > FACE_SHARE:
            return f"covers {r['over_face']:.0%} of the " + ("face" if how != "centred speaker" else "middle of the frame, kept for a speaker") + f"; {again}sets the captions clear of it"
        if r["over_mouth"]:
            return "covers the mouth; move it to another zone"
        what = f"\"{r['word']}\" does" if r["word"] else "does"
        return (f"{what} not stand off from what is behind it ({r['readable']:.0%} of its box at 3:1); " +
                (f"{again}puts a backing under every caption" if r["caption"] else "put it on a card or dim the shot"))
    return rows, [f"{r['t_render']:.2f}s \"{r['text'][:50]}\" {fault(r)}" for r in rows if not r["ok"]]


def alpha_frames(path, width=320):
    """Every frame's alpha as a small mask."""
    out = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,codec_name,r_frame_rate",
                          "-of", "json", path], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    s = json.loads(out)["streams"][0]
    num, den = s["r_frame_rate"].split("/")
    height = max(2, round(width * s["height"] / s["width"] / 2) * 2)
    decoder = ["-c:v", "libvpx-vp9"] if s["codec_name"] == "vp9" else ["-c:v", "libvpx"] if s["codec_name"] == "vp8" else []  # the native ones drop alpha
    r = subprocess.run([FFMPEG, "-nostdin", "-v", "error", *decoder, "-i", path, "-vf", f"alphaextract,scale={width}:{height}:flags=area,format=gray",
                        "-f", "rawvideo", "-"], capture_output=True)
    if r.returncode or not r.stdout:
        sys.exit(f"{path} has no alpha channel to read; render the layer alone as ProRes 4444 or VP9 with alpha")
    return np.frombuffer(r.stdout, np.uint8).reshape(-1, height, width), float(num) / float(den)


def bounds(mask):
    ys, xs = np.nonzero(mask > 24)
    return [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1] if len(xs) else None


def cut_off(boxes, width, height):
    """Frames where a layer that was wholly inside an edge touches it and later comes back: [(first, last, edge)]."""
    faults = []
    for name, touching in (("left", lambda b: b[0] <= 0), ("top", lambda b: b[1] <= 0), ("right", lambda b: b[2] >= width), ("bottom", lambda b: b[3] >= height)):
        inside, since = False, None
        for i, b in enumerate(boxes):
            if b is None:
                inside, since = False, None
            elif touching(b):
                since = i if inside and since is None else since
            else:
                if since is not None:
                    faults.append((since, i - 1, name))
                inside, since = True, None
    return sorted(faults)


def check_overlay(a):
    masks, fps = alpha_frames(a.overlay)
    h, w = masks.shape[1:]
    boxes, faults = [bounds(m) for m in masks], []
    for first, last, edge in cut_off(boxes, w, h):
        faults.append(f"frames {first}-{last} ({first / fps:.2f}-{(last + 1) / fps:.2f}s): the layer is cut off at the {edge} of the frame; "
                      f"start its path further from that edge, or make it smaller")
    if a.faces:
        faces, hit = json.load(open(a.faces, encoding="utf-8")), []
        for i, mask in enumerate(masks):
            face = face_at(faces, i / fps - a.offset) if boxes[i] else None
            if face:
                x0, y0, x1, y1 = int(face[0] * w), int(face[1] * h), int(np.ceil(face[2] * w)), int(np.ceil(face[3] * h))
                if (mask[y0:y1, x0:x1] > 24).mean() > FACE_SHARE:
                    hit.append(i)
        if hit:
            faults.append(f"frames {hit[0]}-{hit[-1]} ({len(hit)} of them, from {hit[0] / fps:.2f}s): the layer covers the face; move it, or matte it behind the performer")
    for pair in a.same or []:
        at = [boxes[min(len(boxes) - 1, round(float(t) * fps))] for t in pair.split(":")]
        if None in at:
            faults.append(f"--same {pair}: the layer is not on screen at both times")
            continue
        (cx, cy), (dx, dy) = [((b[0] + b[2]) / 2 / w, (b[1] + b[3]) / 2 / h) for b in at]
        if max(abs(cx - dx), abs(cy - dy)) > SAME_PLACE:
            faults.append(f"--same {pair}: the layer moved by {abs(cx - dx):.1%} of the width and {abs(cy - dy):.1%} of the height between the two shots")
    return [{"frame": i, "box": b} for i, b in enumerate(boxes)], faults


def check_colour(a):
    x0, y0, x1, y1 = (float(v) for v in a.box.split(","))
    rows, end, t = [], min(duration(a.source), duration(a.render) - a.offset), 0.0
    while t < end - 0.05:
        means = []
        for path, at in ((a.source, t), (a.render, t + a.offset)):
            img = frame(path, at, 320)
            h, w = img.shape[:2]
            means.append((img if path == a.source else img[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]).reshape(-1, 3).mean(0)[::-1])
        change = [round(float(v), 1) for v in means[1] - means[0]]
        rows.append({"t_render": round(t + a.offset, 2), "rgb_change": change, "ok": max(map(abs, change)) <= COLOUR_MAX})
        t += a.every
    return rows, [f"{r['t_render']:.2f}s: the plate renders {r['rgb_change']} (R, G, B, 0-255) away from its source; tag the plate matrix-only "
                  f"(ffmpeg -colorspace bt709, no primaries or transfer) and render that shot again" for r in rows if not r["ok"]]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source"); ap.add_argument("--render"); ap.add_argument("--faces")
    ap.add_argument("--mode", choices=["diff", "detect", "area", "captions", "overlay", "colour"], default="diff")
    ap.add_argument("--text"); ap.add_argument("--only-captions", action="store_true"); ap.add_argument("--cuts"); ap.add_argument("--overlay"); ap.add_argument("--same", action="append")
    ap.add_argument("--box", default="0,0,1,1", help="colour mode: where the plate sits in the render, as fractions")
    ap.add_argument("--every", type=float, default=0.5); ap.add_argument("--offset", type=float, default=0.0)
    ap.add_argument("--skip", default=""); ap.add_argument("--threshold", type=float, default=14.0,
                    help="mean absolute difference (0-255) inside the box that counts as covered (diff mode)")
    ap.add_argument("--json", type=output_path)
    a = ap.parse_args()
    needs = {"captions": ("render", "text"), "overlay": ("overlay",), "colour": ("source", "render")}.get(a.mode, ("source", "render", "faces"))
    missing = [f"--{n}" for n in needs if not getattr(a, n)]
    if missing:
        ap.error(f"--mode {a.mode} needs {', '.join(missing)}")
    if a.mode in ("captions", "overlay", "colour"):
        rows, faults = {"captions": check_captions, "overlay": check_overlay, "colour": check_colour}[a.mode](a)
        for f in faults:
            print("ERROR", f)
        print(f"{a.mode}: {len(rows)} samples, {len(faults)} faults")
        if a.json:
            json.dump({"mode": a.mode, "samples": rows, "faults": faults}, open(a.json, "w", encoding="utf-8"), indent=1)
        sys.exit(1 if faults else 0)
    faces = json.load(open(a.faces, encoding="utf-8"))
    box = faces.get("keep_clear")
    if not box:
        sys.exit(f"{a.faces} has no keep_clear box; make it again: uv run {os.path.join(os.path.dirname(os.path.abspath(__file__)), 'faces.py')} "
                 f"{a.source} --json {a.faces}")
    skips = [tuple(float(x) for x in r.split("-")) for r in a.skip.split(",") if r.strip()]
    det = cv2.CascadeClassifier(os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml"))
    end = min(duration(a.source), duration(a.render) - a.offset)
    rows, fails, t = [], 0, 0.0
    while t < end - 0.05:
        rt = t + a.offset
        if any(s <= rt <= e for s, e in skips):
            t += a.every; continue
        src, ren = frame(a.source, t), frame(a.render, rt)
        h, w = src.shape[:2]
        if a.mode == "area":
            d = area_change(src, ren, box)
            rows.append({"t_render": round(rt, 2), "diff": round(d, 1), "ok": d <= a.threshold})
        elif a.mode == "diff":
            ren = cv2.resize(ren, (w, h))
            x0, y0, x1, y1 = int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)
            d = float(np.abs(src[y0:y1, x0:x1].astype(int) - ren[y0:y1, x0:x1].astype(int)).mean())
            ok = d <= a.threshold
            rows.append({"t_render": round(rt, 2), "diff": round(d, 1), "ok": ok})
        else:
            g = lambda im: cv2.equalizeHist(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY))
            has = lambda im: len(det.detectMultiScale(g(im), 1.1, 6, minSize=(im.shape[1] // 20,) * 2)) > 0
            ok = (not has(src)) or has(ren)
            rows.append({"t_render": round(rt, 2), "source_face": has(src), "render_face": has(ren), "ok": ok})
        fails += not rows[-1]["ok"]
        t += a.every
    bad = [r for r in rows if not r["ok"]]
    for r in bad:
        print(f"COVERED near {r['t_render']:.2f}s " + (f"(diff {r['diff']})" if "diff" in r else "(face lost in render)"))
    how = faces.get("found_by", "face")
    what = "the face" if how == "face" else "the middle of the frame, kept for a centred speaker," if how == "centred speaker" else f"the speaker (found by {how})"
    print(f"{len(rows) - fails}/{len(rows)} samples keep {what} clear ({a.mode} mode, keep_clear {box})")
    if a.json:
        json.dump({"mode": a.mode, "keep_clear": box, "samples": rows, "covered": bad}, open(a.json, "w", encoding="utf-8"), indent=1)
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
