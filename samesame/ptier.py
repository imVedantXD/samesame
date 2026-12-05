"""Tier P: is it the same product?

Product identity is noisy evidence (names, places, categories), so this tier is statistical:

    records -> candidate pairs (blocking) -> pair features -> calibrated probability
            -> thresholds chosen from an error budget -> constrained clustering

Only P slots are compared here. Variant words ("with transfers", "sea view") were removed by
the signature step, so they can neither create nor block a product match.
"""
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from rapidfuzz import fuzz
from scipy.special import expit
from scipy.stats import beta

from .lexicon import HOTEL_NAME_STOP, HOTEL_QUALIFIERS
from .text import clean, haversine_km

FEATURES = ["name_jaccard", "name_containment", "idf_jaccard", "idf_unmatched_max",
            "idf_unmatched_min", "token_sort_ratio", "raw_title_ratio", "distance_km",
            "geo_missing", "category_match", "combo_mismatch", "star_diff", "address_jaccard",
            "same_supplier", "min_tokens", "first_token_equal", "qualifier_conflict",
            "name_only_jaccard", "name_only_unmatched_max", "soft_jaccard", "soft_unmatched_max"]
CELL_KM, RARE_DF, MAX_BLOCK = 1.0, 40, 400


def build_records(listings, sigs, variant_words=frozenset()):
    """One product record per (supplier, product_code); options of one product share it.
    `name` holds the title words that are not variant-position words (see
    signature.variant_words), so 'X Tower Sky' and 'X Tower' can agree on the name."""
    recs = {}
    for i, (l, s) in enumerate(zip(listings, sigs)):
        key = (l["supplier"], l["product_code"])
        r = recs.get(key)
        if r is None:
            addr = frozenset(clean(l.get("address") or "").split()) - HOTEL_NAME_STOP
            r = recs[key] = {
                "key": key, "vertical": l["vertical"], "city": l["city"],
                "supplier": l["supplier"], "title": l.get("title", ""), "p_seq": s["p_seq"],
                "tokens": frozenset(s["p_seq"]), "lat": l.get("lat"), "lon": l.get("lon"),
                "name": frozenset(t for t in s["p_seq"] if t not in variant_words),
                "category": l.get("category"), "star": l.get("star"), "addr": addr,
                "combo": bool(s.get("combo")), "rows": [], "flags": []}
        r["rows"].append(i)
    return list(recs.values())


def repair_geo(recs):
    """Swapped or implausible coordinates are a common feed error. Fix what can be fixed,
    blank what cannot, and say so on the record."""
    by_city = defaultdict(list)
    for r in recs:
        if r["lat"] is not None and r["lon"] is not None:
            by_city[r["city"]].append(r)
    fixed = 0
    for rs in by_city.values():
        clat = float(np.median([r["lat"] for r in rs]))
        clon = float(np.median([r["lon"] for r in rs]))
        for r in rs:
            if haversine_km(r["lat"], r["lon"], clat, clon) <= 150:
                continue
            if abs(r["lon"]) <= 90 and haversine_km(r["lon"], r["lat"], clat, clon) <= 150:
                r["lat"], r["lon"] = r["lon"], r["lat"]
                r["flags"].append("geo_swapped_fixed")
            else:
                r["lat"] = r["lon"] = None
                r["flags"].append("geo_implausible_dropped")
            fixed += 1
    return fixed


def idf_table(recs):
    n, df = Counter(), Counter()
    for r in recs:
        grp = (r["vertical"], r["city"])
        n[grp] += 1
        for t in r["tokens"]:
            df[(grp, t)] += 1
    return {k: math.log(1.0 + n[k[0]] / c) for k, c in df.items()}, df, n


