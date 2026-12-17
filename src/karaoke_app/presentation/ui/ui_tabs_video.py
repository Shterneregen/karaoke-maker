import os
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
import tkinter as tk
from tkinter import colorchooser, filedialog, font, messagebox, ttk

from karaoke_app.core.subtitles import Appearance
from karaoke_app.infrastructure.media.video import VideoOptions, export_video, project_links
from .ui_tabs_youtube import RecordingEntry


class VideoTab(ttk.Frame):
    def __init__(self, notebook, app):
        super().__init__(notebook, padding=16)
        self.app = app
        self.path = None
        self.result = None
        self.links = {}
        self.messages = Queue()
        self.cancel = Event()
        self.project = tk.StringVar(value="Open a project here or in Player")
        self.source = tk.StringVar(value="Gradient")
        self.location = tk.StringVar()
        self.audio = tk.StringVar()
        self.sync = tk.BooleanVar(value=False)
        self.dark = tk.StringVar(value="35")
        self.family = tk.StringVar(value="Segoe UI")
        self.size = tk.StringVar(value="72")
        self.position = tk.StringVar(value="Bottom")
        self.mode = tk.StringVar(value="Progressive")
        self.next_line = tk.BooleanVar(value=True)
        self.countdown = tk.BooleanVar(value=True)
        self.progress = tk.BooleanVar(value=True)
        self.height = tk.StringVar(value="1080")
        self.fps = tk.StringVar(value="30")
        self.encoder = tk.StringVar(value="Auto")
        self.quality = tk.StringVar(value="High")
        self.status = tk.StringVar(value="Choose a project to begin.")
        self.colors = {}

        ttk.Label(self, text="Video Export", style="Title.TLabel").pack(anchor="w")
        project = ttk.Frame(self)
        project.pack(fill="x", pady=(6, 12))
        ttk.Button(project, text="Open project...", command=self.browse_project).pack(side="left")
        ttk.Label(project, textvariable=self.project).pack(side="left", padx=12)

        source = ttk.LabelFrame(self, text="Video background", padding=10)
        source.pack(fill="x")
        source.columnconfigure(1, weight=1)
        choice = ttk.Combobox(source, width=22, state="readonly", textvariable=self.source, values=(
            "Original YouTube", "Instrumental YouTube", "Custom YouTube", "Local video", "Image",
            "Gradient", "Solid color", "Visualizer"))
        choice.grid(row=0, column=0, padx=(0, 8))
        choice.bind("<<ComboboxSelected>>", self.change_source)
        self.entry = RecordingEntry(source, self.location)
        self.entry.grid(row=0, column=1, sticky="ew")
        self.pick = ttk.Button(source, command=self.pick_location)
        self.pick.grid(row=0, column=2, padx=(8, 0))
        self.sync_box = ttk.Checkbutton(source, text="Sync video using saved timing map", variable=self.sync)
        self.sync_box.grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Label(source, text="Audio track").grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.audio_name = tk.StringVar(value="Project instrumental")
        ttk.Label(source, textvariable=self.audio_name).grid(row=2, column=1, sticky="w", pady=(8, 0))
        audio_actions = ttk.Frame(source)
        audio_actions.grid(row=2, column=1, columnspan=2, sticky="e", pady=(8, 0))
        ttk.Button(audio_actions, text="Browse...", command=self.pick_audio).pack(side="left", padx=6)
        ttk.Button(audio_actions, text="Reset", command=self.reset_audio).pack(side="left")

        controls = ttk.Frame(self)
        controls.pack(fill="x", pady=12)
        controls.columnconfigure((0, 1), weight=1, uniform="column")
        lyrics = ttk.LabelFrame(controls, text="Lyrics", padding=10)
        lyrics.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        video = ttk.LabelFrame(controls, text="Video and encoding", padding=10)
        video.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        def combo(parent, row, name, var, choices, editable=False):
            parent.columnconfigure(1, weight=1)
            ttk.Label(parent, text=name).grid(row=row, column=0, sticky="w", padx=(0, 12), pady=5)
            widget = ttk.Combobox(parent, textvariable=var, values=choices,
                                  state="normal" if editable else "readonly")
            widget.grid(row=row, column=1, sticky="ew")

        combo(lyrics, 0, "Font", self.family, sorted(set(font.families(self))))
        combo(lyrics, 1, "Size at 1080p", self.size, (48, 56, 64, 72, 80, 96, 108), True)
        combo(lyrics, 2, "Position", self.position, ("Bottom", "Center", "Top"))
        combo(lyrics, 3, "Highlight", self.mode, ("Progressive", "Word", "Line", "Classic"))
        combo(video, 0, "Resolution (p)", self.height, (480, 720, 1080))
        combo(video, 1, "Frame rate", self.fps, (24, 25, 30, 60))
        combo(video, 2, "Encoder", self.encoder, ("Auto", "NVENC", "CPU"))
        combo(video, 3, "Quality", self.quality, ("High", "Balanced", "Compact"))
        combo(video, 4, "Darken (%)", self.dark, (0, 15, 25, 35, 40, 50, 65, 80), True)

        palette = ttk.Frame(lyrics)
        palette.grid(row=4, column=0, columnspan=2, sticky="w", pady=5)
        for label, value in (("Text", "#FFFFFF"), ("Highlight", "#FFDC55"), ("Outline", "#080A10"),
                             ("Background", "#10162E")):
            button = tk.Button(palette, text=label, bg=value, fg="black" if label in ("Text", "Highlight")
                               else "white", command=lambda name=label: self.choose_color(name))
            button.pack(side="left", padx=(0, 5))
            self.colors[label] = button
        extras = ttk.Frame(self)
        extras.pack(fill="x")
        for label, var in (("Show next line", self.next_line), ("Countdown", self.countdown),
                           ("Progress bar", self.progress)):
            ttk.Checkbutton(extras, text=label, variable=var).pack(side="left", padx=(0, 16))
        for preset in ("Gold", "Ice", "Neon"):
            ttk.Button(extras, text=preset, width=7, command=lambda p=preset: self.preset(p)).pack(side="right", padx=2)
        ttk.Label(extras, text="Presets").pack(side="right", padx=6)

        actions = ttk.Frame(self)
        actions.pack(fill="x", pady=14)
        self.buttons = []
        for label, key in (("Preview 12 s", "Preview"), ("Export ASS", "ASS"), ("Export MP4", "MP4")):
            button = ttk.Button(actions, text=label, command=lambda action=key: self.start(action))
            button.pack(side="left", padx=(0, 8))
            self.buttons.append(button)
        self.stop_button = ttk.Button(actions, text="Cancel", command=self.stop, state="disabled")
        self.stop_button.pack(side="left")
        self.show_button = ttk.Button(actions, text="Open export folder", state="disabled",
                                      command=lambda: self.open_path(self.result.parent))
        self.show_button.pack(side="right")
        self.bar = ttk.Progressbar(self, maximum=100)
        self.bar.pack(fill="x")
        ttk.Label(self, textvariable=self.status, wraplength=880).pack(anchor="w", pady=6)
        self.change_source()

    def choose_color(self, name):
        button = self.colors[name]
        rgb, value = colorchooser.askcolor(color=button["bg"], parent=self, title=name)
        if value:
            r, g, b = rgb
            button.config(bg=value, fg="black" if .3*r + .6*g + .1*b > 140 else "white")

    def preset(self, name):
        palette = {
            "Gold": ("#FFFFFF", "#FFDC55", "#080A10", "#10162E"),
            "Ice": ("#F2F9FF", "#64EEFF", "#031B33", "#0A2947"),
            "Neon": ("#FFF0FC", "#FC79D8", "#140720", "#281139"),
        }[name]
        for (key, button), value in zip(self.colors.items(), palette):
            button.config(bg=value, fg="black" if key in ("Text", "Highlight") else "white")

    def pick_audio(self):
        path = filedialog.askopenfilename(filetypes=[("Audio", "*.wav *.mp3 *.flac *.m4a *.ogg *.aac")])
        if path:
            self.audio.set(path)
            self.audio_name.set(Path(path).name[:40])

    def reset_audio(self):
        self.audio.set("")
        self.audio_name.set("Project instrumental")

    def browse_project(self):
        path = filedialog.askopenfilename(initialdir=self.app.cfg.output_dir,
                                          filetypes=[("Karaoke project", "karaoke.words.json")])
        if path:
            self.load_project(Path(path))

    def load_project(self, path):
        try:
            links = project_links(path)
        except (ValueError, OSError) as exc:
            self.status.set(str(exc))
            return
        self.links = links
        self.path = path
        self.reset_audio()
        self.project.set(path.parent.parent.name)
        self.source.set("Original YouTube" if "Original YouTube" in links else "Gradient")
        self.change_source()

    def change_source(self, event=None):
        name = self.source.get()
        youtube = "YouTube" in name
        editable = youtube or name in ("Image", "Local video")
        self.entry.configure(state="normal" if editable else "disabled")
        self.pick.configure(text="Paste" if youtube else "Browse...", state="normal" if editable else "disabled")
        self.location.set(self.links.get(name, ""))
        mapped = self.path and (self.path.parent.parent / "alignment/time_mapping.json").is_file()
        self.sync_box.configure(state="normal" if mapped and (youtube or name == "Local video") else "disabled")
        self.sync.set(bool(mapped and name == "Original YouTube"))
        if self.path:
            if youtube and not self.location.get():
                self.status.set("Paste a YouTube video URL in the background field.")
            elif name == "Original YouTube" and not mapped:
                self.status.set("No timing map found. Video will follow its original timeline.")
            else:
                self.status.set("Preview starts just before the first line.")

    def pick_location(self):
        if "YouTube" in self.source.get():
            self.entry.paste(replace=True)
        else:
            patterns = "*.png *.jpg *.jpeg *.bmp" if self.source.get() == "Image" else "*.mp4 *.mkv *.webm *.mov *.avi"
            path = filedialog.askopenfilename(filetypes=[(self.source.get(), patterns)])
            if path:
                self.location.set(path)

    def options(self):
        colors = {key: button["bg"] for key, button in self.colors.items()}
        appearance = Appearance(self.family.get(), int(self.size.get()), colors["Text"], colors["Highlight"],
                                colors["Outline"], self.position.get(), self.mode.get(), self.next_line.get(),
                                self.countdown.get(), self.progress.get())
        return VideoOptions(self.source.get(), self.location.get().strip(), colors["Background"],
                            int(self.dark.get()), self.sync.get(), int(self.height.get()), int(self.fps.get()),
                            self.encoder.get(), self.quality.get(), appearance, self.audio.get())

    def start(self, action):
        path = self.path
        if not path:
            messagebox.showwarning("Video Export", "Open a karaoke project first.")
            return
        try:
            options = self.options()
        except ValueError:
            messagebox.showwarning("Video Export", "Enter whole numbers for size and darkness.")
            return
        self.cancel.clear()
        self.status.set("Preparing export...")
        self.bar["value"] = 0
        for button in self.buttons:
            button.configure(state="disabled")
        self.stop_button.configure(state="normal")

        def progress(percent, text):
            self.messages.put(("progress", percent, text))

        def work():
            try:
                result = export_video(path, options, action, progress, self.cancel.is_set)
                self.messages.put(("done", result, action))
            except Exception as exc:
                self.messages.put(("error", 0, str(exc)))

        Thread(target=work, daemon=True, name="video-export").start()
        self.after(100, self.poll)

    def stop(self):
        self.cancel.set()
        self.status.set("Cancelling export...")

    def poll(self):
        try:
            while True:
                event, value, message = self.messages.get_nowait()
                if event == "progress":
                    self.bar["value"] = value
                    self.status.set(f"{message}   {value}%")
                    continue
                self.stop_button.configure(state="disabled")
                for button in self.buttons:
                    button.configure(state="normal")
                if event == "error":
                    self.status.set(message)
                    if not self.cancel.is_set():
                        messagebox.showerror("Video Export", message)
                else:
                    self.result = value
                    self.show_button.configure(state="normal")
                    self.bar["value"] = 100
                    self.status.set(f"Saved to {value}")
                    if message == "Preview":
                        self.open_path(value)
                return
        except Empty:
            self.after(100, self.poll)

    def open_path(self, path):
        try:
            os.startfile(path)
        except OSError as exc:
            messagebox.showerror("Video Export", str(exc))
