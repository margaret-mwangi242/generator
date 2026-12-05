"""Helper process for tests/test_recovery.py (Stage 4). Each instance is an isolated, test-owned process.

Always started with GENERATOR_HEAVYLOCK_TAG set (private test lock, fake sensors) and working only inside the given
folder under output/_tests/. GENERATOR_CRASH_AT=<point> makes it end abruptly at that write/rename/hash/encode point.
"""
import json
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class FakeJob:
    def __init__(self, workdir: Path):
        self.id = "test-job"
        self.scenes = []
        self.cancel_event = threading.Event()
        self.logf = Path(workdir) / "log.txt"

    def log(self, m):
        with open(self.logf, "a", encoding="utf-8") as fh:
            fh.write(f"[{os.getpid()}] {m}\n")

    def stage(self, *a, **k):
        pass

    def set_progress(self, *a, **k):
        pass

    def check_cancel(self):
        from app.core.process import Cancelled
        if self.cancel_event.is_set():
            raise Cancelled()


def run_masters(workdir: Path):
    from app.video import cinema as CIN
    specs = json.loads((workdir / "specs.json").read_text())
    orig = CIN.BR.render_scenes
    CIN.BR.render_scenes = lambda *a, **k: None          # frames are already on disk (synthetic)
    try:
        job = FakeJob(workdir)
        return CIN.render_scene_masters(job, specs, workdir / "render", workdir / "cache", workdir / "scenes", False,
                                        lambda n, s: None)
    finally:
        CIN.BR.render_scenes = orig


def _delivery_setup(workdir: Path):
    from app.video import cinema as CIN
    st = json.loads((workdir / "setup.json").read_text())
    specs, mdir = st["specs"], workdir / "render"
    table, total = CIN.clip_table(specs, mdir)
    audio = workdir / "mix.wav"
    sig = CIN.inputs_signature(specs, mdir, audio, None, None, st["crf"], st["preset"], st["parts_crf"], st["fps"],
                               st["width"], st["height"])
    return CIN, st, specs, mdir, table, total, audio, sig


def run_final(workdir: Path):
    CIN, st, specs, mdir, table, total, audio, sig = _delivery_setup(workdir)
    job = FakeJob(workdir)
    out, reused = CIN.deliver_final(table, total, st["fps"], audio, workdir / "out" / "story_final.mp4", st["crf"],
                                    st["preset"], mdir, sig, st["width"], st["height"], job.cancel_event, job.log)
    return {"path": str(out), "reused": reused}


def run_capcut(workdir: Path):
    CIN, st, specs, mdir, table, total, audio, sig = _delivery_setup(workdir)
    job = FakeJob(workdir)
    srt = workdir / "story.srt"
    return CIN.export_capcut(table, total, st["fps"], {"lines": []}, audio, srt, workdir / "out" / "story_capcut",
                             st["parts_crf"], st["preset"], job.cancel_event, job.log, mdir=mdir, sig=sig)


def run_clip(workdir: Path):
    from app.pipeline import _encode_clip_checked
    st = json.loads((workdir / "setup.json").read_text())
    _encode_clip_checked(workdir / "frames", st["fps"], workdir / "clips" / "s1.mp4", workdir / "clips" / "s1.hash",
                         st["hash"], st["frames"], 20, threading.Event())


def main():
    mode, arg = sys.argv[1], Path(sys.argv[2])
    if mode == "masters":
        print(json.dumps(run_masters(arg)))
    elif mode == "final":
        print(json.dumps(run_final(arg)))
    elif mode == "capcut":
        print(json.dumps(run_capcut(arg)))
    elif mode == "clip":
        run_clip(arg)
    elif mode == "atomic":
        from app.core import safe_io as SIO
        SIO.write_text_atomic(arg, "NEW CONTENT " * 1000)
    elif mode in ("shutdown_window", "ctrlc", "install_twice"):
        from app.core import safe_stop, shutdown

        def out(**kw):
            with open(arg, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(dict(kw, t=time.time())) + "\n")
                fh.flush()
                os.fsync(fh.fileno())

        class Mgr:
            def mark_all_interrupted(self, why):
                out(ev="interrupted", why=why)
        if mode == "ctrlc":
            # processes started from some shells inherit "ignore Ctrl+C"; restore normal handling (as in a normal
            # GENERATOR console window) so the test exercises the real path
            import ctypes
            ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)
        safe_stop.register("ffmpeg", lambda: out(ev="stop_called", reason=safe_stop.emergency_reason()), "test step")
        first = shutdown.install(Mgr(), window=(mode != "ctrlc"))
        if mode == "install_twice":
            second = shutdown.install(Mgr())
            r1 = shutdown.handle("test reason 1")
            r2 = shutdown.handle("test reason 2")
            out(ev="install", first=first, second=second, handle1=r1, handle2=r2,
                hwnd=bool(shutdown.window_handle()))
            return
        out(ev="ready", pid=os.getpid(), hwnd=shutdown.window_handle() or 0)
        t0 = time.time()
        try:
            while time.time() - t0 < 60:
                h = shutdown._state["handled"]
                if h and h.get("done"):
                    out(ev="handled", why=h["why"])
                    break
                time.sleep(0.05)
            time.sleep(0.5)               # Ctrl+C: Python's own handler raises KeyboardInterrupt here
        except KeyboardInterrupt:
            out(ev="keyboard_interrupt")
    elif mode == "send_ctrl_c":
        import ctypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        pid = int(sys.argv[2])
        k.FreeConsole()
        if not k.AttachConsole(pid):
            print("AttachConsole failed", ctypes.get_last_error())
            sys.exit(2)
        k.SetConsoleCtrlHandler(None, True)
        ok = k.GenerateConsoleCtrlEvent(0, 0)
        time.sleep(1)
        k.FreeConsole()
        sys.exit(0 if ok else 3)


if __name__ == "__main__":
    main()
