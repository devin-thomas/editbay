#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow", "uppercut-rawvideo-encoder>=1.0.1"]
# ///
"""A diagram that builds a piece at a time, each piece landing on its spoken word.

Usage:
  uv run board_build.py steps SCENE.excalidraw SPEC.json OUT_DIR
      Name the pieces of any Excalidraw scene. Writes OUT_DIR/<slug>.excalidraw (elements renumbered <slug>-0, -1, ...)
      and OUT_DIR/<slug>.steps.json. SPEC:
        {"slug": "pipeline", "length": 30, "fps": 60, "blank": [2], "steps": [
          {"name": "heading", "band": [0, 150]},                      elements whose top edge is in [y0, y1)
          {"name": "left", "box": [0, 200, 560, 760], "word": "upload"},  top-left corner inside [x0, y0, x1, y1)
          {"name": "inputs", "groups": ["g-1", "g-2"], "at": 4.2},
          {"name": "notes", "elements": [47, 48], "effect": "wipe-right", "for": 0.4}]}
      Indices count the scene's elements from 0. Effects: fade (default), wipe-right, wipe-up. Element 0 is the
      backdrop that frames every layer; a scene without one gets one around its drawing. Every other element must be
      in exactly one step: the run names any left over. A second run keeps the at, for and length already in the
      steps file for every step whose name is unchanged, so redrawing never undoes a retime.
  uv run board_build.py retime STEPS.json WORDS.json [--length S] [--lead 0]
      Set each step's "at" to the second its word is spoken (the step's "word", else its name), in order, from a
      word-timed transcript (transcript-reconcile's .words.json). --length is the recording's length.
  uv run board_build.py export STEPS.json... --out DIR [--work DIR]
      One transparent PNG per step in DIR/<slug>/ and the finished still DIR/<slug>.png, drawn by Excalidraw itself
      in a headless browser (Node required; the first run installs the exporter's packages into --work, default
      ~/.cache/editbay/excalidraw-exporter). @uppercut-labs/browser-qa-harness launches it: EDITBAY_BROWSER names a
      Chromium-family browser, else Edge, Chrome or Playwright's Chromium.
  uv run board_build.py render SCENE.excalidraw... --out DIR [--scale 2] [--padding 0] [--svg] [--work DIR]
      Whole scenes to DIR/<name>.png (or .svg), as they are: a board on a page, or a layout to look at. No steps needed.
  uv run board_build.py compose STEPS.json LAYERS_DIR OUT.mp4 [--audio voice.wav]
      Each step starts at its "at" and finishes "for" seconds later. Timing comes from STEPS.json, so a retime needs
      no new export. Writes OUT.build.json, the record verify reads.
  uv run board_build.py verify STEPS.json LAYERS_DIR VIDEO
      The video has length x fps frames, was composed from these layers and this timing, and its last frame matches
      the still in the video's own colour format (at most 0.1 percent of pixels off by more than 24 levels, which
      allows for H.264 edges).
Exit 0: done. Exit 1: a fault, printed with the command that fixes it. Exit 2: bad input.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from ffpin import FFMPEG, FFPROBE
from output_path import output_path

EXPORTER = Path(__file__).resolve().parents[1] / "skills/diagram-build-up/assets/exporter"
MARKER = ".editbay-installed"
EXPORTER_FILES = ("export_layers.mjs", "render.mjs", "layers.js", "index.html", "package.json")


def die(message, code=2):
    print(message, file=sys.stderr)
    sys.exit(code)


def fail(message):
    print("FAIL", message)
    sys.exit(1)


def load(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        die(f"cannot read {path}: {e}")


def dump(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")


def frames_backdrop(first, rest):
    """True when the first element is a rectangle that holds every other element's top-left corner."""
    return (first["type"] == "rectangle" and all(
        first["x"] <= e["x"] <= first["x"] + first["width"] and first["y"] <= e["y"] <= first["y"] + first["height"]
        for e in rest))


