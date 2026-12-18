"""Silent background and lyrics driven by the host's audio clock."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QImage
from PySide6.QtMultimedia import QMediaPlayer, QVideoSink

from karaoke_app.core.config import APP_DIR
from karaoke_app.infrastructure.media.fragment import convert_time, timing_maps
from karaoke_app.infrastructure.media.instrumental import youtube_url
from .design_canvas import DesignCanvas
from .timeline import envelope


class KaraokeStage(DesignCanvas):
    message = Signal(str)

    def __init__(self, playing):
        super().__init__()
        self.playing = playing
        self.video_pending = False
        self.maps = []
        self.wave_job = None
        self.wave_pool = ThreadPoolExecutor(max_workers=1)
        self.video = QMediaPlayer(self)
        self.sink = QVideoSink(self)
        self.video.setVideoSink(self.sink)
        self.sink.videoFrameChanged.connect(self.receive_frame, Qt.QueuedConnection)
        self.video.mediaStatusChanged.connect(self.video_ready, Qt.QueuedConnection)
        self.video.errorOccurred.connect(lambda: self.message.emit(self.video.errorString()))

    def release(self):
        self.video_pending = False
        self.maps = []
        self.video.stop()
        self.video.setSource(QUrl())
        self.frame = None
        self.samples = []
        if self.wave_job:
            self.wave_job.cancel()
            self.wave_job = None

    def shutdown(self):
        self.release()
        self.wave_pool.shutdown(wait=False, cancel_futures=True)

    def video_ready(self, status):
        if status == QMediaPlayer.LoadedMedia and self.isVisible() and self.video_pending:
            self.video_pending = False
            if not self.playing():
                self.video.pause()
            self.sync_video(True)

    def load_background(self, path, audio_path):
        self.release()
        opts = self.options
        try:
            if opts.source == "Visualizer":
                self.message.emit("Waveform approximation. Export renders the frequency spectrum.")
                if audio_path and not self.wave_job and not self.samples:
                    self.wave_job = self.wave_pool.submit(envelope, audio_path)
            elif opts.source == "Image":
                image = QImage(opts.location)
                if image.isNull():
                    raise ValueError("Choose a background image.")
                self.frame = image
            elif opts.source == "Local video" or "YouTube" in opts.source:
                clip = Path(opts.location)
                if "YouTube" in opts.source:
                    video_id = youtube_url(opts.location).split("v=")[-1]
                    clip = APP_DIR / "downloads/youtube" / video_id / "video.mp4"
                    if not clip.is_file():
                        raise ValueError("Video not cached. Run Preview 12 s in Export to download it. Showing a gradient.")
                if not clip.is_file():
                    raise ValueError("Choose a local video.")
                if opts.synchronize and path:
                    self.maps = timing_maps(path.parent.parent / "alignment")
                self.video_pending = True
                self.video.setSource(QUrl.fromLocalFile(str(clip.resolve())))
        except (OSError, ValueError, RuntimeError, TypeError) as exc:
            self.message.emit(str(exc))
        self.update()

    def receive_frame(self, frame):
        if self.isVisible() and not self.video.source().isEmpty() and frame.isValid():
            self.frame = frame.toImage()
            self.update()

    def sync_video(self, force=False):
        if self.video_pending or self.video.source().isEmpty():
            return
        ms = max(0, round(convert_time(self.time, self.maps)*1000))
        if self.video.duration() and ms >= self.video.duration():
            if self.video.isPlaying():
                self.video.pause()
            if force:
                self.video.setPosition(max(0, self.video.duration()-50))
            return
        if force or abs(ms-self.video.position()) > 120:
            self.video.setPosition(ms)
        if self.playing() and not self.video.isPlaying():
            self.video.play()
        elif not self.playing() and self.video.isPlaying():
            self.video.pause()

    def animate(self):
        if self.wave_job and self.wave_job.done():
            job, self.wave_job = self.wave_job, None
            if not job.exception():
                self.samples = job.result()
                self.update()
        if self.playing():
            self.sync_video()
