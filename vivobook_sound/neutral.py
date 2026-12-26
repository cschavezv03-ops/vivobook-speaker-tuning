"""A tuning of our own, for laptops without one from the manufacturer.

It knows nothing about the internal speakers, so it neither corrects them nor makes
them louder: that would risk distortion. Everything else works as usual. The values
are this project's choices; none come from Dolby's files.
"""
from . import hearing

FREQ = [47, 141, 234, 328, 469, 656, 844, 1031, 1313, 1688, 2250, 3000, 3750, 4688,
        5813, 7125, 9000, 11250, 13875, 19688]    # centres the engine resolves

# Balance the smart equalizer aims for, in dB per band. "Balanced" is even up to 4 kHz
# and then falls as recorded music does; the others lean to one side of it.
POINTS = [50, 100, 250, 1000, 4000, 8000, 16000, 20000]
CURVES = {
    "detailed": [-5, -1, 0, 0, 1.5, -3, -10.5, -16],
    "balanced": [-4, 0, 1, 0, -1, -6, -14, -20],
    "warm": [-2, 2, 2.5, 0, -3, -9, -17.5, -24],
}

# Starting point of each profile: smart equalizer and strength of each effect.
STARTS = {
    "dynamic": {"ieq": "balanced", "surround": 0.5, "dialog": 0.3},
    "movie": {"surround": 0.7, "dialog": 0.4, "leveler": 0.4},
    "music": {"ieq": "balanced"},
    "game": {"surround": 0.7},
    "voice": {"dialog": 0.6, "leveler": 0.3},
    "custom": {},
}
USUAL = {"surround": 0.6, "dialog": 0.4, "leveler": 0.3}   # when first turned on


def _profile(start):
    defaults = {"ieq": start.get("ieq", "off"), "geq": [0.0] * 10}
    for effect, usual in USUAL.items():
        defaults[effect] = effect in start
        defaults[f"{effect}_amount"] = start.get(effect, usual)
    flat = [0.0] * len(FREQ)
    return {
        "eq": flat, "pregain": 0.0,
        "regulator": 0, "threshold": flat, "isolated": flat,
        "mbc": 0, "mb_top": [7, 14, 20], "mb_threshold": [0.0] * 3,
        "mb_slope": [1.0] * 3,
        "ieq_amount": 0.5, "surround_boost": 3.0, "speaker_angle": 10,
        "level_target": -20.0, "defaults": defaults,
    }


def tuning():
    """The same structure that reading a manufacturer's file gives."""
    return {
        "neutral": True, "freq": list(FREQ),
        "ieq": {name: [hearing.interpolate(f, POINTS, curve) for f in FREQ]
                for name, curve in CURVES.items()},
        "profiles": {name: _profile(start) for name, start in STARTS.items()},
    }
