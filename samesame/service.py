"""Application service: one object that the API, the tests and the scripts all talk to.

It owns the store (durable), the engine (derived, in memory) and the published snapshot that
the online ranker reads. Every write goes: engine -> decision row -> receipt -> publish.
"""
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import Counter, defaultdict
from pathlib import Path

from . import listing, ptier, vtier
from .adapters import load_feeds
from .engine import Engine
from .lexicon import HOTEL, SIGHT
from .store import Store
from .text import clean

ROOT = Path(__file__).resolve().parents[1]
FEATURE_LABELS = {
    "soft_jaccard": "share of name words in common (typos forgiven)",
    "soft_unmatched_max": "weight of name words only one side has",
    "name_only_jaccard": "name overlap with variant words set aside",
    "distance_km": "distance apart, km (-1 = unknown)",
    "qualifier_conflict": "property-type words that differ (apartments, airport...)",
    "address_jaccard": "address overlap (-1 = unknown)",
    "star_diff": "star rating difference (-1 = unknown)",
    "same_supplier": "same supplier",
    "token_sort_ratio": "fuzzy similarity of the cleaned names",
}


# Facts a reviewer may assign to a phrase or to a supplier's silence. Levels, days and
# durations are read by pattern, so they are not taught.
TEACHABLE = {"sightseeing": {slot: set(vals) for slot, vals in SIGHT.items()},
             "hotel": {slot: set(vals) | ({"none"} if slot == "view" else set())
                       for slot, vals in HOTEL.items() if slot != "rate_plan"}}


def _swap(tmp, target, attempts=6):
    """Rename `tmp` over `target`. Windows refuses this for a moment while another program has
    the target open (the ranker reading it, a virus scanner), so a refusal is retried briefly."""
    for n in range(attempts):
        try:
            tmp.replace(target)
            return
        except PermissionError:
            if n == attempts - 1:
                raise
            time.sleep(0.05 * (n + 1))


def _key(text):
    sup, _, code = str(text).partition("|")
    return (sup, code)


