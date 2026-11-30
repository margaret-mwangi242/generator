"""Lyrics data model helpers: parse/format the editable text form, count syllables."""
from __future__ import annotations

import re

SECTION_RE = re.compile(r"^\s*\[(?P<name>[^\]]+)\]\s*$")


def lyrics_to_text(lyrics: dict) -> str:
    out: list[str] = []
    counts: dict[str, int] = {}
    for sec in lyrics.get("sections", []):
        t = sec.get("type", "verse")
        counts[t] = counts.get(t, 0) + 1
        label = t.capitalize() if t == "chorus" else f"{t.capitalize()} {counts[t]}"
        out.append(f"[{label}]")
        out.extend(sec.get("lines", []))
        out.append("")
    return "\n".join(out).strip() + "\n"


def text_to_lyrics(text: str, title: str = "") -> dict:
    """Parse the editor text. Section headers like [Verse 1] / [Chorus] are optional;
    blank lines separate sections when no headers are used."""
    sections: list[dict] = []
    current: dict | None = None
    for raw in text.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        m = SECTION_RE.match(line)
        if m:
            name = m.group("name").strip().lower()
            stype = "chorus" if "chorus" in name else ("bridge" if "bridge" in name else "verse")
            current = {"type": stype, "lines": []}
            sections.append(current)
            continue
        if not line:
            # a blank line ends a section that had no explicit [Header]
            if current is not None and current.get("_implicit") and current["lines"]:
                current = None
            continue
        if current is None:
            current = {"type": "verse", "lines": [], "_implicit": True}
            sections.append(current)
        current["lines"].append(line[:140])
    for s in sections:
        s.pop("_implicit", None)
    sections = [s for s in sections if s["lines"]]
    return {"title": title, "sections": sections}


def all_lines(lyrics: dict) -> list[dict]:
    """Flatten into [{'text', 'section', 'section_index', 'line_in_section'}]."""
    out = []
    for si, sec in enumerate(lyrics.get("sections", [])):
        for li, line in enumerate(sec.get("lines", [])):
            out.append({"text": line, "section": sec.get("type", "verse"),
                        "section_index": si, "line_in_section": li})
    return out


def count_syllables_word(word: str) -> int:
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 0
    if len(w) <= 3:
        return 1
    w = re.sub(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$", "", w)
    w = re.sub(r"^y", "", w)
    groups = re.findall(r"[aeiouy]{1,2}", w)
    return max(1, len(groups))


def count_syllables(line: str) -> int:
    return sum(count_syllables_word(w) for w in re.findall(r"[A-Za-z']+", line))


def words(line: str) -> list[str]:
    return re.findall(r"[A-Za-z']+", line)
