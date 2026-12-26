"""Equal-loudness contours (ISO 226:2003).

The table is the one in IoSR's MATLAB toolbox (University of Surrey, MIT).
"""
import bisect
import math

F = [20, 25, 31.5, 40, 50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630,
     800, 1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000, 10000,
     12500]
ALPHA = [.532, .506, .480, .455, .432, .409, .387, .367, .349, .330, .315, .301,
         .288, .276, .267, .259, .253, .250, .246, .244, .243, .243, .243, .242,
         .242, .245, .254, .271, .301]
LU = [-31.6, -27.2, -23.0, -19.1, -15.9, -13.0, -10.3, -8.1, -6.2, -4.5, -3.1,
      -2.0, -1.1, -0.4, 0.0, 0.3, 0.5, 0.0, -2.7, -4.1, -1.0, 1.7, 2.5, 1.2,
      -2.1, -7.1, -11.2, -10.7, -3.1]
TF = [78.5, 68.7, 59.5, 51.1, 44.0, 37.5, 31.5, 26.5, 22.1, 17.9, 14.4, 11.4,
      8.6, 6.2, 4.4, 3.0, 2.2, 2.4, 3.5, 1.7, -1.3, -4.2, -6.0, -5.4, -1.5, 6.0,
      12.6, 13.9, 12.3]


def contour(phon):
    """Sound pressure level (dB) that sounds as loud as `phon` at 1 kHz."""
    out = []
    for a, lu, tf in zip(ALPHA, LU, TF):
        af = (4.47e-3 * (10 ** (0.025 * phon) - 1.15)
              + (0.4 * 10 ** ((tf + lu) / 10 - 9)) ** a)
        out.append(10 / a * math.log10(af) - lu + 94)
    return out


def interpolate(x, xs, ys):
    """Linear over log-frequency, held flat beyond the ends."""
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    i = bisect.bisect_right(xs, x)
    t = math.log(x / xs[i - 1]) / math.log(xs[i] / xs[i - 1])
    return ys[i - 1] + t * (ys[i] - ys[i - 1])


def loudness_slopes(freqs, high=75, low=45):
    """dB to add at each frequency per dB of volume taken off, so the balance
    heard at `high` phon is kept when listening more quietly."""
    a, b = contour(high), contour(low)
    slope = [max(0.0, 1 - (h - l) / (high - low)) for h, l in zip(a, b)]
    return [interpolate(f, F, slope) for f in freqs]
