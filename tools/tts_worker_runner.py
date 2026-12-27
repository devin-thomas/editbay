#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["uppercut-tts-worker>=1.1.0"]
# ///
"""Say a list of sentences through one resident TTS worker, on the machine that has the GPU, under its GPU lock.

The protocol, the lock, the time limits, the voice check and the job format are the uppercut-tts-worker package; this file
only starts it. voiceover.py and voice_audition.py run it with the voice's `runner_python` (default: the worker's own
Python, which `voice_profile.py setup` installs with the package) and, for a voice on another machine, copy it there
beside job.json.

Usage:  python tts_worker_runner.py job.json
job.json:
  {"worker": {"python": "...", "script": ".../voice_clone_worker.py", "args": ["--ckpt-dir", "...", "--profile", "..."],
              "env": {"HF_HUB_OFFLINE": "1"}},
   "lock": ".../.gpu.lock", "lock_wait_s": 2700, "ready_timeout_s": 900, "request_timeout_s": 600,
   "voice": {...}                     what the worker must report as its voice
   "out_dir": "...",
   "items": [{"id": "s001", "text": "...", "seed": 123, "settings": {"language": "English"}, "voice_id": "..."}]}
Writes out_dir/<id>.wav (the worker's native float WAV), out_dir/results.json and out_dir/worker.log. An item is reused
only when its WAV exists and its text, seed, settings and voice all match, so an interrupted job continues and any
change is said again. The lock queues behind a live job (45 minutes by default) and clears one left by a dead process.
Exit 1 when a sentence failed or the job stopped; run it again to continue from there.
"""
import sys

from uppercut_tts_worker import main

if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
