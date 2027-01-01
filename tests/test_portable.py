import hashlib
import tarfile
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from karaoke_app.core import config
from karaoke_app.infrastructure import components, portable_runtime
from karaoke_app.infrastructure.media import instrumental, pipeline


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
        self.response.status_code = 200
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
        self.response.iter_content.return_value = [b"a", b"b"]
        with self.assertRaises(InterruptedError):
            seen = []
            components.install(self.pkg, seen.append, lambda: bool(seen))
        self.response.iter_content.return_value = [b"x" * self.pkg.size]
        with self.assertRaisesRegex(ValueError, "verification failed"):
            components.install(self.pkg, seen.append, lambda: False)
        self.assertEqual(list((self.root / "tools").iterdir()), [])

    def test_interrupted_download_resumes_and_clears_cache(self):
        data = self.payload.getvalue()
        self.response.iter_content.return_value = [data[:20], data[20:]]
        progress = []
        with self.assertRaises(InterruptedError):
            components.install(self.pkg, progress.append, lambda: bool(progress))
        cache = components.cache_folder(self.pkg)
        self.assertEqual(components.disk_usage(cache), 20)
        self.response.status_code = 206
        self.response.headers = {"Content-Range": f"bytes 20-{len(data)-1}/{len(data)}"}
        self.response.iter_content.return_value = [data[20:]]
        components.install(self.pkg, progress.append, lambda: False)
        self.assertEqual(self.get.call_args.kwargs["headers"]["Range"], "bytes=20-")
        self.assertEqual(progress[-1], len(data))
        self.assertEqual(components.disk_usage(self.pkg.folder), 6)
        self.assertFalse(cache.exists())

    def test_truncated_response_and_server_ignoring_range(self):
        data = self.payload.getvalue()
        self.response.iter_content.return_value = [data[:32]]
        with self.assertRaisesRegex(IOError, "Incomplete download"):
            components.install(self.pkg, Mock(), lambda: False)
        self.response.iter_content.return_value = [data]
        components.install(self.pkg, Mock(), lambda: False)
        self.assertEqual(self.get.call_args.kwargs["headers"]["Range"], "bytes=32-")
        self.assertTrue(self.pkg.ready())

    def test_discard_interrupted_repair_preserves_installed_copy(self):
        tool = self.pkg.folder / "tool.exe"
        tool.parent.mkdir(parents=True)
        tool.write_bytes(b"old")
        progress = []
        self.response.iter_content.return_value = [b"a", b"b"]
        with self.assertRaises(InterruptedError):
            components.install(self.pkg, progress.append, lambda: bool(progress), repair=True)
        self.assertEqual(components.disk_usage(components.cache_folder(self.pkg)), 1)
        components.remove(self.pkg, downloads_only=True)
        self.assertFalse(components.cache_folder(self.pkg).exists())
        self.assertEqual(tool.read_bytes(), b"old")

    def test_invalid_resume_range_or_digest_never_publishes(self):
        data = self.payload.getvalue()
        cache = components.cache_folder(self.pkg)
        cache.mkdir(parents=True)
        archive = cache / self.pkg.sha256
        archive.write_bytes(data[:10])
        self.response.status_code = 206
        self.response.headers = {"Content-Range": "bytes 0-5/6"}
        with self.assertRaisesRegex(ValueError, "range"):
            components.install(self.pkg, Mock(), lambda: False)
        self.assertFalse(archive.exists())
        archive.write_bytes(b"x" * len(data))
        with self.assertRaisesRegex(ValueError, "verification failed"):
            components.install(self.pkg, Mock(), lambda: False)
        self.assertFalse(archive.exists())
        self.assertFalse(self.pkg.ready())

    def test_repair_rollback_and_reuse_verified_download(self):
        tool = self.pkg.folder / "tool.exe"
        tool.parent.mkdir(parents=True)
        tool.write_bytes(b"old")
        rename = Path.rename

        def fail_publish(path, dest):
            if path.name == "ready":
                raise OSError("locked")
            return rename(path, dest)

        with patch.object(Path, "rename", fail_publish), self.assertRaisesRegex(OSError, "locked"):
            components.install(self.pkg, Mock(), lambda: False, repair=True)
        self.assertEqual(tool.read_bytes(), b"old")
        components.install(self.pkg, Mock(), lambda: False, repair=True)
        self.get.assert_called_once()
        self.assertEqual(tool.read_bytes(), b"sample")
        tool.unlink()
        components.install(self.pkg, Mock(), lambda: False, repair=True)
        self.assertTrue(self.pkg.ready())

    def test_remove_preserves_other_components_and_refuses_unmanaged_files(self):
        cpu, gpu = portable_runtime.CPU, portable_runtime.CUDA
        for pkg in (cpu, gpu):
            pkg.folder.mkdir(parents=True)
            (pkg.folder / "python.exe").write_bytes(b"runtime")
        cache = components.cache_folder(cpu)
        cache.mkdir(parents=True)
        (cache / portable_runtime.PYTHON.sha256).write_bytes(b"partial")
        components.remove(cpu)
        self.assertFalse(cache.exists())
        self.assertFalse(cpu.folder.exists())
        self.assertTrue(gpu.ready())
        (gpu.folder / "pyvenv.cfg").touch()
        with self.assertRaises(ValueError):
            components.remove(gpu)
        self.assertTrue(gpu.ready())
        self.pkg.folder.mkdir(parents=True)
        (self.pkg.folder / "mine.txt").touch()
        with self.assertRaises(ValueError):
            components.remove(self.pkg)
        self.assertTrue((self.pkg.folder / "mine.txt").exists())

    def test_manager_repair_remove_and_discard_confirmation(self):
        from PySide6.QtWidgets import QApplication, QMessageBox
        from karaoke_app.presentation.qt.components import ComponentManager

        app = QApplication.instance() or QApplication([])
        with patch.object(components, "MEDIA", self.pkg):
            manager = ComponentManager(None)
        tool = self.pkg.folder / "tool.exe"
        tool.parent.mkdir(parents=True)
        tool.write_bytes(b"old")
        manager.refresh()
        _, state, button = manager.rows[0]
        self.assertEqual(button.text(), "Repair")
        with patch.object(QMessageBox, "question", side_effect=[QMessageBox.Yes, QMessageBox.No,
                                                               QMessageBox.Yes, QMessageBox.Yes]):
            button.click()
            self.assertEqual(tool.read_bytes(), b"sample")
            remove = manager.removals[self.pkg]
            remove.click()
            self.assertTrue(tool.exists())
            remove.click()
            self.assertFalse(tool.exists())
            self.assertEqual(state.text(), "Not installed")
            cache = components.cache_folder(self.pkg)
            cache.mkdir(parents=True)
            (cache / self.pkg.sha256).write_bytes(b"partial")
            manager.refresh()
            self.assertEqual(button.text(), "Resume")
            self.assertEqual(remove.text(), "Discard")
            remove.click()
            self.assertFalse(cache.exists())
        manager.close()
        app.processEvents()

    def test_portable_output_moves_with_application(self):
        config.save_config(config.AppConfig(output_dir=str(self.root / "projects")))
        with patch.object(config, "APP_DIR", self.root / "moved"):
            self.assertEqual(Path(config.load_config().output_dir), self.root / "moved/projects")
        self.assertEqual(components.runtime(self.root, "cpu"), self.root / "runtimes/cpu/python.exe")

    def test_standalone_youtube_tools(self):
        components.DENO.folder.mkdir(parents=True, exist_ok=True)
        (components.DENO.folder / "deno.exe").touch()
        with patch.object(instrumental, "_run") as run, patch.object(
                instrumental.youtube_tools, "version", return_value="deno 2.9.10 (stable, release, x86_64-pc-windows-msvc)"):
            (self.root / "download.mp4").write_bytes(b"clip")
            instrumental._download("https://youtu.be/abcdefghijk", None, self.root, lambda _: None, video=True)
            cmd = run.call_args.args[0]
            self.assertEqual(cmd[0], components.YTDLP.folder / "yt-dlp.exe")
            self.assertIn(f"deno:{components.DENO.folder / 'deno.exe'}", cmd)
            self.assertIn(components.MEDIA.folder, cmd)
            self.assertNotIn("-m", cmd)

    def test_managed_deno_install_and_rejected_update_in_both_modes(self):
        from dataclasses import replace
        data = BytesIO()
        with ZipFile(data, "w") as archive:
            archive.writestr("deno.exe", b"sample")
        payload = data.getvalue()
        package = replace(components.DENO, size=len(payload), sha256=hashlib.sha256(payload).hexdigest())
        self.response.iter_content.return_value = [payload]
        for portable in (False, True):
            with patch.object(config, "PORTABLE", portable), patch.object(
                    instrumental.youtube_tools, "version", return_value=package.title.lower()) as probe:
                components.install(package, lambda _: None, lambda: False)
                self.assertTrue(package.ready())
                probe.return_value = "deno 2.1.0"
                with self.assertRaisesRegex(ValueError, "version verification"):
                    components.install(package, lambda _: None, lambda: False, repair=True)
                self.assertEqual((package.folder / "deno.exe").read_bytes(), b"sample")
                components.remove(package)
                if not portable:
                    with self.assertRaises(ValueError):
                        components.check_folder(components.MEDIA.folder)

    def test_cpu_lock_contains_only_pinned_binary_packages(self):
        names = set()
        for pkg in portable_runtime.CPU.wheels:
            self.assertRegex(pkg.sha256, "^[a-f0-9]{64}$")
            self.assertGreater(pkg.size, 0)
            self.assertTrue(pkg.title.endswith(".whl"))
            name = pkg.title.split("-")[0].lower()
            self.assertNotIn(name, names)
            names.add(name)
        self.assertTrue({"torch", "torchaudio", "demucs", "faster_whisper", "librosa", "transformers"} <= names)

    def test_cpu_setup_publishes_only_after_validation(self):
        def fake_download(pkg, dest, progress, check):
            check()
            if pkg is portable_runtime.PYTHON:
                with tarfile.open(dest, "w:gz") as archive:
                    file = tarfile.TarInfo("python/python.exe")
                    file.size = 3
                    archive.addfile(file, BytesIO(b"exe"))
            else:
                dest.write_bytes(b"wheel")
            progress(pkg.size)

        cpu = portable_runtime.CPU
        cancelled = []
        with (patch.object(portable_runtime, "download", side_effect=fake_download) as fetch,
              patch.object(portable_runtime, "run_python") as run,
              patch.object(cpu, "required_space", 1)):
            run.side_effect = [None, None, RuntimeError("Import failed")]
            with self.assertRaisesRegex(RuntimeError, "Import failed"):
                cpu.install(Mock(), lambda: False, Mock())
            self.assertFalse(cpu.ready())
            self.assertEqual(list(cpu.folder.parent.iterdir()), [])
            run.side_effect = None
            with self.assertRaises(InterruptedError):
                cpu.install(cancelled.append, lambda: bool(cancelled), Mock())
            self.assertEqual(list(cpu.folder.parent.iterdir()), [])
            cpu.install(Mock(), lambda: False, Mock())
            self.assertTrue(cpu.ready())
            self.assertIn("--no-index", run.call_args_list[-3].args[1])
            self.assertEqual((cpu.folder / "python.exe").read_bytes(), b"exe")
            fetch.reset_mock()
            cpu.install(Mock(), lambda: False, Mock())
            fetch.assert_not_called()

    def test_cpu_setup_rejects_archive_traversal(self):
        archive = self.root / "python.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            tar.addfile(tarfile.TarInfo("python/../unrelated"))
        with self.assertRaises(ValueError):
            portable_runtime.unpack_python(archive, self.root, Mock())
        self.assertFalse((self.root / "unrelated").exists())

    def test_cuda_lock_only_replaces_torch_wheels(self):
        cpu, cuda = portable_runtime.CPU, portable_runtime.CUDA
        self.assertNotEqual(cpu.folder, cuda.folder)
        replaced = [pkg for pkg in cuda.wheels if pkg not in cpu.wheels]
        self.assertEqual(len(cuda.wheels), len(cpu.wheels))
        self.assertEqual({p.title.split("-")[0] for p in replaced}, {"torch", "torchaudio"})
        for pkg in replaced:
            self.assertRegex(pkg.sha256, "^[a-f0-9]{64}$")
            self.assertTrue(pkg.url.startswith("https://download-r2.pytorch.org/whl/cu128/"))
            self.assertIn("+cu128-cp311-cp311-win_amd64.whl", pkg.title)

    def test_cuda_driver_failure_prevents_download(self):
        with patch.object(portable_runtime.ctypes, "WinDLL", create=True, side_effect=OSError):
            with self.assertRaisesRegex(RuntimeError, "NVIDIA"):
                portable_runtime.CUDA.install(Mock(), lambda: False, Mock())
        self.get.assert_not_called()
        self.assertFalse(portable_runtime.CUDA.folder.exists())

    def test_cuda_failed_validation_keeps_cpu_and_cleans_staging(self):
        cpu, cuda = portable_runtime.CPU, portable_runtime.CUDA
        cpu.folder.mkdir(parents=True)
        (cpu.folder / "python.exe").write_bytes(b"cpu")
        with (patch.object(portable_runtime, "check_cuda_driver"),
              patch.object(portable_runtime, "download"),
              patch.object(portable_runtime, "unpack_python"),
              patch.object(portable_runtime, "run_python", side_effect=[None, None, RuntimeError("GPU failed")]) as run,
              patch.object(cuda, "required_space", 1)):
            with self.assertRaisesRegex(RuntimeError, "GPU failed"):
                cuda.install(Mock(), lambda: False, Mock())
        self.assertIn("torch.cuda.is_available()", run.call_args.args[1][-1])
        self.assertEqual(list(cpu.folder.parent.iterdir()), [cpu.folder])
        self.assertEqual((cpu.folder / "python.exe").read_bytes(), b"cpu")

    def test_cuda_auto_selection_cpu_override_and_driver_loss(self):
        cpu = components.runtime(self.root, "cpu")
        cuda = components.runtime(self.root, "cuda")
        cuda.parent.mkdir(parents=True)
        cuda.touch()
        self.assertEqual(components.audio_runtime(self.root), cuda)
        with patch.object(pipeline, "probe_runtime", return_value=Mock(stdout="True")) as probe:
            self.assertEqual(pipeline.detect_best_runtime(self.root), cuda)
            cpu.parent.mkdir(parents=True)
            cpu.touch()
            self.assertEqual(pipeline.detect_best_runtime(self.root, "cpu"), cpu)
            probe.return_value.stdout = "False"
            self.assertEqual(pipeline.detect_best_runtime(self.root), cpu)
            with self.assertRaisesRegex(pipeline.PipelineError, "CUDA unavailable"):
                pipeline.detect_best_runtime(self.root, "cuda")

    def test_generation_waits_for_cpu_and_resumes_once(self):
        from PySide6.QtWidgets import QApplication
        from karaoke_app.presentation.qt import generate
        from karaoke_app.presentation.qt.components import ComponentManager

        app = QApplication.instance() or QApplication([])
        jobs = Mock()
        jobs.service.cfg = config.AppConfig()
        page = generate.NewProjectPage(jobs, Mock(), Mock())
        service = Mock()
        audio = self.root / "song.wav"
        audio.touch()
        page.original.edit.setText(str(audio))
        with patch.object(generate, "ensure_tools", side_effect=[False, True]) as ensure:
            self.assertFalse(page.submit(service).started)
            service.start_pair.assert_not_called()
            page.submit(service)
            ensure.assert_called_with(page, (components.MEDIA, portable_runtime.CPU))
            service.start_pair.assert_called_once()
        manager = ComponentManager(page)
        _, state, button = manager.rows[-2]
        gpu, gpu_state, gpu_button = manager.rows[-1]
        self.assertIs(gpu, portable_runtime.CUDA)
        with patch("karaoke_app.presentation.qt.components.ensure_tools", return_value=False) as prompt:
            gpu_button.click()
            prompt.assert_called_once_with(manager, (gpu,), manual=True)
        self.assertEqual(gpu_state.text(), "Not installed")
        gpu.folder.mkdir(parents=True)
        (gpu.folder / "python.exe").touch()
        manager.refresh()
        self.assertEqual(gpu_button.text(), "Repair")
        from karaoke_app.presentation.qt.components import ensure_tools
        self.assertTrue(ensure_tools(page, (portable_runtime.CPU,)))
        self.assertTrue(button.isEnabled())
        portable_runtime.CPU.folder.mkdir(parents=True)
        (portable_runtime.CPU.folder / "python.exe").touch()
        manager.refresh()
        self.assertEqual(state.text(), "Installed")
        self.assertEqual(button.text(), "Repair")
        page.close()
        app.processEvents()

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
