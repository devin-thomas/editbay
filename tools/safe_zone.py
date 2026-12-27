#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""One safe zone per delivery profile, read by the scaffold, the logo rows and text_check.

Why: three tools each kept their own 9:16 box, and captions passed every check while sitting under a platform's button
rail. The zone now has one home: "safe_zone" in the delivery profile (the user's config with the project's
editbay.json over it: editbay_config.py), as the share of each edge the platform covers:
  "shorts": {"width": 1080, "height": 1920,
             "safe_zone": {"top": 0.15, "bottom": 0.35, "left": 0.111, "right": 0.178, "rail": {"top": 0.4375, "right": 0.259}}}
rail: from its top down, the platform's buttons cover this larger share of the right edge.
Without profiles in the config the shipped ones (config/config.example.json) apply. The portrait numbers are the ones shorts were measured against on YouTube
Shorts, Reels and TikTok together: x 120-888, y 288-1248, and x <= 800 below y 840 for TikTok's button rail.

Usage:   safe_zone.py [--profile shorts] [--size 1080x1920]       print the zone in px
Import:  zone = safe_zone.load(1080, 1920, profile=None, project=FOLDER); zone.outside([x0, y0, x1, y1]) -> "" or what is outside
"""
import argparse, json, os, subprocess
from dataclasses import dataclass

import editbay_config

EXAMPLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "config", "config.example.json")
DEFAULTS = {
    "portrait": {"width": 1080, "height": 1920, "safe_zone": {"top": 288 / 1920, "bottom": 672 / 1920, "left": 120 / 1080, "right": 192 / 1080,
                                                              "rail": {"top": 840 / 1920, "right": 280 / 1080}}},
    "landscape": {"width": 1920, "height": 1080, "safe_zone": {"top": 0.03, "bottom": 0.03, "left": 0.03, "right": 0.03}},
    "square": {"width": 1080, "height": 1080, "safe_zone": {"top": 0.04, "bottom": 0.04, "left": 0.04, "right": 0.04}},
}


@dataclass(frozen=True)
class Zone:
    name: str
    box: tuple
    rail: tuple | None

    def right_at(self, y1):
        """The right edge content may reach when its bottom edge is at y1."""
        return self.rail[0] if self.rail and y1 > self.rail[1] else self.box[2]

    def outside(self, box, slack=1.0):
        """What part of a px box leaves the zone, in words and px; empty when it is inside."""
        x0, y0, x1, y1 = box
        over = [("left", self.box[0] - x0), ("top", self.box[1] - y0), ("right", x1 - self.box[2]), ("bottom", y1 - self.box[3])]
        found = [f"{px:.0f} px past the {side} edge ({edge:g})" for (side, px), edge in zip(over, self.box) if px > slack]
        if not found and self.rail and x1 > self.rail[0] + slack and y1 > self.rail[1] + slack:
            found = [f"{x1 - self.rail[0]:.0f} px under the button rail (x {self.rail[0]:g} below y {self.rail[1]:g})"]
        return ", ".join(found)


def profiles(project=None, config=None):
    """The delivery profiles for a folder of a project (default: the current folder); the shipped ones when the config has none."""
    known = editbay_config.load(config, project or ".")[0].get("delivery_profiles")
    if not known:
        with open(EXAMPLE, encoding="utf-8") as f:
            known = json.load(f)["delivery_profiles"]
    return {k: v for k, v in known.items() if isinstance(v, dict)}


def size_of(profile):
    if profile.get("width") and profile.get("height"):
        return int(profile["width"]), int(profile["height"])
    size = str(profile.get("size", "")).split("x")
    return (int(size[0]), int(size[1])) if len(size) == 2 else (0, 0)


def shape(w, h):
    return "square" if w == h else "landscape" if w > h else "portrait"


def load(width, height, profile=None, project=None, config=None):
    """The zone for a canvas: the named profile's, else the first profile of this shape that has one, else the default."""
    known = profiles(project, config)
    if profile and profile not in known and profile not in DEFAULTS:
        raise SystemExit(f"safe_zone: no delivery profile {profile!r}; the config has {', '.join(known) or 'none'}")
    name, source = shape(width, height), DEFAULTS[shape(width, height)]
    candidates = [profile] if profile else list(known)
    for key in candidates:
        entry = known.get(key) or DEFAULTS.get(key) or {}
        w, h = size_of(entry)
        if entry.get("safe_zone") and w and shape(w, h) == shape(width, height):
            name, source = key, entry
            break
    edge = source["safe_zone"]
    x = lambda share: round(share * width, 1)
    y = lambda share: round(share * height, 1)
    box = (x(edge.get("left", 0)), y(edge.get("top", 0)), x(1 - edge.get("right", 0)), y(1 - edge.get("bottom", 0)))
    rail = edge.get("rail")
    return Zone(name, box, (x(1 - rail["right"]), y(rail["top"]), box[2], box[3]) if rail else None)


def video_size(path):
    """(width, height) of a video, or None when it cannot be read."""
    from ffpin import FFPROBE
    out = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", path],
                         capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.strip().split(",")
    return (int(out[0]), int(out[1])) if len(out) > 1 and out[0].isdigit() and out[1].isdigit() else None


def overlap(a, b):
    """Whether two boxes (x0, y0, x1, y1) share any of the picture."""
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def covering(box, source, width, height):
    """A box in fractions of the footage, as px of a canvas the footage covers (object-fit: cover, centred)."""
    w, h = source or (width, height)
    k = max(width / w, height / h)
    left, top = (width - w * k) / 2, (height - h * k) / 2
    return [left + box[0] * w * k, top + box[1] * h * k, left + box[2] * w * k, top + box[3] * h * k]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile"); ap.add_argument("--size", default="1080x1920")
    a = ap.parse_args()
    w, h = (int(v) for v in a.size.split("x"))
    zone = load(w, h, a.profile)
    print(json.dumps({"profile": zone.name, "size": [w, h], "box": zone.box, "rail": zone.rail}))


if __name__ == "__main__":
    main()
