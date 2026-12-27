#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy>=1.26", "pillow>=10.1", "uppercut-alpha-matte @ https://github.com/uppercut-labs/py-kit/releases/download/uppercut-alpha-matte%401.1.0/uppercut_alpha_matte-1.1.0-py3-none-any.whl", "uppercut-rawvideo-decoder @ https://github.com/uppercut-labs/py-kit/releases/download/uppercut-rawvideo-decoder%401.0.0/uppercut_rawvideo_decoder-1.0.0-py3-none-any.whl"]
# ///
"""Designed thumbnails with titles for A/B testing, gated on portrait, words and object.

Usage:
  thumbnail.py frames VIDEO --cuts cut/edl.json [--every 2] --out DIR     contact sheets of the faces the cut uses
  thumbnail.py frames VIDEO --range A B --every 0.25 --out DIR
  thumbnail.py frames VIDEO --grab T --out frame.png                      one picked frame
  thumbnail.py render spec.json [--out DIR]                               every option, gated, plus a phone-size sheet
--crop w:h:x:y (or the brand's thumbnail.crop) frames the presenter.

Spec: {"brand": "brand.json", "options": [OPTION, ...]} with paths relative to the spec. An option:
  id, title                 the title to test with this picture
  headline                  lines, 4 words at most in total; drawn from text, never generated
  headline_size/left/top    optional; the size fits the free column by itself
  portrait, portrait_face   a cut-out PNG and its face box [x0, y0, x1, y1] in the PNG's own pixels
  portrait_side             right (default) or left; face_height (0.5 of the frame) and face_top (110)
  object                    one thing that shows the idea: {"image": "logo.png"} or {"text": "SKILL.md",
                            "lines": [...]}; "box": [x, y, width]
  background                an image or a colour; brightness (0.62) and blur (2) apply to an image
  layout: "lineup"          instead of a portrait: people [{image, head, head_height, center, top, glow, z}] in a row
                            over one word (headline_width 1000, baseline 620)
Brand (an editbay brand profile): palette.text / background / accent, and "thumbnail": {"font": file.ttf,
"background": image, "crop": "w:h:x:y", "portraits": [reference photos of the person, for the likeness sheet]}.

Each option writes <id>.jpg (1280x720, under 2 MB), <id>.png (2560x1440), <id>.checks.json and, with reference photos,
<id>.likeness.jpg. The set writes sheet.jpg (phone sizes) and manifest.json, which review_page.py build reads.
Exit 1 names every failed gate with its measured value. A LOOK line is a place in a cut-out to open at full size: a hole
where a held object was dropped, or a side the photo's edge cut straight. A gap between an arm and the body is one too, and fine.
"""
import argparse, json, subprocess, sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from output_path import output_path


W, H, S = 1280, 720, 2
BADGE = (1096, 624, 1280, 720)  # the video platform's duration badge covers this corner
MARGIN, MAX_WORDS, MIN_CAP, MIN_OPTIONS = 24, 4, 0.14, 3
MIN_FACE, MIN_SOURCE_FACE, MAX_BYTES = 0.35, 180, 2_000_000
FONTS = ("arialbd.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf", "DejaVuSans-Bold.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf")


def font(path, size):
    for candidate in ([path] if path else FONTS):
        try:
            return ImageFont.truetype(str(candidate), size)
        except OSError:
            if path:
                raise SystemExit(f"thumbnail: cannot open the brand font {path}")
    return ImageFont.load_default(size)


def luminance(rgb):
    def channel(c):
        c /= 255
        return c / 12.92 if c <= .03928 else ((c + .055) / 1.055) ** 2.4
    r, g, b = rgb[:3]
    return .2126 * channel(r) + .7152 * channel(g) + .0722 * channel(b)


def contrast(ink, behind):
    """WCAG ratio of the ink against the part of the background closest to it (its brightest or darkest tenth)."""
    raw = behind.resize((64, 24)).convert("RGB").tobytes()
    px = sorted(luminance(raw[i:i + 3]) for i in range(0, len(raw), 3))
    top = luminance(ink)
    other = px[int(len(px) * .9)] if top > .4 else px[int(len(px) * .1)]
    hi, lo = max(top, other), min(top, other)
    return round((hi + .05) / (lo + .05), 2)


