#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10,<3.13"
# dependencies = [
#   "numpy",
#   "uppercut-av-align>=1.0.0",
#   "mlx-whisper; sys_platform == 'darwin' and platform_machine == 'arm64'",
#   "faster-whisper; sys_platform != 'darwin' or platform_machine != 'arm64'",
# ]
# ///
"""Check every cut edge of an EDL on the source: clipped words, leftovers, and breath or dead air held at the joins.

Usage:
  keep_edges.py cut/edl.json [--source SRC] [--json qa/keep_edges.json] [--max-join 0.5] [--min-pause 0.1]
                [--asr auto|mlx|faster-whisper|off] [--asr-clean] [--asr-model M] [--keeps 0-12,20] [--language en]
The EDL is cut_plan's (keep: [{in, out, label} | {gap}]), a selects file (selects: [{id, in, out}]) or a hand-made list
of source ranges ([[in, out], ...]); --source names the media when the file doesn't. Keeps join in the listed order; a
gap (an insert) ends a join.

Two tests, because each misses what the other catches:
  1. Speech measured on pitch (speech.py), so breaths and room tone are not speech. Per keep: lead (non-speech kept
     before the first word), tail (after the last), and at each join lead + tail. Findings:
       LONG-JOIN  the join holds more than --max-join s of non-speech. A hand-set cut had nine joins of 0.74-2.13 s
                  of breath and dead air that a -40 dB level check passed; the version its speaker accepted runs
                  0.16-0.43 s.
       IN-SPEECH  speech runs through the in or out point (within 20 ms on both sides): the cut goes through a sound.
       TIGHT      the edge sits in a pause shorter than --min-pause s: a stop closure inside a word or words run
                  together. Seen: a 0.04 s closure between "dot" and "com", "iP|ad" (0.04 s), "thir|teen" (0.09 s),
                  "scree|n" (0.08 s).
       NEXT-WORD  speech resumes within --next-word s of the out, the out is at least twice as far from its own
       PREV-WORD  speech, and the extra 0.3 s of ASR holds a word the cut left out (mirror for the in). One select
                  stopped 0.15 s before its last word, "Peace", because the ASR times ran 0.7 s long; the delivered
                  voice ended on the word before.
  2. Short-window ASR. Whisper completes a cut-off word from context, so a transcript of the whole cut proves nothing.
     A doubtful edge gets 0.7 s: the tail as cut vs with 0.3 s more past the out, the head as cut vs with 0.3 s more
     before the in. When the last word of the tail (or the first of the head) changes once the audio goes on, the cut
     clipped it or kept the next word's onset: TAIL-WORD / HEAD-WORD ("this" -> "the songs", 0.2 s into "songs").
     It cannot replace test 1: a "dot|com" tail still reads "example.com" in 0.7 s, with or without the rest.
     At an edge in a clean pause (--asr-clean) a change is printed as a note: on four real cut lists every such change
     was whisper's own variation ("123cloud" vs "123 cloud yeah"), none a clipped word.
On one pre-fix EDL test 1 flags all nine edges later moved by hand (ASR alone: six).

Every finding fails the gate and prints where the edge belongs: the nearest pause that takes in the whole word, or the
end of the voice for a long join. For a plan made by cut_plan.py the last line is the command that moves those edges
and plans again. Exit 1 while there is a finding.
ASR runs only at the edges test 1 doubts (--asr-clean tests the rest too), so a clean cut never loads a model:
mlx-whisper large-v3-turbo on Apple silicon, faster-whisper large-v3-turbo elsewhere (on a Mac:
`uv run --with faster-whisper ... --asr faster-whisper`). Two 1 s transcriptions per tested edge.
cut_render.py runs this on every cut it renders; a keep may name its own "source" (a take appended to another).
"""
import argparse, difflib, json, os, platform, re, sys

import edl as cutlist
from speech import SR, Speech, decode
from output_path import output_path

