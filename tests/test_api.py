"""Dashboard API: launch, create/save/reload projects, lyrics, storyboard (TESTS 1-4, 12)."""
import pytest
from fastapi.testclient import TestClient

from app.server import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_dashboard_launches(client):
    r = client.get("/")
    assert r.status_code == 200 and "GENERATOR" in r.text
    for asset in ("/static/js/app.js", "/static/css/app.css", "/static/js/views/create.js"):
        assert client.get(asset).status_code == 200
    st = client.get("/api/status").json()
    assert st["tools"]["blender"] and st["tools"]["ffmpeg"]
    assert client.get("/api/options").json()["templates"]


def test_library(client):
    chars = client.get("/api/library/characters").json()
    assert {c["id"] for c in chars} >= {"bunny", "teddy", "cat", "dog", "duck", "elephant", "monkey", "lion",
                                        "giraffe", "frog", "panda", "girl", "boy"}
    envs = {e["id"] for e in client.get("/api/library/environments").json()}
    assert envs >= {"forest", "garden", "farm", "underwater", "playground", "bedroom", "candy", "jungle", "space", "beach",
                    "village", "school", "mountains", "castle", "snow", "ocean"}


def test_project_lifecycle(client):
    r = client.post("/api/projects", json={"settings": {"topic": "a frog in the jungle", "duration": 30}})
    assert r.status_code == 200
    pid = r.json()["id"]
    try:
        ly = client.post(f"/api/projects/{pid}/lyrics", json={}).json()
        assert ly["safety"]["ok"] and "[Chorus]" in ly["text"]
        sb = client.post(f"/api/projects/{pid}/storyboard", json={}).json()["storyboard"]
        assert len(sb["scenes"]) >= 4
        # edit lyrics + a scene, save, reload
        edited = ly["text"].replace("[Chorus]", "[Chorus]\nHop along, my froggy friend,", 1)
        client.put(f"/api/projects/{pid}", json={"lyrics_text": edited})
        client.post(f"/api/projects/{pid}/storyboard", json={})
        p = client.get(f"/api/projects/{pid}").json()
        p["storyboard"]["scenes"][1]["characters"][0]["action"] = "clap"
        r = client.put(f"/api/projects/{pid}", json={"storyboard": p["storyboard"], "settings": {"aspect": "9:16"}})
        assert r.status_code == 200, r.text
        again = client.get(f"/api/projects/{pid}").json()
        assert "Hop along, my froggy friend," in again["lyrics_text"]
        assert again["storyboard"]["scenes"][1]["characters"][0]["action"] == "clap"
        assert again["settings"]["aspect"] == "9:16"
        assert any(x["id"] == pid for x in client.get("/api/projects").json())
    finally:
        client.delete(f"/api/projects/{pid}")
    assert client.get(f"/api/projects/{pid}").status_code == 404


def test_unsafe_input_rejected(client):
    r = client.post("/api/projects", json={"settings": {"topic": "Peppa pig with a gun"}})
    assert r.status_code == 400


def test_invalid_storyboard_rejected(client):
    pid = client.post("/api/projects", json={"settings": {"topic": "bunny"}}).json()["id"]
    try:
        client.post(f"/api/projects/{pid}/storyboard", json={})
        sb = client.get(f"/api/projects/{pid}").json()["storyboard"]
        sb["scenes"][1]["characters"][0]["action"] = "fly_to_moon"
        assert client.put(f"/api/projects/{pid}", json={"storyboard": sb}).status_code == 400
    finally:
        client.delete(f"/api/projects/{pid}")


def test_storage_and_jobs(client):
    assert client.get("/api/storage").json()["disk_total"] > 0
    assert isinstance(client.get("/api/jobs").json(), list)
    assert client.get("/api/audio/sfx").json()
