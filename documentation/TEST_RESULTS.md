# Test results: 30 November 2026

Machine: Windows 11 Pro, i5-8350U, 16 GB RAM, Intel UHD 620 · Python 3.13.15 · Blender 5.3.0 · FFmpeg 9.1

Each test below was actually run; outcomes are as observed.

| # | Required test | How it was tested | Result |
|---|---|---|---|
| 1 | Launch the dashboard | `Start-GENERATOR.bat` → HTTP 200; `tests/test_api.py::test_dashboard_launches`; pages rendered in headless Edge (Home, Create, Character Studio, Video Studio, Settings) | ✅ Pass |
| 2 | Create a new project | API test + 3 real productions via the API | ✅ Pass |
| 3 | Generate original lyrics | `tests/test_content.py`: all 11 song categories, safety check, chorus repetition, determinism | ✅ Pass |
| 4 | Generate a storyboard | Scenes tile the timeline exactly; lines on bar lines; overlays timed; edits validated | ✅ Pass |
| 5 | Launch Blender in background | Engine probe (`Settings → Detect`): Eevee works (4.3 s) | ✅ Pass |
| 6 | Procedural character + environment | All 13 characters and 10 environments rendered as previews | ✅ Pass |
| 7 | Render an animation | `tests/test_blender.py` (2 characters, props, overlay, .blend saved) + 3 full productions | ✅ Pass |
| 8 | Generate an audio track | 7 music styles, SFX library, Windows narration, mix at -16.1 LUFS measured | ✅ Pass |
| 9 | Combine audio + video (FFmpeg) | `tests/test_ffmpeg.py`: xfade transitions, karaoke subs, duration within 0.25 s | ✅ Pass |
| 10 | Open and verify the final MP4 | ffprobe: H.264 640×360 12 fps + AAC 44.1 kHz + mov_text subtitles, 34.25 s; frames inspected visually | ✅ Pass |
| 11 | Display the video in the dashboard | Served with HTTP 206 range requests; player visible in Video Studio screenshot | ✅ Pass |
| 12 | Save and reopen a project | `test_project_lifecycle`: edit lyrics + scene + settings → save → reload → values persist | ✅ Pass |

Automated suite: **40 passed** (`GENERATOR_SLOW=1 pytest tests`, 56 s).

## Full productions (GENERATE VIDEO workflow, draft 360p/12 fps)

| Project | Format | Wall time | Output |
|---|---|---|---|
| "a happy bunny hopping in the garden" | 16:9 | 10 min 12 s | 34.25 s, 2.0 MB, thumbnail, SRT, YouTube JSON |
| "counting little ducklings on the farm" | 9:16 Shorts | ~10 min | 34.25 s, number overlays with countable items |
| "a frog leaping in the jungle", **cancelled at 60/435 frames then retried** | 16:9 | cancel 3 s (Blender killed); retry resumed at frame 61 | 34.2 s, cached narration/mix/scene reused |

Render speed: about 1.2 s per frame at 640×360 with Eevee on the UHD 620.

## Not tested
- YouTube upload (needs the user's own Google credentials; code included, button disabled until configured).
- Piper voices (Piper is not installed).
- Higher quality presets (540p/720p/1080p) were not rendered end-to-end; they use the same code path with
  different resolution/samples. Expect about 3×, 6× and 14× the draft render time.
