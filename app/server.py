"""GENERATOR web server (FastAPI). Serves the dashboard and a JSON API on localhost only."""
from __future__ import annotations

import os
import shutil
import time
from contextlib import asynccontextmanager
import subprocess
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from app import __version__, pipeline, story_pipeline
from app.content import story_engine as SE
from app.core import estimate as EST
from app.core import series as SERIES
from app.audio import sfx, tts
from app.content import lyrics as L
from app.content import rhyme_engine, safety, storyboard as SB, timeline as TL, youtube
from app.core import hardware, library, projects
from app.core.config import (ASPECTS, ASSETS_DIR, CACHE_DIR, OUTPUT_DIR, PROJECTS_DIR, QUALITY_PRESETS, ROOT,
                             STATIC_DIR, load_settings, save_local_settings, tool_path)
from app.core.jobs import Job, manager
from app.core.safe_stop import SafeStopped

@asynccontextmanager
async def lifespan(_app):
    manager()               # start the render worker, mark interrupted jobs
    from app.core import shutdown
    shutdown.install(manager())  # Stage 4: Ctrl+C / window closed / Windows shutdown -> safe stop (never blocks)
    sfx.ensure_library()    # create the procedural sound-effect files once
    yield


app = FastAPI(title="GENERATOR", version=__version__, lifespan=lifespan)


def _proj_or_404(pid: str) -> dict:
    try:
        p = projects.get(pid)
    except ValueError:
        p = None
    if p is None:
        raise HTTPException(404, "Project not found")
    return p


# ----------------------------------------------------------------------------- system
@app.get("/api/status")
def status():
    hw = hardware.cached()
    return {"app": "GENERATOR", "version": __version__,
            "tools": {k: tool_path(k) for k in ("blender", "ffmpeg", "ffprobe")},
            "hardware": hw, "engine": hw.get("engine"), "lyrics_engine": "Rule-based original rhyme engine (offline)",
            "settings": load_settings()}


@app.get("/api/options")
def options():
    return {
        "categories": rhyme_engine.CATEGORIES,
        "music_styles": {k: v["label"] for k, v in TL.MUSIC_STYLES.items()},
        "keys": ["C", "D", "F", "G", "A"],
        "quality": {k: v["label"] for k, v in QUALITY_PRESETS.items()},
        "aspects": {k: v["label"] for k, v in ASPECTS.items()},
        "actions": library.ACTIONS, "expressions": library.EXPRESSIONS, "shots": library.CAMERA_SHOTS,
        "moves": library.CAMERA_MOVES, "transitions": library.TRANSITIONS, "props": library.PROP_TYPES,
        "species": library.SPECIES, "accessories": library.ACCESSORIES,
        "age_groups": {"1-3": "Toddlers (1-3)", "3-5": "Preschool (3-5)", "5-7": "Early school (5-7)"},
        "languages": {"en": "English"},
        "animation_styles": {"bouncy": "Bouncy & cheerful", "gentle": "Gentle & calm"},
        "durations": [30, 45, 60, 90, 120, 180],
        "vocal_modes": {"spoken": "Spoken narration (rhythmic speech)",
                        "singing_style": "Singing-style vocals (pitch-controlled speech) - not genuine singing",
                        **({"openutau": "Genuine singing (OpenUtau + Chiaki) - needs one Export click"}
                           if __import__("app.audio.openutau_bridge", fromlist=["status"]).status()["ready"] else {})},
        "templates": TEMPLATES,
        "story_durations": SE.DURATIONS, "plots": SE.PLOTS,
    }


