"""The offline pipeline end to end, and the review loop that teaches it.

    listings -> signatures -> [per destination] candidates -> pair scores -> product clusters
             -> variants per product -> merged record per product -> review queue

Work is partitioned by (vertical, city): one destination never needs another, so the job
scales out by destination and a reviewer's decision recomputes only what it touches.
"""
import hashlib
import time
from collections import Counter, defaultdict

from . import enrich, ptier, rank, vtier
from .lexicon import Lexicon
from .signature import extract, inclusion_items, variant_words
from .text import clean

PRIOR_STRENGTH = 20          # pseudo-bookings behind the fleet-average reliability prior


def _rid(*parts):
    return "R" + hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:11]


def _pair(a, b):
    return frozenset((tuple(a), tuple(b)))


class Engine:
    def __init__(self, listings, suppliers, models, aliases=(), p_must=(), p_cannot=(), v_must=(),
                 v_cannot=(), known_ids=None, infer=False, title_words="catalogue", automerge=True):
        self.L, self.suppliers, self.models = listings, suppliers, models
        self.lex = Lexicon(aliases)
        self.p_must = {_pair(a, b) for a, b in p_must}
        self.p_cannot = {_pair(a, b) for a, b in p_cannot}
        self.v_must = {_pair(a, b) for a, b in v_must}
        self.v_cannot = {_pair(a, b) for a, b in v_cannot}
        self.pid_of = dict(known_ids or {})          # record key -> product id, stable across runs
        self.infer, self.title_words, self.automerge = infer, title_words, automerge
        self.sigs = [None] * len(listings)
        self.text = [""] * len(listings)
        self.groups, self.products, self.reviews = {}, {}, {}
        self.row_pid, self.opt_row = {}, {}
        self.variant_words = set()
        self.timing = defaultdict(float)
        self.group_seconds = {}                      # (vertical, city) -> seconds of the first build
        self.rel = self._reliability()

    # ---- build ---------------------------------------------------------------------------
    def _reliability(self):
        """Posterior mean of each supplier's confirmation rate. The prior is the fleet
        average, so a supplier with almost no history starts in the middle (cold start)."""
        ok = sum(s["confirmed"] for s in self.suppliers.values())
        n = ok + sum(s["failed"] for s in self.suppliers.values())
        fleet = ok / n if n else 0.95
        return {k: (s["confirmed"] + PRIOR_STRENGTH * fleet) / (s["confirmed"] + s["failed"] + PRIOR_STRENGTH)
                for k, s in self.suppliers.items()}

    def _extract(self, i):
        l = self.L[i]
        self.sigs[i] = extract(l, self.lex)
        parts = [clean(l.get("title", "")), clean(l.get("option", ""))] + (inclusion_items(l) or [])
        parts.append(clean(str((l.get("attrs") or {}).get("meal") or "")))
        self.text[i] = " | ".join(self.lex.spell(x, l["vertical"]) for x in parts if x)

    def _find_variant_words(self):
        self.variant_words = variant_words(self.L, self.sigs, self.lex)

    def build(self):
        t = time.perf_counter()
        for i in range(len(self.L)):
            self._extract(i)
            self.opt_row[(self.L[i]["supplier"], self.L[i]["option_code"])] = i
        self._find_variant_words()
        self.timing["extract_s"] += time.perf_counter() - t
        by_group = defaultdict(list)
        for i, l in enumerate(self.L):
            by_group[(l["vertical"], l["city"])].append(i)
        for key in sorted(by_group):
            t = time.perf_counter()
            self._resolve_group(key, by_group[key])
            self.group_seconds[key] = time.perf_counter() - t
        return self

    def _resolve_group(self, key, rows):
        vertical, city = key
        t = time.perf_counter()
        recs = ptier.build_records([self.L[i] for i in rows], [self.sigs[i] for i in rows],
                                   self.variant_words if vertical == "sightseeing" else frozenset())
        for r in recs:
            r["rows"] = [rows[i] for i in r["rows"]]
        fixed = ptier.repair_geo(recs)
        idf, df, n = ptier.idf_table(recs)
        pairs, binfo = ptier.candidates(recs, df, n)
        self.timing["block_s"] += time.perf_counter() - t
        t = time.perf_counter()
        X = ptier.featurize(recs, pairs, idf)
        model = self.models[vertical]
        p = model.score(X)
        self.timing["score_s"] += time.perf_counter() - t
        t = time.perf_counter()
        index = {r["key"]: k for k, r in enumerate(recs)}
        must = [tuple(index[k] for k in c) for c in self.p_must if all(k in index for k in c)]
        cannot = [tuple(index[k] for k in c) for c in self.p_cannot if all(k in index for k in c)]
        t_high = model.t_high if self.automerge else 1.01        # kill switch: nothing merges by itself
        labels, review = ptier.cluster(len(recs), pairs, p, t_high, model.t_low, must, cannot, model.t_block)
        for pid in [pid for pid, pr in self.products.items() if pr["group"] == key]:
            self._drop_product(pid)
        for rid in [rid for rid, r in self.reviews.items() if r.get("group") == key]:
            del self.reviews[rid]
        self.groups[key] = {"rows": rows, "recs": recs, "pairs": pairs, "p": p, "X": X, "idf": idf,
                            "labels": labels, "index": index, "blocking": binfo, "geo_fixed": fixed}
        clusters = defaultdict(list)
        for k, lab in enumerate(labels):
            clusters[int(lab)].append(k)
        taken = set()
        for members in sorted(clusters.values(), key=lambda m: (-len(m), min(recs[k]["key"] for k in m))):
            keys = sorted(recs[k]["key"] for k in members)
            old = Counter(self.pid_of[k] for k in keys if k in self.pid_of)
            pid = next((c for c, _ in old.most_common() if c not in taken), None)
            if pid is None:
                pid = "P" + hashlib.sha1(repr((key, keys[0])).encode()).hexdigest()[:10]
                while pid in taken:
                    pid += "x"
            taken.add(pid)
            for k in keys:
                self.pid_of[k] = pid
            self._make_product(pid, key, [recs[k] for k in members])
        self.timing["cluster_s"] += time.perf_counter() - t
        for i, j, pij, why in review:
            a, b = sorted((recs[i]["key"], recs[j]["key"]))
            rid = _rid("product", a, b)
            self.reviews[rid] = {"id": rid, "kind": "product", "group": key, "vertical": vertical, "city": city,
                                 "a": a, "b": b, "p": round(pij, 4), "why": why,
                                 "titles": [recs[index[a]]["title"], recs[index[b]]["title"]]}

    def _drop_product(self, pid):
        for rid in [rid for rid, r in self.reviews.items() if r.get("product") == pid]:
            del self.reviews[rid]
        self.products.pop(pid, None)

    def _make_product(self, pid, key, recs):
        vertical, city = key
        t = time.perf_counter()
        options = []
        for r in recs:
            for row in r["rows"]:
                l = self.L[row]
                options.append({"key": (l["supplier"], l["option_code"]), "rec": r["key"], "row": row,
                                "sig": self.sigs[row]})
                self.row_pid[row] = pid
        keys = {o["key"] for o in options}
        variants, reviews, info = vtier.resolve_variants(
            options, vertical, city, self.lex, pid,
            must=[tuple(c) for c in self.v_must if c <= keys],
            cannot=[tuple(c) for c in self.v_cannot if c <= keys], infer=self.infer,
            variant_words=self.variant_words if self.title_words == "catalogue" else None)
        self.timing["variant_s"] += time.perf_counter() - t
        t = time.perf_counter()
        golden = enrich.golden_record([self.L[r["rows"][0]] for r in recs], vertical)
        self.timing["enrich_s"] += time.perf_counter() - t
        self._drop_product(pid)
        self.products[pid] = {"id": pid, "vertical": vertical, "city": city, "group": key, "recs": recs,
                              "variants": variants, "golden": golden, "info": info,
                              "words": set(clean(golden["name"]).split())}
        for rv in reviews:
            rid = _rid("variant", pid, rv["option"])
            self.reviews[rid] = {**rv, "id": rid, "group": key, "city": city}

    # ---- the review loop -----------------------------------------------------------------
    def _rows_with(self, vertical, phrase):
        needle = f" {phrase} "
        return [i for i, l in enumerate(self.L) if l["vertical"] == vertical
                and needle in f" {self.text[i].replace('|', ' | ')} "]

    def teach(self, vertical, phrase, kind, slot=None, value=None, scope=None):
        """Explain a phrase once; every listing that uses it is re-read. Returns a summary."""
        before, t = len(self.reviews), time.perf_counter()
        phrase = clean(phrase)
        self.lex.teach(vertical, phrase, kind, slot, value, scope)
        rows = self._rows_with(vertical, phrase)
        if kind == "slot":
            for i in rows:
                self._extract(i)
            self._find_variant_words()
            for key in sorted({(vertical, self.L[i]["city"]) for i in rows}):
                self._resolve_group(key, self.groups[key]["rows"])
        else:
            if kind == "distinct":
                self._find_variant_words()
            pids = {self.row_pid[i] for i in rows} if scope is None else {scope}
            for pid in sorted(p for p in pids if p in self.products):
                pr = self.products[pid]
                self._make_product(pid, pr["group"], pr["recs"])
        return {"phrase": phrase, "listings_reread": len(rows), "reviews_before": before,
                "reviews_after": len(self.reviews), "seconds": round(time.perf_counter() - t, 3)}

    def teach_convention(self, vertical, supplier, slot, value):
        """'When this supplier says nothing about <slot>, it means <value>.'"""
        before, t = len(self.reviews), time.perf_counter()
        self.lex.teach(vertical, supplier, "convention", slot, value)
        rows = [i for i, l in enumerate(self.L) if l["vertical"] == vertical and l["supplier"] == supplier
                and slot in self.sigs[i]["unknown"]]
        for i in rows:
            self._extract(i)
        for key in sorted({(vertical, self.L[i]["city"]) for i in rows}):
            self._resolve_group(key, self.groups[key]["rows"])
        return {"phrase": f"supplier {supplier}: silent on {slot} = {value}", "listings_reread": len(rows),
                "reviews_before": before, "reviews_after": len(self.reviews), "seconds": round(time.perf_counter() - t, 3)}

    def decide_product(self, a, b, same):
        (self.p_must if same else self.p_cannot).add(_pair(a, b))
        key = next(k for k, g in self.groups.items() if tuple(a) in g["index"])
        self._resolve_group(key, self.groups[key]["rows"])

    def decide_variant(self, option, same_as=None, not_same=()):
        option = tuple(option)
        if same_as:
            self.v_must.add(_pair(option, same_as))
        for other in not_same:
            self.v_cannot.add(_pair(option, other))
        pr = self.products[self.row_pid[self.opt_row[option]]]
        self._make_product(pr["id"], pr["group"], pr["recs"])

    # ---- reading the catalogue -----------------------------------------------------------
    def offers(self, variant):
        out = []
        for o in variant["members"]:
            l, of = self.L[o["row"]], o["sig"]["o"]
            out.append({"id": l["option_code"], "supplier": l["supplier"], "price_usd": of["price_usd"],
                        "cancel_h": of["cancel_h"], "pay_later": of["pay_later"], "available": of["available"],
                        "reliability": round(self.rel.get(l["supplier"], 0.95), 4), "row": o["row"]})
        return out

    def snapshot(self):
        """What the online ranker needs: products, their variants, and the offers in each."""
        products = []
        for p in self.products.values():
            g = p["golden"]
            products.append({
                "id": p["id"], "vertical": p["vertical"], "city": p["city"], "name": g["name"],
                "category": g["category"] or "", "star": g["star"], "fill": round(g["fill_rate"], 4),
                "suppliers": len(g["suppliers"]),
                "words": sorted(set(clean(g["name"]).split()) | set(clean(g["category"] or "").split())),
                "variants": [{"id": v["id"], "label": v["label"], "status": v["status"],
                              "offers": [{k: o[k] for k in ("id", "supplier", "price_usd", "cancel_h", "pay_later",
                                                            "available", "reliability")} for o in self.offers(v)]}
                             for v in p["variants"]]})
        products.sort(key=lambda p: p["id"])
        return {"version": int(time.time() * 1000), "products": products,
                "reliability": {k: round(v, 4) for k, v in self.rel.items()}}

    def variant_of(self, option):
        row = self.opt_row[tuple(option)]
        pr = self.products[self.row_pid[row]]
        for v in pr["variants"]:
            if any(o["row"] == row for o in v["members"]):
                return pr, v
        raise KeyError(option)

    def stats(self):
        st = Counter()
        for pr in self.products.values():
            st["products"] += 1
            st["records"] += len(pr["recs"])
            for v in pr["variants"]:
                st["variants"] += 1
                st["variants_" + v["status"]] += 1
                for o in v["members"]:
                    how = v["how"][o["key"]]
                    st["options_" + (v["status"] if how in ("verified", "own") else how)] += 1
        st["listings"] = len(self.L)
        st["reviews_product"] = sum(r["kind"] == "product" for r in self.reviews.values())
        st["reviews_variant"] = sum(r["kind"] == "variant" for r in self.reviews.values())
        return dict(st)
