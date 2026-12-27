#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["uppercut-revisioned-file"]
# ///
"""A cloned voice as one folder and one config entry: create it, prove it runs, record the speaker's choice.

STORE/NAME/ holds raw/ and references/ (voice_refs.py) and profile.json: whose voice it is, who approved it, when and
for which projects, beside the reference, the model revision, the mode and the settings. Every path inside is relative,
so the folder can move; the store's own path is `tts.store` in the config (default ~/.config/editbay/voices).

  voice_profile.py setup                          install the worker environment for this machine and the pinned model
  voice_profile.py init --id NAME --reference ID --speaker WHO --approved-by WHO --approved-on DATE [--project P ...]
                                                  write profile.json; on an existing profile, update what is given.
                                                  --reference is an id from voice_refs.py cut, or a WAV with --text TXT
  voice_profile.py config NAME [--write]          print the config entry that runs this voice; --write saves it
  voice_profile.py check NAME                     prove the chain without loading a model: one line per item, and beside
                                                  anything missing the command that supplies it; exit 1 then
  voice_profile.py approve NAME --reference ID --why TEXT [--backup ID] [--set non_streaming_mode=true]
                                                  the speaker's choice after an audition, with the date
  voice_profile.py disclosure NAME [--platform P] the text and placement (none, description or screen) for a platform

Disclosure lives in the config entry, by platform; "default" covers the rest, and placement defaults to description:
  "disclosure": {"default": {"text": "Narrated with a voice model trained on the creator's own voice."},
                 "tiktok": {"placement": "description"}, "youtube": {"placement": "none"}}
"""
import argparse, datetime, json, os, shutil, subprocess, sys

from uppercut_revisioned_file import write_text

import editbay_config
from voice_clone_worker import MODES, resolve_voice, sha256_file

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.join(os.path.expanduser("~"), ".config", "editbay")
WORKER = os.path.join(HERE, "voice_clone_worker.py")
MODEL, REVISION = "Qwen/Qwen3-TTS-12Hz-1.7B-Base", "fd4b254389122332181a7c3db7f27e918eec64e3"
DISCLOSURE = "Narrated with a voice model trained on the creator's own voice."
PLACEMENTS = ("none", "description", "screen")


def config_path():
    return os.path.expanduser(os.environ.get("EDITBAY_CONFIG", os.path.join(HOME, "config.json")))


def load_config(path=None):
    path = path or config_path()
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def read_settings(path=None):
    """What a run uses: the user's config with the project's editbay.json over it, then the file given with --config."""
    given = path if path and os.path.abspath(path) != os.path.abspath(config_path()) and os.path.exists(path) else None
    return editbay_config.load(given, ".")[0]


def save_json(path, data):
    write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def store_of(config, given=None):
    return os.path.abspath(os.path.expanduser(given or config.get("tts", {}).get("store") or os.path.join(HOME, "voices")))


def voice_entry(config, name, path=None):
    """The config's entry for a voice, with this machine's ~ expanded and the bundled worker filled in."""
    voices = config.get("tts", {}).get("voices", {})
    if name not in voices:
        raise SystemExit(f"{path or config_path()} has no tts.voices.{name} (it has: {', '.join(voices) or 'none'}). "
                         f"Add it: voice_profile.py config {name} --write")
    entry = json.loads(json.dumps(voices[name]))
    if entry.get("engine") == "qwen3-worker":  # the older shape: a stock voice on a local worker
        entry = {**entry, "engine": "local", "voice_id": entry.get("voice"), "worker": {
            "python": entry["python"], "script": entry["worker"], "args": ["--ckpt-dir", entry["ckpt"], "--device", entry.get("device", "auto")]}}
    if entry.get("engine") == "local":
        worker = entry["worker"]
        worker["script"] = worker.get("script") or WORKER
        for key in ("python", "script"):
            worker[key] = os.path.expanduser(worker[key])
        worker["args"] = [os.path.expanduser(a) for a in worker.get("args", [])]
        entry["lock"] = os.path.expanduser(entry.get("lock") or os.path.join(HOME, "gpu.lock"))
    return entry


def argument(entry, flag):
    args = entry.get("worker", {}).get("args", [])
    return args[args.index(flag) + 1] if flag in args[:-1] else None


def identity(entry):
    """What the worker must report as its voice: read from the profile here, or pinned in the config for a remote one."""
    if entry.get("engine") == "local" and argument(entry, "--profile"):
        return resolve_voice(argument(entry, "--profile"), argument(entry, "--reference"), argument(entry, "--mode"))
    return entry.get("identity")


