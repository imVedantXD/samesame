"""The check on real places (docs/RESULTS.md, section 11): OpenStreetMap and Wikidata as two
suppliers, with the `wikidata` tag of the OpenStreetMap object as the truth."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import real_places  # noqa: E402


@pytest.fixture(scope="module")
def snapshot():
    return real_places.snapshot()


def test_the_matcher_never_gets_the_tag(snapshot):
    listings, truth, _ = snapshot
    assert len(listings) > 10_000 and len(truth) == len(listings)
    for l in listings:
        assert set(l) == real_places.LISTING_FIELDS                  # a name, a place, a category, stars, an address
        assert "wikidata" not in l and "wikidata_tag" not in l
    tagged = {r["id"]: (r["wikidata"], r["wikidata_tag"]) for r in real_places.read_rows("osm")}
    for l in listings:
        if l["supplier"] == "osm":
            text = json.dumps(l, ensure_ascii=False)
            for qid in tagged[l["product_code"].split(":", 1)[1]]:
                assert f'"{qid}"' not in text and f":{qid}" not in text      # no field holds the item's id
    # the Wikidata side is chosen by class and area alone, never by what OpenStreetMap points at
    in_class = {(r["vertical"], r["id"]) for r in real_places.read_rows("wikidata") if r["in_class"]}
    assert {tuple(l["product_code"].split(":", 1)) for l in listings if l["supplier"] == "wikidata"} <= in_class


def test_only_pairs_across_the_two_sources_of_the_given_cities_count():
    def listing(source, code, city):
        return {"supplier": source, "product_code": code, "vertical": "hotel", "city": city}
    rows = [listing("osm", "a", "Dubai"), listing("osm", "b", "Dubai"), listing("wikidata", "A", "Dubai"),
            listing("wikidata", "B", "Dubai"), listing("wikidata", "C", "Dubai"), listing("osm", "z", "Paris"),
            listing("wikidata", "Z", "Paris")]
    truth = {("osm", "a"): "Q1", ("wikidata", "A"): "Q1", ("osm", "b"): "Q2", ("wikidata", "B"): "Q2",
             ("wikidata", "C"): "Q3", ("osm", "z"): "Q9", ("wikidata", "Z"): "Q9"}
    dubai = real_places.Scorer([l for l in rows if l["city"] == "Dubai"], truth)
    # a-A is right; b-C is wrong; the pair of the two OpenStreetMap records a-b is not counted at all
    got = dubai.score([[("osm", "a"), ("wikidata", "A"), ("osm", "b"), ("wikidata", "C")]], "hotel")
    assert (got["true_pairs"], got["merged_pairs"], got["correct"], got["wrong"]) == (2, 4, 1, 3)
    assert got["precision"] == 0.25 and got["recall"] == 0.5
    both = real_places.Scorer(rows, truth)
    assert both.score([], "hotel")["true_pairs"] == 3 and both.score([], "hotel", "Paris")["true_pairs"] == 1
    assert both.score([], "sightseeing")["true_pairs"] == 0


def test_the_published_numbers_come_from_the_stored_snapshot():
    """Everything in the results file that needs no model fitting is computed again here, with
    the models as shipped, and must come out the same."""
    published = json.loads((ROOT / "results" / "real_places.json").read_text(encoding="utf-8"))
    again = real_places.evaluate(fit=False)
    for key in ("cities", "left_out", "identical_name_and_place", "by_city", "wrong_merges", "missed"):
        assert again[key] == published[key], key
    for vertical in real_places.VERTICALS:
        assert again["data"][vertical] == published["data"][vertical]
        for method in ("identical_name", "samesame_as_shipped"):
            assert again["report"][vertical][method] == published["report"][vertical][method], (vertical, method)
        shipped = published["report"][vertical]["samesame_as_shipped"]
        assert shipped["correct"] + shipped["wrong"] == shipped["merged_pairs"]
        assert shipped["wrong"] == len(published["wrong_merges"][vertical])
        assert shipped["true_pairs"] - shipped["correct"] - shipped["true_pairs_sent_to_a_person"] == published["missed"][vertical]["pairs"]
    assert set(published["cities"]["report"]).isdisjoint(published["cities"]["fit"])
