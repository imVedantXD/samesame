"""Baselines the benchmark compares against. They are what a team builds first.

fuzzy_geo   two listings are the same if their full text (product name + option name) is
            fuzzy-similar and they are within `max_km` of each other (or have no coordinates)
tfidf_geo   the same rule with character n-gram TF-IDF cosine instead of fuzzy ratio

Both link pairs above a threshold and take connected components. The threshold is tuned on
the training cities for the best F1, so each baseline gets its best shot.
"""
from collections import defaultdict

import numpy as np
from rapidfuzz import fuzz, process
from sklearn.feature_extraction.text import TfidfVectorizer

from . import ptier
from .text import clean, haversine_km


def _groups(listings):
    by = defaultdict(list)
    for i, l in enumerate(listings):
        by[(l["vertical"], l["city"])].append(i)
    return by


def scored_pairs(listings, sigs, kind="fuzzy", max_km=0.5, floor=55):
    """Similarity of every candidate pair of options. Returns {vertical: (i, j, sim)} with
    global listing indices; pairs below `floor` or too far apart are dropped."""
    out = defaultdict(lambda: ([], [], []))
    text = [clean(f"{l.get('title', '')} {l.get('option', '')}") for l in listings]
    for (vertical, city), rows in sorted(_groups(listings).items()):
        recs = ptier.build_records([listings[i] for i in rows], [sigs[i] for i in rows])
        for r in recs:
            r["rows"] = [rows[i] for i in r["rows"]]
        _, df, n = ptier.idf_table(recs)
        pairs, _ = ptier.candidates(recs, df, n)          # same blocking as SameSame, to be fair
        tf = None
        if kind == "tfidf":
            vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), sublinear_tf=True)
            tf = vec.fit_transform([text[i] for i in rows])
            pos = {g: k for k, g in enumerate(rows)}
        I, J, S = out[vertical]
        for a, b in pairs:
            ra, rb = recs[a], recs[b]
            if None not in (ra["lat"], ra["lon"], rb["lat"], rb["lon"]) and \
                    haversine_km(ra["lat"], ra["lon"], rb["lat"], rb["lon"]) > max_km:
                continue
            if kind == "tfidf":
                sim = (tf[[pos[i] for i in ra["rows"]]] @ tf[[pos[j] for j in rb["rows"]]].T).toarray() * 100.0
            else:
                sim = process.cdist([text[i] for i in ra["rows"]], [text[j] for j in rb["rows"]],
                                    scorer=fuzz.token_set_ratio, score_cutoff=floor)
            ii, jj = np.nonzero(sim >= floor)
            I += [ra["rows"][x] for x in ii]
            J += [rb["rows"][x] for x in jj]
            S += sim[ii, jj].tolist()
    return {v: (np.array(I, dtype=np.int64), np.array(J, dtype=np.int64), np.array(S, dtype=np.float32))
            for v, (I, J, S) in out.items()}


def link(n_items, rows, I, J, S, threshold):
    """Connected components over pairs at or above the threshold. `rows` are the global
    listing indices that belong to this vertical; returns lists of global indices."""
    pos = {g: k for k, g in enumerate(rows)}
    parent = list(range(len(rows)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    keep = S >= threshold
    for i, j in zip(I[keep], J[keep]):
        a, b = find(pos[int(i)]), find(pos[int(j)])
        if a != b:
            parent[b] = a
    groups = defaultdict(list)
    for k, g in enumerate(rows):
        groups[find(k)].append(g)
    return list(groups.values())


# ---- a stronger, two-stage baseline ---------------------------------------------------------
SCORERS = {"token_sort": fuzz.token_sort_ratio, "token_set": fuzz.token_set_ratio, "wratio": fuzz.WRatio}


def product_pairs(listings, sigs, max_km=0.5):
    """Stage 1 scores: fuzzy similarity of product names for candidate record pairs that
    pass the distance rule. Returns {(vertical, city): (recs, pairs, sims)}."""
    out = {}
    for key, rows in sorted(_groups(listings).items()):
        recs = ptier.build_records([listings[i] for i in rows], [sigs[i] for i in rows])
        for r in recs:
            r["rows"] = [rows[i] for i in r["rows"]]
        _, df, n = ptier.idf_table(recs)
        pairs, _ = ptier.candidates(recs, df, n)
        names = [clean(r["title"]) for r in recs]
        keep, sims = [], []
        for a, b in pairs:
            ra, rb = recs[a], recs[b]
            if None not in (ra["lat"], ra["lon"], rb["lat"], rb["lon"]) and \
                    haversine_km(ra["lat"], ra["lon"], rb["lat"], rb["lon"]) > max_km:
                continue
            keep.append((int(a), int(b)))
            sims.append(fuzz.token_set_ratio(names[a], names[b]))
        out[key] = (recs, keep, np.array(sims, dtype=np.float32))
    return out


def products_at(stage1, threshold):
    """Connected components of record pairs at or above the threshold, per destination."""
    from .evaluate import components
    out = {}
    for key, (recs, pairs, sims) in stage1.items():
        edges = [p for p, s in zip(pairs, sims) if s >= threshold]
        out[key] = [[recs[i] for i in comp] for comp in components(len(recs), edges)]
    return out


def option_text(l, recipe):
    """What the baseline compares. 'name': the option as named (room name, or tour title +
    option). 'name+fields': the same plus the structured meal field / inclusion list."""
    if l["vertical"] == "hotel":
        base = l.get("option", "") or l.get("title", "")
        extra = str((l.get("attrs") or {}).get("meal") or "")
    else:
        base = f"{l.get('title', '')} {l.get('option', '')}"
        extra = " ".join((l.get("attrs") or {}).get("inclusions") or [])
    return clean(base + (" " + extra if recipe == "name+fields" else ""))


def option_scores(listings, products, recipe="name"):
    """Stage 2 scores: for every product, the similarity of every cross-supplier option
    pair under each scorer. Options of one supplier with identical text are one item."""
    text = [option_text(l, recipe) for l in listings]
    out = []
    for key, prods in products.items():
        for recs in prods:
            items = defaultdict(list)                     # (supplier, text) -> rows
            for r in recs:
                for row in r["rows"]:
                    items[(listings[row]["supplier"], text[row])].append(row)
            keys = list(items)
            if len({k[0] for k in keys}) < 2:
                out.append((keys, items, None))
                continue
            texts = [k[1] for k in keys]
            sims = {name: process.cdist(texts, texts, scorer=fn, dtype=np.uint8) for name, fn in SCORERS.items()}
            out.append((keys, items, sims))
    return out


def map_options(scored, scorer, threshold):
    """Greedy best-first linking with the natural constraint that one supplier's two
    different options never join the same group. Returns groups of listing rows."""
    groups = []
    for keys, items, sims in scored:
        parent = list(range(len(keys)))
        sups = [{k[0]} for k in keys]

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a
        if sims is not None:
            m = sims[scorer]
            ii, jj = np.nonzero(np.triu(m >= threshold, k=1))
            for x in np.argsort(-m[ii, jj].astype(np.int16), kind="stable"):
                a, b = find(int(ii[x])), find(int(jj[x]))
                if a != b and not (sups[a] & sups[b]):
                    parent[b] = a
                    sups[a] |= sups[b]
        merged = defaultdict(list)
        for k in range(len(keys)):
            merged[find(k)] += items[keys[k]]
        groups += list(merged.values())
    return groups
