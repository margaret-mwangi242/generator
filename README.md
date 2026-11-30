# GENERATOR · AI Nursery Rhyme Studio

Type an idea, press **GENERATE VIDEO**, and get a finished, original 3D-animated
nursery-rhyme video (MP4) with music, narration, karaoke subtitles and a thumbnail.
Everything runs **offline on this laptop**, with no paid APIs, no subscriptions and no cloud GPUs.

```
idea → original lyrics → storyboard → narration → original music → 3D animation (Blender)
     → scene clips + transitions + subtitles (FFmpeg) → MP4 + thumbnail + YouTube data
```

## Start

Double-click **`Start-GENERATOR.bat`**. The dashboard opens at <http://127.0.0.1:8765>.
Close the black console window to stop the studio.

The first start creates `.venv` and installs the pinned packages (about 60 MB). After that,
go to **Settings → Detect again** once so GENERATOR tests which Blender render engine works
on this computer.

### Make a video
1. **Create Video** → type a topic, e.g. *"a happy bunny hopping in the garden"* (or click a quick-start template on Home).
2. Optional: pick characters, environment, music style and voice; press **✨ Write lyrics** and edit them;
   press **🎬 Build storyboard** and change actions, camera, transitions or props per scene.
3. Press **▶ GENERATE VIDEO**. Watch live progress (stages, measured frame counts, elapsed time).
   You can cancel, and **Retry** resumes, reusing finished scenes.
4. The video plays in the dashboard. Files are in `output/<project-id>/`.

**Draft first:** a 45-second video at Draft quality (640×360, 12 fps) takes about **10 minutes**
on this laptop. Standard 540p/24 fps takes about 3× longer, and 720p about 6× longer. Scenes are cached per
quality, so edit → re-render only re-renders what changed.

## Features

| Area | What you get |
|---|---|
| Dashboard | Home (stats, storage, templates, recent/completed/failed), Create, Projects, Character, Environment, Audio and Video Studios, Jobs & Logs, Settings |
| Lyrics | Offline rule-based engine, 13 song types (nursery rhyme, counting, alphabet, colours, shapes, animals, good morning, bedtime, good habits, dance, story…), age groups, durations 30 s–3 min, repeating choruses, editable |
| Safety | Child-friendly word filter, protected character/brand blocklist, similarity warnings for famous songs |
| Storyboard | Automatic scenes (intro title card, 2 lines per scene, outro), actions from lyric keywords, camera shot & move, transitions, props, educational overlays (numbers with countable items, letters, colour words, shapes), fully editable |
| Characters | 13 original procedural 3D characters + custom characters (species, 4 colours, accessory); expressions, blinking, lip-sync |
| Animations | idle, walk, run, dance, jump, wave, clap, turn/spin, sit, look around, sleep (dance/jump/clap locked to the beat) |
| Environments | Magical forest, garden, farm, underwater, playground, bedroom, candy world, jungle, space, beach (day/night lighting, animated details) |
| Music | 7 styles (playful ukulele, bouncy pop, lullaby, marching band, tropical, space synth, music box) composed note-by-note, sing-along melody following the syllables |
| Voice | Offline Windows voices, "bright" child-friendly processing, speed control, optional Piper |
| Mix | Ducking under narration, 10 procedural sound effects auto-placed, loudness normalised to -16 LUFS |
| Video | Eevee rendering (auto fallback Workbench / Cycles CPU), xfade transitions, burned-in karaoke subtitles + soft subtitle track, 16:9 / 9:16 Shorts / 1:1, 4 quality presets |
| Output | MP4 (H.264/AAC, faststart), Blender-rendered thumbnail, `.srt` lyrics, YouTube metadata JSON, editable `.blend` per scene |
| Projects | Save / reopen / duplicate / delete (videos kept unless you choose otherwise), versioned outputs (`_v2`…) |

## Requirements (this machine)

Windows 11 · Python 3.13 · Blender 5.3 · FFmpeg 9.1 (paths in `configuration/settings.json`,
changeable in **Settings**). Python packages are pinned in `requirements.txt` and installed
into `.venv` only.

## Honest limitations

- **No real singing.** Text-to-speech *speaks* the lyrics in rhythm over a sing-along
  melody; it doesn't sing. Local singing synthesis (DiffSinger / OpenUtau-style voicebanks)
  needs large models, per-voicebank licences and phoneme timing work, so it's left as an optional
  future module (see `documentation/ARCHITECTURE.md`).
- **Lyrics are template-based.** No local language model is installed, so lyrics come
  from a rule-based engine with original hand-written couplets: reliable and always rhyming,
  but less varied than an LLM. An LLM backend could plug in later (see Architecture).
- **Only English** lyrics/voices are installed. You can type lyrics in another language, but the
  Windows voices read them with English pronunciation.
- **Graphics are stylised low-poly toys**, not feature-film quality. Integrated Intel UHD 620
  graphics renders about 1 frame/s at 360p. 1080p is possible but slow (hours for a long song).
- Windows voices: check Microsoft's terms before monetising (see `documentation/LICENSES.md`).
- YouTube upload is implemented but optional and **untested against a live account**
  (needs your own Google credentials, see `documentation/YOUTUBE.md`).

## Optional: Piper voices

1. Download a Piper Windows release from <https://github.com/OHF-Voice/piper1-gpl/releases> and
   a voice (`.onnx` + `.onnx.json`) from <https://huggingface.co/rhasspy/piper-voices>.
   **Read the voice's MODEL_CARD licence** before you choose it.
2. Put `piper.exe` and the voice files in `models/piper/`.
3. Restart GENERATOR. The voice appears in the voice list as *Piper …*.

(GENERATOR doesn't download models for you. This backend was implemented but not
tested, because Piper isn't installed here.)

## Tests

```bat
scripts\run-tests.bat                         :: fast tests (content, audio, API, FFmpeg)
set GENERATOR_SLOW=1 && scripts\run-tests.bat :: + Blender tests
.venv\Scripts\python.exe scripts\e2e_generate.py "a happy bunny" 30 draft   :: full video
```

## Storage

`cache/` holds temporary frames, clips and previews. Clean it in **Settings → Clean temporary files**.
Frames are deleted automatically after each scene is encoded. Finished videos (`output/`) and
projects (`projects/`) are never deleted automatically.

## Documentation

- `documentation/ARCHITECTURE.md`: how it works, how to extend it
- `documentation/LICENSES.md`: licences of every component, voice and font
- `documentation/YOUTUBE.md`: metadata and optional upload setup
