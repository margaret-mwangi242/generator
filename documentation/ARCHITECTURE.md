# Architecture

```
Browser dashboard (app/static, vanilla JS, no build step)
        │  JSON over http://127.0.0.1:8765 (local only)
        ▼
FastAPI server (app/server.py) ── JobManager (app/core/jobs.py)
        │                          one render worker thread + light job threads
        ▼
Pipeline (app/pipeline.py)
  validate ─ lyrics ─ voice ─ storyboard/timing ─ music & mix ─ render ─ encode ─ assemble ─ finish
     │         │        │            │                │            │        │         │
  safety   rhyme_engine tts.py  timeline.py       music.py    blender_runner  ffmpeg_tools.py
                              storyboard.py      mixer.py        │
                                                 sfx.py          ▼
                                                     Blender -b --python blender/render_job.py
                                                     blender/genlib: characters, animation,
                                                     environments, props, scene_builder
```

## Key design decisions

- **Audio is the master clock.** Narration is recorded first. `timeline.py` places each
  lyric line on whole bars long enough for its narration, slowing the tempo inside the
  style's range if needed. Scenes, lip-sync, beat-synced dancing, sound effects and karaoke
  subtitles are all derived from the same timeline, so picture and sound cannot drift.
- **Frame-exact scene boundaries.** Each scene renders `round(end*fps) - round(start*fps)`
  frames, plus extra "handle" frames that overlap the next scene for xfade transitions.
  The assembled video therefore has exactly the timeline's length.
- **Everything is cached and resumable.** Narration (hash of lines + voice), the audio mix,
  rendered frames (per scene spec hash) and encoded clips are reused. Retrying a failed or
  cancelled job continues where it stopped; editing one scene re-renders only that scene.
- **Real progress.** Render progress = frame files on disk / frames required. Encode and
  assemble progress come from FFmpeg's `-progress` output. Overall % is the stage-weighted
  sum of these measured values. Stages without a measurable quantity show an
  indeterminate bar, not an invented number.
- **Engine fallback.** Hardware detection probes Eevee → Workbench → Cycles(CPU). During
  production, if Eevee fails the remaining scenes are retried with Workbench automatically.
- **Modular characters.** All species share one rig (root › hips › head/arms, root › legs),
  so every animation works for every character. A new species is one feature function in
  `blender/genlib/characters.py` plus a JSON entry in `assets/library/characters.json`.
- **Never destroys finished work.** Outputs get `_v2`, `_v3` suffixes instead of being
  overwritten; cleanup only touches `cache/`.

## Folder layout

| Folder | Contents |
|---|---|
| `app/` | Python application (server, pipeline, content, audio, video, render) + dashboard |
| `blender/` | Blender-side scripts (`render_job.py`, `genlib/`) |
| `assets/library/` | Character and environment definitions (JSON) |
| `assets/previews/`, `assets/sfx/` | Generated previews and sound effects |
| `projects/<id>/` | `project.json`, narration, mix, `.blend` scenes, scene thumbnails, subtitles |
| `output/<id>/` | Finished MP4s, thumbnails, `_youtube.json`, `_lyrics.srt` |
| `cache/` | Temporary frames, clips, previews, job logs (safe to clean) |
| `configuration/` | `settings.json` (defaults), `settings.local.json` (your changes), `hardware.json` |

## Extending

- **New song category**: add couplet bank + chorus in `rhyme_engine.py`, keywords in `CATEGORY_KEYWORDS`.
- **New environment**: add a builder in `blender/genlib/environments.py` → `BUILDERS`, and an entry in `environments.json`.
- **New action**: add a pose function to `ACTIONS` in `blender/genlib/animation.py` and its label in `app/core/library.py`.
- **New music style**: add to `STYLE` in `app/audio/music.py` and `MUSIC_STYLES` in `app/content/timeline.py`.
- **Local LLM lyrics**: an LLM backend could replace `rhyme_engine.generate_lyrics` as long as it returns the same
  `{"title", "sections": [{"type", "lines"}]}` structure. Not included because no local model is installed.
