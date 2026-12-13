#!/usr/bin/env python3
"""Launch Atomic Splash Studio on loopback; optionally open the browser."""
from __future__ import annotations

import argparse
import os
import threading
import webbrowser

import uvicorn


def main():
    p=argparse.ArgumentParser(description="Atomic Splash Studio — atelier local d'inférence")
    p.add_argument("--port", type=int, default=8765, help="Port du site local (défaut 8765)")
    p.add_argument("--no-browser", action="store_true", help="Ne pas ouvrir le navigateur")
    args=p.parse_args()
    if not 1024<=args.port<=65535:p.error("Le port doit être compris entre 1024 et 65535")
    url=f"http://127.0.0.1:{args.port}"
    # The Origin allowlist is configured for port 8765. User-chosen ports need
    # their origin explicitly registered before the server starts.
    from app.main import ALLOWED_ORIGINS
    ALLOWED_ORIGINS.add(url)
    ALLOWED_ORIGINS.add(f"http://localhost:{args.port}")
    print(f"\n  Atomic Splash Studio  →  {url}\n  Arrêter : Ctrl+C\n")
    if not args.no_browser:
        t=threading.Timer(1.3,lambda:webbrowser.open_new_tab(url));t.daemon=True;t.start()
    uvicorn.run("app.main:app",host="127.0.0.1",port=args.port,log_level="warning",access_log=False)


if __name__=="__main__": main()
