#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10,<3.13"
# dependencies = [
#   "numpy",
#   "uppercut-av-align>=1.1.0",
#   "uppercut-caption-groups>=1.1.0",
#   "mlx-whisper; sys_platform == 'darwin' and platform_machine == 'arm64'",
#   "faster-whisper; sys_platform != 'darwin' or platform_machine != 'arm64'",
# ]
# ///
"""Plan a rough cut from a word-timed transcript: dead air, fillers, and retakes, snapped to frames.

Usage:
  cut_plan.py TRANSCRIPT.json --media SOURCE.mp4 --out cut/ [--max-gap 0.7 --keep-gap 0.24] [--fillers um,uh,erm]
              [--implicit-retakes suggest|apply|off] [--protect 12.0-15.5,...] [--append TAKE.mp4=TAKE.json ...]
              [--selects selects.json] [--picture auto|screen|camera|off] [--asr auto|mlx|faster-whisper|off]
  cut_plan.py --replan cut/edl.json [--restore r12,r18] [--cut r7] [--use-take t1:2] [--decisions decisions.json]
              [--edge out@233.300=233.710] [any option above, to change it]
  cut_plan.py --lock cut/edl.json --by NAME
  --replan     plans again from the options, decisions and paths stored in the EDL. Decisions add up: a removal that was
               restored stays restored. Only what a decision names changes; every other in and out frame stays equal.
  --append     another take after the source (an outro recorded later), with its own transcript: it gets the same dead-air,
               filler and edge treatment.
  --selects    source ranges in OUTPUT order, each snapped into silence like any cut and cleaned of dead air and fillers
               inside: [{"in": 100.24, "out": 106.01, "label": "intro", "quote": "...", "reason": "...", "beat": "..."},
               {"gap": 3.0, "label": "insert"}, {"source": "take2.wav", "transcript": "take2.json", "quote": "..."}, ...]
               in/out are the first word's start and the last word's end. A quote is checked against the words inside the
               range (exit 1 with the range that does hold it); with a quote alone the range is looked up. A gap is a
               black, silent slot of exact frames. "source" + "transcript" take the range from another file.
  --lock       checks the plan, its render and its edges, then writes cut/LOCK.json: the cut that graphics are built on.
TRANSCRIPT: reconcile/faster-whisper JSON (segments with words [start, end, word, prob]) on the SOURCE timeline. MEDIA may
be audio only (voice takes for a voice-led piece); --fps then sets the edit's frame rate (60).
Writes:
  cut/edl.json         {source, fps, duration, keep:[{in,out}], remove:[{id,in,out,reason,text}], decide, takes, stats, ...}
  cut/KEEP-LIST.md     what needs a decision, the longest removals, every removal with its id and words, the takes of each
                       repeated line, and the whole transcript with the removals struck through
  cut/words.cut.json   HyperFrames word array retimed onto the cut timeline (captions/beats after the cut)
Rules:
  - dead air: a gap between words longer than --max-gap shrinks to --keep-gap (kept half on each side)
  - dead air is left in, and listed under "Decide" with the command that cuts it, when something happens in it: the
    picture changes over more than 3 s (typing, a demo running), a laugh or a clap sounds, or a voice speaks with no
    words in the transcript. --picture camera treats movement as a person sitting there.
  - a word of 1.2 s or more can hide a retake: Whisper prints the line once and hides the pause and the second take in one
    word's length. Voice after such a word, and voice between words, is transcribed again on its own and joins the plan.
  - fillers: standalone um/uh/erm (pass --fillers to change; "like"/"you know" are never removed by default), when a
    pause sits on both sides. One run into its neighbours stays in, and is listed.
  - retakes: an explicit restart phrase ("let me start that again", "scratch that", ...) removes the abandoned
    sentence and the phrase when the speaker then restarts with the same opening words; implicit restarts
    (the same 3+ words again within 12 s, after a pause or a comma) are suggested, not applied, by default.
    Every take of a line is kept in a group (t1, t2, ...): --use-take t1:1 swaps the take, nothing else moves.
  - --protect ranges are never cut (a deliberate pause, a punchline beat)
Every cut point is moved into a real pause (the audio, not the word timestamps, which drift 100-300 ms and more
next to long pauses) and then onto a frame boundary. Pauses are found on pitch (speech.py): a level threshold counts
breaths and room tone as speech. Each edge keeps --edge-pad (0.12 s) of the pause next to the voice, at most half the
pause; a pause must last 0.15 s, so a stop's closure inside a word never takes an edge.
Measured on a 9:39 take with keep_edges.py, level snapping as it was:
  15 selects        level: 14 hard edges ("no silence"), joins 0.04-1.16 s, 5 over 0.5 s
                    pitch: 2 hard edges (no pause before "editor", after "all"), joins 0.12-0.26 s
  whole take        level: 39 joins over 0.5 s (to 1.58 s), 390.8 s kept; pitch: joins 0.14-0.26 s, 353.8 s kept,
                    1 keep flagged (a retake restarted without a pause)
--edges level restores the envelope (--silence-db) with 0.04 s pads, for audio with no voiced speech.
The EDL records a fingerprint of the transcript and the sources; cut_render.py stops when either changed.
"""
import argparse, json, math, os, re, subprocess, sys

import numpy as np
from uppercut_caption_groups import join_split

import edl as cutlist
from ffpin import FFMPEG
from keep_edges import asr_backend
from media_probe import ffprobe, nominal_rate
from reconcile import give_length
from speech import HOP, SR, Speech, decode
from output_path import output_path

MARKERS = ["sorry let me start that again", "let me start that again", "let me start again", "let me try that again",
           "let me redo that", "let me say that again", "start over", "scratch that", "cut that", "take two",
           "one more time", "let me rephrase"]
LONG_WORD = 1.2  # s: over this a word may hide a second take (documented on 17 hidden retakes; no false flag at 1.2)


def norm(w):
    return re.sub(r"[^a-z0-9']", "", w.lower())


