import json
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from karaoke_app.infrastructure.transcript import project_data
from karaoke_app.core.subtitles import Appearance, alternating_cues, make_ass, timestamp
from karaoke_app.infrastructure.media import video


def lyrics():
    return [{"text": "Hello world", "start": 4, "end": 6, "words": [
        {"word": "Hello", "start": 4, "end": 4.5},
        {"word": "world", "start": 5, "end": 6},
    ]}, {"text": "Next line", "start": 6.1, "end": 7, "words": []}]


class SubtitleTests(unittest.TestCase):
    def test_templates_saved_before_layout_selection(self):
        from karaoke_app.core.design import TemplateStore

        with tempfile.TemporaryDirectory() as folder:
            store = TemplateStore()
            store.path = Path(folder) / "templates.json"
            store.path.write_text(json.dumps({
                mode: dict(appearance=dict(mode=mode), background="#101620", darken=35)
                for mode in ("Classic", "Progressive")
            }))
            classic = store.load("Classic").appearance
            self.assertTrue(classic.alternating)
            self.assertEqual(classic.mode, "Progressive")
            self.assertEqual(store.load("Progressive").appearance.layout, "Current + Next")

    def test_alternating_rows_keep_size_and_fade_only_between_phrases(self):
        lines = lyrics() + [dict(text="Third", start=7, end=8)]
        style = Appearance()
        self.assertTrue(style.alternating)
        first, second, third = alternating_cues(lines)
        self.assertEqual([first.slot, second.slot, third.slot], [0, 1, 0])
        self.assertEqual(first.opacity(606), .5)
        self.assertEqual(third.opacity(606), 0)
        self.assertEqual(third.opacity(618), .5)
        self.assertEqual([second.opacity(t) for t in (550, 600, 610, 650)], [1]*4)
        ass = make_ass(lines, 9, style)
        self.assertIn(r"\fad(0,120)}Hello world", ass)
        self.assertIn(r"\fad(120,0)}Third", ass)
        second_events = [s for s in ass.splitlines() if "Next line" in s]
        self.assertEqual(len(second_events), 3)
        self.assertTrue(all(r"\pos(960,949)\fs72" in s for s in second_events))
        self.assertIn("0:00:04.00,0:00:06.10,Read", second_events[0])

    def test_short_turnaround_and_instrumental_break(self):
        lines = [dict(text=str(i), start=a, end=b) for i, (a, b) in
                 enumerate([(0, 1), (1, 1.1), (1.1, 2), (12, 14)])]
        first, second, third, fourth = alternating_cues(lines)
        self.assertEqual((first.fade_out, third.show, third.fade_in), (5, 105, 5))
        self.assertEqual(third.opacity(110), 1)
        self.assertEqual(fourth.show, 900)
        self.assertEqual(second.opacity(800), 0)
        for style in (Appearance(next_line=False), Appearance(layout="Current + Next")):
            self.assertFalse(style.alternating)
            self.assertNotIn(r"\fad(0,120)", make_ass(lines, 15, style))

    def test_idle_row_is_replaced_during_short_rest(self):
        lines = [dict(text=str(i), start=a, end=b) for i, (a, b) in
                 enumerate([(1, 3.52), (4, 6.5), (6.5, 9.66)])]
        first, second, third = alternating_cues(lines)
        self.assertEqual(third.show, first.end + first.fade_out)
        self.assertEqual((second.opacity(380), third.opacity(380)), (1, 1))
        lines[1].update(start=15, end=17)
        lines[2].update(start=17, end=20)
        self.assertEqual(alternating_cues(lines)[2].show, 1500)

    def test_progressive_and_gap(self):
        ass = make_ass(lyrics(), 8, Appearance())
        self.assertIn(r"{\kf50}Hello", ass)
        self.assertIn(r"{\k50}", ass)
        self.assertIn(r"{\kf100}world", ass)
        self.assertIn(r"\move(", ass)
        self.assertIn("0:00:01.00,0:00:02.00", ass)
        self.assertEqual(timestamp(360001), "1:00:00.01")

    def test_word_highlighting_and_no_overlays(self):
        style = Appearance(mode="Word", next_line=False, progress=False, countdown=False)
        ass = make_ass(lyrics(), 8, style)
        self.assertNotIn(r"\move(", ass)
        self.assertNotIn(r"\kf", ass)
        self.assertIn("0:00:05.00,0:00:06.00", ass)
        self.assertIn("0:00:04.50,0:00:05.00", ass)
        self.assertNotIn("0:00:01.00,0:00:02.00", ass)

    def test_lyrics_cannot_create_ass_commands(self):
        lines = lyrics()
        lines[0]["text"] = "{\\pos(1,2)}\nDialogue: fake"
        ass = make_ass(lines, 8, Appearance(mode="Line"))
        self.assertNotIn(r"\pos(1,2)", ass)
        self.assertNotIn("\nDialogue: fake", ass)

    def test_map_order_and_offset(self):
        self.assertIn("5.5000000", video._warp([[0, 5.5], [2, 7.5]]))
        with self.assertRaises(ValueError):
            video._warp([[1, 2], [0, 4]])


class VideoTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.project = self.root / "transcript/karaoke.words.json"
        self.project.parent.mkdir()
        self.project.write_text(json.dumps(project_data({"lines": lyrics(), "audio": {"instrumental": "music.wav"},
                                            "reference_id": "tjgtwPTUs5s"})))
        with wave.open(str(self.root / "music.wav"), "wb") as track:
            track.setparams((1, 2, 16000, 0, "NONE", ""))
            track.writeframes(bytes(8 * 32000))

    def test_project_links_and_video_cache(self):
        url = video.project_links(self.project)["Original YouTube"]
        self.assertEqual(url, "https://www.youtube.com/watch?v=tjgtwPTUs5s")
        clip = self.root / "downloads/youtube/tjgtwPTUs5s/video.mp4"
        clip.parent.mkdir(parents=True)
        clip.write_bytes(b"fixture")
        video.write_json(clip.with_suffix(".json"), {"video_id": "tjgtwPTUs5s", "sha256": video._checksum(clip)})
        with patch.object(video, "get_app_dir", return_value=self.root):
            self.assertEqual(video.cached_video(url, lambda _: None), clip)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_render_mp4_and_keep_existing_files(self):
        style = Appearance(position="Custom", horizontal=750, vertical=385, stroke=5, shadow=8)
        opts = video.VideoOptions(height=480, encoder="CPU", source="Solid color", appearance=style)
        script = video.export_video(self.project, opts, "ASS", lambda *_: None)
        self.assertIn(r"\pos(750,385)", script.read_text(encoding="utf-8-sig"))
        self.assertIn(",1,5,8,5,50,50,0,1", script.read_text(encoding="utf-8-sig"))
        result = video.export_video(self.project, opts, "MP4", lambda *_: None)
        self.assertNotEqual(script, result.with_suffix(".ass"))
        self.assertEqual(script.read_bytes(), result.with_suffix(".ass").read_bytes())
        streams = json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-show_entries", "stream=codec_name,duration", "-of", "json", str(result)
        ]))["streams"]
        self.assertEqual([s["codec_name"] for s in streams], ["h264", "aac"])
        for stream in streams:
            self.assertAlmostEqual(float(stream["duration"]), 8, delta=.1)

    @patch.object(video, "_probe", return_value=8)
    @patch.object(video.shutil, "which", return_value="ffmpeg")
    def test_cancel_does_not_publish(self, *_):
        with self.assertRaises(InterruptedError):
            video.export_video(self.project, video.VideoOptions(), "MP4", lambda *_: None, lambda: True)
        self.assertEqual(list((self.root / "export").iterdir()), [])
