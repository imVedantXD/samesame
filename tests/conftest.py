import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from samesame import ptier                        # noqa: E402
from samesame.adapters import load_feeds          # noqa: E402
from samesame.engine import Engine                # noqa: E402
from samesame.lexicon import Lexicon              # noqa: E402


@pytest.fixture()
def lex():
    return Lexicon()


@pytest.fixture(scope="session")
def models():
    return {v: ptier.load_model(ROOT / "models", v) for v in ("hotel", "sightseeing")}


@pytest.fixture(scope="session")
def demo():
    listings, problems = load_feeds(ROOT / "data" / "demo" / "feeds")
    return {"listings": listings, "problems": problems,
            "truth": json.loads((ROOT / "data" / "demo" / "truth.json").read_text(encoding="utf-8")),
            "suppliers": json.loads((ROOT / "data" / "demo" / "suppliers.json").read_text(encoding="utf-8"))}


@pytest.fixture(scope="session")
def engine(demo, models):
    """The demo catalogue, built once. Tests that change it build their own."""
    return Engine(demo["listings"], demo["suppliers"], models).build()


def listing(vertical, title, option="", inclusions=None, supplier="A", code="x", **kw):
    row = {"supplier": supplier, "vertical": vertical, "city": "Dubai", "product_code": f"{supplier}-{title}",
           "option_code": f"{supplier}-{code}", "title": title, "option": option, "price": 10, "currency": "USD",
           "attrs": {} if inclusions is None else {"inclusions": inclusions}}
    row.update(kw)
    return row
