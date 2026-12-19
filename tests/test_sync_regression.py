"""Replay deterministic alignment cases without downloading models or using a project library."""
from array import array
import math
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import wave

from karaoke_app.application.services.timing_quality import timing_issues
from karaoke_app.core.config import AppConfig
from karaoke_app.core.helpers import read_json, write_json
from karaoke_app.infrastructure.media import fragment, instrumental, pipeline
from karaoke_app.infrastructure.transcript import project_data


CASES = Path(__file__).parent / "fixtures" / "sync"
RATE = 16000


def synthesize(path, duration, tones):
    """Create mono PCM and a matching 10 ms peak envelope for sync checks."""
    pcm = array("h", [0]) * round(duration * RATE)
    for start, end, amplitude, pitch in tones:
        first, stop = round(start * RATE), round(end * RATE)
        if not 0 <= first < stop <= len(pcm):
            raise ValueError("Tone outside the fixture track.")
        for i in range(first, stop):
            pcm[i] = round(amplitude * math.sin(2 * math.pi * pitch * (i-first) / RATE))
    with wave.open(str(path), "wb") as track:
        track.setparams((1, 2, RATE, 0, "NONE", "NONE"))
        track.writeframes(pcm.tobytes())
    step = RATE // 100
    return [max(map(abs, pcm[i:i+step])) // 256 for i in range(0, len(pcm), step)]


class SyncRegressionTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.vocals = self.root / "vocals.wav"
        self.cfg = AppConfig(language="en", device="cpu", alignment="Automatic")

    def replay(self, case):
        lyrics = "\n".join(case["lyrics"])
        whisper = {"language": "en", "segments": []}
        for group in case.get("whisper", []):
            words = [dict(word=t, start=a, end=b) for t, a, b in group]
            whisper["segments"].append(dict(start=group[0][1], end=group[-1][2], words=words))
        logs = []
        with (patch.object(pipeline, "_ctc_times", return_value=case.get("ctc", [])) as ctc,
              patch.object(pipeline, "_whisper", return_value=whisper) as recognize,
              patch.object(pipeline, "_cleanup_large_transcript") as cleanup):
            if "whisper" in case:
                ctc.side_effect = pipeline.PipelineError("Incomplete word timings.")
            result = pipeline.time_lyrics(self.vocals, lyrics, "en", self.root / "asr.json",
                                          self.cfg, Path("python"), "cpu", "int8", logs.append)
        self.assertEqual(ctc.call_args.args[0], lyrics.split())
        cleanup.assert_not_called()
        if "whisper" in case:
            recognize.assert_called_once()
            self.assertTrue(any("Falling back" in message for message in logs))
            self.assertEqual(result["alignment_method"], "Whisper")
        else:
            recognize.assert_not_called()
            self.assertEqual(result["alignment_method"], "Forced Alignment")
        return project_data({"lines": result["segments"]})["lines"]

    def check_lines(self, lines, lyrics, expected, duration, tolerance=.001):
        self.assertEqual([line["text"] for line in lines], lyrics)
        self.assertEqual(sum(len(line["words"]) for line in lines), len(expected))
        previous = 0
        bounds = iter(expected)
        for line in lines:
            words = line["words"]
            self.assertEqual([w["word"] for w in words], line["text"].split())
            self.assertEqual(line["start"], words[0]["start"])
            self.assertEqual(line["end"], words[-1]["end"])
            for word in words:
                self.assertTrue(previous <= word["start"] < word["end"] <= duration, word)
                previous = word["end"]
                for key, target in zip(("start", "end"), next(bounds), strict=True):
                    if target is not None:
                        self.assertAlmostEqual(word[key], target, delta=tolerance, msg=str(word))
        project_data({"schema_version": 2, "lines": lines})

    def test_alignment_cases(self):
        files = sorted(CASES.glob("*.json"))
        required = {"quiet_attack", "quiet_below_threshold", "repeated_chorus",
                    "repeated_missing", "held_note", "alternate_arrangement"}
        self.assertFalse(required.difference(p.stem for p in files))
        for path in files:
            with self.subTest(case=path.stem):
                case = read_json(path)
                envelope = synthesize(self.vocals, case["duration"], [(*t, 200) for t in case["tones"]])
                lines = self.replay(case)
                self.check_lines(lines, case["lyrics"], case["expected"], case["duration"])
                self.assertEqual(timing_issues(lines, case["duration"], envelope),
                                 {(i, j): reason for i, j, reason in case["flags"]})
                if "arrangement" in case:
                    track = case["arrangement"]
                    instrumental.remap(lines, track["points"], track["duration"])
                    self.check_lines(lines, case["lyrics"], track["expected"], track["duration"])

    def test_held_note_follows_character_onset(self):
        case = read_json(CASES / "held_note.json")
        words = self.replay(case)[0]["words"]
        path = self.root / "transcript/karaoke.words.json"
        path.parent.mkdir()
        write_json(path, {"language": "en"})
        with (patch.object(fragment, "_run"), patch.object(fragment, "detect_best_runtime"),
              patch.object(fragment, "_ctc_times", return_value=case["letters"])):
            changes, skipped = fragment.align_syllables(
                path, self.vocals, [(0, j, w) for j, w in enumerate(words)], self.cfg)
        self.assertEqual(skipped, 0)
        self.assertEqual(changes, [(0, 0, [dict(text=t, start=a, end=b) for t, a, b in case["syllables"]])])

    @unittest.skipUnless(os.environ.get("KARAOKE_TEST_DTW") == "1", "Set KARAOKE_TEST_DTW=1 for CPU alignment")
    def test_detect_beats_with_leading_silence(self):
        clicks = [1 + i * .5 for i in range(24)]
        synthesize(self.vocals, 14, [(t, t+.04, 13000, 700) for t in clicks])
        python = CASES.parents[2] / "runtimes/cpu/Scripts/python.exe"
        runner = Path(instrumental.__file__).with_name("align_runner.py")
        output = self.root / "beats.json"
        subprocess.run([python, runner, "--beats", self.vocals, output], check=True, timeout=120)
        result = read_json(output)
        self.assertAlmostEqual(result["bpm"], 120, delta=2)
        self.assertGreaterEqual(len(result["beats"]), 20)
        for beat in result["beats"]:
            self.assertLess(min(abs(t-beat) for t in clicks), .05)

    @unittest.skipUnless(os.environ.get("KARAOKE_TEST_DTW") == "1", "Set KARAOKE_TEST_DTW=1 for CPU alignment")
    def test_real_dtw_with_changed_intro_and_tempo(self):
        for shift in (0, 3):
            with self.subTest(shift=shift):
                self.check_arrangement(shift)

    def check_arrangement(self, shift):
        case = read_json(CASES / "alternate_arrangement.json")
        track = case["arrangement"]
        paths = []
        for name, duration in (("source", case["duration"]), ("target", track["duration"])):
            edges = track[name]
            ratio = 2 ** (shift/12) if name == "target" else 1
            tones = [(a, b, 8000, pitch*ratio) for a, b, pitch in
                     zip(edges[:-1], edges[1:], track["pitches"], strict=True)]
            paths.append(self.root / (name + ".wav"))
            synthesize(paths[-1], duration, tones)
        python = CASES.parents[2] / "runtimes/cpu/Scripts/python.exe"
        runner = Path(instrumental.__file__).with_name("align_runner.py")
        subprocess.run([python, runner, *paths, self.root], check=True, timeout=120)
        self.assertEqual(read_json(self.root / "alignment_report.json")["pitch_shift_semitones"], shift)
        lines = self.replay(case)
        instrumental.remap(lines, read_json(self.root / "time_mapping.json"), track["duration"])
        # Chroma features are sampled roughly every 93 ms. Allow two analysis hops.
        self.check_lines(lines, case["lyrics"], track["expected"], track["duration"], tolerance=.186)
