"""Mixes music, narration and sound effects into the final soundtrack."""
from __future__ import annotations

import numpy as np

from . import sfx, synth
from .synth import SR


def plan_sfx(storyboard: dict, timeline: dict) -> list[dict]:
    """Choose a few tasteful sound effects synced to scene events and the beat."""
    events = []
    beat = 60.0 / timeline["bpm"]
    for i, s in enumerate(storyboard.get("scenes", [])):
        start = s.get("start", 0.0)
        if i > 0 and s.get("transition") != "cut":
            events.append({"t": max(0.0, start - 0.25), "name": "whoosh", "gain": 0.35})
        if s.get("kind") == "intro":
            events.append({"t": 0.35, "name": "chime", "gain": 0.6})
        if s.get("kind") == "outro":
            events.append({"t": start + 0.3, "name": "tada", "gain": 0.45})
        actions = {c.get("action") for c in s.get("characters", [])}
        if "jump" in actions:
            # takeoff happens 0.3 beats after every second beat (see Blender animation)
            first_beat = np.ceil((start / beat - 0.3) / 2) * 2 + 0.3
            t = first_beat * beat
            events.append({"t": t, "name": "boing", "gain": 0.4})
        if any(p.get("type") in ("stars",) for p in s.get("props", [])):
            events.append({"t": start + 0.6, "name": "twinkle", "gain": 0.35})
        if any(p.get("type") == "bubbles" for p in s.get("props", [])):
            events.append({"t": start + 1.0, "name": "pop", "gain": 0.4})
        for ov in s.get("overlays", []):
            events.append({"t": start + ov.get("start", 0.0) + 0.05, "name": "ding", "gain": 0.35})
    return events


def mix(music: np.ndarray, narration: list[dict], timeline: dict, sfx_events: list[dict],
        music_vol: float = 0.8, voice_vol: float = 1.0, sfx_vol: float = 0.6, duck: float = 0.62) -> np.ndarray:
    """narration: [{'path','line_index'}]; returns stereo float array."""
    total_n = int(timeline["total"] * SR) + int(0.05 * SR)
    out = np.zeros((total_n, 2))
    m = music[:total_n]
    out[: len(m)] += m * music_vol
    voice = np.zeros(total_n)
    duck_level = duck
    duck = np.ones(total_n)
    lines = timeline["lines"]
    for item in narration:
        li = item["line_index"]
        if li >= len(lines):
            continue
        x, _sr = synth.read_wav(item["path"])
        start = int((lines[li]["start"] + item.get("offset", lines[li].get("voice_offset", 0.05))) * SR)
        end = min(total_n, start + len(x))
        if start >= total_n:
            continue
        voice[start:end] += x[: end - start]
        a = max(0, start - int(0.1 * SR))
        duck[a:end] = duck_level
    if narration:
        k = int(0.12 * SR)
        duck = np.convolve(duck, np.ones(k) / k, mode="same")
        out *= duck[:, None]
        out[:, 0] += voice * voice_vol * 0.95
        out[:, 1] += voice * voice_vol * 0.95
    for ev in sfx_events:
        x = sfx.load(ev["name"]) * ev.get("gain", 0.5) * sfx_vol
        i = int(ev["t"] * SR)
        if i >= total_n:
            continue
        e = min(total_n, i + len(x))
        out[i:e, 0] += x[: e - i] * 0.9
        out[i:e, 1] += x[: e - i]
    return synth.soft_limit(out, 0.95)
