"""Command line: the offline job.

    python -m samesame.cli build            ingest feeds (first run), match, write store + snapshot
    python -m samesame.cli build --fresh    forget the store and start again from the feeds
    python -m samesame.cli stats            what is in the store

The paths default to the same environment variables as the API (SAMESAME_FEEDS, SAMESAME_DB,
SAMESAME_SNAPSHOT), so the offline job and the service always look at the same files.
"""
import argparse
import json
import os
import time
from pathlib import Path

from .service import ROOT, Catalogue
from .store import Store


def main():
    ap = argparse.ArgumentParser(prog="samesame", description="SameSame offline job")
    ap.add_argument("command", choices=["build", "stats"])
    ap.add_argument("--feeds", default=os.environ.get("SAMESAME_FEEDS", str(ROOT / "data" / "demo" / "feeds")))
    ap.add_argument("--db", default=os.environ.get("SAMESAME_DB", str(ROOT / "data" / "catalog.db")))
    ap.add_argument("--snapshot", default=os.environ.get("SAMESAME_SNAPSHOT", str(ROOT / "data" / "catalog.json")))
    ap.add_argument("--fresh", action="store_true", help="delete the store first")
    a = ap.parse_args()
    if a.fresh:
        for suffix in ("", "-wal", "-shm"):
            Path(a.db + suffix).unlink(missing_ok=True)
    if a.command == "stats":                         # read only: no build, no receipt
        if not Path(a.db).exists():
            raise SystemExit(f"no store at {a.db}; run: python -m samesame.cli build")
        store = Store(a.db)
        print(json.dumps({"store": store.counts(), "audit_chain": store.verify_chain()}, indent=1))
        return
    t = time.time()
    cat = Catalogue(a.db, feed_dir=a.feeds, snapshot_path=a.snapshot, started_by="offline job")
    print(json.dumps({"store": cat.store.counts(), "catalogue": cat._counts(), "audit_chain": cat.store.verify_chain(),
                      "seconds": round(time.time() - t, 1), "snapshot": a.snapshot}, indent=1))


if __name__ == "__main__":
    main()
