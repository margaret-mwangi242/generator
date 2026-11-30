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
BITRATE_MBPS = {"draft": 0.55, "standard": 1.3, "hd": 2.6, "fullhd": 5.0}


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
    model = lambda pix, smp: (pix / BASE_PIX) ** 0.85 * (smp / 8) ** 0.35
    data = _load()
    if data:
        # calibrate the base from recent real renders (normalised to draft settings)
        ratios = [d["seconds"] / d["frames"] / model(d["pixels"], d["samples"]) for d in data[-10:]]
        ratios.sort()
        base = ratios[len(ratios) // 2]
    else:
        base = BASE_SPF
    return base * model(width * height, samples)


def estimate(duration_s: float, quality: str, aspect: str, scenes: int, fps: int | None = None) -> dict:
    preset = QUALITY_PRESETS.get(quality, QUALITY_PRESETS["draft"])
    w, h = resolution_for(quality, aspect)
    fps = preset["fps"] if quality == "draft" else int(fps or preset["fps"])
    frames = int(duration_s * fps) + scenes * int(0.5 * fps)
    spf = seconds_per_frame(w, h, preset["samples"])
    render = frames * spf + scenes * 6.0                       # + per-scene Blender build time
    other = 60 + duration_s * 0.6 + frames * 0.02               # voice, music, encoding, assembly
    total = render + other
    out_mb = duration_s * (BITRATE_MBPS.get(quality, 1.0) + 0.19) / 8
    frame_kb = w * h * 0.12 / 1024
    max_scene_frames = frames / max(1, scenes) * 2.5
    temp_mb = max_scene_frames * frame_kb / 1024 + out_mb * 1.5 + 50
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
