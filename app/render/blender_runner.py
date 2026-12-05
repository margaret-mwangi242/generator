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

from app.core import library, process, safe_stop
from app.core import safe_io as SIO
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


def _valid_png(p: Path) -> bool:
    try:
        with open(p, "rb") as fh:
            fh.seek(-8, 2)
            return fh.read(8) == bytes.fromhex("49454e44ae426082")   # PNG IEND chunk = file complete
    except OSError:
        return False


def _frame_files(frames_dir: Path) -> list[Path]:
    return list(frames_dir.glob("f_*.jpg")) + list(frames_dir.glob("f_*.png"))


def clean_partial_frames(frames_dir: Path):
    """Remove frames that were being written when a render was interrupted (JPEG or PNG)."""
    if not frames_dir.exists():
        return
    for f in _frame_files(frames_dir):
        if not (_valid_png(f) if f.suffix == ".png" else _valid_jpeg(f)):
            f.unlink(missing_ok=True)


def count_frames(frames_dir: Path) -> int:
    return len(_frame_files(frames_dir)) if frames_dir.exists() else 0


def deep_check_last_frames(frames_dir: Path, log=None, last: int = 3) -> int:
    """Stage 4: after a crash or power cut the newest frames may be complete in size but not fully written to disk.
    Fully decode the highest-numbered `last` frames; a frame that does not decode is removed (it is re-rendered -
    frames are temporary render output, never a deliverable). Returns the number removed."""
    from app.video import verify as V
    frames = sorted(_frame_files(frames_dir), key=lambda p: p.name)[-last:]
    bad = [f for f in frames if not V.frame_ok(f)]
    for f in bad:
        f.unlink(missing_ok=True)
    if bad and log:
        log(f"Recovery: {len(bad)} damaged frame(s) in {frames_dir.name} will be rendered again: "
            + ", ".join(f.name for f in bad))
    return len(bad)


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


def render_requirement(specs: list[dict], kind: str | None = None) -> dict:
    """Resource needs of rendering `specs` (frames still to render): disk for the frames (PNG ~1.1 B/pixel,
    JPEG ~0.15 B/pixel) plus encoded clips, and the expected minutes (for the mains-power rule)."""
    from app.core import estimate as EST
    from app.core import preflight
    if not specs:
        return preflight.requirement(kind or "render", label="render")
    w, h = int(specs[0]["width"]), int(specs[0]["height"])
    left = {s["id"]: max(0, s["frames"] - count_frames(Path(s["frames_dir"]))) for s in specs}
    frames = sum(left.values())
    png = any(s.get("frame_format") == "PNG" for s in specs)
    per_frame = w * h * (1.1 if png else 0.15) + w * h * 0.02          # frame + its share of the clip/master
    # Stage 3: CONSERVATIVE minutes (per-scene complexity + measured spread) decide the mains-power rule;
    # Cinema renders need mains regardless (render_cinema kind)
    minutes = EST.estimate_specs(specs, left)["conservative_s"] / 60
    label = specs[0]["id"] if len(specs) == 1 else f"{len(specs)} scenes"
    return preflight.requirement(kind or ("render_cinema" if png else "render"), disk_gb=frames * per_frame / 1024 ** 3,
                                 minutes=minutes, disk_path=specs[0]["frames_dir"], label=f"render {label}")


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
                  on_progress: Callable[[int, int, str], None], allow_fallback: bool = True,
                  requirements: dict | None = None, checkpoint_frames: int | None = None) -> str:
    """Render all scenes that are not cached. Returns the engine actually used.

    allow_fallback=False (Cinema preset): never drop to the Workbench engine - a failure is reported instead,
    so quality is never lowered silently.
    Stage 3: Blender renders in checkpoint ranges (~45 s of frames, or `checkpoint_frames`); if the runtime monitor
    requests a pause, Blender stops cleanly at the next checkpoint, this waits until resources recover (stable for
    30 s) and relaunches it - frames already on disk are kept and never rendered again. Nothing is killed."""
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
                for f in _frame_files(d):
                    f.unlink()
            clean_partial_frames(d)
            deep_check_last_frames(d, log)
        d.mkdir(parents=True, exist_ok=True)
        SIO.write_text_atomic(d / "spec_hash.txt", s["hash"])
        todo.append(s)

    def progress_now(current_id=""):
        done = sum(min(count_frames(Path(s["frames_dir"])), s["frames"]) for s in specs)
        on_progress(done, total_frames, current_id)

    progress_now()
    if not todo:
        return specs[0]["engine"] if specs else "none"
    engine = todo[0]["engine"]
    attempts = [engine] + (["BLENDER_WORKBENCH"] if engine == "BLENDER_EEVEE" and allow_fallback else [])
    last_err = ""
    pauses = 0
    for eng in attempts:
        while True:                       # Stage 3: relaunch after a safe pause (completed frames are kept)
            outcome = _launch(todo, eng, job_dir, cancel, log, progress_now, requirements, checkpoint_frames, pauses)
            if outcome["paused"]:
                pauses += 1
                try:
                    _wait_to_resume(outcome, pauses, cancel, log)
                finally:          # the pause flag is this run's own transient file
                    outcome["pause_file"].unlink(missing_ok=True)
                continue
            break
        code, errors = outcome["code"], outcome["errors"]
        if code == 0 and all(_finished(s) for s in todo):
            return eng
        last_err = errors[-1] if errors else f"Blender exited with code {code}"
        log(f"Render with {eng} failed: {last_err}")
        if len(attempts) > 1 and eng != attempts[-1]:
            log("Retrying the remaining scenes with the Workbench engine (compatibility fallback)")
    raise RuntimeError(f"Blender rendering failed: {last_err}")


