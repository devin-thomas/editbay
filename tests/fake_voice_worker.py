"""The real voice_clone_worker.py with a stand-in model: a buzz whose length follows the text. No torch, no GPU.

A word in the text plants a fault: HANG never answers, FAIL raises, CLIP overloads, GAP pauses 2 s, RUSH reads at
250 wpm, QUIET is 6 dB down. FAKE_FIXED_SEED=N plants the word's fault only on seeds below N.
"""
import os
from pathlib import Path
import sys
import time

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import voice_clone_worker  # noqa: E402

RATE = 24000


def buzz(seconds, hz=120.0, level=0.2):
    t = np.arange(int(seconds * RATE)) / RATE
    wave = sum(np.sin(2 * np.pi * hz * k * t) / k for k in range(1, 6)) * (0.8 + 0.2 * np.sin(2 * np.pi * 4 * t))
    fade = np.minimum(1, np.minimum(np.arange(len(t)), np.arange(len(t))[::-1]) / (0.05 * RATE))
    return (level * wave * fade).astype(np.float32)


class Model:
    def __init__(self, args, voice):
        if "HANG_LOADING" in os.environ:
            time.sleep(60)
        print("a library line on standard output")
        self.info = {"device": "fake", "dtype": "float32", "versions": {"fake": "1"}}

    def say(self, text, seed, settings):
        faults = set() if (seed or 0) >= int(os.environ.get("FAKE_FIXED_SEED", 10 ** 9)) else set(text.replace(".", "").split())
        if "HANG" in faults:
            time.sleep(60)
        if "FAIL" in faults:
            raise RuntimeError("cannot say that")
        seconds = len(text.split()) * 60 / (250 if "RUSH" in faults else 150)
        audio = buzz(seconds, level=0.1 if "QUIET" in faults else 0.2)
        if "GAP" in faults:
            audio = np.concatenate([audio, np.zeros(2 * RATE, np.float32), audio])
        if "CLIP" in faults:
            audio = np.clip(audio * 20, -1, 1)
        silence = np.zeros(int(0.1 * RATE), np.float32)
        return np.concatenate([silence, audio, silence]), RATE, {"echo_settings": settings}

    def embed(self, path):
        """The brightness of a WAV as a direction: files with another timbre point elsewhere."""
        audio, _ = sf.read(path, always_2d=True)
        audio = audio[:, 0]
        angle = 4 * np.mean(np.abs(np.diff(audio))) / (np.mean(np.abs(audio)) + 1e-9)
        return np.array([np.cos(angle), np.sin(angle)])


if __name__ == "__main__":
    voice_clone_worker.load_model = Model
    sys.exit(voice_clone_worker.main())
