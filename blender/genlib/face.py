"""Lip-sync: map speech-engine visemes (or syllables) to cartoon mouth shapes.

Pure Python (no bpy) so it can be unit-tested outside Blender.
"""
from __future__ import annotations

import math

# Disney/SAPI viseme ids -> mouth shape (width, open)
VISEME_SHAPES = {
    0: (1.0, 0.12),                       # silence
    1: (1.05, 0.75), 2: (1.0, 0.95),      # ae/uh, aa
    3: (0.7, 0.8), 4: (1.15, 0.55), 5: (0.85, 0.5), 6: (1.25, 0.4),
    7: (0.55, 0.5), 8: (0.6, 0.75), 9: (1.0, 0.9), 10: (0.75, 0.75), 11: (1.05, 0.85),
    12: (1.0, 0.55), 13: (0.8, 0.45), 14: (1.0, 0.5), 15: (1.2, 0.3), 16: (0.85, 0.4),
    17: (1.1, 0.35), 18: (1.1, 0.2), 19: (1.1, 0.35), 20: (1.0, 0.45), 21: (1.0, 0.05),
}



def mouth_shape(t, speech, rest):
    """Returns (width, open, speaking). Viseme-driven if timing exists, else per-syllable."""
    for seg in speech:
        if seg["start"] - 0.02 <= t <= seg["end"] + 0.05:
            vis = seg.get("visemes")
            if vis:
                cur = None
                for v in vis:
                    if v["t"] <= t < v["t"] + max(0.04, v["d"]):
                        cur = v
                        break
                if cur is None:
                    return (rest[0], max(0.1, rest[1] * 0.6), True)
                w, o = VISEME_SHAPES.get(int(cur["v"]), (1.0, 0.4))
                # ease out of each shape at its end so the mouth does not snap
                k = (t - cur["t"]) / max(0.04, cur["d"])
                o = o * (0.75 + 0.25 * math.sin(math.pi * min(1.0, k)))
                return (w, max(0.08, o), True)
            rate = max(1.5, seg["syllables"] / max(0.3, seg["end"] - seg["start"]))
            o = 0.2 + 0.75 * abs(math.sin(math.pi * rate * (t - seg["start"])))
            return (1.0, o, True)
    return (rest[0], rest[1], False)




def mouth_shape_frame(t, dt, speech, rest):
    """Mouth shape for a whole frame interval [t - dt/2, t + dt/2].

    At low frame rates a frame spans several visemes; sampling the interval keeps short
    shapes (e.g. a quick "oh") visible instead of skipping them."""
    samples = [mouth_shape(t + dt * k, speech, rest) for k in (-0.4, -0.2, 0.0, 0.2, 0.4)]
    speaking = any(s[2] for s in samples)
    w = sum(s[0] for s in samples) / len(samples)
    opens = [s[1] for s in samples]
    o = 0.6 * max(opens) + 0.4 * (sum(opens) / len(opens))
    return (w, o, speaking)
