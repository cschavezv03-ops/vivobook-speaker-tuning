"""Short noise bursts that travel around the listener, to judge the surround."""
import math
import random
import struct
import wave

RATE = 48000
STEP = 0.7       # seconds between positions
LEVEL = 0.05     # about -26 dBFS: clearly audible, never loud
CHANNELS = 8     # FL FR FC LFE RL RR SL SR
POSITIONS = [("Frontal izquierdo", 0), ("Centro", 2), ("Frontal derecho", 1),
             ("Lateral derecho", 7), ("Trasero derecho", 5),
             ("Trasero izquierdo", 4), ("Lateral izquierdo", 6)]


def write(path):
    """Write the sequence to a 7.1 WAV file and return its duration."""
    rng = random.Random(1)
    burst = []
    low = 0.0
    length = int(RATE * STEP * 0.75)
    for i in range(length):
        low += 0.25 * (rng.uniform(-1, 1) - low)   # softened noise
        fade = math.sin(math.pi * i / length) ** 0.5
        pulse = 0.6 + 0.4 * math.sin(2 * math.pi * 8 * i / RATE)
        burst.append(int(32767 * LEVEL * 2.5 * low * fade * pulse))
    pause = bytes(2 * CHANNELS * (int(RATE * STEP) - length))
    with wave.open(str(path), "wb") as out:
        out.setnchannels(CHANNELS)
        out.setsampwidth(2)
        out.setframerate(RATE)
        for _, channel in POSITIONS:
            frame = [0] * CHANNELS
            data = bytearray()
            for value in burst:
                frame[channel] = value
                data += struct.pack(f"<{CHANNELS}h", *frame)
            out.writeframes(bytes(data) + pause)
    return STEP * len(POSITIONS)
