"""Quality comparison vs the 64-sample references (system Python + FFmpeg; read-only on all images).

python blender/proto/quality_report.py <out.json> <sheet_dir> <label=dir> [<label=dir> ...]
Full-frame SSIM and close-up crop SSIM (faces, fur, shadows, water, grass) vs run3b/s64,
plus side-by-side crop sheets (reference | candidate | 4x amplified difference).
"""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
FFMPEG = r"C:\Users\Maggie\Downloads\ffmpeg-9.1-essentials_build\ffmpeg-9.1-essentials_build\bin\ffmpeg.exe"
import os
REF = Path(os.environ.get("QREF", ROOT / "output/_prototype/bench/run3b/s64"))
FRAMES = [1, 120, 200, 240, 300, 400, 470, 650]
SHOTS = {1: "wide opening", 120: "hop tracking", 200: "two-shot", 240: "Benny close-up", 300: "over-shoulder",
         400: "Lily medium", 470: "Benny reaction", 650: "wide ending"}
# x, y, w, h in 1280x720 pixels
CROPS = {
    "benny_face_closeup": (240, (440, 80, 440, 420)),
    "lily_face": (400, (520, 240, 200, 200)),
    "benny_fur_face": (470, (440, 120, 320, 340)),
    "benny_face_ots": (300, (540, 230, 200, 220)),
    "contact_shadows": (120, (400, 460, 360, 200)),
    "water_hop": (120, (700, 470, 400, 110)),
    "water_twoshot": (200, (780, 560, 440, 100)),
    "grass_wide": (1, (0, 500, 640, 220)),
}


def ssim(a, b, crop=None):
    flt = ""
    if crop:
        x, y, w, h = crop
        c = f"crop={w}:{h}:{x}:{y}"
        flt = f"[0:v]{c}[a];[1:v]{c}[b];[a][b]ssim"
    else:
        flt = "[0:v][1:v]ssim"
    r = subprocess.run([FFMPEG, "-v", "info", "-i", str(a), "-i", str(b), "-lavfi", flt, "-f", "null", "-"],
                       capture_output=True, text=True)
    for l in r.stderr.splitlines():
        if "SSIM" in l and "All:" in l:
            return float(l.split("All:")[1].split()[0])
    return None


def main():
    out = Path(sys.argv[1])
    sheets = Path(sys.argv[2])
    sheets.mkdir(parents=True, exist_ok=True)
    sets = dict(a.split("=", 1) for a in sys.argv[3:])
    rep = {"reference": str(REF), "full": {}, "crops": {}}
    for label, d in sets.items():
        d = Path(d)
        rep["full"][label] = {SHOTS[f]: ssim(REF / f"f_{f:04d}.png", d / f"f_{f:04d}.png") for f in FRAMES
                              if (d / f"f_{f:04d}.png").exists()}
        rep["crops"][label] = {k: ssim(REF / f"f_{f:04d}.png", d / f"f_{f:04d}.png", c) for k, (f, c) in CROPS.items()
                               if (d / f"f_{f:04d}.png").exists()}
        print(label, rep["full"][label], rep["crops"][label], flush=True)
    out.write_text(json.dumps(rep, indent=1))
    # crop sheets: one per crop, rows = sets, columns = reference | candidate | |diff| x4
    for k, (f, (x, y, w, h)) in CROPS.items():
        ref = np.asarray(Image.open(REF / f"f_{f:04d}.png").convert("RGB"))[y:y + h, x:x + w].astype(np.int16)
        rows = []
        for label, d in sets.items():
            p = Path(d) / f"f_{f:04d}.png"
            if not p.exists():
                continue
            cand = np.asarray(Image.open(p).convert("RGB"))[y:y + h, x:x + w].astype(np.int16)
            diff = np.clip(np.abs(cand - ref) * 4, 0, 255)
            rows.append(np.concatenate([ref, cand, diff], axis=1))
        if rows:
            Image.fromarray(np.concatenate(rows, axis=0).astype(np.uint8)).save(sheets / f"crop_{k}.png")


main()
