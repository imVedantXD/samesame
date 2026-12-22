#!/usr/bin/env python3
"""Start the whole demo. The same command on Windows, macOS and Linux.

    python run.py                    then open http://localhost:8000
    python run.py --port 9000        another port
    python run.py --host 0.0.0.0     reachable from other machines (default: this machine only)
    python run.py --fresh            forget earlier reviewer decisions and start from the feeds
    python run.py --no-automerge     the kill switch: nothing merges without a person

It builds the catalogue, starts the Go ranker if Go is installed, then serves the API and the
web demo. Without Go the same ranking rules run in Python and the header says "Ranker: Python".
Stop with Ctrl+C.
"""
import argparse
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent

if sys.version_info < (3, 10):
    sys.exit("SameSame needs Python 3.10 or newer. This is Python %d.%d." % sys.version_info[:2])


def in_use(host, port):
    """True when something already listens on this port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if os.name != "nt":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)     # as the server does: a just-closed port is free
        try:
            s.bind((host, port))
        except OSError:
            return True
    return False


def start_ranker(port):
    """Build and start the Go ranker. Returns its process, or None when Python has to answer."""
    if not shutil.which("go"):
        print("Go is not installed: the Python ranker will answer (same rules, slower).", flush=True)
        return None
    binary = ROOT / "bin" / ("samesame-ranker.exe" if sys.platform == "win32" else "samesame-ranker")
    binary.parent.mkdir(exist_ok=True)
    if subprocess.run(["go", "build", "-o", str(binary), "."], cwd=ROOT / "ranker").returncode:
        print("The Go ranker did not build: the Python ranker will answer.", flush=True)
        return None
    snapshot = os.environ.get("SAMESAME_SNAPSHOT", str(ROOT / "data" / "catalog.json"))
    proc = subprocess.Popen([str(binary), "-snapshot", snapshot, "-addr", f"127.0.0.1:{port}"])
    for _ in range(50):                                   # up to five seconds
        time.sleep(0.1)
        if proc.poll() is not None:
            print(f"The Go ranker stopped at once (is port {port} taken?): the Python ranker will answer.", flush=True)
            return None
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=1):
                return proc
        except OSError:
            pass
    proc.terminate()
    print("The Go ranker did not answer: the Python ranker will answer.", flush=True)
    return None


def main():
    ap = argparse.ArgumentParser(description="Start the SameSame demo: catalogue build, ranker, API and web page.")
    ap.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"),
                    help="address to listen on; 0.0.0.0 opens the demo to other machines (default: 127.0.0.1)")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    ap.add_argument("--ranker-port", type=int, default=int(os.environ.get("RANKER_PORT", "8090")))
    ap.add_argument("--fresh", action="store_true", help="delete the store first: no earlier reviewer decisions")
    ap.add_argument("--no-automerge", action="store_true",
                    help="kill switch: every match waits for a person (the same as SAMESAME_AUTOMERGE=0)")
    a = ap.parse_args()
    if in_use(a.host, a.port):
        sys.exit(f"Port {a.port} is already in use. Is SameSame still running in another window? "
                 f"Stop it there with Ctrl+C, or start this one with:  --port {a.port + 1}")
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    try:
        import uvicorn
        import samesame.api                                # noqa: F401  (fails here, clearly, if a package is missing)
    except ImportError as e:
        sys.exit(f"A Python package is missing ({e.name}). Install the requirements first:\n"
                 f"    {Path(sys.executable).name} -m pip install -r requirements.txt")
    build = [sys.executable, "-m", "samesame.cli", "build"] + (["--fresh"] if a.fresh else [])
    if subprocess.run(build, cwd=ROOT).returncode:
        sys.exit("The catalogue build failed: see the message above.")
    ranker = start_ranker(a.ranker_port)
    os.environ["SAMESAME_RANKER_URL"] = f"http://127.0.0.1:{a.ranker_port}" if ranker else ""
    if a.no_automerge:
        os.environ["SAMESAME_AUTOMERGE"] = "0"
    shown = "localhost" if a.host in ("127.0.0.1", "0.0.0.0", "localhost") else a.host
    print(f"\n    SameSame: open http://{shown}:{a.port} and press \"Guided tour\". Ctrl+C stops it.\n", flush=True)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # `kill` ends through the clean-up below, as Ctrl+C does
    try:
        uvicorn.run("samesame.api:app", host=a.host, port=a.port)
    finally:
        if ranker and ranker.poll() is None:
            ranker.terminate()
            try:
                ranker.wait(timeout=5)
            except subprocess.TimeoutExpired:
                ranker.kill()


if __name__ == "__main__":
    main()
