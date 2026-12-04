"""Tier O: dominance, time-aware terms, explanations, and the listing page."""
import pytest

from samesame import listing
from samesame.rank import dominates, rank_offers, terms


def offer(id, price, cancel_h=None, pay_later=False, rel=0.97, available=True, supplier=None):
    return {"id": id, "supplier": supplier or id, "price_usd": price, "cancel_h": cancel_h, "pay_later": pay_later,
            "available": available, "reliability": rel}


def test_a_dominated_offer_is_dropped_and_says_why():
    r = rank_offers([offer("A", 45, 24), offer("B", 43, 24), offer("D", 47, None)], days_to_service=14)
    assert [o["id"] for o in r["shown"]] == ["B"]
    assert {o["id"] for o in r["dominated"]} == {"A", "D"}
    assert r["dominated"][0]["reason"].startswith("dominated by B: $2.00 cheaper")


def test_dearer_offers_survive_only_by_being_better_at_something():
    r = rank_offers([offer("A", 45, 24, pay_later=True), offer("B", 43, None)], days_to_service=14)
    assert [o["id"] for o in r["shown"]] == ["A", "B"]                  # flexibility is worth $2 to a balanced buyer
    assert r["shown"][0]["reason"] == "free cancellation for $2.00 more"
    assert r["shown"][1]["reason"] == "lowest price"
    cheap_first = rank_offers([offer("A", 45, 24, pay_later=True), offer("B", 43, None)], 14, "price_first")
    assert [o["id"] for o in cheap_first["shown"]] == ["B", "A"]        # another buyer, another order, same rules


def test_terms_are_read_for_the_travel_date():
    a, b = offer("A", 45, 48), offer("B", 43, None)
    assert terms(a, 14)["flex"] == 1 and terms(a, 1)["flex"] == 0       # the free window closes 48 h before
    far = rank_offers([a, b], days_to_service=14)
    near = rank_offers([a, b], days_to_service=1)
    assert [o["id"] for o in far["shown"]] == ["A", "B"]
    assert [o["id"] for o in near["shown"]] == ["B"] and near["dominated"][0]["id"] == "A"


def test_price_to_win_is_the_price_that_would_take_first_place():
    a, b = offer("A", 45, 24), offer("B", 43, None, rel=0.99)
    second = rank_offers([a, b], days_to_service=14)["shown"][1]
    assert second["id"] == "B" and second["price_to_win"] < second["price_usd"]
    at_that_price = offer("B", second["price_to_win"] - 0.01, None, rel=0.99)
    assert rank_offers([a, at_that_price], days_to_service=14)["shown"][0]["id"] == "B"
    just_above = offer("B", second["price_to_win"] + 0.02, None, rel=0.99)
    assert rank_offers([a, just_above], days_to_service=14)["shown"][0]["id"] == "A"


def test_reliability_can_outrank_a_small_saving():
    r = rank_offers([offer("E", 50.0, 24, rel=0.90), offer("B", 51.0, 24, rel=0.975)], days_to_service=14)
    assert r["shown"][0]["id"] == "B" and r["shown"][0]["reason"] == "more reliable supplier for $1.00 more"


def test_dominance_is_strict():
    a = terms(offer("A", 40, 24), 14)
    assert not dominates(a, dict(a))
    assert dominates(a, terms(offer("B", 41, 24), 14))


def product(**kw):
    p = {"id": "P1", "name": "Burj Khalifa At The Top", "vertical": "sightseeing", "city": "Dubai", "category": "Attractions",
         "star": None, "fill": 1.0, "suppliers": 3, "words": ["burj", "khalifa", "top", "attractions"],
         "variants": [{"id": "V1", "label": "Level 124+125", "status": "verified", "offers": [offer("A", 45, 24), offer("B", 43, None)]},
                      {"id": "V2", "label": "not stated: transfers", "status": "unverified", "offers": [offer("C", 30, None)]}]}
    p.update(kw)
    return p


def test_a_card_never_leads_with_an_option_still_in_review():
    c = listing.card(product(), 14, "balanced")
    assert c["lead"]["variant_id"] == "V1" and c["unverified"] == 1
    assert set(c["why"]) == {"coverage", "price", "flex", "reliability", "content"}
    assert c["score"] == pytest.approx(sum(listing.WEIGHTS["balanced"][k] * c["why"][k] for k in c["why"]), abs=1e-4)


def test_search_filters_by_word_prefix_and_orders():
    products = [product(), product(id="P2", name="Dubai Frame", words=["dubai", "frame"], suppliers=1)]
    assert listing.search(products, "bur kha")["total"] == 1
    assert listing.search(products, "zzz")["total"] == 0
    assert [c["id"] for c in listing.search(products)["cards"]] == ["P1", "P2"]        # more suppliers, higher


def test_live_offers_are_looked_up_and_strangers_are_reported():
    snap = {"products": [product()], "reliability": {"A": 0.99}}
    res = listing.rank_live(snap, [{"supplier": "A", "id": "A", "price_usd": 41.0, "cancel_h": 24},
                                   {"supplier": "Z", "id": "new-1", "price_usd": 9.0}], 14, "balanced")
    assert res["unmatched"] == ["Z|new-1"]
    assert res["products"][0]["variants"][0]["shown"][0]["price_usd"] == 41.0