NUM = {str(i): w for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                        "fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}


def tokens(text):
    text = re.sub(r"\ball right\b", "alright", text.lower()).replace("okay", "ok")
    out = []
    for w in text.split():
        w = re.sub(r"[^a-z0-9']", "", w)
        if w:
            out.append(NUM.get(w, w))
    return out


def asr_backend(name="auto", language="en", model_name=None):
    """(name, fn): fn(16 kHz samples, prompt=None) -> [(start, end, word)]. Used wherever a tool re-reads a short window."""
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")  # the last line stays the summary (verify_report reads it)
    if name == "auto":
        name = "mlx" if sys.platform == "darwin" and platform.machine() == "arm64" else "faster-whisper"
    if name == "mlx":
        from mlx_whisper.transcribe import transcribe
        repo = model_name or "mlx-community/whisper-large-v3-turbo"

        def read(x, prompt=None):
            got = transcribe(x, path_or_hf_repo=repo, language=language, condition_on_previous_text=False, initial_prompt=prompt,
                             word_timestamps=True, verbose=None)
            return [(w["start"], w["end"], w["word"].strip()) for s in got["segments"] for w in s.get("words", [])]
        return name, read
    from faster_whisper import WhisperModel
    model = WhisperModel(model_name or "large-v3-turbo", device="auto", compute_type="auto")

    def read(x, prompt=None):
        segs, _ = model.transcribe(x, language=language, beam_size=5, condition_on_previous_text=False, word_timestamps=True,
                                   initial_prompt=prompt)
        return [(w.start, w.end, w.word.strip()) for s in segs for w in s.words or []]
    return name, read


def changed(cut, ctx, at_end):
    """The cut's last (or first) token when it has no equal partner in the longer window, else None."""
    if not cut or not ctx:
        return None
    k = len(cut) - 1 if at_end else 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, cut, ctx, autojunk=False).get_opcodes():
        if i1 <= k < i2 and tag != "equal":
            return f"'{cut[k]}' -> '{' '.join(ctx[j1:j2]) or '(nothing)'}'"
    return None


def beyond(cut, ctx, at_end):
    """Words the longer window adds past the cut's edge word (after its last token, or before its first)."""
    if not ctx:
        return []
    if not cut:
        return ctx
    blocks = [b for b in difflib.SequenceMatcher(None, cut, ctx, autojunk=False).get_matching_blocks() if b.size]
    if at_end and blocks and blocks[-1].a + blocks[-1].size == len(cut):
        return ctx[blocks[-1].b + blocks[-1].size:]
    if not at_end and blocks and blocks[0].a == 0:
        return ctx[:blocks[0].b]
    return []


def parse_keeps(spec, n):
    if not spec:
        return set(range(n))
    out = set()
    for part in spec.split(","):
        a, _, b = part.partition("-")
        out |= set(range(int(a), int(b or a) + 1))
    return out


PAD = 0.12  # the pause kept at a moved edge, as cut_plan keeps it


def better_edge(sp, side, t, take_next=False):
    """Where a doubtful edge belongs: just outside the stretch of speech it cuts (or, take_next, the one past it)."""
    runs = sp.runs(max(t - 6, 0), t + 6)
    if side == "out":
        run = next((r for r in runs if r[1] > t + 0.001 and (take_next or r[0] <= t + 0.15)), None)
        if run is None:
            return None
        after = next((r[0] for r in runs if r[0] >= run[1]), sp.duration)
        return round(run[1] + min(PAD, (after - run[1]) / 2), 3)
    run = next((r for r in reversed(runs) if r[0] < t - 0.001 and (take_next or r[1] >= t - 0.15)), None)
    if run is None:
        return None
    before = next((r[1] for r in reversed(runs) if r[1] <= run[0]), 0.0)
    return round(run[0] - min(PAD, (run[0] - before) / 2), 3)