TEMPLATES = [
    {"id": "bunny", "label": "Happy Bunny Hop", "emoji": "🐰", "topic": "a happy bunny hopping in the garden",
     "category": "nursery_rhyme", "characters": ["bunny"], "environment": "garden"},
    {"id": "count", "label": "Counting Ducklings", "emoji": "🦆", "topic": "counting little ducklings",
     "category": "counting", "characters": ["duck"], "environment": "farm"},
    {"id": "abc", "label": "Jungle ABC", "emoji": "🐒", "topic": "letters A to F with a monkey",
     "category": "alphabet", "characters": ["monkey", "lion"], "environment": "jungle"},
    {"id": "colors", "label": "Rainbow Colors", "emoji": "🌈", "topic": "learning colors with a cat and a dog",
     "category": "colors", "characters": ["cat", "dog"], "environment": "garden"},
    {"id": "morning", "label": "Good Morning Sunshine", "emoji": "☀️", "topic": "good morning wake up song",
     "category": "good_morning", "characters": ["girl", "teddy"], "environment": "bedroom"},
    {"id": "bedtime", "label": "Sleepy Panda Lullaby", "emoji": "🌙", "topic": "bedtime lullaby for a sleepy panda",
     "category": "bedtime", "characters": ["panda"], "environment": "bedroom"},
    {"id": "teeth", "label": "Brush Your Teeth", "emoji": "🪥", "topic": "brushing teeth and washing hands",
     "category": "good_habits", "characters": ["boy"], "environment": "bedroom"},
    {"id": "space", "label": "Space Dance Party", "emoji": "🚀", "topic": "dance party in outer space",
     "category": "dance", "characters": ["lion", "frog", "elephant"], "environment": "space"},
    {"id": "sea", "label": "Under the Sea", "emoji": "🐠", "topic": "swimming with fish under the sea",
     "category": "nursery_rhyme", "characters": ["duck", "frog"], "environment": "underwater"},
    {"id": "shapes", "label": "Shapes Playground", "emoji": "🔺", "topic": "learning shapes at the playground",
     "category": "shapes", "characters": ["giraffe"], "environment": "playground"},
]


@app.get("/api/stats")
def stats():
    plist = projects.list_all()
    jobs = manager().list(300)
    gen = [j for j in jobs if j["kind"] == "generate"]
    seconds = 0.0
    videos = []
    for p in PROJECTS_DIR.glob("*/project.json"):
        try:
            proj = projects.get(p.parent.name)
        except ValueError:
            continue
        for o in (proj or {}).get("outputs", []):
            if Path(o.get("path", "")).exists():
                seconds += o.get("duration", 0)
                videos.append(dict(o, project_id=proj["id"], title=proj.get("title")))
    videos.sort(key=lambda v: v.get("created", ""), reverse=True)
    return {"projects": len(plist), "videos": len(videos), "video_minutes": round(seconds / 60, 1),
            "succeeded": sum(1 for j in gen if j["status"] == "succeeded"),
            "failed": sum(1 for j in gen if j["status"] in ("failed", "interrupted")),
            "running": sum(1 for j in jobs if j["status"] in ("running", "queued")),
            "recent_videos": videos[:12]}


def _dir_size(p: Path) -> int:
    total = 0
    if p.exists():
        for f in p.rglob("*"):
            try:
                if f.is_file():
                    total += f.stat().st_size
            except OSError:
                pass
    return total


@app.get("/api/storage")
def storage():
    du = shutil.disk_usage(ROOT)
    return {"output": _dir_size(OUTPUT_DIR), "projects": _dir_size(PROJECTS_DIR), "cache": _dir_size(CACHE_DIR),
            "assets": _dir_size(ASSETS_DIR), "disk_free": du.free, "disk_total": du.total}


@app.post("/api/storage/cleanup")
def cleanup(body: dict = Body(default={})):
    """Delete temporary render files only. Finished videos and projects are never touched."""
    freed = 0
    active = {j["project_id"] for j in manager().list(50) if j["status"] in ("running", "queued")}
    for d in CACHE_DIR.iterdir():
        if d.name in active or d.name == "logs":
            continue
        if d.is_dir() and (d.name == "previews" and not body.get("include_previews")):
            continue
        size = _dir_size(d) if d.is_dir() else d.stat().st_size
        if d.is_dir():
            shutil.rmtree(d, ignore_errors=True)
        else:
            d.unlink(missing_ok=True)
        freed += size
    return {"freed": freed}


@app.post("/api/system/detect")
def detect_hardware():
    job = Job("detect", "Hardware & render engine check", {}, None, [("probe", "Testing render engines", 1)])
    return manager().submit(job, pipeline.run_hardware_detect, heavy=True).to_dict()


@app.put("/api/settings")
def put_settings(patch: dict = Body(...)):
    allowed = {"tools", "render", "audio", "subtitles"}
    clean = {k: v for k, v in patch.items() if k in allowed}
    for k, v in clean.get("tools", {}).items():
        if v and not Path(v).exists():
            raise HTTPException(400, f"{k}: file not found: {v}")
    return save_local_settings(clean)


