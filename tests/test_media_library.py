import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from karaoke_app.application.services import media_library as media
from karaoke_app.core import config
from karaoke_app.infrastructure import storage
from karaoke_app.infrastructure.media import instrumental, pipeline, video
from karaoke_app.infrastructure import youtube_tools
from karaoke_app.infrastructure.media import local_import, youtube_details


class MediaLibraryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.folder = root / "downloads/youtube/abcdefghijk"
        self.folder.mkdir(parents=True)
        for obj, name, value in [(config, "APP_DIR", root), (config, "CONFIG_PATH", root / "config.json"),
                                 (config, "PORTABLE", False)]:
            ctx = patch.object(obj, name, value)
            ctx.start()
            self.addCleanup(ctx.stop)
        python = media.components.runtime(root, "cpu")
        python.parent.mkdir(parents=True)
        python.touch()
        self.url = "https://youtu.be/abcdefghijk"
        self.data = dict(id="abcdefghijk", title="A song", channel="The artist", duration=123,
                         subtitles={"en": []}, formats=[dict(height=720, filesize=123), dict(height=2160)],
                         url="private-stream")
        self.commands = []

    def tool(self, cmd, log, cwd=None):
        if cwd:
            self.commands.append(cmd)
            work = Path(cwd)
            (work / "source.info.json").write_text(json.dumps(self.data))
            (work / "cover.webp").write_bytes(b"cover")
            if "--skip-download" not in cmd:
                (work / "download.webm").write_bytes(b"recording")
        else:
            Path(cmd[-1]).write_bytes(b"converted")

    def test_caption_tracks_preview_save_and_remove(self):
        self.data["automatic_captions"] = {"en": [{"ext": "json3"}]}
        with patch.object(instrumental, "_run", self.tool):
            info, cover = media.analyze(self.url)
        self.assertEqual(info["automatic_captions"], ["en"])
        events = [{"tStartMs": 500, "dDurationMs": 2500, "segs": [{"utf8": "Привет"}, {"utf8": " мир!"}]},
                  {"tStartMs": 1200, "segs": [{"utf8": "\n"}]},
                  {"tStartMs": 2001, "dDurationMs": 999, "segs": [{"utf8": "Привет мир!"}]}]

        def subtitles(cmd, log, cwd):
            self.assertIn("--skip-download", cmd)
            self.assertIn(flag, cmd)
            (Path(cwd) / "download.en.json3").write_text(json.dumps({"events": events}))

        for source, flag in (("manual", "--write-subs"), ("automatic", "--write-auto-subs")):
            track = (source, "en")
            with patch.object(instrumental, "_run", side_effect=subtitles) as run:
                preview = media.preview(info, track)
                self.assertEqual(preview[0], "Привет мир!\n" * 2)
                self.assertIn("00:00:00,500 --> 00:00:02,001", preview[1])
                self.assertIn("\n\n2\n00:00:02,001 --> 00:00:03,000", preview[1])
                media.download(info, cover, False, None, lambda _: None, track, (info["video_id"], track, preview))
                run.assert_called_once()
        record, = media.inventory()
        self.assertGreater(record.timestamp, 0)
        self.assertEqual(len(record.entries), 2)
        storage.remove_entry(record.entries[0])
        remaining, = media.inventory()
        self.assertEqual(media.cached_captions(remaining.entries[0]), preview)
        storage.remove_entry(remaining.entries[0])
        self.assertFalse(list(self.folder.iterdir()))

    def test_analysis_download_reuse_and_selective_removal(self):
        with patch.object(instrumental, "_run", self.tool), patch.object(video, "_run", self.tool), \
                patch.object(video, "_probe", return_value=123):
            info, image = media.analyze(self.url)
            self.assertEqual(info["heights"], [720])
            self.assertEqual(info["sizes"], {"720": 123})
            self.assertEqual(info["subtitles"], ["en"])
            self.assertFalse(media.inventory())
            media.download(info, image, True, 720, lambda _: None)
            self.assertIn("height<=720", str(self.commands[-1]))
            media.download(info, image, True, 720, lambda _: None)
            self.assertEqual(len(self.commands), 3)
        record, = media.inventory()
        self.assertEqual(record.cover, b"cover")
        self.assertNotIn("private-stream", (self.folder / "info.json").read_text())
        self.assertEqual([e.label for e in record.entries], ["A song", "A song"])
        storage.remove_entry(record.entries[0])
        remaining, = media.inventory()
        self.assertEqual(remaining.info, info)
        storage.remove_entry(remaining.entries[0])
        self.assertFalse(list(self.folder.iterdir()))

    def test_refresh_legacy_cache_without_download(self):
        manifest = self.folder / "metadata.json"
        manifest.write_text(json.dumps(dict(video_id=self.folder.name)))
        wav = self.folder / "audio.wav"
        wav.write_bytes(b"old")
        with patch.object(instrumental, "_run", self.tool):
            media.refresh(media.inventory(), lambda _: None)
            self.assertIn("--skip-download", self.commands[0])
            self.data["id"] = "wrong"
            self.assertIn("Failed", media.refresh(media.inventory(), lambda _: None))
        record, = media.inventory()
        self.assertEqual(record.info["title"], "A song")
        self.assertEqual(wav.read_bytes(), b"old")
        self.assertEqual(json.loads(manifest.read_text()), dict(video_id=self.folder.name))

    def test_generation_also_writes_metadata(self):
        with patch.object(instrumental, "_run", self.tool):
            instrumental._cached_audio(media.recording_url(self.url), media.runtime(), lambda _: None)
        record, = media.inventory()
        self.assertEqual(record.info["title"], "A song")
        self.assertEqual(record.cover, b"cover")
        self.assertFalse((record.folder / "source.info.json").exists())

    def test_cached_metadata_and_sign_in(self):
        with patch.object(instrumental, "_run", self.tool):
            instrumental._cached_audio(media.recording_url(self.url), media.runtime(), lambda _: None)
        with patch.object(media, "runtime", side_effect=AssertionError):
            info, cover = media.analyze(self.url)
        self.assertEqual(media.available(media.cached_record(self.url)), ["Audio"])

        def blocked(cmd, log, cwd):
            log("ERROR: Sign in to confirm you're not a bot. Use --cookies")
            raise instrumental.PipelineError("Blocked")

        with patch.object(instrumental, "_run", blocked):
            with self.assertRaisesRegex(ValueError, "Bot verification required"):
                media.refresh_one(self.url)
        self.assertEqual(media.analyze(self.url), (info, cover))

    def test_import_silent_video(self):
        with patch.object(instrumental, "_run", self.tool):
            instrumental._cached_audio(media.recording_url(self.url), media.runtime(), lambda _: None)
        source = self.folder.parent / "local.mov"
        source.write_bytes(b"original")
        with patch.object(video, "_probe", return_value=20), patch.object(video, "_run", side_effect=self.tool) as run:
            media.import_video(self.url, source)
            self.assertIn("-an", run.call_args.args[0])
            with self.assertRaisesRegex(ValueError, "existing video"):
                media.import_video(self.url, source)
            clip = video.cached_video(self.url, lambda _: None)
        self.assertEqual(clip.read_bytes(), b"converted")
        self.assertEqual(source.read_bytes(), b"original")
        self.assertEqual(media.available(media.cached_record(self.url)), ["Audio", "Video"])

    def test_oembed_fallback_and_upgrade(self):
        from io import BytesIO
        response = dict(title="Public title", author_name="Channel", thumbnail_url="https://i.ytimg.com/test.jpg")
        with patch.object(media, "analyze", side_effect=media.LookupFailed("Sign in")), \
                patch.object(youtube_details, "urlopen", side_effect=[
                    BytesIO(json.dumps(response).encode()), BytesIO(b"image")]):
            info, image = media.refresh_one(self.url)
        self.assertEqual(info["origin"], "oembed")
        self.assertEqual(image, b"image")
        record, = media.inventory()
        self.assertEqual(record.info["title"], "Public title")
        self.assertGreater(record.timestamp, 0)
        self.assertNotIn("lookup_error", record.info)
        with patch.object(instrumental, "_run", self.tool):
            media.refresh_one(self.url)
        record, = media.inventory()
        self.assertEqual(record.info["title"], "A song")
        storage.remove_entry(record.entries[0])
        self.assertEqual(media.inventory(), [])

    def test_local_import_and_cleanup(self):
        source = self.folder / "sample.srt"
        source.write_text("1\n00:00:00,000 --> 00:00:01,000\nRepeat\nRepeat")
        clip = self.folder / "movie.mp4"
        clip.write_bytes(b"video")
        with patch.object(video, "_probe", return_value=2), patch.object(video, "_run", self.tool), \
                patch.object(instrumental, "_run", self.tool):
            local_import.create("Local", "", clip, source, True, lambda _: None)
        record, = media.inventory()
        self.assertFalse(record.url)
        self.assertEqual(record.info["title"], "Local")
        self.assertEqual(len(record.entries), 3)
        self.assertEqual(media.cached_captions(record.entries[-1])[0], "Repeat\nRepeat\n")
        while media.inventory():
            storage.remove_entry(media.inventory()[0].entries[0])
        self.assertTrue(source.is_file())
        self.assertEqual(clip.read_bytes(), b"video")

    def test_local_txt_and_invalid_srt(self):
        source = self.folder / "words.txt"
        source.write_text("One\nTwo")
        local_import.create("", "", "", source, False, lambda _: None)
        record, = media.inventory()
        self.assertEqual(media.cached_captions(record.entries[0]), ("One\nTwo\n", None))
        invalid = source.with_suffix(".srt")
        invalid.write_text("Missing timestamps")
        with self.assertRaises(ValueError):
            local_import.create("", "", "", invalid, False, lambda _: None)
        self.assertEqual(len(media.inventory()), 1)

    def test_analysis_retries_without_cover(self):
        def probe(cmd, log, cwd):
            self.commands.append(cmd)
            self.assertIn("--skip-download", cmd)
            if "--write-thumbnail" in cmd:
                raise instrumental.PipelineError("Thumbnail unavailable")
            (Path(cwd) / "source.info.json").write_text(json.dumps(self.data))

        with patch.object(instrumental, "_run", probe):
            info, cover = media.analyze(self.url)
        self.assertEqual(len(self.commands), 2)
        self.assertEqual(info["title"], "A song")
        self.assertFalse(cover)

    def test_analysis_reports_reason_without_stream_url(self):
        def probe(cmd, log, cwd):
            log("ERROR: Private video https://example.com/?token=secret")
            raise instrumental.PipelineError("Command failed")

        with patch.object(instrumental, "_run", probe):
            with self.assertRaisesRegex(ValueError, "Private video") as error:
                media.analyze(self.url)
        self.assertNotIn("secret", str(error.exception))

    def test_analysis_and_log_share_actionable_errors(self):
        cases = [
            ("Sign in to confirm you're not a bot", "Bot verification required", "Pause requests"),
            ("Sign in to view this video", "Authentication required", "browser"),
            ("HTTP Error 429: Too Many Requests", "Rate limited", "retry later"),
            ("Sign in to confirm your age", "Video restricted", "viewing restrictions"),
            ("Private video. Sign in if you have access", "Video restricted", "owner"),
            ("HTTP Error 403: Forbidden", "Access denied", "Refresh metadata"),
            ("Unrecognized server response", "yt-dlp failed", "Check YouTube"),
        ]
        for error, category, advice in cases:
            def fail(cmd, log, cwd):
                log("ERROR: [youtube] " + error + " https://example.com/?token=secret")
                raise pipeline.PipelineError("private command")

            with (self.subTest(error=error), patch.object(pipeline, "_run_process", fail),
                  patch.object(youtube_tools, "pause", youtube_tools.RequestPause())):
                with self.assertRaisesRegex(media.LookupFailed, category) as result:
                    media.analyze(self.url)
                last, history = youtube_tools.history()
                self.assertIn(str(result.exception), last)
                self.assertIn(advice, last)
                self.assertNotIn("secret", history)
                self.assertNotIn("private command", history)

    def test_attach_tracks_to_public_details_without_network(self):
        info = dict(video_id=self.folder.name, title="Example", origin="oembed", metadata_only=True)
        media.store(self.folder, info, b"")
        clip = self.folder.parent / "test.mp4"
        audio = self.folder.parent / "test.wav"
        text = self.folder.parent / "test.txt"
        for path in (clip, audio, text):
            path.write_bytes(b"Test")
        tracks = local_import.dropped_files([clip, text, audio])
        with (patch.object(video, "_probe", return_value=20), patch.object(video, "_run", self.tool),
              patch.object(instrumental, "_run", self.tool)):
            media.attach(self.url, tracks["audio"], tracks["video"], tracks["subtitles"], False, lambda _: None)
            record = media.cached_record(self.url)
            self.assertEqual(record.info["title"], "Example")
            self.assertEqual(media.available(record), ["Audio", "Video", "Subtitles (local, und)"])
            self.assertEqual(media.cached_captions(record.entries[-1]), ("Test\n", None))
            self.assertEqual(video.cached_video(self.url, lambda _: None), self.folder / "video.mp4")
            self.assertEqual(instrumental._cached_audio(record.url, media.runtime(), lambda _: None),
                             self.folder / "audio.wav")
        self.assertFalse(self.commands)
        with self.assertRaisesRegex(ValueError, "already exists"):
            media.attach(self.url, "", "", text, False, lambda _: None)
        with self.assertRaisesRegex(ValueError, "only one"):
            local_import.dropped_files([text, text])
        self.assertEqual(audio.read_bytes(), b"Test")

    def test_attachment_rollback(self):
        staged = self.folder.parent / "staged"
        staged.mkdir()
        (staged / "audio.wav").touch()
        (staged / "metadata.json").touch()
        original = Path.rename

        def fail(path, dest):
            if path.suffix == ".json":
                raise PermissionError()
            return original(path, dest)

        with patch.object(Path, "rename", fail), self.assertRaises(PermissionError):
            local_import.publish_tracks(staged, self.folder)
        self.assertFalse(list(self.folder.iterdir()))

    def test_challenge_warning_survives_generic_download_and_subtitle_errors(self):
        def fail(cmd, log, cwd):
            log("WARNING: [youtube] n challenge solving failed")
            log("ERROR: Requested format is not available")
            raise pipeline.PipelineError("failed")

        with patch.object(pipeline, "_run_process", fail):
            with self.assertRaisesRegex(pipeline.PipelineError, "JavaScript challenge failed"):
                instrumental._download(self.url, media.runtime(), self.folder, lambda _: None)
            self.assertIn("Download  JavaScript challenge failed", youtube_tools.history()[0])
            with self.assertRaisesRegex(ValueError, "Check Deno"):
                media.preview(dict(video_id=self.folder.name, subtitles=["en"]), ("manual", "en"))
            self.assertIn("Subtitles  JavaScript challenge failed", youtube_tools.history()[0])

    def test_analysis_reports_duration_limit(self):
        self.data["duration"] = 601
        with patch.object(instrumental, "_run", self.tool):
            with self.assertRaisesRegex(ValueError, "10-minute limit"):
                media.analyze(self.url)
        self.assertEqual(len(self.commands), 1)
