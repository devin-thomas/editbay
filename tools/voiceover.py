#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "soundfile", "soxr", "pillow>=10.1", "uppercut-ffmpeg-loudness", "uppercut-revisioned-file", "uppercut-speech-text @ https://github.com/uppercut-labs/py-kit/releases/download/uppercut-speech-text%401.0.0/uppercut_speech_text-1.0.0-py3-none-any.whl"]
# ///
"""Script to narration: one sentence per TTS request, joined with fixed gaps, every take kept, with a timing manifest.

Pace is a generation setting, not a post-process: never time-stretch the result to fit. Re-write or re-generate.
Whole paragraphs in a cloned voice read fast (171-215 wpm measured); one request per sentence, one seed per beat
(paragraph), joined with 0.4 s, gave 144 wpm on the same text.

Voices are entries under tts.voices in ~/.config/editbay/config.json (voice_profile.py config NAME --write). --voice-config
names one; without it, tts.default_voice. The entry's engine says where it runs:
  local         a worker on this machine (voice_clone_worker.py, or any script with the same JSON-lines protocol), under
                this machine's GPU lock, through tts_worker_runner.py
  remote        the same worker on another machine over ssh; the job and the WAVs travel with scp, in a folder named
                STORY--PRODUCER so two narrations on one host stay apart
Draft voices need no worker, as an entry ({"engine": "hyperframes", "voice": "af_heart"}) or with --engine:
  say           macOS `say` (--voice Samantha)
  hyperframes   HyperFrames' tts at editbay's pinned version (Kokoro-82M, local; --voice af_heart). The first run installs it
                into ~/.config/editbay/draft-voice-env and downloads the 340 MB model

Script format: plain text or Markdown, written the way it should read on screen ("$3.2 billion", "1991", "C++").
spoken_form.py derives the line the voice reads. Blank line = paragraph (longer gap); `[B03]` at its start tags the
beat. Cues are never spoken and are copied to script-metadata.md: [VISUAL: ...], [SFX: ...] and any other [LABEL: ...],
across lines and with or without **; ~~~ and ``` blocks; <!-- -->; lines starting with #, >, | or On-screen:,
Pronunciation:, Metadata:. A NARRATION: label is dropped and its text spoken. A bracket or table bar that would still
reach the voice stops the run with its line number.

Usage:
  voiceover.py script.md --out narration/ [--voice-config NAME] [--glossary transcript/glossary.json]
  voiceover.py script.md --out narration/ --dry-run          every spoken line, and what would be generated; needs no voice
  voiceover.py script.md --out narration/ --redo 4,7         another take of those sentences, with a new seed
  voiceover.py script.md --out narration/ --rehearsal [cut.mp4]   rehearsal.mp4 (silent, captions at this narration's
                                                              timing, over the cut when given) and CARD.md (bullets)
Writes narration.wav (48 kHz mono, 24-bit), takes/<sentence>/<NN>.wav + .json (the native audio and everything that made
it) and narration.json: {sentences: [{i, id, beat, text, spoken, start, end, file, take, seed}], gap, duration, voice,
disclosure: {platform: {text, placement}}, ...}. `text` is the written line: captions use it.
A take is reused only when the words, voice, reference, model revision, settings and --seed all match, and a sentence is
known by its text, so inserting one generates one. selection.json (voice_takes.py select) picks between takes; a take
newer than the selection is used until it has been compared. A sentence more than 2 LU from the median is brought to it.
TTS garbles sentences now and then: always run voiceover_check.py before building on the timings.
"""
import argparse, datetime, hashlib, json, os, re, shutil, subprocess, sys, tempfile, zlib

import numpy as np
import soundfile as sf
import soxr

import hf_version
from ffpin import FFMPEG
from spoken_form import spoken
from textnorm import load_glossary
from voice_profile import WORKER, argument, config_path, disclosures, identity, read_settings, voice_entry
from voice_refs import lufs, sha256_file
from output_path import output_path

