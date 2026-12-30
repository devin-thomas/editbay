#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["uppercut-caption-groups>=1.1.0", "uppercut-ffmpeg-loudness>=1.1.0"]
# ///
"""Measure, correct, verify and package the files of a delivery: the videos, captions, chapters (only if valid),
thumbnail candidates, per-platform copy, and a manifest of how every file was made.

Usage:
  deliver.py --out deliver/ --slug five-step-edit-loop \
    --file master=renders/master-4k.mp4 --file review=renders/review.mp4 --file vertical=renders/vertical.mp4 \
    [--profile youtube --profile vertical=shorts] [--config editbay.json] [--project .] \
    --words narration/words.words.json [--captions captions.txt|review/captions.json] \
    [--caption-options beats/captions.json] \
    [--beats beats/beats.resolved.json --chapter-kinds step,chapter] [--chapter "0:00 Intro"] \
    [--thumb-from renders/review.mp4 --thumb-at 6.6,45.8,57.5] [--asset designed-thumb=PATH] \
    [--asset cover=PATH] [--asset-name cover=SLUG-cover.jpg] [--title "..."] [--summary "..."] \
    [--disclosure "..."] [--credit "Music: ..."] [--platform youtube --platform tiktok] [--copy copy.json] \
    [--input master=renders/premaster.mp4] [--step "master=ffmpeg ..."]
  deliver.py --preflight FILE [--profile shorts] [--words W]     measure a file from anywhere before it goes out; in an editbay
                                                                 project it exits 1 until the checks passed on these bytes

Each video is measured against its delivery profile (config delivery_profiles: width, height, fps, target_lufs,
true_peak, max_seconds, max_mb). Loudness, true peak, frame rate, a smaller frame of the same shape and file size are
corrected into <name>.corrected.<ext> beside the original, which keeps its bytes. A wrong shape or an over-long file
stops delivery with the command that fixes it. Then every file whose exact bytes editbay has no check of (tools/records.py) is
verified by verify_report.py, and a failed gate stops delivery. Without a configured profile a landscape file uses youtube
(-14 LUFS, -1 dBTP) and a portrait file uses shorts (the same, 180 s).

Captions: SRT and VTT from the verified word timings (breaks at pauses and sentence ends), from a captions.txt with one
line per caption (re-timed against the words), or from the review page's saved on-screen text
(<project>/review/captions.json is picked up by itself; an empty on-screen field drops that caption). The fixes and kept
names of the burned captions (--caption-options, by default <project>/beats/captions.json) apply to the files too. A
caption is one or two rows of 42 characters; longer text continues in the next caption.
Voice disclosure: <project>/narration/narration.json carries the voice's text and placement for each platform, and the
platforms whose placement is `description` get it in their copy. --disclosure gives another line, such as one for
generated media; it goes where the platform's own setting asks for it.
Chapters follow YouTube's rules (first at 0:00, at least three, each at least 10 s); invalid lists are reported.
Thumbnails from --thumb-at are frame candidates at the source's own shape; designed ones come from thumbnail.py.
"""
import argparse, array, difflib, json, math, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

import edit_project
import records
import retro_scan
from ffpin import FFMPEG
from share import MB, VIDEO, encode_capped, load_config, place, place_over, probe as ffprobe, sha256

import captions
from output_path import output_path

HERE = os.path.dirname(os.path.abspath(__file__))
IMAGES = (".jpg", ".jpeg", ".png", ".webp")
PREVIEW = re.compile(r"review|preview|proof|draft", re.I)
QUIET_DB = -55.0
ROW = 42  # characters in one row of a caption file; a caption has at most two
DEFAULT_PROFILES = {"youtube": {"target_lufs": -14, "true_peak": -1.0},
                    "shorts": {"target_lufs": -14, "true_peak": -1.0, "max_seconds": 180},
                    "as-rendered": {"target_lufs": -14, "true_peak": -1.0}}   # a frame none of the configured profiles has
# Copy limits are characters. Recheck them against each platform's help pages when a platform rejects a post.
PLATFORMS = {
    "youtube": {"title_max": 100, "text_max": 5000},
    "youtube-shorts": {"title_max": 100, "text_max": 5000, "max_seconds": 180, "claim_warning_over_seconds": 60},
    "tiktok": {"text_max": 2200, "disclosure": "caption"},
    "instagram-reels": {"text_max": 2200},
    "x": {"text_max": 280, "url_length": 23},
    "bluesky": {"text_max": 300},
    "threads": {"text_max": 500},
    "linkedin": {"text_max": 3000},
}


def mmss(t):
    t = int(round(t)); return f"{t // 60}:{t % 60:02d}" if t < 3600 else f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"


def opener(path):
    command = "ii" if sys.platform == "win32" else "open" if sys.platform == "darwin" else "xdg-open"
    return f'{command} "{path}"'


def shell(argv):
    return " ".join(f'"{a}"' if re.search(r"[\s\\]", a) or not a else a for a in map(str, argv))


# ---------- captions ----------

def caption_options(path):
    """The fixes and kept names of the burned captions. A phrase drawn as a picture there stays as words in a file."""
    return {k: v for k, v in captions.load_options(path).items() if k != "icons"}


def cues_from_words(words, options):
    return [(c["start"], c["end"], c["text"]) for c in captions.group(words, **options)]


