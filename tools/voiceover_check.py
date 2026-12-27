#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "soundfile", "soxr", "uppercut-av-align>=1.0.0", "uppercut-speech-text @ https://github.com/uppercut-labs/py-kit/releases/download/uppercut-speech-text%401.0.0/uppercut_speech_text-1.0.0-py3-none-any.whl"]
# ///
"""Did the voice say the script, and does each take sound right? Run it on every narration before timing anything to it.

TTS garbles a sentence now and then: a fluent take of the wrong words. Every sentence is compared with what a recogniser
heard, both sides in the same normal form (textnorm.py), and one real word difference fails it: a dropped "never", "in"
heard as "and". Different spellings of the same sound ($200 / two hundred dollars, timestamp / time stamp, a glossary
variant) pass and are printed.

Usage:
  voiceover_check.py narration/narration.json transcript.json [--glossary transcript/glossary.json] [--max-wer 0.05]
transcript.json: faster-whisper JSON (segments with words) of narration.wav, or a HyperFrames word array.
--max-wer accepts a sentence whose real differences are at most that share of its words; without it the limit is zero.

Each take is also measured, and a fault is a flag that voice_takes.py select weighs: pace outside 120-200 wpm while
speaking (sentences of 5 words or more), clipping, a silence over 1.5 s inside or 2 s at an end, an end cut off in
mid-sound, more than 2 LU or 10% in pitch from the narration's median. The voice's `limits` in the config change them:
{"min_wpm", "max_wpm", "target_wpm", "max_gap_s", "max_edge_s"}.

Writes the result into each take's JSON (takes/<sentence>/<NN>.json, "check"), and when every sentence passes,
words.words.json beside the narration: the written words of the script ("40", "$3.2 billion") with the times they were
heard, for captions and the beat sheet. Exit 1 when a sentence fails, with a ready --redo list.
"""
import argparse, difflib, json, os, sys

import numpy as np

from textnorm import differences, load_glossary, normalise

LIMITS = {"min_wpm": 120, "max_wpm": 200, "target_wpm": 150, "max_gap_s": 1.5, "max_edge_s": 2.0}


def words_of(path):
    """[(start, end, text)] of everything heard."""
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    raw = [(w["start"], w["end"], w["text"]) for w in d] if isinstance(d, list) else \
        [(w[0], w[1], w[2]) for s in d["segments"] for w in s.get("words") or []]
    return [(a, b, t.strip()) for a, b, t in raw if t.strip()]


def assign(sentences, heard, glossary):
    """Split the heard words between the sentences. Aligned by words, not times: a recogniser stamps sentence starts
    0.2-0.3 s early, into the pause, so time windows drop first words. Each split then moves up to four words to where
    its two neighbours have the fewest real differences."""
    script, starts = [], []
    for s in sentences:
        starts.append(len(script))
        script += normalise(s)
    said, owner = [], []
    for j, (_, _, text) in enumerate(heard):
        for word in normalise(text) or [""]:
            said.append(word)
            owner.append(j)
    owner.append(len(heard))
    blocks = difflib.SequenceMatcher(a=script, b=said, autojunk=False).get_matching_blocks()
    splits = [0]
    for start in starts[1:]:
        block = next(b for b in blocks if b.a + b.size > start or b.size == 0)
        splits.append(max(owner[min(block.b + max(start - block.a, 0), len(said))], splits[-1]))
    splits.append(len(heard))
    text = lambda a, b: " ".join(w[2] for w in heard[a:b])
    cost = lambda k, a, b: sum(max(len(d["expected"].split()), len(d["heard"].split()))
                               for d in differences(sentences[k], text(a, b), glossary) if d["kind"] == "real")
    for k in range(1, len(sentences)):
        low, high = splits[k - 1], splits[k + 1]
        options = [splits[k] + shift for shift in (0, -1, 1, -2, 2, -3, 3, -4, 4) if low <= splits[k] + shift <= high]
        if cost(k - 1, low, splits[k]) + cost(k, splits[k], high):
            splits[k] = min(options, key=lambda at: cost(k - 1, low, at) + cost(k, at, high))
    return [heard[a:b] for a, b in zip(splits, splits[1:])]


