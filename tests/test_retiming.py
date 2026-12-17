import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from karaoke_app.core.config import AppConfig
from karaoke_app.core.helpers import read_json, write_json
from karaoke_app.infrastructure.media import pipeline, retiming


class AlignmentTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.cfg = AppConfig(language="auto", output_dir=str(self.root), device="cpu")
        self.logs = []
        self.whisper = {"language": "en", "segments": [
            {"text": "Other words", "start": 2, "end": 4, "words": []}
        ]}

    def align(self, text, language="en"):
        return pipeline.time_lyrics(self.root / "vocals.wav", text, language, self.root / "vocals.json",
                                    self.cfg, Path("python"), "cpu", "int8", self.logs.append)

    @staticmethod
    def runner(cmd, log):
        assert Path(cmd[1]).name == "ctc_runner.py"
        Path(cmd[4]).write_text("[[1,1.4],[1.5,2]]")

    def test_direct_lyrics_skip_whisper(self):
        with patch.object(pipeline, "_run", side_effect=self.runner) as run:
            data = self.align("\u0428\u0430\u0433\n\u0432\u043f\u0435\u0440\u0451\u0434!", "auto")
        self.assertEqual(run.call_count, 1)
        self.assertEqual(data["language"], "ru")
        self.assertEqual(data["segments"][1]["text"], "\u0432\u043f\u0435\u0440\u0451\u0434!")
        self.assertEqual(data["segments"][1]["start"], 1.5)

    def test_missing_lyrics_refine_existing_transcript(self):
        with patch.object(pipeline, "_whisper", return_value=self.whisper), \
                patch.object(pipeline, "_run", side_effect=self.runner):
            data = self.align(None, "auto")
        self.assertEqual(data["segments"][0]["text"], "Other words")
        self.assertEqual(data["alignment_method"], "Forced Alignment")

    def test_invalid_ctc_falls_back_without_replacing_text(self):
        def invalid(cmd, log):
            Path(cmd[4]).write_text("[[1,2],[0,1]]")

        with patch.object(pipeline, "_whisper", return_value=self.whisper), \
                patch.object(pipeline, "_run", side_effect=invalid), patch.object(pipeline, "_trim_silent_starts"):
            result = self.align("Keep this")
        self.assertEqual(result["alignment_method"], "Whisper")
        self.assertEqual(result["segments"][0]["text"], "Keep this")
        self.assertTrue(any("Falling back" in message for message in self.logs))

    def test_saved_vocals_and_mapping_are_reused_once(self):
        root = self.root / "Song"
        (root / "stems").mkdir(parents=True)
        (root / "stems/vocals.wav").write_bytes(b"voice")
        (root / "stems/instrumental.wav").write_bytes(b"music")
        (root / "alignment").mkdir()
        (root / "alignment/time_mapping.json").write_text(json.dumps([[0, 5], [5, 10]]))
        write_json(root / "alignment/alignment_report.json", {"instrumental_seconds": 10})
        name = "transcript/karaoke.words.json"
        (root / "transcript").mkdir()
        source = root / name
        write_json(source, {"language": "en", "lines": [{"text": "Test song"}]})
        before = source.read_bytes()
        self.cfg.language = "en"
        with patch.object(retiming, "detect_best_runtime", return_value=Path("python")), \
                patch.object(pipeline, "_run", side_effect=self.runner):
            first = retiming.recalculate(source, self.cfg, self.logs.append)
            second = retiming.recalculate(first / name, self.cfg, self.logs.append)
        self.assertEqual(source.read_bytes(), before)
        self.assertEqual(read_json(first / name), read_json(second / name))
        self.assertEqual(read_json(second / name)["lines"][0]["start"], 6)
        self.assertIn("[00:06.00]", (second / "transcript/karaoke.lrc").read_text())

    def test_legacy_project_uses_cached_original(self):
        source = self.root / "transcript/karaoke.words.json"
        source.parent.mkdir()
        write_json(source, {"reference_id": "tjgtwPTUs5s"})
        cached = self.root / "downloads/youtube/tjgtwPTUs5s/audio.wav"
        cached.parent.mkdir(parents=True)
        cached.touch()
        with patch.object(retiming, "get_app_dir", return_value=self.root):
            self.assertEqual(retiming.find_reference(source), cached)
