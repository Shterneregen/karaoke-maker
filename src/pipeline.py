from __future__ import annotations

import os
import torchaudio
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable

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
    )
    assert process.stdout is not None
    for line in process.stdout:
        log(line.rstrip())
    code = process.wait()
    if code != 0:
        cmd_str = " ".join(cmd)
        raise PipelineError(f"Команда завершилась с кодом {code}: {cmd_str}")


def _detect_device(cfg: AppConfig) -> tuple[str, str]:
    if cfg.device != 'auto':
        return cfg.device, cfg.compute_type
    try:
        import torch

        if torch.cuda.is_available():
            return 'cuda', cfg.compute_type
    except Exception:
        pass
    return 'cpu', 'int8'


def _find_first(base: Path, name: str) -> Path:
    matches = list(base.rglob(name))
    if not matches:
        raise PipelineError(f'Не найден файл {name} в {base}')
    return matches[0]


def generate_karaoke(audio_path: str | Path, cfg: AppConfig, log: LogFn, model_name='demucs') -> Path:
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

    device, compute_type = _detect_device(cfg)
    log(f'Устройство: {device}, compute_type: {compute_type}')

    demucs_cmd = [
        sys.executable,
        '-m',
        'demucs',
        '--name',
        model_name,
        '--two-stems=vocals',
        '-o',
        str(stems_dir),
        str(copied_audio),
    ]
    _run(demucs_cmd, log)

    separated_root = stems_dir / cfg.demucs_model / copied_audio.stem
    vocals = separated_root / 'vocals.wav'
    instrumental = separated_root / 'no_vocals.wav'
    if not vocals.exists() or not instrumental.exists():
        raise PipelineError('Demucs не создал vocals.wav и/или no_vocals.wav.')

    whisper_cmd = [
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
    ]
    _run(whisper_cmd, log)

    transcript_json = _find_first(transcript_dir, vocals.stem + '.json')
    transcript = read_json(transcript_json)
    transcript = cleanup_transcript_with_llm(cfg, transcript)
    cleaned_json = transcript_dir / 'karaoke.cleaned.json'
    write_json(cleaned_json, transcript)

    lines = transcript_to_lines(transcript)
    if not lines:
        raise PipelineError('WhisperX не вернул сегменты. Проверь язык, качество вокала и ffmpeg.')

    lrc_path = transcript_dir / 'karaoke.lrc'
    lrc_path.write_text(build_lrc(lines), encoding='utf-8')

    word_json = transcript_dir / 'karaoke.words.json'
    write_json(
        word_json,
        {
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
        },
    )

    summary = job_dir / 'README.txt'
    summary.write_text(
        '\n'.join([
            f'Оригинал: {copied_audio}',
            f'Инструментал: {instrumental}',
            f'Вокал: {vocals}',
            f'LRC: {lrc_path}',
            f'Word JSON: {word_json}',
            f'Cleaned JSON: {cleaned_json}',
        ]),
        encoding='utf-8',
    )
    log(f'Готово: {job_dir}')
    return job_dir