def _checkpoint_frames(spec: dict) -> int:
    """Frames per checkpoint range: about runtime.checkpoint_seconds of rendering (6..48 frames)."""
    from app.core import estimate as EST
    from app.core import preflight
    target = float(preflight.settings()["runtime"]["checkpoint_seconds"])
    spf = EST.seconds_per_frame(int(spec["width"]), int(spec["height"]), int(spec.get("samples", 8)))
    return max(6, min(48, round(target / max(0.1, spf))))


def _wait_to_resume(outcome: dict, pauses: int, cancel, log):
    """After a safe pause: wait (never longer than needed, never stopping anything) until the resume rule holds
    continuously for runtime.resume_stable_s, then return so the render is relaunched."""
    from app.core import heavylock, preflight
    mon = outcome["monitor"]
    kept = ", ".join(f"{sid} {n}/{t} frames" for sid, n, t in outcome["kept"])
    if mon.stop_requested or outcome.get("stop"):       # Stage 4: this checkpoint stop was a safe STOP, not a pause
        raise safe_stop.SafeStopped(f"{mon.stop_requested or safe_stop.reason()}. Kept: {kept}")
    keys = sorted(set(mon.pause_keys)) or ["ram"]
    req = preflight.resume_requirement(outcome["req"], keys, pauses, mon.proc_peak)
    heavylock.update(stage="paused (resources)")
    log(f"Paused safely at a checkpoint ({mon.pause_requested}). Kept: "
        + ", ".join(f"{sid} {n}/{t} frames" for sid, n, t in outcome["kept"])
        + f". Pause #{pauses}; resuming needs: free RAM >= {req['min_free_ram_gb']:.1f} GB"
        + (f", committable >= {req['commit_hard_gb']:.1f} GB" if req.get("commit_hard_gb") else "")
        + (f", thermal zone <= {req['temp_start_max_c']:.0f} C" if "temp" in keys else "")
        + (", mains power" if req["mains"] else "")
        + f", held for {preflight.settings()['runtime']['resume_stable_s']:.0f} s")
    # Stage 4: while paused, a 'Stop safely' request, a critically low battery or a pause longer than
    # runtime.pause_to_stop_minutes ends the job as "stopped safely" (slot released, Resume continues later)
    rt = preflight.settings()["runtime"]
    limit = float(rt["pause_to_stop_minutes"]) * 60
    wake, why = threading.Event(), {"v": None}
    stop_asked = safe_stop.checker()
    t_pause = time.time()

    def watch():
        while not wake.is_set():
            if cancel is not None and cancel.is_set():
                why["v"] = "cancel"
            elif stop_asked():
                why["v"] = "Stop safely was requested"
            elif time.time() - t_pause >= limit:
                why["v"] = f"paused for {limit / 60:.0f} minutes without resources recovering"
            else:
                s = preflight.read_sensors()
                bp = s.get("battery_pct")
                if not s.get("on_mains", True) and bp is not None and bp <= rt["stop_battery_pct"]:
                    why["v"] = f"battery at {bp}% while paused"
            if why["v"]:
                wake.set()
                return
            wake.wait(min(5.0, float(rt["poll_seconds"])))
    w = threading.Thread(target=watch, daemon=True)
    w.start()
    try:
        preflight.wait_until_ok(req, wake, log=log, stable_seconds=float(rt["resume_stable_s"]))
    except preflight.ResourceWaitCancelled:
        if why["v"] == "cancel" or why["v"] is None:
            raise process.Cancelled() from None
        raise safe_stop.SafeStopped(f"{why['v']}. Kept: {kept}") from None
    finally:
        wake.set()
    heavylock.update(stage="render")
    try:
        outcome["pause_file"].unlink(missing_ok=True)
    except OSError:
        pass
    log("Resuming the render - frames already on disk are kept and not rendered again")


