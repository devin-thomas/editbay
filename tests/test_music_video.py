"""Performance takes are placed on the song, cut on its hits, and checked in the render (tools/performance_cut.py)."""
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from ffpin import FFMPEG  # noqa: E402

FPS, SONG = 24, 32.0


def ffmpeg(*args):
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", *map(str, args)], check=True)


def tool(name, *args):
    r = subprocess.run(["uv", "run", "-q", str(ROOT / "tools" / name), *map(str, args)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, r.stdout + r.stderr


class MusicVideoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        d = cls.dir = pathlib.Path(tmp.name)
        look = {"street": "eq=brightness=-0.25", "studio": "hue=h=90", "roof": "hflip,eq=brightness=0.1"}
        (d / "align").mkdir()
        # roof starts 12.375 s into the song; street and studio hold the whole song, street after half a second of slate
        for name, offset in (("street", 0.5), ("studio", 0.0), ("roof", -12.375)):
            ffmpeg("-f", "lavfi", "-i", f"testsrc2=s=192x108:r={FPS}:d={SONG + offset},scroll=horizontal=0.013,{look[name]}",
                   "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12", "-pix_fmt", "yuv420p", d / f"{name}.mp4")
            (d / "align" / f"{name}.json").write_text(json.dumps({"kind": "one offset", "offset": offset, "rate": 1.0}), encoding="utf-8")
        ffmpeg("-f", "lavfi", "-i", f"testsrc=s=192x108:r={FPS}:d=9", "-pix_fmt", "yuv420p", d / "crowd.mp4")
        for name, window, times in (("hook", (8.0, 20.0), (8.5, 9.25, 10.0, 11.5, 12.0, 13.0, 13.75, 14.0, 16.0, 17.25, 18.0, 19.5)),
                                    ("verse", (20.0, 32.0), (22.0, 23.5, 26.0, 27.5, 30.0))):
            (d / f"{name}.json").write_text(json.dumps({"window": window, "cuts": [{"t": t, "on": "clap", "w": 1.0} for t in times]}), encoding="utf-8")
        cls.fill = tool("performance_cut.py", "fill", "--cuts", d / "hook.json", d / "verse.json", "--takes", *(d / f"{n}.mp4" for n in look),
                        "--song", d / "song.wav", "--align", d / "align", "--out", d / "cutlist.json")
        cls.cut = json.loads((d / "cutlist.json").read_text(encoding="utf-8")) if (d / "cutlist.json").exists() else {"shots": []}

    def render(self, name, shift=(), blank=False):
        """The cut list as a video, each shot's exposure applied; `shift` moves shot n's take by some frames."""
        d, shots, graph = self.dir, self.cut["shots"], []
        files = sorted({s["file"] for s in shots})
        for s in shots:
            m = s["media_start"] + dict(shift).get(s["n"], 0) / FPS
            graph.append(f"[{files.index(s['file'])}]trim=start={max(0, m - 0.02):.4f}:duration={s['end'] - s['start'] + 0.2:.4f},setpts=PTS-STARTPTS,"
                         f"trim=end_frame={s['end_frame'] - s['start_frame']},exposure={s['exposure'] * 0.45:.3f}"
                         + (",drawbox=c=black:t=fill" if blank and s["n"] == 1 else "") + f",setsar=1[v{s['n']}]")
        graph.append("".join(f"[v{s['n']}]" for s in shots) + f"concat=n={len(shots)}:v=1,format=yuv420p[v]")
        ffmpeg(*[x for f in files for x in ("-i", f)], "-filter_complex", ";".join(graph), "-map", "[v]", "-r", FPS, "-crf", "14", d / name)
        return tool("performance_cut.py", "verify", d / name, d / "cutlist.json", "--luma-spread", "60")

    def test_the_first_shot_starts_at_frame_0_and_shots_meet_on_the_planned_frames(self):
        self.assertEqual(self.fill[0], 0, self.fill[1])
        shots = self.cut["shots"]
        self.assertEqual((shots[0]["start_frame"], shots[-1]["end_frame"]), (0, int(SONG * FPS)))
        self.assertTrue(all(a["end_frame"] == b["start_frame"] for a, b in zip(shots, shots[1:])))
        self.assertIn(int(9.25 * FPS), [s["start_frame"] for s in shots])

    def test_a_take_plays_the_moment_of_the_song_it_was_filmed_to(self):
        offsets = {"street": 0.5, "studio": 0.0, "roof": -12.375}
        for s in self.cut["shots"]:
            self.assertAlmostEqual(s["media_start"], s["start"] + offsets[s["take"]], places=3)
        self.assertEqual({s["take"] for s in self.cut["shots"]}, set(offsets))

    def test_the_setup_changes_at_every_cut_and_dark_takes_are_lifted(self):
        shots = self.cut["shots"]
        self.assertTrue(all(a["setup"] != b["setup"] or b["punch"] > 1 for a, b in zip(shots, shots[1:])))
        dark, bright = ([s["exposure"] for s in shots if s["take"] == t] for t in ("street", "roof"))
        self.assertGreater(min(dark), max(bright))

    def test_an_uncovered_shot_says_what_clip_it_needs_and_a_cutaway_fills_it(self):
        args = ("performance_cut.py", "fill", "--cuts", self.dir / "hook.json", "--takes", self.dir / "roof.mp4", "--song", "song.wav",
                "--align", self.dir / "align",
                "--out", self.dir / "roof-only" / "cutlist.json")
        code, out = tool(*args)
        self.assertEqual(code, 1)
        self.assertRegex(out, r"shot 1 \(0\.00-8\.00 s, open\) has no picture: .*8\.2 s")
        code, out = tool(*args, "--cutaways", self.dir / "crowd.mp4")
        self.assertEqual(code, 0, out)

    def test_a_take_whose_playback_restarts_is_named(self):
        g = json.loads((self.dir / "align" / "roof.json").read_text(encoding="utf-8"))
        path = self.dir / "restart" / "roof.json"
        path.parent.mkdir()
        path.write_text(json.dumps({**g, "kind": "uneven"}), encoding="utf-8")
        code, out = tool("performance_cut.py", "fill", "--cuts", self.dir / "hook.json", "--takes", self.dir / "roof.mp4", "--song", "song.wav",
                         "--align", path.parent, "--cutaways", self.dir / "crowd.mp4", "--out", self.dir / "restart" / "cutlist.json")
        self.assertEqual(code, 1)
        self.assertIn("roof: the playback restarts", out)

    def test_a_silent_take_says_how_to_place_it_by_eye(self):
        code, out = tool("performance_cut.py", "fill", "--cuts", self.dir / "hook.json", "--takes", self.dir / "crowd.mp4", "--song", "song.wav",
                         "--align", self.dir / "new", "--cutaways", self.dir / "crowd.mp4", "--out", self.dir / "silent" / "cutlist.json")
        self.assertEqual(code, 1)
        self.assertIn("crowd.json", out)
        self.assertIn("take time minus song time", out)

    def test_verify_passes_a_synced_render_and_names_a_shot_five_frames_out(self):
        code, out = self.render("good.mp4")
        self.assertEqual(code, 0, out)
        shot = next(s for s in self.cut["shots"][3:] if s["end_frame"] - s["start_frame"] > 10)
        code, out = self.render("late.mp4", shift=[(shot["n"], 5)])
        self.assertEqual(code, 1)
        self.assertRegex(out, rf"shot {shot['n']} .*\+5 frames")

    def test_verify_fails_a_blank_first_frame(self):
        code, out = self.render("blank.mp4", blank=True)
        self.assertEqual(code, 1)
        self.assertIn("frame 0 is blank", out)


if __name__ == "__main__":
    unittest.main()
