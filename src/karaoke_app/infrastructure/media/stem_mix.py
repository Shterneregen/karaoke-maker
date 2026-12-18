"""Mix PCM WAV stems on the backing track's sample clock."""
from array import array
from contextlib import ExitStack
from sys import byteorder
import wave

from .fragment import convert_time


def pcm_info(path):
    with wave.open(str(path), "rb") as track:
        if track.getsampwidth() != 2 or track.getnchannels() not in (1, 2):
            raise ValueError("The mixer needs mono or stereo 16-bit PCM WAV tracks.")
        return track.getframerate(), track.getnframes()


def samples(track, first, count):
    """Read stereo samples, padding silence outside a stem's recorded interval."""
    data = array("h", [0]) * (2 * min(count, max(0, -first)))
    if first < track.getnframes() and first + count > 0:
        if track.tell() != max(0, first):
            track.setpos(max(0, first))
        frames = array("h", track.readframes(count - len(data)//2))
        if byteorder == "big":
            frames.byteswap()
        if track.getnchannels() == 1:
            stereo = array("h", [0]) * (2 * len(frames))
            stereo[::2] = stereo[1::2] = frames
            frames = stereo
        data.extend(frames)
    data.extend([0] * (count*2 - len(data)))
    return data


class StemMix:
    def __init__(self, backing, vocals, maps):
        self.rate, self.frames = pcm_info(backing)
        self.vocal_rate, _ = pcm_info(vocals)
        self.maps = maps
        self.files = ExitStack()
        try:
            self.backing = self.files.enter_context(wave.open(str(backing), "rb"))
            self.voice = self.files.enter_context(wave.open(str(vocals), "rb"))
        except Exception:
            self.close()
            raise

    def close(self):
        self.files.close()

    def vocal_frame(self, frame):
        return round(convert_time(frame / self.rate, self.maps) * self.vocal_rate)

    def vocal_samples(self, first, count):
        start = self.vocal_frame(first)
        length = self.vocal_frame(first + count) - start
        # A discontinuity in a timing map can skip an entire musical section.
        if start + length <= 0 or length <= 0 or length > 2 * count * self.vocal_rate / self.rate:
            return array("h", [0]) * (count * 2)
        if length == count:
            return samples(self.voice, start, count)
        raw = samples(self.voice, start, length + 1)
        result = array("h")
        for i in range(count):
            frame, part = divmod(i * length, count)
            if start + frame < 0:
                result.extend((0, 0))
                continue
            for channel in (0, 1):
                j = 2*frame + channel
                result.append((raw[j]*(count-part) + raw[j+2]*part) // count)
        return result

    def render(self, first, count, music, voice):
        data = samples(self.backing, first, count) if music else array("h", [0]) * (2*count)
        if voice:
            vocal = self.vocal_samples(first, count)
            for i, sample in enumerate(vocal):
                level = int(data[i]*music + sample*voice)
                data[i] = min(32767, max(-32768, level))
        elif music != 1 and music:
            for i, sample in enumerate(data):
                data[i] = int(sample*music)
        if byteorder == "big":
            data.byteswap()
        return data.tobytes()
