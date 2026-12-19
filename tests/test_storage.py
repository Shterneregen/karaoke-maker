import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from karaoke_app.application.services.diagnostics import Check
from karaoke_app.core import config
from karaoke_app.infrastructure import desktop, storage
from karaoke_app.infrastructure.media import pipeline, diagnostics


class StorageTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        local = patch.object(config, "CONFIG_PATH", self.root / "config.json")
        local.start()
        self.addCleanup(local.stop)
        env = patch.dict(os.environ, TORCH_HOME=str(self.root / "torch"),
                         HF_HUB_CACHE=str(self.root / "hub"))
        env.start()
        self.addCleanup(env.stop)

    def test_selective_cache_removal_and_snapshot_validation(self):
        folder = self.root / "downloads/youtube/abcdefghijk"
        folder.mkdir(parents=True)
        for name in ("metadata.json", "video.json"):
            (folder / name).write_text(json.dumps(dict(video_id=folder.name, source_ext="webm")))
        for name in ("audio.wav", "audio.webm", "video.mp4", "user.txt"):
            (folder / name).write_bytes(b"media")
        entries = {item.kind: item for item in storage.inventory()}
        self.assertEqual(set(entries), {"Audio", "Video"})
        (folder / "video.mp4").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            storage.remove_entry(entries["Video"])
        storage.remove_entry(entries["Audio"])
        self.assertEqual({p.name for p in folder.iterdir()}, {"video.json", "video.mp4", "user.txt"})
        (folder / "video.json").write_text('{"video_id":"wrong"}')
        self.assertEqual(storage.inventory(), [])

    def test_shared_cache_and_private_models(self):
        torch, _ = storage.model_roots()
        torch.mkdir(parents=True)
        original = torch / "weights.th"
        original.write_bytes(b"abc")
        shared, = storage.inventory()
        with self.assertRaises(ValueError):
            storage.remove_entry(shared)
        storage.change_store(self.root)
        desktop.update_preferences(collapsed=True)
        private, hub = storage.model_roots()
        self.assertNotEqual(private, torch)
        snapshot = hub / "models--org--name/snapshots" / ("a" * 40)
        snapshot.mkdir(parents=True)
        (snapshot / "model.bin").write_bytes(b"weights")
        (snapshot / "lyrics.txt").write_text("keep")
        (snapshot / "other").mkdir()
        (snapshot / "other/model.bin").touch()
        entry, = storage.inventory()
        self.assertEqual(entry.size, 7)
        self.assertTrue(entry.removable)
        storage.remove_entry(entry)
        self.assertTrue((snapshot / "lyrics.txt").exists())
        self.assertTrue((snapshot / "other/model.bin").exists())
        self.assertFalse((snapshot / "model.bin").exists())
        storage.change_store(None)
        self.assertEqual(storage.model_environment(), {})
        self.assertTrue(desktop.preferences()["collapsed"])
        self.assertEqual(original.read_bytes(), b"abc")

    def test_custom_model_environment_for_ml_and_diagnostics(self):
        storage.change_store(self.root)
        expected = storage.model_environment()
        with patch.object(pipeline, "media_process") as process:
            process.return_value.__enter__.return_value.wait.return_value = 0
            for args in (["python", "-m", "demucs"], ["python", "fw_runner.py"], ["python", "ctc_runner.py"]):
                pipeline._run(args, lambda _: None)
                self.assertEqual(process.call_args.kwargs["env"]["TORCH_HOME"], expected["TORCH_HOME"])
        with patch.object(diagnostics.subprocess, "Popen") as process:
            child = process.return_value.__enter__.return_value
            child.communicate.return_value = (b"{}", b"")
            child.returncode = 0
            diagnostics._run(["python", "-B", "diagnostics_runner.py"], Event(), 1)
            self.assertEqual(process.call_args.kwargs["env"]["HF_HUB_CACHE"], expected["HF_HUB_CACHE"])

    def test_operation_uses_original_storage_after_settings_change(self):
        from karaoke_app.infrastructure.media.generation_job import GenerationJob, job_model_environment

        storage.change_store(self.root)
        env = storage.model_environment()
        with GenerationJob(self.root).scope():
            storage.change_store(None)
            self.assertEqual(job_model_environment(), env)
        self.assertEqual(job_model_environment(), {})

    def test_unmarked_model_directory_is_never_claimed(self):
        (self.root / "KaraokeMaker-models").mkdir()
        with self.assertRaises(OSError):
            storage.change_store(self.root)
        self.assertFalse(storage.private_root())

    def test_preferences_and_rotating_log_do_not_save_sensitive_details(self):
        desktop.preferences_path().write_text("bad")
        self.assertEqual(desktop.preferences(), {})
        desktop.update_preferences(sort="Name")
        self.assertEqual(desktop.preferences()["sort"], "Name")
        self.assertFalse(config.CONFIG_PATH.exists())
        checks = [Check("FFmpeg", "OK", "8.1 | private"),
                  Check("Demucs", "Error", "private"), Check("Whisper", "Cached", "private")]
        with patch.object(desktop, "LOG_LIMIT", 1):
            self.assertTrue(desktop.record_event("diagnostics", "issues", checks))
            desktop.record_event("export", "completed")
        previous = (desktop.log_folder() / "diagnostics.previous.jsonl").read_text()
        self.assertNotIn("private", previous)
        self.assertEqual(json.loads(previous)["checks"][0]["version"], "8.1")
        self.assertEqual(json.loads((desktop.log_folder() / "diagnostics.jsonl").read_text())["operation"], "export")