SR = 48000
DRAFT_ENGINES = ("say", "hyperframes")
RUNNER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tts_worker_runner.py")


def read_json(path, default=None):
    if default is not None and not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


# --- script -----------------------------------------------------------------------------------------------------------

CUES = r"on-?screen|visual|sfx|sound|music|cue|b-?roll|graphic|caption|title|shot|camera|pause|note"
SKIPPED_LINE = re.compile(r"#{1,6}(\s|$)|>|\||- \[|-{3,}$|(\*\*)?(on-?screen|visual|sfx|cue|b-?roll|production note|pronunciation|metadata):", re.I)
ABBREVIATION = re.compile(r"\b(?:e\.g|i\.e|vs|[Mm]r|[Mm]rs|[Mm]s|[Dd]r|approx|[A-Z](?:\.[A-Z])*)\.$")


def cue_spans(text):
    """(start, end) of every bracketed cue, balanced, with the ** around it."""
    for m in re.finditer(rf"(?:\*\*)?\[(?=[A-Z][A-Z0-9 /_-]*:|(?i:(?:{CUES})\b))", text):
        depth = 0
        for i in range(m.end() - 1, len(text)):
            depth += {"[": 1, "]": -1}.get(text[i], 0)
            if depth == 0:
                yield m.start(), i + (3 if m[0].startswith("**") and text[i + 1:i + 3] == "**" else 1)
                break


def sentences_of(body):
    out, start = [], 0
    for m in re.finditer(r"[.!?][\"'\u201d\u2019)]*\s+(?=\S)", body):
        before, following = body[start:m.end()].rstrip(), body[m.end()]
        if ABBREVIATION.search(before) or (following.islower() and before.endswith(("...", "\u2026", '"', "'", "\u201d", "\u2019", ")"))):
            continue
        out.append(before)
        start = m.end()
    return out + [body[start:].strip()] if body[start:].strip() else out


def parse_script(path):
    """([(beat, [sentence, ...])], [production note, ...]) of a script file."""
    with open(path, encoding="utf-8") as f:
        text = f.read().replace("\r\n", "\n")
    notes = []

    def file_away(start, end):
        nonlocal text
        notes[:0] = [line for line in (x.strip().strip("~`*").strip() for x in text[start:end].splitlines()) if line]
        text = text[:start] + re.sub(r"[^\n]+", "\0", text[start:end]) + text[end:]  # \0 keeps the line, for its number

    for pattern in (r"\A---\n.*?\n---\n", r"<!--.*?-->", r"~~~.*?~~~", r"```.*?```"):
        for m in reversed(list(re.finditer(pattern, text, re.S))):
            file_away(*m.span())
    for span in reversed(list(cue_spans(text))):
        file_away(*span)

    paragraphs, block, strays = [], [], []
    for number, line in enumerate(text.splitlines() + [""], 1):
        filed, line = "\0" in line, line.replace("\0", " ").strip()
        if SKIPPED_LINE.match(line):
            notes.append(line)
            filed, line = True, ""
        if filed and not line:
            continue
        line = re.sub(r"^(?:[-*]|\d+\.)\s+(?=\S)", "", line)
        line = re.sub(r"^(\[[A-Za-z]\w*\]\s*)?\*{0,2}(?:narration|narrator|voice-?over|vo)\s*:\*{0,2}\s*", r"\1", line, flags=re.I)
        if line:
            tag = re.match(r"\[([A-Za-z]\w*)\]\s*", line) if not block else None
            rest = re.sub(r"\[[^\]]+\]\([^)]+\)", "", line[tag.end():] if tag else line)
            stray = re.search(r"\[|\]|\||\*\*", re.sub(r"\*\*(?=\S)(.+?)\*\*", r"\1", rest))
            if stray:
                strays.append(f"{path}:{number}: {stray[0]!r} would be read aloud in: {line}\n"
                              f"  file it as a cue: [VISUAL: ...] or a ~~~cue ... ~~~ block; write a symbol the voice should say as a word")
            block.append(line)
        elif block:
            body = " ".join(block)
            tag = re.match(r"\[([A-Za-z]\w*)\]\s*", body)
            paragraphs.append((tag[1] if tag else None, sentences_of(body[tag.end():] if tag else body)))
            block = []
    if strays:
        raise SystemExit("\n".join(strays))
    return [p for p in paragraphs if p[1]], notes