@app.post("/api/open-folder")
def open_folder(body: dict = Body(...)):
    kind = body.get("kind")
    target = {"output": OUTPUT_DIR, "projects": PROJECTS_DIR, "cache": CACHE_DIR}.get(kind)
    if body.get("project_id"):
        pid = body["project_id"]
        target = (OUTPUT_DIR / pid) if kind == "output" else projects.project_dir(pid)
    if target is None:
        raise HTTPException(400, "unknown folder")
    target.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        os.startfile(str(target))  # noqa: S606 - opens Explorer on the local machine
    return {"opened": str(target)}


# ----------------------------------------------------------------------------- library
@app.get("/api/library/characters")
def get_characters():
    return library.characters()


@app.post("/api/library/characters")
def create_character(body: dict = Body(...)):
    try:
        c = library.save_custom_character(body)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    job = Job("char_previews", f"Preview: {c['name']}", {"ids": [c["id"]]}, None, [("render", "Rendering preview", 1)])
    manager().submit(job, pipeline.run_character_previews, heavy=False)
    return {"character": c, "job": job.id}


@app.delete("/api/library/characters/{cid}")
def remove_character(cid: str):
    if not library.delete_custom_character(cid):
        raise HTTPException(400, "Only custom characters can be deleted")
    return {"deleted": cid}


@app.get("/api/library/environments")
def get_environments():
    return library.environments()


@app.post("/api/library/previews")
def render_previews(body: dict = Body(default={})):
    kind = body.get("kind", "characters")
    ids = body.get("ids")
    if kind == "characters":
        job = Job("char_previews", "Character previews", {"ids": ids}, None, [("render", "Rendering previews", 1)])
        fn = pipeline.run_character_previews
    else:
        job = Job("env_previews", "Environment previews", {"ids": ids}, None, [("render", "Rendering previews", 1)])
        fn = pipeline.run_environment_previews
    return manager().submit(job, fn, heavy=False).to_dict()


@app.post("/api/library/animate")
def animate_preview(body: dict = Body(...)):
    c = library.character(body.get("character", ""))
    if not c:
        raise HTTPException(400, "Unknown character")
    job = Job("char_animation", f"{c['name']}: {body.get('action', 'dance')}", body, None,
              [("render", "Rendering animation", 4), ("encode", "Encoding", 1)])
    return manager().submit(job, pipeline.run_character_animation, heavy=False).to_dict()


# ----------------------------------------------------------------------------- lyrics & storyboard
@app.post("/api/lyrics/generate")
def generate_lyrics(body: dict = Body(...)):
    settings = dict(projects.DEFAULT_SETTINGS)
    settings.update(body)
    check = safety.check_project_inputs(settings)
    if not check["ok"]:
        return JSONResponse({"error": "Content check failed", "safety": check}, status_code=400)
    ly = rhyme_engine.generate_lyrics(settings)
    text = L.lyrics_to_text(ly)
    return {"lyrics": ly, "text": text, "safety": safety.check_text(text), "engine": ly["engine"]}


@app.post("/api/lyrics/check")
def check_lyrics(body: dict = Body(...)):
    return safety.check_text(body.get("text", ""))


# ----------------------------------------------------------------------------- projects
@app.get("/api/projects")
def list_projects():
    return projects.list_all()


@app.post("/api/projects")
def create_project(body: dict = Body(...)):
    settings = body.get("settings", body)
    check = safety.check_project_inputs(settings, body.get("lyrics_text", ""))
    if not check["ok"]:
        return JSONResponse({"error": "Content check failed: " + "; ".join(check["issues"]), "safety": check}, 400)
    proj = projects.create(settings)
    if body.get("lyrics_text", "").strip():
        proj["lyrics"] = L.text_to_lyrics(body["lyrics_text"], settings.get("title") or "")
        if not proj["lyrics"]["title"]:
            proj["lyrics"]["title"] = proj["title"]
        projects.save(proj)
    return proj


