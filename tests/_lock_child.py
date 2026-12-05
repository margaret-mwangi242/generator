"""Helper process for tests/test_heavylock.py (each instance = one independent 'GENERATOR process' or launcher).

Always run with GENERATOR_HEAVYLOCK_TAG set, so it uses a private test lock (never the real one).
Writes JSON lines to the given output file.
"""
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.core import heavylock as H  # noqa: E402


def out(path, **kw):
    with open(f"{path}.{H.MY_PID}", "a", encoding="utf-8") as fh:      # one file per process: no interleaving
        fh.write(json.dumps(dict(kw, pid=H.MY_PID, t=time.time())) + "\n")


def main():
    mode, outf = sys.argv[1], sys.argv[2]
    if mode == "job":                       # a GENERATOR instance with its own JobManager and one heavy job
        title, secs, tmp = sys.argv[3], float(sys.argv[4]), Path(sys.argv[5])
        from app.core import jobs as J
        tmp.mkdir(parents=True, exist_ok=True)
        J.INDEX = tmp / f"jobs_{H.MY_PID}.json"          # private job history: never touches the real one
        J.LOG_DIR = tmp
        mgr = J.JobManager()
        job = J.Job("generate", title, {}, None, [("render", "Rendering", 1)])
        seen = []

        def watch():
            while job.status not in ("succeeded", "failed", "cancelled"):
                if job.message not in seen:
                    seen.append(job.message)
                    out(outf, ev="message", msg=job.message, title=title)
                time.sleep(0.05)
        threading.Thread(target=watch, daemon=True).start()

        def fn(j):
            j.stage("render")
            out(outf, ev="start", title=title, info=H.read_info())
            time.sleep(secs)
            out(outf, ev="end", title=title)
            return {}
        mgr.submit(job, fn, heavy=True)
        while job.status not in ("succeeded", "failed", "cancelled"):
            time.sleep(0.05)
        t0 = time.time()        # the worker thread releases the slot right after the job finishes: let it
        while (H.read_info() or {}).get("pid") == H.MY_PID and time.time() - t0 < 10:
            time.sleep(0.05)
        out(outf, ev="done", title=title, status=job.status)
    elif mode == "blender":                 # a Blender launch through GENERATOR's process runner
        from app.core import process
        from app.core.config import tool_path
        secs = float(sys.argv[3])
        expr = f"import time; print('BSTART', time.time(), flush=True); time.sleep({secs}); print('BEND', time.time(), flush=True)"

        def line(l):
            if l.startswith(("BSTART", "BEND")):
                out(outf, ev=l.split()[0], at=float(l.split()[1]))
        code = process.run([tool_path("blender"), "-b", "--factory-startup", "--python-expr", expr], line, timeout=300)
        out(outf, ev="exit", code=code)
    elif mode == "hold":                    # hold the slot for N seconds (simulated render)
        secs = float(sys.argv[3])
        H.acquire("render-sim", title="simulated render")
        out(outf, ev="acquired")
        time.sleep(secs)
        H.release()
        out(outf, ev="released")
    elif mode == "hold_with_child":         # hold, start a 'Blender' child, then wait to be killed
        child_secs = float(sys.argv[3])
        H.acquire("render-sim", title="render that will crash")
        p = subprocess.Popen([sys.executable, "-c", f"import time; time.sleep({child_secs})"])
        H.note_child(p.pid, "fake-blender")
        out(outf, ev="holding", child=p.pid)
        time.sleep(3600)
    elif mode == "acquire_once":
        label = sys.argv[3] if len(sys.argv) > 3 else "probe"
        rec = H.acquire("probe", title=label)
        out(outf, ev="acquired", label=label, abandoned=rec["previous_abandoned"])
        H.release()
        out(outf, ev="released", label=label, info_exists=H.INFO.exists())
    elif mode == "tree_driver":             # a benchmark-style DRIVER that starts its own long-running 'Blender'
        gc_secs, behaviour = float(sys.argv[3]), sys.argv[4]          # behaviour: stay (gets killed) | exit
        code = (f"import json,os,sys,time; sys.path.insert(0,{str(ROOT)!r}); from tests._lock_child import out; "
                f"out({outf!r}, ev='gc_started'); time.sleep({gc_secs}); out({outf!r}, ev='gc_end')")
        DETACHED_PROCESS = 0x00000008      # survives its parent, like a Blender a crashed driver leaves behind
        subprocess.Popen([sys.executable, "-c", code], creationflags=DETACHED_PROCESS, cwd=str(ROOT))
        out(outf, ev="driver_started")
        if behaviour == "stay":
            time.sleep(3600)
    elif mode == "status":
        out(outf, ev="status", status=H.status(), alive=H.is_same_process_alive(int(sys.argv[3]), int(sys.argv[4])))


if __name__ == "__main__":
    main()
