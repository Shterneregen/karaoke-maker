"""Bounded offline checks for the programs used by KaraokeMaker."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from time import monotonic

from karaoke_app.infrastructure import components
from karaoke_app.infrastructure.storage import model_environment
from .generation_job import stop_process_tree
from .pipeline import get_app_dir


def _run(command, stop, timeout):
    if stop.is_set():
        raise InterruptedError("Check stopped.")
    env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", PYTHONIOENCODING="utf-8")
    if len(command) > 2 and Path(command[2]).name == "diagnostics_runner.py":
        env.update(model_environment())
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                          stdin=subprocess.DEVNULL, env=env) as process:
        deadline = monotonic() + timeout
        while True:
            try:
                output, error = process.communicate(timeout=.25)
                break
            except subprocess.TimeoutExpired:
                if stop.is_set() or monotonic() >= deadline:
                    stop_process_tree(process)
                    raise TimeoutError(f"Check exceeded {timeout} seconds or was stopped.")
        if process.returncode:
            detail = error.decode("utf-8", "replace").strip().splitlines()
            raise ValueError(detail[-1][:240] if detail else f"Process exited with code {process.returncode}.")
        return output.decode("utf-8", "replace")


def check_tool(name, stop):
    path = shutil.which(components.media_tool(name))
    if not path:
        if components.config.PORTABLE:
            raise ValueError("Select Install media tools in Settings.")
        raise ValueError(f"Install {name} and add its folder to PATH.")
    version = _run([path, "-version"], stop, 8).split()
    if len(version) < 3 or version[:2] != [name, "version"]:
        raise ValueError(f"Unexpected version output from {path}.")
    if name == "ffmpeg":
        missing = []
        for option, required in [("-filters", ["ass"]), ("-encoders", ["libx264", "aac"])]:
            listing = _run([path, "-hide_banner", option], stop, 8)
            names = {fields[1] for line in listing.splitlines() if len(fields := line.split()) > 1}
            missing.extend(key for key in required if key not in names)
        if missing:
            raise ValueError(f"Install a full FFmpeg build. Missing {', '.join(missing)} in {path}.")
    return f"{version[2]}   |   {path}"


def check_runtime(kind, options, stop):
    python = components.runtime(get_app_dir(), kind)
    if not python.is_file():
        return None
    script = Path(__file__).with_name("diagnostics_runner.py")
    mode = "portable-cpu" if components.config.PORTABLE and kind == "cpu" else kind
    output = _run([python, "-B", script, options.whisper, options.demucs, mode, *options.languages], stop, 90)
    try:
        data = json.loads(output.strip().splitlines()[-1])
        if (not isinstance(data, dict) or not isinstance(data.get("python"), str)
                or not isinstance(data.get("cuda"), bool)
                or not all(isinstance(data.get(key), dict) for key in ("errors", "packages", "models"))):
            raise ValueError
        return data
    except (ValueError, IndexError) as exc:
        raise ValueError(f"Invalid diagnostics response from {python}.") from exc
