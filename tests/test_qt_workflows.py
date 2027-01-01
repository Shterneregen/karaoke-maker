"""Exercise native desktop workflows without network access or ML runtimes."""
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
import wave
from unittest.mock import patch

from karaoke_app.infrastructure.transcript import project_data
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
        from karaoke_app.infrastructure import youtube_tools
        js = patch.object(youtube_tools, "javascript", return_value=youtube_tools.JavaScript(
            "node", self.root / "node.exe", "Node.js 22.0.0"))
        js.start()
        self.addCleanup(js.stop)
        config = patch("karaoke_app.core.config.CONFIG_PATH", self.root / "config.json")
        config.start()
        self.addCleanup(config.stop)
        save_config(AppConfig(output_dir=str(self.root)))
        self.window = Window()
        self.window.setAttribute(Qt.WA_DontShowOnScreen)
        self.window.show()
        self.lib = self.window.library
        self.addCleanup(self.close_window)
        self.project = self.root / "song"
        self.path = self.project / "transcript/karaoke.words.json"
        self.path.parent.mkdir(parents=True)
        write_json(self.path, {"lines": [], "reference_id": "abcdefghijk"})

    def close_window(self):
        from PySide6.QtCore import QEvent

        # These tests pump events without app.exec(). Release native media objects
        # on the GUI thread before the next test constructs another window.
        self.window.close()
        self.window.deleteLater()
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)

    def wait(self, busy):
        deadline = time.monotonic() + 5
        while busy():
            self.app.processEvents()
            if time.monotonic() > deadline:
                self.fail("Background job did not finish")
            time.sleep(.01)

    def test_drop_subtitles_on_cached_record_during_pause(self):
        from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl
        from PySide6.QtGui import QDragEnterEvent, QDropEvent
        from PySide6.QtWidgets import QDialog
        from karaoke_app.application.services import media_library as media
        from karaoke_app.infrastructure import youtube_tools

        folder = self.root / "downloads/youtube/abcdefghijk"
        folder.mkdir(parents=True)
        write_json(folder / "info.json", dict(video_id=folder.name, title="Example",
                                               origin="oembed", metadata_only=True))
        source = self.root / "local.txt"
        source.write_text("Test")
        page = self.lib.media_library
        with (patch.object(media.config, "APP_DIR", self.root),
              patch.object(youtube_tools, "pause", youtube_tools.RequestPause()),
              patch.object(youtube_tools, "monotonic", return_value=100) as clock,
              patch.object(media, "refresh_one") as remote):
            youtube_tools.pause.start("Bot verification required", 900)
            self.lib.nav[page].click()
            self.wait(lambda: page.job)
            page.tabs.setCurrentIndex(1)
            page.link.setText("https://youtu.be/abcdefghijk")
            page.analyze()
            self.wait(lambda: page.job)
            self.assertIn("15:00", page.pause_label.text())
            self.assertFalse(page.retry_button.isEnabled())
            self.assertTrue(page.import_button.isEnabled())
            self.assertEqual(page.record.folder, folder)
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(source))])
            args = (QPoint(80, 80), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
            enter = QDragEnterEvent(*args)
            self.app.sendEvent(page, enter)
            self.assertTrue(enter.isAccepted())
            with patch.object(QDialog, "exec", return_value=QDialog.Accepted):
                self.app.sendEvent(page, QDropEvent(*args))
            self.wait(lambda: page.job)
            self.assertEqual((folder / "captions.local.und.txt").read_text(), "Test\n")
            clock.return_value += 900
            page.update_pause()
            self.assertTrue(page.retry_button.isEnabled())
            remote.assert_not_called()

    def test_independent_network_forms(self):
        from karaoke_app.infrastructure import network
        page = self.lib.settings
        self.lib.navigate(page)
        page.go("Network")
        panel = page.network
        for index in (1, 2, 3):
            panel.service.setCurrentIndex(index)
            panel.enabled.setChecked(True)
            panel.port.setValue(8010 + index)
        panel.service.setCurrentIndex(1)
        self.assertEqual(panel.port.value(), 8011)
        self.assertTrue(page.save())
        self.assertFalse(network.current().enabled)
        page.defaults()
        self.assertTrue(page.save())
        self.assertFalse(network.current(network.MODELS).enabled)
        self.assertEqual(network.current(network.COMPONENTS).port, 8012)
        self.assertEqual(network.current(network.UPDATES).port, 8013)

    def test_network_settings_test_before_save_and_restore(self):
        from karaoke_app.infrastructure import network

        page = self.lib.settings
        self.lib.navigate(page)
        page.go("Network")
        panel = page.network
        panel.enabled.setChecked(True)
        panel.port.setValue(10080)
        with patch.object(network, "check_connection", return_value="OK") as check:
            panel.test.click()
            self.wait(lambda: panel.task)
            self.assertEqual(check.call_args.args[0].port, 10080)
            self.assertEqual(panel.result.text(), "OK")
        self.assertFalse(network.current().enabled)
        self.assertTrue(page.save())
        self.assertEqual(network.current().port, 10080)
        page.defaults()
        self.assertFalse(panel.enabled.isChecked())
        page.discard.click()
        self.assertTrue(panel.enabled.isChecked())
        panel.host.setText("invalid/host")
        self.assertFalse(page.save())
        self.assertEqual(network.current().host, "127.0.0.1")
        page.discard.click()

    def test_media_library(self):
        from karaoke_app.application.services import media_library as media
        from karaoke_app.infrastructure import youtube_tools

        folder = self.root / "downloads/youtube/abcdefghijk"
        folder.mkdir(parents=True)
        info = dict(video_id=folder.name, title="Example", channel="Artist", duration=60, heights=[720])
        for filename in ("video.json", "metadata.json", "info.json"):
            write_json(folder / filename, info)
        (folder / "audio.wav").touch()
        (folder / "video.mp4").touch()
        page = self.lib.media_library
        self.lib.nav[page].click()
        self.wait(lambda: page.job)
        self.assertEqual(page.table.rowCount(), 1)
        self.assertIn("Example", page.table.item(0, 0).text())
        page.search.setText("missing")
        self.assertFalse(page.actions.isEnabled())
        page.search.setText("artist")
        self.assertTrue(page.actions.isEnabled())
        page.tabs.setCurrentIndex(1)
        with patch.object(youtube_tools, "javascript", return_value=youtube_tools.JavaScript(
                "", None, "Node.js 20.11.1 requires 22.0.0")):
            page.check_javascript()
            page.js_task.result(timeout=5)
            page.show_javascript()
            self.assertTrue(page.js_warning.isVisible())
            self.assertIn("20.11.1", page.js_message.text())
        page.link.setText("https://youtu.be/abcdefghijk")
        with patch.object(media, "analyze", side_effect=ValueError("Private video")) as remote:
            page.analyze()
            self.wait(lambda: page.job)
            remote.assert_not_called()
            self.assertIn("Example", page.title.text())
            self.assertTrue(page.import_button.isEnabled())
            page.analyze(force=True)
            self.wait(lambda: page.job)
            self.assertIn("Example", page.title.text())
        self.assertTrue(page.analysis_error.isVisible())
        self.assertIn("Private video", page.analysis_error.text())
        self.assertTrue(page.download.isEnabled())
        info.update(subtitles=["ru"], automatic_captions=["en"])
        with patch.object(media.config, "APP_DIR", self.root), patch.object(media, "analyze", return_value=(info, b"")):
            page.analyze(force=True)
            self.wait(lambda: page.job)
        self.assertEqual(page.track.currentData(), ("manual", "ru"))
        with patch.object(media, "preview", side_effect=ValueError("Rate limited. Pause requests.")):
            page.preview_track()
            self.wait(lambda: page.job)
        self.assertTrue(page.recovery.isVisible())
        self.assertIn("Pause requests", page.analysis_error.text())
        page.track.setCurrentIndex(1)
        page.audio.setChecked(False)
        page.subtitles.setChecked(True)
        self.assertTrue(page.download.isEnabled())
        with patch.object(media, "preview", return_value=("Text", "Timed")) as fetch, patch.object(page, "show_text") as show:
            page.preview_button.click()
            self.wait(lambda: page.job)
            fetch.assert_called_once_with(info, ("automatic", "en"))
            show.assert_called_once_with(("Text", "Timed"))
        page.audio.setChecked(True)
        page.subtitles.setChecked(False)
        self.assertTrue(page.analysis_error.isHidden())
        self.assertTrue(page.download.isEnabled())
        page.video.setChecked(True)
        with patch.object(media, "download", return_value="Ready") as download:
            page.download.click()
            self.wait(lambda: page.job)
            self.assertEqual(download.call_args.args[2:4], (True, 720))
        self.assertEqual(page.tabs.currentIndex(), 0)
        page.link.clear()
        self.assertFalse(page.download.isEnabled())

    def test_tab_changes_save_discard_and_startup(self):
        from PySide6.QtWidgets import QMessageBox
        from karaoke_app.presentation.qt.window import Window

        lib = self.lib
        page = lib.settings
        lib.navigate(page)
        self.assertTrue(page.apply.isHidden())
        page.go("Processing")
        page.select_model("Whisper", "medium")
        page.go("General")
        page.startup.setCurrentText("Settings")
        page.destination.setCurrentText("Player")
        page.go("Advanced")
        page.enabled.setChecked(True)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            lib.navigate(lib.projects)
            self.assertIs(lib.stack.currentWidget(), page)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Save):
            lib.navigate(lib.projects)
        self.assertEqual(load_config().whisper_model, "medium")
        self.assertTrue(load_config().llm.enabled)
        self.assertEqual(lib.generate.destination.currentText(), "Player")
        lib.navigate(page)
        page.defaults()
        self.assertFalse(page.enabled.isChecked())
        page.discard.click()
        self.assertTrue(page.enabled.isChecked())
        self.window.close()
        reopened = Window()
        try:
            self.assertIs(reopened.library.stack.currentWidget(), reopened.library.settings)
            tabs = reopened.library.settings.tabs
            self.assertEqual(tabs.tabText(tabs.currentIndex()), "Advanced")
        finally:
            reopened.close()

    def test_storage_and_preferences(self):
        from PySide6.QtWidgets import QMessageBox
        from karaoke_app.infrastructure import desktop, storage
        from karaoke_app.presentation.qt.window import Window

        lib = self.lib
        lib.toggle_sidebar()
        lib.sort.setCurrentText("Name")
        lib.generate.destination.setCurrentText("Player")
        lib.generate.details.setChecked(True)
        self.make_recording()
        self.window.open_project(self.path)
        self.window.editor.zoom.setValue(39)
        self.window.editor.speed.setCurrentIndex(1)
        self.window.editor.adjust.setChecked(False)
        lib.navigate(lib.settings)
        lib.export.busy = True
        try:
            self.assertFalse(lib.settings.allowed())
            self.assertIn("Wait", lib.settings.status.text())
        finally:
            lib.export.busy = False
        storage.change_store(self.root)
        torch, _ = storage.model_roots()
        torch.mkdir(parents=True)
        weights = torch / "demo.th"
        weights.write_bytes(b"demo")
        lib.settings.go("Models")
        lib.settings.model_view.setCurrentIndex(1)
        dialog = lib.settings.cached
        self.wait(lambda: dialog.job)
        self.assertEqual(dialog.table.rowCount(), 1)
        dialog.table.selectRow(0)
        self.assertTrue(dialog.remove.isEnabled())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            dialog.remove.click()
        self.assertTrue(weights.exists())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            dialog.remove.click()
        self.wait(lambda: dialog.job)
        self.assertFalse(weights.exists())
        self.window.close()
        self.assertNotIn(str(self.path), desktop.preferences_path().read_text())
        reopened = Window()
        try:
            self.assertTrue(reopened.library.collapsed)
            self.assertEqual(reopened.library.sort.currentText(), "Name")
            self.assertTrue(reopened.library.generate.details.isChecked())
            self.assertEqual(reopened.library.generate.destination.currentText(), "Player")
            reopened.open_project(self.path)
            self.assertEqual(reopened.editor.zoom.value(), 39)
            self.assertEqual(reopened.editor.speed.currentIndex(), 1)
            self.assertFalse(reopened.editor.adjust.isChecked())
            self.assertTrue(storage.private_root())
        finally:
            reopened.close()
            reopened.deleteLater()

    def test_settings_diagnostics_snapshot_and_repeat(self):
        from threading import Event
        from karaoke_app.application.services import diagnostics

        page = self.lib.settings
        self.lib.navigate(page)
        initial = load_config().whisper_model
        release = Event()
        snapshots = []

        def probe(kind, options, stop):
            snapshots.append(options)
            release.wait(5)
            return None

        with patch.object(diagnostics, "check_tool", return_value="8.1"), \
                patch.object(diagnostics, "check_runtime", side_effect=probe):
            try:
                page.whisper.setCurrentText("medium")
                page.go("Components")
                self.assertFalse(page.run_checks.isEnabled())
                page.whisper.setCurrentText("tiny")
            finally:
                release.set()
            self.wait(lambda: page.diagnostic_job)
            self.assertEqual([opt.whisper for opt in snapshots], ["medium", "medium"])
            self.assertTrue(page.results.isHidden())
            self.assertIn("changed", page.summary.text())
            page.run_checks.click()
            self.wait(lambda: page.diagnostic_job)
            self.assertTrue(page.run_checks.isEnabled())
            self.assertTrue(page.results.isVisible())
            self.assertEqual(page.results.item(0, 0).text(), "FFmpeg")
            statuses = {page.results.item(i, 0).text(): page.results.item(i, 1).text()
                        for i in range(page.results.rowCount())}
            self.assertEqual(statuses["Generation"], "Error")
            self.assertEqual(statuses["JavaScript"], "OK")
            page.device.setCurrentText("cpu")
            self.assertTrue(page.results.isHidden())
            self.assertEqual(load_config().whisper_model, initial)
            page.discard.click()

    def test_project_actions_and_active_version(self):
        from PySide6.QtWidgets import QInputDialog, QMessageBox, QPushButton

        lib = self.lib
        self.make_recording()
        lib.refresh()
        lib.activate(self.path)

        def action(label, name):
            menu = lib.scroll.widget().findChild(QPushButton, "manage").menu()
            with patch.object(QInputDialog, "getText", return_value=(name, True)):
                next(a for a in menu.actions() if a.text().startswith(label)).trigger()
            self.wait(lambda: lib.copy_job)

        action("New version", "Take")
        version = self.root / "Take/transcript/karaoke.words.json"
        self.assertEqual(lib.active_path, version)
        self.assertEqual(len(lib.groups), 1)
        picker = lib.scroll.widget().findChild(QPushButton, "versions")
        next(a for a in picker.menu().actions() if a.text().startswith("song ")).trigger()
        self.assertEqual(lib.active_path, self.path)
        lib.generate.original.edit.setText(str(self.path))
        action("Rename", "Renamed")
        renamed = self.root / "Renamed/transcript/karaoke.words.json"
        self.assertEqual(lib.active_path, renamed)
        self.assertEqual(lib.player.path, renamed)
        self.assertEqual(lib.export.path, renamed)
        self.assertEqual(lib.generate.original.value(), str(renamed))
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            lib.manage(renamed, "Delete")
        self.assertTrue(renamed.is_file())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            lib.manage(renamed, "Delete")
            self.assertEqual(lib.active_path, version)
            lib.manage(version, "Delete")
        self.assertIsNone(lib.active_path)
        self.assertIsNone(lib.player.path)
        self.assertIsNone(lib.export.path)
        self.assertFalse(lib.player.status.text())
        self.assertFalse(lib.generate.original.value())
        lib.trash_button.click()
        self.assertEqual(len(lib.deleted), 2)
        with patch.object(QInputDialog, "getText", return_value=("Restored", True)):
            lib.manage(lib.deleted[0], "Restore")
        self.assertEqual(lib.active_path.parents[1].name, "Restored")
        self.assertFalse(lib.trash_button.isChecked())
        action("Duplicate", "Duplicate")
        self.assertEqual(len(lib.groups), 2)

    def test_native_navigation_and_settings(self):
        lib = self.lib
        with patch("karaoke_app.presentation.qt.window.subprocess.Popen") as launch:
            for page in [lib.generate, lib.player, lib.export, lib.settings]:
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

    def make_recording(self):
        audio = self.project / "stems/vocals.wav"
        audio.parent.mkdir()
        with wave.open(str(audio), "wb") as track:
            track.setparams((1, 2, 8000, 0, "NONE", "NONE"))
            track.writeframes(bytes(32000))
        line = {"start": 0, "end": 1, "text": "A&B",
                "words": [{"word": "A&B", "start": 0, "end": 1}]}
        write_json(self.path, project_data({"lines": [line], "alignment_method": "Forced Alignment"}))
        return audio

    def test_forced_syllables_scope_history_and_stale_results(self):
        from threading import Event
        from karaoke_app.application.services.timing_editor import TimingEditor

        self.make_recording()
        line = dict(text="Hello song", start=0, end=2, words=[
            dict(word="Hello", start=0, end=1), dict(word="song", start=1, end=2)])
        write_json(self.path, project_data({"lines": [line]}))
        self.window.open_project(self.path)
        editor = self.window.editor
        self.wait(lambda: editor.jobs or not editor.play.isEnabled())
        worker = "karaoke_app.presentation.qt.editor.align_syllables"
        parts = [dict(text="Hel", start=0, end=.73), dict(text="lo", start=.73, end=1)]
        result = ([(0, 0, parts)], 0)
        try:
            editor.select(0, 0)
            with patch(worker, return_value=result) as align:
                editor.align_parts.trigger()
                self.assertFalse(editor.align_song.isEnabled())
                self.wait(lambda: editor.alignment is not None)
            self.assertEqual(len(align.call_args.args[2]), 1)
            self.assertTrue(editor.show_parts.isChecked())
            self.assertEqual(editor.model.lines[0]["words"][0]["syllables"], parts)
            self.assertEqual(len(editor.model.history), 1)
            editor.autosave()
            self.assertEqual(editor.draft.restore(TimingEditor([line], 2)).lines, editor.model.lines)
            editor.undo.click()
            self.assertEqual(len(editor.model.lines[0]["words"][0]["syllables"]), 1)
            editor.redo.click()
            self.assertEqual(editor.model.lines[0]["words"][0]["syllables"], parts)
            editor.undo.click()
            ready = Event()

            def delayed(*args):
                ready.wait(2)
                return result

            with patch(worker, side_effect=delayed) as align:
                editor.align_song.trigger()
                editor.select(0, 1)
                ready.set()
                self.wait(lambda: editor.alignment is not None)
            self.assertEqual(len(align.call_args.args[2]), 2)
            self.assertIn("discarded", editor.status.text())
            self.assertFalse(editor.model.history)
        finally:
            editor.model.history.clear()

    def test_syllable_track_drag_autosave_and_reopen(self):
        from PySide6.QtCore import Qt, QPoint
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QInputDialog
        from karaoke_app.application.services.timing_editor import TimingEditor
        from karaoke_app.core.helpers import read_json

        self.make_recording()
        line = dict(text="Hello!", start=0, end=2, words=[dict(word="Hello!", start=0, end=2)])
        write_json(self.path, project_data({"lines": [line]}))
        self.window.open_project(self.path)
        editor = self.window.editor
        self.window.activateWindow()
        self.wait(lambda: editor.jobs or not editor.play.isEnabled())
        try:
            editor.split_selection.trigger()
            timeline = editor.timeline
            self.assertTrue(timeline.syllable_height)
            timeline.zoom(2)
            self.app.processEvents()
            pos = QPoint(round(timeline.x(1)), timeline.height()-20)
            target = QPoint(round(timeline.x(.75)), pos.y())
            QTest.mousePress(timeline, Qt.LeftButton, pos=pos)
            QTest.mouseMove(timeline, target)
            self.assertIsNotNone(timeline.syllable_drag)
            self.assertEqual(len(editor.model.history), 1)
            editor.escape_pressed()
            QTest.mouseRelease(timeline, Qt.LeftButton, pos=target)
            self.assertEqual(len(editor.model.history), 1)
            QTest.mousePress(timeline, Qt.LeftButton, pos=pos)
            QTest.mouseMove(timeline, target)
            QTest.mouseRelease(timeline, Qt.LeftButton, pos=target)
            self.assertEqual(len(editor.model.history), 2)
            self.assertEqual(editor.word, 0)
            parts = editor.model.lines[0]["words"][0]["syllables"]
            self.assertAlmostEqual(parts[0]["end"], .75, delta=.01)
            self.assertEqual(parts[1]["start"], parts[0]["end"])
            editor.undo.click()
            self.assertEqual(editor.model.lines[0]["words"][0]["syllables"][1]["start"], 1)
            editor.redo.click()
            with patch.object(QInputDialog, "getText", return_value=("He|llo!", True)):
                editor.edit_divisions.trigger()
            editor.join_parts.trigger()
            self.assertEqual(len(editor.model.lines[0]["words"][0]["syllables"]), 1)
            editor.undo.click()
            self.wait(editor.draft_timer.isActive)
            self.assertEqual(editor.draft.restore(TimingEditor([line], 2)).lines, editor.model.lines)
            self.assertTrue(editor.save())
            saved = editor.path
            self.assertIn("Hello!", saved.with_name("karaoke.lrc").read_text())
            self.assertEqual(read_json(self.path)["lines"][0]["words"][0]["syllables"][0]["text"], "Hello!")
            self.window.close_editor()
            self.window.open_project(saved)
            self.wait(lambda: self.window.editor.jobs or not self.window.editor.play.isEnabled())
            self.assertTrue(self.window.editor.show_parts.isChecked())
            reopened = self.window.editor.model.lines[0]["words"][0]["syllables"]
            self.assertEqual(reopened[0]["text"], "He")
            self.assertEqual(reopened[0]["end"], parts[0]["end"])
        finally:
            if self.window.editor:
                self.window.editor.model.history.clear()

    def test_compare_versions_and_unsaved_changes_without_switching_projects(self):
        from karaoke_app.core.helpers import read_json
        from karaoke_app.presentation.qt.compare_versions import CompareVersionsDialog

        self.make_recording()
        other = self.lib.store.copy(self.path, "Earlier", version=True)
        self.lib.store.copy(self.path, "Unrelated")
        data = read_json(other)
        data["lines"][0]["words"][0]["start"] = .125
        data["lines"][0]["words"][0]["syllables"][0]["start"] = .125
        write_json(other, data)
        self.lib.refresh()
        self.window.open_project(self.path)
        editor = self.window.editor
        self.wait(lambda: editor.jobs or not editor.play.isEnabled())
        try:
            editor.model.edit_text(0, None, "line", "Different")
            editor.edited()
            dialog = CompareVersionsDialog(editor, editor.versions(editor.path))
            self.addCleanup(dialog.reject)
            self.assertEqual(dialog.left.count(), 3)
            self.wait(lambda: dialog.timer.isActive())
            self.assertEqual(dialog.lines.item(0, 0).text(), "Text")
            dialog.reviewed.click()
            self.assertIn("Lyrics differ", dialog.accuracy.text())
            dialog.left.setCurrentIndex(2)
            dialog.right.setCurrentIndex(1)
            self.wait(lambda: dialog.timer.isActive())
            self.assertEqual(dialog.lines.item(0, 0).text(), "Timing")
            self.assertEqual(dialog.words.item(0, 3).text(), "-125 / 0")
            self.assertFalse(dialog.reviewed.isChecked())
            dialog.reviewed.click()
            self.assertIn("Bias -125.0 ms", dialog.accuracy.text())
            self.assertIn("End   ·   Mean absolute error 0.0 ms", dialog.accuracy.text())
            dialog.left.setCurrentIndex(1)
            self.assertTrue(dialog.accuracy.isHidden())
            self.assertFalse(dialog.reviewed.isEnabled())
            self.assertEqual(dialog.lines.rowCount(), 0)
            self.assertEqual(dialog.words.rowCount(), 0)
            dialog.reject()
            self.assertEqual(editor.path, self.path)
            self.assertEqual(self.lib.active_path, self.path)
            self.assertEqual(editor.model.lines[0]["text"], "Different")
            self.assertEqual(read_json(self.path)["lines"][0]["text"], "A&B")
            self.assertEqual(read_json(other), data)
        finally:
            editor.undo.click()

    def test_lyric_suggestions_require_explicit_confirmation(self):
        from karaoke_app.presentation.qt.lyric_review import LyricReviewDialog

        self.make_recording()
        write_json(self.path, project_data({"lines": [dict(text="Go go", start=0, end=1, words=[
            dict(word="Go", start=0, end=.5), dict(word="go", start=.5, end=1)])]}))
        self.window.open_project(self.path)
        editor = self.window.editor
        self.wait(lambda: editor.jobs or not editor.play.isEnabled())
        before = self.path.read_bytes()
        dialog = LyricReviewDialog(editor)
        self.assertEqual(dialog.results.count(), 1)
        self.assertFalse(dialog.apply_button.isEnabled())
        dialog.results.setCurrentRow(0)
        dialog.reject()
        self.assertFalse(editor.model.history)
        worker = "karaoke_app.presentation.qt.lyric_review.recognize_vocals"
        with patch(worker, return_value=[(.1, "Go"), (.4, "and"), (.7, "go")]) as recognize:
            dialog = LyricReviewDialog(editor)
            dialog.scan.click()
            self.wait(lambda: dialog.job is not None)
            self.assertIn("Go and go", dialog.results.item(0).text())
            dialog.results.setCurrentRow(0)
            self.assertFalse(editor.model.history)
            dialog.apply_button.click()
            self.assertEqual(editor.model.lines[0]["text"], "Go and go")
            editor.model.undo()
            self.assertEqual(editor.model.lines[0]["text"], "Go go")
            dialog = LyricReviewDialog(editor)
            dialog.scan.click()
            editor.revision += 1
            self.wait(lambda: dialog.job is not None)
            self.assertIn("changed", dialog.status.text())
            recognize.assert_called_once()
            dialog.reject()
        self.assertEqual(self.path.read_bytes(), before)

    def test_find_replace_preview_selection_and_save(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from karaoke_app.core.helpers import read_json
        from karaoke_app.presentation.qt.find_replace import FindReplaceDialog

        self.make_recording()
        data = read_json(self.path)
        data["lines"].append(dict(text="A&B", start=1, end=2,
                                  words=[dict(word="A&B", start=1, end=2)]))
        data.pop("schema_version")
        write_json(self.path, project_data(data))
        self.window.open_project(self.path)
        editor = self.window.editor
        self.window.activateWindow()
        self.wait(lambda: editor.jobs or not editor.play.isEnabled())
        try:
            def review(dialog):
                dialog.query.setText("a&b")
                self.assertEqual(dialog.results.count(), 2)
                self.assertFalse(dialog.apply_button.isEnabled())
                dialog.results.item(0).setCheckState(Qt.Unchecked)
                dialog.replacement.setText("New words")
                self.assertEqual(dialog.checked, [1])
                self.assertIn("New words", dialog.results.item(1).text())
                self.assertEqual(editor.model.lines[1]["text"], "A&B")
                dialog.apply_button.click()
                return dialog.result()

            with patch.object(FindReplaceDialog, "exec", review):
                QTest.keyClick(editor, Qt.Key_H, Qt.ControlModifier)
            self.assertEqual(editor.index, 1)
            self.assertEqual(editor.model.lines[0]["text"], "A&B")
            self.assertEqual(editor.model.lines[1]["text"], "New words")
            editor.undo.click()
            self.assertEqual(editor.model.lines[1]["text"], "A&B")
            editor.redo.click()
            self.assertTrue(editor.save())
            saved = editor.path
            self.assertEqual(read_json(self.path), project_data(data))
            self.assertIn("New words", saved.with_name("karaoke.lrc").read_text())
            self.assertEqual(read_json(saved)["lines"][1]["words"][1]["start"], 1.5)
            self.window.close_editor()
            self.window.open_project(saved)
            self.wait(lambda: self.window.editor.jobs or not self.window.editor.play.isEnabled())
            self.assertEqual(self.window.editor.model.lines[1]["text"], "New words")
        finally:
            if self.window.editor:
                self.window.editor.model.history.clear()

    def test_marker_menu_navigation_and_reopen(self):
        from PySide6.QtCore import Qt, QPoint
        from PySide6.QtTest import QTest
        from karaoke_app.core.helpers import read_json

        self.make_recording()
        self.window.open_project(self.path)
        editor = self.window.editor
        self.window.activateWindow()
        self.wait(lambda: editor.jobs or not editor.play.isEnabled())
        try:
            self.assertFalse(editor.next_marker.isEnabled())
            actions = editor.marker_menu.menu().actions()
            for at, action in [(1.52, 2), (.12, 0), (.8, 1)]:
                editor.seek(at)
                actions[action].trigger()
            self.assertEqual(editor.marker_times, [.12, .8, 1.52])
            self.assertTrue(editor.draft_timer.isActive())
            self.assertEqual(editor.marker_list.currentIndex(), 1)
            QTest.keyClick(editor, Qt.Key_Right, Qt.AltModifier)
            self.assertEqual(editor.scrub.value(), 1520)
            self.assertFalse(editor.next_marker.isEnabled())
            QTest.keyClick(editor, Qt.Key_Left, Qt.AltModifier)
            self.assertEqual(editor.scrub.value(), 800)
            editor.marker_list.activated.emit(0)
            self.assertEqual(editor.scrub.value(), 120)
            timeline = editor.timeline
            timeline.zoom(2)
            QTest.mouseClick(timeline, Qt.LeftButton, pos=QPoint(round(timeline.x(1.52))+4, 33))
            self.assertEqual(editor.scrub.value(), 1520)
            editor.remove_marker.trigger()
            self.assertEqual(editor.marker_times, [.12, .8])
            editor.undo.click()
            self.assertEqual(editor.marker_times, [.12, .8, 1.52])
            self.assertEqual(editor.scrub.value(), 1520)
            self.assertTrue(editor.save())
            saved = editor.path
            self.assertNotIn("markers", read_json(self.path))
            self.assertEqual(read_json(saved)["alignment_method"], "Forced Alignment")
            self.assertNotIn("Chorus", saved.with_name("karaoke.lrc").read_text())
            self.window.close_editor()
            self.window.open_project(saved)
            self.wait(lambda: self.window.editor.jobs or not self.window.editor.play.isEnabled())
            self.assertEqual(self.window.editor.marker_times, [.12, .8, 1.52])
        finally:
            if self.window.editor:
                self.window.editor.model.history.clear()

    def test_copy_and_paste_timed_chorus_at_pending_seek(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from karaoke_app.infrastructure.media.player import load_recording

        self.make_recording()
        lines = [dict(text=t, start=a, end=b, words=[dict(word=t, start=a, end=b)])
                 for t, a, b in [("Hello", .1, .3), ("again!", .45, .8)]]
        write_json(self.path, project_data({"lines": lines}))
        lines = project_data({"lines": lines})["lines"]
        self.window.open_project(self.path)
        editor = self.window.editor
        self.window.activateWindow()
        self.wait(lambda: editor.jobs or not editor.play.isEnabled())
        try:
            editor.select(1, 0)
            editor.extend(0, 0)
            self.assertTrue(editor.text_tools.isEnabled())
            self.assertFalse(editor.text_actions["delete"].isEnabled())
            QTest.keyClick(editor, Qt.Key_C, Qt.ControlModifier)
            self.assertTrue(editor.paste_action.isEnabled())
            editor.seek(1.125)
            QTest.keyClick(editor, Qt.Key_V, Qt.ControlModifier)
            self.assertEqual(editor.timeline.interval, ((2, 0), (3, 0)))
            self.assertEqual(editor.caption.ends, [.3, .8, 1.325, 1.825])
            self.assertEqual(editor.scrub.value(), 1125)
            self.assertTrue(editor.draft_timer.isActive())
            editor.paste_action.trigger()
            self.assertIn("gap", editor.status.text())
            self.assertEqual(len(editor.model.history), 1)
            editor.undo.click()
            self.assertEqual(editor.model.lines, lines)
            editor.redo.click()
            self.assertEqual(editor.timeline.interval, ((2, 0), (3, 0)))
            self.assertTrue(editor.save())
            self.assertEqual(load_recording(editor.path)[0], editor.model.lines)
            self.assertEqual(load_recording(self.path)[0], lines)
            lrc = editor.path.with_name("karaoke.lrc").read_text(encoding="utf-8")
            self.assertEqual(lrc.count("Hello"), 2)
            self.assertEqual(lrc.count("again!"), 2)
        finally:
            editor.model.history.clear()

    def test_beat_guides_toggle_without_editing_and_ignore_stale_results(self):
        self.make_recording()
        self.window.open_project(self.path)
        editor = self.window.editor
        self.wait(lambda: editor.jobs or not editor.play.isEnabled())
        before = self.path.read_bytes()
        times = [.1, .6, 1.1, 1.6]
        with patch("karaoke_app.presentation.qt.editor.analyze_beats", return_value=(120, times)) as analyze:
            editor.beats.click()
            editor.revision += 1
            self.wait(lambda: editor.jobs)
            self.assertFalse(editor.beats.isChecked())
            self.assertFalse(editor.timeline.beats)
            editor.beats.click()
            self.wait(lambda: editor.jobs)
            self.assertIn("120 BPM", editor.beats.text())
            self.assertEqual(editor.timeline.beats, times)
            image = editor.timeline.grab().toImage()
            editor.beats.click()
            self.assertFalse(editor.timeline.beats)
            self.assertNotEqual(image, editor.timeline.grab().toImage())
            editor.beats.click()
            self.assertEqual(analyze.call_count, 2)
        self.assertFalse(editor.model.history)
        self.assertEqual(self.path.read_bytes(), before)

    def test_batch_alignment_preview_failure_and_stale_results(self):
        from PySide6.QtCore import Qt
        from karaoke_app.presentation.qt.batch_alignment import BatchAlignmentDialog

        self.make_recording()
        words = [dict(word=t, start=a, end=b) for t, a, b in
                 [("One", .1, .14), ("two", .5, .9), ("three", 1, 1.04)]]
        write_json(self.path, project_data({"lines": [dict(text="One two three", start=.1, end=1.04, words=words)]}))
        self.window.open_project(self.path)
        editor = self.window.editor
        self.wait(lambda: editor.jobs or not editor.play.isEnabled())
        editor.timeline.tracks["Vocals"] = [20]*200
        editor.check_quality()
        self.assertTrue(editor.retry_flagged.isEnabled())
        worker = "karaoke_app.application.services.batch_alignment.align_fragment"
        with patch(worker, side_effect=[ValueError("No matching vocals"), [(1.1, 1.3, .8)]]):
            dialog = BatchAlignmentDialog(editor)
            dialog.run.click()
            self.wait(lambda: dialog.job is not None)
            self.assertIn("No matching vocals", dialog.errors[0])
            dialog.listing.setCurrentRow(1)
            self.assertIn("Passed checks", dialog.details.toPlainText())
            self.assertIn("80.0%", dialog.details.toPlainText())
            self.assertFalse(dialog.apply_button.isEnabled())
            self.assertFalse(editor.model.history)
            dialog.all_button.click()
            self.assertEqual(dialog.checked(), [1])
            dialog.apply_button.click()
            self.assertEqual(editor.model.lines[0]["words"][2]["end"], 1.3)
            self.assertEqual(editor.model.lines[0]["words"][0]["end"], .14)
            editor.model.undo()
        with patch(worker, return_value=[(.1, .4)]) as align:
            dialog = BatchAlignmentDialog(editor)
            dialog.listing.item(1).setCheckState(Qt.Unchecked)
            dialog.run.click()
            editor.revision += 1
            self.wait(lambda: dialog.job is not None)
            self.assertIn("changed", dialog.status.text())
            self.assertFalse(dialog.apply_button.isEnabled())
            self.assertFalse(editor.model.history)
            self.assertLessEqual(align.call_count, 1)
            dialog.reject()
        with patch(worker, return_value=[(.1, .4)]) as align:
            dialog = BatchAlignmentDialog(editor)
            dialog.run.click()
            dialog.reject()
            self.assertFalse(dialog.pending)
            self.assertFalse(dialog.timer.isActive())
            self.assertLessEqual(align.call_count, 1)
            self.assertFalse(editor.model.history)

    def test_editor_reviews_range_and_discards_stale_alignment(self):
        from threading import Event
        from PySide6.QtCore import Qt, QPoint
        from PySide6.QtTest import QTest

        self.make_recording()
        line = {"start": .1, "end": 1.5, "text": "First second third", "words": [
            {"word": "First", "start": .1, "end": .15, "whisper_probability": .98},
            {"word": "second", "start": .2, "end": .7},
            {"word": "third", "start": .8, "end": 1.5}]}
        write_json(self.path, project_data({"lines": [line]}))
        line = project_data({"lines": [line]})["lines"][0]
        self.window.open_project(self.path)
        editor = self.window.editor
        self.wait(lambda: editor.jobs or not editor.play.isEnabled())
        self.assertIn((0, 0), editor.timeline.issues)
        editor.next_issue.click()
        self.assertEqual(editor.word, 0)
        self.assertIn("65 ms", editor.reason.text())
        self.assertIn("Whisper 98.0%", editor.confidence.text())
        timeline = editor.timeline
        point = QPoint(round(timeline.x(.4)), timeline.height()-20)
        QTest.mouseClick(timeline, Qt.LeftButton, Qt.ShiftModifier, point)
        self.assertEqual(timeline.interval, ((0, 0), (0, 1)))
        self.assertFalse(editor.apply_button.isEnabled())
        worker = "karaoke_app.presentation.qt.editor.align_fragment"
        self.assertIn("Whisper 98.0% (1/2)", editor.confidence.text())
        with patch(worker, return_value=[(.1, .3, .7), (.35, .76, .9)]) as align:
            editor.realign.click()
            self.wait(lambda: editor.alignment is not None)
            self.assertEqual(align.call_args.args[2], ["First", "second"])
        self.assertEqual(editor.model.lines[0]["words"][1]["end"], .76)
        self.assertIn("CTC 80.0% (2/2)", editor.confidence.text())
        self.assertEqual(editor.model.lines[0]["words"][2], line["words"][2])
        editor.undo.click()
        self.assertEqual(editor.model.lines, [line])
        ready = Event()

        def delayed(*args):
            ready.wait(2)
            return [(.1, .18)]

        with patch(worker, side_effect=delayed):
            editor.realign.click()
            editor.select(0, 2)
            self.assertIn("Unavailable", editor.confidence.text())
            ready.set()
            self.wait(lambda: editor.alignment is not None)
        self.assertIn("discarded", editor.status.text())
        self.assertEqual(editor.model.lines, [line])

    def test_project_follows_editor_save_and_cancelled_navigation(self):
        from PySide6.QtWidgets import QMessageBox

        self.make_recording()
        lib = self.lib
        with patch("karaoke_app.presentation.qt.window.QFileDialog.getExistingDirectory",
                   return_value=str(self.project)):
            lib.browse(True)
        editor = self.window.editor
        self.wait(lambda: editor.jobs or not editor.play.isEnabled())
        self.assertEqual(lib.active_path, self.path)
        self.assertTrue(lib.player.media.source().isEmpty())
        editor.change(.1, .9)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            lib.nav[lib.player].click()
        self.assertIs(lib.stack.currentWidget(), lib.editor_page)
        self.assertTrue(lib.nav[lib.editor_page].isChecked())
        self.assertTrue(editor.save())
        self.assertNotEqual(editor.path, self.path)
        self.assertEqual(lib.active_path, editor.path)
        self.assertEqual(lib.player.path, editor.path)
        self.assertEqual(lib.export.path, editor.path)
        editor.seek(.5)
        lib.nav[lib.export].click()
        self.assertEqual(lib.player.pending_position, 500)
        lib.nav[lib.player].click()
        self.wait(lambda: lib.player.pending_position is not None)
        self.assertEqual(lib.player.media.position(), 500)
        lib.nav[lib.editor_page].click()
        self.wait(lambda: self.window.editor.jobs or not self.window.editor.play.isEnabled())
        self.assertEqual(self.window.editor.scrub.value(), 500)

    def test_virtual_extended_desktop(self):
        import subprocess
        import sys

        # The platform plugin must be selected before creating QApplication.
        result = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("check_displays.py")), "--virtual"],
            capture_output=True, timeout=40,
        )
        self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode(errors="replace"))

    def test_fullscreen_display_selection_and_disconnect(self):
        from PySide6.QtCore import Qt, QRect
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication
        from unittest.mock import Mock

        vocals = self.make_recording()
        vocals.with_name("instrumental.wav").write_bytes(vocals.read_bytes())
        page = self.lib.player
        screen = page.audience
        screen.setAttribute(Qt.WA_DontShowOnScreen)
        self.lib.activate(self.path)
        self.lib.navigate(page)
        self.lib.export.preset("Ice")
        page.fullscreen.click()
        self.assertTrue(screen.isFullScreen())
        self.assertEqual(screen.stage.options.appearance.highlight, "#64EEFF")
        page.resume_at(500)
        self.assertEqual(screen.stage.time, .5)
        QTest.keyClick(screen, Qt.Key_Escape)
        self.assertFalse(screen.isVisible())
        self.assertEqual(page.media.position(), 500)
        extra = Mock()
        extra.name.return_value = "Projector"
        extra.geometry.return_value = QRect(-1920, 0, 1920, 1080)
        extra.size.return_value = extra.geometry().size()
        with (patch.object(QApplication, "screens", return_value=[self.app.primaryScreen(), extra]),
              patch.object(screen, "setScreen") as set_screen,
              patch.object(screen, "setGeometry") as set_geometry):
            page.refresh_displays()
            page.displays.setCurrentIndex(1)
            page.fullscreen.click()
            set_screen.assert_called_once_with(extra)
            set_geometry.assert_called_once_with(extra.geometry())
        page.screen_removed(extra)
        self.assertFalse(screen.isVisible())
        self.assertFalse(screen.timer.isActive())
        self.assertIsNone(screen.target)
        self.assertIn("disconnected", page.status.text())
        self.assertEqual(page.media.position(), 500)
        # The device can disappear between selecting a screen and opening it.
        page.displays.addItem("Detached", extra)
        page.displays.setCurrentIndex(page.displays.count() - 1)
        page.fullscreen.click()
        self.assertFalse(page.escape.isEnabled())
        self.assertIn("unavailable", page.status.text())
        self.assertEqual(page.displays.count(), len(self.app.screens()))
        self.assertEqual(page.fullscreen.text(), "Full screen  F11")

    def test_stem_mixer_transport_uses_one_device_and_drains(self):
        vocals = self.make_recording()
        vocals.with_name("instrumental.wav").write_bytes(vocals.read_bytes())
        page = self.lib.player
        self.lib.activate(self.path)
        self.lib.navigate(page)
        mix = page.mixer
        self.assertTrue(mix.vocals.isEnabled())
        self.assertEqual(mix.vocals.gain(), 0)
        mix.vocals.level.setValue(60)
        mix.backing.level.setValue(35)
        mix.backing.mute.click()
        self.assertEqual((mix.backing.gain(), mix.vocals.gain()), (0, .6))
        mix.backing.mute.click()
        self.assertEqual(mix.backing.gain(), .35)
        with patch("karaoke_app.presentation.qt.mixer.QAudioSink") as sink:
            audio = sink.return_value
            audio.start.return_value.write.side_effect = len
            audio.processedUSecs.return_value = 0
            audio.bytesFree.return_value = 3200
            page.toggle()
            page.resume_at(1900)
            page.media.feed()
            self.assertEqual(sink.call_count, 1)
            audio.processedUSecs.return_value = 200000
            page.media.feed()
            self.assertFalse(page.media.isPlaying())
            self.assertEqual(page.media.position(), 2000)
            self.assertIsNone(page.media.mix)
            page.stop.click()
            self.assertEqual(page.media.position(), 0)

    def test_player_selection_lyrics_and_retiming(self):
        from PySide6.QtCore import QUrl

        audio = self.make_recording()
        page = self.lib.player
        self.lib.refresh()
        self.lib.nav[page].click()
        try:
            page.projects.activated.emit(0)
            self.wait(lambda: not page.media.duration())
            self.assertEqual(page.path, self.path)
            self.assertFalse(page.mixer.vocals.isEnabled())
            page.position(500)
            self.assertEqual(page.caption.lines[0]["text"], "A&B")
            self.assertEqual(page.caption.time, .5)
            self.assertTrue(page.caption.options.appearance.alternating)
            self.assertEqual(page.caption.options.appearance.mode, "Progressive")
            half = page.caption.grab().toImage()
            page.position(850)
            self.assertNotEqual(half, page.caption.grab().toImage())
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
        page.original.edit.setText(str(self.path))
        self.assertTrue(page.external.isChecked())
        self.assertFalse(page.model.isEnabled())
        page.create.click()
        self.assertIn("instrumental", page.status.text())
        page.instrumental.edit.setText(str(self.root / "music.wav"))
        (self.root / "music.wav").touch()
        with patch("karaoke_app.application.services.generation_service.generate_alternative",
                   side_effect=ValueError("Invalid backing")):
            page.create.click()
            self.wait(lambda: self.lib.jobs.active)
        self.assertIn("Invalid backing", page.status.text())
        self.assertTrue(page.create.isEnabled())

    def test_open_generated_project_in_player(self):
        page = self.lib.generate
        self.lib.navigate(page)
        self.make_recording()
        page.original.edit.setText("https://youtu.be/abcdefghijk")
        page.destination.setCurrentText("Player")
        self.assertFalse(page.play.isEnabled())
        with patch("karaoke_app.application.services.generation_service.generate_pair", return_value=self.project):
            page.create.click()
            page.destination.setCurrentText("Editor")
            self.wait(lambda: self.lib.jobs.active)
        self.assertIs(self.lib.stack.currentWidget(), self.lib.player)
        self.assertEqual(self.lib.player.path, self.path)
        self.assertIsNone(self.window.editor)
        self.wait(lambda: self.lib.player.media.duration() == 0)
        self.lib.navigate(page)
        page.play.click()
        self.assertIs(self.lib.stack.currentWidget(), self.lib.player)
        self.wait(lambda: self.lib.player.media.duration() == 0)

    def test_precise_timing_actions_on_qt_editor(self):
        self.make_recording()
        self.window.open_project(self.path)
        editor = self.window.editor
        self.wait(lambda: editor.jobs or not editor.play.isEnabled())
        actions = {a.text(): a for a in editor.timing_menu.menu().actions()}
        actions["+250 ms"].trigger()
        self.assertEqual(editor.model.lines[0]["start"], .25)
        editor.select(0, 0)
        actions["-50 ms"].trigger()
        self.assertEqual(editor.model.lines[0]["words"][0]["start"], .2)
        with patch("PySide6.QtWidgets.QInputDialog.getText", return_value=("00:00.150 00:01.100", True)):
            editor.enter_times()
        self.assertEqual((editor.start.value(), editor.end.value()), (.15, 1.1))
        for _ in range(3):
            editor.undo.click()
        self.assertFalse(editor.model.history)
        self.assertEqual(editor.model.lines[0]["start"], 0)

    def test_local_generation_and_editor_export(self):
        page = self.lib.generate
        self.lib.navigate(page)
        song = self.root / "track.wav"
        song.touch()
        page.original.edit.setText(str(song))
        page.model.setCurrentText("mdx_extra")
        self.make_recording()
        with patch("karaoke_app.application.services.generation_service.generate_pair",
                   return_value=self.project) as generate:
            page.create.click()
            self.wait(lambda: self.lib.jobs.active)
            self.assertEqual(generate.call_args.args[1].demucs_model, "mdx_extra")
            self.assertIsNone(generate.call_args.args[0].lyrics)
            self.wait(lambda: self.window.editor.jobs or not self.window.editor.play.isEnabled())
            self.assertEqual(self.window.editor.path, self.path)
            self.window.editor.export()
            self.assertIs(self.lib.stack.currentWidget(), self.lib.export)
            self.assertEqual(self.lib.export.path, self.path)

    def test_cancel_generation_and_retiming(self):
        from threading import Event
        from karaoke_app.infrastructure.media.generation_job import checkpoint

        for retiming in (False, True):
            started, release = Event(), Event()

            def run(*args):
                started.set()
                release.wait(4)
                checkpoint()
                return self.project

            page = self.lib.player if retiming else self.lib.generate
            self.lib.navigate(page)
            target = "recalculate" if retiming else "generate_pair"
            with patch("karaoke_app.application.services.generation_service." + target, side_effect=run):
                if retiming:
                    self.make_recording()
                    self.lib.open_player(self.path)
                    page.retime.click()
                else:
                    page.original.edit.setText("https://youtu.be/abcdefghijk")
                    page.create.click()
                try:
                    self.wait(lambda: not started.is_set())
                    self.assertTrue(page.cancel.isEnabled())
                    page.cancel.click()
                    self.assertFalse(page.cancel.isEnabled())
                    self.assertIn("Cancelling", page.status.text())
                finally:
                    release.set()
                self.wait(lambda: self.lib.jobs.active)
                self.assertIn("cancelled", page.status.text())
                self.assertEqual(self.lib.active_path, self.path if retiming else None)
                if retiming:
                    self.assertTrue(page.retime.isEnabled())
                    self.assertTrue(page.cancel.isHidden())
                else:
                    self.assertTrue(page.create.isEnabled())
                    self.assertFalse(page.open.isEnabled())
                    self.assertEqual(page.bar.value(), 0)

    def test_new_project_link_and_pasted_lyrics(self):
        page = self.lib.generate
        self.lib.navigate(page)
        page.original.edit.setText("https://example.com/song")
        page.create.click()
        self.assertIsNone(self.lib.jobs.active)
        self.assertIn("YouTube", page.status.text())
        page.original.edit.setText("https://youtu.be/abcdefghijk")
        page.lyric_mode.setCurrentText("Paste lyrics")
        page.pasted.setPlainText("One\nTwo")
        page.auto.setChecked(False)
        self.make_recording()
        with patch("karaoke_app.application.services.generation_service.generate_pair",
                   return_value=self.project) as worker:
            page.create.click()
            self.wait(lambda: self.lib.jobs.active)
        pair = worker.call_args.args[0]
        self.assertEqual(pair.pasted_lyrics, "One\nTwo")
        self.assertEqual(self.lib.active_path, self.path)
        self.assertEqual(self.lib.player.path, self.lib.export.path)
        self.assertIs(self.lib.stack.currentWidget(), page)

    def test_pair_progress_and_result(self):
        page = self.lib.generate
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
        self.assertEqual(worker.call_args.args[0].instrumental, "https://www.youtube.com/watch?v=abcdefghijk")
        self.assertEqual(page.bar.value(), 100)
        self.assertIn(self.path, self.lib.paths)
        self.assertTrue(page.open.isEnabled())
        self.assertIn("Preparing tracks", page.log.toPlainText())

    def test_single_recording_ignores_hidden_instrumental(self):
        page = self.lib.generate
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
        page.lyric_mode.setCurrentText("Text file")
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

    def test_design_live_controls_template_and_export(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QInputDialog, QMessageBox
        from karaoke_app.core.design import TemplateStore

        lib = self.lib
        page, export = lib.design, lib.export
        lib.navigate(page)
        self.app.processEvents()
        self.assertIsNone(page.path)
        with patch("karaoke_app.presentation.qt.design.monotonic", side_effect=[1., 1.18, 1.18]):
            page.toggle()
            initial = page.seek.value()
            page.animate()
            self.assertEqual(page.seek.value(), initial + 180)
            page.toggle()
        page.jump(3500)
        before = page.canvas.grab().toImage()
        export.preset("Ice")
        export.size_box.setValue(95)
        export.dark.setValue(60)
        export.stroke.setValue(7)
        export.shadow.setValue(9)
        export.mode.setCurrentText("Word")
        export.source.setCurrentText("Solid color")
        self.wait(lambda: page.reload.isActive())
        center = page.canvas.rect().center()
        QTest.mousePress(page.canvas, Qt.LeftButton, pos=center)
        QTest.mouseMove(page.canvas, center - QPoint(35, 40))
        QTest.mouseRelease(page.canvas, Qt.LeftButton, pos=center - QPoint(35, 40))
        style = page.canvas.options.appearance
        self.assertEqual(style.position, "Custom")
        self.assertLess(style.horizontal, 960)
        self.assertLess(style.vertical, 855)
        self.assertNotEqual(before, page.canvas.grab().toImage())
        with patch.object(QInputDialog, "getText", return_value=("Night", True)):
            page.save_template()
        self.assertEqual(TemplateStore().load("Night").appearance, style)
        export.lyrics_layout.setCurrentText("Current + Next")
        page.update_button.click()
        self.assertEqual(TemplateStore().load("Night").appearance.layout, "Current + Next")
        export.lyrics_layout.setCurrentText("Alternating")
        export.preset("Gold")
        export.size_box.setValue(44)
        export.source.setCurrentText("Image")
        page.templates.activated.emit(0)
        lib.navigate(export)
        self.assertTrue(export.lyrics.isVisible())
        self.assertTrue(export.media_controls.isVisible())
        self.assertEqual(export.options().appearance, TemplateStore().load("Night").appearance)
        self.assertEqual(export.options().source, "Solid color")
        self.assertEqual(export.options().darken, 60)
        export.design_button.click()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            page.delete_button.click()
        self.assertEqual(TemplateStore().read(), {})

    def test_design_active_project_and_release(self):
        self.make_recording()
        self.lib.activate(self.path)
        page = self.lib.design
        self.lib.navigate(page)
        self.wait(lambda: page.audio_pending)
        self.assertEqual(page.path, self.path)
        self.assertEqual(page.canvas.lines[0]["text"], "A&B")
        page.jump(600)
        self.assertEqual(page.canvas.time, .6)
        self.lib.navigate(self.lib.projects)
        self.assertTrue(page.player.source().isEmpty())
        self.assertTrue(page.video.source().isEmpty())
        self.assertFalse(page.tick.isActive())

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
