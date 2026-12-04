"""Tier P: blocking, error-budgeted thresholds, constrained clustering."""
import numpy as np

from conftest import listing
from samesame import ptier
from samesame.lexicon import Lexicon
from samesame.signature import extract


def records(rows):
    lex = Lexicon()
    ls = [listing("hotel", title, "Room", supplier=sup, code=str(i), lat=lat, lon=lon, **{"product_code": f"{sup}{i}"})
          for i, (sup, title, lat, lon) in enumerate(rows)]
    return ptier.build_records(ls, [extract(l, lex) for l in ls])


def test_blocking_finds_typos_and_never_pairs_a_record_with_itself():
    recs = records([("A", "Novotel Clarke Quay", None, None), ("B", "NOVOTELL CLARK QUAI HTL", None, None),     # no shared word
                    ("C", "Mercure Orchard", 1.3000, 103.8300), ("D", "Orchard Mercure Singapore", 1.3003, 103.8302),
                    ("E", "Grand Plaza Sentosa", 1.25, 103.82)])
    _, df, n = ptier.idf_table(recs)
    pairs, info = ptier.candidates(recs, df, n)
    found = {tuple(p) for p in pairs.tolist()}
    assert (0, 1) in found                          # joined by the 5-letter prefix alone
    assert (2, 3) in found
    assert all(i < j for i, j in found)             # never itself, never twice
    assert (0, 4) not in found and (2, 4) not in found


def test_swapped_coordinates_are_repaired():
    recs = records([("A", "Hotel One", 25.20, 55.27), ("B", "Hotel Two", 25.21, 55.28), ("C", "Hotel Three", 25.19, 55.26),
                    ("D", "Hotel Four", 55.27, 25.20)])
    assert ptier.repair_geo(recs) == 1
    assert abs(recs[3]["lat"] - 25.20) < 1e-9 and "geo_swapped_fixed" in recs[3]["flags"]


def test_thresholds_respect_the_budget():
    rng = np.random.default_rng(0)
    y = np.r_[np.ones(3000), np.zeros(3000)].astype(int)
    score = np.clip(np.r_[rng.normal(0.9, 0.08, 3000), rng.normal(0.15, 0.15, 3000)], 0, 1)
    t_high, t_low, t_block = ptier.risk_thresholds(score, y, merge_budget=0.01, split_budget=0.01)
    merged = score >= t_high
    assert (1 - y[merged]).mean() <= 0.01                      # false merges inside the budget on these pairs
    assert t_block <= t_low < t_high
    stricter, _, _ = ptier.risk_thresholds(score, y, merge_budget=0.001)
    assert stricter >= t_high                                   # a tighter budget can only raise the bar


def test_no_evidence_no_automation():
    y = np.array([1] * 20 + [0] * 20)
    score = np.r_[np.linspace(0.6, 1, 20), np.linspace(0, 0.5, 20)]
    t_high, _, _ = ptier.risk_thresholds(score, y, merge_budget=0.01)
    assert t_high > 1.0                                         # 20 clean pairs cannot justify a 1% claim


def test_clustering_respects_vetoes_and_reviewers():
    pairs = np.array([(0, 1), (1, 2), (0, 2)])
    p = np.array([0.99, 0.97, 0.01])                            # 0~1, 1~2, but 0 and 2 are clearly different
    labels, review = ptier.cluster(3, pairs, p, t_high=0.9, t_low=0.5, t_block=0.05)
    assert labels[0] == labels[1] != labels[2]                  # the chain is refused
    assert review and review[0][3] == "chain_conflict"
    labels, review = ptier.cluster(3, pairs, p, 0.9, 0.5, must=[(0, 2)], t_block=0.05)
    assert len(set(labels.tolist())) == 1                       # a person overrules the model
    labels, review = ptier.cluster(3, pairs, p, 0.9, 0.5, cannot=[(0, 1)], t_block=0.05)
    assert labels[0] != labels[1] and not any({r[0], r[1]} == {0, 1} for r in review)   # and is not asked again


def test_uncertain_pairs_go_to_review_not_to_a_coin_flip():
    pairs = np.array([(0, 1)])
    labels, review = ptier.cluster(2, pairs, np.array([0.7]), t_high=0.9, t_low=0.5)
    assert labels[0] != labels[1] and review == [(0, 1, 0.7, "uncertain")]
