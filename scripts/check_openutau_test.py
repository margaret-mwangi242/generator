"""Waits for the OpenUtau export of the test rhyme, then checks pitch accuracy and mixes it with the music."""
import json
import math
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np  # noqa: E402

from app.audio import singstyle as SS, synth  # noqa: E402
from app.core.config import tool_path  # noqa: E402

d = Path(__file__).resolve().parents[1] / "cache" / "openutau_test"
src = d / "rhyme.wav"
while not src.exists():
    time.sleep(3)
size = -1
while src.stat().st_size != size:          # wait until OpenUtau has finished writing
    size = src.stat().st_size
    time.sleep(3)
conv = d / "vocal_16bit.wav"
subprocess.run([tool_path("ffmpeg"), "-y", "-loglevel", "error", "-i", str(src), "-ac", "1", "-ar", "44100",
                "-c:a", "pcm_s16le", str(conv)], check=True)
x, sr = synth.read_wav(conv)
meta = json.loads((d / "meta.json").read_text())
tl = meta["timeline"]
from app.audio import music  # noqa: E402
song, ev = music.compose(tl, "playful", key="C", seed=11, melody=True, narration=True)
notes = [e for e in ev if "line" in e]
errs, measured = [], 0
for n in notes:
    a, b = int((n["t"] + n["dur"] * 0.3) * sr), int((n["t"] + n["dur"] * 0.7) * sr)
    f = SS.measure_pitch(x[a:b]) if b > a else 0
    if f:
        measured += 1
        e = abs(12 * math.log2(f / (440 * 2 ** ((n["midi"] - 69) / 12))))
        errs.append(min(e, abs(e - 12)))
errs = np.array(errs)
print(f"vocal length {len(x) / sr:.1f}s, peak {np.max(np.abs(x)):.2f}")
print(f"notes with measurable pitch: {measured}/{len(notes)}; median error {np.median(errs):.2f} semitones; "
      f"within half a semitone: {100 * np.mean(errs < 0.5):.0f}%")
n = len(song)
voc = np.zeros(n)
voc[:min(n, len(x))] = x[:n]
duck = 0.55
mix = song * duck + np.stack([voc, voc], 1) * 0.95
synth.write_wav(d / "real_singing_mix_raw.wav", synth.soft_limit(mix))
out = Path(__file__).resolve().parents[1] / "cache" / "previews" / "real_singing_test.wav"
subprocess.run([tool_path("ffmpeg"), "-y", "-loglevel", "error", "-i", str(d / "real_singing_mix_raw.wav"), "-af",
                "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "44100", str(out)], check=True)
print("MIX", out)
