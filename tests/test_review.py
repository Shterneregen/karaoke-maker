import json
import shutil
import unittest
from copy import deepcopy
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from unittest.mock import patch

from karaoke_app.application.services import generation_service
from karaoke_app.core import config
from karaoke_app.core.helpers import seconds_to_lrc
from karaoke_app.infrastructure.media import pipeline, player


def segment(i, text="word"):
    return {"start": i, "end": i + 1, "text": text,
            "words": [{"start": i, "end": i + 1, "word": text}]}


def fake_run(cmd, log):
    if "demucs" in cmd:
        folder = Path(cmd[cmd.index("-o") + 1]) / cmd[cmd.index("--name") + 1] / Path(cmd[-1]).stem
        folder.mkdir(parents=True)
        for name in ("vocals.wav", "no_vocals.wav"):
            (folder / name).write_bytes(Path(cmd[-1]).read_bytes())
    else:
        output = Path(cmd[cmd.index("--output") + 1])
        output.write_text(json.dumps({"segments": [segment(0)]}), encoding="utf-8")


class ProjectTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / "output"
        self.cfg = config.AppConfig(output_dir=str(self.output), device="cpu", alignment="Whisper")
        runtime = patch.object(pipeline, "detect_best_runtime", return_value="python")
        runtime.start()
        self.addCleanup(runtime.stop)

    def generate(self, name, runner=fake_run):
        source = self.root / name / "song.mp3"
        source.parent.mkdir(exist_ok=True)
        source.write_bytes(name.encode())
        with patch.object(pipeline, "_run", side_effect=runner):
            return pipeline.generate_karaoke(source, self.cfg, lambda message: None)

    def test_isolated_publication(self):
        first = self.generate("first")
        snapshot = {p: p.read_bytes() for p in first.rglob("*") if p.is_file()}
        with self.assertRaises(RuntimeError):
            self.generate("second", RuntimeError("Demucs failed"))
        self.assertEqual(list(self.output.iterdir()), [first])
        second = self.generate("second")
        self.assertEqual(second.name, "song (2)")
        self.assertEqual((second / "song.mp3").read_bytes(), b"second")
        self.assertEqual(snapshot, {p: p.read_bytes() for p in first.rglob("*") if p.is_file()})
        self.assertNotIn(".karaoke-", (second / "README.txt").read_text(encoding="utf-8"))

    def test_cyrillic_lyrics_enable_detection_without_changing_config(self):
        source = self.root / "track"
        source.mkdir()
        lyrics = "\u041f\u0440\u0438\u0432\u0435\u0442"
        (source / "song.txt").write_text(lyrics, encoding="utf-8-sig")
        languages = []

        def capture(cmd, log):
            if "--language" in cmd:
                languages.append(cmd[cmd.index("--language") + 1])
            fake_run(cmd, log)

        project = self.generate("track", capture)
        self.assertEqual(languages, ["auto"])
        self.assertEqual(self.cfg.language, "en")
        self.assertIn(lyrics, (project / "transcript/karaoke.lrc").read_text(encoding="utf-8"))

    @patch.object(player.pygame, "mixer")
    def test_moved_project_and_legacy_paths(self, mixer):
        first = self.generate("first")
        moved = shutil.copytree(first, self.root / "moved")
        path = moved / "transcript/karaoke.words.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertTrue(all(not Path(s).is_absolute() for s in data["audio"].values()))
        audio = data["audio"]["instrumental"]
        engine = player.KaraokePlayer()
        engine.load_project(str(path))
        mixer.music.load.assert_called_with(str(moved / audio))
        data["audio"]["instrumental"] = str(first / audio)
        path.write_text(json.dumps(data), encoding="utf-8")
        for original_exists in (True, False):
            if not original_exists:
                first.rename(self.root / "old")
            engine.load_project(str(path))
            mixer.music.load.assert_called_with(str(moved / audio))
        engine.load_project(str(path), prefer_instrumental=False)
        mixer.music.load.assert_called_with(str(moved / data["audio"]["vocals"]))


class ReviewTests(unittest.TestCase):
    def test_alignment_preserves_later_words_after_missing_and_joined_tokens(self):
        segments = [segment(1, "First"), segment(2, "sunrise"), segment(20, "chorus")]
        lines = pipeline._strict_segments_from_lyrics(
            segments, "First sun rise!\nChorus", lambda _: None
        )
        self.assertEqual(lines[0]["text"], "First sun rise!")
        self.assertEqual(lines[1]["start"], 20)
        self.assertEqual(lines[0]["end"], 3)
        words = lines[0]["words"]
        self.assertEqual(words[1]["end"], words[2]["start"])
        self.assertLess(words[1]["start"], words[2]["start"])

    def test_alignment_skips_extra_transcribed_words(self):
        segments = [segment(1, "intro"), segment(2, "noise"), segment(8, "chorus")]
        lines = pipeline._strict_segments_from_lyrics(segments, "Intro\nChorus", lambda _: None)
        self.assertEqual(lines[1]["start"], 8)
        self.assertEqual(lines[0]["end"], 2)

    @patch.object(generation_service, "generate_karaoke", return_value=Path("result"))
    def test_settings_snapshot(self, generate):
        cfg = config.AppConfig(language="en")
        service = generation_service.GenerationService(cfg, Queue())
        service.set_audio("song.wav")
        with patch.object(generation_service.threading, "Thread") as thread:
            service.start_generation("htdemucs")
            cfg.language = "fr"
            cfg.llm.enabled = True
            thread.call_args.kwargs["target"]()
        used = generate.call_args.args[1]
        self.assertEqual(used.language, "en")
        self.assertFalse(used.llm.enabled)

    @patch.object(pipeline, "cleanup_transcript_with_llm")
    def test_invalid_middle_batch_keeps_original(self, cleanup):
        cfg = config.AppConfig()
        cfg.llm.enabled = True
        original = [segment(i) for i in range(9)]
        corrected = [segment(i, "Word") for i in range(9)]
        middle = corrected[4:8]
        shifted = deepcopy(middle)
        shifted[0]["words"][0]["end"] += 1
        for invalid in ([], middle[::-1], shifted, [dict(s, words=[]) for s in middle]):
            cleanup.side_effect = [{"segments": batch} for batch in (corrected[:4], invalid, corrected[8:])]
            logs = []
            result = pipeline._cleanup_large_transcript(cfg, {"segments": original}, logs.append)
            self.assertEqual(result["segments"], corrected[:4] + original[4:8] + corrected[8:])
            self.assertTrue(any("rejected" in line for line in logs))

    @patch.object(player.pygame, "mixer")
    def test_pause_is_idempotent(self, mixer):
        engine = player.KaraokePlayer()
        engine.pause()
        mixer.music.pause.assert_not_called()
        with patch.object(player.time, "monotonic", return_value=100) as clock:
            engine.play()
            clock.return_value = 110
            engine.pause()
            clock.return_value = 115
            engine.pause()
            self.assertEqual(engine.get_time(), 10)
            clock.return_value = 120
            engine.play()
            self.assertEqual(engine.get_time(), 10)
            mixer.music.pause.assert_called_once()

    def test_unknown_llm_setting(self):
        raw = {"llm": {"extra": True, "model": "custom"}}
        with patch.object(config, "_load_raw_config", return_value=raw), self.assertLogs(config.__name__):
            self.assertEqual(config.load_config().llm.model, "custom")

    def test_lrc_minute_boundary(self):
        self.assertEqual([seconds_to_lrc(t) for t in (0, 59.99, 59.999, 60)],
                         ["[00:00.00]", "[00:59.99]", "[01:00.00]", "[01:00.00]"])
