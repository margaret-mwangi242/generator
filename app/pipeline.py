"""Production pipeline: one call turns a project into a finished MP4.

Stages (all resumable - finished work is cached and reused on retry):
validate -> lyrics -> voice -> storyboard/timing -> music & mix -> 3D render
-> encode scenes -> assemble MP4 -> thumbnail / subtitles / YouTube metadata.
"""
from __future__ import annotations

import hashlib
import json
import os

import numpy as np
import shutil
import time
from pathlib import Path

from app.audio import mixer, music, sfx, synth, tts
from app.content import lyrics as L
from app.content import rhyme_engine, safety, storyboard as SB, timeline as TL, youtube
from app.core import library, projects
from app.core import safe_io as SIO
from app.core.config import (CACHE_DIR, OUTPUT_DIR, QUALITY_PRESETS, load_settings, resolution_for, tool_path)
from app.core.jobs import Job
from app.render import blender_runner as BR
from app.video import ffmpeg_tools as FF

GENERATE_STAGES = [
    ("validate", "Checking inputs", 1), ("lyrics", "Writing lyrics", 1), ("voice", "Recording narration", 3),
    ("storyboard", "Storyboard & timing", 1), ("music", "Composing music & mixing audio", 5),
    ("render", "Rendering 3D animation", 70), ("encode", "Encoding scenes", 6),
    ("assemble", "Assembling final MP4", 10), ("finish", "Thumbnail, subtitles & YouTube data", 3),
]


# ----------------------------------------------------------------------------- project preparation
def ensure_lyrics(proj: dict, regenerate: bool = False) -> dict:
    if regenerate or not proj.get("lyrics") or not L.all_lines(proj["lyrics"]):
        s = dict(proj["settings"])
        if regenerate and proj.get("lyrics"):
            s["seed"] = (int(s.get("seed") or 1) * 7919 + int(time.time())) % 1_000_000_000
            proj["settings"]["seed"] = s["seed"]
        ly = rhyme_engine.generate_lyrics(s)
        proj["lyrics"] = ly
        proj["title"] = ly["title"]
        proj["storyboard"] = None
        proj["timeline"] = None
    return proj


def music_style_for(proj: dict) -> str:
    s = proj["settings"]
    if s.get("music_style") and s["music_style"] != "auto":
        return s["music_style"]
    sb = proj.get("storyboard") or {}
    ly = proj.get("lyrics") or {}
    cat = sb.get("category") or ly.get("category") or "nursery_rhyme"
    env = sb.get("environment") or ly.get("environment") or "garden"
    return music.auto_style(cat, env)


def ensure_storyboard(proj: dict, rebuild: bool = False, speech: list[float] | None = None,
                      speech_detail: list[dict] | None = None) -> dict:
    ly = proj["lyrics"]
    n_lines = len(L.all_lines(ly))
    sb = proj.get("storyboard")
    needs = rebuild or not sb or SB.validate_storyboard(sb, n_lines)
    if not needs:
        covered = sorted(i for s in sb["scenes"] if s["kind"] == "lyrics" for i in range(s["line_start"], s["line_end"] + 1))
        needs = covered != list(range(n_lines))
    if needs:
        settings = dict(proj["settings"])
        sb = SB.build_storyboard(ly, settings)
    proj["storyboard"] = sb
    style = music_style_for(proj)
    tl = TL.compute_timeline(ly, style, speech, proj["settings"].get("age_group", "3-5"), speech_detail)
    proj["timeline"] = tl
    ts = load_settings().get("render", {}).get("transition_seconds", 0.5)
    SB.apply_timeline(sb, tl, ts)
    return proj


def lyrics_text_of(proj) -> str:
    return L.lyrics_to_text(proj["lyrics"]) if proj.get("lyrics") else ""


# ----------------------------------------------------------------------------- generate
def _versioned(path: Path) -> Path:
    """Never overwrite a finished video: add _v2, _v3..."""
    if not path.exists():
        return path
    k = 2
    while True:
        cand = path.with_name(f"{path.stem}_v{k}{path.suffix}")
        if not cand.exists():
            return cand
        k += 1


