"""Character and environment library (built-in + user-created characters)."""
from __future__ import annotations

import json
import re
import threading

from .config import LIBRARY_DIR, PREVIEW_DIR

CHAR_FILE = LIBRARY_DIR / "characters.json"
CUSTOM_CHAR_FILE = LIBRARY_DIR / "custom_characters.json"
ENV_FILE = LIBRARY_DIR / "environments.json"
_lock = threading.Lock()

SPECIES = ["bunny", "bear", "cat", "dog", "duck", "elephant", "monkey", "lion",
           "giraffe", "frog", "panda", "girl", "boy"]
ACCESSORIES = ["none", "bow", "scarf", "collar", "hat", "cap", "crown", "bowtie",
               "flower", "glasses", "pigtails"]

ACTIONS = {
    "idle": "Idle (breathing & blinking)",
    "walk": "Walking",
    "run": "Running",
    "dance": "Dancing",
    "jump": "Jumping",
    "cheer": "Cheering (celebrate)",
    "enter": "Walk in & wave",
    "wave": "Waving",
    "clap": "Clapping",
    "turn": "Turning / spinning",
    "sit": "Sitting",
    "look_around": "Looking around",
    "sleep": "Sleeping",
}
EXPRESSIONS = ["happy", "excited", "surprised", "curious", "sad", "sleepy", "love"]
CAMERA_SHOTS = {"wide": "Wide shot", "medium": "Medium shot", "close": "Close-up",
                "low": "Low angle", "high": "High angle"}
CAMERA_MOVES = {"static": "Static", "dolly_in": "Dolly in", "dolly_out": "Dolly out",
                "pan_left": "Pan left", "pan_right": "Pan right", "orbit": "Orbit",
                "crane_up": "Crane up", "follow": "Follow lead character"}
TRANSITIONS = {"fade": "Fade", "dissolve": "Dissolve", "fadewhite": "Fade through white",
               "wipeleft": "Wipe left", "slideleft": "Slide left", "circleopen": "Circle open",
               "circleclose": "Circle close", "radial": "Radial", "smoothleft": "Smooth left",
               "cut": "Cut"}
PROP_TYPES = ["butterflies", "balloons", "ball", "flowers", "stars", "bubbles", "rainbow",
              "apples", "music_notes", "hearts", "blocks", "fish", "moon", "sun", "toothbrush",
              "shapes", "clouds"]


def _read(path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def characters(include_custom: bool = True) -> list[dict]:
    chars = [dict(c, builtin=True) for c in _read(CHAR_FILE)["characters"]]
    if include_custom and CUSTOM_CHAR_FILE.exists():
        chars += [dict(c, builtin=False) for c in _read(CUSTOM_CHAR_FILE).get("characters", [])]
    for c in chars:
        p = PREVIEW_DIR / "characters" / f"{c['id']}.png"
        c["preview"] = f"/media/assets/previews/characters/{c['id']}.png" if p.exists() else None
        if p.exists():
            c["preview"] += f"?v={int(p.stat().st_mtime)}"
    return chars


def character(char_id: str) -> dict | None:
    for c in characters():
        if c["id"] == char_id:
            return c
    return None


def environments() -> list[dict]:
    envs = _read(ENV_FILE)["environments"]
    for e in envs:
        p = PREVIEW_DIR / "environments" / f"{e['id']}.png"
        e["preview"] = (f"/media/assets/previews/environments/{e['id']}.png?v={int(p.stat().st_mtime)}"
                        if p.exists() else None)
    return envs


def environment(env_id: str) -> dict | None:
    for e in environments():
        if e["id"] == env_id:
            return e
    return None


_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


def save_custom_character(data: dict) -> dict:
    """Create or update a user-designed character based on a species template."""
    base_species = data.get("species", "bunny")
    if base_species not in SPECIES:
        raise ValueError(f"Unknown species '{base_species}'")
    name = str(data.get("name", "")).strip()[:40]
    if not name:
        raise ValueError("Character name is required")
    template = next((c for c in characters(False) if c["species"] == base_species), None)
    colors = dict(template["colors"]) if template else {}
    for key in ("body", "belly", "accent", "detail"):
        val = data.get("colors", {}).get(key)
        if val and _HEX.match(val):
            colors[key] = val
    if base_species in ("girl", "boy"):
        colors["skin"] = colors.get("body", colors.get("skin"))
        colors["outfit"] = colors.get("belly", colors.get("outfit"))
        colors["hair"] = colors.get("accent", colors.get("hair"))
    accessory = data.get("accessory", "none")
    if accessory not in ACCESSORIES:
        accessory = "none"
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "character"
    char_id = data.get("id") or f"custom_{slug}"
    if not char_id.startswith("custom_"):
        raise ValueError("Built-in characters cannot be overwritten; create a custom copy instead")
    entry = dict(template or {})
    entry.update({"id": char_id, "name": name, "species": base_species, "colors": colors,
                  "accessory": accessory})
    for k in ("builtin", "preview"):
        entry.pop(k, None)
    with _lock:
        store = _read(CUSTOM_CHAR_FILE) if CUSTOM_CHAR_FILE.exists() else {"characters": []}
        store["characters"] = [c for c in store["characters"] if c["id"] != char_id] + [entry]
        CUSTOM_CHAR_FILE.write_text(json.dumps(store, indent=2), encoding="utf-8")
    return entry


def delete_custom_character(char_id: str) -> bool:
    if not char_id.startswith("custom_") or not CUSTOM_CHAR_FILE.exists():
        return False
    with _lock:
        store = _read(CUSTOM_CHAR_FILE)
        before = len(store["characters"])
        store["characters"] = [c for c in store["characters"] if c["id"] != char_id]
        CUSTOM_CHAR_FILE.write_text(json.dumps(store, indent=2), encoding="utf-8")
    return len(store["characters"]) < before
