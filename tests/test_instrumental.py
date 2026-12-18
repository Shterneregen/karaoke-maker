import unittest
from pathlib import Path
from queue import Queue
from unittest.mock import patch

from karaoke_app.application.services import generation_service
from karaoke_app.core.config import AppConfig
from karaoke_app.infrastructure.media.instrumental import PipelineError, remap, youtube_url


class InstrumentalTests(unittest.TestCase):
    def test_only_single_youtube_video_is_passed_to_downloader(self):
        expected = "https://www.youtube.com/watch?v=YXiaFBt_pXs"
        for value in (expected + "&list=example", "https://youtu.be/YXiaFBt_pXs?t=3"):
            self.assertEqual(youtube_url(value), expected)
        for value in ("https://youtube.com.example.org/watch?v=YXiaFBt_pXs", "https://youtube.com/playlist"):
            with self.assertRaises(PipelineError):
                youtube_url(value)

    def test_interpolate_words_and_extrapolate_outro(self):
        lines = [{"text": "Test", "start": 2, "end": 11,
                  "words": [{"word": "Test", "start": 6, "end": 8}]}]
        markers = [{"kind": "Chorus", "time": 8}]
        remap(lines, [[2, 5], [6, 9], [10, 15]], 17, markers)
        self.assertEqual(markers, [{"kind": "Chorus", "time": 12}])
        self.assertEqual((lines[0]["start"], lines[0]["end"]), (5, 16))
        self.assertEqual(lines[0]["words"], [{"word": "Test", "start": 9, "end": 12}])

    def test_invalid_selection_does_not_start_generation(self):
        service = generation_service.GenerationService(AppConfig(), Queue())
        service.set_audio("karaoke.words.json")
        self.assertFalse(service.start_generation("htdemucs").started)
        self.assertFalse(service.start_generation("htdemucs", " ").started)

    @patch.object(generation_service, "generate_alternative", return_value=Path("result"))
    def test_reference_project_and_song_use_external_mode(self, generate):
        for source in ("karaoke.words.json", "song.mp3"):
            service = generation_service.GenerationService(AppConfig(), Queue())
            service.set_audio(source)
            self.assertTrue(service.start_generation("htdemucs", " guitar.wav ").started)
            service.job_thread.join(2)
            self.assertEqual(generate.call_args.args[:2], (source, "guitar.wav"))
            self.assertEqual(service.last_project_dir, Path("result"))
