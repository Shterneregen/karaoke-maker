from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Iterable

import torchaudio

from karaoke_app.core.config import AppConfig
from karaoke_app.core.helpers import build_lrc, ensure_dir, sanitize_name, transcript_to_lines, write_json, read_json
from karaoke_app.infrastructure.llm.llm_helper import cleanup_transcript_with_llm

torchaudio.set_audio_backend("soundfile")
LogFn = Callable[[str], None]


class PipelineError(RuntimeError):
    """Ошибка выполнения этапов karaoke-пайплайна."""

    pass


AUDIO_EXTS = {'.mp3', '.wav', '.flac', '.m4a', '.aac', '.ogg'}


def _run(cmd: list[str], log: LogFn, cwd: str | None = None) -> None:
    """Запускает внешнюю команду и стримит её stdout/stderr в лог."""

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
        raise PipelineError(f"Команда завершилась с кодом {code}: {' '.join(cmd)}")


def _detect_device(cfg: AppConfig, python_exe: str, log: LogFn) -> tuple[str, str]:
    """Определяет устройство для WhisperX и тип вычислений.

    Важно: детекция выполняется в том же интерпретаторе, который используется
    для запуска Demucs/WhisperX, чтобы избежать рассинхрона окружений.
    """

    if cfg.device != 'auto':
        return cfg.device, cfg.compute_type

    probe_code = """
    import sys

    result = "cpu"
    compute = "int8"

    try:
        import torch
        if torch.cuda.is_available():
            result = "cuda"
            compute = "float16"
    except Exception:
        pass

    print(result + "," + compute)
    """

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
        log(f'Не удалось определить CUDA через {python_exe}: {e}')

    return 'cpu', 'int8'


def _find_python310_interpreter() -> str | None:
    """Пытается найти интерпретатор Python 3.10 для внешних heavy-tools (Demucs/WhisperX)."""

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


