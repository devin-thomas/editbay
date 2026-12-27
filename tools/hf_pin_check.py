#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["uppercut-subprocess-runner>=1.1.1", "uppercut-revisioned-file>=1.0.0", "uppercut-ffmpeg-loudness>=1.1.0"]
# ///
"""Prove a HyperFrames version before the pin in hf_version.py moves: render a small fixture and measure the picture and sound.

Why: a HyperFrames release once rendered the first frame of nearly every graded clip without its grade (0.8.145; 0.8.79
does the same), and it shipped in finished masters because every still anyone looked at was from the middle of a shot.
The fixture holds what broke before: two graded clips, a one-frame flash, a mapped font, a clip with transparency and a
mix at a known loudness. 6 s at 640x360, so a version costs about a minute.

Usage:
  hf_pin_check.py                                     the pinned version, on this machine
  hf_pin_check.py --versions 0.8.79,0.10.75           each version, plus how far their pictures differ
  hf_pin_check.py --host NAME --out DIR               render on a configured render host (hf.py render --host)
  hf_pin_check.py --file RENDER.mp4                   measure a render of the fixture that exists already
Checks per version: the first frame of each clip matches its second, the grade is applied, the flash is on exactly one
frame, transparency shows the background, the text is drawn, and --window gives the full render's frames. It prints how
far the render moved the mix's loudness. Writes OUT/pin-check.json. Exit 1 when a check fails on the last version given.
"""
import argparse, json, math, os, subprocess, sys

from ffpin import FFMPEG
from hf_version import VERSION
from output_path import output_path

HERE = os.path.dirname(os.path.abspath(__file__))
W, H, FPS, SECONDS = 640, 360, 30, 6
CLIPS = {"a": (0, (200, 60, 40)), "b": (60, (40, 160, 70))}  # first frame, colour before the grade
ALPHA_START, FLASH, GROUND, ALPHA_COLOUR = 120, 90, (16, 40, 96), (230, 200, 40)
WINDOW = (1.5, 3.5)  # holds a cut and the flash
SMALL = (160, 90)


def graded(rgb):
    """The fixture's LUT swaps red and blue, so an ungraded frame cannot be mistaken for a graded one."""
    return rgb[2], rgb[1], rgb[0]


def ffmpeg(*args):
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", *args], check=True)


def build(folder):
    """Write the fixture project into folder."""
    assets = os.path.join(folder, "assets")
    os.makedirs(assets, exist_ok=True)
    for name, (_, colour) in CLIPS.items():
        ffmpeg("-f", "lavfi", "-i", f"color=c=0x{'%02x%02x%02x' % colour}:s={W}x{H}:r={FPS}:d=2.5", "-c:v", "libx264", "-crf", "8",
               "-pix_fmt", "yuv420p", "-vf", "scale=out_color_matrix=bt709", "-colorspace", "bt709", os.path.join(assets, f"{name}.mp4"))
    # opaque on the right half, transparent on the left
    ffmpeg("-f", "lavfi", "-i", f"color=c=0x{'%02x%02x%02x' % ALPHA_COLOUR}:s={W}x{H}:r={FPS}:d=2.5,format=rgba,"
           f"geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='if(gte(X,{W // 2}),255,0)'",
           "-c:v", "libvpx-vp9", "-crf", "10", "-b:v", "0", "-pix_fmt", "yuva420p", "-auto-alt-ref", "0", os.path.join(assets, "alpha.webm"))
    # tone bursts over noise: a mix with transients, at about -16 LUFS
    ffmpeg("-f", "lavfi", "-i", f"sine=f=220:r=48000:d={SECONDS}", "-f", "lavfi", "-i", f"anoisesrc=c=pink:r=48000:d={SECONDS}:a=0.4:seed=7",
           "-filter_complex", "[0]volume='if(lt(mod(t,0.5),0.08),4,0.6)':eval=frame[t];[t][1]amix=2:normalize=0,volume=0.75,"
           "alimiter=limit=0.8:level=disabled,aformat=channel_layouts=stereo[m]",
           "-map", "[m]", "-c:a", "pcm_s16le", os.path.join(assets, "mix.wav"))
    n = 9
    with open(os.path.join(assets, "swap.cube"), "w", encoding="utf-8") as f:
        f.write(f"LUT_3D_SIZE {n}\n")
        for b in range(n):
            for g in range(n):
                for r in range(n):
                    f.write("%.5f %.5f %.5f\n" % (b / (n - 1), g / (n - 1), r / (n - 1)))
    grade = json.dumps({"lut": {"src": "assets/swap.cube", "intensity": 1}}).replace('"', "&quot;")
    at = lambda frame: f"{frame / FPS:.6f}"
    videos = "\n".join(f'<video id="clip-{k}" class="clip fill" src="assets/{k}.mp4" muted playsinline data-start="{at(s)}" '
                       f'data-duration="{at(60)}" data-track-index="0" data-color-grading="{grade}"></video>' for k, (s, _) in CLIPS.items())
    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<title>Pin fixture</title>
