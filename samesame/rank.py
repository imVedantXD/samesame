"""Tier O: which offer?

Offers are compared only inside one variant, so every comparison is between equal goods.
Commercial terms are numbers and dates, so this tier is arithmetic and needs no history:

  1. read each offer's terms as they stand for THIS search (a free-cancellation window that
     has already closed is worth nothing);
  2. drop every offer that another offer beats or equals on all terms (dominance);
  3. order the rest by an effective price: the price plus stated, visible penalties.

`ranker/` holds the same logic in Go for the online path; tests keep the two in step.
"""
PROFILES = {
    # penalty, as a share of the price, for lacking each term
    "price_first": {"flex": 0.02, "pay_later": 0.00, "reliability": 1.0, "on_request": 0.05},
    "balanced": {"flex": 0.08, "pay_later": 0.02, "reliability": 1.0, "on_request": 0.10},
    "flexible": {"flex": 0.20, "pay_later": 0.05, "reliability": 1.0, "on_request": 0.10},
}
REL_EPS = 0.01          # reliability differences smaller than this are treated as equal


def terms(offer, days_to_service):
    """An offer's terms as they stand `days_to_service` days before the service."""
    cancel_h = offer.get("cancel_h")
    window = days_to_service * 24.0 - cancel_h if cancel_h is not None else 0.0
    flex = 1 if window > 0 else 0
    return {"price": float(offer["price_usd"]), "flex": flex, "window": window if flex else 0.0,
            "pay_later": 1 if (offer.get("pay_later") and flex) else 0,
            "rel": float(offer.get("reliability", 0.95)),
            "avail": 1 if offer.get("available", True) else 0}


def dominates(a, b):
    """True when a is at least as good as b on every term and better on one."""
    no_worse = (a["price"] <= b["price"] and a["flex"] >= b["flex"] and a["window"] >= b["window"]
                and a["pay_later"] >= b["pay_later"] and a["rel"] >= b["rel"] - REL_EPS
                and a["avail"] >= b["avail"])
    better = (a["price"] < b["price"] or a["flex"] > b["flex"] or a["window"] > b["window"]
              or a["pay_later"] > b["pay_later"] or a["rel"] > b["rel"] + REL_EPS
              or a["avail"] > b["avail"])
    return no_worse and better


def penalty(t, w):
    return (w["flex"] * (1 - t["flex"]) + w["pay_later"] * (1 - t["pay_later"])
            + w["reliability"] * (1 - t["rel"]) + w["on_request"] * (1 - t["avail"]))


def effective_price(t, w):
    return t["price"] * (1.0 + penalty(t, w))


def rank_offers(offers, days_to_service=14.0, profile="balanced"):
    """Rank the offers of ONE variant. Returns {"shown": [...], "dominated": [...]}; every
    entry carries its terms, effective price and a plain reason."""
    w = PROFILES[profile]
    rows = []
    for o in offers:
        t = terms(o, days_to_service)
        rows.append({"offer": o, "t": t, "eff": effective_price(t, w)})
    dominated, shown = [], []
    for r in rows:
        beaten_by = None
        for q in rows:
            if q is not r and dominates(q["t"], r["t"]):
                if beaten_by is None or q["eff"] < beaten_by["eff"]:
                    beaten_by = q
        (dominated if beaten_by else shown).append((r, beaten_by))
    key = lambda r: (round(r["eff"], 6), r["t"]["price"], str(r["offer"].get("id", "")))   # noqa: E731
    shown = sorted((r for r, _ in shown), key=key)
    out = {"shown": [], "dominated": []}
    cheapest = min((r["t"]["price"] for r in shown), default=0.0)
    lead_eff = shown[0]["eff"] if shown else 0.0

    def to_win(r):
        """The price at which this offer would take first place, terms unchanged."""
        return round(lead_eff / (1.0 + penalty(r["t"], w)), 2)
    base = min(shown, key=lambda r: r["t"]["price"])["t"] if shown else None
    for i, r in enumerate(shown):
        t = r["t"]
        if t["price"] <= cheapest + 1e-9:
            reason = "lowest price" + (", free cancellation" if t["flex"] else "")
        else:                                  # it survived dominance, so it buys something
            what = ("free cancellation" if t["flex"] > base["flex"] else
                    "more reliable supplier" if t["rel"] > base["rel"] + REL_EPS else
                    "pay later" if t["pay_later"] > base["pay_later"] else
                    "longer free cancellation" if t["window"] > base["window"] else
                    "instant confirmation" if t["avail"] > base["avail"] else "alternative")
            reason = f"{what} for ${t['price'] - cheapest:,.2f} more"
        out["shown"].append({**r["offer"], "rank": i + 1, "terms": t,
                             "effective_price": round(r["eff"], 2), "reason": reason,
                             "price_to_win": None if i == 0 else to_win(r)})
    for r, q in sorted(dominated, key=lambda rq: key(rq[0])):
        saving = r["t"]["price"] - q["t"]["price"]
        why = (f"${saving:,.2f} cheaper with equal or better terms" if saving > 1e-9
               else "same price with better terms")
        out["dominated"].append({**r["offer"], "terms": r["t"], "effective_price": round(r["eff"], 2),
                                 "dominated_by": q["offer"].get("supplier"), "price_to_win": to_win(r),
                                 "reason": f"dominated by {q['offer'].get('supplier')}: {why}"})
    return out
