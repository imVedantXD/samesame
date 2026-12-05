#!/usr/bin/env python3
"""Benchmark. Every number in results/metrics.json and docs/RESULTS.md comes from this file.

    python scripts/benchmark.py            full run (about 9 minutes on 2 CPUs, needs about 1.5 GB free)
    python scripts/benchmark.py --quick    skip scale, robustness and real-data sections

Protocol
  * Model and baselines are fitted or tuned on the ten training cities only.
  * Everything is reported on four held-out cities the model never saw.
  * The reviewer is simulated with the hidden truth, and says so wherever it is used.
"""
import argparse
import csv
import gc
import json
import shutil
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

try:
    import resource                       # peak memory of this process; not available on Windows
except ImportError:
    resource = None

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from samesame import baseline, enrich, ptier, rank          # noqa: E402
from samesame.adapters import load_feeds                    # noqa: E402
from samesame.engine import Engine                          # noqa: E402
from samesame.evaluate import pairwise                      # noqa: E402
from samesame.lexicon import Lexicon                        # noqa: E402
from samesame.signature import extract                      # noqa: E402
from samesame.text import clean                             # noqa: E402

VERTICALS = ("hotel", "sightseeing")
WORK = ROOT / ".cache" / "bench"            # scratch files on disk (on many machines /tmp is memory)


def say(text):
    print(text, flush=True)


# What the simulated reviewer knows: the meaning of wording that is absent from the shipped
# vocabulary. One entry is one answer a person would give on the review desk.
REVIEWER = [
    ("hotel", "kingsize", "slot", "bed", "king"), ("hotel", "extra large double bed", "slot", "bed", "king"),
    ("hotel", "queensize", "slot", "bed", "queen"), ("hotel", "full bed", "slot", "bed", "double"),
    ("hotel", "hollywood", "ignore", None, None),
    ("hotel", "gulf view", "slot", "view", "sea"), ("hotel", "beachfront", "slot", "view", "sea"),
    ("hotel", "water view", "slot", "view", "sea"), ("hotel", "skyline view", "slot", "view", "city"),
    ("hotel", "urban view", "slot", "view", "city"), ("hotel", "park view", "slot", "view", "garden"),
    ("hotel", "poolside", "slot", "view", "pool"),
    ("hotel", "european plan", "slot", "board", "RO"), ("hotel", "ep", "slot", "board", "RO"),
    ("hotel", "cp", "slot", "board", "BB"), ("hotel", "map", "slot", "board", "HB"),
    ("hotel", "dinner bed and breakfast", "slot", "board", "HB"),
    ("hotel", "american", "ignore", None, None), ("hotel", "buffet", "ignore", None, None),
    ("hotel", "flash sale", "ignore", None, None), ("hotel", "summer saver", "ignore", None, None),
    ("hotel", "stay 3 pay 2", "ignore", None, None), ("hotel", "early booker", "ignore", None, None),
    ("hotel", "web exclusive", "ignore", None, None),
    ("hotel", "E", "convention", "board", "RO"),          # supplier E never writes "room only"
    ("sightseeing", "seat in coach", "slot", "transfers", "shared"), ("sightseeing", "shuttle from hotel", "slot", "transfers", "shared"),
    ("sightseeing", "sic", "slot", "transfers", "shared"), ("sightseeing", "return coach from hotel", "slot", "transfers", "shared"),
    ("sightseeing", "return coach", "slot", "transfers", "shared"),
    ("sightseeing", "private chauffeur", "slot", "transfers", "private"), ("sightseeing", "pvt", "slot", "transfers", "private"),
    ("sightseeing", "chauffeur driven car", "slot", "transfers", "private"), ("sightseeing", "chauffeur driven", "slot", "transfers", "private"),
    ("sightseeing", "evening meal", "slot", "meal", "dinner"), ("sightseeing", "supper", "slot", "meal", "dinner"),
    ("sightseeing", "midday meal", "slot", "meal", "lunch"),
    ("sightseeing", "escorted", "slot", "guide", "live"), ("sightseeing", "escort", "slot", "guide", "live"),
    ("sightseeing", "english speaking host", "slot", "guide", "live"), ("sightseeing", "headset commentary", "slot", "guide", "audio"),
    ("sightseeing", "no queue", "slot", "access", "fast_track"), ("sightseeing", "jump the queue", "slot", "access", "fast_track"),
    ("sightseeing", "express entry", "slot", "access", "fast_track"), ("sightseeing", "premium lounge", "slot", "access", "vip"),
    ("sightseeing", "golden hour", "slot", "time", "prime"), ("sightseeing", "evening slot", "slot", "time", "prime"),
    ("sightseeing", "souvenir photo", "ignore", None, None), ("sightseeing", "welcome drink", "ignore", None, None),
    ("sightseeing", "locker", "ignore", None, None), ("sightseeing", "instant confirmation", "ignore", None, None),
    ("sightseeing", "24 7 support", "ignore", None, None), ("sightseeing", "service charges", "ignore", None, None),
    ("sightseeing", "mobile voucher", "ignore", None, None), ("sightseeing", "insurance", "ignore", None, None),
    ("sightseeing", "map", "ignore", None, None), ("sightseeing", "wi fi on board", "ignore", None, None),
    ("sightseeing", "quad bike ride", "distinct", None, "quad bike"), ("sightseeing", "quad biking", "distinct", None, "quad bike"),
    ("sightseeing", "quad bike", "distinct", None, None), ("sightseeing", "camel ride", "distinct", None, None),
    ("sightseeing", "gold seating", "distinct", None, "gold"), ("sightseeing", "silver seating", "distinct", None, "silver"),
    ("sightseeing", "platinum seating", "distinct", None, "platinum"), ("sightseeing", "gold", "distinct", None, None),
    ("sightseeing", "silver", "distinct", None, None), ("sightseeing", "platinum", "distinct", None, None),
    ("sightseeing", "upper deck", "distinct", None, None),
]


