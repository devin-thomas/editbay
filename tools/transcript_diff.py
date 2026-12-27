#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10,<3.13"
# dependencies = [
#   "numpy",
#   "uppercut-av-align>=1.1.0",
#   "mlx-whisper; sys_platform == 'darwin' and platform_machine == 'arm64'",
#   "faster-whisper; sys_platform != 'darwin' or platform_machine != 'arm64'",
# ]
# ///
"""Expected words vs heard words, with the audio as referee.

Use it to verify a cut (expected = cut_plan's words.cut.json), captions (expected = the caption word list), or a
narration (expected = the script's word list). A word that EXPECTED lacks and the file says is a finding, and so is one
that EXPECTED lists and the file doesn't say.

Usage:
  transcript_diff.py EXPECTED HEARD [--media FILE] [--edl cut/edl.json] [--json diff.json]
EXPECTED/HEARD: HyperFrames word arrays ([{text,start,end}]) or faster-whisper JSON (segments with words). HEARD may be
the video or audio itself: it is transcribed here, and, when a cut's <name>.render.json sits beside it, each join is
transcribed again in a 4 s window of its own, because a pass over the whole file hides doubled words ("the the").
Exit 1 when an expected word is missing or changed, a word is doubled at a join, or a word is heard that EXPECTED doesn't
have: the start of a kept line whose word was lost, the rest of a removed one, an um in a clip added after the cut pass.
ASR also invents words over pauses and moves the next word's timestamps to make room, so the audio decides (HEARD itself,
or --media): with no voice there, the word was invented. With a voice there, that stretch of voice is transcribed again on
its own, without the pause; a word that comes back was said. No model loads when nothing is in doubt.
For a cut (--edl, or edl.json beside EXPECTED) the last line is the command that repairs it: the stretch of the source is
transcribed again into the plan's transcript, the cut is planned again on it and rendered.
Also prints how far the words sit from where EXPECTED puts them: the median, the 90% range, and each word over
--max-offset (0.25 s) from the rest, which is a caption or a cue that will look late.
"""
import argparse, difflib, json, os, re, sys

import numpy as np
from uppercut_av_align import REACH

import edl as cutlist
from output_path import output_path
from speech import SR, Speech, decode

ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
FILLERS = {"um", "umm", "uh", "uhh", "uhm", "erm", "er", "hmm", "mm", "mmm"}


def norm(w):
    """ASR writes "Step 2" for a spoken "Step two": compare numbers 0-99 as words."""
    w = re.sub(r"[^a-z0-9']", "", w.lower().replace("-", ""))
    if w.isdigit() and int(w) < 100:
        n = int(w)
        return ONES[n] if n < 20 else TENS[n // 10] + ("" if n % 10 == 0 else ONES[n % 10])
    return w


def words(path):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    if isinstance(d, list):
        return [(w["start"], w["end"], w["text"].strip()) for w in d if norm(w["text"])]
    return [(w[0], w[1], w[2].strip()) for s in d["segments"] for w in s.get("words") or [] if norm(w[2])]


def names(expected):
    """The names in a word list, as a spelling hint. Whole sentences in a prompt come back as if they were heard."""
    found = [w[2].strip(".,?!") for p, w in zip(expected, expected[1:]) if w[2][:1].isupper() and not p[2].endswith((".", "?", "!"))]
    return ". ".join(dict.fromkeys(found)) + "." if found else None


def compare(E, H):
    """(findings, review, offsets): offsets are (heard start - expected start, expected word) for words that match."""
    ke, kh = [norm(w[2]) for w in E], [norm(w[2]) for w in H]
    findings, review, offsets = [], [], []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=ke, b=kh, autojunk=False).get_opcodes():
        if op == "equal":
            offsets += [(H[j1 + k][0] - E[i1 + k][0], E[i1 + k]) for k in range(i2 - i1)]
            continue
        exp = " ".join(w[2] for w in E[i1:i2]); got = " ".join(w[2] for w in H[j1:j2])
        # "time stamp" vs "timestamp": same letters, different spacing, not a finding.
        if "".join(ke[i1:i2]) == "".join(kh[j1:j2]):
            continue
        t = E[i1][0] if i1 < len(E) else (H[j1][0] if j1 < len(H) else 0)
        fillers = [w for w in H[j1:j2] if norm(w[2]) in FILLERS]
        rest = [w for w in H[j1:j2] if norm(w[2]) not in FILLERS]
        findings += [{"t": round(w[0], 2), "end": round(w[1], 2), "kind": "filler", "expected": "", "heard": w[2]} for w in fillers]
        if op == "insert":
            # An insertion cannot be judged from the transcript: said_again() reads the audio.
            review += [{"t": round(w[0], 2), "end": round(w[1], 2), "kind": "insertion", "heard": w[2]} for w in rest]
        elif [norm(w[2]) for w in rest] != ke[i1:i2]:
            findings.append({"t": round(t, 2), "kind": "missing" if not rest else "changed", "expected": exp, "heard": got})
    return findings, review, offsets


