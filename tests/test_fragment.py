import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from karaoke_app.infrastructure.transcript import project_data
from karaoke_app.application.services.timing_editor import TimingDraft, TimingEditor
from karaoke_app.application.services.timing_quality import timing_issues
from karaoke_app.core.helpers import write_json
from karaoke_app.infrastructure.media import fragment


class FragmentTests(unittest.TestCase):
    def setUp(self):
        self.lines = [
            {"text": "One two", "start": 1, "end": 2, "words": [
                {"word": "One", "start": 1, "end": 1.5},
                {"word": "two", "start": 1.5, "end": 2}]},
            {"text": "Three four", "start": 3, "end": 4, "words": [
                {"word": "Three", "start": 3, "end": 3.5},
                {"word": "four", "start": 3.5, "end": 4}]}]
        self.lines = project_data({"lines": self.lines})["lines"]
        self.model = TimingEditor(self.lines, 5)

    def test_paste_partial_lines_as_an_independent_snapshot(self):
        model = TimingEditor(self.lines, 10)
        clip = model.copy_fragment((0, 1), (1, 0))
        self.assertFalse(model.history)
        model.edit_text(0, 1, "word", "changed")
        self.assertEqual(model.paste_fragment(4.125, clip), (2, 0, (3, 0)))
        self.assertEqual(model.lines[2:], project_data({"lines": [
            dict(text="two", start=4.125, end=4.625, words=[dict(word="two", start=4.125, end=4.625)]),
            dict(text="Three", start=5.625, end=6.125, words=[dict(word="Three", start=5.625, end=6.125)])]})["lines"])
        model.paste_fragment(8, clip)
        self.assertEqual(model.lines[-1]["end"], 10)
        self.assertEqual(model.undo(), (3, None))
        self.assertEqual(len(model.lines), 4)
        self.assertEqual(model.redo(), (4, 0, (5, 0)))
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "karaoke.words.json"
            write_json(path, project_data({"lines": self.lines}))
            draft = TimingDraft(path)
            draft.write(model)
            restored = draft.restore(TimingEditor(self.lines, 10))
            self.assertEqual(restored.lines, model.lines)
            for _ in range(3):
                restored.undo()
            self.assertEqual(restored.lines, self.lines)

    def test_paste_in_a_rest_splits_destination_atomically(self):
        model = self.model
        model.edit_text(0, None, "merge")
        original = model.lines[0]
        clip = model.copy_fragment((0, 0), (0, 1))
        self.assertEqual(model.paste_fragment(2, clip), (1, 0, (1, 1)))
        self.assertEqual([line["text"] for line in model.lines], ["One two", "One two", "Three four"])
        self.assertEqual(model.lines[::2], self.lines)
        self.assertEqual(model.lines[1]["words"][1]["start"], 2.5)
        model.undo()
        self.assertEqual(model.lines, [original])
        self.assertEqual(model.redo(), (1, 0, (1, 1)))

    def test_paste_uses_silence_in_adjacent_line_padding(self):
        clip = self.model.copy_fragment((0, 0), (0, 1))
        self.model.lines[0]["end"] = 2.2
        self.model.lines[1]["start"] = 2.8
        self.model.paste_fragment(2, clip)
        self.assertEqual(self.model.lines[::2], self.lines)
        self.model.undo()
        self.assertEqual(self.model.lines[0]["end"], 2.2)
        self.assertEqual(self.model.lines[1]["start"], 2.8)

    def test_paste_rejects_collisions_and_invalid_input_without_losing_redo(self):
        model = self.model
        clip = model.copy_fragment((0, 0), (0, 1))
        model.paste_fragment(0, clip)
        model.undo()
        for at in (-.001, .001, 1, 2.001, 4.001):
            with self.assertRaises(ValueError):
                model.paste_fragment(at, clip)
        for invalid in [[], [[]], [[("one", 0, 0)]], [[("one", 0, .3), ("two", .2, .5)]]]:
            with self.assertRaises(ValueError):
                model.paste_fragment(0, invalid)
        self.assertEqual(model.lines, self.lines)
        self.assertFalse(model.history)
        self.assertEqual(model.redo(), (0, 0, (0, 1)))

    def test_range_shift_preserves_pauses_and_replays_in_one_step(self):
        self.lines[0]["words"][0]["syllables"][0]["end"] = 1.25
        self.lines[0]["words"][0]["end"] = 1.25
        self.lines[1]["words"][1]["syllables"][0]["start"] = 3.75
        self.lines[1]["words"][1]["start"] = 3.75
        model = TimingEditor(self.lines, 5)
        first, last = (0, 1), (1, 0)
        self.assertEqual(model.shift_limits(first, last), (-250, 250))
        for invalid in (-251, 251, 1.5):
            with self.assertRaises(ValueError):
                model.shift_range(first, last, invalid)
        model.shift_range(first, last, 0)
        self.assertFalse(model.history)
        self.assertEqual(model.lines, self.lines)
        model.shift_range(first, last, -123)
        a, b = model.lines
        self.assertEqual((a["start"], a["end"], b["start"], b["end"]), (1, 1.877, 2.877, 4))
        self.assertEqual(a["words"][1]["start"], 1.377)
        self.assertEqual(b["words"][0]["end"], 3.377)
        self.assertEqual(a["words"][0], self.lines[0]["words"][0])
        self.assertEqual(b["words"][1], self.lines[1]["words"][1])
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "karaoke.words.json"
            write_json(path, project_data({"lines": self.lines}))
            draft = TimingDraft(path)
            draft.write(model)
            restored = draft.restore(TimingEditor(self.lines, 5))
            self.assertEqual(restored.lines, model.lines)
            restored.undo()
            self.assertEqual(restored.lines, self.lines)
            self.assertFalse(restored.history)
            restored.redo()
            self.assertEqual(restored.lines, model.lines)

    def test_range_shift_respects_line_padding_and_recording_edges(self):
        self.model.lines[0]["start"] = .9
        self.model.lines[1]["end"] = 4.1
        first, last = (0, 0), (1, 1)
        self.assertEqual(self.model.shift_limits(first, last), (-900, 900))
        self.model.shift_range(first, last, 900)
        self.assertEqual(self.model.lines[-1]["end"], 5)
        self.assertEqual(self.model.lines[-1]["words"][-1]["end"], 4.9)
        with self.assertRaises(ValueError):
            self.model.shift_range(first, last, 1)
        self.model.shift_range(first, last, -1800)
        self.assertEqual(self.model.lines[0]["start"], 0)
        with self.assertRaises(ValueError):
            self.model.shift_range(first, last, -1)

    def test_range_shift_rejects_internal_overlap_and_locked_ranges(self):
        self.assertEqual(self.model.shift_limits((0, 1), (1, 0)), (0, 0))
        self.model.lines[0]["words"][1]["start"] = 1.4
        with self.assertRaises(ValueError):
            self.model.shift_range((0, 0), (0, 1), 10)
        self.assertFalse(self.model.history)

    def test_exact_contact_with_fractional_neighbor(self):
        self.model.lines[0]["words"][0]["end"] = 1.2000000000000002
        self.model.shift_range((0, 1), (1, 0), -300)
        a, b = self.model.lines[0]["words"]
        self.assertEqual(a["end"], b["start"])

    def test_quality_checks_timing_and_optional_vocals(self):
        self.assertEqual(timing_issues(self.lines, 5), {})
        samples = [20]*500
        samples[150:200] = [0]*50
        samples[300:325] = [0]*25
        issues = timing_issues(self.lines, 5, samples)
        self.assertEqual(list(issues), [(0, 1), (1, 0)])
        self.assertIn("vocal signal", issues[0, 1])
        self.assertIn("later", issues[1, 0])
        self.lines[0]["words"][1].update(start=1.48, end=1.52)
        issues = timing_issues(self.lines, 5)
        self.assertIn("Overlaps", issues[0, 0])
        self.assertIn("65 ms", issues[0, 1])

    def test_cross_line_edit_keeps_neighbors_gaps_and_draft(self):
        first, last = (0, 1), (1, 0)
        _, words, start, end = self.model.fragment(first, last)
        self.assertEqual((words, start, end), (["two", "Three"], 1.5, 3.5))
        for invalid in ([(1.4, 2), (3, 3.4)], [(1.6, 3.2), (3.1, 3.4)], [(1.7, 2)]):
            with self.assertRaises(ValueError):
                self.model.apply_alignment(first, last, invalid)
        self.assertEqual(self.model.lines, self.lines)
        self.assertFalse(self.model.history)
        self.model.apply_alignment(first, last, [(1.6, 1.9), (3.1, 3.4)])
        a, b = self.model.lines
        self.assertEqual((a["end"], b["start"]), (1.9, 3.1))
        self.assertEqual(a["words"][0], self.lines[0]["words"][0])
        self.assertEqual(b["words"][1], self.lines[1]["words"][1])
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "karaoke.words.json"
            write_json(path, project_data({"lines": self.lines}))
            draft = TimingDraft(path)
            draft.write(self.model)
            recovered = draft.restore(TimingEditor(self.lines, 5))
            self.assertEqual(recovered.lines, self.model.lines)
            recovered.undo()
            self.assertEqual(recovered.lines, self.lines)
            recovered.redo()
            self.assertEqual(recovered.lines, self.model.lines)

    def test_syllables_align_intact_words_through_nested_maps(self):
        from karaoke_app.core.config import AppConfig
        from karaoke_app.core.segments import segmented

        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            path = root / "transcript/karaoke.words.json"
            path.parent.mkdir()
            write_json(path, {"language": "en"})
            folder = root / "alignment"
            (folder / "previous").mkdir(parents=True)
            write_json(folder / "time_mapping.json", [[0, 1], [10, 11]])
            write_json(folder / "previous/time_mapping.json", [[0, 0], [5, 10]])
            word = segmented(dict(word="Hello!", start=3, end=5))
            # Clip starts at vocal time .9, and the second syllable starts at 1.3.
            rows = [[[t, t+.02, .8] for t in (.1, .2, .3, .4, .75)]]
            with (patch.object(fragment, "_run") as ffmpeg,
                  patch.object(fragment, "detect_best_runtime"),
                  patch.object(fragment, "_detect_device", return_value=("cpu", "int8")),
                  patch.object(fragment, "_ctc_times", return_value=rows) as align):
                result, skipped = fragment.align_syllables(path, root / "vocals.wav", [(2, 1, word)], AppConfig())
            self.assertEqual(skipped, 0)
            cmd = ffmpeg.call_args.args[0]
            self.assertAlmostEqual(float(cmd[cmd.index("-ss")+1]), .9)
            self.assertEqual(align.call_args.args[:2], (["Hello!"], "en"))
            self.assertTrue(align.call_args.kwargs["characters"])
            self.assertEqual(result, [(2, 1, [dict(text="Hel", start=3, end=3.6),
                                             dict(text="lo!", start=3.6, end=5)])])
            self.assertEqual(len(word["syllables"]), 1)

    def test_syllable_alignment_respects_custom_divisions_and_skips_weak_onsets(self):
        from karaoke_app.core.config import AppConfig
        from karaoke_app.core.segments import segmented

        word = segmented(dict(word="Music", start=1, end=2, syllables=[
            dict(text="Mus", start=1, end=1.5), dict(text="ic", start=1.55, end=2)]))
        frames = [[t, t+.02, .9] for t in (1, 1.1, 1.2, 1.8, 1.9)]

        def align(rows):
            with patch.object(fragment, "_align_audio", return_value=([rows], lambda t: t)):
                return fragment.align_syllables(None, None, [(0, 0, word)], AppConfig())

        updates, skipped = align(frames)
        self.assertEqual(skipped, 0)
        self.assertEqual(updates[0][2], [dict(text="Mus", start=1, end=1.75),
                                         dict(text="ic", start=1.8, end=2)])
        for invalid in [[], frames[:-1], frames[:3]+[[1.8, 1.82, .001]]+frames[4:],
                        frames[:3]+[[2.1, 2.12, .9], [2.2, 2.22, .9]]]:
            self.assertEqual(align(invalid), ([], 1))
        self.assertEqual(word["syllables"][0]["end"], 1.5)

    def test_clip_uses_inverse_maps_and_restores_project_time(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            path = root / "transcript/karaoke.words.json"
            path.parent.mkdir()
            write_json(path, {"language": "en"})
            folder = root / "alignment"
            (folder / "previous").mkdir(parents=True)
            write_json(folder / "time_mapping.json", [[0, 1], [10, 11]])
            write_json(folder / "previous/time_mapping.json", [[0, 0], [5, 10]])
            segments = [{"words": [{"word": "two", "start": .2, "end": .6}]}]
            with (patch.object(fragment, "_run") as ffmpeg,
                  patch.object(fragment, "detect_best_runtime"),
                  patch.object(fragment, "_detect_device", return_value=("cpu", "int8")),
                  patch.object(fragment, "_forced_segments", return_value=segments) as align):
                result = fragment.align_fragment(path, root / "vocals.wav", ["two"], 3, 5)
            cmd = ffmpeg.call_args.args[0]
            self.assertEqual(float(cmd[cmd.index("-ss")+1]), 1)
            self.assertEqual(float(cmd[cmd.index("-t")+1]), 1)
            self.assertEqual(align.call_args.args[:2], ("two", "en"))
            self.assertEqual(result, [(3.4, 4.2)])