@app.get("/api/projects/{pid}")
def get_project(pid: str):
    proj = _proj_or_404(pid)
    proj["active_job"] = manager().active_for_project(pid)
    proj["lyrics_text"] = L.lyrics_to_text(proj["lyrics"]) if proj.get("lyrics") else ""
    for o in proj.get("outputs", []):
        o["exists"] = Path(o.get("path", "")).exists()
    tl = proj.get("timeline") or {}
    for i, s in enumerate((proj.get("story") or {}).get("scenes", [])):
        p = projects.project_dir(pid) / "scenes" / f"story_{s['id']}.jpg"
        s["thumb"] = f"/media/projects/{pid}/scenes/story_{s['id']}.jpg?v={int(p.stat().st_mtime)}" if p.exists() else None
        if tl.get("mode") == "story" and i < len(tl.get("scenes", [])):
            s["start"], s["duration"] = tl["scenes"][i]["start"], tl["scenes"][i]["duration"]
    for s in (proj.get("storyboard") or {}).get("scenes", []):
        p = projects.project_dir(pid) / "scenes" / f"{s['id']}.jpg"
        s["thumb"] = f"/media/projects/{pid}/scenes/{s['id']}.jpg?v={int(p.stat().st_mtime)}" if p.exists() else None
    return proj


@app.put("/api/projects/{pid}")
def update_project(pid: str, body: dict = Body(...)):
    proj = _proj_or_404(pid)
    if manager().active_for_project(pid):
        raise HTTPException(409, "This project is being generated - wait or cancel first")
    patch = {}
    if "settings" in body:
        patch["settings"] = body["settings"]
        old = proj["settings"]
        new = dict(old, **body["settings"])
        if any(old.get(k) != new.get(k) for k in ("characters", "environment")) and proj.get("storyboard"):
            patch["storyboard"] = None  # cast/world changed: storyboard rebuilt on next run
    if "title" in body:
        patch["title"] = body["title"]
    if "lyrics_text" in body:
        text = body["lyrics_text"]
        check = safety.check_text(text)
        title = body.get("title") or (proj.get("lyrics") or {}).get("title") or proj["title"]
        ly = L.text_to_lyrics(text, title)
        old = proj.get("lyrics") or {}
        for k in ("category", "characters", "environment", "seed", "engine"):
            if k in old:
                ly[k] = old[k]
        if not old or L.lyrics_to_text(old) != L.lyrics_to_text(ly):
            patch["storyboard"] = None
            patch["timeline"] = None
        patch["lyrics"] = ly
        patch["safety"] = check
    if "lyrics" in body:
        patch["lyrics"] = body["lyrics"]
    if "storyboard" in body:
        sb = body["storyboard"]
        n_lines = len(L.all_lines(patch.get("lyrics") or proj.get("lyrics") or {}))
        errs = SB.validate_storyboard(sb, n_lines)
        if errs:
            raise HTTPException(400, "; ".join(errs))
        patch["storyboard"] = sb
    if "title" in body and (patch.get("lyrics") or proj.get("lyrics")):
        ly = patch.get("lyrics") or proj["lyrics"]
        ly["title"] = body["title"]
        patch["lyrics"] = ly
    return projects.update(pid, patch)


@app.delete("/api/projects/{pid}")
def delete_project(pid: str, delete_videos: bool = False):
    _proj_or_404(pid)
    if manager().active_for_project(pid):
        raise HTTPException(409, "Cancel the running job first")
    return projects.delete(pid, delete_videos)


@app.post("/api/projects/{pid}/duplicate")
def duplicate_project(pid: str):
    _proj_or_404(pid)
    return projects.duplicate(pid)


@app.post("/api/projects/{pid}/lyrics")
def project_lyrics(pid: str, body: dict = Body(default={})):
    proj = _proj_or_404(pid)
    proj = pipeline.ensure_lyrics(proj, regenerate=bool(body.get("regenerate")))
    projects.save(proj)
    text = L.lyrics_to_text(proj["lyrics"])
    return {"lyrics": proj["lyrics"], "text": text, "title": proj["title"], "safety": safety.check_text(text)}


@app.post("/api/projects/{pid}/storyboard")
def project_storyboard(pid: str, body: dict = Body(default={})):
    proj = _proj_or_404(pid)
    pipeline.ensure_lyrics(proj)
    pipeline.ensure_storyboard(proj, rebuild=bool(body.get("rebuild", True)))
    projects.save(proj)
    return {"storyboard": proj["storyboard"], "timeline": proj["timeline"]}


