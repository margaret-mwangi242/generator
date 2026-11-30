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

---

# GENERATOR 2.0 verification: 30 November 2026 (evening)

Automated suite: **84 passed, 0 failed** (`GENERATOR_SLOW=1 pytest tests`, includes the Blender render tests).

## 10-minute story: "Benny Finds the Way Home" (draft 640x360, 12 fps)

| Check | How | Result |
|---|---|---|
| Playable MP4 | full decode, ffprobe | ✅ 551.5 s (9 min 11 s), 40.3 MB, H.264 + AAC, QC 12/12 |
| All 44 scenes | one frame per scene + title + end card, inspected | ✅ all 46 render units present, characters and environments correct |
| Dialogue | 135 lines, 82 character lines, 12 voices (Zira/David + pitch) | ✅ |
| Lip-sync | frames during 3 dialogue lines | ⚠️ mouths move, BUT timing ran 1.378x late (bug found and fixed, see below; this video predates the fix) |
| Subtitles | ASS/SRT inspected | ⚠️ whole-line subtitles coloured per speaker; **not** word-by-word for stories (songs have word karaoke) |
| Music | level in all 132 gaps between lines | ✅ underscore present everywhere, no silent stretch > 1 s |
| Sound effects | mix rebuilt without SFX and subtracted | ✅ 85/85 effects present and audible |
| Loudness | ebur128 | ✅ -15.9 LUFS, -1.5 dBTP |
| Thumbnail / YouTube JSON | inspected | ✅ (chapters present; several chapter names repeat) |
| Interrupted job record | jobs.json | ✅ original job shows "failed: exceeded 7200 s" (true), resume job "succeeded", project "complete" |
| Length | | ⚠️ 9:11, about 8% short of the 10-minute target |

Story-quality issues seen: helper lines repeat word for word across friends ("Hello there! You look a little
worried..."), several "Further along" / "A happy moment" scenes, some lines do not fit the place.

## Bugs found during verification (all fixed, with tests)

1. **Speech timing clock**: Windows speech reports positions on a 16 kHz clock while GENERATOR records 22.05 kHz.
   Mouth shapes and karaoke words ran 1.378x late, and the last ~25% of each line's events were dropped.
   Fixed by per-line calibration against the real audio length; measured word error now < 0.06 s
   (`test_word_events_match_audible_word_onsets`). Affects every video made before the fix (lip-sync and karaoke lag).
2. **Job history**: two GENERATOR processes overwrote each other's records in jobs.json. Now read-merge-write
   under a cross-process lock with atomic replace (`tests/test_jobs.py`).
3. **Story hero pronoun / title**: "The Little Little Girl Who Found His Way Home". Fixed (`test_story.py`).
