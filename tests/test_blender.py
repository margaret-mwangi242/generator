"""Blender in background mode: probe, character + environment build, animation render (TESTS 5-7).

Slow (about 1-2 minutes). Run with:  set GENERATOR_SLOW=1 && .venv\\Scripts\\python -m pytest tests/test_blender.py
"""
import threading

import pytest

from app.core import library
from app.render import blender_runner as BR


@pytest.mark.slow
def test_engine_probe(tmp_path):
    res = BR.probe_engine("BLENDER_EEVEE", tmp_path / "probe.png")
    assert res["ok"], res


@pytest.mark.slow
def test_render_animated_scene(tmp_path):
    spec = {"id": "t1", "index": 1, "kind": "lyrics", "fps": 12, "frames": 6, "nominal_frames": 6, "global_start": 0,
            "bpm": 110, "width": 320, "height": 180, "engine": BR.choose_engine(), "samples": 4,
            "environment": {k: v for k, v in library.environment("garden").items() if k != "preview"},
            "night": False, "seed": 1,
            "characters": [{"def": library.character("bunny"), "action": "dance", "expression": "happy", "sings": True},
                           {"def": library.character("frog"), "action": "jump", "expression": "excited", "sings": False}],
            "camera": {"shot": "medium", "move": "orbit"}, "props": [{"type": "butterflies"}],
            "overlays": [{"text": "1", "start": 0, "end": None, "props": {"type": "balloons", "count": 1}}],
            "speech": [{"start": 0.0, "end": 0.4, "syllables": 3}], "title_card": False, "end_card": False,
            "hash": "test", "frames_dir": str(tmp_path / "frames"), "blend_path": str(tmp_path / "scene.blend")}
    progress = []
    BR.render_scenes([spec], tmp_path, threading.Event(), print, lambda d, t, c: progress.append((d, t)))
    assert BR.count_frames(tmp_path / "frames") == 6
    assert (tmp_path / "scene.blend").exists()
    assert progress[-1] == (6, 6)
