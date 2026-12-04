"""Tier V: three-valued logic over the options of one product."""
from conftest import listing
from samesame.lexicon import Lexicon
from samesame.signature import extract
from samesame.vtier import DIFF, SAME, UNSURE, compare, resolve_variants

ROWS = [
    ("A", "a1", "Burj Khalifa At The Top", "Level 124 & 125 - Non Prime Hours", ["Entry ticket", "All taxes"]),
    ("A", "a2", "Burj Khalifa At The Top", "Level 124 & 125 with Sharing Transfers", ["Entry ticket", "Shared transfers"]),
    ("A", "a3", "Burj Khalifa At The Top", "SKY Level 148", ["Entry ticket"]),
    ("B", "b1", "Burj Khalifa: At the Top Level 124 & 125 Entry Ticket", "", ["Admission"]),
    ("B", "b2", "Burj Khalifa: At the Top Level 124 & 125 Entry Ticket with Hotel Pickup", "", ["Admission", "Hotel pickup"]),
    ("C", "c1", "BURJ KHALIFA AT THE TOP L124/125", "", None),
    ("D", "d1", "Burj Khalifa Tickets", "Levels 124 and 125", ["Entry ticket", "Souvenir photo"]),
    ("D", "d2", "Burj Khalifa Tickets", "Level 148 Sky", ["Entry ticket"]),
]


def resolve(lex, rows=ROWS, vertical="sightseeing", **kw):
    options = []
    for sup, code, title, option, incl in rows:
        l = listing(vertical, title, option, incl, supplier=sup, code=code)
        options.append({"key": (sup, code), "rec": (sup, title), "row": 0, "sig": extract(l, lex)})
    variants, reviews, info = resolve_variants(options, vertical, "Dubai", lex, "P1", variant_words={"sky"}, **kw)
    where = {o["key"][1]: v for v in variants for o in v["members"]}
    return variants, reviews, where


def test_same_facts_merge_and_one_conflict_splits(lex):
    variants, reviews, where = resolve(lex)
    assert where["a1"] is where["b1"] and where["a1"]["status"] == "verified"       # reworded, same ticket
    assert where["a2"] is where["b2"]                                               # both add transfers
    assert where["a1"] is not where["a2"]                                           # transfers split them
    assert where["a3"] is where["d2"] and where["a3"] is not where["a1"]            # level 148 is its own variant


def test_unknown_is_never_equal(lex):
    variants, reviews, where = resolve(lex)
    assert where["c1"]["status"] == "unverified" and where["c1"] is not where["a1"]  # thin listing: no inclusion list
    assert where["d1"]["status"] == "unverified"                                     # "souvenir photo" is unexplained
    asked = {r["option"][1] for r in reviews}
    assert {"c1", "d1"} <= asked
    assert all(len(v["members"]) >= 1 for v in variants)                             # nothing dropped
    assert sum(len(v["members"]) for v in variants) == len(ROWS)


def test_teaching_a_phrase_once_resolves_it(lex):
    lex.teach("sightseeing", "souvenir photo", "ignore")
    _, reviews, where = resolve(lex)
    assert where["d1"] is where["a1"]
    assert "d1" not in {r["option"][1] for r in reviews}


def test_a_reviewer_link_and_a_reviewer_split(lex):
    _, _, where = resolve(lex, must=[(("C", "c1"), ("A", "a1"))])
    assert where["c1"] is where["a1"] and where["a1"]["how"][("C", "c1")] == "reviewed"
    _, reviews, where = resolve(lex, cannot=[(("C", "c1"), ("A", "a1")), (("C", "c1"), ("A", "a2"))])
    assert where["c1"] is not where["a1"] and "c1" not in {r["option"][1] for r in reviews}


def test_guessing_is_off_by_default(lex):
    rows = [("A", "a1", "X Tower", "Standard Ticket", ["Entry ticket"]), ("B", "b1", "X Tower", "", ["Admission"]),
            ("C", "c1", "X TOWER", "", None)]
    _, reviews, where = resolve(lex, rows)
    assert where["c1"] is not where["a1"] and len(reviews) == 1
    _, reviews, where = resolve(lex, rows, infer=True)                # the experiment the benchmark reports
    assert where["c1"] is where["a1"] and where["a1"]["how"][("C", "c1")] == "inferred"


def test_a_supplier_does_not_compete_with_itself(lex):
    rows = [("A", "a1", "Desert Safari", "Standard", ["Shared transfers", "Dinner"]),
            ("A", "a2", "Desert Safari", "Zorbing", ["Shared transfers", "Dinner"]),
            ("B", "b1", "Desert Safari with Hotel Pickup and BBQ Dinner", "", ["Hotel pickup", "BBQ dinner"])]
    _, reviews, where = resolve(lex, rows)
    assert where["a1"] is not where["a2"]                             # supplier A tells them apart: so do we
    assert where["a1"] is where["b1"]
    assert "zorbing" in where["a2"]["facts"]["dist"]                  # the word became a named option, unprompted


def test_room_mapping(lex):
    rows = [("A", "a1", "Hotel X", "DELUXE ROOM, 1 KING BED", None), ("B", "b1", "Hotel X", "Dlx Kng", None),
            ("B", "b2", "Hotel X", "Dlx Twn", None), ("C", "c1", "Hotel X", "Deluxe Room", None),
            ("D", "d1", "Hotel X", "Skyline Deluxe King", None)]
    options = []
    for sup, code, title, option, _ in rows:
        l = listing("hotel", title, option, supplier=sup, code=code, attrs={"meal": "RO"})
        options.append({"key": (sup, code), "rec": (sup, title), "row": 0, "sig": extract(l, lex)})
    variants, reviews, _ = resolve_variants(options, "hotel", "Dubai", lex, "P1")
    where = {o["key"][1]: v for v in variants for o in v["members"]}
    assert where["a1"] is where["b1"]                                 # same room, two spellings
    assert where["b2"] is not where["b1"]                             # king is not twin
    assert where["c1"]["status"] == "unverified"                      # bed not stated: could be either
    assert where["d1"] is not where["a1"] and where["d1"]["status"] == "unverified"   # "skyline" is unexplained


def test_compare_is_three_valued():
    base = {"v": dict(transfers="none", meal="none", guide="none", access="general", time="any", level=(), day=1, duration="-"),
            "unknown": [], "dist": set(), "resid": set()}
    other = {**base, "v": {**base["v"], "transfers": "shared"}}
    silent = {**base, "v": {**base["v"], "transfers": None}, "unknown": ["transfers"]}
    assert compare(base, base, "sightseeing")[0] == SAME
    assert compare(base, other, "sightseeing")[0] == DIFF
    assert compare(base, silent, "sightseeing")[0] == UNSURE
    assert compare(other, silent, "sightseeing")[0] == UNSURE
