from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
import tkinter.ttk as ttk
from datetime import datetime
from pathlib import Path

from config import load_config
from helpers import ensure_dir
import app_handlers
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
        log_dir = Path("logs");
        log_dir.mkdir(exist_ok=True)
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        self.log_file_path = log_dir / f"log_{timestamp}.txt"
        self.model_var = tk.StringVar(value=self.cfg.demucs_model or "htdemucs")
        self.app_title = APP_TITLE
        self._dnd_files = DND_FILES
        self._tk_dnd = TkinterDnD
        self._build_ui();
        self._bind_dnd();
        self._poll_log_queue()

    def _build_ui(self) -> None:
        style = ttk.Style();
        style.configure("Title.TLabel", font=("Segoe UI", 14, "bold"))
        notebook = ttk.Notebook(self.root);
        notebook.pack(fill="both", expand=True)
        self.tab_generate = ttk.Frame(notebook);
        self.tab_player = ttk.Frame(notebook);
        self.tab_settings = ttk.Frame(notebook)
        notebook.add(self.tab_generate, text="Генерация");
        notebook.add(self.tab_player, text="Плеер");
        notebook.add(self.tab_settings, text="Настройки")
        build_generate_tab(self)
        build_player_tab(self)
        build_settings_tab(self)

    def _bind_dnd(self) -> None:
        app_handlers.bind_dnd(self)

    def _on_drop(self, event: object) -> None:
        app_handlers.on_drop(self, event)

    def select_audio(self) -> None:
        app_handlers.select_audio(self)

    def set_audio(self, path: str) -> None:
        app_handlers.set_audio(self, path)

    def save_settings(self) -> None:
        app_handlers.save_settings(self)

    def start_generation(self) -> None:
        app_handlers.start_generation(self)

    def _poll_log_queue(self) -> None:
        app_handlers.poll_log_queue(self)

    def _log(self, text: str) -> None:
        app_handlers.log(self, text)

    def open_last_project(self) -> None:
        app_handlers.open_last_project(self)

    def open_project_json(self) -> None:
        app_handlers.open_project_json(self)

    def _auto_load_project(self, project_dir: Path) -> None:
        app_handlers.auto_load_project(self, project_dir)

    def load_project(self, word_json_path: str) -> None:
        app_handlers.load_project(self, word_json_path)

    def player_play(self) -> None:
        app_handlers.player_play(self)

    def player_pause(self) -> None:
        app_handlers.player_pause(self)

    def player_stop(self) -> None:
        app_handlers.player_stop(self)

    def _poll_player(self) -> None:
        self.root.after(100, self._poll_player)

    def _update_karaoke(self) -> None:
        app_handlers.update_karaoke(self)


def main() -> None:
    root_cls = TkinterDnD.Tk if TkinterDnD else tk.Tk
    root = root_cls();
    App(root);
    root.mainloop()


if __name__ == "__main__":
    main()
