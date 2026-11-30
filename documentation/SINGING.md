# Vocals in GENERATOR: spoken, singing-style, and (planned) genuine singing

GENERATOR labels vocals honestly. There are three kinds:

| Mode | What it is | Status |
|---|---|---|
| **Spoken narration** | Windows voice speaks each lyric line on its bar, over the music | Working (default) |
| **Singing-style vocals** | The spoken line is cut into syllables and every syllable is re-pitched and re-timed onto its melody note (TD-PSOLA, numpy). The voice follows the tune, but it is **pitch-controlled speech, not genuine singing**. | Working, opt-in (Vocal style setting) |
| **Genuine singing (option B)** | OpenUtau + DiffSinger + the Chiaki English voicebank synthesise real sung vocals from the melody notes | **Not installed.** Plan below; waiting for approval |

## Singing-style (option A): measured results
- Pitch accuracy on a generated rhyme (Zira, 27 notes): median error **0.04 semitones**, 85% of notes within
  half a semitone, no octave errors. Measured with GENERATOR's own pitch tracker.
- Lip-sync and karaoke follow the *sung* timing: each word's mouth shapes are re-timed onto its notes.
- Limits: it still sounds like a speaking voice that has been auto-tuned. Consonants get stretched on long notes.
  The melody is transposed by whole octaves to sit near the voice's natural pitch, and you can fine-tune it with
  **Vocal pitch (semitones)**.

## Option B: genuine singing (OpenUtau + DiffSinger + Chiaki). Plan, NOT installed

### What would be downloaded (checked 2026-11-30)
| Item | Source | Download | On disk |
|---|---|---|---|
| OpenUtau 0.1.576 (latest stable, 2026-10-20), portable `OpenUtau-win-x64.zip` | github.com/openutau/OpenUtau releases | 168.5 MB | ~0.5 GB |
| Chiaki v1.7 (2026-11-30) `Chiaki.zip`, DiffSinger, includes its vocoder | huggingface.co/chiakic/chiaki-diffsinger | 451.3 MB (SHA256 c948c1fa…eb8cd9) | 515 MB |
| Working space (cache, renders) | | | ~0.5–1 GB |
| **Total** | | **~620 MB** | **< 2.5 GB** |

- **Install location (proposed):** `C:\Users\Maggie\generator\tools\openutau\` (portable: OpenUtau keeps its
  `Singers\`, `Cache\` and `prefs.json` next to the exe, so nothing is written elsewhere). Chiaki goes into
  `tools\openutau\Singers\Chiaki\`. Removing GENERATOR's `tools\` folder uninstalls everything.
- **Dependencies:** none extra. OpenUtau is self-contained (bundles .NET and ONNX Runtime 1.31 for CPU).
  DirectML (GPU) is available but its own project notes say it can crash, so GENERATOR would use CPU.
- **Hardware:** CPU-only works. RAM use is estimated at 1–3 GB. Render speed on this i5 has not been measured; the estimate is
  a few minutes per 1-minute song. It will be measured in the first test.

### Automation status (OpenUtau has no command-line render yet)
- **PR #2162 "OpenUTAU CLI"** (`OpenUtau.exe render --input x.ustx --output x.wav`) is **still open and not merged**.
  Its last CI run was in May; it is 361 commits behind master, its tests no longer compile, and a reviewer reported that
  every render fails. A community fix made it work on macOS only. There are no downloadable builds, so it can't
  be tested without installing the .NET SDK (~1–2 GB including packages) and hand-patching unreviewed code.
  **Recommendation: don't build it now.** Re-check when it is merged.
- **Workable today:** GENERATOR writes the song (notes and lyrics) as an OpenUtau project (`.ustx`) and opens OpenUtau.
  You press **File → Export Mixdown**. GENERATOR watches for the WAV and continues the video automatically.
  That is one click per song.

### Proposed test before integration
One short English nursery rhyme (about 20 s): GENERATOR-composed melody → `.ustx` → OpenUtau/Chiaki render →
check pitch accuracy against the notes → mix → karaoke and lip-sync timed from the note data → MP4.
The singing system would live in its own module (`app/audio/openutau_bridge.py`) and only run when
"Genuine singing (OpenUtau)" is selected, leaving spoken and singing-style modes untouched.

## Chiaki voicebank terms of use (copy saved 2026-11-30)

**Required attribution in every video that uses Chiaki:** `Vocal: Chiaki` (GENERATOR would add this to the YouTube
description automatically). If the voicebank were ever embedded in software you distribute, you'd also need to show the credit and version and include these terms.

Source: https://chiaki.ch/en/character/chiaki#chiaki-terms (English translation; **the Chinese version prevails**).
The terms state that new use is governed by the *latest* version, so re-read them before publishing.
The copy below came from the web page through a research step and has not yet been checked against the
`terms.txt` inside `Chiaki.zip`. That check will happen when (if) it is downloaded.

```
=== BEGIN CHIAKI TERMS (2026-11-30) ===
These terms apply to the Chiaki voicebank ("the voicebank") and to any audio generated with it. By downloading or using the voicebank, you agree to these terms.

