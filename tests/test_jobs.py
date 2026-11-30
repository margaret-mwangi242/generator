"""Job history: two GENERATOR processes (dashboard + a script) must not erase each other's records."""
import json
import threading

from app.core import jobs as J


def test_two_managers_share_history_without_clobbering(tmp_path, monkeypatch):
    monkeypatch.setattr(J, "INDEX", tmp_path / "jobs.json")
    a, b = J.JobManager(), J.JobManager()
    done = threading.Event()
    ja = a.submit(J.Job("generate", "song A", {}, None, [("work", "Work", 1.0)]), lambda job: {"ok": 1}, heavy=False)
    jb = b.submit(J.Job("generate", "song B", {}, None, [("work", "Work", 1.0)]), lambda job: done.wait(5) and {"ok": 2}, heavy=False)
    for _ in range(200):
        if ja.status == "succeeded":
            break
        threading.Event().wait(0.02)
    done.set()
    for _ in range(200):
        if jb.status == "succeeded":
            break
        threading.Event().wait(0.02)
    want = {ja.id: "succeeded", jb.id: "succeeded"}
    for _ in range(200):                       # the final record is written just after the status flips
        disk = {h["id"]: h["status"] for h in json.loads((tmp_path / "jobs.json").read_text())}
        if disk == want:
            break
        threading.Event().wait(0.02)
    assert disk == {ja.id: "succeeded", jb.id: "succeeded"}