def _launch(todo, eng, job_dir, cancel, log, progress_now, requirements, checkpoint_frames, pauses) -> dict:
    """One Blender run over the unfinished scenes, monitored (Stage 3); it may end early at a safe checkpoint."""
    from app.core import estimate as EST
    from app.core.runtime_monitor import RuntimeMonitor
    remaining = [dict(s, engine=eng) for s in todo if not _finished(s)]
    if not remaining:
        return {"paused": False, "code": 0, "errors": []}
    stop_asked = safe_stop.checker()
    if stop_asked():
        raise safe_stop.SafeStopped(f"Stopped safely before starting Blender ({safe_stop.reason()}); finished frames kept")
    pause_file = job_dir / f"pause_{int(time.time() * 1000)}.flag"
    pause_file.unlink(missing_ok=True)
    for s in remaining:
        s["pause_file"] = str(pause_file)
        s["checkpoint_frames"] = int(checkpoint_frames or _checkpoint_frames(s))
    at_launch = {s["id"]: count_frames(Path(s["frames_dir"])) for s in remaining}
    job_file = job_dir / f"blender_job_{int(time.time())}.json"
    job_file.write_text(json.dumps({"mode": "scenes", "scenes": remaining}), encoding="utf-8")
    req = requirements or render_requirement(remaining)
    mon = RuntimeMonitor(req, log, pausable=True, tool="Blender",
                         on_pause=lambda msg: pause_file.write_text(msg, encoding="utf-8"))
    current = {"id": ""}
    paused = {"hit": False}
    stop = threading.Event()
    kill = threading.Event()          # set on user cancel OR when Blender stalls
    stall = {"hit": False, "count": -1, "since": time.time()}
    stall_limit = float(load_settings().get("render", {}).get("stall_minutes", 30)) * 60

    def request_stop():          # Stage 4: Stop safely / shutdown -> Blender stops at its next checkpoint
        if not pause_file.exists():
            try:
                pause_file.write_text("stop safely", encoding="utf-8")
            except OSError:
                pass
    token = safe_stop.register("blender", request_stop, "Blender render")

    def poller():
        while not stop.wait(1.0):
            progress_now(current["id"])
            if cancel is not None and cancel.is_set():
                kill.set()
            if stop_asked():
                request_stop()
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
                SIO.write_text_atomic(Path(spec["frames_dir"]) / "done.json", json.dumps({"hash": spec["hash"], "engine": eng}))
                log(f"Blender: {sid} rendered in {ev['seconds']} s")
                try:      # measured per-scene time feeds the estimates (frames rendered in THIS run only)
                    EST.record_scene(spec, spec["frames"] - at_launch.get(sid, 0), float(ev["seconds"]))
                except Exception:
                    pass
            elif ev.get("event") == "paused":
                paused["hit"] = True
                log(f"Blender: stopped cleanly at a checkpoint in {ev['id']} - {ev['frames_done']}/{ev['frames']} "
                    "frames on disk")
            elif ev.get("event") == "job_paused":
                paused["hit"] = True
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
                            str(job_file)], on_line, kill, timeout=timeout, requirements=req, runtime=mon)
    except process.Cancelled:
        pause_file.unlink(missing_ok=True)
        if stall["hit"]:
            raise RuntimeError(f"Blender produced no new frame for {int(stall_limit / 60)} minutes and was stopped. "
                               "Press Retry - finished scenes are kept.")
        raise
    finally:
        stop.set()
        th.join(timeout=2)
        safe_stop.unregister(token)
        progress_now()
    if code == 0 and paused["hit"]:
        kept = [(s["id"], min(count_frames(Path(s["frames_dir"])), s["frames"]), s["frames"]) for s in remaining]
        return {"paused": True, "code": code, "errors": errors, "monitor": mon, "req": req, "pause_file": pause_file,
                "kept": kept, "stop": stop_asked()}
    pause_file.unlink(missing_ok=True)
    return {"paused": False, "code": code, "errors": errors}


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
