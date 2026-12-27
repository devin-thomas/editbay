# The voice worker

`voice_profile.py setup` runs `uv sync --locked` on [env/cuda](../env/cuda/pyproject.toml) or
[env/macos](../env/macos/pyproject.toml) and downloads the checkpoint. Checked against upstream on 2026-12-26: these were
the newest versions.

| Part | Pin |
| --- | --- |
| Model | `Qwen/Qwen3-TTS-12Hz-1.7B-Base` at `fd4b254389122332181a7c3db7f27e918eec64e3`, Apache-2.0, no account needed |
| Packages | qwen-tts 0.1.1 (which pins transformers 4.57.3), torch and torchaudio 2.8.0, Python 3.12 |
| Precision | bfloat16 on CUDA, float16 on cards without it, float32 on Metal and CPU |

The model revision is part of the profile, and each take records the model, the revision, the package versions and the
device that made it.

## Measured speed

| | Seconds of work per second of speech |
| --- | --- |
| CUDA, sentence requests | 2.0 to 3.0; 5.6 with a transcription running on the same machine, so transcribe afterwards |
| Metal, float32 | 2.8; 15 of 15 sentences passed the word check |
| Windows over ssh, before the runner raised its priority | 4.5, against 2.3 after |

Loading takes 30 to 50 s once per batch. Peak GPU memory was 4.5 GiB.

## Messages that change nothing

- `SoX could not be found!`: the worker does not use it.
- `flash-attn is not installed`: the worker uses PyTorch's own attention.

## When something stops

| What you see | What to do |
| --- | --- |
| `GPU busy: pid N holds ...; waiting` | leave it queued (45 minutes by default); the edit continues on draft timing |
| `worker sent nothing for N s` | read `narration/tts-job/worker.log`, then run the same command; finished sentences are kept |
| `reference audio ... is X, the profile recorded Y` | run the `voice_refs.py cut` command it prints |
| `the worker speaks in another voice: ... the job asks for ...` | `voice_profile.py config NAME --write` (`--host ALIAS` for another machine) |
| a faint 40 ms echo on every take | it comes from the model's codec ([issue 386](https://github.com/QwenLM/Qwen3-TTS/issues/386)); a music bed covers it |

## A voice on another machine

`config NAME --write --host ALIAS` writes paths relative to that machine's home folder: the environment `setup` made there,
the store at `.config/editbay/voices`, the lock at `.config/editbay/gpu.lock`. voiceover sends the script's changed
sentences, the runner and the worker with scp, and brings the WAVs back in one transfer. The config holds the voice's
identity (reference hashes, model revision, settings) and the runner compares it with what the worker loaded. Every
program that loads the model on one machine names the same lock file, so they queue for the GPU.
