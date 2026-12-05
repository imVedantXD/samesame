"""The Go ranker and the Python reference must give the same answer, down to the reason text.

Python (`samesame.listing`, `samesame.rank`) is the specification; Go (`ranker/main.go`) is
what serves traffic. This test builds the Go binary, starts it on the demo snapshot and
compares the listing page, the product page and the live path. Skipped when Go is missing.
"""
import json
import shutil
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from samesame import listing

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="Go toolchain not installed")


def same(a, b, path="$"):
    """Deep equality with a tolerance on numbers; returns the first difference or None."""
    if isinstance(a, bool) or isinstance(b, bool) or a is None or b is None or isinstance(a, str) or isinstance(b, str):
        return None if a == b else f"{path}: {a!r} != {b!r}"
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return None if abs(a - b) <= 1e-6 * max(1.0, abs(a), abs(b)) else f"{path}: {a} != {b}"
    if isinstance(a, dict) and isinstance(b, dict):
        if set(a) != set(b):
            return f"{path}: keys differ {sorted(set(a) ^ set(b))}"
        return next((d for d in (same(a[k], b[k], f"{path}.{k}") for k in sorted(a)) if d), None)
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return f"{path}: {len(a)} items != {len(b)} items"
        return next((d for d in (same(x, y, f"{path}[{i}]") for i, (x, y) in enumerate(zip(a, b))) if d), None)
    return f"{path}: {type(a).__name__} != {type(b).__name__}"


@pytest.fixture(scope="module")
def go(engine, tmp_path_factory):
    work = tmp_path_factory.mktemp("ranker")
    binary = work / ("samesame-ranker.exe" if sys.platform == "win32" else "samesame-ranker")
    snap_file = work / "catalog.json"
    subprocess.run(["go", "build", "-o", str(binary), "."], cwd=ROOT / "ranker", check=True, capture_output=True)
    snapshot = engine.snapshot()
    snap_file.write_text(json.dumps(snapshot), encoding="utf-8")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([str(binary), "-snapshot", str(snap_file), "-addr", f"127.0.0.1:{port}"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"

    def call(path, body=None):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())
    try:
        for _ in range(100):
            try:
                call("/healthz")
                break
            except OSError:
                time.sleep(0.05)
        else:
            pytest.fail("the Go ranker did not start")
        yield call, json.loads(snap_file.read_text(encoding="utf-8"))
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def places(snapshot):
    out = {}
    for p in snapshot["products"]:
        out.setdefault((p["vertical"], p["city"]), []).append(p)
    return out


def test_listing_page_is_identical(go):
    call, snapshot = go
    checked = 0
    for (vertical, city), products in sorted(places(snapshot).items()):
        for days in (0.5, 3, 14, 60):
            for profile in listing.WEIGHTS:
                for sort, q in (("recommended", ""), ("price", ""), ("recommended", "bur"), ("recommended", "the pa")):
                    qs = urllib.parse.urlencode({"vertical": vertical, "city": city, "q": q, "days": days,
                                                 "profile": profile, "sort": sort, "limit": 40})
                    diff = same(call("/search?" + qs), listing.search(products, q, days, profile, sort, 40))
                    assert diff is None, f"{vertical} {city} days={days} {profile} {sort} q={q!r}: {diff}"
                    checked += 1
    assert checked >= 100


def test_product_page_is_identical(go):
    call, snapshot = go
    for products in places(snapshot).values():
        for p in sorted(products, key=lambda p: -sum(len(v["offers"]) for v in p["variants"]))[:6]:
            for days, profile in ((1, "price_first"), (14, "balanced"), (45, "flexible")):
                variants, lead = listing.rank_product(p, days, profile)
                got = call("/product?" + urllib.parse.urlencode({"id": p["id"], "days": days, "profile": profile}))
                diff = same(got, {"variants": variants, "lead_variant": lead["id"] if lead else None})
                assert diff is None, f"{p['name']} days={days} {profile}: {diff}"


def test_live_path_is_identical(go):
    call, snapshot = go
    offers = []
    for n, p in enumerate(snapshot["products"][:40]):
        for v in p["variants"]:
            for k, o in enumerate(v["offers"]):
                if (n + k) % 5 == 0:
                    continue                                              # this supplier did not answer
                offers.append({"supplier": o["supplier"], "id": o["id"], "price_usd": round(o["price_usd"] * (0.9 + 0.02 * ((n + k) % 11)), 2),
                               "cancel_h": o["cancel_h"], "pay_later": o["pay_later"], "available": o["available"]})
    offers.append({"supplier": "Z", "id": "never-seen", "price_usd": 10.0, "cancel_h": None, "pay_later": False, "available": True})
    for days, profile in ((2, "balanced"), (30, "flexible")):
        got = call("/rank", {"days": days, "profile": profile, "offers": offers})
        want = listing.rank_live(dict(snapshot), offers, days, profile)
        assert same(got, want) is None, same(got, want)
        assert got["unmatched"] == ["Z|never-seen"]                       # unknown offers are reported, not dropped
