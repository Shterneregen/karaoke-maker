import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from karaoke_app.infrastructure.transcript import project_data
from karaoke_app.application.services.version_comparison import compare_versions
from karaoke_app.core.helpers import write_json


def line(text, start):
    return dict(text=text, start=start, end=start+1,
                words=[dict(word=text, start=start, end=start+1)])


class ComparisonTests(unittest.TestCase):
    def test_insert_and_remove_around_repeated_lyrics(self):
        source = [line("Verse", 0), line("Again", 10), line("Again", 40)]
        target = [line("Verse", 0), line("Again", 40)]
        rows = compare_versions(source, target)
        self.assertEqual([(r.left, r.right) for r in rows], [(0, 0), (1, None), (2, 1)])
        self.assertEqual(rows[1].change, "Removed")
        self.assertEqual(rows[1].words[0].change, "Removed")
        self.assertEqual(compare_versions(target, source)[1].change, "Added")

    def test_word_only_shift_and_insertion_preserve_matching_suffix(self):
        original = dict(text="One two", start=0, end=2, words=[
            dict(word="One", start=.1, end=.5), dict(word="two", start=1, end=2)])
        shifted = dict(original, words=[dict(word="One", start=.05, end=.6), original["words"][1]])
        row = compare_versions([original], [shifted])[0]
        self.assertEqual(row.change, "Timing")
        self.assertEqual(row.delta, (0, 0))
        self.assertEqual(row.words[0].delta, (-50, 100))
        shifted["text"] = "One and two"
        shifted["words"].insert(1, dict(word="and", start=.6, end=1))
        row = compare_versions([original], [shifted])[0]
        self.assertEqual(row.change, "Text + Timing")
        self.assertEqual([w.change for w in row.words], ["Timing", "Added", "Unchanged"])

    def test_saved_transcript_without_audio(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "karaoke.words.json"
            write_json(path, project_data({"lines": [line("Hello!", 1)]}))
            self.assertEqual(compare_versions(path, [line("hello", 1)])[0].change, "Text")
            self.assertEqual(compare_versions(path, [line("Hello!", 1.0001)])[0].change, "Unchanged")
            self.assertEqual(compare_versions(path, [line("Hello!", .9)])[0].delta, (-100, -100))
            write_json(path, {"lines": []})
            with self.assertRaises(ValueError):
                compare_versions(path, [])
