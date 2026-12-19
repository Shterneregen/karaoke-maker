from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from karaoke_app.infrastructure.transcript import project_data
from karaoke_app.application.services.batch_alignment import flagged_regions, propose_alignment
from karaoke_app.application.services.timing_editor import TimingDraft, TimingEditor
from karaoke_app.application.services.timing_quality import timing_issues
from karaoke_app.core.config import AppConfig
from karaoke_app.core.helpers import write_json
from karaoke_app.infrastructure.projects import TRANSCRIPT
from karaoke_app.infrastructure.transcript import read_project


class BatchTests(unittest.TestCase):
    def setUp(self):
        words = [dict(word="Again!", start=1, end=1.05, syllables=[
                     dict(text="A", start=1, end=1.02), dict(text="gain!", start=1.02, end=1.05)]),
                 dict(word="here", start=1.4, end=2),
                 dict(word="Again!", start=2.2, end=2.24)]
        self.model = TimingEditor([dict(text="Again! here Again!", start=1, end=2.24, words=words)], 5)
        self.original = deepcopy(self.model.lines)
        self.batch = [((0, 0), (0, 0), [(.9, 1.3, .92)]),
                      ((0, 2), (0, 2), [(2.1, 2.5, .82)])]

    def test_only_consecutive_flags_share_a_region(self):
        lines = self.model.lines
        self.assertEqual(flagged_regions(lines, timing_issues(lines, 5)), [r[:2] for r in self.batch])
        self.assertEqual(flagged_regions(lines, {}), [])
        self.assertEqual(flagged_regions(lines, {(0, 0), (0, 1), (0, 2)}), [((0, 0), (0, 2))])
        lines[0]["words"][2].update(start=4, end=4.05)
        self.assertEqual(len(flagged_regions(lines, {(0, 0), (0, 1), (0, 2)})), 2)

    def test_preview_keeps_the_source_and_rechecks_vocal_activity(self):
        cfg = AppConfig()
        with patch("karaoke_app.application.services.batch_alignment.align_fragment",
                   return_value=self.batch[0][2]) as align:
            proposal = propose_alignment(self.model, self.batch[0][:2], "path", "voice", [0]*500, cfg)
            self.assertEqual(align.call_args.kwargs["cfg"], cfg)
            self.assertEqual(align.call_args.args[2], ["Again!"])
        self.assertTrue(proposal.changed)
        self.assertIn("vocal", proposal.issues[(0, 0)])
        self.assertEqual(self.model.lines, self.original)
        self.assertFalse(self.model.history)

    def test_invalid_second_region_leaves_no_partial_changes(self):
        for invalid in [((0, 2), (0, 2), [(1.9, 2.4)]), self.batch[0]]:
            with self.assertRaises(ValueError):
                self.model.apply_alignment_batch([self.batch[0], invalid])
            self.assertFalse(self.model.history)
            self.assertEqual(self.model.lines, self.original)

    def test_single_edit_draft_save_and_reopen(self):
        model = self.model
        model.apply_alignment_batch(self.batch)
        self.assertFalse(timing_issues(model.lines, 5))
        self.assertEqual(model.lines[0]["words"][1], self.original[0]["words"][1])
        self.assertEqual(model.lines[0]["words"][0]["syllables"][1]["end"], 1.3)
        self.assertEqual(model.undo(), (0, 0))
        self.assertEqual(model.lines, self.original)
        self.assertEqual(model.redo(), (0, 0))
        with TemporaryDirectory() as work:
            root = Path(work)
            source = root / "Song" / TRANSCRIPT
            source.parent.mkdir(parents=True)
            write_json(source, project_data(dict(lines=self.original)))
            audio = root / "Song/stems/instrumental.wav"
            audio.parent.mkdir()
            audio.touch()
            draft = TimingDraft(source)
            draft.write(model)
            restored = draft.restore(TimingEditor(self.original, 5))
            self.assertEqual(restored.lines, model.lines)
            saved = restored.save(source, audio, root) / TRANSCRIPT
            self.assertEqual(read_project(saved)["lines"], model.lines)
            self.assertIn("[00:00.90]Again! here Again!", saved.with_name("karaoke.lrc").read_text().replace("] ", "]"))
            self.assertEqual(read_project(source)["lines"], self.original)
