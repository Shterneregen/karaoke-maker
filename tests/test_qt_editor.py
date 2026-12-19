import importlib.util
from pathlib import Path
import tempfile
import time
import unittest
import wave
from unittest.mock import patch

from karaoke_app.infrastructure.transcript import project_data
from karaoke_app.core.helpers import read_json, write_json


def close_editor(editor):
    from PySide6.QtCore import QCoreApplication, QEvent

    editor.model.history.clear()
    editor.leave()
    editor.close()
    editor.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Requires the app environment")
class EditorTests(unittest.TestCase):
    def test_drag_range_offset_and_reopen(self):
        from PySide6.QtCore import Qt, QPoint
        from PySide6.QtMultimedia import QMediaPlayer
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication
        from karaoke_app.infrastructure.media.player import load_recording
        from karaoke_app.presentation.qt.editor import Editor

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder, patch.object(QMediaPlayer, "setSource"), \
                patch("karaoke_app.presentation.qt.editor.envelope", return_value=[]):
            root = Path(folder)
            path = root / "song/transcript/karaoke.words.json"
            path.parent.mkdir(parents=True)
            audio = root / "song/stems/instrumental.wav"
            audio.parent.mkdir()
            with wave.open(str(audio), "wb") as track:
                track.setparams((1, 2, 8000, 0, "NONE", "NONE"))
                track.writeframes(bytes(80000))
            lines = [dict(text="A B", start=1, end=2, words=[
                dict(word="A", start=1, end=1.2), dict(word="B", start=1.5, end=2)]),
                dict(text="C D", start=3, end=4, words=[
                    dict(word="C", start=3, end=3.5), dict(word="D", start=3.8, end=4)])]
            write_json(path, project_data({"lines": lines}))
            lines = project_data({"lines": lines})["lines"]
            editor = Editor(path, root, None, None)
            try:
                editor.setAttribute(Qt.WA_DontShowOnScreen)
                editor.show()
                app.processEvents()
                timeline = editor.timeline
                timeline.zoom(5)
                y = timeline.height()-20
                a, b = [QPoint(round(timeline.x(t)), y) for t in (1.75, 3.25)]
                QTest.mouseClick(timeline, Qt.LeftButton, pos=b)
                QTest.mouseClick(timeline, Qt.LeftButton, Qt.ShiftModifier, pos=a)
                interval = ((0, 1), (1, 0))
                self.assertEqual(timeline.interval, interval)
                self.assertTrue(editor.offset.isVisible())
                moved = a + QPoint(round(timeline.scale*.6), 0)
                QTest.mousePress(timeline, Qt.LeftButton, pos=a)
                QTest.mouseMove(timeline, moved)
                self.assertEqual(editor.model.lines, lines)
                self.assertEqual(timeline.preview_lines[1]["start"], 3.3)
                QTest.mouseRelease(timeline, Qt.LeftButton, pos=moved)
                self.assertEqual(editor.model.lines[0]["end"], 2.3)
                self.assertEqual(editor.caption.ends, [2.3, 4])
                self.assertEqual(editor.caption.cues[1].start, 330)
                self.assertTrue(editor.caption.options.appearance.alternating)
                self.assertEqual(editor.caption.cues[1].slot, 1)
                editor.show_position(2900)
                before = editor.caption.grab().toImage()
                editor.show_position(3500)
                self.assertNotEqual(before, editor.caption.grab().toImage())
                self.assertEqual(len(editor.model.history), 1)
                editor.undo.click()
                self.assertEqual(editor.model.lines, lines)
                self.assertEqual(editor.caption.ends, [2, 4])
                editor.redo.click()
                self.assertEqual(timeline.interval, interval)
                editor.offset.setValue(1)
                editor.shift_button.click()
                self.assertEqual(len(editor.model.history), 1)
                editor.offset.setValue(-127)
                editor.shift_button.click()
                self.assertEqual((editor.start.value(), editor.end.value()), (1.673, 3.673))
                self.assertEqual(editor.scrub.value(), 1673)
                self.assertTrue(editor.draft_timer.isActive())
                self.assertTrue(editor.save())
                self.assertEqual(load_recording(editor.path)[0], editor.model.lines)
                self.assertEqual(read_json(path)["lines"], lines)
                self.assertIn("[00:03.17] C D", editor.path.with_name("karaoke.lrc").read_text())
            finally:
                close_editor(editor)

    def test_edit_lyrics_recover_and_export(self):
        from PySide6.QtMultimedia import QMediaPlayer
        from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox
        from karaoke_app.presentation.qt.editor import Editor

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "song/transcript/karaoke.words.json"
            path.parent.mkdir(parents=True)
            audio = root / "song/stems/instrumental.wav"
            audio.parent.mkdir()
            with wave.open(str(audio), "wb") as track:
                track.setparams((1, 2, 8000, 0, "NONE", "NONE"))
                track.writeframes(bytes(80000))
            line = dict(text="One", start=1, end=4, words=[dict(word="One", start=1, end=4)])
            write_json(path, project_data({"lines": [line]}))
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes), \
                    patch.object(QMediaPlayer, "setSource"), \
                    patch("karaoke_app.presentation.qt.editor.envelope", return_value=[]):
                for recover in (False, True):
                    editor = Editor(path, root, None, None)
                    try:
                        if not recover:
                            with patch.object(QInputDialog, "getText", side_effect=[
                                    ("One two", True), ("three", True), ("Three!", True)]):
                                editor.edit_button.click()
                                editor.select(0, 1)
                                editor.text_actions["after"].trigger()
                                editor.edit_button.click()
                            editor.text_actions["split"].trigger()
                            self.assertEqual(editor.index, 1)
                            editor.undo.click()
                            self.assertEqual(editor.lyrics.count(), 1)
                            editor.redo.click()
                            self.assertTrue(editor.draft_timer.isActive())
                            editor.autosave()
                        self.assertEqual(editor.lyrics.count(), 2)
                        self.assertEqual([x["text"] for x in editor.model.lines], ["One two", "Three!"])
                        if recover:
                            editor.text_actions["merge"].trigger()
                            self.assertEqual(editor.model.lines[0]["text"], "One two Three!")
                            editor.undo.click()
                            self.assertTrue(editor.save())
                            self.assertEqual(read_json(editor.path)["lines"], editor.model.lines)
                            lrc = editor.path.with_name("karaoke.lrc").read_text(encoding="utf-8")
                            self.assertIn("Three!", lrc)
                            self.assertEqual(read_json(path), project_data({"lines": [line]}))
                    finally:
                        close_editor(editor)
                        app.processEvents()

    def test_vocal_boundaries_follow_alignment(self):
        from karaoke_app.presentation.qt.timeline import aligned_vocals, vocal_edge

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            write_json(root / "time_mapping.json", [[0, .5], [2, 2.5]])
            with patch("karaoke_app.presentation.qt.timeline.envelope",
                       return_value=[0]*50 + [40]*50 + [0]*100):
                samples = aligned_vocals(root / "vocals.wav", 3, root)
            self.assertEqual(vocal_edge(samples, .93, 0), 1)
            self.assertEqual(vocal_edge(samples, 1.55, 1), 1.5)
            self.assertEqual(vocal_edge(samples, 1.55, 0), 1.55)
            self.assertEqual(vocal_edge(samples, .83, 0), .83)
            self.assertEqual(vocal_edge([0]*100 + [50] + [0]*100, .98, 0), .98)

    def test_tap_shortcut_and_autosave_recovery(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication, QMessageBox
        from karaoke_app.presentation.qt.editor import Editor

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            audio = root / "song/stems/instrumental.wav"
            audio.parent.mkdir(parents=True)
            with wave.open(str(audio), "wb") as track:
                track.setparams((1, 2, 8000, 0, "NONE", "NONE"))
                track.writeframes(bytes(80000))
            path = root / "song/transcript/karaoke.words.json"
            path.parent.mkdir()
            line = {"start": 1, "end": 3, "text": "A B", "words": [
                {"word": "A", "start": 1, "end": 2}, {"word": "B", "start": 2, "end": 3}]}
            write_json(path, project_data({"lines": [line]}))
            for recover in (False, True):
                with patch("karaoke_app.presentation.qt.editor.envelope", return_value=[]), \
                        patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
                    editor = Editor(path, root, None, None)
                try:
                    editor.setAttribute(Qt.WA_DontShowOnScreen)
                    editor.show()
                    editor.activateWindow()
                    deadline = time.monotonic() + 5
                    while not editor.play.isEnabled() and time.monotonic() < deadline:
                        app.processEvents()
                        time.sleep(.01)
                    self.assertTrue(editor.tap.isEnabled())
                    if not recover:
                        with patch.object(editor.player, "play"), patch.object(editor.player, "position") as pos:
                            pos.return_value = 0
                            editor.tap.setFocus()
                            editor.tap.click()
                            self.assertTrue(editor.tap_prompt.isVisible())
                            self.assertFalse(editor.caption.isVisible())
                            QTest.keyClick(app.focusWidget(), Qt.Key_Escape)
                            self.assertTrue(editor.caption.isVisible())
                            self.assertFalse(editor.tap_prompt.isVisible())
                            self.assertIsNone(editor.marks)
                            self.assertFalse(editor.model.history)
                            editor.tap.click()
                            for ms in (1200, 1800, 2900):
                                pos.return_value = ms
                                self.assertIs(app.focusWidget(), editor)
                                QTest.keyClick(editor, Qt.Key_Space)
                        self.assertTrue(editor.draft_timer.isActive())
                        deadline = time.monotonic() + 3
                        while editor.draft_timer.isActive() and time.monotonic() < deadline:
                            app.processEvents()
                            time.sleep(.01)
                        self.assertTrue(editor.draft.path.exists())
                    self.assertEqual(editor.model.lines[0]["words"][1]["start"], 1.8)
                    self.assertEqual(read_json(path), project_data({"lines": [line]}))
                    if recover:
                        editor.revert()
                        self.assertFalse(editor.draft.path.exists())
                finally:
                    close_editor(editor)

    def test_drag_undo_and_save_copy(self):
        from PySide6.QtCore import Qt, QPoint
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication
        from karaoke_app.presentation.qt.editor import Editor

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            audio = root / "song/stems/instrumental.wav"
            audio.parent.mkdir(parents=True)
            with wave.open(str(audio), "wb") as track:
                track.setparams((1, 2, 8000, 0, "NONE", "NONE"))
                track.writeframes(bytes(80000))
            path = root / "song/transcript/karaoke.words.json"
            path.parent.mkdir()
            line = {"start": 1, "end": 3, "text": "Test",
                    "words": [{"word": "Test", "start": 1, "end": 3}]}
            write_json(path, project_data({"lines": [line]}))
            with patch("karaoke_app.presentation.qt.editor.envelope", return_value=[]):
                editor = Editor(path, root, None, None)
            try:
                editor.setAttribute(Qt.WA_DontShowOnScreen)
                editor.show()
                deadline = time.monotonic() + 5
                while not editor.play.isEnabled() and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(.01)
                self.assertTrue(editor.play.isEnabled())
                app.processEvents()
                timeline = editor.timeline
                edge = QPoint(round(timeline.x(3))-3, timeline.height()-20)
                QTest.mousePress(timeline, Qt.LeftButton, pos=edge)
                QTest.mouseMove(timeline, edge - QPoint(20, 0))
                QTest.mouseRelease(timeline, Qt.LeftButton, pos=edge - QPoint(20, 0))
                self.assertEqual(editor.word, 0)
                self.assertLess(editor.end.value(), 3)
                editor.revert()
                self.assertEqual(editor.end.value(), 3)
                editor.redo.click()
                self.assertLess(editor.end.value(), 3)
                editor.undo.click()
                timeline.zoom(4, 2)
                self.assertEqual(editor.zoom.value(), 58)
                for y, word in ((20, 0), (58, None)):
                    center = QPoint(round(timeline.x(2)), timeline.height()-y)
                    moved = center + QPoint(round(timeline.scale / 2), 0)
                    QTest.mousePress(timeline, Qt.LeftButton, pos=center)
                    QTest.mouseMove(timeline, moved)
                    QTest.mouseRelease(timeline, Qt.LeftButton, pos=moved)
                    self.assertEqual(editor.word, word)
                    self.assertAlmostEqual(editor.start.value(), 1.5, delta=.01)
                    self.assertAlmostEqual(editor.end.value()-editor.start.value(), 2)
                    editor.undo.click()
                editor.speed.setCurrentIndex(0)
                self.assertEqual(editor.player.playbackRate(), .5)
                self.assertEqual(editor.video.playbackRate(), .5)
                editor.sound.setVolume(0)
                editor.loop.setChecked(True)
                editor.preview()
                editor.update_position(3000)
                app.processEvents()
                self.assertEqual(editor.until, 3000)
                self.assertEqual(editor.scrub.value(), 1000)
                editor.loop.setChecked(False)
                editor.update_position(3000)
                app.processEvents()
                self.assertIsNone(editor.until)
                self.assertFalse(editor.player.isPlaying())
                editor.change(1.2, 2.8)
                self.assertTrue(editor.save())
                self.assertFalse(editor.redo.isEnabled())
                self.assertNotEqual(editor.path, path)
                self.assertEqual(read_json(path), project_data({"lines": [line]}))
                self.assertEqual(read_json(editor.path)["lines"][0]["words"][0]["end"], 2.8)
            finally:
                close_editor(editor)