def overlap(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def inside(box, margin=0):
    return box[0] >= margin and box[1] >= 0 and box[2] <= W - margin and box[3] <= H


def scaled(values):
    return [round(v * S) for v in values]


class Brand:
    def __init__(self, path):
        self.root = path.parent if path else Path()
        data = json.loads(path.read_text(encoding="utf-8")) if path else {}
        palette, extra = data.get("palette", {}), data.get("thumbnail", {})
        self.ink = palette.get("text") or "#f6f3ec"
        self.dark = palette.get("background") or "#0e1014"
        self.accent = palette.get("accent") or "#ff8428"
        self.font = self.root / extra["font"] if extra.get("font") else None
        self.background = self.root / extra["background"] if extra.get("background") else None
        self.crop = extra.get("crop")
        self.portraits = [self.root / p for p in extra.get("portraits", [])]


def backdrop(option, brand, root):
    value = option.get("background")
    image = root / value if value and not value.startswith("#") else (None if value else brand.background)
    if not image:
        return Image.new("RGBA", (W * S, H * S), value or brand.dark)
    with Image.open(image) as opened:
        im = ImageOps.fit(opened.convert("RGB"), (W * S, H * S), Image.LANCZOS)
    im = im.filter(ImageFilter.GaussianBlur(option.get("blur", 2) * S))
    return ImageEnhance.Brightness(im).enhance(option.get("brightness", .62)).convert("RGBA")


def paste(canvas, layer, xy):
    """Composite a layer that may hang off any edge."""
    full = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    full.paste(layer, (round(xy[0]), round(xy[1])))
    canvas.alpha_composite(full)


def glow(canvas, cutout, xy, colour, radius):
    pad = radius * 3
    alpha = Image.new("L", (cutout.width + 2 * pad, cutout.height + 2 * pad), 0)
    alpha.paste(cutout.getchannel("A"), (pad, pad))
    halo = Image.new("RGBA", alpha.size, colour)
    halo.putalpha(alpha.filter(ImageFilter.GaussianBlur(radius)).point(lambda v: min(255, int(v * 1.2))))
    paste(canvas, halo, (xy[0] - pad, xy[1] - pad))


def open_cutout(path):
    with Image.open(path) as opened:
        im = opened.convert("RGBA")
    alpha = im.getchannel("A")
    cut_out = alpha.getextrema()[0] < 16
    box = alpha.point(lambda v: 255 if v > 12 else 0).getbbox() or (0, 0, *im.size)
    return im.crop(box), box, alpha if cut_out else None


def cutout_looks(alpha, name, left, top, k, bottom):
    """The places in a cut-out to open at full size, in canvas pixels, that show above bottom. The cut-out's corner lands at
    left, top at scale k. The holes and the cut sides are found by uppercut-alpha-matte."""
    from uppercut_alpha_matte import cutout_defects
    import numpy as np

    found = []
    for d in cutout_defects(np.asarray(alpha)):
        x0, y0, x1, y1 = (round(o + v * k) for o, v in zip((left, top, left, top), d.box))
        if x1 <= 0 or x0 >= W or y1 <= 0 or y0 >= bottom:
            continue
        if d.kind == "hole":
            found.append(f"{name}: a hole in the cut-out near ({(x0 + x1) // 2}, {(y0 + y1) // 2}); fill it or pick another frame "
                         "unless the background belongs there")
        else:
            where = f"y={y0}" if d.side == "top" else f"x={x0} from y={max(0, y0)}"
            found.append(f"{name}: the {d.side} side is cut straight at {where}; hide it behind the next person or the frame's edge, "
                         "or use a wider source")
    return found


def place_portrait(canvas, option, brand, root, checks):
    """Draw the presenter with the face at the asked size and return its box on the canvas."""
    path = root / option["portrait"]
    cutout, (left, top, _, _), alpha = open_cutout(path)
    cut_out = alpha is not None
    checks["portrait_cut_out"] = {"value": "transparent background" if cut_out else
                                  f"opaque: hyperframes remove-background {path} -o {path.with_suffix('')}-cut.png",
                                  "pass": cut_out}
    if not option.get("portrait_face"):
        with Image.open(path) as im:
            checks["portrait_face_size"] = {"value": f"add portrait_face [x0,y0,x1,y1] in the {im.width}x{im.height} "
                                            "pixels of the portrait", "pass": False}
        return None
    x0, y0, x1, y1 = option["portrait_face"]
    wanted = option.get("face_height", .5) * H
    k = wanted / (y1 - y0)
    centre = 960 if option.get("portrait_side", "right") == "right" else 320
    px = centre - ((x0 + x1) / 2 - left) * k
    py = option.get("face_top", 110) - (y0 - top) * k
    figure = cutout.resize((round(cutout.width * k * S), round(cutout.height * k * S)), Image.LANCZOS)
    glow(canvas, figure, (px * S, py * S), brand.accent, 14 * S)
    paste(canvas, figure, (px * S, py * S))
    face = [px + (x0 - left) * k, py + (y0 - top) * k, px + (x1 - left) * k, py + (y1 - top) * k]
    looks = cutout_looks(alpha, path.name, px - left * k, py - top * k, k, H) if cut_out else []
    checks["cut_out_edges"] = {"value": "clean" if not looks else "look at these", "look": looks, "pass": True}
    checks["portrait_face_size"] = {"value": f"{wanted / H:.0%} of the frame", "pass": wanted / H >= MIN_FACE}
    checks["portrait_face_in_frame"] = {"value": [round(v) for v in face], "pass": inside(face)}
    checks["portrait_source_pixels"] = {"value": f"face is {y1 - y0} px tall in the source; needs {MIN_SOURCE_FACE}",
                                        "pass": y1 - y0 >= MIN_SOURCE_FACE}
    return face


def draw_text(canvas, lines, boxes, face_font, ink):
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    pen = ImageDraw.Draw(shadow)
    for line, (x, y, _, _) in zip(lines, boxes):
        pen.text((x * S, (y + 8) * S), line, font=face_font, fill=(0, 0, 0, 200), anchor="lt")
    canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(8 * S)))
    pen = ImageDraw.Draw(canvas)
    for line, (x, y, _, _) in zip(lines, boxes):
        pen.text((x * S, y * S), line, font=face_font, fill=ink, anchor="lt")


