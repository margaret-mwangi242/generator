"""Musical timeline: places every lyric line on a bar grid.

The audio is the master clock. Each line gets a slot of whole bars long enough
for its narration; the storyboard and the 3D animation are then derived from
these slot times so picture, music and voice stay in sync.
"""
from __future__ import annotations

import math

from .lyrics import all_lines, count_syllables, words

MUSIC_STYLES = {
    "playful": {"label": "Playful ukulele", "bpm": 112, "range": (100, 124), "beats": 4},
    "bouncy_pop": {"label": "Bouncy pop", "bpm": 118, "range": (108, 128), "beats": 4},
    "lullaby": {"label": "Gentle lullaby", "bpm": 78, "range": (68, 92), "beats": 4},
    "march": {"label": "Marching band", "bpm": 108, "range": (96, 120), "beats": 4},
    "tropical": {"label": "Tropical steel drums", "bpm": 104, "range": (92, 116), "beats": 4},
    "space": {"label": "Dreamy space synth", "bpm": 96, "range": (84, 110), "beats": 4},
    "music_box": {"label": "Music box", "bpm": 92, "range": (80, 104), "beats": 4},
}

INTRO_BARS = 2
OUTRO_BARS = 2
LINE_BARS = 2


def estimate_speech_seconds(text: str, rate: int = 0) -> float:
    n_words = len(words(text))
    syl = count_syllables(text)
    base = 0.25 + syl * 0.205 + n_words * 0.02
    return base * (1.0 - 0.07 * rate)


VOICE_OFFSET = 0.05   # narration starts this long after the line's downbeat (see mixer.mix)


def compute_timeline(lyrics: dict, style: str = "playful", speech: list[float] | None = None,
                     age_group: str = "3-5", speech_detail: list[dict] | None = None) -> dict:
    """speech: measured narration length of every line (seconds) or None for estimates.
    speech_detail: per line {'words','visemes'} timing from the speech engine (optional)."""
    st = MUSIC_STYLES.get(style, MUSIC_STYLES["playful"])
    lines = all_lines(lyrics)
    durs = speech if speech and len(speech) == len(lines) else [estimate_speech_seconds(l["text"]) for l in lines]
    beats = st["beats"]
    lo, hi = st["range"]
    bpm = st["bpm"]
    if age_group == "1-3":
        bpm = max(lo, bpm - 8)
    # Slow the tempo (within the style's range) until the longest line fits into LINE_BARS.
    longest = max(durs) if durs else 2.0
    needed_bar = (longest + 0.35) / LINE_BARS
    max_bpm_fit = 60.0 * beats / needed_bar
    if max_bpm_fit < bpm:
        bpm = max(lo, math.floor(max_bpm_fit))
    bpm = min(hi, max(lo, bpm))
    bar = 60.0 * beats / bpm
    t = INTRO_BARS * bar
    out_lines = []
    for i, (l, d) in enumerate(zip(lines, durs)):
        bars = max(LINE_BARS, math.ceil((d + 0.3) / bar))
        if bars % 2:
            bars += 1  # keep phrases in even numbers of bars - sounds more musical
        out_lines.append({
            "index": i, "text": l["text"], "section": l["section"], "section_index": l["section_index"],
            "line_in_section": l["line_in_section"], "start": round(t, 4), "bars": bars,
            "end": round(t + bars * bar, 4), "speech": round(d, 3), "syllables": count_syllables(l["text"]),
        })
        if speech_detail and i < len(speech_detail) and speech_detail[i]:
            det = speech_detail[i]
            out_lines[-1]["words"] = det.get("words") or []
            out_lines[-1]["visemes"] = det.get("visemes") or []
        t += bars * bar
    total = t + OUTRO_BARS * bar
    return {"bpm": bpm, "beats_per_bar": beats, "bar_seconds": round(bar, 5), "intro_bars": INTRO_BARS,
            "outro_bars": OUTRO_BARS, "intro_end": round(INTRO_BARS * bar, 4), "outro_start": round(t, 4),
            "total": round(total, 4), "lines": out_lines, "style": style, "estimated": speech is None}
