from __future__ import annotations

import os
import threading
import tkinter as tk
import tkinter.ttk as ttk
from pathlib import Path
from tkinter import filedialog, messagebox
from tkinter.scrolledtext import ScrolledText

from pipeline import generate_karaoke

SUPPORTED_AUDIO_TEXT = "Перетащи файл сюда или выбери через кнопку. Поддерживаются mp3/wav/flac/m4a/aac/ogg."


class GenerateTabController:
    def __init__(self, app: object) -> None:
        self.app = app

    def bind_dnd(self) -> None:
        if self.app._tk_dnd and self.app._dnd_files:
            self.app.drop_area.drop_target_register(self.app._dnd_files)
            self.app.drop_area.dnd_bind("<<Drop>>", self.on_drop)
            return

        self.app.drop_area.config(
            text="Drag & drop доступен после установки tkinterdnd2\nСейчас используй кнопку выбора файла."
        )

    def on_drop(self, event: object) -> None:
        data = getattr(event, "data", "")
        if data:
            self.set_audio(str(data).strip("{}"))

    def select_audio(self) -> None:
        path = filedialog.askopenfilename(filetypes=[("Audio", "*.mp3 *.wav *.flac *.m4a *.aac *.ogg")])
        if path:
            self.set_audio(path)

    def set_audio(self, path: str) -> None:
        self.app.selected_audio = path
        self.app.audio_var.set(path)
        self.app.status_var.set("Файл выбран")
        self.app._log(f"Выбран файл: {path}")

    def start_generation(self) -> None:
        if not self.app.selected_audio:
            messagebox.showwarning(self.app.app_title, "Сначала выбери аудиофайл.")
            return
        if self.app.job_thread and self.app.job_thread.is_alive():
            messagebox.showinfo(self.app.app_title, "Генерация уже выполняется.")
            return

        self.app.progress.start(10)
        self.app.status_var.set("Идёт генерация...")
        self.app.log_box.config(state="normal")
        self.app.log_box.delete("1.0", "end")
        self.app.log_box.config(state="disabled")

        def worker() -> None:
            try:
                model_name = self.app.model_var.get().strip() or "htdemucs"
                project_dir = generate_karaoke(
                    self.app.selected_audio,
                    self.app.cfg,
                    self.app.log_queue.put,
                    model_name=model_name,
                )
                self.app.last_project_dir = project_dir
                self.app.log_queue.put(f"__DONE__::{project_dir}")
            except Exception as exc:
                self.app.log_queue.put(f"__ERROR__::{exc}")

        self.app.job_thread = threading.Thread(target=worker, daemon=True)
        self.app.job_thread.start()

    def open_last_project(self) -> None:
        if not self.app.last_project_dir:
            messagebox.showinfo(self.app.app_title, "Пока нет готового проекта.")
            return
        try:
            os.startfile(str(self.app.last_project_dir))  # type: ignore[attr-defined]
        except Exception as exc:
            messagebox.showerror(self.app.app_title, f"Не удалось открыть папку: {exc}")

    def auto_load_project(self, project_dir: Path) -> None:
        word_json = project_dir / "transcript" / "karaoke.words.json"
        if word_json.exists():
            try:
                self.app.player_tab_controller.load_project(str(word_json))
            except Exception as exc:
                self.app._log(f"Автозагрузка проекта не удалась: {exc}")


def build_generate_tab(app: object) -> GenerateTabController:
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
    controller = GenerateTabController(app)

    ttk.Button(actions, text="Выбрать файл", command=controller.select_audio).pack(side="left")
    ttk.Button(actions, text="Создать караоке", command=controller.start_generation).pack(side="left", padx=8)
    ttk.Button(actions, text="Открыть папку результата", command=controller.open_last_project).pack(side="left")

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

    return controller

