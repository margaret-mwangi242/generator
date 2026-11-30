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


def _timed(minutes=1, seed=3):
    from app.content import story_timeline as ST, story_director as SD
    st = SE.generate_story({"idea": IDEA, "duration_minutes": minutes, "seed": seed})
    tl = ST.compute_story_timeline(st)
    by = {}
    for ln in tl["lines"]:
        by.setdefault(ln["scene_index"], []).append(ln)
    return st, tl, [SD.direct_scene(sc, tl["scenes"][i], by.get(i, []), st["cast"]) for i, sc in enumerate(st["scenes"])]


def test_timeline_is_continuous():
    st, tl, _ = _timed(3)
    t = tl["title_end"]
    for sc in tl["scenes"]:
        assert abs(sc["start"] - t) < 1e-3
        t = sc["end"]
    assert tl["total"] > t
    starts = [l["start"] for l in tl["lines"]]
    assert starts == sorted(starts)


def test_director_acts_and_cuts():
    st, tl, directed = _timed(3)
    hero = st["cast"][0]["id"]
    enters = talks = looks = 0
    for sc, d in zip(st["scenes"], directed):
        assert d["cast_ids"][0] == hero
        assert d["shots"][0]["start"] == 0.0 and d["shots"][0]["shot"] == "wide"
        for a, b in zip(d["shots"], d["shots"][1:]):
            assert abs(a["end"] - b["start"]) < 1e-6 and b["end"] - b["start"] >= 1.0
        for cid, segs in d["segments"].items():
            assert segs[0]["start"] == 0.0
            enters += sum(1 for s in segs if s["action"] == "enter")
            talks += sum(1 for s in segs if s["action"] == "talk")
            looks += sum(1 for s in segs if s.get("look"))
        # only characters who speak get lip-sync
        speakers = {l["speaker"] for l in sc["lines"]}
        for cid, sp in d["speech"].items():
            assert (len(sp) > 0) == (cid in speakers)
    assert enters >= 1 and talks >= 3 and looks >= 5


def test_story_api_flow():
    from fastapi.testclient import TestClient
    from app.server import app
    with TestClient(app) as c:
        p = c.post("/api/projects", json={"settings": {"topic": IDEA, "mode": "story", "story_minutes": 2}}).json()
        try:
            r = c.post(f"/api/projects/{p['id']}/story", json={}).json()
            assert r["story"]["scenes"] and "narrator" in r["voice_labels"]
            assert all("pitch" in v for v in r["voice_labels"].values())
            text = r["text"].replace("NARRATOR", "NARRATOR", 1)
            hero = r["story"]["cast"][0]["name"].upper()
            text = text.replace("## Scene 2", f"## Scene 2 | Added | place: snow | mood: calm\nNARRATOR: Snow began to fall.\n{hero} (surprised) [look_around]: Snow!\n\n## Scene 3", 1)
            r2 = c.put(f"/api/projects/{p['id']}/story", json={"text": text}).json()
            assert any(s["environment"] == "snow" for s in r2["story"]["scenes"])
            again = c.get(f"/api/projects/{p['id']}").json()
            assert again["mode"] == "story" and any(s["environment"] == "snow" for s in again["story"]["scenes"])
            r3 = c.post(f"/api/projects/{p['id']}/story/scenes/2/regenerate").json()
            assert len(r3["story"]["scenes"]) == len(r2["story"]["scenes"])
            est = c.get(f"/api/projects/{p['id']}/estimate").json()
            assert est["draft"]["render_minutes"] > 0 and est["hd"]["render_minutes"] > est["draft"]["render_minutes"]
            bad = c.put(f"/api/projects/{p['id']}/story", json={"text": text.replace("[look_around]", "[fly]")})
            assert bad.status_code == 400 and "unknown action" in bad.json()["detail"]   # clear error, nothing saved
        finally:
            c.delete(f"/api/projects/{p['id']}")


def test_hero_pronoun_and_title_follow_the_character():
    import random
    from app.content import story_engine as SE
    # a girl hero stays "she" even when the idea mentions a boy's "his"
    cast = SE.build_cast({"idea": "a little girl gets lost. Milo hops by and he helps; his ears twitch",
                          "characters": ["girl"]}, random.Random(1))
    assert cast[0]["pronoun"] == "she"
    for seed in range(12):
        t = SE._title("lost_home", cast[0], random.Random(seed))
        assert "Little Little" not in t and " His " not in t
    # an animal hero takes the majority pronoun of the idea
    c2 = SE.build_cast({"idea": "a little rabbit lost his way, he was sad", "characters": ["bunny"]}, random.Random(1))
    assert c2[0]["pronoun"] == "he"
