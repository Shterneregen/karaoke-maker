import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from karaoke_app.core import config
from karaoke_app.infrastructure import desktop, network, youtube_tools
from karaoke_app.infrastructure.media import instrumental, pipeline, youtube_details
from karaoke_app.infrastructure.media.generation_job import GenerationJob


class NetworkTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        flags = patch.multiple(config, APP_DIR=root, CONFIG_PATH=root / "config.json")
        flags.start()
        self.addCleanup(flags.stop)
        self.route = network.Route(enabled=True, auth=True, username="user@name", password="secret:#")

    def test_service_profiles_and_snapshot(self):
        models = replace(self.route, port=8001)
        updates = replace(self.route, protocol="HTTP", port=8002)
        with patch.object(network, "proxy_credentials") as vault:
            vault.read.return_value = (models.username, models.password)
            network.save_routes({network.MODELS: models, network.UPDATES: updates})
            self.assertEqual(vault.write.call_count, 2)
            self.assertNotIn("secret", desktop.preferences_path().read_text())
            self.assertFalse(network.current().enabled)
            self.assertFalse(network.current(network.COMPONENTS).enabled)
            job = GenerationJob(config.APP_DIR)
            network.save_routes({network.MODELS: network.Route()})
            vault.delete.assert_called_once()
            self.assertFalse(network.current(network.MODELS).enabled)
            with job.scope():
                self.assertEqual(network.current(network.MODELS), models)
                self.assertEqual(network.current(network.UPDATES), updates)

    def test_component_resume_and_update_use_independent_routes(self):
        from karaoke_app.infrastructure import components
        import hashlib
        package = replace(components.MEDIA, size=6, sha256=hashlib.sha256(b"abcdef").hexdigest())
        target = config.APP_DIR / "part"
        target.write_bytes(b"abc")
        update = replace(self.route, protocol="HTTP", port=9000)
        with (network.using({network.COMPONENTS: self.route, network.UPDATES: update}),
              patch.object(network.requests, "get") as get):
            response = get.return_value.__enter__.return_value
            response.status_code = 206
            response.headers = {"Content-Range": "bytes 3-5/6"}
            response.iter_content.return_value = [b"def"]
            components.download(package, target, Mock(), Mock())
            self.assertEqual(get.call_args.kwargs["headers"]["Range"], "bytes=3-")
            self.assertEqual(get.call_args.kwargs["proxies"]["https"], self.route.url())
            get.side_effect = network.requests.exceptions.ProxyError("secret")
            for action in (youtube_tools.latest, youtube_tools.latest_deno):
                with self.assertRaises(network.requests.RequestException) as error:
                    action()
                self.assertNotIn("secret", str(error.exception))
                self.assertEqual(get.call_args.kwargs["proxies"]["https"], update.url())
            self.assertEqual(get.call_count, 3)

    def test_service_probes_only_check_selected_hosts(self):
        with patch.object(network, "get") as get:
            get.return_value.__enter__.return_value.status_code = 200
            for key, host in ((network.MODELS, "huggingface.co"), (network.COMPONENTS, "pythonhosted.org"),
                              (network.UPDATES, "api.github.com")):
                get.reset_mock()
                network.check_connection(network.Route(), key)
                urls = [call.args[0] for call in get.call_args_list]
                self.assertTrue(any(host in url for url in urls))
                if key == network.COMPONENTS:
                    wheel = next(c for c in get.call_args_list if host in c.args[0])
                    self.assertTrue(wheel.kwargs["headers_only"])
                self.assertFalse(any("youtube" in url for url in urls))

    def test_proxy_validation_and_dns(self):
        self.assertEqual(self.route.url(), "socks5h://user%40name:secret%3A%23@127.0.0.1:10808")
        self.assertTrue(replace(self.route, remote_dns=False).url().startswith("socks5://"))
        self.assertEqual(replace(self.route, auth=False, protocol="HTTP", host="::1").url(),
                         "http://[::1]:10808")
        for change in (dict(host="proxy:99"), dict(host="test/test"), dict(port=0), dict(timeout=121),
                       dict(host="x\n--help"), dict(password=""), dict(protocol="FTP")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                replace(self.route, **change).url()
        self.assertNotIn("secret", repr(self.route))

    def test_credential_reference_and_job_snapshot(self):
        with patch.object(network, "proxy_credentials") as vault:
            vault.read.return_value = (self.route.username, self.route.password)
            network.save(self.route)
            vault.write.assert_called_once()
            payload = desktop.preferences_path().read_text()
            self.assertNotIn("secret", payload)
            self.assertNotIn("user@name", payload)
            self.assertEqual(network.current(), self.route)
            job = GenerationJob(config.APP_DIR)
            network.save(network.Route())
            vault.delete.assert_called_once()
            with job.scope():
                self.assertEqual(network.current(), self.route)
            self.assertFalse(network.current().enabled)

    def test_missing_credentials_never_fall_back(self):
        with patch.object(network, "proxy_credentials") as vault:
            network.save(self.route)
            vault.read.side_effect = ValueError()
            with patch.object(pipeline, "_run_process") as process, self.assertRaises(pipeline.PipelineError):
                pipeline._run(["python", "-m", "yt_dlp"], Mock())
            process.assert_not_called()
            with patch.object(youtube_details, "urlopen") as direct, self.assertRaises(ValueError):
                youtube_details.oembed("https://www.youtube.com/watch?v=abcdefghijk", "abcdefghijk")
            direct.assert_not_called()

    def test_proxy_only_on_yt_dlp_stdin_in_both_modes(self):
        for portable in (False, True):
            with (patch.object(config, "PORTABLE", portable), network.using(self.route),
                  patch.object(pipeline, "media_process") as launch):
                cmd = instrumental._youtube_command(Path("python"), analyze=True)
                self.assertEqual(cmd[cmd.index("--socket-timeout") + 1], "15")
                process = launch.return_value.__enter__.return_value
                process.stdout = ["server: user@name:secret", "ERROR: ProxyError: secret"]
                process.wait.return_value = 1
                log = Mock()
                with self.assertRaises(pipeline.PipelineError) as error:
                    pipeline._run(cmd, log)
                process.stdin.__enter__.return_value.write.assert_called_once_with("--proxy " + self.route.url() + "\n")
                self.assertIn("--config-locations", launch.call_args.args[0])
                self.assertNotIn("secret", str(launch.call_args.args[0]))
                self.assertNotIn("secret", str(error.exception))
                self.assertNotIn("secret", str(log.call_args_list))
                self.assertNotIn("secret", youtube_tools.history()[1])
                self.assertIn("Proxy connection failed", youtube_tools.history()[0])

    def test_public_details_and_image_use_same_proxy(self):
        details = dict(title="Example", thumbnail_url="https://i.ytimg.com/test.jpg")
        with (network.using(self.route), patch.object(network.requests, "get") as get,
              patch.object(youtube_details, "urlopen") as direct):
            response = get.return_value.__enter__.return_value
            response.status_code = 200
            response.raw.read.side_effect = [json.dumps(details).encode(), b"image"]
            info, image = youtube_details.oembed("https://www.youtube.com/watch?v=abcdefghijk", "abcdefghijk")
            self.assertEqual(image, b"image")
            self.assertEqual(info["title"], "Example")
            self.assertEqual(get.call_count, 2)
            for call in get.call_args_list:
                self.assertEqual(call.kwargs["proxies"]["https"], self.route.url())
                self.assertFalse(call.kwargs["allow_redirects"])
            get.side_effect = network.requests.exceptions.ProxyError("secret")
            with self.assertRaises(ValueError) as failure:
                youtube_details.oembed("https://www.youtube.com/watch?v=abcdefghijk", "abcdefghijk")
            self.assertNotIn("secret", str(failure.exception))
            direct.assert_not_called()

    def test_unreachable_proxy_does_not_send_requests(self):
        with (patch.object(network.socket, "create_connection", side_effect=OSError("secret")),
              patch.object(network.requests, "get") as get):
            report = youtube_tools.network_check(self.route)
            self.assertIn("Proxy unreachable", report)
            self.assertNotIn("secret", report)
            get.assert_not_called()
