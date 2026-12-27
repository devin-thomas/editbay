"""The resident clone worker and the job runner around it (tools/voice_clone_worker.py, tts_worker_runner.py)."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from voice_fixture import Voice, read_json, tool, write_json  # noqa: E402

import soundfile as sf  # noqa: E402


class Worker(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.voice = Voice(tmp.name).ready()
        self.dir = Path(tmp.name)

    def check(self, *extra):
        return tool("voice_clone_worker.py", "--ckpt-dir", self.voice.ckpt, "--profile", self.voice.home / "profile.json", "--check", *extra)

    def job(self, items, **extra):
        spec = read_json(self.voice.config)["tts"]["voices"]["creator-voice"]
        job = write_json(self.dir / "job.json", {"worker": spec["worker"], "lock": spec["lock"], "out_dir": str(self.dir / "job"),
                                                 "items": items, **extra})
        return tool("tts_worker_runner.py", job)

    def test_check_passes_without_torch_and_names_a_changed_reference(self):
        blocked = self.dir / "torch.py"
        blocked.write_text("raise ImportError('torch was imported')", encoding="utf-8")
        ok = tool("voice_clone_worker.py", "--ckpt-dir", self.voice.ckpt, "--profile", self.voice.home / "profile.json", "--check",
                  env={"PYTHONPATH": str(self.dir)})  # its own process: torch may already be imported here
        self.assertEqual(ok.returncode, 0, ok.stderr)
        wav = self.voice.home / "references" / "ref-short.wav"
        wav.write_bytes(wav.read_bytes()[:-1] + b"\x01")
        bad = self.check()
        self.assertEqual(bad.returncode, 1)
        self.assertIn("ref-short.wav", bad.stderr)
        self.assertIn("voice_refs.py cut", bad.stderr)

    def test_check_names_a_checkpoint_of_another_revision(self):
        self.voice.ckpt = self.voice.ckpt.parent
        self.assertIn("voice_profile.py setup", self.check().stderr)

    def test_a_job_writes_audio_and_the_voice_that_made_it(self):
        done = self.job([{"id": "a", "text": "Caf\u00e9 sentence one.", "seed": 5, "settings": {"language": "English", "non_streaming_mode": True}}])
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertGreater(sf.info(self.dir / "job" / "a.wav").duration, 1)
        result = read_json(self.dir / "job" / "results.json")["a"]
        self.assertEqual(result["voice"]["reference_id"], "ref-short")
        self.assertEqual(result["voice"]["model_revision"], self.voice.ckpt.name)
        self.assertTrue(result["echo_settings"]["non_streaming_mode"])

    def test_a_job_continues_and_says_again_whatever_changed(self):
        item = {"text": "Sentence one.", "seed": 5, "settings": {"language": "English"}}
        changes = [{"text": "Another job wrote this id."}, {"seed": 6}, {"settings": {"language": "English", "temperature": 0.5}},
                   {"voice_id": "voice-b"}, {}]
        first = [{**item, "id": f"s{i}"} for i in range(len(changes))]
        changed = [{**it, **change} for it, change in zip(first, changes)]
        self.assertIn("5/5 items", self.job(first).stdout)
        self.assertIn("0/5 items", self.job(first).stdout)
        self.assertIn("4/5 items", self.job(changed).stdout)
        reference = {"reference_audio_sha256": read_json(self.voice.home / "profile.json")["reference_audio_sha256"]}
        self.assertIn("5/5 items", self.job(changed, voice=reference).stdout)

    def test_one_failed_sentence_leaves_the_rest_done(self):
        done = self.job([{"id": "a", "text": "FAIL here."}, {"id": "b", "text": "Fine here."}])
        self.assertEqual(done.returncode, 1)
        self.assertIn("cannot say that", done.stdout)
        self.assertTrue((self.dir / "job" / "b.wav").exists())

    def test_a_silent_worker_is_ended_at_the_limit(self):
        done = self.job([{"id": "a", "text": "HANG here."}], request_timeout_s=3)
        self.assertEqual(done.returncode, 1)
        self.assertIn("nothing for 3 s", done.stderr)
        self.assertFalse((self.dir / "gpu.lock").exists())

    def test_a_worker_with_another_voice_is_named(self):
        done = self.job([{"id": "a", "text": "Hello."}], voice={"reference_id": "ref-long"})
        self.assertEqual(done.returncode, 1)
        self.assertIn("reference_id is 'ref-short', the job asks for 'ref-long'", done.stderr)


if __name__ == "__main__":
    unittest.main()
