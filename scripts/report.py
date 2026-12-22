"""Write docs/RESULTS.md from results/metrics.json, so no number in the docs is typed by hand.

    python scripts/benchmark.py      # about nine minutes on 2 CPUs
    python scripts/report.py
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
V = (("hotel", "Hotels"), ("sightseeing", "Sightseeing"))


def pct(x, k=1):
    return f"{100 * x:.{k}f}%"


def num(x):
    return f"{x:,}"


def mem(mb):
    return "not measured" if mb is None else f"{mb} MB"


def table(head, rows, text=1):
    """Markdown table; the first `text` columns are left-aligned, the rest right-aligned."""
    out = ["| " + " | ".join(head) + " |", "|" + "|".join("---" if i < text else "---:" for i in range(len(head))) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def prf(x):
    return [pct(x["precision"]), pct(x["recall"]), f"{x['f1']:.3f}"]


def one(rows, what, **equal):
    """The row of a results list that an example in the text quotes. The report stops if it is gone."""
    for r in rows:
        if all(r.get(k) == v for k, v in equal.items()):
            return r
    raise SystemExit(f"report.py: section 11 quotes {what}, which is no longer in results/real_places.json")


def real_places(r, add):
    """Section 11: the product tier on OpenStreetMap and Wikidata (scripts/real_places.py)."""
    snap, rep, data = r["snapshot"], r["report"], r["data"]
    wrong, missed, plain = r["wrong_merges"], r["missed"], r["identical_name_and_place"]
    h, s = rep["hotel"]["samesame_as_shipped"], rep["sightseeing"]["samesame_as_shipped"]
    records = {src: sum(data[v]["report"][f"{src}_records"] for v, _ in V) for src in ("openstreetmap", "wikidata")}
    add("## 11. Real hotels and attractions\n")
    add("OpenStreetMap and Wikidata describe the same places independently, and many OpenStreetMap objects carry a `wikidata` tag "
        "that names their Wikidata item. Here the two sources stand in for two suppliers and the tag is the truth: "
        f"{num(snap['openstreetmap']['objects'])} OpenStreetMap objects and {num(snap['wikidata']['items'])} Wikidata items in the "
        f"simulator's fourteen cities, downloaded on {snap['fetched_at'][:10]} and stored in `data/open/`. The matcher gets a name, a "
        "position and, where the source has them, a category, a star rating and an address. It never gets the tag. Every record goes "
        "through the same pipeline as a supplier listing, **with the models as shipped: fitted on simulated feeds, never shown a real "
        f"name.** All numbers are from the four held-out cities ({', '.join(r['cities']['report'])}): {num(records['openstreetmap'])} "
        f"OpenStreetMap and {num(records['wikidata'])} Wikidata records. Only pairs of one OpenStreetMap and one Wikidata record count.\n")
    systems = (("identical_name", "Identical name"), ("fuzzy_name_and_distance", "Fuzzy name and distance, tuned on real names"),
               ("samesame_as_shipped", "**SameSame as shipped**"))
    add(table(["Vertical", "Known pairs", "System", "Precision", "Recall", "F1", "Merges against the tag"], [
        [name, num(data[v]["report"]["true_pairs"]), label, *prf(rep[v][key]), rep[v][key]["wrong"]]
        for v, name in V for key, label in systems], text=3))
    add("")
    same = {v: data[v]["report"]["true_pairs_with_identical_name"] / data[v]["report"]["true_pairs"] for v, _ in V}
    f1 = {v: (rep[v]["samesame_as_shipped"]["f1"], rep[v]["fuzzy_name_and_distance"]["f1"]) for v, _ in V}
    if not (f1["hotel"][0] > f1["hotel"][1] and f1["sightseeing"][0] < f1["sightseeing"][1]):
        raise SystemExit("report.py: the comparison with the fuzzy rule in section 11 has changed; rewrite the sentence")
    add(f"- **The models carry over to real names.** The two names of a known pair are identical (after cleaning) in only "
        f"{pct(same['hotel'])} of the hotel pairs and {pct(same['sightseeing'])} of the sightseeing pairs. SameSame finds "
        f"{pct(h['recall'])} and {pct(s['recall'])} of the pairs without ever having seen a real name. The fuzzy rule in the table "
        f"was tuned on the real names of the other ten cities. SameSame is ahead of it on hotels (F1 {f1['hotel'][0]:.3f} against "
        f"{f1['hotel'][1]:.3f}) and slightly behind it on sightseeing ({f1['sightseeing'][0]:.3f} against {f1['sightseeing'][1]:.3f}).")
    ex = one(wrong["hotel"], "the Fairmont Dubai example", openstreetmap="Fairmont Dubai", merged_with="Fairmont Dubai", tagged_as="Fairmont Dubai")
    ph, ps = plain["hotel"]["report"], plain["sightseeing"]["report"]
    add(f"- **Precision against the tag is a lower bound.** Wikidata often holds a second item for the same place (the building, "
        f"the brand, an older entry), and the tag can name only one of them. Take the plainest evidence there is, an identical name "
        f"at most {ph['within_metres']} m away: the tag says \"different\" for {ph['tag_says_different']} of {ph['pairs']} such hotel "
        f"pairs and {ps['tag_says_different']} of {ps['pairs']} such sightseeing pairs. Example: 'Fairmont Dubai' was merged with an "
        f"item called 'Fairmont Dubai' {ex['metres_apart']} m away, while the tag names a second item called 'Fairmont Dubai'. All "
        f"{h['wrong']} hotel merges and {s['wrong']} sightseeing merges against the tag are listed in `results/real_places.json` "
        f"with both names, the distance and the ids, for anyone to check.")
    a = one(wrong["hotel"], "the Odéon example", openstreetmap="Odéon Hotel", merged_with="Hotel Odeon Saint-Germain")
    b = one(wrong["hotel"], "the Odéon example", openstreetmap="Hôtel Odéon Saint-Germain", merged_with="Odeon Hotel")
    if a["ids"][1] != b["ids"][2] or b["ids"][1] != a["ids"][2]:
        raise SystemExit("report.py: the two Odéon hotels are no longer joined to each other's items")
    rodin = one(wrong["sightseeing"], "the Musée Rodin example", openstreetmap="Musée Rodin", merged_with="Musée Rodin")
    if rodin["metres_apart"] < 5000:
        raise SystemExit("report.py: the Musée Rodin example has changed")
    add(f"- **Real mistakes are among them.** Two neighbouring Paris hotels, 'Odéon Hotel' and 'Hôtel Odéon Saint-Germain', became "
        f"one product. For attractions the shipped model tolerates too much distance: one 'Musée Rodin' was merged with the museum's "
        f"other site, {rodin['metres_apart'] / 1000:.1f} km away. In the simulated tour feeds a supplier's coordinates are a meeting "
        f"point and can be kilometres off, so the model learned to trust the name. A museum does not move: this is what a refit on "
        f"real labels has to correct.")
    paris = sum(x["city"] == "Paris" for x in missed["sightseeing"]["list"])
    one(missed["sightseeing"]["list"], "the Orangerie example", openstreetmap="Orangerie Museum", wikidata="Musée de l'Orangerie")
    one(missed["hotel"]["list"], "the Novotel example", openstreetmap="Novotel", wikidata="Novotel Paris Créteil Le Lac")
    if one(missed["hotel"]["list"], "the Marco Polo example", openstreetmap="MarcoPolo Hotel", wikidata="Marco Polo Hotel")["score"] is not None:
        raise SystemExit("report.py: the Marco Polo pair is compared now; rewrite the sentence")
    add(f"- **What it misses.** {paris} of the {missed['sightseeing']['pairs']} missed sightseeing pairs are in Paris, most of them "
        f"a French name on one side and an English one on the other ('Musée de l'Orangerie', 'Orangerie Museum'): SameSame does not "
        f"translate. Missed hotels are mostly a short name against a long one ('Novotel' for 'Novotel Paris Créteil Le Lac') or a "
        f"hotel that changed its name. {missed['hotel']['never_compared']} hotel pairs were never compared, because the two names "
        f"share no word that blocking can use ('MarcoPolo Hotel', 'Marco Polo Hotel').")
    add("- **One bug found and fixed.** The cleaner dropped a plain apostrophe but turned a typographic one into a space, so "
        "the hotel L'Antoine became `lantoine` in one source and `l antoine` in the other. The fix moved no row of this table "
        "by more than one pair. No simulated feed contains the character, so sections 1 to 10 are unchanged.")
    refit, pf = r.get("refit_on_tag_labels"), plain["hotel"]["fit"]
    if refit and not any(refit[v]["merges_automatically"] for v, _ in V):
        add(f"- **Fitting on the tag.** We also fitted the pair model on the tagged pairs of the other ten cities, with the usual "
            f"{pct(refit['hotel']['false_merge_budget'], 0)} false-merge budget. It then merges nothing by itself. The tag contradicts "
            f"even the surest pairs more often than that ({pf['tag_says_different']} of {pf['pairs']} identical-name hotel pairs within "
            f"{pf['within_metres']} m in those cities), so no threshold can be proven. As in section 10, SameSame asks instead of "
            f"promising, and the labels turn out to need the same scrutiny as the model.")
    elif refit:
        raise SystemExit("report.py: the refit on tag labels merges automatically now; write its result into section 11")
    lo = r["left_out"]
    add(f"- **Limits.** Neither source has rooms, tour options or prices, so this checks the product level only. Only objects "
        f"that carry the tag take part, which favours well-known places. Both sources are edited by volunteers who can see each "
        f"other, so names agree more often than two suppliers' names would. Records whose name has no Latin letters "
        f"({sum(n for k, n in lo.items() if k.startswith('openstreetmap'))} OpenStreetMap objects) or no English label "
        f"({sum(n for k, n in lo.items() if k.startswith('wikidata'))} Wikidata items) are left out.")
    add(f"\nReproduce with `python scripts/real_places.py` (about a minute; `fetch` downloads a new snapshot). Data: "
        f"© OpenStreetMap contributors (ODbL) and Wikidata (CC0), see `data/open/README.md`.\n")


def main():
    m = json.loads((ROOT / "results" / "metrics.json").read_text(encoding="utf-8"))
    ts, perf = m["test_set"], m["performance"]
    o = []
    add = o.append
    add("# Results\n")
    add(f"Generated by `scripts/report.py` from `results/metrics.json` (benchmark run {m['generated_at']}, "
        f"{m['benchmark_seconds']:.0f} s on a 2-CPU, 2 GB machine) and, for section 11, `results/real_places.json`. "
        f"Do not edit by hand.\n")
    add("## What these numbers are\n")
    add(f"- **Data.** {m['data']} The simulator knows the true product and variant of every listing; the matcher never sees that.")
    add(f"- **Protocol.** {m['protocol']} The held-out cities are {', '.join(ts['cities'])}: "
        f"{num(ts['listings'])} listings from {ts['suppliers']} suppliers in six feed formats and four currencies.")
    add("- **Unit.** A *pair* is two listings from different suppliers. Precision: of the pairs a system calls the same, "
        "the share that truly are. Recall: of the truly-same pairs, the share it finds.")
    add("- **Baselines** are tuned on the training cities for their best F1, the same data SameSame is fitted on.")
    add("- **These are not results on TBO data.** They show how the method behaves on feeds with known truth. "
        "The same script runs unchanged on labelled TBO pairs.")
    if (ROOT / "results" / "real_places.json").exists():
        add("- **Section 11 is the exception:** real hotels and attractions from two open sources, for the product level only.")
    add("")

    add("## 1. Can two offers be compared? (variant level)\n")
    for v, name in V:
        b, s = m["baselines"][v], m["samesame"][v]
        cur = m["review"]["curve"][v]
        rules = [r for r in cur if r["stage"] != "item by item"][-1]
        done = cur[-1]
        add(f"**{name}** · {num(s['options'])} options, {num(s['variant']['true_pairs'])} true pairs\n")
        add(table(["System", "Precision", "Recall", "F1", "Wrong pairs"], [
            ["Fuzzy text + distance", *prf(b["fuzzy_geo"]["variant"]), num(b["fuzzy_geo"]["variant"]["false_merge_pairs"])],
            ["TF-IDF + distance", *prf(b["tfidf_geo"]["variant"]), num(b["tfidf_geo"]["variant"]["false_merge_pairs"])],
            ["Two-stage fuzzy (product, then option), tuned", *prf(b["two_stage"]["variant"]), num(b["two_stage"]["variant"]["false_merge_pairs"])],
            ["**SameSame, automatic**", *prf(s["variant"]), num(s["variant"]["false_merge_pairs"])],
            [f"SameSame + {rules['answers']} reviewer rules", *prf(rules), "—"],
            [f"SameSame, whole queue answered ({num(done['answers'])} answers)", *prf(done), num(m['review']['after_review'][v]['variant']['false_merge_pairs'])],
        ]))
        fm = s["false_merges"]
        if fm["false_merge_pairs"]:
            add(f"\nOf SameSame's {num(fm['false_merge_pairs'])} automatic wrong pairs, {num(fm['caused_by_omitted_fact'])} sit in groups "
                "where a supplier had dropped the one word that told two listings apart"
                + (f", {num(fm['caused_by_identical_twin'])} where one supplier lists two different things with identical wording" if fm.get("caused_by_identical_twin") else "")
                + f", {num(fm.get('other', 0))} have another cause.")
        else:
            add("\nSameSame made no automatic wrong pair on this vertical.")
        st = s["status_share"]
        add(f"Automatic outcome per option: {pct(st.get('verified', 0))} verified equal to another supplier's option, "
            f"{pct(st.get('separate', 0))} separate on a stated fact, {pct(st.get('unverified', 0))} unverified "
            f"(sold on their own, queued). Review rate {pct(s['review_rate'])} of options.\n")

    add("## 2. Is it the same hotel or attraction? (product level)\n")
    add(table(["Vertical", "System", "Precision", "Recall", "F1", "Wrong pairs"], [
        r for v, name in V for r in (
            [name, "Two-stage fuzzy, tuned", *prf(m["baselines"][v]["two_stage"]["product"]), num(m["baselines"][v]["two_stage"]["product"]["false_merge_pairs"])],
            [name, "**SameSame, automatic**", *prf(m["samesame"][v]["product"]), num(m["samesame"][v]["product"]["false_merge_pairs"])],
            [name, "SameSame, queue answered", *prf(m["review"]["after_review"][v]["product"]), num(m["review"]["after_review"][v]["product"]["false_merge_pairs"])])], text=2))
    add("")
    for v, name in V:
        mod, bl = m["model"][v], m["blocking"][v]
        add(f"- **{name}.** Merge at score {mod['t_high']:.3f}, review from {mod['t_low']:.3f}; thresholds set on {num(mod['labelled_pairs'])} "
            f"cross-fitted labelled pairs ({num(mod['labelled_matches'])} matches) for a {pct(mod['merge_budget'], 0)} false-merge budget. "
            f"Blocking compares {pct(1 - bl['pairs_avoided'])} of all pairs and still reaches {pct(bl['blocking_recall'], 2)} of the true ones.")
    add("")

    add("## 3. What the buyer sees\n")
    add("Each search lands on a listing whose variant at least two suppliers sell. The platform shows the cheapest offer in "
        "that listing's group. *Wrong item*: the price shown belongs to a different variant. *Best price*: the buyer sees the "
        "true cheapest offer for exactly what they asked for.\n")
    for v, name in V:
        b = m["buyer_view"][v]
        after = m["review"]["buyer_view_after_review"][v]
        add(f"**{name}** · {num(b['samesame']['searches'])} searches\n")
        add(table(["System", "Price is for the wrong item", "Sees the true best price", "Overpay when the item is right"], [
            ["No matching (each supplier alone)", pct(b["no_matching"]["wrong_item_rate"]), pct(b["no_matching"]["best_price_rate"]), pct(b["no_matching"]["mean_overpay_when_right"])],
            ["Fuzzy text + distance", pct(b["fuzzy_geo"]["wrong_item_rate"]), pct(b["fuzzy_geo"]["best_price_rate"]), pct(b["fuzzy_geo"]["mean_overpay_when_right"])],
            ["Two-stage fuzzy, tuned", pct(b["two_stage"]["wrong_item_rate"]), pct(b["two_stage"]["best_price_rate"]), pct(b["two_stage"]["mean_overpay_when_right"])],
            ["**SameSame, automatic**", pct(b["samesame"]["wrong_item_rate"]), pct(b["samesame"]["best_price_rate"]), pct(b["samesame"]["mean_overpay_when_right"])],
            ["SameSame, queue answered", pct(after["wrong_item_rate"]), pct(after["best_price_rate"]), pct(after["mean_overpay_when_right"])],
        ]))
        add("")

    add("## 4. How fast review pays back\n")
    add(m["review"]["note"] + " A rule is one sentence about a phrase (\"kingsize means bed: king\") or a supplier habit "
        "(\"supplier E silent on board means room only\").\n")
    for v, name in V:
        add(f"**{name}**\n")
        add(table(["Answers given", "Stage", "Precision", "Recall", "Open questions", "Options in review"], [
            [num(r["answers"]), r["stage"], pct(r["precision"]), pct(r["recall"]), num(r["open_reviews"]), pct(r["review_rate"])]
            for r in m["review"]["curve"][v]], text=2))
        fa = m["review"]["after_review"][v]["false_merges"]
        if fa["false_merge_pairs"]:
            add(f"\nWith the queue answered, {num(fa['false_merge_pairs'])} wrong pairs remain: {num(fa['caused_by_omitted_fact'])} in groups with an omitted "
                f"distinguishing word, {num(fa.get('caused_by_identical_twin', 0))} where one supplier lists two different things under identical wording "
                f"(an answer about one is applied to its twin), {num(fa.get('other', 0))} other. Neither cause can be fixed by reading the text; "
                "both need the supplier to send the missing fact.")
        add("")

    add("## 5. Inside a variant: which offer leads\n")
    add("Compared with showing the cheapest offer first. Supplier failure rates are hidden from the ranker, which only sees each "
        "supplier's past confirmed and failed bookings.\n")
    for v, name in V:
        add(f"**{name}** · {num(m['offers'][v]['balanced']['comparisons'])} comparisons, "
            f"{m['offers'][v]['balanced']['offers_per_variant']:.1f} offers per variant, "
            f"{pct(m['offers'][v]['balanced']['dominated_share'])} of offers dropped as dominated\n")
        add(table(["Buyer profile", "Lead differs from cheapest", "Price paid for it", "Expected failed bookings", "Lead has free cancellation"], [
            [pr.replace("_", " "), pct(x["lead_differs_from_cheapest"]), "+" + pct(x["price_premium_of_ranked_lead"], 2),
             f"{pct(x['expected_failure_cheapest_first'], 2)} → {pct(x['expected_failure_ranked'], 2)}",
             f"{pct(x['free_cancellation_cheapest_first'])} → {pct(x['free_cancellation_ranked'])}"]
            for pr, x in m["offers"][v].items()]))
        add("")
    add("Supplier reliability, estimated from booking outcomes with a fleet prior of 20 pseudo-bookings:\n")
    add(table(["Supplier", "Confirmed", "Failed", "Estimate used by the ranker", "True value (hidden)"], [
        [k, num(s["confirmed"]), num(s["failed"]), pct(s["estimated_reliability"]), pct(s["true_reliability_hidden"])]
        for k, s in m["suppliers"].items()]))
    add("\nSupplier F has only 14 bookings: the estimate stays near the fleet average instead of jumping to 100% (cold start).\n")

    add("## 6. Content and terms\n")
    add(table(["Vertical", "Attributes filled, best single supplier", "Attributes filled, merged record", "Photos before → after de-duplication",
               "Cancellation text read correctly", "Flagged as not understood"], [
        [name, pct(m["content"][v]["fill_rate_best_single_supplier"]), pct(m["content"][v]["fill_rate_merged"]),
         f"{num(m['content'][v]['images_before'])} → {num(m['content'][v]['images_after'])}",
         pct(m["terms"][v]["cancellation_read_correctly"]), pct(m["terms"][v]["flagged_not_understood"])] for v, name in V]))
    add("\nPhotos in the simulator are identifiers, so photo de-duplication here is exact matching of the same asset under "
        "different URLs; it does not test perceptual hashing of real images. A cancellation text that is not understood is "
        "flagged and treated as non-refundable, never guessed.\n")

    add("## 7. What each design choice buys (ablations)\n")
    ab = m["ablations"]
    rows = []
    for v, name in V:
        s = m["samesame"][v]
        rows.append([name, "As shipped", pct(s["variant"]["precision"], 2), pct(s["variant"]["recall"]), num(s["variant"]["false_merge_pairs"])])
        rows.append([name, "Guess when only one candidate fits", pct(ab["guess_single_candidate"][v]["variant"]["precision"], 2),
                     pct(ab["guess_single_candidate"][v]["variant"]["recall"]), num(ab["guess_single_candidate"][v]["variant"]["false_merge_pairs"])])
        rows.append([name, "Question every unknown title word", pct(ab["question_every_title_word"][v]["variant"]["precision"], 2),
                     pct(ab["question_every_title_word"][v]["variant"]["recall"]), num(ab["question_every_title_word"][v]["variant"]["false_merge_pairs"])])
        rows.append([name, "Kill switch on (no automatic merge)", "—", pct(ab["kill_switch_no_automerge"][v]["variant"]["recall"]),
                     num(ab["kill_switch_no_automerge"][v]["variant"]["false_merge_pairs"])])
    add(table(["Vertical", "Variant of the method", "Precision", "Recall", "Wrong pairs"], rows, text=2))
    add("\nGuessing buys a little recall and costs wrong pairs, so it is off: the candidate is only suggested to the reviewer. "
        "The kill switch (`SAMESAME_AUTOMERGE=0`) is the safe mode for a first week on new data: nothing merges without a person.\n")

    add("## 8. Speed and size\n")
    add(f"Offline job on the held-out set: **{num(perf['listings'])} listings in {perf['wall_seconds']} s** "
        f"({num(round(perf['listings'] / perf['wall_seconds']))} listings/s, one process, peak memory {mem(perf['peak_rss_mb'])}). "
        f"Stage seconds: " + ", ".join(f"{k[:-2]} {v}" for k, v in perf["seconds"].items()) + ". "
        f"Destinations are independent: the slowest of the {perf['destinations']} ({perf['largest_destination']}) took "
        f"{perf['largest_destination_seconds']} s of {perf['all_destinations_seconds']} s, which is the floor for a run "
        f"spread across machines. {perf['geo_repaired']} records had swapped or missing coordinates repaired from the other suppliers.\n")
    if m.get("scale"):
        add(table(["Listings", "Seconds (cold)", "Listings / s", "Peak memory", "Candidate pairs per record, hotels / sightseeing", "Blocking recall, hotels / sightseeing"], [
            [num(s["listings"]), s["wall_seconds"], num(round(s["listings"] / s["wall_seconds"])), mem(s["peak_rss_mb"]),
             f"{s['blocking']['hotel']['pairs_per_record']:.0f} / {s['blocking']['sightseeing']['pairs_per_record']:.0f}",
             f"{pct(s['blocking']['hotel']['blocking_recall'])} / {pct(s['blocking']['sightseeing']['blocking_recall'])}"] for s in m["scale"]]))
        add("\nThe larger runs put more hotels and attractions into the same four cities, so pairs per record grow: this is the "
            "dense-destination case, not more destinations. More destinations scale linearly because each is its own job.\n")
    on = m.get("online", {})
    if on.get("places"):
        add(f"Online ranking of a whole destination in the Go ranker ({on.get('go_version', 'go')}; in process, "
            f"{num(on['searches_per_place'])} searches per place, rotating travel date and buyer profile):\n")
        add(table(["Destination", "Products", "Offers ranked", "p50", "p95", "p99", "Python reference p50"], [
            [p["place"].replace("|", " / "), num(p["products"]), num(p["offers"]), f"{p['p50_ms']:.2f} ms", f"{p['p95_ms']:.2f} ms",
             f"{p['p99_ms']:.2f} ms", f"{on['python_reference_p50_ms'][p['place']]:.1f} ms"] for p in on["places"]]))
        add("\nThese are compute times without network. Go and Python return identical results (`tests/test_parity.py`).\n")

    if m.get("robustness"):
        add("## 9. When feeds get messier\n")
        add("The rates of thin listings, unknown wording and typos are scaled; nothing is re-trained or re-tuned.\n")
        add(table(["Vertical", "Messiness", "SameSame precision", "SameSame recall", "In review", "Two-stage baseline precision", "Baseline recall"], [
            [name, f"{r['messiness']}×", pct(r[v]["samesame"]["precision"]), pct(r[v]["samesame"]["recall"]), pct(r[v]["review_rate"]),
             pct(r[v]["two_stage_baseline"]["precision"]), pct(r[v]["two_stage_baseline"]["recall"])] for v, name in V for r in m["robustness"]], text=2))
        add("\nMessier feeds cost recall and reviewer time. They do not cost precision: what is unclear is asked, not guessed.\n")

    rd = m.get("real_data")
    if rd and rd.get("budgets"):
        add("## 10. Outside the simulator\n")
        add(f"{rd['source']}. {num(rd['records'])} real restaurant listings from two guides, with the published split: "
            f"{num(rd['train_pairs'])} labelled pairs to fit on ({rd['train_matches']} matches), {rd['test_pairs']} unseen pairs to test on "
            f"({rd['test_matches']} matches). Fields used: {', '.join(rd['fields_used'])}. Same features and same model class as the product tier.\n")
        rows = []
        for b in rd["budgets"]:
            what = (f"merged {b['auto_merge']['merged']} automatically, {b['auto_merge']['correct']} correct; {b['sent_to_review']} sent to review "
                    f"({b['matches_sent_to_review']} true matches)" if b["certified"]
                    else f"**declined to automate**; {b['sent_to_review']} pairs sent to review, {b['matches_sent_to_review']} of them true matches")
            rows.append([f"At most {pct(b['false_merge_budget'], 0)} wrong merges, 95% confidence", b["clean_matches_needed_to_certify"], rd["train_matches"], what])
        p5 = rd["plain_threshold_0.5"]
        rows.append(["No promise: plain 0.5 cut-off", "—", rd["train_matches"], f"merged {p5['merged']}, {p5['correct']} correct (precision {pct(p5['precision'])}, recall {pct(p5['recall'])}, F1 {p5['f1']:.3f})"])
        add(table(["Promise asked for", "Clean labelled matches needed", "Labelled matches available", "What happened on the unseen pairs"], rows))
        add("\nTwo things follow. The features separate real names and addresses well. And a tight error budget cannot be *proven* "
            "from a small label set, in which case SameSame asks instead of merging. This is a small and comparatively easy public "
            "benchmark: it is evidence that the product tier is not tied to the simulator, not a claim of state of the art.\n")

    rp_file = ROOT / "results" / "real_places.json"
    if rp_file.exists():
        real_places(json.loads(rp_file.read_text(encoding="utf-8")), add)

    add("## What these results do not show\n")
    add("- Behaviour on TBO's real feeds. The simulator's wording, error rates and supplier habits are our assumptions, described in `docs/ASSUMPTIONS.md`.")
    add("- Conversion uplift. No traffic was involved; section 3 measures what a buyer is shown, not what a buyer does.")
    add("- Perceptual image matching, non-English titles, and feeds larger than about 106,000 listings on one small machine.")
    add("- Reviewer accuracy. The simulated reviewer answers from the hidden truth; real reviewers make mistakes, which is why every answer can be undone.")
    (ROOT / "docs").mkdir(exist_ok=True)
    (ROOT / "docs" / "RESULTS.md").write_text("\n".join(o) + "\n", encoding="utf-8", newline="\n")
    print("wrote docs/RESULTS.md,", len(o), "blocks")


if __name__ == "__main__":
    main()