def disclosures(entry):
    """{platform: {"text", "placement"}} with the defaults filled in."""
    given = entry.get("disclosure") or {}
    given = {"default": {"text": given}} if isinstance(given, str) else given
    base = {"text": "", "placement": "description", **given.get("default", {})}
    out = {platform: {**base, **rule} for platform, rule in {"default": {}, **given}.items()}
    for platform, rule in out.items():
        if rule["placement"] not in PLACEMENTS:
            raise SystemExit(f"disclosure for {platform}: placement is {rule['placement']!r}; use one of {', '.join(PLACEMENTS)}")
    return out


def environment():
    """(environment folder, its Python, checkpoint folder) as `setup` installs them."""
    env = os.path.join(HOME, "voice-env")
    python = os.path.join(env, "Scripts", "python.exe") if os.name == "nt" else os.path.join(env, "bin", "python")
    hub = os.path.join(os.path.expanduser(os.environ.get("HF_HOME") or os.path.join("~", ".cache", "huggingface")), "hub")
    return env, python, os.path.join(hub, "models--" + MODEL.replace("/", "--"), "snapshots", REVISION)


def setup(a):
    env, python, ckpt = environment()
    project = os.path.join(HERE, "..", "skills", "voice-clone", "env", "macos" if sys.platform == "darwin" else "cuda")
    steps = [([shutil.which("uv") or "uv", "sync", "--locked", "--project", os.path.normpath(project)], {"UV_PROJECT_ENVIRONMENT": env}),
             ([python, "-c", f"from huggingface_hub import snapshot_download as d; print(d({MODEL!r}, revision={REVISION!r}))"], {})]
    for command, extra in steps:
        print(" ".join([f"{k}={v}" for k, v in extra.items()] + command), flush=True)
        if not a.dry_run:
            subprocess.run(command, check=True, env={**os.environ, **extra})
    print(f"python      {python}\ncheckpoint  {ckpt}")


def reference_fields(home, ref, text=None):
    """Profile fields for a prepared reference id, or for a WAV and its transcript, which are copied in."""
    manifest = os.path.join(home, "references", "manifest.json")
    entries = {}
    if os.path.exists(manifest):
        with open(manifest, encoding="utf-8") as f:
            entries = json.load(f)["references"]
    if ref not in entries:
        if not (text and os.path.exists(ref)):
            raise SystemExit(f"reference {ref} is not in {manifest} (it has: {', '.join(entries) or 'none'}). "
                             f"Cut it: voice_refs.py cut SPEC.json --store {os.path.dirname(home)}, or give a WAV and --text TXT")
        name = os.path.splitext(os.path.basename(ref))[0]
        entries[name] = {}
        os.makedirs(os.path.join(home, "references"), exist_ok=True)
        for kind, path in (("audio", ref), ("text", text)):
            entries[name][kind] = f"references/{name}{os.path.splitext(path)[1]}"
            target = os.path.join(home, entries[name][kind])
            if os.path.abspath(path) != os.path.abspath(target):
                shutil.copyfile(path, target)
            entries[name][kind + "_sha256"] = sha256_file(target)
        ref = name
    e = entries[ref]
    return {"reference_id": ref, "reference_audio": e["audio"], "reference_audio_sha256": e["audio_sha256"],
            "reference_text": e["text"], "reference_text_sha256": e["text_sha256"]}


def settings_of(pairs):
    out = {}
    for pair in pairs or []:
        key, _, value = pair.partition("=")
        try:
            out[key] = json.loads(value)
        except json.JSONDecodeError:
            out[key] = value
    return out


def init(a, config):
    home = os.path.join(store_of(config, a.store), a.id)
    path = os.path.join(home, "profile.json")
    facts = {"speaker": a.speaker, "approved_by": a.approved_by, "approved_on": a.approved_on, "projects": a.project}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            profile = json.load(f)
    else:
        need = [flag for flag, v in (("--reference ID", a.reference), ("--speaker WHO", a.speaker), ("--approved-by WHO", a.approved_by),
                                     ("--approved-on YYYY-MM-DD", a.approved_on)) if not v]
        if need:
            raise SystemExit(f"a new profile starts from {', '.join(need)}: whose voice it is, who approved its use and when")
        profile = {"id": a.id, **facts, "status": "audition", "engine": "qwen3_tts_base", "model": MODEL, "model_revision": REVISION,
                   "mode": "icl", "language": "English", "settings": {}}
    if a.approved_on:
        datetime.date.fromisoformat(a.approved_on)
    profile.update({k: v for k, v in {**facts, "model": a.model, "model_revision": a.revision, "mode": a.mode}.items() if v})
    if a.reference:
        profile.update(reference_fields(home, a.reference, a.text))
    save_json(path, profile)
    print(f"{path}: {profile['id']}, the voice of {profile.get('speaker')}, approved by {profile.get('approved_by')} on {profile.get('approved_on')}")


