"""Lyrics engine, storyboard, timeline and content safety."""
import re

import pytest

from app.content import lyrics as L
from app.content import rhyme_engine as R
from app.content import safety, storyboard as SB, timeline as TL

TOPICS = [
    ("a happy bunny hopping in the garden", "nursery_rhyme"), ("counting ducks", "counting"),
    ("ABC letters A to F with a monkey", "alphabet"), ("learning colors", "colors"), ("shapes", "shapes"),
    ("good morning wake up", "good_morning"), ("bedtime for a sleepy panda", "bedtime"),
    ("brush your teeth", "good_habits"), ("dance and wiggle", "dance"), ("story adventure", "story"),
    ("animals at the zoo", "animal"),
]


@pytest.mark.parametrize("topic,category", TOPICS)
def test_generate_every_category(topic, category):
    ly = R.generate_lyrics({"topic": topic, "duration": 60, "seed": 11})
    assert ly["category"] == category
    lines = L.all_lines(ly)
    assert 6 <= len(lines) <= 20
    assert ly["sections"][-1]["type"] == "chorus"
    text = L.lyrics_to_text(ly)
    assert safety.check_text(text)["ok"], text
    assert "{" not in text, "unfilled template slot"


def test_chorus_repeats_identically():
    ly = R.generate_lyrics({"topic": "a happy bunny", "duration": 90, "seed": 3})
    choruses = [s["lines"] for s in ly["sections"] if s["type"] == "chorus"]
    assert len(choruses) >= 2 and all(c == choruses[0] for c in choruses)


def test_seed_is_deterministic_and_varies():
    a = R.generate_lyrics({"topic": "frog in the forest", "seed": 1})
    b = R.generate_lyrics({"topic": "frog in the forest", "seed": 1})
    c = R.generate_lyrics({"topic": "frog in the forest", "seed": 99})
    assert a["sections"] == b["sections"]
    assert a["characters"] == ["frog"] and a["environment"] == "forest"
    assert a["sections"] != c["sections"] or a["title"] != c["title"]


def test_duration_scales_song_length():
    short = len(L.all_lines(R.generate_lyrics({"topic": "bunny", "duration": 30, "seed": 2})))
    long = len(L.all_lines(R.generate_lyrics({"topic": "bunny", "duration": 180, "seed": 2})))
    assert long > short * 2


def test_text_round_trip():
    ly = R.generate_lyrics({"topic": "puppy at the beach", "seed": 5})
    back = L.text_to_lyrics(L.lyrics_to_text(ly), ly["title"])
    assert back["sections"] == [{"type": s["type"], "lines": s["lines"]} for s in ly["sections"]]


def test_text_without_headers():
    ly = L.text_to_lyrics("Line one here\nLine two here\n\nThird line\nFourth line")
    assert [len(s["lines"]) for s in ly["sections"]] == [2, 2]


def test_safety_blocks_unsafe_and_protected():
    assert not safety.check_text("the monster with a gun")["ok"]
    assert not safety.check_text("Peppa and Mickey dance")["ok"]
    assert safety.check_text("Hello little bunny, hop hop hop")["ok"]
    assert safety.check_text("twinkle twinkle little star how I wonder")["warnings"]


def test_timeline_and_storyboard_sync():
    s = {"topic": "a happy bunny hopping in the garden", "duration": 45, "seed": 4}
    ly = R.generate_lyrics(s)
    tl = TL.compute_timeline(ly, "playful")
    sb = SB.apply_timeline(SB.build_storyboard(ly, s), tl)
    scenes = sb["scenes"]
    assert scenes[0]["kind"] == "intro" and scenes[-1]["kind"] == "outro"
    # scenes tile the timeline exactly, with no gaps or overlaps
    t = 0.0
    for sc in scenes:
        assert abs(sc["start"] - t) < 1e-3
        t = sc["start"] + sc["duration"]
    assert abs(t - tl["total"]) < 1e-3
    # every line is a whole number of bars and starts on a bar line
    for ln in tl["lines"]:
        assert ln["bars"] % 2 == 0
        assert abs((ln["start"] / tl["bar_seconds"]) - round(ln["start"] / tl["bar_seconds"])) < 1e-3
    assert not SB.validate_storyboard(sb, len(L.all_lines(ly)))


def test_long_speech_slows_tempo_or_adds_bars():
    ly = R.generate_lyrics({"topic": "bunny", "seed": 1})
    n = len(L.all_lines(ly))
    tl = TL.compute_timeline(ly, "playful", [6.0] * n)
    for ln in tl["lines"]:
        assert ln["end"] - ln["start"] >= 6.0


def test_counting_overlays():
    s = {"topic": "counting ducks", "duration": 45, "seed": 2}
    ly = R.generate_lyrics(s)
    sb = SB.apply_timeline(SB.build_storyboard(ly, s), TL.compute_timeline(ly, "playful"))
    texts = [o["text"] for sc in sb["scenes"] for o in sc["overlays"]]
    assert "1" in texts and "2" in texts
    for sc in sb["scenes"]:
        for o in sc["overlays"]:
            assert 0 <= o["start"] < sc["duration"]


@pytest.mark.parametrize("topic", ["a happy bunny", "counting ducks", "dance party in space", "bedtime panda"])
def test_camera_variety(topic):
    s = {"topic": topic, "duration": 120, "seed": 3}
    sb = SB.build_storyboard(R.generate_lyrics(s), s)
    cams = [(sc["camera"]["shot"], sc["camera"]["move"]) for sc in sb["scenes"]]
    for a, b in zip(cams, cams[1:]):
        assert a != b
    shots = [c[0] for c in cams]
    for a, b, c in zip(shots, shots[1:], shots[2:]):
        assert not (a == b == c)
    assert len(set(shots)) >= 3


def test_new_environments_detected():
    for topic, env in [("a walk through the village", "village"), ("first day at school", "school"),
                       ("climbing the mountain", "mountains"), ("the princess and the castle", "castle"),
                       ("building a snowman in winter", "snow"), ("sailing a boat to the lighthouse", "ocean")]:
        assert R.analyze_topic({"topic": topic})["environment"] == env, topic


def test_no_closeups_while_jumping():
    for seed in range(6):
        s = {"topic": "jump jump jump little frog", "duration": 90, "seed": seed}
        sb = SB.build_storyboard(R.generate_lyrics(s), s)
        for sc in sb["scenes"]:
            if any(c["action"] in ("jump", "cheer") for c in sc["characters"]):
                assert sc["camera"]["shot"] != "close"
