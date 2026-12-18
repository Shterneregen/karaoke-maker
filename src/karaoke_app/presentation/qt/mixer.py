"""Independent stem controls and a single audio output for paired recordings."""
import wave

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaPlayer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSlider, QWidget

from karaoke_app.infrastructure.media.fragment import timing_maps
from karaoke_app.infrastructure.media.player import load_recording
from karaoke_app.infrastructure.media.stem_mix import StemMix, pcm_info
from .forms import button


class Channel(QWidget):
    def __init__(self, name, initial, output=None):
        super().__init__()
        self.output = output
        self.mute = button(name, self.apply)
        self.mute.setCheckable(True)
        self.mute.setToolTip("Click to mute or unmute " + name.lower())
        self.level = QSlider(Qt.Horizontal)
        self.level.setRange(0, 100)
        self.level.setAccessibleName(name + " volume")
        self.level.setValue(initial)
        self.level.valueChanged.connect(self.apply)
        self.value = QLabel()
        self.value.setMinimumWidth(42)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.mute)
        layout.addWidget(self.level, 1)
        layout.addWidget(self.value)
        self.apply()

    def apply(self):
        muted = self.mute.isChecked()
        if self.output:
            self.output.setMuted(muted)
            self.output.setVolume(self.level.value()/100)
        self.value.setText("Muted" if muted else f"{self.level.value()}%")

    def gain(self):
        return 0 if self.mute.isChecked() else self.level.value()/100


class Mixer(QWidget):
    def __init__(self, backing_output):
        super().__init__()
        self.backing = Channel("Backing", 100, backing_output)
        self.vocals = Channel("Vocals", 0)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(28)
        layout.addWidget(self.backing)
        layout.addWidget(self.vocals)
        self.transport = MixedPlayback(self)
        self.reset()

    def reset(self):
        self.transport.stop()
        self.vocals.setEnabled(False)
        self.vocals.setToolTip("No separate vocal track in this project.")
        self.backing.setEnabled(False)
        self.backing.mute.setText("Backing")

    def configure(self, path, backing):
        self.reset()
        self.backing.setEnabled(True)
        try:
            _, voice = load_recording(path, prefer_instrumental=False)
            if voice.samefile(backing):
                if voice.name.lower() == "vocals.wav":
                    self.backing.mute.setText("Vocals only")
                return False
            self.transport.configure(backing, voice, timing_maps(path.parent.parent / "alignment"))
        except (OSError, ValueError, TypeError, EOFError, wave.Error) as exc:
            self.vocals.setToolTip(f"Vocal track unavailable: {exc}")
            return False
        self.vocals.setToolTip(str(voice))
        self.vocals.setEnabled(True)
        return True


class MixedPlayback(QObject):
    """Feed interleaved stereo frames to Qt. Both stems share the device clock."""
    playbackStateChanged = Signal(object)
    positionChanged = Signal(int)
    failed = Signal(str)

    def __init__(self, mixer):
        super().__init__(mixer)
        self.mixer = mixer
        self.sink = None
        self.mix = None
        self.ms = self.length = 0
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.setInterval(12)
        self.timer.timeout.connect(self.feed)

    def configure(self, backing, voice, maps):
        self.sources = backing, voice, maps
        rate, frames = pcm_info(backing)
        pcm_info(voice)
        self.length = round(frames*1000/rate)

    def duration(self):
        return self.length

    def position(self):
        return self.ms

    def isPlaying(self):
        return self.sink is not None

    def setPosition(self, ms):
        self.ms = max(0, min(ms, self.length))
        if self.isPlaying():
            if self.ms == self.length:
                self.release()
                self.playbackStateChanged.emit(QMediaPlayer.StoppedState)
            else:
                # Switch both stems at the next buffer boundary without reopening the audio device.
                self.frame = round(self.ms * self.mix.rate / 1000)
                self.origin = self.ms - round(self.written * 250 / self.mix.rate)
                self.pending = b""
        self.positionChanged.emit(self.ms)

    def play(self):
        if self.isPlaying():
            return
        if self.ms >= self.length:
            self.ms = 0
        try:
            self.mix = StemMix(*self.sources)
            rate = self.mix.rate
            fmt = QAudioFormat()
            fmt.setSampleRate(rate)
            fmt.setChannelCount(2)
            fmt.setSampleFormat(QAudioFormat.Int16)
            self.sink = QAudioSink(fmt, self)
            self.sink.setBufferSize(rate * 4 // 10)
            self.device = self.sink.start()
            if not self.device:
                raise OSError("Unable to start the audio output.")
            self.origin = self.ms
            self.written = 0
            self.frame = round(self.origin * rate / 1000)
            self.pending = b""
            self.timer.start()
            self.playbackStateChanged.emit(QMediaPlayer.PlayingState)
            self.feed()
        except (OSError, EOFError, ValueError, wave.Error) as exc:
            self.pause()
            self.failed.emit(str(exc))

    def feed(self):
        if not self.sink:
            return
        try:
            played = self.sink.processedUSecs()
            drained = (self.frame >= self.mix.frames and not self.pending
                       and played >= self.written * 250000 // self.mix.rate)
            if drained:
                self.ms = self.length
                self.positionChanged.emit(self.ms)
                self.pause()
                return
            current = min(self.length, self.origin + played // 1000)
            if current > self.ms:
                self.ms = current
                self.positionChanged.emit(self.ms)
            free = self.sink.bytesFree()
            while free >= 4:
                if not self.pending:
                    count = min(self.mix.frames - self.frame, self.mix.rate//50, free//4)
                    if count <= 0:
                        break
                    self.pending = self.mix.render(self.frame, count, self.mixer.backing.gain(),
                                                   self.mixer.vocals.gain())
                    self.frame += count
                written = self.device.write(self.pending[:free])
                if written < 0:
                    raise OSError("Audio device stopped accepting data.")
                if not written:
                    break
                self.pending = self.pending[written:]
                self.written += written
                free -= written
        except (OSError, EOFError, ValueError, wave.Error) as exc:
            self.pause()
            self.failed.emit(str(exc))

    def release(self):
        self.timer.stop()
        if self.sink:
            self.sink.reset()
            self.sink.deleteLater()
            self.sink = self.device = None
        if self.mix:
            self.mix.close()
            self.mix = None

    def pause(self):
        self.release()
        self.playbackStateChanged.emit(QMediaPlayer.PausedState)

    def stop(self):
        if self.isPlaying() or self.ms:
            self.release()
            self.ms = 0
            self.positionChanged.emit(0)
            self.playbackStateChanged.emit(QMediaPlayer.StoppedState)
