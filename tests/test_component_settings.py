from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from karaoke_app.application.services.diagnostics import Check
from karaoke_app.core import config
from karaoke_app.infrastructure import build_info


class ComponentSettingsTests(unittest.TestCase):
    def test_frozen_exe_reads_embedded_version_without_git(self):
        with TemporaryDirectory() as folder, patch.object(sys, "frozen", True, create=True), \
                patch.object(build_info, "__file__", str(Path(folder) / "build_info.py")), \
                patch.object(build_info, "revision") as revision:
            (Path(folder) / "build-version.txt").write_text("test build", encoding="utf-8")
            self.assertEqual(build_info.version(), "test build")
            revision.assert_not_called()

    def test_settings_and_component_controls_in_both_modes(self):
        from PySide6.QtWidgets import QApplication, QPushButton
        from karaoke_app.presentation.qt import components
        from karaoke_app.presentation.qt.settings import SettingsPage

        app = QApplication.instance() or QApplication([])
        for portable, mode in [(False, "Full installation"), (True, "Thin Portable")]:
            with (self.subTest(mode=mode), ThreadPoolExecutor(max_workers=1) as pool,
                  patch.object(config, "PORTABLE", portable),
                  patch.object(build_info, "version", return_value="Source (abc123)"),
                  patch.object(components, "Diagnostics") as diagnostics,
                  patch.object(components.components, "disk_usage", return_value=0)):
                page = SettingsPage(config.AppConfig(), Mock(), pool)
                page.build_task.result(timeout=5)
                page.show_build()
                self.assertIn(mode, page.build.text())
                self.assertIn("abc123", page.build.text())
                self.assertFalse(page.components.isHidden())
                diagnostics.return_value.pending.return_value = []
                diagnostics.return_value.results.return_value = [Check("FFmpeg", "OK", "installed")]
                manager = components.ComponentManager(page, page.options())
                buttons = {b.text() for b in manager.findChildren(QPushButton)}
                self.assertIn("Models...", buttons)
                if portable:
                    self.assertEqual(len(manager.rows), 5)
                    diagnostics.assert_not_called()
                else:
                    self.assertIn("Run diagnostics", buttons)
                    self.assertFalse(buttons & {"Install", "Repair", "Remove"})
                    self.assertEqual(manager.checks.item(0, 0).text(), "FFmpeg")
                    self.assertEqual(diagnostics.call_args.args[1], page.options())
                manager.close()
                page.close()
                app.processEvents()
