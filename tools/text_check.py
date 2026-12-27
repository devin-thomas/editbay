#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["uppercut-caption-groups>=1.1.0", "playwright>=1.45"]
# ///
"""Text a viewer can read: big enough, up long enough, uncrossed, inside the platform's safe zone and in the brand's look.

Why: a run (2026-09-26) shipped 18-26 px body text against a brand minimum of 36 px and passed an eyeball check. Then
reviewers of three shorts in a row found 9 blocking faults after every gate was clean; 8 were text up too briefly (0.55
to 0.75 s) or something moving across a line being read. All of it can be measured from the composition before a render.

Usage:
  text_check.py hf/ --brand BRAND.json [--min 36] [--profile shorts] [--beats beats/beats.resolved.json] [--json qa/text.json]
  text_check.py hf/ --brand BRAND.json --dwell           also play the timeline and time every line
  text_check.py hf/ --dwell --fix [--beats beats/beats.json]
                                                         write the times that fix it into the composition (and the beat
                                                         sheet, so the next scaffold keeps them), then measure again
Loads hf/index.html and the compositions it mounts in headless Chrome at the canvas size (text_page.py). Without --dwell
the timeline does not run: every element sits in its resting state (web fonts load when online, so line breaks match).
  size    font size (times any resting scale; SVG text times its on-screen scale) below the minimum: error
  broken  a word that wraps onto two lines (a long label in a narrow box): error
  zone    text outside the delivery profile's safe zone, or under its button rail (safe_zone.py): error
  label   a small uppercase, letter-spaced, monospace or number-only line right above a heading: error
  brand   a colour or font the brand file does not have (greys, and shades of a brand colour, belong to every brand;
          colours taken from the footage go in palette.effects): error
  name    a name in the brand's creator.never_use_names: error
  source  with --beats, a number or name whose cue's source does not say it (beats_check.py's rule, read from the page,
          so custom scenes count too): error
  script  Arabic or Hebrew text without its direction, letters split into separate boxes (they stop joining), or a
          character no font on this machine draws: error
  widow   a heading ending in a one-word line; slogan: a heading of clipped sentences: warnings
--dwell seeks the timeline every 0.05 s and measures each block of text (text_dwell.py holds the arithmetic):
  dwell   how long it can be read: fully visible (opacity over 0.7, in frame, nothing over it), and no faster than its
          letters arrive when it is typed or built word by word. It needs 0.3 s a word and never under 1 s; a caption
          follows the voice and needs 1 s, and so does a line of code in a listing; a data-flash hit of one to three words needs 0.2 s: error, with the start and
          end that give it the time. A counter ("3 of 6 songs") is one line whose number changes.
  crossed an element that moves across the text for 0.2 s or more while it is readable: error, with the time that clears it
Fixes keep to the room there is: hold until the next text in that place, come in up to 1 s earlier, then start the next
one later when it has time to spare. Short captions join a neighbour. What does not fit is printed with the number of words
that would.
Minimum size: --min, else the portrait brand's type_scale_px_1080p.min_phone_readable (min_phone_readable_9x16 when present)
or the landscape brand's type_scale_px_1920x1080.min_readable, scaled the way hf_scaffold scales type; default 36.
data-decorative text (a texture made of letters) has no size or read time. Exit 1 on any error.
"""
import argparse, json, math, os, pathlib, re

import beats_check, safe_zone, text_dwell, text_page
from hf_project import index_of
from output_path import output_path

LINE_BOX = 8  # px of empty line height around the letters


def parse_colour(text):
    m = re.match(r"rgba?\(([^)]+)\)", text)
    if m:
        return tuple(float(v) for v in re.split(r"[,/\s]+", m.group(1).strip())[:3])
    m = re.match(r"color\(srgb ([\d.e-]+) ([\d.e-]+) ([\d.e-]+)", text)
    return tuple(255 * float(v) for v in m.groups()) if m else None


def hex_colour(text):
    h = text.strip().lstrip("#")
    h = "".join(c * 2 for c in h) if len(h) in (3, 4) else h
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) if re.fullmatch(r"[0-9a-fA-F]{6,8}", h) else None


def hue(rgb):
    hi, lo = max(rgb), min(rgb)
    if hi - lo < 1e-6:
        return None
    r, g, b = rgb
    h = (g - b) / (hi - lo) % 6 if hi == r else (b - r) / (hi - lo) + 2 if hi == g else (r - g) / (hi - lo) + 4
    return h * 60


