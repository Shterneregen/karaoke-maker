from __future__ import annotations

import tkinter as tk
import tkinter.ttk as ttk
from tkinter import messagebox

from config import save_config
from helpers import ensure_dir

LLM_FALLBACK_NOTE = "Включить LLM cleanup (используется только если рядом нет lyrics.txt)"


def _add_labeled_entry(parent: ttk.Frame, row: int, label: str, var: tk.Variable, *, show: str | None = None) -> None:
    """Добавляет пару: текстовая метка + поле ввода в указанную строку grid."""

    ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=4)
    entry_kwargs = {"textvariable": var, "width": 70}
    if show is not None:
        entry_kwargs["show"] = show
    ttk.Entry(parent, **entry_kwargs).grid(row=row, column=1, sticky="we", pady=4)


class SettingsTabController:
    def __init__(self, app: object) -> None:
        self.app = app

    def save_settings(self) -> None:
        self.app.cfg.language = self.app.language_var.get().strip() or "ru"
        self.app.cfg.whisper_model = self.app.whisper_model_var.get().strip() or "small"
        self.app.cfg.demucs_model = self.app.demucs_model_var.get().strip() or "htdemucs"
        self.app.cfg.device = self.app.device_var.get().strip() or "auto"
        self.app.cfg.compute_type = self.app.compute_var.get().strip() or "float16"
        self.app.cfg.output_dir = self.app.output_var.get().strip() or self.app.cfg.output_dir
        self.app.cfg.llm.enabled = bool(self.app.llm_enabled_var.get())
        self.app.cfg.llm.base_url = self.app.llm_base_url_var.get().strip()
        self.app.cfg.llm.api_key = self.app.llm_api_key_var.get().strip()
        self.app.cfg.llm.model = self.app.llm_model_var.get().strip()

        ensure_dir(self.app.cfg.output_dir)
        save_config(self.app.cfg)
        messagebox.showinfo(self.app.app_title, "Настройки сохранены.")


def build_settings_tab(app: object) -> SettingsTabController:
    """Собирает вкладку настроек приложения.

    Здесь редактируются параметры пайплайна (WhisperX/Demucs/device/output)
    и опциональные настройки LLM-постобработки.
    """

    frame = app.tab_settings
    outer = ttk.Frame(frame, padding=12)
    outer.pack(fill="both", expand=True)

    ttk.Label(outer, text="Основные настройки", style="Title.TLabel").grid(row=0, column=0, sticky="w", columnspan=2)

    app.language_var = tk.StringVar(value=app.cfg.language)
    app.whisper_model_var = tk.StringVar(value=app.cfg.whisper_model)
    app.demucs_model_var = tk.StringVar(value=app.cfg.demucs_model)
    app.device_var = tk.StringVar(value=app.cfg.device)
    app.compute_var = tk.StringVar(value=app.cfg.compute_type)
    app.output_var = tk.StringVar(value=app.cfg.output_dir)

    rows = [
        ("Язык", app.language_var),
        ("WhisperX модель", app.whisper_model_var),
        ("Demucs модель", app.demucs_model_var),
        ("Device", app.device_var),
        ("Compute type", app.compute_var),
        ("Папка результатов", app.output_var),
    ]

    for idx, (label, var) in enumerate(rows, start=1):
        _add_labeled_entry(outer, idx, label, var)

    ttk.Separator(outer).grid(row=7, column=0, columnspan=2, sticky="we", pady=10)
    ttk.Label(outer, text="Опциональная LLM-постобработка", style="Title.TLabel").grid(
        row=8, column=0, sticky="w", columnspan=2
    )

    app.llm_enabled_var = tk.BooleanVar(value=app.cfg.llm.enabled)
    app.llm_base_url_var = tk.StringVar(value=app.cfg.llm.base_url)
    app.llm_api_key_var = tk.StringVar(value=app.cfg.llm.api_key)
    app.llm_model_var = tk.StringVar(value=app.cfg.llm.model)

    # LLM доступен только как fallback, когда нет lyrics.txt, согласно правилам проекта.
    ttk.Checkbutton(
        outer,
        text=LLM_FALLBACK_NOTE,
        variable=app.llm_enabled_var,
    ).grid(row=9, column=0, sticky="w", columnspan=2, pady=4)

    _add_labeled_entry(outer, 10, "Base URL", app.llm_base_url_var)
    _add_labeled_entry(outer, 11, "API key", app.llm_api_key_var, show="*")
    _add_labeled_entry(outer, 12, "Model", app.llm_model_var)

    controller = SettingsTabController(app)

    ttk.Button(outer, text="Сохранить настройки", command=controller.save_settings).grid(
        row=13, column=0, columnspan=2, sticky="w", pady=12
    )
    outer.columnconfigure(1, weight=1)

    return controller

