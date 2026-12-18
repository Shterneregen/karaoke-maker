"""An audience-only window: no transport, mixer or second audio stream."""
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from .stage import KaraokeStage


class AudienceWindow(QWidget):
    closed = Signal()

    def __init__(self, player):
        super().__init__(player, Qt.Window | Qt.FramelessWindowHint)
        self.player = player
        self.setWindowTitle("KaraokeMaker — Karaoke")
        self.target = None
        self.stage = KaraokeStage(lambda: player.media.isPlaying())
        self.stage.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.stage.message.connect(player.status.setText)
        self.setCursor(Qt.BlankCursor)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.stage)
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.tick)

    def present(self, screen):
        if screen not in QApplication.screens() or not self.player.path:
            return
        self.target = screen
        self.setScreen(screen)
        self.setGeometry(screen.geometry())
        self.load_project()
        self.showFullScreen()
        self.timer.start()

    def load_project(self):
        player = self.player
        self.stage.options = player.video_options()
        self.stage.set_lines(player.lines, player.media.duration()/1000)
        self.stage.time = player.media.position()/1000
        self.stage.load_background(player.path, player.audio_path)

    def tick(self):
        self.stage.animate()

    def sync(self, ms, seek=False):
        self.stage.time = ms / 1000
        self.stage.update()
        if seek:
            self.stage.sync_video(True)

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key_Escape, Qt.Key_F11):
            self.close()
        elif key == Qt.Key_Space:
            if not event.isAutoRepeat():
                self.player.toggle()
        elif key in (Qt.Key_Left, Qt.Key_Right):
            self.player.skip(5000 if key == Qt.Key_Right else -5000)
        else:
            super().keyPressEvent(event)

    def mouseDoubleClickEvent(self, event):
        self.close()

    def closeEvent(self, event):
        self.timer.stop()
        self.target = None
        self.stage.release()
        self.closed.emit()
        super().closeEvent(event)