def candidates(recs, df, n):
    """Blocking. Two records are compared only if they share a rare name token, or share any
    informative token and sit within about a kilometre. Returns sorted index pairs."""
    blocks = defaultdict(list)
    for i, r in enumerate(recs):
        grp = (r["vertical"], r["city"])
        geo = r["lat"] is not None and r["lon"] is not None
        if geo:
            x = r["lon"] * 111.32 * math.cos(math.radians(r["lat"])) / CELL_KM
            y = r["lat"] * 110.57 / CELL_KM
        for t in r["tokens"]:
            d = df[(grp, t)]
            if d <= RARE_DF:
                blocks[(grp, t)].append(i)
            if len(t) >= 6:
                blocks[(grp, "~" + t[:5])].append(i)        # survives a typo in the tail
            if geo and d <= 0.25 * n[grp] + 5:
                for g, (ox, oy) in enumerate(((0, 0), (.5, 0), (0, .5), (.5, .5))):
                    blocks[(grp, g, math.floor(x + ox), math.floor(y + oy), t)].append(i)
    pairs, oversize = set(), 0
    for idx in blocks.values():
        idx = sorted(set(idx))                 # two tokens of one record can share a prefix
        if len(idx) < 2:
            continue
        if len(idx) > MAX_BLOCK:
            oversize += 1
            continue
        for a in range(len(idx)):
            ia = idx[a]
            for b in range(a + 1, len(idx)):
                pairs.add((ia, idx[b]))
    out = np.array(sorted(pairs), dtype=np.int64).reshape(-1, 2)
    return out, {"blocks": len(blocks), "oversize_blocks_skipped": oversize}


def _soft(A, B):
    """Treat near-identical words as the same word ('merrcure' ~ 'mercure'), so that a typo
    in the one word that identifies a place does not hide the match."""
    only_a, only_b = A - B, B - A
    if not only_a or not only_b:
        return A, B
    swap = {}
    for t in only_a:
        if len(t) >= 4:
            for u in only_b:
                if u not in swap and len(u) >= 4 and abs(len(t) - len(u)) <= 2 and fuzz.ratio(t, u) >= 80:
                    swap[u] = t
                    break
    return (A, frozenset(swap.get(u, u) for u in B)) if swap else (A, B)


def featurize(recs, pairs, idf):
    X = np.zeros((len(pairs), len(FEATURES)), dtype=np.float32)
    for k, (i, j) in enumerate(pairs):
        a, b = recs[i], recs[j]
        grp = (a["vertical"], a["city"])
        A, B = a["tokens"], b["tokens"]
        SA, SB = _soft(A, B)
        NA, NB = _soft(a["name"], b["name"])
        inter, union = A & B, A | B
        w = lambda ts: sum(idf.get((grp, t), 1.0) for t in ts)      # noqa: E731
        wu = w(union) or 1.0
        ma, mb = w(A - B) / wu, w(B - A) / wu
        geo = None not in (a["lat"], a["lon"], b["lat"], b["lon"])
        X[k] = (
            len(inter) / (len(union) or 1),
            len(inter) / (min(len(A), len(B)) or 1),
            w(inter) / wu, max(ma, mb), min(ma, mb),
            fuzz.token_sort_ratio(" ".join(a["p_seq"]), " ".join(b["p_seq"])) / 100.0,
            fuzz.ratio(a["title"].lower(), b["title"].lower()) / 100.0,
            min(haversine_km(a["lat"], a["lon"], b["lat"], b["lon"]), 3.0) if geo else -1.0,
            0.0 if geo else 1.0,
            -1.0 if not (a["category"] and b["category"]) else float(a["category"] == b["category"]),
            float(a["combo"] != b["combo"]),
            -1.0 if None in (a["star"], b["star"]) else abs(a["star"] - b["star"]),
            -1.0 if not (a["addr"] and b["addr"]) else len(a["addr"] & b["addr"]) / len(a["addr"] | b["addr"]),
            float(a["supplier"] == b["supplier"]),
            float(min(len(A), len(B))),
            float(bool(a["p_seq"]) and bool(b["p_seq"]) and a["p_seq"][0] == b["p_seq"][0]),
            float(min(len((A ^ B) & HOTEL_QUALIFIERS), 2)) if a["vertical"] == "hotel" else 0.0,
            len(NA & NB) / (len(NA | NB) or 1),
            max(w(NA - NB), w(NB - NA)) / (w(NA | NB) or 1.0),
            len(SA & SB) / (len(SA | SB) or 1),
            max(w(SA - SB), w(SB - SA)) / (w(SA | SB) or 1.0),
        )
    return X


