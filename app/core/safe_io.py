"""Crash-safe file handling (Stage 4 of the resource-safety architecture).

Rules for every file GENERATOR produces:
* Deliverables (final videos, CapCut parts, scene masters, audio, subtitles, thumbnails) are written to a
  GENERATOR-owned temporary name, fully verified, forced to disk and only then PROMOTED to their final name.
  A promotion never overwrites anything: if the final name exists, a versioned name (_v2, _v3 ...) is used.
* A temporary file is owned by GENERATOR only if its owner record (<temp>.owner.json) says so and matches the same
  target and inputs. Only such a file may be reused (overwritten) by a retry; an unknown or unrelated file with
  a similar name is left untouched and a different temporary name is chosen.
* Small metadata files (hashes, status/journal JSON) are replaced atomically (temp + fsync + os.replace).
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path

OWNER_SUFFIX = ".owner.json"


def crashpoint(name: str):
    """Crash tests only (isolated test processes - GENERATOR_HEAVYLOCK_TAG set): end THIS process abruptly at the named
    write/rename/hash/encode point, exactly like a power cut. Does nothing in normal use."""
    if os.environ.get("GENERATOR_HEAVYLOCK_TAG") and os.environ.get("GENERATOR_CRASH_AT") == name:
        os._exit(77)


# ----------------------------------------------------------------------------- disk durability
def fsync_file(path: Path):
    """Force a file's data to disk (FlushFileBuffers on Windows)."""
    with open(path, "rb+") as fh:
        os.fsync(fh.fileno())


def write_text_atomic(path: Path, text: str):
    """Metadata only (hash / status / journal files): never leaves a half-written file behind."""
    path = Path(path)
    tmp = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    crashpoint("atomic:before_replace")
    for _ in range(50):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:          # a reader may hold it open for a moment on Windows
            time.sleep(0.02)
    os.replace(tmp, path)


def write_json_atomic(path: Path, data):
    write_text_atomic(path, json.dumps(data, indent=1))


def read_json(path: Path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def sha256(path: Path, chunk: int = 4 * 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            b = fh.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


# ----------------------------------------------------------------------------- names
def versioned(path: Path) -> Path:
    """`path` if free, otherwise the first free name_v2, name_v3 ... (files or folders) - never overwrite."""
    path = Path(path)
    if not path.exists():
        return path
    k = 2
    while True:
        cand = path.with_name(f"{path.stem}_v{k}{path.suffix}")
        if not cand.exists():
            return cand
        k += 1


def _owner_file(tmp: Path) -> Path:
    return tmp.with_name(tmp.name + OWNER_SUFFIX)


def claim_temp(final: Path, owner: dict, log=None) -> Path:
    """A GENERATOR-owned temporary path for `final` (same folder and extension, so FFmpeg picks the same format).
    owner: what this temp is for, e.g. {"project": ..., "target": "story_cinema1080_16x9", "inputs": <signature>}.
    An existing temp is reused only if its owner record matches exactly; anything else is left untouched."""
    final = Path(final)
    key = hashlib.sha1(json.dumps(owner, sort_keys=True).encode()).hexdigest()[:10]
    k = 0
    while True:
        tmp = final.with_name(f"{final.stem}.partial-{key}{'' if not k else f'-{k}'}{final.suffix}")
        of = _owner_file(tmp)
        if not tmp.exists() and not of.exists():
            break
        rec = read_json(of)
        if rec and rec.get("owner") == owner and rec.get("generator") is True:
            if log:
                log(f"Reusing GENERATOR's own unfinished temporary file {tmp.name} (same target and inputs)")
            break
        if log:
            log(f"Leaving {tmp.name} untouched (not verifiably GENERATOR's for this target); using another name")
        k += 1
    write_json_atomic(of, {"generator": True, "owner": owner, "target": final.name,
                           "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "pid": os.getpid()})
    return tmp


def promote(tmp: Path, final: Path, log=None, exact: bool = False) -> Path:
    """Force `tmp` to disk and give it its final name WITHOUT overwriting anything. Returns the name used
    (a versioned one if `final` already exists; with exact=True an existing final raises instead)."""
    tmp, final = Path(tmp), Path(final)
    fsync_file(tmp)
    target = final
    if target.exists():
        if exact:
            raise FileExistsError(f"{final.name} already exists - not overwritten")
        target = versioned(final)
        if log:
            log(f"{final.name} already exists - kept it; the new file is {target.name}")
    crashpoint("promote:before_rename")
    os.rename(tmp, target)                # os.rename never replaces an existing file on Windows
    crashpoint("promote:after_rename")
    _owner_file(tmp).unlink(missing_ok=True)
    return target


def write_deliverable_text(path: Path, text: str, log=None) -> Path:
    """A text deliverable (subtitles, README, CSV): created if absent; an identical existing file is kept as it is;
    a different existing file is never overwritten - the new text gets a versioned name."""
    path = Path(path)
    if path.exists():
        try:
            if path.read_bytes() == text.encode("utf-8"):          # exact bytes (line endings included)
                return path
        except OSError:
            pass
    tmp = path.with_name(path.name + f".{os.getpid()}-{threading.get_ident()}.tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    return promote(tmp, path, log)


def copy_deliverable(src: Path, dst: Path, log=None) -> Path:
    """Copy a binary deliverable (audio, thumbnail) the same way: identical existing file kept, else never overwritten."""
    import shutil
    src, dst = Path(src), Path(dst)
    if dst.exists() and dst.stat().st_size == src.stat().st_size and sha256(dst) == sha256(src):
        return dst
    tmp = dst.with_name(dst.stem + f".{os.getpid()}-{threading.get_ident()}.tmp{dst.suffix}")
    shutil.copyfile(src, tmp)
    return promote(tmp, dst, log)
