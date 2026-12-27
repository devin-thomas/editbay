#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scipy", "soundfile", "soxr", "uppercut-ffmpeg-loudness>=1.1.0"]
# ///
"""Mix voice, music beds and timed SFX; duck the music under speech; master to a loudness target; measure the result.

Usage:
  mix.py --out sound/mix.wav --duration 45.0 [--voice narration/narration.wav] [--voice-offset 0.0]
         [--music sound/bed.wav --music-gain -6 [--music-start 12.0] | --music-map sound/beds.json] [--song]
         [--duck 14] [--sfx cues.json] [--sentences narration/narration.json] [--min-separation 12]
         [--target -16 --tp -1.5]
  mix.py --out sound/previews --duration 45.0 --audition a.mp3 b.mp3 c.mp3 [same voice options]
         one short mix per candidate track (--preview-seconds 15), to pick the music by ear over the voice.

cues.json: [{"t": 1.20, "file": "sound/sfx/whoosh.wav", "gain_db": -8}, ...] (or beats.resolved.json: cues with an
"sfx" name, at their start minus 50 ms, from --sfx-dir). Per cue:
  "align": "peak" (default: the loudest moment lands on t) | "onset" (the first audible sample) | "start" (sample 0)
  "len":  seconds of the file that play           "solo": true      the bed drops out around this effect
  "duck_db": N  the bed dips N dB around it       "sting": true     a musical sting: it goes in a gap between beds
  "id":   a name for the report
A solo or duck_db cue ducks the bed from 0.3 s before the sound until 0.2 s after it, with a 0.8 s release.

beds.json (--music-map): one music source at any moment.
  {"beds": [{"file": "a.wav", "from": 0, "to": 20, "start": 12.0, "gain_db": -6, "fade_in": 0.02, "fade_out": 0.6,
             "splice": false, "song": false, "points": [[8.0, 0], [9.0, 8]]}, ...]}
  from/to are edit seconds; "start" is where the file is entered ("start_bar": 9 with "grid": map.json enters on that
  downbeat). Beds that do not splice fade to silence before the next one. "splice": true joins the previous bed on the
  spot (a bar-line join of one track). "points" is gain automation: [edit time, dB added], straight lines between.
Overlapping beds, a bed that runs out, and a sting over a playing bed exit 1 with the numbers and the change to make.

A supplied song (--song, or "song": true): nothing sounds before its first note, it is mastered by gain alone, and
nothing is added to it.

Measured after mixing, in LU (K-weighted), written to OUT.loudness.json; exit 1 on a failure, with the fix:
  bed_under_voice  per sentence (from --sentences, else the voice's own pauses), over the sentence and over its first
                   second: voice minus music. Floor --min-separation 12 (mixes that passed review sat 12-20 dB under).
  cues             per effect, at its loudest 100 ms: at least --sfx-floor 20 LU within what else plays there, and at
                   most --sfx-ceiling 3 LU over the voice's speech level. More than 8 effects in 10 s warns.
Ducking: the music is pulled down by --duck dB wherever the voice is speaking (20 ms RMS detector, 60 ms attack
starting 250 ms ahead of the voice, 350 ms release). Writes the mix (48 kHz stereo 24-bit), OUT.stems/{voice,music,sfx}.wav (post-duck, pre-master) and
OUT.loudness.json. Measure the DELIVERED file again after encoding (loudness.py).
"""
import argparse, json, math, os, subprocess, sys, tempfile

import numpy as np
import soundfile as sf
import soxr
from scipy.signal import lfilter

from output_path import output_path

SR = 48000
HERE = os.path.dirname(os.path.abspath(__file__))
SILENT = -70.0          # LUFS: below this nothing is playing
SOLO_DB = 60.0
DENSE = 8               # effects inside 10 s before the mix warns