class Catalogue:
    def __init__(self, db_path, feed_dir=None, model_dir=None, ranker_url=None, snapshot_path=None, automerge=True,
                 started_by="service start"):
        self.store = Store(str(db_path))
        self.lock = threading.RLock()
        self.automerge = automerge                   # kill switch: False = nothing merges without a person
        self.ranker_url = (ranker_url or "").rstrip("/") or None
        self._ranker_retry_at, self._ranker_stale = 0.0, False
        self.snapshot_path = Path(snapshot_path) if snapshot_path else None
        model_dir = Path(model_dir or ROOT / "models")
        self.models = {v: ptier.load_model(model_dir, v) for v in ("hotel", "sightseeing")}
        if not self.store.listings() and feed_dir:
            listings, problems = load_feeds(feed_dir)
            suppliers = json.loads((Path(feed_dir).parent / "suppliers.json").read_text(encoding="utf-8"))
            self.store.replace_listings(listings, suppliers)
            self.store.receipt("system", "ingest", str(Path(feed_dir).parent.name),
                               {"listings": len(listings), "quarantined": len(problems), "suppliers": len(suppliers)})
        self.rebuild(started_by)

    # ---- build and publish ---------------------------------------------------------------
    def rebuild(self, why):
        with self.lock:
            t = time.perf_counter()
            self.engine = Engine(self.store.listings(), self.store.suppliers(), self.models,
                                 automerge=self.automerge, **self.store.engine_inputs()).build()
            self.build_seconds = round(time.perf_counter() - t, 2)
            self.publish()
            self.store.receipt("system", "build", why, {"seconds": self.build_seconds, **self._counts()})

    def _counts(self):
        st = self.engine.stats()
        return {k: st.get(k, 0) for k in ("listings", "products", "variants", "reviews_product", "reviews_variant")}

    def publish(self):
        """Write the derived tables and hand the online ranker a fresh snapshot."""
        E = self.engine
        self.store.write_catalogue(E)
        self.snapshot = E.snapshot()
        products = self.snapshot["products"]
        self.by_place = defaultdict(list)
        self.by_id = {}
        for p in products:
            self.by_place[(p["vertical"], p["city"])].append(p)
            self.by_id[p["id"]] = p
        if self.snapshot_path:
            tmp = self.snapshot_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.snapshot), encoding="utf-8")
            _swap(tmp, self.snapshot_path)                   # atomic: the ranker never sees half a file
            self._ranker_stale = self._ranker("/reload", post=True) is None

    RANKER_RETRY_S = 10.0

    def _ranker(self, path, post=False, body=None, timeout=2):
        """Ask the Go ranker; None means it did not answer and the Python path answers instead.

        A ranker that cannot be reached is left alone for RANKER_RETRY_S, because a refused
        connection is not free everywhere (about two seconds on Windows) and would otherwise be
        paid on every request. A ranker that missed a snapshot is told to reload before it is
        asked anything else, so it can never answer from an old catalogue."""
        if not self.ranker_url or time.monotonic() < self._ranker_retry_at:
            return None
        if self._ranker_stale and path != "/reload":
            self._ranker_stale = self._ranker("/reload", post=True) is None
            if self._ranker_stale:
                return None
        try:
            req = urllib.request.Request(self.ranker_url + path, data=body, method="POST" if post or body else "GET",
                                         headers={"Content-Type": "application/json"} if body else {})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError:
            return None                                      # it is running and declined this one request
        except Exception:
            self._ranker_retry_at = time.monotonic() + self.RANKER_RETRY_S
            return None

    # ---- reading ---------------------------------------------------------------------------
    def meta(self):
        E = self.engine
        cities = defaultdict(set)
        for (v, c) in E.groups:
            cities[v].add(c)
        return {"data_note": "Simulated supplier feeds. Not TBO data. The cities shown were never used in training.",
                "cities": {v: sorted(c) for v, c in cities.items()}, "counts": self._counts(), "store": self.store.counts(),
                "suppliers": [{"id": k, "name": s.get("name", k), "confirmed": s["confirmed"], "failed": s["failed"],
                               "reliability": round(E.rel[k], 4)} for k, s in sorted(E.suppliers.items())],
                "model": {v: {"merge_at": round(m.t_high, 4), "review_from": round(m.t_low, 4), "merge_budget": m.merge_budget,
                              "labelled_pairs": m.n_calibration} for v, m in self.models.items()},
                "ranker": "go" if self._ranker("/healthz") else "python", "build_seconds": self.build_seconds,
                "automerge": self.automerge,
                "profiles": list(listing.WEIGHTS), "weights": listing.WEIGHTS}

    def search(self, vertical, city, q="", days=14.0, profile="balanced", sort="recommended", limit=60):
        t = time.perf_counter()
        qs = urllib.parse.urlencode({"vertical": vertical, "city": city, "q": q, "days": days, "profile": profile,
                                     "sort": sort, "limit": limit})
        res = self._ranker("/search?" + qs)
        engine = "go"
        if res is None:
            res, engine = listing.search(self.by_place[(vertical, city)], q, days, profile, sort, limit), "python"
        res.update(engine=engine, ms=round((time.perf_counter() - t) * 1000, 2),
                   listings=sum(len(v["offers"]) for p in self.by_place[(vertical, city)] for v in p["variants"]),
                   products=len(self.by_place[(vertical, city)]))
        return res

    def rank_live(self, offers, days=14.0, profile="balanced"):
        """The live path: rank offers that suppliers have just returned for one search."""
        body = json.dumps({"days": days, "profile": profile, "offers": offers}).encode()
        t = time.perf_counter()
        res = self._ranker("/rank", body=body, timeout=3)
        if res is None:
            res = {**listing.rank_live(self.snapshot, offers, days, profile), "engine": "python"}
        else:
            res = {**res, "engine": "go"}
        res.update(ms=round((time.perf_counter() - t) * 1000, 2), offers=len(offers))
        return res

    def raw(self, vertical, city, q="", limit=80):
        """The supplier feed as it arrives: one row per listing, cheapest first."""
        E, tokens = self.engine, listing.query_tokens(q)
        rows = []
        for i in E.groups.get((vertical, city), {"rows": []})["rows"]:
            l = E.L[i]
            words = clean(l["title"]).split()
            if all(any(w.startswith(t) for w in words) for t in tokens):
                rows.append({"supplier": l["supplier"], "title": l["title"], "option": l["option"], "price": l["price"],
                             "currency": l["currency"], "price_usd": E.sigs[i]["o"]["price_usd"],
                             "cancel": l.get("cancel_text") or ("free until %gh before" % l["free_cancel_hours"]
                                                               if l.get("free_cancel_hours") is not None else "non-refundable"),
                             "product": E.row_pid[i], "key": f"{l['supplier']}|{l['option_code']}"})
        rows.sort(key=lambda r: (r["price_usd"], r["key"]))
        return {"total": len(rows), "rows": rows[:limit]}

    def product(self, pid, days=14.0, profile="balanced"):
        E = self.engine
        p = E.products[pid]
        qs = urllib.parse.urlencode({"id": pid, "days": days, "profile": profile})
        ranked = self._ranker("/product?" + qs)
        engine = "go"
        if ranked is None:
            vs, lead = listing.rank_product(self.by_id[pid], days, profile)
            ranked, engine = {"variants": vs, "lead_variant": lead["id"] if lead else None}, "python"
        by_id = {v["id"]: v for v in ranked["variants"]}
        g = p["golden"]
        variants = []
        for v in p["variants"]:
            f, r = v["facts"], by_id.get(v["id"], {"shown": [], "dominated": []})
            members = []
            for o in sorted(v["members"], key=lambda o: o["key"]):
                l, s = E.L[o["row"]], o["sig"]
                members.append({"key": f"{o['key'][0]}|{o['key'][1]}", "supplier": l["supplier"], "title": l["title"],
                                "option": l["option"], "inclusions": (l.get("attrs") or {}).get("inclusions"),
                                "meal": (l.get("attrs") or {}).get("meal"), "description": l.get("description") or "",
                                "price": l["price"], "currency": l["currency"], "price_usd": s["o"]["price_usd"],
                                "cancel": l.get("cancel_text"), "how": v["how"][o["key"]],
                                "evidence": {k: list(e) for k, e in s["ev"].items() if e[1] != "default"},
                                "fixes": s["fixes"], "terms_understood": s["o"]["terms_understood"]})
            variants.append({"id": v["id"], "label": v["label"], "status": v["status"], "unknown": v["unknown"],
                             "slots": {k: (list(x) if isinstance(x, tuple) else x) for k, x in f["v"].items()},
                             "named": sorted(f["dist"]), "unexplained": sorted(f["resid"]), "runs": f["runs"],
                             "suppliers": sorted({m["supplier"] for m in members}),
                             "shown": r["shown"], "dominated": r["dominated"], "members": members})
        lead_id = ranked.get("lead_variant")         # the variant the card led with opens the page
        variants.sort(key=lambda v: (v["id"] != lead_id, v["status"] == "unverified",
                                     v["shown"][0]["price_usd"] if v["shown"] else 9e9))
        return {"engine": engine, "lead_variant": lead_id,
                "product": {"id": pid, "vertical": p["vertical"], "city": p["city"], "name": g["name"], "category": g["category"],
                            "star": g["star"], "address": g["address"], "description": g["description"], "lat": g["lat"],
                            "lon": g["lon"], "sources": g["sources"], "suppliers": g["suppliers"], "fill_rate": g["fill_rate"],
                            "best_single_fill_rate": g["best_single_fill_rate"], "images_before": g["images_before"],
                            "images_after": g["images_after"],
                            "records": [{"supplier": r["supplier"], "code": r["key"][1], "title": r["title"], "flags": r["flags"]}
                                        for r in sorted(p["recs"], key=lambda r: r["key"])],
                            "name_words": p["info"]["core"], "variant_words": p["info"]["auto_words"]},
                "variants": variants,
                "reviews": [self._review_view(r) for r in E.reviews.values() if r.get("product") == pid]}

    def why(self, a, b):
        """Why two listings are, or are not, the same: one answer per tier."""
        E = self.engine
        a, b = _key(a), _key(b)
        ia, ib = E.opt_row[a], E.opt_row[b]
        la, lb = E.L[ia], E.L[ib]
        pa, va = E.variant_of(a)
        pb, vb = E.variant_of(b)
        out = {"a": self._listing_view(ia), "b": self._listing_view(ib), "same_product": pa["id"] == pb["id"],
               "same_variant": va["id"] == vb["id"], "p": None, "v": None}
        if (la["vertical"], la["city"]) == (lb["vertical"], lb["city"]):
            g, model = E.groups[(la["vertical"], la["city"])], self.models[la["vertical"]]
            ra, rb = g["index"][(la["supplier"], la["product_code"])], g["index"][(lb["supplier"], lb["product_code"])]
            if ra == rb:
                out["p"] = {"same_record": True}
            else:
                X = ptier.featurize(g["recs"], [(ra, rb)], g["idf"])
                out["p"] = {"same_record": False, "score": round(float(model.score(X)[0]), 4),
                            "probability": round(float(model.proba(X)[0]), 4), "merge_at": round(model.t_high, 4),
                            "review_from": round(model.t_low, 4),
                            "features": [{"name": FEATURE_LABELS[n], "value": round(float(X[0][ptier.FEATURES.index(n)]), 3)}
                                         for n in FEATURE_LABELS]}
            verdict, rows = vtier.compare(va["facts"], vb["facts"], la["vertical"])
            out["v"] = {"verdict": verdict, "rows": [{"slot": s, "a": x, "b": y, "answer": r} for s, x, y, r in rows]}
        return json.loads(json.dumps(out, default=list))

    def _listing_view(self, i):
        E = self.engine
        l, s = E.L[i], E.sigs[i]
        return {"key": f"{l['supplier']}|{l['option_code']}", "supplier": l["supplier"], "title": l["title"], "option": l["option"],
                "inclusions": (l.get("attrs") or {}).get("inclusions"), "meal": (l.get("attrs") or {}).get("meal"),
                "description": l.get("description") or "", "price": l["price"], "currency": l["currency"],
                "price_usd": s["o"]["price_usd"], "cancel": l.get("cancel_text"), "cancel_h": s["o"]["cancel_h"],
                "evidence": {k: list(e) for k, e in s["ev"].items() if e[1] != "default"}, "fixes": s["fixes"]}

    # ---- the review desk -------------------------------------------------------------------
    def _best_price(self, option):
        pr, v = self.engine.variant_of(tuple(option))
        return min(o["sig"]["o"]["price_usd"] for o in v["members"])

    def _review_view(self, r):
        E = self.engine
        if r["kind"] == "product":
            g = E.groups[r["group"]]
            view = {"id": r["id"], "kind": "product", "vertical": r["vertical"], "city": r["city"], "p": r["p"], "why": r["why"],
                    "sides": [], "stake_usd": 0.0}
            for k in (r["a"], r["b"]):
                rec = g["recs"][g["index"][k]]
                view["sides"].append({"supplier": rec["supplier"], "title": rec["title"], "options": len(rec["rows"]),
                                      "key": f"{E.L[rec['rows'][0]]['supplier']}|{E.L[rec['rows'][0]]['option_code']}"})
            return view
        mine = self._best_price(r["option"])
        cands = []
        for c in r["candidates"]:
            other = self._best_price(c["option"])
            cands.append({"key": f"{c['option'][0]}|{c['option'][1]}", "label": c["label"], "suppliers": c["suppliers"],
                          "runs": c["runs"], "best_price": round(other, 2), "gap_usd": round(abs(other - mine), 2)})
        return {"id": r["id"], "kind": "variant", "vertical": r["vertical"], "city": r["city"], "product": r["product"],
                "listing": self._listing_view(E.opt_row[tuple(r["option"])]), "unknown": r["unknown"], "runs": r["runs"],
                "candidates": cands, "suggest": cands[0]["key"] if len(cands) == 1 else None,
                "stake_usd": max((c["gap_usd"] for c in cands), default=0.0)}

    def review(self, limit=40, vertical=None):
        """Three ways to clear the queue, most leverage first: explain a phrase, state a
        supplier habit, answer one item. Items are ordered by the price gap they hide."""
        E = self.engine
        phrases, examples, habits, items = Counter(), {}, Counter(), []
        for r in E.reviews.values():
            if vertical and r["vertical"] != vertical:
                continue
            if r["kind"] == "variant":
                own = set(r["runs"])
                differing = set()
                for c in r["candidates"]:
                    differing |= own ^ set(c["runs"])
                for run in differing:
                    phrases[(r["vertical"], run)] += 1
                    examples.setdefault((r["vertical"], run), r)
                if not differing:
                    for slot in r["unknown"]:
                        habits[(r["vertical"], r["option"][0], slot)] += 1
            items.append(r)
        views = sorted((self._review_view(r) for r in items), key=lambda v: (-v["stake_usd"], v["id"]))

        def example(r, run):
            l = E.L[E.opt_row[tuple(r["option"])]]
            text = f"{l['title']} · {l['option']}".strip(" ·")
            if run not in " ".join(r["runs"]):
                c = next(c for c in r["candidates"] if run in c["runs"])
                l = E.L[E.opt_row[tuple(c["option"])]]
                text = f"{l['title']} · {l['option']}".strip(" ·")
            return f"{l['supplier']}: {text}"
        return {"open": len(items), "by_kind": dict(Counter(r["kind"] for r in items)),
                "stake_usd": round(sum(v["stake_usd"] for v in views), 2),
                "phrases": [{"vertical": v, "phrase": run, "blocks": n, "example": example(examples[(v, run)], run),
                             "suggestion": E.lex.suggest(run, v)} for (v, run), n in phrases.most_common(30)],
                "habits": [{"vertical": v, "supplier": s, "slot": slot, "blocks": n} for (v, s, slot), n in habits.most_common(12)],
                "items": views[:limit]}

    # ---- writing: every change is a decision row plus a receipt ---------------------------
    def _once(self, key, action):
        """Run a write at most once per request key: a retried or double-clicked request
        gets the first answer back and changes nothing."""
        with self.lock:
            if key:
                seen = self.store.recall(key)
                if seen is not None:
                    return {**seen, "replayed": True}
            out = action()
            if key:
                self.store.remember(key, out)
            return out

    def teach(self, vertical, phrase, kind, slot=None, value=None, scope=None, actor="reviewer", key=None):
        if kind in ("slot", "convention") and value not in TEACHABLE[vertical].get(slot, ()):
            raise ValueError(f"{slot}={value} is not a fact a {vertical} listing can state")
        if kind == "convention" and phrase not in self.engine.suppliers:
            raise ValueError(f"unknown supplier {phrase!r}")
        if not clean(phrase):
            raise ValueError("the phrase is empty")

        def action():
            if kind == "convention":
                summary = self.engine.teach_convention(vertical, phrase, slot, value)
                stored = phrase
            else:
                summary = self.engine.teach(vertical, phrase, kind, slot, value, scope)
                stored = summary["phrase"]
            did = self.store.add_decision(actor, "alias", {"vertical": vertical, "phrase": stored, "kind": kind, "slot": slot,
                                                           "value": value, "scope": scope}, uuid.uuid4().hex)
            self.store.receipt(actor, "teach", summary["phrase"], {**summary, "decision": did, "kind": kind, "slot": slot,
                                                                   "value": value, "vertical": vertical})
            self.publish()
            return {**summary, "decision": did, "cleared": summary["reviews_before"] - summary["reviews_after"]}
        return self._once(key, action)

    def decide(self, review_id, answer, same_as=None, actor="reviewer", key=None):
        def action():
            E = self.engine
            r = E.reviews[review_id]
            before, ids, act = len(E.reviews), [], uuid.uuid4().hex
            if r["kind"] == "product":
                same = answer == "same"
                E.decide_product(r["a"], r["b"], same)
                ids.append(self.store.add_decision(actor, "p_must" if same else "p_cannot", {"a": r["a"], "b": r["b"]}, act))
                subject = " = ".join(r["titles"]) if same else " ≠ ".join(r["titles"])
            elif answer == "same":
                other = _key(same_as)
                if other not in {tuple(c["option"]) for c in r["candidates"]}:
                    raise ValueError("that option is not one of the candidates for this question")
                E.decide_variant(r["option"], same_as=other)
                ids.append(self.store.add_decision(actor, "v_must", {"a": r["option"], "b": other}, act))
                subject = f"{r['option'][0]}|{r['option'][1]} = {same_as}"
            else:
                others = [tuple(c["option"]) for c in r["candidates"]]
                E.decide_variant(r["option"], not_same=others)
                ids += [self.store.add_decision(actor, "v_cannot", {"a": r["option"], "b": o}, act) for o in others]
                subject = f"{r['option'][0]}|{r['option'][1]} stays separate"
            self.store.receipt(actor, "decide", subject, {"review": review_id, "answer": answer, "decisions": ids,
                                                          "reviews_before": before, "reviews_after": len(E.reviews)})
            self.publish()
            return {"cleared": before - len(E.reviews), "reviews_after": len(E.reviews), "decisions": ids}
        return self._once(key, action)

    def undo(self, actor="reviewer", key=None):
        """Reverse the most recent action (every decision row it wrote). Nothing is deleted:
        the rows are switched off and the catalogue is rebuilt from what remains."""
        def action():
            last = self.store.last_action()
            if not last:
                return {"undone": None, "reviews_after": len(self.engine.reviews)}
            ids = [i for i, _, _ in last]
            self.store.deactivate(ids)
            self.store.receipt(actor, "undo", "decision " + ", ".join(map(str, ids)),
                               {"decisions": ids, "kind": last[0][1], "payload": last[0][2]})
            self.rebuild("undo decision " + ", ".join(map(str, ids)))
            return {"undone": ids, "kind": last[0][1], "payload": last[0][2], "reviews_after": len(self.engine.reviews)}
        return self._once(key, action)

    def audit(self, limit=100):
        return {"chain": self.store.verify_chain(), "receipts": self.store.receipts(limit)}