def backdrop_for(elements, colour):
    x0 = min(min(e["x"], e["x"] + e.get("width", 0)) for e in elements) - 60
    y0 = min(min(e["y"], e["y"] + e.get("height", 0)) for e in elements) - 60
    x1 = max(max(e["x"], e["x"] + e.get("width", 0)) for e in elements) + 60
    y1 = max(max(e["y"], e["y"] + e.get("height", 0)) for e in elements) + 60
    return {"id": "backdrop", "type": "rectangle", "x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0,
            "strokeColor": "transparent", "backgroundColor": colour, "fillStyle": "solid", "strokeWidth": 1,
            "roughness": 0, "opacity": 100, "groupIds": [], "isDeleted": False}


def steps(a):
    scene, spec = load(a.scene), load(a.spec)
    slug = spec.get("slug", Path(a.scene).stem)
    els = [e for e in scene["elements"] if not e.get("isDeleted")]
    if not els or not spec.get("steps"):
        die("the scene needs elements and the spec needs steps")
    offset = 0  # spec indices count the scene's own elements
    if not frames_backdrop(els[0], els[1:]):
        els.insert(0, backdrop_for(els, scene.get("appState", {}).get("viewBackgroundColor", "#ffffff")))
        offset = 1
    renamed = {e["id"]: f"{slug}-{i}" for i, e in enumerate(els)}
    for i in spec.get("blank", []):
        els[i + offset]["text"] = els[i + offset]["originalText"] = ""
    for e in els:
        e["id"] = renamed[e["id"]]
        if e.get("containerId"):
            e["containerId"] = renamed.get(e["containerId"], e["containerId"])
        for bound in e.get("boundElements") or []:
            bound["id"] = renamed.get(bound["id"], bound["id"])
        for end in ("startBinding", "endBinding"):
            if e.get(end):
                e[end]["elementId"] = renamed.get(e[end]["elementId"], e[end]["elementId"])
    scene["elements"] = els
    target = Path(a.out) / f"{slug}.steps.json"
    before = load(target) if target.exists() else {}
    kept = {s["name"]: s for s in before.get("steps", [])}
    taken, out = {}, []
    for st in spec["steps"]:
        pick = {i + offset for i in st.get("elements", [])}
        for i, e in enumerate(els[1:], 1):
            if any(g in e.get("groupIds", []) for g in st.get("groups", [])):
                pick.add(i)
            if "band" in st and st["band"][0] <= e["y"] < st["band"][1]:
                pick.add(i)
            if "box" in st and st["box"][0] <= e["x"] < st["box"][2] and st["box"][1] <= e["y"] < st["box"][3]:
                pick.add(i)
        if not pick or not all(0 < i < len(els) for i in pick):
            fail(f"step {st['name']!r} picks no element, or one outside the scene: fix its band, box, groups or "
                 "elements in the spec")
        for i in sorted(pick):
            if i in taken:
                fail(f"element {i - offset} is in both {taken[i]!r} and {st['name']!r}: take it out of one")
            taken[i] = st["name"]
        old = kept.get(st["name"], {})
        step = {"name": st["name"], "elements": sorted(pick), "effect": st.get("effect", "fade"),
                "for": st.get("for", old.get("for", 0.5)), "at": st.get("at", old.get("at"))}
        if st.get("word"):
            step["word"] = st["word"]
        out.append(step)
    left = [i for i in range(1, len(els)) if i not in taken]
    if left:
        named = "; ".join(f"element {i - offset} ({els[i]['type']}{' ' + repr(els[i]['text']) if els[i].get('text') else ''}"
                          f" at {els[i]['x']:.0f},{els[i]['y']:.0f})" for i in left)
        fail(f"in no step: {named}. Add each to a step in the spec.")
    length = spec.get("length", before.get("length", round(0.5 + 1.2 * len(out) + 1, 2)))
    for n, step in enumerate(out):
        if step["at"] is None:
            step["at"] = round(0.5 + n * (length - 1.5) / max(1, len(out)), 2)
    dump(Path(a.out) / f"{slug}.excalidraw", scene)
    dump(target, {"board": f"{slug}.excalidraw", "fps": spec.get("fps", 60), "length": length, "steps": out})
    print(f"{slug}: {len(out)} steps, {len(els) - 1} elements -> {target}")


