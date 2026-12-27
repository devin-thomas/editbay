#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Pop brand logos on screen when the speaker says the brand's name.

  brand_logos.py --words words.json --project <hyperframes project dir> [options]
  brand_logos.py --words words.json --project <dir> --check     # plan only: print the cue table, write nothing
  brand_logos.py --check-screen <project dir>                   # names in boards, tables, cards and titles without a logo
  brand_logos.py --scene board.excalidraw [--out new.excalidraw]  # put each brand's logo in front of its name in a diagram
Every mode takes --extra brands-extra.json: this project's own brands or aliases on top of the registry, which stays as
it is ({"brands": [...]}; an entry with a registry id adds its aliases and replaces its other keys).

Reads word timings: a flat list of {"text","start","end"} (transcript-reconcile's final.words.json, rough-cut's
cut/words.cut.json), {"words": [...]}, or {"segments": [{"words": [[start, end, text], ...]}]}. Finds brand
mentions from the registry (skills/branded-logos/assets/brands.json, or --brands) and writes into the project:

  assets/logos/<file>.svg        the original logo files, copied byte for byte
  compositions/logos.html        a HyperFrames sub-composition (one clip per logo row)
  LOGOS.md                       every mention: shown, merged into a row, or skipped, with the reason
  logos.json                     the resolved rows, for checks and other tools

Mount the composition in the root index.html as its own track (the script prints the line to paste).

Rules it follows:
  - Multi-word names win over their parts: "Claude Code" shows the Claude Code mark, not Claude.
  - A brand pops once per --cooldown seconds; repeat mentions inside that window are skipped.
  - An alias that is also an ordinary word ("go", "make", "render"; listed in the brand's common_aliases, or
    every alias when common_word is true) shows only for brands passed to --allow; the brand's other aliases
    ("golang", "make.com") always show.
  - Names said within --gap seconds of each other stack into one row (at most --max-row logos), each logo
    entering on its own word, so "ChatGPT, Claude, Gemini" builds left to right as it is spoken.
  - The logo follows the product on screen. --shown START-END=<id> says what the picture shows; the cue table then has
    an "on screen" column, and a name said over another product is marked. When it was a slip of the tongue,
    --slip TIME=<id> shows the product that is really there, labelled "On screen: <name>", so nothing is re-recorded.
  - A row stays up --hold seconds after its last name and at least --min-dur seconds, and leaves before the
    next row enters.
  - Logos keep their shape and colors: no cropping, masks, rounding or recoloring. Each sits on a plate
    (rounded) with the brand name under it, so a viewer reads the mark and the name together.

Logo files are not shipped with editbay: trademarks and their artwork stay with their owners. The tool looks for
each registry file name in, in order: --library folders, the EDITBAY_LOGO_DIRS variable (os.pathsep-separated),
and "logo_dirs" in ~/.config/editbay/config.json or the project's editbay.json. A missing file stops the run and names the folders searched.