def _encode_clip_checked(frames_dir: Path, fps: int, clip: Path, hash_path: Path, h: str, n_frames: int, crf: int,
                         cancel, on_progress=None):
    """Stage 4: a cached scene clip is encoded to a temporary name, its frame count checked, forced to disk and put
    in place; only then is its hash written (atomically), so an interrupted encode never looks finished."""
    from app.video import verify as VER
    tmp = clip.with_name(f"{clip.stem}.partial{clip.suffix}")
    FF.encode_frames(Path(frames_dir), fps, tmp, n_frames, crf, "veryfast", cancel, lambda _l: None,
                     on_progress=on_progress)
    SIO.crashpoint("clip:after_encode")
    probs = VER.verify_video(tmp, frames=n_frames, fps=fps, full_decode=False)
    if probs:
        raise RuntimeError(f"Clip {clip.stem} failed its check (kept as {tmp.name}): " + "; ".join(probs))
    SIO.fsync_file(tmp)
    hash_path.unlink(missing_ok=True)
    os.replace(tmp, clip)                 # cache file (not a deliverable): a stale clip with another hash is replaced
    SIO.crashpoint("clip:after_replace")
    SIO.write_text_atomic(hash_path, h)


def _assemble_checked(clips, audio: Path, base: Path, fps: int, total: float, crf: int, x264_preset: str, ass, srt,
                      job, width: int, height: int, owner: dict) -> Path:
    """Stage 4: assemble into a GENERATOR-owned temporary file, verify it fully (streams, size, fps, duration, every
    frame decodes), force it to disk, then publish it as `base` or a versioned name - nothing is overwritten."""
    from app.video import verify as VER
    tmp = SIO.claim_temp(base, owner, job.log)
    FF.assemble(clips, audio, tmp, fps, total, crf, x264_preset, ass, srt, job.cancel_event, job.log,
                on_progress=lambda f: job.set_progress(f, f"{int(f * total)}/{int(total)} s"))
    job.log("Verifying the assembled MP4 (every frame is decoded)")
    probs = VER.verify_video(tmp, fps=fps, width=width, height=height, need_audio=True)
    if not probs:
        d = FF.probe(tmp).get("duration", 0)
        if abs(d - total) > 1.0:
            probs.append(f"duration {d:.2f} s instead of {total:.2f} s")
    if probs:
        raise RuntimeError(f"The assembled MP4 failed verification and was not published (kept as {tmp.name}): "
                           + "; ".join(probs))
    return SIO.promote(tmp, base, job.log)


def _publish_sidecars(out_path: Path, thumb_tmp: Path, meta: dict, srt: Path, srt_suffix: str, thumb_at: float,
                      width: int, height: int, log, reused: bool = False):
    """Thumbnail, YouTube data and subtitles next to a video. Stage 4: never overwritten - an identical existing file is
    kept, a different one gets a versioned name; when the video itself was reused, existing sidecars are kept."""
    thumb = out_path.with_name(out_path.stem + "_thumbnail.jpg")
    meta_path = out_path.with_name(out_path.stem + "_youtube.json")
    srt_out = out_path.with_name(out_path.stem + srt_suffix)
    if not (reused and thumb.exists()):
        if thumb_tmp.exists():
            thumb = SIO.copy_deliverable(thumb_tmp, thumb, log)
        else:
            t = thumb.with_name(f"{thumb.stem}.{os.getpid()}.tmp{thumb.suffix}")
            FF.extract_thumbnail(out_path, t, thumb_at, 1280 if width >= height else 720)
            if t.exists():
                thumb = SIO.promote(t, thumb, log)
    if not (reused and meta_path.exists()):
        meta_path = SIO.write_deliverable_text(meta_path, json.dumps(meta, indent=2), log)
    if not (reused and srt_out.exists()):
        srt_out = SIO.copy_deliverable(srt, srt_out, log)
    return thumb, meta_path, srt_out


def _add_output_once(pid: str, output: dict):
    """Record an output; a resumed job that reused an already-recorded video does not add a duplicate entry."""
    p = projects.get(pid)
    if p and any(o.get("path") == output.get("path") for o in p.get("outputs", [])):
        p["status"] = "complete"
        projects.save(p)
        return
    projects.add_output(pid, output)


def _hash(obj) -> str:
    return hashlib.sha1(json.dumps(obj, sort_keys=True).encode()).hexdigest()[:16]