def _upper_bound(errors, n, conf=0.95):
    """Clopper-Pearson upper confidence bound for an error rate."""
    return beta.ppf(conf, errors + 1, np.maximum(n - errors, 1e-9))


def risk_thresholds(p, y, merge_budget=0.01, split_budget=0.01, conf=0.95, block_budget=0.002):
    """Choose the decision thresholds from labelled calibration pairs.

    t_high: lowest probability at which the upper bound on the false-merge rate of
            everything at or above it stays inside `merge_budget`.
    t_low:  highest probability at which the upper bound on the share of true matches at or
            below it stays inside `split_budget`.
    Pairs between the two go to a person.
    t_block: like t_low with a much smaller budget. A pair at or below it is strong
            evidence that two records are different, and may veto a chain of merges.
    """
    order = np.argsort(-p)
    ps, ys = p[order], y[order]
    n = np.arange(1, len(ps) + 1)
    ok = _upper_bound(np.cumsum(1 - ys), n, conf) <= merge_budget
    last = np.r_[ps[1:] != ps[:-1], True]                 # only cut between distinct scores
    idx = np.where(ok & last)[0]
    t_high = float(ps[idx[-1]]) if len(idx) else 1.01
    ps2, ys2 = ps[::-1], ys[::-1]
    ok2 = _upper_bound(np.cumsum(ys2), n, conf) <= split_budget
    last2 = np.r_[ps2[1:] != ps2[:-1], True]
    idx2 = np.where(ok2 & last2)[0]
    t_low = float(ps2[idx2[-1]]) if len(idx2) else -0.01
    ok3 = _upper_bound(np.cumsum(ys2), n, conf) <= block_budget
    idx3 = np.where(ok3 & last2)[0]
    t_block = float(ps2[idx3[-1]]) if len(idx3) else -0.01
    t_low = min(t_low, t_high - 1e-6)
    return t_high, t_low, min(t_block, t_low)


class PairModel:
    """Gradient-boosted pair classifier with error-budgeted thresholds. This class fits the
    model (it needs scikit-learn); the service reads the fitted model with PortablePairModel.

    `score` is the model's fine-grained output and is what decisions use.
    `proba` is the same score passed through isotonic calibration, for people to read.

    Thresholds are set on cross-fitted scores: every labelled pair is scored by a model that
    never saw its city, so the bound describes behaviour on unseen destinations.
    """

    version = "pair-gbdt-1.1"

    def __init__(self, merge_budget=0.01, split_budget=0.01):
        self.merge_budget, self.split_budget = merge_budget, split_budget
        self.clf = self.iso = None
        self.t_high, self.t_low, self.t_block = 1.01, -0.01, -0.01

    @staticmethod
    def _new(seed):
        from sklearn.ensemble import HistGradientBoostingClassifier     # needed to train, not to serve
        return HistGradientBoostingClassifier(max_iter=200, learning_rate=0.08, max_depth=5,
                                              l2_regularization=1.0, random_state=seed)

    def fit(self, X, y, groups, seed=0, folds=5):
        from sklearn.isotonic import IsotonicRegression
        y, groups = np.asarray(y), np.asarray(groups)
        ug = np.unique(groups)
        np.random.default_rng(seed).shuffle(ug)
        fold = np.array([{g: i % folds for i, g in enumerate(ug)}[g] for g in groups])
        oof = np.zeros(len(y))
        for k in range(folds):
            held = fold == k
            if held.any() and (~held).any():
                oof[held] = self._new(seed).fit(X[~held], y[~held]).predict_proba(X[held])[:, 1]
        self.clf = self._new(seed).fit(X, y)
        self.iso = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0).fit(oof, y)
        self.t_high, self.t_low, self.t_block = risk_thresholds(oof, y, self.merge_budget, self.split_budget)
        self.n_calibration, self.n_calibration_matches = int(len(y)), int(y.sum())
        self.oof_curve = self._curve(oof, y)
        return self

    @staticmethod
    def _curve(score, y, bins=10):
        """Reliability table of the calibrated probability (for the proof page)."""
        from sklearn.isotonic import IsotonicRegression
        iso = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0).fit(score, y)
        p = iso.predict(score)
        edges = np.linspace(0, 1, bins + 1)
        which = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
        return [{"bin": f"{edges[b]:.1f}-{edges[b + 1]:.1f}", "n": int((which == b).sum()),
                 "mean_p": float(p[which == b].mean()), "match_rate": float(y[which == b].mean())}
                for b in range(bins) if (which == b).any()]

    def recalibrate(self, X, y):
        """Reset the thresholds from fresh labelled pairs, such as reviewer decisions."""
        self.t_high, self.t_low, self.t_block = risk_thresholds(self.score(X), np.asarray(y),
                                                                self.merge_budget, self.split_budget)
        self.n_calibration = int(len(y))

    def score(self, X):
        return self.clf.predict_proba(X)[:, 1] if len(X) else np.zeros(0)

    def proba(self, X):
        return self.iso.predict(self.score(X)) if len(X) else np.zeros(0)