def measure(face_font, line):
    """Ink width and height of a line in canvas pixels."""
    left, top, right, bottom = face_font.getbbox(line, anchor="lt")
    return (right - left) / S, (bottom - top) / S


def headline_layout(option, brand, lines, face):
    left = option.get("headline_left")
    if left is None:
        left = 56 if not face or option.get("portrait_side", "right") == "right" else round(face[2]) + 32
    if face and option.get("portrait_side", "right") == "right":
        room = face[0] - left - 32
    else:
        room = W - left - 56
    size = option.get("headline_size")
    if not size:
        size = 190
        while size > 40 and max(measure(font(brand.font, size * S), l)[0] for l in lines) > room:
            size -= 4
    face_font = font(brand.font, size * S)
    cap = measure(face_font, "H")[1]
    boxes, y = [], option.get("headline_top", 64)
    for line in lines:
        width, height = measure(face_font, line)
        boxes.append([left, y, left + width, y + max(height, cap)])
        y += max(height, cap) + cap * .22
    return face_font, boxes, cap


def place_object(canvas, spec, brand, under):
    if "image" not in spec and "text" not in spec:
        raise SystemExit("thumbnail: object needs \"image\" or \"text\"")
    x, y, width = spec.get("box") or [56, round(under + 32), 520]
    if "image" in spec:
        with Image.open(spec["image"]) as opened:
            item = opened.convert("RGBA")
        height = width * item.height / item.width
        height_room = H - y - 40
        if not spec.get("box") and height > height_room > 0:
            width, height = width * height_room / height, height_room
        paste(canvas, item.resize((max(round(width * S), 1), max(round(height * S), 1)), Image.LANCZOS), (x * S, y * S))
        return [x, y, x + width, y + height]
    lines = [spec["text"], *spec.get("lines", [])]
    sizes = [64] + [40] * (len(lines) - 1)
    fonts = []
    for line, size in zip(lines, sizes):
        while size > 20 and measure(font(brand.font, size * S), line)[0] > width - 56:
            size -= 2
        fonts.append(font(brand.font, size * S))
    heights = [measure(f, "Hg")[1] for f in fonts]
    height = sum(h + 18 for h in heights) + 38
    pen = ImageDraw.Draw(canvas)
    pen.rounded_rectangle(scaled([x, y, x + width, y + height]), radius=22 * S, fill="#f6f3ec")
    cursor = y + 26
    for line, face_font, h in zip(lines, fonts, heights):
        pen.text(((x + 28) * S, cursor * S), line, font=face_font, fill="#0a0a0c", anchor="lt")
        cursor += h + 18
    return [x, y, x + width, y + height]


