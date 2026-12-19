import tempfile
import unittest
from pathlib import Path

from karaoke_app.infrastructure.transcript import project_data
from karaoke_app.application.services.timing_editor import TimingDraft, TimingEditor, display_time, parse_time
from karaoke_app.core.helpers import read_json, write_json


class TimingEditorTests(unittest.TestCase):
    def setUp(self):
        self.lines = [
            {"text": "One two", "start": 1, "end": 3, "words": [
                {"word": "One", "start": 1, "end": 2},
                {"word": "two", "start": 2, "end": 3},
            ]},
            {"text": "Three", "start": 3, "end": 4, "words": [
                {"word": "Three", "start": 3, "end": 4},
            ]},
        ]
        self.lines = project_data({"lines": self.lines})["lines"]
        self.editor = TimingEditor(self.lines, duration=5)

    def test_literal_search_filters_and_repeated_timing_anchors(self):
        words = ["До", "дома", "до", "до!"]
        line = dict(text=" ".join(words), start=0, end=4, words=[
            dict(word=w, start=i, end=i+.8) for i, w in enumerate(words)])
        line = project_data({"lines": [line]})["lines"][0]
        model = TimingEditor([line], 5)
        self.assertEqual(model.find_lyrics("до", "X")[0].count, 4)
        self.assertEqual(model.find_lyrics("до", "X", True, True)[0].count, 2)
        self.assertFalse(model.find_lyrics(".", "X"))
        self.assertEqual(model.find_lyrics("!", r"\1")[0].after, r"До дома до до\1")
        preview = model.find_lyrics("до", "two words", False, True)[0]
        self.assertEqual(model.lines, [line])
        model.replace_lyrics("до", "two words", False, True, [0])
        self.assertEqual(model.lines[0]["text"], preview.after)
        self.assertEqual(model.lines[0]["words"][2], line["words"][1])
        self.assertEqual([w["start"] for w in model.lines[0]["words"]], [0, .4, 1, 2, 2.4, 3, 3.4])
        model.undo()
        model.replace_lyrics("до", "", False, True, [0])
        self.assertEqual(model.lines[0]["words"][0], line["words"][1])
        self.assertFalse(model.redo_history)

    def test_batch_replace_atomic_history_and_draft(self):
        model = self.editor
        model.lines[1]["words"][0]["word"] = "Conflict"
        with self.assertRaisesRegex(ValueError, "Line 2"):
            model.replace_lyrics("e", "x", False, False, [0, 1])
        model.lines[1]["words"][0]["word"] = "Three"
        self.assertEqual(model.lines, self.lines)
        self.assertFalse(model.history)
        model.replace_lyrics("e", "x", False, False, [0, 1])
        self.assertEqual([l["text"] for l in model.lines], ["Onx two", "Thrxx"])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "karaoke.words.json"
            write_json(path, project_data({"lines": self.lines}))
            draft = TimingDraft(path)
            draft.write(model)
            restored = draft.restore(TimingEditor(self.lines, 5))
            self.assertEqual(restored.lines, model.lines)
            self.assertEqual(restored.undo(), (0, None))
            self.assertEqual(restored.lines, self.lines)
            self.assertEqual(restored.redo(), (0, None))
            self.assertEqual(restored.lines, model.lines)

    def test_replace_insert_delete_and_preserve_anchors(self):
        model = self.editor
        model.edit_text(0, None, "line", "  Hello,   world! ")
        self.assertEqual(model.lines[0]["text"], "Hello, world!")
        self.assertEqual(model.lines[0]["words"][1]["start"], 2)
        model.edit_text(0, 1, "before", "new")
        self.assertEqual(model.lines[0]["text"], "Hello, new world!")
        self.assertEqual([w["start"] for w in model.lines[0]["words"]], [1, 2, 2.5])
        model.edit_text(0, 1, "delete")
        self.assertEqual(model.lines[0]["words"][1], dict(word="world!", start=2, end=3,
                                                            syllables=[dict(text="world!", start=2, end=3)]))
        model.edit_text(0, 1, "after", "world!")
        model.edit_text(0, 2, "word", "again")
        self.assertEqual(model.lines[0]["text"], "Hello, world! again")
        self.assertEqual(model.lines[1], self.lines[1])

    def test_structural_edits_replay_with_timing_changes(self):
        model = self.editor
        self.assertEqual(model.edit_text(0, 1, "split"), (1, 0))
        model.change(2, 0, 3.2, 4)
        model.edit_text(1, None, "merge")
        self.assertEqual(model.lines[1]["words"][1]["start"], 3.2)
        model.edit_text(0, 0, "delete")
        self.assertEqual([line["text"] for line in model.lines], ["two Three"])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "karaoke.words.json"
            write_json(path, project_data({"lines": self.lines}))
            draft = TimingDraft(path)
            draft.write(model)
            restored = draft.restore(TimingEditor(self.lines, 5))
            self.assertEqual(restored.lines, model.lines)
            for _ in range(4):
                restored.undo()
            self.assertEqual(restored.lines, self.lines)
            for _ in range(4):
                i, j = restored.redo()
                self.assertLess(i, len(restored.lines))
                if j is not None:
                    self.assertLess(j, len(restored.lines[i]["words"]))
            self.assertEqual(restored.lines, model.lines)

    def test_split_legacy_overlap_and_undo(self):
        self.editor.lines[0]["words"][1]["start"] = 1
        self.editor.edit_text(0, 1, "split")
        self.assertEqual(self.editor.lines[0]["end"], 2)
        self.assertEqual(self.editor.lines[1]["start"], 2)
        self.editor.undo()
        self.assertEqual(self.editor.lines[0]["words"][1]["start"], 1)

    def test_inconsistent_lyrics_require_confirmation_before_split(self):
        model = self.editor
        model.lines[0]["text"] = "One two more"
        with self.assertRaises(ValueError):
            model.edit_text(0, 1, "split")
        model.edit_text(0, None, "line", "One two more")
        model.edit_text(0, 1, "split")
        self.assertEqual(model.lines[1]["text"], "two more")
        self.assertEqual(model.lines[1]["end"], 3)

    def test_reject_empty_and_invalid_text_operations(self):
        for args in [(0, None, "line", " "), (1, None, "merge"), (0, 0, "split"),
                     (0, 2, "delete"), (0, None, "before", "x")]:
            with self.assertRaises(ValueError):
                self.editor.edit_text(*args)
        self.assertEqual(self.editor.lines, self.lines)
        self.assertFalse(self.editor.history)
        self.editor.edit_text(0, None, "line", "One")
        self.editor.edit_text(1, 0, "delete")
        with self.assertRaises(ValueError):
            self.editor.edit_text(0, 0, "delete")

    def test_markers_are_absolute_sorted_and_replay_with_lyric_changes(self):
        markers = [{"time": 3.5, "kind": "Verse"}]
        model = TimingEditor(self.lines, 5, markers)
        model.set_marker(0, "Verse")
        model.edit_text(0, 1, "split")
        model.set_marker(2.125, "Chorus")
        self.assertFalse(model.set_marker(2.125, "Chorus"))
        self.assertEqual(list(model.marker_labels()), ["Verse 1", "Chorus 1", "Verse 2"])
        model.set_marker(2.125, "Instrumental")
        model.set_marker(3.5, None)
        self.assertEqual(len(model.history), 5)
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "karaoke.words.json"
            write_json(path, project_data({"lines": self.lines, "markers": markers}))
            draft = TimingDraft(path)
            draft.write(model)
            restored = draft.restore(TimingEditor(self.lines, 5, markers))
            self.assertEqual(restored.markers, model.markers)
            self.assertEqual(restored.lines, model.lines)
            for _ in range(5):
                restored.undo()
            self.assertEqual(restored.markers, markers)
            self.assertEqual(restored.lines, self.lines)
            for _ in range(5):
                restored.redo()
            self.assertEqual(restored.markers, model.markers)
            self.assertEqual(restored.lines, model.lines)

    def test_marker_validation_is_atomic(self):
        for at, kind in [(-1, "Verse"), (5, "Verse"), (float("nan"), "Verse"), (2, "Other")]:
            with self.assertRaises(ValueError):
                self.editor.set_marker(at, kind)
        self.assertFalse(self.editor.markers)
        self.assertFalse(self.editor.history)

    def test_minutes_seconds_and_decimal_comma(self):
        self.assertEqual(parse_time("01:02.345"), 62.345)
        self.assertEqual(parse_time("62,345"), 62.345)
        self.assertEqual(display_time(59.9999), "01:00.000")
        for value in ("", "nan", "-1", "1:60", "1:10:20"):
            with self.assertRaises(ValueError):
                parse_time(value)

    def test_tap_sequence_is_atomic_and_restorable(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "karaoke.words.json"
            write_json(path, project_data({"lines": self.lines}))
            draft = TimingDraft(path)
            with self.assertRaises(ValueError):
                self.editor.change(0, None, 1, 3, True, [1, 1, 3])
            self.assertEqual(self.editor.lines, self.lines)
            self.editor.change(0, None, .8, 3.2, True, [.8, 1.7, 3.2])
            draft.write(self.editor)
            self.assertEqual(read_json(path)["lines"], self.lines)
            recovered = TimingDraft(path).restore(TimingEditor(self.lines, duration=5))
            self.assertEqual(recovered.lines, self.editor.lines)
            self.assertEqual(recovered.lines[1]["start"], 3.2)
            self.assertEqual(recovered.lines[0]["words"][1]["start"], 1.7)
            recovered.undo()
            self.assertEqual(recovered.lines, self.lines)
            write_json(path, {"lines": []})
            with self.assertRaises(ValueError):
                TimingDraft(path).restore(TimingEditor(self.lines, duration=5))
            draft.write(recovered)
            self.assertFalse(draft.path.exists())

    def test_resizing_line_scales_word_intervals(self):
        self.editor.change(0, None, 0, 3)
        words = self.editor.lines[0]["words"]
        self.assertEqual([(w["start"], w["end"]) for w in words], [(0, 1.5), (1.5, 3)])
        self.assertEqual(self.lines[0]["start"], 1)

    def test_redo_restores_neighbors_and_new_edit_discards_future(self):
        self.editor.change(0, 1, 1.95, 3.05, adjust_neighbors=True)
        self.editor.change(1, None, 3.1, 4.1)
        self.editor.undo()
        self.editor.undo()
        self.assertEqual(self.editor.lines, self.lines)
        self.assertEqual(self.editor.redo(), (0, 1))
        self.assertEqual(self.editor.lines[0]["words"][0]["end"], 1.95)
        self.assertEqual(self.editor.lines[1]["start"], 3.05)
        self.assertEqual(self.editor.redo(), (1, None))
        self.assertEqual(self.editor.lines[1]["start"], 3.1)
        self.editor.undo()
        self.editor.change(1, None, 3.2, 4)
        self.assertFalse(self.editor.redo_history)

    def test_word_edit_can_adjust_both_neighbors_and_undo(self):
        self.editor.change(0, 1, 1.95, 3.05, adjust_neighbors=True)
        first, second = self.editor.lines
        self.assertEqual(first["words"][0]["end"], 1.95)
        self.assertEqual(first["end"], 3.05)
        self.assertEqual(second["start"], 3.05)
        self.assertEqual(second["words"][0]["start"], 3.05)
        self.assertEqual(self.editor.undo(), (0, 1))
        self.assertEqual(self.editor.lines, self.lines)

    def test_invalid_edits_are_atomic(self):
        for start, end, adjust in ((-1, 2, True), (2, 2, True), (2, 6, True),
                                   (1.9, 3, False), (2, 3.1, False), (1.5, 4, True)):
            with self.assertRaises(ValueError):
                self.editor.change(0, 1, start, end, adjust)
            self.assertEqual(self.editor.lines, self.lines)
            self.assertFalse(self.editor.history)

    def test_save_copies_audio_and_maps_and_updates_both_exports(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work) / "Song"
            for name in ("transcript", "stems", "alignment"):
                (root / name).mkdir(parents=True)
            path = root / "transcript/karaoke.words.json"
            write_json(path, project_data({"lines": self.lines, "language": "en", "reference_id": "YXiaFBt_pXs"}))
            audio = root / "stems/no_vocals.wav"
            audio.write_bytes(b"music")
            (root / "stems/vocals.wav").write_bytes(b"voice")
            (root / "alignment/time_mapping.json").write_text("[]")
            (root / "alignment/alignment_report.json").write_text("{}")
            self.editor.change(0, None, .75, 2.75)
            saved = self.editor.save(path, audio, Path(work))
            self.assertEqual(read_json(path)["lines"], self.lines)
            data = read_json(saved / "transcript/karaoke.words.json")
            self.assertEqual(data["reference_id"], "YXiaFBt_pXs")
            self.assertEqual(data["lines"][0]["words"][1]["start"], 1.75)
            self.assertEqual((saved / data["audio"]["instrumental"]).read_bytes(), b"music")
            self.assertEqual((saved / data["audio"]["vocals"]).read_bytes(), b"voice")
            self.assertTrue((saved / "alignment/time_mapping.json").exists())
            self.assertIn("[00:00.75] One two", (saved / "transcript/karaoke.lrc").read_text())
            self.assertNotEqual(self.editor.save(path, audio, Path(work)), saved)
