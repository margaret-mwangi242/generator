"""Small numpy synthesizer: instruments, drums, reverb and WAV I/O.

Everything is generated mathematically (additive synthesis, Karplus-Strong plucked
strings, filtered noise drums), so all music is original and royalty-free.
"""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

SR = 44100


def midi_to_hz(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def _t(n: int) -> np.ndarray:
    return np.arange(n) / SR


def _env(n: int, attack: float, decay_rate: float, release: float = 0.02, sustain: float = 0.0) -> np.ndarray:
    t = _t(n)
    a = np.clip(t / max(attack, 1e-4), 0, 1)
    d = sustain + (1 - sustain) * np.exp(-t * decay_rate)
    e = a * d
    r = int(release * SR)
    if 0 < r < n:
        e[-r:] *= np.linspace(1, 0, r)
    return e


def additive(freq: float, dur: float, partials, attack=0.005, release=0.03, vibrato=0.0, vib_rate=5.0,
             sustain=0.0) -> np.ndarray:
    """partials: list of (ratio, amp, decay_rate)."""
    n = max(1, int(dur * SR))
    t = _t(n)
    if vibrato:
        vib = 1 + vibrato * np.sin(2 * np.pi * vib_rate * t) * np.clip((t - 0.15) / 0.2, 0, 1)
        phase = 2 * np.pi * np.cumsum(freq * vib) / SR
    else:
        phase = 2 * np.pi * freq * t
    out = np.zeros(n)
    for ratio, amp, dec in partials:
        if freq * ratio > SR / 2.2:
            continue
        out += amp * np.sin(phase * ratio) * (sustain + (1 - sustain) * np.exp(-t * dec))
    a = np.clip(t / attack, 0, 1)
    out *= a
    r = int(release * SR)
    if 0 < r < n:
        out[-r:] *= np.linspace(1, 0, r)
    return out


def pluck(freq: float, dur: float, brightness: float = 0.6, decay: float = 0.996, rng=None) -> np.ndarray:
    """Karplus-Strong plucked string, vectorised one period at a time."""
    rng = rng or np.random.default_rng(int(freq * 1000) % 2**31)
    n = max(1, int(dur * SR))
    period = max(2, int(SR / freq))
    burst = rng.uniform(-1, 1, period)
    k = max(1, int((1 - brightness) * 6) + 1)
    if k > 1:
        burst = np.convolve(burst, np.ones(k) / k, mode="same")
    out = np.zeros(n + period)
    out[:period] = burst
    i = period
    while i < n:
        seg = out[i - period:i]
        nxt = decay * 0.5 * (seg + np.roll(seg, 1))
        m = min(period, n + period - i)
        out[i:i + m] = nxt[:m]
        i += period
    out = out[:n]
    rel = min(n, int(0.03 * SR))
    out[-rel:] *= np.linspace(1, 0, rel)
    return out * 0.9


def noise(n: int, rng) -> np.ndarray:
    return rng.uniform(-1, 1, n)


def highpass(x: np.ndarray) -> np.ndarray:
    return np.diff(x, prepend=0.0)


def lowpass(x: np.ndarray, k: int) -> np.ndarray:
    if k <= 1:
        return x
    return np.convolve(x, np.ones(k) / k, mode="same")


# ----------------------------------------------------------------------------- instruments
_NOTE_CACHE: dict = {}


def instrument(name: str, midi: float, dur: float, vel: float = 1.0) -> np.ndarray:
    """Render one note. Identical notes are cached (songs and long stories repeat them a lot)."""
    key = (name, round(float(midi), 3), round(float(dur), 3))
    x = _NOTE_CACHE.get(key)
    if x is None:
        if len(_NOTE_CACHE) > 4000:
            _NOTE_CACHE.clear()
        x = _instrument(name, midi, dur)
        x.setflags(write=False)
        _NOTE_CACHE[key] = x
    return x * vel if vel != 1.0 else x


def _instrument(name: str, midi: float, dur: float) -> np.ndarray:
    vel = 1.0
    f = midi_to_hz(midi)
    if name == "glock":
        x = additive(f, max(dur, 0.6), [(1, 1, 2.5), (2.76, 0.35, 5), (5.4, 0.12, 9), (8.93, 0.04, 14)], 0.002, 0.05)
    elif name == "musicbox":
        x = additive(f, max(dur, 0.5), [(1, 1, 3.2), (2, 0.25, 5), (3, 0.1, 7), (4.2, 0.06, 10)], 0.002, 0.05)
    elif name == "piano":
        parts = [(h, 1 / h ** 1.4, 1.6 + h * 0.9) for h in range(1, 9)]
        x = additive(f, dur + 0.25, parts, 0.004, 0.12)
    elif name == "pad":
        n = int((dur + 0.4) * SR)
        x = np.zeros(n)
        for det in (-0.004, 0.0, 0.0045):
            x += additive(f * (1 + det), dur + 0.4, [(h, 1 / h, 0.0) for h in range(1, 8)], 0.25, 0.4, sustain=1.0)[:n]
        x = lowpass(x, 6) / 3
    elif name == "bass":
        x = additive(f, dur, [(1, 1, 3), (2, 0.35, 5), (3, 0.12, 7)], 0.006, 0.05, sustain=0.45)
    elif name == "steel":
        x = additive(f, max(dur, 0.5), [(1, 1, 3), (2, 0.55, 4), (3, 0.42, 5), (4.03, 0.22, 6), (5.1, 0.08, 9)], 0.003, 0.05)
    elif name == "brass":
        x = additive(f, dur, [(h, 1 / h ** 0.9, 0.0) for h in range(1, 11)], 0.06, 0.08, vibrato=0.004, sustain=1.0)
        x = lowpass(x, 3) * 0.6
    elif name == "flute":
        x = additive(f, dur, [(1, 1, 0), (2, 0.16, 0), (3, 0.05, 0)], 0.045, 0.08, vibrato=0.005, sustain=1.0)
    elif name == "synth":
        x = additive(f, dur, [(h, 1 / h, 0.0) for h in (1, 3, 5, 7, 9)], 0.004, 0.05, sustain=0.55)
        x *= _env(len(x), 0.004, 4.0, 0.05, 0.55)
    elif name == "ukulele":
        x = pluck(f, max(dur, 0.4), brightness=0.75, decay=0.995)
    elif name == "chime":
        x = additive(f, max(dur, 1.2), [(1, 1, 1.2), (2.4, 0.3, 2.5), (4.1, 0.1, 4)], 0.002, 0.2)
    else:
        x = additive(f, dur, [(1, 1, 2)], 0.005, 0.05)
    return x * vel


# ----------------------------------------------------------------------------- drums
_DRUM_CACHE: dict = {}


def drum(name: str, vel: float = 1.0, seed: int = 0) -> np.ndarray:
    key = (name, seed)
    if key not in _DRUM_CACHE:
        x = _drum(name, seed)
        x.setflags(write=False)
        _DRUM_CACHE[key] = x
    return _DRUM_CACHE[key] * vel


def _drum(name: str, seed: int = 0) -> np.ndarray:
    vel = 1.0
    rng = np.random.default_rng(seed + sum(map(ord, name)))
    if name == "kick":
        n = int(0.35 * SR)
        t = _t(n)
        f = 45 + 95 * np.exp(-t * 32)
        x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 9)
        x[:200] += noise(200, rng) * 0.2 * np.linspace(1, 0, 200)
    elif name == "snare":
        n = int(0.25 * SR)
        t = _t(n)
        x = highpass(noise(n, rng)) * np.exp(-t * 20) * 0.55 + np.sin(2 * np.pi * 190 * t) * np.exp(-t * 28) * 0.5
    elif name == "hat":
        n = int(0.06 * SR)
        x = highpass(highpass(noise(n, rng))) * np.exp(-_t(n) * 70) * 0.35
    elif name == "openhat":
        n = int(0.3 * SR)
        x = highpass(highpass(noise(n, rng))) * np.exp(-_t(n) * 12) * 0.25
    elif name == "clap":
        n = int(0.22 * SR)
        t = _t(n)
        nz = lowpass(highpass(noise(n, rng)), 2)
        env = np.zeros(n)
        for off in (0.0, 0.011, 0.023):
            i = int(off * SR)
            env[i:] += np.exp(-(t[: n - i]) * 90)
        env += np.exp(-t * 18) * 0.5
        x = nz * env * 0.5
    elif name == "shaker":
        n = int(0.09 * SR)
        t = _t(n)
        x = highpass(noise(n, rng)) * np.sin(np.pi * t / t[-1]) ** 2 * 0.22
    elif name == "woodblock":
        n = int(0.12 * SR)
        t = _t(n)
        x = (np.sin(2 * np.pi * 950 * t) + 0.5 * np.sin(2 * np.pi * 1520 * t)) * np.exp(-t * 55) * 0.5
    elif name == "conga":
        n = int(0.3 * SR)
        t = _t(n)
        f = 210 + 60 * np.exp(-t * 40)
        x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 14) * 0.7
    elif name == "crash":
        n = int(1.6 * SR)
        x = highpass(noise(n, rng)) * np.exp(-_t(n) * 2.8) * 0.25
    elif name == "triangle":
        x = additive(2600, 1.2, [(1, 1, 3), (2.7, 0.3, 5)], 0.001, 0.1) * 0.25
    else:
        x = np.zeros(10)
    return x * vel


