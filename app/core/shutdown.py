"""Stage 4: GENERATOR being closed or Windows shutting down / logging off -> safe stop of running heavy steps.

* Console control handler (Ctrl+C, Ctrl+Break, console window closed, log-off, shutdown): asks every running
  Blender/FFmpeg step to stop at its safe point (pause flag / FFmpeg's own "q" key), records running jobs as
  "interrupted" (never resumed automatically) and then lets the normal handling continue (returns False).
* A hidden top-level window receives WM_QUERYENDSESSION / WM_ENDSESSION (Windows does not deliver the console
  log-off/shutdown events to processes that have loaded user32). It ALWAYS allows the shutdown - GENERATOR never
  blocks or delays Windows - and does the same safe stop when the session really ends.

Nothing here kills a process. Everything is non-blocking (Windows gives a few seconds at most).
"""
from __future__ import annotations

import os
import threading
import time

CTRL_EVENTS = {0: "Ctrl+C", 1: "Ctrl+Break", 2: "the GENERATOR window was closed", 5: "Windows log-off",
               6: "Windows shutdown"}
WM_QUERYENDSESSION = 0x0011
WM_ENDSESSION = 0x0016

_state = {"installed": False, "handled": None, "handler": None, "wndproc": None, "hwnd": None, "manager": None,
          "thread": None, "thread_id": None}
_lock = threading.Lock()


def handle(why: str, log=None) -> bool:
    """The shutdown action (idempotent; the first reason wins). Returns True if it ran now, False if already done."""
    from . import safe_stop
    with _lock:
        if _state["handled"]:
            return False
        _state["handled"] = {"why": why, "at": time.time()}
    try:
        safe_stop.emergency(why, log)
    except Exception:
        pass
    mgr = _state["manager"]
    if mgr is not None:
        try:
            mgr.mark_all_interrupted(f"GENERATOR was closed ({why}) while this job was running")
        except Exception:
            pass
    _audit(why)
    _state["handled"]["done"] = True
    return True


def _audit(why: str):
    if os.environ.get("GENERATOR_HEAVYLOCK_TAG"):        # test processes never write to the real log folder
        return
    try:
        from .config import LOG_DIR
        with open(LOG_DIR / "shutdown_events.log", "a", encoding="utf-8") as fh:
            fh.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + f"pid {os.getpid()}: safe stop requested - {why}\n")
            fh.flush()
            os.fsync(fh.fileno())
    except Exception:
        pass


def install(manager=None, window: bool = True) -> bool:
    """Install once per process (repeated calls do nothing). Returns True if it was installed by this call."""
    with _lock:
        if manager is not None:
            _state["manager"] = manager
        if _state["installed"] or os.name != "nt":
            return False
        _state["installed"] = True
    _install_console_handler()
    if window:
        ready = threading.Event()
        th = threading.Thread(target=_window_thread, args=(ready,), name="generator-shutdown-window", daemon=True)
        _state["thread"] = th
        th.start()
        ready.wait(5)
    import atexit
    atexit.register(_teardown)            # no Windows callback may reach Python while it is shutting down
    return True


def _teardown():
    import ctypes
    from ctypes import wintypes
    try:
        if _state["handler"] is not None:
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.SetConsoleCtrlHandler.argtypes = [type(_state["handler"]), wintypes.BOOL]
            k32.SetConsoleCtrlHandler(_state["handler"], False)
        tid, th = _state["thread_id"], _state["thread"]
        if tid and th is not None and th.is_alive():
            u32 = ctypes.WinDLL("user32", use_last_error=True)
            u32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            u32.PostThreadMessageW(tid, 0x0012, 0, 0)          # WM_QUIT: the loop ends and destroys the window
            th.join(3)
    except Exception:
        pass


def _install_console_handler():
    import ctypes
    from ctypes import wintypes
    HANDLER = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)

    def handler(ctrl_type):
        why = CTRL_EVENTS.get(int(ctrl_type))
        if why:
            try:
                handle(why)
            except Exception:
                pass
        return False                      # let the normal handling continue (Python/uvicorn shut down cleanly)

    cb = HANDLER(handler)
    _state["handler"] = cb                # keep a reference: the callback must outlive this function
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.SetConsoleCtrlHandler.argtypes = [HANDLER, wintypes.BOOL]
    k32.SetConsoleCtrlHandler(cb, True)


def _window_thread(ready: threading.Event | None = None):
    """Hidden top-level window (not message-only: those do not get the session-end broadcast)."""
    try:
        import ctypes
        from ctypes import wintypes
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        u32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u32.DefWindowProcW.restype = LRESULT

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]

        def wndproc(hwnd, msg, wparam, lparam):
            if msg == WM_QUERYENDSESSION:
                return 1                  # always allow Windows to end the session - never block or delay it
            if msg == WM_ENDSESSION:
                if wparam:
                    try:
                        handle("Windows shutdown or log-off")
                    except Exception:
                        pass
                return 0
            return u32.DefWindowProcW(hwnd, msg, wparam, lparam)

        proc = WNDPROC(wndproc)
        _state["wndproc"] = proc
        k32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        k32.GetModuleHandleW.restype = wintypes.HMODULE           # 64-bit handle: must not be truncated to int
        hinst = k32.GetModuleHandleW(None)
        cls = WNDCLASSW()
        cls.lpfnWndProc = proc
        cls.hInstance = hinst
        cls.lpszClassName = f"GENERATOR_shutdown_{os.getpid()}"
        u32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
        u32.RegisterClassW.restype = wintypes.ATOM
        if not u32.RegisterClassW(ctypes.byref(cls)):
            return
        u32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                        wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        u32.CreateWindowExW.restype = wintypes.HWND
        hwnd = u32.CreateWindowExW(0, cls.lpszClassName, "GENERATOR safe shutdown", 0, 0, 0, 0, 0, None, None,
                                   hinst, None)          # never shown (no WS_VISIBLE)
        if not hwnd:
            return
        _state["hwnd"] = hwnd
        _state["thread_id"] = k32.GetCurrentThreadId()
        if ready is not None:
            ready.set()
        msg = wintypes.MSG()
        u32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        u32.GetMessageW.restype = wintypes.BOOL
        u32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
        u32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        u32.DispatchMessageW.restype = LRESULT
        while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u32.TranslateMessage(ctypes.byref(msg))
            u32.DispatchMessageW(ctypes.byref(msg))
        u32.DestroyWindow.argtypes = [wintypes.HWND]
        u32.DestroyWindow(hwnd)
        _state["hwnd"] = None
    except Exception:
        pass                              # shutdown handling is best-effort; the console handler still works
    finally:
        if ready is not None:
            ready.set()


def window_handle():
    return _state["hwnd"]


def _reset_for_tests():
    with _lock:
        _state["handled"] = None
