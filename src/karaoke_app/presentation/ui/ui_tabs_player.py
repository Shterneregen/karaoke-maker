from __future__ import annotations

import tkinter as tk
import tkinter.ttk as ttk
from pathlib import Path
from tkinter import filedialog, messagebox

from karaoke_app.infrastructure.media.retiming import find_reference, get_app_dir
from .timing_dialog import TimingDialog


class PlayerTabController:
    def __init__(self, app: object) -> None:
        self.app = app
        self.project_path = None

    def open_project_json(self) -> None:
        path = filedialog.askopenfilename(
            filetypes=[("Karaoke words JSON", "karaoke.words.json"), ("JSON", "*.json")],
            initialdir=self.app.cfg.output_dir,
        )
        if path:
            self.load_project(path)

    def load_project(self, word_json_path: str) -> None:
        self.app.player_service.load_project(word_json_path, prefer_instrumental=True)
        self.project_path = Path(word_json_path).resolve()
        self.app.video_tab.load_project(self.project_path)
        self.edit_button.configure(state="normal")
        self.retime_button.configure(state="normal")
        self.app.player_status.set(f"Loaded project: {word_json_path}")
        self.app.current_line.set("Press Play")
        self.app.current_words.set("")
        self.app.next_line.set("")

    def edit_timings(self) -> None:
        if self.app.generation_service.is_running():
            messagebox.showinfo(self.app.app_title, "Wait for generation to finish before editing.")
            return
        try:
            player = self.app.player_service.player
            index = player._find_current_line_index(player.get_time())
            self.stop()
            dialog = TimingDialog(self.app.root, player, self.project_path, self.app.cfg.output_dir, index)
            self.app.root.wait_window(dialog)
            if dialog.saved:
                self.load_project(str(dialog.saved / "transcript/karaoke.words.json"))
                self.app.player_status.set(f"Saved: {dialog.saved.name}")
        except Exception as exc:
            messagebox.showerror(self.app.app_title, str(exc))

    def retime(self) -> None:
        try:
            reference = find_reference(self.project_path)
            if not reference:
                cache = get_app_dir() / "downloads/youtube"
                path = filedialog.askopenfilename(
                    title="Select the original song with vocals or an isolated vocals.wav",
                    initialdir=str(cache if cache.is_dir() else self.project_path.parent.parent),
                    filetypes=[("Audio", "*.mp3 *.wav *.flac *.m4a *.aac *.ogg *.opus *.webm")],
                )
                if not path:
                    return
                reference = Path(path)
            result = self.app.generation_service.start_retiming(self.project_path, reference)
            if not result.started:
                messagebox.showwarning(self.app.app_title, result.message)
                return
            self.retime_button.configure(state="disabled")
            self.app.player_status.set(result.message)
        except Exception as exc:
            messagebox.showerror(self.app.app_title, str(exc))

    def retiming_finished(self, result) -> None:
        self.retime_button.configure(state="normal")
        if result.project is None:
            self.app.player_status.set("Timing recalculation failed")
            self.app._log("ERROR: " + result.error)
            messagebox.showerror(self.app.app_title, result.error)
            return
        self.app._log(f"Retimed project: {result.project}")
        if self.project_path == result.source:
            try:
                self.load_project(str(result.project / "transcript/karaoke.words.json"))
                self.app.player_status.set(f"Retimed with {result.method}: {result.project.name}")
            except Exception as exc:
                messagebox.showerror(self.app.app_title, f"Project saved to {result.project}. {exc}")
        else:
            messagebox.showinfo(self.app.app_title, f"Retimed project saved to {result.project}")

    def play(self) -> None:
        try:
            self.app.player_service.play()
            self.app.player_status.set("Playing")
            self.update_karaoke()
        except Exception as exc:
            messagebox.showerror(self.app.app_title, str(exc))

    def pause(self) -> None:
        try:
            self.app.player_service.pause()
            self.app.player_status.set("Paused")
        except Exception as exc:
            messagebox.showerror(self.app.app_title, str(exc))

    def stop(self) -> None:
        try:
            self.app.player_service.stop()
        finally:
            self.app.player_status.set("Stopped")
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
            self.app._log(f"Playback error: {exc}")


def build_player_tab(app: object) -> PlayerTabController:
    """Build the karaoke player tab.

    Use karaoke.words.json to display the current line,
    highlight individual words and preview the next line.
    """

    frame = app.tab_player
    bar = ttk.Frame(frame, padding=12)
    bar.pack(fill="x")

    controller = PlayerTabController(app)

    ttk.Button(bar, text="Open project", command=controller.open_project_json).pack(side="left")
    ttk.Button(bar, text="Play", command=controller.play).pack(side="left", padx=(8, 4))
    ttk.Button(bar, text="Pause", command=controller.pause).pack(side="left", padx=4)
    ttk.Button(bar, text="Stop", command=controller.stop).pack(side="left", padx=4)
    controller.retime_button = ttk.Button(bar, text="Recalculate timings", state="disabled", command=controller.retime)
    controller.retime_button.pack(side="left", padx=4)
    controller.edit_button = ttk.Button(bar, text="Edit timings", state="disabled", command=controller.edit_timings)
    controller.edit_button.pack(side="left", padx=4)

    app.player_status = tk.StringVar(value="No project loaded")
    ttk.Label(bar, textvariable=app.player_status).pack(side="left", padx=12)

    # The player controller refreshes these values during playback.
    app.current_line = tk.StringVar(value="")
    app.current_words = tk.StringVar(value="")
    app.next_line = tk.StringVar(value="")

    body = ttk.Frame(frame, padding=12)
    body.pack(fill="both", expand=True)

    ttk.Label(body, text="Current line", style="Title.TLabel").pack(anchor="w")
    ttk.Label(
        body,
        textvariable=app.current_line,
        font=("Segoe UI", 20, "bold"),
        wraplength=1000,
        justify="left",
    ).pack(anchor="w", pady=(6, 12))

    ttk.Label(body, text="Word highlighting").pack(anchor="w")
    ttk.Label(
        body,
        textvariable=app.current_words,
        font=("Segoe UI", 16),
        wraplength=1000,
        justify="left",
    ).pack(anchor="w", pady=(6, 12))

    ttk.Label(body, text="Next line").pack(anchor="w")
    ttk.Label(
        body,
        textvariable=app.next_line,
        font=("Segoe UI", 14),
        wraplength=1000,
        justify="left",
    ).pack(anchor="w", pady=(6, 12))

    return controller

