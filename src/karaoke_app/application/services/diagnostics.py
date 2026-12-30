"""Interpret tool, runtime and model checks for one settings snapshot."""
from dataclasses import dataclass
from threading import Event

from karaoke_app.core import config
from karaoke_app.infrastructure.components import YOUTUBE, YTDLP
from karaoke_app.infrastructure import youtube_tools
from karaoke_app.infrastructure.media.diagnostics import check_runtime, check_tool
from karaoke_app.infrastructure.media.pipeline import CTC_LANGUAGES, preferred_runtime


@dataclass(frozen=True)
class DiagnosticOptions:
    whisper: str
    demucs: str
    language: str
    alignment: str
    device: str
    compute: str

    @property
    def languages(self):
        if self.alignment == "Whisper":
            return ()
        if self.language == "auto":
            return CTC_LANGUAGES
        return (self.language,) if self.language in CTC_LANGUAGES else ()


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    detail: str


class Diagnostics:
    def __init__(self, pool, options):
        self.options = options
        self.stop = Event()
        self.tasks = {name: pool.submit(check_tool, name, self.stop) for name in ("ffmpeg", "ffprobe")}
        for kind in ("cpu", "cuda"):
            self.tasks[kind] = pool.submit(check_runtime, kind, options, self.stop)

    def pending(self):
        return [name for name, task in self.tasks.items() if not task.done()]

    def close(self):
        self.stop.set()
        for task in self.tasks.values():
            task.cancel()

    def results(self):
        rows = []
        runtimes = {}
        for name, task in self.tasks.items():
            label = {"ffmpeg": "FFmpeg", "ffprobe": "FFprobe"}.get(name, name.upper() + " runtime")
            try:
                result = task.result()
            except Exception as exc:
                rows.append(Check(label, "Error", str(exc)))
                continue
            if name in ("ffmpeg", "ffprobe"):
                rows.append(Check(label, "OK", result))
            elif result is None:
                hint = f"Run create_runtime_{name}.bat to install."
                if config.PORTABLE:
                    hint = ("Install CPU processing in Settings > Components." if name == "cpu"
                            else "Optional NVIDIA acceleration is available in Settings > Components.")
                rows.append(Check(label, "Optional" if name == "cuda" else "Missing", hint))
            else:
                runtimes[name] = result
                rows.extend(runtime_checks(label, name, result))
        if config.PORTABLE:
            if "cuda" in runtimes and "cpu" not in runtimes:
                rows = [Check(r.name, "Optional", "CUDA processing includes CPU audio tools.")
                        if r.name == "CPU runtime" and r.status == "Missing" else r for r in rows]
            for package in YOUTUBE:
                if package is YTDLP and youtube_tools.updated():
                    rows.append(Check("yt-dlp", "OK", "App update installed"))
                    continue
                ready = package.ready()
                rows.append(Check(package.title, "OK" if ready else "Missing",
                                  "Installed" if ready else "Install in Settings > Components."))
        return rows + generation_checks(self.options, runtimes)


def runtime_checks(label, kind, data):
    packages = data["packages"]
    errors = data["errors"]
    components = ["torch", "torchaudio", "demucs.separate", "faster_whisper", "ctranslate2"]
    if config.PORTABLE:
        components.append("librosa")
    failed = [f"{key} ({errors[key]})" for key in components if key in errors]
    details = [f"Python {data['python']}"] + [
        f"{key.split('.')[0]} {packages[key]}" for key in components if key in packages]
    if failed:
        hint = "Check your portable runtime. " if config.PORTABLE else f"Repair with create_runtime_{kind}.bat. "
        details.append(hint + ", ".join(failed))
    yield Check(label, "Error" if failed else "OK", "   |   ".join(details))
    if kind == "cpu" and not config.PORTABLE:
        packages = dict(packages)
        if youtube_tools.updated():
            packages["yt_dlp"] = "app update"
        missing = [key for key in ("yt_dlp", "librosa") if key not in packages]
        yield Check("YouTube / sync", "Missing" if missing else "OK",
                    f"Install requirements_instrumental.txt in CPU. Missing {', '.join(missing)}."
                    if missing else f"yt-dlp {packages['yt_dlp']} | librosa {packages['librosa']} | "
                    f"JavaScript: {data.get('javascript') or 'Install Deno or Node.js for full YouTube support.'}")
    if kind == "cuda" or data["cuda"]:
        if data["cuda"]:
            detail = f"{data.get('gpu', 'GPU')}   |   CUDA {data.get('cuda_build')}"
            yield Check("GPU", "OK", detail)
        else:
            reason = errors.get("cuda") or ("Check the NVIDIA driver." if data.get("cuda_build")
                                             else "Install a CUDA build of PyTorch.")
            yield Check("GPU", "Unavailable", reason)


def generation_checks(options, runtimes):
    use_gpu = runtimes.get("cuda", {}).get("cuda", False) and options.device != "cpu"
    kind = preferred_runtime(use_gpu, "cpu" in runtimes)
    if kind is None and config.PORTABLE and "cuda" in runtimes:
        kind = "cuda"
    data = runtimes.get(kind)
    if not data:
        return [Check("Generation", "Error", "No usable runtime. Install or repair the CPU runtime.")]
    automatic = options.device == "auto"
    device = ("cuda" if data["cuda"] else "cpu") if automatic else options.device
    compute = "int8" if automatic and device == "cpu" else options.compute
    detail = f"{kind.upper()} runtime   |   {device} / {compute}"
    supported = data.get(device + "_types", [])
    if device == "cuda" and not data["cuda"]:
        problem = "CUDA unavailable. Choose Auto or repair CUDA."
    elif device not in ("cpu", "cuda"):
        problem = "Choose auto, cpu or cuda."
    elif not supported:
        problem = data["errors"].get(device + "_types", "Cannot verify CTranslate2 compute types.")
    elif compute not in supported and compute not in ("auto", "default"):
        problem = "Choose a supported compute type. " + ", ".join(supported)
    elif any(key in data["errors"] for key in ("torch", "torchaudio", "demucs.separate", "faster_whisper")):
        problem = "Repair runtime dependencies."
    else:
        problem = ""
    rows = [Check("Generation", "Error" if problem else "OK", detail + ("   |   " + problem if problem else ""))]
    models = [("Whisper", options.whisper), ("Demucs", options.demucs)]
    models.extend((lang, lang.upper()) for lang in options.languages)
    for key, name in models:
        label = key if key in ("Whisper", "Demucs") else "Alignment"
        model = data["models"].get(key, {})
        if not model.get("total"):
            rows.append(Check(label, "Error", name + "   |   " + model.get("error", "Could not check model.")))
        elif model["found"] == model["total"]:
            rows.append(Check(label, "Cached", name))
        else:
            rows.append(Check(label, "Not cached", f"{name}   |   {model['found']}/{model['total']} files cached"))
    if not options.languages:
        rows.append(Check("Alignment", "Info", "Whisper selected." if options.alignment == "Whisper"
                          else f"Using Whisper fallback for {options.language}."))
    return rows
