"""Kokoro voices for the demo (runs in the isolated demo venv). Writes raw 24 kHz wavs + timings."""
import json
import sys
import time
from pathlib import Path

import soundfile as sf
from kokoro_onnx import Kokoro

VOICES = {"narrator": ("bf_emma", 0.90, "en-gb"), "lily": ("af_jessica", 1.0, "en-us"), "benny": ("am_puck", 1.12, "en-us")}
out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
t0 = time.time()
k = Kokoro(str(Path(__file__).parent / "models/kokoro-v1.0.int8.onnx"), str(Path(__file__).parent / "models/voices-v1.0.bin"))
load = time.time() - t0
stats = {"load_seconds": round(load, 2), "lines": []}
for ln in json.loads(Path(sys.argv[2]).read_text()):
    v, speed, lang = VOICES[ln["who"]]
    t = time.time()
    s, sr = k.create(ln["text"], voice=v, speed=speed, lang=lang)
    el = time.time() - t
    sf.write(out / f"{ln['id']}.wav", s, sr)
    stats["lines"].append({"id": ln["id"], "voice": v, "audio_seconds": round(len(s) / sr, 2), "synth_seconds": round(el, 2)})
    print(ln["id"], v, stats["lines"][-1])
(out / "kokoro_stats.json").write_text(json.dumps(stats, indent=1))
