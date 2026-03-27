from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, Any

import torchaudio

from config import AppConfig
from helpers import build_lrc, ensure_dir, sanitize_name, transcript_to_lines, write_json, read_json
from llm_helper import cleanup_transcript_with_llm

torchaudio.set_audio_backend("soundfile")
LogFn = Callable[[str], None]


class PipelineError(RuntimeError):
    pass


AUDIO_EXTS = {'.mp3', '.wav', '.flac', '.m4a', '.aac', '.ogg'}


def _run(cmd: list[str], log: LogFn, cwd: str | None = None) -> None:
    log('$ ' + ' '.join(cmd))
    env = os.environ.copy();
    env["PYTHONUTF8"] = "1";
    env["PYTHONIOENCODING"] = "utf-8"
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                               errors="ignore", env=env, cwd=cwd)
    assert process.stdout is not None
    for line in process.stdout: log(line.rstrip())
    code = process.wait()
    if code != 0: raise PipelineError(f"Команда завершилась с кодом {code}: {' '.join(cmd)}")


def _detect_device(cfg: AppConfig) -> tuple[str, str]:
    if cfg.device != 'auto': return cfg.device, cfg.compute_type
    try:
        import torch
        if torch.cuda.is_available(): return 'cuda', cfg.compute_type
    except Exception:
        pass
    return 'cpu', 'int8'


def _find_first(base: Path, name: str) -> Path:
    matches = list(base.rglob(name))
    if not matches: raise PipelineError(f'Не найден файл {name} в {base}')
    return matches[0]


def _chunk_segments(segments: list[dict[str, Any]], max_segments: int = 4):
    for i in range(0, len(segments), max_segments):
        yield segments[i:i + max_segments]


def _cleanup_large_transcript(cfg: AppConfig, transcript: dict[str, Any], log: LogFn) -> dict[str, Any]:
    if not cfg.llm.enabled: return transcript
    segments = transcript.get("segments", [])
    if not segments: return transcript
    chunks = list(_chunk_segments(segments, max_segments=4))
    log(f"LLM: разбивка на {len(chunks)} чанков")
    cleaned_segments: list[dict[str, Any]] = []
    for i, chunk in enumerate(chunks):
        log(f"LLM chunk {i + 1}/{len(chunks)}")
        try:
            cleaned = cleanup_transcript_with_llm(cfg, {"segments": chunk, "language": transcript.get("language")})
            cleaned_segments.extend(cleaned.get("segments", chunk))
        except Exception as e:
            log(f"LLM chunk error: {e}");
            cleaned_segments.extend(chunk)
    return {"segments": cleaned_segments, "language": transcript.get("language", cfg.language)}


def _line_words_with_even_timing(line_text: str, start: float, end: float) -> list[dict[str, Any]]:
    words = [w for w in line_text.split() if w]
    if not words:
        return []
    duration = max(0.0, float(end) - float(start))
    step = duration / len(words) if words else 0.0
    timed: list[dict[str, Any]] = []
    for i, token in enumerate(words):
        w_start = float(start) + step * i
        w_end = float(start) + step * (i + 1)
        timed.append({"word": token, "start": w_start, "end": w_end})
    return timed


def _timing_pairs_from_segments(segments: list[dict[str, Any]]) -> list[tuple[float, float]]:
    pairs: list[tuple[float, float]] = []
    for seg in segments:
        start = float(seg.get("start", 0.0))
        end = float(seg.get("end", start))
        if end < start:
            end = start
        pairs.append((start, end))
    return pairs


def _flatten_whisper_words(segments: list[dict[str, Any]]) -> list[tuple[float, float]]:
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


def _strict_segments_from_lyrics(whisper_segments: list[dict[str, Any]], lyrics_text: str, log: LogFn) -> list[dict[str, Any]]:
    raw_lines = [line.rstrip("\r") for line in lyrics_text.split("\n")]
    lyric_lines = [line for line in raw_lines if line.strip()]
    if not lyric_lines:
        log("Lyrics файл пустой — используем Whisper сегменты как fallback по таймингам")
        return whisper_segments

    line_word_tokens: list[list[str]] = [[w for w in line.split() if w] for line in lyric_lines]
    total_lyrics_words = sum(len(tokens) for tokens in line_word_tokens)

    whisper_words = _flatten_whisper_words(whisper_segments)
    if whisper_words and total_lyrics_words > 0:
        mapped_word_times: list[tuple[float, float]] = []
        ww_count = len(whisper_words)
        for lyric_word_index in range(total_lyrics_words):
            src_idx = min(ww_count - 1, int(lyric_word_index * ww_count / total_lyrics_words))
            mapped_word_times.append(whisper_words[src_idx])

        strict_segments: list[dict[str, Any]] = []
        cursor = 0
        for line, tokens in zip(lyric_lines, line_word_tokens):
            if not tokens:
                start = mapped_word_times[cursor - 1][1] if cursor > 0 else whisper_words[0][0]
                end = start
                strict_segments.append({"start": start, "end": end, "text": line, "words": []})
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

    pairs = _timing_pairs_from_segments(whisper_segments)
    if not pairs:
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


