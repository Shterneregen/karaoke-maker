"""Rebuild project timings without modifying the source project."""
import json
from pathlib import Path
import re
import shutil

from karaoke_app.core.config import AppConfig
from karaoke_app.infrastructure.transcript import read_project, project_data
from karaoke_app.core.segments import retime_word, segmented
from karaoke_app.infrastructure.projects import link_version
from karaoke_app.core.helpers import build_lrc, ensure_dir, read_json, transcript_to_lines, write_json
from .generation_job import checkpoint, staging
from .instrumental import copy_maps, reference_audio, remap, _valid
from .pipeline import (
    LogFn, PipelineError, _detect_device, detect_best_runtime, get_app_dir, publish_project,
    separate_stems, time_lyrics,
)


def find_reference(words_path: Path) -> Path | None:
    root = words_path.parent.parent
    vocals = next((root / "stems").rglob("vocals.wav"), None)
    if vocals:
        return vocals
    data = read_json(words_path)
    original = data.get("audio", {}).get("original")
    if original and (root / Path(original).name).is_file():
        return root / Path(original).name
    video_id = data.get("reference_id")
    report = root / "alignment/alignment_report.json"
    if not video_id and report.is_file():
        video_id = read_json(report).get("reference_id")
    if isinstance(video_id, str) and re.fullmatch(r"[a-zA-Z0-9_-]{11}", video_id):
        cache = get_app_dir() / "downloads/youtube" / video_id
        if (cache / "audio.wav").is_file():
            return cache / "audio.wav"
    return None


def recalculate(words_path: Path, cfg: AppConfig, log: LogFn, reference: Path | None = None) -> Path:
    words_path = words_path.resolve()
    root = words_path.parent.parent
    data = read_project(words_path)
    text = "\n".join(line["text"] for line in data.get("lines", []))
    if not text.strip():
        raise PipelineError("Open a karaoke.words.json project with lyrics first.")
    backing = reference_audio(root, data)
    reference = reference or find_reference(words_path)
    if not reference or not reference.is_file():
        raise PipelineError("Select the original recording with vocals.")
    if reference.samefile(backing):
        raise PipelineError("The reference must contain vocals. Select the original song.")

    output = ensure_dir(cfg.output_dir).resolve()
    python = detect_best_runtime(get_app_dir(), cfg.device)
    device, compute = _detect_device(cfg, python, log)
    with staging(output, ".retime-", log) as work:
        temp = Path(work)
        project = temp / "project"
        stems = ensure_dir(project / "stems")
        transcript = ensure_dir(project / "transcript")
        vocals = reference
        if reference.name.lower() != "vocals.wav":
            manifest = reference.with_name("metadata.json")
            if manifest.is_file() and reference.parent.parent == get_app_dir() / "downloads/youtube":
                if not _valid(reference, read_json(manifest).get("wav_sha256")):
                    raise PipelineError("Cached audio is damaged. Select a different recording.")
            log("Separating the original vocals...")
            vocals, _ = separate_stems(reference, ensure_dir(temp / "separated"), python, cfg.demucs_model, log, device)
        log("Recalculating word timings...")
        language = data.get("language") or cfg.language
        if language == "en" and cfg.language in ("auto", "ru"):
            # Older projects could store the default English setting for Russian lyrics.
            language = cfg.language
        result = time_lyrics(vocals, text, language, transcript / "vocals.json", cfg, python, device, compute, log)
        lines = result["segments"]
        if [line["text"] for line in lines] != [line["text"] for line in data["lines"]]:
            raise PipelineError("Alignment did not preserve the lyrics. The original project is unchanged.")

        # Always start with original vocal timings. Apply each saved map exactly once.
        alignment = root / "alignment"
        copy_maps(alignment, project / "alignment")
        maps = []
        while (alignment / "time_mapping.json").is_file():
            maps.append(alignment)
            alignment = alignment / "previous"
        for folder in reversed(maps):
            log("Applying saved instrumental timing map...")
            points = json.loads((folder / "time_mapping.json").read_bytes())
            duration = read_json(folder / "alignment_report.json")["instrumental_seconds"]
            remap(lines, points, duration)

        checkpoint()
        shutil.copyfile(vocals, stems / "vocals.wav")
        checkpoint()
        shutil.copyfile(backing, stems / "instrumental.wav")
        for old, new in zip(data["lines"], lines):
            for i, target in enumerate(new.get("words", [])):
                if (i < len(old["words"]) and old["words"][i]["word"] == target["word"]
                        and target["start"] < target["end"]):
                    source = old["words"][i]
                    target["syllables"] = retime_word(source, target["start"], target["end"])["syllables"]
                new["words"][i] = segmented(target)
        data.update(lines=lines, language=result["language"], alignment_method=result["alignment_method"],
                    audio={"instrumental": "stems/instrumental.wav", "vocals": "stems/vocals.wav"})
        write_json(transcript / "karaoke.words.json", project_data(data))
        (transcript / "karaoke.lrc").write_text(build_lrc(transcript_to_lines(result)), encoding="utf-8")
        base = re.sub(r" - Retimed(?: \(\d+\))?$", "", root.name)
        link_version(project, words_path, "Retimed")
        return publish_project(project, output, base + " - Retimed")
