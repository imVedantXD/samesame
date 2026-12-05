"""The service layer: every change is a decision plus a receipt, can be undone, acts once
per request key, and a restart reproduces exactly the same catalogue."""
import json
import sqlite3
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from samesame.service import Catalogue
from samesame.store import Store

ROOT = Path(__file__).resolve().parents[1]
FEEDS = ROOT / "data" / "demo" / "feeds"


def open_catalogue(db, **kw):
    return Catalogue(db, feed_dir=FEEDS, ranker_url=None, **kw)


def fingerprint(cat):
    """Which options share a variant, and which records share a product."""
    E = cat.engine
    variants = sorted(tuple(sorted(o["key"] for o in v["members"])) for p in E.products.values() for v in p["variants"])
    return variants, sorted(E.pid_of.items()), sorted(E.reviews)


@pytest.fixture()
def cat(tmp_path):
    return open_catalogue(tmp_path / "c.db")


def test_store_receipts_form_a_chain_that_detects_tampering(tmp_path):
    store = Store(str(tmp_path / "s.db"))
    for n in range(4):
        store.receipt("tester", "note", f"subject {n}", {"n": n})
    assert store.verify_chain() == {"ok": True, "receipts": 4, "broken_at": None}
    raw = sqlite3.connect(tmp_path / "s.db")
    raw.execute("UPDATE receipt SET detail = ? WHERE id = 2", ('{"n": 99}',))      # someone edits history
    raw.commit()
    assert store.verify_chain()["ok"] is False and store.verify_chain()["broken_at"] == 2
    raw.execute("DELETE FROM receipt WHERE id = 2")                                # or deletes it
    raw.commit()
    assert store.verify_chain()["ok"] is False


def test_first_start_ingests_builds_and_leaves_receipts(cat):
    counts = cat.store.counts()
    assert counts["listing"] == 7547 and counts["mapping"] == counts["listing"]    # every listing is mapped
    assert counts["product"] == len(cat.engine.products) and counts["review_item"] == len(cat.engine.reviews)
    actions = [r["action"] for r in cat.audit()["receipts"]]
    assert actions == ["build", "ingest"] and cat.audit()["chain"]["ok"]


def test_teaching_is_recorded_replayed_once_and_undone(cat):
    before, base = len(cat.engine.reviews), fingerprint(cat)
    out = cat.teach("hotel", "Hollywood", "ignore", actor="asha", key="k-1")
    assert out["cleared"] >= 20 and len(cat.engine.reviews) == before - out["cleared"]
    again = cat.teach("hotel", "Hollywood", "ignore", actor="asha", key="k-1")     # the browser retried
    assert again["replayed"] is True and again["decision"] == out["decision"]
    assert len(cat.store.decisions()) == 1 and len(cat.engine.reviews) == before - out["cleared"]
    top = cat.audit()["receipts"][0]
    assert (top["actor"], top["action"], top["subject"]) == ("asha", "teach", "hollywood")
    undone = cat.undo(actor="asha")
    assert undone["undone"] == [out["decision"]] and len(cat.engine.reviews) == before
    assert fingerprint(cat) == base                                                # exactly the earlier catalogue
    assert cat.store.decisions() == [] and cat.store.counts()["decision"] == 1     # switched off, not deleted
    assert cat.undo()["undone"] is None                                            # nothing left to undo
    assert cat.audit()["chain"]["ok"]


def test_a_different_answer_is_one_action_and_one_undo(cat):
    item = next(r for r in cat.review(limit=200)["items"] if r["kind"] == "variant" and len(r["candidates"]) >= 2)
    before = len(cat.engine.reviews)
    out = cat.decide(item["id"], "different")
    assert len(out["decisions"]) == len(item["candidates"]) >= 2                   # one "not the same" row per candidate
    assert item["id"] not in cat.engine.reviews
    assert cat.undo()["undone"] == out["decisions"]                                # ... reversed together
    assert len(cat.engine.reviews) == before and item["id"] in cat.engine.reviews


def test_a_same_answer_links_the_option_and_survives_a_restart(tmp_path):
    db = tmp_path / "c.db"
    cat = open_catalogue(db)
    item = next(r for r in cat.review(limit=200)["items"] if r["kind"] == "variant" and r["candidates"])
    target = item["candidates"][0]["key"]
    cat.decide(item["id"], "same", same_as=target)
    cat.teach("hotel", "E", "convention", "board", "RO")
    option = tuple(item["listing"]["key"].split("|", 1))
    assert cat.engine.variant_of(option)[1]["id"] == cat.engine.variant_of(tuple(target.split("|", 1)))[1]["id"]
    want = fingerprint(cat)
    cat.store.db.close()
    again = open_catalogue(db)                                                     # a new process, same store
    assert fingerprint(again) == want
    assert again.store.counts()["listing"] == 7547 and again.audit()["chain"]["ok"]


