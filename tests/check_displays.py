"""Check Player on a virtual or physical extended desktop with a temporary project."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch
import wave

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from test_qt_workflows import WorkflowTests


def wait_for(predicate, message, seconds=5):
    deadline = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError(message)
        QTest.qWait(50)


def exercise(case, virtual):
    app = case.app
    control = next(s for s in app.screens() if s.name() == "Controls") if virtual else app.primaryScreen()
    targets = [s for s in app.screens() if not control.geometry().intersects(s.geometry())]
    if not targets:
        raise SystemExit("Two separate screens required. Enable Extend in Windows and retry.")
    target = targets[0]
    track = case.make_recording()
    case.window.hide()
    case.window.setAttribute(Qt.WA_DontShowOnScreen, False)
    case.window.setScreen(control)
    case.window.move(control.availableGeometry().topLeft())
    case.window.showMaximized()
    if not virtual:
        with wave.open(str(track), "wb") as audio:
            audio.setparams((1, 2, 8000, 0, "NONE", "NONE"))
            audio.writeframes(bytes(180 * 16000))

    player = case.lib.player
    case.lib.activate(case.path)
    case.lib.navigate(player)
    audience = player.audience
    wait_for(lambda: player.media.duration() > 0, "Sample did not load")
    player.resume_at(500)

    def present(display):
        player.displays.setCurrentIndex(app.screens().index(display))
        case.assertIs(player.displays.currentData(), display)
        player.fullscreen.click()
        wait_for(lambda: audience.isVisible() and audience.isFullScreen()
                 and audience.screen() is display and audience.geometry() == display.geometry(),
                 "Audience window did not fill the selected screen")
        case.assertIs(case.window.screen(), control)
        case.assertTrue(audience.timer.isActive())
        case.assertFalse(player.displays.isEnabled())
        print("Full screen verified", display.name(), display.geometry(), flush=True)

    present(target)
    if virtual:
        with patch.object(QApplication, "screens", return_value=[control]):
            app.screenRemoved.emit(target)
            case.assertEqual(player.displays.count(), 1)
            case.assertFalse(player.displays.isEnabled())
            case.assertEqual(player.media.position(), 500)
    else:
        player.toggle()
        wait_for(lambda: player.media.position() > 750, "Silent playback did not start")
        print("Unplug the audience display within 60 seconds.", flush=True)
        wait_for(lambda: target not in app.screens(), "No disconnect detected", 60)
        position = player.media.position()
        wait_for(lambda: player.media.position() > position, "Playback stopped on disconnect")

    case.assertFalse(audience.isVisible())
    case.assertFalse(audience.timer.isActive())
    case.assertIsNone(audience.target)
    case.assertFalse(player.escape.isEnabled())
    case.assertIs(player.displays.currentData(), control)
    case.assertEqual(player.path, case.path)
    if virtual:
        app.screenAdded.emit(target)
    else:
        remaining = app.screens()
        print("Reconnect the display within 60 seconds.", flush=True)
        wait_for(lambda: any(s not in remaining for s in app.screens()), "No reconnect detected", 60)
        target = next(s for s in app.screens() if s not in remaining)
        player.toggle()
        player.resume_at(500)
    case.assertTrue(player.displays.isEnabled())
    case.assertFalse(audience.isVisible())
    present(target)
    QTest.keyClick(audience, Qt.Key_Escape)
    case.assertFalse(audience.isVisible())
    case.assertTrue(player.displays.isEnabled())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--virtual", action="store_true")
    mode.add_argument("--physical", action="store_true")
    virtual = parser.parse_args().virtual
    # Qt uses colons to separate platform arguments, including on Windows.
    with TemporaryDirectory(dir=".") as folder:
        args = ["check_displays"]
        if virtual:
            config = Path(folder) / "screens.json"
            config.write_text(json.dumps({"screens": [
                dict(name="Controls", width=1600, height=900),
                dict(name="Audience", x=-1280, width=1280, height=720),
            ]}), encoding="utf-8")
            args.extend(["-platform", "offscreen:configfile=" + config.resolve().relative_to(Path.cwd()).as_posix()])
        app = QApplication(args)
        case = WorkflowTests()
        try:
            case.setUp()
            exercise(case, virtual)
        finally:
            case.doCleanups()
        print("PASS", "virtual screens and simulated hotplug" if virtual else "Windows display events")