Measured defaults (a 1080x1920 short): ChatGPT, Claude and Gemini are
said within 5 s with up to 3.7 s between names, so --gap 4.0 stacks them into one row that builds word by word; a 150 px plate with a 30 px label
reads on a phone. The row's box comes from the delivery profile's safe zone (safe_zone.py) and the spacing closes up so
four plates fit in it.
"""
import argparse
import base64
import hashlib
import html
import json
import os
import re
import shutil
import sys
from html.parser import HTMLParser
from pathlib import Path

import editbay_config, safe_zone
from hf_project import index_of
from output_path import output_path

HERE = Path(__file__).resolve().parent
DEFAULT_BRANDS = HERE.parent / "skills" / "branded-logos" / "assets" / "brands.json"


def logo_dirs(cli_dirs):
    dirs = [Path(p) for p in (cli_dirs or [])]
    dirs += [Path(p) for p in os.environ.get("EDITBAY_LOGO_DIRS", "").split(os.pathsep) if p]
    return dirs + [Path(os.path.expanduser(p)) for p in editbay_config.load(None, ".")[0].get("logo_dirs", [])]


def load_brands(path, extra=()):
    """The registry with each project file laid over it."""
    brands = json.loads(Path(path).read_text(encoding="utf-8"))["brands"]
    for name in extra or ():
        for b in json.loads(Path(name).read_text(encoding="utf-8"))["brands"]:
            known = next((k for k, x in enumerate(brands) if x["id"] == b["id"]), None)
            if known is None:
                brands.append(b)
            else:
                old = brands[known]
                brands[known] = {**old, **b, "aliases": list(dict.fromkeys(old["aliases"] + b.get("aliases", [])))}
    return brands


def norm(s):
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def load_words(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        if "words" in data:
            data = data["words"]
        elif "segments" in data:
            data = [w for seg in data["segments"] for w in seg.get("words", [])]
    words = []
    for w in data:
        if isinstance(w, (list, tuple)):   # [start, end, text]
            words.append({"text": str(w[2]).strip(), "start": float(w[0]), "end": float(w[1])})
        else:
            words.append({"text": w.get("text", w.get("word", "")).strip(),
                          "start": float(w["start"]), "end": float(w["end"])})
    return words


def find_logo(fname, library):
    for d in library:
        p = Path(d) / fname
        if p.is_file():
            return p
    return None


def find_mentions(words, brands):
    """Longest alias first, left to right; a word belongs to at most one mention."""
    aliases = []
    for b in brands:
        for a in b["aliases"]:
            toks = [norm(t) for t in (a.split() if isinstance(a, str) else a)]
            common = b.get("common_word") is True or a in b.get("common_aliases", [])
            aliases.append((len(toks), toks, b, common))
    aliases.sort(key=lambda x: -x[0])
    toks = [norm(w["text"]) for w in words]
    out, i = [], 0
    while i < len(words):
        for n, a, b, common in aliases:
            if toks[i:i + n] == a:
                out.append({"brand": b, "i": i, "n": n, "common": common, "start": words[i]["start"],
                            "end": words[i + n - 1]["end"],
                            "said": " ".join(w["text"] for w in words[i:i + n]).strip(".,?!;:")})
                i += n
                break
        else:
            i += 1
    return out


def context(words, m, k=4):
    return " ".join(w["text"] for w in words[max(0, m["i"] - k):m["i"] + m["n"] + k])


def plan_rows(words, mentions, a, dur):
    skips = [s.lower() for s in a.skip]
    last_shown, rows, log = {}, [], []
    for m in mentions:
        bid = m["brand"]["id"]
        ctx = context(words, m)
        if any(s in ctx.lower() for s in skips):
            log.append((m, "skipped: --skip phrase"))
            continue
        if any(lo <= m["start"] <= hi for lo, hi in a.avoid):
            log.append((m, "skipped: --avoid window"))
            continue
        if m["common"] and bid not in (a.allow or []):
            log.append((m, f"skipped: common word, needs --allow {bid}"))
            continue
        if bid in last_shown and m["start"] - last_shown[bid] < a.cooldown:
            log.append((m, f"skipped: shown {m['start'] - last_shown[bid]:.1f} s ago"))
            continue
        row = rows[-1] if rows else None
        if (row and m["start"] - row["logos"][-1]["start"] <= a.gap and len(row["logos"]) < a.max_row
                and bid not in [x["brand"]["id"] for x in row["logos"]]):
            row["logos"].append(m)
            log.append((m, f"added to row {len(rows)}"))
        else:
            rows.append({"logos": [m]})
            log.append((m, f"new row {len(rows)}"))
        last_shown[bid] = m["start"]
    for k, r in enumerate(rows):
        r["start"] = max(0.0, r["logos"][0]["start"] - a.lead)
        end = max(r["logos"][-1]["end"] + a.hold, r["start"] + a.min_dur)
        if k + 1 < len(rows):
            end = min(end, rows[k + 1]["logos"][0]["start"] - a.lead - 0.12)
        r["end"] = min(end, dur)
    return rows, log


def parse_shown(items, brands):
    """--shown 3-20=chatgpt,none ranges as [(start, end, brand or None)]."""
    known, out = {b["id"]: b for b in brands}, []
    for item in items:
        m = re.fullmatch(r"([\d.]+)(?:-([\d.]+))?=([\w-]+)", item)
        if not m or m.group(3) not in known and m.group(3) != "none":
            sys.exit(f"brand_logos: {item!r}: write START-END=<brand id>, or START-END=none for a shot with no product")
        out.append((float(m.group(1)), float(m.group(2) or m.group(1)), known.get(m.group(3))))
    return out


def shown_at(shown, t):
    """What the picture shows at t: a brand's name, "no product", or "" when nobody has said."""
    hit = next((s for s in shown if s[0] <= t <= s[1]), None)
    return "" if hit is None else hit[2]["name"] if hit[2] else "no product"


