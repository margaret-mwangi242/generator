"""Lip-sync: real speech timing from Windows speech, viseme->mouth mapping, word-timed subtitles."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
from genlib import face  # noqa: E402  (pure python, no bpy)

from app.audio import tts
from app.content import rhyme_engine as R, storyboard as SB, timeline as TL
from app.content import lyrics as L


def test_viseme_map_covers_all_sapi_ids():
    assert set(face.VISEME_SHAPES) == set(range(22))
    assert face.VISEME_SHAPES[21][1] < 0.1      # p/b/m closes the lips
    assert face.VISEME_SHAPES[2][1] > 0.8       # "aa" opens wide


def test_mouth_follows_visemes():
    seg = {"start": 1.0, "end": 2.0, "syllables": 3,
           "visemes": [{"t": 1.0, "d": 0.2, "v": 21}, {"t": 1.2, "d": 0.3, "v": 2}, {"t": 1.5, "d": 0.4, "v": 21}]}
    closed = face.mouth_shape(1.1, [seg], (1.0, 0.15))
    opened = face.mouth_shape(1.35, [seg], (1.0, 0.15))
    silent = face.mouth_shape(3.0, [seg], (1.0, 0.15))
    assert closed[2] and opened[2] and not silent[2]
    assert opened[1] > 0.6 > closed[1]
    assert silent[1] == 0.15


@pytest.mark.skipif(not tts.sapi_voices(), reason="no Windows voices")
def test_windows_speech_reports_word_and_viseme_timing(tmp_path):
    res = tts.synthesize(["Hello little bunny, let's hop home!",
                          {"text": "I can help you!", "voice": tts.sapi_voices()[0]["id"], "pitch": 1.25, "rate": -2}],
                         tmp_path)
    for r in res:
        assert r["duration"] > 0.5
        assert len(r["words"]) >= 3 and len(r["visemes"]) >= 5
        ts = [w["t"] for w in r["words"]]
        assert ts == sorted(ts) and ts[-1] < r["duration"]
        assert all(0 <= v["v"] <= 21 for v in r["visemes"])
    assert [w["text"] for w in res[0]["words"]][:2] == ["Hello", "little"]


def test_timeline_carries_visemes_into_scenes():
    s = {"topic": "a happy bunny", "duration": 30, "seed": 2}
    ly = R.generate_lyrics(s)
    n = len(L.all_lines(ly))
    detail = [{"words": [{"t": 0.0, "text": "x"}], "visemes": [{"t": 0.1, "d": 0.2, "v": 2}]}] * n
    tl = TL.compute_timeline(ly, "playful", [1.5] * n, "3-5", detail)
    sb = SB.apply_timeline(SB.build_storyboard(ly, s), tl)
    lyr = [sc for sc in sb["scenes"] if sc["kind"] == "lyrics"]
    seg = lyr[0]["speech"][0]
    assert seg["visemes"][0]["t"] == pytest.approx(seg["start"] + 0.1, abs=1e-3)


def test_event_times_are_rescaled_to_the_audio_clock():
    # SAPI reports 16 kHz positions while we record 22.05 kHz: everything 1.378x late
    k = 22050 / 16000
    vis = [{"t": 0.0, "d": 1.0 * k, "v": 2}, {"t": 1.0 * k, "d": 1.0 * k, "v": 0}]
    words = [{"t": 1.0 * k, "text": "two"}]
    w2, v2 = tts.calibrate_events(words, vis, 2.0)
    assert abs(w2[0]["t"] - 1.0) < 1e-6 and abs(v2[1]["d"] - 1.0) < 1e-6
    assert tts.calibrate_events(words, vis[:0], 2.0) == (words, [])      # nothing to calibrate against


@pytest.mark.skipif(not tts.sapi_voices(), reason="Windows speech not available")
def test_word_events_match_audible_word_onsets(tmp_path):
    import numpy as np
    from app.audio import synth
    r = tts.synthesize([{"text": "One. Two. Three. Four. Five.", "voice": "", "rate": 0, "pitch": 1.0}], tmp_path)[0]
    x, sr = synth.read_wav(Path(r["path"]))
    h = int(sr * 0.02)
    env = np.array([np.sqrt(np.mean(x[i:i + h] ** 2)) for i in range(0, len(x) - h, h)]) > 0.05
    onsets = [i * 0.02 for i in range(1, len(env)) if env[i] and not env[i - 1]]
    assert len(r["words"]) == 5                                   # no words lost off the end
    for w in r["words"][1:]:                                      # every word within 0.2 s of a real onset
        assert min(abs(w["t"] - o) for o in onsets) < 0.2, (w, onsets)
