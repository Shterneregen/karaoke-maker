import hashlib
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from karaoke_app.core import config
from karaoke_app.infrastructure import components
from karaoke_app.infrastructure.media import instrumental


class PortableTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        flags = patch.multiple(config, APP_DIR=self.root, PORTABLE=True, CONFIG_PATH=self.root / "config.json")
        flags.start()
        self.addCleanup(flags.stop)
        self.payload = BytesIO()
        with ZipFile(self.payload, "w") as archive:
            archive.writestr("bin/tool.exe", b"sample")
            archive.writestr("../foreign", b"unused")
        data = self.payload.getvalue()
        self.pkg = components.Package("Tool", "https://example.org/tool", len(data),
                                      hashlib.sha256(data).hexdigest(), ("bin/tool.exe",), 100)
        download = patch.object(components.requests, "get")
        self.get = download.start()
        self.addCleanup(download.stop)
        self.response = self.get.return_value.__enter__.return_value
        self.response.iter_content.return_value = [data]

    def test_only_selected_files_and_reuse(self):
        progress = []
        components.install(self.pkg, progress.append, lambda: False)
        self.assertEqual(progress, [self.pkg.size])
        self.assertEqual((self.pkg.folder / "tool.exe").read_bytes(), b"sample")
        self.assertFalse(list(self.root.rglob("foreign")))
        components.install(self.pkg, progress.append, lambda: False)
        self.get.assert_called_once()

    def test_bad_checksum_or_cancel_does_not_publish(self):
        with self.assertRaises(InterruptedError):
            seen = []
            components.install(self.pkg, seen.append, lambda: bool(seen))
        self.response.iter_content.return_value = [b"x" * self.pkg.size]
        with self.assertRaisesRegex(ValueError, "verification failed"):
            components.install(self.pkg, seen.append, lambda: False)
        self.assertEqual(list((self.root / "tools").iterdir()), [])

    def test_portable_output_moves_with_application(self):
        config.save_config(config.AppConfig(output_dir=str(self.root / "projects")))
        with patch.object(config, "APP_DIR", self.root / "moved"):
            self.assertEqual(Path(config.load_config().output_dir), self.root / "moved/projects")
        self.assertEqual(components.runtime(self.root, "cpu"), self.root / "runtimes/cpu/python.exe")

    def test_standalone_youtube_tools(self):
        with patch.object(instrumental, "_run") as run:
            (self.root / "download.mp4").write_bytes(b"clip")
            instrumental._download("https://youtu.be/abcdefghijk", None, self.root, lambda _: None, video=True)
            cmd = run.call_args.args[0]
            self.assertEqual(cmd[0], components.YTDLP.folder / "yt-dlp.exe")
            self.assertIn(f"deno:{components.DENO.folder / 'deno.exe'}", cmd)
            self.assertIn(components.MEDIA.folder, cmd)
            self.assertNotIn("-m", cmd)

    def test_portable_confirmation_and_background_install(self):
        from PySide6.QtWidgets import QApplication, QMessageBox, QWidget
        from karaoke_app.presentation.qt.components import ensure_tools

        app = QApplication.instance() or QApplication([])
        parent = QWidget()
        with patch.object(QMessageBox, "question", side_effect=[QMessageBox.No, QMessageBox.Yes]):
            self.assertFalse(ensure_tools(parent, [self.pkg]))
            self.get.assert_not_called()
            self.assertTrue(ensure_tools(parent, [self.pkg]))
        self.assertTrue(self.pkg.ready())
        parent.close()
        app.processEvents()