def load(path):
    path = Path(path)
    listings, problems = load_feeds(path / "feeds")
    return (listings, json.loads((path / "truth.json").read_text(encoding="utf-8")),
            json.loads((path / "suppliers.json").read_text(encoding="utf-8")), problems)


def load_models():
    return {v: ptier.load_model(ROOT / "models", v) for v in VERTICALS}


def tkey(l):
    return f"{l['supplier']}|{l['option_code']}"


def rnd(x, k=4):
    if isinstance(x, dict):
        return {a: rnd(b, k) for a, b in x.items()}
    if isinstance(x, (list, tuple)):
        return [rnd(b, k) for b in x]
    if isinstance(x, (float, np.floating)):
        return round(float(x), k)
    if isinstance(x, np.integer):
        return int(x)
    return x


# ---- SameSame ------------------------------------------------------------------------------
def variant_groups(E, vertical):
    return [[o["row"] for o in v["members"]] for p in E.products.values() if p["vertical"] == vertical
            for v in p["variants"]]


def false_merge_causes(groups, L, truth):
    """Split wrong pairs by the cause of the wrong group. Two causes sit in the feed, where no
    text method (and no reviewer reading the text) can reach them:
      omitted fact   - a supplier dropped the one word that told two of its listings apart;
      identical twin - one supplier sells two different things under identical stated facts,
                       so whatever is decided for one is decided for the other."""
    T, omitted = truth["options"], set(truth["omitted"])
    total = hidden = twin = 0
    for g in groups:
        if len({T[tkey(L[i])][1] for i in g}) < 2:
            continue
        by_sup = defaultdict(set)
        for i in g:
            by_sup[L[i]["supplier"]].add(T[tkey(L[i])][1])
        wrong = sum(1 for a in range(len(g)) for b in range(a + 1, len(g))
                    if L[g[a]]["supplier"] != L[g[b]]["supplier"] and T[tkey(L[g[a]])][1] != T[tkey(L[g[b]])][1])
        total += wrong
        if any(tkey(L[i]) in omitted for i in g):
            hidden += wrong
        elif any(len(kinds) > 1 for kinds in by_sup.values()):
            twin += wrong
    return {"false_merge_pairs": total, "caused_by_omitted_fact": hidden, "caused_by_identical_twin": twin,
            "other": total - hidden - twin}


def samesame_metrics(E, truth, vertical):
    T, L = truth["options"], E.L
    prods = [p for p in E.products.values() if p["vertical"] == vertical]
    rec_truth = {r["key"]: T[tkey(L[r["rows"][0]])][0] for p in prods for r in p["recs"]}
    mp = pairwise([[r["key"] for r in p["recs"]] for p in prods], rec_truth.get)
    groups = variant_groups(E, vertical)
    mv = pairwise(groups, lambda i: T[tkey(L[i])][1], supplier_of=lambda i: L[i]["supplier"])
    status = Counter()
    for p in prods:
        for v in p["variants"]:
            for o in v["members"]:
                how = v["how"][o["key"]]
                status[v["status"] if how in ("verified", "own") else how] += 1
    n = sum(status.values())
    rp = sum(r["kind"] == "product" and r["vertical"] == vertical for r in E.reviews.values())
    rv = sum(r["kind"] == "variant" and r["vertical"] == vertical for r in E.reviews.values())
    return {"product": mp, "variant": mv, "options": n, "records": len(rec_truth), "products": len(prods),
            "reviews_product": rp, "reviews_variant": rv, "review_rate": (rp + rv) / n,
            "status_share": {k: v / n for k, v in sorted(status.items())},
            "false_merges": false_merge_causes(groups, L, truth)}


