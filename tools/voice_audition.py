#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "soundfile", "soxr", "pillow>=10.1", "faster-whisper>=1.2", "uppercut-ffmpeg-loudness", "uppercut-revisioned-file", "uppercut-speech-text @ https://github.com/uppercut-labs/py-kit/releases/download/uppercut-speech-text%401.0.0/uppercut_speech_text-1.0.0-py3-none-any.whl"]
# ///
"""The speaker picks their voice by ear: the same lines from every candidate, level-matched, the numbers hidden.

  voice_audition.py run --voice NAME [--references A,B] [--modes icl,xvector] [--setting non_streaming_mode=false,true]
                        [--requests whole,sentence] [--seeds 1101,2202] [--lines lines.json] [--limit N] [--out DIR]
       Every combination says every line. One model load per reference and mode, under the GPU lock. Takes already made
       are kept, so it can stop at any point and continue. Default: the two references nearest 5 s and 11 s, icl, the
       profile's settings, one request per sentence, six lines, two seeds; DIR is STORE/NAME/audition (private).
  voice_audition.py check DIR [--device cpu] [--transcripts heard.json]
       Transcribe each take (faster-whisper large-v3; int8 on a CPU works) and print, per candidate, wrong words and
       mean pace beside the reference's length. heard.json {"take path": "text"} brings another recogniser's words.
  voice_audition.py page DIR
       DIR/audition.html: one file with every clip in it and the speaker's own recording first. Choosing a candidate
       shows the approve command to run.
  voice_audition.py likeness DIR --voice NAME
       Optional, on the GPU: how near each take's speaker embedding is to the recordings. On an audition it records the
       lowest score in the profile; on a narration folder it names takes well under it. In one audition it told the clone
       from another voice every time, and the speaker's favourite was not the top score: it catches a wrong voice and
       cannot rank references.
"""
import argparse, base64, hashlib, html, itertools, json, os, statistics, subprocess, sys, tempfile

import numpy as np
import soundfile as sf
import soxr

from ffpin import FFMPEG
from spoken_form import spoken
from textnorm import differences
from voice_profile import argument, config_path, read_settings, settings_of, voice_entry
from voice_refs import lufs
from voiceover import read_json, run_job, sentences_of, write_json
from output_path import output_path

HERE = os.path.dirname(os.path.abspath(__file__))
LINES = os.path.join(HERE, "..", "skills", "voice-clone", "assets", "audition-lines.json")


def takes_in(folder):
    """{relative path without .wav: metadata}"""
    found = {}
    for root, _, files in os.walk(folder):
        for name in files:
            stem = os.path.join(root, name)[:-4]
            if name.endswith(".wav") and os.path.exists(stem + ".json"):
                found[os.path.relpath(stem, folder).replace("\\", "/")] = read_json(stem + ".json")
    return dict(sorted(found.items()))


