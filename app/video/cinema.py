"""Cinema 1080p story production: scene-by-scene rendering, lossless scene masters, CapCut parts, final MP4.

Quality chain (one lossy encode per delivered file):
    Blender -> lossless PNG frames -> lossless H.264 scene master (kept permanently, frames removed only after the
    master is verified) -> final MP4 and/or 30-60 s CapCut parts, each encoded ONCE from the scene masters.

Timeline model (frames at the story fps): scene i starts at F_i = sum of the previous scenes' nominal frames.
Each scene master carries `trans` extra frames that cross-fade into the next scene (the same xfade chain the
classic assembler uses), so the master MP4 and the parts are cut from one identical frame-exact timeline:
laid end to end in an editor, the parts reproduce the master frame for frame and sample for sample.
"""
from __future__ import annotations

import csv
import json
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable

from app.core import process
from app.core import safe_io as SIO
from app.render import blender_runner as BR
from . import ffmpeg_tools as FF
from . import verify as V

PART_MIN, PART_MAX, PART_TARGET = 30.0, 60.0, 45.0
AUDIO_RATE = 44100                          # the story mix is loudness-normalised to 44.1 kHz stereo
COLOR_TAGS = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]
# frame-level colour properties win over encoder flags (PNG input is tagged sRGB), so they are set in the filter too
SETPARAMS = "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv"


# ----------------------------------------------------------------------------- scene masters
def master_dir(pdir: Path, quality: str, width: int, height: int) -> Path:
    return pdir / "render" / f"{quality}_{width}x{height}"


def master_path(mdir: Path, sp: dict) -> Path:
    return mdir / f"scene_{sp['index']:02d}_{sp['id']}.mp4"


def master_ok(mdir: Path, sp: dict) -> bool:
    p = master_path(mdir, sp)
    h = p.with_suffix(".hash")
    return p.exists() and h.exists() and h.read_text().strip() == sp["hash"]