# ---- baselines -----------------------------------------------------------------------------
def tune_baselines(L, sigs, truth):
    """Pick every baseline setting on the training cities for the best F1."""
    T = truth["options"]
    vt = lambda i: T[tkey(L[i])][1]                       # noqa: E731
    sup = lambda i: L[i]["supplier"]                      # noqa: E731
    params = {}
    s1 = baseline.product_pairs(L, sigs)
    naive = {k: baseline.scored_pairs(L, sigs, kind=k) for k in ("fuzzy", "tfidf")}
    for vert in VERTICALS:
        rows = [i for i, l in enumerate(L) if l["vertical"] == vert]
        params[vert] = {}
        for kind, sp in naive.items():
            I, J, S = sp[vert]
            params[vert][kind] = max((pairwise(baseline.link(len(L), rows, I, J, S, t), vt, sup)["f1"], t)
                                     for t in (70, 75, 80, 85, 90, 95, 100))[1]
        best = (-1, None)
        for t1 in (80, 85, 90, 95, 100):
            prods = {k: v for k, v in baseline.products_at(s1, t1).items() if k[0] == vert}
            tr = {id(r): T[tkey(L[r["rows"][0]])][0] for ps in prods.values() for recs in ps for r in recs}
            f1 = pairwise([[id(r) for r in recs] for ps in prods.values() for recs in ps], tr.get)["f1"]
            best = max(best, (f1, t1))
        t1 = best[1]
        prods = {k: v for k, v in baseline.products_at(s1, t1).items() if k[0] == vert}
        best = (-1, None)
        for recipe in ("name", "name+fields"):
            sc = baseline.option_scores(L, prods, recipe)
            for scorer in baseline.SCORERS:
                for t2 in (50, 60, 70, 80, 85, 90, 95, 100):
                    f1 = pairwise(baseline.map_options(sc, scorer, t2), vt, sup)["f1"]
                    best = max(best, (f1, (recipe, scorer, t2)))
        params[vert]["two_stage"] = {"t1": t1, "recipe": best[1][0], "scorer": best[1][1], "t2": best[1][2],
                                     "train_f1": round(best[0], 4)}
    return params


def run_baselines(L, sigs, truth, params):
    """Apply the tuned baselines to a split. Returns metrics and each baseline's groups."""
    T = truth["options"]
    vt = lambda i: T[tkey(L[i])][1]                       # noqa: E731
    sup = lambda i: L[i]["supplier"]                      # noqa: E731
    s1 = baseline.product_pairs(L, sigs)
    naive = {k: baseline.scored_pairs(L, sigs, kind=k) for k in ("fuzzy", "tfidf")}
    out, groups = {}, {}
    for vert in VERTICALS:
        rows = [i for i, l in enumerate(L) if l["vertical"] == vert]
        out[vert], groups[vert] = {}, {}
        for kind, sp in naive.items():
            g = baseline.link(len(L), rows, *sp[vert], params[vert][kind])
            out[vert][f"{kind}_geo"] = {"variant": pairwise(g, vt, sup), "threshold": params[vert][kind],
                                        "false_merges": false_merge_causes(g, L, truth)}
            groups[vert][f"{kind}_geo"] = g
        ts = params[vert]["two_stage"]
        prods = {k: v for k, v in baseline.products_at(s1, ts["t1"]).items() if k[0] == vert}
        tr = {id(r): T[tkey(L[r["rows"][0]])][0] for ps in prods.values() for recs in ps for r in recs}
        g = baseline.map_options(baseline.option_scores(L, prods, ts["recipe"]), ts["scorer"], ts["t2"])
        out[vert]["two_stage"] = {"product": pairwise([[id(r) for r in recs] for ps in prods.values() for recs in ps], tr.get),
                                  "variant": pairwise(g, vt, sup), "settings": ts,
                                  "false_merges": false_merge_causes(g, L, truth)}
        groups[vert]["two_stage"] = g
    return out, groups