def _generate_wrapper(job: Job):
    try:
        return pipeline.run_generate(job)
    except SafeStopped:
        pipeline.fail_project(job.project_id, "stopped")
        raise
    except BaseException:
        pipeline.fail_project(job.project_id)
        raise


@app.post("/api/projects/{pid}/generate")
def generate(pid: str, body: dict = Body(default={})):
    proj = _proj_or_404(pid)
    active = manager().active_for_project(pid)
    if active:
        return active
    quality = body.get("quality") or proj["settings"].get("quality", "draft")
    if quality not in QUALITY_PRESETS:
        raise HTTPException(400, "unknown quality")
    if proj.get("mode") == "story" or proj["settings"].get("mode") == "story":
        job = Job("generate", f"{proj.get('title')} - story ({QUALITY_PRESETS[quality]['label']})",
                  {"quality": quality, "only_scene": body.get("only_scene")}, pid, story_pipeline.STORY_STAGES)
        fn = _story_wrapper
    else:
        job = Job("generate", f"{proj.get('title')} ({QUALITY_PRESETS[quality]['label']})", {"quality": quality}, pid,
                  pipeline.GENERATE_STAGES)
        fn = _generate_wrapper
    projects.add_job(pid, job.id)
    return manager().submit(job, fn, heavy=True).to_dict()


def _story_wrapper(job: Job):
    try:
        return story_pipeline.run_generate_story(job)
    except SafeStopped:
        pipeline.fail_project(job.project_id, "stopped")
        raise
    except BaseException:
        pipeline.fail_project(job.project_id)
        raise


# ----------------------------------------------------------------------------- stories
def _story_payload(proj: dict) -> dict:
    story = proj.get("story")
    voices = proj.get("voices") or {}
    return {"story": story, "text": SE.story_to_text(story) if story else "",
            "voices": voices, "voice_labels": {k: story_pipeline.voice_label(v) for k, v in voices.items()},
            "timeline": proj.get("timeline"), "safety": proj.get("safety")}


@app.post("/api/projects/{pid}/story")
def project_story(pid: str, body: dict = Body(default={})):
    proj = _proj_or_404(pid)
    if manager().active_for_project(pid):
        raise HTTPException(409, "This project is being generated - wait or cancel first")
    proj = story_pipeline.ensure_story(proj, regenerate=bool(body.get("regenerate")))
    proj["safety"] = safety.check_text(SE.story_to_text(proj["story"]))
    projects.save(proj)
    return _story_payload(proj)


@app.put("/api/projects/{pid}/story")
def update_story(pid: str, body: dict = Body(...)):
    proj = _proj_or_404(pid)
    if manager().active_for_project(pid):
        raise HTTPException(409, "This project is being generated - wait or cancel first")
    story = proj.get("story")
    if not story:
        raise HTTPException(400, "Write the story first")
    if "text" in body:
        story = SE.text_to_story(body["text"], story)
        if not story["scenes"]:
            raise HTTPException(400, "The script has no scenes - every scene starts with '## Scene'")
    if "story" in body:
        story = body["story"]
    for sc in story["scenes"]:
        if not library.environment(sc.get("environment", "")):
            raise HTTPException(400, f"Scene {sc.get('index')}: unknown place '{sc.get('environment')}'")
        for l in sc["lines"]:
            if l.get("action") and l["action"] not in library.ACTIONS:
                raise HTTPException(400, f"Scene {sc.get('index')}: unknown action '{l['action']}'")
    proj["story"] = story
    proj["title"] = story.get("title") or proj["title"]
    proj["timeline"] = None
    if "voices" in body:
        proj["voices"] = {**(proj.get("voices") or {}), **body["voices"]}
        if proj.get("series"):
            SERIES.remember_voices(proj["series"]["id"], proj["voices"])
    proj["safety"] = safety.check_text(SE.story_to_text(story))
    projects.save(proj)
    return _story_payload(proj)


@app.post("/api/projects/{pid}/story/scenes/{n}/regenerate")
def regenerate_story_scene(pid: str, n: int):
    proj = _proj_or_404(pid)
    story = proj.get("story")
    if not story or not (1 <= n <= len(story["scenes"])):
        raise HTTPException(404, "Scene not found")
    proj["story"] = SE.regenerate_scene(story, n, int(time.time()))
    proj["timeline"] = None
    projects.save(proj)
    return _story_payload(proj)


