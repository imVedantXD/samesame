"""Listing page and product page, computed from a catalogue snapshot plus live offers.

This file is the reference implementation of the online path. `ranker/main.go` implements the
same rules for production latency; `tests/test_parity.py` keeps the two in step.

A product card leads with its best offer inside one variant, never across variants, and
carries the five numbers that placed it, so every position on the page can be explained.
"""
import re

from .rank import rank_offers

# Share of the card score given to each component, per buyer profile. No click data is
# needed, so a new destination ranks sensibly on day one (cold start).
WEIGHTS = {
    "balanced": {"coverage": 0.35, "price": 0.25, "flex": 0.15, "reliability": 0.15, "content": 0.10},
    "price_first": {"coverage": 0.30, "price": 0.40, "flex": 0.05, "reliability": 0.15, "content": 0.10},
    "flexible": {"coverage": 0.25, "price": 0.15, "flex": 0.35, "reliability": 0.15, "content": 0.10},
}
_WORD = re.compile(r"[^a-z0-9]+")


def query_tokens(q):
    return [t for t in _WORD.sub(" ", (q or "").lower()).split() if t]


def matches(product, tokens):
    """Every query word must start some word of the product name or category."""
    return all(any(w.startswith(t) for w in product["words"]) for t in tokens)


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2.0


def rank_product(product, days, profile):
    """Rank every variant of one product and pick the variant that leads its card."""
    variants = []
    for v in product["variants"]:
        r = rank_offers(v["offers"], days, profile)
        variants.append({"id": v["id"], "label": v["label"], "status": v["status"],
                         "shown": r["shown"], "dominated": r["dominated"]})
    with_lead = [v for v in variants if v["shown"]]
    eligible = [v for v in with_lead if v["status"] != "unverified"] or with_lead
    lead = min(eligible, key=lambda v: (round(v["shown"][0]["effective_price"], 6), v["id"])) if eligible else None
    return variants, lead


def card(product, days, profile):
    variants, lv = rank_product(product, days, profile)
    if lv is None:
        return None
    w = WEIGHTS[profile]
    top = lv["shown"][0]
    prices = [o["price_usd"] for o in lv["shown"]] + [o["price_usd"] for o in lv["dominated"]]
    med = _median(prices)
    edge = min(max((med - top["price_usd"]) / med, 0.0), 0.2) / 0.2 if len(prices) >= 2 and med > 0 else 0.0
    why = {"coverage": min(product["suppliers"], 4) / 4.0, "price": edge, "flex": float(top["terms"]["flex"]),
           "reliability": min(max((top["terms"]["rel"] - 0.85) / 0.15, 0.0), 1.0), "content": product["fill"]}
    score = sum(w[k] * why[k] for k in w)
    return {"id": product["id"], "name": product["name"], "vertical": product["vertical"], "city": product["city"],
            "category": product["category"], "star": product["star"], "suppliers": product["suppliers"],
            "variants": len(variants), "offers": sum(len(v["shown"]) + len(v["dominated"]) for v in variants),
            "unverified": sum(v["status"] == "unverified" for v in variants),
            "lead": {"variant_id": lv["id"], "label": lv["label"], "status": lv["status"], "supplier": top["supplier"],
                     "offer_id": top["id"], "price_usd": top["price_usd"], "effective_price": top["effective_price"],
                     "flex": top["terms"]["flex"], "pay_later": top["terms"]["pay_later"], "reason": top["reason"],
                     "offers": len(prices), "dominated": len(lv["dominated"]),
                     "highest_price": max(prices)},
            "score": round(score, 6), "why": {k: round(v, 4) for k, v in why.items()}}


def search(products, q="", days=14.0, profile="balanced", sort="recommended", limit=50):
    """The listing page for one destination: one card per product."""
    tokens = query_tokens(q)
    cards = [c for c in (card(p, days, profile) for p in products if matches(p, tokens)) if c]
    if sort == "price":
        cards.sort(key=lambda c: (c["lead"]["price_usd"], c["id"]))
    else:
        cards.sort(key=lambda c: (-c["score"], c["name"], c["id"]))
    return {"total": len(cards), "cards": cards[:limit]}


def rank_live(snapshot, offers, days=14.0, profile="balanced"):
    """The live path: offers that suppliers have just returned are looked up in the catalogue
    (supplier + option id -> variant), grouped and ranked. An offer the catalogue has never
    seen is returned under `unmatched`: it is sold on its own and queued for ingest."""
    index = snapshot.get("_by_option")
    if index is None:
        index = snapshot["_by_option"] = {(o["supplier"], o["id"]): (i, j)
                                          for i, p in enumerate(snapshot["products"])
                                          for j, v in enumerate(p["variants"]) for o in v["offers"]}
    live, unmatched = {}, []
    for o in offers:
        at = index.get((o.get("supplier"), o.get("id")))
        if at is None or float(o.get("price_usd") or 0) <= 0:
            unmatched.append(f"{o.get('supplier')}|{o.get('id')}")
            continue
        src = snapshot["products"][at[0]]
        p = live.setdefault(at[0], {**src, "variants": [{"id": v["id"], "label": v["label"], "status": v["status"],
                                                         "offers": []} for v in src["variants"]]})
        rel = snapshot.get("reliability", {}).get(o["supplier"], o.get("reliability") or 0.95)
        p["variants"][at[1]]["offers"].append({"id": o["id"], "supplier": o["supplier"], "price_usd": float(o["price_usd"]),
                                               "cancel_h": o.get("cancel_h"), "pay_later": bool(o.get("pay_later")),
                                               "available": bool(o.get("available", True)), "reliability": rel})
    out = []
    for i in sorted(live):
        variants, lead = rank_product(live[i], days, profile)
        out.append({"id": live[i]["id"], "name": live[i]["name"], "lead_variant": lead["id"] if lead else None,
                    "variants": [v for v in variants if v["shown"] or v["dominated"]]})
    return {"products": out, "unmatched": unmatched}
