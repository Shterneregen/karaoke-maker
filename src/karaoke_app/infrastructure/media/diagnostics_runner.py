"""Offline probe executed by the ML interpreter, never by the desktop process."""
import json
from pathlib import Path
import platform
import shutil
from importlib.metadata import version
import sys


def present(path):
    return isinstance(path, (str, Path)) and Path(path).is_file() and Path(path).stat().st_size > 0


def whisper_files(name):
    required = ("model.bin", "config.json", "tokenizer.json")
    if Path(name).is_dir():
        return [Path(name) / f for f in required]
    from faster_whisper.utils import _MODELS
    from huggingface_hub import try_to_load_from_cache

    repo = name if "/" in name else _MODELS.get(name)
    if not repo:
        raise ValueError("Unknown Whisper model. Check the name or local folder.")
    return [try_to_load_from_cache(repo, f) for f in required]


def demucs_files(name):
    import yaml
    from demucs.pretrained import REMOTE_ROOT, _parse_remote_files
    from torch.hub import get_dir

    catalog = _parse_remote_files(REMOTE_ROOT / "files.txt")
    bags = {p.stem: p for p in REMOTE_ROOT.glob("*.yaml")}
    if name in bags:
        signatures = yaml.safe_load(bags[name].read_text(encoding="utf-8"))["models"]
    elif name in catalog:
        signatures = [name]
    else:
        raise ValueError("Unknown Demucs model. Check the name.")
    return [Path(get_dir()) / "checkpoints" / Path(catalog[key]).name for key in signatures]


def alignment_files(language):
    from ctc_runner import language_bundle, russian_files
    from torch.hub import get_dir

    if language == "ru":
        from huggingface_hub import try_to_load_from_cache
        from safetensors.torch import load_file
        from transformers import Wav2Vec2Config, Wav2Vec2ForCTC
        return [try_to_load_from_cache(repo, name, revision=revision)
                for repo, name, revision in russian_files()]
    return [Path(get_dir()) / "checkpoints" / Path(language_bundle(language)._path).name]


def error_text(exc):
    return f"{type(exc).__name__} {exc}".strip().splitlines()[0][:240]


def inspect_runtime(whisper, demucs, languages, cpu, portable=False):
    result = dict(python=platform.python_version(), packages={}, errors={}, models={}, cuda=False)
    modules = ["torch", "torchaudio", "demucs.separate", "faster_whisper", "ctranslate2"]
    if cpu:
        modules.append("librosa")
        if not portable:
            modules.append("yt_dlp")
    for module in modules:
        try:
            package = __import__(module)
            result["packages"][module] = getattr(package, "__version__", "installed")
            if module == "yt_dlp":
                result["javascript"] = shutil.which("deno") or shutil.which("node")
                result["packages"][module] = version("yt-dlp")
        except Exception as exc:
            result["errors"][module] = error_text(exc)
    try:
        import torch
        result["cuda_build"] = torch.version.cuda
        result["cuda"] = torch.cuda.is_available()
        if result["cuda"]:
            result["gpu"] = torch.cuda.get_device_name(0)
    except Exception as exc:
        result["errors"]["cuda"] = error_text(exc)
    for device in (["cpu", "cuda"] if result["cuda"] else ["cpu"]):
        try:
            import ctranslate2
            result[device + "_types"] = sorted(ctranslate2.get_supported_compute_types(device))
        except Exception as exc:
            result["errors"][device + "_types"] = error_text(exc)

    checks = [("Whisper", whisper_files, whisper), ("Demucs", demucs_files, demucs)]
    checks.extend((lang, alignment_files, lang) for lang in languages)
    for key, locate, name in checks:
        try:
            files = locate(name)
            result["models"][key] = dict(found=sum(present(p) for p in files), total=len(files))
        except Exception as exc:
            result["models"][key] = dict(error=error_text(exc))
    return result


if __name__ == "__main__":
    mode = sys.argv[3]
    print(json.dumps(inspect_runtime(sys.argv[1], sys.argv[2], sys.argv[4:],
                                     mode.endswith("cpu") or mode == "portable-cuda", mode.startswith("portable-"))))