# --- requests and takes -----------------------------------------------------------------------------------------------

def plan(paragraphs, glossary, seed):
    """One record per sentence. Its id comes from the beat and the words, so moving it keeps its takes."""
    lines, seen = [], {}
    for p, (beat, sentences) in enumerate(paragraphs):
        # One seed per beat keeps the voice even inside it; a tagged beat keeps its seed when others move.
        beat_seed = seed + (zlib.crc32(beat.encode()) % 100_000 if beat else 100 * p)
        for text in sentences:
            key = f"{beat or 's'}-{hashlib.sha256(text.encode('utf-8')).hexdigest()[:8]}"
            seen[key] = seen.get(key, 0) + 1
            lines.append({"i": len(lines) + 1, "id": key if seen[key] == 1 else f"{key}-{seen[key]}", "beat": beat, "paragraph": p,
                          "text": text, "spoken": spoken(text, glossary), "seed": beat_seed})
    return lines


def request_of(line, voice, seed):
    """Everything that decides how a sentence sounds, except the take's own seed."""
    request = {"spoken": line["spoken"], "seed": seed, **voice}
    return hashlib.sha256(json.dumps(request, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def takes_of(out, line_id):
    """{take number: its metadata} of one sentence."""
    folder = os.path.join(out, "takes", line_id)
    names = sorted(f for f in os.listdir(folder) if f.endswith(".json")) if os.path.isdir(folder) else []
    return {int(n[:-5]): read_json(os.path.join(folder, n)) for n in names if os.path.exists(os.path.join(folder, n[:-5] + ".wav"))}


def current_take(out, line, selection):
    """The take to use: the selected one, unless a newer one has not been compared yet. None when none matches."""
    valid = [n for n, t in takes_of(out, line["id"]).items() if t["request_sha256"] == line["request_sha256"]]
    chosen = selection.get(line["id"], {})
    if chosen.get("take") in valid and max(valid) <= max(c["take"] for c in chosen["candidates"]):
        return chosen["take"]
    return max(valid, default=None)


def safe_part(value, label):
    value = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value).strip()).strip("-._")
    if not value:
        raise SystemExit(f"voiceover: {label} must contain at least one safe path character")
    return value


def run_identity(out_dir, story_slug=None, producer=None):
    """Return the story and producer names used to isolate a remote TTS job."""
    out_dir = os.path.abspath(out_dir)
    slug = story_slug or os.environ.get("EDITBAY_STORY_SLUG") or os.path.basename(os.path.dirname(out_dir))
    slug = safe_part(slug, "story slug")
    callsign = producer or os.environ.get("EDITBAY_PRODUCER_CALLSIGN") or f"PRODUCER-{slug}"
    return slug, safe_part(callsign, "producer callsign")


def remote_work_dir(cfg, story_slug, producer):
    return cfg["work_dir"].rstrip("/") + f"/{story_slug}--{producer}"


