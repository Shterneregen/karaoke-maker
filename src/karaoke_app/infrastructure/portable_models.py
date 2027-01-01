"""Prepare pinned Torch and Hugging Face snapshots without loading an ML runtime."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from . import components, network, storage


def safe_path(root, relative):
    path = root / relative
    if not path.is_relative_to(root) or path.resolve() != path:
        raise ValueError(f"Unsafe model path: {path}")
    for parent in (path, *path.parents):
        if parent == root:
            break
        if parent.exists() and storage.linked(parent):
            raise ValueError(f"Linked model file: {parent}")
    return path


@dataclass(frozen=True)
class Model:
    family: str
    name: str
    files: tuple

    @property
    def title(self):
        return f"{self.family} / {self.name}"

    @property
    def size(self):
        return sum(file.size for file in self.files)

    def paths(self, root):
        for file in self.files:
            part = f".downloads/{self.family}-{self.name}/{file.sha256}"
            yield file, safe_path(root, file.title), safe_path(root, part)

    def shared_files(self):
        torch, hub = storage.model_roots(shared=True)
        for file in self.files:
            path = Path(file.title)
            yield (torch / path.name if file.title.startswith("torch/") else
                   hub / path.relative_to("huggingface/hub"))

    def shared_available(self):
        try:
            return all(path.is_file() and path.stat().st_size == file.size
                       for path, file in zip(self.shared_files(), self.files))
        except OSError:
            return False

    def reference(self, root):
        if self.family == "Whisper":
            snapshot = Path(self.files[0].title).parent
            return safe_path(root, snapshot.parent.parent / "refs/main"), snapshot.name
        return None

    def inspect(self, root):
        if not root.exists():
            return False, 0, 0
        storage.verify_root(root)
        used = saved = 0
        ready = True
        for file, target, part in self.paths(root):
            size = target.stat().st_size if target.is_file() else 0
            used += size
            ready &= size == file.size
            if part.is_file():
                saved += part.stat().st_size
        ref = self.reference(root)
        if ref:
            ready &= ref[0].is_file() and ref[0].stat().st_size == 40 and ref[0].read_bytes() == ref[1].encode()
        return ready, used, saved

    def remove(self):
        root = storage.prepare_manager_root()
        paths = list(self.paths(root))
        ref = self.reference(root)
        if ref and ref[0].is_file() and ref[0].stat().st_size == 40 and ref[0].read_bytes() == ref[1].encode():
            ref[0].unlink()
        for _, target, part in paths:
            target.unlink(missing_ok=True)
            part.unlink(missing_ok=True)

    def install(self, progress, cancelled, status):
        def check():
            if cancelled():
                raise InterruptedError("Model download cancelled.")

        root = storage.prepare_manager_root(create=True)
        done = 0
        for (file, target, part), shared in zip(self.paths(root), self.shared_files()):
            check()
            status(f"Checking {target.name}")
            if not matches(target, file, check):
                part.parent.mkdir(parents=True, exist_ok=True)
                if part.exists() and part.stat().st_nlink != 1:
                    raise ValueError("Unsafe model download file.")
                saved = part.stat().st_size if part.is_file() else 0
                if shutil.disk_usage(root).free < file.size - saved:
                    raise OSError(f"Not enough space for {target.name}.")
                if saved < file.size:
                    if matches(shared, file, check):
                        status(f"Copying {target.name} from the shared cache")
                        with shared.open("rb") as src, part.open("wb") as out:
                            while block := src.read(1024 * 1024):
                                check()
                                out.write(block)
                                progress(done + out.tell())
                status(f"Preparing {target.name}")
                components.download(file, part, lambda count: progress(done + count), check)
                check()
                target.parent.mkdir(parents=True, exist_ok=True)
                part.replace(target)
            else:
                part.unlink(missing_ok=True)
            done += file.size
            progress(done)
        check()
        ref = self.reference(root)
        if ref:
            path, revision = ref
            path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=path.parent, delete=False) as out:
                temp = Path(out.name)
                out.write(revision.encode())
            try:
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)


def matches(path, file, check):
    if not path.is_file() or path.stat().st_size != file.size:
        return False
    digest = hashlib.sha256()
    with path.open("rb") as src:
        while block := src.read(1024 * 1024):
            check()
            digest.update(block)
    return digest.hexdigest() == file.sha256


def asset(url, size, digest):
    source = urlsplit(url)
    if source.scheme != "https":
        raise ValueError("Invalid model URL.")
    if source.hostname == "huggingface.co":
        owner, repo, action, revision, filename = source.path.strip("/").split("/")
        if action != "resolve" or len(revision) != 40:
            raise ValueError("Expected a pinned model revision.")
        name = f"huggingface/hub/models--{owner}--{repo}/snapshots/{revision}/{filename}"
    elif source.hostname in ("download.pytorch.org", "dl.fbaipublicfiles.com"):
        name = "torch/hub/checkpoints/" + Path(source.path).name
    else:
        raise ValueError("Unknown model provider.")
    return components.Package(name, url, size, digest, (), service=network.MODELS)


def catalog():
    data = json.loads(Path(__file__).with_name("portable-models.json").read_bytes())
    return [Model(family, name, tuple(asset(*entry) for entry in files))
            for family, models in data.items() for name, files in models.items()]


def model_key(command):
    # Torch workers can initiate their own downloads independently of HF_HUB_OFFLINE.
    if command[1:3] == ["-m", "demucs"]:
        family, name = "Demucs", command[command.index("--name") + 1]
    elif Path(command[1]).name == "fw_runner.py":
        family, name = "Whisper", command[command.index("--model") + 1]
        if name == "large":
            name = "large-v3"
    else:
        family, name = "Alignment", command[5]
    return family, name


def prepare_worker(command, checkpoint, log):
    """Fetch pinned weights in the desktop process. Workers need no proxy secrets."""
    family, name = model_key(command)
    if family == "Whisper" and Path(name).is_dir():
        return {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    model = next((item for item in catalog() if (item.family, item.name) == (family, name)), None)
    if model is None:
        raise ValueError(f"{family} / {name} is outside the proxy download catalog. "
                         "Choose a model in Settings > Models.")
    root = storage.prepare_manager_root(create=True)

    def cancelled():
        checkpoint()
        return False

    if not model.inspect(root)[0]:
        model.install(lambda count: checkpoint(), cancelled, log)
    require_model(root, command)
    return storage.cache_environment(root, offline=True)


def require_model(root, command):
    family, name = model_key(command)
    for model in catalog():
        if (family, name) == (model.family, model.name) and model.inspect(root)[0]:
            return
    raise ValueError(f"Offline model unavailable: {family} / {name}. "
                     "Open Settings > Models to download it or disable offline mode.")
