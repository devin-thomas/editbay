#!/usr/bin/env python3
"""The resident worker that speaks in a cloned voice: Qwen3-TTS Base, one profile, loaded once, one sentence at a time.

It runs in the voice environment (skills/voice-clone/env, installed by `voice_profile.py setup`), started by
tts_worker_runner.py for voiceover.py and voice_audition.py. At start it verifies the reference recording, its
transcript and the checkpoint revision against the profile, then builds the clone prompt once.

  --ckpt-dir    the checkpoint snapshot folder; its name is the revision the profile pins
  --profile     STORE/NAME/profile.json (voice_profile.py init)
  --reference   another prepared reference of the same voice, from references/manifest.json (auditions)
  --mode        icl (recording and transcript) or xvector (speaker embedding only); default: the profile's
  --device      auto takes the first that works: CUDA, Apple silicon (mps), then cpu; it prints which one
  --dtype       auto: bfloat16 on CUDA (float16 on cards without it), float32 elsewhere
  --check       verify everything above without importing torch or loading the model, print the voice, exit 0 or 1
  --likeness F  score the WAVs listed in the JSON array F against the speaker's own recordings and print JSON
                (voice_audition.py likeness); takes the GPU lock given with --lock

Protocol (the uppercut-tts-worker package): JSON lines on stdin and stdout. Library output goes to stderr, because one
stray print from an import breaks the protocol. Every reply carries the voice identity, so a WAV can always be traced.
  ready:    {"ready": true, "device", "dtype", "versions": {...}, "voice": {...}}
  request:  {"text", "output_path", "seed", "settings": {"language": "English", "non_streaming_mode": true, ...}}
  response: {"ok": true, "sample_rate", "samples", "wall_s", "peak_mib", "voice": {...}}
"""
import argparse, hashlib, json, os, sys, time

MODES = {"icl": False, "xvector": True}  # the value is x_vector_only_mode


