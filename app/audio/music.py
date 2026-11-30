"""Original song composer.

Builds an instrumental arrangement on the lyric timeline: chord progression per
section, a sing-along lead melody that follows the syllables of every lyric line
(choruses get the same melody each time, like a real song), bass, accompaniment
pattern and drums for the selected style.
"""
from __future__ import annotations

import random

import numpy as np

from . import synth
from .synth import SR, Track, drum, instrument

MAJOR = [0, 2, 4, 5, 7, 9, 11]
KEYS = {"C": 60, "D": 62, "F": 65, "G": 55 + 12, "A": 57 + 12}

# progressions as scale degrees (0 = I)
PROG = {
    "verse": [0, 4, 5, 3, 0, 3, 4, 0],
    "chorus": [3, 4, 0, 5, 3, 4, 0, 0],
    "bridge": [5, 3, 0, 4, 5, 3, 4, 4],
    "intro": [0, 4],
    "outro": [3, 4, 0, 0],
}

STYLE = {
    "playful": {"lead": "glock", "chords": "ukulele", "bass": True, "drums": "playful", "pad": False},
    "bouncy_pop": {"lead": "synth", "chords": "synth_stab", "bass": True, "drums": "pop", "pad": True},
    "lullaby": {"lead": "musicbox", "chords": "arp_piano", "bass": False, "drums": None, "pad": True},
    "march": {"lead": "flute", "chords": "brass", "bass": True, "drums": "march", "pad": False},
    "tropical": {"lead": "steel", "chords": "steel_stab", "bass": True, "drums": "tropical", "pad": False},
    "space": {"lead": "synth", "chords": "arp_synth", "bass": True, "drums": "soft", "pad": True},
    "music_box": {"lead": "musicbox", "chords": "arp_glock", "bass": False, "drums": "shaker", "pad": True},
}


def auto_style(category: str, environment: str) -> str:
    if category == "bedtime":
        return "lullaby"
    if environment == "space":
        return "space"
    if environment in ("beach", "underwater"):
        return "tropical"
    if category == "dance":
        return "bouncy_pop"
    if category in ("counting", "alphabet", "shapes", "colors"):
        return "music_box" if category == "alphabet" else "playful"
    if environment in ("farm",) or category == "good_habits":
        return "march"
    return "playful"


def _degree_to_midi(root: int, degree: int) -> int:
    octave, d = divmod(degree, 7)
    return root + MAJOR[d] + 12 * octave


def _chord(root: int, degree: int) -> list[int]:
    return [_degree_to_midi(root, degree + k) for k in (0, 2, 4)]