# ----------------------------------------------------------------------------- series
@app.get("/api/series")
def list_series():
    return SERIES.list_all()


@app.post("/api/series")
def create_series(body: dict = Body(...)):
    try:
        return SERIES.create(body)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/series/{sid}/episodes")
def new_episode(sid: str, body: dict = Body(...)):
    idea = (body.get("idea") or "").strip()
    if not idea:
        raise HTTPException(400, "Type an idea for the episode")
    check = safety.check_text(idea)
    if not check["ok"]:
        raise HTTPException(400, "; ".join(check["issues"]))
    mode = body.get("mode", "story")
    if mode not in ("song", "story"):
        raise HTTPException(400, "mode must be song or story")
    try:
        return SERIES.new_episode(sid, mode, idea, float(body.get("minutes") or 3))
    except KeyError:
        raise HTTPException(404, "Series not found")


@app.delete("/api/series/{sid}")
def delete_series(sid: str):
    if not SERIES.delete(sid):
        raise HTTPException(404, "Series not found")
    return {"deleted": sid, "note": "Episode projects and videos were kept."}


@app.get("/api/projects/{pid}/estimate")
def project_estimate(pid: str, quality: str = "draft"):
    proj = _proj_or_404(pid)
    s = proj["settings"]
    if proj.get("mode") == "story" or s.get("mode") == "story":
        tl = proj.get("timeline")
        story = proj.get("story") or {}
        dur = (tl or {}).get("total") or (story.get("estimated_seconds", 0) + 10) or float(s.get("story_minutes", 3)) * 60
        scenes = len(story.get("scenes", [])) + 2 or 15
    else:
        tl = proj.get("timeline")
        dur = (tl or {}).get("total") or float(s.get("duration", 45))
        scenes = len((proj.get("storyboard") or {}).get("scenes", [])) or max(4, int(dur / 8))
    return {q: EST.estimate(dur, q, s.get("aspect", "16:9"), scenes, s.get("fps")) for q in QUALITY_PRESETS} | {
        "duration": round(dur, 1), "scenes": scenes}


@app.post("/api/projects/{pid}/audio-preview")
def audio_preview(pid: str, body: dict = Body(default={})):
    proj = _proj_or_404(pid)
    job = Job("audio_preview", f"Audio preview: {proj.get('title')}", {"voice": body.get("voice", True)}, pid,
              [("prepare", "Preparing", 1), ("voice", "Narration", 2), ("music", "Music & mix", 3)])
    return manager().submit(job, pipeline.run_audio_preview, heavy=False).to_dict()


@app.get("/api/projects/{pid}/youtube")
def get_youtube(pid: str):
    proj = _proj_or_404(pid)
    if not proj.get("outputs"):
        return {"metadata": None, "status": youtube.upload_status()}
    o = proj["outputs"][-1]
    meta_path = OUTPUT_DIR / o["youtube"].replace("/media/output/", "") if o.get("youtube") else None
    import json as _json
    meta = _json.loads(meta_path.read_text(encoding="utf-8")) if meta_path and meta_path.exists() else \
        youtube.build_metadata(proj, o.get("duration", 0), o.get("aspect", "16:9"))
    return {"metadata": meta, "status": youtube.upload_status(), "output": o}


@app.put("/api/projects/{pid}/youtube")
def put_youtube(pid: str, body: dict = Body(...)):
    proj = _proj_or_404(pid)
    if not proj.get("outputs"):
        raise HTTPException(400, "Generate a video first")
    o = proj["outputs"][-1]
    meta_path = OUTPUT_DIR / o["youtube"].replace("/media/output/", "")
    import json as _json
    meta = _json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    for k in ("title", "description", "tags", "category_id", "privacy"):
        if k in body:
            meta[k] = body[k]
    meta["title"] = str(meta.get("title", ""))[:100]
    from app.core import safe_io as _SIO     # the user's own edit of this file: replaced atomically (never half-written)
    _SIO.write_text_atomic(meta_path, _json.dumps(meta, indent=2))
    return meta


