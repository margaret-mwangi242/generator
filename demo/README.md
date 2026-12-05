# GENERATOR visual + voice demonstration (isolated)

Nothing in this folder (or in `blender/proto/`, `output/_prototype/`) is used by Song mode,
Story mode, lip-sync, karaoke or the genuine-singing workflow. It can be deleted without
affecting GENERATOR.

## Contents
| Path | What |
|---|---|
| `blender/proto/` | Prototype Blender code: Lily (girl) and Benny (bunny) characters, garden, stream, animation, cameras |
| `demo/lines.json` | Narration + dialogue used for both voice versions |
| `demo/kokoro/` | Isolated Kokoro-82M runtime (own venv) + model files |
| `demo/zira_ssml.ps1` | Windows Zira/David with SSML delivery (fallback voice) |
| `demo/build_audio.py` | Pitch shaping, timeline, lip-sync tracks, two soundtracks (Kokoro / Zira) |
| `output/_prototype/` | Rendered frames, MP4s, stills |

## Kokoro-82M (installed with approval)
| Item | Version / size | Licence (verified at source) |
|---|---|---|
| Model weights `kokoro-v1.0.int8.onnx` | 92.4 MB, SHA256 6e742170...6406cb | Apache-2.0 (hexgrad/Kokoro-82M model card) |
| Voices `voices-v1.0.bin` | 28.2 MB, SHA256 bca610b8...fbf7d | Apache-2.0 (part of Kokoro-82M) |
| `kokoro-onnx` 0.6.1 | runtime code | MIT |
| `onnxruntime` 1.32.0 | 16.7 MB wheel | MIT |
| `espeakng-loader` 0.2.4 | wrapper (MIT) bundling the espeak-ng library | espeak-ng: GPL-3.0 |
| `phonemizer` 3.6.0 | text to phonemes | GPL-3.0+ |

The GPL parts only matter if GENERATOR is redistributed with them bundled; the speech audio
you generate is not covered by the GPL. Disk used: venv 154 MB + models 115 MB.
