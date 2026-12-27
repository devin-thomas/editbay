"""The one pinned HyperFrames version, and the command and environment its CLI runs with.

hf.py, hf_scaffold.py and hf_pin_check.py read this file, so the pin moves in one place. Before moving it, run
`hf_pin_check.py --versions OLD,NEW`. EDITBAY_HF_VERSION overrides it for one run.

0.10.75 (measured 2026-12-26 on Apple silicon macOS with hf_pin_check.py): every clip's first frame carries its grade
and its transparency. 0.8.79, the pin before it, left the first frame of a transparent clip empty; 0.8.145 opened the
second graded clip on an ungraded frame.
"""
import os
import re
import shutil
import subprocess
import sys

VERSION = os.environ.get("EDITBAY_HF_VERSION") or "0.10.75"
MIN_NODE = (22, 19)  # HyperFrames 0.10.0 and later
PAID_KEYS = ("GEMINI_API_KEY", "GOOGLE_API_KEY", "HYPERFRAMES_API_KEY", "HYPERFRAMES_AUDIO_API_KEY",
             "HYPERFRAMES_VERTEX_ACCESS_TOKEN", "HYPERFRAMES_MEDIA_CREDENTIAL", "HEYGEN_API_KEY", "HEYGEN_ACCESS_TOKEN",
             "OPENROUTER_API_KEY", "ELEVENLABS_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
             "KIE_API_KEY", "FISH_AUDIO_API_KEY")
# CI: no survey prompt after a render. The two telemetry names also make `feedback` and `events` send nothing.
QUIET = {"CI": "1", "HYPERFRAMES_NO_TELEMETRY": "1", "DO_NOT_TRACK": "1", "HYPERFRAMES_NO_UPDATE_CHECK": "1"}


def cli(*args):
    """The pinned CLI as a command list."""
    return [shutil.which("npx") or "npx", "--yes", f"hyperframes@{VERSION}", *args]


def cli_env(allow_paid=False):
    """(environment for the CLI, names of the paid-service keys taken out of it)."""
    env = dict(os.environ, **QUIET)
    removed = [] if allow_paid else [k for k in PAID_KEYS if k in env]
    for key in removed:
        env.pop(key)
    return env, removed


DRAFT_VOICE = ("kokoro-onnx==0.7.0", "soundfile==0.13.1")


def draft_voice_python():
    """The Python that speaks Kokoro for `hyperframes tts`, installed on first use into ~/.config/editbay/draft-voice-env.
    HYPERFRAMES_PYTHON names another one."""
    if os.environ.get("HYPERFRAMES_PYTHON"):
        return os.environ["HYPERFRAMES_PYTHON"]
    home = os.path.join(os.path.expanduser("~"), ".config", "editbay", "draft-voice-env")
    python = os.path.join(home, "Scripts", "python.exe") if os.name == "nt" else os.path.join(home, "bin", "python")
    ready = os.path.join(home, "installed.txt")
    wanted = "\n".join(DRAFT_VOICE)
    if os.path.isfile(ready):
        with open(ready, encoding="utf-8") as f:
            if f.read() == wanted and os.path.isfile(python):
                return python
    uv = shutil.which("uv")
    if not uv:
        raise SystemExit("the draft voice installs itself with uv, and there is no uv on PATH; install it from https://docs.astral.sh/uv/ and run this again")
    print(f"installing the draft voice once into {home}", file=sys.stderr, flush=True)
    for step in ([uv, "venv", "-q", "--clear", "--python", "3.12", home], [uv, "pip", "install", "-q", "--python", python, *DRAFT_VOICE]):
        if subprocess.run(step).returncode:
            raise SystemExit(f"the draft voice was not installed (messages above). Run this again once this works: {' '.join(step)}")
    with open(ready, "w", encoding="utf-8") as f:
        f.write(wanted)
    return python


def number(version):
    return tuple(int(x) for x in re.findall(r"\d+", version)[:3])


def node_problem():
    """What to install when Node is missing or too old for the pinned version, else None."""
    if number(VERSION) < (0, 10):
        return None
    need = ".".join(map(str, MIN_NODE))
    node = shutil.which("node")
    if not node:
        return f"HyperFrames {VERSION} needs Node {need} or newer, and there is no node on PATH; install it from https://nodejs.org"
    found = subprocess.run([node, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.strip()
    if number(found)[:2] < MIN_NODE:
        return f"HyperFrames {VERSION} needs Node {need} or newer; {node} is {found}. Update it from https://nodejs.org or your package manager"
    return None
