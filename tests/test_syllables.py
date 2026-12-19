from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from karaoke_app.infrastructure.transcript import project_data
from karaoke_app.application.services.timing_editor import TimingDraft, TimingEditor
from karaoke_app.application.services.version_comparison import compare_versions
from karaoke_app.core.helpers import write_json
from karaoke_app.core.syllables import divide_word, move_boundary, suggest_syllables


class SyllableTests(unittest.TestCase):
    def setUp(self):
        self.lines = [
            dict(text="Hello, world!", start=0, end=2, words=[
                dict(word="Hello,", start=0, end=.8), dict(word="world!", start=1, end=2)]),
            dict(text="Music", start=2, end=3, words=[dict(word="Music", start=2, end=3)])]
        self.model = TimingEditor(self.lines, 4)

    def test_suggestions_preserve_exact_spelling(self):
        for expected in ["Ан|ти|ма|те|ри|я!", "Мо|я", "семь|я", "ёл|ка", "«При|ве\u0301т!»",
                         "HEL|LO,", "mu|sic", "sky", "love", "ka|ra|o|ke", "123", "sun-|shine"]:
            token = expected.replace("|", "")
            with self.subTest(token=token):
                self.assertEqual(suggest_syllables(token), expected.split("|"))

    def test_selection_batch_recovery_and_manual_timing(self):
        model = self.model
        self.assertEqual(model.split_syllables(((0, 0), (0, 1))), 1)
        word = model.lines[0]["words"][0]
        self.assertEqual(len(model.lines[1]["words"][0]["syllables"]), 1)
        parts = move_boundary(word, 1, .23)["syllables"]
        model.set_syllables([(0, 0, parts)])
        self.assertEqual(compare_versions(self.lines, model.lines)[0].change, "Syllables")
        self.assertEqual(model.split_syllables(), 1)
        self.assertEqual(model.split_syllables(), 0)
        self.assertEqual(model.lines[0]["words"][0]["syllables"], parts)
        self.assertEqual(len(model.history), 3)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "karaoke.words.json"
            write_json(path, project_data({"lines": self.lines}))
            draft = TimingDraft(path)
            draft.write(model)
            with patch("karaoke_app.application.services.timing_editor.suggest_syllables",
                       side_effect=AssertionError):
                restored = draft.restore(TimingEditor(self.lines, 4))
            self.assertEqual(restored.lines, model.lines)
            self.assertEqual(restored.undo(), (1, 0))
            self.assertEqual(restored.undo(), (0, 0))
            self.assertEqual(restored.lines[0]["words"][0]["syllables"][0]["end"], .4)
            restored.redo()
            restored.redo()
            self.assertEqual(restored.lines, model.lines)

    def test_invalid_batch_is_atomic_and_drag_keeps_internal_pause(self):
        model = self.model
        before = deepcopy(model.lines)
        self.assertEqual(model.split_syllables(), 2)
        model.undo()
        self.assertEqual(model.lines, before)
        word = model.lines[0]["words"][0]
        with self.assertRaises(ValueError):
            divide_word(word, ["Hel", "lo"])
        parts = divide_word(word, ["He", "llo,"])
        with self.assertRaises(ValueError):
            model.set_syllables([(0, 0, parts), (1, 0, parts)])
        self.assertEqual(model.lines, before)
        model.redo()
        parts[0]["end"] = .3
        word = dict(word, syllables=parts)
        moved = move_boundary(word, 1, .45)
        self.assertAlmostEqual(moved["syllables"][1]["start"], .55)
        self.assertEqual(moved["end"], .8)
        self.assertEqual(move_boundary(word, 1, -1)["syllables"][0]["end"], .001)
        self.assertLess(move_boundary(word, 1, 100)["syllables"][1]["start"], .8)
        self.assertEqual([p["end"] for p in divide_word(moved, ["Hel", "lo,"])], [.45, .8])
        self.assertEqual(divide_word(moved, ["Hello,"]), [dict(text="Hello,", start=0, end=.8)])
