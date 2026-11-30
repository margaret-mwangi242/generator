"""Story production pipeline (Story Creator mode).

Kept separate from the song pipeline (app/pipeline.py) so songs are unaffected.
Shares the proven pieces: speech engine, Blender runner, FFmpeg assembly, job system.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import time
from pathlib import Path

from app.audio import mixer, sfx, synth, tts, underscore
from app.content import safety, story_director as SD, story_engine as SE, story_timeline as ST, youtube
from app.core import library, projects
from app.core.config import CACHE_DIR, OUTPUT_DIR, QUALITY_PRESETS, load_settings, resolution_for, tool_path
from app.core.jobs import Job
from app.render import blender_runner as BR
from app.video import ffmpeg_tools as FF
from app.pipeline import _versioned

STORY_STAGES = [
    ("validate", "Checking inputs", 1), ("script", "Writing the story", 1), ("voice", "Recording narration & dialogue", 4),
    ("storyboard", "Directing scenes & timing", 1), ("music", "Music, sound effects & mix", 4),
    ("render", "Rendering 3D animation", 72), ("encode", "Encoding scenes", 6),
    ("assemble", "Assembling final MP4", 9), ("finish", "Thumbnail, subtitles & YouTube data", 2),
]

SHE_PITCH = [1.12, 1.3, 0.96, 1.42, 1.2]
HE_PITCH = [1.1, 0.88, 1.28, 1.45, 1.0]


def _h(obj) -> str:
    return hashlib.sha1(json.dumps(obj, sort_keys=True).encode()).hexdigest()[:16]


# ----------------------------------------------------------------------------- voices
def default_voices(cast: list[dict]) -> dict:
    """Assign Zira/David with distinct pitch/speed per character. The narrator keeps Zira's natural voice."""
    names = {v["name"]: v["id"] for v in tts.sapi_voices()}
    zira = names.get("Microsoft Zira Desktop") or next(iter(names.values()), "")
    david = names.get("Microsoft David Desktop") or zira
    voices = {"narrator": {"voice": zira, "pitch": 1.0, "rate": 0}}
    she = he = 0
    for i, c in enumerate(cast):
        if c.get("pronoun") == "he":
            voices[c["id"]] = {"voice": david, "pitch": HE_PITCH[he % len(HE_PITCH)] + (0.12 if i == 0 else 0.0),
                               "rate": -1 if i == 0 else 0}
            he += 1
        else:
            voices[c["id"]] = {"voice": zira, "pitch": SHE_PITCH[she % len(SHE_PITCH)] + (0.06 if i == 0 else 0.0),
                               "rate": -1 if i == 0 else 0}
            she += 1
    return voices


def voice_label(v: dict) -> str:
    name = (v.get("voice") or "").replace("sapi:", "").replace("Microsoft ", "").replace(" Desktop", "")
    pct = round((float(v.get("pitch", 1.0)) - 1.0) * 100)
    return f"{name or 'default'} · pitch {pct:+d}% · speed {int(v.get('rate', 0)):+d}"


# ----------------------------------------------------------------------------- project helpers
def ensure_story(proj: dict, regenerate: bool = False) -> dict:
    if regenerate or not proj.get("story") or not proj["story"].get("scenes"):
        s = proj["settings"]
        settings = {"idea": s.get("topic") or s.get("description") or s.get("title"), "title": s.get("title") or None,
                    "duration_minutes": s.get("story_minutes") or 3, "age_group": s.get("age_group", "3-5"),
                    "characters": s.get("characters") or [], "environment": s.get("environment"),
                    "seed": None if regenerate else s.get("seed"), "plot": s.get("plot")}
        story = SE.generate_story(settings)
        proj["story"] = story
        proj["title"] = story["title"]
        proj["timeline"] = None
        old = proj.get("voices") or {}
        proj["voices"] = {**default_voices(story["cast"]), **{k: v for k, v in old.items() if k in
                                                              {c["id"] for c in story["cast"]} | {"narrator"}}}
    return proj


def story_line_items(story: dict, voices: dict) -> list[dict]:
    items = []
    for l in SE.all_story_lines(story):
        v = voices.get(l["speaker"]) or voices.get("narrator") or {}
        items.append({"text": l["text"], "voice": v.get("voice", ""), "pitch": float(v.get("pitch", 1.0)),
                      "rate": int(v.get("rate", 0))})
    return items


