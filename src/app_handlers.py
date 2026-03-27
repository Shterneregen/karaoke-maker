from __future__ import annotations

import queue
import threading
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox

from config import save_config
from helpers import ensure_dir
from pipeline import generate_karaoke


def bind_dnd(app: object) -> None:
    if getattr(app, "_tk_dnd", None) and getattr(app, "_dnd_files", None):
        app.drop_area.drop_target_register(app._dnd_files)
        app.drop_area.dnd_bind("<<Drop>>", app._on_drop)
    else:
        app.drop_area.config(
            text="Drag & drop доступен после установки tkinterdnd2\nСейчас используй кнопку выбора файла."
        )


def on_drop(app: object, event: object) -> None:
    data = getattr(event, "data", "")
    if data:
        app.set_audio(str(data).strip("{}"))


def select_audio(app: object) -> None:
    path = filedialog.askopenfilename(filetypes=[("Audio", "*.mp3 *.wav *.flac *.m4a *.aac *.ogg")])
    if path:
        app.set_audio(path)


def set_audio(app: object, path: str) -> None:
    app.selected_audio = path
    app.audio_var.set(path)
    app.status_var.set("Файл выбран")
    app._log(f"Выбран файл: {path}")


def save_settings(app: object) -> None:
    app.cfg.language = app.language_var.get().strip() or "ru"
    app.cfg.whisper_model = app.whisper_model_var.get().strip() or "small"
    app.cfg.demucs_model = app.demucs_model_var.get().strip() or "htdemucs"
    app.cfg.device = app.device_var.get().strip() or "auto"
    app.cfg.compute_type = app.compute_var.get().strip() or "float16"
    app.cfg.output_dir = app.output_var.get().strip() or app.cfg.output_dir
    app.cfg.llm.enabled = bool(app.llm_enabled_var.get())
    app.cfg.llm.base_url = app.llm_base_url_var.get().strip()
    app.cfg.llm.api_key = app.llm_api_key_var.get().strip()
    app.cfg.llm.model = app.llm_model_var.get().strip()
    ensure_dir(app.cfg.output_dir)
    save_config(app.cfg)
    messagebox.showinfo(app.app_title, "Настройки сохранены.")


def start_generation(app: object) -> None:
    if not app.selected_audio:
        messagebox.showwarning(app.app_title, "Сначала выбери аудиофайл.")
        return
    if app.job_thread and app.job_thread.is_alive():
        messagebox.showinfo(app.app_title, "Генерация уже выполняется.")
        return
    app.progress.start(10)
    app.status_var.set("Идёт генерация...")
    app.log_box.config(state="normal")
    app.log_box.delete("1.0", "end")
    app.log_box.config(state="disabled")

    def worker() -> None:
        try:
            model_name = app.model_var.get().strip() or "htdemucs"
            project_dir = generate_karaoke(app.selected_audio, app.cfg, app.log_queue.put, model_name=model_name)
            app.last_project_dir = project_dir
            app.log_queue.put(f"__DONE__::{project_dir}")
        except Exception as exc:
            app.log_queue.put(f"__ERROR__::{exc}")

    app.job_thread = threading.Thread(target=worker, daemon=True)
    app.job_thread.start()


def poll_log_queue(app: object) -> None:
    try:
        while True:
            msg = app.log_queue.get_nowait()
            if msg.startswith("__DONE__::"):
                project_dir = Path(msg.split("::", 1)[1])
                app.progress.stop()
                app.status_var.set(f"Готово: {project_dir}")
                app._log(f"Готово: {project_dir}")
                app._auto_load_project(project_dir)
                messagebox.showinfo(app.app_title, f"Караоке создано:\n{project_dir}")
            elif msg.startswith("__ERROR__::"):
                app.progress.stop()
                app.status_var.set("Ошибка")
                err = msg.split("::", 1)[1]
                app._log("ОШИБКА: " + err)
                messagebox.showerror(app.app_title, err)
            else:
                app._log(msg)
    except queue.Empty:
        pass
    app.root.after(150, app._poll_log_queue)


def log(app: object, text: str) -> None:
    ts = datetime.now().strftime("%H:%M:%S")
    line = f"[{ts}] {text}"
    app.log_box.config(state="normal")
    app.log_box.insert("end", line + "\n")
    app.log_box.see("end")
    app.log_box.config(state="disabled")
    with open(app.log_file_path, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def open_last_project(app: object) -> None:
    if not app.last_project_dir:
        messagebox.showinfo(app.app_title, "Пока нет готового проекта.")
        return
    try:
        import os

        os.startfile(str(app.last_project_dir))  # type: ignore[attr-defined]
    except Exception as exc:
        messagebox.showerror(app.app_title, f"Не удалось открыть папку: {exc}")


def open_project_json(app: object) -> None:
    path = filedialog.askopenfilename(
        filetypes=[("Karaoke words JSON", "karaoke.words.json"), ("JSON", "*.json")],
        initialdir=app.cfg.output_dir,
    )
    if path:
        app.load_project(path)


def auto_load_project(app: object, project_dir: Path) -> None:
    word_json = project_dir / "transcript" / "karaoke.words.json"
    if word_json.exists():
        try:
            app.load_project(str(word_json))
        except Exception as exc:
            app._log(f"Автозагрузка проекта не удалась: {exc}")


def load_project(app: object, word_json_path: str) -> None:
    app.player.load_project(word_json_path, prefer_instrumental=True)
    app.player_status.set(f"Загружен проект: {word_json_path}")
    app.current_line.set("Нажми Play")
    app.current_words.set("")
    app.next_line.set("")


def player_play(app: object) -> None:
    try:
        app.player.play()
        app.player_status.set("Воспроизведение")
        app._update_karaoke()
    except Exception as exc:
        messagebox.showerror(app.app_title, str(exc))


def player_pause(app: object) -> None:
    try:
        app.player.pause()
        app.player_status.set("Пауза")
    except Exception as exc:
        messagebox.showerror(app.app_title, str(exc))


def player_stop(app: object) -> None:
    try:
        app.player.stop()
    finally:
        app.player_status.set("Стоп")
        app.current_line.set("")
        app.current_words.set("")
        app.next_line.set("")


def update_karaoke(app: object) -> None:
    try:
        if not app.player.is_playing():
            return
        line_text, highlighted_text, next_line = app.player.get_current_state()
        app.current_line.set(line_text)
        app.current_words.set(highlighted_text)
        app.next_line.set(next_line)
        app.root.after(50, app._update_karaoke)
    except Exception as exc:
        app._log(f"Ошибка плеера: {exc}")
