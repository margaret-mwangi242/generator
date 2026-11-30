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
# Records word boundaries and visemes (mouth shapes) with their audio positions.
Add-Type -ReferencedAssemblies System.Speech -TypeDefinition @"
using System; using System.Collections.Generic; using System.Speech.Synthesis;
public class GenRec {
  public List<string> E = new List<string>();
  public void Hook(SpeechSynthesizer s) {
    s.VisemeReached += (o, e) => E.Add("V\t" + e.AudioPosition.TotalMilliseconds + "\t" + e.Duration.TotalMilliseconds + "\t" + e.Viseme);
    s.SpeakProgress += (o, e) => E.Add("W\t" + e.AudioPosition.TotalMilliseconds + "\t" + e.Text);
  }
}
"@
$job = Get-Content -Raw -Encoding UTF8 $manifest | ConvertFrom-Json
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$rec = New-Object GenRec
$rec.Hook($s)
$s.Volume = 100
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(22050, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
foreach ($it in $job.lines) {
  if ($it.voice) { $s.SelectVoice([string]$it.voice) }
  $s.Rate = [int]$it.rate
  $rec.E.Clear()
  $s.SetOutputToWaveFile($it.path, $fmt)
  $s.Speak([string]$it.text)
  $s.SetOutputToNull()
  [System.IO.File]::WriteAllLines($it.path + ".txt", $rec.E)
}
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
                           "backend": "windows",
                           "license": "Built into Windows. Microsoft's terms neither clearly allow nor forbid monetized use of the speech output - treat commercial use as unverified."})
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


def trim_bounds(x: np.ndarray, sr: int, thresh: float = 0.01) -> tuple[int, int]:
    idx = np.where(np.abs(x) > thresh)[0]
    if len(idx) == 0:
        return 0, len(x)
    return max(0, idx[0] - int(0.02 * sr)), min(len(x), idx[-1] + int(0.08 * sr))


def trim_silence(x: np.ndarray, sr: int, thresh: float = 0.01) -> np.ndarray:
    a, b = trim_bounds(x, sr, thresh)
    return x[a:b]


def _read_events(path: Path) -> tuple[list, list]:
    """Parse the recorder output: word starts and visemes in milliseconds of raw audio."""
    words, vis = [], []
    if not path.exists():
        return words, vis
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split("\t")
        try:
            if parts[0] == "W" and len(parts) >= 3:
                words.append({"t": float(parts[1]) / 1000.0, "text": parts[2]})
            elif parts[0] == "V" and len(parts) >= 4:
                vis.append({"t": float(parts[1]) / 1000.0, "d": float(parts[2]) / 1000.0, "v": int(parts[3])})
        except ValueError:
            continue
    return words, vis


TIMING_VERSION = 2      # bump when event-time processing changes (invalidates cached speech timing)


def calibrate_events(words: list, vis: list, raw_seconds: float) -> tuple[list, list]:
    """Put SAPI event times on the real audio clock.

    SAPI reports AudioPosition in the engine's own sample clock (16 kHz for Zira/David), even when
    the wave is written at 22.05 kHz, so raw times run 22050/16000 = 1.378x too late. The viseme
    track covers the whole utterance, so its reported end must equal the raw audio length: that
    ratio is the correction, measured per line (works for any voice and any output rate)."""
    if not vis or raw_seconds <= 0:
        return words, vis
    end = max(v["t"] + v["d"] for v in vis)
    if end <= 0:
        return words, vis
    k = raw_seconds / end
    if abs(k - 1.0) < 0.03 or not 0.4 < k < 1.6:
        return words, vis
    return ([dict(w, t=w["t"] * k) for w in words],
            [dict(v, t=v["t"] * k, d=v["d"] * k) for v in vis])


