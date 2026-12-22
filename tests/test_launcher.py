"""`python run.py` is the one command in the README: build, ranker, API and web page.
This starts it for real, on its own ports and its own store, and stops it: once with Ctrl+C,
once the way `kill` or a process manager does."""
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def listening(port):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


@pytest.mark.skipif(sys.platform == "win32", reason="this test stops the launcher with a POSIX signal")
def test_run_py_serves_the_demo_and_cleans_up(tmp_path):
    serve_and_stop(tmp_path, signal.SIGINT)                       # Ctrl+C
    serve_and_stop(tmp_path, signal.SIGTERM)                      # kill


def serve_and_stop(tmp_path, stop_signal):
    port, ranker_port = free_port(), free_port()
    env = {**os.environ, "SAMESAME_DB": str(tmp_path / "catalog.db"), "SAMESAME_SNAPSHOT": str(tmp_path / "catalog.json")}
    for name in ("HOST", "PORT", "RANKER_PORT", "SAMESAME_RANKER_URL", "SAMESAME_REVIEW_TOKEN", "SAMESAME_AUTOMERGE"):
        env.pop(name, None)
    log = open(tmp_path / "run.log", "w", encoding="utf-8")                 # the second start reads the store of the first
    proc = subprocess.Popen([sys.executable, str(ROOT / "run.py"), "--port", str(port), "--ranker-port", str(ranker_port)],
                            cwd=tmp_path, env=env, stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"

    def get(path):
        with urllib.request.urlopen(base + path, timeout=10) as r:
            return r.headers.get_content_type(), r.read()
    try:
        for _ in range(240):                                      # the first build takes a few seconds
            if proc.poll() is not None:
                pytest.fail("run.py stopped:\n" + (tmp_path / "run.log").read_text(encoding="utf-8")[-2000:])
            try:
                meta = json.loads(get("/api/meta")[1])
                break
            except OSError:
                time.sleep(0.25)
        else:
            pytest.fail("run.py did not answer within a minute")
        assert meta["counts"]["listings"] == 7547 and meta["counts"]["products"] == 287
        assert meta["ranker"] == ("go" if shutil.which("go") else "python")
        assert get("/")[0] == "text/html" and b"Guided tour" in get("/")[1]
        assert get("/static/app.js")[0] == "text/javascript" and get("/static/app.css")[0] == "text/css"
        assert (tmp_path / "catalog.db").exists() and not (tmp_path / "data").exists()      # only where it was told to write
        assert listening(ranker_port) == bool(shutil.which("go"))
    finally:
        proc.send_signal(stop_signal)
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            pytest.fail(f"run.py did not stop on {stop_signal.name}")
        finally:
            log.close()
    assert not listening(port) and not listening(ranker_port)     # nothing is left running