def test_bad_input_is_refused_before_anything_changes(cat):
    decisions, receipts = cat.store.counts()["decision"], cat.store.counts()["receipt"]
    with pytest.raises(ValueError):
        cat.teach("hotel", "kingsize", "slot", "bed", "waterbed")                  # not a value the slot can take
    with pytest.raises(ValueError):
        cat.teach("hotel", "kingsize", "slot", "transfers", "private")             # a sightseeing slot
    with pytest.raises(ValueError):
        cat.teach("hotel", "NOBODY", "convention", "board", "RO")                  # unknown supplier
    with pytest.raises(ValueError):
        cat.teach("hotel", " ,, ", "ignore")                                       # nothing to teach
    item = next(r for r in cat.review(limit=200)["items"] if r["kind"] == "variant" and r["candidates"])
    with pytest.raises(ValueError):
        cat.decide(item["id"], "same", same_as="Z|not-a-candidate")
    with pytest.raises(KeyError):
        cat.decide("R-does-not-exist", "different")
    assert cat.store.counts()["decision"] == decisions and cat.store.counts()["receipt"] == receipts


def test_kill_switch_leaves_every_supplier_record_alone(tmp_path):
    off = open_catalogue(tmp_path / "off.db", automerge=False)
    assert all(len(p["recs"]) == 1 for p in off.engine.products.values())
    assert off.meta()["automerge"] is False


def test_live_offers_are_looked_up_not_rematched(cat):
    p = max(cat.snapshot["products"], key=lambda p: p["suppliers"])
    offers = [{"supplier": o["supplier"], "id": o["id"], "price_usd": o["price_usd"] * 0.5, "cancel_h": o["cancel_h"],
               "pay_later": o["pay_later"], "available": True} for v in p["variants"] for o in v["offers"]]
    out = cat.rank_live(offers + [{"supplier": "Z", "id": "new", "price_usd": 5.0}], days=7)
    assert out["engine"] == "python" and out["unmatched"] == ["Z|new"] and out["offers"] == len(offers) + 1
    assert [x["id"] for x in out["products"]] == [p["id"]]
    ranked = sum(len(v["shown"]) + len(v["dominated"]) for v in out["products"][0]["variants"])
    assert ranked == len(offers)                                                   # every live offer is placed, none lost


class FakeRanker:
    """Stands in for urlopen: records what was asked and answers, refuses, or declines."""

    def __init__(self):
        self.asked, self.mode = [], "up"

    def __call__(self, req, timeout=None):
        self.asked.append(req.full_url.rsplit("/", 1)[1].split("?")[0])
        if self.mode == "down":
            raise urllib.error.URLError("connection refused")
        if self.mode == "declines":
            raise urllib.error.HTTPError(req.full_url, 404, "no such product", {}, None)
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return json.dumps({"ok": True}).encode()


def link(monkeypatch):
    """Only the part of the service that talks to the ranker: no store, no build."""
    cat = Catalogue.__new__(Catalogue)
    cat.ranker_url, cat._ranker_retry_at, cat._ranker_stale = "http://127.0.0.1:1", 0.0, False
    fake = FakeRanker()
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    return cat, fake


def test_an_unreachable_ranker_is_left_alone_for_a_while(monkeypatch):
    cat, ranker = link(monkeypatch)
    ranker.mode = "down"
    assert cat._ranker("/healthz") is None and ranker.asked == ["healthz"]
    for path in ("/search?q=burj", "/product?id=P1", "/healthz"):          # the Python path answers these at once
        assert cat._ranker(path) is None
    assert ranker.asked == ["healthz"]                                      # ...without knocking again
    cat._ranker_retry_at, ranker.mode = 0.0, "up"                           # the wait is over and it is back
    assert cat._ranker("/healthz") == {"ok": True}
    ranker.mode = "declines"                                                # running, but refuses one request:
    assert cat._ranker("/product?id=nope") is None                          # Python answers that one
    ranker.mode = "up"
    assert cat._ranker("/healthz") == {"ok": True}                          # and the ranker is still trusted


def test_a_ranker_that_missed_a_snapshot_reloads_before_it_answers(monkeypatch):
    cat, ranker = link(monkeypatch)
    ranker.mode = "down"
    cat._ranker_stale = cat._ranker("/reload", post=True) is None           # what publish() does
    assert cat._ranker_stale and ranker.asked == ["reload"]
    cat._ranker_retry_at, ranker.mode = 0.0, "up"
    assert cat._ranker("/search?q=burj") == {"ok": True}
    assert ranker.asked == ["reload", "reload", "search"]                   # reload first, then the question
    assert not cat._ranker_stale
    assert cat._ranker("/search?q=burj") == {"ok": True} and ranker.asked[-2:] == ["search", "search"]

