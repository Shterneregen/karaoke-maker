from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from karaoke_app.application.services import diagnostics as service
from karaoke_app.infrastructure.media import diagnostics as tools
from karaoke_app.infrastructure.media.diagnostics_runner import present, whisper_files


OPTIONS = service.DiagnosticOptions("small", "htdemucs", "ru", "Automatic", "auto", "float16")


def runtime(cuda=False):
    return dict(python="3.10", errors={}, cuda=cuda, gpu="Test GPU", cuda_build="12.1" if cuda else None,
                packages=dict(torch="2", yt_dlp="installed", librosa="installed"),
                cpu_types=["int8", "float32"], cuda_types=["float16", "float32"],
                models={"Whisper": dict(found=3, total=3), "Demucs": dict(found=1, total=1),
                        "ru": dict(found=2, total=3)})


class DiagnosticsTests(unittest.TestCase):
    def test_incompatible_javascript_is_an_issue(self):
        js = service.youtube_tools.JavaScript("", None, "Node.js 20.11.1 is incompatible")
        with (ThreadPoolExecutor(2) as pool, patch.object(service, "check_tool", return_value="8"),
              patch.object(service, "check_runtime", return_value=runtime()),
              patch.object(service.youtube_tools, "javascript", return_value=js)):
            rows = {r.name: r for r in service.Diagnostics(pool, OPTIONS).results()}
        self.assertEqual(rows["JavaScript"].status, "Unavailable")
        self.assertIn("20.11.1", rows["JavaScript"].detail)

    def test_cpu_only_fallback_and_partial_model(self):
        with ThreadPoolExecutor(2) as pool, patch.object(service, "check_tool", return_value="8.1"), \
                patch.object(service, "check_runtime", side_effect=lambda kind, *_: runtime() if kind == "cpu" else None):
            rows = {r.name: r for r in service.Diagnostics(pool, OPTIONS).results()}
        self.assertEqual(rows["CUDA runtime"].status, "Optional")
        self.assertIn("cpu / int8", rows["Generation"].detail)
        self.assertEqual(rows["Whisper"].status, "Cached")
        self.assertEqual(rows["Alignment"].status, "Not cached")
        self.assertIn("2/3", rows["Alignment"].detail)
        for device in ("cuda", "cpu"):
            row = service.generation_checks(replace(OPTIONS, device=device), {"cpu": runtime()})[0]
            self.assertEqual(row.status, "Error")

    def test_gpu_and_compute_capabilities(self):
        gpu = runtime(True)
        envs = {"cuda": gpu, "cpu": runtime()}
        self.assertIn("cuda / float16", service.generation_checks(OPTIONS, envs)[0].detail)
        gpu["cuda_types"] = ["float32"]
        self.assertEqual(service.generation_checks(OPTIONS, envs)[0].status, "Error")
        gpu["cuda"] = False
        self.assertIn("cpu / int8", service.generation_checks(OPTIONS, envs)[0].detail)
        self.assertEqual(service.generation_checks(OPTIONS, {"cuda": gpu})[0].status, "Error")
        self.assertEqual(replace(OPTIONS, alignment="Whisper").languages, ())
        self.assertEqual(replace(OPTIONS, language="ja").languages, ())

    def test_partial_failures_do_not_hide_other_components(self):
        with ThreadPoolExecutor(2) as pool, patch.object(service, "check_tool", side_effect=TimeoutError("timeout")), \
                patch.object(service, "check_runtime", return_value=runtime()):
            rows = service.Diagnostics(pool, OPTIONS).results()
        self.assertEqual(rows[0].status, "Error")
        self.assertIn("Whisper", [r.name for r in rows])
        with patch.object(tools.shutil, "which", return_value="ffmpeg"), \
                patch.object(tools, "_run", side_effect=["ffmpeg version 8", "... scale", "V libx264"]):
            with self.assertRaisesRegex(ValueError, "ass, aac"):
                tools.check_tool("ffmpeg", Event())

    def test_runtime_arguments_and_invalid_response(self):
        with TemporaryDirectory() as folder, patch.object(tools, "get_app_dir", return_value=Path(folder)):
            self.assertIsNone(tools.check_runtime("cuda", OPTIONS, Event()))
            python = Path(folder) / "runtimes/cpu/Scripts/python.exe"
            python.parent.mkdir(parents=True)
            python.touch()
            with patch.object(tools, "_run", return_value="invalid") as run:
                with self.assertRaisesRegex(ValueError, "Invalid diagnostics"):
                    tools.check_runtime("cpu", OPTIONS, Event())
                cmd = run.call_args.args[0]
                self.assertEqual(cmd[0], python)
                self.assertEqual(cmd[3:], ["small", "htdemucs", "cpu", "ru"])

    def test_empty_model_file_is_not_available(self):
        with TemporaryDirectory() as folder:
            for file in whisper_files(folder):
                file.touch()
                self.assertFalse(present(file))
                file.write_bytes(b"weights")
                self.assertTrue(present(file))
            self.assertFalse(present(None))
