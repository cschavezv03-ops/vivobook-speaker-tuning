"""Reads a Dolby DAX3 tuning XML.

Gains are integers in 1/16 dB; compressor slopes are Q15; the amounts of the
intelligent equalizer and the dialogue enhancer run from 0 to 16 and the
leveler's from 0 to 10.
"""
import sys
import xml.etree.ElementTree as ET

from . import neutral

BANDS = 20
GROUPS = 3
# Dolby's profile for each of ours, in the order the interface shows them.
PROFILES = {
    "dynamic": "dynamic",
    "movie": "movie",
    "music": "music",
    "game": "game",
    "voice": "voice",
    "custom": "personalize_user1",
}
IEQ_CURVES = ("detailed", "balanced", "warm")


class TuningError(Exception):
    """The file is not a tuning this program understands."""


def ints(text):
    return [int(x) for x in text.split(",")]


def _find(parent, name):
    node = parent.find(name)
    if node is None:
        raise TuningError(f"missing <{name}>")
    return node


def _number(parent, name):
    return int(_find(parent, name).get("value"))


def _bands(parent, name, constants):
    node = _find(parent, name)
    if node.get("value"):
        values = ints(node.get("value"))
    elif node.get("preset") in constants:
        values = ints(constants[node.get("preset")].get("target"))
    else:
        raise TuningError(f"cannot resolve <{name}>")
    if len(values) != BANDS:
        raise TuningError(f"<{name}> has {len(values)} bands, not {BANDS}")
    return values


def _profile(node, constants):
    cp, dev = _find(node, "tuning-cp"), _find(node, "tuning-vlldp")
    left = _bands(dev, "audio-optimizer-bands/ch_00", constants)
    right = _bands(dev, "audio-optimizer-bands/ch_01", constants)
    groups = [ints(_find(dev, f"mb-compressor-tuning/band_group_{g}").get("value"))
              for g in range(GROUPS)]
    curve = (_find(cp, "ieq-bands-set").get("preset") or "").removeprefix("ieq_")
    leveler = _number(cp, "volume-leveler-amount") / 10
    return {
        # Speaker correction and protection: fixed, not offered to the user.
        # The engine shares one curve between channels, so average them.
        "eq": [(a + b) / 32 * _number(dev, "audio-optimizer-enable")
               for a, b in zip(left, right)],
        "pregain": _number(cp, "volmax-boost") / 16,
        "regulator": _number(cp, "regulator-enable"),
        "threshold": [v / 16 for v in
                      _bands(dev, "regulator-tuning/threshold_high", constants)],
        "isolated": _bands(dev, "regulator-tuning/isolated_band", constants),
        "mbc": int(_number(dev, "mb-compressor-enable")
                   and _number(dev, "mb-compressor-tuning/group_count") == GROUPS),
        "mb_top": [g[0] for g in groups],
        "mb_threshold": [g[1] / 16 for g in groups],
        "mb_slope": [g[2] / 32767 for g in groups],
        "ieq_amount": _number(cp, "ieq-amount") / 16,
        "surround_boost": _number(cp, "surround-boost") / 16,
        "speaker_angle": _number(cp, "virtualizer-front-speaker-angle"),
        "level_target": _number(cp, "volume-leveler-out-target") / 16,
        # What the user can change starts from Dolby's choice.
        "defaults": {
            "ieq": curve if _number(cp, "ieq-enable") and curve in IEQ_CURVES
                   else "off",
            "geq": [0.0] * 10,
            "surround": bool(_number(cp, "surround-decoder-enable")),
            "surround_amount": 0.7,
            "dialog": bool(_number(cp, "dialog-enhancer-enable")),
            "dialog_amount": _number(cp, "dialog-enhancer-amount") / 16,
            "leveler": bool(_number(cp, "volume-leveler-enable") and leveler),
            "leveler_amount": leveler or 0.3,
        },
    }


def read(path):
    """Return {"neutral", "freq", "ieq": {curve: bands}, "profiles": {name: ...}}."""
    try:
        root = ET.parse(path).getroot()
        constants = {e.tag: e for e in _find(root, "constant")}
        speaker = _find(root, "endpoint[@type='internal_speaker']")
        profiles = {
            name: _profile(_find(speaker, f"profile[@type='{dolby}']"), constants)
            for name, dolby in PROFILES.items()
        }
        freq = ints(constants["band_20_freq"].get("fs_48000"))
        ieq = {c: [v / 16 for v in ints(constants[f"ieq_{c}"].get("target"))]
               for c in IEQ_CURVES}
    except (ET.ParseError, OSError, KeyError, ValueError, TypeError,
            AttributeError) as err:
        raise TuningError(f"{path}: {err!r}") from err
    if len(freq) != BANDS or any(len(v) != BANDS for v in ieq.values()):
        raise TuningError(f"{path}: expected {BANDS} bands")
    return {"neutral": False, "freq": freq, "ieq": ieq, "profiles": profiles}


def load(path):
    """The manufacturer's tuning if it was installed; otherwise a neutral one."""
    if path.exists():
        try:
            return read(path)
        except TuningError as err:
            print(f"speaker-tuning: {err}; using the neutral tuning", file=sys.stderr)
    return neutral.tuning()
