"""Realistic render-time and storage estimates for THIS laptop.

Starts from measurements made on the i5-8350U / UHD 620 (about 1.25 s per 640x360 Eevee frame)
and keeps calibrating itself from every finished render (configuration/render_stats.json).
"""
from __future__ import annotations

import json
import shutil
import time

from .config import CONFIG_DIR, OUTPUT_DIR, QUALITY_PRESETS, resolution_for

STATS = CONFIG_DIR / "render_stats.json"
BASE_SPF = 1.25            # measured seconds per frame at 640x360, 8 samples (draft)
BASE_PIX = 640 * 360
BITRATE_MBPS = {"draft": 0.55, "standard": 1.3, "hd": 2.6, "fullhd": 5.0, "cinema1080": 10.0}
LOSSLESS_MASTER_MBPS = 60.0       # Cinema preset: lossless scene masters kept on disk (refined from real renders)


def _load() -> list[dict]:
    try:
        return json.loads(STATS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []


def record(frames: int, width: int, height: int, samples: int, seconds: float):
    """Store a real render measurement (called after every render)."""
    if frames < 20 or seconds <= 0:
        return
    data = _load()[-40:]
    data.append({"frames": frames, "pixels": width * height, "samples": samples, "seconds": round(seconds, 1),
                 "at": time.strftime("%Y-%m-%d %H:%M")})
    STATS.write_text(json.dumps(data, indent=1), encoding="utf-8")


def seconds_per_frame(width: int, height: int, samples: int) -> float:
    """Typical seconds per frame at this resolution/samples (a scene of average complexity)."""
    return _group_base(width * height, samples, _scene_rows())


# ----------------------------------------------------------------------------- Stage 3: per-scene estimates
# Why the old estimate said "2 min" for a 352 s preview: it calibrated ONE base from the last 10 renders of ANY
# resolution through a model that assumed 1080p/16 samples is 8.2x slower per frame than 360p/8. Measured it is
# only ~2.6x (4.41 vs 1.70 s/frame), so after the Cinema renders the draft estimate fell to ~0.53 s/frame (3x low).
# Now each resolution/samples group is calibrated from its OWN measured scenes, other groups are only used through
# the measured scaling (pixels^0.33 x samples^0.33), and scene complexity (characters, environment) is applied
# from measured ratios. The conservative estimate (used for the mains-power rule) adds the measured spread.
SCENE_STATS = CONFIG_DIR / "render_scene_stats.json"
SCALE_EXP = 0.33                 # measured: 1080p/16 vs 360p/8 = 2.6x per frame (9x pixels, 2x samples)
FALLBACK_SPF = 1.70              # measured median, 95 story/song scenes at 640x360/8 samples (2026-11-30..12-02)
CONSERVATIVE_MIN = 1.25


def _scene_rows() -> list[dict]:
    try:
        rows = json.loads(SCENE_STATS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        rows = []
    return [r for r in rows if r.get("frames", 0) >= 10 and r.get("seconds", 0) > 0][-400:]


def _median(xs: list[float]) -> float:
    xs = sorted(xs)
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def _scale(pix_from, smp_from, pix_to, smp_to) -> float:
    return (pix_to / pix_from) ** SCALE_EXP * (smp_to / smp_from) ** SCALE_EXP


def _group_base(pixels: int, samples: int, rows: list[dict]) -> float:
    """Median s/frame of measured scenes in the same resolution+samples group; otherwise the nearest group
    scaled by the measured exponent; otherwise the measured draft median scaled."""
    groups: dict[tuple, list[float]] = {}
    for r in rows:
        groups.setdefault((r["pixels"], r["samples"]), []).append(r["seconds"] / r["frames"])
    same = groups.get((pixels, samples), [])
    if len(same) >= 3:
        return _median(same[-200:])
    usable = {g: v for g, v in groups.items() if len(v) >= 3}
    if usable:
        g = min(usable, key=lambda g: abs(g[0] - pixels) / max(g[0], pixels) + abs(g[1] - samples) / max(g[1], samples))
        return _median(usable[g][-200:]) * _scale(g[0], g[1], pixels, samples)
    return FALLBACK_SPF * _scale(BASE_PIX, 8, pixels, samples)


def _factors(rows: list[dict]) -> tuple[dict, dict, float]:
    """Measured complexity factors (environment, number of characters) relative to each group's median, and the
    spread of actual/predicted (90th percentile) used for conservative estimates."""
    med = {}
    for r in rows:
        med.setdefault((r["pixels"], r["samples"]), []).append(r["seconds"] / r["frames"])
    med = {g: _median(v) for g, v in med.items()}
    ratio = [(r, r["seconds"] / r["frames"] / med[(r["pixels"], r["samples"])]) for r in rows]
    env, chars = {}, {}
    for r, q in ratio:
        env.setdefault(r.get("env"), []).append(q)
        chars.setdefault(int(r.get("chars", 1)), []).append(q)
    env_f = {k: _median(v) for k, v in env.items() if k and len(v) >= 3}
    char_f = {k: _median(v) for k, v in chars.items() if len(v) >= 2}
    resid = sorted(q / (env_f.get(r.get("env"), 1.0) * _char_factor(char_f, int(r.get("chars", 1)))) for r, q in ratio)
    p90 = resid[int(0.9 * (len(resid) - 1))] if len(resid) >= 10 else CONSERVATIVE_MIN
    return env_f, char_f, max(CONSERVATIVE_MIN, p90)


def _char_factor(char_f: dict, n: int) -> float:
    if n in char_f:
        return char_f[n]
    known = [k for k in char_f if k < n]
    if known:                                   # more characters than ever measured: +35% per extra character
        k = max(known)
        return char_f[k] * (1 + 0.35 * (n - k))
    return 1.0


def scene_complexity(spec: dict, env_f: dict, char_f: dict) -> float:
    env = (spec.get("environment") or {}).get("id") if isinstance(spec.get("environment"), dict) else spec.get("environment")
    return env_f.get(env, 1.0) * _char_factor(char_f, len(spec.get("characters", [])))


def estimate_specs(specs: list[dict], frames_left: dict | None = None) -> dict:
    """Render-time estimate for scene specs: typical and conservative seconds (+ per scene).
    frames_left: {scene id: frames still to render} (default: all frames)."""
    rows = _scene_rows()
    env_f, char_f, spread = _factors(rows) if rows else ({}, {}, CONSERVATIVE_MIN)
    out, typ = [], 0.0
    for sp in specs:
        n = (frames_left or {}).get(sp["id"], sp["frames"])
        if n <= 0:
            continue
        base = _group_base(int(sp["width"]) * int(sp["height"]), int(sp.get("samples", 8)), rows)
        cx = scene_complexity(sp, env_f, char_f)
        s = n * base * cx + 8.0                       # + scene build / save
        typ += s
        out.append({"id": sp["id"], "frames": n, "spf": round(base * cx, 2), "complexity": round(cx, 2),
                    "seconds": round(s, 1)})
    return {"typical_s": round(typ, 1), "conservative_s": round(typ * spread, 1), "spread": round(spread, 2),
            "scenes": out}


def record_scene(spec: dict, frames: int, seconds: float):
    """Store a real per-scene measurement (frames rendered in that Blender run and its time)."""
    if frames < 10 or seconds <= 0:
        return
    try:
        rows = json.loads(SCENE_STATS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        rows = []
    env = spec.get("environment")
    rows.append({"pixels": int(spec["width"]) * int(spec["height"]), "samples": int(spec.get("samples", 8)),
                 "frames": int(frames), "seconds": round(seconds, 1), "chars": len(spec.get("characters", [])),
                 "env": env.get("id") if isinstance(env, dict) else env, "props": len(spec.get("props", [])),
                 "scene": spec["id"], "at": time.strftime("%Y-%m-%d %H:%M"), "source": "render"})
    tmp = SCENE_STATS.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows[-400:], indent=1), encoding="utf-8")
    tmp.replace(SCENE_STATS)


def estimate(duration_s: float, quality: str, aspect: str, scenes: int, fps: int | None = None) -> dict:
    preset = QUALITY_PRESETS.get(quality, QUALITY_PRESETS["draft"])
    w, h = resolution_for(quality, aspect)
    fps = preset["fps"] if quality == "draft" or preset.get("fixed_fps") else int(fps or preset["fps"])
    frames = int(duration_s * fps) + scenes * int(0.5 * fps)
    spf = seconds_per_frame(w, h, preset["samples"])
    render = frames * spf + scenes * 6.0                       # + per-scene Blender build time
    other = 60 + duration_s * 0.6 + frames * 0.02               # voice, music, encoding, assembly
    total = render + other
    out_mb = duration_s * (BITRATE_MBPS.get(quality, 1.0) + 0.19) / 8
    frame_kb = w * h * (1.6 if preset.get("frame_format") == "PNG" else 0.12) / 1024
    max_scene_frames = frames / max(1, scenes) * 2.5
    temp_mb = max_scene_frames * frame_kb / 1024 + out_mb * 1.5 + 50
    if preset.get("scene_by_scene"):  # kept scene masters + CapCut parts (about the size of the final MP4)
        out_mb = out_mb * 2 + duration_s * LOSSLESS_MASTER_MBPS / 8
    free_gb = shutil.disk_usage(OUTPUT_DIR).free / 1e9
    need_gb = (out_mb + temp_mb) / 1024 * 1.5
    warn = None
    if free_gb < need_gb + 1.0:
        warn = f"Only {free_gb:.1f} GB free - this video needs about {need_gb:.1f} GB while rendering."
    if total > 3 * 3600:
        warn = (warn + " " if warn else "") + "This is a very long render: consider Draft first, or leave the laptop plugged in overnight."
    return {"quality": quality, "width": w, "height": h, "fps": fps, "frames": frames,
            "seconds_per_frame": round(spf, 2), "render_minutes": round(total / 60), "output_mb": round(out_mb, 1),
            "temp_mb": round(temp_mb), "free_gb": round(free_gb, 1), "warning": warn,
            "calibrated": bool(_load())}
