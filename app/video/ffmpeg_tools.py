"""FFmpeg helpers: scene clip encoding, transitions, subtitles, final assembly, probing."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Callable

from app.core import process
from app.core.config import tool_path
from app.content.lyrics import count_syllables_word

XFADE_TRANSITIONS = {"fade", "dissolve", "fadewhite", "wipeleft", "slideleft", "circleopen", "circleclose",
                     "radial", "smoothleft", "wiperight", "fadeblack"}


def ffmpeg() -> str:
    p = tool_path("ffmpeg")
    if not p:
        raise RuntimeError("FFmpeg not found - set its path in Settings")
    return p


def ffprobe() -> str:
    p = tool_path("ffprobe")
    if not p:
        raise RuntimeError("ffprobe not found next to ffmpeg")
    return p


def probe(path: str | Path) -> dict:
    res = subprocess.run([ffprobe(), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                         capture_output=True, text=True, creationflags=process.CREATE_NO_WINDOW, timeout=60)
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {res.stderr.strip()[-300:]}")
    data = json.loads(res.stdout)
    info = {"duration": float(data.get("format", {}).get("duration", 0) or 0),
            "size": int(data.get("format", {}).get("size", 0) or 0), "streams": []}
    for s in data.get("streams", []):
        info["streams"].append({k: s.get(k) for k in ("codec_type", "codec_name", "width", "height",
                                                        "r_frame_rate", "sample_rate", "channels")})
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    info["has_video"] = v is not None
    info["has_audio"] = a is not None
    if v:
        info["width"], info["height"] = v["width"], v["height"]
        num, _, den = (v.get("r_frame_rate") or "0/1").partition("/")
        info["fps"] = round(float(num) / float(den or 1), 3) if float(den or 1) else 0
    return info


def _run_with_progress(cmd: list[str], total: float, on_progress: Callable[[float], None] | None, cancel,
                       log: Callable[[str], None], cwd: str | None = None):
    tail: list[str] = []

    def on_line(line: str):
        if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
            try:
                us = int(line.split("=", 1)[1])
                if on_progress and total > 0:
                    on_progress(min(1.0, us / 1e6 / total))
            except ValueError:
                pass
        elif "=" in line and re.match(r"^[a-z_]+=", line):
            return
        else:
            tail.append(line)
            del tail[:-40]
            if line.strip():
                log(line)

    code = process.run(cmd, on_line, cancel, timeout=4 * 3600, cwd=cwd)
    if code != 0:
        raise RuntimeError("FFmpeg failed: " + " | ".join(tail[-6:]))


def encode_frames(frames_dir: Path, fps: int, out: Path, n_frames: int, crf: int, preset: str, cancel, log,
                  on_progress=None):
    """Encode a folder of f_0001.jpg... frames into an H.264 clip."""
    cmd = [ffmpeg(), "-y", "-hide_banner", "-nostats", "-progress", "pipe:1", "-framerate", str(fps),
           "-start_number", "1", "-i", str(frames_dir / "f_%04d.jpg"), "-frames:v", str(n_frames),
           "-c:v", "libx264", "-preset", preset, "-crf", str(max(14, crf - 4)), "-pix_fmt", "yuv420p",
           "-r", str(fps), str(out)]
    _run_with_progress(cmd, n_frames / fps, on_progress, cancel, log)


def write_ass(timeline: dict, path: Path, width: int, height: int, font: str = "Arial", karaoke: bool = True):
    """Sing-along subtitles: words light up (karaoke) while the narration speaks them."""
    portrait = height > width
    size = int(min(width, height) * (0.075 if portrait else 0.068))
    margin_v = int(height * (0.12 if portrait else 0.05))

    def ts(t):
        t = max(0.0, t)
        h = int(t // 3600)
        m = int(t % 3600 // 60)
        s = t % 60
        return f"{h}:{m:02d}:{s:05.2f}"

    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sing,{font},{size},&H0035D8FF,&H00FFFFFF,&H00481B3A,&H64000000,-1,0,0,0,100,100,1,0,1,{max(2, size // 9)},{max(1, size // 22)},2,{int(width * 0.05)},{int(width * 0.05)},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    for ln in timeline["lines"]:
        start = ln["start"] + 0.02
        end = ln["end"] - 0.12
        text = ln["text"].replace("{", "(").replace("}", ")")
        if karaoke and ln.get("words"):
            # word-by-word highlight from the speech engine's real word timings
            wt = ln["words"]
            parts = []
            lead = int(round((ln.get("voice_offset", 0.05) + wt[0]["t"] - 0.02) * 100))
            if lead > 0:
                parts.append(f"{{\\k{lead}}}")
            for k, w in enumerate(wt):
                nxt = wt[k + 1]["t"] if k + 1 < len(wt) else max(ln["speech"], w["t"] + 0.4)
                cs = max(5, int(round((nxt - w["t"]) * 100)))
                parts.append(f"{{\\kf{cs}}}{w['text'].replace('{', '(').replace('}', ')')}")
            text = " ".join(parts)
        elif karaoke:
            words = text.split()
            syl = [max(1, count_syllables_word(w)) for w in words]
            total_syl = sum(syl)
            speech_cs = max(50, int(ln["speech"] * 100))
            parts = []
            for w, s in zip(words, syl):
                parts.append(f"{{\\kf{max(5, round(speech_cs * s / total_syl))}}}{w}")
            text = " ".join(parts)
        events.append(f"Dialogue: 0,{ts(start)},{ts(end)},Sing,,0,0,0,,{text}")
    path.write_text(head + "\n".join(events) + "\n", encoding="utf-8")


def write_srt(timeline: dict, path: Path):
    def ts(t):
        ms = int(round(max(0.0, t) * 1000))
        h, ms = divmod(ms, 3600000)
        m, ms = divmod(ms, 60000)
        s, ms = divmod(ms, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    blocks = []
    for i, ln in enumerate(timeline["lines"], 1):
        blocks.append(f"{i}\n{ts(ln['start'] + 0.02)} --> {ts(ln['end'] - 0.12)}\n{ln['text']}\n")
    path.write_text("\n".join(blocks), encoding="utf-8")


def loudnorm(src: Path, dst: Path, target_lufs: float, cancel, log):
    cmd = [ffmpeg(), "-y", "-hide_banner", "-nostats", "-i", str(src), "-af",
           f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11", "-ar", "44100", "-ac", "2", str(dst)]
    code = process.run(cmd, lambda l: None, cancel, timeout=600)
    if code != 0:
        raise RuntimeError("FFmpeg loudness normalisation failed")


def assemble(clips: list[dict], audio: Path, out: Path, fps: int, total: float, crf: int, preset: str,
             subs_ass: Path | None, subs_srt: Path | None, cancel, log, on_progress=None):
    """clips: [{'path','duration' (nominal),'transition','transition_seconds'}] in order.

    Each clip except the last carries `transition_seconds` of extra frames which
    overlap with the next scene, so the final video length equals `total`."""
    cmd = [ffmpeg(), "-y", "-hide_banner", "-nostats", "-progress", "pipe:1"]
    for c in clips:
        cmd += ["-i", str(c["path"])]
    cmd += ["-i", str(audio)]
    a_idx = len(clips)
    if subs_srt:
        cmd += ["-i", str(subs_srt)]
    parts = []
    for i in range(len(clips)):
        parts.append(f"[{i}:v]settb=AVTB,fps={fps},format=yuv420p,setpts=PTS-STARTPTS[s{i}]")
    prev = "s0"
    offset = 0.0
    for i in range(1, len(clips)):
        c_prev = clips[i - 1]
        offset += c_prev["duration"]
        tr = c_prev.get("transition_seconds", 0.5)
        kind = c_prev.get("transition_to_next", "fade")
        if kind not in XFADE_TRANSITIONS or tr <= 0:
            kind = "fade"
            tr = 1.0 / fps
        parts.append(f"[{prev}][s{i}]xfade=transition={kind}:duration={tr:.4f}:offset={offset:.4f}[x{i}]")
        prev = f"x{i}"
    vlabel = prev
    if subs_ass:
        parts.append(f"[{vlabel}]subtitles={subs_ass.name}[vsub]")
        vlabel = "vsub"
    fc = ";".join(parts)
    cmd += ["-filter_complex", fc, "-map", f"[{vlabel}]", "-map", f"{a_idx}:a"]
    if subs_srt:
        cmd += ["-map", f"{a_idx + 1}:s", "-c:s", "mov_text", "-metadata:s:s:0", "language=eng"]
    cmd += ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p", "-r", str(fps),
            "-c:a", "aac", "-b:a", "192k", "-t", f"{total:.3f}", "-movflags", "+faststart", str(out)]
    cwd = str(subs_ass.parent) if subs_ass else None
    _run_with_progress(cmd, total, on_progress, cancel, log, cwd=cwd)


def extract_thumbnail(video: Path, out: Path, at: float, width: int):
    cmd = [ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{at:.2f}", "-i", str(video),
           "-frames:v", "1", "-vf", f"scale={width}:-2", str(out)]
    subprocess.run(cmd, capture_output=True, creationflags=process.CREATE_NO_WINDOW, timeout=120)
    return out.exists()


SPEAKER_COLOURS = ["&H0035D8FF", "&H00F7C13E", "&H0071D65B", "&H00FF8FBF", "&H00F7A63E", "&H008FE3FF", "&H00E85DC7"]


def write_story_ass(timeline: dict, path: Path, width: int, height: int, cast: list[dict], font: str = "Arial"):
    """Story subtitles: plain lines (no karaoke), coloured per speaker, narrator in white."""
    portrait = height > width
    size = int(min(width, height) * (0.062 if portrait else 0.055))
    margin_v = int(height * (0.12 if portrait else 0.045))
    colour = {c["id"]: SPEAKER_COLOURS[i % len(SPEAKER_COLOURS)] for i, c in enumerate(cast)}

    def ts(t):
        t = max(0.0, t)
        return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"

    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Story,{font},{size},&H00FFFFFF,&H00FFFFFF,&H00481B3A,&H64000000,-1,0,0,0,100,100,0.5,0,1,{max(2, size // 10)},{max(1, size // 24)},2,{int(width * 0.06)},{int(width * 0.06)},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    for ln in timeline["lines"]:
        text = ln["text"].replace("{", "(").replace("}", ")")
        col = colour.get(ln["speaker"])
        if col:
            text = "{\\c" + col + "}" + text
        events.append(f"Dialogue: 0,{ts(ln['start'] - 0.05)},{ts(ln['end'] + 0.35)},Story,,0,0,0,,{text}")
    path.write_text(head + "\n".join(events) + "\n", encoding="utf-8")