def run_job(entry, items, work, namespace=None):
    """Say [{id, text, seed, settings}] in a configured voice. Returns {id: result}; the WAVs are work/<id>.wav."""
    os.makedirs(work, exist_ok=True)
    job = {"worker": entry["worker"], "lock": entry["lock"], "voice": identity(entry), "out_dir": os.path.abspath(work),
           "ready_timeout_s": 900, "request_timeout_s": 600,
           **{k: entry[k] for k in ("lock_wait_s", "ready_timeout_s", "request_timeout_s") if k in entry},
           "items": [{**item, **({"voice_id": entry["voice_id"]} if entry.get("voice_id") else {})} for item in items]}
    path = os.path.join(work, "job.json")
    if entry["engine"] == "local":
        write_json(path, job)
        python = os.path.expanduser(entry.get("runner_python") or entry["worker"]["python"])
        done = subprocess.run([python, RUNNER, os.path.abspath(path)])
    else:
        host, folder = entry["host"], namespace
        files, script = [path, RUNNER], entry["worker"].get("script")
        if not script:
            files, script = [*files, WORKER], f"{folder}/{os.path.basename(WORKER)}"
        write_json(path, {**job, "out_dir": folder, "worker": {**entry["worker"], "script": script}})
        pwsh = entry.get("shell", "pwsh") == "pwsh"
        python = entry.get("runner_python") or entry["worker"]["python"]
        start = f"'{python}' '{folder}/{os.path.basename(RUNNER)}' '{folder}/job.json'"
        subprocess.run(["ssh", host, f"New-Item -ItemType Directory -Force -Path '{folder}' | Out-Null; [Environment]::Exit(0)" if pwsh
                        else f"mkdir -p '{folder}'"], check=True)
        subprocess.run(["scp", "-q", *files, f"{host}:{folder}/"], check=True)
        done = subprocess.run(["ssh", host, f"& {start}; [Environment]::Exit($LASTEXITCODE)" if pwsh else start])
        subprocess.run(["scp", "-q", f"{host}:{folder}/results.json", work + "/"], check=done.returncode == 0)
        # One transfer for all files: each ssh/scp session can cost seconds of remote shell startup.
        ready = [i["id"] for i in items if read_json(os.path.join(work, "results.json"), {}).get(i["id"], {}).get("ok")]
        if ready:
            subprocess.run(["scp", "-q", *[f"{host}:{folder}/{i}.wav" for i in ready], work + "/"], check=True)
    results = read_json(os.path.join(work, "results.json"), {})
    want = {i["id"]: hashlib.sha256(i["text"].encode("utf-8")).hexdigest() for i in items}
    good = {i: r for i, r in results.items() if r.get("ok") and r.get("text_sha256") == want.get(i) and os.path.exists(os.path.join(work, i + ".wav"))}
    if done.returncode and not good:
        raise SystemExit(f"the TTS job stopped with exit {done.returncode} (messages above; worker log: "
                         f"{namespace + '/worker.log on ' + entry['host'] if namespace else os.path.join(work, 'worker.log')}). "
                         "Run the same command again to continue from the sentences already done.")
    return good


def say_engine(text, voice, out):
    aiff = out + ".aiff"
    subprocess.run(["say", "-v", voice or "Samantha", "-o", aiff, text], check=True)
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-i", aiff, out], check=True)
    os.remove(aiff)


def hf_engine(text, voice, out):
    problem = hf_version.node_problem()
    if problem:
        raise SystemExit("voiceover: " + problem)
    env = {**hf_version.cli_env()[0], "HYPERFRAMES_PYTHON": hf_version.draft_voice_python()}
    command = hf_version.cli("tts", text, "--voice", voice or "af_heart", "--output", os.path.abspath(out))
    if subprocess.run(command, env=env).returncode or not os.path.isfile(out):
        raise SystemExit("voiceover: the draft voice did not speak (messages above). Once this one line works, run the same command again: "
                         f"uv run {os.path.join(os.path.dirname(os.path.abspath(__file__)), 'hf.py')} tts \"One line.\" --output line.wav")