# ----------------------------------------------------------------------------- mixing helpers
class Track:
    """Mono track accumulating sounds; rendered to stereo with a pan position."""

    def __init__(self, seconds: float, pan: float = 0.0, gain: float = 1.0):
        self.buf = np.zeros(int((seconds + 3.0) * SR))
        self.pan = pan
        self.gain = gain

    def add(self, t: float, x: np.ndarray, gain: float = 1.0):
        i = int(t * SR)
        if i >= len(self.buf) or i < 0:
            return
        m = min(len(x), len(self.buf) - i)
        self.buf[i:i + m] += x[:m] * gain

    def stereo(self) -> np.ndarray:
        l = np.cos((self.pan + 1) * np.pi / 4)
        r = np.sin((self.pan + 1) * np.pi / 4)
        return np.stack([self.buf * l, self.buf * r], axis=1) * self.gain * 1.41


def reverb(stereo: np.ndarray, seconds: float = 1.4, wet: float = 0.18, seed: int = 5) -> np.ndarray:
    """FFT convolution with a synthetic decaying-noise impulse response."""
    rng = np.random.default_rng(seed)
    n_ir = int(seconds * SR)
    t = _t(n_ir)
    out = stereo.copy()
    n = stereo.shape[0] + n_ir
    size = 1 << (n - 1).bit_length()
    for ch in range(2):
        ir = rng.uniform(-1, 1, n_ir) * np.exp(-t * 4.0 / seconds)
        ir[: int(0.012 * SR)] = 0
        ir = lowpass(ir, 3)
        ir /= np.sqrt(np.sum(ir ** 2)) + 1e-9
        y = np.fft.irfft(np.fft.rfft(stereo[:, ch], size) * np.fft.rfft(ir, size), size)[: stereo.shape[0]]
        out[:, ch] = stereo[:, ch] + wet * y
    return out


