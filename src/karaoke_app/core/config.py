from __future__ import annotations

import json
import sys
import logging
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Any

APP_DIR = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[3]
CONFIG_PATH = APP_DIR / 'config.json'
PORTABLE = (APP_DIR / "portable.json").is_file()
DEFAULT_OUTPUT_DIR = APP_DIR / ("projects" if PORTABLE else "output")


@dataclass
class LLMConfig:
    enabled: bool = False
    base_url: str = 'http://localhost:1234/v1'
    api_key: str = 'lm-studio'
    model: str = 'qwen2.5-7b-instruct-1m'
    cleanup_prompt: str = (
        'You are a karaoke text correction engine. You receive JSON with speech recognition segments. '
        'Fix obvious ASR spelling errors, keep the same language, do not add words, do not remove words, '
        'do not change word order, do not change timestamps. Return JSON only.'
    )


@dataclass
class AppConfig:
    demucs_model: str = 'htdemucs'
    whisper_model: str = 'small'
    language: str = 'en'
    output_dir: str = str(DEFAULT_OUTPUT_DIR)
    device: str = 'auto'
    compute_type: str = 'float16'
    ffmpeg_on_path: bool = True
    llm: LLMConfig = field(default_factory=LLMConfig)
    alignment: str = 'Automatic'


def _merge_dict(base: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    for key, value in incoming.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            base[key] = _merge_dict(base[key], value)
        else:
            base[key] = value
    return base


def _load_raw_config() -> dict[str, Any]:
    """Load config.json safely.

    Return an empty dictionary for missing or malformed JSON
    so the application can start with default settings.
    """

    if not CONFIG_PATH.exists():
        return {}

    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return {}

    return raw if isinstance(raw, dict) else {}


def load_config() -> AppConfig:
    cfg = AppConfig()

    raw = _load_raw_config()
    if not raw:
        return cfg

    merged = _merge_dict(asdict(cfg), raw)
    if PORTABLE:
        merged["output_dir"] = str(APP_DIR / merged["output_dir"])
    llm_payload = merged.get('llm')
    if not isinstance(llm_payload, dict):
        llm_payload = asdict(LLMConfig())

    known = asdict(LLMConfig())
    unknown = llm_payload.keys() - known.keys()
    if unknown:
        logging.getLogger(__name__).warning("Ignoring unknown LLM settings: %s", sorted(unknown))
        llm_payload = {key: value for key, value in llm_payload.items() if key in known}

    return AppConfig(
        demucs_model=merged['demucs_model'],
        whisper_model=merged['whisper_model'],
        language=merged['language'],
        output_dir=merged['output_dir'],
        device=merged['device'],
        compute_type=merged['compute_type'],
        ffmpeg_on_path=merged['ffmpeg_on_path'],
        llm=LLMConfig(**llm_payload),
        alignment=merged['alignment'],
    )


def save_config(cfg: AppConfig) -> None:
    data = asdict(cfg)
    if PORTABLE and Path(cfg.output_dir).is_relative_to(APP_DIR):
        data["output_dir"] = str(Path(cfg.output_dir).relative_to(APP_DIR))
    CONFIG_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')

