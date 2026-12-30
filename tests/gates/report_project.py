"""A small project around a render, and the one command run on it, for the report tests."""
import contextlib
import io
import json
from pathlib import Path
import re
import shutil
import sys

from media import FPS, WORDS, clip, folder, srt, voice, words_json

import edit_project
import verify_report

LINES = [(0.40, 1.30, "every check runs"), (1.90, 2.80, "each fault shows"), (3.50, 4.40, "then it passes")]
PROFILE = {"width": 640, "height": 360, "fps": FPS, "target_lufs": -14, "true_peak": -1.0, "max_seconds": 60}


DIR = SOUND = None


def start():
    """A folder for one test file, with a mix at -14 LUFS."""
    global DIR, SOUND
    DIR = folder()
    SOUND = DIR / "mix.wav"
    code, text = verify_report.run_tool("loudness.py", voice(DIR / "raw.wav"), "--normalize", SOUND, "--target", -14, "--tp", -1.5)
    assert SOUND.exists(), text


def stop():
    shutil.rmtree(DIR, ignore_errors=True)


def project(name, planned=()):
    """A small voice-led project with one render, and the render's transcript already made."""
    root = DIR / name
    for sub in ("renders", "narration", "sound", "captions", "beats", "qa"):
        (root / sub).mkdir(parents=True)
    (root / "EDIT.md").write_text("# EDIT: test\n\n- Deliverables: one 16:9 test profile render\n", encoding="utf-8")
    (root / "editbay.json").write_text(json.dumps({"delivery_profiles": {"test": PROFILE}}), encoding="utf-8")
    (root / "beats" / "beats.json").write_text(json.dumps({"fps": FPS, "duration": 5.0, "cues": [], "planned": list(planned)}), encoding="utf-8")
    words_json(root / "narration" / "words.json")
    srt(root / "captions" / "review.srt", LINES)
    shutil.copy(SOUND, root / "sound" / "mix.wav")
    return root


def render(root, fault="", heard=WORDS, name="review.mp4"):
    video = clip(root / "renders" / name, fault, audio=SOUND)
    say(root, video, heard)
    return video


def say(root, video, heard, out="qa"):
    """The transcript of the render, as the transcriber leaves it, and what the agent wrote after looking at its sheets."""
    (root / out).mkdir(exist_ok=True)
    (root / out / "heard.json").write_text(json.dumps({"sha256": edit_project.sha256(video), "segments": [{"words": [[a, b, t, 1.0] for a, b, t in heard]}]}),
                                          encoding="utf-8")
    look(root, video, [0.5, 2.0, 2.5, 4.0], out)


def look(root, video, times, out="qa"):
    lines = "".join(f"0:{t:05.2f} the {name} chart pans left\n" for t, name in zip(times, ("first", "second", "wide", "last")))
    (root / out / "LOOK.md").write_text(f"{edit_project.sha256(video)[:12]}\n{lines}", encoding="utf-8")


def verify(video, *args):
    """(exit code, printed text, report) of verify_report VIDEO."""
    out, argv, code = io.StringIO(), sys.argv, None
    sys.argv = ["verify_report.py", str(video), *map(str, args)]
    try:
        with contextlib.redirect_stdout(out):
            verify_report.main()
    except SystemExit as e:
        code = e.code
    finally:
        sys.argv = argv
    report = re.search(r"Report: (.+)REPORT\.md", out.getvalue())
    return code, out.getvalue(), json.loads(Path(report[1], "report.json").read_text(encoding="utf-8"))


failing = lambda report: [g["gate"] for g in report["gates"] if g["status"] == "FAIL"]
