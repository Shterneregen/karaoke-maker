from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from karaoke_app.application.services.generation_service import PairUpdate, SongPair


class RecordingEntry(ttk.Entry):
    """Support Windows paste shortcuts even with a non-Latin keyboard layout."""

    def __init__(self, parent, variable):
        super().__init__(parent, textvariable=variable)
        self.menu = tk.Menu(self, tearoff=False)
        self.menu.add_command(label="Paste", command=self.paste)
        self.bind("<Button-3>", self.show_menu)
        self.bind("<Shift-Insert>", self.paste)
        self.bind("<<Paste>>", self.paste)
        if self.tk.call("tk", "windowingsystem") == "win32":
            self.bind("<Control-KeyPress>", self.control_key)

    def control_key(self, event):
        # Windows VK_V and VK_A stay constant when the keysym changes.
        if event.keycode == 0x56:
            return self.paste()
        if event.keycode == 0x41:
            self.selection_range(0, tk.END)
            return "break"

    def show_menu(self, event):
        self.focus_set()
        self.menu.tk_popup(event.x_root, event.y_root)
        return "break"

    def paste(self, event=None, *, replace=False):
        try:
            value = self.clipboard_get().strip()
        except tk.TclError:
            value = ""
        if not value:
            self.bell()
            return "break"
        self.focus_set()
        if replace:
            self.delete(0, tk.END)
        elif self.selection_present():
            self.delete("sel.first", "sel.last")
        self.insert(tk.INSERT, value)
        self.xview_moveto(1)
        return "break"


class YouTubeTab(ttk.Frame):
    def __init__(self, notebook, app):
        super().__init__(notebook, padding=20)
        self.app = app
        self.original = tk.StringVar()
        self.external = tk.BooleanVar(value=False)
        self.instrumental = tk.StringVar()
        self.lyrics = tk.StringVar()
        self.language = tk.StringVar(value="Auto detect")
        self.sync = tk.BooleanVar(value=True)
        self.open_player = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value="Ready to start")
        self.percent = tk.StringVar(value="0%")
        self.project = None
        self.auto_open = False

        ttk.Label(self, text="YouTube Karaoke", style="Title.TLabel").pack(anchor="w")
        ttk.Label(self, text="Start with a YouTube link or local recording and a UTF-8 lyrics file.").pack(
            anchor="w", pady=(4, 14))
        sources = ttk.LabelFrame(self, text="Recordings and lyrics", padding=14)
        sources.pack(fill="x")
        sources.columnconfigure(1, weight=1)
        modes = ttk.Frame(sources)
        modes.grid(row=1, column=0, columnspan=4, sticky="w", pady=6)
        for text, value in (("Remove vocals automatically", False), ("Use external instrumental", True)):
            ttk.Radiobutton(modes, text=text, variable=self.external, value=value,
                            command=self.update_source).pack(side="left", padx=(0, 20))
        for row, label, var in (
            (0, "Original song with vocals", self.original),
            (2, "Instrumental version", self.instrumental),
            (3, "Lyrics (.txt, UTF-8)", self.lyrics),
        ):
            ttk.Label(sources, text=label).grid(row=row, column=0, sticky="w", pady=6)
            if var is self.lyrics:
                entry = ttk.Entry(sources, textvariable=var)
            else:
                entry = RecordingEntry(sources, var)
                ttk.Button(sources, text="Paste", command=lambda e=entry: e.paste(replace=True)).grid(
                    row=row, column=2, padx=(0, 6))
            entry.grid(row=row, column=1, sticky="ew", padx=12)
            ttk.Button(sources, text="Browse...", command=lambda v=var: self.browse(v)).grid(row=row, column=3)
        self.backing_widgets = sources.grid_slaves(row=2)
        ttk.Label(sources, text="Song language").grid(row=4, column=0, sticky="w", pady=6)
        ttk.Combobox(sources, textvariable=self.language, width=18,
                     values=("Auto detect", "en", "ru", "uk", "de", "fr", "es", "it", "pt", "ja", "ko", "zh")
                     ).grid(row=4, column=1, sticky="w", padx=12)

        options = ttk.Frame(self)
        options.pack(fill="x", pady=14)
        self.sync_box = ttk.Checkbutton(options, text="Automatic synchronization", variable=self.sync)
        self.sync_box.grid(row=0, column=0)
        ttk.Checkbutton(options, text="Open player after generation", variable=self.open_player).grid(
            row=0, column=1, padx=20)
        self.update_source()
        actions = ttk.Frame(self)
        actions.pack(fill="x")
        self.create = ttk.Button(actions, text="Create karaoke", command=self.start)
        self.create.pack(side="left")
        self.open = ttk.Button(actions, text="Open in player", command=self.load_project, state="disabled")
        self.open.pack(side="left", padx=10)
        progress = ttk.Frame(self)
        progress.pack(fill="x", pady=(20, 6))
        ttk.Label(progress, textvariable=self.percent, width=6, anchor="e").pack(side="right")
        self.bar = ttk.Progressbar(progress, maximum=100, mode="determinate")
        self.bar.pack(side="left", fill="x", expand=True)
        ttk.Label(self, textvariable=self.status, wraplength=800).pack(anchor="w")

    def update_source(self):
        for widget in [*self.backing_widgets, self.sync_box]:
            if self.external.get():
                widget.grid()
            else:
                widget.grid_remove()

    def browse(self, variable):
        filters = [("Lyrics", "*.txt")] if variable is self.lyrics else [
            ("Audio", "*.mp3 *.wav *.flac *.m4a *.aac *.ogg *.opus *.webm"), ("All files", "*.*")]
        path = filedialog.askopenfilename(parent=self, filetypes=filters)
        if path:
            variable.set(path)
            if variable is self.original and not self.lyrics.get():
                candidate = Path(path).with_suffix(".txt")
                if candidate.is_file():
                    self.lyrics.set(str(candidate))

    def start(self):
        language = self.language.get().strip().lower()
        external = self.external.get()
        pair = SongPair(self.original.get().strip(), self.instrumental.get().strip() if external else None,
                        Path(self.lyrics.get().strip()), "auto" if language == "auto detect" else language,
                        external and self.sync.get())
        result = self.app.generation_service.start_pair(pair)
        if not result.started:
            messagebox.showwarning(self.app.app_title, result.message)
            return
        self.auto_open = self.open_player.get()
        self.create.configure(state="disabled")
        self.open.configure(state="disabled")
        self.update_job(PairUpdate(0, result.message))

    def update_job(self, update):
        self.bar["value"] = update.percent
        self.percent.set(f"{update.percent}%")
        self.status.set(update.message)
        if update.error or update.project:
            self.create.configure(state="normal")
        if update.error:
            self.app._log("ERROR: " + update.message)
            messagebox.showerror(self.app.app_title, update.message)
        elif update.project:
            self.project = update.project
            self.status.set(f"Saved to {self.project}")
            self.open.configure(state="normal")
            if self.auto_open:
                self.load_project()

    def load_project(self):
        path = self.project / "transcript/karaoke.words.json"
        try:
            self.app.player_tab_controller.load_project(str(path))
            self.app.notebook.select(self.app.tab_player)
        except Exception as exc:
            messagebox.showerror(self.app.app_title, f"Project saved, but playback could not start: {exc}")
