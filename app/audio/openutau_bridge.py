"""Genuine singing via OpenUtau + DiffSinger (optional add-on, kept separate from the pipelines).

GENERATOR writes the composed melody + lyrics as an OpenUtau project (.ustx, format
verified against OpenUtau 0.1.576 source), opens it in OpenUtau, and the user exports
the mix (File > Export Audio > Mixdown To Wav File). OpenUtau has no command-line
render yet (PR #2162 unmerged), so that one click is required.

Lip-sync / karaoke timing comes from the same note data (word = first note start),
so it is note-accurate but not phoneme-accurate (OpenUtau does not report visemes).
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from app.content.lyrics import count_syllables_word
from app.core.config import ROOT

TOOLS = ROOT / "tools" / "openutau"
EXE = TOOLS / "OpenUtau.exe"
SINGERS = TOOLS / "Singers"
PHONEMIZER = "OpenUtau.Core.DiffSinger.DiffSingerEnglishPhonemizer"
TICKS = 480                       # OpenUtau resolution (ticks per quarter note), fixed


def status() -> dict:
    singers = [p.name for p in SINGERS.iterdir() if (p / "character.txt").exists()] if SINGERS.exists() else []
    chiaki = next((s for s in singers if "chiaki" in s.lower()), None)
    return {"installed": EXE.exists(), "exe": str(EXE), "singers": singers, "chiaki": chiaki,
            "ready": EXE.exists() and chiaki is not None,
            "credit": "Vocal: Chiaki" if chiaki else None}


def _words(text: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[A-Za-z']+", text)]


def line_to_notes(text: str, notes: list[dict], bpm: float) -> list[dict]:
    """Assign words/syllables of one lyric line to its melody notes.

    notes: [{'t','dur','midi'}] (seconds, absolute). Returns OpenUtau notes in ticks with lyrics,
    contiguous within each word so OpenUtau joins the syllables ('+' continuation notes)."""
    tps = bpm / 60.0 * TICKS
    words = _words(text)
    # what subtitles show: the original words with their capitals and punctuation
    shown = [t for t in text.split() if re.search(r"[A-Za-z]", t)]
    if len(shown) != len(words):
        shown = re.findall(r"[A-Za-z']+", text)
    syl = [max(1, count_syllables_word(w)) for w in words]
    notes = sorted(notes, key=lambda n: n["t"])
    if not notes or not words:
        return []
    # make the note count match the syllable count
    notes = [dict(n) for n in notes]
    while len(notes) < sum(syl):
        k = max(range(len(notes)), key=lambda i: notes[i]["dur"])
        a = notes[k]
        half = a["dur"] / 2
        notes[k:k + 1] = [dict(a, dur=half), dict(a, t=a["t"] + half, dur=half)]
    out = []
    i = 0
    for w, disp, n_syl in zip(words, shown, syl):
        for k in range(n_syl):
            n = notes[i]
            out.append({"word": disp, "lyric": w if k == 0 else "+", "t": n["t"], "dur": n["dur"], "midi": n["midi"]})
            i += 1
    for n in notes[i:]:                       # extra notes extend the final vowel (melisma)
        out.append({"word": out[-1]["word"], "lyric": "+~", "t": n["t"], "dur": n["dur"], "midi": n["midi"]})
    # ticks; notes of the same word must touch, other notes keep a small breath gap
    res = []
    for j, n in enumerate(out):
        pos = int(round(n["t"] * tps))
        end = int(round((n["t"] + n["dur"]) * tps))
        if j + 1 < len(out):
            nxt = int(round(out[j + 1]["t"] * tps))
            if out[j + 1]["lyric"] in ("+", "+~"):
                end = nxt                      # join syllables of one word
            else:
                end = min(max(end, nxt - 30), nxt)
        res.append({"position": pos, "duration": max(60, end - pos), "tone": int(n["midi"]), "lyric": n["lyric"],
                    "word": n["word"], "t": n["t"]})
    return res


def write_ustx(path: Path, lines: list[dict], bpm: float, singer: str, name: str = "GENERATOR song") -> dict:
    """lines: [{'text','notes':[...]}] -> .ustx file. Returns timing for karaoke/lip-sync."""
    all_notes = []
    timing = []
    for ln in lines:
        ns = line_to_notes(ln["text"], ln["notes"], bpm)
        all_notes += ns
        words, seen = [], set()
        for n in ns:
            if n["lyric"] not in ("+", "+~"):
                words.append({"t": n["t"], "text": n["word"]})
        timing.append({"words": words, "notes": [{"t": n["t"], "dur": n["duration"] / (bpm / 60.0 * TICKS)} for n in ns]})
    # resolve overlaps across line boundaries
    all_notes.sort(key=lambda n: n["position"])
    for a, b in zip(all_notes, all_notes[1:]):
        if a["position"] + a["duration"] > b["position"]:
            a["duration"] = max(30, b["position"] - a["position"])
    end = max((n["position"] + n["duration"] for n in all_notes), default=TICKS * 4)
    y = [f"name: {_q(name)}", 'ustx_version: "0.10"', "tempos:", f"- {{position: 0, bpm: {bpm:.3f}}}",
         "time_signatures:", "- {bar_position: 0, beat_per_bar: 4, beat_unit: 4}", "tracks:",
         f"- singer: {_q(singer)}", f"  phonemizer: {PHONEMIZER}", "  renderer_settings: {renderer: DIFFSINGER}",
         "  track_name: Vocals", "voice_parts:", "- name: Song", "  track_no: 0", "  position: 0",
         f"  duration: {end + TICKS}", "  notes:"]
    for n in all_notes:
        y += [f"  - position: {n['position']}", f"    duration: {n['duration']}", f"    tone: {n['tone']}",
              f"    lyric: {_q(n['lyric'])}",
              "    pitch: {data: [{x: -40, y: 0, shape: io}, {x: 40, y: 0, shape: io}], snap_first: true}",
              "    vibrato: {length: 0, period: 175, depth: 25, in: 10, out: 10, shift: 0, drift: 0, vol_link: 0}"]
    path.write_text("\n".join(y) + "\n", encoding="utf-8")
    return {"lines": timing, "notes": len(all_notes), "end_seconds": end / (bpm / 60.0 * TICKS)}


def _q(s: str) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def open_in_openutau(ustx: Path) -> None:
    if not EXE.exists():
        raise RuntimeError("OpenUtau is not installed (tools\\openutau)")
    subprocess.Popen([str(EXE), str(ustx)], cwd=str(TOOLS))


def sung_visemes(note_timing: list[dict]) -> list[dict]:
    """Approximate mouth track from notes: open on each sung note, brief close between words."""
    out = []
    for n in note_timing:
        d = max(0.06, n["dur"] - 0.04)
        out.append({"t": round(n["t"], 3), "d": round(d * 0.25, 3), "v": 1})
        out.append({"t": round(n["t"] + d * 0.25, 3), "d": round(d * 0.75, 3), "v": 2})
    return out