def check(items, max_join=0.5, min_pause=0.1, asr="auto", window=0.7, context=0.3, asr_near=0.3, next_word=0.25,
          wanted=None, language="en", asr_model=None, asr_clean=False, say=print):
    """Findings per keep for edl.load(...)["keep"] items. Returns {"keeps", "flagged", "asr", "moves"}."""
    media, backend = {}, []

    def source(path):
        if path not in media:
            x = decode(path)
            media[path] = (x, Speech(x))
        return media[path]

    def words(x, t0, t1):
        if not backend:
            backend.extend(asr_backend(asr, language, asr_model))
        return tokens(" ".join(w for _, _, w in backend[1](x[int(max(t0, 0) * SR):int(t1 * SR)].copy())))

    wanted = set(range(len(items))) if wanted is None else wanted
    keeps, prev, moves = [], None, {}
    for n, k in enumerate(items):
        if "gap" in k:
            prev = None; continue
        x, sp = source(k["source"])
        s, e = k["in"], k["out"]
        r = {"n": n, "label": k.get("label") or k.get("id") or "", "in": s, "out": e, "source": k["source"]}
        on, off = sp.first(s, e), sp.last(s, e)
        r["lead"] = round(on - s, 2) if on is not None else None
        r["tail"] = round(e - off, 2) if off is not None else None
        found = []  # (edge as printed, finding, where the edge belongs)
        close = {}  # side -> seconds between the edge and the speech it cuts away, when under next_word
        for side, t in (("in", s), ("out", e)):
            if t <= 0.02 or t >= sp.duration - 0.02:  # the ends of the file: nothing past them to clip
                continue
            beside = items[n + (1 if side == "out" else -1)] if 0 <= n + (1 if side == "out" else -1) < len(items) else {}
            if beside.get("source") == k["source"] and abs(beside.get("in" if side == "out" else "out", -9) - t) < 1e-3:
                continue  # the next keep carries straight on: no cut here
            # 10 ms frames: an edge within 20 ms of a pause belongs to that pause
            p = sp.pause_at(t) or sp.pause_at(t - 0.02) or sp.pause_at(t + 0.02)
            if p is None:
                found.append((side, t, "IN-SPEECH: speech runs through the cut", better_edge(sp, side, t)))
            elif p[1] - p[0] < min_pause:
                found.append((side, t, f"TIGHT: in a {p[1] - p[0]:.2f} s pause ({p[0]:.2f}-{p[1]:.2f})", better_edge(sp, side, t)))
            else:
                # speech close past the edge, which sits at least twice as far from its own speech as from the
                # speech it cuts away: the edge was probably meant to take that word too
                away, own = (p[1] - t, t - p[0]) if side == "out" else (t - p[0], p[1] - t)
                if away < next_word and 2 * away <= own and (p[1] < sp.duration if side == "out" else p[0] > 0):
                    close[side] = away
        if prev is not None and prev["tail"] is not None and r["lead"] is not None and \
                (prev["source"] != r["source"] or abs(prev["out"] - s) > 1e-3):
            r["join"] = round(prev["tail"] + r["lead"], 2)
            if r["join"] > max_join:
                why = f"LONG-JOIN: {r['join']:.2f} s of non-speech after '{prev['label'][:24]}'"
                if prev["tail"] > PAD + 0.02:
                    moves[f"out@{prev['out']:.3f}"] = round(prev["out"] - prev["tail"] + PAD, 3)
                found.append(("join", s, why, None))
                if r["lead"] > PAD + 0.02:
                    moves[f"in@{s:.3f}"] = round(s + r["lead"] - PAD, 3)
        notes = []  # ASR changes at an edge that sits in a clean pause: shown, not failed
        hot = {side for side, *_ in found if side != "join"}
        for side, t, spoken in (("out", e, off), ("in", s, on)):
            near = asr_clean and spoken is not None and abs(t - spoken) < asr_near
            if asr == "off" or n not in wanted:
                if side in close:  # no ASR to say which word: listen
                    found.append((side, t, f"{'NEXT' if side == 'out' else 'PREV'}-WORD: speech {close[side]:.2f} s "
                                           f"{'after the out' if side == 'out' else 'before the in'} (no ASR: listen)",
                                  better_edge(sp, side, t, take_next=True)))
                continue
            # Only where speech is near the edge: over 0.3 s of breath or room tone, whisper invents words
            # ("thank you", "ok") and the comparison flags nothing real.
            if not (near or side in hot or side in close):
                continue
            w, c = window, context
            if side == "out":
                cut, ctx = words(x, max(s, e - w), e), words(x, max(s, e - w), e + c)
                r["tail_words"], r["tail_ctx"] = cut, ctx
            else:
                cut, ctx = words(x, s, min(e, s + w)), words(x, s - c, min(e, s + w))
                r["head_words"], r["head_ctx"] = cut, ctx
            diff = changed(cut, ctx, at_end=side == "out")
            label = "TAIL-WORD" if side == "out" else "HEAD-WORD"
            if side in hot:
                if diff:
                    found.append((side, t, f"{label}: {diff} with {c:g} s more audio", better_edge(sp, side, t)))
            elif side in close:
                more = beyond(cut, ctx, at_end=side == "out")
                if diff or more:
                    heard = diff or f"'{' '.join(more)}'"
                    found.append((side, t, (f"NEXT-WORD: {heard} with {c:g} s more; speech resumes {close[side]:.2f} s after the out:"
                                            " the rest of the phrase, or the next one?") if side == "out" else
                                           (f"PREV-WORD: {heard} with {c:g} s more; speech ends {close[side]:.2f} s before the in:"
                                            " a phrase cut in the middle?"), better_edge(sp, side, t, take_next=True)))
            elif diff:
                notes.append(f"{side} {t:.3f} asr {label.lower()} {diff} (the edge sits in a clean pause: ASR variation)")
        r["notes"] = notes
        r["flags"] = [f"{side} {t:.3f} {why}" + (f"; the edge belongs at {to:.3f}" if to is not None else "")
                      for side, t, why, to in found]
        for side, t, _, to in found:
            if to is not None and n in wanted:
                moves[f"{side}@{t:.3f}"] = to
        if n in wanted:
            keeps.append(r)
            num = lambda v: "  -  " if v is None else f"{v:5.2f}"
            line = (f"{'FLAG' if r['flags'] else 'ok  '} {n:3d} {r['label'][:30]:30} {s:8.2f}-{e:8.2f}  lead {num(r['lead'])} "
                    f"tail {num(r['tail'])} join {num(r.get('join'))}")
            if "tail_words" in r:
                line += f" | tail: {' '.join(r['tail_words'][-4:])} || +{context:g}: {' '.join(r['tail_ctx'][-5:])}"
            if "head_words" in r:
                line += f" | head: {' '.join(r['head_words'][:4])} || -{context:g}: {' '.join(r['head_ctx'][:5])}"
            say(line)
            for f in r["flags"]:
                say(f"       {f}")
            for note in r["notes"]:
                say(f"       note: {note}")
        prev = r
    return {"keeps": keeps, "flagged": sum(1 for r in keeps if r["flags"]), "moves": moves,
            "asr": backend[0] if backend else "off" if asr == "off" else "not needed"}


