from __future__ import annotations

import tkinter as tk
import tkinter.ttk as ttk


def build_player_tab(app: object) -> None:
    """Собирает вкладку плеера караоке.

    Вкладка показывает текущую строку, подсветку слов и следующую строку,
    используя данные из `karaoke.words.json`.
    """

    frame = app.tab_player
    bar = ttk.Frame(frame, padding=12)
    bar.pack(fill="x")

    ttk.Button(bar, text="Открыть проект", command=app.open_project_json).pack(side="left")
    ttk.Button(bar, text="Play", command=app.player_play).pack(side="left", padx=(8, 4))
    ttk.Button(bar, text="Pause", command=app.player_pause).pack(side="left", padx=4)
    ttk.Button(bar, text="Stop", command=app.player_stop).pack(side="left", padx=4)

    app.player_status = tk.StringVar(value="Проект не загружен")
    ttk.Label(bar, textvariable=app.player_status).pack(side="left", padx=12)

    # Состояние экрана караоке обновляется из app_handlers.update_karaoke().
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

