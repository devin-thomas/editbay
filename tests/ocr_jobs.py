# /// script
# requires-python = ">=3.10,<3.14"
# dependencies = ["uppercut-screen-text @ https://github.com/uppercut-labs/py-kit/releases/download/uppercut-screen-text%401.0.1/uppercut_screen_text-1.0.1-py3-none-any.whl", "uppercut-contact-sheet>=1.0.0"]
# ///
"""Test helper: run several leak_check/mobile_check command lines in one process, so the OCR models load once.

uv run tests/ocr_jobs.py JOBS.json RESULTS.json     JOBS: [[tool, [arg, ...]], ...]  RESULTS: [[exit code, output], ...]
"""
import contextlib
import importlib
import io
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))


def main():
    jobs, target = Path(sys.argv[1]), Path(sys.argv[2])
    results = []
    for tool, argv in json.loads(jobs.read_text(encoding="utf-8")):
        out, code = io.StringIO(), 0
        sys.argv = [f"{tool}.py", *argv]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                importlib.import_module(tool).main()
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else int(e.code is not None)
            except Exception:  # a crash is not a finding: report it as its own exit code
                traceback.print_exc()
                code = 70
        results.append([code, out.getvalue()])
    target.write_text(json.dumps(results), encoding="utf-8")


if __name__ == "__main__":
    main()
