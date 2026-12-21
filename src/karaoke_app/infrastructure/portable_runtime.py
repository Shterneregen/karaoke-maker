"""Install isolated Windows x64 processing runtimes from verified wheels."""
import ctypes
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
from .components import Package, cache_folder, check_folder, check_target, disk_usage, download, publish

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


def cuda_wheels():
    # Only the two PyTorch binaries differ from the CPU lock for Windows.
    replacements = {
        "torch": (3273066072, "138c66dcd0ed2f07aafba3ed8b7958e2bed893694990e0b4b55b6b2b4a336aa6"),
        "torchaudio": (4660477, "37a42de8c0f601dc0bc7dcccc4049644ef5adcf45920dd5813c339121e5b5a8c"),
    }
    for wheel in locked_wheels():
        name = wheel.title.split("-")[0]
        if name not in replacements:
            yield wheel
            continue
        size, digest = replacements.pop(name)
        filename = f"{name}-2.7.1+cu128-cp311-cp311-win_amd64.whl"
        url = "https://download-r2.pytorch.org/whl/cu128/" + filename.replace("+", "%2B")
        yield Package(filename, url, size, digest, (filename,))
    if replacements:
        raise ValueError("Incomplete PyTorch wheel manifest.")


def check_cuda_driver():
    """Check the system driver before starting a multi-gigabyte download."""
    try:
        driver = ctypes.WinDLL("nvcuda.dll", winmode=0x800)  # LOAD_LIBRARY_SEARCH_SYSTEM32
        version, count = ctypes.c_int(), ctypes.c_int()
        if (driver.cuInit(0) or driver.cuDriverGetVersion(ctypes.byref(version))
                or version.value < 12000 or driver.cuDeviceGetCount(ctypes.byref(count)) or count.value < 1):
            raise OSError("CUDA driver unavailable")
    except (AttributeError, OSError) as exc:
        raise RuntimeError("CUDA requires an NVIDIA GPU and a compatible driver. "
                           "Update the NVIDIA driver or install CPU processing.") from exc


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
                    raise TimeoutError("Runtime installation timed out.")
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
            raise RuntimeError("Runtime setup failed. " + output.decode(errors="replace")[-600:])


class ProcessingRuntime:
    def __init__(self, kind, label, wheels, space_gib):
        self.kind = kind
        self.title = label + " · Python 3.11.18 / PyTorch 2.7.1"
        self.wheels = tuple(wheels)
        self.size = PYTHON.size + sum(w.size for w in self.wheels)
        self.required_space = space_gib * 1024**3

    @property
    def folder(self):
        return config.APP_DIR / "runtimes" / self.kind

    def ready(self):
        return (self.folder / "python.exe").is_file()

    def install(self, progress, cancelled, status, *, repair=False):
        def check():
            if cancelled():
                raise InterruptedError("Runtime installation cancelled.")

        check()
        if self.ready() and not repair:
            return
        target = self.folder
        check_target(self)
        cache = cache_folder(self)
        check_folder(cache)
        if self.kind == "cuda":
            status("Checking NVIDIA driver")
            check_cuda_driver()
        target.parent.mkdir(exist_ok=True)
        if shutil.disk_usage(target.parent).free < self.required_space - min(self.size, disk_usage(cache)):
            raise OSError(f"{self.kind.upper()} installation requires {self.required_space // 1024**3} GiB free.")
        cache.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target.parent, prefix=f".{self.kind}-") as tmp:
            directory = Path(tmp).resolve()
            archive = cache / PYTHON.sha256
            status("Downloading Python 3.11.18")
            download(PYTHON, archive, progress, check)
            status("Unpacking Python")
            unpack_python(archive, directory, check)
            done = PYTHON.size
            files = []
            for index, wheel in enumerate(self.wheels, 1):
                status(f"Downloading {index}/{len(self.wheels)} · {wheel.title.split('-')[0]}")
                download(wheel, cache / wheel.title, lambda count: progress(done + count), check)
                files.append(str(cache / wheel.title))
                done += wheel.size
            status(f"Installing verified {self.kind.upper()} packages")
            pip = ["-m", "pip", "--isolated", "--disable-pip-version-check"]
            run_python(directory, [*pip, "install", "--no-index", "--no-deps", "--no-cache-dir",
                                   "--no-compile", "--no-warn-script-location", *files], check)
            status(f"Checking dependencies and {self.kind.upper()} inference")
            run_python(directory, [*pip, "check"], check)
            probe = ("import ctranslate2; "
                     "assert torch.cuda.is_available(), 'CUDA device unavailable'; "
                     "assert ctranslate2.get_supported_compute_types('cuda'), 'No GPU compute types'; "
                     "x = torch.ones((16,16), device='cuda'); assert (x @ x)[0,0].item() == 16; "
                     "assert torch.backends.cudnn.is_available(), 'cuDNN unavailable'"
                     if self.kind == "cuda" else
                     "assert torch.ones(1).item() == 1 and torch.version.cuda is None")
            run_python(directory, ["-c", "import torch, torchaudio, demucs.separate, faster_whisper, "
                                  "librosa, transformers, soundfile; "
                                  "from transformers import Wav2Vec2ForCTC; " + probe], check)
            check()
            publish(self, directory / "python", repair)


CPU = ProcessingRuntime("cpu", "CPU processing", locked_wheels(), 3)
CUDA = ProcessingRuntime("cuda", "NVIDIA CUDA 12.8", cuda_wheels(), 12)
