"""Render a HyperFrames project so the result can be trusted, here or on a render host. Used by hf.py.

A render of OUT writes OUT.render.json beside it:
  {run_id, started, finished, project_hash, version, window, exit_code, output_sha256, ...}
The record of the render before it is deleted first, so a finished record always belongs to the run it names. While a
render runs, its process holds a lock file; when that lock is free and the record is unfinished, the render died.
On a render host the same code runs inside a folder of its own, so both sides read the same record.
"""
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

from uppercut_revisioned_file import write_json

import ffpin
import hf_project
import hf_version
from hf_host import HostAway, StillRendering, ask, clear_there, config, fetch_there, follow_there, host_entry, start_there
from hf_process import Lock, ask_to_stop, held, run_child, say
from hf_project import option_value, output_hash, project_dir, project_hash, take_flag, timing, without_project

HERE = os.path.dirname(os.path.abspath(__file__))
GRACE = 20  # seconds wait allows for a render that was started a moment ago to write its record
FOUR_K = {"4k", "landscape-4k", "portrait-4k", "uhd"}
FRAME_BYTES_PER_PIXEL = 0.125  # conservative HyperFrames temporary-frame estimate, calibrated against the 11.6 GB run
ESTIMATE_HEADROOM = 1.15


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


# ---- the record ----

def record_path(out):
    return os.path.abspath(out) + ".render.json"


