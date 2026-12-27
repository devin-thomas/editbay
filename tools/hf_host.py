"""Run hf.py on a render host over ssh: copy the project, start the job detached, follow it, copy the result back.

Every step is one ssh call that runs AGENT under the host's Python: a JSON request on standard input, a JSON answer (and
for fetch, a tar stream) back. Files go into a store by content, so a second render copies only what changed, and each
run gets a folder of links to them, so an edit here never reaches a render that is under way. The hosts are the user's
own, from "render_hosts" in ~/.config/editbay/config.json:
  "render_host": "studio",
  "render_hosts": {"studio": {"ssh": "<ssh alias>", "work_root": "~/editbay-renders", "python": "python3",
                              "path": ["/opt/homebrew/bin"], "env": {}, "tmp": "/Volumes/Big/tmp", "nice": 10},
                   "local": {"tmp": "D:/render-tmp"}}
Only "ssh" is needed. A host is macOS or Linux with Python 3.10, Node and ffmpeg.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time

import hf_project
import hf_version
from hf_process import say

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = ("hf.py", "hf_host.py", "hf_process.py", "hf_project.py", "hf_render.py", "hf_version.py", "ffpin.py", "editbay_config.py")  # what a host needs
RETRY = 15  # seconds between tries while a host is away
PACKAGES = ("uppercut_subprocess_runner", "uppercut_revisioned_file")  # copied too, so the host needs no package manager
UNREACHABLE = 1800  # seconds a host may be away before wait gives up; the render goes on without us


def config(project=None):
    """~/.config/editbay/config.json with <project>/editbay.json over it."""
    merged = {}
    paths = [os.path.expanduser(os.environ.get("EDITBAY_CONFIG", "~/.config/editbay/config.json"))]
    if project:
        paths += [os.path.join(os.path.dirname(project), "editbay.json"), os.path.join(project, "editbay.json")]
    for path in paths:
        try:
            with open(path, encoding="utf-8") as f:
                merged.update(json.load(f))
        except FileNotFoundError:
            pass
        except ValueError as exc:
            raise SystemExit(f"hf.py: {path} is not valid JSON: {exc}") from exc
    return merged


def host_entry(name, project=None):
    """The render_hosts entry for a name; "local" is this machine and may set tmp and nice."""
    hosts = config(project).get("render_hosts") or {}
    entry = hosts.get(name)
    if entry is None and name != "local":
        path = os.environ.get("EDITBAY_CONFIG", "~/.config/editbay/config.json")
        raise SystemExit(f'hf.py: no render host "{name}" in {path}. Add it: "render_hosts": {{"{name}": {{"ssh": "<ssh alias>", '
                         f'"work_root": "~/editbay-renders"}}}}. Configured: {", ".join(hosts) or "none"}')
    return entry or {}


class StillRendering(Exception):
    """The host has the render and this process cannot follow it; the record stays open for wait to finish."""


BOOT = "import sys;exec(eval(sys.stdin.buffer.readline()))"
AGENT = r'''
import hashlib, json, os, shutil, subprocess, sys, tarfile, time
req = json.loads(sys.stdin.buffer.readline())
root = os.path.abspath(os.path.expanduser(req["root"]))
store, run = os.path.join(root, "files"), os.path.join(root, "runs", req.get("run_id") or "none")
os.environ["PATH"] = os.pathsep.join([os.path.expanduser(p) for p in req.get("path", [])] + [os.environ.get("PATH", "")])
os.environ.update(req.get("env", {}))
answer = lambda **kw: (print(json.dumps(kw)), sys.stdout.flush())

def blob(digest):
    return os.path.join(store, digest)

def read(name):
    try:
        with open(os.path.join(run, name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None

def state():
    if not os.path.isdir(run):
        return "gone"
    if read("done.json"):
        return "finished"
    sys.path.insert(0, os.path.join(run, "tools"))
    import hf_process
    return "running" if hf_process.held(os.path.join(run, "lock")) else "finished" if read("done.json") else "died"

if req["op"] == "missing":
    os.makedirs(store, exist_ok=True)
    old = time.time() - 7 * 86400
    for name in os.listdir(store):
        if name in req["files"]:
            os.utime(blob(name))
        elif os.path.getmtime(blob(name)) < old:
            os.remove(blob(name))
    answer(missing=[d for d in req["files"] if not os.path.isfile(blob(d))], free_gb=round(shutil.disk_usage(root).free / 1e9, 1))
elif req["op"] == "start":
    if not read("job.json"):  # else an earlier try started it before the connection went
        with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as tar:
            for member in tar:
                part, h = blob(member.name) + ".part" + str(os.getpid()), hashlib.sha256()
                source = tar.extractfile(member)
                with open(part, "wb") as f:
                    while True:
                        block = source.read(1 << 20)
                        if not block:
                            break
                        h.update(block)
                        f.write(block)
                if h.hexdigest() != member.name:
                    os.remove(part)
                    sys.exit("a file changed on its way to the host")
                os.replace(part, blob(member.name))
        for name, digest in req["place"].items():
            target = os.path.join(run, *name.split("/"))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            try:
                os.link(blob(digest), target)
            except OSError:
                shutil.copyfile(blob(digest), target)
        for name in ("out", "tmp"):
            os.makedirs(os.path.join(run, name), exist_ok=True)
        with open(os.path.join(run, "job.json"), "w", encoding="utf-8") as f:
            json.dump(req["job"], f)
        log = open(os.path.join(run, "log.txt"), "wb")
        child = subprocess.Popen([sys.executable, os.path.join(run, "tools", "hf.py"), "_job", run], stdin=subprocess.DEVNULL, stdout=log,
                                 stderr=subprocess.STDOUT, start_new_session=True, cwd=run)
        until = time.time() + 20
        while state() == "died" and child.poll() is None and time.time() < until:
            time.sleep(0.1)
    with open(os.path.join(run, "log.txt"), encoding="utf-8", errors="replace") as f:
        answer(state=state(), log=f.read()[-2000:])
elif req["op"] == "wait":
    until = time.time() + req["patience"]
    while state() == "running" and time.time() < until:
        time.sleep(0.5)
    found = state()
    text = ""
    if found != "gone":
        with open(os.path.join(run, "log.txt"), "rb") as f:
            f.seek(req["read"])
            text = f.read(1 << 20).decode("utf-8", "replace")
            read_to = f.tell()
    answer(state=found, done=read("done.json"), log=text, read=read_to if found != "gone" else 0)
elif req["op"] == "fetch":
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as tar:
        tar.add(os.path.join(run, "out"), arcname="out")
elif req["op"] == "stop":
    sys.path.insert(0, os.path.join(run, "tools"))
    if state() == "running":
        import hf_process
        hf_process.ask_to_stop(read("job.pid.json")["pid"])
        for _ in range(150):
            if state() != "running":
                break
            time.sleep(0.1)
    answer(state=state())
elif req["op"] == "remove":
    shutil.rmtree(run, ignore_errors=True)
    answer(state="gone" if not os.path.isdir(run) else "kept")
'''


class HostAway(Exception):
    pass


def ssh_command(entry):
    """The command that runs BOOT under the host's Python."""
    python = entry.get("python", "python3")
    return [shutil.which("ssh") or "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4",
            entry["ssh"], f'{python} -c "{BOOT}"']


