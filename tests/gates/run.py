#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "uppercut-av-align>=1.0.0", "uppercut-video-checks>=1.1.2", "uppercut-caption-groups>=1.1.0"]
# ///
"""Run the gate tests, each file in its own process, side by side.

  uv run tests/gates/run.py [--jobs 4] [picture file jitter ...]
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent


def one(path):
    start = time.time()
    r = subprocess.run([sys.executable, "-m", "unittest", str(path.relative_to(HERE.parents[1]))], cwd=HERE.parents[1],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return path, r.returncode, time.time() - start, r.stdout + r.stderr


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("names", nargs="*"); ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args()
    files = [HERE / f"test_{n}.py" for n in a.names] or sorted(HERE.glob("test_*.py"))
    failed = 0
    with ThreadPoolExecutor(a.jobs) as pool:
        for path, code, seconds, text in pool.map(one, files):
            print(f"{'ok  ' if code == 0 else 'FAIL'} {path.name} {seconds:.0f}s" + (f"\n{text}" if code else ""), flush=True)
            failed += code != 0
    sys.exit(bool(failed))