def approve(a, config):
    home = os.path.join(store_of(config, a.store), a.name)
    path = os.path.join(home, "profile.json")
    with open(path, encoding="utf-8") as f:
        profile = json.load(f)
    if a.backup:
        profile["backup_reference_id"] = reference_fields(home, a.backup)["reference_id"]
    profile.update(reference_fields(home, a.reference), status="approved", selected_at=datetime.date.today().isoformat(), selection_reason=a.why)
    profile["mode"] = a.mode or profile["mode"]
    profile["settings"] = {**profile.get("settings", {}), **settings_of(a.set)}
    save_json(path, profile)
    print(f"{profile['id']}: {profile['reference_id']} ({profile['mode']}, {profile['settings'] or 'model defaults'}) approved {profile['selected_at']}: {a.why}")


def entry_for(a, config):
    home = os.path.join(store_of(config, a.store), a.name)
    _, python, ckpt = environment()
    with open(os.path.join(home, "profile.json"), encoding="utf-8") as f:
        profile = json.load(f)
    revision, slash = profile["model_revision"], lambda p: p.replace("\\", "/")
    ckpt = a.ckpt or os.path.join(os.path.dirname(ckpt), revision)
    lock, profile_path = os.path.join(HOME, "gpu.lock"), os.path.join(home, "profile.json")
    if a.host:  # paths on the other machine, from the home folder ssh starts in
        python = ".config/editbay/voice-env/" + ("Scripts/python.exe" if a.shell == "pwsh" else "bin/python")
        ckpt = a.ckpt or f".cache/huggingface/hub/models--{MODEL.replace('/', '--')}/snapshots/{revision}"
        lock, profile_path = ".config/editbay/gpu.lock", f"{a.host_store}/{a.name}/profile.json"
    old = config.get("tts", {}).get("voices", {}).get(a.name, {})
    entry = {**{k: old[k] for k in ("limits", "settings") if k in old}, "engine": "local",
             "worker": {"python": slash(a.python or python),
                        "args": ["--ckpt-dir", slash(ckpt), "--profile", slash(profile_path), "--device", a.device],
                        "env": {"HF_HUB_OFFLINE": "1"}},
             "lock": slash(a.lock or lock), "language": profile.get("language", "English"),
             "disclosure": old.get("disclosure") or {"default": {"text": DISCLOSURE, "placement": "description"}}}
    if a.host:
        entry.update(engine="remote", host=a.host, shell=a.shell, work_dir=a.work_dir,
                     identity=resolve_voice(os.path.join(home, "profile.json")))
    return entry


def show_config(a, config):
    entry = entry_for(a, config)
    if not a.write:
        print(json.dumps({"tts": {"default_voice": a.name, "store": store_of(config, a.store).replace("\\", "/"), "voices": {a.name: entry}}},
                         ensure_ascii=False, indent=2))
        return
    tts = config.setdefault("tts", {})
    tts.setdefault("default_voice", a.name)
    tts["store"] = store_of(config, a.store).replace("\\", "/")
    tts.setdefault("voices", {})[a.name] = entry
    save_json(a.config, config)
    print(f"{a.config}: tts.voices.{a.name} runs {entry['engine']}. Prove it: voice_profile.py check {a.name}")


