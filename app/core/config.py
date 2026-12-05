"""Application paths and configuration loading.

All paths are derived from the project root so the application keeps working
if the folder is moved. User settings live in configuration/settings.json and
may be overridden by configuration/settings.local.json (not tracked by git).
"""
from __future__ import annotations

import copy
import json
import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP_DIR = ROOT / "app"
STATIC_DIR = APP_DIR / "static"
BLENDER_DIR = ROOT / "blender"
ASSETS_DIR = ROOT / "assets"
LIBRARY_DIR = ASSETS_DIR / "library"
SFX_DIR = ASSETS_DIR / "sfx"
PREVIEW_DIR = ASSETS_DIR / "previews"
OUTPUT_DIR = ROOT / "output"
PROJECTS_DIR = ROOT / "projects"
CACHE_DIR = ROOT / "cache"
CONFIG_DIR = ROOT / "configuration"
MODELS_DIR = ROOT / "models"
# Tests only (set by tests/conftest.py, never by GENERATOR itself): all project/output/cache/job-history/log data goes
# to a private folder, so no test - nor any process it starts - can create, change or delete production data.
TEST_DATA_ROOT = os.environ.get("GENERATOR_TEST_DATA_ROOT")
if TEST_DATA_ROOT:
    _t = Path(TEST_DATA_ROOT)
    OUTPUT_DIR, PROJECTS_DIR, CACHE_DIR = _t / "output", _t / "projects", _t / "cache"
JOBS_DIR = PROJECTS_DIR / "_jobs"
LOG_DIR = CACHE_DIR / "logs"

SETTINGS_FILE = CONFIG_DIR / "settings.json"
LOCAL_SETTINGS_FILE = CONFIG_DIR / "settings.local.json"
HARDWARE_FILE = CONFIG_DIR / "hardware.json"

for _d in (OUTPUT_DIR, PROJECTS_DIR, CACHE_DIR, JOBS_DIR, LOG_DIR, SFX_DIR,
           PREVIEW_DIR / "characters", PREVIEW_DIR / "environments", MODELS_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def _deep_merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_settings() -> dict:
    data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    if LOCAL_SETTINGS_FILE.exists():
        try:
            data = _deep_merge(data, json.loads(LOCAL_SETTINGS_FILE.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            pass
    return data


def save_local_settings(patch: dict) -> dict:
    """Persist user changes to settings.local.json (the shipped defaults stay untouched)."""
    current = {}
    if LOCAL_SETTINGS_FILE.exists():
        try:
            current = json.loads(LOCAL_SETTINGS_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            current = {}
    current = _deep_merge(current, patch)
    LOCAL_SETTINGS_FILE.write_text(json.dumps(current, indent=2), encoding="utf-8")
    return load_settings()


def _resolve_tool(configured: str, exe_name: str) -> str | None:
    if configured and Path(configured).exists():
        return str(Path(configured))
    found = shutil.which(exe_name)
    return found


def tool_path(name: str) -> str | None:
    """Return the absolute path of an external tool (blender, ffmpeg, ffprobe, piper)."""
    settings = load_settings()
    configured = settings.get("tools", {}).get(name, "")
    env = os.environ.get(f"GENERATOR_{name.upper()}")
    if env:
        configured = env
    path = _resolve_tool(configured, name)
    if path is None and name == "ffprobe":
        ff = tool_path("ffmpeg")
        if ff:
            cand = Path(ff).with_name("ffprobe.exe")
            if cand.exists():
                return str(cand)
    return path


def load_hardware() -> dict:
    if HARDWARE_FILE.exists():
        try:
            return json.loads(HARDWARE_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
    return {}


def save_hardware(info: dict) -> None:
    HARDWARE_FILE.write_text(json.dumps(info, indent=2), encoding="utf-8")


# Output quality presets. Width/height are given for 16:9; other aspect ratios
# are derived from the short side.
QUALITY_PRESETS = {
    "draft": {"label": "Draft preview (360p, 12 fps)", "short_side": 360, "fps": 12, "samples": 8, "crf": 23, "x264_preset": "veryfast"},
    "standard": {"label": "Standard (480p, 24 fps) - balanced", "short_side": 480, "fps": 24, "samples": 10, "crf": 21, "x264_preset": "fast"},
    "hd": {"label": "High (720p, 24 fps) - slow", "short_side": 720, "fps": 24, "samples": 16, "crf": 20, "x264_preset": "medium"},
    "fullhd": {"label": "Full HD (1080p, 30 fps) - very slow on this laptop", "short_side": 1080, "fps": 30, "samples": 24, "crf": 19, "x264_preset": "medium"},
    # Story mode: every scene is rendered in its own Blender run to lossless PNG frames, kept permanently as a
    # lossless scene master, and the final MP4 / CapCut parts are each encoded exactly once from those masters.
    # Fixed 24 fps (project fps setting is ignored). Songs use the classic path at the same resolution/samples.
    "cinema1080": {"label": "Cinema 1080p (1920x1080, 24 fps, scene by scene) - stories, slowest, best quality",
                   "short_side": 1080, "fps": 24, "samples": 16, "crf": 16, "x264_preset": "slow",
                   "fixed_fps": True, "scene_by_scene": True, "frame_format": "PNG", "parts_crf": 15},
}

ASPECTS = {
    "16:9": {"label": "16:9 YouTube", "ratio": (16, 9)},
    "9:16": {"label": "9:16 Shorts", "ratio": (9, 16)},
    "1:1": {"label": "1:1 Square", "ratio": (1, 1)},
}


def resolution_for(quality: str, aspect: str) -> tuple[int, int]:
    preset = QUALITY_PRESETS.get(quality, QUALITY_PRESETS["draft"])
    short = preset["short_side"]
    rw, rh = ASPECTS.get(aspect, ASPECTS["16:9"])["ratio"]
    if rw >= rh:
        h = short
        w = round(short * rw / rh)
    else:
        w = short
        h = round(short * rh / rw)
    # H.264 with yuv420p needs even dimensions
    return w - (w % 2), h - (h % 2)
