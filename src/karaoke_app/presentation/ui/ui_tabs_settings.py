from __future__ import annotations

import tkinter as tk
import tkinter.ttk as ttk
from tkinter import messagebox

from karaoke_app.application.services import SettingsInput

LLM_FALLBACK_NOTE = "Enable LLM cleanup when no matching lyrics file is available"


def _add_labeled_entry(parent: ttk.Frame, row: int, label: str, var: tk.Variable, *, show: str | None = None) -> None:
    """Add a label and an input field to the specified grid row."""

    ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=4)
    entry_kwargs = {"textvariable": var, "width": 70}
    if show is not None:
        entry_kwargs["show"] = show
    ttk.Entry(parent, **entry_kwargs).grid(row=row, column=1, sticky="we", pady=4)


class SettingsTabController:
    def __init__(self, app: object) -> None:
        self.app = app

    def save_settings(self) -> None:
        data = SettingsInput(
            alignment=self.app.alignment_var.get(),
            language=self.app.language_var.get(),
            whisper_model=self.app.whisper_model_var.get(),
            demucs_model=self.app.demucs_model_var.get(),
            device=self.app.device_var.get(),
            compute_type=self.app.compute_var.get(),
            output_dir=self.app.output_var.get(),
            llm_enabled=bool(self.app.llm_enabled_var.get()),
            llm_base_url=self.app.llm_base_url_var.get(),
            llm_api_key=self.app.llm_api_key_var.get(),
            llm_model=self.app.llm_model_var.get(),
        )
        self.app.cfg = self.app.settings_service.apply(data)
        messagebox.showinfo(self.app.app_title, "Settings saved.")


def build_settings_tab(app: object) -> SettingsTabController:
    """Build the application settings tab.

    Configure transcription, source separation, device and output settings
    as well as optional LLM cleanup.
    """

    frame = app.tab_settings
    outer = ttk.Frame(frame, padding=12)
    outer.pack(fill="both", expand=True)

    ttk.Label(outer, text="General settings", style="Title.TLabel").grid(row=0, column=0, sticky="w", columnspan=2)

    app.language_var = tk.StringVar(value=app.cfg.language)
    app.whisper_model_var = tk.StringVar(value=app.cfg.whisper_model)
    app.demucs_model_var = tk.StringVar(value=app.cfg.demucs_model)
    app.device_var = tk.StringVar(value=app.cfg.device)
    app.compute_var = tk.StringVar(value=app.cfg.compute_type)
    app.output_var = tk.StringVar(value=app.cfg.output_dir)

    rows = [
        ("Transcription language", app.language_var),
        ("Whisper model", app.whisper_model_var),
        ("Demucs model", app.demucs_model_var),
        ("Device", app.device_var),
        ("Compute type", app.compute_var),
        ("Output folder", app.output_var),
    ]

    for idx, (label, var) in enumerate(rows, start=1):
        _add_labeled_entry(outer, idx, label, var)

    app.alignment_var = tk.StringVar(value=app.cfg.alignment)
    ttk.Label(outer, text="Lyrics alignment").grid(row=7, column=0, sticky="w", pady=4)
    ttk.Combobox(outer, textvariable=app.alignment_var, state="readonly",
                 values=("Automatic", "Forced Alignment", "Whisper")).grid(row=7, column=1, sticky="we")
    ttk.Label(outer, text="Optional LLM cleanup", style="Title.TLabel").grid(
        row=8, column=0, sticky="w", columnspan=2
    )

    app.llm_enabled_var = tk.BooleanVar(value=app.cfg.llm.enabled)
    app.llm_base_url_var = tk.StringVar(value=app.cfg.llm.base_url)
    app.llm_api_key_var = tk.StringVar(value=app.cfg.llm.api_key)
    app.llm_model_var = tk.StringVar(value=app.cfg.llm.model)

    # Only use the LLM when the audio file has no matching lyrics file.
    ttk.Checkbutton(
        outer,
        text=LLM_FALLBACK_NOTE,
        variable=app.llm_enabled_var,
    ).grid(row=9, column=0, sticky="w", columnspan=2, pady=4)

    _add_labeled_entry(outer, 10, "Base URL", app.llm_base_url_var)
    _add_labeled_entry(outer, 11, "API key", app.llm_api_key_var, show="*")
    _add_labeled_entry(outer, 12, "Model", app.llm_model_var)

    controller = SettingsTabController(app)

    ttk.Button(outer, text="Save settings", command=controller.save_settings).grid(
        row=13, column=0, columnspan=2, sticky="w", pady=12
    )
    outer.columnconfigure(1, weight=1)

    return controller

