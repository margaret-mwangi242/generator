"""Drives Blender in background mode.

* Builds one JSON spec per scene from the project's storyboard + timeline.
* Skips scenes whose frames are already rendered with an identical spec (cache),
  so a retry after a failure or cancellation resumes where it stopped.
* Progress = rendered frame files on disk / frames required (real, not estimated).
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Callable

from app.core import library, process
from app.core.config import BLENDER_DIR, CACHE_DIR, QUALITY_PRESETS, load_hardware, load_settings, tool_path

RENDER_SCRIPT = BLENDER_DIR / "render_job.py"


def blender() -> str:
    p = tool_path("blender")
    if not p:
        raise RuntimeError("Blender not found - set its path in Settings")
    return p


def choose_engine() -> str:
    eng = load_settings().get("render", {}).get("engine", "auto")
    if eng and eng != "auto":
        return eng
    hw = load_hardware()
    return hw.get("engine") or "BLENDER_EEVEE"


def _valid_jpeg(p: Path) -> bool:
    try:
        with open(p, "rb") as fh:
            fh.seek(-2, 2)
            return fh.read(2) == b"\xff\xd9"
    except OSError:
        return False


def clean_partial_frames(frames_dir: Path):
    """Remove frames that were being written when a render was interrupted."""
    if not frames_dir.exists():
        return
    for f in frames_dir.glob("f_*.jpg"):
        if not _valid_jpeg(f):
            f.unlink(missing_ok=True)


def count_frames(frames_dir: Path) -> int:
    return len(list(frames_dir.glob("f_*.jpg"))) if frames_dir.exists() else 0


def build_specs(project: dict, quality: str, cache_root: Path, project_dir: Path, width: int, height: int,
                fps: int, engine: str, thumb_path: Path | None) -> list[dict]:
    sb = project["storyboard"]
    tl = project["timeline"]
    settings = project["settings"]
    samples = QUALITY_PRESETS[quality]["samples"]
    seed = int(settings.get("seed") or 1)
    category = sb.get("category", "")
    night = category == "bedtime"
    scenes = sb["scenes"]
    specs = []
    for i, s in enumerate(scenes):
        nxt = scenes[i + 1] if i + 1 < len(scenes) else None
        extra = 0.0
        if nxt is not None:
            extra = nxt.get("transition_seconds", 0.5) if nxt.get("transition") != "cut" else 1.0 / fps
        # frame boundaries on the absolute timeline avoid cumulative rounding drift
        f0 = round(s["start"] * fps)
        f1 = round((s["start"] + s["duration"]) * fps)
        n_nominal = max(1, f1 - f0)
        n_frames = n_nominal + (round(extra * fps) if nxt is not None else 0)
        chars = []
        for k, c in enumerate(s.get("characters", [])):
            cdef = library.character(c["id"])
            if not cdef:
                continue
            cdef = {key: cdef[key] for key in ("id", "name", "species", "colors", "accessory") if key in cdef}
            sings = s.get("section") == "chorus" or k == 0
            chars.append({"def": cdef, "action": c.get("action", "idle"), "expression": c.get("expression", "happy"),
                          "sings": sings})
        env = library.environment(s.get("environment") or sb.get("environment")) or library.environment("garden")
        env = {k: v for k, v in env.items() if k != "preview"}
        spec = {
            "id": s["id"], "index": s["index"], "kind": s["kind"], "fps": fps, "frames": n_frames,
            "nominal_frames": n_nominal, "global_start": f0 / fps, "bpm": tl["bpm"], "width": width, "height": height,
            "engine": engine, "samples": samples, "environment": env, "night": night, "seed": seed,
            "characters": chars, "camera": s.get("camera", {}), "props": s.get("props", []),
            "overlays": s.get("overlays", []), "speech": s.get("speech", []),
            "title_card": bool(s.get("title_card")), "title": project.get("lyrics", {}).get("title", ""),
            "end_card": bool(s.get("end_card")), "end_text": "Bye-bye!",
        }
        digest = hashlib.sha1(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:16]
        spec["hash"] = digest
        spec["frames_dir"] = str(cache_root / "frames" / f"{quality}_{width}x{height}" / s["id"])
        spec["blend_path"] = (str(project_dir / "scenes" / f"{s['id']}.blend")
                              if load_settings().get("render", {}).get("save_blend_files", True) else None)
        if thumb_path is not None and s["kind"] == "intro":
            tw, th = (1280, 720) if width >= height else ((720, 1280) if height > width else (1080, 1080))
            spec["thumbnail"] = {"path": str(thumb_path), "frame": max(1, n_nominal - 2), "width": tw, "height": th}
        specs.append(spec)
    return specs


def scene_done(spec: dict) -> bool:
    d = Path(spec["frames_dir"])
    marker = d / "done.json"
    if not marker.exists():
        return False
    try:
        info = json.loads(marker.read_text())
    except (OSError, json.JSONDecodeError):
        return False
    return info.get("hash") == spec["hash"] and count_frames(d) >= spec["frames"]


def render_scenes(specs: list[dict], job_dir: Path, cancel: threading.Event, log: Callable[[str], None],
                  on_progress: Callable[[int, int, str], None]) -> str:
    """Render all scenes that are not cached. Returns the engine actually used."""
    total_frames = sum(s["frames"] for s in specs)
    todo = []
    for s in specs:
        d = Path(s["frames_dir"])
        if scene_done(s):
            log(f"{s['id']}: cached ({s['frames']} frames) - skipping")
            continue
        marker = d / "done.json"
        if d.exists():
            if marker.exists():
                marker.unlink()
            # stale frames from a different spec must not be reused
            meta = d / "spec_hash.txt"
            if meta.exists() and meta.read_text().strip() != s["hash"]:
                for f in d.glob("f_*.jpg"):
                    f.unlink()
            clean_partial_frames(d)
        d.mkdir(parents=True, exist_ok=True)
        (d / "spec_hash.txt").write_text(s["hash"])
        todo.append(s)

    def progress_now(current_id=""):
        done = sum(min(count_frames(Path(s["frames_dir"])), s["frames"]) for s in specs)
        on_progress(done, total_frames, current_id)

    progress_now()
    if not todo:
        return specs[0]["engine"] if specs else "none"
    engine = todo[0]["engine"]
    attempts = [engine] + (["BLENDER_WORKBENCH"] if engine == "BLENDER_EEVEE" else [])
    last_err = ""
    for eng in attempts:
        remaining = [dict(s, engine=eng) for s in todo if not _finished(s)]
        if not remaining:
            break
        job_file = job_dir / f"blender_job_{int(time.time())}.json"
        job_file.write_text(json.dumps({"mode": "scenes", "scenes": remaining}), encoding="utf-8")
        current = {"id": ""}
        stop = threading.Event()
        kill = threading.Event()          # set on user cancel OR when Blender stalls
        stall = {"hit": False, "count": -1, "since": time.time()}
        stall_limit = float(load_settings().get("render", {}).get("stall_minutes", 30)) * 60

        def poller():
            while not stop.wait(1.0):
                progress_now(current["id"])
                if cancel is not None and cancel.is_set():
                    kill.set()
                n = sum(count_frames(Path(s["frames_dir"])) for s in remaining)
                if n != stall["count"]:
                    stall["count"], stall["since"] = n, time.time()
                elif time.time() - stall["since"] > stall_limit:
                    stall["hit"] = True
                    kill.set()

        th = threading.Thread(target=poller, daemon=True)
        th.start()
        errors = []

        def on_line(line: str):
            if line.startswith("@@EVENT "):
                try:
                    ev = json.loads(line[8:])
                except json.JSONDecodeError:
                    return
                if ev.get("event") == "scene_start":
                    current["id"] = ev["id"]
                    log(f"Blender: building {ev['id']} ({ev['frames']} frames)")
                elif ev.get("event") == "scene_done":
                    sid = ev["id"]
                    spec = next(s for s in remaining if s["id"] == sid)
                    (Path(spec["frames_dir"]) / "done.json").write_text(json.dumps({"hash": spec["hash"], "engine": eng}))
                    log(f"Blender: {sid} rendered in {ev['seconds']} s")
                elif ev.get("event") == "error":
                    errors.append(ev.get("message", "unknown error"))
                    log("Blender ERROR: " + ev.get("message", ""))
            elif "Error" in line or "Traceback" in line or line.startswith("  File"):
                log("Blender: " + line)

        # the overall limit scales with the work (a 10-minute story is ~7000 frames); the stall watchdog
        # above is what catches a genuinely hung Blender
        frames_left = sum(s["frames"] for s in remaining)
        timeout = max(float(load_settings().get("render", {}).get("blender_timeout_seconds", 7200)),
                      frames_left * 20.0 + 1800)
        try:
            code = process.run([blender(), "-b", "--factory-startup", "--python", str(RENDER_SCRIPT), "--",
                                str(job_file)], on_line, kill, timeout=timeout)
        except process.Cancelled:
            if stall["hit"]:
                raise RuntimeError(f"Blender produced no new frame for {int(stall_limit / 60)} minutes and was stopped. "
                                   "Press Retry - finished scenes are kept.")
            raise
        finally:
            stop.set()
            th.join(timeout=2)
            progress_now()
        if code == 0 and all(_finished(s) for s in todo):
            return eng
        last_err = errors[-1] if errors else f"Blender exited with code {code}"
        log(f"Render with {eng} failed: {last_err}")
        if len(attempts) > 1 and eng != attempts[-1]:
            log("Retrying the remaining scenes with the Workbench engine (compatibility fallback)")
    raise RuntimeError(f"Blender rendering failed: {last_err}")


def _finished(spec: dict) -> bool:
    d = Path(spec["frames_dir"])
    return (d / "done.json").exists() and count_frames(d) >= spec["frames"]


def render_previews(mode: str, items: list[dict], job_dir: Path, cancel, log) -> None:
    job_file = job_dir / f"{mode}_{int(time.time())}.json"
    job_file.write_text(json.dumps({"mode": mode, "items": items}), encoding="utf-8")

    def on_line(line):
        if line.startswith("@@EVENT "):
            log(line[8:])
        elif "Error" in line or "Traceback" in line:
            log(line)

    code = process.run([blender(), "-b", "--factory-startup", "--python", str(RENDER_SCRIPT), "--", str(job_file)],
                       on_line, cancel, timeout=3600)
    if code != 0:
        raise RuntimeError(f"Blender preview render failed (exit code {code}) - see log")


def probe_engine(engine: str, out_png: Path, log=print, cancel=None) -> dict:
    job_file = CACHE_DIR / f"probe_{engine}.json"
    job_file.write_text(json.dumps({"mode": "probe", "engine": engine, "path": str(out_png), "fps": 12,
                                    "samples": 4}), encoding="utf-8")
    result = {}

    def on_line(line):
        if line.startswith("@@EVENT "):
            ev = json.loads(line[8:])
            if ev.get("event") == "probe_done":
                result.update(ev)

    t = time.time()
    try:
        code = process.run([blender(), "-b", "--factory-startup", "--python", str(RENDER_SCRIPT), "--", str(job_file)],
                           on_line, cancel, timeout=600)
    except TimeoutError:
        code = -1
    ok = code == 0 and out_png.exists() and result.get("engine") == engine
    return {"engine": engine, "ok": ok, "seconds": round(time.time() - t, 1), "render_seconds": result.get("seconds")}
