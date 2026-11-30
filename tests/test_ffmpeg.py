"""FFmpeg assembly: transitions keep sync, audio is muxed, subtitles burn (TESTS 9-10)."""
import subprocess

import numpy as np
import pytest

from app.audio import synth
from app.content import rhyme_engine as R, timeline as TL
from app.core.config import tool_path
from app.video import ffmpeg_tools as FF

pytestmark = pytest.mark.skipif(not tool_path("ffmpeg"), reason="ffmpeg missing")


def _clip(path, color, seconds, fps=12):
    subprocess.run([tool_path("ffmpeg"), "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"color=c={color}:s=320x180:r={fps}:d={seconds}", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)],
                   check=True)


def test_assemble_with_transitions_audio_and_subtitles(tmp_path):
    ly = R.generate_lyrics({"topic": "bunny", "duration": 30, "seed": 1})
    tl = TL.compute_timeline(ly, "playful")
    total = tl["total"]
    durations = [total / 3] * 3
    clips = []
    for i, (c, d) in enumerate(zip(["red", "green", "blue"], durations)):
        p = tmp_path / f"c{i}.mp4"
        extra = 0.5 if i < 2 else 0
        _clip(p, c, d + extra)
        clips.append({"path": p, "duration": d, "transition_to_next": ["circleopen", "fade", "fade"][i], "transition_seconds": extra})
    audio = tmp_path / "a.wav"
    synth.write_wav(audio, np.zeros((int(total * synth.SR), 2)) + 0.01)
    ass, srt = tmp_path / "s.ass", tmp_path / "s.srt"
    FF.write_ass(tl, ass, 320, 180)
    FF.write_srt(tl, srt)
    out = tmp_path / "out.mp4"
    seen = []
    FF.assemble(clips, audio, out, 12, total, 23, "veryfast", ass, srt, None, lambda l: None, seen.append)
    info = FF.probe(out)
    assert info["has_video"] and info["has_audio"]
    assert abs(info["duration"] - total) < 0.25
    assert info["width"] == 320 and info["height"] == 180
    assert seen and seen[-1] > 0.9
    assert "\\kf" in ass.read_text(encoding="utf-8")
