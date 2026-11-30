"""Offline narration.

Default backend: the speech voices built into Windows (System.Speech / SAPI),
which need no download and no internet. Optional backend: Piper (open-source
neural TTS) if the user installs piper.exe and a voice model into models/piper.

Ordinary text-to-speech SPEAKS the lyrics rhythmically; it does not sing.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

import numpy as np

from app.core.config import CACHE_DIR, MODELS_DIR, tool_path
from . import synth

PS_SCRIPT = r"""
param([string]$manifest)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$job = Get-Content -Raw -Encoding UTF8 $manifest | ConvertFrom-Json
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
if ($job.voice) { $s.SelectVoice($job.voice) }
$s.Rate = [int]$job.rate
$s.Volume = 100
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(22050, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
foreach ($it in $job.lines) {
  $s.SetOutputToWaveFile($it.path, $fmt)
  $s.Speak([string]$it.text)
}
$s.SetOutputToNull()
$s.Dispose()
Write-Output "OK"
"""

LIST_SCRIPT = r"""
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.GetInstalledVoices() | Where-Object { $_.Enabled } | ForEach-Object {
  $v = $_.VoiceInfo
  Write-Output ($v.Name + '|' + $v.Culture + '|' + $v.Gender + '|' + $v.Age)
}
"""

CREATE_NO_WINDOW = 0x08000000


def _powershell() -> str:
    return shutil.which("powershell") or r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"


@lru_cache(maxsize=1)
def sapi_voices() -> tuple:
    try:
        out = subprocess.run([_powershell(), "-NoProfile", "-NonInteractive", "-Command", LIST_SCRIPT],
                             capture_output=True, text=True, timeout=60, creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return tuple()
    voices = []
    for line in out.stdout.splitlines():
        parts = line.strip().split("|")
        if len(parts) >= 3:
            voices.append({"id": f"sapi:{parts[0]}", "name": parts[0], "language": parts[1], "gender": parts[2],
                           "backend": "windows", "license": "Built into Windows - see README for publishing notes"})
    return tuple(voices)


def piper_voices() -> list[dict]:
    exe = tool_path("piper") or (str(MODELS_DIR / "piper" / "piper.exe") if (MODELS_DIR / "piper" / "piper.exe").exists() else None)
    if not exe:
        return []
    out = []
    for onnx in sorted((MODELS_DIR / "piper").glob("*.onnx")):
        out.append({"id": f"piper:{onnx.stem}", "name": f"Piper {onnx.stem}", "language": onnx.stem.split("-")[0],
                    "gender": "", "backend": "piper", "license": "See the voice's MODEL_CARD"})
    return out


def list_voices() -> list[dict]:
    return list(sapi_voices()) + piper_voices()


def _clean_text(text: str) -> str:
    return " ".join(text.replace('"', "").replace("\u201c", "").replace("\u201d", "").split())


def trim_silence(x: np.ndarray, sr: int, thresh: float = 0.01) -> np.ndarray:
    idx = np.where(np.abs(x) > thresh)[0]
    if len(idx) == 0:
        return x
    a = max(0, idx[0] - int(0.02 * sr))
    b = min(len(x), idx[-1] + int(0.08 * sr))
    return x[a:b]


def synthesize(lines: list[str], out_dir: Path, voice_id: str = "", rate: int = 0, style: str = "bright",
               log=print) -> list[dict]:
    """Synthesize every line to out_dir/line_XX.wav (44.1 kHz mono). Returns [{'path','duration'}]."""
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = Path(tempfile.mkdtemp(prefix="tts_", dir=CACHE_DIR))
    try:
        raw_paths = [raw_dir / f"raw_{i:02d}.wav" for i in range(len(lines))]
        if voice_id.startswith("piper:"):
            _piper(lines, raw_paths, voice_id.split(":", 1)[1])
        else:
            name = voice_id.split(":", 1)[1] if voice_id.startswith("sapi:") else voice_id
            available = [v["name"] for v in sapi_voices()]
            if name and name not in available:
                log(f"Voice '{name}' not installed - using the default Windows voice")
                name = ""
            if not name:
                female = [v["name"] for v in sapi_voices() if v["gender"].lower() == "female"]
                name = female[0] if female else (available[0] if available else "")
            if not available:
                raise RuntimeError("No Windows speech voices are installed (Settings > Time & language > Speech)")
            manifest = raw_dir / "manifest.json"
            manifest.write_text(json.dumps({"voice": name, "rate": int(rate),
                                            "lines": [{"text": _clean_text(t), "path": str(p)} for t, p in zip(lines, raw_paths)]}),
                                encoding="utf-8")
            script = raw_dir / "speak.ps1"
            script.write_text(PS_SCRIPT, encoding="utf-8")
            # -ExecutionPolicy Bypass applies to this one process only; no system policy is changed.
            res = subprocess.run([_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                                  "-File", str(script), "-manifest", str(manifest)],
                                 capture_output=True, text=True, timeout=600, creationflags=CREATE_NO_WINDOW)
            if res.returncode != 0 or "OK" not in res.stdout:
                raise RuntimeError(f"Windows speech failed: {res.stderr.strip()[-500:]}")
        results = []
        for i, rp in enumerate(raw_paths):
            x, sr = synth.read_wav(rp)
            x = trim_silence(x, sr)
            # "bright" = slightly higher and quicker - friendlier for children
            speed = 1.07 if style == "bright" else 1.0
            y = synth.resample(x, sr, synth.SR, speed=speed)
            peak = np.max(np.abs(y)) + 1e-9
            y = y / peak * 0.9
            p = out_dir / f"line_{i:02d}.wav"
            synth.write_wav(p, y)
            results.append({"path": str(p), "duration": round(len(y) / synth.SR, 3)})
        return results
    finally:
        shutil.rmtree(raw_dir, ignore_errors=True)


def _piper(lines, paths, model):
    exe = tool_path("piper") or str(MODELS_DIR / "piper" / "piper.exe")
    onnx = MODELS_DIR / "piper" / f"{model}.onnx"
    if not Path(exe).exists() or not onnx.exists():
        raise RuntimeError("Piper is not installed. See README > Optional: Piper voices")
    for text, path in zip(lines, paths):
        res = subprocess.run([exe, "--model", str(onnx), "--output_file", str(path)], input=_clean_text(text),
                             capture_output=True, text=True, timeout=120, creationflags=CREATE_NO_WINDOW)
        if res.returncode != 0:
            raise RuntimeError(f"Piper failed: {res.stderr[-400:]}")
