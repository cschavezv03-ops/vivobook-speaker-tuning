import unittest

import numpy as np

from host import FREQ, RATE, neutral, process


def sine(freq, db=0.0, seconds=1.0):
    t = np.arange(int(RATE * seconds)) / RATE
    s = 10 ** (db / 20) * np.sin(2 * np.pi * freq * t)
    return np.column_stack([s, s])


def level(x):
    """Peak-equivalent level in dB of the settled second half."""
    x = x[len(x) // 2:, 0]
    return 20 * np.log10(np.sqrt(2 * np.mean(x ** 2)) + 1e-12)


def noise(seconds=1.0, db=-20, seed=1):
    rng = np.random.default_rng(seed)
    return 10 ** (db / 20) * rng.standard_normal((int(RATE * seconds), 2))


class Plugin(unittest.TestCase):
    def test_neutral_is_transparent_and_latency_is_reported(self):
        x = noise(db=-30)
        for enabled in (0, 1):
            y, lat = process(x, neutral(Enabled=enabled))
            err = y[lat + 2048:] - x[2048:len(x) - lat]
            self.assertLess(np.abs(err).max(), 1e-4)

    def test_channels_stay_separate(self):
        x = noise(db=-30)
        x[:, 1] = 0
        y, _ = process(x, neutral(EQ_10=6))
        self.assertLess(np.abs(y[:, 1]).max(), 1e-4)

    def test_output_does_not_depend_on_block_size(self):
        x = noise(0.3)
        a, _ = process(x, neutral(EQ_4=6, IEQ_Amount=0.6, Regulator=1), 64)
        b, _ = process(x, neutral(EQ_4=6, IEQ_Amount=0.6, Regulator=1), 1021)
        np.testing.assert_array_equal(a, b)

    def test_eq_gain_at_band_centres(self):
        ctl = neutral(**{f"EQ_{i}": (-1) ** i * 3 for i in range(1, 21)})
        for i in (3, 8, 14, 17):
            y, _ = process(sine(FREQ[i - 1], -30), ctl)
            self.assertAlmostEqual(level(y) + 30, (-1) ** i * 3, delta=0.8)

    def test_pregain(self):
        y, _ = process(sine(1031, -30), neutral(Pregain=6))
        self.assertAlmostEqual(level(y), -24, delta=0.1)

    def test_limiter_never_exceeds_ceiling(self):
        x = noise(db=0)
        x[20000:20010] = 8
        y, _ = process(x, neutral(Pregain=12, Ceiling=-0.3))
        self.assertLessEqual(np.abs(y).max(), 10 ** (-0.3 / 20) + 1e-6)

    def test_regulator_holds_band_below_threshold(self):
        ctl = neutral(Regulator=1, Pregain=6, Thr_4=-13, Iso_4=1)
        y, _ = process(sine(328, 0), ctl)
        self.assertLessEqual(level(y), -13 + 1)  # 1 dB for leakage
        # The same tone well below threshold_low is left alone.
        y, _ = process(sine(328, -40), ctl)
        self.assertAlmostEqual(level(y), -34, delta=0.2)

    def test_isolated_band_does_not_duck_others(self):
        x = sine(328, -3) + sine(5812, -30)
        ctl = neutral(Regulator=1, Thr_4=-13, Iso_4=1, Iso_3=1, Iso_5=1)
        y, _ = process(x, ctl)
        spec = np.abs(np.fft.rfft(y[-24000:, 0] * np.hanning(24000)))
        self.assertAlmostEqual(20 * np.log10(spec[5812 // 2] / 6000), -30, delta=0.7)

    def test_compressor_ratio(self):
        ctl = neutral(MBC=1, MB_Thr_1=-20, MB_Thr_2=-20, MB_Thr_3=-20,
                      MB_Slope_1=0.5, MB_Slope_2=0.5, MB_Slope_3=0.5)
        y, _ = process(sine(1031, -6), ctl)
        self.assertAlmostEqual(level(y), -13, delta=0.3)

    def test_ieq_moves_spectrum_towards_target_within_range(self):
        ctl = neutral(IEQ_Amount=1, **{f"IEQ_{i}": 0 for i in range(1, 21)})
        x = noise(12, -30)
        y, lat = process(x, ctl)

        def bands(s):
            s = s[-4 * RATE:, 0]
            p = np.abs(np.fft.rfft(s)) ** 2
            f = np.fft.rfftfreq(len(s), 1 / RATE)
            mid = [(a + b) / 2 for a, b in zip(FREQ, FREQ[1:])]
            edges = [0, *mid, RATE / 2]
            return np.array([10 * np.log10(p[(f >= a) & (f < b)].sum())
                             for a, b in zip(edges, edges[1:])])

        bx, by = bands(x), bands(y)
        self.assertLess(np.std(by), np.std(bx) - 1)
        self.assertLessEqual(np.abs(by - bx).max(), 6.5)

    def test_silence_and_bad_samples(self):
        x = np.zeros((RATE, 2))
        x[100] = np.nan
        x[200] = np.inf
        y, _ = process(x, neutral(IEQ_Amount=1, MBC=1, Regulator=1, Pregain=6))
        self.assertEqual(np.abs(y).max(), 0)


if __name__ == "__main__":
    unittest.main()
