"""The whole offline pipeline on the demo feeds, checked against the simulator's hidden truth."""
from collections import Counter, defaultdict

import pytest

from samesame.engine import Engine
from samesame.evaluate import pairwise


def truth_key(l):
    return f"{l['supplier']}|{l['option_code']}"


def test_every_listing_ends_in_exactly_one_variant(engine, demo):
    seen = Counter()
    for p in engine.products.values():
        for v in p["variants"]:
            assert v["status"] in ("verified", "separate", "unverified")
            for o in v["members"]:
                seen[o["key"]] += 1
    assert len(seen) == len(demo["listings"]) and set(seen.values()) == {1}        # none dropped, none duplicated


def test_offers_are_only_compared_inside_one_product(engine):
    for p in engine.products.values():
        assert len({(engine.L[o["row"]]["vertical"], engine.L[o["row"]]["city"]) for v in p["variants"] for o in v["members"]}) == 1


@pytest.mark.parametrize("vertical", ["hotel", "sightseeing"])
def test_automatic_merges_are_almost_never_wrong(engine, demo, vertical):
    truth = demo["truth"]["options"]                  # option -> [true product, true variant]
    groups = [[truth_key(engine.L[o["row"]]) for o in v["members"]]
              for p in engine.products.values() if p["vertical"] == vertical for v in p["variants"]]
    m = pairwise(groups, lambda k: truth[k][1], lambda k: k.split("|")[0])
    assert m["precision"] >= 0.98, m          # the promise: what it merges by itself is right
    assert m["recall"] >= 0.40, m             # and it still merges a useful share before any review


def test_the_showcase_products(engine):
    def find(vertical, word):
        return [p for p in engine.products.values() if p["vertical"] == vertical and p["city"] == "Dubai" and word in p["words"]]
    burj = find("sightseeing", "burj")
    assert len(burj) == 1 and len(burj[0]["golden"]["suppliers"]) == 6          # six spellings, one card
    labels = {v["label"] for v in burj[0]["variants"]}
    assert {"Level 124+125", "Level 124+125 · Shared transfers"} <= labels      # one card, different tickets kept apart
    names = sorted(p["golden"]["name"].lower() for p in find("hotel", "atlantis"))
    assert len(names) == 2 and "royal" in names[1] and "royal" not in names[0]  # sibling hotels stay two hotels


def test_teaching_one_phrase_clears_many_questions(demo, models):
    E = Engine(demo["listings"], demo["suppliers"], models).build()
    unexplained = Counter(run for r in E.reviews.values() if r["kind"] == "variant" and r["vertical"] == "hotel" for run in r["runs"])
    assert unexplained["hollywood"] >= 20 and unexplained["kingsize"] >= 20     # words the lexicon has never seen
    before = len(E.reviews)
    out = E.teach("hotel", "hollywood", "ignore")                               # "it is decoration"
    assert out["listings_reread"] >= 20 and before - len(E.reviews) >= 20       # one answer, many questions gone
    before = len(E.reviews)
    E.teach("hotel", "kingsize", "slot", "bed", "king")                         # "it states a fact"
    assert before - len(E.reviews) >= 10
    left = Counter(run for r in E.reviews.values() if r["kind"] == "variant" and r["vertical"] == "hotel" for run in r["runs"])
    assert left["hollywood"] == 0 and left["kingsize"] == 0


def test_a_supplier_habit_is_one_rule_for_all_its_listings(demo, models):
    E = Engine(demo["listings"], demo["suppliers"], models).build()
    silent = defaultdict(int)
    for r in E.reviews.values():
        if r["kind"] == "variant" and r["vertical"] == "hotel" and "board" in r["unknown"]:
            silent[r["option"][0]] += 1
    supplier, n = max(silent.items(), key=lambda kv: kv[1])
    before = len(E.reviews)
    out = E.teach_convention("hotel", supplier, "board", "RO")
    assert out["listings_reread"] >= n and len(E.reviews) < before


def test_reviewer_decisions_win_and_stay(demo, models):
    E = Engine(demo["listings"], demo["suppliers"], models).build()
    item = next(r for r in E.reviews.values() if r["kind"] == "variant" and len(r["candidates"]) == 1)
    option, other = tuple(item["option"]), tuple(item["candidates"][0]["option"])
    E.decide_variant(option, same_as=other)
    assert E.variant_of(option)[1]["id"] == E.variant_of(other)[1]["id"]
    assert E.variant_of(option)[1]["how"][option] == "reviewed" and item["id"] not in E.reviews
    again = Engine(demo["listings"], demo["suppliers"], models, v_must=[(option, other)]).build()       # a later re-run
    assert again.variant_of(option)[1]["id"] == again.variant_of(other)[1]["id"]


def test_the_kill_switch_stops_automatic_product_merges(demo, models):
    hotels = [l for l in demo["listings"] if l["vertical"] == "hotel" and l["city"] == "Singapore"]
    on = Engine(hotels, demo["suppliers"], models).build()
    off = Engine(hotels, demo["suppliers"], models, automerge=False).build()
    assert all(len(p["recs"]) == 1 for p in off.products.values())              # nothing merged by the model
    assert len(off.products) > len(on.products)
    assert sum(r["kind"] == "product" for r in off.reviews.values()) > sum(r["kind"] == "product" for r in on.reviews.values())


def test_product_ids_survive_a_rerun_and_a_new_supplier(demo, models):
    old = [l for l in demo["listings"] if l["vertical"] == "sightseeing" and l["supplier"] != "F"]
    new = [l for l in demo["listings"] if l["vertical"] == "sightseeing"]
    first = Engine(old, demo["suppliers"], models).build()
    second = Engine(new, demo["suppliers"], models, known_ids=first.pid_of).build()
    kept = sum(second.pid_of[k] == pid for k, pid in first.pid_of.items())
    assert kept / len(first.pid_of) >= 0.97                                     # onboarding a supplier does not renumber the catalogue


def test_cold_start_supplier_starts_near_the_fleet_average(demo, models):
    suppliers = {**demo["suppliers"], "NEW": {"name": "new", "confirmed": 0, "failed": 0}}
    E = Engine([], suppliers, models)
    fleet = sum(s["confirmed"] for s in suppliers.values()) / sum(s["confirmed"] + s["failed"] for s in suppliers.values())
    assert E.rel["NEW"] == pytest.approx(fleet)
    one_failure = Engine([], {**suppliers, "NEW": {"name": "new", "confirmed": 0, "failed": 1}}, models)
    assert fleet - 0.06 < one_failure.rel["NEW"] < fleet                         # one bad booking moves it a little, not to zero