def _resolve_sapi(name: str, log) -> str:
    available = [v["name"] for v in sapi_voices()]
    if not available:
        raise RuntimeError("No Windows speech voices are installed (Settings > Time & language > Speech)")
    if name and name not in available:
        log(f"Voice '{name}' not installed - using the default Windows voice")
        name = ""
    if not name:
        female = [v["name"] for v in sapi_voices() if v["gender"].lower() == "female"]
        name = female[0] if female else available[0]
    return name


def synthesize(lines: list, out_dir: Path, voice_id: str = "", rate: int = 0, style: str = "bright",
               log=print) -> list[dict]:
    """Synthesize every line to out_dir/line_XX.wav (44.1 kHz mono).

    `lines` items are strings, or dicts {'text','voice','rate','pitch'} for per-line voices
    (story dialogue). pitch > 1 raises the voice (it also speeds it up, which `rate` can offset).
    Returns [{'path','duration','words':[{'t','text'}],'visemes':[{'t','d','v'}]}] with times in
    seconds from the start of each processed wav. Piper lines have no timing data (empty lists).
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = Path(tempfile.mkdtemp(prefix="tts_", dir=CACHE_DIR))
    default_pitch = 1.07 if style == "bright" else 1.0
    items = []
    for ln in lines:
        if isinstance(ln, dict):
            items.append({"text": ln["text"], "voice": ln.get("voice") or voice_id, "rate": int(ln.get("rate", rate)),
                          "pitch": float(ln.get("pitch") or default_pitch)})
        else:
            items.append({"text": ln, "voice": voice_id, "rate": int(rate), "pitch": default_pitch})
    try:
        raw_paths = [raw_dir / f"raw_{i:03d}.wav" for i in range(len(items))]
        sapi_jobs = []
        for it, rp in zip(items, raw_paths):
            if it["voice"].startswith("piper:"):
                _piper([it["text"]], [rp], it["voice"].split(":", 1)[1])
            else:
                name = it["voice"].split(":", 1)[1] if it["voice"].startswith("sapi:") else it["voice"]
                sapi_jobs.append({"text": _clean_text(it["text"]), "path": str(rp), "voice": _resolve_sapi(name, log),
                                  "rate": max(-10, min(10, it["rate"]))})
        if sapi_jobs:
            manifest = raw_dir / "manifest.json"
            manifest.write_text(json.dumps({"lines": sapi_jobs}), encoding="utf-8")
            script = raw_dir / "speak.ps1"
            script.write_text(PS_SCRIPT, encoding="utf-8")
            # -ExecutionPolicy Bypass applies to this one process only; no system policy is changed.
            res = subprocess.run([_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                                  "-File", str(script), "-manifest", str(manifest)],
                                 capture_output=True, text=True, timeout=1800, creationflags=CREATE_NO_WINDOW)
            if res.returncode != 0 or "OK" not in res.stdout:
                raise RuntimeError(f"Windows speech failed: {res.stderr.strip()[-500:]}")
        results = []
        for i, (it, rp) in enumerate(zip(items, raw_paths)):
            x, sr = synth.read_wav(rp)
            words, vis = _read_events(Path(str(rp) + ".txt"))
            words, vis = calibrate_events(words, vis, len(x) / sr)
            a, b = trim_bounds(x, sr)
            x = x[a:b]
            speed = it["pitch"]
            y = synth.resample(x, sr, synth.SR, speed=speed)
            peak = np.max(np.abs(y)) + 1e-9
            y = y / peak * 0.9
            p = out_dir / f"line_{i:03d}.wav"
            synth.write_wav(p, y)
            dur = len(y) / synth.SR
            off = float(a) / sr

            def conv(tt):
                return round(float(max(0.0, (tt - off) / speed)), 4)
            words = [{"t": conv(w["t"]), "text": w["text"]} for w in words if conv(w["t"]) < dur]
            vis = [{"t": conv(v["t"]), "d": round(float(v["d"] / speed), 4), "v": v["v"]} for v in vis if conv(v["t"]) < dur]
            results.append({"path": str(p), "duration": round(dur, 3), "words": words, "visemes": vis})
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
