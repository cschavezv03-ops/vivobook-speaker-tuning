"""Tiny LADSPA host: runs the built plugin on numpy arrays."""
import ctypes as C
import pathlib

import numpy as np

LIB = pathlib.Path(__file__).parent.parent / "build" / "speaker_tuning.so"
RATE = 48000
FREQ = [47, 141, 234, 328, 469, 656, 844, 1031, 1313, 1688, 2250, 3000, 3750,
        4688, 5813, 7125, 9000, 11250, 13875, 19688]
FP = C.POINTER(C.c_float)
H = C.c_void_p


class Descriptor(C.Structure):
    _fields_ = [
        ("UniqueID", C.c_ulong), ("Label", C.c_char_p), ("Properties", C.c_int),
        ("Name", C.c_char_p), ("Maker", C.c_char_p), ("Copyright", C.c_char_p),
        ("PortCount", C.c_ulong), ("PortDescriptors", C.POINTER(C.c_int)),
        ("PortNames", C.POINTER(C.c_char_p)), ("PortRangeHints", H),
        ("ImplementationData", H),
        ("instantiate", C.CFUNCTYPE(H, H, C.c_ulong)),
        ("connect_port", C.CFUNCTYPE(None, H, C.c_ulong, FP)),
        ("activate", C.CFUNCTYPE(None, H)),
        ("run", C.CFUNCTYPE(None, H, C.c_ulong)),
        ("run_adding", H), ("set_run_adding_gain", H), ("deactivate", H),
        ("cleanup", C.CFUNCTYPE(None, H)),
    ]


def neutral(**extra):
    ctl = {"Enabled": 1, "HP Process": 1, "Ceiling": 0, "Speaker Angle": 10,
           "Level Target": -20}
    ctl.update({f"Freq {i}": f for i, f in enumerate(FREQ, 1)})
    ctl.update({f"MB Top {i}": b for i, b in enumerate((5, 11, 20), 1)})
    ctl.update({k.replace("_", " "): v for k, v in extra.items()})
    return ctl


def process(audio, ctl, block=256):
    """audio: (n, 2..8) array in 7.1 order. Returns (stereo, latency)."""
    lib = C.CDLL(str(LIB))
    lib.ladspa_descriptor.restype = C.POINTER(Descriptor)
    lib.ladspa_descriptor.argtypes = [C.c_ulong]
    d = lib.ladspa_descriptor(0).contents
    names = [d.PortNames[i].decode() for i in range(d.PortCount)]
    unknown = set(ctl) - set(names)
    if unknown:
        raise KeyError(f"unknown controls: {unknown}")
    h = d.instantiate(C.addressof(d), RATE)
    vals = (C.c_float * len(names))(*[ctl.get(n, 0) for n in names])
    base = C.addressof(vals)
    for i in range(10, len(names)):
        d.connect_port(h, i, C.cast(base + 4 * i, FP))
    d.activate(h)
    audio = np.asarray(audio, np.float32)
    src = np.zeros((8, len(audio)), np.float32)
    src[:audio.shape[1]] = audio.T
    dst = np.zeros((2, len(audio)), np.float32)
    ptr = lambda a, at: C.cast(a.ctypes.data + 4 * at, FP)
    at, n = 0, src.shape[1]
    while at < n:
        size = min(block, n - at)
        for ch in range(8):
            d.connect_port(h, ch, ptr(src[ch], at))
        for ch in (0, 1):
            d.connect_port(h, 8 + ch, ptr(dst[ch], at))
        d.run(h, size)
        at += size
    d.cleanup(h)
    return dst.T, int(vals[10])
