from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
import tkinter.ttk as ttk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox
from tkinter.scrolledtext import ScrolledText

from config import load_config, save_config
from helpers import ensure_dir
from pipeline import generate_karaoke
from player import KaraokePlayer

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD  # type: ignore
except Exception:
    DND_FILES = None
    TkinterDnD = None

APP_TITLE = "Karaoke"


class App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1100x760")

        self.cfg = load_config()
        ensure_dir(self.cfg.output_dir)

        self.log_queue: queue.Queue[str] = queue.Queue()
        self.job_thread: threading.Thread | None = None
        self.selected_audio: str | None = None
        self.last_project_dir: Path | None = None
        self.player = KaraokePlayer()

        log_dir = Path("logs")
        log_dir.mkdir(exist_ok=True)
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        self.log_file_path = log_dir / f"log_{timestamp}.txt"

        self.model_var = tk.StringVar(value=self.cfg.demucs_model or "htdemucs")

        self._build_ui()
        self._bind_dnd()
        self._poll_log_queue()
        self._refresh_player_view()

    def _build_ui(self) -> None:
        style = ttk.Style()
        style.configure("Title.TLabel", font=("Segoe UI", 14, "bold"))

        notebook = ttk.Notebook(self.root)
        notebook.pack(fill="both", expand=True)

        self.tab_generate = ttk.Frame(notebook)
        self.tab_player = ttk.Frame(notebook)
        self.tab_settings = ttk.Frame(notebook)

        notebook.add(self.tab_generate, text="Генерация")
        notebook.add(self.tab_player, text="Плеер")
        notebook.add(self.tab_settings, text="Настройки")

        self._build_generate_tab()
        self._build_player_tab()
        self._build_settings_tab()

    def _build_generate_tab(self) -> None:
        frame = self.tab_generate

        top = ttk.Frame(frame, padding=12)
        top.pack(fill="x")

        ttk.Label(top, text="Локальный генератор караоке", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            top,
            text="Перетащи файл сюда или выбери через кнопку. Поддерживаются mp3/wav/flac/m4a/aac/ogg.",
        ).pack(anchor="w", pady=(4, 10))

        self.drop_area = tk.Label(top, text="Перетащи аудио сюда", relief="groove", bd=2, height=5)
        self.drop_area.pack(fill="x", pady=(0, 8))

        controls = ttk.Frame(top)
        controls.pack(fill="x", pady=(0, 8))

        ttk.Label(controls, text="Модель Demucs:").pack(side="left")
        self.model_select = ttk.Combobox(
            controls,
            textvariable=self.model_var,
            values=["htdemucs", "mdx_extra"],
            state="readonly",
            width=16,
        )
        self.model_select.pack(side="left", padx=(8, 16))

        actions = ttk.Frame(top)
        actions.pack(fill="x")

        ttk.Button(actions, text="Выбрать файл", command=self.select_audio).pack(side="left")
        ttk.Button(actions, text="Создать караоке", command=self.start_generation).pack(side="left", padx=8)
        ttk.Button(actions, text="Открыть папку результата", command=self.open_last_project).pack(side="left")

        self.audio_var = tk.StringVar(value="Файл не выбран")
        ttk.Label(top, textvariable=self.audio_var).pack(anchor="w", pady=(8, 0))

        progress_frame = ttk.Frame(frame, padding=(12, 0, 12, 12))
        progress_frame.pack(fill="both", expand=True)

        self.status_var = tk.StringVar(value="Ожидание")
        ttk.Label(progress_frame, textvariable=self.status_var).pack(anchor="w", pady=(0, 6))

        self.progress = ttk.Progressbar(progress_frame, mode="indeterminate")
        self.progress.pack(fill="x", pady=(0, 10))

        self.log_box = ScrolledText(progress_frame, height=28, font=("Consolas", 10))
        self.log_box.pack(fill="both", expand=True)
        self.log_box.config(state="disabled")

    def _build_player_tab(self) -> None:
        frame = self.tab_player

        bar = ttk.Frame(frame, padding=12)
        bar.pack(fill="x")

        ttk.Button(bar, text="Открыть проект", command=self.open_project_json).pack(side="left")
        ttk.Button(bar, text="Play", command=self.player_play).pack(side="left", padx=(8, 4))
        ttk.Button(bar, text="Pause", command=self.player_pause).pack(side="left", padx=4)
        ttk.Button(bar, text="Stop", command=self.player_stop).pack(side="left", padx=4)

        self.player_status = tk.StringVar(value="Проект не загружен")
        ttk.Label(bar, textvariable=self.player_status).pack(side="left", padx=12)

        self.current_line = tk.StringVar(value="")
        self.current_words = tk.StringVar(value="")
        self.next_line = tk.StringVar(value="")

        body = ttk.Frame(frame, padding=12)
        body.pack(fill="both", expand=True)

        ttk.Label(body, text="Текущая строка", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            body,
            textvariable=self.current_line,
            font=("Segoe UI", 20, "bold"),
            wraplength=1000,
            justify="left",
        ).pack(anchor="w", pady=(6, 12))

        ttk.Label(body, text="Подсветка слов").pack(anchor="w")
        ttk.Label(
            body,
            textvariable=self.current_words,
            font=("Segoe UI", 16),
            wraplength=1000,
            justify="left",
        ).pack(anchor="w", pady=(6, 12))

        ttk.Label(body, text="Следующая строка").pack(anchor="w")
        ttk.Label(
            body,
            textvariable=self.next_line,
            font=("Segoe UI", 14),
            wraplength=1000,
            justify="left",
        ).pack(anchor="w", pady=(6, 12))

    def _build_settings_tab(self) -> None:
        frame = self.tab_settings
        outer = ttk.Frame(frame, padding=12)
        outer.pack(fill="both", expand=True)

        ttk.Label(outer, text="Основные настройки", style="Title.TLabel").grid(
            row=0, column=0, sticky="w", columnspan=2
        )

        self.language_var = tk.StringVar(value=self.cfg.language)
        self.whisper_model_var = tk.StringVar(value=self.cfg.whisper_model)
        self.demucs_model_var = tk.StringVar(value=self.cfg.demucs_model)
        self.device_var = tk.StringVar(value=self.cfg.device)
        self.compute_var = tk.StringVar(value=self.cfg.compute_type)
        self.output_var = tk.StringVar(value=self.cfg.output_dir)

        rows = [
            ("Язык", self.language_var),
            ("WhisperX модель", self.whisper_model_var),
            ("Demucs модель", self.demucs_model_var),
            ("Device", self.device_var),
            ("Compute type", self.compute_var),
            ("Папка результатов", self.output_var),
        ]

        for idx, (label, var) in enumerate(rows, start=1):
            ttk.Label(outer, text=label).grid(row=idx, column=0, sticky="w", pady=4)
            ttk.Entry(outer, textvariable=var, width=70).grid(row=idx, column=1, sticky="we", pady=4)

        ttk.Separator(outer).grid(row=7, column=0, columnspan=2, sticky="we", pady=10)

        ttk.Label(outer, text="Опциональная LLM-постобработка", style="Title.TLabel").grid(
            row=8, column=0, sticky="w", columnspan=2
        )

        self.llm_enabled_var = tk.BooleanVar(value=self.cfg.llm.enabled)
        self.llm_base_url_var = tk.StringVar(value=self.cfg.llm.base_url)
        self.llm_api_key_var = tk.StringVar(value=self.cfg.llm.api_key)
        self.llm_model_var = tk.StringVar(value=self.cfg.llm.model)

        ttk.Checkbutton(
            outer,
            text="Включить LLM cleanup",
            variable=self.llm_enabled_var,
        ).grid(row=9, column=0, sticky="w", columnspan=2, pady=4)

        ttk.Label(outer, text="Base URL").grid(row=10, column=0, sticky="w", pady=4)
        ttk.Entry(outer, textvariable=self.llm_base_url_var, width=70).grid(
            row=10, column=1, sticky="we", pady=4
        )

        ttk.Label(outer, text="API key").grid(row=11, column=0, sticky="w", pady=4)
        ttk.Entry(outer, textvariable=self.llm_api_key_var, width=70, show="*").grid(
            row=11, column=1, sticky="we", pady=4
        )

        ttk.Label(outer, text="Model").grid(row=12, column=0, sticky="w", pady=4)
        ttk.Entry(outer, textvariable=self.llm_model_var, width=70).grid(
            row=12, column=1, sticky="we", pady=4
        )

        ttk.Button(outer, text="Сохранить настройки", command=self.save_settings).grid(
            row=13, column=0, columnspan=2, sticky="w", pady=12
        )

        outer.columnconfigure(1, weight=1)

    def _bind_dnd(self) -> None:
        if TkinterDnD and DND_FILES:
            self.drop_area.drop_target_register(DND_FILES)
            self.drop_area.dnd_bind("<<Drop>>", self._on_drop)
        else:
            self.drop_area.config(
                text="Drag & drop доступен после установки tkinterdnd2\nСейчас используй кнопку выбора файла."
            )

    def _on_drop(self, event: object) -> None:
        data = getattr(event, "data", "")
        if not data:
            return
        path = str(data).strip("{}")
        self.set_audio(path)

    def select_audio(self) -> None:
        path = filedialog.askopenfilename(
            filetypes=[("Audio", "*.mp3 *.wav *.flac *.m4a *.aac *.ogg")]
        )
        if path:
            self.set_audio(path)

    def set_audio(self, path: str) -> None:
        self.selected_audio = path
        self.audio_var.set(path)
        self.status_var.set("Файл выбран")
        self._log(f"Выбран файл: {path}")

    def save_settings(self) -> None:
        self.cfg.language = self.language_var.get().strip() or "ru"
        self.cfg.whisper_model = self.whisper_model_var.get().strip() or "small"
        self.cfg.demucs_model = self.demucs_model_var.get().strip() or "htdemucs"
        self.cfg.device = self.device_var.get().strip() or "auto"
        self.cfg.compute_type = self.compute_var.get().strip() or "float16"
        self.cfg.output_dir = self.output_var.get().strip() or self.cfg.output_dir
        self.cfg.llm.enabled = bool(self.llm_enabled_var.get())
        self.cfg.llm.base_url = self.llm_base_url_var.get().strip()
        self.cfg.llm.api_key = self.llm_api_key_var.get().strip()
        self.cfg.llm.model = self.llm_model_var.get().strip()

        ensure_dir(self.cfg.output_dir)
        save_config(self.cfg)
        messagebox.showinfo(APP_TITLE, "Настройки сохранены.")

    def start_generation(self) -> None:
        if not self.selected_audio:
            messagebox.showwarning(APP_TITLE, "Сначала выбери аудиофайл.")
            return

        if self.job_thread and self.job_thread.is_alive():
            messagebox.showinfo(APP_TITLE, "Генерация уже выполняется.")
            return

        self.progress.start(10)
        self.status_var.set("Идёт генерация...")

        self.log_box.config(state="normal")
        self.log_box.delete("1.0", tk.END)
        self.log_box.config(state="disabled")

        def worker() -> None:
            try:
                model_name = self.model_var.get().strip() or "htdemucs"
                project_dir = generate_karaoke(
                    self.selected_audio,
                    self.cfg,
                    self.log_queue.put,
                    model_name=model_name,
                )
                self.last_project_dir = project_dir
                self.log_queue.put(f"__DONE__::{project_dir}")
            except Exception as exc:
                self.log_queue.put(f"__ERROR__::{exc}")

        self.job_thread = threading.Thread(target=worker, daemon=True)
        self.job_thread.start()

    def _poll_log_queue(self) -> None:
        try:
            while True:
                msg = self.log_queue.get_nowait()

                if msg.startswith("__DONE__::"):
                    project_dir = Path(msg.split("::", 1)[1])
                    self.progress.stop()
                    self.status_var.set(f"Готово: {project_dir}")
                    self._log(f"Готово: {project_dir}")
                    self._auto_load_project(project_dir)
                    messagebox.showinfo(APP_TITLE, f"Караоке создано:\n{project_dir}")

                elif msg.startswith("__ERROR__::"):
                    self.progress.stop()
                    self.status_var.set("Ошибка")
                    err = msg.split("::", 1)[1]
                    self._log("ОШИБКА: " + err)
                    messagebox.showerror(APP_TITLE, err)

                else:
                    self._log(msg)

        except queue.Empty:
            pass

        self.root.after(150, self._poll_log_queue)

    def _log(self, text: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {text}"

        self.log_box.config(state="normal")
        self.log_box.insert("end", line + "\n")
        self.log_box.see("end")
        self.log_box.config(state="disabled")

        with open(self.log_file_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def open_last_project(self) -> None:
        if not self.last_project_dir:
            messagebox.showinfo(APP_TITLE, "Пока нет готового проекта.")
            return

        path = str(self.last_project_dir)
        try:
            import os
            os.startfile(path)  # type: ignore[attr-defined]
        except Exception as exc:
            messagebox.showerror(APP_TITLE, f"Не удалось открыть папку: {exc}")

    def open_project_json(self) -> None:
        path = filedialog.askopenfilename(
            filetypes=[("Word JSON", "*.json")],
            initialdir=self.cfg.output_dir,
        )
        if path:
            self.load_project(path)

    def _auto_load_project(self, project_dir: Path) -> None:
        word_json = project_dir / "transcript" / "karaoke.words.json"
        if word_json.exists():
            self.load_project(str(word_json))

    def load_project(self, word_json_path: str) -> None:
        try:
            self.player.load_project(word_json_path, prefer_instrumental=True)
            self.player_status.set(f"Загружен проект: {word_json_path}")
            self.current_line.set("Нажми Play")
            self.current_words.set("")
            self.next_line.set("")
        except Exception as exc:
            messagebox.showerror(APP_TITLE, f"Не удалось открыть проект: {exc}")

    def player_play(self) -> None:
        try:
            self.player.play()
            self.player_status.set("Воспроизведение")
            self._update_karaoke()
        except Exception as exc:
            messagebox.showerror(APP_TITLE, str(exc))

    def player_pause(self) -> None:
        try:
            self.player.pause()
            self.player_status.set("Пауза")
        except Exception as exc:
            messagebox.showerror(APP_TITLE, str(exc))

    def player_stop(self) -> None:
        try:
            self.player.stop()
        finally:
            self.player_status.set("Стоп")
            self.current_line.set("")
            self.current_words.set("")
            self.next_line.set("")

    def _refresh_player_view(self) -> None:
        # Оставляем как страховочный цикл для совместимости со старой логикой player.py
        try:
            if hasattr(self.player, "lines") and self.player.lines and hasattr(self.player,
                                                                               "is_busy") and self.player.is_busy():
                idx = self.player.current_line_index()
                line = self.player.lines[idx]
                next_line = self.player.lines[idx + 1]["text"] if idx + 1 < len(self.player.lines) else ""
                now = self.player.position()

                highlighted: list[str] = []
                for word in line.get("words", []):
                    token = word.get("word", "")
                    start = float(word.get("start", line.get("start", 0.0)))
                    end = float(word.get("end", start))
                    if start <= now <= end:
                        highlighted.append(f"[{token}]")
                    elif now > end:
                        highlighted.append(token.upper())
                    else:
                        highlighted.append(token)

                self.current_line.set(line.get("text", ""))
                self.current_words.set(" ".join(highlighted))
                self.next_line.set(next_line)
        except Exception:
            pass

        self.root.after(60, self._refresh_player_view)

    def _update_karaoke(self) -> None:
        try:
            if not self.player.is_playing():
                return

            current, next_words = self.player.get_current_state()

            highlighted_tokens: list[str] = []
            plain_tokens: list[str] = []

            for word, active in current:
                token = word.strip()
                if not token:
                    continue

                plain_tokens.append(token)
                if active:
                    highlighted_tokens.append(f"[{token}]")
                else:
                    highlighted_tokens.append(token)

            self.current_line.set(" ".join(plain_tokens).strip())
            self.current_words.set(" ".join(highlighted_tokens).strip())
            self.next_line.set(" ".join(next_words).strip())

            self.root.after(50, self._update_karaoke)

        except Exception as exc:
            self._log(f"Ошибка обновления плеера: {exc}")


def main() -> None:
    root_cls = TkinterDnD.Tk if TkinterDnD else tk.Tk
    root = root_cls()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