def soft_limit(x: np.ndarray, ceiling: float = 0.95) -> np.ndarray:
    peak = np.max(np.abs(x)) + 1e-9
    if peak > 0:
        x = x / peak * 0.98
    return np.tanh(x * 1.2) / np.tanh(1.2) * ceiling


def write_wav(path: Path | str, data: np.ndarray, sr: int = SR):
    data = np.asarray(data)
    if data.ndim == 1:
        data = data[:, None]
    pcm = (np.clip(data, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(pcm.shape[1])
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def read_wav(path: Path | str) -> tuple[np.ndarray, int]:
    """Read a 16-bit PCM WAV and return (mono float array, sample rate)."""
    with wave.open(str(path), "rb") as w:
        sr = w.getframerate()
        ch = w.getnchannels()
        sw = w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if sw != 2:
        raise ValueError("only 16-bit WAV supported")
    x = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    return x, sr


def resample(x: np.ndarray, sr_in: int, sr_out: int, speed: float = 1.0) -> np.ndarray:
    """Linear-interpolation resample. speed>1 shortens the sound and raises its pitch."""
    if len(x) == 0:
        return x
    ratio = sr_out / sr_in / speed
    n_out = max(1, int(len(x) * ratio))
    src = np.linspace(0, len(x) - 1, n_out)
    return np.interp(src, np.arange(len(x)), x)
