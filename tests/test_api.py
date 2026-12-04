"""The HTTP surface: reads, validation, the reviewer token, request keys and the UI files."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    work = tmp_path_factory.mktemp("api")
    mp = pytest.MonkeyPatch()
    mp.setenv("SAMESAME_DB", str(work / "api.db"))
    mp.setenv("SAMESAME_SNAPSHOT", str(work / "catalog.json"))
    mp.setenv("SAMESAME_RANKER_URL", "")                 # no Go process in this test: the Python path answers
    mp.setenv("SAMESAME_REVIEW_TOKEN", "s3cret")
    from samesame.api import app
    with TestClient(app) as c:
        yield c
    mp.undo()


AUTH = {"Authorization": "Bearer s3cret", "X-Reviewer": "asha"}


def test_health_meta_and_ui(client):
    assert client.get("/healthz").json()["ok"] is True
    meta = client.get("/api/meta").json()
    assert meta["ranker"] == "python" and set(meta["cities"]) == {"hotel", "sightseeing"}
    assert "Not TBO data" in meta["data_note"]                                    # the demo says what its data is
    assert "<title>SameSame" in client.get("/").text
    assert client.get("/static/app.js").status_code == 200 and client.get("/static/app.css").status_code == 200


def test_search_product_and_why(client):
    r = client.get("/api/search", params={"vertical": "sightseeing", "city": "Dubai", "q": "burj"}).json()
    assert r["total"] == 1 and r["engine"] == "python" and r["cards"][0]["suppliers"] == 6
    card = r["cards"][0]
    assert set(card["why"]) == {"coverage", "price", "flex", "reliability", "content"}   # every rank is explained
    page = client.get(f"/api/product/{card['id']}").json()
    assert len(page["variants"]) == card["variants"]
    lead = page["variants"][0]
    assert lead["shown"][0]["reason"] and lead["shown"][0]["rank"] == 1
    a, b = lead["members"][0]["key"], lead["members"][1]["key"]
    why = client.get("/api/why", params={"a": a, "b": b}).json()
    assert why["same_product"] and why["same_variant"]
    other = page["variants"][1]["members"][0]["key"]
    why = client.get("/api/why", params={"a": a, "b": other}).json()
    assert why["same_product"] and not why["same_variant"]                        # same tower, different ticket
    raw = client.get("/api/raw", params={"vertical": "sightseeing", "city": "Dubai", "q": "burj"}).json()
    assert raw["total"] == card["offers"]                                         # nothing is hidden by the merge


def test_reads_validate_their_input(client):
    assert client.get("/api/search", params={"vertical": "flights", "city": "Dubai"}).status_code == 422
    assert client.get("/api/search", params={"vertical": "hotel", "city": "Dubai", "days": -3}).status_code == 422
    assert client.get("/api/search", params={"vertical": "hotel", "city": "Dubai", "q": "x" * 200}).status_code == 422
    assert client.get("/api/product/P-nope").status_code == 404
    assert client.get("/api/why", params={"a": "A|nope", "b": "B|nope"}).status_code == 404
    empty = client.get("/api/search", params={"vertical": "hotel", "city": "Atlantis"}).json()
    assert empty["total"] == 0 and empty["cards"] == []                           # unknown city: empty page, no error
    assert client.post("/api/rank", json={"offers": [{"supplier": "A", "id": "x", "price_usd": -1}]}).status_code == 422


def test_writes_need_the_token_and_valid_facts(client):
    body = {"vertical": "hotel", "phrase": "hollywood", "kind": "ignore"}
    assert client.post("/api/teach", json=body).status_code == 401
    assert client.post("/api/teach", json=body, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.post("/api/undo").status_code == 401
    bad = {"vertical": "hotel", "phrase": "kingsize", "kind": "slot", "slot": "bed", "value": "waterbed"}
    assert client.post("/api/teach", json=bad, headers=AUTH).status_code == 422
    assert client.post("/api/teach", json={**bad, "value": None}, headers=AUTH).status_code == 422
    assert client.post("/api/decide", json={"review_id": "R-missing", "answer": "same"}, headers=AUTH).status_code == 404
    assert client.get("/api/audit").json()["receipts"][0]["action"] == "build"    # none of the above changed anything


def test_teach_once_then_undo(client):
    before = client.get("/api/review").json()["open"]
    body = {"vertical": "hotel", "phrase": "hollywood", "kind": "ignore"}
    first = client.post("/api/teach", json=body, headers={**AUTH, "Idempotency-Key": "abc-1"}).json()
    retry = client.post("/api/teach", json=body, headers={**AUTH, "Idempotency-Key": "abc-1"}).json()
    assert first["cleared"] >= 20 and retry["replayed"] is True and retry["decision"] == first["decision"]
    assert client.get("/api/review").json()["open"] == before - first["cleared"]
    audit = client.get("/api/audit").json()
    assert audit["chain"]["ok"] and audit["receipts"][0]["actor"] == "asha" and audit["receipts"][0]["action"] == "teach"
    assert [r["action"] for r in audit["receipts"]].count("teach") == 1           # the retry left no second receipt
    undone = client.post("/api/undo", headers=AUTH).json()
    assert undone["undone"] == [first["decision"]]
    assert client.get("/api/review").json()["open"] == before


def test_decide_through_the_api(client):
    items = client.get("/api/review", params={"limit": 100}).json()["items"]
    item = next(i for i in items if i["kind"] == "variant" and i["candidates"])
    assert client.post("/api/decide", json={"review_id": item["id"], "answer": "same"}, headers=AUTH).status_code == 422
    out = client.post("/api/decide", json={"review_id": item["id"], "answer": "same", "same_as": item["candidates"][0]["key"]},
                      headers=AUTH)
    assert out.status_code == 200 and out.json()["cleared"] >= 1
    assert client.post("/api/undo", headers=AUTH).json()["undone"] == out.json()["decisions"]


def test_metrics_are_served_with_their_data_label(client):
    m = client.get("/api/metrics").json()
    if not m.get("missing"):
        assert "Not TBO data" in m["data"] and set(m["samesame"]) == {"hotel", "sightseeing"}
