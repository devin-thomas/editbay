#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "soundfile", "uppercut-ffmpeg-loudness"]
# ///
"""Recordings of a speaker to short, hashed voice references. The recordings themselves are never changed.

  voice_refs.py measure RAW.wav [--lengths 5,11]     JSON: loudness, peak, noise floor, hum, clipping, pauses, and for
                                                     each length the cut that ends in the pause nearest to it
  voice_refs.py cut SPEC.json --store DIR            DIR/<id>/references/<ref>.wav, <ref>.txt and manifest.json

SPEC.json (skills/voice-clone/assets/references.example.json):
  {"id": "creator-voice", "references": [{"id": "ref-short", "label": "neutral, first sentence", "raw": "neutral.wav",
    "start_s": 0.31, "end_s": 5.42, "text": "Exactly the words said between those times."}]}
`raw` is a file beside the spec or already in DIR/<id>/raw. `cut` copies it to raw/, records its SHA-256 in
DIR/<id>/references.json and checks it on every later run, so a voice can be rebuilt from its recordings.

Each reference gets a 10 ms fade at both ends and one gain toward -24 LUFS that stops at a -1 dBFS peak: no
compression, no denoising, no resampling. Quiet home recordings around -36 LUFS needed 11 to 14 dB (measured on four
takes). A pause is 150 ms or more under the noise floor + 15 dB, in 10 ms frames.
"""
import argparse, hashlib, json, os, shutil, subprocess, sys, tempfile

import numpy as np
import soundfile as sf
import uppercut_ffmpeg_loudness

from ffpin import FFMPEG  # also puts that ffmpeg first on PATH, where the loudness package looks

TARGET_LUFS, PEAK_DBFS, FADE_S, PAUSE_S = -24.0, -1.0, 0.01, 0.15


def samples(path):
    """(mono float samples, rate, channels) of a recording. A phone's m4a goes through ffmpeg, which decodes it losslessly."""
    try:
        audio, rate = sf.read(path, dtype="float64", always_2d=True)
    except sf.LibsndfileError:
        with tempfile.TemporaryDirectory() as tmp:
            wav = os.path.join(tmp, "decoded.wav")
            subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-i", str(path), "-vn", "-c:a", "pcm_f32le", wav], check=True)
            audio, rate = sf.read(wav, dtype="float64", always_2d=True)
    return audio.mean(axis=1), rate, audio.shape[1]


def sha256_file(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def lufs(path):
    """Integrated loudness (EBU R128), or None under 0.4 s or for silence, which it cannot measure."""
    value = uppercut_ffmpeg_loudness.measure(path).integrated
    return value if value > -70 else None


def lufs_of(audio, rate):
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "clip.wav")
        sf.write(path, audio, rate, subtype="FLOAT")
        return lufs(path)


def db(x):
    return round(float(20 * np.log10(max(float(x), 1e-6))), 1)


