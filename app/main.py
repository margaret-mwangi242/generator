"""Start the GENERATOR dashboard: python -m app.main  (or run Start-GENERATOR.bat)."""
from __future__ import annotations

import argparse
import logging
import socket
import threading
import time
import webbrowser

import uvicorn

from app.core.config import LOG_DIR, load_settings


def _port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex((host, port)) != 0


def main():
    cfg = load_settings()["app"]
    ap = argparse.ArgumentParser(description="GENERATOR - AI Nursery Rhyme Studio")
    ap.add_argument("--host", default=cfg.get("host", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=cfg.get("port", 8765))
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    url = f"http://{args.host}:{args.port}/"
    if not _port_free(args.host, args.port):
        print(f"GENERATOR already seems to be running - opening {url}")
        if not args.no_browser:
            webbrowser.open(url)
        return
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.FileHandler(LOG_DIR / "server.log", encoding="utf-8"), logging.StreamHandler()])
    if not args.no_browser:
        threading.Thread(target=lambda: (time.sleep(1.5), webbrowser.open(url)), daemon=True).start()
    print(f"\n  GENERATOR - AI Nursery Rhyme Studio\n  Dashboard: {url}\n  Close this window to stop the studio.\n")
    uvicorn.run("app.server:app", host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