def probe(path, fps=None):
    """(seconds, fps, has picture). Seconds is the picture's length: audio that runs on past it has no frames to show."""
    d = ffprobe(path)
    if d is None:
        raise SystemExit(f"cut_plan: {path} is not a media file ffprobe can read")
    total = float(d["format"].get("duration") or 0)
    v = next((s for s in d["streams"] if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    if v is None:
        return total, float(fps or 60), False
    return min(total, float(v.get("duration") or total)), float(nominal_rate(v)), True


def envelope(path, hop=0.01):
    """10 ms RMS envelope in dBFS of the media's audio (mono 16 kHz)."""
    raw = subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                         capture_output=True).stdout
    y = np.frombuffer(raw, dtype=np.float32)
    n = int(16000 * hop)
    frames = y[: len(y) // n * n].reshape(-1, n)
    return 20 * np.log10(np.sqrt((frames ** 2).mean(axis=1)) + 1e-9), hop


class Snapper:
    """Word timestamps from Whisper drift by 100-300 ms; the audio does not. Move each cut into a real pause: a
    removal starts `post` after the speech before it and ends `pre` before the next onset, each pad at most half the
    pause so an edge never reaches the neighbouring word. `silent` marks frames without speech: from pitch by default
    (speech.py: breaths and room tone are pauses), or from level (--edges level). Only pauses of at least `min_sil`
    count, so a stop's closure inside a word ("dot|com", "iP|ad") never takes an edge."""

    def __init__(self, silent, env, hop, window=0.35, pre=0.04, post=0.04, min_sil=0.08):
        self.env, self.hop, self.win, self.pre, self.post = env, hop, window, pre, post
        self.silent = np.asarray(silent, bool)
        n, self.ms = len(self.silent), max(int(round(min_sil / hop)), 1)
        edges = np.diff(np.concatenate([[0], self.silent.astype(np.int8), [0]]))
        starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
        self.run_a, self.run_b = np.full(n, -1), np.full(n, -1)
        for a, b in zip(starts, ends):
            self.run_a[a:b], self.run_b[a:b] = a, b
        self.pause = self.silent & (self.run_b - self.run_a >= self.ms)  # frames in a pause long enough to cut in

    def _i(self, t):
        return int(min(max(t / self.hop, 0), len(self.env) - 1))

    def _after(self, j):
        """A cut `post` after the speech that ends where frame j's pause begins (at most half the pause)."""
        a, b = self.run_a[j], self.run_b[j]
        return (a + min(self.post / self.hop, (b - a) / 2)) * self.hop

    def _before(self, j):
        """A cut `pre` before the speech that starts where frame j's pause ends (at most half the pause)."""
        a, b = self.run_a[j], self.run_b[j]
        return (b - min(self.pre / self.hop, (b - a) / 2)) * self.hop

    def start(self, t):
        # In a pause: start right after the speech before it (Whisper runs a word's end on into the silence after
        # it, "peace" 566.42-567.40 for 0.25 s of voice). In speech: the next pause, else the nearest before.
        i, w = self._i(t), int(self.win / self.hop)
        if self.pause[i]:
            return self._after(i)
        ahead = next((j for j in range(i, min(i + w, len(self.env))) if self.pause[j]), None)
        if ahead is not None:
            return self._after(ahead)
        span = range(max(i - w, 0), min(i + w, len(self.env)))
        cands = [j for j in span if self.pause[j]] or [j for j in span if self.silent[j]]
        if not cands:
            return t
        j = min(cands, key=lambda j: (abs(j - i), j))
        return max(j * self.hop, self._after(j))

    def end(self, t):
        # In a pause: just before the speech after it. In speech: the nearest onset after a real pause, up to twice
        # the window either way. Whisper misplaces words next to long pauses (one take started "this" and "till" 0.31
        # and 0.44 s early, and put the word before a number 4 s early, so the "dead air" ran into the number); the nearest onset, not the first in the window, is the kept word's rather than a removed filler's.
        i, w = self._i(t), int(self.win / self.hop)
        if self.pause[i] and self.run_b[i] < len(self.env):
            return self._before(i)
        span = range(max(i - 2 * w, 1), min(i + 2 * w, len(self.env)))
        onsets = [j for j in span if self.pause[j - 1] and not self.silent[j]]
        if onsets:
            return self._before(min(onsets, key=lambda j: (abs(j - i), -j)) - 1)
        cands = [j for j in span if self.silent[j]]
        return min(cands, key=lambda j: (abs(j - i), -j)) * self.hop if cands else t

    # Select edges need direction: a select must never lose its first or last word. Nearest-silence snapping can jump
    # forward past a soft first word, or back into the closure before a final consonant ("tourname|nt").
    def select_in(self, t, window=0.6):
        """Cut before the speech that holds t: the end of the first pause of at least min_sil before it. (time, clean)."""
        i, w = self._i(t), int(window / self.hop)
        if self.pause[i]:  # ASR start early: the word begins where this pause ends
            return (self._before(i), True) if self.run_b[i] < len(self.env) else (t, True)
        k = i
        while k > max(i - w, 0):
            if self.pause[k - 1]:
                return self._before(k - 1), True
            k -= 1
        lo = max(i - w, 0)  # speech runs straight into this word: cut at the quietest moment before it, reported
        return float(lo + min(range(i - lo + 1), key=lambda m: self.env[lo + m])) * self.hop, False

    def select_out(self, t, window=0.6):
        """Cut after the speech that holds t: the start of the first pause of at least min_sil. (time, clean)."""
        i, w = self._i(t), int(window / self.hop)
        for k in range(i, min(i + w, len(self.env))):
            if self.pause[k]:
                return self._after(k), True
        hi = min(i + w, len(self.env) - 1)  # no pause after the last word: the quietest moment after it, reported
        return float(i + min(range(hi - i + 1), key=lambda m: self.env[i + m])) * self.hop, False

    def word_run(self, s, e):
        """(pause before, start, end, pause after) in frames of the unbroken voice holding [s, e], None without voice."""
        i, j = self._i(s), max(self._i(e), self._i(s) + 1)
        near = [k for k in range(max(i - 5, 0), min(j + 5, len(self.silent))) if not self.silent[k]]
        if not near:
            return None
        a = b = near[len(near) // 2]
        while a > 0 and not self.pause[a - 1]:
            a -= 1
        while b < len(self.pause) and not self.pause[b]:
            b += 1
        before = self.run_b[a - 1] - self.run_a[a - 1] if a > 0 else 0
        after = self.run_b[b] - self.run_a[b] if b < len(self.pause) else 0
        return before, a, b, after


def load_words(path):
    d = cutlist.read_json(path)
    if isinstance(d, list):
        return [{"s": w["start"], "e": w["end"], "w": w["text"].strip()} for w in d]
    out = []
    for s in d["segments"]:
        for w in s.get("words") or []:
            if w[2].strip():
                out.append({"s": w[0], "e": w[1], "w": w[2]})
    return [{**w, "w": w["w"].strip()} for w in join_split(out, "w", "e")]


def sentence_starts(words):
    starts = [0]
    for i in range(1, len(words)):
        if (re.search(r"[.!?]$", words[i - 1]["w"]) or words[i]["s"] - words[i - 1]["e"] > 1.0
                or words[i].get("restart")):  # words found inside a long word begin a new attempt
            starts.append(i)
    return starts


def find_retakes(words, implicit):
    """[{from, to, marker, same_line, reason, applied}]: words[from:to] is an abandoned attempt that restarts at `to`."""
    toks = [norm(w["w"]) for w in words]
    starts = sentence_starts(words)
    found = []
    # Explicit markers: [abandoned sentence] + [marker] + [restart with the same opening words].
    # Longest marker first; a shorter marker inside an already matched one is the same retake.
    covered = set()
    for m in sorted(MARKERS, key=lambda x: -len(x.split())):
        mt = m.split()
        for i in range(len(toks) - len(mt) + 1):
            if toks[i:i + len(mt)] != mt or covered & set(range(i, i + len(mt))):
                continue
            covered |= set(range(i, i + len(mt)))
            j = i + len(mt)  # first word after the marker
            prev = [s for s in starts if s < i and words[i]["s"] - words[s]["s"] < 20]
            best = None
            for s in reversed(prev):
                k = 0
                while j + k < len(toks) and s + k < i and toks[s + k] == toks[j + k]:
                    k += 1
                if k >= 2:
                    best = s; break
            same = best is not None
            if best is None and prev:
                best = prev[-1]  # no matching restart: remove the sentence right before the marker
            if best is not None:
                found.append({"from": best, "to": j, "marker": i, "same_line": same,
                              "reason": f"retake: '{m}' then restart", "applied": True})
    if implicit != "off":
        # A speaker often restarts mid-sentence: "it saves your, it saves your work". A comma or a short pause will do.
        breaks = sorted({*starts, *(i for i in range(1, len(words)) if re.search(r"[,;:\u2026\-]$", words[i - 1]["w"])
                                    or words[i]["s"] - words[i - 1]["e"] > 0.3)})
        for a in breaks:
            for b in breaks:  # the nearest restart, so three attempts chain first -> second -> third
                if b <= a or words[b]["s"] - words[a]["s"] > 12:
                    continue
                k = 0
                while b + k < len(toks) and a + k < b and toks[a + k] == toks[b + k]:
                    k += 1
                if k >= 3 and not any(r["from"] <= a < r["to"] for r in found):
                    found.append({"from": a, "to": b, "marker": b, "same_line": True, "applied": implicit == "apply",
                                  "reason": f"implicit retake: restarts with '{' '.join(toks[b:b + k])}'"})
                    break
    return sorted(found, key=lambda r: r["from"])


def take_groups(words, retakes):
    """Chain retakes of one line: [{"takes": [{"from", "to", "said"}], "links": [retake, ...]}]; `to` is where the next
    attempt starts (for the last take, where its sentence ends), `said` ends before a restart phrase."""
    by_from = {r["from"]: r for r in retakes if r["same_line"]}
    nexts = {r["to"] for r in by_from.values()}
    groups = []
    for a in sorted(by_from):
        if a in nexts:
            continue
        takes, links = [], []
        while a in by_from:
            r = by_from[a]
            takes.append({"from": a, "to": r["to"], "said": r["marker"]}); links.append(r)
            a = r["to"]
        end = next((k + 1 for k in range(a, len(words)) if re.search(r"[.!?]$", words[k]["w"])
                    or k + 1 < len(words) and words[k + 1]["s"] - words[k]["e"] > 1.0), len(words))
        takes.append({"from": a, "to": end, "said": end})
        groups.append({"takes": takes, "links": links})
    return groups


def still_picture(media, spoken):
    """True when the picture often stands completely still while someone talks: a screen recording, not a camera."""
    steps = []
    for a, b in spoken[:: max(len(spoken) // 5, 1)][:6]:
        f = picture(media, a, min(b, a + 2.0), 4)
        steps += [changed_share(p, q) for p, q in zip(f, f[1:])]
    return bool(steps) and float(np.mean([s < 0.0005 for s in steps])) >= 0.25


def picture(media, a, b, fps):
    """Gray frames 640 px wide from [a, b). A long range is sampled by seeking, not decoded end to end."""
    if b - a > 60:
        shots = [picture(media, t, t + 0.2, 10)[:1] for t in np.linspace(a, b - 0.3, 24)]
        return np.concatenate([s for s in shots if len(s)])
    raw = subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", media, "-an", "-vf",
                          f"fps={fps},scale=640:360,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
    return np.frombuffer(raw[: len(raw) // 230400 * 230400], np.uint8).reshape(-1, 360, 640).astype(np.int16)


def changed_share(p, q):
    return float((np.abs(p - q) > 12).mean())


def picture_moves(media, a, b):
    """Share of the picture that ends up different from how [a, b) began. A blinking cursor is a few pixels; ten typed
    characters are over 0.05%."""
    f = picture(media, a, b, 2)
    return max((changed_share(f[0], x) for x in f[1:]), default=0.0) if len(f) else 0.0


class Take:
    """One source file with its words, its voice, and what could come out of it."""

    def __init__(self, n, media, transcript, a, read):
        self.n, self.media, self.transcript = n, media, transcript
        self.duration, self.own_fps, self.has_picture = probe(media, a.fps)
        self.words, self.listen, self.units, self.left_in, self.groups = load_words(transcript), [], [], [], []
        if not self.words:
            raise SystemExit(f"cut_plan: {transcript} has no words")
        give_length(self.words)
        self.x = decode(media)
        self.sp = Speech(self.x)
        if a.no_snap_silence:
            self.snapper = None
        elif a.edges == "pitch":
            self.snapper = Snapper(~self.sp.speech, self.sp.db, HOP, pre=a.edge_pad, post=a.edge_pad, min_sil=0.15)
        else:
            env, hop = envelope(media)
            self.snapper = Snapper(env < a.silence_db, env, hop)
        if a.edges == "pitch" and not a.no_snap_silence:
            self.recover(read)
            self.sp.fit_words(self.words)

    def recover(self, read):
        """Read again what the transcript hides: voice after a long word, and voice between words."""
        words, sp, out = self.words, self.sp, []
        inside = lambda a, b: sum(y - x for x, y in sp.runs(a, b))
        for p, q in [(None, words[0]), *zip(words, words[1:]), (words[-1], None)]:
            lo, hi = p["e"] if p else 0.0, q["s"] if q else self.duration
            # A second reading may run on into the next word, which the transcript already has.
            before_next = lambda got: [w for w in got if (w["s"] + w["e"]) / 2 < hi]
            if p is not None:
                out.append(p)
                runs = sp.runs(p["s"], min(p["e"], hi))
                if p["e"] - p["s"] >= LONG_WORD:
                    row = {"word": p["w"], "in": p["s"], "out": p["e"], "voice": round(inside(p["s"], p["e"]), 2)}
                    later = runs[1:] if sum(y - x for x, y in runs[1:]) >= 0.12 else []
                    if later:  # the first take ends here; what follows was never written down
                        a, b = later[0][0], later[-1][1]
                        p["e"] = round(runs[0][1], 3)
                        got = before_next(read(self, a, b))
                        row["heard"] = " ".join(w["w"] for w in got)
                        if got:
                            got[0]["restart"] = True
                        out += got
                    elif runs and row["voice"] >= LONG_WORD:  # no pause, yet far longer than the word
                        got = before_next(read(self, runs[0][0], runs[-1][1]))
                        row["heard"] = " ".join(w["w"] for w in got)
                        if len(got) > 1:
                            out[-1:] = got
                    self.listen.append(row)
            # A stretch that touches a neighbour is that word, mistimed; one that stands clear of both has no words.
            gap = [r for r in sp.runs(lo, hi) if r[0] > lo + 0.05 * bool(p) and r[1] < hi - 0.05 * bool(q)]
            if sum(y - x for x, y in gap) >= 0.2:
                got = before_next(read(self, gap[0][0], gap[-1][1]))
                self.listen.append({"word": "", "in": round(gap[0][0], 2), "out": round(gap[-1][1], 2),
                                    "voice": round(sum(y - x for x, y in gap), 2), "heard": " ".join(w["w"] for w in got)})
                out += got
        self.words = out

    def unit(self, s, e, kind, reason, text="", apply=True):
        return {"src": self.n, "in": s, "out": e, "kind": kind, "reason": reason, "text": text, "apply": apply, "decide": ""}


def reader(a):
    """read(take, start, end) -> words on the source clock, from a transcription of that window alone."""
    loaded = []

    def read(take, start, end):
        if a.asr == "off":
            return []
        if not loaded:
            try:
                loaded.append(asr_backend(a.asr, a.language, a.asr_model)[1])
            except ImportError:
                raise SystemExit("cut_plan: a stretch of voice has no words and needs a second transcription, but no ASR is "
                                 f"installed here. Run: {cutlist.tool_command('cut_plan.py', *sys.argv[1:])}")
        t0 = max(start - 0.15, 0)
        got = loaded[0](take.x[int(t0 * SR):int((end + 0.15) * SR)].copy())
        return [{"s": round(t0 + s, 3), "e": round(t0 + max(e, s + 0.05), 3), "w": w} for s, e, w in got if norm(w)]
    return read


def find_units(take, a, fps, camera):
    """Everything that could come out of a take, as units on frame edges. Fills take.units, take.left_in, take.groups."""
    words, dur, snapper, voice = take.words, take.duration, take.snapper, take.sp.speech
    fillers = {norm(f) for f in a.fillers.split(",") if f.strip()}
    protect = [tuple(float(x) for x in r.split("-")) for r in a.protect.split(",") if r.strip()] if take.n == 0 else []
    raw = []
    if words:
        if words[0]["s"] - a.lead > 0.05:
            raw.append(take.unit(0.0, words[0]["s"] - a.lead, "silence", "leading silence"))
        if dur - (words[-1]["e"] + a.tail) > 0.05:
            raw.append(take.unit(words[-1]["e"] + a.tail, dur, "silence", "trailing silence"))
    half = a.keep_gap / 2
    for p, q in zip(words, words[1:]):
        gap = q["s"] - p["e"]
        if gap > a.max_gap:
            raw.append(take.unit(p["e"] + half, q["s"] - half, "gap", f"dead air {gap:.2f}s"))
    for i, w in enumerate(words):
        if norm(w["w"]) not in fillers:
            continue
        if snapper:
            run = snapper.word_run(w["s"], w["e"])
            if run is None:
                continue  # the transcript has a filler where nobody speaks
            before, f0, f1, after = run
            s, e, hop = f0 * snapper.hop, f1 * snapper.hop, snapper.hop
            shared = [v["w"] for v in words if v is not w and norm(v["w"]) not in fillers
                      and min(v["e"], e) - max(v["s"], s) >= min(0.15, (v["e"] - v["s"]) / 2)]
            clean = not shared and e - s <= w["e"] - w["s"] + 0.6
            # Up to a normal pause the cut takes all but the pad; a longer one is dead air, a removal of its own.
            s = 0.0 if f0 == 0 else s - 0.35 if before * hop > a.max_gap else snapper._after(f0 - 1)
            e = dur if f1 >= len(snapper.pause) else e + 0.35 if after * hop > a.max_gap else snapper._before(f1)
            beside = [v["w"] for v in words[max(i - 1, 0):i + 2] if v["w"] in shared]
            gaps = f"runs into '{' '.join(beside)}'" if beside else "runs into its neighbours"
        else:
            lo, hi = words[i - 1]["e"] if i else 0.0, words[i + 1]["s"] if i + 1 < len(words) else dur
            clean, s, e = min(w["s"] - lo, hi - w["e"]) >= 0.08, max(lo + a.pad, w["s"] - 0.25), min(hi - a.pad, w["e"] + 0.25)
            gaps = f"{max(w['s'] - lo, 0):.2f} s before it, {max(hi - w['e'], 0):.2f} s after"
        if clean:
            raw.append(dict(take.unit(s, e, "filler", "filler", w["w"]), placed=True))
        else:
            take.left_in.append({"at": round(w["s"], 2), "word": w["w"], "why": gaps})
    retakes = find_retakes(words, a.implicit_retakes)
    take.groups = take_groups(words, retakes)
    grouped = {id(link) for g in take.groups for link in g["links"]}
    text = lambda i, j: " ".join(w["w"] for w in words[i:j])
    bounds = lambda i, j: (max(words[i]["s"] - a.pad, 0), words[j]["s"] - a.pad if j < len(words) else dur)
    for r in retakes:
        if id(r) not in grouped:
            raw.append(take.unit(*bounds(r["from"], r["to"]), "retake", r["reason"], text(r["from"], r["to"])))
    for g in take.groups:
        for n, t in enumerate(g["takes"]):
            link = g["links"][n] if n < len(g["links"]) else None
            u = take.unit(*bounds(t["from"], t["to"]), "retake", link["reason"] if link else "another take is used",
                          text(t["from"], t["to"]), apply=bool(link and link["applied"]))
            u["listed"] = link is not None
            t["unit"] = u
            raw.append(u)

    def snap(t, up):
        f = math.ceil(t * fps - 1e-6) if up else math.floor(t * fps + 1e-6)
        return min(max(f / fps, 0.0), dur)
    take.snap = snap
    for u in raw:
        s, e = u["in"], u["out"]
        if snapper and not u.get("placed") and u["kind"] in ("gap", "retake"):
            if u["kind"] == "gap":  # --keep-gap says how much pause a shortened gap keeps
                snapper.pre = snapper.post = half
            s, e = snapper.start(s), snapper.end(e)
            snapper.pre = snapper.post = a.edge_pad if a.edges == "pitch" else 0.04
        for ps, pe in protect:
            if s < pe and e > ps:
                s, e = (s, ps) if s < ps else (pe, e) if e > pe else (0, 0)
        u["in"], u["out"] = snap(s, up=True), snap(e, up=False)
    units = [u for u in raw if u["out"] - u["in"] >= 1 / fps]
    # Dead air is only silence to the microphone: look and listen before it goes.
    for u in units:
        if u["kind"] not in ("gap", "silence"):
            continue
        s, e, ends = u["in"], u["out"], u["kind"] == "silence"  # before the first word and after the last
        rows = slice(int(s / HOP), int(e / HOP))
        said = float(voice[rows].sum()) * HOP if a.edges == "pitch" and snapper else 0.0
        loud = (take.sp.db[rows] > a.sound_db) & ~voice[rows]
        if said >= 0.3:
            u["decide"] = f"holds {said:.1f} s of voice with no words in the transcript"
        elif loud.sum() * HOP >= 0.3 and not ends:
            u["decide"] = f"holds a sound, peak {float(take.sp.db[rows].max()):.0f} dBFS (a laugh, a clap, an action?)"
        elif not ends and take.has_picture and a.picture != "off" and not camera(take) and e - s > a.picture_over:
            moved = picture_moves(take.media, s, e)
            if moved >= 0.0005:
                u["decide"] = f"the picture moves ({moved:.1%} of it changes)"
        if u["decide"]:
            u["apply"] = False
    take.units = units


def merge(units):
    """Units that touch become one removal."""
    out = []
    for u in sorted(units, key=lambda u: (u["src"], u["in"], u["out"])):
        g = out[-1] if out else None
        if g and g["src"] == u["src"] and u["in"] <= g["out"] + 1e-6:
            g["out"] = max(g["out"], u["out"]); g["units"].append(u)
        else:
            out.append({"src": u["src"], "in": u["in"], "out": u["out"], "units": [u]})
    for g in out:
        g["reason"] = " + ".join(u["reason"] for u in g["units"])
        g["text"] = " ".join(u["text"] for u in g["units"] if u["text"]).strip()
    return out


def number(takes):
    """Every possible removal with an id that depends on the transcript and the options, never on the decisions."""
    units = [u for t in takes for u in t.units]
    groups = merge([u for u in units if u["apply"]])
    for g in groups:
        g["on"] = True
    held = lambda u: any(g["src"] == u["src"] and g["in"] <= u["in"] and u["out"] <= g["out"] for g in groups)
    loose = [{"src": u["src"], "in": u["in"], "out": u["out"], "units": [u], "reason": u["reason"], "text": u["text"], "on": False}
             for u in units if not u["apply"] and u.get("listed", True) and not held(u)]
    everything = sorted(groups + loose, key=lambda g: (g["src"], g["in"], g["out"]))
    for n, g in enumerate(everything, 1):
        g["id"] = f"r{n}"
    lines = [(t, g) for t in takes for g in t.groups]
    for n, (t, g) in enumerate(lines, 1):
        g["id"], g["src"] = f"t{n}", t.n
    return everything, [g for _, g in lines]


def split_ids(text):
    return [x.strip() for x in (text or "").split(",") if x.strip()]


def decide(everything, lines, decisions, fps):
    """Apply the decisions in place; returns the decisions with where each one sits, so a later plan can find it."""
    by_id, kept = {g["id"]: g for g in everything}, []
    for d in decisions.get("removals", []):
        g = by_id.get(d["id"])
        if "in" in d:  # made on an earlier plan: the id must still mean the same place
            same = lambda g: g["src"] == d.get("src", 0) and abs(g["in"] - d["in"]) < 0.1 and abs(g["out"] - d["out"]) < 0.1
            g = g if g and same(g) else next((x for x in everything if same(x)), None)
            if g is None:  # the transcript changed around it: hold on to the range itself
                g = {"id": d["id"], "src": d.get("src", 0), "in": d["in"], "out": d["out"], "units": [], "text": "",
                     "reason": "decided on an earlier plan", "on": False}
                if d["state"] == "cut":
                    everything.append(g)
                else:
                    for x in everything:  # keep the range: trim whatever reaches into it
                        if x["on"] and x["src"] == g["src"] and x["in"] < g["out"] and x["out"] > g["in"]:
                            x["in"], x["out"] = (x["in"], g["in"]) if x["in"] < g["in"] else (g["out"], max(x["out"], g["out"]))
                            x["on"] = x["out"] - x["in"] >= 1 / fps
        if g is None:
            raise SystemExit(f"cut_plan: no removal {d['id']}; this plan has {everything[0]['id']}-{everything[-1]['id']} "
                             "(see KEEP-LIST.md)" if everything else f"cut_plan: no removal {d['id']}; this plan removes nothing")
        g["on"] = d["state"] == "cut"
        kept.append({"id": g["id"], "src": g["src"], "in": round(g["in"], 4), "out": round(g["out"], 4), "state": d["state"]})
    groups = {g["id"]: g for g in lines}
    for tid, n in decisions.get("takes", {}).items():
        g = groups.get(tid)
        if g is None or not 1 <= n <= len(g["takes"]):
            raise SystemExit(f"cut_plan: no take {tid}:{n}; this plan has "
                             + (", ".join(f"{k} (takes 1-{len(v['takes'])})" for k, v in groups.items()) or "no repeated lines"))
        mine = [t["unit"] for t in g["takes"]]
        out = [u for i, u in enumerate(mine, 1) if i != n]
        for x in list(everything):  # a removal that held one of these takes keeps only what else it was for
            if not any(u is m for u in x["units"] for m in mine):
                continue
            everything.remove(x)
            rest = merge([u for u in x["units"] if not any(u is m for m in mine)])
            for k, r in enumerate(rest):
                everything.append({**r, "id": x["id"] + (chr(97 + k) if len(rest) > 1 else ""), "on": x["on"]})
        for u in out:
            i = next(k for k, m in enumerate(mine, 1) if m is u)
            everything.append({"id": f"{tid}.{i}", "src": u["src"], "in": u["in"], "out": u["out"], "units": [u], "on": True,
                               "reason": f"{tid}: take {n} is used", "text": u["text"]})
    everything.sort(key=lambda g: (g["src"], g["in"], g["out"]))
    return kept


def keeps_of(take, removals, min_keep):
    keep, t = [], 0.0
    for g in merge([{**r, "reason": r["reason"], "text": ""} for r in removals]):
        if g["in"] - t > 0:
            keep.append((t, g["in"]))
        t = max(t, g["out"])
    if take.duration - t > 0:
        keep.append((t, take.duration))
    # A sliver of silence between two removals goes with them; a sliver that holds a word stays.
    said = lambda s, e: any(s <= (w["s"] + w["e"]) / 2 < e for w in take.words)
    return [(s, e) for s, e in keep if e - s >= min_keep or said(s, e)]


def find_quote(words, quote, skip=()):
    """(first, last + 1) of the words that say the quote, fillers aside, or None."""
    want = [norm(w) for w in quote.split() if norm(w) and norm(w) not in skip]
    have = [(norm(w["w"]), i) for i, w in enumerate(words) if norm(w["w"]) and norm(w["w"]) not in skip]
    for i in range(len(have) - len(want) + 1 if want else 0):
        if [k for k, _ in have[i:i + len(want)]] == want:
            return have[i][1], have[i + len(want) - 1][1] + 1
    return None


def select_ranges(sel, takes, base, a):
    """Fill in and check each select: its take, its range from a quote, the quote against the words in the range."""
    by_path, out = {os.path.normcase(os.path.abspath(t.media)): t for t in takes}, []
    skip = {norm(f) for f in a.fillers.split(",")}
    for n, x in enumerate(sel, 1):
        x = dict(x)
        if "gap" not in x:
            take = by_path[os.path.normcase(os.path.abspath(cutlist.resolve(x["source"], base)))] if x.get("source") else takes[0]
            hit = find_quote(take.words, x["quote"], skip) if x.get("quote") else None
            where = f"; those words are at in {take.words[hit[0]]['s']}, out {take.words[hit[1] - 1]['e']}" if hit else ""
            if "in" not in x or "out" not in x:
                if not hit:
                    raise SystemExit(f"cut_plan: select {n} ('{x.get('label', '')}'): the transcript never says \"{x.get('quote')}\"")
                x["in"], x["out"] = take.words[hit[0]]["s"], take.words[hit[1] - 1]["e"]
            elif x.get("quote"):
                inside = [w["w"] for w in take.words if x["in"] - 0.05 <= (w["s"] + w["e"]) / 2 <= x["out"] + 0.05]
                plain = lambda ws: [norm(w) for w in ws if norm(w) and norm(w) not in skip]
                if plain(inside) != plain(x["quote"].split()):
                    raise SystemExit(f"cut_plan: select {n} ('{x.get('label', '')}') quotes \"{x['quote']}\", but "
                                     f"{x['in']}-{x['out']} says \"{' '.join(inside)}\"{where}")
            x["take"] = take
        out.append(x)
    return out


def build(a, base):
    """Plan with options `a`; `base` is the folder relative paths in a selects file start from. Returns (edl, words, notes)."""
    read = reader(a)
    sel = None
    if a.selects:
        sel = cutlist.read_json(a.selects); sel = sel["selects"] if isinstance(sel, dict) else sel
    files = [(a.media, a.transcript)]
    for item in a.append or []:
        media, _, transcript = item.partition("=")
        files.append((media, transcript))
    for x in sel or []:
        if x.get("source"):
            m = cutlist.resolve(x["source"], base)
            if os.path.normcase(os.path.abspath(m)) not in {os.path.normcase(os.path.abspath(f)) for f, _ in files}:
                files.append((m, cutlist.resolve(x["transcript"], base) if x.get("transcript") else ""))
    for m, t in files:
        if not os.path.exists(m):
            raise SystemExit(f"cut_plan: no such file: {m}")
        if not t or not os.path.exists(t):
            stem = os.path.splitext(m)[0]
            raise SystemExit(f"cut_plan: {m} needs a word-timed transcript{f' ({t} is not there)' if t else ''}. Make one: "
                             f"{cutlist.tool_command('transcribe_faster_whisper.py', m, '--out', stem)}")
    takes = [Take(n, m, t, a, read) for n, (m, t) in enumerate(files)]
    fps = takes[0].own_fps if takes[0].has_picture else next((t.own_fps for t in takes if t.has_picture), float(a.fps or 60))
    kinds = {}

    def camera(take):
        if take.n not in kinds:
            kinds[take.n] = a.picture == "camera" or a.picture == "auto" and not still_picture(
                take.media, [(s, e) for s, e in take.sp.runs(0, take.duration, 0.4) if e - s >= 0.8])
        return kinds[take.n]
    for t in takes:
        find_units(t, a, fps, camera)
    everything, lines = number(takes)
    decided = decide(everything, lines, a.decisions, fps)
    on = [g for g in everything if g["on"]]
    pool = {t.n: keeps_of(t, [g for g in on if g["src"] == t.n], a.min_keep) for t in takes}
    keep, sel_out = [], []  # keep: {"src", "in", "out", ...carried} | {"gap", "label"}
    if sel is None:
        keep = [{"src": t.n, "in": s, "out": e} for t in takes for s, e in pool[t.n]]
    for x in select_ranges(sel or [], takes, base, a):
        carried = {k: x[k] for k in ("label", "quote", "reason", "beat") if x.get(k)}
        if "gap" in x:  # a slot for an insert (a clip, a card): black and silence of an exact frame count
            n = max(round(float(x["gap"]) * fps), 1)
            keep.append({"gap": n / fps, "label": x.get("label", "gap")})
            sel_out.append({"gap": round(n / fps, 4), "label": x.get("label", "gap")})
            continue
        t, clean_in, clean_out = x["take"], True, True
        s0, e0 = float(x["in"]) - a.pad, float(x["out"]) + a.pad
        if t.snapper:
            (s0, clean_in), (e0, clean_out) = t.snapper.select_in(float(x["in"])), t.snapper.select_out(float(x["out"]))
        s0, e0 = t.snap(s0, up=False), t.snap(e0, up=True)
        sel_out.append({"in": round(s0, 4), "out": round(e0, 4), **carried, **({"src": t.n} if t.n else {}),
                        **({} if clean_in else {"hard_in": "no silence before the first word"}),
                        **({} if clean_out else {"hard_out": "no silence after the last word"})})
        for ks, ke in pool[t.n]:
            lo, hi, last = max(ks, s0), min(ke, e0), keep[-1] if keep else {}
            if last.get("src") == t.n and last["in"] <= lo < last["out"]:  # continuation: no repeated frames
                lo = last["out"]
            if hi - lo >= min(a.min_keep, ke - ks):
                keep.append({"src": t.n, "in": lo, "out": hi, **carried})
    moved = move_edges(keep, a.edges_moved, takes, fps)
    return assemble(a, takes, fps, everything, lines, decided, keep, sel, sel_out, moved, kinds)


def move_edges(keep, edges, takes, fps):
    """keep_edges' fixes: put one edge exactly where it says, on the frame that keeps the word. Returns the ones placed."""
    done, touched = {}, []
    for key, to in edges.items():
        side, _, at = key.partition("@")
        k = min((k for k in keep if "gap" not in k), key=lambda k: abs(k[side] - float(at)), default=None)
        if k is None or abs(k[side] - float(at)) > 0.6 / fps:
            print(f"note: --edge {key} matches no edge in this plan (it moved with the last change)")
            continue
        k[side] = takes[k["src"]].snap(to, up=side == "out")
        done[key] = to
        touched.append(k)
    for p, q in list(zip(keep, keep[1:])):  # an edge moved past its neighbour: the two keeps are one
        if any(k is p or k is q for k in touched) and p.get("src", -1) == q.get("src", -2) and p["in"] <= q["in"] < p["out"]:
            q["in"], q["out"] = p["in"], max(p["out"], q["out"])
            keep[:] = [k for k in keep if k is not p]
    return done


def retime(takes, keep, fps):
    """Words on the cut timeline. A word stays when enough of it overlaps a keep (0.15 s or half of it), clamped to it:
    a whole-span test once dropped 20 sentence-first words from captions."""
    frames = lambda x: round(x * fps)
    placed, acc = [], 0
    for k in keep:
        n = frames(k["gap"]) if "gap" in k else frames(k["out"]) - frames(k["in"])
        if "gap" not in k:
            placed.append((k, acc / fps))
        acc += n
    out = []
    for t in takes:
        mine = [(k, base) for k, base in placed if k["src"] == t.n]
        for w in t.words:
            hits = [(min(w["e"], k["out"]) - max(w["s"], k["in"]), k, base) for k, base in mine]
            hits = sorted((h for h in hits if h[0] > 0 and h[0] >= min(0.15, (w["e"] - w["s"]) / 2) - 1e-6), key=lambda h: -h[0])
            for i, (_, k, base) in enumerate(hits):
                # A word goes to one keep, unless a later select repeats the same source (a line used twice).
                if i and not (k["in"] < hits[0][1]["out"] and hits[0][1]["in"] < k["out"]):
                    continue
                out.append({"text": w["w"], "start": round(float(max(w["s"], k["in"]) - k["in"] + base), 3),
                            "end": round(float(min(w["e"], k["out"]) - k["in"] + base), 3)})
    return sorted(out, key=lambda w: w["start"]), acc / fps


def assemble(a, takes, fps, everything, lines, decided, keep, sel, sel_out, moved, kinds):
    retimed, kept = retime(takes, keep, fps)
    out = os.path.abspath(a.out)
    rel = lambda p: os.path.relpath(os.path.abspath(p), out).replace("\\", "/")
    where = lambda n: {"source": rel(takes[n].media)} if n else {}
    span = lambda g: {"id": g["id"], "in": round(g["in"], 4), "out": round(g["out"], 4), **where(g["src"])}
    items = []
    for k in keep:
        items.append({"gap": round(k["gap"], 4), "label": k["label"]} if "gap" in k else
                     {"in": round(k["in"], 4), "out": round(k["out"], 4), **where(k["src"]),
                      **{x: k[x] for x in ("label", "quote", "reason", "beat") if k.get(x)}})
    removed = [g for g in everything if g["on"]]
    open_ = [g for g in everything if not g["on"] and any(u["decide"] for u in g["units"]) and g["id"] not in {d["id"] for d in decided}]
    suggested = [g for g in everything if not g["on"] and any(u["kind"] == "retake" for u in g["units"])
                 and g["id"] not in {d["id"] for d in decided}]
    groups = []
    for g in lines:
        words = takes[g["src"]].words
        gone = lambda t: any(r["src"] == g["src"] and r["in"] <= (words[t["from"]]["s"] + words[t["from"]]["e"]) / 2 < r["out"]
                             for r in removed)
        groups.append({"id": g["id"], **where(g["src"]), "takes": [
            {"take": n, "in": round(words[t["from"]]["s"], 3), "out": round(words[t["said"] - 1]["e"], 3),
             "words": " ".join(w["w"] for w in words[t["from"]:t["said"]]), "used": not gone(t)}
            for n, t in enumerate(g["takes"], 1)]})
    total = sum(t.duration for t in takes)
    skip = {"transcript", "media", "out", "append", "selects", "decisions", "edges_moved"}
    options = {k: v for k, v in vars(a).items() if k in OPTIONS and k not in skip}
    edl = {"source": rel(takes[0].media), "fps": fps, "duration": round(takes[0].duration, 3), "keep": items,
           "ordered": sel is not None, "selects": sel_out,
           "remove": [{**span(g), "reason": g["reason"], "text": g["text"]} for g in removed],
           "decide": [{**span(g), "reason": g["reason"], "why": g["units"][0]["decide"]} for g in open_],
           "suggested": [{**span(g), "reason": g["reason"], "text": g["text"]} for g in suggested],
           "restored": [{**d, "text": next((g["text"] for g in everything if g["id"] == d["id"]), "")}
                        for d in decided if d["state"] == "keep"],
           "takes": groups, "left_in": [{**x, **where(t.n)} for t in takes for x in t.left_in],
           "listen": [{**row, **where(t.n)} for t in takes for row in t.listen],
           "stats": {"source_s": round(total, 2), "cut_s": round(kept, 2), "removed_s": round(total - kept, 2),
                     "removals": len(removed), "keeps": len(items),
                     **({"picture": "camera" if kinds[0] else "screen"} if 0 in kinds else {})},
           "made_from": {"transcripts": [{"path": rel(t.transcript), "sha256": cutlist.sha256(t.transcript)} for t in takes],
                         "sources": [{"path": rel(t.media), **cutlist.media_print(t.media)} for t in takes],
                         "append": [f"{rel(m)}={rel(t)}" for m, _, t in (x.partition("=") for x in a.append or [])],
                         "selects": rel(a.selects) if a.selects else None, "options": options,
                         "decisions": {"removals": decided, "takes": a.decisions.get("takes", {})}, "edges": moved}}
    return edl, retimed, {"takes": takes, "removed": removed, "words": sum(len(t.words) for t in takes)}


def mm(x):
    return f"{int(x // 60)}:{x % 60:05.2f}"


def keep_list(edl, info, path):
    """KEEP-LIST.md: decisions first, then the longest removals, then everything, then the transcript with the cuts in it."""
    again = cutlist.replan_command(path)
    st, takes = edl["stats"], info["takes"]
    name = lambda x: f" ({os.path.basename(x['source'])})" if x.get("source") else ""
    lines = [f"# Keep list: {os.path.basename(edl['source'])}", "",
             f"{st['source_s']}s source -> {st['cut_s']}s cut ({st['removed_s']}s removed in {st['removals']} places). "
             f"Change a decision by id and plan again; nothing else moves:", "",
             "```bash", f"{again} --restore r1 --cut r2 --use-take t1:1", "```"]
    if edl["decide"]:
        lines += ["", "## Decide", "", "Left in the cut: something happens here while nobody speaks. `--cut ID` removes it, "
                  "`--restore ID` settles it as kept.", "", "| id | from | to | length | what happens |", "|---|---|---|---|---|"]
        lines += [f"| {x['id']} | {mm(x['in'])}{name(x)} | {mm(x['out'])} | {x['out'] - x['in']:.2f}s | {x['why']} |" for x in edl["decide"]]
    if edl["listen"]:
        lines += ["", "## Listen here", "", "Voice the transcript did not spell out, read again on its own.", "",
                  "| from | to | transcript | voice | second reading |", "|---|---|---|---|---|"]
        for x in edl["listen"]:
            heard = f"\"{x['heard']}\"" if x.get("heard") else "one word, then silence" if "heard" not in x else "no words found"
            lines.append(f"| {mm(x['in'])}{name(x)} | {mm(x['out'])} | {x['word'] or '(nothing)'} | {x['voice']:.2f}s | {heard} |")
    if edl["takes"]:
        lines += ["", "## Takes of the same line", "", "`--use-take ID:N` swaps the take.", "",
                  "| id | take | from | to | in the cut | words |", "|---|---|---|---|---|---|"]
        lines += [f"| {g['id']} | {t['take']} | {mm(t['in'])}{name(g)} | {mm(t['out'])} | {'yes' if t['used'] else 'no'} | {t['words']} |"
                  for g in edl["takes"] for t in g["takes"]]
    if edl["suggested"]:
        lines += ["", "## Suggested, not applied (implicit retakes)", ""]
        lines += [f"- {x['id']} {mm(x['in'])}-{mm(x['out'])}: {x['reason']}: \"{x['text']}\"" for x in edl["suggested"]]
    row = lambda x: (f"| {x['id']} | {mm(x['in'])}{name(x)} | {mm(x['out'])} | {x['out'] - x['in']:.2f}s | {x['reason']} | "
                     f"{x['text'] or '(silence)'} |")
    head = ["", "| id | source in | source out | length | reason | words removed |", "|---|---|---|---|---|---|"]
    longest = sorted((x for x in edl["remove"] if x["out"] - x["in"] > 3), key=lambda x: x["in"] - x["out"])[:10]
    if longest:
        lines += ["", "## Longest removals", *head, *map(row, longest)]
    lines += ["", "## Every removal", *head, *map(row, edl["remove"])]
    if edl["left_in"]:
        lines += ["", "## Fillers in the cut", "", "Each runs straight into a neighbour, so a cut there would clip it.", ""]
        lines += [f"- {mm(x['at'])}{name(x)} '{x['word']}' {x['why']}" for x in edl["left_in"]]
    if edl["selects"]:
        lines += ["", "## Selects, in output order", "", "| # | label | source in | source out | words | reason |", "|---|---|---|---|---|---|"]
        for n, x in enumerate(edl["selects"], 1):
            if "gap" in x:
                lines.append(f"| {n} | {x['label']} | gap | {x['gap']:.2f}s | (black and silence: the slot for an insert) | |"); continue
            said = " ".join(w["w"] for w in takes[x.get("src", 0)].words if x["in"] <= (w["s"] + w["e"]) / 2 <= x["out"])
            warn = "; ".join(v for k, v in x.items() if k.startswith("hard_"))
            why = " / ".join(x[k] for k in ("beat", "reason") if x.get(k))
            lines.append(f"| {n} | {x.get('label', '')} | {mm(x['in'])} | {mm(x['out'])} | "
                         f"{x.get('quote') or said[:140]}{' **HARD CUT: ' + warn + '**' if warn else ''} | {why} |")
    lines += ["", "## Transcript with the removals", ""]
    for t in takes:
        if len(takes) > 1:
            lines += [f"**{os.path.basename(t.media)}**", ""]
        paragraphs, last = [], None
        for w in t.words:
            g = next((g for g in info["removed"] if g["src"] == t.n and g["in"] <= (w["s"] + w["e"]) / 2 < g["out"]), None)
            if last is None or w["s"] - last > 1.0 or sum(len(ws) for _, ws in paragraphs[-1][1]) > 80:
                paragraphs.append((w["s"], []))
            parts = paragraphs[-1][1]
            if not parts or parts[-1][0] is not g:
                parts.append((g, []))
            parts[-1][1].append(w["w"])
            last = w["e"]
        for at, parts in paragraphs:
            lines += [f"**{mm(at)}** " + " ".join(f"~~{' '.join(ws)}~~ [{g['id']}]" if g else " ".join(ws) for g, ws in parts), ""]
    return "\n".join(lines).rstrip() + "\n"


def parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("transcript", nargs="?"); ap.add_argument("--media"); ap.add_argument("--out", type=output_path)
    ap.add_argument("--replan", metavar="EDL", help="plan again from this EDL's options, decisions and paths")
    ap.add_argument("--lock", metavar="EDL", help="accept this cut: check it and write LOCK.json beside it")
    ap.add_argument("--by", help="with --lock: who accepted the cut (a person's name, or agent)")
    ap.add_argument("--restore", help="ids of removals to put back, e.g. r12,r18")
    ap.add_argument("--cut", help="ids to remove: a decision, a suggestion, or something restored before")
    ap.add_argument("--use-take", action="append", metavar="ID:N", help="use take N of a repeated line, e.g. t1:2")
    ap.add_argument("--decisions", metavar="JSON", help="{restore: [ids], cut: [ids], takes: {t1: 2}}, as cut_review.py's page saves it")
    ap.add_argument("--edge", action="append", metavar="SIDE@T=NEW", help="move one edge, as keep_edges.py prints it")
    ap.add_argument("--max-gap", type=float, default=0.7); ap.add_argument("--keep-gap", type=float, default=0.24)
    ap.add_argument("--fillers", default="um,umm,uh,uhh,uhm,erm,ah,hmm,mm,mmm")
    ap.add_argument("--implicit-retakes", choices=["suggest", "apply", "off"], default="suggest")
    ap.add_argument("--pad", type=float, default=0.06, help="kept around each cut word edge without snapping (s)")
    ap.add_argument("--lead", type=float, default=0.2); ap.add_argument("--tail", type=float, default=0.5)
    ap.add_argument("--min-keep", type=float, default=0.25, help="wordless keeps shorter than this go with the removal")
    ap.add_argument("--protect", default="", help="comma list of start-end ranges of the source that are never cut")
    ap.add_argument("--no-snap-silence", action="store_true", help="trust word timestamps as they are")
    ap.add_argument("--edges", choices=["pitch", "level"], default="pitch",
                    help="find speech by pitch (default: breaths and room tone are pauses) or by level (--silence-db)")
    ap.add_argument("--edge-pad", type=float, default=0.12,
                    help="pitch edges: non-speech kept before an onset and after an offset at every cut (s)")
    ap.add_argument("--silence-db", type=float, default=-45.0, help="level edges: envelope level treated as silence (dBFS)")
    ap.add_argument("--sound-db", type=float, default=-30.0, help="0.3 s of non-speech over this in dead air is a decision (dBFS)")
    ap.add_argument("--picture", choices=["auto", "screen", "camera", "off"], default="auto",
                    help="screen: a moving picture keeps its dead air for a decision; auto tells a screen from a camera")
    ap.add_argument("--picture-over", type=float, default=3.0, help="look at the picture in dead air longer than this (s)")
    ap.add_argument("--asr", choices=["auto", "mlx", "faster-whisper", "off"], default="auto")
    ap.add_argument("--asr-model"); ap.add_argument("--language", default="en")
    ap.add_argument("--fps", type=float, help="frame rate of an edit made from audio only (60)")
    ap.add_argument("--append", action="append", metavar="MEDIA=JSON", help="another take, cut the same way and joined on")
    ap.add_argument("--selects", help="JSON list of source ranges in output order (see above)")
    return ap


OPTIONS = {"max_gap", "keep_gap", "fillers", "implicit_retakes", "pad", "lead", "tail", "min_keep", "protect", "no_snap_silence",
           "edges", "edge_pad", "silence_db", "sound_db", "picture", "picture_over", "asr", "asr_model", "language", "fps"}


def read_options(argv):
    """Arguments, with a --replan EDL's stored options, paths and decisions underneath them."""
    ap = parser()
    first = ap.parse_args(argv)
    if first.lock:
        return first
    stored, decisions, edges = {}, {"removals": [], "takes": {}}, {}
    if first.replan:
        path = cutlist.edl_path(first.replan)
        made = cutlist.read_json(path).get("made_from")
        if not made:
            ap.error(f"{path} was not planned by this tool; plan it from its transcript and --media")
        base = os.path.dirname(os.path.abspath(path))
        at = lambda p: cutlist.resolve(p, base)
        stored = {**made["options"], "transcript": at(made["transcripts"][0]["path"]), "media": at(made["sources"][0]["path"]),
                  "out": base, "selects": at(made["selects"]) if made.get("selects") else None}
        old_append = ["=".join(at(p) for p in x.split("=")) for x in made.get("append", [])]
        decisions, edges = made["decisions"], dict(made.get("edges", {}))
    a = ap.parse_args(argv, namespace=argparse.Namespace(**stored))
    if first.replan:
        a.append, a.transcript = first.append or old_append, first.transcript or stored["transcript"]
    if not (a.transcript and a.media and a.out):
        ap.error("give TRANSCRIPT, --media and --out, or --replan EDL")
    new = [(i, "keep") for i in split_ids(a.restore)] + [(i, "cut") for i in split_ids(a.cut)]
    takes, places = dict(decisions["takes"]), {}
    if first.decisions:
        page = cutlist.read_json(first.decisions)
        new += [(i, "keep") for i in page.get("restore", [])] + [(i, "cut") for i in page.get("cut", [])]
        places = page.get("places", {})
        takes.update({k: int(v) for k, v in page.get("takes", {}).items()})
    for t in a.use_take or []:
        for one in split_ids(t):
            tid, _, n = one.partition(":")
            if not n.isdigit():
                ap.error(f"--use-take {one}: write it as t1:2")
            takes[tid] = int(n)
    fresh = {i for i, _ in new}
    a.decisions = {"takes": takes, "removals": [d for d in decisions["removals"] if d["id"] not in fresh]
                   + [{"id": i, "state": s, **places.get(i, {})} for i, s in new]}
    for e in a.edge or []:
        for one in split_ids(e):
            key, _, to = one.partition("=")
            edges[key] = float(to)
    a.edges_moved = edges
    return a


def lock(path, by):
    """Accept a cut: its plan is current, its render is of this plan, and its edges are clean."""
    path = cutlist.edl_path(path)
    if not by:
        raise SystemExit("cut_plan: --lock needs --by NAME (who accepted the cut)")
    d = cutlist.load(path)
    old = cutlist.stale(path, d)
    if old:
        raise SystemExit("cut_plan: this plan is out of date: " + "; ".join(old) + f"\nPlan again: {cutlist.replan_command(path)}")
    folder = os.path.dirname(os.path.abspath(path))
    render = cutlist.tool_command("cut_render.py", path.replace("\\", "/"))
    reports = [os.path.join(folder, f) for f in os.listdir(folder) if f.endswith(".render.json")]
    done = next((r for r in (cutlist.read_json(p) for p in reports)
                 if r.get("edl_sha256") == cutlist.sha256(path) and os.path.exists(cutlist.resolve(r["out"], folder))), None)
    if done is None:
        raise SystemExit(f"cut_plan: no render of this plan in {folder}. Render it, then lock it: {render}")
    if not done.get("ok"):
        raise SystemExit(f"cut_plan: the render of this plan has findings ({', '.join(done.get('findings', []))}). {done.get('fix') or render}")
    got = cutlist.write_lock(path, by, cutlist.resolve(done["out"], folder))
    print(f"locked {path} for {by} ({got['edl_sha256'][:12]}); beats, captions and graphics build on this cut")


def main(argv=None):
    a = read_options(sys.argv[1:] if argv is None else argv)
    if a.lock:
        return lock(a.lock, a.by)
    base = os.path.dirname(os.path.abspath(a.selects)) if a.selects else os.getcwd()
    edl, words, info = build(a, base)
    os.makedirs(a.out, exist_ok=True)
    path = os.path.join(a.out, "edl.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(edl, f, indent=1)
    with open(os.path.join(a.out, "words.cut.json"), "w", encoding="utf-8") as f:
        json.dump([dict(id=f"w{i}", **w) for i, w in enumerate(words)], f)
    with open(os.path.join(a.out, "KEEP-LIST.md"), "w", encoding="utf-8") as f:
        f.write(keep_list(edl, info, path))
    for x in edl["selects"]:
        for k, v in x.items():
            if k.startswith("hard_"):
                print(f"warning: select '{x.get('label', '')}': {v} (a hard cut; choose a different word or let the join check judge)")
    for x in edl["listen"]:
        print(f"listen: {mm(x['in'])}-{mm(x['out'])} '{x['word']}'" + (f" -> \"{x['heard']}\"" if x.get("heard") else ""))
    for x in edl["left_in"]:
        print(f"kept: '{x['word']}' at {mm(x['at'])} {x['why']}")
    for x in edl["decide"]:
        print(f"decide {x['id']}: {mm(x['in'])}-{mm(x['out'])} {x['why']}")
    st = edl["stats"]
    print(f"{st['source_s']:.2f}s -> {st['cut_s']:.2f}s; {st['removals']} removals, {st['keeps']} keeps"
          + (f" from {len(edl['selects'])} ordered selects" if edl["selects"] else "") + f", {len(edl['decide'])} to decide, "
          f"{len(edl['suggested'])} suggestions, {len(edl['takes'])} repeated lines; {len(words)}/{info['words']} words kept")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
