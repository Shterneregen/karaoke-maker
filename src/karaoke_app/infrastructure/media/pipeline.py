from __future__ import annotations

import os
import json
import math
from difflib import SequenceMatcher
from bisect import bisect_right
from itertools import accumulate
import shutil
import wave
import subprocess
from pathlib import Path
from typing import Any, Callable, Iterable

from karaoke_app.infrastructure import components, network
from karaoke_app.core.config import AppConfig
from karaoke_app.core.confidence import valid_score
from karaoke_app.infrastructure.transcript import project_data
from karaoke_app.core.helpers import build_lrc, ensure_dir, sanitize_name, transcript_to_lines, write_json, read_json
from karaoke_app.infrastructure.llm.llm_helper import cleanup_transcript_with_llm

from .generation_job import (
    GenerationCancelled, checkpoint, job_model_environment, media_process, probe_runtime, publish,
    scratch_directory, staging,
)

LogFn = Callable[[str], None]
CTC_LANGUAGES = ("ru", "en", "de", "es", "fr", "it")


class PipelineError(RuntimeError):
    """A karaoke processing step failed."""

    pass


AUDIO_EXTS = {'.mp3', '.wav', '.flac', '.m4a', '.aac', '.ogg'}


def _run(cmd: list[str], log: LogFn, cwd: str | None = None) -> None:
    """Run a command and stream its output and errors to the log."""

    cmd = [str(x) for x in cmd]
    if "yt_dlp" in cmd or Path(cmd[0]).name == "yt-dlp.exe":
        from .. import youtube_tools
        return youtube_tools.run(_run_process, cmd, log, cwd)
    return _run_process(cmd, log, cwd)


def _run_process(cmd, log, cwd):
    proxy_input = None
    if "yt_dlp" in cmd or Path(cmd[0]).name == "yt-dlp.exe":
        route = network.current()
        if route.enabled:
            # Keep proxy credentials out of argv, subprocess errors and temporary files.
            proxy_input = "--proxy " + route.url() + "\n"
            prefix = 3 if cmd[1:3] == ["-m", "yt_dlp"] else 1
            cmd = [*cmd[:prefix], "--config-locations", "-", *cmd[prefix:]]
    log('$ ' + ' '.join(cmd))
    env = os.environ.copy()
    if components.config.PORTABLE:
        # Demucs invokes ffmpeg and ffprobe itself.
        env["PATH"] = str(components.MEDIA.folder) + os.pathsep + env.get("PATH", "")
        if Path(cmd[0]) == components.runtime(get_app_dir(), "cuda"):
            # CTranslate2 dynamically loads the CUDA DLLs supplied by PyTorch.
            libs = Path(cmd[0]).parent / "Lib/site-packages/torch/lib"
            env["PATH"] = str(libs) + os.pathsep + env["PATH"]
        env["PYTHONNOUSERSITE"] = "1"
        env.pop("PYTHONHOME", None)
        env.pop("PYTHONPATH", None)
    if "demucs" in cmd or any(Path(arg).name in ("ctc_runner.py", "fw_runner.py") for arg in cmd):
        model_env = job_model_environment()
        from ..portable_models import prepare_worker, require_model
        try:
            if "KARAOKE_OFFLINE_MODELS" in model_env:
                require_model(Path(model_env["KARAOKE_OFFLINE_MODELS"]), cmd)
            elif network.current(network.MODELS).enabled:
                model_env = prepare_worker(cmd, checkpoint, log)
        except (ValueError, OSError) as exc:
            raise PipelineError(str(exc)) from exc
        env.update(model_env)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    with media_process(
        cmd,
        stdin=subprocess.PIPE if proxy_input else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="ignore",
        env=env,
        cwd=cwd,
    ) as process:
        if proxy_input:
            with process.stdin as stream:
                stream.write(proxy_input)
        assert process.stdout is not None
        for line in process.stdout:
            log(line.rstrip())
        code = process.wait()
    if code != 0:
        raise PipelineError(f"Command exited with code {code}: {' '.join(cmd)}")


