"""Ingest adapters: every supplier feed becomes the same canonical listing.

Canonical listing (one row per bookable option):

    supplier, vertical ('hotel' | 'sightseeing'), city
    product_code, option_code        the supplier's own ids
    title, option                    product name / option or room name, exactly as supplied
    description, attrs{inclusions[], meal}
    lat, lon, address, category, star, images[]
    price, currency, cancel_text | free_cancel_hours | refundable, pay_later, available

Two adapters cover every feed in this repository:

    tbo_hotel   the hotel search/details shape of TBO's public API documentation
    fieldmap    any flat or nested JSON feed, described by a JSON config (no code)
"""
import gzip
import json
from pathlib import Path

from ..text import FX_TO_USD
from . import fieldmap, tbo_hotel

CONFIG_DIR = Path(__file__).parent / "configs"


def read_feed(path):
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                yield json.loads(line)


def load_feeds(feed_dir):
    """Read every feed listed in <feed_dir>/manifest.json into canonical listings."""
    feed_dir = Path(feed_dir)
    manifest = json.loads((feed_dir / "manifest.json").read_text(encoding="utf-8"))
    listings, problems = [], []
    for entry in manifest:
        if entry["adapter"] == "tbo_hotel":
            parse = lambda rec, e=entry: tbo_hotel.parse(rec, e["supplier"])        # noqa: E731
        else:
            cfg = json.loads((CONFIG_DIR / f"{entry['config']}.json").read_text(encoding="utf-8"))
            parse = lambda rec, c=cfg, e=entry: fieldmap.parse(rec, c, e["supplier"], e["vertical"])  # noqa: E731
        for n, rec in enumerate(read_feed(feed_dir / entry["file"])):
            try:
                for row in parse(rec):
                    bad = validate(row)
                    if bad:
                        problems.append((entry["file"], n, bad))
                    else:
                        listings.append(row)
            except (KeyError, ValueError, TypeError, AttributeError) as exc:
                problems.append((entry["file"], n, repr(exc)))        # quarantined, not fatal
    return listings, problems


CITY_ALIASES = {"bombay": "Mumbai", "saigon": "Ho Chi Minh City", "nyc": "New York", "new york city": "New York"}


def normalise_city(name):
    """One spelling per destination ('DUBAI', ' dubai ' -> 'Dubai'). In production this is a
    lookup against the city master (TBO city codes); here it is case, spacing and aliases."""
    key = " ".join(str(name or "").replace(",", " ").split()).lower()
    return CITY_ALIASES.get(key) or " ".join(w.capitalize() for w in key.split())


def validate(row):
    """Reject rows that cannot be sold or matched; everything else is kept."""
    row["city"] = normalise_city(row.get("city"))
    for key in ("supplier", "vertical", "city", "product_code", "option_code", "title"):
        if not row.get(key):
            return f"missing {key}"
    if row["vertical"] not in ("hotel", "sightseeing"):
        return "unknown vertical"
    try:
        if float(row.get("price") or 0) <= 0:
            return "no price"
    except (TypeError, ValueError):
        return "bad price"
    if not row.get("currency"):
        return "missing currency"                    # a price without a currency is not a price
    if str(row["currency"]).upper() not in FX_TO_USD:
        return "unknown currency"                    # never converted at a guessed rate
    return None
