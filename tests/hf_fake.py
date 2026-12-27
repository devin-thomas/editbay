"""Stand-ins for the tests of hf.py: a HyperFrames CLI that draws a plain clip, a node, and an ssh that stays on this machine."""

import contextlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
HF = TOOLS / "hf.py"
sys.path.insert(0, str(TOOLS))

CLI = r'''
import json, os, re, subprocess, sys, time
args = sys.argv[1:]
args = args[next(i for i, a in enumerate(args) if a.startswith("hyperframes@")) + 1:]
control = json.load(open(os.environ["FAKE_CONTROL"], encoding="utf-8"))
with open(control["log"], "a", encoding="utf-8") as f:
    f.write(json.dumps({"args": args, "cwd": os.getcwd(), "pid": os.getpid(), "env": {k: v for k, v in os.environ.items() if k.isupper()}}) + "\n")
if args[0] == "check":
    print(json.dumps({"ok": True, "findings": []}))
if args[0] == "snapshot":
    folder = args[args.index("-o") + 1]
    os.makedirs(folder)
    open(os.path.join(folder, "frame-00.png"), "wb").write(b"png")
if args[0] == "render":
    value = lambda name, other: args[args.index(name) + 1] if name in args else other
    project = next((a for a in args[1:] if os.path.isfile(os.path.join(a, "index.html"))), os.getcwd())
    page = open(os.path.join(project, "index.html"), encoding="utf-8").read()
    fps, duration = (float(re.search(f'data-{k}="([^"]+)"', page)[1]) for k in ("fps", "duration"))
    begin, end = float(value("--start", 0)), float(value("--end", duration))
    colour = re.search(r"fill: (\w+)", page)[1]
    late = f",drawbox=c=0x{os.urandom(3).hex()}:t=fill:enable='between(n,5,7)'" if control["noise"] else ""
    open(os.path.join(os.environ["TMPDIR"], "frames.tmp"), "w").write("x")
    print("Capture stalled; retrying with one worker", flush=True)
    child = subprocess.Popen([sys.executable, "-c", f"import time; time.sleep({control['sleep']})"], start_new_session=True)
    with open(control["log"] + ".child", "w") as f:
        f.write(str(child.pid))
    child.wait()
    if control["exit"]:
        sys.exit("Render failed")
    subprocess.run([os.environ["HYPERFRAMES_FFMPEG_PATH"], "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={colour}:s=64x36:r={fps:g}{late}",
                    "-frames:v", str(round((end - begin) * fps) - control["short"]), "-pix_fmt", "yuv420p", value("-o", "")], check=True)
'''
SSH = r'''
import json, os, subprocess, sys
control = json.load(open(os.environ["FAKE_CONTROL"], encoding="utf-8"))
if os.path.exists(control["down"]):
    sys.exit(255)
sys.exit(subprocess.run([sys.executable, "-c", "import sys;exec(eval(sys.stdin.buffer.readline()))"]).returncode)
'''


def page(colour="red", duration="2.000000", fps=10, extra=""):
    return (f'<!doctype html><html><head><style>#root {{ fill: {colour}; }}</style></head><body><div id="root" data-composition-id="main" '
            f'data-start="0" data-duration="{duration}" data-fps="{fps}" data-width="64" data-height="36">{extra}</div></body></html>')


class Bench:
    """A project, stand-in programs first on PATH, and a config with one render host."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.project = self.folder / "edit" / "hf"
        self.project.mkdir(parents=True)
        self.write(page())
        self.out = self.folder / "edit" / "renders" / "cut.mp4"
        self.log, self.down = self.folder / "cli.jsonl", self.folder / "host-down"
        self.control(sleep=0)
        shims = self.folder / "bin"
        shims.mkdir()
        for name, code in (("npx", CLI), ("ssh", SSH), ("node", 'print("v24.1.0")')):
            script = shims / f"{name}_fake.py"
            script.write_text(code, encoding="utf-8")
            passed = "" if name == "ssh" else ' %*' if os.name == "nt" else ' "$@"'
            if os.name == "nt":
                (shims / f"{name}.cmd").write_text(f'@"{sys.executable}" "{script}"{passed}\n', encoding="utf-8")
            else:
                shim = shims / name
                shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}"{passed}\n', encoding="utf-8")
                shim.chmod(shim.stat().st_mode | stat.S_IXUSR)
        self.host_root = self.folder / "host"
        settings = self.folder / "config.json"
        settings.write_text(json.dumps({"render_hosts": {"studio": {"ssh": "studio", "work_root": str(self.host_root), "nice": 0}}}), encoding="utf-8")
        import ffpin
        ffmpeg, ffprobe = ffpin.FFMPEG, ffpin.FFPROBE
        if os.name == "posix":  # ffpin puts ffmpeg's folder first on PATH, and a real npx may live there too
            for name, real in (("ffmpeg", ffmpeg), ("ffprobe", ffprobe)):
                (shims / name).symlink_to(real)
            ffmpeg, ffprobe = str(shims / "ffmpeg"), str(shims / "ffprobe")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("EDITBAY_HF", "HYPERFRAMES", "FAKE"))}
        self.env.update(PATH=str(shims) + os.pathsep + os.environ["PATH"], FAKE_CONTROL=str(self.folder / "control.json"),
                        EDITBAY_CONFIG=str(settings), EDITBAY_FFMPEG=ffmpeg, EDITBAY_FFPROBE=ffprobe,
                        GEMINI_API_KEY="kept-out", PYTHONIOENCODING="utf-8")

    def write(self, text, name="index.html"):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def control(self, sleep=0.0, exit=0, short=0, noise=False):
        target = self.folder / "control.json"
        target.write_text(json.dumps({"log": str(self.log), "down": str(self.down), "sleep": sleep, "exit": exit, "short": short, "noise": noise}), encoding="utf-8")

    def command(self, *args):
        return [sys.executable, str(HF), *map(str, args)]

    def hf(self, *args):
        """Run hf.py in this process: same code, without a new Python for every command."""
        import hf
        import hf_version
        out, err = io.StringIO(), io.StringIO()
        with (mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(sys, "argv", ["hf.py", *map(str, args)]),
              mock.patch.object(hf_version, "VERSION", self.env.get("EDITBAY_HF_VERSION", hf_version.VERSION)),
              contextlib.redirect_stdout(out), contextlib.redirect_stderr(err)):
            try:
                code = hf.main()
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else 1
                print(exc.code, file=err)
        return subprocess.CompletedProcess(args, code, out.getvalue(), err.getvalue())

    def start(self, *args):
        return subprocess.Popen(self.command(*args), env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def record(self, out=None):
        return json.loads(Path(str(out or self.out) + ".render.json").read_text(encoding="utf-8"))

    def runs(self):
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()] if self.log.exists() else []