def plain(word):
    return "".join(c for c in word.casefold() if c.isalnum())


def transcript_words(data):
    if isinstance(data, dict):
        data = data.get("words") or [w for s in data.get("segments", []) for w in s.get("words", [])]
    out = [(plain(w.get("text") or w.get("word") or ""), float(w["start"]), float(w["end"])) for w in data]
    return [w for w in out if w[0]]


def retime(a):
    board, words = load(a.steps), transcript_words(load(a.words))
    if not words:
        die(f"{a.words} holds no timed words")
    cursor, missing = 0, []
    for step in board["steps"]:
        wanted = [plain(w) for w in (step.get("word") or step["name"]).split() if plain(w)]
        hit = next((i for i in range(cursor, len(words) - len(wanted) + 1)
                    if wanted and [w[0] for w in words[i:i + len(wanted)]] == wanted), None)
        if hit is None:
            after = words[cursor - 1][1] if cursor else 0
            missing.append(f"step {step['name']!r}: {' '.join(wanted)!r} is not said after {after:.2f} s")
            continue
        step["at"] = round(max(0.0, words[hit][1] - a.lead), 3)
        cursor = hit + len(wanted)
    if missing:
        fail("; ".join(missing) + f'. Set each step\'s "word" to the words as the transcript has them, in the order '
             f"spoken, then: uv run {Path(__file__).resolve()} retime {a.steps} {a.words}")
    last = max(s["at"] + s["for"] for s in board["steps"])
    board["length"] = a.length or round(max(words[-1][2], last) + 1, 3)
    if last > board["length"]:
        fail(f"the last piece finishes at {last:.2f} s, after --length {board['length']:g}: pass the recording's length")
    dump(a.steps, board)
    for step in board["steps"]:
        print(f"{step['at']:8.3f} s  {step['name']}")


def browserless_check(steps_file):
    """Every element of the board is in a step; found here, before anything is installed or launched."""
    board = load(steps_file)
    scene = load(Path(steps_file).parent / board["board"])
    used = {i for s in board["steps"] for i in s["elements"]}
    left = [i for i in range(1, len(scene["elements"])) if i not in used]
    if left:
        fail(f"{board['board']}: elements in no step: {', '.join(map(str, left))}. Run board_build.py steps again with "
             "a spec that covers them.")


def installed(modules, package):
    """Whether node_modules holds a whole install of this package.json. npm writes .package-lock.json there last; the
    marker says which package.json it was for (an install made before 2.0.1 has none, and the packages are the same)."""
    marker = modules / MARKER
    if marker.is_file():
        return marker.read_text(encoding="utf-8") == package
    return (modules / ".package-lock.json").is_file()


def exporter(work):
    """(node, the exporter's folder) with its packages installed. They are installed in a folder of their own and moved in
    whole, so an install that is interrupted, or two that start together, never leave a half one behind."""
    node, npm = shutil.which("node"), shutil.which("npm")
    if not node or not npm:
        fail("Node is not on PATH. Install it (winget install OpenJS.NodeJS.LTS, brew install node, or your package "
             "manager), then run this export again.")
    work = Path(work or os.path.expanduser("~/.cache/editbay/excalidraw-exporter"))
    work.mkdir(parents=True, exist_ok=True)
    for name in EXPORTER_FILES:
        shutil.copy(EXPORTER / name, work / name)
    modules, package = work / "node_modules", hashlib.sha256((EXPORTER / "package.json").read_bytes()).hexdigest()
    if installed(modules, package):
        return node, work
    print(f"installing the exporter's packages into {work} (a few minutes, once)", flush=True)
    with tempfile.TemporaryDirectory(prefix="install-", dir=work, ignore_cleanup_errors=True) as fresh:
        shutil.copy(EXPORTER / "package.json", fresh)
        if subprocess.run([npm, "install", "--no-audit", "--no-fund"], cwd=fresh).returncode:
            fail(f"npm install failed in {fresh}: read its output above, fix, and run this again")
        (Path(fresh) / "node_modules" / MARKER).write_text(package, encoding="utf-8")
        if not installed(modules, package):  # another run may have finished first
            if modules.exists():
                shutil.rmtree(modules)
            os.rename(Path(fresh) / "node_modules", modules)
    return node, work