def summary(result, max_join):
    joins = [r["join"] for r in result["keeps"] if "join" in r]
    return (f"{result['flagged']} of {len(result['keeps'])} keeps flagged; joins {min(joins, default=0):.2f}-"
            f"{max(joins, default=0):.2f} s (max {max_join}); asr {result['asr']}")


def fix_command(path, data, moves):
    """The line that moves the flagged edges, or None when there is nothing to move."""
    if not moves:
        return None
    pairs = ",".join(f"{k}={v:.3f}" for k, v in moves.items())
    if data.get("made_from"):
        return f"fix: {cutlist.replan_command(path)} --edge {pairs}"
    return f"fix: in {path}, move " + ", ".join(f"{k.replace('@', ' ')} to {v:.3f}" for k, v in moves.items())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("edl"); ap.add_argument("--source"); ap.add_argument("--json", type=output_path)
    ap.add_argument("--max-join", type=float, default=0.5, help="non-speech held at a join, in s (LONG-JOIN above)")
    ap.add_argument("--min-pause", type=float, default=0.1, help="shortest pause an edge may sit in, in s (TIGHT below)")
    ap.add_argument("--asr", choices=["auto", "mlx", "faster-whisper", "off"], default="auto")
    ap.add_argument("--asr-clean", action="store_true", help="run ASR at edges in a clean pause too (notes, never findings)")
    ap.add_argument("--window", type=float, default=0.7); ap.add_argument("--context", type=float, default=0.3)
    ap.add_argument("--asr-near", type=float, default=0.3, help="ASR-test an edge only when speech is this close (s)")
    ap.add_argument("--next-word", type=float, default=0.25,
                    help="speech this close past an edge (after an out, before an in) is checked for a dropped word (s)")
    ap.add_argument("--keeps", help="only these keep indices (0-based, in EDL order), e.g. 0-12,20")
    ap.add_argument("--language", default="en")
    ap.add_argument("--asr-model", help="override the backend's model (default: large-v3-turbo for either)")
    a = ap.parse_args()
    d = cutlist.load(a.edl, a.source)
    result = check(d["keep"], a.max_join, a.min_pause, a.asr, a.window, a.context, a.asr_near, a.next_word,
                   parse_keeps(a.keeps, len(d["keep"])), a.language, a.asr_model, a.asr_clean,
                   say=lambda line: print(line, flush=True))
    fix = fix_command(a.edl, d, result["moves"]) if result["flagged"] else None
    if fix:
        print(fix)
    print(summary(result, a.max_join))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"edl": a.edl, "source": d["source"], "max_join": a.max_join, "min_pause": a.min_pause, "fix": fix,
                       **result}, f, indent=1)
    sys.exit(1 if result["flagged"] else 0)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
