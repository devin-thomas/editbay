#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["uppercut-caption-groups>=1.1.0"]
# ///
"""Scaffold a HyperFrames composition from a resolved beat sheet and a brand profile.

The output is a working, check-clean starting point with exact timing and legible defaults; taste goes in after.
It never writes over hand-edited scenes: cues of kind "custom" carry their own HTML/JS.

Usage:
  hf_scaffold.py --beats beats/beats.resolved.json --brand BRAND.json --out hf/ [--size 1920x1080] [--fps 60]
                 [--audio sound/mix.wav] [--base media/talk.mp4] [--background flat|grid|glow]
                 [--screen media/screen.mp4 --cutout media/talk.mp4]   (portrait: screen card, captions, presenter cutout)
                 [--captions words.json [--caption-options beats/captions.json] [--numbers numerals|spoken] [--edl cut/edl.json]
                 [--faces F.faces.json]]
                 [--profile shorts] [--title "..."] [--extra-css scenes.css]
                 [--asset NAME=PATH ...]
                 [--look NAME] (a brand with "looks": copy that look's and the shell's CSS)
                 [--remap left=upper,right=lower]   (re-layout the same beat sheet for 1080x1920)
Cue kinds: title, side-card, lower-third, bullet, label, step, word-highlight, image-panel, takeover, lift, now-playing,
  brand-bug, custom, and the two that hide a jump in the cut: punch-in (cut/JUMPS.json has them; scales the --base footage
  by its "scale", 1.12 unless set, from its start to its end) and cover (content.src over the whole frame, in and out on a cut).
  content fields: title, subtitle, icon (img path), items (list), src (image/video), html + js (custom),
  crop [x0, y0, x1, y1] as fractions (lift: that part of the footage, large), title + artist + src and tuck_on (a spoken
  phrase) for now-playing (a track credit that shrinks into a corner on that phrase),
  raw (custom only: no default fade in/out; the scene's js owns every tween, for hard cuts on the beat).
  A cue that lasts to the end of the piece has no exit: it is there on the last frame.
  enter/exit presets: fade, rise, drop, slide-from-left, slide-from-right, pop (transform and opacity only).
Writes OUT/index.html (+ OUT/index.motion.json from the beat sheet's sidecar when present) and copies media into
OUT/assets/. Runs `hyperframes init` first when OUT has no project (skills install skipped).
Rules baked in: data-fps on the root, one paused timeline registered as window.__timelines["main"], every timed
element has data-start/data-duration and class "clip", footage is muted with the mix as the only audio, animation
touches transform and opacity only, except burned caption word spans which animate colour; transforms for
captions belong on the .cap-line wrapper. There are no clocks or randomness. Clip starts and durations are written as
exact frame times (see ftime), and a brand without a mono font gets JetBrains Mono, which HyperFrames embeds. Legibility defaults pass text_check.py:
content labels never go under the brand's min_phone_readable, headings balance their lines, and cards have no
backdrop-filter (it forces HyperFrames into slow screenshot capture).
The ground is flat unless the brand's background.style (or --background) says grid or glow; a brand with
"background": {"style": "flat", "color": "#000000"} gets plain black and nothing else. A heading is one line: a sheet that
still has "kicker" or "number" gets it written into the title ("Step one: Name the agent").
Text, cards and captions stay inside the delivery profile's safe zone (safe_zone.py), the same one text_check measures.
Text is set smaller when its zone is too small for it, down to the brand's phone minimum; what still does not fit is named.
Captions come from captions.py, so the burned lines and the subtitle file match. Each stands on a backing in the ground's
colour, at the foot of the safe zone, or above the speaker's face when the face is there. The face comes from --faces, the
beat sheet's "faces", or a map faces.py makes of --base; with nobody found, the middle of the frame is kept clear. Every text carries its direction, so
Arabic and Hebrew lines run right to left.
A brand whose JSON has "looks" gets the selected look's CSS, the shell's CSS and their fonts copied into OUT/brand/, with
font URLs under /brand/fonts/ and literal hex colours in the caption tweens. Explicit `--asset` files are copied into OUT/assets/;
existing project-local assets are preserved on reruns.
"""
import argparse, hashlib, html, json, os, re, shutil, subprocess, sys

import captions as cap, hf_version, safe_zone
from output_path import output_path

HERE = os.path.dirname(os.path.abspath(__file__))

VIDEO_EXT = (".mp4", ".webm", ".mov")
ZONES = {  # fractions of the canvas: x0, y0, x1, y1, flex alignment (justify, align)
    "left": (0.05, 0.08, 0.40, 0.92, "flex-start", "center"),
    "right": (0.60, 0.08, 0.95, 0.92, "flex-end", "center"),
    "top": (0.05, 0.06, 0.95, 0.30, "center", "flex-start"),
    "bottom": (0.05, 0.70, 0.95, 0.94, "center", "flex-end"),
    "center": (0.08, 0.10, 0.92, 0.90, "center", "center"),
    "full": (0.0, 0.0, 1.0, 1.0, "center", "center"),
    "pip-tl": (0.03, 0.04, 0.33, 0.36, "flex-start", "flex-start"),
    "pip-tr": (0.67, 0.04, 0.97, 0.36, "flex-end", "flex-start"),
    "pip-bl": (0.03, 0.64, 0.33, 0.96, "flex-start", "flex-end"),
    "pip-br": (0.67, 0.64, 0.97, 0.96, "flex-end", "flex-end"),
    # portrait zones for vertical cuts (--remap left=upper,right=lower); see zone_box for the vertical safe area
    "upper": (0.0, 0.0, 1.0, 0.41, "center", "center"),
    "lower": (0.0, 0.42, 1.0, 1.0, "center", "center"),
}
ENTER_BY_ZONE = {"left": "slide-from-left", "right": "slide-from-right", "bottom": "rise", "top": "drop",
                 "center": "pop", "full": "fade", "upper": "drop", "lower": "rise"}
PRESET = {"fade": {}, "rise": {"y": 40}, "drop": {"y": -34}, "slide-from-left": {"x": -90}, "slide-from-right": {"x": 90},
          "pop": {"scale": 0.86}}
EASE_IN = {"pop": "back.out(1.5)"}
esc = lambda s: html.escape(str(s or ""))


def ftime(t):
    """A frame time for data-start/data-duration: 6 decimals. HyperFrames' renderer snaps a clip edge to its frame only
    within 0.001 frames, so 94.967 for frame 5698 at 60 fps (94.96667) stayed a frame late and a cutaway opened on
    one black frame (2026-09-30); 94.966667 lands on the frame."""
    return f"{t:.6f}".rstrip("0").rstrip(".") or "0"


# Letter widths in em of a heavy sans (measured on Inter 800), on the wide side so a fitted line never wraps once more.
NARROW, WIDE = set("iIljtfr.,:;'|!()[]-1 "), set("mwMW@%&")


def letters(text):
    """Width of a line in em."""
    return 1.05 * sum(0.36 if c in NARROW else 0.92 if c in WIDE else 0.7 if c.isupper() else 1.0 if ord(c) > 0x2E80 else 0.6 for c in text)


def rows(text, room):
    """Lines the text takes in `room` em, or None when one word is wider than that."""
    count, used = 1, 0.0
    for word in str(text).split():
        w = letters(word)
        if w > room:
            return None
        if used and used + 0.3 + w > room:
            count, used = count + 1, w
        else:
            used += w + (0.3 if used else 0)
    return count


def fit(blocks, width, height, floor):
    """(scale, fits) for texts stacked in a box. blocks: [(text, px, line height, px around it)]. No text goes under `floor` px."""
    for step in range(100, 9, -4):
        sizes = [max(min(px, floor), px * step / 100) for _, px, _, _ in blocks]
        lines = [rows(text, width / size) for (text, *_), size in zip(blocks, sizes)]
        if None not in lines and sum(n * size * b[2] + b[3] for n, size, b in zip(lines, sizes, blocks)) <= height:
            return step / 100, True
        if all(size <= floor for size in sizes):
            break
    return step / 100, False


