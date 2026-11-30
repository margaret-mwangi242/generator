"""Series: a saved cast + style that new episodes (songs or stories) start from.

Episodes are ordinary projects pre-filled with the series' characters, voices, worlds and
style, so the existing pipelines are reused unchanged and characters look identical in every
episode (they are generated from the same character definitions).
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid

from . import library, projects
from .config import PROJECTS_DIR

SERIES_FILE = PROJECTS_DIR / "_series" / "series.json"
_lock = threading.Lock()


def _load() -> list[dict]:
    if not SERIES_FILE.exists():
        return []
    try:
        return json.loads(SERIES_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []


def _save(data: list[dict]):
    SERIES_FILE.parent.mkdir(parents=True, exist_ok=True)
    SERIES_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def list_all() -> list[dict]:
    out = []
    for s in _load():
        eps = []
        for pid in s.get("episodes", []):
            try:
                p = projects.get(pid)
            except ValueError:
                p = None
            if p:
                eps.append({"id": pid, "title": p.get("title"), "mode": p.get("mode", "song"), "status": p.get("status"),
                            "outputs": len(p.get("outputs", [])),
                            "thumbnail": (p.get("outputs") or [{}])[-1].get("thumbnail")})
        out.append(dict(s, episode_list=eps))
    return out


def create(data: dict) -> dict:
    name = str(data.get("name", "")).strip()[:60]
    if not name:
        raise ValueError("Series name is required")
    cast = [c for c in (data.get("characters") or []) if library.character(c)][:4]
    if not cast:
        raise ValueError("Choose at least one character")
    worlds = [e for e in (data.get("environments") or []) if library.environment(e)]
    sid = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:30] + "-" + uuid.uuid4().hex[:4]
    entry = {"id": sid, "name": name, "description": str(data.get("description", ""))[:300], "characters": cast,
             "environments": worlds or ["garden"], "music_style": data.get("music_style", "auto"),
             "voices": data.get("voices") or {}, "aspect": data.get("aspect", "16:9"),
             "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "episodes": []}
    with _lock:
        d = _load()
        d.append(entry)
        _save(d)
    return entry


def get(sid: str) -> dict | None:
    return next((s for s in _load() if s["id"] == sid), None)


def new_episode(sid: str, mode: str, idea: str, minutes: float = 3) -> dict:
    s = get(sid)
    if not s:
        raise KeyError(sid)
    n = len(s["episodes"]) + 1
    world = s["environments"][(n - 1) % len(s["environments"])]
    settings = {"topic": idea, "characters": list(s["characters"]), "environment": world, "mode": mode,
                "music_style": s.get("music_style", "auto"), "aspect": s.get("aspect", "16:9"),
                "story_minutes": minutes, "duration": 60}
    proj = projects.create(settings)
    proj["series"] = {"id": sid, "name": s["name"], "episode": n}
    if mode == "story" and s.get("voices"):
        proj["voices"] = dict(s["voices"])
    projects.save(proj)
    with _lock:
        d = _load()
        for e in d:
            if e["id"] == sid:
                e["episodes"].append(proj["id"])
        _save(d)
    return proj


def remember_voices(sid: str, voices: dict):
    """Keep the series' voice casting in sync so every episode sounds the same."""
    with _lock:
        d = _load()
        for e in d:
            if e["id"] == sid:
                e["voices"] = voices
        _save(d)


def delete(sid: str) -> bool:
    """Deletes only the series record; its episode projects and videos are kept."""
    with _lock:
        d = _load()
        n = len(d)
        d = [e for e in d if e["id"] != sid]
        _save(d)
    return len(d) < n