def frames_db(mono, rate, hop=0.01):
    size = int(rate * hop)
    blocks = mono[:len(mono) // size * size].reshape(-1, size)
    return 20 * np.log10(np.sqrt((blocks ** 2).mean(axis=1)) + 1e-6)


def pauses(mono, rate):
    """(noise floor dBFS, [(start, end)]) of every stretch quiet enough to cut in."""
    level = frames_db(mono, rate)
    floor = float(np.percentile(level, 5))
    quiet = np.concatenate([[False], level < min(floor + 15, float(np.percentile(level, 95)) - 12), [False]])
    edges = np.flatnonzero(np.diff(quiet.astype(int))) * 0.01
    return floor, [(round(float(a), 2), round(float(b), 2)) for a, b in zip(edges[::2], edges[1::2]) if b - a >= PAUSE_S - 1e-9]


def hum(mono, rate):
    """The mains line (50 or 60 Hz) that stands 15 dB or more over its neighbours, or None."""
    spectrum = np.abs(np.fft.rfft(mono * np.hanning(len(mono)))) / max(len(mono), 1) * 4
    hz = np.fft.rfftfreq(len(mono), 1 / rate)
    for line in (50, 60):
        peak = spectrum[(hz > line - 0.7) & (hz < line + 0.7)]
        around = spectrum[(np.abs(hz - line) > 3) & (np.abs(hz - line) < 8)]
        if len(peak) and len(around) and db(peak.max()) - db(np.median(around)) >= 15 and db(peak.max()) > -80:
            return {"hz": line, "dbfs": db(peak.max())}


def measure(path, lengths=(5.0, 11.0)):
    mono, rate, channels = samples(path)
    floor, quiet = pauses(mono, rate)
    over = np.abs(mono) >= 0.999
    total = len(mono) / rate
    start = quiet[0][1] if quiet and quiet[0][0] == 0 else 0.0
    ends = [q for q in quiet if q[0] > start] or [(total, total)]
    cuts = []
    for length in lengths:
        a, b = min(ends, key=lambda q: abs(q[0] - start - length))
        cut = {"start_s": round(max(start - 0.1, 0), 2), "end_s": round(min(a + 0.2, (a + b) / 2) if b > a else a, 2)}
        if cut not in cuts:
            cuts.append(cut)
    return {"file": os.path.basename(str(path)), "sha256": sha256_file(path), "duration_s": round(total, 2), "sample_rate": rate,
            "channels": channels, "lufs": lufs(path), "peak_dbfs": db(np.abs(mono).max()), "noise_floor_dbfs": round(floor, 1),
            "hum": hum(mono, rate), "clipped_samples": int((over[2:] & over[1:-1] & over[:-2]).sum()),
            "pauses_s": quiet, "suggested_cuts": cuts}


def cut(spec_path, store):
    with open(spec_path, encoding="utf-8") as f:
        spec = json.load(f)
    home = os.path.join(store, spec["id"])
    for folder in ("raw", "references"):
        os.makedirs(os.path.join(home, folder), exist_ok=True)
    raws = spec.setdefault("raw", {})
    for name in dict.fromkeys(r["raw"] for r in spec["references"]):
        kept, beside = os.path.join(home, "raw", name), os.path.join(os.path.dirname(os.path.abspath(spec_path)), name)
        if not os.path.exists(kept):
            if not os.path.exists(beside):
                raise SystemExit(f"recording {name} is neither beside {spec_path} nor in {os.path.join(home, 'raw')}: copy it to one of them")
            shutil.copyfile(beside, kept)
        actual = sha256_file(kept)
        if raws.setdefault(name, {}).setdefault("sha256", actual) != actual:
            raise SystemExit(f"{kept} is {actual}, the spec recorded {raws[name]['sha256']}. Copy the original recording back, or "
                             f"name the new one as another file in {spec_path} and run: voice_refs.py cut {spec_path} --store {store}")
    manifest = {"id": spec["id"], "target_lufs": TARGET_LUFS, "peak_ceiling_dbfs": PEAK_DBFS, "references": {}}
    for ref in spec["references"]:
        source = os.path.join(home, "raw", ref["raw"])
        audio, rate, _ = samples(source)
        clip = audio[round(ref["start_s"] * rate):round(ref["end_s"] * rate)]
        if len(clip) < rate:
            raise SystemExit(f"{ref['id']}: {ref['start_s']}-{ref['end_s']} s of {ref['raw']} holds {len(clip) / rate:.2f} s of audio. "
                             f"Pick a cut from: voice_refs.py measure {source}")
        ramp = np.linspace(0, 1, round(FADE_S * rate))
        clip[:len(ramp)] *= ramp
        clip[-len(ramp):] *= ramp[::-1]
        measured, peak = lufs_of(clip, rate), 20 * np.log10(np.abs(clip).max())
        if measured is None:
            raise SystemExit(f"{ref['id']}: {ref['start_s']}-{ref['end_s']} s of {ref['raw']} is silence. "
                             f"Pick a cut from: voice_refs.py measure {source}")
        gain = min(TARGET_LUFS - measured, PEAK_DBFS - peak)
        wav, txt = (os.path.join(home, "references", ref["id"] + ext) for ext in (".wav", ".txt"))
        sf.write(wav, (clip * 10 ** (gain / 20)).astype(np.float32), rate, subtype="FLOAT")
        with open(txt, "w", encoding="utf-8", newline="\n") as f:
            f.write(ref["text"].strip())
        manifest["references"][ref["id"]] = {
            "label": ref.get("label", ""), "audio": f"references/{ref['id']}.wav", "audio_sha256": sha256_file(wav),
            "text": f"references/{ref['id']}.txt", "text_sha256": sha256_file(txt), "source": f"raw/{ref['raw']}",
            "source_sha256": raws[ref["raw"]]["sha256"], "source_range_s": [ref["start_s"], ref["end_s"]],
            "duration_s": round(len(clip) / rate, 2), "sample_rate": rate, "source_lufs": measured, "gain_db": round(gain, 2),
            "lufs": lufs(wav), "peak_dbfs": round(peak + gain, 2), "words": len(ref["text"].split())}
        print(f"{ref['id']:12} {len(clip) / rate:6.2f} s  {measured:6.1f} LUFS  {gain:+5.1f} dB -> {wav}")
    for path, data in ((os.path.join(home, "references", "manifest.json"), manifest), (os.path.join(home, "references.json"), spec)):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
    return manifest


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    m = sub.add_parser("measure"); m.add_argument("raw"); m.add_argument("--lengths", default="5,11")
    c = sub.add_parser("cut"); c.add_argument("spec"); c.add_argument("--store", required=True)
    a = ap.parse_args()
    if a.command == "measure":
        print(json.dumps(measure(a.raw, [float(x) for x in a.lengths.split(",")]), indent=1))
    else:
        cut(a.spec, os.path.expanduser(a.store))


if __name__ == "__main__":
    main()