def apply_slips(mentions, slips):
    """The mention nearest each slip shows the product on screen instead of the one that was said."""
    for t, _, brand in slips:
        near = min(mentions, key=lambda m: abs(m["start"] - t), default=None)
        if near is None or abs(near["start"] - t) > 1.0 or brand is None:
            sys.exit(f"brand_logos: --slip {t:g}: no brand is said within 1 s of that time; see --check")
        near.update(brand=brand, common=False, label=f"On screen: {brand['name']}")


def screen_note(shown, m):
    seen = shown_at(shown, m["start"])
    if seen and seen not in ("no product", m["brand"]["name"]):
        return f"{seen}: said {m['brand']['name']}; if that was a slip, add --slip {m['start']:.2f}={next(s[2]['id'] for s in shown if s[2] and s[2]['name'] == seen)}"
    return seen or "look at the frame and add --shown"


class Page(HTMLParser):
    """Text and images of a composition as a small tree: (tag, attributes, children or text)."""
    VOID = {"img", "br", "input", "source", "meta", "link", "hr", "wbr", "track", "col", "area", "base", "embed"}

    def __init__(self, text):
        super().__init__()
        self.root = ["root", {}, []]
        self.stack = [self.root]
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        node = [tag, dict(attrs), []]
        self.stack[-1][2].append(node)
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1][2].append([tag, dict(attrs), []])

    def handle_endtag(self, tag):
        for k in range(len(self.stack) - 1, 0, -1):
            if self.stack[k][0] == tag:
                del self.stack[k:]
                break

    def handle_data(self, data):
        if data.strip() and self.stack[-1][0] not in ("script", "style", "title"):
            self.stack[-1][2].append(data.strip())


def images_of(node):
    if isinstance(node, str):
        return []
    own = [node] if node[0] in ("img", "image", "svg", "use") else []
    return own + [i for c in node[2] for i in images_of(c)]


def is_mark(image, brand):
    """Whether an image is this brand's logo: by data-logo, alt text, or the file it draws."""
    at = image[1]
    if at.get("data-logo") == brand["id"] or norm(at.get("alt") or "") == norm(brand["name"]):
        return True
    stem = norm(Path((at.get("src") or at.get("href") or at.get("xlink:href") or "").split("?")[0]).stem)
    return bool(stem) and any(stem.startswith(norm(x)) for x in (Path(brand["logo"]).stem.removesuffix("-original"), brand["id"]))


