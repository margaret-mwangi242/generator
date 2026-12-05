"""Project storage: projects/<id>/project.json plus asset sub-folders."""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from .config import CACHE_DIR, OUTPUT_DIR, PROJECTS_DIR, load_settings

_lock = threading.RLock()

DEFAULT_SETTINGS = {
    "title": "", "topic": "", "description": "", "category": "auto", "language": "en", "age_group": "3-5",
    "duration": 45, "animation_style": "bouncy", "characters": [], "environment": "auto",
    "music_style": "auto", "music_key": "auto", "voice": "", "voice_style": "bright", "voice_rate": 0,
    "narration": True, "vocal_mode": "singing_style", "vocal_shift": 0, "melody": True, "subtitles": True, "sfx": True, "quality": "draft",
    "aspect": "16:9", "fps": None, "mode": "song", "story_minutes": 3, "plot": None, "seed": None, "music_volume": 0.8, "voice_volume": 1.0, "sfx_volume": 0.6,
    "combine_final": True, "export_parts": True,          # Cinema 1080p story outputs
}


def slugify(text: str, n: int = 40) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return (s[:n].strip("-")) or "untitled"


def project_dir(pid: str) -> Path:
    if not re.match(r"^[a-z0-9\-]+$", pid or ""):
        raise ValueError("invalid project id")
    return PROJECTS_DIR / pid


def _atomic_write(path: Path, data: dict):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def create(settings: dict) -> dict:
    s = copy.deepcopy(DEFAULT_SETTINGS)
    s.update({k: v for k, v in (settings or {}).items() if k in DEFAULT_SETTINGS})
    if s.get("seed") in (None, ""):
        s["seed"] = int(time.time() * 1000) % 1_000_000_000
    name = s.get("title") or s.get("topic") or "new song"
    pid = f"{slugify(name, 32)}-{uuid.uuid4().hex[:6]}"
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    proj = {"id": pid, "title": s.get("title") or s.get("topic") or "Untitled song", "created": now, "updated": now,
            "status": "draft", "settings": s, "lyrics": None, "storyboard": None, "timeline": None,
            "outputs": [], "jobs": [], "safety": None, "mode": s.get("mode", "song"), "story": None, "voices": None}
    d = project_dir(pid)
    for sub in ("audio", "scenes", "logs", "subtitles"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    save(proj)
    return proj


def save(proj: dict) -> dict:
    with _lock:
        proj["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        d = project_dir(proj["id"])
        d.mkdir(parents=True, exist_ok=True)
        _atomic_write(d / "project.json", proj)
    return proj


def get(pid: str) -> dict | None:
    p = project_dir(pid) / "project.json"
    if not p.exists():
        return None
    with _lock:
        return json.loads(p.read_text(encoding="utf-8"))


def update(pid: str, patch: dict) -> dict:
    with _lock:
        proj = get(pid)
        if proj is None:
            raise KeyError(pid)
        if "settings" in patch:
            proj["settings"].update({k: v for k, v in patch["settings"].items() if k in DEFAULT_SETTINGS})
            if proj["settings"].get("mode") in ("song", "story"):
                proj["mode"] = proj["settings"]["mode"]
        for key in ("title", "lyrics", "storyboard", "timeline", "status", "safety", "story", "voices"):
            if key in patch:
                proj[key] = patch[key]
        return save(proj)


def list_all() -> list[dict]:
    out = []
    for p in PROJECTS_DIR.glob("*/project.json"):
        try:
            proj = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        latest = proj["outputs"][-1] if proj.get("outputs") else None
        out.append({"id": proj["id"], "title": proj.get("title"), "status": proj.get("status"),
                    "mode": proj.get("mode", "song"),
                    "created": proj.get("created"), "updated": proj.get("updated"),
                    "category": (proj.get("storyboard") or {}).get("category") or proj["settings"].get("category"),
                    "characters": (proj.get("storyboard") or {}).get("characters") or proj["settings"].get("characters"),
                    "environment": (proj.get("storyboard") or {}).get("environment") or proj["settings"].get("environment"),
                    "latest_output": latest, "outputs": len(proj.get("outputs", []))})
    out.sort(key=lambda x: x.get("updated") or "", reverse=True)
    return out


def duplicate(pid: str) -> dict:
    src = get(pid)
    if src is None:
        raise KeyError(pid)
    s = dict(src["settings"])
    s["title"] = (src.get("title") or "Song") + " (copy)"
    new = create(s)
    new["lyrics"] = copy.deepcopy(src.get("lyrics"))
    new["storyboard"] = copy.deepcopy(src.get("storyboard"))
    new["title"] = s["title"]
    if new["lyrics"]:
        new["lyrics"]["title"] = s["title"]
    return save(new)


def delete(pid: str, delete_videos: bool = False) -> dict:
    """User-initiated delete. Finished videos are kept unless explicitly requested."""
    d = project_dir(pid)
    removed = {"project": False, "cache": False, "videos": False}
    if d.exists():
        shutil.rmtree(d)
        removed["project"] = True
    c = CACHE_DIR / pid
    if c.exists():
        shutil.rmtree(c, ignore_errors=True)
        removed["cache"] = True
    if delete_videos:
        o = OUTPUT_DIR / pid
        if o.exists():
            shutil.rmtree(o, ignore_errors=True)
            removed["videos"] = True
    return removed


def add_output(pid: str, output: dict):
    with _lock:
        proj = get(pid)
        proj.setdefault("outputs", []).append(output)
        proj["status"] = "complete"
        save(proj)


def add_job(pid: str, job_id: str):
    with _lock:
        proj = get(pid)
        if proj is None:
            return
        proj.setdefault("jobs", []).append(job_id)
        proj["jobs"] = proj["jobs"][-50:]
        save(proj)