@app.post("/api/projects/{pid}/youtube/upload")
def upload_youtube(pid: str):
    proj = _proj_or_404(pid)
    st = youtube.upload_status()
    if not st["ready"]:
        raise HTTPException(400, "YouTube upload is not configured. " + st["help"])
    o = proj["outputs"][-1]

    def run(job: Job):
        import json as _json
        job.stage("upload")
        meta = _json.loads((OUTPUT_DIR / o["youtube"].replace("/media/output/", "")).read_text(encoding="utf-8"))
        thumb = OUTPUT_DIR / o["thumbnail"].replace("/media/output/", "") if o.get("thumbnail") else None
        return youtube.upload(Path(o["path"]), thumb, meta, job.log)

    job = Job("youtube", f"YouTube upload: {proj.get('title')}", {}, pid, [("upload", "Uploading (private)", 1)])
    return manager().submit(job, run, heavy=False).to_dict()


# ----------------------------------------------------------------------------- jobs
@app.get("/api/resources/lock")
def heavy_lock_status():
    """Who holds the machine-wide heavy-work slot (read-only)."""
    from app.core import heavylock
    return heavylock.status()


@app.get("/api/resources")
def resources():
    """The resource panel: live readings, who holds the heavy-work slot, active jobs and why any are waiting (read-only)."""
    from app.core import resource_panel
    return resource_panel.snapshot(manager().list(300))


@app.get("/api/jobs")
def list_jobs(limit: int = 100):
    return manager().list(limit)


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    j = manager().get(job_id)
    if not j:
        raise HTTPException(404, "Job not found")
    return j


@app.get("/api/jobs/{job_id}/log", response_class=PlainTextResponse)
def job_log(job_id: str, tail: int = 400):
    return manager().log_text(job_id, tail)


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    return {"cancelled": manager().cancel(job_id)}


@app.post("/api/jobs/{job_id}/stop-safely")
def stop_job_safely(job_id: str):
    """Stage 4: stop at the next safe point, keeping completed work (Resume continues it). Never kills anything."""
    return {"stopping": manager().stop_safely(job_id)}


@app.post("/api/jobs/{job_id}/retry")
def retry_job(job_id: str):
    """Retry / Resume (always started by the user, never automatically): reuses verified finished work."""
    j = manager().get(job_id)
    if not j:
        raise HTTPException(404, "Job not found")
    if j["kind"] == "generate" and j.get("project_id"):
        params = j.get("params") or {}
        return generate(j["project_id"], {"quality": params.get("quality"), "only_scene": params.get("only_scene")})
    if j["kind"] == "char_animation":
        return animate_preview(j.get("params") or {})
    if j["kind"] in ("char_previews", "env_previews"):
        return render_previews({"kind": "characters" if j["kind"] == "char_previews" else "environments",
                                "ids": (j.get("params") or {}).get("ids")})
    raise HTTPException(400, "This job type cannot be retried")


# ----------------------------------------------------------------------------- audio
@app.get("/api/audio/voices")
def voices():
    return tts.list_voices()


@app.post("/api/audio/voice-test")
def voice_test(body: dict = Body(...)):
    text = (body.get("text") or "Hello friends! Let's sing a happy song together!")[:200]
    check = safety.check_text(text)
    if not check["ok"]:
        raise HTTPException(400, "; ".join(check["issues"]))
    try:
        pitch = float(body["pitch"]) if body.get("pitch") else None
        if pitch is not None and not 0.6 <= pitch <= 1.8:
            raise HTTPException(400, "pitch must be between 0.6 and 1.8")
        url = pipeline.voice_test(body.get("voice", ""), text, int(body.get("rate", 0)), body.get("style", "bright"), pitch)
    except RuntimeError as exc:
        raise HTTPException(500, str(exc))
    return {"audio": url}


@app.get("/api/audio/sfx")
def sfx_list():
    return sfx.ensure_library()


# ----------------------------------------------------------------------------- media + SPA
for mount, path in (("/media/output", OUTPUT_DIR), ("/media/projects", PROJECTS_DIR), ("/media/assets", ASSETS_DIR),
                    ("/media/cache", CACHE_DIR)):
    app.mount(mount, StaticFiles(directory=str(path)), name=mount.strip("/").replace("/", "_"))
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-store"})

