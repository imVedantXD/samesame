"""HTTP API and web demo.

    uvicorn samesame.api:app --host 0.0.0.0 --port 8000

Configuration is environment only (no secrets in code):
    SAMESAME_DB            SQLite file                      default data/catalog.db
    SAMESAME_FEEDS         feeds to ingest on first start   default data/demo/feeds
    SAMESAME_SNAPSHOT      snapshot file for the ranker     default data/catalog.json
    SAMESAME_RANKER_URL    Go ranker; falls back to Python  default http://127.0.0.1:8090
    SAMESAME_REVIEW_TOKEN  if set, every write needs 'Authorization: Bearer <token>'
    SAMESAME_AUTOMERGE     0 = kill switch: nothing is merged without a person

Reads are open. Writes (teach, decide, undo) change the catalogue, so they are validated,
attributed to a reviewer, recorded as a receipt, and can require a token. A write sent with
an 'Idempotency-Key' header acts once; a retry with the same key gets the first answer back.
"""
import json
import mimetypes
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .service import ROOT, Catalogue

Vertical = Literal["hotel", "sightseeing"]
Profile = Literal["balanced", "price_first", "flexible"]
state = {}


@asynccontextmanager
async def lifespan(app):
    data = ROOT / "data"
    state["cat"] = Catalogue(
        os.environ.get("SAMESAME_DB", data / "catalog.db"),
        feed_dir=os.environ.get("SAMESAME_FEEDS", data / "demo" / "feeds"),
        ranker_url=os.environ.get("SAMESAME_RANKER_URL", "http://127.0.0.1:8090"),
        snapshot_path=os.environ.get("SAMESAME_SNAPSHOT", data / "catalog.json"),
        automerge=os.environ.get("SAMESAME_AUTOMERGE", "1").strip().lower() not in ("0", "false", "off", "no"))
    yield
    state.clear()


app = FastAPI(title="SameSame", version="1.0", lifespan=lifespan, docs_url="/api/docs", redoc_url=None)


def cat() -> Catalogue:
    return state["cat"]


def reviewer(authorization: Optional[str] = Header(None), x_reviewer: str = Header("reviewer", max_length=40)):
    token = os.environ.get("SAMESAME_REVIEW_TOKEN")
    if token and authorization != f"Bearer {token}":
        raise HTTPException(401, "this action changes the catalogue and needs a reviewer token")
    return x_reviewer.strip() or "reviewer"


def _known(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except (KeyError, StopIteration):
        raise HTTPException(404, "not found in the current catalogue")
    except ValueError as exc:
        raise HTTPException(422, str(exc))


RequestKey = Header(None, alias="Idempotency-Key", max_length=64)


class Teach(BaseModel):
    vertical: Vertical
    phrase: str = Field(min_length=1, max_length=80)
    kind: Literal["slot", "ignore", "distinct", "convention"]
    slot: Optional[str] = Field(None, max_length=20)
    value: Optional[str] = Field(None, max_length=40)
    scope: Optional[str] = Field(None, max_length=20)


class Decide(BaseModel):
    review_id: str = Field(min_length=3, max_length=20)
    answer: Literal["same", "different"]
    same_as: Optional[str] = Field(None, max_length=80)


class LiveOffer(BaseModel):
    supplier: str = Field(max_length=20)
    id: str = Field(max_length=60)
    price_usd: float = Field(gt=0, lt=1e7)
    cancel_h: Optional[float] = Field(None, ge=0, le=8760)
    pay_later: bool = False
    available: bool = True


class Live(BaseModel):
    days: float = Field(14, ge=0, le=730)
    profile: Profile = "balanced"
    offers: List[LiveOffer] = Field(max_length=5000)


@app.get("/healthz")
def healthz():
    return {"ok": True, **cat().meta()["counts"]}


@app.get("/api/meta")
def meta():
    return cat().meta()


@app.get("/api/search")
def search(vertical: Vertical, city: str = Query(max_length=60), q: str = Query("", max_length=80),
           days: float = Query(14, ge=0, le=730), profile: Profile = "balanced",
           sort: Literal["recommended", "price"] = "recommended", limit: int = Query(60, ge=1, le=200)):
    return cat().search(vertical, city, q, days, profile, sort, limit)


@app.get("/api/raw")
def raw(vertical: Vertical, city: str = Query(max_length=60), q: str = Query("", max_length=80),
        limit: int = Query(80, ge=1, le=300)):
    return cat().raw(vertical, city, q, limit)


@app.get("/api/product/{pid}")
def product(pid: str, days: float = Query(14, ge=0, le=730), profile: Profile = "balanced"):
    return _known(cat().product, pid, days, profile)


@app.get("/api/why")
def why(a: str = Query(max_length=80), b: str = Query(max_length=80)):
    return _known(cat().why, a, b)


@app.post("/api/rank")
def rank_live(body: Live):
    return cat().rank_live([o.model_dump() for o in body.offers], body.days, body.profile)


@app.get("/api/review")
def review(limit: int = Query(40, ge=1, le=200), vertical: Optional[Vertical] = None):
    return cat().review(limit, vertical)


@app.post("/api/teach")
def teach(body: Teach, actor: str = Depends(reviewer), key: Optional[str] = RequestKey):
    if body.kind in ("slot", "convention") and not (body.slot and body.value):
        raise HTTPException(422, "this kind of rule needs a slot and a value")
    return _known(cat().teach, body.vertical, body.phrase, body.kind, body.slot, body.value, body.scope, actor, key)


@app.post("/api/decide")
def decide(body: Decide, actor: str = Depends(reviewer), key: Optional[str] = RequestKey):
    if body.answer == "same" and body.same_as is None:
        item = cat().engine.reviews.get(body.review_id)
        if item and item["kind"] == "variant":
            raise HTTPException(422, "say which option it is the same as")
    return _known(cat().decide, body.review_id, body.answer, body.same_as, actor, key)


@app.post("/api/undo")
def undo(actor: str = Depends(reviewer), key: Optional[str] = RequestKey):
    return cat().undo(actor, key)


@app.get("/api/audit")
def audit(limit: int = Query(100, ge=1, le=500)):
    return cat().audit(limit)


@app.get("/api/metrics")
def metrics():
    path = ROOT / "results" / "metrics.json"
    if not path.exists():
        return JSONResponse({"missing": True, "hint": "run: python scripts/benchmark.py"}, status_code=200)
    return json.loads(path.read_text(encoding="utf-8"))


UI = ROOT / "ui"
# Windows keeps its own table of file types, and on some machines it lists .js as plain text.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
app.mount("/static", StaticFiles(directory=UI), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(UI / "index.html")