def measure(path, words, limits):
    """Pace, level faults and pitch of one take."""
    import soundfile as sf
    import soxr
    from speech import Speech
    audio, rate = sf.read(path, always_2d=True)
    audio = audio.mean(axis=1)
    loud = np.flatnonzero(np.abs(audio) > 10 ** (-50 / 20))
    if not len(loud):
        return {"flags": ["silent"], "wpm": 0}
    lead, trail = loud[0] / rate, (len(audio) - 1 - loud[-1]) / rate
    gap, span = float(np.diff(loud).max(initial=0)) / rate, (loud[-1] - loud[0] + 1) / rate
    ending = audio[-int(0.01 * rate):]
    pitch = Speech(soxr.resample(audio.astype(np.float32), rate, 16000))
    out = {"wpm": round(words / span * 60), "peak_dbfs": round(20 * np.log10(np.abs(audio).max()), 1), "lead_s": round(lead, 2),
           "trail_s": round(trail, 2), "longest_gap_s": round(gap, 2), "pitch_hz": round(float(np.median(pitch.pitch[pitch.pitched])), 1) if pitch.pitched.any() else None}
    flags = []
    if words >= 5 and not limits["min_wpm"] <= out["wpm"] <= limits["max_wpm"]:
        flags.append(f"{'fast' if out['wpm'] > limits['max_wpm'] else 'slow'} ({out['wpm']} wpm)")
    if np.abs(audio).max() >= 0.989:
        flags.append(f"clipped ({out['peak_dbfs']} dBFS)")
    if gap > limits["max_gap_s"]:
        flags.append(f"{gap:.1f} s silence inside")
    if max(lead, trail) > limits["max_edge_s"]:
        flags.append(f"{max(lead, trail):.1f} s silence at the {'start' if lead > trail else 'end'}")
    if np.sqrt((ending ** 2).mean()) > 10 ** (-30 / 20):
        flags.append("cut off at the end")
    return {**out, "flags": flags}


def stand_out(checks):
    """Flag the takes whose level or pitch leaves the narration's median. The join corrects level; pitch needs another take."""
    for key, unit in (("lufs", "LU"), ("pitch_hz", "%")):
        known = [c[key] for c in checks if c.get(key) is not None]
        for c in checks:
            if len(known) < 3 or c.get(key) is None:
                continue
            off = c[key] - np.median(known) if unit == "LU" else (c[key] / np.median(known) - 1) * 100
            if abs(off) > (2 if unit == "LU" else 10):
                kind = ("louder", "quieter") if unit == "LU" else ("higher", "lower")
                c["flags"].append(f"{abs(off):.1f} {unit} {kind[int(off < 0)]} than the rest")


