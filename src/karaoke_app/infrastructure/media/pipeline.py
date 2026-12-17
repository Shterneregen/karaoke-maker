from __future__ import annotations

import os
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
from typing import Any, Callable, Iterable

from karaoke_app.core.config import AppConfig
from karaoke_app.core.helpers import build_lrc, ensure_dir, sanitize_name, transcript_to_lines, write_json, read_json
from karaoke_app.infrastructure.llm.llm_helper import cleanup_transcript_with_llm

LogFn = Callable[[str], None]


class PipelineError(RuntimeError):
    """A karaoke processing step failed."""

    pass


AUDIO_EXTS = {'.mp3', '.wav', '.flac', '.m4a', '.aac', '.ogg'}


def _run(cmd: list[str], log: LogFn, cwd: str | None = None) -> None:
    """Run a command and stream its output and errors to the log."""

    cmd = [str(x) for x in cmd]
    log('$ ' + ' '.join(cmd))
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="ignore",
        env=env,
        cwd=cwd,
    )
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
        probe = subprocess.run(
            [python_exe, '-c', probe_code],
            capture_output=True,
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
    except Exception as e:
        log(f'Could not check CUDA availability using {python_exe}: {e}')

    return 'cpu', 'int8'


def _find_python310_interpreter() -> str | None:
    """Look for a Python 3.10 interpreter for the audio tools."""

    launcher = shutil.which('py')
    if not launcher:
        return None

    try:
        probe = subprocess.run(
            [launcher, '-3.10', '-c', 'import sys; print(sys.executable)'],
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='ignore',
            check=True,
        )
    except Exception:
        return None

    candidate = probe.stdout.strip()
    return candidate if candidate else None


def detect_best_runtime(base_dir: Path) -> Path:
    cuda_python = base_dir / "runtimes" / "cuda" / "Scripts" / "python.exe"
    cpu_python = base_dir / "runtimes" / "cpu" / "Scripts" / "python.exe"

    def has_cuda(python_exe):
        try:
            r = subprocess.run(
                [str(python_exe), "-c", "import torch; print(torch.cuda.is_available())"],
                capture_output=True,
                text=True
            )
            return "True" in r.stdout
        except Exception:
            return False

    if cuda_python.exists() and has_cuda(cuda_python):
        return cuda_python

    if cpu_python.exists():
        return cpu_python

    raise PipelineError(
        "Python runtime not found. Expected runtimes/cuda/Scripts/python.exe "
        "or runtimes/cpu/Scripts/python.exe"
    )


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
        log(f"LLM chunk {i + 1}/{len(chunks)}")
        try:
            cleaned = cleanup_transcript_with_llm(cfg, {"segments": chunk, "language": transcript.get("language")})
            _validate_cleanup(chunk, cleaned["segments"])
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
        # Map Whisper word timestamps to lyric words
        # in proportion to their positions.
        mapped_word_times: list[tuple[float, float]] = []
        ww_count = len(whisper_words)
        for lyric_word_index in range(total_lyrics_words):
            src_idx = min(ww_count - 1, int(lyric_word_index * ww_count / total_lyrics_words))
            mapped_word_times.append(whisper_words[src_idx])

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

            slice_times = mapped_word_times[cursor:cursor + len(tokens)]
            cursor += len(tokens)
            words_payload: list[dict[str, Any]] = []
            for token, (w_start, w_end) in zip(tokens, slice_times):
                words_payload.append({"word": token, "start": w_start, "end": w_end})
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

    return {
        'language': transcript.get('language', cfg.language),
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
    }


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
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).parent  # Packaged executable
    return Path(__file__).resolve().parents[4]


def generate_karaoke(audio_path: str | Path, cfg: AppConfig, log: LogFn, model_name: str = 'htdemucs') -> Path:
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
    with TemporaryDirectory(dir=output_root, prefix=".karaoke-") as temp:
        job_dir = ensure_dir(Path(temp) / "project")
        _generate_project(source, cfg, log, model_name, job_dir)
        destination = output_root / name
        number = 1
        while True:
            if not destination.exists():
                try:
                    job_dir.rename(destination)
                    break
                except OSError:
                    if not destination.exists():
                        raise
            number += 1
            destination = output_root / f"{name} ({number})"

    log(f"Ready: {destination}")
    return destination


def _generate_project(source: Path, cfg: AppConfig, log: LogFn, model_name: str, job_dir: Path) -> None:
    stems_dir = ensure_dir(job_dir / 'stems')
    transcript_dir = ensure_dir(job_dir / 'transcript')

    copied_audio = job_dir / source.name
    shutil.copy2(source, copied_audio)

    tools_python = detect_best_runtime(get_app_dir())
    log(f"Python runtime: {tools_python}")

    device, compute_type = _detect_device(cfg, tools_python, log)
    log(f'Device: {device}, compute type: {compute_type}')

    _run(
        [
            tools_python,
            '-m',
            'demucs',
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

    log("Starting faster-whisper...")

    runner_script = (Path(__file__).parent / "fw_runner.py").resolve()

    if not runner_script.exists():
        raise PipelineError(f"Cannot find fw_runner.py at {runner_script}")

    if device == "cpu" and compute_type == "float16":
        compute_type = "int8"

    transcript_json = transcript_dir / (vocals.stem + ".json")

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
            cfg.language,
            "--device",
            device,
            "--compute_type",
            compute_type,
        ],
        log,
    )

    if not transcript_json.exists():
        raise PipelineError("faster-whisper did not produce a JSON file.")

    transcript = read_json(transcript_json)

    lyrics_path = source.with_suffix(".txt")

    # Use the supplied lyrics without LLM edits or recognized text.
    if lyrics_path.exists():
        lyrics_text = lyrics_path.read_text(encoding="utf-8")
        log("Lyrics file found. Using the supplied text and Whisper timestamps.")
        transcript["segments"] = _strict_segments_from_lyrics(transcript.get("segments", []), lyrics_text, log)
    else:
        # Only use the LLM when the lyrics file is missing.
        transcript = _cleanup_large_transcript(cfg, transcript, log)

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
