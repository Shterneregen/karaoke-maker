from __future__ import annotations

import os
import queue
import sys
import threading
import tkinter as tk
import tkinter.ttk as ttk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox

from config import load_config
from config import save_config
from helpers import ensure_dir
from pipeline import generate_karaoke
from player import KaraokePlayer
from ui.ui_tabs import build_generate_tab, build_player_tab, build_settings_tab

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
        self.app_title = APP_TITLE
        self._dnd_files = DND_FILES
        self._tk_dnd = TkinterDnD
        self._build_ui()
        self._bind_dnd()
        self._poll_log_queue()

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
        build_generate_tab(self)
        build_player_tab(self)
        build_settings_tab(self)

    def _bind_dnd(self) -> None:
        if self._tk_dnd and self._dnd_files:
            self.drop_area.drop_target_register(self._dnd_files)
            self.drop_area.dnd_bind("<<Drop>>", self._on_drop)
            return

        self.drop_area.config(
            text="Drag & drop доступен после установки tkinterdnd2\nСейчас используй кнопку выбора файла."
        )

    def _on_drop(self, event: object) -> None:
        data = getattr(event, "data", "")
        if data:
            self.set_audio(str(data).strip("{}"))

    def select_audio(self) -> None:
        path = filedialog.askopenfilename(filetypes=[("Audio", "*.mp3 *.wav *.flac *.m4a *.aac *.ogg")])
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
        messagebox.showinfo(self.app_title, "Настройки сохранены.")

    def start_generation(self) -> None:
        if not self.selected_audio:
            messagebox.showwarning(self.app_title, "Сначала выбери аудиофайл.")
            return
        if self.job_thread and self.job_thread.is_alive():
            messagebox.showinfo(self.app_title, "Генерация уже выполняется.")
            return

        self.progress.start(10)
        self.status_var.set("Идёт генерация...")
        self.log_box.config(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.config(state="disabled")

        def worker() -> None:
            try:
                model_name = self.model_var.get().strip() or "htdemucs"
                project_dir = generate_karaoke(self.selected_audio, self.cfg, self.log_queue.put, model_name=model_name)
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
                    messagebox.showinfo(self.app_title, f"Караоке создано:\n{project_dir}")
                elif msg.startswith("__ERROR__::"):
                    self.progress.stop()
                    self.status_var.set("Ошибка")
                    err = msg.split("::", 1)[1]
                    self._log("ОШИБКА: " + err)
                    messagebox.showerror(self.app_title, err)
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
            messagebox.showinfo(self.app_title, "Пока нет готового проекта.")
            return
        try:
            os.startfile(str(self.last_project_dir))  # type: ignore[attr-defined]
        except Exception as exc:
            messagebox.showerror(self.app_title, f"Не удалось открыть папку: {exc}")

    def open_project_json(self) -> None:
        path = filedialog.askopenfilename(
            filetypes=[("Karaoke words JSON", "karaoke.words.json"), ("JSON", "*.json")],
            initialdir=self.cfg.output_dir,
        )
        if path:
            self.load_project(path)

    def _auto_load_project(self, project_dir: Path) -> None:
        word_json = project_dir / "transcript" / "karaoke.words.json"
        if word_json.exists():
            try:
                self.load_project(str(word_json))
            except Exception as exc:
                self._log(f"Автозагрузка проекта не удалась: {exc}")

    def load_project(self, word_json_path: str) -> None:
        self.player.load_project(word_json_path, prefer_instrumental=True)
        self.player_status.set(f"Загружен проект: {word_json_path}")
        self.current_line.set("Нажми Play")
        self.current_words.set("")
        self.next_line.set("")

    def player_play(self) -> None:
        try:
            self.player.play()
            self.player_status.set("Воспроизведение")
            self._update_karaoke()
        except Exception as exc:
            messagebox.showerror(self.app_title, str(exc))

    def player_pause(self) -> None:
        try:
            self.player.pause()
            self.player_status.set("Пауза")
        except Exception as exc:
            messagebox.showerror(self.app_title, str(exc))

    def player_stop(self) -> None:
        try:
            self.player.stop()
        finally:
            self.player_status.set("Стоп")
            self.current_line.set("")
            self.current_words.set("")
            self.next_line.set("")

    def _poll_player(self) -> None:
        self.root.after(100, self._poll_player)

    def _update_karaoke(self) -> None:
        try:
            if not self.player.is_playing():
                return
            line_text, highlighted_text, next_line = self.player.get_current_state()
            self.current_line.set(line_text)
            self.current_words.set(highlighted_text)
            self.next_line.set(next_line)
            self.root.after(50, self._update_karaoke)
        except Exception as exc:
            self._log(f"Ошибка плеера: {exc}")


def main() -> None:
    root_cls = TkinterDnD.Tk if TkinterDnD else tk.Tk
    root = root_cls()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