def names_without_logos(text, brands):
    """[(brand, line)] for each brand written on screen with no logo of it in the same group.

    A group is the nearest few boxes around the name inside one timed clip: a table row, a card, a title."""
    names = sorted(((norm(b["name"]), b) for b in brands if not is_common(b)),
                   key=lambda x: -len(x[0]))
    found = []

    def walk(node, above):
        for child in node[2]:
            if isinstance(child, str):
                if any(re.fullmatch(r"cap\d+", a[1].get("id") or "") or {"cap-line", "cap"} & set((a[1].get("class") or "").split())
                       or "data-caption" in a[1] for a in above + [node]):
                    continue
                line, taken = child, []
                for _, b in names:
                    if re.search(rf"(?<!\w){re.escape(b['name'])}(?!\w)", line) and not any(b["name"] in t for t in taken):
                        taken.append(b["name"])
                        if not any(is_mark(i, b) for i in images_of(group(above + [node]))):
                            found.append((b, " ".join(line.split())))
            else:
                walk(child, above + [node])

    def group(chain):
        best = chain[-1]
        for a in reversed(chain[-4:]):
            best = a
            if "data-start" in a[1] or images_of(a):  # the first box with pictures is the one a logo would be in
                break
        return best

    walk(Page(text).root, [])
    return found


def check_screen(project, brands):
    root, index = Path(project), Path(index_of(project))
    pages = [root] if root.is_file() else [index, *sorted((root / "compositions").glob("*.html"))]
    faults = [(p, b, line) for p in pages if p.is_file() for b, line in names_without_logos(p.read_text(encoding="utf-8"), brands)]
    for p, b, line in faults:
        print(f"ERROR {p.name}: \"{line[:70]}\" names {b['name']} with no logo beside it; add "
              f"<img src=\"assets/logos/{b['logo']}\" alt=\"{b['name']}\"> in the same row or card")
    print(f"{len(faults)} brand names without a logo")
    return 1 if faults else 0


def is_dark_mark(data):
    """An SVG drawn only in black or near-black: it disappears on a dark board."""
    colours = re.findall(r"(?:fill|stroke|stop-color)\s*[:=]\s*[\"']?(#[0-9a-fA-F]{3,8}|\w+)", data.decode("utf-8", "replace"))
    drawn = [c.lower() for c in colours if c.lower() not in ("none", "currentcolor", "transparent", "url", "white", "evenodd", "nonzero")]
    rgb = [("".join(x * 2 for x in c[1:]) if len(c) < 7 else c[1:])[:6] for c in drawn if c.startswith("#")]
    return all(c in ("black",) or c.startswith("#") for c in drawn) and all(max(int(h[i:i + 2], 16) for i in (0, 2, 4)) < 70 for h in rgb)


