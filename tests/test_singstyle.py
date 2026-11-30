"""Option A singing-style vocals: pitch accuracy, timing, labelling (no downloads)."""
import math

import numpy as np
import pytest

from app.audio import singstyle as SS, synth, tts


def _tone(f, secs, sr=synth.SR):
    t = np.arange(int(secs * sr)) / sr
    # buzzy harmonic tone ~ voiced speech
    return sum(np.sin(2 * np.pi * f * k * t) / k for k in range(1, 8)) * 0.3


def test_f0_tracker():
    assert abs(SS.measure_pitch(_tone(200, 0.5)) - 200) < 3


def test_psola_shifts_pitch_and_duration():
    y = SS.psola(_tone(200, 0.4), int(0.8 * synth.SR), lambda t: 300.0)
    assert len(y) == int(0.8 * synth.SR)
    assert abs(12 * math.log2(SS.measure_pitch(y) / 300.0)) < 0.5


def test_label_is_honest():
    assert "not genuine singing" in SS.LABEL


@pytest.mark.skipif(not tts.sapi_voices(), reason="no Windows voices")
def test_spoken_line_follows_melody(tmp_path):
    r = tts.synthesize(["Hop along little bunny"], tmp_path, tts.sapi_voices()[0]["id"], 0, "natural")[0]
    x, _ = synth.read_wav(r["path"])
    notes = [{"t": 10.0 + i * 0.5, "dur": 0.45, "midi": m, "line": 0} for i, m in enumerate([60, 62, 64, 65, 67, 69, 67])]
    tr = SS.vocal_transpose(notes, SS.measure_pitch(x))
    out = SS.sing_line(x, r["words"], r["visemes"], "Hop along little bunny", notes, 10.0, 4.0, tr)
    errs = []
    for n in notes:
        a = int((n["t"] - 10.0 + 0.12) * synth.SR)
        b = int((n["t"] - 10.0 + 0.35) * synth.SR)
        f = SS.measure_pitch(out["audio"][a:b])
        if f:
            e = abs(12 * math.log2(f / (440 * 2 ** ((n["midi"] + tr - 69) / 12))))
            errs.append(min(e, abs(e - 12)))     # the pitch tracker can report an octave off on breathy syllables
    assert len(errs) >= 3 and np.median(errs) < 0.5
    assert [w["text"] for w in out["words"]] == ["Hop", "along", "little", "bunny"]
    assert out["words"][1]["t"] == pytest.approx(0.5, abs=0.01)      # 'along' starts on note 2
    assert out["visemes"] and max(v["t"] for v in out["visemes"]) < 4.0
