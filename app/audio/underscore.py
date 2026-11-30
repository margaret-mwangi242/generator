"""Background music for stories: soft mood cues, no melody line (it supports the
story instead of turning it into a song). Original, generated note-by-note."""
from __future__ import annotations

import random

import numpy as np

from . import synth
from .music import KEYS, _chord, _degree_to_midi
from .synth import SR, Track, drum, instrument

MOODS = {
    #            bpm, progression (scale degrees), arpeggio instrument, pad, percussion
    "happy": (100, [0, 3, 4, 0], "glock", True, "shaker"),
    "adventure": (112, [0, 5, 3, 4], "ukulele", True, "pulse"),
    "tense": (84, [5, 3, 5, 4], "piano", True, None),
    "calm": (76, [0, 3, 0, 4], "musicbox", True, None),
    "celebrate": (118, [3, 4, 0, 5], "glock", True, "claps"),
    "sleepy": (68, [0, 5, 3, 4], "musicbox", True, None),
}


def compose_underscore(segments: list[dict], total: float, seed: int = 1, key: str | None = None) -> np.ndarray:
    """segments: [{'start','end','mood'}] covering the story. Returns stereo float array."""
    rng = random.Random(seed)
    root = KEYS.get(key or rng.choice(["C", "F", "G"]), 60)
    # merge neighbouring scenes with the same mood so cues don't restart every scene
    merged: list[dict] = []
    for s in segments:
        if merged and merged[-1]["mood"] == s["mood"]:
            merged[-1]["end"] = s["end"]
        else:
            merged.append(dict(s))
    pad = Track(total, 0.0, 0.13)
    arp = Track(total, -0.2, 0.22)
    bass = Track(total, 0.1, 0.16)
    perc = Track(total, 0.15, 0.25)
    for seg in merged:
        bpm, prog, inst, use_pad, pc = MOODS.get(seg["mood"], MOODS["happy"])
        beat = 60.0 / bpm
        bar = 4 * beat
        t = seg["start"]
        b = 0
        while t < seg["end"] - 0.2:
            deg = prog[b % len(prog)]
            ch = _chord(root - 12, deg)
            fade = min(1.0, (seg["end"] - t) / 1.5, (t - seg["start"] + 0.2) / 1.0)
            fade = max(0.15, fade)
            if use_pad:
                for m in ch:
                    pad.add(t, instrument("pad", m, bar * 0.98), 0.5 * fade)
            pattern = [ch[0], ch[1], ch[2], ch[1]] if seg["mood"] in ("tense", "calm", "sleepy") else \
                [ch[0], ch[2], ch[1] + 12, ch[2]]
            steps = 4 if seg["mood"] in ("tense", "calm", "sleepy") else 8
            for k in range(steps):
                m = pattern[k % 4] + (12 if inst in ("glock", "musicbox") else 0)
                arp.add(t + k * bar / steps, instrument(inst, m, bar / steps * 1.6), 0.45 * fade)
            bass.add(t, instrument("bass", _degree_to_midi(root - 24, deg), bar * 0.9), 0.8 * fade)
            if pc == "shaker":
                for k in range(8):
                    perc.add(t + k * beat / 2, drum("shaker"), 0.35 * fade)
            elif pc == "pulse":
                for k in range(4):
                    perc.add(t + k * beat, drum("kick"), 0.35 * fade)
                    perc.add(t + k * beat + beat / 2, drum("shaker"), 0.3 * fade)
            elif pc == "claps":
                for k in range(4):
                    perc.add(t + k * beat, drum("kick" if k % 2 == 0 else "clap"), 0.4 * fade)
            t += bar
            b += 1
    mix = pad.stereo() + arp.stereo() + bass.stereo() + perc.stereo()
    mix = synth.reverb(mix, 1.6, 0.25, seed)
    n = int(total * SR)
    mix = mix[:n]
    if len(mix) < n:
        mix = np.pad(mix, ((0, n - len(mix)), (0, 0)))
    rms = float(np.sqrt(np.mean(mix ** 2))) + 1e-9
    mix *= 0.09 / rms                         # quieter than song music: this sits under speech
    fade_n = int(min(3.0, total * 0.1) * SR)
    mix[-fade_n:] *= np.linspace(1, 0, fade_n)[:, None]
    peak = float(np.max(np.abs(mix)))
    if peak > 0.9:
        mix *= 0.9 / peak
    return mix
