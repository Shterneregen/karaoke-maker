from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from difflib import SequenceMatcher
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


def _normalize_word(word: str) -> str:
    return re.sub(r"[^\wа-яА-ЯёЁ-]", "", (word or "").lower()).strip()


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


def _align_words_with_lyrics(words: list[dict[str, Any]], lyrics_text: str, log: LogFn) -> list[dict[str, Any]]:
    lyrics_original_words = [w for w in lyrics_text.split() if w.strip()]
    lyrics_norm_words = [_normalize_word(w) for w in lyrics_original_words if _normalize_word(w)]
    if not lyrics_norm_words:
        log("Lyrics пустой после нормализации — выравнивание пропущено");
        return words
    result: list[dict[str, Any]] = [];
    lyric_idx = 0;
    replaced = 0
    for item in words:
        original_word = str(item.get("word", "")).strip();
        asr_norm = _normalize_word(original_word)
        if lyric_idx >= len(lyrics_norm_words):
            result.append(item);
            continue
        candidates = lyrics_norm_words[lyric_idx:min(lyric_idx + 4, len(lyrics_norm_words))]
        candidate_originals = lyrics_original_words[lyric_idx:min(lyric_idx + 4, len(lyrics_original_words))]
        best_pos = 0;
        best_score = -1.0
        for pos, candidate in enumerate(candidates):
            score = SequenceMatcher(None, asr_norm, candidate).ratio()
            if asr_norm and candidate and (
                    candidate.startswith(asr_norm[:2]) or asr_norm.startswith(candidate[:2])): score += 0.15
            if score > best_score: best_score = score; best_pos = pos
        chosen_original = candidate_originals[best_pos]
        if best_score >= 0.55 or not asr_norm:
            if chosen_original != original_word: replaced += 1
            result.append({**item, "word": chosen_original});
            lyric_idx += best_pos + 1
        else:
            result.append(item)
    log(f"Lyrics alignment: заменено слов {replaced} из {len(words)}")
    return result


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
        log("Lyrics найден — полностью игнорируем Whisper текст")
    else:
        transcript = _cleanup_large_transcript(cfg, transcript, log)
    cleaned_json = transcript_dir / 'karaoke.cleaned.json';
    write_json(cleaned_json, transcript)
    if lyrics_path.exists():
        lyrics_text = lyrics_path.read_text(encoding="utf-8")
        all_words: list[dict[str, Any]] = []
        for seg in transcript.get("segments", []): all_words.extend(seg.get("words", []))
        aligned_words = _align_words_with_lyrics(all_words, lyrics_text, log)
        idx = 0
        for seg in transcript.get("segments", []):
            count = len(seg.get("words", []));
            seg["words"] = aligned_words[idx:idx + count]
            seg["text"] = " ".join([w.get("word", "").strip() for w in seg["words"] if w.get("word", "").strip()]);
            idx += count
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
