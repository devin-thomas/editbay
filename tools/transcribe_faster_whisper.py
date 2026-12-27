#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10,<3.13"
# dependencies = ["faster-whisper", "av", "numpy"]
# ///
"""Transcribe audio with faster-whisper; write JSON (segments + word timestamps), SRT and TXT.

Usage: transcribe_faster_whisper.py AUDIO [AUDIO ...] --out STEM [--model large-v3] [--prompt-file vocab.txt] [--batched]
                                    [--verbatim] [--device auto|cuda|cpu]
       transcribe_faster_whisper.py AUDIO --range 751-839[,A-B...] --into transcript.json
Several files, or a pattern such as "takes/*.wav", are written into the folder --out names, one stem per file (the takes
of a voice-led piece). --range transcribes only those seconds, without the context that made them go wrong, and splices
the words into an existing transcript: the fix for a repeated phrase or a dropped sentence.
Runs on CUDA when torch sees a GPU, else on the CPU (int8; use --model small.en there for speed). A quiet recording is
raised to a normal speech level for the model only (up to 20 dB); the file is not touched.

Hallucination guards (on by default for the sequential decoder):
  --condition-previous off   reduces repetition loops
  --hallucination-silence 2  re-decodes segments whose words sit in >2 s of silence (needs word timestamps)
  VAD min silence 500 ms     so pauses inside speech are cut out before decoding
These do not stop every invention: large-v3 still adds "Wait," after long pauses in TTS audio (turbo did not, but
turbo drops fillers). Run both models and let reconcile.py vote; never trust one pass.
Use --prompt-file only for names and jargon (a comma list); it biases spelling, it is not an instruction.
--verbatim asks for every um, uh and false start (Whisper tidies them away): the pass a cut is planned from.
The result is checked for phrases repeated in a row and a run of words with no length: exit 3 when it has any, with the ranges.
"""
import argparse, glob, json, os, sys, time

try:  # ctranslate2 needs cuBLAS/cuDNN; torch's wheel ships them, so load torch first and expose its DLL dir.
    import torch
    os.environ["PATH"] = os.path.join(os.path.dirname(torch.__file__), "lib") + os.pathsep + os.environ["PATH"]
except ImportError:
    torch = None
import numpy as np

from reconcile import faults, load_whisper, redo_command

VERBATIM = "Um, uh, so, uh, I, I mean, like, erm, you know, hmm, the, the."


def ts(t, sep=","):
    h, rem = divmod(t, 3600); m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d}{sep}{int(round((s % 1) * 1000)) % 1000:03d}"


def unthrottle():
    """Windows treats a process started over ssh as background work and runs it at low clocks (EcoQoS). Measured on a
    12-core workstation: x264 at Normal priority 12 fps, at AboveNormal 53 fps. Raises this interpreter, which is the
    real one even when a venv launcher started it (the launcher's child does not inherit AboveNormal)."""
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p            # a 64-bit pseudo-handle; untyped ctypes truncates it
        k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k.SetPriorityClass(k.GetCurrentProcess(), 0x8000)        # ABOVE_NORMAL_PRIORITY_CLASS


def decode(path):
    """Mono 16 kHz samples, sample 0 at the file's own zero. PyAV directly: faster-whisper's own reader passes an option
    that newer PyAV releases dropped, and the GPU host may have no ffmpeg."""
    import av
    parts, first = [], None
    with av.open(path) as box:
        if not box.streams.audio:
            raise SystemExit(f"transcribe: {path} has no sound")
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for frame in box.decode(box.streams.audio[0]):
            if first is None:
                first = max((frame.time or 0) - (box.start_time or 0) / 1e6, 0)
            parts += [f.to_ndarray()[0] for f in resampler.resample(frame)]
        parts += [f.to_ndarray()[0] for f in resampler.resample(None)]
    return np.concatenate([np.zeros(round((first or 0) * 16000), np.int16), *parts]).astype(np.float32) / 32768


def raise_quiet(x, target=-20.0, most=20.0):
    """(samples, gain in dB): bring quiet speech (its loud 50 ms blocks) up to `target` dBFS, never down."""
    n = len(x) // 800
    if not n:
        return x, 0.0
    rms = np.sqrt((x[:n * 800].reshape(n, 800) ** 2).mean(axis=1))
    level = 20 * np.log10(np.percentile(rms, 95) + 1e-9)
    gain = float(min(max(target - level, 0.0), most)) if level > -75 else 0.0
    return (np.clip(x * 10 ** (gain / 20), -1, 1).astype(np.float32), gain) if gain > 1 else (x, 0.0)


def splice(transcript, start, end, segments):
    """Replace the words of [start, end) in a transcript with those of `segments` (same clock)."""
    inside = lambda w: start <= (w[0] + w[1]) / 2 < end
    kept = []
    for s in transcript["segments"]:
        ws = s.get("words") or []
        left = [w for w in ws if not inside(w)]
        if len(left) == len(ws):
            kept.append(s)
        elif left:
            before, after = [w for w in left if w[1] <= end and w[0] < start], [w for w in left if w[0] >= start]
            for part in (before, after):
                if part:
                    kept.append({**s, "start": part[0][0], "end": part[-1][1], "text": "".join(w[2] for w in part).strip(), "words": part})
    for s in segments:
        ws = [w for w in s["words"] if inside(w)]
        if ws:
            kept.append({**s, "start": ws[0][0], "end": ws[-1][1], "text": "".join(w[2] for w in ws).strip(), "words": ws})
    transcript["segments"] = sorted(kept, key=lambda s: s["start"])
    transcript.setdefault("redone", []).append([round(start, 2), round(end, 2)])
    return transcript


