"""OpenUtau bridge: syllable->note mapping and .ustx writing (no OpenUtau run needed)."""
from app.audio import openutau_bridge as OB


def _notes(n, step=0.5):
    return [{"t": 10 + i * step, "dur": step * 0.9, "midi": 60 + i} for i in range(n)]


def test_words_on_first_note_and_joined_syllables():
    res = OB.line_to_notes("Hello little bunny", _notes(6), 120)
    assert [r["lyric"] for r in res] == ["hello", "+", "little", "+", "bunny", "+"]
    for a, b in zip(res, res[1:]):
        assert a["position"] + a["duration"] <= b["position"]
        if b["lyric"] == "+":
            assert a["position"] + a["duration"] == b["position"]      # syllables of one word touch


def test_more_syllables_than_notes_splits_notes():
    res = OB.line_to_notes("Hello little bunny", _notes(3), 120)
    assert len(res) == 6 and res[0]["lyric"] == "hello"


def test_extra_notes_become_melisma():
    res = OB.line_to_notes("Hop", _notes(3), 120)
    assert [r["lyric"] for r in res] == ["hop", "+~", "+~"]


def test_ustx_file(tmp_path):
    p = tmp_path / "s.ustx"
    info = OB.write_ustx(p, [{"text": "Hop along", "notes": _notes(3)}], 112.0, "Chiaki")
    t = p.read_text(encoding="utf-8")
    assert 'ustx_version: "0.10"' in t and "singer: 'Chiaki'" in t
    assert "DiffSingerEnglishPhonemizer" in t and "renderer: DIFFSINGER" in t
    assert t.count("lyric:") == 3 and t.count("pitch: {data:") == 3
    assert info["lines"][0]["words"][0]["text"] == "Hop"


def test_subtitle_words_keep_capitals_and_punctuation(tmp_path):
    info = OB.write_ustx(tmp_path / "s.ustx", [{"text": "Bella sings, hooray!", "notes": _notes(4)}], 112.0, "Chiaki")
    assert [w["text"] for w in info["lines"][0]["words"]] == ["Bella", "sings,", "hooray!"]
    assert "lyric: 'bella'" in (tmp_path / "s.ustx").read_text(encoding="utf-8")