def _detect_device(cfg: AppConfig, python_exe: str, log: LogFn) -> tuple[str, str]:
    """Select the device and compute type for faster-whisper.

    Probe the interpreter used by Demucs and faster-whisper
    to avoid detecting CUDA in a different environment.
    """

    if cfg.device != 'auto':
        return cfg.device, cfg.compute_type

    probe_code = (
        "import torch\n"
        "result='cpu'\n"
        "compute='int8'\n"
        "try:\n"
        "    if torch.cuda.is_available():\n"
        "        result='cuda'\n"
        "        compute='float16'\n"
        "except Exception:\n"
        "    pass\n"
        "print(result+','+compute)\n"
    )

    try:
        probe = probe_runtime(
            [python_exe, '-c', probe_code],
            text=True,
            encoding='utf-8',
            errors='ignore',
        )
        if probe.returncode != 0:
            log(f"CUDA probe stderr: {probe.stderr}")

        payload = probe.stdout.strip().split(',')
        if len(payload) == 2:
            detected_device, suggested_compute = payload
            if detected_device == 'cuda':
                return 'cuda', cfg.compute_type
            return 'cpu', suggested_compute
    except GenerationCancelled:
        raise
    except Exception as e:
        log(f'Could not check CUDA availability using {python_exe}: {e}')

    return 'cpu', 'int8'


def preferred_runtime(cuda_available: bool, cpu_installed: bool) -> str | None:
    if cuda_available:
        return "cuda"
    return "cpu" if cpu_installed else None


def detect_best_runtime(base_dir: Path, device="auto") -> Path:
    cuda_python = components.runtime(base_dir, "cuda")
    cpu_python = components.runtime(base_dir, "cpu")

    if device == "cpu" and cpu_python.is_file():
        return cpu_python

    def has_cuda(python_exe):
        try:
            r = probe_runtime(
                [str(python_exe), "-c", "import torch; print(torch.cuda.is_available())"],
                text=True
            )
            return "True" in r.stdout
        except GenerationCancelled:
            raise
        except Exception:
            return False

    selected = preferred_runtime(cuda_python.exists() and has_cuda(cuda_python), cpu_python.exists())
    if selected == "cuda":
        return cuda_python
    if device == "cuda":
        raise PipelineError("CUDA unavailable. Check the NVIDIA driver and CUDA runtime or select Auto.")
    if selected == "cpu":
        return cpu_python
    if components.config.PORTABLE and cuda_python.is_file():
        # A portable CUDA build can still run on CPU after moving the folder.
        return cuda_python

    raise PipelineError(f"Processing runtime missing. Expected {cuda_python} or {cpu_python}.")


def _find_first(base: Path, name: str) -> Path:
    """Search recursively for the first file with the given name."""

    matches = list(base.rglob(name))
    if not matches:
        raise PipelineError(f'File {name} not found in {base}')

    return matches[0]


def _chunk_segments(segments: list[dict[str, Any]], max_segments: int = 4) -> Iterable[list[dict[str, Any]]]:
    """Split segments into small batches for the LLM."""

    for i in range(0, len(segments), max_segments):
        yield segments[i:i + max_segments]


def _validate_cleanup(original: list[dict], cleaned: list[dict]) -> None:
    def check_timing(before: dict, after: dict) -> None:
        if not isinstance(after, dict) or any(
            key not in after or type(after[key]) not in (int, float) or after[key] != before[key]
            for key in ("start", "end")
        ):
            raise ValueError("LLM changed timestamps or order")

    if not isinstance(cleaned, list) or len(cleaned) != len(original):
        raise ValueError("LLM changed the segment count")
    for before, after in zip(original, cleaned):
        check_timing(before, after)
        text = after.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("LLM returned an empty segment")
        words = after.get("words", [])
        previous = before.get("words", [])
        if not isinstance(words, list) or len(words) != len(previous):
            raise ValueError("LLM changed the word count")
        for old, new in zip(previous, words):
            check_timing(old, new)
            if not isinstance(new.get("word"), str) or not new["word"].strip():
                raise ValueError("LLM returned an invalid word")
        if words:
            tokens = "".join(word["word"] for word in words)
            if "".join(text.split()) != "".join(tokens.split()):
                raise ValueError("LLM text does not match the timed words")
        elif len(text.split()) != len(before["text"].split()):
            raise ValueError("LLM changed the untimed word count")