<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<style>
html, body {{ margin: 0; background: rgb{GROUND}; }}
#root {{ position: relative; width: {W}px; height: {H}px; overflow: hidden; background: rgb{GROUND}; }}
.fill {{ position: absolute; left: 0; top: 0; width: {W}px; height: {H}px; }}
#flash {{ background: #fff; z-index: 5; }}
#label {{ position: absolute; left: 24px; top: 290px; font-family: "JetBrains Mono"; font-size: 40px; color: #fff; z-index: 6; }}
</style>
</head>
<body>
<div id="root" data-composition-id="main" data-start="0" data-duration="{SECONDS}" data-fps="{FPS}" data-width="{W}" data-height="{H}">
{videos}
<video id="clip-alpha" class="clip fill" src="assets/alpha.webm" muted playsinline data-start="{at(ALPHA_START)}" data-duration="{at(60)}" data-track-index="0"></video>
<div id="flash" class="clip fill" data-start="{at(FLASH)}" data-duration="{at(1)}" data-track-index="1"></div>
<div id="label" class="clip" data-start="0" data-duration="{SECONDS}" data-track-index="2">Hamburg 0123</div>
<audio id="mix" src="assets/mix.wav" data-start="0" data-duration="{SECONDS}" data-track-index="3" data-volume="1"></audio>
</div>
<script>
window.__timelines = window.__timelines || {{}};
const tl = gsap.timeline({{ paused: true }});
tl.fromTo("#label", {{ opacity: 0.9 }}, {{ opacity: 1, duration: {SECONDS}, ease: "none" }}, 0);
window.__timelines["main"] = tl;
</script>
</body>
</html>
"""
    with open(os.path.join(folder, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)


def frames(path):
    """Every frame at 160x90, RGB bytes."""
    raw = subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-i", path, "-an", "-vf", f"scale={SMALL[0]}:{SMALL[1]}:flags=area", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    size = SMALL[0] * SMALL[1] * 3
    return [raw[i:i + size] for i in range(0, len(raw) - size + 1, size)]


def apart(a, b):
    """Mean absolute difference per channel, 0 to 255."""
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def patch(frame, x0, y0, x1, y1):
    """Mean colour of a box given in fractions of the frame."""
    w, h = SMALL
    px = [(y * w + x) * 3 for y in range(int(y0 * h), int(y1 * h)) for x in range(int(x0 * w), int(x1 * w))]
    return tuple(sum(frame[i + c] for i in px) / len(px) for c in range(3))


def measure(shots):
    """The picture checks on the fixture's frames: [{check, ok, detail}]."""
    out = []

    def add(check, ok, detail):
        out.append({"check": check, "ok": bool(ok), "detail": detail})
    add("frame count", len(shots) == FPS * SECONDS, f"{len(shots)} frames, {FPS * SECONDS} expected")
    if len(shots) < FPS * SECONDS:
        return out
    starts = {f"clip {k}": s for k, (s, _) in CLIPS.items()} | {"alpha clip": ALPHA_START}
    jumps = {k: apart(shots[s], shots[s + 1]) for k, s in starts.items()}
    add("first frame of each clip", max(jumps.values()) < 2,
        "; ".join(f"{k} frame {starts[k]} differs from the next by {v:.1f}" for k, v in jumps.items()))
    for k, (s, colour) in CLIPS.items():
        got, want = patch(shots[s + 20], 0.1, 0.1, 0.9, 0.6), graded(colour)
        add(f"grade on clip {k}", math.dist(got, want) < 30, f"rgb {tuple(round(v) for v in got)}, graded colour is {want}")
    white = [min(patch(shots[f], 0.1, 0.1, 0.9, 0.6)) for f in (FLASH - 1, FLASH, FLASH + 1)]
    add("one-frame flash", white[1] > 240 and max(white[0], white[2]) < 200,
        f"darkest channel at frames {FLASH - 1}, {FLASH}, {FLASH + 1}: " + ", ".join(f"{v:.0f}" for v in white))
    left, right = (patch(shots[ALPHA_START + 20], *box) for box in ((0.05, 0.1, 0.4, 0.6), (0.6, 0.1, 0.95, 0.6)))
    add("transparency", math.dist(left, GROUND) < 30 and math.dist(right, ALPHA_COLOUR) < 30,
        f"clear half rgb {tuple(round(v) for v in left)}, filled half {tuple(round(v) for v in right)}")
    word, ground = patch(shots[ALPHA_START + 20], 0.04, 0.82, 0.45, 0.93), patch(shots[ALPHA_START + 20], 0.05, 0.1, 0.4, 0.6)
    add("text", sum(word) - sum(ground) > 30, f"mean rgb rises by {sum(word) - sum(ground):.0f} where the text is")
    return out


