"""Install the Windows x64 processing interpreter and locked CPU wheels offline after download."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.parse import unquote, urlsplit

from karaoke_app.core import config
from .components import Package, download

PYTHON = Package(
    "Python 3.11.18",
    "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/"
    "cpython-3.11.18%2B20261215-x86_64-pc-windows-msvc-install_only_stripped.tar.gz",
    25522169, "6d08094757f2f7a0dc7bd6f64bdbd4cab2210c4ba203344cd496b1d506c0379e", (),
)


def locked_wheels():
    records = json.loads(Path(__file__).with_name("cpu-windows-x64.json").read_bytes())
    for item in records:
        url = urlsplit(item["url"])
        name = unquote(url.path.split("/")[-1])
        if (url.scheme != "https" or url.hostname not in {"files.pythonhosted.org", "download-r2.pytorch.org"}
                or Path(name).name != name or not name.endswith(".whl")):
            raise ValueError("Invalid CPU wheel manifest.")
        yield Package(name, item["url"], item["size"], item["sha256"], (name,))


def unpack_python(archive, directory, check):
    with tarfile.open(archive, "r:gz") as source:
        for member in source:
            check()
            dest = directory / member.name
            if (not member.isfile() or not member.name.startswith("python/")
                    or not dest.resolve().is_relative_to(directory / "python")):
                raise ValueError("Unexpected file in the Python archive.")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with source.extractfile(member) as src, dest.open("xb") as out:
                shutil.copyfileobj(src, out)


def run_python(directory, args, check):
    python = directory / "python/python.exe"
    env = dict(os.environ, HF_HUB_OFFLINE="1", PIP_CONFIG_FILE=os.devnull)
    with subprocess.Popen([python, "-I", "-B", *args], cwd=directory, env=env,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
        deadline = monotonic() + 600
        try:
            while True:
                check()
                if monotonic() > deadline:
                    raise TimeoutError("CPU installation timed out.")
                try:
                    output, _ = proc.communicate(timeout=.25)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        if proc.returncode:
            raise RuntimeError("CPU setup failed. " + output.decode(errors="replace")[-600:])


class CpuRuntime:
    title = "CPU processing · Python 3.11.18 / PyTorch 2.7.1"
    wheels = tuple(locked_wheels())
    size = PYTHON.size + sum(w.size for w in wheels)
    required_space = 3 * 1024**3

    @property
    def folder(self):
        return config.APP_DIR / "runtimes/cpu"

    def ready(self):
        return (self.folder / "python.exe").is_file()

    def install(self, progress, cancelled, status):
        def check():
            if cancelled():
                raise InterruptedError("CPU installation cancelled.")

        check()
        if self.ready():
            return
        target = self.folder
        if target.exists():
            raise ValueError(f"Move the incomplete runtime aside and retry. Folder: {target}")
        target.parent.mkdir(exist_ok=True)
        if shutil.disk_usage(target.parent).free < self.required_space:
            raise OSError("CPU installation requires 3 GiB of free space.")
        with TemporaryDirectory(dir=target.parent, prefix=".cpu-") as tmp:
            directory = Path(tmp).resolve()
            archive = directory / "python.tar.gz"
            status("Downloading Python 3.11.18")
            download(PYTHON, archive, progress, check)
            status("Unpacking Python")
            unpack_python(archive, directory, check)
            done = PYTHON.size
            files = []
            for index, wheel in enumerate(self.wheels, 1):
                status(f"Downloading {index}/{len(self.wheels)} · {wheel.title.split('-')[0]}")
                download(wheel, directory / wheel.title, lambda count: progress(done + count), check)
                files.append(wheel.title)
                done += wheel.size
            status("Installing verified CPU packages")
            pip = ["-m", "pip", "--isolated", "--disable-pip-version-check"]
            run_python(directory, [*pip, "install", "--no-index", "--no-deps", "--no-cache-dir",
                                   "--no-compile", "--no-warn-script-location", *files], check)
            status("Checking dependencies and CPU inference")
            run_python(directory, [*pip, "check"], check)
            run_python(directory, ["-c", "import torch, torchaudio, demucs.separate, faster_whisper, "
                                  "librosa, transformers, soundfile; "
                                  "from transformers import Wav2Vec2ForCTC; "
                                  "assert torch.ones(1).item() == 1 and torch.version.cuda is None"], check)
            check()
            (directory / "python").rename(target)


CPU = CpuRuntime()
