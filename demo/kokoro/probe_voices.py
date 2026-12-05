import sys
import numpy as np
from kokoro_onnx import Kokoro
k = Kokoro("models/kokoro-v1.0.int8.onnx", "models/voices-v1.0.bin")
line = "Benny! Where are you going so fast?"
for v in ["af_heart", "af_bella", "af_sky", "af_nicole", "af_nova", "af_jessica", "bf_emma", "bf_lily", "am_puck", "am_echo", "am_liam", "am_adam"]:
    s, sr = k.create(line, voice=v, speed=1.0, lang="en-us" if v[0] == "a" else "en-gb")
    x = s.astype(np.float64)
    # crude median f0 by autocorrelation over voiced frames
    f0s = []
    for i in range(0, len(x) - 1024, 512):
        fr = x[i:i + 1024] * np.hanning(1024)
        if np.sqrt(np.mean(fr ** 2)) < 0.02:
            continue
        ac = np.correlate(fr, fr, "full")[1023:]
        lo, hi = int(sr / 500), int(sr / 70)
        p = lo + int(np.argmax(ac[lo:hi]))
        if ac[p] > 0.3 * ac[0]:
            f0s.append(sr / p)
    print(v, "median f0", round(float(np.median(f0s)), 1) if f0s else None, "dur", round(len(s) / sr, 2))
