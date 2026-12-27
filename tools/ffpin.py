#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""One pinned ffmpeg for every editbay tool, whatever the shell's PATH says.

Why: on 2026-09-30 a plain zsh put an old ffmpeg 6.0.1 first on PATH, and a delivery ran it: its AAC
encoder overshot the -1.0 dBTP ceiling, so remux_audio's limiter pulled both copies to -14.8 LUFS instead of -14.1
(still inside the loudness gate's ±1 LU, so no gate caught it). Measured on that mix at 320k (2026-09-30): 6.0.1
encodes to -0.8 dBTP, 9.0.2 to -1.3 dBTP; both meters agree, so the encoder is the difference. On 20 s of synthetic
hard drums (2026-12-26) 8.1.2 peaked at +1.8 dBTP at 160k and +2.0 at 320k, 9.1 at +1.1 and +1.3. So 9.0 or newer is
preferred, and an older one is used with a note: every tool still measures what it encoded.

Resolution, first hit wins:
  1. EDITBAY_FFMPEG: the ffmpeg binary (ffprobe from EDITBAY_FFPROBE, else the same folder)
  2. "ffmpeg" in ~/.config/editbay/config.json (EDITBAY_CONFIG names another file) or the project's editbay.json:
       "ffmpeg": "~/.local/bin/ffmpeg"   or   "ffmpeg": {"bin": "...", "min_version": "9.0"}
  3. the first release on PATH at or above the preferred version, else the newest release there, with a note on
     stderr; a build from master only when there is nothing else. A copy that cannot do editbay's work is passed over:
     desktop apps put cut-down builds on PATH (one had no null output, so nothing could be measured, 2026-12-26)
Once resolved, EDITBAY_FFMPEG/EDITBAY_FFPROBE are set and
the binary's folder goes first on PATH, so child tools and CLIs that call plain `ffmpeg` (HyperFrames) run the same one.

Import:  from ffpin import FFMPEG, FFPROBE       (`uv run tools/x.py` puts tools/ on sys.path)
CLI:     ffpin.py                                 the resolved ffmpeg, ffprobe, version and how it was chosen
         ffpin.py --dir                           the folder to put first on PATH for hand-run commands and scripts:
                                                  export PATH="$(uv run $EB/tools/ffpin.py --dir):$PATH"
"""
import os, re, shutil, subprocess, sys

import editbay_config

DEFAULT_MIN = "9.0"


def version_of(binary):
    """(major, minor, patch) from `ffmpeg -version`, None for a git build (N-12345-g...), or raise if it will not run."""
    out = subprocess.run([binary, "-version"], capture_output=True, text=True, timeout=30, encoding="utf-8", errors="replace").stdout
    m = re.match(r"\S+ version n?(\d+)\.(\d+)(?:\.(\d+))?", out)
    if not m:
        if re.match(r"\S+ version N-", out):
            return None  # a nightly build from master: newer than every release
        raise RuntimeError(f"{binary}: unrecognised -version output: {out[:80]!r}")
    return tuple(int(x or 0) for x in m.groups())


def parse_min(text):
    return tuple(int(x) for x in (str(text).split(".") + ["0", "0"])[:3])


def works(binary):
    """Whether this build can do what the tools ask: H.264 and AAC, a loudness reading, and output to nowhere."""
    done = subprocess.run([binary, "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=s=64x64:d=0.1", "-f", "lavfi", "-i", "anullsrc=d=0.1",
                           "-af", "ebur128", "-c:v", "libx264", "-c:a", "aac", "-f", "null", "-"], capture_output=True, timeout=30)
    return done.returncode == 0


def label(v):
    return "git master build" if v is None else ".".join(map(str, v))


def config_entry():
    settings, path = editbay_config.load(None, ".")
    entry = settings.get("ffmpeg")
    if isinstance(entry, str):
        return path, {"bin": entry}
    return path, entry if isinstance(entry, dict) else {}


def resolve():
    """(ffmpeg, ffprobe, version, how). Raises SystemExit with the fix when nothing usable is found."""
    cfg_path, cfg = config_entry()
    floor = parse_min(cfg.get("min_version", DEFAULT_MIN))
    pinned = os.environ.get("EDITBAY_FFMPEG")
    how = "EDITBAY_FFMPEG"
    if not pinned and cfg.get("bin"):
        pinned, how = cfg["bin"], f"config {cfg_path}"
    if pinned:
        binary = shutil.which(os.path.expanduser(pinned))
        if not binary:
            raise SystemExit(f"ffpin: {how} names {pinned}, which is not an executable ffmpeg")
        v = version_of(binary)
    else:
        found, seen, how = [], set(), "PATH"
        for d in os.environ.get("PATH", "").split(os.pathsep):
            cand = shutil.which("ffmpeg", path=d) if d else None
            if not cand or os.path.realpath(cand) in seen:
                continue
            seen.add(os.path.realpath(cand))
            try:
                found.append((version_of(cand), cand))
            except (OSError, RuntimeError, subprocess.TimeoutExpired):
                continue
        if not found:
            raise SystemExit("ffpin: no ffmpeg on PATH. Install one (winget install Gyan.FFmpeg, brew install ffmpeg, "
                             "or your package manager), or name it as \"ffmpeg\" in ~/.config/editbay/config.json.")
        # The first release at or above the preferred version, else the newest release. A build from master comes last:
        # one turned a -1.05 dBTP mix into +5.5 dBTP in AAC where 8.1.2 kept -1.0 (2026-12-26).
        releases = [f for f in found if f[0] is not None]
        order = [f for f in releases if f[0] >= floor] + sorted((f for f in releases if f[0] < floor), reverse=True)
        order += [f for f in found if f[0] is None]
        v, binary = next((f for f in order if works(f[1])), (None, None))
        if not binary:
            raise SystemExit("ffpin: every ffmpeg on PATH is a cut-down build without H.264, AAC or a loudness meter: "
                             + ", ".join(f[1] for f in found) + ". Install a full one (winget install Gyan.FFmpeg, brew install ffmpeg, "
                             "or your package manager), or name it as \"ffmpeg\" in ~/.config/editbay/config.json.")
    if v is not None and v < floor and "EDITBAY_FFPIN_NOTED" not in os.environ:
        os.environ["EDITBAY_FFPIN_NOTED"] = "1"
        print(f"ffpin: using ffmpeg {label(v)} at {binary}. {label(floor)} or newer keeps AAC true peaks about 0.7 dB "
              f"lower, so a loud mix needs less limiting.", file=sys.stderr)
    probe = os.environ.get("EDITBAY_FFPROBE") or shutil.which("ffprobe", path=os.path.dirname(binary))
    if not probe:
        raise SystemExit(f"ffpin: no ffprobe next to {binary}; set EDITBAY_FFPROBE")
    return binary, probe, v, how


FFMPEG, FFPROBE, VERSION, HOW = resolve()
os.environ["EDITBAY_FFMPEG"], os.environ["EDITBAY_FFPROBE"] = FFMPEG, FFPROBE
if os.environ.get("PATH", "").split(os.pathsep)[0] != os.path.dirname(FFMPEG):
    os.environ["PATH"] = os.path.dirname(FFMPEG) + os.pathsep + os.environ.get("PATH", "")


if __name__ == "__main__":
    if "--dir" in sys.argv[1:]:
        print(os.path.dirname(FFMPEG))
    else:
        print(f"ffmpeg  {FFMPEG}\nffprobe {FFPROBE}\nversion {label(VERSION)}\nchosen  {HOW}")
