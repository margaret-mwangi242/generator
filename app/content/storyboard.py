"""Converts lyrics into an editable storyboard of scenes.

A scene covers a range of lyric lines (usually two). Its duration is never stored
by hand: apply_timeline() derives start/duration from the musical timeline, so a
storyboard stays valid when lyrics timing changes.
"""
from __future__ import annotations

import random
import re

from app.core import library
from . import rhyme_engine
from .lyrics import all_lines

ACTION_KEYWORDS = [
    ("sleep", ["sleep", "goodnight", "dream", "dreams", "yawn", "hush", "close your eyes", "snuggle", "bed"]),
    ("jump", ["jump", "jumping", "hop", "hopping", "leap", "bounce", "bouncing", "high", "skip"]),
    ("clap", ["clap", "clapping", "hands"]),
    ("wave", ["wave", "waved", "hello", "goodbye", "bye", "hi", "good morning"]),
    ("run", ["run", "running", "race", "zoom", "fast", "rolled far"]),
    ("turn", ["spin", "spinning", "turn", "around", "round", "twirl", "roll", "rolling"]),
    ("look_around", ["look", "looked", "see", "find", "where", "listen", "hear", "what does"]),
    ("dance", ["dance", "dancing", "wiggle", "shake", "move", "music", "la la", "sing", "song", "stomp", "beat"]),
    ("walk", ["walk", "walking", "march", "went", "along", "way", "waddle", "skipped"]),
    ("sit", ["sit", "sitting", "rest", "reading", "eat", "breakfast"]),
]
PROP_KEYWORDS = [
    ("butterflies", ["butterfly", "butterflies", "fluttered"]), ("balloons", ["balloon", "balloons"]),
    ("ball", ["ball"]), ("flowers", ["flower", "flowers", "rose", "bloom"]),
    ("stars", ["star", "stars", "starry", "sparkling"]), ("bubbles", ["bubble", "bubbles", "soap"]),
    ("rainbow", ["rainbow"]), ("apples", ["apple", "veggies", "breakfast", "food", "yummy", "lunch"]),
    ("music_notes", ["sing", "song", "music", "la la", "tune", "rhyme"]),
    ("hearts", ["heart", "love", "hug", "kind", "caring", "please"]),
    ("blocks", ["toy", "toys", "blocks", "tidy"]), ("fish", ["fish", "fishy", "swim", "swimming"]),
    ("moon", ["moon", "night"]), ("toothbrush", ["teeth", "brush"]), ("clouds", ["cloud", "clouds"]),
]
EXPRESSION_FOR_ACTION = {"jump": "excited", "dance": "excited", "sleep": "sleepy", "clap": "excited",
                         "look_around": "surprised", "wave": "happy"}
ACTION_TEXT = {"idle": "smiles happily", "walk": "walks along", "run": "runs around", "dance": "dances",
               "jump": "jumps up and down", "wave": "waves hello", "clap": "claps along",
               "turn": "spins around", "sit": "sits down", "look_around": "looks around",
               "sleep": "falls asleep"}
SHOTS_VERSE = ["medium", "close", "medium", "low", "high"]
MOVES = ["dolly_in", "pan_right", "orbit", "crane_up", "dolly_out", "pan_left"]
TRANSITIONS_IN = ["fade", "dissolve", "smoothleft", "fade", "wipeleft"]
TRANSITIONS_SECTION = ["circleopen", "radial", "slideleft", "circleclose"]
SHAPE_WORDS = ["circle", "square", "triangle", "star", "heart", "rectangle", "oval"]


def _has(text: str, kw: str) -> bool:
    return re.search(r"\b" + re.escape(kw) + r"\b", text) is not None


def _detect_action(text: str) -> str | None:
    low = text.lower()
    for action, kws in ACTION_KEYWORDS:
        if any(_has(low, k) for k in kws):
            return action
    return None


def _detect_props(text: str) -> list[str]:
    low = text.lower()
    return [p for p, kws in PROP_KEYWORDS if any(_has(low, k) for k in kws)]


