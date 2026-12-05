"""Heavy-work lock record writing (regression for the stale configuration/heavy_lock.22704.29524.tmp of 2026-12-02):
brief file contention, timeout + cleanup, concurrent writers and concurrent acquisition. Private test lock only."""
import importlib
import os
import threading
import time
import uuid

import pytest


@pytest.fixture
def H(monkeypatch):
    monkeypatch.setenv("GENERATOR_HEAVYLOCK_TAG", "hr" + uuid.uuid4().hex[:10])
    from app.core import heavylock
    importlib.reload(heavylock)
    yield heavylock
    heavylock.INFO.unlink(missing_ok=True)
    monkeypatch.delenv("GENERATOR_HEAVYLOCK_TAG")
    importlib.reload(heavylock)


def _own_temps(H):
    return sorted(p.name for p in H.INFO.parent.glob(f"{H.INFO.stem}.*.tmp"))


def _hold_open(path, seconds, ready):
    """Another process briefly reading the record: an open handle makes Windows refuse to replace the file."""
    with open(path, "rb"):
        ready.set()
        time.sleep(seconds)


def _stale_record(H):
    H.INFO.write_text('{"pid": 4, "ctime": 1, "kind": "crashed", "children": []}')   # a holder that no longer exists


def test_brief_contention_is_waited_out(H):
    _stale_record(H)
    ready = threading.Event()
    t = threading.Thread(target=_hold_open, args=(H.INFO, 0.8, ready))
    t.start()
    ready.wait(5)
    t0 = time.monotonic()
    rec = H.acquire("test", title="contention")
    try:
        assert time.monotonic() - t0 >= 0.5, "had to wait for the reader to let go"
        assert H.read_info()["pid"] == H.MY_PID and rec["previous_abandoned"]
        assert _own_temps(H) == [], "no temporary file left behind"
    finally:
        H.release()
        t.join()
    assert not H.INFO.exists()


def test_timeout_cleans_up_own_temp_and_releases_the_slot(H, monkeypatch):
    monkeypatch.setattr(H, "WRITE_RETRY_S", 0.5)
    other = H.INFO.with_name(f"{H.INFO.stem}.99999.12345.tmp")          # another process's temporary file
    other.write_text("not ours")
    _stale_record(H)
    before = H.INFO.read_bytes()
    ready = threading.Event()
    t = threading.Thread(target=_hold_open, args=(H.INFO, 3.0, ready))
    t.start()
    ready.wait(5)
    with pytest.raises(H.LockRecordError):
        H.acquire("test", title="will time out")
    assert not H.held()
    assert _own_temps(H) == [other.name], "only our own temporary file was removed"
    assert other.read_text() == "not ours"
    t.join()
    assert H.INFO.read_bytes() == before, "the existing record was not touched"
    # the mutex was released: another thread gets the slot at once
    got = {}

    def other_thread():
        got["rec"] = H.acquire("test", title="next", poll=0.1)
        H.release()
    th = threading.Thread(target=other_thread)
    th.start()
    th.join(10)
    assert got.get("rec") and got["rec"]["title"] == "next"
    other.unlink()                      # created by this test


def test_update_failure_cleans_up_and_keeps_holding(H, monkeypatch):
    H.acquire("test", title="holder")
    try:
        monkeypatch.setattr(H, "WRITE_RETRY_S", 0.3)
        ready = threading.Event()
        t = threading.Thread(target=_hold_open, args=(H.INFO, 1.5, ready))
        t.start()
        ready.wait(5)
        with pytest.raises(H.LockRecordError):
            H.update(stage="render")
        t.join()
        assert H.held() and _own_temps(H) == []
        H.update(stage="encode")                     # works again once the reader is gone
        assert H.read_info()["stage"] == "encode"
    finally:
        H.release()


def test_concurrent_writers_and_readers(H):
    """Holder thread updates + monitor-thread member records + other readers hammering the file: no errors, no temps.
    (A reader that keeps the file open WITHOUT pause can still delay updates up to WRITE_RETRY_S - a known limit.)"""
    rec = H.acquire("test", title="busy")
    errors, stop = [], threading.Event()

    def reader():            # every 2 ms per thread: ~1500x more often than real readers (dashboard, monitors)
        while not stop.is_set():
            H.read_info()
            time.sleep(0.002)

    def monitor():
        try:
            while not stop.is_set():
                rec["children"] = []
                H.record_members(rec, [os.getpid()], "self-excluded")    # own pid is skipped; forces a rewrite path
                H._write_info(rec)
        except Exception as exc:
            errors.append(exc)
    threads = [threading.Thread(target=reader) for _ in range(3)] + [threading.Thread(target=monitor)]
    for t in threads:
        t.start()
    try:
        for i in range(60):
            H.update(stage=f"s{i}")
    except Exception as exc:
        errors.append(exc)
    finally:
        stop.set()
        for t in threads:
            t.join()
        H.release()
    assert not errors, errors
    assert _own_temps(H) == [] and not H.INFO.exists()


def test_concurrent_acquisition_is_exclusive(H):
    inside, overlaps, done = [0], [0], []
    lock = threading.Lock()

    def worker(n):
        for _ in range(5):
            H.acquire("test", title=f"w{n}", poll=0.05)
            with lock:
                inside[0] += 1
                if inside[0] > 1:
                    overlaps[0] += 1
            time.sleep(0.01)
            with lock:
                inside[0] -= 1
            H.release()
        done.append(n)
    ts = [threading.Thread(target=worker, args=(n,)) for n in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(60)
    assert sorted(done) == [0, 1, 2, 3] and overlaps[0] == 0
    assert _own_temps(H) == [] and not H.INFO.exists()
