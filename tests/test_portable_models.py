import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from karaoke_app.core import config
from karaoke_app.infrastructure import components, portable_models as models, storage
from karaoke_app.infrastructure.media import pipeline
from karaoke_app.infrastructure.media.generation_job import GenerationJob, job_model_environment


class PortableModelTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        app = self.root / "app"
        app.mkdir()
        for context in (patch.multiple(config, APP_DIR=app, CONFIG_PATH=app / "config.json", PORTABLE=True),
                        patch.dict(os.environ, TORCH_HOME=str(self.root / "torch"),
                                   HF_HUB_CACHE=str(self.root / "hub"))):
            context.start()
            self.addCleanup(context.stop)
        network = patch.object(components.requests, "get")
        self.get = network.start()
        self.addCleanup(network.stop)
        self.response = self.get.return_value.__enter__.return_value
        self.response.status_code = 200
        self.response.iter_content.return_value = [b"abc", b"def"]
        revision = "a" * 40
        file = models.asset(f"https://huggingface.co/example/model/resolve/{revision}/model.bin",
                            6, hashlib.sha256(b"abcdef").hexdigest())
        self.model = models.Model("Whisper", "test", (file,))
        self.cache = storage.portable_root()

    def install(self):
        self.model.install(Mock(), lambda: False, Mock())

    def test_first_use_download_uses_model_profile_and_offline_worker(self):
        from karaoke_app.infrastructure import network
        route = network.Route(enabled=True, port=8123)
        command = ["python", "fw_runner.py", "sample.wav", "--model", "test"]
        with (network.using({network.MODELS: route}), patch.object(models, "catalog", return_value=[self.model])):
            env = models.prepare_worker(command, Mock(), Mock())
            self.assertEqual(env["HF_HUB_OFFLINE"], "1")
            self.assertEqual(self.get.call_args.kwargs["proxies"]["https"], route.url())
            self.assertEqual(models.prepare_worker(command, Mock(), Mock()), env)
            self.get.assert_called_once()
            with self.assertRaisesRegex(ValueError, "outside"):
                models.prepare_worker(command[:-1] + ["unknown-model"], Mock(), Mock())

    def test_pins_match_workers(self):
        catalog = {(item.family, item.name): item for item in models.catalog()}
        self.assertEqual({name for family, name in catalog if family == "Alignment"}, set(pipeline.CTC_LANGUAGES))
        self.assertEqual(len(catalog["Demucs", "mdx_extra"].files), 4)
        for item in catalog.values():
            self.assertGreater(item.size, 0)
            for file in item.files:
                self.assertRegex(file.sha256, "^[a-f0-9]{64}$")
                self.assertTrue(file.url.startswith("https://"))
            if item.family == "Whisper":
                self.assertTrue({"config.json", "model.bin", "tokenizer.json"}
                                <= {Path(file.title).name for file in item.files})

    def test_resumes_and_publishes_main_only_on_success(self):
        progress = []
        with self.assertRaises(InterruptedError):
            self.model.install(progress.append, lambda: bool(progress), Mock())
        ref, rev = self.model.reference(self.cache)
        self.assertFalse(ref.exists())
        self.assertEqual(self.model.inspect(self.cache), (False, 0, 3))
        self.response.status_code = 206
        self.response.headers = {"Content-Range": "bytes 3-5/6"}
        self.response.iter_content.return_value = [b"def"]
        self.install()
        self.assertEqual(self.get.call_args.kwargs["headers"]["Range"], "bytes=3-")
        self.assertEqual(self.model.inspect(self.cache), (True, 6, 0))
        self.assertEqual(ref.read_text(), rev)
        self.get.reset_mock()
        self.install()
        self.get.assert_not_called()

    def test_shared_import_move_and_selective_removal(self):
        source = self.root / "hub" / Path(self.model.files[0].title).relative_to("huggingface/hub")
        source.parent.mkdir(parents=True)
        source.write_bytes(b"abcdef")
        self.install()
        self.get.assert_not_called()
        self.assertFalse(storage.portable_enabled())
        storage.set_portable_models(True)
        dest = config.APP_DIR.rename(self.root / "moved")
        with patch.multiple(config, APP_DIR=dest, CONFIG_PATH=dest / "config.json"):
            self.assertEqual(storage.model_roots(), (dest / "models/torch/hub/checkpoints",
                                                     dest / "models/huggingface/hub"))
            self.assertEqual(storage.model_environment()["HF_HUB_OFFLINE"], "1")
            self.assertTrue(self.model.inspect(dest / "models")[0])
            unrelated = dest / "models/keep.txt"
            unrelated.touch()
            self.model.remove()
            self.assertTrue(unrelated.exists())
            self.assertFalse(self.model.inspect(dest / "models")[0])
        self.assertEqual(source.read_bytes(), b"abcdef")

    def test_repair_checks_content_and_keeps_old_copy_on_failure(self):
        self.install()
        target = self.cache / self.model.files[0].title
        target.write_bytes(b"broken")
        self.response.iter_content.return_value = [b"failed"]
        with self.assertRaisesRegex(ValueError, "verification failed"):
            self.install()
        self.assertEqual(target.read_bytes(), b"broken")
        self.response.iter_content.return_value = [b"abcdef"]
        self.install()
        self.assertEqual(target.read_bytes(), b"abcdef")

    def test_offline_preflight_and_snapshot(self):
        storage.change_store(self.root)
        prior = storage.model_environment()
        storage.set_portable_models(True)
        with GenerationJob(self.root).scope(), patch.object(pipeline, "media_process") as child:
            storage.set_portable_models(False)
            self.assertEqual(job_model_environment()["TORCH_HOME"], str(self.cache / "torch"))
            for command in (["python", "-m", "demucs", "--name", "htdemucs"],
                            ["python", "ctc_runner.py", "wav", "input", "output", "de", "cpu"],
                            ["python", "fw_runner.py", "wav", "--model", "tiny"]):
                with self.assertRaisesRegex(pipeline.PipelineError, "Offline model unavailable"):
                    pipeline._run(command, Mock())
            child.assert_not_called()
        self.assertEqual(storage.model_environment(), prior)

    def test_clear_saved_downloads_keeps_weights_and_unrelated_files(self):
        self.install()
        model = models.catalog()[0]
        _, _, part = next(model.paths(self.cache))
        part.parent.mkdir(parents=True)
        part.write_bytes(b"partial")
        other = part.parent / "notes.txt"
        other.write_bytes(b"keep")
        cache = components.cache_folder(components.MEDIA)
        cache.mkdir(parents=True)
        archive = cache / components.MEDIA.sha256
        archive.write_bytes(b"archive")
        storage.clear_saved_downloads()
        self.assertTrue(self.model.inspect(self.cache)[0])
        self.assertFalse(archive.exists())
        self.assertFalse(part.exists())
        self.assertTrue(other.is_file())

    def test_unmanaged_folder_is_untouched(self):
        self.cache.mkdir()
        other = self.cache / "user.txt"
        other.touch()
        with self.assertRaises(ValueError):
            self.install()
        with self.assertRaises(ValueError):
            storage.set_portable_models(True)
        self.assertFalse(storage.portable_enabled())
        self.assertEqual(list(self.cache.iterdir()), [other])

    def test_full_installation_download_activates_only_on_success(self):
        from PySide6.QtWidgets import QApplication, QMessageBox
        from karaoke_app.presentation.qt.components import ModelManager

        app = QApplication.instance() or QApplication([])
        with patch.object(config, "PORTABLE", False), patch.object(models, "catalog", return_value=[self.model]):
            dialog = ModelManager(None)
            dialog.task.result(timeout=5)
            dialog.poll()
            self.assertTrue(dialog.offline.isHidden())
            with (patch.object(QMessageBox, "question", return_value=QMessageBox.Yes),
                  patch.object(QMessageBox, "warning") as warning):
                self.response.iter_content.return_value = [b"broken"]
                dialog.install.click()
                dialog.task.result(timeout=5)
                dialog.poll()
                warning.assert_called_once()
                self.assertIsNone(storage.private_root())
                self.response.iter_content.return_value = [b"abcdef"]
                dialog.install.click()
                dialog.task.result(timeout=5)
                dialog.poll()
                root = config.APP_DIR / "KaraokeMaker-models"
                self.assertEqual(storage.private_root(), root)
                self.assertNotIn("HF_HUB_OFFLINE", storage.model_environment())
                self.assertEqual(self.model.inspect(root), (True, 6, 0))
                dialog.remove.click()
                dialog.task.result(timeout=5)
                dialog.poll()
                self.assertFalse(self.model.inspect(root)[0])
                self.assertFalse(self.cache.exists())
            dialog.close()
            app.processEvents()

    def test_full_installation_respects_custom_storage(self):
        with patch.object(config, "PORTABLE", False):
            storage.change_store(self.root)
            self.install()
            self.assertTrue(self.model.inspect(self.root / "KaraokeMaker-models")[0])
            self.assertFalse((config.APP_DIR / "KaraokeMaker-models").exists())

    def test_model_manager_workflow(self):
        from PySide6.QtWidgets import QApplication, QMessageBox
        from karaoke_app.presentation.qt.components import ModelManager

        app = QApplication.instance() or QApplication([])
        with patch.object(models, "catalog", return_value=[self.model]):
            dialog = ModelManager(None)
        dialog.task.result(timeout=5)
        dialog.poll()
        self.assertEqual(dialog.install.text(), "Download")
        dialog.offline.click()
        self.assertTrue(storage.portable_enabled())
        dialog.task.result(timeout=5)
        dialog.poll()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            dialog.install.click()
            dialog.task.result(timeout=5)
            dialog.poll()
            self.assertEqual(dialog.install.text(), "Verify / repair")
            dialog.remove.click()
            dialog.task.result(timeout=5)
            dialog.poll()
            self.assertFalse(dialog.remove.isEnabled())
        dialog.close()
        app.processEvents()