def _overlays(lines: list[dict], category: str, env_id: str, first_line_index: int) -> list[dict]:
    """Educational overlays (numbers, letters, colours, shapes) timed to their line."""
    out = []
    count_prop = {"underwater": "fish", "space": "stars", "garden": "flowers"}.get(env_id, "balloons")
    for k, l in enumerate(lines):
        if l["section"] == "chorus":
            continue
        low = l["text"].lower()
        item = None
        if category in ("counting", "educational"):
            for w, n in rhyme_engine.NUMBER_WORDS.items():
                if re.match(rf"^{w}\b", low):
                    item = {"text": str(n), "props": {"type": count_prop, "count": n}}
                    break
        if item is None and category in ("alphabet", "educational"):
            m = re.match(r"^([A-Z]) is for (\w+)", l["text"])
            if m:
                item = {"text": f"{m.group(1)}{m.group(1).lower()}", "caption": m.group(2)}
        if item is None and category in ("colors", "educational"):
            for cname, (hexv, _) in rhyme_engine.COLORS.items():
                if low.startswith(cname):
                    item = {"text": cname.upper(), "color": hexv, "props": {"type": "balloons", "count": 3, "color": hexv}}
                    break
        if item is None and category in ("shapes", "educational"):
            for s in SHAPE_WORDS:
                if _has(low, s):
                    item = {"text": s.upper(), "props": {"type": "shapes", "shape": s, "count": 1}}
                    break
        if item and not (out and out[-1]["text"] == item["text"]):
            item["line"] = first_line_index + k
            out.append(item)
    return out