def synthesize_story(story: dict, voices: dict, vdir: Path, log) -> list[dict]:
    """Per-line cache: only changed lines are re-recorded (editing one scene is quick)."""
    vdir.mkdir(parents=True, exist_ok=True)
    man_p = vdir / "manifest.json"
    man = json.loads(man_p.read_text()) if man_p.exists() else {}
    items = story_line_items(story, voices)
    keys = [_h(dict(it, timing=tts.TIMING_VERSION)) for it in items]   # new timing -> re-record
    todo = [(k, it) for k, it in zip(keys, items) if k not in man or not Path(man[k]["path"]).exists()]
    todo = list({k: it for k, it in todo}.items())
    if todo:
        log(f"Recording {len(todo)} of {len(items)} lines (others reused)")
        tmp = vdir / f"batch_{int(time.time())}"
        res = tts.synthesize([it for _, it in todo], tmp, log=log)
        for (k, _), r in zip(todo, res):
            dst = vdir / f"{k}.wav"
            shutil.move(r["path"], dst)
            man[k] = dict(r, path=str(dst))
        shutil.rmtree(tmp, ignore_errors=True)
        man_p.write_text(json.dumps(man), encoding="utf-8")
    return [man[k] for k in keys]


def direct_story(story: dict, tl: dict) -> list[dict]:
    lines_by_scene: dict[int, list] = {}
    for ln in tl["lines"]:
        lines_by_scene.setdefault(ln["scene_index"], []).append(ln)
    out = []
    for si, sc in enumerate(story["scenes"]):
        out.append(SD.direct_scene(sc, tl["scenes"][si], lines_by_scene.get(si, []), story["cast"]))
    return out


def transitions(story: dict) -> list[str]:
    """Transition INTO each rendered clip: title, scenes..., end."""
    out = ["fade"]
    prev = None
    for i, sc in enumerate(story["scenes"]):
        t = sc.get("transition", "auto")
        if t in (None, "", "auto"):
            t = "fade" if i == 0 else ("dissolve" if sc["environment"] == prev else ["circleopen", "radial", "wipeleft"][i % 3])
        out.append(t)
        prev = sc["environment"]
    out.append("fadewhite")
    return out


# ----------------------------------------------------------------------------- render specs
def _cdef(cid):
    c = library.character(cid)
    return {k: c[k] for k in ("id", "name", "species", "colors", "accessory") if k in c}


def _env(eid):
    e = library.environment(eid) or library.environment("forest")
    return {k: v for k, v in e.items() if k != "preview"}


def build_story_specs(proj, story, tl, directed, quality, cache_root, pdir, width, height, fps, engine, thumb):
    samples = QUALITY_PRESETS[quality]["samples"]
    seed = int(story.get("seed") or 1) % 100000
    trans = transitions(story)
    ts = load_settings().get("render", {}).get("transition_seconds", 0.5)
    hero = story["cast"][0]["id"]
    friends = [c["id"] for c in story["cast"][1:3]]
    units = []   # (kind, start, duration, payload)
    units.append(("title", 0.0, tl["title_end"], None))
    for si, sc in enumerate(story["scenes"]):
        units.append(("scene", tl["scenes"][si]["start"], tl["scenes"][si]["duration"], si))
    units.append(("end", tl["end_start"], tl["total"] - tl["end_start"], None))
    specs = []
    for ui, (kind, start, dur, si) in enumerate(units):
        nxt_trans = trans[ui + 1] if ui + 1 < len(units) else None
        extra = (ts if nxt_trans != "cut" else 1.0 / fps) if nxt_trans else 0.0
        f0, f1 = round(start * fps), round((start + dur) * fps)
        n_nom = max(1, f1 - f0)
        n = n_nom + (round(extra * fps) if nxt_trans else 0)
        base = {"index": ui + 1, "fps": fps, "frames": n, "nominal_frames": n_nom, "global_start": f0 / fps,
                "bpm": 96, "beats": 4, "width": width, "height": height, "engine": engine, "samples": samples,
                "seed": seed, "props": [], "overlays": [], "speech": [], "night": False,
                "title": story["title"], "title_card": False, "end_card": False}
        if kind == "title":
            env = story["scenes"][0]["environment"]
            spec = dict(base, id="story_title", kind="intro", environment=_env(env), title_card=True,
                        camera={"shot": "wide", "move": "dolly_in"}, props=[{"type": "butterflies"}],
                        characters=[{"def": _cdef(hero), "action": "wave", "expression": "excited", "sings": False}])
            if thumb is not None:
                tw, th = (1280, 720) if width >= height else ((720, 1280) if height > width else (1080, 1080))
                spec["thumbnail"] = {"path": str(thumb), "frame": max(1, n_nom - 2), "width": tw, "height": th}
        elif kind == "end":
            env = story["scenes"][-1]["environment"]
            spec = dict(base, id="story_end", kind="outro", environment=_env(env), end_card=True, end_text="The End",
                        camera={"shot": "wide", "move": "dolly_out"}, props=[{"type": "hearts"}],
                        characters=[{"def": _cdef(c), "action": "cheer" if j else "wave", "expression": "excited",
                                     "sings": False} for j, c in enumerate([hero] + friends)])
        else:
            sc = story["scenes"][si]
            d = directed[si]
            chars = []
            for j, cid in enumerate(d["cast_ids"]):
                segs = [{k: v for k, v in sg.items() if v is not None} for sg in d["segments"][cid]]
                chars.append({"def": _cdef(cid), "action": "idle", "expression": "happy", "position": list(d["positions"][j]),
                              "segments": segs, "speech": d["speech"][cid], "sings": False})
            spec = dict(base, id=f"story_{sc['id']}", kind="lyrics", environment=_env(sc["environment"]),
                        characters=chars, shots=d["shots"], props=sc.get("props", [])[:3],
                        night=sc.get("mood") == "sleepy")
        spec["hash"] = hashlib.sha1(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:16]
        spec["frames_dir"] = str(cache_root / "frames" / f"{quality}_{width}x{height}" / spec["id"])
        spec["blend_path"] = (str(pdir / "scenes" / f"{spec['id']}.blend")
                              if load_settings().get("render", {}).get("save_blend_files", True) else None)
        spec["transition_to_next"] = nxt_trans or "fade"
        specs.append(spec)
    return specs