def sha256_file(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def resolve_voice(profile_path, reference=None, mode=None):
    """What identifies this voice, with the reference files verified against their recorded hashes."""
    home = os.path.dirname(os.path.abspath(profile_path))
    if not os.path.exists(profile_path):
        raise SystemExit(f"no profile at {profile_path}. Make one: voice_profile.py init --id {os.path.basename(home)} "
                         f"--store {os.path.dirname(home)} --reference ID --speaker WHO --approved-by WHO --approved-on DATE")
    profile = read_json(profile_path)
    voice = {"profile": profile["id"], "reference_id": profile.get("reference_id"), "mode": mode or profile["mode"],
             "model": profile["model"], "model_revision": profile["model_revision"], "settings": profile.get("settings") or {},
             **{k: profile[k] for k in ("reference_audio", "reference_audio_sha256", "reference_text", "reference_text_sha256")}}
    if reference and reference != voice["reference_id"]:
        entries = read_json(os.path.join(home, "references", "manifest.json"))["references"]
        if reference not in entries:
            raise SystemExit(f"reference {reference} is not in {home}/references/manifest.json, which has {', '.join(entries)}")
        e = entries[reference]
        voice.update(reference_id=reference, reference_audio=e["audio"], reference_audio_sha256=e["audio_sha256"],
                     reference_text=e["text"], reference_text_sha256=e["text_sha256"])
    if voice["mode"] not in MODES:
        raise SystemExit(f"{profile_path}: mode is {voice['mode']!r}; use one of {', '.join(MODES)}")
    for kind in ("audio", "text"):
        path, want = os.path.join(home, voice[f"reference_{kind}"]), voice[f"reference_{kind}_sha256"]
        actual = sha256_file(path) if os.path.exists(path) else "missing"
        if actual != want:
            raise SystemExit(f"reference {kind} {path} is {actual}, the profile recorded {want}.\nRebuild it from the "
                             f"recording: voice_refs.py cut {os.path.join(home, 'references.json')} --store {os.path.dirname(home)}")
    return voice


def verify_checkpoint(ckpt_dir, voice):
    revision = voice["model_revision"]
    if os.path.basename(os.path.normpath(ckpt_dir)) != revision or not os.path.isdir(ckpt_dir) or not os.listdir(ckpt_dir):
        raise SystemExit(f"checkpoint {ckpt_dir} is not a downloaded copy of {voice['model']} at {revision}.\n"
                         f"Download it: voice_profile.py setup")


class QwenClone:
    """The model and its clone prompt. The tests put a stand-in with the same members in `load_model`."""

    def __init__(self, args, voice):
        import torch
        from importlib.metadata import version
        from qwen_tts import Qwen3TTSModel

        self.torch = torch
        device = args.device
        if device == "auto":
            device = "cuda:0" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"
        self.cuda = device.startswith("cuda")
        name = args.dtype
        if name == "auto":
            name = "float32" if not self.cuda else "bfloat16" if torch.cuda.is_bf16_supported() else "float16"
        self.model = Qwen3TTSModel.from_pretrained(args.ckpt_dir, device_map=device, dtype=getattr(torch, name),
                                                   attn_implementation="sdpa")
        home, embedding_only = os.path.dirname(os.path.abspath(args.profile)), MODES[voice["mode"]]
        with open(os.path.join(home, voice["reference_text"]), encoding="utf-8") as f:
            text = f.read()
        self.prompt = self.model.create_voice_clone_prompt(ref_audio=os.path.join(home, voice["reference_audio"]),
                                                           ref_text=None if embedding_only else text,
                                                           x_vector_only_mode=embedding_only)
        self.info = {"device": device, "dtype": name,
                     "versions": {"torch": torch.__version__, "qwen-tts": version("qwen-tts")}}

    def say(self, text, seed, settings):
        """(samples, sample rate, extra reply fields)"""
        if seed is not None:
            self.torch.manual_seed(seed)
        if self.cuda:
            self.torch.cuda.reset_peak_memory_stats()
        wavs, rate = self.model.generate_voice_clone(text=text, language=settings.pop("language", "English"),
                                                     voice_clone_prompt=self.prompt, **settings)
        return wavs[0], rate, {"peak_mib": round(self.torch.cuda.max_memory_allocated() / 2 ** 20)} if self.cuda else {}


    def embed(self, path):
        """The speaker encoder's vector for a WAV: the one x-vector mode conditions on, so it favours that mode."""
        import librosa
        rate = self.model.model.speaker_encoder_sample_rate
        audio = librosa.effects.trim(librosa.load(path, sr=rate, mono=True)[0], top_db=40)[0]
        with self.torch.inference_mode():
            return self.model.model.extract_speaker_embedding(audio=audio.astype("float32"), sr=rate).float().cpu().numpy()


load_model = QwenClone


def likeness(model, home, files):
    """Cosine similarity to the speaker's own recordings, and those against each other for scale."""
    import numpy as np
    unit = lambda v: v / np.linalg.norm(v)
    raw = os.path.join(home, "raw")
    own = {n: unit(np.ravel(model.embed(os.path.join(raw, n)))) for n in sorted(os.listdir(raw))}
    centre = lambda names: unit(sum(own[n] for n in names))
    return {"own": {n: round(float(own[n] @ centre([m for m in own if m != n])), 4) for n in own if len(own) > 1},
            "takes": {f: round(float(unit(np.ravel(model.embed(f))) @ centre(own)), 4) for f in files}}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ckpt-dir", required=True); ap.add_argument("--profile", required=True)
    ap.add_argument("--reference"); ap.add_argument("--mode", choices=sorted(MODES))
    ap.add_argument("--device", default="auto"); ap.add_argument("--dtype", default="auto", choices=["auto", "bfloat16", "float16", "float32"])
    ap.add_argument("--check", action="store_true"); ap.add_argument("--likeness", metavar="FILES.json"); ap.add_argument("--lock")
    a = ap.parse_args()
    a.ckpt_dir, a.profile = os.path.expanduser(a.ckpt_dir), os.path.expanduser(a.profile)
    voice = resolve_voice(a.profile, a.reference, a.mode)
    verify_checkpoint(a.ckpt_dir, voice)
    if a.check:
        print(json.dumps({"ok": True, "voice": voice}, indent=1))
        return 0
    protocol = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
    os.dup2(2, 1)
    sys.stdin.reconfigure(encoding="utf-8")

    import soundfile as sf
    from uppercut_tts_worker import GpuLock, serve
    if a.likeness:
        with GpuLock(a.lock, wait_s=2700, on_wait=lambda line: print(line, file=sys.stderr, flush=True)):
            scores = likeness(load_model(a, voice), os.path.dirname(os.path.abspath(a.profile)), read_json(a.likeness))
        protocol.write(json.dumps(scores) + "\n")
        return 0
    model = load_model(a, voice)
    print(f"{voice['model']} at {voice['model_revision']} on {model.info['device']} ({model.info['dtype']})", file=sys.stderr, flush=True)

    def synthesize(request):
        started = time.time()
        samples, rate, extra = model.say(request["text"], request.get("seed"), {**voice["settings"], **(request.get("settings") or {})})
        sf.write(request["output_path"], samples, rate, subtype="FLOAT")
        return {"sample_rate": int(rate), "samples": len(samples), "wall_s": round(time.time() - started, 3), "voice": voice, **extra}

    return serve(synthesize, ready={**model.info, "voice": voice}, stdout=protocol)


if __name__ == "__main__":
    sys.exit(main())
