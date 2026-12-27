"""A voice made from a synthetic buzz, configured to run on the stand-in worker. Shared by the voice tests."""
import atexit
import contextlib
import functools
import importlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest import mock

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
sys.path[:0] = [str(TOOLS), str(Path(__file__).parent)]
from fake_voice_worker import buzz  # noqa: E402

REVISION = "0123456789abcdef"
RATE = 48000


def tool(name, *args, env=None):
    """Run a tool's command line. In this process unless it needs its own environment: a Python start costs a second."""
    argv = [str(TOOLS / name), *map(str, args)]
    if env:
        return subprocess.run([sys.executable, *argv], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env={**os.environ, **env})
    started = subprocess.run  # what a tool starts prints to the terminal; keep that out of the test output

    def quiet(cmd, *a, **k):
        return started(cmd, *a, **(k if "capture_output" in k else {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, **k}))

    out, err = (io.TextIOWrapper(io.BytesIO(), encoding="utf-8", newline="\n") for _ in range(2))
    with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
            mock.patch("subprocess.run", quiet):
        try:
            code = importlib.import_module(Path(name).stem).main() or 0
        except SystemExit as exc:
            code = exc.code or 0
            if isinstance(code, str):
                print(code, file=sys.stderr)
                code = 1
        for stream in (out, err):
            stream.flush()
    return subprocess.CompletedProcess(argv, code, *(s.buffer.getvalue().decode("utf-8") for s in (out, err)))


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def recording(path, spans=(1.6, 2.4, 1.2), gap=0.4, level=0.02):
    """Speech-like bursts split by silence. Returns the start and end of each burst."""
    pieces, at, bursts = [np.zeros(int(gap * RATE))], gap, []
    for seconds in spans:
        burst = np.repeat(buzz(seconds, level=level), 2)
        pieces += [burst, np.zeros(int(gap * RATE))]
        bursts.append((round(at, 3), round(at + seconds, 3)))
        at += seconds + gap
    sf.write(path, np.concatenate(pieces), RATE, subtype="PCM_24")
    return bursts


class Voice:
    """STORE/creator-voice with references short and long, a checkpoint folder and a config whose engine is local."""

    def __init__(self, folder):
        self.dir = Path(folder)
        self.store, self.config = self.dir / "voices", self.dir / "config.json"
        self.ckpt = self.dir / "snapshots" / REVISION
        self.ckpt.mkdir(parents=True)
        (self.ckpt / "model.safetensors").write_bytes(b"0")
        self.home = self.store / "creator-voice"
        bursts = recording(self.dir / "neutral.wav")
        self.spec = write_json(self.dir / "references.json", {"id": "creator-voice", "references": [
            {"id": "ref-short", "label": "first sentence", "raw": "neutral.wav", "start_s": 0.2, "end_s": bursts[0][1] + 0.2,
             "text": "The first sentence."},
            {"id": "ref-long", "label": "two sentences", "raw": "neutral.wav", "start_s": 0.2, "end_s": bursts[1][1] + 0.2,
             "text": "The first sentence. And then the second one."}]})

    def cut(self):
        return tool("voice_refs.py", "cut", self.spec, "--store", self.store)

    def init(self, *extra):
        return tool("voice_profile.py", "init", "--id", "creator-voice", "--store", self.store, "--reference", "ref-short",
                    "--speaker", "The creator", "--approved-by", "The creator", "--approved-on", "2026-01-02",
                    "--project", "channel narration", "--revision", REVISION, *extra)

    def write_config(self, **entry):
        config = read_json(self.config) if self.config.exists() else {}
        voice = {"engine": "local", "lock": str(self.dir / "gpu.lock"), "language": "English",
                 "worker": {"python": sys.executable, "script": str(ROOT / "tests" / "fake_voice_worker.py"),
                            "args": ["--ckpt-dir", str(self.ckpt), "--profile", str(self.home / "profile.json")]}, **entry}
        config["tts"] = {"default_voice": "creator-voice", "store": str(self.store), "voices": {"creator-voice": voice}}
        write_json(self.config, config)

    def ready(self, **entry):
        shutil.copytree(prepared_store(), self.store, dirs_exist_ok=True)
        self.write_config(**entry)
        return self


@functools.cache
def prepared_store():
    """The store after `cut` and `init`, made once for the run."""
    folder = tempfile.TemporaryDirectory()
    atexit.register(folder.cleanup)
    voice = Voice(folder.name)
    for step in (voice.cut(), voice.init()):
        assert step.returncode == 0, step.stdout + step.stderr
    return voice.store
