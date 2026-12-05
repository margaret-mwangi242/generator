"""Soundtrack for the Lily prototype (offline, procedural): calm-to-happy music, footsteps on the
actual foot contacts of the walk cycle, birdsong, a soft breeze, a sparkle when the butterfly passes."""
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.audio import sfx, synth, underscore  # noqa: E402

SR = synth.SR
DUR = 20.0
FPS = 24
out = Path(sys.argv[1])
rng = np.random.default_rng(7)


def ss(a, b, t):
    u = min(1.0, max(0.0, (t - a) / (b - a)))
    return u * u * (3 - 2 * u)


# same walk schedule as blender/proto/anim.py
amps = [ss(0.6, 1.1, f / FPS) * (1 - ss(4.6, 5.25, f / FPS)) for f in range(int(DUR * FPS) + 1)]
ph = [0.0]
for a in amps[:-1]:
    ph.append(ph[-1] + 2 * math.pi * a / FPS)
contacts = []
for f in range(1, len(ph)):
    # heel strike when a leg reaches its forward extreme: sin(phase) crosses +-1
    if math.floor((ph[f] - math.pi / 2) / math.pi) != math.floor((ph[f - 1] - math.pi / 2) / math.pi) and amps[f] > 0.15:
        contacts.append((f / FPS, amps[f]))

n = int(DUR * SR)
mix = np.zeros((n, 2))
music = underscore.compose_underscore([{"start": 0, "end": 5.2, "mood": "calm"}, {"start": 5.2, "end": 14.2, "mood": "happy"},
                                       {"start": 14.2, "end": DUR, "mood": "calm"}], DUR, seed=21)
m = music[:n] if music.ndim == 2 else np.stack([music[:n]] * 2, 1)
fade = np.minimum(1, np.minimum(np.arange(n) / (0.8 * SR), (n - np.arange(n)) / (1.5 * SR)))
mix[:len(m)] += 0.55 * m * fade[:len(m), None]


def add(sig, t, gain=1.0, pan=0.0):
    i = int(t * SR)
    sig = sig[: max(0, n - i)]
    l, r = math.cos((pan + 1) * math.pi / 4), math.sin((pan + 1) * math.pi / 4)
    mix[i:i + len(sig), 0] += sig * gain * l
    mix[i:i + len(sig), 1] += sig * gain * r


def footstep(soft):
    k = int(0.09 * SR)
    x = rng.standard_normal(k)
    x = synth.lowpass(x, 18)
    env = np.exp(-np.arange(k) / (0.018 * SR)) * (1 - np.exp(-np.arange(k) / (0.002 * SR)))
    thump = np.sin(2 * math.pi * 95 * np.arange(k) / SR) * np.exp(-np.arange(k) / (0.02 * SR))
    return (0.6 * x / (np.abs(x).max() + 1e-9) + 0.5 * thump) * env * soft


def chirp(f0, f1, d):
    k = int(d * SR)
    t = np.arange(k) / SR
    f = f0 + (f1 - f0) * (t / d) ** 0.7
    ph_ = 2 * math.pi * np.cumsum(f) / SR
    am = np.sin(math.pi * t / d) ** 1.5
    return np.sin(ph_ + 0.6 * np.sin(2 * math.pi * 42 * t)) * am


for t, a in contacts:
    add(footstep(0.35 + 0.35 * a), t, 0.9, pan=-0.3 + 0.08 * t)
tb = 0.8
while tb < DUR - 1:
    pan = rng.uniform(-0.8, 0.8)
    base = rng.uniform(2600, 4200)
    for k in range(int(rng.integers(2, 5))):
        add(chirp(base, base * rng.uniform(1.15, 1.5), rng.uniform(0.05, 0.11)), tb + k * rng.uniform(0.09, 0.14), 0.05, pan)
    tb += rng.uniform(1.6, 3.4)
wind = synth.lowpass(rng.standard_normal(n), 60)
wind *= 0.5 + 0.5 * np.sin(2 * math.pi * np.arange(n) / SR / 5.0) ** 2
add(wind / (np.abs(wind).max() + 1e-9), 0.0, 0.035)
tw = sfx.load("twinkle")
add(tw if tw.ndim == 1 else tw.mean(1), 10.9, 0.18, pan=0.5)
add(tw if tw.ndim == 1 else tw.mean(1), 12.7, 0.14, pan=-0.2)
mix /= max(1.0, np.abs(mix).max() / 0.89)
synth.write_wav(out, mix)
print("contacts", len(contacts), "->", out)