def _cleanup_large_transcript(cfg: AppConfig, transcript: dict[str, Any], log: LogFn) -> dict[str, Any]:
    """
    Clean up the transcript in batches using the LLM.

    Only run this step when no lyrics file is available.
    """

    if not cfg.llm.enabled:
        return transcript

    segments = transcript.get("segments", [])
    if not segments:
        return transcript

    chunks = list(_chunk_segments(segments, max_segments=4))
    log(f"LLM cleanup: processing {len(chunks)} batches")

    cleaned_segments: list[dict[str, Any]] = []
    for i, chunk in enumerate(chunks):
        checkpoint()
        log(f"LLM chunk {i + 1}/{len(chunks)}")
        try:
            cleaned = cleanup_transcript_with_llm(cfg, {"segments": chunk, "language": transcript.get("language")})
            _validate_cleanup(chunk, cleaned["segments"])
            for original, revised in zip(chunk, cleaned["segments"]):
                for old, new in zip(original.get("words", []), revised.get("words", [])):
                    score = old.get("whisper_probability")
                    new.pop("ctc_score", None)
                    new.pop("whisper_probability", None)
                    if old["word"].strip() == new["word"].strip() and valid_score(score):
                        new["whisper_probability"] = score
            cleaned_segments.extend(cleaned["segments"])
        except Exception as e:
            # Keep the original batch if cleanup fails.
            log(f"LLM batch {i + 1} rejected, keeping original: {e}")
            cleaned_segments.extend(chunk)

    return {"segments": cleaned_segments, "language": transcript.get("language", cfg.language)}


def _line_words_with_even_timing(line_text: str, start: float, end: float) -> list[dict[str, Any]]:
    """Space the words evenly across the given interval."""

    words = [w for w in line_text.split() if w]
    if not words:
        return []

    duration = max(0.0, float(end) - float(start))
    step = duration / len(words)

    timed: list[dict[str, Any]] = []
    for i, token in enumerate(words):
        w_start = float(start) + step * i
        w_end = float(start) + step * (i + 1)
        timed.append({"word": token, "start": w_start, "end": w_end})

    return timed


def _timing_pairs_from_segments(segments: list[dict[str, Any]]) -> list[tuple[float, float]]:
    """Return segment start and end times, correcting invalid intervals."""

    pairs: list[tuple[float, float]] = []
    for seg in segments:
        start = float(seg.get("start", 0.0))
        end = float(seg.get("end", start))
        if end < start:
            end = start
        pairs.append((start, end))

    return pairs


def _segment_for_line_index(
        line_index: int,
        total_lines: int,
        whisper_segments: list[dict[str, Any]],
) -> tuple[float, float]:
    """Find the closest segment interval for a given lyric line.

    This keeps the text and timing of lines without words,
    such as lines containing only punctuation.
    """

    if not whisper_segments:
        start = float(line_index)
        return start, start + 1.0

    if total_lines <= 1:
        seg_idx = 0
    else:
        # Map the line index proportionally to a segment index.
        seg_idx = int(line_index * (len(whisper_segments) - 1) / (total_lines - 1))

    seg = whisper_segments[min(max(seg_idx, 0), len(whisper_segments) - 1)]
    start = float(seg.get("start", 0.0))
    end = float(seg.get("end", start))
    if end < start:
        end = start
    return start, end


def _flatten_whisper_words(segments: list[dict[str, Any]]) -> list[tuple[float, float]]:
    """Combine word timestamps from all Whisper segments into one timeline."""

    words: list[tuple[float, float]] = []
    for seg in segments:
        seg_start = float(seg.get("start", 0.0))
        seg_end = float(seg.get("end", seg_start))
        if seg_end < seg_start:
            seg_end = seg_start
        for w in seg.get("words", []):
            start = float(w.get("start", seg_start))
            end = float(w.get("end", start))
            if end < start:
                end = start
            words.append((start, end))

    return words


