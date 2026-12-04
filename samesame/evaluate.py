"""Scoring against ground truth. Used by the benchmark and the tests, never by the pipeline."""
from collections import Counter, defaultdict


def _c2(n):
    return n * (n - 1) // 2


def _cross_pairs(items, supplier_of):
    """Number of pairs of items that come from different suppliers."""
    return _c2(len(items)) - sum(_c2(c) for c in Counter(supplier_of(i) for i in items).values())


def pairwise(groups, truth_of, supplier_of=None, universe=None):
    """Pairwise precision / recall / F1 of a grouping.

    groups       iterable of lists of item keys (items not listed count as singletons)
    truth_of     item key -> true id
    supplier_of  if given, only pairs from different suppliers are counted
    universe     all item keys (defaults to the items in `groups`)
    """
    groups = [list(g) for g in groups]
    items = list(universe) if universe is not None else [i for g in groups for i in g]
    count = (lambda xs: _cross_pairs(xs, supplier_of)) if supplier_of else (lambda xs: _c2(len(xs)))
    by_truth = defaultdict(list)
    for i in items:
        by_truth[truth_of(i)].append(i)
    actual = sum(count(xs) for xs in by_truth.values())
    predicted = tp = 0
    for g in groups:
        predicted += count(g)
        inside = defaultdict(list)
        for i in g:
            inside[truth_of(i)].append(i)
        tp += sum(count(xs) for xs in inside.values())
    precision = tp / predicted if predicted else 1.0
    recall = tp / actual if actual else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1, "true_pairs": actual,
            "predicted_pairs": predicted, "correct_pairs": tp, "false_merge_pairs": predicted - tp,
            "false_merge_rate": (predicted - tp) / predicted if predicted else 0.0}


def components(n, edges):
    """Connected components of an undirected graph on 0..n-1."""
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for a, b in edges:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra
    out = defaultdict(list)
    for i in range(n):
        out[find(i)].append(i)
    return list(out.values())