# A fitted model is saved as plain numbers (JSON), not as a scikit-learn pickle. A pickle can
# only be read by the scikit-learn version that wrote it, and each version is built for a
# limited range of Python versions; the JSON file needs numpy alone and can be read by eye.
def export_portable(model, X_check, rows=64):
    """A fitted PairModel as plain data: the trees as arrays, the calibration as two lists,
    and `rows` real pairs with the outputs the fitted model gave them, so that a reader can
    prove it walks the trees the same way."""
    import sklearn
    clf = model.clf
    feature, threshold, left, missing_left, value, offsets = [], [], [], [], [], [0]
    for (predictor,) in clf._predictors:
        nodes = predictor.nodes
        if nodes["is_categorical"].any():
            raise ValueError("categorical splits are not exported")
        order, new = [0], {0: 0}                 # breadth first: the right child follows the left
        for old in order:
            if not nodes["is_leaf"][old]:
                for child in (int(nodes["left"][old]), int(nodes["right"][old])):
                    new[child] = len(order)
                    order.append(child)
        for old in order:
            node = nodes[old]
            if node["is_leaf"]:
                feature.append(-1), threshold.append(None), left.append(new[old])
                missing_left.append(1), value.append(float(node["value"]))
            else:
                if not math.isfinite(node["num_threshold"]):
                    raise ValueError("a split on missing values is not exported")
                feature.append(int(node["feature_idx"])), threshold.append(float(node["num_threshold"]))
                left.append(new[int(node["left"])]), missing_left.append(int(node["missing_go_to_left"]))
                value.append(0.0)
        offsets.append(len(feature))
    X_check = np.asarray(X_check, dtype=np.float32)
    score = model.score(X_check)
    pick = np.argsort(score, kind="stable")[np.linspace(0, len(score) - 1, min(rows, len(score))).astype(int)]
    Xc = X_check[pick]
    return {
        "format": "samesame-pair-model/1", "version": model.version, "features": FEATURES,
        "written_with": {"scikit-learn": sklearn.__version__, "numpy": np.__version__},
        "merge_budget": model.merge_budget, "split_budget": model.split_budget,
        "t_high": float(model.t_high), "t_low": float(model.t_low), "t_block": float(model.t_block),
        "n_calibration": int(model.n_calibration), "n_calibration_matches": int(model.n_calibration_matches),
        "oof_curve": getattr(model, "oof_curve", []),
        "baseline": float(np.ravel(clf._baseline_prediction)[0]),
        "trees": {"offsets": offsets, "feature": feature, "threshold": threshold, "left": left,
                  "missing_left": missing_left, "value": value},
        "calibration": {"x": [float(v) for v in model.iso.X_thresholds_], "y": [float(v) for v in model.iso.y_thresholds_],
                        "x_min": float(model.iso.X_min_), "x_max": float(model.iso.X_max_)},
        "self_check": {"X": Xc.astype(np.float64).tolist(), "raw": clf.decision_function(Xc).tolist(),
                       "score": score[pick].tolist(), "probability": model.proba(Xc).tolist()},
    }


