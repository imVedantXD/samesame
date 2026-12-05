"""Download the Fodors-Zagats restaurant benchmark used in section 10 of docs/RESULTS.md.

    python scripts/fetch_public_data.py

The files come from the DeepMatcher data release (University of Wisconsin-Madison) and are
not redistributed in this repository. Without them the benchmark skips that section.
"""
import argparse
import io
import sys
import urllib.request
import zipfile
from pathlib import Path

URL = "http://pages.cs.wisc.edu/~anhai/data1/deepmatcher_data/Structured/Fodors-Zagats/fodors_zagat_exp_data.zip"
WANTED = ("tableA.csv", "tableB.csv", "train.csv", "valid.csv", "test.csv")


def main(out=None):
    out = Path(out or Path(__file__).resolve().parents[1] / "data" / "external" / "fodors_zagats")
    out.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(URL, timeout=60) as r:
        archive = zipfile.ZipFile(io.BytesIO(r.read()))
    found = 0
    for name in archive.namelist():
        base = Path(name).name
        if base in WANTED:
            (out / base).write_bytes(archive.read(name))
            found += 1
    if found != len(WANTED):
        sys.exit(f"expected {len(WANTED)} files in the archive, found {found}")
    print(f"wrote {found} files to {out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out", nargs="?", help="folder to write to (default: data/external/fodors_zagats)")
    main(ap.parse_args().out)
