#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["uppercut-subprocess-runner>=1.1.1", "uppercut-revisioned-file>=1.0.0"]
# ///
"""Run the HyperFrames CLI at editbay's pinned version, and make a finished render one you can trust.

  hf.py check hf/ --json --at-transitions [--check-timeout 180] [--host NAME]
  hf.py snapshot hf/ --at 1.2,4.8 [--host NAME]       (--review: every beat, every cut, and a phone-size sheet)
  hf.py render hf/ -o renders/review.mp4 --quality high                      the whole film
  hf.py render hf/ -o renders/note-3.mp4 --cue C07 [--pad 0.5]               one cue, or C07,C08, with 0.5 s around it
  hf.py render hf/ -o renders/note-3.mp4 --window 77.9:98.2                  these seconds, with their audio
  hf.py render hf/ -o renders/review.mp4 --host NAME                         on a render host from the config
  hf.py wait OUT [--timeout S]     block until the newest render of OUT ends; returns its exit code
  hf.py refresh OUT [OUT ...]      keep a render that is current, render it again when anything has changed or it is cut short
  hf.py repeat OUT                 render it once more and list the frames that differ (exit 1 when any do)
  hf.py stop OUT                   end a render and every browser it started, here or on its host
  hf.py tts "A line." --voice af_heart --output line.wav      the draft voice; its first run installs it in its own folder
  hf.py ANYTHING ELSE ...          goes to the CLI: lint, history, timeline, diff, measure, skills update, ...
  hf.py --dry-run COMMAND ...      print the command and the keys taken out of its environment

render: start it in the background and use one wait. It writes OUT.render.json {run_id, started, finished, project_hash,
  version, window, exit_code, output_sha256, ...}; wait and refresh trust only a record whose project hash and file hash
  still match, so an earlier run's result never passes for this one. Before the first frame it resolves every src, href,
  poster, url() and mounted page to a file and exits 1 naming each one that is missing. A file that fails to load during
  the render fails it (--no-best-effort). Frames and caches go to a folder of the run's own that is removed afterwards
  ("render_hosts": {"local": {"tmp": ...}} moves it to another disk). --cue takes its time from index.html, else from
  beats.resolved.json beside the project. --progress shows the CLI's progress lines. At 4K it prints a disk estimate and
  adds --workers 1 when auto workers do not fit. In a folder with EDIT.md each render is logged in qa/renders.jsonl, and
  full renders stop at that file's "Render budget: N"; drafts and windows do not count.
--host: copies what the host lacks, renders there detached, and copies the file back checked by sha256. A lost connection
  or a closed terminal does not end it: hf.py wait OUT picks it up. tools/hf_host.py shows the config.
Keys: every paid-service key is taken out of the environment, so no command can bill or send a frame to a vision API
  (0.8.79 sent frames to Gemini from snapshot and check --snapshots whenever a key was set). --allow-paid keeps them, with
  the creator's approval and an estimate in HUMAN_QUEUE.md. Telemetry is off, which also makes feedback and events send
  nothing. share, publish, cloud and feedback --file-issue send the project away: they run with --allow-upload, after
  the creator's approval.
Version: tools/hf_version.py, or EDITBAY_HF_VERSION for one run. ffmpeg: the pinned pair of tools/ffpin.py.
Exit code: the CLI's own. wait: 3 no render, 124 still running at --timeout, 125 the render died. A check that prints
  nothing for --check-timeout seconds (180) is stopped: exit 124 and PENDING JSON. One that keeps reporting runs on: a
  busy 42 s composition takes 4 minutes.

check also runs editbay's own rules, which the CLI's check passes; with --json they are the "editbay" section, and any
error makes the check fail:
  - frame-grid: a data-start or start + data-duration more than 0.001 frames off the root's data-fps grid. The
    renderer snaps clip edges only that close, so 94.967 (frame 5698 at 60 fps is 94.96667) opened a cutaway on one
    black frame. Write k/fps with 6 decimals (hf_scaffold.py does).
  - seek-visibility: a timeline script sets visibility or autoAlpha. The runtime manages visibility on timed clips
    itself; GSAP visibility toggles left HUD counters hidden after backward seeks. Hide with opacity fromTo pairs
    (immediateRender: false).
  - negative-position: a timeline call at a negative time. GSAP moves every other tween later to make room: with one at
    -0.6, a box due at x 252 at 1.5 s had not moved, and the CLI's check passed it.
  - missing-asset: a file named in the page, its styles or the pages it mounts does not exist, or differs in capitals.
  - font-mapping: the compiler's "No deterministic font mapping" warning, which check leaves on stderr. The family is
    not embedded, so each machine renders its own fallback ('ui-monospace, monospace' never became JetBrains Mono).
"""
import json
import os
import shlex
import subprocess
import sys
import threading
import time

from uppercut_subprocess_runner import run

import hf_render
from hf_project import editbay_lint, option_value, project_dir, take_flag
from hf_version import cli, cli_env, draft_voice_python, node_problem

UPLOADS = ("share", "publish", "cloud", "lambda", "cloudrun")  # send the project or its video to a service


def phase_from(output):
    phases = []
    for line in output.splitlines():
        lower = line.lower()
        for phase in ("lint", "runtime", "layout", "contrast", "motion", "browser"):
            if phase in lower:
                phases.append(phase)
    return phases[-1] if phases else "browser-child"


