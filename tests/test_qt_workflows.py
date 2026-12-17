"""Exercise native desktop workflows without network access or ML runtimes."""
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
import wave
from unittest.mock import patch

from karaoke_app.core.config import AppConfig, load_config, save_config
from karaoke_app.core.helpers import write_json


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Requires the app environment")
class WorkflowTests(unittest.TestCase):
    def setUp(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from karaoke_app.presentation.qt.window import Window

        self.app = QApplication.instance() or QApplication([])
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        config = patch("karaoke_app.core.config.CONFIG_PATH", self.root / "config.json")
        config.start()
        self.addCleanup(config.stop)
        save_config(AppConfig(output_dir=str(self.root)))
        self.window = Window()
        self.window.setAttribute(Qt.WA_DontShowOnScreen)
        self.window.show()
        self.lib = self.window.library
        self.addCleanup(self.window.close)
        self.project = self.root / "song"
        self.path = self.project / "transcript/karaoke.words.json"
        self.path.parent.mkdir(parents=True)
        write_json(self.path, {"lines": [], "reference_id": "abcdefghijk"})

    def wait(self, busy):
        deadline = time.monotonic() + 5
        while busy():
            self.app.processEvents()
            if time.monotonic() > deadline:
                self.fail("Background job did not finish")
            time.sleep(.01)

    def test_native_navigation_and_settings(self):
        lib = self.lib
        with patch("karaoke_app.presentation.qt.window.subprocess.Popen") as launch:
            for page in [lib.generate, lib.youtube, lib.player, lib.export, lib.settings]:
                lib.nav[page].click()
                self.assertIs(lib.stack.currentWidget(), page)
            launch.assert_not_called()
        page = lib.settings
        page.output.edit.setText(str(self.root / "new"))
        page.demucs.setCurrentText("mdx_extra")
        page.alignment.setCurrentText("Forced Alignment")
        page.enabled.setChecked(True)
        page.save()
        self.assertEqual(lib.output, self.root / "new")
        self.assertEqual(lib.generate.model.currentText(), "mdx_extra")
        self.assertEqual(lib.jobs.service.cfg.alignment, "Forced Alignment")
        self.assertTrue(load_config().llm.enabled)
        self.assertEqual(Path(lib.export.output), lib.output)

    def test_player_selection_lyrics_and_retiming(self):
        from PySide6.QtCore import QUrl

        audio = self.project / "stems/vocals.wav"
        audio.parent.mkdir()
        with wave.open(str(audio), "wb") as track:
            track.setparams((1, 2, 8000, 0, "NONE", "NONE"))
            track.writeframes(bytes(32000))
        line = {"start": 0, "end": 1, "text": "A&B",
                "words": [{"word": "A&B", "start": 0, "end": 1}]}
        write_json(self.path, {"lines": [line], "alignment_method": "Forced Alignment"})
        page = self.lib.player
        self.lib.refresh()
        self.lib.nav[page].click()
        try:
            page.projects.activated.emit(0)
            self.assertEqual(page.path, self.path)
            page.position(500)
            self.assertIn('color="#ffdb30">A&amp;B', page.caption.text())
            with patch("karaoke_app.application.services.generation_service.recalculate",
                       return_value=self.project) as recalculate:
                page.retime.click()
                self.wait(lambda: self.lib.jobs.active)
                self.assertEqual(recalculate.call_args.args[-1], audio)
            self.assertIn("Forced Alignment", page.status.text())
            self.assertTrue(page.retime.isEnabled())
        finally:
            page.media.setSource(QUrl())

    def test_generate_project_reference_and_worker_error(self):
        page = self.lib.generate
        page.audio.edit.setText(str(self.path))
        self.assertTrue(page.external.isChecked())
        self.assertFalse(page.model.isEnabled())
        page.create.click()
        self.assertIn("instrumental", page.status.text())
        page.backing.edit.setText("music.wav")
        with patch("karaoke_app.application.services.generation_service.generate_alternative",
                   side_effect=ValueError("Invalid backing")):
            page.create.click()
            self.wait(lambda: self.lib.jobs.active)
        self.assertIn("Invalid backing", page.status.text())
        self.assertTrue(page.create.isEnabled())

    def test_local_generation_and_editor_export(self):
        page = self.lib.generate
        self.lib.navigate(page)
        page.audio.edit.setText("track.wav")
        page.model.setCurrentText("mdx_extra")
        with patch("karaoke_app.application.services.generation_service.generate_karaoke",
                   return_value=self.project) as generate, \
                patch("karaoke_app.presentation.qt.window.Editor") as editor:
            from PySide6.QtWidgets import QWidget
            editor.return_value = QWidget()
            page.create.click()
            self.wait(lambda: self.lib.jobs.active)
            self.assertEqual(generate.call_args.kwargs["model_name"], "mdx_extra")
            self.assertEqual(editor.call_args.args[0], self.path)
            editor.return_value.leave = lambda: True
            editor.call_args.args[2](self.path)
            self.assertIs(self.lib.stack.currentWidget(), self.lib.export)
            self.assertEqual(self.lib.export.path, self.path)

    def test_pair_progress_and_result(self):
        page = self.lib.youtube
        self.lib.navigate(page)
        source = self.root / "ref.wav"
        source.touch()
        source.with_suffix(".txt").write_text("lyrics", encoding="utf-8")
        page.original.edit.setText(str(source))
        self.assertEqual(page.lyrics.value(), str(source.with_suffix(".txt")))
        page.external.click()
        self.assertTrue(page.instrumental.isVisible())
        self.assertTrue(page.sync.isVisible())
        page.create.click()
        self.assertIn("instrumental", page.status.text())
        self.assertIsNone(self.lib.jobs.active)
        page.instrumental.edit.setText("https://youtu.be/abcdefghijk")
        page.auto.setChecked(False)

        def generate(pair, config, log, progress):
            log("Preparing tracks")
            progress(75, "Synchronizing")
            return self.project

        with patch("karaoke_app.application.services.generation_service.generate_pair",
                   side_effect=generate) as worker:
            page.create.click()
            self.wait(lambda: self.lib.jobs.active)
        self.assertEqual(worker.call_args.args[0].instrumental, page.instrumental.value())
        self.assertEqual(page.bar.value(), 100)
        self.assertIn(self.path, self.lib.paths)
        self.assertTrue(page.open.isEnabled())
        self.assertIn("Preparing tracks", page.log.toPlainText())

    def test_single_recording_ignores_hidden_instrumental(self):
        page = self.lib.youtube
        self.lib.navigate(page)
        self.assertTrue(page.remove_vocals.isChecked())
        self.assertFalse(page.instrumental.isVisible())
        page.external.click()
        page.instrumental.edit.setText("old.wav")
        page.remove_vocals.click()
        self.assertFalse(page.sync.isVisible())
        lyrics = self.root / "song.txt"
        lyrics.write_text("Test")
        page.original.edit.setText("https://youtu.be/abcdefghijk")
        page.lyrics.edit.setText(str(lyrics))
        page.auto.setChecked(False)
        with patch("karaoke_app.application.services.generation_service.generate_pair",
                   return_value=self.project) as worker:
            page.create.click()
            self.wait(lambda: self.lib.jobs.active)
        pair = worker.call_args.args[0]
        self.assertIsNone(pair.instrumental)
        self.assertFalse(pair.synchronize)
        page.external.click()
        self.assertEqual(page.instrumental.value(), "old.wav")

    def test_export_mapping_preset_and_cancel(self):
        page = self.lib.export
        (self.project / "alignment").mkdir()
        (self.project / "alignment/time_mapping.json").touch()
        page.load_project(self.path)
        self.assertTrue(page.options().synchronize)
        self.assertTrue(page.options().location.endswith("abcdefghijk"))
        page.source.setCurrentText("Gradient")
        self.assertFalse(page.options().synchronize)
        page.preset("Ice")
        self.assertEqual(page.options().appearance.highlight, "#64EEFF")

        def render(path, options, action, progress, cancelled):
            progress(20, "Rendering")
            if cancelled():
                raise InterruptedError("Export cancelled.")
            return self.project / "test.mp4"

        with patch("karaoke_app.presentation.qt.export.export_video", side_effect=render):
            page.start("MP4")
            self.wait(lambda: page.busy)
            self.assertEqual(page.bar.value(), 100)
            self.assertTrue(page.folder.isEnabled())

        with patch("karaoke_app.presentation.qt.export.export_video",
                   side_effect=InterruptedError("Export cancelled.")):
            page.start("MP4")
            page.stop.click()
            self.wait(lambda: page.busy)
        self.assertTrue(page.cancel.is_set())
        self.assertIn("cancelled", page.status.text())
        self.assertTrue(page.controls.isEnabled())