def make_sung_vocals(tl: dict, items: list[dict], events: list[dict], out_dir: Path, shift: int, log) -> list[dict]:
    """Option A: re-pitch each spoken line onto its melody notes (NOT genuine singing).

    Updates the timeline lines in place (words/visemes re-timed, voice_offset 0) and returns
    narration items for the mixer."""
    from app.audio import singstyle as SS
    out_dir.mkdir(parents=True, exist_ok=True)
    notes = [e for e in events if "line" in e]
    voice = np.concatenate([synth.read_wav(it["path"])[0] for it in items]) if items else np.zeros(1)
    vf0 = SS.measure_pitch(voice) or 180.0
    transpose = SS.vocal_transpose(notes, vf0, shift)
    log(f"Singing-style vocals: voice pitch {vf0:.0f} Hz, melody transposed {transpose:+d} semitones")
    narration = []
    for i, ln in enumerate(tl["lines"]):
        if i >= len(items):
            break
        x, _ = synth.read_wav(items[i]["path"])
        r = SS.sing_line(x, items[i].get("words", []), items[i].get("visemes", []), ln["text"],
                         [n for n in notes if n["line"] == i], ln["start"], ln["end"] - ln["start"], transpose)
        p = out_dir / f"sung_{i:03d}.wav"
        synth.write_wav(p, r["audio"])
        ln["words"], ln["visemes"], ln["voice_offset"] = r["words"], r["visemes"], 0.0
        loud = np.where(np.abs(r["audio"]) > 0.02)[0]
        ln["speech"] = round(float(loud[-1]) / synth.SR, 3) if len(loud) else ln["speech"]   # sung length
        narration.append({"path": str(p), "line_index": i, "offset": 0.0})
    (out_dir / "timing.json").write_text(json.dumps([{"words": l.get("words", []), "visemes": l.get("visemes", []),
                                                      "speech": l.get("speech")}
                                                     for l in tl["lines"]]), encoding="utf-8")
    return narration


