"""Small media for the cut tests: a synthetic voice (pitched, so speech.py hears it) and video whose frames carry their
own number, so a test reads which source frame landed where."""
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import wave

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
from ffpin import FFMPEG, FFPROBE  # noqa: E402

SR = 48000


def tool(name):
    return importlib.import_module(name)


def run(name, *args, cwd=None):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, str(TOOLS / name), *map(str, args)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", cwd=cwd, env=env)


def ffmpeg(*args):
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", *map(str, args)], check=True)


def voice(spans, seconds, hz=130, level=0.2, floor=0.0005, noise=()):
    """A buzz at `hz` during each (start, end): pitched like a voice. `noise` spans are loud and have no pitch."""
    rng = np.random.default_rng(1)
    t = np.arange(int(seconds * SR)) / SR
    x = rng.normal(0, floor, len(t))
    buzz = sum(np.sin(2 * np.pi * hz * k * t) / k for k in range(1, 9)) * level
    for a, b in spans:
        i, j = int(a * SR), int(b * SR)
        x[i:j] += buzz[i:j]
    for a, b in noise:
        i, j = int(a * SR), int(b * SR)
        x[i:j] += rng.normal(0, 0.1, j - i)
    return x


def wav(path, x, sr=SR):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return path


def video(path, audio, seconds, fps=30, extra=(), size=(160, 90), picture=None):
    """Video with frame n written in binary across eight bars; `picture` replaces that with any lavfi source."""
    w, h = size
    src = picture or (f"nullsrc=s={w}x{h}:r={fps},geq=lum='16+200*mod(floor(N/pow(2,floor(X/{w // 8}))),2)':cb=128:cr=128")
    ffmpeg("-f", "lavfi", "-i", src, *(["-i", audio] if audio else []), "-t", seconds, "-c:v", "libx264", "-preset",
           "ultrafast", "-crf", "12", "-pix_fmt", "yuv420p", *(["-c:a", "pcm_s16le"] if audio else []), *extra, path)
    return path


def frame_numbers(path, size=(160, 90)):
    w, h = size
    raw = subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-i", str(path), "-vf", f"scale={w}:{h},format=gray", "-fps_mode",
                          "passthrough", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    f = np.frombuffer(raw, np.uint8).reshape(-1, h, w)
    mid = [int((b + 0.5) * w / 8) for b in range(8)]
    bars = f[:, h // 2 - 4:h // 2 + 4][:, :, mid].mean(axis=1) > 110
    return [int(sum(1 << b for b in range(8) if row[b])) for row in bars]


def streams(path):
    r = subprocess.run([FFPROBE, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                       capture_output=True, text=True, encoding="utf-8")
    return json.loads(r.stdout)


def transcript(path, words):
    """words: [(start, end, word)] -> a faster-whisper style JSON with one segment."""
    path = Path(path)
    path.write_text(json.dumps({"segments": [{"start": words[0][0], "end": words[-1][1], "text": " ".join(w[2] for w in words),
                                              "words": [[a, b, " " + w, 0.9] for a, b, w in words]}]}), encoding="utf-8")
    return path
