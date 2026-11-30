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

## Voices (researched 2026-11-30)

**Built-in Windows voices (Microsoft Zira, Microsoft David), used by GENERATOR.**
- Free, offline, already installed. GENERATOR uses them through System.Speech (SAPI 5), which also reports the word and
  mouth-shape timing used for lip-sync and karaoke.
- **Commercial use is unclear.** The Windows licence terms do not mention speech output at all, so they neither
  allow nor forbid monetized videos. Some other Microsoft product terms say media included with the software may be
  used "but not shared". The only explicitly licensed Microsoft option for commercial audio is paid **Azure TTS**
  (excluded here because it costs money). **Treat monetized use of Zira/David as an unverified risk.**
- In stories, characters are distinguished by pitch and speed. They are still Zira or David, and the Story Editor labels them that way.

**Extra free Windows voices (not installed; you chose to skip them for now).**
- Available: US Mark; UK George, Hazel, Susan; Australia James, Catherine; Canada Richard, Linda; India Ravi, Heera;
  Ireland Sean. Install via Settings → Time & language → Speech → Add voices (about tens of MB each, no official figure).
- They install as "OneCore" voices, which System.Speech **cannot see** without an unsupported registry copy (needs admin
  rights, may be undone by updates, arguably works around a technical restriction). A cleaner route would be the SAPI
  COM interface, but then it is **unknown whether lip-sync timing (visemes) still works**. That would need testing.
- Windows 11 "natural" voices (Jenny, Aria, Guy…) are in practice available to Narrator only.
- Same licence uncertainty as Zira/David.

**Piper (optional, not installed).** The engine (OHF-Voice/piper1-gpl) is GPL-3.0-or-later. The older MIT
rhasspy/piper was archived in October 2025. GENERATOR would only call `piper.exe` as a separate program. Each **voice
model has its own licence** (CC0, CC-BY with attribution, or **non-commercial only**). Check each `MODEL_CARD`.

**Genuine singing add-on (planned, not installed).** OpenUtau (MIT) + the Chiaki DiffSinger voicebank: commercial
use and ad revenue are allowed with the credit **"Vocal: Chiaki"**. Models derived from its output are non-commercial
only. Its vocoder is Apache-2.0. The full terms copy is in `documentation/SINGING.md`.

## Subtitle font

Karaoke subtitles use **Arial** by default (a font installed with Windows). Using installed
fonts to render text into a video is generally allowed by Microsoft's font terms. To be
extra safe, install an open-licence font (for example from fonts.google.com, OFL licence),
then change `subtitles.font` in Settings or `configuration/settings.local.json`.
