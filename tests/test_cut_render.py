"""cut_render and keep_edges: exact frames, proven edges, a stale plan, the lock, streams and the FCPXML."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from xml.etree import ElementTree

import numpy as np

from cut_media import FFPROBE, ffmpeg, frame_numbers, run, streams, tool, transcript, video, voice, wav

cp, cr, ke, edl = tool("cut_plan"), tool("cut_render"), tool("keep_edges"), tool("edl")


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "cut").mkdir()

    def write(self, name, data):
        path = self.dir / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def render(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cr.main([str(x) for x in args])
        return code, out.getvalue()

    def plan(self, *args):
        with contextlib.redirect_stdout(io.StringIO()):
            cp.main([str(x) for x in args])
        return self.dir / "cut/edl.json"


class Frames(Files):
    def test_every_planned_frame_is_there_in_order_and_out_of_order(self):
        a = wav(self.dir / "a.wav", voice([(0.2, 0.8), (1.3, 1.9), (2.4, 3.0)], 4))
        src = video(self.dir / "src.mov", a, 4, 30)
        for keep, want in (([[0, 1.0], [1.2, 2.1], [2.3, 3.2]], [*range(0, 30), *range(36, 63), *range(69, 96)]),
                           ([[2.3, 3.2], {"gap": 0.5}, [0, 1.0], [3.5, 4.0]], [*range(69, 96), *[0] * 15, *range(0, 30), *range(105, 120)])):
            plan = self.write("ranges.json", keep)
            code, out = self.render(plan, "--source", src, "--out", self.dir / "cut.mp4", "--asr", "off", "--max-join", 2)
            self.assertEqual(code, 0, out)
            self.assertEqual(frame_numbers(self.dir / "cut.mp4"), want)

    def test_every_frame_has_its_own_instant(self):
        """Frame 123 of a 60 fps cut once sat on frame 122: both had one instant."""
        a = wav(self.dir / "a.wav", voice([(0.2, 2.0), (3.0, 4.5)], 6))
        src = video(self.dir / "src.mov", a, 6, 60)
        for keep in ([[0, 2.5], [2.8, 5.5]], [[2.8, 5.5], [0, 2.5]]):
            code, out = self.render(self.write("ranges.json", keep), "--source", src, "--out", self.dir / "cut.mp4", "--asr", "off", "--max-join", 2)
            self.assertEqual(code, 0, out)
            shown = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time", "-of", "csv=p=0",
                                    str(self.dir / "cut.mp4")], capture_output=True, text=True, encoding="utf-8").stdout.split()
            times = sorted(float(t.strip(",")) for t in shown)
            self.assertEqual([round(t * 60, 2) for t in times], [float(n) for n in range(312)])

    def test_a_file_with_an_uneven_clock_keeps_its_picture_on_time(self):
        src = self.dir / "vfr.mp4"  # frames 20 to 39 were never recorded: the clock runs on, the frame count does not
        ffmpeg("-i", video(self.dir / "all.mov", None, 3, 30), "-vf", "select='not(between(n,20,39))'", "-fps_mode", "vfr", "-c:v", "libx264",
               "-crf", "12", src)
        code, out = self.render(self.write("r.json", [[2.0, 2.5]]), "--source", src, "--out", self.dir / "cut.mp4", "--asr", "off")
        self.assertEqual(frame_numbers(self.dir / "cut.mp4"), list(range(60, 75)))

    def test_a_take_from_another_file_follows_at_the_edit_size_and_rate(self):
        a = video(self.dir / "a.mov", wav(self.dir / "a.wav", voice([(0.2, 0.7)], 1)), 1, 30)
        b = video(self.dir / "b.mov", wav(self.dir / "b.wav", voice([(0.2, 0.7)], 1)), 1, 60, size=(320, 180))
        code, out = self.render(self.write("r.json", {"source": "a.mov", "keep": [{"in": 0, "out": 0.8}, {"in": 0.1, "out": 0.9, "source": "b.mov"}]}),
                                "--out", self.dir / "cut.mp4", "--asr", "off")
        self.assertEqual(code, 0, out)
        self.assertEqual(frame_numbers(self.dir / "cut.mp4"), [*range(24), *range(6, 54, 2)])
        self.assertEqual(streams(self.dir / "cut.mp4")["streams"][0]["width"], 160)

    def test_a_plan_past_the_end_of_the_picture_stops(self):
        src = video(self.dir / "a.mov", wav(self.dir / "a.wav", voice([(0.2, 0.7)], 1)), 1, 30)
        with self.assertRaisesRegex(SystemExit, "frames came out, the plan has 45"):
            self.render(self.write("r.json", [[0, 1.5]]), "--source", src, "--out", self.dir / "cut.mp4", "--asr", "off")
        self.assertEqual(list(self.dir.glob("cut*.mp4")), [])

    def test_an_audio_only_edit_is_a_wav_on_the_edit_clock(self):
        src = wav(self.dir / "a.wav", voice([(0.5, 1.0), (2.0, 2.5)], 3))
        code, out = self.render(self.write("r.json", {"fps": 60, "source": "a.wav", "keep": [{"gap": 0.1}, {"in": 1.9, "out": 2.6}, {"in": 0.4, "out": 1.1}]}),
                                "--out", self.dir / "v.wav", "--asr", "off")
        self.assertEqual(code, 0, out)
        s = streams(self.dir / "v.wav")["streams"][0]
        self.assertEqual((s["codec_name"], float(s["duration"])), ("pcm_s24le", 1.5))


class Edges(Files):
    def setUp(self):
        super().setUp()
        self.src = wav(self.dir / "a.wav", voice([(0.3, 1.0), (1.05, 1.6), (3.0, 3.6), (5.0, 5.6)], 6))

    def verify(self, keep, *args):
        return self.render(self.write("hand.json", keep), "--source", self.src, "--verify-only", "--asr", "off", *args)

    def test_a_hand_made_list_that_clips_a_word_fails_and_says_where_the_edge_belongs(self):
        code, out = self.verify([[0.2, 1.4], [2.9, 3.7]])
        self.assertEqual(code, 1)
        self.assertRegex(out, r"out 1\.400 IN-SPEECH.*the edge belongs at 1\.7\d\d")
        self.assertEqual(self.verify([[0.2, 1.7], [2.9, 3.7]])[0], 0)

    def test_an_edge_in_a_closure_and_a_long_join_fail(self):
        code, out = self.verify([[0.2, 1.02], [2.9, 3.7]])
        self.assertRegex(out, r"out 1\.020 TIGHT.*belongs at 1\.7\d\d")
        code, out = self.verify([[0.2, 1.7], [2.2, 3.7]])
        self.assertEqual(code, 1)
        self.assertRegex(out, r"LONG-JOIN: 0\.89 s")

    def test_keeps_that_carry_straight_on_are_not_a_cut(self):
        self.assertEqual(self.verify([[0.2, 0.7], [0.7, 1.7]])[0], 0)

    def test_the_first_word_past_an_out_is_a_finding_when_the_model_hears_it(self):
        self.addCleanup(setattr, ke, "asr_backend", ke.asr_backend)
        ke.asr_backend = lambda *a: ("fake", lambda x: [(0, 0.3, "thank")] + ([(0.5, 0.7, "peace")] if len(x) > 0.8 * 16000 else []))
        items = edl.load(self.write("h.json", [[0.2, 2.85]]), self.src)["keep"]
        got = ke.check(items, say=lambda _: None)
        self.assertIn("NEXT-WORD: 'peace'", got["keeps"][0]["flags"][0])

    def test_a_clean_cut_never_loads_a_model(self):
        self.addCleanup(setattr, ke, "asr_backend", ke.asr_backend)
        ke.asr_backend = lambda *a: self.fail("loaded a model")
        items = edl.load(self.write("h.json", [[0.18, 1.72], [2.88, 3.72]]), self.src)["keep"]
        self.assertEqual(ke.check(items, say=lambda _: None)["asr"], "not needed")

    def test_the_printed_fix_repairs_the_plan(self):
        words = transcript(self.dir / "w.json", [(0.3, 1.0, "dot"), (1.05, 1.6, "com."), (3.0, 3.6, "next"), (5.0, 5.6, "last.")])
        path = self.plan(words, "--media", self.src, "--out", self.dir / "cut")
        good = json.loads(path.read_text(encoding="utf-8"))
        self.plan("--replan", path, "--edge", f"out@{good['keep'][0]['out']:.3f}=1.400")  # the planted clip
        r = run("keep_edges.py", path, "--asr", "off")
        self.assertEqual(r.returncode, 1, r.stdout)
        fix = next(x for x in r.stdout.splitlines() if x.startswith("fix: "))
        self.plan(*fix.split("cut_plan.py ")[1].split())
        self.assertEqual(run("keep_edges.py", path, "--asr", "off").returncode, 0)


class PlanToLock(Files):
    def setUp(self):
        super().setUp()
        spans = [(0.3, 0.9), (2.4, 3.0), (4.4, 5.0)]
        self.src = video(self.dir / "take 1.mov", wav(self.dir / "a.wav", voice(spans, 5.6)), 5.6, 30)
        self.words = transcript(self.dir / "final.json", [(s, e, w) for (s, e), w in zip(spans, ("one.", "two.", "three."))])
        self.edl = self.plan(self.words, "--media", self.src, "--out", self.dir / "cut", "--picture", "off")

    def test_a_planned_cut_passes_every_check_and_locks(self):
        code, out = self.render(self.edl, "--asr", "off")
        self.assertEqual(code, 0, out)
        self.plan("--lock", self.edl, "--by", "the creator")
        lock = json.loads((self.dir / "cut/LOCK.json").read_text(encoding="utf-8"))
        self.assertEqual(set(lock), {"edl_sha256", "accepted_by", "accepted_at", "cut_sha256"})
        self.assertEqual(run("edl.py", "--check-lock", self.dir / "cut").returncode, 0)
        d = json.loads(self.edl.read_text(encoding="utf-8"))
        d["keep"][0]["out"] += 0.1
        self.edl.write_text(json.dumps(d), encoding="utf-8")
        r = run("edl.py", "--check-lock", self.dir / "cut")
        self.assertEqual(r.returncode, 1)
        self.assertIn("LOCK.json", r.stdout)

    def test_a_lock_needs_a_render_of_this_plan(self):
        with self.assertRaisesRegex(SystemExit, "no render of this plan.*cut_render.py"):
            self.plan("--lock", self.edl, "--by", "agent")

    def test_an_edited_transcript_or_source_stops_the_render_with_the_replan_command(self):
        text = self.words.read_text(encoding="utf-8")
        self.words.write_text(text.replace("2.4", "2.45"), encoding="utf-8")
        with self.assertRaisesRegex(SystemExit, r"final.json changed after the plan was made\nPlan again: .*--replan"):
            self.render(self.edl, "--asr", "off")
        self.plan("--replan", self.edl)
        self.assertEqual(self.render(self.edl, "--asr", "off")[0], 0)
        video(self.src, self.dir / "a.wav", 5.0, 30)
        with self.assertRaisesRegex(SystemExit, "different file from the one planned"):
            self.render(self.edl, "--asr", "off")


class Jumps(Files):
    def test_a_join_that_moves_the_picture_gets_a_cue_and_a_still_one_does_not(self):
        a = wav(self.dir / "a.wav", voice([(0.3, 0.9), (2.0, 2.6), (4.0, 4.6)], 5))
        # The subject stands left until 3 s, then right: the second join jumps, the first does not.
        src = video(self.dir / "s.mov", a, 5, 30, picture="color=c=gray:s=320x180:r=30,drawbox=x=40:y=40:w=60:h=100:c=white:t=fill:enable='lt(t,3)',"
                    "drawbox=x=200:y=40:w=60:h=100:c=white:t=fill:enable='gte(t,3)'")
        code, out = self.render(self.write("r.json", [[0.2, 1.0], [1.9, 2.7], [3.9, 4.7]]), "--source", src, "--out", self.dir / "cut.mp4", "--asr", "off")
        self.assertEqual(code, 0, out)
        got = json.loads((self.dir / "JUMPS.json").read_text(encoding="utf-8"))
        self.assertEqual([j["t"] for j in got["jumps"]], [1.6])
        self.assertEqual([(c["kind"], c["start"], c["end"]) for c in got["cues"]], [("punch-in", 1.6, 2.4)])
        self.assertEqual([(c["at"], c["hold"]) for c in got["cues"]], [(1.6, 0.8)])

    def test_every_jump_has_a_punch_in_that_needs_nothing_more(self):
        jumps = [{"t": 5.0}, {"t": 6.5}, {"t": 7.5}, {"t": 20.0}]
        cues = cr.cover_cues(jumps, [*jumps, {"t": 24.0}], 30)
        self.assertEqual([(c["id"], c["kind"], c["at"], c["hold"]) for c in cues],
                         [("J1", "punch-in", 5.0, 1.5), ("J2", "punch-in", 7.5, 12.5)])
        self.assertEqual([t for c in cues for t in c["hides"]], [5.0, 6.5, 7.5, 20.0])
        self.assertEqual(cr.close_jumps(jumps), [(5.0, 7.5)])   # where one cover is calmer

    def test_the_end_of_a_punch_in_hides_the_jump_it_falls_on(self):
        cues = cr.cover_cues([{"t": 5.0}, {"t": 9.0}], [{"t": 5.0}, {"t": 9.0}, {"t": 14.0}], 30)
        self.assertEqual([(c["kind"], c["start"], c["end"], c["hides"]) for c in cues], [("punch-in", 5.0, 9.0, [5.0, 9.0])])


class Streams(Files):
    def test_files_recorded_alongside_are_cut_on_the_same_frames(self):
        tone = np.sin(np.arange(4 * 48000) * 0.05) * 0.3
        mic, desk = wav(self.dir / "mic.wav", voice([(0.3, 0.9), (1.5, 2.1), (3.0, 3.6)], 4)), wav(self.dir / "desk.wav", tone)
        src = video(self.dir / "cam.mov", mic, 4, 30)
        ffmpeg("-i", video(self.dir / "s.mov", None, 4, 30), "-vf", "tpad=start=6:color=black", "-c:v", "libx264", "-crf", "12", self.dir / "screen.mp4")
        ranges = self.write("r.json", [[0.2, 1.0], [1.4, 2.2], [2.9, 3.7]])
        spec = {"screen": {"source": "screen.mp4", "offset": 0.2, "cover": [[1.4, 1.8]]},
                "desk": {"source": "desk.wav", "audio": 0, "volume": 0.5, "duck": True, "cover": [[1.4, 1.8]]}}
        code, out = self.render(ranges, "--source", src, "--out", self.dir / "cut.mp4", "--asr", "off", "--streams", self.write("streams.json", spec))
        self.assertEqual(code, 0, out)
        want = [*range(6, 30), *range(42, 66), *range(87, 111)]
        self.assertEqual(frame_numbers(self.dir / "cut.mp4"), want)
        self.assertEqual(frame_numbers(self.dir / "screen.mp4"), [0 if 42 <= n <= 54 else n for n in want])
        import soundfile
        x, sr = soundfile.read(self.dir / "desk.wav")
        self.assertEqual(len(x), round(len(want) / 30 * 48000))
        self.assertLess(abs(x[int(0.85 * sr):int(1.15 * sr)]).max(), 0.001)  # covered

    def test_a_stream_that_ends_early_stops(self):
        src = video(self.dir / "cam.mov", wav(self.dir / "m.wav", voice([(0.3, 0.9), (2.0, 2.6)], 3)), 3, 30)
        video(self.dir / "face.mp4", None, 2, 30)
        with self.assertRaisesRegex(SystemExit, "stream face has .* frames, the cut has 48"):
            self.render(self.write("r.json", [[0.2, 1.0], [1.9, 2.7]]), "--source", src, "--out", self.dir / "cut.mp4", "--asr", "off",
                        "--streams", self.write("s.json", {"face": {"source": "face.mp4"}}))


class Timeline(Files):
    def fcpxml(self, tc, fps=30, rate="30"):
        folder = self.dir / "a & b"
        folder.mkdir(exist_ok=True)
        src = folder / "cam 01.mov"
        ffmpeg("-f", "lavfi", "-i", f"testsrc2=s=160x90:r={rate}:d=3", "-timecode", tc, "-c:v", "libx264", "-preset", "ultrafast", src)
        plan = self.write("r.json", {"source": str(src), "keep": [{"in": 0.5, "out": 1.0}, {"gap": 0.5, "label": "Q&A"}, {"in": 2.0, "out": 2.5}]})
        out = self.dir / "cut.fcpxml"
        self.render(plan, "--no-render", "--fcpxml", out)
        return src, plan, out

    def test_camera_timecode_and_paths_survive(self):
        src, plan, out = self.fcpxml("01:00:00:00")
        root = ElementTree.parse(out).getroot()
        asset, clips = root.find(".//asset"), root.findall(".//asset-clip")
        self.assertEqual(asset.get("start"), "3600s")
        self.assertEqual([c.get("start") for c in clips], ["7201/2s", "3602s"])
        self.assertEqual(asset.find("media-rep").get("src"), src.resolve().as_uri())
        self.assertIn("a%20%26%20b", asset.find("media-rep").get("src"))
        self.assertEqual((asset.get("name"), asset.get("hasAudio")), ("cam 01.mov", None))

    def test_drop_frame_timecode_counts_real_frames(self):
        _, _, out = self.fcpxml("01:00:00;00", 29.97, "30000/1001")
        asset = ElementTree.parse(out).getroot().find(".//asset")
        self.assertEqual(asset.get("start"), "8999991/2500s")  # 107892 frames at 30000/1001

    def test_a_clip_one_frame_off_does_not_read_back(self):
        src, plan, out = self.fcpxml("01:00:00:00")
        d = {**edl.load(plan), "fps": 30.0}
        self.assertEqual(cr.read_back(out, d), [])
        out.write_text(out.read_text(encoding="utf-8").replace('start="3602s"', 'start="108061/30s"'), encoding="utf-8")
        self.assertEqual(cr.read_back(out, d), ["clip 3 start is frame 108061, not 108060"])


if __name__ == "__main__":
    unittest.main()