class PortablePairModel:
    """A fitted pair model, read from its JSON file and evaluated with numpy alone.

    The trees are walked for a whole batch at once and their outputs are added in the order
    scikit-learn adds them, so `score` is the number scikit-learn returns, bit for bit
    (tests/test_portable_model.py), at about the same speed.
    """

    CHUNK = 2048                                  # rows walked at a time: keeps the index arrays in cache

    def __init__(self, d):
        if d.get("format") != "samesame-pair-model/1":
            raise ValueError(f"not a pair model: format {d.get('format')!r}")
        if d["features"] != FEATURES:
            raise ValueError("this model was trained on a different feature list")
        self.version, self.written_with = d["version"], d["written_with"]
        self.merge_budget, self.split_budget = d["merge_budget"], d["split_budget"]
        self.t_high, self.t_low, self.t_block = d["t_high"], d["t_low"], d["t_block"]
        self.n_calibration, self.n_calibration_matches = d["n_calibration"], d["n_calibration_matches"]
        self.oof_curve = d["oof_curve"]
        t = d["trees"]
        offsets = np.asarray(t["offsets"], dtype=np.intp)
        feature = np.asarray(t["feature"], dtype=np.intp)
        local_left = np.asarray(t["left"], dtype=np.intp)
        sizes = np.diff(offsets)
        if len(feature) != offsets[-1] or (sizes < 1).any() or feature.max() >= len(FEATURES):
            raise ValueError("the tree arrays do not fit together")
        leaf = feature < 0
        tree_of = np.repeat(np.arange(len(sizes)), sizes)
        if (local_left < 0).any() or (local_left + ~leaf >= sizes[tree_of]).any():
            raise ValueError("a tree points outside itself")
        self._roots = offsets[:-1].copy()
        self._feature = np.where(leaf, 0, feature)
        self._threshold = np.array([np.inf if v is None else v for v in t["threshold"]], dtype=np.float64)
        self._left = offsets[tree_of] + local_left            # a leaf points at itself and never moves
        self._missing_left = np.asarray(t["missing_left"], dtype=bool)
        self._value = np.asarray(t["value"], dtype=np.float64)
        self._baseline = float(d["baseline"])
        depth = np.zeros(len(feature), dtype=np.intp)          # parents come before their children
        for i in np.flatnonzero(~leaf):
            depth[self._left[i]] = depth[self._left[i] + 1] = depth[i] + 1
        self._depth = int(depth.max())
        c = d["calibration"]
        self._cal_x, self._cal_y = np.asarray(c["x"], dtype=np.float64), np.asarray(c["y"], dtype=np.float64)
        self._cal_min, self._cal_max = c["x_min"], c["x_max"]
        self._check = d["self_check"]

    @classmethod
    def load(cls, path):
        model = cls(json.loads(Path(path).read_text(encoding="utf-8")))
        model.self_check()
        return model

    def raw(self, X):
        """The sum of the trees, before the logistic link (scikit-learn's decision_function)."""
        X = np.ascontiguousarray(X, dtype=np.float64)
        if X.ndim != 2 or X.shape[1] != len(FEATURES):
            raise ValueError(f"expected {len(FEATURES)} features per pair, got an array of shape {X.shape}")
        n, d = X.shape
        out = np.empty(n)
        for s in range(0, n, self.CHUNK):
            x = X[s:s + self.CHUNK]
            flat, m = x.ravel(), len(x)
            base = (np.arange(m, dtype=np.intp) * d)[:, None]
            missing = bool(np.isnan(x).any())
            g = np.tile(self._roots, (m, 1))                    # one position per (pair, tree)
            for _ in range(self._depth):
                v = flat[base + self._feature[g]]
                right = v > self._threshold[g]
                if missing:
                    right = np.where(np.isnan(v), ~self._missing_left[g], right)
                g = self._left[g] + right
            leaves = self._value[g]
            acc = np.full(m, self._baseline)
            for k in range(leaves.shape[1]):                    # tree by tree, as scikit-learn adds them
                acc += leaves[:, k]
            out[s:s + m] = acc
        return out

    def score(self, X):
        return expit(self.raw(X)) if len(X) else np.zeros(0)

    def proba(self, X):
        if not len(X):
            return np.zeros(0)
        return np.interp(np.clip(self.score(X), self._cal_min, self._cal_max), self._cal_x, self._cal_y)

    def recalibrate(self, X, y):
        """Reset the thresholds from fresh labelled pairs, such as reviewer decisions."""
        self.t_high, self.t_low, self.t_block = risk_thresholds(self.score(X), np.asarray(y),
                                                                self.merge_budget, self.split_budget)
        self.n_calibration = int(len(y))

    def self_check(self):
        """Fail loudly if this reader does not reproduce the outputs recorded at training time.
        The tree sum is plain float64 addition and must match exactly; the link and the
        calibration go through library functions, so they get a tolerance far below any threshold."""
        c = self._check
        X = np.asarray(c["X"], dtype=np.float32)
        raw = self.raw(X)
        if not np.array_equal(raw, np.asarray(c["raw"])):
            raise RuntimeError("the portable pair model does not reproduce its recorded tree sums")
        if not np.allclose(expit(raw), c["score"], rtol=0, atol=1e-12) \
                or not np.allclose(self.proba(X), c["probability"], rtol=0, atol=1e-9):
            raise RuntimeError("the portable pair model does not reproduce its recorded scores")
        return len(X)