def read_record(out):
    try:
        with open(record_path(out), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


# ---- one render ----

def render_window(project, args, cues, window, pad, beats):
    """(start, end) on the frame grid and inside the film, or None for all of it."""
    if not cues and not window:
        return None
    duration, fps = timing(project, args)
    if cues:
        start, end = hf_project.cue_window(project, [c.strip() for c in cues.split(",") if c.strip()], float(pad or 0.5), beats)
    else:
        try:
            start, end = map(hf_project.seconds, window.split("-" if "-" in window else ":"))
        except ValueError:
            raise SystemExit(f"hf.py: --window {window!r} should be START:END in seconds, e.g. 77.9:98.2 (or 1:17.9-1:38.2)") from None
    start, end = max(0.0, start), min(end, duration) if duration else end
    first, last = round(start * fps), round(end * fps)
    if last <= first:
        raise SystemExit(f"hf.py: the window {start:g} to {end:g} s holds no frame" + (f"; the film is {duration:g} s long" if duration else ""))
    return first / fps, last / fps


def disk_preflight(args, window, folder):
    """Return adjusted render args and a human-readable preflight of the disk the temporary frames go to."""
    resolution = (option_value(args, "--resolution") or "").lower()
    if resolution not in FOUR_K:
        return args, []
    dims = (2160, 3840) if "portrait" in resolution else (3840, 2160)
    project = project_dir(args)
    duration, fps = timing(project, args)
    if window:
        duration = window[1] - window[0]
    free = shutil.disk_usage(folder).free
    lines = [f"hf.py 4K disk preflight: project={project} resolution={dims[0]}x{dims[1]} free={free / 1024**3:.2f} GiB"]
    if duration is None:
        lines.append("hf.py 4K disk preflight: duration unavailable; cannot estimate temporary frames; use --workers 1")
        return args, lines
    frame_count = max(1, round(duration * fps))
    one_worker = frame_count * dims[0] * dims[1] * FRAME_BYTES_PER_PIXEL
    workers_value = option_value(args, "--workers", "-w")
    workers = 4 if not workers_value or workers_value.lower() == "auto" else int(workers_value)
    multi_worker = one_worker * max(workers, 1)
    threshold = multi_worker * ESTIMATE_HEADROOM
    lines.append(f"hf.py 4K disk preflight: {duration:g}s @ {fps:g} fps = {frame_count} frames; "
                 f"one-worker estimate={one_worker / 1024**3:.2f} GiB; multi-worker estimate="
                 f"{multi_worker / 1024**3:.2f} GiB ({workers} workers); headroom threshold={threshold / 1024**3:.2f} GiB")
    adjusted = list(args)
    if free < threshold and (not workers_value or workers_value.lower() == "auto"):
        adjusted += ["--workers", "1"]
        lines.append("hf.py 4K disk preflight: recommendation=--workers 1 (appended; multi-worker estimate is too close to free disk)")
    elif free < threshold and workers > 1:
        lines.append("hf.py 4K disk preflight: WARNING explicit worker count may exceed free disk; choose --workers 1")
    else:
        lines.append(f"hf.py 4K disk preflight: recommendation=--workers {workers}")
    if free < one_worker * ESTIMATE_HEADROOM:
        lines.append("hf.py 4K disk preflight: WARNING even the one-worker estimate is close to or above free disk")
    return adjusted, lines


def frame_count(path):
    out = subprocess.run([ffpin.FFPROBE, "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets",
                          "-of", "csv=p=0", path], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    return int(re.sub(r"\D", "", out) or 0)


def budget(project):
    """(folder with EDIT.md, full renders it allows or None, its render log), for a project inside an edit folder."""
    folder = project
    for _ in range(3):
        brief = os.path.join(folder, "EDIT.md")
        if os.path.isfile(brief):
            m = re.search(r"render budget[^\d\n]*(\d+)", hf_project.read(brief), re.I)
            log = os.path.join(folder, "qa", "renders.jsonl")
            done = [json.loads(line) for line in hf_project.read(log).splitlines() if line.strip()] if os.path.isfile(log) else []
            return folder, int(m[1]) if m else None, done
        folder = os.path.dirname(folder)
    return None, None, []


def render_kind(args, window):
    return "draft" if option_value(args, "--quality", "-q") == "draft" else "window" if window else "full"


def check_budget(project, kind):
    folder, allowed, done = budget(project)
    full = [r for r in done if r["kind"] == "full" and r["exit_code"] == 0]
    if kind == "full" and allowed is not None and len(full) >= allowed:
        minutes = sum(r["seconds"] for r in done) / 60
        raise SystemExit(f"hf.py: {len(full)} of {allowed} full renders in {os.path.join(folder, 'EDIT.md')} are used ({minutes:.1f} min of rendering). "
                         "Look at the change on its own: hf.py render --cue ID (or --window A:B) -o OUT. "
                         "For one more full render, raise the render budget in EDIT.md.")


def log_render(project, record, kind):
    folder, allowed, done = budget(project)
    if not folder:
        return
    os.makedirs(os.path.join(folder, "qa"), exist_ok=True)
    line = {"run_id": record["run_id"], "output": record["output"], "kind": kind, "seconds": record["seconds"],
            "exit_code": record["exit_code"], "finished": record["finished"]}
    with open(os.path.join(folder, "qa", "renders.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")
    done.append(line)
    full = sum(r["kind"] == "full" and r["exit_code"] == 0 for r in done)
    say(f"full renders used: {full}" + (f" of {allowed}" if allowed is not None else "") + f"; {sum(r['seconds'] for r in done) / 60:.1f} min of rendering so far")


def previous_name(out):
    stem, ext = os.path.splitext(out)
    return f"{stem}.previous{ext}"


def remove(path):
    shutil.rmtree(path) if os.path.isdir(path) and not os.path.islink(path) else os.path.exists(path) and os.remove(path)


def render(args, allow_paid=False, kind=None):
    """hf.py render: every path through here ends in a finished record, so wait always has an answer."""
    original = list(args)
    args, cues = take_flag(args, "--cue")
    args, window = take_flag(args, "--window")
    args, pad = take_flag(args, "--pad")
    args, beats = take_flag(args, "--beats")
    args, host = take_flag(args, "--host")
    project = project_dir(args)
    out = option_value(args, "--output", "-o")
    if not out:
        name = re.sub(r"[^\w.-]+", "-", cues or window or "full")
        out = os.path.join(project, "renders", f"{name}.{option_value(args, '--format') or 'mp4'}")
        args += ["-o", out]
    out = os.path.abspath(out)
    host = host or config(project).get("render_host") or "local"
    host = host if isinstance(host, str) else "local"
    old = read_record(out)
    if old and old["exit_code"] is None and held(old["lock"]):
        raise SystemExit(f"hf.py: a render of {out} is still running (since {old['started']}). Wait for it: hf.py wait {out}  "
                         f"or end it: hf.py stop {out}")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    run_id = os.environ.get("EDITBAY_HF_RUN_ID") or f"{time.strftime('%Y%m%dT%H%M%S', time.gmtime())}-{uuid.uuid4().hex[:8]}"
    lock = Lock(os.path.join(tempfile.gettempdir(), "editbay-hf", run_id + ".lock"))
    lock.take(patience=5)
    begun = time.monotonic()
    record = {"run_id": run_id, "started": now(), "finished": None, "project_hash": None, "version": hf_version.VERSION, "window": None,
              "exit_code": None, "output_sha256": None, "output": out, "project": project, "host": host, "args": original, "cwd": os.getcwd(),
              "ffmpeg": ffpin.label(ffpin.VERSION), "seconds": None, "error": None, "pid": os.getpid(), "lock": lock.path}
    write_json(record_path(out), record)  # before anything slow, so wait cannot take the old run's result for this one
    kept, moved = previous_name(out), False
    try:
        span = render_window(project, args, cues, window, pad, beats)
        record["window"] = list(span) if span else None
        start = option_value(args, "--composition", "-c") or "index.html"
        faults = hf_project.referenced_files(project, "index.html" if start == "." else start)[1]
        if faults:
            raise SystemExit("hf.py: the project names files that would be missing from the picture:\n"
                             + "\n".join(f"  {page}: {ref}: {problem}" for page, ref, problem in faults))
        kind = kind or render_kind(args, span)
        check_budget(project, kind)
        if span and hf_version.number(hf_version.VERSION) < (0, 8, 222):
            raise SystemExit(f"hf.py: HyperFrames {hf_version.VERSION} renders whole films only; unset EDITBAY_HF_VERSION to use the pinned version")
        record["project_hash"] = project_hash(project, out)
        write_json(record_path(out), record)
        moved = True
        if os.path.exists(out):
            remove(kept)
            os.replace(out, kept)
        if host == "local":
            code = render_here(args, out, project, span, allow_paid)
        else:
            code = render_there(args, out, project, span, host, record)
        if code == 0 and not os.path.exists(out):
            raise SystemExit("hf.py: the render ended without an error and wrote no file")
        if code == 0 and os.path.isfile(out) and not option_value(args, "--composition", "-c") and out.lower().endswith((".mp4", ".mov", ".webm")):
            duration, fps = timing(project, args)
            length = span[1] - span[0] if span else duration
            got = frame_count(out)
            if length and abs(got - round(length * fps)) > 1:
                raise SystemExit(f"hf.py: the render has {got} frames where the composition has {round(length * fps)}")
        record["exit_code"] = code
        if code == 0:
            record["output_sha256"] = output_hash(out)
    except StillRendering as exc:
        say(str(exc))
        return 255
    except KeyboardInterrupt:
        if record.get("detached"):
            say(f"the render goes on: hf.py wait {out}  or end it: hf.py stop {out}")
            return 255
        record["exit_code"], record["error"] = 130, "stopped"
    except SystemExit as exc:
        record["exit_code"] = exc.code if isinstance(exc.code, int) and exc.code else 1
        record["error"] = str(exc.code)
        print(exc.code, file=sys.stderr)
    except Exception as exc:
        record["exit_code"], record["error"] = 1, repr(exc)
        raise
    finally:
        if record["exit_code"] is not None:
            record["finished"], record["seconds"] = now(), round(time.monotonic() - begun, 1)
            if record["exit_code"] == 0:
                remove(kept)
            elif moved:
                remove(out)  # half a render, or one that failed its checks
        write_json(record_path(out), record)
        lock.release()
    if kind and record["project_hash"]:
        log_render(project, record, kind)
    if record["exit_code"] == 0:
        say(f"rendered {out} in {record['seconds']:.0f} s" + (f", {record['window'][0]:g} to {record['window'][1]:g} s of the film" if record["window"] else ""))
    else:
        say(f"the render failed (exit {record['exit_code']})" + (f"; the render before it is kept as {kept}" if os.path.exists(kept) else ""))
    return record["exit_code"]


def with_output(args, out, names=("-o", "--output")):
    """args with the output named as an absolute path."""
    for name in names:
        args, _ = take_flag(args, name)
    return [*args, "-o", out]


def render_here(args, out, project, span, allow_paid=False):
    problem = hf_version.node_problem()
    if problem:
        raise SystemExit("hf.py: " + problem)
    args = with_output(args, out)
    if "--best-effort" not in args and "--no-best-effort" not in args:
        args.append("--no-best-effort")  # a file that fails to load ends the render instead of leaving a hole
    args, progress = take_flag(args, "--progress", value=False)
    if not progress and not {"--quiet", "--debug"} & set(args):
        args.append("--quiet")  # 110 lines of progress become the warnings and the result
    outside = [f for f in hf_project.referenced_files(project)[0] if not hf_project.within(f, project)]
    if outside and hf_version.number(hf_version.VERSION) >= (0, 10):
        args.append("--include-outside-files")  # else a style sheet or script beside the project is a 404 and exit 0
    if span:
        args += ["--start", f"{span[0]:.6f}", "--end", f"{span[1]:.6f}"]
    entry = host_entry("local", project)
    root = os.path.expanduser(os.environ.get("EDITBAY_HF_TMP") or entry.get("tmp") or tempfile.gettempdir())
    os.makedirs(root, exist_ok=True)
    work = tempfile.mkdtemp(prefix="editbay-render-", dir=root)
    try:
        args, lines = disk_preflight(args, span, work)
        for line in lines:
            print(line, file=sys.stderr)
        # The CLI's frame cache grows with every render; in a folder of this run's own it goes when the run ends.
        env = cli_environment(allow_paid) | dict.fromkeys(("TMPDIR", "TEMP", "TMP"), work)
        if entry.get("nice") and hasattr(os, "nice"):
            os.nice(int(entry["nice"]))
        return run_child(hf_version.cli(*args), env)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def cli_environment(allow_paid=False):
    env, _ = hf_version.cli_env(allow_paid)
    for key, pinned in (("HYPERFRAMES_FFMPEG_PATH", ffpin.FFMPEG), ("HYPERFRAMES_FFPROBE_PATH", ffpin.FFPROBE)):
        if env.get(key) and os.path.realpath(env[key]) != os.path.realpath(pinned):
            say(f"{key} was {env[key]}; using the pinned {pinned} (tools/ffpin.py)")
        env[key] = pinned
    return env


# ---- a render on a host ----

def collect(entry, record, code):
    """Bring a finished host render back beside its record, checked against the sha256 the host took."""
    out = record["output"]
    if code == 0:
        folder = tempfile.mkdtemp(prefix=".render-", dir=os.path.dirname(out))
        try:
            fetch_there(entry, record["run_id"], folder)
            arrived = os.path.join(folder, "out", os.path.basename(out))
            theirs = read_record(arrived)
            record.update(ffmpeg=theirs and theirs.get("ffmpeg"))
            if not theirs or not os.path.exists(arrived) or output_hash(arrived) != theirs["output_sha256"]:
                raise StillRendering(f"the copy from {entry['ssh']} does not match the file it rendered; fetch it again: hf.py wait {out}")
            remove(out)
            os.replace(arrived, out)
        finally:
            shutil.rmtree(folder, ignore_errors=True)
    clear_there(entry, record["run_id"])
    return code


def render_there(args, out, project, span, host, record):
    entry = host_entry(host, project)
    if not entry.get("ssh"):
        raise SystemExit(f'hf.py: render_hosts.{host} needs "ssh": the alias or user@address ssh takes')
    args, variables = take_flag(args, "--variables-file")
    if variables:
        args += ["--variables", hf_project.read(variables)]
    args = without_project(with_output(args, "{out}/" + os.path.basename(out)), project)
    if span:
        args += ["--window", f"{span[0]:.6f}:{span[1]:.6f}"]
    try:
        start_there(entry, [args[0], "{project}", *args[1:], "--host", "local"], project, out, record["run_id"])
    except HostAway as exc:
        raise SystemExit(f"hf.py: {entry['ssh']} did not answer: {exc}") from exc
    record["detached"] = True  # from here the render no longer needs this process: wait can finish the job
    write_json(record_path(out), record)
    say(f"rendering on {entry['ssh']}, run {record['run_id']}. If this connection or command ends, the render goes on: hf.py wait {out}")
    return collect(entry, record, follow_there(entry, record["run_id"]))


def on_host(args, host):
    """hf.py check or snapshot on a render host: the same output and exit code as here."""
    project = project_dir(args)
    entry = host_entry(host, project)
    run_id = f"{time.strftime('%Y%m%dT%H%M%S', time.gmtime())}-{uuid.uuid4().hex[:8]}"
    folder = option_value(args, "--output", "-o", "--out", "--output-dir")
    if args[0] == "snapshot":
        folder = os.path.abspath(folder or os.path.join(project, "snapshots"))
        args = with_output(args, "{out}/snapshots", ("--output", "-o", "--out", "--output-dir"))
    args = without_project(args, project)
    start_there(entry, [args[0], "{project}", *args[1:]], project, None, run_id)
    code = follow_there(entry, run_id)
    work = tempfile.mkdtemp(prefix="editbay-hf-")
    try:
        fetch_there(entry, run_id, work)
        printed = os.path.join(work, "out", "stdout.txt")
        if os.path.isfile(printed):
            sys.stdout.write(hf_project.read(printed))
        if args[0] == "snapshot" and os.path.isdir(os.path.join(work, "out", "snapshots")):
            shutil.copytree(os.path.join(work, "out", "snapshots"), folder, dirs_exist_ok=True)
            say(f"frames are in {folder}")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    clear_there(entry, run_id)
    return code


def job(run):
    """On the host: run one job in its folder, and write done.json when it ends."""
    lock = Lock(os.path.join(run, "lock"))
    lock.take(patience=5)
    write_json(os.path.join(run, "job.pid.json"), {"pid": os.getpid()})
    with open(os.path.join(run, "job.json"), encoding="utf-8") as f:
        spec = json.load(f)
    if hasattr(os, "nice"):
        os.nice(int(spec["nice"]))
    places = {"{project}": os.path.join(run, *spec["project"].split("/")), "{out}": os.path.join(run, "out")}
    args = [next((a.replace(k, v) for k, v in places.items() if a.startswith(k)), a) for a in spec["args"]]
    env = dict(os.environ, EDITBAY_HF_VERSION=spec["version"], EDITBAY_HF_RUN_ID=spec["run_id"], TMPDIR=os.path.join(run, "tmp"),
               EDITBAY_HF_TMP=os.path.expanduser(spec["tmp"] or os.path.join(run, "tmp")))
    code = 125
    try:
        with open(os.path.join(run, "out", "stdout.txt"), "wb") as printed:
            code = run_child([sys.executable, os.path.join(HERE, "hf.py"), *args], env, cwd=run, stdout=printed)
    finally:
        write_json(os.path.join(run, "done.json"), {"exit_code": code, "finished": now()})
        lock.release()
    return code


# ---- after a render ----

def wait(out, timeout=None, grace=GRACE):
    """Block until the newest render of out ends, and return its exit code. 3: there is none. 124: timeout. 125: it died."""
    out = os.path.abspath(out)
    begun = time.monotonic()
    left_behind = None  # a finished run whose project has changed since: a newer render may be about to write its record
    while True:
        waited = time.monotonic() - begun
        if timeout is not None and waited >= timeout:
            say(f"{out} is still rendering after {timeout:g} s")
            return 124
        record = read_record(out)
        if record is None:
            if waited > grace:
                say(f"no render of {out} has been started: hf.py render PROJECT -o {out}")
                return 3
        elif record["exit_code"] is None:
            if not held(record["lock"]):
                again = read_record(out)
                if again and again["run_id"] == record["run_id"] and again["exit_code"] is None:
                    return take_over(again, None if timeout is None else timeout - waited)
        elif record["run_id"] != left_behind:
            if record["exit_code"]:
                changed = record["project_hash"] and project_hash(record["project"], out) != record["project_hash"]
                if not changed or waited > grace:
                    say(f"the render of {out} failed: {record['error'] or 'exit ' + str(record['exit_code'])}")
                    return record["exit_code"]
            else:
                fault = problem_with(out, record)
                if not fault:
                    return 0
                if waited > grace:
                    say(f"{fault}. Render it again: hf.py refresh {out}")
                    return 1
            left_behind = record["run_id"]
        elif waited > grace:
            left_behind = None  # nothing newer came: answer for the run that is there
        time.sleep(0.5)


def take_over(record, timeout=None):
    """The process that started this render is gone. A detached one goes on at its host; anything else is dead."""
    out = record["output"]
    if not record.get("detached"):
        say(f"the render of {out} died without finishing. Render it again: hf.py refresh {out}")
        return 125
    lock = Lock(record["lock"])
    lock.take(patience=5)
    entry = host_entry(record["host"], record["project"])
    try:
        code = follow_there(entry, record["run_id"], timeout)
        if code == 124:
            return code
        record["exit_code"] = collect(entry, record, code)
        record["error"] = None if code == 0 else f"the render on {entry['ssh']} ended with exit {code}"
        record["output_sha256"] = output_hash(out) if code == 0 else None
        record["finished"] = now()
        if code == 0:
            remove(previous_name(out))
        write_json(record_path(out), record)
        return code
    except StillRendering as exc:
        say(str(exc))
        return 255
    finally:
        lock.release()


def problem_with(out, record, need_pin=False):
    """Why a finished render cannot stand for its project as it is now, else None."""
    if not os.path.exists(out) or output_hash(out) != record["output_sha256"]:
        return f"{out} is not the file this run rendered"
    if os.path.isdir(record["project"]) and project_hash(record["project"], out) != record["project_hash"]:
        return f"{record['project']} has changed since {out} was rendered"
    if need_pin and record["version"] != hf_version.VERSION:
        return f"{out} was rendered with HyperFrames {record['version']}, and the pin is {hf_version.VERSION}"
    return None


def refresh(out, need_pin=True):
    """Make out a finished render of the project as it is now: wait for it, keep it, or render it again as before."""
    out = os.path.abspath(out)
    record = read_record(out)
    if record is None:
        say(f"no render of {out} has been started: hf.py render PROJECT -o {out}")
        return 3
    if record["exit_code"] is None:
        wait(out)
        record = read_record(out)
    fault = f"the last render of {out} failed" if record["exit_code"] != 0 else problem_with(out, record, need_pin)
    if not fault:
        say(f"{out} is current")
        return 0
    say(f"{fault}; rendering it again")
    return again(record)


def again(record, out=None, kind=None):
    here = os.getcwd()
    os.chdir(record["cwd"])
    try:
        return render(with_output(list(record["args"]), out or record["output"]), kind=kind)
    finally:
        os.chdir(here)


def stop(out):
    out = os.path.abspath(out)
    record = read_record(out)
    if record is None or record["exit_code"] is not None:
        say(f"no render of {out} is running")
        return 0
    if record.get("detached"):
        ask(host_entry(record["host"], record["project"]), {"op": "stop", "run_id": record["run_id"]})
        wait(out)
    elif held(record["lock"]):
        ask_to_stop(record["pid"])
        for _ in range(100):  # it ends the browser first, then writes its record
            if not held(record["lock"]):
                break
            time.sleep(0.1)
    record = read_record(out)
    if record["exit_code"] is None:
        record.update(exit_code=130, finished=now(), error="stopped")
        write_json(record_path(out), record)
    say(f"stopped the render of {out}")
    return 0


def picture_hashes(path):
    text = subprocess.run([ffpin.FFMPEG, "-nostdin", "-v", "error", "-i", path, "-map", "0:v:0", "-f", "framemd5", "-"], capture_output=True,
                          text=True, check=True, encoding="utf-8", errors="replace").stdout
    return [line.rsplit(",", 1)[1].strip() for line in text.splitlines() if line and not line.startswith("#")]


def ranges(numbers):
    """[4, 5, 6, 9] as [[4, 6], [9, 9]]."""
    found = []
    for n in numbers:
        if found and n == found[-1][1] + 1:
            found[-1][1] = n
        else:
            found.append([n, n])
    return found


def repeat(out):
    """Render the same thing once more and list the frames that differ: the noise any before-and-after compare has to allow for."""
    out = os.path.abspath(out)
    code = refresh(out)
    if code:
        return code
    record = read_record(out)
    stem, ext = os.path.splitext(out)
    second = f"{stem}.repeat{ext}"
    try:
        code = again(record, second, kind="repeat")
        if code:
            return code
        one, two = picture_hashes(out), picture_hashes(second)
        differing = ranges([i for i, (a, b) in enumerate(zip(one, two)) if a != b])
    finally:
        for path in (second, record_path(second)):
            remove(path)
    record["repeat"] = {"frames": len(one), "differing": differing}
    write_json(record_path(out), record)
    print(f"{out}: {len(one)} frames rendered twice, {sum(b - a + 1 for a, b in differing)} differ"
          + (": " + ", ".join(f"{a}-{b}" for a, b in differing[:20]) if differing else ""))
    return 1 if differing or len(one) != len(two) else 0
