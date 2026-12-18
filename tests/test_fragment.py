import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
        self.model = TimingEditor(self.lines, 5)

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
            write_json(path, {"lines": self.lines})
            draft = TimingDraft(path)
            draft.write(self.model)
            recovered = draft.restore(TimingEditor(self.lines, 5))
            self.assertEqual(recovered.lines, self.model.lines)
            recovered.undo()
            self.assertEqual(recovered.lines, self.lines)
            recovered.redo()
            self.assertEqual(recovered.lines, self.model.lines)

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