def _melody_for_line(n_syll: int, beats_avail: int, line_key: str, root: int, chords: list[int], seed: int,
                     end_degree: int, beats_per_bar: int) -> list[tuple[float, float, int]]:
    """Return [(start_beat, length_beats, midi)] for one lyric line.

    The melody depends only on (section type, line position, syllable count) so a
    repeated chorus line always gets the same tune."""
    rng = random.Random(f"{seed}-{line_key}-{n_syll}")
    n = max(2, min(n_syll, 12))
    slots = max(n, (beats_avail - 1) * 2)            # eighth-note slots, leave a beat to breathe
    positions = sorted({round(i * slots / n) for i in range(n)})
    while len(positions) < n:
        positions.append(positions[-1] + 1)
    contour = rng.choice(["arch", "down", "up", "wave"])
    degs = []
    cur = rng.choice([2, 4, 7])
    for i in range(n):
        k = i / max(1, n - 1)
        if contour == "arch":
            target = 2 + round(4 * np.sin(np.pi * k))
        elif contour == "down":
            target = 7 - round(5 * k)
        elif contour == "up":
            target = 1 + round(5 * k)
        else:
            target = 3 + round(2 * np.sin(2 * np.pi * k))
        step = int(np.clip(target - cur, -2, 2))
        cur += step if rng.random() < 0.8 else rng.choice([-1, 1])
        degs.append(cur)
    # land on a chord tone on strong beats, finish on the cadence degree
    out = []
    for i, (pos, d) in enumerate(zip(positions, degs)):
        start_beat = pos / 2
        bar = int(start_beat // beats_per_bar)
        chord_deg = chords[min(bar, len(chords) - 1)]
        if pos % 4 == 0:
            tones = [chord_deg + k for k in (0, 2, 4, 7)]
            d = min(tones, key=lambda tt: abs(tt - d))
        if i == n - 1:
            d = end_degree if abs(end_degree - d) <= 4 else end_degree + 7 * round((d - end_degree) / 7)
        nxt = positions[i + 1] / 2 if i + 1 < n else beats_avail - 0.5
        length = max(0.4, min(nxt - start_beat, 1.5 if i < n - 1 else 2.5))
        out.append((start_beat, length * 0.95, _degree_to_midi(root, d)))
    return out


def compose(timeline: dict, style: str = "playful", key: str | None = None, seed: int = 1, melody: bool = True,
            narration: bool = True) -> tuple[np.ndarray, list[dict]]:
    """Render the full instrumental. Returns (stereo float array, beat_events)."""
    rng = random.Random(seed)
    st = STYLE.get(style, STYLE["playful"])
    key = key or rng.choice(list(KEYS))
    root = KEYS.get(key, 60)
    bpm = timeline["bpm"]
    beat = 60.0 / bpm
    bpb = timeline["beats_per_bar"]
    bar = beat * bpb
    total = timeline["total"]

    lead = Track(total, pan=0.15, gain=0.30 if narration else 0.5)
    chords_t = Track(total, pan=-0.25, gain=0.85 if st["chords"] == "ukulele" else 0.32)
    bass_t = Track(total, pan=0.0, gain=0.24)
    pad_t = Track(total, pan=0.0, gain=0.16)
    drums_t = Track(total, pan=0.05, gain=0.5)

    # --- build bar plan: [(start_time, chord_degree, section)]
    bars = []
    intro_bars = timeline["intro_bars"]
    for b in range(intro_bars):
        bars.append((b * bar, PROG["intro"][b % 2], "intro"))
    section_line_counter: dict = {}
    for ln in timeline["lines"]:
        prog = PROG.get(ln["section"], PROG["verse"])
        li = ln["line_in_section"]
        for k in range(ln["bars"]):
            idx = (li * 2 + k) % len(prog)
            bars.append((ln["start"] + k * bar, prog[idx], ln["section"]))
    outro_start = timeline["outro_start"]
    for b in range(timeline["outro_bars"]):
        bars.append((outro_start + b * bar, PROG["outro"][2 + b % 2] if timeline["outro_bars"] <= 2 else PROG["outro"][b % 4], "outro"))

    # --- accompaniment
    for (t0, deg, sec) in bars:
        ch = _chord(root - 12, deg)
        if st["pad"]:
            for m in ch:
                pad_t.add(t0, instrument("pad", m, bar * 0.98), 0.5)
        if st["bass"]:
            bm = _degree_to_midi(root - 24, deg)
            if st["drums"] == "pop":
                for k in range(bpb * 2):
                    bass_t.add(t0 + k * beat / 2, instrument("bass", bm + (12 if k % 4 == 3 else 0), beat * 0.45), 0.8)
            elif st["drums"] == "tropical":
                for off, mm in ((0, bm), (1.5, bm), (2, bm + 7), (3.5, bm + 12)):
                    if off < bpb:
                        bass_t.add(t0 + off * beat, instrument("bass", mm, beat * 0.45), 0.9)
            else:
                bass_t.add(t0, instrument("bass", bm, beat * 1.8), 1.0)
                if bpb >= 4:
                    bass_t.add(t0 + 2 * beat, instrument("bass", bm + 7, beat * 1.8), 0.85)
        kind = st["chords"]
        if kind == "ukulele":
            strum = [(0, 1.0), (1, 0.7), (1.5, 0.55), (2.5, 0.55), (3, 0.75), (3.5, 0.5)]
            for off, v in strum:
                if off >= bpb:
                    continue
                for j, m in enumerate(ch + [ch[0] + 12]):
                    chords_t.add(t0 + off * beat + j * 0.012, instrument("ukulele", m + 12, beat * 0.9), v * 0.45)
        elif kind == "synth_stab":
            for off in (0.5, 1.5, 2.5, 3.5):
                if off < bpb:
                    for m in ch:
                        chords_t.add(t0 + off * beat, instrument("synth", m + 12, beat * 0.35), 0.35)
        elif kind == "brass":
            for off in range(bpb):
                for m in ch:
                    chords_t.add(t0 + off * beat, instrument("brass", m + 12, beat * 0.55), 0.3 if off % 2 else 0.42)
        elif kind == "steel_stab":
            for off in (0.5, 1.5, 2, 3.5):
                if off < bpb:
                    for m in ch:
                        chords_t.add(t0 + off * beat, instrument("steel", m + 12, beat * 0.6), 0.32)
        elif kind in ("arp_piano", "arp_synth", "arp_glock"):
            inst = {"arp_piano": "piano", "arp_synth": "synth", "arp_glock": "glock"}[kind]
            pattern = [ch[0], ch[1], ch[2], ch[0] + 12, ch[2], ch[1], ch[0] + 12, ch[2]]
            for k in range(bpb * 2):
                chords_t.add(t0 + k * beat / 2, instrument(inst, pattern[k % 8] + (12 if inst != "piano" else 0), beat * 0.9), 0.4)

    # --- drums
    dstyle = st["drums"]
    n_beats = int(total / beat)
    end_drums = outro_start + bar * max(1, timeline["outro_bars"] - 1)
    for i in range(n_beats):
        t = i * beat
        if t >= end_drums:
            break
        pos = i % bpb
        in_intro = t < timeline["intro_end"] - bar  # first intro bar is lighter
        if dstyle == "playful":
            if pos in (0, 2):
                drums_t.add(t, drum("kick"), 0.8)
            if pos in (1, 3) and not in_intro:
                drums_t.add(t, drum("clap"), 0.45)
            for h in (0, 0.5):
                drums_t.add(t + h * beat, drum("shaker"), 0.6 if h else 0.4)
        elif dstyle == "pop":
            drums_t.add(t, drum("kick"), 0.95)
            if pos in (1, 3):
                drums_t.add(t, drum("clap"), 0.6)
                drums_t.add(t, drum("snare"), 0.25)
            drums_t.add(t + beat / 2, drum("openhat" if pos == 3 else "hat"), 0.6)
        elif dstyle == "march":
            if pos in (0, 2):
                drums_t.add(t, drum("kick"), 0.75)
            drums_t.add(t, drum("snare"), 0.5 if pos % 2 else 0.3)
            if pos == 3:
                for r in (0.25, 0.5, 0.75):
                    drums_t.add(t + r * beat, drum("snare"), 0.2)
        elif dstyle == "tropical":
            if pos in (0, 2):
                drums_t.add(t, drum("kick"), 0.6)
            drums_t.add(t + beat * 0.5, drum("conga"), 0.5)
            if pos == 3:
                drums_t.add(t + beat * 0.75, drum("conga"), 0.35)
            for q in range(4):
                drums_t.add(t + q * beat / 4, drum("shaker"), 0.45 if q % 2 else 0.3)
            if pos == 1:
                drums_t.add(t, drum("woodblock"), 0.3)
        elif dstyle == "soft":
            if pos == 0:
                drums_t.add(t, drum("kick"), 0.55)
            drums_t.add(t + beat / 2, drum("hat"), 0.35)
        elif dstyle == "shaker":
            drums_t.add(t + beat / 2, drum("shaker"), 0.35)
            if pos == 0 and i % (bpb * 2) == 0:
                drums_t.add(t, drum("triangle"), 0.35)
    # section accents
    seen = set()
    for ln in timeline["lines"]:
        if ln["line_in_section"] == 0 and ln["section"] == "chorus" and dstyle and ln["section_index"] not in seen:
            seen.add(ln["section_index"])
            drums_t.add(ln["start"], drum("crash" if dstyle in ("pop", "march", "playful") else "triangle"), 0.5)

    # --- lead melody (sing-along guide)
    events = []
    if melody:
        for ln in timeline["lines"]:
            sec = ln["section"]
            li = ln["line_in_section"]
            prog = PROG.get(sec, PROG["verse"])
            chords = [prog[(li * 2 + k) % len(prog)] for k in range(ln["bars"])]
            end_deg = {0: 4, 1: 0, 2: 4, 3: 0}.get(li % 4, 0)
            if sec == "chorus" and li % 4 == 3:
                end_deg = 7
            notes = _melody_for_line(ln["syllables"], ln["bars"] * bpb, f"{sec}-{li}", root, chords, seed, end_deg, bpb)
            for sb, lb, m in notes:
                lead.add(ln["start"] + sb * beat, instrument(st["lead"], m, lb * beat), 0.9)
                events.append({"t": ln["start"] + sb * beat, "midi": m, "dur": lb * beat, "line": ln["index"]})
        # intro hook: play the first chorus line melody on the lead instrument
        chorus_lines = [l for l in timeline["lines"] if l["section"] == "chorus"]
        if chorus_lines:
            first = chorus_lines[0]
            notes = _melody_for_line(first["syllables"], first["bars"] * bpb, "chorus-0", root,
                                     [PROG["chorus"][k] for k in range(first["bars"])], seed, 4, bpb)
            scale_t = timeline["intro_end"] / (first["bars"] * bar)
            for sb, lb, m in notes:
                lead.add(sb * beat * scale_t, instrument(st["lead"], m, lb * beat * scale_t), 1.0 if not narration else 1.4)
    # final note
    lead.add(outro_start, instrument(st["lead"], _degree_to_midi(root, 7), bar * 1.5), 1.0)
    chords_t.add(outro_start + bar * max(0, timeline["outro_bars"] - 1),
                 sum_chord([instrument("piano", m, bar) for m in _chord(root, 0)]), 0.7)

    mix = lead.stereo() + chords_t.stereo() + bass_t.stereo() + pad_t.stereo() + drums_t.stereo()
    mix = synth.reverb(mix, 1.3, 0.16 if style != "lullaby" else 0.28, seed)
    n_total = int((total + 0.05) * SR)
    mix = mix[:n_total]
    fade = int(min(2.0, total * 0.1) * SR)
    mix[-fade:] *= np.linspace(1, 0, fade)[:, None]
    # loudness normalisation: fixed RMS so narration always sits clearly above the music
    rms = float(np.sqrt(np.mean(mix ** 2))) + 1e-9
    mix *= 0.15 / rms
    peak = float(np.max(np.abs(mix)))
    if peak > 0.95:
        mix *= 0.95 / peak
    return mix, events


def sum_chord(parts: list[np.ndarray]) -> np.ndarray:
    n = max(len(p) for p in parts)
    out = np.zeros(n)
    for p in parts:
        out[: len(p)] += p
    return out / len(parts) * 1.5