def load_model(model_dir, vertical):
    """The fitted pair model of one vertical: models/pair_<vertical>.json."""
    return PortablePairModel.load(Path(model_dir) / f"pair_{vertical}.json")


def cluster(n, pairs, p, t_high, t_low, must=(), cannot=(), t_block=None):
    """Constrained clustering.

    Pairs at or above t_high are merged strongest first. A merge is refused when it would
    join two records that a reviewer separated, or that the model itself scores at or below
    t_block: a chain of plausible links must not override strong contrary evidence. Refused
    and in-between pairs come back as review candidates.
    """
    t_block = t_low if t_block is None else t_block
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    members = {i: {i} for i in range(n)}
    neg, told = defaultdict(set), defaultdict(set)        # the model's vetoes, the reviewer's
    for (i, j), pij in zip(pairs, p):
        if pij <= t_block:
            neg[int(i)].add(int(j))
            neg[int(j)].add(int(i))
    for i, j in cannot:
        told[i].add(j)
        told[j].add(i)

    def union(i, j, force=False):
        """Returns 'ok', 'told' (a reviewer separated them) or 'veto' (the model objects)."""
        a, b = find(i), find(j)
        if a == b:
            return "ok"
        if len(members[a]) < len(members[b]):
            a, b = b, a
        if not force:
            if any(told[m] & members[a] for m in members[b]):
                return "told"
            if any(neg[m] & members[a] for m in members[b]):
                return "veto"
        parent[b] = a
        members[a] |= members.pop(b)
        return "ok"
    for i, j in must:
        union(i, j, force=True)
    review = []
    for k in np.argsort(-p):
        if p[k] < t_high:
            break
        i, j = pairs[k]
        if union(int(i), int(j)) == "veto":
            review.append((int(i), int(j), float(p[k]), "chain_conflict"))
    seen = {}
    for (i, j), pij in zip(pairs, p):
        if t_low < pij < t_high:
            a, b = find(int(i)), find(int(j))
            if a != b and not any(told[m] & members[a] for m in members[b]):
                key = (min(a, b), max(a, b))
                if key not in seen or pij > seen[key][2]:
                    seen[key] = (int(i), int(j), float(pij), "uncertain")
    done = {(min(find(i), find(j)), max(find(i), find(j))) for i, j, _, _ in review}
    review = [r for r in review if find(r[0]) != find(r[1])
              and not any(told[m] & members[find(r[0])] for m in members[find(r[1])])]
    review += [v for k, v in seen.items() if k not in done]
    labels = np.array([find(i) for i in range(n)])
    return labels, review
