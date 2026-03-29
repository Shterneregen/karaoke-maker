from __future__ import annotations

import tkinter as tk
import tkinter.ttk as ttk
from tkinter import filedialog, messagebox


class PlayerTabController:
    def __init__(self, app: object) -> None:
        self.app = app

    def open_project_json(self) -> None:
        path = filedialog.askopenfilename(
            filetypes=[("Karaoke words JSON", "karaoke.words.json"), ("JSON", "*.json")],
            initialdir=self.app.cfg.output_dir,
        )
        if path:
            self.load_project(path)

    def load_project(self, word_json_path: str) -> None:
        self.app.player_service.load_project(word_json_path, prefer_instrumental=True)
        self.app.player_status.set(f"Загружен проект: {word_json_path}")
        self.app.current_line.set("Нажми Play")
        self.app.current_words.set("")
        self.app.next_line.set("")

    def play(self) -> None:
        try:
            self.app.player_service.play()
            self.app.player_status.set("Воспроизведение")
            self.update_karaoke()
        except Exception as exc:
            messagebox.showerror(self.app.app_title, str(exc))

    def pause(self) -> None:
        try:
            self.app.player_service.pause()
            self.app.player_status.set("Пауза")
        except Exception as exc:
            messagebox.showerror(self.app.app_title, str(exc))

    def stop(self) -> None:
        try:
            self.app.player_service.stop()
        finally:
            self.app.player_status.set("Стоп")
            self.app.current_line.set("")
            self.app.current_words.set("")
            self.app.next_line.set("")

    def update_karaoke(self) -> None:
        try:
            if not self.app.player_service.is_playing():
                return
            snapshot = self.app.player_service.get_snapshot()
            self.app.current_line.set(snapshot.current_line)
            self.app.current_words.set(snapshot.current_words)
            self.app.next_line.set(snapshot.next_line)
            self.app.root.after(50, self.update_karaoke)
        except Exception as exc:
            self.app._log(f"Ошибка плеера: {exc}")


def build_player_tab(app: object) -> PlayerTabController:
    """Собирает вкладку плеера караоке.

    Вкладка показывает текущую строку, подсветку слов и следующую строку,
    используя данные из `karaoke.words.json`.
    """

    frame = app.tab_player
    bar = ttk.Frame(frame, padding=12)
    bar.pack(fill="x")

    controller = PlayerTabController(app)

    ttk.Button(bar, text="Открыть проект", command=controller.open_project_json).pack(side="left")
    ttk.Button(bar, text="Play", command=controller.play).pack(side="left", padx=(8, 4))
    ttk.Button(bar, text="Pause", command=controller.pause).pack(side="left", padx=4)
    ttk.Button(bar, text="Stop", command=controller.stop).pack(side="left", padx=4)

    app.player_status = tk.StringVar(value="Проект не загружен")
    ttk.Label(bar, textvariable=app.player_status).pack(side="left", padx=12)

    # Состояние экрана караоке обновляется методом app._update_karaoke().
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

    return controller