def write(stem, meta):
    with open(stem + ".json", "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    with open(stem + ".srt", "w", encoding="utf-8") as f:
        for i, s in enumerate(meta["segments"], 1):
            f.write(f"{i}\n{ts(s['start'])} --> {ts(s['end'])}\n{s['text']}\n\n")
    with open(stem + ".txt", "w", encoding="utf-8") as f:
        for s in meta["segments"]:
            m, sec = divmod(int(s["start"]), 60)
            f.write(f"[{m:02d}:{sec:02d}] {s['text']}\n")


def report(stem, audio):
    """Print what is wrong with a written transcript and the command that redoes it. True when something is."""
    found = faults(load_whisper(stem + ".json")[0])
    for s, e, what in found:
        print(f"FAULT {s:.2f}-{e:.2f}: {what}")
    if found:
        print("fix:", redo_command(audio, stem + ".json", found))
    return bool(found)


def main():
    unthrottle()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audio", nargs="+"); ap.add_argument("--model", default="large-v3")
    ap.add_argument("--prompt-file"); ap.add_argument("--batched", action="store_true")
    ap.add_argument("--verbatim", action="store_true", help="keep ums, uhs and false starts")
    ap.add_argument("--hotwords", help="comma list of terms to favour (faster-whisper hotwords)")
    ap.add_argument("--condition-previous", action="store_true", help="condition on previous text (off by default)")
    ap.add_argument("--hallucination-silence", type=float, default=2.0)
    ap.add_argument("--vad-min-silence-ms", type=int, default=500)
    ap.add_argument("--device", default="auto"); ap.add_argument("--compute", help="default: float16 on cuda, int8 on cpu")
    ap.add_argument("--language", default="en")
    ap.add_argument("--range", dest="ranges", help="only these seconds, A-B[,C-D]"); ap.add_argument("--into", help="the transcript they go into")
    ap.add_argument("--out", help="output stem (a folder for several files)")
    a = ap.parse_args()
    if bool(a.ranges) != bool(a.into) or not (a.into or a.out):
        ap.error("give --out, or --range with --into")
    from faster_whisper import BatchedInferencePipeline, WhisperModel
    device = a.device if a.device != "auto" else "cuda" if torch is not None and torch.cuda.is_available() else "cpu"
    names = ""
    if a.prompt_file:
        with open(a.prompt_file, encoding="utf-8") as f:
            names = f.read().strip()
    prompt = " ".join(x for x in (VERBATIM if a.verbatim else "", names) if x) or None
    model = WhisperModel(a.model, device=device, compute_type=a.compute or ("float16" if device == "cuda" else "int8"))
    kw = dict(language=a.language, word_timestamps=True, initial_prompt=prompt, beam_size=5, vad_filter=True,
              vad_parameters={"min_silence_duration_ms": a.vad_min_silence_ms}, hotwords=a.hotwords)

    def transcribe(x, at=0.0):
        if a.batched:
            segs, _ = BatchedInferencePipeline(model=model).transcribe(x, batch_size=16, **kw)
        else:
            segs, _ = model.transcribe(x, condition_on_previous_text=a.condition_previous,
                                       hallucination_silence_threshold=a.hallucination_silence, **kw)
        return [{"start": round(at + s.start, 2), "end": round(at + s.end, 2), "text": s.text.strip(),
                 "avg_logprob": round(s.avg_logprob, 3), "no_speech_prob": round(s.no_speech_prob, 3),
                 "words": [[round(at + w.start, 2), round(at + w.end, 2), w.word, round(w.probability, 3)] for w in (s.words or [])]}
                for s in segs]

    files = [f for p in a.audio for f in (sorted(glob.glob(p)) or [p])]
    if a.into:
        x, _ = raise_quiet(decode(files[0]))
        with open(a.into, encoding="utf-8") as f:
            whole = json.load(f)
        for r in a.ranges.split(","):
            start, end = (float(t) for t in r.split("-"))
            splice(whole, start, end, transcribe(x[int(start * 16000):int(end * 16000)], start))
            print(f"{start:.2f}-{end:.2f}: " + " ".join(w[2].strip() for s in whole["segments"] for w in s["words"] if start <= w[0] < end))
        stem = os.path.splitext(a.into)[0]
        write(stem, whole)
        return 3 if report(stem, files[0]) else 0
    folder = len(files) > 1 or os.path.isdir(a.out)
    os.makedirs(a.out if folder else os.path.dirname(a.out) or ".", exist_ok=True)
    bad = False
    for path in files:
        t0 = time.time()
        x, gain = raise_quiet(decode(path))
        out, length, el = transcribe(x), len(x) / 16000, time.time() - t0
        stem = os.path.join(a.out, os.path.splitext(os.path.basename(path))[0]) if folder else a.out
        write(stem, {"audio": path, "model": a.model, "batched": a.batched, "prompt": prompt, "hotwords": a.hotwords,
                     "condition_previous": a.condition_previous, "gain_db": round(gain, 1), "duration": length,
                     "seconds": round(el, 1), "segments": out})
        print(f"{a.model}{' batched' if a.batched else ''}: {stem}: {len(out)} segments, {length / 60:.1f} min audio in {el:.0f} s "
              f"({length / max(el, 0.01):.0f}x)", flush=True)
        bad |= report(stem, path)
    return 3 if bad else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