You may
- Create songs, speech, and other works with the voicebank, and publish or sell them, including commissions, games, advertising, and ad revenue.
- Create works on any subject, including R-18 and political content.
- Make derivative works of the Chiaki character, and make and sell merchandise.
- Embed the voicebank (including its portrait and icon) in games, apps, singing voice editors, notation software, online services and other works, and distribute or offer it as part of them. You may charge for the work, but not for the voicebank alone.
- Train or build new models (singing, speech TTS, or voice conversion) from audio generated with the voicebank, and release them for free.
- Use the portrait and icon drawn by shONe on pages and works related to the voicebank, such as introductory articles and the cover art or music video of a song made with Chiaki.

When you use it
- Credit the voicebank, e.g. "Vocal: Chiaki". If you can't credit it within the work, the description, end credits, or a related web page is fine.
- When embedding the voicebank, show the credit and the voicebank version in the work or its documentation, and include these terms or a link to them.
- When embedding it, don't modify the model files (.onnx and embeds/) or deliberately change the voice. Converting, quantizing or optimizing the files to run them is fine, and so is adjusting configuration files and dictionaries for integration.
- If a work that embeds the voicebank charges its users, email voice@chiaki.ch with its name, publisher and a link. You don't need to wait for approval. If confidentiality prevents you from doing so beforehand, do so as soon as you can after release.
- Models trained on audio from the voicebank ("derived models") may be used for research and non-commercial purposes only. Contact us before selling a derived model or using one to make commercial works.
- When releasing a derived model, state that it is derived from Chiaki, and don't name it "Chiaki" or anything that could be mistaken for an official release.
- A derived model's own terms must likewise prohibit impersonating Chiaki or the creator and damaging the reputation of Chiaki or the creator, restrict commercial use, and require the same of any further derived models.

You may not
- Impersonate Chiaki or the creator: faking statements, making fake recordings, fraud, or presenting a work as the official or personal position of the creator.
- Use the voicebank in ways that damage the reputation of Chiaki or the creator. The creator decides what counts; subject matter alone (including R-18 and political content) does not.
- Defame, insult, or harass real people, groups, or products.
- Extract the weights from the voicebank's model files (.onnx and embeds/) to train, fine-tune, merge or port them into other models, convert the model back into a trainable form, or publish methods for doing so.
- Sell or distribute the voicebank itself on its own, modified, converted or not, or charge for the voicebank alone (for example as a paid voice pack). Distributing it embedded in a work that has functionality or content of its own is fine. To share it, share a link to the official download page instead of the files.
- Use the portrait or icon drawn by shONe for anything unrelated to the voicebank. Both are copyrighted by shONe.
- Claim the voicebank as your own work.
- Use the voicebank for anything illegal.

Vocoder
The bundled vocoder Chiaki-Vocoder is licensed under the Apache License 2.0. You may use it commercially, modify it and redistribute it, as long as LICENSE and NOTICE.txt are kept. The restrictions above on weight extraction, modifying model files and stand-alone distribution do not apply to the vocoder. Works made with the voicebank may be used commercially.

Other
- If you violate these terms, the creator may ask you to fix the violation, take works down or stop using the voicebank. If it is not fixed within 30 days of notice, your permission to use the voicebank ends. For impersonation, fraud, defamation, insults or harassment, weight extraction, or illegal use, permission ends immediately.
- These terms may be updated; the latest version applies to new use. Works already published and software versions already released are governed by the version in effect at that time. Later software releases and continuously offered services are governed by the latest version.
- If you need different conditions (such as a written license), contact the creator.
- The voicebank is provided as is. The creator is not liable for any damage arising from its use.
- If translations differ, the Chinese version prevails.

For special licensing or collaborations, email voice@chiaki.ch
=== END CHIAKI TERMS ===
```

### Risks to weigh
- Chiaki is **very new** (repository created 2026-11-25, versions released days apart, no download history yet).
  Pin v1.7 and keep this copy of the terms.
- The 30-day takedown clause applies if the creator considers a use damaging to Chiaki's reputation.
- English diction from a multilingual voicebank may sound slightly accented. Judge it in the test before relying on it.
