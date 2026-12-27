"""Every style skill says what the creator thought of its proof piece."""
import pathlib
import re
import unittest

STATUS = re.compile(r"^Status: (accepted|changes asked|proof to send)\b.{15,}", re.M)


def missing(root):
    return [p.parent.name for p in sorted(pathlib.Path(root).glob("skills/style-*/SKILL.md")) if not STATUS.search(p.read_text(encoding="utf-8"))]


class StyleStatusTests(unittest.TestCase):
    def test_every_style_skill_has_a_status_line(self):
        self.assertEqual(missing(pathlib.Path(__file__).resolve().parents[1]), [])

    def test_a_style_with_only_numbers_is_named(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            skill = pathlib.Path(d) / "skills" / "style-loud" / "SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text("# Style: loud\n\nAcceptance: 40 cuts a minute.\n", encoding="utf-8")
            self.assertEqual(missing(d), ["style-loud"])


if __name__ == "__main__":
    unittest.main()
