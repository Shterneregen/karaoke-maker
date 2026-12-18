import unittest

from karaoke_app.application.services.timing_accuracy import measure_timing_accuracy


def line(*items):
    return dict(text=" ".join(t for t, _, _ in items),
                words=[dict(word=t, start=a, end=b) for t, a, b in items])


class TimingAccuracyTests(unittest.TestCase):
    def test_round_timestamps_before_subtraction_like_the_comparison_table(self):
        report = measure_timing_accuracy([line(("A", .00049, 1))], [line(("A", .00051, 1))])
        self.assertEqual(report.start.bias_ms, 1)
        self.assertEqual(report.end.mae_ms, 0)

    def test_repeated_words_rewrapped_with_early_late_and_unchanged_boundaries(self):
        reviewed = [line(("Go", 1, 2), ("Go", 3, 4)), line(("Home!", 5, 6))]
        generated = [line(("Go", .9, 2.2)), line(("Go", 3.1, 4.1), ("Home!", 5, 6))]
        report = measure_timing_accuracy(reviewed, generated)
        self.assertEqual(report.word_count, 3)
        self.assertAlmostEqual(report.start.mae_ms, 200 / 3)
        self.assertEqual(report.start.bias_ms, 0)
        self.assertEqual(report.start.within_100_ms_percent, 100)
        self.assertEqual(report.end.mae_ms, 100)
        self.assertEqual(report.end.bias_ms, 100)
        self.assertEqual(report.end.maximum_ms, 200)
        self.assertAlmostEqual(report.end.within_100_ms_percent, 200 / 3)
        self.assertEqual(measure_timing_accuracy(generated, reviewed).end.bias_ms, -100)

    def test_nearest_rank_excludes_one_outlier_in_twenty(self):
        reviewed = [line(("A", i, i + .5)) for i in range(20)]
        measured = reviewed[:-1] + [line(("A", 19.4, 19.5))]
        report = measure_timing_accuracy(reviewed, measured)
        self.assertEqual(report.start.p95_ms, 0)
        self.assertEqual(report.start.maximum_ms, 400)
        self.assertEqual(report.start.within_100_ms_percent, 95)

    def test_reject_incomplete_or_different_lyrics_and_invalid_intervals(self):
        reference = [line(("Go", 1, 2))]
        for candidate in ([], [line()], reference * 2, [line(("go", 1, 2))],
                          [line(("Go", 1, 1))], [line(("Go", 1, float("nan")))],
                          [dict(reference[0], text="Go now")]):
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                measure_timing_accuracy(reference, candidate)
