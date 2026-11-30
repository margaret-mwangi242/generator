"""Hardware detection and render-engine selection."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import time

from .config import CACHE_DIR, ROOT, save_hardware, tool_path, load_hardware
from .process import CREATE_NO_WINDOW


def _ps(cmd: str) -> str:
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd], capture_output=True,
                           text=True, timeout=30, creationflags=CREATE_NO_WINDOW)
        return r.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def system_info() -> dict:
    gpu = _ps("(Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name) -join '; '")
    cpu = _ps("(Get-CimInstance Win32_Processor | Select-Object -First 1 -ExpandProperty Name)")
    ram = _ps("[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB,1)")
    disk = shutil.disk_usage(ROOT)
    return {"os": f"{platform.system()} {platform.release()} ({platform.version()})", "cpu": cpu or platform.processor(),
            "cpu_threads": os.cpu_count(), "ram_gb": ram, "gpu": gpu, "python": platform.python_version(),
            "disk_free_gb": round(disk.free / 1e9, 1), "disk_total_gb": round(disk.total / 1e9, 1)}


def detect(log=print, cancel=None) -> dict:
    """Probe Eevee first (GPU raster, best looking), then Workbench, then Cycles on CPU."""
    from app.render.blender_runner import probe_engine
    info = system_info()
    info["blender"] = tool_path("blender")
    info["ffmpeg"] = tool_path("ffmpeg")
    info["probes"] = []
    chosen = None
    for eng in ("BLENDER_EEVEE", "BLENDER_WORKBENCH", "CYCLES"):
        log(f"Testing render engine {eng} ...")
        res = probe_engine(eng, CACHE_DIR / f"probe_{eng}.png", log, cancel)
        info["probes"].append(res)
        log(f"  -> {'works' if res['ok'] else 'FAILED'} ({res['seconds']} s)")
        if res["ok"]:
            chosen = eng
            break
    info["engine"] = chosen
    info["gpu_rendering"] = chosen == "BLENDER_EEVEE"
    info["detected_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    note = []
    if "UHD" in (info.get("gpu") or "") or "Intel" in (info.get("gpu") or ""):
        note.append("Integrated Intel graphics: Eevee works but is slow above 720p; Cycles GPU is not available.")
    info["notes"] = note
    save_hardware(info)
    return info


def cached() -> dict:
    return load_hardware()
