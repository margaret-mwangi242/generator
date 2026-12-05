"""Demo audio + master timeline (runs in GENERATOR's own venv, uses its offline audio modules).

1. Loads the raw Kokoro / Zira lines, makes Lily and Benny younger with PSOLA pitch shifting (keeps
   timing and avoids the chipmunk effect of speeding up), resamples to 44.1 kHz, trims.
2. Places every line in a slot long enough for BOTH voice versions, so the picture is identical.
3. Mouth animation per frame (24 fps) from each line's audio: loudness -> jaw, brightness -> wide/oo,
   short dips between syllables -> lips press.
4. Hop / step / clap schedule for the animation and the sound effects.
5. Mixes two soundtracks (Kokoro, Zira): music by mood, stream, breeze, birds, hop thumps,
   footsteps, sparkles, voices with ducking. Writes timeline.json for Blender.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.audio import sfx, singstyle as SS, synth, underscore  # noqa: E402

D = Path(__file__).parent
SR = synth.SR
FPS = 24
rng = np.random.default_rng(3)
SHIFT = {"lily": 3.0, "benny": 5.0, "narrator": 0.0}


def read(p):
    x, sr = synth.read_wav(p)
    x = x if x.ndim == 1 else x.mean(1)
    return synth.resample(x, sr, SR, speed=1.0)


def trim(x, thr=0.008):
    idx = np.where(np.abs(x) > thr)[0]
    if len(idx) == 0:
        return x
    return x[max(0, idx[0] - int(0.02 * SR)): idx[-1] + int(0.06 * SR)]


def pitch_shift(x, semis):
    """PSOLA pitch shift that keeps duration (target f0 follows the original contour)."""
    if not semis:
        return x
    times, f0 = SS.f0_track(x, SR)
    voiced = f0[f0 > 0]
    med = float(np.median(voiced)) if len(voiced) else 150.0
    f0f = np.where(f0 > 0, f0, med)
    k = 2 ** (semis / 12)
    return SS.psola(x, len(x), lambda t: float(np.interp(t, times, f0f)) * k, SR)


def mouth_track(x, n_frames):
    """Per-frame jaw/wide/oo/press from loudness and spectral brightness."""
    hop = SR // FPS
    out = []
    prev = 0.0
    for i in range(n_frames):
        seg = x[i * hop:(i + 1) * hop + hop // 2]
        if len(seg) < 64:
            out.append({"jaw_open": 0.0, "wide": 0.0, "oo": 0.0, "press": 0.0})
            continue
        rms = math.sqrt(float(np.mean(seg ** 2))) + 1e-9
        db = 20 * math.log10(rms)
        jaw = min(1.0, max(0.0, (db + 40.0) / 24.0)) ** 1.3
        spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
        fr = np.fft.rfftfreq(len(seg), 1 / SR)
        cen = float((spec * fr).sum() / (spec.sum() + 1e-9))
        wide = min(1.0, max(0.0, (cen - 1800) / 1600)) * jaw
        oo = min(1.0, max(0.0, (1100 - cen) / 600)) * jaw
        jaw = 0.65 * jaw + 0.35 * prev if jaw < prev else jaw       # fast open, softer close
        press = 0.7 if (db < -38 and prev > 0.25) else 0.0
        prev = jaw
        out.append({"jaw_open": round(jaw * 0.8, 3), "wide": round(wide * 0.7, 3), "oo": round(oo * 0.8, 3),
                    "press": press})
    return out


def main():
    lines = json.loads((D / "lines.json").read_text())
    versions = {"kokoro": {}, "zira": {}}
    for ln in lines:
        for ver in versions:
            x = read(D / "audio" / f"{ver}_raw" / f"{ln['id']}.wav")
            x = trim(x)
            if ver == "kokoro":
                x = pitch_shift(x, SHIFT[ln["who"]])
            x = x / (np.abs(x).max() + 1e-9) * 0.9
            versions[ver][ln["id"]] = x
    # --- master schedule (seconds)
    gap_after = {"n1": 0.9, "l1": 0.75, "b1": 0.55, "l2": 0.6, "b2": 1.3, "n2": 1.8}
    starts = {}
    t = 0.9
    for ln in lines:
        lid = ln["id"]
        if lid == "l1":
            t = max(t, 6.9)                       # Lily has walked into view by then
        starts[lid] = round(t, 3)
        dur = max(len(versions["kokoro"][lid]), len(versions["zira"][lid])) / SR
        t += dur + gap_after[lid]
    total = round(t, 2)
    # hops: Benny hops along the stream bank before Lily calls; two happy hops after "Hee hee"
    hops = []
    ht = 0.55
    while ht < 5.7:
        hops.append({"t": round(ht, 3), "dur": 0.62, "dist": 0.34})
        ht += 0.70
    b2 = starts["b2"]
    hops += [{"t": round(b2 + 0.05, 3), "dur": 0.5, "dist": 0.0}, {"t": round(b2 + 0.62, 3), "dur": 0.5, "dist": 0.0}]
    leave = starts["n2"] - 0.6
    ht = leave
    while ht < total - 0.6:
        hops.append({"t": round(ht, 3), "dur": 0.62, "dist": 0.36})
        ht += 0.72
    tl = {"fps": FPS, "total": total, "starts": starts, "hops": hops, "leave": round(leave, 3),
          "lines": [], "versions": list(versions)}
    for ln in lines:
        e = {"id": ln["id"], "who": ln["who"], "text": ln["text"], "start": starts[ln["id"]], "mouth": {}}
        for ver in versions:
            x = versions[ver][ln["id"]]
            e[f"dur_{ver}"] = round(len(x) / SR, 3)
            e["mouth"][ver] = mouth_track(x, int(len(x) / SR * FPS) + 2)
        tl["lines"].append(e)
    (D / "timeline.json").write_text(json.dumps(tl))
    print("total", total, "starts", starts)
    # --- soundtrack per version
    n = int(total * SR)
    segs = [{"start": 0, "end": starts["l1"] - 0.3, "mood": "adventure"},
            {"start": starts["l1"] - 0.3, "end": starts["n2"] - 0.5, "mood": "happy"},
            {"start": starts["n2"] - 0.5, "end": total, "mood": "calm"}]
    music = underscore.compose_underscore(segs, total, seed=8)
    music = music[:n] if music.ndim == 2 else np.stack([music[:n]] * 2, 1)
    amb = np.zeros((n, 2))

    def add(buf, sig, t0, g=1.0, pan=0.0):
        i = int(t0 * SR)
        if i >= n:
            return
        sig = sig[: n - i]
        l, r = math.cos((pan + 1) * math.pi / 4), math.sin((pan + 1) * math.pi / 4)
        buf[i:i + len(sig), 0] += sig * g * l
        buf[i:i + len(sig), 1] += sig * g * r

    water = synth.lowpass(rng.standard_normal(n), 6) - synth.lowpass(rng.standard_normal(n), 40)
    water *= 0.7 + 0.3 * np.sin(2 * math.pi * np.arange(n) / SR * 0.37) * np.sin(2 * math.pi * np.arange(n) / SR * 1.7)
    add(amb, water / (np.abs(water).max() + 1e-9), 0, 0.05, -0.2)
    wind = synth.lowpass(rng.standard_normal(n), 80)
    wind *= 0.5 + 0.5 * np.sin(2 * math.pi * np.arange(n) / SR / 6.0) ** 2
    add(amb, wind / (np.abs(wind).max() + 1e-9), 0, 0.03)

    def chirp(f0, f1, d):
        k = int(d * SR)
        tt = np.arange(k) / SR
        f = f0 + (f1 - f0) * (tt / d) ** 0.7
        return np.sin(2 * math.pi * np.cumsum(f) / SR + 0.6 * np.sin(2 * math.pi * 42 * tt)) * np.sin(math.pi * tt / d) ** 1.5

    tb = 0.6
    while tb < total - 1:
        base, pan = rng.uniform(2600, 4300), rng.uniform(-0.8, 0.8)
        for k in range(int(rng.integers(2, 5))):
            add(amb, chirp(base, base * rng.uniform(1.15, 1.5), rng.uniform(0.05, 0.1)), tb + k * 0.12, 0.045, pan)
        tb += rng.uniform(1.8, 3.6)

    def thump(g):
        k = int(0.12 * SR)
        tt = np.arange(k) / SR
        body = np.sin(2 * math.pi * (140 - 300 * tt) * tt) * np.exp(-tt / 0.025)
        grass = synth.lowpass(rng.standard_normal(k), 4) * np.exp(-tt / 0.03) * 0.4
        return (body + grass) * g

    for h in hops:
        add(amb, thump(0.5 if h["dist"] else 0.4), h["t"] + h["dur"] * 0.78, 0.6, -0.1)
    for k in range(int(3.2 / 0.5)):                       # Lily's footsteps walking in
        add(amb, thump(0.22), 4.9 + 0.5 * k, 0.5, 0.4)
    for k in range(int((total - 1 - starts["n2"] + 0.6) / 0.5)):
        add(amb, thump(0.2), starts["n2"] - 0.4 + 0.5 * k, 0.4, 0.2)
    tw = sfx.load("twinkle")
    tw = tw if tw.ndim == 1 else tw.mean(1)
    add(amb, tw, 2.2, 0.12, 0.5)
    add(amb, tw, starts["n2"] + 1.0, 0.12, -0.4)
    out_dir = D / "audio"
    for ver in versions:
        voice = np.zeros((n, 2))
        for e in tl["lines"]:
            add(voice, versions[ver][e["id"]], e["start"], 1.0, -0.15 if e["who"] == "benny" else (0.15 if e["who"] == "lily" else 0))
        env = np.abs(voice).mean(1)
        env = np.convolve(env, np.ones(int(0.25 * SR)) / int(0.25 * SR), "same")
        duck = 1 - 0.55 * np.clip(env / 0.05, 0, 1)
        mix = 0.42 * music * duck[:, None] + amb + 0.95 * voice
        mix /= max(1.0, np.abs(mix).max() / 0.92)
        synth.write_wav(out_dir / f"demo_mix_{ver}.wav", mix)
        synth.write_wav(out_dir / f"voices_only_{ver}.wav", voice / (np.abs(voice).max() + 1e-9) * 0.9)
    print("wrote", [f"demo_mix_{v}.wav" for v in versions])


if __name__ == "__main__":
    main()
