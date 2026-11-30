"""Automatic quality control: every video is checked before it is marked complete."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from app.core import process
from . import ffmpeg_tools as FF


def _loudness(path: Path) -> tuple[float | None, float | None]:
    """Integrated loudness (LUFS) and true peak (dBTP) via FFmpeg's EBU R128 meter."""
    res = subprocess.run([FF.ffmpeg(), "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af", "ebur128=peak=true",
                          "-f", "null", "-"], capture_output=True, text=True, creationflags=process.CREATE_NO_WINDOW,
                         timeout=1800)
    txt = res.stderr[-3000:]
    i = re.search(r"Integrated loudness:\s*I:\s*(-?[\d.]+) LUFS", txt)
    tp = re.search(r"True peak:\s*Peak:\s*(-?[\d.]+) dBFS", txt)
    return (float(i.group(1)) if i else None, float(tp.group(1)) if tp else None)


def _decodes(path: Path) -> tuple[bool, str]:
    res = subprocess.run([FF.ffmpeg(), "-v", "error", "-i", str(path), "-f", "null", "-"], capture_output=True, text=True,
                         creationflags=process.CREATE_NO_WINDOW, timeout=3600)
    errs = [l for l in res.stderr.splitlines() if l.strip()]
    return res.returncode == 0 and not errs, "; ".join(errs[:3])


def run_qc(video: Path, expected_duration: float, width: int, height: int, subtitles: Path | None,
           thumbnail: Path | None, metadata: Path | None, burned_subs: bool) -> dict:
    checks = []

    def add(name, ok, detail, fix="", warn=False):
        checks.append({"name": name, "status": "pass" if ok else ("warn" if warn else "fail"), "detail": detail,
                       "fix": "" if ok else fix})

    exists = video.exists() and video.stat().st_size > 10_000
    add("MP4 file exists", exists, f"{video.name} ({video.stat().st_size / 1e6:.1f} MB)" if video.exists() else "missing",
        "Press Retry - finished scenes are reused, only the assembly runs again.")
    if not exists:
        return {"passed": False, "checks": checks}
    try:
        info = FF.probe(video)
    except RuntimeError as exc:
        add("File can be read", False, str(exc), "The file is damaged - press Retry to assemble it again.")
        return {"passed": False, "checks": checks}
    ok, err = _decodes(video)
    add("Not corrupted (full decode)", ok, "decoded cleanly" if ok else err, "Press Retry to re-assemble the video.")
    d = info["duration"]
    add("Duration", abs(d - expected_duration) <= 1.0, f"{d:.2f} s (expected {expected_duration:.2f} s)",
        "Timing mismatch - press Retry; if it repeats, rebuild the storyboard.")
    add("Resolution", info.get("width") == width and info.get("height") == height,
        f"{info.get('width')}x{info.get('height')} (expected {width}x{height})", "Re-render with the chosen quality preset.")
    add("Video stream", info["has_video"], "H.264 video present" if info["has_video"] else "no video stream",
        "Press Retry.")
    add("Audio stream", info["has_audio"], "AAC audio present" if info["has_audio"] else "no audio stream",
        "Check the narration voice in Settings, then Retry.")
    if info["has_audio"]:
        lufs, tp = _loudness(video)
        if lufs is None:
            add("Audio loudness", False, "could not be measured", "Press Retry.", warn=True)
        else:
            add("Audio is audible", lufs > -35, f"{lufs:.1f} LUFS", "The soundtrack is silent - check voice and music volumes.")
            add("Not too loud", lufs < -11, f"{lufs:.1f} LUFS (target -16)", "Lower the music or voice volume.", warn=True)
            if tp is not None:
                add("No distortion (true peak)", tp <= -0.5, f"{tp:.1f} dBTP", "Lower the volumes slightly and Retry.",
                    warn=True)
    if subtitles is not None:
        has_sub = subtitles.exists() and subtitles.stat().st_size > 20
        soft = any(s["codec_type"] == "subtitle" for s in info["streams"])
        add("Subtitles", has_sub and soft,
            ("burned in + " if burned_subs else "") + ("subtitle track in MP4" if soft else "no subtitle track")
            + (", .srt saved" if has_sub else ""), "Press Retry to rebuild the subtitles.", warn=not has_sub)
    if thumbnail is not None:
        tok = thumbnail.exists() and thumbnail.stat().st_size > 2000
        add("Thumbnail", tok, thumbnail.name if tok else "missing", "Open the Video Studio and press Final render again.",
            warn=True)
    if metadata is not None:
        try:
            meta = json.loads(metadata.read_text(encoding="utf-8"))
            mok = bool(meta.get("title")) and bool(meta.get("description")) and meta.get("made_for_kids") is True
            add("YouTube metadata", mok, f"title, description, {len(meta.get('tags', []))} tags, made for kids",
                "Edit the YouTube panel in the Video Studio.", warn=True)
        except (OSError, json.JSONDecodeError):
            add("YouTube metadata", False, "missing or invalid", "Press Retry.", warn=True)
    passed = all(c["status"] != "fail" for c in checks)
    return {"passed": passed, "checks": checks,
            "summary": f"{sum(c['status'] == 'pass' for c in checks)} passed, "
                       f"{sum(c['status'] == 'warn' for c in checks)} warnings, {sum(c['status'] == 'fail' for c in checks)} failed"}
