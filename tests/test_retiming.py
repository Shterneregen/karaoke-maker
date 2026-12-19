import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from karaoke_app.infrastructure.transcript import project_data
from karaoke_app.core.config import AppConfig
from karaoke_app.core.helpers import read_json, transcript_to_lines, write_json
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

    def test_recognition_and_forced_scores_survive_generation_separately(self):
        self.whisper["segments"][0]["words"] = [
            dict(word=" Other", start=2, end=3, whisper_probability=.75),
            dict(word=" words", start=3, end=4, whisper_probability=0)]
        with (patch.object(pipeline, "_whisper", return_value=self.whisper),
              patch.object(pipeline, "_ctc_times", return_value=[[2, 3, .92], [3, 4]])):
            result = self.align(None)
        words = transcript_to_lines(result)[0].words
        self.assertEqual(words[0]["whisper_probability"], .75)
        self.assertEqual(words[0]["ctc_score"], .92)
        self.assertEqual(words[1]["whisper_probability"], 0)
        self.assertNotIn("ctc_score", words[1])

    def test_whisper_fallback_does_not_assign_joined_token_probability_to_lyrics(self):
        self.whisper["segments"][0]["words"] = [
            dict(word="turnaround", start=2, end=3, whisper_probability=.99),
            dict(word="here", start=3, end=4, whisper_probability=.85)]
        with (patch.object(pipeline, "_whisper", return_value=self.whisper),
              patch.object(pipeline, "_ctc_times", side_effect=pipeline.PipelineError("Unavailable")),
              patch.object(pipeline, "_trim_silent_starts")):
            result = self.align("Turn around HERE!")
        self.assertEqual(result["alignment_method"], "Whisper")
        words = result["segments"][0]["words"]
        self.assertEqual([w["word"] for w in words], ["Turn", "around", "HERE!"])
        self.assertEqual([w.get("whisper_probability") for w in words], [None, None, .85])

    def test_voxpopuli_languages_preserve_supplied_tokens(self):
        for language, text in [("de", "Schön hier!"), ("es", "Niño azul"),
                               ("fr", "Un été"), ("it", "Città mia")]:
            with (self.subTest(language=language), patch.object(pipeline, "_whisper") as whisper,
                  patch.object(pipeline, "_run", side_effect=self.runner) as run):
                result = self.align(text, language)
                self.assertEqual(run.call_args.args[0][5], language)
                self.assertEqual(result["alignment_method"], "Forced Alignment")
                self.assertEqual([w["word"] for w in result["segments"][0]["words"]], text.split())
                whisper.assert_not_called()

    def test_auto_latin_detection_and_unavailable_model_reuse_whisper(self):
        self.cfg.alignment = "Forced Alignment"
        self.whisper["language"] = "es"
        with (patch.object(pipeline, "_whisper", return_value=self.whisper) as whisper,
              patch.object(pipeline, "_ctc_times", side_effect=pipeline.PipelineError("Offline")) as ctc,
              patch.object(pipeline, "_trim_silent_starts")):
            result = self.align("Hola mundo", "auto")
        self.assertEqual(ctc.call_args.args[1], "es")
        whisper.assert_called_once()
        self.assertEqual(result["alignment_method"], "Whisper")
        self.assertEqual(result["segments"][0]["text"], "Hola mundo")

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
        write_json(source, project_data({"language": "en", "lines": [{"text": "Test song"}]}))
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