def picture_size(data, name):
    if name.endswith(".svg"):
        text = data.decode("utf-8", "replace")
        box = re.search(r"viewBox=[\"']\s*[\d.+-]+[ ,]+[\d.+-]+[ ,]+([\d.]+)[ ,]+([\d.]+)", text)
        return (float(box.group(1)), float(box.group(2))) if box else (1.0, 1.0)
    return (int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")) if data[:4] == b"\x89PNG" else (1.0, 1.0)


def fit_in_box(text, elements, shift, pad=16, floor=0.75):
    """Shrink a moved label whose box it now runs past, never under three quarters: a margin taken from the label's left
    inset once shrank labels beside icons to nothing."""
    x0 = text["x"] - shift
    boxes = [e for e in elements if e["type"] == "rectangle" and not e.get("isDeleted") and e["x"] <= x0 and e["y"] <= text["y"]
             and e["x"] + e["width"] >= x0 + text["width"] * 0.5 and e["y"] + e["height"] >= text["y"] + text["height"]]
    if not boxes:
        return text
    box = min(boxes, key=lambda e: e["width"] * e["height"])
    right = box["x"] + box["width"] - pad
    if text["x"] + text["width"] <= right:
        return text
    k = (right - text["x"]) / text["width"]
    if k < floor:
        print(f"  widen the box around {text.get('text', '')[:30]!r}: the label fits it at {k:.0%}, and stays at {floor:.0%}")
        k = floor
    return {**text, "fontSize": round(text["fontSize"] * k, 1), "width": text["width"] * k, "height": text["height"] * k,
            "y": text["y"] + text["height"] * (1 - k) / 2}


def is_common(brand):
    """Whether the brand's own name is also an ordinary word: Medium is a size, Cursor a pointer."""
    return brand.get("common_word") is True or brand["name"].lower() in brand.get("common_aliases", [])


def add_to_scene(scene, brands, library, min_size=20, allow=(), held=None):
    """Each label that starts with a brand gets the brand's logo in front of it. Returns [(name, label)] of what was added.
    A name that is also an ordinary word needs its id in allow; the labels it was held back from go to held as (id, label)."""
    names = sorted(((b["name"], b) for b in brands), key=lambda x: -len(x[0]))
    elements, files = scene["elements"], scene.setdefault("files", {})
    ground = scene.get("appState", {}).get("viewBackgroundColor", "#ffffff")
    dark = re.fullmatch(r"#[0-9a-fA-F]{6}", ground) and sum(int(ground[i:i + 2], 16) for i in (1, 3, 5)) < 384
    done = {e.get("customData", {}).get("logoFor") for e in elements if e["type"] == "image"}
    out, added = [], []
    for e in elements:
        label = e.get("text", "").lstrip()
        brand = next((b for n, b in names if re.match(rf"{re.escape(n)}(?!\w)", label)), None)
        if (e["type"] != "text" or not brand or e.get("isDeleted") or e.get("containerId") or e["id"] in done
                or e.get("fontSize", 0) < min_size):
            out.append(e)
            continue
        if is_common(brand) and brand["id"] not in allow:
            if held is not None:
                held.append((brand["id"], label.splitlines()[0]))
            out.append(e)
            continue
        src = find_logo(brand["logo"], library)
        if not src:
            sys.exit(f"brand_logos: {brand['logo']} is not in {', '.join(map(str, library)) or 'any logo folder'}")
        data = src.read_bytes()
        if dark and src.suffix == ".svg" and is_dark_mark(data):
            white = find_logo(f"mono/{Path(brand['logo']).stem.removesuffix('-original')}-white.svg", library)
            src, data = (white, white.read_bytes()) if white else (src, data)
        ident = f"logo-{brand['id']}-{hashlib.sha256(data).hexdigest()[:10]}"
        mime = "image/svg+xml" if src.suffix == ".svg" else "image/png" if src.suffix == ".png" else "image/jpeg"
        files[ident] = {"mimeType": mime, "id": ident, "created": 1, "lastRetrieved": 1,
                        "dataURL": f"data:{mime};base64," + base64.b64encode(data).decode("ascii")}
        size, gap, line = e["fontSize"] * 1.1, e["fontSize"] * 0.35, e["fontSize"] * e.get("lineHeight", 1.25)
        w, h = picture_size(data, src.name)
        k, seed = size / max(w, h), int(hashlib.sha256(e["id"].encode()).hexdigest()[:7], 16)
        out.append({"id": f"{e['id']}-logo", "type": "image", "x": e["x"] + (size - w * k) / 2, "y": e["y"] + (line - h * k) / 2,
                    "width": w * k, "height": h * k, "angle": 0, "strokeColor": "transparent", "backgroundColor": "transparent",
                    "fillStyle": "solid", "strokeWidth": 1, "strokeStyle": "solid", "roughness": 0, "opacity": 100,
                    "groupIds": list(e.get("groupIds") or []), "frameId": e.get("frameId"), "roundness": None, "seed": seed, "version": 1,
                    "versionNonce": seed + 1, "isDeleted": False, "boundElements": [], "updated": 1, "link": None, "locked": False,
                    "status": "saved", "fileId": ident, "scale": [1, 1], "crop": None, "customData": {"logoFor": e["id"]}})
        out.append(fit_in_box({**e, "x": e["x"] + size + gap, "version": e.get("version", 1) + 1}, elements, size + gap))
        added.append((brand["name"], label.splitlines()[0]))
    scene["elements"] = out
    return added


def scene_logos(path, out, brands, library, dry, allow=()):
    scene, held = json.loads(Path(path).read_text(encoding="utf-8")), []
    added = add_to_scene(scene, brands, library, allow=allow, held=held)
    for name, label in added:
        print(f"{name:18} {label}")
    for ident, label in held:
        print(f"{'(an ordinary word)':18} {label}: where it means the brand, add --allow {ident}")
    target = Path(out or path)
    if added and not dry:
        target.write_text(json.dumps(scene, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(added)} logos" + ("" if dry or not added else f" -> {target}; look at the board once: a longer label may want a wider box"))
    return 0


def plate_style(b):
    """A brand whose only usable mark is light (white wordmarks, white tiles) sets "plate" in the registry."""
    color = b.get("plate")
    if not color:
        return ""
    if not re.fullmatch(r"#[0-9a-fA-F]{3,8}", color):
        sys.exit(f"brand_logos: {b['id']} has an invalid plate color {color!r}")
    return f' style="background:{color}"'


def compose(rows, a, logo_src):
    box_x, box_y, box_w, box_h = a.box
    widest = max(len(r["logos"]) for r in rows)
    spacing = max(8, min(a.spacing, (box_w - widest * a.tile) // max(widest - 1, 1)))
    tile, label = a.tile, a.label_size
    parts, js = [], []
    for k, r in enumerate(rows):
        rid = f"lg{k}"
        tiles = []
        for j, m in enumerate(r["logos"]):
            b = m["brand"]
            tid = f"{rid}t{j}"
            tiles.append(
                f'<div class="tile" id="{tid}"><div class="plate"{plate_style(b)}><img src="{html.escape(logo_src[b["id"]])}" '
                f'alt="{html.escape(b["name"])}"></div><div class="name">{html.escape(m.get("label", b["name"]))}</div></div>')
            js.append(f'tl.fromTo("#{tid}", {{opacity: 0, y: 26, scale: 0.72}}, '
                      f'{{opacity: 1, y: 0, scale: 1, duration: 0.34, ease: "back.out(1.7)"}}, '
                      f'{max(m["start"] - a.lead, r["start"]):.3f});')
        parts.append(f'<div id="{rid}" class="clip row" data-start="{r["start"]:.3f}" '
                     f'data-duration="{r["end"] - r["start"]:.3f}" data-track-index="0">{"".join(tiles)}</div>')
        js.append(f'tl.to("#{rid}", {{opacity: 0, y: -10, duration: 0.2, ease: "power2.in"}}, '
                  f'{max(r["end"] - 0.2, r["start"] + 0.3):.3f});')
    plate = a.plate
    return f'''<template>
  <style>
    #root {{ position: absolute; inset: 0; }}
    .row {{ position: absolute; left: {box_x}px; top: {box_y}px; width: {box_w}px; height: {box_h}px;
            display: flex; align-items: center; justify-content: center; gap: {spacing}px; }}
    .tile {{ display: flex; flex-direction: column; align-items: center; gap: 12px; }}
    .plate {{ width: {tile}px; height: {tile}px; border-radius: {round(tile * 0.22)}px; background: {plate};
              display: flex; align-items: center; justify-content: center;
              box-shadow: 0 18px 44px rgba(0,0,0,.55), 0 0 0 2px rgba(255,255,255,.08); }}
    /* the mark keeps its own shape and colors: contained, never cropped, masked or recolored */
    .plate img {{ width: {round(tile * 0.64)}px; height: {round(tile * 0.64)}px; object-fit: contain; display: block; }}
    .name {{ font-family: {a.font}; font-weight: 800; font-size: {label}px; line-height: 1; color: #f1efe9;
             background: rgba(10,10,12,.82); padding: 8px 14px 10px; border-radius: 10px; white-space: nowrap; }}
  </style>
  <div id="root" data-composition-id="logos" data-width="{a.width}" data-height="{a.height}">
    {chr(10).join("    " + p for p in parts)}
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
    {chr(10).join("    " + j for j in js)}
    window.__timelines["logos"] = tl;
  </script>
</template>
'''


def main():
    ap = argparse.ArgumentParser(description="Pop brand logos when their names are spoken.")
    ap.add_argument("--words", help="word timings JSON")
    ap.add_argument("--project", help="HyperFrames project directory")
    ap.add_argument("--check-screen", metavar="DIR", help="list brand names in a composition's own text that have no logo beside them")
    ap.add_argument("--scene", help="an Excalidraw scene: put logos in front of the brand names in it")
    ap.add_argument("--out", type=output_path, help="with --scene: write here instead of in place")
    ap.add_argument("--extra", action="append", default=[], help="a project's own brands, laid over the registry; repeatable")
    ap.add_argument("--shown", action="append", default=[], metavar="START-END=ID", help="what the picture shows then (a brand id, or none)")
    ap.add_argument("--slip", action="append", default=[], metavar="TIME=ID", help="the name said then was a slip: show this product")
    ap.add_argument("--profile", help="delivery profile whose safe zone holds the row (default: the one for this shape)")
    ap.add_argument("--brands", default=str(DEFAULT_BRANDS), help="brand registry JSON")
    ap.add_argument("--library", action="append", help="logo folder (searched first); repeatable")
    ap.add_argument("--check", action="store_true", help="print the plan and exit; write nothing")
    ap.add_argument("--duration", type=float, help="composition length in seconds (default: last word end + 1)")
    ap.add_argument("--box", type=lambda s: [int(v) for v in s.split(",")], 
                    help="x,y,w,h of the logo row (default: inside the safe zone, just above the captions)")
    ap.add_argument("--width", type=int, default=1080)
    ap.add_argument("--height", type=int, default=1920)
    ap.add_argument("--tile", type=int, default=150, help="plate size in px")
    ap.add_argument("--spacing", type=int, default=34)
    ap.add_argument("--label-size", type=int, default=30)
    ap.add_argument("--plate", default="#ffffff", help="plate color (marks are drawn for light backgrounds)")
    ap.add_argument("--font", default='"Archivo UL", "Hanken UL", system-ui, sans-serif')
    ap.add_argument("--cooldown", type=float, default=20.0, help="seconds before the same brand pops again")
    ap.add_argument("--gap", type=float, default=4.0, help="max seconds between names that share a row")
    ap.add_argument("--max-row", type=int, default=4)
    ap.add_argument("--hold", type=float, default=1.6, help="seconds a row stays after its last name")
    ap.add_argument("--min-dur", type=float, default=2.2, help="shortest time a row is on screen")
    ap.add_argument("--lead", type=float, default=0.06, help="seconds a logo enters before its word")
    ap.add_argument("--skip", action="append", default=[], help="skip mentions whose nearby words contain this")
    ap.add_argument("--avoid", action="append", default=[], metavar="START-END",
                    type=lambda s: tuple(float(v) for v in s.split("-", 1)),
                    help="skip mentions said inside this window (seconds), e.g. while another card holds the space")
    ap.add_argument("--only", nargs="*", help="brand ids to show (default: all in the registry)")
    ap.add_argument("--allow", nargs="*", help="brand ids marked common_word to show anyway (cursor, neon...)")
    a = ap.parse_args()

    registry = load_brands(a.brands, a.extra)
    brands = [b for b in registry if not a.only or b["id"] in a.only]
    library = logo_dirs(a.library)
    if a.check_screen:
        sys.exit(check_screen(a.check_screen, brands))
    if a.scene:
        sys.exit(scene_logos(a.scene, a.out, brands, library, a.check, a.allow or ()))
    if not a.words or not a.project:
        ap.error("logo pops need --words and --project (or use --check-screen DIR, or --scene FILE)")
    if not a.box:
        zone = safe_zone.load(a.width, a.height, a.profile)
        top, tall = (0.401, 0.12) if a.height > a.width else (0.70, 0.16)
        bottom = round((top + tall) * a.height)
        a.box = [round(zone.box[0]), round(top * a.height), round(zone.right_at(bottom) - zone.box[0]), round(tall * a.height)]
    words = load_words(a.words)
    shown, slips = parse_shown(a.shown, registry), parse_shown(a.slip, registry)
    dur = a.duration or (words[-1]["end"] + 1.0 if words else 0)

    mentions = find_mentions(words, brands)
    apply_slips(mentions, slips)
    rows, log = plan_rows(words, mentions, a, dur)
    if not rows:
        print(f"no logos to show: {len(mentions)} brand mentions in {len(words)} words")
        for m, res in log:
            print(f"{m['start']:7.2f}  {m['brand']['name']:<16} {res:<26} {context(words, m)}  [on screen: {screen_note(shown, m)}]")
        return

    found, missing = {}, []
    for b in {m["brand"]["id"]: m["brand"] for r in rows for m in r["logos"]}.values():
        src = find_logo(b["logo"], library)
        if src:
            found[b["id"]] = (b, src)
        else:
            missing.append(f'{b["id"]} ({b["logo"]})')
    if missing:
        where = ", ".join(map(str, library)) or "nowhere (no --library, EDITBAY_LOGO_DIRS or config logo_dirs)"
        sys.exit(f"brand_logos: logo file not found in {where}: {', '.join(missing)}")
    if a.check:
        for m, res in log:
            print(f"{m['start']:7.2f}  {m['brand']['name']:<16} {res:<26} {context(words, m)}  [on screen: {screen_note(shown, m)}]")
        for k, r in enumerate(rows):
            print(f"row {k + 1}: {r['start']:.2f}-{r['end']:.2f}  {', '.join(m['brand']['name'] for m in r['logos'])}")
        return

    proj = Path(a.project)
    (proj / "assets" / "logos").mkdir(parents=True, exist_ok=True)
    (proj / "compositions").mkdir(exist_ok=True)
    logo_src = {}
    for bid, (b, src) in found.items():
        dst = proj / "assets" / "logos" / b["logo"]   # logo may sit in a subfolder (mono/, wordmarks/)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        logo_src[bid] = f'assets/logos/{b["logo"]}'

    (proj / "compositions" / "logos.html").write_text(compose(rows, a, logo_src), encoding="utf-8")
    (proj / "logos.json").write_text(json.dumps([{"start": r["start"], "end": r["end"], "logos": [
        {"brand": m["brand"]["id"], "at": m["start"], "said": m["said"]} for m in r["logos"]]} for r in rows],
        indent=1) + "\n", encoding="utf-8")
    lines = [f"# Logo cues ({len(rows)} rows, {sum(len(r['logos']) for r in rows)} logos, {len(mentions)} mentions)",
             "", "| time | said | brand | on screen | result | context |", "|---|---|---|---|---|---|"]
    for m, res in log:
        lines.append(f"| {m['start']:.2f} | {m['said']} | {m['brand']['name']} | {screen_note(shown, m)} | {res} | {context(words, m)} |")
    lines += ["", "| row | on | off | logos |", "|---|---|---|---|"]
    lines += [f"| {k + 1} | {r['start']:.2f} | {r['end']:.2f} | {', '.join(m['brand']['name'] for m in r['logos'])} |"
              for k, r in enumerate(rows)]
    (proj / "LOGOS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(rows)} logo rows, {sum(len(r['logos']) for r in rows)} logos from {len(mentions)} mentions; "
          f"see {proj / 'LOGOS.md'}")
    print(f'mount: <div id="logos" data-composition-id="logos" data-composition-src="compositions/logos.html" '
          f'data-start="0" data-duration="{dur:.3f}" data-track-index="<free track>" data-track-kind="graphics" '
          f'data-width="{a.width}" data-height="{a.height}"></div>')


if __name__ == "__main__":
    main()