def load(path):
    y, sr = sf.read(path, always_2d=True) if path.lower().endswith((".wav", ".flac", ".ogg", ".aiff")) else decode(path)
    if sr != SR:
        y = soxr.resample(y, sr, SR)
    if y.shape[1] == 1:
        y = np.repeat(y, 2, axis=1)
    return y[:, :2]


def decode(path):
    from ffpin import FFMPEG
    raw = subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-i", path, "-vn", "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, 2).astype(np.float64), SR


def place(buf, y, at, gain_db=0.0):
    i = int(round(at * SR))
    if i >= len(buf) or i + len(y) <= 0:
        return
    if i < 0:
        y, i = y[-i:], 0
    m = min(len(y), len(buf) - i)
    buf[i:i + m] += y[:m] * 10 ** (gain_db / 20)


def duck_curve(voice, depth_db, thr_db=-38, attack=0.06, release=0.35, ahead=0.25):
    """The bed's gain under the voice. The mix is offline, so the dip starts `ahead` seconds before the voice does:
    an attack that waits for the first syllable leaves the bed loud on it, whatever the depth."""
    mono = np.abs(voice).mean(axis=1)
    hop = int(0.02 * SR)
    frames = mono[: len(mono) // hop * hop].reshape(-1, hop)
    rms = 20 * np.log10(np.sqrt((frames ** 2).mean(axis=1)) + 1e-9)
    target = np.where(rms > thr_db, -depth_db, 0.0)
    for k in range(1, int(round(ahead / 0.02)) + 1):
        target[:-k] = np.minimum(target[:-k], np.where(rms[k:] > thr_db, -depth_db, 0.0))
    g, out = 0.0, np.zeros_like(target)
    a_c, r_c = np.exp(-0.02 / attack), np.exp(-0.02 / release)
    for k, tv in enumerate(target):
        coef = a_c if tv < g else r_c
        g = coef * g + (1 - coef) * tv
        out[k] = g
    curve = np.repeat(10 ** (out / 20), hop)
    return np.concatenate([curve, np.full(len(mono) - len(curve), curve[-1] if len(curve) else 1.0)])


def k_weight(y):
    """ITU-R BS.1770 K-weighting at 48 kHz."""
    y = lfilter([1.53512485958697, -2.69169618940638, 1.19839281085285], [1.0, -1.69065929318241, 0.73248077421585], y, axis=0)
    return lfilter([1.0, -2.0, 1.0], [1.0, -1.99004745483398, 0.99007225036621], y, axis=0)


def lufs(power):
    return -0.691 + 10 * math.log10(float(power) + 1e-12)


def frame_power(k, hop):
    """Summed-channel mean square of each hop of a K-weighted signal."""
    n = len(k) // hop
    return (k[:n * hop] ** 2).reshape(n, hop, -1).mean(axis=1).sum(axis=1)


def audible(y, floor_db=-45.0):
    """(first, last) sample above floor_db under the signal's own peak, or None."""
    a = np.abs(y).max(axis=1)
    idx = np.flatnonzero(a > max(a.max(initial=0.0) * 10 ** (floor_db / 20), 1e-5))
    return (int(idx[0]), int(idx[-1])) if len(idx) else None


def peak_sample(y):
    """Centre of the loudest 20 ms."""
    w = min(int(0.02 * SR), len(y))
    c = np.concatenate([[0.0], np.cumsum((y ** 2).sum(axis=1))])
    return int(np.argmax(c[w:] - c[:-w])) + w // 2


# ---------------------------------------------------------------- beds
def bed_start(bed, path):
    if "start_bar" not in bed:
        return float(bed.get("start", 0.0))
    g = json.load(open(os.path.join(path, bed["grid"]), encoding="utf-8"))
    downs = g.get("downbeats") if isinstance(g.get("downbeats"), list) else g.get("bars")
    if not downs or not 1 <= bed["start_bar"] <= len(downs):
        sys.exit(f"bed {bed['file']}: start_bar {bed['start_bar']} is outside the grid's {len(downs or [])} bars")
    return float(downs[bed["start_bar"] - 1]) - float(g.get("offset", 0.0))


def load_plan(path, duration, fade_out, gain):
    base = os.path.dirname(os.path.abspath(path))
    beds = json.load(open(path, encoding="utf-8"))
    beds = beds["beds"] if isinstance(beds, dict) else beds
    beds = sorted(beds, key=lambda b: b["from"])
    for i, b in enumerate(beds):
        b["to"] = float(b.get("to", duration))
        b["from"] = float(b["from"])
        b.setdefault("gain_db", gain)
        b.setdefault("fade_in", 0.0 if b.get("song") else 0.02)
        b.setdefault("fade_out", fade_out)
        b["start"] = bed_start(b, base)
        if not os.path.isabs(b["file"]) and not os.path.exists(b["file"]):
            b["file"] = os.path.join(base, b["file"])
        if not 0 <= b["from"] < b["to"]:
            sys.exit(f"bed {i + 1} ({b['file']}): from {b['from']:g} to {b['to']:g} is not a span")
    for i, (p, q) in enumerate(zip(beds, beds[1:])):
        over = p["to"] - q["from"]
        if over > 1e-6:
            sys.exit(f"beds {i + 1} and {i + 2} overlap {over:.2f} s: music never overlaps music. "
                     f"Fix: set bed {i + 1} \"to\": {q['from']:g}, or bed {i + 2} \"from\": {p['to']:g}.")
        if q.get("splice"):
            if q["from"] - p["to"] > 0.02:
                sys.exit(f"bed {i + 2} is a splice but starts {q['from'] - p['to']:.2f} s after bed {i + 1} ends. "
                         f"Fix: set bed {i + 2} \"from\": {p['to']:g}.")
            p["fade_out"] = q["fade_in"] = 0.01
    return beds


def lay_beds(music, beds):
    """Place each bed; returns the edit-time sample of the supplied song's first note (None without a song)."""
    first_note = None
    for i, b in enumerate(beds):
        y = load(b["file"])
        i0, n = int(round(b["start"] * SR)), int(round((b["to"] - b["from"]) * SR))
        at = int(round(b["from"] * SR))
        n = min(n, len(music) - at)
        if n <= 0:
            continue
        seg = y[i0:i0 + n].copy()
        if len(seg) < n - SR // 100:
            sys.exit(f"bed {i + 1} ({b['file']}) runs out at {b['from'] + len(seg) / SR:.2f} s, before \"to\": {b['to']:g}. "
                     f"Fix: set \"to\": {b['from'] + len(seg) / SR:.2f}, or splice another bed there.")
        if b.get("song") and first_note is None:
            span = audible(seg)
            first_note = None if span is None else at + span[0]
        fi, fo = min(int(b["fade_in"] * SR), len(seg)), min(int(b["fade_out"] * SR), len(seg))
        if fi:
            seg[:fi] *= np.linspace(0, 1, fi)[:, None]
        if fo:
            seg[-fo:] *= np.linspace(1, 0, fo)[:, None]
        if b.get("points"):
            pts = sorted(b["points"])
            t = b["from"] + np.arange(len(seg)) / SR
            seg *= 10 ** (np.interp(t, [p[0] for p in pts], [p[1] for p in pts]) / 20)[:, None]
        music[at:at + len(seg)] += seg * 10 ** (b["gain_db"] / 20)
    return first_note


# ---------------------------------------------------------------- cues
def load_cues(path, sfx_dir, default_gain):
    cues = json.load(open(path, encoding="utf-8"))
    if isinstance(cues, dict):  # beats.resolved.json
        cues = [{"id": c.get("id"), "t": c["start"] + c.get("sfx_offset", -0.05),
                 "file": os.path.join(sfx_dir or os.path.join(os.path.dirname(path), "sfx"), c["sfx"] + ".wav"),
                 "gain_db": c.get("sfx_gain", default_gain),
                 **{k[4:]: c[k] for k in ("sfx_align", "sfx_solo", "sfx_len", "sfx_sting", "sfx_duck_db") if k in c}}
                for c in cues["cues"] if c.get("sfx")]
    return cues


def place_cue(n, cue, default_gain):
    """The cue alone on an empty timeline: (buffer, sample of its loudest moment before any clipping by the edit)."""
    y = load(cue["file"])
    if cue.get("len"):
        keep = int(cue["len"] * SR)
        y = y[:keep].copy()
        ramp = min(int(0.005 * SR), len(y))
        y[len(y) - ramp:] *= np.linspace(1, 0, ramp)[:, None]
    align = cue.get("align", "peak")
    if align not in ("peak", "onset", "start"):
        sys.exit(f"cue {cue.get('id') or cue['file']}: align \"{align}\" is not peak, onset or start")
    span = audible(y)
    lead = 0 if align == "start" or span is None else (peak_sample(y) if align == "peak" else span[0])
    buf = np.zeros((n, 2))
    start = cue["t"] - lead / SR
    place(buf, y, start, cue.get("gain_db", default_gain))
    return buf, int(round(start * SR)) + (peak_sample(y) if span else 0)


def dip_curve(n, spans, lead=0.3, tail=0.2, release=0.8):
    """Gain curve for the bed: down by depth dB over each span, from lead s before to tail s after, then released."""
    curve = np.zeros(n)
    t = np.arange(n) / SR
    for a, b, depth in spans:
        ramp_in = np.clip((t - (a - lead)) / (lead * 0.5), 0, 1)
        ramp_out = np.clip(1 - (t - (b + tail)) / release, 0, 1)
        curve = np.maximum(curve, depth * np.minimum(ramp_in, ramp_out))
    return 10 ** (-curve / 20)


# ---------------------------------------------------------------- measurements
def sentences_from_file(path, offset):
    d = json.load(open(path, encoding="utf-8"))
    if isinstance(d, dict):
        d = d.get("words") or d.get("segments") or d.get("sentences") or []
    one_each = all(" " not in str(w.get("text") or "").strip() for w in d)   # a word array: {"text", "start", "end"} per word
    word = lambda w: str(w.get("word") or w.get("w") or (w.get("text") if one_each else "") or "")
    if d and word(d[0]):
        out, cur = [], None
        for w in d:
            a, b = float(w.get("start", w.get("s"))), float(w.get("end", w.get("e")))
            if cur and a - cur[1] <= 0.5 and not cur[2]:
                cur[1] = b
            else:
                cur = [a, b, False]
                out.append(cur)
            cur[2] = word(w).rstrip("\"')").endswith((".", "?", "!"))
        d = [{"start": a, "end": b} for a, b, _ in out]
    return [(float(s["start"]) + offset, float(s["end"]) + offset) for s in d]


def separation(voice_k, music_k, spans):
    """Per sentence, voice minus music in LU over the frames where the voice speaks."""
    hop = int(0.02 * SR)
    v, m = frame_power(voice_k, hop), frame_power(music_k, hop)
    level = lufs(np.percentile(v[v > 0], 95)) if (v > 0).any() else SILENT
    on = np.array([lufs(p) > max(level - 20, SILENT) for p in v])
    if spans is None:   # the voice's own pauses: 0.35 s of quiet ends a sentence
        idx, spans = np.flatnonzero(on), []
        for i in idx:
            if spans and i * 0.02 - spans[-1][1] < 0.35:
                spans[-1][1] = (i + 1) * 0.02
            else:
                spans.append([i * 0.02, (i + 1) * 0.02])
        spans = [s for s in spans if s[1] - s[0] >= 0.3]
    out = []
    for a, b in spans:
        def under(end):
            sel = np.flatnonzero(on[int(a / 0.02):int(math.ceil(end / 0.02))]) + int(a / 0.02)
            if not len(sel) or lufs(m[sel].mean()) <= SILENT:
                return None
            return round(lufs(v[sel].mean()) - lufs(m[sel].mean()), 1)
        out.append({"start": round(a, 2), "end": round(b, 2), "db": under(b), "first_second_db": under(min(b, a + 1.0))})
    return out


def cue_levels(n, placed, voice_k, music_k, sfx_floor, sfx_ceiling):
    hop, win = int(0.02 * SR), int(0.1 * SR)
    v = frame_power(voice_k, hop)
    speech = None
    if (v > 0).any() and lufs(np.percentile(v, 95)) > SILENT:
        loud = lufs(np.percentile(v[v > 0], 95))
        speech = lufs(v[[lufs(p) > loud - 20 for p in v]].mean())
    bed = voice_k + music_k
    out, fails = [], []
    for c, buf, peak in placed:
        name = c.get("id") or os.path.splitext(os.path.basename(c["file"]))[0]
        gain = c.get("gain_db", 0.0)
        label = f"cue {name} at {c['t']:.2f} s"
        rec = {"id": name, "t": round(c["t"], 3), "gain_db": gain}
        out.append(rec)
        if not np.abs(buf).max() > 1e-4 or not 0 <= peak < n:
            rec["ok"] = False
            fails.append(f"{label}: its loudest moment is at {peak / SR:.2f} s, outside what plays, so it is not heard. "
                         f"Fix: \"align\": \"peak\", and a \"len\" and \"t\" that keep that moment in the edit.")
            continue
        k = k_weight(buf)
        c2 = np.concatenate([[0.0], np.cumsum((k ** 2).sum(axis=1))])
        w = c2[win:] - c2[:-win]
        i = int(np.argmax(w))
        level = lufs(w[i] / win)
        other = lufs((bed[i:i + win] ** 2).mean(axis=0).sum())
        rec.update(lufs=round(level, 1), against_mix_db=round(level - other, 1) if other > SILENT else None,
                   against_voice_db=None if speech is None else round(level - speech, 1), ok=True)
        low = max(other - sfx_floor, -50.0)
        high = None if speech is None else speech + sfx_ceiling
        if level < low:
            rec["ok"] = False
            fails.append(f"{label}: {level:.1f} LUFS, {other - level:.1f} LU under what plays with it: masked. "
                         f"Fix: \"gain_db\": {gain + math.ceil(low - level)}, or \"solo\": true.")
        elif high is not None and level > high:
            rec["ok"] = False
            fails.append(f"{label}: {level:.1f} LUFS, {level - speech:.1f} LU over the voice. "
                         f"Fix: \"gain_db\": {gain - math.ceil(level - high)}.")
    return out, fails


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=output_path, required=True); ap.add_argument("--duration", type=float, required=True)
    ap.add_argument("--voice"); ap.add_argument("--voice-offset", type=float, default=0.0); ap.add_argument("--voice-gain", type=float, default=0.0)
    bed = ap.add_mutually_exclusive_group()
    bed.add_argument("--music"); bed.add_argument("--music-map"); bed.add_argument("--audition", nargs="+")
    ap.add_argument("--music-offset", type=float, default=0.0, help="edit time where the music begins")
    ap.add_argument("--music-start", type=float, default=0.0, help="seconds into the track to enter at")
    ap.add_argument("--music-gain", type=float, default=-6.0)
    ap.add_argument("--song", action="store_true", help="--music is a supplied song: nothing before its first note")
    ap.add_argument("--duck", type=float, default=14.0, help="dB of music reduction under speech")
    ap.add_argument("--fade-out", type=float, default=0.6, help="music fade at the end (s)")
    ap.add_argument("--sfx"); ap.add_argument("--sfx-dir"); ap.add_argument("--sfx-gain", type=float, default=-8.0)
    ap.add_argument("--sentences", help="word or segment times of the voice (JSON)")
    ap.add_argument("--min-separation", type=float, default=12.0)
    ap.add_argument("--sfx-floor", type=float, default=20.0); ap.add_argument("--sfx-ceiling", type=float, default=3.0)
    ap.add_argument("--preview-seconds", type=float, default=15.0)
    ap.add_argument("--target", type=float, default=-16.0); ap.add_argument("--tp", type=float, default=-1.5)
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if a.audition:
        return audition(a)
    n = int(a.duration * SR)
    voice, music, sfx = (np.zeros((n, 2)) for _ in range(3))
    if a.voice:
        place(voice, load(a.voice), a.voice_offset, a.voice_gain)

    beds = []
    if a.music_map:
        beds = load_plan(a.music_map, a.duration, a.fade_out, a.music_gain)
    elif a.music:
        length = len(load(a.music)) / SR - a.music_start
        beds = [{"file": a.music, "from": a.music_offset, "to": min(a.duration, a.music_offset + length),
                 "start": a.music_start, "gain_db": a.music_gain, "fade_in": 0.0,
                 "fade_out": a.fade_out if a.music_offset + length >= a.duration else 0.0, "song": a.song}]
    first_note = lay_beds(music, beds)
    song = any(b.get("song") for b in beds)

    placed = []
    if a.sfx:
        for c in load_cues(a.sfx, a.sfx_dir, a.sfx_gain):
            c.setdefault("gain_db", a.sfx_gain)
            placed.append((c, *place_cue(n, c, a.sfx_gain)))
    for c, buf, _ in placed:
        span = audible(buf, -40)
        if c.get("sting") and span:
            for i, b in enumerate(beds):
                if span[0] / SR < b["to"] and span[1] / SR > b["from"]:
                    sys.exit(f"sting {c.get('id') or c['file']} at {c['t']:.2f} s plays over bed {i + 1} "
                             f"({b['from']:g}-{b['to']:g} s): no sting while a bed plays. Fix: end that bed at "
                             f"{span[0] / SR:.2f} and start the next at {span[1] / SR:.2f}, or drop the sting's cue.")
        sfx += buf

    if first_note is not None:
        early = [("the voice", voice)] + [(f"cue {c.get('id') or os.path.basename(c['file'])}", buf) for c, buf, _ in placed]
        for name, buf in early:
            span = audible(buf)
            if span and span[0] < first_note - int(0.01 * SR):
                sys.exit(f"{name} sounds at {span[0] / SR:.2f} s, before the song's first note at {first_note / SR:.2f} s: "
                         f"nothing sounds before it. Fix: move it {(first_note - span[0]) / SR:.2f} s later, or remove it.")

    if beds:
        if a.voice and a.duck > 0:
            music *= duck_curve(voice, a.duck)[:, None]
        dips = []
        for c, buf, _ in placed:
            depth = SOLO_DB if c.get("solo") else float(c.get("duck_db", 0))
            span = audible(buf, -40)
            if depth and span:
                dips.append((span[0] / SR, span[1] / SR, depth))
        if dips:
            music *= dip_curve(n, dips)[:, None]

    os.makedirs(a.out + ".stems", exist_ok=True)
    for name, y in (("voice", voice), ("music", music), ("sfx", sfx)):
        sf.write(os.path.join(a.out + ".stems", f"{name}.wav"), y, SR, subtype="PCM_24")
    voice_k, music_k = k_weight(voice), k_weight(music)

    report, fails = {}, []
    if a.voice and beds:
        spans = sentences_from_file(a.sentences, a.voice_offset) if a.sentences else None
        rows = separation(voice_k, music_k, spans)
        vals = [(min(x for x in (r["db"], r["first_second_db"]) if x is not None), r) for r in rows
                if r["db"] is not None or r["first_second_db"] is not None]
        low = min((v for v, _ in vals), default=None)
        report["bed_under_voice"] = {"min_db": low, "floor_db": a.min_separation, "sentences": rows}
        if low is not None:
            print(f"bed under voice: {low:g} LU at the closest of {len(rows)} sentences (floor {a.min_separation:g})")
        for v, r in vals:
            if v < a.min_separation:
                fails.append(f"sentence {r['start']:.2f}-{r['end']:.2f} s: bed {v:g} LU under the voice, floor "
                             f"{a.min_separation:g}. Fix: --duck {a.duck + math.ceil(a.min_separation - v + 0.5):g}")
    if placed:
        report["cues"], bad = cue_levels(n, placed, voice_k, music_k, a.sfx_floor, a.sfx_ceiling)
        fails += bad
        print(f"cues: {len(placed) - len(bad)}/{len(placed)} audible and under the voice")
        times = sorted(c["t"] for c, _, _ in placed)
        report["busiest_10s"] = busiest = max(sum(t <= u < t + 10 for u in times) for t in times)
        if busiest > DENSE:
            print(f"warning: {busiest} effects inside 10 s; a sound on every element is noise (one per idea)")

    with tempfile.TemporaryDirectory() as tmp:
        pre = os.path.join(tmp, "pre.wav")
        sf.write(pre, voice + music + sfx, SR, subtype="FLOAT")
        cmd = [sys.executable, os.path.join(HERE, "loudness.py"), pre, "--normalize", a.out, "--target", str(a.target),
               "--tp", str(a.tp), "--json", a.out + ".loudness.json"]
        if song and not a.voice:
            cmd.append("--linear-only")
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    print(r.stdout.strip() or r.stderr.strip())
    if not os.path.exists(a.out + ".loudness.json"):
        sys.exit(1)
    loud = json.load(open(a.out + ".loudness.json", encoding="utf-8"))
    if r.returncode:
        got = loud[0]["integrated_lufs"]
        fails.append(f"master at {got} LUFS, target {a.target:g}: " +
                     (f"the song's peaks stop one gain there. Fix: --target {got}" if song and not a.voice else
                      "too little programme to reach it. Fix: check the sources play, or pass --target " + str(got)))
    loud[0].update(report)
    json.dump(loud, open(a.out + ".loudness.json", "w", encoding="utf-8"), indent=1)
    # Integer PCM for delivery, same duration as asked (loudnorm can add a few samples).
    y, _ = sf.read(a.out, always_2d=True)
    y = y[:n] if len(y) >= n else np.vstack([y, np.zeros((n - len(y), y.shape[1]))])
    sf.write(a.out, y, SR, subtype="PCM_24")
    print(f"mixed {a.duration}s: voice={'yes' if a.voice else 'no'} beds={len(beds)} "
          f"(duck {a.duck} dB) sfx={len(placed)} -> {a.out}")
    for f in fails:
        print("FAIL " + f)
    sys.exit(1 if fails else 0)


def audition(a):
    os.makedirs(a.out, exist_ok=True)
    args, skip = [], False
    for x in sys.argv[1:]:
        if x.startswith("--"):
            skip = x.split("=")[0] in ("--audition", "--out", "--duration")
        if not skip:
            args.append(x)
    for track in a.audition:
        out = os.path.join(a.out, os.path.splitext(os.path.basename(track))[0] + ".wav")
        r = subprocess.run([sys.executable, os.path.abspath(__file__), *args, "--music", track, "--out", out,
                            "--duration", str(min(a.duration, a.preview_seconds))],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        lines = [x for x in r.stdout.splitlines() if x.startswith(("bed under voice", "FAIL"))]
        if not os.path.exists(out):
            sys.exit(f"{track}: {r.stderr.strip() or r.stdout.strip()}")
        print(f"preview {out}" + "".join("\n  " + x for x in lines))


if __name__ == "__main__":
    main()
