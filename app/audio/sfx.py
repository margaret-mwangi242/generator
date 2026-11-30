"""Procedurally generated sound effects (original, royalty-free)."""
from __future__ import annotations

import numpy as np

from app.core.config import SFX_DIR
from . import synth
from .synth import SR, additive, instrument

SFX_INFO = {
    "boing": "Springy boing (jumps)",
    "pop": "Bubble pop",
    "chime": "Sparkly chime (title / magic)",
    "whoosh": "Soft whoosh (scene change)",
    "twinkle": "Twinkle sparkle (stars)",
    "clap": "Hand clap",
    "ding": "Bright ding",
    "tada": "Ta-da fanfare (ending)",
    "splash": "Water splash",
    "giggle": "Bouncy giggle notes",
}


def _t(n):
    return np.arange(n) / SR


def make(name: str) -> np.ndarray:
    rng = np.random.default_rng(sum(map(ord, name)))
    if name == "boing":
        n = int(0.6 * SR)
        t = _t(n)
        f = 180 + 260 * (1 - np.exp(-t * 6)) + 40 * np.sin(2 * np.pi * 14 * t) * np.exp(-t * 4)
        x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 5)
    elif name == "pop":
        n = int(0.12 * SR)
        t = _t(n)
        f = 900 - 500 * t / t[-1]
        x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 40)
    elif name == "chime":
        x = np.zeros(int(1.6 * SR))
        for i, m in enumerate([84, 88, 91, 96]):
            s = instrument("glock", m, 1.2) * 0.5
            j = int(i * 0.07 * SR)
            x[j:j + len(s)] += s[: len(x) - j]
    elif name == "whoosh":
        n = int(0.7 * SR)
        t = _t(n)
        nz = rng.uniform(-1, 1, n)
        env = np.sin(np.pi * t / t[-1]) ** 2
        lp = synth.lowpass(nz, 12)
        hp = synth.highpass(nz)
        mixk = t / t[-1]
        x = (lp * (1 - mixk) * 2.2 + hp * mixk * 0.5) * env * 0.6
    elif name == "twinkle":
        x = np.zeros(int(1.4 * SR))
        for i, m in enumerate([96, 91, 100, 93, 98]):
            s = additive(synth.midi_to_hz(m), 0.6, [(1, 1, 8), (2.76, 0.3, 12)], 0.001, 0.05) * 0.35
            j = int(i * 0.09 * SR)
            x[j:j + len(s)] += s[: len(x) - j]
    elif name == "clap":
        x = synth.drum("clap") * 1.6
    elif name == "ding":
        x = instrument("chime", 88, 1.2) * 0.7
    elif name == "tada":
        x = np.zeros(int(1.8 * SR))
        a = sum(instrument("brass", m, 0.15) for m in (67, 72, 76)) * 0.3
        b = sum(instrument("brass", m, 1.1) for m in (72, 76, 79, 84)) * 0.3
        x[: len(a)] += a
        j = int(0.2 * SR)
        x[j:j + len(b)] += b[: len(x) - j]
    elif name == "splash":
        n = int(0.8 * SR)
        t = _t(n)
        x = synth.lowpass(rng.uniform(-1, 1, n), 3) * np.exp(-t * 6) * 0.7
    elif name == "giggle":
        x = np.zeros(int(1.0 * SR))
        for i, m in enumerate([79, 83, 81, 84, 86]):
            s = instrument("musicbox", m, 0.2) * 0.4
            j = int(i * 0.1 * SR)
            x[j:j + len(s)] += s[: len(x) - j]
    else:
        x = np.zeros(100)
    peak = np.max(np.abs(x)) + 1e-9
    return x / peak * 0.85


def ensure_library() -> list[dict]:
    """Create the SFX wav files once; return their metadata."""
    out = []
    for name, label in SFX_INFO.items():
        p = SFX_DIR / f"{name}.wav"
        if not p.exists():
            synth.write_wav(p, make(name))
        out.append({"id": name, "label": label, "url": f"/media/assets/sfx/{name}.wav"})
    return out


def load(name: str) -> np.ndarray:
    p = SFX_DIR / f"{name}.wav"
    if not p.exists():
        synth.write_wav(p, make(name))
    x, _sr = synth.read_wav(p)
    return x
