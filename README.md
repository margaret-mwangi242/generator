# GENERATOR · Songs & Story Studio

A local 3D children's animation studio. Two production modes, both fully **offline**
(no paid APIs, no subscriptions, no cloud):

- **🎵 Songs / nursery rhymes:** original lyrics, original music, vocals, karaoke subtitles, dancing 3D characters.
- **📖 Animated stories (1–10 min):** original story, narrator plus character dialogue, characters that walk in, talk,
  react and lip-sync their own lines, camera cuts, mood music, sound effects, subtitles.

## Start

```bat
cd C:\Users\Maggie\generator
Start-GENERATOR.bat
```
Or double-click **`Start-GENERATOR.bat`**. The dashboard opens at <http://127.0.0.1:8765>.
Close the console window to stop it. (Without the batch file: `.venv\Scripts\python.exe -m app.main`.)

## Make a song
**Create Song** → topic → optional ✨ Write lyrics / 🎬 Build storyboard → **▶ GENERATE VIDEO**.
Vocal style:
- **Spoken narration** (default): the Windows voice speaks each line on the beat.
- **Singing-style vocals**: the voice is pitch-corrected onto the melody, syllable by syllable. It follows the tune,
  but it is **not genuine singing** (see `documentation/SINGING.md`).

## Make a story
**Create Story** → type an idea, e.g. *"A little rabbit gets lost in the forest and meets animals who help him
find his way home."* → choose a length (1, 2, **3**, 5, 8 or 10 minutes) → **✨ Write the story**.
Then edit anything in the **Story Editor**:
- **Scenes view:** place, mood, and for every line the speaker, emotion, action and text. Add, delete or reorder
  lines and scenes, **↻** rewrite a scene's dialogue, or **▶ Preview** to render just that scene.
- **Script text view:** the whole script as plain text, e.g. `BENNY (sad) [look_around]: Oh no!`.
- **Voices:** each character gets Zira or David with its own pitch and speed. The label shows exactly what is used.

Before a long render you see a **realistic time estimate for this laptop** and must confirm.
A 10-minute story takes about **3–3.5 hours** at Draft. Render runs in the background; **Cancel** is safe and
**Retry** resumes from the last finished scene.

## Series
**Series** → save a cast (characters, worlds, voices) → **＋ New episode** (song or story). Every episode uses the same
character designs and voice casting.

## Quality and output
| Preset | Resolution | fps | 45 s song | 10 min story | 10 min story file |
|---|---|---|---|---|---|
| Draft (default) | 640×360 | 12 | ~12–19 min | ~3.5–3.7 h | ~55 MB |
| Standard | 852×480 | 24 | ~1 h | ~12.5 h (overnight) | ~110 MB |
| High | 1280×720 | 24 | ~2.3 h | ~29 h (not practical) | ~210 MB |
| Full HD | 1920×1080 | 30 | ~6.5 h | ~83 h (not practical) | ~390 MB |

Times are estimates for the i5-8350U/UHD 620. The app calibrates them from your own finished renders.
Every video gets an automatic **quality check report**: file, full decode, duration, resolution, audio present,
loudness and peaks, subtitles, thumbnail, YouTube metadata. Problems come with a suggested fix.
Outputs go in `output/<project>/`: MP4, thumbnail, `.srt` subtitles, YouTube JSON (title, description, tags, playlist,
made-for-kids). Nothing is ever uploaded automatically.

## Honest limitations
- **Voices:** only Windows Zira and David are installed. Characters are told apart by pitch and speed, so they are not
  separate actors. Microsoft's terms neither clearly allow nor forbid monetized use of Windows speech output
  (`documentation/LICENSES.md`).
- **Singing:** genuine sung vocals need the optional OpenUtau + DiffSinger + Chiaki add-on, which is **not installed**.
  The plan and terms are in `documentation/SINGING.md` and await your approval. Singing-style is the offline fallback.
- **Writing is rule-based** (no AI model). Stories and songs are original and coherent but follow recognisable patterns.
- **Animation is procedural** (code-driven poses, not hand-keyed). Characters walk, talk, react and gesture, but they
  can't pick up objects, and interactions are posed rather than physically simulated.
- **Lip-sync** uses the mouth-shape timing that Windows speech reports (accurate to the spoken audio). For
  singing-style vocals those shapes are re-timed onto the notes. At 12 fps short sounds are averaged over a frame.
- **Rendering is slow on integrated graphics.** Render at Draft first and use higher presets only for finals.

## Tests
```bat
scripts\run-tests.bat                                   :: fast tests
set GENERATOR_SLOW=1 && scripts\run-tests.bat           :: + Blender tests
.venv\Scripts\python.exe scripts\e2e_generate.py "a happy bunny" 30 draft        :: full song video
.venv\Scripts\python.exe scripts\e2e_story.py "a lost rabbit finds home" 3 draft :: full story video
```

## Documentation
- `documentation/TEST_RESULTS.md`: what was tested and the results
- `documentation/ARCHITECTURE.md`: how it works, how to extend it
- `documentation/LICENSES.md`: licences of every component, voice and font
- `documentation/SINGING.md`: vocal modes, the genuine-singing plan, and the Chiaki terms copy
- `documentation/YOUTUBE.md`: metadata and the optional upload setup