def check_join(E, heard, t, reach):
    """What a short window over one join shows that the whole-file pass hid. `heard` is on the file's clock."""
    exp = [w for w in E if t - reach <= (w[0] + w[1]) / 2 < t + reach]
    ke, kh = [norm(w[2]) for w in exp], [norm(w[2]) for w in heard if norm(w[2])]
    heard = [w for w in heard if norm(w[2])]
    findings, review = [], []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=ke, b=kh, autojunk=False).get_opcodes():
        if op == "equal" or i1 == 0 and j1 == 0 or i2 == len(ke) and j2 == len(kh):
            continue  # a window's own ends fall inside words
        got = " ".join(w[2] for w in heard[j1:j2])
        n = j2 - j1
        if op == "insert" and (kh[j1:j2] == kh[j2:j2 + n] or kh[j1:j2] == kh[max(j1 - n, 0):j1]):
            findings.append({"t": round(heard[j1][0], 2), "kind": "doubled", "expected": got, "heard": f"{got} {got}"})
        elif op == "delete":
            findings.append({"t": round(exp[i1][0], 2), "kind": "missing at the join", "expected": " ".join(w[2] for w in exp[i1:i2]), "heard": ""})
        elif op == "insert":
            review += [{"t": round(w[0], 2), "end": round(w[1], 2), "kind": "at the join", "heard": w[2]} for w in heard[j1:j2]]
        else:
            review.append({"t": round(heard[j1][0], 2), "kind": "at the join", "heard": got})
    return findings, review


def said_again(extra, H, x, voice, read):
    """The words of `extra` ([{"t", "end", "heard"}]) that a voice says. H: [(stamped start, middle once placed on the voice,
    word)] for every heard word, the extra ones included."""
    out, windows = [], {}
    for e in extra:
        # Whisper stamps a word up to REACH before its sound. The runs of voice it can belong to, and only those.
        runs = [r for r in voice.runs(max(e["t"] - 6, 0), e["end"] + 6) if r[1] > e["t"] and r[0] < e["end"] + REACH]
        if runs:
            windows.setdefault((runs[0][0], runs[-1][1]), []).append(e)
    if not windows:
        return out
    read = read()
    doubtful = {(norm(e["heard"]), e["t"]) for e in extra}
    for (a, b), found in windows.items():
        if not holds_speech(x[int(a * SR):int(b * SR)]):
            continue
        again = [norm(w) for _, _, w in read(x[int(max(a - 0.15, 0) * SR):int((b + 0.15) * SR)].copy())]
        for key in dict.fromkeys(norm(e["heard"]) for e in found):
            known = sum(norm(w) == key and a <= middle < b and (key, round(s, 2)) not in doubtful for s, middle, w in H)
            out += [e for e in found if norm(e["heard"]) == key][:max(again.count(key) - known, 0)]
    return out