def brand_colours(brand):
    values, stack = [], [brand.get("palette") or {}, brand.get("background") or {}]
    while stack:
        v = stack.pop()
        if isinstance(v, dict):
            stack += list(v.values())
        elif isinstance(v, list):
            stack += v
        elif isinstance(v, str) and hex_colour(v):
            values.append(hex_colour(v))
    return values


def in_palette(rgb, palette):
    """A brand colour, a shade or tint of one, or a grey."""
    if max(rgb) - min(rgb) <= 16:
        return True
    for p in palette:
        if math.dist(rgb, p) <= 24:
            return True
        if max(p) - min(p) > 24:
            apart = abs(hue(rgb) - hue(p)) % 360
            if min(apart, 360 - apart) <= 8:
                return True
    return False


def find_labels(items):
    """Small decorative lines set right above a heading: [(label, heading)]."""
    found, shown = [], [i for i in items if i["box"] and not i["caption"]]
    for a in shown:
        small = (a["upper"] or a["tracking"] >= 0.04 or re.search(r"mono", a["family"].split(",")[0], re.I)
                 or re.fullmatch(r"(?:step|part)?\s*\d{1,3}\W*", a["text"], re.I))
        if not small or len(a["text"].split()) > 6:
            continue
        for b in shown:
            gap = b["box"][1] - a["box"][3]
            across = min(a["box"][2], b["box"][2]) - max(a["box"][0], b["box"][0])
            if (b is not a and b["size"] >= 1.35 * a["size"] and a["clip"] == b["clip"] and a["box"][1] < b["box"][1]
                    and -0.35 * b["size"] <= gap <= 0.9 * b["size"] and across > 0):
                found.append((a, b))
                break
    return found


def check_look(res, min_px, zone):
    items = res["items"]
    errors = [{"check": "size", **it, "what": f"{it['size']:g}px"} for it in items if not it["decorative"] and it["size"] < min_px - 0.05]
    errors += [{"check": "broken", **it, "what": "word split across lines: " + ", ".join(it["broken"])} for it in items if it["broken"]]
    errors += [{"check": "label", **a, "what": f"a label above \"{b['text'][:30]}\"; write it into the heading, or remove it"} for a, b in find_labels(items)]
    for it in items:
        if it["rtl"] and it["direction"] != "rtl":
            errors.append({"check": "script", **it, "what": "right-to-left text runs left to right; add dir=\"auto\""})
        if it["split"]:
            errors.append({"check": "script", **it, "what": "joined letters are in separate boxes; animate whole words"})
        if it["lacks"]:
            errors.append({"check": "script", **it, "what": "no font draws " + " ".join(it["lacks"][:5]) + "; add a font that has them"})
        off = zone.outside(it["box"], LINE_BOX) if zone and it["box"] and not it["decorative"] else ""
        if off:
            errors.append({"check": "zone", **it, "what": off + "; " + into_zone(it, zone)})
    return errors


def into_zone(item, zone):
    """The move that brings a text inside the safe zone, as the CSS that makes it. When a text lies outside, its time is not the fault."""
    x0, y0, x1, y1 = item["box"]
    left, top, right, foot = zone.box[0], zone.box[1], zone.right_at(y1), zone.box[3]
    if x1 - x0 > right - left + 2 * LINE_BOX or y1 - y0 > foot - top + 2 * LINE_BOX:
        return f"it is larger than the zone ({right - left:.0f}x{foot - top:.0f} px): shorten it, or set it smaller"
    dx = math.ceil(max(0, left - x0)) - math.ceil(max(0, x1 - right))
    dy = math.ceil(max(0, top - y0)) - math.ceil(max(0, y1 - foot))
    moves = [f"{abs(d)} px {word}" for d, word in ((dx, "right" if dx > 0 else "left"), (dy, "down" if dy > 0 else "up")) if d]
    ident = re.match(r"#[\w-]+", item["path"])
    target = ".cap-line" if item.get("caption") else ident.group(0) if ident else item["path"]
    css = f"{target} {{ translate: {dx}px {dy}px; }}"
    return (f"move it {' and '.join(moves)}: give its cue another zone in the beat sheet, or put \"{css}\" in beats/scenes.css and build again "
            "with hf_scaffold.py --extra-css beats/scenes.css")


