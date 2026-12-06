"""Generate local audio prompts without external assets."""
from array import array
import math
from pathlib import Path
import wave
import sys

def write_prompts(directory):
    paths = {}
    rate = 8000
    for stage, count in (("pin", 1), ("number", 2)):
        path = Path(directory) / (stage + ".wav")
        data = array("h", [0] * 800)
        for _ in range(count):
            data.extend(int(6600 * math.sin(2 * math.pi * 600 * i / rate))
                        for i in range(1600))
            data.extend([0] * 800)
        with wave.open(str(path), "wb") as wav:
            wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            if sys.byteorder != "little":
                data.byteswap()
            wav.writeframes(data.tobytes())
        paths[stage] = str(path)
    return paths


