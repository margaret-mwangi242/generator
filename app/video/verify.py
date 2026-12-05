"""Full verification of a video before it is accepted (Stage 4): every frame decodes without error, the exact frame
count, size, frame rate and audio duration match. Used before a temporary file is promoted to its final name and
before an interrupted job's leftovers are adopted."""
from __future__ import annotations

import subprocess
from pathlib import Path

from app.core import process
from . import ffmpeg_tools as FF


def frame_count(path: Path) -> int:
    res = subprocess.run([FF.ffprobe(), "-v", "error", "-select_streams", "v:0", "-count_packets",
                          "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, creationflags=process.CREATE_NO_WINDOW, timeout=900)
    try:
        return int(res.stdout.strip().splitlines()[0])
    except (ValueError, IndexError):
        return -1


def decode_errors(path: Path, timeout: int = 3 * 3600) -> list[str]:
    """Decode every video and audio frame; any error message (or a non-zero exit) means the file is damaged."""
    res = subprocess.run([FF.ffmpeg(), "-v", "error", "-nostdin", "-i", str(path), "-map", "0:v?", "-map", "0:a?",
                          "-f", "null", "-"], capture_output=True, text=True, creationflags=process.CREATE_NO_WINDOW,
                         timeout=timeout)
    errs = [l for l in res.stderr.splitlines() if l.strip()]
    if res.returncode != 0 and not errs:
        errs = [f"ffmpeg exit code {res.returncode}"]
    return errs[:5]


def audio_duration(path: Path) -> float | None:
    res = subprocess.run([FF.ffprobe(), "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=duration",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True,
                         creationflags=process.CREATE_NO_WINDOW, timeout=120)
    try:
        return float(res.stdout.strip().splitlines()[0])
    except (ValueError, IndexError):
        return None


def verify_video(path: Path, frames: int | None = None, fps: float | None = None, width: int | None = None,
                 height: int | None = None, audio_s: float | None = None, need_audio: bool = False,
                 audio_tol: float = 0.05, full_decode: bool = True) -> list[str]:
    """Problems found (empty = accepted)."""
    path = Path(path)
    if not path.exists() or path.stat().st_size == 0:
        return [f"{path.name}: missing or empty"]
    try:
        info = FF.probe(path)
    except Exception as exc:
        return [f"{path.name}: unreadable ({exc})"]
    probs = []
    if not info.get("has_video"):
        probs.append(f"{path.name}: no video stream")
    if (need_audio or audio_s is not None) and not info.get("has_audio"):
        probs.append(f"{path.name}: no audio stream")
    if width and height and (info.get("width"), info.get("height")) != (width, height):
        probs.append(f"{path.name}: {info.get('width')}x{info.get('height')} instead of {width}x{height}")
    if fps and abs(info.get("fps", 0) - fps) > 0.01:
        probs.append(f"{path.name}: {info.get('fps')} fps instead of {fps}")
    if frames is not None:
        n = frame_count(path)
        if n != frames:
            probs.append(f"{path.name}: {n} video frames instead of {frames}")
    if audio_s is not None and info.get("has_audio"):
        ad = audio_duration(path)
        if ad is None or abs(ad - audio_s) > audio_tol:
            probs.append(f"{path.name}: audio {ad} s instead of {audio_s:.3f} s")
    if full_decode and not probs:
        errs = decode_errors(path)
        if errs:
            probs.append(f"{path.name}: does not decode cleanly ({errs[0]})")
    return probs


def frame_ok(path: Path) -> bool:
    """A single rendered frame (PNG/JPEG) decodes completely."""
    res = subprocess.run([FF.ffmpeg(), "-v", "error", "-nostdin", "-i", str(path), "-f", "null", "-"],
                         capture_output=True, text=True, creationflags=process.CREATE_NO_WINDOW, timeout=60)
    return res.returncode == 0 and not res.stderr.strip()
