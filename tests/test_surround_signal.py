import pathlib
import sys
import tempfile
import unittest
import wave

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
from host import RATE, neutral, process  # noqa: E402
from vivobook_sound import surround_test  # noqa: E402


class SurroundSignal(unittest.TestCase):
    def test_each_position_is_heard_on_its_side(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "t.wav"
            seconds = surround_test.write(path)
            with wave.open(str(path)) as f:
                self.assertAlmostEqual(f.getnframes() / RATE, seconds, places=2)
                x = np.frombuffer(f.readframes(f.getnframes()), "<i2")
        x = x.reshape(-1, 8) / 32768
        self.assertLess(np.abs(x).max(), 0.2)
        for hp in (0, 1):
            y, lat = process(x, neutral(Surround=0.7, Headphones=hp))
            size = int(RATE * surround_test.STEP)
            for i, (name, _) in enumerate(surround_test.POSITIONS):
                part = y[lat + i * size:lat + (i + 1) * size]
                diff = 20 * np.log10(part[:, 0].std() / part[:, 1].std())
                if "izquierdo" in name:
                    self.assertGreater(diff, 1.5, name)
                elif "derecho" in name:
                    self.assertLess(diff, -1.5, name)
                else:
                    self.assertAlmostEqual(diff, 0, delta=0.1)


if __name__ == "__main__":
    unittest.main()