def build_storyboard(lyrics: dict, settings: dict) -> dict:
    analysis = rhyme_engine.analyze_topic(settings)
    category = lyrics.get("category") or analysis["category"]
    chars = settings.get("characters") or lyrics.get("characters") or analysis["characters"]
    chars = [c for c in chars if library.character(c)] or ["bunny"]
    env_id = settings.get("environment")
    if not env_id or env_id == "auto" or not library.environment(env_id):
        env_id = lyrics.get("environment") or analysis["environment"]
    env = library.environment(env_id)
    rng = random.Random(settings.get("seed") or 7)
    lines = all_lines(lyrics)
    lead = library.character(chars[0])
    lead_name = lead["name"]
    scenes: list[dict] = []

    def char_entries(action: str, expression: str, who: list[str]) -> list[dict]:
        return [{"id": cid, "action": action, "expression": expression} for cid in who]

    # Intro
    scenes.append({
        "kind": "intro", "line_start": None, "line_end": None, "text": lyrics.get("title", ""),
        "characters": char_entries("wave", "happy", chars),
        "environment": env_id, "camera": {"shot": "wide", "move": "dolly_in"}, "transition": "fade",
        "props": [{"type": "music_notes"}], "overlays": [], "title_card": True,
        "description": f"Title card: '{lyrics.get('title', '')}'. {lead_name} waves hello in the {env['name']}.",
    })
    # Group lines: two per scene, never crossing a section boundary
    groups: list[list[dict]] = []
    for l in lines:
        if groups and groups[-1][0]["section_index"] == l["section_index"] and len(groups[-1]) < 2:
            groups[-1].append(l)
        else:
            groups.append([l])
    shot_i = move_i = 0
    prev_action = None
    for gi, grp in enumerate(groups):
        text = " ".join(g["text"] for g in grp)
        section = grp[0]["section"]
        first_index = lines.index(grp[0])
        action = _detect_action(text)
        if category == "bedtime" and action not in ("sleep", "wave", None):
            action = "sit" if rng.random() < 0.5 else action
        if action is None:
            default = {"bedtime": "sit", "dance": "dance", "good_morning": "wave", "good_habits": "clap"}
            action = ("sleep" if category == "bedtime" else "dance") if section == "chorus" else \
                default.get(category, lead.get("signature_action") or "idle")
        if action == prev_action and section != "chorus" and action not in ("sleep",):
            action = rng.choice([a for a in ("dance", "jump", "wave", "clap", "turn", "look_around") if a != action])
        prev_action = action
        expression = EXPRESSION_FOR_ACTION.get(action, "happy")
        if "love" in text.lower() or "hug" in text.lower():
            expression = "love"
        # who appears
        who = list(chars)
        if category == "animal":
            named = [c["id"] for c in library.characters() if c["name"].split()[0].lower() in text.lower()]
            who = named[:1] + [c for c in chars if c not in named][:1] if named else who
        elif section != "chorus" and len(chars) > 2 and rng.random() < 0.4:
            who = chars[:2]
        if section == "chorus":
            shot, move = "wide", ("orbit" if gi % 2 == 0 else "crane_up")
        else:
            shot = SHOTS_VERSE[shot_i % len(SHOTS_VERSE)]
            shot_i += 1
            move = MOVES[move_i % len(MOVES)]
            move_i += 1
            if action in ("walk", "run"):
                move = "follow"
                shot = "medium" if shot == "close" else shot
            if shot == "close" and move in ("orbit", "crane_up"):
                move = "dolly_in"
        new_section = gi == 0 or groups[gi - 1][0]["section_index"] != grp[0]["section_index"]
        transition = (TRANSITIONS_SECTION[gi % len(TRANSITIONS_SECTION)] if new_section
                      else TRANSITIONS_IN[gi % len(TRANSITIONS_IN)])
        props = [{"type": p} for p in _detect_props(text)][:3]
        overlays = _overlays(grp, category, env_id, first_index)
        names = " and ".join(library.character(c)["name"] for c in who[:2]) + (" and friends" if len(who) > 2 else "")
        verb = ACTION_TEXT.get(action, action)
        if len(who) > 1:
            verb = {"walks along": "walk along", "runs around": "run around", "dances": "dance",
                    "jumps up and down": "jump up and down", "waves hello": "wave hello", "claps along": "clap along",
                    "spins around": "spin around", "sits down": "sit down", "looks around": "look around",
                    "falls asleep": "fall asleep", "smiles happily": "smile happily"}.get(verb, verb)
        desc = f"{names} {verb} in the {env['name']}."
        if props:
            desc += " With " + ", ".join(p["type"].replace("_", " ") for p in props) + "."
        scenes.append({
            "kind": "lyrics", "line_start": first_index, "line_end": first_index + len(grp) - 1,
            "text": "\n".join(g["text"] for g in grp), "section": section,
            "characters": char_entries(action, expression, who),
            "environment": env_id, "camera": {"shot": shot, "move": move}, "transition": transition,
            "props": props, "overlays": overlays, "title_card": False, "description": desc,
        })
    # Outro
    scenes.append({
        "kind": "outro", "line_start": None, "line_end": None, "text": "Bye-bye!",
        "characters": char_entries("wave", "happy", chars), "environment": env_id,
        "camera": {"shot": "wide", "move": "dolly_out"}, "transition": "fadewhite",
        "props": [{"type": "hearts"}], "overlays": [], "title_card": False, "end_card": True,
        "description": f"{lead_name} and friends wave goodbye.",
    })
    diversify_cameras(scenes)
    for i, s in enumerate(scenes):
        s["index"] = i + 1
        s["id"] = f"scene_{i + 1:02d}"
    return {"category": category, "characters": chars, "environment": env_id, "scenes": scenes}


SHOT_CYCLE = ["medium", "close", "wide", "low", "high"]
MOVE_CYCLE = ["dolly_in", "pan_right", "orbit", "crane_up", "pan_left", "dolly_out", "static"]