def loudness(path):
    from loudness import measure, record
    return record(path, measure(path))


def render(project, out, version, host, window=None):
    cmd = [sys.executable, os.path.join(HERE, "hf.py"), "render", project, "-o", out, "--quality", "high"]
    cmd += ["--host", host] if host else []
    cmd += ["--window", f"{window[0]}:{window[1]}"] if window else []
    return subprocess.run(cmd, env=dict(os.environ, EDITBAY_HF_VERSION=version)).returncode


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--versions", default=VERSION, help="comma-separated; the last one is the candidate")
    ap.add_argument("--host", help="a render host from the config")
    ap.add_argument("--out", type=output_path, default="hf-pin-check")
    ap.add_argument("--file", help="measure this render of the fixture instead of rendering")
    ap.add_argument("--build-only", action="store_true", help="write the fixture project into --out and stop")
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    project = os.path.join(out, "fixture")
    if not a.file:
        build(project)
        if a.build_only:
            print(project)
            return 0
        source = loudness(os.path.join(project, "assets", "mix.wav"))
    report, pictures = {}, {}
    for version in ([a.file] if a.file else a.versions.split(",")):
        full = a.file or os.path.join(out, f"full-{version}.mp4")
        if not a.file and render(project, full, version, a.host):
            report[version] = {"checks": [{"check": "render", "ok": False, "detail": "hf.py render failed; its output is above"}]}
            continue
        pictures[version] = frames(full)
        entry = report[version] = {"checks": measure(pictures[version])}
        if a.file:
            continue
        got = loudness(full)
        entry["loudness"] = {"mix": source, "render": got, "change_lu": round(got["integrated_lufs"] - source["integrated_lufs"], 2)}
        part = os.path.join(out, f"window-{version}.mp4")
        if tuple(int(x) for x in version.split(".")[:3]) >= (0, 8, 222):
            if render(project, part, version, a.host, WINDOW):
                entry["checks"].append({"check": "window", "ok": False, "detail": "the window render failed"})
            else:
                got, first = frames(part), round(WINDOW[0] * FPS)
                same = pictures[version][first:round(WINDOW[1] * FPS)]
                worst = max((apart(x, y) for x, y in zip(got, same)), default=255)
                entry["checks"].append({"check": "window", "ok": len(got) == len(same) and worst < 2,
                                        "detail": f"{len(got)} frames, {len(same)} expected; largest difference from the full render {worst:.2f}"})
    names = list(pictures)
    for older, newer in zip(names, names[1:]):
        gaps = [apart(x, y) for x, y in zip(pictures[older], pictures[newer])]
        changed = [i for i, g in enumerate(gaps) if g >= 2]
        report[newer][f"against {older}"] = {"largest": round(max(gaps, default=0), 2), "frames over 2": changed}
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "pin-check.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1)
    failed = False
    for version, entry in report.items():
        print(f"\n{version}")
        failed = not all(c["ok"] for c in entry["checks"])  # the last version decides
        for c in entry["checks"]:
            print(f"  {'PASS' if c['ok'] else 'FAIL'}  {c['check']}: {c['detail']}")
        if "loudness" in entry:
            m, r = entry["loudness"]["mix"], entry["loudness"]["render"]
            print(f"  sound: mix {m['integrated_lufs']} LUFS, {m['true_peak_dbtp']} dBTP; render {r['integrated_lufs']} LUFS, "
                  f"{r['true_peak_dbtp']} dBTP ({entry['loudness']['change_lu']:+.2f} LU)")
        for key, value in entry.items():
            if key.startswith("against"):
                print(f"  {key}: largest frame difference {value['largest']}; frames over 2: {value['frames over 2'] or 'none'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