def cues_from_lines(path, words):
    """One caption per line of the file, timed by matching its words to the spoken ones, however each side splits them."""
    plain = lambda t: re.sub(r"[^\w']+", "", t.casefold())
    with open(path, encoding="utf-8-sig") as f:
        lines = [l.strip() for l in f if l.strip()]
    tokens = [(n, plain(t)) for n, line in enumerate(lines) for t in line.split() if plain(t)]
    spoken, times = [plain(w["text"]) for w in words], {}

    def heard(n, word):
        start, end = times.get(n, (word["start"], word["end"]))
        times[n] = (min(start, word["start"]), max(end, word["end"]))
    for tag, a1, a2, b1, b2 in difflib.SequenceMatcher(None, [t for _, t in tokens], spoken, autojunk=False).get_opcodes():
        if tag == "equal":
            for k in range(a2 - a1):
                heard(tokens[a1 + k][0], words[b1 + k])
        elif tag == "replace":  # "example.com" against "example" ".com": the same letters in other pieces
            ours = [i for i in range(a1, a2) for _ in tokens[i][1]]
            theirs = [i for i in range(b1, b2) for _ in spoken[i]]
            letters = difflib.SequenceMatcher(None, "".join(t for _, t in tokens[a1:a2]), "".join(spoken[b1:b2]), autojunk=False)
            for block in letters.get_matching_blocks():
                for i in sorted(set(ours[block.a:block.a + block.size])):
                    at = [k for k in range(block.size) if ours[block.a + k] == i]
                    if len(at) == len(tokens[i][1]) and (len(at) > 2 or block.size == len(ours)):
                        for word in {theirs[block.b + k] for k in at}:
                            heard(tokens[i][0], words[word])
    missing = [f"line {n + 1} {lines[n]!r}" for n in range(len(lines)) if n not in times]
    if missing:
        raise SystemExit(f"deliver: {path}: no spoken words match {', '.join(missing)}; keep at least one spoken word "
                         f"of the sentence in each line")
    return [(*times[n], line) for n, line in enumerate(lines)]


def apply_review(cues, path):
    """The review page saves only the rows a person touched: on_screen replaces that cue, empty removes it."""
    with open(path, encoding="utf-8") as f:
        rows = json.load(f)
    out = list(cues)
    for row in rows:
        text = (row["on_screen"] if "on_screen" in row else row.get("corrected") or row.get("heard", "")).strip()
        overlap = [c for c in out if c[0] < row["end"] - 0.02 and c[1] > row["start"] + 0.02]
        out = [c for c in out if c not in overlap]
        if text:
            out.append((row["start"], row["end"], text))
    return sorted(out)


def fitted(start, end, text):
    """The captions one text needs: itself when it fits two rows, else its halves, sharing the time by length."""
    words = text.split()
    if len(" ".join(words)) <= ROW or len(words) < 2:
        return [(start, end, " ".join(words))]
    halves = min(((" ".join(words[:i]), " ".join(words[i:])) for i in range(1, len(words))), key=lambda h: abs(len(h[0]) - len(h[1])))
    if max(map(len, halves)) <= ROW:
        return [(start, end, " ".join(words))]
    middle = round(start + (end - start) * len(halves[0]) / sum(map(len, halves)), 3)
    return fitted(start, middle, halves[0]) + fitted(middle, end, halves[1])


def write_captions(out, slug, cues):
    lines = [{"start": s, "end": e, "text": t, "words": [{"text": w} for w in t.split()]} for cue in cues for s, e, t in fitted(*cue)]
    srt, vtt = os.path.join(out, f"{slug}.en.srt"), os.path.join(out, f"{slug}.en.vtt")
    write(srt, captions.srt(lines, ROW))
    write(vtt, captions.vtt(lines, ROW))
    return [srt, vtt]


def write(path, text):
    """Replace the file at path. A link there is replaced too, so nothing is written through it."""
    tmp = f"{path}.part"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


# ---------- measuring and correcting ----------

def probe(path):
    d = ffprobe(path)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), {})
    a = next((s for s in d["streams"] if s["codec_type"] == "audio"), {})
    num, _, den = v.get("r_frame_rate", "0/1").partition("/")
    fps = round(float(num) / float(den or 1), 3) if v and float(den or 1) else 0
    width, height = v.get("width", 0), v.get("height", 0)
    rotation = next((abs(int(x.get("rotation", 0))) for x in v.get("side_data_list", []) if "rotation" in x), 0)
    if rotation in (90, 270):
        width, height = height, width
    return {"duration": round(float(d["format"]["duration"]), 3), "width": width, "height": height, "fps": fps,
            "video": f"{v.get('codec_name')} {width}x{height} {fps:g}fps",
            "audio": f"{a.get('codec_name')} {a.get('sample_rate')} Hz" if a else None,
            "subtitles": any(s["codec_type"] == "subtitle" for s in d["streams"])}


_MEASURED = {}


def loudness(path):
    """Integrated loudness and true peak, measured once per version of a file."""
    key = sha256(path)
    if key not in _MEASURED:
        _MEASURED[key] = measure_loudness(path)
    return _MEASURED[key]


