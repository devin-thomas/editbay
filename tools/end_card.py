#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Put the canonical end card on a rendered video, and prove on the pixels that a video ends on it.

Usage:
  end_card.py IN.mp4 OUT.mp4 --card card-9x16.png [--seconds 2.5] [--fade 0.4]
  end_card.py IN.mp4 OUT.mp4 --brand BRAND.json            the brand's "end_card": {"9x16", "16x9", "seconds"}
  end_card.py --check VIDEO.mp4 --card card-9x16.png       exit 1 unless the last frame is the card
The card is one image, laid full frame over the last --seconds and fading in over --fade, so every video ends on exactly
the same pixels. The audio is copied untouched, so its loudness stays what sound-bed made it.
Why: 11 of 19 videos failed an audit because each build drew the end card again in HTML, with drifting wording, marks and
tails; and a hand-written "this is the end card" record stayed true after the picture had changed.
The check decodes the end of the file and compares the last picture that exists with the card, both 270 px wide: a mean
difference over 6 of 255 fails. Seeking a fixed time back from the end of the file misses it when the audio runs longer.
A card with a name and contact details needs --seconds 5: at 2.5 s a creator asked for double the time.
"""
import argparse, json, os, subprocess, sys

from ffpin import FFMPEG, FFPROBE

DIFFERENCE_MAX, WIDTH = 6.0, 270


def probe(path):
    out = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,r_frame_rate,duration,color_primaries,color_transfer,color_space:format=duration", "-of", "json", path],
                         capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    d = json.loads(out)
    if not d.get("streams"):
        sys.exit(f"end_card: {path} has no picture")
    s = d["streams"][0]
    num, den = s["r_frame_rate"].split("/")
    return {"w": s["width"], "h": s["height"], "rate": s["r_frame_rate"], "fps": float(num) / float(den),
            "seconds": float(s.get("duration") or d["format"]["duration"]),
            "colour": [(o, s.get(k)) for o, k in (("-color_primaries", "color_primaries"), ("-color_trc", "color_transfer"), ("-colorspace", "color_space"))
                       if s.get(k) and s[k] != "unknown"]}


def card_for(brand_path, w, h):
    with open(brand_path, encoding="utf-8") as f:
        entry = json.load(f).get("end_card") or {}
    shape = "9x16" if h > w else "16x9"
    if not entry.get(shape):
        sys.exit(f"end_card: {brand_path} has no \"end_card\": {{\"{shape}\": \"<image>\"}}; add the card's image, or pass --card")
    return os.path.join(os.path.dirname(os.path.abspath(brand_path)), os.path.expanduser(entry[shape])), entry.get("seconds")


def pictures(args, size):
    """Small grey pictures from ffmpeg, each as bytes."""
    w, h = size
    raw = subprocess.run([FFMPEG, "-nostdin", "-v", "error", *args, "-map", "0:v:0", "-vf", f"scale={w}:{h}:flags=area,format=gray", "-f", "rawvideo", "-"],
                         capture_output=True).stdout
    return [raw[i:i + w * h] for i in range(0, len(raw) - w * h + 1, w * h)]


def last_picture(path, seconds, size):
    """The last frame the file really has: decode its end and keep what comes out last, reaching further back if nothing does."""
    for back in (2.0, 10.0, seconds):
        found = pictures(["-ss", f"{max(0.0, seconds - back):.3f}", "-i", path], size)
        if found:
            return found[-1]
    sys.exit(f"end_card: no frame of {path} could be decoded")


def difference(path, card):
    info = probe(path)
    size = (WIDTH, round(WIDTH * info["h"] / info["w"] / 2) * 2)
    shown, wanted = last_picture(path, info["seconds"], size), pictures(["-i", card], size)
    if not wanted:
        sys.exit(f"end_card: could not read the card {card}")
    return sum(abs(a - b) for a, b in zip(shown, wanted[0])) / len(shown)


def apply(source, out, card, seconds, fade):
    info = probe(source)
    start = max(0.0, info["seconds"] - seconds)
    # The card's own stream has no end; the picture's last frame ends the overlay, so no bare frame follows the card.
    graph = (f"[1:v]scale={info['w']}:{info['h']}:flags=lanczos,setsar=1,format=rgba,fade=t=in:st={start:.4f}:d={fade}:alpha=1[card];"
             f"[0:v][card]overlay=0:0:enable='gte(t,{start:.4f})':shortest=1,format=yuv420p[v]")
    tags = [v for pair in info["colour"] for v in pair]
    r = subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-i", source, "-loop", "1", "-framerate", info["rate"], "-i", card,
                        "-filter_complex", graph, "-map", "[v]", "-map", "0:a?", "-c:v", "libx264", "-profile:v", "high", "-preset", "slow",
                        "-crf", "16", "-r", info["rate"], *tags, "-c:a", "copy", "-movflags", "+faststart", out],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        sys.exit(f"end_card: ffmpeg failed: {r.stderr.strip()[-400:]}")
    return start


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video"); ap.add_argument("out", nargs="?")
    ap.add_argument("--card"); ap.add_argument("--brand"); ap.add_argument("--check", action="store_true")
    ap.add_argument("--seconds", type=float); ap.add_argument("--fade", type=float, default=0.4)
    a = ap.parse_args()
    if not a.card and not a.brand:
        ap.error("name the card with --card IMAGE, or --brand BRAND.json")
    if not a.check and not a.out:
        ap.error("name the file to write, or use --check")
    if a.out and os.path.abspath(a.out) == os.path.abspath(a.video):
        ap.error("write to another file; the render without the card is the source for the next one")
    info = probe(a.video)
    card, seconds = (a.card, None) if a.card else card_for(a.brand, info["w"], info["h"])
    if not os.path.isfile(card):
        sys.exit(f"end_card: no card at {card}")
    target = a.video
    if not a.check:
        start = apply(a.video, a.out, card, a.seconds or seconds or 2.5, a.fade)
        target = a.out
        print(f"wrote {a.out}: the card from {start:.2f}s")
    off = difference(target, card)
    passed = off <= DIFFERENCE_MAX
    print(f"{'PASS' if passed else 'FAIL'} end card: the last frame differs from {os.path.basename(card)} by {off:.2f} (at most {DIFFERENCE_MAX:g})"
          + ("" if passed else f"; put it on with: end_card.py {a.video} OUT.mp4 --card {card}"))
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