def check_brand(res, brand):
    items, errors, creator = res["items"], [], brand.get("creator") or {}
    for name in creator.get("never_use_names") or []:
        for it in items:
            if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", it["text"], re.I):
                use = f"; use \"{creator['on_screen_name']}\"" if creator.get("on_screen_name") else ""
                errors.append({"check": "name", **it, "what": f"shows \"{name}\"{use}"})
    palette, strange = brand_colours(brand), {}
    for c in res["colours"] if palette else []:
        rgb = parse_colour(c["colour"])
        if rgb and not in_palette(rgb, palette):
            strange.setdefault("#%02x%02x%02x" % tuple(round(v) for v in rgb), []).append(c)
    for colour, uses in strange.items():
        errors.append({"check": "brand", "path": uses[0]["path"], "text": f"{len(uses)} use(s)", "what": f"{uses[0]['what']} colour {colour} is not the brand's"})
    families = [f["family"].lower() for f in (brand.get("fonts") or {}).values() if isinstance(f, dict) and f.get("family")]
    strange = {}
    for it in items if families else []:
        used = it["family"].split(",")[0].strip("\"' ").lower()
        if not any(used.startswith(f) or f.startswith(used) for f in families):
            strange.setdefault(used, []).append(it)
    for used, its in strange.items():
        errors.append({"check": "brand", "path": its[0]["path"], "text": its[0]["text"], "what": f"font {used} is not the brand's ({', '.join(families)})"})
    return errors


def check_sources(items, sheet, brand):
    cues, errors, groups = {c["id"]: c for c in sheet["cues"]}, [], {}
    every = [s for c in sheet["cues"] for s in beats_check.cue_sources(c, sheet)[0]] + [
        s for s in (sheet.get("sources") or {}).values() if s.get("says")]
    own = [(brand.get("creator") or {}).get("on_screen_name"), brand.get("name")]
    for it in items:
        cue = next((i for i in it["ids"] if i in cues), "")
        if not it["caption"] and cues.get(cue, {}).get("kind") != "word-highlight":
            groups.setdefault((cue, it["path"]), []).append(it)
    registry = beats_check.registry_names()
    for (cue, _), its in groups.items():
        sources = beats_check.cue_sources(cues[cue], sheet)[0] if cue else every
        for what, why in beats_check.check_facts([" ".join(i["text"] for i in its)], sources, registry, own):
            errors.append({"check": "source", **its[0], "what": f"\"{what}\": {why}"})
    for claim in sheet.get("retired_claims") or []:
        errors += [{"check": "source", **it, "what": f"still shows the retired claim \"{claim}\""} for it in items if claim.lower() in it["text"].lower()]
    return errors


def minimum_size(asked, brand_path, brand, W, H):
    k = H / 1080 if W >= H else W / 1080
    if asked is not None:
        return asked, "--min", k
    phone, landscape = brand.get("type_scale_px_1080p") or {}, brand.get("type_scale_px_1920x1080") or {}
    choices = [(landscape, "min_readable")] if W >= H else [(phone, "min_phone_readable_9x16")]
    for scale, key in choices + [(phone, "min_phone_readable")]:
        if key in scale:
            return round(float(scale[key]) * k, 1), f"brand {os.path.basename(brand_path)} {key}", k
    return round(36.0 * k, 1), "default", k


