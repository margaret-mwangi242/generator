import time, sys
import soundfile as sf
from kokoro_onnx import Kokoro
t = time.time()
k = Kokoro("models/kokoro-v1.0.int8.onnx", "models/voices-v1.0.bin")
print("load", round(time.time() - t, 2), "s")
print("voices:", len(k.get_voices()), [v for v in k.get_voices() if v[:2] in ("af", "am", "bf", "bm")][:40])
t = time.time()
samples, sr = k.create("Once upon a time, in a garden full of flowers, there lived a little bunny.", voice="af_heart", speed=1.0, lang="en-us")
el = time.time() - t
sf.write("smoke.wav", samples, sr)
print("sr", sr, "audio", round(len(samples) / sr, 2), "s, synth", round(el, 2), "s")
