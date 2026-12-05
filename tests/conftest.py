import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Test isolation (set BEFORE any app module is imported): every test - and every process a test starts, which inherits
# this variable - keeps projects, outputs, caches, the job history and job logs in a private temporary folder.
# app/core/config.py honours this variable only for tests; GENERATOR itself never sets it.
if not os.environ.get("GENERATOR_TEST_DATA_ROOT"):
    os.environ["GENERATOR_TEST_DATA_ROOT"] = tempfile.mkdtemp(prefix="generator_testdata_")
TEST_DATA_ROOT = Path(os.environ["GENERATOR_TEST_DATA_ROOT"])

# The REAL production locations (deliberately not taken from app.core.config, which points tests elsewhere)
PRODUCTION = {"projects": ROOT / "projects", "output": ROOT / "output", "configuration": ROOT / "configuration",
              "logs": ROOT / "cache" / "logs"}
PRODUCTION_JOBS = ROOT / "projects" / "_jobs" / "jobs.json"


def _ignored(rel: Path) -> bool:
    parts = rel.parts
    if parts[:2] == ("output", "_tests"):          # test evidence is meant to be written there
        return True
    if parts[0] == "configuration" and rel.name.startswith("heavy_lock_test_"):   # private test lock records
        return True
    if rel == Path("logs") / "server.log":            # the running GENERATOR server's own log (not written by tests)
        return True
    return False


def production_snapshot() -> dict:
    """path -> [size, mtime_ns, sha256 (files < 5 MB)] for every production file."""
    snap = {}
    for key, base in PRODUCTION.items():
        if not base.exists():
            continue
        for p in base.rglob("*"):
            if not p.is_file():
                continue
            rel = Path(key) / p.relative_to(base)
            if _ignored(rel):
                continue
            st = p.stat()
            rec = [st.st_size, st.st_mtime_ns]
            if st.st_size < 5 * 1024 * 1024:
                rec.append(hashlib.sha256(p.read_bytes()).hexdigest())
            snap[str(rel)] = rec
    return snap


def snapshot_diff(a: dict, b: dict) -> dict:
    return {"changed": sorted(k for k in a if k in b and a[k] != b[k]),
            "removed": sorted(k for k in a if k not in b), "added": sorted(k for k in b if k not in a)}


@pytest.fixture(scope="session", autouse=True)
def production_files_untouched():
    """Fails the session if any test created, changed or deleted a production file (projects, outputs, settings,
    job history, job logs). The test evidence folder output/_tests is the only exception."""
    from app.core import config
    assert config.TEST_DATA_ROOT and Path(config.PROJECTS_DIR).is_relative_to(TEST_DATA_ROOT), \
        "tests must run on the private test data folder"
    before = production_snapshot()
    yield
    diff = snapshot_diff(before, production_snapshot())
    (TEST_DATA_ROOT / "production_snapshot_diff.json").write_text(json.dumps(diff, indent=1))
    assert not any(diff.values()), f"production files changed during the tests: {diff}"


def pytest_collection_modifyitems(config, items):
    if os.environ.get("GENERATOR_SLOW") == "1":
        return
    skip = pytest.mark.skip(reason="slow Blender test - set GENERATOR_SLOW=1 to run")
    for item in items:
        if "slow" in item.keywords:
            item.add_marker(skip)


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: runs Blender (minutes)")