# ---- the buyer's view: is the price shown the right price for the right thing? --------------
def price_eval(L, sigs, truth, vertical, groups):
    """For every listing whose true variant is sold by at least two suppliers: the platform
    shows the cheapest available offer of the group that listing was put in.
      wrong_item   that offer is a different variant (the buyer would be sold something else)
      best_price   it is the right variant at the true lowest price
      overpay      when it is the right variant, how far above the true lowest price"""
    T = truth["options"]
    price = lambda i: sigs[i]["o"]["price_usd"]            # noqa: E731
    ok = lambda i: L[i]["vertical"] == vertical and sigs[i]["o"]["available"]   # noqa: E731
    group_of = {}
    for n, g in enumerate(groups):
        for i in g:
            group_of[i] = n
    by_truth, by_group = defaultdict(list), defaultdict(list)
    for i in range(len(L)):
        if ok(i):
            by_truth[T[tkey(L[i])][1]].append(i)
            by_group[group_of.get(i, ("solo", i))].append(i)
    cheapest = {g: min(m, key=price) for g, m in by_group.items()}
    n = wrong = hit = 0
    over = 0.0
    for t, members in by_truth.items():
        if len({L[i]["supplier"] for i in members}) < 2:
            continue
        best = min(price(i) for i in members)
        for i in members:
            shown = cheapest[group_of.get(i, ("solo", i))]
            n += 1
            if T[tkey(L[shown])][1] != t:
                wrong += 1
            else:
                over += (price(shown) - best) / best
                hit += price(shown) <= best + 1e-9
    return {"searches": n, "wrong_item_rate": wrong / n, "best_price_rate": hit / n,
            "mean_overpay_when_right": over / max(n - wrong, 1)}


def offer_eval(E, truth, vertical, profile="balanced", days=(2, 7, 30)):
    """Inside SameSame variants sold by 2+ suppliers: cheapest-first versus the ranked lead."""
    fail = {s: v["fail"] for s, v in truth["suppliers"].items()}
    acc = Counter()
    for p in E.products.values():
        if p["vertical"] != vertical:
            continue
        for v in p["variants"]:
            offers = E.offers(v)
            if len({o["supplier"] for o in offers}) < 2:
                continue
            for d in days:
                r = rank.rank_offers(offers, d, profile)
                pool = [o for o in offers if o["available"]] or offers
                cheap = min(pool, key=lambda o: (o["price_usd"], o["id"]))
                lead = r["shown"][0]
                acc["n"] += 1
                acc["offers"] += len(offers)
                acc["dominated"] += len(r["dominated"])
                acc["fail_cheapest"] += fail[cheap["supplier"]]
                acc["fail_lead"] += fail[lead["supplier"]]
                acc["price_ratio"] += lead["price_usd"] / cheap["price_usd"]
                acc["flex_cheapest"] += rank.terms(cheap, d)["flex"]
                acc["flex_lead"] += lead["terms"]["flex"]
                acc["lead_differs"] += lead["id"] != cheap["id"]
    n = max(acc["n"], 1)
    return {"comparisons": acc["n"], "offers_per_variant": acc["offers"] / n,
            "dominated_share": acc["dominated"] / max(acc["offers"], 1),
            "expected_failure_cheapest_first": acc["fail_cheapest"] / n, "expected_failure_ranked": acc["fail_lead"] / n,
            "price_premium_of_ranked_lead": acc["price_ratio"] / n - 1.0,
            "free_cancellation_cheapest_first": acc["flex_cheapest"] / n, "free_cancellation_ranked": acc["flex_lead"] / n,
            "lead_differs_from_cheapest": acc["lead_differs"] / n}


def content_eval(E, truth, vertical):
    """Merged records: attribute fill rate and image de-duplication against true photo ids."""
    multi = [p for p in E.products.values() if p["vertical"] == vertical and len(p["golden"]["suppliers"]) >= 2]
    before = after = tp = pred = actual = 0
    for p in multi:
        hashes, ids = [], []
        for r in p["recs"]:
            l = E.L[r["rows"][0]]
            hashes += l.get("images") or []
            ids += truth["photos"][f"{l['supplier']}|{l['product_code']}"]
        grp = enrich.group_images(hashes)
        before += len(hashes)
        after += len(set(grp))
        m = pairwise([[k for k, g in enumerate(grp) if g == x] for x in set(grp)], lambda k: ids[k])
        tp, pred, actual = tp + m["correct_pairs"], pred + m["predicted_pairs"], actual + m["true_pairs"]
    return {"multi_supplier_products": len(multi),
            "fill_rate_best_single_supplier": float(np.mean([p["golden"]["best_single_fill_rate"] for p in multi])),
            "fill_rate_merged": float(np.mean([p["golden"]["fill_rate"] for p in multi])),
            "images_before": before, "images_after": after,
            "image_dedup_precision": tp / max(pred, 1), "image_dedup_recall": tp / max(actual, 1)}