def check(a, config):
    """One line per link of the chain. A missing one prints what supplies it."""
    problems = []

    def line(item, ok, value, fix=""):
        print(f"{'ok     ' if ok else 'MISSING'} {item:11} {value}" + ("" if ok else f"\n        {fix}"))
        if not ok:
            problems.append(item)
        return ok

    voices = config.get("tts", {}).get("voices", {})
    write = f"voice_profile.py config {a.name} --write"
    if not line("config", a.name in voices, f"{a.config} tts.voices.{a.name}", write):
        return 1
    entry = voice_entry(config, a.name, a.config)
    if entry["engine"] in ("say", "hyperframes"):
        print(f"{a.name} is a draft voice on {entry['engine']}: voiceover.py script.md --out narration --voice-config {a.name}")
        return 0
    worker, profile, ckpt = entry.get("worker", {}), argument(entry, "--profile"), argument(entry, "--ckpt-dir")
    if entry["engine"] == "remote":
        done = subprocess.run(["ssh", entry["host"], "exit"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        line("host", done.returncode == 0, entry["host"], f"ssh {entry['host']} answered: {done.stderr.strip()[-200:]}")
        line("voice", bool(entry.get("identity")), (entry.get("identity") or {}).get("reference_id"), f"{write} --host {entry['host']}")
        print(f"on the host: voice_clone_worker.py {' '.join(worker.get('args', []))} --check")
        return 1 if problems else 0
    if line("python", os.path.exists(worker["python"]), worker["python"], "voice_profile.py setup"):
        done = subprocess.run([worker["python"], "-c", "import uppercut_tts_worker, soundfile"], capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        line("packages", done.returncode == 0, "uppercut-tts-worker, soundfile", "voice_profile.py setup")
    line("worker", os.path.exists(worker["script"]), worker["script"], f"{write} uses the one that ships with editbay")
    if ckpt:
        revision = "?"
        if profile and os.path.exists(profile):
            with open(profile, encoding="utf-8") as f:
                revision = json.load(f)["model_revision"]
        good = os.path.isdir(ckpt) and os.listdir(ckpt) and os.path.basename(os.path.normpath(ckpt)) == revision
        line("checkpoint", bool(good) or not profile, ckpt, f"voice_profile.py setup downloads revision {revision}")
    if profile and line("profile", os.path.exists(profile), profile, f"point tts.store at the folder that holds {a.name}/: {write} --store DIR"):
        try:
            voice = resolve_voice(profile, argument(entry, "--reference"), argument(entry, "--mode"))
            line("reference", True, f"{voice['reference_id']} ({voice['mode']}), hashes match")
        except SystemExit as exc:
            line("reference", False, "", str(exc))
        with open(profile, encoding="utf-8") as f:
            p = json.load(f)
        facts = f"--id {a.name} --store {os.path.dirname(os.path.dirname(profile))}"
        line("speaker", all(p.get(k) for k in ("speaker", "approved_by", "approved_on")),
             f"{p.get('speaker')}, approved by {p.get('approved_by')} on {p.get('approved_on')} for {', '.join(p.get('projects') or []) or 'any project'}",
             f"voice_profile.py init {facts} --speaker WHO --approved-by WHO --approved-on YYYY-MM-DD")
        line("choice", bool(p.get("selected_at")), f"{p['selected_at']}: {p.get('selection_reason')}" if p.get("selected_at") else "the speaker has not picked a candidate yet",
             f"voice_audition.py run --voice {a.name}, then voice_profile.py approve {a.name} --reference ID --why TEXT")
    folder = os.path.dirname(os.path.abspath(entry["lock"]))
    os.makedirs(folder, exist_ok=True)
    line("lock", os.access(folder, os.W_OK), entry["lock"], f"{write} --lock PATH in a folder you can write to")
    if not problems:
        print(f"{a.name} is ready: voiceover.py script.md --out narration --voice-config {a.name}")
    return 1 if problems else 0


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", default=config_path()); common.add_argument("--store")
    sub = ap.add_subparsers(dest="command", required=True)
    s = sub.add_parser("setup"); s.add_argument("--dry-run", action="store_true")
    i = sub.add_parser("init", parents=[common]); i.add_argument("--id", required=True); i.add_argument("--reference"); i.add_argument("--text")
    i.add_argument("--speaker"); i.add_argument("--approved-by"); i.add_argument("--approved-on"); i.add_argument("--project", action="append")
    i.add_argument("--model"); i.add_argument("--revision"); i.add_argument("--mode", choices=sorted(MODES))
    c = sub.add_parser("config", parents=[common]); c.add_argument("name"); c.add_argument("--write", action="store_true")
    c.add_argument("--python", help="the worker environment's Python"); c.add_argument("--ckpt"); c.add_argument("--lock")
    c.add_argument("--device", default="auto"); c.add_argument("--host", help="ssh alias, when another machine has the GPU")
    c.add_argument("--shell", choices=["pwsh", "bash"], default="bash"); c.add_argument("--work-dir", default="editbay-tts")
    c.add_argument("--host-store", default=".config/editbay/voices", help="the store's path on that machine")
    k = sub.add_parser("check", parents=[common]); k.add_argument("name")
    p = sub.add_parser("approve", parents=[common]); p.add_argument("name"); p.add_argument("--reference", required=True)
    p.add_argument("--why", required=True); p.add_argument("--backup"); p.add_argument("--mode", choices=sorted(MODES))
    p.add_argument("--set", action="append", metavar="KEY=VALUE", help="a generation setting that won the audition")
    d = sub.add_parser("disclosure", parents=[common]); d.add_argument("name"); d.add_argument("--platform", default="default")
    a = ap.parse_args()
    if a.command == "setup":
        return setup(a)
    config = (load_config if a.command in ("config", "init", "approve") else read_settings)(a.config)   # the first three write it back
    if a.command == "disclosure":
        rules = disclosures(voice_entry(config, a.name, a.config))
        return print(json.dumps(rules.get(a.platform, rules["default"]), ensure_ascii=False))
    return {"init": init, "config": show_config, "check": check, "approve": approve}[a.command](a, config)


if __name__ == "__main__":
    sys.exit(main())
