from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

from karaoke_app.application.services.timing_editor import TimingEditor, display_time, parse_time
from karaoke_app.infrastructure.media.player import AudioPreview, KaraokePlayer


def _table(parent, title, width):
    frame = ttk.LabelFrame(parent, text=title, padding=6)
    tree = ttk.Treeview(frame, columns=("start", "end", "text"), show="headings", selectmode="browse", height=11)
    for column, heading in (("start", "Start"), ("end", "End"), ("text", title)):
        tree.heading(column, text=heading, anchor="w")
        tree.column(column, width=width if column == "text" else 96, stretch=column == "text")
    scroll = ttk.Scrollbar(frame, command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    tree.pack(fill="both", expand=True)
    return frame, tree


def _values(item, text):
    return display_time(item["start"]), display_time(item["end"]), text


class TimingDialog(tk.Toplevel):
    def __init__(self, parent, player, path, output, index):
        self.audio = AudioPreview(Path(player.audio_path))
        self.editor = TimingEditor(player.lines, self.audio.duration)
        super().__init__(parent)
        self.source, self.output = path, Path(output)
        self.saved = None
        self.timer = None
        self.index, self.word = index, None
        self.title(f"Edit timings  |  {path.parent.parent.name}")
        self.transient(parent)
        self.minsize(820, 540)
        self.geometry(f"{min(1080, self.winfo_screenwidth()-60)}x{min(700, self.winfo_screenheight()-100)}")
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.start = tk.StringVar(self)
        self.end = tk.StringVar(self)
        self.adjust = tk.BooleanVar(self, value=True)
        self.label = tk.StringVar(self)
        self.highlight = tk.StringVar(self)
        self.clock = tk.StringVar(self)
        self.message = tk.StringVar(self)
        body = ttk.Frame(self, padding=14)
        body.pack(fill="both", expand=True)
        ttk.Label(body, textvariable=self.label, style="Title.TLabel").pack(anchor="w")
        ttk.Label(body, textvariable=self.highlight, font=("Segoe UI", 13), wraplength=780).pack(
            anchor="w", pady=(3, 10))
        tables = ttk.Frame(body)
        tables.pack(fill="both", expand=True)
        tables.columnconfigure(0, weight=3)
        tables.columnconfigure(1, weight=2)
        tables.rowconfigure(0, weight=1)
        left, self.lines = _table(tables, "Line", 305)
        right, self.words = _table(tables, "Word", 130)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        right.grid(row=0, column=1, sticky="nsew")
        for i, line in enumerate(self.editor.lines):
            self.lines.insert("", "end", iid=str(i), values=_values(line, line["text"]))

        times = ttk.Frame(body)
        times.pack(fill="x", pady=(14, 6))
        for name, var in (("Start", self.start), ("End", self.end)):
            ttk.Label(times, text=name).pack(side="left")
            ttk.Entry(times, width=13, textvariable=var).pack(side="left", padx=(6, 14))
        ttk.Button(times, text="Apply", command=self.apply).pack(side="left")
        ttk.Label(times, text="Seconds or mm:ss.sss").pack(side="left", padx=12)
        self.undo_button = ttk.Button(times, text="Undo", command=self.undo, state="disabled")
        self.undo_button.pack(side="right")
        shifts = ttk.Frame(body)
        shifts.pack(fill="x", pady=4)
        ttk.Label(shifts, text="Shift").pack(side="left", padx=(0, 6))
        for ms in (-250, -50, 50, 250):
            ttk.Button(shifts, text=f"{ms:+} ms", width=9, command=lambda n=ms: self.apply(n)).pack(
                side="left", padx=2)
        ttk.Checkbutton(shifts, variable=self.adjust, text="Shorten overlapping neighbors").pack(
            side="left", padx=12)
        ttk.Label(body, textvariable=self.message, foreground="#ac3700").pack(anchor="w", pady=4)
        buttons = ttk.Frame(body)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Preview", command=self.preview).pack(side="left")
        ttk.Button(buttons, text="Stop", command=self.stop).pack(side="left", padx=6)
        ttk.Label(buttons, textvariable=self.clock).pack(side="left", padx=8)
        ttk.Button(buttons, text="Save as new project", command=self.save).pack(side="right")
        ttk.Button(buttons, text="Cancel", command=self.cancel).pack(side="right", padx=8)
        self.refresh()
        self.lines.bind("<<TreeviewSelect>>", self.select_line)
        self.words.bind("<<TreeviewSelect>>", self.select_word)
        self.bind("<Return>", lambda _: self.apply())
        self.bind("<Escape>", lambda _: self.cancel())
        self.bind("<Control-z>", lambda _: self.undo())
        self.grab_set()

    def refresh(self):
        self.stop()
        line = self.editor.lines[self.index]
        self.lines.selection_set(str(self.index))
        self.lines.see(str(self.index))
        for i in range(max(0, self.index - 1), min(self.index + 2, len(self.editor.lines))):
            row = self.editor.lines[i]
            self.lines.item(str(i), values=_values(row, row["text"]))
        self.words.delete(*self.words.get_children())
        self.words.insert("", "end", iid="line", values=_values(line, "Whole line"))
        for i, word in enumerate(line["words"]):
            self.words.insert("", "end", iid=str(i), values=_values(word, word["word"]))
        key = "line" if self.word is None else str(self.word)
        self.words.selection_set(key)
        self.words.see(key)
        item = self.selected()
        self.start.set(display_time(item["start"]))
        self.end.set(display_time(item["end"]))
        self.label.set(f"Line {self.index + 1} of {len(self.editor.lines)}   /   " +
                       ("Whole line" if self.word is None else f"Word {self.word + 1}: {item['word']}"))
        self.highlight.set(line["text"])
        self.undo_button.configure(state="normal" if self.editor.history else "disabled")
        self.message.set("")

    def selected(self):
        line = self.editor.lines[self.index]
        return line if self.word is None else line["words"][self.word]

    def select_line(self, event):
        ids = self.lines.selection()
        if ids and int(ids[0]) != self.index:
            if self.apply():
                self.index, self.word = int(ids[0]), None
                self.refresh()
            else:
                self.lines.selection_set(str(self.index))

    def select_word(self, event):
        ids = self.words.selection()
        if not ids:
            return
        index = None if ids[0] == "line" else int(ids[0])
        if index != self.word:
            if self.apply():
                self.word = index
                self.refresh()
            else:
                self.words.selection_set("line" if self.word is None else str(self.word))

    def pending(self):
        item = self.selected()
        return (self.start.get(), self.end.get()) != (display_time(item["start"]), display_time(item["end"]))

    def apply(self, shift=0):
        if not shift and not self.pending():
            return True
        try:
            start = round(parse_time(self.start.get()) + shift / 1000, 3)
            end = round(parse_time(self.end.get()) + shift / 1000, 3)
            self.editor.change(self.index, self.word, start, end, self.adjust.get())
        except (ValueError, OverflowError) as exc:
            self.message.set(str(exc))
            return False
        self.refresh()
        return True

    def undo(self):
        if self.pending():
            self.refresh()
        elif self.editor.history:
            self.index, self.word = self.editor.undo()
            self.refresh()

    def preview(self):
        if not self.apply():
            return
        self.stop()
        item = self.selected()
        try:
            self.audio.play(max(0, item["start"] - 1), min(self.audio.duration, item["end"] + .75))
            self.tick()
        except Exception as exc:
            self.message.set(str(exc))

    def tick(self):
        position = self.audio.position()
        if position is None:
            self.stop()
            return
        self.clock.set(display_time(position))
        line = self.editor.lines[self.index]
        self.highlight.set(KaraokePlayer.highlight(line, position) or line["text"])
        self.timer = self.after(30, self.tick)

    def stop(self):
        if self.timer:
            self.after_cancel(self.timer)
            self.timer = None
        self.audio.stop()
        self.clock.set("")
        self.highlight.set(self.editor.lines[self.index]["text"])

    def cancel(self):
        if self.editor.history or self.pending():
            if not messagebox.askyesno("Edit timings", "Discard unsaved changes?", parent=self):
                return
        self.stop()
        self.destroy()

    def save(self):
        if not self.apply():
            return
        self.stop()
        try:
            self.saved = self.editor.save(self.source, self.audio.path, self.output)
        except Exception as exc:
            messagebox.showerror("Edit timings", str(exc), parent=self)
            return
        self.destroy()