def ask(entry, request, send=None, receive=None):
    """One request to the host. send(stream) writes a payload after it; receive(stream) reads a payload instead of JSON."""
    request = {"root": entry.get("work_root", "~/editbay-renders"), "path": entry.get("path", []), "env": entry.get("env", {}), **request}
    proc = subprocess.Popen(ssh_command(entry), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        proc.stdin.write(ascii(AGENT).encode() + b"\n" + json.dumps(request).encode() + b"\n")
        if send:
            send(proc.stdin)
        proc.stdin.close()
    except OSError:
        pass  # the exit status below says why
    result = receive(proc.stdout) if receive else proc.stdout.read()
    err = proc.stderr.read().decode("utf-8", "replace").strip()
    code = proc.wait()
    if code >= 255 or code < 0:  # 255 is ssh's own failure; the others mean ssh itself was ended
        raise HostAway(err or f"ssh ended with {code}")
    if code:
        raise SystemExit(f"hf.py: the render host answered: {err or f'exit {code}'}")
    return result if receive else json.loads(result.decode("utf-8").strip().splitlines()[-1])


def shipment(project, out):
    """({place on the host: digest}, {digest: local file}, folder of the project inside the run)."""
    files = hf_project.project_files(project, out)
    try:
        top = os.path.commonpath([project, *files])
    except ValueError as exc:
        away = [f for f in files if os.path.splitdrive(f)[0].lower() != os.path.splitdrive(project)[0].lower()]
        raise SystemExit(f"hf.py: copy these files into the project, they are on another drive: {', '.join(away)}") from exc
    place, source = {}, {}
    for path in files:
        digest = hf_project.file_hash(path)
        place["project/" + os.path.relpath(path, top).replace(os.sep, "/")] = digest
        source[digest] = path
    tools = {name: os.path.join(HERE, name) for name in TOOLS}
    for package in PACKAGES:
        folder = importlib.util.find_spec(package).submodule_search_locations[0]
        tools |= {f"{package}/{name}": os.path.join(folder, name) for name in os.listdir(folder) if name.endswith(".py")}
    for name, path in tools.items():
        digest = hf_project.file_hash(path)
        place["tools/" + name] = digest
        source[digest] = path
    inside = os.path.relpath(project, top).replace(os.sep, "/")
    return place, source, "project" if inside == "." else "project/" + inside


def start_there(entry, args, project, out, run_id):
    """Copy what the host lacks and start `hf.py ARGS` there, detached. {project} and {out} in args become the host's folders."""
    place, source, inside = shipment(project, out)
    digests = sorted(set(place.values()))
    answer = ask(entry, {"op": "missing", "files": digests})
    size = sum(os.path.getsize(source[d]) for d in answer["missing"])
    say(f"copying {len(answer['missing'])} of {len(digests)} files ({size / 1e6:.1f} MB) to {entry['ssh']}, {answer['free_gb']} GB free there")

    def send(stream):
        with tarfile.open(fileobj=stream, mode="w|", dereference=True) as tar:
            for digest in answer["missing"]:
                tar.add(source[digest], arcname=digest, recursive=False)
    job = {"args": args, "project": inside, "version": hf_version.VERSION, "nice": entry.get("nice", 10), "tmp": entry.get("tmp"), "run_id": run_id}
    for attempt in range(5):
        try:
            started = ask(entry, {"op": "start", "run_id": run_id, "place": place, "job": job}, send=send)
            break
        except HostAway as exc:
            if attempt == 4:
                raise
            say(f"{entry['ssh']} stopped answering ({exc}); trying again")
            time.sleep(RETRY)
    if started["state"] == "died":
        raise SystemExit(f"hf.py: the job on {entry['ssh']} ended before it began:\n{started['log'].strip()}")


def follow_there(entry, run_id, timeout=None):
    """Wait for a run on the host, passing its log on. Its exit code; 124 when timeout comes first. Outlives a lost connection."""
    begun = time.monotonic()
    position, away_since = 0, None
    while True:
        left = None if timeout is None else timeout - (time.monotonic() - begun)
        if left is not None and left <= 0:
            return 124
        try:
            answer = ask(entry, {"op": "wait", "run_id": run_id, "patience": min(50, left) if left is not None else 50, "read": position})
        except HostAway as exc:
            away_since = away_since or time.monotonic()
            if time.monotonic() - away_since > UNREACHABLE:
                raise StillRendering(f"{entry['ssh']} has not answered for {UNREACHABLE // 60} minutes ({exc}). The render goes on without "
                                 "this connection; run hf.py wait on the same output once the host is back.") from exc
            say(f"{entry['ssh']} is not answering ({exc}); trying again")
            time.sleep(RETRY)
            continue
        away_since = None
        position = answer["read"]
        if answer["log"]:
            sys.stderr.write(answer["log"])
            sys.stderr.flush()
        if answer["state"] == "finished":
            return answer["done"]["exit_code"]
        if answer["state"] in ("died", "gone"):
            say(f"the run on {entry['ssh']} " + ("ended without finishing" if answer["state"] == "died" else "is no longer there"))
            return 125


def fetch_there(entry, run_id, folder):
    """Copy the run's out/ folder into folder."""
    def receive(stream):
        with tarfile.open(fileobj=stream, mode="r|") as tar:
            for member in tar:
                parts = member.name.split("/")
                if ".." in parts or member.name.startswith("/") or not (member.isfile() or member.isdir()):
                    raise SystemExit(f"hf.py: the render host sent an unexpected entry: {member.name}")
                target = os.path.join(folder, *parts)
                if member.isdir():
                    os.makedirs(target, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with open(target, "wb") as f:
                    shutil.copyfileobj(tar.extractfile(member), f, 1 << 20)
    for attempt in range(5):
        try:
            return ask(entry, {"op": "fetch", "run_id": run_id}, receive=receive)
        except (HostAway, tarfile.TarError) as exc:
            say(f"the copy back stopped ({exc}); trying again")
            time.sleep(3 * attempt)
    raise StillRendering(f"the render is finished on {entry['ssh']} and could not be copied back; run hf.py wait on the same output again")


def clear_there(entry, run_id):
    try:
        ask(entry, {"op": "remove", "run_id": run_id})
    except HostAway as exc:
        say(f"the run's folder is still on {entry['ssh']} ({exc}); remove {entry.get('work_root', '~/editbay-renders')}/runs/{run_id} there")