def plan_story_sfx(story, tl) -> list[dict]:
    ev = [{"t": 0.4, "name": "chime", "gain": 0.55}]
    for si, sc in enumerate(story["scenes"]):
        st = tl["scenes"][si]["start"]
        if si > 0:
            ev.append({"t": max(0.0, st - 0.25), "name": "whoosh", "gain": 0.25})
        for k, name in enumerate(sc.get("sfx", [])[:2]):
            if name in sfx.SFX_INFO:
                ev.append({"t": st + 0.5 + k * 0.6, "name": name, "gain": 0.35})
    ev.append({"t": tl["end_start"] + 0.3, "name": "tada", "gain": 0.45})
    return ev


# ----------------------------------------------------------------------------- the job
def run_generate_story(job: Job) -> dict:
    pid = job.project_id
    quality = job.params.get("quality") or "draft"
    proj = projects.get(pid)
    if proj is None:
        raise RuntimeError("Project not found")
    pdir = projects.project_dir(pid)
    s = proj["settings"]
    prev_status = proj.get("status", "draft")
    if not job.params.get("only_scene"):
        proj["status"] = "generating"
        projects.save(proj)

    job.stage("validate")
    for tool in ("blender", "ffmpeg", "ffprobe"):
        if not tool_path(tool):
            raise RuntimeError(f"{tool} was not found. Open Settings and set its path.")
    if not (s.get("topic") or proj.get("story")):
        raise RuntimeError("Please type a story idea first")
    if quality not in QUALITY_PRESETS:
        raise RuntimeError(f"Unknown quality '{quality}'")

    job.stage("script")
    if proj.get("story") and proj["story"].get("scenes"):
        job.set_progress(1.0, "using your story")
    else:
        ensure_story(proj)
        job.log(f"Story written: {proj['story']['title']} ({len(proj['story']['scenes'])} scenes)")
    story = proj["story"]
    check = safety.check_project_inputs(s, SE.story_to_text(story))
    proj["safety"] = check
    if not check["ok"]:
        projects.save(proj)
        raise RuntimeError("Content check failed: " + "; ".join(check["issues"]))
    voices = proj.get("voices") or default_voices(story["cast"])
    for c in story["cast"]:
        voices.setdefault(c["id"], default_voices(story["cast"]).get(c["id"]))
    proj["voices"] = voices
    projects.save(proj)

    job.stage("voice", f"{sum(len(x['lines']) for x in story['scenes'])} lines")
    items = synthesize_story(story, voices, pdir / "audio" / "story_voice", job.log)
    job.log(f"Speech timing: {sum(len(i.get('visemes', [])) for i in items)} mouth shapes captured")

    job.stage("storyboard")
    tl = ST.compute_story_timeline(story, items)
    directed = direct_story(story, tl)
    proj["timeline"] = tl
    projects.save(proj)
    job.log(f"Story length {tl['total']:.1f} s, {len(story['scenes'])} scenes, "
            f"{sum(len(d['shots']) for d in directed)} camera shots")

    job.stage("music")
    adir = pdir / "audio"
    final_mix = adir / "story_mix.wav"
    mkey = _h({"tl": [(l["start"], l["text"]) for l in tl["lines"]], "items": [i["path"] for i in items],
               "moods": [s_.get("mood") for s_ in story["scenes"]], "sfx": [s_.get("sfx") for s_ in story["scenes"]],
               "vols": [s.get("music_volume"), s.get("voice_volume"), s.get("sfx_volume")]})
    marker = adir / "story_mix_key.txt"
    if final_mix.exists() and marker.exists() and marker.read_text() == mkey:
        job.log("Audio: reusing cached mix")
    else:
        segs = [{"start": sc_["start"], "end": sc_["end"], "mood": sc_["mood"]} for sc_ in tl["scenes"]]
        segs = [{"start": 0.0, "end": tl["title_end"], "mood": "happy"}] + segs + \
               [{"start": tl["end_start"], "end": tl["total"], "mood": "celebrate"}]
        song = underscore.compose_underscore(segs, tl["total"], int(story.get("seed") or 1) % 100000)
        job.set_progress(0.6, "mixing")
        narration = [{"path": it["path"], "line_index": i, "offset": 0.0} for i, it in enumerate(items)]
        mixed = mixer.mix(song, narration, tl, plan_story_sfx(story, tl), float(s.get("music_volume", 0.8)),
                          float(s.get("voice_volume", 1.0)), float(s.get("sfx_volume", 0.6)), duck=0.45)
        synth.write_wav(adir / "story_mix_raw.wav", mixed)
        FF.loudnorm(adir / "story_mix_raw.wav", final_mix, load_settings()["audio"].get("target_lufs", -16),
                    job.cancel_event, job.log)
        marker.write_text(mkey)

    job.stage("render")
    preset = QUALITY_PRESETS[quality]
    aspect = s.get("aspect", "16:9")
    width, height = resolution_for(quality, aspect)
    fps = preset["fps"] if quality == "draft" else int(s.get("fps") or preset["fps"])
    cache_root = CACHE_DIR / pid
    cache_root.mkdir(parents=True, exist_ok=True)
    thumb_tmp = cache_root / f"story_thumb_{quality}_{width}x{height}.jpg"
    engine = BR.choose_engine()
    specs = build_story_specs(proj, story, tl, directed, quality, cache_root, pdir, width, height, fps, engine, thumb_tmp)
    only = job.params.get("only_scene")           # scene preview: render just one scene
    if only:
        specs = [sp for sp in specs if sp["id"] == f"story_scene_{int(only):02d}"]
        if not specs:
            raise RuntimeError("Scene not found")
    clip_dir = cache_root / "clips" / f"{quality}_{width}x{height}"
    clip_dir.mkdir(parents=True, exist_ok=True)

    def clip_ok(sp):
        c, h = clip_dir / f"{sp['id']}.mp4", clip_dir / f"{sp['id']}.hash"
        return c.exists() and h.exists() and h.read_text() == sp["hash"]

    total_frames = sum(sp["frames"] for sp in specs)
    from app.core import estimate as EST
    est = total_frames * EST.seconds_per_frame(width, height, preset["samples"])
    need = sum(1 for sp in specs if not clip_ok(sp) and not BR.scene_done(sp))
    job.log(f"{need} of {len(specs)} scenes still need rendering (others are cached); {total_frames} frames in total "
            f"at {width}x{height} {fps} fps (rough estimate {est / 60:.0f} min on this laptop)")
    to_render = [sp for sp in specs if not clip_ok(sp) or (sp.get("thumbnail") and not thumb_tmp.exists())]
    if to_render:
        t0 = time.time()
        BR.render_scenes(to_render, cache_root, job.cancel_event, job.log,
                         lambda d, t, c: job.set_progress(d / t if t else None, f"{d}/{t} frames" + (f" - {c}" if c else "")))
        job.log(f"Render time {time.time() - t0:.0f} s")
        from app.core import estimate as EST
        EST.record(sum(sp["frames"] for sp in to_render), width, height, preset["samples"], time.time() - t0)
    (pdir / "scenes").mkdir(exist_ok=True)
    for sp in to_render:
        mid = Path(sp["frames_dir"]) / f"f_{max(1, sp['nominal_frames'] // 2):04d}.jpg"
        if mid.exists():
            shutil.copyfile(mid, pdir / "scenes" / f"{sp['id']}.jpg")

    job.stage("encode")
    for i, sp in enumerate(specs):
        job.check_cancel()
        if clip_ok(sp):
            continue
        FF.encode_frames(Path(sp["frames_dir"]), fps, clip_dir / f"{sp['id']}.mp4", sp["frames"], preset["crf"],
                         "veryfast", job.cancel_event, lambda _l: None,
                         on_progress=lambda f, i=i: job.set_progress((i + f) / len(specs), f"scene {i + 1}/{len(specs)}"))
        (clip_dir / f"{sp['id']}.hash").write_text(sp["hash"])
    if load_settings().get("render", {}).get("delete_frames_after_encode", True):
        for sp in specs:
            if clip_ok(sp):
                shutil.rmtree(sp["frames_dir"], ignore_errors=True)
    if only:
        clip = clip_dir / f"{specs[0]['id']}.mp4"
        prev_dir = CACHE_DIR / "previews"
        prev_dir.mkdir(exist_ok=True)
        dst = prev_dir / f"{pid}_{specs[0]['id']}.mp4"
        shutil.copyfile(clip, dst)
        p2 = projects.get(pid)
        if p2 and p2.get("status") == "generating":
            p2["status"] = prev_status if prev_status != "generating" else "draft"
            projects.save(p2)
        return {"preview": f"/media/cache/previews/{dst.name}?v={int(time.time())}", "scene": int(only)}

    job.stage("assemble")
    out_dir = OUTPUT_DIR / pid
    out_dir.mkdir(parents=True, exist_ok=True)
    sub_dir = pdir / "subtitles"
    sub_dir.mkdir(exist_ok=True)
    ass = sub_dir / f"story_{width}x{height}.ass"
    srt = sub_dir / "story.srt"
    FF.write_story_ass(tl, ass, width, height, story["cast"], load_settings().get("subtitles", {}).get("font", "Arial"))
    FF.write_srt(tl, srt)
    clips = [{"path": clip_dir / f"{sp['id']}.mp4", "duration": sp["nominal_frames"] / fps,
              "transition_to_next": sp["transition_to_next"],
              "transition_seconds": (sp["frames"] - sp["nominal_frames"]) / fps} for sp in specs]
    total = sum(c["duration"] for c in clips)
    name = f"{projects.slugify(story['title'], 40)}_{quality}_{aspect.replace(':', 'x')}"
    out_path = _versioned(out_dir / f"{name}.mp4")
    burn = s.get("subtitles", True) and load_settings().get("subtitles", {}).get("burn_in", True)
    FF.assemble(clips, final_mix, out_path, fps, total, preset["crf"], preset["x264_preset"], ass if burn else None,
                srt, job.cancel_event, job.log, on_progress=lambda f: job.set_progress(f, f"{int(f * total)}/{int(total)} s"))

    job.stage("finish")
    info = FF.probe(out_path)
    if not info["has_video"] or not info["has_audio"]:
        raise RuntimeError("The output MP4 is missing its video or audio stream")
    thumb = out_path.with_name(out_path.stem + "_thumbnail.jpg")
    if thumb_tmp.exists():
        shutil.copyfile(thumb_tmp, thumb)
    else:
        FF.extract_thumbnail(out_path, thumb, 2.0, 1280 if width >= height else 720)
    meta = youtube.build_story_metadata(proj, info["duration"], aspect)
    meta_path = out_path.with_name(out_path.stem + "_youtube.json")
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    srt_out = out_path.with_name(out_path.stem + "_subtitles.srt")
    shutil.copyfile(srt, srt_out)
    from app.video import qc as QC
    job.set_progress(0.5, "quality check")
    qc = QC.run_qc(out_path, total, width, height, srt_out if s.get("subtitles", True) else None, thumb, meta_path,
                   bool(burn))
    job.log("Quality check: " + qc["summary"])
    rel = lambda p: "/media/output/" + p.relative_to(OUTPUT_DIR).as_posix()
    output = {"job_id": job.id, "mode": "story", "quality": quality, "aspect": aspect, "width": width, "height": height,
              "fps": fps, "duration": round(info["duration"], 2), "size": info["size"],
              "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "video": rel(out_path),
              "thumbnail": rel(thumb) if thumb.exists() else None, "youtube": rel(meta_path), "path": str(out_path),
              "engine": engine, "qc": qc}
    projects.add_output(pid, output)
    if not qc["passed"]:
        fails = [f"{c['name']}: {c['detail']} -> {c['fix']}" for c in qc["checks"] if c["status"] == "fail"]
        raise RuntimeError("Quality check failed (video kept for inspection): " + " | ".join(fails))
    job.log(f"Finished: {out_path} ({info['duration']:.1f} s, {info['size'] / 1e6:.1f} MB)")
    return output
