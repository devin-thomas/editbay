"""Overlays against the footage (tools/face_clear.py) and faces and gestures in it (tools/faces.py)."""
import json, subprocess, sys, tempfile, unittest
from pathlib import Path

import cv2
import numpy as np

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
import face_clear, faces
from ffpin import FFMPEG

W, H, FPS = 320, 180, 30


def film(path, frames, pix="bgr24", codec=("-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p")):
    data = np.stack(frames).astype(np.uint8).tobytes()
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", pix, "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                    *codec, str(path)], input=data, check=True)


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def save(self, name, data):
        (self.dir / name).write_text(json.dumps(data), encoding="utf-8")
        return self.dir / name

    def run_tool(self, tool, *args):
        r = subprocess.run([sys.executable, str(TOOLS / tool), *map(str, args)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertNotIn("Traceback", r.stderr)
        self.out = r.stdout + r.stderr
        return r.returncode


class CaptionTests(Case):
    def render(self, white_from=None, white_to=None):
        out = []
        for i in range(3 * FPS):
            shade = 250 if white_from is not None and white_from <= i / FPS < white_to else 25
            img = np.full((H, W, 3), shade, np.uint8)
            cv2.putText(img, "read this", (60, 150), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (255, 255, 255), 2)
            out.append(img)
        film(self.dir / "r.mp4", out)
        return self.save("text.json", {"canvas": [W, H], "dwell": [{"text": "read this", "start": 0, "end": 3, "box": [55, 120, 235, 160], "colour": [255, 255, 255]}]})

    def test_white_text_over_a_white_page_fails_at_its_time(self):
        text = self.render(1.0, 2.0)
        self.assertEqual(self.run_tool("face_clear.py", "--mode", "captions", "--render", self.dir / "r.mp4", "--text", text), 1)
        self.assertIn("1.25s \"read this\" does not stand off", self.out)
        self.assertNotIn("0.50s", self.out)

    def test_the_same_text_over_a_dark_shot_passes_and_a_mouth_fails(self):
        args = ("--mode", "captions", "--render", self.dir / "r.mp4", "--text", self.render())
        self.assertEqual(self.run_tool("face_clear.py", *args), 0, self.out)
        face = lambda y0, y1: self.save("faces.json", {"samples": [{"t": t / 2, "faces": [[0.3, y0, 0.6, y1, 5]]} for t in range(7)]})
        self.assertEqual(self.run_tool("face_clear.py", *args, "--faces", face(0.45, 0.95)), 1)
        self.assertIn("covers the mouth", self.out)
        self.assertEqual(self.run_tool("face_clear.py", *args, "--faces", face(0.05, 0.5)), 0, self.out)

    def words(self, colour, opacity=1.0, box=(55, 120, 235, 160)):
        """A burned caption as text_check writes it down."""
        word = {"text": "read", "box": list(box), "inks": [[*colour, opacity]]}
        return self.save("cap.json", {"canvas": [W, H], "dwell": [{"text": "read this", "caption": True, "start": 0, "end": 3, "box": list(box),
                                                                   "colour": [255, 255, 255], "words": [word]}]})

    def test_a_grey_caption_that_fades_into_the_shot_fails_and_a_white_one_passes(self):
        self.render()
        args = ("--mode", "captions", "--render", self.dir / "r.mp4", "--text")
        self.assertEqual(self.run_tool("face_clear.py", *args, self.words((110, 110, 110), 0.6)), 1)
        self.assertIn('"read" does not stand off', self.out)
        self.assertIn("hf_scaffold.py --captions", self.out)
        self.assertEqual(self.run_tool("face_clear.py", *args, self.words((255, 255, 255))), 0, self.out)

    def test_a_caption_on_the_face_fails_and_one_beside_it_passes(self):
        """The forehead counts too, a box set by hand counts as the face, and a wide source is mapped onto its render."""
        self.render()
        args = ("--mode", "captions", "--render", self.dir / "r.mp4", "--text", self.words((255, 255, 255)), "--faces")
        face = lambda y0, y1, **more: self.save("faces.json", {"samples": [{"t": t / 2, "faces": [[0.3, y0, 0.6, y1, 5]]} for t in range(7)], **more})
        self.assertEqual(self.run_tool("face_clear.py", *args, face(0.8, 1.0)), 1)
        self.assertIn("of the face", self.out)
        self.assertEqual(self.run_tool("face_clear.py", *args, face(0.1, 0.6)), 0, self.out)
        by_hand = self.save("faces.json", {"samples": [{"t": 0, "faces": []}], "keep_clear": [0.3, 0.6, 0.6, 0.95]})
        self.assertEqual(self.run_tool("face_clear.py", *args, by_hand), 1)
        self.assertIn("of the face", self.out)

    def test_both_sides_of_a_cut_are_sampled(self):
        times = face_clear.text_times(1.0, 1.6, [1.3, 5.0])
        self.assertTrue({1.26, 1.34} <= set(times))
        self.assertTrue(all(1.0 < t < 1.6 for t in times))


class OverlayTests(Case):
    def layer(self, path_y):
        frames = []
        for y in path_y:
            img = np.zeros((H, W, 4), np.uint8)
            cv2.rectangle(img, (140, int(y)), (180, int(y) + 50), (0, 200, 255, 255), -1)
            frames.append(img)
        film(self.dir / "o.mov", frames, "bgra", ("-c:v", "qtrle"))
        return self.dir / "o.mov"

    def test_a_jump_that_leaves_the_top_fails_with_its_frames(self):
        jump = lambda top: [120 - (120 - top) * np.sin(np.pi * i / 30) for i in range(31)]
        self.assertEqual(self.run_tool("face_clear.py", "--mode", "overlay", "--overlay", self.layer(jump(-20))), 1)
        self.assertRegex(self.out, r"frames 1[0-2]-1[89]|frames 1[0-2]-20")
        self.assertIn("cut off at the top", self.out)
        self.assertEqual(self.run_tool("face_clear.py", "--mode", "overlay", "--overlay", self.layer(jump(20))), 0, self.out)

    def test_coming_in_and_leaving_through_an_edge_is_fine(self):
        self.assertEqual(self.run_tool("face_clear.py", "--mode", "overlay", "--overlay", self.layer(np.linspace(-60, 190, 40))), 0, self.out)

    def test_a_layer_over_the_face_or_in_another_place_fails(self):
        still = self.layer([60] * 10 + [90] * 10)
        faces_json = self.save("faces.json", {"samples": [{"t": 0.0, "faces": [[0.4, 0.3, 0.6, 0.6, 5]]}]})
        self.assertEqual(self.run_tool("face_clear.py", "--mode", "overlay", "--overlay", still, "--faces", faces_json), 1)
        self.assertIn("covers the face", self.out)
        self.assertEqual(self.run_tool("face_clear.py", "--mode", "overlay", "--overlay", still, "--same", "0.1:0.5"), 1)
        self.assertIn("16.7% of the height", self.out)
        self.assertEqual(self.run_tool("face_clear.py", "--mode", "overlay", "--overlay", still, "--same", "0.1:0.2"), 0, self.out)


class ColourTests(Case):
    def test_a_plate_that_renders_darker_fails(self):
        shade = lambda v: [np.full((H, W, 3), (v, v, v + 20), np.uint8)] * FPS
        film(self.dir / "plate.mp4", shade(120)), film(self.dir / "same.mp4", shade(120)), film(self.dir / "dark.mp4", shade(108))
        args = ("--mode", "colour", "--source", self.dir / "plate.mp4", "--render")
        self.assertEqual(self.run_tool("face_clear.py", *args, self.dir / "same.mp4"), 0, self.out)
        self.assertEqual(self.run_tool("face_clear.py", *args, self.dir / "dark.mp4"), 1)
        self.assertIn("matrix-only", self.out)


class PeopleTests(unittest.TestCase):
    def test_two_stray_patterns_are_not_a_face_and_a_short_visit_is(self):
        """Measured on a drawn speaker over a moving gradient: 2 of 34 samples held a "face", each somewhere else."""
        blank = [{"t": t / 2, "faces": []} for t in range(32)]
        at = lambda t, x: {"t": t, "faces": [[x, 0.2, x + 0.1, 0.3, 4]]}
        self.assertFalse(faces.believable([*blank, at(16, 0.1), at(16.5, 0.6)]))
        self.assertTrue(faces.believable([*blank, at(16, 0.1), at(16.5, 0.12)]))
        self.assertTrue(faces.believable([*blank[:3], at(2, 0.1)]))

    def samples(self):
        left, right = [0.1, 0.3, 0.3, 0.6, 5], [0.7, 0.3, 0.88, 0.6, 5]
        return [{"t": t / 2, "faces": [left, right] if t >= 10 else [left]} for t in range(20)]

    def test_two_people_need_a_choice_for_the_crop(self):
        res, undecided = faces.summarise(self.samples(), 0.5, 0.12, [])
        self.assertEqual(undecided, [[5.0, 9.5]])
        self.assertNotIn("crop_9x16", res)
        self.assertEqual(res["several"]["share"], 0.5)
        self.assertGreater(res["keep_clear"][2], 0.88)  # both faces stay clear

    def test_the_crop_follows_the_person_named_for_each_range(self):
        res, undecided = faces.summarise(self.samples(), 0.5, 0.12, faces.parse_follow("5-10=right"))
        self.assertEqual(undecided, [])
        at = {c["t"]: c["x0"] for c in res["crop_9x16"]}
        self.assertLess(at[4.5], 0.1)
        self.assertGreater(at[5.0], 0.6)


def presenter(i, skin=(110, 160, 220), overlay=False, zoom=1.0, grade=False):
    """A drawn head and shoulders that sways, over a plain wall with a lamp: no detector of faces finds it."""
    img = np.full((H, W, 3), (70, 45, 30), np.uint8)
    cv2.rectangle(img, (20, 20), (60, 90), (90, 120, 60), -1)
    x = 160 + int(4 * np.sin(i / 6))
    cv2.rectangle(img, (x - 50, 118), (x + 50, H), (160, 105, 50), -1)
    cv2.circle(img, (x, 84), 28, skin, -1)
    cv2.circle(img, (x - 10, 78), 3, (40, 40, 40), -1)
    if zoom > 1:
        big = cv2.resize(img, None, fx=zoom, fy=zoom)
        dy, dx = (big.shape[0] - H) // 2, (big.shape[1] - W) // 2
        img = big[dy:dy + H, dx:dx + W]
    if grade:
        img = np.clip(img * 0.8 + 25, 0, 255).astype(np.uint8)
    if overlay:
        cv2.rectangle(img, (125, 60), (235, 125), (245, 245, 245), -1)
    return img


class NoFaceTests(Case):
    """Footage in which no face is found: the gate works from the frame."""

    def take(self, name="take.mp4", **how):
        film(self.dir / name, [presenter(i, **how) for i in range(2 * FPS)])
        return self.dir / name

    def map(self, take, *args):
        self.assertEqual(self.run_tool("faces.py", take, "--json", self.dir / "map" / "faces.json", *args), 0, self.out)
        return json.loads((self.dir / "map" / "faces.json").read_text(encoding="utf-8"))

    def test_a_head_no_detector_knows_is_found_by_its_skin_tone(self):
        found = self.map(self.take())
        self.assertEqual((found["detected_in"], found["found_by"]), ("0/4", "skin tone"), self.out)
        x0, y0, x1, y1 = found["keep_clear"]
        self.assertTrue(x0 < 0.42 and x1 > 0.58 and y0 < 0.33 and 0.60 < y1 < 0.75, found["keep_clear"])

    def test_with_nobody_found_the_middle_is_kept_clear_and_said(self):
        take = self.take(skin=(200, 60, 60))
        found = self.map(take)
        self.assertEqual((found["found_by"], found["keep_clear"]), ("centred speaker", faces.CENTRED["landscape"]))
        self.assertIn("--speaker X0,Y0,X1,Y1", self.out)
        self.assertEqual(self.map(take, "--speaker", "0.1,0.2,0.4,0.7")["keep_clear"], [0.1, 0.2, 0.4, 0.7])

    def test_a_card_over_the_speaker_fails_through_a_grade_and_a_punch_in(self):
        take = self.take()
        self.map(take)
        check = lambda name, **how: self.run_tool("face_clear.py", "--source", take, "--render", self.take(name, **how), "--faces",
                                                  self.dir / "map" / "faces.json", "--mode", "area")
        for name, how in (("same", {}), ("graded", {"grade": True}), ("punched", {"zoom": 1.12, "grade": True})):
            self.assertEqual(check(f"{name}.mp4", **how), 0, f"{name}: {self.out}")
            self.assertEqual(check(f"{name}-card.mp4", overlay=True, **how), 1, f"{name}: {self.out}")
            self.assertIn("COVERED near 0.00s", self.out)


class GestureTests(Case):
    def test_the_lowest_point_of_a_hand_bob_is_found(self):
        rng = np.random.default_rng(3)
        room, hand = rng.integers(40, 80, (H, W, 3), np.uint8), rng.integers(0, 255, (12, 12, 3), np.uint8)
        hand = cv2.resize(hand, (48, 48), interpolation=cv2.INTER_NEAREST)
        frames = []
        for i in range(45):
            img, y = room.copy(), int(round(70 + 40 * np.sin(2 * np.pi * (i - 5) / 40)))  # lowest at frame 15, highest at 35
            img[y:y + 48, 130:178] = hand
            frames.append(img)
        film(self.dir / "bob.mp4", frames)
        code = self.run_tool("faces.py", self.dir / "bob.mp4", "--gesture", "0.4,0.27,0.56,0.55", "--json", self.dir / "g.json")
        self.assertEqual(code, 0, self.out)
        found = json.loads((self.dir / "g.json").read_text(encoding="utf-8"))["extremes"]
        at = {x["kind"]: x["frame"] for x in found if x["kind"] in ("lowest", "highest")}
        self.assertLessEqual(abs(at["lowest"] - 15), 1, found)
        self.assertLessEqual(abs(at["highest"] - 35), 1, found)


if __name__ == "__main__":
    unittest.main()