def _trim_silent_starts(lines: list[dict], vocals: Path) -> None:
    """Skip leading silence included in Whisper timestamps after long breaks."""
    try:
        with wave.open(str(vocals), "rb") as audio:
            if audio.getsampwidth() != 2:
                return
            step = max(1, audio.getframerate() // 50)
            previous = -10.0
            for line in lines:
                words = line["words"]
                if words and line["start"] - previous > 1:
                    first = words[0]
                    audio.setpos(int(first["start"] * audio.getframerate()))
                    while audio.tell() / audio.getframerate() < first["end"] - 0.06:
                        onset = audio.tell() / audio.getframerate()
                        samples = memoryview(audio.readframes(step)).cast("h")
                        if not samples:
                            break
                        # Ignore low-level bleed in the isolated 16-bit vocal track.
                        if sum(abs(v) for v in samples) / len(samples) > 400:
                            first["start"] = line["start"] = max(first["start"], onset)
                            break
                previous = line["end"]
    except (wave.Error, EOFError):
        # Non-PCM audio still has the original model timings.
        return


def _map_word_times(
    tokens: list[str], segments: list[dict], times: list[tuple[float, float]], log: LogFn
) -> list[dict]:
    """Align exact character runs for timing only, including split and joined words."""
    def normalize(word: str) -> str:
        return "".join(c for c in word.casefold() if c.isalnum()).replace("\u0451", "\u0435")

    observations = [w for seg in segments for w in seg.get("words", [])]
    source = [normalize(w.get("word", "")) for w in observations]
    target = [normalize(token) for token in tokens]
    # Give punctuation-only tokens a place without matching unrelated punctuation.
    target = [t or "!" for t in target]
    source = [s or "?" for s in source]
    src = list(accumulate(map(len, source), initial=0))
    dst = list(accumulate(map(len, target), initial=0))
    matcher = SequenceMatcher(None, "".join(target), "".join(source), autojunk=False)
    anchors = {0: 0, dst[-1]: src[-1]}
    ends = {}
    for a, b, size in matcher.get_matching_blocks():
        if size < 4:
            continue
        for offset in range(size + 1):
            ends.setdefault(a + offset, b + offset)
            anchors[a + offset] = b + offset
    log(f"Timing alignment: {len(anchors) - 2} internal character anchors")
    positions = sorted(anchors)

    def project(pos: int) -> float:
        if pos in anchors:
            return anchors[pos]
        i = bisect_right(positions, pos)
        left, right = positions[i - 1], positions[i]
        return anchors[left] + (pos - left) * (anchors[right] - anchors[left]) / (right - left)

    def timestamp(pos: float, end: bool) -> float:
        i = min(len(times) - 1, bisect_right(src, pos) - 1)
        if end and i and pos == src[i]:
            return times[i - 1][1]
        start, stop = times[i]
        return start + (stop - start) * (pos - src[i]) / (src[i + 1] - src[i])

    boundaries = [project(x) for x in dst]
    # If ASR omitted a word, share the neighboring interval instead of
    # assigning identical timestamps to consecutive words.
    i = 1
    while i < len(boundaries):
        if boundaries[i] <= boundaries[i - 1]:
            left = max(0, i - 2)
            right = i
            while right < len(tokens) and boundaries[right] <= boundaries[i - 1]:
                right += 1
            for j in range(left + 1, right):
                ratio = (dst[j] - dst[left]) / (dst[right] - dst[left])
                boundaries[j] = boundaries[left] + ratio * (boundaries[right] - boundaries[left])
            i = right
        i += 1
    result = []
    for token, normalized, a, b, edge in zip(tokens, target, boundaries, boundaries[1:], dst[1:]):
        # A transcription-only insertion separates the end of one word
        # from the start of the next, even at a shared lyric boundary.
        stop = ends.get(edge, b)
        stop = stop if a < stop <= b else b
        start, end = timestamp(a, False), timestamp(stop, True)
        if result:
            start = max(start, result[-1]["end"])
        word = dict(word=token, start=start, end=max(start + 0.06, end))
        # Only a complete one-to-one match owns the recognizer's probability.
        index = bisect_right(src, a) - 1
        if (0 <= index < len(source) and src[index] == a and src[index+1] == stop
                and normalized == source[index]):
            score = observations[index].get("whisper_probability")
            if valid_score(score):
                word["whisper_probability"] = score
        result.append(word)
    return result


def _strict_segments_from_lyrics(whisper_segments: list[dict[str, Any]], lyrics_text: str, log: LogFn) -> list[
    dict[str, Any]]:
    """
    Build segments from the supplied lyrics.

    Use the lyrics file as the sole source of text.
    Whisper supplies only the timing information.
    """

    # Keep lyric lines in their original order.
    # Preserve case, punctuation and special characters.
    raw_lines = [line.rstrip("\r") for line in lyrics_text.split("\n")]
    # Remove the empty entry caused by a trailing newline.
    # Keep the remaining lines intact until filtering.
    if raw_lines and raw_lines[-1] == "":
        raw_lines.pop()
    # Skip blank lines when assigning timestamps
    # so they do not consume intervals and create long gaps.
    lyric_lines = [line for line in raw_lines if line.strip()]
    if not lyric_lines:
        log("The lyrics file is empty. Using Whisper segments instead.")
        return whisper_segments

    line_word_tokens: list[list[str]] = [[w for w in line.split() if w] for line in lyric_lines]
    total_lyrics_words = sum(len(tokens) for tokens in line_word_tokens)

    whisper_words = _flatten_whisper_words(whisper_segments)
    if whisper_words and total_lyrics_words > 0:
        mapped_word_times = _map_word_times(
            [token for line in line_word_tokens for token in line], whisper_segments, whisper_words, log
        )

        strict_segments: list[dict[str, Any]] = []
        cursor = 0
        for line_index, (line, tokens) in enumerate(zip(lyric_lines, line_word_tokens)):
            # For lines without words, keep the original text and an empty word list.
            # Use the closest segment interval for timing.
            if not tokens:
                seg_start, seg_end = _segment_for_line_index(line_index, len(lyric_lines), whisper_segments)
                strict_segments.append({
                    "start": seg_start,
                    "end": seg_end,
                    "text": line,
                    "words": [],
                })
                continue

            words_payload = mapped_word_times[cursor:cursor + len(tokens)]
            cursor += len(tokens)
            strict_segments.append({
                "start": words_payload[0]["start"],
                "end": words_payload[-1]["end"],
                "text": line,
                "words": words_payload,
            })

        log(
            f"Strict lyrics alignment: {len(strict_segments)} lines, "
            f"{total_lyrics_words} lyrics words mapped to {len(whisper_words)} whisper words"
        )
        return strict_segments

    # Use segment timings when word timestamps are unavailable.
    pairs = _timing_pairs_from_segments(whisper_segments)
    if not pairs:
        # Allow one second per line if there are no segment timings either.
        generated: list[dict[str, Any]] = []
        for i, line in enumerate(lyric_lines):
            start = float(i)
            end = float(i + 1)
            generated.append({
                "start": start,
                "end": end,
                "text": line,
                "words": _line_words_with_even_timing(line, start, end),
            })
        log(f"Lyrics alignment: created {len(generated)} segments without Whisper timestamps")
        return generated

    line_count = len(lyric_lines)
    seg_count = len(pairs)
    strict_segments: list[dict[str, Any]] = []

    if line_count <= seg_count:
        # There are at least as many segments as lyric lines.
        # Group consecutive segments into a single line.
        base = seg_count // line_count
        rem = seg_count % line_count
        seg_cursor = 0
        for i, line in enumerate(lyric_lines):
            take = base + (1 if i < rem else 0)
            take = max(1, take)
            chunk = pairs[seg_cursor:seg_cursor + take]
            seg_cursor += take
            start = chunk[0][0]
            end = chunk[-1][1]
            strict_segments.append({
                "start": start,
                "end": end,
                "text": line,
                "words": _line_words_with_even_timing(line, start, end),
            })
    else:
        # There are more lyric lines than Whisper segments.
        # Divide each segment into shorter intervals.
        base = line_count // seg_count
        rem = line_count % seg_count
        line_cursor = 0
        for seg_idx, (seg_start, seg_end) in enumerate(pairs):
            take = base + (1 if seg_idx < rem else 0)
            take = max(1, take)
            duration = max(0.0, seg_end - seg_start)
            slot = duration / take if take else 0.0
            for local_i in range(take):
                if line_cursor >= line_count:
                    break
                start = seg_start + slot * local_i
                end = seg_start + slot * (local_i + 1)
                line = lyric_lines[line_cursor]
                strict_segments.append({
                    "start": start,
                    "end": end,
                    "text": line,
                    "words": _line_words_with_even_timing(line, start, end),
                })
                line_cursor += 1

    log(f"Strict lyrics alignment (segment fallback): {len(strict_segments)} lines, {seg_count} whisper segments")
    return strict_segments


def _write_transcript_variants(transcript_dir: Path, transcript: dict[str, Any]) -> tuple[Path, Path, Path]:
    """Save the transcript files at the expected paths."""

    raw_json = transcript_dir / 'karaoke.raw.json'
    cleaned_json = transcript_dir / 'karaoke.cleaned.json'
    aligned_json = transcript_dir / 'karaoke.aligned.json'

    # All three files currently contain the same transcript.
    # Keep each filename for compatibility with existing projects.
    write_json(raw_json, transcript)
    write_json(cleaned_json, transcript)
    write_json(aligned_json, transcript)
    return raw_json, cleaned_json, aligned_json


def _build_words_payload(
        transcript: dict[str, Any],
        lines: list[Any],
        cfg: AppConfig,
        copied_audio: Path,
        vocals: Path,
        instrumental: Path,
) -> dict[str, Any]:
    """Build the karaoke.words.json payload."""

    return project_data({
        'language': transcript.get('language', cfg.language),
        'alignment_method': transcript.get('alignment_method', 'Whisper'),
        'lines': [
            {
                'start': line.start,
                'end': line.end,
                'text': line.text,
                'words': line.words,
            }
            for line in lines
        ],
        'audio': {
            'original': copied_audio.name,
            'vocals': vocals.relative_to(copied_audio.parent).as_posix(),
            'instrumental': instrumental.relative_to(copied_audio.parent).as_posix(),
        },
    })


def _write_summary(
        summary_path: Path,
        copied_audio: Path,
        instrumental: Path,
        vocals: Path,
        raw_json: Path,
        cleaned_json: Path,
        aligned_json: Path,
        lrc_path: Path,
        word_json: Path,
) -> None:
    """Write a short README listing the generated files."""

    summary_path.write_text(
        '\n'.join(
            [
                f'Original: {copied_audio.relative_to(summary_path.parent)}',
                f'Instrumental: {instrumental.relative_to(summary_path.parent)}',
                f'Vocals: {vocals.relative_to(summary_path.parent)}',
                f'RAW JSON: {raw_json.relative_to(summary_path.parent)}',
                f'Cleaned JSON: {cleaned_json.relative_to(summary_path.parent)}',
                f'Aligned JSON: {aligned_json.relative_to(summary_path.parent)}',
                f'LRC: {lrc_path.relative_to(summary_path.parent)}',
                f'Word JSON: {word_json.relative_to(summary_path.parent)}',
            ]
        ),
        encoding='utf-8',
    )


def get_app_dir() -> Path:
    return components.config.APP_DIR


def generate_karaoke(audio_path: str | Path, cfg: AppConfig, log: LogFn, model_name: str = 'htdemucs',
                     *, explicit_language: bool = False, on_transcribe: Callable[[], None] | None = None) -> Path:
    """
    Generate a karaoke project from an audio file.
    Separate stems, transcribe vocals, align lyrics and export the results.
    """

    source = Path(audio_path)
    if source.suffix.lower() not in AUDIO_EXTS:
        raise PipelineError(f'Unsupported audio format: {source.suffix}')
    if not source.exists():
        raise PipelineError(f'File not found: {source}')

    output_root = ensure_dir(cfg.output_dir).resolve()
    name = sanitize_name(source.stem).rstrip(". ") or "track"
    # Stage on the destination volume so publication is a single rename.
    with staging(output_root, ".karaoke-", log) as temp:
        job_dir = ensure_dir(Path(temp) / "project")
        _generate_project(source, cfg, log, model_name, job_dir, explicit_language, on_transcribe)
        destination = publish_project(job_dir, output_root, name)

    log(f"Ready: {destination}")
    return destination


def publish_project(job_dir: Path, output_root: Path, name: str) -> Path:
    destination = output_root / name
    number = 1
    while True:
        if not destination.exists():
            try:
                return publish(job_dir, destination)
            except OSError:
                if not destination.exists():
                    raise
        number += 1
        destination = output_root / f"{name} ({number})"


def _generate_project(source: Path, cfg: AppConfig, log: LogFn, model_name: str, job_dir: Path,
                      explicit_language: bool, on_transcribe: Callable[[], None] | None) -> None:
    stems_dir = ensure_dir(job_dir / 'stems')
    transcript_dir = ensure_dir(job_dir / 'transcript')

    copied_audio = job_dir / source.name
    shutil.copy2(source, copied_audio)

    tools_python = detect_best_runtime(get_app_dir(), cfg.device)
    log(f"Python runtime: {tools_python}")

    device, compute_type = _detect_device(cfg, tools_python, log)
    log(f'Device: {device}, compute type: {compute_type}')

    vocals, instrumental = separate_stems(copied_audio, stems_dir, tools_python, model_name, log, device)
    if on_transcribe:
        on_transcribe()
    lyrics_path = source.with_suffix(".txt")
    lyrics_text = lyrics_path.read_text(encoding="utf-8-sig") if lyrics_path.exists() else None
    language = cfg.language
    if lyrics_text and language == "en" and not explicit_language:
        letters = [c for c in lyrics_text if c.isalpha()]
        if sum("\u0400" <= c <= "\u04ff" for c in letters) > len(letters) / 2:
            log("Predominantly Cyrillic lyrics detected. Using automatic language detection.")
            language = "auto"

    transcript_json = transcript_dir / "vocals.json"
    transcript = time_lyrics(vocals, lyrics_text, language, transcript_json, cfg, tools_python,
                             device, compute_type, log)
    raw_json, cleaned_json, aligned_json = _write_transcript_variants(transcript_dir, transcript)

    lines = transcript_to_lines(transcript)
    if not lines:
        raise PipelineError('No transcript segments found. Check the language, vocal quality and FFmpeg.')

    lrc_path = transcript_dir / 'karaoke.lrc'
    lrc_path.write_text(build_lrc(lines), encoding='utf-8')

    word_json = transcript_dir / 'karaoke.words.json'
    write_json(
        word_json,
        _build_words_payload(
            transcript=transcript,
            lines=lines,
            cfg=cfg,
            copied_audio=copied_audio,
            vocals=vocals,
            instrumental=instrumental,
        ),
    )

    summary = job_dir / 'README.txt'
    _write_summary(
        summary_path=summary,
        copied_audio=copied_audio,
        instrumental=instrumental,
        vocals=vocals,
        raw_json=raw_json,
        cleaned_json=cleaned_json,
        aligned_json=aligned_json,
        lrc_path=lrc_path,
        word_json=word_json,
    )

    for artifact in (copied_audio, vocals, instrumental, transcript_json, raw_json, cleaned_json,
                     aligned_json, lrc_path, word_json, summary):
        if not artifact.is_file() or not artifact.stat().st_size:
            raise PipelineError(f"Missing or empty output: {artifact.name}")


def separate_stems(copied_audio: Path, stems_dir: Path, tools_python: Path, model_name: str,
                   log: LogFn, device: str) -> tuple[Path, Path]:
    _run(
        [
            tools_python,
            '-m',
            'demucs',
            '-d', device,
            '--name',
            model_name,
            '--two-stems=vocals',
            '-o',
            str(stems_dir),
            str(copied_audio),
        ],
        log,
    )

    separated_root = stems_dir / model_name / copied_audio.stem
    vocals = separated_root / 'vocals.wav'
    instrumental = separated_root / 'no_vocals.wav'
    if not vocals.exists() or not instrumental.exists():
        raise PipelineError('Demucs failed to produce both required files (vocals.wav and no_vocals.wav).')

    return vocals, instrumental


def _whisper(vocals, language, transcript_json, cfg, tools_python, device, compute_type, log):
    log("Starting faster-whisper...")

    runner_script = (Path(__file__).parent / "fw_runner.py").resolve()

    if not runner_script.exists():
        raise PipelineError(f"Cannot find fw_runner.py at {runner_script}")

    if device == "cpu" and compute_type == "float16":
        compute_type = "int8"

    log(f"FW runner: {runner_script}")

    _run(
        [
            tools_python,
            str(runner_script),
            str(vocals),
            "--output",
            str(transcript_json),
            "--model",
            cfg.whisper_model,
            "--language",
            language,
            "--device",
            device,
            "--compute_type",
            compute_type,
        ],
        log,
    )

    if not transcript_json.exists():
        raise PipelineError("faster-whisper did not produce a JSON file.")

    return read_json(transcript_json)


def _ctc_times(words, language, vocals, python, device, log, *, characters=False):
    if not words:
        raise PipelineError("No lyrics to align.")
    with scratch_directory() as work:
        request, output = Path(work) / "words.json", Path(work) / "times.json"
        request.write_text(json.dumps(words, ensure_ascii=False), encoding="utf-8")
        cmd = [python, Path(__file__).with_name("ctc_runner.py"), vocals, request, output, language, device]
        if characters:
            cmd.append("--characters")
        _run(cmd, log)
        times = json.loads(output.read_bytes())
    if not isinstance(times, list) or len(times) != len(words):
        raise PipelineError("Incomplete word timings.")
    return times


def _forced_segments(text: str, language: str, vocals: Path, python: Path, device: str, log: LogFn) -> list:
    lines = [line for line in text.splitlines() if line.strip()]
    words = [word for line in lines for word in line.split()]
    times = _ctc_times(words, language, vocals, python, device, log)
    previous = 0.
    segments = []
    cursor = 0
    for line in lines:
        timed = []
        for word in line.split():
            start, end, *score = times[cursor]
            if not (previous <= start < end and math.isfinite(end)):
                raise PipelineError("Invalid CTC word timing.")
            timed.append({"word": word, "start": start, "end": end})
            if len(score) == 1 and valid_score(score[0]):
                timed[-1]["ctc_score"] = score[0]
            previous = end
            cursor += 1
        segments.append({"text": line, "start": timed[0]["start"], "end": previous, "words": timed})
    return segments


def time_lyrics(vocals: Path, text: str | None, language: str, output: Path, cfg: AppConfig,
                python: Path, device: str, compute_type: str, log: LogFn) -> dict:
    """Align supplied lyrics directly, or refine the cleaned Whisper transcript."""
    supplied = bool(text and text.strip())
    transcript = None
    if not supplied:
        transcript = _whisper(vocals, language, output, cfg, python, device, compute_type, log)
        if text is None:
            transcript = _cleanup_large_transcript(cfg, transcript, log)
        language = transcript.get("language") or language
        text = "\n".join(s["text"].strip() for s in transcript["segments"])

    model_language = language
    if language == "auto":
        letters = [c for c in text.lower() if c.isalpha()]
        if sum("\u0430" <= c <= "\u044f" or c == "\u0451" for c in letters) > len(letters) * .8:
            model_language = "ru"
        elif supplied and cfg.alignment != "Whisper":
            # Latin script alone cannot distinguish English from other languages.
            transcript = _whisper(vocals, language, output, cfg, python, device, compute_type, log)
            model_language = transcript.get("language") or language

    if cfg.alignment != "Whisper" and model_language in CTC_LANGUAGES:
        log(f"Forced Alignment: Wav2Vec2 ({model_language}, {device})")
        try:
            segments = _forced_segments(text, model_language, vocals, python, device, log)
        except (PipelineError, OSError, ValueError, TypeError) as exc:
            log(f"Forced Alignment failed. Falling back to Whisper: {exc}")
        else:
            if transcript and not supplied:
                for original, aligned in zip(transcript["segments"], segments):
                    observed = original.get("words", [])
                    if [w["word"].strip() for w in observed] == [w["word"] for w in aligned["words"]]:
                        for old, new in zip(observed, aligned["words"]):
                            score = old.get("whisper_probability")
                            if valid_score(score):
                                new["whisper_probability"] = score
            result = {"language": model_language, "segments": segments, "alignment_method": "Forced Alignment"}
            if supplied:
                write_json(output, result)
            return result
    elif cfg.alignment != "Whisper":
        log(f"No matching CTC model for {language}. Using Whisper.")

    if transcript is None:
        transcript = _whisper(vocals, language, output, cfg, python, device, compute_type, log)
    if supplied:
        transcript["segments"] = _strict_segments_from_lyrics(transcript["segments"], text, log)
        _trim_silent_starts(transcript["segments"], vocals)
    transcript["alignment_method"] = "Whisper"
    return transcript
