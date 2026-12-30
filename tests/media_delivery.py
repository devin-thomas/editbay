"""Small synthetic media and a tool runner shared by the delivery tests."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))

from ffpin import FFMPEG, FFPROBE  # noqa: E402


def ffmpeg(*args):
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", *map(str, args)], check=True)


def clip(path, size="320x180", seconds=1, fps=30, volume_db=0.0, faststart=True):
    """A moving picture with a steady tone. volume_db 0 is about -21 LUFS; +7 is about -14."""
    ffmpeg("-f", "lavfi", "-i", f"testsrc2=size={size}:rate={fps}:duration={seconds}",
           "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={seconds}",
           "-af", f"volume={volume_db}dB", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-shortest", *(["-movflags", "+faststart"] if faststart else []), path)
    return Path(path)


def run(tool, *args, cwd=None, env=None):
    return subprocess.run([sys.executable, str(TOOLS / tool), *map(str, args)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", cwd=cwd,
                          env={**os.environ, "PYTHONIOENCODING": "utf-8", **(env or {})})


def size_of(path):
    out = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True, encoding="utf-8").stdout
    w, h = out.strip().split(",")[:2]
    return int(w), int(h)


def seed_report(project, *files, gates=()):
    """A check of these exact bytes on record, so delivery packages them without measuring them again."""
    import hashlib, json
    import records
    failed = [g["gate"] for g in gates if g["status"] == "FAIL"]
    for f in files:
        digest = hashlib.sha256(Path(f).read_bytes()).hexdigest()
        report = Path(project) / "qa" / f"seed-{digest[:8]}" / "report.json"
        report.parent.mkdir(parents=True, exist_ok=True)
        verdict = "FAIL" if failed else "PASS"
        report.write_text(json.dumps({"sha256": digest, "verdict": verdict, "gates": list(gates)}), encoding="utf-8")
        records.add(project, "check", sha256=digest, verdict=verdict, video=str(f), gates=max(1, len(gates)), failed=failed, report=str(report))


def bursts(path, seconds=3, volume_db=-6, bed=False, size="320x180"):
    """Tone bursts with real pauses, like speech. `bed` keeps a tone under the pauses."""
    talk = "0.6*sin(2*PI*330*t)*gt(mod(t\\,1)\\,0.4)" + ("+0.05*sin(2*PI*110*t)" if bed else "")
    ffmpeg("-f", "lavfi", "-i", f"testsrc2=size={size}:rate=30:duration={seconds}",
           "-f", "lavfi", "-i", f"aevalsrc={talk}:s=48000:d={seconds}", "-af", f"volume={volume_db}dB",
           "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
           "-movflags", "+faststart", path)
    return Path(path)


def loudness_of(path):
    import json, tempfile
    out = Path(tempfile.mkdtemp()) / "lu.json"
    subprocess.run([sys.executable, str(TOOLS / "loudness.py"), str(path), "--json", str(out)], capture_output=True)
    return json.loads(out.read_text(encoding="utf-8"))[0]["integrated_lufs"]
