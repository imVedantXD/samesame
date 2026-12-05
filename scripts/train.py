#!/usr/bin/env python3
"""Train the product-tier pair model on the training cities and save it to models/.

Labels come from the simulator's hidden truth here; with TBO data they come from existing
mappings and reviewer decisions. One model per vertical. 70% of the cities fit the model,
the other 30% calibrate it and set the two thresholds from the error budgets.
"""
import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from samesame import ptier                       # noqa: E402
from samesame.adapters import load_feeds         # noqa: E402
from samesame.lexicon import Lexicon             # noqa: E402
from samesame.signature import extract, variant_words   # noqa: E402


def labelled_pairs(listings, truth):
    """Candidate record pairs of every destination, with features and true labels."""
    lex = Lexicon()
    sigs = [extract(l, lex) for l in listings]
    vwords = variant_words(listings, sigs, lex)
    by_group = defaultdict(list)
    for i, l in enumerate(listings):
        by_group[(l["vertical"], l["city"])].append(i)
    out = defaultdict(lambda: {"X": [], "y": [], "g": [], "true_pairs": 0, "found": 0, "records": 0})
    for (vertical, city), rows in sorted(by_group.items()):
        recs = ptier.build_records([listings[i] for i in rows], [sigs[i] for i in rows],
                                   vwords if vertical == "sightseeing" else frozenset())
        ptier.repair_geo(recs)
        idf, df, n = ptier.idf_table(recs)
        pairs, _ = ptier.candidates(recs, df, n)
        gid = [truth["options"][f"{listings[rows[r['rows'][0]]]['supplier']}|{listings[rows[r['rows'][0]]]['option_code']}"][0]
               for r in recs]
        y = np.array([gid[i] == gid[j] for i, j in pairs], dtype=np.int8)
        o = out[vertical]
        o["X"].append(ptier.featurize(recs, pairs, idf))
        o["y"].append(y)
        o["g"] += [city] * len(pairs)
        sizes = defaultdict(int)
        for g in gid:
            sizes[g] += 1
        o["true_pairs"] += sum(s * (s - 1) // 2 for s in sizes.values())
        o["found"] += int(y.sum())
        o["records"] += len(recs)
    return {v: {"X": np.vstack(o["X"]), "y": np.concatenate(o["y"]), "g": np.array(o["g"]),
                "true_pairs": o["true_pairs"], "found": o["found"], "records": o["records"]} for v, o in out.items()}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", default=str(ROOT / "data" / "train"))
    ap.add_argument("--out", default=str(ROOT / "models"))
    ap.add_argument("--merge-budget", type=float, default=0.01)
    ap.add_argument("--split-budget", type=float, default=0.01)
    a = ap.parse_args()
    t0 = time.time()
    listings, problems = load_feeds(Path(a.data) / "feeds")
    truth = json.loads((Path(a.data) / "truth.json").read_text(encoding="utf-8"))
    data = labelled_pairs(listings, truth)
    Path(a.out).mkdir(exist_ok=True)
    report = {"listings": len(listings), "quarantined": len(problems), "features": ptier.FEATURES}
    for vertical, d in data.items():
        model = ptier.PairModel(a.merge_budget, a.split_budget).fit(d["X"], d["y"], d["g"])
        # saved as plain numbers: any Python with numpy reads it, whatever scikit-learn is installed
        (Path(a.out) / f"pair_{vertical}.json").write_text(
            json.dumps(ptier.export_portable(model, d["X"]), separators=(",", ":")), encoding="utf-8", newline="\n")
        report[vertical] = {"records": d["records"], "candidate_pairs": int(len(d["y"])), "matching_pairs": int(d["y"].sum()),
                            "blocking_recall": round(d["found"] / max(d["true_pairs"], 1), 4),
                            "calibration_pairs": model.n_calibration,
                            "calibration_matches": model.n_calibration_matches, "t_high": round(model.t_high, 4),
                            "t_low": round(model.t_low, 4), "t_block": round(model.t_block, 4), "merge_budget": a.merge_budget, "split_budget": a.split_budget}
        print(vertical, report[vertical])
    report["seconds"] = round(time.time() - t0, 1)
    (Path(a.out) / "training_report.json").write_text(json.dumps(report, indent=1), encoding="utf-8", newline="\n")
    print("done in", report["seconds"], "s")
