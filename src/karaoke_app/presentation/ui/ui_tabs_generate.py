from __future__ import annotations

import os
import tkinter as tk
import tkinter.ttk as ttk
from pathlib import Path
from tkinter import filedialog, messagebox
from tkinter.scrolledtext import ScrolledText

SUPPORTED_AUDIO_TEXT = "Drop an audio file here or click Choose file. Supported formats: MP3, WAV, FLAC, M4A, AAC and OGG."


class GenerateTabController:
    def __init__(self, app: object) -> None:
        self.app = app

    def bind_dnd(self) -> None:
        if self.app._tk_dnd and self.app._dnd_files:
            self.app.drop_area.drop_target_register(self.app._dnd_files)
            self.app.drop_area.dnd_bind("<<Drop>>", self.on_drop)
            return

        self.app.drop_area.config(
            text="Install tkinterdnd2 to enable drag and drop.\nUse Choose file to select audio."
        )

    def on_drop(self, event: object) -> None:
        data = getattr(event, "data", "")
        if data:
            self.set_audio(str(data).strip("{}"))

    def select_audio(self) -> None:
        filters = [("Audio", "*.mp3 *.wav *.flac *.m4a *.aac *.ogg")]
        if self.app.external_var.get():
            filters.insert(0, ("Song or project", "*.json *.mp3 *.wav *.flac *.m4a *.aac *.ogg"))
        path = filedialog.askopenfilename(filetypes=filters)
        if path:
            self.set_audio(path)

    def select_instrumental(self) -> None:
        path = filedialog.askopenfilename(title="Choose instrumental", filetypes=[
            ("Audio", "*.mp3 *.wav *.flac *.m4a *.aac *.ogg *.opus *.webm"), ("All files", "*.*")
        ])
        if path:
            self.app.instrumental_var.set(path)

    def update_mode(self) -> None:
        if self.app.external_var.get():
            self.app.backing_row.pack(fill="x", before=self.app.actions, pady=(0, 10))
            self.app.help_text.set("Choose the original song or karaoke.words.json as the timing reference.")
            self.app.choose_button.config(text="Choose reference")
        else:
            self.app.backing_row.pack_forget()
            self.app.help_text.set(SUPPORTED_AUDIO_TEXT)
            self.app.choose_button.config(text="Choose file")
        project = (self.app.generation_service.selected_audio or "").lower().endswith(".json")
        self.app.model_select.config(state="disabled" if project else "readonly")

    def set_audio(self, path: str) -> None:
        self.app.generation_service.set_audio(path)
        if path.lower().endswith(".json"):
            self.app.external_var.set(True)
        self.update_mode()
        self.app.audio_var.set(path)
        self.app.status_var.set("File selected")
        self.app._log(f"Selected file: {path}")

    def start_generation(self) -> None:
        instrumental = self.app.instrumental_var.get() if self.app.external_var.get() else None
        result = self.app.generation_service.start_generation(self.app.model_var.get(), instrumental)
        if not result.started:
            messagebox.showwarning(self.app.app_title, result.message)
            return

        self.app.progress.start(10)
        self.app.status_var.set(result.message)
        self.app.log_box.config(state="normal")
        self.app.log_box.delete("1.0", "end")
        self.app.log_box.config(state="disabled")

    def open_last_project(self) -> None:
        last_project_dir = self.app.generation_service.last_project_dir
        if not last_project_dir:
            messagebox.showinfo(self.app.app_title, "No project has been generated yet.")
            return
        try:
            os.startfile(str(last_project_dir))  # type: ignore[attr-defined]
        except Exception as exc:
            messagebox.showerror(self.app.app_title, f"Could not open the folder: {exc}")

    def auto_load_project(self, project_dir: Path) -> None:
        word_json = project_dir / "transcript" / "karaoke.words.json"
        if word_json.exists():
            try:
                self.app.player_tab_controller.load_project(str(word_json))
            except Exception as exc:
                self.app._log(f"Could not load the project automatically: {exc}")


def build_generate_tab(app: object) -> GenerateTabController:
    """Build the karaoke generation tab.

    This tab lets users
    - select an audio file,
    - start generation,
    - monitor progress and view logs.
    """

    frame = app.tab_generate
    top = ttk.Frame(frame, padding=12)
    top.pack(fill="x")

    ttk.Label(top, text=app.app_title, style="Title.TLabel").pack(anchor="w")
    app.help_text = tk.StringVar(value=SUPPORTED_AUDIO_TEXT)
    ttk.Label(top, textvariable=app.help_text).pack(anchor="w", pady=(4, 10))

    # Enable file drops when tkinterdnd2 is installed.
    app.drop_area = tk.Label(top, text="Drop an audio file here", relief="groove", bd=2, height=5)
    app.drop_area.pack(fill="x", pady=(0, 8))

    controls = ttk.Frame(top)
    controls.pack(fill="x", pady=(0, 8))
    ttk.Label(controls, text="Demucs model:").pack(side="left")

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

    app.actions = actions
    app.external_var = tk.BooleanVar(value=False)
    ttk.Checkbutton(controls, text="External instrumental", variable=app.external_var,
                    command=controller.update_mode).pack(side="left")
    app.instrumental_var = tk.StringVar()
    app.backing_row = ttk.Frame(top)
    ttk.Label(app.backing_row, text="Instrumental file or YouTube URL").pack(side="left")
    ttk.Entry(app.backing_row, textvariable=app.instrumental_var).pack(side="left", fill="x", expand=True, padx=8)
    ttk.Button(app.backing_row, text="Browse", command=controller.select_instrumental).pack(side="left")
    app.choose_button = ttk.Button(actions, text="Choose file", command=controller.select_audio)
    app.choose_button.pack(side="left")
    ttk.Button(actions, text="Create karaoke", command=controller.start_generation).pack(side="left", padx=8)
    ttk.Button(actions, text="Open output folder", command=controller.open_last_project).pack(side="left")

    app.audio_var = tk.StringVar(value="No file selected")
    ttk.Label(top, textvariable=app.audio_var).pack(anchor="w", pady=(8, 0))

    progress_frame = ttk.Frame(frame, padding=(12, 0, 12, 12))
    progress_frame.pack(fill="both", expand=True)

    app.status_var = tk.StringVar(value="Idle")
    ttk.Label(progress_frame, textvariable=app.status_var).pack(anchor="w", pady=(0, 6))

    app.progress = ttk.Progressbar(progress_frame, mode="indeterminate")
    app.progress.pack(fill="x", pady=(0, 10))

    # Only app._log() writes to this read-only log.
    app.log_box = ScrolledText(progress_frame, height=28, font=("Consolas", 10))
    app.log_box.pack(fill="both", expand=True)
    app.log_box.config(state="disabled")

    return controller

