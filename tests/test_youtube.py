import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from karaoke_app.core.config import AppConfig
from karaoke_app.infrastructure.media import instrumental as media
from karaoke_app.presentation.ui.ui_tabs_youtube import RecordingEntry, YouTubeTab


class RecordingEntryTests(unittest.TestCase):
    def test_backing_controls_follow_source(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        root.withdraw()
        self.addCleanup(root.destroy)
        tab = YouTubeTab(root, None)
        for external in (False, True, False):
            tab.external.set(external)
            tab.update_source()
            for widget in [*tab.backing_widgets, tab.sync_box]:
                self.assertEqual(bool(widget.grid_info()), external)

    def test_paste_shortcuts_and_context_menu(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        root.withdraw()
        self.addCleanup(root.destroy)
        url = "https://youtu.be/YXiaFBt_pXs"
        entry = RecordingEntry(root, tk.StringVar(root))
        with patch.object(entry, "clipboard_get", return_value=f" {url}\n") as clipboard:
            entry.insert(0, "old")
            entry.control_key(SimpleNamespace(keycode=0x41))
            entry.control_key(SimpleNamespace(keycode=0x56, keysym="Cyrillic_em"))
            self.assertEqual(entry.get(), url)
            entry.delete(0, tk.END)
            entry.menu.invoke(0)
            self.assertEqual(entry.get(), url)
            entry.paste(replace=True)
            self.assertEqual(entry.get(), url)
            clipboard.side_effect = tk.TclError("No clipboard text")
            entry.paste(replace=True)
            self.assertEqual(entry.get(), url)


class YouTubeKaraokeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cfg = AppConfig(output_dir=str(self.root / "output"), language="ru")
        self.lyrics = self.root / "Song.txt"
        self.lyrics.write_text("Test", encoding="utf-8-sig")
        python = self.root / "runtimes/cpu/Scripts/python.exe"
        python.parent.mkdir(parents=True)
        python.touch()
        self.downloads = []
        self.stages = []

    def run_tool(self, cmd, log, cwd=None):
        if "yt_dlp" in cmd:
            self.downloads.append(cwd)
            (Path(cwd) / "download.webm").write_text(cmd[-1])
        elif cmd[0] == "ffmpeg":
            Path(cmd[-1]).write_bytes(Path(cmd[cmd.index("-i") + 1]).read_bytes())
        else:
            (cmd[-1] / "time_mapping.json").write_text("[[0,1],[5,6]]")
            (cmd[-1] / "alignment_report.json").write_text('{"instrumental_seconds": 10}')

    def reference(self, ref, cfg, log, model, *, explicit_language, on_transcribe):
        self.assertEqual(cfg.language, "en")
        self.assertTrue(explicit_language)
        self.assertEqual(ref.with_suffix(".txt").read_text(encoding="utf-8"), "Test")
        self.assertTrue(ref.read_text().endswith("abcdefghijk"))
        on_transcribe()
        folder = Path(cfg.output_dir) / "Song"
        (folder / "transcript").mkdir(parents=True)
        (folder / "instrumental.wav").touch()
        data = {"audio": {"instrumental": "instrumental.wav"},
                "lines": [{"text": "Test", "start": 2, "end": 3,
                           "words": [{"word": "Test", "start": 2, "end": 3}]}]}
        (folder / "transcript/karaoke.words.json").write_text(json.dumps(data))
        return folder

    def generate(self, sync, instrumental="https://youtu.be/YXiaFBt_pXs"):
        pair = media.SongPair("https://youtu.be/abcdefghijk", instrumental,
                              self.lyrics, "en", sync)
        with (
            patch.object(media, "get_app_dir", return_value=self.root),
            patch.object(media.shutil, "which", return_value="tool"),
            patch.object(media, "_run", side_effect=self.run_tool),
            patch.object(media, "generate_karaoke", side_effect=self.reference),
        ):
            return media.generate_pair(pair, self.cfg, lambda _: None, lambda n, _: self.stages.append(n))

    def test_local_lyrics_choice_isolated_from_existing_sidecar(self):
        song = self.root / "Song.mp3"
        song.write_bytes(b"recording")
        for pasted in (None, "New lyrics"):
            def reference(ref, cfg, log, model, *, explicit_language, on_transcribe):
                self.assertEqual(ref.name, "My song.mp3")
                self.assertEqual(ref.read_bytes(), song.read_bytes())
                text = ref.with_suffix(".txt")
                self.assertEqual(text.read_text(encoding="utf-8") if text.exists() else None, pasted)
                folder = Path(cfg.output_dir) / ref.stem
                (folder / "transcript").mkdir(parents=True)
                (folder / "transcript/karaoke.words.json").write_text('{"lines":[{"text":"Test"}]}')
                return folder

            pair = media.SongPair(str(song), None, None, pasted_lyrics=pasted, title="My song")
            with (
                self.subTest(pasted=pasted),
                patch.object(media, "get_app_dir", return_value=self.root / "cuda_only"),
                patch.object(media.shutil, "which", return_value="tool"),
                patch.object(media, "generate_karaoke", side_effect=reference),
            ):
                media.generate_pair(pair, self.cfg, lambda _: None, lambda *_: None)
                self.assertEqual(self.lyrics.read_text(encoding="utf-8-sig"), "Test")

    def test_automatic_backing_keeps_original_project_and_video(self):
        folder = self.generate(True, instrumental=None)
        self.assertEqual(len(self.downloads), 1)
        self.assertEqual(self.stages, [5, 35, 60, 95])
        self.assertEqual(folder.name, "Song")
        data = json.loads((folder / "transcript/karaoke.words.json").read_text())
        self.assertTrue((folder / data["audio"]["instrumental"]).is_file())
        self.assertEqual(data["reference_id"], "abcdefghijk")
        self.assertNotIn("instrumental_id", data)
        self.assertEqual(data["lines"][0]["start"], 2)
        self.assertFalse((folder / "alignment").exists())

    def test_two_urls_are_isolated_and_aligned(self):
        folder = self.generate(True)
        self.assertEqual(len(set(self.downloads)), 2)
        self.assertTrue((folder / "stems/instrumental.wav").read_text().endswith("YXiaFBt_pXs"))
        self.assertEqual(self.stages, [5, 20, 35, 60, 75, 95])
        self.assertIn("[00:03.00]", (folder / "transcript/karaoke.lrc").read_text())
        self.assertEqual(self.cfg.language, "ru")

    def test_skip_alignment(self):
        folder = self.generate(False)
        self.assertNotIn(75, self.stages)
        self.assertFalse((folder / "alignment").exists())
        self.assertIn("[00:02.00]", (folder / "transcript/karaoke.lrc").read_text())

    def test_cache_survives_failed_generation_and_supports_offline_retry(self):
        with patch.object(self, "reference", side_effect=RuntimeError("Transcription failed")):
            with self.assertRaises(RuntimeError):
                self.generate(True)
        self.assertEqual(len(self.downloads), 2)
        with patch.object(self, "run_tool", side_effect=AssertionError("Unexpected external command")):
            folder = self.generate(False)
        self.assertTrue((folder / "stems/instrumental.wav").is_file())

    def test_repair_wav_and_redownload_only_if_both_files_are_bad(self):
        self.generate(False)
        folder = self.root / "downloads/youtube/YXiaFBt_pXs"
        wav = folder / "audio.wav"
        expected = wav.read_bytes()
        wav.write_bytes(b"x" * len(expected))
        self.generate(False)
        self.assertEqual(wav.read_bytes(), expected)
        self.assertEqual(len(self.downloads), 2)
        wav.write_bytes(b"")
        (folder / "audio.webm").write_bytes(b"truncated")
        self.generate(False)
        self.assertEqual(len(self.downloads), 3)
        self.assertEqual(wav.read_bytes(), expected)

    def test_incomplete_download_never_publishes_cache(self):
        def partial(cmd, log, cwd=None):
            (Path(cwd) / "download.webm.part").write_bytes(b"partial")

        with patch.object(self, "run_tool", side_effect=partial):
            with self.assertRaisesRegex(media.PipelineError, "Incomplete"):
                self.generate(False)
        self.assertFalse(any((self.root / "downloads/youtube/abcdefghijk").iterdir()))

    def test_empty_lyrics_stop_before_download(self):
        self.lyrics.write_text(" ")
        with self.assertRaisesRegex(media.PipelineError, "empty"):
            self.generate(True)
        self.assertFalse(self.downloads)