def written_times(sentences, heard_by):
    """[{id, text, start, end}] for the script's own words, at the times their sounds were heard."""
    out = []
    for s, heard in zip(sentences, heard_by):
        words = s["text"].split()
        keys, said = ["".join(normalise(w)) for w in words], ["".join(normalise(w[2])) for w in heard]
        first, last = (heard[0][0], heard[-1][1]) if heard else (s["start"], s["end"])
        times = [None] * len(words)
        for a, b, size in difflib.SequenceMatcher(a=keys, b=said, autojunk=False).get_matching_blocks():
            for k in range(size):
                times[a + k] = heard[b + k][:2]
        i = 0
        while i < len(words):  # words written another way than heard share the time between their neighbours
            j = i
            while j < len(words) and times[j] is None:
                j += 1
            if j > i:
                start = times[i - 1][1] if i else first
                end = max(times[j][0] if j < len(words) else last, start)
                size = [len(w) + 1 for w in words[i:j]]
                edges = start + (end - start) * np.cumsum([0, *size]) / sum(size)
                times[i:j] = [(float(a), float(b)) for a, b in zip(edges, edges[1:])]
            i = j + 1
        out += [{"id": f"w{len(out) + k}", "text": w, "start": round(a, 3), "end": round(b, 3)} for k, (w, (a, b)) in enumerate(zip(words, times))]
    return out


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("narration"); ap.add_argument("transcript"); ap.add_argument("--max-wer", type=float, default=0.0)
    ap.add_argument("--glossary", help="reconcile-style glossary: a listed variant counts as the term, and is printed")
    a = ap.parse_args()
    glossary = load_glossary(a.glossary)
    with open(a.narration, encoding="utf-8") as f:
        narration = json.load(f)
    folder, sentences = os.path.dirname(os.path.abspath(a.narration)), narration["sentences"]
    wav = os.path.join(folder, "narration.wav")
    if os.path.exists(wav) and os.path.getmtime(a.transcript) < os.path.getmtime(wav):
        raise SystemExit(f"{a.transcript} is older than {wav}, so it holds an earlier take. Transcribe narration.wav again, then run this check")
    limits = {**LIMITS, **(narration.get("limits") or {})}
    lines = [s.get("spoken") or s["text"] for s in sentences]
    heard_by, checks, failed = assign(lines, words_of(a.transcript), glossary), [], []
    for s, line, heard in zip(sentences, lines, heard_by):
        raw = [w[2] for w in heard]
        found = differences(line, " ".join(raw), glossary)
        real = [d for d in found if d["kind"] == "real"]
        wrong = sum(max(len(d["expected"].split()), len(d["heard"].split())) for d in real)
        check = {"heard": " ".join(raw), "differences": found, "real_words": wrong, "passed": wrong <= a.max_wer * len(normalise(line)), "flags": []}
        path = os.path.join(folder, s["file"])
        if os.path.exists(path):
            check.update(measure(path, len(line.split()), limits))
            if os.path.exists(path[:-4] + ".json"):
                with open(path[:-4] + ".json", encoding="utf-8") as f:
                    check["lufs"] = json.load(f).get("lufs")
        checks.append(check)
    stand_out(checks)
    for s, line, check in zip(sentences, lines, checks):
        real = [d for d in check["differences"] if d["kind"] == "real"]
        print(f"[{s['i']:03d}] {'ok  ' if check['passed'] else 'FAIL'} {check.get('wpm', '-'):>4} wpm  {line}"
              + (f"\n       flags: {'; '.join(check['flags'])}" if check["flags"] else ""))
        for d in check["differences"]:
            print(f"       {d['kind']}: {d['expected'] or '(nothing)'!r} heard as {d['heard'] or '(nothing)'!r}")
        take = os.path.join(folder, s["file"][:-4] + ".json")
        if os.path.exists(take):
            pair = lambda ds: sorted((d["expected"], d["heard"]) for d in ds if d["kind"] == "real")
            others = [n for n in sorted(os.listdir(os.path.dirname(take))) if n.endswith(".json") and n != os.path.basename(take)]
            for name in others if real and check["heard"] else []:
                with open(os.path.join(os.path.dirname(take), name), encoding="utf-8") as f:
                    if pair((json.load(f).get("check") or {}).get("differences", [])) == pair(real):
                        print(f"       take {name[:-5]} failed on the same words, so look at the checker or the script, not the voice.\n"
                              f"       the recogniser wrote: {check['heard']}\n"
                              f"       same sound: add that spelling to the glossary's variants. Wrong sound: rewrite the sentence or give the word a `spoken` reading")
                        break
            with open(take, encoding="utf-8") as f:
                data = json.load(f)
            with open(take, "w", encoding="utf-8") as f:
                json.dump({**data, "check": check}, f, ensure_ascii=False, indent=1)
        if not check["passed"]:
            failed.append(s["i"])
    if failed:
        print(f"\n{len(failed)} sentence(s) failed. Say them again: voiceover.py SCRIPT --out {os.path.dirname(a.narration) or '.'} --redo {','.join(map(str, failed))}")
        return 1
    words = os.path.join(folder, "words.words.json")
    with open(words, "w", encoding="utf-8") as f:
        json.dump(written_times(sentences, heard_by), f, ensure_ascii=False)
    print(f"\nall {len(sentences)} sentences match the script; {sum(bool(c['flags']) for c in checks)} carry a flag. Word times: {words}\n"
          f"Pick between takes: voice_takes.py select {os.path.dirname(a.narration) or '.'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