def render_portrait(option, brand, root):
    checks, canvas = {}, backdrop(option, brand, root)
    face = place_portrait(canvas, option, brand, root, checks) if option.get("portrait") else None
    lines = [str(l).upper() for l in option.get("headline", [])]
    if not lines:
        raise SystemExit(f"thumbnail: option {option['id']!r} needs headline lines")
    face_font, boxes, cap = headline_layout(option, brand, lines, face)
    behind = canvas.copy()
    obj = None
    if option.get("object"):
        spec = dict(option["object"])
        if "image" in spec:
            spec["image"] = root / spec["image"]
        obj = place_object(canvas, spec, brand, boxes[-1][3])
    draw_text(canvas, lines, boxes, face_font, brand.ink)
    words = sum(len(l.split()) for l in lines)
    ratios = [contrast(Image.new("RGB", (1, 1), brand.ink).getpixel((0, 0)),
                       behind.crop(scaled([max(0, b[0]), max(0, b[1]), min(W, b[2]), min(H, b[3])])))
              for b in boxes if min(W, b[2]) > max(0, b[0]) and min(H, b[3]) > max(0, b[1])] or [0]
    checks.update({
        "headline_words": {"value": f"{words} words; at most {MAX_WORDS}", "pass": words <= MAX_WORDS},
        "headline_cap_height": {"value": f"{cap / H:.1%} of the frame; at least {MIN_CAP:.0%}", "pass": cap / H >= MIN_CAP},
        "headline_inside_frame": {"value": [[round(v) for v in b] for b in boxes], "pass": all(inside(b, MARGIN) for b in boxes)},
        "headline_contrast": {"value": f"{min(ratios)}:1; at least 4.5:1", "pass": min(ratios) >= 4.5},
        "headline_clear_of_face": {"value": "clear", "pass": not face or all(not overlap(b, face) for b in boxes)},
        "duration_badge_clear": {"value": BADGE, "pass": all(not overlap(b, BADGE) for b in boxes + ([obj] if obj else []))},
    })
    if obj:
        checks["object_inside_frame"] = {"value": [round(v) for v in obj], "pass": inside(obj)}
        checks["object_clear_of_face_and_words"] = {
            "value": "clear", "pass": (not face or not overlap(obj, face)) and all(not overlap(b, obj) for b in boxes)}
    return canvas, checks, face


def render_lineup(option, brand, root):
    canvas = backdrop(option, brand, root)
    baseline = option.get("baseline", 620)
    faces, opaque, looks = [], [], []
    for p in sorted(option["people"], key=lambda p: p.get("z", 0)):
        cutout, (left, top, _, _), alpha = open_cutout(root / p["image"])
        x0, y0, x1, y1 = p["head"]
        k = p["head_height"] / (y1 - y0)
        px = p["center"] - ((x0 + x1) / 2 - left) * k
        py = p["top"] - (y0 - top) * k
        figure = cutout.resize((round(cutout.width * k * S), round(cutout.height * k * S)), Image.LANCZOS)
        glow(canvas, figure, (px * S, py * S), p.get("glow", brand.accent), 10 * S)
        paste(canvas, figure, (px * S, py * S))
        faces.append([px + (x0 - left) * k, p["top"], px + (x1 - left) * k, p["top"] + p["head_height"]])
        if alpha is None:
            opaque.append(f"{p['image']} has no transparent background")
        else:
            looks += cutout_looks(alpha, p["image"], px - left * k, py - top * k, k, baseline)
    word = " ".join(option["headline"]).upper()
    size = 300
    while size > 40 and measure(font(brand.font, size * S), word)[0] > option.get("headline_width", 1000):
        size -= 4
    face_font = font(brand.font, size * S)
    width, height = measure(face_font, word)
    box = [(W - width) / 2, baseline - height, (W + width) / 2, baseline]
    fade = Image.new("L", (1, H * S), 0)
    fade.putdata([int(235 * max(0, min(1, (y / S - H * .5) / (H * .4)))) for y in range(H * S)])
    shade = Image.new("RGBA", canvas.size, (5, 5, 7, 0))
    shade.putalpha(fade.resize(canvas.size))
    canvas.alpha_composite(shade)
    draw_text(canvas, [word], [box], face_font, brand.ink)
    ordered = sorted(faces)
    checks = {
        "headline_words": {"value": f"{len(word.split())} words; at most {MAX_WORDS}", "pass": len(word.split()) <= MAX_WORDS},
        "headline_cap_height": {"value": f"{height / H:.1%}; at least {MIN_CAP:.0%}", "pass": height / H >= MIN_CAP},
        "headline_inside_frame": {"value": [round(v) for v in box], "pass": inside(box, MARGIN)},
        "headline_clear_of_face": {"value": "clear", "pass": all(not overlap(box, f) for f in faces)},
        "duration_badge_clear": {"value": BADGE, "pass": not overlap(box, BADGE)},
        "faces_inside_frame": {"value": [[round(v) for v in f] for f in faces], "pass": all(inside(f) for f in faces)},
        "faces_apart": {"value": "apart", "pass": all(a[2] <= b[0] for a, b in zip(ordered, ordered[1:]))},
        "portrait_cut_out": {"value": opaque or "all cut out", "pass": not opaque},
        "cut_out_edges": {"value": "clean" if not looks else "look at these", "look": looks, "pass": True},
    }
    return canvas, checks, None


