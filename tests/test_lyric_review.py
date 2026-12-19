from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from karaoke_app.infrastructure.transcript import project_data
from karaoke_app.application.services.lyric_review import review_words
from karaoke_app.application.services.timing_editor import TimingDraft, TimingEditor
from karaoke_app.core.config import AppConfig
from karaoke_app.core.helpers import write_json
from karaoke_app.infrastructure.media import fragment


def line(text, start=0):
    words = [dict(word=t, start=start+i, end=start+i+1) for i, t in enumerate(text.split())]
    return dict(text=text, start=start, end=start+len(words), words=words)


class LyricReviewTests(unittest.TestCase):
    def test_adjacent_repeats_are_candidates_until_confirmed_by_vocals(self):
        lines = [line("Go go!"), line("Go go!", 6)]
        before = deepcopy(lines)
        self.assertEqual(len(review_words(lines)), 2)
        suggestions = review_words(lines, [(.2, "go"), (1.2, "Go"), (3.8, "noise"), (6.2, "go")])
        self.assertEqual(len(suggestions), 1)
        self.assertEqual((suggestions[0].line, suggestions[0].after), (1, "go!"))
        self.assertEqual(lines, before)

    def test_insertions_and_draft_replay(self):
        lines = [line("Hold me!")]
        for observations, expected in [
                (["Please", "hold", "me"], "Please Hold me!"),
                (["hold", "on", "to", "me"], "Hold on to me!"),
                (["hold", "me", "now"], "Hold me! now")]:
            with self.subTest(expected=expected), TemporaryDirectory() as work:
                model = TimingEditor(lines, 4)
                items = review_words(model.lines, [(i*.45, word) for i, word in enumerate(observations)])
                item, = items
                self.assertEqual(item.after, expected)
                self.assertFalse(model.history)
                model.edit_text(item.line, item.word, item.action, item.text)
                self.assertEqual(model.lines[0]["text"], expected)
                model.undo()
                self.assertEqual(model.lines[0]["text"], "Hold me!")
                model.redo()
                path = Path(work) / "karaoke.words.json"
                write_json(path, project_data({"lines": lines}))
                draft = TimingDraft(path)
                draft.write(model)
                self.assertEqual(draft.restore(TimingEditor(lines, 4)).lines, model.lines)

    def test_no_substitutions_joined_words_or_edits_across_refrains(self):
        for text, heard in [("Hold me", ["hold", "you"]), ("Turn around", ["turnaround"]),
                            ("Firelight", ["fire", "light"]), ("Wait!", ["wait"])]:
            self.assertFalse(review_words([line(text)], [(i*.4, w) for i, w in enumerate(heard)]))
        lines = [line("Stay here"), line("Stay here", 10)]
        item, = review_words(lines, [(10, "Stay"), (10.4, "right"), (11, "here")])
        self.assertEqual((item.line, item.after), (1, "Stay right here"))

    def test_vocal_scan_uses_forward_maps_and_temporary_output(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            path = root / "transcript/karaoke.words.json"
            path.parent.mkdir()
            write_json(path, {"language": "en"})
            before = path.read_bytes()
            maps = root / "alignment"
            (maps / "previous").mkdir(parents=True)
            write_json(maps / "previous/time_mapping.json", [[0, 0], [5, 10]])
            write_json(maps / "time_mapping.json", [[0, 1], [10, 11]])
            data = {"segments": [{"words": [dict(word=" Stay", start=1, end=2)]}]}
            with (patch.object(fragment, "detect_best_runtime"),
                  patch.object(fragment, "_detect_device", return_value=("cpu", "int8")),
                  patch.object(fragment, "_whisper", return_value=data) as whisper):
                result = fragment.recognize_vocals(path, root / "vocals.wav", AppConfig())
            self.assertEqual(result, [(4, "Stay")])
            self.assertFalse(whisper.call_args.args[2].parent.exists())
            self.assertEqual(path.read_bytes(), before)