def render(a):
    for scene in a.scenes:
        if not load(scene).get("elements"):
            die(f"{scene} has no elements to draw")
    node, work = exporter(a.work)
    options = ["--out", str(Path(a.out).resolve()), "--scale", str(a.scale), "--padding", str(a.padding), *(["--svg"] if a.svg else [])]
    sys.exit(subprocess.run([node, str(work / "render.mjs"), *options, *(str(Path(s).resolve()) for s in a.scenes)]).returncode)


def export(a):
    for steps_file in a.steps:
        browserless_check(steps_file)
    node, work = exporter(a.work)
    out = Path(a.out).resolve()
    r = subprocess.run([node, str(work / "export_layers.mjs"), str(out), *(str(Path(s).resolve()) for s in a.steps)])
    sys.exit(r.returncode)


def layer_files(board, layers):
    exported = load(Path(layers) / "steps.json")
    again = f"uv run {Path(__file__).resolve()} export <steps.json> --out {Path(layers).parent}"
    if [s["elements"] for s in exported.get("steps", [])] != [s["elements"] for s in board["steps"]]:
        fail(f"the layers in {layers} were exported from a different set of steps. Export again: {again}")
    files = [Path(layers) / f"{i + 1:02}.png" for i in range(len(board["steps"]))]
    gone = [f.name for f in files if not f.is_file()]
    if gone:
        fail(f"missing layers in {layers}: {', '.join(gone)}. Export again: {again}")
    return exported, files


def fingerprint(board, files):
    h = hashlib.sha256(json.dumps([board["fps"], board["length"], board["steps"]], sort_keys=True).encode())
    for f in files:
        h.update(f.read_bytes())
    return h.hexdigest()


def compose(a):
    from PIL import Image
    from uppercut_rawvideo_encoder import EncodeError, RawVideoEncoder

    board = load(a.steps)
    exported, files = layer_files(board, a.layers)
    fps, length = board["fps"], board["length"]
    size = tuple(exported["size"])
    background = Image.new("RGBA", size, exported["background"])
    layers = []
    for step, f in zip(board["steps"], files):
        image = Image.open(f).convert("RGBA")
        if image.size != size:
            fail(f"{f.name} is {image.size}, the board is {size}: export the layers again")
        layers.append((step, image, image.getbbox()))

    def reveal(step, image, box, p):
        if p >= 1:
            return image
        if step["effect"] == "fade":
            out = image.copy()
            out.putalpha(image.getchannel("A").point(lambda v: int(v * p)))
            return out
        left, top, right, bottom = box
        out = Image.new("RGBA", size)
        if step["effect"] == "wipe-right":
            x = left + round((right - left) * p)
            out.paste(image.crop((0, 0, x, size[1])), (0, 0))
        elif step["effect"] == "wipe-up":
            y = bottom - round((bottom - top) * p)
            out.paste(image.crop((0, y, size[0], size[1])), (0, y))
        else:
            die(f"unknown effect {step['effect']!r} in step {step['name']!r}: fade, wipe-right or wipe-up")
        return out

    # -shortest ends on the last frame: apad keeps a short recording from cutting the video
    audio = ["-i", a.audio] if a.audio else []
    sound = ["-af", "apad", "-c:a", "aac", "-b:a", "192k", "-shortest"] if a.audio else []
    state, raw = None, b""
    try:
        with RawVideoEncoder(a.out, size, fps, crf=18, preset="medium", ffmpeg=FFMPEG, extra_inputs=audio,
                             output_args=["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", *sound, "-movflags",
                                          "+faststart"]) as encoder:
            for n in range(round(length * fps)):
                t = n / fps
                now = tuple(min(1.0, max(0.0, (t - s["at"]) / s["for"])) if s["for"] else float(t >= s["at"])
                            for s, _, _ in layers)
                if now != state:  # most frames hold still: build the picture only when a piece moves
                    frame = background.copy()
                    for p, (step, image, box) in zip(now, layers):
                        if p > 0 and box:
                            frame.alpha_composite(reveal(step, image, box, p))
                    state, raw = now, frame.convert("RGB").tobytes()
                encoder.write(raw)
    except EncodeError as e:
        die(str(e))
    dump(Path(a.out).with_suffix(".build.json"), {"fingerprint": fingerprint(board, files)})
    print(f"wrote {a.out}: {round(length * fps)} frames at {fps} fps, {len(layers)} pieces")