def terms_eval(E, truth, vertical):
    n = right = flagged = 0
    for i, l in enumerate(E.L):
        if l["vertical"] != vertical:
            continue
        want, got = truth["cancel_h"][tkey(l)], E.sigs[i]["o"]
        n += 1
        flagged += not got["terms_understood"]
        right += (want is None and got["cancel_h"] is None) or (
            want is not None and got["cancel_h"] is not None and abs(want - got["cancel_h"]) < 0.6)
    return {"listings": n, "cancellation_read_correctly": right / n, "flagged_not_understood": flagged / n}


def blocking_eval(E, truth):
    out = {}
    for vert in VERTICALS:
        cand = everyone = true = found = recs_n = 0
        for (v, _), g in E.groups.items():
            if v != vert:
                continue
            gid = [truth["options"][tkey(E.L[r["rows"][0]])][0] for r in g["recs"]]
            sizes = Counter(gid)
            true += sum(s * (s - 1) // 2 for s in sizes.values())
            found += sum(gid[i] == gid[j] for i, j in g["pairs"])
            cand += len(g["pairs"])
            recs_n += len(gid)
            everyone += len(gid) * (len(gid) - 1) // 2
        out[vert] = {"records": recs_n, "candidate_pairs": cand, "all_pairs": everyone,
                     "pairs_avoided": 1 - cand / max(everyone, 1), "blocking_recall": found / max(true, 1),
                     "pairs_per_record": cand / max(recs_n, 1)}
    return out


# ---- the simulated reviewer ----------------------------------------------------------------
def phrase_impact(E):
    """How many open review items each thing the reviewer knows would touch."""
    impact = Counter()
    for r in E.reviews.values():
        if r["kind"] != "variant":
            continue
        keys = [r["option"]] + [c["option"] for c in r["candidates"]]
        texts = " || ".join(f" {E.text[E.opt_row[tuple(k)]].replace('|', ' | ')} " for k in keys)
        for ph in REVIEWER:
            if ph[0] != r["vertical"]:
                continue
            if ph[2] == "convention":
                impact[ph] += r["option"][0] == ph[1] and ph[3] in r["unknown"] and not r["runs"]
            elif f" {ph[1]} " in texts:
                impact[ph] += 1
    return +impact


def answer_all(E, truth):
    """One round of item-by-item answers from the hidden truth. Returns answers per vertical."""
    T = truth["options"]
    given = Counter()
    for r in list(E.reviews.values()):
        if r["kind"] == "product":
            a, b = r["a"], r["b"]
            g = E.groups[r["group"]]
            ta = T[tkey(E.L[g["recs"][g["index"][a]]["rows"][0]])][0]
            tb = T[tkey(E.L[g["recs"][g["index"][b]]["rows"][0]])][0]
            (E.p_must if ta == tb else E.p_cannot).add(frozenset((a, b)))
        else:
            me = T[f"{r['option'][0]}|{r['option'][1]}"][1]
            same = next((c["option"] for c in r["candidates"] if T[f"{c['option'][0]}|{c['option'][1]}"][1] == me), None)
            if same:
                E.v_must.add(frozenset((tuple(r["option"]), tuple(same))))
            else:
                for c in r["candidates"]:
                    E.v_cannot.add(frozenset((tuple(r["option"]), tuple(c["option"]))))
        given[r["vertical"]] += 1
    return given


def review_curve(L, truth, sup, models):
    """Recall and open questions as the simulated reviewer answers: rules first (the ones that
    unblock most listings first), then whatever is left, one item at a time."""
    def snap(E, vert, answers, stage):
        m = samesame_metrics(E, truth, vert)
        return {"answers": answers, "stage": stage, "precision": m["variant"]["precision"], "recall": m["variant"]["recall"],
                "f1": m["variant"]["f1"], "false_merge_rate": m["variant"]["false_merge_rate"],
                "open_reviews": m["reviews_product"] + m["reviews_variant"], "review_rate": m["review_rate"],
                "product_precision": m["product"]["precision"], "product_recall": m["product"]["recall"]}
    E = Engine(L, sup, models).build()
    impact = phrase_impact(E)
    order = {v: [ph for ph, _ in impact.most_common() if ph[0] == v] for v in VERTICALS}
    curve = {v: [snap(E, v, 0, "automatic")] for v in VERTICALS}
    for k in (3, 6, 12, 25, 99):
        rules = [ph for v in VERTICALS for ph in order[v][:k]]
        E = Engine(L, sup, models, aliases=rules).build()
        for v in VERTICALS:
            n = min(k, len(order[v]))
            if n > curve[v][-1]["answers"]:
                curve[v].append(snap(E, v, n, "rules taught"))
    rules = [ph for v in VERTICALS for ph in order[v]]
    answers = Counter({v: len(order[v]) for v in VERTICALS})
    for _ in range(5):                                    # then item by item until nothing new is asked
        given = answer_all(E, truth)
        if not given:
            break
        answers += given
        E = Engine(L, sup, models, aliases=rules, p_must=[tuple(c) for c in E.p_must], p_cannot=[tuple(c) for c in E.p_cannot],
                   v_must=[tuple(c) for c in E.v_must], v_cannot=[tuple(c) for c in E.v_cannot]).build()
        for v in VERTICALS:
            if given[v]:
                curve[v].append(snap(E, v, answers[v], "item by item"))
    return curve, {v: [list(p) for p in order[v]] for v in VERTICALS}, E


# ---- cost of each stage, measured ----------------------------------------------------------
def peak_rss_mb():
    """Peak memory of this process in MB, or None where the platform cannot say (Windows)."""
    if resource is None:
        return None
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss       # kilobytes on Linux, bytes on macOS
    return round(peak / (1024 * 1024 if sys.platform == "darwin" else 1024))


def timing(E):
    t = dict(E.timing)
    total = sum(t.values())
    slow = max(E.group_seconds, key=E.group_seconds.get)
    return {"seconds": rnd(t, 3), "total_seconds": round(total, 2), "listings": len(E.L),
            "listings_per_second": round(len(E.L) / total), "peak_rss_mb": peak_rss_mb(),
            # destinations are independent, so the largest one bounds a parallel run
            "destinations": len(E.group_seconds), "largest_destination": f"{slow[0]} / {slow[1]}",
            "largest_destination_seconds": round(E.group_seconds[slow], 2),
            "all_destinations_seconds": round(sum(E.group_seconds.values()), 2)}


def online_eval(E, searches=2000):
    """Latency of ranking a whole destination. Go figures come from the ranker's own bench
    mode (in process, no network); the Python figure times the reference implementation."""
    from samesame import listing
    out_dir = WORK
    out_dir.mkdir(parents=True, exist_ok=True)
    snap = E.snapshot()
    (out_dir / "catalog.json").write_text(json.dumps(snap), encoding="utf-8", newline="\n")
    by_place = defaultdict(list)
    for p in snap["products"]:
        by_place[f"{p['vertical']}|{p['city']}"].append(p)
    py = {}
    for place, prods in sorted(by_place.items()):
        lat = []
        for i in range(15):
            t = time.perf_counter()
            listing.search(prods, "", 1 + i % 60, ("price_first", "balanced", "flexible")[i % 3], "recommended", 50)
            lat.append((time.perf_counter() - t) * 1000)
        py[place] = round(float(np.median(lat)), 2)
    res = {"python_reference_p50_ms": py}
    if shutil.which("go"):
        binary = out_dir / ("samesame-ranker.exe" if sys.platform == "win32" else "samesame-ranker")
        subprocess.run(["go", "build", "-o", str(binary), "."], cwd=ROOT / "ranker", check=True, capture_output=True)
        r = subprocess.run([str(binary), "-snapshot", str(out_dir / "catalog.json"), "-bench", str(searches)],
                           capture_output=True, text=True, check=True)
        res.update(json.loads(r.stdout))
        res["go_version"] = subprocess.run(["go", "version"], capture_output=True, text=True).stdout.strip()
    return res


def one_scale(scale, messy=1.0):
    """Generate a larger (or messier) catalogue in /tmp and time one cold build."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import simulate
    simulate.set_messiness(messy)
    out = WORK / f"s{scale}_m{messy}"
    simulate.write_split(out, simulate.TEST, 7, int(150 * scale), min(int(70 * scale), 250))
    L, truth, sup, _ = load(out)
    shutil.rmtree(out, ignore_errors=True)
    t0 = time.perf_counter()
    E = Engine(L, sup, load_models()).build()
    wall = time.perf_counter() - t0
    res = timing(E)
    res.update(scale=scale, messy=messy, wall_seconds=round(wall, 2), blocking=blocking_eval(E, truth))
    res["metrics"] = {v: samesame_metrics(E, truth, v) for v in VERTICALS}
    return res, (L, truth, E)


# ---- a real public dataset for the product tier --------------------------------------------
def fodors_zagats(folder):
    """Restaurant listings from two guides (Fodor's, Zagat). Real names and addresses, labelled
    pairs, published train/valid/test split. Checks the product tier outside the simulator."""
    folder = Path(folder)
    if not (folder / "tableA.csv").exists():
        return None
    stop = set("the a an of and at in on".split())
    recs = {}
    for side in "AB":
        for row in csv.DictReader(open(folder / f"table{side}.csv", encoding="utf-8")):
            seq = [t for t in clean(row["name"]).split() if t not in stop]
            recs[(side, row["id"])] = {
                "key": (side, row["id"]), "vertical": "restaurant", "city": "all", "supplier": side, "title": row["name"],
                "p_seq": seq, "tokens": frozenset(seq), "name": frozenset(seq), "lat": None, "lon": None,
                "category": clean(row["type"]), "star": None, "combo": False,
                "addr": frozenset(clean(row["addr"] + " " + row["city"]).split()) - stop, "rows": [], "flags": []}
    keys = list(recs)
    pos = {k: i for i, k in enumerate(keys)}
    rl = [recs[k] for k in keys]
    idf, _, _ = ptier.idf_table(rl)

    def split(name):
        pairs, y = [], []
        for row in csv.DictReader(open(folder / f"{name}.csv", encoding="utf-8")):
            pairs.append((pos[("A", row["ltable_id"])], pos[("B", row["rtable_id"])]))
            y.append(int(row["label"]))
        return ptier.featurize(rl, pairs, idf), np.array(y)
    Xa, ya = split("train")
    Xb, yb = split("valid")
    Xt, yt = split("test")
    X, y = np.vstack([Xa, Xb]), np.concatenate([ya, yb])

    def at(mask):
        tp, n = int((mask & (yt == 1)).sum()), int(mask.sum())
        pr, rc = tp / max(n, 1), tp / max(int(yt.sum()), 1)
        return {"merged": n, "correct": tp, "precision": pr, "recall": rc, "f1": 2 * pr * rc / max(pr + rc, 1e-9)}
    out = {"source": "Fodors-Zagats restaurants, DeepMatcher 'Structured' release (pages.cs.wisc.edu/~anhai/data1/deepmatcher_data)",
           "records": len(recs), "train_pairs": int(len(y)), "train_matches": int(y.sum()), "test_pairs": int(len(yt)),
           "test_matches": int(yt.sum()), "fields_used": ["name", "address + city", "cuisine type"], "budgets": []}
    for budget in (0.01, 0.05):
        model = ptier.PairModel(merge_budget=budget, split_budget=budget).fit(X, y, np.arange(len(y)) % 5)
        s = model.score(Xt)
        merged, review = s >= model.t_high, (s > model.t_low) & (s < model.t_high)
        out["budgets"].append({
            "false_merge_budget": budget,
            # zero errors among n pairs gives a 95% upper bound of 1 - 0.05^(1/n); this is the n it needs
            "clean_matches_needed_to_certify": int(np.ceil(np.log(0.05) / np.log(1 - budget))),
            "certified": bool(model.t_high <= 1.0), "auto_merge": at(merged),
            "sent_to_review": int(review.sum()), "matches_sent_to_review": int((review & (yt == 1)).sum()),
            "matches_rejected": int(((s <= model.t_low) & (yt == 1)).sum())})
    out["plain_threshold_0.5"] = at(s >= 0.5)
    return out


# ---- main ----------------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--one-scale", type=float)
    ap.add_argument("--messy", type=float, default=1.0)
    a = ap.parse_args()
    if a.one_scale:
        res, _ = one_scale(a.one_scale, a.messy)
        res.pop("metrics")
        print(json.dumps(rnd(res)))
        return
    t_start = time.time()
    out = {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
           "data": "Synthetic supplier feeds from scripts/simulate.py (seed 7). Not TBO data.",
           "protocol": "Fitted and tuned on 10 training cities; reported on 4 held-out cities."}
    scale_rows = []
    if not a.quick:
        say("[1/8] scale: cold builds in separate processes")
        for sc in (0.5, 1.0, 2.0, 4.0):
            r = subprocess.run([sys.executable, __file__, "--one-scale", str(sc)], capture_output=True, text=True)
            if r.returncode != 0:
                raise SystemExit(f"scale run {sc} failed ({r.returncode}): {r.stderr[-800:]}")
            scale_rows.append(json.loads(r.stdout.strip().splitlines()[-1]))
    models = load_models()
    out["model"] = {v: {"t_high": m.t_high, "t_low": m.t_low, "t_block": m.t_block, "merge_budget": m.merge_budget,
                        "split_budget": m.split_budget, "labelled_pairs": m.n_calibration,
                        "labelled_matches": m.n_calibration_matches, "reliability_curve": m.oof_curve,
                        "version": m.version} for v, m in models.items()}

    say("[2/8] tuning baselines on the training cities")
    Ltr, truth_tr, _, _ = load(ROOT / "data" / "train")
    lex = Lexicon()
    params = tune_baselines(Ltr, [extract(l, lex) for l in Ltr], truth_tr)
    del Ltr, truth_tr

    say("[3/8] held-out cities: automatic run")
    L, truth, sup, problems = load(ROOT / "data" / "test")
    meta = json.loads((ROOT / "data" / "test" / "meta.json").read_text(encoding="utf-8"))
    t0 = time.perf_counter()
    E = Engine(L, sup, models).build()
    wall = time.perf_counter() - t0
    out["test_set"] = {"cities": meta["cities"], "listings": len(L), "quarantined_rows": len(problems),
                       "suppliers": len(sup), "feed_rates": meta["rates"],
                       "options_whose_distinguishing_fact_was_omitted": len(truth["omitted"])}
    out["samesame"] = {v: samesame_metrics(E, truth, v) for v in VERTICALS}
    out["performance"] = timing(E)
    out["performance"]["wall_seconds"] = round(wall, 2)
    out["performance"]["geo_repaired"] = sum(g["geo_fixed"] for g in E.groups.values())
    out["blocking"] = blocking_eval(E, truth)
    out["online"] = online_eval(E)

    say("[3/8] baselines on the held-out cities")
    out["baselines"], bgroups = run_baselines(L, E.sigs, truth, params)

    say("[4/8] buyer view, offers, content, terms")
    out["buyer_view"], out["offers"], out["content"], out["terms"] = {}, {}, {}, {}
    for v in VERTICALS:
        perfect = defaultdict(list)
        for i, l in enumerate(L):
            if l["vertical"] == v:
                perfect[truth["options"][tkey(l)][1]].append(i)
        out["buyer_view"][v] = {
            "no_matching": price_eval(L, E.sigs, truth, v, []),
            "fuzzy_geo": price_eval(L, E.sigs, truth, v, bgroups[v]["fuzzy_geo"]),
            "two_stage": price_eval(L, E.sigs, truth, v, bgroups[v]["two_stage"]),
            "samesame": price_eval(L, E.sigs, truth, v, variant_groups(E, v)),
            "perfect_matching": price_eval(L, E.sigs, truth, v, list(perfect.values()))}
        out["offers"][v] = {pr: offer_eval(E, truth, v, pr) for pr in rank.PROFILES}
        out["content"][v] = content_eval(E, truth, v)
        out["terms"][v] = terms_eval(E, truth, v)
    out["suppliers"] = {s: {"confirmed": d["confirmed"], "failed": d["failed"], "estimated_reliability": E.rel[s],
                            "true_reliability_hidden": 1 - truth["suppliers"][s]["fail"]} for s, d in sup.items()}

    say("[5/8] ablations")
    out["ablations"] = {}
    for name, kw in (("guess_single_candidate", dict(infer=True)), ("question_every_title_word", dict(title_words="strict")),
                     ("kill_switch_no_automerge", dict(automerge=False))):
        A = Engine(L, sup, models, **kw).build()
        out["ablations"][name] = {v: {k: samesame_metrics(A, truth, v)[k] for k in ("variant", "review_rate", "false_merges")}
                                  for v in VERTICALS}
        del A

    say("[6/8] simulated reviewer")
    curve, taught, R = review_curve(L, truth, sup, models)
    out["review"] = {"note": "Reviewer simulated with the hidden truth: rules first (most blocking first), then item by item.",
                     "curve": curve, "rules_taught": taught,
                     "buyer_view_after_review": {v: price_eval(L, R.sigs, truth, v, variant_groups(R, v)) for v in VERTICALS},
                     "after_review": {v: samesame_metrics(R, truth, v) for v in VERTICALS}}
    del R

    if not a.quick:
        say("[7/8] robustness: messier feeds, nothing re-tuned")
        out["scale"] = scale_rows
        del L, truth, E, bgroups
        gc.collect()
        out["robustness"] = []
        for m in (0.5, 1.0, 2.0):
            res, (Lm, tm, Em) = one_scale(1.0, m)
            bm, _ = run_baselines(Lm, Em.sigs, tm, params)
            out["robustness"].append({"messiness": m, **{v: {
                "samesame": {k: res["metrics"][v]["variant"][k] for k in ("precision", "recall", "f1", "false_merge_rate")},
                "review_rate": res["metrics"][v]["review_rate"],
                "two_stage_baseline": {k: bm[v]["two_stage"]["variant"][k] for k in ("precision", "recall", "f1", "false_merge_rate")}}
                for v in VERTICALS}})
            del Lm, tm, Em
        say("[8/8] real public data")
        out["real_data"] = fodors_zagats(ROOT / "data" / "external" / "fodors_zagats")
    out["baseline_settings"] = params
    out["benchmark_seconds"] = round(time.time() - t_start, 1)
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / "metrics.json").write_text(json.dumps(rnd(out), indent=1), encoding="utf-8", newline="\n")
    say(f"wrote results/metrics.json in {out['benchmark_seconds']} s")


if __name__ == "__main__":
    main()
