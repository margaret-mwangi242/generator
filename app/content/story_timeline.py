"""Story timing: lays narration and dialogue end-to-end from measured speech.

Unlike songs there is no bar grid: a story breathes naturally. Each scene gets a short
lead-in (establishing the shot), its lines with small pauses (longer when the speaker
changes), and a lead-out so the last reaction can play before the transition.
"""
from __future__ import annotations

from .story_engine import SPEECH_CALIBRATION, all_story_lines
from .lyrics import count_syllables

TITLE_SECONDS = 5.0
END_SECONDS = 5.0
LEAD_IN = 0.9
LEAD_OUT = 0.9
GAP_SAME = 0.35
GAP_CHANGE = 0.6


def estimate(text: str) -> float:
    return (0.5 + count_syllables(text) * 0.21) * SPEECH_CALIBRATION


def compute_story_timeline(story: dict, speech: list[dict] | None = None) -> dict:
    """speech: per line {'duration','words','visemes'} from the speech engine, or None to estimate."""
    lines = all_story_lines(story)
    out_lines, scenes = [], []
    t = TITLE_SECONDS
    li = 0
    for si, sc in enumerate(story["scenes"]):
        s0 = t
        t += LEAD_IN
        prev = None
        for k, l in enumerate(sc["lines"]):
            det = speech[li] if speech and li < len(speech) else None
            dur = det["duration"] if det else estimate(l["text"])
            if prev is not None:
                t += GAP_SAME if prev == l["speaker"] else GAP_CHANGE
            out_lines.append({"index": li, "scene_index": si, "speaker": l["speaker"], "text": l["text"],
                              "emotion": l.get("emotion", "happy"), "action": l.get("action", ""),
                              "start": round(t, 4), "end": round(t + dur, 4), "speech": round(dur, 3),
                              "syllables": count_syllables(l["text"]), "voice_offset": 0.0,
                              "words": (det or {}).get("words", []), "visemes": (det or {}).get("visemes", [])})
            t += dur
            prev = l["speaker"]
            li += 1
        t += LEAD_OUT
        scenes.append({"index": si, "start": round(s0, 4), "end": round(t, 4), "duration": round(t - s0, 4),
                       "mood": sc.get("mood", "happy")})
    total = t + END_SECONDS
    return {"mode": "story", "lines": out_lines, "scenes": scenes, "title_end": TITLE_SECONDS,
            "end_start": round(t, 4), "total": round(total, 4), "estimated": speech is None,
            # songs use bars; stories use a calm reference tempo for gentle character motion
            "bpm": 96, "beats_per_bar": 4}