def _has_required_tool_modules(python_exe: str) -> bool:
    """Проверяет, что в интерпретаторе доступны demucs и whisperx."""

    probe_code = (
        'import importlib.util, sys; '
        'ok = importlib.util.find_spec("demucs") is not None and '
        'importlib.util.find_spec("whisperx") is not None; '
        'sys.exit(0 if ok else 1)'
    )
    try:
        subprocess.run(
            [python_exe, '-c', probe_code],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        return True
    except Exception:
        return False


def _resolve_tools_python(log: LogFn) -> str:
    """Возвращает интерпретатор для запуска Demucs/WhisperX.

    Правило проекта: использовать Python 3.10. Если текущее приложение запущено
    не из 3.10, пытаемся автоматически найти `py -3.10`.
    """

    current = sys.executable
    candidates: list[tuple[str, str]] = []

    local_venv = Path('venv') / 'Scripts' / 'python.exe'
    if local_venv.exists():
        candidates.append((str(local_venv), 'локальный venv'))

    candidates.append((current, f'текущий Python {sys.version.split()[0]}'))

    py310 = _find_python310_interpreter()
    if py310 and py310 != current:
        candidates.append((py310, 'Python 3.10 через py-launcher'))

    for exe, label in candidates:
        if _has_required_tool_modules(exe):
            if exe != current:
                log(
                    f'Текущий Python {sys.version.split()[0]} ({current}); '
                    f'для Demucs/WhisperX используется {label}: {exe}'
                )
            return exe

    log(
        'ВНИМАНИЕ: не найден интерпретатор с установленными одновременно demucs и whisperx. '
        f'Пробую текущий интерпретатор: {current}. '
        'Установите зависимости в одном окружении: `python -m pip install -r requirements.txt`.'
    )
    return current


def _find_first(base: Path, name: str) -> Path:
    """Ищет первый файл по имени внутри директории рекурсивно."""

    matches = list(base.rglob(name))
    if not matches:
        raise PipelineError(f'Не найден файл {name} в {base}')

    return matches[0]


def _chunk_segments(segments: list[dict[str, Any]], max_segments: int = 4) -> Iterable[list[dict[str, Any]]]:
    """Делит сегменты на небольшие чанки для поэтапной обработки LLM."""

    for i in range(0, len(segments), max_segments):
        yield segments[i:i + max_segments]


def _cleanup_large_transcript(cfg: AppConfig, transcript: dict[str, Any], log: LogFn) -> dict[str, Any]:
    """
    Чистит транскрипт через LLM по чанкам.

    Важно: используется только когда нет файла lyrics.
    """

    if not cfg.llm.enabled:
        return transcript

    segments = transcript.get("segments", [])
    if not segments:
        return transcript

    chunks = list(_chunk_segments(segments, max_segments=4))
    log(f"LLM: разбивка на {len(chunks)} чанков")

    cleaned_segments: list[dict[str, Any]] = []
    for i, chunk in enumerate(chunks):
        log(f"LLM chunk {i + 1}/{len(chunks)}")
        try:
            cleaned = cleanup_transcript_with_llm(cfg, {"segments": chunk, "language": transcript.get("language")})
            cleaned_segments.extend(cleaned.get("segments", chunk))
        except Exception as e:
            # Не валим весь пайплайн из-за падения одного чанка.
            log(f"LLM chunk error: {e}")
            cleaned_segments.extend(chunk)

    return {"segments": cleaned_segments, "language": transcript.get("language", cfg.language)}


def _line_words_with_even_timing(line_text: str, start: float, end: float) -> list[dict[str, Any]]:
    """Равномерно распределяет слова строки по заданному временному интервалу."""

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
    """Возвращает пары (start, end) по сегментам, нормализуя некорректные интервалы."""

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
    """Возвращает интервал сегмента, ближайшего к индексу строки lyrics.

    Нужен для строк без слов (например, только пунктуация), чтобы сохранить
    исходный текст строки и при этом не потерять тайминги сегмента.
    """

    if not whisper_segments:
        start = float(line_index)
        return start, start + 1.0

    if total_lines <= 1:
        seg_idx = 0
    else:
        # Пропорционально проецируем индекс строки на индекс сегмента.
        seg_idx = int(line_index * (len(whisper_segments) - 1) / (total_lines - 1))

    seg = whisper_segments[min(max(seg_idx, 0), len(whisper_segments) - 1)]
    start = float(seg.get("start", 0.0))
    end = float(seg.get("end", start))
    if end < start:
        end = start
    return start, end


def _flatten_whisper_words(segments: list[dict[str, Any]]) -> list[tuple[float, float]]:
    """Разворачивает все слова Whisper-сегментов в единый таймлайн слов."""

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
    Строит итоговые сегменты строго из lyrics-текста.

    Правило проекта: если lyrics существует, текст берём только из него.
    Whisper используется только как источник таймингов.
    """

    # Важно: сохраняем строки lyrics в исходном порядке и без изменений текста.
    # Не применяем никакие преобразования регистра/пунктуации/символов.
    raw_lines = [line.rstrip("\r") for line in lyrics_text.split("\n")]
    # Удаляем только служебную финальную пустую строку от trailing newline.
    # Остальные строки (включая визуальные разделители) сохраняем как есть.
    if raw_lines and raw_lines[-1] == "":
        raw_lines.pop()
    # Пустые/пробельные строки не участвуют в тайминговом маппинге,
    # иначе могут «съедать» интервалы и создавать длинные визуальные провалы.
    lyric_lines = [line for line in raw_lines if line.strip()]
    if not lyric_lines:
        log("Lyrics файл пустой — используем Whisper сегменты как fallback по таймингам")
        return whisper_segments

    line_word_tokens: list[list[str]] = [[w for w in line.split() if w] for line in lyric_lines]
    total_lyrics_words = sum(len(tokens) for tokens in line_word_tokens)

    whisper_words = _flatten_whisper_words(whisper_segments)
    if whisper_words and total_lyrics_words > 0:
        # Лучший сценарий: переносим тайминги слов Whisper на слова lyrics
        # пропорциональным отображением индексов.
        mapped_word_times: list[tuple[float, float]] = []
        ww_count = len(whisper_words)
        for lyric_word_index in range(total_lyrics_words):
            src_idx = min(ww_count - 1, int(lyric_word_index * ww_count / total_lyrics_words))
            mapped_word_times.append(whisper_words[src_idx])

        strict_segments: list[dict[str, Any]] = []
        cursor = 0
        for line_index, (line, tokens) in enumerate(zip(lyric_lines, line_word_tokens)):
            # Для строк без слов сохраняем пустой `words`, но оставляем текст строки
            # в точности как в lyrics и назначаем ближайший сегментный интервал.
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

    # Fallback: если нет слов Whisper, раскладываем lyrics по сегментным таймингам.
    pairs = _timing_pairs_from_segments(whisper_segments)
    if not pairs:
        # Крайний fallback: если даже сегментных таймингов нет, генерируем 1с на строку.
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
        log(f"Strict lyrics alignment: создано {len(generated)} сегментов без Whisper таймингов")
        return generated

    line_count = len(lyric_lines)
    seg_count = len(pairs)
    strict_segments: list[dict[str, Any]] = []

    if line_count <= seg_count:
        # Сегментов Whisper больше/равно строкам lyrics.
        # Группируем несколько сегментов на одну строку lyrics.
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
        # Строк lyrics больше, чем сегментов Whisper.
        # Делим каждый сегмент на несколько подслотов.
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
    """Сохраняет служебные JSON-файлы транскрипта в ожидаемых путях."""

    raw_json = transcript_dir / 'karaoke.raw.json'
    cleaned_json = transcript_dir / 'karaoke.cleaned.json'
    aligned_json = transcript_dir / 'karaoke.aligned.json'

    # На текущем этапе raw/cleaned/aligned содержат один и тот же объект,
    # чтобы не ломать контракт и ожидания UI/пользователя.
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
    """Формирует итоговую структуру `karaoke.words.json`."""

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
            'original': str(copied_audio),
            'vocals': str(vocals),
            'instrumental': str(instrumental),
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
    """Пишет короткий README с путями до всех артефактов пайплайна."""

    summary_path.write_text(
        '\n'.join(
            [
                f'Оригинал: {copied_audio}',
                f'Инструментал: {instrumental}',
                f'Вокал: {vocals}',
                f'RAW JSON: {raw_json}',
                f'Cleaned JSON: {cleaned_json}',
                f'Aligned JSON: {aligned_json}',
                f'LRC: {lrc_path}',
                f'Word JSON: {word_json}',
            ]
        ),
        encoding='utf-8',
    )


def generate_karaoke(audio_path: str | Path, cfg: AppConfig, log: LogFn, model_name: str = 'htdemucs') -> Path:
    """
    Полный пайплайн генерации караоке:
    аудио -> Demucs -> WhisperX -> (lyrics-first alignment) -> итоговые файлы.
    """

    source = Path(audio_path)
    if source.suffix.lower() not in AUDIO_EXTS:
        raise PipelineError(f'Неподдерживаемый формат: {source.suffix}')
    if not source.exists():
        raise PipelineError(f'Файл не найден: {source}')

    output_root = ensure_dir(cfg.output_dir)
    job_name = sanitize_name(source.stem)
    job_dir = ensure_dir(output_root / job_name)
    stems_dir = ensure_dir(job_dir / 'stems')
    transcript_dir = ensure_dir(job_dir / 'transcript')

    copied_audio = job_dir / source.name
    if copied_audio.resolve() != source.resolve():
        shutil.copy2(source, copied_audio)

    tools_python = _resolve_tools_python(log)
    device, compute_type = _detect_device(cfg, tools_python, log)
    log(f'Устройство: {device}, compute_type: {compute_type}')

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
        raise PipelineError('Demucs не создал vocals.wav и/или no_vocals.wav.')

    _run(
        [
            tools_python,
            '-m',
            'whisperx',
            str(vocals),
            '--model',
            cfg.whisper_model,
            '--output_dir',
            str(transcript_dir),
            '--output_format',
            'json',
            '--language',
            cfg.language,
            '--highlight_words',
            'True',
            '--device',
            device,
            '--compute_type',
            compute_type,
        ],
        log,
    )

    transcript_json = _find_first(transcript_dir, vocals.stem + '.json')
    transcript = read_json(transcript_json)

    lyrics_path = source.with_suffix(".txt")

    # Golden rule: если lyrics есть — текст только из lyrics, без LLM и без смешивания с Whisper-текстом.
    if lyrics_path.exists():
        lyrics_text = lyrics_path.read_text(encoding="utf-8")
        log("Lyrics найден — strict alignment: текст только из lyrics, Whisper только для таймингов")
        transcript["segments"] = _strict_segments_from_lyrics(transcript.get("segments", []), lyrics_text, log)
    else:
        # LLM используется только при отсутствии lyrics.
        transcript = _cleanup_large_transcript(cfg, transcript, log)

    raw_json, cleaned_json, aligned_json = _write_transcript_variants(transcript_dir, transcript)

    lines = transcript_to_lines(transcript)
    if not lines:
        raise PipelineError('WhisperX не вернул сегменты. Проверь язык, качество вокала и ffmpeg.')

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

    log(f'Готово: {job_dir}')
    return job_dir
