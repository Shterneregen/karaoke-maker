from __future__ import annotations

import tkinter as tk
import tkinter.ttk as ttk
from tkinter.scrolledtext import ScrolledText

SUPPORTED_AUDIO_TEXT = "Перетащи файл сюда или выбери через кнопку. Поддерживаются mp3/wav/flac/m4a/aac/ogg."


def build_generate_tab(app: object) -> None:
    """Собирает вкладку генерации караоке.

    Вкладка отвечает за:
    - выбор входного аудиофайла;
    - запуск пайплайна генерации;
    - отображение прогресса и логов.
    """

    frame = app.tab_generate
    top = ttk.Frame(frame, padding=12)
    top.pack(fill="x")

    ttk.Label(top, text="Локальный генератор караоке", style="Title.TLabel").pack(anchor="w")
    ttk.Label(top, text=SUPPORTED_AUDIO_TEXT).pack(anchor="w", pady=(4, 10))

    # В эту область пользователь может перетащить файл, если установлен tkinterdnd2.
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

    # Лог только для чтения: записи выполняются через app._log().
    app.log_box = ScrolledText(progress_frame, height=28, font=("Consolas", 10))
    app.log_box.pack(fill="both", expand=True)
    app.log_box.config(state="disabled")