def _frame_count(path: Path) -> int:
    res = subprocess.run([FF.ffprobe(), "-v", "error", "-select_streams", "v:0", "-count_packets",
                          "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, creationflags=process.CREATE_NO_WINDOW, timeout=600)
    try:
        return int(res.stdout.strip().splitlines()[0])
    except (ValueError, IndexError):
        return -1


def encode_master(frames_dir: Path, fps: int, out: Path, n_frames: int, cancel, log, on_progress=None):
    """PNG frames -> mathematically lossless H.264 (yuv420p, BT.709). Only 4:2:0 chroma, as in every delivery MP4."""
    cmd = [FF.ffmpeg(), "-y", "-hide_banner", "-nostats", "-progress", "pipe:1", "-framerate", str(fps),
           "-start_number", "1", "-i", str(frames_dir / "f_%04d.png"), "-frames:v", str(n_frames),
           "-vf", "scale=out_color_matrix=bt709:out_range=tv:flags=lanczos+accurate_rnd+full_chroma_int,format=yuv420p," + SETPARAMS,
           "-c:v", "libx264", "-preset", "fast", "-qp", "0", *COLOR_TAGS, "-r", str(fps), str(out)]
    FF._run_with_progress(cmd, n_frames / fps, on_progress, cancel, log)


def _pending_path(out: Path) -> Path:
    return out.with_name(out.stem + ".pending.json")


def _check_path(out: Path) -> Path:
    return out.with_name(out.stem + ".check.json")


def _accept_master(out: Path, sp: dict):
    """Record the verified master's checksum, then its spec hash (the hash file is what marks it accepted)."""
    SIO.write_json_atomic(_check_path(out), {"spec_hash": sp["hash"], "frames": sp["frames"], "size": out.stat().st_size,
                                             "sha256": SIO.sha256(out), "verified": time.strftime("%Y-%m-%dT%H:%M:%S")})
    SIO.crashpoint("master:after_check")
    SIO.write_text_atomic(out.with_suffix(".hash"), sp["hash"])
    SIO.crashpoint("master:after_hash")
    _pending_path(out).unlink(missing_ok=True)


def _set_aside(p: Path, tag: str, log) -> Path:
    """Never delete: a file that cannot be accepted is renamed out of the way and kept."""
    dst = SIO.versioned(p.with_name(f"{p.stem}__{tag}_{time.strftime('%Y%m%d%H%M%S')}{p.suffix}"))
    p.rename(dst)
    log(f"Recovery: {p.name} could not be verified - kept as {dst.name} (not deleted) and made again")
    return dst


def recover_master(mdir: Path, sp: dict, log) -> str:
    """Stage 4 recovery for one scene master (idempotent). Returns:
    'ok'       accepted master, checksum (or, for older masters without one, the frame count) confirmed
    'adopted'  a master that was written and renamed just before a crash (pending record matches this spec and it
               passes full verification) is accepted instead of being rendered again
    'render'   nothing usable - the scene is rendered (anything found is kept, renamed, never deleted)"""
    out = master_path(mdir, sp)
    h = out.with_suffix(".hash")
    if out.exists() and h.exists() and h.read_text().strip() == sp["hash"]:
        chk = SIO.read_json(_check_path(out))
        if chk and chk.get("spec_hash") == sp["hash"]:
            if out.stat().st_size == chk.get("size") and SIO.sha256(out) == chk.get("sha256"):
                _pending_path(out).unlink(missing_ok=True)      # GENERATOR's own record, left by a crash at step 6
                return "ok"
            _set_aside(out, "damaged", log)
            h.rename(SIO.versioned(h.with_name(h.stem + f"__damaged_{time.strftime('%Y%m%d%H%M%S')}.hash")))
            return "render"
        if V.frame_count(out) == sp["frames"]:            # accepted before Stage 4 (no checksum record yet)
            return "ok"
        _set_aside(out, "damaged", log)
        h.rename(SIO.versioned(h.with_name(h.stem + f"__damaged_{time.strftime('%Y%m%d%H%M%S')}.hash")))
        return "render"
    pend = SIO.read_json(_pending_path(out))
    if out.exists() and not h.exists() and pend and pend.get("spec_hash") == sp["hash"]:
        probs = V.verify_video(out, frames=sp["frames"], fps=sp["fps"], width=int(sp["width"]), height=int(sp["height"]))
        if not probs:
            _accept_master(out, sp)
            log(f"Recovery: {out.name} was finished just before the interruption - verified (all {sp['frames']} "
                "frames decode) and kept; not rendered again")
            return "adopted"
        _set_aside(out, "unverified", log)
    return "render"


def _preserve_stale(p: Path, log):
    """A scene master from an older version of the story is renamed, never deleted or overwritten."""
    if p.exists():
        h = p.with_suffix(".hash")
        tag = h.read_text().strip() if h.exists() else time.strftime("%Y%m%d%H%M%S")
        dst = SIO.versioned(p.with_name(f"{p.stem}__old_{tag}.mp4"))
        p.rename(dst)
        if h.exists():
            h.rename(SIO.versioned(dst.with_suffix(".hash")))
        log(f"Kept the previous version of {p.name} as {dst.name}")


def render_scene_masters(job, specs: list[dict], mdir: Path, cache_root: Path, scene_jpg_dir: Path, delete_frames: bool,
                         record: Callable[[int, float], None]) -> list[dict]:
    """Render + encode one scene at a time (own Blender run per scene). Returns per-scene status rows."""
    mdir.mkdir(parents=True, exist_ok=True)
    total = sum(sp["frames"] for sp in specs)
    rows = [{"n": sp["index"], "id": sp["id"], "frames": sp["frames"], "status": "waiting", "seconds": None}
            for sp in specs]
    status_file = mdir / "render_status.json"

    def publish():
        job.scenes = rows
        SIO.write_text_atomic(status_file, json.dumps(rows, indent=1))

    for sp, row in zip(specs, rows):
        state = recover_master(mdir, sp, job.log)          # Stage 4: safe to run any number of times
        if state in ("ok", "adopted"):
            row["status"] = "done (kept)" if state == "ok" else "done (recovered)"
    publish()
    need = [sp for sp, r in zip(specs, rows) if r["status"] == "waiting"]
    job.log(f"{len(specs) - len(need)} of {len(specs)} scene masters already finished and kept; {len(need)} to render")
    done_frames = sum(sp["frames"] for sp, r in zip(specs, rows) if r["status"] != "waiting")
    for k, (sp, row) in enumerate(zip(specs, rows)):
        if row["status"] != "waiting":
            continue
        job.check_cancel()
        t0 = time.time()
        row["status"] = "rendering"
        publish()
        label = f"scene {k + 1}/{len(specs)}"
        BR.render_scenes([sp], cache_root, job.cancel_event, job.log,
                         lambda d, t, c, base=done_frames: job.set_progress((base + d) / total if total else None,
                                                                            f"{label} - {d}/{t} frames"),
                         allow_fallback=False)
        t_render = time.time() - t0
        record(sp["frames"], t_render)
        row["status"] = "encoding"
        publish()
        fdir = Path(sp["frames_dir"])
        mid = fdir / f"f_{max(1, sp['nominal_frames'] // 2):04d}.png"
        if mid.exists():
            scene_jpg_dir.mkdir(exist_ok=True)
            subprocess.run([FF.ffmpeg(), "-y", "-v", "error", "-i", str(mid), "-q:v", "2",
                            str(scene_jpg_dir / f"{sp['id']}.jpg")], creationflags=process.CREATE_NO_WINDOW, timeout=120)
        out = master_path(mdir, sp)
        # Stage 4 write order: 1 pending record (which spec this master is for), 2 encode to a GENERATOR-owned temp,
        # 3 verify (exact frame count, size, fps, every frame decodes), 4 force to disk + rename (never over an
        # existing master - an older one is kept as __old_...), 5 checksum record, 6 hash = "accepted"
        SIO.write_json_atomic(_pending_path(out), {"spec_hash": sp["hash"], "frames": sp["frames"],
                                                   "job": getattr(job, "id", None),
                                                   "started": time.strftime("%Y-%m-%dT%H:%M:%S")})
        SIO.crashpoint("master:after_pending")
        tmp = SIO.claim_temp(out, {"kind": "scene_master", "target": out.name, "spec": sp["hash"]}, job.log)
        encode_master(fdir, sp["fps"], tmp, sp["frames"], job.cancel_event, lambda _l: None)
        SIO.crashpoint("master:after_encode")
        probs = V.verify_video(tmp, frames=sp["frames"], fps=sp["fps"], width=int(sp["width"]), height=int(sp["height"]))
        if probs:
            raise RuntimeError(f"Scene master {out.name} failed verification ({'; '.join(probs)}) - "
                               "the PNG frames were kept; press Resume")
        SIO.crashpoint("master:after_verify")
        _preserve_stale(out, job.log)
        SIO.promote(tmp, out, job.log, exact=True)
        SIO.crashpoint("master:after_promote")
        _accept_master(out, sp)
        SIO.crashpoint("master:after_accept")
        if delete_frames:        # frames are temporary: removed only after the lossless master was verified
            shutil.rmtree(fdir, ignore_errors=True)
        row["status"] = "done"
        row["seconds"] = round(time.time() - t0, 1)
        row["render_seconds"] = round(t_render, 1)
        row["mb"] = round(out.stat().st_size / 1e6, 1)
        publish()
        done_frames += sp["frames"]
        job.log(f"Scene {k + 1}/{len(specs)} {sp['id']}: {sp['frames']} frames rendered in {t_render:.0f} s "
                f"({t_render / max(1, sp['frames']):.1f} s/frame), lossless master {row['mb']} MB")
    return rows


# ----------------------------------------------------------------------------- timeline + parts
def clip_table(specs: list[dict], mdir: Path) -> tuple[list[dict], int]:
    out, F = [], 0
    for sp in specs:
        out.append({"id": sp["id"], "path": master_path(mdir, sp), "start": F, "nominal": sp["nominal_frames"],
                    "frames": sp["frames"], "trans": sp["frames"] - sp["nominal_frames"],
                    "kind": sp.get("transition_to_next", "fade")})
        F += sp["nominal_frames"]
    return out, F


SPEECH_GUARD = 0.35        # seconds kept clear of every spoken line (breath, consonants, reverb tail)


def cut_candidates(table: list[dict], lines: list[dict], fps: int) -> list[int]:
    """Safe cut points: scene boundaries, just after the cross-fade has finished, and at least SPEECH_GUARD away
    from any spoken line. Dialogue/audio continuity always wins: a part may end up shorter than 30 s (or longer
    than 60 s) rather than cut inside or next to speech."""
    cuts = []
    for i in range(1, len(table)):
        c = table[i]["start"] + table[i - 1]["trans"]
        if c >= table[i]["start"] + table[i]["nominal"]:
            c = table[i]["start"]
        g = SPEECH_GUARD * fps
        if any(l["start"] * fps - g < c < l["end"] * fps + g for l in lines):
            continue
        cuts.append(c)
    return cuts


def group_parts(cuts: list[int], total: int, fps: int) -> list[tuple[int, int]]:
    """Split [0,total) at the candidate cuts into parts as close to 45 s as possible, within 30-60 s if achievable."""
    pts = [0] + sorted(c for c in set(cuts) if 0 < c < total) + [total]

    def cost(a, b):
        d = (pts[b] - pts[a]) / fps
        out = max(0.0, PART_MIN - d) + max(0.0, d - PART_MAX)
        return (d - PART_TARGET) ** 2 + 1000.0 * out ** 2

    best = [0.0] + [float("inf")] * (len(pts) - 1)
    prev = [-1] * len(pts)
    for b in range(1, len(pts)):
        for a in range(b):
            c = best[a] + cost(a, b)
            if c < best[b]:
                best[b], prev[b] = c, a
    seq, b = [], len(pts) - 1
    while b > 0:
        seq.append((pts[prev[b]], pts[b]))
        b = prev[b]
    return seq[::-1]


def render_segment(table: list[dict], a: int, b: int, fps: int, audio: Path, out: Path, crf: int, preset: str,
                   cancel, log, subs_ass: Path | None = None, subs_srt: Path | None = None, gop: int | None = None,
                   on_progress=None):
    """Encode frames [a,b) of the story timeline (xfade chain over the lossless scene masters) + the matching audio."""
    sel = [c for c in table if c["start"] < b and c["start"] + c["frames"] > a]
    base = sel[0]["start"]
    cmd = [FF.ffmpeg(), "-y", "-hide_banner", "-nostats", "-progress", "pipe:1"]
    for c in sel:
        cmd += ["-i", str(c["path"])]
    cmd += ["-i", str(audio)]
    ai = len(sel)
    if subs_srt:
        cmd += ["-i", str(subs_srt)]
    parts = [f"[{i}:v]settb=AVTB,fps={fps},setpts=PTS-STARTPTS[s{i}]" for i in range(len(sel))]
    prev = "s0"
    for i in range(1, len(sel)):
        tr = sel[i - 1]["trans"]
        kind = sel[i - 1]["kind"] if sel[i - 1]["kind"] in FF.XFADE_TRANSITIONS and tr > 1 else "fade"
        dur = max(1, tr) / fps
        parts.append(f"[{prev}][s{i}]xfade=transition={kind}:duration={dur:.6f}:"
                     f"offset={(sel[i]['start'] - base) / fps:.6f}[x{i}]")
        prev = f"x{i}"
    parts.append(f"[{prev}]trim=start_frame={a - base}:end_frame={b - base},setpts=PTS-STARTPTS,{SETPARAMS}[vt]")
    vlabel = "vt"
    if subs_ass:
        parts.append(f"[vt]subtitles={subs_ass.name}[vs]")
        vlabel = "vs"
    s0, s1 = round(a * AUDIO_RATE / fps), round(b * AUDIO_RATE / fps)
    parts.append(f"[{ai}:a]aresample={AUDIO_RATE},atrim=start_sample={s0}:end_sample={s1},asetpts=PTS-STARTPTS[at]")
    cmd += ["-filter_complex", ";".join(parts), "-map", f"[{vlabel}]", "-map", "[at]"]
    if subs_srt:
        cmd += ["-map", f"{ai + 1}:s", "-c:s", "mov_text", "-metadata:s:s:0", "language=eng"]
    cmd += ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p",
            *COLOR_TAGS, "-r", str(fps)]
    if gop:
        cmd += ["-g", str(gop), "-keyint_min", str(gop)]
    cmd += ["-c:a", "aac", "-b:a", "256k", "-ar", str(AUDIO_RATE), "-movflags", "+faststart", str(out)]
    FF._run_with_progress(cmd, (b - a) / fps, on_progress, cancel, log, cwd=str(subs_ass.parent) if subs_ass else None)


def _ts(t: float, sep=",") -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def write_srt_slice(lines: list[dict], t0: float, t1: float, path: Path):
    """Subtitles for one part, re-timed to start at 0 (same cue timing as the full SRT)."""
    blocks = []
    for ln in lines:
        s, e = ln["start"] + 0.02, ln["end"] - 0.12
        if e <= t0 or s >= t1:
            continue
        blocks.append(f"{len(blocks) + 1}\n{_ts(max(s, t0) - t0)} --> {_ts(min(e, t1) - t0)}\n{ln['text']}\n")
    path.write_text("\n".join(blocks), encoding="utf-8")


def srt_slice_text(lines: list[dict], t0: float, t1: float) -> str:
    blocks = []
    for ln in lines:
        s, e = ln["start"] + 0.02, ln["end"] - 0.12
        if e <= t0 or s >= t1:
            continue
        blocks.append(f"{len(blocks) + 1}\n{_ts(max(s, t0) - t0)} --> {_ts(min(e, t1) - t0)}\n{ln['text']}\n")
    return "\n".join(blocks)


# ----------------------------------------------------------------------------- Stage 4: crash-safe delivery
# A per-quality delivery journal (render/<quality>_WxH/delivery.json) records, per INPUT SIGNATURE (scene masters +
# soundtrack + subtitles + encode settings), the verified final MP4 and CapCut parts with their checksums. Resume
# reuses what is recorded and still matches its checksum; nothing that exists is ever overwritten or deleted.
def inputs_signature(specs: list[dict], mdir: Path, audio: Path, ass: Path | None, srt: Path | None, crf: int,
                     preset: str, parts_crf: int, fps: int, width: int, height: int) -> str:
    import hashlib
    items = {"masters": [(sp["id"], sp["hash"], (SIO.read_json(_check_path(master_path(mdir, sp))) or {}).get("sha256"))
                         for sp in specs],
             "audio": SIO.sha256(audio), "ass": SIO.sha256(ass) if ass else None, "srt": SIO.sha256(srt) if srt else None,
             "crf": crf, "preset": preset, "parts_crf": parts_crf, "fps": fps, "size": [width, height]}
    return hashlib.sha1(json.dumps(items, sort_keys=True).encode()).hexdigest()[:16]


def _journal(mdir: Path) -> dict:
    return SIO.read_json(mdir / "delivery.json") or {}


def _journal_put(mdir: Path, sig: str, key: str, value):
    j = _journal(mdir)
    j.setdefault(sig, {})[key] = value
    SIO.write_json_atomic(mdir / "delivery.json", j)


def _recorded_ok(rec: dict | None) -> bool:
    if not rec:
        return False
    p = Path(rec.get("path", ""))
    return p.exists() and p.stat().st_size == rec.get("size") and SIO.sha256(p) == rec.get("sha256")


def deliver_final(table, total_frames: int, fps: int, audio: Path, base: Path, crf: int, preset: str, mdir: Path,
                  sig: str, width: int, height: int, cancel, log, subs_ass=None, subs_srt=None,
                  on_progress=None) -> tuple[Path, bool]:
    """The final MP4 (ONE encode from the scene masters - settings unchanged). Returns (path, reused).
    Encoded to a GENERATOR-owned temp, fully verified (frames, size, fps, audio length, every frame decodes),
    forced to disk, then promoted to `base` or, if that exists, a versioned name."""
    entry = _journal(mdir).get(sig, {})
    rec = entry.get("final")
    if _recorded_ok(rec):
        log(f"Final MP4 already made from these exact scene masters and soundtrack and verified: {Path(rec['path']).name} "
            "- kept, not encoded again")
        return Path(rec["path"]), True
    pend = entry.get("final_pending")
    if pend:          # interrupted between "verified" and "recorded": find the exact file (same size + checksum)
        cands = [base] + [base.with_name(f"{base.stem}_v{k}{base.suffix}") for k in range(2, 100)]
        for c in cands:
            if c.exists() and c.stat().st_size == pend["size"] and SIO.sha256(c) == pend["sha256"]:
                rec = {"path": str(c), "size": pend["size"], "sha256": pend["sha256"], "frames": total_frames,
                       "verified": pend["verified"]}
                _journal_put(mdir, sig, "final", rec)
                log(f"Recovery: the final MP4 {c.name} was finished and verified just before the interruption - "
                    "kept, not encoded again")
                return c, True
    tmp = SIO.claim_temp(base, {"kind": "final", "target": base.name, "inputs": sig}, log)
    render_segment(table, 0, total_frames, fps, audio, tmp, crf, preset, cancel, log, subs_ass=subs_ass,
                   subs_srt=subs_srt, on_progress=on_progress)
    SIO.crashpoint("final:after_encode")
    log("Verifying the final MP4 (every frame is decoded)")
    probs = V.verify_video(tmp, frames=total_frames, fps=fps, width=width, height=height, audio_s=total_frames / fps)
    if probs:
        raise RuntimeError("The final MP4 failed verification and was not published: " + "; ".join(probs))
    SIO.fsync_file(tmp)
    sha = SIO.sha256(tmp)
    _journal_put(mdir, sig, "final_pending", {"size": tmp.stat().st_size, "sha256": sha,
                                              "verified": time.strftime("%Y-%m-%dT%H:%M:%S")})
    SIO.crashpoint("final:after_pending")
    final = SIO.promote(tmp, base, log)
    SIO.crashpoint("final:after_promote")
    _journal_put(mdir, sig, "final", {"path": str(final), "size": final.stat().st_size, "sha256": sha,
                                      "frames": total_frames, "verified": time.strftime("%Y-%m-%dT%H:%M:%S")})
    return final, False


def export_capcut(table, total_frames, fps, tl, audio_wav: Path, full_srt: Path, folder: Path, crf: int, preset: str,
                  cancel, log, on_progress=None, mdir: Path | None = None, sig: str | None = None) -> dict:
    """CapCut parts. Stage 4: each part is encoded to a GENERATOR-owned temp, verified, forced to disk and promoted;
    parts already verified for the same inputs are kept (resume by part); an unrecorded existing part is adopted only
    if it passes full verification, otherwise it is kept under another name. Text/audio files are never overwritten."""
    if mdir is not None and sig:
        rec = _journal(mdir).get(sig, {}).get("capcut")
        if rec and Path(rec["folder"]).exists():
            folder = Path(rec["folder"])
        else:
            folder = SIO.versioned(folder)
            _journal_put(mdir, sig, "capcut", {"folder": str(folder), "parts": {}})
    folder.mkdir(parents=True, exist_ok=True)
    lines = tl["lines"]
    spans = group_parts(cut_candidates(table, lines, fps), total_frames, fps)
    rows = []
    for k, (a, b) in enumerate(spans, 1):
        name = f"Part_{k:02d}.mp4"
        dst = folder / name
        jparts = (_journal(mdir).get(sig, {}).get("capcut") or {}).get("parts", {}) if (mdir is not None and sig) else {}
        prec = jparts.get(str(k))
        if prec and prec.get("span") == [a, b] and _recorded_ok(prec):
            log(f"CapCut part {k}/{len(spans)} already verified - kept")
        else:
            done = False
            if dst.exists():
                if not V.verify_video(dst, frames=b - a, fps=fps, audio_s=(b - a) / fps):
                    log(f"CapCut part {k}: found a complete, verified {name} from the interrupted run - kept")
                    done = True
                else:
                    _set_aside(dst, "unverified", log)
            if not done:
                log(f"CapCut part {k}/{len(spans)}: {_ts(a / fps, '.')} - {_ts(b / fps, '.')} ({(b - a) / fps:.2f} s)")
                tmp = SIO.claim_temp(dst, {"kind": "capcut_part", "part": k, "span": [a, b], "inputs": sig}, log)
                render_segment(table, a, b, fps, audio_wav, tmp, crf, preset, cancel, log, gop=fps,
                               on_progress=(lambda f, k=k: on_progress((k - 1 + f) / len(spans))) if on_progress else None)
                SIO.crashpoint("part:after_encode")
                probs = V.verify_video(tmp, frames=b - a, fps=fps, audio_s=(b - a) / fps)
                if probs:
                    raise RuntimeError(f"CapCut part {k} failed verification and was not published: " + "; ".join(probs))
                SIO.promote(tmp, dst, log, exact=True)
                SIO.crashpoint("part:after_promote")
            if mdir is not None and sig:
                j = _journal(mdir)
                j.setdefault(sig, {}).setdefault("capcut", {"folder": str(folder), "parts": {}})["parts"][str(k)] = {
                    "path": str(dst), "span": [a, b], "size": dst.stat().st_size, "sha256": SIO.sha256(dst)}
                SIO.write_json_atomic(mdir / "delivery.json", j)
                SIO.crashpoint(f"part:after_journal_{k}")
        SIO.write_deliverable_text(folder / f"Part_{k:02d}.srt", srt_slice_text(lines, a / fps, b / fps), log)
        scenes = [c["id"] for c in table if c["start"] < b and c["start"] + c["nominal"] > a]
        rows.append({"part": k, "file": name, "start": _ts(a / fps, "."), "end": _ts(b / fps, "."),
                     "start_frame": a, "end_frame": b, "frames": b - a, "duration_s": round((b - a) / fps, 3),
                     "scenes": " ".join(scenes)})
    import io
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
    SIO.write_deliverable_text(folder / "parts.csv", buf.getvalue(), log)
    SIO.copy_deliverable(audio_wav, folder / "full_audio.wav", log)
    SIO.copy_deliverable(full_srt, folder / "full_subtitles.srt", log)
    SIO.write_deliverable_text(folder / "README.txt",
        f"CapCut / editor package - {len(rows)} parts, {fps} fps, 1920x1080 (or the project aspect), no burned-in "
        "subtitles.\n\nPart_NN.mp4      video + its slice of narration, dialogue, music and sound effects. Placed end "
        "to end (in order, no gaps) they reproduce the full story exactly.\nPart_NN.srt      subtitles for that part, "
        "starting at 0.\nfull_audio.wav   the complete continuous soundtrack (use instead of the parts' audio if you "
        "prefer one track).\nfull_subtitles.srt  subtitles for the whole story.\nparts.csv        exact start/end "
        "of every part on the story timeline (time and frame numbers).\n", log)
    return {"folder": str(folder), "parts": rows}


# ----------------------------------------------------------------------------- verification
def verify_file(path: Path, frames: int, fps: int, width: int, height: int) -> list[str]:
    """Problems found (empty list = OK): stream layout, exact frame count, size, fps, audio length."""
    probs = []
    info = FF.probe(path)
    if not info["has_video"] or not info["has_audio"]:
        probs.append(f"{path.name}: missing video or audio stream")
    if info.get("width") != width or info.get("height") != height:
        probs.append(f"{path.name}: {info.get('width')}x{info.get('height')} instead of {width}x{height}")
    if abs(info.get("fps", 0) - fps) > 0.01:
        probs.append(f"{path.name}: {info.get('fps')} fps instead of {fps}")
    n = _frame_count(path)
    if n != frames:
        probs.append(f"{path.name}: {n} video frames instead of {frames}")
    res = subprocess.run([FF.ffprobe(), "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=duration",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True,
                         creationflags=process.CREATE_NO_WINDOW, timeout=120)
    try:
        ad = float(res.stdout.strip())
        if abs(ad - frames / fps) > 0.05:
            probs.append(f"{path.name}: audio {ad:.3f} s vs video {frames / fps:.3f} s")
    except ValueError:
        probs.append(f"{path.name}: audio duration unreadable")
    return probs


def scan_black_and_silence(path: Path) -> dict:
    """Black stretches >= 0.5 s and silences >= 1 s (reported as warnings: night scenes or pauses can be intended)."""
    res = subprocess.run([FF.ffmpeg(), "-hide_banner", "-nostats", "-i", str(path), "-vf",
                          "blackdetect=d=0.5:pix_th=0.06", "-af", "silencedetect=noise=-50dB:d=1.0", "-f", "null", "-"],
                         capture_output=True, text=True, creationflags=process.CREATE_NO_WINDOW, timeout=7200)
    black = [l.split("black_start:")[1].split()[0] for l in res.stderr.splitlines() if "black_start:" in l]
    silent = [l.split("silence_start:")[1].strip() for l in res.stderr.splitlines() if "silence_start:" in l]
    return {"black_at": black, "silence_at": silent}
