#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Make size-capped copies of deliverables and send them where the config says, smallest first, checking each arrived.

Usage:
  share.py --manifest deliver/manifest.json [--to NAME ...]     send to the config's delivery.destinations (all by default)
  share.py FILE [FILE ...] --to NAME                            send these files
  share.py FILE --max-mb 30 [--out DIR]                         only make the copy that fits under 30 MB
  share.py FILE --preset preview|social|full                    preview = 30 MB, social = 500 MB, full = as it is
A copy over its cap is re-encoded at a two-pass bitrate computed from the duration, verified in bytes, and named
`<name>.preview-<cap>mb.mp4`: it is a preview, and the master stays as it was. 1 MB is 1,000,000 bytes, so a file
under the cap is under it in MiB too.

Destinations (editbay.json or ~/.config/editbay/config.json):
  "delivery": {"destinations": {
     "phone":   {"type": "taildrop", "device": "my-phone", "max_mb": 500, "variants": ["review", "vertical"]},
     "archive": {"type": "rclone", "remote": "drive:editbay", "link": true, "number": true},
     "desk":    {"type": "folder", "path": "~/editbay-share", "max_mb": 30}},
   "notify": ["python", "send_message.py"]}
`variants` limits a destination to those manifest variants (masters to the archive only). `number` keeps one flat
folder of NN_name files, continuing the numbering already there. `notify` receives the list of what arrived on stdin.
The far side is checked: a folder by size, an rclone remote by the size it lists, a Tailscale device by being online
before the send and accepting every byte. Exit 1 when any file failed to arrive, with one line naming each.
"""
import argparse, hashlib, json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

import editbay_config
from ffpin import FFMPEG, FFPROBE
from output_path import output_path

MB = 1_000_000
PRESETS = {"preview": 30, "social": 500, "full": None}
VIDEO = (".mp4", ".mov", ".webm", ".mkv", ".m4v")


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def load_config(path=None, project=None):
    """(settings, the file to hand on as --config): the user's, then editbay.json of the project or this folder, then --config."""
    return editbay_config.load(path, project, ".")


def place(src, dst):
    """Put a copy of src at dst without ever writing through a link or over an earlier delivery.

    The bytes land in a new file that replaces the name, so whatever a symlink or hard link at dst pointed to keeps its
    contents. An earlier regular file with different contents is kept as <name>.prevN<ext>; its path is returned.
    """
    src, dst = os.path.abspath(src), os.path.abspath(dst)
    kept = None
    if os.path.exists(dst) and not os.path.islink(dst):
        if os.path.samefile(src, dst) or sha256(src) == sha256(dst):
            return None
        stem, ext = os.path.splitext(dst)
        n = 1
        while os.path.lexists(f"{stem}.prev{n}{ext}"):
            n += 1
        kept = f"{stem}.prev{n}{ext}"
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(dst), suffix=".part")
    os.close(fd)
    try:
        shutil.copy2(src, tmp)
        if kept:
            os.replace(dst, kept)
        os.replace(tmp, dst)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return kept