def generate(out, lines, engine, entry, voice, seed, namespace):
    """Add one take for each line and return the numbers of the lines that got none."""
    work, items, numbers = os.path.join(out, "tts-job"), [], {}
    for line in lines:
        take = max(takes_of(out, line["id"]), default=0) + 1
        numbers[line["i"]] = take
        line["take_seed"] = line["seed"] + 1000 * (take - 1)
        items.append({"id": f"{line['id']}-{take:02d}-{line['request_sha256'][:12]}", "text": line["spoken"], "seed": line["take_seed"],
                      "settings": {"language": entry.get("language", "English"), **entry.get("settings", {})}})
    if engine in ("local", "remote"):
        results = run_job(entry, items, work, namespace)
    else:
        os.makedirs(work, exist_ok=True)
        results = {}
        for item in items:
            {"say": say_engine, "hyperframes": hf_engine}[engine](item["text"], voice["speaker"], os.path.join(work, item["id"] + ".wav"))
            results[item["id"]] = {"ok": True}
    failed = []
    for line, item in zip(lines, items):
        result = results.get(item["id"])
        if not result:
            failed.append(line["i"])
            continue
        stem = os.path.join(out, "takes", line["id"], f"{numbers[line['i']]:02d}")
        os.makedirs(os.path.dirname(stem), exist_ok=True)
        os.replace(os.path.join(work, item["id"] + ".wav"), stem + ".wav")
        info = sf.info(stem + ".wav")
        write_json(stem + ".json", {
            "id": line["id"], "take": numbers[line["i"]], "text": line["text"], "spoken": line["spoken"], "seed": line["take_seed"],
            "request_sha256": line["request_sha256"], "engine": engine, "voice": voice["voice"], "identity": result.get("voice") or voice.get("identity"),
            "settings": item["settings"], "duration_s": round(info.duration, 3), "sample_rate": info.samplerate, "lufs": lufs(stem + ".wav"), "audio_sha256": sha256_file(stem + ".wav"),
            **{k: result[k] for k in ("device", "dtype", "versions", "wall_s", "peak_mib") if result.get(k) is not None},
            "created": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")})
    return failed


# --- joining ----------------------------------------------------------------------------------------------------------

def load(path):
    y, sr = sf.read(path, always_2d=True)
    y = y.mean(axis=1)
    if sr != SR:
        y = soxr.resample(y, sr, SR)
    # Keep the model's natural edges (they are part of its phrasing); only shorten edges longer than 0.25 s so a
    # stray long silence cannot stretch a gap. The joins then add --gap / --paragraph-gap on top.
    idx = np.where(np.abs(y) > 10 ** (-50 / 20))[0]
    if len(idx):
        keep = int(0.25 * SR)
        y = y[max(idx[0] - keep, 0): idx[-1] + keep]
    return y


def join(out, lines, manifest):
    """narration.wav and narration.json from the take named in each line."""
    files = [os.path.join(out, "takes", line["id"], f"{line['take']:02d}.wav") for line in lines]
    metas = [read_json(f[:-4] + ".json") for f in files]
    levels = [m["lufs"] for m in metas]
    median = float(np.median([v for v in levels if v is not None] or [0]))
    pieces, t, sentences = [np.zeros(int(manifest["lead_in"] * SR))], manifest["lead_in"], []
    for k, (line, path, level, meta) in enumerate(zip(lines, files, levels, metas)):
        gain = median - level if level is not None and abs(median - level) > 2 else 0.0
        y = load(path) * 10 ** (gain / 20)
        sentences.append({"i": line["i"], "id": line["id"], "beat": line["beat"], "paragraph": line["paragraph"], "text": line["text"],
                          "spoken": line["spoken"], "start": round(t, 3), "end": round(t + len(y) / SR, 3),
                          "file": os.path.relpath(path, out).replace("\\", "/"), "take": line["take"], "seed": meta["seed"],
                          "request_sha256": line["request_sha256"], **({"gain_db": round(gain, 1)} if gain else {})})
        t += len(y) / SR
        last = k == len(lines) - 1
        gap = 0.0 if last else manifest["paragraph_gap"] if lines[k + 1]["paragraph"] != line["paragraph"] else manifest["gap"]
        pieces += [y, np.zeros(int(gap * SR))]
        t += gap
    audio = np.concatenate([*pieces, np.zeros(int(0.5 * SR))])
    audio = audio / (np.max(np.abs(audio)) or 1.0) * 10 ** (-3 / 20)  # -3 dBFS peak; loudness is set in the mix, not here
    words = sum(len(s["spoken"].split()) for s in sentences)
    speech = sum(s["end"] - s["start"] for s in sentences)
    manifest = {**manifest, "duration": round(len(audio) / SR, 3), "words": words, "wpm_speech_only": round(words / speech * 60, 1) if speech else 0,
                "wpm_overall": round(words / (len(audio) / SR) * 60, 1), "sentences": sentences}
    wav, known = os.path.join(out, "narration.wav"), os.path.join(out, "narration.json")
    if not os.path.exists(wav) or read_json(known, {}).get("sentences") != sentences:  # an unchanged join keeps its transcript current
        sf.write(wav, audio, SR, subtype="PCM_24")
    write_json(known, manifest)
    return manifest


def rejoin(out, takes):
    """Join again with {sentence id: take}, for voice_takes.py."""
    manifest = read_json(os.path.join(out, "narration.json"))
    lines = [{**s, "take": takes.get(s["id"], s["take"])} for s in manifest.pop("sentences")]
    return join(out, lines, manifest)


# --- redo history -----------------------------------------------------------------------------------------------------

def rewrite_note(out, line):
    """After a third take the sentence is the problem: its history and two rewrites to try."""
    takes, rows = takes_of(out, line["id"]), []
    for n, t in takes.items():
        c = t.get("check") or {}
        faults = [f"{d['expected'] or '(nothing)'!r} heard as {d['heard'] or '(nothing)'!r}" for d in c.get("differences", []) if d["kind"] == "real"]
        rows.append(f"    take {n:02d}: " + ("; ".join(faults + c.get("flags", [])) or "no fault measured") if c else f"    take {n:02d}: check it next")
    middle = len(line["text"]) / 2
    breaks = [m.start() for m in re.finditer(r"(?:[,;:\u2014]| (?:and|but|because|so|which|while|when)\b)", line["text"])]
    at = min(breaks, key=lambda i: abs(i - middle), default=None)
    words = line["text"].split()
    second_half = re.sub(r"^[,;:\u2014 ]+(?:and |but |so )?", "", line["text"][at:]) if at else ""
    first = (f"{line['text'][:at].rstrip(' ,;:\u2014')}. {second_half[:1].upper()}{second_half[1:]}" if at
             else f"two sentences of about {max(len(words) // 2, 2)} words")
    heard = {d["expected"] for t in takes.values() for d in (t.get("check") or {}).get("differences", []) if d["kind"] == "real" and d["expected"]}
    second = (f"another word for {', '.join(sorted(map(repr, heard)))}, or a `spoken` reading for it in the glossary" if heard
              else "the same point in fewer words")
    return (f"\nsentence {line['i']} has {len(takes)} takes. A fault on every seed is in the sentence, so rewrite it in the script:\n"
            f"  {line['text']}\n" + "\n".join(rows) + f"\n  1. split it: {first}\n  2. use {second}")


# --- rehearsal --------------------------------------------------------------------------------------------------------

def rehearsal(out, manifest, video=None):
    """A silent captioned cut at the narration's pace, and a card of short bullets."""
    from PIL import Image, ImageDraw, ImageFont
    font, w, h = ImageFont.load_default(44), 1280, 720
    sentences = manifest["sentences"]
    with tempfile.TemporaryDirectory() as tmp:
        blank = os.path.join(tmp, "blank.png")
        Image.new("RGBA", (w, h), (0, 0, 0, 0)).save(blank)
        entries, at = [], 0.0
        for s in sentences:
            image = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            draw, rows = ImageDraw.Draw(image), [""]
            for word in s["text"].split():
                longer = f"{rows[-1]} {word}".strip()
                rows = [*rows[:-1], longer] if draw.textlength(longer, font=font) <= w - 160 else [*rows, word]
            box = 60 * len(rows)
            draw.rectangle((40, h - box - 60, w - 40, h - 30), fill=(0, 0, 0, 200))
            draw.multiline_text((w / 2, h - box / 2 - 45), "\n".join(rows), font=font, fill="white", anchor="mm", align="center", spacing=12)
            path = os.path.join(tmp, f"s{s['i']:03d}.png")
            image.save(path)
            entries += [(blank, s["start"] - at), (path, s["end"] - s["start"])]
            at = s["end"]
        entries.append((blank, max(manifest["duration"] - at, 0.1)))
        with open(os.path.join(tmp, "captions.txt"), "w", encoding="utf-8") as f:
            f.write("ffconcat version 1.0\n" + "".join(f"file '{os.path.basename(p)}'\nduration {d:.3f}\n" for p, d in entries if d > 0) + "file 'blank.png'\n")
        back = ["-i", video] if video else ["-f", "lavfi", "-i", f"color=c=0x202020:s={w}x{h}:r=60"]
        fit = f"[0:v]scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:-1:-1,setsar=1,tpad=stop=-1:stop_mode=clone[b];[b][1:v]overlay=eof_action=pass,format=yuv420p[v]"
        target = os.path.join(out, "rehearsal.mp4")
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", *back, "-f", "concat", "-safe", "0", "-i", os.path.join(tmp, "captions.txt"),
                        "-filter_complex", fit, "-map", "[v]", "-an", "-t", str(manifest["duration"]), "-c:v", "libx264", "-preset", "veryfast",
                        "-crf", "26", "-movflags", "+faststart", target], check=True)
    openers, seen = [], set()
    for s in sentences:
        if s["paragraph"] not in seen:
            seen.add(s["paragraph"])
            openers.append(s["text"])
    step = -(-len(openers) // 10)
    bullets = [" ".join(t.split()[:12]) + (" ..." if len(t.split()) > 12 else "") for t in openers[::step]]
    with open(os.path.join(out, "CARD.md"), "w", encoding="utf-8") as f:
        f.write("".join(f"- {b}\n" for b in bullets))
    print(f"rehearsal: {target} and {os.path.join(out, 'CARD.md')} ({len(bullets)} bullets)")


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("script"); ap.add_argument("--out", type=output_path, required=True)
    ap.add_argument("--voice-config", help="name under tts.voices in the editbay config (default: tts.default_voice)")
    ap.add_argument("--engine", choices=["local", "remote", "say", "hyperframes"], help="default: the voice's own engine")
    ap.add_argument("--voice", help="voice name for --engine say or hyperframes")
    ap.add_argument("--config", default=config_path())
    ap.add_argument("--glossary", help="reconcile-style glossary; a term's `spoken` field is how the voice says it")
    ap.add_argument("--story-slug", help="story part of the remote job folder (inferred from --out when omitted)")
    ap.add_argument("--producer-callsign", help="producer part of the remote job folder")
    ap.add_argument("--dry-run", action="store_true", help="print the spoken lines and what would be generated")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--gap", type=float, default=0.4, help="silence between sentences (s)")
    ap.add_argument("--paragraph-gap", type=float, default=0.8)
    ap.add_argument("--lead-in", type=float, default=0.3)
    ap.add_argument("--redo", default="", help="comma list of sentence numbers to say again with a new seed")
    ap.add_argument("--rehearsal", nargs="?", const="", metavar="VIDEO", help="also write rehearsal.mp4 and CARD.md")
    a = ap.parse_args()

    glossary = load_glossary(a.glossary)
    paragraphs, notes = parse_script(a.script)
    lines = plan(paragraphs, glossary, a.seed)
    if not lines:
        raise SystemExit(f"{a.script} has no spoken lines")
    entry, engine, name, namespace = {}, a.engine, a.voice, None
    if engine not in DRAFT_ENGINES:
        config = read_settings(a.config)
        name = a.voice_config or config.get("tts", {}).get("default_voice")
        if not name and not a.dry_run:
            raise SystemExit(f"{a.config} names no voice. Add one: voice_profile.py config NAME --write; or draft the timing with "
                             f"--engine {'say' if sys.platform == 'darwin' else 'hyperframes'}")
        entry = voice_entry(config, name, a.config) if name else {"engine": engine}
        if engine and engine != entry["engine"]:
            raise SystemExit(f"tts.voices.{name} runs {entry['engine']}, not {engine}. To change it: voice_profile.py config {name} --write"
                             + (" --host ALIAS" if engine == "remote" else ""))
        engine = entry["engine"]
        if engine == "remote" and name:
            namespace = remote_work_dir(entry, *run_identity(a.out, a.story_slug, a.producer_callsign))
    # A remote profile cannot be read from here: its identity is the one pinned in the config, which the worker must match.
    voice = {"engine": engine, "voice": name, "speaker": a.voice or (entry.get("voice") if "worker" not in entry else None), "voice_id": entry.get("voice_id"), "settings": entry.get("settings", {}),
             "language": entry.get("language", "English"),
             "identity": identity(entry) or [argument(entry, f) for f in ("--ckpt-dir", "--profile", "--reference", "--mode")]}
    for line in lines:
        line["request_sha256"] = request_of(line, voice, a.seed)
    redo = {int(x) for x in a.redo.split(",") if x.strip()}
    unknown = redo - {line["i"] for line in lines}
    if unknown:
        raise SystemExit(f"--redo {','.join(map(str, sorted(unknown)))}: the script has sentences 1 to {len(lines)}")
    selection = read_json(os.path.join(a.out, "selection.json"), {})
    todo = [line for line in lines if line["i"] in redo or current_take(a.out, line, selection) is None]
    if a.dry_run:
        if namespace:
            print(f"remote workdir: {namespace}")
        for line in lines:
            print(f"[{line['i']:03d}] {'generate' if line in todo else 'keep    '} {line['spoken']}")
        said_by = f"to generate with {name or 'af_heart'} ({engine})" if engine else "to generate, in the voice you choose next"
        print(f"{len(todo)} of {len(lines)} sentences {said_by}; {len(notes)} production notes filed")
        return
    os.makedirs(a.out, exist_ok=True)
    if notes:
        with open(os.path.join(a.out, "script-metadata.md"), "w", encoding="utf-8") as f:
            f.write("# Production notes\n\n" + "\n".join(f"- {note}" for note in notes) + "\n")
    failed = generate(a.out, todo, engine, entry, voice, a.seed, namespace) if todo else []
    for line in lines:
        line["take"] = current_take(a.out, line, selection)
        if line["i"] in redo and len(takes_of(a.out, line["id"])) >= 3:
            print(rewrite_note(a.out, line))
    missing = [line["i"] for line in lines if line["take"] is None]
    if failed or missing:
        raise SystemExit(f"sentence(s) {', '.join(map(str, sorted({*failed, *missing})))} failed in the worker (errors above); the other takes are "
                         "kept. Run the same command again to say them.")
    manifest = join(a.out, lines, {"engine": engine, "voice": name, "seed": a.seed, "gap": a.gap, "paragraph_gap": a.paragraph_gap,
                                   "lead_in": a.lead_in, "limits": entry.get("limits", {}), "disclosure": disclosures(entry) if entry.get("disclosure") else None})
    for s in manifest["sentences"]:
        print(f"[{s['i']:03d}] {s['start']:7.2f}-{s['end']:7.2f} take {s['take']:02d}  {s['text']}", file=sys.stderr)
    print(f"{len(lines)} sentences ({len(todo)} generated), {manifest['duration']}s, {manifest['wpm_overall']} wpm overall "
          f"({manifest['wpm_speech_only']} while speaking) -> {os.path.join(a.out, 'narration.wav')}")
    if a.rehearsal is not None:
        rehearsal(a.out, manifest, a.rehearsal or None)


if __name__ == "__main__":
    main()
