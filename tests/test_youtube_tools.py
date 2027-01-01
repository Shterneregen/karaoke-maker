import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from karaoke_app.core import config
from karaoke_app.infrastructure import youtube_tools as tools
from karaoke_app.infrastructure.media import instrumental, pipeline


class YouTubeToolsTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        env = patch.multiple(config, APP_DIR=root, CONFIG_PATH=root / "config.json", PORTABLE=False)
        env.start()
        self.addCleanup(env.stop)
        self.release = tools.Release("2026.12.12", 4, hashlib.sha256(b"test").hexdigest())

    def test_release_validation_and_no_downgrade(self):
        with patch.object(tools.requests, "get") as get:
            asset = dict(name="yt-dlp.exe", size=4, digest="sha256:" + self.release.digest)
            get.return_value.__enter__.return_value.json.return_value = dict(
                tag_name=self.release.tag, assets=[asset])
            self.assertEqual(tools.latest(), self.release)
            self.assertTrue(self.release.available("2026.9.9"))
            self.assertFalse(self.release.available("2027.01.01"))
            self.assertFalse(self.release.available(self.release.tag))
            asset["digest"] = None
            with self.assertRaises(ValueError):
                tools.latest()

    def test_javascript_minimum_and_managed_priority(self):
        deno = config.APP_DIR / "deno.exe"
        node = config.APP_DIR / "node.exe"
        for path in (deno, node):
            path.touch()
        with patch.object(tools.shutil, "which", side_effect=lambda name: str(config.APP_DIR / name)), \
                patch.object(tools, "version", side_effect=["deno 2.2.9", "v20.11.1", "v22.0.0", "deno 2.3.0"]):
            js = tools.javascript()
            self.assertIsNone(js.path)
            self.assertIn("22.0.0", js.detail)
            self.assertIn("2.3.0", js.detail)
            node.write_bytes(b"new")
            self.assertEqual(tools.javascript().path, node)
            managed = tools.components.DENO.folder / "deno.exe"
            managed.parent.mkdir(parents=True)
            managed.touch()
            for portable in (True, False):
                with patch.object(config, "PORTABLE", portable):
                    self.assertEqual(tools.javascript().path, managed)
                    cmd = instrumental._youtube_command(Path("python"))
                    self.assertIn(f"deno:{managed}", cmd)
                    self.assertLess(cmd.index("--no-js-runtimes"), cmd.index("--js-runtimes"))

    def test_latest_deno_validates_windows_asset(self):
        asset = dict(name=tools.components.DENO_ASSET, size=100, digest="sha256:" + self.release.digest)
        with patch.object(tools.requests, "get") as get:
            get.return_value.__enter__.return_value.json.return_value = dict(tag_name="v3.0.1", assets=[asset])
            package = tools.latest_deno()
            self.assertEqual(tools.deno_version(package), (3, 0, 1))
            self.assertEqual(package.folder, tools.components.DENO.folder)
            asset["digest"] = "bad"
            with self.assertRaises(ValueError):
                tools.latest_deno()

    def test_failed_checks_preserve_previous_executable(self):
        target = tools.executable()
        target.parent.mkdir(parents=True)
        target.write_bytes(b"old")
        with (patch.object(tools, "active_version", return_value="2025.10.01"),
              patch.object(tools.requests, "get") as get, patch.object(tools, "version") as version):
            response = get.return_value.__enter__.return_value
            response.iter_content.return_value = [b"oops"]
            with self.assertRaisesRegex(ValueError, "verification"):
                tools.install(self.release)
            version.assert_not_called()
            self.assertEqual(target.read_bytes(), b"old")
            response.iter_content.return_value = [b"test"]
            version.return_value = "2024.01.01"
            with self.assertRaisesRegex(ValueError, "Version"):
                tools.install(self.release)
            self.assertEqual(target.read_bytes(), b"old")
            version.return_value = self.release.tag
            tools.install(self.release)
            self.assertEqual(target.read_bytes(), b"test")
            for portable in (True, False):
                with patch.object(config, "PORTABLE", portable):
                    self.assertEqual(instrumental._youtube_command(Path("python"))[0], target)

    def test_request_history_excludes_raw_errors_and_urls(self):
        def fail(cmd, log, cwd):
            log("ERROR: Sign in to confirm https://example.com/?token=secret")
            raise pipeline.PipelineError("private lyrics")

        with patch.object(pipeline, "_run_process", side_effect=fail):
            with self.assertRaises(pipeline.PipelineError):
                pipeline._run(["python", "-m", "yt_dlp", "--skip-download", "secret"], Mock())
        tools.desktop.record_event("YouTube Update", "OK")
        last, history = tools.history()
        self.assertIn("Analysis", last)
        self.assertIn("Analysis", history)
        self.assertIn("requires sign-in", history)
        self.assertNotIn("secret", history)
        self.assertNotIn("lyrics", history)

    def test_offline_checks_keep_local_results(self):
        tools.desktop.update_preferences(log_checks=False)
        with (patch.object(tools, "active_version", return_value="2026.01.01"),
              patch.object(tools, "javascript", return_value=tools.JavaScript("", None, "Install Deno")),
              patch.object(tools.requests, "get", side_effect=tools.requests.Timeout())):
            report, release, deno = tools.check()
            self.assertEqual(deno, tools.components.DENO)
            self.assertIsNone(release)
            self.assertIn("2026.01.01", report)
            self.assertIn("Install Deno", report)
            self.assertIn("timed out", report)
            self.assertEqual(tools.history(), ("", ""))

    def test_network_checks_classify_without_logging_secrets(self):
        with patch.object(tools.requests, "get") as get:
            response = Mock()
            response.__enter__ = Mock(return_value=response)
            response.__exit__ = Mock(return_value=False)
            response.status_code = 403
            get.side_effect = [tools.requests.exceptions.SSLError("secret"), response,
                               tools.requests.exceptions.ProxyError("secret")]
            result = tools.network_check()
            self.assertIn("TLS", result)
            self.assertIn("HTTP 403", result)
            self.assertIn("Proxy", result)
            self.assertNotIn("secret", result)

    def test_cooldown_blocks_other_operations_until_expiry(self):
        for message, seconds in [("HTTP Error 429", 300), ("not a bot", 900)]:
            def fail(cmd, log, cwd):
                log("ERROR: " + message)
                raise pipeline.PipelineError("Command exited with code 1: private")

            with (patch.object(tools, "monotonic", return_value=10) as clock,
                  patch.object(tools, "pause", tools.RequestPause())):
                with self.assertRaises(pipeline.PipelineError):
                    tools.run(fail, ["--skip-download"], Mock(), None)
                self.assertIn("exit 1", tools.history()[0])
                clock.return_value += seconds - 1
                process = Mock()
                with self.assertRaisesRegex(pipeline.PipelineError, "00:01"):
                    tools.run(process, ["--write-subs"], Mock(), None)
                process.assert_not_called()
                clock.return_value += 1
                tools.run(process, ["--write-subs"], Mock(), None)
                process.assert_called_once()