def holds_speech(x):
    """Music has pitch too. faster-whisper brings a voice detector that tells them apart; without it the reading decides."""
    try:
        from faster_whisper.vad import get_speech_timestamps
    except ImportError:
        return True
    return bool(get_speech_timestamps(np.concatenate([np.zeros(SR // 2, np.float32), x, np.zeros(SR // 2, np.float32)])))


def repair_command(edl, spots, E):
    """The command that reads the source again under these moments of the cut, plans the cut on it and renders it."""
    d, base = cutlist.load(edl), os.path.dirname(os.path.abspath(cutlist.edl_path(edl)))
    made = d.get("made_from") or {}
    texts = {os.path.normcase(cutlist.resolve(s["path"], base)): cutlist.resolve(t["path"], base)
             for s, t in zip(made.get("sources", []), made.get("transcripts", []))}
    fps, at, ranges = d.get("fps") or 60, 0.0, {}
    for k in d["keep"]:
        length = k["gap"] if "gap" in k else (round(k["out"] * fps) - round(k["in"] * fps)) / fps
        mine = [t for t in spots if "gap" not in k and at - 0.03 <= t < at + length]
        if mine:
            # A long keep is read between two pauses of the words around the moment, a short one whole.
            gaps = [(p[1] + q[0]) / 2 - at for p, q in zip(E, E[1:]) if length > 30 and q[0] - p[1] >= 0.15 and at < p[1] < at + length]
            lo = max([g for g in gaps if g < min(mine) - at - 2], default=0.0)
            hi = min([g for g in gaps if g > max(mine) - at + 2], default=length)
            voice = Speech.load(k["source"])
            # The pause beside a kept edge goes too: the mistimed word is stamped there.
            before, after = (voice.pause_at(k[side]) or (k[side],) * 2 for side in ("in", "out"))
            start = max(before[0] + 0.05, 0) if lo == 0 and before[1] > before[0] else k["in"] + lo
            end = after[1] - 0.05 if hi == length and after[1] > after[0] else k["in"] + hi
            ranges.setdefault(k["source"], []).append((start, end))
        at += length
    tool, path, steps = cutlist.tool_command, cutlist.edl_path(edl).replace("\\", "/"), []
    for source, spans in ranges.items():
        transcript = texts.get(os.path.normcase(source))
        if not transcript:
            transcript = os.path.splitext(source)[0] + ".json"
            return (tool("transcribe_faster_whisper.py", source, "--verbatim", "--out", os.path.splitext(source)[0]) + " && " +
                    tool("cut_plan.py", transcript, "--media", source, "--out", base) + " && " + tool("cut_render.py", path))
        steps.append(tool("transcribe_faster_whisper.py", source.replace("\\", "/"), "--range", ",".join(f"{a:.2f}-{b:.2f}" for a, b in spans),
                          "--verbatim", "--into", transcript.replace("\\", "/")))
    return " && ".join([*steps, tool("cut_plan.py", "--replan", path), tool("cut_render.py", path)])


def listen(media, expected, asr, model, reach=2.0):
    """Transcribe the media, then each join on its own. Returns (heard words, join findings, join review, samples, reader)."""
    from keep_edges import asr_backend
    x = decode(media)
    _, read = asr_backend(asr, "en", model)
    hint = names(expected)
    heard = [w for w in read(x, hint) if norm(w[2])]
    findings, review = [], []
    report = os.path.splitext(media)[0] + ".render.json"
    if os.path.exists(report):
        with open(report, encoding="utf-8") as f:
            joins = [j["t"] for j in json.load(f).get("joins", []) if not j.get("insert")]
        for t in joins:
            a = max(t - reach, 0)
            window = [(a + s, a + e, w) for s, e, w in read(x[int(a * SR):int((t + reach) * SR)].copy(), hint)]
            f, r = check_join(expected, window, t, reach)
            findings += f; review += r
        print(f"{len(joins)} joins read again in {2 * reach:g} s windows")
    return heard, findings, review, x, read


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("expected"); ap.add_argument("heard"); ap.add_argument("--json", type=output_path)
    ap.add_argument("--media", help="the audio HEARD was transcribed from: says whether an extra word was really spoken")
    ap.add_argument("--edl", help="the cut list EXPECTED comes from (default: edl.json beside EXPECTED or the media)")
    ap.add_argument("--max-offset", type=float, default=0.25, help="list words this far (s) from the median offset")
    ap.add_argument("--asr", choices=["auto", "mlx", "faster-whisper"], default="auto"); ap.add_argument("--asr-model")
    a = ap.parse_args()
    E, media, x, read, at_joins, join_review = words(a.expected), a.media, None, None, [], []
    if a.heard.lower().endswith(".json"):
        H = words(a.heard)
        x = decode(media) if media else None
    else:
        media = a.heard
        H, at_joins, join_review, x, read = listen(a.heard, E, a.asr, a.asr_model)
    voice = Speech(x) if x is not None else None
    findings, review, offsets = compare(E, H)
    if voice is not None:
        # A filler over silence is ASR's invention.
        spoken = lambda f: sum(y - x for x, y in voice.runs(f["t"], f["end"])) >= 0.1
        review += [{**f, "kind": "insertion"} for f in findings if f["kind"] == "filler" and not spoken(f)]
        findings = [f for f in findings if f["kind"] != "filler" or spoken(f)]
        placed = [{"s": s, "e": e, "w": w} for s, e, w in H]
        voice.fit_words(placed)  # ASR starts a word inside the pause before it: measure from where the voice starts
        offsets = compare(E, [(w["s"], w["e"], w["w"]) for w in placed])[2]

        def reader():
            from keep_edges import asr_backend
            return read or asr_backend(a.asr, "en", a.asr_model)[1]
        extra = [r for r in review if r["kind"] == "insertion" and norm(r["heard"]) not in FILLERS]
        join_review = [r for r in join_review if not any(norm(r["heard"]) == norm(e["heard"]) and abs(r["t"] - e["t"]) < 1 for e in extra)]
        extra += [r for r in join_review if "end" in r and norm(r["heard"]) not in FILLERS]
        said = said_again(extra, [(h[0], (w["s"] + w["e"]) / 2, h[2]) for h, w in zip(H, placed)], x, voice, reader)
        sounds = {(norm(h[2]), round(h[0], 2)): round(w["s"], 2) for h, w in zip(H, placed)}
        findings += [{**e, "t": sounds.get((norm(e["heard"]), e["t"]), e["t"]), "kind": "extra", "expected": ""} for e in said]
        review = [r for r in review if not any(r is e for e in said)]
        join_review = [r for r in join_review if not any(r is e for e in said)]
    elif review:
        raise SystemExit(f"transcript_diff: {len(review)} words are heard that {a.expected} does not list ({', '.join(r['heard'] for r in review[:6])}), and "
                         "only the sound tells whether they were said. Run it again with the file they were heard in: "
                         + cutlist.tool_command("transcript_diff.py", a.expected, a.heard, "--media", "FILE"))
    seen = {(f["kind"], round(f["t"])) for f in findings}
    findings += [f for f in at_joins if ("missing", round(f["t"])) not in seen]
    review += join_review
    middle = sorted(o for o, _ in offsets)
    median = middle[len(middle) // 2] if middle else 0.0
    late = [{"t": round(w[0], 2), "word": w[2], "offset": round(o, 2)} for o, w in offsets if abs(o - median) > a.max_offset]
    for f in sorted(findings, key=lambda f: f["t"]):
        print(f"FINDING {f['t']:7.2f}s {f['kind']}: expected '{f.get('expected', '')}' heard '{f.get('heard', '')}'")
    for r in review:
        print(f"unsaid  {r['t']:7.2f}s ASR wrote '{r['heard']}' and the sound there does not say it" if "end" in r else
              f"review  {r['t']:7.2f}s the join, read on its own, comes out as '{r['heard']}'")
    for x in late:
        print(f"offset  {x['t']:7.2f}s '{x['word']}' is heard {x['offset']:+.2f} s from where it is expected")
    if offsets:
        near = sorted(abs(o) for o, _ in offsets)
        print(f"offset median {median:+.2f} s, 90% within {near[int(0.9 * (len(near) - 1))]:.2f} s, worst {near[-1]:.2f} s")
    beside = [os.path.join(os.path.dirname(os.path.abspath(p)), "edl.json") for p in (a.expected, media) if p]
    cut, fix = a.edl or next((p for p in beside if os.path.isfile(p)), None), None
    if findings and cut:
        # A missing word has its planned time; the rest are on the file's clock, which starts later when an intro comes first.
        on_plan = lambda f: f["t"] - (0 if f["kind"].startswith(("missing", "changed")) or abs(median) < 0.3 else median)
        fix = repair_command(cut, [on_plan(f) for f in findings], E)
        print(f"fix: {fix}")
    elif findings:
        print(f"fix: say those words again or correct {a.expected}, then: " + cutlist.tool_command("transcript_diff.py", a.expected, media or a.heard))
    print(f"{len(E)} expected words, {len(H)} heard; {len(findings)} findings, {len(review)} words ASR invented")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"findings": findings, "review": review, "offset_median": round(median, 3), "late": late, "fix": fix}, f, indent=1)
    sys.exit(1 if findings else 0)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
