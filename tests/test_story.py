"""Story Creator: writer, durations, plots, editor text round-trip, safety."""
import pytest

from app.content import safety, story_engine as SE

IDEA = "A little rabbit gets lost in the forest and meets different animals who help him find his way home."


@pytest.mark.parametrize("minutes", SE.DURATIONS)
def test_every_duration_fits(minutes):
    st = SE.generate_story({"idea": IDEA, "duration_minutes": minutes, "seed": 7})
    target = minutes * 60
    assert 0.85 * target <= st["estimated_seconds"] <= 1.2 * target + 10, st["estimated_seconds"]
    assert st["scenes"][0]["beat"] == "opening" and st["scenes"][-1]["beat"] == "ending"
    assert safety.check_text(SE.story_to_text(st))["ok"]
    for s in st["scenes"]:
        assert s["lines"] and s["environment"]
        for l in s["lines"]:
            assert l["speaker"] == "narrator" or l["speaker"] in {c["id"] for c in st["cast"]}
            assert "{" not in l["text"], l["text"]


def test_ten_minute_story_is_a_journey():
    st = SE.generate_story({"idea": IDEA, "duration_minutes": 10, "seed": 7})
    assert len(st["scenes"]) >= 35
    assert len(st["environments"]) >= 4
    assert len(st["cast"]) >= 5
    dialogue = [l for s in st["scenes"] for l in s["lines"] if l["speaker"] != "narrator"]
    assert len(dialogue) >= 60


@pytest.mark.parametrize("idea,plot", [
    (IDEA, "lost_home"), ("a puppy who lost his ball", "lost_item"), ("a shy kitten wants a friend", "new_friend"),
    ("a bear is scared of the dark", "brave_night"), ("a duck who would not share", "sharing"),
    ("a birthday surprise for panda", "surprise"), ("a frog explores the jungle", "explorer")])
def test_plot_detection(idea, plot):
    assert SE.detect_plot(idea) == plot


def test_hero_name_and_pronoun():
    st = SE.generate_story({"idea": IDEA, "duration_minutes": 1, "seed": 1})
    assert st["cast"][0]["id"] == "bunny" and st["cast"][0]["pronoun"] == "he"
    st2 = SE.generate_story({"idea": "a kitten named Mimi explores the castle", "duration_minutes": 1, "seed": 1})
    assert st2["cast"][0]["name"] == "Mimi"


def test_editor_round_trip_and_edits():
    st = SE.generate_story({"idea": IDEA, "duration_minutes": 3, "seed": 2})
    text = SE.story_to_text(st)
    back = SE.text_to_story(text, st)
    assert [len(s["lines"]) for s in back["scenes"]] == [len(s["lines"]) for s in st["scenes"]]
    hero = st["cast"][0]["name"].upper()
    edited = text.replace("## Scene 2", f"## Scene 2b | Extra | place: castle | mood: happy\nNARRATOR: A brand new scene!\n{hero} (surprised) [jump]: Wow!\n\n## Scene 2", 1)
    back = SE.text_to_story(edited, st)
    assert len(back["scenes"]) == len(st["scenes"]) + 1
    new = back["scenes"][1]
    assert new["environment"] == "castle" and new["lines"][1]["action"] == "jump" and new["lines"][1]["emotion"] == "surprised"
