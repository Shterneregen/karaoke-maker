from pathlib import Path
import struct
import tempfile
import unittest
import wave

from karaoke_app.infrastructure.media.stem_mix import StemMix


class StemMixTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)

    def track(self, name, data, channels=1, rate=8000):
        path = self.root / name
        with wave.open(str(path), "wb") as track:
            track.setparams((channels, 2, rate, 0, "NONE", "NONE"))
            track.writeframes(struct.pack(f"<{len(data)}h", *data))
        return path

    def test_gain_saturation_stereo_and_random_seek(self):
        song = self.track("music.wav", [400, -200, 30000, -30000, 50, -40], 2)
        vocals = self.track("vocals.wav", [100, 8000])
        mix = StemMix(song, vocals, [])
        self.addCleanup(mix.close)
        self.assertEqual(struct.unpack("<2h", mix.render(0, 1, .5, .25)), (225, -75))
        self.assertEqual(struct.unpack("<2h", mix.render(1, 1, 1, 1)), (32767, -22000))
        self.assertEqual(struct.unpack("<2h", mix.render(2, 1, 1, 1)), (50, -40))
        self.assertEqual(struct.unpack("<2h", mix.render(0, 1, 0, 1)), (100, 100))
        self.assertEqual(mix.render(0, 2, 0, 0), bytes(8))

    def test_delayed_vocal_and_sample_rate_conversion(self):
        song = self.track("music.wav", [0]*20)
        vocals = self.track("vocals.wav", [10, 20, 30, 40], rate=4000)
        mix = StemMix(song, vocals, [((.001, 1.001), (0, 1))])
        self.addCleanup(mix.close)
        self.assertEqual(mix.render(0, 8, 0, 1), bytes(32))
        self.assertEqual(struct.unpack("<8h", mix.render(8, 4, 0, 1))[::2], (10, 15, 20, 25))
