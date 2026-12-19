import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import wave

from karaoke_app.application.services.timing_editor import TimingDraft, TimingEditor
from karaoke_app.application.services.timing_quality import timing_issues
from karaoke_app.core.config import AppConfig
from karaoke_app.core.helpers import read_json, transcript_to_lines, write_json
from karaoke_app.core.segments import highlight_segments
from karaoke_app.core.subtitles import timed_text
from karaoke_app.infrastructure.media.instrumental import remap
from karaoke_app.infrastructure.media.pipeline import _build_words_payload
from karaoke_app.infrastructure.media.player import KaraokePlayer, load_recording
from karaoke_app.infrastructure.projects import TRANSCRIPT, version_id
from karaoke_app.infrastructure.transcript import project_data, read_project


class ProjectSchemaTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "Song" / TRANSCRIPT
        self.path.parent.mkdir(parents=True)
        self.backup = self.path.with_suffix(".json.v1.bak")
        self.audio = self.root / "Song/stems/instrumental.wav"
        self.audio.parent.mkdir()
        with wave.open(str(self.audio), "wb") as track:
            track.setparams((1, 2, 8000, 0, "NONE", "NONE"))
            track.writeframes(bytes(80000))
        self.word = dict(word="Hello!", start=0, end=1, score=.98)
        self.line = dict(text="Hello!", start=0, end=1, words=[self.word])
        self.data = dict(segments=[self.line], markers=[dict(time=0, kind="Verse")], reference_id="example")
        self.raw = json.dumps(self.data).encode()
        self.path.write_bytes(self.raw)

    def test_generation_creates_v2_without_modifying_recognition_results(self):
        song = self.audio.parent.parent / "song.wav"
        data = _build_words_payload(self.data, transcript_to_lines(self.data), AppConfig(),
                                    song, self.audio.with_name("vocals.wav"), self.audio)
        self.assertEqual(data["schema_version"], 2)
        self.assertEqual(data["lines"][0]["words"][0]["syllables"],
                         [dict(text="Hello!", start=0, end=1)])
        self.assertNotIn("syllables", self.word)

    def test_open_migrates_once_without_breaking_draft_or_version_id(self):
        identity = version_id(self.path)
        original = TimingEditor([self.line], 5)
        original.change(0, 0, .1, .9)
        TimingDraft(self.path).write(original)
        load_recording(self.path, migrate=False)
        self.assertFalse(self.backup.exists())
        lines, audio = load_recording(self.path)
        self.assertEqual(audio, self.audio)
        self.assertEqual(self.backup.read_bytes(), self.raw)
        self.assertEqual(version_id(self.path), identity)
        data = read_json(self.path)
        self.assertEqual(data["schema_version"], 2)
        self.assertEqual(data["markers"], self.data["markers"])
        self.assertEqual(data["reference_id"], "example")
        self.assertEqual(data["lines"], lines)
        self.assertEqual(lines[0]["words"][0], dict(self.word, syllables=[dict(text="Hello!", start=0, end=1)]))
        with patch.object(Path, "replace", side_effect=AssertionError):
            load_recording(self.path)
        restored = TimingDraft(self.path).restore(TimingEditor(lines, 5))
        self.assertEqual(restored.lines, original.lines)
        write_json(self.path, dict(data, reference_id="different"))
        with self.assertRaises(ValueError):
            TimingDraft(self.path).restore(TimingEditor(lines, 5))

    def test_failed_migration_and_unsupported_schema_leave_source_intact(self):
        with patch.object(Path, "replace", side_effect=OSError):
            with self.assertRaises(OSError):
                load_recording(self.path)
        self.assertEqual(self.path.read_bytes(), self.raw)
        self.assertEqual(self.backup.read_bytes(), self.raw)
        for version in (2, 99):
            payload = dict(schema_version=version, lines=[self.line])
            write_json(self.path, payload)
            with self.assertRaises(ValueError):
                load_recording(self.path)
            self.assertEqual(read_json(self.path), payload)
        raw_path = self.path.with_name("raw.json")
        raw_path.write_bytes(self.raw)
        self.assertEqual(read_project(raw_path, migrate=True)["schema_version"], 2)
        self.assertEqual(raw_path.read_bytes(), self.raw)

    def test_point_word_can_be_repaired(self):
        self.word["end"] = 0
        write_json(self.path, self.data)
        model = TimingEditor(load_recording(self.path)[0], 5)
        self.assertIn((0, 0), timing_issues(model.lines, 5))
        model.change(0, 0, 0, .8)
        self.assertEqual(model.lines[0]["words"][0]["syllables"][0]["end"], .8)

    def test_segments_share_text_and_pauses_in_live_and_ass_rendering(self):
        self.word["syllables"] = [dict(text="Hel", start=0, end=.2), dict(text="lo!", start=.3, end=1)]
        line = project_data(self.data)["lines"][0]
        self.assertEqual(list(highlight_segments(line["words"])), [("Hel", 0, .2, ""), ("lo!", .3, 1, " ")])
        self.assertEqual(KaraokePlayer.highlight(line, .4), "HEL[lo!]")
        self.assertEqual(timed_text(line, "Progressive"), "{\\kf20}Hel{\\k10}\u200b{\\kf70}lo!")
        self.assertEqual(list(highlight_segments(line["words"], "Word")), [("Hello!", 0, 1, " ")])
        for invalid in [dict(text="X", start=.3, end=1), dict(text="lo!", start=.1, end=1),
                        dict(text="lo!", start=.3, end=1.1)]:
            self.word["syllables"][1] = invalid
            with self.assertRaises(ValueError):
                project_data(self.data)

    def test_model_scores_follow_word_alignment_and_draft_without_changing_lyrics(self):
        self.word.update(whisper_probability=.9, ctc_score=.4)
        write_json(self.path, self.data)
        model = TimingEditor([self.line], 5)
        model.apply_alignment((0, 0), (0, 0), [(0, 1, .83)])
        self.assertEqual(model.lines[0]["words"][0]["ctc_score"], .83)
        model.undo()
        self.assertEqual(model.lines[0]["words"][0]["ctc_score"], .4)
        model.redo()
        draft = TimingDraft(self.path)
        draft.write(model)
        restored = draft.restore(TimingEditor([self.line], 5))
        self.assertEqual(restored.lines, model.lines)
        saved = restored.save(self.path, self.audio, self.root)
        word = load_recording(saved / TRANSCRIPT)[0][0]["words"][0]
        self.assertEqual((word["whisper_probability"], word["ctc_score"]), (.9, .83))
        self.assertIn("Hello!", (saved / TRANSCRIPT).with_name("karaoke.lrc").read_text())
        model.edit_text(0, 0, "word", "Changed")
        for key in ("ctc_score", "whisper_probability"):
            self.assertNotIn(key, model.lines[0]["words"][0])

    def test_edits_and_non_linear_mapping_keep_segment_boundaries(self):
        self.word["syllables"] = [dict(text="Hel", start=0, end=.25), dict(text="lo!", start=.25, end=1)]
        model = TimingEditor([self.line], 5)
        model.change(0, None, 1, 3)
        model.paste_fragment(3, model.copy_fragment((0, 0), (0, 0)))
        self.assertEqual(model.lines[1]["words"][0]["syllables"][1]["start"], 3.5)
        model.edit_text(0, 0, "word", "Hi")
        self.assertEqual(model.lines[0]["words"][0]["syllables"], [dict(text="Hi", start=1, end=3)])
        model.undo()
        model.shift_range((0, 0), (0, 0), -500)
        self.assertEqual(model.lines[0]["words"][0]["syllables"][1]["start"], 1)
        saved = model.save(self.path, self.audio, self.root)
        self.assertEqual(load_recording(saved / TRANSCRIPT)[0], model.lines)
        self.assertEqual((saved / TRANSCRIPT).with_name("karaoke.lrc").read_text().count("Hello!"), 2)
        remap(model.lines, [[0, 0], [1, 1.5], [5, 5]], 5)
        self.assertEqual(model.lines[0]["words"][0]["syllables"][1]["start"], 1.5)
        project_data(dict(schema_version=2, lines=model.lines))
