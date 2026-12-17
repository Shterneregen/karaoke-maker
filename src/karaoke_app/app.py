from __future__ import annotations

import queue
import sys
import tkinter as tk
import tkinter.ttk as ttk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox

if __package__ in (None, ""):
    src_root = Path(__file__).resolve().parents[1]
    src_root_str = str(src_root)
    if src_root_str not in sys.path:
        sys.path.insert(0, src_root_str)

from karaoke_app.application.services import GenerationService, KaraokePlayerService, SettingsService
from karaoke_app.application.services.generation_service import PairUpdate, RetimingResult
from karaoke_app.core.config import load_config
from karaoke_app.core.helpers import ensure_dir
from karaoke_app.presentation.ui.ui_tabs import build_generate_tab, build_player_tab, build_settings_tab, YouTubeTab, VideoTab

for stream in (sys.stdout, sys.stderr):
    # Some IDEs and redirected streams lack reconfigure.
    # Skip stream setup in that case so the UI can still start.
    try:
        stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD  # type: ignore
except Exception:
    DND_FILES = None
    TkinterDnD = None

APP_TITLE = "KaraokeMaker"


class App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1100x760")
        self.cfg = load_config()
        ensure_dir(self.cfg.output_dir)
        self.log_queue: queue.Queue[str | PairUpdate | RetimingResult] = queue.Queue()
        log_dir = Path("logs")
        log_dir.mkdir(exist_ok=True)
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        self.log_file_path = log_dir / f"log_{timestamp}.txt"
        self.model_var = tk.StringVar(value=self.cfg.demucs_model or "htdemucs")
        self.app_title = APP_TITLE
        self._dnd_files = DND_FILES
        self._tk_dnd = TkinterDnD
        self.generate_tab_controller = None
        self.player_tab_controller = None
        self.settings_tab_controller = None

        # Keep application services independent of Tkinter widgets.
        self.generation_service = GenerationService(self.cfg, self.log_queue)
        self.player_service = KaraokePlayerService()
        self.settings_service = SettingsService(self.cfg)

        self._build_ui()
        self.generate_tab_controller.bind_dnd()
        self._poll_log_queue()

    def _build_ui(self) -> None:
        style = ttk.Style()
        style.configure("Title.TLabel", font=("Segoe UI", 14, "bold"))
        notebook = ttk.Notebook(self.root)
        self.notebook = notebook
        notebook.pack(fill="both", expand=True)
        self.tab_generate = ttk.Frame(notebook)
        self.tab_player = ttk.Frame(notebook)
        self.tab_settings = ttk.Frame(notebook)
        notebook.add(self.tab_generate, text="Generate")
        self.youtube_tab = YouTubeTab(notebook, self)
        notebook.add(self.youtube_tab, text="YouTube Karaoke")
        notebook.add(self.tab_player, text="Player")
        self.video_tab = VideoTab(notebook, self)
        notebook.add(self.video_tab, text="Video Export")
        notebook.add(self.tab_settings, text="Settings")
        self.generate_tab_controller = build_generate_tab(self)
        self.player_tab_controller = build_player_tab(self)
        self.settings_tab_controller = build_settings_tab(self)

    def _poll_log_queue(self) -> None:
        try:
            while True:
                msg = self.log_queue.get_nowait()
                if isinstance(msg, RetimingResult):
                    self.player_tab_controller.retiming_finished(msg)
                elif isinstance(msg, PairUpdate):
                    self.youtube_tab.update_job(msg)
                elif msg.startswith("__DONE__::"):
                    project_dir = Path(msg.split("::", 1)[1])
                    self.progress.stop()
                    self.status_var.set(f"Ready: {project_dir}")
                    self._log(f"Ready: {project_dir}")
                    self.generate_tab_controller.auto_load_project(project_dir)
                    messagebox.showinfo(self.app_title, f"Karaoke project created:\n{project_dir}")
                elif msg.startswith("__ERROR__::"):
                    self.progress.stop()
                    self.status_var.set("Error")
                    err = msg.split("::", 1)[1]
                    self._log("ERROR: " + err)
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


def main(tab=None, project=None) -> None:
    root_cls = TkinterDnD.Tk if TkinterDnD else tk.Tk
    root = root_cls()
    app = App(root)
    if tab in {"tab_generate", "youtube_tab", "tab_player", "video_tab", "tab_settings"}:
        if project and tab == "video_tab":
            app.video_tab.load_project(Path(project))
        root.after_idle(lambda: app.notebook.select(getattr(app, tab)))
    root.mainloop()


if __name__ == "__main__":
    main()
