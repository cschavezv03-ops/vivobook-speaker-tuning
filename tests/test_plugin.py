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

    # -- surround ---------------------------------------------------------
    def test_surround_keeps_mono_untouched(self):
        x = noise(db=-30)
        x[:, 1] = x[:, 0]
        for hp in (0, 1, 2):
            y, lat = process(x, neutral(Surround=1, Output=hp))
            err = y[lat + 2048:] - x[2048:len(x) - lat]
            self.assertLess(np.abs(err).max(), 1e-4)

    def test_surround_on_speakers_widens_but_is_bounded(self):
        x = noise(2, db=-30)
        x[:, 1] = -x[:, 0]  # pure side
        y, _ = process(x, neutral(Surround=1))
        gain = 20 * np.log10(y[RATE:].std() / x[RATE:].std())
        self.assertGreater(gain, 2)
        self.assertLessEqual(gain, 8.1)

    def test_surround_leaves_bass_side_alone(self):
        x = sine(94, -30)
        x[:, 1] *= -1
        y, _ = process(x, neutral(Surround=1))
        self.assertAlmostEqual(level(y), -30, delta=0.3)

    def test_headphones_match_spherical_head(self):
        """A left surround reaches the left ear first and louder."""
        for channel in (4, 6):  # RL alone is a 5.1 surround
            x = np.zeros((RATE, 8))
            x[:, channel] = noise(db=-30)[:, 0]
            y, _ = process(x, neutral(Surround=1, Output=1))
            y = y[RATE // 2:]
            spec = np.abs(np.fft.rfft(y, axis=0)) ** 2
            f = np.fft.rfftfreq(len(y), 1 / RATE)
            hi = (f > 3200) & (f < 5000)
            ild = 10 * np.log10(spec[hi, 0].sum() / spec[hi, 1].sum())
            self.assertGreater(ild, 9)  # KEMAR: 8.8 dB, model: 15 dB
            low = np.fft.irfft(np.fft.rfft(y, axis=0) * (f < 1500)[:, None], axis=0)
            lags = np.arange(-60, 61)
            cc = [np.dot(low[100:-100, 0], np.roll(low[:, 1], -k)[100:-100])
                  for k in lags]
            itd = lags[np.argmax(cc)] / RATE * 1e6
            self.assertAlmostEqual(itd, 655, delta=120)

    def test_downmix_when_surround_is_off(self):
        for channel, gain in ((2, 0.7071), (4, 0.7071), (6, 0.7071)):
            x = np.zeros((RATE, 8))
            x[:, channel] = sine(1031, -20)[:, 0]
            y, _ = process(x, neutral())
            self.assertAlmostEqual(level(y), -20 + 20 * np.log10(gain), delta=0.1)

    def test_full_scale_multichannel_does_not_clip(self):
        rng = np.random.default_rng(4)
        x = np.clip(rng.standard_normal((RATE, 8)), -1, 1)
        for hp in (0, 1, 2):
            y, _ = process(x, neutral(Surround=1, Surround_Boost=6, Pregain=6,
                                      Output=hp, Ceiling=-0.3))
            self.assertLessEqual(np.abs(y).max(), 0.967)

    # -- dialogue, leveler, loudness ---------------------------------------
    def test_dialog_lifts_centred_speech_band_only(self):
        ctl = neutral(Dialog=1)
        for freq, gain in ((2250, 9), (141, 0)):
            y, _ = process(sine(freq, -30), ctl)
            self.assertAlmostEqual(level(y) + 30, gain, delta=0.5)
        x = sine(2250, -30)
        x[:, 1] *= -1
        y, _ = process(x, ctl)
        self.assertAlmostEqual(level(y), -30, delta=0.3)

    def test_leveler_reaches_bs1770_target(self):
        # A stereo 1 kHz sine at X dBFS measures X LKFS.
        for source in (-30, -14):
            y, _ = process(sine(1031, source, 14), neutral(Leveler=1))
            self.assertAlmostEqual(level(y), -20, delta=1.2)

    def test_leveler_does_not_lift_silence(self):
        x = noise(8, db=-85)
        y, _ = process(x, neutral(Leveler=1))
        self.assertLess(20 * np.log10(y[-RATE:].std()), -84)

    def test_loudness_follows_attenuation(self):
        for atten, gain in ((0, 0), (10, 3), (90, 9)):
            y, _ = process(sine(141, -40), neutral(Attenuation=atten, **{
                f"Loud_{i}": 0.3 for i in range(1, 21)}))
            self.assertAlmostEqual(level(y) + 40, gain, delta=0.2)

    # -- headphones ---------------------------------------------------------
    def test_headphones_skip_speaker_tuning_but_keep_user_eq(self):
        ctl = neutral(Output=1, Pregain=6, MBC=1, Regulator=1, Thr_8=-40,
                      Iso_8=1, EQ_8=6, User_8=3)
        y, _ = process(sine(1031, -20), ctl)
        self.assertAlmostEqual(level(y), -17, delta=0.2)

    def test_external_speakers_skip_the_tuning_and_get_surround(self):
        ctl = neutral(Output=2, Pregain=6, EQ_8=6, User_8=3)
        y, _ = process(sine(1031, -20), ctl)
        self.assertAlmostEqual(level(y), -17, delta=0.2)
        x = np.zeros((RATE, 8))
        x[:, 6] = noise(db=-30)[:, 0]
        y, _ = process(x, neutral(Output=2, Surround=1))
        self.assertGreater(y[RATE // 2:, 0].std(), 1.3 * y[RATE // 2:, 1].std())


if __name__ == "__main__":
    unittest.main()
