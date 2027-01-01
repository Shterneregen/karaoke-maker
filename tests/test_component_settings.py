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
    def test_youtube_install_prompt_and_managed_update(self):
        from PySide6.QtWidgets import QApplication, QMessageBox, QWidget
        from karaoke_app.presentation.qt import components as ui
        from karaoke_app.infrastructure import components, youtube_tools

        app = QApplication.instance() or QApplication([])
        parent = QWidget()
        with (TemporaryDirectory() as folder, patch.object(config, "APP_DIR", Path(folder)),
              patch.object(QMessageBox, "question", return_value=QMessageBox.Yes) as confirm,
              patch.object(ui, "InstallDialog") as dialog,
              patch.object(youtube_tools, "javascript") as probe):
            dialog.return_value.run.return_value = True
            for portable in (False, True):
                with patch.object(config, "PORTABLE", portable):
                    probe.return_value = youtube_tools.JavaScript("", None, "Install Deno")
                    self.assertTrue(ui.ensure_tools(parent, (components.DENO,)))
                    self.assertEqual(dialog.call_args.args[1], [components.DENO])
                    probe.return_value = youtube_tools.JavaScript("deno", Path("deno.exe"), "old", (2, 3, 0))
                    self.assertTrue(ui.ensure_tools(parent, (components.DENO,)))
                    probe.return_value = youtube_tools.JavaScript("deno", Path("deno.exe"), "new", (3, 0, 0))
                    self.assertTrue(ui.ensure_tools(parent, (components.DENO,)))
            self.assertEqual(confirm.call_count, 4)
            self.assertEqual(dialog.return_value.run.call_count, 4)
        app.processEvents()

    def test_frozen_exe_reads_embedded_version_without_git(self):
        with TemporaryDirectory() as folder, patch.object(sys, "frozen", True, create=True), \
                patch.object(build_info, "__file__", str(Path(folder) / "build_info.py")), \
                patch.object(build_info, "revision") as revision:
            (Path(folder) / "build-version.txt").write_text("test build", encoding="utf-8")
            self.assertEqual(build_info.version(), "test build")
            revision.assert_not_called()

    def test_version_validation_and_windows_fields(self):
        for value in ("0.1.0", "1.0.0-beta.1", "1.2.3-rc.2+local.1"):
            with patch.object(Path, "read_text", return_value=value):
                self.assertEqual(build_info.semver(), value)
                self.assertIn(value, build_info.windows_resource(value))
        for value in ("1.2", "v1.0.0", "1.0.0-beta.01", "01.0.1", "1.0.0-"):
            with patch.object(Path, "read_text", return_value=value), self.assertRaises(ValueError):
                build_info.semver()

    def test_settings_and_component_controls_in_both_modes(self):
        from PySide6.QtWidgets import QApplication, QPushButton, QDialog
        from karaoke_app.presentation.qt import settings

        app = QApplication.instance() or QApplication([])
        for portable, mode in [(False, "Full installation"), (True, "Thin Portable")]:
            with (self.subTest(mode=mode), ThreadPoolExecutor(max_workers=1) as pool,
                  TemporaryDirectory() as folder,
                  patch.multiple(config, PORTABLE=portable, APP_DIR=Path(folder), CONFIG_PATH=Path(folder)/"config.json"),
                  patch.object(build_info, "version", return_value="Source (abc123)"),
                  patch.object(settings, "Diagnostics") as diagnostics):
                page = settings.SettingsPage(config.AppConfig(), Mock(), pool)
                page.build_task.result(timeout=5)
                page.show_build()
                self.assertIn(mode, page.identity.text())
                self.assertIn(build_info.semver(), page.identity.text())
                self.assertNotIn("abc123", page.identity.text())
                self.assertIn("abc123", page.build.text())
                self.assertTrue(page.build.isHidden())
                self.assertEqual(page.tabs.count(), 8)
                self.assertFalse(page.findChildren(QDialog))
                buttons = [b.text() for b in page.findChildren(QPushButton)]
                self.assertEqual(buttons.count("Run diagnostics"), 1)
                self.assertEqual(buttons.count("Check YouTube"), 1)
                panel = page.youtube
                self.assertFalse(panel.update_button.isEnabled())
                with patch("karaoke_app.infrastructure.youtube_tools.check", return_value=("available", Mock(), Mock())):
                    panel.check_button.click()
                    panel.task.result(timeout=5)
                    panel.poll()
                    self.assertTrue(panel.update_button.isEnabled())
                    self.assertTrue(panel.deno_button.isEnabled())
                    self.assertEqual(panel.report.text(), "available")
                    panel.log_task.result(timeout=5)
                    panel.poll()
                self.assertEqual(len(page.components.rows), 5 if portable else 0)
                diagnostics.return_value.pending.return_value = []
                diagnostics.return_value.options = page.options()
                diagnostics.return_value.results.return_value = [Check("FFmpeg", "OK", "installed")]
                page.start_diagnostics()
                self.assertEqual(page.results.item(0, 0).text(), "FFmpeg")
                self.assertEqual(diagnostics.call_args.args[1], page.options())
                page.whisper.setCurrentText("custom")
                self.assertTrue(page.results.isHidden())
                self.assertTrue(page.dirty)
                page.discard.click()
                self.assertFalse(page.dirty)
                self.assertEqual(page.whisper.currentText(), "small")
                page.catalog.task.result(timeout=5)
                page.close()
                app.processEvents()
