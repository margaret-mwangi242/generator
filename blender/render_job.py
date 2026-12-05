"""Blender entry point for GENERATOR.

Usage (run by the application, never manually required):
    blender.exe -b --factory-startup --python render_job.py -- job.json

job.json: {"mode": "scenes"|"character_previews"|"environment_previews"|"probe", ...}
Progress is reported on stdout as lines starting with "@@EVENT ".
"""
import json
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from genlib import scene_builder  # noqa: E402


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not argv:
        print("render_job.py: missing job file", file=sys.stderr)
        sys.exit(2)
    with open(argv[0], encoding="utf-8") as fh:
        job = json.load(fh)
    mode = job.get("mode")
    try:
        if mode == "scenes":
            for spec in job["scenes"]:
                pf = spec.get("pause_file")
                # Stage 3: a pause request stops cleanly at a checkpoint (between frame ranges or scenes)
                if pf and os.path.exists(pf):
                    scene_builder.emit("job_paused", before=spec["id"])
                    return
                if scene_builder.render_scene(spec) == "paused":
                    scene_builder.emit("job_paused", during=spec["id"])
                    return
        elif mode == "character_previews":
            for spec in job["items"]:
                scene_builder.render_character_preview(spec)
        elif mode == "environment_previews":
            for spec in job["items"]:
                scene_builder.render_environment_preview(spec)
        elif mode == "probe":
            scene_builder.probe(job)
        else:
            raise ValueError(f"unknown mode {mode}")
        scene_builder.emit("job_done")
    except Exception as exc:  # report and exit non-zero so the app can show the error
        traceback.print_exc()
        scene_builder.emit("error", message=f"{type(exc).__name__}: {exc}")
        sys.stdout.flush()
        os._exit(1)


main()