def measure_loudness(path):
    # loudness.py's printed line and its JSON would race on stdout: give the JSON its own file.
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "lu.json")
        subprocess.run([sys.executable, os.path.join(HERE, "loudness.py"), str(path), "--json", out],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
        try:
            with open(out, encoding="utf-8") as f:
                lu = json.load(f)[0]
        except (OSError, ValueError, IndexError):
            return None
    if lu.get("integrated_lufs") is None:
        return None
    return {"lufs": lu["integrated_lufs"], "true_peak_dbtp": lu["true_peak_dbtp"]}


def levels(path):
    """Level in dBFS of every 50 ms of the audio."""
    raw = subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "8000", "-f",
                          "s16le", "-"], capture_output=True).stdout
    samples = array.array("h", raw[:len(raw) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    out = []
    for i in range(0, len(samples) - 399, 400):
        power = sum(x * x for x in samples[i:i + 400]) / 400
        out.append(10 * math.log10(power / 32768 ** 2) if power else -120.0)
    return out


def listen(path, words):
    """Silence at each end, and whether anything plays under the pauses."""
    db = levels(path)
    if not db:
        return {}
    head = next((i for i, x in enumerate(db) if x > QUIET_DB), len(db))
    tail = next((i for i, x in enumerate(reversed(db)) if x > QUIET_DB), len(db))
    if words:
        gaps = [(a["end"], b["start"]) for a, b in zip(words, words[1:]) if b["start"] - a["end"] >= 0.25]
        inside = sorted(x for s, e in gaps for x in db[int(s * 20) + 1:int(e * 20)])
        pause = inside[len(inside) // 2] if inside else None
    else:
        body = sorted(db[head:len(db) - tail] or db)
        pause = body[len(body) // 10]
    return {"silence_head": head * 0.05, "silence_tail": tail * 0.05, "pause_db": pause}


def profile_for(cfg, name):
    configured = cfg.get("delivery_profiles", {}).get(name)
    if configured is None and name not in DEFAULT_PROFILES:
        known = sorted({*DEFAULT_PROFILES, *cfg.get("delivery_profiles", {})})
        raise SystemExit(f"deliver: no delivery profile {name!r}; choose one of {', '.join(known)}")
    prof = {**DEFAULT_PROFILES.get(name, DEFAULT_PROFILES["youtube"]), **(configured or {})}
    if "size" in prof and "width" not in prof:
        prof["width"], prof["height"] = (int(x) for x in str(prof["size"]).split("x"))
    if "lufs" in prof and "target_lufs" not in (configured or {}):
        prof["target_lufs"] = prof["lufs"]
    return prof


def preflight(path, name, prof, words=None, preview=False):
    """Everything unusual about one file: what can be corrected, what needs a new cut or render, and plain notes."""
    m = probe(path)
    m["bytes"] = os.path.getsize(path)
    m["loudness"] = loudness(path) if m["audio"] else None
    fix, stop, notes = {}, [], []
    target, ceiling = prof.get("target_lufs"), prof.get("true_peak", -1.0)
    lu = m["loudness"]
    if lu and target is not None:
        if abs(lu["lufs"] - target) > 1.0:
            fix["loudness"] = f"{'quiet' if lu['lufs'] < target else 'loud'}: {lu['lufs']} LUFS, target {target:g}"
        if lu["true_peak_dbtp"] is not None and lu["true_peak_dbtp"] > ceiling:
            fix["peak"] = f"true peak {lu['true_peak_dbtp']} dBTP, ceiling {ceiling:g}"
    stem = os.path.splitext(os.path.abspath(path))[0]
    width, height = prof.get("width"), prof.get("height")
    if width and height and m["width"] and not preview:
        if abs(m["width"] / m["height"] - width / height) > 0.01 * width / height:
            stop.append((f"{m['width']}x{m['height']}, profile {name} is {width}x{height}",
                         shell([sys.executable, os.path.join(HERE, "reframe.py"), path, "--size", f"{width}x{height}",
                                "-o", f"{stem}.{width}x{height}.mp4"])))
        elif m["width"] < width:
            fix["size"] = f"{m['width']}x{m['height']}, profile {name} is {width}x{height}"
    if prof.get("fps") and m["fps"] and abs(m["fps"] - prof["fps"]) > 0.01 and not preview:
        fix["fps"] = f"{m['fps']:g} fps, profile {name} is {prof['fps']:g}"
    if prof.get("max_seconds") and m["duration"] > prof["max_seconds"] + 0.05:
        stop.append((f"{m['duration']:.1f} s, limit {prof['max_seconds']:g} s",
                     shell([FFMPEG, "-i", path, "-t", f"{prof['max_seconds']:g}", "-c", "copy", f"{stem}.trim.mp4"])))
    if prof.get("max_mb") and m["bytes"] > prof["max_mb"] * MB:
        fix["bytes"] = f"{m['bytes'] / MB:.1f} MB, limit {prof['max_mb']:g} MB"
    if m["audio"]:
        heard = listen(path, words)
        for end, label in (("silence_head", "start"), ("silence_tail", "end")):
            if heard.get(end, 0) > 1.0:
                notes.append(f"{heard[end]:.1f} s of silence at the {label}")
        if heard.get("pause_db") is not None and heard["pause_db"] <= QUIET_DB:
            notes.append(f"no music bed (pauses at {heard['pause_db']:.0f} dBFS)")
    else:
        notes.append("no audio track")
    sidecar = any(os.path.exists(stem + ext) for ext in (".srt", ".vtt", ".en.srt", ".en.vtt"))
    if not (words or sidecar or m["subtitles"]):
        notes.append("no captions beside it")
    m.update(fix=fix, stop=stop, notes=notes)
    return m


def correct(path, m, name, prof):
    """Write <stem>.corrected.<ext> with the correctable faults removed. Returns (path, steps)."""
    stem, ext = os.path.splitext(os.path.abspath(path))
    reshaped = {"size", "fps", "bytes"} & set(m["fix"])
    out = f"{stem}.corrected{'.mp4' if reshaped else ext}"
    if os.path.isfile(out) and os.path.getmtime(out) >= os.path.getmtime(path):
        again = preflight(out, name, prof)
        if not again["fix"] and not again["stop"]:
            return out, [{"what": "; ".join(m["fix"].values()), "command": again_command(path, name)}]
    steps = []
    with tempfile.TemporaryDirectory() as tmp:
        current = os.path.abspath(path)
        if {"size", "fps"} & set(m["fix"]):
            filters = ([f"scale={prof['width']}:{prof['height']}:flags=lanczos"] if "size" in m["fix"] else []) + (
                [f"fps={prof['fps']:g}"] if "fps" in m["fix"] else [])
            nxt = os.path.join(tmp, "picture.mp4")
            argv = [FFMPEG, "-nostdin", "-v", "error", "-y", "-i", current, "-vf", ",".join(filters), "-c:v", "libx264",
                    "-crf", "16", "-preset", "medium", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k",
                    "-movflags", "+faststart", nxt]
            subprocess.run(argv, check=True)
            what = "; ".join(m["fix"][k] for k in ("size", "fps") if k in m["fix"])
            steps.append({"what": what, "command": shell(argv[:-1] + [out])})
            current = nxt
        if {"loudness", "peak"} & set(m["fix"]):
            target, ceiling = prof["target_lufs"], prof.get("true_peak", -1.0)
            nxt = os.path.join(tmp, "level" + os.path.splitext(current)[1])
            argv = [sys.executable, os.path.join(HERE, "loudness.py"), current, "--normalize", nxt,
                    "--target", str(target), "--tp", str(ceiling)]
            r = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if not os.path.isfile(nxt):
                raise SystemExit(f"deliver: loudness correction of {path} failed: {r.stderr.strip()[-400:]}")
            steps.append({"what": "; ".join(m["fix"][k] for k in ("loudness", "peak") if k in m["fix"]),
                          "command": shell(argv[:2] + [path, "--normalize", out, "--target", str(target), "--tp", str(ceiling)])})
            got = loudness(nxt)
            if got and abs(got["lufs"] - target) > 1.0:  # peaks too high for plain gain: gain into a limiter
                current, nxt = nxt, os.path.join(tmp, "limit" + os.path.splitext(current)[1])
                limit = 10 ** ((ceiling - 1.0) / 20)
                argv = [FFMPEG, "-nostdin", "-v", "error", "-y", "-i", current, "-af",
                        f"volume={target - got['lufs'] + 0.3:.2f}dB,alimiter=limit={limit:.4f}:level=false",
                        "-ar", "48000", "-c:v", "copy", nxt]
                subprocess.run(argv, check=True)
                steps.append({"what": f"limiter: {got['lufs']} LUFS after gain, target {target:g}",
                              "command": shell(argv[:-1] + [out])})
            current = nxt
        if prof.get("max_mb") and os.path.getsize(current) > prof["max_mb"] * MB:
            nxt = os.path.join(tmp, "capped.mp4")
            commands = encode_capped(current, nxt, int(prof["max_mb"] * MB))
            steps.append({"what": m["fix"].get("bytes", f"limit {prof['max_mb']:g} MB"),
                          "command": shell(commands[-1][:-1] + [out])})
            current = nxt
        place_over(current, out)
    again = preflight(out, name, prof)
    if again["fix"]:
        raise SystemExit(f"deliver: {out} still has: {'; '.join(again['fix'].values())}")
    return out, steps


def again_command(path, name):
    return shell([sys.executable, os.path.join(HERE, "deliver.py"), "--preflight", path, "--profile", name])


# ---------- verification ----------

def report_for(project, digest):
    """The report of the newest check of these exact bytes, while it is still the report of that check."""
    entry = records.last_check(digest, project)
    try:
        data = json.loads(Path(entry["report"]).read_text(encoding="utf-8")) if entry else {}
    except (OSError, ValueError):
        data = {}
    return (entry["report"], data) if data.get("sha256") == digest and data.get("verdict") == entry["verdict"] else (None, None)


def verify_dir(project, variant):
    """qa/ when it is free or already about delivery, else qa/delivery-<variant>/ so other reports stay."""
    base = Path(project, "qa")
    return str(base if not (base / "report.json").exists() else base / f"delivery-{variant}")


def carry_look(project, source, final, out_dir):
    """A corrected copy shows the shots of its source, so what LOOK.md says of the source holds for it, under its own digest."""
    before, after = sha256(source)[:12], sha256(final)[:12]
    for path in Path(project, "qa").rglob("LOOK.md"):
        text = path.read_text(encoding="utf-8")
        if before in text and after not in text:
            lines = re.split(r"^[0-9a-f]{12}\s*$", text.partition(before)[2], maxsplit=1, flags=re.M)[0].strip()
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(out_dir, "LOOK.md"), "a", encoding="utf-8") as f:
                f.write(f"\n{after}\n{lines}\n")
            return


def run_verify(video, out_dir, profile_args):
    argv = [sys.executable, os.path.join(HERE, "verify_report.py"), video, "--out", out_dir, *profile_args]
    r = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace")
    report = os.path.join(out_dir, "report.json")
    if r.returncode not in (0, 1) or not os.path.isfile(report):
        raise SystemExit(f"deliver: verify_report did not finish on {video}:\n{(r.stdout + r.stderr).strip()[-1500:]}")
    with open(report, encoding="utf-8") as f:
        return report, json.load(f)


# ---------- platform copy ----------

def copy_length(text, spec):
    if spec.get("url_length"):
        text = re.sub(r"https?://\S+", "u" * spec["url_length"], text)
    return len(text)


def voice_disclosure(project):
    """{platform: {"text", "placement"}} of the voice that narrated this project, as voiceover.py recorded it."""
    path = os.path.join(project, "narration", "narration.json")
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f).get("disclosure") or {}


def described(rules, platform):
    """The voice's line for a platform whose rule places it in the description."""
    rule = rules.get(platform) or rules.get("default") or {}
    return rule.get("text", "") if rule.get("placement") == "description" else ""


def platform_copy(cfg, names, payload_path, title, summary, disclosure, voice, credits):
    """Each platform's title and text, generated or taken from --copy, checked against its limits and disclosure."""
    supplied = {}
    if payload_path:
        with open(payload_path, encoding="utf-8") as f:
            data = json.load(f)
        supplied = data.get("platforms", data)
    table = {k: {**PLATFORMS.get(k, {}), **cfg.get("platforms", {}).get(k, {})}
             for k in {*PLATFORMS, *cfg.get("platforms", {})}}
    out, problems = {}, []
    for name in dict.fromkeys([*names, *supplied]):
        if name not in table:
            raise SystemExit(f"deliver: unknown platform {name!r}; known: {', '.join(sorted(table))}")
        spec = table[name]
        if disclosure:
            want = spec.get("disclosure")
            line = disclosure if want in ("caption", True) else (want or "")
        else:
            line = described(voice, name)
        if name in supplied:
            entry = dict(supplied[name])
            if line and line not in entry.get("text", ""):
                problems.append(f"{name}: text is missing the disclosure line: add {line!r}")
        else:
            entry = {"text": "\n\n".join(x for x in [summary, line, "\n".join(credits)] if x)}
        if spec.get("title_max"):
            entry.setdefault("title", title)
            if len(entry["title"]) > spec["title_max"]:
                problems.append(f"{name}: title is {len(entry['title'])} characters, limit {spec['title_max']}")
        length = copy_length(entry.get("text", ""), spec)
        if spec.get("text_max") and length > spec["text_max"]:
            problems.append(f"{name}: text is {length} characters, limit {spec['text_max']}: "
                            f"shorten it by {length - spec['text_max']}")
        if spec.get("flags"):
            entry["upload_settings"] = spec["flags"]
        out[name] = entry
    if problems:
        raise SystemExit("deliver: platform copy\n  " + "\n  ".join(problems) +
                         f"\nEdit {payload_path or '--title / --summary / --disclosure'} and run the same command again.")
    return out, table


# ---------- packaging ----------

def keyed(specs, flag):
    out = {}
    for spec in specs:
        if "=" not in spec:
            raise SystemExit(f"deliver: {flag} must be VARIANT=VALUE, got {spec!r}")
        key, value = spec.split("=", 1)
        if not key or not value:
            raise SystemExit(f"deliver: {flag} must include a variant and a value, got {spec!r}")
        out.setdefault(key, []).append(value)
    return out


def default_profile(cfg, path, names):
    info = probe(path)
    return names.get("") or ("shorts" if info["height"] > info["width"] else "youtube")


def preflight_one(a, cfg):
    words = captions.load_words(a.words) if a.words else None
    names = {"": a.profile[-1]} if a.profile else {}
    name = default_profile(cfg, a.preflight, names)
    prof = profile_for(cfg, name)
    m = preflight(a.preflight, name, prof, words)
    path = os.path.abspath(a.preflight)
    lu = m["loudness"] or {}
    said = [*m["fix"].values(), *(text for text, _ in m["stop"]), *m["notes"]]
    head = (f"{os.path.basename(path)} ({m['duration']:.1f} s, {m['width']}x{m['height']}, {m['fps']:g} fps, "
            f"{m['bytes'] / MB:.1f} MB, {lu.get('lufs', 'no')} LUFS, profile {name}): ")
    line = head + ("; ".join(said) if said else "matches the profile, nothing unusual")
    if m["fix"]:
        fixed, _ = correct(path, m, name, prof)
        line += f" | corrected: {fixed}"
    print(line)
    for text, command in m["stop"]:
        print(f"fix for {text}:\n  {command}")
    project = edit_project.find_root(path)
    unchecked = any(os.path.exists(os.path.join(project, x)) for x in edit_project.MARKERS) and not records.passed(sha256(path), project)
    if unchecked:
        print(f"This line is the container and the sound. The checks have not passed on these bytes, so the file is not ready to go out:\n  "
              f"{shell([sys.executable, os.path.join(HERE, 'editbay.py'), 'go', project])}")
    return 1 if m["stop"] or unchecked else 0


def package(a, cfg):
    project = os.path.abspath(a.project or os.path.dirname(os.path.abspath(a.out)))
    files = {k: v[-1] for k, v in keyed(a.file, "--file").items()}
    inputs, steps_given = keyed(a.input, "--input"), keyed(a.step, "--step")
    asset_names = {}
    for spec in a.asset_name:
        variant, _, filename = spec.partition("=")
        if not variant or not filename or os.path.basename(filename) != filename or filename in (".", ".."):
            raise SystemExit("deliver: --asset-name filename must be VARIANT=a plain destination basename")
        if variant in asset_names:
            raise SystemExit(f"deliver: duplicate --asset-name for variant {variant!r}")
        asset_names[variant] = filename
    assets = keyed(a.asset, "--asset")
    missing = [p for p in [*files.values(), *(v[-1] for v in assets.values()), *(x for v in inputs.values() for x in v)]
               if not os.path.isfile(p)]
    if missing:
        raise SystemExit("deliver: no such file: " + ", ".join(missing))
    voice = voice_disclosure(project)
    copy, platform_table = platform_copy(cfg, a.platform, a.copy, a.title, a.summary, a.disclosure, voice, a.credit)
    words = captions.load_words(a.words) if a.words else None
    notes = []

    names = dict(p.split("=", 1) if "=" in p else ("", p) for p in a.profile)
    videos, stops = {}, []
    for variant, path in files.items():
        if not path.lower().endswith(VIDEO):
            continue
        name = names.get(variant) or default_profile(cfg, path, names)
        prof = profile_for(cfg, name)
        preview = bool(PREVIEW.search(variant))
        m = preflight(path, name, prof, words, preview)
        videos[variant] = {"source": os.path.abspath(path), "profile": name, "prof": prof, "m": m, "preview": preview}
        stops += [f"{variant} ({path}): {text}\n    {command}" for text, command in m["stop"]]
    for platform, entry in copy.items():
        limit = platform_table[platform].get("max_seconds")
        for variant, v in videos.items():
            tall = v["m"]["height"] >= v["m"]["width"]
            if limit and tall and v["m"]["duration"] > limit + 0.05:
                stops.append(f"{variant} is {v['m']['duration']:.1f} s; {platform} takes up to {limit} s")
    if stops:
        raise SystemExit("deliver: these need a new cut or render:\n  " + "\n  ".join(stops))

    os.makedirs(a.out, exist_ok=True)
    order = sorted(videos, key=lambda v: (v not in ("master", "master-4k"), not v.startswith("master"), videos[v]["preview"]))
    failed = []
    for variant in order:
        v = videos[variant]
        final, steps = v["source"], []
        if v["m"]["fix"]:
            final, steps = correct(final, v["m"], v["profile"], v["prof"])
            notes.append(f"{variant}: {'; '.join(v['m']['fix'].values())}. Corrected copy: {final}")
        notes += [f"{variant}: {n}" for n in v["m"]["notes"]]
        v.update(final=final, steps=steps)
        report, data = report_for(project, sha256(final))
        if not report:
            # A preview, or a frame larger than the profile's, is verified without the profile's exact size.
            prof, shape = v["prof"], probe(final)
            exact = v["profile"] in cfg.get("delivery_profiles", {}) and not v["preview"] and (
                not prof.get("width") or (shape["width"], shape["height"]) == (prof["width"], prof["height"]))
            profile_args = (["--profile", v["profile"], "--config", a.config_path] if exact and a.config_path else
                            ["--size", f"{shape['width']}x{shape['height']}"])
            out_dir = verify_dir(project, variant)
            if final != v["source"]:
                carry_look(project, v["source"], final, out_dir)
            report, data = run_verify(final, out_dir, profile_args)
        bad = [g for g in data.get("gates", []) if g.get("status") == "FAIL"]
        v["qa"] = report
        if bad:
            details = "".join(f"\n    {g['gate']}: {'; '.join(g['faults'][:3])}\n      next: {g['next']}" for g in bad)
            failed.append(f"{variant} ({final}), report {os.path.join(os.path.dirname(report), 'REPORT.md')}{details}")
    if failed:
        raise SystemExit("deliver: verification failed:\n  " + "\n  ".join(failed) +
                         "\nFix the render and run this again. A hold, fade, black or quiet stretch that is part of the edit goes in "
                         "beats/beats.json under \"planned\".")

    delivered = []  # (variant, path, extra manifest fields)
    for variant, path in files.items():
        v = videos.get(variant)
        source = v["final"] if v else path
        dst = os.path.join(a.out, asset_names.get(variant) or f"{a.slug}-{variant}{os.path.splitext(source)[1]}")
        kept = place(source, dst)
        if kept:
            notes.append(f"{variant}: the earlier delivery is kept as {os.path.abspath(kept)}")
        origin = os.path.abspath(v["source"] if v else path)
        fields = {"source": origin, "source_sha256": sha256(origin),
                  "steps": (v["steps"] if v else []) + [{"command": c} for c in steps_given.get(variant, [])],
                  "inputs": [{"path": os.path.abspath(p), "sha256": sha256(p)} for p in inputs.get(variant, [])]}
        if os.path.isfile(f"{origin}.render.json"):
            with open(f"{origin}.render.json", encoding="utf-8") as f:
                fields["render"] = json.load(f)
        if v:
            fields.update(profile=v["profile"], preview=v["preview"], qa=os.path.abspath(v["qa"]))
        delivered.append((variant, dst, fields))
    for variant, values in assets.items():
        path = values[-1]
        dst = os.path.join(a.out, asset_names.get(variant, os.path.basename(path)))
        place(path, dst)
        fields = {"source": os.path.abspath(path)}
        listing = os.path.join(os.path.dirname(fields["source"]), "manifest.json")
        if os.path.isfile(listing):  # thumbnail.py lists the title tested with each picture
            with open(listing, encoding="utf-8") as f:
                title = next((e.get("title") for e in json.load(f) if e.get("file") == os.path.basename(path)), None)
            if title:
                fields["title"] = title
        delivered.append((variant, dst, fields))

    primary = next((videos[v] for v in order), None)
    captions_path = a.captions or next((p for p in [os.path.join(project, "review", "captions.json")] if os.path.isfile(p)), None)
    options_path = a.caption_options or next((p for p in [os.path.join(project, "beats", "captions.json")] if os.path.isfile(p)), None)
    cues = None
    if captions_path and not captions_path.endswith(".json"):
        if not words:
            raise SystemExit("deliver: --captions with plain lines needs --words to time them")
        cues = cues_from_lines(captions_path, words)
    elif words:
        cues = cues_from_words(words, caption_options(options_path))
    if captions_path and captions_path.endswith(".json"):
        cues = apply_review(cues or [], captions_path)
    if cues is not None:
        delivered += [("captions", p, {"captions_from": os.path.abspath(captions_path or a.words)})
                      for p in write_captions(a.out, a.slug, cues)]

    chapters = []
    if a.chapter:
        for c in a.chapter:
            t, title = c.split(" ", 1)
            p = [float(x) for x in t.split(":")]
            chapters.append((p[0] * 60 + p[1] if len(p) == 2 else p[0] * 3600 + p[1] * 60 + p[2], title))
    elif a.beats:
        kinds = set(a.chapter_kinds.split(","))
        with open(a.beats, encoding="utf-8") as f:
            cues_in = [c for c in json.load(f)["cues"] if c.get("kind") in kinds]
        chapters = [(c["start"], (c.get("content") or {}).get("title", c["id"])) for c in cues_in]
        if chapters and chapters[0][0] > 0.5:
            chapters.insert(0, (0.0, "Intro"))
    if chapters:
        dur = max((v["m"]["duration"] for v in videos.values()), default=0)
        chapters[0] = (0.0, chapters[0][1])
        lens = [(b[0] if b else dur) - a_[0] for a_, b in zip(chapters, chapters[1:] + [None])]
        problems = []
        if len(chapters) < 3:
            problems.append(f"only {len(chapters)} chapters (YouTube needs at least 3)")
        short = [f"'{c[1]}' {l:.1f}s" for c, l in zip(chapters, lens) if l < 10]
        if short:
            problems.append("chapters shorter than 10 s: " + ", ".join(short))
        if problems:
            notes.append("Chapters not written: " + "; ".join(problems) + ". Merge sections or skip chapters for this length.")
        else:
            write(os.path.join(a.out, "chapters.txt"), "\n".join(f"{mmss(t)} {title}" for t, title in chapters) + "\n")
            delivered.append(("chapters", os.path.join(a.out, "chapters.txt"), {}))

    times = [float(x) for x in a.thumb_at.split(",") if x.strip()]
    if times:
        if not a.thumb_from:
            raise SystemExit("deliver: --thumb-at needs --thumb-from")
        shape = probe(a.thumb_from)
        scale = 1280 / max(shape["width"], shape["height"])
        size = f"{round(shape['width'] * scale / 2) * 2}:{round(shape['height'] * scale / 2) * 2}"
        for k, t in enumerate(times):
            letter = "ABCDEFGHIJ"[k]
            dst = os.path.join(a.out, f"{a.slug}-thumb-{letter}.jpg")
            with tempfile.TemporaryDirectory() as tmp:
                made = os.path.join(tmp, "t.jpg")
                argv = [FFMPEG, "-nostdin", "-v", "error", "-y", "-ss", str(t), "-i", a.thumb_from, "-frames:v", "1",
                        "-vf", f"scale={size}:out_range=pc,format=yuvj420p", "-q:v", "2", made]
                subprocess.run(argv, check=True)
                place_over(made, dst)
            delivered.append((f"thumb-{letter}", dst, {"source": os.path.abspath(a.thumb_from),
                                                       "steps": [{"command": shell(argv[:-1] + [dst])}]}))

    warnings = []
    for platform, entry in copy.items():
        over = platform_table[platform].get("claim_warning_over_seconds")
        music = any("music" in c.lower() for c in a.credit)
        if over and music and any(v["m"]["duration"] > over for v in videos.values()):
            warnings.append(f"{platform}: a Short over {over} s with an active copyright claim is blocked worldwide; "
                            f"confirm the music licence covers it, or cut to {over} s")
    if copy:
        write(os.path.join(a.out, "platforms.json"), json.dumps(copy, indent=1, ensure_ascii=False))
        delivered.append(("platform-copy", os.path.join(a.out, "platforms.json"), {}))

    manifest = []
    for variant, path, fields in delivered:
        item = {"variant": variant, "file": os.path.basename(path), "path": os.path.abspath(path),
                "bytes": os.path.getsize(path), "sha256": sha256(path), **fields}
        if path.lower().endswith(VIDEO):
            info = probe(path)
            item.update({k: info[k] for k in ("duration", "width", "height", "video", "audio")})
            item["loudness"] = loudness(path) if info["audio"] else None
        elif path.lower().endswith(IMAGES):
            info = next(s for s in ffprobe(path)["streams"] if s.get("codec_type") == "video")
            item.update(dimensions=f"{info['width']}x{info['height']}", media="image")
        manifest.append(item)
    write(os.path.join(a.out, "manifest.json"), json.dumps(manifest, indent=1))
    write(os.path.join(a.out, "DELIVERY.md"), delivery_md(a, manifest, primary, order, copy, a.disclosure or described(voice, "default"), notes + warnings))
    records.add(project, "deliver", out=os.path.abspath(a.out), files={m["file"]: m["sha256"] for m in manifest},
                sources=[m["source_sha256"] for m in manifest if m.get("source_sha256")], args=sys.argv[1:])
    print(f"delivered {len(manifest)} files to {os.path.abspath(a.out)}")
    if primary:
        watch = next(m["path"] for m in manifest if m["variant"] == order[0])
        print(f"Watch this: {watch}\n  {opener(watch)}")
    for n in notes + warnings:
        print("note:", n)
    if any(os.path.exists(os.path.join(project, x)) for x in ("EDIT.md", "hf", "cut")):
        scripts = retro_scan.scan(project)[0]
        if scripts:
            print("project scripts editbay does not have:\n  " + "\n  ".join(map(retro_scan.describe, scripts)) +
                  "\nopen a branch for the reusable ones: " +
                  shell([sys.executable, os.path.join(HERE, "retro_scan.py"), project, "--branch", f"retro-{a.slug}",
                         "--worktree", os.path.join(os.path.dirname(os.path.dirname(HERE)), f"editbay-retro-{a.slug}")]))
    return 0


def delivery_md(a, manifest, primary, order, copy, disclosure, notes):
    lines = [f"# Delivery: {a.title or a.slug}", ""]
    if primary:
        watch = next(m["path"] for m in manifest if m["variant"] == order[0])
        label = " (preview, not the master)" if primary["preview"] else ""
        lines += [f"Watch this: {watch}{label}", "", "```", opener(watch), "```", ""]
    lines += ["## Files", "", "| variant | file | size | spec | loudness |", "|---|---|---|---|---|"]
    for m in manifest:
        lu = m.get("loudness") or {}
        spec = f"{m.get('video') or m.get('dimensions', '')} {m.get('duration', '')}".strip()
        label = f"{m['variant']} (preview, not the master)" if m.get("preview") else m["variant"]
        lines.append(f"| {label} | {m['path']} | {m['bytes'] / MB:.1f} MB | {spec} |"
                     f" {str(lu['lufs']) + ' LUFS / ' + str(lu['true_peak_dbtp']) + ' dBTP' if lu else ''} |")
    others = [m["path"] for m in manifest if m["path"].lower().endswith(VIDEO + IMAGES)]
    if others:
        lines += ["", "Open one:", "", "```", *map(opener, others), "```"]
    titled = [f"- {m['variant']}: {m['title']}" for m in manifest if m.get("title")]
    if titled:
        lines += ["", "## Thumbnail titles", "", *titled]
    lines += ["", "SHA-256, source and steps for every file: manifest.json.", ""]
    if notes:
        lines += ["## Notes", ""] + [f"- {n}" for n in notes] + [""]
    if copy:
        lines += ["## Platform copy", ""]
        for name, entry in copy.items():
            lines += [f"### {name}", "", "```", *([entry["title"], ""] if entry.get("title") else []),
                      entry.get("text", ""), "```", ""]
            if entry.get("upload_settings"):
                lines += [f"Upload settings: {json.dumps(entry['upload_settings'])}", ""]
    else:
        desc = [a.summary] if a.summary else []
        if disclosure:
            desc += ["", disclosure]
        if a.credit:
            desc += [""] + a.credit
        lines += ["## Description draft", "", "```", a.title, "", *desc, "```", ""]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--preflight", metavar="FILE")
    ap.add_argument("--out", type=output_path); ap.add_argument("--slug"); ap.add_argument("--project"); ap.add_argument("--config")
    ap.add_argument("--profile", action="append", default=[], metavar="[VARIANT=]NAME")
    ap.add_argument("--file", action="append", default=[], help="variant=path (master, review, vertical, ...)")
    ap.add_argument("--asset", action="append", default=[], help="designed asset variant=path (cover=cover.jpg)")
    ap.add_argument("--asset-name", action="append", default=[], metavar="VARIANT=FILENAME",
                    help="destination filename of a file or a designed asset; without it SLUG-VARIANT.ext, or the asset's own name")
    ap.add_argument("--input", action="append", default=[], metavar="VARIANT=PATH", help="premaster or overlay used")
    ap.add_argument("--step", action="append", default=[], metavar="VARIANT=COMMAND", help="a step run after the render")
    ap.add_argument("--words"); ap.add_argument("--captions")
    ap.add_argument("--caption-options", metavar="FILE", help="captions.py --options file (default: <project>/beats/captions.json)")
    ap.add_argument("--beats"); ap.add_argument("--chapter-kinds", default="step,chapter")
    ap.add_argument("--chapter", action="append", default=[], help='"0:00 Title" (overrides chapters from the beat sheet)')
    ap.add_argument("--thumb-from"); ap.add_argument("--thumb-at", default="")
    ap.add_argument("--title", default=""); ap.add_argument("--summary", default="")
    ap.add_argument("--disclosure", default=""); ap.add_argument("--credit", action="append", default=[])
    ap.add_argument("--platform", action="append", default=[]); ap.add_argument("--copy")
    a = ap.parse_args()
    cfg, a.config_path = load_config(a.config, a.project or (os.path.dirname(os.path.abspath(a.out)) if a.out else None))
    if a.preflight:
        return preflight_one(a, cfg)
    if not a.out or not a.slug:
        ap.error("--out and --slug are required (or --preflight FILE)")
    return package(a, cfg)


if __name__ == "__main__":
    sys.exit(main())
