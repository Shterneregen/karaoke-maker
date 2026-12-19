import subprocess
import sys
import time
import unittest
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from karaoke_app.application.services.generation_service import GenerationService, PairUpdate
from karaoke_app.core.config import AppConfig
from karaoke_app.infrastructure.media import pipeline, instrumental
from karaoke_app.infrastructure.media.generation_job import GenerationCancelled, GenerationJob, clean_interrupted, staging
from karaoke_app.infrastructure.media.instrumental import SongPair


class CancellationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / "output"
        self.output.mkdir()
        self.source = self.root / "song.wav"
        self.source.write_bytes(b"source")
        self.queue = Queue()
        self.service = GenerationService(AppConfig(output_dir=str(self.output)), self.queue)
        self.service.set_audio(str(self.source))

    def test_silent_process_stops_before_cleanup_and_retry(self):
        marker = self.root / "started"
        existing = self.output / "song"
        existing.mkdir()
        original = existing / "original"
        original.write_bytes(b"saved")
        other = self.output / ".karaoke-other"
        other.mkdir()

        def run(source, cfg, log, model, stage, *args):
            script = ("from pathlib import Path; import time; "
                      "f = open('partial', 'wb'); "
                      f"Path({str(marker)!r}).touch(); time.sleep(20)")
            pipeline._run([sys.executable, "-c", script], log, cwd=str(stage))

        with patch.object(pipeline, "_generate_project", side_effect=run):
            self.assertTrue(self.service.start_generation("").started)
            deadline = time.monotonic() + 6
            while not marker.exists() and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertTrue(self.service.cancel(), list(self.queue.queue))
            self.assertFalse(self.service.cancel())
            self.service.job_thread.join(8)
        self.assertTrue(marker.exists())
        self.assertFalse(self.service.is_running())
        events = [e for e in self.queue.queue if isinstance(e, PairUpdate)]
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0].cancelled)
        self.assertFalse(events[0].error)
        self.assertIsNone(self.service.last_project_dir)
        self.assertCountEqual(self.output.iterdir(), [other, existing])
        self.assertEqual(original.read_bytes(), b"saved")
        self.assertEqual(self.source.read_bytes(), b"source")
        with patch.object(pipeline, "_generate_project"):
            self.assertTrue(self.service.start_generation("").started)
            self.service.job_thread.join(3)
        self.assertEqual(self.service.last_project_dir, self.output / "song (2)")
        self.assertFalse(self.service.cancel())

    def test_interrupted_job_cleanup_skips_live_and_unrelated_folders(self):
        script = """
import os, sys
from pathlib import Path
from karaoke_app.infrastructure.media.generation_job import staging
with staging(Path(sys.argv[1]), ".retime-", print) as folder:
    (folder / "partial").touch()
    os._exit(17)
"""
        result = subprocess.run([sys.executable, "-c", script, str(self.output)], timeout=10)
        self.assertEqual(result.returncode, 17)
        abandoned, = self.output.iterdir()
        self.assertTrue((abandoned / "partial").exists())
        other = self.output / ".retime-unrelated"
        other.mkdir()
        (other / ".karaokemaker-job").write_text("unrelated")
        with staging(self.output, ".alternative-", print) as active:
            self.assertFalse(abandoned.exists())
            clean_interrupted(self.output, print)
            self.assertTrue(active.exists())
            self.assertTrue(other.exists())
        self.assertEqual(list(self.output.iterdir()), [other])

    def test_cancel_after_staged_reference(self):
        started, release = Event(), Event()

        def staged(ref, cfg, *args, **kwargs):
            folder = Path(cfg.output_dir)
            work = folder / "work"
            work.mkdir(parents=True)
            result = pipeline.publish_project(work, folder, "reference")
            started.set()
            release.wait(5)
            (result / "transcript").mkdir()
            (result / "transcript/karaoke.words.json").write_text('{"schema_version":2,"lines":[{"text":"Test"}]}')
            return result

        with patch.object(instrumental.shutil, "which", return_value="ffmpeg"), \
                patch.object(instrumental, "generate_karaoke", side_effect=staged):
            self.service.start_pair(SongPair(str(self.source), None, None))
            try:
                self.assertTrue(started.wait(3))
                self.assertTrue(self.service.cancel(), list(self.queue.queue))
            finally:
                release.set()
                self.service.job_thread.join(4)
        self.assertEqual(list(self.output.iterdir()), [])
        self.assertTrue(list(self.queue.queue)[-1].cancelled)

    def test_publish_is_the_point_of_no_return(self):
        stage = self.root / "stage"
        stage.mkdir()
        job = GenerationJob(self.output)
        with job.scope():
            self.assertTrue(job.cancel())
            with self.assertRaises(GenerationCancelled):
                pipeline.publish_project(stage, self.output, "song")
        self.assertTrue(stage.is_dir())
        job = GenerationJob(self.output)
        with job.scope():
            project = pipeline.publish_project(stage, self.output, "song")
            self.assertFalse(job.cancel())
        self.assertTrue(project.is_dir())