def contrast(a, b):
    """WCAG contrast of two #rrggbb colours."""
    def light(c):
        c = c.lstrip("#")
        c = "".join(x * 2 for x in c) if len(c) < 6 else c
        v = [int(c[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        return sum(k * (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4) for k, x in zip((0.2126, 0.7152, 0.0722), v))
    hi, lo = sorted((light(a), light(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


# A role the brand leaves empty falls back to a family HyperFrames embeds (its compiler fetches and inlines mapped
# faces). A "ui-monospace, monospace" stack has no deterministic mapping, so each render machine picked its own face:
# one film's captions never got JetBrains Mono (2026-09-30).
DEFAULT_FONTS = {"display": ("Inter", "sans-serif"), "body": ("Inter", "sans-serif"), "mono": ("JetBrains Mono", "monospace")}


def font_family(brand, role):
    return ((brand.get("fonts") or {}).get(role) or {}).get("family") or DEFAULT_FONTS[role][0]


def google_fonts(brand):
    fams = {}
    for role in ("display", "body", "mono"):
        f = (brand.get("fonts") or {}).get(role) or {}
        fams.setdefault(font_family(brand, role), {400}).update(f.get("weights") or [400, 700])
    q = "&".join(f"family={f.replace(' ', '+')}:wght@{';'.join(map(str, sorted(ws)))}" for f, ws in fams.items())
    return f'<link href="https://fonts.googleapis.com/css2?{q}&display=block" rel="stylesheet" />' if fams else ""


def explicit_color(value, fallback):
    return value if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{3,8}", value.strip()) else fallback


def look_styles(brand_path, look_data, out, look):
    """Copy the selected local CSS and its fonts, normalizing parent-traversal font URLs."""
    brand_dir = os.path.dirname(os.path.abspath(brand_path))
    repo_dir = os.path.dirname(brand_dir)
    sources = [
        (os.path.join(repo_dir, look_data["css"]), os.path.join(out, "brand", "looks", look, "look.css")),
        (os.path.join(brand_dir, "shell", "shell.css"), os.path.join(out, "brand", "shell", "shell.css")),
    ]
    for source, _ in sources:
        if not os.path.isfile(source):
            raise SystemExit(f"hf_scaffold: missing stylesheet: {source}")
    copied = []
    for source, target in sources:
        text = open(source, encoding="utf-8").read()
        text = re.sub(r"url\(([\"']?)(?:\.\./)+fonts/([^\)\"']+)\1\)", r'url("/brand/fonts/\2")', text)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        open(target, "w", encoding="utf-8").write(text)
        copied.append((source, text))
        for font in sorted(set(re.findall(r'url\("/brand/fonts/([^"/]+)"\)', text))):
            source_font = os.path.join(brand_dir, "fonts", font)
            if not os.path.isfile(source_font):
                raise SystemExit(f"hf_scaffold: missing font: {source_font}")
            target_font = os.path.join(out, "brand", "fonts", font)
            os.makedirs(os.path.dirname(target_font), exist_ok=True)
            shutil.copy2(source_font, target_font)
    return copied


def look_caption_colors(brand_path, look_data, brand):
    """Read look caption tokens as literals so GSAP never interpolates CSS variables."""
    fallback_muted = explicit_color((brand.get("palette") or {}).get("text_muted"), "#a3abb8")
    fallback_accent = explicit_color((brand.get("palette") or {}).get("accent"), "#5b8cff")
    source = os.path.join(os.path.dirname(os.path.abspath(brand_path)), "..", look_data["css"])
    source = os.path.abspath(source)
    if not os.path.isfile(source):
        raise SystemExit(f"hf_scaffold: missing stylesheet: {source}")
    text = open(source, encoding="utf-8").read()
    def token(name, fallback):
        match = re.search(rf"--{re.escape(name)}\s*:\s*([^;]+);", text)
        return explicit_color(match.group(1).strip() if match else "", fallback)
    return token("cb-cap-ink", fallback_muted), token("cb-cap-hi", fallback_accent)


def ground(brand, asked=None):
    """(style, colour) of the background."""
    bg = brand.get("background") if isinstance(brand.get("background"), dict) else {}
    style = asked or bg.get("style") or "flat"
    return ("flat" if style == "solid" else style), bg.get("color") or (brand.get("palette") or {}).get("background") or "#000000"


def heading(ct):
    """One heading line: a label that a sheet put above the title goes into it."""
    title, label, number = str(ct.get("title") or ""), str(ct.get("kicker") or "").strip(), str(ct.get("number") or "").strip()
    if number and title:
        title = f"{number.lstrip('0') or '0'}. {title}" if number.isdigit() else f"{number}: {title}"
    return f"{label.rstrip(':')}: {title}" if label and title else title or label


def matte_for(source, cache, run=subprocess.run):
    """The presenter without the room, made once per source: the file is named by the source's own hash, so a caption or
    card change never mattes again. A source with an alpha channel is used as it is."""
    if source.lower().endswith((".webm", ".mov")):
        return source
    digest = hashlib.sha256()
    with open(source, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    matte = os.path.join(cache, f"{digest.hexdigest()[:16]}.webm")
    if not os.path.isfile(matte):
        os.makedirs(cache, exist_ok=True)
        part = matte[:-5] + ".part.webm"
        print(f"matting {source} once -> {matte}")
        r = run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "hf.py"), "remove-background",
                 os.path.abspath(source), "-o", os.path.abspath(part)])
        if r.returncode or not os.path.isfile(part):
            raise SystemExit(f"hf_scaffold: matting failed; run: hf.py remove-background {source} -o {matte}")
        os.replace(part, matte)
    return matte


def screen_layout(W, H, screen=None):
    """Portrait talking head: the screen on top at its own shape, captions under it, the presenter's cutout at the bottom.
    Measured on five shorts: on 1080x1920 a 4:3 screen is 1024x768 at y 150, captions sit at y 940-1080 and the cutout
    starts at y 982."""
    ratio = 4 / 3
    if screen:
        from ffpin import FFPROBE
        out = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of",
                              "csv=p=0", screen], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
        sw, sh = (int(v) for v in out.strip().split(",")[:2])
        ratio = sw / sh
    w = min(0.948 * W, 0.4 * H * ratio)
    h = w / ratio
    top = 0.078 * H + (0.4 * H - h) / 2
    return {"screen": (round((W - w) / 2), round(top), round(w), round(h)),
            "captions": (round(top + h + 0.0105 * H), round(top + h + 0.0885 * H)),
            "cutout": (round(0.106 * W), round(0.511 * H), round(0.788 * W), round(0.489 * H))}


def css(brand, W, H, background, zone, band, caption):
    p, sc = brand.get("palette", {}), brand.get("type_scale_px_1080p", {})
    k = H / 1080 if W >= H else W / 1080
    px = lambda v: f"{round(v * k)}px"
    fam = lambda role: f"'{font_family(brand, role)}', {DEFAULT_FONTS[role][1]}"
    radius = (brand.get("shape") or {}).get("radius_px", [10, 14])
    has_looks = bool(brand.get("looks"))
    bg = {"flat": "var(--bg)",
          "glow": "radial-gradient(1200px 700px at 70% 30%, color-mix(in srgb, var(--accent) 22%, transparent), transparent 70%), var(--bg)",
          "grid": ("radial-gradient(1100px 650px at 72% 28%, color-mix(in srgb, var(--accent) 20%, transparent), transparent 70%),"
                   " linear-gradient(color-mix(in srgb, var(--text) 5%, transparent) 1px, transparent 1px) 0 0 / 32px 32px,"
                   " linear-gradient(90deg, color-mix(in srgb, var(--text) 5%, transparent) 1px, transparent 1px) 0 0 / 32px 32px,"
                   " var(--bg)")}[background]
    drift = ("""
      #bg-glow { position: absolute; inset: -10%; background: radial-gradient(800px 500px at 30% 70%, color-mix(in srgb, var(--accent) 10%, transparent), transparent 70%); }"""
             if background != "flat" else "")
    inset = [round(v) for v in (zone.box[1], 0, H - zone.box[3], zone.box[0])]
    inset[1] = W - round(zone.right_at(zone.box[3]))
    # A caption band that stops at a button rail is off the middle of the frame: its lines start at the safe edge instead.
    cap_align = "center" if abs(band[0] + band[2] - W) < 0.02 * W else "start"
    if has_looks:
        bg_token, surface_token, text_token = "var(--cb-bg)", "var(--cb-surface)", "var(--cb-text)"
        muted_token, accent_token, line_token = "var(--cb-muted)", "var(--cb-accent)", "var(--cb-line)"
        radius_token, radius_sm_token = "var(--cb-radius)", "var(--cb-radius-sm)"
        display_token, body_token, mono_token = "var(--cb-font-display)", "var(--cb-font-body)", "var(--cb-font-mono)"
        scale = {"hero": "var(--cb-v-hero)" if H > W else "var(--cb-w-hero)",
                 "headline": "var(--cb-v-headline)" if H > W else "var(--cb-w-headline)",
                 "body": "var(--cb-v-body)" if H > W else "var(--cb-w-body)",
                 "label": "var(--cb-v-label)" if H > W else "var(--cb-w-label)",
                 "small": "var(--cb-v-min)" if H > W else "var(--cb-w-min)"}
    else:
        bg_token, surface_token, text_token = ground(brand)[1], p.get("surface") or "#161616", p.get("text") or "#ffffff"
        muted_token, accent_token, line_token = p.get("text_muted") or "#b3b3b3", p.get("accent") or "#ffffff", p.get("line") or "#333333"
        radius_token, radius_sm_token = f"{radius[-1]}px", f"{radius[0]}px"
        display_token, body_token, mono_token = fam("display"), fam("body"), fam("mono")
        scale = {"hero": px(sc.get("hero", 120)), "headline": px(sc.get("headline", 72)),
                 "body": px(sc.get("body", 44)), "label": px(sc.get("label", 28)),
                 "small": px(max(sc.get("label", 28), sc.get("min_phone_readable", 36)))}
    return f"""
      :root {{
        --bg: {bg_token}; --surface: {surface_token}; --text: {text_token};
        --muted: {muted_token}; --accent: {accent_token}; --line: {line_token};
        --radius: {radius_token}; --radius-sm: {radius_sm_token};
        --font-display: {display_token}; --font-body: {body_token}; --font-mono: {mono_token};
        --hero: {scale['hero']}; --headline: {scale['headline']}; --body: {scale['body']};
        --label: {scale['label']}; --small: {scale['small']};
      }}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ width: {W}px; height: {H}px; overflow: hidden; background: var(--bg); }}
      #root {{ position: relative; width: {W}px; height: {H}px; overflow: hidden; color: var(--text); font-family: var(--font-body);
               overflow-wrap: normal; word-break: normal; hyphens: manual; }}
      #bg {{ position: absolute; inset: 0; background: {bg}; }}{drift}
      #base-frame {{ position: absolute; inset: 0; }}
      #base {{ position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }}
      .zone {{ position: absolute; display: flex; pointer-events: none; }}
      .zone > .clip {{ position: relative; }}
      .z-full > .clip {{ width: 100%; height: 100%; }}
      .card {{ background: color-mix(in srgb, var(--surface) 94%, transparent);
              border: 1px solid color-mix(in srgb, var(--text) 13%, transparent); border-radius: var(--radius);
              box-shadow: 0 {px(18)} {px(60)} rgba(0,0,0,.38); padding: {px(28)} {px(36)}; max-width: 100%; }}
      .card .row {{ display: flex; align-items: center; gap: {px(24)}; }}
      .card img.icon {{ width: {px(96)}; height: {px(96)}; object-fit: contain; }}
      .t-title {{ font-family: var(--font-display); font-weight: 750; font-size: var(--headline); letter-spacing: -0.035em; line-height: 1.02; text-wrap: balance; }}
      .t-sub {{ font-size: var(--body); color: var(--muted); margin-top: {px(10)}; line-height: 1.25; text-wrap: pretty; }}
      .hero {{ font-family: var(--font-display); font-weight: 800; font-size: var(--hero); letter-spacing: -0.045em; line-height: .98; padding: .14em 0; text-align: center; text-wrap: balance; }}
      .z-upper .hero, .z-lower .hero {{ font-size: var(--headline); }}
      .hero + .t-sub {{ text-align: center; }}
      .hero .w {{ display: inline-block; margin-right: .22em; }}
      .lt {{ display: flex; gap: {px(18)}; align-items: stretch; }}
      .lt .bar {{ width: {px(8)}; background: var(--accent); border-radius: 4px; }}
      .bullets {{ list-style: none; }}
      .bullets li {{ font-size: var(--body); line-height: 1.3; margin: {px(8)} 0; display: flex; gap: {px(16)}; text-wrap: pretty; }}
      .bullets li::before {{ content: ""; width: {px(12)}; height: {px(12)}; margin-top: {px(18)}; border-radius: 50%; background: var(--accent); flex: none; }}
      .pill {{ font-family: var(--font-mono); font-size: var(--small); padding: {px(10)} {px(18)}; border-radius: 999px;
              border: 1px solid var(--accent); color: var(--text); background: color-mix(in srgb, var(--bg) 70%, transparent); }}
      .panel {{ padding: {px(12)}; }}
      .panel img, .panel video {{ display: block; width: 100%; max-height: var(--media, none); object-fit: contain; border-radius: var(--radius-sm); }}
      .panel .cap {{ font-family: var(--font-mono); font-size: var(--small); color: var(--muted); margin-top: {px(10)}; }}
      .band {{ font-family: var(--font-display); font-weight: 700; font-size: var(--headline); letter-spacing: -0.02em; text-wrap: balance; }}
      .band .w {{ position: relative; display: inline-block; margin: 0 .16em; isolation: isolate; }}
      .cap-line .w {{ display: inline-block; color: {caption[1]}; }}
      /* the highlight sits under the word (z 0 < 1) without a negative z-index; GSAP owns its scaleX (no CSS transform) */
      .band .w .hl {{ position: absolute; left: -0.08em; right: -0.08em; bottom: .06em; height: .30em;
              background: color-mix(in srgb, var(--accent) 55%, transparent); border-radius: 3px; z-index: 0; transform-origin: left center; }}
      .band .w .tx {{ position: relative; z-index: 1; }}
      .takeover {{ position: absolute; inset: 0; background: var(--bg); display: flex; flex-direction: column;
              align-items: center; justify-content: center; text-align: center;
              padding: {inset[0]}px {inset[1]}px {inset[2]}px {inset[3]}px; }}
      .cap-line {{ position: absolute; left: {band[0]}px; width: {band[2] - band[0]}px; bottom: {H - band[3]}px; text-align: {cap_align}; font-family: var(--font-display);
              font-weight: 700; font-size: {caption_px(W, H)}px; line-height: 1.2; }}
      .cap-box {{ display: inline-block; max-width: 100%; padding: .2em .4em; border-radius: .24em; text-wrap: balance;
              background: color-mix(in srgb, {caption[0]} 84%, transparent); }}
      .cap-line .w img {{ height: 1.15em; vertical-align: -0.24em; margin: 0 .05em; }}
      .cover {{ position: absolute; inset: 0; }}
      .cover img, .cover video {{ position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }}
      .lift {{ position: relative; overflow: hidden; border-radius: var(--radius); }}
      .lift img, .lift video {{ position: absolute; max-width: none; }}
      .now {{ display: flex; align-items: center; gap: {px(24)}; }}
      .now img {{ width: {px(120)}; height: {px(120)}; object-fit: cover; border-radius: var(--radius-sm); }}
      .now .t-title {{ font-size: var(--body); letter-spacing: -0.02em; }}
      .now .t-sub {{ font-size: var(--small); margin-top: {px(4)}; }}
      #bug {{ position: absolute; object-fit: contain; }}
      #screen-card {{ position: absolute; overflow: hidden; border-radius: var(--radius); background: var(--surface); }}
      #screen-card video {{ position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }}
      #cutout {{ position: absolute; object-fit: contain; object-position: bottom; }}
"""


def caption_px(W, H):
    return round(60 * W / 1080) if H > W else round(54 * min(W / 1920, H / 1080) if W > H else 54 * W / 1080)


def caption_colours(brand, resting, active):
    """(backing, words, the word being said). A brand colour that would not read on the backing over any footage gives way to
    the brand's text colour."""
    p = brand.get("palette") or {}
    back = explicit_color(ground(brand)[1], "#000000")
    text = explicit_color(p.get("text"), "#ffffff")
    if contrast(text, back) < 7:
        text = max(("#ffffff", "#000000"), key=lambda c: contrast(c, back))
    return back, resting if contrast(resting, back) >= 7 else text, active if contrast(active, back) >= 5 else text


def face_box(sheet, base_dir, a, W, H, punches):
    """The px box the speaker stays in over the whole piece, or None without footage: the keep-clear area of the face map, which
    faces.py also gives for a speaker its detectors cannot find. It is made here when there is no map, or none with an area."""
    named = a.faces or (os.path.join(base_dir, sheet["faces"]) if sheet.get("faces") else None)
    make = os.path.join(HERE, "faces.py")
    if named and not os.path.isfile(named):
        raise SystemExit(f"hf_scaffold: no face map at {named}. Make it: uv run {make} {a.base or 'FOOTAGE.mp4'} --json {named}")
    path = named or (os.path.splitext(a.base)[0] + ".faces.json" if a.base else None)
    if not path:
        return None

    def area():
        if not os.path.isfile(path) or not named and os.path.getmtime(path) < os.path.getmtime(a.base):
            return None
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    if not (area() or {}).get("keep_clear"):
        uv, made = shutil.which("uv"), None
        if a.base:
            made = subprocess.run([*([uv, "run", "-q"] if uv else [sys.executable]), make, a.base, "--json", path], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace")
        if not (area() or {}).get("keep_clear"):
            raise SystemExit(f"hf_scaffold: {path} says nowhere that the speaker is. Make it again: uv run {make} {a.base or 'FOOTAGE.mp4'} --json {path}"
                             + (f"\nfaces.py said: {made.stderr.strip()[-400:]}" if made else ""))
    keep, how = area()["keep_clear"], area().get("found_by", "face")
    if how == "centred speaker":
        print(f"nobody found in {a.base or path}: captions and cards keep clear of the middle of the frame. For a speaker who sits elsewhere: "
              f"uv run {make} {a.base or 'FOOTAGE.mp4'} --speaker X0,Y0,X1,Y1 --json {path}, then run this again")
    x0, y0, x1, y1 = safe_zone.covering(keep, safe_zone.video_size(a.base) if a.base else None, W, H)
    k = max([float(c.get("scale") or 1.12) for c in punches] or [1.0])  # a punch-in grows the face from the middle of the frame
    return (min(x0, W / 2 + (x0 - W / 2) * k), min(y0, H / 2 + (y0 - H / 2) * k), max(x1, W / 2 + (x1 - W / 2) * k), max(y1, H / 2 + (y1 - H / 2) * k))


def caption_band(zone, W, H, layout=None, face=None):
    """x0, y0, x1, y1 px of the burned captions: two rows at the foot of the safe zone, above a face that is there, or under
    the screen card."""
    height, gap = round(2.8 * caption_px(W, H)), round(16 * min(W, H) / 1080)
    if layout:
        y0, y1 = layout["captions"]
    else:
        y1 = round(zone.box[3]) if H >= W else round(H - 56 * H / 1080)
        y0 = y1 - height
        if face and y0 < face[3] and face[1] < y1 and zone.box[0] < face[2] and face[0] < zone.right_at(y1):
            # The map pads the face by 12% a side: when that leaves no room, the face itself still stays clear.
            tops = [face[1] - gap, face[1] + (face[3] - face[1]) * 0.12 / 1.24 - gap / 2]
            y1 = next((round(t) for t in tops if t - height >= zone.box[1]), None)
            if y1 is None:
                raise SystemExit(f"hf_scaffold: no room for captions: the face is at y {face[1]:.0f}-{face[3]:.0f} and the safe zone at y "
                                 f"{zone.box[1]:.0f}-{zone.box[3]:.0f}. Set the speaker smaller under the captions: run this again with "
                                 "--cutout FOOTAGE in place of --base (portrait), or give --base a wider shot")
            y0 = y1 - height
    x0, x1 = centred(zone.box[0], zone.right_at(y1), W)
    return round(x0), y0, round(x1), y1


def centred(x0, x1, W):
    """The part of x0-x1 that is centred on the frame, when that leaves enough width; else all of it."""
    side = max(x0, W - x1)
    return (side, W - side) if W - 2 * side >= 0.6 * W else (x0, x1)


def zone_box(name, W, H, zone, band=None):
    """A layout zone in px, inside the delivery profile's safe zone and clear of the captions when there are any."""
    x0, y0, x1, y1, just, align = ZONES.get(name, ZONES["center"])
    if name == "full":
        return 0, 0, W, H, just, align
    top, foot = zone.box[1], zone.box[3]
    if band:  # the larger part of the zone the captions leave: over them, or under them when they are at the top
        top, foot = (top, band[1] - 20) if band[1] - top >= foot - band[3] or H > W else (band[3] + 20, foot)
    if H > W and name in ("upper", "lower", "center", "top", "bottom"):  # share the safe zone's own height
        lo, hi = {"top": (0, 0.3), "bottom": (0.6, 1), "center": (0, 1)}.get(name, (y0, y1))
        if foot - top < 0.3 * H:  # captions over a face leave one place for cards
            lo, hi = 0, 1
        box = [zone.box[0], top + lo * (foot - top), zone.box[2], top + hi * (foot - top)]
    else:
        box = [max(x0 * W, zone.box[0]), max(y0 * H, zone.box[1]), min(x1 * W, zone.box[2]), min(y1 * H, zone.box[3])]
        if H >= W:  # a third of a phone's width is one word: side zones are half of it
            half = (zone.box[2] - zone.box[0]) / 2
            box[0], box[2] = (box[0], max(box[2], box[0] + half)) if x0 < 0.5 else (min(box[0], box[2] - half), box[2])
        if box[3] > foot:
            box[3], box[1] = foot, max(top, min(box[1], foot - 0.18 * H))
        if box[1] < top:
            box[1], box[3] = top, max(box[3], min(foot, top + 0.18 * H))
    narrow = zone.right_at(box[3])
    if box[2] > narrow:
        box[0], box[2] = (min(box[0], narrow - (box[2] - box[0])) if x0 >= 0.5 else box[0]), narrow
    if H > W and name in ("upper", "lower", "center", "top", "bottom"):
        box[0], box[2] = centred(box[0], box[2], W)
    return *(round(v) for v in box), just, align


def sizes_for(c, W, H, zone, band, brand, words):
    """The type sizes this cue needs to stay in its zone, as CSS variables; "" when the brand's own sizes fit."""
    kind, ct, scale = c.get("kind", "title"), c.get("content") or {}, brand.get("type_scale_px_1080p") or {}
    k = H / 1080 if W >= H else W / 1080
    floor = scale.get("min_phone_readable", 36) * k
    hero, head, body = (scale.get(name, size) * k for name, size in (("hero", 120), ("headline", 72), ("body", 44)))
    x0, y0, x1, y1, *_ = zone_box(c.get("zone", "center"), W, H, zone, band)
    if kind == "takeover":
        x0, y0, x1, y1 = zone.box[0], zone.box[1], zone.right_at(zone.box[3]), zone.box[3]
    width, height, title, sub = x1 - x0, y1 - y0, heading(ct), ct.get("subtitle") or ""
    if c.get("zone") in ("top", "bottom"):  # it grows toward the middle of the frame, which is free
        height = max(height, 0.4 * ((band[1] - 20 if band else zone.box[3]) - zone.box[1]))
    under = [(sub, body, 1.25, 10 * k)] if sub else []
    if kind in ("title", "takeover"):
        big = head if c.get("zone") in ("upper", "lower") and kind == "title" else hero
        blocks = [(title, big, 0.98, 0.28 * big)] + under
    elif kind == "bullet":
        items = ct.get("items") or [title]
        width, height = width - 104 * k, height - 58 * k
        blocks = ([(title, head, 1.02, 0)] if ct.get("items") and title else []) + [(i, body, 1.3, 8 * k) for i in items] + [("", floor, 0, 8 * k)]
    elif kind == "word-highlight":
        width, height = width - 76 * k, height - 58 * k
        blocks = [(" ".join(f"{w['text']}i" for w in words_in(words, c["start"], c["end"])), head, 1.3, 0)]  # i: the margin around a word
    elif kind == "now-playing":
        width, height = width - (220 if ct.get("src") else 76) * k, height - 58 * k
        blocks = [(title, body, 1.02, 0), (ct.get("artist") or "", floor, 1.25, 4 * k)]
    elif kind in ("side-card", "step", "lower-third"):
        width, height = width - (76 + (120 if ct.get("icon") else 0) + (26 if kind == "lower-third" else 0)) * k, height - 58 * k
        blocks = [(title, head, 1.02, 0)] + under
    else:
        return ""
    by, fits = fit([b for b in blocks if b[0] or b[3]], width, height, floor)
    if not fits:
        print(f"warning: {c['id']}: its text is too long for zone {c.get('zone', 'center')} ({x1 - x0:.0f}x{y1 - y0:.0f} px); shorten it, or give the cue "
              f"zone center in the beat sheet")
    if by == 1:
        return ""
    return "".join(f"--{name}:{max(min(px, floor), px * by):.0f}px;" for name, px in (("hero", hero), ("headline", head), ("body", body)))


def zone_div(cid, name, W, H, inner, zone, band=None, sizes=""):
    x0, y0, x1, y1, just, align = zone_box(name, W, H, zone, band)
    style = f"left:{x0}px;top:{y0}px;width:{x1 - x0}px;height:{y1 - y0}px;justify-content:{just};align-items:{align};{sizes}"
    return f'<div class="zone z-{name}" style="{style}">{inner}</div>'


def cue_timing(cid, c, has_video):
    """The attributes of a cue's own element. Around a video it carries no times: the renderer reads a timed video's source
    frames from the video alone and freezes one that sits inside another timed element, so the cue's fades hide it instead."""
    if has_video:
        return f'id="{cid}" class="{{}}"'
    return f'id="{cid}" class="clip {{}}" data-start="{ftime(c["start"])}" data-duration="{ftime(c["end"] - c["start"])}"'


def video_tags(cid, src, start, end, ct, css_text=""):
    """A clip in its slot from media_start, repeated end to end when the sheet says it loops."""
    at, begin, tags = start, float(ct.get("media_start", 0)), []
    style = f' style="{css_text}"' if css_text else ""
    length = (ct.get("clip_seconds") or 0) - begin if ct.get("fill") == "loop" else 0
    while at < end - 1e-6:
        until = min(end, at + length) if length > 0.1 else end
        media = f' data-media-start="{ftime(begin)}"' if begin else ""
        tags.append(f'<video id="{cid}-video{len(tags) or ""}" src="{esc(src)}" muted playsinline data-start="{ftime(at)}" data-duration="{ftime(until - at)}"{media} '
                    f'class="clip"{style}></video>')
        at = until
    return "".join(tags)


def lift_html(cid, c, ct, W):
    """Part of the footage, cropped and drawn large: the gauge, the button, the line of code being named."""
    x0, y0, x1, y1 = ct["crop"]
    w = round(ct.get("width", 0.8) * W)
    h = round(w * (y1 - y0) / (x1 - x0) / ct.get("aspect", 16 / 9))
    full = w / (x1 - x0)
    style = f"width:{full:.0f}px;left:{-x0 * full:.0f}px;top:{-y0 * h / (y1 - y0):.0f}px;"
    video = ct["src"].lower().endswith(VIDEO_EXT)
    media = (video_tags(cid, ct["src"], c["start"], c["end"], ct, style) if video
             else f'<img src="{esc(ct["src"])}" alt="" style="{style}" />')
    return f'<div {cue_timing(cid, c, video).format("lift")} style="width:{w}px;height:{h}px;">{media}</div>'


def bug_html(brand, asset, zone, W, H, dur, band):
    """The brand's mark in one corner for the whole piece: "logo": {"bug": {"file", "corner", "size_px"}}."""
    bug = (brand.get("logo") or {}).get("bug") or {}
    if not bug.get("file"):
        return ""
    k = H / 1080 if W >= H else W / 1080
    size, corner = round(bug.get("size_px", 72) * k), bug.get("corner", "bottom-right")
    x0, y0, x1, y1 = zone.box
    top = y0 if corner.startswith("top") else (min(y1, band[1] - 12) if band else y1) - size
    left = x0 if corner.endswith("left") else zone.right_at(top + size) - size
    return (f'<img id="bug" class="clip" src="{asset}" alt="{esc(brand.get("name"))}" data-start="0" data-duration="{ftime(dur)}" '
            f'style="left:{left:.0f}px;top:{top:.0f}px;width:{size}px;height:{size}px;" />')


def words_in(words, s, e):
    return [w for w in words if w["start"] >= s - 0.05 and w["start"] < e]


def cue_html(c, W, H, words, zone_px, band=None, sizes=""):
    cid, kind, ct = c["id"], c.get("kind", "title"), c.get("content") or {}
    dur = ftime(c["end"] - c["start"])
    timing = f'class="clip" data-start="{ftime(c["start"])}" data-duration="{dur}"'
    head = heading(ct)
    title = f'<div class="t-title" dir="auto">{esc(head)}</div>' if head else ""
    sub = f'<div class="t-sub" dir="auto">{esc(ct.get("subtitle"))}</div>' if ct.get("subtitle") else ""
    icon = f'<img class="icon" src="{esc(ct["icon"])}" alt="" />' if ct.get("icon") else ""
    zone = c.get("zone", "center")
    if kind == "title":
        spans = "".join(f'<span class="w">{esc(w)}</span>' for w in head.split())
        inner = f'<div id="{cid}" {timing}><div class="hero" dir="{cap.direction(head)}">{spans}</div>{sub}</div>'
    elif kind in ("side-card", "step"):
        inner = (f'<div id="{cid}" class="clip card {kind}" data-start="{ftime(c["start"])}" data-duration="{dur}">'
                 f'<div class="row">{icon}<div>{title}{sub}</div></div></div>')
    elif kind == "lower-third":
        inner = (f'<div id="{cid}" class="clip card lt" data-start="{ftime(c["start"])}" data-duration="{dur}">'
                 f'<div class="bar"></div><div>{title}{sub}</div></div>')
    elif kind == "bullet":
        items = "".join(f'<li class="it" dir="auto">{esc(i)}</li>' for i in ct.get("items", [ct.get("title", "")]))
        inner = (f'<div id="{cid}" class="clip card" data-start="{ftime(c["start"])}" data-duration="{dur}">'
                 f'{title if ct.get("items") else ""}<ul class="bullets">{items}</ul></div>')
    elif kind == "label":
        inner = f'<div id="{cid}" class="clip pill" dir="auto" data-start="{ftime(c["start"])}" data-duration="{dur}">{esc(ct.get("title"))}</div>'
    elif kind == "word-highlight":
        ws = words_in(words, c["start"], c["end"])
        spans = "".join(f'<span class="w" data-t="{w["start"]}"><span class="hl"></span><span class="tx">{esc(w["text"])}</span></span>' for w in ws)
        inner = f'<div id="{cid}" class="clip card band" data-start="{ftime(c["start"])}" data-duration="{dur}" dir="{cap.direction(" ".join(w["text"] for w in ws))}">{spans}</div>'
    elif kind == "image-panel":
        src = ct.get("src", "")
        video = src.lower().endswith(VIDEO_EXT)
        media = (video_tags(cid, src, c["start"], c["end"], ct) if video else f'<img src="{esc(src)}" alt="" />')
        note = f'<div class="cap" dir="auto">{esc(ct.get("label"))}</div>' if ct.get("label") else ""
        inner = (f'<div {cue_timing(cid, c, video).format("card panel")} '
                 f'style="width:{ct.get("width", 0.8) * 100:.0f}%">{media}{note}</div>')
    elif kind == "cover":
        video = ct["src"].lower().endswith(VIDEO_EXT)
        media = video_tags(cid, ct["src"], c["start"], c["end"], ct) if video else f'<img src="{esc(ct["src"])}" alt="" />'
        inner = f'<div {cue_timing(cid, c, video).format("cover")}>{media}</div>'
    elif kind == "lift":
        inner = lift_html(cid, c, ct, W)
    elif kind == "now-playing":
        cover = f'<img src="{esc(ct["src"])}" alt="" />' if ct.get("src") else ""
        artist = f'<div class="t-sub" dir="auto">{esc(ct.get("artist"))}</div>' if ct.get("artist") else ""
        inner = (f'<div id="{cid}" class="clip" data-start="{ftime(c["start"])}" data-duration="{dur}">'
                 f'<div class="card now">{cover}<div>{title}{artist}</div></div></div>')
    elif kind == "takeover":
        inner = (f'<div id="{cid}" class="clip takeover" data-start="{ftime(c["start"])}" data-duration="{dur}">'
                 f'<div class="hero" dir="auto">{esc(head)}</div>{sub}</div>')
    elif kind == "custom":
        inner = f'<div id="{cid}" class="clip" data-start="{ftime(c["start"])}" data-duration="{dur}">{ct.get("html", "")}</div>'
    else:
        inner = f'<div id="{cid}" class="clip card" data-start="{ftime(c["start"])}" data-duration="{dur}">{title}{sub}</div>'
    if c.get("flash"):
        inner = inner.replace(f'id="{cid}"', f'id="{cid}" data-flash', 1)
    if kind == "image-panel":  # the picture leaves room for its label inside the zone
        x0, y0, x1, y1, *_ = zone_box(zone, W, H, zone_px, band)
        sizes += f"--media:{(y1 - y0) - round((110 if ct.get('label') else 30) * min(W, H) / 1080)}px;"
    return zone_div(cid, zone, W, H, inner, zone_px, band, sizes)


def cue_js(c, words):
    cid, kind = c["id"], c.get("kind", "title")
    s, e = c["start"], c["end"]
    if kind == "cover":
        return ""  # in and out on a cut: the jump would show through a fade
    if kind == "punch-in":
        return (f'tl.set("#base-frame", {{scale: {c.get("scale") or 1.12}}}, {s});\n      '
                f'tl.set("#base-frame", {{scale: 1}}, {e});')
    enter = c.get("enter") or ENTER_BY_ZONE.get(c.get("zone", "center"), "fade")
    frm = {**PRESET.get(enter, {}), "opacity": 0}
    ease = EASE_IN.get(enter, "power3.out")
    lines = []
    if kind == "title":
        lines.append(f'tl.fromTo("#{cid} .w", {{opacity: 0, y: 46}}, {{opacity: 1, y: 0, duration: 0.5, ease: "power3.out", stagger: 0.07}}, {s});')
        if (c.get("content") or {}).get("subtitle"):
            lines.append(f'tl.fromTo("#{cid} .t-sub", {{opacity: 0}}, {{opacity: 1, duration: 0.4}}, {s + 0.25});')
    elif kind == "custom":
        raw = (c.get("content") or {}).get("raw")
        if not raw:  # raw scenes own their entrance and exit (hard cuts on the beat)
            lines.append(f'tl.fromTo("#{cid}", {{opacity: 0}}, {{opacity: 1, duration: 0.35, ease: "power2.out"}}, {s});')
        if (c.get("content") or {}).get("js"):
            lines.append("{ const S = %s, E = %s; %s }" % (s, e, c["content"]["js"]))
        if raw:
            return "\n      ".join(lines)
    else:
        lines.append(f'tl.fromTo("#{cid}", {json.dumps(frm)}, {{opacity: 1, x: 0, y: 0, scale: 1, duration: 0.5, ease: "{ease}"}}, {s});')
    if kind == "bullet":
        lines.append(f'tl.fromTo("#{cid} .it", {{opacity: 0, x: -24}}, {{opacity: 1, x: 0, duration: 0.35, stagger: 0.28, ease: "power2.out"}}, {s + 0.25});')
    if kind == "word-highlight":
        for w in words_in(words, s, e):
            lines.append(f'tl.fromTo("#{cid} .w[data-t=\\"{w["start"]}\\"] .hl", {{scaleX: 0}}, {{scaleX: 1, duration: 0.14, ease: "power2.out"}}, {w["start"]});')
    if kind == "now-playing" and (c.get("content") or {}).get("tuck_at"):
        origin = {"left": "0% 100%", "right": "100% 100%"}.get(c.get("zone"), "0% 0%" if c.get("zone") in ("top", "upper") else "50% 100%")
        lines.append(f'tl.to("#{cid} .now", {{scale: 0.62, transformOrigin: "{origin}", duration: 0.45, ease: "power3.inOut"}}, {c["content"]["tuck_at"]});')
    if c.get("to_the_end"):
        return "\n      ".join(lines)
    if c.get("zone") != "full" or kind != "takeover":
        lines.append(f'tl.to("#{cid}", {{opacity: 0, y: {"-16" if c.get("zone") != "top" else "16"}, duration: 0.3, ease: "power2.in"}}, {max(s, e - 0.32)});')
    else:
        lines.append(f'tl.to("#{cid}", {{opacity: 0, duration: 0.3}}, {max(s, e - 0.32)});')
    return "\n      ".join(lines)


def caption_html(k, line, s, e, size, width):
    """One burned caption: a span per word, and a word drawn as notation gets its pictures."""
    def inside(w):
        if w.get("icons"):
            return "".join(f'<img src="{esc(i)}" alt="{esc(w["text"])}" />' for i in w["icons"])
        return f'<span class="tx">{esc(w["text"])}</span>'
    spans = " ".join(f'<span class="w" data-t="{w["start"]}">{inside(w)}</span>' for w in line["words"])
    by, _ = fit([(line["text"], size, 1.2, 0)], width - 0.8 * size, 2.4 * size + 1, 0.6 * size)
    smaller = f' style="font-size:{size * by:.0f}px"' if by < 1 else ""
    return (f'<div id="cap{k}" class="clip cap-line"{smaller} dir="{cap.direction(line["text"])}" data-caption data-start="{ftime(s)}" '
            f'data-duration="{ftime(e - s)}" data-layout-allow-caption-zone><div class="cap-box">{spans}</div></div>')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--beats", required=True); ap.add_argument("--brand", required=True); ap.add_argument("--out", type=output_path, required=True)
    ap.add_argument("--size", default="1920x1080"); ap.add_argument("--fps", type=int, default=60)
    ap.add_argument("--audio"); ap.add_argument("--base"); ap.add_argument("--background", choices=["flat", "grid", "glow", "solid"],
                    help="default: the brand's background.style, else flat")
    ap.add_argument("--captions"); ap.add_argument("--caption-options", help="captions.py --options file: fixes, keep, icons, numbers")
    ap.add_argument("--numbers", choices=cap.CHOICES, help="3 or three, on screen; kept in the caption options (default file: captions.json beside "
                    "the beat sheet), where the caption check and delivery read it")
    ap.add_argument("--edl", help="the caption words are on the source's clock; place them with this cut list")
    ap.add_argument("--faces", help="faces.py's map of the footage; captions keep off it (default: the beat sheet's, else made from --base)")
    ap.add_argument("--profile", help="delivery profile whose safe zone applies (default: the one for this shape)")
    ap.add_argument("--screen", help="portrait: this screen recording as the card on top")
    ap.add_argument("--cutout", help="portrait: the presenter; a plain video is matted once and kept in --matte-cache")
    ap.add_argument("--matte-cache", help="default: mattes/ beside the source")
    ap.add_argument("--title", default="editbay composition")
    ap.add_argument("--words", help="word array for word-highlight cues (defaults to the beat sheet's words)")
    ap.add_argument("--hf-version", default=hf_version.VERSION)
    ap.add_argument("--extra-css", help="a CSS file appended to the generated styles (custom scenes; rerun after edits)")
    ap.add_argument("--asset", action="append", default=[], metavar="NAME=PATH",
                    help="copy a project-local asset into OUT/assets/ without removing existing assets")
    ap.add_argument("--look", help="which of the brand's looks to use (default: the first)")
    ap.add_argument("--remap", default="", help="zone remap for a re-layout, e.g. left=upper,right=lower (vertical cuts)")
    a = ap.parse_args()
    remap = dict(kv.split("=") for kv in a.remap.split(",") if "=" in kv)
    W, H = (int(x) for x in a.size.split("x"))
    sheet = json.load(open(a.beats, encoding="utf-8")); brand = json.load(open(a.brand, encoding="utf-8"))
    has_looks = bool(brand.get("looks"))
    look = a.look or brand.get("look") or next(iter(brand.get("looks") or {}), None)
    look_data = (brand.get("looks") or {}).get(look) if has_looks else None
    if has_looks and not look_data:
        raise SystemExit(f"hf_scaffold: no look {look!r}; the brand has {', '.join(brand['looks'])}")
    caption_muted, caption_accent = (look_caption_colors(a.brand, look_data, brand) if has_looks else
                                     (explicit_color((brand.get("palette") or {}).get("text_muted"), "#b3b3b3"),
                                      explicit_color((brand.get("palette") or {}).get("accent"), "#ffffff")))
    style, _ = ground(brand, a.background)
    base_dir = os.path.dirname(os.path.abspath(a.beats))
    zone_px = safe_zone.load(W, H, a.profile or sheet.get("profile"), base_dir)
    layout = screen_layout(W, H, a.screen) if a.screen or a.cutout else None
    punches = [c for c in sheet["cues"] if c.get("kind") == "punch-in"]
    face = face_box(sheet, base_dir, a, W, H, punches) if a.captions and not layout else None
    band = caption_band(zone_px, W, H, layout, face) if a.captions else None
    caption = caption_colours(brand, caption_muted, caption_accent)
    snap = lambda t: round(t * a.fps) / a.fps  # every clip edge on the frame grid (see ftime)
    dur = snap(sheet["duration"])
    for c in sheet["cues"]:
        c["start"], c["end"] = snap(c["start"]), min(snap(c["end"]), dur)
        c["to_the_end"] = c["end"] >= dur  # no fade out: what the piece ends on is on its last frame
    wpath = a.words or (os.path.join(base_dir, sheet["words"]) if sheet.get("words") else None)
    if a.numbers:
        a.caption_options = a.caption_options or os.path.join(base_dir, "captions.json")
        cap.set_numbers(a.caption_options, a.numbers)
    words = []
    if wpath and os.path.exists(wpath):
        words = cap.load_words(wpath, os.path.join(base_dir, sheet["edl"]) if sheet.get("edl") else None)
        words = cap.normalise(words, numbers=cap.load_options(a.caption_options).get("numbers", True))
    if not os.path.exists(os.path.join(a.out, "hyperframes.json")):
        parent, name = os.path.split(os.path.abspath(a.out))
        env = {**hf_version.cli_env()[0], "HYPERFRAMES_SKIP_SKILLS": "1"}
        subprocess.run([shutil.which("npx") or "npx", "-y", f"hyperframes@{a.hf_version}", "init", name, "--example", "blank", "--non-interactive"],
                       cwd=parent, env=env, capture_output=True)
        package_file = os.path.join(a.out, "package.json")
        if os.path.isfile(package_file):
            # The short command goes through hf.py too: no paid keys, telemetry off, a render record.
            with open(package_file, encoding="utf-8") as f:
                package = json.load(f)
            tool = 'uv run "' + os.path.join(HERE, "hf.py").replace(os.sep, "/") + '"'
            package["scripts"] = {"dev": f"{tool} preview", "check": f"{tool} check . --json",
                                  "snap": f"{tool} snapshot . --review", "render": f"{tool} render . -o renders/full.mp4"}
            with open(package_file, "w", encoding="utf-8") as f:
                json.dump(package, f, indent=2)
    os.makedirs(os.path.join(a.out, "assets"), exist_ok=True)

    def asset(path, name=None):
        if not path:
            return None
        source = os.path.abspath(path)
        if not os.path.isfile(source):
            raise SystemExit(f"hf_scaffold: missing asset: {path}")
        name = (name or os.path.basename(source)).replace("\\", "/")
        if not name or name.startswith("/") or any(part in ("", ".", "..") for part in name.split("/")):
            raise SystemExit("hf_scaffold: asset name must be a relative path without . or .. components")
        dst = os.path.join(a.out, "assets", *name.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if source != os.path.abspath(dst):
            shutil.copy2(source, dst)
        return f"assets/{name}"

    for spec in a.asset:
        if "=" not in spec:
            raise SystemExit("hf_scaffold: --asset must be NAME=PATH")
        name, path = spec.split("=", 1)
        if not name or not path:
            raise SystemExit("hf_scaffold: --asset must include a name and path")
        source = path if os.path.isabs(path) else (os.path.join(base_dir, path) if os.path.isfile(os.path.join(base_dir, path)) else path)
        asset(source, name)

    for c in sheet["cues"]:
        if c.get("zone") in remap:
            c["zone"] = remap[c["zone"]]
        ct = c.get("content") or {}
        ct.setdefault("fill", c.get("fill"))
        if c.get("kind") == "lift" and not ct.get("src") and a.base:  # lift from the footage playing underneath
            ct.update(src=os.path.abspath(a.base), media_start=c["start"])
        for k in ("icon", "src"):
            if ct.get(k) and os.path.exists(os.path.join(base_dir, ct[k])):
                ct[k] = asset(os.path.join(base_dir, ct[k]))
    audio = asset(a.audio); base = asset(a.base)
    if punches and not base:
        raise SystemExit(f"hf_scaffold: {punches[0]['id']} is a punch-in: add --base with the footage it scales (cut/cut.mp4)")
    brand_dir = os.path.dirname(os.path.abspath(a.brand))
    bug_file = ((brand.get("logo") or {}).get("bug") or {}).get("file")
    bug = asset(os.path.join(brand_dir, os.path.expanduser(bug_file))) if bug_file else None
    whole = f'data-start="0" data-duration="{ftime(dur)}"'
    body = [f'<div id="bg" class="clip" {whole}></div>']
    if style != "flat":
        body.append(f'<div id="bg-glow" class="clip" {whole}></div>')
    if base:  # top level: HyperFrames cannot extract frames from a timed video nested in a timed element
        footage = f'<video id="base" src="{base}" muted playsinline data-start="0" data-duration="{ftime(dur)}" class="clip"></video>'
        body.append(f'<div id="base-frame">{footage}</div>' if punches else footage)
    if layout:
        px_box = lambda b: f"left:{b[0]}px;top:{b[1]}px;width:{b[2]}px;height:{b[3]}px;"
        if a.cutout:
            cutout = asset(matte_for(a.cutout, a.matte_cache or os.path.join(os.path.dirname(os.path.abspath(a.cutout)), "mattes")))
            body.append(f'<video id="cutout" src="{cutout}" muted playsinline {whole} class="clip" style="{px_box(layout["cutout"])}"></video>')
        if a.screen:
            body.append(f'<div id="screen-card" style="{px_box(layout["screen"])}"><video id="screen" src="{asset(a.screen)}" muted playsinline '
                        f'{whole} class="clip"></video></div>')
    shown = [c for c in sheet["cues"] if c.get("kind") not in ("sfx", "brand-bug", "punch-in")]  # nothing to draw
    # Two cues in one zone at once overlap on screen; common when a 16:9 sheet is re-laid out with --remap for 9:16.
    for i, c1 in enumerate(shown):
        for c2 in shown[i + 1:]:
            z = c1.get("zone", "center")
            if z != "full" and z == c2.get("zone", "center") and c1["start"] < c2["end"] - 0.05 and c2["start"] < c1["end"] - 0.05:
                print(f"warning: {c1['id']} and {c2['id']} share zone {z} at {max(c1['start'], c2['start']):g}s; "
                      f"move one (beat sheet zone or --remap)")
    for c in shown:  # words on the whole frame would run under the platform's buttons
        if c.get("zone") == "full" and c.get("kind", "title") not in ("takeover", "cover", "custom", "image-panel", "lift"):
            c["zone"] = "center"
        elif c.get("kind") == "takeover":
            c["zone"] = "full"
    for c in shown if face else []:
        clear = lambda name: not safe_zone.overlap(zone_box(name, W, H, zone_px, band)[:4], face)
        if c.get("zone", "center") != "full" and not c.get("cover_face") and not clear(c.get("zone", "center")):
            free = [name for name in ("left", "right", "top", "bottom", "upper", "lower") if clear(name)]
            print(f"warning: {c['id']}: zone {c.get('zone', 'center')} reaches the speaker's face; " + (f"clear of it: {', '.join(free)}" if free else
                  "no zone is clear of it in this shot, so show the card as a takeover"))
    body += [cue_html(c, W, H, words, zone_px, band, "" if has_looks else sizes_for(c, W, H, zone_px, band, brand, words)) for c in shown]
    if bug:
        body.append(bug_html(brand, bug, zone_px, W, H, dur, band))
    js = [line for line in (cue_js(c, words) for c in punches + shown) if line]
    if style != "flat":
        js.append(f'tl.fromTo("#bg-glow", {{x: -60, y: 30}}, {{x: 60, y: -30, duration: {dur}, ease: "none"}}, 0);')
    if a.captions:
        options, options_dir = cap.load_options(a.caption_options), os.path.dirname(os.path.abspath(a.caption_options or "."))
        absent = cap.missing_icons(options, options_dir)
        if absent:
            raise SystemExit(f"hf_scaffold: caption pictures not found beside {a.caption_options}: {', '.join(absent)}")
        options["icons"] = {p: [asset(os.path.join(options_dir, f), f"notation/{os.path.basename(f)}") for f in files]
                            for p, files in (options.get("icons") or {}).items()}
        for k, line in enumerate(cap.group(cap.load_words(a.captions, a.edl), 24 if H > W else 42, **options)):
            s, e = snap(line["start"]), max(snap(min(line["end"], dur)), snap(line["start"]) + 1 / a.fps)
            body.append(caption_html(k, line, s, e, caption_px(W, H), band[2] - band[0]))
            line = line["words"]
            caption_js = []
            for i, w in enumerate(line):
                if i:
                    previous = line[i - 1]
                    previous_selector = f'#cap{k} .w[data-t=\\"{previous["start"]}\\"]'
                    caption_js.append(f'tl.to("{previous_selector}", {{color: {json.dumps(caption[1])}, duration: 0.12, ease: "none"}}, {w["start"]});')
                selector = f'#cap{k} .w[data-t=\\"{w["start"]}\\"]'
                caption_js.append(f'tl.to("{selector}", {{color: {json.dumps(caption[2])}, duration: 0.12, ease: "none"}}, {w["start"]});')
            js += caption_js
    if audio:
        body.append(f'<audio id="mix" src="{audio}" data-start="0" data-duration="{ftime(dur)}" data-volume="1"></audio>')
    extra_css = ("\n/* Inlined from " + os.path.basename(a.extra_css) + "; rerun hf_scaffold.py after editing that file. */\n"
                 + open(a.extra_css, encoding="utf-8").read()) if a.extra_css else ""
    if has_looks:
        look_styles(a.brand, look_data, a.out, look)
        links = (f'<link rel="stylesheet" href="{html.escape(look_data["css"], quote=True)}" />\n'
                 '    <link rel="stylesheet" href="brand/shell/shell.css" />')
        root_class = "cb-frame cb-frame--v" if H > W else "cb-frame cb-frame--w"
    else:
        links = ('<link rel="preconnect" href="https://fonts.googleapis.com" />'
                 '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />\n    ' + google_fonts(brand))
        root_class = ""
    extra_notice = (f"<!-- extra CSS is inlined from {os.path.basename(a.extra_css)}; rerun hf_scaffold.py after edits -->"
                    if a.extra_css else "")
    doc = f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={W}, height={H}" />
    <title>{esc(a.title)}</title>
    <script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
    {links}
    <style>{css(brand, W, H, style, zone_px, band or caption_band(zone_px, W, H), caption)}{extra_css}
    </style>
  </head>
  <body>
    <!-- scaffolded by editbay hf_scaffold.py from {os.path.basename(a.beats)}; brand {brand.get('id')} -->
    {extra_notice}
    <div id="root" class="{root_class}" data-composition-id="main" data-start="0" data-duration="{ftime(dur)}" data-fps="{a.fps}" data-width="{W}" data-height="{H}">
      {chr(10).join('      ' + b for b in body).strip()}
    </div>
    <script>
      window.__timelines = window.__timelines || {{}};
      const tl = gsap.timeline({{ paused: true }});
      {(chr(10) + '      ').join(js)}
      window.__timelines["main"] = tl;
    </script>
  </body>
</html>
"""
    open(os.path.join(a.out, "index.html"), "w", encoding="utf-8").write(doc)
    side = [f for f in os.listdir(base_dir) if f.endswith(".motion.json")]
    if side:
        shutil.copy2(os.path.join(base_dir, side[0]), os.path.join(a.out, "index.motion.json"))
    print(f"wrote {os.path.join(a.out, 'index.html')}: {len(sheet['cues'])} cues, {W}x{H}@{a.fps}, {dur}s"
          + (", captions" if a.captions else "") + (f", audio {audio}" if audio else "")
          + (", motion sidecar" if side else "") + (f"; look {look}" if has_looks else "")
          + (f"; extra CSS inlined from {os.path.basename(a.extra_css)} — rerun scaffold after edits" if a.extra_css else ""))


if __name__ == "__main__":
    main()
