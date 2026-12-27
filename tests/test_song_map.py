"""track_map.py: tempo drift, syllable onsets from the vocal stem, and a comparison against a reference.

Run from the editbay root: python -m unittest tests.test_song_map -v
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from ffpin import FFMPEG  # noqa: E402


def tool(name, *args):
    return subprocess.run([sys.executable, str(ROOT / "tools" / name), *map(str, args)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def synth(path, expr, seconds):
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"aevalsrc='{expr}':s=44100:d={seconds}", "-c:a", "pcm_s16le", str(path)], check=True)


def hit(t0, level, decay=0.012):
    """A noise hit every time `t0` (an expression in seconds since the last one) restarts."""
    return f"{level}*(random(0)*2-1)*exp(-({t0})/{decay})*lt({t0},0.08)"


def clicks(bpm, start=0.25, level=0.8, t="t"):
    period = 60.0 / bpm
    return hit(f"mod({t}+{period - start:.6f},{period:.6f})", level)


class SongMap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def json(self, name):
        return json.loads((self.dir / name).read_text(encoding="utf-8"))

    def test_a_tempo_change_starts_a_new_section_and_a_steady_track_is_one(self):
        synth(self.dir / "steady.wav", clicks(120), 60)
        synth(self.dir / "bent.wav", f"if(lt(t,30),{clicks(120)},{clicks(123, t='(t-30)')})", 60)
        out = {}
        for name in ("steady", "bent"):
            r = tool("track_map.py", self.dir / f"{name}.wav", "--drift", "--out", self.dir / f"{name}.json")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            out[name] = self.json(f"{name}.json")
            self.assertLess(out[name]["drift"]["spread_ms"], 20)
        self.assertEqual([round(s["bpm"]) for s in out["steady"]["tempoSections"]], [120])
        self.assertEqual([round(s["bpm"]) for s in out["bent"]["tempoSections"]], [120, 123])

    def test_a_slowed_intro_is_mapped_on_its_own_grid_and_later_windows_keep_it(self):
        synth(self.dir / "song.wav", f"{clicks(142)}+{clicks(35.5, level=0.9)}", 50)
        slow = f"atrim=0:14,asetrate={int(44100 * 0.8)},aresample=44100"
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-i", str(self.dir / "song.wav"), "-filter_complex",
                        f"[0:a]asplit[a][b];[a]{slow}[i];[i][b]concat=n=2:v=0:a=1", "-c:a", "pcm_s16le", str(self.dir / "intro.wav")], check=True)
        r = tool("track_map.py", self.dir / "intro.wav", "--out", self.dir / "intro.json", "--md", self.dir / "INTRO.md", "--hits", self.dir / "hits.json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("2 tempo sections", r.stdout)
        m = self.json("intro.json")
        slowed, song = m["tempoSections"]
        self.assertAlmostEqual(slowed["bpm"], 113.6, delta=0.2)
        self.assertAlmostEqual(song["bpm"], 142, delta=0.1)
        self.assertAlmostEqual(slowed["end"], 17.5, delta=0.7)
        self.assertEqual(m["bpm"], song["bpm"])
        gaps = [b - a for a, b in zip(m["beats"], m["beats"][1:])]
        early = [g for g, b in zip(gaps, m["beats"]) if b < 16]
        self.assertTrue(all(abs(g - 60 / 113.6) < 0.003 for g in early), early[:5])
        self.assertEqual(sorted(m["beats"]), m["beats"])
        self.assertGreater(min(gaps), 0.2)
        self.assertIn("each on its own grid", (self.dir / "INTRO.md").read_text(encoding="utf-8"))
        hits = [h["t"] for h in self.json("hits.json")["hits"]]
        self.assertTrue(min(hits) < 16 < max(hits))
        for window, bpm in (("4:9", 113.6), ("30:36", 142)):
            r = tool("track_map.py", self.dir / "intro.wav", "--window", window, "--grid-from", self.dir / "intro.json", "--out", self.dir / "w.json")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            w = self.json("w.json")
            self.assertAlmostEqual(w["bpm"], bpm, delta=0.2)
            for beat in w["beats"]:
                self.assertLess(min(abs(beat - b) for b in m["beats"]), 0.004)

    def test_vocal_onsets_give_one_time_per_syllable(self):
        syllables = (2.0, 2.3, 2.55, 2.9, 3.4)
        voice = "+".join(f"0.6*sin(2*PI*300*(t-{a}))*exp(-(t-{a})/0.08)*gte(t,{a})*lt(t,{a}+0.2)" for a in syllables)
        stems = self.dir / "stems"
        stems.mkdir(exist_ok=True)
        synth(stems / "vocals.wav", voice, 8)
        synth(stems / "drums.wav", clicks(120, level=0.5), 8)
        for name in ("bass", "other"):
            synth(stems / f"{name}.wav", "0", 8)
        synth(self.dir / "v.wav", f"{voice}+{clicks(120, level=0.5)}", 8)
        r = tool("track_map.py", self.dir / "v.wav", "--stems", stems, "--onsets", "1.5:4.0", "--out", self.dir / "v.json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        onsets = self.json("v.json")["onsets"]
        self.assertEqual(len(onsets), len(syllables), r.stdout)
        for found, true in zip(onsets, syllables):
            self.assertAlmostEqual(found, true, delta=1 / 60)

    def test_compare_reports_the_band_that_differs(self):
        synth(self.dir / "dull.wav", "0.5*sin(2*PI*80*t)", 10)
        synth(self.dir / "bright.wav", "0.5*sin(2*PI*80*t)+0.4*sin(2*PI*9000*t)", 10)
        r = tool("track_map.py", self.dir / "dull.wav", "--compare", self.dir / "bright.wav", "--out", self.dir / "c.json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        res = self.json("c.json")
        self.assertLess(res["difference"]["bands_db"]["high"], -20)
        self.assertLess(abs(res["difference"]["bands_db"]["low"]), 6)


if __name__ == "__main__":
    unittest.main()
