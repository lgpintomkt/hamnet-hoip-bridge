"""Generate a 425 Hz dial tone as a local mono PCM WAV file."""
from array import array
import math
from pathlib import Path
import sys
import wave


def write_prompts(directory):
    rate = 8000
    length = 47 * rate  # Longer than the 45-second dialing window.
    ramp = round(rate * 0.005)
    data = array("h", (
        int(4600 * min(1.0, i / ramp, (length - 1 - i) / ramp)
            * math.sin(2 * math.pi * 425 * i / rate))
        for i in range(length)
    ))
    if sys.byteorder != "little":
        data.byteswap()
    path = Path(directory) / "number.wav"
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        wav.writeframes(data.tobytes())
    return {"number": str(path)}