def diversify_cameras(scenes: list[dict]) -> list[dict]:
    """Camera direction rules: never repeat the previous scene's shot AND movement, never use
    the same shot type three times running, and keep 'follow' only for walking/running."""
    prev, prev2 = None, None
    for i, sc in enumerate(scenes):
        cam = sc.setdefault("camera", {"shot": "medium", "move": "static"})
        if cam.get("locked"):
            prev2, prev = prev, (cam["shot"], cam["move"])
            continue
        moving = any(c.get("action") in ("walk", "run", "enter") for c in sc.get("characters", []))
        if cam.get("move") == "follow" and not moving:
            cam["move"] = "dolly_in"
        k = 0
        while prev and ((cam["shot"], cam["move"]) == prev or (prev2 and cam["shot"] == prev[0] == prev2[0])):
            if cam["shot"] == prev[0]:
                cam["shot"] = SHOT_CYCLE[(SHOT_CYCLE.index(cam["shot"]) + 1 + k) % len(SHOT_CYCLE)]                     if cam["shot"] in SHOT_CYCLE else "medium"
            else:
                cam["move"] = MOVE_CYCLE[(i + k) % len(MOVE_CYCLE)]
            k += 1
            if k > 12:
                break
        if cam["shot"] == "close" and cam["move"] in ("orbit", "crane_up"):
            cam["move"] = "dolly_in"
        # characters leap out of a close-up frame - use a medium shot for jumping/cheering
        if cam["shot"] == "close" and any(c.get("action") in ("jump", "cheer") for c in sc.get("characters", [])):
            cam["shot"] = "medium" if (prev and prev[0] != "medium") else "wide"
        prev2, prev = prev, (cam["shot"], cam["move"])
    return scenes


def apply_timeline(storyboard: dict, timeline: dict, transition_seconds: float = 0.5) -> dict:
    """Fill start/duration of every scene from the musical timeline."""
    tl_lines = timeline["lines"]
    for s in storyboard["scenes"]:
        if s["kind"] == "intro":
            start, end = 0.0, timeline["intro_end"]
        elif s["kind"] == "outro":
            start, end = timeline["outro_start"], timeline["total"]
        else:
            ls = max(0, min(s["line_start"], len(tl_lines) - 1))
            le = max(ls, min(s["line_end"], len(tl_lines) - 1))
            start, end = tl_lines[ls]["start"], tl_lines[le]["end"]
            s["speech"] = []
            for i in range(ls, le + 1):
                ln = tl_lines[i]
                v0 = ln["start"] - start + ln.get("voice_offset", 0.05)   # spoken narration starts 50 ms after the downbeat
                seg = {"start": round(v0, 4), "end": round(v0 + ln["speech"], 4), "syllables": ln["syllables"]}
                if ln.get("visemes"):
                    seg["visemes"] = [{"t": round(v0 + v["t"], 3), "d": v["d"], "v": v["v"]} for v in ln["visemes"]]
                s["speech"].append(seg)
            ovs = s.get("overlays", [])
            for ov in ovs:
                li = min(max(ov.get("line", ls), ls), le)
                ov["start"] = round(tl_lines[li]["start"] - start, 4)
            for k, ov in enumerate(ovs):
                # each overlay stays until the next one appears (or the scene ends)
                ov["end"] = ovs[k + 1]["start"] if k + 1 < len(ovs) else round(end - start, 4)
        s["start"] = round(start, 4)
        s["duration"] = round(end - start, 4)
        s["transition_seconds"] = 0.0 if s.get("transition") == "cut" else transition_seconds
    storyboard["total"] = timeline["total"]
    storyboard["bpm"] = timeline["bpm"]
    return storyboard


def validate_storyboard(storyboard: dict, n_lines: int) -> list[str]:
    errors = []
    scenes = storyboard.get("scenes", [])
    if not scenes:
        errors.append("Storyboard has no scenes")
    for s in scenes:
        if s.get("kind") == "lyrics":
            if s.get("line_start") is None or s["line_start"] >= n_lines:
                errors.append(f"{s.get('id')}: line range is outside the lyrics - rebuild the storyboard")
        if not library.environment(s.get("environment", "")):
            errors.append(f"{s.get('id')}: unknown environment '{s.get('environment')}'")
        for c in s.get("characters", []):
            if not library.character(c.get("id", "")):
                errors.append(f"{s.get('id')}: unknown character '{c.get('id')}'")
            if c.get("action") not in library.ACTIONS:
                errors.append(f"{s.get('id')}: unknown action '{c.get('action')}'")
    return errors