def genuine_singing_vocals(job: Job, tl: dict, events: list[dict], out_dir: Path, proj: dict) -> list[dict]:
    """Genuine singing (OpenUtau + Chiaki), manual-export workflow.

    Writes the song as an OpenUtau project, opens OpenUtau and WAITS (cancellable) until the
    user exports File > Export Audio > Mixdown To Wav File to out_dir/song.wav. OpenUtau has
    no reliable command-line render, so this one click is required."""
    import subprocess
    from app.audio import openutau_bridge as OB
    st = OB.status()
    if not st["ready"]:
        raise RuntimeError("Genuine singing needs OpenUtau + the Chiaki voicebank in tools/openutau "
                           "(see documentation/SINGING.md). Choose 'Singing-style' instead.")
    out_dir.mkdir(parents=True, exist_ok=True)
    ustx = out_dir / "song.ustx"
    lines = [{"text": ln["text"], "notes": [e for e in events if e.get("line") == ln["index"]]} for ln in tl["lines"]]
    info = OB.write_ustx(ustx, lines, tl["bpm"], st["chiaki"], (proj.get("lyrics") or {}).get("title", "GENERATOR song"))
    key = hashlib.sha1(ustx.read_bytes()).hexdigest()[:12]
    vocal = out_dir / f"vocal_{key}.wav"
    if vocal.exists():
        job.log(f"Genuine singing: reusing your exported vocal ({vocal.name})")
    else:
        export = out_dir / "song.wav"
        keyf = out_dir / "song.key"
        matches = export.exists() and keyf.exists() and keyf.read_text().strip() == key
        if export.exists() and not matches:
            export.replace(out_dir / f"song_previous_{int(time.time())}.wav")   # export of an older song version
        keyf.write_text(key)
        if not matches:
            OB.open_in_openutau(ustx)
            job.log(f"Opened OpenUtau with {ustx}")
        msg = f"waiting for your export: OpenUtau > File > Export Audio > Mixdown To Wav File > save as {export}"
        job.set_progress(None, msg)
        job.log(msg)
        deadline = time.time() + 3 * 3600
        size = -1
        while True:
            job.check_cancel()
            if time.time() > deadline:
                raise RuntimeError(f"No vocal was exported within 3 hours. Export to {export} and press Retry.")
            if export.exists():
                cur = export.stat().st_size
                if cur == size and cur > 10000:
                    break
                size = cur
            time.sleep(3)
        res = subprocess.run([tool_path("ffmpeg"), "-y", "-loglevel", "error", "-i", str(export), "-ac", "1", "-ar", "44100",
                              "-c:a", "pcm_s16le", str(vocal)], capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError("Could not read the exported WAV: " + res.stderr[-300:])
        job.log(f"Genuine singing: vocal received ({vocal.name})")
    x, _ = synth.read_wav(vocal)
    if len(x) < synth.SR or float(np.max(np.abs(x))) < 0.01:
        raise RuntimeError("The exported vocal is empty or silent - check that the Chiaki track rendered in OpenUtau, then export again.")
    for ln, t in zip(tl["lines"], info["lines"]):
        st0 = ln["start"]
        ln["words"] = [{"t": round(w["t"] - st0, 4), "text": w["text"]} for w in t["words"]]
        ln["visemes"] = [dict(v, t=round(v["t"] - st0, 4)) for v in OB.sung_visemes(t["notes"])]
        ln["voice_offset"] = 0.0
        if t["notes"]:
            ln["speech"] = round(max(n["t"] + n["dur"] for n in t["notes"]) - st0, 3)
    (out_dir / "timing.json").write_text(json.dumps([{"words": l.get("words", []), "visemes": l.get("visemes", []),
                                                      "speech": l.get("speech")} for l in tl["lines"]]), encoding="utf-8")
    return [{"path": str(vocal), "line_index": 0, "offset": -tl["lines"][0]["start"]}]


def apply_sung_timing(tl: dict, out_dir: Path) -> bool:
    """Re-apply cached singing-style timing to a freshly computed timeline."""
    f = out_dir / "timing.json"
    if not f.exists():
        return False
    data = json.loads(f.read_text(encoding="utf-8"))
    if len(data) != len(tl["lines"]):
        return False
    for ln, d in zip(tl["lines"], data):
        ln["words"], ln["visemes"], ln["voice_offset"] = d["words"], d["visemes"], 0.0
        if d.get("speech"):
            ln["speech"] = d["speech"]
    return True


def run_generate(job: Job) -> dict:
    pid = job.project_id
    quality = job.params.get("quality") or "draft"
    proj = projects.get(pid)
    if proj is None:
        raise RuntimeError("Project not found")
    pdir = projects.project_dir(pid)
    s = proj["settings"]
    proj["status"] = "generating"
    projects.save(proj)

    # 1 ---------------------------------------------------------------- validate
    job.stage("validate")
    for tool in ("blender", "ffmpeg", "ffprobe"):
        if not tool_path(tool):
            raise RuntimeError(f"{tool} was not found. Open Settings and set its path.")
    free_gb = shutil.disk_usage(OUTPUT_DIR).free / 1e9
    if free_gb < 1.0:
        raise RuntimeError(f"Only {free_gb:.1f} GB of disk space left - free some space first")
    if quality not in QUALITY_PRESETS:
        raise RuntimeError(f"Unknown quality '{quality}'")
    if not (s.get("topic") or s.get("title") or proj.get("lyrics")):
        raise RuntimeError("Please enter a topic, a title or your own lyrics")
    check = safety.check_project_inputs(s, lyrics_text_of(proj))
    proj["safety"] = check
    if not check["ok"]:
        projects.save(proj)
        raise RuntimeError("Content check failed: " + "; ".join(check["issues"]))
    for w in check["warnings"]:
        job.log("Content warning: " + w)
    job.set_progress(1.0)

    # 2 ---------------------------------------------------------------- lyrics
    job.stage("lyrics")
    if proj.get("lyrics") and L.all_lines(proj["lyrics"]):
        job.set_progress(1.0, "using your lyrics")
    else:
        ensure_lyrics(proj)
        job.log("Generated lyrics: " + proj["lyrics"]["title"])
        check = safety.check_text(lyrics_text_of(proj))
        if not check["ok"]:
            raise RuntimeError("Generated lyrics failed the content check: " + "; ".join(check["issues"]))
    projects.save(proj)
    lines = [l["text"] for l in L.all_lines(proj["lyrics"])]
    if len(lines) > 80:
        raise RuntimeError("Lyrics are too long (max 80 lines)")

    # 3 ---------------------------------------------------------------- voice
    speech = None
    speech_detail = None
    narration = []
    genuine = s.get("vocal_mode") == "openutau"
    if s.get("narration", True) and not genuine:
        job.stage("voice", f"{len(lines)} lines")
        vdir = pdir / "audio" / "voice"
        key = _hash({"lines": lines, "voice": s.get("voice"), "rate": s.get("voice_rate", 0), "style": s.get("voice_style"),
                     "timing": tts.TIMING_VERSION})
        manifest = vdir / "manifest.json"
        cached = None
        if manifest.exists():
            try:
                cached = json.loads(manifest.read_text())
            except json.JSONDecodeError:
                cached = None
        if (cached and cached.get("key") == key and all(Path(x["path"]).exists() for x in cached["items"])
                and all("visemes" in x for x in cached["items"])):
            items = cached["items"]
            job.log("Narration: reusing cached recordings")
        else:
            if vdir.exists():
                shutil.rmtree(vdir)
            items = tts.synthesize(lines, vdir, s.get("voice") or "", int(s.get("voice_rate") or 0),
                                   s.get("voice_style") or "bright", job.log)
            manifest.write_text(json.dumps({"key": key, "items": items}), encoding="utf-8")
        speech = [x["duration"] for x in items]
        speech_detail = [{"words": x.get("words", []), "visemes": x.get("visemes", [])} for x in items]
        narration = [{"path": x["path"], "line_index": i} for i, x in enumerate(items)]
        n_vis = sum(len(d["visemes"]) for d in speech_detail)
        job.log(f"Narration timing: {n_vis} mouth shapes, {sum(len(d['words']) for d in speech_detail)} words captured")
        job.set_progress(1.0)
    else:
        job.skip("voice", "vocals come from OpenUtau (genuine singing)" if genuine else "narration switched off")

    # 4 ---------------------------------------------------------------- storyboard & timing
    job.stage("storyboard")
    ensure_storyboard(proj, speech=speech, speech_detail=speech_detail)
    projects.save(proj)
    tl = proj["timeline"]
    sb = proj["storyboard"]
    job.log(f"Timeline: {len(sb['scenes'])} scenes, {tl['total']:.1f} s at {tl['bpm']} BPM")

    # 5 ---------------------------------------------------------------- music & mix
    job.stage("music", music_style_for(proj))
    adir = pdir / "audio"
    adir.mkdir(exist_ok=True)
    style = music_style_for(proj)
    key = None if s.get("music_key") in (None, "", "auto") else s["music_key"]
    mix_key = _hash({"tl": tl, "style": style, "key": key, "seed": s.get("seed"), "melody": s.get("melody", True),
                     "narr": [n["path"] for n in narration], "speech": speech,
                     "vocal": [s.get("vocal_mode", "spoken"), s.get("vocal_shift", 0)], "vols": [s.get("music_volume"),
                     s.get("voice_volume"), s.get("sfx_volume")], "sfx": s.get("sfx", True), "sb": sb["scenes"]})
    final_mix = adir / "final_mix.wav"
    mix_marker = adir / "mix_key.txt"
    if final_mix.exists() and mix_marker.exists() and mix_marker.read_text() == mix_key:
        job.log("Audio: reusing cached mix")
        if (narration and s.get("vocal_mode") == "singing_style" and apply_sung_timing(tl, adir / "sung")) or                 (genuine and apply_sung_timing(tl, adir / "openutau")):
            SB.apply_timeline(sb, tl, load_settings().get("render", {}).get("transition_seconds", 0.5))
            proj["timeline"], proj["storyboard"] = tl, sb
            projects.save(proj)
    else:
        song, _events = music.compose(tl, style, key, int(s.get("seed") or 1), bool(s.get("melody", True)),
                                      bool(narration) or genuine)
        if genuine:
            narration = genuine_singing_vocals(job, tl, _events, adir / "openutau", proj)
            SB.apply_timeline(sb, tl, load_settings().get("render", {}).get("transition_seconds", 0.5))
            proj["timeline"], proj["storyboard"] = tl, sb
            projects.save(proj)
        if narration and s.get("vocal_mode") == "singing_style":
            job.set_progress(0.3, "singing-style vocals (pitch-controlled speech)")
            narration = make_sung_vocals(tl, items, _events, adir / "sung", int(s.get("vocal_shift") or 0), job.log)
            SB.apply_timeline(sb, tl, load_settings().get("render", {}).get("transition_seconds", 0.5))
            proj["timeline"], proj["storyboard"] = tl, sb
            projects.save(proj)
        job.set_progress(0.5, "mixing")
        synth.write_wav(adir / "music.wav", song)
        events = mixer.plan_sfx(sb, tl) if s.get("sfx", True) else []
        mixed = mixer.mix(song, narration, tl, events, float(s.get("music_volume", 0.8)),
                          float(s.get("voice_volume", 1.0)), float(s.get("sfx_volume", 0.6)))
        synth.write_wav(adir / "mix_raw.wav", mixed)
        job.set_progress(0.8, "loudness normalisation")
        FF.loudnorm(adir / "mix_raw.wav", final_mix, load_settings()["audio"].get("target_lufs", -16), job.cancel_event, job.log)
        mix_marker.write_text(mix_key)
    job.set_progress(1.0)

    # 6 ---------------------------------------------------------------- render
    job.stage("render")
    preset = QUALITY_PRESETS[quality]
    aspect = s.get("aspect", "16:9")
    width, height = resolution_for(quality, aspect)
    fps = int(s.get("fps") or preset["fps"]) if quality != "draft" else preset["fps"]
    cache_root = CACHE_DIR / pid
    cache_root.mkdir(parents=True, exist_ok=True)
    thumb_tmp = cache_root / f"thumb_{quality}_{width}x{height}.jpg"
    engine = BR.choose_engine()
    specs = BR.build_specs(proj, quality, cache_root, pdir, width, height, fps, engine, thumb_tmp)
    clip_dir = cache_root / "clips" / f"{quality}_{width}x{height}"
    clip_dir.mkdir(parents=True, exist_ok=True)

    def clip_ok(spec):
        c = clip_dir / f"{spec['id']}.mp4"
        h = clip_dir / f"{spec['id']}.hash"
        return c.exists() and h.exists() and h.read_text() == spec["hash"]

    to_render = [sp for sp in specs if not clip_ok(sp) or (sp.get("thumbnail") and not thumb_tmp.exists())]
    job.log(f"Rendering {len(to_render)} of {len(specs)} scenes at {width}x{height} {fps} fps with {engine}")
    if to_render:
        started = time.time()

        def on_prog(done, total, current):
            el = time.time() - started
            job.set_progress(done / total if total else None, f"{done}/{total} frames" + (f" - {current}" if current else ""))

        used = BR.render_scenes(to_render, cache_root, job.cancel_event, job.log, on_prog)
        job.log(f"Render engine used: {used}; render time {time.time() - started:.0f} s")
        from app.core import estimate as EST
        EST.record(sum(sp["frames"] for sp in to_render), width, height, preset["samples"], time.time() - started)
    else:
        job.set_progress(1.0, "all scenes cached")
    # scene thumbnails for the Video Studio scene list
    (pdir / "scenes").mkdir(exist_ok=True)
    for sp in to_render:
        d = Path(sp["frames_dir"])
        mid = d / f"f_{max(1, sp['nominal_frames'] // 2):04d}.jpg"
        if mid.exists():
            shutil.copyfile(mid, pdir / "scenes" / f"{sp['id']}.jpg")

    # 7 ---------------------------------------------------------------- encode clips
    job.stage("encode")
    for i, sp in enumerate(specs):
        job.check_cancel()
        if clip_ok(sp):
            continue
        _encode_clip_checked(Path(sp["frames_dir"]), fps, clip_dir / f"{sp['id']}.mp4", clip_dir / f"{sp['id']}.hash",
                             sp["hash"], sp["frames"], preset["crf"], job.cancel_event,
                             on_progress=lambda f, i=i: job.set_progress((i + f) / len(specs), f"scene {i + 1}/{len(specs)}"))
        job.set_progress((i + 1) / len(specs), f"scene {i + 1}/{len(specs)}")
    if load_settings().get("render", {}).get("delete_frames_after_encode", True):
        for sp in specs:
            if clip_ok(sp):
                shutil.rmtree(sp["frames_dir"], ignore_errors=True)

    # 8 ---------------------------------------------------------------- assemble
    job.stage("assemble")
    out_dir = OUTPUT_DIR / pid
    out_dir.mkdir(parents=True, exist_ok=True)
    sub_dir = pdir / "subtitles"
    sub_dir.mkdir(exist_ok=True)
    ass = sub_dir / f"subs_{width}x{height}.ass"
    srt = sub_dir / "lyrics.srt"
    FF.write_ass(tl, ass, width, height, load_settings().get("subtitles", {}).get("font", "Arial"))
    FF.write_srt(tl, srt)
    clips = []
    for i, sp in enumerate(specs):
        nxt = sb["scenes"][i + 1] if i + 1 < len(sb["scenes"]) else None
        clips.append({"path": clip_dir / f"{sp['id']}.mp4", "duration": sp["nominal_frames"] / fps,
                      "transition_to_next": (nxt or {}).get("transition", "fade"),
                      "transition_seconds": ((sp["frames"] - sp["nominal_frames"]) / fps) if nxt else 0})
    total = sum(c["duration"] for c in clips)
    name = f"{projects.slugify(proj['lyrics']['title'], 40)}_{quality}_{aspect.replace(':', 'x')}"
    burn = s.get("subtitles", True) and load_settings().get("subtitles", {}).get("burn_in", True)
    out_path = _assemble_checked(clips, final_mix, out_dir / f"{name}.mp4", fps, total, preset["crf"],
                                 preset["x264_preset"], ass if burn else None, srt, job, width, height,
                                 {"kind": "song_final", "project": pid, "job": job.id, "target": f"{name}.mp4"})

    # 9 ---------------------------------------------------------------- finish
    job.stage("finish")
    info = FF.probe(out_path)
    if not info["has_video"] or not info["has_audio"]:
        raise RuntimeError("The output MP4 is missing its video or audio stream")
    if abs(info["duration"] - total) > 1.0:
        job.log(f"Warning: duration {info['duration']:.2f}s differs from timeline {total:.2f}s")
    thumb, meta_path, srt_out = _publish_sidecars(out_path, thumb_tmp, youtube.build_metadata(proj, info["duration"], aspect),
                                                  srt, "_lyrics.srt", min(2.0, total / 2), width, height, job.log)
    from app.video import qc as QC
    job.set_progress(0.5, "quality check")
    qc = QC.run_qc(out_path, total, width, height, srt_out if s.get("subtitles", True) else None, thumb, meta_path,
                   bool(burn))
    job.log("Quality check: " + qc["summary"])
    rel = lambda p: "/media/output/" + p.relative_to(OUTPUT_DIR).as_posix()
    output = {"job_id": job.id, "quality": quality, "aspect": aspect, "width": width, "height": height, "fps": fps,
              "duration": round(info["duration"], 2), "size": info["size"], "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
              "video": rel(out_path), "thumbnail": rel(thumb) if thumb.exists() else None, "youtube": rel(meta_path),
              "path": str(out_path), "engine": engine, "qc": qc}
    _add_output_once(pid, output)
    if not qc["passed"]:
        fails = [f"{c['name']}: {c['detail']} -> {c['fix']}" for c in qc["checks"] if c["status"] == "fail"]
        raise RuntimeError("Quality check failed (video kept for inspection): " + " | ".join(fails))
    job.log(f"Finished: {out_path} ({info['duration']:.1f} s, {info['size'] / 1e6:.1f} MB)")
    return output


def fail_project(pid: str, status: str = "failed"):
    """A generate job ended without a video: "failed", or "stopped" (Stage 4 safe stop - Resume continues it)."""
    proj = projects.get(pid)
    if proj and proj.get("status") == "generating":
        proj["status"] = status
        projects.save(proj)


# ----------------------------------------------------------------------------- studio jobs
def run_character_previews(job: Job) -> dict:
    from app.core.config import PREVIEW_DIR
    ids = job.params.get("ids") or [c["id"] for c in library.characters()]
    items = []
    for cid in ids:
        c = library.character(cid)
        if c:
            cdef = {k: c[k] for k in ("id", "name", "species", "colors", "accessory") if k in c}
            items.append({"def": cdef, "path": str(PREVIEW_DIR / "characters" / f"{cid}.png"), "width": 400,
                          "height": 400, "fps": 12, "engine": BR.choose_engine(), "samples": 12, "pose": "wave"})
    job.stage("render", f"{len(items)} characters")
    BR.render_previews("character_previews", items, CACHE_DIR, job.cancel_event, job.log)
    return {"count": len(items)}


def run_environment_previews(job: Job) -> dict:
    from app.core.config import PREVIEW_DIR
    ids = job.params.get("ids") or [e["id"] for e in library.environments()]
    items = []
    for eid in ids:
        e = library.environment(eid)
        if e:
            e = {k: v for k, v in e.items() if k != "preview"}
            items.append({"environment": e, "path": str(PREVIEW_DIR / "environments" / f"{eid}.png"), "width": 640,
                          "height": 360, "fps": 12, "engine": BR.choose_engine(), "samples": 12,
                          "night": job.params.get("night", False)})
    job.stage("render", f"{len(items)} environments")
    BR.render_previews("environment_previews", items, CACHE_DIR, job.cancel_event, job.log)
    return {"count": len(items)}


def run_character_animation(job: Job) -> dict:
    cid = job.params["character"]
    action = job.params.get("action", "dance")
    env_id = job.params.get("environment", "playground")
    c = library.character(cid)
    if not c:
        raise RuntimeError("Unknown character")
    if action not in library.ACTIONS:
        raise RuntimeError("Unknown action")
    out_dir = CACHE_DIR / "previews"
    out_dir.mkdir(parents=True, exist_ok=True)
    fps, secs = 12, 3.0
    n = int(fps * secs)
    env = {k: v for k, v in library.environment(env_id).items() if k != "preview"}
    cdef = {k: c[k] for k in ("id", "name", "species", "colors", "accessory") if k in c}
    spec = {"id": f"anim_{cid}_{action}", "index": 0, "kind": "lyrics", "fps": fps, "frames": n, "nominal_frames": n,
            "global_start": 0.0, "bpm": 112, "width": 480, "height": 360, "engine": BR.choose_engine(), "samples": 8,
            "environment": env, "night": False, "seed": 4,
            "characters": [{"def": cdef, "action": action, "expression": "excited", "sings": True}],
            "camera": {"shot": "medium", "move": "orbit"}, "props": [], "overlays": [],
            "speech": [{"start": 0.3, "end": 1.8, "syllables": 7}], "title_card": False, "end_card": False}
    spec["hash"] = _hash(spec)
    spec["frames_dir"] = str(out_dir / "frames" / spec["id"])
    spec["blend_path"] = None
    clip = out_dir / f"{spec['id']}.mp4"
    job.stage("render", f"{c['name']} - {library.ACTIONS[action]}")
    if not (clip.exists() and (out_dir / f"{spec['id']}.hash").exists()
            and (out_dir / f"{spec['id']}.hash").read_text() == spec["hash"]):
        BR.render_scenes([spec], out_dir, job.cancel_event, job.log,
                         lambda d, t, cur: job.set_progress(d / t if t else None, f"{d}/{t} frames"))
        job.stage("encode")
        _encode_clip_checked(Path(spec["frames_dir"]), fps, clip, out_dir / f"{spec['id']}.hash", spec["hash"], n, 20,
                             job.cancel_event)
        shutil.rmtree(spec["frames_dir"], ignore_errors=True)
    return {"video": f"/media/cache/previews/{clip.name}?v={int(clip.stat().st_mtime)}"}


def run_audio_preview(job: Job) -> dict:
    """Music (and optionally narration) preview for a project, without rendering video."""
    pid = job.project_id
    proj = projects.get(pid)
    if proj is None:
        raise RuntimeError("Project not found")
    with_voice = bool(job.params.get("voice", True)) and proj["settings"].get("narration", True)
    job.stage("prepare")
    ensure_lyrics(proj)
    lines = [l["text"] for l in L.all_lines(proj["lyrics"])]
    speech = None
    narration = []
    if with_voice:
        job.stage("voice")
        vdir = CACHE_DIR / pid / "audio_preview_voice"
        if vdir.exists():
            shutil.rmtree(vdir)
        s = proj["settings"]
        items = tts.synthesize(lines, vdir, s.get("voice") or "", int(s.get("voice_rate") or 0),
                               s.get("voice_style") or "bright", job.log)
        speech = [x["duration"] for x in items]
        narration = [{"path": x["path"], "line_index": i} for i, x in enumerate(items)]
    job.stage("music")
    ensure_storyboard(proj, speech=speech)
    projects.save(proj)
    s = proj["settings"]
    style = music_style_for(proj)
    key = None if s.get("music_key") in (None, "", "auto") else s["music_key"]
    song, events = music.compose(proj["timeline"], style, key, int(s.get("seed") or 1), bool(s.get("melody", True)), bool(narration))
    if narration and s.get("vocal_mode") == "singing_style":
        narration = make_sung_vocals(proj["timeline"], items, events, CACHE_DIR / pid / "audio_preview_sung",
                                     int(s.get("vocal_shift") or 0), job.log)
    events = mixer.plan_sfx(proj["storyboard"], proj["timeline"]) if s.get("sfx", True) else []
    mixed = mixer.mix(song, narration, proj["timeline"], events, float(s.get("music_volume", 0.8)),
                      float(s.get("voice_volume", 1.0)), float(s.get("sfx_volume", 0.6)))
    out = CACHE_DIR / "previews"
    out.mkdir(parents=True, exist_ok=True)
    wav = out / f"audio_{pid}.wav"
    synth.write_wav(wav, mixed)
    return {"audio": f"/media/cache/previews/{wav.name}?v={int(time.time())}", "style": style,
            "vocal_mode": s.get("vocal_mode", "spoken"),
            "bpm": proj["timeline"]["bpm"], "duration": proj["timeline"]["total"]}


def voice_test(voice: str, text: str, rate: int = 0, style: str = "bright", pitch: float | None = None) -> str:
    out = CACHE_DIR / "previews" / "voice_tests"
    key = _hash([voice, text, rate, style, pitch])
    target = out / f"voice_{key}.wav"
    if not target.exists():
        tmp = out / key
        line = {"text": text, "voice": voice, "rate": rate, "pitch": pitch} if pitch else text
        res = tts.synthesize([line], tmp, voice, rate, style)
        shutil.move(res[0]["path"], target)
        shutil.rmtree(tmp, ignore_errors=True)
    return f"/media/cache/previews/voice_tests/{target.name}"


def run_hardware_detect(job: Job) -> dict:
    from app.core import hardware
    job.stage("probe")
    return hardware.detect(job.log, job.cancel_event)