def verify(a):
    from PIL import Image, ImageChops

    board = load(a.steps)
    _, files = layer_files(board, a.layers)
    still = Path(a.layers).resolve().parent / f"{Path(a.layers).resolve().name}.png"
    again = f"uv run {Path(__file__).resolve()} compose {a.steps} {a.layers} {a.video}"
    if not Path(a.video).is_file() or not still.is_file():
        fail(f"{a.video} or the still {still} is missing. Export, then: {again}")
    faults = []
    record = Path(a.video).with_suffix(".build.json")
    if not record.is_file() or load(record).get("fingerprint") != fingerprint(board, files):
        faults.append("stale: the layers or the timing changed after this video was composed")
    r = subprocess.run([FFPROBE, "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                        "stream=nb_read_frames", "-of", "csv=p=0", a.video], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    count, want = int(r.stdout.strip() or 0), round(board["length"] * board["fps"])
    if count != want:
        faults.append(f"{count} frames, the steps file says {want}")
    with tempfile.TemporaryDirectory() as tmp:
        last, even = Path(tmp) / "last.png", Path(tmp) / "still.png"
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-i", a.video, "-vf",
                        f"select=gte(n\\,{max(0, count - 1)})", "-frames:v", "1", str(last)], check=True)
        # the still goes through the video's own 4:2:0 colour: coloured edges differ by that alone
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-i", str(still), "-vf",
                        "pad=ceil(iw/2)*2:ceil(ih/2)*2,format=yuv420p,format=rgb24", "-frames:v", "1", str(even)],
                       check=True)
        shown, want_image = Image.open(last).convert("RGB"), Image.open(even).convert("RGB")
        off = sum(ImageChops.difference(shown, want_image).convert("L").histogram()[25:])
    share = off / (want_image.width * want_image.height)
    if share > 0.001:
        faults.append(f"the last frame differs from the finished still in {share:.3%} of its pixels")
    for fault in faults:
        print("FAIL", fault)
    if faults:
        print("Fix:", again)
        sys.exit(1)
    print(f"ok {a.video}: {count} frames, last frame {share:.4%} off the still")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("steps"); s.add_argument("scene"); s.add_argument("spec"); s.add_argument("out")
    r = sub.add_parser("retime"); r.add_argument("steps"); r.add_argument("words")
    r.add_argument("--length", type=float); r.add_argument("--lead", type=float, default=0.0)
    e = sub.add_parser("export"); e.add_argument("steps", nargs="+"); e.add_argument("--out", type=output_path, required=True)
    e.add_argument("--work")
    d = sub.add_parser("render"); d.add_argument("scenes", nargs="+"); d.add_argument("--out", type=output_path, required=True)
    d.add_argument("--scale", type=float, default=2); d.add_argument("--padding", type=float, default=0)
    d.add_argument("--svg", action="store_true"); d.add_argument("--work")
    c = sub.add_parser("compose"); c.add_argument("steps"); c.add_argument("layers"); c.add_argument("out")
    c.add_argument("--audio")
    v = sub.add_parser("verify"); v.add_argument("steps"); v.add_argument("layers"); v.add_argument("video")
    a = ap.parse_args()
    {"steps": steps, "retime": retime, "export": export, "render": render, "compose": compose, "verify": verify}[a.cmd](a)


if __name__ == "__main__":
    main()
