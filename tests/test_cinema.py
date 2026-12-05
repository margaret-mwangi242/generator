"""Cinema 1080p helpers: part grouping, speech-safe cuts, SRT slices, frame-exact segments (synthetic clips)."""
import subprocess
import threading
from pathlib import Path

import pytest

from app.core.config import QUALITY_PRESETS, resolution_for, tool_path
from app.video import cinema as CIN

FPS = 24


def test_preset_is_1080p24_png_scene_by_scene():
    p = QUALITY_PRESETS["cinema1080"]
    assert resolution_for("cinema1080", "16:9") == (1920, 1080)
    assert p["fps"] == 24 and p["fixed_fps"] and p["scene_by_scene"] and p["frame_format"] == "PNG"
    # the existing presets are unchanged
    assert QUALITY_PRESETS["fullhd"]["fps"] == 30 and QUALITY_PRESETS["fullhd"]["samples"] == 24
    assert "frame_format" not in QUALITY_PRESETS["hd"]


def _table(noms, trans=12):
    specs = [{"index": i + 1, "id": f"s{i}", "nominal_frames": n, "frames": n + (trans if i < len(noms) - 1 else 0),
              "transition_to_next": "dissolve"} for i, n in enumerate(noms)]
    return CIN.clip_table(specs, Path("."))


def test_group_parts_30_to_60_seconds():
    table, total = _table([15 * FPS, 10 * FPS, 20 * FPS, 12 * FPS, 18 * FPS, 9 * FPS, 16 * FPS, 14 * FPS])
    parts = CIN.group_parts(CIN.cut_candidates(table, [], FPS), total, FPS)
    assert parts[0][0] == 0 and parts[-1][1] == total
    assert all(a[1] == b[0] for a, b in zip(parts, parts[1:]))          # contiguous, no gaps/overlaps
    assert all(30 * FPS <= b - a <= 60 * FPS for a, b in parts)


def test_cuts_skip_running_speech_and_follow_crossfade():
    table, total = _table([20 * FPS, 20 * FPS, 20 * FPS])
    lines = [{"start": 39.0, "end": 41.0, "text": "x"}]                  # spans the 2nd boundary (40 s)
    cuts = CIN.cut_candidates(table, lines, FPS)
    assert cuts == [20 * FPS + 12]                                       # 1st boundary, after the 0.5 s xfade


def test_srt_slice_retimes(tmp_path):
    lines = [{"start": 1.0, "end": 3.0, "text": "a"}, {"start": 31.0, "end": 33.0, "text": "b"}]
    CIN.write_srt_slice(lines, 30.0, 60.0, tmp_path / "p.srt")
    txt = (tmp_path / "p.srt").read_text()
    assert "b" in txt and "\na\n" not in txt and "00:00:01,020 --> 00:00:02,880" in txt


def _ff(*args):
    subprocess.run([tool_path("ffmpeg"), "-y", "-v", "error", *args], check=True)


def _framemd5(path):
    out = subprocess.run([tool_path("ffmpeg"), "-v", "error", "-i", str(path), "-map", "0:v", "-f", "framemd5", "-"],
                         capture_output=True, text=True, check=True).stdout
    return [l.split(",")[-1].strip() for l in out.splitlines() if l and not l.startswith("#")]


@pytest.mark.skipif(not tool_path("ffmpeg"), reason="ffmpeg not configured")
def test_parts_reproduce_master_frame_exact(tmp_path):
    noms = [30, 40, 26]
    table, total = _table(noms, trans=12)
    for c, src in zip(table, ("testsrc2", "smptebars", "rgbtestsrc")):
        c["path"] = tmp_path / f"{c['id']}.mp4"
        _ff("-f", "lavfi", "-i", f"{src}=size=320x180:rate={FPS}", "-frames:v", str(c["frames"]), "-c:v", "libx264",
            "-qp", "0", "-pix_fmt", "yuv420p", str(c["path"]))
    wav = tmp_path / "mix.wav"
    _ff("-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100", "-t", "5", "-ac", "2", str(wav))
    cancel = threading.Event()
    log = lambda _l: None
    CIN.render_segment(table, 0, total, FPS, wav, tmp_path / "master.mp4", 0, "ultrafast", cancel, log)
    cut = 30 + 12
    CIN.render_segment(table, 0, cut, FPS, wav, tmp_path / "p1.mp4", 0, "ultrafast", cancel, log, gop=FPS)
    CIN.render_segment(table, cut, total, FPS, wav, tmp_path / "p2.mp4", 0, "ultrafast", cancel, log, gop=FPS)
    m = _framemd5(tmp_path / "master.mp4")
    p = _framemd5(tmp_path / "p1.mp4") + _framemd5(tmp_path / "p2.mp4")
    assert len(m) == total == len(p)
    assert m == p, "parts laid end to end must equal the master frame for frame"
    assert CIN.verify_file(tmp_path / "p1.mp4", cut, FPS, 320, 180) == []
    assert CIN.verify_file(tmp_path / "p2.mp4", total - cut, FPS, 320, 180) == []
    for f, n in (("p1.mp4", cut), ("p2.mp4", total - cut), ("master.mp4", total)):
        info = subprocess.run([tool_path("ffprobe"), "-v", "error", "-show_entries", "stream=codec_type,duration,color_transfer",
                               "-of", "csv=p=0", str(tmp_path / f)], capture_output=True, text=True).stdout
        vids = [l for l in info.splitlines() if l.startswith("video")]
        auds = [l for l in info.splitlines() if l.startswith("audio")]
        assert "bt709" in vids[0], vids                       # colour transfer tagged BT.709 (not sRGB)
        assert abs(float(auds[0].split(",")[1]) - n / FPS) < 0.003, (f, auds)   # audio as long as the video


def test_cuts_keep_clear_of_speech_edges():
    table, total = _table([20 * FPS, 20 * FPS, 20 * FPS])
    c1 = 20 * FPS + 12                                                   # 20.5 s
    near = [{"start": 20.7, "end": 22.0, "text": "x"}]                   # starts 0.2 s after the cut point
    assert c1 not in CIN.cut_candidates(table, near, FPS)
    far = [{"start": 21.0, "end": 22.0, "text": "x"}]                    # 0.5 s away: allowed
    assert c1 in CIN.cut_candidates(table, far, FPS)


def test_no_safe_cut_gives_one_part_rather_than_cutting_speech():
    table, total = _table([25 * FPS, 25 * FPS])
    lines = [{"start": 24.0, "end": 26.5, "text": "long line across the boundary"}]
    assert CIN.group_parts(CIN.cut_candidates(table, lines, FPS), total, FPS) == [(0, total)]