def likeness_sheet(master, face, references, path):
    """The face as composed beside the reference photos, at the same height, for the eye to compare."""
    pad = (face[2] - face[0]) * .2
    crops = [master.crop(scaled([max(0, face[0] - pad), max(0, face[1] - pad), min(W, face[2] + pad), min(H, face[3] + pad)]))]
    for reference in references:
        with Image.open(reference) as opened:
            crops.append(ImageOps.exif_transpose(opened).convert("RGB"))
    crops = [ImageOps.contain(c.convert("RGB"), (900, 640)) for c in crops]
    sheet = Image.new("RGB", (sum(c.width + 24 for c in crops), 664), "white")
    x = 12
    for c in crops:
        sheet.paste(c, (x, 12))
        x += c.width + 24
    sheet.save(path, quality=90)


def render(a):
    spec_path = Path(a.spec).resolve()
    spec, root = json.loads(spec_path.read_text(encoding="utf-8")), spec_path.parent
    brand = Brand(root / spec["brand"] if spec.get("brand") else None)
    out = Path(a.out).resolve() if a.out else root / "out"
    listing = out / "manifest.json"
    if listing.exists() and any("sha256" in e for e in json.loads(listing.read_text(encoding="utf-8"))):
        raise SystemExit(f"thumbnail: {out} holds a delivery manifest; render into its own folder: "
                         f"--out {out.parent / 'thumbs' / 'out'}")
    out.mkdir(parents=True, exist_ok=True)
    options = spec["options"]
    problems, listed, thumbs = [], [], []
    if len(options) < MIN_OPTIONS:
        problems.append(f"{len(options)} options; make at least {MIN_OPTIONS} so there is something to test")
    for key in ("id", "title"):
        values = [str(o.get(key, "")).strip() for o in options]
        if len(set(filter(None, values))) < len([v for v in values if v]):
            problems.append(f"two options share a {key}")
    for option in options:
        name = option["id"]
        title = str(option.get("title", "")).strip()
        if not title:
            problems.append(f"{name}: no title")
        elif len(title) > 100:
            problems.append(f"{name}: title is {len(title)} characters; at most 100")
        draw = render_lineup if option.get("layout") == "lineup" else render_portrait
        canvas, checks, face = draw(option, brand, root)
        flat = canvas.convert("RGB")
        flat.save(out / f"{name}.png")
        upload = out / f"{name}.jpg"
        small = flat.resize((W, H), Image.LANCZOS)
        for quality in (94, 90, 85, 80, 72):
            small.save(upload, "JPEG", quality=quality, optimize=True)
            if upload.stat().st_size <= MAX_BYTES:
                break
        checks["upload_size"] = {"value": f"{W}x{H}, {upload.stat().st_size} bytes",
                                 "pass": upload.stat().st_size <= MAX_BYTES}
        (out / f"{name}.checks.json").write_text(json.dumps(checks, indent=1), encoding="utf-8")
        failed = [f"{name}: {k}: {v['value']}" for k, v in checks.items() if not v["pass"]]
        problems += failed
        print(f"{name}: {upload}  {'FAIL' if failed else 'PASS'}")
        for line in checks.get("cut_out_edges", {}).get("look", []):
            print(f"  LOOK {line}")
        if face and brand.portraits:
            likeness_sheet(flat, face, brand.portraits, out / f"{name}.likeness.jpg")
            print(f"  compare the face before offering it: {out / f'{name}.likeness.jpg'}")
        listed.append({"variant": name, "file": upload.name, "title": title})
        thumbs.append((small, title))
    sheet = Image.new("RGB", (900, 24 + 226 * len(thumbs)), (15, 15, 15))
    pen = ImageDraw.Draw(sheet)
    for i, (small, title) in enumerate(thumbs):
        y = 12 + i * 226
        sheet.paste(small.resize((360, 202), Image.LANCZOS), (12, y))
        sheet.paste(small.resize((168, 94), Image.LANCZOS), (388, y))
        pen.text((572, y + 8), f"{listed[i]['variant']}: {title[:44]}", font=font(None, 16), fill="white")
    sheet.save(out / "sheet.jpg", quality=90)
    listing.write_text(json.dumps(listed, indent=1, ensure_ascii=False), encoding="utf-8")
    for p in problems:
        print("FAIL", p)
    print(f"{'FAIL' if problems else 'PASS'}: {len(options)} options; phone sizes in {out / 'sheet.jpg'}")
    return 1 if problems else 0


