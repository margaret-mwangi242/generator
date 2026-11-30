# Licences and content originality

Checked November 2026. This is not legal advice; check the current terms yourself before monetising.

## What GENERATOR creates (yours to use)

| Content | How it is made | Status |
|---|---|---|
| Lyrics | Rule-based engine with hand-written original couplets (`app/content/rhyme_engine.py`) | Original |
| Melodies, chords, drums | Generated note-by-note with numpy synthesis (`app/audio/`) | Original, no samples |
| Sound effects | Procedurally synthesised (`app/audio/sfx.py`) | Original |
| 3D characters & worlds | Built from primitive shapes by code (`blender/genlib/`) | Original designs |
| Thumbnails, title cards | Rendered by Blender from the above | Original |

Built-in safeguards: a blocklist rejects famous protected characters/brands (Peppa,
Bluey, Cocomelon, Baby Shark, Disney characters…), and the app warns when lyrics resemble
well-known songs. Character names are generic ("Bella Bunny", "Leo Lion").

## Tools and libraries

| Component | Licence | Notes |
|---|---|---|
| Blender 5.3 | GPL-2.0-or-later | Used as an external program. Renders you make with Blender are yours; the GPL does not apply to output. |
| Blender built-in font (3D titles) | Open font licence (bundled with Blender) | Free to use in renders. |
| FFmpeg 9.1 (gyan.dev essentials build) | GPL-3.0 (build includes GPL components such as libx264) | Used as an external program; output videos are not covered by the GPL. |
| H.264 (libx264) | GPL | Distributing H.264 *encoders* has patent implications; publishing videos on YouTube does not. |
| Python 3.13 | PSF | |
| FastAPI, Starlette, Uvicorn, Pydantic | MIT / BSD-3 | |
| NumPy | BSD-3 | |
| pytest, httpx | MIT / BSD | Testing only |

## Voices

- **Default: Windows speech voices (Microsoft Zira / David, built into Windows).**
  No download and no cost. Microsoft's Windows licence covers personal use of these voices;
  it does **not** clearly grant rights to use their recordings in commercial or monetised
  videos. **If you plan to monetise, treat this as a risk**: switch narration off
  (music + karaoke subtitles only), or install a voice whose licence allows commercial use.
- **Optional: Piper.** The maintained engine is `OHF-Voice/piper1-gpl`, licensed
  **GPL-3.0-or-later**. The older MIT-licensed `rhasspy/piper` was archived in October 2025.
  GENERATOR only calls `piper.exe` as a separate program and never redistributes it, so the
  GPL does not affect your videos. Voice *models* each have their own licence, listed in
  their `MODEL_CARD`/dataset licence: some are CC0 or CC-BY (commercial use OK, with
  attribution for CC-BY) and many are **non-commercial only**. Check each voice before you
  monetise. GENERATOR never downloads a model automatically. See README → "Optional: Piper voices".

## Subtitle font

Karaoke subtitles use **Arial** by default (a font installed with Windows). Using installed
fonts to render text into a video is generally allowed by Microsoft's font terms. To be
extra safe, install an open-licence font (for example from fonts.google.com, OFL licence),
then change `subtitles.font` in Settings or `configuration/settings.local.json`.
