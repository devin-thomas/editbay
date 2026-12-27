"""Restart a tool under uv when the kit package it is a command over is not installed.

The tools are thin commands over released packages named in their PEP 723 headers. `uv run tools/x.py` installs
them; a tool started by another with sys.executable may not have them, so it starts itself again with uv.
"""
import os, shutil, subprocess, sys


def rerun(script, package):
    """Call from an `except ImportError` block: runs `script` with uv and exits with its code."""
    name = os.path.basename(script)
    uv = shutil.which("uv")
    if uv and os.environ.get("EDITBAY_KIT_RERUN") != name:
        r = subprocess.run([uv, "run", "--script", os.path.abspath(script), *sys.argv[1:]],
                           env={**os.environ, "EDITBAY_KIT_RERUN": name})
        sys.exit(r.returncode)
    sys.exit(f"{name} needs {package}. Fix: pip install \"{package}\", or run it as: uv run {script}")
