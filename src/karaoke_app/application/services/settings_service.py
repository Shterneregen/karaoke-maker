from __future__ import annotations

from dataclasses import dataclass

from karaoke_app.core.config import AppConfig, save_config
from karaoke_app.core.helpers import ensure_dir


@dataclass
class SettingsInput:
    language: str
    whisper_model: str
    demucs_model: str
    device: str
    compute_type: str
    output_dir: str
    llm_enabled: bool
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    alignment: str = "Automatic"


class SettingsService:
    """Apply and save application settings."""

    def __init__(self, cfg: AppConfig) -> None:
        self.cfg = cfg

    def apply(self, data: SettingsInput) -> AppConfig:
        self.cfg.alignment = data.alignment
        self.cfg.language = data.language.strip() or "en"
        self.cfg.whisper_model = data.whisper_model.strip() or "small"
        self.cfg.demucs_model = data.demucs_model.strip() or "htdemucs"
        self.cfg.device = data.device.strip() or "auto"
        self.cfg.compute_type = data.compute_type.strip() or "float16"
        self.cfg.output_dir = data.output_dir.strip() or self.cfg.output_dir
        self.cfg.llm.enabled = bool(data.llm_enabled)
        self.cfg.llm.base_url = data.llm_base_url.strip()
        self.cfg.llm.api_key = data.llm_api_key.strip()
        self.cfg.llm.model = data.llm_model.strip()

        ensure_dir(self.cfg.output_dir)
        save_config(self.cfg)
        return self.cfg

