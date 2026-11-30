"""Pitch-controlled singing-style vocals (option A fallback).

THIS IS NOT GENUINE SINGING SYNTHESIS. It takes the spoken narration of each lyric
line (Windows speech, with its real word timings), splits it into syllables, and
re-pitches / re-times every syllable onto its melody note with TD-PSOLA so the voice
follows the tune. It sounds like "auto-tuned speech": on pitch and in rhythm, but
with the timbre and articulation of a speaking voice.

Everything is numpy - no downloads, no models.
"""
from __future__ import annotations

import math
import re

import numpy as np

from app.content.lyrics import count_syllables_word
from . import synth

SR = synth.SR
LABEL = "Singing-style (pitch-controlled speech) - not genuine singing"


# ----------------------------------------------------------------------------- analysis
def f0_track(x: np.ndarray, sr: int = SR, hop: float = 0.005, fmin: float = 70.0, fmax: float = 450.0):
    """Normalised-autocorrelation pitch tracker. Returns (times, f0) with 0 for unvoiced frames."""
    win = int(0.04 * sr)
    step = int(hop * sr)
    lag_min, lag_max = int(sr / fmax), int(sr / fmin)
    times, f0s = [], []
    for start in range(0, max(1, len(x) - win), step):
        fr = x[start:start + win]
        fr = fr - fr.mean()
        energy = float(np.dot(fr, fr))
        f = 0.0
        if energy > 1e-4 * win * 0.01:
            n = 1 << (2 * win - 1).bit_length()
            spec = np.fft.rfft(fr, n)
            ac = np.fft.irfft(spec * np.conj(spec), n)[:lag_max + 1]
            ac /= ac[0] + 1e-12
            seg = ac[lag_min:lag_max + 1]
            if len(seg):
                k = int(np.argmax(seg))
                if seg[k] > 0.45:
                    lag = lag_min + k
                    # parabolic interpolation for sub-sample accuracy
                    if 0 < k < len(seg) - 1:
                        a, b, c = seg[k - 1], seg[k], seg[k + 1]
                        den = a - 2 * b + c
                        if abs(den) > 1e-12:
                            lag += 0.5 * (a - c) / den
                    f = sr / lag
        times.append((start + win / 2) / sr)
        f0s.append(f)
    return np.array(times), np.array(f0s)


def _epochs(x: np.ndarray, times: np.ndarray, f0: np.ndarray, sr: int = SR) -> np.ndarray:
    """Analysis pitch marks: one per period in voiced parts, every 5 ms in unvoiced parts."""
    marks = []
    t = 0.0
    dur = len(x) / sr
    while t < dur:
        f = np.interp(t, times, f0) if len(times) else 0.0
        period = 1.0 / f if f > 60 else 0.005
        i = int(t * sr)
        if f > 60:
            # snap to the local peak so marks sit on glottal pulses
            w = int(period * sr * 0.35)
            a, b = max(0, i - w), min(len(x), i + w + 1)
            if b > a:
                i = a + int(np.argmax(np.abs(x[a:b])))
        marks.append(i)
        t = max(t + period * 0.5, i / sr + period)
    return np.array(sorted(set(marks)), dtype=int)