def generate_karaoke(audio_path: str | Path, cfg: AppConfig, log: LogFn, model_name: str = 'htdemucs') -> Path:
    source = Path(audio_path)
    if source.suffix.lower() not in AUDIO_EXTS: raise PipelineError(f'Неподдерживаемый формат: {source.suffix}')
    if not source.exists(): raise PipelineError(f'Файл не найден: {source}')
    output_root = ensure_dir(cfg.output_dir);
    job_name = sanitize_name(source.stem);
    job_dir = ensure_dir(output_root / job_name)
    stems_dir = ensure_dir(job_dir / 'stems');
    transcript_dir = ensure_dir(job_dir / 'transcript')
    copied_audio = job_dir / source.name
    if copied_audio.resolve() != source.resolve(): shutil.copy2(source, copied_audio)
    device, compute_type = _detect_device(cfg);
    log(f'Устройство: {device}, compute_type: {compute_type}')
    _run([sys.executable, '-m', 'demucs', '--name', model_name, '--two-stems=vocals', '-o', str(stems_dir),
          str(copied_audio)], log)
    separated_root = stems_dir / model_name / copied_audio.stem
    vocals = separated_root / 'vocals.wav';
    instrumental = separated_root / 'no_vocals.wav'
    if not vocals.exists() or not instrumental.exists(): raise PipelineError(
        'Demucs не создал vocals.wav и/или no_vocals.wav.')
    _run(['whisperx', str(vocals), '--model', cfg.whisper_model, '--output_dir', str(transcript_dir), '--output_format',
          'json', '--language', cfg.language, '--highlight_words', 'True', '--device', device, '--compute_type',
          compute_type], log)
    transcript_json = _find_first(transcript_dir, vocals.stem + '.json')
    transcript = read_json(transcript_json)
    raw_json = transcript_dir / 'karaoke.raw.json';
    write_json(raw_json, transcript)
    lyrics_path = source.with_suffix(".txt")
    # if lyrics_path.exists():
    #     log("Lyrics найден — применяем выравнивание, LLM cleanup пропускаем")
    # else:
    #     transcript = _cleanup_large_transcript(cfg, transcript, log)
    if lyrics_path.exists():
        lyrics_text = lyrics_path.read_text(encoding="utf-8")
        log("Lyrics найден — strict alignment: текст только из lyrics, Whisper только для таймингов")
        transcript["segments"] = _strict_segments_from_lyrics(transcript.get("segments", []), lyrics_text, log)
    else:
        transcript = _cleanup_large_transcript(cfg, transcript, log)
    cleaned_json = transcript_dir / 'karaoke.cleaned.json';
    write_json(cleaned_json, transcript)
    aligned_json = transcript_dir / 'karaoke.aligned.json';
    write_json(aligned_json, transcript)
    lines = transcript_to_lines(transcript)
    if not lines: raise PipelineError('WhisperX не вернул сегменты. Проверь язык, качество вокала и ffmpeg.')
    lrc_path = transcript_dir / 'karaoke.lrc';
    lrc_path.write_text(build_lrc(lines), encoding='utf-8')
    word_json = transcript_dir / 'karaoke.words.json'
    write_json(word_json, {'language': transcript.get('language', cfg.language),
                           'lines': [{'start': line.start, 'end': line.end, 'text': line.text, 'words': line.words} for
                                     line in lines], 'audio': {'original': str(copied_audio), 'vocals': str(vocals),
                                                               'instrumental': str(instrumental)}})
    summary = job_dir / 'README.txt'
    summary.write_text('\n'.join(
        [f'Оригинал: {copied_audio}', f'Инструментал: {instrumental}', f'Вокал: {vocals}', f'RAW JSON: {raw_json}',
         f'Cleaned JSON: {cleaned_json}', f'Aligned JSON: {aligned_json}', f'LRC: {lrc_path}',
         f'Word JSON: {word_json}']), encoding='utf-8')
    log(f'Готово: {job_dir}')
    return job_dir
