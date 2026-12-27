#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "uppercut-av-align>=1.1.0", "uppercut-caption-groups>=1.1.0"]
# ///
"""Reconcile a word-timestamped transcript against second opinions, then fix names with a glossary.

Pipeline (every change is logged):
  1. Majority vote: where the secondary transcript AND a third source (platform captions, or the script for
     narration) propose the same replacement for a span of the primary, take it (catches hallucinations such
     as "Wait," after long pauses, and dropped phrases). A token pass then drops single words the primary has
     that neither other source has at all (pure insertions).
  2. Patches: time-anchored find/replace for context-dependent fixes ("Cloud" -> "Kling" at 06:39),
     each with a reason. Applied before the glossary so they see the raw words.
  3. Glossary: canonical spellings for names and jargon ("Cloud Code" -> "Claude Code"), longest first.
  4. Flags: spans where all three sources disagree, and words the primary model was unsure of.
  5. With --audio: word times move onto the voice (Whisper starts a word after a pause up to 0.35 s early, at times wholly
     inside the pause, and runs a last word on into the silence), and each move over 0.1 s is logged.
  6. Faults: a phrase repeated four or more times in a row, three words in a row with no length, and (with --audio) 3 s or more of voice
     with no words. Exit 1 with each range and the command that transcribes it again and splices it in.

Inputs are faster-whisper JSON (see transcribe_faster_whisper.py) and optionally YouTube-style VTT or a script.
Only the primary needs word timestamps.

Usage:
  reconcile.py --primary a.json [--secondary b.json] [--captions c.vtt | --script s.md] [--glossary g.json]
               [--patches p.json] [--chapters info.json] [--audio audio.wav] [--speakers who.json] --out stem
who.json: [{"start": 0.0, "end": 4.2, "name": "Ana"}, ...] in seconds. Captions then break where the speaker changes and
each speaker's first cue opens with the name ("Ana: ...").
Writes stem.json (segments + words), stem.words.json (HyperFrames word array), stem.srt, stem.vtt,
stem.md (readable, by chapter) and stem.corrections.md.
"""
import argparse, difflib, html, json, os, re, sys

from output_path import output_path

PUNCT_TAIL = re.compile(r"[.,!?;:…]+$")


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def norm(tok):
    """Comparison key: lowercase, no punctuation except internal dots (5.5, kie.ai)."""
    return re.sub(r"[^a-z0-9.']", "", tok.lower().replace("-", "")).strip(".")


def fmt(t, sep=","):
    h, rem = divmod(max(t, 0), 3600); m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d}{sep}{int(round((s % 1) * 1000)) % 1000:03d}"


def mmss(t):
    return f"{int(t // 60):02d}:{int(t % 60):02d}"


def parse_time(s):
    parts = [float(p) for p in str(s).split(":")]
    t = 0.0
    for p in parts:
        t = t * 60 + p
    return t


def load_whisper(path):
    """Flat word list [{s,e,w,p,seg}] plus segment metadata."""
    d = read_json(path)
    words, segs = [], []
    for i, s in enumerate(d["segments"]):
        segs.append({"start": s["start"], "end": s["end"]})
        for w in s.get("words") or []:
            if norm(w[2]):
                words.append({"s": w[0], "e": w[1], "w": w[2], "p": w[3], "seg": i})
    return words, segs


def load_vtt(path):
    """Words from captions. YouTube auto-captions repeat the previous line as plain text in every cue,
    so when a file has word-timed <c> tags only those lines are read; plain VTT is read line by line."""
    out, seen = [], set()
    with open(path, encoding="utf-8") as f:
        raw = f.read()
    word_timed = "<c>" in raw
    for block in raw.split("\n\n"):
        lines = block.strip().splitlines()
        if not lines or "-->" not in lines[0]:
            continue
        t0 = parse_time(lines[0].split(" --> ")[0])
        for line in lines[1:]:
            if word_timed and "<c>" not in line:
                continue
            if "<c>" in line:
                pieces = [(t0, re.split(r"<\d", line)[0])] + [
                    (parse_time(f"{a}:{b}:{c}"), w)
                    for a, b, c, w in re.findall(r"<(\d+):(\d+):([\d.]+)><c>([^<]*)</c>", line)]
            else:
                pieces = [(t0, line)]
            for t, chunk in pieces:
                for tok in html.unescape(re.sub(r"<[^>]+>", "", chunk)).split():
                    if norm(tok) and (round(t, 2), tok) not in seen:
                        seen.add((round(t, 2), tok))
                        out.append({"s": t, "e": t, "w": " " + tok, "p": 1.0, "seg": -1})
    return out