def run(a, config):
    entry = voice_entry(config, a.voice, a.config)
    profile = argument(entry, "--profile")
    if entry["engine"] != "local":
        raise SystemExit(f"tts.voices.{a.voice} runs on {entry['host']}: run the audition there, then copy its folder back for check and page")
    home = os.path.dirname(profile)
    references = read_json(os.path.join(home, "references", "manifest.json"))["references"]
    chosen = a.references.split(",") if a.references else list(dict.fromkeys(
        min(references, key=lambda r: abs(references[r]["duration_s"] - want)) for want in (5, 11)))
    for ref in chosen:
        if ref not in references:
            raise SystemExit(f"reference {ref} is not in {home}/references/manifest.json, which has {', '.join(references)}")
    corpus = read_json(a.lines)
    seeds = [int(s) for s in a.seeds.split(",")] if a.seeds else corpus["seeds"]
    factors = [[(key, settings_of([f"{key}={v}"])[key]) for v in values.split(",")] for key, _, values in (x.partition("=") for x in a.setting or [])]
    out = a.out or os.path.join(home, "audition")
    written = 0
    for ref, mode in itertools.product(chosen, a.modes.split(",")):
        plans, items = [], {}  # by id: a one-sentence line is the same request whole or by sentence
        for settings, unit, line, seed in itertools.product(map(dict, itertools.product(*factors)), a.requests.split(","), corpus["lines"][:a.limit], seeds):
            text = spoken(line["text"])
            parts = sentences_of(text) if unit == "sentence" else [text]
            settings = {**entry.get("settings", {}), **settings}
            name = "-".join([ref, mode, *(f"{k}={json.dumps(v)}" for k, v in settings.items()), unit])
            request = {"reference": references[ref]["audio_sha256"], "mode": mode, "settings": settings, "parts": parts, "seed": seed}
            stem = os.path.join(out, name.replace("=", "_").replace('"', ""), f"{line['id']}-{seed}")
            if os.path.exists(stem + ".wav") and read_json(stem + ".json", {}).get("request") == request:
                continue
            key = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()[:16]
            ids = [f"{key}-{k}" for k in range(len(parts))]
            items |= {i: {"id": i, "text": part, "seed": seed, "settings": {"language": entry.get("language", "English"), **settings}} for i, part in zip(ids, parts)}
            plans.append((stem, ids, {"candidate": name, "reference_id": ref, "mode": mode, "settings": settings, "requests": unit, "line": line["id"],
                                      "seed": seed, "text": line["text"], "spoken": text, "reference_s": references[ref]["duration_s"], "request": request}))
        if not items:
            continue
        print(f"{ref} ({mode}): {len(plans)} takes", flush=True)
        worker = {**entry["worker"], "args": [*entry["worker"]["args"], "--reference", ref, "--mode", mode]}
        work = os.path.join(out, "tts-job")
        results = run_job({**entry, "worker": worker}, [*items.values()], work)
        for stem, ids, meta in plans:
            if not all(i in results for i in ids):
                print(f"  {meta['line']} seed {meta['seed']} failed in the worker; run this again to say it")
                continue
            clips = [sf.read(os.path.join(work, i + ".wav"), dtype="float32") for i in ids]
            rate = clips[0][1]
            gap = np.zeros(int(0.4 * rate), np.float32)
            audio = np.concatenate([part for y, _ in clips for part in (y, gap)][:-1])
            os.makedirs(os.path.dirname(stem), exist_ok=True)
            sf.write(stem + ".wav", audio, rate, subtype="FLOAT")
            loud = np.flatnonzero(np.abs(audio) > 10 ** (-50 / 20))
            result = results[ids[0]]
            write_json(stem + ".json", {**meta, "duration_s": round(len(audio) / rate, 2),
                                        "wpm": round(len(meta["spoken"].split()) / (max(loud[-1] - loud[0], 1) / rate) * 60) if len(loud) else 0,
                                        "wall_s": round(sum(results[i].get("wall_s", 0) for i in ids), 2),
                                        **{k: result.get(k) for k in ("voice", "device", "dtype", "versions", "peak_mib")}})
            written += 1
        for i in results.keys() & items.keys():
            os.remove(os.path.join(work, i + ".wav"))
    print(f"{written} takes written, {len(takes_in(out))} in {out}\nNext: voice_audition.py check {out}, then voice_audition.py page {out}")


def check(a, _):
    takes = takes_in(a.dir)
    heard = read_json(a.transcripts) if a.transcripts else {}
    todo = [t for t in takes if t not in heard and "heard" not in takes[t]]
    if todo:
        from faster_whisper import WhisperModel
        model = WhisperModel(a.model, device=a.device, compute_type="int8" if a.device == "cpu" else "float16")
        for t in todo:
            audio, rate = sf.read(os.path.join(a.dir, t + ".wav"), dtype="float32")
            # Samples, not the path: faster-whisper 1.2.1 opens files with an argument newer PyAV releases removed.
            segments, _ = model.transcribe(soxr.resample(audio, rate, 16000), language=a.language, beam_size=5, condition_on_previous_text=False)
            heard[t] = " ".join(s.text.strip() for s in segments)
            print(f"  {t}: {heard[t][:80]}", flush=True)
    for t, text in heard.items():
        found = [d for d in differences(takes[t]["spoken"], text) if d["kind"] == "real"]
        takes[t].update(heard=text, differences=found, wrong_words=sum(max(len(d["expected"].split()), len(d["heard"].split())) for d in found))
        write_json(os.path.join(a.dir, t + ".json"), takes[t])
    print(f"{'candidate':50} {'reference':>9} {'takes':>5} {'wrong words':>11} {'mean wpm':>8}")
    for name, group in itertools.groupby(sorted(takes.values(), key=lambda t: t["candidate"]), key=lambda t: t["candidate"]):
        group = list(group)
        print(f"{name:50} {group[0]['reference_s']:7.1f} s {len(group):5} {sum(t['wrong_words'] for t in group):11} {statistics.mean(t['wpm'] for t in group):8.0f}")


