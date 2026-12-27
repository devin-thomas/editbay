"""hf_pin_check.py's measurements, on drawn versions of the fixture: a good render passes and each known render fault fails."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import hf_pin_check as pin  # noqa: E402

W, H = pin.SMALL


def flat(colour):
    return bytes(colour) * (W * H)


def drawn():
    """The fixture as a correct render shows it, at the size the checks read."""
    shots = []
    for i in range(pin.FPS * pin.SECONDS):
        if i == pin.FLASH:
            shot = flat((255, 255, 255))
        elif i < pin.ALPHA_START:
            shot = flat(pin.graded(pin.CLIPS["a" if i < 60 else "b"][1]))
        else:
            shot = (bytes(pin.GROUND) * (W // 2) + bytes(pin.ALPHA_COLOUR) * (W // 2)) * H
        shot = bytearray(shot)
        for y in range(int(0.82 * H), int(0.93 * H)):
            shot[(y * W + 6) * 3:(y * W + 60) * 3] = bytes((255, 255, 255)) * 54
        shots.append(bytes(shot))
    return shots


class MeasureTests(unittest.TestCase):
    def failed(self, shots):
        return [c["check"] for c in pin.measure(shots) if not c["ok"]]

    def test_a_correct_render_passes(self):
        self.assertEqual(self.failed(drawn()), [])

    def test_an_ungraded_first_frame_fails(self):
        shots = drawn()
        shots[60] = flat(pin.CLIPS["b"][1])
        self.assertEqual(self.failed(shots), ["first frame of each clip"])

    def test_an_empty_first_frame_of_a_transparent_clip_fails(self):
        shots = drawn()
        shots[pin.ALPHA_START] = flat(pin.GROUND)
        self.assertEqual(self.failed(shots), ["first frame of each clip"])

    def test_a_flash_held_for_two_frames_fails(self):
        shots = drawn()
        shots[pin.FLASH + 1] = shots[pin.FLASH]
        self.assertEqual(self.failed(shots), ["one-frame flash"])

    def test_a_lost_frame_fails(self):
        self.assertEqual(self.failed(drawn()[:-1]), ["frame count"])

    def test_the_fixture_is_a_project_with_every_file_it_names(self):
        import hf_project
        with tempfile.TemporaryDirectory() as folder:
            pin.build(folder)
            self.assertEqual(hf_project.referenced_files(folder)[1], [])
            self.assertEqual(hf_project.editbay_lint(folder)["findings"], [])
            first = pin.frames(str(Path(folder) / "assets/a.mp4"))[0]
            self.assertLess(pin.apart(first, flat(pin.CLIPS["a"][1])), 6)

    def test_the_command_reads_a_finished_render(self):
        with tempfile.TemporaryDirectory() as folder:
            film = Path(folder) / "render.mp4"
            subprocess.run([pin.FFMPEG, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(pin.FPS), "-i", "-",
                            "-vf", f"scale={pin.W}:{pin.H}:flags=neighbor", "-crf", "8", "-pix_fmt", "yuv444p", str(film)], input=b"".join(drawn()), check=True)
            done = subprocess.run([sys.executable, str(ROOT / "tools/hf_pin_check.py"), "--file", str(film), "--out", folder],
                                  capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_version_is_rendered_and_its_loudness_read(self):
        """The whole command in its own environment, with a stand-in for the renderer."""
        with tempfile.TemporaryDirectory() as folder:
            tools, film = Path(folder) / "tools", Path(folder) / "film.mp4"
            shutil.copytree(ROOT / "tools", tools, ignore=shutil.ignore_patterns("__pycache__"))
            pin.build(str(Path(folder) / "fixture"))
            subprocess.run([pin.FFMPEG, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(pin.FPS), "-i", "-",
                            "-i", str(Path(folder) / "fixture/assets/mix.wav"), "-vf", f"scale={pin.W}:{pin.H}:flags=neighbor", "-crf", "8",
                            "-pix_fmt", "yuv444p", str(film)], input=b"".join(drawn()), check=True)
            (tools / "hf.py").write_text(f"import shutil, sys\nshutil.copy({str(film)!r}, sys.argv[sys.argv.index('-o') + 1])\n", encoding="utf-8")
            done = subprocess.run([shutil.which("uv"), "run", "-q", str(tools / "hf_pin_check.py"), "--versions", "0.8.79", "--out", str(Path(folder) / "out")],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace")
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertRegex(done.stdout, r"sound: mix -\d.* LUFS.*render -\d")


if __name__ == "__main__":
    unittest.main()
