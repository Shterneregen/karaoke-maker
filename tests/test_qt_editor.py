import importlib.util
from pathlib import Path
import tempfile
import time
import unittest
import wave
from unittest.mock import patch

from karaoke_app.core.helpers import read_json, write_json


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Requires the app environment")
class EditorTests(unittest.TestCase):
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
            write_json(path, {"lines": [line]})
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
                editor.change(1.2, 2.8)
                self.assertTrue(editor.save())
                self.assertNotEqual(editor.path, path)
                self.assertEqual(read_json(path)["lines"], [line])
                self.assertEqual(read_json(editor.path)["lines"][0]["words"][0]["end"], 2.8)
            finally:
                editor.model.history.clear()
                editor.leave()
                editor.close()
