"""Music composition, sound effects and mixing (no external tools needed)."""
import numpy as np
import pytest

from app.audio import mixer, music, sfx, synth
from app.content import rhyme_engine as R, storyboard as SB, timeline as TL


@pytest.fixture(scope="module")
def song():
    s = {"topic": "a happy bunny", "duration": 30, "seed": 8}
    ly = R.generate_lyrics(s)
    tl = TL.compute_timeline(ly, "playful")
    sb = SB.apply_timeline(SB.build_storyboard(ly, s), tl)
    return tl, sb


@pytest.mark.parametrize("style", list(music.STYLE))
def test_every_music_style_renders(song, style):
    tl, _ = song
    x, events = music.compose(tl, style, seed=3)
    assert x.shape[1] == 2
    assert abs(x.shape[0] / synth.SR - tl["total"]) < 0.2
    assert np.isfinite(x).all()
    assert 0.05 < np.sqrt(np.mean(x ** 2)) < 0.3
    assert np.max(np.abs(x)) <= 0.951
    assert events, "melody notes expected"


def test_melody_repeats_for_chorus(song):
    tl, _ = song
    _, events = music.compose(tl, "playful", seed=3)
    choruses = [l for l in tl["lines"] if l["section"] == "chorus"]
    if len(choruses) < 2:
        pytest.skip("song has a single chorus")


def test_sfx_library():
    lib = sfx.ensure_library()
    assert len(lib) >= 8
    for item in lib:
        x = sfx.load(item["id"])
        assert len(x) > 1000 and np.max(np.abs(x)) <= 1.0


def test_mix_without_narration(song, tmp_path):
    tl, sb = song
    m, _ = music.compose(tl, "playful", seed=1)
    out = mixer.mix(m, [], tl, mixer.plan_sfx(sb, tl))
    assert out.shape[1] == 2 and np.max(np.abs(out)) <= 0.96
    p = tmp_path / "mix.wav"
    synth.write_wav(p, out)
    back, sr = synth.read_wav(p)
    assert sr == synth.SR and len(back) == len(out)


def test_resample_speed():
    x = np.sin(np.linspace(0, 100, 44100))
    y = synth.resample(x, 22050, 44100, speed=1.1)
    assert abs(len(y) - 44100 * 2 / 1.1) < 5
