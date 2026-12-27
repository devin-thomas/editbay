"""Small clips for the gate tests, made with ffmpeg and the standard library at test time."""
import contextlib
import importlib
import io
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import wave

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
from ffpin import FFMPEG  # noqa: E402

FPS, SIZE, LENGTH = 30, "640x360", 5.0
CUTS = (1.5, 3.0)
# Three spoken phrases, with pauses a caption can start after.
WORDS = [(0.40, 0.70, "every"), (0.70, 1.00, "check"), (1.00, 1.30, "runs"),
         (1.90, 2.20, "each"), (2.20, 2.50, "fault"), (2.50, 2.80, "shows"),
         (3.50, 3.80, "then"), (3.80, 4.10, "it"), (4.10, 4.40, "passes")]


def ffmpeg(*args):
    r = subprocess.run([FFMPEG, "-nostdin", "-hide_banner", "-v", "error", "-y", *map(str, args)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise AssertionError(f"ffmpeg: {r.stderr[-800:]}")


def tool(name, *args):
    """(exit code, output) of a tool. In this process when numpy is here (a tool's start costs more than its work on a
    five-second clip), else through uv, the way the skills run it."""
    try:
        import numpy  # noqa: F401
        module = importlib.import_module(Path(name).stem)
    except ImportError:
        r = subprocess.run([shutil.which("uv") or "uv", "run", "-q", str(TOOLS / name), *map(str, args)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        return r.returncode, r.stdout + r.stderr
    out, argv, code = io.StringIO(), sys.argv, 0
    sys.argv = [name, *map(str, args)]
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = module.main() or 0
    except SystemExit as e:
        if isinstance(e.code, str):
            out.write(e.code)
        code = e.code if isinstance(e.code, int) else int(e.code is not None)
    finally:
        sys.argv = argv
    return code, out.getvalue()


def folder():
    return Path(tempfile.mkdtemp(prefix="editbay-gates-"))


def shot(k):
    """A detailed still, different per shot, that the camera pans across at 3 px a frame."""
    look = ["", ",transpose=1,scale=1600:900", ",hue=h=120:s=0.7,hflip,vflip", ",transpose=2,scale=1600:900,hue=h=220"][k % 4]
    return f"testsrc2=s=1600x900:r={FPS}:d=0.04,format=yuv444p{look},noise=alls=90:all_seed=5,gblur=1.2,loop=-1:1,setpts=N/{FPS}/TB,crop=640:360:'20+n*3':'100+n',setsar=1"


def clip(out, fault="", cuts=CUTS, length=LENGTH, audio=None, encode=("-crf", "16", "-preset", "veryfast"), size=SIZE):
    """A clip of panning shots joined at `cuts`. `fault` is an ffmpeg filter chain applied to the finished picture."""
    edges = [0.0, *cuts, length]
    chains = [f"{shot(k)},trim=end_frame={round((b - a) * FPS)},setpts=PTS-STARTPTS[s{k}]" for k, (a, b) in enumerate(zip(edges, edges[1:]))]
    joined = "".join(f"[s{k}]" for k in range(len(chains))) + f"concat=n={len(chains)}:v=1:a=0"
    tail = f",{fault}" if fault else ""
    graph = ";".join(chains) + f";{joined}{tail},scale={size.replace('x', ':')},setsar=1,format=yuv420p[v]"
    sound = ["-i", audio, "-map", "[v]", "-map", "0:a", "-c:a", "aac", "-b:a", "192k"] if audio else ["-map", "[v]"]
    ffmpeg(*sound[:2 if audio else 0], "-filter_complex", graph, *sound[2 if audio else 0:], "-r", FPS, "-c:v", "libx264", *encode, out)
    return out


def write_wav(path, samples, rate=48000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"".join(int(max(-1, min(1, s)) * 32767).to_bytes(2, "little", signed=True) for s in samples))
    return path


def voice(path, words=WORDS, length=LENGTH, level=0.5, bed=0.004, rate=48000):
    """Speech-like sound: a buzz at 140 Hz with a fresh attack on every word, over a faint changing bed."""
    n, out = int(length * rate), []
    bed_tone = [bed * math.sin(2 * math.pi * (330 + 90 * math.sin(i / rate * 1.7)) * i / rate) for i in range(n)]
    out = bed_tone
    for k, (a, b, _) in enumerate(words):
        f = 140 + 11 * (k % 4)
        i0, i1 = int(a * rate), int((b - 0.02) * rate)
        for i in range(i0, min(i1, n)):
            t = (i - i0) / rate
            env = min(1, t / 0.008) * min(1, (i1 - i) / rate / 0.02)
            out[i] += level * env * sum(math.sin(2 * math.pi * f * h * t) / h for h in (1, 2, 3, 4, 5)) / 2
    return write_wav(path, out, rate)


def words_json(path, words=WORDS, shift=0.0):
    Path(path).write_text(json.dumps([{"text": t, "start": round(a + shift, 3), "end": round(b + shift, 3)} for a, b, t in words]), encoding="utf-8")
    return path


def srt(path, lines):
    """lines: [(start, end, text)]"""
    stamp = lambda t: f"{int(t // 3600):02d}:{int(t % 3600 // 60):02d}:{int(t % 60):02d},{round(t % 1 * 1000):03d}"
    Path(path).write_text("".join(f"{i}\n{stamp(a)} --> {stamp(b)}\n{t}\n\n" for i, (a, b, t) in enumerate(lines, 1)), encoding="utf-8")
    return path


def plan(path, *facts):
    Path(path).write_text(json.dumps(list(facts)), encoding="utf-8")
    return path