def grab(video, t, crop, dst):
    from ffpin import FFMPEG  # only frame picking needs ffmpeg
    argv = [FFMPEG, "-nostdin", "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", video, "-frames:v", "1"]
    subprocess.run([*argv, *(["-vf", f"crop={crop}"] if crop else []), "-q:v", "3", str(dst)], check=True)
    if not Path(dst).exists():
        raise SystemExit(f"thumbnail: no frame at {t} s of {video}")


def frames(a):
    crop = a.crop or (Brand(Path(a.brand).resolve()).crop if a.brand else None)
    if a.grab is not None:
        grab(a.video, a.grab, crop, a.out)
        print(a.out)
        return 0
    if a.range:
        spans = [a.range]
    elif a.cuts:
        data = json.loads(Path(a.cuts).read_text(encoding="utf-8"))
        spans = [(s["in"], s["out"]) for s in data.get("keep", data.get("segments", [])) if "in" in s]
    else:
        raise SystemExit("thumbnail: give --cuts, --range or --grab")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    times = []
    for start, end in spans:
        t = start
        while t < end - 1e-6:
            times.append(round(t, 2))
            t += a.every
    files = []
    for t in times:  # one seek at a time: a long take and a small machine
        files.append(out / f"{t:08.2f}.jpg")
        grab(a.video, t, crop, files[-1])
    cols, rows, tw = 6, 6, 260
    label = font(None, 18)
    for n in range(0, len(files), cols * rows):
        tiles = []
        for f in files[n:n + cols * rows]:
            with Image.open(f) as im:
                tiles.append((ImageOps.contain(im.convert("RGB"), (tw, tw)), f.stem.lstrip("0") or "0"))
        th = max(t.height for t, _ in tiles)
        sheet = Image.new("RGB", (cols * tw, th * ((len(tiles) + cols - 1) // cols)), "white")
        pen = ImageDraw.Draw(sheet)
        for i, (tile, stamp) in enumerate(tiles):
            x, y = (i % cols) * tw, (i // cols) * th
            sheet.paste(tile, (x, y))
            pen.text((x + 4, y + 4), stamp, font=label, fill=(255, 255, 0), stroke_width=2, stroke_fill="black")
        sheet.save(out / f"sheet-{n // (cols * rows) + 1}.jpg", quality=88)
    print(f"{len(files)} frames and their sheets in {out}")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("frames"); f.add_argument("video"); f.add_argument("--cuts"); f.add_argument("--range", nargs=2, type=float)
    f.add_argument("--grab", type=float); f.add_argument("--every", type=float, default=2.0); f.add_argument("--crop")
    f.add_argument("--brand"); f.add_argument("--out", type=output_path, required=True)
    r = sub.add_parser("render"); r.add_argument("spec"); r.add_argument("--out", type=output_path)
    a = ap.parse_args()
    return frames(a) if a.cmd == "frames" else render(a)


if __name__ == "__main__":
    sys.exit(main())
