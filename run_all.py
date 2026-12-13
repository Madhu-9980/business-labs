from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import uvicorn
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

PORTAL_PORT = int(os.getenv("PORT", os.getenv("PORTAL_PORT", "8000")))
PORTAL_HOST = os.getenv("PORTAL_HOST", "0.0.0.0" if os.getenv("PORT") else "127.0.0.1")
TASK1_PORT = int(os.getenv("TASK1_PORT", "8001"))
TASK2_PORT = int(os.getenv("TASK2_PORT", "8002"))
TASK3_PORT = int(os.getenv("TASK3_PORT", "8003"))


def main() -> None:
    procs: list[subprocess.Popen[bytes]] = []

    print("Starting AI Tech Consultant unified application...")
    p1 = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(TASK1_PORT),
        ],
        cwd=str(ROOT / "task1-knowledge-brain"),
    )
    procs.append(p1)

    npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
    p2 = subprocess.Popen(
        [npm_cmd, "start"],
        cwd=str(ROOT / "task2-inbox-agent"),
    )
    procs.append(p2)

    p3 = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(TASK3_PORT),
        ],
        cwd=str(ROOT / "task3-meeting-to-scope"),
    )
    procs.append(p3)

    def shutdown(_sig: int = 0, _frame: object = None) -> None:
        print("\nStopping all services...")
        for p in procs:
            if p.poll() is None:
                p.terminate()
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, shutdown)

    time.sleep(1.0)
    print(f"\n  Open unified application at: http://{PORTAL_HOST}:{PORTAL_PORT}\n")

    try:
        sys.path.insert(0, str(ROOT / "portal"))
        uvicorn.run("gateway:app", host=PORTAL_HOST, port=PORTAL_PORT, log_level="warning")
    finally:
        shutdown()


if __name__ == "__main__":
    main()