def child_command(output):
    for line in reversed(output.splitlines()):
        line = line.strip()
        lower = line.lower()
        if line and any(token in lower for token in ("node", "playwright", "chrom", "browser")):
            return line
    return "unknown child command (see child_output_tail)"


def timeout_seconds(args):
    value = option_value(args, "--check-timeout") or os.environ.get("EDITBAY_HF_CHECK_TIMEOUT", "180")
    try:
        result = float(value)
    except ValueError as exc:
        raise SystemExit(f"hf.py: invalid check timeout {value!r}; use seconds") from exc
    if result <= 0:
        raise SystemExit("hf.py: --check-timeout must be greater than zero")
    return result


def run_check(cmd, env, args):
    timeout = timeout_seconds(args)
    heard, quiet, ended = [time.monotonic()], threading.Event(), threading.Event()

    def listen(stream, chunk):
        heard[0] = time.monotonic()
        if stream == "stderr":      # its progress, as it comes
            sys.stderr.write(chunk.decode("utf-8", "replace"))
            sys.stderr.flush()

    def watch():
        while not ended.wait(0.2):
            if time.monotonic() - heard[0] > timeout:
                quiet.set()
                return

    threading.Thread(target=watch, daemon=True).start()
    try:
        done = run(cmd, env=env, cancel=quiet, on_output=listen, max_output=None)
    finally:
        ended.set()
    out, err = done.stdout_text, done.stderr_text
    if quiet.is_set() and done.stop_reason == "cancelled":
        combined = (out + "\n" + err).strip()
        payload = {"ok": False, "status": "PENDING", "phase": phase_from(combined),
                   "command": cmd, "timeout_s": timeout,
                   "child_command": child_command(combined),
                   "detail": f"HyperFrames check printed nothing for {timeout:g} s and was stopped; fix the phase named here and run it again",
                   "child_output_tail": combined[-2000:]}
        print(json.dumps(payload))
        print(f"hf.py: check went quiet for {timeout:g}s; phase={payload['phase']}; child={payload['child_command']}", file=sys.stderr)
        return 124
    lint = editbay_lint(project_dir(args), err)
    try:
        payload = json.loads(out) if "--json" in args else None
    except json.JSONDecodeError:
        payload = None
    if isinstance(payload, dict):
        payload["editbay"] = lint
        payload["ok"] = bool(payload.get("ok")) and lint["ok"]
        print(json.dumps(payload))
    else:
        sys.stdout.write(out)
        for f in lint["findings"]:
            print(f"editbay {f['severity']}: {f['code']} ({f['file']}): {f['message']}", file=sys.stderr)
    return done.exit_code or (0 if lint["ok"] else 1)


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    args, allow_paid = take_flag(args, "--allow-paid", value=False)
    args, allow_upload = take_flag(args, "--allow-upload", value=False)
    args, dry = take_flag(args, "--dry-run", value=False)
    args, check_timeout = take_flag(args, "--check-timeout")
    if check_timeout is not None:
        os.environ["EDITBAY_HF_CHECK_TIMEOUT"] = check_timeout
    command = args[0]
    if command == "_job":  # on a render host
        return hf_render.job(args[1])
    if command in ("wait", "refresh", "repeat", "stop"):
        args, timeout = take_flag(args, "--timeout")
        if len(args) < 2:
            raise SystemExit(f"hf.py: {command} needs the output of a render: hf.py {command} OUT")
        if command == "wait":
            codes = [hf_render.wait(out, float(timeout) if timeout else None) for out in args[1:]]
        else:
            codes = [getattr(hf_render, command)(out) for out in args[1:]]
        return next((c for c in codes if c), 0)
    if (command in UPLOADS or command == "feedback" and "--file-issue" in args) and not allow_upload:
        raise SystemExit(f"hf.py: {command} sends the project to a service outside this machine. With the creator's approval: "
                         f"hf.py --allow-upload {shlex.join(args)}")
    if command == "snapshot" and "--describe" not in args and not allow_paid:
        args += ["--describe", "false"]
    if dry:
        _, removed = cli_env(allow_paid)
        env = hf_render.cli_environment(allow_paid)
        print(shlex.join(cli(*args)))
        print("removed from env:", ", ".join(removed) or "none (no paid keys set)")
        print("ffmpeg:", env["HYPERFRAMES_FFMPEG_PATH"])
        return 0
    if allow_paid:
        print("hf.py: --allow-paid keeps paid-service keys; this run may call paid APIs", file=sys.stderr)
    if command == "render" and not {"--help", "-h"} & set(args):
        return hf_render.render(args, allow_paid)
    if command in ("check", "snapshot"):
        args, host = take_flag(args, "--host")
        if host and host != "local":
            return hf_render.on_host(args, host)
    problem = node_problem()
    if problem:
        raise SystemExit("hf.py: " + problem)
    env = hf_render.cli_environment(allow_paid)
    if command == "tts" and not {"--help", "-h", "--list"} & set(args):
        env["HYPERFRAMES_PYTHON"] = draft_voice_python()
    if command == "check":
        return run_check(cli(*args), env, args)
    return subprocess.run(cli(*args), env=env).returncode


if __name__ == "__main__":
    sys.exit(main())
