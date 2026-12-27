#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["uppercut-revisioned-file", "uppercut-subprocess-runner>=1.1.1"]
# ///
"""Remove the background from several stills, shared between the machines you have.

Usage:
  cutout.py IMAGE... [--hosts NAME,NAME] [--out DIR] [--timeout 600]

Writes NAME-cut.png beside each image, or into DIR. The machines are "render_hosts" in the editbay config (tools/hf_host.py
shows it); "local" is this computer, and it does the work alone when no host is configured. Each machine takes the next image
as soon as it is free. One that fails is dropped, its image goes to another, and the run says why.

The model runs on the machine itself through the pinned HyperFrames, so no picture leaves your computers. A machine downloads
the model with its first image. An image goes to a host and comes back in one ssh connection, and nothing stays there.
Exit 0: every image is cut out. Exit 1: the images nobody could cut, by name.
"""
import argparse
from collections import deque
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

import hf_host
import hf_version
from output_path import output_path

HERE = Path(__file__).resolve().parent
PNG = b"\x89PNG"
# Runs under the host's Python: a JSON request and the image on standard input, the cut-out on standard output.
AGENT = r'''
import json, os, shutil, signal, subprocess, sys, tempfile
req = json.loads(sys.stdin.buffer.readline())
for name in ("SIGTERM", "SIGHUP"):
    if hasattr(signal, name):
        signal.signal(getattr(signal, name), lambda *_: sys.exit(1))
root = os.path.abspath(os.path.expanduser(req["root"]))
os.makedirs(root, exist_ok=True)
folder = tempfile.mkdtemp(prefix="cutout-", dir=root)
try:
    source, target = os.path.join(folder, "in" + req["suffix"]), os.path.join(folder, "out.png")
    with open(source, "wb") as f:
        shutil.copyfileobj(sys.stdin.buffer, f)
    env = {k: v for k, v in os.environ.items() if k not in req["without"]}
    env.update(req["env"])
    env["PATH"] = os.pathsep.join([os.path.expanduser(p) for p in req["path"]] + [env.get("PATH", "")])
    npx = shutil.which("npx", path=env["PATH"])
    if not npx:
        sys.exit("no npx on this host; add Node's folder to the host's \"path\" in the config")
    done = subprocess.run([*(["nice", "-n", str(req["nice"])] if shutil.which("nice") else []), npx, "--yes", req["package"],
                           "remove-background", source, "-o", target], cwd=folder, env=env, stdin=subprocess.DEVNULL,
                          stdout=sys.stderr, stderr=sys.stderr)
    if done.returncode:
        sys.exit(done.returncode)
    with open(target, "rb") as f:
        shutil.copyfileobj(f, sys.stdout.buffer)
finally:
    shutil.rmtree(folder, ignore_errors=True)
'''


def cut_here(image, target, timeout):
    done = subprocess.run([sys.executable, str(HERE / "hf.py"), "remove-background", str(image), "-o", str(target)],
                          capture_output=True, timeout=timeout)
    if done.returncode or not target.is_file():
        raise RuntimeError(f"exit {done.returncode}: {(done.stderr or done.stdout).decode('utf-8', 'replace').strip()[-600:]}")


def cut_there(entry, image, target, timeout):
    request = {"root": entry.get("work_root", "~/editbay-renders"), "path": entry.get("path", []), "nice": entry.get("nice", 10),
               "env": {**hf_version.QUIET, **entry.get("env", {})}, "without": hf_version.PAID_KEYS, "suffix": image.suffix.lower(),
               "package": f"hyperframes@{hf_version.VERSION}"}
    done = subprocess.run(hf_host.ssh_command(entry), capture_output=True, timeout=timeout,
                          input=ascii(AGENT).encode() + b"\n" + json.dumps(request).encode() + b"\n" + image.read_bytes())
    if done.returncode or not done.stdout.startswith(PNG):
        raise RuntimeError(f"exit {done.returncode}: {done.stderr.decode('utf-8', 'replace').strip()[-600:]}")
    target.write_bytes(done.stdout)


def worker(host, todo, alive, cut):
    """Take images until none are left. On a failure, put the image back and drop this machine."""
    while True:
        try:
            image = todo.popleft()
        except IndexError:
            return
        try:
            print(f"{cut(host, image)}  ({host})", flush=True)
        except (RuntimeError, subprocess.TimeoutExpired, OSError) as error:
            print(f"{host} dropped: {error}", file=sys.stderr, flush=True)
            alive.discard(host)
            todo.append(image)
            return


def share_out(images, hosts, cut):
    """Cut every image, in rounds while any machine still works. Returns the images nobody could cut."""
    todo, alive = deque(images), set(hosts)
    while todo and alive:
        threads = [threading.Thread(target=worker, args=(h, todo, alive, cut)) for h in hosts if h in alive]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    return list(todo)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("images", nargs="+", type=Path)
    ap.add_argument("--hosts", help='names from "render_hosts", or local; default: every host with an ssh alias, else local')
    ap.add_argument("--out", type=output_path, help="a folder for the cut-outs (default: beside each image)")
    ap.add_argument("--timeout", type=float, default=600, help="seconds one image may take, a first model download included")
    a = ap.parse_args()
    missing = [str(i) for i in a.images if not i.is_file()]
    if missing:
        sys.exit("cutout: no such image: " + ", ".join(missing))
    configured = hf_host.config(os.getcwd()).get("render_hosts") or {}
    hosts = [h.strip() for h in a.hosts.split(",") if h.strip()] if a.hosts else [h for h, e in configured.items() if e.get("ssh")] or ["local"]
    entries = {h: hf_host.host_entry(h, os.getcwd()) for h in hosts}
    targets = {i: (Path(a.out) if a.out else i.parent) / f"{i.stem}-cut.png" for i in a.images}
    if len(set(targets.values())) < len(targets):
        sys.exit("cutout: two images would write the same file; give them different names or leave --out off")
    if a.out:
        Path(a.out).mkdir(parents=True, exist_ok=True)

    def cut(host, image):
        if host == "local":
            cut_here(image, targets[image], a.timeout)
        else:
            cut_there(entries[host], image, targets[image], a.timeout)
        return targets[image]

    left = share_out(a.images, hosts, cut)
    if left:
        sys.exit(f"cutout: not cut out: {', '.join(map(str, left))}. Each machine's own message is above; run this again on another with --hosts")


if __name__ == "__main__":
    main()