def probe(path):
    r = subprocess.run([FFPROBE, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise SystemExit(f"editbay: ffprobe cannot read {path}: {r.stderr.strip()}")
    return json.loads(r.stdout)


def encode_capped(src, dst, max_bytes):
    """Two-pass H.264 copy of src at most max_bytes long, scaled down when the bitrate is low. Returns the commands."""
    info = probe(src)
    duration = float(info["format"]["duration"])
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    has_audio = any(s["codec_type"] == "audio" for s in info["streams"])
    total = max_bytes * 8 * 0.94 / duration  # 6% for the container and rate-control overshoot
    for _ in range(3):
        audio = min(128_000, max(48_000, total * 0.15)) if has_audio else 0
        rate = int(total - audio)
        if rate < 40_000:
            raise SystemExit(f"share: {os.path.basename(src)} is {duration:.0f} s; {max_bytes / MB:g} MB leaves "
                             f"{max(rate, 0) // 1000} kbit/s for the picture. Use --max-mb {int(duration * 0.012) + 1} or more.")
        side = 3840 if rate >= 12_000_000 else 1920 if rate >= 2_500_000 else 1280 if rate >= 900_000 else 854 if rate >= 350_000 else 640
        long_side = max(video["width"], video["height"])
        scale = [] if long_side <= side else [
            "-vf", f"scale={side}:-2:flags=lanczos" if video["width"] >= video["height"] else f"scale=-2:{side}:flags=lanczos"]
        with tempfile.TemporaryDirectory() as tmp:
            base = [FFMPEG, "-nostdin", "-v", "error", "-y", "-i", str(src), *scale, "-c:v", "libx264", "-preset", "medium",
                    "-pix_fmt", "yuv420p", "-b:v", str(rate), "-passlogfile:v", os.path.join(tmp, "pass")]
            # ":v" matters: a current ffmpeg gives a bare -pass to the audio stream too, which then fails on its log
            first = base + ["-pass:v", "1", "-an", "-f", "null", os.devnull]
            out = os.path.join(tmp, "out.mp4")
            second = base + ["-pass:v", "2", *(["-c:a", "aac", "-b:a", str(int(audio))] if has_audio else []),
                             "-movflags", "+faststart", out]
            subprocess.run(first, check=True)
            subprocess.run(second, check=True)
            if os.path.getsize(out) <= max_bytes:
                place_over(out, dst)
                return [first, second[:-1] + [str(dst)]]
        total *= 0.85
    raise SystemExit(f"share: {os.path.basename(src)} stays over {max_bytes / MB:g} MB after three encodes")


def place_over(src, dst):
    """Replace dst (a generated copy) with src, never writing through a link."""
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    tmp = f"{dst}.part"
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def capped(src, cap_mb, out_dir):
    """src itself when it fits, else the capped preview copy made for it."""
    if not cap_mb or os.path.getsize(src) <= cap_mb * MB or not str(src).lower().endswith(VIDEO):
        return str(src)
    stem = os.path.splitext(os.path.basename(src))[0]
    dst = os.path.join(out_dir, f"{stem}.preview-{cap_mb:g}mb.mp4")
    if not (os.path.exists(dst) and os.path.getmtime(dst) >= os.path.getmtime(src) and os.path.getsize(dst) <= cap_mb * MB):
        encode_capped(src, dst, int(cap_mb * MB))
    return dst


def command(value, default):
    value = value or default
    return [os.path.expanduser(v) for v in ([value] if isinstance(value, str) else value)]


def call(argv):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError as e:
        raise RuntimeError(f"cannot start {argv[0]}: {e}") from e
    if r.returncode:
        tail = (r.stderr or r.stdout).strip().splitlines()
        raise RuntimeError(f"{' '.join(argv[:2])} exit {r.returncode}: {tail[-1] if tail else 'no message'}")
    return r.stdout


def join_remote(remote, name):
    return remote + name if remote.endswith((":", "/")) else f"{remote}/{name}"


def numbered(name, size, existing, taken):
    """NN_name for a flat folder: the number this exact file already has there, else the next one."""
    highest = 0
    for other, other_size in existing.items():
        m = re.match(r"(\d{2,})_(.*)$", other)
        if m:
            highest = max(highest, int(m[1]))
            if m[2] == name and other_size == size:
                return other
    highest = max([highest, *taken])
    taken.add(highest + 1)
    return f"{highest + 1:02d}_{name}"


class Destination:
    def __init__(self, name, spec):
        self.name, self.spec, self.kind, self.taken = name, spec, spec.get("type"), set()
        if self.kind not in ("folder", "rclone", "taildrop"):
            raise SystemExit(f"share: destination {name!r}: type must be folder, rclone or taildrop")
        need = {"folder": "path", "rclone": "remote", "taildrop": "device"}[self.kind]
        if not spec.get(need):
            raise SystemExit(f"share: destination {name!r} needs \"{need}\"")

    def listing(self):
        if self.kind == "folder":
            folder = Path(os.path.expanduser(self.spec["path"]))
            return {p.name: p.stat().st_size for p in folder.iterdir() if p.is_file()} if folder.is_dir() else {}
        if self.kind == "rclone":
            try:
                rows = json.loads(call(command(self.spec.get("bin"), "rclone") + ["lsjson", self.spec["remote"]]))
            except RuntimeError as e:
                if "directory not found" in str(e):
                    return {}
                raise
            return {r["Name"]: r["Size"] for r in rows if not r.get("IsDir")}
        return {}

    def send(self, path):
        """Deliver one file, verify it on the far side, and say where it is."""
        name, size = os.path.basename(path), os.path.getsize(path)
        if self.spec.get("number"):
            name = numbered(name, size, self.listing(), self.taken)
        if self.kind == "folder":
            target = os.path.join(os.path.expanduser(self.spec["path"]), name)
            place(path, target)
            if os.path.getsize(target) != size:
                raise RuntimeError(f"{target} is {os.path.getsize(target)} bytes, expected {size}")
            return name, os.path.abspath(target)
        if self.kind == "rclone":
            rclone = command(self.spec.get("bin"), "rclone")
            target = join_remote(self.spec["remote"], name)
            call(rclone + ["copyto", str(path), target])
            rows = json.loads(call(rclone + ["lsjson", target]))
            if not rows or rows[0]["Size"] != size:
                raise RuntimeError(f"{target} lists {rows[0]['Size'] if rows else 'nothing'}, expected {size} bytes")
            where = call(rclone + ["link", target]).strip() if self.spec.get("link") else target
            return name, where
        tailscale = command(self.spec.get("bin"), "tailscale")
        device = self.spec["device"].rstrip(".").lower()
        status = json.loads(call(tailscale + ["status", "--json"]))
        peers = [p for p in (status.get("Peer") or {}).values()
                 if device in (p.get("HostName", "").lower(), p.get("DNSName", "").rstrip(".").lower(),
                               p.get("DNSName", "").split(".")[0].lower())]
        if not any(p.get("Online") for p in peers):
            raise RuntimeError(f"device {device!r} is {'offline' if peers else 'not on this tailnet'}; "
                               f"wake it and run: share.py \"{path}\" --to {self.name}")
        with tempfile.TemporaryDirectory() as tmp:
            staged = os.path.join(tmp, name)
            shutil.copy2(path, staged)
            call(tailscale + ["file", "cp", staged, device + ":"])
        return name, f"accepted by {device}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*"); ap.add_argument("--manifest"); ap.add_argument("--config")
    ap.add_argument("--to", action="append", default=[]); ap.add_argument("--max-mb", type=float)
    ap.add_argument("--preset", choices=PRESETS); ap.add_argument("--out", type=output_path)
    a = ap.parse_args()
    files = [(os.path.abspath(f), "") for f in a.files]
    if a.manifest:
        with open(a.manifest, encoding="utf-8") as f:
            root = os.path.dirname(os.path.abspath(a.manifest))
            files += [(os.path.join(root, m["file"]), m["variant"]) for m in json.load(f)
                      if m["file"].lower().endswith(VIDEO)]
    if not files:
        raise SystemExit("share: give files or --manifest deliver/manifest.json")
    missing = [f for f, _ in files if not os.path.isfile(f)]
    if missing:
        raise SystemExit("share: no such file: " + ", ".join(missing))
    cfg, _ = load_config(a.config, os.path.dirname(os.path.dirname(files[0][0])))
    delivery = cfg.get("delivery", {})
    known = delivery.get("destinations", {})
    cap = a.max_mb or (PRESETS[a.preset] if a.preset else None)
    out_dir = a.out or os.path.join(os.path.dirname(files[0][0]), "share")
    wanted = a.to or ([] if (a.max_mb or a.preset) else list(known))
    unknown = [n for n in wanted if n not in known]
    if unknown:
        raise SystemExit(f"share: no destination {', '.join(unknown)} in the config; it has: {', '.join(known) or 'none'}")
    if not wanted and not (a.max_mb or a.preset):
        raise SystemExit("share: the config has no delivery.destinations; add one, or make a copy with --max-mb")
    failed = []
    if not wanted:
        for path, _ in files:
            made = capped(path, cap, out_dir)
            label = "  (preview, not the master)" if made != path else ""
            print(f"{os.path.getsize(made) / MB:.1f} MB  {os.path.abspath(made)}{label}")
        return 0
    jobs = []
    for name in wanted:
        dest = Destination(name, known[name])
        only = dest.spec.get("variants")
        for path, variant in files:
            if only and variant and variant not in only:
                continue
            try:
                made = capped(path, cap or dest.spec.get("max_mb"), out_dir)
            except (SystemExit, subprocess.CalledProcessError) as e:
                failed.append(f"FAIL {name}  {os.path.basename(path)}: {e}")
                continue
            jobs.append((os.path.getsize(made), made, dest, made != path))
    arrived = []
    for size, path, dest, preview in sorted(jobs, key=lambda j: (j[0], j[1])):
        try:
            sent_as, where = dest.send(path)
        except (RuntimeError, OSError, ValueError) as e:
            failed.append(f"FAIL {dest.name}  {os.path.basename(path)}: {e}")
            continue
        line = f"{dest.name}  {sent_as}  {size / MB:.1f} MB{'  preview, not the master' if preview else ''}  {where}"
        arrived.append(line)
        print(line, flush=True)
    if arrived and delivery.get("notify"):
        r = subprocess.run(command(delivery["notify"], []), input="\n".join(arrived) + "\n", capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        if r.returncode:
            failed.append(f"FAIL notify: exit {r.returncode}: {r.stderr.strip()[-200:]}")
    for line in failed:
        print(line)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
