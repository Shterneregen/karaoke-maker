from __future__ import annotations

import tkinter as tk
import tkinter.ttk as ttk
from tkinter.scrolledtext import ScrolledText


def build_generate_tab(app: object) -> None:
    frame = app.tab_generate
    top = ttk.Frame(frame, padding=12)
    top.pack(fill="x")

    ttk.Label(top, text="Локальный генератор караоке", style="Title.TLabel").pack(anchor="w")
    ttk.Label(
        top,
        text="Перетащи файл сюда или выбери через кнопку. Поддерживаются mp3/wav/flac/m4a/aac/ogg.",
    ).pack(anchor="w", pady=(4, 10))

    app.drop_area = tk.Label(top, text="Перетащи аудио сюда", relief="groove", bd=2, height=5)
    app.drop_area.pack(fill="x", pady=(0, 8))

    controls = ttk.Frame(top)
    controls.pack(fill="x", pady=(0, 8))
    ttk.Label(controls, text="Модель Demucs:").pack(side="left")

    app.model_select = ttk.Combobox(
        controls,
        textvariable=app.model_var,
        values=["htdemucs", "mdx_extra"],
        state="readonly",
        width=16,
    )
    app.model_select.pack(side="left", padx=(8, 16))

    actions = ttk.Frame(top)
    actions.pack(fill="x")
    ttk.Button(actions, text="Выбрать файл", command=app.select_audio).pack(side="left")
    ttk.Button(actions, text="Создать караоке", command=app.start_generation).pack(side="left", padx=8)
    ttk.Button(actions, text="Открыть папку результата", command=app.open_last_project).pack(side="left")

    app.audio_var = tk.StringVar(value="Файл не выбран")
    ttk.Label(top, textvariable=app.audio_var).pack(anchor="w", pady=(8, 0))

    progress_frame = ttk.Frame(frame, padding=(12, 0, 12, 12))
    progress_frame.pack(fill="both", expand=True)

    app.status_var = tk.StringVar(value="Ожидание")
    ttk.Label(progress_frame, textvariable=app.status_var).pack(anchor="w", pady=(0, 6))

    app.progress = ttk.Progressbar(progress_frame, mode="indeterminate")
    app.progress.pack(fill="x", pady=(0, 10))

    app.log_box = ScrolledText(progress_frame, height=28, font=("Consolas", 10))
    app.log_box.pack(fill="both", expand=True)
    app.log_box.config(state="disabled")


def build_player_tab(app: object) -> None:
    frame = app.tab_player
    bar = ttk.Frame(frame, padding=12)
    bar.pack(fill="x")

    ttk.Button(bar, text="Открыть проект", command=app.open_project_json).pack(side="left")
    ttk.Button(bar, text="Play", command=app.player_play).pack(side="left", padx=(8, 4))
    ttk.Button(bar, text="Pause", command=app.player_pause).pack(side="left", padx=4)
    ttk.Button(bar, text="Stop", command=app.player_stop).pack(side="left", padx=4)

    app.player_status = tk.StringVar(value="Проект не загружен")
    ttk.Label(bar, textvariable=app.player_status).pack(side="left", padx=12)

    app.current_line = tk.StringVar(value="")
    app.current_words = tk.StringVar(value="")
    app.next_line = tk.StringVar(value="")

    body = ttk.Frame(frame, padding=12)
    body.pack(fill="both", expand=True)
    ttk.Label(body, text="Текущая строка", style="Title.TLabel").pack(anchor="w")
    ttk.Label(
        body,
        textvariable=app.current_line,
        font=("Segoe UI", 20, "bold"),
        wraplength=1000,
        justify="left",
    ).pack(anchor="w", pady=(6, 12))

    ttk.Label(body, text="Подсветка слов").pack(anchor="w")
    ttk.Label(
        body,
        textvariable=app.current_words,
        font=("Segoe UI", 16),
        wraplength=1000,
        justify="left",
    ).pack(anchor="w", pady=(6, 12))

    ttk.Label(body, text="Следующая строка").pack(anchor="w")
    ttk.Label(
        body,
        textvariable=app.next_line,
        font=("Segoe UI", 14),
        wraplength=1000,
        justify="left",
    ).pack(anchor="w", pady=(6, 12))


def build_settings_tab(app: object) -> None:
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
        ttk.Label(outer, text=label).grid(row=idx, column=0, sticky="w", pady=4)
        ttk.Entry(outer, textvariable=var, width=70).grid(row=idx, column=1, sticky="we", pady=4)

    ttk.Separator(outer).grid(row=7, column=0, columnspan=2, sticky="we", pady=10)
    ttk.Label(outer, text="Опциональная LLM-постобработка", style="Title.TLabel").grid(
        row=8, column=0, sticky="w", columnspan=2
    )

    app.llm_enabled_var = tk.BooleanVar(value=app.cfg.llm.enabled)
    app.llm_base_url_var = tk.StringVar(value=app.cfg.llm.base_url)
    app.llm_api_key_var = tk.StringVar(value=app.cfg.llm.api_key)
    app.llm_model_var = tk.StringVar(value=app.cfg.llm.model)

    ttk.Checkbutton(
        outer,
        text="Включить LLM cleanup (используется только если рядом нет lyrics.txt)",
        variable=app.llm_enabled_var,
    ).grid(row=9, column=0, sticky="w", columnspan=2, pady=4)

    ttk.Label(outer, text="Base URL").grid(row=10, column=0, sticky="w", pady=4)
    ttk.Entry(outer, textvariable=app.llm_base_url_var, width=70).grid(row=10, column=1, sticky="we", pady=4)

    ttk.Label(outer, text="API key").grid(row=11, column=0, sticky="w", pady=4)
    ttk.Entry(outer, textvariable=app.llm_api_key_var, width=70, show="*").grid(row=11, column=1, sticky="we", pady=4)

    ttk.Label(outer, text="Model").grid(row=12, column=0, sticky="w", pady=4)
    ttk.Entry(outer, textvariable=app.llm_model_var, width=70).grid(row=12, column=1, sticky="we", pady=4)

    ttk.Button(outer, text="Сохранить настройки", command=app.save_settings).grid(
        row=13, column=0, columnspan=2, sticky="w", pady=12
    )
    outer.columnconfigure(1, weight=1)