def load_script(path):
    """Words of the intended text (a script) with no timings: a third opinion for narration."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    text = re.sub(r"~~~.*?~~~|<!--.*?-->", "", text, flags=re.S)
    text = "\n".join(l for l in text.splitlines() if not l.strip().startswith(("#", ">")))
    text = re.sub(r"\[[A-Za-z]\w*\]", "", text)
    return [{"s": 0.0, "e": 0.0, "w": " " + tok, "p": 1.0, "seg": -1} for tok in text.split() if norm(tok)]


def give_length(words):
    """A word Whisper gave no length ("Lives" 2.54-2.54, right after a pause) was said in the gap before it, or takes a
    little of what follows. In place; {"s", "e"} words in order."""
    for i, w in enumerate(words):
        if w["e"] - w["s"] < 0.02:
            before, after = words[i - 1]["e"] if i else 0.0, words[i + 1]["s"] if i + 1 < len(words) else w["e"] + 0.3
            if w["s"] - before >= 0.05:
                w["s"] = round(max(before, w["s"] - 0.4), 3)
            else:
                w["e"] = round(max(min(after, w["s"] + 0.3), w["s"] + 0.05), 3)


def faults(words, voice=None, longest=12, times=4, silent=3.0):
    """Stretches a transcript got wrong, as [(start, end, what)]. words: [{"s", "e", "w"}]; voice: a speech.Speech."""
    keys, out, i = [norm(w["w"]) for w in words], [], 0
    while i < len(words):
        for n in range(1, longest + 1):
            k = 1
            while keys[i + k * n:i + (k + 1) * n] == keys[i:i + n] and any(keys[i:i + n]):
                k += 1
            if k >= (6 if n == 1 else times):  # "no, no, no, no" is speech
                last = i + k * n - 1
                out.append((words[i + n]["s"], words[last]["e"], f"'{' '.join(keys[i:i + n])}' {k} times in a row"))
                i = last
                break
        i += 1
    empty = [w["e"] <= w["s"] for w in words] + [False]
    for i in range(len(words)):
        if empty[i] and not (i and empty[i - 1]):
            j = empty.index(False, i)
            if j - i >= 3:  # one on its own is a timing slip, which give_length repairs
                out.append((words[i]["s"], words[j - 1]["e"], f"{j - i} words with no length"))
    if voice is not None:
        edges = [0.0] + [t for w in words for t in (w["s"], w["e"])] + [voice.duration]
        for a, b in zip(edges[::2], edges[1::2]):
            said = sum(y - x for x, y in voice.runs(a + 0.05, b - 0.05)) if b - a >= silent else 0
            if said >= silent:
                out.append((a, b, f"{said:.1f} s of voice with no words"))
    return sorted(out)


def redo_command(audio, transcript, found):
    """The command that transcribes the faulty ranges again and splices them into the transcript."""
    ranges = ",".join(f"{max(a - 0.5, 0):.2f}-{b + 0.5:.2f}" for a, b, _ in found)
    here = os.path.dirname(os.path.abspath(__file__)).replace("\\", "/")
    return f"uv run {here}/transcribe_faster_whisper.py {audio} --range {ranges} --into {transcript}"


def speaker_of(who, t):
    return next((x["name"] for x in who if x["start"] <= t < x["end"]),
                min(who, key=lambda x: min(abs(x["start"] - t), abs(x["end"] - t)))["name"])


def split_speakers(segs, who):
    """Segments cut where the speaker changes, each marked with its speaker and named at the start of a turn."""
    out = []
    for s in segs:
        parts = []
        for w in s["words"]:
            name = speaker_of(who, (w[0] + w[1]) / 2)
            if not parts or parts[-1][0] != name:
                parts.append((name, []))
            parts[-1][1].append(w)
        for n, (name, ws) in enumerate(parts):
            text = "".join(w[2] for w in ws).strip() if len(parts) > 1 else s["text"]
            out.append({"start": s["start"] if n == 0 else ws[0][0], "end": s["end"] if n == len(parts) - 1 else ws[-1][1],
                        "text": text, "speaker": name, "words": ws})
    for prev, s in zip([{}] + out, out):
        s["cue"] = s["text"] if prev.get("speaker") == s["speaker"] else f"{s['speaker']}: {s['text']}"
    return out


def spread(tokens, s, e, seg, p=1.0):
    """Give replacement tokens evenly spaced timestamps across [s, e]."""
    n = max(len(tokens), 1); step = (e - s) / n if e > s else 0.0
    return [{"s": round(s + i * step, 2), "e": round(s + (i + 1) * step, 2), "w": " " + t, "p": p, "seg": seg}
            for i, t in enumerate(tokens)]


def majority(A, B, C, log):
    """Replace spans of A where B and C independently agree on the same alternative."""
    key = lambda ws: [norm(w["w"]) for w in ws]
    ab = difflib.SequenceMatcher(a=key(A), b=key(B), autojunk=False).get_opcodes()
    ac = difflib.SequenceMatcher(a=key(A), b=key(C), autojunk=False).get_opcodes()
    c_alt = {(i1, i2): " ".join(key(C[j1:j2])) for op, i1, i2, j1, j2 in ac if op != "equal"}
    out, flags, i = [], [], 0
    for op, i1, i2, j1, j2 in ab:
        if op == "equal":
            continue
        b_alt = " ".join(key(B[j1:j2]))
        if c_alt.get((i1, i2)) == b_alt:
            out.extend(A[i:i1])
            seg = A[i1]["seg"] if i1 < len(A) else A[-1]["seg"]
            new = [dict(w, seg=seg) for w in B[j1:j2]]
            before = "".join(w["w"] for w in A[i1:i2]).strip() or "∅"
            after = "".join(w["w"] for w in new).strip() or "∅"
            t = A[i1]["s"] if i1 < len(A) else A[-1]["e"]
            log.append(("majority", t, before, after, "secondary + third source agree"))
            out.extend(new); i = i2
        else:
            t = A[i1]["s"] if i1 < len(A) else A[-1]["e"]
            flags.append((t, "".join(w["w"] for w in A[i1:i2]).strip(), "".join(w["w"] for w in B[j1:j2]).strip(),
                          c_alt.get((i1, i2))))
    out.extend(A[i:])
    return prune_insertions(out, B, C, log), flags


def prune_insertions(A, B, C, log, max_run=4):
    """Token pass for what span voting misses: a word in A that neither B nor C has at that spot is an insertion
    (Whisper's "Wait," after a pause). Runs longer than max_run are left for a human: that is drift, not noise.
    Precision over recall: an insertion that sits inside a block where the sources heard different words is left
    alone and listed under unresolved disagreements; fix it with a patch after checking the audio."""
    key = lambda ws: [norm(w["w"]) for w in ws]
    ka = key(A)

    def orphans(other):
        """True where A's word sits in a pure delete: the other source has nothing at all opposite it.
        A replace (the other source heard *something* else there) is a substitution, not an insertion."""
        orphan = [False] * len(A)
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=ka, b=key(other), autojunk=False).get_opcodes():
            if op == "delete":
                for k in range(i1, i2):
                    orphan[k] = True
        return orphan

    ob, oc = orphans(B), orphans(C)
    drop = [ob[k] and oc[k] for k in range(len(A))]
    k, out = 0, []
    while k < len(A):
        if drop[k]:
            j = k
            while j < len(A) and drop[j]:
                j += 1
            if j - k <= max_run:
                log.append(("majority", A[k]["s"], "".join(w["w"] for w in A[k:j]).strip(), "∅",
                            "insertion: neither the secondary nor the third source has it"))
                k = j; continue
            out.extend(A[k:j]); k = j; continue
        out.append(A[k]); k += 1
    return out


def replace_window(words, k, n, tokens, log, kind, why):
    old = words[k:k + n]
    tail = PUNCT_TAIL.search(old[-1]["w"].strip()) if old else None
    toks = list(tokens)
    if toks and tail and not PUNCT_TAIL.search(toks[-1]):
        toks[-1] += tail.group(0)
    new = spread(toks, old[0]["s"], old[-1]["e"], old[0]["seg"]) if toks else []
    log.append((kind, old[0]["s"], "".join(w["w"] for w in old).strip(), " ".join(toks) or "∅", why))
    words[k:k + n] = new
    return len(new)


def apply_patches(words, patches, log):
    for p in patches:
        at, find = parse_time(p["at"]), [norm(t) for t in p["find"].split()]
        rep = p["replace"].split() if p["replace"] else []
        best = None
        for k in range(len(words) - len(find) + 1):
            if [norm(w["w"]) for w in words[k:k + len(find)]] == find:
                d = abs(words[k]["s"] - at)
                if d <= p.get("window", 15) and (best is None or d < best[1]):
                    best = (k, d)
        if best is None:
            log.append(("patch-miss", at, p["find"], p["replace"], "NOT FOUND near anchor: " + p.get("why", "")))
            continue
        replace_window(words, best[0], len(find), rep, log, "patch", p.get("why", ""))


def apply_glossary(words, glossary, log):
    rules = []
    for term in glossary.get("terms", []):
        for v in term["variants"]:
            rules.append(([norm(t) for t in v.split()], term["canonical"].split(), term.get("why", "")))
    rules.sort(key=lambda r: -len(r[0]))
    k = 0
    while k < len(words):
        for find, canon, why in rules:
            n = len(find)
            if [norm(w["w"]) for w in words[k:k + n]] == find:
                current = [w["w"].strip() for w in words[k:k + n]]
                if [PUNCT_TAIL.sub("", c) for c in current] != canon:
                    k += replace_window(words, k, n, canon, log, "glossary", why) - 1
                break
        k += 1


def merge_split_words(words, log):
    """Keep ASR timing while making a split word one caption and beat token."""
    from uppercut_caption_groups import split_off    # here, because the GPU host runs this file without the package
    merged = []
    for i, word in enumerate(words):
        token = word["w"].strip()
        if split_off(words, i, "w"):
            previous = merged[-1]
            before = (previous["w"] + word["w"]).strip()
            previous["w"] = previous["w"].rstrip() + token
            previous["e"] = word["e"]
            log.append(("caption-normalize", previous["s"], before, previous["w"].strip(),
                        "joined a word ASR split; spoken audio unchanged"))
        else:
            merged.append(dict(word))
    return merged


def rebuild_segments(words, n_segs, segs, placed=False):
    """placed: the word times were set from the audio, so a cue starts and ends with its words, not with Whisper's segment."""
    buckets = [[] for _ in range(n_segs)]
    for w in words:
        buckets[max(w["seg"], 0)].append(w)
    out, prev_end = [], "."
    for i, ws in enumerate(buckets):
        if not ws:
            continue
        text = re.sub(r"(\w) -(\w)", r"\1-\2", "".join(w["w"] for w in ws)).strip()
        # Removing an insertion ("Wait, so ...") can leave a sentence starting in lower case. Segments often start
        # mid-sentence, so capitalise a segment's first word only when the previous segment ended a sentence.
        text = re.sub(r"([.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), text)
        if re.search(r"[.!?]$", prev_end) and text[:1].islower():
            text = text[0].upper() + text[1:]
        prev_end = text
        out.append({"start": round(ws[0]["s"] if placed else min(ws[0]["s"], segs[i]["start"]), 2),
                    "end": round(ws[-1]["e"] if placed else max(ws[-1]["e"], segs[i]["end"]), 2),
                    "text": text, "words": [[w["s"], w["e"], w["w"], w["p"]] for w in ws]})
    return out


def write_md(segs, chapters, notes, path, title):
    notes = sorted(notes, key=lambda n: n[0])
    lines, para, para_start, ch_i, n_i = [f"# {title}", ""], [], None, 0, 0

    def flush():
        nonlocal para, para_start
        if para:
            lines.extend([f"**[{mmss(para_start)}]** " + " ".join(para), ""])
        para, para_start = [], None

    for s in segs:
        while ch_i < len(chapters) and s["start"] >= chapters[ch_i]["start_time"] - 0.5:
            flush(); lines.extend([f"## {mmss(chapters[ch_i]['start_time'])} {chapters[ch_i]['title']}", ""]); ch_i += 1
        while n_i < len(notes) and s["start"] >= notes[n_i][0]:
            flush(); lines.extend([f"*[{mmss(notes[n_i][0])}] {notes[n_i][1]}*", ""]); n_i += 1
        if para_start is None:
            para_start = s["start"]
        para.append(s.get("cue", s["text"]))
        if len(" ".join(para).split()) > 55 and re.search(r"[.!?]$", s["text"]):
            flush()
    flush()
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--primary", required=True); ap.add_argument("--secondary"); ap.add_argument("--captions")
    ap.add_argument("--script", help="intended text (narration script) used as the third opinion instead of captions")
    ap.add_argument("--glossary"); ap.add_argument("--patches"); ap.add_argument("--chapters")
    ap.add_argument("--title", default="Transcript"); ap.add_argument("--out", type=output_path, required=True)
    ap.add_argument("--audio", help="the recording: word times are set from it, and voice without words is found")
    ap.add_argument("--speakers", help="JSON of who speaks when: labelled captions that break at each change")
    ap.add_argument("--low", type=float, default=0.4, help="flag primary words below this probability")
    a = ap.parse_args()

    A, segs = load_whisper(a.primary)
    log, flags = [], []
    third = load_vtt(a.captions) if a.captions else (load_script(a.script) if a.script else None)
    if a.secondary and third:
        B, _ = load_whisper(a.secondary)
        A, flags = majority(A, B, third, log)
    patches = read_json(a.patches) if a.patches else {}
    apply_patches(A, patches.get("patches", []), log)
    if a.glossary:
        apply_glossary(A, read_json(a.glossary), log)
    A = merge_split_words(A, log)
    wrong, voice = faults(A), None
    give_length(A)
    if a.audio:
        from speech import Speech
        voice = Speech.load(a.audio)
        for w, s, e in voice.fit_words(A):
            if abs(w["s"] - s) > 0.1 or abs(w["e"] - e) > 0.1:
                log.append(("onset", s, f"{w['w'].strip()} {s:.2f}-{e:.2f}", f"{w['s']:.2f}-{w['e']:.2f}", "moved onto the voice"))
        wrong = sorted({*wrong, *faults(A, voice)})
    out = rebuild_segments(A, len(segs), segs, voice is not None)
    if a.speakers:
        out = split_speakers(out, read_json(a.speakers))

    chapters = read_json(a.chapters).get("chapters") or [] if a.chapters else []
    notes = [(parse_time(n["at"]), n["note"]) for n in patches.get("notes", [])]
    with open(a.out + ".json", "w", encoding="utf-8") as f:
        json.dump({"source": a.primary, "segments": out}, f, ensure_ascii=False, indent=1)
    # HyperFrames caption input: a flat, normalized word array (`hyperframes transcribe <file>` imports it as-is).
    flat = [w for s in out for w in s["words"] if w[2].strip()]
    with open(a.out + ".words.json", "w", encoding="utf-8") as f:
        json.dump([{"id": f"w{i}", "text": w[2].strip(), "start": w[0], "end": w[1]} for i, w in enumerate(flat)], f, ensure_ascii=False)
    with open(a.out + ".srt", "w", encoding="utf-8") as f:
        for i, s in enumerate(out, 1):
            f.write(f"{i}\n{fmt(s['start'])} --> {fmt(s['end'])}\n{s.get('cue', s['text'])}\n\n")
    with open(a.out + ".vtt", "w", encoding="utf-8") as f:
        f.write("WEBVTT\n\n" + "".join(f"{fmt(s['start'], '.')} --> {fmt(s['end'], '.')}\n{s.get('cue', s['text'])}\n\n" for s in out))
    write_md(out, chapters, notes, a.out + ".md", a.title)

    with open(a.out + ".corrections.md", "w", encoding="utf-8") as f:
        f.write(f"# Corrections log\n\n{len(log)} changes. Sources: primary `{a.primary}`, secondary `{a.secondary}`, "
                f"third `{a.captions or a.script}`.\n\n| at | kind | before | after | why |\n|---|---|---|---|---|\n")
        for kind, t, before, after, why in sorted(log, key=lambda r: r[1]):
            f.write(f"| {mmss(t)} | {kind} | {before} | {after} | {why} |\n")
        f.write("\n## Unresolved disagreements (primary vs secondary; third source shown when it differs too)\n\n")
        fixed_at = [r[1] for r in log if r[0] in ("patch", "glossary")]
        for t, pa, pb, pc in flags:
            if norm(pa.replace(" ", "")) != norm(pb.replace(" ", "")):
                done = " — addressed by a patch/glossary fix" if any(abs(t - x) < 2.5 for x in fixed_at) else ""
                f.write(f"- {mmss(t)}: primary `{pa or '∅'}` / secondary `{pb or '∅'}`"
                        + (f" / third `{pc}`" if pc is not None else "") + done + "\n")
        low = [w for s in out for w in s["words"] if w[3] < a.low]
        f.write(f"\n## Low-confidence primary words (< {a.low}): {len(low)}\n\n")
        f.write(", ".join(f"{mmss(w[0])} {w[2].strip()}({w[3]:.2f})" for w in low) + "\n")
    print(f"{len(out)} segments; {len(log)} changes ({sum(1 for r in log if r[0]=='majority')} majority, "
          f"{sum(1 for r in log if r[0]=='patch')} patch, {sum(1 for r in log if r[0]=='glossary')} glossary, "
          f"{sum(1 for r in log if r[0]=='caption-normalize')} caption-normalize, "
          f"{sum(1 for r in log if r[0]=='onset')} times moved, "
          f"{sum(1 for r in log if r[0]=='patch-miss')} patch misses); {len(flags)} unresolved spans; {len(wrong)} faults")
    for s, e, what in wrong:
        print(f"FAULT {s:.2f}-{e:.2f}: {what}")
    if wrong:
        print("fix, then reconcile again:", redo_command(a.audio or "AUDIO", a.primary, wrong))
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