def clip(path, gain_db):
    """A clip as a data URI: AAC, which every browser and phone plays, at one gain."""
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "clip.m4a")
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-i", path, "-af", f"volume={gain_db:.2f}dB", "-ac", "1", "-ar", "48000", "-c:a", "aac",
                        "-b:a", "128k", "-movflags", "+faststart", out], check=True)
        with open(out, "rb") as f:
            return "data:audio/mp4;base64," + base64.b64encode(f.read()).decode()


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>__TITLE__</title>
<style>
:root { color-scheme: light dark; --line: light-dark(#d5d5d0, #3a3a38); --soft: light-dark(#5c5c57, #a9a9a2); --panel: light-dark(#fff, #1d1d1c); }
* { box-sizing: border-box; }
body { margin: 0 auto; max-width: 860px; padding: 24px 16px 80px; font: 17px/1.5 system-ui, sans-serif; background: light-dark(#f6f6f3, #131312); }
h1 { font-size: 1.5rem; } h2 { font-size: 1.15rem; margin: 0 0 8px; }
section { background: var(--panel); border: 1px solid var(--line); border-radius: 12px; padding: 16px; margin: 16px 0; }
.clip { padding: 10px 0; border-top: 1px solid var(--line); } audio { width: 100%; height: 44px; display: block; margin-top: 4px; }
details, .soft { color: var(--soft); font-size: .9rem; } label { display: block; padding: 8px 0; min-height: 44px; }
textarea, select { width: 100%; font: inherit; padding: 10px; border: 1px solid var(--line); border-radius: 8px; background: transparent; color: inherit; }
code { display: block; white-space: pre-wrap; overflow-wrap: anywhere; padding: 12px; border: 1px solid var(--line); border-radius: 8px; }
</style></head><body>
<h1>__TITLE__</h1>
<p>Play your own recording first, then the same line from each candidate. Every clip has the same loudness. Stop as soon as you know which one is you.</p>
<section><h2>Your recording</h2>__OWN__</section>
__LINES__
<section><h2>Your choice</h2><div id="choices">__CHOICES__</div>
<label>Second choice<select id="backup"><option value=""></option>__OPTIONS__</select></label>
<label>What decided it<textarea id="why" rows="2" autocomplete="off"></textarea></label>
<code id="command" hidden></code></section>
<script>
const candidates = __DATA__, show = () => {
  const pick = document.querySelector("input[name=pick]:checked"), out = document.getElementById("command");
  if (!pick) return;
  const c = candidates[pick.value], b = candidates[document.getElementById("backup").value];
  const why = document.getElementById("why").value.replace(/["`$\\\\]/g, "'") || "the closest to the speaker";
  out.hidden = false;
  out.textContent = `voice_profile.py approve ${c.voice} --reference ${c.reference} --mode ${c.mode}` + (b && b.reference !== c.reference ? ` --backup ${b.reference}` : "")
    + c.settings.map(s => ` --set ${s}`).join("") + ` --why "${why}"`;
};
document.addEventListener("input", show);
document.addEventListener("play", e => document.querySelectorAll("audio").forEach(a => a !== e.target && a.pause()), true);
</script></body></html>
"""


def page(a, _):
    takes = takes_in(a.dir)
    if not takes:
        raise SystemExit(f"{a.dir} has no takes. Make them: voice_audition.py run --voice NAME --out {a.dir}")
    voice = next(iter(takes.values()))["voice"]["profile"]
    home = os.path.dirname(os.path.abspath(a.dir)) if a.home is None else a.home
    wavs = {t: os.path.join(a.dir, t + ".wav") for t in takes}
    own = {r: os.path.join(home, "references", r + ".wav") for r in dict.fromkeys(t["reference_id"] for t in takes.values())}
    own = {r: p for r, p in own.items() if os.path.exists(p)}
    level = {p: lufs(p) or -24.0 for p in [*wavs.values(), *own.values()]}
    peak = {p: 20 * np.log10(np.abs(sf.read(p)[0]).max() + 1e-9) for p in level}
    target = min([-20.0, *(level[p] - peak[p] - 1 for p in level)])  # one target every clip can reach under a -1 dBFS peak
    player = lambda p: f'<audio controls preload="none" src="{clip(p, target - level[p])}"></audio>'
    names = list(dict.fromkeys(t["candidate"] for t in takes.values()))
    label = {n: f"Candidate {k}" for k, n in enumerate(names, 1)}
    sections = []
    for line in dict.fromkeys(t["line"] for t in takes.values()):
        here = {t: m for t, m in takes.items() if m["line"] == line}
        clips = []
        for t, m in sorted(here.items(), key=lambda kv: (names.index(kv[1]["candidate"]), kv[1]["seed"])):
            wrong = "".join(f"<br>{html.escape(d['expected'] or '(nothing)')} heard as {html.escape(d['heard'] or '(nothing)')}" for d in m.get("differences", []))
            score = f", likeness {m['likeness']}" if "likeness" in m else ""
            clips.append(f'<div class="clip">{label[m["candidate"]]}{player(wavs[t])}<details><summary>Measurements</summary>{html.escape(m["candidate"])}, '
                         f'seed {m["seed"]}, reference {m["reference_s"]} s, {m["wpm"]} wpm, {m["duration_s"]} s{score}{wrong}</details></div>')
        sections.append(f"<section><h2>{html.escape(next(iter(here.values()))['text'])}</h2>{''.join(clips)}</section>")
    first = {n: next(t for t in takes.values() if t["candidate"] == n) for n in names}
    data = {label[n]: {"voice": voice, "reference": t["reference_id"], "mode": t["mode"], "settings": [f"{k}={json.dumps(v)}" for k, v in t["settings"].items()]}
            for n, t in first.items()}
    fill = {"TITLE": html.escape(f"Voice audition: {voice}"), "OWN": "".join(f'<div class="clip">{player(p)}</div>' for p in own.values()), "LINES": "".join(sections),
            "CHOICES": "".join(f'<label><input type="radio" name="pick" value="{v}"> {v}</label>' for v in label.values()),
            "OPTIONS": "".join(f"<option>{v}</option>" for v in label.values()), "DATA": json.dumps(data)}
    text = PAGE
    for key, value in fill.items():
        text = text.replace(f"__{key}__", value)
    path = os.path.join(a.dir, "audition.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"{len(takes)} clips from {len(names)} candidates at {target:.1f} LUFS -> {path} ({os.path.getsize(path) / 2 ** 20:.1f} MB)")


def likeness(a, config):
    entry = voice_entry(config, a.voice, a.config)
    profile_path = argument(entry, "--profile")
    folder = os.path.join(a.dir, "takes") if os.path.isdir(os.path.join(a.dir, "takes")) else a.dir
    takes = takes_in(folder)
    files = {os.path.abspath(os.path.join(folder, t + ".wav")): t for t in takes}
    with tempfile.TemporaryDirectory() as tmp:
        listing = os.path.join(tmp, "files.json")
        write_json(listing, list(files))
        done = subprocess.run([entry["worker"]["python"], entry["worker"]["script"], *entry["worker"]["args"], "--likeness", listing, "--lock", entry["lock"]],
                              stdout=subprocess.PIPE, text=True, encoding="utf-8", env={**os.environ, **entry["worker"].get("env", {})}, check=True)
    scores = json.loads(done.stdout)
    for path, score in scores["takes"].items():
        meta = takes[files[path]]
        write_json(path[:-4] + ".json", {**meta, "likeness": score})
    profile = read_json(profile_path)
    low, high = min(scores["takes"].values()), max(scores["takes"].values())
    print(f"the speaker's recordings against each other: {scores['own'] or 'one recording only'}\ntakes: {low} to {high}")
    if folder == a.dir:
        write_json(profile_path, {**profile, "likeness_low": low})
        return 0
    known = profile.get("likeness_low")
    if known is None:
        raise SystemExit(f"the profile has no audition range yet: voice_audition.py likeness AUDITION_DIR --voice {a.voice}")
    odd = {files[p]: s for p, s in scores["takes"].items() if s < known - 0.005}
    for t, s in odd.items():
        print(f"{t}: {s}, under the audition's lowest {known}: another voice or a failed read. Say it again with voiceover.py --redo")
    return 1 if odd else 0


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run"); r.add_argument("--voice", required=True); r.add_argument("--references"); r.add_argument("--modes", default="icl")
    r.add_argument("--setting", action="append", metavar="KEY=V1,V2", help="a generation setting to compare; repeat for more")
    r.add_argument("--requests", default="sentence", help="sentence, whole or both: one request per sentence, or per line")
    r.add_argument("--seeds"); r.add_argument("--lines", default=LINES); r.add_argument("--limit", type=int, help="only the first N lines"); r.add_argument("--out", type=output_path)
    c = sub.add_parser("check"); c.add_argument("dir"); c.add_argument("--device", default="cpu"); c.add_argument("--model", default="large-v3")
    c.add_argument("--language", default="en"); c.add_argument("--transcripts")
    p = sub.add_parser("page"); p.add_argument("dir"); p.add_argument("--home", help="the voice's folder, when DIR is not inside it")
    k = sub.add_parser("likeness"); k.add_argument("dir"); k.add_argument("--voice", required=True)
    for s in (r, c, p, k):
        s.add_argument("--config", default=config_path())
    a = ap.parse_args()
    return {"run": run, "check": check, "page": page, "likeness": likeness}[a.command](a, read_settings(a.config))


if __name__ == "__main__":
    sys.exit(main())