def play_and_fix(chrome, index, size, fps, fix, beats):
    """(texts, findings, changes). Each round of fixes is measured again; a round that clears nothing is taken back."""
    project = pathlib.Path(index).resolve().parent
    texts, found, moves = text_dwell.judge(*text_page.play(chrome, index, size))
    changes = []
    for _ in range(4 if fix else 0):
        if not found:
            break
        duration = float(re.search(r'data-duration=["\']([\d.]+)', re.search(r"<[^>]*\bdata-composition-id=[^>]*>", text_page.read(index)).group(0)).group(1))
        before = {p: p.read_bytes() for p in [*project.glob("*.html"), *project.glob("compositions/*.html"), *([pathlib.Path(beats)] if beats else [])]}
        wrote = text_dwell.write(str(project), texts, found, moves, duration, fps, beats)
        now = text_dwell.judge(*text_page.play(chrome, index, size)) if wrote else (texts, found, moves)
        if len(now[1]) >= len(found):
            for path, content in before.items():
                path.write_bytes(content)
            break
        texts, found, moves = now
        changes += wrote
    return texts, found, changes


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project"); ap.add_argument("--brand"); ap.add_argument("--min", type=float); ap.add_argument("--json", type=output_path)
    ap.add_argument("--profile", help="delivery profile whose safe zone applies (default: the one for this shape)")
    ap.add_argument("--config", help="read over the user's config and the project's editbay.json")
    ap.add_argument("--beats", help="the beat sheet: its sources are checked against the page")
    ap.add_argument("--dwell", action="store_true"); ap.add_argument("--fix", action="store_true")
    a = ap.parse_args()
    index = index_of(a.project)
    doc = text_page.read(index)
    W = int((re.search(r'data-width="(\d+)"', doc) or [0, 1920])[1]); H = int((re.search(r'data-height="(\d+)"', doc) or [0, 1080])[1])
    fps = float((re.search(r'data-fps="([\d.]+)"', doc) or [0, 60])[1])
    brand = json.loads(text_page.read(a.brand)) if a.brand else {}
    min_px, src, k = minimum_size(a.min, a.brand, brand, W, H)
    zone = safe_zone.load(W, H, a.profile, os.path.dirname(os.path.abspath(index)), a.config)
    texts, timing, changes = [], [], []
    with text_page.browser() as chrome:
        if a.dwell or a.fix:
            texts, timing, changes = play_and_fix(chrome, index, (W, H), fps, a.fix, a.beats)
        res = text_page.rest(chrome, index, (W, H), min_px)
    res["items"] = items = list({(it["path"], it["text"], it["size"]): it for it in res["items"]}.values())
    errors = check_look(res, min_px, None if texts else zone) + check_brand(res, brand)
    if a.beats:
        errors += check_sources(items, json.loads(text_page.read(a.beats)), brand)
    for t in texts:
        t["colour"] = [round(v) for v in parse_colour(t.pop("ink")) or (255, 255, 255)]
        for w in t["words"]:  # each colour a caption's word is held in, with its opacity
            w["inks"] = [[*(round(v) for v in parse_colour(k.split("|")[0]) or (255, 255, 255)), float(k.split("|")[1])] for k in w["inks"]]
    for t in texts:  # where the text is while it can be read, not where it rests
        off = zone.outside(t["box"], LINE_BOX)
        if off:
            errors.append({"check": "zone", "path": t["path"], "text": t["text"], "what": f"{off} at {(t['start'] + t['end']) / 2:.2f}s; {into_zone(t, zone)}"})
    warnings = [{"check": "widow", **w, "what": "one word on the last line"} for w in res["widows"]]
    warnings += [{"check": "slogan", **h, "what": "reads as a slogan; name what it is"} for h in res["headings"] if beats_check.slogan(h["text"])]
    deco = [it for it in items if it["decorative"]]
    print(f"text_check: {W}x{H}, minimum {min_px:g} px ({src} x {k:g}), safe zone {zone.name}")
    for c in changes:
        print("fixed ", c)
    for e in errors:
        print(f"ERROR {e['check']:7} {e['what']}  {e['path']}  \"{e['text'][:60]}\"")
    for f in timing:
        print(f"ERROR {f['check']:7} {text_dwell.describe(f)}")
    for w in warnings:
        print(f"WARN  {w['check']:7} {w['what']}  {w['path']}  \"{w['text'][:60]}\"")
    if deco:
        print(f"decorative (no size or read time): {len(deco)} items, smallest {min(d['size'] for d in deco):g} px")
    total = len(errors) + len(timing)
    shortest = f"; shortest text up {min(t['dwell'] for t in texts):.2f} s" if texts else ""
    print(f"{len(items)} text items{shortest}; {total} errors, {len(warnings)} warnings  {'FAIL' if total else 'PASS'}")
    if a.json:
        report = {"canvas": [W, H], "min_px": min_px, "source": src, "safe_zone": {"profile": zone.name, "box": zone.box, "rail": zone.rail},
                  "items": items, "errors": errors + timing, "warnings": warnings, "dwell": texts, "fixed": changes}
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
    raise SystemExit(1 if total else 0)


if __name__ == "__main__":
    main()