def psola(x: np.ndarray, out_len: int, target_f0, sr: int = SR) -> np.ndarray:
    """TD-PSOLA: resynthesise x with duration out_len (samples) following target_f0(t_out) Hz.

    Formants stay roughly in place (no chipmunk effect for moderate shifts)."""
    if len(x) < 64 or out_len < 64:
        return np.zeros(max(0, out_len))
    times, f0 = f0_track(x, sr)
    voiced = f0[f0 > 0]
    src_f0 = float(np.median(voiced)) if len(voiced) else 150.0
    f0 = np.where(f0 > 0, f0, 0.0)
    marks = _epochs(x, times, f0, sr)
    if len(marks) < 2:
        return synth.resample(x, sr, sr, len(x) / out_len)[:out_len]
    out = np.zeros(out_len + sr // 10)
    norm = np.zeros_like(out)
    ts = 0
    stretch = len(x) / out_len
    while ts < out_len:
        ta = ts * stretch
        j = int(np.searchsorted(marks, ta))
        j = min(max(j, 0), len(marks) - 1)
        if j > 0 and abs(marks[j - 1] - ta) < abs(marks[j] - ta):
            j -= 1
        m = marks[j]
        f_here = np.interp(m / sr, times, f0) if len(times) else 0.0
        src_period = int(sr / (f_here if f_here > 60 else src_f0))
        tgt = target_f0(ts / sr)
        voiced_here = f_here > 60
        out_period = int(sr / tgt) if voiced_here else int(0.005 * sr)
        half = max(16, min(src_period, int(0.02 * sr)))
        a, b = max(0, m - half), min(len(x), m + half)
        seg = x[a:b] * np.hanning(b - a)
        o = ts - (m - a)
        oa, ob = max(0, o), min(len(out), o + len(seg))
        if ob > oa:
            out[oa:ob] += seg[oa - o:ob - o]
            norm[oa:ob] += np.hanning(b - a)[oa - o:ob - o]
        ts += max(8, out_period)
    norm = np.maximum(norm, 0.5)
    y = out / norm
    return y[:out_len]


# ----------------------------------------------------------------------------- syllables -> notes
def _syllables(words: list[dict], line_text: str, total_dur: float) -> list[dict]:
    """Split the spoken line into syllables with [start, end] in the source audio."""
    if not words:
        toks = re.findall(r"[A-Za-z']+", line_text)
        step = total_dur / max(1, len(toks))
        words = [{"t": i * step, "text": w} for i, w in enumerate(toks)]
    out = []
    for i, w in enumerate(words):
        start = w["t"]
        end = words[i + 1]["t"] if i + 1 < len(words) else total_dur
        n = max(1, count_syllables_word(w["text"]))
        for k in range(n):
            out.append({"start": start + (end - start) * k / n, "end": start + (end - start) * (k + 1) / n,
                        "word": i, "first": k == 0, "text": w["text"]})
    return out


def _map_notes(syls: list[dict], notes: list[dict]) -> list[list[dict]]:
    """Assign melody notes to syllables in order. Extra notes extend the last syllable
    (melisma); extra syllables share the final notes."""
    if not notes:
        return [[] for _ in syls]
    groups: list[list[dict]] = [[] for _ in syls]
    if len(notes) >= len(syls):
        for i in range(len(syls)):
            groups[i].append(notes[i])
        for n in notes[len(syls):]:
            groups[-1].append(n)
    else:
        for i in range(len(syls)):
            groups[i].append(notes[min(len(notes) - 1, int(i * len(notes) / len(syls)))])
    return groups


def vocal_transpose(notes: list[dict], voice_f0: float, user_shift: int = 0) -> int:
    """Octave shift that puts the melody's median close to the voice's natural pitch (+4 st)."""
    if not notes:
        return 0
    med = float(np.median([n["midi"] for n in notes]))
    voice_midi = 69 + 12 * math.log2(max(60.0, voice_f0) / 440.0)
    octs = round((voice_midi + 4 - med) / 12)
    return 12 * octs + int(user_shift)


def sing_line(speech: np.ndarray, words: list[dict], visemes: list[dict], text: str, notes: list[dict],
              line_start: float, line_len: float, transpose: int = 0, vibrato: float = 0.35) -> dict:
    """Return {'audio', 'words', 'visemes'} with times relative to line_start (line-local)."""
    dur_src = len(speech) / SR
    syls = _syllables(words, text, dur_src)
    groups = _map_notes(syls, sorted(notes, key=lambda n: n["t"]))
    out = np.zeros(int((line_len + 0.5) * SR))
    new_words, new_vis = [], []
    for i, (sy, grp) in enumerate(zip(syls, groups)):
        if not grp:
            continue
        t0 = grp[0]["t"] - line_start
        nxt_start = (groups[i + 1][0]["t"] - line_start) if i + 1 < len(groups) and groups[i + 1] else line_len
        t1 = min(max(n["t"] + n["dur"] for n in grp) - line_start, nxt_start)
        t1 = max(t1, t0 + 0.08)
        a, b = int(sy["start"] * SR), max(int(sy["start"] * SR) + 64, int(sy["end"] * SR))
        seg = speech[a:b]
        out_len = int((t1 - t0) * SR)
        pts = [(n["t"] - line_start - t0, 440.0 * 2 ** ((n["midi"] + transpose - 69) / 12)) for n in grp]

        def target(tt, pts=pts, total=t1 - t0):
            f = pts[0][1]
            for st, fr in pts:
                if tt >= st:
                    f = fr
            if tt > 0.25 and total > 0.4:                 # gentle vibrato on held notes
                f *= 2 ** (vibrato / 12 * math.sin(2 * math.pi * 5.2 * tt) * min(1.0, (tt - 0.25) / 0.2))
            return f

        y = psola(seg, out_len, target)
        fade = min(len(y) // 4, int(0.012 * SR))
        if fade > 2:
            y[:fade] *= np.linspace(0, 1, fade)
            y[-fade:] *= np.linspace(1, 0, fade)
        s0 = int(t0 * SR)
        e0 = min(len(out), s0 + len(y))
        if e0 > s0:
            out[s0:e0] += y[: e0 - s0]
        if sy["first"]:
            new_words.append({"t": round(t0, 4), "text": sy["text"]})
        # re-time the mouth shapes of this syllable onto the sung note
        scale = (t1 - t0) / max(1e-3, sy["end"] - sy["start"])
        for v in visemes:
            if sy["start"] <= v["t"] < sy["end"]:
                new_vis.append({"t": round(t0 + (v["t"] - sy["start"]) * scale, 4),
                                "d": round(min(v["d"] * scale, t1 - t0), 4), "v": v["v"]})
    peak = float(np.max(np.abs(out))) + 1e-9
    out = out / peak * 0.9
    return {"audio": out[: int(line_len * SR)], "words": new_words, "visemes": new_vis}


def measure_pitch(x: np.ndarray, sr: int = SR) -> float:
    """Median f0 of a sound (used to find a voice's natural pitch and in tests)."""
    _, f0 = f0_track(x, sr)
    v = f0[f0 > 0]
    return float(np.median(v)) if len(v) else 0.0
